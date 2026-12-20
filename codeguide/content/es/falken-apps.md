---
id: falken-apps
title: Las aplicaciones Falken
short: Aplicaciones Falken
summary: Notas, Agenda, Correo, el navegador y el resto: cómo declara capacidades una aplicación, cómo se convierten en órdenes y herramientas, a quién se le pregunta, las vistas y el deshacer.
commit: 61c23e6b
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

- `risk`: uno de `read`, `create`, `modify`, `delete`, `send`, `spend` (`RISKS` en `falken/__init__.py`);
- `params` y `required`: los argumentos, como un esquema JSON;
- `postcondition`: cómo comprobar después que funcionó;
- `preview`: una función que dice lo que *haría*, sin hacerlo;
- `undo`, `view`, `confirm`, `listed`, `network`, `secrets` y alguno más.

Estos se convierten en las pistas estándar de la herramienta MCP (`readOnlyHint`, `destructiveHint`; la tabla `ANNOTATIONS`) y en los campos propios de Falken en `_meta` (claves como `falken/risk`, llamadas `META_RISK`... en `falken/__init__.py`). La aplicación nunca le pregunta nada a la persona y nunca escribe el registro: el archivo lo dice en su cabecera. Cuando el anfitrión pasa `falken/dry_run`, la aplicación solo responde con su vista previa.

Un vistazo a {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes/notes_app.py}} muestra el patrón: `list` y `find` son `read`; añadir una nota es `create`; cambiar una parte es `modify`; mover una nota a la papelera es `delete`. No se destruye nada: cada cambio conserva la versión anterior en `~/Notes/.versions`, y borrar mueve la nota a `~/Notes/.trash`. Las propias notas son archivos Markdown normales en `~/Notes`, que cualquier otro programa puede leer; las demás aplicaciones guardan sus datos de la misma manera, en formatos corrientes (un calendario `.ics`, una libreta de direcciones `.vcf`, `.odt`, `.ods`, `.odp`, `.drawio`, Maildir).

## Lo que hace el anfitrión en cada llamada {#host}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#call}} y el `_call` interior hacen esto, en orden:

1. **Arrancar** la aplicación y leer sus capacidades.
2. **Mirar el riesgo.** Se pregunta primero al usuario cuando el riesgo está en `CONFIRM_RISKS` (`delete`, `send`, `spend`), cuando la capacidad no declara ningún riesgo (`unknown`) o cuando lleva `falken/confirm`. Todavía no se ejecuta nada. El anfitrión le pide a la aplicación su **vista previa**, crea un **token** aleatorio de un solo uso, guarda *solo un hash de él* (`_key`) en `pending.json` en la carpeta de estado, y responde `CONFIRM_REQUIRED` con el token. El token vale `TOKEN_TTL` (300 s).
3. La llamada se **repite con `--confirm TOKEN`**. El token debe ser el mismo, no haber caducado y ser para los mismos argumentos, o la respuesta es `CONFIRM_INVALID`. El asistente solo puede pasar el token después del sí de la persona (cómo pregunta el chat está en [[assistant]]).
4. **Ejecutarla.**
5. **Comprobarla**: si la capacidad tiene una `postcondition`, el anfitrión llama a una capacidad de *lectura* y compara (`verify`, `matches`); solo una capacidad `read` puede hacer la comprobación. Si la comprobación falla, la respuesta pasa a ser `NOT_VERIFIED`. Si la comprobación ni siquiera pudo ejecutarse, la acción se da por hecha pero «no confirmada», y la pista dice que *no se repita* (un correo que probablemente se envió nunca debe enviarse dos veces).
6. **Registrarla**, en el registro de auditoría de la persona `~/.local/share/falken/audit.jsonl` (`audit`). Los argumentos secretos se sustituyen por `[secret]`, y el texto libre de la capacidad (el parámetro marcado `contentMediaType`) conserva solo sus primeros 60 caracteres y su longitud (`redact`, `LOG_TEXT`). Una petición que espera un sí, y un token que se rechaza, también se registran.
7. **Mostrar** una vista si la respuesta tiene una (siguiente sección).

