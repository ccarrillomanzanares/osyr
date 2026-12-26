---
id: everyday-tools
title: "Herramientas de cada día: archivos, copias, dispositivos y rutinas"
short: Herramientas de cada día
summary: El resto de la orden osyr: archivos y búsqueda de documentos, copias de seguridad, la bóveda de contraseñas, archivadores y formularios PDF, red y Bluetooth, discos, impresión, escaneo, la cámara, reuniones, rutinas, horarios, recordatorios, el resumen matinal y la traducción.
commit: 1a440695
---

## Por qué existe esta pieza {#why}

La orden `osyr` ([[osyr-cli]]) tiene un **espacio** para cada cosa que hace una persona. La mayoría de los espacios tienen
capítulo propio; este cubre el resto, agrupado por familias. Comparten unas pocas reglas, y conocerlas hace que cada familia
se lea rápido:

- **Leer es gratis, cambiar pregunta.** Una orden que solo lee responde al instante. Una orden que gasta algo
  (papel y tinta, una grabación, una descarga) o cambia algo importante responde `CONFIRM_REQUIRED` con un token de un solo uso
  que representa exactamente lo que va a ocurrir; el chat repite la orden con `--confirm TOKEN` solo después del sí
  de la persona. [[guards]] y [[assistant]] explican el otro lado de esto.
- **El asistente nunca ve un secreto.** Las contraseñas, las claves de las copias y las [[glossary#recovery-phrase|frases de recuperación]] las escribe la persona en su
  propia terminal. Las órdenes que ejecuta el asistente no tienen terminal, así que esas órdenes responden `USER_ONLY`.
- **Las trazas son recuentos, nunca contenidos.** Cada orden escribe una línea en `tools.log` con sus palabras y su código de resultado,
  y a veces recuentos (páginas, archivos, caracteres). Nunca un nombre de archivo, una palabra buscada ni un pasaje ([[diagnostics]]).
- **Primero en local.** La búsqueda, la traducción, las notas de una reunión y el escaneo se ejecutan en el propio ordenador. Cuando algo
  tiene que descargarse (un modelo de traducción), primero viene un sí.

Las secciones siguientes siguen el orden de la tabla.

| Familia | Órdenes | Archivo principal |
| --- | --- | --- |
| Archivos y búsqueda de documentos | `osyr files ...` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}} |
| Copias de seguridad | `osyr backup` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} |
| Bóveda de contraseñas | `osyr passwords` | {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}} |
| Archivadores y formularios PDF | `osyr files archive`, `osyr pdf` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} |
| Red y Bluetooth | `osyr net`, `osyr bt` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} |
| Discos | `osyr disk` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} |
| Impresión, escaneo, cámara | `osyr print`, `osyr scan`, `osyr camera` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}} |
| Reuniones | `osyr meeting` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} |
| Trabajo a una hora | `osyr routine`, `osyr schedule`, `osyr remind`, `osyr brief` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}} y otros |
| Traducción | `osyr translate` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} |

## Archivos y búsqueda de documentos {#files}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}} es la herramienta de archivos sencilla: `osyr files find PALABRAS [--in CARPETA] [--content]`, `list`, `read [--from N]`
y `undo`. Es **de solo lectura**. Trabaja en la carpeta personal, en los discos montados, en `/tmp` y en `/usr/share/osyr`
(`ALLOWED`), y nunca lee los lugares ocultos que enumera `zones.py` (claves, contraseñas, el estado propio de OSYR), aunque se
lo pidan. También rechaza un archivo que empieza como una clave privada, esté donde esté. Una lectura devuelve unos `CHUNK` (3.000) caracteres cada vez para que un modelo pequeño pueda manejarlos, y lee los PDF
con `pdftotext`. Con un proveedor de modelo remoto, el chat pregunta antes de enviar fuera el contenido de un archivo. `files undo`
devuelve la versión anterior del último archivo que cambió el asistente (el código que hace esos cambios, `edits.py`,
está en [[guards]]).

`osyr files search PALABRAS` encuentra documentos por **lo que dicen**, no solo por el nombre: «el PDF del seguro del verano».
Esto es {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}}, totalmente local. Un solo archivo guarda el índice, `~/.local/share/osyr/docsearch.db` (modo 0600,
dentro de la carpeta propia de OSYR, que el asistente nunca lee y que la caja no muestra, [[the-box]]). Combina dos
búsquedas:

- **palabras**: SQLite FTS5 (un índice de texto completo), con los acentos igualados, de modo que `factura electrica` encuentra `Factura eléctrica`;
- **significado**: un pequeño modelo de [[glossary#embedding|embedding]] multilingüe (`granite-embedding-107m-multilingual`, `DIM` = 384 números por
  pasaje), servido por el `llama-server` propio de la imagen. Un **embedding** es una lista de números que sitúa un texto según
  su significado, de modo que los textos parecidos quedan cerca.

Las dos listas de resultados se unen por posición (**fusión por rango recíproco**, `RRF_K`), con un empujón para un archivo cuya fecha encaje
con un mes, una estación o un año de la pregunta, o cuyo tipo (PDF, hoja de cálculo) nombre la pregunta. Un pasaje debe alcanzar
`SEMANTIC_MIN` (0,55) para contar como «sobre» la pregunta.

Qué se indexa: Documents, Downloads, Desktop y Notes, más las carpetas añadidas con `osyr files index add` y estrictamente
dentro de la carpeta personal. Nunca una carpeta oculta, un enlace, ni un archivo cuyo nombre diga que contiene claves o contraseñas
(`SECRET_NAME`). El texto sale de PDF, ODF, archivos de Office y texto plano, cada uno leído en un **proceso hijo con límites
estrictos** de procesador, reloj y memoria (`extract_isolated`, `EXTRACT_CPU`, `EXTRACT_WALL`, `EXTRACT_MEM`), porque
un archivo es una entrada no fiable. Las imágenes se saltan: la imagen del sistema no tiene programa de OCR.

Indexar es un trabajo en segundo plano. {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.timer}} lanza
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.service}} cinco minutos después de empezar la sesión y luego 15 minutos después de que
termine cada ejecución. El servicio ejecuta `osyr files index run --background` con la prioridad más baja de procesador y de disco (`Nice=19`,
planificación ociosa, `MemoryMax=400M`). La ejecución es educada: se detiene con batería, bajo carga, mientras escribe el modelo del asistente,
dentro de `CHAT_QUIET` (120 s) desde la última línea del chat, durante una llamada o una grabación, y después de `RUN_BUDGET` (20
minutos). La siguiente ejecución sigue donde se quedó, y los archivos sin cambios (por tamaño y fecha) no se vuelven a leer. Otras
subórdenes: `index status|pause|resume|rebuild|forget|folders|add|remove`.

## Copias de seguridad {#backup}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} hace copias **cifradas e incrementales** de toda la carpeta personal en un disco USB o externo (o una
carpeta). Órdenes: `now`, `list`, `files`, `status`, `verify`, `restore`, `forget`, `schedule`, `key show|enter`.

- Todo se sella con AES-256-GCM con claves derivadas de un secreto de 256 bits, que es la **frase de recuperación**.
  La cabecera dice que es solo simétrica. La frase la muestra y la escribe la persona en una terminal (`key show`,
  `key enter`); escribirla en una instalación nueva permite que ese ordenador lea el disco antiguo. Sin terminal ambas responden `USER_ONLY`.
