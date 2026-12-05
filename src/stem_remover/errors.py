"""Expected job failures.

A JobError is safe to show to the user. It carries:
- `code`, a stable name such as "song_too_long", which the browser turns into
  text in the user's language (static/js/i18n.js has one entry per code);
- `params`, the values that text needs ({"minutes": 45, "max": 30});
- an English message (str(error)), for the server log and API clients.

Anything else that escapes the pipeline is a bug: show a generic message
(UNEXPECTED) and log the traceback.
"""

UNEXPECTED = {
    "error": "Unexpected error (see the server log).",
    "code": "unexpected",
    "params": {},
}


class JobError(Exception):
    """A failure the user can understand and act on."""

    def __init__(self, message, *, code, **params):
        super().__init__(message)
        self.code = code
        self.params = params

    def to_dict(self):
        return {"error": str(self), "code": self.code, "params": self.params}


class JobCancelled(Exception):
    """The user cancelled the job. Deliberately not a JobError: the per-song
    error handling must let it through instead of moving on to the next song."""


class InvalidInstrumentError(JobError):
    pass


class InvalidMixError(JobError):
    pass


class InvalidLinkError(JobError, ValueError):
    """Also a ValueError, so pydantic validators can raise it as is."""


class DownloadError(JobError):
    pass


class SeparationError(JobError):
    pass


class EncodingError(JobError):
    pass


class LimitError(JobError):
    pass
