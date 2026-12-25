---
id: when-you-speak
title: Qué ocurre cuando mantienes pulsado Super+Espacio y hablas
summary: De la pulsación de la tecla a la respuesta hablada: la grabación, Cohere Transcribe, el turno del chat y la voz de Piper.
commit: 4d608411
---

Este recorrido es **pulsar para hablar**: mantienes **Super+Espacio**, hablas, sueltas, y el asistente responde en la pantalla y en voz alta. (El dictado, **Super+Ctrl+Espacio**, comparte
los pasos 1 a 8 y luego escribe el texto en su lugar; la conversación con manos libres es otro bucle, descrito en [[voice]].) Debe haber una ventana de chat abierta, porque el texto se
entrega a ella. Los nombres en negrita son los programas que actúan en cada paso.

## Mientras mantienes la tecla {#hold}

1. **sway** ve la tecla. En {{file:board/osyr/rootfs-overlay/etc/sway/config}}, `bindsym --no-repeat $mod+space exec osyr-voice start` se ejecuta cuando la tecla baja, y
   `bindsym --release $mod+space exec osyr-voice stop` cuando sube (`--no-repeat` para que mantener la tecla no lance muchos grabadores). Véase [[desktop]].
2. **osyr-voice start** ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}}) llama a `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}). Permite una sola grabación a la vez. Si una grabación anterior la inició una tecla hace más de
   `LOST_S` (120 s), se perdió su suelta, y se descarta. También envía al chat `FRONT_SIGNAL`, para que el chat anote la ventana que tenías delante en ese momento ([[voice-anywhere#front]]).
3. `voice.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#start}}) lanza **pw-record** (16 kHz, mono, 16 bits) escribiendo un WAV en la carpeta oculta `/run/user/<uid>/osyr/`, y escribe allí su número de proceso en un archivo pid; el micrófono es el que elige `micpick.target()`: el que elegiste, si no el de unos auriculares conectados, si no el predeterminado, fijado para que la grabación nunca pase a otro (novedad de la v0.72.0: v0.71.0 nunca elegía el de unos auriculares; [[voice#micpick]]). Si el que elegiste no está, la pulsación lo dice y no graba nada.
   Solo después de eso silencia la propia voz de OSYR (`stop_speaking`), para que el micrófono no pueda oír al asistente, y pide a la barra que muestre la marca de grabación.
4. `ptt.ensure_server()` lanza **osyr-voice serve** en segundo plano si no hay ningún reconocedor cargado. Ese proceso ejecuta **asr-server** (el servidor de llama.cpp con Cohere Transcribe) en un socket de la carpeta de ejecución, de modo que el modelo se carga mientras hablas.
   Si el modo de conversación ya tiene uno, se usa ese. El servidor se queda 300 segundos después de la última pulsación (`IDLE_S`).

## Cuando sueltas {#release}

5. **osyr-voice stop** ejecuta `ptt.stop()`, que detiene el grabador con SIGINT (para que el WAV se cierre bien). Una grabación de menos de 0,6 s (`MIN_SECONDS`) se tira y no ocurre nada.
   Si la suelta fue tan rápida que la pulsación aún no había lanzado el grabador, deja un archivo de marca y la pulsación se rinde (`RELEASED_FIRST`).
6. Una grabación recortada baja un paso la ganancia de la tarjeta (`mic_review`, de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}}), con un aviso.
7. **La cola.** `voice.transcribe()` toma un turno (`ptt.queue`): solo se ejecuta una transcripción a la vez, en el orden pedido. Si ya hay una en marcha, un aviso dice «Still understanding what you said before» (Aún estoy entendiendo lo que dijiste antes).
8. **asr-server** lee el sonido ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#recognise}}): mediante el servidor cargado si está listo (espera hasta `LOAD_WAIT`, 60 s, a un servidor que aún se está cargando), o si no mediante un servidor arrancado para esta única lectura. El idioma viene de tu ajuste
   (`osyr audio voice language`); si no hay ninguno, se adivina por las palabras, con el último idioma oído o el del sistema como respaldo ([[voice]] tiene las reglas). Una grabación sin voz nunca se envía al modelo (se inventaría una frase), y una de menos de 3 s se lee en el idioma esperado. El catalán no se escucha: se te dice con claridad y no se entrega nada. El resultado es el texto y el idioma.

## Al chat y de vuelta {#chat}

9. **osyr-voice** llama a `voice.deliver()`, que escribe `{"text", "lang"}` en `chat.inbox` en la carpeta oculta `/run/user/<uid>/osyr/` y envía la señal SIGUSR1 a **osyr-chat** (su pid está allí, en `chat.pid`).
   Las palabras que ya esperan en el buzón se conservan: las nuevas van detrás. Sin ningún chat abierto solo oyes «No chat window is open.» (No hay ninguna ventana de chat abierta.) y el paso termina.
10. **osyr-chat** despierta, lee el buzón (`read_inbox`) y toma las palabras como tu siguiente mensaje. Empieza un turno con el idioma hablado, como si hubieras escrito la línea ([[assistant]] describe un turno:
    el modelo, las herramientas, las guardias). Si estabas en otra ventana, el turno es **«fuera»**: no cambia ningún escritorio ni ningún foco, y cualquier pregunta que tenga para ti se hace en el prompt flotante ([[voice-anywhere]]).
11. Cuando la respuesta termina, `answered()` en `osyr-chat` ve que tu mensaje fue hablado (hay un idioma hablado fijado) y llama a `voice.speak()` con la respuesta. (En el modo de conversación la respuesta ya se dijo trozo a trozo.)

## La respuesta hablada {#answer}

12. `voice.speak()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}) primero comprueba que pulsar para hablar no esté grabando otra vez (si lo está, se salta y el texto se queda en pantalla). Quita las marcas de markdown, elige el motor con `tts_engine`
    (**Piper** si el idioma tiene voz y tú no hayas elegido **espeak** y una medición aún válida no diga que Piper es demasiado lento en este ordenador: [[voice#tts-engine]]), y lanza una voz en su propio grupo de procesos.
13. Con [[glossary#piper|Piper]], **osyr-say-piper** lee la respuesta frase a frase: **sherpa-onnx** escribe cada frase como un WAV mientras **pw-play** reproduce la anterior, de modo que la voz empieza en un par de segundos.
14. Cuando la voz termina, **osyr-speak-done** escribe una línea en el registro de herramientas (motor, idioma, tiempo y código de salida, nunca las palabras). Si la voz falló, el chat te lo dice una vez.

Si pulsas **Super+Espacio** otra vez mientras habla, el paso 3 la corta de inmediato.

## Dónde mirar a continuación {#next}

- [[voice]] explica cada pieza con más detalle: la cola, los modelos, los motores, el nivel del micrófono.
- [[calls]] cubre lo que ocurre cuando el micrófono se necesita para una llamada.
- [[voice-anywhere]] cubre la ventana de delante, el prompt flotante (Super+A) y los turnos «fuera».