Conviene conocer dos casos especiales. Una capacidad marcada `risk_by_preview` («pulsar un botón» del navegador) tiene el riesgo que informa su vista previa: un botón normal modifica, un formulario que envía datos es `send`, un pago es `spend`; la vista previa se pide primero en cada llamada que no lleva token, y puede subir el riesgo pero nunca bajarlo. Y cada llamada que llega al navegador a través del `call` del anfitrión (también la que hace otra aplicación dentro de su propia llamada, como hace Noticias para abrir una historia) añade un byte a un archivo de la sesión (`note_browser_reached`). El chat compara su tamaño antes y después de una llamada, así que sabe cuándo un resultado puede llevar el texto de una página web.

Hay una entrada más, para programas de OSYR y nunca para el asistente: `request_meta` de `_call` (el argumento `meta` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}). Otra orden de OSYR del mismo proceso puede añadir claves al `_meta` de la llamada real; viajan por la entrada estándar de la aplicación, no se escriben en el registro de auditoría, y la aplicación las lee como `app.meta`. El modo timbre lo usa para que Mail añada cabeceras `X-OSYR-Ring` a una invitación de llamada ([[calls#ring-mode]]): la aplicación Mail las acepta solo desde `_meta`, solo con la forma estricta y solo para un correo con un destinatario.

:::why
El token se guarda con hash porque `pending.json` está en la carpeta de la persona, que un programa del asistente podría llegar a leer. Lo que hay en el disco no sirve para repetir una llamada; el token real viaja solo hasta quien le pregunta a la persona.
:::

## Vistas: lo que mira la persona {#views}

Una capacidad de lectura puede responder con una **vista**: un documento o una lista pensados para los ojos de la persona. La aplicación no dibuja nada. El anfitrión escribe un pequeño archivo de petición en la carpeta de la sesión (`view-<app>.json`: qué capacidad y qué argumentos), abre una ventana con {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#open_view}}, y la ventana ({{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}}) vuelve a llamar a esa capacidad cada 0,3 segundos (`POLL`), así que siempre muestra el trabajo tal como está ahora. La ventana es el terminal de OSYR, `foot`, ejecutando `falken.view`; dibuja solo con el negrita, el tenue, la cursiva y el inverso del propio terminal, y muestra imágenes como sixel (un formato de imagen para terminales) cuando puede. Una vista que está abierta mantiene un bloqueo (`view_alive`), así que ningún número de proceso viejo puede equivocarse. El asistente recibe solo los `data` cortos de la respuesta, no la vista.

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

El navegador ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) es la aplicación más delicada. El motor es `cog` (WPE WebKit), arrancado sin automatización para que no se les diga a los sitios que lo maneja un programa. Cada pestaña es una ventana en el espacio de trabajo 2. El asistente lee y actúa mediante una **extensión web** que funciona dentro de cada página, el paquete {{dir:package/falken-browser-ext/}} (código en C; `policy.c` se prueba aparte con `test_policy.c`). Las reglas del código:

- El proceso de la página se conecta a un socket de la carpeta de la sesión, y el enlace ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}}) conoce a cada página por la propia palabra del kernel para su proceso (`SO_PEERCRED`), atada a su pestaña, así que una página solo puede hablar por sí misma.
- La extensión **rechaza** los campos de contraseña, de código de un solo uso y de tarjeta (`falken_sensitive`, `falken_card` en `policy.h`): nunca devuelve sus valores, y se rechaza rellenarlos. La persona los escribe en la ventana, o el almacén de contraseñas los rellena ([[everyday-tools]]) con la clave de la persona, en el origen exacto, solo en el marco principal.
- Abrir una dirección usa la vista previa de la capacidad (`falken/address`), de modo que el sistema pueda preguntar por una dirección que la persona no escribió antes de que salga nada.
- Escribir en un campo cuenta como `send` (el script de la página lo lee al instante), salvo que sean palabras que la persona escribió en esta conversación.
- Una descarga va a `~/Downloads` con las reglas de `browser_download.py`: solo http(s), un límite de tamaño, un nombre nuevo, nunca un archivo ejecutable.
- cog lleva parches (`package/falken-browser-ext/cog/`, aplicados en orden desde `external.mk`): `0001` deja que el proceso de página en la caja aislada lea la carpeta del enlace; `0002` y `0003` dan a la ventana su título y su dirección y hacen que las ventanas emergentes de una página sean vistas propias; `0005` escribe el pequeño archivo que lee la barra de pestañas y añade las teclas de pestañas ([[falken-apps#tabbar]]); `0006` añade Ctrl+T, el menú de direcciones para una pestaña nueva; `0007` marca una pestaña que guarda un sí a un certificado, para que no se ponga a dormir; `0008` a `0010` son lo básico ([[falken-apps#basics]]); `0004` añade `--client-certificate-helper`. Cuando un sitio pide un certificado de cliente TLS, WebKit emite `authenticate` en el propio proceso de cog (el proceso de la página no interviene); el parche, mediante un gancho de emisión que cubre todas las vistas y ventanas emergentes, pregunta al ayudante que le da el navegador (el de la bóveda de contraseñas, [[everyday-tools]]), una petición cada vez, y entrega a WebKit el certificado que responde, o ninguno (el saludo TLS sigue sin él). Un sí se conserva para ese servidor y puerto mientras la bóveda siga desbloqueada; un no o cualquier otra cosa, diez minutos; como mucho cinco ventanas por pestaña, sea cual sea el servidor o el puerto. Un cog sin parche cancela esa carga.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) es la tecla Super+O: un pequeño menú donde la persona escribe una dirección o unas palabras, y luego ejecuta `osyr browser open`, la misma entrada que usa el asistente. Con su única opción, `--new-tab` (Super+T, Ctrl+T en una ventana del navegador, el "+" de la barra de pestañas), el menú sale vacío, sin nada de ninguna ventana, y lo que se escribe se abre en una pestaña nueva (`osyr browser open --new-tab`).

**Dónde está la persona.** La ventana no tiene barra propia: la plataforma Wayland de cog mantiene para siempre el título «Cog», así que un segundo parche de cog ({{file:package/falken-browser-ext/cog/0002-window-title-and-address.patch}}, aplicado desde `external.mk` como el primero) pone el título de cada ventana `falken-browser.*` a partir de la propia vista: `<sitio> | <título de la página>`. El sitio es el servidor de la dirección del propio motor, siempre primero (si es largo se corta por la izquierda, para que se vea el final), con «(not secure)» detrás cuando es http sin cifrar; el título de la página se normaliza y se reduce a letras, cifras y puntuación sencilla, y luego se corta a 60 caracteres, para que una página no pueda imitar el sitio ni el separador. Una vista sin dirección web dice «(no site)». La barra de pestañas propia del navegador ([[falken-apps#tabbar]]) muestra este título en cada pestaña, y sway dibuja la barra de título; solo una página en pantalla completa del DOM las oculta. Atrás, adelante y recargar son teclas propias de cog (Alt+Izquierda, Alt+Derecha, F5). El parche añade Ctrl+L, que inicia `osyr-web-prompt` con el id de la ventana y la dirección del motor en su entorno: la etiqueta del menú es el sitio («(not secure)» tras http), la dirección entera es el primer elemento del menú en su entrada estándar (nunca en una línea de órdenes), y lo que se escribe se abre en la pestaña de esa ventana. El código del título se compila aparte con `tests/browser_cases.py` (`tests/data/cog_title_test.c`).

**Ventanas que abre una página.** cog cargaba cada ventana nueva que pedía una página en la vista de la propia página, lo que rompe las ventanas emergentes de inicio de sesión: la última página de Google envía su respuesta a `window.opener`, y no había ninguno. Un tercer parche ({{file:package/falken-browser-ext/cog/0003-page-opened-windows-as-related-views.patch}}) responde a la señal `create` de WebKit en la plataforma Wayland de cog: una ventana abierta por el script de una página pasa a ser una vista propia, creada con `related-view` (la sesión, los ajustes, los filtros de contenido y las políticas del que la abre), mostrada encima en la misma ventana, porque una ventana emergente debe vivir en el proceso del que la abre y cada pestaña es un cog con una ventana. Cada vista tiene su propio exportable; los fotogramas de una vista que no está a la vista se devuelven enseguida, y un exportable se libera solo cuando WebKit y el compositor han terminado con él. `window.close()`, Ctrl+W o cerrar la ventana vuelven a mostrar al que la abrió. Ninguna ventana se abre sin un clic o una tecla de la persona, como mucho 3 por pestaña, una ventana emergente deniega todos los permisos, y un enlace `target=_blank` sigue cargándose en el mismo sitio (un formulario `target=_blank` abre una ventana emergente, así que su POST llega). Una vista nueva sigue oculta hasta que está lista para mostrarse; una que no lo está a los 5 segundos se cierra. A las vistas se les avisa cuando se ocultan, así que `document.visibilityState` es cierto y el `hello` del lector dice `shown`: `browser_app.pages()` pone primero la página que muestra el motor, y el asistente actúa sobre la ventana emergente mientras está abierta. El título, las teclas, atrás, adelante y recargar siguen a la vista que se muestra; una dirección abierta por el control remoto de cog cierra antes las ventanas emergentes. Una vista que pasa a mostrarse recibe un búfer liso hasta que pinta; una pestaña cuya propia página se cierra cierra sus ventanas emergentes y termina. `tests/browser_cases.py` lee el parche; la comprobación de vm `browser-popup` ejecuta una ventana emergente que habla con quien la abrió.

### Seleccionar, el portapapeles, enviar archivos {#basics}

Tres parches hacen que cog haga lo que hace cualquier navegador.
`0008` ({{file:package/falken-browser-ext/cog/0008-pointer-buttons-and-modifiers.patch}}) pone los botones pulsados y los modificadores del teclado en cada evento del puntero (el original
comparaba el botón con números equivocados, así que arrastrar nunca seleccionaba texto) y toma la posición del puntero
de su evento de entrada. `0009` ({{file:package/falken-browser-ext/cog/0009-desktop-clipboard.patch}}) une la página al portapapeles del escritorio (el `wl_data_device` de Wayland):
el portapapeles propio de WebKit es una tabla dentro del proceso de cog, que se mantiene vacía. Con el Ctrl+V de la
persona, cog lee el portapapeles del escritorio y lo envía a la extensión web como mensaje de usuario; la extensión
(`on_user_message` en `extension.c`) da al elemento con el foco un evento `paste` con el texto, o una imagen PNG como
archivo. Tras la tecla de copiar de la persona o un clic, lo que la página escribe en la tabla en un segundo pasa al
portapapeles del escritorio. Un script de la página, por sí solo, nunca lo lee. WPE WebKit ejecuta Ctrl+C y Ctrl+A
solo en los campos, así que tras esas teclas la extensión dice si cog debe ejecutar el Copiar o Seleccionar todo del
propio motor. `0010` ({{file:package/falken-browser-ext/cog/0010-file-chooser.patch}}) responde al botón de archivo de una página con `osyr-file-pick` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-file-pick}}), un menú con el
aspecto de la persona. Lista la carpeta personal y los discos USB, nunca nombres ocultos ni los lugares que nombra
`zones.hidden()`, y muestra la ruta completa de cada archivo antes de enviarlo. Imprime las rutas elegidas, y cog da a
la página solo archivos normales. El registro del motor dice lo ocurrido con palabras fijas, nunca contenido ni
nombres. El mundo aislado de la extensión está en cada marco, así que lo pegado va al marco que tiene el foco, sea
del sitio que sea; una tecla mantenida pega una vez. Una casilla marcada, una opción elegida o un archivo entregado
marcan la pestaña como "typed", así que no se pone a dormir ([[falken-apps#tabbar]]).

## La barra de pestañas propia del navegador {#tabbar}

La disposición en pestañas de sway solo podía mostrar títulos de ventana, y no distinguía una ventana emergente de inicio de sesión de una página. Por eso el navegador tiene una barra de pestañas propia. El diseño y los motivos están en `docs/BROWSER-PLAN.md`, sección 14. Tiene cuatro partes.

**Las ventanas.** El espacio de trabajo 2 muestra una sola ventana del navegador, la pestaña a la vista. Las demás pestañas esperan en el *scratchpad* de sway (una balda oculta para ventanas flotantes). `show_command` en {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_command}} construye la única orden de sway que pone una pestaña a la vista y oculta la anterior; la barra construye la misma orden a partir del mismo árbol, y una prueba las compara. Sway ya no tiene ninguna regla para las ventanas `falken-browser.*`, porque cualquier programa puede dar ese id de aplicación a su ventana. Una ventana cuenta como la pestaña `t<N>` solo cuando el id de proceso que sway toma del socket de Wayland es el del motor que la aplicación arrancó para esa pestaña, y la propia aplicación mueve la ventana de su motor al espacio de trabajo 2.

**La barra** ({{dir:package/falken-tabbar/}}, en C, construida por {{file:package/falken-tabbar/falken-tabbar.mk}}) es una superficie *layer-shell* de Wayland: una franja que el compositor reserva en la parte de arriba de la pantalla, en la capa inferior para que la ventana de la bóveda quede por encima, sin foco de teclado. Se dibuja con cairo y pango en la salida del espacio de trabajo 2, solo mientras ese espacio muestra una pestaña del navegador. La fila 1 tiene una pestaña por ventana, en el orden en que se abrieron: un cuadro de color con la primera letra del sitio (o su icono), el sitio en negrita y el título de la página en cursiva. Palabras como «Popup», «not secure» y «not loaded» las dibuja la barra en etiquetas de color; una página no puede dibujarlas. La fila 2 es opcional y muestra la dirección de la página a la vista. Un clic izquierdo muestra una pestaña, el botón central la cierra y el derecho la fija (mantenido 600 ms, pone la pestaña a dormir). Tras las pestañas la barra dibuja un botón "+" (dos líneas, no una letra) en un espacio que la disposición le reserva, así que ninguna pestaña puede taparlo ni moverlo; un clic izquierdo lanza `osyr-web-prompt --new-tab`. `sway.c` lee el árbol de sway, `strip.c` ordena las pestañas, `text.c` corta y limpia cada texto. Sus palabras vienen de dos sitios: el título de la ventana (parche `0002`) y un pequeño archivo que el cog parcheado escribe para la pestaña a la vista, `$XDG_RUNTIME_DIR/falken/browser-bar/t<N>` (parche `0005`: el pid del motor, si la vista es una página o una ventana emergente, y la dirección que ha confirmado). La barra lee ambos como bytes de un desconocido: solo ASCII imprimible, límites de tamaño, una consulta cortada a `?…`, y quitadas las letras que se parecen a un corchete o a una barra (una sola lista, `lookalike.h`, compartida con el código del título). Nunca abre ni ejecuta lo que lee. `/usr/lib/osyr/osyr-tabbar` la arranca desde la configuración de sway en el aspecto de la persona y la mantiene en marcha; sus errores van a `browser-bar.err` en la carpeta de estado de Falken. El informe de problemas cuenta sus líneas (`ERR_FILES` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}}) y copia las que tienen la forma exacta de los mensajes fijos de la barra (`bar_steps`: una hora, una frase fija, números de pestaña y de salida; ninguna llamada de la barra registra una dirección ni un título); las demás líneas del archivo, como el traceback de un programa que la barra arrancó, solo se cuentan.

**Las teclas.** `falken-tabbar --send WORD` (`left`, `right`, `next`, `prev`, `address`, `pin`, `1` a `9`) funciona con la barra en marcha o sin ella. La configuración de sway ([[desktop]]) le asigna Super+Izquierda y Super+Derecha (con el foco normal como alternativa), Super+Shift+O muestra u oculta la fila 2 y Super+Shift+P fija la pestaña a la vista. Dentro de la ventana del navegador, el parche `0005` añade Ctrl+Tab, Ctrl+Shift+Tab, Ctrl+RePág, Ctrl+AvPág y de Alt+1 a Alt+9 (la novena es la última pestaña). Super+T, y Ctrl+T dentro de la ventana (parche `0006`, que quita del entorno del menú el identificador y la dirección de la ventana), abren el menú vacío para una pestaña nueva.

**Pestañas fijadas, pestañas sin cargar, restauración.** Las pestañas de la persona se guardan en `strip.json` en la carpeta de datos del navegador (`~/.local/share/falken/browser/`, oculta para la caja y para las páginas). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_strip.py}} lo lee y lo escribe como un archivo de un desconocido (tope de tamaño, un archivo con la forma equivocada se aparta como `strip.json.damaged-N`, cada hueco se comprueba por separado). Las pestañas fijadas van primero y conservan la dirección que tenían al fijarlas. Al empezar una sesión cada hueco vuelve **sin cargar**: las fijadas, y luego como mucho `RESTORE_MAX` (30) más. Una pestaña sin cargar no tiene proceso y no gasta memoria hasta que la persona hace clic en ella o va a ella con las teclas. El programa para esto es {{file:board/osyr/rootfs-overlay/usr/bin/falken-tabs}} (`list`, `pin`, `unpin`, `load`, `drop`, `sync`); es **solo de la persona**. Se niega a ejecutarse con las marcas del asistente (`USER_ONLY`), y la guardia del shell rechaza cualquier línea que nombre `falken-tabs`, `falken-tabbar`, `browser_strip` o `browser_icon` ([[guards]]). La lista de pestañas, las herramientas y las respuestas del asistente no cambian: solo ve las pestañas abiertas, y «la segunda pestaña» las cuenta en el orden en que se abrieron. La tira guarda una consulta (una página restaurada la necesita) pero nunca un fragmento, conserva solo las pestañas fijadas mientras el historial está en pausa, y `history_clear` olvida las demás.

**Pestañas dormidas.** Una pestaña cuesta de 160 a 600 MB, y el portátil también ejecuta el modelo. Cada 5 segundos la barra lee las cifras de memoria del propio núcleo, `/proc/meminfo` y el archivo de presión `/proc/pressure/memory` (no hace falta root). {{file:package/falken-tabbar/src/mem.c}} decide si la memoria **escasea**: mucha espera por memoria, poca memoria disponible con poco swap libre, o el swap casi lleno con poca memoria. Sigue escaseando hasta que vuelven a cumplirse todas las cifras de «suficiente», así que el estado no oscila en un borde. Mientras escasea, la barra ejecuta `falken-tabs sleep --auto`, como mucho una vez cada 30 segundos y nunca justo después de un cambio de pestaña. Bajo el cerrojo de la aplicación, `falken-tabs` elige la pestaña abierta que lleva más tiempo sin estar a la vista. Sabe cuándo estuvo cada pestaña a la vista por última vez gracias a un archivo que escribe la barra, `browser-bar/shown`. Termina el motor de esa pestaña por el pid que la aplicación registró y comprobó, nunca por el nombre. El hueco se queda en la barra, marcado «asleep», y al seleccionarlo se carga de nuevo. Algunas pestañas nunca se eligen:

- la pestaña a la vista, y una que estuvo a la vista en los últimos 5 minutos;
- la pestaña actual del asistente;
- una pestaña cuyo cog dice `keep` en su archivo (parche `0005`): suena audio, hay trabajo sin enviar desde su última carga (una tecla escrita, o una casilla marcada, una opción o un archivo entregado, que la extensión web o el parche `0010` comunican a cog), hay una ventana de inicio de sesión abierta, o se guarda un sí a un certificado (parche `0007`).

Una pestaña dormida pierde lo que solo vivía en su proceso: las cookies de sesión, `sessionStorage`, la posición de desplazamiento y una página a la que se llegó enviando un formulario. La ayuda lo dice. La persona puede poner una pestaña a dormir a mano (el botón derecho mantenido), salvo una con trabajo sin enviar o con una ventana de inicio de sesión abierta (un aviso dice por qué), y `falken-tabs sleep off|on|status` lo apaga o lo enciende todo. Como la lista del asistente son los motores en marcha, una pestaña dormida no es una pestaña para él, y su siguiente acción numerada tras un cambio así se rechaza con «The page changed». Cada vez que una pestaña se duerme queda una línea en `browser-bar.err`, solo con números y palabras fijas.

**Iconos de sitios.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_icon.py}} descarga `https://<site>/favicon.ico` de un sitio que una pestaña ha confirmado, nunca la barra. Un proceso trabajador que arranca `falken-tabs sync` descarga sin ninguna cookie, solo de direcciones públicas (el nombre se resuelve una vez y se usa esa dirección), con un límite de tamaño, de tiempo y de redirecciones, y no hace nada mientras haya un proxy configurado o el historial esté en pausa. La imagen se decodifica en `bubblewrap` sin red (solo ICO, PNG, GIF, JPEG o WebP) a exactamente 4096 bytes de 32x32 píxeles, y se guarda en caché en la carpeta de datos (como mucho 500, se vuelve a descargar pasada una semana). La barra dibuja solo un archivo de exactamente ese tamaño, y solo cuando el origen que dibuja es el de la pestaña.

