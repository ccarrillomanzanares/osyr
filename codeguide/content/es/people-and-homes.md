---
id: people-and-homes
title: Personas, carpetas personales cifradas y recuperación
short: Personas y carpetas
summary: Cómo un solo ordenador sirve a varias personas: cuentas y administradores, una carpeta personal cifrada con la clave propia de cada persona, cómo la abre el inicio de sesión, la frase de recuperación y cómo las dos ranuras del sistema conocen a las mismas personas.
commit: 4d608411
---

## Por qué existe esta pieza {#why}

Hasta la versión 0.60, OSYR tenía una sola cuenta, llamada `osyr`, y todo estaba escrito para ella. En una casa es habitual compartir un ordenador, así que desde la v0.60.0 un OSYR instalado puede tener varias **personas**. Cada una tiene un nombre, una contraseña y una carpeta personal que las demás no pueden leer.

Dos ideas dan forma al código:

- **Una carpeta personal solo se abre con la contraseña de su persona.** Los archivos de `/home/<nombre>` están cifrados con una clave que solo se guarda en forma sellada. La contraseña de inicio de sesión la abre. Nadie más tiene una copia, ni siquiera un administrador.
- **El asistente nunca gestiona personas.** Añadir una persona, quitar otra o restablecer una contraseña lo hace una persona, en un terminal, con la contraseña de un administrador. El asistente solo puede listar quién usa el ordenador.

La memoria USB no cambia: sigue teniendo una sola persona, `osyr`, una carpeta personal normal (sin cifrar) y un inicio de sesión automático. Varias personas necesitan OSYR instalado en un disco ([[install-and-first-start]]).

## Personas y administradores {#roles}

Una **persona** es una cuenta de Linux normal que es miembro del grupo `osyr-people`, con un número de usuario (uid) entre 1000 y 59999 y una carpeta personal con modo 0700 (solo su dueña puede entrar). Un **administrador** es una persona que está también en el grupo `wheel`. Estas reglas están escritas una sola vez, en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py}} (`GROUP`, `ADMIN_GROUP`, `FIRST_UID`, `LAST_UID`), y todos los demás programas las leen de allí. La función {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#people}} lista a las personas directamente desde `/etc/passwd` y `/etc/group`; nunca mira dentro de una carpeta personal. El número fijo del grupo está en {{file:board/osyr/users.txt}}.

Solo un administrador puede añadir o quitar personas, actualizar el sistema y cambiar los modelos. Siempre hay al menos un administrador: quitar o degradar al último se rechaza.

La orden para todo esto es `osyr people`, en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py}}:

| Orden | Quién | Qué hace |
| --- | --- | --- |
| `osyr people list` | todos, también el asistente | nombres y quién administra; nada más |
| `osyr people add NAME [--admin]` | un administrador, en un terminal | una persona nueva con una carpeta personal cifrada |
| `osyr people remove NAME` | un administrador | pregunta cada vez: dejar la carpeta personal cifrada aparte o borrarla |
| `osyr people admin NAME on\|off` | un administrador | hace o deja de hacer administrador a una persona |
| `osyr people password NAME` | un administrador | un restablecimiento para quien perdió la contraseña y la frase (sus archivos viejos siguen cerrados) |
| `osyr people recovery` | la persona | una frase de recuperación nueva para uno mismo |

### Dos mitades: la parte visible y el ayudante de root {#root-helper}

`osyr people` en sí se ejecuta como la persona que lo escribió. Para cada cambio arranca el ayudante de root {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} mediante `sudo`, y `sudo` pide la contraseña **propia** del administrador (a propósito no hay ninguna regla que se la salte). El código del ayudante vive en el mismo archivo, `people.py` (`root_main`, `root_add`, `root_remove`...), así que el instalador y la orden ejecutan exactamente los mismos pasos.

:::why
Un ayudante de root llamado con `sudo` mantiene pequeña y comprobada la parte peligrosa: es el único código que ejecuta `useradd` y `userdel`, comprueba cada nombre con {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}} (minúsculas, que no sea un nombre de sistema, que no empiece por un punto), y los secretos llegan a otros programas solo por su entrada estándar, nunca en una línea de órdenes donde otros programas podrían verlos. El ayudante también se hace a sí mismo «no volcable» (`undumpable` en `osyr-people-root`), de modo que ningún otro programa pueda leer su memoria mientras hay una contraseña en ella.
:::

