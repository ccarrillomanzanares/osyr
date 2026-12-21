---
id: the-box
title: La caja, para los programas que no están en OSYR
short: La caja
summary: Por qué el sistema no tiene gestor de paquetes, cómo osyr box mantiene un contenedor Debian por persona para todo lo demás, y cómo osyr app abre programas y escribe en ellos.
commit: 2258e470
---

## Por qué existe esta pieza {#why}

El sistema de OSYR se **sustituye entero** con una actualización ([[updates]]): los archivos del sistema en marcha son una imagen, no algo que una persona edite paquete a paquete. Por eso OSYR no tiene gestor de paquetes (ni `apt` ni `dnf`). [[glossary#buildroot|Buildroot]], la herramienta que construye la imagen ([[build-and-image]]), no hace paquetes binarios en absoluto.

Aun así, la gente quiere más programas: un reproductor de vídeo, una herramienta de dibujo, un módulo de Python para un script. La respuesta de OSYR es **la caja**: un contenedor con Debian estable dentro, donde los programas se instalan con el propio gestor de paquetes de Debian. Un **contenedor** es un conjunto de procesos que ven su propia copia de los archivos del sistema mientras comparten el kernel del ordenador. El programa que lo ejecuta es **podman**, que funciona como la persona, sin root.

Hay una caja por persona. Se crea la primera vez que se instala algo. Vive en la propia carpeta de la persona (`~/.local/share/containers`), así que una actualización del sistema no la toca. `box.py` no hace nada sobre el cifrado por sí mismo: en un disco instalado la caja está simplemente dentro de la carpeta personal cifrada de la persona ([[people-and-homes]]); en la memoria USB, cuya carpeta personal no está cifrada, tampoco lo está la caja.

:::why
La caja mantiene limpio el sistema; no desconfía de los programas. Un programa de la caja se ejecuta como la persona, ve los archivos de la persona, la pantalla y el sonido, y puede leer y cambiar los documentos (la propia cabecera del archivo lo dice). Lo que *no* ve son las carpetas que contienen claves y contraseñas y el estado propio de OSYR, como muestra la sección siguiente.
:::

Tres archivos forman la pieza:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}: la caja en sí, y `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}: `osyr app list|run|stop`, abrir programas (también los propios de OSYR).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}}: `osyr app type` y `osyr app key`, el teclado de un programa abierto.

Los tres son órdenes del único programa `osyr` ([[osyr-cli]]) y responden con la misma forma de resultado.

## Lo que ve la caja y lo que no {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} construye la caja con un solo `podman create`. Se monta en ella:

- la carpeta personal de la persona, en la misma ruta (`-v $HOME:$HOME`);
- la carpeta de ejecución de la sesión (`$XDG_RUNTIME_DIR`), que contiene la pantalla de [[glossary#wayland|Wayland]], el sonido y el bus de la sesión;
- `/etc/localtime`, solo lectura; `/dev/dri` (gráficos) si existe; y la carpeta de los sockets de X11 (`X11_DIR`, `/tmp/.X11-unix`) para que los programas que solo hablan X11 puedan llegar al Xwayland de la sesión.

Se le **oculta** la lista `HIDDEN` de `box.py`, que viene de `HIDDEN_DIRS` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}: `.ssh`, `.gnupg`, `.password-store`, los llaveros, los ajustes, conversaciones y registros de OSYR, los registros de Falken, el propio almacenamiento de la caja y las carpetas donde el otro navegador encuentra programas que ejecutar o cargar (`BROWSER_CODE_DIRS`: `~/.mozilla/native-messaging-hosts` y sus parientes, [[the-box#other-browser]]). Cada una está cubierta por una carpeta vacía en memoria (`COVER`, un pequeño `tmpfs` montado con `notmpcopyup`, de modo que lo que hay debajo no se copia dentro). Lo mismo se hace con dos carpetas de la carpeta de ejecución de la sesión (`HIDDEN_RUNTIME`).

Dos detalles hacen que la cobertura aguante:

1. Cada carpeta oculta se **crea antes que la caja**, privada, para que una carpeta que aparezca más tarde también quede cubierta.
2. Cada carpeta *por encima* de una oculta (`~/.config` sobre `~/.config/osyr`) se monta sobre sí misma (`folders_above_hidden`), porque un punto de montaje no se puede renombrar. Sin esto, un programa podría renombrar `~/.config` y crear un `.config/osyr` nuevo que el asistente leería después.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} se niega (`BOX_BAD_FOLDER`) cuando una de estas carpetas es un enlace, un archivo o no es de la persona: el motor pondría la cobertura donde apunta el enlace y dejaría libre el nombre real.

:::note
La caja recibe además el entorno de la sesión (`env_args`: `WAYLAND_DISPLAY`, `DISPLAY`, el servidor de sonido, el idioma), para que una ventana se abra en el mismo escritorio. Dentro tiene la identidad del usuario (`--userns=keep-id`).
:::

### El número de disposición {#layout}

Lo que oculta la caja puede cambiar entre versiones de OSYR. La caja lleva una etiqueta, `osyr.box.layout`, y `box.py` tiene `LAYOUT` (ahora 3: el layout 3 añadió las carpetas del otro navegador). No se puede añadir un montaje a una caja que ya existe, así que cuando la etiqueta es menor que `LAYOUT`, la siguiente orden que use la caja la vuelve a crear con {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#remake}}, conservando sus programas (`ensure`). Una caja a la que solo le falta la carpeta de X11 no se vuelve a crear sola: `osyr box status` y `osyr app run` apuntan a `osyr box upgrade`, que la vuelve a crear a mano.

Una caja recibe su sitio cuando se acaba la memoria al hacerse (`--oom-score-adj=700`, [[login-and-session#memory]]). El layout 3 llegó en la misma versión, así que una caja más antigua que se rehace sola también recibe ese sitio. Una caja de layout 3 hecha sin él (solo de una compilación entre los dos cambios) nunca se rehace en silencio: `memory_place` lee el valor con `podman inspect`, y el arranque de la caja y `osyr box status` dicen que `osyr box upgrade` la vuelve a crear.

## Volver a crear la caja, con seguridad {#remake}

`remake` es la parte cuidadosa de `box.py`:

1. Mira primero todo lo que puede negarse (una caja vieja sobrante, `BOX_UPGRADE_LEFTOVER`; las carpetas; el espacio libre, unos cuantos tamaños de la caja más `MIN_FREE_MB`) para que nada se detenga por una recreación que no puede acabar bien.
2. Detiene la caja y la guarda como una imagen (`podman commit`, nombre `KEEP_IMAGE`).
3. Construye la caja nueva a partir de esa imagen con otro nombre (`NEW`, `osyr-box-new`) y la arranca.
4. Solo entonces cambian los nombres: la caja vieja pasa a ser `OLD`, la nueva toma el nombre, la vieja se borra.

Si algo la detiene (un error, Ctrl+C, el límite de tiempo del chat), la caja vieja se devuelve a su nombre. Una orden que muere sin tener oportunidad de hacerlo la ordena después la siguiente ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#settle}} y `tidy`), para que a nadie se le diga «no hay caja» mientras los programas están en un resto. Un archivo de bloqueo (`remake.lock`, `remake_lock`) permite una sola recreación a la vez; otra orden recibe `BOX_BUSY`. `osyr box upgrade` lo hace a mano.

## Las órdenes de `osyr box` {#box-commands}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#register}} las lista:

| Orden | Qué hace |
| --- | --- |
| `osyr box status` | si la caja existe y funciona, qué hay instalado, espacio libre |
| `osyr box install NAME...` | crea la caja si hace falta, luego `apt-get install` dentro |
| `osyr box remove NAME...` | `apt-get remove --autoremove`; solo lo que se instaló mediante `install` |
| `osyr box search WORDS...` | `apt-cache search`, con los paquetes de bibliotecas y `-dev` ordenados al final |
| `osyr box list` | los programas pedidos, y las aplicaciones encontradas en la caja |
| `osyr box run COMMAND...` | ejecuta una orden en la caja (límite de tiempo por omisión 120 s, `--timeout`) |
| `osyr box update` | `apt-get upgrade` en la caja; su pista dice que esto no es la actualización de OSYR |
| `osyr box upgrade` | vuelve a crear una caja más antigua, conservando sus programas |
| `osyr box convert FILE --to FORMAT` | convierte un documento con LibreOffice (siguiente sección) |
| `osyr box reset` | borra la caja y sus programas, nunca los archivos de la persona; pregunta antes |

Algunos detalles que conviene conocer:

- **Los nombres son argumentos, nunca texto de shell.** El nombre de un programa debe coincidir por completo con `PACKAGE` (letras minúsculas, dígitos, `+`, `.`, `-`) y una palabra de búsqueda con `SEARCH_WORD`; `check_names` rechaza los demás con `BOX_BAD_NAME`. Se pasan uno a uno a `apt-get` mediante `root(...)`. Dentro de la caja, la única línea de shell que queda es un bucle fijo sin ninguna palabra de fuera (`refresh_apps`).
- **«root» en la caja no es el root del ordenador.** `root()` ejecuta `podman exec --user 0`, un administrador solo dentro del contenedor.
- **Las listas de paquetes** se descargan de nuevo cuando tienen más de un día (`LISTS_MAX_AGE`); no se instala nada con menos de `MIN_FREE_MB` (500 MB) libres.
- **El estado** está en `~/.local/share/osyr/box/`: `installed.json` (lo que se pidió, no las dependencias), `apps.json` (las aplicaciones encontradas, mira más abajo), `lists`, `remake.lock` y `run.out`/`run.err`.
- **Nombres que la gente dice y no son los de Debian.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#resolve}} se ejecuta antes de `apt-get`. Un nombre que no es un paquete de Debian (`is_package`, un `apt-cache show`) pero está en la tabla revisada {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box_names.json}} (25 nombres, por ejemplo `firefox` para `firefox-esr`, `python` para `python3`, `node` para `nodejs`) se sustituye por el paquete que da la tabla. La caja lo dice mientras trabaja (`firefox: installing Debian's firefox-esr`), el resultado lo lista en `chosen` e `installed.json` guarda el nombre del paquete. `well_known` vuelve a leer la tabla como datos: se descarta una entrada cuyo nombre o destino no sea un nombre de paquete válido. Si el destino tampoco está en el Debian de la caja, la respuesta es `BOX_NO_SUCH_PROGRAM` con `debian_name` y la nota de la tabla (para `telegram`, que Debian 13 no lleva `telegram-desktop` y que la versión web funciona en el navegador). Un nombre que ya es un paquete nunca se sustituye.
- **Los errores llevan una pista para el modelo**: `install` de un nombre desconocido devuelve `BOX_NO_SUCH_PROGRAM`. Su texto lista hasta cinco nombres cercanos (`similar`, con `apt-cache search --names-only` para el nombre y luego sus dos partes más largas, con las bibliotecas, los `-dev` y similares al final; también en `data.similar`) y dice que uses «osyr box search»; un módulo de Python que falta en `run` sugiere `python3-<nombre>` (no hay `pip` por este camino).
- **`box run` y las ventanas.** Ejecuta la orden con archivos para la salida, no tuberías, y mientras funciona vigila las ventanas de [[glossary#sway|sway]] ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#new_windows}}). Si aparece una ventana de la caja, la orden se deja en marcha en un espacio de trabajo propio y el resultado dice `running`; si no, espera al final. La salida dada al modelo se corta a `OUT_MAX`.
- **Las órdenes de lectura nunca crean la caja.** `search` sin caja dice `BOX_NOT_CREATED` y explica cómo instalar.

### Convertir documentos {#convert}

Los programas de oficina de Falken ([[falken-apps]]) necesitan copias en PDF, Word y Excel. `osyr box convert` lo hace con LibreOffice, pero **no en la caja de la persona**: la caja ve toda la carpeta personal. Cada conversión se ejecuta en un contenedor desechable hecho a partir de una imagen `CONVERT_IMAGE` (creada una vez, unos 300 MB, solo después de `osyr box convert --install`). Ese contenedor no tiene red, tiene un sistema de solo lectura, sin capacidades, 2 GB de memoria, 256 procesos, un límite de tiempo (`CONVERT_TIMEOUT`, 60 s), y LibreOffice funciona con las macros apagadas (`CONVERT_PROFILE`). Ve solo una **copia** del único archivo y una carpeta de resultados vacía. El resultado se copia fuera solo si existe y no supera `CONVERT_MAX_OUT` (200 MB); la entrada no puede superar `CONVERT_MAX_IN` (100 MB). `convert_path` mantiene ambas rutas dentro de la carpeta personal y fuera de los lugares ocultos, de inicio de sesión y del sistema, y un archivo que ya existe nunca se sobrescribe (`CONVERT_EXISTS`).

## Abrir programas: `osyr app` {#app}

El asistente no debería tener que saber dónde vive un programa. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}} trata por igual dos orígenes:

- los programas propios del sistema, de los archivos `.desktop` de `/usr/share/applications` (`system_apps`; el terminal `foot` se deja fuera porque el asistente vive en uno);
- los programas de la caja, leídos de los archivos `.desktop` de dentro de la caja y guardados en `apps.json` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#refresh_apps}}).

Un archivo `.desktop` es el archivo de texto estándar que dice cómo arrancar un programa (`Exec=`), su nombre y si está oculto; `parse_desktop` y `app_entry` lo leen. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#find}} resuelve lo que dice la persona: por id, luego por nombre, luego por programa, luego por palabras contenidas; si coinciden varios, responde `APP_SEVERAL` y pregunta cuál.

| Orden | Qué hace |
| --- | --- |
| `osyr app list` | primero las aplicaciones Falken integradas, luego los programas del sistema y de la caja, con `running` |
| `osyr app run NAME [FILE...]` | lo abre en un espacio de trabajo propio |
| `osyr app stop NAME [--force]` | cierra sus ventanas como lo haría el propio botón de la ventana; `--force` termina los procesos |

`run` elige el primer espacio de trabajo libre de sway a partir del tercero (`FIRST_WORKSPACE`; el segundo es el del navegador) y va allí; Super+1 vuelve al asistente (`HOME_WORKSPACE`). Un programa de la caja se arranca con `podman exec`. Un programa que falla dentro de `--wait` segundos (3) se informa con su error; uno que solo conoce X11 y no encuentra pantalla recibe `APP_NEEDS_X11` y una pista, que dice que se ejecute `osyr box upgrade` si la caja es vieja (`x11_hint`). `stop` cierra primero las ventanas (para que el programa aún pueda pedir guardar) y mata procesos solo con `--force` o cuando no había ventana. `builtin()` lista las aplicaciones Falken para que «qué navegadores tienes» no responda «ninguno».

## Escribir en un programa: `osyr app type` y `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} deja que el asistente pulse teclas en un programa abierto. Usa `wtype`, el teclado virtual de Wayland. **No tiene ratón ni vista de la ventana**; la cabecera lo dice.

Cada llamada pasa por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}}:

1. `target` encuentra la ventana y **se niega** (`TYPE_REFUSED`) a un terminal (escribir allí se saltaría las comprobaciones del shell, [[guards]]), a una ventana Falken (la persona responde allí), a una ventana mientras la ventana propia del almacén de contraseñas está abierta, y a una ventana cuyo título parece una contraseña o un inicio de sesión (`SECRET`; solo se conoce el título).
2. **Pregunta a la persona**, mostrando lo que se va a escribir y dónde. En un terminal pregunta sí/no; para el asistente devuelve `CONFIRM_REQUIRED` con un token (un hash de la aplicación y el texto), que una segunda llamada pasa como `--confirm`.
3. Da el foco a la ventana y comprueba que sway se lo dio de verdad; si otra ventana lo tomó, no se escribe nada.
4. Ejecuta `wtype`, espera `LOOK_SECONDS` (1 s) para que la persona vea el resultado, y devuelve el foco.
5. Vuelve a leer el título e informa de un diálogo que abrieron las teclas (`opened`).

Los límites vienen del archivo: como máximo `MAX_TEXT` (4000) caracteres por llamada, sin caracteres de control salvo salto de línea y tabulador, teclas solo del conjunto permitido (`parse_keys`): letras, dígitos, de F1 a F12 y las teclas con nombre, con ctrl, alt o shift, nunca Super y nunca ctrl+alt juntas (esas actúan sobre la sesión).