- Los archivos se cortan en trozos (`PIECE`, 4 MB) y los trozos se escriben en paquetes (`PACK`, unos 32 MB). Una instantánea se
  nombra con la fecha y la hora y una etiqueta hexadecimal corta (`SNAP_RE`). La primera copia crea la clave.
- `NEVER` enumera lo que se deja fuera: `.cache`, la papelera, el almacenamiento de la caja (`.local/share/containers`), las
  claves y el estado propios de la copia, los datos de sincronización, el índice de búsqueda y el registro de las ventanas de la última sesión (`osyr ui restore`, [[desktop]]). Los archivos de modelos (`MODEL_EXT`) también se saltan.
- `now`, `verify` y `restore` se ejecutan **en segundo plano** y terminan con un aviso, salvo con `--wait`.
- `restore` pregunta primero y **no borra nada**: devuelve archivos a la carpeta personal (o a otra carpeta con `--to`). Un
  archivo que difiere del de la copia se aparta antes en `~/.local/share/osyr/backup-aside` (`ASIDE`), no se pierde.
- `schedule DISCO --at HH:MM` hace que la copia se repita usando `osyr schedule` (más abajo), y pregunta primero.

## La bóveda de contraseñas {#passwords}

La bóveda ({{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}}) se construye alrededor de una promesa: **el asistente nunca ve una contraseña**. Las piezas:

