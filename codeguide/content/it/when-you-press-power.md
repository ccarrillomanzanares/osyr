---
id: when-you-press-power
title: Cosa succede quando premi il pulsante di accensione
summary: Dal firmware alla schermata di accesso, passo per passo: GRUB, il kernel, systemd, la /home cifrata, lo stato della macchina e l'accesso su tty1.
commit: 2e7aa764
---

Questo percorso segue un avvio del computer, dal pulsante di accensione alla schermata di accesso. Ci sono due casi, e i
passi dicono a quale si riferiscono: **la chiavetta USB**, e **un disco installato** (che può avere una `/home` cifrata).
Ogni passo nomina il programma in grassetto. I pezzi sono spiegati in [[boot-and-slots]] e
[[install-and-first-start]]; l'ultimo passo passa la mano a [[when-you-log-in]].

## Firmware e GRUB {#grub}

1. Il **firmware** (BIOS o UEFI) cerca qualcosa da avviare. Su un computer BIOS legge il primo settore del disco,
   che contiene l'inizio di [[glossary#grub|GRUB]] (`boot.img`), e questo carica il nucleo di GRUB dallo spazio subito prima della partizione 1. Su un computer
   UEFI avvia `EFI/BOOT/BOOTX64.EFI` dalla partizione FAT. L'immagine ha entrambi, così la stessa chiavetta funziona su uno o sull'altro
   ([[build-and-image#image]]).
2. **GRUB**, il boot loader, trova i propri file con il testo incorporato in esso. Il GRUB della chiavetta cerca
   `/boot/grub/grub.cfg` ({{file:board/osyr/grub-embed.cfg}}); il GRUB del disco installato cerca `/osyr/grub/grub.cfg`
   ({{file:board/osyr/grub-embed-disk.cfg}}), così i due non si mescolano mai quando sono collegati entrambi.
3. Sulla **chiavetta**, GRUB legge {{file:board/osyr/grub.cfg}}. Il menu è nascosto e il timeout è 0, quindi avvia subito la voce "OSYR":
   il kernel `/boot/bzImage` della prima partizione, con `root=PARTUUID=a105a105-02`.
4. Su un **disco installato**, GRUB legge il `grub.cfg` scritto da {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}.
   Legge `slot` e `try` da `grubenv`. Se `try` è impostato, usa quello slot **e cancella `try` subito**, così una nuova
   versione del sistema viene provata una sola volta. Poi carica `/boot/bzImage` dalla root scelta (A o B) con
   `root=PARTUUID=<signature>-02` o `-03`, e `panic=10`. Se quella voce non si riesce a caricare, GRUB passa all'altra root.

## Il kernel {#kernel}

5. Il **kernel Linux** parte. OSYR non ha un [[glossary#initramfs|initramfs]], quindi i driver necessari per trovare il disco (SATA, NVMe, USB, ext4) sono
   compilati nel kernel stesso ([[build-and-image#kernel]]). Aspetta il dispositivo nominato da `root=` (`rootwait`), lo monta
   in lettura e scrittura, e avvia **systemd** come primo programma.

## systemd mette in piedi la macchina {#systemd}

6. **systemd** legge i file delle unità e il preset {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}}.
   La maggior parte di ciò che segue parte in parallelo; è fisso solo l'ordine scritto nelle unità.
7. **Su un disco installato cifrato**, il `cryptsetup` di systemd legge `/etc/crypttab`. **Chiede la passphrase di avvio** sulla
   console (o la [[glossary#recovery-key|chiave di recupero]]), la chiede di nuovo se è digitata male, e apre il volume [[glossary#luks|LUKS]] come `/dev/mapper/home`. Poi `/home`
   viene montata (`nosuid,nodev`). Nient'altro qui aspetta una persona: questa è la passphrase della famiglia, non un accesso.
8. **osyr-zram** crea uno swap compresso nella RAM, metà della memoria fino a 8 GiB, prima che parta il servizio del modello.
9. **osyr-growroot**, solo sulla **chiavetta**: se il dispositivo è più grande dell'immagine, la seconda partizione e il suo ext4 crescono per
   riempirlo. Non fa nulla su un disco installato o quando la chiavetta è già piena. I suoi controlli di sicurezza sono in
   [[boot-and-slots#growroot]].
10. **osyr-private-state**, solo su un **disco installato cifrato**, gira come parte di `sysinit.target`: dopo che `/home` è aperta e
    prima che partano il journal, il wifi, il Bluetooth, cron e il modello. Collega con bind le cartelle di `/home/.osyr-state` su
    `/var/lib/iwd`, `/var/lib/bluetooth`, `/var/spool/cron`, `/var/log/journal` e la cache del modello, prima spostando ogni copia rimasta
    in chiaro. La condizione dell'unità è `osyr-private-state --check`, che cerca `ENCRYPTED=yes` in `/etc/osyr/install.conf`
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}).
11. Partono i servizi ordinari: il firewall (prima che esista qualunque rete), i servizi di rete e Bluetooth, `osyr-version-sync`
    (l'etichetta della versione), il controllo della password di fabbrica (lascia `/run/osyr/factory-password` se un account ha ancora
    la password `osyr`), la passata che blocca le cartelle personali delle persone che non hanno fatto l'accesso, e `cron`.
12. **osyr-llama** avvia il server del modello locale ([[model-server]]) senza rete, in ascolto solo su un socket privato. Gli altri
    programmi lo raggiungono attraverso la guardia, sul cui socket systemd è in ascolto da questo punto. Il modello si carica in secondo piano:
    l'accesso non lo aspetta.
13. Su un disco installato parte **osyr-boot-ok** (`osyr update image confirm`). In un avvio ordinario vede che lo
    slot in funzione è già quello buono e finisce subito. All'avvio di prova di una nuova versione **aspetta** che una persona
    faccia l'accesso, e segna il nuovo slot come buono solo se il desktop e il modello funzionano ([[updates]]). Se questo avvio è una prova di una nuova versione e il sistema cade in modalità di emergenza, quella modalità esegue prima
    `osyr update image fallback`, che riavvia nella versione precedente ([[when-power-fails-during-update]]).

## L'accesso su tty1 {#login}

14. `getty@tty1` avvia **osyr-getty** invece del solito `agetty` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}).
    Per prima cosa decide come fare l'accesso. Se **non c'è `install.conf` e non c'è `/home` in fstab** (la chiavetta), avvia `agetty` con un
    accesso automatico della persona `osyr`, e il desktop segue subito ([[login-and-session]]). Su un **disco installato**
    non fa mai l'accesso da solo: ripulisce le cartelle personali, scrive l'elenco delle persone e avvia **greetd** con la schermata
    grafica di accesso. Se questo fallisce in qualunque modo, ripiega su un accesso di testo su [[glossary#tty1|tty1]].
15. Al primo avvio, il primo accesso della persona esegue `osyr-firstboot` nella prima finestra ([[install-and-first-start]]). Il
    resto della storia, dalla tua password al tuo desktop, è [[when-you-log-in]].

:::note
Se l'avvio precedente era una **prova** di una nuova versione e non ha funzionato, la via del ritorno parte dal passo 4:
`try` era già stato cancellato, quindi GRUB avvia `slot`, la vecchia versione buona. Questo è ciò che protegge il computer da un
cattivo aggiornamento, e [[when-power-fails-during-update]] lo segue passo per passo.
:::
