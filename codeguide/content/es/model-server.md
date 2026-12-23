---
id: model-server
title: El servidor del modelo local y su guardia
short: Servidor del modelo
summary: Cómo llama-server ejecuta el modelo local con su propia cuenta, por qué todos los programas llegan a él a través de osyr-llama-guard y cómo se eligen, descargan y miden los modelos.
commit: 9db4fdde
---

## Por qué existe esta pieza {#why}

El asistente ([[assistant]]) necesita un modelo de lenguaje, y OSYR ejecuta uno en el propio procesador del ordenador, para que nada de lo que escribes salga del ordenador. El modelo lo ejecuta **llama-server**, un programa del proyecto llama.cpp. Carga un archivo de modelo (un archivo `.gguf`) y responde por HTTP.

[[glossary#llama-server|llama-server]] se hizo para que lo ejecutara una persona en su propia máquina. Tal como se entrega, responde a cualquiera que se conecte, y guarda lo que ha leído en **ranuras** (una ranura es una conversación que recuerda, para no tener que leer otra vez el mismo texto). Su página `/slots` devuelve el texto de esas conversaciones, y otras páginas las guardan o las cargan. En un ordenador con varias personas ([[people-and-homes]]) eso es una fuga: el chat de una persona, con sus notas de memoria dentro, podría leerlo otra.

Por eso OSYR hace dos cosas. Ejecuta llama-server con una cuenta propia, sin red y sin vista de la carpeta personal de nadie, escuchando en un socket Unix privado. Y pone delante un programa pequeño, **osyr-llama-guard**, que es la única puerta. El resto de este capítulo muestra ambas cosas, luego los dos servidores más pequeños (visión y [[glossary#embedding|embeddings]]), y luego cómo se elige, descarga y mide un modelo.

## Arrancar el servidor: osyr-llama {#start}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-llama}} es un script de shell. Lee {{file:board/osyr/rootfs-overlay/etc/osyr/llama.conf}}, averigua las opciones y termina ejecutando `llama-server` (`exec`). Un solo script arranca tres servidores, elegidos por su primera palabra: ninguna (el modelo del agente), `vision` o `embed`.

Lo que decide, en orden:

1. **Qué modelo.** `MODEL` en `llama.conf` es o un nombre de archivo en `/usr/share/osyr/models` (el modelo de la imagen) o una ruta completa (uno descargado). La función `resolve` lo busca. Si falta el archivo, el script lo dice y toma el primer `.gguf` que encuentre que no sea un proyector de visión. El proyector (`MMPROJ`) es el archivo extra que permite a un modelo mirar imágenes.
2. **Cuánto contexto.** `CTX=auto` ejecuta {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/gguf.py}}. El contexto es cuántos tokens (trozos de palabra) puede mantener a la vista el modelo. `gguf.py` lee solo la cabecera del archivo del modelo (`metadata`), calcula cuántos bytes cuesta cada token en la caché (`model_info`) y elige lo que cabe en la RAM, tras guardar una reserva para el sistema (`auto_context`). Se limita a 16K tokens por debajo de 12 GiB de RAM y a 32K por encima (`RESERVE`, `COMPUTE`, `cap` en esa función). Si la llamada falla, el script usa 16384.
3. **Cuántos hilos.** Escribir la respuesta está limitado por la velocidad de la memoria, así que `THREADS=auto` es el número de núcleos físicos. Leer el prompt (`THREADS_BATCH=auto`) usa todos los hilos menos uno, para que el escritorio siga respondiendo. Un límite elegido por la persona (`CAP_THREADS` en `/etc/osyr/llama-threads.conf`) reduce ambos, y el perfil de batería (`/run/osyr/llama-power.conf`) puede reducirlos mientras está desenchufado.
4. **Procesador o tarjeta gráfica.** `GPU=off` (el valor por omisión) pasa `--device none`. Sin eso, llama-server usaría cualquier tarjeta que encuentre, y con una tarjeta integrada pequeña eso puede ser más lento que el procesador.
5. **Dos ranuras.** El servidor del agente se ejecuta con `-np 2 --kv-unified`: la ranura 0 es la del chat, la ranura 1 es para todo lo demás (mirar, diagnóstico, consejos, pruebas de hardware), de modo que una petición secundaria no borra el prompt ya leído del chat. Se usa un lote de 512 tokens (`BATCH`) porque llama-server solo nota una petición cancelada entre lotes; el comentario del script recoge la medición que hay detrás.
6. **Una plantilla de chat estable.** `stable_template` en `gguf.py` reescribe una línea de la plantilla de chat de Qwen, para que las respuestas anteriores se muestren siempre de la misma forma. Sin eso el comienzo del prompt cambia en cada mensaje y el modelo vuelve a leer toda la conversación.
7. **Prompt fijo guardado.** La parte fija del prompt del chat (instrucciones y herramientas) se puede guardar en disco y restaurar, para que el primer mensaje no espere a que se lea. El script lo permite solo cuando el ordenador tiene una persona (`one_person`): el prompt guardado contiene las notas de memoria de esa persona y vive fuera de su carpeta personal cifrada. Con más personas borra los archivos guardados, no da al servidor una carpeta donde guardar, y la guardia rechaza tanto guardar como restaurar. Cómo se nombran, se conservan y se usan los archivos está en [[model-server#saved-prompts]].

Todos los servidores reciben `--host <ruta del socket>` (un socket Unix, no un puerto) y `--cache-ram 0`. La segunda desactiva la caché de prompts en memoria del servidor, que comparten todas las peticiones y dejaría reutilizar el prompt de una persona para otra. Antes de enlazar, `fresh_socket` quita un socket dejado por un servidor que no terminó limpiamente.

## La cuenta y el sandbox {#units}

La unidad de systemd {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama.service}} ejecuta el script como `User=osyr-llama` con `DynamicUser=yes`: systemd crea la cuenta mientras el servicio funciona y no existe ningún archivo suyo en el disco. Las demás unidades de modelos usan el mismo nombre, así que son una sola cuenta, y esa cuenta es la única que puede abrir los sockets de los servidores.

Los ajustes de la unidad hacen que el servidor sea pequeño y ciego:

- `RuntimeDirectory=osyr-llama` con modo `0700` es la carpeta del socket, `/run/osyr-llama/llama.sock`. Solo esa cuenta puede entrar en ella.
- `RestrictAddressFamilies=AF_UNIX` e `IPAddressDeny=any`: el servidor no tiene red en absoluto.
- `ProtectSystem=strict` y `ProtectHome=tmpfs`: el sistema es de solo lectura y `/home` está oculta. Solo se muestra `/home/.osyr/models` (modelos descargados), en solo lectura (`BindReadOnlyPaths`).
- `DevicePolicy=closed` con `DeviceAllow=char-drm rw`: ningún dispositivo salvo los nodos de renderizado de las tarjetas gráficas, por si `GPU=on`.
- `Nice=5` y `OOMScoreAdjust=500`: el agente y el escritorio van primero, y si se acaba la memoria el kernel detiene el modelo, no tus archivos. El servicio se reinicia solo (`Restart=on-failure`). No se arranca al encender (véase «El modelo del agente a demanda»).

## La guardia: osyr-llama-guard {#guard}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-guard}} es un programa de Python sin más dependencias que la biblioteca estándar. Nadie más puede llegar a llama-server, así que todos los programas (el chat, las órdenes `osyr`, el indexador de documentos) se conectan a los sockets de la guardia en `/run/osyr-llama-guard/`. Esos sockets tienen modo `0666`: cualquiera puede conectarse, la guardia decide qué puede hacer. Systemd los crea y escucha en ellos ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.socket}}) y arranca la guardia en la primera conexión; un programa que se conecta antes de que la guardia funcione simplemente la espera.

La guardia tiene su propio sandbox ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.service}}): la misma cuenta, ninguna llamada al sistema más allá de las normales, `MemoryMax=512M`, sin capacidades. Lee peticiones de todos los programas locales, así que se le da el menor poder posible.

Lo que hace con cada petición (`Guard.route` y `Guard.take`, y `Server.handle` alrededor de ellas):

1. **Averigua quién pregunta por el kernel.** En un socket Unix lee `SO_PEERCRED` (`peer_uid_unix`): el kernel dice el número de usuario del programa que se conecta, y no se puede falsificar. El viejo puerto TCP `127.0.0.1:8083` sigue abierto en esta versión para programas escritos antes de la v0.60; allí la guardia encuentra al propietario de la conexión en `/proc/net/tcp` (`peer_uid_tcp`), y rechaza a root y a propietarios desconocidos. La unidad del socket dice que este puerto desaparece en la versión siguiente.
2. **Deja pasar solo las rutas que usa OSYR.** Las listas están en `multiuser.py` (`GUARD_PATHS`, `GUARD_GET_PATHS`): `/completion`, `/v1/chat/completions`, `/tokenize`, `/props`, `/health`, `/slots`, `/apply-template`, `/v1/models`. Todo lo demás se rechaza. También se rechazan las rutas con `%`, `//` o `/.`.
3. **Elige ella misma la ranura.** El cliente solo dice de qué clase es la petición, en la cabecera `X-OSYR-Slot` (`chat` o `side`; `slot_for` en `multiuser.py`). La guardia fija `id_slot` y quita `id_slot`, `slot_id`, `n` y `n_cmpl` de la petición, de modo que un programa no pueda llegar a otra ranura.
4. **Borra una ranura cuando cambia su usuario.** Si la persona que usa la ranura no es la que la usó la última vez, la guardia borra la ranura y envía la petición con `cache_prompt` en falso, para que el modelo lea desde el principio. Nada del prompt de A se reutiliza para B, y el tiempo de respuesta de B no dice nada del texto de A. Una ranura se queda con su último usuario durante `SLOT_HOLD_SECONDS` (10) después de una petición, para que peticiones diminutas no puedan hacer que cambie todo el rato.
5. **Oculta el texto de las ranuras.** `GET /slots` lo responde la propia guardia con solo `id` e `is_processing` (`slots_answer`).
6. **Limita el guardado.** Una ranura solo se puede guardar o restaurar en un ordenador de una sola persona, solo en un archivo con el nombre del número del que llama (`prefix-u<uid>-<hash>.bin` y, en la v0.72.0, `head-u<uid>-<hash>.bin`; `slot_file_ok`), y solo si quien llama fue el último en usar la ranura.
7. **Pone límites.** `MAX_CONNECTIONS` es 64 y `MAX_PER_UID` es 16, para que una persona no pueda ocupar todas las conexiones. Una petición debe llegar en `REQUEST_SECONDS` (60), un cuerpo puede tener como máximo `MAX_BODY` (48 MB), y un cliente que deja de leer durante `SEND_SECONDS` (30) se descarta; la conexión con llama-server se cierra, lo que detiene el trabajo en su siguiente lote.
8. **Escribe una línea en el journal** por petición: el número de usuario, el método, la ruta y el resultado. Nunca el contenido. Las peticiones correctas a `/health` y `/slots`, que los programas piden a menudo, no se escriben (`QUIET`).

:::why
La guardia existe porque el punto débil no es el modelo sino el servidor web que viene con él, que no se hizo para distinguir personas. Hacer privado a llama-server y poner delante un programa pequeño y estricto mantiene la regla en un código que OSYR posee: el kernel dice quién pregunta, y la guardia decide. La guardia también sigue funcionando si se sustituye llama-server por una versión más nueva.
:::

Cómo llegan los clientes: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/llamaclient.py}} da a los programas la URL `http://llama.osyr-guard`, un nombre que nunca se resuelve. Un pequeño manejador de urllib (`GuardHandler`) envía cualquier petición a ese nombre al socket Unix de la guardia en vez de a la red, así que el código que construye peticiones HTTP normales no tuvo que cambiar. `urlopen(..., kind="chat")` añade la cabecera de la ranura.