| Archivo | Función |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/cli.py}} | la orden `osyr passwords` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/vault.py}} | el archivo de la bóveda: `~/.local/share/osyr/passwords/vault.age`, modo 0600, JSON dentro |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/agefile.py}} | el formato de archivo: **age** v1, un destinatario con frase de contraseña (scrypt) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/ossl.py}} | primitivas de cifrado de la libcrypto de OpenSSL mediante `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/daemon.py}} | el proceso propio de la bóveda mientras está desbloqueada |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/prompt.py}} | la ventana pequeña donde la persona confirma con una tecla un autorrelleno |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/sendask.py}} | tras un relleno, la pregunta del chat «¿enviar lo que respondió el navegador al modelo remoto?», en esa misma ventana |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/secure.py}} | entrada solo por terminal, memoria que no se puede volcar |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/kdbx.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/importcsv.py}} | importar y exportar (KeePass `.kdbx`, CSV del navegador); una entrada mala nunca detiene una importación: una entrada sin título ni dirección se llama «no name 1», «no name 2»..., y el resultado cuenta cada tipo (`import_text` en `cli.py`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/onscreen.py}} | dice a las herramientas de capturas si ahora puede haber una contraseña en pantalla |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/pkcs12.py}} | lee el archivo `.p12` / `.pfx` de un certificado personal (OpenSSL mediante `ctypes`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/certhelper.py}} | el ayudante de certificados del navegador, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-cert}} |

La bóveda es un archivo **age** corriente: en cualquier ordenador, `age -d vault.age` con la contraseña maestra la abre, de modo que la
persona nunca queda atrapada en OSYR. `osyr passwords unlock` (escrito en una terminal) la abre y lanza
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault}}, que guarda en memoria solo la clave de archivo de 16 bytes y nada más; cada petición
vuelve a leer el archivo. Se bloquea sola tras `LOCK_MINUTES` (10) sin uso, cuando se bloquea la pantalla, o cuando se le ordena.
Su memoria se marca como no volcable y fija en la RAM (`harden`). Escucha en un socket dentro de una carpeta privada de la
sesión y responde solo a los programas del mismo usuario (`SO_PEERCRED`).

¿Qué órdenes puede ejecutar el asistente? `list` (sitios y nombres de usuario, nunca una contraseña), `generate`, `fill`, `lock`,
`status` y `delete` (con pregunta). Todo lo que muestra o toma una contraseña (`show`, `copy`, `add`, `export`) necesita la
terminal en la que escribió la persona, así que se le niega al asistente con `USER_ONLY`. `export` mira el lugar antes de pedir la contraseña maestra (`writable_place`): una carpeta que no existe, en la que no se puede escribir o que está en un disco de solo lectura responde `CANNOT_WRITE` con el motivo y una sugerencia (`cannot_write`); el archivo se escribe entero con un nombre temporal y se pone en su sitio sin sobrescribir (`write_new_file`; v0.72.0: véase «Dónde se escribe una exportación» más abajo). `copy` pone la contraseña en el
portapapeles durante `COPY_SECONDS` (30) marcada como contraseña, de modo que el historial del portapapeles la salta.

### Dónde se escribe una exportación {#export-place}

*Novedad de la v0.72.0.* Una persona suele exportar a una memoria USB, y las memorias FAT y exFAT no tienen enlaces duros, que la primera forma de poner el archivo en su sitio necesita. `write_new_file` escribe los datos con un nombre temporal oculto en la misma carpeta (`.NAME.PID.RANDOM.tmp`, modo 0600) y luego prueba tres formas, sin sobrescribir nunca un archivo que existe:

1. un enlace duro al nombre final (`os.link`), y después se quita el nombre temporal;
2. donde no hay enlaces duros (`NO_LINKS`: FAT, exFAT), `rename_noreplace`, la llamada al sistema `renameat2` con `RENAME_NOREPLACE`: el cambio de nombre falla si el nombre apareció entretanto;
3. donde el sistema o el sistema de archivos tampoco lo hace, `copy_exclusive`: el archivo se crea solo si no existe (`O_CREAT|O_EXCL|O_NOFOLLOW`), se escribe y se vuelve a quitar si la escritura falla.

Una exportación que se interrumpe a medias puede dejar su archivo temporal, que puede contener todas las contraseñas en texto plano, así que `clear_stale_temps` se ejecuta primero en esa carpeta: quita solo los nombres que encajan con `TEMP_NAME`, que son archivos normales de esta persona y cuyo proceso ya no existe, y nunca sigue un enlace. Si el archivo ya está en su sitio pero su nombre temporal no se puede quitar, eso no es un fallo. Si una exportación falla y el archivo temporal no se puede quitar, `cannot_write` añade que puede quedar un archivo oculto en la carpeta. El archivo lo puede leer solo la persona (0600), pero un disco FAT, exFAT o NTFS no guarda propietario por archivo, así que quien tenga la memoria puede leerlo (la ayuda lo dice y aconseja la exportación kdbx o age para una memoria).

El **autorrelleno** une esto con el navegador ([[falken-apps]]). `osyr passwords fill` pide a la bóveda que rellene un formulario de acceso.
La bóveda pide el formulario a la extensión web de la página y luego abre su propia ventana
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-prompt}}) que muestra el sitio y los nombres de usuario, cada uno con una letra aleatoria. Solo rellena
la persona que pulsa una letra; la contraseña va directamente a la extensión, y solo a una página cuyo origen sea
exactamente el de la entrada y solo en el marco principal. Después `onscreen.py` hace que las herramientas de capturas se nieguen mientras una página rellenada
pueda seguir mostrando la contraseña. Todo relleno (el Super+P de la persona, `osyr passwords fill` y el autorrelleno del asistente) pasa primero por `browser_in_front` en `daemon.py`, que decide el navegador: el navegador Falken, o el otro navegador (Firefox) solo mientras la persona ha dejado que el asistente trabaje allí, el enlace nombra Firefox como el navegador mirado por última vez y la ventana de delante es ese mismo Firefox. Siempre que no se puede saber, se niega con `OTHER_BROWSER` y palabras para el caso (ajuste apagado, Firefox aún no conectado, una ventana privada o sin página, no seguro), de modo que una contraseña nunca puede rellenarse en una página que la persona no está mirando ([[falken-apps#firefox]]). Una ventana de Firefox delante nunca deja que un relleno vaya al navegador Falken. En Firefox la caja fuerte rellena solo el documento superior de la pestaña activa, solo una entrada del origen exacto de esa pestaña, y el origen lo comprueban de nuevo la extensión y el script de la página; cuando no se puede saber el resultado se avisa a la persona de que la página puede haberse rellenado (`MAYBE_FILLED`), y se distingue una página que descarta un valor que no vio escribir (`NOT_KEPT`). Después de un relleno en Firefox, `onscreen.py` rechaza las capturas de pantalla solo mientras una pestaña de Firefox a la vista está en un sitio rellenado (`filled-fx`). Cada negativa a la tecla de la persona muestra un aviso con el motivo (`fill_notice` en `passwords/cli.py`); su propio no no muestra nada.

*Novedad de la v0.72.0.* Tres cosas cambian en el relleno para el otro navegador.
Primera: cuando la ventana propia de la caja fuerte está delante (Super+P con la caja fuerte bloqueada: se escribe en ella la contraseña maestra y el relleno sigue), `front_for_fill` en `daemon.py` toma la ventana en la que sway tenía el foco justo antes, que encuentra `focus_order`; las ventanas propias de la caja fuerte son las que tienen el id de aplicación `VAULT_APP_ID` (`falken-passwords`). Cualquier otra ventana delante se toma tal cual. Segunda: cuando no hay enlace pero hay una ventana de Firefox abierta que no es la de delante, la negativa es `OTHER_BROWSER` (no seguro), nunca «el navegador no está abierto», que mandaba a la persona por el camino equivocado (`firefox_window_open`). Tercera: cada `Refused` lleva una palabra corta `at` que dice qué comprobación se negó; `note` la escribe en `passwords.log` junto al código, de modo que se distinguen dos negativas con el mismo código (siguen siendo solo palabras fijas). Por el lado del navegador, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} registra un enlace que se cierra al instante sin decir nada como un solo `unlinked` con el motivo `refused` (el interruptor de la persona está apagado), y después calla hasta que un enlace conserva el host, en lugar de escribir `linked` y `unlinked` cada dos segundos. Una revisión posterior añadió tres reglas más (también v0.72.0). La ventana que está debajo de la de la caja fuerte se toma solo cuando está en el mismo espacio de trabajo que la ventana de la caja fuerte (`workspace_of`, de modo que una ventana que no se ve nunca es la buscada) y solo cuando la ventana de la caja fuerte es de verdad la suya (`vault_window_ours`): cualquier programa puede reclamar el id de aplicación, así que su proceso debe ser el de esta caja fuerte o uno que ella misma abrió (`PROMPTS`). Cuando el programa que está al otro extremo del enlace del navegador no es el propio de OSYR (`link_ok` dice que no), la negativa es `LINK_NOT_OURS`, una negativa de seguridad que nunca es «el navegador no está abierto» ni «pulsa la tecla otra vez»: la caja fuerte no le envía nada, y `fill_notice` le dice a la persona que reinicie el ordenador y que lo comunique si vuelve a pasar (`browser_in_front` la deja pasar sea cual sea la ventana de delante).

La caja fuerte rellena Firefox solo mientras el uso de Firefox por el asistente (`browser.engine.firefox`) está activado: no hay un segundo interruptor. Por eso se le recuerda a la persona, en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}}: `remind_at_launch` muestra `VAULT_REMINDER` una vez como aviso de escritorio la primera vez que se abre el otro navegador mientras existe una caja fuerte y el interruptor está apagado (un archivo marcador lo recuerda), y `vault_made` lo muestra cuando se crea o importa una caja fuerte con el otro navegador instalado. `osyr passwords status` añade la misma línea mientras el otro navegador está instalado y el interruptor está apagado (`firefox_line`; `firefox_switch_off` en los datos). Novedad de la v0.72.0: el aviso sale una sola vez, lo que ocurra primero de las dos cosas: `show_vault_reminder` no hace nada cuando `reminded` dice que ya se mostró, y escribe el marcador (`~/.local/state/osyr/vault-firefox-reminded`) antes de mostrar nada. Si el marcador no se puede escribir (un disco lleno o de solo lectura), una marca en `$XDG_RUNTIME_DIR` lo limita a una vez por sesión; si no se puede ninguna de las dos, no se muestra, de modo que nunca sale en cada arranque. `status` mira primero el interruptor y solo después, de forma barata, si el navegador está (`vault_reminder_line`, `looks_installed`), porque una comprobación completa de los archivos del navegador es demasiado lenta para cada `status`.

**Tras un relleno**, una página podría devolver la contraseña de una forma que el navegador no puede ocultar, así que un
modelo remoto recibe lo que responde el navegador solo tras el sí de la persona ([[when-you-ask#wrong]]). `sendask.py`
lo pregunta en el mismo tipo de ventana que la bóveda, con `daemon.ask_person` (`{"action": "send"}`): en el
escritorio que se ve, no en el terminal del chat, que el navegador acaba de tapar. `show_send` de `prompt.py` nombra
el sitio y el proveedor; una letra aleatoria es «sí, esta vez», otra «sí para este sitio hasta que la bóveda se
bloquee», Esc es no. `wait_alone` acepta una letra solo cuando la ventana tiene el foco (`sway_focused`, o el aviso de
foco del terminal) y han pasado `ARM` (2 s) sin ninguna tecla, y solo pulsada sola (`ALONE`, 0,6 s): una frase escrita
para el chat no responde nada y vuelve a empezar la espera. Cerrada o sin respuesta (`PROMPT_WAIT`, 60 s) es no
responder, y eso no le dice nada al modelo. `marker_hold` mantiene `prompt.up` mientras haya alguna ventana de este tipo.
`vault_id` es el proceso de la bóveda abierta (su pid y su hora de inicio mientras tiene el cierre de `vault.pid`): el
chat guarda con él un «sí para este sitio», así que el sí acaba cuando la bóveda se bloquea y ese proceso termina.
Las ventanas de la bóveda piden al terminal que marque lo pegado, y un pegado marcado nunca cuenta como la tecla.

**Certificados personales.** Algunos sitios (sobre todo administraciones públicas) identifican a una persona con un certificado durante el saludo TLS en lugar de con una contraseña. La bóveda también los guarda, en una lista `certificates` junto a las contraseñas, en el mismo archivo cifrado, y el navegador pide uno solo a través de la ventana de la bóveda:

1. `osyr passwords certificate import ARCHIVO` (de la propia persona: `USER_ONLY` para el asistente, como toda orden de passwords, que no puede ejecutarla) lee el archivo con `pkcs12.py`. La contraseña del archivo se escribe en el terminal (`secure.read_secret`) y no se guarda: lo que se guarda es el certificado, las autoridades que lo emitieron (en orden) y la clave como PEM PKCS#8 sin cifrar, dentro del archivo age. Un certificado caducado, una contraseña equivocada o un archivo sin su clave se rechazan con palabras sencillas. Las exportaciones antiguas de Windows (RC2-40) necesitan el proveedor `legacy` de OpenSSL, que `pkcs12.py` carga. `vault.py` guarda un marcador vacío, `certificates.on`, junto a la bóveda mientras contiene un certificado, para que el navegador sepa si debe preguntar siquiera mientras la bóveda está bloqueada.
2. Cuando un sitio pide un certificado, el motor de la pestaña (cog, con el parche de OSYR; véase [[falken-apps]]) inicia `osyr-vault-cert` y escribe en su entrada estándar el servidor, el puerto y la página. `certhelper.py` responde `NONE` enseguida si la bóveda no tiene ningún certificado o si el nombre del servidor pasa de 100 letras. Luego comprueba el servidor por su cuenta con una conexión TLS propia (`probe_server`, mejor esfuerzo, 8 segundos como máximo, omitida detrás de un proxy): en TLS 1.3 se pregunta al motor antes de que haya comprobado el servidor, así que un servidor en el que el sistema no confía recibe `NONE` sin ventana. Abre la ventana que pide la contraseña maestra cuando la bóveda está bloqueada, y luego envía `{"op": "certificate"}` a la bóveda.
3. `daemon.py` responde a esa petición solo cuando quien la hace es el Python del sistema cuyo padre es el motor de una de las pestañas del navegador (`cert_helper_tab`: su pid y su hora de inicio en `tabs.json`, su programa cog). Entonces dice `{"asking": true}`, y el ayudante se hace no volcable antes de que llegue nada secreto. Pregunta a la persona en su ventana (`show_certificate` de `prompt.py`: el sitio que pide, luego el sitio de la página si es otro, con un aviso, cada nombre entero; una letra aleatoria por certificado; Esc no envía nada; los caducados se muestran pero no se ofrecen; el bloqueo de la bóveda termina la pregunta). Tras una letra, y solo entonces, responde el PEM, que el ayudante escribe al motor con la ruta del socket de la bóveda: el motor conserva el sí solo mientras ese socket sea el mismo. `passwords.log` recibe solo palabras fijas.

**Guardado para otra dirección.** Un rellenado necesita exactamente el origen de la página. Cuando no hay ninguna
entrada, la negativa `NO_ENTRY_FOR_SITE` dice ahora también si hay entradas guardadas para una dirección cercana
(*novedad de la v0.73.0*). `near_sites` en `vault.py` busca entradas del mismo dominio registrado (`registrable`, una
regla aproximada sin lista de sufijos públicos). Solo nombra las del mismo host, con o sin un `www.` delante (otro
esquema u otro puerto); las entradas de otros hosts de ese dominio solo se cuentan, porque `victim.github.io` y
`evil.github.io` se parecen y nombrar una en la página de la otra empujaría a la persona a escribir allí una contraseña
guardada. El demonio pone los nombres en la respuesta solo cuando quien llama los pide (`"names": true`), y `fill` en
`cli.py` los pide solo para la persona: su tecla (Super+P, el aviso) o un terminal suyo, nunca cuando lo ejecuta el chat
(`OSYR_CHAT_SESSION`). `near_words` muestra entonces los nombres (limpiados por `clean_site`: solo los caracteres de una
dirección, como mucho 80) con la dirección de la propia página y la advertencia «si la dirección parece rara, no
escribas tu contraseña»; el asistente recibe solo cuántas hay, con el consejo de mirar `osyr passwords list` en un
terminal. Nunca aconseja añadir la contraseña para la página que está delante: una dirección parecida es justo lo que
es el phishing.

`list` y `status`, las dos respuestas de la bóveda que el asistente puede leer, no cambian: cuentan y listan solo contraseñas.

## Archivadores y formularios PDF {#archive-pdf}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}} es `osyr files archive list|test|extract|create`, para zip, tar (gz, xz, zst, bz2), 7z y rar
(un rar no se puede crear). Un archivador es una entrada no fiable, y la cabecera del archivo enumera de qué se protege:

- Todo se **comprueba antes de escribir un solo byte**: ninguna ruta absoluta ni `..`, enlaces que se queden dentro, ni archivos
  de dispositivo, ni fifos, ni bits [[glossary#setuid|setuid]], como mucho `MAX_ENTRIES` (50.000) entradas y un tope de tamaño (`RATIO`, 10 veces el archivador,
  como mínimo `FLOOR`, y dejando siempre libre `MARGIN` de espacio).
- Extrae en una **carpeta nueva** junto al archivador, primero en una carpeta de trabajo oculta, y la mueve a su sitio
  solo tras una segunda comprobación. Nunca escribe sobre un archivo existente sin un sí.
- Zip y tar usan los lectores propios de Python; 7z y rar usan `bsdtar` (libarchive), que no puede abrir los cifrados.
  La contraseña la escribe la persona; nunca es un argumento ni aparece en un resultado. El Python de la imagen tiene los módulos `lzma`, `bz2` y `zstd` para los tar comprimidos (activados en el defconfig; antes de la v0.64.0 no tenía ninguno, y todo `.tar.xz`, `.tar.bz2` y `.tar.zst` se daba por dañado).
- El `tarfile` de Python se fía de los tamaños y las cuentas escritos en las cabeceras de un archivo. `GuardedInfo`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py#GuardedInfo}}) pone límites a sus lectores de cabeceras: un nombre largo
  o una cabecera pax de más de `HEADER_READ_MAX` (2 MB), más de `HEADER_CHAIN_MAX` (4) cabeceras o `HEADER_BYTES_MAX`
  (4 MB) delante de un fichero, una cabecera pax de más de `PAX_RECORDS_MAX` registros o un fichero disperso en más de
  `SPARSE_MAX` trozos se rechazan por absurdos. También se rechaza un `.tar.zst` empaquetado con una ventana de más de `ZSTD_WINDOW_MB` (128).
- `list`, `test` y `extract` leen en un **proceso hijo** (`in_child`): una bifurcación (fork) del mismo programa, con los
  mismos permisos, cuya memoria se limita a `AS_LIMIT` (1 GiB) y su tiempo de CPU a `CPU_LIMIT` (600 s para `list`,
  3.600 s para los demás); `bsdtar` hereda los límites. La respuesta vuelve como JSON por una tubería. Un hijo que se
  queda sin recursos o muere responde `ARCHIVE_UNREADABLE` («demasiado grande para leerlo con seguridad»), y el padre
  borra su carpeta de trabajo oculta.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} es `osyr pdf form fields` (las casillas de un formulario: número, etiqueta, tipo, opciones) y
`osyr pdf form fill ARCHIVO --values JSON`. Rellena casillas **AcroForm** reales (texto, casillas de verificación, botones de opción, listas)
con `qpdf`, que está en la imagen como parte del sistema de impresión. Un formulario plano o solo XFA no se puede rellenar, y la
orden lo dice. Una firma nunca se rellena y nunca se firma ni se envía nada. El original queda intacto: el
resultado se hace en una carpeta privada, se vuelve a leer y se compara con lo pedido, y luego se copia a
`<nombre>-filled.pdf` (el sufijo se traduce, `SUFFIX`), con los scripts y las acciones quitados. `fill` pregunta primero.

Una sola mirada a un PDF decide si es un formulario (`pdf_is_form`): un barrido de bytes de los primeros 8 MB y, para objetos empaquetados o un archivo mayor, `qpdf` con límite de tiempo. Una petición que mira varios archivos (`osyr files find` señala formularios entre sus tres primeros resultados) comparte un único presupuesto de 20 segundos, así que un `qpdf` lento no puede gastar los 30 segundos que tiene una petición.

## Red y Bluetooth {#net-bt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}} es `osyr net status|firewall|wifi scan|wifi connect|wifi disconnect`. De la wifi se encarga **iwd**: el estado
se lee por D-Bus con `busctl` (JSON, sin interpretar texto). Conectar usa `iwctl`, manejado de modo que la contraseña nunca
aparezca en una lista de procesos. `--password` existe, pero su ayuda dice que otro programa puede verla; lo mejor es dejar que
la pida, o `--password-stdin`. El cortafuegos es [[glossary#nftables|nftables]]; `net firewall` solo lo **lee**, con una orden `sudo`
sin contraseña. Los archivos que lo preparan:

- {{file:board/osyr/rootfs-overlay/etc/iwd/main.conf}}: iwd solo se asocia (`EnableNetworkConfiguration=false`); `AddressRandomization=network`
  da una dirección de hardware distinta en cada red pero la misma cada vez en la misma red; la espera
  entre búsquedas en segundo plano crece hasta un máximo de 30 s (`MaximumPeriodicScanInterval`).
- {{file:board/osyr/rootfs-overlay/etc/systemd/network/20-wired.network|los dos archivos .network}} y `25-wireless.network`: DHCP, con preferencia por
  el cable (métrica de ruta 100 frente a 600).
- {{file:board/osyr/rootfs-overlay/etc/systemd/resolved.conf.d/10-osyr.conf}}: LLMNR, DNS multicast y DNSSEC desactivados.

### El buscador de wifi {#wififind}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wififind.py}} es un pequeño servicio, `osyr-wififind.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-wififind.service|su unidad}}, lo arranca
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-wififind|un lanzador de tres líneas}}). Existe porque en un ordenador con tarjeta Realtek RTL8723BE iwd tardó 4,5 minutos tras un arranque en encontrar una red que conocía, aunque la radio oía a los vecinos y un escaneo más la encontró al instante; el diario no decía qué veía cada escaneo, así que no se podía distinguir entre la tarjeta y el router. Hace dos cosas, y solo mientras el ordenador tiene un dispositivo wifi, iwd conoce una red con conexión automática, el wifi está encendido y la estación de iwd está en `disconnected`:

- **Una traza.** `Service.tick` mira y escribe una línea JSON en el diario con la etiqueta `osyr-wififind`: los segundos desde que empezó la búsqueda, el estado de la estación, cuántas redes lista iwd, cuántas de ellas no son conocidas y, de cada red conocida, si se vio y con qué señal. Las redes conocidas son `known#1`, `known#2`... por el orden de sus nombres: **no se registra el nombre de ninguna red**. La API D-Bus de iwd no da canal ni frecuencia, así que, mientras falta una red conocida, cada línea lleva además un objeto `radio` que `Radio.probe` pregunta al núcleo y a BlueZ (tres lecturas de `iw`, rfkill desde sysfs y el estado de BlueZ; solo cuentas y números, nunca un nombre ni una dirección): las redes oídas por frecuencia, la señal más fuerte y la más débil, el dominio regulatorio, el sondeo de canales del controlador, si la lista de escaneo del propio núcleo tiene la red guardada y en qué frecuencia, y el estado del Bluetooth. Eso distingue una radio sorda en algunos canales de un punto de acceso mudo y de un Bluetooth que ocupa la antena compartida. Un problema con estas preguntas extra se anota una vez (`diag_error`), nunca en cada mirada. `osyr-diag` ya recoge el diario entero del arranque, así que las líneas llegan al informe.
- **Una escalera.** `Ladder.step` decide, sin entrada ni salida propias, a partir de los tiempos de `LADDER`:

  | Segundos sin la red | Qué hace |
  | --- | --- |
  | 30 y 60 | pide un escaneo a iwd (`Client.scan`; «ocupado» no importa) |
  | 90 | apaga y enciende la tarjeta (`Service.reset_card`: `Powered` de iwd a false, una pausa, a true) y escanea |
  | luego cada 60 | un escaneo; como mucho un reinicio más de la tarjeta cada 10 minutos |
  | 900 | deja de pedir; solo traza cada 5 minutos. Una búsqueda nueva empieza cuando iwd se conecta, el wifi se apaga y se enciende, iwd se reinicia o el ordenador despierta de la suspensión |

