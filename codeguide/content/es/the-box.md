---
id: the-box
title: La caja, para los programas que no están en OSYR
short: La caja
summary: Por qué el sistema no tiene gestor de paquetes, cómo osyr box mantiene un contenedor Debian por persona para todo lo demás, y cómo osyr app abre programas y escribe en ellos.
commit: 5b8e5043
---

## Por qué existe esta pieza {#why}

El sistema de OSYR se **sustituye entero** con una actualización ([[updates]]): los archivos del sistema en marcha son una imagen, no algo que una persona edite paquete a paquete. Por eso OSYR no tiene gestor de paquetes (ni `apt` ni `dnf`). [[glossary#buildroot|Buildroot]], la herramienta que construye la imagen ([[build-and-image]]), no hace paquetes binarios en absoluto.

Aun así, la gente quiere más programas: un reproductor de vídeo, una herramienta de dibujo, un módulo de Python para un script. La respuesta de OSYR es **la caja**: un contenedor con Debian estable dentro, donde los programas se instalan con el propio gestor de paquetes de Debian. Un **contenedor** es un conjunto de procesos que ven su propia copia de los archivos del sistema mientras comparten el kernel del ordenador. El programa que lo ejecuta es **podman**, que funciona como la persona, sin root.

Hay una caja por persona. Se crea la primera vez que se instala algo. Vive en la propia carpeta de la persona (`~/.local/share/containers`), así que una actualización del sistema no la toca. `box.py` no hace nada sobre el cifrado por sí mismo: en un disco instalado la caja está simplemente dentro de la carpeta personal cifrada de la persona ([[people-and-homes]]); en la memoria USB, cuya carpeta personal no está cifrada, tampoco lo está la caja.

:::why
La caja mantiene limpio el sistema ante todo. Un programa de la caja se ejecuta como la persona, ve los archivos de la persona, muestra ventanas y reproduce sonido, y puede leer y cambiar los documentos (la propia cabecera del archivo lo dice). Lo que *no* ve son las carpetas que contienen claves y contraseñas, el estado propio de OSYR y los sockets de la propia sesión, con los que podría actuar fuera de la caja, como muestra la sección siguiente.
:::

Tres archivos forman la pieza:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}: la caja en sí, y `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}: `osyr app list|run|stop`, abrir programas (también los propios de OSYR).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}}: `osyr app type` y `osyr app key`, el teclado de un programa abierto.

Los tres son órdenes del único programa `osyr` ([[osyr-cli]]) y responden con la misma forma de resultado.

## Lo que ve la caja y lo que no {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} construye la caja con un solo `podman create`; lo que ve es la lista de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view_args}}:

- la carpeta personal de la persona, en la misma ruta (`-v $HOME:$HOME`);
- en lugar de la carpeta de ejecución de la sesión (`$XDG_RUNTIME_DIR`), **una carpeta propia** (`VIEW`, sección siguiente);
- `/etc/localtime`, solo lectura; `/dev/dri` (gráficos) si existe; y la carpeta de los sockets de X11 (`X11_DIR`, `/tmp/.X11-unix`) para que los programas que solo hablan X11 puedan llegar al Xwayland de la sesión.

Se le **oculta** la lista `HIDDEN` de `box.py`, que viene de `HIDDEN_DIRS` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}: `.ssh`, `.gnupg`, `.password-store`, los llaveros, los ajustes, conversaciones y registros de OSYR, los registros de Falken, el propio almacenamiento de la caja, los ajustes propios de podman (`~/.config/containers`) y las carpetas donde el otro navegador encuentra programas que ejecutar o cargar (`BROWSER_CODE_DIRS`: `~/.mozilla/native-messaging-hosts` y sus parientes, [[the-box#other-browser]]). Cada una está cubierta por una carpeta vacía en memoria (`COVER`, un pequeño `tmpfs` montado con `notmpcopyup`, de modo que lo que hay debajo no se copia dentro). `~/osyr-keys`, carpeta de claves para el shell y las herramientas de archivos, es la única que la caja no cubre.

Dos detalles hacen que la cobertura aguante:

1. Cada carpeta oculta se **crea antes que la caja**, privada, para que una carpeta que aparezca más tarde también quede cubierta.
2. Cada carpeta *por encima* de una oculta (`~/.config` sobre `~/.config/osyr`) se monta sobre sí misma (`folders_above_hidden`), porque un punto de montaje no se puede renombrar. Sin esto, un programa podría renombrar `~/.config` y crear un `.config/osyr` nuevo que el asistente leería después.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} se niega (`BOX_BAD_FOLDER`) cuando una de estas carpetas es un enlace, un archivo o no es de la persona: el motor pondría la cobertura donde apunta el enlace y dejaría libre el nombre real.

:::note
Las variables de la caja se construyen desde cero (`env_args`; `podman exec` no pasa ninguna de quien llama): la pantalla, el servidor de sonido, el idioma. No hay `SWAYSOCK` ni socket de agente; el bus de la sesión se apaga por su nombre (`DBUS_SESSION_BUS_ADDRESS=disabled:`), así que los avisos de escritorio de los programas de la caja no se muestran; `WAYLAND_DISPLAY` se pone solo cuando existe el socket aislado; git dentro de la caja guarda sus ajustes en `~/.config/osyr-box/gitconfig` (`GIT_CONFIG_GLOBAL`). Dentro tiene la identidad del usuario (`--userns=keep-id`).
:::

### La carpeta de la sesión: una lista de permitidos {#view}

La carpeta de ejecución de la sesión contiene el bus de la sesión, el socket del gestor de usuario, el socket de control de sway, los sockets de PipeWire y los archivos propios de OSYR (entre ellos el buzón de la voz). Un programa que llegara a ellos podría arrancar programas fuera de la caja. Por eso, desde el layout 4, la caja recibe `$XDG_RUNTIME_DIR/osyr-box`, montada donde está la carpeta de la sesión, y {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view}} pone en ella solo dos cosas cada vez que arranca la caja (después de vaciarla):

- `pulse/native`, un enlace duro al socket del servidor de sonido **propio** de la caja (más abajo), nunca el de la sesión;
- `wayland-0`, un enlace duro a un socket de Wayland que sway trata como **aislado**.

Nada que aparezca después en la carpeta de la sesión se ve desde la caja. `box.py` toca la carpeta solo a través de carpetas abiertas sin seguir enlaces, porque los programas de la caja pueden escribir allí.

El socket aislado lo hace {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wlsec.py#sandboxed_socket}}, unas pocas líneas de Python que hablan directamente el protocolo de Wayland: piden a sway, mediante el protocolo `wp_security_context_manager_v1`, un socket de escucha cuyos clientes quedan marcados como aislados (motor `org.osyr.box`, id de aplicación `osyr-box`). Entonces sway oculta a esos programas los protocolos con privilegios: escribir o apuntar en nombre de la persona, copiar la pantalla, leer el portapapeles sin tener el foco, la lista de todas las ventanas, los paneles por encima de todo, la pantalla de bloqueo. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#wayland_listener}} hace uno de esos sockets por cada sway (por el id de proceso de sway), en la carpeta propia de OSYR, y lo reutiliza. Cuando sway se niega, la caja no recibe ningún socket de Wayland y sus programas pasan a X11.

### El sonido: un servidor propio {#sound}

El socket de PulseAudio de la sesión (servido por `pipewire-pulse`) carga cualquier módulo que un cliente pida, y un módulo se ejecuta fuera de la caja. Por eso el `pulse/native` de la caja es el socket de {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-pulse.service}}, una unidad de usuario que `box.py` arranca cuando hace falta (nunca habilitada). No carga ningún módulo que un cliente pida (`pulse.allow-module-loading = false`), lee solo los ajustes de la imagen (`PIPEWIRE_CONFIG_DIR=/usr/share/pipewire`) y reproduce en el mismo grafo de sonido. Cuando no puede arrancar, la caja se queda sin sonido, nunca con el socket de la sesión.

Una constante, `MICROPHONE` en `box.py` (`False` desde la v0.71.0, decisión del propietario: los programas de la caja reproducen sonido pero no pueden grabar; ninguna orden lo activa: lo que abre el micrófono es un permiso para un programa, más abajo), elige su archivo de ajustes: {{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse-mic.conf}} (sonido de salida y de entrada) o {{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse.conf}}, cuyos clientes llegan con el acceso `osyr-box`; el script de WirePlumber {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/scripts/client/osyr-box-access.lua}} (cargado por {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/wireplumber.conf.d/50-osyr-box.conf}}) les quita entonces el nodo de captura. El propio WirePlumber lee solo los ajustes y scripts de la imagen ({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/wireplumber.service.d/osyr-config.conf}}), así que un archivo de la carpeta personal no puede devolver la captura. La elección se escribe en `$XDG_RUNTIME_DIR/osyr/box-pulse.env`, que la caja no ve; cuando ese archivo nombra el otro (una sesión iniciada con el interruptor al revés), el servidor se vuelve a iniciar.

*Novedad de la v0.72.0: el párrafo siguiente.* A un programa se le puede dar aun así el micrófono, mediante un segundo servidor de sonido que no es el de la caja: mira «El terminal de la persona, la cámara y el micrófono» ([[the-box#terminal]]).

### Archivos que ejecuta la sesión: solo lectura {#session-files}

Un programa de la caja escribe en la carpeta personal como la persona, y algunos archivos de esa carpeta se ejecutan después fuera de la caja: por bash, sway, el gestor de usuario, el servidor de sonido, git. Esos lugares están listados en `zones.py` (`SESSION_FILES`, `SESSION_DIRS`: `.bashrc`, `.profile`, `.config/sway`, `.config/systemd`, `.config/autostart`, `.config/pipewire`, `.gitconfig` y más) y `view_args` monta cada uno sobre sí mismo en **solo lectura** dentro de la caja. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#session_places}} crea antes el que falte, para que el montaje tenga sitio: vacío, salvo `.bash_profile` y `.inputrc`, hechos con lo que bash y readline leerían sin ellos (`MADE_CONTENT`). Un enlace ahí detiene la caja con `BOX_BAD_FOLDER`. `~/.local/bin` y `~/.local/lib` siguen siendo escribibles a propósito: nada de la sesión se ejecuta desde ellos.

### Los ajustes de podman {#podman}

Sin ayuda, podman también lee ajustes de `~/.config/containers`, donde un archivo podría dar al siguiente contenedor un gancho que se ejecute fuera de él o montar en él cualquier carpeta. Cada llamada a podman de OSYR se ejecuta con {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#podman_env}}: `CONTAINERS_CONF`, `CONTAINERS_STORAGE_CONF` y `REGISTRY_AUTH_FILE` apuntan a los archivos de la imagen en {{dir:board/osyr/rootfs-overlay/usr/share/containers/osyr}}, y se descartan las variables que enviarían a podman a otro sitio (`PODMAN_ENV_DROP`). Lo que las variables no pueden cerrar se cierra ocultando `~/.config/containers` a la caja. El archivo fijado {{file:board/osyr/rootfs-overlay/usr/share/containers/osyr/containers.conf}} también dice a la red de la caja (pasta) que no asigne dentro de la caja la dirección propia del ordenador (`--map-guest-addr none`). Una carpeta que ahí no esté vacía se anota una vez por arranque en el registro (`BOX_PODMAN_CONFIG_IGNORED`).

### El número de disposición {#layout}

Lo que oculta la caja puede cambiar entre versiones de OSYR. La caja lleva una etiqueta, `osyr.box.layout`, y `box.py` tiene `LAYOUT` (ahora 4: el layout 3 añadió las carpetas del otro navegador, el layout 4 la carpeta de ejecución propia de la caja y los archivos de la sesión en solo lectura). No se puede añadir un montaje a una caja que ya existe, así que cuando la etiqueta es menor que `LAYOUT`, la siguiente orden que use la caja la vuelve a crear con {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#remake}}, conservando sus programas (`ensure`). Una caja a la que solo le falta la carpeta de X11 no se vuelve a crear sola: `osyr box status` y `osyr app run` apuntan a `osyr box upgrade`, que la vuelve a crear a mano.

Una caja recibe su sitio cuando se acaba la memoria al hacerse (`--oom-score-adj=700`, [[login-and-session#memory]]). El layout 3 llegó en la misma versión, así que una caja más antigua que se rehace sola también recibe ese sitio. Una caja de layout 3 hecha sin él (solo de una compilación entre los dos cambios) nunca se rehace en silencio: `memory_place` lee el valor con `podman inspect`, y el arranque de la caja y `osyr box status` dicen que `osyr box upgrade` la vuelve a crear.

## Volver a crear la caja, con seguridad {#remake}

`remake` es la parte cuidadosa de `box.py`:

1. Mira primero todo lo que puede negarse (una caja vieja sobrante, `BOX_UPGRADE_LEFTOVER`; las carpetas; el espacio libre, unos cuantos tamaños de la caja más `MIN_FREE_MB`) para que nada se detenga por una recreación que no puede acabar bien.
2. Detiene la caja y la guarda como una imagen (`podman commit`, nombre `KEEP_IMAGE`).
3. Construye la caja nueva a partir de esa imagen con otro nombre (`NEW`, `osyr-box-new`) y la arranca.
4. Solo entonces cambian los nombres: la caja vieja pasa a ser `OLD`, la nueva toma el nombre, la vieja se borra.

Si algo la detiene (un error, Ctrl+C, el límite de tiempo del chat), la caja vieja se devuelve a su nombre. Una orden que muere sin tener oportunidad de hacerlo la ordena después la siguiente ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#settle}} y `tidy`), para que a nadie se le diga «no hay caja» mientras los programas están en un resto. Un archivo de bloqueo (`remake.lock`, `remake_lock`) permite una sola recreación a la vez; otra orden recibe `BOX_BUSY`. Una recreación se rechaza, sin detener nada, mientras un programa de la caja está en marcha (`BOX_PROGRAMS_OPEN`, nombrándolos) o tiene la cámara (`BOX_CAMERA_IN_USE`) o el micrófono (`BOX_MICROPHONE_IN_USE`, v0.72.0). `osyr box upgrade` lo hace a mano.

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
| `osyr box shell [FOLDER]` | un terminal dentro de la caja, solo para la persona (sección siguiente) |
| `osyr box term PROGRAM...` | un programa de la caja con un terminal, solo para la persona; `--camera` le da la cámara, `--microphone` el micrófono (v0.72.0); `--camera --microphone` los dos en un contenedor (hacen falta los dos permisos) |
| `osyr box camera [allow\|forget PROGRAM [FILE]]` | qué programas de la caja pueden usar la cámara, solo para la persona |
| `osyr box microphone [allow\|forget PROGRAM [FILE]]` | qué programas de la caja pueden usar el micrófono, solo para la persona (v0.72.0) |
| `osyr box repair-home PATH...` | archivos de la carpeta personal que un programa de la caja dio a otro propietario, de nuevo de la persona |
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

### El terminal de la persona, la cámara y el micrófono {#terminal}

`osyr box shell` y `osyr box term` abren la caja en el propio terminal de la persona: `shell` ejecuta bash con el indicador `(box)` y las teclas de deshacer y rehacer de OSYR (Ctrl+Z, Ctrl+Y, [[desktop#editkeys]]; `shell_rc` envía su texto, porque la caja no ve el archivo), `term` ejecuta un programa (por ejemplo una herramienta de línea de órdenes que quiere un terminal). Ambos usan {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#terminal_session}} (`podman exec -it`, en una carpeta dentro de la carpeta personal) y a ambos se les **niega el asistente**: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#person_only}} responde `USER_ONLY` cuando la entrada no es un terminal o está puesta la variable del chat `OSYR_CHAT_SESSION`.

La caja en sí nunca tiene la cámara. La persona puede dársela a **un programa**: `osyr box camera allow PROGRAM` anota el archivo al que se resuelve dentro de la caja (para un intérprete como `python3`, el archivo del script, nunca el intérprete solo) en `camera.json`, un archivo que la caja no ve; `osyr box term --camera PROGRAM` lo arranca entonces. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} lo ejecuta en un segundo contenedor de vida corta (`osyr-box-camera`) sobre los archivos propios de la caja, en solo lectura, sin red, con la carpeta personal en solo lectura salvo la carpeta donde se arrancó (`camera_writable`), una carpeta de ejecución propia y solo la cámara elegida, como `/dev/video0`. Uno a la vez (un bloqueo). Un aviso de escritorio dice cuándo empieza y cuándo acaba, la barra muestra `● CAM` y `camera.log` recibe una línea en cada extremo. Cuando el programa ha terminado, `box.py` busca cualquier proceso de la persona que aún tenga la cámara abierta (`camera.holders`, por el propio dispositivo) y lo dice en un aviso que se queda (`BOX_CAMERA_STILL_IN_USE`).

**El micrófono, de la misma manera** (*novedad de la v0.72.0*). El servidor de sonido propio de la caja no puede grabar (`MICROPHONE = False`) y no distingue los programas de sus clientes, así que un permiso «para un programa» no podría mantenerse dentro de la caja. Por eso el permiso es para un programa arrancado aparte. `osyr box microphone allow PROGRAM` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_allow}}) anota el programa, o para un intérprete el archivo del script, en `microphone.json` (0600, oculto a la caja); `forget` lo retira, y `osyr box microphone` a secas los lista. Ambos son solo de la persona ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#microphone_refused}}: `USER_ONLY` para el asistente o sin terminal, y el chat rechaza la orden antes de ejecutarla). `osyr box term --microphone PROGRAM` llama entonces a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_session}}. Construye un contenedor del tipo del de la cámara (`osyr-box-mic`: los archivos de la caja en solo lectura, sin red, la carpeta personal en solo lectura salvo la carpeta donde se arrancó, uno a la vez por un bloqueo, sin cámara) con una vista propia de la carpeta de la sesión (`VIEW_MIC`, hecha por `camera_view(..., mic=True)`). El `pulse/native` de esa vista es el socket de {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-mic-pulse.service}}, un segundo servidor de sonido que se arranca para la ejecución y se para cuando el programa acaba. Sus ajustes ({{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-mic-pulse.conf}}) no cargan ningún módulo que un cliente pida y hacen que sus clientes lleguen con el acceso `osyr-box-mic`; el script de WirePlumber `osyr-box-access.lua` les da los micrófonos reales (un nodo de captura de una tarjeta de sonido o de un dispositivo Bluetooth) y oculta cualquier otro nodo de captura, uno virtual o poco claro incluido. Ese socket se enlaza solo en la vista de ese contenedor y en ningún otro sitio, así que los programas de la caja nunca tienen un camino hasta él. Un aviso dice cuándo se da el micrófono y cuándo se devuelve, `microphone.log` recibe una línea en cada extremo (programa y horas, nunca lo que se oyó), y `osyr box status` dice quién puede tenerlo y si está en uso. No se muestra en la barra (`● TALK` y `● REC` son grabaciones propias de OSYR). No impide que el programa grabe lo que suenan los altavoces, como ya puede todo programa de la caja, ni que pase lo que oyó por la carpeta donde puede escribir. Mientras se ejecuta, se rechaza rehacer la caja, `reset` o una actualización de la caja (`BOX_MICROPHONE_IN_USE`).

**Los dos a la vez.** Un programa que necesita la cámara y el micrófono, como una videollamada, recibe ambos con `osyr box term --camera --microphone PROGRAM`. Hasta la v0.72.0 esto se rechazaba con `USAGE`; ahora llama a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} con `with_mic=True`. El programa necesita **los dos** permisos, cada uno de su propia lista: sin el de la cámara la respuesta es `BOX_CAMERA_NOT_ALLOWED`, sin el del micrófono `BOX_MICROPHONE_NOT_ALLOWED`, cada una con la orden que lo permite. Los dos bloqueos tienen que estar libres (`BOX_CAMERA_IN_USE`, `BOX_MICROPHONE_IN_USE`), así que no arranca nada salvo que lo estén ambos. Es un único contenedor (`osyr-box-camera`, el de la cámara) que recibe el nodo de la cámara y la vista del servidor de sonido propio del micrófono (`VIEW_MIC`). Cada permiso conserva su propio aviso, su línea de registro (`camera.log`, `microphone.log`) y su traza, y cuando el programa termina se detiene el servidor de sonido del micrófono y se quitan las dos marcas. Si no se puede crear la vista del micrófono, se detiene el servidor y se anota el rechazo.

Un programa ejecutado como administrador de la caja puede dar archivos de la carpeta personal a otro propietario, de modo que la persona ya no pueda abrirlos; `osyr box repair-home` se los devuelve (`podman unshare chown`), solo dentro de la carpeta personal y nunca el almacenamiento propio de la caja.

El propio terminal está ajustado contra lo que un programa de dentro puede pedirle: {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} apaga OSC 52 (leer o rellenar el portapapeles) y hace que los avisos propios del terminal no muestren nada.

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
| `osyr app run NAME [FILE...] [--desktop N]` | lo abre en un escritorio propio, o en el que se indique (v0.72.0: `--desktop`). Un nombre de dos palabras sin comillas (`osyr app run Other browser`) se vuelve a unir en un solo nombre (`name_in_words`) |
| `osyr app move APP DESKTOP` | mueve sus ventanas a un escritorio (v0.72.0) |
| `osyr app where [APP]` | dice en qué escritorio y pantalla están sus ventanas; sin nombre, todos los escritorios (v0.72.0) |
| `osyr app stop NAME [--force]` | cierra sus ventanas como lo haría el propio botón de la ventana; `--force` termina los procesos |

`run` elige el primer espacio de trabajo libre de sway a partir del tercero (`FIRST_WORKSPACE`; el segundo es el del navegador) y va allí; Super+1 vuelve al asistente (`HOME_WORKSPACE`). Un programa de la caja se arranca con `podman exec`. Un programa que falla dentro de `--wait` segundos (3) se informa con su error y la persona vuelve al espacio de trabajo en que estaba (`back_to`; antes, siempre al del asistente); uno que solo conoce X11 y no encuentra pantalla recibe `APP_NEEDS_X11` y una pista, que dice que se ejecute `osyr box upgrade` si la caja es vieja (`x11_hint`). `stop` cierra primero las ventanas (para que el programa aún pueda pedir guardar) y mata procesos solo con `--force` o cuando no había ventana. `builtin()` lista las aplicaciones Falken para que «qué navegadores tienes» no responda «ninguno». En la v0.72.0, `run` dice además dónde está de verdad la ventana, tal como la lee de sway {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#await_windows}} (hasta `WINDOW_WAIT`, 4 segundos; `DESKTOP_WAIT`, 15, con `--desktop`): véase [[the-box#desktops]].

Un nombre de varias palabras escrito sin comillas es una trampa para el analizador de órdenes, que toma cada palabra después de la primera por un archivo (el 22 de diciembre de 2026 `osyr app run Other browser` contestó `APP_NO_SUCH_FILE`). Por eso `run` llama primero a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#name_in_words}}: si el primer «archivo» no es una dirección ni un archivo que exista, prueba la primera palabra unida a las siguientes, de la más larga a la más corta, y cuando las palabras juntas son «el navegador», el Other browser o exactamente el id o el nombre de una aplicación, pasan a ser la aplicación y el resto sigue siendo sus archivos. Si de verdad falta un archivo, la pista ahora lo dice y explica cómo dar el nombre de un programa (su id de `osyr app list`, o entre comillas).

## Dónde están las ventanas y cómo moverlas {#desktops}

En la v0.72.0. Un **escritorio** es aquí uno de los espacios de trabajo de sway (Super+1 a Super+5; cada escritorio vive en una pantalla, con el nombre que le da `osyr screen list`: `laptop`, `monitor`, `monitor 2`). Está **a la vista** cuando es el que muestra una pantalla. [[glossary#desk]] es el número que dice la persona. El motivo de este código es un fallo real (22 dic 2026): una persona pidió el navegador «en el escritorio 2», el resultado no decía nada de escritorios y el modelo respondió que estaba allí, falsamente y dos veces más tras ser corregido. Desde entonces todo resultado que abre un programa dice dónde está su ventana, leído de sway, nunca supuesto.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py}} hace el trabajo para las órdenes del chat, las aplicaciones Falken y las herramientas del navegador:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#look}} lee una vez el árbol, los espacios de trabajo y las salidas de sway en una `View`; solo lee el id de contenedor, el pid, el app id, el escritorio y la pantalla de una ventana, nunca su título. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#View.where}} da `{"desktop", "screen", "desktop_shown"}` (una ventana en el scratchpad de sway no está en ningún escritorio) y {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#where_pid}} el lugar de un proceso (de varias ventanas, la mirada en último lugar, por el orden de foco de sway, nunca la primera del árbol).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#target}} convierte lo dicho en un escritorio: un número de 1 a `MAX_NUMBER` (5; uno que aún no existe se crea, porque las teclas llegan solo hasta el 5), el número o nombre de un escritorio que existe, o el nombre de una pantalla (el escritorio que muestra). Cualquier otra cosa es `APP_NO_DESKTOP`; una pantalla apagada lo dice.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#move}} envía los contenedores al escritorio y luego lee sway otra vez hasta que todos están allí, como mucho `VERIFY_WAIT` (1,5 s). El «éxito» de sway nunca se cree (en el portátil radeon del proyecto lo dijo para movimientos que no ocurrieron): el resultado es `APP_MOVE_FAILED`, con dónde están de verdad las ventanas.

`osyr app move` y `osyr app where` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#move}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#where}}) toman lo que la persona nombró: una aplicación, `chat`, `front` (la ventana de delante) o `browser`. Las palabras «al escritorio número» delante del número, en los siete idiomas, no forman parte del nombre (`split_move`). Los resultados llevan el lugar como campos de datos (`desktop`, `screen`, `desktop_shown` y `windows` cuando están en varios escritorios), `osyr app list` añade `desktops` y `screens` a un programa abierto, y los resultados de las herramientas del navegador también los llevan ([[falken-apps#browser]]). No se recuerda nada: un programa movido se queda allí durante la sesión y en el próximo arranque se abre de nuevo en un escritorio propio. Los errores:

| Código | Cuándo |
| --- | --- |
| `APP_NO_SESSION` | no hay sway al que preguntar |
| `APP_NO_DESKTOP` | no es un escritorio (o es una pantalla apagada) |
| `APP_NOT_RUNNING` | el programa no tiene ventana |
| `APP_MOVE_FAILED` | sway no puso las ventanas allí; el resultado dice dónde están |
| `APP_WINDOW_GONE` | la ventana se cerró mientras se movía |
| `APP_FRONT_GONE`, `APP_FRONT_NONE` | la ventana de delante ya no está, o no hay ninguna además del chat |
| `APP_OWN_WINDOW` | ventana privada propia de OSYR (la caja de contraseñas, una pregunta): nunca se mueve |
| `APP_DESKTOP_FIXED` | se pidió que el navegador de OSYR saliera del escritorio 2, donde vive su barra de pestañas |

Hay tres decisiones en `app.py` que conviene conocer:

- **Qué significa «el navegador».** Una vez instalado Firefox, es el Otro navegador ([[the-box#other-browser-main]]). Sin él, `said_browser` y `browser_meant` leen el orden de foco de sway y responden `own` (el navegador de OSYR, por defecto) u `other`; `run`, `move` y `where` usan ese único significado. El navegador propio de OSYR se abre con su herramienta, así que `osyr app run browser` sobre él da `APP_BUILT_IN` salvo que tenga ventana.
- **La ventana de delante congelada.** `front` y `this window` significan la ventana congelada cuando empezó la petición, no el foco en vivo, que para entonces puede ser la propia ventana del chat. El chat da a cada orden `osyr app` esa ventana en la variable de entorno `OSYR_FRONT_WINDOW` (`FRONT_ENV`; [[voice-anywhere#front-env]]), y `front_window` la lee de nuevo con `still_there`: la misma ventana, o `APP_FRONT_GONE`. Véase [[glossary#front-window-freeze]].
- **Una ventana nueva, no una vieja.** `run` anota las ventanas del programa antes de arrancarlo, para que solo una ventana nueva sea la que abrió. Un programa que aún no tiene ventana responde `window_seen: false` y la pista «no lo abras otra vez» (`not_seen`), nunca un lugar adivinado. [[glossary#place]] es el nombre de estos campos.

## Escribir en un programa: `osyr app type` y `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} deja que el asistente pulse teclas en un programa abierto. Usa `wtype`, el teclado virtual de Wayland. **No tiene ratón ni vista de la ventana**; la cabecera lo dice.

