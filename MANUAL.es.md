# Manual de UnMIX 1.0

[English](MANUAL.md) · Español

UnMIX separa una canción en seis instrumentos (voz, batería, bajo, guitarra, piano y otros) y
te deja practicar con ella: sacar el instrumento que tocás, bajar o subir el tono, tocar más
lento, seguir la tablatura, los acordes o la letra, y exportar la mezcla que armaste. Todo
corre en tu computadora: las canciones no se suben a ningún lado.

Antes de usarlo, leé el [aviso legal](LEGAL.md). Usá UnMIX solo con música sobre la que
tengas derechos.

## Contenido

1. [Instalar y abrir](#1-instalar-y-abrir)
2. [La primera vez](#2-la-primera-vez)
3. [La pantalla](#3-la-pantalla)
4. [Traer y separar canciones](#4-traer-y-separar-canciones)
5. [La biblioteca](#5-la-biblioteca)
6. [Escuchar y moverse en la canción](#6-escuchar-y-moverse-en-la-canción)
7. [Tono, tempo y entrenador](#7-tono-tempo-y-entrenador)
8. [Metrónomo](#8-metrónomo)
9. [La consola](#9-la-consola)
10. [Practicar un instrumento](#10-practicar-un-instrumento)
11. [Acordes](#11-acordes)
12. [Tablaturas](#12-tablaturas)
13. [Letra y karaoke](#13-letra-y-karaoke)
14. [Listas de reproducción](#14-listas-de-reproducción)
15. [Exportar](#15-exportar)
16. [Atril: una tablet como atril](#16-atril-una-tablet-como-atril)
17. [Preferencias](#17-preferencias)
18. [Tus ajustes y sus copias](#18-tus-ajustes-y-sus-copias)
19. [Atajos de teclado](#19-atajos-de-teclado)
20. [Qué se conecta a internet](#20-qué-se-conecta-a-internet)
21. [Problemas frecuentes](#21-problemas-frecuentes)

## 1. Instalar y abrir

Lo más fácil es el instalador para Windows o Mac, de la
[última versión](https://github.com/theevenfall/unmix/releases/latest): abrilo y seguilo
(el [README](README.es.md#descarga) explica el aviso que muestra Windows
o macOS la primera vez). Descarga Python y las bibliotecas una sola vez, así que necesita
Internet y unos minutos. Después abrí **UnMIX** desde el menú Inicio (Windows) o
Aplicaciones (Mac).

Desde el código fuente (y en Linux), la instalación está en el
[README](README.es.md#usarlo-desde-el-código): necesitás [uv](https://docs.astral.sh/uv/) y ffmpeg, y
después `uv sync` en la carpeta del programa. Para abrirlo:

- **Windows:** `run_web.bat`, o creá una vez el acceso directo «UnMIX 1.0» con
  `uv run python -m scripts.make_shortcut` y usá ese.
- **macOS:** `./run_web.sh`, o creá la app «UnMIX 1.0» en `~/Applications` con el mismo
  comando (ver [macOS](README.es.md#usarlo-desde-el-código)).
- **Linux:** `./run_web.sh`.

UnMIX muestra una ventanita de inicio y después abre su página en una ventana propia
(Chrome o Edge como app; si no tenés ninguno, tu navegador). Si ya estaba abierto, solo
vuelve a mostrar la página.

Para cerrarlo, usá el botón de encendido (⏻) arriba a la derecha. También se cierra solo
un rato después de que cerrás su ventana. Si hay un trabajo en curso, pregunta antes.

## 2. La primera vez

1. **Aviso legal.** UnMIX te lo muestra antes de usarlo. Para seguir tenés que aceptarlo;
   si no, se cierra. Lo podés volver a leer en Preferencias › Programa.
2. **Canción de demostración.** Si la biblioteca está vacía, te ofrece una sola vez bajar
   una demo: «Mind on The Run» de The Evenfall, ya separada, con su tablatura y su tapa
   (unos 80 MB, desde GitHub). Si decís que no, no vuelve a preguntar; la podés bajar más
   tarde desde Preferencias › Programa. Es de The Evenfall, con todos los derechos
   reservados: solo para practicar dentro de UnMIX ([DEMO-LICENSE.md](DEMO-LICENSE.md)).
3. **Funciones opcionales.** YouTube, el modelo BS-RoFormer, el pulso con IA y la letra
   palabra por palabra vienen apagados. Cada uno se activa en las preferencias, después de
   aceptar su propio aviso (ver [sección 20](#20-qué-se-conecta-a-internet)).

## 3. La pantalla

- **Arriba:** el logo, el contador (tiempo y compás), la forma de onda de la canción que
  suena y los botones de vista: **SECCIONES**, **ACORDES**, **TAB**, **LETRA**. Después,
  **BUSCAR** (abre el panel para importar, buscar y separar), **Exportar…**, el engranaje
  de las preferencias (⚙) y el botón de encendido.
- **Columna izquierda:** arriba las **listas de reproducción**, abajo la **BIBLIOTECA**
  con tus canciones separadas. Al pie, la tapa y el nombre de lo que suena.
- **Centro:** la **consola** (un canal por instrumento, el click y el MASTER), el
  transporte (anterior, −10 s, reproducir, +10 s, siguiente), **TONO**, **TEMPO**,
  **ENTRENAR…**, los botones de **PRACTICAR** y, abajo, la grilla de acordes con sus
  diagramas.
- **Derecha:** la vista que elegiste arriba: la tablatura, la hoja de acordes o la letra.

Los anchos se cambian arrastrando los bordes entre las columnas. El idioma y el tema de
colores están en Preferencias › General.

## 4. Traer y separar canciones

Separar es el paso lento: se hace una vez por canción y el resultado queda en la
biblioteca.

1. Tocá **BUSCAR** y después **Importar audio…**, y elegí uno o más archivos (mp3, wav,
   flac, ogg, opus, m4a, aac).
2. Las canciones aparecen como **PENDIENTES**. Podés cambiarles el orden, quitarlas o
   saltear una mientras se separa.
3. Tocá **Separar**. Cada canción muestra su avance (bajando, separando, separada ✓). Se
   separan hasta 20 por trabajo, y **Cancelar** detiene el trabajo.
4. Cuando termina, cada canción pasa a la **BIBLIOTECA**.

**Modelo de separación** (Preferencias › Separación y análisis):

- **Demucs** es el que viene por defecto: rápido y de licencia libre.
- **BS-RoFormer SW** es opcional: suele sonar más limpio en voz, batería y bajo, pero es
  unas cinco veces más lento y está pensado para una GPU NVIDIA. Sus pesos son de terceros
  (unos 700 MB, licencia desconocida): para activarlo tenés que aceptar su aviso, y recién
  ahí se descargan. En Mac no está disponible.

UnMIX usa la GPU si hay una (NVIDIA o Apple); si no, la CPU. En CPU, Demucs tarda más o
menos lo que dura la canción.

**YouTube** (opcional): con YouTube activado (Preferencias › Programa, aceptando su aviso),
el panel BUSCAR permite buscar o pegar un link. Antes de bajar algo, fijate que tengas
derecho a hacerlo: las condiciones de YouTube y los derechos del autor siguen valiendo.

## 5. La biblioteca

- **Artistas / Canciones:** dos formas de ver la biblioteca. En Artistas, un clic abre o
  cierra las canciones de cada uno.
- **Buscar en la biblioteca** filtra mientras escribís. El desplegable ordena por artista,
  recientes, A–Z o duración; ⇅ invierte el orden.
- **Doble clic** (o Enter) en una canción: la abre para escucharla.
- **Elegir varias:** Ctrl + clic suma una, Mayús + clic elige un tramo, Ctrl + A elige
  todas las que se ven.
- **Clic derecho:** escuchar, renombrar (artista y tema), agregar a la lista de
  reproducción, exportar, importar la tapa, importar el logo o la foto del artista, y
  borrar de la biblioteca.
- **Tapas y fotos:** UnMIX no las busca en internet; las importás vos (JPEG o PNG) y la app
  te deja recortarlas.
- **Borrar** quita la canción con sus stems; para volver a usarla hay que separarla de
  nuevo.

**Espacio en disco** (Preferencias › Biblioteca): cada canción ocupa unos 80 MB (seis
stems en MP3 320). Pasado el límite que elijas, se borran solas las que usaste hace más
tiempo. Ahí también podés **cambiar la carpeta de las canciones** (por ejemplo a otro
disco): UnMIX las mueve todas.

## 6. Escuchar y moverse en la canción

- **Reproducir / pausar:** el botón ▶ del transporte o la barra espaciadora.
- **La onda** de arriba muestra toda la canción:
  - un clic lleva el cursor a ese punto;
  - arrastrar marca un loop por compases; con Alt, un loop libre;
  - Ctrl + rueda acerca o aleja.
- **L** prende o apaga el loop de lo marcado.
- **SECCIONES** muestra debajo de la onda las partes de la canción (intro, estrofa,
  estribillo…), detectadas solas. Un clic en una parte la pone en loop; **,** y **.**
  van a la parte anterior o siguiente.
- **← / →** mueven un compás, **↑ / ↓** cuatro compases, **Inicio** vuelve al principio y
  **N** pasa a la canción siguiente de la lista de reproducción.

La primera vez que abrís una canción, UnMIX la analiza (pulso, tempo, tonalidad, acordes y
partes). Tarda unos segundos y queda guardado.

## 7. Tono, tempo y entrenador

- **TONO** transpone de −5 a +5 semitonos todos los instrumentos menos la batería, sin
  cambiar el tempo. Ctrl + clic vuelve al tono original. Teclas: **−** y **+**.
- **TEMPO** cambia la velocidad sin cambiar el tono; se muestra en BPM. − y + mueven de a
  5 BPM, doble clic deja escribir uno y Ctrl + clic vuelve al original. Teclas: **[** y
  **]**.
- Los cambios se oyen al instante. Al exportar se calculan de nuevo con más calidad, así
  que el archivo puede sonar apenas distinto de lo que escuchaste.
- **ENTRENAR…** repite el loop y sube el tempo cada tantas vueltas hasta el tope que
  elijas: elegís desde qué tempo arranca, cuánto sube, cuántas vueltas da en cada tempo y
  hasta dónde llega. Sin loop marcado, toma los próximos 8 segundos.

## 8. Metrónomo

El canal **Click** de la consola es un metrónomo que sigue los pulsos de la propia
canción, también con otro tempo o en loop.

- **Click** (tecla **K**) lo prende o lo apaga; empieza silenciado. Su fader cambia el
  volumen.
- **Cuenta 4** (tecla **C**) da cuatro clicks antes de que arranque la música.
- La **figura del click** (negra, corchea, semicorchea…, con puntillo o en tresillo) se
  elige con el botón de la figura en el canal Click; cada canción guarda la suya.

## 9. La consola

Cada instrumento tiene su canal:

- **S** (solo) y **M** (mute). El solo deja sonar solo esos canales.
- **Fader** de −60 a +12 dB; doble clic vuelve a 0 dB. Arriba, el **paneo**; doble clic o
  Ctrl + clic lo centra.
- **Medidor** y **pico**: un clic en el número del pico lo reinicia.
- **INSERTS:** dos lugares para efectos en cada canal. Un clic en un lugar vacío pone un **EQ**
  (ecualizador), un **COMP** (compresor) o un **LIMITER** (limitador); un clic lo abre,
  Ctrl + clic lo pone en bypass y el clic derecho lo cambia o lo quita.
- **MASTER:** la salida de todo, con su propio EQ, COMP y LIMITER. **Silenciar todo**
  apaga la mezcla y el click.
- **Guitarra L · C · R:** si una canción tiene guitarras distintas a cada lado, el canal de
  guitarra se puede dividir en izquierda, centro y derecha (tarda unos segundos), y volver
  a juntarlo.

Con el teclado: los números **1…0** eligen un canal (Mayús + número suma otro), **S** y
**M** hacen solo o mute de los elegidos, y **Esc** los suelta.

**Cada canción guarda sus ajustes:** los faders, mute, solo, paneo, inserts, tono y tempo
quedan guardados con la canción que estás escuchando. Un punto al lado de su nombre en la
biblioteca avisa que tiene ajustes propios.

## 10. Practicar un instrumento

Los botones de **PRACTICAR** (Guitarra, Bajo, Batería, Voces, Piano) silencian ese
instrumento en **todas** las canciones mientras están prendidos, sin tocar sus ajustes:
pasás de una canción a otra y tu instrumento sigue afuera. Mayús + clic suma otro. Nunca
se guardan ni se exportan.

## 11. Acordes

- La **grilla de acordes** (debajo de la consola) muestra el acorde que suena y los que
  vienen, con su diagrama.
- **ACORDES** muestra la hoja de la canción, parte por parte, como un cancionero:
  - un clic en la letra de una parte la pone en loop;
  - un clic en un compás hace sonar la canción desde ahí;
  - podés escribirle un nombre a cada parte (Estrofa, Estribillo…);
  - **Cejilla** muestra las formas a tocar con cejilla; UnMIX sugiere una cuando sirve.
- Los acordes salen del audio, o de la tablatura si hay una alineada. Son una ayuda: en
  pasajes cargados pueden fallar.

## 12. Tablaturas

**TAB** muestra la tablatura de la canción en lugar de la vista anterior, dibujada como en
Guitar Pro.

- **Importar tablatura:** elegí el archivo de Guitar Pro de la canción (.gp3, .gp4,
  .gp5, .gpx o .gp). UnMIX lo alinea solo con el audio.
- **Carpeta…:** si guardás tus tablaturas en una carpeta, indicala una vez; cada canción
  sin tablatura busca ahí la suya por título y artista.
- El compás que suena queda marcado y a la vista. Un clic en una nota salta ahí.
- **◀ ▶** cambian de pista; **Dos pistas** muestra otra al lado.
- **Correr la tablatura** (±1 tiempo o compás) corrige la alineación si hace falta.
- **Transponer** y **Afinación** siguen al tono de la canción o la cambian para esa
  tablatura.

Las tablaturas son de quien las escribió: usalas para tu práctica personal.

## 13. Letra y karaoke

- **LETRA** muestra la letra línea por línea, con los acordes sobre la palabra donde
  cambian. Un clic en una línea hace sonar la canción desde ahí.
- La letra viene de la tablatura si la trae, o se busca en **LRCLIB** (un servicio
  público de letras) cuando abrís la vista. **Buscar de nuevo** vuelve a intentarlo;
  **Importar letra** carga un archivo .lrc (con tiempos) o .txt.
- **Letra palabra por palabra (IA, opcional):** ubica cada palabra en la voz separada.
  Usa el modelo MMS de Meta (1,3 GB, licencia no comercial): se activa en Preferencias ›
  Separación y análisis, aceptando su aviso.
- **KARAOKE** pone la letra grande a pantalla completa, para cantar lejos de la pantalla,
  con lo que sigue y cuánto falta para que vuelva la voz. **Esc** sale.

## 14. Listas de reproducción

- Arrastrá canciones de la biblioteca a la lista, o usá «Agregar a la lista» con clic
  derecho.
- **▶ Reproducir** la toca entera; **N** pasa a la siguiente. Doble clic o Enter en una
  canción reproduce desde ahí, **Alt + ↑ ↓** la mueve y **Supr** la quita.
- **Guardar** guarda la lista con los ajustes de cada canción. El menú **···** permite
  renombrar, borrar o guardar una copia. Si cambiás de lista sin guardar, UnMIX pregunta.
- La lista se puede **desacoplar** en una ventana flotante y volver a acoplar.

## 15. Exportar

**Exportar…** (arriba, o con clic derecho en canciones de la biblioteca) arma un ZIP con
las canciones que elijas:

- **Mezcla:** un archivo por canción, como suena en la consola (mutes, solos, faders,
  tono y tempo).
- **Stems:** los seis instrumentos por separado, con tono y tempo aplicados.
- **Iguales para todas** usa los mismos ajustes para todas; **Por canción** usa los de
  cada una.
- En la tabla de canciones elegís, para cada una, qué instrumentos salen y si va el
  **click** (mezclado, o como archivo propio en Stems).
- **Con los inserts (EQ, COMP, LIMITER):** destildado, los archivos salen sin efectos.
- Los archivos salen en MP3 320 kbps. Antes de exportar, el panel muestra qué archivo va a
  salir de cada canción.

Los modos de PRACTICAR nunca se exportan. Lo que exportes sigue siendo música de sus
autores: no lo publiques ni lo compartas sin permiso.

## 16. Atril: una tablet como atril

Una tablet Android con Chrome, en la misma red que tu computadora, puede mostrar la
tablatura, la batería o la letra mientras tocás, y manejar la reproducción. Viene
apagado: se activa en Preferencias › Atril (tablet), donde también se empareja la tablet
con un código QR. La conexión queda en tu red local, cifrada, y solo con las tablets que
emparejaste. La ayuda de esa página explica cada paso.

## 17. Preferencias

El engranaje (⚙) abre las preferencias, en páginas:

- **General:** idioma, aspecto (tema de colores, logos de los artistas, efectos visuales
  suaves) y pantalla completa.
- **Tablatura y acordes:** estilo de la tablatura y de los acordes, la línea que sigue la
  tablatura, el punto del pulso, y qué se toma de una tablatura alineada (acordes, pulso,
  secciones).
- **Separación y análisis:** el modelo de separación, BS-RoFormer SW, el pulso con IA
  (Beat This!) y la letra palabra por palabra (MMS).
- **Biblioteca:** el espacio que ocupa, el límite y la carpeta de las canciones.
- **Tus ajustes:** copias de tus listas y ajustes (ver la sección siguiente).
- **Atril (tablet):** la tablet en la red local.
- **Programa:** la versión, YouTube, la canción de demostración, el aviso legal y el
  registro de lo que hizo el programa.
- **Atajos:** todos los atajos de teclado.

## 18. Tus ajustes y sus copias

Tus listas, inserts, looks y los ajustes de cada canción viven en el navegador y se copian
solos al servidor de UnMIX (en tu computadora) cada minuto. En Preferencias › Tus ajustes
podés:

- **Descargar archivo** con todo, e **Importar archivo…** para recuperarlo;
- ver las **sesiones en el servidor**, traer una, renombrarla o borrarla.

Si abrís UnMIX en un navegador sin ajustes, te ofrece traer una sesión guardada o empezar
una nueva.

## 19. Atajos de teclado

| Teclas | Qué hacen |
|---|---|
| Espacio | Reproducir / pausar |
| Inicio | Volver al principio |
| N | Canción siguiente |
| L | Loop |
| ← / → | Un compás atrás / adelante |
| ↑ / ↓ | Cuatro compases atrás / adelante |
| , / . | Parte anterior / siguiente |
| K | Click |
| C | Cuenta antes de empezar |
| [ / ] | Tempo más lento / más rápido |
| − / + | Tono más grave / más agudo |
| 1…0 | Elegir un canal por su número |
| Mayús + 1…0 | Sumar un canal a los elegidos |
| S / M | Solo / mute de los canales elegidos |
| Esc | Soltar los canales elegidos |
| Arrastrar en la onda | Marcar un loop por compases |
| Alt + arrastrar | Marcar un loop libre |
| Ctrl + rueda | Acercar o alejar la onda |
| Enter (lista) | Reproducir desde esa canción |
| Alt + ↑ / ↓ (lista) | Subir / bajar la canción |
| Supr (lista) | Quitarla de la lista |
| Enter (biblioteca) | Escuchar la canción |
| F2 (biblioteca) | Renombrarla |
| Supr (biblioteca) | Borrar las elegidas |
| Ctrl + A (biblioteca) | Elegir todas las que se ven |

La lista está también en Preferencias › Atajos.

## 20. Qué se conecta a internet

UnMIX trabaja en tu computadora y su servidor solo atiende a esa computadora (el Atril,
si lo activás, a tu red local). Se conecta a internet solo para esto:

| Para qué | Adónde | Cuándo |
|---|---|---|
| Modelo Demucs (55 MB) | sus publicadores | la primera separación |
| BS-RoFormer SW, Beat This!, MMS | sus publicadores, Hugging Face | solo si los activás, la primera vez que se usan |
| YouTube (búsqueda y descarga) | YouTube | solo si lo activás y lo usás |
| Actualizar yt-dlp | PyPI | solo si lo pedís |
| Letras | LRCLIB | al abrir LETRA de una canción sin letra |
| Canción de demostración | GitHub | solo si la pedís |

Cada modelo descargado se verifica (SHA-256) antes de usarse. Nada de lo que separás,
escuchás o exportás sale de tu computadora. Detalles en el [aviso legal](LEGAL.md),
secciones 7 a 9 y 12.

## 21. Problemas frecuentes

- **No arranca y dice que falta ffmpeg:** instalalo (ver [Requisitos](README.es.md#usarlo-desde-el-código))
  y abrí una terminal nueva.
- **Dice que el puerto está en uso:** ya hay otro UnMIX abierto; cerralo con su botón de
  encendido.
- **La separación es muy lenta:** sin GPU, Demucs tarda más o menos lo que dura la
  canción; BS-RoFormer, mucho más. Fijate en Preferencias › Separación y análisis qué
  dispositivo usa cada modelo.
- **YouTube falla:** YouTube cambia seguido; Preferencias › Programa permite actualizar
  yt-dlp (se aplica al reiniciar UnMIX).
- **La tablatura no va a tiempo:** usá «Correr la tablatura» (±1 tiempo o compás).
- **Se llena el disco:** bajá el límite en Preferencias › Biblioteca, o mové las
  canciones a otro disco.
- **Algo raro:** Preferencias › Programa abre el registro; ahí suele estar la causa. Si
  abrís un issue en GitHub, pegá lo que diga (no incluye tus canciones).