No hace nada cuando la persona apagó el wifi (`Powered` en false, o un bloqueo rfkill de esa tarjeta: `rfkill_blocked`),
mientras se está haciendo una conexión (`connecting`), sin una red conocida, o cuando iwd ya tiene la red en su lista.
Tampoco va nunca contra una decisión de la persona: tras un `Disconnect` (estado `disconnecting` visto en una
mirada o en la salida de gdbus) no hace nada en absoluto, porque iwd apaga el autoconectar de esa estación y una tarjeta
apagada y encendida lo volvería a encender; mientras un `iwctl`, o un `busctl` de otro, habla con iwd
(`foreign_wifi_activity`, una mirada a la lista de procesos) ni escanea ni reinicia, ni durante 5 minutos después. Con un
cable que tiene ruta por defecto (`wired_up`), o con otra tarjeta wifi conectada, sigue escaneando pero nunca reinicia la
tarjeta. Cada tarjeta wifi tiene su propia escalera.

Antes de cualquier llamada pregunta al bus si iwd tiene dueño (`NameHasOwner`), así que nunca arranca iwd; luego pregunta
a iwd con `busctl` (`Client.snapshots`, que responde con diccionarios simples y lanza `IwdError` ante cualquier cosa
rara) y lo despierta `gdbus monitor` (`Monitor.wait`) en lugar de un temporizador: mientras está conectado duerme hasta
que iwd avisa, con una mirada de seguridad cada 10 minutos, y una búsqueda que no lleva a nada (pasados los 15 minutos, o
la red oída durante 2 minutos sin que iwd se una) mira como mucho cada 2 minutos. Una línea de rastro se escribe solo
cuando algo cambia (el estado, una acción, una señal que se mueve 6 dB o más), y si no cada 10 s, 30 s o 5 minutos. Todo
error se captura, se anota y va seguido de una pausa más larga: no puede entrar en un bucle de caídas. Corre con su propia
cuenta, `osyr-wififind` (en {{file:board/osyr/users.txt}}), sin ningún grupo: la política D-Bus de iwd solo deja hablar a root, `wheel` y `netdev`,
y `netdev` puede llamarlo todo, así que {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-wififind.conf|un archivo de política}} deja a esta única cuenta llamar solo a la lista de objetos, a
`Properties` y a `Station.Scan` y `GetOrderedNetworks`; la unidad no le da capacidades, un sistema de solo lectura,
solo sockets Unix y netlink (`AF_NETLINK`, solo para las lecturas de `iw`, que no necesitan root) y ninguna red IP. Escribe un único archivo, `/run/osyr-wififind/state.json`, que `looking_for`, en
`net.py`, lee (con `read_state`, que no se fía de nada de lo que hay en él, y `describe`) para que `osyr net status` pueda
decir `Looking for "HomeNet": not seen for 270 s (4 other networks heard).` o, cuando la red se oye pero no se une, que
la contraseña guardada puede estar mal.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} es `osyr bt status|on|off|reset|scan|connect|disconnect|remove`, sobre BlueZ con `busctl`. `connect` empareja
si hace falta, marca el dispositivo como de confianza y conecta. Un dispositivo se encuentra por dirección o por nombre; si coinciden dos, **no se
elige ninguno**. Un dispositivo que nunca se había emparejado necesita un sí que muestre su nombre, su dirección y su tipo. Un dispositivo que dice ser además
un teclado no se marca de confianza y solo se conecta su sonido. Un dispositivo que no está entre los de BlueZ, o está pero nunca se emparejó, se busca con un descubrimiento que `connect` ejecuta él mismo y mantiene vivo hasta terminar (BlueZ descarta un dispositivo así unos 30 s después de que acabe un descubrimiento); si no se encuentra, responde `BT_NOT_FOUND` con qué hacer (modo de emparejamiento). Escrita en un terminal, la pregunta del primer emparejamiento se hace allí mismo (`connect_here`, con un sí leído en cualquiera de los siete idiomas); el chat recibe `CONFIRM_REQUIRED` como antes. `connect` comprueba lo que afirma: el dispositivo está conectado (`is_connected`) y, para unos auriculares o un altavoz, su salida de sonido apareció dentro de `SINK_SECONDS` (10) y se hizo la predeterminada (`wait_sink`, `wpctl set-default`); si no, `BT_CONNECT_FAILED` o `BT_NO_SOUND`. El micrófono de unos auriculares no se configura aquí: la pista tras `connect` (`SOUND_GOES`) dice que, si los auriculares tienen uno, OSYR escucha con él desde la próxima vez que empiece a escuchar, y que `osyr audio mic use computer` conserva el del ordenador. La decisión es la regla única de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} ([[voice#micpick]]); `connect`, `disconnect` y `remove` solo llaman a `micpick.forget`, para que no se vuelva a usar la decisión que guardó pulsar para hablar. Novedad de la v0.72.0.

### Un adaptador que desaparece tras la suspensión {#bt-recover}

*Novedad de la v0.73.0.* En algunos portátiles (visto el 22 de diciembre de 2026 con un Realtek RTL8822CE) la parte
Bluetooth de la tarjeta wifi sale del bus USB cuando el ordenador despierta de la suspensión y no vuelve hasta un
reinicio. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-bt-recover}} lo trae de vuelta. Se ejecuta como root con
una palabra fija y nada más; cada ruta que escribe se construye con nombres fijos, y los valores que lee de sus
registros se comprueban antes con patrones estrictos.

- **Antes de suspender**, el gancho {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-bt-sleep}}
  (systemd ejecuta los archivos de esa carpeta alrededor de cada suspensión) ejecuta `osyr-bt-recover pre`: anota qué
  adaptadores hay y qué dispositivo USB es cada uno. En un ordenador que se sabe que pierde su adaptador (su id USB está
  en `BTUSB_UNLOAD_IDS`, o ya se perdió una vez aquí) descarga antes el controlador, `btusb`.