## Los prompts guardados {#saved-prompts}

Los archivos a los que apunta `--slot-save-path` son los estados guardados del prompt fijo del chat. Viven en `/var/cache/osyr-llama/slots`, en la carpeta de caché propia de la cuenta del modelo, y solo mientras el ordenador tiene una persona.

- **Nombres.** `warmup.slot_name` hace `prefix-u<uid>-<16 hex>.bin`: el número de la cuenta y luego un hash del archivo del modelo (nombre y tamaño), de la construcción de llama.cpp y del prompt. Un modelo nuevo, una construcción nueva o un prompt cambiado dan un nombre nuevo, así que nunca se carga un estado viejo para algo que no es. llama-server toma un nombre de archivo simple en una sola carpeta, por eso el número va en el nombre y no en una carpeta. En la v0.72.0 existe una segunda clase, `head-u<uid>-<hash>.bin`, el comienzo del prompt anterior a la primera herramienta de aplicación; la parte del chat está en [[assistant#saved-states]].
- **Qué se conserva.** En cada arranque, `osyr-llama` lista los archivos `.bin`, los más nuevos primero, y quita todos menos los 3 más nuevos de cada grupo (el grupo es el nombre sin su hash: `prefix-u<uid>`, `head-u<uid>`, y `prefix` para los nombres viejos sin número). Los prompts enteros y las cabezas se cuentan por separado, así que una avalancha de unos nunca desplaza a los otros.
- **Quién puede pedirlo.** La guardia acepta un `save` o `restore` solo para un nombre que `multiuser.slot_file_ok` dice que es del que llama: `SLOT_FILE_RE` permite `prefix` o `head`, luego `-u<uid>-`, 16 dígitos hex y `.bin`.
- **Las actualizaciones lo llevan.** Una imagen de sistema nueva empezaría sin prompt guardado, y leerlo puede llevar minutos en un portátil lento. `image.carry_llama_slot` copia el prefijo más nuevo y luego, solo si el prefijo se fue, la cabeza más nueva a la ranura nueva ([[updates#migrate]]).

:::note
**El parche** (v0.72.0). llama-server guarda *puntos de control del contexto* de una ranura: copias de su memoria al final de prompts anteriores. Tal como se entrega, los conservaba cuando el prompt de la ranura se sustituía por `/slots/N?action=restore`, por una restauración que falló (la ranura se vacía) o por un borrado. Una petición posterior cuyos tokens coincidían con el prompt nuevo más allá de un punto de control viejo podía cargar entonces la memoria de la secuencia que la ranura tenía antes. El parche {{dir:board/osyr/patches/llama-cpp}} (`0001-server-checkpoints-cleared-with-prompt.patch`, tres líneas añadidas `prompt.checkpoints.clear()` en `tools/server/server-context.cpp`) hace que los puntos de control se vayan con el prompt. `external.mk` lo aplica después de desempaquetar el código fuente (`LLAMA_CPP_POST_PATCH_HOOKS`, [[build-and-image#externalmk]]). El chat restaura prompts guardados en su ranura continuamente, así que lo necesita.
:::

## El modelo del agente a demanda {#on-demand}

El llama-server del agente **no se arranca al encender**, y no tiene un temporizador de inactividad propio (el «se detiene a los 10 min sin uso» de `llama.conf` habla del servidor de visión). Con un proveedor externo elegido, mantendría cargado un modelo de 2 GB para nada. Tres piezas pequeñas lo cargan cuando algo lo necesita y lo sueltan después.

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-wake}} es un programa que solo hace esto: responde a cada conexión con una línea, `ready`, cuando llama-server contesta a `/health`, y después mantiene la conexión. Corre mientras haya alguna conexión abierta y termina 600 segundos después de que se cierre la última (`Waker.idle`). Quien sostiene la conexión y envía `R` antes de cerrar dice que ha terminado, y si era el último, el programa termina pasados al menos 60 segundos (`MIN_KEEP`), de modo que el modelo se arranca como mucho una vez por minuto, sea cual sea la forma en que los programas se conectan y sueltan. Una cuenta puede sostener como mucho 8 conexiones (`MAX_PER_UID`, leída con `SO_PEERCRED`); la cuenta del propio modelo, la guardia, queda exenta. Si el programa está terminando justo cuando la guardia se conecta, no responde nada: la guardia lo intenta una vez más y después rechaza la petición con 503 en lugar de enviarla a un modelo que se detiene.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-wake.socket}} escucha en `/run/osyr-llama-guard/wake.sock`. Su servicio (`osyr-llama-wake.service`) tiene `Wants=osyr-llama.service`, mientras que `osyr-llama.service` tiene `StopWhenUnneeded=yes` y ninguna sección `[Install]`: el modelo corre exactamente mientras corre el programa de despertar.
- Quién se conecta: la guardia (`--wake`, `wake_model`), una vez por cada petición que necesita el modelo, y mantiene la conexión hasta que termina la respuesta; y, con el modelo local como proveedor elegido, el chat (`hold_model` en `osyr-chat`) y la barra de estado (`model_hold` en `osyr-status`) mediante `llamaclient.hold()`. La barra suelta la conexión cuando el proveedor pasa a ser uno externo, y entonces el modelo se detiene.

Lo que no lo despierta: `GET /slots` y `GET /health` con la cabecera `X-OSYR-Poll` (`urlopen(..., poll=True)`, que usa la barra). Se contestan con 502 mientras el modelo no corre y nunca sostienen una conexión con el programa de despertar, así que un programa que solo mira el modelo no puede mantenerlo cargado. Desde la v0.73.0 lo mismo vale para listar los proveedores: `osyr ai list` y `osyr ai status` le preguntan su nombre al modelo local solo cuando es el proveedor elegido o ya está corriendo, y la autoprueba del diagnóstico también solo mira (el comentario de `llama.conf` lista las excepciones que lo cargan a propósito: el traspaso al segundo modelo, la visión a demanda, `osyr ai advise` y el respaldo cuando no se llega al proveedor de fuera). Una tarea que debe quedarse en este ordenador (leer una pantalla con el modelo local, `osyr ai advise`) simplemente lo llama: la guardia lo despierta y 10 minutos después del último uso desaparece. `osyr ai local use` y el perfil de batería reinician el modelo solo si está corriendo (`try-restart`; `power.llama_busy` devuelve `None`), así que un modelo detenido no se arranca por un cambio; lee los ajustes nuevos cuando se cargue de nuevo.

:::why
Los servidores de visión y de embeddings ya se detenían solos, con su guardia esperando a que no hubiera conexiones. El modelo del agente no podía, porque la barra y el chat lo consultan todo el rato y su guardia está siempre ahí. Separar «alguien lo está usando» (una conexión sostenida) de «alguien solo lo mira» (un sondeo) es lo que permite que se detenga.
:::

## Los servidores de visión y de embeddings {#others}

Dos servidores más pequeños funcionan solo cuando hacen falta. Ambos siguen el mismo patrón: un socket en `/run/osyr-llama-guard/` en el que escucha systemd, un proceso de guardia con un rol y un servidor detrás en un socket privado. Cuando no ha habido conexiones durante un tiempo, la guardia sale y el servidor se detiene con ella (`StopWhenUnneeded=yes`), liberando la memoria.

| | Visión | Embeddings |
| --- | --- | --- |
| Lo usan | `/look` y `osyr ai look`: el modelo lee una captura de pantalla | la búsqueda de documentos (`osyr files search`) y su indexador |
| Lo arranca | `osyr-llama vision` | `osyr-llama embed` |
| Unidades | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision.service}}, su servicio proxy y su socket | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed.service}}, su servicio proxy y su socket |
| Modelo | el modelo del agente más su proyector | el primer `.gguf` de `/usr/share/osyr/models/embed` |
| Rol de la guardia | `--role vision`, sale tras 600 s inactiva | `--role embed`, sale tras 300 s inactiva |
| Rutas que deja pasar | `/completion`, `/v1/chat/completions`, `/health`, `/props` | `/v1/embeddings`, `/embeddings`, `/embedding`, `/tokenize`, `/health` |
| Ranuras | una, contexto 8192 | ninguna; cuatro pasajes a la vez, 2 hilos, nunca la tarjeta gráfica |