Cada llamada pasa por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}}:

1. `target` encuentra la ventana y **se niega** (`TYPE_REFUSED`) a un terminal (escribir allí se saltaría las comprobaciones del shell, [[guards]]), a una ventana Falken y al prompt flotante (`osyr-ask`; la persona responde allí), a una ventana de navegador (se usan en su lugar las herramientas del navegador), a una ventana mientras la ventana propia del almacén de contraseñas está abierta, y a una ventana cuyo título parece una contraseña o un inicio de sesión (`SECRET`; solo se conoce el título). El título de un navegador nunca se le dice al asistente (`told_title`): lo pone una página.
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

**Sin red.** El temporizador se pone al día en cuanto el ordenador arranca o despierta, a menudo antes de que se puedan resolver los nombres. Una comprobación que falla solo por eso (`network_down`: nombres, ruta, tiempo agotado, conexión rechazada o cortada; nunca un certificado, una firma o un hash) la repite la misma ejecución ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}}): la del temporizador a los 20, 40, 80, 160 y 300 segundos, la de una persona una vez a los 5. Hasta el último intento no se anota ningún fallo. Entonces el error se anota y lo muestran `status` y `osyr sys status`, pero el aviso en pantalla calla mientras la última comprobación buena tenga menos de `QUIET_HOURS` (48) horas y menos de `QUIET_RUNS` (3) ejecuciones diarias seguidas hayan acabado sin red, salvo que desde entonces haya habido otro fallo o que el navegador además esté atrasado o viejo. Solo ese aviso de red se cierra cuando una comprobación posterior sale bien ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#watch_notice}}); cualquier otro se queda hasta que la persona lo descarta.

