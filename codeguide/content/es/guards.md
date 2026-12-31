---
id: guards
title: "Guardias: lo que el asistente puede ejecutar y las preguntas que hace"
short: Guardias y preguntas
summary: El código fijo entre el modelo y el sistema: el clasificador del shell, los lugares protegidos, la pregunta sí/siempre/no, las órdenes de administrador y el camino de vuelta de las herramientas de archivos.
commit: cce617bf
---

## Por qué existe esta pieza {#why}

El asistente es un modelo de lenguaje pequeño. Es útil porque puede ejecutar órdenes, y es peligroso por la misma razón: puede leer mal una petición, copiar una orden dañina de una página web que leyó, o simplemente equivocarse. Por eso OSYR pone **código fijo** entre el modelo y el sistema. El modelo propone; este código decide, y la persona tiene la última palabra. Ninguna parte de esa decisión la toma el modelo, y el modelo no puede cambiarla.

El código hace tres trabajos:

1. **Clasificar** cada orden de shell antes de ejecutarla: dejarla pasar, preguntar a la persona o rechazarla.
2. **Proteger lugares**: las claves, las contraseñas, los archivos propios de OSYR y los archivos que se leen al iniciar sesión nunca se tocan en silencio.
3. **Guardar un camino de vuelta**: los archivos que escribe el asistente se guardan antes, y `osyr files undo` los devuelve.

:::why
El clasificador es una lista de patrones, y una lista se puede esquivar. Protege contra los *errores* del modelo; no es un muro contra un ataque decidido. Su propia cabecera lo dice ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}}). Los límites reales vienen de otra parte: el shell se ejecuta como la persona, nunca como root; root necesita `sudo` y la contraseña de la persona; y el sistema base se sustituye entero con las actualizaciones ([[security-hardening]]). La única regla que hace seguro el uso de la lista es: **todo lo que el clasificador no entiende se pregunta, nunca se deja pasar.**
:::

## Dónde se ejecuta {#where}

