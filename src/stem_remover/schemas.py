"""Validation of the JSON bodies the HTTP API accepts."""

import re
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    ValidationError,
    create_model,
    field_validator,
    model_validator,
)

from . import limits, models, optin, pitch, stem_cache
from .errors import InvalidLinkError, JobError
from .stems import STEMS, MixPlan, normalize_stem

# Only YouTube: yt-dlp also has a generic extractor that fetches any URL, and
# treats strings like "ytsearch100:..." as searches.
_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
}
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


def is_video_id(value):
    return isinstance(value, str) and _VIDEO_ID.fullmatch(value) is not None


def youtube_video_url(raw):
    """Return the canonical watch URL of a YouTube video link, or raise
    InvalidLinkError (a ValueError). A link pasted without a scheme
    ("youtu.be/...") counts as https, as the page reads it too."""
    text = raw.strip()
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    video_id = None
    if parts.scheme in ("http", "https"):
        if host == "youtu.be":
            video_id = parts.path.lstrip("/")
        elif host in _YOUTUBE_HOSTS:
            if parts.path == "/watch":
                video_id = parse_qs(parts.query).get("v", [""])[0]
            elif parts.path.startswith("/shorts/"):
                video_id = parts.path.removeprefix("/shorts/")
    if video_id is None or not _VIDEO_ID.fullmatch(video_id):
        raise InvalidLinkError(
            f"Not a YouTube video link: '{raw}'", code="invalid_link", link=raw
        )
    return f"https://www.youtube.com/watch?v={video_id}"


def _checked(check):
    """A pydantic validator from one of the app's checks, which raise JobError."""

    def validate(value):
        try:
            return check(value)
        except JobError as e:
            raise ValueError(str(e)) from e  # error_payload() reads e.code

    return AfterValidator(validate)


MIN_SECTION_SECONDS = 0.5


def check_section(section):
    """A (start, end) section of a song in seconds, at its original tempo."""
    if section is None:
        return None
    start, end = section
    if not (start >= 0 and end - start >= MIN_SECTION_SECONDS
            and end <= limits.MAX_SONG_SECONDS):  # fmt: skip
        raise JobError(
            f"Invalid section: {start:.2f}-{end:.2f} s.",
            code="invalid_section",
            start=start,
            end=end,
        )
    return (start, end)


Semitones = Annotated[int, _checked(pitch.check_semitones)]
Tempo = Annotated[int, _checked(pitch.check_tempo)]
Model = Literal[models.DEMUCS, models.ROFORMER]


class _Request(BaseModel):
    # Python's json reads NaN and Infinity: refused here, a NaN gain would fail
    # the range check and come back in the 400 body as invalid JSON.
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )


def _mix_plan(exclude, gains):
    """The MixPlan for these console settings; raises JobError if it makes no
    sense (everything muted). Nothing changed is fine: exports always go."""
    return MixPlan.build(exclude, gains)


def _cache_key(key):
    if not stem_cache.is_key(key):
        raise ValueError("invalid stem cache key")
    return key


CacheKey = Annotated[str, AfterValidator(_cache_key)]


class _SongsRequest(_Request):
    """Songs to fetch: YouTube links here, uploaded files next to the JSON."""

    links: list[str] = Field(default_factory=list)  # files may come instead
    # Which network separates the songs; each has its own cached stems.
    model: Model = models.DEFAULT

    @field_validator("links")
    @classmethod
    def _youtube_links(cls, links):
        try:
            limits.check_song_count(len(links))
        except JobError as e:
            raise ValueError(str(e)) from e  # error_payload() reads e.code
        return [youtube_video_url(link) for link in links]


class SeparateRequest(_SongsRequest):
    """Download and separate songs into the stem cache, exporting nothing."""

    # The kind of each song in the order to separate them, so links and files
    # can take turns; without it, every link goes first, then every file.
    order: list[Literal["link", "file"]] | None = None


class ProcessRequest(_SongsRequest):
    """Separate (if needed) and export songs, all with the same settings."""

    # "mix": one file rebuilt from the stems (mute, solo, faders);
    # "stems": every stem as its own file.
    mode: Literal["mix", "stems"] = "mix"
    # Muted stems; the default removes the vocals (karaoke), as before.
    exclude: list[str] = Field(default_factory=lambda: ["vocals"])
    gains: dict[str, float] = Field(default_factory=dict)  # fader dB per stem
    # Whole semitones for every stem but the drums, in both modes.
    semitones: Semitones = 0
    # Speed in percent, all six stems, in both modes.
    tempo: Tempo = 100
    format: Literal["mp3", "wav", "flac"] = "mp3"

    @model_validator(mode="after")
    def _valid_mix(self):
        if self.mode == "mix":
            self.mix_plan()  # raises if the plan makes no sense
        return self

    def mix_plan(self):
        """The validated MixPlan for "mix" mode, None for "stems"."""
        if self.mode != "mix":
            return None
        try:
            return _mix_plan(self.exclude, self.gains)
        except JobError as e:
            raise ValueError(str(e)) from e  # error_payload() reads e.code


