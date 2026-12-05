# Third-party notices

## BS-RoFormer model code

`src/stem_remover/roformer/model.py` is adapted (trimmed to inference with the
BS-RoFormer SW configuration) from
[openmirlab/bs-roformer-infer](https://github.com/openmirlab/bs-roformer-infer)
at commit `95c8de7b0b091d00f064d694bf916a21866c32f5`, which is based on
[lucidrains/BS-RoFormer](https://github.com/lucidrains/BS-RoFormer). Both are
under the MIT License:

```
MIT License

Copyright (c) 2023 Phil Wang
Copyright (c) 2025 OpenMIRLab

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## BS-RoFormer SW weights

The weights are **not** part of this repository. The app downloads them on
first use from
[enerjazzer/BS-ROFO-SW-Fixed](https://huggingface.co/enerjazzer/BS-ROFO-SW-Fixed)
(a re-upload; the original publisher's account no longer exists). Their license
is unknown: they are fetched by each user for local use and never redistributed.

## MMS forced-alignment weights

The lyrics' word timing uses Meta's MMS forced-alignment model as torchaudio
publishes it (MMS_FA, from "Scaling Speech Technology to 1,000+ Languages",
Pratap et al., 2023), under the CC-BY-NC 4.0 license. The weights are **not**
part of this repository: the app downloads them on first use from
dl.fbaipublicfiles.com and checks their SHA-256; they are never redistributed.
The model code in `src/stem_remover/wordsync/model.py` was written for this app
to match the checkpoint's layout (wav2vec 2.0); no torchaudio code is included.

## Beat This! beat tracker

`src/stem_remover/beats/model.py` is adapted (trimmed to inference with the
final0 checkpoint) from `beat_this/model/beat_tracker.py` and
`beat_this/model/roformer.py` of [CPJKU/beat_this](https://github.com/CPJKU/beat_this)
1.1.0 ("Beat This! Accurate beat tracking without DBN postprocessing",
Foscarin, Schlüter and Widmer, ISMIR 2024); its roformer.py is itself adapted
from [lucidrains/BS-RoFormer](https://github.com/lucidrains/BS-RoFormer) (MIT,
above). The chunked inference, the peak picking and the spectrogram settings in
`src/stem_remover/beats/__init__.py` follow its `inference.py`,
`model/postprocessor.py` and `preprocessing.py`. The code and the published
weights are under the MIT License:

```
MIT License

Copyright (c) 2024 Institute of Computational Perception, JKU Linz, Austria

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

The weights (81 MB) are not part of this repository: the app downloads them on
first use from CPJKU's server, or else from an identical copy on Hugging Face
(Audante/beat-this-final0), and checks their SHA-256. Its authors note that
some of the training data is copyrighted or under limited Creative Commons
licenses, and leave it to each user to judge whether that matters for their use.

## Signalsmith Stretch

`src/stem_remover/static/vendor/signalsmith-stretch/SignalsmithStretch.js` is the
npm release 1.3.2 of
[Signalsmith Stretch](https://signalsmith-audio.co.uk/code/stretch/) (JS/WASM),
which the browser preview uses to shift pitch in real time, with one change of
ours, marked `stem_remover` in the file: the worklet's loop that reads its list
of audio buffers failed with more than one buffer (it threw, and the node went
silent), and a song now reaches it as two. MIT License,
Copyright (c) 2022 Geraint Luff / Signalsmith Audio Ltd.; the full text is in
`LICENSE` next to it.

## alphaTab

`src/stem_remover/static/vendor/alphatab/alphaTab.min.js` is the npm
release 1.9.0 of [alphaTab](https://alphatab.net) (`@coderline/alphatab`), which
reads Guitar Pro files (`.gp3` to `.gp`) and draws the tablature view.
Mozilla Public License 2.0, Copyright (c) Daniel Kuschny and Contributors; the
full text is in `LICENSE` next to it, and `LICENSE.header` lists the libraries
it bundles (TinySoundFont and SFZero, MIT). The MPL applies to that file only:
it stays under the MPL, with one change of ours, marked `stem_remover` in it:
alphaTab centres a bar holding one beat as long as the bar, as written for a
whole rest; the condition (in the voice container's layout) now also requires
every such beat to be a rest, so a whole note stays on beat 1. The original
source is at <https://github.com/CoderLine/alphaTab>. Its license header asks that the
"alphaTab.net" mark it draws in rendered scores stay visible; this app keeps it.

## Bravura

`src/stem_remover/static/vendor/alphatab/font/Bravura.woff2`, the music font
alphaTab draws notes with, ships with alphaTab. SIL Open Font License 1.1,
Copyright (c) 2015 Steinberg Media Technologies GmbH; the license and the
font log are next to it.

## Socket.IO client

`src/stem_remover/static/vendor/socket.io/socket.io.min.js` is the release 4.8.4 of
the [Socket.IO](https://socket.io) browser client, which carries the jobs' progress
to the page. MIT License, Copyright (c) 2014-present Guillermo Rauch and Socket.IO
contributors; the full text is in `LICENSE` next to it.

## uv (in the installers)

The installers (`scripts/build_installer.py`) carry the release 0.13.12 of
[uv](https://github.com/astral-sh/uv), unchanged, which installs Python and the
locked packages and starts the app: `uv/` in the installed copy. Dual licensed
under the MIT License and the Apache License 2.0, Copyright (c) Astral Software
Inc.; both texts are in its repository.

## FFmpeg (in the installers)

The installers carry `ffmpeg` and `ffprobe` from [FFmpeg](https://ffmpeg.org),
unchanged, which the app runs as separate programs to read and write audio:
`tools/` in the installed copy. FFmpeg is a trademark of Fabrice Bellard.

- Windows: release 8.1.4, built by [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds)
  (`ffmpeg-n8.1.4-win64-lgpl-8.1`), under the GNU Lesser General Public License
  version 3; its text is `tools/FFMPEG-LICENSE.txt`. Source:
  <https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz>, and the build's scripts and the
  libraries it adds are in that repository at the same release.
- macOS: release 9.1, built by [Martin Riedl](https://ffmpeg.martin-riedl.de), with
  GPL components (x264, x265), so under the GNU General Public License version 3
  (<https://www.gnu.org/licenses/gpl-3.0.txt>). Source:
  <https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz>, and the build's scripts at
  <https://git.martin-riedl.de/ffmpeg/build-script>.

Their source can also be asked for by opening an issue in this project's repository.

## Fonts

`src/stem_remover/static/vendor/fonts/` holds the page's fonts, under the SIL Open
Font License 1.1, each license next to them: IBM Plex Mono (Copyright 2017 IBM Corp.,
`LICENSE-ibm-plex-mono.txt`), IBM Plex Sans Condensed (Copyright 2019 IBM Corp.,
`LICENSE-ibm-plex-sans-condensed.txt`) and Nunito Sans (Copyright 2016 The Nunito Sans
Project Authors, `LICENSE-nunito-sans.txt`), the Latin subsets as woff2, plus Nunito
Sans ExtraBold as TTF for the splash and the shortcut's icon.
