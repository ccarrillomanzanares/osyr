---
id: voice
title: "La voz: escuchar, hablar y conversar"
short: Voz
summary: Pulsar para hablar, el dictado y la conversación con las manos libres: grabar con PipeWire, Cohere Transcribe 2.0 Nano (ejecutado por el servidor de llama.cpp) para las palabras y las voces de Piper mediante sherpa-onnx para las respuestas.
commit: 9db4fdde
---

## Por qué existe esta pieza {#why}

OSYR está pensado para personas que quizá no quieran escribir. Por eso se puede hablar con el asistente y él puede responder hablando. Dos reglas dan forma a todo el código:

- **La voz nunca sale del ordenador.** El reconocimiento (de sonido a texto) y la síntesis (de texto a sonido) funcionan siempre en local, también cuando el modelo del chat es un proveedor de fuera: a él solo va el texto (mira la cabecera de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}}). El audio no se guarda.
- **Tiene que funcionar en un ordenador lento y viejo.** Gran parte del código trata de no dejar sin recursos a un procesador de cuatro núcleos: una transcripción a la vez, modelos que se mantienen cargados, prioridades bajas, medir el ordenador y elegir una forma más ligera.

Hay tres formas de hablar, y una forma de escuchar la respuesta.

| Forma | Cómo se empieza | Qué pasa con tus palabras |
| --- | --- | --- |
| Pulsar para hablar | mantén **Super+Espacio**, habla, suelta | el texto va al chat abierto como si lo hubieras escrito |
| Dictado | mantén **Super+Ctrl+Espacio**, habla, suelta | el texto se escribe en la ventana que tiene el foco |
| Conversación | **Super+Alt+Espacio**, o `/talk` en el chat | manos libres: el chat escucha todo el rato y responde en voz alta |
| (el `/voice` del chat) | escribe `/voice`, habla, pulsa Enter | como pulsar para hablar, pero graba hasta Enter |

