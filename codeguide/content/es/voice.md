---
id: voice
title: "La voz: escuchar, hablar y conversar"
short: Voz
summary: Pulsar para hablar, el dictado y la conversación con las manos libres: grabar con PipeWire, whisper.cpp para las palabras y las voces de Piper mediante sherpa-onnx para las respuestas.
commit: 1bdfbf54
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

Las tres teclas se fijan en {{file:board/osyr/rootfs-overlay/etc/sway/config}} y todas llaman al programa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} (mira [[desktop]] para saber cómo asigna teclas [[glossary#sway|sway]]).

## Las piezas {#pieces}

| Pieza | Qué es |
| --- | --- |
| **PipeWire** | el servidor de sonido del sistema. Toda grabación y reproducción pasa por él (`pw-record`, `pw-play`). |
| **whisper.cpp** (`whisper-cli`, `whisper-server`) | convierte la voz en texto. Construido por {{dir:package/whisper-cpp/}}, instalado en `/opt/whisper`. |
| Voces **Piper**, ejecutadas por **sherpa-onnx** | convierten el texto en habla natural. Construido por {{dir:package/sherpa-onnx/}}, que instala solo el programa `sherpa-onnx-offline-tts` y su biblioteca. |
| **espeak** | una voz pequeña y robótica: el respaldo para un idioma sin voz de Piper, y la voz «rápida». |
| **Cancelador de eco** | un módulo de PipeWire que quita la propia voz del asistente de lo que oye el micrófono. |

Dos paquetes solo hacen que funcione el hardware: {{dir:package/sof-bin/}} instala el firmware de audio de Intel (SOF) en `/lib/firmware/intel`, y {{dir:package/alsa-ucm-conf/}} instala los perfiles UCM de ALSA (las descripciones que dicen al sistema cómo está cableado el chip de sonido de un portátil). Sin ellos algunos ordenadores no muestran micrófono.

El paquete de whisper lleva un parche, `0001-server-listen-on-a-unix-socket.patch`: el `whisper-server` original escucha en un puerto TCP al que podría llegar cualquier usuario local o página web, y tiene una petición `/load` que podría cambiar el modelo. El parche añade `--unix PATH`: un socket que solo su propietario puede abrir, sin `/load` y sin archivos estáticos.

## Pulsar para hablar, paso a paso {#ptt}

El programa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} tiene estas órdenes: `start`, `stop`, `dictate`, `talk`, `transcribe FILE` (para pruebas) y `serve`. Cada pulsación es un proceso, arrancado por sway.

1. **Tecla pulsada: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}) permite una sola grabación a la vez. `voice.start()` arranca `pw-record` a 16 kHz, mono, 16 bits y escribe su número de proceso en un archivo pid en la carpeta de ejecución (`/run/user/<uid>`). Solo entonces silencia la propia voz de OSYR (`stop_speaking`): los comentarios dicen que en un ordenador lento todo lo que puede esperar va después del grabador.
2. **Whisper empieza a cargarse mientras hablas.** `ensure_server()` arranca `osyr-voice serve` en segundo plano. Ese proceso ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) ejecuta `whisper-server` en un socket de la carpeta de ejecución, con el modelo cargado, y lo mantiene `IDLE_S` (300 segundos) después de la última pulsación. Usa todos los núcleos menos uno (como máximo 4: `threads()`) con nice 4, para que el servidor de sonido conserve un núcleo y el modelo local no quede sin recursos. Si el modo conversación ya tiene un servidor en marcha, se usa ese.
3. **Tecla soltada: `osyr-voice stop`.** `ptt.stop()` detiene el grabador. Una grabación más corta que `MIN_SECONDS` (0,6 s, en `voice.py`) se descarta. Si la suelta se ejecutó antes de que la pulsación hubiera arrancado siquiera el grabador (un toque muy rápido), un archivo de marca `osyr-voice.released` le dice a la pulsación que se rinda.
4. **Esperar tu turno.** `ptt.queue()` da a cada transcripción un número y las sirve en orden, una a la vez. El comentario da la razón: dos `whisper-cli` con cuatro hilos en cuatro núcleos tardaron 31 s y 20 s para 2 s de voz que a solas tardan 5 s.
5. **Transcribir.** `voice.whisper()` usa el servidor cargado si lo hay, y si no ejecuta `whisper-cli` (que carga el modelo cada vez). Recorta el contexto de audio de whisper a la longitud del clip (`fit_ctx` en `talk.py`; whisper, si no, codifica siempre 30 segundos) y desactiva su reserva por temperatura, que convertía un bucle en 36-56 s.
6. **Elegir el idioma.** `voice.transcribe_()` sigue este orden: el idioma que fijaste con `osyr audio voice language`; si no, el del que whisper estuvo seguro por última vez (`heard` en `voice.json`) o el del sistema; para un clip más corto que `SHORT` (5 s), o en un ordenador medido como lento, ese idioma se da directamente. Un clip más largo se detecta, y se lee otra vez en el idioma esperado cuando whisper no está seguro de otro. Con `osyr audio voice detect on`, cada frase se detecta y se responde en su propio idioma.
7. **Entregar.** `voice.deliver()` escribe `{"text", "lang"}` en `osyr-chat.inbox` en la carpeta de ejecución y envía `SIGUSR1` al chat (su pid está en `osyr-chat.pid`). Si un mensaje anterior aún no se había leído, las palabras nuevas se añaden detrás. Si no hay ningún chat abierto, oyes «No chat window is open.» («No hay ninguna ventana de chat abierta.») ([[assistant]] explica qué hace el chat con ello; [[when-you-speak]] sigue todo el camino).

