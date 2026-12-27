---
id: calls
title: "Llamadas: SIP, llamadas privadas, grupos y vídeo"
short: Llamadas
summary: Llamadas SIP con baresip, y llamadas privadas cifradas de extremo a extremo mediante un enlace: las claves en Python, el ayudante de medios en C++, el servidor de llamadas, el repetidor y el reenviador de grupos en Go.
commit: 8a9d9847
---

## Por qué existe esta pieza {#why}

OSYR puede hacer dos clases de llamada, y por dentro casi no tienen nada en común.

- **Las llamadas SIP** son llamadas telefónicas normales. [[glossary#sip|SIP]] es el protocolo estándar de los proveedores de telefonía por Internet. Añades una cuenta de tu proveedor, y OSYR puede llamar a números de teléfono y a direcciones `sip:` y recibir llamadas. El trabajo lo hace **baresip**, un pequeño programa SIP.
- **Las llamadas privadas** no necesitan número de teléfono ni cuenta. Llamas a una persona (o a un grupo de hasta ocho) mediante un enlace o un «timbre» en su OSYR. La voz está **cifrada de extremo a extremo**: las claves existen solo en los dos ordenadores, así que el servidor de llamadas que hay en medio solo presenta a los dos lados y no puede oír nada.

La segunda clase es donde está la mayor parte del código. La regla que hay detrás: no se confía en el servidor. Todo lo que pasa el servidor está sellado con claves que nunca ve, todo lo que guarda está en memoria, y una persona que recibe un enlace solo necesita un navegador web.

## Quién hace qué {#who}

| Parte | Lenguaje | Qué hace |
| --- | --- | --- |
| `osyr call` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/cli.py}} y los demás archivos de `osyr/call/`) | Python | las órdenes, el acuerdo de claves, la sesión de la llamada |
| **baresip**, **libre** | C | llamadas SIP ({{dir:package/baresip/}}, {{dir:package/libre/}}) |
| `osyr-call-rtc` ({{dir:package/osyr-call-rtc/}}) | C++ | el **ayudante de medios**: WebRTC con **libdatachannel**, voz Opus, vídeo VP8, sellado de cada fotograma |
| `osyr-call-capture`, `osyr-call-view` | C | la fuente de cámara y pantalla, y la ventana de vídeo ({{dir:package/osyr-call-capture/}}, {{dir:package/osyr-call-view/}}) |
| la página de llamada ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}}) | JavaScript | lo que abre un invitado en un navegador; el mismo protocolo que el de Python |
| {{file:scripts/call-server.py}} | Python | el servidor de llamadas: salas, buzones, long polling |
| `osyr-sfu` ({{dir:sfu/}}) | Go | el reenviador de las llamadas de grupo |
| un repetidor TURN (`coturn`) | (fuera de este repositorio) | pasa los medios de dos lados que no pueden alcanzarse directamente |

**WebRTC** es la forma estándar en que los navegadores envían voz y vídeo directamente entre dos ordenadores. **ICE** encuentra un camino entre ellos; **STUN** ayuda a un ordenador a conocer su dirección pública; **TURN** es un repetidor de último recurso cuando ningún camino directo funciona. {{dir:package/libdatachannel/}} construye la biblioteca [[glossary#webrtc|WebRTC]] (versión v0.23.2, desde git).

## Llamadas SIP: `osyr-calld` {#sip}

El programa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld}} ejecuta `daemon.main()` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/daemon.py}}. Es un servicio de usuario ({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call.service}}) que arranca solo si existe `~/.config/osyr/call/accounts.json` (`ConditionPathExists`), así que una persona sin cuenta no ejecuta nada.

