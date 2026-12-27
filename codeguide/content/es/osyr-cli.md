---
id: osyr-cli
title: La orden osyr y sus respuestas en JSON
short: La orden osyr
summary: Una sola orden para la persona y para el asistente: cómo cli.py reparte el trabajo a cada espacio, la forma del resultado que devuelve toda orden, la ayuda para el modelo y la traza que deja cada ejecución.
commit: e16e5245
---

## Por qué existe esta pieza {#why}

OSYR está hecho para un modelo local pequeño. Un modelo de unos pocos miles de millones de parámetros es bueno siguiendo una receta fija y malo leyendo la salida libre de las herramientas de Linux: `nmcli`, `iw`, `lsblk` y `systemctl` imprimen cada una de forma distinta, y un error al leerlas es una acción equivocada. La respuesta del proyecto (mira [[start-here]]) es adaptar el sistema al modelo: dar a todo el sistema **una sola orden, `osyr`**, cuyas respuestas tienen siempre la misma forma.

La misma orden la usa la persona en un terminal. Así que una persona que escribe `osyr net status` y el asistente que la ejecuta obtienen el mismo programa, las mismas comprobaciones y, con `--json`, los mismos campos. Este capítulo explica cómo está montada esa orden: cómo encuentra el código correcto para una orden, qué forma tiene cada respuesta, cómo funciona la ayuda para el modelo y los pocos ayudantes pequeños que comparten todas las órdenes. Lo que hace cada orden por dentro pertenece al capítulo de su área; la lista completa está en [[commands]].

## Del teclado a una orden {#dispatch}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr}} tiene once líneas. Da nombre al proceso `osyr` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}}), pone `/usr/lib/osyr` en la ruta de importación y llama a `main()` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#main}}. Todo lo demás es un paquete de Python, `osyr`, en `/usr/lib/osyr/osyr/` (el `__init__.py` de la carpeta es una descripción de un párrafo del contrato).

### Espacios y `register` {#register}

Un **espacio** es la primera palabra después de `osyr`: `net`, `ui`, `files`, `update`... Cada espacio es un módulo (o un paquete pequeño) y cada módulo tiene una función `register(sub)`. Añade su propio subanalizador al analizador principal con `sub.add_parser(name, help=...)`, añade sus subórdenes y opciones, y asocia la función que ejecuta cada una con `set_defaults(func=...)`. `ui` es un buen ejemplo: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py#register}} registra por sí mismo `brightness`, `keyboard`, `clock` y `screenshot`, y pide a `idle`, `theme` y `display` que añadan las suyas ([[desktop]]). También añade `ui restore`, una orden solo de la persona: se deja fuera cuando el analizador se construye dentro del chat (`PERSON_COMMANDS` en `ui.py`, o `OSYR_CHAT_SESSION`).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}} es el único sitio donde existe la lista de espacios. Importa cada módulo y llama a su `register`, en una lista fija (casi alfabética); `people` ([[people-and-homes]]) se carga aparte, y solo cuando existe su archivo (un error dentro de él no se oculta). El analizador es **argparse** de la biblioteca estándar de Python, envuelto en una clase pequeña, `Parser`, cuyo `error()` lanza `UsageError` en vez de imprimir y salir. Así es como el chat del asistente puede preguntar «¿es válida esta orden?» sin que el analizador escriba en la pantalla.

:::note
`--json` se acepta en cualquier posición (`osyr net status --json`). `main` lo saca de la lista de argumentos antes de analizarla, así que ninguna orden tiene que declararlo.
:::

### Ejecutar una orden {#main}

`main(argv)` hace esto, en orden:

1. Construye el analizador y quita `--json`.
2. Comprueba si la primera palabra es una **aplicación Falken** (`falken_app`): una palabra que no es uno de los espacios propios de osyr pero es el nombre de una aplicación instalada, como en `osyr notes list`. Esas órdenes no están en el analizador; cada aplicación declara las suyas, y `falkencli.run` las gestiona ([[falken-apps]]). Un espacio propio de osyr gana siempre a una aplicación con el mismo nombre.
3. Si no, analiza los argumentos. Un error se convierte en el resultado `USAGE` con la pista «Run: osyr --help» («Ejecuta: osyr --help»).
4. Ejecuta la función de la orden, `args.func(args)`, que devuelve un `Result` (más abajo).
5. Si algo lanza una excepción, la respuesta sigue siendo un resultado, `INTERNAL_ERROR`, con la pista «A fault in OSYR itself, not something to try again» («Un fallo del propio OSYR, no algo que haya que reintentar») y la línea que dice cómo informar. Ctrl+C termina con el código de salida 130. Una clase de fallo no es un fallo de OSYR: un `OSError` sobre un archivo o una carpeta con uno de los números de error de `FILE_ERRNOS` (disco de solo lectura, sin permiso, disco lleno, no existe la carpeta...) se convierte en el resultado `FILE_ERROR`, con el lugar y el motivo en palabras sencillas de `why_not` (`_WHY` en `result.py`), porque es un problema de la persona. Una orden que lo sabe mejor ya ha respondido con sus propias palabras (como hace `osyr passwords export` con `CANNOT_WRITE`), así que esto es la red de debajo; el lugar se sigue trazando como un cuelgue, para que se encuentre una orden que debería haberlo recogido.
   Qué `OSError` cuenta lo decide `persons_file_error` en `cli.py`: los errores de disco (`DISK_ERRNOS`: solo lectura, lleno, sin permiso, entrada/salida) cuentan siempre que nombren un archivo,
   pero «no existe el archivo» y parecidos solo con una ruta completa fuera de los sitios propios de OSYR (`SYSTEM_PLACES` y las carpetas `osyr` de la persona); un error al arrancar un programa, o un archivo propio de OSYR que falta,
   sigue siendo `INTERNAL_ERROR` ([[glossary#file-error]]).
   (Novedad de la v0.72.0.)
6. **Deja una traza** (`trace.record`) de las palabras de la orden, su código de resultado y cuánto tardó. Nunca sus argumentos ni su respuesta. Las trazas son lo que recoge el informe de problemas ([[diagnostics]]). Dos excepciones registran solo los fallos: `clipboard record`, que se ejecuta en cada copia, y un resultado marcado como `quiet` (desde la v0.73.0: una respuesta ok que no hizo nada, como la ejecución por un temporizador de los recordatorios que no tenían nada que decir, `remind.py`).
7. Imprime el resultado y sale con 0 (`ok`) o 1.

## La forma de toda respuesta: Result {#result}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/result.py#Result}} es lo único que devuelve una orden. Sus campos:

| Campo | Significado |
| --- | --- |
| `ok` | verdadero o falso |
| `code` | un código estable en inglés, `OK` o un error como `NET_NO_LINK`; es lo que usan los scripts y el modelo para ramificar |
| `data` | solo lo necesario, como un diccionario pequeño |
| `hint` | el paso siguiente sugerido, en una línea |
| `confirm` | un token, fijado cuando la orden se niega a hacer algo destructivo hasta que se confirme |
| `text` | la misma respuesta para una persona (no forma parte del JSON) |
| `say` | para la respuesta de una aplicación, una frase para decir en voz alta (solo se añade al JSON cuando está fijada) |
| `quiet` | una respuesta ok que no deja ninguna línea en la traza (no forma parte del JSON) |
| `trace` | recuentos extra y palabras fijas para la línea de traza (nunca el contenido) |

`emit(as_json)` lo imprime. Con `--json` la línea es `{"ok", "code", "data", "hint", "confirm"}` (más `say`). Sin él, la persona recibe el `text`, o `ERROR <code>` cuando no hay ninguno, y luego la pista; un fallo va a la salida de error estándar. `fail(code, hint, data, text)` es la forma corta de construir un resultado fallido. `REPORT` es una frase compartida («the user types /report in the chat, or runs osyr-diag») que las pistas añaden tras un fallo, para que el modelo sepa que no debe ejecutar él mismo el diagnóstico.

:::why
Dos reglas mantienen al modelo fuera de problemas. El **código** es estable y está documentado, así que una receta puede decir «si `NET_NO_LINK`, haz X» en vez de analizar palabras. La **pista** pone el paso siguiente en la respuesta, así que el modelo no tiene que recordarlo. Una pista es además una instrucción que el modelo va a seguir, por lo que las pistas se escriben con cuidado.
:::

### Confirmar algo destructivo {#confirm}

Una orden que borra, sustituye o envía algo no lo hace la primera vez. Devuelve `ok: false`, el código `CONFIRM_REQUIRED` y un token de un solo uso en `confirm`, con la pregunta en la pista (por ejemplo en `files.py`, `archive.py`, `box.py`, `ai.py`). La orden solo se ejecuta cuando se vuelve a llamar con `--confirm <token>`. En el chat, el propio chat añade `--confirm` después de que la persona diga que sí; una orden escrita por el modelo que ya lleva `--confirm` o `--elevated` se rechaza con `USAGE` (en `osyr-chat`; mira [[guards]]).

## Ayuda para el modelo: help_for y validate {#help}

Las instrucciones fijas del asistente nombran las órdenes pero no pueden contener todas las opciones de todas las órdenes. Por eso el chat le pide ayuda a `cli.py` solo cuando hace falta:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#validate}} dice si una orden existe y se analiza, y devuelve el error en caso contrario. El chat la llama antes de pedirle a la persona que apruebe una orden, para que a nadie se le pregunte por una orden que no existe, y el modelo recibe el error para corregirse. Para una aplicación Falken acepta la orden: la aplicación comprueba sus propios argumentos.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_request}} dice si las palabras son una petición de ayuda (`screen record --help`). Cuenta solo cuando cada palabra antes de `--help` es el nombre de una orden: en `box run du -h x` el `-h` pertenece a `du`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_for}} escribe esa ayuda: una línea de uso, las subórdenes y las opciones, cada una con el texto de ayuda del analizador, cortado a 1500 caracteres. Oculta lo que el modelo no debe ver: las opciones cuyo nombre coincide con `HIDDEN_OPTION` (`password`, `key`, `secret`, `token`, `insecure`, `yes`, `confirm`, `elevated`) y los pasos que el sistema ejecuta por sí mismo (un texto de ayuda que empieza por `(at boot)`, `(emergency` o `(desktop start)`, o suprimido). La orden propia del mantenedor (`release`, en `UNLISTED` de `cli.py`) no está en ninguna línea de uso, lista de opciones ni ayuda, para nadie: solo se llega a ella escribiéndola. El completado del shell sí la ofrece.

El chat usa estas tres en `osyr-chat` (las llamadas `osyr_cli`, mira [[assistant]]); el nombre de la herramienta en la traza lo construye `command_words`, que conserva solo nombres de subórdenes, nunca un argumento.

## Ayuda para las personas y para el modelo: help.md {#doc}

Un solo archivo contiene la documentación de usuario, {{file:board/osyr/rootfs-overlay/usr/share/osyr/help.md}}. Es Markdown: cada sección `##` es un tema. Lo leen tres programas:

- {{file:board/osyr/rootfs-overlay/usr/bin/osyr-help}} (Super+F1 en [[glossary#sway|sway]]) lo muestra en un terminal, en color, mediante `less`; con `--plain` lo imprime sin formato.
- La página de ayuda del sitio web se hace a partir de él con `scripts/render-web.py`.
- `osyr doc` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/doc.py}}) lo busca, para el asistente y para la persona.

`osyr doc` sin palabras lista los temas. Con palabras, `doc` puntúa cada sección (`score`): las palabras que están en el título cuentan tres veces, las del cuerpo una, y una línea oculta `<!-- search: ... -->` al final de una sección añade más palabras (otras formas de decirlo, en español y en otros idiomas) que nunca se muestran; que la pregunta entera aparezca como frase en esas palabras suma dos más. Devuelve las dos mejores secciones, cortadas a `MAX_CHARS` = 3000 caracteres en total. Cuando nada coincide, el código es `DOC_NOT_FOUND` y la pista dice que se diga así y que no se inventen pasos.

### Versiones: `osyr doc changes` y `osyr version` {#version}

`osyr doc changes [vX.Y.Z]` lee {{file:board/osyr/rootfs-overlay/usr/share/osyr/changes.md}}: una sección `##` por versión. El archivo es una copia en texto plano del registro de cambios del sitio web, escrita por {{file:scripts/changes-md.py}}, que conserva las `KEEP` = 6 versiones más nuevas (`tests/doc_cases.py` falla mientras los dos difieran). La primera sección es la versión del **código** instalado, porque el archivo llega con una actualización de código.

`osyr version` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/version.py}}) imprime la versión, el commit y la fecha de la construcción, la ranura del sistema (A o B, [[boot-and-slots]]), el commit de la última actualización de código y el modelo de IA. La versión que muestra es `newest()` de `changes.md`, recurriendo al `build-info` de la imagen. `osyr version --sync` (oculta de la ayuda) la ejecuta root en cada arranque `osyr-version-sync.service`: escribe esa versión en `/etc/osyr/build-info` y `/etc/os-release`, para que los dos sigan siendo correctos tras una actualización de código o una vuelta atrás ([[updates]]).

