# UnMIX

[English](#english) · [Español](#español) · User manual: [English](MANUAL.md) · [Español](MANUAL.es.md)

> **Legal notice:** UnMIX is free, non-profit software, provided as is, with no warranty of
> any kind, and its author takes no responsibility for how it is used. Use it only with music
> you have the rights to, and respect copyright and each website's terms of service. The full
> notice is in [LEGAL.md](LEGAL.md): by installing or using UnMIX you accept it, and the app
> asks you to accept it before its first use.
>
> **Aviso legal:** UnMIX es un programa gratuito y sin fines de lucro, que se ofrece tal como
> está, sin garantía de ningún tipo, y su autor no se hace responsable del uso que se le dé.
> Usalo solo con música sobre la que tengas derechos, y respetá los derechos de autor y las
> condiciones de cada sitio. El aviso completo está en [LEGAL.md](LEGAL.md): al instalar o usar
> UnMIX lo aceptás, y la app te pide aceptarlo antes de usarla por primera vez.

---

## English

A local web app for musicians who want to practice along with a song without the original
instrument. It takes your own audio files (or, if you turn it on, audio from YouTube), splits it into six
stems with [Demucs](https://github.com/facebookresearch/demucs) (`htdemucs_6s`) or
BS-RoFormer SW, and gives
you back the song rebuilt your way.

### Features

- **Two separation models:** Demucs (default, MIT licence), or BS-RoFormer SW, which
  scores higher on vocals, drums and bass in published benchmarks but is about 5x slower.
  RoFormer is optional and off until you accept its notice in the preferences (its
  third-party weights have an unknown licence); it then downloads them (~700 MB) the first
  time it runs and is meant for an NVIDIA GPU (fixed ~2.2 GB of VRAM).
- **Optional AI models:** beats from Beat This! (81 MB) and word-by-word lyrics from Meta's
  MMS (1.3 GB, non-commercial licence) are off too until you accept each one's notice;
  nothing is downloaded before that. See section 9 of the [legal notice](LEGAL.md).
- **Sources:** import local audio (mp3, wav, flac, ogg, opus, m4a, aac); optionally, search YouTube from the app or paste a link.
  YouTube is off until you turn it on in Preferences › Programa, which asks you to accept
  section 7 of the [legal notice](LEGAL.md) first; the server refuses YouTube while it is off.
- **Mixing console:** mute, solo and a fader (−60 to +12 dB) per stem — vocals, drums,
  bass, guitar, piano, other — with real level meters.
- **Transpose:** −5 to +5 semitones for every stem but the drums, at the same tempo and
  locked to the beat (Rubber Band, formants preserved).
- **Tempo:** 25% to 200% speed without changing the key, shown in BPM.
- **Preview:** once a song is separated, ▶ plays it across the top of the window, with
  its waveform, its parts and a counter; the console works live (mute, solo, faders). Click the
  waveform to jump, drag on it to loop a section. Key and tempo changes are heard at once (done in the browser, without
  stopping). Exports always use the server's Rubber Band,
  so the exported key can sound slightly different from the preview.
- **Keyboard:** Space plays and pauses, ←/→ move one bar, Home goes back to the start, L loops,
  K toggles the click, C the count-in, [ ] change the tempo, − + the key and
  , . go to the part before or after (hover the player to see them). While a job runs, the tab title shows its progress.
- **Chords and parts:** each song's chords are recognized from its stems (major, minor or
  power chord) and named along the waveform, under the counter and above the tab's bars,
  transposed as heard. The song is split into parts (A B A B C B: the letter that comes
  back is usually the chorus); a click on one loops it. *CHORDS*, beside the console, shows
  the chord playing in large type with its guitar shape, the next three, and the beats left
  until the change; under it, the song part by part like a song book, where you can name
  the parts (Verse, Chorus…). It suggests a capo when one turns barre chords into open
  ones, and then shows the shapes to play. The tab view (*TAB*, same place) comes in sepia, grey, slate or white paper.
  Both are guesses from the audio: busy passages can fool them.
- **Speed trainer:** with a section looped, *Train ↑* raises the tempo 5% at every pass of
  the loop, up to the song's own speed: start a hard passage slow and let it come up to speed.
- **Library:** the ✕ of a separated song deletes it from the library (its stems and every
  transposed copy), after asking.
- **Reload-proof:** reloading the page (or closing and reopening it) keeps the console,
  each song's tick and own settings, and the pending links; a job that was running is
  followed again, with its progress and Cancel. Pending *files* can't be kept by the
  browser, so leaving with some asks first.
- **Metronome and count-in:** the preview finds each song's beats, tempo and key from its
  stems (about a second, once). *Click* ticks on the song's own beats, following loops and
  tempo changes; *Count 4* plays four clicks before the music so you can come in on the
  beat. The tempo and key shown are the
  ones you hear, after a key or tempo change.
- **Tabs:** *TAB* (above the console) swaps it for the song's guitar or bass tab, drawn like
  Guitar Pro (tablature with rhythm): import the song's Guitar Pro file (.gp3, .gp4, .gp5,
  .gpx or .gp) and it lines itself up with the audio. The bar being played is shaded and
  kept in view, clicking a note jumps there, and ±1 beat or bar fixes the timing if needed.
  It follows key and tempo changes. ◀ ▶ move between the tracks, and *Two tracks* shows
  another one beside it (rhythm 1 and 2, say), both following the song. Until you pick
  one, the track shown is the one that sounds most like the guitar (or bass) stem.
  *Folder…* points the app at a folder where you keep Guitar Pro files: each song without
  a tab looks for its own there by title and artist, loads a sure match by itself and
  offers the best few otherwise.