- Escribe la configuración de [[glossary#baresip|baresip]] en la carpeta de ejecución (`baresip_config`): en memoria, modo 0700, **sin ninguna cuenta dentro**. Cada cuenta se le da a baresip por su socket de control con la orden `uanew`, contraseña incluida, de modo que la contraseña nunca se escribe fuera de `~/.config/osyr/call/secrets/`. La propia salida de baresip se tira porque puede imprimir números y direcciones.
- El socket de control es un **socket Unix**, nunca un puerto TCP. El módulo `ctrl_tcp` original de baresip solo escucha en TCP; `package/baresip/0001-ctrl_tcp-listen-on-a-unix-socket.patch` añade el socket Unix. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ctrl.py}} le habla en JSON dentro de netstrings.
- baresip usa solo los módulos listados en `BARESIP_MODULES` de `baresip.mk` (account, menu, ctrl_tcp, uuid, g711, opus, srtp, stun, ice, turn, pipewire, auconv, auresamp). Por omisión una cuenta usa TLS y se comprueba el certificado del proveedor (`sip_verify_server yes`); una cuenta añadida con `--plain` usa UDP sin cifrar, y la orden avisa de ello.
- Cuando se marca o se contesta una llamada SIP, el demonio arranca un cancelador de eco para la llamada (`mic_on`), usando {{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/call-echo-cancel.conf}}: el mismo archivo que el del modo conversación ([[voice]]) con otros nombres de nodo (`osyr-call-source`, `osyr-call-sink`). Si falta el cancelador, la llamada sigue con el micrófono y el altavoz predeterminados (con auriculares se evita el eco). Las llamadas privadas no arrancan este cancelador: el ayudante de medios graba y reproduce mediante el micrófono y el altavoz predeterminados.
- Una llamada entrante muestra un aviso y un tono de llamada que fabrica el propio demonio; **Super+Alt+A** contesta y **Super+Alt+H** cuelga. En el modo conversación, decir «answer» («contesta») también funciona, pero solo cuando no suena nada más (`other_audio_playing` en `cli.py`), para que un vídeo que diga la palabra no pueda contestar.
- Mientras una llamada usa el micrófono, el modo conversación lo suelta y vuelve después (`store.mic_busy`, `pause_talk`; mira [[voice]]).

**A quién se le pregunta.** Marcar nunca es silencioso. Un número de teléfono cuesta dinero, así que es de riesgo `spend`. Una dirección `sip:` es también `spend` cuando puede llegar a la red telefónica (un número como usuario, el propio servidor de la cuenta, una dirección dada por número); solo un usuario que no es un número en otro dominio es `send` (`classify` en `store.py`). Ambos preguntan cada vez. `op_dial` comprueba otra vez que la petición lleve el token que solo produce un sí en el chat o en el terminal (`store.token`); sin él la respuesta es `CALL_NOT_CONFIRMED`. La contraseña de una cuenta se escribe en un prompt del terminal y nunca pasa por un argumento ni por el chat. Mira [[guards]] para la idea general de a quién se le pregunta, y {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/contacts.py}} para saber cómo «Ana» se convierte en un número o una dirección (la aplicación Contactos, o archivos vCard en `~/Contacts`).

Lo que se guarda se describe al principio de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/store.py}}: las cuentas y el historial están en la propia carpeta de la persona (`~/.config/osyr`, `~/.local/share/osyr`), que las herramientas del asistente no leen. El registro de herramientas solo tiene códigos y duraciones, nunca un número ni un nombre. Añadir una línea al historial (`add_history`) se hace bajo un cerrojo: los dos lados de una
llamada y el vigilante del correo pueden escribir casi a la vez, en hilos de un mismo proceso o en dos procesos de la
misma persona, y el archivo se reescribe entero. Por eso la lectura, la línea nueva y la escritura van bajo un cerrojo
del proceso (`_HISTORY_LOCK`) y un `flock` de la carpeta; donde `flock` no está disponible, el cerrojo del proceso es todo lo que hay.

## Llamadas privadas: el enlace {#link}

`osyr call private <contacto>` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}) hace esto, en orden:

1. Encuentra el contacto (debe ser exactamente uno) y elige el camino (`route`): un **timbre** si el contacto tiene una tarjeta de llamada de OSYR, y si no un **enlace por correo** a su dirección (`--ring` y `--mail` fuerzan uno; con varias direcciones la respuesta es `CALL_AMBIGUOUS` y `--email` elige una).
2. Pregunta a la persona (riesgo `send`), nombrando el contacto y la dirección. El enlace nunca está en la pregunta. En un terminal la orden pregunta ella misma; en el chat, pregunta el chat y devuelve un token.
3. Crea una **sala** en el servidor de llamadas (`make_room` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}). El secreto de la sala `s` son 32 bytes aleatorios. El **enlace** es la dirección de la página seguida de `#v1.` y `s` en base64url. Todo lo que va después de `#` se queda en el navegador: nunca se envía al servidor.
4. Envía el enlace por correo mediante la aplicación Correo (`send_link_mail`), o un timbre (más abajo).
5. Arranca la propia llamada en un **proceso aparte** (`start_session`): el secreto pasa por su entrada estándar, nunca por su línea de órdenes. Ese proceso es `private._main_session`, que mantiene una `Session` hasta que termina la llamada.

El servidor no recibe el secreto. A partir de `s`, ambos lados derivan con HKDF (`derive_link` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py#derive_link}}): el id de la **sala**, un secreto de **unión** (el servidor guarda solo su SHA-256, así que puede distinguir a un invitado real de alguien que adivina) y una clave compartida de antemano (`psk`) que entra en el acuerdo de claves. Una sala que nadie abre vive como máximo `DEFAULT_TTL` (3600 s); una vez que alguien se une, 4 horas como máximo; y un enlace usado no se puede volver a usar (el servidor guarda una marca, un hash).

Crear una sala le cuesta al que llama una pequeña **prueba de trabajo**: el servidor da un desafío y el que llama encuentra un valor numérico tal que el SHA-256 de un prefijo fijo, el desafío, el id de la sala y ese valor empieza por `POW_BITS` (16) bits a cero (`solve_pow`). Frena las inundaciones; los límites del servidor son la defensa real.

## Llamadas privadas: el acuerdo de claves {#handshake}

Esto se ejecuta en Python para OSYR ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}} llamando a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}) y en JavaScript en la página ({{file:board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js}}); los dos dan los mismos bytes, y las pruebas los comparan. El principio de `callcrypto.js` es la definición exacta. Los dos lados son **a** (el que llama, que creó la sala) y **b** (el invitado). Los mensajes viajan por el servidor como blobs opacos, en este orden:

1. **b** envía un **commit**: el SHA-256 de un número aleatorio de 32 bytes `nB` (`commit_of`). Aún no muestra `nB`.
2. **a** responde **hello**: una clave pública **X-Wing** nueva y su cadena de capacidades (`CAPS` es solo `codec=opus`, así que nada distingue a OSYR de un navegador). [[glossary#x-wing|X-Wing]] es un intercambio de claves que combina X25519 con ML-KEM-768, un esquema poscuántico, para que las llamadas grabadas sigan a salvo incluso si llegan los ordenadores cuánticos.
3. **b** encapsula un secreto para esa clave y envía **reveal**: `nB` y el texto cifrado. Envía también su **confirm**.
4. **a** comprueba que `nB` coincide con el commit, desencapsula y envía su **confirm**.
5. Ambos calculan el **hash de la transcripción** de todo lo dicho y, a partir del secreto compartido, la `psk` y la transcripción, derivan seis valores (`key_schedule`): una clave para la señalización (`sig`), una clave y una sal de medios para cada dirección y una clave de confirmación. Un confirm es un HMAC sobre la transcripción; si no coincide, el acuerdo falla (`NotSecure`).

Comprometerse con `nB` antes de ver la clave impide que cualquiera de los dos lados dirija el **código de comprobación**. El código son cuatro imágenes (emojis) elegidas a partir de un hash de la sala, la clave pública y `nB` (`sas_of`, seis bits cada una de las 64 de `SAS_EMOJI`). Ambas pantallas las muestran, y las dos personas las dicen en voz alta: si difieren, hay alguien en medio, y cuelgan. OSYR además las lee con la voz, solo en este ordenador (`osyr call say-code`).

Después de esto, toda la señalización (las ofertas y respuestas de WebRTC y los candidatos de red) va **sellada** con AES-256-GCM bajo `sig`, con un contador por lado (`seal_signal`): el servidor ve solo más blobs opacos. Los mensajes llevan un primer byte, `0x01` para el acuerdo y `0x02` para uno sellado (`_on_blob` en `rtc.py`).

## Llamadas privadas: el ayudante de medios {#helper}

Python hace las claves; un programa aparte hace el sonido. Por qué: los medios deben pasar por una pila WebRTC real, y las claves deben estar en un proceso pequeño y endurecido. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#RtcHelper}} arranca `osyr-call-rtc` y habla con él con un objeto JSON por línea en su entrada y salida estándar (el protocolo está escrito al principio de `package/osyr-call-rtc/src/main.cpp`). El ayudante nunca ve el secreto del enlace; recibe solo las dos claves de medios, con `give_keys`, por su entrada estándar. Sus primeros pasos son `no_new_privs`, sin volcado de memoria (un volcado contendría las claves) y límites de descriptores y de memoria.

Cada fotograma de voz se sella con AES-256-GCM con la clave de la dirección antes de enviarse (`FrameSealer` en `callcrypto.py`, igual en el ayudante y en la página): una cabecera con el contador, y luego el fotograma rellenado hasta un múltiplo de 128 bytes, de modo que cada fotograma de voz tiene el mismo tamaño en el cable. La clave se renueva cada `FRAME_RATCHET` (2^20) fotogramas, y el receptor rechaza contadores repetidos o viejos (`REPLAY_WINDOW`, 128). Un fotograma que no se puede sellar no se envía.

La **guardia**: el ayudante sustituye el micrófono por silencio hasta que ha sellado y enviado algunos fotogramas y ha recibido al menos un fotograma sellado del otro lado; si eso no ha ocurrido 3 segundos después de «connected» (`GUARD_MS` en `main.cpp`), la llamada se detiene con `no_frames`. Python lo comprueba otra vez (`GUARD_S`, 5 s). La persona ve el código `NOT_PRIVATE`. De este modo una construcción en la que el sellado no hace nada en silencio no puede hacer una llamada sin protección.

Si el camino de red se rompe (por ejemplo cambia el wifi), ambos lados intentan crear una conexión nueva (un **tramo**, *leg*) durante hasta `RECONNECT_S` (45 s), con las mismas claves y contadores, antes de que la llamada termine con `CONNECTION_LOST`.

## TURN {#turn}

No siempre existe un camino directo. Una vez acordadas las claves, `Peer._start_media` pide al servidor credenciales de corta vida (`turn.cred`) y da también al ayudante la dirección del repetidor. El repetidor solo pasa fotogramas sellados. El servidor [[glossary#stun|STUN]] predeterminado es `stun:stun.cloudflare.com:3478` (`DEFAULT_STUN`); la persona puede cambiarlo en `~/.config/osyr/call/private.json` (`settings`).

## Timbres, tarjetas e identidad {#rings}

Un enlace por correo sirve para cualquiera. Para otro OSYR hay una forma más agradable, la **tarjeta de llamada** (`osyr call card`): una clave X-Wing de larga duración y un **buzón** en el servidor (un id aleatorio). La cadena de la tarjeta empieza por `osyr-call-card:v1.`; se la das a las personas que pueden hacerte sonar (o viene de la aplicación Contactos). `osyr call private` hace entonces `box.ring`: el secreto de la sala, sellado con la clave de la tarjeta (`ring_seal`), se deja en el buzón. El servicio {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call-ring.service}} (apagado hasta que la persona lo active; `osyr-calld-ring`) mantiene un long poll sobre el buzón (`Listener`), abre cada timbre, ignora las repeticiones y los timbres viejos, y muestra un aviso. Tienes `RING_ANSWER_S` (40 s) para contestar.

Un timbre que demuestra la clave de la tarjeta de quien llama da a la llamada una **comprobación de identidad**: cada lado envía al otro un texto cifrado para la clave de su tarjeta y luego un MAC que solo puede calcular quien tiene la clave (`_on_identity`); los medios solo empiezan cuando es correcto, y la llamada termina con `IDENTITY_FAILED` si la prueba no llega dentro de `ID_S` (15 s). Una vez que la persona ha comparado las cuatro imágenes con ese contacto, `osyr call verify` hace que el contacto quede **verificado** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/trust.py}}): la llamada siguiente con la misma clave no necesita comparar; si la clave cambia, queda un aviso hasta que comparen otra vez.

