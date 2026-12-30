---
id: diagnostics
title: "Diagnósticos: trazas, autopruebas e informes de problemas"
short: Diagnósticos
summary: Cómo ayuda OSYR cuando algo va mal: la traza que deja cada herramienta, osyr sys y su prueba de hardware, el diagnóstico del ordenador lento, osyr-hwtest, y el informe de problemas y su receptor.
commit: be28ecde
---

## Por qué existe esta pieza {#why}

OSYR funciona en ordenadores corrientes que nadie ha probado antes: un chip wifi con un controlador malo, un ventilador atascado, una
batería gastada. Cuando algo va mal, el propietario no siempre sabe decir qué, y quien lo arregla
no puede ver la máquina. Por eso OSYR tiene cuatro ayudas, de la más pequeña a la más grande:

1. **Una traza.** Cada herramienta escribe una línea sobre cada ejecución, de modo que un informe posterior pueda decir qué falló y cuándo.
2. **Autopruebas.** `osyr sys selftest` y `osyr-hwtest` comprueban el hardware y dicen qué funciona.
3. **Un diagnóstico.** `osyr sys diagnose` responde a «¿por qué va lento mi ordenador?» y propone arreglos.
4. **Un informe de problemas.** `osyr-diag` empaqueta los registros y los resultados de las pruebas y, si la persona está de acuerdo, los envía a un
   receptor que mantiene el proyecto.

Una regla recorre las cuatro: lo que sale del ordenador se **elige por nombre y se comprueba**, y nunca contiene lo que
la persona escribió, dijo o guardó. Cada sección siguiente dice qué significa eso para su parte.

## La traza: una línea por ejecución {#trace}

El archivo {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py}} escribe `~/.local/state/osyr/tools.log`, una línea JSON por cada ejecución de una
herramienta. Una línea tiene la hora, la `tool` (las palabras propias de la orden, como `box install`; nunca lo que va después), un
`event` (`ok`, `fail`, `crash`, `interrupted`...), un `code` de resultado (como `NET_NO_LINK`), los `seconds` que tardó y
un `detail` corto.

Quién la escribe: `main()` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py}} registra cada orden `osyr` cuando termina
([[osyr-cli]]), con los marcos del fallo si se colgó. Una herramienta en Python puede envolver su trabajo en la clase
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py#timed}}. Un script de shell llama al pequeño programa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-trace}} (`osyr-trace TOOL EVENT [CODE] [SECONDS] [DETAIL]`, que siempre sale con 0).

Tres reglas mantienen el registro inofensivo:

- **El registro comprueba lo que se le da**, lo llame quien lo llame. Un nombre de herramienta que no sean palabras sencillas en minúsculas, un evento o un
  código con una forma equivocada: todo se convierte en `?` (`record`, con los patrones `TOOL`, `EVENT`, `CODE`).
- **El detalle se limpia** con `scrub`: se sustituyen las direcciones web, las direcciones de correo y las carpetas (una ruta conserva solo
  el nombre del archivo), se queda en una línea y se corta a `DETAIL_MAX` (200) caracteres. `clean_fields` hace lo mismo con
  los campos de texto libre del registro propio del chat.
- **Un cuelgue nombra lugares, no mensajes.** `crash` escribe `cli.py:71 main > box.py:412 make ; OSError`: nombres de archivo,
  números de línea, nombres de función y la clase del error, nunca el texto del error (podría contener un título o un nombre). Un error de archivo que `cli.py` convierte en el resultado `FILE_ERROR` ([[osyr-cli]]) se sigue trazando como un cuelgue, para que se encuentre una orden que debería haberlo manejado (v0.72.0). Solo un error sobre un archivo propio de la persona cuenta como `FILE_ERROR` (`persons_file_error` en `cli.py`): un programa que falta, un archivo que falta de los propios de OSYR (bajo `/usr`, `/etc`, `/run` o `~/.config/osyr`) o un error sin archivo nombrado sigue siendo `INTERNAL_ERROR`, un fallo de OSYR mismo.

Nada de esto puede costarle a una herramienta su trabajo: un registro que no se puede escribir se salta (`record` captura todo). El
registro se mueve a `tools.log.old` al pasar de `LOG_MAX` (256 KiB). Cuando root ejecuta una orden (la actualización desde el chat, un
temporizador) no se escribe nada: la carpeta personal de root no es la de la persona, y root no debe escribir en una carpeta que es de la persona.