MAX_BEATS = 20_000  # a click's beats: an hour at 300 BPM


# --- The page's inserts, run on an export (inserts.py) -------------------------------
# Each in the worklet's units, as compressor.js `nodeSettings` sends it.


class _Insert(_Request):
    bypass: StrictBool = False


class CompInsert(_Insert):
    kind: Literal["comp"]
    threshold: float = Field(ge=-60, le=0)  # dB
    ratio: float | None = Field(ge=1, le=1000)  # None: ALL (JSON has no Infinity)
    attack: float = Field(ge=1e-5, le=1)  # seconds
    release: float = Field(ge=1e-3, le=10)  # seconds
    knee: float = Field(default=4, ge=0, le=24)
    thrust: Literal[0, 1, 2] = 0
    link: float = Field(default=1, ge=0, le=1)
    shape: Literal["indep"] = "indep"
    autoGain: StrictBool = True  # noqa: N815 (the worklet's names)
    manualGain: float = Field(default=0, ge=0, le=40)  # noqa: N815


class LimiterInsert(_Insert):
    kind: Literal["limiter"]
    threshold: float = Field(ge=-40, le=0)
    ceiling: float = Field(ge=-20, le=0)  # true peak
    release: float = Field(default=0.1, ge=0.005, le=2)  # seconds


EQ_TYPES = ("bell", "lowshelf", "highshelf", "notch", "bandpass")
_EQ_FREQ = (float, Field(ge=20, le=20_000))
_EQ_GAIN = (float, Field(ge=-18, le=18))
_EQ_Q = (float, Field(ge=0.1, le=18))
_EQ_FIELDS = {"kind": (Literal["eq"], ...), "output": _EQ_GAIN}
for _cut in ("hp", "lp"):
    _EQ_FIELDS |= {
        f"{_cut}_on": (StrictBool, ...),
        f"{_cut}_freq": _EQ_FREQ,
        f"{_cut}_q": _EQ_Q,
        f"{_cut}_slope": (Literal[6, 12, 24, 48], ...),
    }
for _n in range(1, 6):
    _EQ_FIELDS |= {
        f"b{_n}_on": (StrictBool, ...),
        f"b{_n}_type": (Literal[EQ_TYPES], ...),
        f"b{_n}_freq": _EQ_FREQ,
        f"b{_n}_gain": _EQ_GAIN,
        f"b{_n}_q": _EQ_Q,
    }
# unMIX Equalizer: a low cut, five bands, a high cut and the output (eq-math.js).
EqInsert = create_model("EqInsert", __base__=_Insert, **_EQ_FIELDS)

Insert = Annotated[CompInsert | LimiterInsert | EqInsert, Field(discriminator="kind")]
STRIP_SLOTS = 2


class Inserts(_Request):
    """A song's inserts: each stem's (stems and mix) and the master's (mix only)."""

    strips: dict[str, list[Insert]] = Field(default_factory=dict)
    master: list[Insert] = Field(
        default_factory=list, max_length=3
    )  # EQ, COMP, LIMITER

    @field_validator("strips")
    @classmethod
    def _known_strips(cls, strips):
        for stem, chain in strips.items():
            if stem not in STEMS:
                raise ValueError(f"unknown stem: {stem[:20]}")
            if len(chain) > STRIP_SLOTS:
                raise ValueError(f"at most {STRIP_SLOTS} inserts per stem")
        return strips

    def chains(self):
        """(strips, master) as inserts.apply_chain takes them: plain dicts."""
        strips = {s: [i.model_dump() for i in c] for s, c in self.strips.items() if c}
        return strips, [i.model_dump() for i in self.master]


