---
id: build-and-image
title: "La construcción: de este repositorio a una imagen"
short: Construcción e imagen
summary: Cómo Buildroot, el defconfig, nuestros paquetes y los scripts posteriores convierten este repositorio en osyr.img, y qué comprobaciones detienen una construcción defectuosa.
commit: c938481d
---

## Por qué existe esta pieza {#why}

OSYR no es un programa que se instala sobre otro Linux. Es un sistema operativo entero: un kernel, unos cientos de programas, los archivos de `/etc` y el modelo que te responde. Todo eso tiene que acabar en una sola imagen de disco, `osyr.img`, que puedes copiar a una memoria USB o escribir en un disco. Y tiene que salir igual cada vez, en cualquier máquina que la construya, para que «la imagen de la versión 0.60.0» signifique una cosa exacta.

OSYR no lo hace desde cero. Usa **Buildroot**, una herramienta que ya existe y que construye un sistema Linux pequeño a partir del código fuente: descarga cada programa, lo compila con un mismo compilador y deja los resultados en una carpeta que se convierte en la raíz del sistema nuevo. Este repositorio es el **árbol externo** (`BR2_EXTERNAL`) de [[glossary#buildroot|Buildroot]]: una carpeta con nuestras propias adiciones que está junto a Buildroot y no lo cambia. Buildroot en sí no se guarda aquí. El Makefile descarga una versión fija (`BR_VERSION`, 2026.08.1) en `build/buildroot` la primera vez.

Todo lo que produce la construcción va a `build/output`, que no forma parte de git. Lo que guarda el repositorio es la receta, en estas piezas:

| Pieza | Qué dice | Dónde |
| --- | --- | --- |
| Las opciones elegidas | qué arquitectura, kernel, paquetes y disposición de la imagen | {{file:configs/osyr_x86_64_defconfig}} |
| Nuestros paquetes | programas que Buildroot no tiene, o que tiene en otra forma | {{dir:package/}}, {{file:Config.in}}, {{file:external.mk}} |
| Nuestros archivos | todo lo que llega al sistema tal cual: configuraciones, scripts, unidades | `board/osyr/rootfs-overlay/` (el overlay) |
| Nuestras comprobaciones y arreglos | lo que se ejecuta sobre la raíz terminada, antes de empaquetarla | {{file:board/osyr/post-build.sh}} |
| La disposición del disco | cómo la raíz y la partición de arranque se convierten en una sola imagen | {{file:board/osyr/genimage.cfg}}, {{file:board/osyr/post-image.sh}} |

## Empezar una construcción: el Makefile {#makefile}

El {{file:Makefile}} es una capa fina de atajos sobre Buildroot. Los que importan aquí:

| Orden | Qué hace |
| --- | --- |
| `make` | Ejecuta `scripts/disk-guard.sh` y luego Buildroot con `-j` igual al número de núcleos (`JOBS`). La primera vez, también configura. |
| `make model` | Ejecuta {{file:scripts/download-model.sh}}: descarga los modelos en `models/` (mira la sección «Modelos» más abajo). |
| `make menuconfig`, `savedefconfig`, `linux-menuconfig` | Los menús propios de Buildroot, para cambiar la configuración. |
| `make qemu`, `make qemu-uefi` | Arranca `osyr.img` en QEMU (un ordenador virtual), con BIOS o con UEFI. |
| `make test`, `test-native`, `test-vm`, `test-install` | Ejecutan `tests/run.py`: mira [[tests-and-bench]]. |
| `make prune` | Solo libera disco (mira «Liberar espacio en disco» más abajo). |
| `make clean` | Borra `build/output`, no el Buildroot descargado. |

La construcción lee el archivo `build/output/.config`. Ese archivo sale del [[glossary#defconfig|defconfig]], y el Makefile lo hace de nuevo cada vez que {{file:configs/osyr_x86_64_defconfig}} es más reciente. Un comentario del Makefile dice por qué: un paquete activado en el defconfig una vez no llegó a la imagen porque se conservó el `.config` viejo.

## El defconfig: las elecciones {#defconfig}

Un **defconfig** es la forma corta de una configuración de Buildroot: solo las opciones que difieren de las predeterminadas. {{file:configs/osyr_x86_64_defconfig}} se lee de arriba abajo como la lista de decisiones. Las principales:

- **x86-64 básico.** El sistema se compila para el PC de 64 bits más sencillo, así que arranca en cualquier ordenador de 64 bits. La velocidad de la IA viene de otro sitio: mira llama.cpp en [[build-and-image#externalmk|external.mk]].
- **systemd** como sistema de inicio (`BR2_INIT_SYSTEMD`), el programa que arranca cada servicio.
- **Endurecimiento de la construcción:** programas independientes de la posición, RELRO completo, [[glossary#protector|protector]] de pila fuerte y fortify de nivel 2 (`BR2_PIC_PIE`, `BR2_RELRO_FULL`, `BR2_SSP_STRONG`, `BR2_FORTIFY_SOURCE_2`). Los valores predeterminados de Buildroot ya daban casi todos; se dejan escritos para que un valor predeterminado nuevo no pueda quitar uno sin un cambio visible.
- **Una carpeta por paquete** (`BR2_PER_PACKAGE_DIRECTORIES`): Buildroot construye varios paquetes a la vez, cada uno en su propia copia de sus dependencias. Es rápido y causa el único problema del que la construcción tiene que protegerse: mira [[build-and-image#stale|Copias viejas]].
- **Kernel 6.18.10**, con nuestra configuración (siguiente sección), **GRUB** para BIOS y UEFI, y la **raíz ext4** de 7168 MB (`BR2_TARGET_ROOTFS_EXT2_SIZE`) con la etiqueta `osyr-root`.
- **Por dónde entran nuestros propios archivos:** `BR2_ROOTFS_OVERLAY` (el overlay), `BR2_ROOTFS_USERS_TABLES` ({{file:board/osyr/users.txt}}), `BR2_ROOTFS_DEVICE_TABLE` (la tabla de Buildroot y {{file:board/osyr/permissions.txt}}), y los dos scripts `BR2_ROOTFS_POST_BUILD_SCRIPT` y `BR2_ROOTFS_POST_IMAGE_SCRIPT`.
- **Pegado entre corchetes** en [[glossary#readline|readline]] (`BR2_PACKAGE_READLINE_BRACKETED_PASTE`), para que un
  salto de línea pegado no ejecute una orden ([[desktop#editkeys]]).
- **Idiomas locales:** se generan siete idiomas (`BR2_GENERATE_LOCALE`), los mismos siete que en el resto de OSYR.
- **El navegador** ([[build-and-image#browser|OSYR Browser]]): `BR2_PACKAGE_OSYR_BROWSER` y
  `BR2_PACKAGE_OSYR_BROWSER_EXT`, las bibliotecas que necesita y que la imagen no tenía (GTK 3 con Wayland y X11, tres
  pequeñas bibliotecas de X, los iconos Adwaita de GTK), el módulo PKCS#11 del llavero para certificados personales
  (`BR2_PACKAGE_OSYR_VAULT_PKCS11`) y `BR2_STRIP_EXCLUDE_DIRS`, para que el `strip` de Buildroot deje la carpeta del
  navegador tal como se fijó.
- **Bibliotecas que antes traía el antiguo motor del navegador** (v0.77.0): `cog` y WPE WebKit, el motor del navegador
  que OSYR tenía antes, salieron de la configuración. Algunas de sus bibliotecas las usaban también otros programas, así
  que ahora se nombran cuatro: `BR2_PACKAGE_NGHTTP2` (HTTP/2) y `BR2_PACKAGE_LIBPSL` (la lista de sufijos públicos, que
  dice qué cookies puede poner un sitio) para `curl` y `git`, `BR2_PACKAGE_BROTLI` (compresión: `curl`, `git`, las
  fuentes WOFF2 de FreeType, GnuTLS, libass) y `BR2_PACKAGE_DAV1D` (vídeo AV1 en `ffmpeg` y `mpv`).
- **Una herramienta para las pruebas** (`BR2_PACKAGE_HOST_OSYR_QJS`): {{dir:package/osyr-qjs/}} construye un pequeño
  intérprete de JavaScript solo para la máquina de compilación (QuickJS tras `osyr-qjs.c`, instalado como
  `build/output/host/bin/osyr-qjs`; no entra nada en la imagen). En él se prueba el JavaScript de la extensión del
  navegador ([[tests-and-bench]]).

## La configuración del kernel {#kernel}

El kernel de Linux tiene miles de opciones. {{dir:board/osyr/kernel/}} contiene dos archivos:

- `kernel_base.config`: una configuración completa (unas 10 000 líneas), la configuración propia de Ubuntu para PC de 64 bits (kernel 6.11), generada a partir de los archivos de Ubuntu y no editada a mano. Sus controladores son **módulos**, archivos de controlador que el kernel carga cuando ve el hardware.
- {{file:board/osyr/kernel/osyr.fragment}}: solo lo que OSYR cambia encima, con la razón al lado de cada línea. Buildroot mezcla el fragmento sobre la base (`BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES`).

La regla del fragmento está escrita al principio: no se listan controladores, salvo los necesarios para montar la raíz **sin initramfs** (el pequeño primer sistema que otras versiones de Linux usan para encontrar el disco). OSYR no tiene ninguno, así que todo lo que encuentra el disco debe ser parte del propio kernel: SATA, NVMe, almacenamiento USB, los controladores USB, ext4 y VFAT. Los comentarios guardan los fallos que enseñaron esto («una raíz en una memoria USB nunca aparece» sin `xhci-pci`). El resto del fragmento es de tres clases: ajustes de velocidad para la IA local (apropiación voluntaria, 1000 Hz, páginas enormes a petición), las piezas en que se apoya la seguridad del sistema ([[glossary#fscrypt|fscrypt]] para las carpetas personales cifradas, dm-crypt, [[glossary#seccomp|seccomp]]) y «endurecimiento que no cuesta nada» (sin FireWire, sin `/proc/kcore`, DMA estricto, sin debugfs).

**Hyper-V (experimental).** Desde la v0.61.0 el fragmento tiene un bloque para ejecutar OSYR como invitado de Microsoft Hyper-V; el proyecto no lo ha probado en un Hyper-V real. La configuración base viene de Ubuntu, donde `CONFIG_HYPERV` tiene tres estados (apagado, módulo, dentro del núcleo); aquí es de sí o no, así que las líneas `=m` de Hyper-V de la base se perdían sin avisar. El fragmento pone `CONFIG_HYPERV=y` (da VMBus, el bus con que Hyper-V muestra los dispositivos al invitado) y mete dentro del núcleo el disco SCSI sintético (`CONFIG_HYPERV_STORAGE=y`): sin initramfs, el controlador del disco tiene que formar parte del núcleo. Eso exige también `CONFIG_SCSI_FC_ATTRS=y`, porque las reglas del núcleo no dejan que uno esté dentro mientras el otro es módulo. Red, teclado, ratón, vídeo (`hyperv_drm`; el controlador de framebuffer antiguo va apagado), apagado y hora, globo de memoria, PCI y vsock siguen siendo módulos que carga udev. `scripts/publish.sh hyperv` hace la descarga a partir de la imagen publicada ([[updates#publishing]]).

## Nuestros propios paquetes {#packages}

Buildroot conoce cientos de programas. Los que no tiene, o tiene con otra forma, están en {{dir:package/}}: una carpeta por programa, unas treinta ([[glossary#greetd|greetd]], llama-cpp-asr, sherpa-onnx, [[glossary#swaylock|swaylock]], [[glossary#baresip|baresip]] y más). Este capítulo explica cómo se hace un paquete; para qué sirve cada uno lo explica el capítulo que lo lista.

Un paquete es una carpeta pequeña, por ejemplo {{dir:package/greetd/}}:

- `Config.in`: la entrada del menú (`BR2_PACKAGE_GREETD`), su texto de ayuda y lo que necesita (`depends on`, `select`).
- `greetd.mk`: la receta. Nombra la versión, de dónde sacar el código fuente (`GREETD_SITE`), la licencia y las dependencias, y termina con una línea que dice qué clase de paquete es (`generic-package`, `cargo-package`...). La receta puede añadir pasos, como hace `osyr-pam-home.mk` con `OSYR_PAM_HOME_BUILD_CMDS`.
- `greetd.hash`: la suma de comprobación del código fuente descargado. Buildroot rechaza una descarga que no coincida.
- A veces, parches (archivos `0001-...patch` en la carpeta del paquete). `llama-cpp-asr` no lleva ninguno: construye solo el servidor, en su propio prefijo `/opt/asr`.

Un paquete cuyo código fuente está en este repositorio usa `SITE_METHOD = local`: {{dir:package/osyr-pam-home/}} construye el archivo en C de su propia carpeta `src/`.

Dos archivos hacen que Buildroot vea las carpetas. {{file:Config.in}} lista el `Config.in` de cada paquete con una línea `source` cada uno, y hay que editarlo a mano cuando se añade un paquete (su primer comentario lo dice). {{file:external.desc}} da nombre al árbol, `OSYR`, de donde sale la variable `BR2_EXTERNAL_OSYR_PATH`. Después, un paquete se activa con una línea `BR2_PACKAGE_..=y` en el defconfig.

## external.mk: cambiar los paquetes propios de Buildroot {#externalmk}

Buildroot lee {{file:external.mk}} después de todas las recetas de paquetes. Primero incluye cada `package/*/*.mk` nuestro, y luego añade opciones a paquetes que Buildroot ya tiene, sin copiarlos. Sus cambios:

- **llama.cpp** (el programa que ejecuta el modelo) se construye con `GGML_CPU_ALL_VARIANTS` y `GGML_BACKEND_DL`: en vez de un programa, entrega una familia de bibliotecas pequeñas, una para cada generación de procesador (AVX1 en un AMD viejo, AVX-512 en un Intel nuevo). Al arrancar, el programa elige la más rápida que el procesador pueda ejecutar. Así una construcción básica sigue siendo rápida. El soporte de Vulkan (tarjeta gráfica) necesita el compilador de shaders `host-shaderc`, que `external.mk` también pide. [[model-server]] explica cómo funciona después el modelo.
- **foot** (el terminal): `FOOT_OSYR_URL_LABELS`, un gancho posterior al parcheo del mismo tipo, aplica los cuatro parches
  de {{dir:board/osyr/patches/foot}}: dos para las etiquetas de salto del modo URL ([[desktop#small]]) y dos para copiar y
  para seleccionar con el ratón ([[desktop#editkeys]]). Un foot construido antes de ellos necesita `make foot-dirclean`.
- **wmenu** (los prompts de arriba de la pantalla): `WMENU_OSYR_KEYMAP` aplica los dos parches de
  {{dir:board/osyr/patches/wmenu}}: uno para que no se cuelgue cuando ya no está el teclado que lo abrió, otro para las
  teclas de edición ([[desktop#editkeys]]). Una construcción anterior necesita `make wmenu-dirclean`.
- **bash**: `BASH_OSYR_SYSTEM_BASHRC` aplica {{dir:board/osyr/patches/bash}}, que hace que todo shell interactivo lea
  `/etc/bash.bashrc`. Va junto con el `BR2_PACKAGE_READLINE_BRACKETED_PASTE` del defconfig; una construcción anterior
  necesita `make bash-dirclean` y `make readline-dirclean`.
- **SQLite** con búsqueda de texto completo (`-DSQLITE_ENABLE_FTS5`), que necesita la búsqueda de documentos y que Buildroot no ofrece.
- **CUPS y SANE** (impresión y escaneo) se recortan tras la instalación: se borran las páginas web, los backends y el demonio de escáner de red, y queda solo la impresión y el escaneo sin controladores.
- **Firmware** para un chip wifi se añade a la lista de Buildroot.

## OSYR Browser: construido aparte y fijado por su hash {#browser}

El navegador de OSYR es **OSYR Browser**, nuestra propia compilación del código fuente de Firefox ESR (las versiones de
soporte largo) de Mozilla, con el nombre y los dibujos de OSYR. No está asociado con Mozilla ni avalado por Mozilla.
Buildroot no lo compila: tiene su propia receta, {{dir:browser-build/}}, y la construcción de la imagen solo instala el
resultado.

- **La receta.** {{file:browser-build/build.sh}} construye dentro de un contenedor. Comprueba la firma OpenPGP de
  Mozilla del código fuente contra una clave fijada, y después el SHA-512; los compiladores que descarga están fijados en
  `browser-build/toolchains.lock`. Los parches de {{dir:browser-build/patches}} y los archivos de
  `browser-build/branding/osyr/` cambian el nombre, los dibujos y algunos valores por defecto. El resultado es un tarball,
  `osyr-browser-<version>-<number>.tar.xz`, y un `.json` que dice de qué se construyó. `browser-build/README.md` tiene los
  detalles y enumera dónde quedan marcas de Mozilla.
- **El paquete.** {{file:package/osyr-browser/osyr-browser.mk}} nombra la versión de Mozilla
  (`OSYR_BROWSER_MOZILLA_VERSION`, 153.9.0esr) y nuestro número (`OSYR_BROWSER_RELEASE`, 4). Buildroot busca los dos
  archivos en su carpeta de descargas y después en `https://ccmai.org/osyr/releases/browser`, y los rechaza si sus
  SHA-256 no coinciden con `osyr-browser.hash`. El navegador va a `/usr/lib/osyr-browser`, sin enlace en `/usr/bin` (lo
  arranca el lanzador de OSYR); `release.json`, la licencia (MPL-2.0) y una nota que dice dónde está el código fuente van
  a `/usr/share/osyr/browser/`.
- **La extensión de Falken.** {{file:package/osyr-browser-ext/osyr-browser-ext.mk}} empaqueta
  `package/falken-browser-ext/firefox/src` y `reader.js` en un solo XPI con
  {{file:package/falken-browser-ext/firefox/pack.py}}, los mismos bytes en cualquier máquina, y lo pone en la carpeta
  `browser/extensions/` del navegador. No depende del paquete del navegador: con una carpeta por paquete, una dependencia
  arrastraría una copia vieja del navegador entero. `falken-browser-ext` ya no es un paquete, solo estas fuentes
  ([[falken-apps#firefox]]).
- **La comprobación.** Después {{file:board/osyr/post-build.sh}} ejecuta {{file:scripts/check-osyr-browser.py}} (paso 8
  de [[build-and-image#postbuild|las comprobaciones]]).

## El overlay y las dos tablas {#overlay}

El **overlay** es una carpeta, `board/osyr/rootfs-overlay/`, que se copia sobre la raíz del sistema nuevo después de instalar todos los paquetes. Un archivo en `rootfs-overlay/etc/foo` se convierte en `/etc/foo`. Casi todo programa, unidad, ajuste y página de OSYR está en el overlay. Por eso los demás capítulos de esta guía muestran esos archivos tal como están en un sistema en marcha.

Dos tablas se encargan de lo que una copia de archivos no puede decir:

- {{file:board/osyr/users.txt}} lista las cuentas y los grupos de la imagen, una línea cada una: nombre, uid, grupo, gid, contraseña, carpeta personal, shell, grupos adicionales. Crea la única persona de la memoria USB, `osyr`, con el número fijo 1000 (un número por debajo de 1000 haría que logind la tratara como cuenta del sistema); el grupo `osyr-people`, número 990, al que se une cada persona del ordenador ([[people-and-homes]]); la cuenta de la pantalla, `osyr-greeter`, sin contraseña, sin carpeta personal y sin shell ([[login-and-session]]); y la cuenta del buscador de wifi, `osyr-wififind`, una cuenta de sistema sin ningún grupo (un archivo de política D-Bus le deja llamar solo a lo que usa), también sin contraseña, carpeta personal ni shell ([[everyday-tools#wififind]]); y `osyr-firefox`, número 971, la cuenta del instalador del navegador de las versiones v0.69.0 a v0.76.0 (ahora el navegador va en la imagen): todavía es dueña de `/home/.osyr/firefox`, que la ranura anterior necesita si el ordenador vuelve a ella. Nadie está en los grupos `audio`, `video` o `render`: la persona que está en la pantalla recibe la tarjeta de sonido, la cámara y la GPU de logind.
- {{file:board/osyr/permissions.txt}} fija propietarios y permisos. La construcción se ejecuta sin root, así que no puede hacer `chown`; la tabla se aplica al empaquetar la imagen. Hace setuid a `unix_chkpwd` (el bloqueo de pantalla lo necesita), mantiene el token de diagnóstico legible solo para las personas (grupo 990), pone la carpeta personal de la persona de la memoria USB en 0700 y **quita el setuid** a los programas que no lo necesitan (`chfn`, `chage`, `newgrp`, el propio BusyBox, `passwd`...). Cada línea lleva su razón. `tests/hardening_cases.py` lee la lista.

{{file:board/osyr/busybox.fragment}} es la misma idea para BusyBox, el pequeño conjunto de órdenes básicas: activa `chpasswd` (el programa del primer arranque fija una contraseña sin ponerla en una línea de órdenes) y `tar` con `-z`, `-j` y `-J`, porque las personas y los modelos escriben primero `tar -czf`.

## post-build.sh: las comprobaciones sobre la raíz terminada {#postbuild}

Buildroot ejecuta {{file:board/osyr/post-build.sh}} cuando la carpeta raíz está completa y antes de empaquetarla. Hace dos trabajos: termina el sistema y **detiene la construcción cuando algo va mal**. Las comprobaciones existen porque cada una atrapó una imagen real construida mal. Más o menos en el orden del script:

1. **Finales de línea y permisos.** Los scripts editados en Windows pueden llegar con finales de línea CRLF, y su primera línea falla entonces. El script quita `\r` de los programas `osyr`, de los archivos de Python del paquete `osyr` y del perfil del shell, y solo después pone el bit de ejecución. En esta pasada se saltan los programas compilados: quitar bytes 0x0d rompió uno en las versiones 0.54 y 0.55. Se borran las carpetas `__pycache__` viejas. También instala `scripts/sign-release.sh` como `/usr/lib/osyr/sign-release.sh` ([[updates#publishing]]). También borra los archivos del antiguo actualizador del navegador (quitado en la v0.77.0) que una carpeta de construcción conservada de una versión anterior aún tendría, porque el overlay se copia sobre el destino sin borrar. Después **detiene la construcción si el antiguo motor del navegador sigue en el destino** (`cog`, `cogctl`, `WPEWebDriver`, `libcog*`, `libwpe*`, `libWPE*` o `wpe-webkit-*` bajo `/usr/bin` o `/usr/lib`). Buildroot no borra los archivos de un paquete quitado de la configuración, así que una carpeta de construcción hecha antes de la v0.77.0 no se puede reutilizar: la primera construcción parte de un destino limpio (`make clean` y luego `make`).
2. **Los archivos de shell de cada persona.** Copia `usr/share/osyr/skel/` a `/home/osyr` (la persona de la memoria USB) y a `/etc/skel` (con lo que empieza la carpeta personal de cada persona nueva). Se detiene si falta `/etc/skel/.bash_profile`. Mira [[install-and-first-start]].
3. **Las variantes de procesador de llama.cpp** se mueven a `/usr/lib/ggml`, donde las busca el programa. Si no encuentra ninguna, avisa de que hay que revisar `external.mk`.
4. **Los modelos** (mira [[build-and-image#models|Modelos]]). Se comprueba el modelo de voz: el script lee los nombres de archivo y las sumas SHA-256 fijados en `scripts/download-model.sh` y copia los dos archivos a `/usr/share/osyr/models/stt`. Si falta uno o tiene una suma equivocada, la construcción se detiene, porque una imagen sin ellos no puede escuchar en absoluto. `OSYR_NO_STT=1` construye una imagen de desarrollo sin ellos, con un aviso.
5. **SQLite tiene FTS5.** Si la biblioteca no tiene `fts5vocab`, la construcción se detiene.
6. **systemd se construyó con ACL.** La comprobación busca ` +ACL ` en la biblioteca de systemd y la regla `uaccess` en `73-seat-late.rules`. Sin ellas nadie tiene sonido, cámara ni GPU. Si no, la construcción se detiene.
7. **Sin copias viejas** de ningún paquete reconstruido: ejecuta `scripts/per-package-stale.py` y se detiene si falla.
8. **OSYR Browser está completo.** Si el navegador está activado, el script vuelve a dejar `/usr/lib/osyr-browser` como el paquete desempaquetado (el paso RPATH de Buildroot había reescrito una biblioteca), conservando el XPI de Falken, y ejecuta {{file:scripts/check-osyr-browser.py}}. La construcción se detiene si la carpeta no es exactamente eso; si falta una biblioteca o una versión de símbolo que el navegador necesita (también las que solo carga en marcha, para imagen, sonido y vídeo); si la extensión, `release.json`, el archivo de políticas o el manifiesto de mensajería nativa faltan o no concuerdan con el resto; o si el módulo PKCS#11 del llavero no está configurado.
9. **`/home` solo contiene `osyr`.** El `/home` del destino solo puede contener la carpeta de la persona de la memoria USB. Cualquier otra cosa es un resto (un programa de pruebas escribió una vez una carpeta suelta ahí y acabó en una imagen), y la construcción se detiene nombrándola. La comprobación solo mira; no borra nada (`tests/buildchecks_cases.py`). La misma comprobación detiene la construcción ante una entrada inesperada en la raíz del destino (una carpeta suelta como un `/h` vacío, u oculta; solo se permite lo que ponen Buildroot y este árbol) y ante cualquier carpeta `/run/user`, porque la carpeta de sesión de nadie se incluye en la imagen.
10. **Las carpetas de fuentes se fechan ahora**, para que la caché de fuentes de cada persona se lea de nuevo tras una actualización.
11. **La versión.** Lee la entrada más reciente de `web/changelog.html` (por ejemplo `v0.60.0`). Si el commit lleva una etiqueta `v*` con un número distinto, la construcción se detiene: hay una sola fuente de verdad. Escribe la versión, el commit, la fecha y si el árbol estaba limpio (`DIRTY=`) en `/etc/osyr/build-info`, y pone el nombre y la versión de OSYR en `os-release`. El actualizador de código parte de ese commit ([[updates]]).
12. **El token de diagnóstico.** Si existe `local/diag.token` (no está en git) se instala; si no, se crea un archivo vacío y el script avisa de que no se pueden subir informes.
13. **Sonido.** Enlaces que arrancan PipeWire (el servidor de sonido) con la sesión de cada persona, y el viejo demonio PulseAudio apagado.
14. **Servicios y seguridad.** Activa el servicio del modelo, la limpieza de archivos de linger, `cron` y los servicios de red y Bluetooth; enmascara el socket de impresión (se encontró abierto en una prueba); hace que `/etc/resolv.conf` apunte a systemd-resolved; escribe una regla de cortafuegos para que solo Avahi pueda enviar mDNS; deja SSH solo con claves y sin inicio de sesión de root, por si alguna vez se activa (está apagado); y se asegura de que `sudo` lea `/etc/sudoers.d`.
15. **GRUB.** Borra el `grub.cfg` genérico de Buildroot, que confundía la búsqueda del nuestro.
16. **Las opciones del kernel.** Copia las líneas `CONFIG_` del kernel construido a `/usr/share/osyr/kernel.config`, para que una actualización o una vuelta atrás pueda rechazar un sistema cuyo kernel no puede abrir las carpetas personales cifradas ([[updates]]).
17. **GRUB para el disco interno.** Con `grub-mkimage` construye un segundo GRUB, para BIOS y para UEFI, que busca `/osyr/grub/grub.cfg` en vez del `/boot/grub/grub.cfg` de la memoria USB. Acaban en `/usr/lib/osyr/boot`, y `osyr-install` los copia al disco. Con una memoria USB y un disco instalado conectados a la vez, cada uno arranca su propio sistema. Mira [[boot-and-slots]] e [[install-and-first-start]].

## Modelos descargados al construir {#models}

Un ordenador sin red debe tener igualmente un asistente, así que los modelos van **dentro de la imagen**. Son demasiado grandes para git (`.gitignore` los deja fuera), por eso viven en la carpeta {{dir:models/}}, donde solo se sigue un `.gitkeep`.

{{file:scripts/download-model.sh}} (`make model`) la llena:

- el modelo de lenguaje, Qwen3.5-4B en Q4_K_M, y su archivo de visión, guardado como `Qwen3.5-4B-mmproj-F16.gguf`, desde Hugging Face;
- el modelo de reconocimiento de voz, Cohere Transcribe 2.0 Nano: el decodificador (Q4_K_M, 54 MB) y el codificador de audio (`mmproj-...Q8_0.gguf`, 383 MB) en `stt/`, fijados a un commit del repositorio de ggml-org y comprobados con SHA-256;
- el modelo de embeddings para la búsqueda de documentos (`embed/granite-embedding-107m-multilingual-Q8_0.gguf`);
- una voz de Piper para cada uno de los siete idiomas, en `piper/<idioma>/`, elegidas con licencias que permiten cualquier uso.

Su función `get` se salta un archivo que ya está, reanuda con `curl -C -` y, cuando tiene una suma de comprobación (`sha256`), borra la descarga si no coincide. Las voces de Piper llevan sus sumas en la lista `PIPER_VOICES`.

La imagen incluye **un** modelo de agente: el que `etc/osyr/llama.conf` nombra en `MODEL=` y `MMPROJ=`. En este commit es el `Qwen3.5-4B-osyr-p5-Q4_K_M.gguf` ajustado, que `make model` no descarga (viene de las tandas de entrenamiento). Si el modelo nombrado no está en `models/`, `post-build.sh` copia los archivos `.gguf` que encuentre y muestra un aviso, y el servicio del modelo elige uno por sí mismo. El modelo del agente es la parte más grande de la imagen. Mira [[model-server]].

## Copias viejas en las carpetas por paquete {#stale}

Con una carpeta por paquete, cada paquete se construye en una copia de sus dependencias. Cuando Buildroot reconstruye una biblioteca, renueva la carpeta de esa biblioteca, pero todo paquete que depende de ella conserva la copia **vieja**. Al final Buildroot mezcla todas las carpetas en la raíz final, en orden alfabético, así que la copia vieja del último paquete puede ganar. Esto pasó: SQLite sin FTS5 se entregó en dos versiones; y systemd se reconstruyó con soporte de ACL, pero la imagen tomó la copia vieja que otros 59 paquetes aún tenían, así que la imagen de pruebas no tenía micrófono ni cámara.

{{file:scripts/per-package-stale.py}} lo detecta. Lee la lista de archivos instalados de cada paquete y, por cada archivo que instaló exactamente un paquete, lo compara con la copia que hay en la carpeta de cada otro paquete. Un archivo distinto, o una cosa de otra clase, es viejo. Imprime cada uno y termina con 1. Con `--fix` sustituye el archivo viejo por el del propietario (como un archivo nuevo: las carpetas comparten archivos con enlaces duros, y escribir a través de uno cambiaría los demás). Nunca escribe a través de un enlace que salga de la carpeta. Comprueba solo el destino, porque solo el destino llega a la imagen. Tras `--fix`, ejecuta `make` otra vez.

## Liberar espacio en disco {#guard}

Una construcción completa usa unos 80 GB, y el disco se llenó una vez a mitad de una construcción. {{file:scripts/disk-guard.sh}} se ejecuta antes de cada `make`:

1. Borra lo que se puede volver a hacer y ya no se usa: carpetas de construcción de paquetes que ya no existen o cambiaron de versión (se encuentran con `show-info` de Buildroot), imágenes más antiguas en `build/` que no son ni la publicada ni la actual, copias de versiones anteriores salvo la última, copias web viejas salvo las tres últimas, y las carpetas de trabajo de una conversión de VirtualBox interrumpida.
2. Exige espacio libre: `OSYR_MIN_FREE_GB`, 30 GB cuando existe `build/output/build`, 100 GB para una construcción desde cero. Si hay menos, la construcción no empieza y el script lista los elementos más grandes.

`make prune` ejecuta solo el paso 1.

## La construcción semanal {#weekly}

*Novedad de la v0.72.0: es un programa del proyecto, no está en la imagen y nada de la imagen depende de ello.* Dos programas se ejecutan en el servidor de construcción, como unidades de usuario de la cuenta de construcción (unidades en {{dir:scripts/weekly/}}; nada las instala, `docs/WEEKLY-BUILD.md` dice cómo activarlas y desactivarlas). No forman parte de la imagen. El diseño está en ese documento; esto es el mapa del código.

- {{file:scripts/weekly-review.py}} se ejecuta cada día a las 06:00 (`osyr-weekly-review.timer`). Para cada paquete de la imagen y para lo que OSYR fija fuera de Buildroot (el propio Buildroot, el kernel, OSYR Browser, los modelos) obtiene la versión con el propio `make show-info` de Buildroot en una carpeta de trabajo, la versión más nueva de origen y los CVE conocidos, y escribe `review.json` y `review.txt` en `~/.local/state/osyr-weekly`. Solo lee el árbol. Con `--mail-on-change` manda correo solo cuando algo nuevo necesita atención.
- {{file:scripts/weekly-build.py}} se ejecuta los domingos a las 23:00 (`osyr-weekly-build.timer`). Por sí mismo aplica solo actualizaciones **seguras**: una versión de mantenimiento de Buildroot de la misma serie cuya etiqueta git firmada se verifica con las claves listadas en {{file:scripts/weekly/trusted-signers.txt}} y cuyo árbol nuevo no cambia ninguna opción, paquete, licencia ni hash en que nos apoyamos, y un nivel de parche del kernel cuyo sha256 sale de la lista firmada de kernel.org. Todo lo demás solo se informa como «necesita a una persona». Trabaja en una rama `weekly-YYYYMMDD`, construye, arranca la imagen en QEMU y manda el informe por correo. Si algo falla, devuelve la carpeta de construcción al último commit bueno. Nunca publica, firma, sube ni fusiona.
- **OSYR Browser** es la tercera clase de actualización segura: una versión ESR más nueva con el mismo número mayor, o
  un cambio en `browser-build/`. El trabajo del domingo lo construye primero, en un contenedor sin root
  ({{file:scripts/weekly/osyr-weekly-browser.service}}), y después confirma la versión nueva y sus SHA-256 en
  `package/osyr-browser/`. Una serie mayor nueva, o una versión que no está en `toolchains.lock`, espera a una persona.
  Cuando no se puede construir el navegador, la imagen conserva el anterior y el informe lo dice.
- {{file:scripts/weekly-guard.py}} es la pieza pequeña a la que llama el resto del repositorio: dice si la construcción semanal tiene la carpeta de construcción (un bloqueo en la carpeta de estado, y el archivo `build/WEEKLY-BUILD-RUNNING`, que se queda cuando una ejecución muere). `scripts/publish.sh` lo llama para `img`, `vbox` y `hyperv` ([[updates#publishing]]) y `tests/run.py` para `vm`, `install` y `all` ([[tests-and-bench#qemu]]); ambos se detienen con el motivo cuando sale con 1. La comprobación de arranque de la propia construcción semanal pasa la ficha de la ejecución (`OSYR_WEEKLY_TOKEN`), que la marca lleva.

:::why
Una construcción desde cero tarda horas y reescribe `build/output`, la carpeta que también usan el script de publicación y las pruebas de la imagen. Un bloqueo y una marca visible hacen de «nadie más usa la carpeta mientras tanto» una regla del código y no una costumbre, y una ejecución que murió deja la marca, de modo que la carpeta no se da por buena hasta que una persona la haya mirado.
:::

## post-image.sh y genimage: la imagen {#image}

Al final, Buildroot tiene el archivo raíz ext4 (`rootfs.ext4`) y ejecuta {{file:board/osyr/post-image.sh}}. Este prepara la partición de arranque y luego llama a la herramienta `genimage` de Buildroot con {{file:board/osyr/genimage.cfg}}:

- La partición de arranque contiene el GRUB de Buildroot para UEFI, el kernel `bzImage` y el `grub.cfg` de OSYR con `@ROOT@` sustituido por `PARTUUID=a105a105-02` (la firma del disco más la partición 2). El `grub.cfg` se escribe en **dos sitios**, `/boot/grub/` para BIOS y `/EFI/BOOT/` para UEFI: con solo el de Buildroot, UEFI daba pantalla negra.
- `genimage.cfg` hace una imagen de disco que arranca tanto en BIOS como en UEFI (híbrida): el primer sector de GRUB (solo sus primeros 440 bytes, para no tocar la firma del disco ni la tabla de particiones), luego el núcleo de GRUB en el hueco anterior a la primera partición, una partición FAT de 64 MB `OSYR_EFI` (tipo 0xEF) a 1 MB, y la raíz ext4 como partición 2.

El resultado es `build/output/images/osyr.img`. Lo que hace `grub.cfg` al arrancar está en [[boot-and-slots]]. Publicar la imagen y firmarla es otro trabajo ([[updates]]); también lo es el appliance de VirtualBox, que hace `scripts/publish.sh`.

:::why
Todo lo que se puede comprobar durante la construcción se comprueba allí, y la construcción se detiene. Una imagen mal hecha de forma silenciosa (sin búsqueda de texto completo, sin sonido, con una copia vieja de una biblioteca) es mucho más cara de encontrar en un ordenador que de rechazar aquí. La mayoría de las comprobaciones de `post-build.sh` llevan un comentario con el fallo que las causó.
:::
