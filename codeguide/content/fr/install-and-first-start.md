---
id: install-and-first-start
title: L'installation sur disque et le premier démarrage
short: Installation, 1er démarrage
summary: osyr-install efface un disque et y installe les deux emplacements système et un /home chiffré ; osyr-firstboot demande ensuite, au premier démarrage, la langue, le clavier, le fuseau horaire, le mot de passe, le réseau et l'assistant.
commit: be28ecde
---

## Pourquoi cette pièce existe {#why}

OSYR est livré sous la forme d'une image que l'on écrit sur une clé USB et que l'on démarre. Cela suffit pour l'essayer, mais une clé est lente, facile à perdre, et a une personne fixe avec un mot de passe que tout le monde connaît. Pour utiliser OSYR tous les jours, il doit être sur le disque de l'ordinateur, avec ses propres comptes et avec les fichiers de la personne chiffrés. Deux programmes s'en chargent :

- **`osyr-install`** s'exécute une fois, depuis la clé. Il efface un disque de l'ordinateur et y copie le système.
- **`osyr-firstboot`** pose les questions du premier démarrage. Il s'exécute la première fois que chaque personne se connecte.

Le reste de ce chapitre les suit, puis suit les petits fichiers qui vont avec : la vérification du [[glossary#factory-password|mot de passe d'usine]], les fichiers de shell de chaque personne (`skel`), et quelques valeurs par défaut dans `/etc`.

## Le mot de passe d'usine {#factory}

L'image est livrée avec un mot de passe connu : le compte `osyr` et le compte `root` ont tous deux le mot de passe `osyr` (`FACTORY` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}} ; il est fixé dans {{file:board/osyr/users.txt}} et dans le [[glossary#defconfig|defconfig]], voir [[build-and-image]]). Un mot de passe connu est une faille, donc trois endroits se soucient de savoir s'il est encore en vigueur : les questions du premier démarrage, l'installateur, et `osyr sys status`. Tous utilisent `factorypw.py`, qui contient trois choses :

1. **Le test.** `still_factory()` lit `/etc/shadow` (il faut donc être root) et compare l'empreinte de chaque compte de `ACCOUNTS` au mot `osyr`. Python 3.13 n'a pas de module `crypt`, donc `matches()` appelle la bibliothèque C `libcrypt`, celle que [[glossary#pam|PAM]] utilise lui-même, par `ctypes`. Elle répond vrai, faux, ou `None` quand elle ne peut pas savoir.
2. **La règle pour un nouveau mot de passe.** `refusal(password, user)` renvoie `None` si le mot de passe est accepté, ou une phrase simple. `refusal_code()` donne aussi un code (`CODES` : `LENGTH`, `FACTORY`, `NAME`, `KEYBOARD`, `REPEATED`, `COMMON`). Le minimum est `MIN_LEN = 12` caractères ; sont refusés le mot d'usine, le nom de l'utilisateur lui-même, les rangées du clavier, un ou deux caractères répétés, et une liste de mots de passe courants dans les sept langues. Le commentaire dit que ce n'est pas un indicateur de robustesse : il ferme les portes ouvertes à n'importe qui. Un test vérifie que `MIN_LEN` est égal à `PASSWORD_MIN_LEN` dans `multiuser.py`, parce que le mot de passe d'une personne verrouille aussi ses fichiers.
3. **Le drapeau.** `update_flag()` écrit `/run/osyr/factory-password` avec les *noms* des comptes qui ont encore le mot de passe d'usine (jamais un secret), et un second fichier vide, `/run/osyr/factory-checked`, qui veut dire « la vérification a été faite ». `warning()` lit le drapeau pour `osyr sys status` ; les utilisateurs ordinaires ne peuvent pas lire le fichier shadow, mais ils peuvent lire le drapeau.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-factory-check}} appelle `update_flag()`. Il est lancé en root par {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.service}} à chaque démarrage, et de nouveau par {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.path}} chaque fois que `/etc/shadow` change (`PathChanged` : `passwd` et `chpasswd` remplacent ce fichier, donc l'avertissement disparaît dès que le mot de passe est changé).

## L'installateur : osyr-install {#install}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-install}} est un programme Python lancé en root depuis la clé (`sudo osyr-install`). Il **efface le disque entier qu'on lui donne**, donc l'essentiel de son code consiste à être prudent.

### Ce qu'il refuse {#refuses}

- Si `/etc/osyr/install.conf` existe déjà, c'est un système installé, et il s'arrête.
- Si `root` a encore le mot de passe d'usine (`factory_problem()`), il s'arrête, parce que le système, compte de root compris, est copié sur le disque. Il dit à la personne de lancer `osyr-firstboot --force` ou `sudo usermod -L root`.
- Si un outil nécessaire manque (`sfdisk`, `mkfs.vfat`, `mkfs.ext4`, `cryptsetup`...) ou si les fichiers [[glossary#grub|GRUB]] du disque ne sont pas dans `/usr/lib/osyr/boot`.
- Le disque source, un disque en lecture seule, ou un disque de moins de 24 Go (`MIN_DISK`) est marqué inutilisable par `disks()` et ne peut pas être choisi. `needed_space()` refuse aussi un disque où le système ne tient pas dans un emplacement ou où il resterait moins de 2 Gio pour les fichiers.
- Rien n'est effacé tant que la personne n'a pas retapé le nom du disque (`--confirm` dans les scripts).

### Les questions {#questions}

Ce qui a été tapé ou collé avant une question simple est retiré, et n'est pas pris pour sa réponse (`yesno.typed`). Dans l'ordre : quel disque ; un résumé de ce qu'il contient et de la nouvelle disposition ; le nom du disque à confirmer ; **chiffrer `/home` ?** (oui par défaut) ; si oui, la **phrase secrète de démarrage** (`passphrase_problem()` : au moins `MIN_PASSPHRASE = 12` caractères, pas les mêmes quelques caractères en boucle, rien qui soit fait surtout de « osyr », d'un nom d'utilisateur, de mots de passe courants, de rangées de clavier ou de comptage ; la longueur compte, pas les sortes de caractères) ; le nom d'utilisateur et le mot de passe de la **première personne** ; et, si c'est chiffré, la **clé de récupération**. La personne doit retaper un groupe de la clé, tiré au hasard (`show_recovery_key()`), avant que quoi que ce soit soit effacé. Avec `--passphrase-file`, la clé est écrite dans un nouveau fichier à la place (`--recovery-key-file`, mode 0600). La phrase secrète est celle du foyer : elle est demandée à chaque démarrage, et chaque personne a encore son propre mot de passe.

### Ce qu'il construit {#layout}

`partition()` écrit cette disposition avec `sfdisk`, avec une signature de disque aléatoire (pour qu'une clé et un disque installé n'en partagent jamais une) :

| Partition | Taille | Contenu |
| --- | --- | --- |
| 1 | 256 Mio (`ESP_MIB`) | FAT32 `OSYR_EFI` : le GRUB UEFI, `grub.cfg` et l'état des emplacements ([[boot-and-slots]]) |
| 2 | un huitième du disque, de 8 à 16 Gio (`slot_size()`) | racine A, ext4, étiquette `osyr-a` |
| 3 | pareil | racine B, ext4, étiquette `osyr-b`, vide jusqu'à la première mise à jour |
| 4 | le reste | `/home`, étiquette `osyr-home` |

### Les étapes de `install()` {#steps}

1. **Libérer le disque** (`free_disk()` : démonter, fermer, désactiver le swap) et s'arrêter si quelque chose est encore utilisé, avant de toucher à la table. À partir de là `ERASED` est vrai, si bien qu'un message d'échec peut dire que le disque ne démarre plus.
2. **Partitionner** et fabriquer les systèmes de fichiers.
3. **Chiffrer `/home`** si demandé : `luks_format()` lance `cryptsetup luksFormat` avec les options de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} (voir plus bas), la phrase secrète dans l'emplacement de clé 0 et la [[glossary#recovery-key|clé de récupération]] dans l'emplacement 1, toutes deux par un tube, jamais par une ligne de commande ni un fichier. Le volume personnel est ensuite fabriqué avec `mkfs.ext4 -O encrypt`, pour que le dossier de chaque personne puisse recevoir plus tard sa propre clé ([[people-and-homes]]).
4. **Monter** la nouvelle racine, le système en marche (un [[glossary#bind-mount|montage lié]] voit la racine sans ce qui est monté par-dessus), l'[[glossary#esp|ESP]] et le dossier personnel. Ce montage lié du système en marche est ensuite rendu privé (`mount --make-private`), pour que ce qu'on monte dessus ensuite ne recouvre pas aussi le système en marche.
5. **Cacher ce que la grande copie ne doit pas prendre.** Des dossiers de ce montage sont recouverts par des `tmpfs` vides (des systèmes de fichiers en mémoire) :
   - ce qui n'appartient qu'à ce démarrage : `/tmp`, `/var/tmp` (où les services ont leurs dossiers temporaires privés)
     et le journal (`VOLATILE_PLACES`). Ils arrivent sous forme de dossiers vides, `/tmp` et `/var/tmp` ouverts à tous
     comme d'habitude (`temp_dirs()`). Les copier échouerait : le dossier d'un service disparaît quand il s'arrête, et
     journald renomme et supprime ses fichiers ;
   - l'état que les services en marche réécrivent (`LIVE_STATE` : wifi, Bluetooth, crontabs, cache du modèle et
     `/var/lib/osyr`), copié à part ensuite ;
   - si c'est chiffré, les endroits privés de `privstate.PLACES` (wifi, Bluetooth, crontabs, journal, cache du modèle),
     qui vont sur le volume chiffré et jamais sur le disque en clair ([[boot-and-slots#privstate]]).
     `make_private_places()` crée d'abord ceux qu'aucun service n'a encore créés, pour que tous soient cachés ; un lien
     ou un fichier sur leur chemin arrête l'installation.
6. **Copier le système** avec `cp -a`, avec un pourcentage. Le `/home` de la clé n'est pas copié. Les masques sont
   ensuite retirés et `copy_live()` copie les dossiers d'état un par un ; si c'est chiffré, `privstate.fill()` met les
   dossiers privés dans `/home/.osyr-state`. Les réseaux wifi de la clé sont ainsi repris. Dans les deux cas, un dossier
   dans lequel un fichier a disparu ou a été remplacé pendant la copie est recopié, avec au plus `VANISH_TRIES` essais en tout (3, dans
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}). Les prompts enregistrés du modèle ne
   sont pas copiés : leur dossier arrive vide. Toute autre erreur de copie arrête l'installation.
7. **Créer la première personne** dans le nouveau système (`first_person()`, avec `chroot`) : il retire le compte `osyr` de la clé, crée le dossier d'état, et appelle `people.create_account()` avec `admin=True`. Cela crée le compte, le dossier personnel chiffré et la [[glossary#recovery-phrase|phrase de récupération]]. La personne a tapé ce mot de passe elle-même, donc le `must_change` du fichier de clé reste désactivé (contrairement à `osyr people add`). La personne est administratrice ([[people-and-homes]]).
   Puis **emporter les réponses du premier démarrage de la clé** (`carry_first_start()`, voir [[install-and-first-start#carry|plus bas]]), si le premier démarrage de la clé est terminé.
8. **Configurer la racine** (`configure_root()`) : `/etc/crypttab`, une ligne dans `/etc/fstab`, et `/etc/osyr/install.conf` (voir plus bas).
9. **Installer GRUB** (`install_grub()`) : les 440 premiers octets de `boot.img` dans le premier secteur (la table de partitions est laissée telle quelle), le noyau BIOS dans l'espace avant la partition 1, `BOOTX64.EFI` sur l'ESP, et le `grub.cfg` et le `grubenv` fabriqués par `slots.grub_cfg()` et `slots.grubenv("a")` ([[boot-and-slots]]).
10. **Synchroniser et nettoyer.** Tout ce qui est monté est démonté à nouveau dans `finally`. Pendant la copie, le verrouillage de l'écran est suspendu (`/run/osyr/no-idle`), parce que l'écran était une fois devenu noir à la fin d'une longue copie.

Ensuite, la personne voit la phrase de récupération et retape deux groupes (`check_phrase()`, jusqu'à cinq tours). Avec `--user-phrase-file`, la phrase est écrite dans un nouveau fichier à la place.

Les fichiers qu'il écrit dans la nouvelle racine :

| Fichier | Contenu |
| --- | --- |
| `/etc/crypttab` | `home UUID=... none luks,tries=0` : systemd demande la phrase secrète sur la console au démarrage, et de nouveau en cas d'erreur de frappe (root est verrouillé, donc le mode de secours n'aiderait pas). Il n'y a pas de `discard`, qui dirait à quiconque a le disque quels blocs sont vides. |
| `/etc/fstab` | `/dev/mapper/home` (ou l'UUID seul) sur `/home`, ext4, `defaults,nosuid,nodev` |
| `/etc/osyr/install.conf` | `DATE`, `DISK_ID` (la signature), `SLOT=a`, `MODEL`, `ENCRYPTED=yes\|no`, `ADMINS=<nom>`. Mode 0644 : des noms et un identifiant, aucun secret. Beaucoup de programmes le lisent pour savoir que « c'est un disque installé ». |

Personne n'est connecté automatiquement sur un disque : l'écran de connexion demande ([[login-and-session]]).

### Les réponses de la clé suivent la première personne : carry.py {#carry}

Le dossier personnel de la clé n'est pas copié, mais ce que son premier démarrage a demandé ne devrait pas être demandé
deux fois. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/carry.py}} tient une liste explicite, et seule cette liste
est emportée :

| Réponse | Fichier dans le dossier personnel |
| --- | --- |
| langue | `~/.config/osyr/lang` |
| clavier | `~/.config/sway/config.d/10-osyr-keyboard.conf` |
| apparence | `~/.config/osyr/theme.conf` (et le fichier sway fait à partir de lui), et `~/.config/osyr/welcome.conf`, l'écran d'accueil du chat ([[desktop#welcome]]) |
| assistant | `~/.config/osyr/ai.json` : les fournisseurs, **avec leurs clés d'API**, l'actif et le second, la température |

Les réponses de la machine (sa langue, son fuseau horaire, le clavier de la console, le wifi) sont déjà dans la copie du
système. Rien d'autre du dossier de la clé ne part : ni les discussions, ni les notes, ni le courrier, ni les données du
navigateur.

L'installateur traite le dossier de la clé comme des données que son compte a pu préparer. `carry.read_file()` ouvre
chaque fichier depuis le dossier vers le bas, un nom à la fois, sans suivre aucun lien, et n'accepte qu'un fichier
ordinaire sous une taille maximale ; chaque fichier est ensuite analysé (une langue et un clavier tirés des listes du
premier démarrage, les noms propres à l'apparence, `ai.json` champ par champ, avec des adresses `http(s)` et des clés
sans caractères de contrôle). Ce qui est écrit est fait des valeurs qui sont passées, jamais des octets lus ; la moindre
erreur dans `ai.json` laisse le fichier entier derrière.

Tout ce que `osyr ai` a pu écrire passe et tout ce qu'il n'a pas pu écrire est refusé ; un lien physique est refusé
aussi. Aucune erreur à cet endroit ne peut arrêter l'installation, pas même un fichier imbriqué trop profondément pour
l'analyseur JSON.

Un fournisseur auquel les conversations seraient envoyées (l'actif ou le second), ou un fournisseur marqué non sûr,
n'est pas utilisé sur le disque sans le oui de la personne. Avant d'effacer quoi que ce soit, l'installateur montre
chacun avec la phrase que montre `osyr ai use` (« Your conversations will be sent to ... », et « sans vérifier le
certificat du serveur » s'il est non sûr) et demande une fois ; Entrée vaut oui. Avec un non, ou dans une installation
scriptée (`--user`), les fournisseurs sont emportés mais le disque démarre avec le modèle local : `active` vaut `local`,
`second` vaut `off` et aucun drapeau `insecure` ne part. La ligne qui dit ce qui a été emporté nomme le fournisseur
utilisé et son serveur.

Écrire demande que le nouveau dossier soit ouvert : il est chiffré avec la clé propre de la personne
([[people-and-homes]]). L'installateur vérifie que le dossier a sa politique de chiffrement, lance `osyr-homekey open`
avec le mot de passe de la personne sur l'entrée standard (comme le fait le module PAM de la connexion), écrit chaque
fichier en 0600 (les nouveaux dossiers en 0700) au nom de la personne via un fichier temporaire renommé à sa place, puis
retire la clé lui-même par le noyau, quoi qu'il arrive autour d'`open` (un délai dépassé, Ctrl+C, une erreur). Il
n'utilise jamais `close` ni `lock` de l'assistant : ils terminent tous les processus de l'uid de la personne. Trois
choses tiennent la session de la clé elle-même hors du nouveau dossier tant que sa clé est chargée : tout montage de la
cible vit sous le dossier de l'installateur `/run/osyr-install`, à root et en 0700 quel que soit l'umask (un dossier
resté là qui n'est pas à root arrête l'installation avant de toucher au disque) ; la première personne ne reçoit jamais
l'uid du compte de la clé (`first_person()` le note comme donné avant de retirer le compte, elle reçoit donc le
suivant) ; et `osyr-homekey create` ne donne le dossier à la personne qu'une fois sa clé retirée. Si à la fin un
démontage ou le retrait de la clé échoue, l'installateur le dit et demande d'éteindre l'ordinateur avant de le
laisser.

Quand le premier démarrage de la clé est terminé, l'installateur écrit aussi le drapeau de la machine
`/var/lib/osyr/machine-setup-done`, et le `firstboot-done` de la personne quand tout ce qui a été répondu a été emporté.
Il dit en une ligne ce qu'il a emporté. Si quelque chose n'a pas pu l'être, il dit quoi et pourquoi, l'installation
continue et le premier démarrage sur le disque redemande. Si le premier démarrage de la clé n'a jamais été terminé, rien
n'est emporté.

### Les paramètres de chiffrement : diskcrypt.py {#diskcrypt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} fait 33 lignes et ne contient que les paramètres, pour qu'aucune valeur par défaut d'un `cryptsetup` plus récent ne puisse les changer en silence : LUKS2, le chiffrement `aes-xts-plain64` avec une clé de 512 bits (XTS la coupe en deux, donc AES-256 pour les données), et la dérivation de clé `argon2id`. Sa mémoire et son temps sont laissés à `cryptsetup` (`PBKDF_MEMORY_KIB = None`), qui mesure l'ordinateur et plafonne la mémoire d'après sa RAM, si bien qu'un ordinateur de 2014 avec 4 Go peut encore ouvrir le disque, en environ 2 secondes. `format_options()` et `pbkdf_options()` donnent les options de ligne de commande ; `osyr-install` et `osyr security status` les utilisent tous les deux.

:::note
Les partitions racine ne sont pas chiffrées : OSYR démarre sans initramfs, donc le noyau doit lire la racine tout seul ([[boot-and-slots]]). Seul `/home` est chiffré, et l'état personnel du système y est déplacé.
:::

## Le premier démarrage : osyr-firstboot {#firstboot}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-firstboot}} est lancé par `osyr-console`, la fenêtre du premier espace de travail, avant l'assistant ([[desktop]]). Il ne fait rien si le fichier drapeau de la personne `~/.local/state/osyr/firstboot-done` existe, sauf lancé avec `--force`. Il écrit ce fichier quand il se termine bien ; l'installateur l'écrit aussi, pour la première personne, quand il a emporté toutes les réponses du premier démarrage de la clé ([[install-and-first-start#carry|plus haut]]), si bien qu'on ne redemande rien à cette personne.

Seules les touches pressées après une question y répondent (`ask` dans le programme, via `yesno.typed` ; v0.76.0). Le
« Press Enter » du premier avis est redemandé tant que des touches continuent d'arriver, et une question « [Y/n] »
compte alors pour non.

Il fonctionne dans l'un de deux **modes**, d'après `mode()` :

- **clé** : pas de `install.conf`, ou un compte qui n'est pas dans `osyr-people`. Un seul passage, avec les anciennes étapes.
- **personne** : un disque installé. Il y a des étapes *personnelles* pour chaque personne, et des étapes *de la machine* seulement pour un administrateur quand la machine n'a pas été configurée (le drapeau appartenant à root `/var/lib/osyr/machine-setup-done`).

| Mode | Étapes, dans l'ordre |
| --- | --- |
| clé | langue, clavier, fuseau horaire, mot de passe, réseau, assistant |
| personne | mot de passe (seulement si un administrateur l'a choisi pour elle), langue (la sienne), clavier, apparence, son propre assistant ; puis, pour un administrateur sur une machine pas encore configurée : langue (celle de la machine), fuseau horaire, réseau, assistant |

Chaque étape est une fonction. Ce qu'elles font :

- **Avant de commencer :** un avis qui dit qu'OSYR est en développement, peut se tromper, et qu'il ne faut pas lui donner de données sensibles. Le chat le montre encore une seule fois, et seulement à une personne sans trace de cette étape (pas de marque `firstboot-done`, par exemple un chat ouvert avant que le premier démarrage ait tourné), puis s'en souvient (`welcome.disclaimer_due()`, [[desktop#welcome]]).
- **Langue** (clé, machine) : écrit `/etc/locale.conf` par `sudo`. La langue propre d'une personne va dans `~/.config/osyr/lang` (`LANG=xx_YY`), lue par `osyr-session`. Les sept langues sont dans `LANGUAGES`.
- **Clavier :** écrit `~/.config/sway/config.d/10-osyr-keyboard.conf` et prévient sway ; sur la clé, il écrit aussi `/etc/vconsole.conf`.
- **Fuseau horaire :** l'un de douze fuseaux ou un nom tapé ; il lie `/etc/localtime` avec `sudo`.
- **Mot de passe** (`set_password`, clé) : on **ne peut pas le sauter**. Il demande un nouveau mot de passe qui passe `factorypw.refusal()`, le fixe avec `chpasswd` (par `sudo -S`, le mot de passe sur l'entrée standard), puis **verrouille root** (`usermod -L root`). Si cela se termine sans ça, le drapeau n'est pas écrit et la question revient au démarrage suivant. Ctrl+D quitte ; Ctrl+C redemande.
- **Mot de passe** (`personal_password`, personne) : seulement quand un administrateur a fixé le premier mot de passe de cette personne (`must_change_pending()` par `osyr-homekey status`). Il lance `osyr-homekey passwd` avec l'ancien et le nouveau mot de passe sur l'entrée standard, parce que le mot de passe verrouille aussi les fichiers de la personne et que sa clé doit être ré-enveloppée ([[people-and-homes]]). Jamais `chpasswd`. Le même mot de passe de nouveau est refusé (`SAME_PASSWORD`). L'aide remplace aussi la phrase de récupération que l'administrateur a vue, et l'étape montre la nouvelle phrase propre à la personne et lui fait retaper deux groupes (`people.own_phrase_step` ; voir [[people-and-homes#must-change]]). Quand aucun changement de mot de passe n'est dû mais qu'une phrase est encore due (le rappel `phrase-due` d'une première connexion interrompue), `owed_phrase_step` demande le mot de passe et fabrique une nouvelle phrase ; laissée vide, elle revient plus tard et ne bloque jamais le premier démarrage. Elle n'est demandée qu'une fois par connexion : `osyr-session` la demande avant le bureau et exporte `OSYR_MUST_CHANGE=done`, que cette étape hérite, donc une phrase sautée là attend la connexion suivante.
- **Réseau :** montre les réseaux wifi (`osyr net wifi scan`), en demande un, et se connecte. Le mot de passe passe par `--password-stdin`.
- **Apparence :** sombre, clair ou classique, avec `osyr ui theme`.
- **Assistant :** `osyr ai advise --measure` mesure la vitesse du modèle local et montre où il devrait tourner ([[model-server]]). Rien ne change à moins que la personne le demande (`osyr ai pair`). L'étape de l'assistant propre à une personne propose seulement de connecter un modèle à elle ; sa clé reste dans son dossier personnel.

Les secrets ne vont jamais sur une ligne de commande. Le programme écrit aussi une ligne dans la trace quand il se termine (`trace.timed("firstboot")`), qui dit « finished » ou quelles étapes ont échoué, jamais ce qui a été tapé ([[diagnostics]]). Une étape qui échoue ne refait pas tout le premier démarrage : elle affiche comment la relancer, et les deux étapes de mot de passe sont les seules qui reviennent.

## Les fichiers de shell : skel {#skel}

Le dossier personnel de chaque personne commence avec deux fichiers, `.bashrc` et `.bash_profile`, issus d'une même source : {{dir:board/osyr/rootfs-overlay/usr/share/osyr/skel/}}. `post-build.sh` les installe dans `/etc/skel`, que `osyr-homekey create` copie dans chaque nouveau dossier personnel chiffré, et dans `/home/osyr` pour la clé ([[build-and-image#postbuild]]).

- `.bash_profile` lit `.bashrc`, et si aucune session graphique ne tourne et que le terminal est `/dev/tty1`, il exécute `exec /usr/bin/osyr-session`. C'est ainsi qu'une connexion sur la première console devient un bureau ([[when-you-log-in]]).
- `.bashrc` fixe une invite colorée et deux alias, `ls` avec des couleurs et `chat` pour `osyr-chat`, seulement dans les shells interactifs, et charge la complétion par Tab de la commande `osyr` ([[osyr-cli#completion]]) et Ctrl+Z / Ctrl+Y pour annuler et rétablir ce que vous tapez à l'invite ([[desktop]]).

Les fichiers d'un dossier personnel appartiennent à la personne, et root ne doit jamais y écrire : un lien planté dans un dossier personnel pourrait faire changer à root autre chose. Les mises à jour ne peuvent donc pas modifier ces fichiers directement. À la place, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-skel-sync}} s'exécute **comme la personne**, appelé par `osyr-session` à chaque connexion, et appelle `sync()` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/skel.py}}. Il suit la même règle à trois voies que le programme de mise à jour du code, avec trois copies de chaque fichier : celui livré maintenant (*new*), celui livré copié la dernière fois (*base*, conservé dans `~/.local/state/osyr/skel-base`), et le fichier de la personne (*current*) :

| Cas | Résultat |
| --- | --- |
| le fichier de la personne est égal au nouveau | `current` : rien à faire |
| le fichier de la personne est égal à la base (jamais modifié) | `installed` : le nouveau est écrit |
| seule la personne l'a modifié | `kept` |
| les deux ont changé, ou la base est inconnue | `conflict` : celui de la personne est gardé, et le nouveau est enregistré sous le nom `<fichier>.osyr-new` |
| la personne l'a supprimé | `kept` : pas remis, tant que le fichier livré n'a pas changé depuis ; s'il a changé, le nouveau est écrit (`installed`) |
| le fichier est un lien, ou autre chose qu'un fichier | `skipped` (un lien est l'arrangement propre de la personne, par exemple un outil de dotfiles) |

`osyr-skel-sync` reconstruit aussi le cache de polices de la personne une fois par image (`osyr/fontcache.py`), et il n'empêche jamais la session de démarrer.

Le dossier {{dir:board/osyr/rootfs-overlay/home/osyr/}} contient des copies **figées** des deux mêmes fichiers. Il ne faut jamais les modifier ni les retirer : un système dont le programme de mise à jour est plus ancien que `skel/` les verrait disparus du nouvel arbre et les supprimerait du dossier personnel de la personne, et `.bash_profile` est ce qui démarre la session. `FROZEN` dans `skel.py` contient leurs empreintes, donc un fichier qui est encore l'un d'eux compte comme intact.

## Valeurs par défaut dans /etc {#etc}

Trois petits fichiers avec lesquels l'installateur et le premier démarrage travaillent :

- {{file:board/osyr/rootfs-overlay/etc/locale.conf}} : `LANG=es_ES.UTF-8`, donc le système démarre en espagnol jusqu'à ce qu'une personne ou un administrateur choisisse une autre langue.
- {{file:board/osyr/rootfs-overlay/etc/vconsole.conf}} : `KEYMAP=es`, le clavier espagnol sur les consoles texte. Sur la clé, le premier démarrage le réécrit ; sur un disque installé, le choix de clavier de la personne va seulement à sway.
- {{file:board/osyr/rootfs-overlay/etc/login.defs}} : ce que lisent les outils shadow (`useradd` et d'autres). Ici : `HOME_MODE 0700` (un nouveau dossier personnel est fermé aux autres), des numéros d'utilisateur et de groupe de 1000 à 59999 (la même plage que `FIRST_UID` et `LAST_UID` dans `multiuser.py`), des empreintes de mot de passe `SHA512`, et les plages des numéros qu'utilisent les conteneurs sans root (`SUB_UID_*`, `SUB_GID_*`, voir [[the-box]]).

## Ce que cela ne fait pas {#limits}

- Cela n'installe pas sur un disque à côté d'un autre système : tout le disque choisi est effacé.
- Seul `/home` est chiffré. La racine du système installé est une copie de l'image publique.
- La phrase secrète de démarrage appartient au foyer : qui la connaît peut démarrer l'ordinateur, mais pas ouvrir le dossier personnel d'une personne, ce qui demande le mot de passe de cette personne.
- Une phrase secrète oubliée ne peut être remplacée que par la clé de récupération, qu'OSYR ne conserve pas.
