---
id: when-you-press-power
title: Qué ocurre cuando pulsas el botón de encendido
summary: Del firmware a la pantalla de entrada, paso a paso: GRUB, el kernel, systemd, el /home cifrado, el estado de la máquina y el inicio de sesión en tty1.
commit: 1bdfbf54
---

Este recorrido sigue un arranque del ordenador, desde el botón de encendido hasta la pantalla de entrada. Hay dos casos, y los
pasos dicen de cuál hablan: **la memoria USB** y **un disco instalado** (que puede tener un `/home` cifrado).
Cada paso nombra el programa en negrita. Las piezas se explican en [[boot-and-slots]] y
[[install-and-first-start]]; el último paso pasa el relevo a [[when-you-log-in]].

## Firmware y GRUB {#grub}

1. El **firmware** (BIOS o UEFI) busca algo que arrancar. En un ordenador con BIOS lee el primer sector del disco,
   que contiene el comienzo de [[glossary#grub|GRUB]] (`boot.img`), y este carga el núcleo de GRUB desde el hueco justo antes de la partición 1. En un ordenador
   con UEFI arranca `EFI/BOOT/BOOTX64.EFI` desde la partición FAT. La imagen tiene ambos, así que la misma memoria USB funciona en cualquiera de los dos
   ([[build-and-image#image]]).
2. **GRUB**, el cargador de arranque, encuentra sus propios archivos con el texto que lleva incorporado. El GRUB de la memoria USB busca
   `/boot/grub/grub.cfg` ({{file:board/osyr/grub-embed.cfg}}); el GRUB del disco instalado busca `/osyr/grub/grub.cfg`
   ({{file:board/osyr/grub-embed-disk.cfg}}), de modo que nunca se mezclan cuando están conectados los dos.
3. En la **memoria USB**, GRUB lee {{file:board/osyr/grub.cfg}}. El menú está oculto y el tiempo de espera es 0, así que arranca la entrada «OSYR»
   enseguida: el kernel `/boot/bzImage` de la primera partición, con `root=PARTUUID=a105a105-02`.
4. En un **disco instalado**, GRUB lee el `grub.cfg` que escribió {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}.
   Lee `slot` y `try` de `grubenv`. Si `try` tiene valor, usa esa ranura **y borra `try` de inmediato**, de modo que una versión nueva
   del sistema se prueba solo una vez. Luego carga `/boot/bzImage` de la raíz elegida (A o B) con
   `root=PARTUUID=<firma>-02` o `-03`, y `panic=10`. Si esa entrada no puede cargarse, GRUB pasa a la otra raíz.

## El kernel {#kernel}

5. Arranca el **kernel de Linux**. OSYR no tiene [[glossary#initramfs|initramfs]], así que los controladores necesarios para encontrar el disco (SATA, NVMe, USB, ext4) están
   integrados en el propio kernel ([[build-and-image#kernel]]). Espera al dispositivo nombrado por `root=` (`rootwait`), lo monta
   en lectura y escritura y arranca **systemd** como primer programa.

## systemd levanta la máquina {#systemd}

6. **systemd** lee los archivos de unidad y el preajuste {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}}.
   La mayor parte de lo que sigue arranca en paralelo; solo el orden escrito en las unidades es fijo.
7. **En un disco instalado cifrado**, el `cryptsetup` de systemd lee `/etc/crypttab`. **Pide la frase de arranque** en la
   consola (o la [[glossary#recovery-key|clave de recuperación]]), la pide otra vez si se escribe mal, y abre el volumen [[glossary#luks|LUKS]] como `/dev/mapper/home`. Después se monta `/home`
   (`nosuid,nodev`). Aquí nada más espera a una persona: esta es la frase del hogar, no un inicio de sesión.
8. **osyr-zram** crea swap comprimido en la RAM, la mitad de la memoria hasta 8 GiB, antes de que arranque el servicio del modelo.
9. **osyr-growroot**, solo en la **memoria USB**: si el dispositivo es mayor que la imagen, la segunda partición y su ext4 crecen para
   llenarlo. No hace nada en un disco instalado ni cuando la memoria USB ya está llena. Sus comprobaciones de seguridad están en
   [[boot-and-slots#growroot]].
10. **osyr-private-state**, solo en un **disco instalado cifrado**, se ejecuta como parte de `sysinit.target`: después de que `/home` esté abierto y
    antes de que arranquen el journal, la wifi, el Bluetooth, cron y el modelo. Monta con bind las carpetas de `/home/.osyr-state` sobre
    `/var/lib/iwd`, `/var/lib/bluetooth`, `/var/spool/cron`, `/var/log/journal` y la caché del modelo, moviendo antes cualquier copia que haya quedado
    en claro. La condición de la unidad es `osyr-private-state --check`, que busca `ENCRYPTED=yes` en `/etc/osyr/install.conf`
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}).
11. Arrancan los servicios corrientes: el cortafuegos (antes de que exista ninguna red), los servicios de red y Bluetooth, `osyr-version-sync`
    (la etiqueta de versión), la comprobación de la contraseña de fábrica (deja `/run/osyr/factory-password` si alguna cuenta aún tiene
    la contraseña `osyr`), el barrido que bloquea las carpetas personales de las personas que no han iniciado sesión, y `cron`.
12. **osyr-llama** arranca el servidor del modelo local ([[model-server]]) sin red, escuchando solo en un socket privado. Los demás
    programas llegan a él a través de la guardia, cuyo socket systemd también escucha desde este momento. El modelo se carga en segundo plano:
    el inicio de sesión no lo espera.
13. En un disco instalado arranca **osyr-boot-ok** (`osyr update image confirm`). En un arranque corriente ve que la
    ranura en marcha ya es la buena y termina enseguida. En el arranque a prueba de una versión nueva **espera** a que una persona
    inicie sesión, y marca la ranura nueva como buena solo si entonces funcionan el escritorio y el modelo ([[updates]]). Si este arranque es una prueba de una versión nueva y el sistema cae al modo de emergencia, ese modo ejecuta primero
    `osyr update image fallback`, que reinicia en la versión anterior ([[when-power-fails-during-update]]).

## El inicio de sesión en tty1 {#login}

14. `getty@tty1` arranca **osyr-getty** en lugar del `agetty` de siempre ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}). Primero
    decide cómo iniciar sesión. Si **no hay `install.conf` ni `/home` en fstab** (la memoria USB), arranca `agetty` con un
    inicio de sesión automático de la persona `osyr`, y el escritorio sigue enseguida ([[login-and-session]]). En un **disco instalado**
    nunca inicia sesión por sí mismo: barre las carpetas personales, escribe la lista de personas y arranca **greetd** con la pantalla de entrada
    gráfica. Si eso falla de cualquier forma, recurre a un inicio de sesión de texto en [[glossary#tty1|tty1]].
15. En un primer arranque, el primer inicio de sesión de la persona ejecuta `osyr-firstboot` en la primera ventana ([[install-and-first-start]]). El
    resto de la historia, desde tu contraseña hasta tu escritorio, es [[when-you-log-in]].

:::note
Si el arranque anterior fue una **prueba** de una versión nueva y no funcionó, el camino de vuelta empieza en el paso 4:
`try` ya se había borrado, así que GRUB arranca `slot`, la versión buena antigua. Esto es lo que protege al ordenador de una actualización
mala, y [[when-power-fails-during-update]] lo sigue paso a paso.
:::
