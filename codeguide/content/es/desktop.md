---
id: desktop
title: "El escritorio: sway, la barra, el aspecto y la accesibilidad"
short: Escritorio y aspecto
summary: La sesión gráfica tras iniciar sesión: sway y su configuración, la barra superior, los temas y los colores de énfasis, las notificaciones, el historial del portapapeles, las pantallas, la inactividad y la accesibilidad.
commit: be28ecde
---

## Por qué existe esta pieza {#why}

Después del inicio de sesión ([[login-and-session]]) la persona necesita una pantalla en la que trabajar: ventanas, una barra con la hora y la batería, notificaciones, un portapapeles, una forma de cambiar el tamaño de la pantalla o bloquearla y, para las personas que no pueden leer una pantalla o la ven mal, formas de hacer que hable o se vea más grande. OSYR construye todo esto con pequeños programas estándar de [[glossary#wayland|Wayland]], y los une con unos pocos programas de OSYR. Dos reglas dan forma a ese pegamento:

- **Solo texto fijo.** Cuando una orden cambia el aspecto, el teclado o el zoom, escribe un archivo de configuración a partir de tablas que están dentro del código. Nada de lo que escribe la persona (o el asistente) se copia en un archivo que lea [[glossary#sway|sway]] o [[glossary#foot|foot]].
- **Gana el archivo del sistema.** Cada programa se arranca con el archivo de ajustes propio del sistema (por ejemplo `osyr-term` arranca foot con `/etc/xdg/foot/foot.ini`), así que un archivo que quede en la carpeta personal no puede sustituirlo por completo.

Palabras que se usan aquí: **Wayland** es el protocolo entre los programas y la pantalla; **sway** es un *[[glossary#compositor|compositor]]* de Wayland (el programa que coloca las ventanas y dibuja la pantalla) y el escritorio de OSYR; **foot** es el terminal; **mako** muestra las notificaciones; **swayidle** ejecuta órdenes cuando el ordenador lleva un tiempo inactivo. La propia pantalla de bloqueo está en [[login-and-session]].

## El mapa de esta pieza {#map}

| Trabajo | Programa | Parte de OSYR |
| --- | --- | --- |
| ventanas, teclas, espacios de trabajo | sway | {{file:board/osyr/rootfs-overlay/etc/sway/config}} |
| Alt+Tab | los eventos de sway | `switcher.py`, `osyr-switcher` |
| ventanas que se abren de nuevo al entrar | sway, foot | `restore.py`, `osyr ui restore` |
| copiar, pegar, deshacer, rehacer | foot, wmenu, bash | `foot.ini`, `editkeys.py`, `edit-keys.bash` |
| la barra | la barra de sway | `osyr-status` |
| el aspecto | sway, foot, mako, swaylock | `theme.py`, `osyr ui theme`, `osyr ui accent` |
| la pantalla de inicio del chat | el terminal | `welcome.py`, `osyr ui welcome` |
| notificaciones | mako | `notify.py` |
| historial del portapapeles | wl-clipboard | `clipboard.py` |
| pantallas | salidas de sway, wl-mirror | `display.py`, `screenlayout.py`, `outputset.py` |
| inactividad, bloqueo, suspensión | swayidle, swaylock | `idle.py`, `osyr-idle` |
| grabación de pantalla | wf-recorder | `screen.py` |
| accesibilidad | sway, foot, mako | `a11y.py` |

:::map
:::

## sway y su configuración {#sway}

{{file:board/osyr/rootfs-overlay/etc/sway/config}} es el archivo principal de sway, con la sintaxis del gestor de ventanas i3. Fija la tecla Super como modificador (`$mod`, Mod4), el terminal (`$term` es `osyr-term`), el teclado (`xkb_layout es` y la repetición de teclas), el panel táctil y Xwayland (un ayudante que deja ejecutar programas viejos que solo funcionan con X11; solo arranca cuando alguno lo pide). Luego incluye el aspecto, asigna las teclas y arranca los ayudantes de la sesión:

- **Teclas.** Super+Enter abre un terminal; Super+C el asistente; Super+D un lanzador (`osyr-menu`); Super+O pide una dirección o una búsqueda y la abre en OSYR Browser (`osyr-web-prompt`; Super+T en una pestaña nueva); Super+Shift+B abre OSYR Browser ([[the-box#other-browser]]); Super+V el historial del portapapeles; Super+F1 la ayuda; Alt+Tab el selector de ventanas ([[desktop#switcher]]); Impr Pant, Mayús+Impr Pant y Super+Mayús+S capturas de pantalla ([[desktop#screenshots]]); Super+Espacio (mantenida) habla con el asistente; Super+Izquierda y Super+Derecha muestran la pestaña anterior o siguiente cuando la ventana con el foco es la de OSYR Browser, y mueven el foco en cualquier otra ventana ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/tabkey.py}}: envía al navegador su propio Ctrl+RePág o Ctrl+AvPág, así que en la primera y la última pestaña da la vuelta); Super+Ctrl+L bloquea la pantalla; Super+Shift+E cierra la sesión (`osyr-logout`, que pregunta antes y lista las ventanas abiertas, [[login-and-session#logout]]); las teclas de volumen y de brillo llaman a `osyr audio` y `osyr ui`. Las teclas marcadas con `--locked` funcionan también en la pantalla bloqueada: brillo, volumen y silencio, contestar o colgar una llamada, detener una grabación de pantalla o de reunión y leer la pantalla en voz alta (que allí solo dice que la pantalla está bloqueada).
- **Reglas para las ventanas.** OSYR Browser no tiene ninguna regla: su lanzador pone su ventana en el espacio de trabajo 2; las ventanas de las aplicaciones Falken (ventanas de foot llamadas `falken-view`) se abren sin quedarse con el teclado, para que la persona pueda seguir hablando ([[falken-apps]]); la ventana del almacén de contraseñas y la ventana de preguntas de la reunión flotan sobre todos los espacios de trabajo. Super+A ejecuta `osyr-voice ask`, el prompt flotante (id de aplicación `osyr-ask`), que flota en medio de la pantalla y nunca se abre en la pantalla bloqueada ([[voice-anywhere#prompt]]).
- **Arranque** (líneas `exec`): `osyr clipboard watch`, `osyr screen layout watch` (abajo, Pantallas), `osyr ui restore watch` ([[desktop#restore]]), `/usr/lib/osyr/osyr-switcher` ([[desktop#switcher]]), `osyr a11y apply` (`exec_always`: en cada arranque y recarga), `osyr-idle`, `mako`, la restauración de recordatorios y rutinas, el nivel del micrófono, el aviso de una actualización sin conservar, el aviso de que el navegador está anticuado (`osyr update browser notice`) y, por último, la ventana de la consola, `osyr-console`, en un terminal titulado «OSYR».
- **Archivos extra.** La configuración termina incluyendo `/etc/sway/config.d/*` (los del sistema: solo {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}}) y `~/.config/sway/config.d/*` (los de la persona, y los archivos que escriben ahí las órdenes de OSYR: `10-osyr-keyboard.conf`, `30-osyr-theme.conf`, `40-osyr-a11y.conf`, `50-osyr-displays.conf`). Los archivos se leen en ese orden, así que uno posterior anula a uno anterior: el contraste alto (40) gana siempre al aspecto (30).

`osyr-session` arranca sway ([[login-and-session]]). Los paquetes vienen del propio sway de [[glossary#buildroot|Buildroot]], de [[glossary#cage|cage]], de foot y de wlroots (mira `configs/osyr_x86_64_defconfig`) y de los pequeños de OSYR en `package/` (más abajo).

## Alt+Tab: el selector de ventanas {#switcher}

*Novedad de la v0.75.0.* Alt+Tab recorre todas las ventanas de la sesión, en todos los escritorios, primero las usadas
más recientemente; Alt+Mayús+Tab va hacia atrás, soltar Alt va a la ventana marcada y Escape te deja donde estás. sway
no guarda una lista de ventanas usadas recientemente ni puede saber cuándo se suelta Alt después de haber pulsado otra
tecla, así que un pequeño servicio por sesión hace las dos cosas: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-switcher}},
que ejecuta {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/switcher.py}}.

- Sigue los eventos de ventanas de sway y guarda el orden en que las ventanas tuvieron el foco.
- Las dos teclas son asignaciones `nop` (no arrancan ningún programa): sway avisa al servicio con su evento `binding`.
- La primera pulsación muestra la lista como una [[glossary#layer-surface|superficie de capa]] que se queda con el
  teclado (un cliente Wayland mínimo propio, dibujado con Pillow con los colores del aspecto, como máximo `MAX_ROWS` = 12
  filas a la vez). Cuando el compositor dice que Alt está suelta, la ventana elegida recibe el foco en su escritorio; una
  ventana a pantalla completa que la taparía sale de pantalla completa.
- Si la lista no se puede mostrar, cada pulsación pasa el foco a la ventana siguiente al momento. Una lista que se queda
  abierta se cierra tras `MAX_OPEN_SECONDS` (60) y nada cambia.

Las ventanas del scratchpad de sway no aparecen, ni tampoco las barras; la ventana de OSYR Browser lleva la etiqueta «Browser». Las teclas no son `--locked`, y el servicio además consulta el bloqueo:
en una pantalla bloqueada no se cambia nada. Los cambios y los fallos se trazan como `alttab`, nunca con el título de una
ventana.

## Tus ventanas se abren de nuevo {#restore}

*Novedad de la v0.75.0.* Tras un reinicio, o tras cerrar la sesión y volver a entrar, las ventanas que estaban abiertas
vuelven a sus escritorios, flotantes o a pantalla completa como estaban.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/restore.py}} es a la vez el servicio (`osyr ui restore watch`,
arrancado por sway) y la orden. Está activado salvo que la persona lo apague.

Restaura tres tipos de ventana: los **terminales** con el shell de la persona (cada uno en su carpeta) y las ventanas de
las **aplicaciones Falken** que tienen vista (Notes, Agenda, Mail, Photos, Documents, Sheets, Slides, Diagrams,
Contacts, Music, Videos; [[falken-apps]]).

**El tercer tipo: OSYR Browser** (desde la v0.76.0). De él solo se guarda que estaba abierto y, de cada una de sus ventanas, el escritorio, el orden, si era flotante, a pantalla completa y tenía el foco; ni pantalla, ni título, ni dirección, ni perfil. Va después de los terminales y las vistas: su lanzador ([[the-box#other-browser]]) se arranca una sola vez, sin dirección, en su modo silencioso, y se le dice el escritorio de la primera ventana cuando es un número (`OSYR_OTHER_BROWSER_DESKTOP`). El navegador vuelve a abrir sus propias ventanas y pestañas, como hace por omisión salvo que la persona lo haya cambiado; cuando el lanzador ha terminado, las ventanas nuevas se mueven a los escritorios guardados en el orden en que llegaron, hasta donde haya de ambos. No se arranca si ya está en marcha. Si la comprobación del lanzador no encuentra ningún navegador instalado, sus ventanas se descartan sin ningún aviso. Primero se terminan los terminales y las vistas, también el foco; toda la fase del navegador dura como mucho 40 segundos (`BROWSER_WAIT`). El navegador nunca es una ventana que no se pudo abrir: ni aviso ni nada guardado aparte, y una ventana que llega tarde se lleva igualmente a su escritorio. Este arranque no muestra ningún aviso (`OSYR_OTHER_BROWSER_RESTORE`).

**Lo que no vuelve:** lo que estaba escrito o en marcha en un terminal, el texto sin guardar, las llamadas, las
grabaciones, los programas de la caja y otros programas, y una foto o un correo elegido por su número en una lista. El chat se abre solo.

| Orden | Qué hace |
| --- | --- |
| `osyr ui restore [status]` | activado o no, y cuántas ventanas hay guardadas |
| `osyr ui restore on` | lo activa (lo predeterminado); las ventanas que no se pudieron abrir se descartan |
| `osyr ui restore off` | lo apaga y borra lo guardado |
| `osyr ui restore pause` / `resume` | conserva lo que hay y no registra cambios / vuelve a registrar |
| `osyr ui restore forget` | borra lo guardado; el siguiente cambio se vuelve a registrar |
| `osyr ui restore now` | abre lo guardado que no esté ya abierto |

Estas órdenes son de la persona: el analizador del asistente no las tiene (`PERSON_COMMANDS` en `ui.py`).

**Qué se guarda**, en `~/.local/state/osyr/session.json` (modo 0600, con la copia anterior al lado): para cada ventana su
tipo, escritorio, pantalla, orden, si era flotante, a pantalla completa y tenía el foco, y o bien la carpeta del terminal
o bien lo que se pidió que mostrara la vista (que puede incluir palabras de búsqueda y nombres de notas, eventos,
contactos y documentos). Nunca el título de una ventana, una dirección web ni una línea de órdenes. `osyr backup` deja
fuera estos archivos ([[everyday-tools#backup]]).

**Cuándo se guarda:** 2 segundos después del último evento de ventanas de sway (`DEBOUNCE`) y cada 30 segundos
(`EVERY`). Si hay menos ventanas que antes, solo se guarda tras 10 segundos de calma (`SHRINK`), y nada una vez que se ha
visto un cierre de sesión o un apagado: las ventanas que se cierran porque el ordenador se apaga no son decisión de la
persona.

**La restauración** se ejecuta una vez, al arrancar el escritorio:

1. Espera a que se repongan las pantallas ([[desktop#screens]]; el servicio de disposición deja una marca), a que la
   pantalla esté desbloqueada y, mientras una versión nueva del sistema está a prueba, a que esa versión se conserve
   ([[updates#trial]]). Una versión que no se conservó no abre nada ni registra nada.
2. Abre las ventanas de una en una, sin darles el teclado, y mueve cada una a su escritorio. Un terminal cuya carpeta ya
   no existe, o no es de la persona, se abre en la carpeta personal.
3. La ventana que tenía el foco lo recupera solo si la persona no ha tocado nada entretanto.
4. Una ventana que no se pudo abrir se guarda en un archivo aparte y se intenta de nuevo en el siguiente inicio de
   sesión o con `now`.

:::why
El archivo se trata como no fiable: diga lo que diga, solo se arrancan tres cosas, cada una con una lista fija de argumentos y sin shell: el lanzador de OSYR Browser, el terminal de OSYR, y una vista de Falken para una de las peticiones de lectura de la lista. Y
si el escritorio se cae durante una restauración o en los 30 segundos siguientes (`GUARD`), no se repite sola en cada
inicio de sesión: un aviso ofrece `osyr ui restore now`, y no se registra nada hasta que la persona decida.
:::

## Copiar, pegar, deshacer y rehacer {#editkeys}

*Novedad de la v0.75.0.* Las mismas teclas funcionan en todas las ventanas, terminales incluidos: Ctrl+C copia, Ctrl+V
pega, Ctrl+Z deshace y Ctrl+Y rehace lo que escribes. En un terminal Ctrl+C también detiene programas, así que solo copia
cuando hay texto seleccionado (y quita la selección); sin nada seleccionado llega al programa. Ctrl+Mayús+C y
Ctrl+Mayús+V ya no hacen nada. Arrastrar el ratón sin más selecciona texto también en un programa que se queda con el
ratón (vim, htop); los clics y la rueda siguen llegando al programa, Alt+arrastrar es del programa y Ctrl+arrastrar
selecciona un rectángulo.

| Dónde | Cómo se hace |
| --- | --- |
| terminales | `foot.ini` y dos parches de foot ({{dir:board/osyr/patches/foot}}): `0003` añade la acción «copiar solo con una selección» (una tecla mantenida lo hace una vez), `0004` la opción `drag-selects` |
| los prompts de arriba de la pantalla (Super+D, Super+O, Ctrl+L) | un parche de `wmenu` ({{file:board/osyr/patches/wmenu/0002-same-editing-keys.patch}}): Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+Z, Ctrl+Y; Esc cierra. Un campo de contraseña nunca se copia |
| el prompt del shell | {{file:board/osyr/rootfs-overlay/usr/share/osyr/edit-keys.bash}} |
| el chat y el prompt flotante | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/editkeys.py}} |

- **El shell.** El terminal convierte Ctrl+Z en «suspender» antes de que el shell pueda leerlo, así que `edit-keys.bash`
  lo desactiva mientras el prompt espera y lo vuelve a activar antes de que se ejecute una orden: Ctrl+Z sigue
  suspendiendo un programa en marcha. Deshacer y rehacer necesitan las teclas habituales del shell (emacs). Todo
  [[glossary#bash|bash]] interactivo lee el archivo: {{file:board/osyr/rootfs-overlay/etc/bash.bashrc}} (que bash lee solo
  gracias a {{file:board/osyr/patches/bash/0001-system-bashrc.patch}}),
  {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-keys.sh}} para los shells de inicio de sesión, el `.bashrc` que
  OSYR da a cada persona, y el shell de la caja, al que se le pasa el texto ([[the-box]]).
- **El texto pegado espera a Enter.** Con el [[glossary#bracketed-paste|pegado entre corchetes]] un salto de línea dentro
  de lo pegado no ejecuta nada. {{file:board/osyr/rootfs-overlay/etc/inputrc}} lo activa para todo programa que lee
  líneas con [[glossary#readline|readline]], y `/etc/osyr/inputrc` para el chat. En el chat, `chatline.py` se ocupa de
  escribir y pegar mientras el asistente trabaja ([[assistant#waiting]]).
- **Preguntas.** `fresh()` en `editkeys.py` descarta lo que se escribió o se pegó antes de una pregunta, así que solo la
  contestan las teclas pulsadas después. Espera 350 ms de silencio (`QUIET`), más que el retardo de repetición del
  teclado (`repeat_delay 300` en `/etc/sway/config`): una tecla pulsada justo antes de la pregunta y aún mantenida no
  envía nada hasta su primera repetición, y un Enter mantenido así habría respondido que sí a una pregunta `[Y/n]`. Un
  retardo mayor puesto a mano, o el de otro ordenador que escribe por SSH, queda fuera de esta protección. Desde la
  v0.76.0 la misma regla vale para el primer arranque, la prueba de hardware, la consola que aparece al salir del
  asistente, las peticiones de contraseña y la ventana de llamada (cómo preguntan las órdenes de `osyr` está en
  [[osyr-cli]]).
Un pegado que aún está llegando se descarta hasta su marca de fin, hasta que pasen 3 s sin ningún byte, o 6 s desde su comienzo.

## Capturas de pantalla {#screenshots}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-screenshot}} hace la foto con `grim`, la guarda en
`~/Pictures/Screenshots` (se conservan las 50 más nuevas) y traza el resultado.

| Cómo | Qué obtienes |
| --- | --- |
| Impr Pant | la pantalla entera, guardada y copiada al portapapeles |
| Mayús+Impr Pant, Super+Mayús+S, `osyr ui screenshot --area` | un rectángulo elegido con el ratón (`slurp`), guardado y copiado; Escape cancela |
| `osyr ui screenshot` | la pantalla entera, guardada |

Solo se elige un rectángulo a la vez, la elección termina sola tras 120 segundos y uno de menos de 5 píxeles no
captura nada. La orden `osyr ui screenshot` (no las teclas, que son de la propia persona) se niega mientras puede haber
una contraseña en la pantalla o una llamada muestra vídeo; con `--area` vuelve a mirar una vez elegido el rectángulo. El
historial del portapapeles no guarda imágenes ([[desktop#clipboard]]).

## La barra: osyr-status {#bar}

sway ejecuta una barra de estado. En `/etc/osyr/theme/sway.conf` el `status_command` de la barra es {{file:board/osyr/rootfs-overlay/usr/bin/osyr-status}}, un único proceso de Python de larga duración que imprime una línea cada 5 segundos (o de inmediato cuando recibe la señal SIGUSR1, que envían la voz y las órdenes de teclado). En los aspectos oscuro y claro habla el protocolo JSON de swaybar, con colores y bloques; en el aspecto clásico imprime el estado sencillo de una línea de antes. Muestra, cuando es relevante: la cámara y el micrófono en uso, `● ASK` mientras el prompt flotante de verdad está abierto (solo para la ventana que arrancó el chat, `ask.live_window`), el asistente (listo, arrancando o apagado para el modelo local; el proveedor y su modelo para uno remoto), cuánto se ha llenado el contexto del chat, la red, el volumen, la batería, la temperatura, la memoria libre y la hora. La red usa `osyr.net`, las mismas funciones que `osyr net status` (`net.connection()`: `ip` y los objetos de iwd por D-Bus, 15 s cada uno; un motivo nuevo por el que no puede saberlo va una vez al registro de la barra). Las palabras salen en el idioma del sistema (`theme.bar_words`). A un asistente remoto lo nombra {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#remote_label}} («VPS QWEN4 35B»: el proveedor y un nombre corto del modelo, `short_model()`), que usa también la pantalla de inicio del chat, así que las dos lo nombran igual.

## El aspecto: temas y color de énfasis {#look}

Existen cuatro aspectos: `dark` (el predeterminado), `light`, `contrast` (contraste alto) y `classic` (el viejo fósforo verde, con la barra abajo). Hay ocho colores de énfasis (`blue`, `green`, `teal`, `orange`, `pink`, `purple`, `amber`, `phosphor`). La elección de la persona vive en `~/.config/osyr/theme.conf` (`THEME=`, `ACCENT=`), escrito por `osyr ui theme` y `osyr ui accent` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#theme_cmd}} y {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#accent_cmd}}); el instalador también lo escribe, a partir del del pendrive, para la primera persona del disco ([[install-and-first-start#carry]]). `contrast` no se guarda en `theme.conf`: es el interruptor de accesibilidad (`osyr a11y contrast`) sobre uno de los otros aspectos, y `theme.effective()` los combina.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py}} contiene las tablas: `PALETTES` (colores de oscuro y claro), `ACCENTS` (un color para oscuro y uno para claro), `ANSI` (los 16 colores de los terminales), las fuentes (`UI_FONT` Inter, `TERM_FONT` JetBrains Mono, `MONO_FONT` DejaVu Sans Mono) y los valores del clásico. A partir de ellas, una función, `sway_text`, produce el texto de la sección de aspecto de sway; el texto del aspecto predeterminado es el archivo {{file:board/osyr/rootfs-overlay/etc/osyr/theme/sway.conf}}, entre marcas «generated», y una prueba comprueba que el archivo es igual a lo que escribe la función. Cuando cambia el aspecto, `apply_session`:

1. escribe `~/.config/sway/config.d/30-osyr-theme.conf` (`write_sway`, mediante `atomic_write`: un archivo temporal y luego un renombrado, para que nunca exista un archivo a medio escribir; `changing()` toma un bloqueo para que dos cambios a la vez se conserven los dos);
2. reescribe el archivo de accesibilidad, cuya fuente de la barra sigue al aspecto;
3. recarga sway (la barra incluida) cuando un archivo cambió, y actualiza los huecos y bordes de las ventanas ya abiertas;
4. salvo que el contraste alto esté activado, vuelve a colorear los terminales abiertos con las secuencias de escape de color estándar (OSC 4, 10, 11, 12) escritas en sus propios terminales (`recolour_terminals`);
5. le dice a [[glossary#mako|mako]] qué modo usar (`makoctl mode`, `mako_mode`).

Los terminales nuevos reciben sus colores de `osyr-term`, que da a foot la paleta como opciones `-o`. La pantalla de bloqueo lee el mismo archivo ([[login-and-session]]). Tras cada cambio, `login.sync_later` copia el aspecto al espejo de la pantalla de entrada ([[login-and-session#login-py]]). Fuera de una sesión gráfica el cambio se guarda y la orden dice «(from the next login)» («desde el próximo inicio de sesión»).

### Fuentes {#fonts}

Inter (interfaz) y JetBrains Mono (terminales) son archivos de fuente variable únicos que descargan los paquetes de Buildroot ({{file:package/inter-font/inter-font.mk}}, {{file:package/jetbrains-mono-font/jetbrains-mono-font.mk}}); Noto Color Emoji viene de {{file:package/noto-emoji/noto-emoji.mk}}. {{file:board/osyr/rootfs-overlay/etc/fonts/local.conf}} le dice a fontconfig que el nombre «Inter» significa «Inter Variable», y que DejaVu Sans Mono y luego la fuente de emojis en color son los respaldos para los caracteres que a una fuente le faltan. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fontcache.py#refresh}} ejecuta `fc-cache` una vez después de cada imagen nueva (al iniciar sesión, desde `osyr-skel-sync`), porque las fuentes nuevas de una imagen actualizada quedaban sin verse tras una caché vieja.

## La pantalla de inicio del chat {#welcome}

Lo que el chat enseña al abrirse se elige como el aspecto: `osyr ui welcome summary|greeting|brand`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#welcome_cmd}}), guardado para cada persona en
`~/.config/osyr/welcome.conf` (`WELCOME=`) y leído de forma estricta: cualquier otra cosa es `summary`, la de serie. `summary` saluda
a la persona según la hora y enseña siempre tres tarjetas, también en un ordenador nuevo y vacío: HOY (las próximas citas de la agenda, o «Nada hoy ni mañana» y una petición de ejemplo), CORREO (los correos nuevos de la copia local, o «Nada nuevo» y cuándo se revisó por última vez, o «Aún sin revisar»; sin cuenta, «Aún no hay cuenta de correo» y `/mail account`) y ESTE ORDENADOR (el asistente que responde, la red, la batería si la hay, la versión o una actualización pendiente); `greeting` enseña cuatro peticiones de ejemplo; `brand` enseña OSYR en letras grandes y
solo las afirmaciones que son ciertas en este ordenador (una carpeta personal cifrada, no hace falta ninguna cuenta en internet). El chat la dibuja con
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#screen}}.
- **Afirmaciones de privacidad solo cuando son del todo ciertas.** «Tus conversaciones se quedan en este ordenador» y «Modelo local» se enseñan solo cuando `strictly_local()` del chat lo dice: el modelo local es el asistente elegido, no hay un segundo proveedor configurado y el chat no está en el modelo local solo porque el de fuera falló. Si no, la línea al pie solo nombra quién responde.

- **Solo datos locales, en medio segundo.** `Gather` lee cada tarjeta en un hilo propio en cuanto el chat arranca,
  de archivos que ya están en el ordenador (el archivo de la agenda con el lector de la aplicación Agenda, la carpeta del correo y
  el índice de Correo, `power.battery()`, la respuesta guardada de la comprobación de actualizaciones) y, en un hilo propio, `net.connection()`: dos programas locales (`ip`, y busctl preguntando a iwd) con 1 s cada uno (`NET_TIMEOUT`), nunca una petición hacia fuera; lo que no puede saber no da línea, nunca «Sin red». Lo que no está listo 0,5 s después se deja fuera; una
  tarjeta que falla se deja fuera y queda en el registro del chat (`welcome_card`), igual que el motivo por el que no se pudo saber una parte (`partial`).
- **Un solo nombre para el asistente.** La tarjeta y el pie lo nombran con {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#assistant_label}}: a un proveedor remoto, como lo nombra la barra. La barra no nombra el modelo local; la tarjeta lo nombra con el nombre corto del archivo que indica `llama.conf` (leído, nunca preguntado al servidor) y el pie dice «Asistente en este ordenador».
- **Una sola regla para el punto del asistente.** La barra y el pie bajo el prompt dibujan el mismo punto, que calcula {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#dot_tone}}: verde cuando {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#local_only}} dice que no hay nada preparado para enviar una conversación fuera (el modelo local es el asistente elegido y no hay segundo proveedor); ámbar con un proveedor externo, con un segundo proveedor externo (la barra dice «Asistente listo (+ servidor)», el pie «Asistente en este ordenador + servidor») y, en la barra, mientras arranca el modelo local; rojo cuando el asistente no responde. El pie no hace ninguna llamada a la red, así que con un proveedor externo sale ámbar (solo la barra pasa a rojo cuando deja de responder) y el pie sale rojo cuando el chat volvió al modelo local. Con alto contraste el punto es siempre amarillo y lo dicen las palabras. `strictly_local()` es `local_only()` más «no estar en un respaldo».
- **Se redibuja al cambiar de tamaño.** La pantalla de inicio se dibuja de nuevo cuando la ventana cambia de tamaño en el primer prompt vacío (`REDRAW` en `osyr-chat`), y las tarjetas se leen otra vez, así que una cuenta de correo guardada entretanto aparece. Si se escribió algo más en la pantalla al empezar (un aviso, las noticias), no se redibuja, para no perderlo. La ventana de la cuenta de correo que abre el chat (`held_command`) dice «Pulsa Intro para cerrar esta ventana» y se cierra con Intro, en el idioma del sistema.
- **Tranquila, y nunca vacía.** Como mucho tres líneas bajo cada etiqueta (`LINES`). Una línea de tarjeta es un `Line`: si no cabe en su recuadro, dice lo mismo en menos columnas (`short`: «Hoy libre», «Bat 64 %»); una pista atenuada ocupa las filas libres (`fit()`). Nunca se cortan: la batería (un nombre de wifi largo cede, `fit_one()`), `/update` y `/mail account`; por debajo de 70 columnas `one_line()` corta antes las otras partes y luego deja fuera la batería antes que un aviso de actualización. «¿Te lo leo?» solo se ofrece cuando una tarjeta tiene algo que leer (citas, correo nuevo).
- **Texto, no imágenes.** Los recuadros son líneas Unicode medidas en celdas del terminal (`width()`: los acentos ocupan una celda, el chino, japonés o coreano
  dos), así que los bordes quedan rectos con cualquier nombre. Por debajo de 70 columnas las tarjetas pasan a ser líneas simples. `Style` toma los
  colores del aspecto: el de énfasis en oscuro y claro, solo negrita y los colores del terminal en alto contraste y
  clásico, nada sin un terminal de color.
- **Siete idiomas** en `TEXTS`. El aspecto clásico sigue escribiendo antes su viejo rótulo y una frase de película.

## Terminal, lanzador y programas pequeños {#small}

| Programa | Qué hace |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/bin/osyr-term}} | arranca foot con `/etc/xdg/foot/foot.ini` y el contraste y el tamaño de fuente de la persona (`a11y.foot_command`); si algo falla abre igualmente foot a secas. Sus programas son normales cuando se acaba la memoria (100, [[login-and-session#memory]]), salvo en el terminal del propio chat |
| {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} | los ajustes de foot: fuente, márgenes, historial de 5000 líneas, la paleta oscura; OSC 52 (un programa que lee o rellena el portapapeles) apagado y los avisos propios del terminal sin mostrar nada, y las teclas de copiar, pegar y arrastrar de [[desktop#editkeys]], porque un programa de la caja también se ejecuta en foot ([[the-box#terminal]]); `pipe-visible` asignado a una tecla que ningún teclado tiene (para leer en voz alta) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-term-open-link}} | lo que foot ejecuta cuando la persona elige un enlace en el modo URL (`[url] launch` de `foot.ini`). Solo pasan `http://` y `https://` (foot entrega un enlace `file:` como una ruta suelta, que el navegador buscaría en la web); se rechaza una dirección con un espacio, una barra invertida, un carácter que no se ve, un carácter no ASCII o de más de 2000 caracteres. Antes de abrir nada, un aviso de selección (`osyr-menu`) nombra el sitio ("not secure" si es `http` simple) y tiene la dirección completa como único elemento: Intro la abre con `osyr browser open --target=DIRECCIÓN --new-tab` (en OSYR Browser), Esc sale, y el texto escrito no abre nada. Cada rechazo es un aviso del escritorio, porque foot no envía la salida del programa a ninguna parte |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu}} | `wmenu` (o `wmenu-run` con `--run`) con los colores y la fuente del aspecto de `theme.menu_args`; si eso falla, los colores clásicos. Lo que arranca toma el sitio de un programa normal cuando se acaba la memoria (100) |
| {{file:board/osyr/rootfs-overlay/etc/osyr/inputrc}} | las teclas del editor de línea del asistente (con deshacer y pegado entre corchetes), leído en lugar de `~/.inputrc` para que un archivo de la carpeta personal no pueda cambiar lo que escribe una tecla |
| `usr/share/X11/locale/` | la tabla Compose de libX11 (licencia MIT), sin la cual las teclas muertas (acentos) no funcionan con la distribución española |

**Enlaces en un terminal sin ratón** (v0.74.0). Un programa que imprime un enlace largo partido en varias líneas (un enlace de inicio de sesión) no deja al ratón forma de seleccionarlo, y el texto de un terminal no es de fiar, porque lo elige un programa. Por eso `foot.ini` asigna Ctrl+Mayús+Y (`show-urls-copy`) al modo URL de foot, que pone una etiqueta de letra en cada enlace de la pantalla; al teclear una etiqueta se copia ese enlace al portapapeles. Ctrl+Mayús+O es la tecla propia de foot para las mismas etiquetas y abre el enlace a través de `osyr-term-open-link`. Las dos son pulsaciones de la propia persona y la copia la hace foot, así que sigue en pie la decisión sobre OSC 52: un programa sigue sin poder leer ni rellenar el portapapeles. Dos de los parches de foot ({{dir:board/osyr/patches/foot}}) hacen honestas las etiquetas: `0001` hace que cada etiqueta lleve la dirección a la que el enlace va de verdad (el texto que un programa imprime para un enlace puede decir una dirección y apuntar a otra) y `0002` mueve una etiqueta a la izquierda cuando el borde derecho de la ventana la cortaría. [[build-and-image#externalmk]] los aplica. Las etiquetas aún pueden taparse entre sí, y por eso el abridor pregunta antes con un aviso que no se puede tapar. El razonamiento de seguridad está en `docs/SECURITY.md`, «The terminal».

## Notificaciones {#notify}

**mako** muestra las notificaciones; sus ajustes son {{file:board/osyr/rootfs-overlay/etc/xdg/mako/config}}: el aspecto oscuro por omisión, y los demás aspectos como *modos* (`theme-light`, `theme-classic` y `a11y-contrast`, que va después de ellos para que gane). Los avisos críticos se quedan hasta que se cierran. Los avisos de la cámara y de la grabación van en la capa superpuesta, encima de las ventanas a pantalla completa. Un modo más, `call-share`, oculta todos los demás avisos mientras una llamada privada comparte toda la pantalla.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/notify.py}} los envía sin libnotify: `send()` llama a `org.freedesktop.Notifications.Notify` mediante `busctl`; una etiqueta `replace` deja que un aviso nuevo ocupe el lugar del viejo. Para varias personas en un ordenador añade `send_to_user` y la **cola de los administradores**: `send_to_admin` muestra un aviso de actualización o de salud a la persona que está en la pantalla si esa persona es administradora; si no, `queue()` lo guarda como un archivo pequeño en `/var/lib/osyr/notices` (como máximo 50). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-notices}} (`osyr-notices show`, arrancado por `osyr-session`) los muestra y los quita cuando un administrador inicia sesión; para cualquier otra persona no hace nada.

## Historial del portapapeles {#clipboard}

`osyr clipboard watch` (arrancado por sway) ejecuta `wl-paste --watch osyr clipboard record`. Cada copia de texto pasa por `record` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clipboard.py#record}}, que conserva las 30 más nuevas (`MAX_ENTRIES`) en `$XDG_RUNTIME_DIR/osyr/clipboard-history.json`, modo 0600, que se pierde al cerrar la sesión salvo que se active `osyr clipboard history keep on` (entonces `~/.local/share/osyr/clipboard-history.json`). Nunca conserva una copia que parezca una contraseña: una que el origen marca (tipos con «password», «sensitive» o «secret» en el nombre), una hecha mientras tiene el foco la ventana de un gestor de contraseñas (`MANAGERS`), o una sola palabra con forma de clave (`looks_secret`; puede saltarse una palabra inocente, que es el error más barato). Los textos de más de 100 000 caracteres y las imágenes no se conservan. Super+V ejecuta {{file:board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick}}: lista el historial en el lanzador y devuelve la elección al portapapeles; luego pulsas Ctrl+V. (En esta lista Ctrl+C elige la entrada, como Enter: su línea se muestra acortada, la entrada está entera.) El asistente nunca recibe el historial salvo mediante la herramienta de portapapeles del chat con vistas previas cortas, y las órdenes `osyr clipboard` se le rechazan.

## Pantallas {#screens}

`osyr ui display` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/display.py}}) lista, enciende y apaga, fija la resolución o la escala, extiende o duplica pantallas. Lee las salidas de sway (`swaymsg -t get_outputs`) y aplica cada cambio al instante (comprobado: véase «El sí de sway no es de fiar» más abajo); además lo recuerda por modelo de monitor (marca, modelo y número de serie) en `~/.config/sway/config.d/50-osyr-displays.conf`, para que un monitor que se vuelve a conectar vuelva como estaba. Un ajuste que no se aplicó no se escribe ahí. Un modo que la pantalla no ofrece se rechaza antes de preguntarle a sway (`UI_BAD_MODE`): sway diría que sí y volvería al modo preferido de la pantalla. sway no puede duplicar, así que `mirror` ejecuta **wl-mirror**, una ventana a pantalla completa en la pantalla de destino que copia la de origen. `osyr ui brightness` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py}}) le pide a [[glossary#logind|logind]] que fije la retroiluminación (nunca por debajo del 5 %: una pantalla negra sin una forma fácil de volver). `osyr ui keyboard` escribe el archivo del teclado y se lo dice a sway al instante; la consola de texto conserva a propósito la distribución elegida en el primer arranque, porque una frase escrita con una distribución no se puede escribir con otra. `osyr ui clock` elige un reloj de 12 o de 24 horas para la barra y la pantalla de bloqueo.

### El sí de sway no es de fiar {#verified}

*Novedad de la v0.72.0.* En el portátil de 2014 del dueño (un chip gráfico AMD con el controlador `radeon`, que no tiene modesetting atómico), sway respondió `success: true` a `output HDMI-A-1 position 1366 0`, su propio registro decía que el cambio había fallado, y `get_outputs` seguía mostrando el sitio antiguo. La disposición recordada se volvió a poner sin efecto y el vigilante guardó entonces la disposición equivocada.
Desde entonces todo ajuste de salida que envía el código de OSYR pasa por una sola función, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/outputset.py#change}}: la disposición recordada que se vuelve a poner, todo lo que escribe `osyr ui display`, `osyr screen on|off` y el zoom de accesibilidad. Sus pasos:

1. Envía las órdenes; una orden que sway rechaza con un error se deja y se informa.
2. Vuelve a mirar `get_outputs` (hasta `PATIENCE` = 1,5 segundos, porque sway ejecuta una orden un momento después de responder) y compara lo pedido (encendida o apagada, modo, escala, transformación, posición) con lo que hay (`matches`). Un modo se compara con el que sway elige de la lista de la propia pantalla: la frecuencia de refresco más cercana de ese tamaño.
3. Lo que no se aplicó se envía **una vez más, dentro de una secuencia de alimentación** que funcionó al hacerla a mano: la alimentación de cada otra pantalla encendida se apaga, `POWER_OFF_WAIT` (1 s), las órdenes, `CHANGE_WAIT` (2 s), su alimentación se vuelve a encender (siempre, en un `finally`, y nunca a una pantalla que un `disable` de la secuencia acaba de apagar). Después se lee la alimentación: una pantalla que sigue oscura recibe un `power on` más, y si sigue oscura el registro dice `POWER_STILL_OFF`. La pantalla que queda encendida es la primera externa entre las que no se aplicaron. Sin otra pantalla encendida, se cicla en su lugar la alimentación de la propia pantalla; el código dice que esa variante no está probada en hardware.
4. Vuelve a mirar y responde con una palabra: `DIRECT` (se aplicó de inmediato), `RECOVERED` (se aplicó en la secuencia), `FAILED` o `BUSY`. Nunca entra en un bucle y nunca ejecuta más de una secuencia por llamada.

Las respuestas que recibe una persona o el asistente: `osyr ui display` dice `SCREEN_NOT_CHANGED` («las pantallas no cambiaron, no se guardó nada», con la salida: desenchufar el cable del monitor y volver a enchufarlo, o reiniciar con él conectado); `osyr screen on` dice `SCREEN_NOT_ON` y `osyr screen off` dice `SCREEN_NOT_OFF`; el zoom también dice `SCREEN_NOT_CHANGED` (más abajo). Un cambio que solo necesitó el segundo intento simplemente se registra (`RECOVERED`).

Dos procesos no deben ejecutar la secuencia a la vez, y el vigilante (más abajo) no debe guardar el estado a medias. Así que cada cambio mantiene un `flock` sobre `screen-change.lock` en la carpeta de ejecución propia de la sesión (`$XDG_RUNTIME_DIR/osyr`); los usos dentro de un mismo proceso cuentan como uno. Un cambio que no lo consigue en `LOCK_WAIT` (15 s) no envía nada y responde `BUSY`: las órdenes dicen `SCREENS_BUSY` («Otro cambio de las pantallas está en marcha; no se cambió nada»). Dos archivos pequeños en la misma carpeta llevan datos entre procesos: `screen-failed.json` (el identificador del proceso y un plazo `FAILED_KEEP` = 30 s por delante en el reloj monótono de la máquina) dice que un cambio falló, y `screen-dark.json` lista las pantallas que una secuencia apagó, hasta que su alimentación vuelve. Si una secuencia se corta (SIGTERM se convierte en una excepción durante ella, así que el `finally` se ejecuta; SIGKILL no puede), la lista se queda, y `recover_dark()` enciende la alimentación de esas pantallas en el siguiente arranque del vigilante y siempre que no haya ninguna pantalla iluminada (`DARK_RECOVERED`). Las pantallas oscuras sin esa lista son el apagado de pantalla del programa de inactividad (`output * power off`, [[desktop#idle]]) y se dejan en paz. Los archivos se leen como no fiables: deben ser archivos normales del mismo usuario, pequeños, y no enlaces.

**La disposición de las pantallas.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screenlayout.py}} (`osyr screen layout`)
recuerda, para cada *conjunto* de pantallas conectadas, lo que hizo la persona: cada pantalla encendida o apagada, su modo,
escala, rotación y posición, y qué escritorios (espacios de trabajo de sway) están en qué pantalla. Una pantalla se conoce por su marca, modelo
y número de serie según `swaymsg -t get_outputs` (por el nombre de su conector, como `eDP-1`, cuando están vacíos o son
«Unknown»); un conjunto es la lista ordenada de ellas, así que un portátil solo y el mismo portátil en una mesa con su monitor son dos
disposiciones. El servicio es `osyr screen layout watch`, arrancado por la configuración de sway. Vuelve a poner la disposición recordada
al empezar el escritorio y cada vez que se conecta o se quita una pantalla, y sigue los eventos `output`
y `workspace` del propio sway (`swaymsg -t subscribe`), así que se ve cualquier forma de cambiar una pantalla: `osyr ui display`, una
orden `swaymsg`, o un escritorio movido a mano. Una ráfaga de eventos es un solo guardado, hecho `DEBOUNCE` (1,5) segundos después del
último (un cambio de las pantallas hecho por el propio OSYR mantiene el bloqueo de arriba, y el vigilante no guarda mientras otro proceso lo mantiene: `WAIT_OWN_CHANGE`, y vuelve a mirar tras la siguiente calma). `osyr ui display` también pide un guardado al instante (`note_change`), así que un cambio se conserva aunque el vigilante no
esté en marcha. El ciclo que ve una conexión o una desconexión aplica la disposición recordada del conjunto nuevo y nunca guarda antes,
porque la colocación de los escritorios que hace sway por su cuenta no es una elección de la persona; un `swaymsg reload`, que OSYR mismo hace para
el tema y el zoom, se trata igual.

La disposición recordada también se vuelve a poner mediante `outputset.change`. Si ese cambio FALLÓ (el suyo, o el `screen-failed.json` de otro proceso), lo que sway muestra entonces no es la elección de la persona: mientras las pantallas sigan exactamente así, el vigilante no guarda nada y registra `KEPT_AFTER_FAILED`, y el primer cambio que haga la persona después se guarda como siempre. Si otro proceso tenía el bloqueo y no se envió nada, la disposición se vuelve a poner tras la siguiente calma (`BUSY`).

Dos reglas lo mantienen seguro. Una disposición recordada que apagaría todas las pantallas conectadas nunca se aplica (esa parte
se ignora), y después de cada aplicación, si no hay ninguna pantalla encendida *e iluminada* (encendida y con su alimentación activa), las pantallas que el propio OSYR oscureció recuperan su alimentación y, si no basta, se enciende la interna (`eDP`, `LVDS` o `DSI`) o, si no, la primera que esté apagada (`NONE_ON_FIXED`; `NONE_LIT` cuando hay pantallas encendidas, ninguna iluminada y OSYR no puede hacer nada). Y el archivo no es de fiar: el estado
es `~/.config/osyr/screen-layouts.json` (0600, escrito entero y movido a su sitio; como máximo `MAX_SETS` = 16 conjuntos, se descarta el que
se usó hace más tiempo), cada campo se comprueba al leer, las órdenes de sway se construyen como listas de argumentos y nunca con una shell, y un archivo que no es nuestro o no se puede
leer se aparta como `screen-layouts.json.bad`. Cuando aparece una pantalla que sway muestra conectada pero inactiva (visto en un portátil de 2014 cuyo controlador gráfico se negó a encender un monitor enchufado con la sesión abierta), el vigilante prueba una vez, para esa aparición, la secuencia de encendido de `screencmd.bring_on` (más abajo, ahora `outputset.change`), salvo que la disposición recordada diga que la pantalla está apagada (`Watcher.hotplug`). `osyr screen layout [show]` cuenta lo que se recuerda para las pantallas
conectadas ahora y `osyr screen layout forget` lo olvida; la línea del registro tiene cuentas y la marca y el modelo de las pantallas, nunca
un número de serie ni el nombre de un espacio de trabajo. Las comprobaciones están en `tests/screenlayout_cases.py` (un sway de mentira) y en la
sección `[screen-layout]` de `tests/vm-checks.sh` (el sway real de la imagen, con su única pantalla virtual).

**Pantallas por nombre.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py}} es `osyr screen list|on|off|move`: la persona (o el asistente, por voz) nombra una pantalla con palabras sencillas, «laptop» (la interna), «monitor», «monitor 2», o el propio nombre de sway (`HDMI-A-1`). `list` da el nombre corto de cada pantalla, si está encendida o apagada, su tamaño y sus escritorios; `off` nunca apaga la última pantalla encendida; `move DESKTOP WHICH` mueve un escritorio (o `all`) a esa pantalla. Son reversibles, así que el asistente las ejecuta sin preguntar. Cambian sway solo en tiempo de ejecución (no se escribe nada en el archivo de `osyr ui display`), y el vigilante las guarda como elección de la persona. `on` comprueba que la pantalla se encendió de verdad; {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py#bring_on}} ahora se lo pide a `outputset.change` (la secuencia de arriba: la alimentación de las otras pantallas se apaga, un segundo, enable, dos segundos, su alimentación se vuelve a encender, siempre en un `finally`). Si eso también falla, la respuesta es `SCREEN_NOT_ON`, nunca «hecho»; `off` se comprueba igual (`SCREEN_NOT_OFF`); y cuando otro cambio tiene el bloqueo, ambas dicen `SCREENS_BUSY`. `off` también se niega cuando la pantalla es la última *iluminada*, no solo la última encendida (`SCREEN_LAST_ON`). El registro solo tiene nombres de conector y cuentas (`screen output`: `ON_RETRY`, `ON_RECOVERED`, `ON_FAILED` y, con un prefijo para quien llama: `LAYOUT_`, `DISPLAY_`, `ZOOM_`, `HOTPLUG_`, `FALLBACK_`; `POWER_STILL_OFF`, `DARK_RECOVERED`, `SCREENS_BUSY`).

## Inactividad, bloqueo y suspensión {#idle}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py}} contiene los ajustes, y {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} hace el trabajo:

| Orden | Ajuste (en `~/.config/osyr/idle.conf`) | Valor por omisión |
| --- | --- | --- |
| `osyr ui lock [minutes\|off]` | `LOCK_MINUTES` (1-240) | 20 |
| `osyr ui screen-off [minutes\|off]` | `SCREEN_OFF_MINUTES` (1-240) | 5 minutos después del bloqueo |
| `osyr ui suspend [minutes\|off] [--battery\|--plugged]` | `SUSPEND_BATTERY_MINUTES`, `SUSPEND_PLUGGED_MINUTES` (5-480) | 30 cada uno |
| `osyr ui suspend now` | ninguno: suspende al instante | n/d |
| `osyr ui lid [suspend\|lock\|nothing] [--plugged]` | el de logind, en `/etc/systemd/logind.conf.d/50-osyr-lid.conf`, escrito por un ayudante de root; con batería la tapa siempre suspende, solo `--plugged` puede bloquear o no hacer nada | suspender |

Se llama al ayudante de root que hay detrás del ajuste de la tapa mediante {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#run_helper}}: `sudo -n` sin contraseña, una línea JSON de vuelta, y una respuesta de fallo (`ADMIN_FAILED`) si no puede ejecutarse o no contesta dentro de `timeout` segundos (60 por defecto; otras órdenes que usan el mismo ayudante, como `osyr bt reset`, pasan uno más largo: 150 frente a los 120 del propio ayudante).

El archivo contiene solo números sencillos. `osyr-idle` lo lee con `sed` (nunca lo ejecuta), construye con él una línea de órdenes de **swayidle** y la lanza con `exec`; cuando cambia un tiempo, `idle.relaunch` arranca swayidle de nuevo. Desactivar el bloqueo necesita la contraseña del administrador. swayidle lo construye {{file:package/swayidle/swayidle.mk}}. Antes de suspender automáticamente, `osyr-idle suspend` le pregunta a `osyr ui idle-busy`, que se niega mientras haya una llamada, una grabación de pantalla o de reunión, una grabación de voz, una actualización escribiéndose o un inhibidor de suspensión de un programa activo (`idle.busy`). Una máquina virtual nunca se suspende sola. Cómo ocurre entonces el bloqueo se cuenta en [[login-and-session#lock]].

`osyr ui suspend now` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#suspend_now}}) suspende el ordenador al instante. Ejecuta `sudo -n /usr/bin/systemctl suspend`, la única orden que `/etc/sudoers.d/zz-osyr-power` deja ejecutar sin contraseña a cada persona (los miembros de `osyr-people`); la imagen no tiene polkit, así que `systemctl suspend` a secas responde "Access denied". La pantalla se bloquea con `osyr-sleep-lock.service`, que se ejecuta antes de cada suspensión ([[login-and-session#lock]]). La orden vuelve cuando el ordenador despierta. Con `--battery` o `--plugged` responde `USAGE`; si no se puede suspender, responde `SUSPEND_FAILED`.

## Grabación de pantalla {#recording}

`osyr screen record start|stop|status` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screen.py}}) graba con **wf-recorder** ({{file:package/wf-recorder/wf-recorder.mk}}); `--area` usa **slurp** ({{file:package/slurp/slurp.mk}}) para elegir una región. Las reglas, del propio módulo: una banda roja debe estar en pantalla todo el tiempo (una segunda barra de sway, `osyr-rec`, definida en {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}} y mantenida en orden por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-recbar}}); si no se puede mostrar, no se graba nada; y si deja de mostrarse, la grabación se detiene tras unos segundos. El límite es de 30 minutos por omisión y 240 como máximo, y se detiene cuando queda menos de 1 GiB libre. El vídeo es un `.webm` en `~/Videos` (VP8 y Opus: sin H.264, por motivos de licencia); la tasa de fotogramas depende del procesador. Con más de una pantalla encendida, se graba la que tiene el foco (la primera si ninguna lo tiene). El grabador es su propio programa, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-screenrec}}, que sobrevive a la orden. `osyr-recbar`, al despertar después de que swaybar lo detuviera mientras la banda estaba oculta, deja pasar una vuelta antes de juzgar, para no ocultar la banda de una grabación que está empezando. La misma banda se muestra también durante las reuniones grabadas y las llamadas privadas con cámara o pantalla compartida.

## Accesibilidad {#a11y}

`osyr a11y` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py}}) tiene `read`, `stop`, `zoom`, `contrast`, `font`, `apply` y `status`. Los ajustes están en `~/.config/osyr/a11y.json` (`zoom`, `contrast`, `font`).

- **Zoom** (de 1,0 a 3,0) multiplica la escala propia de cada pantalla; la escala base se recuerda por sesión. Las escalas pasan por `outputset.change` como todo ajuste de pantalla ([[desktop#verified]]); si una pantalla no aplicó su escala, la orden responde `SCREEN_NOT_CHANGED` («el zoom está guardado, pero las pantallas no cambiaron; llegará con el próximo inicio de sesión»), y `SCREENS_BUSY` cuando otro cambio de las pantallas estaba en marcha.
- **Contraste** escribe `~/.config/sway/config.d/40-osyr-a11y.conf` (texto y números fijos), recarga sway, avisa a los terminales abiertos para que cambien de paleta y fija el modo `a11y-contrast` de mako.
- **Fuente** (de 8 a 32, en pasos de 2) cambia los terminales y la barra.
- **Leer** dice en voz alta la ventana con el foco o, con `--selection`, el texto seleccionado. El origen depende de la ventana (`kind`): un terminal entrega su texto visible mediante la tecla `pipe-visible` de foot, que `a11y` pulsa con `wtype`; un archivo con un nonce se asegura de que no se tome una respuesta tardía de una lectura anterior ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-a11y-take}}); cualquier otra ventana, incluida la de OSYR Browser, la escribe en segundo plano el modelo de visión local. Se dicen como máximo 8000 caracteres. Antes de hacer esa imagen se aplica la regla de toda imagen de la pantalla: mientras pueda haber una contraseña en ella (la ventana del almacén, una contraseña mostrada, una página del navegador que el almacén rellenó) o una llamada muestre vídeo, `read` se niega (`A11Y_HIDDEN`), porque una página puede dibujar la contraseña que se le dio.

:::why
Lo que se lee en voz alta va de la pantalla a la voz y nunca al modelo: la orden responde solo con recuentos, y su traza contiene los mismos recuentos. En la pantalla bloqueada `read` dice solo que está bloqueada (`lockscreen.is_locked`, `lockscreen.spoken`), nunca lo que hay detrás.
:::

## Los paquetes ayudantes de Wayland {#packages}

Pequeños programas construidos a partir de `package/` por Buildroot (cómo se construye un paquete: [[build-and-image]]): {{file:package/mako/mako.mk}} (notificaciones), {{file:package/swayidle/swayidle.mk}} (inactividad), {{file:package/grim/grim.mk}} (capturas de pantalla), {{file:package/slurp/slurp.mk}} (elegir una región), {{file:package/wtype/wtype.mk}} (escribir y pulsar teclas mediante un teclado virtual; lo usan el lector y `osyr app type`), {{file:package/wl-clipboard/wl-clipboard.mk}} (`wl-copy`, `wl-paste`), {{file:package/wl-mirror/wl-mirror.mk}} (duplicar una pantalla), {{file:package/wf-recorder/wf-recorder.mk}} (grabar) y los tres paquetes de fuentes de arriba.

## Vista previa del aspecto {#preview}

{{file:scripts/look-preview.sh}} (con {{dir:scripts/look-preview/}}) construye imágenes PNG de cada aspecto a partir de los archivos de configuración reales, en un contenedor Docker con sway funcionando sin pantalla. Necesita Docker y no forma parte de la imagen ni de las pruebas; las imágenes son para la documentación.

## Lo que esto no hace {#limits}

- El aspecto cambia solo valores fijos y listados; no hay colores ni fuentes a medida.
- El zoom y el contraste se aplican a la sesión en marcha; fuera de una, tienen efecto en el siguiente inicio de sesión.
- El portapapeles guarda solo texto, y puede descartar una palabra suelta inocente que parezca una clave.
- Las ventanas que se abren de nuevo son solo terminales y las vistas del asistente, sin lo que había en ellas.
- La lectura en voz alta funciona para los terminales y, despacio, otras ventanas (también la del navegador) mediante el modelo de visión; no lee lo que hay detrás de un bloqueo.