Cada pulsación deja una línea en el registro de herramientas (`voice start`, `voice stop`) con números y palabras fijas, nunca las palabras que dijiste: cuánto tiempo se mantuvo la tecla frente al audio conservado, el tiempo hasta el primer audio, qué whisper respondió, la espera en la cola. Códigos como `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` dicen cómo terminó.

:::note
Si la transcripción tardó más de `SLOW` (15 s, en `voice.py`), un aviso te dice una vez que existe `osyr audio voice listen fast`: el modelo «rápido» (whisper base, 60 MB, descargado a tu carpeta y comprobado con SHA-256) es unas dos veces más rápido con más errores. El valor predeterminado es el modelo de la imagen (whisper small).
:::

## Dictado {#dictation}

`osyr-voice dictate` hace los pasos 3 a 6 y luego escribe el texto con `wtype` en la ventana con el foco en vez de entregarlo al chat (`dictate()` en `osyr-voice`). No se entrega nada si el texto está vacío (`NOTHING_HEARD`).

## Hablar: `voice.speak()` {#speak}

Cualquier parte de OSYR que necesite decir algo llama a `speak()` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}: las respuestas del chat, los recordatorios, los avisos de batería. Nunca bloquea. Lo que hace:

- **Se salta** si pulsar para hablar está grabando (`VOICE_MIC_OPEN`): el micrófono no debe oír a OSYR.
- **Elige el motor** con `tts_engine()`: [[glossary#piper|Piper]] si el idioma tiene una voz en `/usr/share/osyr/models/piper/<idioma>` y la elección de la persona (`osyr audio voice engine auto|natural|fast`) lo permite; en `auto`, se usa [[glossary#espeak|espeak]] cuando el modo conversación midió que Piper era demasiado lento aquí (`TTS_SLOW_S`, `TTS_SLOW_RTF` en `talk.py`).
- **Arranca un grupo de procesos de voz** y lo anota en `.../osyr/speaking`. Una voz nueva corta las más antiguas (`stop_speaking`), salvo un aviso (`wait=True`), que espera hasta `WAIT_MAX` (30 s) a la voz actual.
- **Con Piper**, la respuesta se corta en frases (`sentences()`) y se escribe en un archivo, y {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper}} las lee una a una: mientras una suena mediante `pw-play`, se sintetiza la siguiente, así que el habla empieza en un par de segundos incluso con una respuesta larga. Una frase que suena durante demasiado tiempo (una tarjeta de sonido que deja de aceptar muestras) se corta con `timeout`.
- **Con espeak**, el texto nunca está en una línea de órdenes (cualquier usuario podría leerlo en `/proc`): se escribe en un archivo privado, se abre y el archivo se borra antes de que empiece la voz.
- **Cuando la voz termina**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done}} escribe una línea en el registro de herramientas (motor, idioma, tiempo, código de salida, la cola de los errores pero nunca el texto dicho) y, si falló, deja una palabra para que el chat se lo diga una vez a la persona («The voice (piper/espeak) could not speak» («La voz (piper/espeak) no pudo hablar»)).