class ExportSong(_Request):
    """One separated song to export, with its own console settings."""

    key: CacheKey
    exclude: list[str] = Field(default_factory=lambda: ["vocals"])
    gains: dict[str, float] = Field(default_factory=dict)
    semitones: Semitones = 0
    tempo: Tempo = 100
    # Only this part of the song (the preview's loop), in seconds at 100%.
    section: Annotated[tuple[float, float] | None, _checked(check_section)] = None
    # Stems mode: the stems to write (None: all six). Mix mode reads `exclude`.
    stems: list[str] | None = None
    # A click on the song's beats: mixed in, or its own file in stems mode.
    click: bool = False
    # The beats the click is on (seconds at 100%, rising), when the page's are
    # not the analysis' (a lined-up tab counted them): None, the analysis'.
    beats: list[float] | None = Field(default=None, max_length=MAX_BEATS)
    # The page's inserts for this song (compressor.js exportInserts): None, none.
    inserts: Inserts | None = None
    # Each stem's pan, -1 (left) to 1 (right), as the page's StereoPannerNode: absent, centre.
    pans: dict[str, Annotated[float, Field(ge=-1, le=1)]] = Field(default_factory=dict)

    @field_validator("pans")
    @classmethod
    def _known_pans(cls, pans):
        for stem in pans:
            if stem not in STEMS:
                raise ValueError(f"unknown stem: {stem[:20]}")
        return pans

    @field_validator("beats")
    @classmethod
    def _rising_beats(cls, beats):
        if beats is None:
            return None
        if any(not (0 <= b < 86_400) for b in beats) or any(
            b <= a for a, b in zip(beats, beats[1:], strict=False)
        ):
            raise ValueError("beats must be rising times within a day")
        return beats

    @field_validator("stems")
    @classmethod
    def _known_stems(cls, stems):
        if stems is None:
            return None
        try:
            chosen = {normalize_stem(name) for name in stems}
        except JobError as e:
            raise ValueError(str(e)) from e
        return [s for s in STEMS if s in chosen]

    def mix_plan(self):
        """This song's MixPlan; raises JobError if it makes no sense."""
        return _mix_plan(self.exclude, self.gains)


class ExportRequest(_Request):
    """Export cached songs, each with its own settings, into one ZIP. The
    export mode and format are the same for all."""

    songs: list[ExportSong]
    mode: Literal["mix", "stems"] = "mix"
    format: Literal["mp3", "wav", "flac"] = "mp3"

    @field_validator("songs")
    @classmethod
    def _song_count(cls, songs):
        if not songs:
            raise ValueError("no songs to export")
        try:
            limits.check_song_count(len(songs))
        except JobError as e:
            raise ValueError(str(e)) from e
        return songs

    @model_validator(mode="after")
    def _valid_mixes(self):
        for number, song in enumerate(self.songs, 1):
            try:
                if self.mode == "mix":
                    song.mix_plan()
                elif song.stems == [] and not song.click:
                    raise JobError(
                        "Nothing to export: pick a stem or the click.",
                        code="nothing_to_export",
                    )
            except JobError as e:
                e.params["song"] = number  # which one, for the page to say
                raise ValueError(str(e)) from e
        return self

    def plans(self):
        """Each song's MixPlan in "mix" mode, None for every song in "stems"."""
        return [s.mix_plan() if self.mode == "mix" else None for s in self.songs]


class PreviewRequest(_Request):
    """Stems of a cached song, transformed, for the browser to mix live."""

    key: CacheKey
    semitones: Semitones = 0
    tempo: Tempo = 100


class LookupRequest(_Request):
    """YouTube links whose stems may already be cached."""

    links: list[str] = Field(max_length=limits.MAX_SONGS)
    model: Model = models.DEFAULT


class SameSongsRequest(_Request):
    """Names of songs about to be separated, to find them in the library."""

    # A YouTube video's title or an uploaded file's name.
    titles: list[Annotated[str, Field(max_length=500)]] = Field(
        max_length=limits.MAX_SONGS
    )


class TabFolderRequest(_Request):
    """The folder of Guitar Pro files to search for songs' tabs."""

    # An existing directory on this computer; null forgets the folder.
    folder: Annotated[str, Field(min_length=1, max_length=1000)] | None


class TabFromFolderRequest(_Request):
    """A file of the tab folder to import as a song's tab."""

    # The file's "id" from GET /api/tabs/{key}/matches.
    id: Annotated[str, Field(min_length=1, max_length=1000)]


def _Number(most):  # noqa: N802 (a type, read like one)
    """A finite number from 0 to `most`: an int or a float, never a string."""
    return Annotated[StrictInt | StrictFloat, Field(ge=0, le=most, allow_inf_nan=False)]


class LibraryFolderRequest(_Request):
    """The folder the songs are kept in: an absolute path, "" for the default."""

    folder: Annotated[str, Field(max_length=1000)]


def _plain_name(value):
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("no control characters in a name")
    return value


_SongName = Annotated[
    str, Field(max_length=stem_cache.NAME_MAX), AfterValidator(_plain_name)
]


class SongNamesRequest(_Request):
    """A song's artist and track as the user names them; "" for either goes
    back to the name found for it."""

    artist: _SongName
    track: _SongName


MAX_TAB_CHORDS = 5_000  # changes in a tab's chord track sent at once
ChordQuality = Literal["maj", "min", "5", "7", "min7", "maj7", "sus2", "sus4", "dim"]