Las tres teclas se fijan en {{file:board/osyr/rootfs-overlay/etc/sway/config}} y todas llaman al programa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} (mira [[desktop]] para saber cómo asigna teclas [[glossary#sway|sway]]). Funcionan sobre cualquier ventana, sin ir al chat; una cuarta tecla, Super+A, abre un prompt flotante para una persona que no puede hablar ni oír. Lo que el asistente hace con la ventana de delante, y ese prompt, están en [[voice-anywhere]].

## Las piezas {#pieces}

| Pieza | Qué es |
| --- | --- |
| **PipeWire** | el servidor de sonido del sistema. Toda grabación y reproducción pasa por él (`pw-record`, `pw-play`). |
| **Cohere Transcribe 2.0 Nano**, ejecutado por `asr-server` | convierte la voz en texto. El servidor es el `llama-server` v1.2.0 de llama.cpp, construido por {{dir:package/llama-cpp-asr/}} e instalado como `/opt/asr/bin/asr-server`. El modelo son dos archivos en `/usr/share/osyr/models/stt`: el decodificador (Q4_K_M, 54 MB) y el codificador de audio (`mmproj-*.gguf`, 383 MB). Licencia: Apache-2.0. |
| Voces **Piper**, ejecutadas por **sherpa-onnx** | convierten el texto en habla natural. Construido por {{dir:package/sherpa-onnx/}}, que instala solo el programa `sherpa-onnx-offline-tts` y su biblioteca. |
| **espeak** | una voz pequeña y robótica: el respaldo para un idioma sin voz de Piper, y la voz «rápida». |
| **Cancelador de eco** | un módulo de PipeWire que quita la propia voz del asistente de lo que oye el micrófono. |

Dos paquetes solo hacen que funcione el hardware: {{dir:package/sof-bin/}} instala el firmware de audio de Intel (SOF) en `/lib/firmware/intel`, y {{dir:package/alsa-ucm-conf/}} instala los perfiles UCM de ALSA (las descripciones que dicen al sistema cómo está cableado el chip de sonido de un portátil). Sin ellos algunos ordenadores no muestran micrófono.

El reconocedor no lleva ningún parche. El paquete {{dir:package/llama-cpp-asr/}} construye solo el servidor (`--target llama-server`), en la CPU, con su propia copia de ggml (la biblioteca que hace las cuentas) y todas las variantes de CPU en `/opt/asr/lib`, de modo que una misma imagen sirve en un procesador viejo y en uno nuevo. Es un segundo llama.cpp porque el del asistente es más antiguo (mira [[model-server]]) y Cohere Transcribe necesita la v1.2.0; sus bibliotecas chocarían con las del asistente en `/usr/lib`, así que tiene su propia carpeta. Su construcción deja fuera la página web, las descargas, HTTPS y los subprocesos. En ejecución, `talk.asr_argv()` lo arranca con `--host` apuntando a un socket Unix, `--no-webui --no-slots --offline` y una petición a la vez (`-np 1`), y `talk.asr_env()` le da un entorno limpio (llama.cpp lee opciones de variables `LLAMA_ARG_*`). El socket se crea con modo 0600, en una carpeta 0700, de modo que ningún otro usuario ni página web puede llegar a él. El servidor arranca además con una puntuación OOM de 500 (`STT_OOM_ADJ`), de modo que cuando se acaba la memoria cae antes que la sesión de la persona, como el modelo del asistente.

El modelo entiende 14 idiomas, seis de ellos de OSYR: español, inglés, francés, alemán, italiano y portugués. No entiende catalán; mira [[voice#catalan]].

## Pulsar para hablar, paso a paso {#ptt}

El programa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} tiene estas órdenes: `start`, `stop`, `dictate`, `talk`, `ask` (Super+A, [[voice-anywhere#prompt]]), `transcribe FILE` (para pruebas) y `serve`. Cada pulsación es un proceso, arrancado por sway.

1. **Tecla pulsada: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}) permite una sola grabación a la vez. `voice.start()` arranca `pw-record` a 16 kHz, mono, 16 bits y escribe su número de proceso en un archivo pid. La grabación, ese archivo pid y las marcas de pulsación viven en la parte **oculta** de la carpeta de ejecución, `$XDG_RUNTIME_DIR/osyr/` (hecha 0700 por `voice.private_dir`), escritos con 0600 y leídos sin seguir enlaces (`voice.write_private`, `read_private`), para que una orden que ejecute el asistente no pueda plantar ni sustituir la voz que está a punto de entenderse. Solo entonces silencia la propia voz de OSYR (`stop_speaking`): los comentarios dicen que en un ordenador lento todo lo que puede esperar va después del grabador. La pulsación también envía al chat una señal (`FRONT_SIGNAL`) para que anote qué ventana estaba delante ([[voice-anywhere#front]]).
2. **El reconocedor empieza a cargarse mientras hablas.** `ensure_server()` arranca `osyr-voice serve` en segundo plano. Ese proceso ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) ejecuta `asr-server` en un socket de la carpeta de ejecución, con el modelo cargado, y lo mantiene `IDLE_S` (300 segundos) después de la última pulsación. Usa todos los núcleos menos uno (como máximo 4: `threads()`) con nice 4, para que el servidor de sonido conserve un núcleo y el modelo local no quede sin recursos. Si el modo conversación ya tiene un servidor en marcha, se usa ese.
3. **Tecla soltada: `osyr-voice stop`.** `ptt.stop()` detiene el grabador. Una grabación más corta que `MIN_SECONDS` (0,6 s, en `voice.py`) se descarta. Si la suelta se ejecutó antes de que la pulsación hubiera arrancado siquiera el grabador (un toque muy rápido), un archivo de marca `voice.released` en la misma carpeta oculta le dice a la pulsación que se rinda.
4. **Esperar tu turno.** `ptt.queue()` da a cada transcripción un número y las sirve en orden, una a la vez. El comentario da la razón: dos lecturas separadas con cuatro hilos en cuatro núcleos tardaron 31 s y 20 s para 2 s de voz que a solas tardan 5 s.
5. **Transcribir.** `voice.recognise()` usa el servidor cargado si lo hay (`ptt.transcribe_with_server`). Si no se pudo conseguir ninguno, arranca un servidor propio para esta única lectura y lo termina después (`ptt.transcribe_own`: más lento, porque primero se carga el modelo). De un modo u otro la petición pasa por `Stt` en `talk.py`: envía el sonido como WAV a `/v1/audio/transcriptions` con temperatura 0, y el audio de más de 30 s (`PIECE_S`) se envía en trozos cortados en sus momentos más silenciosos (`pieces()`). Un texto que se repite más de lo que nadie habla se dice una sola vez (`looping`, `unloop`). Un trozo **sin voz** no se envía en absoluto (`talk.has_speech`: un tono que dure `VOICE_MIN_S`, o `WHISPER_S`, 0,3 s, de sonido por encima de la sala y de `SILENT_DB`, -60 dBFS, lo que cubre el susurro). La razón es que Cohere Transcribe se inventa una frase para el silencio: 3 s de los ceros digitales de un micrófono silenciado volvieron como una frase entera en inglés. `Stt.transcribe` salta esos trozos y los cuenta en `stt.silent`. `recognise()` arranca un servidor propio solo cuando el cargado desapareció (`OSError`, `http.client.HTTPException`); un servidor ocupado más allá del tiempo límite, o que respondió con un error, lanza la excepción en vez de reintentar, porque un segundo servidor de 490 MB a su lado solo empeoraría las cosas.
6. **Elegir el idioma.** `voice.transcribe_()` sigue este orden: el idioma que fijaste con `osyr audio voice language` se le da al modelo. Si no fijaste ninguno, una grabación más corta que `SHORT_HINT_S` (3 s) se lee en el idioma esperado (el último oído, o el del sistema), porque los trozos cortos leídos sin idioma salían peor. Una más larga se lee sin idioma y el idioma se adivina por las palabras (`voice.guess_language`: palabras comunes y letras características de cada uno de los siete idiomas; necesita `GUESS_MIN` palabras y una ventaja de `GUESS_SURE`, 0,3). Cuando la conjetura no es clara, se usa el idioma esperado. El idioma oído se recuerda (`heard` en `voice.json`) solo tras dos lecturas seguidas de al menos `HEARD_WORDS` (6) palabras en él (`voice.remember_heard`), así que un ruido mal leído nunca lo cambia. Con `osyr audio voice detect on`, cada frase se adivina y se responde en su propio idioma. Si el idioma es el catalán, no se transcribe nada: mira [[voice#catalan]].
7. **Entregar.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#deliver}} escribe `{"text", "lang"}` en `$XDG_RUNTIME_DIR/osyr/chat.inbox` y envía `SIGUSR1` al chat (su pid está allí, en `osyr/chat.pid`). El buzón se escribe como un archivo privado nuevo que se renombra a su sitio (`inbox_put`); el chat lo toma renombrándolo primero y lee solo un archivo normal del usuario con un solo nombre, de `INBOX_MAX` (64 KB) como máximo (`inbox_take`). Hasta la v0.70.0 el buzón estaba en la parte de arriba de la carpeta de ejecución, donde cualquier programa de la persona podía escribir palabras que el chat tomaba por habladas. Si un mensaje anterior aún no se había leído, las palabras nuevas se añaden detrás. Si no hay ningún chat abierto, oyes «No chat window is open.» («No hay ninguna ventana de chat abierta.») ([[assistant]] explica qué hace el chat con ello; [[when-you-speak]] sigue todo el camino).

Cada pulsación deja una línea en el registro de herramientas (`voice start`, `voice stop`) con números y palabras fijas, nunca las palabras que dijiste: cuánto tiempo se mantuvo la tecla frente al audio conservado, el tiempo hasta el primer audio, qué servidor respondió, la espera en la cola. Códigos como `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` dicen cómo terminó.

:::note
Hasta la v0.63.0 el reconocedor era whisper.cpp, con un modelo «rápido» y otro «preciso». Cohere Transcribe fue a la vez más rápido y mucho más preciso en el portátil de pruebas, así que ahora hay un solo modelo y nada que elegir.
:::

## Dictado {#dictation}

`osyr-voice dictate` hace los pasos 3 a 6 y luego escribe el texto con `wtype` en la ventana con el foco en vez de entregarlo al chat (`dictate()` en `osyr-voice`). No se entrega nada si el texto está vacío (`NOTHING_HEARD`).

## Hablar: `voice.speak()` {#speak}

Cualquier parte de OSYR que necesite decir algo llama a `speak()` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}: las respuestas del chat, los recordatorios, los avisos de batería. Nunca bloquea. Lo que hace:

- **Se salta** si pulsar para hablar está grabando (`VOICE_MIC_OPEN`): el micrófono no debe oír a OSYR.
- **Elige el motor** con `tts_engine()`: [[glossary#piper|Piper]] si el idioma tiene una voz en `/usr/share/osyr/models/piper/<idioma>` y la elección de la persona (`osyr audio voice engine auto|natural|fast`) lo permite; en `auto`, se usa [[glossary#espeak|espeak]] cuando el modo conversación midió que Piper era demasiado lento aquí (véase «¿Es demasiado lenta aquí la voz natural?» más abajo).
- **Arranca un grupo de procesos de voz** y lo anota en `.../osyr/speaking`. Una voz nueva corta las más antiguas (`stop_speaking`), salvo un aviso (`wait=True`), que espera hasta `WAIT_MAX` (30 s) a la voz actual.
- **Con Piper**, la respuesta se corta en frases (`sentences()`) y se escribe en un archivo, y {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper}} las lee una a una: mientras una suena mediante `pw-play`, se sintetiza la siguiente, así que el habla empieza en un par de segundos incluso con una respuesta larga. Una frase que suena durante demasiado tiempo (una tarjeta de sonido que deja de aceptar muestras) se corta con `timeout`.
- **Con espeak**, el texto nunca está en una línea de órdenes (cualquier usuario podría leerlo en `/proc`): se escribe en un archivo privado, se abre y el archivo se borra antes de que empiece la voz.
- **Cuando la voz termina**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done}} escribe una línea en el registro de herramientas (motor, idioma, tiempo, código de salida, la cola de los errores pero nunca el texto dicho) y, si falló, deja una palabra para que el chat se lo diga una vez a la persona («The voice (piper/espeak) could not speak» («La voz (piper/espeak) no pudo hablar»)).

## Modo conversación {#talk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} es el archivo más grande de esta pieza (unas 4000 líneas). El proceso del chat lo posee: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) solo lo enciende y lo apaga la persona. `Talk._start()` hace esto, en orden:

1. Si una llamada usa el micrófono, no arranca (las llamadas se llevan el micrófono, mira [[calls]]).
2. Detiene el servidor cargado de pulsar para hablar (dos modelos no cabrían en la memoria de un ordenador pequeño).
3. **Comprobación del idioma.** Si el idioma en que escuchar es el catalán (`unheard_language`), no arranca y lo dice con claridad ([[voice#catalan]]).
4. **Comprobación de velocidad** (`speed_check`): transcribe una frase de prueba con el modelo de la imagen y guarda el resultado en `talk-speed.json` (en `~/.local/state/osyr`). Más lento que `TOO_SLOW` (6 s, medido dos veces), el modo no se ofrece y dice que se use pulsar para hablar. La misma comprobación dice si Piper es demasiado lento.
5. Arranca su propio `asr-server` (clase `Stt`) en un socket con modo 0600.
6. Elige si usar el cancelador de eco (`choose_echo`): sí, salvo que lo desactives o que el ordenador se haya medido como lento; entonces habla sin el cancelador y no escucha mientras habla (modo «ligero»).
7. Arranca el **cancelador de eco** (clase `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, un cliente [[glossary#pipewire|PipeWire]] propio, con nice -11 (mira más abajo). El chat graba entonces desde `osyr-talk-source` y reproduce su voz en `osyr-talk-sink`, para que el cancelador pueda quitar la voz del micrófono y tú puedas hablar por encima del asistente.
8. Abre el micrófono: `pw-record --raw` en una tubería (sin archivo), y arranca dos hilos: el oyente y un vigilante.

El oyente corta el flujo de fotogramas de 20 ms en intervenciones con `Vad`, un pequeño detector de voz: un fotograma es «con voz» cuando está 10 dB por encima de un suelo de ruido que sigue a la habitación, y el habla empieza cuando 6 de los últimos 10 fotogramas lo son. Una intervención termina tras `END_MS` (700 ms) de silencio, o se corta en una pausa a los `MAX_S` (20 s). Los sonidos sin voz (teclear, golpes, una tos) se descartan sin llamar al reconocedor (`voice_seconds` busca un tono que dure lo que una vocal; `has_speech` deja pasar también un susurro, pero nunca el silencio digital, un siseo o un zumbido). También se descarta un clip de 2,5 s o más con menos de 0,5 s de voz (`sparse`, `SPARSE_CLIP_S`, `SPARSE_VOICE_S`; la voz la cuenta una sola vez el oyente): un pico de tono en un ruido largo, no una palabra. Las respuestas cortas reales en una habitación tranquila son clips de 0,5-1,2 s, y de 1,5-2,3 s con una respiración o teclas justo después de la palabra, así que el límite queda por encima; una palabra seguida de 2 s o más de teclas también se descartaría (aceptado; cada intervención se traza con `voice_s` y `peak_over_floor_db`, y un clip que cortó el habla del asistente nunca se juzga así). Luego `Talk._heard()` transcribe, descarta las alucinaciones y los bucles (el texto en una escritura de ningún idioma que OSYR escuche, como `うん。`, lo descarta `OTHER_SCRIPT` en `clean_text`; y solo en el modo conversación, un texto del que al menos la mitad de las palabras tiene una letra fuera de los alfabetos de los siete idiomas del proyecto (`word_counts`, una lista de permitidos, `PROJECT_LETTERS`; «Mày ơi» 1 de 2 y el griego se descartan, «llama a Bjørn» 1 de 3 se conserva entero; un nombre extranjero dicho solo también se descarta, aceptado); pulsar para hablar y las reuniones no lo usan), descarta un texto con demasiadas palabras para la poca voz que hubo (`invented`: más de `WORDS_FREE`, 3, más `WORDS_PER_VOICED_S`, 12, por segundo de voz; sustituyó a una guarda que usaba la confianza del propio reconocedor, que este servidor no da), descarta lo que es la propia voz del asistente que vuelve (`echo_of`) y retiene una frase que acaba en una palabra como «the» o «de» durante `HOLD_S` (2,5 s) para unirla con el resto. Solo entonces entrega el texto al chat.

Otras dos reglas evitan que el modo responda a lo que no era una petición, o que se quede sordo sin avisar:

- **Sonidos de fondo.** Si todo el enunciado es un sonido de quien escucha o una palabra de «sigue» (`mhm`, `uh huh`, `aha`, `ajá` y, en inglés, `right right`, `i see`, `got it`: los conjuntos `BACKCHANNEL`, que comprueba `backchannel()`), se deja pasar en silencio y solo se anota como ruido con el motivo `backchannel`. Las palabras que contestan una pregunta (yes, sí, vale, ok...) nunca están en esos conjuntos. Cuenta como respuesta, y pasa, mientras el asistente espera una: `Talk.asked()` es verdadero durante `ASK_WINDOW_S` (120 s) después de una respuesta que terminó en pregunta (`_note_reply` mira cada frase que dice el asistente).
- **«No te oigo bien».** `Talk._rejected()` cuenta seguidos los enunciados que tenían voz y aun así quedaron en nada (los motivos de `REJECT_REASONS`: `no words`, `unclear`, `sparse voice`); un enunciado aceptado reinicia la cuenta. Nunca cuentan el clic de una tecla, un golpe, las palabras inventadas para un zumbido ni un sonido de fondo: no dicen nada del micrófono. Tras `DEAF_RUN` (3) seguidos, o 2 seguidos cuando el primero fue hace `DEAF_PAIR_S` (20 s) o más, `Talk._tell_deaf()` muestra y dice, una vez por conversación, que no se oye bien a la persona, con el nombre del micrófono en uso. Si hay otro micrófono, añade cómo cambiar: `osyr audio mic use headset` para unos auriculares, `osyr audio mic use computer` para volver del auricular al ordenador, y `osyr audio mic list` en los demás casos. Las frases existen en los siete idiomas (`deaf`, `deaf_headset`, `deaf_computer`, `deaf_other` en `WORDS`).

Cuando hablas por encima de la respuesta (**interrupción**, *barge-in*), `barge_in()` corta la voz de inmediato; la respuesta del modelo se detiene en su siguiente trozo. La respuesta se dice frase a frase según la escribe el modelo (`Sentences`, `Speaker`).

El vigilante apaga el modo tras `IDLE_S` (300 s) sin habla, cuando el micrófono se atasca o cuando el cancelador de eco muere, diciendo siempre por qué. Cuando empieza una llamada, `pause_for_call()` suelta el micrófono y el modo vuelve solo cuando termina la llamada.

## Qué micrófono: una regla para toda escucha {#micpick}

*Novedad de la v0.72.0.* En v0.71.0 la regla era «nunca el micrófono de unos auriculares por sí solo», porque grabar con él pasa los auriculares de la calidad de música a su perfil de manos libres, y en un portátil real ese cambio cortó el enlace una vez. Esa regla tenía un efecto peor: quien silenciaba los auriculares con su propio botón creía que OSYR no lo oía, mientras el modo conversación escuchaba con el micrófono del portátil. El dueño decidió otra cosa, y {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} es ahora el único sitio que decide qué micrófono usa la escucha propia de OSYR: el modo conversación, pulsar para hablar, el dictado, la ventana flotante, la comprobación del micrófono de `osyr audio` y las grabaciones de reuniones. Las llamadas y las grabaciones de pantalla con micrófono conservan su propia elección. La regla, por orden ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py#decide}}):

1. **El que la persona eligió** (`osyr audio mic use`, guardado en `voice.json` como `mic`), y nada más: si no está, la escucha no empieza y lo dice (`MicMissing`, código `MIC_MISSING`).
2. **Si no, unos auriculares conectados con micrófono.** Solo cuenta un auricular de verdad (`is_headset_node`): la fuente estable `bluez_input.<dirección>` de WirePlumber, no un móvil ni un reproductor que mandan su sonido aquí.
3. **Si no, el micrófono predeterminado** (o el primer micrófono real cuando el predeterminado no es un micrófono).

El nodo queda **fijado** durante toda la escucha: `record_argv()` da a `pw-record` `--target <nodo>` y `node.dont-reconnect`, y el modo conversación hace lo mismo con el flujo de captura del cancelador de eco. Sin eso, WirePlumber mueve en silencio al predeterminado un flujo cuyo dispositivo desapareció. Unos auriculares se graban siempre desde su nodo estable, y OSYR no fija ningún perfil: WirePlumber los pasa a manos libres mientras el flujo está enlazado y de vuelta a música 2 s después (`micpick.is_headset_profile`, `audio.wait_headset_profile` para la comprobación que espera el cambio). Cuando se usa el micrófono de unos auriculares, el modo conversación lo dice al empezar, con el aviso de que el sonido de los auriculares es de peor calidad mientras escucha y de que su botón de silencio silencia a OSYR.

Pulsar para hablar decide con `micpick.target()` y conserva la decisión 30 s (`CACHE_S`, en `mic-pick.json` en la carpeta oculta de ejecución), porque leer PipeWire antes de cada pulsación cortaría las primeras palabras; elegir un micrófono, o que unos auriculares se conecten o se vayan, la descarta (`forget()`). Si el micrófono es distinto al de la vez anterior, la pulsación lo dice una vez. El modo conversación (`Talk`) mira cada 3 s (`LOOK_S`, en su propio hilo, con `micpick.node_names`): cuando su micrófono falta dos miradas seguidas (`LOST_LOOKS`), `Talk.mic_lost` apaga el modo y lo dice en pantalla y en voz alta en los siete idiomas, y **nunca escucha con otro micrófono en su lugar**; unos auriculares que se conectan después se ofrecen una vez, nunca se toman; y una elección nueva de la persona (también hecha por el asistente) mueve el modo cuando nadie habla, reabriendo solo el grabador y el cancelador, no el reconocedor. Una llamada que pausa el modo lo devuelve al mismo micrófono, o lo deja apagado diciendo que se perdió.

El lado de la persona es `osyr audio mic list` (los micrófonos, numerados, y el que OSYR usa) y `osyr audio mic use [auto|headset|computer|<número>]` (mira [[voice#audio]]); la descripción de la herramienta `osyr` en `osyr-chat` da las dos al asistente. Los registros guardan solo códigos (`MIC_HEADSET`, `MIC_CHOSEN`, `MIC_DEFAULT`, `MIC_MISSING`, `MIC_UNREADABLE`, `NO_MIC`, `MIC_LOST`), nunca la dirección ni el nombre de unos auriculares (`public()` los oculta).

## ¿Es demasiado lenta aquí la voz natural? {#tts-engine}

En `auto`, `tts_engine()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#tts_engine}}) contesta `piper` salvo que una medición diga que la voz natural es demasiado lenta. La medición es `measure_tts()` en `talk.py`: Piper dice una frase corta, cronometrada como la ejecuta el modo conversación. Es lenta si tarda más de `TTS_SLOW_S` (2,0 s), o más de `TTS_SLOW_RTF` (0,7) de la duración de la propia frase. (Hasta el 22 de diciembre de 2026 los límites eran 1,5 s y 0,5: un portátil cuyo modelo local ocupaba la CPU se quedaba con la voz robótica incluso con un proveedor remoto, donde Piper va bien.) La medición se guarda con sus condiciones, en `talk-speed.json`:

- **Proveedor.** `provider` es `local` o `remote` (`voice.provider_kind()`): el modelo local ocupa la CPU mientras trabaja, uno remoto no.
- **CPU ocupada.** Si la presión de CPU del núcleo en los últimos 10 s (`/proc/pressure/cpu`) supera `BUSY_PRESSURE` (25) antes o después de una lectura lenta (`cpu_busy()`), la lectura es `uncertain`, nunca cuenta como lenta y se mide de nuevo en el siguiente `/talk`. Tras `UNCERTAIN_MAX` (3) lecturas inciertas seguidas, la lectura cuenta tal como es (`settle_tts`).

`voice.tts_stale()` dice cuándo hay que medir de nuevo (no hay medición, es incierta, o se tomó con otro proveedor que el de ahora); `tts_engine()` usa una medición lenta solo si no está caducada, y si no contesta Piper. Entonces `speed_check` vuelve a medir solo la voz, no el modelo de voz a texto. El aviso «Uso la voz rápida...» (`FAST_VOICE`) se dice una vez; ahora indica qué decir para cambiar (`usa la voz natural`), y cuando la voz natural había vuelto y cae otra vez, se dice de nuevo (`_tell_engine`). `osyr audio voice` explica el veredicto: `engine_line()` en `audio.py` dice qué motor habla, por qué, cuánto tardó la frase corta y cuándo (`voice.tts_measured_when()`), y la única orden que lo cambia.

## La configuración del cancelador de eco {#echo}

{{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf}} carga el `libpipewire-module-echo-cancel` de PipeWire con la biblioteca webrtc. Los comentarios del archivo guardan las lecciones: el ciclo se fija en 1920 muestras a 48 kHz (40 ms) porque el redondeo predeterminado de PipeWire daba una voz entrecortada en el portátil de pruebas; la ganancia automática está apagada porque subía una habitación silenciosa hasta el volumen de una voz. Sus nodos nunca son el micrófono predeterminado de la sesión. Si falta el plugin de webrtc, `Talk` no lo arranca y sube en su lugar el umbral del detector. Las llamadas usan una copia con otros nombres de nodo ([[calls]]).

{{file:board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf}} deja que las personas del grupo `osyr-people` (y la `osyr` de la memoria USB) bajen la prioridad (nice) de un proceso a -11, que es donde funciona el cancelador, como hace PipeWire. Nunca concede prioridad de tiempo real.

## El nivel del micrófono {#miclevel}

Un micrófono demasiado alto produce sonido **recortado** (picos cortados en plano), y el reconocedor lo lee como nada. El informe que llevó a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} era un ordenador cuyo refuerzo de micrófono y ganancia de captura estaban al máximo: se recortaba el 12-16 % de los fotogramas. El módulo lee y cambia la ganancia propia de la tarjeta de sonido mediante `amixer`, o el volumen de la fuente de PipeWire. En modo conversación, cuando dos segundos de habla tienen más de `CLIP_HIGH` (2 %) de sus fotogramas recortados, baja la ganancia un paso y mide otra vez, nunca por debajo de un mínimo; la persona recibe un aviso una vez. Después de una grabación de pulsar para hablar, `review_wav()` hace lo mismo, como mucho un paso por grabación, y un aviso lo dice. Los niveles se guardan por micrófono en `~/.local/state/osyr/mic-level.json`; solo un nivel que eligió la persona (`osyr audio mic level`) se restablece al empezar la sesión (una línea de la configuración de sway) y cuando arranca el modo conversación. Una fuente sin tarjeta ALSA debajo (Bluetooth, virtual) se deja en paz.

Los recortes no son la única señal. Un informe del 22 de diciembre de 2026 (un portátil HP cuyo micrófono integrado estaba al máximo de la tarjeta) mostró un micrófono tan caliente que casi todos los enunciados se dejaban pasar como ruido, sin que nada recortara en los fotogramas que la vigilancia juzga. Por eso la vigilancia (`Watch` en `miclevel.py`) también actúa según lo que el modo conversación deja pasar:

- **Por lo que se dejó pasar.** `Watch.rejected()` se entera de cada enunciado que `Talk` dejó pasar como ruido o no entendió. `REJECTED_IN_A_ROW` (2) seguidos, con el suelo de ruido de la sala por encima de `HOT_FLOOR_DB` (-50 dBFS) o con recortes, bajan el nivel un paso, como mucho `REJECTED_MAX` (3) pasos en total; un enunciado aceptado reinicia la cuenta (`heard()`).
- **Al empezar.** `Watch.start_check()`: `Talk` la llama a los 3 s de la sesión (fotograma 150) y, si dio un paso, otra vez 1,5 s después, solo mientras el asistente calla. Si el control de captura de una tarjeta ALSA está al máximo (`capture_at_max()`: una tarjeta después de un arranque) y el suelo de ruido es alto, da un paso (3 dB) cada vez, `START_STEPS` (2) en total. No vale para unos auriculares Bluetooth, una fuente sin tarjeta ni un nivel elegido por la persona. No fija techo, porque nada recortó, así que si luego se oye demasiado bajo a la persona se puede volver a subir el nivel.
- **La voz del propio asistente no cuenta como recorte.** Un altavoz junto al micrófono producía «21 %» y un aviso de «demasiado alto» sin que nadie hablara, así que los fotogramas recortados mientras habla el asistente (`Talk._speaking()`) se dejan fuera y se anotan aparte (`own_voice_clipped_pct`).

## La orden `osyr audio` {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} registra `osyr audio` (`register()`); lee el estado con `pw-dump` y cambia el volumen con `wpctl`. El volumen máximo es el 100 %.

| Orden | Qué hace |
| --- | --- |
| `osyr audio status` | la salida y el micrófono en uso y su volumen, y (v0.72.0) `listening`: el micrófono con el que OSYR escucha, por qué, la elección y cómo cambiarla |
| `osyr audio volume [up\|down\|0-100] [--mic]` | muestra o fija el volumen (pasos de 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | silencia la salida (o el micrófono) |
| `osyr audio mic [mute\|unmute\|level\|check]` | el micrófono con el que OSYR escucha (no el predeterminado, si son distintos; v0.72.0): silenciarlo, fijar la ganancia de la tarjeta (`low`, `medium`, `high`, un porcentaje, `auto`), o grabar unos segundos y juzgar el sonido |
| `osyr audio mic list` | (v0.72.0) los micrófonos, numerados, con el que OSYR usa marcado |
| `osyr audio mic use [auto\|headset\|computer\|<número>]` | (v0.72.0) elegir el micrófono, guardado en `voice.json` hasta que cambie; sin valor, dice cuál y por qué |
| `osyr audio test [text]` | dice una frase de prueba con espeak |
| `osyr audio voice status` | la voz, el hablante, el modo de escucha, el motor en uso y por qué (la medición y cuándo se tomó, y la orden para cambiarlo) |
| `osyr audio voice speaker N` | qué hablante de la voz Piper del idioma lee en voz alta |
| `osyr audio voice language CODE\|auto` | el idioma que hablas |
| `osyr audio voice engine auto\|natural\|fast` | Piper o espeak |
| `osyr audio voice listen` | ya no es una elección: dice que hay un solo modelo y borra la elección guardada antes |
| `osyr audio voice echo on\|off\|auto` | el cancelador de eco en modo conversación |
| `osyr audio voice interrupt on\|off` | si hablar por encima de la voz la detiene |
| `osyr audio voice detect on\|off` | detectar el idioma de cada frase |

Las elecciones se guardan en `~/.config/osyr/voice.json` (`PREFS` en `voice.py`). Los fallos son objetos `Result` con códigos como `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `AUDIO_BAD_MIC`, `AUDIO_UNREADABLE`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER` (mira [[osyr-cli]]).

## El catalán no se escucha {#catalan}

Cohere Transcribe no conoce el catalán. En el portátil de pruebas (17 dic 2026) el 76 % de las palabras de una frase en catalán salieron mal, leídas como español. OSYR no lo disimula: `voice.check_heard()` lanza `LanguageNotHeard` para un idioma de `NOT_HEARD` (`("ca",)`), y la persona recibe `voice.not_heard_line()`, una frase en su propio idioma que dice que todavía no puede escuchar en catalán, que escriba o elija otro idioma, y que sigue hablando en catalán. Lo mismo ocurre en pulsar para hablar, en el modo conversación, en `osyr audio voice language ca` (se guarda, con esa frase), en `osyr audio voice` (estado) y en las reuniones (`MEETING_LANGUAGE_NOT_HEARD`, mira [[everyday-tools]]).

Cuando el catalán es solo una **conjetura** (no se fijó idioma), se rechaza únicamente con pruebas: `voice.guessed_catalan()` necesita `CATALAN_ONLY_MIN` (2) palabras que sean catalanas y de ningún otro idioma que OSYR conozca (`voice.catalan_only`), o una «l·l». Un rechazo equivocado es peor que uno omitido: «Va a ser difícil» es español, y «va» es también una palabra del español, el francés, el italiano y el portugués. Sin esas pruebas se usa el idioma esperado.

## Lo que esto no hace {#limits}

- No escucha todo el rato: pulsar para hablar y la conversación los inicia la persona. Nada lo despierta con una palabra.
- El modo conversación no tiene palabra de activación y se apaga tras cinco minutos sin habla.
- Mientras pulsar para hablar graba, OSYR se queda en silencio; un toque muy rápido no graba nada.
- No puede escuchar en catalán (la sección anterior).