:::why
La regla del propietario es que cada herramienta deja una traza, y que los errores se muestran y nunca se tragan. Sin la
traza, un informe diría «no funcionó» y nada más. Con ella, quien lee el informe ve qué
orden falló, con qué código, tras cuántos segundos y en qué función si se colgó, y aun así no puede ver
una sola cosa de lo que escribió la persona.
:::

## Las órdenes del sistema: `osyr sys` {#sys}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sys.py}} es dueño de la orden `osyr sys` y construye sus subórdenes en `register`; las
más pesadas viven en los archivos de debajo. (Una suborden más, `sys sudo`, pertenece a [[guards]].)

| Orden | Archivo | Qué hace |
| --- | --- | --- |
| `osyr sys status` | `sys.py` | lo que necesita la atención de la persona: la contraseña de fábrica, y el navegador cuando está anticuado o no es seguro |
| `osyr sys selftest` | `sys.py` | prueba el hardware, una línea por cada prueba |
| `osyr sys thermal` | `thermal.py` | temperatura, velocidad y limitación de la CPU |
| `osyr sys power` | `power.py` | el perfil automático de batería / enchufado |
| `osyr sys power limit` | `powerlimit.py` | el límite de potencia sostenida del procesador mientras está enchufado |
| `osyr sys diagnose`, `osyr sys fix` | `slow.py` | por qué va lento, y los arreglos |
| `osyr sys time` | `clock.py` | fecha, zona horaria y sincronización del reloj |
| `osyr sys keyboard` | `keyswap.py` | los teclados; intercambia las teclas Alt y Windows de uno |

### La autoprueba {#selftest}

`selftest` en `sys.py` ejecuta la lista `TESTS`: `cpu`, `gpu`, `displays`, `backlight`, `battery`, `thermal`, `wifi`,
`bluetooth`, `sound`, `model` y `voice`. Cada prueba es una función pequeña que devuelve un estado (`ok`, `warn` o
`fail`) y una línea de detalle. Una prueba que lanza un error se convierte en un `fail` con la clase y el mensaje del error, de modo que una prueba rota
nunca detiene a las demás. La orden tiene éxito cuando ninguna prueba falló; con fallos responde
`SELFTEST_FAILED` y su pista le dice al lector que envíe un informe (`REPORT`).

La prueba `model` (`t_model`) pide al modelo local su estado de salud, lo que carga el modelo si está parado. Cuando
hay elegido un proveedor de IA de fuera no lo hace: entonces el modelo local no hace falta, así que la prueba solo mira
(`local_up` en `ai.py`) y responde `warn` con "not checked", tanto si el modelo está cargado como si no. Una vez la
autoprueba de un informe arrancó el modelo de 5 GB en un ordenador que usaba un proveedor remoto.

La prueba de sonido, `t_sound`, es la más interesante. Reproduce un tono de 1000 Hz por el altavoz mientras graba
con el micrófono, y luego busca ese tono en la grabación con el método de Goertzel (`goertzel`: la parte de
la energía de la señal que hay en una frecuencia). Si esa parte supera 0,05, funcionan el altavoz y el micrófono. Si el
micrófono grabó solo silencio, lo dice y nombra las causas probables. El volumen se sube solo durante la prueba
y se deja como estaba. Se oye un pitido corto a propósito. Graba de la entrada predeterminada a propósito: comprueba que la salida predeterminada llega a la entrada predeterminada, así que, a diferencia de la escucha de OSYR, no pasa por la regla única del micrófono de `micpick.py` ([[voice#micpick]]).

### Temperatura y limitación {#thermal}

El modelo local mantiene el procesador ocupado durante minutos, y un ordenador delgado se calienta entonces y baja su propia velocidad
(*throttling*, limitación térmica), así que las respuestas se vuelven lentas sin motivo visible. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/thermal.py}} lee los
números de `/sys`: la temperatura (`cpu_temp`, del sensor propio de la CPU, si no de la zona del paquete, si no de la zona más
caliente), cuántas veces dicen los contadores de Intel que la CPU se limitó desde el arranque (`throttle_count`), y la velocidad media
como proporción del máximo (`freq_percent`). A partir de `HOT = 90` grados avisa. `osyr sys thermal`, la barra, la
autoprueba (`selftest_check`) y el diagnóstico del ordenador lento leen estas mismas funciones.

### El perfil de energía {#power}

Con batería, un portátil debería ahorrar energía; enchufado, debería ir a toda velocidad. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/power.py}}
lo hace solo: `apply` elige el perfil (`on_ac`) y luego cambia tres cosas, solo si el perfil
cambió de verdad:

- la preferencia de energía de la CPU (`set_epp`: `balance_power` con batería, `balance_performance` enchufado), cuando el
  controlador la tiene;
- el brillo de la pantalla (`set_brightness`): se baja a `BATTERY_BRIGHTNESS` si era mayor, y se restaura cuando
  vuelve el cargador, salvo que la persona lo cambiara entretanto;
- los hilos del modelo (`set_llama`): menos con batería. El servidor del modelo no puede cambiar los hilos mientras funciona, así que
  `restart_llama_when_idle` lo reinicia solo cuando no está respondiendo, y si no lo intenta de nuevo un minuto después.

Dos cosas lo ponen en marcha: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power.service}} al arrancar, antes del modelo, y una regla de udev,
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}}, cada vez que cambia la fuente de energía. Los ajustes están en
{{file:board/osyr/rootfs-overlay/etc/osyr/power.conf}} (`ENABLED`, `BATTERY_BRIGHTNESS`, `BATTERY_LLAMA_THREADS`). La unidad está
confinada: solo puede escribir en `/run` y en sysfs, y solo puede hablar con esta máquina. Véase [[model-server]] para el modelo.

**Enchufado o no.** `on_ac` deja fuera primero las fuentes de alcance `Device` (la batería de un ratón o de un teclado
no es la del ordenador). Si no queda ninguna batería responde "enchufado" (un ordenador de sobremesa o una máquina
virtual). Una batería cuyo estado es `Discharging` significa "con batería", esté lo que esté conectado. Si no, cuenta
una fuente de tipo `Mains` conectada, y una de tipo `USB` solo cuando dice que negocia la potencia (`[PD` en su
`usb_type`) o la batería se está cargando (`_charger_is_real`): un móvil o un concentrador en un puerto USB normal
también aparece como conectado, y no es un cargador.

`osyr sys power` sin palabras es `show`: dice si el ordenador está enchufado, el nivel de la batería y,
para una máquina sin batería, lo dice con claridad y da una pista al modelo, porque una vez un modelo pequeño respondió
«el nivel no se muestra» ante un portátil al que le habían quitado la batería.

### El límite de potencia del procesador {#power-limit}

Muchos portátiles se venden con un límite de potencia *sostenida* (Intel lo llama PL1: cuántos vatios puede gastar el
procesador durante mucho tiempo) más bajo del que el propio procesador permite, así que una respuesta larga del modelo
local va más lenta de lo que podría. El firmware vuelve a poner ese límite en cada arranque, así que un valor cambiado
a mano se pierde. `osyr sys power limit`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/powerlimit.py}}) guarda la elección del administrador y la aplica
de nuevo por sí solo.

- **Qué se escribe.** Solo la restricción a largo plazo (`constraint_0`, llamada `long_term`) de los dominios de
  paquete del procesador en `/sys/class/powercap` (`domains`), en las dos interfaces de Intel cuando existen
  (`intel-rapl:N`, la de msr, e `intel-rapl-mmio:N`). El límite a corto plazo no se toca nunca, ni nada más. Un
  ordenador sin powercap (una máquina virtual, un procesador AMD) responde `POWER_LIMIT_UNSUPPORTED` y nada cambia.
- **Los márgenes** (`bounds`). El mínimo es `FLOOR_W` (5 W; menos se toma por un error al teclear). El máximo es el
  doble del mayor entre el valor del propio firmware y el máximo que informa el procesador, con un tope de
  `HARD_MAX_W` (65 W). El doble, porque el máximo informado suele ser solo la potencia nominal, por debajo de lo que el
  procesador puede sostener; pero un error al teclear como 250 no debe pasar. Un valor fuera responde
  `POWER_LIMIT_OUT_OF_RANGE`.
- **Solo enchufado.** Con un límite elegido y el cargador puesto (`on_ac`), se escriben los vatios elegidos. Con
  batería, o después de `osyr sys power limit default`, se vuelven a escribir los valores que había justo antes de la
  subida de OSYR. Sin límite elegido, o cuando OSYR no subió nada en este arranque, no se escribe nada: un firmware que
  baja el límite por sí solo con batería se deja en paz.
- **La marca** es `/run/osyr/power-limit-state.json`: por dominio, el valor leído antes de la primera subida de este
  arranque (`before`) y el valor que escribió OSYR (`wrote`). Un valor solo se vuelve a escribir donde el dominio
  conserva exactamente lo que escribió OSYR; si el firmware lo cambió desde entonces, OSYR no escribe nada ahí y quita
  la marca. Un problema (un registro que el núcleo rechaza, un valor editado a mano fuera de los márgenes) se dice una
  vez por arranque; sus repeticiones terminan en silencio con éxito.