class ChordTimesRequest(_Request):
    """A tab's chord track as placed on the song: [start s, root 0-11,
    quality] per change, rising (chord_timing.py moves each start)."""

    chords: list[
        tuple[
            Annotated[float, Field(ge=0, lt=86_400)],
            Annotated[int, Field(ge=0, le=11)],
            ChordQuality,
        ]
    ] = Field(min_length=1, max_length=MAX_TAB_CHORDS)

    @field_validator("chords")
    @classmethod
    def _rising(cls, chords):
        if any(b[0] <= a[0] for a, b in zip(chords, chords[1:], strict=False)):
            raise ValueError("chords must start one after another")
        return chords


class DemoRequest(_Request):
    """Take the demo song (demo.py, /api/demo), or say no to the page's offer."""

    action: Literal["install", "decline"]


class OptinRequest(_Request):
    """Turn on or off what needs the user's consent (optin.py, /api/optin)."""

    name: Literal[optin.YOUTUBE, optin.ROFORMER, optin.BEAT_MODEL, optin.LYRICS_WORDS]
    on: StrictBool


class CacheLimitRequest(_Request):
    """The stem cache's size limit, in GB, set from the preferences."""

    gb: Annotated[
        StrictInt | StrictFloat,
        Field(
            ge=stem_cache.LIMIT_GB_MIN,
            le=stem_cache.LIMIT_GB_MAX,
            allow_inf_nan=False,
        ),
    ]


class TabSettingsRequest(_Request):
    """How the page shows a song's tab. Only the fields sent change."""

    # Which track of the tab file to show (the page reads the file); null:
    # none chosen yet, the page picks one. Strict: true is not track 1.
    track: Annotated[StrictInt, Field(ge=0)] | None = None
    # A second track shown beside it (split view); null: one track only.
    second_track: Annotated[StrictInt, Field(ge=0)] | None = None
    # Whole beats to shift the tab against the song's detected beats.
    nudge_beats: Annotated[StrictInt, Field(ge=-64, le=64)] = 0
    # Places the user put in sync by hand (a right click on a beat): each the
    # tab's own time in ms and the song's time in seconds, at 100% tempo.
    anchors: Annotated[
        list[tuple[_Number(1e8), _Number(1e5)]],
        Field(max_length=32),
    ] = []


class LyricsFetchRequest(_Request):
    """Look the song's lyrics up; `retry`: also if none were found before."""

    retry: StrictBool = False


class LyricsSettingsRequest(_Request):
    """How a song's lyrics meet it. Only the fields sent change."""

    # Lines put in sync by hand (a right click on a line): each the line's
    # index and the song's time in seconds, at 100% tempo.
    anchors: Annotated[
        list[tuple[Annotated[StrictInt, Field(ge=0, le=2000)], _Number(1e5)]],
        Field(max_length=32),
    ] = []


class TabWordsRequest(_Request):
    """A tab's lyrics to time against the song's vocals: line by line, each
    with where the tab's own alignment puts it (seconds) or null."""

    class Line(_Request):
        text: Annotated[str, Field(max_length=500)]
        t: _Number(1e5) | None = None

    lines: Annotated[list[Line], Field(min_length=1, max_length=2000)]


class TabLyricsRequest(_Request):
    """A tab's lyrics as plain text, one line each, for a song without any."""

    lines: Annotated[
        list[Annotated[str, Field(max_length=500)]],
        Field(min_length=1, max_length=2000),
    ]


class InfoRequest(_Request):
    """A YouTube link whose title the page wants to show."""

    link: str

    @field_validator("link")
    @classmethod
    def _youtube_link(cls, link):
        return youtube_video_url(link)


class SearchRequest(_Request):
    query: str = Field(min_length=1, max_length=200)


def error_payload(exc: ValidationError):
    """The 400 body for the first validation error: {"error", "code", "params"}.

    A check of the app's (a JobError, kept as the ValueError's cause or raised
    as is) gives its own code, e.g. "song_too_long". Anything else pydantic
    rejects (a wrong type, an unknown field) is "invalid_field", with
    pydantic's English text as the detail: only a hand-made request gets it.
    """
    err = exc.errors()[0]
    cause = err.get("ctx", {}).get("error")
    for candidate in (cause, getattr(cause, "__cause__", None)):
        if isinstance(candidate, JobError):
            return candidate.to_dict()
    detail = err["msg"].removeprefix("Value error, ")
    field = ".".join(str(part) for part in err["loc"])
    return {
        "error": f"{field}: {detail}" if field else detail,
        "code": "invalid_field",
        "params": {"field": field, "detail": detail},
    }