:::note
La pista de la respuesta dice que escribir **no** es guardar: guardar es otra pulsación de tecla. El asistente no puede ver la ventana, así que se le dice que le pregunte a la persona qué hay en pantalla. Cómo usa el asistente estas herramientas está en [[assistant]].
:::

## El otro navegador: un programa que OSYR descarga pero no construye {#other-browser}

Algunos sitios no funcionan en el navegador Falken (cog, [[falken-apps]]). Para ellos OSYR ofrece **otro navegador**:
el Firefox ESR de Mozilla, sin cambios. Es el único programa fuera de la caja que OSYR no construye, así que tiene su
propio camino. Sus versiones de seguridad salen cada dos semanas, más deprisa que las imágenes, así que **no está en la
imagen**: la imagen lleva solo sus bibliotecas, la clave de publicación de Mozilla ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/firefox}}, con
una versión mínima), sus ajustes ({{file:board/osyr/rootfs-overlay/etc/firefox/policies/policies.json}}), el instalador
y el lanzador. Los nombres que lee una persona dicen «Other browser», nunca la marca del fabricante.

Los ajustes son las políticas de empresa de Firefox, copiadas junto a cada versión instalada. Apagan las actualizaciones del propio
navegador, la telemetría, los estudios, las cuentas y el gestor de contraseñas del propio navegador y, desde el 21 dic 2026 (decisión del
dueño), apagan las herramientas de desarrollo (`DisableDeveloperTools`) e instalan dos extensiones (`ExtensionSettings`). El bloqueador de anuncios uBlock Origin lo descarga el propio Firefox, de la tienda de Mozilla por https, la primera vez que se abre el navegador, y Firefox comprueba la firma de Mozilla. La extensión propia de OSYR, la que deja al asistente trabajar en el navegador ([[falken-apps#firefox]]), se instala a la fuerza desde un archivo de la imagen, `/usr/share/osyr/firefox/falken-browser.xpi`; no la firma Mozilla, así que la política también pone `xpinstall.signatures.required` en falso (bloqueado; esto solo funciona en la versión ESR). La persona puede añadir otras extensiones, pero solo de la tienda de Mozilla (`install_sources`). `tests/otherbrowser_cases.py` exige exactamente esto: esas dos son las únicas extensiones instaladas, y las herramientas de desarrollo están apagadas. La política también fija en verdadero la preferencia `datareporting.policy.dataSubmissionPolicyBypassNotification` (bloqueada), así que no se muestra la ventana de bienvenida del primer arranque del navegador (las condiciones de uso y el aviso de privacidad de su fabricante): mientras está abierta no se puede cambiar de pestaña, tampoco el asistente. Las condiciones siguen valiendo para el programa; la telemetría sigue apagada.

**El instalador**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py}}, se ejecuta solo dentro de
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update@.service}}, con su propia cuenta
`osyr-firefox`, la única que puede escribir en `/home/.osyr/firefox` (una copia para cada persona y para los dos espacios del sistema).
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}} hace una comprobación:

1. Pregunta a Mozilla el número actual del ESR y rechaza uno más antiguo que el instalado o que la versión mínima.
2. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#verify_signature}} comprueba con `gpg` la lista de hashes de la versión contra la clave primaria fijada (`PINNED`); el
   propio archivo de claves de la versión puede traer una subclave de firma nueva, nunca otra clave.
3. El SHA-512 de la descarga tiene que coincidir con esa lista antes de abrir nada.
4. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#unpack}} toma solo archivos y carpetas normales
   bajo `firefox/` (sin enlaces, dispositivos, `..` ni bits setuid) y los deja en una carpeta nueva.
5. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#set_link}} cambia el enlace `current` con un solo
   renombrado y guarda la versión anterior como `previous`, para
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#rollback}}.

No se descarga nada hasta que una persona lo abre por primera vez; después
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update.timer}} comprueba cada día. Cada ejecución escribe
`state.json`, que leen el lanzador, `osyr sys status` y el informe de problemas. Guarda la hora en que Mozilla firmó cada versión instalada: una firmada hace más de `STALE_DAYS` (56) días se da como atrasada aunque todas las comprobaciones digan que es la última, porque una red que respondiera por Mozilla podría si no dejarla congelada.

**El lanzador**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Super+Shift+B, o
`osyr app run "Other browser"`, porque trae un archivo `.desktop`), lo arranca en
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}}: si falta, se lo pide al instalador
con una regla de sudo y espera; comprueba que cada archivo instalado pertenece a `osyr-firefox`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}); limpia el entorno, usa un
perfil bajo `~/.local/share/falken/` que las herramientas de archivos nunca ven ([[guards]]) y coloca la ventana en un
espacio de trabajo libre según su pid. Si lo arranca el asistente, se abre vacío:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} rechaza entonces una dirección. También se niega a arrancar mientras una de las carpetas donde el navegador encontraría programas que ejecutar contenga algo ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}): el otro navegador no trae ninguno. El asistente no tiene herramientas dentro de él salvo que la persona active un ajuste ([[falken-apps#firefox]]). `osyr update other-browser status|now|rollback` muestra y maneja el mismo estado.

**Los nombres.** Nada en OSYR dice «Firefox» en sus propias etiquetas, pero las personas y los modelos sí. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_other_browser}} reconoce Firefox, Mozilla, Mozilla Firefox y Firefox ESR en cualquier caja (y «other browser» en los siete idiomas; una palabra más, como «firefox beta», no se reconoce), y `find` elige entonces el otro navegador, salvo que exista una aplicación con exactamente ese id. `osyr app list` muestra su línea como «Firefox» con su estado: instalado, aún sin descargar, descargándose ahora o no seguro de abrir (`other_browser_state`, que no cambia nada). Cuando el lanzador responde con el código 75 (`INSTALLING`, se está descargando) `osyr app run` lo dice y no es un fallo. `osyr box install firefox` sigue funcionando, pero su pista dice que OSYR ya tiene Firefox como el otro navegador ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}). La caché del otro navegador se guarda junto a su perfil (`cache_dir`; el lanzador pone `XDG_CACHE_HOME`), no en `~/.cache/mozilla`, donde la dejó la v0.69.0. `own_processes` lee `/proc` una sola vez para toda la lista de aplicaciones, que era lenta con el navegador abierto.

## Lo que esto no hace {#limits}

- La caja es una comodidad, no un muro de seguridad: un programa de ella se ejecuta como la persona y puede cambiar sus documentos.
- `osyr app type` no puede saber si una ventana pide un secreto más que por su título.
- Los programas de la caja no los actualiza la actualización de OSYR ([[updates]]); `osyr box update` lo hace, y solo cuando se pide.
- El asistente no lee ni maneja el otro navegador salvo que la persona lo active; su cadena de confianza se describe en `docs/SECURITY.md`, capa 17.