**Quién lo cambia.** Cualquiera puede mirar: `osyr sys power limit` sin palabras (`show`) da el límite actual y el del
firmware, el elegido, si está enchufado o no, el margen permitido, la temperatura del paquete y el contador de
estrangulamientos de `thermal.py`. Cambiarlo (`limit`, con vatios enteros como `25` o `25W`, o `default`) es cosa de
un administrador: la orden llama a `osyr-settings-root power-limit` a través de `sudo` (la regla solo lo permite al
grupo `wheel`; [[security-hardening#settings-root]]), y ese ayudante, como root, ejecuta
`osyr sys power limit-apply --set`, que comprueba los márgenes, escribe `/etc/osyr/power-limit.conf` (una línea,
`LIMIT_WATTS=`; `write_conf`) y lo aplica (`apply`). Otra persona recibe `ADMIN_ONLY`. La pista de la respuesta le dice
al asistente que pregunte antes a la persona, como para cualquier cambio.

**Cuándo se aplica.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power-limit.service}} ejecuta
`osyr sys power limit-apply` sin valor, como root: al arrancar (está activado en el preset y también lo pide
`osyr-power.service`, para un sistema actualizado solo por código), y después de volver de la suspensión, porque el
firmware puede poner de nuevo su propio límite entonces. Solo puede escribir en `/run` y en sysfs, y no tiene red. La
regla de udev {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}} lo arranca en dos casos más:
cuando aparece un dominio de powercap (sus módulos del núcleo a veces se cargan después del arranque), y cuando cambia
la fuente de energía. Para lo segundo, el pequeño script
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-power-limit-event}} compara el tipo, el estado de conexión y el
estado de la fuente con los últimos que vio (guardados en `/run/osyr/power-limit-seen/`), y arranca la unidad solo
cuando alguno cambió, así que los eventos periódicos de la batería no arrancan nada.

:::why
La protección contra el calor del propio procesador sigue al mando: sigue bajando la velocidad cuando está demasiado
caliente, diga lo que diga el límite. OSYR no escribe directamente ningún registro del procesador ni cambia ningún
voltaje; escribe un valor a través de los ficheros powercap del núcleo, solo enchufado, y deja exactamente lo que
encontró.
:::

### El teclado: las teclas Alt y Windows {#keyboard}

Algunos teclados envían las teclas Alt y Windows (Super) al revés, y los atajos de OSYR usan Super.
`osyr sys keyboard` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/keyswap.py}}) lista los teclados que ve sway
(`sway_inputs`; un teclado virtual se deja fuera) por un nombre corto sin las palabras que parecen números de serie
(`short_name`), y dice de cada uno si las teclas están intercambiadas. `osyr sys keyboard swap-alt-win on|off [keyboard]`
cambia uno; el nombre puede omitirse cuando solo hay un teclado conectado.

El ajuste es por teclado y por persona: una línea `input "<identifier>" xkb_options altwin:swap_alt_win` en el fichero
propio de la persona `~/.config/sway/config.d/11-osyr-keyboard-swap.conf`. sway lee esa carpeta al iniciar la sesión y
vuelve a aplicar la línea cada vez que se conecta ese teclado, así que no hace falta que se ejecute nada más; la orden
también envía la misma línea a sway en el momento (`swaymsg`). El teclado conserva su distribución y su repetición. No
hace falta root: el fichero es de la persona. El único texto que entra en el fichero es el identificador que dio sway,
y solo si encaja con `ID_OK` (letras, cifras y unos pocos signos): el nombre de un dispositivo lo elige quien fabricó el
dispositivo, y unas comillas o un `;` en él escribirían si no una orden de sway (`KEYBOARD_ID_REFUSED`).

