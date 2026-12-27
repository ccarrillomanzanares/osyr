---
id: boot-and-slots
title: El arranque, GRUB y las dos ranuras del sistema
short: Arranque y ranuras A/B
summary: Lo que se ejecuta entre el botón de encendido y el inicio de sesión: GRUB eligiendo la ranura A o B, el kernel, systemd y los servicios que preparan el disco y el estado de la máquina.
commit: 27f25347
---

## Por qué existe esta pieza {#why}

Entre el botón de encendido y la pantalla de entrada, un ordenador pasa por varios programas, cada uno de los cuales arranca el siguiente: el firmware, un **cargador de arranque** ([[glossary#grub|GRUB]]), el kernel de Linux y **systemd**, el programa que arranca cada servicio. OSYR cambia tres cosas de esta cadena, y cada una tiene su propio código:

- **Dos copias del sistema.** Una actualización nunca debe dejar el ordenador sin poder arrancar. Por eso un disco instalado tiene dos sistemas completos, la **ranura A** y la **ranura B**. Uno es el «bueno» y el otro recibe la actualización. GRUB elige cuál arrancar, y una versión nueva se prueba **una vez** antes de fiarse de ella.
- **Sin initramfs.** Muchos sistemas Linux arrancan un pequeño primer sistema (un *[[glossary#initramfs|initramfs]]*) que encuentra el disco y lo desbloquea. OSYR no tiene ninguno: el propio kernel monta la raíz. Por eso la raíz no puede estar cifrada, y todo lo que debe ser privado (las claves del wifi, el journal) se traslada a `/home`, que sí está cifrada, después del arranque.
- **Una imagen para cada memoria USB y cada disco.** Se usan los mismos archivos en la memoria USB y en un disco instalado. La memoria USB crece hasta llenar el dispositivo, y el disco tiene su propia disposición.

Este capítulo explica el código de esas tres cosas. Quién llena una ranura (la actualización) está en [[updates]]; cómo se hace el disco en primer lugar está en [[install-and-first-start]]; el camino entero en orden, como pasos, está en [[when-you-press-power]].

## Los dos discos: memoria USB e instalado {#layouts}

| | Memoria USB (y la OVA) | Disco instalado |
| --- | --- | --- |
| Partición 1 | partición de arranque FAT: GRUB para UEFI, `boot/bzImage` (el kernel), `boot/grub/grub.cfg` | ESP, FAT32, 256 MB: `EFI/BOOT/BOOTX64.EFI`, `osyr/grub/grub.cfg`, `osyr/grub/grubenv` |
| Partición 2 | el sistema (ext4) | raíz **A** (ext4) |
| Partición 3 | ninguna | raíz **B** (ext4) |
| Partición 4 | ninguna | `/home`, cifrada con LUKS2 salvo que la persona haya elegido no hacerlo |
| Dónde está el kernel | en la partición 1 | dentro de cada raíz, como `/boot/bzImage` |
| Inicio de sesión | automático, como la persona `osyr` | siempre con contraseña ([[login-and-session]]) |

La memoria USB la construye [[build-and-image]]; el disco instalado lo hace `osyr-install` ([[install-and-first-start]]). El código que necesita saber en cuál de los dos se ejecuta busca `/etc/osyr/install.conf`, un archivo que solo escribe `osyr-install`.

## GRUB: tres archivos pequeños {#grub}

GRUB se construye dos veces, y las dos construcciones difieren solo en el archivo que buscan para encontrar su propio disco:

- {{file:board/osyr/grub-embed.cfg}} va incorporado al GRUB de la memoria USB. Busca el archivo `/boot/grub/grub.cfg` y fija `prefix` en esa carpeta.
- {{file:board/osyr/grub-embed-disk.cfg}} va incorporado al GRUB del disco instalado. Busca `/osyr/grub/grub.cfg` en su lugar.

Los nombres distintos son a propósito: con una memoria USB y un disco instalado conectados a la vez, cada uno arranca su propio sistema y no se confunden. El GRUB del disco lo hace `post-build.sh` (mira [[build-and-image#postbuild]]). «Incorporado» significa que el texto es parte del propio programa GRUB, así que GRUB sabe dónde mirar antes de poder leer ningún disco.

En la memoria USB, el menú es {{file:board/osyr/grub.cfg}}. `post-image.sh` sustituye `@ROOT@` por `PARTUUID=a105a105-02` (la firma del disco y la partición 2). Tiene `timeout=0` y un menú oculto: el ordenador arranca de inmediato. Su comentario dice que se mantenga pulsada la tecla Shift para ver el menú. Hay dos entradas: «OSYR» (`quiet loglevel=3`, con la consola tanto en el puerto serie como en la pantalla) y «OSYR (recovery)», que arranca `systemd.unit=rescue.target`, un modo de texto mínimo.

## Las ranuras: slots.py {#slots}

En el disco instalado el menú no es un archivo fijo. Lo **escribe el código**: la función {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}} de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py}} devuelve el texto, y tanto `osyr-install` (la primera vez) como `osyr update image` (después) lo ponen en `osyr/grub/grub.cfg` en la [[glossary#esp|ESP]]. Recibe la firma del disco y los UUID de las dos raíces.

El estado que GRUB guarda entre arranques está en un archivo pequeño a su lado, `grubenv` (1024 bytes, el «bloque de entorno» de GRUB). Tiene dos variables:

| Variable | Significado |
| --- | --- |
| `slot=a` o `b` | la raíz **buena**: la que siempre arranca |
| `try=a` o `b` | arrancar esta **otra** raíz **una vez**: la recién actualizada. Vacía casi siempre. |

Lo que hace el `grub.cfg` generado en cada arranque, en orden:

1. Fija `default="0"` y `fallback="1"`, un menú oculto con `timeout="0"`.
2. `load_env` lee `slot` y `try` de `grubenv`. Empieza con la ranura buena.
3. Si `try` no está vacía, arranca esa ranura en su lugar y **vacía `try` enseguida** (`save_env`), antes incluso de cargar el kernel. Así la versión nueva se prueba exactamente una vez.
4. Fija las variables de la raíz elegida: `PARTUUID=<firma>-02` para A o `-03` para B, y la otra como «anterior».
5. La entrada de menú 0, «OSYR», encuentra la raíz elegida por el UUID de su sistema de archivos, carga el `/boot/bzImage` de esa raíz y lo arranca con `root=PARTUUID=...`, `rootwait rw`, `panic=10`, `quiet loglevel=3`. Si la entrada 0 ni siquiera se puede cargar, GRUB pasa a la entrada `fallback`, la 1, «OSYR (previous version)» («versión anterior»), que es la otra raíz. La entrada 2 es «OSYR (recovery)».

`panic=10` hace que el kernel se reinicie diez segundos después de un fallo grave, de modo que una versión nueva que entre en pánico no cuelgue el ordenador: el arranque siguiente, con `try` ya vaciada, vuelve a la ranura buena.

Cómo una versión nueva pasa a ser la buena es trabajo de la actualización. El comentario al principio de `slots.py` lo dice en un solo sitio: `osyr-boot-ok` convierte `try` en `slot` cuando la persona ha iniciado sesión y ha arrancado el escritorio; si algo falla antes (el kernel no carga, pánico, modo de emergencia, ningún escritorio tras el inicio de sesión, un reinicio), el arranque siguiente vuelve a `slot`. Eso se explica en [[updates]] y [[when-power-fails-during-update]]. Hay una última red de seguridad en los archivos de este capítulo: {{file:board/osyr/rootfs-overlay/etc/systemd/system/emergency.service.d/osyr-fallback.conf}} ejecuta `osyr update image fallback` antes del modo de emergencia de systemd. Si era un arranque de prueba, lo dice, espera diez segundos y reinicia en la versión anterior.

Las demás funciones de `slots.py` son las pequeñas herramientas que usa la actualización:

| Función | Qué hace |
| --- | --- |
| `grubenv(slot, try_)` y `read_grubenv` | hacen y leen el bloque de 1024 bytes (una línea de cabecera, las dos variables y luego relleno con `#`) |
| `write_grubenv` | escribe **en el sitio**, sobre los mismos bloques del archivo, porque el propio `save_env` de GRUB escribe sobre los bloques del archivo (la docstring: «same blocks») |
| `running()` | dice qué ranura está en marcha ahora: lee `root=PARTUUID=<firma>-02` o `-03` de `/proc/cmdline`. Lanza `SlotError` en la memoria USB, o si el disco no es el que se instaló (`DISK_ID` en `install.conf`) |
| `part(sig, n)` | el dispositivo de la partición *n* de ese disco, por PARTUUID. Si faltan los enlaces de udev (modo de emergencia), lee la firma del disco, 4 bytes en el desplazamiento 440 de cada disco |
| `other(slot)` | la otra letra |

:::why
`grubenv` es un único archivo pequeño de tamaño fijo, 1024 bytes, que GRUB lee y que el propio GRUB reescribe (`save_env`, para vaciar `try`). Un cambio de ranura son, por tanto, solo dos variables, y una actualización a medio escribir no puede hacer que un sistema a medio escribir sea el bueno: `slot=` solo se cambia después de un inicio de sesión real (`osyr-boot-ok`) o con un `keep` o una vuelta atrás explícitos, nunca por la copia de archivos.
:::

## growroot: la memoria USB ocupa todo el dispositivo {#growroot}

`osyr.img` es pequeña: una partición de arranque de 64 MB y una raíz de 7 GB. Una memoria de 32 o 64 GB desperdiciaría el resto, y la carpeta personal de la persona y la caja ([[the-box]]) viven dentro de esa raíz. Por eso, en cada arranque, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-growroot.service}} ejecuta {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-growroot}}, que llama a `main()` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/growroot.py}}. La unidad se ejecuta después de montar la raíz en lectura y escritura y antes de que empiecen las sesiones de usuario, y `multi-user.target.d/10-osyr-growroot.conf` hace que el target la quiera.

El código está hecho para ser seguro, porque reescribe la tabla de particiones del disco desde el que se ejecuta. Todo está en `plan()`, una función que decide a partir de lo que hay y no hace entrada ni salida. **No hace nada** salvo que todo esto sea cierto:

- la raíz es la partición 2 de un disco con tabla MBR cuyo id es el propio de la imagen, `0xa105a105` (`USB_DISK_ID`; el instalador da a cada disco uno aleatorio), con exactamente dos particiones: la ESP (tipo `ef`) primera y la raíz (tipo `83`) última;
- no hay `/etc/osyr/install.conf`, así que no es un disco instalado;
- el dispositivo tiene al menos 64 MiB más que la partición (`MIN_GAIN`): nunca encoge nada;
- el dispositivo es sincero sobre su tamaño. Algunas memorias USB falsas dicen tener 64 GB, guardan 8 GB y devuelven al principio lo que no pueden almacenar. `repeats()` lee 4 KiB en 8, 16, 32 GiB... y compara cada lectura con los primeros 4 KiB del disco. Si alguna es igual, o falla una lectura, la memoria **no se agranda**, porque crecer hacia el espacio replegado escribiría encima de su comienzo.

Cuando todo va bien, el plan tiene hasta tres pasos, en este orden: `write_table` (la partición conserva su comienzo, solo se mueve su final, con `sfdisk`), `tell_kernel` (se le dice al kernel el nuevo tamaño de una partición montada con la llamada `BLKPG`) y `resize2fs` (ext4 crece estando montado). Cada paso mira lo que hay de verdad, no una marca, así que un arranque que se cortó a medias lo termina el siguiente. Una línea va al journal diciendo lo que encontró e hizo. Si falla, la unidad termina con un error.

## El estado privado: privstate.py {#privstate}

En un disco instalado solo `/home` está cifrada; la raíz es una copia sin cifrar de la imagen pública. Pero el sistema escribe algunas cosas personales bajo `/var`: las contraseñas del wifi (`iwd`), las claves de emparejamiento de Bluetooth, los crontabs, el journal y el prompt guardado del modelo local, que contiene las notas de memoria de la persona. Si se dejaran en su sitio quedarían en claro en la raíz.

El diseño: cada una de esas carpetas vive en un **almacén**, `STORE = /home/.osyr-state`, una carpeta de root (modo 0700) en el volumen cifrado. En cada arranque el servicio hace **montaje enlazado** de cada una en su lugar habitual (un *[[glossary#bind-mount|montaje enlazado (bind mount)]]* hace que la misma carpeta aparezca en una segunda ruta). Los programas no lo notan. `PLACES` las lista:

| Lugar | Nombre en el almacén |
| --- | --- |
| `/var/lib/iwd` | `iwd` |
| `/var/lib/bluetooth` | `bluetooth` |
| `/var/spool/cron` | `cron` |
| `/var/log/journal` | `journal` |
| `/var/cache/private/osyr-llama` | `llama-cache` |

El almacén tiene además una carpeta `homekeys`, de root con 0700, para las claves de cada persona ([[people-and-homes]]).

La unidad {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-private-state.service}} arranca el programa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}, que llama a `main()` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}. Su orden importa, y está escrito en la unidad: **después** de que `/home` esté abierta, **antes** de que el journal pase de `/run` a `/var/log/journal`, y antes de `iwd`, `bluetooth`, `crond` y `osyr-llama`. Al apagar, se detiene después de esos y desmonta, para que `/home` pueda cerrarse. Se pone `RefuseManualStop=yes` porque detenerla a mano quitaría las claves del wifi y el journal de debajo de servicios en marcha. La quiere `sysinit.target` mediante un archivo drop-in (mira la sección «Drop-ins y el preset» más abajo).

No pasa nada en la memoria USB ni en una instalación sin cifrar: el `ExecCondition` de la unidad ejecuta `osyr-private-state --check`, que solo tiene éxito si `install.conf` dice `ENCRYPTED=yes` (`encrypted()`).

Lo que hace `setup()` con cada lugar:

1. Si `/home` no está montada, o el almacén no es una carpeta real de root sin acceso para otros, no hace nada y lo dice. `store_problem()` también repara el modo.
2. Si el lugar ya es un montaje del mismo dispositivo, se deja (ya hecho). Si hay otra cosa montada allí, se deja en paz y se cuenta como fallo.
3. Si el lugar en la raíz aún tiene archivos en claro (el primer arranque de una instalación hecha antes de esta función, o tras volver a un sistema más antiguo), `place_one()` los copia primero **al** almacén: en una carpeta nueva, escrita en disco (`os.sync()`), renombrada a su sitio, y solo entonces se vacía la copia en claro. Si se detiene a medias, el arranque siguiente hace el resto.
4. Si el almacén ya tiene la carpeta pero la raíz también tiene archivos, se añade lo que le falta al almacén y no se sustituye nada del almacén. Si algún archivo difiere, también se guarda la copia en claro entera junto a la carpeta del almacén, como `<nombre>.from-clear-<fecha>-<hora>`. Luego se quita la copia en claro de la raíz.
5. Hace el montaje enlazado y luego vuelve a montar con `nosuid,nodev,noexec` (`BIND_OPTIONS`). Si journald ya escribe en `/var/log/journal` (el servicio arrancó tarde), primero le pide a journald que suelte esa carpeta (`journalctl --relinquish-var`) y que vuelva a volcar después.

Cuando se movió algo, `mark_other_slot()` escribe la letra de la otra ranura en `/var/lib/osyr/private-state-other-slot`, para que `osyr security status` pueda decir que la otra ranura aún puede tener copias en claro ([[security-hardening]]). Los fallos se dicen en el journal, se cuentan y nunca detienen el arranque.

El instalador usa `fill()` para hacer el almacén con el sistema de la memoria USB antes del primer arranque, de modo que nada delicado toque nunca el disco en claro ([[install-and-first-start]]). Los lugares que ningún servicio ha creado todavía se crean antes, y la carpeta del journal y los prompts guardados del modelo llegan vacíos ([[install-and-first-start#steps]]).

## zram: memoria comprimida {#zram}

El modelo se lleva la mayor parte de la memoria de un ordenador de 8 GB, y no hay partición de intercambio. Sin ayuda, cuando se llena la memoria, el sistema se congela o el kernel mata algo. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-zram}} (`start`/`stop`, llamado por {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-zram.service}}) crea **zram**: espacio de intercambio que vive en la RAM y está comprimido (unos 2 a 1), de modo que la memoria poco usada se comprime en vez de perderse. El script carga el módulo `zram`, fija el tamaño en **la mitad de la memoria, como máximo 8 GiB**, ejecuta `mkswap` y `swapon -p 100`. No hace nada si existe `/etc/osyr/zram.disable`. {{file:board/osyr/rootfs-overlay/etc/sysctl.d/90-osyr-zram.conf}} fija `vm.swappiness = 150` y `vm.page-cluster = 0`: usarlo pronto y de página en página, porque comprimir en RAM es más barato que leer un disco. La unidad se ordena antes de `swap.target` y de `osyr-llama.service`. Un comentario en ella recoge un error real: ponerle `After=local-fs.target` una vez creó un bucle en el orden de arranque, y systemd dejó caer el montaje de `/tmp`.

## La etiqueta de versión {#version-sync}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-version-sync.service}} ejecuta `osyr version --sync` en cada arranque. Un sistema puede actualizarse solo con código ([[updates]]), y entonces la versión escrita en `/etc/osyr/build-info` y en `os-release` debe seguir al código que hay de verdad. El `-` antes de la orden significa que un fallo es solo un aviso en el journal y nunca hace fallar el arranque.

## Drop-ins y el preset {#dropins}

Dos mecanismos de systemd importan para cómo arrancan los servicios.

**Drop-ins.** Una actualización de código entrega *archivos*, pero no los enlaces que crea `systemctl enable`. Así que un servicio que tiene que arrancar en un sistema ya instalado se pide mediante un pequeño archivo en una carpeta `*.target.d/`, que es un archivo normal:

| Archivo | Efecto |
| --- | --- |
| `sysinit.target.d/10-osyr-private-state.conf` | `Wants=osyr-private-state.service` |
| `multi-user.target.d/10-osyr-growroot.conf` | `Wants=osyr-growroot.service` |
| `multi-user.target.d/10-osyr-factory-check.conf` | `Wants` de la comprobación de la contraseña de fábrica ([[install-and-first-start]]) |
| `multi-user.target.d/10-osyr-bt-note.conf` | `Wants=osyr-bt-note.service`, el registro del adaptador Bluetooth en cada arranque ([[everyday-tools#net-bt]]) |
| `emergency.service.d/osyr-fallback.conf` | el plan de reserva descrito en «Las ranuras» |

**El preset.** {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}} le dice a systemd qué servicios están activados de forma predeterminada. Desactiva `sshd` (la persona de la memoria USB tiene una contraseña muy conocida), los servicios de sistema de [[glossary#pipewire|PipeWire]] (funcionan por persona) y el servicio propio de CUPS (arranca desde su socket cuando un programa lo pide). Activa el cortafuegos, el perfil de energía y el límite de potencia del procesador ([[diagnostics#power-limit]]), la sincronización de versión, la comprobación diaria de actualizaciones, `osyr-boot-ok`, `osyr-boot-rearm` ([[updates#trial]]), la comprobación de la contraseña de fábrica, [[glossary#zram|zram]], la vigilancia de errores de disco (`osyr-diskwatch`), el buscador de wifi (`osyr-wififind`, [[everyday-tools#wififind]]), la guardia del modelo y los dos sockets proxy que arrancan los servidores de visión y de [[glossary#embedding|embedding]] cuando se usan ([[model-server]]), el temporizador del barrido de claves de carpeta personal y la fusión de cuentas ([[people-and-homes]]), la comprobación diaria del otro navegador ([[the-box#other-browser]]), Avahi y el socket de CUPS.

## Lo que no se hace {#limits}

- La raíz **no está cifrada**. Es una copia de una imagen pública; no contiene nada personal, porque el estado personal se traslada a `/home`. La forma de cifrarla también necesita un initramfs y es un plan, no código.
- El kernel y GRUB no se verifican al arrancar: nada comprueba que sean los que se instalaron.
- `grubenv` es un archivo normal en la ESP, legible por root, y cualquiera con root puede cambiar qué ranura arranca.
