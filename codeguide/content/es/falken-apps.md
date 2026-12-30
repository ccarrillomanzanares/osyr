---
id: falken-apps
title: Las aplicaciones Falken
short: Aplicaciones Falken
summary: Notas, Agenda, Correo, el navegador y el resto: cómo declara capacidades una aplicación, cómo se convierten en órdenes y herramientas, a quién se le pregunta, las vistas y el deshacer.
commit: c938481d
---

## Por qué existe esta pieza {#why}

OSYR viene con quince aplicaciones pequeñas: Notas, Agenda, Contactos, Correo, el navegador, Documentos, Hojas, Presentaciones, Diagramas, Fotos, Música, Vídeos, Noticias, Tiempo y Mapas. Se llaman **aplicaciones Falken**. Falken es un proyecto abierto aparte (un «perfil de aplicación nativo para agentes»); OSYR lleva una copia. La copia está en {{dir:board/osyr/rootfs-overlay/usr/lib/falken/}}, y {{file:board/osyr/rootfs-overlay/usr/lib/falken/VERSION}} registra de qué commit del repositorio de Falken viene.

El problema que resuelve Falken: una aplicación escrita para una persona tiene botones y diálogos, y un asistente no puede usarlos con seguridad. Una aplicación Falken **no tiene pantalla ni hace preguntas**. Solo dice lo que puede hacer (sus **capacidades**: «añadir una nota», «mover una cita», «enviar un correo») y cuánto riesgo tiene cada una. El sistema operativo, al que Falken llama el **anfitrión**, hace todo lo que rodea a eso:

- decide si la persona debe decir que sí primero;
- comprueba después que la cosa ocurrió de verdad;
- escribe una línea en un registro;
- muestra los resultados en una ventana;
- deshace el último cambio cuando se le pide.

Así, quince aplicaciones se comportan de la misma manera, y ninguna puede olvidarse de preguntar. El modelo recibe órdenes cortas y regulares, y la seguridad vive en un código que no puede saltarse.

## Las partes {#parts}

| Parte | Dónde | Trabajo |
| --- | --- | --- |
| el ayudante para escribir una aplicación | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} | un servidor MCP en pocas líneas: declara capacidades con `@app.capability(...)` |
| el anfitrión | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py}} | arranca las aplicaciones, pregunta, comprueba, registra, deshace, abre vistas |
| la ventana de vista | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}} | dibuja un resultado en una ventana de terminal |
| la línea de órdenes de OSYR para ellas | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} | convierte capacidades en `osyr notes add ...` |
| las aplicaciones | {{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/}} | un manifiesto `<nombre>.json` y una carpeta cada una |
| el dibujo propio de la oficina | `falken/draw.py`, `pdf.py`, `ttf.py`, `picture.py` | gráficos, presentaciones y PDF hechos solo con la biblioteca estándar |

Todo lo de la biblioteca Falken usa solo la biblioteca estándar de Python, así que cabe en la imagen.

## Una aplicación es un servidor MCP {#mcp}

**MCP** (Model Context Protocol) es una forma estándar de que un programa ofrezca «herramientas» a un asistente. Una aplicación Falken es un servidor [[glossary#mcp|MCP]] sobre su entrada y salida estándar: un mensaje JSON por línea. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/mcp.py}} es lo mínimo, escrito a mano porque [[glossary#buildroot|Buildroot]] no tiene una biblioteca MCP. Contiene el `Client` que usa el anfitrión para arrancar una aplicación como proceso hijo y hablar con ella, con un límite de tiempo (`timeout`, 30 s) para cada respuesta.

Una aplicación se instala con un **manifiesto**, por ejemplo {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes.json}}: un `name`, una `description` (es lo que lee el asistente para decidir *cuándo* usar la aplicación) y un `command`. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#load_manifests}} lee los archivos `.json` de tres sitios, en orden: la carpeta `apps` junto a la biblioteca (en OSYR es `/usr/lib/falken/apps`), `/usr/lib/falken/apps` y `~/.local/share/falken/apps` de la persona; gana el primero con un nombre dado, así que un archivo de una persona nunca puede sustituir a una aplicación del sistema.

### Declarar una capacidad {#capabilities}

En {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} una capacidad es una función de Python con un decorador. El decorador toma:

- `risk`: uno de `read`, `create`, `modify`, `delete`, `send`, `spend`, `grant` (dar un permiso, aprobar), `stop` (parar, reiniciar, restablecer) (`RISKS` en `falken/__init__.py`);
- `params` y `required`: los argumentos, como un esquema JSON;
- `postcondition`: cómo comprobar después que funcionó;
- `preview`: una función que dice lo que *haría*, sin hacerlo;
- `undo`, `view`, `confirm`, `listed`, `network`, `secrets` y alguno más.

Estos se convierten en las pistas estándar de la herramienta MCP (`readOnlyHint`, `destructiveHint`; la tabla `ANNOTATIONS`) y en los campos propios de Falken en `_meta` (claves como `falken/risk`, llamadas `META_RISK`... en `falken/__init__.py`). La aplicación nunca le pregunta nada a la persona y nunca escribe el registro: el archivo lo dice en su cabecera. Cuando el anfitrión pasa `falken/dry_run`, la aplicación solo responde con su vista previa.

Un vistazo a {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes/notes_app.py}} muestra el patrón: `list` y `find` son `read`; añadir una nota es `create`; cambiar una parte es `modify`; mover una nota a la papelera es `delete`. No se destruye nada: cada cambio conserva la versión anterior en `~/Notes/.versions`, y borrar mueve la nota a `~/Notes/.trash`. Las propias notas son archivos Markdown normales en `~/Notes`, que cualquier otro programa puede leer; las demás aplicaciones guardan sus datos de la misma manera, en formatos corrientes (un calendario `.ics`, una libreta de direcciones `.vcf`, `.odt`, `.ods`, `.odp`, `.drawio`, Maildir).

