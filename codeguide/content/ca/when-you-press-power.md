---
id: when-you-press-power
title: Què passa quan prems el botó d'engegada
summary: Del microprogramari a la pantalla d'inici de sessió, pas a pas: GRUB, el kernel, systemd, el /home xifrat, l'estat de la màquina i l'inici de sessió a tty1.
commit: 1bdfbf54
---

Aquest recorregut segueix una arrencada de l'ordinador, des del botó d'engegada fins a la pantalla d'inici de sessió. Hi ha dos casos, i els
passos diuen de quin parlen: **el llapis USB**, i **un disc instal·lat** (que pot tenir un `/home` xifrat).
Cada pas anomena el programa en negreta. Les peces s'expliquen a [[boot-and-slots]] i
[[install-and-first-start]]; l'últim pas passa el relleu a [[when-you-log-in]].

## Microprogramari i GRUB {#grub}

1. El **microprogramari** (BIOS o UEFI) busca alguna cosa per iniciar. En un ordinador BIOS llegeix el primer sector del disc,
   que conté l'inici de [[glossary#grub|GRUB]] (`boot.img`), i aquest carrega el nucli de GRUB des del buit just abans de la partició 1. En un ordinador
   UEFI inicia `EFI/BOOT/BOOTX64.EFI` de la partició FAT. La imatge té tots dos, de manera que el mateix llapis funciona en qualsevol dels dos
   ([[build-and-image#image]]).
2. **GRUB**, el carregador d'arrencada, troba els seus propis fitxers amb el text que porta incorporat. El GRUB del llapis busca
   `/boot/grub/grub.cfg` ({{file:board/osyr/grub-embed.cfg}}); el GRUB del disc instal·lat busca `/osyr/grub/grub.cfg`
   ({{file:board/osyr/grub-embed-disk.cfg}}), de manera que els dos no es barregen mai quan tots dos són connectats.
3. Al **llapis**, GRUB llegeix {{file:board/osyr/grub.cfg}}. El menú és amagat i el temps d'espera és 0, de manera que inicia l'entrada «OSYR»
   a l'acte: el kernel `/boot/bzImage` de la primera partició, amb `root=PARTUUID=a105a105-02`.
4. En un **disc instal·lat**, GRUB llegeix el `grub.cfg` que va escriure {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}.
   Llegeix `slot` i `try` de `grubenv`. Si `try` està fixat, fa servir aquella ranura **i esborra `try` de seguida**, de manera que una
   versió nova del sistema es prova només una vegada. Després carrega `/boot/bzImage` de la root triada (A o B) amb
   `root=PARTUUID=<signature>-02` o `-03`, i `panic=10`. Si aquella entrada no es pot carregar, GRUB passa a l'altra root.

## El kernel {#kernel}

5. S'inicia el **kernel de Linux**. OSYR no té [[glossary#initramfs|initramfs]], de manera que els controladors necessaris per trobar el disc (SATA, NVMe, USB, ext4) són
   incorporats al kernel mateix ([[build-and-image#kernel]]). Espera el dispositiu que anomena `root=` (`rootwait`), el munta
   en lectura i escriptura, i inicia **systemd** com a primer programa.

## systemd aixeca la màquina {#systemd}

6. **systemd** llegeix els fitxers d'unitat i el preajust {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}}.
   La major part del que segueix s'inicia en paral·lel; només és fix l'ordre escrit a les unitats.
7. **En un disc instal·lat xifrat**, el `cryptsetup` de systemd llegeix `/etc/crypttab`. **Demana la contrasenya d'arrencada** a la
   consola (o la [[glossary#recovery-key|clau de recuperació]]), la torna a demanar si s'escriu malament, i obre el volum [[glossary#luks|LUKS]] com a `/dev/mapper/home`. Després `/home`
   es munta (`nosuid,nodev`). Aquí res més no espera una persona: això és la contrasenya de la llar, no un inici de sessió.
8. **osyr-zram** fa un swap comprimit a la RAM, la meitat de la memòria fins a 8 GiB, abans que s'iniciï el servei del model.
9. **osyr-growroot**, només al **llapis**: si el dispositiu és més gran que la imatge, la segona partició i el seu ext4 creixen per
   omplir-lo. No fa res en un disc instal·lat ni quan el llapis ja és ple. Les seves comprovacions de seguretat són a
   [[boot-and-slots#growroot]].
10. **osyr-private-state**, només en un **disc instal·lat xifrat**, s'executa com a part de `sysinit.target`: després que `/home` s'ha obert i
    abans que s'iniciïn el diari, la wifi, el Bluetooth, cron i el model. Enllaça (bind) les carpetes de `/home/.osyr-state` a
    `/var/lib/iwd`, `/var/lib/bluetooth`, `/var/spool/cron`, `/var/log/journal` i la memòria cau del model, movent primer qualsevol còpia que quedés
    en clar. La condició de la unitat és `osyr-private-state --check`, que busca `ENCRYPTED=yes` a `/etc/osyr/install.conf`
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}).
11. S'inicien els serveis ordinaris: el tallafoc (abans que existeixi cap xarxa), els serveis de xarxa i de Bluetooth, `osyr-version-sync`
    (l'etiqueta de versió), la comprovació de la contrasenya de fàbrica (deixa `/run/osyr/factory-password` si un compte encara té
    la contrasenya `osyr`), la neteja que bloqueja les carpetes personals de les persones que no han iniciat sessió, i `cron`.
12. **osyr-llama** inicia el servidor del model local ([[model-server]]) sense xarxa, escoltant només en un socket privat. Els altres
    programes hi arriben a través de la guarda, el socket de la qual systemd també escolta des d'aquest punt. El model es carrega en segon pla:
    l'inici de sessió no l'espera.
13. En un disc instal·lat, s'inicia **osyr-boot-ok** (`osyr update image confirm`). En una arrencada normal veu que la
    ranura en marxa ja és la bona i acaba a l'acte. En l'arrencada de prova d'una versió nova **espera** que una persona
    iniciï sessió, i només marca la ranura nova com a bona si l'escriptori i el model funcionen llavors ([[updates]]). Si aquesta arrencada és una prova d'una versió nova i el sistema cau al mode d'emergència, aquest mode primer executa
    `osyr update image fallback`, que reinicia cap a la versió anterior ([[when-power-fails-during-update]]).

## L'inici de sessió a tty1 {#login}

14. `getty@tty1` inicia **osyr-getty** en lloc de l'`agetty` habitual ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}).
    Primer decideix com s'inicia la sessió. Si **no hi ha `install.conf` ni `/home` a fstab** (el llapis), inicia `agetty` amb un
    inici de sessió automàtic de la persona `osyr`, i l'escriptori segueix a l'acte ([[login-and-session]]). En un **disc instal·lat**
    mai no inicia sessió sol: neteja les carpetes personals, escriu la llista de persones i inicia **greetd** amb la pantalla d'inici
    de sessió gràfica. Si falla de qualsevol manera, torna a un inici de sessió de text a [[glossary#tty1|tty1]].
15. En una primera arrencada, el primer inici de sessió de la persona executa `osyr-firstboot` a la primera finestra ([[install-and-first-start]]). La
    resta de la història, de la teva contrasenya al teu escriptori, és [[when-you-log-in]].

:::note
Si l'arrencada anterior va ser una **prova** d'una versió nova i no va funcionar, el camí de tornada comença al pas 4:
`try` ja s'havia esborrat, de manera que GRUB arrenca `slot`, l'antiga versió bona. Això és el que protegeix l'ordinador d'una mala
actualització, i [[when-power-fails-during-update]] la segueix pas a pas.
:::
