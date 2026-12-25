---
id: sync-and-sharing
title: Sincronización entre dispositivos y envío de archivos
short: Sincronizar y compartir
summary: La sincronización cifrada de los dispositivos de una persona a través del servidor de sincronización, y el envío de archivos a un móvil por la red de casa.
commit: 4d608411
---

## Por qué existe esta pieza {#why}

Aquí viven dos necesidades distintas con algo en común: los datos salen del ordenador, así que el código cuida mucho quién puede leerlos.

- **Sincronizar.** Una persona puede tener un ordenador y un móvil (o dos ordenadores). Quiere las mismas notas, documentos, eventos del calendario, chats
  y recuerdos del asistente en todos, sin entregárselos a una empresa. OSYR guarda los datos **sellados en el dispositivo**
  y usa un servidor pequeño solo como buzón de elementos sellados.
- **Compartir.** La persona quiere pasar una foto al móvil, o traer una de él, sin cable, sin cuenta en la nube y sin una aplicación en el móvil.
  `osyr share` sirve los archivos durante unos minutos a la wifi de casa y muestra un código QR.

Las dos son órdenes de la propia persona. El asistente no puede ejecutar `osyr sync`, y `osyr share` pregunta a la persona cada vez.

## Sincronizar: la idea {#sync}

La regla es que **el servidor no puede leer nada**. Cada elemento (una nota, un evento del calendario, un chat) se sella con AES-256-GCM
en el dispositivo antes de salir de él, con una clave que el servidor nunca recibe. Lo que el servidor guarda es una lista de bloques opacos con
nombres de apariencia aleatoria y un contador. El protocolo completo está en `docs/SYNC-PROTOCOL.md`; esta sección sigue el código.

El paquete {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/}} tiene estas partes:

| Archivo | Función |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/cli.py}} | las órdenes `osyr sync on`, `add`, `join`, `now`, `devices`, `forget`, `off` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/keys.py}} | las claves, los nombres de los elementos, el sellado, el emparejamiento y el cambio de clave |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/crypto.py}} | AES-256-GCM, X25519 y HKDF, llamados a la `libcrypto` de OpenSSL mediante `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/xwing.py}} | el intercambio de claves poscuántico (X-Wing), compartido con las llamadas privadas ([[calls]]) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py}} | un ciclo de sincronización: qué enviar, qué recibir, qué hacer ante un conflicto |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/sources.py}} | las clases de datos que se sincronizan, y cómo se lee y se escribe cada una |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/state.py}} | lo que este dispositivo recuerda entre ciclos |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/client.py}} | el cliente HTTP del servidor (solo biblioteca estándar; https, salvo `127.0.0.1` en las pruebas; sin redirecciones) |

### Qué se sincroniza {#sources}

`sources.py` tiene una fuente para cada clase:

| Clase | Dónde vive | Id del elemento |
| --- | --- | --- |
| note (nota) | `~/Notes/*.md` | el nombre del archivo |
| doc (documento) | `~/Documents`: `.odt .ods .odp .pdf .md .txt` | la ruta dentro |
| event (evento) | `~/Calendar/agenda.ics`, un elemento por evento | el UID del evento |
| chat | `~/.local/share/osyr/chats/*.json` | el nombre del archivo |
| memory (recuerdo) | `~/.local/share/osyr/memory.json`, un elemento por nota | un hash de su texto |

Lo que llega de otro dispositivo se comprueba como cualquier entrada de fuera: nunca se sigue un enlace (`O_NOFOLLOW`), las rutas se quedan dentro
de la carpeta de la fuente, se saltan las carpetas ocultas (`.versions`, `.trash`) y un archivo de más de `MAX_CONTENT` (47 MiB) no se sincroniza. Las escrituras son atómicas.
Una nota sobrescrita desde otro dispositivo conserva su versión anterior en `.versions`, y una borrada desde otro dispositivo va a `.trash`.

### Claves y sellado {#keys}

El primer dispositivo crea una clave aleatoria `K` (época 1) y una clave de nombres (`SyncKeys.new`). El nombre de un elemento en el servidor es
`HMAC(name_key, kind + NUL + id)` recortado a 32 caracteres hexadecimales (`item_name`), así que el servidor no ve ni la clase ni el nombre. Un elemento es
`OSY1 || epoch || AES-256-GCM(...)`, atado a su nombre (`seal_item`), de modo que el servidor no puede cambiar un elemento por otro.
Las claves y la identidad del dispositivo se guardan en `~/.local/share/osyr/sync/keys.json` (modo 0600 en una carpeta 0700; se rechaza si está abierto a otros).

### Añadir un dispositivo: el emparejamiento {#pairing}

Un dispositivo nuevo necesita `K`, y debe recibirla de una forma que el servidor no pueda manipular. Los pasos, tal como los hacen `add` y `join` en `sync/cli.py`:

1. En el primer dispositivo la persona ejecuta `osyr sync add`. El servidor da un **código de invitación** corto (8 letras, válido 10 minutos). Se muestra
   en pantalla, con un código QR si existe `qrencode`.
2. En el dispositivo nuevo la persona ejecuta `osyr sync join <servidor>` y escribe el código (el código se pide, no se da en la línea de órdenes: otros
   usuarios pueden leer las líneas de órdenes).
3. El dispositivo nuevo publica primero un **compromiso** con sus claves y su id (`commit`, ranura `b_commit`). Solo entonces el invitador publica un
   par de claves hecho solo para este emparejamiento, y el dispositivo nuevo publica sus claves. Comprometerse primero impide que el servidor elija claves a su conveniencia.
4. Las dos pantallas muestran **6 dígitos** calculados sobre las dos claves y los dos ids (`check_digits`). La persona dice que sí en el primer dispositivo solo si
   el segundo muestra los mismos dígitos.
5. El primer dispositivo sella `K` para el nuevo (`wrap_for_pairing`) con una clave hecha tanto con un intercambio **X-Wing** con la clave [[glossary#x-wing|X-Wing]] del dispositivo nuevo como con un
   intercambio X25519 entre la clave de emparejamiento y la clave X25519 del dispositivo nuevo; así, un
   servidor que guarde hoy ese envoltorio no podrá abrirlo ni con un ordenador cuántico en el futuro. Después confirma el dispositivo y lo añade a la lista sellada
   `devices`.

Si el proceso se detiene de cualquier otra forma (un no, un tiempo agotado), el servidor olvida al dispositivo que se inscribió con el código. El primerísimo dispositivo se crea con un **código de configuración** que hace el
administrador del servidor (`sync-server.py add-space`).

### Un ciclo de sincronización {#cycle}

`osyr sync now` es lo que ejecuta {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.service}}, lanzado por
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.timer}}. El temporizador está **apagado por defecto**: las órdenes le dicen a la persona que ejecute
`systemctl --user enable --now osyr-sync.timer`. Encendido, se ejecuta dos minutos después del arranque y luego 5 minutos después de que termine cada ejecución (`OnUnitInactiveSec=5min`), con prioridad baja (`Nice=10`, E/S ociosa).
El servicio no hace nada si no existe `~/.local/share/osyr/sync/keys.json`.

El motor ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py#Engine}}, método `cycle`) hace dos fases:

- **Subida.** Se examina cada fuente. Un elemento cuyo contenido difiere del último sincronizado se sella y se envía con el siguiente contador de este dispositivo en su
  **vector de versiones** (una tabla pequeña «dispositivo -> cuántos cambios hizo», que dice cuál de dos versiones es más nueva). La subida indica qué versión espera (`If-Seq`); un 409
  significa que otro escribió antes, y se fusionan las dos.
- **Bajada.** Se piden los cambios del servidor desde el último número de secuencia visto y se abren. Una versión más antigua que la conocida se ignora (una repetición);
  una más nueva se escribe en local si la local no ha cambiado desde la última sincronización; si no, es un **conflicto**.

La regla para los conflictos es que **no se pierde nada**. Una nota, un documento o un chat conserva la versión local y escribe la otra al lado como
`<nombre> (from <dispositivo>).<ext>`, y se avisa al asistente en su siguiente turno. En los eventos del calendario gana la hora más tardía y el otro va a las `.versions` de la Agenda;
las notas de memoria conservan ambas. Una edición siempre gana a un borrado, y los borrados viajan como pequeñas marcas de borrado selladas.

### Olvidar un dispositivo {#forget}

`osyr sync forget <nombre>` sirve para un dispositivo perdido o regalado. Desde ese momento el servidor lo rechaza, y el dispositivo donde se ejecuta **cambia la clave**: una `K` nueva en la
época siguiente se envuelve para cada dispositivo que queda (`wrap_rotation`), y los elementos se sellan de nuevo con ella (`start_reseal`), de modo que el dispositivo olvidado no pueda leer lo que se
escriba después. Los demás dispositivos toman la clave nueva en su siguiente sincronización. Los datos que ya tenía, claro, siguen en él.

### Quién puede ejecutarla {#only-person}

Las órdenes son de la persona. `run` en `sync/cli.py` se niega con `USER_ONLY` cuando se llama con `--json` o desde dentro de una sesión de chat (`OSYR_CHAT_SESSION`),
y las que cambian quién participa se niegan sin una terminal. También se niega a ejecutarse como root (`NOT_AS_ROOT`).

## El servidor de sincronización {#server}

{{file:scripts/sync-server.py}} es un servidor en Python de biblioteca estándar (HTTP y SQLite) que «guarda los elementos cifrados de los dispositivos OSYR de una persona; no puede leerlos». Escucha
detrás de Apache, bajo `/osyr-sync/v1/`. Sus recursos, en `route`: `enroll`, `invite`, `changes`, `devices`, `pairing/<slot>`, `items/<name>`, `keys/<device>`.

- Un **espacio** es el almacén de una persona, con un límite de tamaño (`DEFAULT_QUOTA`, 2 GiB). El administrador crea uno en el servidor con `add-space`, que muestra el código de configuración una sola vez; `list-spaces` y `remove-space` son las otras
  dos órdenes de administración, que se ejecutan en el servidor y nunca por HTTP.
- Los tokens, los códigos de configuración y los de invitación se guardan solo como hashes SHA-256. Los códigos de configuración duran 7 días (`SETUP_TTL`), los de invitación 10 minutos (`INVITE_TTL`).
- Los códigos equivocados tienen un límite de frecuencia por dirección (`WRONG_PER_ADDRESS`) y en total (`WRONG_ALL`). Un elemento pesa como máximo 64 MiB (`MAX_ITEM`).
- El código de emparejamiento viaja en una cabecera (`X-Pair-Code`), no en la URL, porque las URL acaban en los registros del servidor web. No se registran nombres, tokens ni direcciones.
- Un cuerpo JSON se decodifica como UTF-8 estricto; uno que no lo es, o que anida más hondo de lo que Python puede analizar, es un `400`.

## `filekey.py`: secretos en reposo en el móvil {#filekey}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/filekey.py}} es una pequeña ayuda para la aplicación del móvil. En el ordenador, los archivos secretos de las llamadas y de la sincronización son archivos normales con modo 0600 en carpetas 0700, protegidos por el
cifrado del disco. La aplicación de Android añade una capa: da a cada programa Python una clave (guardada a su vez por el almacén de claves de Android) por la entrada estándar, y `set_key` hace que los
escritores de archivos secretos los sellen como `MAGIC || nonce || AES-256-GCM(...)`, con el nombre del archivo en los datos autenticados para que un archivo sellado no pueda ponerse en el lugar de otro. Sin clave
(el ordenador), `seal` y `open` no hacen nada y cada archivo queda byte a byte como antes. Cuando un archivo existe pero no se puede abrir, los lectores lanzan `Locked` y nunca lo tratan como «aún no hay archivo», así que nunca se
crea por error una identidad de llamada nueva ni claves de sincronización nuevas encima de un archivo bueno.

## Compartir archivos con un móvil {#share}

`osyr share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py}}) tiene tres formas:

| Orden | Qué hace |
| --- | --- |
| `osyr share <archivos...> [--minutes N]` | sirve los archivos; el móvil escanea un código QR y los descarga (varios archivos: un zip) |
| `osyr share receive [--minutes N]` | el móvil abre una página, elige archivos y los envía; llegan a `~/Downloads/phone` |
| `osyr share stop` | termina lo que se está compartiendo |

Por defecto son 10 minutos (`DEFAULT_MINUTES`), como máximo 60. Por qué HTTP simple y no HTTPS: un móvil muestra un aviso alarmante ante un certificado autofirmado (y enseña a la gente a ignorarlo), y no
existe ningún certificado público para una dirección de la red de casa. La cabecera de `share.py` enumera lo que lo hace seguro de todos modos.

### Los pasos {#share-steps}

1. **¿Dónde estoy?** `lan.current()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lan.py}}) encuentra la red de casa: una interfaz física (wifi o cable, nunca una VPN, un puente de contenedores ni el loopback) con una dirección IPv4 privada
   (10/8, 172.16/12, 192.168/16) en una subred no mayor que un /16. Una dirección pública se rechaza.
2. **Preguntar a la persona.** `start` hace una pregunta que nombra la red (el nombre de la wifi o «el cable») y cada archivo, con un token de confirmación. En el chat esta es la pregunta propia de la orden
   (`CONFIRM_REQUIRED`), que nunca se responde con «siempre». Los archivos secretos (`zones.hidden`: contraseñas, claves) se rechazan.
3. **Abrir los archivos una vez**, tras el sí (`Share`), y crear un **token aleatorio de 128 bits** (`secrets.token_urlsafe(16)`) que va en la dirección: `http://<dirección>:<puerto>/<token>/`. La dirección nunca corresponde a una ruta.
4. **Escuchar** solo en la dirección de la red de casa, en un puerto aleatorio (`Server`).
5. **Abrir el cortafuegos para ese puerto** con `osyr-share-port` (más abajo).
6. **Mostrar el código QR** en una ventana (`window_qr`) o en la terminal; la dirección pasa por un archivo o una tubería, nunca por la línea de órdenes.
7. **Servir** hasta la descarga, el límite de tiempo, Ctrl+C o `osyr share stop`; luego se cierran el puerto, la ventana y los archivos. Solo se responde a direcciones de la subred de casa (`allowed`); un token equivocado cuenta, y tras `BAD_MAX` (50) peticiones equivocadas se
   detiene (`PROBED`).

Recibir escribe solo en `~/Downloads/phone`, con un nombre limpiado que nunca sustituye a un archivo existente, y con límites: 4 GiB por archivo, 8 GiB en total, 500 archivos, y siempre queda libre `RECEIVE_KEEP_FREE` (1 GiB) en el disco.
El registro de herramientas guarda recuentos, tamaños y duraciones, nunca nombres, direcciones ni el token.

### Abrir un puerto del cortafuegos {#share-port}

El cortafuegos normalmente rechaza todo lo que entra ([[security-hardening]]). Compartir necesita un puerto abierto a la subred de casa. Eso requiere root, y la persona no debe necesitar una contraseña en cada envío, así que:

- {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-share}} permite a los miembros de `osyr-people` ejecutar `/usr/lib/osyr/osyr-share-port open *` y `close *` sin contraseña, y nada más. Su nombre va después de `wheel` a propósito: sudo usa la última regla que coincide.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-share-port}} se ejecuta como root y lo comprueba todo por sí mismo: el puerto es 1024-65535, los minutos 1-60; calcula la subred él mismo (nunca la toma de quien llama);
  abre un puerto solo si un proceso `osyr share` de la persona que ejecutó sudo (`SUDO_UID`) está **escuchando en él en ese momento** en la dirección de casa (lee `/proc/net/tcp` y luego qué proceso tiene ese socket);
  y nunca más de `MAX_OPEN` (2) puertos a la vez. Así ningún otro programa puede usarlo para abrir el cortafuegos.
- El puerto entra en el conjunto de [[glossary#nftables|nftables]] `share4` de la tabla `inet osyr` **con un tiempo límite** (los minutos más uno). Si se mata `osyr share`, el kernel cierra el puerto al acabar el tiempo. Recargar el cortafuegos vacía el conjunto.
  Cerrar no necesita comprobaciones, porque solo quita acceso.

## Lo que esto no hace {#limits}

- La sincronización oculta el **contenido**, no **que sincronizas**: el servidor ve cuántos elementos hay, sus tamaños, cuándo cambian y desde qué dirección. Los nombres de los elementos están ocultos.
- Un dispositivo que se sincronizó y luego se olvidó conserva lo que ya tenía.
- Compartir usa HTTP simple en la red de casa: alguien en la misma wifi que pueda observar el tráfico podría ver el archivo durante la descarga. El token, la descarga única y el límite de tiempo reducen lo que podría hacer.
- OSYR no sabe cuál es tu wifi: te lo pregunta cada vez.
