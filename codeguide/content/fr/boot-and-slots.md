---
id: boot-and-slots
title: Le démarrage, GRUB et les deux emplacements système
short: Démarrage, emplacements A/B
summary: Ce qui s'exécute entre le bouton d'alimentation et la connexion : GRUB qui choisit l'emplacement A ou B, le noyau, systemd, et les services qui préparent le disque et l'état de la machine.
commit: 27f25347
---

## Pourquoi cette pièce existe {#why}

Entre le bouton d'alimentation et l'écran de connexion, un ordinateur passe par plusieurs programmes, chacun démarrant le suivant : le micrologiciel, un **chargeur de démarrage** ([[glossary#grub|GRUB]]), le noyau Linux, et **systemd**, le programme qui démarre chaque service. OSYR change trois choses dans cette chaîne, et chacune a son propre code :

- **Deux copies du système.** Une mise à jour ne doit jamais laisser l'ordinateur incapable de démarrer. Un disque installé contient donc deux systèmes complets, l'**emplacement A** et l'**emplacement B**. L'un est « bon » et l'autre reçoit la mise à jour. GRUB choisit lequel démarrer, et une nouvelle version est essayée **une seule fois** avant qu'on lui fasse confiance.
- **Pas d'initramfs.** Beaucoup de systèmes Linux démarrent un petit premier système (un *[[glossary#initramfs|initramfs]]*) qui trouve le disque et le déverrouille. OSYR n'en a pas : le noyau monte lui-même la racine. La racine ne peut donc pas être chiffrée, et tout ce qui doit rester privé (clés wifi, journal) est déplacé après le démarrage vers le `/home` chiffré.
- **Une seule image pour chaque clé et chaque disque.** Les mêmes fichiers servent sur la clé USB et sur un disque installé. La clé s'agrandit pour remplir le périphérique, et le disque a sa propre disposition.

Ce chapitre explique le code de ces trois choses. Qui remplit un emplacement (la mise à jour) est dans [[updates]] ; comment le disque est fabriqué au départ est dans [[install-and-first-start]] ; le chemin complet dans l'ordre, en étapes, est dans [[when-you-press-power]].

## Les deux disques : clé et disque installé {#layouts}

| | Clé USB (et l'OVA) | Disque installé |
| --- | --- | --- |
| Partition 1 | partition de démarrage FAT : GRUB pour UEFI, `boot/bzImage` (le noyau), `boot/grub/grub.cfg` | ESP, FAT32, 256 Mo : `EFI/BOOT/BOOTX64.EFI`, `osyr/grub/grub.cfg`, `osyr/grub/grubenv` |
| Partition 2 | le système (ext4) | racine **A** (ext4) |
| Partition 3 | aucune | racine **B** (ext4) |
| Partition 4 | aucune | `/home`, chiffré avec LUKS2 sauf si la personne a choisi de ne pas le faire |
| Où est le noyau | sur la partition 1 | dans chaque racine, sous la forme `/boot/bzImage` |
| Connexion | automatique, comme la personne `osyr` | toujours un mot de passe ([[login-and-session]]) |

La clé est construite par [[build-and-image]] ; le disque installé est fabriqué par `osyr-install` ([[install-and-first-start]]). Le code qui doit savoir sur lequel il tourne cherche `/etc/osyr/install.conf`, un fichier que seul `osyr-install` écrit.

## GRUB : trois petits fichiers {#grub}

GRUB est construit deux fois, et les deux constructions ne diffèrent que par le fichier qu'elles cherchent pour trouver leur propre disque :

- {{file:board/osyr/grub-embed.cfg}} est intégré au GRUB de la clé. Il cherche le fichier `/boot/grub/grub.cfg` et fixe `prefix` sur ce dossier.
- {{file:board/osyr/grub-embed-disk.cfg}} est intégré au GRUB du disque installé. Il cherche `/osyr/grub/grub.cfg` à la place.

Les noms différents sont voulus : avec une clé et un disque installé branchés en même temps, chacun démarre son propre système sans les mélanger. Le GRUB du disque est fabriqué par `post-build.sh` (voir [[build-and-image#postbuild]]). « Intégré » veut dire que le texte fait partie du programme GRUB lui-même, donc GRUB sait où chercher avant même de pouvoir lire un disque.

Sur la clé, le menu est {{file:board/osyr/grub.cfg}}. `post-image.sh` remplace `@ROOT@` par `PARTUUID=a105a105-02` (la signature du disque et la partition 2). Il a `timeout=0` et un menu caché : l'ordinateur démarre tout de suite. Son commentaire dit de maintenir Maj pour voir le menu. Il y a deux entrées : « OSYR » (`quiet loglevel=3`, avec la console à la fois sur le port série et sur l'écran), et « OSYR (recovery) », qui démarre `systemd.unit=rescue.target`, un mode texte minimal.

## Les emplacements : slots.py {#slots}

Sur le disque installé, le menu n'est pas un fichier fixe. Il est **écrit par du code** : la fonction {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}} de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py}} renvoie le texte, et `osyr-install` (la première fois) comme `osyr update image` (ensuite) le placent dans `osyr/grub/grub.cfg` sur l'[[glossary#esp|ESP]]. Elle reçoit la signature du disque et les UUID des deux racines.

L'état que GRUB garde entre deux démarrages est dans un petit fichier à côté, `grubenv` (1024 octets, le « bloc d'environnement » de GRUB). Il a deux variables :

| Variable | Sens |
| --- | --- |
| `slot=a` ou `b` | la racine **bonne** : celle qui démarre toujours |
| `try=a` ou `b` | démarrer cette **autre** racine **une fois** : celle qui vient d'être mise à jour. Vide la plupart du temps. |

Ce que fait le `grub.cfg` généré à chaque démarrage, dans l'ordre :

1. Il fixe `default="0"` et `fallback="1"`, un menu caché avec `timeout="0"`.
2. `load_env` lit `slot` et `try` dans `grubenv`. Il commence par l'emplacement bon.
3. Si `try` n'est pas vide, il démarre cet emplacement à la place **et vide `try` aussitôt** (`save_env`), avant même que le noyau soit chargé. La nouvelle version n'est donc essayée qu'une seule fois.
4. Il fixe les variables de la racine choisie : `PARTUUID=<signature>-02` pour A ou `-03` pour B, et l'autre comme « précédente ».
5. L'entrée de menu 0, « OSYR », trouve la racine choisie par l'UUID de son système de fichiers, charge le `/boot/bzImage` de cette racine et le démarre avec `root=PARTUUID=...`, `rootwait rw`, `panic=10`, `quiet loglevel=3`. Si l'entrée 0 ne peut même pas se charger, GRUB passe à l'entrée de repli `fallback` 1, « OSYR (previous version) », qui est l'autre racine. L'entrée 2 est « OSYR (recovery) ».

`panic=10` fait redémarrer le noyau dix secondes après un plantage, si bien qu'une nouvelle version qui panique ne fige pas l'ordinateur : le démarrage suivant, avec `try` déjà vidé, revient à l'emplacement bon.

Comment une nouvelle version devient bonne est le travail de la mise à jour. Le commentaire en tête de `slots.py` le dit en un seul endroit : `osyr-boot-ok` transforme `try` en `slot` une fois que la personne s'est connectée et que le bureau a démarré ; si quoi que ce soit échoue avant (le noyau ne se charge pas, panique, mode de secours, pas de bureau après la connexion, un redémarrage), le démarrage suivant revient à `slot`. Cela est expliqué dans [[updates]] et [[when-power-fails-during-update]]. Il y a un dernier filet de sécurité parmi les fichiers de ce chapitre : {{file:board/osyr/rootfs-overlay/etc/systemd/system/emergency.service.d/osyr-fallback.conf}} lance `osyr update image fallback` avant le mode de secours de systemd. Si c'était un démarrage à l'essai, il le dit, attend dix secondes et redémarre sur la version précédente.

Les autres fonctions de `slots.py` sont les petits outils que la mise à jour utilise :

| Fonction | Ce qu'elle fait |
| --- | --- |
| `grubenv(slot, try_)` et `read_grubenv` | fabriquent et lisent le bloc de 1024 octets (une ligne d'en-tête, les deux variables, puis du remplissage avec `#`) |
| `write_grubenv` | écrit **sur place**, sur les mêmes blocs du fichier, parce que le `save_env` de GRUB écrit sur les blocs du fichier (la docstring : « same blocks ») |
| `running()` | dit quel emplacement tourne maintenant : lit `root=PARTUUID=<signature>-02` ou `-03` dans `/proc/cmdline`. Elle lève `SlotError` sur la clé, ou si le disque n'est pas celui qui a été installé (`DISK_ID` dans `install.conf`) |
| `part(sig, n)` | le périphérique de la partition *n* de ce disque, par PARTUUID. Si les liens d'udev manquent (mode de secours), elle lit la signature du disque, 4 octets au décalage 440 de chaque disque |
| `other(slot)` | l'autre lettre |

:::why
`grubenv` est un petit fichier de taille fixe, 1024 octets, que GRUB lit et que GRUB lui-même réécrit (`save_env`, pour vider `try`). Un changement d'emplacement se réduit donc à deux variables, et une mise à jour à moitié écrite ne peut pas faire d'un système à moitié écrit le bon : `slot=` ne change qu'après une vraie connexion (`osyr-boot-ok`) ou par un `keep` explicite ou un retour en arrière, jamais par la copie de fichiers.
:::

## growroot : la clé prend tout le périphérique {#growroot}

`osyr.img` est petite : une partition de démarrage de 64 Mo et une racine de 7 Go. Une clé de 32 ou 64 Go gaspillerait le reste, et le dossier personnel de la personne et la boîte ([[the-box]]) vivent dans cette racine. Donc à chaque démarrage {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-growroot.service}} lance {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-growroot}}, qui appelle `main()` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/growroot.py}}. L'unité s'exécute après le montage de la racine en lecture-écriture et avant le début des sessions, et `multi-user.target.d/10-osyr-growroot.conf` fait que la cible la veut.

Le code est conçu pour être sûr, car il réécrit la table de partitions du disque sur lequel il tourne. Tout est dans `plan()`, une fonction qui décide à partir de ce qui est là et ne fait ni entrée ni sortie. Elle ne fait **rien** sauf si tout ceci est vrai :

- la racine est la partition 2 d'un disque à table MBR dont l'identifiant est celui de l'image, `0xa105a105` (`USB_DISK_ID` ; l'installateur donne un identifiant aléatoire à chaque disque), avec exactement deux partitions : l'ESP (type `ef`) en premier et la racine (type `83`) en dernier ;
- il n'y a pas de `/etc/osyr/install.conf`, donc ce n'est pas un disque installé ;
- le périphérique a au moins 64 Mio de plus que la partition (`MIN_GAIN`) : elle ne réduit jamais rien ;
- le périphérique est honnête sur sa taille. Certaines fausses clés USB annoncent 64 Go, en contiennent 8, et reviennent au début pour ce qu'elles ne peuvent pas stocker. `repeats()` lit 4 Kio à 8, 16, 32 Gio... et compare chacun aux 4 premiers Kio du disque. S'il y en a un d'identique, ou si une lecture échoue, la clé **n'est pas agrandie**, car s'agrandir dans l'espace replié écrirait sur son début.

Quand tout va bien, le plan a jusqu'à trois étapes, dans cet ordre : `write_table` (la partition garde son début, seule sa fin bouge, avec `sfdisk`), `tell_kernel` (on indique au noyau la nouvelle taille d'une partition montée avec l'appel `BLKPG`) et `resize2fs` (l'ext4 grandit pendant qu'il est monté). Chaque étape regarde ce qui est réellement là, pas un drapeau, donc un démarrage interrompu est terminé par le suivant. Une ligne va dans le journal pour dire ce qui a été trouvé et fait. En cas d'échec, l'unité se termine par une erreur.

## L'état privé : privstate.py {#privstate}

Seul `/home` est chiffré sur un disque installé ; la racine est une simple copie de l'image publique. Mais le système écrit des choses personnelles sous `/var` : les mots de passe wifi (`iwd`), les clés d'appairage Bluetooth, les crontabs, le journal, et le prompt enregistré du modèle local, qui contient les notes de mémoire de la personne. Laissées en place, elles seraient en clair sur la racine.

La conception : chacun de ces dossiers vit dans un **magasin**, `STORE = /home/.osyr-state`, un dossier de root (mode 0700) sur le volume chiffré. À chaque démarrage, le service fait un **montage lié** (*[[glossary#bind-mount|bind mount]]*, qui fait apparaître le même dossier à un second chemin) de chacun sur sa place habituelle. Les programmes ne s'en aperçoivent pas. `PLACES` les liste :

| Emplacement | Nom dans le magasin |
| --- | --- |
| `/var/lib/iwd` | `iwd` |
| `/var/lib/bluetooth` | `bluetooth` |
| `/var/spool/cron` | `cron` |
| `/var/log/journal` | `journal` |
| `/var/cache/private/osyr-llama` | `llama-cache` |

Le magasin a aussi un dossier `homekeys`, de root en 0700, pour les clés de chaque personne ([[people-and-homes]]).

L'unité {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-private-state.service}} lance le programme {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}, qui appelle `main()` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}. Son ordre compte, et il est écrit dans l'unité : **après** l'ouverture de `/home`, **avant** que le journal passe de `/run` à `/var/log/journal`, et avant `iwd`, `bluetooth`, `crond` et `osyr-llama`. À l'arrêt, elle s'arrête après ceux-ci et démonte les liens, pour que `/home` puisse être fermé. `RefuseManualStop=yes` est fixé parce que l'arrêter à la main retirerait les clés wifi et le journal sous les pieds des services en marche. Elle est voulue par `sysinit.target` au moyen d'un fichier drop-in (voir la section « Drop-ins et preset » plus bas).

Il ne se passe rien sur la clé ni sur une installation non chiffrée : l'`ExecCondition` de l'unité lance `osyr-private-state --check`, qui ne réussit que si `install.conf` dit `ENCRYPTED=yes` (`encrypted()`).

Ce que fait `setup()` pour chaque emplacement :

1. Si `/home` n'est pas monté, ou si le magasin n'est pas un vrai dossier de root sans accès pour les autres, elle ne fait rien et le dit. `store_problem()` répare aussi le mode.
2. Si l'emplacement est déjà un montage du même périphérique, on le laisse (déjà fait). Si autre chose y est monté, on n'y touche pas et on le compte comme un échec.
3. Si l'emplacement sur la racine contient encore des fichiers en clair (le premier démarrage d'une installation faite avant cette fonction, ou après un retour à un système plus ancien), `place_one()` les copie d'abord **dans** le magasin : dans un nouveau dossier, écrit sur le disque (`os.sync()`), renommé à sa place, et ce n'est qu'ensuite que la copie en clair est vidée. Si elle s'arrête à mi-chemin, le démarrage suivant fait le reste.
4. Si le magasin a déjà le dossier mais que la racine contient aussi des fichiers, ce qui manque au magasin est ajouté et rien n'est remplacé dans le magasin. Si un fichier diffère, toute la copie en clair est aussi conservée à côté du dossier du magasin, sous le nom `<nom>.from-clear-<date>-<heure>`. Puis la copie en clair est retirée de la racine.
5. Elle fait le montage lié, puis remonte avec `nosuid,nodev,noexec` (`BIND_OPTIONS`). Si journald écrit déjà dans `/var/log/journal` (le service a démarré tard), elle demande d'abord à journald de lâcher ce dossier (`journalctl --relinquish-var`) et de vider à nouveau ensuite.

Quand quelque chose a été déplacé, `mark_other_slot()` écrit la lettre de l'autre emplacement dans `/var/lib/osyr/private-state-other-slot`, pour que `osyr security status` puisse dire que l'autre emplacement peut encore contenir des copies en clair ([[security-hardening]]). Les échecs sont dits dans le journal, comptés, et n'arrêtent jamais le démarrage.

L'installateur utilise `fill()` pour fabriquer le magasin à partir du système de la clé USB avant le premier démarrage, de sorte que rien de sensible ne touche jamais le disque en clair ([[install-and-first-start]]). Les emplacements qu'aucun service n'a encore créés le sont d'abord, et le dossier du journal ainsi que les prompts enregistrés du modèle arrivent vides ([[install-and-first-start#steps]]).

## zram : la mémoire compressée {#zram}

Le modèle prend l'essentiel de la mémoire d'un ordinateur de 8 Go, et il n'y a pas de partition d'échange. Sans aide, quand la mémoire se remplit, le système se fige ou le noyau tue quelque chose. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-zram}} (`start`/`stop`, appelé par {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-zram.service}}) fabrique de la **zram** : un espace d'échange qui vit en RAM et est compressé (environ 2 pour 1), de sorte que la mémoire peu utilisée est comprimée au lieu d'être perdue. Le script charge le module `zram`, fixe la taille à **la moitié de la mémoire, au plus 8 Gio**, lance `mkswap` et `swapon -p 100`. Il ne fait rien si `/etc/osyr/zram.disable` existe. {{file:board/osyr/rootfs-overlay/etc/sysctl.d/90-osyr-zram.conf}} fixe `vm.swappiness = 150` et `vm.page-cluster = 0` : l'utiliser tôt, une page à la fois, parce que compresser en RAM coûte moins que lire un disque. L'unité est ordonnée avant `swap.target` et `osyr-llama.service`. Un commentaire y consigne une vraie erreur : lui donner `After=local-fs.target` avait créé une boucle dans l'ordre de démarrage, et systemd avait abandonné le montage de `/tmp`.

## L'étiquette de version {#version-sync}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-version-sync.service}} lance `osyr version --sync` à chaque démarrage. Un système peut être mis à jour par le code seul ([[updates]]), et la version écrite dans `/etc/osyr/build-info` et `os-release` doit alors suivre le code réellement présent. Le `-` devant la commande veut dire qu'un échec n'est qu'un avertissement dans le journal et ne fait jamais échouer le démarrage.

## Drop-ins et preset {#dropins}

Deux mécanismes de systemd comptent pour la façon dont les services démarrent.

**Les drop-ins.** Une mise à jour du code livre des *fichiers*, mais pas les liens que crée `systemctl enable`. Un service qui doit démarrer sur un système déjà installé est donc voulu par un petit fichier dans un dossier `*.target.d/`, qui est un simple fichier :

| Fichier | Effet |
| --- | --- |
| `sysinit.target.d/10-osyr-private-state.conf` | `Wants=osyr-private-state.service` |
| `multi-user.target.d/10-osyr-growroot.conf` | `Wants=osyr-growroot.service` |
| `multi-user.target.d/10-osyr-factory-check.conf` | `Wants` de la vérification du mot de passe d'usine ([[install-and-first-start]]) |
| `multi-user.target.d/10-osyr-bt-note.conf` | `Wants=osyr-bt-note.service`, l'enregistrement de l'adaptateur Bluetooth à chaque démarrage ([[everyday-tools#net-bt]]) |
| `emergency.service.d/osyr-fallback.conf` | le repli décrit dans « Les emplacements » |

**Le preset.** {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}} dit à systemd quels services sont activés par défaut. Il désactive `sshd` (la personne de la clé USB a un mot de passe bien connu), les services système de [[glossary#pipewire|PipeWire]] (ils tournent par personne à la place), et le service propre de CUPS (il démarre depuis son socket quand un programme le demande). Il active le pare-feu, le profil d'énergie et la limite de puissance du processeur ([[diagnostics#power-limit]]), la synchronisation de version, la vérification quotidienne des mises à jour, `osyr-boot-ok`, `osyr-boot-rearm` ([[updates#trial]]), la vérification du mot de passe d'usine, la [[glossary#zram|zram]], la surveillance des erreurs de disque (`osyr-diskwatch`), le chercheur de wifi (`osyr-wififind`, [[everyday-tools#wififind]]), le garde du modèle et les deux sockets de relais qui démarrent les serveurs de vision et d'[[glossary#embedding|embedding]] à l'usage ([[model-server]]), la minuterie de balayage des clés personnelles et la fusion des comptes ([[people-and-homes]]), la vérification quotidienne de l'autre navigateur ([[the-box#other-browser]]), Avahi et le socket de CUPS.

## Ce qui n'est pas fait {#limits}

- La racine n'est **pas chiffrée**. C'est une copie d'une image publique ; elle ne contient rien de personnel, parce que l'état personnel est déplacé vers `/home`. La façon de la chiffrer aussi demande un initramfs et c'est un projet, pas du code.
- Le noyau et GRUB ne sont pas vérifiés au démarrage : rien ne contrôle que ce sont bien ceux qui ont été installés.
- `grubenv` est un simple fichier sur l'ESP, lisible par root, et quiconque a root peut changer l'emplacement qui démarre.