### Hora y zona horaria {#clock}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py}} muestra la fecha, la zona y si el reloj se pone en hora desde Internet
(`show`), enumera zonas por país o ciudad (`list_zones`) y fija una zona (`set_zone`). Fijarla necesita root, así que
pasa por el ayudante `osyr-settings-root` con una regla que permite solo esa forma sin contraseña. La verdad sobre la zona
es el enlace `/etc/localtime` (`link_zone`). Después de un cambio vuelve a poner el temporizador de los recordatorios (`arm` en `remind.py`, [[everyday-tools#timed]]), porque ese temporizador se puso con el reloj de la zona anterior.

### Ajustes específicos de portátiles {#hardware-files}

Unos pocos archivos pequeños de la imagen existen por portátiles reales:

- {{file:board/osyr/rootfs-overlay/etc/modprobe.d/rtl8723be.conf}} apaga el ahorro de energía del chip wifi Realtek RTL8723BE (habitual en
  portátiles HP de 2014-2017): despertar su radio bloqueaba una CPU durante minutos y congelaba la máquina, y el ahorro de energía propio del enlace
  hacía que perdiera el punto de acceso. Su comentario dice dónde se midió esto.
- {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-resumed}} se ejecuta tras cada reanudación y escribe el tiempo encendido en
  `/run/osyr/resumed`. El asistente lo lee (`since_resume` en `warmup.py`): justo después de despertar espera un rato a
  un modelo remoto al que la red todavía no llega, en vez de recurrir enseguida a otro, y no se fía de una velocidad
  medida justo después de despertar.
- {{dir:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/}} contiene un drop-in que hace que `sleep.target` arrastre la unidad que
  bloquea la pantalla antes de dormir. El bloqueo en sí se explica en [[login-and-session]].

## «¿Por qué va lento mi ordenador?» {#slow}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} es el archivo más largo de esta pieza, y existe porque la queja más habitual
en un ordenador viejo es «va lento». `osyr sys diagnose` mira, en unos segundos y sin cambiar
nada, lo que suele causarlo, y ordena las causas.

**Mirar.** `gather` reúne los hechos, cada parte por separado, de modo que una que falle queda anotada (una línea `step_fail` en
la traza, y una lista `skipped` en la respuesta) y el resto sigue: los procesos y la carga de la CPU (`processes`,
`sample`), la memoria y el swap (`memory`), el espacio libre en disco y las esperas (`disks`), la temperatura y los ventiladores (`thermal`, `fans`),
el perfil de energía, los servicios fallidos o que se reinician (`services`), los errores de la última hora en el journal (`journal`),
los hilos y la memoria propios del modelo (`model`), y los trabajos en segundo plano (`background`). Las herramientas estándar (`ps`,
`systemctl`, `journalctl`, `df`) y `/proc` y `/sys` son las fuentes, de modo que las pruebas pueden sustituir un ordenador entero
por uno falso.

**Juzgar.** `analyse` convierte los hechos en **causas**, cada una con una puntuación, pruebas en palabras sencillas y arreglos
propuestos. Ejemplos de ids de causa: `runaway-program`, `memory-full`, `disk-full`, `too-hot`, `model-threads`,
`power-saver-on`, `on-battery`, `service-loop`, `browser-tabs`, `background-jobs`, `log-errors`. Las cinco mejores salen
primero la más probable. Lo que solo puede hacer una persona (limpiar las rejillas, añadir memoria, cambiar una batería) es **consejo**, nunca
una acción.

**Arreglar.** `osyr sys fix` hace un arreglo cada vez:

| `osyr sys fix ...` | Qué hace |
| --- | --- |
| `close PID [--force]` | cierra un programa de la persona (`f_close`) |
| `stop-service NOMBRE --user` | detiene un servicio de la propia persona |
| `clear-cache` | vacía la carpeta de caché de la persona |
| `power-saver on\|off` | el perfil de ahorro de energía |
| `model-threads N\|default` | menos hilos para el modelo local |
| `pause-background` | pausa la comprobación diaria de actualizaciones (hasta 24 horas) y la sincronización |
| `undo` | deshace el último arreglo que se puede deshacer |

Cada arreglo pregunta primero a la persona: responde `CONFIRM_REQUIRED` con la pregunta en el idioma de la persona (`ask`),
y el chat la muestra. El token que lo confirma lo hace `token` y se pasa con `--confirm`, una opción oculta de la
ayuda que, como dice su comentario, lleva el sí del chat, nunca el del modelo. Lo que se hizo se guarda en `~/.local/state/osyr/fixes.json` para que `undo`
pueda revertirlo (`save_fix`, `f_undo`).

:::why
El asistente no debe poder dañar el ordenador mientras intenta ayudar. Por eso algunas cosas **nunca** se cierran ni se
detienen, se pida lo que se pida: los hilos del kernel, los procesos del sistema y de otras personas, el escritorio, la
terminal, los shells, el sonido, la red, el chat y todos los programas de OSYR (OSYR Browser no es uno de ellos: la persona puede cerrarlo como cualquier navegador), y el servidor del modelo (en su lugar se bajan sus hilos). Las listas son `NEVER_CLOSE`, `NEVER_CLOSE_PREFIX` y `NEVER_STOP` en `slow.py`. El texto leído de
los registros y de la lista de procesos se marca como datos, no como instrucciones (`NOTE`), porque un programa hostil podría ponerse
un nombre que sea una frase dirigida al modelo.
:::

## La prueba de hardware: `osyr-hwtest` {#hwtest}

La autoprueba no puede comprobarlo todo: si se oyó un pitido, si una memoria USB se monta, si la pantalla de
bloqueo funciona. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-hwtest}} es una prueba guiada para una máquina real. Hace por sí mismo todo lo que puede y
pregunta a la persona solo lo que necesita ojos u oídos. La lista es `TESTS`: `boot`, `boot-time`, `services`, `storage`,
`memory`, `selftest` (ejecuta las pruebas de `sys.py`), `model`, `vision`, `clipboard`, `bluetooth`, `network`, `web`,
`battery`, `usb`, `lock` y `dictation`; también se comprueba un recordatorio.

