# Separation settings and what was measured

Why both models run at their defaults, and the ensemble and speed-up experiments that were dropped.


Separation settings stay at their defaults on purpose (measured on 60 s
excerpts, each model judged on the other's cached stems): Demucs `--shifts 2` gained
0.09 dB SDR for +23% time, `--overlap 0.5` 0.03 dB; BS-RoFormer `NUM_OVERLAP = 4` 0.10 dB
for twice the time. YouTube audio is separated as served (Opus/AAC): re-encoding it to
MP3 320 added noise 32-35 dB under the music.
Joining both models (MUSDB18-HQ test set, 50 songs x 60 s,
real stems; median SDR): RoFormer 12.05 dB, Demucs 8.46, the best blend (0.9 RoFormer)
12.10: +0.05 dB (bass +0.2) for running Demucs on every song too. Dropped. MUSDB is
non-commercial and stays out of the repo; its zip deflates the WAVs (no seeking).
Also tried and dropped (2026-11, RTX 5060 Ti / i7-11700K): batching BS-RoFormer's chunks
(+5% on the GPU for +0.8 GB VRAM, nothing on the CPU); Demucs under fp16 autocast (same
SDR, no clear speed-up); BS-RoFormer on the CPU with 16 threads (+7%) or bfloat16 (2x
slower).

## Quality by the numbers (2026-11-28)

RTX 5060 Ti, torch 2.14.1+cu130, Ground truth: 60 s from the
middle of 12 cached songs (BS-RoFormer stems, MP3 320, summed into the mix: its parts are known
exactly). Medians over songs. Caveat: BS-RoFormer re-separates its own stems here and scores too well (~20 dB);
compare its configurations with each other only. Demucs is judged on the other model's stems,
which define "other" differently (0.5 dB there): read its vocals, drums, bass and guitar.
No song had piano over -40 dBFS: piano is still unmeasured.

- **fp16 autocast vs float32 (BS-RoFormer on CUDA): keep fp16.** The two outputs differ by
  SI-SDR 54-64 dB from each other; every metric moves by at most 0.013 dB. float32 takes 13.6 s
  per 60 s against 7.9 s (1.7x).
- **"Without X": the sum of the other stems (what the app does) vs the mix minus X's stem.**
  Subtraction scored higher almost everywhere (SDR of the accompaniment):

  | removed | RoFormer sum | RoFormer subtract | Demucs sum | Demucs subtract |
  |---|---|---|---|---|
  | vocals | 28.63 | 30.88 | 18.04 | 19.55 |
  | drums | 26.11 | 27.22 | 15.41 | 16.53 |
  | bass | 25.11 | 26.21 | 15.39 | 15.12 |
  | guitar | 23.67 | 23.93 | 12.35 | 12.89 |
  | other | 25.94 | 27.55 | 14.67 | 14.66 |

  With Demucs the instrument left behind (SI-SIR) is the same both ways (vocals 31.1/31.1 dB):
  the gain is fewer artifacts in the rest (SI-SAR 18.2 -> 19.8). Not decided yet: here the mix is
  exactly the sum of the true stems; a real mix holds sound no stem has, which subtraction keeps.
  Confirm on real mixes (MUSDB18-HQ, `--musdb`) before changing what the app exports.
- **Rebuild** (SDR of the mix against the sum of all six estimates): RoFormer 31.5 dB
  (self-judged), Demucs 21.2 dB.
- Speed per 60 s: BS-RoFormer 7.9 s, Demucs 1.3 s.