Una llamada también puede terminar antes de que se acepte la prueba del otro lado (`close_out` en `private.py`). En un timbre de tarjeta, una vez que existen las claves: una prueba errónea o tardía, o cualquier otra cosa incorrecta que llegue antes (una prueba mal formada, un mensaje sellado que no se abre: `NOT_SECURE`), da el aviso de que el otro lado no pudo demostrar quién es. Una conexión perdida se comunica junto con «La llamada con {who} terminó antes de comprobar quién era.» Si cuelgas tú, el aviso es el de siempre. Cualquier otro final, por ejemplo que el otro lado cuelgue primero, da solo esa frase, sin acusar a nadie. Un timbre por correo la da termine como termine la llamada. Una llamada que termina antes de que existan las claves da el aviso habitual.

Una persona puede tener también un **enlace personal** (`osyr call mylink`, enlaces `r2.`): una dirección estable que cualquiera puede abrir en un navegador para hacerla sonar. La página crea una sala nueva y hace sonar el buzón del propietario (`link.ring`). El propietario puede fijarle un horario, y un timbre que llega fuera de horario se rechaza.

El asistente nunca ve un enlace, una tarjeta, un código de comprobación ni una dirección: solo se muestran a una persona en un terminal (y se ponen en el portapapeles marcados como sensibles). El asistente puede saber que una llamada se inició, terminó o falló, con un código.

## Modo timbre: sonar con una invitación por correo {#ring-mode}

Un timbre de tarjeta exige que quien llama tenga la tarjeta de quien recibe. El **modo timbre** da el mismo resultado («suena como un teléfono») para un
enlace de llamada que llega **por correo**, pero solo si viene de un **contacto verificado**. Está apagado hasta que la persona lo enciende y funciona en cuatro pasos. El diseño y su revisión están en
`docs/CALLS-PLAN.md`, apartado 5.10.

1. **Un secreto entre dos titulares de tarjeta.** Al final de una llamada con tarjeta, los dos lados pueden calcular una **clave de timbre del par** (`Peer.pair_ring_key` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}): un HKDF de los dos
   acuerdos de claves de esa llamada y de las dos claves públicas, de modo que nadie más puede conocerla y es nueva en cada llamada. Una sesión la guarda solo para una tarjeta **verificada** (`Session.keep_pair_key`, al instante si el
   contacto ya está verificado, y si no cuando la persona confirma las cuatro imágenes). Vive en `~/.config/osyr/call/secrets/pairkeys.json` (0600), las 3 más recientes por tarjeta, y desaparece cuando desaparece la verificación:
   `osyr call unverify`, una clave cambiada, una tarjeta sustituida (`trust.remember_pair`, todo bajo un mismo cerrojo, `locked` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ringkey.py}}; las claves se borran *antes* que la marca).
