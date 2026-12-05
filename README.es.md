<p align="center">
  <img src="src/stem_remover/static/img/unmix.svg" alt="Logo de UnMIX" width="112">
</p>

<h1 align="center">UnMIX</h1>

<p align="center">
  <strong>Desarmá una canción. Tocá la parte que falta.</strong><br>
  Separá cualquier canción en seis instrumentos en tu propia computadora, y practicá con el resto de la banda.
</p>

<p align="center">
  <a href="https://github.com/theevenfall/unmix/releases/latest"><img alt="Última versión" src="https://img.shields.io/github/v/release/theevenfall/unmix?label=versi%C3%B3n&color=f6c500"></a>
  <a href="https://github.com/theevenfall/unmix/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/theevenfall/unmix/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="Licencia: MIT" src="https://img.shields.io/badge/licencia-MIT-0b4fae"></a>
  <img alt="Windows | macOS | Linux" src="https://img.shields.io/badge/sistema-Windows%20%7C%20macOS%20%7C%20Linux-555">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-555">
</p>

<p align="center">
  <a href="https://github.com/theevenfall/unmix/releases/latest"><strong>Descargar</strong></a> ·
  <a href="MANUAL.es.md">Manual</a> ·
  <a href="docs/API.md">API</a> ·
  <a href="CHANGELOG.md">Cambios</a> ·
  <a href="README.md">English</a>
</p>

<p align="center">
  <img src="docs/img/screenshot-tab.png" alt="UnMIX: la consola de mezcla, los acordes que suenan y la tablatura de guitarra y bajo siguiendo el audio" width="100%">
</p>