- **Two steps:** *Separate* downloads and splits the pending songs (the slow part, once
  per song; separated songs are cached). *Export* builds a ZIP from the separated songs
  you select (by artist, opening one to see its songs, or in a list of every song; click,
  Ctrl + click or Shift + click; a right click opens the song's actions:
  listen, rename, add to the playlist, export, delete), in seconds, as often as you like;
  exported songs are unselected and marked, so
  you don't export them twice by mistake. Songs separated before are listed when the page
  opens, and the progress bar follows each song while it is separated.
- **Settings per song:** the console applies to every song by default. Switch it to *This
  song* and click a separated song to give it its own mute, solo, faders, key and tempo.
- **Export:** *Mix* (one file per song, built from the console) or *Stems* (all six as
  separate files), as MP3 320 kbps, in a ZIP named
  after what it holds (a single file downloads as itself).
  The export panel lists the file each selected song will produce before you export.
- **Batch:** up to 20 songs per job, with live progress; the GPU is used automatically.
- **Spanish or English:** the interface follows your browser's language; switch it in
  Preferences › General.

### Easy install (Windows and Mac)

Download the installer from the [latest release](https://github.com/theevenfall/unmix/releases/latest)
and open it: no terminal, no administrator.

- **Windows 10/11 (64-bit):** `UnMIX-<version>-setup.exe`. It installs into your user
  folder, then downloads Python and the separation libraries (about 3 GB, a few minutes)
  and leaves UnMIX in the Start menu. The installer is not signed, so Windows may show
  *Windows protected your PC*: click *More info* › *Run anyway*. Uninstall it from
  Settings › Apps: it asks whether to delete your library too.
- **macOS 14 or later, Apple silicon:** `UnMIX-<version>-macOS.dmg`. Open it and drag
  UnMIX to Applications. The app is not signed by Apple: the first time, macOS refuses to
  open it; go to System Settings › Privacy & Security and click *Open Anyway*. The first
  start downloads Python and the libraries (about 1 GB). To uninstall it, open *Uninstall
  UnMIX* from the same .dmg (dragging the app to the Trash leaves its downloads behind).
  Never tried on a real Mac yet.

The rest of this section is for running it from the source code (and for Linux).

### Requirements

| | Windows | Linux / macOS |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) (installs Python 3.12 and dependencies) | `winget install astral-sh.uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| ffmpeg on `PATH` | `winget install Gyan.FFmpeg` | `sudo apt install ffmpeg` / `brew install ffmpeg` |

**GPU (optional):** the app picks an NVIDIA GPU (CUDA), then an Apple Silicon GPU (MPS),
then the CPU, and the header shows which one it uses. NVIDIA needs an RTX 20 series or
newer with driver 580+ (CUDA 13.0). On the CPU, Demucs takes about as long as the song;
BS-RoFormer about ten times as long. On a Mac only Demucs is offered, on the GPU (MPS);
BS-RoFormer would run on the CPU there, since MPS lacks the complex numbers it needs.
Set `STEM_REMOVER_DEVICE=cpu` (or `cuda`, `mps`) to force one; if it is not available,
the server says so and does not start.

**Intel Macs** are best effort: PyTorch stopped at 2.2.2 for them, a version with known
security advisories (pip-audit lists 24, among them CVE-2025-32434 in `torch.load`). The
app verifies every model file's SHA-256 before loading it, which keeps that out of reach,
but nothing newer can be installed there.

### Install

```bash
git clone https://github.com/theevenfall/unmix.git
cd unmix
uv sync          # or ./install.sh on Linux/macOS
```

`uv sync` creates `.venv/` inside the project with the exact versions in `uv.lock`,
including PyTorch with CUDA on Windows/Linux. Nothing is installed system-wide; delete
`.venv/` to uninstall. Open a new terminal after installing uv so it is on `PATH`.

### Run

```bash
run_web.bat            # Windows; ./run_web.sh on Linux/macOS
```

The launcher starts the server and opens the page in a window of its own (Chrome or Edge in
app mode, else your default browser); run it again while it is running and it only opens the
page. Closing its console stops the server. On Windows, make an "UnMIX 1.0" shortcut on the
Desktop and in the Start menu once (run it again if you move the folder):

```bash
uv run python -m scripts.make_shortcut
```

The launcher listens on a port of its own, picked at random the first time and kept in
`settings.json` in the work folder (the page's saved settings belong to the port, so it
stays the same), apart from the 5100 development servers use. `uv run stem-remover` starts
the server on 5100 without opening anything: then open <http://localhost:5100>. The server only listens on
`127.0.0.1`; it is not meant to be reached from other devices.

### macOS

macOS 14 (Sonoma) or later on Apple silicon; Intel Macs are best effort (see above). Only
Demucs is offered. Nobody on the project has a Mac: CI runs the tests on macOS, but the app
itself has not been tried on one yet. If you try it, please say how it went in an issue.

1. Install [Homebrew](https://brew.sh), then `brew install ffmpeg`, and
   [uv](https://docs.astral.sh/uv/).
2. Get the code with `git clone` (above). A ZIP downloaded from the browser is marked as
   coming from the Internet, and macOS won't run its scripts; if you used one, run
   `xattr -dr com.apple.quarantine unmix` on the folder first.
3. `./install.sh`, then `./run_web.sh` to start it from the Terminal.
4. For an app you can open from Launchpad or the Dock, run
   `uv run python -m scripts.make_shortcut`: it makes "UnMIX 1.0" in `~/Applications`
   (again if you move the folder). It opens the page in Chrome or Edge as an app window if
   either is installed, else in your default browser, and stops when the page is closed.

### Demo song

With an empty library, UnMIX offers once to download a demo: "Mind on The Run" by The
Evenfall, already separated, with its tab and its cover (about 77 MB, from this project's
GitHub release). Nothing is downloaded unless you say yes; you can also get it later from
Preferences › Program. The download is checked (size and SHA-256) before it goes into the
library. The song is not part of UnMIX nor covered by its licence: it is © The Evenfall, all
rights reserved, and you may use it only inside UnMIX for your own practice
([DEMO-LICENSE.md](DEMO-LICENSE.md)).

### Speed

Measured on an RTX 5060 Ti and an i7-11700K (8 cores), per minute of song:

| | GPU (CUDA) | CPU only |
|---|---|---|
| Separate with Demucs | ~1.5 s | ~14 s |
| Separate with BS-RoFormer | ~8.5 s | ~3.5 min |
| Change key or tempo in the preview | instant | instant |
| Export with a new key / tempo / both (4-minute song) | ~13 / 8 / 20 s | same |

The model loads once per job (~4-6 s), while the first song downloads. BS-RoFormer is
the default: slower, but it separates more cleanly. Without an NVIDIA GPU, pick Demucs.

The HTTP API the page uses is described in [docs/API.md](docs/API.md).

### Troubleshooting

- **Check the GPU:** `uv run python -m scripts.check_gpu`.
- **`invalid peer certificate: UnknownIssuer`:** an antivirus with HTTPS scanning (Avast,
  Kaspersky…) is intercepting downloads. Use `uv sync --system-certs` or set
  `UV_SYSTEM_CERTS=1`.
- **Commands or git hooks freeze on Windows:** antivirus shields (e.g. Avast ransomware
  shield) can block freshly built executables. Exclude the project folder and
  `%USERPROFILE%\.cache\pre-commit`, then reboot to release stuck processes.
- **YouTube stopped working:** update yt-dlp with
  `uv lock --upgrade-package yt-dlp --upgrade-package yt-dlp-ejs` and `uv sync`.
- **Port in use:** the server says so and does not start (often an older stem-remover
  is still running: stop it). To use another port, set `STEM_REMOVER_PORT=5101`. The
  launcher picks another port itself when another program took its own.
- **ffmpeg not found:** the server checks for `ffmpeg` and `ffprobe` when it starts and
  stops with that message. Install ffmpeg (see Requirements) and open a new terminal.
- **Limits:** 20 songs per job, 30 min per song, 100 min per job, 2 GiB per upload.
- **Disk used by the cache:** separated stems are kept (up to 8 GB) so a song is split only
  once; the server prints where when it starts. Past the cap, transposed or slowed copies go
  first (they render again in seconds), then the songs used least recently. Change the cap
  with `STEM_REMOVER_CACHE_GB`, or delete the `stems` folder to empty it.
- **Demucs weights:** downloaded once (~55 MB) on the first separation, to torch's cache
  (`~/.cache/torch/hub`, or `TORCH_HOME`). Demucs loads them as a pickle, which can run code,
  so the server checks their SHA-256 before the first separation of each run, and downloads
  them again if they don't match.
- **BS-RoFormer weights:** downloaded once to the `models` folder next to `stems` (or to
  `STEM_REMOVER_MODELS_DIR`), checked by SHA-256 and converted to safetensors. Delete the
  folder to free ~700 MB; it is downloaded again the next time you pick RoFormer.
- **Logs:** the server writes to the console and to `logs/stem-remover.log` in the work
  folder (printed at startup). `STEM_REMOVER_LOG_LEVEL=DEBUG` writes more.

### Development

Every push and every pull request runs ruff, the fast tests and the browser
harness on Linux and Windows (GitHub Actions, with PyTorch's CPU build).

```bash
uv run pre-commit install
uv run pytest           # the tests, browser harness included (Demucs end to end left out)
uv run pytest -m slow   # Demucs and ffmpeg end to end, a few minutes
```

Code lives in `src/stem_remover/`. [CONTRIBUTING.md](CONTRIBUTING.md) covers what a change
needs; `CLAUDE.md` has the full list of gotchas and `docs/adr/` the design decisions.

### License

Using UnMIX is subject to its legal notice, [LEGAL.md](LEGAL.md) (no warranty, no liability,
your responsibility for what you process); the app shows it and asks you to accept it before
its first use and whenever it changes.

This project's code is MIT ([LICENSE](LICENSE)). It uses
[Demucs](https://github.com/facebookresearch/demucs) (Meta AI Research, MIT),
[yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense) and
[pedalboard](https://github.com/spotify/pedalboard) (Spotify; GPLv3, as it bundles Rubber
Band); the tab view uses [alphaTab](https://alphatab.net) (MPL-2.0, with a small patch marked `stem_remover`; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).
Personal use is unaffected; if you distribute the app bundled with its dependencies
(an installer, an executable), that bundle falls under the GPLv3.

The BS-RoFormer network code is adapted from MIT-licensed projects
([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). Its **weights are not included**: their
license is unknown (they are a re-upload of a community model), so the app downloads them for
your local use and they must not be redistributed.

---

## Español

Una app web local para músicos que quieren practicar con una canción sin el instrumento
original. Usa tus propios archivos de audio (o, si lo activás, audio de YouTube), lo separa en seis
stems con [Demucs](https://github.com/facebookresearch/demucs) (`htdemucs_6s`) o
BS-RoFormer SW, y te
devuelve la canción armada a tu gusto.

### Funciones

- **Dos modelos de separación:** Demucs (por defecto, licencia MIT), o BS-RoFormer SW, que
  mide mejor en voz, batería y bajo en benchmarks publicados pero es unas 5 veces más lento.
  RoFormer es opcional y viene apagado hasta que aceptes su aviso en las preferencias (sus
  pesos de terceros tienen licencia desconocida); recién ahí baja sus pesos (~700 MB) la
  primera vez que se usa, y está pensado para GPU NVIDIA (usa ~2,2 GB de VRAM fijos).
- **Modelos de IA opcionales:** el pulso con Beat This! (81 MB) y la letra palabra por
  palabra con MMS de Meta (1,3 GB, licencia no comercial) también vienen apagados hasta que
  aceptes el aviso de cada uno; antes no se baja nada. Ver la sección 9 del
  [aviso legal](LEGAL.md).
- **Fuentes:** importar audio local (mp3, wav, flac, ogg, opus, m4a, aac); opcionalmente, buscar en YouTube desde la app o pegar un
  enlace. YouTube viene apagado hasta que lo actives en Preferencias › Programa, que primero te
  pide aceptar la sección 7 del [aviso legal](LEGAL.md); mientras está apagado el servidor lo rechaza.
- **Consola de mezcla:** mute, solo y un fader (−60 a +12 dB) por stem — voz, batería,
  bajo, guitarra, piano, otros — con medidores de nivel reales.
- **Transponer:** de −5 a +5 semitonos todos los stems menos la batería, sin cambiar el
  tempo y pegados al ritmo (Rubber Band, con preservación de formantes).
- **Tempo:** del 25 % al 200 % de la velocidad sin cambiar el tono, mostrado en BPM.
- **Escuchar:** una vez separada la canción, ▶ la reproduce en el panel junto a la consola,
  con su forma de onda y un contador; la consola funciona en vivo (mute, solo, faders). Un
  clic en la onda salta a ese punto, arrastrar marca una sección para el loop. Los cambios de tono y de tempo se oyen al instante (los
  hace el navegador, sin cortar). Al exportar siempre se usa
  Rubber Band en el servidor, así que el tono exportado puede sonar apenas distinto.
- **Teclado:** Espacio reproduce y pausa, ←/→ mueven un compás, Inicio vuelve al principio, L hace
  loop, K prende el clic, C la cuenta, [ ] cambian el tempo y − + el tono (pasá el
  mouse por el reproductor para verlos). Mientras corre un trabajo, el título de la pestaña
  muestra su avance.
- **Entrenador de velocidad:** con una sección en loop, *Entrenar ↑* sube el tempo 5 % en cada
  vuelta, hasta la velocidad original: empezá un pasaje difícil lento y dejá que llegue solo.
- **Biblioteca:** el ✕ de una canción separada la borra de la biblioteca (sus stems y todas
  sus copias transpuestas), después de preguntar.
- **A prueba de recargas:** recargar la página (o cerrarla y volver a abrirla) conserva la
  consola, la selección y los ajustes de cada canción, y los links pendientes; un trabajo que
  estaba en curso se vuelve a seguir, con su avance y Cancelar. Los *archivos* pendientes
  el navegador no los puede guardar, así que al salir con alguno pregunta antes.
- **Metrónomo y cuenta:** al escuchar, se detectan el pulso, el tempo y la tonalidad de la
  canción a partir de sus stems (alrededor de un segundo, una sola vez). *Clic* marca los
  pulsos de la propia canción, también en loop y con otro tempo; *Cuenta 4* da cuatro clics
  antes de que arranque la música para entrar a tiempo. El tempo y la tonalidad que se muestran son los que suenan, con el
  cambio de tono o de tempo aplicado.
- **Tablaturas:** *TAB* (arriba de la consola) la cambia por la tablatura de guitarra o de
  bajo de la canción, dibujada como en Guitar Pro (tab con ritmo): importá el archivo de
  Guitar Pro de la canción (.gp3, .gp4, .gp5, .gpx o .gp) y se alinea solo con el audio. El
  compás que suena queda sombreado y a la vista, un clic en una nota salta ahí, y ±1 tiempo
  o compás corrige si hace falta. Sigue los cambios de tono y de tempo. ◀ ▶ pasan de una
  pista a otra, y *Dos pistas* muestra otra al lado (por ejemplo rítmica 1 y 2), las dos
  siguiendo la canción. Mientras no elijas una, se muestra la que más se parece al stem
  de guitarra (o de bajo). *Carpeta…* le indica a la app una carpeta donde guardás
  archivos de Guitar Pro: cada canción sin tablatura busca la suya ahí por título y
  artista, carga sola la que coincide seguro y si no te ofrece las más parecidas.
- **Dos pasos:** *Separar* descarga y separa las canciones pendientes (lo lento, una vez
  por canción; las separadas quedan en caché). *Exportar* arma un ZIP con las separadas que
  selecciones (por artista, abriendo uno para ver sus canciones, o en la lista de todas; clic,
  Ctrl + clic o Mayús + clic; el clic derecho abre las acciones de la
  canción: escuchar, renombrar, agregar a la lista, exportar, borrar), en segundos y las
  veces que quieras; las exportadas salen de la selección y quedan marcadas, para no exportarlas dos veces sin querer. Las canciones separadas antes
  aparecen al abrir la página, y la barra de progreso sigue cada canción mientras se separa.
- **Ajustes por canción:** por defecto la consola vale para todas las canciones. En *Esta
  canción*, un clic en una canción separada le da sus propios mute, solo, faders, tono y
  tempo.
- **Exportar:** *Mezcla* (un archivo por canción, armado desde la consola) o *Stems* (los
  seis por separado), en MP3 320 kbps, en un ZIP
  con el nombre de lo que
  contiene. El panel de exportación muestra antes el archivo que va a salir de cada
  canción seleccionada.
- **Lotes:** hasta 20 canciones por trabajo, con progreso en vivo; usa la GPU
  automáticamente.
- **Castellano o inglés:** la interfaz sigue el idioma del navegador; se cambia en
  Preferencias › General.

### Instalación fácil (Windows y Mac)

Descargá el instalador de la [última versión](https://github.com/theevenfall/unmix/releases/latest)
y abrilo: sin terminal y sin administrador.

- **Windows 10/11 (64 bits):** `UnMIX-<versión>-setup.exe`. Se instala en tu carpeta de
  usuario, descarga Python y las bibliotecas de separación (unos 3 GB, unos minutos) y deja
  UnMIX en el menú Inicio. El instalador no está firmado, así que Windows puede mostrar
  *Windows protegió su PC*: hacé clic en *Más información* › *Ejecutar de todas formas*. Se
  desinstala desde Configuración › Aplicaciones, que pregunta si borrar también tu biblioteca.
- **macOS 14 o posterior, Apple silicon:** `UnMIX-<versión>-macOS.dmg`. Abrilo y arrastrá
  UnMIX a Aplicaciones. La app no está firmada por Apple: la primera vez macOS no la deja
  abrir; andá a Configuración del Sistema › Privacidad y seguridad y hacé clic en *Abrir
  igualmente*. El primer arranque descarga Python y las bibliotecas (cerca de 1 GB). Para
  desinstalarlo, abrí *Uninstall UnMIX* del mismo .dmg (arrastrar la app a la Papelera deja
  sus descargas). Todavía no se probó en una Mac real.

El resto de esta sección es para usarlo desde el código fuente (y para Linux).

### Requisitos

| | Windows | Linux / macOS |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) (instala Python 3.12 y las dependencias) | `winget install astral-sh.uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| ffmpeg en el `PATH` | `winget install Gyan.FFmpeg` | `sudo apt install ffmpeg` / `brew install ffmpeg` |

