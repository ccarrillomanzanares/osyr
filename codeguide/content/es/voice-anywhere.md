---
id: voice-anywhere
title: "La voz en cualquier parte: la ventana de delante y el prompt flotante"
short: Voz en cualquier parte
summary: Cómo pulsar para hablar, el modo conversación y un prompt flotante (Super+A) llegan al asistente desde cualquier ventana: la ventana de delante fijada por el sistema, la herramienta front, las preguntas hechas donde está la persona y los turnos que dejan el escritorio como estaba.
commit: be28ecde
---

## Por qué existe esta pieza {#why}

El asistente vive en una ventana de chat en el primer espacio de trabajo. Hasta la v0.70.0, una persona que hablaba con pulsar para hablar desde otra ventana recibía una respuesta hablada, pero cualquier pregunta que el asistente tuviera que hacer («¿puedo hacer esto?») solo se podía contestar en el terminal del chat, y algunas herramientas llevaban a la persona a otro espacio de trabajo. Una persona que no puede hablar ni oír no tenía forma de preguntar sin ir al chat.

Esta pieza hace que el asistente se pueda usar desde cualquier ventana, en cuatro partes:

1. **La ventana de delante** la anota el sistema cuando empieza una petición, nunca la nombra el modelo.
2. **La herramienta `front`** deja que el modelo mire esa ventana, solo cuando la persona se refiere a la pantalla («este correo», «lo que tengo aquí»), y solo a través del lector propio de la aplicación y sus reglas.
3. **El prompt flotante** (Super+A) es una ventana pequeña sobre cualquier otra, donde la persona escribe al asistente y lee sus respuestas: la misma conversación que el chat.
4. **Los turnos «fuera» no mueven nada**: una petición hecha mientras la persona no está en el chat no cambia ningún escritorio ni ningún foco, salvo que la persona haya pedido ver algo.

Todo sigue ocurriendo en el proceso del chat (`osyr-chat`, [[assistant]]): es el único lugar donde vive la conversación. La voz en sí se explica en [[voice]].

:::why
Cada parte sigue una sola regla: lo que el sistema sabe (qué ventana tenía el foco, qué teclas pulsó la persona) es de fiar; lo que dice una página, un correo o el modelo no. Por eso la ventana se fija con los propios eventos de sway, la herramienta no tiene argumentos, y una pregunta solo se contesta con una tecla que la persona pulsa en una ventana que el chat arrancó.
:::

## La ventana de delante {#front}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py}} guarda el registro. Su {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#Watcher}} es un hilo del chat que ejecuta `swaymsg -t subscribe` y guarda, en todo momento, la última ventana con foco que no es ni la del chat ni la del prompt flotante (sus pids se dejan fuera). Cuando empieza una petición, el chat copia esa ventana en ella (`Watcher.freeze`):