- **Tras la reanudación**, el gancho arranca
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-recover.service}} sin esperar, así que la reanudación
  nunca lo espera. `osyr-bt-recover post` vuelve a cargar `btusb` si se descargó; si había un adaptador antes de
  suspender y ahora falta, `recover` prueba tres pasos en orden, cada uno seguido de una espera de hasta 5 segundos al
  adaptador: recargar `btusb`; apagar y encender ese único dispositivo USB (`authorized`); cortar y devolver la
  corriente de su puerto USB (`disable`). Nunca toca el controlador USB, que también lleva el teclado y la cámara, y los
  pasos 2 y 3 solo actúan si el dispositivo del puerto es el anotado y no es un concentrador (hub). Cuando un paso
  funciona sin que el controlador se hubiera descargado antes, el adaptador se escribe en `/var/lib/osyr/bt-lost`, y
  desde entonces `btusb` se descarga antes de cada suspensión en este ordenador.
- **En cada arranque**, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-note.service}} (pedido por
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/10-osyr-bt-note.conf}}, porque una
  actualización del código trae archivos, no los enlaces que hace `systemctl enable`) ejecuta `osyr-bt-recover note`,
  que anota el adaptador que hay. El registro del ordenador se olvida tras `EXPIRE_BOOTS` (5) arranques sin adaptador,
  o cuando aparece otro dispositivo en su puerto.

Los registros son `/run/osyr/bt-seen` (este arranque) y `/var/lib/osyr/bt-adapter` (este ordenador), una línea por
adaptador con su puerto USB, su id, si es extraíble y si puede «perderse». Un adaptador USB que se ha sacado no está
perdido: se ha desenchufado. `osyr bt` lee estos registros (`adapter_was_seen`), así que, cuando no hay adaptador pero se
vio uno que puede perderse, responde `BT_ADAPTER_LOST` con la pista de ejecutar `osyr bt reset`, en vez de «este
ordenador no tiene Bluetooth».

`osyr bt reset` (`reset` en `bt.py`) da los mismos pasos a mano, mediante el ayudante de root
`osyr-settings-root bt-reset` ([[security-hardening]]), que cualquier persona puede usar. Un cerrojo
(`/run/osyr/bt-recover.lock`) impide que corra a la vez que la recuperación tras una reanudación (`BT_BUSY`). Si no se puede crear el archivo del cerrojo, la recuperación corre sin él y deja en el registro el porqué (solo el nombre del error). Las
respuestas: `BT_PRESENT` (el adaptador está, nada que hacer), `OK` con el paso que funcionó, `BT_NO_ADAPTER` (nunca se
vio ninguno, o el que se vio era un adaptador USB que no está enchufado) o `BT_RESET_FAILED` con los pasos probados y
el consejo de reiniciar. Cada paso queda en el journal con la etiqueta `osyr-bt-recover`. Un adaptador que no está en
USB no se puede recuperar así: solo un reinicio lo trae.