La prueba `web` usa OSYR Browser como lo usa la persona, con `osyr browser open`, `read` y `tabs` desde su propio terminal, sin necesitar un sí del chat. El navegador solo entrega sus páginas a una persona en un terminal, así que lanzada desde el chat o desde una tarea programada la prueba falla y lo dice (`NEEDS_GRANT`). Abre y lee la página web de OSYR (o `OSYR_HWTEST_URL`), comprueba que la ventana del navegador es una, en el espacio de trabajo 2 (`web-window`), y luego, con pequeñas páginas servidas desde el propio ordenador, que las cookies sobreviven al cierre del navegador (`web-cookie`), que una página que va a otro sitio, vuelve y va otra vez sigue mostrando cada página (`web-cross-site`), y el vídeo y el sonido. Solo cierra las pestañas que abrió, que reconoce por su dirección, y deja las de la persona. Un navegador que ya estaba abierto solo se cierra (para la prueba de las cookies) después de preguntar, y se vuelve a abrir; sin ese sí, la prueba se salta. Un navegador que arrancó la prueba se cierra en orden al final.

Cada prueba llama a `record` con `ok`, `warn`, `fail` o `skip`. Una pregunta la hace `ask`, que devuelve «nadie
presente» con `--auto` o cuando no hay terminal, y entonces la prueba se salta, nunca falla. Desde la v0.76.0 solo contestan a una pregunta las teclas pulsadas después de ella, y donde
Intro significaría sí, unas teclas que no paran cuentan como no. Al final el
resultado va a `~/.local/state/osyr/hwtest/` como `last.json`, `last.txt` y una copia con fecha, y el programa ofrece
enviarlo con `osyr-diag --no-screenshots --quick`.

| Opción | Significado |
| --- | --- |
| `--auto` | sin preguntas: se saltan las pruebas que necesitan a una persona |
| `--no-send` | no ofrece enviar el resultado |
| `--only a,b` | solo estas pruebas (`--list` las muestra) |

Una prueba muestra cómo trata a las máquinas lentas. La prueba del navegador abre cada página con `open_page`. El `open` de la persona solo entrega la dirección al navegador, así que `read_until` lee la página hasta que ha llegado, durante hasta `READY_WAIT` (150 segundos; el primer arranque del navegador tras encender puede ser lento). Solo se esperan las respuestas de una página que aún está en camino (`COMING`, como `PAGE_NOT_READY` o `BROWSER_NOT_OPEN`); cualquier otro rechazo es definitivo, igual que una dirección que no se pudo entregar al navegador que ya estaba en marcha (`ADDRESS_NOT_DELIVERED`). Una página solo cuenta cuando están sus palabras y su dirección es la que se abrió (`there`: el mismo host y una ruta que empieza igual), así la página que se veía antes no puede pasar por ella. Un fallo de `web-open` anota además la pista de la respuesta, el único sitio donde algunos errores dicen su motivo.

Las comprobaciones de medios del navegador (`web-video`, `web-audio`) no esperan un tiempo fijo: la del vídeo lee la página de prueba cada 2 segundos hasta que el vídeo lleva 1 segundo (como mucho `MEDIA_WAIT` = 30 segundos), y la del sonido pide a la persona que haga clic en «Play sound» en la página (el navegador solo arranca el sonido tras un clic de verdad), espera el clic como mucho `CLICK_WAIT` = 90 segundos y luego el sonido como mucho `SOUND_WAIT` = 20 segundos («AUDIO blocked» falla al instante; sin clic, o con `--auto`, es `skip`), porque un equipo lento tarda segundos en arrancar la reproducción de medios del navegador. Cada detalle del informe se guarda en una sola línea.