**El lanzador**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Super+Shift+B, o
`osyr app run "Other browser"`, porque trae un archivo `.desktop`), lo arranca en
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}}: si falta, se lo pide al instalador
con una regla de sudo y espera; comprueba que cada archivo instalado pertenece a `osyr-firefox`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}); limpia el entorno, usa un
perfil bajo `~/.local/share/falken/` que las herramientas de archivos nunca ven ([[guards]]) y coloca la ventana en el espacio de trabajo 2, el del navegador, según su pid (`place`;
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#browser_desktop}} da un escritorio libre a partir del 3 mientras haya una ventana del navegador Falken en el 2). Si lo arranca el asistente, se abre vacío:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} rechaza entonces una dirección. También se niega a arrancar mientras una de las carpetas donde el navegador encontraría programas que ejecutar contenga algo ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}): el otro navegador no trae ninguno. El asistente no tiene herramientas dentro de él salvo que la persona active un ajuste ([[falken-apps#firefox]]). `osyr update other-browser status|now|rollback` muestra y maneja el mismo estado.

**Un solo colocador para su ventana.** Novedad de la v0.72.0. Con `osyr app run "Other browser" --desktop N`, `app.py` pasa el escritorio en `OSYR_OTHER_BROWSER_DESKTOP` (`DESKTOP_ENV`) y el lanzador es el **único colocador** de su ventana ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#asked_desktop}} la lee; `place` mueve la ventana y luego lee sway otra vez para anotar dónde está). `run` espera al lanzador (`LAUNCHER_WAIT`, 25 s) y solo comprueba dónde está la ventana: nunca la mueve una segunda vez. Sin `--desktop`, el lanzador elige él mismo el escritorio (el 2, o uno libre) y `run` no elige otro (eso una vez le hizo saltarse uno: el resultado decía 3 y la ventana estaba en el 4). Una copia que ya está abierta solo se trae al frente (y se le da la dirección, si la hay: [[the-box#other-browser-main]]), y el resultado de `osyr app run` dice `already_open`. `run` da al programa que arranca un entorno sin `OSYR_FRONT_WINDOW` y (salvo para este lanzador) sin `OSYR_OTHER_BROWSER_DESKTOP`. Si el lanzador no ha terminado tras esa espera y se pidió un escritorio, no se lee ningún lugar, porque aún puede mover la ventana: la respuesta es la de «no visto» (`window_seen` falso, la pista nombra `osyr app where`), nunca `APP_MOVE_FAILED`. `place` mueve todas las ventanas del proceso del lanzador, no solo la primera; cuando el navegador está recuperando las ventanas de la última vez, espera también a las que llegan después ([[the-box#other-browser-quit]]).

**El recordatorio de la caja de contraseñas** (novedad de la v0.72.0). La caja de contraseñas rellena Firefox solo mientras está activado el uso de Firefox por el asistente, sin un segundo interruptor, así que OSYR lo recuerda **una sola vez, para siempre**. Después de colocar la ventana, `launch` llama a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#remind_at_launch}}: cuando existe una caja y el interruptor está apagado, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#show_vault_reminder}} muestra `VAULT_REMINDER` como aviso del escritorio (no una pregunta), con la orden que enciende el interruptor. Antes escribe la marca `vault-firefox-reminded` en la carpeta de estado de la persona; si no se puede escribir (disco lleno o de solo lectura) escribe en su lugar un indicador en `$XDG_RUNTIME_DIR`, así que sale una vez por sesión, y sin ninguno de los dos no se muestra (`reminded` lee ambos). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#vault_made}} hace lo mismo cuando se crea o se importa una caja con el otro navegador instalado ([[everyday-tools#passwords]]), y `osyr passwords status` repite la línea cada vez mientras el interruptor esté apagado. Mira primero el interruptor y luego, de forma barata, si hay una versión en su sitio (`looks_installed`; la comprobación completa de cada fichero, `installed`, era demasiado lenta para un estado). Véase [[glossary#vault-reminder]].

**Los nombres.** Nada en OSYR dice «Firefox» en sus propias etiquetas, pero las personas y los modelos sí. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_other_browser}} reconoce Firefox, Mozilla, Mozilla Firefox y Firefox ESR en cualquier caja (y «other browser» en los siete idiomas; una palabra más, como «firefox beta», no se reconoce), y `find` elige entonces el otro navegador, salvo que exista una aplicación con exactamente ese id. `osyr app list` muestra su línea como «Firefox» con su estado: instalado, aún sin descargar, descargándose ahora o no seguro de abrir (`other_browser_state`, que no cambia nada). Cuando el lanzador responde con el código 75 (`INSTALLING`, se está descargando) `osyr app run` lo dice y no es un fallo. `osyr box install firefox` sigue funcionando, pero su pista dice que OSYR ya tiene Firefox como el otro navegador ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}). La caché del otro navegador se guarda junto a su perfil (`cache_dir`; el lanzador pone `XDG_CACHE_HOME`), no en `~/.cache/mozilla`, donde la dejó la v0.69.0. `own_processes` lee `/proc` una sola vez para toda la lista de aplicaciones, que era lenta con el navegador abierto.