Todo empieza en `run_shell` en {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat#run_shell}}, la función que hay detrás de la herramienta `shell` del asistente ([[assistant]]). En orden:

1. `shellguard.classify()` da un veredicto.
2. Un bloqueo se devuelve al modelo como un error con una pista; no se ejecuta nada.
3. Si el contenido de un archivo fuera a ir a un proveedor remoto, se pregunta primero a la persona.
4. Un veredicto «confirm» se comprueba contra los permisos guardados; si ninguno encaja, se pregunta a la persona.
5. Si parte de la orden usa `sudo`, se comprueba la contraseña (`security.verify`).
6. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py#run}} ejecuta la orden.
7. Cada petición se escribe en una línea de auditoría (`audit` en `shell.py`): orden, clase, respuesta, código de salida.

El archivo de auditoría es `~/.local/state/osyr/shell.log`. Se queda en el ordenador y `osyr-diag` no lo recoge.

## El clasificador {#classifier}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#classify}} toma el texto de la orden, la carpeta actual y la carpeta personal, y devuelve un diccionario. Su `class` es una de tres palabras:

| Clase | Significado | Qué hace el chat |
| --- | --- | --- |
| `pass` | solo lee | la ejecuta sin preguntar |
| `confirm` | cambia algo, o no se puede analizar | pregunta a la persona |
| `block` | no se ejecuta nunca | no la ejecuta; le dice al modelo por qué |

Un bloqueo tiene además un `code`, para que el modelo sepa qué hacer a continuación: `BLOCKED` (peligrosa), `INTERACTIVE` (necesita un teclado), `USE_OSYR_TOOL` (usa la herramienta `osyr` en vez del shell), `USER_ONLY` (solo puede hacerlo la persona), `TOO_WIDE` (leería una carpeta entera con un lugar oculto dentro) y `USE_OTHER_COMMAND` (`dmesg`, que aquí está cerrada a las cuentas normales: la pista nombra `journalctl -k`). El diccionario lista también los archivos cuyo contenido llegaría al modelo (`reads`), si se usa `sudo` (`root`), los archivos de inicio de sesión que escribiría (`login`) y los nombres que enviaría a la red y que la persona no escribió (`sends`).

### Las capas {#layers}

`classify` trabaja por capas, de lo barato y estricto a lo detallado:

1. **Forma del texto.** Más de 4000 caracteres, o un carácter que no se ve en pantalla (un retorno de carro, un carácter de control, marcas de dirección del texto) se bloquea: esos caracteres podrían esconder parte de la orden en la pregunta que lee la persona.
2. **Patrones en bruto** (`RAW_BLOCK`): una fork bomb, código canalizado desde `curl` o `wget` a un shell o intérprete, y los propios sockets de control de OSYR se bloquean donde aparezcan en el texto.
3. **Análisis léxico** (`lex`, `scan`): el texto se corta en órdenes simples como lo cortaría bash, con sus comillas, barras invertidas, `&&`, `|` y redirecciones. Las palabras con llaves como `a{b,c}` se abren (`braces`). Las sustituciones (`` ` ``, `$(`), los here-documents y los bucles hacen la orden **opaca**: no se puede leer, así que pregunta. Si una orden opaca además nombra un lugar oculto, o parece un formateo de disco, un shell de root o `rm -rf /`, se bloquea en su lugar.
4. **Cada orden simple** (`classify_simple`): se quitan los `sudo`, `env`, `nice`, `timeout` y asignaciones de variables del principio (`strip_wrappers`; `sudo` fija `root`; una asignación que no sea un ajuste de idioma o de terminal hace que la orden pregunte). Luego una larga cadena de comprobaciones, entre ellas: editores y otros programas que necesitan un teclado; shells con `-c` (se clasifica la orden interior); órdenes de personas y de sincronización, `osyr-diag`, `osyr-tabkey` (el programa que hay detrás de Super+Izquierda y Super+Derecha, que teclea en el navegador) y la cámara y la pantalla compartida de la llamada (`USER_ONLY`); ejecutar `osyr release sign` o su script, y `ssh-keygen -Y sign` (`USER_ONLY`; leer el script no se rechaza); `osyr` en sí (pasa por la herramienta `osyr`); gestores de paquetes (OSYR no tiene `apt`; la pista dice que se use `/update` y la caja, [[the-box]]); el portapapeles y la pantalla (cada uno tiene su propia herramienta); discos, arranque y `cryptsetup`; `kill`; `systemctl`; bits [[glossary#setuid|setuid]]; archivos comprimidos, impresión, escaneo, formularios PDF y abrir un archivo (redirigidos a las herramientas `osyr`).
5. **Las escrituras** pasan por `check_write` (siguiente sección).
6. **Las lecturas.** Solo una orden conocida por leer puede `pass`: una de la lista de lectores (`READERS`, con las opciones exactas que son seguras en `OPTIONS`), o uno de los programas comprobados uno a uno (`find`, `sed`, `awk`, `journalctl`, `git`, `systemctl status`, `ip`, un listado de `tar`...). Una opción desconocida, un paginador con opciones, `find -exec`, `sed` o `awk` con un script que podría escribir o ejecutar algo, una lectura de un dispositivo: todo pasa a `confirm`, y también cualquier programa que no se sepa que es de solo lectura.
7. **La línea entera.** Gana el peor veredicto de las órdenes simples. Un `&` en segundo plano, varias líneas, un programa lanzado desde una ruta (`./ls`) o una variable desconocida también bajan `pass` a `confirm`.

Un bloqueo está afinado con un fallo real del 21 de diciembre de 2026: al preguntarle «¿está instalado Firefox?», el modelo ejecutó `which firefox`, no encontró nada e intentó instalarlo. El navegador de OSYR es OSYR Browser, construido a partir del código de Firefox y fuera del PATH del shell ([[the-box#other-browser]]). Así que una orden llamada `firefox` (o `mozilla-firefox`, `firefox-esr`, `osyr-browser`), y `which`, `dpkg`, `apt`, `snap` y similares cuando lo nombran, se bloquean con `USE_OSYR_TOOL` y `FIREFOX_HINT`, que dice que se abra con la herramienta del navegador y que no se instale otro. La misma pista se añade cuando se ejecuta `osyr` en el shell para instalarlo o buscarlo, y también cuando la orden viene después de `exec`, de `env` con opciones o de una redirección a un archivo (`firefox_led`).

### Señales, la voz y el escritorio {#signals}

Desde la v0.71.0 se puede llegar al asistente desde cualquier ventana ([[voice-anywhere]]), y el chat toma como de la propia persona las palabras que llegan por pulsar para hablar. Tres tipos de líneas podrían falsificarlo, así que `signal_check` y sus vecinas en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} las deciden cuando se comprueba la línea:

| La línea | Qué pasa |
| --- | --- |
| una señal al chat o a un proceso de alrededor (`kill`, `pkill`, `killall` por número, nombre o patrón; `skill`, `snice`) | rechazada, `SIGNAL_REFUSED`: `protected_pids` mira el propio chat, el chat nombrado en su archivo pid, sus padres y sus hijos |
| una señal cuyo destino se elige solo cuando la línea se ejecuta (`kill $X`, `kill $(pgrep ...)`, `xargs kill`, `find -exec kill`, un bucle), o un destino que no es un número simple (`+PID`, un número con espacios) | rechazada, `SIGNAL_REFUSED` |
| una línea que pone `FALKEN_FRONT` o `FALKEN_STAY` | rechazada: son ajustes propios del chat para las aplicaciones que ejecuta ([[voice-anywhere#away]]) |
| `osyr-voice` de cualquier forma (también mediante `setsid`, `env`, `bash -c` o un patrón que pueda nombrarlo) | rechazada, `USER_ONLY`: las teclas de voz son de la persona |
| `swaymsg`, `i3-msg` o `sway` con `exec` | rechazada, `USE_OSYR_TOOL`: arrancaría un programa fuera de toda comprobación |
| `kill NUMBER` de otro proceso | pregunta, con las palabras «it stops or signals a process; a signal to the assistant's own chat could make it take words as yours» (`SIGNAL_SAYS`) |
| un programa que escribe (`wtype`, `ydotool`, `xdotool`...) | pregunta: escribe o hace clic en las ventanas como si fuera la persona |
| el código de un intérprete o un script (`python3 -c`, `bash script.sh`) | pregunta, diciendo «it runs code that can do anything you can» (`RUNS_CODE`) |

Los archivos de la voz (el buzón, la grabación, el archivo pid del chat) están en la carpeta de ejecución oculta, así que una línea que los escriba o lea la rechazan las zonas de más abajo ([[voice#ptt]]).

Otros dos rechazos, ambos `USE_OSYR_TOOL`, protegen la pregunta sobre una página del navegador ([[assistant#after-firefox]]). El enlace del navegador atiende sin preguntar una orden que la persona ha escrito, y a un programa del asistente solo lo que la persona permitió. Por eso una línea no puede poner, vaciar ni quitar las variables que dicen que es del asistente (`OSYR_CHAT_SESSION`, `FALKEN_ASSISTANT`, `FALKEN_CALLER` y las demás de `MARKS`), y `osyr` nunca se ejecuta a través de un programa de fuera de la valla ni de un terminal que la línea se fabrique (`systemd-run`, `dbus-send`, `tmux`, `script`, `at`, `ssh localhost`...; `OTHER_DOOR`), donde podría pasar por una orden escrita por la persona.

Algunas comprobaciones están afinadas con fallos reales. `git` es de solo lectura solo si los propios ajustes del repositorio no pueden hacer que git ejecute un programa (`git_repo_runs`). Un nombre que una consulta o un ping (`ping`, `dig`, `host`, `nslookup`, `getent`, `resolvectl`) enviaría a la red, y que la persona nunca escribió, hace que la orden pregunte y se lista en `sends` (`lookup`, `sent`), porque un modelo que ha leído un secreto podría esconderlo en un nombre de host. Las direcciones numéricas de este ordenador o de la red doméstica no cuentan.

### La línea sencilla {#effect}

Para las órdenes pesadas, `effect()` escribe una frase sencilla que se muestra encima de la pregunta y se calcula a partir de los archivos reales, nunca por el modelo: por ejemplo «This deletes 214 files (1.2 GB) in ~/Downloads» («Esto borra 214 archivos (1,2 GB) en ~/Downloads»), «This restarts the wifi: it is off for a moment» («Esto reinicia el wifi: se apaga un momento»), «This turns the computer off» («Esto apaga el ordenador») o, para `osyr-logout` y `swaymsg exit`, «This logs you out: every window closes and anything not saved is lost» («Esto cierra tu sesión: se cierran todas las ventanas y se pierde lo que no esté guardado») (`LOG_OUT`). Deja de contar tras 200 000 archivos o 2 segundos (`COUNT_LIMIT`, `COUNT_SECONDS`).

## Zonas y lugares protegidos {#zones}

Antes, cada programa guardaba su propia lista de «lugares que no se tocan» y las listas no coincidían. Ahora las guarda un solo archivo: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}. Lo leen el clasificador, la herramienta de escritura, `osyr files` y la caja ([[the-box]]). Tiene tres conjuntos:

| Conjunto | Ejemplos | Qué pasa |
| --- | --- | --- |
| **HIDDEN** | `~/.ssh`, `~/.gnupg`, `~/osyr-keys`, almacenes de contraseñas, `/etc/shadow`, `/etc/ssh`, claves del wifi, historiales del shell, los ajustes y conversaciones propios de OSYR (`~/.config/osyr`, `~/.local/state/osyr`), el `/run/user/<uid>/osyr` de la sesión, las carpetas donde el navegador encuentra programas que ejecutar (`~/.mozilla/native-messaging-hosts` y sus parientes, [[the-box#other-browser]]), las carpetas del propio navegador fuera de las de OSYR (`~/.osyr-browser`, `~/.cache/mozilla`), los ajustes de podman (`~/.config/containers`) | el asistente nunca los lee ni los cambia |
| **LOGIN** | `~/.bashrc`, `~/.bash_profile`, la configuración de sway y de systemd de usuario, `~/.local/bin`, `~/.ssh/config`, y todo archivo que la sesión ejecuta desde la carpeta personal (`SESSION_FILES`, `SESSION_DIRS`, también de solo lectura en la caja, [[the-box#session-files]]) | se leen libremente; una escritura siempre pregunta, con una línea de aviso |
| **SYSTEM** | `/etc/sudoers*`, `/etc/passwd`, `/etc/fstab`, `/etc/pam.d`, `/boot`, `/var/lib/osyr` | las escrituras se bloquean |

`hidden(path)` responde «keys», «own» o «app» (lo que una aplicación guarda para sí misma, como la papelera de las notas) o nada. Unas pocas cosas dentro de carpetas ocultas aún se pueden leer: las claves públicas (`.pub`), `known_hosts` y los archivos de salida que el propio OSYR le dice al modelo que lea (`OPEN`, `OPEN_OWN`). `hidden_inside(folder)` responde para un programa que va a recorrer una carpeta entera, de modo que `grep -r` sobre la carpeta personal se bloquea como `TOO_WIDE` y la pista le dice al modelo que nombre una carpeta más estrecha.

El clasificador también ordena cualquier ruta en una **zona** (`zone()` en `shellguard.py`):

- `user`: la carpeta personal, las carpetas temporales y los medios extraíbles (`/tmp`, `/var/tmp`, `/run/media`, `/mnt`, `/media`). Los cambios preguntan.
- `config`: `/etc`, `/var`, `/proc`, `/sys`, `/run`, `/srv`, `/home`. Un archivo pregunta; estas carpetas en sí, y un cambio o borrado recursivo cerca de su raíz, se bloquean.
- `base`: todo lo demás, el propio sistema. Los cambios se bloquean, porque el sistema se sustituye entero con las actualizaciones.
- `dev`: `/dev`. Escribir en un dispositivo de disco se bloquea.

`check_write()` aplica esto a cada destino. Primero resuelve `~`, `..` y los enlaces simbólicos, así que un enlace en la carpeta personal que apunte a `/etc` se ve como `/etc`. Bloquea, entre otras cosas: los programas y el registro propios del asistente, los lugares ocultos, los archivos SYSTEM, un `rm` de toda la carpeta personal o de «todo lo que hay» en una carpeta, los cambios recursivos que llegarían a las carpetas personales de otros usuarios, y un movimiento o borrado de carpeta que se llevaría también consigo un lugar oculto.

## Permisos guardados: «sí, siempre» {#rules}

La pregunta tiene tres respuestas: sí, no, o **a** (siempre). La pregunta es `ask()` en `osyr-chat`; muestra `[y/a/N]` cuando es posible un «siempre» y `[y/N]` cuando no. Todo lo demás que escriba la persona no es una respuesta: se envía al modelo como «qué hacer en su lugar» (`declined` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/rules.py#declined}}). La única excepción es una orden del chat (una línea como `/talk off`): `slash_answer` en `osyr-chat` la cuenta como un no, la ejecuta como la orden del chat que es y le dice al modelo solo que la persona rechazó. Las palabras de sí y no son las mismas en los siete idiomas de OSYR (mira [[osyr-cli]]).

Un «siempre» se guarda en `~/.config/osyr/permissions.json` (`load`, `add`, `save` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}; el archivo tiene modo 0600). `/permissions` lista las reglas, y `/permissions remove <número|all>` las retira. Una regla es deliberadamente estrecha. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#rule}} la construye con tres cosas: el programa, su suborden y la carpeta: «`git commit` en `~/project`». Se niega a construir una regla, de modo que la pregunta llegue cada vez, para:

- las órdenes de administrador (`sudo`) y todo lo que no se pueda analizar;
- las líneas que cambian cosas con más de un programa;
- los programas cuyos argumentos pueden ejecutar o enviar cualquier cosa (`NO_RULE`: `sed`, `awk`, `find`, `curl`, `ssh`, `ssh-keygen`, `ssh-add`, `gpg`, `rsync`, `dd`...);
- la propia carpeta personal, todo lo que esté fuera de la zona de usuario, los lugares ocultos o de inicio de sesión, y las carpetas `.git`;
- las órdenes `git` por las que se pregunta a causa de los ajustes del repositorio.

Más tarde, `allowed_by` acepta una orden solo si su regla tiene el mismo programa y suborden y está dentro de una carpeta guardada. La misma idea cubre las escrituras de archivos (`{"write": folder}`) y el envío de archivos a un proveedor remoto (`{"send": folder, "provider": ...}`). Las reglas guardadas se ignoran en un turno que llegó por el micrófono, porque un micrófono oye la habitación (`saved_rules` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.saved_rules}}).

Para las órdenes `osyr` se aplica la misma idea con una clave distinta (`always_key`), y algunas órdenes están en una lista en la que **nunca** hay «siempre» (`NO_ALWAYS`: extraer y crear archivos comprimidos, `ai`, `update`, `box install`, `print`, `passwords`, `backup restore`, la grabación de pantalla...).

## Lo que ve la persona en la pregunta {#question}

Antes de `Run '...'?` («¿Ejecutar '...'?») el chat puede imprimir hasta cuatro líneas sencillas: «as administrator: your password may be asked» («como administrador: se puede pedir tu contraseña»), la línea `effect`, el aviso de inicio de sesión (`zones.login_note`: «This changes ~/.bashrc, which runs or is read every time you log in» («Esto cambia ~/.bashrc, que se ejecuta o se lee cada vez que inicias sesión»)) y «This sends a name you did not type to the network» («Esto envía a la red un nombre que no escribiste»). Luego la pregunta. La línea de auditoría registra la respuesta.

Leer una página del navegador, o actuar en ella, tiene su propia pregunta, con palabras fijas de OSYR, el sitio real de la pestaña y sin «siempre» ([[assistant#after-firefox]]).

## Archivos escritos por el asistente y el camino de vuelta {#edits}

Dos herramientas, `write` y `edit`, cambian archivos de texto ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/edits.py}}). Están **apagadas por omisión**: `osyr-chat` las activa solo cuando se fija `OSYR_WRITE=1` (el modelo pequeño las usaba mal en las pruebas). `osyr files undo` funciona de cualquier modo.

Un cambio se hace en tres pasos, para que la persona lo vea antes de que ocurra:

1. `plan_write` / `plan_edit` comprueban el lugar con las mismas reglas que el shell (`check_write`), rechazan los archivos binarios, los archivos de más de 100 000 caracteres, un texto `old` que falta o aparece más de una vez, y devuelven un diff corto.
2. El chat muestra el diff y pregunta `Change <file>?` («¿Cambiar <archivo>?») o `Create <file>?` («¿Crear <archivo>?»). Un «siempre» aquí es `{"write": folder}`, que se ofrece solo para carpetas normales de la zona de usuario (`edits.rule`).
3. `apply` guarda la versión anterior en `~/.local/state/osyr/undo/` (con la ruta, la hora y si hizo falta root), y luego escribe el archivo entero de una vez: un archivo temporal con un nombre aleatorio, nunca a través de un enlace, y luego `os.replace`. Se conservan los últimos 20 cambios (`KEEP`).

`osyr files undo` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py#undo}}) devuelve la última versión guardada, o borra un archivo que era nuevo. Se pregunta cada vez, nunca «siempre», y le dice a la persona qué archivo y qué cambio deshace. Un archivo que la cuenta de la persona no puede escribir se escribe y se restaura con `sudo dd ... oflag=nofollow` tras la comprobación de la contraseña.

## Órdenes de administrador: `osyr sys sudo` {#sudo}

El asistente nunca tiene la contraseña de administrador. Cuando una orden usa `sudo`, la contraseña la escribe la persona, en el terminal del chat, **a sudo mismo**; ni el modelo ni el programa del chat la ven. Solo el *tiempo que sudo la recuerda* es un ajuste, gestionado por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/security.py}}:

| Valor | La contraseña se escribe |
| --- | --- |
| `always` | para cada orden de administrador, y se olvida enseguida |
| `task` | para las herramientas de archivos: una vez por cada cosa que pide la persona (hasta que acaba el turno). Un comando de **shell** como administrador pregunta siempre de nuevo |
| `minutes` (por defecto) | para las herramientas de archivos: una vez, y sudo la recuerda 5 minutos (`/etc/sudoers.d/00-osyr-defaults`). Un comando de **shell** como administrador pregunta siempre de nuevo |

El valor está en `/etc/osyr/security.conf` (`SUDO_PASSWORD=`). Un archivo ausente da el valor por omisión; un valor ilegible o mal escrito da el **más estricto**, `always` (`parse`). El chat llama a `verify()` antes de una orden de administrador, a `after_command()` tras cada llamada a una herramienta y a `turn_ended()` cuando termina el turno.

Dos puntos mantienen esto honrado. Primero, una orden que *no* se aprobó como administrador se ejecuta en una sesión nueva sin terminal (`run` en `shell.py`, `admin=False`), así que no puede usar la contraseña que sudo recuerda. Segundo, cambiar el ajuste está protegido en sí mismo: `osyr sys sudo always|task|minutes` pide siempre primero la contraseña a la persona (tras `sudo -k`), el chat nunca ofrece «siempre» para ello, y el archivo solo lo escribe la segunda mitad de la orden, arrancada bajo `sudo` con `--elevated`.

## La valla del terminal y lo que deja una línea {#fence}

Un hecho causaba dos riesgos: un comando del modelo comparte con la persona el terminal del chat. Una línea podía imprimir allí una falsa pregunta de contraseña o leer las teclas pulsadas, y un trabajo que una línea de administrador dejó en marcha podía usar la contraseña que sudo recuerda para ese terminal. Desde la v0.65.0 cuatro capas lo resuelven.

- **Sin agente de claves.** Una línea arranca sin `SSH_AUTH_SOCK` ni `SSH_AGENT_PID`: el agente SSH de la persona firmaría sin pedir la frase de paso. Tampoco recibe el vale de la petición para el navegador (`FALKEN_GRANT*`, `line_env`).
- **Una línea sin derechos de administrador queda cercada por el kernel.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence.py}} construye un conjunto de reglas de Landlock que permite todo salvo los dispositivos de terminal (`/dev/pts`, `ptmx`, `tty` y el dispositivo de consola o serie del propio chat, hallado por su número de dispositivo); {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence_exec.py}} lo aplica, con `no_new_privs`, justo antes de que arranque bash. El kernel juzga el archivo al que lleva la ruta, así que ninguna forma de escribirla lo esquiva. Donde falta Landlock o falla el lanzador, la línea no se ejecuta salvo que se pregunte a la persona por esa misma línea, sin «siempre». El precio: los programas que crean un terminal propio (`tmux`, `screen`, `script`, `ssh -t`) y los ayudantes setuid (`swaylock` o `podman` a mano) no funcionan desde la shell del asistente; las herramientas `osyr` del bloqueo y la caja no están cercadas.
- **Una línea con derechos de administrador conserva el terminal**, porque sudo lo necesita, así que no se puede cercar. `terminal_reach` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} rechaza lo que puede leer: una palabra que es o puede ser un dispositivo de terminal (también construida con variables, patrones, enlaces o `$(...)`), y `sudo -S` y `-A`. Esta comprobación no es completa; el control es la aprobación de la persona de la línea que se le muestra.
- **Cada línea de administrador corre en un grupo de control propio** (`_admin_line` y `end_line` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/line_exec.py}}): se lanza con `systemd-run --user --scope`. Cuando la línea acaba, vence el tiempo o se interrumpe, el chat hace que el kernel termine todo lo del grupo (`cgroup.kill`), barre la sesión del terminal buscando lo que la línea arrancó (`sweep`, `strays`) y ejecuta `sudo -k`. Nada de lo que deja una línea de administrador sigue en marcha ni conserva la contraseña, y por eso `task` y `minutes` ya no se arrastran entre dos comandos de shell como administrador. En la imagen, si no se puede crear el grupo la línea se rechaza; un resto que no se puede matar hace que se rechace la siguiente línea de administrador. El propio chat no es volcable (`protect_self`).
- **Las líneas que piden a un programa fuera de la valla que actúe** (`systemd-run --user`, `at`, una entrada de cron, `dbus-send`, pulsar teclas) preguntan siempre (`swaymsg exec` se rechaza, [[guards#signals]]), nunca ofrecen «siempre» y dicen por qué (`outside`). Una orden `swaymsg` que nombra una ventana del navegador (`osyr-browser`, y los ids que tuvo antes) también pregunta (`BROWSERS_REASON`), porque las herramientas de navegador del asistente trabajan en la ventana de navegador que la persona miró por última vez, y mover el foco lo cambiaría. `crontab`, `osyr-status` y `osyr-firstboot` llaman ellos mismos a `sudo -n`, que la valla impediría, así que solo corren en formas enteras conocidas (`wrapper_shape`), en una sesión sin terminal.

Las cuentas son de la persona: las herramientas de cuentas y los archivos que definen quién existe y quién administra (`useradd`, `passwd`, `usermod`, `/etc/passwd`, las reglas de sudo, `pam.d`...) se rechazan con `USER_ONLY` y se le dice al modelo que remita a `osyr people`. `account_line` lee la línea como lo hará bash, y una red de seguridad (`backstop`) rechaza lo que no puede leer entero siempre que la línea corra con los derechos.

Sin cubrir: una falsa ventana de contraseña dibujada en el escritorio; un resto que se mueve a otro grupo de control y llama a `setsid`; el código que ejecuta un intérprete; y cualquier programa arrancado fuera de la valla, que corre con todos los derechos de la persona.

## El editor que nunca se abre: `no-editor` {#no-editor}

El shell del asistente no tiene teclado. Un programa que abre un editor por sí mismo (`crontab -e`, `git commit` sin mensaje, `systemctl edit`, `visudo`) esperaría hasta el límite de tiempo. `run` en `shell.py` fija `EDITOR`, `VISUAL`, `GIT_EDITOR`, `SYSTEMD_EDITOR` y `FCEDIT` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/no-editor}}, un script de cinco líneas que imprime qué hacer en su lugar («write the file with a command...» («escribe el archivo con una orden...»)) y sale con un error. El clasificador bloquea de antemano los casos obvios (`wants_editor`, con pistas como `HINT_CRON` y `HINT_GIT_MESSAGE`); `no-editor` atrapa los que no vio. `shell.py` fija también `LC_ALL=C`, sin paginador y sin color, para que la salida sea la misma en cualquier idioma, y recorta lo que ve el modelo (2800 caracteres de salida, 700 de errores; el total se guarda en un archivo, conservando los 20 más recientes).

## Lo que esto no protege {#limits}

- **Es una lista, no un muro.** Una orden que entiende mal, o un programa que no conoce, se pregunta; una persona decidida que dice que sí a todo no se detiene, ni tampoco una orden dañina que la persona apruebe.
- **La propia cuenta de la persona.** Todo lo que se ejecuta lo hace como esa persona. Puede borrar los archivos de esa persona una vez que la persona dice que sí.
- **Las lecturas solo se siguen en parte.** Un patrón con más de 5000 coincidencias, o una ruta a través de `/proc/<pid>/cwd`, hace que una orden pregunte en lugar de comprobarse.
- **«Siempre» es una comodidad** que amplía lo que se ejecuta sin una pregunta; `/permissions` es la forma de revisarlo.
- **Las herramientas de escritura están apagadas por omisión**, y sus preguntas siguen las mismas reglas que las del shell.

El shell es una de las puertas. Lo que puede hacer una *aplicación* (Notas, Correo), y a quién se le pregunta por ello, es trabajo del anfitrión de Falken ([[falken-apps]]); las órdenes `osyr` tienen sus propias preguntas dentro de `osyr-chat`. El camino completo de una petición está en [[when-you-ask]].
