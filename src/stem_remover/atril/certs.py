"""The Atril's local CA and this computer's HTTPS certificate.

The CA is made once and installed once on the tablet. Its name constraints let it
sign only private IP addresses (and no DNS name at all), so even a stolen CA key
could not impersonate any public site to the tablet. The server certificate names
this computer's current private address; it is made again whenever the address
changes, it nears its end or the CA changed, with no new step on the tablet.

Files live in work_dir()/atril (made private by paths.make_private_work_dir).
"""

import datetime
import ipaddress
import logging
import os
import socket
import ssl
import threading
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .. import paths
from ..atomic import write_bytes

log = logging.getLogger(__name__)

CA_YEARS = 10
# Chrome caps publicly trusted certificates at 398 days; a user CA is not held to it,
# but staying under it costs nothing (the certificate is renewed on its own).
SERVER_DAYS = 397
RENEW_BEFORE = datetime.timedelta(days=30)

# What the CA may sign: the private IPv4 ranges (RFC 1918). The DNS subtree
# "invalid" (RFC 6761: never resolves) permits no real host name.
PRIVATE_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_NO_DNS_NAME = "invalid"

_lock = threading.Lock()  # one writer of the files at a time


def folder() -> Path:
    return paths.work_dir() / "atril"


def _ca_key_path():
    return folder() / "ca.key"


def ca_cert_path():
    return folder() / "ca.crt"


def server_key_path():
    return folder() / "server.key"


def server_cert_path():
    return folder() / "server.crt"


def is_private_address(ip) -> bool:
    """Whether ip (str or ip_address) is one the CA may name."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(address in network for network in PRIVATE_NETWORKS)


def _now():
    return datetime.datetime.now(datetime.UTC)


def _write_key(path, key):
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),  # the work dir is the user's own
    )
    write_bytes(path, pem)
    if os.name == "posix":
        path.chmod(0o600)


def _read_key(path):
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def _read_cert(path):
    return x509.load_pem_x509_certificate(path.read_bytes())


_CN_MAX_BYTES = 64  # X.520's upper bound for a common name


def ca_common_name(host):
    """The CA's common name, naming the computer (the tablet lists it), cut to fit the
    64 bytes a common name may hold: a Mac's hostname can be longer than that."""
    prefix, suffix = "unMIX Atril local CA (", ")"
    room = _CN_MAX_BYTES - len((prefix + suffix).encode("utf-8"))
    host = host.encode("utf-8")[:room].decode("utf-8", errors="ignore")
    return prefix + host + suffix


def _make_ca():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "unMIX"),
            x509.NameAttribute(
                NameOID.COMMON_NAME, ca_common_name(socket.gethostname())
            ),
        ]
    )
    now = _now()
    public = key.public_key()
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(public)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=365 * CA_YEARS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.NameConstraints(
                permitted_subtrees=[
                    x509.DNSName(_NO_DNS_NAME),
                    *(x509.IPAddress(network) for network in PRIVATE_NETWORKS),
                ],
                excluded_subtrees=None,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(public), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    return key, cert


def _ca():
    """The CA's key and certificate, made the first time."""
    key_path, cert_path = _ca_key_path(), ca_cert_path()
    if key_path.exists() and cert_path.exists():
        try:
            key, cert = _read_key(key_path), _read_cert(cert_path)
            if cert.not_valid_after_utc > _now() + RENEW_BEFORE and (
                key.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
                == cert.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
            ):
                return key, cert
        except (ValueError, TypeError, OSError):
            log.warning("The Atril CA could not be read: making a new one")
        else:
            log.warning(
                "The Atril CA expires soon or doesn't match its key: making a new one"
            )
    folder().mkdir(parents=True, exist_ok=True)
    key, cert = _make_ca()
    _write_key(key_path, key)
    write_bytes(cert_path, cert.public_bytes(serialization.Encoding.PEM))
    # A server certificate signed by an older CA is no use any more.
    server_cert_path().unlink(missing_ok=True)
    log.info("Made the Atril CA (install it once on the tablet)")
    return key, cert


def _server_ok(cert, ca_cert, ip):
    try:
        names = cert.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value.get_values_for_type(x509.IPAddress)
    except x509.ExtensionNotFound:
        return False
    return (
        cert.issuer == ca_cert.subject
        and names == [ipaddress.ip_address(ip)]
        and cert.not_valid_after_utc > _now() + RENEW_BEFORE
    )


def _make_server(ca_key, ca_cert, ip):
    key = ec.generate_private_key(ec.SECP256R1())
    now = _now()
    public = key.public_key()
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, ip)]))
        .issuer_name(ca_cert.subject)
        .public_key(public)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=SERVER_DAYS))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(public), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    return key, cert


def ensure(ip):
    """Make sure the CA exists and the server certificate names ip. Returns
    (cert_path, key_path) for ssl.SSLContext.load_cert_chain."""
    if not is_private_address(ip):
        raise ValueError(f"{ip} is not a private address the Atril CA may name.")
    with _lock:
        ca_key, ca_cert = _ca()
        cert_path, key_path = server_cert_path(), server_key_path()
        if cert_path.exists() and key_path.exists():
            try:
                if _server_ok(_read_cert(cert_path), ca_cert, ip):
                    return cert_path, key_path
            except (ValueError, OSError):
                pass
        key, cert = _make_server(ca_key, ca_cert, ip)
        _write_key(key_path, key)
        write_bytes(cert_path, cert.public_bytes(serialization.Encoding.PEM))
        log.info("Made the Atril HTTPS certificate for %s", ip)
        return cert_path, key_path


def ssl_context(ip) -> ssl.SSLContext:
    cert_path, key_path = ensure(ip)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_path, key_path)
    return context


def ca_der() -> bytes:
    """The CA certificate as DER, the form Android installs (made if missing)."""
    with _lock:
        _, cert = _ca()
    return cert.public_bytes(serialization.Encoding.DER)


def ca_fingerprint() -> str:
    """SHA-256 of the CA certificate, as Android shows it (AA:BB:...)."""
    with _lock:
        _, cert = _ca()
    return cert.fingerprint(hashes.SHA256()).hex(":").upper()
