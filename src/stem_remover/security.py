"""Protection for a server meant to be reached only from this machine."""

from urllib.parse import urlsplit

from flask import jsonify, request

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})


def _host_name(host_header):
    """'localhost:5000' -> 'localhost', '[::1]:5000' -> '[::1]'."""
    host = host_header.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[: end + 1] if end != -1 else host
    return host.split(":", 1)[0]


class LoopbackHostGuard:
    """WSGI middleware that rejects requests whose Host is not a loopback name.

    Binding to 127.0.0.1 is not enough against DNS rebinding: a web page can
    make its own domain resolve to 127.0.0.1, and the browser then treats it as
    same-origin with this server (Socket.IO's same-origin check compares the
    Origin with the Host header, which that page controls). Requiring a
    loopback Host name blocks it. Wrapping the whole WSGI app covers both the
    Flask routes and /socket.io/.
    """

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        if _host_name(environ.get("HTTP_HOST", "")) not in LOOPBACK_HOSTS:
            body = b"Forbidden: this server only answers to localhost.\n"
            start_response(
                "403 Forbidden",
                [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))],
            )
            return [body]
        return self.wsgi_app(environ, start_response)


# Defense in depth against XSS: even if markup were injected, the browser runs
# only this app's own scripts and styles. Dynamic values (meter heights, stem
# colors) are set through element.style, which the CSP allows.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        # 'wasm-unsafe-eval' lets the preview's pitch shifter (Signalsmith
        # Stretch, vendored) compile its WebAssembly; it allows no JS eval.
        "script-src 'self' 'wasm-unsafe-eval'",
        "style-src 'self'",
        "font-src 'self'",  # vendored IBM Plex
        "img-src 'self' https://i.ytimg.com",  # search thumbnails
        "connect-src 'self'",  # Socket.IO and the API
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",  # no framing: blocks clickjacking
        # Trusted Types: no string reaches an HTML or script sink at all (the
        # page has none: tests/test_frontend.py), and no policy may be made
        # to let one through. Checked in Chrome: the page, Socket.IO and the
        # shifter's worklet all run under it.
        "require-trusted-types-for 'script'",
        "trusted-types 'none'",
    ]
)

SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    # No other site may load these responses (<audio>, <img>, <script>...):
    # stem keys are sha256(url), so a page could otherwise probe the cache and
    # learn which videos the user processed. The app loads only its own origin.
    "Cross-Origin-Resource-Policy": "same-origin",
    # The app needs none of these: no page it shows, even an injected one, may ask.
    "Permissions-Policy": ", ".join(
        f"{feature}=()"
        for feature in (
            "camera",
            "microphone",
            "geolocation",
            "display-capture",
            "payment",
            "usb",
            "serial",
            "hid",
        )
    ),
    # API answers (library, job state) are never reused from the browser cache.
    # Files sent with send_file (static, stems, ZIP) keep their own no-cache +
    # ETag: setdefault leaves it, so they still revalidate cheaply.
    "Cache-Control": "no-store",
}


def add_security_headers(response):
    """Flask after_request hook."""
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


# Every state-changing request from the app's own frontend carries this header
# (app.js postApi). An HTML form can't add headers, and a cross-origin fetch()
# that tries is stopped by the browser's CORS preflight.
APP_HEADER = "X-Stem-Remover"
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def refuse_cross_site_requests():
    """Flask before_request hook against CSRF (and cross-site reads of /api/).

    The loopback Host check does not stop a page on another site from making
    the browser submit a form to http://127.0.0.1:5000: that request carries a
    valid Host. Refuse unsafe methods unless the browser says they come from
    this origin (Sec-Fetch-Site, Origin) and they carry APP_HEADER.
    """
    if request.method not in _UNSAFE_METHODS:
        # Reads have effects too (a first analysis runs and is written, a stem
        # read touches the LRU) and their timing tells a 404 from a song the
        # user separated: a page on another site (<img src=...>) gets none of it.
        if (
            request.path.startswith("/api/")
            and request.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            return _refused()
        return None
    fetch_site = request.headers.get("Sec-Fetch-Site")
    origin = request.headers.get("Origin")
    cross_site = (
        fetch_site is not None and fetch_site not in ("same-origin", "none")
    ) or (
        origin is not None and urlsplit(origin).netloc.lower() != request.host.lower()
    )
    if cross_site or request.headers.get(APP_HEADER) != "1":
        return _refused()
    return None


def _refused():
    refused = "Request refused: it does not come from the app's page."
    return jsonify({"error": refused, "code": "cross_site", "params": {}}), 403