## Lo que hace el anfitrión en cada llamada {#host}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#call}} y el `_call` interior hacen esto, en orden:

1. **Arrancar** la aplicación y leer sus capacidades.
2. **Mirar el riesgo.** Solo `read`, `create` y `modify` se ejecutan sin preguntar (`UNASKED_RISKS`). Se pregunta primero al usuario con cualquier otro (`delete`, `send`, `spend`, `grant`, `stop`, una capacidad que no declara ningún riesgo, `unknown`, o un riesgo que este anfitrión no conoce), y cuando la capacidad lleva `falken/confirm`. Todavía no se ejecuta nada. El anfitrión le pide a la aplicación su **vista previa**, crea un **token** aleatorio de un solo uso, guarda *solo un hash de él* (`_key`) en `pending.json` en la carpeta de estado, y responde `CONFIRM_REQUIRED` con el token. El token vale `TOKEN_TTL` (300 s).
3. La llamada se **repite con `--confirm TOKEN`**. El token debe ser el mismo, no haber caducado y ser para los mismos argumentos, o la respuesta es `CONFIRM_INVALID`. El asistente solo puede pasar el token después del sí de la persona (cómo pregunta el chat está en [[assistant]]).
4. **Ejecutarla.**
5. **Comprobarla**: si la capacidad tiene una `postcondition`, el anfitrión llama a una capacidad de *lectura* y compara (`verify`, `matches`); solo una capacidad `read` puede hacer la comprobación. Si la comprobación falla, la respuesta pasa a ser `NOT_VERIFIED`. Si la comprobación ni siquiera pudo ejecutarse, la acción se da por hecha pero «no confirmada», y la pista dice que *no se repita* (un correo que probablemente se envió nunca debe enviarse dos veces).
6. **Registrarla**, en el registro de auditoría de la persona `~/.local/share/falken/audit.jsonl` (`audit`). Los argumentos secretos se sustituyen por `[secret]`, y el texto libre de la capacidad (el parámetro marcado `contentMediaType`) conserva solo sus primeros 60 caracteres y su longitud (`redact`, `LOG_TEXT`). Una petición que espera un sí, y un token que se rechaza, también se registran.
7. **Mostrar** una vista si la respuesta tiene una (siguiente sección).