### Una vez instalado, Firefox es «el navegador» {#other-browser-main}

*Novedad de la v0.76.0.* {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#the_browser}} es la única decisión de
qué navegador es «el navegador»: Firefox cuando hay una versión suya en su sitio, y si no el navegador Falken (cog). Solo
hace una comprobación ligera; el lanzador sigue comprobando cada archivo antes de arrancar nada. Con Firefox instalado, «abre el
navegador», Super+O, Super+T, un enlace elegido en un terminal, `osyr browser open` y los enlaces web de otros programas van a
él, arrancándolo si está cerrado ([[falken-apps#routing]]). Lo que se escribe en una ventana del navegador Falken o en su barra
de pestañas se queda allí.

- **Enlaces de otros programas.** {{file:board/osyr/rootfs-overlay/etc/xdg/mimeapps.list}} nombra
  {{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-link.desktop}} como el programa para los enlaces `http` y `https`;
  este ejecuta `osyr-other-browser --link DIRECCIÓN`. Cuando Firefox no está instalado no hace nada: un enlace nunca
  empieza una descarga.
- **`--open DIRECCIÓN`** es como llegan las peticiones propias de la persona desde el lado de las herramientas del navegador. Cuando esta copia no se puede
  usar (instalándose, a medio instalar, cerrándose justo al arrancar, o rechazada por no segura), el lanzador dice por qué y
  termina con `UNUSABLE` (5), y quien llamó abre el navegador Falken en su lugar; con `--link` el lanzador abre allí la pestaña
  él mismo (`open_in_falken`).
- **Una copia que ya está en marcha** se trae al frente y recibe la dirección como pestaña nueva mediante la extensión de OSYR,
  porque Firefox se arranca con `--no-remote` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#hand_over}};
  espera hasta `HAND_WAIT`, 8 segundos, al anfitrión de la extensión). Esto funciona tanto si la persona deja que el
  asistente use Firefox como si no ([[falken-apps#person-open]]). Si falla, un aviso pide escribir la dirección en su ventana;
  la dirección nunca se pone en el portapapeles. `--open` termina entonces con `NOT_HANDED` (4).
- **Un solo lanzador a la vez** busca una copia en marcha y arranca una
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#start_lock}}, un archivo de bloqueo en la carpeta de
  ejecución de la sesión), o dos enlaces a la vez arrancarían dos copias sobre un mismo perfil.
- **Direcciones.** El lanzador convierte primero la dirección en ASCII simple
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#ascii_url}}). El nombre del equipo puede llevar un guion bajo
  (nombres de una red doméstica), y una `@` solo se rechaza antes del final del nombre del equipo, no más adelante en la ruta o la consulta.
- **El modo silencioso** (la persona habló desde otra ventana) pone `OSYR_OTHER_BROWSER_STAY`: Firefox se arranca o recibe
  la dirección sin mover a la persona.

### Cerrarlo en orden, para que vuelvan sus ventanas {#other-browser-quit}

*Novedad de la v0.75.0.* Firefox tiene un ajuste propio, «Abrir ventanas y pestañas anteriores». No funcionaba cuando la
persona cerraba la sesión o apagaba el ordenador: todos los programas recibían SIGTERM (la señal que pide a un programa que
termine) en el mismo momento, y Firefox ESR 153 muere de ella al instante, sin anotar sus ventanas abiertas. Cuando sus
ventanas se cierran una tras otra, termina solo y las guarda todas. Por eso OSYR cierra sus ventanas antes de que acabe la
sesión, en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#quit_in_order}}:

1. busca la copia propia de la persona que esté en marcha (`_ours`: su proceso, este perfil, el archivo de programa del
   instalador). Si no hay ninguna, vuelve al instante;
2. lee si la persona eligió reabrir las últimas ventanas (`reopens` lee el `prefs.js` del perfil, nunca lo escribe) y, si
   es así, guarda en memoria el último guardado que el propio navegador hizo de ellas (`recovery.jsonlz4`);
3. pide a sway que cierre todas las ventanas de ese proceso, y espera mientras sigan cerrándose (si sway ya no está,
   Firefox está terminando solo, y SIGTERM llega solo tras 5 segundos, `NO_SCREEN`);
4. si no se cierra ninguna ventana en 3 segundos (`STUCK`), normalmente porque una página pregunta «¿salir de esta
   página?», envía SIGTERM, y {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#put_back}} vuelve a poner
   el guardado del paso 2 en lugar de uno posterior que solo tiene las ventanas que quedaban. Lo que cambió después de ese
   guardado se pierde. A una persona que **no** reabre sus ventanas se le pide una segunda vez antes de SIGTERM, porque tras
   un final sucio Firefox traería de vuelta ventanas que eligió no ver;
5. espera 15 segundos en total como máximo (`QUIT_WAIT`) y nunca envía SIGKILL. El registro recibe una línea, solo con
   códigos y cuentas.

Tres momentos lo llaman:

| Cuándo | Quién lo llama |
| --- | --- |
| «Log out» (Cerrar sesión) | `osyr-logout`, antes de que termine sway ([[login-and-session#logout]]) |
| el escritorio terminó de otra manera | `osyr-session`, antes de salir |
| el ordenador se apaga o se reinicia, se pida como se pida | la unidad {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-other-browser-quit@.service}} |

La unidad se ejecuta como la persona, no como root, y hace su trabajo cuando se **detiene**
(`ExecStop=osyr-other-browser --quit`, `TimeoutStopSec=20`). El gestor de usuario de cada persona que inicia sesión trae
una consigo ({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-other-browser.conf}}). Lo demás es
solo un orden. systemd detiene las cosas en el orden inverso al que las arranca, así que la unidad arranca después de
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-session-end.target}}, y cada sesión de entrada
({{file:board/osyr/rootfs-overlay/etc/systemd/system/session-.scope.d/osyr-session-end.conf}}) y cada consola de texto van
antes de ese objetivo (target). Al apagar, Firefox se cierra primero, mientras sway sigue en marcha, y las sesiones se
detienen después.

**Reunir las ventanas de nuevo.** En el siguiente arranque Firefox abre cada ventana en el escritorio que la persona está
mirando en ese momento. `launch` pregunta a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#restores}}
antes de arrancar el navegador: ¿van a volver ventanas, por el ajuste o porque el último final fue sucio? Si es así,
`place` sigue tras la primera ventana hasta que no llega ninguna durante 4 segundos (`SETTLE`), 20 segundos en total como
máximo, y mueve cada una, una sola vez, al escritorio del navegador. Una ventana que la persona lleve después a otro sitio
se queda allí.

OSYR nunca activa el ajuste: esa es decisión de la persona, y ninguna política de la imagen lo toca. Las demás ventanas del
escritorio, las propias de OSYR, tienen su propia forma de volver ([[desktop#restore]]). Desde la v0.76.0, `osyr ui restore` también arranca Firefox al entrar si estaba abierto; un lanzador arrancado por la restauración (`OSYR_OTHER_BROWSER_RESTORE`) sin dirección no muestra ningún aviso ni descarga nada.

## Lo que esto no hace {#limits}

- La caja es una comodidad, no un muro de seguridad completo: un programa de ella se ejecuta como la persona y puede cambiar sus documentos. No puede llegar al bus de la sesión, al socket de control de sway ni al servidor de sonido de la sesión, pero sí puede abrir una ventana que parezca la propia de OSYR (sway no le dibuja ninguna marca), y los programas X11 de la caja no están separados entre sí.
- Git ejecutado fuera de la caja en una carpeta donde un programa de la caja pudo escribir ejecuta lo que ese programa puso en `.git/config` o en sus ganchos; `docs/SECURITY.md`, sección 4, tiene la lista completa de lo que la caja puede y no puede hacer.
- `osyr app type` no puede saber si una ventana pide un secreto más que por su título.
- Los programas de la caja no los actualiza la actualización de OSYR ([[updates]]); `osyr box update` lo hace, y solo cuando se pide.
- Cuando una ventana del otro navegador no se cerró a tiempo, sus ventanas vuelven como estaban en el último guardado del
  navegador, no en el último segundo; y si no termina en los 15 segundos, OSYR no espera más.
- El asistente no lee ni maneja el otro navegador salvo que la persona lo active; su cadena de confianza se describe en `docs/SECURITY.md`, capa 17.