## Pequeños ayudantes que comparten todas las órdenes {#helpers}

| Archivo | Qué da |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/yesno.py}} | `yes()`, `no()` y `always()`: una respuesta escrita a una pregunta en los siete idiomas (`y`, `sí`, `oui`, `ja`, `sì`, `sim`...). Una respuesta vacía es el valor por omisión de la pregunta. Escrito después de que «oui» y «ja» se tomaran por un no. `typed()` hace la pregunta de una orden en lugar de `input()`: solo cuentan las teclas pulsadas después de la pregunta, y un texto pegado espera a Enter. Cuando siguen llegando teclas, la respuesta es `stuck` (vacía, o "n" donde el valor por omisión es sí) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/term.py#read_password}} | lee una contraseña mostrando un `*` por carácter; funcionan Retroceso y Ctrl+U. Lo que se escribió o se pegó antes de la petición se descarta, y, si las teclas no cesan, se espera a que paren (v0.76.0), así que un solo pegado no puede contestar una contraseña y su repetición |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}} | da al proceso su propio nombre en `ps`, `pgrep` y `top`, para que `pkill python3` nunca termine el asistente ni los servicios de OSYR |

`procname.own` escribe el nombre corto del kernel (`/proc/self/comm`, 15 bytes) y luego la línea de órdenes en la propia memoria del proceso (`/proc/self/mem`), sin ningún paquete extra. Si no puede, deja el nombre como estaba: nunca puede impedir que un programa arranque.

