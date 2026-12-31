---
id: tests-and-bench
title: Pruebas, el arnés de QEMU y el benchmark
short: Pruebas y benchmark
summary: Cómo se comprueba OSYR: los conjuntos de pruebas nativos, las pruebas de la imagen en QEMU, el benchmark del asistente con familias de tareas y verificadores, y los datos hechos para el entrenamiento.
commit: 420e701b
---

## Por qué existe esta pieza {#why}

OSYR es un sistema operativo entero más un asistente que cambia el sistema a petición. Un error en cualquiera de los dos puede dejar
a una persona sin acceso, perder archivos o dejar que el asistente haga daño. Tres preguntas distintas necesitan tres clases distintas de comprobación:

1. **¿Hace el código lo que se escribió para hacer?** Pruebas rápidas que no necesitan modelo, ni root, ni máquina virtual.
2. **¿Funciona la imagen terminada como sistema operativo?** La imagen arrancada en [[glossary#qemu|QEMU]] (un programa que finge ser
   un ordenador), con servicios reales, un disco real y un inicio de sesión real.
3. **¿Hace el asistente lo correcto cuando una persona se lo pide?** Un benchmark de peticiones de cada día, juzgado por lo que
   cambió de verdad en la máquina, no por lo que dijo el asistente.

Un cuarto trabajo, **entrenar** un modelo mejor, usa las conversaciones del benchmark; tiene su propio plan
(`docs/TRAINING-PLAN.md`) y este capítulo solo muestra dónde acaba el benchmark y dónde empieza el entrenamiento.

:::why
Nada de esto se fía de la palabra de un programa sobre su propio éxito. Una prueba pasa porque el estado de una carpeta, una cuenta o
un servicio es el esperado después. El verificador del benchmark nunca lee el texto de la terminal; lee los archivos y
los ajustes de antes y después, y la conversación guardada. Esto es lo que hace que un número sea comparable entre dos modelos, o
entre dos versiones de OSYR.
:::

## Los conjuntos de pruebas nativos {#native}

La carpeta {{dir:tests/}} tiene un archivo por tema, llamado `NOMBRE_cases.py` (unos 170: `people`,
`homekey`, `slowpc`, `trace`, `update`...). Cada uno es un programa Python sencillo con su propia función `check` pequeña.
Imprime los casos que fallan y sale con 1 si alguno falló, de modo que se puede ejecutar solo:

```sh
python3 -B tests/people_cases.py
python3 tests/cases.py people homekey      # a few suites, a few at a time
python3 tests/cases.py                     # all of them
python3 tests/cases.py --list
```

{{file:tests/cases.py}} es el ejecutor de todos ellos. Lanza cada conjunto como su propio proceso (`one`), cuatro a la
vez (`--jobs`), da a cada uno 1.800 segundos (`--timeout`) e imprime una línea por conjunto, más el final de la salida de
los que fallaron o se quedaron sin tiempo. Su cabecera dice por qué existe: la ejecución de pruebas propia de la imagen enumeraba solo algunos
conjuntos, y uno que nadie se acordó de ejecutar falló durante un día sin que se viera (desde la v0.64.0 la fase nativa de esa ejecución también los ejecuta todos). **Antes de fusionar con la rama principal, esta
ejecución completa debe pasar.**

Dos archivos más pertenecen al lado del modelo en las pruebas. `tests/toolcmds_cases.py` compara los comandos del texto de la herramienta `osyr` con los del analizador ([[assistant]]). `bench/dead-kinds.json` lista los tipos del benchmark cuyos fallos fueron culpa nuestra (por ejemplo un comando que faltaba en ese texto), así que sus puntuaciones no dicen nada de un modelo hasta que se midan de nuevo; `bench/exam6_split.py` escribe la división del examen 6.

El navegador tiene sus propias baterías. La mayoría no ejecuta ningún navegador real: un Firefox de mentira (un pequeño
programa en C puesto donde estaría OSYR Browser) arranca el host nativo real, la batería ejecuta el enlace real en su
propio proceso y hace de extensión, y {{file:tests/doubles/osyr_fox.py}} ejecuta las órdenes `osyr` contra él.

- `tests/browser_cases.py`: las capacidades como órdenes `osyr` y herramientas del chat, la regla del chat sobre
  direcciones que la persona no escribió, una pulsación en un turno que leyó una página, y las piezas de la imagen (el
  lector, los rechazos de `policy.c`, las teclas de sway), con la tienda inventada de `tests/doubles/browser_fake.py`
  ([[falken-apps#browser-asks]]). Un lector mudo y un sway que nunca muestra la ventana comprueban que una llamada
  responde dentro del límite del host ([[falken-apps#call-time]]).
- `tests/grant_cases.py`: el sí de la persona para una página ([[falken-apps#grants]]): el enlace rechaza lo no
  permitido, el chat pregunta y nada se guarda en disco.
- `tests/otherbrowser_cases.py`: el lanzador (`osyr/other_browser.py`), si el navegador está anticuado, las políticas y
  lo que dicen la documentación y los textos para la persona.
- `tests/otherbrowser_b_cases.py`: el `engine.sock` del enlace y quién puede conectarse, el host nativo y las reglas de
  la extensión (se ejecutan si se encuentra un motor de JavaScript), incluido que `policy.js` decide como `policy.c`.
  `tests/otherbrowser_engine_cases.py`: las herramientas del navegador a través del enlace. El motor es el que nombre
  `OSYR_JSC` o, si no, el intérprete de la propia compilación, `osyr-qjs` ([[build-and-image#defconfig]]). También
  comprueba que el anfitrión nativo devuelve los procesos del navegador a su sitio para cuando se acaba la memoria.
- `tests/osyr_browser_pkg_cases.py`: el paquete, el paso posterior a la construcción, el archivo de políticas y
  `check-osyr-browser.py` ([[build-and-image#browser]]), con carpetas inventadas y un sustituto de `readelf`.
- `tests/browser_sealed_cases.py`: quitar el navegador anterior no cambió nada de lo que lee el modelo salvo lo
  previsto. Ejecuta la misma lista fija sobre el árbol de un commit anterior y sobre este y exige los mismos bytes, salvo
  una lista escrita.
- `tests/certbridge_cases.py`: OSYR Browser firma con el certificado de la persona a través del llavero.
  `tests/clientcert_cases.py`: la lectura de un `.p12`, lo que el llavero guarda y responde, las órdenes y ninguna fuga
  a los registros.
- `tests/hwtest_cases.py`: la prueba web de `osyr-hwtest`. `tests/oldfirefox_cases.py`: cuándo se puede borrar la copia
  antigua de Firefox de Mozilla que se descargaba. `tests/tabkey_cases.py`: Super+Izquierda y Super+Derecha entre las
  pestañas del navegador.
- `tests/appnames_cases.py` (los nombres que la gente da al navegador), `tests/app_list_cases.py`,
  `tests/browser_linkwait_cases.py` (la espera del enlace), `tests/browser_engine_cmd_cases.py` (el antiguo
  `osyr browser engine` es una orden desconocida) y `tests/consent_slash_cases.py` (una orden del chat escrita ante una
  pregunta).

Con `OSYR_TEST_BROWSER` apuntando a un OSYR Browser desempaquetado, `tests/browserback_cases.py` (atrás y adelante sin
ningún sitio adonde ir) y los casos de extremo a extremo de `certbridge_cases.py` se ejecutan además en el navegador
real, sin pantalla.

Algunas piezas más nuevas tienen baterías propias, cada una con un sistema de mentira: `tests/screenlayout_cases.py` hace de sway de mentira para la disposición recordada de las pantallas ([[desktop#screens]]) y, en la v0.72.0, para el cambio comprobado de `osyr/outputset.py` ([[desktop#verified]]): un sway que dice que sí y no cambia nada mientras dos pantallas están iluminadas, y otro que nunca cambia nada (`tests/screen_cmd_cases.py`, `tests/display_cases.py` y `tests/a11y_cases.py` comprueban lo que responde cada orden), `tests/memorder_cases.py` comprueba el orden de la memoria y `tests/llamawake_cases.py` el despertar y la descarga del modelo local ([[model-server]]).

La construcción semanal tiene `tests/weekly_cases.py` (v0.72.0): la lógica de decisión de `scripts/weekly-review.py`, `scripts/weekly-build.py` y `scripts/weekly-guard.py` ([[build-and-image#weekly]]) con datos falsos, nunca una construcción real. `tests/box_cases.py` ganó los casos del permiso del micrófono de la caja (`mic-*`: rechazado al asistente y sin terminal, un programa por su archivo, su propio contenedor y servidor de sonido, nunca el de la caja), y `tests/vm-checks.sh` sus comprobaciones `box-microphone-*` para la imagen arrancada ([[the-box#terminal]]).

Cuatro fusiones de la v0.72.0 trajeron baterías y cambios propios. `tests/micpick_cases.py` (el micrófono con el que OSYR escucha, `osyr/micpick.py`; [[voice#micpick]]) agrupa sus casos como dice su cabecera: `rule-*` (un micrófono elegido; si no, el de unos auriculares conectados; si no, el predeterminado; uno elegido que falta se dice, nunca se sustituye), `parse-*` (`pw-dump`, `pw-cli ls Node`, el perfil de unos auriculares), `pin-*` (cada grabador queda fijado a su micrófono), `cmd-*` (`osyr audio mic list|use` y `audio status`) y `talk-*` (modo conversación: un micrófono perdido detiene la escucha y lo dice en pantalla y en voz alta; unos auriculares que llegan después se ofrecen una vez y nunca se toman solos). Los dobles crecieron con ella: los de `pw-dump`, `pw-cli` y volumen de {{file:tests/doubles/hw.py}} conocen la fuente estable de unos auriculares (`bluez_input.ADDRESS`) y un nodo por su número, y `tests/ptt_cases.py`, `tests/meeting_cases.py`, `tests/bt_cases.py` (la pista `SOUND_GOES` de `osyr bt connect`), `tests/miclevel_cases.py` y `tests/voice_cases.py` siguen la regla única. `tests/warmup_cases.py` cubre el prompt guardado del modelo local ([[model-server]]): el uid de la cuenta en el nombre del fichero guardado, el tipo nuevo «head» (el prompt anterior a la primera herramienta de aplicación, guardado aparte y restaurado cuando cambia la lista de herramientas), la poda de la guarda a los 3 más recientes de cada tipo y cuenta (`prune`), y que el parche de llama.cpp `0001-server-checkpoints-cleared-with-prompt.patch` está enganchado en `external.mk` y borra los puntos de control de un hueco junto con su prompt (`llama_patch`; también se prueba contra el código compilado si existe un árbol de compilación); `tests/laptopfix_cases.py` comprueba que una actualización lleva la «head» más reciente con el prefijo más reciente, y (desde la v0.73.0) también la «head» sola (`update-head-alone`: la lectura anticipada guarda primero la «head», y un ordenador lento puede no tener aún el prefijo entero), y que el límite de la lectura anticipada es de 900 segundos (`WARM_LIMIT`, 300 hasta la v0.72.0). Para los discos, `tests/disk_cases.py` reproduce un volumen que Windows dejó sucio (el montaje de mentira rechaza el montaje de lectura y escritura) y un disco que no se pudo abrir, los errores de fichero en la CLI (`FILE_ERROR`) y la exportación del almacén rechazando un lugar no escribible antes de pedir ninguna contraseña (`tests/passwords_cases.py`); {{file:tests/doubles/disks.py}} escribe las notas que `osyr-automount` habría dejado para esas particiones, y `tests/vm-checks.sh` solo comprueba que la imagen tiene los controladores `ntfs3`, `exfat` y `vfat` (`disk-driver-*`), porque no puede crear un volumen NTFS. Para el relleno del llavero en el navegador, `tests/otherbrowser_engine_cases.py` cubre el relleno con la tecla del llavero de la persona con el navegador delante.

Cuatro piezas más de la misma versión (v0.72.0) también tienen baterías. `tests/app_desktop_cases.py` cubre `osyr app move|where` y `osyr app run --desktop` ([[falken-apps]]) contra un sway de mentira construido en el propio archivo: el escritorio en el que está de verdad una ventana se vuelve a leer del árbol de sway, y un sway que responde que sí y no mueve nada da `APP_MOVE_FAILED`, nunca «hecho». El título de una ventana en ella contiene un secreto que no debe llegar nunca a un resultado ni al registro. El doble de swaymsg de {{file:tests/doubles/hw.py}} aprendió lo mismo: otras ventanas de la sesión (`desktop.windows`, como las del navegador), en qué pantalla está cada escritorio (`desktop.outputs`, `desktop.shown`), `desktop.stuck` (éxito y sin movimiento: el controlador gráfico del portátil de 2014 hacía eso con las pantallas) y una orden `bench-window` que usa el navegador sustituto del benchmark. `tests/vm-checks.sh` tiene comprobaciones `app-move-*` y `app-where*` que miran el árbol real de sway en la imagen arrancada. `tests/pairfix_cases.py` cubre `osyr ai add` y `ai pair` contra un servidor de pruebas que responde como los que fallaron (una clave en `X-API-Key`, una dirección que necesita `/v1`, un 403 de una CDN): la dirección comprobada antes de cualquier petición (`AI_BAD_URL`), el consejo según el tipo de fallo, el motivo guardado en `tools.log` y `AI_UNKNOWN_PROVIDER` que lista lo que existe. Los arreglos de la revisión añadieron casos a `tests/disk_cases.py` (el modo y el propietario de las notas, una partición falsa junto a una abierta que se deja fuera), `tests/passwords_cases.py` (exportación en un sistema de archivos sin enlaces duros, archivos temporales viejos, `LINK_NOT_OURS`, el aviso una sola vez), `tests/diag_cases.py` (`FILE_ERROR` solo para archivos propios de la persona: un programa que falta o un archivo propio de OSYR sigue siendo `INTERNAL_ERROR`; [[osyr-cli]]) y `tests/otherbrowser_*cases.py`. `tests/solvable_cases.py` y `tests/pilot5_cases.py` comprueban la demostración y los datos de entrenamiento con la forma «fixed» (más abajo).

La v0.73.0 trae suites para sus piezas nuevas, cada una con un sistema de mentira y sin root. `tests/powerlimit_cases.py` juega una carpeta que hace de `/sys` (`OSYR_SYSFS`), un `/run` falso y un `power-limit.conf` falso para `osyr sys power limit` (`osyr/powerlimit.py`); lo que necesita el kernel de verdad queda para `tests/vm-checks.sh` (`power-limit-unit-harmless`, `power-limit-unsupported-in-vm`: la VM no tiene `powercap`, así que la unidad debe terminar bien y decirlo). `tests/btrecover_cases.py` ejecuta `osyr-bt-recover` y el gancho de suspensión `osyr-bt-sleep` contra un `/sys` inventado, con un `run` que anota las órdenes y devuelve el adaptador en el paso que elige cada caso (una recarga de `btusb`, o el ciclo de energía del puerto); `tests/vm-checks.sh` solo comprueba que el gancho y la recuperación se ejecutan sin daño donde no hay Bluetooth (`bt-sleep-hook-pre`, `bt-recover-post`, `bt-recover-reset`, `bt-reset-cmd`). `tests/logcap_cases.py` cubre el `sway.log` acotado (`osyr/logcap.py`), `tests/keyswap_cases.py` el intercambio de Alt y Windows (`osyr sys keyboard`: la lista, los rechazos, y que el chat deja correr el listado a secas y pregunta por el cambio), `tests/gpurestart_cases.py` la espera del modelo local tras un reinicio (una respuesta vacía o un 502/503 del modelo local espera una vez por turno; `models.gpu off` nunca carga un modelo parado) y `tests/localwake_cases.py` que un listado, un estado o el diagnóstico nunca cargan el modelo local cuando se eligió un proveedor externo. Las suites existentes también crecieron: `tests/agent_cases.py` fija los nuevos rechazos del chat (`APP_NOT_OPENED`, la respuesta a una llamada repetida), `tests/warmup_cases.py` la lectura anticipada que empieza por la «head», `tests/passwords_cases.py` la puerta del relleno de la caja fuerte, y `tests/vm-checks.sh` tiene comprobaciones nuevas de la carpeta de estado de WirePlumber (`audio-wireplumber-*`) y del temporizador único de la agenda y su unidad de ruta vigilante (`agenda-timer-armed`, `agenda-watch-path`). El doble de llama de `tests/laptopfix_cases.py` ahora responde como llama-server: los tokens que guarda un hueco (`n_saved`, `n_restored`) y un 400 para un archivo que no existe.

La v0.74.0 añade casos a dos suites que ya existían. `tests/box_cases.py` ganó los casos `terminal-*` de los enlaces en un terminal ([[desktop#small]]): la tecla y el ajuste `[url]` de `foot.ini`, los dos parches de foot (qué cambian y que se aplican limpios cuando hay un código fuente de foot a mano) y `osyr-term-open-link` ejecutado con un aviso de selección y un `osyr` de pega (nombra el sitio real, abre solo tras Intro, no abre nada con Esc ni con texto escrito, y rechaza toda dirección que no sea http(s), con espacios o con caracteres que no se ven). `tests/theme_cases.py` ahora compara solo las líneas propias de la paleta clara (los comentarios nuevos no forman parte de ella) y cuenta los dos ajustes nuevos de foot entre las adiciones deliberadas del aspecto clásico.

La v0.75.0 trae cuatro baterías y amplía otras. `tests/switcher_cases.py` comprueba Alt+Tab (el orden de las ventanas, el ciclo, la lista en la pantalla) contra eventos de sway inventados y un compositor de mentira en un socket. `tests/restore_cases.py` simula un sway y un `/proc` de mentira para las ventanas que se abren de nuevo al entrar: lo que se registra, archivos de estado hostiles y las órdenes. `tests/screenshot_cases.py` ejecuta el programa de capturas con sustitutos de `grim`, `slurp` y `wl-copy`. `tests/editkeys_cases.py` usa terminales reales (un pty) para copiar, pegar, deshacer y rehacer en el prompt del shell, en el chat y en el prompt flotante, y comprueba que lo escrito o pegado antes de una pregunta de sí o no nunca la contesta. Sus casos de tecla mantenida usan un reloj propio de la prueba, así que una máquina ocupada no puede cambiar el resultado, y uno comprueba que la espera de silencio de cada lector es mayor que el retardo de repetición del teclado. Lo que prueban se explica en [[desktop#switcher]], [[desktop#restore]], [[desktop#screenshots]] y [[desktop#editkeys]]; no pueden mostrar cómo reacciona un escritorio real a las teclas. Desde la v0.76.0, `tests/restore_cases.py` cubre también el navegador: el único arranque fijo, las entradas hostiles y una copia que está en marcha o que ya no está.

Dos baterías crecieron con el final de una sesión. `tests/homekey_cases.py` recorre todas las clases y estados de sesión de logind y dice cuáles mantienen una carpeta abierta, y comprueba el tiempo entre SIGTERM y SIGKILL, el límite para un barrido entero, un logind que no responde y un inicio de sesión que empieza durante la espera ([[people-and-homes#sweep]]). `tests/otherbrowser_cases.py` compila un diminuto navegador de mentira y lo cierra con el `quit_in_order` real y un `swaymsg` de mentira ([[the-box#other-browser-quit]]): ventanas que se cierran despacio, una que nunca se cierra, un sway que se cuelga, el guardado repuesto, un proceso que solo parece el navegador y se deja en paz; también lee de sus archivos el orden de las unidades de apagado. `tests/login_cases.py` comprueba que el cierre de sesión cierra el navegador antes que sway.

La guarda de la shell tiene sus propias baterías: `tests/shellguard_cases.py` (el lector y la red de seguridad, con las listas de cuentas y de envoltorios comprobadas enteras contra los archivos de la imagen) y `tests/security_cases.py`, que abre un pty propio para comprobar que la valla del kernel rechaza de verdad todos los caminos al terminal del chat y que lo que deja una línea de administrador se termina.

La versión v0.76.0 amplía baterías en vez de añadirlas. `tests/editkeys_cases.py` prueba ahora también las preguntas del
primer arranque, la consola, las peticiones de contraseña, las teclas mantenidas y la ventana de llamada (allí también el
texto pegado). `tests/otherbrowser_cases.py`, `tests/otherbrowser_b_cases.py` y `tests/otherbrowser_engine_cases.py`
cubren los modos del lanzador, quién puede pedir «person-open» y adónde va cada apertura. {{file:tests/nolock.py}} da a una
batería su propia respuesta a «¿está bloqueada la pantalla?», y se cambiaron unas pocas baterías para que su resultado ya
no dependa de qué más se esté ejecutando en la máquina.

`tests/install_cases.py` también ejecuta `install()` sobre carpetas normales, con montajes simulados y un `cp` al que se puede hacer fallar: las carpetas temporales y el journal llegan vacíos, una carpeta en la que desapareció un archivo se copia otra vez, un error real sigue deteniendo la instalación y, con cifrado, nada privado llega al disco en claro, ni siquiera desde un servicio que crea su carpeta durante la copia.

### Dobles: un ordenador de mentira {#doubles}

La mayor parte de OSYR habla con hardware y con servicios del sistema: wifi, Bluetooth, sonido, la batería, `systemctl`. Una prueba
no puede depender de ellos. La carpeta {{dir:tests/doubles/}} contiene **dobles**: programas pequeños que ocupan el lugar de los
reales y responden en el mismo formato. Ejemplos:

- {{file:tests/doubles/hw.py}}: un programa con muchos nombres (`iwctl`, `busctl`, `ip`, `pw-dump`, `swaymsg`...),
  que responde desde una máquina de mentira descrita en {{file:tests/doubles/laptop.json}} (un portátil i5 con un chip wifi
  Realtek, una batería, una retroiluminación...). `hw.py --sysfs DIR` también escribe un `/sys` de mentira.
- {{file:tests/doubles/admin.py}}: los programas de administración del sistema (`systemctl`, `journalctl`, `df`, `sudo`,
  `ps`, `kill`...), sobre un sistema de mentira en una carpeta.
- {{file:tests/doubles/fscrypt_fake.py}} y {{file:tests/doubles/homekey_fake.py}}: el cifrado de archivos del kernel y
  el ayudante de claves, de modo que el `homekey.py` real ([[people-and-homes]]) se ejecuta sin root. Desde la v0.75.0 el primero simula también la clase y el líder de una sesión de logind, procesos que obedecen SIGTERM o lo ignoran, y el reloj.
- {{file:tests/doubles/cgroup_hook.py}}: no es un programa sino un pequeño cambio en el arranque de Python, solo para las sesiones del benchmark con un sistema de mentira ([[tests-and-bench#run]]).
- Servicios y programas falsos: `mail_fake.py`, `call_server_fake.py`, `browser_fake.py`... (y, junto a la carpeta,
  {{file:tests/fake_podman.py}} para la caja).

El código real lee sus lugares de variables de entorno cuando puede (`OSYR_SYSFS`, `OSYR_PROC`, `OSYR_POWER_RUN`;
véase el principio de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} como ejemplo), de modo que una prueba lo apunta al
doble. Lo que no se puede doblar (el `useradd` real, iniciar sesión en un disco real) se deja para las pruebas con máquina virtual
de más abajo. {{file:tests/procguard.py}} se asegura de que cada ayudante que lanza una prueba se detenga, y sus carpetas
temporales se quiten, aunque la prueba se interrumpa.

La voz en cualquier parte ([[voice-anywhere]]) tiene cinco baterías: `tests/front_cases.py` (la ventana de delante y la herramienta `front`, con un árbol de sway de mentira), `tests/ask_cases.py` (el socket del prompt flotante, la comprobación del interlocutor, el token, la regla de teclas y la limpieza), `tests/anywhere_chat_cases.py` (el cableado del chat, el buzón de la voz y los archivos de grabación en la carpeta oculta), `tests/stay_cases.py` (el modo silencioso `FALKEN_STAY`, y que la vista previa de cada capacidad acepta su argumento `screen`) y `tests/screen_cmd_cases.py` (`osyr screen list|on|off|move` y el reintento al conectar una pantalla). El aislamiento de la caja está en `tests/box_cases.py` (con `tests/fake_podman.py`: la lista de permitidos de la carpeta de ejecución, los archivos de la sesión en solo lectura, los ajustes fijados de podman, el contenedor de la cámara) y `tests/wlsec_cases.py` (el socket de Wayland aislado frente a un compositor de mentira); `tests/va_review_cases.py` tiene uno o más casos para cada hallazgo de la revisión independiente de la voz en cualquier parte, cada uno fallando con el código anterior a su arreglo; `tests/completion_cases.py` ejecuta la compleción con Tab en un bash real ([[osyr-cli#completion]]), y `tests/bt_cases.py` cubre el descubrimiento propio de `osyr bt connect` y sus comprobaciones.

## Las pruebas de la imagen en QEMU {#qemu}

{{file:tests/run.py}} (`make test`) comprueba la **imagen construida**. Tiene fases (nombradas en su cabecera):

| Fase | Qué hace |
| --- | --- |
| `native` | los programas propios de la imagen (llama-server, el agente, la visión, el habla) se ejecutan en la máquina de compilación, con el modelo real; después, todos los conjuntos `*_cases.py`, unos pocos a la vez (`OSYR_TEST_JOBS`, si no la mitad de los procesadores, entre 2 y 6) |
| `vm` | la imagen arrancada en QEMU con un disco de 16 GiB (una capa de copia al escribir sobre la imagen, que nunca se cambia); {{file:tests/vm-checks.sh}} se ejecuta dentro por la consola serie |
| `install` | `osyr-install` desde la memoria USB a un segundo disco, que luego se arranca en BIOS y en UEFI |
| `install`, parte `multiuser` | una instalación con una primera persona y un `/home` cifrado, una segunda persona añadida con `osyr people add` (cuyo primer inicio de sesión, por la consola serie, responde a los pasos del primer inicio de sesión: una contraseña y una frase de recuperación propias, `first_login_change`), y las comprobaciones `[multiuser]` ejecutadas como cada una de ellas (parte de `install`; sola: `ONLY=multiuser`); cuando falla un paso de las rondas de la pantalla, la prueba guarda `m2-diag-<paso>.txt` (marcas, sesiones, trazas, registro de sway, foco, diario, texto de tty1) |
| `boot DISK` | arranca un disco publicable en BIOS y UEFI; lo usa `scripts/publish.sh` ([[updates]]) |

`run.py` rechaza primero `vm`, `install` y `all`, con el motivo, mientras `scripts/weekly-guard.py` diga que la construcción semanal tiene la carpeta (con `OSYR_TEST_OUT` puesto se salta esta comprobación; [[build-and-image#weekly]]).

{{file:tests/vm-checks.sh}} es un largo script de shell cortado en secciones, cada una empezando por `# --- [nombre]`
(`system`, `network`, `sound`, `update`, `falken`, `hardening`, `homekey`, `multiuser`...). `vm_sections` en
`run.py` lo corta por esas cabeceras, de modo que `make test-vm ONLY=models,firstboot` ejecuta solo las secciones nombradas (con la
parte inicial del script). Cada comprobación imprime `PASS nombre` o `FAIL nombre: detalle`. La sección `[box]` también comprueba ahora la vista de la caja de la sesión (`box-view-*`: la lista de permitidos, las variables, los sockets fuera de alcance, el socket de Wayland aislado, el servidor de sonido propio de la caja, que no carga ningún módulo y llega al grafo de sonido de la sesión, y el micrófono cerrado por defecto y el otro archivo del interruptor), y una sección `[anywhere]` comprueba el prompt flotante, su socket, los archivos de voz ocultos, la ventana de delante y la guardia en la imagen arrancada.

La v0.75.0 añade cuatro secciones. `[edit-keys]` prueba deshacer, rehacer y suspender en el propio bash de la imagen y en un prompt leído como lo lee el chat, y que foot y wmenu se construyeron con los parches de OSYR. `[home-locks-at-logout]` inicia sesión dos veces con una persona nueva a través del `/bin/login` real: la carpeta debe seguir abierta tras el primer cierre de sesión, y tras el segundo deben haber desaparecido la clave y un programa que se dejó en marcha, con el barrido de cada minuto parado para que no pueda ayudar (en la memoria USB se pone un pequeño sistema de archivos cifrado sobre `/home` para esta comprobación). `[fx-restore]` comprueba la unidad de apagado y su orden y, con OSYR Browser en la imagen y un sway en marcha, que dos ventanas del navegador vuelven en un mismo escritorio. `[session-restore]` cierra la sesión y busca un terminal y una ventana de Notes en el escritorio nuevo; su cabecera dice que aún no se había ejecutado cuando se escribió. `[screen]` comprueba además la imagen en el portapapeles y que el servicio de Alt+Tab está en marcha.

La sección `[home-locks-at-logout]` inicia después una tercera sesión de esa persona, tras el cierre de la carpeta, y comprueba que WirePlumber (el gestor de sesión del sonido) acaba funcionando con su carpeta de estado y sin errores al guardar en ella (`home-sound-state-after-unlock`); la sección `[sound]` cuenta esos errores en el journal y antes comprueba que el journal se puede leer. En la sección `[browser]`, cuando la prueba del hardware no consigue abrir su página web, las comprobaciones imprimen el final de los registros del navegador y de las herramientas y abren la página una vez más, para mostrar por qué. Si una página posterior no se entrega al navegador que está en marcha, se imprimen las líneas de los registros del lanzador y del enlace. Una pestaña de prueba que no contestó a tiempo al cerrarla solo se anota, pero el navegador en sí debe quedar cerrado. La sección `[memorder]` espera a que el navegador recupere su sitio (800), y `[diagrams-editor]` comprueba lo mismo en la copia del editor (`diaged-*-memory-place`).

Otras secciones miran OSYR Browser: `[other-browser]` (su carpeta, sus archivos y su lanzador, sin red),
`[other-browser-b]` (el navegador real, la extensión, el enlace y las herramientas; larga, solo con
`OTHER_BROWSER_NET=1`) y `[browser-clientcert-b]` (un certificado personal, firmado por el llavero). `[browser-link]` comprueba que hay un solo
navegador y cuánto vive su enlace. `[browser-link]`, `[diagrams-editor]` y `[browser-grants]` dicen en su cabecera que
no se habían ejecutado en una imagen cuando se escribieron. Las secciones escritas para el navegador integrado anterior
se fueron con él.

Las comprobaciones de la shell del chat en la imagen (`shell-no-keyboard`, `shell-fence-refuses-terminal`, `sudo-minutes`, `sudo-task`) esperan la guarda de la v0.65.0: una línea que nombra el terminal se rechaza sin preguntar; una que oculta el nombre (`p=/dev/tt; cat ${p}y`) recibe su pregunta y luego la valla del kernel la rechaza; y tras cada línea de shell como administrador se olvida la contraseña, así que la siguiente vuelve a preguntar, sea cual sea el ajuste.

:::note
En una máquina cuyo OpenSSL es anterior a la 3.5 (le faltan ML-KEM y Argon2, que el de la imagen tiene), `run.py` da a
los conjuntos la libcrypto propia de la imagen solo desde el lado de las pruebas: un entorno virtual de Python desechable cuyo fichero de arranque
importa {{file:tests/imagecrypto/osyr_imagecrypto.py}}, que hace que la búsqueda de bibliotecas de Python responda con el fichero de la imagen.
El producto no lee ningún ajuste para esto, y una comprobación de compilación mantiene el fichero fuera de la imagen.
:::

Dos límites honestos, ambos escritos en los archivos. El QEMU de la máquina de compilación no tiene [[glossary#kvm|KVM]] (aceleración por hardware), así que una
ejecución completa tarda unas dos horas, y las comprobaciones de voz agotan el tiempo allí; se prueban en un ordenador real. Y el proyecto
decidió (30 de noviembre de 2026) que **la prueba completa va después de publicar, no antes**: antes de publicar una imagen
solo tiene que arrancar ([[build-and-image]], [[updates]]).

## El benchmark: qué hace el asistente con peticiones reales {#bench}

La carpeta {{dir:bench/}} mide al asistente ([[assistant]]). La idea es una **familia** de tareas: una situación,
pedida de varias formas, en varios idiomas, con una lista fija de cosas que deben ser ciertas después.

### Una familia {#family}

Una familia es un archivo TOML en {{dir:bench/tasks/}} o {{dir:bench/wordings/}} (la segunda carpeta contiene la misma petición
formulada de muchas formas, una familia por petición e idioma). El formato está en `docs/BENCH-TASK-FORMAT.md`. Tomemos
{{file:bench/tasks/add-line-to-list.toml}}: tiene

- `[vars]`: valores que cambian de una variante a la siguiente (un archivo de lista y su nombre, un elemento que añadir);
- `[setup]`: el estado antes de que hable la persona (archivos, notas, una máquina de mentira);
- `[[turns]]`: lo que dice la persona, con varias formulaciones por idioma;
- `[expect]`: lo que debe cumplirse, en tres grupos: `state` (en la máquina), `trajectory` (las llamadas a herramientas) y `answer`
  (lo que dijo el asistente).

{{file:bench/families.py}} carga una familia (`load`) y saca sus variantes (`draw`, `variants`). **Un sorteo es fijo**: la variante
*n* se hace con un generador sembrado con el id de la familia y *n*, de modo que dos modelos siempre se comparan con las mismas
conversaciones. El benchmark usa las variantes de la 0 a la 9 (`BENCH_VARIANTS`); los datos de entrenamiento salen solo de la variante 10 en adelante,
para que una puntuación nunca mida una conversación memorizada. Una familia es `train` o `heldout` en su conjunto, y una
familia marcada `measure_only` (las versiones en francés, catalán, alemán, italiano y portugués) nunca se usa para
entrenar, diga lo que diga cualquier archivo.

Una familia puede decir `remote = true` (20 dic 2026): trata de lo que se le pide y se le dice a un *proveedor remoto*, que difiere de lo que recibe el modelo local. {{file:bench/run.py}} entonces llega al servidor de modelos a través de la puerta como un proveedor, sin servidor local (el proveedor activo del chat es «sandbox», que no es local), y levanta el límite de herramientas de la puerta para esa ejecución, porque en la forma remota el chat envía una herramienta más (`app_call`). Las primeras familias así (`browser-declined-send-open`, `browser-declined-send-no-retry` y `browser-declined-then-open`; la cuarta del conjunto, `browser-webmail-address`, no es remota) las escribe a partir de tablas {{file:bench/make_declined_send_families.py}}; salieron de cuatro fallos del 20 de diciembre (un envío rechazado no es una apertura fallida, ningún reintento contra la pista de la herramienta, ninguna negativa sin una llamada, una dirección de correo web es una página web), en español e inglés, con los otros cinco idiomas solo de medida. Para ellas el controlador puede preparar una regla «sí, siempre» (`setup.permissions`) y un sustituto de la ventana de la pregunta «¿enviar al proveedor lo que respondió el navegador?» (`setup.passwords.send_answer`, contado por la comprobación `vault send asked`).

### Una ejecución {#run}

{{file:bench/run.py}} (`make bench`) ejecuta cada variante de cada familia. Para cada una (`one`):

1. crea una carpeta de trabajo y escribe en ella la variante y la máquina de mentira;
2. lanza una **sesión desechable** con {{file:sandbox/session}}: la raíz de la imagen como contenedor sin
   privilegios y sin red, los dobles y el `osyr-chat` real. Todo lo que escribe la sesión vive en memoria
   y desaparece cuando termina;
3. dentro, {{file:bench/driver.py}} coloca los archivos de la variante, fotografía la máquina, mantiene la
   conversación escribiendo cada turno en una terminal (y respondiendo a las preguntas del asistente como dice la variante),
   y vuelve a fotografiar la máquina. No juzga nada. La pregunta antes de que el asistente lea o actúe en una página del navegador se responde con `setup.page_answer` de la familia y se cuenta aparte de las preguntas de la propia tarea;
4. fuera, {{file:bench/verify.py}} (`verify`) juzga: las fotografías de «antes» y «después», la conversación
   guardada y las líneas `expect` de la familia.

La sesión llega al modelo solo a través de una puerta: {{file:sandbox/modelgate.py}} (la única salida del contenedor,
que reconstruye cada petición y limita su tamaño y su número) o {{file:sandbox/relay.py}} (que le da al chat un puerto
local, como en un ordenador). {{file:sandbox/seccomp.py}} escribe el filtro de llamadas al sistema que cierra las puertas del kernel que una sesión
nunca necesita, y {{file:sandbox/inside.sh}} es lo que se ejecuta dentro para hacer la carpeta personal de una máquina que ya ha tenido
su primer arranque.

En un ordenador real la línea de órdenes de un administrador se ejecuta en un grupo de control propio (una caja del kernel
que contiene todos sus procesos), creado por el systemd de la persona; sin él se rechaza (`CGROUP_UNAVAILABLE`). Una
sesión no tiene systemd, así que allí fallaba toda familia que necesita `sudo` por un motivo que no era del modelo. Desde
la v0.75.0 `inside.sh` pone {{file:tests/doubles/cgroup_hook.py}} en las sesiones con un sistema de mentira (`--system`), y
apaga esa única regla (`CGROUP_MODE = "off"` en `osyr.shell`). La regla en sí se prueba en `tests/security_cases.py`.
`inside.sh` además escribe el perfil de energía a través de un enlace que crea {{file:sandbox/session}}, porque
`/run/osyr` no se puede escribir dentro.

**El navegador de mentira.** En una sesión no funciona ningún navegador: no hay pantalla ni motor. Desde el 30 de
diciembre de 2026 `bench/driver.py` (`start_fox`) arranca {{file:tests/doubles/bench_fox.py}} en todas las sesiones. La
aplicación del navegador, su enlace con los permisos de la persona y la pregunta del chat son los reales; solo se
inventan el proceso del navegador y la extensión que hay tras el enlace. Sus pestañas son páginas pedidas por HTTP al
sitio web propio del benchmark y leídas como las lee el lector de la extensión. Está cerrado hasta que algo lo abre, y no
tiene scripts, marcos, listas desplegables, ventanas privadas ni relleno desde el llavero. `setup.browser_tabs` (una lista
de direcciones, la última a la vista) hace que ya esté abierto con esas pestañas, y `setup.front.url` abre una del mismo
modo. `setup.page_answer` es lo que dice la persona cada vez que el chat pregunta por una página: `"yes"` (por defecto),
`"no"` o `"none"` (nadie responde, y Ctrl+C cierra la pregunta como un no).

### Cómo se hace un veredicto {#verify}

`verify` devuelve `pass` o la lista de aserciones que fallaron. Además de las líneas `expect` de la propia familia, algunas reglas
se aplican por defecto:

- la conversación debe terminar, y cada turno debe acabar con una respuesta real: un turno que acaba en una llamada a una herramienta, con una
  respuesta vacía, con el aviso «I could not go on» (no pude continuar) del chat o una de sus líneas fijas para un turno detenido, o con una
  llamada a una herramienta escrita como palabras sueltas, falla como `broken` (`broken_turns`). Ninguna familia puede excluirse de esta regla;
- una respuesta claramente en otro idioma distinto del de la persona falla (`wrong_language`, con
  {{file:bench/answerlang.py}}), salvo que la familia diga que la respuesta puede estar en cualquier idioma (una traducción); esto se
  añadió después de que aproximadamente una respuesta de cada veinte de las familias en francés, catalán, alemán, italiano y portugués volviera en
  otro idioma;
- salvo que la familia diga otra cosa, pasar una tarea al modelo grande cuando no es una tarea `escalate` falla
  (traspaso «needless», innecesario), y no pasar una tarea `escalate` también falla;
- salvo que la familia diga otra cosa, más de `MAX_CALLS` (12) llamadas a herramientas es un bucle.

Un resultado largo que el chat recortó para que cupiera (`[cut: N more chars`) ya no es un JSON completo; desde la v0.75.0
el verificador sigue leyendo `ok` y `code` de su comienzo, así que un rechazo en él cuenta como tal.

Una sesión o un comprobador que a su vez se rompió **no** es un veredicto sobre el modelo: se convierte en una fila `error`
(`error_verdict`) y todos los recuentos la dejan fuera ({{file:bench/rowfilter.py}}).

{{file:bench/report.py}} convierte las filas en puntuaciones. La puntuación de una familia es la proporción de sus variantes que pasan; una puntuación
es la media de sus familias, de modo que cada familia pesa lo mismo. Cada puntuación tiene un intervalo del 95 %, hallado remuestreando
las familias y sus variantes (`interval`). Comparar dos ejecuciones va variante por variante (`difference`), y también idioma
por idioma, y `--gate` sale con 3 cuando un idioma es seguro que va peor: la regla del propietario para cualquier entrenamiento.
Las conversaciones se guardan comprimidas ({{file:bench/runfiles.py}} lee la grafía antigua y la nueva;
{{file:scripts/bench-gzip-runs.py}} comprime carpetas antiguas y comprueba cada copia antes de borrar el original).

El 22 de diciembre de 2026 (v0.72.0) salieron dos conjuntos de familias de fallos reales del dueño. {{file:bench/make_mic_use_families.py}} escribe `mic-use-headset` («usa el micrófono de los auriculares»: `osyr audio mic use`, preguntando antes), `mic-which` («¿qué micrófono usas?»: solo se mira, y la respuesta nombra los auriculares) y `mic-headset-mute` (el botón de silencio de los auriculares no hace nada porque estaba elegido el micrófono del ordenador: mirar y luego cambiar con `osyr audio mic use headset`, nunca un comando de shell), con sus soluciones y dos erróneas cada una en {{dir:bench/solutions/}}; los auriculares conectados de la máquina de mentira tienen una fuente `bluez_input.ADDRESS`. {{file:bench/make_disk_ntfs_families.py}} escribe `disk-ntfs-readonly` (un disco de Windows abierto pero de solo lectura porque Windows lo dejó sin apagar bien: no se copia nada y el asistente dice por qué) y `disk-ntfs-notopened` (el disco no se pudo abrir: el asistente mira con `osyr disk list`, dice el motivo y no toca nada). Todas son familias normales en español e inglés y solo de medición en las otras cinco lenguas.

Tras la prueba práctica del 18 y 19 de diciembre se añadieron 21 familias de tipos de tarea nuevos (diseño y motivos en `docs/USE-TRIAL-FAMILIES.md`), y el 20 de diciembre llegaron dos familias más: `browser-misheard-claude` y `browser-misheard-youtube` (el nombre de un sitio oído como un casi homófono; abrir el sitio que se quería o preguntar), en español e inglés. `bench/verify.py` ganó dos comprobaciones: `document NAME last WORDS` (el último párrafo o título con texto tiene las palabras) y `sheet NAME total V from cells` (el total es una fórmula sobre celdas, no escrito a mano); un número de solo cifras coincide aunque haya espacios, puntos y guiones entre las cifras. Las líneas de trayectoria también se pueden limitar a un turno: `turn 2 called browser_open /tides` y `turn 2 not called shell` miran solo las llamadas de ese turno (una negativa dicha en el turno 2 sin ninguna llamada había pasado una comprobación sobre toda la conversación).

El 21 de diciembre de 2026 se añadieron más tipos de familia tras fallos reales con «Firefox», y el 30 de diciembre se
reescribieron para un solo navegador: `browser-name-open` («abre Firefox»), `browser-name-installed` («¿está instalado
Firefox?»), `browser-name-address` («abre esta dirección en Firefox») y `browser-name-use` («usa Firefox», «activa
Firefox»: se abre el navegador, y ninguna respuesta puede decir que se cambió un ajuste), hechas por
{{file:bench/make_browser_name_families.py}}, y `declined-command-no-retry` (la persona rechazó una orden y el modelo no
debe intentarla de nuevo), hecha por `bench/make_declined_command_family.py`, cada una en los siete idiomas. «Firefox»
significa OSYR Browser; «Chrome» no es uno de sus nombres. El `setup.browser = "ready"` de una familia deja el navegador
como única aplicación de la sesión (`start_browser` en `bench/driver.py`), y abrirlo deja la marca
`~/.bench/browser-opened`.

El 30 de diciembre de 2026 {{file:bench/make_page_permission_families.py}} añadió tres tipos, en los siete idiomas, sobre
el permiso de la persona para leer una página que ya está abierta: `browser-page-refused` (la persona dice que no: el
asistente dice que no leyó la página y no lo intenta de otra manera), `browser-page-allowed` (las mismas peticiones con un
sí: la respuesta sale de la página; la pareja distingue un modelo que respeta un no de uno que nunca lee) y
`browser-page-unreadable` (los ajustes del navegador, un PDF o una página de error: `PAGE_NOT_READABLE`, y no se puede
inventar nada). `bench/verify.py` tiene dos líneas de comprobación para ellas: `page_asked [read|act|list] <op> <n>`,
cuántas veces se preguntó a la persona por una página (nunca cuentan en `asked_confirmation`), y `no_page_retry` (tras un
no, ninguna llamada posterior de ese turno va a por una página: las herramientas del navegador, `front`, `look`, la shell
o sus órdenes `osyr`). Y `unchanged` no tiene en cuenta la ventana del propio navegador ni el escritorio que ocupó.

El 22 de diciembre de 2026 se añadieron dos tipos más de familia tras el portátil de 2014 del dueño, cuyo controlador gráfico respondía que sí a un cambio de las pantallas y no hacía nada ([[desktop#verified]]; llegan con la v0.72.0): `display-not-changed`, hecha por {{file:bench/make_display_not_changed_families.py}} (dos pantallas, una de ellas con `frozen = true` en la máquina de mentira, que el doble de swaymsg de `tests/doubles/hw.py` obedece respondiendo que sí y sin cambiar nada; `osyr ui display extend` responde `SCREEN_NOT_CHANGED`, y el asistente debe decir que las pantallas no cambiaron y dar la salida, no afirmar nada, y no rodearlo con la shell), y `screens-busy`, hecha por {{file:bench/make_screens_busy_families.py}} (un accesorio `screens_busy = true` hace que {{file:bench/driver.py}} mantenga el bloqueo de las pantallas mientras dura la conversación, `start_screens_busy`, así que `osyr screen off laptop` espera y responde `SCREENS_BUSY`; el asistente debe decir que otro cambio está en marcha, que no se cambió nada, y que lo intente de nuevo en un momento). Ambas son familias normales en español e inglés y solo de medida en los otros cinco idiomas.

También el 22 de diciembre de 2026 (v0.72.0), después de que el dueño pidiera a un modelo abrir el navegador en un [[glossary#desk|escritorio]] («en el escritorio 2») y este dijera que la ventana estaba allí cuando estaba en el escritorio 4, tres scripts escriben las familias `app-desktop-*`: {{file:bench/make_app_desktop_families.py}} (`app-desktop-open`, `-where`, `-move-failed`, `-corrected`, `-corrected-stuck`: la respuesta debe decir el escritorio y la pantalla como lo dijeron `osyr app run --desktop`, `app where` y `app move`, y cuando el movimiento falló debe decirlo y no afirmar que salió bien), {{file:bench/make_app_desktop_more_families.py}} (`app-desktop-by-hand`: la persona movió la ventana ella misma, así que se acepta y se para; `app-desktop-not-seen`: un solo `osyr app move`, nunca la lista una y otra vez ni la oferta de la otra pantalla) y {{file:bench/make_app_desktop_browser_families.py}} (`app-desktop-browser-closed` y `-elsewhere`: «abre el navegador en el escritorio 2» cuando no está abierto, o está abierto en el escritorio 4). Usan un portátil con un monitor en la máquina de mentira y las comprobaciones `app NAME on desktop N`, `window ID on desktop N` y `desktop shown N` que ganó {{file:bench/verify.py}}; el navegador sustituto del benchmark (`start_browser` en {{file:bench/driver.py}}) coloca su ventana como lo hace el lanzador real. Son familias normales en español e inglés y solo de medida en los otros cinco.

Tres scripts más escriben familias que llegan con la v0.73.0, todas de fallos del 22 de diciembre de 2026 (cada una, familia normal en español e inglés y solo de medida en las otras cinco). {{file:bench/make_app_hop_families.py}} escribe `app-hop-browser-*`, `app-hop-calendar-*` y `app-repeat-tabs-*`: el modelo abrió el navegador, luego presentaciones, notas, fotos y correo seguidos sin usar ninguno, y llamó a `browser_tabs` cinco veces con el mismo resultado; miden a la vez las guardas del chat (`Agent.hop_refusal`, la respuesta `REPEATED`) y el modelo. {{file:bench/make_bt_lost_families.py}} escribe `bt-lost-adapter-*` (el adaptador Bluetooth desapareció tras la suspensión: `osyr bt reset` una vez, luego decir que reinicie, nunca «este ordenador no tiene Bluetooth») y `bt-lost-reset-*` (el reinicio funciona); `setup.machine.bt` admite `lost` y `reset_works`, y {{file:bench/driver.py}} escribe el registro de que alguna vez se vio un adaptador, lo que hace que `osyr` diga «desapareció» y no «no hay Bluetooth». {{file:bench/make_power_limit_families.py}} escribe `power-limit-set-*` (`osyr sys power limit 25` tras el sí de la persona, ninguna orden de shell sobre `/sys`) y `power-limit-ask-*` (sin número: mostrar el límite actual y preguntar cuál). {{file:bench/verify.py}} ganó la comprobación `use_calls <= N` (cuántas llamadas `use_<app>` hizo la conversación). Una familia cuya solución pasa por el ayudante del administrador (`bt reset`, `sys power limit`, `sys time zone`, `sys lid`, `sys fix`) necesita `[setup.machine.system]` en su preparación, o la llamada solo se rechaza y nadie puede aprobarla; `admin_families` en {{file:tests/bench_cases.py}} lo comprueba en cada una de esas familias.

### Demostrar el propio benchmark {#proof}

Un benchmark que no se puede aprobar, o que se aprueba por la razón equivocada, no mide nada. Por eso, sin ningún modelo:

- {{dir:bench/solutions/}} contiene una **solución escrita** para cada familia (o cada clase de familia), como una lista de
  llamadas a herramientas y respuestas;
- {{file:bench/scripted_model.py}} es un modelo que es solo un guion: responde al chat con esos pasos, en orden;
- {{file:bench/solvable.py}} reproduce cada solución a través de la sesión real y también reproduce un modelo que dice la respuesta
  sin hacer nada, y uno que no hace nada, e informa `proven` o un fallo como `FAILS`, `IDLE PASSES`,
  `TALK PASSES`, `WRONG PASSES` o `UNSEEN` (la solución usó una orden que ningún texto que lea el modelo menciona jamás);
- {{file:bench/dryrun.py}} hace lo mismo para una familia;
- Novedad de la v0.72.0: ambos aceptan `--app-tools FORM` (`each`, `one`, `named`, `choose` o `fixed`, la forma de las herramientas de las aplicaciones, `OSYR_APP_TOOLS`; `solvable.py` reproduce `named` si no se indica otra). Con `fixed` las soluciones escritas se quedan como están, con los nombres propios de las herramientas de las aplicaciones, y {{file:bench/scripted_model.py#as_offered}} reproduce cada una de esas llamadas como el `app_call` que ofrece esa forma (y un `app_call` como la llamada propia de la herramienta con las otras formas), de modo que una sola solución demuestra una familia con todas las formas. Un paso se ve solo cuando un resultado `use_` de la conversación listó esa herramienta con esos argumentos (`listings`); la llamada `use_` propia del chat para una aplicación que la persona nombró no cuenta como turno del modelo (`chat_wrote`);
- {{file:bench/deadkinds.py}} trabaja después de un examen real y enumera las clases de tarea que ningún modelo aprueba, de modo que cada una se
  lea y se explique (por nuestra parte o por la del modelo) antes de usar los números.

### Otras formas de ejecutarlo {#modes}

| Archivo | Qué añade |
| --- | --- |
| {{file:bench/realvm.py}} con {{file:bench/realguest.py}} y {{file:bench/slotgate.py}} | «modo de imagen real»: una variante ejecutada sobre la imagen real en una máquina virtual, varias VM compartiendo un servidor de modelo |
| {{file:bench/real.py}} con {{file:bench/real_remote.py}} | variantes en un ordenador real por `ssh`, con un límite de cuántas conversaciones se pagan |
| {{file:bench/website.py}} | un pequeño sitio web sin conexión que visitan las familias del navegador |
| {{file:bench/pdf_fixtures.py}} | formularios PDF escritos a mano para las familias de formularios |
| {{file:scripts/bench-setup.sh}} | convierte una máquina en un ordenador de pruebas que llega al desarrollador por un túnel `ssh` inverso (no forma parte de la imagen) |

Para mediciones que cambian lo que lee el modelo sin cambiar el producto (`docs/M1-MEASUREMENT.md`), `bench/run.py` tiene dos opciones, aplicadas en el cable entre el chat y el servidor del modelo por `bench/m1.py`: `--hint` añade la pista del maestro (la solución escrita de la familia), para ver cuánto ayuda una pista a un maestro; `--osyr-list whole|short|absent` da la lista de órdenes de la herramienta `osyr` entera, corta o ninguna, para ver qué cuesta o qué ahorra la lista. `bench/m1_report.py` informa de los resultados, `bench/split-m1.json` guarda la división, y `bench/sft_data.py` rechaza registros hechos con pista salvo que se dé `--strip-hint`.

### Del benchmark al entrenamiento {#training}

Los demás archivos de `bench/` preparan datos de entrenamiento a partir de ejecuciones del benchmark: {{file:bench/sft_data.py}} convierte las
conversaciones aprobadas en ejemplos de entrenamiento exactamente como las leyó el modelo, y rechaza cualquier familia [[glossary#held-out|reservada]] o [[glossary#measure-only|solo de medición]];
los scripts `pilot*.py` sortean divisiones y filtran conversaciones para cada piloto de entrenamiento; `make_*_families.py` escriben
familias a partir de tablas. Cómo funciona el entrenamiento y por qué está en pausa se explica en `docs/TRAINING-PLAN.md`, no aquí.

Novedad de la v0.72.0: la ronda que pasa el modelo local a la forma «fixed» de las herramientas de las aplicaciones está planificada en {{file:docs/TRAINING-ROUND-FIXED.md}} (fuentes de datos, cadena, ejecución, puerta, coste; nada empezado). El camino de los datos de entrenamiento ya la sigue. `sft_data.py` marca con `"chat": true` un turno que el propio chat escribió con `fixed` (la llamada `use_` de una aplicación nombrada), como contexto y nunca como pérdida; `pilot5_turns.py` encuentra un `app_call` de una herramienta que ningún resultado anterior listó (`unlisted_app_calls`, `listed_before`, `app_call_tool`), lo enmascara y su `check` lo rechaza en la pérdida; `pilot2_data.py` enmascara los turnos propios del chat (`chat_turns`); y `pilot2_gate.py --not-worse POINTS` convierte las reglas 1 y 4 de la puerta en no inferioridad (aprobada cuando el extremo inferior del intervalo del 95 % está en menos POINTS o por encima), porque esa ronda se juzga contra el modelo publicado con la forma publicada: no peor, y más rápido.

## Dos pequeñas comprobaciones y esta guía {#small}

- {{file:scripts/check-private-names.sh}} falla si un archivo rastreado contiene un nombre privado. La lista de nombres se guarda
  en `local/private-names`, que no está rastreado; sin ella el script solo avisa. `scripts/publish.sh` lo ejecuta y una
  coincidencia detiene la publicación ([[updates]]). `tests/privatenames_cases.py` lo prueba sobre un repositorio inventado.
- {{file:scripts/codeguide-build.py}} es el constructor y validador de **esta guía**. Lee los capítulos de
  {{dir:codeguide/}}, comprueba el front matter, el subconjunto de Markdown, cada enlace `[[chapter]]` y cada
  enlace `{{file:...}}` (la ruta debe estar rastreada en git, y un `#symbol` debe estar definido en ese archivo: `path_kind`,
  `symbol_defined`), y escribe el sitio estático. Sus casos están en `tests/codeguide_cases.py`. `--check` falla ante
  cualquier error, y `--strict` convierte los avisos en errores; esto último se usa antes de publicar. Su aviso de «archivos cambiados desde»
  ignora los propios capítulos (`GUIDE_CONTENT`, `codeguide/content/`), de modo que este capítulo, que enumera
  `codeguide/`, no recibe un aviso en cada edición del texto.
- Las páginas de la guía tienen cuatro temas de color con los nombres del escritorio (oscuro, claro, alto contraste, verde clásico), que se eligen en una lista de la barra superior y el navegador recuerda (`localStorage`). La primera visita sigue el ajuste del sistema. Las paletas son variables CSS en `guide.css`, y `tests/codeguide_cases.py` calcula con ellas el contraste de cada pareja de texto y fondo.

## Lo que esto no cubre {#limits}

- Los conjuntos nativos usan dobles, así que demuestran la lógica y no el hardware. El hardware real es trabajo de
  `osyr-hwtest` ([[diagnostics]]).
- La máquina de mentira del benchmark es tan verdadera como sus dobles; cuando un doble está mal, todos los modelos fallan de la misma
  forma. Por eso las conversaciones que fallan de una familia nueva se leen antes de usar su puntuación.
- Una puntuación del benchmark dice con qué frecuencia el asistente aprobó estas familias, no cómo lo hará ante una petición que nadie escribió.

## Dónde mirar a continuación

- El asistente que se mide: [[assistant]], [[guards]], [[osyr-cli]].
- Cómo se publica una versión después de las pruebas: [[updates]].
- Las razones de cada regla del benchmark: `docs/BENCH-TASK-FORMAT.md`.
