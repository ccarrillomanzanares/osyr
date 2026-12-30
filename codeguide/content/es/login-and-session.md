---
id: login-and-session
title: La pantalla de entrada, la sesión y la pantalla de bloqueo
short: Entrada y sesión
summary: Quién inicia sesión y cómo: osyr-getty en tty1, la pantalla de entrada de greetd dibujada en un terminal, las pilas de PAM, osyr-session arrancando sway, los servicios propios de la persona una vez abierta su carpeta personal, cerrar la sesión y la pantalla de bloqueo.
commit: c938481d
---

## Por qué existe esta pieza {#why}

Cuando el ordenador arranca, alguien tiene que decidir quién puede usarlo y luego arrancar el escritorio de esa persona. En OSYR esto tiene que funcionar en tres situaciones distintas:

- en la **memoria USB**, donde hay una sola persona, `osyr`, y no hay contraseña: el escritorio debe aparecer sin más;
- en un **disco instalado**, donde cada persona tiene una contraseña y una carpeta personal cifrada ([[people-and-homes]]): una pantalla de entrada debe listar a las personas, comprobar la contraseña y pasársela al programa que abre la carpeta personal;
- cuando algo **se rompe** (no hay tarjeta gráfica, la pantalla gráfica se cae): tiene que seguir habiendo una forma de entrar.

Un segundo trabajo va junto al primero: cuando una persona se levanta de su sitio, o el ordenador se duerme, la pantalla debe bloquearse, y la pantalla bloqueada debe decir qué hacer.

El diseño es una cadena de programas pequeños, cada uno con un solo trabajo y fiándose lo menos posible. El suceso completo, paso a paso, se cuenta en [[when-you-log-in]]; este capítulo explica cada pieza de la cadena y dónde vive.

## La cadena de un vistazo {#chain}

| Pieza | Archivo | Se ejecuta como | Trabajo |
| --- | --- | --- | --- |
| `osyr-getty` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}} | root | decide cómo inician sesión las personas en tty1, arranca greetd, lo vigila y recurre al inicio de sesión de texto |
| greetd | {{file:package/greetd/greetd.mk}} | root, luego la persona | el demonio de inicio de sesión: habla con PAM y arranca la sesión |
| `osyr-greeter` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} | `osyr-greeter` | la pantalla en sí: cage y foot, la lista de nombres, el campo de la contraseña |
| `login.py` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} | ambos lados | lo que comparten la pantalla y las consolas: el aspecto, las palabras, el cliente de greetd |
| pilas de PAM | {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} y otras | dentro de greetd | comprueban la contraseña, cuentan los fallos, abren la sesión |
| `osyr-session` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} | la persona | el primer programa de la sesión: avisos, luego sway |
| `osyr-console` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} | la persona | la ventana que sway abre primero: las preguntas del primer arranque, luego el asistente |
| la pantalla de bloqueo | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py}}, swaylock | la persona | la pantalla cuando está inactiva o dormida |

### Palabras que se usan aquí {#terms}

