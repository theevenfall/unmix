# ADR 0001: BS-RoFormer SW as a second separation model

- Status: accepted; decision 1 superseded on 2026-11-01 (BS-RoFormer the default), then
  restored on 2026-12-04 for the public version: Demucs is the default again and BS-RoFormer
  is opt-in (`optin.ROFORMER`), off until the user accepts its notice, since its weights'
  licence is unknown
- Date: 2026-10-29

## Context

The app separated songs only with Demucs `htdemucs_6s`. BS-RoFormer SW gives the same six
stems (vocals, drums, bass, guitar, piano, other) and scores higher on vocals, drums and bass
on MVSEP (SDR 11.3 / 14.1 / 14.6; guitar 9.1, piano 7.8, other 8.7). The user listened to it
on MVSEP and preferred it. A spike (branch `spike/bs-roformer-sw`) measured it on an
RTX 3060 6 GB and reviewed the code that runs it.

Constraints found:

- The weights are a third-party re-upload (`enerjazzer/BS-ROFO-SW-Fixed`; the original
  account is gone) with an **unknown license**, published as a pickle checkpoint.
- The only inference code is `openmirlab/bs-roformer-infer`: MIT, small, one maintainer, no
  longer on PyPI. Its loop keeps the whole song and two full-length accumulators on the GPU:
  about 260 MB of VRAM per minute, so 10 minutes nearly fill 6 GB and the app's 30-minute
  limit cannot fit.
- The model works at 44.1 kHz and does not resample (YouTube audio is 48 kHz).

## Decision

1. **Demucs stays the default**; BS-RoFormer is chosen per job (`"model"` in the API, a
   selector in the console).
2. **Vendor the network code** (`roformer/model.py`, ~250 lines) instead of depending on the
   library from git. Only the standard trunk and MLP mask heads are kept. Module names stay
   identical because they are the checkpoint's keys. A strict load and a bit-for-bit
   comparison with the library's output checked the result.
3. **Own the chunk loop** (`roformer/separate.py`): the same overlap-add, but only the
   current chunk goes to the GPU. VRAM is a fixed ~2.2 GB for any length. RAM is about
   1.4 GB + 0.31 GB/min, on par with Demucs.
4. **Download the weights on first use** from a pinned revision, verify size and SHA-256,
   load the pickle once with `weights_only=True`, convert to safetensors and only ever load
   that. The weights are never committed or redistributed.
5. **Run it as a subprocess**, like Demucs, so crashes stay isolated, cancelling is a kill
   and memory is freed per song.
6. **Separate cache keys per model.** Demucs keys are unchanged, so existing caches keep
   working.

## Consequences

- One more model to maintain: torch or `rotary-embedding-torch` API changes can break the
  vendored code. A strict load of the real weights catches them, and so does the test that
  pins the state-dict layout.
- Upstream fixes don't arrive on their own. They are unlikely to matter: the architecture
  must match frozen weights.
- The weights' license is a known open risk; the README states it.
- `pitch._LATE_MS` was measured on Demucs stems. Re-measured on two RoFormer songs
  (2026-10-30), what remains after it is within ±1 ms, at worst −3.5 ms at −5 semitones.
  That is far below audible, so both models share the table.
