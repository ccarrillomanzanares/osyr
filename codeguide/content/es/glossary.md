---
id: glossary
title: Glosario
summary: Las palabras que usa esta guía, cada una explicada en una o dos frases, con el capítulo donde más importa.
commit: 420e701b
---

Cada término tiene su propia ancla, así que un capítulo puede enlazarlo como `[[glossary#term]]`. Los términos están en el orden alfabético del inglés original. Unas pocas palabras significan dos cosas en OSYR (ranura, espacio, manifiesto, token, guardia); sus entradas dicen ambas.

### Archivo .osyr-new {#osyr-new}

Un archivo que queda junto a uno que la persona cambió, cuando una actualización también lo cambió: la versión de la persona se queda en su sitio y la nueva espera como `<archivo>.osyr-new` para que la compare. Mira [[updates#code]].

### Fusión de cuentas {#account-merge}

Llevar a los archivos de cuentas de esta ranura las personas, las contraseñas y los administradores de la otra ranura del sistema, para que ambas ranuras conozcan a las mismas personas. Se ejecuta antes de cualquier inicio de sesión en el arranque siguiente, y antes de que una actualización de imagen escriba la otra ranura. Mira [[updates#accounts-merge]].

### Administrador {#administrator}

Una persona que está también en el grupo `wheel`. Solo un administrador añade y quita personas, actualiza el sistema y cambia los modelos. Mira [[people-and-homes#roles]].

### age {#age}

Un formato de cifrado de archivos pequeño y estándar. El almacén de contraseñas de OSYR es un archivo age sellado con la contraseña maestra, así que se puede abrir con el programa `age` normal en cualquier ordenador. Mira [[everyday-tools#passwords]].

### argon2id {#argon2id}

Una función que convierte una contraseña en una clave de forma lenta y con mucha memoria, a propósito, para que adivinar contraseñas cueste tiempo. OSYR la usa para las claves de las carpetas personales y para el disco. Mira [[people-and-homes#key-file]].

### Turno «fuera» {#away-turn}

Una petición hecha mientras la persona no estaba en la ventana del chat (pulsar para hablar, el modo conversación o el prompt flotante sobre otra ventana). En ella, las aplicaciones no cambian ningún escritorio ni ningún foco salvo que la persona haya pedido ver algo, y las preguntas van al prompt flotante. Mira [[voice-anywhere#away]].

### Interjección de escucha {#backchannel}

Un sonido de quien escucha o una palabra de «sigue» (`mhm`, `uh huh`, `got it`). En el modo conversación, una frase hecha solo de esas palabras se deja pasar en silencio, salvo que el asistente acabe de hacer una pregunta. Mira [[voice#talk]].

### baresip {#baresip}

Un pequeño programa de teléfono SIP. Las llamadas telefónicas normales de OSYR (`osyr call` con una cuenta de proveedor) funcionan mediante él. Mira [[calls#sip]].

### bash {#bash}

El shell: el programa que lee las órdenes escritas en un terminal y las ejecuta. Mira [[desktop#editkeys]].

### Montaje enlazado (bind mount) {#bind-mount}

Hacer que la misma carpeta aparezca en una segunda ruta. OSYR lo usa para mostrar las carpetas guardadas en la `/home` cifrada (claves del wifi, emparejamientos de Bluetooth) en sus lugares habituales bajo `/var`. Mira [[boot-and-slots#privstate]].

### La caja {#box}

El contenedor de cada persona con Debian dentro, donde se instalan los programas extra con las herramientas propias de Debian, ya que OSYR en sí no tiene gestor de paquetes. Mira [[the-box]].

### Pegado entre corchetes {#bracketed-paste}

El terminal marca dónde empieza y dónde acaba un texto pegado, para que un programa pueda distinguirlo de lo tecleado y un
salto de línea dentro de él no envíe ni ejecute nada. Mira [[desktop#editkeys]].

### btusb {#btusb}

El controlador del kernel de los adaptadores Bluetooth USB. En un ordenador que se sabe que pierde el adaptador tras la suspensión, OSYR lo descarga antes de dormir, lo carga de nuevo al despertar y lo recarga como primer paso de una recuperación. Aún no publicado. Mira [[everyday-tools#bt-recover]].

### Buildroot {#buildroot}

Una herramienta que compila un kernel de Linux y un conjunto elegido de programas en una sola imagen de disco. Todo el sistema de OSYR se construye con ella. Mira [[build-and-image]].

### cage {#cage}

Una pantalla gráfica mínima que muestra un programa a pantalla completa. La pantalla de entrada funciona dentro de ella. Mira [[login-and-session#terms]].

### Tarjeta de llamada {#call-card}

Una clave de larga duración de un OSYR que guarda otro OSYR, para que los dos puedan llamarse sin enviar un enlace cada vez. Mira [[calls]].

### Capacidad {#capability}

Una cosa que puede hacer una aplicación Falken («añadir una nota», «enviar un correo»), declarada con su riesgo (`read`, `create`, `modify`, `delete`, `send`, `spend`). El anfitrión decide, según el riesgo, si se le pregunta a la persona. Mira [[falken-apps#capabilities]].

### Código de comprobación {#check-code}

Cuatro pequeñas imágenes (emojis) que muestran ambas pantallas durante una llamada privada. Si las dos personas ven las mismas cuatro, nadie está en medio de la llamada. Mira [[calls#handshake]].

### Clasificador {#classifier}

El código que lee una orden de shell que el asistente quiere ejecutar y la clasifica como `pass` (solo lee), `confirm` (preguntar a la persona) o `block` (no ejecutar nunca). Mira [[guards#classifier]].

### Saturación {#clipping}

Tramos del micrófono que llegan al tope de la escala, de modo que el sonido queda cortado. Cuando son demasiados, OSYR baja la ganancia del micrófono un paso y mide de nuevo. Mira [[voice#miclevel]].

### Cohere Transcribe {#cohere-transcribe}

El modelo de voz a texto que usa OSYR (Cohere Transcribe 2.0 Nano), ejecutado en el ordenador por el servidor de llama.cpp `asr-server`. No entiende el catalán. Mira [[voice#pieces]].

### Compositor {#compositor}

El programa que coloca las ventanas y dibuja la pantalla en un escritorio Wayland. En OSYR es sway. Mira [[desktop]].

### Token de confirmación {#confirmation-token}

Un código corto que una orden da con `CONFIRM_REQUIRED` en vez de hacer algo que borra, sustituye o envía. La orden solo se ejecuta cuando se vuelve a llamar con `--confirm` y ese token, que el chat añade después de que la persona diga que sí; el modelo nunca lo ve. Mira [[osyr-cli#confirm]].

### Contenedor {#container}

Un conjunto de programas que ven su propia copia de los archivos del sistema mientras comparten el kernel del ordenador. OSYR usa contenedores para la caja y para las sesiones de prueba del benchmark. Mira [[the-box]].

### Contexto {#context}

Cuánto texto (contado en tokens) puede asimilar de una vez un modelo de lenguaje: la conversación, las instrucciones y las herramientas deben caber todas. Mira [[model-server]] y [[assistant#turn]].

### defconfig {#defconfig}

El archivo de opciones elegidas de Buildroot (`configs/osyr_x86_64_defconfig`): la arquitectura, el kernel, los paquetes y la disposición de la imagen. Mira [[build-and-image#defconfig]].

### Escritorio {#desk}

Uno de los espacios de trabajo de sway (Super+1 a Super+5), cada uno en una pantalla. `osyr app move` y `osyr app run --desktop` nombran un escritorio por su número, por otro que ya exista o por el nombre de una pantalla. Novedad de la v0.72.0. Mira [[the-box]].

### Nota de disco {#disk-note}

Un archivo pequeño en `/run/osyr-disks` que el montador automático escribe sobre un lápiz o disco que ha abierto, de root y un grupo, modo 0640, con un campo `disk`. Novedad de la v0.72.0. Mira [[everyday-tools#disk]].

### Dobles {#doubles}

Pequeños programas que usan las pruebas para hacerse pasar por los reales (`iwctl`, `systemctl`, la batería...) y responden con el mismo formato, de modo que el código se pueda probar sin el hardware. Mira [[tests-and-bench#doubles]].

### Embedding {#embedding}

Una lista de números que representa el significado de un trozo de texto, para poder encontrar textos de significado parecido. OSYR ejecuta un pequeño modelo de embeddings para su búsqueda de documentos. Mira [[model-server#others]].

### ESP {#esp}

La partición del sistema EFI: la pequeña partición FAT, la primera de un disco instalado, que contiene GRUB, su menú y `grubenv`. Mira [[boot-and-slots#layouts]].

### espeak {#espeak}

Un pequeño programa de voz de sonido robótico, que se usa cuando un idioma no tiene voz de Piper y para la voz rápida. Mira [[voice#pieces]].

### Árbol externo {#external-tree}

La forma que tiene Buildroot de guardar fuera de Buildroot los paquetes y ajustes propios de un proyecto (`BR2_EXTERNAL`). Este repositorio es uno. Mira [[build-and-image]].

### Contraseña de fábrica {#factory-password}

La contraseña conocida `osyr` que la imagen entrega para sus cuentas `osyr` y `root`. OSYR pide cambiarla en el primer arranque y avisa mientras sigue vigente. Mira [[install-and-first-start#factory]].

### faillock {#faillock}

El módulo de PAM que bloquea una cuenta durante un tiempo tras demasiadas contraseñas incorrectas. Mira [[login-and-session#pam]].

### Aplicación Falken {#falken-application}

Una de las aplicaciones propias de OSYR (Notas, Agenda, Correo, el navegador...). No tiene pantalla y no pregunta nada: solo declara sus capacidades, y el anfitrión hace las preguntas, las comprobaciones y las muestras. Falken es un proyecto abierto aparte del que OSYR lleva una copia. Mira [[falken-apps]].

### Familia {#family}

En el benchmark, una situación que el asistente debe manejar, escrita como un archivo TOML: el estado inicial, lo que dice la persona (con varias formulaciones e idiomas) y lo que debe ser cierto después. Mira [[tests-and-bench#family]].

### Error de archivo {#file-error}

El código de resultado `FILE_ERROR`: un error del sistema operativo sobre un archivo o carpeta de la propia persona, dicho en palabras claras. Un programa que falta o un archivo de OSYR que falta sigue siendo `INTERNAL_ERROR` (lo decide `persons_file_error`). Novedad de la v0.72.0. Mira [[osyr-cli]].

### Actualización archivo a archivo {#file-by-file}

Una actualización de imagen que construye el sistema nuevo a partir de los archivos que el ordenador ya tiene y descarga solo los que cambiaron, todo comprobado contra una lista firmada. Mira [[updates#file-by-file]].

### Prompt flotante {#floating-prompt}

La ventana pequeña que Super+A abre sobre cualquier otra, donde la persona escribe al asistente y lee sus respuestas, para cuando no puede hablar ni oír. Es la propia conversación del chat, y la barra muestra `● ASK` mientras está abierto. Mira [[voice-anywhere#prompt]].

### foot {#foot}

Un programa de terminal. OSYR lo usa para su terminal, para el texto de la pantalla de entrada y para las vistas de Falken. Mira [[login-and-session#terms]].

### Ventana de delante fijada {#front-window-freeze}

La ventana de delante se lee una vez al empezar una petición y se pasa en `OSYR_FRONT_WINDOW`, para que un programa abierto entretanto no se tome por ella. Novedad de la v0.72.0. Mira [[voice-anywhere]].

### fscrypt {#fscrypt}

El cifrado propio del kernel de Linux para carpetas sueltas. La carpeta personal de cada persona es una carpeta fscrypt con su propia clave. Mira [[people-and-homes#two-layers]].

### genimage {#genimage}

La herramienta que junta las particiones construidas en una sola imagen de disco, siguiendo `board/osyr/genimage.cfg`. Mira [[build-and-image]].

### GGUF {#gguf}

El formato de archivo de los modelos de lenguaje que carga llama-server (archivos `.gguf`). Mira [[model-server]].

### greetd {#greetd}

Un pequeño programa que ejecuta una pantalla de entrada y arranca la sesión de la persona que inició sesión. La pantalla de entrada de OSYR funciona bajo él. Mira [[when-you-log-in]].

### Greeter {#greeter}

El propio programa de la pantalla de entrada, que le pide a greetd que inicie la sesión de una persona. El de OSYR es `osyr-greeter`. Mira [[login-and-session#greeter]].

### GRUB {#grub}

El cargador de arranque: el primer programa que ejecuta el ordenador desde el disco. Elige qué ranura del sistema arrancar y carga su kernel. Mira [[boot-and-slots#grub]].

### grubenv {#grubenv}

Un archivo de 1024 bytes junto al menú de GRUB donde GRUB guarda ajustes entre arranques. OSYR guarda dos allí: `slot`, el sistema bueno, y `try`, un sistema que se arranca una vez a prueba. Mira [[boot-and-slots#grub]].

### Guardia {#guard}

Código fijo que el modelo no puede saltarse. En el asistente, las guardias deciden si una llamada a una herramienta se ejecuta, pregunta a la persona o se rechaza ([[guards]]). La **guardia del modelo**, `osyr-llama-guard`, es la única puerta al servidor del modelo local ([[model-server#guard]]).

### Familia reservada {#held-out}

Una familia del benchmark cuyas conversaciones nunca se usan para entrenar un modelo (`split = "heldout"`), de modo que una puntuación en ella mide lo que el modelo puede hacer, no lo que recuerda. Mira [[tests-and-bench#family]].

### Pista {#hint}

El paso siguiente sugerido, en una línea, de cada respuesta de `osyr`. El modelo la sigue, así que las pistas se escriben con cuidado. Mira [[osyr-cli#result]].

### Rechazo de salto {#hop-refusal}

La negativa del asistente a abrir una aplicación más mientras otra ya abierta para este mensaje no ha usado ninguna de sus herramientas. El resultado es `APP_NOT_OPENED`, que nombra la aplicación abierta. Aún no publicado. Mira [[assistant#hops]].

### Anfitrión {#host}

En Falken, la parte del sistema operativo que arranca las aplicaciones y hace todo lo que rodea a una capacidad: preguntar, comprobar después, registrar, mostrar vistas y deshacer. Mira [[falken-apps#host]].

### ICE {#ice}

La parte de WebRTC que encuentra un camino de red entre dos ordenadores, probando primero las direcciones directas y un repetidor al final. Mira [[calls#who]].

### initramfs {#initramfs}

Un pequeño primer sistema que muchas versiones de Linux arrancan antes que el real, para encontrar y desbloquear el disco. OSYR no tiene ninguno: su kernel encuentra la partición raíz por sí mismo. Mira [[boot-and-slots]].

### Disco instalado {#installed-disk}

Un ordenador donde `osyr-install` ha puesto OSYR en su propio disco, con dos ranuras del sistema y `/home`. Solo un disco instalado tiene actualizaciones de imagen y carpetas personales cifradas. Compara [[glossary#stick]]. Mira [[install-and-first-start]].

### Código de invitación {#invite-code}

Un código corto, válido unos minutos, que deja que un dispositivo nuevo se una a la sincronización de una persona. Mira [[sync-and-sharing#pairing]].

### Archivo de clave {#key-file}

Un pequeño archivo JSON por persona, guardado por root en el volumen `/home` cifrado, que contiene la clave de la carpeta personal de la persona sellada con la contraseña y con la frase de recuperación. Mira [[people-and-homes#key-file]].

### Fragmento del kernel {#kernel-fragment}

El archivo corto `board/osyr/kernel/osyr.fragment` que lista solo las opciones del kernel que OSYR cambia, con una razón al lado de cada una. Mira [[build-and-image#kernel]].

### KVM {#kvm}

El soporte del kernel para ejecutar una máquina virtual casi a toda velocidad. El QEMU del servidor de construcción no lo tiene, así que las pruebas de imagen allí son lentas. Mira [[tests-and-bench#qemu]].

### Superficie de capa {#layer-surface}

Una superficie de Wayland que no es una ventana corriente: un programa la coloca encima o al lado de las ventanas, como
una barra o una lista en medio de la pantalla. Mira [[desktop#switcher]].

### Linger {#linger}

Un ajuste de systemd que mantiene en marcha los servicios propios de una persona después de que cierre la sesión. OSYR lo quita en cada arranque, porque mantendría una carpeta personal abierta. Mira [[people-and-homes]].

### llama-server {#llama-server}

El programa del proyecto llama.cpp que ejecuta un modelo de lenguaje y responde por HTTP. El modelo local de OSYR funciona en él, detrás de la guardia del modelo. Mira [[model-server]].

### Modelo local {#local-model}

El modelo de lenguaje que funciona en el propio procesador del ordenador, de modo que nada sale del ordenador. La otra clase de proveedor es uno remoto. Mira [[assistant#providers]].

### logind {#logind}

La parte de systemd que sabe quién ha iniciado sesión, en qué pantalla, y da a la persona activa el teclado, el sonido y la tarjeta gráfica.

### LUKS {#luks}

El formato estándar de Linux para una partición de disco cifrada (OSYR usa la versión 2, LUKS2). Un OSYR instalado puede poner `/home` en una, abierta con la frase de arranque o la clave de recuperación. Mira [[install-and-first-start#diskcrypt]].

### mako {#mako}

El programa que muestra las notificaciones en el escritorio. Mira [[desktop#notify]].

### Manifiesto {#manifest}

Dos cosas en OSYR. El **manifiesto de imagen** es el pequeño archivo de texto firmado que describe una versión publicada (su commit, tamaños, hashes y fecha de caducidad); mira [[updates#image-trust]]. Un **manifiesto de Falken** es el archivo `.json` que instala una aplicación (su nombre, descripción y orden); mira [[falken-apps#mcp]].

### MCP {#mcp}

Model Context Protocol: una forma estándar de que un programa ofrezca herramientas a un asistente. Cada aplicación Falken es un servidor MCP que habla por su entrada y salida estándar. Mira [[falken-apps#mcp]].

### Familia solo de medición {#measure-only}

Una familia del benchmark que se usa solo para medir, nunca para entrenar, diga lo que diga cualquier otro archivo (las francesas, catalanas, alemanas, italianas y portuguesas). Es siempre reservada. Mira [[tests-and-bench#family]].

### Ayudante de medios {#media-helper}

`osyr-call-rtc`, el programa en C++ que lleva la voz y el vídeo de una llamada privada con WebRTC y sella cada fotograma. Mira [[calls#helper]].

### micpick {#micpick}

El módulo `micpick.py`: el único sitio que decide de qué micrófono graba cada escucha de OSYR (el elegido, si no un auricular Bluetooth, si no el predeterminado), fijado durante toda la sesión. Novedad de la v0.72.0. Mira [[everyday-tools]].

### MTP {#mtp}

El modo de transferencia de archivos de móviles y cámaras conectados por cable. OSYR no lo admite: un móvil en ese modo no se abre como disco, y `osyr disk list` lo dice y apunta a `osyr share` o a una memoria USB. Mira [[everyday-tools#disk]].

### must_change {#must-change}

Una marca en el archivo de clave de una persona, fijada cuando un administrador eligió la contraseña (`osyr people add`, `osyr people password`). En el inicio de sesión siguiente la persona debe elegir una contraseña distinta y recibe una frase de recuperación nueva; la misma escritura borra la marca. Mira [[people-and-homes#must-change]].

### nftables {#nftables}

El filtro de paquetes de Linux. El cortafuegos de OSYR es un conjunto de reglas de nftables que deja salir todo y entrar solo las respuestas. Mira [[security-hardening#firewall]].

### OSYR Browser {#osyr-browser}

El navegador web de OSYR: su propia compilación del código de Firefox, incluida en el sistema (app id `osyr-browser`) y
actualizada solo con una actualización de la imagen. Mira [[falken-apps#firefox]] y [[the-box#other-browser]].

### Overlay {#overlay}

La carpeta `board/osyr/rootfs-overlay/`: los archivos propios de OSYR (scripts, ajustes, unidades, el código de `osyr`) copiados tal cual encima del sistema construido. Las actualizaciones de código sustituyen estos archivos. Mira [[build-and-image#overlay]].

### PAM {#pam}

Pluggable Authentication Modules: la biblioteca de Linux que usan los programas de inicio de sesión para comprobar una contraseña y abrir una sesión, siguiendo una lista de pasos escrita en `/etc/pam.d/`. Mira [[when-you-log-in#pam]].

### PARTUUID {#partuuid}

El nombre de una partición, hecho de la firma del disco y el número de la partición. Al kernel se le dice que encuentre su raíz por él (`root=PARTUUID=...-02` para la ranura A). Mira [[boot-and-slots#grub]].

### Persona {#person}

Una cuenta del ordenador en el grupo `osyr-people`, con una carpeta personal que solo ella puede abrir. Mira [[people-and-homes#roles]].

### Lugar (place) {#place}

El campo del resultado de una aplicación que dice dónde está realmente su ventana (su escritorio y su pantalla), leído del árbol de sway y nunca supuesto. Novedad de la v0.72.0. Mira [[the-box]].

### Piper {#piper}

Las voces de sonido natural con las que habla OSYR, ejecutadas por el programa sherpa-onnx. Mira [[voice#pieces]].

### PipeWire {#pipewire}

El servidor de sonido: toda grabación y reproducción pasa por él. Mira [[voice#pieces]].

### PKCS#11 {#pkcs11}

Una interfaz estándar con la que un programa usa una clave que guarda otro. OSYR Browser se identifica con un
certificado personal mediante un módulo PKCS#11 de OSYR, mientras la clave se queda en la bóveda de contraseñas. Mira
[[everyday-tools#passwords]].

### PL1 {#pl1}

El nombre que da Intel al límite de potencia sostenida de un procesador: cuántos vatios puede consumir durante mucho tiempo. Muchos portátiles lo traen más bajo de lo que admite el procesador; `osyr sys power limit` puede subirlo. Mira [[diagnostics#power-limit]].

### podman {#podman}

El programa que ejecuta contenedores como la persona, sin root. La caja lo usa. Mira [[the-box]].

### powercap y RAPL {#powercap}

La interfaz del kernel (`/sys/class/powercap`, con los dominios RAPL de Intel) para leer y fijar los límites de potencia de un procesador. OSYR solo escribe ahí el límite a largo plazo; un ordenador sin ella (una máquina virtual, un procesador AMD) responde `POWER_LIMIT_UNSUPPORTED`. Mira [[diagnostics#power-limit]].

### Llamada privada {#private-call}

Una llamada entre OSYR, o con cualquiera que abra un enlace en un navegador, sin número de teléfono ni cuenta. Está cifrada de extremo a extremo: el servidor de llamadas solo presenta a los dos lados. Mira [[calls]].

### Privstate {#privstate}

Las carpetas personales del sistema (claves del wifi, emparejamientos de Bluetooth, crontabs, el journal, los prompts guardados del modelo) guardadas en un almacén en la `/home` cifrada y montadas con montaje enlazado en su sitio en cada arranque. Mira [[boot-and-slots#privstate]].

### Informe de problemas {#problem-report}

El paquete de registros y resultados de pruebas que `osyr-diag` reúne y, después de que la persona diga que sí, envía al receptor del proyecto. Deja fuera las claves y las contraseñas del wifi, y de las aplicaciones toma solo recuentos, nunca una nota ni un correo. Mira [[diagnostics#diag]].

### Cabeza del prompt {#prompt-head}

El comienzo del prompt fijo del chat, hasta la primera herramienta de aplicación, guardado como estado propio (`head-u<uid>-<hash>.bin`) junto al prompt entero. Novedad de la v0.72.0. Mira [[assistant#saved-states]].

### Protector {#protector}

La clave de la carpeta personal sellada con un secreto (la contraseña o la frase de recuperación). Un archivo de clave contiene uno de cada. Mira [[people-and-homes#key-file]].

### Proveedor {#provider}

Un servidor que responde a las peticiones de chat del asistente: el modelo local, o un servidor remoto que la persona añadió. Mira [[assistant#providers]].

### QEMU {#qemu}

Un programa que finge ser un ordenador entero. Las pruebas de imagen de OSYR arrancan la imagen en él. Mira [[tests-and-bench#qemu]].

### Llamada silenciosa {#quiet-call}

Una llamada a una herramienta de una aplicación que solo lee y da la misma respuesta cada vez, y no lee ni el mundo abierto ni la pantalla. No cuenta como un cambio, y si se repite igual se le dice al modelo «Same as before». Aún no publicado. Mira [[assistant#same-as-before]].

### readline {#readline}

La biblioteca con la que bash y otros programas leen una línea escrita: moverse por ella, el historial, deshacer. Mira
[[desktop#editkeys]].

### Clave de recuperación {#recovery-key}

La segunda clave del volumen `/home` cifrado, mostrada una vez por el instalador. Abre el disco al arrancar cuando se pierde la frase de arranque. No es lo mismo que la frase de recuperación de una persona. Mira [[install-and-first-start]].

### Frase de recuperación {#recovery-phrase}

Catorce grupos de cuatro caracteres, mostrados una vez cuando se crea una persona, que abren la carpeta personal de la persona cuando se olvida la contraseña. La frase que ve un administrador al añadir o restablecer a una persona es temporal: en el primer inicio de sesión de la persona se sustituye por una frase nueva suya y deja de funcionar. Mira [[people-and-homes#recovery]] y [[people-and-homes#must-change]].

### Código de resultado {#result-code}

La palabra inglesa estable con la que responde cada orden `osyr`, como `OK`, `NET_NO_LINK` o `CONFIRM_REQUIRED`. Los scripts y el modelo actúan según ella, no según la redacción. Mira [[osyr-cli#result]].

### Vuelta atrás {#rollback}

Volver al sistema de la otra ranura después de una actualización de imagen (`osyr update image rollback`), o devolver los archivos de la última actualización de código (`osyr update code rollback`). Mira [[updates#trial]].

### Sin root (rootless) {#rootless}

Se dice de los contenedores que se ejecutan como una persona normal, no como root. Necesitan rangos de ids de usuario libres, guardados en `/etc/subuid` y `/etc/subgid`. Mira [[the-box]].

### Disposición de pantallas {#screen-layout}

Lo que OSYR recuerda de un conjunto de pantallas conectadas: cuáles están encendidas, su modo, escala, rotación y posición, y qué
escritorios están en cuál. Se vuelve a poner al iniciar sesión y cuando se conecta o se quita una pantalla. Mira [[desktop#screens]].

### Sellado {#sealed}

Cifrado de modo que solo quien tiene una clave pueda abrirlo, y que cualquier cambio se note. Los elementos de sincronización, la señalización de las llamadas y las claves de las carpetas personales están sellados. Mira [[sync-and-sharing#keys]].

### seccomp {#seccomp}

Un filtro del kernel que limita qué llamadas al sistema puede hacer un programa. Las sesiones del benchmark y la pantalla de entrada usan uno. Mira [[tests-and-bench#run]].

### Prompt guardado {#saved-prompt}

El estado guardado del prompt fijo del chat: un archivo `prefix-u<uid>-<hash>.bin` que llama-server escribe y vuelve a leer, para que un arranque no tenga que leer todo el prompt otra vez. Mira [[model-server#saved-prompts]].

### Segundo modelo {#second-model}

Un modelo más grande al que el modelo local puede pasar una tarea entera (la herramienta `ask_server`), después de que la persona esté de acuerdo. Mira [[assistant#providers]].

### Contexto de seguridad (security context) {#security-context}

Un protocolo de Wayland con el que un compositor como sway marca como aislados los programas que se conectan por un socket, y les oculta los protocolos que actúan sobre todo el escritorio (escribir por la persona, copiar la pantalla, el portapapeles sin tener el foco). Los programas de la caja reciben un socket así. Mira [[the-box#view]].

### Claves de emisor {#sender-keys}

En una llamada de grupo, las claves con las que cada miembro sella su propia voz. Cambian cuando alguien se une o se va. Mira [[calls#group]].

### setuid {#setuid}

Una marca en un programa que hace que se ejecute con los derechos de su propietario (normalmente root) lo arranque quien lo arranque; setgid hace lo mismo con el grupo. OSYR mantiene una lista corta y cerrada. Mira [[security-hardening#setuid]].

### Código de configuración {#setup-code}

Un código de un solo uso que el administrador del servidor de sincronización crea para el espacio de una persona; el primer dispositivo de la persona se une con él. Mira [[sync-and-sharing#pairing]].

### SFU {#sfu}

Selective forwarding unit: un servidor que recibe los medios sellados de cada miembro en una llamada de grupo y los pasa a los demás, sin ninguna clave. El de OSYR es `osyr-sfu`. Mira [[calls#group]].

### SIP {#sip}

El protocolo estándar de los proveedores de telefonía por Internet. Las llamadas telefónicas normales de OSYR lo usan. Mira [[calls#sip]].

### Orden con barra {#slash-command}

Una línea escrita en el chat que empieza por `/` (`/update`, `/report`, `/voice`). La gestiona el propio chat, sin el modelo. Mira [[assistant#slash]].

### Ranura {#slot}

Casi siempre, una de las dos copias del sistema de un disco instalado, A y B: una funciona, y una actualización se escribe en la otra ([[boot-and-slots#slots]]). Se usa también para una conversación que llama-server guarda en memoria ([[model-server]]), y para un lugar de clave de un volumen LUKS ([[install-and-first-start]]).

### Espacio {#space}

Dos cosas en OSYR. La primera palabra después de `osyr`, un grupo de órdenes relacionadas como `osyr net` u `osyr people` ([[osyr-cli]]). Y el almacén de una persona en el servidor de sincronización, con un límite de tamaño ([[sync-and-sharing#server]]).

### Marca de desfase {#stale-mark}

El archivo `/var/lib/osyr/accounts-stale` en una ranura del sistema: dice que la otra ranura tiene cuentas más nuevas, así que el arranque siguiente de esta ranura las fusiona primero. Mira [[updates#accounts-merge]].

### Frase de arranque {#start-up-passphrase}

La frase del volumen `/home` cifrado, que se escribe en cada arranque de un disco instalado. Es la cerradura del hogar; cada persona sigue teniendo su propia contraseña. Mira [[install-and-first-start]].

### Memoria USB {#stick}

OSYR funcionando desde la memoria USB en la que se escribió: un sistema, una persona llamada `osyr` que inicia sesión automáticamente, sin actualizaciones de imagen. Compara [[glossary#installed-disk]]. Mira [[boot-and-slots]].

### STUN {#stun}

Un pequeño servicio que le dice a un ordenador su dirección de red pública, para que una llamada pueda probar un camino directo. Mira [[calls#who]].

### sudo {#sudo}

El programa que ejecuta una orden como root. En OSYR un administrador lo usa con su propia contraseña; unas pocas órdenes exactas pueden ejecutarse sin ella. Mira [[security-hardening#sudo]].

### sway {#sway}

El programa que dibuja el escritorio y sus ventanas (un compositor Wayland). Mira [[desktop]].

### swayidle y swaylock {#swaylock}

swayidle ejecuta órdenes después de que el ordenador lleve un tiempo inactivo; swaylock es el bloqueo de pantalla que arranca. Mira [[login-and-session#lock]].

### Barrido (sweep) {#sweep}

`osyr-homekey sweep`: quita del kernel la clave de la carpeta personal de toda persona que no ha iniciado sesión. Mira [[people-and-homes#sweep]].

### sysctl {#sysctl}

Un ajuste del kernel en marcha, como `kernel.kptr_restrict`. OSYR fija una lista de ellos en cada arranque. Mira [[security-hardening#sysctl]].

### Turno contaminado {#tainted-turn}

Un turno en el que el asistente ha leído texto que puede haber escrito otra persona (un correo, una página web). En un turno contaminado algunas acciones vuelven a preguntar a la persona aunque antes haya dicho «siempre». Mira [[when-you-ask]].

### Fusión a tres bandas {#three-way-merge}

Comparar la versión entregada antigua de un archivo, su versión nueva y la copia del disco, para distinguir lo que cambió la versión de lo que cambió la persona. Las actualizaciones de código y de imagen la usan para los ajustes. Mira [[updates#code]].

### Token {#token}

Dos cosas en OSYR. Un trozo de una palabra, la unidad en que un modelo de lenguaje lee y escribe texto y en que se cuenta su contexto ([[model-server]]). Y un token de confirmación ([[glossary#confirmation-token]]).

### Herramienta, llamada a una herramienta {#tool}

Una herramienta es algo que el modelo puede pedir que se ejecute: la orden `osyr`, el shell, la capacidad de una aplicación Falken. Una llamada a una herramienta es la petición del modelo de ejecutar una; una guardia decide si se ejecuta. Mira [[assistant#tools]].

### Traza {#trace}

La línea que cada herramienta de OSYR escribe sobre cada ejecución en `~/.local/state/osyr/tools.log`: qué se ejecutó, cómo terminó, cuánto tardó, nunca lo que escribió la persona. Mira [[diagnostics#trace]].

### Prueba {#trial}

El primer arranque de una versión del sistema recién instalada. Solo se conserva si alguien inicia sesión y funcionan el escritorio y el modelo; si no, el arranque siguiente vuelve a la versión anterior. Mira [[updates#trial]].

### TURN {#turn-relay}

Un repetidor de último recurso que pasa los medios sellados de una llamada cuando los dos lados no pueden alcanzarse directamente. Mira [[calls#turn]].

### Turno {#turn}

Todo lo que va desde una pregunta de la persona hasta la respuesta final del asistente, con todas las llamadas a herramientas intermedias. Mira [[assistant#turn]].

### tty1 {#tty1}

La primera consola de texto del ordenador. En OSYR el inicio de sesión se muestra allí, aunque la imagen sea gráfica. Mira [[login-and-session#terms]].

### uaccess {#uaccess}

Una etiqueta en un dispositivo (sonido, cámara, gráficos) que da acceso solo a la persona cuya sesión está activa en la pantalla. Mira [[security-hardening#devices]].

### Variante {#variant}

Una conversación concreta extraída de una familia del benchmark. La variante *n* es siempre la misma extracción, así que dos modelos se comparan con las mismas conversaciones. Mira [[tests-and-bench#family]].

### Verificador {#verifier}

`bench/verify.py`, que juzga una conversación del benchmark a partir del estado de la máquina antes y después y de la conversación guardada, nunca a partir de lo que afirma el asistente. Mira [[tests-and-bench#verify]].

### Vector de versiones {#version-vector}

Una pequeña tabla «dispositivo: cuántos cambios hizo», guardada con cada elemento sincronizado para saber cuál de dos versiones es más nueva o si entran en conflicto. Mira [[sync-and-sharing#cycle]].

### Vista {#view}

Una ventana que muestra a la persona el documento o la lista de una aplicación Falken y se actualiza sola; el asistente recibe solo un resumen corto. Mira [[falken-apps#views]].

### Wayland {#wayland}

El protocolo entre los programas y la pantalla en el escritorio de OSYR. Mira [[desktop]].

### WebRTC {#webrtc}

La forma estándar en que los navegadores envían voz y vídeo directamente entre dos ordenadores. Las llamadas privadas de OSYR lo usan. Mira [[calls#who]].

### Ventana de delante {#window-in-front}

La ventana que la persona tenía delante cuando empezó una petición, anotada por el chat a partir de los propios eventos de foco de sway, nunca nombrada por el modelo. La herramienta `front` lee solo esa. Mira [[voice-anywhere#front]].

### WirePlumber {#wireplumber}

El programa que elige los dispositivos de sonido y guarda sus volúmenes para PipeWire. Arranca con el gestor de la persona; OSYR arregla su carpeta de estado al iniciar sesión, y un guion de WirePlumber mantiene a la caja lejos del micrófono. Mira [[login-and-session#user-units]].

### X-Wing {#x-wing}

Un intercambio de claves que combina el clásico X25519 con el poscuántico ML-KEM-768, para que el tráfico grabado siga a salvo incluso frente a un futuro ordenador cuántico. Lo usan las llamadas privadas y el emparejamiento de la sincronización. Mira [[calls#handshake]].

### Zona {#zone}

En las guardias, la clase de lugar en que está una ruta (por ejemplo un lugar oculto, un archivo de inicio de sesión, un archivo del sistema), que decide si el asistente puede leerla o escribirla. Mira [[guards#zones]].

### zram {#zram}

Espacio de intercambio que vive en la memoria, comprimido, para que un ordenador sin partición de intercambio pueda comprimir la memoria poco usada en vez de congelarse. Mira [[boot-and-slots#zram]].