El servidor de visión existe para que el servidor del agente pueda seguir siendo pequeño. Con `VISION=ondemand` (el valor por omisión) el servidor del agente funciona sin el proyector; el servidor de visión solo lo carga cuando se usa `/look`. Los dos comparten el archivo del modelo en memoria (se lee con `mmap`), así que el segundo solo añade el proyector. El servicio de visión espera hasta que el servidor responde a `/health` antes de contar como arrancado (`ExecStartPost`), para que la guardia no pase una petición a un servidor que aún está cargando.

El servidor de embeddings convierte texto en vectores (listas de números que están cerca para textos de significado parecido), que es como la búsqueda de documentos encuentra pasajes. Funciona con la prioridad más baja (`Nice=19`, planificación en reposo), de modo que indexar en segundo plano nunca ralentiza a la persona ni al agente, y tiene una espera de arranque larga (300 s) porque con un procesador ocupado puede tardar minutos en cargar. Su guardia no borra ni elige ranuras: no tiene estado, y compartirlo es lo previsto.

## Elegir y descargar un modelo: osyr ai local {#models}

La imagen lleva un modelo pequeño. Uno más grande no cabe en la partición del sistema, así que los modelos descargados viven en `/home/.osyr/models`, que además sobrevive a las actualizaciones de imagen. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py}} es la orden `osyr ai local`:

| Orden | Qué hace |
| --- | --- |
| `list` | el modelo de la imagen (llamado `small`) y lo que se puede descargar; `*` marca el que está en uso |
| `get <id>` | descarga un modelo (solo administrador) |
| `use <id>` | escribe `MODEL` y `MMPROJ` en `llama.conf` y reinicia el servicio (solo administrador) |
| `remove <id>` | borra un modelo descargado que no está en uso |

La lista de modelos descargables es la tabla `CATALOG`: hoy una entrada, `large` (un modelo Qwen de 35 000 millones de parámetros, unos 23 GB). Cada archivo tiene su dirección, tamaño y `sha256`; la dirección está fijada a una revisión para que el archivo no pueda cambiar bajo la suma de comprobación. `ram_gb` es la memoria a partir de la cual se ofrece el modelo.

`get` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#get}}) comprueba primero el espacio libre, luego pide confirmación (un token `--confirm download-<id>`, para que el asistente no pueda iniciar una descarga de 23 GB sin que una persona esté de acuerdo). `fetch` descarga a un archivo `.part`, lo reanuda con una petición `Range` si la conexión se cae (8 intentos) y compara el `sha256` antes de renombrar el archivo. Una suma incorrecta borra el archivo (`MODEL_BAD_CHECKSUM`). `use` rechaza un modelo que necesite más memoria de la que tiene el ordenador, salvo que se dé `--force` (`MODEL_TOO_BIG`).