- **tty1** es la primera consola de texto. En OSYR es donde se muestra el inicio de sesión, incluso cuando la imagen que muestra es gráfica.
- **greetd** es un pequeño demonio de inicio de sesión. No dibuja nada: un programa aparte (el «greeter») le pide, por un socket local, que inicie la sesión de alguien.
- **PAM** es la biblioteca de Linux que ejecuta las comprobaciones de un inicio de sesión: una lista de módulos en un archivo bajo `/etc/pam.d/`.
- **cage** es una pantalla gráfica mínima que muestra un programa a pantalla completa. **foot** es un terminal. La pantalla de entrada es un programa de texto dibujado dentro de [[glossary#foot|foot]] dentro de [[glossary#cage|cage]].
- **sway** es el escritorio ([[desktop]]); **swaylock** es el programa que lo bloquea.

## Decidir cómo entrar: osyr-getty {#getty}

En un Linux normal, un programa llamado `agetty` muestra «login:» en [[glossary#tty1|tty1]]. OSYR lo cambia con un drop-in de systemd, {{file:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/autologin.conf}}: ejecuta `osyr-getty` en lugar de `agetty`, con `Restart=always` y `RestartSec=0`, de modo que cuando termina systemd lo arranca otra vez enseguida. Así es como vuelve la pantalla de entrada después de que una persona cierra la sesión.

`osyr-getty` es un script de shell. Su primera decisión es **instalado o no**: el disco cuenta como instalado cuando existe `/etc/osyr/install.conf` o `/etc/fstab` monta `/home`.

- No instalado (la memoria USB): ejecuta `agetty --autologin osyr`. Es el comportamiento antiguo, sin cambios.
- Instalado: siempre con contraseña, con una persona o con varias.

Para un disco instalado elige entonces la pantalla (`screen_choice`): gráfica, o el inicio de sesión de texto con un motivo. El inicio de sesión de texto se elige cuando la línea del kernel tiene `osyr.login=text`, cuando ya ha ocurrido un fallo gráfico en este arranque (`/run/osyr/greeter-failed`), cuando faltan [[glossary#greetd|greetd]], el greeter, cage, foot o la configuración, cuando la cuenta `osyr-greeter` no existe o cuando no hay nadie en la lista. Las mismas decisiones se pueden imprimir sin cambiar nada: `osyr-getty --decide`, `--decide-screen`, `--people` y `--home` (las pruebas y `osyr-hwtest` los usan).

Quién aparece en la lista sale de `listed`, que llama a `multiuser.people()` ([[people-and-homes#roles]]). Lee solo `/etc/passwd` y `/etc/group`, nunca el interior de una carpeta personal. Si no encuentra a nadie (una máquina cuyas cuentas perdieron el grupo), recurre a los nombres que `install.conf` da en `ADMINS=` y `LOGIN_USER=`.

:::why
Todo fallo acaba en el inicio de sesión de texto con contraseña, nunca en una consola sin contraseña ni en un ordenador bloqueado para siempre. Por eso `osyr-getty` es un script de shell con pocas dependencias: es la última línea de defensa, así que tiene que funcionar cuando no funcionan los programas de Python, los gráficos o greetd.
:::

### Antes de que aparezca la pantalla {#getty-before}

Para el camino gráfico, `graphical()` hace estos pasos en orden:

1. Espera una tarjeta gráfica de verdad, hasta `GPU_WAIT` = 45 segundos (`gpu_ready`). Se salta el framebuffer sencillo del firmware (`simpledrm`, `efifb`...) porque en algunos ordenadores el controlador real lo sustituye unos segundos después, y una pantalla dibujada sobre el viejo muere. Si no llega nada más, usa el framebuffer sencillo; si no hay ninguna tarjeta, se rinde (código 2).
2. Ejecuta `sweep`: `osyr-homekey sweep` (limitado a `SWEEP_WAIT` = 30 segundos) quita las claves de todos los que no han iniciado sesión ([[people-and-homes]]).
3. Ejecuta `close_homes`: cada carpeta personal se pone en modo 0700, y las carpetas propias de OSYR dentro de ella también se cierran (`ownfolders.py`). No se lee nada dentro de una carpeta personal.
4. Escribe la lista de nombres en `/run/osyr/login-users` (`write_users`).
5. Quita las marcas viejas de listo, sesión y recuperación, y arranca greetd con {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.

### Vigilar la pantalla {#getty-watch}

Después `osyr-getty` se queda y vigila a greetd. Espera el **archivo de listo** de la pantalla; si la pantalla no ha aparecido en `SHOW_WAIT` = 180 segundos, detiene greetd. A partir de ahí, cada 2 segundos comprueba que el archivo de listo se haya tocado en los últimos `STALE` = 60 segundos (la pantalla lo toca cada 5 segundos, `HEARTBEAT` en `osyr-greeter`). Un archivo caducado significa que la pantalla se congeló: se detiene greetd. Mientras una persona ha iniciado sesión, existe el **archivo de sesión** de la pantalla y la vigilancia se pausa. Cuando el archivo de listo vuelve tras una sesión, se vuelve a hacer el barrido de las carpetas personales y se reescribe la lista.

Si greetd termina o se detiene, `osyr-getty` anota por qué (`no-graphics-card`, `cannot-write-run`, `greetd-ended-N`, `screen-not-shown`, `screen-stopped`) en `/run/osyr/greeter-failed`, termina los procesos sobrantes de la pantalla (`loginctl terminate-user osyr-greeter`), devuelve tty1 al modo texto, imprime «the login screen is not available (why); log in here.» («la pantalla de entrada no está disponible (motivo); inicia sesión aquí») y ejecuta `agetty`.

Hay un caso que no es un fallo: **«Forgot your password?»** («¿Has olvidado la contraseña?»). Cuando la persona lo elige, la pantalla escribe su archivo de recuperación y termina. `osyr-getty` lo ve y ejecuta la consola de recuperación en este mismo tty, como root (`recover_console` en `login.py`, mira más abajo). Después sale, y systemd lo arranca otra vez, de modo que la pantalla vuelve.

## greetd y su configuración {#greetd}

[[glossary#buildroot|Buildroot]] construye greetd a partir de {{file:package/greetd/greetd.mk}} (versión 0.10.3, solo el demonio, escrito en Rust). Su configuración, {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}, dice estas cosas: usar el terminal virtual 1; usar el servicio [[glossary#pam|PAM]] `greetd` para la sesión de la persona; ejecutar `/usr/lib/osyr/osyr-greeter` como el usuario `osyr-greeter` con el servicio PAM `greetd-greeter`. greetd no es un servicio de systemd propio: lo arranca `osyr-getty` como proceso hijo.

### La cuenta propia de la pantalla {#greeter-account}

La pantalla de entrada se ejecuta como `osyr-greeter` (uid 970, `board/osyr/users.txt`): sin contraseña, sin carpeta personal, shell `/bin/false`. Otros tres archivos la limitan:

- {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}}: greetd abre la sesión de esta cuenta sin preguntar nada, pero llama igualmente al paso de credenciales de PAM. La pila solo tiene éxito para `osyr-greeter` (`pam_succeed_if.so user = osyr-greeter`), de modo que ninguna otra cuenta puede iniciar sesión de esta forma.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/user-970.slice.d/osyr-greeter.conf}}: sin red IP (`IPAddressDeny=any`), como máximo 400 MB de memoria y 128 tareas, y solo terminales, gráficos y dispositivos de entrada.
- {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-greeter.conf}}: crea `/run/osyr-greeter` (modo 0750), la carpeta de trabajo de la pantalla, y pone cada carpeta personal de `/home` en modo 0700.

{{file:board/osyr/rootfs-overlay/etc/systemd/logind.conf.d/osyr-greeter.conf}} fija `KillUserProcesses=yes`: cuando una sesión termina, no queda nada en marcha de ese usuario. Para el usuario de la pantalla esto limpia; para las personas trabaja junto a `osyr-homekey close`, que termina él mismo sus programas antes de bloquear la carpeta personal ([[people-and-homes#sweep]]).

## La pantalla: osyr-greeter {#greeter}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} es un archivo de Python con tres modos.

**El lanzador** (sin argumento, `launch`). Primero aplica un filtro a sus propias llamadas al sistema (`restrict_sockets` en `login.py`): a partir de ahí, él y todo lo que arranca solo pueden crear sockets Unix y netlink, y `io_uring` se rechaza. Netlink es cómo la pantalla lee el nombre del wifi del kernel sin ninguna red IP (`wifi_ssids`). Luego lee el aspecto, elige la distribución de teclado, le pregunta a `osyr-gpu-probe` si la tarjeta gráfica funciona (si no, `WLR_RENDERER=pixman`, dibujando con el procesador) y arranca `cage -d -s -- foot -c /etc/osyr/greeter/foot.ini ... osyr-greeter --screen`. Si cage falla, lo intenta una vez más dibujando con el procesador (pixman): cuando falló antes de que se mostrara la pantalla, o cuando la tarjeta gráfica desapareció bajo una pantalla que ya se había mostrado. Las opciones de foot llevan los colores de la persona; el archivo {{file:board/osyr/rootfs-overlay/etc/osyr/greeter/foot.ini}} tiene la fuente, el modo de pantalla completa y un respaldo oscuro.

**La pantalla** (`--screen`, clase `Screen`). Lee a las personas con `login.login_users()`, muestra el logotipo como imagen sixel (una forma de dibujar una imagen en un terminal), los nombres, el campo de la contraseña, el reloj, la versión y el nombre de la red. Las teclas de flecha o Tab eligen un nombre; Enter sobre el último elemento, «Forgot your password?», termina la pantalla a propósito. En el campo cada carácter se muestra como un asterisco, y Esc vuelve a la lista. Al pulsar Enter, `Screen.submit` llama a `login.login()` y, tras la tercera contraseña incorrecta, espera (`login.backoff`: 5, 10, 15 ... como máximo 30 segundos, además de la propia espera de PAM). Cada paso va al journal (etiqueta `osyr-greeter`), nunca la contraseña.

La pantalla vuelve a leer la lista de personas cada `PEOPLE_EVERY` = 2 segundos: a `screen` se le da `login.login_users` como `people`, así que una persona añadida o quitada con `osyr people` aparece sin reiniciar el equipo. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter#Screen.refresh_users}} conserva la lista anterior cuando la nueva está vacía (así siempre hay alguien con quien entrar) o es igual. Si se quita a la persona cuya contraseña se está escribiendo, la pantalla vuelve a la lista; la selección se queda en el mismo nombre. Si no se puede leer la lista, se anota en el diario una vez por tipo de error y la lista queda como estaba.

**La vista previa** (`--preview THEME ACCENT LANG`): la misma pantalla sin greetd. {{file:scripts/login-preview.sh}} la ejecuta en un contenedor para hacer las imágenes de las pantallas de entrada y de bloqueo para la documentación (necesita Docker y no forma parte de la imagen).

### Lo que la pantalla comparte con el resto: login.py {#login-py}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} contiene lo que necesitan tanto la pantalla como las consolas de texto. Aparte de la imagen del logotipo, dibujada con Pillow, usa solo la biblioteca estándar y los propios módulos de OSYR.

- **El espejo.** La pantalla debe parecerse al escritorio de la persona (tema, color de énfasis, idioma, teclado), pero nunca debe leer la carpeta personal de una persona. Por eso la propia sesión de la persona copia cuatro ajustes en un archivo del sistema, `/var/lib/osyr/login-look.conf` (`MIRROR`). El programa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-sync}} lo hace en cada inicio de sesión (`osyr-session` lo ejecuta en segundo plano), y las órdenes del aspecto llaman a `login.sync_later` tras cada cambio. `sync` escribe mediante el ayudante de root `osyr-settings-root login-look`, y `mirror_text` rechaza todo lo que esté fuera de las listas fijas, así que nada de lo que escribe una persona llega al archivo. `read_mirror` lo lee con rigor: todo lo desconocido pasa a ser el valor predeterminado. Antes del primer inicio de sesión, `screen_look` toma el idioma de `/etc/locale.conf` y el teclado del mapa de teclas de la consola.
- **Las palabras.** `WORDS` contiene los mensajes de la pantalla en siete idiomas; `colours` contiene la paleta de cada aspecto ([[desktop]]).
- **El cliente de greetd.** `Greetd` habla con el socket de greetd (`$GREETD_SOCK`): una longitud de 4 bytes en el orden de bytes de la máquina, y luego JSON. `login()` hace un intento: `create_session`, luego `post_auth_message_response` con la contraseña y luego `start_session` con la orden `/usr/bin/osyr-session --login`. Devuelve `ok`, `wrong` o `error`. Una pregunta que esta pantalla no sabe responder (un prompt visible, un segundo secreto) cancela la sesión.
- **Las consolas de texto alrededor de un inicio de sesión** (mira «Cuando algo va mal con la carpeta personal o la contraseña» más abajo).

## Las comprobaciones: las pilas de PAM {#pam}

Las pilas de PAM son listas de líneas; cada línea nombra un módulo y dice qué hacer con su respuesta. OSYR entrega estas:

| Archivo | Lo usa | Nota |
| --- | --- | --- |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} | la sesión de la persona mediante la pantalla de entrada | la comprobación completa, más abajo |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/login}} | la consola de texto y el inicio automático de la memoria USB | la misma pila que `greetd` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}} | la sesión propia de la pantalla | tiene éxito solo para `osyr-greeter` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/system-auth}} | `passwd`, `chpasswd` y las herramientas shadow | `pam_unix` sin más |

Que dos inicios de sesión usen una pila significa que siempre comprueban de la misma manera. En `greetd` y `login` el orden es:

1. **auth**: `pam_faillock preauth` (¿está bloqueada la cuenta?); si es así, `pam_exec` ejecuta `osyr-login-locked` y el inicio de sesión se detiene; luego `pam_unix` comprueba la contraseña; una incorrecta se cuenta (`authfail`), una correcta borra la cuenta (`authsucc`); luego `pam_osyr_home stash` guarda la contraseña en memoria para el paso de sesión. Los saltos `[success=1 ...]` cuentan líneas de un tipo; las pruebas los recalculan (`tests/login_cases.py`).
2. **account**: no bloqueada ni caducada; la persona está en el grupo `osyr-people`; y `pam_osyr_home check` mira su [[glossary#key-file|archivo de clave]]. Que falte no rechaza el inicio de sesión: `check` pasa, el `open` de más abajo no puede abrir la carpeta personal, y la sesión se abre bloqueada (`osyr-session --locked-home` lo dice).
3. **password**: para una persona, un cambio de contraseña mediante PAM se deniega (`pam_deny`), porque cambiarla también debe volver a envolver la clave de la carpeta personal: eso solo lo hace `osyr-homekey`.
4. **session**: límites, entorno (incluido el idioma de `/etc/locale.conf`), `pam_systemd` (registra la sesión en [[glossary#logind|logind]] y crea `/run/user/<uid>`) y, el último, `pam_osyr_home open`, que desbloquea la carpeta personal. El módulo se explica en [[people-and-homes]].

{{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}} fija el bloqueo: `deny = 10` contraseñas incorrectas en `fail_interval = 900` segundos bloquean la cuenta durante `unlock_time = 300` segundos. Root nunca se bloquea. La cuenta está en `/run/faillock`, así que un reinicio la borra. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-locked}} imprime el mensaje de «bloqueada» en el idioma de la persona (leído del espejo, nunca de la carpeta personal), escribe una línea en el registro del sistema y siempre sale con 1.

## La sesión: osyr-session y osyr-console {#session}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} es un script de shell que se ejecuta dos veces en un inicio de sesión.

- **`osyr-session --login`**: lo que arranca greetd. Vive en `/usr`, no en la carpeta personal de la persona, así que puede ejecutarse incluso cuando la carpeta personal no se abrió. Si `OSYR_HOME_LOCKED=1` (lo fija el módulo de PAM), muestra el aviso «your home could not be opened» («no se pudo abrir tu carpeta personal») y termina. Luego su función `forced_change` ejecuta los pasos del primer inicio de sesión: si `OSYR_MUST_CHANGE=1` (un administrador creó o restableció la contraseña), una contraseña propia de la persona y una frase de recuperación propia (`forced_change_main`; dejarlo vacío o quedarse sin intentos termina la sesión); si no, si el archivo de recordatorio `~/.local/state/osyr/phrase-due` está ahí, solo la frase que aún se debe (`phrase_due_main`, que nunca termina la sesión). Después exporta `OSYR_MUST_CHANGE=done`, para que nada se ejecute dos veces, y arranca el shell de inicio de sesión de la persona.
- **`osyr-session`** (desde `~/.bash_profile` en tty1): lee el idioma de la persona, crea `~/.local/state/osyr` con modo 0700, actualiza los archivos de shell (`osyr-skel-sync`), arranca `osyr-login-sync` y `osyr-notices show` en segundo plano, espera la tarjeta gráfica, ejecuta `osyr-gpu-probe` (sin un controlador 3D utilizable fija `WLR_RENDERER=pixman`, porque el modelo necesita los hilos del procesador) y arranca `sway -c /etc/sway/config`. Si sway falla con «Found 0 GPUs» o «Failed to create renderer», lo reintenta una vez. El registro es `~/.local/state/osyr/sway.log` (más abajo, «Un registro que se mantiene pequeño»). Cómo termina está en «Cerrar la sesión» más abajo.
- **`osyr-session --first-login`**: solo los pasos del primer inicio de sesión, para un inicio de sesión en una **consola de texto** (tty2, la línea serie, el inicio de sesión de texto de tty1). {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-home.sh}}, que `/etc/profile` lee antes de los archivos propios de la persona, lo ejecuta cuando el módulo de PAM fijó `OSYR_MUST_CHANGE=1` o está el recordatorio `phrase-due`; dejar la contraseña vacía (o Ctrl+D) cierra la sesión, como en la pantalla. Ctrl+C y Ctrl+\ se ignoran durante estos pasos (el archivo arranca el ayudante desde un subshell que los ignora, y luego `exec`): un shell de inicio de sesión cuyo hijo muriera por Ctrl+C dejaría de leer `/etc/profile` y daría un shell, que se saltaría el cambio. Cuando el módulo de PAM fijó `OSYR_HOME_LOCKED=1`, el mismo archivo imprime en cambio el aviso «home could not be opened», va a `/` y deja la consola abierta, porque un administrador puede necesitarla para reparaciones. No hace nada en un terminal gráfico (`WAYLAND_DISPLAY` fijada), en un shell que no es interactivo, ni una vez que `OSYR_MUST_CHANGE=done`.

Los dos caminos, `osyr-session --login` de la pantalla (después de `forced_change`) y `osyr-home.sh` en una consola de texto con la carpeta personal abierta (después de esos pasos, si los hubo), arrancan `osyr-user-units` en segundo plano (abajo).

#### Un registro que se mantiene pequeño: osyr-logcap {#logcap}

`sway.log` guarda la salida de sway y la salida de errores de cada programa que sway arranca. Tras una reanudación de
la suspensión, un error gráfico se repitió 18.567 veces, 3,7 MB en una tarde. Por eso `osyr-session` arranca sway a
través de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-logcap}} (código en
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logcap.py}}), en su función `run_sway`:

- una línea se compara sin su marca de hora y con sus números en blanco (`key_of`); las primeras `REPEAT_FIRST` (5)
  veces se escribe tal como llegó, después solo se cuenta, y una línea «(the next line repeated, N more times so far: ...)» se
  escribe cuando la cuenta llega a 10, 100, 1000..., y «(a line repeated N more times in all: ...)» al final para las demás;
- el archivo deja de crecer en `CAP` (1 MiB; una línea, con el nombre del registro, lo dice); las últimas `TAIL_LINES` (200) líneas siguen en `sway.log.tail`, que se
  reescribe cada pocos segundos y al final, así que el final de una sesión larga sigue estando;
- el registro es un archivo propio de la persona (0600, nunca se sigue a través de un enlace); una escritura que falla
  para el registro, nunca a sway. SIGTERM, SIGHUP, SIGINT y SIGQUIT se pasan a sway.

El código de salida es el de sway, así que los reintentos de arriba siguen funcionando. `osyr-logcap` crea un archivo
«listo» en cuanto sway ha arrancado: un fallo antes de eso (el ayudante falta o no puede ejecutarse, o el código 125, no
se pudo abrir el registro) es del propio ayudante, y `osyr-session` arranca entonces sway escribiendo el archivo él
mismo, como antes. Una vez que sway ha arrancado, esta alternativa nunca lo arranca una segunda vez.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} es lo que sway ejecuta en su primera ventana ([[desktop]]): arranca `osyr-firstboot`, y si este terminó, el asistente `osyr-chat` ([[assistant]]) en un bucle. Al salir del asistente se ofrece Enter para abrirlo otra vez, o `shell` para quedarse en un terminal. Desde la v0.76.0 lo que se escribió o se pegó antes de ese ofrecimiento, o antes de abrir una shell, se descarta (`drop_waiting`), y una línea pegada espera a Enter.