## Modo conversación {#talk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} es el archivo más grande de esta pieza (unas 3300 líneas). El proceso del chat lo posee: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) solo lo enciende y lo apaga la persona. `Talk._start()` hace esto, en orden:

1. Si una llamada usa el micrófono, no arranca (las llamadas se llevan el micrófono, mira [[calls]]).
2. Detiene el whisper cargado de pulsar para hablar (dos modelos no cabrían en la memoria de un ordenador pequeño).
3. **Comprobación de velocidad** (`speed_check`): transcribe una frase de prueba y guarda el resultado en `talk-speed.json` (en `~/.local/state/osyr`). Hasta `FAST_ENOUGH` (3,5 s) se usa el modelo de la imagen; más lento que `TOO_SLOW` (6 s) con todos los modelos, el modo no se ofrece y dice que se use pulsar para hablar. La misma medida elige el modelo para pulsar para hablar (`voice.chosen_model()`) y dice si Piper es demasiado lento.
4. Arranca su propio `whisper-server` (clase `Stt`) en un socket con modo 0600.
5. Elige si usar el cancelador de eco (`choose_echo`): sí, salvo que lo desactives o que el ordenador se haya medido como lento; entonces habla sin el cancelador y no escucha mientras habla (modo «ligero»).
6. Arranca el **cancelador de eco** (clase `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, un cliente [[glossary#pipewire|PipeWire]] propio, con nice -11 (mira más abajo). El chat graba entonces desde `osyr-talk-source` y reproduce su voz en `osyr-talk-sink`, para que el cancelador pueda quitar la voz del micrófono y tú puedas hablar por encima del asistente.
7. Abre el micrófono: `pw-record --raw` en una tubería (sin archivo), y arranca dos hilos: el oyente y un vigilante.

El oyente corta el flujo de fotogramas de 20 ms en intervenciones con `Vad`, un pequeño detector de voz: un fotograma es «con voz» cuando está 10 dB por encima de un suelo de ruido que sigue a la habitación, y el habla empieza cuando 6 de los últimos 10 fotogramas lo son. Una intervención termina tras `END_MS` (700 ms) de silencio, o se corta en una pausa a los `MAX_S` (20 s). Los sonidos sin voz (teclear, golpes, una tos) se descartan sin llamar a whisper (`voice_seconds` busca un tono que dure lo que una vocal). Luego `Talk._heard()` transcribe, descarta las alucinaciones y los bucles, descarta lo que es la propia voz del asistente que vuelve (`echo_of`) y retiene una frase que acaba en una palabra como «the» o «de» durante `HOLD_S` (2,5 s) para unirla con el resto. Solo entonces entrega el texto al chat.

Cuando hablas por encima de la respuesta (**interrupción**, *barge-in*), `barge_in()` corta la voz de inmediato; la respuesta del modelo se detiene en su siguiente trozo. La respuesta se dice frase a frase según la escribe el modelo (`Sentences`, `Speaker`).

El vigilante apaga el modo tras `IDLE_S` (300 s) sin habla, cuando el micrófono se atasca o cuando el cancelador de eco muere, diciendo siempre por qué. Cuando empieza una llamada, `pause_for_call()` suelta el micrófono y el modo vuelve solo cuando termina la llamada.

## La configuración del cancelador de eco {#echo}

{{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf}} carga el `libpipewire-module-echo-cancel` de PipeWire con la biblioteca webrtc. Los comentarios del archivo guardan las lecciones: el ciclo se fija en 1920 muestras a 48 kHz (40 ms) porque el redondeo predeterminado de PipeWire daba una voz entrecortada en el portátil de pruebas; la ganancia automática está apagada porque subía una habitación silenciosa hasta el volumen de una voz. Sus nodos nunca son el micrófono predeterminado de la sesión. Si falta el plugin de webrtc, `Talk` no lo arranca y sube en su lugar el umbral del detector. Las llamadas usan una copia con otros nombres de nodo ([[calls]]).

{{file:board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf}} deja que las personas del grupo `osyr-people` (y la `osyr` de la memoria USB) bajen la prioridad (nice) de un proceso a -11, que es donde funciona el cancelador, como hace PipeWire. Nunca concede prioridad de tiempo real.

## El nivel del micrófono {#miclevel}

Un micrófono demasiado alto produce sonido **recortado** (picos cortados en plano), y whisper lo lee como nada. El informe que llevó a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} era un ordenador cuyo refuerzo de micrófono y ganancia de captura estaban al máximo: se recortaba el 12-16 % de los fotogramas. El módulo lee y cambia la ganancia propia de la tarjeta de sonido mediante `amixer`, o el volumen de la fuente de PipeWire. En modo conversación, cuando dos segundos de habla tienen más de `CLIP_HIGH` (2 %) de sus fotogramas recortados, baja la ganancia un paso y mide otra vez, nunca por debajo de un mínimo; la persona recibe un aviso una vez. Después de una grabación de pulsar para hablar, `review_wav()` hace lo mismo, como mucho un paso por grabación, y un aviso lo dice. Los niveles se guardan por micrófono en `~/.local/state/osyr/mic-level.json`; solo un nivel que eligió la persona (`osyr audio mic level`) se restablece al empezar la sesión (una línea de la configuración de sway) y cuando arranca el modo conversación. Una fuente sin tarjeta ALSA debajo (Bluetooth, virtual) se deja en paz.

## La orden `osyr audio` {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} registra `osyr audio` (`register()`); lee el estado con `pw-dump` y cambia el volumen con `wpctl`. El volumen máximo es el 100 %.

| Orden | Qué hace |
| --- | --- |
| `osyr audio status` | la salida y el micrófono en uso y su volumen |
| `osyr audio volume [up\|down\|0-100] [--mic]` | muestra o fija el volumen (pasos de 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | silencia la salida (o el micrófono) |
| `osyr audio mic [mute\|unmute\|level\|check]` | el micrófono: silenciarlo, fijar la ganancia de la tarjeta (`low`, `medium`, `high`, un porcentaje, `auto`), o grabar unos segundos y juzgar el sonido |
| `osyr audio test [text]` | dice una frase de prueba con espeak |
| `osyr audio voice status` | la voz, el hablante, el modo de escucha, el motor en uso |
| `osyr audio voice speaker N` | qué hablante de la voz Piper del idioma lee en voz alta |
| `osyr audio voice language CODE\|auto` | el idioma que hablas |
| `osyr audio voice engine auto\|natural\|fast` | Piper o espeak |
| `osyr audio voice listen fast\|accurate` | whisper base (descargado) o small |
| `osyr audio voice echo on\|off\|auto` | el cancelador de eco en modo conversación |
| `osyr audio voice interrupt on\|off` | si hablar por encima de la voz la detiene |
| `osyr audio voice detect on\|off` | detectar el idioma de cada frase |

Las elecciones se guardan en `~/.config/osyr/voice.json` (`PREFS` en `voice.py`). Los fallos son objetos `Result` con códigos como `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER`, `VOICE_DOWNLOAD_FAILED` (mira [[osyr-cli]]).

## Lo que esto no hace {#limits}

- No escucha todo el rato: pulsar para hablar y la conversación los inicia la persona. Nada lo despierta con una palabra.
- El modo conversación no tiene palabra de activación y se apaga tras cinco minutos sin habla.
- Mientras pulsar para hablar graba, OSYR se queda en silencio; un toque muy rápido no graba nada.
- La calidad del reconocimiento depende del modelo: el modelo «rápido» comete más errores.
