---
id: install-and-first-start
title: Instalar en el disco y el primer arranque
short: Instalar y primer arranque
summary: osyr-install borra un disco y prepara las dos ranuras del sistema y una /home cifrada; osyr-firstboot pregunta después, en el primer arranque, el idioma, el teclado, la zona horaria, la contraseña, la red y el asistente.
commit: be28ecde
---

## Por qué existe esta pieza {#why}

OSYR se entrega como una sola imagen que escribes en una memoria USB y arrancas. Eso basta para probarlo, pero una memoria USB es lenta, fácil de perder y tiene una persona fija con una contraseña que todo el mundo conoce. Para usar OSYR cada día tiene que estar en el disco del propio ordenador, con sus propias cuentas y con los archivos de la persona cifrados. Dos programas lo hacen:

- **`osyr-install`** se ejecuta una vez, desde la memoria USB. Borra un disco del ordenador y copia allí el sistema.
- **`osyr-firstboot`** son las preguntas del primer arranque. Se ejecuta la primera vez que cada persona inicia sesión.

El resto de este capítulo los sigue, y luego los pequeños archivos que los acompañan: la comprobación de la [[glossary#factory-password|contraseña de fábrica]], los archivos de shell de cada persona (`skel`) y unos pocos valores predeterminados en `/etc`.

## La contraseña de fábrica {#factory}

La imagen se entrega con una contraseña conocida: la cuenta `osyr` y la cuenta `root` tienen ambas la contraseña `osyr` (`FACTORY` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}; se fija en {{file:board/osyr/users.txt}} y en el [[glossary#defconfig|defconfig]], mira [[build-and-image]]). Una contraseña conocida es un agujero, así que tres sitios vigilan si sigue vigente: las preguntas del primer arranque, el instalador y `osyr sys status`. Todos usan `factorypw.py`, que contiene tres cosas:

1. **La comprobación.** `still_factory()` lee `/etc/shadow` (así que debe ser root) y comprueba el hash de cada cuenta de `ACCOUNTS` contra la palabra `osyr`. Python 3.13 no tiene módulo `crypt`, así que `matches()` llama a la biblioteca de C `libcrypt`, la que usa la propia [[glossary#pam|PAM]], mediante `ctypes`. Responde verdadero, falso o `None` cuando no puede saberlo.
2. **La regla para una contraseña nueva.** `refusal(password, user)` devuelve `None` si la contraseña se acepta, o una frase sencilla. `refusal_code()` da también un código (`CODES`: `LENGTH`, `FACTORY`, `NAME`, `KEYBOARD`, `REPEATED`, `COMMON`). El mínimo es `MIN_LEN = 12` caracteres; se rechazan la palabra de fábrica, el propio nombre del usuario, las filas del teclado, uno o dos caracteres repetidos y una lista de contraseñas comunes en los siete idiomas. El comentario dice que no es un medidor de fortaleza: cierra las puertas que están abiertas para cualquiera. Una prueba comprueba que `MIN_LEN` sea igual a `PASSWORD_MIN_LEN` en `multiuser.py`, porque la contraseña de una persona también cierra sus archivos.
3. **La marca.** `update_flag()` escribe `/run/osyr/factory-password` con los *nombres* de las cuentas que aún tienen la contraseña de fábrica (nunca un secreto), y un segundo archivo vacío, `/run/osyr/factory-checked`, que significa «la comprobación se hizo». `warning()` lee la marca para `osyr sys status`; los usuarios normales no pueden leer el archivo shadow, pero sí la marca.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-factory-check}} llama a `update_flag()`. Lo arranca como root {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.service}} en cada arranque, y de nuevo {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.path}} siempre que `/etc/shadow` cambia (`PathChanged`: `passwd` y `chpasswd` sustituyen ese archivo, así que el aviso desaparece en cuanto se cambia la contraseña).

## El instalador: osyr-install {#install}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-install}} es un programa de Python que se ejecuta como root desde la memoria USB (`sudo osyr-install`). **Borra el disco entero que se le da**, así que la mayor parte de su código trata de ser cuidadoso.

### Qué rechaza {#refuses}

- Si `/etc/osyr/install.conf` ya existe, es un sistema instalado, y se detiene.
- Si `root` aún tiene la contraseña de fábrica (`factory_problem()`), se detiene, porque el sistema, incluida la cuenta de root, se copia al disco. Le dice a la persona que ejecute `osyr-firstboot --force` o `sudo usermod -L root`.
- Si falta una herramienta necesaria (`sfdisk`, `mkfs.vfat`, `mkfs.ext4`, `cryptsetup`...) o los archivos de [[glossary#grub|GRUB]] del disco no están en `/usr/lib/osyr/boot`.
- El disco de origen, un disco de solo lectura o uno de menos de 24 GB (`MIN_DISK`) lo marca como inutilizable `disks()` y no se puede elegir. `needed_space()` rechaza además un disco donde el sistema no cabe en una ranura o donde quedarían menos de 2 GiB para archivos.
- No se borra nada salvo que la persona escriba otra vez el nombre del disco (`--confirm` en los scripts).

### Las preguntas {#questions}

Lo que se escribió o se pegó antes de una pregunta corriente se descarta, no se toma como respuesta (`yesno.typed`). En orden: qué disco; un resumen de lo que hay en él y de la disposición nueva; el nombre del disco para confirmar; **¿cifrar `/home`?** (sí, por omisión); si es que sí, la **frase de arranque** (`passphrase_problem()`: al menos `MIN_PASSPHRASE = 12` caracteres, no los mismos pocos caracteres una y otra vez, nada hecho sobre todo de «osyr», un nombre de usuario, palabras de contraseñas comunes, filas del teclado o cuentas; cuenta la longitud, no las clases de caracteres); el nombre de usuario y la contraseña de la **primera persona**; y, si está cifrado, la **clave de recuperación**. La persona tiene que volver a escribir un grupo de la clave, elegido al azar (`show_recovery_key()`), antes de que se borre nada. Con `--passphrase-file` la clave se escribe en cambio en un archivo nuevo (`--recovery-key-file`, modo 0600). La frase es para el hogar: se pide en cada arranque, y cada persona sigue teniendo su propia contraseña.

### Qué construye {#layout}

`partition()` escribe esta disposición con `sfdisk`, con una firma de disco aleatoria (así una memoria USB y un disco instalado nunca comparten una):

| Partición | Tamaño | Contenido |
| --- | --- | --- |
| 1 | 256 MiB (`ESP_MIB`) | FAT32 `OSYR_EFI`: el GRUB de UEFI, `grub.cfg` y el estado de las ranuras ([[boot-and-slots]]) |
| 2 | una octava parte del disco, de 8 a 16 GiB (`slot_size()`) | raíz A, ext4, etiqueta `osyr-a` |
| 3 | lo mismo | raíz B, ext4, etiqueta `osyr-b`, vacía hasta la primera actualización |
| 4 | el resto | `/home`, etiqueta `osyr-home` |

### Los pasos de `install()` {#steps}

1. **Liberar el disco** (`free_disk()`: desmontar, cerrar, apagar el intercambio) y detenerse si algo sigue en uso, antes de tocar la tabla. Desde este punto `ERASED` es verdadero, de modo que un mensaje de fallo puede decir que el disco ya no arranca.
2. **Particionar** y crear los sistemas de archivos.
3. **Cifrar `/home`** si se pidió: `luks_format()` ejecuta `cryptsetup luksFormat` con las opciones de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} (mira más abajo), la frase en la ranura de clave 0 y la [[glossary#recovery-key|clave de recuperación]] en la ranura 1, ambas por una tubería, nunca por una línea de órdenes ni un archivo. El volumen de la carpeta personal se hace luego con `mkfs.ext4 -O encrypt`, para que la carpeta de cada persona pueda recibir más adelante su propia clave ([[people-and-homes]]).
4. **Montar** la raíz nueva, el sistema en marcha (un [[glossary#bind-mount|montaje enlazado (bind mount)]] ve la raíz sin lo que está montado encima), la [[glossary#esp|ESP]] y la carpeta personal. Después, ese montaje enlazado del sistema en marcha se hace privado (`mount --make-private`), para que lo que se monte encima a continuación no tape también el sistema en marcha.
5. **Ocultar lo que la copia grande no debe llevarse.** Algunas carpetas de ese montaje se cubren con `tmpfs` vacíos (sistemas de archivos en memoria):
   - lo que es solo de este arranque: `/tmp`, `/var/tmp` (donde los servicios tienen sus carpetas temporales privadas) y
     el journal (`VOLATILE_PLACES`). Llegan como carpetas vacías, `/tmp` y `/var/tmp` abiertas a todos como siempre
     (`temp_dirs()`). Copiarlas fallaría: la carpeta de un servicio desaparece cuando se detiene, y journald renombra y
     borra sus archivos;
   - el estado que los servicios en marcha reescriben (`LIVE_STATE`: wifi, Bluetooth, crontabs, la caché del modelo y
     `/var/lib/osyr`), que se copia aparte después;
   - si está cifrado, los lugares privados de `privstate.PLACES` (wifi, Bluetooth, crontabs, journal, caché del modelo),
     que van al volumen cifrado y nunca al disco en claro ([[boot-and-slots#privstate]]). Antes,
     `make_private_places()` crea los que ningún servicio ha creado todavía, para que queden todos ocultos; un enlace o
     un archivo en su camino detiene la instalación.
6. **Copiar el sistema** con `cp -a`, con un porcentaje. La `/home` de la memoria USB no se copia. Luego se quitan las
   máscaras y `copy_live()` copia las carpetas de estado una a una; si está cifrado, `privstate.fill()` pone las privadas
   en `/home/.osyr-state`. Así se conservan las redes wifi de la memoria USB. En los dos casos, una carpeta en la que un
   archivo desapareció o fue sustituido durante la copia se copia otra vez, con `VANISH_TRIES` intentos en total como mucho (3, en
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}). Los prompts guardados del modelo no se
   copian: su carpeta llega vacía. Cualquier otro error de copia detiene la instalación.
7. **Crear la primera persona** dentro del sistema nuevo (`first_person()`, con `chroot`): quita la cuenta `osyr` de la memoria USB, crea la carpeta de estado y llama a `people.create_account()` con `admin=True`. Eso crea la cuenta, la carpeta personal cifrada y la [[glossary#recovery-phrase|frase de recuperación]]. La persona escribió esta contraseña ella misma, así que el `must_change` del archivo de clave sigue apagado (a diferencia de `osyr people add`). La persona es administradora ([[people-and-homes]]).
   Después, **llevar las respuestas del primer arranque del pendrive** (`carry_first_start()`, mira [[install-and-first-start#carry|más abajo]]), si el primer arranque del pendrive terminó.
8. **Configurar la raíz** (`configure_root()`): `/etc/crypttab`, una línea en `/etc/fstab` y `/etc/osyr/install.conf` (mira más abajo).
9. **Instalar GRUB** (`install_grub()`): los primeros 440 bytes de `boot.img` en el primer sector (la tabla de particiones no se toca), el núcleo de BIOS en el hueco anterior a la partición 1, `BOOTX64.EFI` en la ESP, y el `grub.cfg` y el `grubenv` hechos por `slots.grub_cfg()` y `slots.grubenv("a")` ([[boot-and-slots]]).
10. **Sincronizar y limpiar.** Todo lo montado se desmonta de nuevo en `finally`. Durante la copia, el bloqueo de pantalla se pausa (`/run/osyr/no-idle`), porque la pantalla se quedó una vez en negro al final de una copia larga.

Después la persona ve la frase de recuperación y vuelve a escribir dos grupos (`check_phrase()`, hasta cinco rondas). Con `--user-phrase-file` la frase se escribe en cambio en un archivo nuevo.

Los archivos que escribe en la raíz nueva:

| Archivo | Contenido |
| --- | --- |
| `/etc/crypttab` | `home UUID=... none luks,tries=0`: systemd pide la frase en la consola al arrancar, y otra vez si se escribe mal (root está bloqueado, así que el modo de emergencia no ayudaría). No hay `discard`, que le diría a cualquiera que tenga el disco qué bloques están vacíos. |
| `/etc/fstab` | `/dev/mapper/home` (o el UUID sin más) en `/home`, ext4, `defaults,nosuid,nodev` |
| `/etc/osyr/install.conf` | `DATE`, `DISK_ID` (la firma), `SLOT=a`, `MODEL`, `ENCRYPTED=yes\|no`, `ADMINS=<nombre>`. Modo 0644: nombres y un id, ningún secreto. Muchos programas lo leen para saber que «este es un disco instalado». |

Nadie inicia sesión automáticamente en un disco: la pantalla de entrada lo pide ([[login-and-session]]).

### Las respuestas del pendrive van con la primera persona: carry.py {#carry}

La carpeta personal del pendrive no se copia, pero lo que preguntó su primer arranque no debería preguntarse dos veces.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/carry.py}} tiene una lista explícita, y solo esa lista se lleva:

| Respuesta | Archivo en la carpeta personal |
| --- | --- |
| idioma | `~/.config/osyr/lang` |
| teclado | `~/.config/sway/config.d/10-osyr-keyboard.conf` |
| aspecto | `~/.config/osyr/theme.conf` (y el archivo de sway hecho a partir de él), y `~/.config/osyr/welcome.conf`, la pantalla de inicio del chat ([[desktop#welcome]]) |
| asistente | `~/.config/osyr/ai.json`: los proveedores, **con sus claves de API**, el activo y el segundo, la temperatura |

Las respuestas de la máquina (su idioma, zona horaria, teclado de la consola, wifi) ya están en la copia del sistema.
Nada más de la carpeta del pendrive va: ni los chats, ni las notas, ni el correo, ni los datos del navegador.

El instalador trata la carpeta del pendrive como datos que su cuenta pudo preparar. `carry.read_file()` abre cada
archivo desde la carpeta hacia abajo, un nombre cada vez, sin seguir ningún enlace, y solo acepta un archivo normal por
debajo de un tamaño máximo; luego cada archivo se analiza (un idioma y un teclado de las propias listas del primer
arranque, los nombres propios del aspecto, `ai.json` campo a campo, con direcciones `http(s)` y claves sin caracteres
de control). Lo que se escribe se hace con los valores que pasaron, nunca con los bytes leídos; cualquier error en
`ai.json` deja atrás el archivo entero.

Todo lo que `osyr ai` pudo escribir pasa y todo lo que no pudo escribir se rechaza; un enlace duro también se rechaza.
Ningún error ahí puede parar la instalación, ni siquiera un archivo anidado demasiado hondo para el analizador de JSON.

Un proveedor al que se enviarían las conversaciones (el activo o el segundo), o uno marcado como inseguro, no se usa en
el disco sin el sí de la persona. Antes de borrar nada, el instalador muestra cada uno con la frase que muestra
`osyr ai use` («Your conversations will be sent to ...», y «sin comprobar el certificado del servidor» si es inseguro) y
pregunta una vez; Intro es sí. Con un no, o en una instalación por guion (`--user`), los proveedores se llevan pero el
disco empieza con el modelo local: `active` es `local`, `second` es `off` y no va ninguna marca `insecure`. La línea que
dice lo que se llevó nombra el proveedor en uso y su servidor.

Escribir necesita la carpeta nueva abierta: está cifrada con la clave propia de la persona ([[people-and-homes]]). El
instalador comprueba que la carpeta tiene su política de cifrado, ejecuta `osyr-homekey open` con la contraseña de la
persona por la entrada estándar (como hace el módulo PAM del inicio de sesión), escribe cada archivo 0600 (las carpetas
nuevas 0700) a nombre de la persona mediante un archivo temporal que se renombra en su sitio, y después quita la clave
él mismo a través del núcleo, pase lo que pase alrededor de `open` (un tiempo agotado, Ctrl+C, un error). Nunca usa
`close` ni `lock` del ayudante: terminan todos los procesos del uid de la persona. Tres cosas mantienen la sesión del
propio pendrive fuera de la carpeta nueva mientras su clave está cargada: todo montaje del destino vive bajo la carpeta
del instalador `/run/osyr-install`, de root y 0700 sea cual sea la umask (una carpeta que quede ahí y no sea de root
para la instalación antes de tocar el disco); la primera persona nunca recibe el uid de la cuenta del pendrive
(`first_person()` lo apunta como dado antes de quitar la cuenta, así que recibe el siguiente); y `osyr-homekey create`
da la carpeta a la persona solo cuando su clave ya no está. Si al final falla un desmontaje o quitar la clave, el
instalador lo dice y pide apagar el ordenador antes de dejarlo.

Cuando el primer arranque del pendrive terminó, el instalador también escribe la marca de la máquina
`/var/lib/osyr/machine-setup-done`, y el `firstboot-done` de la persona cuando se llevó todo lo respondido. Dice en una
línea lo que llevó. Si algo no se pudo llevar, dice qué y por qué, la instalación sigue y el primer arranque en el disco
vuelve a preguntar. Si el primer arranque del pendrive nunca terminó, no se lleva nada.

### Los parámetros de cifrado: diskcrypt.py {#diskcrypt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} tiene 33 líneas y solo contiene los parámetros, para que ningún valor predeterminado de un `cryptsetup` más nuevo pueda cambiarlos en silencio: LUKS2, el cifrado `aes-xts-plain64` con una clave de 512 bits (XTS la divide, así que AES-256 para los datos) y la derivación de clave `argon2id`. Su memoria y su tiempo se dejan a `cryptsetup` (`PBKDF_MEMORY_KIB = None`), que mide el ordenador y limita la memoria según su RAM, de modo que un ordenador de 4 GB de 2014 aún pueda abrir el disco, en unos 2 segundos. `format_options()` y `pbkdf_options()` dan las opciones de la línea de órdenes; `osyr-install` y `osyr security status` las usan ambos.

:::note
Las particiones raíz no están cifradas: OSYR arranca sin initramfs, así que el kernel debe leer la raíz por sí mismo ([[boot-and-slots]]). Solo `/home` está cifrada, y el estado personal del sistema se traslada allí.
:::

## El primer arranque: osyr-firstboot {#firstboot}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-firstboot}} lo arranca `osyr-console`, la ventana del primer espacio de trabajo, antes del asistente ([[desktop]]). No hace nada si existe el archivo de marca de la persona `~/.local/state/osyr/firstboot-done`, salvo que se ejecute con `--force`. Escribe ese archivo cuando termina bien; el instalador también lo escribe, para la primera persona, cuando llevó todas las respuestas del primer arranque del pendrive ([[install-and-first-start#carry|arriba]]), así que a esa persona no se le vuelve a preguntar nada.

Cada pregunta solo la contestan las teclas pulsadas después de ella (`ask` en el programa, mediante `yesno.typed`; v0.76.0). El
«Press Enter» del primer aviso se vuelve a pedir mientras sigan llegando teclas, y una pregunta «[Y/n]» cuenta entonces como no.

Funciona en uno de dos **modos**, según `mode()`:

- **memoria USB**: sin `install.conf`, o una cuenta que no está en `osyr-people`. Una pasada, con los pasos antiguos.
- **persona**: un disco instalado. Hay pasos *personales* para cada persona, y pasos *de la máquina* solo para un administrador cuando la máquina no se ha configurado (la marca de root `/var/lib/osyr/machine-setup-done`).

| Modo | Pasos, en orden |
| --- | --- |
| memoria USB | idioma, teclado, zona horaria, contraseña, red, asistente |
| persona | contraseña (solo si un administrador la eligió por ella), idioma (el suyo), teclado, aspecto, su propio asistente; luego, para un administrador en una máquina aún sin configurar: idioma (el de la máquina), zona horaria, red, asistente |

Cada paso es una función. Lo que hacen:

- **Antes de empezar:** un aviso de que OSYR está en desarrollo, puede cometer errores y de que no debes darle datos delicados. El chat lo vuelve a enseñar una sola vez y solo a una persona sin rastro de este paso (sin la marca `firstboot-done`, por ejemplo un chat abierto antes de que corriera el primer inicio), y luego lo recuerda (`welcome.disclaimer_due()`, [[desktop#welcome]]).
- **Idioma** (memoria USB, máquina): escribe `/etc/locale.conf` mediante `sudo`. El idioma propio de una persona va a `~/.config/osyr/lang` (`LANG=xx_YY`), que lee `osyr-session`. Los siete idiomas están en `LANGUAGES`.
- **Teclado:** escribe `~/.config/sway/config.d/10-osyr-keyboard.conf` y se lo dice a sway; en la memoria USB escribe además `/etc/vconsole.conf`.
- **Zona horaria:** una de doce zonas o un nombre escrito; enlaza `/etc/localtime` con `sudo`.
- **Contraseña** (`set_password`, memoria USB): **no se puede omitir**. Pide una contraseña nueva que pase `factorypw.refusal()`, la fija con `chpasswd` (mediante `sudo -S`, la contraseña por la entrada estándar) y después **bloquea root** (`usermod -L root`). Si termina sin eso, no se escribe la marca y la pregunta vuelve en el arranque siguiente. Ctrl+D sale; Ctrl+C vuelve a preguntar.
- **Contraseña** (`personal_password`, persona): solo cuando un administrador creó la primera contraseña de esta persona (`must_change_pending()` mediante `osyr-homekey status`). Ejecuta `osyr-homekey passwd` con la contraseña vieja y la nueva por la entrada estándar, porque la contraseña también cierra los archivos de la persona y su clave debe volver a envolverse ([[people-and-homes]]). Nunca `chpasswd`. La misma contraseña otra vez se rechaza (`SAME_PASSWORD`). El ayudante también sustituye la frase de recuperación que vio el administrador, y el paso muestra la nueva de la propia persona y pide dos grupos de vuelta (`people.own_phrase_step`; mira [[people-and-homes#must-change]]). Cuando no toca cambiar la contraseña pero aún se debe una frase (el recordatorio `phrase-due` de un primer inicio de sesión interrumpido), `owed_phrase_step` pide la contraseña y crea una frase nueva; si se deja vacío, vuelve más tarde y nunca bloquea el primer arranque. Se pide una vez por inicio de sesión: `osyr-session` la pide antes del escritorio y exporta `OSYR_MUST_CHANGE=done`, que este paso hereda, así que una frase omitida allí espera al siguiente inicio de sesión.
- **Red:** muestra las redes wifi (`osyr net wifi scan`), pide una y se conecta. La contraseña va con `--password-stdin`.
- **Aspecto:** oscuro, claro o clásico, con `osyr ui theme`.
- **Asistente:** `osyr ai advise --measure` mide la velocidad del modelo local y muestra dónde debería funcionar ([[model-server]]). No cambia nada salvo que la persona lo pida (`osyr ai pair`). El paso del asistente propio de una persona solo ofrece conectar un modelo suyo; su clave se queda en su carpeta personal.

Los secretos nunca van en una línea de órdenes. El programa escribe también una línea en la traza cuando termina (`trace.timed("firstboot")`), diciendo «finished» o qué pasos fallaron, nunca lo que se escribió ([[diagnostics]]). Un paso que falla no repite todo el primer arranque: imprime cómo volver a ejecutarlo, y los dos pasos de contraseña son los únicos que sí vuelven.

## Los archivos de shell: skel {#skel}

La carpeta personal de cada persona empieza con dos archivos, `.bashrc` y `.bash_profile`, de una sola fuente: {{dir:board/osyr/rootfs-overlay/usr/share/osyr/skel/}}. `post-build.sh` los instala en `/etc/skel`, que `osyr-homekey create` copia en cada carpeta personal cifrada nueva, y en `/home/osyr` para la memoria USB ([[build-and-image#postbuild]]).

- `.bash_profile` lee `.bashrc`, y si no hay ninguna sesión gráfica en marcha y el terminal es `/dev/tty1`, ejecuta `exec /usr/bin/osyr-session`. Así es como un inicio de sesión en la primera consola se convierte en un escritorio ([[when-you-log-in]]).
- `.bashrc` fija un prompt con colores y dos alias, `ls` con colores y `chat` para `osyr-chat`, solo en shells interactivos, y carga la compleción con Tab de la orden `osyr` ([[osyr-cli#completion]]) y Ctrl+Z / Ctrl+Y para deshacer y rehacer lo que escribes en el prompt ([[desktop]]).

Los archivos de una carpeta personal son de la persona, y root nunca debe escribir allí: un enlace plantado en una carpeta personal podría hacer que root cambiara otra cosa. Por eso las actualizaciones no pueden cambiar estos archivos directamente. En su lugar, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-skel-sync}} se ejecuta **como la persona**, llamado por `osyr-session` en cada inicio de sesión, y llama a `sync()` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/skel.py}}. Sigue la misma regla a tres bandas que el actualizador de código, con tres copias de cada archivo: la entregada ahora (*new*), la entregada copiada la última vez (*base*, guardada en `~/.local/state/osyr/skel-base`) y el archivo de la persona (*current*):

| Caso | Resultado |
| --- | --- |
| el archivo de la persona es igual al nuevo | `current`: nada que hacer |
| el archivo de la persona es igual a la base (nunca cambiado) | `installed`: se escribe el nuevo |
| solo la persona lo cambió | `kept` |
| ambos cambiaron, o la base es desconocida | `conflict`: se conserva el de la persona, y el nuevo se guarda como `<archivo>.osyr-new` |
| la persona lo borró | `kept`: no se repone, mientras el archivo entregado no haya cambiado desde entonces; si ha cambiado, se escribe el nuevo (`installed`) |
| el archivo es un enlace, o algo que no es un archivo | `skipped` (un enlace es un arreglo propio de la persona, por ejemplo una herramienta de dotfiles) |

`osyr-skel-sync` también reconstruye la caché de fuentes de la persona una vez por imagen (`osyr/fontcache.py`), y nunca impide que la sesión arranque.

La carpeta {{dir:board/osyr/rootfs-overlay/home/osyr/}} contiene copias **congeladas** de los mismos dos archivos. Nunca deben editarse ni quitarse: un sistema cuyo actualizador sea más antiguo que `skel/` los vería desaparecer del árbol nuevo y los borraría de la carpeta personal de la persona, y `.bash_profile` es lo que arranca la sesión. `FROZEN` en `skel.py` tiene sus hashes, así que un archivo que sigue siendo uno de ellos cuenta como intacto.

## Valores predeterminados en /etc {#etc}

Tres archivos pequeños con los que trabajan el instalador y el primer arranque:

- {{file:board/osyr/rootfs-overlay/etc/locale.conf}}: `LANG=es_ES.UTF-8`, así que el sistema arranca en español hasta que una persona o un administrador elija otro idioma.
- {{file:board/osyr/rootfs-overlay/etc/vconsole.conf}}: `KEYMAP=es`, el teclado español en las consolas de texto. En la memoria USB el primer arranque lo reescribe; en un disco instalado la elección de teclado de la persona va solo a sway.
- {{file:board/osyr/rootfs-overlay/etc/login.defs}}: lo que leen las herramientas shadow (`useradd` y otras). Aquí: `HOME_MODE 0700` (una carpeta personal nueva está cerrada a los demás), números de usuario y de grupo de 1000 a 59999 (el mismo rango que `FIRST_UID` y `LAST_UID` en `multiuser.py`), hashes de contraseña `SHA512` y los rangos de los números que usan los contenedores sin root (`SUB_UID_*`, `SUB_GID_*`, mira [[the-box]]).

## Lo que esto no hace {#limits}

- No instala en un disco junto a otro sistema: se borra todo el disco elegido.
- Solo `/home` está cifrada. La raíz del sistema instalado es una copia de la imagen pública.
- La frase de arranque pertenece al hogar: quien la conozca puede arrancar el ordenador, pero no abrir la carpeta personal de una persona, que necesita la contraseña de esa persona.
- Una frase olvidada solo puede sustituirse con la clave de recuperación, que OSYR no guarda.