## Tarjeta gráfica y consejos {#gpu}

`osyr ai gpu on` (`gpu_set` en `models.py`) prueba la tarjeta gráfica y solo la conserva si es más rápida:

1. Lista las tarjetas que llama-server puede usar (`gpu_devices`, de `llama-server --list-devices`; AMD e Intel con Vulkan).
2. Toma la velocidad guardada del procesador, o la mide.
3. Escribe `GPU=on`, reinicia el modelo y lo espera (`wait_ready`).
4. Mide otra vez. Si la tarjeta no es más rápida para una petición sencilla (`GPU_SLOWER`), o el modelo no arranca, vuelve al procesador. `--keep` anula el primer caso.

Desde la v0.73.0, una medición que se encuentra con un modelo aún cargándose no se toma por un fallo de la tarjeta: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#measure_when_ready}} trata un 502, un 503 o una conexión rechazada o cerrada como «aún cargando», espera hasta que el modelo responde a `/health` (hasta 300 segundos) y mide otra vez, tres intentos en total. `osyr ai gpu off`, y la vuelta al procesador, esperan a que el modelo se cargue de nuevo solo cuando estaba corriendo antes (`is_loaded`), de modo que un modelo detenido no se arranca para nada; el `/gpu` del chat también espera antes de la pregunta siguiente ([[assistant#slash]]).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/advise.py}} es `osyr ai advise`. `machine` lee la memoria, las marcas del procesador (AVX2) y las tarjetas. `measure` envía una petición de unos 200 tokens a través de la guardia por la ranura secundaria y lee la velocidad de lectura y de escritura de las propias mediciones de tiempo de llama-server. `request_seconds` convierte las velocidades en la espera de «una petición sencilla» (350 tokens leídos, 100 escritos); hasta `FAST` (15 s) es cómodo y pasado `SLOW` (30 s) se recomienda un modelo en otra máquina. La función `advise` es pura: toma la máquina y la velocidad y devuelve las opciones (el modelo pequeño, el grande, un modelo en otra máquina) y la recomendada; no se cambia nada, la persona elige. La velocidad medida se guarda en el `ai-speed.json` de la persona, y la lectura por adelantado del chat ([[assistant]]) la usa.

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-gpu-probe}} es otra cosa: pregunta si la **pantalla** tiene un controlador 3D real (`osyr-session` lo llama antes de arrancar [[glossary#sway|sway]], mira [[login-and-session]]), para que sway no acabe dibujando con el procesador que necesita el modelo. No toca el servidor del modelo.

## Qué protege esto y qué no {#limits}

- Evita que los prompts de una persona lleguen a otra: mediante el propietario y el borrado de la ranura, el socket privado, el texto oculto de `/slots` y los nombres de prompt guardados por persona.
- No oculta que el modelo está ocupado: se muestra `is_processing`, y la petición de otra persona espera a la ranura.
- Hasta que desaparezca el puerto viejo, cualquier programa todavía puede conectarse a `127.0.0.1:8083`; la guardia aún lo distingue por el número de usuario, pero es una puerta más débil que el socket Unix.