### Los servicios propios de la persona: osyr-user-units {#user-units}

`pam_systemd` arranca el gestor de usuario de systemd de la persona (`systemd --user`) y lo espera, y solo después
`pam_osyr_home open` añade la clave de la carpeta personal, unos tres segundos más tarde. Cuando el gestor arranca, lee
sus carpetas de unidades y calcula lo que quiere `default.target`: con la carpeta personal todavía cerrada no puede leer
`~/.config/systemd/user`. Así que los servicios y temporizadores que una persona hizo, los enlaces de
`systemctl --user enable` (también a unidades incluidas en `/usr/lib/systemd/user`, como `osyr-call-ring` u
`osyr-sync.timer`), cada `osyr schedule` y `~/.config/environment.d` eran invisibles al iniciar sesión, y una unidad
incluida cuya condición mira en la carpeta personal (`osyr-call.service`) se saltaba. Visto en un portátil el 17 Dec
2026: dos unidades activadas solo arrancaron tras un `systemctl --user restart` a mano.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-user-units}} (código en
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py}}) lo repara una vez abierta la carpeta personal. Se
ejecuta como la persona, nunca como root, y nunca cuando `OSYR_HOME_LOCKED=1`:

1. `systemctl --user daemon-reload`: el gestor vuelve a leer sus carpetas, los enlaces y `environment.d`.
2. `to_start` recorre lo que arrastra `default.target` (Wants, Requires, Upholds) a través de cada unidad que funciona
   o aún espera para arrancar, y se queda con cada unidad que este gestor **nunca** arrancó: inactiva, sin trabajo en
   cola y con `InactiveExitTimestampMonotonic` igual a 0 (systemd conserva ese tiempo tras una recarga).