UnMIX es una app gratuita para músicos. Dale una canción sobre la que tengas derechos y separa
voz, batería, bajo, guitarra, piano y todo lo demás con
[Demucs](https://github.com/facebookresearch/demucs) (`htdemucs_6s`) o BS-RoFormer SW.
Después silenciá tu instrumento, bajale la velocidad, cambiale el tono, seguí los acordes o la
tablatura, y exportá la mezcla que armaste. **Todo corre en tu computadora:** tus canciones
nunca se suben a ningún lado.

## Funciones

| Función | Qué hace |
|---|---|
| 🎚️ **Consola de mezcla** | Mute, solo, un fader (−60 a +12 dB) y medidores por stem, con inserts de ecualizador, compresor y limitador. |
| 🎼 **Tono y tempo** | Transponé ±5 semitonos (con formantes, sin tocar la batería) y tocá del 25 % al 200 % de velocidad, oído al instante mientras suena. |
| 🎸 **Acordes y partes** | Acordes reconocidos desde los stems, con su forma en la guitarra y sugerencia de cejilla; la canción dividida en partes, cada una a un clic de un loop. |
| 📜 **Tablaturas** | Importá un archivo de Guitar Pro (.gp3–.gp) y se alinea solo con el audio: el compás que suena queda a la vista, dos pistas lado a lado. |
| 🥁 **Metrónomo y entrenador** | Un clic sobre los pulsos de la canción, cuenta previa, y un entrenador que sube el tempo 5 % en cada vuelta del loop. |
| 🎤 **Letras** | Letras sincronizadas de LRCLIB o de tu propio archivo, con tiempos palabra por palabra opcionales para karaoke. |
| 📦 **Exportar** | La mezcla o los seis stems en MP3 320 kbps, cada canción con sus ajustes, hasta 20 canciones por lote. |
| 🌐 **Bilingüe** | Castellano e inglés, según el idioma de tu navegador. |

<p align="center">
  <img src="docs/img/screenshot-chords.png" alt="La vista de acordes: el acorde que suena en grande con su forma en la guitarra, los siguientes, y la canción parte por parte" width="100%">
</p>

<details>
<summary><strong>Todas las funciones en detalle</strong></summary>

- **Dos modelos de separación:** Demucs (por defecto, licencia MIT), o BS-RoFormer SW, que
  mide mejor en voz, batería y bajo en benchmarks publicados pero es unas 5 veces más lento.
  RoFormer es opcional y viene apagado hasta que aceptes su aviso en las preferencias (sus
  pesos de terceros tienen licencia desconocida); recién ahí baja sus pesos (~700 MB) la
  primera vez que se usa, y está pensado para GPU NVIDIA (usa ~2,2 GB de VRAM fijos).
- **Modelos de IA opcionales:** el pulso con Beat This! (81 MB) y la letra palabra por
  palabra con MMS de Meta (1,3 GB, licencia no comercial) también vienen apagados hasta que
  aceptes el aviso de cada uno; antes no se baja nada. Ver la sección 9 del
  [aviso legal](LEGAL.md).
- **Fuentes:** importar audio local (mp3, wav, flac, ogg, opus, m4a, aac); opcionalmente,
  buscar en YouTube desde la app o pegar un enlace. YouTube viene apagado hasta que lo actives
  en Preferencias › Programa, que primero te pide aceptar la sección 7 del
  [aviso legal](LEGAL.md); mientras está apagado el servidor lo rechaza.
- **Escuchar:** una vez separada la canción, ▶ la reproduce arriba de la ventana, con su forma
  de onda, sus partes y un contador; la consola funciona en vivo. Un clic en la onda salta a
  ese punto, arrastrar marca una sección para el loop. Los cambios de tono y de tempo se oyen
  al instante (los hace el navegador, sin cortar). Al exportar siempre se usa Rubber Band en
  el servidor, así que el tono exportado puede sonar apenas distinto.
- **Teclado:** Espacio reproduce y pausa, ←/→ mueven un compás, Inicio vuelve al principio,
  L hace loop, K prende el clic, C la cuenta, [ ] cambian el tempo, − + el tono y , . pasan a
  la parte anterior o siguiente.
- **Acordes y partes:** los acordes (mayor, menor o power chord) aparecen sobre la onda, bajo
  el contador y sobre los compases de la tablatura, transpuestos como suenan. *ACORDES*
  muestra el acorde que suena en grande con su forma en la guitarra, los tres siguientes y
  los pulsos que faltan para el cambio; debajo, la canción parte por parte como un cancionero,
  donde podés nombrar las partes. Sugiere cejilla cuando convierte acordes con cejilla en
  abiertos. Ambos son estimaciones a partir del audio: los pasajes cargados pueden confundirlos.
- **Tablaturas:** dibujadas como en Guitar Pro (tab con ritmo), siguiendo los cambios de tono
  y de tempo. Un clic en una nota salta ahí, y ±1 tiempo o compás corrige si hace falta.
  *Carpeta…* le indica a la app dónde guardás archivos de Guitar Pro: cada canción sin
  tablatura busca la suya ahí por título y artista.
- **Dos pasos:** *Separar* separa las canciones pendientes (lo lento, una vez por canción; las
  separadas quedan en caché). *Exportar* arma un ZIP con las que selecciones, en segundos y
  las veces que quieras.
- **Ajustes por canción:** por defecto la consola vale para todas las canciones; en *Esta
  canción*, una canción tiene sus propios mute, solo, faders, tono y tempo.
- **Biblioteca y listas:** por artista o por canción; renombrar, borrar y reproducir
  canciones una tras otra.
- **A prueba de recargas:** recargar la página conserva la consola, los ajustes de cada
  canción y un trabajo en curso, que se vuelve a seguir con su avance y Cancelar.
- **Atril:** una segunda pantalla opcional en una tablet de tu red local, como atril.

El [manual](MANUAL.es.md) explica cada pantalla paso a paso.

</details>

## Descarga

Bajá el instalador de la [última versión](https://github.com/theevenfall/unmix/releases/latest).
Sin terminal y sin permisos de administrador.

| Sistema | Archivo | Notas |
|---|---|---|
| **Windows 10/11** (64 bits) | `UnMIX-<versión>-setup.exe` | Se instala en tu carpeta de usuario y después descarga Python y las bibliotecas de separación (unos 3 GB). |
| **macOS 14+** (Apple silicon) | `UnMIX-<versión>-macOS.dmg` | Arrastrá UnMIX a Aplicaciones. El primer arranque descarga cerca de 1 GB. Todavía no se probó en una Mac real. |
| **Linux** | — | Usalo desde el código fuente (abajo). |

> [!NOTE]
> Los instaladores no están firmados. En Windows puede aparecer *Windows protegió su PC*:
> hacé clic en *Más información* › *Ejecutar de todas formas*. En macOS, la primera vez, andá
> a Configuración del Sistema › Privacidad y seguridad y hacé clic en *Abrir igualmente*. Se
> desinstala desde Configuración › Aplicaciones (Windows) o con *Uninstall UnMIX* del .dmg
> (macOS).

Con la biblioteca vacía, UnMIX ofrece una vez descargar una canción de demostración para
probarlo: "Mind on The Run" de The Evenfall, ya separada, con su tablatura (unos 77 MB,
verificada por SHA-256). Es © The Evenfall, todos los derechos reservados, y solo se puede
usar dentro de UnMIX ([DEMO-LICENSE.md](DEMO-LICENSE.md)).

## Usarlo desde el código

Necesitás [uv](https://docs.astral.sh/uv/) (instala Python 3.12 y las dependencias) y ffmpeg
en el `PATH`:

| | Windows | Linux / macOS |
|---|---|---|
| uv | `winget install astral-sh.uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| ffmpeg | `winget install Gyan.FFmpeg` | `sudo apt install ffmpeg` / `brew install ffmpeg` |

```bash
git clone https://github.com/theevenfall/unmix.git
cd unmix
uv sync                # o ./install.sh en Linux/macOS
run_web.bat            # Windows; ./run_web.sh en Linux/macOS
```

`uv sync` crea `.venv/` dentro del proyecto con las versiones exactas de `uv.lock` (PyTorch
con CUDA en Windows/Linux); no instala nada en el sistema. El lanzador abre la página en una
ventana propia (Chrome o Edge en modo app; si no, tu navegador por defecto). Para un acceso
directo en el Escritorio y el menú Inicio (`~/Applications` en macOS), corré una vez
`uv run python -m scripts.make_shortcut`.

<details>
<summary><strong>GPU, macOS y detalles del servidor</strong></summary>

**GPU (opcional):** la app elige una GPU NVIDIA (CUDA), si no una GPU de Apple Silicon (MPS),
si no la CPU, y el encabezado muestra cuál usa. NVIDIA necesita una serie RTX 20 o más nueva
con driver 580+ (CUDA 13.0). En Mac solo se ofrece Demucs, en la GPU (MPS). Con
`STEM_REMOVER_DEVICE=cpu` (o `cuda`, `mps`) se fuerza uno; si no está disponible, el servidor
lo dice y no arranca.

**macOS:** macOS 14 (Sonoma) o posterior en Apple silicon. Un ZIP descargado con el navegador
queda marcado como bajado de Internet y macOS no ejecuta sus scripts: cloná con git, o corré
antes `xattr -dr com.apple.quarantine unmix` sobre la carpeta. La CI corre los tests en
macOS, pero nadie en el proyecto tiene una Mac: si la probás, contá cómo te fue en un issue.

**Las Mac con Intel** funcionan sin garantías: PyTorch llegó solo hasta la 2.2.2 para ellas,
una versión con avisos de seguridad conocidos (pip-audit lista 24, entre ellos
CVE-2025-32434 en `torch.load`). La app verifica el SHA-256 de cada archivo de modelo antes de
cargarlo, lo que deja eso fuera de alcance, pero ahí no se puede instalar nada más nuevo.

**Servidor:** el lanzador escucha en un puerto propio, elegido al azar la primera vez y
guardado en `settings.json` en la carpeta de trabajo. `uv run stem-remover` arranca el
servidor en el 5100 sin abrir nada: después abrí <http://localhost:5100>. El servidor solo
escucha en `127.0.0.1`; no está pensado para usarse desde otros dispositivos.

</details>

## Rendimiento

Medido con una RTX 5060 Ti y un i7-11700K (8 núcleos), por minuto de canción:

| | GPU (CUDA) | Solo CPU |
|---|---|---|
| Separar con Demucs | ~1,5 s | ~14 s |
| Separar con BS-RoFormer | ~8,5 s | ~3,5 min |
| Cambiar tono o tempo mientras escuchás | al instante | al instante |
| Exportar con otro tono / tempo / ambos (canción de 4 min) | ~13 / 8 / 20 s | igual |

El modelo se carga una vez por trabajo (~4–6 s), mientras baja la primera canción. Demucs es
el predeterminado; BS-RoFormer es más lento pero separa más limpio, y conviene con una GPU
NVIDIA.

## Privacidad y seguridad

- **Solo local.** El servidor escucha en `127.0.0.1`; tu audio nunca sale de tu computadora.
- **Nada se baja sin pedirlo.** YouTube, BS-RoFormer, Beat This! y la letra palabra por
  palabra vienen apagados hasta que aceptes el aviso de cada uno, y sus pesos no se bajan
  antes.
- **Modelos verificados.** Cada archivo de modelo se verifica por SHA-256 antes de cargarlo;
  los pesos de RoFormer se convierten a safetensors.
- **Página blindada.** Una Content Security Policy estricta, control CSRF en cada POST, y
  tests que corren la página en un navegador headless contra datos hostiles.

## Solución de problemas

<details>
<summary><strong>Problemas comunes y cómo resolverlos</strong></summary>

- **Verificar la GPU:** `uv run python -m scripts.check_gpu`.
- **`invalid peer certificate: UnknownIssuer`:** un antivirus con escaneo HTTPS (Avast,
  Kaspersky…) intercepta las descargas. Usá `uv sync --system-certs` o definí
  `UV_SYSTEM_CERTS=1`.
- **Comandos o hooks de git que se cuelgan en Windows:** los escudos del antivirus (por
  ejemplo, el escudo contra ransomware de Avast) pueden bloquear ejecutables recién creados.
  Excluí la carpeta del proyecto y `%USERPROFILE%\.cache\pre-commit`, y reiniciá para liberar
  los procesos trabados.
- **YouTube dejó de funcionar:** actualizá yt-dlp con
  `uv lock --upgrade-package yt-dlp --upgrade-package yt-dlp-ejs` y `uv sync`.
- **Puerto ocupado:** el servidor lo avisa y no arranca (muchas veces sigue abierto uno
  anterior: cerralo). Para usar otro puerto, definí `STEM_REMOVER_PORT=5101`. Si otro
  programa tomó el puerto del lanzador, el lanzador elige otro solo.
- **No se encuentra ffmpeg:** el servidor busca `ffmpeg` y `ffprobe` al arrancar. Instalá
  ffmpeg (ver arriba) y abrí una terminal nueva.
- **Límites:** 20 canciones por trabajo, 30 min por canción, 100 min por trabajo y 2 GiB por
  subida.
- **Espacio que usa el caché:** los stems separados se guardan (hasta 8 GB) para separar cada
  canción una sola vez; el servidor muestra dónde al arrancar. Pasado el tope se borran
  primero las copias transpuestas o con otro tempo y después las canciones que hace más
  tiempo que no usás. Cambiá el tope con `STEM_REMOVER_CACHE_GB`, o borrá la carpeta `stems`
  para vaciarlo.
- **Pesos de Demucs:** se bajan una vez (~55 MB) en la primera separación, al caché de torch
  (`~/.cache/torch/hub`, o `TORCH_HOME`), y se verifican por SHA-256 antes de la primera
  separación de cada sesión.
- **Pesos de BS-RoFormer:** se bajan una vez a la carpeta `models`, al lado de `stems` (o a
  `STEM_REMOVER_MODELS_DIR`). Borrá la carpeta para liberar ~700 MB.
- **Logs:** el servidor escribe en la consola y en `logs/stem-remover.log` dentro de la
  carpeta de trabajo (lo muestra al arrancar). Con `STEM_REMOVER_LOG_LEVEL=DEBUG` escribe más.

</details>

## Contribuir

Cada push y cada pull request corre ruff, los tests y el arnés del navegador en Linux,
Windows y macOS (GitHub Actions).

```bash
uv run pre-commit install
uv run pytest           # los tests, con el arnés del navegador (sin Demucs de punta a punta)
uv run pytest -m slow   # Demucs y ffmpeg de punta a punta, unos minutos
```

El código está en `src/stem_remover/`. [CONTRIBUTING.md](CONTRIBUTING.md) explica qué
necesita un cambio (en inglés), [docs/](docs/) explica cada área y [docs/adr/](docs/adr/) las
decisiones de diseño.

## Licencia

El código de UnMIX es MIT ([LICENSE](LICENSE)). Usa
[Demucs](https://github.com/facebookresearch/demucs) (Meta AI Research, MIT),
[yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense),
[pedalboard](https://github.com/spotify/pedalboard) (Spotify; GPLv3, porque incluye Rubber
Band) y [alphaTab](https://alphatab.net) (MPL-2.0, con un parche chico marcado
`stem_remover`); ver [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Para uso personal no
cambia nada; si distribuís la app junto con sus dependencias (un instalador, un ejecutable),
ese paquete queda bajo la GPLv3.

El código de la red BS-RoFormer está adaptado de proyectos con licencia MIT. Sus **pesos no
están incluidos**: su licencia es desconocida (son una re-subida de un modelo de la
comunidad), así que la app los baja para tu uso local y no se deben redistribuir.

> [!IMPORTANT]
> **Aviso legal.** UnMIX es un programa gratuito y sin fines de lucro, que se ofrece tal como
> está, sin garantía de ningún tipo, y su autor no se hace responsable del uso que se le dé.
> Usalo solo con música sobre la que tengas derechos, y respetá los derechos de autor y las
> condiciones de cada sitio. El aviso completo está en [LEGAL.md](LEGAL.md): al instalar o usar
> UnMIX lo aceptás, y la app te pide aceptarlo antes de usarla por primera vez y cada vez que
> cambia.