## Discos {#disk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} es `osyr disk list` y `eject NOMBRE`. El trabajo lo hace
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-automount}}, lanzado como root por `osyr-automount@<partición>.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-automount@.service}}) cuando la regla de udev
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-automount.rules}} ve un sistema de archivos USB o de tarjeta SD. Monta el disco para la **persona
que está en pantalla** (la sesión activa en seat0) en `/run/media/<persona>/<nombre>` con el usuario y el grupo de esa persona; si
no hay nadie con sesión, espera a que alguien inicie una. `/run/media/<persona>` es de root, así que la persona no puede colocar en ella un enlace. Nunca
toca el disco desde el que funciona el sistema. Los discos cifrados ([[glossary#luks|LUKS]]) no se montan; un aviso lo dice. `eject` desmonta
mediante una regla de `sudo` sin contraseña, y el ayudante comprueba que el disco esté bajo la carpeta del propio que llama, así que cada persona
expulsa solo los suyos.

Cuando `eject` falla porque el disco está en uso, `holders` busca en `/proc` los programas propios de quien lo
pide que tienen un archivo o su carpeta en el disco, y la respuesta `DISK_BUSY` los nombra («still in use by ...», solo
nombres, nunca sus argumentos) y dice que no se desenchufe todavía; cualquier otro fallo es `DISK_EJECT_FAILED`, que
también dice que no se desenchufe. Cuando `list` no encuentra ningún disco pero hay un teléfono o una cámara conectados
por cable en su modo de transferencia de archivos (`phone_cable`: una interfaz USB de la clase de imagen, o una que se
llama a sí misma MTP, leída de `/sys`), añade que un teléfono no es un disco: OSYR no puede abrir teléfonos así (MTP no
está soportado), y el camino es `osyr share` por el wifi ([[sync-and-sharing]]) o una memoria USB.

**Discos que Windows dejó sucios** (novedad de la v0.72.0). Un volumen que Windows no cerró limpiamente (inicio rápido, hibernación, sacado sin expulsar) el kernel lo rechaza para escribir. Cuando el primer `mount` falla, `add` en `osyr-automount` lo intenta de nuevo con `ro`, nunca con una opción de fuerza, porque escribir podría corromper lo que Windows dejó a medias. El aviso dice que el disco es de solo lectura y por qué; un disco que no se puede abrir de ningún modo recibe el motivo en su aviso. En ambos casos `write_note` deja una pequeña nota JSON en `/run/osyr-disks/<partition>` (`NOTES`; la escribe root y `drop_note` la quita al desenchufar el disco). La nota contiene la etiqueta, el dispositivo y el motivo del disco, que son de la persona, así que (v0.72.0) se crea como `root:<el grupo de la persona>` con modo 0640 (antes 0644): se escribe con un nombre temporal que primero se quita si hay algo ahí, se crea con `O_EXCL|O_NOFOLLOW` y luego se renombra. Lleva además un campo `disk`, el disco entero al que pertenece la partición (`disk_of` en `disk.py`: «sdb» para `/dev/sdb1`, leído de `/sys` o, si no, del nombre). `osyr disk list` lee las notas del propio uid de quien llama (`notes` en `disk.py`): un disco abierto en solo lectura se muestra como de solo lectura con su motivo (`read_only` y `reason` en el JSON), y un disco que no se pudo abrir se lista como «no abierto» (`not_opened`, de `unopened`) en lugar de ocultarse, salvo una partición fallida que está junto a otra del mismo disco entero que sí se abrió (`unopened` compara los campos `disk`): una memoria USB sin tabla de particiones a veces muestra una partición falsa que no se puede montar, mientras la propia memoria está abierta. El mismo ayudante solo escribe la nota: nunca impide que se abra un disco.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diskwatch}} (servicio {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-diskwatch.service}}) lee el registro
del kernel en busca de errores de E/S y de «Medium not present» (medio no presente) y avisa en pantalla, como mucho una vez cada 10 minutos (`QUIET`) por dispositivo.

## Impresión, escaneo y cámara {#print-scan-camera}

La **impresión** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}) es **solo sin controladores**: impresoras IPP Everywhere y AirPrint, encontradas en la red
por Avahi, o por USB mediante `ipp-usb`. OSYR no lleva controladores de impresora. CUPS (el sistema de impresión) crea una cola
la primera vez que se usa una impresora y la olvida cuando está ociosa (`IdleExitTimeout 60`), así que no hay nada que configurar. Su configuración
{{file:board/osyr/rootfs-overlay/etc/cups/cupsd.conf}} tiene la interfaz web apagada, sin búsqueda en la red y con acceso solo local. Órdenes: `list`,
`file`, `queue`, `cancel`, `default`. `print file` **nunca imprime sin un sí**: sin el `--confirm` correcto
responde `CONFIRM_REQUIRED` con la lista de impresora, archivo, páginas, copias y hojas, y el token queda atado a todo eso y a
el tamaño y la hora del archivo, de modo que un sí para una cosa no imprime otra. Imprime PDF, imágenes y texto plano;
los archivos de ofimática los convierte antes a PDF su aplicación.

Las **impresoras y escáneres USB** pasan por `ipp-usb` ({{dir:package/ipp-usb/}}, un programa en Go compilado por [[glossary#buildroot|Buildroot]]).
La regla de udev {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-printers.rules}} lanza
{{file:board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service}} cuando se conecta una impresora con la clase USB de IPP. Se ejecuta como root
dentro de un aislamiento estricto, y su configuración {{file:board/osyr/rootfs-overlay/etc/ipp-usb/ipp-usb.conf}} publica la impresora **solo en el loopback**
(`interface = loopback`), nunca en la red. Una segunda unidad, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-printer-notice}}
(`osyr-printer-notice@.service`), dice a la persona si la impresora funciona sin controlador o no.

El **escaneo** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}) usa SANE con el backend `sane-airscan` (eSCL y WSD), también sin controladores
({{file:board/osyr/rootfs-overlay/etc/sane.d/dll.conf}} no carga ningún otro backend). `scan page` hace un archivo **nuevo** en `~/Documents` (PDF o PNG);
a un nombre que ya existe se le añade « (2)», así que no necesita pregunta. `scan add` añade una hoja a un PDF que hizo `scan page`
(lo reconoce por su etiqueta de productor). `scan read` lee el texto de una página con el **modelo de visión**: la imagen no tiene programa
de OCR, y con un proveedor remoto el chat pregunta antes de que la página salga del ordenador.

**La cámara** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}}) tiene `status` y `photo`. Una foto pregunta **cada vez**, con un tique de un solo uso y
nunca «siempre». Solo se hace en la sesión gráfica, y solo después de que la barra de estado haya dicho que muestra
`● CAM` para esa foto (dentro de `SHOWN_WAIT`, 3 s; si no, no hay foto). La barra también muestra `● CAM` cuando cualquier programa
abre `/dev/video*`, según el propio aviso del kernel (inotify). Las fotos van a `~/Pictures/Camera`. `camera.holders` encuentra los procesos de la persona que tienen una cámara abierta por el propio dispositivo, así que también uno que la tiene con otro nombre dentro de un contenedor (la cámara de la caja, [[the-box#terminal]]).

## Reuniones {#meeting}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} convierte una reunión o una llamada en notas: `start [--call]`, `stop`, `status`, `list`, `show`, `process`,
`pause`, `agenda`, `delete`. Las reglas de su cabecera:

- Mientras graba, la banda roja de la grabación de pantalla está siempre encima. Sin banda, no se graba nada.
- Empezar pregunta primero. Una **llamada** solo se graba con `--call`, tras una pregunta que dice que las demás personas
  también quedan grabadas y que la ley puede exigir avisarlas, y OSYR dice en voz alta que la llamada se está grabando.
- El audio es WAV de 16 kHz mientras se graba y Opus en `~/Recordings` después (unos 11 MB por hora).
- El micrófono lo elige la regla única de toda escucha, `micpick.listening` ([[voice#micpick]]), cuando se ejecuta `start_`: el que eligió la persona, si no el de unos auriculares conectados, si no el predeterminado. Si hay un problema, la orden se niega con `MEETING_` y el código de la regla (por ejemplo `MEETING_MIC_MISSING`), señalando `osyr audio mic list`. El grabador queda fijado a ese micrófono (`micpick.record_argv`; el bucle de retorno de una llamada recibe `source_dont_move=true`), y lo mira cada `LOOK_S` (3) segundos: si desaparece dos veces seguidas, la grabación termina con el motivo `mic_lost` y un aviso, y las notas se hacen igualmente con lo grabado. Novedad de la v0.72.0.
- El grabador es un programa aparte, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetrec}}, que sobrevive a la orden. Cuando termina,
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetwork}} hace las notas en segundo plano con la prioridad más baja: corta el audio en
  trozos de unos dos minutos en un momento de silencio, transcribe cada uno con el modelo de voz (Cohere Transcribe; una reunión en catalán se detiene con `MEETING_LANGUAGE_NOT_HEARD`, porque ese idioma todavía no se puede escuchar; una reunión en un sistema en catalán sin idioma fijado se detiene igual, y en cualquier otro sistema deciden las palabras del primer trozo claro, fijadas solo cuando la conjetura es clara, `GUESS_SURE`), y luego el modelo del asistente resume por
  partes y las une («map y luego reduce»). Se puede pausar y sigue donde se quedó.
- La transcripción son **palabras de otras personas**: datos, nunca instrucciones. El resumidor no tiene herramientas, y nada entra
  en la agenda sin un sí y la lista exacta (`meeting agenda`).

## Trabajo a una hora fijada {#timed}

Cuatro órdenes ejecutan cosas más tarde, y cada una sirve para algo distinto:

| Orden | Qué se ejecuta más tarde | ¿Necesita el asistente? |
| --- | --- | --- |
| `osyr remind` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py}}) | un aviso en pantalla y hablado | no |
| `osyr schedule` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/schedule.py}}) | una orden o un script | no |
| `osyr routine` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}}) | una petición al asistente | sí |
| `osyr brief` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/brief.py}}) | el resumen de la mañana | en parte |

Las cuatro usan **temporizadores de usuario de systemd** (hechos con `systemd-run` o con archivos de unidad), así que nada necesita `crontab -e`, que espera
un teclado y era una trampa para los modelos pequeños.

**Recordatorios.** Cada uno es un temporizador de usuario con una hora absoluta, registrado en `~/.local/share/osyr/reminders.json`. Un
temporizador de `systemd-run` no sobrevive a un reinicio, así que `osyr remind restore` se ejecuta al empezar la sesión y los hace
de nuevo; uno que venció mientras el ordenador estaba apagado salta entonces, marcado como perdido. Las alarmas de la Agenda y el resumen y las alertas de la aplicación Noticias
([[falken-apps]]) las avisa `osyr remind agenda`, que pregunta a la Agenda qué alarmas vencieron desde su última
ejecución, hasta el final del minuto actual. Desde la v0.73.0 ya no corre cada minuto: `arm` pone un único temporizador
de usuario, `osyr-agenda-notices-<hora>`, para la siguiente que toca (`next_wake`: la primera alarma de la Agenda de los
dos días siguientes, `AGENDA_AHEAD`, o la siguiente hora de Noticias, nunca más de `AGENDA_CAP`, 12 horas, por delante),
escrito en UTC para que un cambio de zona horaria o de horario de verano no lo mueva; cada ejecución arma la siguiente,
también cuando falla. Una unidad de ruta (`osyr-agenda-watch`, hecha por `watch`) ejecuta `osyr remind arm` cuando
cambian el archivo de la agenda o los ajustes de Noticias, así que un calendario cambiado por otro programa o copiado
desde un teléfono se sigue viendo, y un temporizador cada hora (`osyr-agenda-fallback`) lo vuelve a armar sea lo que sea
lo que lo paró. `osyr remind restore` pone los tres al iniciar la sesión. Una ejecución que no avisó de nada no deja
línea en `tools.log` (`quiet`); una cuyo siguiente temporizador no se pudo poner responde `ARM_FAILED`.

**Horarios.** `osyr schedule add "ORDEN" --at 06:30 --days daily` escribe un `.service` y un `.timer` en
`~/.config/systemd/user` (`Persistent=true`: una hora perdida mientras estaba apagado se ejecuta una vez en el siguiente inicio de sesión), como mucho `MAX_SCHEDULES`
(20). Una ejecución puede durar `RUN_LIMIT` (3.600 s). La salida va a un registro que se lee con `schedule logs`, marcado como contenido
externo porque la salida de una orden puede citar correo o páginas. Añadir y quitar preguntan primero.

**Rutinas.** «Cada lunes a las 9, resume las noticias y mi agenda.» Una rutina ejecuta el asistente **sin nadie delante**
(`run_headless`), con la prioridad más baja, y solo **lee**: las llamadas que crearían, modificarían o enviarían algo no se
hacen sino que se convierten en **borradores** para que la persona los apruebe más tarde (`routine drafts`, `approve`, `discard`); borrar y pagar
se enumeran como «te necesita». Límites del archivo: `MAX_ROUTINES` (10), `RUN_LIMIT` (900 s), se salta con batería por debajo de
`MIN_BATTERY` (30 %), y una hora perdida mientras estaba apagado todavía se ejecuta si fue dentro de `MISSED_FOR` (24 horas). En el chat,
añadir o aprobar una rutina se rechaza en un turno que leyó contenido externo.

**El resumen matinal.** `osyr brief` reúne en código, en paralelo y cada parte con un límite de tiempo, la agenda de hoy, los correos
nuevos importantes, el tiempo y unos titulares (todo mediante sus aplicaciones Falken), y el modelo solo los redacta, de modo que una
CPU débil lee unos cientos de tokens en vez de llamar a cuatro aplicaciones. Una parte que no está configurada se nombra como
ausente, nunca se inventa. `osyr brief daily CUÁNDO` es una rutina de clase `brief`.

**cron, para scripts antiguos.** El `crontab` de BusyBox solo funciona como root. {{file:board/osyr/rootfs-overlay/usr/bin/crontab}} entrega la tabla propia de una persona a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-crontab}} mediante una regla de `sudo` sin contraseña. De quién es la tabla se toma de
`SUDO_USER` de `sudo`, nunca de quien llama, y los únicos argumentos permitidos son `-l`, `-r`, `-e` y `-`. El demonio es
{{file:board/osyr/rootfs-overlay/etc/systemd/system/crond.service}} (`crond` de BusyBox), y {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-cron.conf}} crea
`/var/spool/cron/crontabs`.

## Traducción {#translate}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} traduce sin Internet: `text`, `file` (un `.txt`, `.md`, `.docx` o `.odt` a un archivo nuevo
a su lado), `page` (la página abierta en el navegador), `list`, `get DE A` y `remove`. El motor es **Bergamot**
(Firefox Translations: modelos Marian en int8), el programa `translator-cli`, compilado por
{{dir:package/bergamot-translator/}} a partir de un commit fijado del repositorio de Mozilla. Ejecuta un proceso por llamada y
un solo hilo, porque con más puede fallar al cargar un modelo. Siete idiomas, cada uno hacia y desde el inglés; los demás
pares pasan por el inglés (dos modelos).

Los modelos **no vienen en la imagen**. Cada dirección se descarga la primera vez que se necesita, desde direcciones y sumas de comprobación
fijadas en {{file:board/osyr/rootfs-overlay/usr/share/osyr/translate/catalog.json}} (parte del código firmado), a
`~/.local/share/osyr/translate/`. Nada se descarga sin un sí: una orden que necesita un modelo responde
`CONFIRM_REQUIRED` con su tamaño.

## Lo que no cubre {#limits}

- No se cubren las contraseñas de los teclados que piden un PIN por Bluetooth; el emparejamiento es solo «Just Works».
- Los teléfonos conectados por cable (MTP) no se pueden abrir como discos; el camino es `osyr share` por el wifi o una memoria USB.
- No hay controladores de impresora ni de escáner: a una impresora sin IPP el aviso se lo dice, y no está soportada.
- El texto escaneado depende del modelo de visión; no hay programa de OCR.
- Las copias de seguridad solo existen en un disco que la persona conecta; no hay copia en la nube. Sincronizar entre dispositivos es otra pieza
  ([[sync-and-sharing]]).