El asistente no puede llegar a nada de esto. `osyr-chat` rechaza antes de ejecutarla toda orden `osyr people` salvo `list` (busca `words[:1] == ["people"]` en {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat}}), y le dice al modelo que dé a la persona la orden para que la escriba ella. Mira [[guards]] para la regla general.

## Dos capas de cifrado {#two-layers}

Un disco instalado con cifrado tiene dos cerraduras, una dentro de la otra:

1. **El volumen `/home`** ([[glossary#luks|LUKS2]], hecho por `osyr-install`). Todos los que arrancan el ordenador escriben su frase de arranque. Protege lo que pertenece a la máquina: las claves del wifi, los emparejamientos de Bluetooth, el journal del sistema, los prompts guardados del modelo (solo en un ordenador de una persona, con el número de esa persona en el nombre: `prefix-u<uid>-...` y, en la v0.72.0, `head-u<uid>-...`; mira `slot_file_ok` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#slot_file_ok}} y [[model-server#saved-prompts]]) y las claves selladas de las personas. Es la cerradura del hogar, no la de una persona.
2. **La carpeta personal de cada persona**, `/home/<nombre>`. Es una carpeta cifrada por el propio kernel de Linux (*[[glossary#fscrypt|fscrypt]]*, política versión 2: AES-256-XTS para el contenido, AES-256-CTS para los nombres de archivo) con su propia clave aleatoria de 64 bytes. Sin esa clave, los archivos e incluso sus nombres son ilegibles, para otra persona, para un administrador mientras la persona no ha iniciado sesión, o para alguien que tenga la [[glossary#start-up-passphrase|frase de arranque]] y arranque otro sistema.

Este capítulo trata de la segunda capa. La primera está en [[install-and-first-start]].

## El archivo de clave {#key-file}

La clave de la carpeta personal nunca se guarda tal cual. Se guarda en un **archivo de clave**, uno por persona, en `/home/.osyr-state/homekeys/` (carpeta de root, modo 0700; archivos 0600). Esa carpeta está en el volumen `/home` cifrado, así que las dos ranuras del sistema ven los mismos [[glossary#key-file|archivos de clave]] ([[boot-and-slots]]).

Un archivo de clave es un pequeño documento JSON (`validate_keyfile` en `multiuser.py` comprueba su forma exacta). Contiene el uid, el nombre y la carpeta personal de la persona, un id de carpeta aleatorio (que es también el nombre del archivo), el identificador de la clave en el kernel (`key_id`) y una lista de **protectores**. Un [[glossary#protector|protector]] es la clave de la carpeta personal sellada con un secreto:

- un protector `password`, sellado con la contraseña de inicio de sesión;
- un protector `recovery`, sellado con la [[glossary#recovery-phrase|frase de recuperación]] de la persona.

Para sellar, el ayudante convierte el secreto en una clave de envoltura de 32 bytes con **argon2id** (una función deliberadamente lenta, para que adivinar contraseñas sin conexión cueste tiempo y memoria), y luego cifra la clave de la carpeta personal con **ChaCha20-Poly1305**. Los parámetros son constantes en `multiuser.py`: `KDF_T = 2`, `KDF_M_KIB = 327680` (320 MiB de memoria), `KDF_P = 1`, medidos en unos 2 segundos por intento en el portátil de pruebas más lento. Un archivo de clave por debajo de los mínimos de `FLOORS` se rechaza por demasiado débil (`PARAMS_TOO_WEAK`).

Cada sellado también autentica una etiqueta, construida por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#aad}} a partir de la versión, el uid, el nombre, el id de la carpeta, el id de la clave, el tipo y los parámetros de [[glossary#argon2id|argon2id]]. Un protector copiado al archivo de otra persona, convertido en otro tipo o con parámetros más débiles no se abre.

:::note
Escribir un archivo de clave es atómico (`write_keyfile` en `homekey.py`): un archivo temporal, `fsync`, renombrar, luego `fsync` de la carpeta, todo bajo un bloqueo (`flock` en `homekeys/.lock`). Un corte de luz deja o el archivo viejo o el nuevo, nunca la mitad de cada uno.
:::

## osyr-homekey: el único programa que toca las claves {#helper}

Todo el trabajo con claves lo hace un solo programa de root, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, cuyo código es {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}. Sus órdenes están listadas en su propia cabecera: `create`, `open`, `check`, `close`, `lock`, `sweep`, `passwd`, `recover`, `recovery`, `reset` y `status`.

Sus reglas, desde el principio de `homekey.py`:

- se endurece a sí mismo primero (`harden()`: sin volcado de memoria, no volcable), antes de leer ningún secreto;
- los secretos llegan solo por la entrada estándar, uno por línea, y una frase de recuperación nueva sale solo por el descriptor de archivo 3; se guardan en buffers `bytearray` y se borran tras usarlos;
- la clave va al kernel con una llamada `ioctl` desde este mismo proceso (`Kernel.add_key`), así que ningún otro programa la ve nunca;
- la persona para la que trabaja sale del entorno de [[glossary#pam|PAM]] (`PAM_USER`) o, mediante `sudo`, de `SUDO_UID`, nunca de un nombre en la línea de órdenes para esas órdenes;
- responde con una línea de JSON, `{"ok": ..., "code": ...}`, como hace la orden `osyr` ([[osyr-cli]]).

Todo lo que toca el sistema pasa por una sola clase, `System`, para que las pruebas puedan sustituir el kernel y los programas por dobles (`tests/doubles/fscrypt_fake.py`) y ejecutarlo todo sin root.

### Crear una carpeta personal {#create}

`osyr people add` pide la contraseña nueva dos veces y la comprueba (`password_problem` en `people.py`: al menos 12 caracteres, que no sea el nombre de usuario ni una contraseña común o de fábrica, la regla de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}). Después `create_account`:

1. ejecuta `useradd -M` (sin carpeta personal todavía) con un número de usuario que nunca se ha dado antes (`next_uid`) y los grupos `osyr-people` y, para un administrador, `wheel`. La cuenta aún no puede iniciar sesión;
2. llama a `osyr-homekey create`, cuyo `make_home` crea la carpeta vacía, crea una clave aleatoria, la añade al kernel, fija la política de cifrado en la carpeta vacía, escribe el archivo de clave con ambos protectores, copia `/etc/skel` en la carpeta personal **mientras la clave está cargada**, vuelve a quitar la clave y solo entonces da la carpeta a la persona (ningún proceso de ese uid puede entrar mientras la clave está cargada) y fija la contraseña con `chpasswd` (por su entrada estándar). `osyr people add` lo llama como `osyr-homekey create NAME --must-change` (`create_account(..., must_change=True)` en `_add`), así que el archivo de clave queda marcado con `must_change`: la contraseña es la del administrador, no la de la persona (mira «Contraseñas» más abajo). La primera persona del instalador escribió su propia contraseña, así que el instalador deja la marca apagada;
3. fija la contraseña una vez más con `chpasswd` y borra todos los campos de caducidad de contraseña con `chage`, porque un cambio forzado en OSYR es siempre solo el `must_change` del archivo de clave, nunca la caducidad del archivo shadow.

La frase de recuperación se muestra una vez en el terminal (14 grupos de 4 caracteres, `phrase_of` en `multiuser.py`), y el administrador debe volver a escribir dos de sus grupos (`confirm_phrase`). Si eso falla, todo se deshace (`undo_create`): nunca queda una cuenta sin una carpeta personal que funcione y una frase apuntada. Para `add` y para un restablecimiento, `confirm_phrase(..., temporary=True)` dice que la frase es **temporal**: el administrador se la da a la persona junto con la contraseña, y las dos dejan de abrir la carpeta personal en el primer inicio de sesión de la persona, que crea una frase propia (mira «Contraseñas» más abajo).

## Abrir la carpeta personal al iniciar sesión {#login-open}

Los programas de inicio de sesión (la pantalla de entrada gráfica y el `login` de texto) usan PAM, la biblioteca estándar de Linux que ejecuta una lista de comprobaciones, la *pila*, escrita en `/etc/pam.d/greetd` y `/etc/pam.d/login`. OSYR añade su propio pequeño módulo de PAM, `pam_osyr_home.so`, escrito en C en {{file:package/osyr-pam-home/src/pam_osyr_home.c}}. No contiene criptografía: solo guarda la contraseña un momento y ejecuta `osyr-homekey`.

| Paso de PAM | Línea | Qué pasa |
| --- | --- | --- |
| `auth` | `pam_osyr_home.so stash` | tras aceptarse la contraseña, se guarda una copia en memoria (`pam_sm_authenticate`) |
| `account` | `pam_osyr_home.so check` | `osyr-homekey check`: ¿está el archivo de clave y es válido? Un archivo de clave que falta, está dañado o es demasiado débil deja pasar igualmente el inicio de sesión: la sesión se abre entonces bloqueada y lo dice |
| `session` | `pam_osyr_home.so open` | `osyr-homekey open` recibe la contraseña por su entrada estándar; la copia se borra |
| fin de sesión | (la misma línea) | `osyr-homekey close`: si era la última sesión de la persona, termina sus programas y quita la clave ([[people-and-homes#sweep]]) |

`cmd_open` en `homekey.py` vuelve a comprobar la cuenta (no bloqueada ni caducada en `/etc/shadow`), abre el sello de la clave con la contraseña, comprueba que el identificador de la clave sea el del archivo de clave **y** el que nombra la política de la propia carpeta personal (`give_key`), y solo entonces se la da al kernel. La secuencia completa, paso a paso, es el recorrido [[when-you-log-in]].

Si la carpeta personal no se puede abrir (falta el archivo de clave, no coincide), el inicio de sesión tiene éxito igualmente, pero el módulo pone `OSYR_HOME_LOCKED=1` en el entorno de la sesión. `osyr-session` muestra entonces «your home could not be opened» («no se pudo abrir tu carpeta personal») y ofrece cerrar la sesión, y nunca ejecuta nada de la carpeta personal bloqueada ([[login-and-session]]).

:::why
La carpeta personal se abre en el paso `session`, no en `auth`, de modo que solo se abre para un inicio de sesión que PAM aceptó del todo: las comprobaciones de la cuenta (`account`) van primero. Hacerlo en ese orden significa que nada hay que reparar después. Y el propio módulo se queda pequeño y libre de criptografía; todo el código delicado está en un solo ayudante de Python con pruebas nativas.
:::

### Volver a bloquear las carpetas personales {#sweep}

`close` se ejecuta cuando termina una sesión, llamado por el módulo de PAM dentro del programa de inicio de sesión que
está terminando, y bloquea la carpeta personal en ese mismo momento, salvo que la persona tenga otra sesión abierta.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.live_sessions}} lo decide a partir de los archivos
de logind en `/run/systemd/sessions`. Tres tipos de sesión no cuentan:

- una que logind ya marca como «closing» (cerrándose);
- la sesión del gestor de servicios propio de la persona (`systemd --user`; las clases de `NOT_THE_PERSON`), que sigue
  «active» unos 10 segundos después del último cierre de sesión;
- para `close`, la propia sesión que se está cerrando. El archivo de logind aún dice «active» hasta que termina el
  programa de inicio de sesión, así que `close` la reconoce por su líder: el proceso que llamó al ayudante.

Cualquier otra clase de sesión, incluida una desconocida, mantiene la carpeta abierta. Hasta la v0.74.0 las dos últimas
sí contaban, así que `close` dejaba la carpeta abierta, y solo la bloqueaba el barrido del minuto siguiente.

Como segunda línea de defensa, `osyr-homekey sweep` quita la clave de toda persona que **no** tiene sesión en logind. Se
ejecuta cada minuto ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-homekey-sweep.timer}}), y `osyr-getty` lo
ejecuta cada vez que aparece la pantalla de entrada.

Antes de quitar una clave se terminan los programas que le quedan a la persona, porque el kernel no puede olvidar del todo
una clave mientras haya archivos abiertos con ella.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.kill_uid}} lo hace en dos pasos (novedad de la
v0.75.0): primero SIGTERM, la señal que pide a un programa que termine, y después, tras 5 segundos como máximo
(`KILL_GRACE`, un solo límite para toda la ejecución, sean cuantas sean las personas que bloquee un barrido), SIGKILL
para lo que quede. Continúa en cuanto todos han terminado. Si la persona vuelve a entrar durante esa espera, `close` y
`sweep` no matan nada más y dejan la carpeta abierta. Cuando la clave sigue en uso después de eso, `lock_key` espera 2
segundos y lo intenta una vez más, esta vez con SIGKILL directamente; si también falla, la respuesta es `BUSY`, y el
siguiente barrido lo vuelve a intentar.

:::why
`close` no pide a logind que termine las sesiones de la persona (`loginctl terminate-user`): el ayudante y el programa de
inicio de sesión se ejecutan dentro de la sesión que se cierra, y systemd los terminaba con ella antes de que la clave se
quitara. Solo las órdenes `lock` y `reset`, que se ejecutan desde fuera, preguntan antes a logind, y le dan como máximo 10
segundos (`LOGINCTL_WAIT`).
:::

En cada arranque, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-linger-clear.service}} quita cualquier ajuste «linger» de una persona (el linger mantendría sus programas en marcha tras cerrar la sesión, y por tanto su carpeta personal abierta).

## Contraseñas {#passwords}

La contraseña de una persona es ahora también la clave de sus archivos. Por eso solo puede cambiar mediante `osyr-homekey`, que mantiene a la par el archivo de clave y la cuenta:

- `passwd` es el pequeño programa propio de OSYR ({{file:board/osyr/rootfs-overlay/usr/bin/passwd}}), no el setuid habitual. Llama a `sudo osyr-homekey passwd`; la regla de {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-homekey}} deja que cada persona ejecute exactamente eso sin contraseña (y `recovery` y `status`, también solo para sí misma), y el ayudante comprueba por sí mismo la contraseña vieja.
- Las pilas de PAM deniegan cualquier otra forma de cambiar la contraseña de una persona (`pam_deny.so` para los miembros de `osyr-people`).
- `change_password` añade primero el protector nuevo, luego ejecuta `chpasswd`, luego quita el protector viejo. Un fallo entre dos pasos cualesquiera deja una contraseña que aún abre la carpeta personal; el inicio de sesión siguiente lo ordena (`heal`).
- Las contraseñas viejas incorrectas se cuentan por persona y por orden (`tries_allowed`): 5 en 15 minutos, luego un intento por minuto (`TRIES_FREE`, `TRIES_WINDOW`, `TRIES_SLOW_EVERY` en `multiuser.py`).

### El primer inicio de sesión después de que un administrador eligiera la contraseña {#must-change}

Cuando un administrador elige la contraseña de una persona, el archivo de clave lleva `must_change`: para una persona añadida con `osyr people add`, y después de un restablecimiento con `osyr people password` (`cmd_reset` crea la carpeta personal nueva con `must_change=True`). El administrador ha visto entonces tanto la contraseña como la frase de recuperación, así que en el inicio de sesión siguiente la persona recibe las dos suyas propias, antes de que arranque el escritorio (`forced_change_main` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}}; en una consola de texto, los mismos pasos, mira [[login-and-session]]). `cmd_passwd` en `homekey.py`, mientras `must_change` está fijado:

1. rechaza la misma contraseña otra vez (`SAME_PASSWORD`, comparada con `hmac.compare_digest`; no cambia nada);
2. crea un secreto de recuperación nuevo (`new_phrase_secret`) y lo sella **antes** de escribir nada;
3. llama a `change_password` con ese secreto: su última escritura del archivo de clave quita el protector de contraseña viejo, pone el protector de recuperación nuevo en lugar del viejo **y** borra `must_change`, todo en una sola escritura atómica. Así nunca hay una marca borrada con la frase del administrador aún vigente;
4. da la frase nueva una vez: por el descriptor de archivo 3 o, mediante `sudo` (que cierra el descriptor 3), como `"phrase"` en su respuesta JSON.

Quien llama muestra entonces la frase y pide dos grupos de vuelta (`own_phrase_step` en `people.py`, con `show_new_phrase`: hasta cinco rondas). Antes de llamar al ayudante, quien llama escribe un archivo de recordatorio en la carpeta personal de la propia persona, `~/.local/state/osyr/phrase-due` (`PHRASE_DUE`, `mark_phrase_due`), y solo lo quita cuando la frase se ha vuelto a escribir (`phrase_done`). Si la frase nunca se vio (un corte de luz, Ctrl+D), el inicio de sesión siguiente encuentra el recordatorio y crea otra con `osyr-homekey recovery` (`phrase_due_main` en `login.py`); esto nunca termina la sesión. El recordatorio es solo un recordatorio, no un bloqueo: la frase del administrador ya dejó de funcionar en el paso 3. Lo que cambia son los protectores que envuelven la clave de la carpeta personal, no la clave en sí (mira [[people-and-homes#limits]]).

El mismo primer cambio puede ocurrir también en `passwd` (pregunta a `osyr-homekey status` si `must_change` está fijado, `first_change`; solo cuenta la fila de quien llama, porque el `status` de un administrador lista a todos) y en `osyr-firstboot` ([[install-and-first-start]]). La primera persona del instalador eligió su propia contraseña, así que no se le pide otra vez.

## Recuperación {#recovery}

- **Contraseña olvidada, con la frase a mano.** La última opción de la pantalla de entrada, «Forgot your password?» («¿Has olvidado la contraseña?»), termina la pantalla y `osyr-getty` ejecuta una consola de texto (`recover_console` en `login.py`). Pide el nombre, la frase y una contraseña nueva, y `osyr-homekey recover` (`cmd_recover`) abre el sello de la clave con la frase y cambia la contraseña como arriba, pero conserva `must_change` como estaba (`clear=False`): la frase usada puede ser la que vio un administrador, así que el cambio del primer inicio de sesión sigue llegando. Su servicio de PAM, {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, es estrecho a propósito: no autentica a nadie y solo pregunta si la cuenta puede recuperarse. Mira [[when-you-forget-your-password]].
- **Una frase nueva.** `osyr people recovery` pide tu contraseña y sustituye tu protector de recuperación (`cmd_recovery`): la frase vieja deja de funcionar. Una vez que se ha vuelto a escribir, también quita un recordatorio `phrase-due`.
- **Ni contraseña ni frase.** Un administrador ejecuta `osyr people password NAME`. `cmd_reset` mueve la carpeta personal vieja **y su archivo de clave juntos** a `/home/.osyr-removed/<nombre>-<fecha>-<hora>` (aún se puede abrir si aparece la frase) y crea una carpeta personal nueva y vacía. No hay una copia de administrador de la clave de nadie: eso anularía el propósito.

`osyr people remove` pregunta cada vez si conservar la carpeta personal: las carpetas conservadas van a la misma carpeta `/home/.osyr-removed/` con su archivo de clave al lado (`_remove_files` en `people.py`).

## Las dos ranuras del sistema conocen a las mismas personas {#both-slots}

OSYR tiene dos ranuras del sistema, A y B ([[boot-and-slots]]). Las cuentas (`/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/subuid`, `/etc/subgid`) viven dentro de cada ranura, pero las carpetas personales y los archivos de clave se comparten. Si se añadiera una persona en A y luego el ordenador arrancara B, B no la conocería, o aún aceptaría una contraseña vieja.

Por eso todo cambio de cuenta se **anota antes de hacerse** (`accounts_changing` en `people.py`, una nota en `/home/.osyr-accounts/pending`), y luego se lleva a la otra ranura (`accounts_carry`). Si se va la luz entre medias, el arranque siguiente encuentra la nota: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} ejecuta `osyr update image accounts` antes de cualquier inicio de sesión y fusiona las cuentas (`merge_accounts` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py}}). Las reglas de la fusión (quién conserva la administración cuando cambiaron ambos lados, qué contraseña gana) son largas y precisas; están en `docs/MULTIUSER-PLAN.md`, sección 2.3.5, y en [[updates]].

## Qué protege esto y qué no {#limits}

Los archivos de una persona están a salvo de cualquiera que tenga el ordenador mientras esa persona **no ha iniciado sesión**, con o sin la frase de arranque. **No** están a salvo de un administrador mientras la persona ha iniciado sesión (root puede leer una carpeta personal abierta), ni de un administrador que cambie el sistema para capturar la contraseña en el inicio de sesión siguiente. La suspensión mantiene las claves en memoria. Hasta que una persona añadida o restablecida por un administrador ha iniciado sesión una vez, la contraseña y la frase que vio el administrador siguen abriendo esa carpeta personal. El primer cambio sustituye la contraseña y la frase que desenvuelven la clave de la carpeta personal, no la clave en sí: un administrador que copió el archivo de clave (o la clave desenvuelta: conocía la contraseña y es root) antes de ese primer inicio de sesión aún puede abrir la carpeta personal después, sin cambiar el sistema. Una clave nueva en el primer cambio es trabajo planeado (`docs/MULTIUSER-PLAN.md`, 3.3). Un inicio de sesión por SSH no tiene paso de carpeta personal (`/etc/pam.d/sshd` no tiene `pam_osyr_home.so`), así que ni abre la carpeta personal ni pide el cambio del primer inicio de sesión. La lista completa y sincera está en `docs/SECURITY.md`, capa 16.

## Dónde mirar después

- La pantalla de entrada y la sesión: [[login-and-session]].
- Las comprobaciones que `osyr security status` hace en las carpetas personales (política, protector de recuperación, sin linger): [[security-hardening]].
- Las pruebas: `tests/people_cases.py`, `tests/homekey_cases.py`, `tests/pamhome_cases.py`, `tests/multiuser_cases.py` ([[tests-and-bench]]).