**Un arreglo en la pantalla.** {{dir:board/osyr/patches/wpebackend-fdo/}} contiene un parche de WPEBackend-fdo, la biblioteca que da su pantalla al proceso web del motor, aplicado desde `external.mk`. Sin él, un proceso web que se reutilizaba tras una navegación a otro sitio quedaba cortado de la pantalla y la pestaña no mostraba la página nueva.

**Cuando se acaba la memoria.** Las páginas web son lo primero que se termina ([[login-and-session#memory]]).
`browser_app.start_engine` arranca el motor de cada pestaña a 800, un valor que heredan los procesos de WebKit, y,
cuando corre el gestor de usuario de la persona, en un ámbito propio (`systemd-run --user --scope` en `osyr-web.slice`,
`OOMPolicy=kill`), así que systemd-oomd o el núcleo terminan una pestaña entera, nunca media. La barra también ejecuta
`falken-tabs sync` cuando cambia la pestaña a la vista, y `order_for_memory` pasa a 900 las pestañas que no están a la
vista. Una pestaña terminada así es un fallo para la tira: se queda, sin cargar. Cuando faltaba memoria
(`memory_short`: subió la cuenta de terminaciones del núcleo por falta de memoria, o la presión de memoria es alta),
la persona ve un aviso, "A page was closed to free memory", y el registro de la barra recibe una línea. El motor del
editor de diagramas también arranca a 800.

`--expand-environment=no` impide que systemd-run sustituya `${NAME}` en la dirección de la página por el entorno de la persona. Un pequeño shell escribe un byte en una tubería cuando el ámbito está hecho, así que un motor que termina enseguida no se toma por un rechazo; un rechazo de verdad arranca la pestaña otra vez sin ámbito. Los procesos de la pestaña se leen del `cgroup.procs` de su ámbito, y los que no se pueden mover porque no son de la persona (no volcables) se cuentan en el registro de la barra.

Las pruebas: `tests/browser_strip_cases.py`, `tests/memorder_cases.py`, `tests/browser_icon_cases.py`, `tests/tabbar_headless.py` (el sway de la imagen, sin pantalla, con la barra), las pruebas en C de {{dir:package/falken-tabbar/src/}} y las comprobaciones `[browser-bar]` y `[browser-tabs]` de la batería `vm` ([[tests-and-bench]]).

## El editor de diagramas {#drawio}

Diagramas guarda cada diagrama como un archivo `.drawio`. Para «ábrelo para que lo edite», OSYR entrega el editor draw.io, sin conexión: {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} descarga los archivos web de la versión (con comprobación de hash) y **borra** lo que no debe estar: servlets, servicios remotos (OneDrive, plugins, PlantUML, páginas de exportación), plantillas y todos los idiomas salvo los siete de OSYR. `PreConfig.js` y `PostConfig.js` apagan todos los servicios remotos. El editor se sirve en 127.0.0.1 desde el ayudante de la aplicación Diagramas, con una Content-Security-Policy que no le deja cargar nada más.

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
- Una aplicación es código de confianza de la imagen. El anfitrión no la mete en un sandbox; la regla es que hace lo que declara.
- El riesgo lo declara cada aplicación; el anfitrión se lo cree (salvo en `risk_by_preview`, donde decide la vista previa).