**GPU (opcional):** la app elige una GPU NVIDIA (CUDA), si no una GPU de Apple Silicon
(MPS), si no la CPU, y el encabezado muestra cuál usa. NVIDIA necesita una serie RTX 20 o
más nueva con driver 580+ (CUDA 13.0). En CPU, Demucs tarda más o menos lo que dura la
canción; BS-RoFormer, unas diez veces más. En Mac solo se ofrece Demucs, en la GPU (MPS);
BS-RoFormer correría ahí en la CPU, porque MPS no tiene los números complejos que usa.
Con `STEM_REMOVER_DEVICE=cpu` (o `cuda`, `mps`) se fuerza uno; si no está disponible, el
servidor lo dice y no arranca.

**Las Mac con Intel** funcionan sin garantías: PyTorch llegó solo hasta la 2.2.2 para ellas,
una versión con avisos de seguridad conocidos (pip-audit lista 24, entre ellos
CVE-2025-32434 en `torch.load`). La app verifica el SHA-256 de cada archivo de modelo antes
de cargarlo, lo que deja eso fuera de alcance, pero ahí no se puede instalar nada más nuevo.

### Instalación

```bash
git clone https://github.com/theevenfall/unmix.git
cd unmix
uv sync          # o ./install.sh en Linux/macOS
```