## El informe de problemas: `osyr-diag` {#diag}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-diag}} es un script de shell, a propósito: debe funcionar desde la consola de texto aunque el
escritorio no haya arrancado. Recoge en una carpeta temporal privada (`umask 077`) y empaqueta un `.tar.gz`.

**Qué recoge.** Datos del sistema y de la imagen (`system.txt`, `build-info.txt`, el registro de actualizaciones), hardware (`cpu.txt`,
`memory.txt`, `pci.txt`, `usb.txt`, `dmi.txt`), quién ocupa la memoria (`memory-by-program.txt`, de
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py}}: solo nombres de programa, nunca una línea de órdenes, con número, RAM y swap), energía y temperatura, gráficos, sonido (incluidas las pruebas del códec y de
cancelación de eco), archivos de voz y sus tamaños, el journal de systemd y las unidades fallidas, el estado del servidor del modelo y una
medición corta de velocidad, la red, la versión del navegador, si está anticuado y lo que la imagen anota sobre su compilación
(`other-browser.txt`, y el registro propio del lanzador, solo con códigos, [[the-box#other-browser]]), el resultado de `osyr sys selftest` y el último `osyr-hwtest`. Cada orden se ejecuta
mediante `run`, que la limita a `RUN_TIMEOUT` segundos (20 por defecto) para que nada pueda colgar la recogida.

**Memoria.** `oom.txt` dice qué programas se terminaron porque se acabó la memoria, en este arranque y en el anterior, por nombre y tamaño, y el sitio que ocupan ahora los programas de la sesión ([[login-and-session#memory]]).

**Qué nunca recoge.** No toma las claves de los proveedores de IA, las contraseñas de wifi (`/var/lib/iwd` se deja en paz), el texto
de los recordatorios (solo cuántos hay), ni `shell.log` (cada orden que ejecutó el asistente). Los registros de la carpeta de estado
de la persona se envían **por nombre**: la lista `SENT_LOGS` (incluye `sway.log` y, desde la v0.73.0, `sway.log.tail`, las últimas líneas de una sesión larga que `osyr-logcap` guarda cuando `sway.log` está lleno; [[login-and-session#logcap]]), y una segunda lista, `NEVER_SENT_LOGS`, de registros que se quedan. Entre ellos están `browser-host.log` (el puente de mensajes del navegador) y `camera.log` (cada uso de la cámara de la caja, con los nombres de los programas de la persona; en la v0.72.0, también `microphone.log`, lo mismo para el micrófono), y sus `.old`. Un
registro nuevo no se envía hasta que alguien decide que debe enviarse; la prueba `tests/diag_cases.py` falla si el árbol puede
escribir un registro que no está en ninguna de las dos listas. Las aplicaciones Falken ([[falken-apps]]) se describen solo por cómo funcionan:
`osyr-diag-apps` lanza cada una aparte e informa de recuentos y respuestas de sí o no, nunca una nota, un correo o un título. Los registros del enlace y de las descargas del navegador tampoco se copian: el informe recibe cuántas veces ocurrió cada suceso y motivo del enlace en 14 días (`apps/browser-link.txt`) y, de las descargas, líneas reconstruidas solo con campos comprobados, nunca una dirección ni el nombre de un archivo (`apps/browser-downloads.txt`).

**Qué pregunta.** Con una terminal, primero pregunta qué ocurrió; el texto va a `description.txt`, lo primero que ve
quien lee. Luego, cada una opcional y desactivada por defecto: imágenes de los escritorios, cuáles de las
tres últimas capturas de pantalla incluir (máximo 4 MB cada una y 12 MB en total), y las últimas cinco conversaciones de los
últimos siete días (`SEND_CHATS`, hasta 2 MB). Por último **enumera cada archivo con su tamaño y pregunta «Send this
report?»** (¿Enviar este informe?). Cada una de estas preguntas solo se contesta con lo que se escribe después de ella: lo que se escribió o se pegó antes se descarta. Sin terminal no sube nada, salvo que un programa que la persona lanzó sabiendo que envía un informe haya dado `--yes`.

**Los escritorios, uno a uno.** El fallo suele estar en otro escritorio que el que se ve. Cuando la terminal es una ventana de sway, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagdesks.py}} va a cada espacio de trabajo que tiene ventanas, para que la persona vea lo que se capturaría, pregunta sí o no por ese (también con `--shot-now`), hace la captura solo con un sí y al final vuelve al espacio de trabajo y a la ventana que la persona tenía; la terminal del informe se aparta al scratchpad mientras se hace la captura. Un escritorio con una ventana de la bóveda o de un secreto (también su petición de clave), el vídeo de una llamada o la pantalla bloqueada ni siquiera se muestra; una contraseña rellenada en una página no lo impide (esa regla es solo para la captura del asistente): la persona ve el escritorio, recibe un recordatorio de revisarlo si hubo un relleno, y decide. Sin sway, sin terminal o cuando la terminal no es una ventana de sway, pregunta una vez por la pantalla a la vista, como antes.

| Opción | Significado |
| --- | --- |
| `--local` | solo recoge; el archivo se queda en `/tmp` |
| `--yes` | sube sin preguntar |
| `--quick` | sin autoprueba y sin prueba de velocidad del modelo (`osyr-hwtest` ya las hizo) |
| `--message TEXTO` | la descripción, sin preguntar |
| `--chats` / `--no-chats` | incluir o no las conversaciones |
| `--screenshots` / `--no-screenshots` / `--shot-now` | capturas de pantalla sin preguntar |

**Adónde va.** {{file:board/osyr/rootfs-overlay/etc/osyr/diag.conf}} da la dirección (`URL`) y el valor predeterminado para las conversaciones
(`SEND_CHATS=ask`); cada persona puede cambiar el segundo en `~/.config/osyr/diag.conf`. El token de subida es un archivo
aparte, `/etc/osyr/diag.token`, legible solo por root y el grupo `osyr-people`, de modo que cualquier persona puede enviar un informe pero
otros programas no. El token se pasa a `curl` en un archivo de cabeceras, nunca en la línea de órdenes, donde `ps` lo
mostraría. Tras la subida el resultado se escribe en la traza (`report ok` o `report fail CURL_n`), y el paquete se
borra; solo se queda en `/tmp` con `--local`, con ninguna subida configurada, o tras una subida fallida, para que la persona
pueda copiarlo a mano.

## El receptor {#receiver}

El otro extremo es {{file:scripts/diag-server.py}}, un pequeño servidor en Python (solo biblioteca estándar) que se ejecuta en el
servidor propio del proyecto detrás de Apache, en `https://ccmai.org/osyr-diag/upload`. No forma parte de la imagen. Sus reglas,
según el código:

- el token `Authorization: Bearer` debe coincidir (`hmac.compare_digest`), si no `403`;
- una subida es como mucho de `MAX_UPLOAD` (64 MB); todos los informes juntos, como mucho `MAX_TOTAL` (2 GB), si no `507`;
- un visitante puede subir una vez cada `MIN_INTERVAL` (10 s) y 24 veces al día (`limited`; un visitante IPv6 cuenta como
  todo su /64, `bucket`);
- el archivo se escribe como `.part` y se renombra solo cuando está completo (`save_upload`), y se nombra a partir de la fecha, el nombre
  del equipo (limpiado) y un sufijo aleatorio;
- los informes de más de `KEEP_DAYS` (30) se borran cada hora (`expire_reports`).

El mismo servidor también hace el emparejamiento de proveedores de IA (`osyr ai pair`); eso no es diagnóstico y no se explica
aquí, salvo que sus pequeñas peticiones JSON (`read_json`) deben ser UTF-8 estricto y no anidar más hondo de lo que Python puede analizar; si no, son una petición incorrecta. La unidad de servicio {{file:scripts/osyr-diag-receiver.service}} lo ejecuta con su propia cuenta, `osyr-diag`, sin
ver `/home`, con solo la red de loopback, sin capacidades y con un límite de memoria de 256 MB; su cabecera enumera los pasos
de instalación.

## Qué está protegido y qué no {#limits}

- **El informe es decisión de la persona**: no se envía nada sin la respuesta a «Send this report?» o `--yes`.
- La traza y los registros elegidos se limpian, pero la limpieza se basa en patrones; el texto libre que una persona escribió en las
  palabras de una orden no estaría en la traza, ya que solo se guardan las palabras de la orden, no sus argumentos.
- Las conversaciones y las capturas de pantalla pueden mostrar cosas privadas; son opcionales, están desactivadas por defecto y la pregunta lo dice.
- El receptor guarda los informes 30 días y cualquiera con el token puede enviar uno: es un canal de soporte, no un
  archivo seguro.

## Dónde mirar a continuación

- Cómo se construye y responde cada orden: [[osyr-cli]].
- Las comprobaciones del endurecimiento del propio sistema, `osyr security status`: [[security-hardening]].
- Las pruebas de esta pieza (`tests/diag_cases.py`, `tests/trace_cases.py`, y los casos de `slow`, `power`,
  `thermal`): [[tests-and-bench]].