3. Un `systemctl --user start --no-block` para cada una de esas unidades, así que una que ni siquiera se puede poner en
   cola (requiere una unidad que no existe) falla sola. `names_of` lee los nombres deshaciendo las comillas de systemd:
   un nombre escapado, como la instancia de una plantilla hecha con `systemd-escape`, llega entre comillas dobles y con
   la barra invertida doblada.
4. `wireplumber_state` arregla los ajustes de sonido. WirePlumber (el programa que elige los dispositivos de sonido y
   guarda sus volúmenes) arranca con el gestor, antes de que se abra la carpeta personal; no podía crear
   `~/.local/state/wireplumber` («Required key not available») y no lo volvía a intentar, así que los volúmenes, el
   nivel del micrófono y el dispositivo por omisión se olvidaban en cada inicio de sesión (visto en un portátil con la
   v0.72, 22 de diciembre de 2026). Ahora la carpeta se crea aquí (0700), y WirePlumber se reinicia **una vez**
   (`--no-block`) solo cuando el journal de su ejecución actual (su `InvocationID`, leído por `journal_has_failure`)
   muestra ese fallo (`WP_FAILED`). Sin fallo en el journal se deja en paz, así que un inicio de sesión posterior en el
   mismo arranque nunca reinicia un WirePlumber sano. El WirePlumber de la pantalla de inicio pertenece a otra cuenta
   y no se toca.