2. **La etiqueta.** Cuando `osyr call private` envía un enlace por correo a un contacto verificado, calcula además una cabecera `X-OSYR-Ring` por cada tarjeta de ese contacto que tenga clave de par (como mucho 4; `ring_tag_make`): el id corto
   de la clave, la hora, voz o vídeo, y un MAC sobre la sala, la dirección del destinatario y las huellas de las dos tarjetas en el orden remitente-destinatario (una etiqueta nunca se comprueba al revés). Las varias tarjetas vienen de la función
   **varias tarjetas por contacto**: un contacto tiene una tarjeta principal y hasta 3 más, una por cada otro dispositivo (`osyr call card save --device`, solo de la persona, en una terminal; `trust.ring_cards` lista las verificadas). `card devices`, `card remove` y `card save --device` encuentran el contacto con {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#contact_name}}: un nombre que ya da nombre a una tarjeta, un dispositivo o una marca de verificado se usa tal cual; si no, basta un nombre de pila cuando coincide un solo contacto, varias coincidencias se rechazan (nunca se adivina) y no se renombra ni se une nada guardado. Las etiquetas
   llegan a Mail en el `_meta` de la petición, nunca como argumento, así que ni una palabra de una orden ni el asistente pueden poner una cabecera, y Mail rechaza una etiqueta que no cumpla el patrón estricto ([[falken-apps#host]]).
   `--video` hace la misma invitación para una videollamada.
3. **El vigilante.** `osyr call mailring on` (solo de la persona, en una terminal: muestra lo que va a pasar, pregunta y ofrece horas de silencio) escribe `~/.config/osyr/call/mailring.json` y activa la unidad de usuario
   {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-mail-ring.service}}, que ejecuta {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-mail-ring}} (no volcable, sin archivo core, con límite de memoria). Es una segunda conexión IMAP a la propia cuenta de Mail de la persona, de solo lectura en INBOX, que espera con IDLE y
   **no marca, mueve ni borra nada**. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailringcli.py#on_cmd}} es la orden; el asistente puede ejecutar `status`, `off` y todo lo que haga el dispositivo más silencioso, y recibe `USER_ONLY` para lo que lo haga sonar más.
4. **Las comprobaciones y luego el timbre.** Por cada correo nuevo, `Watcher._consider` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailring.py#Watcher}} sigue un orden fijo y se detiene en el primer «no»: la forma de la etiqueta; su id de clave entre las claves de par de este dispositivo; exactamente un enlace
   de llamada del servidor configurado en la parte de texto plano; el MAC (`ring_tag_check`); que la tarjeta sea **ahora** una tarjeta verificada de un contacto; la hora de la etiqueta frente a la fecha del proveedor; un registro persistente de salas ya vistas;
   frescura (3 minutos); límites (3 por contacto en 10 minutos, 12 por hora en total); silencio y horas de silencio; y solo entonces **`room.peek`**, con un presupuesto, para que una avalancha de correos viejos no gaste los límites del servidor.
   Si la sala está `gone` (quien llamaba colgó, o contestó otro dispositivo de la persona) no suena nada. Si pasa todo, el vigilante entrega el timbre al escuchador de tarjeta de [[calls#rings]] por su socket de control (`ring_mail`; el escuchador comprueba
   el id de usuario del otro lado, la tarjeta y la hora otra vez, y toma el nombre de los contactos, nunca del correo), o ejecuta uno propio. Mientras suena, hace `peek` cada 3 segundos. Luego la llamada es una llamada privada normal y hace la prueba
   de identidad de la tarjeta; solo una prueba que **llegó mal** borra las claves de par. Lo que no suena se convierte en un aviso discreto de «llamada perdida» y una línea en el historial.

Todo lo que envía un servidor de correo hostil se trata como no fiable: los literales de más de 64 KB o más de 4 MB para una respuesta cortan la conexión (`mailring._guard`), un correo que no puede leer se salta, nada de lo que diga un servidor termina el vigilante, y las esperas de
reconexión crecen de 30 segundos a 15 minutos. Con varias personas en un ordenador solo suena para la persona con sesión abierta (es una unidad de usuario); las invitaciones de las demás siguen siendo correos y pasan a llamadas perdidas cuando inician sesión. Lo que puede ver el
proveedor de correo está en el texto de consentimiento, `MAILRING_WORDS` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py}}, y en la ayuda.

## El servidor de llamadas {#server}

{{file:scripts/call-server.py}} es el servidor. «Solo presenta a dos lados»: un servidor HTTP de Python de la biblioteca estándar con una sola URL, `POST /api/v1`, que toma un objeto JSON con un `op`. Los ids nunca aparecen en el registro de un servidor web. Las operaciones principales, tal como las lista su cabecera:

| Op | Significado |
| --- | --- |
| `pow.challenge` | un desafío nuevo de prueba de trabajo |
| `room.create`, `room.join` | crear una sala (lado a), o unirse con el secreto de unión (lado b, una vez) |
| `room.send`, `room.recv` | pasar un blob al otro lado; `recv` es un long poll (responde a los 25 s sin nada) |
| `room.peek` | solo lectura: ¿la sala del enlace sigue esperando a su invitado (`waiting`) o no (`gone`)? Lo usa el modo timbre |
| `room.end` | terminar la sala; se olvida 10 s después |
| `turn.cred` | credenciales TURN de corta vida para los dos lados de una sala activa |
| `box.open`, `box.ring`, `box.wait` | buzones para timbres |
| `link.set`, `link.get`, `link.ring`, `link.off` | el enlace personal |
| `group.*` | salas de grupo: llamar a la puerta, admitir, enviar, recibir, ticket de sfu |

Todo vive en memoria y no se escribe nada en disco. Los límites de bytes y de tiempo (`MAX_BYTES`, límites por dirección) rechazan antes de que se acabe la memoria. El cuerpo debe ser UTF-8 estricto, y `json_depth` ({{file:scripts/call-server.py#json_depth}}) rechaza el JSON anidado a más de `MAX_DEPTH` (32) niveles antes de analizarlo: toda petición es un objeto plano, y con Python 3.12 un anidamiento profundo tumbaba el servidor entero en la pila pequeña de un hilo de petición. Una prueba incorrecta recibe `gone`, la misma respuesta que una sala que falta, para que la respuesta no le diga a nadie qué salas existen. Cómo se instala en ccmai.org lo describen {{file:scripts/osyr-call.service}} (su propia cuenta, sin `/home`, límite de memoria) y {{file:scripts/osyr-call-apache.conf}} (Apache pasa `/api/` y `/sfu/`); queda fuera de este capítulo.

## La página {#page}

{{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}} es lo que abre un invitado: `call.html`, `call.js`, `callcrypto.js` y los workers, con las bibliotecas de criptografía noble incluidas en `vendor/` (sus hashes en `vendor/HASHES`). No se carga nada de fuera. El secreto del enlace se lee solo del fragmento de la dirección. No se podía confiar en la propia transformación de audio de WebKit en el escritorio de OSYR (la cabecera de `rtc.py` dice que WPE WebKit no tiene Encoded Transform que funcione), y por eso OSYR usa el ayudante en vez de la página para sus propias llamadas.

{{file:scripts/call-page-pin.py}} fija la página: escribe en `call.html` un import map con el SHA-384 de cada módulo de JavaScript que importa la página (los module workers no tienen import map, así que `transform-worker.js` y lo que importa no quedan cubiertos), y escribe `csp.txt`, la cabecera Content-Security-Policy con el SHA-256 de ese mapa en línea y sin permitir ningún otro script en línea. La prueba de la página lo ejecuta con `--check`.

## Vídeo y compartir pantalla {#video}

Las llamadas privadas pueden llevar una cámara y una pantalla compartida, como vídeo VP8, sellado por fotograma igual que la voz. El ayudante lo envía y lo recibe pero **nunca decodifica** el vídeo del otro lado: pasa los fotogramas abiertos, aún codificados, a `osyr-call-view`, que los decodifica en su propio sandbox (`media.py`). `osyr-call-capture` lee la cámara o la pantalla y da fotogramas en bruto al ayudante mediante un descriptor de archivo. La cámara está protegida: el programa de captura no abre nada hasta que se le da una palabra de un solo uso, y eso solo se da después de que la barra haya dibujado «CAM call» (si no, `CAMERA_NO_INDICATOR`). Compartir la pantalla entera envía fotogramas negros mientras haya una ventana privada (el almacén de contraseñas) en pantalla, y se avisa a la persona. Las órdenes son `osyr call camera on|off` y `osyr call share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/videocli.py}}); encender una cámara es siempre un acto propio de la persona.

## La ventana de la llamada {#window}

`osyr call window` muestra la llamada hasta que termina; `h` cuelga y `m` silencia
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#window_main}}). Desde la v0.76.0 una respuesta solo cuenta
para la pregunta que estaba en pantalla cuando se pulsó la tecla: `y` para verificar y, en un grupo, `a` (admitir), `d` (rechazar),
`r N` o `q N` (quitar). Cuando cambia sobre quién o sobre qué se pregunta, lo que se escribió antes se descarta como respuesta (se
lee, no se borra del búfer, así que nunca se pierde un colgar o un silenciar), y mientras sigan llegando teclas nada contesta todavía la
pregunta nueva.
Un pegado se descarta entero y nunca contesta las preguntas de la ventana ni vale como `h` o `m`; la ventana avisa de que no lo ha tomado.

## Llamadas de grupo {#group}

Una llamada de grupo privada tiene hasta 8 personas. `osyr call group` (en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcli.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/group.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/grouppeer.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcrypto.py}}) crea una sala de grupo; a los contactos se les hace sonar con un ticket de un solo uso, y cualquier otra persona con el enlace del grupo **llama a la puerta** y espera en una sala de espera hasta que el anfitrión la admite (`admit`, `deny`, `remove`, `lock`). Cada par de miembros hace el acuerdo anterior; la voz se sella con **claves de emisor** que cambian (épocas) cuando alguien se une o se va. Cuando el servidor de llamadas tiene un reenviador, todos los grupos lo usan desde el principio y nunca vuelven atrás; hasta `SFU_MAX` = 8 personas. Sin uno, cada par de miembros tiene su propia conexión (una «malla»), siempre a través del repetidor [[glossary#turn-relay|TURN]], nunca por un camino directo (sin repetidor significa `no_relay`), y caben como máximo `MAX` = 4.

El reenviador, **osyr-sfu** ({{dir:sfu/}}, escrito en Go con la biblioteca WebRTC Pion), recibe los fotogramas sellados de cada miembro y los reenvía a los demás. No tiene ninguna clave y no abre nada; no decodifica, no mezcla ni elige a quién habla. Cada miembro tiene una conexión con él. El servidor de llamadas da a un miembro admitido un ticket de 60 segundos (`group.sfu`) y le dice al reenviador cuándo se va alguien (una expulsión) o renueva cada dos minutos el arrendamiento de cada miembro presente; una conexión no renovada a tiempo se cierra. En `consent.go`, el reenviador envía medios a una dirección solo mientras esa dirección sigue respondiendo a sus propias comprobaciones, de modo que un miembro no pueda hacerle enviar una inundación a un desconocido. La unidad de systemd del reenviador es `sfu/deploy/osyr-sfu.service`.

## Lo que esto no hace {#limits}

- El servidor de llamadas y el repetidor ven **quién habla con quién, cuándo y cuánto** (direcciones y tamaños), no lo que se dice.
- El código de comprobación solo protege si las dos personas lo comparan de verdad. Un contacto verificado no lo necesita otra vez.
- Un timbre o una llamada SIP llegan solo mientras funciona el servicio correspondiente: `osyr-call.service` necesita una cuenta, y `osyr-call-ring.service` y `osyr-mail-ring.service` están apagados hasta que la persona los active (`osyr call mailring on` activa el segundo).
- La voz es Opus a una tasa fija y los fotogramas se rellenan, así que las longitudes dicen poco, pero el repetidor aún puede ver el ritmo de una conversación.