`uv sync` crea `.venv/` dentro del proyecto con las versiones exactas de `uv.lock`,
incluido PyTorch con CUDA en Windows/Linux. No instala nada en el sistema; para
desinstalar, borrá `.venv/`. Después de instalar uv, abrí una terminal nueva para que
esté en el `PATH`.

### Uso

```bash
run_web.bat            # Windows; ./run_web.sh en Linux/macOS
```

El lanzador arranca el servidor y abre la página en una ventana propia (Chrome o Edge en modo
app; si no hay, tu navegador por defecto); si lo volvés a abrir mientras corre, solo abre la
página. Cerrar su consola para el servidor. En Windows, creá una vez un acceso directo
"UnMIX 1.0" en el Escritorio y en el menú Inicio (volvé a correrlo si movés la carpeta):

```bash
uv run python -m scripts.make_shortcut
```

El lanzador escucha en un puerto propio, elegido al azar la primera vez y guardado en
`settings.json` en la carpeta de trabajo (lo que la página guarda depende del puerto, así que
no cambia), aparte del 5100 que usan los servidores de desarrollo. `uv run stem-remover`
arranca el servidor en el 5100 sin abrir nada: después abrí <http://localhost:5100>. El servidor solo escucha en
`127.0.0.1`; no está pensado para usarse desde otros dispositivos.