Nada arranca dos veces: una unidad que funciona, un oneshot que ya se ejecutó, una unidad que falló y una que la
persona paró tienen todas un tiempo y se dejan en paz. Un simple `systemctl --user start default.target` se probó y se
descartó: volvió a ejecutar un oneshot ya terminado y no arrancó los temporizadores nuevos, porque `timers.target` ya
estaba activo. Dos inicios de sesión en el mismo momento se turnan con un cerrojo en `$XDG_RUNTIME_DIR/osyr`. El
resultado es una línea `user-units` en `tools.log` ([[diagnostics]]); un error nunca detiene el inicio de sesión.
Arrancado desde el árbol, por ejemplo por una prueba en el ordenador de un desarrollador, no hace nada salvo que la
prueba lo pida (`OSYR_USER_UNITS_TREE=1`), así que nunca toca el gestor propio del desarrollador.

Se ejecuta una vez por inicio de sesión: el primer shell de entrada exporta `OSYR_USER_UNITS=started`, así que un
`bash -l` anidado o una ventana de tmux no lo vuelven a ejecutar, y `sudo -i` (root) nunca lo ejecuta. La línea
`user-units` de `tools.log` lleva solo cuentas, por ejemplo `ok OK "3 started, 0 failed, 0 skipped"`, o
`partial PARTIAL` cuando una unidad falló; skipped cuenta los nombres que no son nombres de unidad, y ", walk cut" dice
que el límite de 1000 unidades cortó el recorrido. ", wireplumber restarted" (o "restart_failed") se añade cuando el paso 4 lo reinició. Si ni siquiera se puede cargar el código de OSYR, el programa deja
igualmente `user-units fail IMPORT` mediante `osyr-trace`. `osyr-call-ring` y `osyr-sync.timer` tienen una sección
`[Install]` para que `enable` funcione, y siguen apagados para todos gracias a
{{file:board/osyr/rootfs-overlay/etc/systemd/user-preset/10-osyr.preset}}.

### Cerrar la sesión {#logout}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-logout}} (código en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py#main}}) es lo que ejecuta Super+Shift+E ([[desktop]]), y también se puede escribir en el lanzador (Super+D). Primero pregunta, en el idioma de la persona, con el menú del lanzador (`osyr-menu`): «Cancel» es la primera línea, luego «Log out», luego los títulos de las ventanas abiertas (`windows()` lee el árbol de sway; como máximo `MAX_LISTED` = 8, luego «and N more»), porque su trabajo sin guardar se pierde. Escape o «Cancel» no cambian nada. Con «Log out», `close_browser()` hace primero que OSYR Browser cierre sus ventanas en orden mientras aún tienen pantalla, para que puedan volver la próxima vez ([[the-box#other-browser-quit]]): espera como máximo 15 segundos, nada en absoluto si ese navegador no está en marcha, y un fallo se anota en el registro (`BROWSER_STILL_RUNNING`, `BROWSER_QUIT_FAILED`) pero nunca detiene el cierre de sesión. Desde la v0.76.0, el archivo de marca que se nombra a continuación ya está escrito antes (`mark()`), para que lo que se cierra no se registre como cerrado. Después `leave()` escribe un archivo de marca, `$XDG_RUNTIME_DIR/osyr/logout` (modo 0600, nunca a través de un enlace), y ejecuta `swaymsg exit`; si sway no lo acepta, la marca se quita de nuevo y un aviso dice que la sesión sigue abierta. Un `exit` fallido cuenta igualmente como aceptado si sway ya no responde justo después (`sway_answers()` pregunta `swaymsg -t get_version` hasta tres veces): sway suele terminar antes de enviar su respuesta a `exit`, y sin esto la marca se quitaría aunque la sesión se estuviera cerrando. `osyr-logout --now` se salta la pregunta. Fuera del escritorio se niega (salida 2, `NOT_IN_DESKTOP`).

Cuando sway termina, `osyr-session` decide qué pasó. Quita cualquier marca vieja antes de que arranque sway y mide cuánto tiempo estuvo sway en marcha:

| Cómo terminó sway | Qué hace `osyr-session` |
| --- | --- |
| la marca está ahí (un archivo de verdad, no un enlace) | la persona cerró la sesión: sale |
| código de salida 0 tras al menos `QUICK` = 10 segundos (`OSYR_SESSION_QUICK`): un `swaymsg exit` escrito a mano, logind terminando la sesión | lo mismo: sale |
| en un ordenador instalado (`/etc/osyr/install.conf` está ahí): sway estuvo en marcha al menos 10 segundos y luego falló (una caída) | dice «the desktop stopped» («el escritorio se detuvo») con la ruta del registro, escribe una traza (`session crash-end`), espera 5 segundos y sale: la sesión termina, la carpeta personal se bloquea y vuelve la pantalla de entrada |
| sway no pudo arrancar o terminó antes de 10 segundos, o cualquier fallo en la memoria USB | un shell en tty1 con la ruta del registro y «Type 'exec osyr-session' to retry» («escribe 'exec osyr-session' para reintentar»), la única forma de reparar, nunca un bucle de inicio de sesión |

