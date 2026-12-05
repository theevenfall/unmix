"""The stems htdemucs_6s produces, and the names users may call them by."""

from dataclasses import dataclass, field

from .errors import InvalidInstrumentError, InvalidMixError

STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")

_ALIASES = {
    "vocal": "vocals",
    "voice": "vocals",
    "voices": "vocals",
    "voz": "vocals",
    "voces": "vocals",
    "drum": "drums",
    "bateria": "drums",
    "batería": "drums",
    "bajo": "bass",
    "guitarra": "guitar",
    "otros": "other",
    "acompañamiento": "other",
}


def normalize_stem(name: str) -> str:
    """Map an English/Spanish alias to its Demucs stem name, or raise."""
    key = (name or "").strip().lower()
    stem = _ALIASES.get(key, key)
    if stem not in STEMS:
        options = ", ".join(STEMS)
        raise InvalidInstrumentError(
            f"Unknown instrument: '{name}'. Options: {options}.",
            code="unknown_instrument",
            name=str(name),
            options=options,
        )
    return stem


MIN_GAIN_DB = -60.0
MAX_GAIN_DB = 12.0


@dataclass(frozen=True)
class MixPlan:
    """How to rebuild a song from its stems: which ones to leave out, and a
    gain in dB per stem (the faders; 0 dB = unchanged). "Solo" is leaving out
    every stem but one."""

    exclude: frozenset = frozenset()
    gains_db: dict = field(default_factory=dict)

    @classmethod
    def build(cls, exclude=(), gains_db=None):
        """Normalize names (aliases allowed) and reject plans that make no sense.
        A plan that keeps every stem as it is stays valid: the export still
        carries the inserts, pans or loop (always export)."""
        excluded = frozenset(normalize_stem(name) for name in exclude)
        gains = {}
        for name, db in (gains_db or {}).items():
            stem = normalize_stem(name)
            db = float(db)
            if not MIN_GAIN_DB <= db <= MAX_GAIN_DB:
                raise InvalidMixError(
                    f"Gain out of range for {stem}: {db:g} dB "
                    f"({MIN_GAIN_DB:g} to +{MAX_GAIN_DB:g}).",
                    code="gain_out_of_range",
                    stem=stem,
                    db=db,
                    min=MIN_GAIN_DB,
                    max=MAX_GAIN_DB,
                )
            if db != 0 and stem not in excluded:
                gains[stem] = db
        if len(excluded) == len(STEMS):
            raise InvalidMixError(
                "Every channel is muted: nothing is left.", code="all_muted"
            )
        return cls(excluded, gains)

    def kept(self):
        return [s for s in STEMS if s not in self.exclude]

    def gain(self, stem):
        """Linear gain for a kept stem."""
        return 10 ** (self.gains_db.get(stem, 0.0) / 20)

    def suffix(self):
        """How result files are named: "SOLO VOCALS", "NO BASS+GUITAR", "REMIX",
        or "" when the stems are all kept as they are (only the key or the
        tempo changes)."""
        kept = self.kept()
        if len(kept) == 1:
            return f"SOLO {kept[0].upper()}"
        if self.exclude:
            return "NO " + "+".join(s.upper() for s in STEMS if s in self.exclude)
        return "REMIX" if self.gains_db else ""