| Petición | Cuándo se fija la ventana |
| --- | --- |
| pulsar para hablar | al pulsar la tecla: `osyr-voice start` envía al chat `FRONT_SIGNAL` (`SIGRTMIN+6`) |
| modo conversación | al empezar cada frase (el `on_speech` de `Talk`, [[voice#talk]]) |
| el prompt flotante | cuando Super+A lo abre |
| escrita en el chat | al pulsar Enter |

El registro fijado (`Snapshot`) nombra la ventana por el id de contenedor de sway, su pid con la hora de arranque del pid y su id de aplicación. Cuando se lee más tarde y cualquiera de los tres difiere, la respuesta es `FRONT_GONE`. Un programa, como mucho, puede conseguir que el chat fije el foco real de sway en ese momento; nada puede escribir una ventana en el registro.

`front.is_away` decide si una petición es **«fuera»**: una petición por voz, oída o del prompt cuya persona no estaba en la ventana del chat cuando se fijó. Lo escrito en el chat nunca es «fuera». El chat solo en la pantalla cuenta como estar en el chat (`query_both` lo dice incluso cuando no hay otra ventana), y cuando no se puede preguntar a sway en absoluto se da por hecho que la persona está en el chat: nunca el prompt por omisión.

### La ventana congelada en las órdenes del chat {#front-env}

Novedad de la v0.72.0. La ventana congelada ([[glossary#front-window-freeze]]) responde también a «mueve esta ventana al escritorio 2». Antes de cada orden `osyr app`, `osyr-chat` pone la ventana de la petición en el entorno de la orden como `OSYR_FRONT_WINDOW` (`FRONT_ENV`; se borra antes, así que un valor viejo nunca se queda). El valor lo hace {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#to_env}}: el id de contenedor, el pid, la hora de arranque del pid y el app id o la clase X11, como JSON, nunca un título, o `none` cuando no había ventana. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#from_env}} lo lee de nuevo como un `Snapshot`, y `still_there` comprueba otra vez que el id, el pid, su hora de arranque y el app id siguen siendo los mismos antes de que `osyr app move front` u `osyr app where front` ([[the-box#desktops]]) toquen nada; si no, la respuesta es `APP_FRONT_GONE`. Desde el chat nunca se usa el foco en vivo: cuando la orden se ejecuta puede ser la propia ventana del chat. Fuera del chat (una orden en un terminal) la variable no existe y se usa el foco en vivo, sin contar las ventanas del propio terminal. `osyr-chat` quita la variable otra vez en cuanto termina la llamada (`_run_osyr_args`), de modo que nada más de lo que arranca la hereda, y `app run` la deja fuera de los programas que arranca.

## La herramienta `front` {#front-tool}

El modelo tiene una herramienta `front` en el portátil. No tiene argumentos y sirve para frases que se refieren a la pantalla. El `tool_front` del chat llama a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#describe}}, que trabaja en este orden:

1. Sin ventana fijada (la persona estaba en el chat): `FRONT_NONE`. Una segunda llamada en el mismo turno: `REPEATED`.
2. La pantalla está bloqueada: `FRONT_LOCKED`. Hay algo privado en la pantalla (la ventana del almacén, una contraseña mostrada, un secreto, el vídeo de una llamada; los códigos de `passwords/onscreen.py`): `FRONT_GUARDED`.
3. La ventana ha desaparecido o ha cambiado: `FRONT_GONE`.
4. `classify` clasifica la ventana: la propia de OSYR (el almacén, la ventana del secreto, el vídeo de una llamada, la pregunta de la reunión, un prompt flotante que el chat no arrancó, cualquier id `osyr-` o `falken-` que no se demuestre que es lo que nombra) nunca se lee (`FRONT_OWN`); un terminal nunca se lee (`FRONT_TERMINAL`); una ventana de la caja o de otro programa no tiene lector (`FRONT_NO_READER`). Una ventana con uno de los app id del navegador es el navegador (esos ids quedan fuera de la regla de `osyr-`); cualquier programa puede atribuirse uno, así que el paso 5 comprueba qué proceso es.
5. Una vista Falken (una ventana que una aplicación abrió para mostrar algo) se lee de nuevo a través de la capacidad de
   lectura de esa aplicación. El navegador se lee mediante `browser tabs` y `browser read`, solo cuando la última ventana
   del navegador que se miró, según la conoce el enlace del navegador, es del mismo proceso que la congelada. El título
   de la pestaña tiene que ser además el principio del título de la ventana; sin tu sí para ver la lista de pestañas no
   hay título que comparar antes de leer, así que se comprueba después, y si no coincide el texto se tira
   (`FRONT_MISMATCH`; una ventana privada no tiene pestaña actual). Como toda lectura de una página, necesita tu sí
   ([[assistant#after-firefox]]); sin él la respuesta es `FRONT_NOT_ALLOWED`.

El paso 5 nunca lee la ventana en sí: el árbol de sway, `/proc` y el archivo de petición de una vista solo dicen **cuál** es la ventana. El contenido viene de `run_app` ([[assistant]]), así que se aplican todas las reglas de una llamada a una aplicación: la pregunta para un proveedor de fuera, la pregunta de envío tras rellenar con el almacén y la marca de contenido de fuera al final del resultado, que contamina el turno. El título de un programa solo se da a un modelo local, marcado como contenido de fuera, y nunca el de un navegador.

Cada llamada deja una línea tenue en el chat, también en el prompt y en el aviso «fuera» (`visible_line`): `[looked at: Mail]`, `[looked at: a terminal (not read)]`, `[could not look: the screen is locked]`. Una mirada que la persona no pidió se ve. El rastro guarda solo códigos, nunca un título ni el texto de una página.

La herramienta `front` se rechaza en un turno que ya ha leído contenido de fuera (un correo, una página, una nota: el `sess.read_outside` del agente, también en un turno del modo conversación): la respuesta es `FRONT_AFTER_OUTSIDE` y la línea `[not looked at: this request already read outside text]`. Una mirada a la pantalla debe venir de las propias palabras de la persona, no de un texto que el modelo acaba de leer.

## Los turnos «fuera» dejan el escritorio como estaba {#away}

Cuando un turno es «fuera», {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.application_env}} da a cada llamada a una aplicación `FALKEN_STAY=1` en su entorno (nunca heredado del propio del chat). OSYR Browser abre entonces y cambia de pestaña sin llevar a la persona a su espacio de trabajo, salvo que la llamada diga que la persona pidió verlo (`screen=true`; [[falken-apps]]). `osyr app run` devuelve a la persona al espacio de trabajo en que estaba cuando un programa falla al arrancar ([[the-box#app]]). La respuesta de Super+Espacio se habla como antes; con el prompt cerrado, un turno de voz «fuera» muestra además dos avisos tranquilos (`ask.notice_heard`, `ask.notice_answer`). Esos avisos no llevan palabras de la conversación (un aviso viaja en una línea de órdenes que otras cuentas pueden leer): el primero dice «OSYR te ha oído.», el segundo «Respuesta lista: Super+A la muestra.», con como mucho el nombre propio de OSYR de la aplicación que miró la herramienta `front` (`[Mail]`, nunca un título). Durante una pantalla compartida, una grabación de pantalla o tras el bloqueo, el primero no se muestra y el segundo no lleva nombre.

## El prompt flotante {#prompt}

Super+A ejecuta `osyr-voice ask`, que envía al chat `ASK_SIGNAL` (`SIGRTMIN+7`). Si no hay ningún chat abierto, un aviso lo dice. El {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py#Server}} del chat abre entonces la ventana, o da el foco a la que está abierta:

1. Se niega mientras la pantalla está bloqueada, y cierra la ventana cuando entra el bloqueo.
2. Termina antes una ventana a pantalla completa (`end_fullscreen`), para que el prompt nunca quede oculto bajo una página que dibuje uno falso, y la barra muestra `● ASK` mientras el prompt de verdad está abierto (`osyr-status` pregunta a `ask.live_window`).
3. Crea un socket en la carpeta de ejecución oculta (`$XDG_RUNTIME_DIR/osyr/`, 0700) y un token al azar, escribe el token en un archivo 0600 allí, y arranca {{file:board/osyr/rootfs-overlay/usr/bin/osyr-ask}} en una ventana de foot (id de aplicación `osyr-ask`) con solo la ruta de ese archivo en su entorno (`OSYR_ASK_TOKEN_FILE`), nunca el token y nunca en su línea de órdenes. La ventana lee el archivo una vez y lo borra (`_take_token`), así que nada de lo que foot arranque después lo tiene.
4. Acepta un solo interlocutor: un proceso del mismo usuario, bajo la ventana de foot que arrancó, que diga el token (comparado en tiempo constante). Cualquier otro se cierra y se anota en el rastro.

La ventana muestra los tres últimos intercambios (`HISTORY_EXCHANGES`), luego el turno tal como se va escribiendo. Cada línea escrita se pone en la cola del chat como un mensaje `prompt` (`Server.line`) y se trata como palabras escritas por la persona. Una línea que parece una contraseña se rechaza y no se envía. Solo funcionan allí algunas órdenes del chat (`SLASH_OK`: `/new`, `/talk`, `/look`, `/stop` y alguna más); `/stop`, Ctrl+C en el prompt (enviado como `/stop`) y `/talk off` actúan al instante, como en el chat, y nunca se ponen en cola (`control_line` en `osyr-chat`). Las demás, y toda contraseña o secreto, necesitan la ventana propia del chat, y el prompt lo dice. El texto enviado a la ventana se limpia dos veces (por el chat y por `osyr-ask`): al terminal solo llegan caracteres imprimibles, nunca una secuencia de control, marcado ni un enlace. Escape en una línea vacía lo cierra. El texto pegado en él es una sola línea y nunca se envía solo, y Ctrl+Z y Ctrl+Y deshacen y rehacen lo que escribes ([[desktop]]).

## Las preguntas van donde está la persona {#questions}

El `where_person` del chat decide dónde se hace una pregunta de consentimiento: en el terminal del chat mientras la ventana del chat tiene el foco, como antes; si no, en el prompt flotante (`ask_in_prompt`, abierto si hace falta), con la regla de teclas del almacén de contraseñas ([[everyday-tools]]; las teclas escritas o pegadas antes de la pregunta se descartan primero):

- una letra al azar por opción (`KEYS`; nunca Y, N ni otras letras fáciles de pulsar por costumbre);
- una letra cuenta solo pulsada sola, después de que la ventana tuviera el foco y 2 segundos sin teclas;
- Escape es no, y cualquier otra tecla pulsada sola es no (`wait_alone(other=True)`; la ventana propia del almacén mantiene su regla), de modo que una letra no se puede encontrar probando teclas; 60 segundos sin respuesta (`QUESTION_WAIT`) también es no. Una pregunta rechazada por otra tecla o por el límite de tiempo no se vuelve a hacer en esa petición (se contesta no hasta la siguiente petición de la persona, `Server.new_turn`);
- el texto escrito nunca responde, ni tampoco una voz: el modo conversación solo dice las palabras fijas «Hay una pregunta esperando en una ventana de la pantalla.»

El texto de la pregunta, que puede llevar una orden o palabras de una página, se dibuja en un bloque cuyas líneas empiezan todas por `│ `, de 8 líneas como máximo (`QUESTION_LINES`); las opciones son líneas propias de OSYR fuera de él, así que un texto no puede dibujar una opción. Escribir durante una pregunta no responde nada; el prompt dice que hay una pregunta esperando. Tras la respuesta, un prompt abierto solo para la pregunta se cierra, y uno que estaba abierto devuelve el foco a la ventana que lo tenía. El terminal del chat imprime adónde fue la pregunta y la respuesta.

## Lo que esto no hace {#limits}

- El modelo nunca elige la ventana que lee, y lee como mucho una ventana por turno.
- Los terminales, las ventanas de la caja, las ventanas propias de OSYR y la pantalla de bloqueo nunca se leen; una ventana privada del navegador no tiene pestaña actual y no se lee.
- El código al que la persona dice que sí (un script, un intérprete) se ejecuta como la persona y aun así podría escribir en el prompt o enviar señales al chat; la guardia del shell rechaza esas líneas del propio asistente y pregunta por el resto ([[guards]]).
- Algunos comportamientos necesitan un escritorio real para comprobarse (una pregunta mientras la persona escribe en una página, una respuesta larga en el prompt); `docs/VOICE-ANYWHERE.md` los lista.