Conviene conocer dos casos especiales. Una capacidad marcada `risk_by_preview` («pulsar un botón» del navegador) tiene el riesgo que informa su vista previa (lo que informa el navegador está en [[falken-apps#browser-asks]]); la vista previa se pide primero en cada llamada que no lleva token, y puede subir el riesgo pero nunca bajarlo. Y cada llamada que llega al navegador a través del `call` del anfitrión (también la que hace otra aplicación dentro de su propia llamada, como hace Noticias para abrir una historia) añade un byte a un archivo de la sesión (`note_browser_reached`). El chat compara su tamaño antes y después de una llamada, así que sabe cuándo un resultado puede llevar el texto de una página web.

Hay una entrada más, para programas de OSYR y nunca para el asistente: `request_meta` de `_call` (el argumento `meta` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}). Otra orden de OSYR del mismo proceso puede añadir claves al `_meta` de la llamada real; viajan por la entrada estándar de la aplicación, no se escriben en el registro de auditoría, y la aplicación las lee como `app.meta`. El modo timbre lo usa para que Mail añada cabeceras `X-OSYR-Ring` a una invitación de llamada ([[calls#ring-mode]]): la aplicación Mail las acepta solo desde `_meta`, solo con la forma estricta y solo para un correo con un destinatario.

:::why
El token se guarda con hash porque `pending.json` está en la carpeta de la persona, que un programa del asistente podría llegar a leer. Lo que hay en el disco no sirve para repetir una llamada; el token real viaja solo hasta quien le pregunta a la persona.
:::

## Vistas: lo que mira la persona {#views}

Una capacidad de lectura puede responder con una **vista**: un documento o una lista pensados para los ojos de la persona. La aplicación no dibuja nada. El anfitrión escribe un pequeño archivo de petición en la carpeta de la sesión (`view-<app>.json`: qué capacidad y qué argumentos), abre una ventana con {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#open_view}}, y la ventana ({{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}}) vuelve a llamar a esa capacidad cada 0,3 segundos (`POLL`), así que siempre muestra el trabajo tal como está ahora. La ventana es el terminal de OSYR, `foot`, ejecutando `falken.view`; dibuja solo con el negrita, el tenue, la cursiva y el inverso del propio terminal, y muestra imágenes como sixel (un formato de imagen para terminales) cuando puede. Una vista que está abierta mantiene un bloqueo (`view_alive`), así que ningún número de proceso viejo puede equivocarse. El asistente recibe solo los `data` cortos de la respuesta, no la vista.

Novedad de la v0.72.0: los `data` de la llamada dicen también dónde está la ventana de la vista. Tras abrirse una vista, el host llama a {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#view_place}}, que pregunta a `desks.where_view` de OSYR ([[the-box#desktops]]) y añade `desktop`, `screen` y `desktop_shown` ([[glossary#place]]); sin sway o sin OSYR no añade nada.

`osyr <app> hide` cierra la ventana. Una ventana que se cae deja su traza de error en `~/.local/state/falken/views.err` (`error_file`); pasados 64 KB (`ERR_MAX`) el archivo se aparta a `views.err.old` y se empieza uno nuevo.

## Deshacer {#undo}

Cada respuesta correcta puede llevar un `undo`: la llamada que revierte la acción. El anfitrión la guarda en la entrada del registro. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#undo}} encuentra la última acción que salió bien, que tiene un `undo` y que no se había deshecho ya (`last_undoable`), y ejecuta esa llamada **por la misma puerta que cualquier llamada**: si el deshacer es en sí un borrado, se pregunta a la persona. Pedirlo otra vez revierte la anterior. Cuando la llamada viene del chat, `OSYR_CHAT_SESSION` mantiene separadas las conversaciones: «deshaz eso» en un chat nunca deshace el cambio de otro chat. Desde un terminal no hay sesión, y el deshacer revierte el último cambio.

## De las capacidades a las órdenes `osyr` {#commands}

El asistente y la persona usan las aplicaciones como órdenes `osyr` normales: `osyr notes add ...`, `osyr agenda list`. Esto lo hace {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}}. Las órdenes **no** están en el analizador de [[osyr-cli]]; el repartidor de `cli.py` ve que la primera palabra es una aplicación instalada (`names()`) y llama a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}.

Nada en `falkencli.py` conoce ninguna aplicación. A partir del esquema de cada capacidad construye:

- la **línea de uso** (`usage`): los argumentos obligatorios en orden, los opcionales como `--name value`;
- el texto que lee el modelo (`command_lines`), con las propias `instructions` de la aplicación;
- dos órdenes que cada aplicación recibe del anfitrión: `undo` y (si tiene una vista) `hide`.

Un texto libre (el parámetro cuyo esquema tiene `contentMediaType`) va el último, entre comillas, o aparte en `--text` para textos largos con comillas o líneas. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#parse}} lee lo que un modelo pequeño escribe con soltura: una frase entre comillas es un argumento, las palabras sin comillas se unen en uno, un número va donde se quiere un número, una lista se acepta como JSON o como una palabra. Cuando las palabras se pueden leer de **dos** formas se niega y dice cómo escribirlas (`readings`); nunca adivina.

Tres órdenes son solo para la persona: `osyr mail account` (pide una contraseña sin eco, y se niega con `USER_ONLY` cuando no hay terminal o se usa `--json`) y `history_clear` y `history_pause` del navegador (`PERSON_ONLY`). El asistente nunca debe pedir la contraseña del correo en el chat.

`osyr mail account` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/mail/mail_account.py}}) hace sus preguntas en el idioma de la persona, en los siete (`T`); la letra del sí es la local (`s`, `o`, `j`, `y`) y `y` siempre vale. Los mensajes de error del propio servidor de correo siguen en inglés. En Documentos, `documents.new` a partir de una nota empieza el documento con la línea de título de la nota si la tiene (`'# '`) y enumera las partes numeradas en su respuesta (`part_numbers`, hasta 40 partes), para que un cambio posterior nombre la parte correcta. Cuando una parte reescrita de un documento o de una nota conserva como mucho una cuarta parte de las palabras de la parte antigua (`lost_words`), la respuesta añade una sola indicación de cómo deshacerlo. El consejo de Hojas para sumar solo algunas filas (no hay `SUMIF`): una columna de `IF(...)` y un `SUM` de ella.

Se hicieron más claras respuestas pequeñas: al listar el correo se dice «, none unread» cuando no hay nada sin leer; el deshacer de Hojas nombra las celdas con error de la hoja restaurada (hasta 10, luego «and N more»); y Agenda lee un mes suelto («diciembre», «diciembre de 2026») como el final de una repetición en el último día de ese mes (`month_end`).

`find_event` de Agenda (`agenda_app.py`) actúa sobre una cita solo cuando **todas** las palabras de la petición están en su título; las palabras de día y hora («la cena con Ana el viernes») no son palabras del título, y un día dicho así se lee como el día. Cuando solo coinciden algunas palabras no se cambia ni se borra nada: la respuesta es `NOT_FOUND` con las citas más cercanas en `next`. `find` de Correo se detiene tras los `MAX_FIND_SCAN` (3000) correos más nuevos de una carpeta y lo dice, nombrando las carpetas, sin sugerir «otra fecha»; la lista de correo dice cuántos correos de toda la carpeta están sin leer cuando eso difiere de los listados (así «, none unread» ya no puede ocultar un correo antiguo sin leer).

Cómo se convierten estas capacidades en las herramientas del asistente en un turno del chat está en [[assistant]]; lo que hace el sí/no de la ventana también está allí. Este capítulo se detiene en la respuesta del anfitrión.

## El navegador {#browser}

La aplicación del navegador ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) es la más delicada, porque trabaja en el navegador de la propia persona, OSYR Browser, con las cuentas en las que tiene la sesión iniciada. OSYR Browser es la compilación que hace OSYR del código de Firefox; cómo se instala, se arranca, se coloca y se cierra está en [[the-box#other-browser]]. Nada lo arranca con automatización, así que a ningún sitio se le dice que lo maneja un programa. Estas son las piezas entre el asistente y una página:

| Pieza | Dónde | Tarea |
| --- | --- | --- |
| la aplicación | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py}} | las capacidades (`open`, `read`, `follow`, `fill`, `press`, `tabs`...), qué haría cada una y cuánto riesgo tiene |
| el enlace | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}} | un pequeño programa en segundo plano entre la aplicación y el navegador; guarda los permisos de la persona y comprueba cada petición ([[falken-apps#firefox]]) |
| el anfitrión nativo | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} | lo arranca el propio navegador; pasa mensajes entre la extensión y el enlace |
| la extensión | {{dir:package/falken-browser-ext/}} | lee y actúa dentro de una página, solo en la pestaña que dice el enlace |

Las reglas del código:

- **No se lee ni se hace nada en una página sin el sí de la persona**, dado para una sola petición ([[falken-apps#grants]]). Abrir una dirección no necesita ese sí, pero leer lo que ha llegado sí lo necesita.
- La extensión **rechaza** los campos de contraseña, de código de un solo uso y de tarjeta: nunca devuelve sus valores, y se rechaza rellenarlos (`SENSITIVE_FIELD`). `policy.js` decide qué campos son. Es una versión de `policy.c`, que se conserva como referencia: las pruebas pasan los mismos datos por los dos. La persona escribe ese campo en la ventana, o lo rellena la bóveda de contraseñas ([[everyday-tools#passwords]]) tras la tecla de la persona, en el origen exacto, solo en el marco principal.
- Cuando el gestor no encuentra contraseña para el sitio exacto de la página, `browser.autofill` (`autofill` en `browser_app.py`) contesta `NO_ENTRY_FOR_SITE`. Si el gestor dice que hay entradas guardadas para otras direcciones (`near_count`), la pista para el asistente añade solo **cuántas** y que la persona puede verlas con `osyr passwords list` en un terminal; los nombres de los sitios no se dan al asistente.
- Abrir una dirección usa la vista previa de la capacidad (`falken/address`), de modo que el sistema pueda preguntar por una dirección que la persona no escribió antes de que salga nada.
- Escribir en un campo cuenta como `send` (el script de la página lo lee al instante), salvo que sean palabras que la persona escribió en esta conversación.
- Una descarga va a `~/Downloads` con las reglas de `browser_download.py`: solo http(s), un límite de tamaño, un nombre nuevo, nunca un archivo ejecutable.
- Las carpetas propias de la aplicación las crea y comprueba `private_dir`: se rechaza una carpeta que sea un enlace, y solo su dueño puede entrar (modo 0700). Toda carpeta que falte por el camino se crea también con ese modo ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}), porque `os.makedirs` de Python solo da el modo a la última.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) es la tecla Super+O: un pequeño menú donde la persona escribe una dirección o unas palabras, y luego ejecuta `osyr browser open`, la misma orden que usa el asistente. Con su única opción, `--new-tab` (Super+T), añade `--new-tab` a esa orden. Para la persona las dos teclas acaban igual: un navegador que ya funciona recibe la dirección en una pestaña nueva ([[falken-apps#person-open]]).

### Leer y actuar en una página {#basics}

`browser read` da el texto de la página, cortado a 2.200 caracteres (`READ_MAX`; el triple con `more`), y hasta 30 enlaces, botones y campos numerados (`ITEMS_MAX`). `follow`, `fill` y `press` usan esos números. El número pertenece a un documento de una pestaña: si la persona cambió de pestaña, o la página es otra, la respuesta es `NO_SUCH_ITEM` («vuelve a leer») y no se toca nada.

- **`press`** mira primero. Su vista previa dice qué haría el botón, con cada campo que enviaría un formulario, y recibe de la página un *tique*. La pulsación de verdad lleva ese tique, y el lector de la página solo la hace si el elemento sigue siendo el que enseñó la vista previa. Un formulario con más de 30 campos (`FIELDS_SHOWN`) se rechaza con `TOO_MANY_FIELDS`: lo pulsa la persona.
- **`follow`** abre la dirección que se le enseñó a la persona. Si el enlace cambió entretanto, la respuesta es `PAGE_CHANGED`.
- **`open`** nunca escribe encima de una pestaña en la que el asistente no puede actuar: crea una nueva. Cuando la página se abrió pero aún no se puede leer, la respuesta lo dice y lleva `grant`, y entonces el chat pregunta a la persona.
- **`back`, `forward`, `reload`** y los cambios de pestaña son operaciones del propio navegador, nunca de la página.
- **Marcadores e historial.** Los marcadores son `~/Bookmarks.html`, un formato que otros navegadores importan. El
  historial en el que buscan las herramientas es un pequeño archivo propio (`history.tsv`) con las páginas a las que una
  orden pasó y que además pudo leer en esa misma llamada (`open`, `follow`, `back`, `forward`, `reload`). Una página que
  abre la persona, o una leída después con `browser read`, no se añade. Sin palabras de búsqueda, y nada mientras la
  persona lo tiene en pausa. `browser history` siempre se pregunta antes.

### Una llamada, un límite de tiempo {#call-time}

El anfitrión da a una aplicación 30 segundos para responder a una petición, y una sola llamada al navegador puede tener que esperar varias veces: al enlace, al navegador, a una página, a su lector. Por eso las esperas que solo miran se cortan 25 segundos después de empezar la llamada (`CALL_WAIT`). Antes de algo que cambia una página o el navegador, `room` en {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} comprueba que su espera completa todavía termina antes de los 28 segundos (`HARD_WAIT`). Si no, no se hace nada, y la respuesta es la que esa acción ya da cuando falla sin efecto, como `PAGE_NOT_ANSWERING`.

`PAGE_NOT_READY` significa otra cosa: la acción se hizo y su página aún está llegando, así que el paso siguiente es `browser.read`. Y cuando la falta de tiempo recortó la espera de una página, una página que no cambió nunca se da como la nueva.

### A dónde va una apertura {#routing}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} mira quién lo pide y qué pide.

| Quién abre, y qué | Qué pasa |
| --- | --- |
| cualquiera, sin dirección o solo con un nombre como «Firefox» o «el navegador» | se muestra OSYR Browser, arrancándolo si hace falta ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| la persona (Super+O, un enlace de un terminal, `osyr browser open`, el botón de una vista), una dirección | el `--open` del lanzador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}): arranca el navegador con la dirección, o se la da al que ya funciona |
| el asistente, una dirección | por el enlace; un navegador cerrado se arranca antes sin dirección ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), y nunca se escribe encima de una pestaña restaurada |

Un navegador que OSYR no tiene (Chrome, Chromium, Edge, Safari) da `NOT_ON_OSYR`, y no se busca nada. Con más palabras («firefox download») es una búsqueda. Una orden cuenta como del asistente cuando están puestas las variables de entorno del chat, salvo que venga del botón de una vista. El lanzador no acepta ninguna dirección del asistente. Si la apertura de la persona llega a un navegador en marcha al que no se le puede dar la dirección, el resultado lo dice (`delivered: false`).

**Quedarse donde está la persona.** Cuando la persona habló o escribió desde otra ventana ([[voice-anywhere#away]]), el chat pone `FALKEN_STAY=1` en el entorno de la aplicación ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} lo lee). Entonces `open` no pone el foco en la ventana del navegador, y un navegador que tenga que arrancar se coloca sin mover a la persona. Una llamada con `screen` verdadero (la persona pidió verlo) la mueve como antes. OSYR no puede saber si el navegador movió la pantalla por sí mismo, así que la pista dice que no se afirme que la persona se quedó (`FX_STAY_HINT`). Un cambio de pestaña que el navegador no hizo falla con `FIREFOX_NO_SWITCH` en vez de decir que está hecho.

**Dónde está la ventana del navegador.** `browser open` y `browser tabs` añaden a los datos de su resultado el lugar de la ventana del navegador: `desktop`, `screen` y `desktop_shown`, leídos de sway por {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (mediante `desks.where_pid`, [[the-box#desktops]]; de varias ventanas, la mirada en último lugar). Sin sway, o si aún no hay ventana, los campos no se ponen. El motivo es una conversación real del 22 de diciembre de 2026 que preguntó «¿dónde está el navegador?» seis veces y no recibió ni una palabra sobre escritorios.

### Qué pregunta el navegador {#browser-asks}

Estas preguntas se suman al permiso para actuar en la página ([[falken-apps#grants]]). Son las preguntas normales del anfitrión sobre una acción con riesgo, y enseñan lo que va a pasar.

- **Toda pulsación se pregunta**, y también cada casilla u opción de un formulario y cada cambio o cierre de pestaña ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}), porque ahí las cuentas de la persona tienen la sesión iniciada. Una pulsación normal cuenta como `send`.
- **Lo que dice la pregunta** sale de lo que el elemento de la página dice de sí mismo ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}): que parece un pago, o que envía, borra, da un permiso o detiene algo.
- **Solo las palabras del propio elemento**: su texto, `aria-label`, `aria-labelledby`, `title` y el `alt` de una imagen que tenga dentro (`own` en `reader.js`), nunca el título de la página. `words_risk` las compara con listas de palabras en los siete idiomas de OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), sin contar mayúsculas, acentos, caracteres invisibles ni letras de aspecto parecido. `judged_words` añade a la pregunta las palabras que decidieron cuando no son las que se ven.
- **Botones y enlaces son distintos.** En un botón una palabra cuenta esté donde esté. Un enlace casi siempre es navegación, así que ahí solo cuenta como la acción de la etiqueta (al principio, o al principio de una parte; en alemán también al final). Algunas etiquetas enteras son inocuas, como «continue reading» (seguir leyendo) o el «accept all» de un aviso de cookies (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Formularios.** Un campo de tarjeta o una dirección de pago es `spend`. Cualquier otro formulario que envía es `send`, salvo un `get` al mismo sitio sin ningún campo sensible, que se juzga por las palabras de su botón.
- **Los enlaces también por su dirección.** `path_risk` busca palabras como delete, logout, confirm o subscribe en la ruta, en una ruta tras `#` y en valores como `action=` (`PATH_WORDS`). `follow` pregunta entonces, mostrando la dirección.
- **Los números de pestaña** son los de la última lista que se le enseñó al asistente: si las pestañas han cambiado, `switch` y `close` responden `TABS_CHANGED` y no se hace nada.

Las listas de palabras son palabras, no comprensión: un botón con otro nombre se pregunta como una pulsación normal. Lo que el chat pregunta sobre direcciones web después de leer una página está en [[assistant#after-firefox]].

## El enlace con OSYR Browser {#firefox}

El enlace es el único camino del asistente a una página. Escucha en dos sockets en `$XDG_RUNTIME_DIR/falken/browser`, una carpeta en la que solo puede entrar la persona: `control.sock` para los programas de OSYR (la aplicación, el chat, el lanzador, la bóveda) y `engine.sock` para el anfitrión nativo del navegador.

- **La extensión** está en {{dir:package/falken-browser-ext/firefox/src/}}: id `falken-browser@osyr.org`, no permitida en ventanas privadas. `background.js` mantiene abierto el puerto nativo y un puerto por cada página que lee. **Ninguna página tiene un script suyo hasta que el enlace lo dice**: entonces el fondo pone `policy.js`, `reader.js` y `content.js` en esa única pestaña, solo en el marco principal y solo en http(s). `rules.js` guarda las comprobaciones como funciones simples para que las pruebas puedan ejecutarlas. El paquete {{dir:package/osyr-browser-ext/}} lo empaqueta todo con `firefox/pack.py` en un solo archivo en la carpeta de solo lectura del propio navegador, `/usr/lib/osyr-browser/browser/extensions/falken-browser@osyr.org.xpi`. Una página que el navegador guarda para «atrás» suelta su puerto (`pagehide`) y vuelve a enlazarse cuando se muestra (`pageshow`).
- **El anfitrión nativo** lo arranca el navegador mediante el manifiesto {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, que solo permite esa extensión. No escucha en nada: se conecta hacia fuera con el enlace y retransmite un mensaje JSON en cada sentido. Nada de lo que envía la extensión es de fiar: solo pasa una forma conocida (la respuesta a una petición que sigue esperando, la lista de documentos de una pestaña, una pestaña que se fue a otro sitio), y las direcciones deben ser http(s). Cada vez que arranca, además devuelve los procesos del navegador a su sitio para cuando se acaba la memoria (800, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#browser_place}}), porque el navegador escribe 0 para su propio proceso principal al arrancar ([[login-and-session#memory]]). Los valores solo se suben, y el registro del anfitrión dice `placed`, `place_kept` o `place_refused`.
- **Quién puede conectarse como anfitrión.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#host_peer}} acepta un proceso solo si es de la persona, es el Python del sistema ejecutando exactamente el archivo del anfitrión con el manifiesto y el id de la extensión, y su padre es el OSYR Browser de la persona. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#browser_process}} decide esto último: el programa de `/usr/lib/osyr-browser`, de root y que nadie más puede escribir, con exactamente los argumentos que da el lanzador (es decir, sin ninguna opción de depuración o automatización) y un entorno que solo tiene nombres que pone el lanzador o el reinicio del propio navegador. `osyr-browser` es un pequeño stub que se convierte en `osyr-browser-bin` en el mismo proceso, así que `firefox_launched_as` acepta cualquiera de los dos.
- **Qué pestaña.** Una página se conoce como `fx.<tab>.<document>` y su pestaña como `f<number>`. La pestaña en la que trabajan las herramientas es la que está a la vista en la última ventana normal que se usó. Una ventana privada nunca se lista ni se lee: con una delante la respuesta es `OTHER_BROWSER_NO_PAGE`.
- **«No está abierto» se dice solo cuando es así.** La regla está en {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: el navegador no está abierto solo cuando no hay ningún anfitrión conectado y el navegador no funciona. Una respuesta lenta, ocupada o ilegible es `PAGE_NOT_ANSWERING`.
- **Una pestaña que se queda detrás.** El navegador no cambia de pestaña mientras tiene una ventana suya abierta sobre la página. La respuesta de una pestaña nueva dice si está delante; si no lo está, `browser open` lo dice (`FX_BEHIND`), y la lectura siguiente dice que enseña la pestaña a la vista (`FX_READ_NOT_NEW`).
- **Las contraseñas rellenadas siguen ocultas.** El enlace guarda las contraseñas que rellenó la bóveda, solo en memoria, y cambia cada copia de una, entera o en trozos de 4 caracteres o más, por `[hidden]` en todas las respuestas (`hide_all`). Solo caza copias tal cual: una página aún podría escribir una contraseña codificada.
- **La bóveda rellena por el mismo camino**, con la tecla de la persona en la ventana de la bóveda, solo en la pestaña activa de la última ventana normal que se usó, y solo una entrada del origen exacto de esa pestaña. La bóveda, el fondo de la extensión (`fillCheck` en `rules.js`) y el script de la página comprueban el origen, cada uno por su cuenta. El lector que se pone para esto sirve solo para el formulario de inicio de sesión y no da nada al asistente. Lo que hace la bóveda está en [[everyday-tools#passwords]].
- **Solo para la herramienta `front`**, `browser tabs` añade `looked_pid`, el número de proceso del navegador, cuando el chat pone `FALKEN_FRONT=1`; el chat nunca se lo da al modelo ([[voice-anywhere#front-tool]]).
- **Qué se registra.** El enlace escribe palabras fijas en `browser-link.log` y el anfitrión en `browser-host.log`, nunca una dirección, un título ni lo que dijo una página. Un enlace que acepta a un anfitrión le dice `{"linked": true}`; un segundo navegador recibe `{"refused": "second_browser"}`, y el anfitrión registra ese motivo una vez.

**Cuánto vive el enlace.** La aplicación o el lanzador lo arrancan cuando hace falta (`ensure_link`), y también la caja
de contraseñas, para un relleno con el navegador delante. Termina solo.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.busy}} dice cuándo tiene todavía algo
por lo que vivir:

- el navegador cuyo anfitrión se conectó el último sigue funcionando, también en los segundos entre dos anfitriones. Las contraseñas rellenadas siguen ocultas, y una dirección que abre la persona encuentra un enlace aunque nunca se haya usado el asistente;
- sigue en pie un permiso de la persona: un modelo lento puede pensar más que el tiempo de inactividad del enlace entre el sí y el trabajo;
- se está entregando una dirección que abrió la persona.

Sin nada de esto termina 15 segundos después de la última petición (`IDLE_END`). Una llamada a una herramienta que tenga que arrancarlo lo espera hasta 30 segundos (`LINK_WAIT`), recortados a lo que le queda a la llamada ([[falken-apps#call-time]]).

### El permiso, pedido cada vez {#grants}

No hay ningún ajuste que deje entrar al asistente en el navegador. Cuando una orden necesita una página que no puede ver, la aplicación no hace nada y responde `NEEDS_GRANT`. El chat, nunca la aplicación, pregunta a la persona con palabras que fija OSYR, en inglés: «Let the assistant read the page on https://example.org in OSYR Browser, for this request only?» (¿dejar que el asistente lea la página, solo para esta petición?) ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#grant_question}}). El sitio que aparece es el que el enlace ve en la pestaña en ese momento. Con un modelo en otro ordenador, la pregunta añade que lo que se lea se le envía. Se contesta solo con el teclado. Un no vale para ese sitio hasta que acaba la petición.

| Tipo | Qué permite el sí |
| --- | --- |
| `read` | leer esa pestaña mientras muestre ese sitio |
| `act` | leer, y además pulsar, escribir y moverse entre páginas ahí |
| `list` | ver el título y la dirección de todas las pestañas abiertas; sin él, `browser tabs` solo da cuántas hay y el sitio de la que está delante (su dirección completa si esta petición ya puede leer esa pestaña) |

El sí es un **permiso** (*grant*) guardado en la memoria del enlace y nunca en el disco ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.grant}}). Un permiso `read` o `act` vale para una petición, una pestaña y un origen (esquema, servidor y puerto), y el enlace vuelve a preguntar al navegador por el origen de la pestaña antes de cada uso ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.allowed}}). Acaba cuando acaba la petición, cuando la pestaña va a otro origen, a los 10 minutos (`GRANT_LIFE`), cuando termina el chat que lo pidió, o cuando se va el anfitrión o el enlace. Entonces la extensión saca su lector de la pestaña. Un sí `list` no nombra ninguna pestaña: es solo para la petición.

**A quién se pregunta y a quién no.** El enlace averigua quién pide por el kernel y `/proc`, nunca por lo que dice la petición ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#requester}}):

- **la orden de la propia persona**, escrita en primer plano en un terminal, sin ninguna marca del asistente en ella ni por encima, no necesita permiso. El lector se queda un minuto en esa pestaña (`PERSON_LIFE`);
- **la bóveda** tampoco lo necesita, pero solo puede pedir el formulario de inicio de sesión y rellenarlo;
- **todo lo demás es el asistente** y necesita un permiso.

Solo el chat puede anotar un permiso (`chat_identity`). El *tique* de la petición, un número al azar, viaja en un archivo en memoria que solo heredan los programas que arranca el chat (`FALKEN_GRANT_FD` solo contiene el número del archivo), así que ninguna línea de órdenes lo muestra, y solo cuenta si viene de una aplicación que arrancó ese chat (`own_application`).

:::why
Un sí que durase cubriría también páginas y tareas en las que la persona no pensaba al contestar, con sus cuentas abiertas. Por eso cada petición vuelve a preguntar, y el sí va atado al sitio que nombró la pregunta.
:::

### Una dirección que abre la persona: «person-open» {#person-open}

Una dirección que abre la persona no necesita permiso: se convierte en una pestaña nueva del navegador que ya funciona, y no se lee nada. El navegador funciona con `--no-remote`, así que ningún otro programa puede darle una dirección, y el lanzador pasa por el enlace.

La petición (`{"op": "firefox", "tabs": "person-open", "url": ...}` en `control.sock`) se atiende solo al lanzador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): mismo usuario, el Python del sistema, la línea de órdenes exacta del lanzador con esa misma dirección, y ninguna sesión del chat en su entorno. Cualquier otro recibe `NOT_THE_LAUNCHER`. Después vienen un límite de `OPENS_MAX` (8) aperturas en `OPENS_WINDOW` (10) segundos (`TOO_MANY`), la propia regla de direcciones del enlace (`BAD_ADDRESS`) y `HOST_GONE` cuando no hay ningún anfitrión conectado (el lanzador vuelve a pedir durante un máximo de 8 segundos, y eso no se cuenta dos veces). De la respuesta del navegador solo se guarda que fue bien o uno de una lista fija de códigos (`OPEN_CODES`).

Las pruebas: `tests/browser_cases.py`, `tests/grant_cases.py`, `tests/browser_linkwait_cases.py`, `tests/stay_cases.py`, `tests/otherbrowser_b_cases.py` y `tests/otherbrowser_engine_cases.py`, y las comprobaciones `[other-browser-b]` y `[browser-grants]` de la suite `vm` ([[tests-and-bench]]).

## News: ser llamado a tiempo {#news}

News ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/}}) tiene trabajo que hacer sin que nadie lo pida: prepara el resumen diario a la hora que eligió la persona y comprueba las alertas. OSYR llama a su `tick()` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#tick}}), que devuelve los avisos que mostrar y nunca habla. Hasta la v0.72.0 esa llamada ocurría cada minuto. Ahora el temporizador se arma para la hora en que News dice que hará falta de nuevo: {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#next_due}} sigue las mismas reglas que `tick` y da esa hora, o `None` cuando News no tiene nada que hacer (no hay fuentes, o no se eligió ni alertas ni resumen diario).

- **Alertas:** `ALERT_EVERY` (45 minutos) después de la última comprobación.
- **Resumen diario:** a su hora de hoy, nunca antes del día desde el que empieza. Tras un intento fallido el siguiente es `READY_RETRY` (600 s) después; cuando el resumen ya está listo para el día, o se agotaron los `READY_TRIES` (3) intentos, la siguiente hora es la del día siguiente.
- La respuesta nunca está en el pasado.

El temporizador lo arma `next_wake` en `remind.py` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py#next_wake}}, véase [[everyday-tools#timed]]): la primera entre el próximo recordatorio de Agenda y la hora de News, nunca más tarde de `AGENDA_CAP` (12 horas) desde ahora ni antes del minuto siguiente. Un News sin `next_due` vuelve a cada minuto.

## El editor de diagramas {#drawio}

Diagramas guarda cada diagrama como un archivo `.drawio`. Para «ábrelo para que lo edite», OSYR entrega el editor draw.io, sin conexión: {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} descarga los archivos web de la versión (con comprobación de hash) y **borra** lo que no debe estar: servlets, servicios remotos (OneDrive, plugins, PlantUML, páginas de exportación), plantillas y todos los idiomas salvo los siete de OSYR. `PreConfig.js` y `PostConfig.js` apagan todos los servicios remotos. El editor se sirve en 127.0.0.1 desde el ayudante de la aplicación Diagramas, con una Content-Security-Policy que no le deja cargar nada más.

La página del editor la muestra una segunda copia de OSYR Browser con un perfil y una carpeta personal propios, que se tiran al final: no se lee ni se escribe nada del navegador de la persona ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/diagrams/diagrams_editor.py#engine_command}}). El ayudante es su proxy y rechaza cualquier otro sitio. Solo se arranca dentro de un dominio de Landlock (una valla del kernel) que le deja conectarse por TCP al puerto del ayudante y a ningún otro lugar. Sin esa valla, o si otra persona pudiera cambiar el programa del navegador, el editor no se abre. La barra del navegador está oculta mientras su única pestaña es la del editor. Cuando se acaba la memoria, esta copia se cierra tan pronto como las páginas web (`ENGINE_OOM_ADJ`, 800; [[login-and-session#memory]]). El navegador escribe 0 para su propio proceso principal al arrancar, así que, antes de cerrarse a sí mismo los ficheros, el ayudante arranca un pequeño programa (`place_engine`). Este devuelve el 800 a cada proceso de la persona que ejecuta un programa de la carpeta del navegador, unas cuantas veces mientras el motor arranca, durante unos cuatro minutos, y termina.

Un diagrama escrito como cajas sencillas, sin decir de qué tipo es, pasa a ser un diagrama de infraestructura cuando sus cajas se llaman como tal: `plain_infrastructure()` en `diagrams_app.py` pide al menos tres tipos de infraestructura distintos, uno de ellos una palabra que no es otra cosa (un cortafuegos, un balanceador de carga o una caja llamada DMZ). Router, switch o nube solos no cuentan, porque «Sierra -> Router -> Sander» es un diagrama de flujo. Las palabras de los tipos (`diagrams_kinds.py`) se conocen en los siete idiomas, en singular y en plural.

Leer o encontrar un PDF que contiene un formulario (`pdf_is_form` en `documents_app.py`, que usa la misma comprobación que `osyr files`, con un único presupuesto de 20 segundos para todas las comprobaciones de una petición) añade una indicación: es un formulario con casillas por rellenar, así que no se escribe un documento nuevo para él; el camino son `osyr pdf form fields` y `osyr pdf form fill`. Antes, un modelo siguió la indicación de copiar un documento, escribió un `.odt` nuevo y dijo que el formulario estaba rellenado.

## Mantener la copia al día {#sync}

Falken se desarrolla en su propio repositorio. {{file:scripts/falken-sync.sh}} copia la biblioteca, el anfitrión y las quince aplicaciones que entrega OSYR en `usr/lib/falken`, rechaza una copia de trabajo con cambios sin confirmar y escribe `VERSION` (commit y fecha). El script dice que se confirmen ambos juntos. Así, las pruebas, el benchmark y la actualización archivo a archivo usan este árbol tal como está, no una descarga.

## Cómo se comprueba cuando algo va mal {#diag}

Cuando una persona envía un informe de problemas ([[diagnostics]]), {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}} dice cómo funcionan las aplicaciones **sin decir nunca lo que contienen**. Tiene dos mitades:

- `record` escribe una línea en `~/.local/state/osyr/apps.log` por cada llamada que hace el asistente: hora, aplicación, capacidad, código de resultado, segundos y, si la aplicación se cayó, los nombres de archivo, las líneas y la clase de error. Nunca los argumentos, el texto ni el mensaje de error, que pueden contener un título o un nombre de archivo.
- `collect` (ejecutado mediante {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diag-apps}}) escribe la sección `apps/` del informe: por cada aplicación instalada, si arranca y cuántas capacidades tiene; recuentos (notas, eventos, canciones, fotos...); y unas pocas comprobaciones sí/no (una cuenta de correo configurada, LibreOffice presente). Nunca un nombre, un título, una dirección ni un correo. El propio registro del anfitrión tiene las palabras de la persona, así que solo se leen sus campos fijos.

## Lo que esto no hace {#limits}

- La confirmación del anfitrión protege contra el *asistente* que actúa por sí mismo. Una orden de la propia persona en un terminal pasa por el mismo anfitrión y recibe la misma respuesta `CONFIRM_REQUIRED`, pero `falkencli.py` no hace allí ninguna pregunta de sí/no: la respuesta en texto sencillo muestra lo que pasaría, y el token solo está en el campo `confirm` de la respuesta `--json`.
- El asistente solo lee o actúa en una página de OSYR Browser con el sí de la persona para esa petición; abrir una dirección no lo necesita. El enlace distingue los programas de la persona de los del asistente por lo que enseña el kernel. Un programa de la propia persona que imite al lanzador, al chat o a la bóveda queda fuera de lo que esto protege.
- Una aplicación es código de confianza de la imagen. El anfitrión no la mete en un sandbox; la regla es que hace lo que declara.
- El riesgo lo declara cada aplicación; el anfitrión se lo cree (salvo en `risk_by_preview`, donde decide la vista previa).
