# Contributing

Thanks for helping. This page covers how to set up, what a change needs before it is
merged, and the rules that keep the app working. `CLAUDE.md` has the longer list of
gotchas; the `docs/adr/` folder explains why the big pieces are the way they are.

## Set up

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and ffmpeg on the `PATH`.

```bash
uv sync                       # installs the app and the dev tools
uv run pre-commit install     # ruff and the file checks run on every commit
uv run stem-remover           # serves the app at http://localhost:5000
```

The app keeps its jobs, stem cache, models and logs in the user cache folder (printed at
startup), never in the repo. Point `STEM_REMOVER_WORK_DIR` elsewhere to keep a test run
apart.

## Before you open a pull request

1. `uv run pytest`: the tests, including the browser harness
   (`tests/test_frontend.py`, needs Chrome or Edge and is skipped without them).
2. `uv run pytest -m slow` if you touched separation, mixing, pitch or tempo: these run
   Demucs and ffmpeg end to end (left out by default).
3. `uv run pre-commit run --all-files`.
4. Try the change in the app. To check the whole flow without network traffic, post a
   local file to `/api/process` (see `CLAUDE.md`). Don't run checks against YouTube.

CI runs ruff, the fast tests and the harness on Linux and Windows for every push and pull
request.

## Commits

- [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`,
  `docs:`, `build:`, `test:`, `refactor:`, `style:`.
- Small commits, each one passing the tests.
- Formatting-only commits go apart and are listed in `.git-blame-ignore-revs`.
- Code, comments, commits and docs are in English.
- A new dependency needs a reason in the commit message: what problem it solves.

## Rules that are easy to break

**Text.** The interface is in Spanish and English. The server never sends display text:
it sends a code and parameters, and `static/js/i18n.js` holds every visible string in
both languages (ADR 0002). `tests/test_i18n.py` fails when a code or key has no text.

**Security in the page.**
- The Content Security Policy allows no inline scripts or styles: no `style="…"`, no
  `on…=` attributes. Set values with `element.style` and text with `textContent`, never
  `innerHTML`.
- The page's script is `app.js` plus its parts in `static/js/app/`: classic scripts that
  share one global scope. A new part goes in `index.html` and in the harness, in the
  same order (a test checks it).
- Every POST from `app.js` goes through `postApi()`, which adds the header the server
  requires against cross-site requests.
- The harness runs `app.js` against hostile titles. When you add UI, add a check there and
  its line to the `required` list in `tests/test_frontend.py`.

**Audio.**
- Demucs writes `--float32 --clip-mode none`; peaks are handled once, after mixing.
- Transposition uses Rubber Band R2 "crisp" with the measured `_LATE_MS` offsets in
  `pitch.py`. If you change engine options, measure the table again.

**Model weights.** BS-RoFormer weights are downloaded on first use and have an unknown
license: never commit or redistribute them.

## Bigger changes

If a change alters how the app is built (a new model, a new endpoint flow, a new way to
store things), write an ADR in `docs/adr/`: context, decision, consequences. Copy the
shape of the existing ones and number it next.

## License

By contributing you agree that your contribution is released under the MIT license of
this project ([LICENSE](LICENSE)).
You also confirm that you wrote it or have the right to submit it under that license, and
that it adds nothing you have no right to publish (other people's songs, tabs, lyrics, images
or model weights). [LEGAL.md](LEGAL.md) applies to every contribution as to the rest of the
project: it comes with no warranty, and contributors are covered by its limits of liability.
