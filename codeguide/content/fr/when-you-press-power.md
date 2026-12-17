---
id: when-you-press-power
title: Ce qui se passe quand vous appuyez sur le bouton d'alimentation
summary: Du micrologiciel à l'écran de connexion, pas à pas : GRUB, le noyau, systemd, le /home chiffré, l'état de la machine et la connexion sur tty1.
commit: d7fdc456
---

Ce parcours suit un démarrage de l'ordinateur, du bouton d'alimentation à l'écran de connexion. Il y a deux cas, et les
étapes disent duquel elles parlent : **la clé USB**, et **un disque installé** (qui peut avoir un `/home` chiffré).
Chaque étape nomme le programme en gras. Les pièces sont expliquées dans [[boot-and-slots]] et
[[install-and-first-start]] ; la dernière étape passe la main à [[when-you-log-in]].

## Micrologiciel et GRUB {#grub}

1. Le **micrologiciel** (BIOS ou UEFI) cherche quelque chose à démarrer. Sur un ordinateur BIOS, il lit le premier secteur du disque,
   qui contient le début de [[glossary#grub|GRUB]] (`boot.img`), et celui-ci charge le cœur de GRUB depuis l'espace juste avant la partition 1. Sur un ordinateur
   UEFI, il démarre `EFI/BOOT/BOOTX64.EFI` depuis la partition FAT. L'image a les deux, si bien que la même clé fonctionne sur l'un comme sur l'autre
   ([[build-and-image#image]]).
2. **GRUB**, le chargeur de démarrage, trouve ses propres fichiers grâce au texte intégré en lui. Le GRUB de la clé cherche
   `/boot/grub/grub.cfg` ({{file:board/osyr/grub-embed.cfg}}) ; le GRUB du disque installé cherche `/osyr/grub/grub.cfg`
   ({{file:board/osyr/grub-embed-disk.cfg}}), si bien que les deux ne se mélangent jamais quand les deux sont branchés.
3. Sur la **clé**, GRUB lit {{file:board/osyr/grub.cfg}}. Le menu est caché et le délai est de 0, donc il démarre tout de suite l'entrée « OSYR » :
   le noyau `/boot/bzImage` de la première partition, avec `root=PARTUUID=a105a105-02`.
4. Sur un **disque installé**, GRUB lit le `grub.cfg` qu'a écrit {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}.
   Il lit `slot` et `try` dans `grubenv`. Si `try` est défini, il utilise cet emplacement **et efface `try` tout de suite**, si bien qu'une nouvelle
   version du système n'est essayée qu'une fois. Il charge ensuite `/boot/bzImage` depuis la racine choisie (A ou B) avec
   `root=PARTUUID=<signature>-02` ou `-03`, et `panic=10`. Si cette entrée ne peut pas se charger, GRUB passe à l'autre racine.

## Le noyau {#kernel}

5. Le **noyau Linux** démarre. OSYR n'a pas d'[[glossary#initramfs|initramfs]], donc les pilotes nécessaires pour trouver le disque (SATA, NVMe, USB, ext4) sont
   intégrés au noyau lui-même ([[build-and-image#kernel]]). Il attend le périphérique nommé par `root=` (`rootwait`), le monte
   en lecture-écriture, et démarre **systemd** comme premier programme.

## systemd met la machine en route {#systemd}

6. **systemd** lit les fichiers d'unités et le préréglage {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}}.
   La plupart de ce qui suit démarre en parallèle ; seul l'ordre écrit dans les unités est fixe.
7. **Sur un disque installé chiffré**, le `cryptsetup` de systemd lit `/etc/crypttab`. Il **demande la phrase secrète de démarrage** sur la
   console (ou la [[glossary#recovery-key|clé de récupération]]), redemande en cas de faute de frappe, et ouvre le volume [[glossary#luks|LUKS]] comme `/dev/mapper/home`. Puis `/home`
   est monté (`nosuid,nodev`). Rien d'autre n'attend une personne ici : c'est la phrase secrète du foyer, pas une connexion.
8. **osyr-zram** fabrique un swap compressé en RAM, la moitié de la mémoire jusqu'à 8 Gio, avant que le service du modèle démarre.
9. **osyr-growroot**, sur la **clé** seulement : si le périphérique est plus grand que l'image, la deuxième partition et son ext4 grandissent pour
   le remplir. Il ne fait rien sur un disque installé ou quand la clé est déjà pleine. Ses contrôles de sécurité sont dans
   [[boot-and-slots#growroot]].
10. **osyr-private-state**, sur un **disque installé chiffré** seulement, s'exécute dans `sysinit.target` : après l'ouverture de `/home` et
    avant le démarrage du journal, du wifi, du Bluetooth, de cron et du modèle. Il monte par liaison les dossiers de `/home/.osyr-state` sur
    `/var/lib/iwd`, `/var/lib/bluetooth`, `/var/spool/cron`, `/var/log/journal` et le cache du modèle, en déplaçant d'abord toute copie laissée
    en clair. La condition de l'unité est `osyr-private-state --check`, qui cherche `ENCRYPTED=yes` dans `/etc/osyr/install.conf`
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}).
11. Les services ordinaires démarrent : le pare-feu (avant qu'aucun réseau n'existe), les services réseau et Bluetooth, `osyr-version-sync`
    (l'étiquette de version), le contrôle du mot de passe d'usine (il laisse `/run/osyr/factory-password` si un compte a encore
    le mot de passe `osyr`), le balayage qui verrouille les dossiers personnels des personnes qui ne sont pas connectées, et `cron`.
12. **osyr-llama** démarre le serveur du modèle local ([[model-server]]) sans réseau, à l'écoute seulement sur une prise privée. Les autres
    programmes l'atteignent par le garde-fou, dont systemd écoute aussi la prise à partir de ce moment. Le modèle se charge en arrière-plan :
    la connexion ne l'attend pas.
13. Sur un disque installé, **osyr-boot-ok** démarre (`osyr update image confirm`). Lors d'un démarrage ordinaire, il voit que
    l'emplacement en marche est déjà le bon et se termine tout de suite. Lors du démarrage à l'essai d'une nouvelle version, il **attend** qu'une personne
    se connecte, et ne marque le nouvel emplacement comme bon que si le bureau et le modèle fonctionnent alors ([[updates]]). Si ce démarrage est l'essai d'une nouvelle version et que le système tombe en mode d'urgence, ce mode lance d'abord
    `osyr update image fallback`, qui redémarre sur la version précédente ([[when-power-fails-during-update]]).

## La connexion sur tty1 {#login}

14. `getty@tty1` démarre **osyr-getty** à la place du `agetty` habituel ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}). Il
    décide d'abord comment se connecter. S'il n'y a **ni `install.conf` ni `/home` dans fstab** (la clé), il démarre `agetty` avec une
    connexion automatique de la personne `osyr`, et le bureau suit tout de suite ([[login-and-session]]). Sur un **disque installé**,
    il ne se connecte jamais tout seul : il balaie les dossiers personnels, écrit la liste des personnes et démarre **greetd** avec l'écran de connexion
    graphique. Si cela échoue de quelque façon que ce soit, il se rabat sur une connexion en texte sur [[glossary#tty1|tty1]].
15. Au premier démarrage, la première connexion de la personne lance `osyr-firstboot` dans la première fenêtre ([[install-and-first-start]]). Le
    reste de l'histoire, de votre mot de passe à votre bureau, est [[when-you-log-in]].

:::note
Si le démarrage précédent était l'**essai** d'une nouvelle version et qu'il n'a pas fonctionné, le chemin du retour commence à l'étape 4 :
`try` était déjà effacé, donc GRUB démarre `slot`, l'ancienne bonne version. C'est ce qui protège l'ordinateur d'une mauvaise
mise à jour, et [[when-power-fails-during-update]] la suit pas à pas.
:::