Un escritorio que terminó sin `osyr-logout` (la segunda y la tercera fila) no cerró antes el navegador. Ese
navegador está entonces terminando solo y anotando sus ventanas abiertas, así que `osyr-session` lo espera (`browser_quit`,
los mismos 15 segundos como máximo) antes de salir, porque el final de la sesión detiene todos los programas de golpe.
Después de `osyr-logout` no espera por segunda vez. Cuando el ordenador se apaga o se reinicia, una unidad del sistema
hace este trabajo antes de que se detengan las sesiones ([[the-box#other-browser-quit]]).

Como `~/.bash_profile` arrancó `osyr-session` con `exec`, su salida termina el inicio de sesión: PAM cierra la sesión (`osyr-homekey close` termina los programas de la persona y quita la clave de la carpeta personal, salvo que tenga otra sesión abierta, [[people-and-homes#sweep]]) y greetd vuelve a mostrar la pantalla de entrada, lo que `osyr-getty` ve como la vuelta del archivo de listo (mira «Vigilar la pantalla»). En la memoria USB el inicio de sesión automático arranca de nuevo el escritorio.

Una caída en un ordenador instalado termina la sesión porque un shell dejado en tty1 con la carpeta personal abierta sería una forma de saltarse la pantalla de bloqueo (un sway que se cae bajo swaylock). Un escritorio que nunca llegó a arrancar sí recibe el shell, porque es la única forma de reparar desde la pantalla; no es un bucle, porque la pantalla de entrada vuelve a pedir una contraseña. En la memoria USB todo fallo recibe el shell: su inicio de sesión automático arrancaría una y otra vez un escritorio que se cae. Antes de la v0.60.0, Super+Shift+E ejecutaba `swaymsg exit` y siempre dejaba un shell en tty1, con la sesión iniciada, para quien viniera después.

## Cuando algo va mal con la carpeta personal o la contraseña {#consoles}

Cuatro pequeñas pantallas de texto viven en `login.py`, en el idioma de la pantalla, como programas de terminal sencillos (`Console` lee una respuesta con un tiempo límite y sin eco para los secretos; el eco se apaga antes de mostrar la pregunta, así que lo que se escribe después de que aparezca ni se muestra ni se pierde):

| Pantalla | La arranca | Cuándo | Qué hace |
| --- | --- | --- | --- |
| `locked_main` | `osyr-session --locked-home` | la carpeta personal no se abrió | lo dice y espera Enter; la sesión termina |
| `forced_change_main` | `osyr-session` | la contraseña la fijó un administrador (`OSYR_MUST_CHANGE=1`) | pide la contraseña actual y la nueva (dos veces; la misma otra vez se rechaza, `SAME_PASSWORD`), luego llama a `osyr-homekey passwd`, luego muestra la nueva frase de recuperación propia de la persona y pide dos grupos de vuelta (`own_phrase_step`, [[people-and-homes#must-change]]); 5 intentos |
| `phrase_due_main` | `osyr-session` | una frase de recuperación aún debida (`phrase-due`) | pide la contraseña, `osyr-homekey recovery` crea una frase nueva, se muestra y se vuelve a escribir; si se deja vacío, vuelve en el inicio de sesión siguiente; 3 intentos; nunca termina la sesión |
| `recover_console` | `osyr-getty`, como root | «Forgot your password?» | pide el nombre, la frase de recuperación y una contraseña nueva y llama a `osyr-homekey recover`; 3 intentos |

Antes de recuperar a nadie, `recover_account_ok` pregunta a la pila de cuentas `osyr-recover` de PAM ({{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, [[people-and-homes]]) si la cuenta puede recuperarse siquiera, a través de la biblioteca de C con `ctypes`. Tras una recuperación con éxito, `reset_faillock` borra la cuenta de fallos, para que los intentos incorrectos de la contraseña olvidada no bloqueen la nueva. Los secretos van solo a la entrada estándar del ayudante y nunca se registran.

## La pantalla de bloqueo {#lock}

El mismo aspecto se usa de nuevo cuando la pantalla se bloquea. El bloqueo ocurre en tres situaciones:

| Cuándo | Quién lo pide | Archivo |
| --- | --- | --- |
| tiempo inactivo (20 minutos por omisión) | `swayidle`, arrancado por `osyr-idle` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} ([[desktop]]) |
| una tecla, o el bloqueo de logind (la tapa, `loginctl lock-session`) | `osyr-idle lock-now` (Super+Ctrl+L), `osyr-idle lock-fast` | el mismo |
| antes de cada suspensión | `osyr-sleep-lock`, ejecutado por systemd | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-sleep-lock}} |

Los tres acaban de la misma manera: `osyr-idle` ejecuta `osyr-lockimage`, luego `swaylock` con el aspecto de la persona ({{file:board/osyr/rootfs-overlay/etc/swaylock/config}} para el aspecto oscuro predeterminado; los demás aspectos tienen su archivo en `/etc/osyr/theme/`). `swaylock` se construye a partir de {{file:package/swaylock/swaylock.mk}} (versión 1.8.6, con PAM activado).

**La imagen.** swaylock dibuja un anillo pero ningún texto. Para decirle a la persona qué hacer, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-lockimage}} llama a `lockscreen.render` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py#render}}), que dibuja una imagen con Pillow con la disposición de la pantalla de entrada: el logotipo, el nombre de la persona, el lugar del anillo, «Locked · Type your password and press Enter.» («Bloqueado · Escribe tu contraseña y pulsa Enter.») y una línea inferior con la versión, la hora del bloqueo y la red. El texto está en siete idiomas (`WORDS`). No muestra nada privado. La hora es el momento del bloqueo, no un reloj en vivo, y lo dice («Locked at 14:32»). Si el dibujo falla, `osyr-idle` bloquea sin la imagen: un bloqueo nunca espera a una imagen.

:::why
Se podría parchear swaylock para que dibujara un reloj y texto. La explicación del propio módulo para no hacerlo: swaylock es el programa que guarda la sesión, así que un parche en él (código en C) corre el riesgo de dejar a la persona ante una pantalla sin forma de entrar. Una imagen aparte, hecha por un pequeño programa de Python y mostrada por un swaylock sin modificar, mantiene pequeña la guardia. El precio es que el reloj no es en vivo.
:::

**¿Está bloqueada?** `lockscreen.is_locked` falla cerrando: dice «bloqueada» si existe el archivo de marca `$XDG_RUNTIME_DIR/osyr/locked`, si hay un swaylock de esta persona en marcha o si no puede saberlo. El lector de pantalla ([[desktop]]) lo usa para no leer nunca en voz alta lo que hay tras el bloqueo.

**Bloquear antes de suspender.** El gancho «before sleep» propio de swayidle no puede funcionar aquí: sin polkit, logind no le da a la persona un inhibidor de suspensión, así que el bloqueo solía llegar después de despertar. En su lugar, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-sleep-lock.service}} se ejecuta como root antes de `sleep.target` (lo incorpora {{file:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/osyr-sleep-lock.conf}}). El programa encuentra cada sway de una persona (uid 1000 o más), le pide a cada uno, como esa persona, que ejecute `osyr-idle sleep-lock`, y espera hasta que swaylock escribe su archivo de listo con un swaylock de ese escritorio en marcha (`Desktop.locked`). Si no se puede preguntar a sway, usa `loginctl lock-sessions`. Espera como máximo `WAIT` = 8 segundos (`OSYR_SLEEP_LOCK_WAIT`); luego el ordenador se suspende de todos modos, y el journal dice «screen NOT locked» («pantalla NO bloqueada»): un portátil al 3 % no debe morir despierto.

## Cuando se acaba la memoria {#memory}

Cuando un portátil se queda sin memoria, el núcleo termina el programa con la puntuación más alta: su tamaño más su
`oom_score_adj`. En un portátil de 7 GB con siete pestañas del navegador terminó una vez el sonido y el bus de mensajes
de la sesión antes que la página web grande que ocupaba la memoria, porque systemd da 200 a todos los servicios del
usuario. Ahora cada clase de programa tiene su sitio, escrito en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/memorder.py}}: primero OSYR Browser (800, lo pone su lanzador, como el motor del editor de diagramas y el modelo de embeddings), luego la caja (700), los modelos
(600 y 500), los servicios normales del usuario y lo que ejecutan la persona o el asistente (100), los servicios del sistema (0) y al final la sesión (-100) y el
bloqueo de pantalla (-200). El navegador escribe 0 para su propio proceso principal al arrancar, así que su 800 se le
da una segunda vez cuando ya está en marcha: al navegador de la persona, el anfitrión nativo de la extensión
([[falken-apps#firefox]]); a la copia del editor de Diagramas, un pequeño programa del propio editor
([[falken-apps#drawio]]). Los cambios posteriores del propio navegador están desactivados por política.

Un programa puede subir su valor, y bajarlo solo hasta un suelo que root dio a uno de sus padres. Por eso los suelos
se ponen desde el lado del sistema: el inicio de sesión en tty1 a -200 ({{dir:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/}}), el gestor de usuario de la persona a
-100 ({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-memorder.conf}}), el valor por defecto de los servicios del usuario a 100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user.conf.d/}}), y el bus de mensajes, PipeWire y
WirePlumber a -100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user/}}). `osyr-session` pone sway a -100 antes de arrancarlo, y `osyr-idle` pone swaylock a -200. Si
swaylock termina de todos modos, sway mantiene la pantalla bloqueada, y `osyr-idle` arranca un bloqueo nuevo, que se
hace cargo del bloqueo.

Todo lo que arranca sway hereda su -100, así que los programas que ejecutan la persona o el asistente suben a 100 al arrancar (`memorder.at_least`): el terminal (`osyr-term`, salvo el que ejecuta el chat), el lanzador (`osyr-menu`), cada orden `osyr`, las líneas de órdenes del asistente y las aplicaciones de Falken. Así un programa desbocado termina antes que los modelos y la sesión, nunca después.

**systemd-oomd**, que puede actuar antes de que el núcleo tenga que elegir, mantiene sus límites en {{dir:board/osyr/rootfs-overlay/etc/systemd/oomd.conf.d/}} (swap lleno al 90 %, o parado esperando memoria el 40 % del tiempo durante 15 segundos) para las unidades que pidan ser vigiladas. Ninguna unidad de OSYR lo pide, así que quien elige es el núcleo. El `oom.txt` del informe de problemas ([[diagnostics#diag]]) dice qué terminó cualquiera de los dos.

## Qué protege esto y qué no {#limits}

- La pantalla de entrada no puede leer una carpeta personal y no tiene red IP; su aspecto sale de una copia del sistema de cuatro ajustes.
- Las contraseñas incorrectas están limitadas por faillock (10 en 15 minutos, 5 minutos de espera) y por las esperas propias de la pantalla.
- Un fallo del inicio de sesión gráfico siempre acaba en un inicio de sesión de texto con contraseña, nunca en una consola abierta.
- La memoria USB **no tiene contraseña**: su única persona inicia sesión automáticamente. Es deliberado (mira [[people-and-homes]]).
- La cuenta de faillock se guarda en `/run`, así que reiniciar el ordenador la borra.
- El bloqueo antes de suspender espera como máximo 8 segundos. Si sway no responde a tiempo, el ordenador se suspende sin bloquear, y solo lo registra el journal.

Todo el camino en una sola historia: [[when-you-log-in]]. El escritorio que arranca al final: [[desktop]].