## Compleción con Tab {#completion}

En un terminal, Tab completa las órdenes de `osyr`. Las palabras vienen del propio analizador de la orden: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/completion.py}} recorre `build_parser()` y da, para cada nivel, sus subórdenes y opciones, y nombres de archivo solo donde un argumento recibe un archivo (por su nombre: `file`, `path`, `folder`...). Las opciones que llevan un secreto o se saltan una pregunta, y los pasos que se ejecutan al arrancar, se dejan fuera, como en la ayuda del asistente (`cli.HIDDEN_OPTION`). Las palabras son **estáticas**: no se lee nada de la caja fuerte, de los archivos ni del sistema cuando se pulsa Tab, así que es instantáneo y no puede revelar un secreto.

{{file:scripts/gen-osyr-completion.py}} escribe el resultado como un script de bash autónomo, {{file:board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash}} (la imagen tiene la compleción integrada de bash pero no el paquete bash-completion), y `--check` falla cuando el archivo entregado no es lo que da el analizador ahora. El `.bashrc` de la persona lo carga ([[install-and-first-start]]). `tests/completion_cases.py` ejecuta compleciones reales en bash.

## Lo que esto da y lo que no {#limits}

- El contrato es el mismo para todas las órdenes, pero cada orden rellena `data` como lo necesita; la página [[commands]] de la guía lista las órdenes, no los campos.
- La ayuda para el modelo (`help_for`) es una comodidad, no una medida de seguridad: lo que el modelo puede ejecutar lo deciden las guardias ([[guards]]).
- `osyr doc` encuentra secciones por palabras compartidas, no por significado, así que un tema necesita las palabras que usa la gente (para eso están las líneas ocultas `search:`).