### macOS

macOS 14 (Sonoma) o posterior en Apple silicon; las Mac con Intel, sin garantías (ver
arriba). Solo se ofrece Demucs. Nadie en el proyecto tiene una Mac: la CI corre los tests
en macOS, pero la app todavía no se probó en una. Si la probás, contá cómo te fue en un
issue.

1. Instalá [Homebrew](https://brew.sh), después `brew install ffmpeg`, y
   [uv](https://docs.astral.sh/uv/).
2. Bajá el código con `git clone` (arriba). Un ZIP descargado con el navegador queda marcado
   como bajado de Internet y macOS no ejecuta sus scripts; si usaste uno, corré antes
   `xattr -dr com.apple.quarantine unmix` sobre la carpeta.
3. `./install.sh`, y después `./run_web.sh` para arrancarla desde la Terminal.
4. Para tener una app que se abra desde el Launchpad o el Dock, corré
   `uv run python -m scripts.make_shortcut`: crea "UnMIX 1.0" en `~/Applications` (de nuevo
   si movés la carpeta). Abre la página en Chrome o Edge como ventana de app si alguno está
   instalado, si no en tu navegador predeterminado, y se cierra cuando se cierra la página.

### Canción de demostración

Con la biblioteca vacía, UnMIX ofrece una vez descargar una demo: "Mind on The Run" de The
Evenfall, ya separada, con su tablatura y su tapa (unos 77 MB, de la publicación del proyecto
en GitHub). No se descarga nada si no decís que sí; también podés bajarla después desde
Preferencias › Programa. La descarga se verifica (tamaño y SHA-256) antes de entrar a la
biblioteca. La canción no es parte de UnMIX ni la cubre su licencia: es © The Evenfall, todos
los derechos reservados, y solo podés usarla dentro de UnMIX para tu práctica
([DEMO-LICENSE.md](DEMO-LICENSE.md)).

### Velocidad

Medido con una RTX 5060 Ti y un i7-11700K (8 núcleos), por minuto de canción:

| | GPU (CUDA) | Solo CPU |
|---|---|---|
| Separar con Demucs | ~1,5 s | ~14 s |
| Separar con BS-RoFormer | ~8,5 s | ~3,5 min |
| Cambiar tono o tempo en la vista previa | al instante | al instante |
| Exportar con otro tono / tempo / ambos (canción de 4 min) | ~13 / 8 / 20 s | igual |

El modelo se carga una vez por trabajo (~4-6 s), mientras baja la primera canción.
BS-RoFormer es el predeterminado: más lento, pero separa más limpio. Sin GPU NVIDIA, elegí Demucs.

La API HTTP que usa la página está descrita en [docs/API.md](docs/API.md).

### Solución de problemas

- **Verificar la GPU:** `uv run python -m scripts.check_gpu`.
- **`invalid peer certificate: UnknownIssuer`:** un antivirus con escaneo HTTPS (Avast,
  Kaspersky…) intercepta las descargas. Usá `uv sync --system-certs` o definí
  `UV_SYSTEM_CERTS=1`.
- **Comandos o hooks de git que se cuelgan en Windows:** los escudos del antivirus (por
  ejemplo, el escudo contra ransomware de Avast) pueden bloquear ejecutables recién
  creados. Excluí la carpeta del proyecto y `%USERPROFILE%\.cache\pre-commit`, y reiniciá
  para liberar los procesos trabados.
- **YouTube dejó de funcionar:** actualizá yt-dlp con
  `uv lock --upgrade-package yt-dlp --upgrade-package yt-dlp-ejs` y `uv sync`.
- **Puerto ocupado:** el servidor lo avisa y no arranca (muchas veces sigue abierto un
  stem-remover anterior: cerralo). Para usar otro puerto, definí `STEM_REMOVER_PORT=5101`.
  Si otro programa tomó el puerto del lanzador, el lanzador elige otro solo.
- **No se encuentra ffmpeg:** el servidor busca `ffmpeg` y `ffprobe` al arrancar y se
  detiene con ese mensaje. Instalá ffmpeg (ver Requisitos) y abrí una terminal nueva.
- **Límites:** 20 canciones por trabajo, 30 min por canción, 100 min por trabajo y 2 GiB
  por subida.
- **Espacio que usa el caché:** los stems separados se guardan (hasta 8 GB) para separar
  cada canción una sola vez; el servidor muestra dónde al arrancar. Pasado el tope se borran
  primero las copias transpuestas o con otro tempo (se rehacen en segundos) y después las
  canciones que hace más tiempo que no usás.
  Cambiá el tope con `STEM_REMOVER_CACHE_GB`, o borrá la carpeta `stems` para vaciarlo.
- **Pesos de Demucs:** se bajan una vez (~55 MB) en la primera separación, al caché de torch
  (`~/.cache/torch/hub`, o `TORCH_HOME`). Demucs los carga como pickle, que puede ejecutar
  código, así que el servidor verifica su SHA-256 antes de la primera separación de cada
  sesión y los vuelve a bajar si no coinciden.
- **Pesos de BS-RoFormer:** se bajan una vez a la carpeta `models`, al lado de `stems` (o a
  `STEM_REMOVER_MODELS_DIR`), se verifican con SHA-256 y se convierten a safetensors. Borrá
  la carpeta para liberar ~700 MB; se vuelven a bajar la próxima vez que elijas RoFormer.
- **Logs:** el servidor escribe en la consola y en `logs/stem-remover.log` dentro de la
  carpeta de trabajo (lo muestra al arrancar). Con `STEM_REMOVER_LOG_LEVEL=DEBUG` escribe más.

### Desarrollo

Cada push y cada pull request corre ruff, los tests rápidos y el harness del
navegador en Linux y Windows (GitHub Actions, con PyTorch para CPU).

```bash
uv run pre-commit install
uv run pytest           # los tests, con el arnés del navegador (sin Demucs de punta a punta)
uv run pytest -m slow   # Demucs y ffmpeg de punta a punta, unos minutos
```

El código está en `src/stem_remover/`. [CONTRIBUTING.md](CONTRIBUTING.md) explica qué
necesita un cambio (en inglés); `CLAUDE.md` tiene todas las trampas conocidas y
`docs/adr/` las decisiones de diseño.

### Licencia

El uso de UnMIX está sujeto a su aviso legal, [LEGAL.md](LEGAL.md) (sin garantía, sin
responsabilidad del autor, y lo que proceses es tu responsabilidad); la app lo muestra y te pide
aceptarlo antes de usarla por primera vez y cada vez que cambia.

El código de este proyecto es MIT ([LICENSE](LICENSE)). Usa
[Demucs](https://github.com/facebookresearch/demucs) (Meta AI Research, MIT),
[yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense) y
[pedalboard](https://github.com/spotify/pedalboard) (Spotify; GPLv3, porque incluye Rubber
Band); la vista de tablaturas usa [alphaTab](https://alphatab.net) (MPL-2.0, con un
parche chico marcado `stem_remover`; ver [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). Para uso personal no cambia nada; si distribuís la app junto con sus dependencias (un
instalador, un ejecutable), ese paquete queda bajo la GPLv3.

El código de la red BS-RoFormer está adaptado de proyectos con licencia MIT
([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). Sus **pesos no están incluidos**: su
licencia es desconocida (son una re-subida de un modelo de la comunidad), así que la app los
baja para tu uso local y no se deben redistribuir.
