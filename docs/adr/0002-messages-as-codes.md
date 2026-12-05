# ADR 0002: The server sends codes; the browser writes the text

- Status: accepted
- Date: 2026-10-30

## Context

The interface must be available in Spanish and English. The server produced every message
the user saw, in Spanish: errors such as "Demasiado larga: 45 min", progress such as
"Separando 1/3: …", and summaries of failed songs. Its logs mixed Spanish and English.

## Decision

1. **The server never sends display text.** Every user-facing error and progress event
   carries a stable `code` and the `params` its text needs:
   `{"code": "song_too_long", "params": {"minutes": 45, "max": 30}}`.
   - It also sends an English `error`/`message`, for the server log, API clients and as a
     fallback.
   - `JobError` requires a code; `to_dict()` is the JSON shape.
   - HTTP errors, pydantic rejections included, use the same shape.
2. **The browser holds the text.** `static/js/i18n.js` has every string in `es` and `en`.
   - Entries with data are functions, so each language builds its own sentence (word order,
     plurals).
   - The page starts in the browser's language and has an ES | EN selector.
3. **Tests keep the catalog complete.**
   - `tests/test_i18n.py` reads the sources: every code the server can send, every key
     `app.js` uses and every `data-i18n` key in the page exist in both languages.
   - The browser harness checks that both languages have the same keys.

## Consequences

- Translations live in one place, and changing the language mid-job only affects messages
  that arrive afterwards. Lines already in the log stay as they were written.
- Tests assert codes and params instead of phrases, so rewording a message no longer breaks
  them.
- Adding a server message means adding a code here and its text in both languages; the
  tests fail until both exist.
- Third-party text (yt-dlp, ffmpeg, pydantic details) travels as a `detail` param and is shown
  untranslated.
