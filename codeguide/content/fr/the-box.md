---
id: the-box
title: La boîte : les programmes qui ne sont pas dans OSYR
short: La boîte
summary: Pourquoi le système n'a pas de gestionnaire de paquets, comment osyr box garde un conteneur Debian par personne pour tout le reste, et comment osyr app ouvre des programmes et y tape du texte.
commit: acdc79aa
---

## Pourquoi cette pièce existe {#why}

Le système d'OSYR est **remplacé en bloc** par une mise à jour ([[updates]]) : les fichiers du système en marche sont une image, pas quelque chose qu'une personne modifie paquet par paquet. OSYR n'a donc pas de gestionnaire de paquets (ni `apt`, ni `dnf`). [[glossary#buildroot|Buildroot]], l'outil qui construit l'image ([[build-and-image]]), ne fabrique pas du tout de paquets binaires.

Les gens veulent pourtant plus de programmes : un lecteur vidéo, un outil de dessin, un module Python pour un script. La réponse d'OSYR est **la boîte** : un conteneur avec Debian stable à l'intérieur, où les programmes s'installent avec le propre gestionnaire de paquets de Debian. Un **conteneur** est un ensemble de processus qui voient leur propre copie des fichiers du système tout en partageant le noyau de l'ordinateur. Le programme qui l'exécute est **podman**, qui fonctionne en tant que la personne, sans root.

Il y a une boîte par personne. Elle est fabriquée la première fois que quelque chose est installé. Elle vit dans le propre dossier de la personne (`~/.local/share/containers`), donc une mise à jour du système n'y touche pas. `box.py` ne fait rien lui-même pour le chiffrement : sur un disque installé, la boîte est simplement à l'intérieur du dossier personnel chiffré de la personne ([[people-and-homes]]) ; sur la clé USB, dont le dossier personnel n'est pas chiffré, la boîte ne l'est pas non plus.

:::why
La boîte garde d'abord le système propre. Un programme dans la boîte s'exécute en tant que la personne, voit les fichiers de la personne, affiche des fenêtres et joue du son, et peut lire et modifier les documents (l'en-tête du fichier lui-même le dit). Ce qu'il ne voit *pas*, ce sont les dossiers qui contiennent des clés et des mots de passe, l'état propre d'OSYR et les sockets propres de la session, par lesquels il pourrait agir hors de la boîte, comme le montre la section suivante.
:::

Trois fichiers font la pièce :

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}} : la boîte elle-même, et `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}} : `osyr app list|run|stop`, ouvrir des programmes (ceux d'OSYR aussi).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} : `osyr app type` et `osyr app key`, le clavier d'un programme ouvert.

Tous trois sont des commandes du seul programme `osyr` ([[osyr-cli]]) et répondent dans la même forme de résultat.

## Ce que la boîte voit et ne voit pas {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} construit la boîte avec un seul `podman create` ; ce qu'elle voit est la liste de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view_args}} :

- le dossier personnel de la personne, au même chemin (`-v $HOME:$HOME`) ;
- à la place du dossier d'exécution de la session (`$XDG_RUNTIME_DIR`), **un dossier à lui** (`VIEW`, section suivante) ;
- `/etc/localtime`, en lecture seule ; `/dev/dri` (graphismes) s'il existe ; et le dossier des sockets X11 (`X11_DIR`, `/tmp/.X11-unix`) pour que les programmes qui ne parlent que X11 puissent atteindre le Xwayland de la session.

Lui sont **cachés** les dossiers de la liste `HIDDEN` dans `box.py`, qui vient de `HIDDEN_DIRS` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}} : `.ssh`, `.gnupg`, `.password-store`, les trousseaux de clés, les réglages, conversations et journaux d'OSYR, les enregistrements de Falken, le propre stockage de la boîte, les réglages propres de podman (`~/.config/containers`) et les dossiers où l'autre navigateur trouve des programmes à lancer ou à charger (`BROWSER_CODE_DIRS` : `~/.mozilla/native-messaging-hosts` et ses semblables, [[the-box#other-browser]]). Chacun est recouvert par un dossier vide en mémoire (`COVER`, un petit `tmpfs` monté avec `notmpcopyup`, pour que ce qui est dessous ne soit pas copié dedans). `~/osyr-keys`, dossier de clés pour le shell et les outils de fichiers, est le seul que la boîte ne couvre pas.

Deux détails font tenir la couverture :

1. Chaque dossier caché est **fabriqué avant la boîte**, en privé, si bien qu'un dossier qui apparaît plus tard est couvert aussi.
2. Chaque dossier *au-dessus* d'un dossier caché (`~/.config` au-dessus de `~/.config/osyr`) est monté sur lui-même (`folders_above_hidden`), parce qu'un point de montage ne peut pas être renommé. Sans cela, un programme pourrait renommer `~/.config` et fabriquer un nouveau `.config/osyr` que l'assistant lirait ensuite.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} refuse (`BOX_BAD_FOLDER`) quand l'un de ces dossiers est un lien, un fichier ou n'appartient pas à la personne : le moteur placerait la couverture là où pointe le lien et laisserait libre le vrai nom.

:::note
Les variables de la boîte sont construites à partir de rien (`env_args` ; `podman exec` ne transmet aucune de celles de l'appelant) : l'écran, le serveur de son, la langue. Il n'y a ni `SWAYSOCK` ni socket d'agent ; le bus de la session est coupé par son nom (`DBUS_SESSION_BUS_ADDRESS=disabled:`), si bien que les avis de bureau des programmes de la boîte ne s'affichent pas ; `WAYLAND_DISPLAY` n'est fixé que si le socket sous protection existe ; git dans la boîte garde ses réglages dans `~/.config/osyr-box/gitconfig` (`GIT_CONFIG_GLOBAL`). C'est l'identité de l'utilisateur à l'intérieur (`--userns=keep-id`).
:::

### Le dossier de la session : une liste autorisée {#view}

Le dossier d'exécution de la session contient le bus de la session, le socket du gestionnaire de l'utilisateur, le socket de contrôle de sway, les sockets de PipeWire et les propres fichiers d'OSYR (la boîte aux lettres de la voix, entre autres). Un programme qui les atteindrait pourrait démarrer des programmes hors de la boîte. Depuis le layout 4, la boîte reçoit donc `$XDG_RUNTIME_DIR/osyr-box`, monté là où est le dossier de la session, et {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view}} n'y met que deux choses à chaque démarrage de la boîte (après l'avoir vidé) :

- `pulse/native`, un lien dur vers le socket du serveur de son **propre** à la boîte (plus bas), jamais celui de la session ;
- `wayland-0`, un lien dur vers un socket Wayland que sway traite comme **sous protection** (sandboxed).

Rien de ce qui apparaît plus tard dans le dossier de la session n'est vu depuis la boîte. `box.py` ne touche ce dossier que par des dossiers ouverts sans suivre les liens, parce que les programmes de la boîte peuvent y écrire.

Le socket sous protection est fabriqué par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wlsec.py#sandboxed_socket}}, quelques lignes de Python qui parlent directement le protocole filaire de Wayland : elles demandent à sway, par le protocole `wp_security_context_manager_v1`, un socket d'écoute dont les clients sont marqués comme sous protection (moteur `org.osyr.box`, id d'application `osyr-box`). sway cache alors à ces programmes les protocoles privilégiés : taper ou pointer à la place de la personne, copier l'écran, lire le presse-papiers sans avoir le focus, la liste de toutes les fenêtres, les panneaux au-dessus de tout, l'écran de verrouillage. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#wayland_listener}} fabrique un tel socket par sway (d'après l'identifiant de processus de sway), dans le propre dossier d'OSYR, et le réutilise. Quand sway refuse, la boîte n'a aucun socket Wayland et ses programmes se rabattent sur X11.

### Le son : un serveur à lui {#sound}

Le socket PulseAudio de la session (servi par `pipewire-pulse`) charge n'importe quel module qu'un client demande, et un module s'exécute hors de la boîte. Le `pulse/native` de la boîte est donc le socket de {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-pulse.service}}, une unité utilisateur que `box.py` démarre au besoin (jamais activée). Elle ne charge aucun module qu'un client demande (`pulse.allow-module-loading = false`), ne lit que les réglages de l'image (`PIPEWIRE_CONFIG_DIR=/usr/share/pipewire`) et joue dans le même graphe de son. Quand elle ne peut pas démarrer, la boîte n'a pas de son, jamais le socket de la session.

Une constante, `MICROPHONE` dans `box.py` (`False` depuis la v0.71.0, décision du propriétaire : les programmes de la boîte jouent du son mais ne peuvent pas enregistrer ; aucune commande ne l'active : ce qui ouvre le microphone est une autorisation pour un programme, plus bas), choisit son fichier de réglages : {{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse-mic.conf}} (son en sortie et en entrée) ou {{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse.conf}}, dont les clients arrivent avec l'accès `osyr-box` ; le script WirePlumber {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/scripts/client/osyr-box-access.lua}} (chargé par {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/wireplumber.conf.d/50-osyr-box.conf}}) ne leur donne alors aucun nœud de capture. WirePlumber lui-même ne lit que les réglages et scripts de l'image ({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/wireplumber.service.d/osyr-config.conf}}), si bien qu'un fichier du dossier personnel ne peut pas rendre la capture. Le choix est écrit dans `$XDG_RUNTIME_DIR/osyr/box-pulse.env`, que la boîte ne voit pas ; quand ce fichier nomme l'autre (une session démarrée avec l'interrupteur dans l'autre sens), le serveur est redémarré.

*Nouveau dans la v0.72.0.* Un programme peut tout de même recevoir le
microphone, par un second serveur de son qui n'est pas celui de la boîte : voir « Le terminal de la personne, la caméra et le microphone »
([[the-box#terminal]]).

### Les fichiers que la session exécute : en lecture seule {#session-files}

Un programme de la boîte écrit dans le dossier personnel en tant que la personne, et certains fichiers du dossier personnel sont exécutés plus tard hors de la boîte : par bash, sway, le gestionnaire de l'utilisateur, le serveur de son, git. Ces endroits sont listés dans `zones.py` (`SESSION_FILES`, `SESSION_DIRS` : `.bashrc`, `.profile`, `.config/sway`, `.config/systemd`, `.config/autostart`, `.config/pipewire`, `.gitconfig` et d'autres) et `view_args` monte chacun sur lui-même **en lecture seule** dans la boîte. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#session_places}} fabrique d'abord ceux qui manquent, pour que le montage ait un endroit : vide, sauf `.bash_profile` et `.inputrc`, faits avec ce que bash et readline liraient sans eux (`MADE_CONTENT`). Un lien à cet endroit arrête la boîte avec `BOX_BAD_FOLDER`. `~/.local/bin` et `~/.local/lib` restent modifiables exprès : rien de la session ne s'exécute depuis eux.

### Les réglages de podman {#podman}

Sans aide, podman lit aussi des réglages dans `~/.config/containers`, où un fichier pourrait donner au conteneur suivant un crochet qui s'exécute hors de lui ou y monter n'importe quel dossier. Chaque appel à podman d'OSYR s'exécute avec {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#podman_env}} : `CONTAINERS_CONF`, `CONTAINERS_STORAGE_CONF` et `REGISTRY_AUTH_FILE` pointent vers les fichiers de l'image dans {{dir:board/osyr/rootfs-overlay/usr/share/containers/osyr}}, et les variables qui enverraient podman ailleurs sont retirées (`PODMAN_ENV_DROP`). Ce que les variables ne peuvent pas fermer est fermé en cachant `~/.config/containers` à la boîte. Le {{file:board/osyr/rootfs-overlay/usr/share/containers/osyr/containers.conf}} épinglé dit aussi au réseau de la boîte (pasta) de ne pas faire correspondre l'adresse propre de l'ordinateur dans la boîte (`--map-guest-addr none`). Un dossier qui n'est pas vide là-bas est noté une fois par démarrage dans le journal (`BOX_PODMAN_CONFIG_IGNORED`).

### Le numéro de disposition {#layout}

Ce que la boîte cache peut changer d'une version d'OSYR à l'autre. La boîte porte une étiquette, `osyr.box.layout`, et `box.py` a `LAYOUT` (maintenant 4 : le layout 3 a ajouté les dossiers de l'autre navigateur, le layout 4 le dossier d'exécution propre à la boîte et les fichiers de session en lecture seule). Un montage ne peut pas être ajouté à une boîte qui existe, donc lorsque l'étiquette est inférieure à `LAYOUT`, la commande suivante qui utilise la boîte la refait avec {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#remake}}, en gardant ses programmes (`ensure`). Une boîte à laquelle manque seulement le dossier X11 n'est pas refaite toute seule : `osyr box status` et `osyr app run` renvoient vers `osyr box upgrade`, qui la refait à la main.

Une boîte reçoit sa place quand la mémoire manque au moment où elle est faite (`--oom-score-adj=700`, [[login-and-session#memory]]). Le layout 3 est arrivé dans la même version, donc une boîte plus ancienne refaite d'elle-même reçoit aussi cette place. Une boîte de layout 3 faite sans elle (seulement depuis une compilation entre les deux changements) n'est jamais refaite en silence : `memory_place` lit la valeur avec `podman inspect`, et le démarrage de la boîte et `osyr box status` disent que `osyr box upgrade` la refait.

## Refaire la boîte, en sûreté {#remake}

`remake` est la partie soigneuse de `box.py` :

1. Il regarde d'abord tout ce qui peut refuser (une ancienne boîte restante, `BOX_UPGRADE_LEFTOVER` ; les dossiers ; la place libre, environ la taille de la boîte plus `MIN_FREE_MB`) pour que rien ne soit arrêté pour une refonte qui ne peut pas bien finir.
2. Il arrête la boîte et l'enregistre comme une image (`podman commit`, nom `KEEP_IMAGE`).
3. Il construit la nouvelle boîte à partir de cette image sous un autre nom (`NEW`, `osyr-box-new`) et la démarre.
4. Alors seulement les noms changent : l'ancienne boîte devient `OLD`, la nouvelle prend le nom, l'ancienne est supprimée.

Si quoi que ce soit l'arrête (une erreur, Ctrl+C, la limite de temps du chat), l'ancienne boîte est remise sous son nom. Une commande qui meurt sans avoir la possibilité de le faire est rangée ensuite par la suivante ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#settle}} et `tidy`), pour que personne ne se fasse dire « pas de boîte » pendant que les programmes sont dans un reste. Un fichier verrou (`remake.lock`, `remake_lock`) n'autorise qu'une refonte à la fois ; une autre commande reçoit `BOX_BUSY`. Une refonte est refusée, sans rien arrêter, tant qu'un programme de la boîte s'exécute (`BOX_PROGRAMS_OPEN`, qui les nomme) ou a la caméra (`BOX_CAMERA_IN_USE`) ou le microphone (`BOX_MICROPHONE_IN_USE`, v0.72.0). `osyr box upgrade` le fait à la main.

## Les commandes de `osyr box` {#box-commands}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#register}} les liste :

| Commande | Ce qu'elle fait |
| --- | --- |
| `osyr box status` | si la boîte existe et tourne, ce qui est installé, l'espace libre |
| `osyr box install NAME...` | fabrique la boîte si besoin, puis `apt-get install` à l'intérieur |
| `osyr box remove NAME...` | `apt-get remove --autoremove` ; seulement ce qui a été installé par `install` |
| `osyr box search WORDS...` | `apt-cache search`, les paquets de bibliothèques et `-dev` classés en dernier |
| `osyr box list` | les programmes demandés, et les applications trouvées dans la boîte |
| `osyr box run COMMAND...` | exécute une commande dans la boîte (limite de temps par défaut 120 s, `--timeout`) |
| `osyr box shell [FOLDER]` | un terminal dans la boîte, pour la personne seulement (section suivante) |
| `osyr box term PROGRAM...` | un programme de la boîte avec un terminal, pour la personne seulement ; `--camera` lui donne la caméra, `--microphone` le microphone (v0.72.0) ; `--camera --microphone` les deux dans un conteneur (il faut les deux permissions) |
| `osyr box camera [allow\|forget PROGRAM [FILE]]` | quels programmes de la boîte peuvent utiliser la caméra, pour la personne seulement |
| `osyr box microphone [allow\|forget PROGRAM [FILE]]` | quels programmes de la boîte peuvent utiliser le microphone, pour la personne seulement (v0.72.0) |
| `osyr box repair-home PATH...` | des fichiers du dossier personnel qu'un programme de la boîte a donnés à un autre propriétaire, rendus à la personne |
| `osyr box update` | `apt-get upgrade` dans la boîte ; son indice dit que ce n'est pas la mise à jour d'OSYR |
| `osyr box upgrade` | refait une boîte plus ancienne, en gardant ses programmes |
| `osyr box convert FILE --to FORMAT` | convertit un document avec LibreOffice (section suivante) |
| `osyr box reset` | supprime la boîte et ses programmes, jamais les fichiers de la personne ; demande d'abord |

Quelques détails à connaître :

- **Les noms sont des arguments, jamais du texte de shell.** Un nom de programme doit correspondre entièrement à `PACKAGE` (lettres minuscules, chiffres, `+`, `.`, `-`) et un mot de recherche à `SEARCH_WORD` ; `check_names` refuse les autres avec `BOX_BAD_NAME`. Ils sont passés un par un à `apt-get` par `root(...)`. À l'intérieur de la boîte, la seule ligne de shell restante est une boucle fixe sans aucun mot extérieur (`refresh_apps`).
- **« root » dans la boîte n'est pas root de l'ordinateur.** `root()` lance `podman exec --user 0`, un administrateur à l'intérieur du conteneur seulement.
- **Les listes de paquets** sont retéléchargées quand elles ont plus d'un jour (`LISTS_MAX_AGE`) ; rien n'est installé en dessous de `MIN_FREE_MB` (500 Mo) de libre.
- **L'état** est dans `~/.local/share/osyr/box/` : `installed.json` (ce qui a été demandé, pas les dépendances), `apps.json` (les applications trouvées, voir plus bas), `lists`, `remake.lock`, et `run.out`/`run.err`.
- **Des noms que les gens disent et qui ne sont pas ceux de Debian.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#resolve}} s'exécute avant `apt-get`. Un nom qui n'est pas un paquet Debian (`is_package`, un `apt-cache show`) mais figure dans la table relue {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box_names.json}} (25 noms, par exemple `firefox` pour `firefox-esr`, `python` pour `python3`, `node` pour `nodejs`) est remplacé par le paquet que donne la table. La boîte le dit pendant qu'elle travaille (`firefox: installing Debian's firefox-esr`), le résultat le liste sous `chosen` et `installed.json` garde le nom du paquet. `well_known` relit la table comme des données : une entrée dont le nom ou la cible n'est pas un nom de paquet valide est écartée. Quand la cible n'est pas non plus dans le Debian de la boîte, la réponse est `BOX_NO_SUCH_PROGRAM` avec `debian_name` et la note de la table (pour `telegram`, que Debian 13 ne porte pas `telegram-desktop` et que la version web marche dans le navigateur). Un nom qui est déjà un paquet n'est jamais remplacé.
- **Les erreurs portent un indice pour le modèle** : `install` d'un nom inconnu renvoie `BOX_NO_SUCH_PROGRAM`. Son texte liste jusqu'à cinq noms proches (`similar`, avec `apt-cache search --names-only` pour le nom puis ses deux plus longues parties, les bibliothèques, les `-dev` et assimilés en dernier ; aussi dans `data.similar`) et dit d'utiliser « osyr box search » ; un module Python manquant dans `run` suggère `python3-<nom>` (il n'y a pas de `pip` dans ce chemin).
- **`box run` et les fenêtres.** Il exécute la commande avec des fichiers pour la sortie, pas des tubes, et pendant qu'elle s'exécute il surveille les fenêtres de [[glossary#sway|sway]] ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#new_windows}}). Si une fenêtre de la boîte apparaît, la commande est laissée en marche sur un espace de travail à elle et le résultat dit `running` ; sinon il attend la fin. La sortie donnée au modèle est coupée à `OUT_MAX`.
- **Les commandes de lecture ne créent jamais la boîte.** `search` sans boîte dit `BOX_NOT_CREATED` et explique comment installer.

### Le terminal de la personne, la caméra et le microphone {#terminal}

`osyr box shell` et `osyr box term` ouvrent la boîte dans le propre terminal de la personne : `shell` lance bash avec l'invite `(box)` et les touches d'annulation et de rétablissement d'OSYR (Ctrl+Z, Ctrl+Y, [[desktop#editkeys]] ; `shell_rc` envoie leur texte avec lui, parce que la boîte ne voit pas le fichier), `term` lance un programme (par exemple un outil en ligne de commande qui veut un terminal). Tous deux utilisent {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#terminal_session}} (`podman exec -it`, dans un dossier à l'intérieur du dossier personnel) et tous deux sont **refusés à l'assistant** : {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#person_only}} répond `USER_ONLY` quand l'entrée n'est pas un terminal ou que la variable du chat `OSYR_CHAT_SESSION` est fixée.

La boîte elle-même n'a jamais la caméra. La personne peut la donner à **un seul programme** : `osyr box camera allow PROGRAM` enregistre le fichier auquel il correspond dans la boîte (pour un interpréteur comme `python3`, le fichier du script, jamais l'interpréteur seul) dans `camera.json`, un fichier que la boîte ne voit pas ; `osyr box term --camera PROGRAM` le démarre alors. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} l'exécute dans un second conteneur de courte durée (`osyr-box-camera`) sur les propres fichiers de la boîte, en lecture seule, sans réseau, avec le dossier personnel en lecture seule sauf le dossier où il a été démarré (`camera_writable`), un dossier d'exécution à lui et seulement la caméra choisie, comme `/dev/video0`. Un seul à la fois (un verrou). Un avis de bureau dit quand il démarre et quand il finit, la barre montre `● CAM`, et `camera.log` reçoit une ligne aux deux bouts. Quand le programme est terminé, `box.py` cherche tout processus de la personne qui a encore la caméra ouverte (`camera.holders`, d'après le périphérique lui-même) et le dit dans un avis qui reste (`BOX_CAMERA_STILL_IN_USE`).

**Le microphone, de la même façon** (*nouveau dans la v0.72.0*). Le propre serveur de son de la boîte
ne peut pas enregistrer (`MICROPHONE = False`), et il ne peut pas distinguer les programmes de ses clients, si bien qu'une permission « pour un
programme » ne pourrait pas être tenue à l'intérieur de la boîte. L'autorisation vaut donc pour un programme démarré à part.
`osyr box microphone allow PROGRAM` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_allow}}) écrit le
programme, ou pour un interpréteur le fichier du script, dans `microphone.json` (0600, caché à la boîte) ; `forget` le
retire, et `osyr box microphone` seul les liste. Les deux sont réservés à la personne
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#microphone_refused}} : `USER_ONLY` pour l'assistant ou sans
terminal, et le chat refuse la commande avant qu'elle s'exécute). `osyr box term --microphone PROGRAM` appelle alors
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_session}}. Il construit un conteneur du genre de celui de la caméra
(`osyr-box-mic` : les fichiers de la boîte en lecture seule, pas de réseau, le dossier personnel en lecture seule sauf le dossier où il a été démarré, un seul à la
fois par un verrou, pas de caméra) avec une vue à lui du dossier de la session
(`VIEW_MIC`, faite par `camera_view(..., mic=True)`). Le `pulse/native` de la vue est la prise de
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-mic-pulse.service}}, un second serveur de son démarré pour
l'exécution et arrêté quand le programme se termine. Ses réglages
({{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-mic-pulse.conf}}) ne chargent aucun module qu'un client demande et font
arriver ses clients avec l'accès `osyr-box-mic` ; le script WirePlumber `osyr-box-access.lua` leur donne les vrais
microphones (un nœud de capture d'une carte son ou d'un appareil Bluetooth) et cache tout autre nœud de capture, virtuel ou
peu clair compris. Cette prise est liée dans la vue de ce seul conteneur et nulle part ailleurs, si bien que les programmes de la boîte
n'ont jamais de chemin vers elle. Un avis dit quand le microphone est donné et quand il est rendu, `microphone.log` reçoit une ligne à
chaque bout (programme et heures, jamais ce qui a été entendu), et `osyr box status` dit qui peut l'avoir et s'il est utilisé.
Il n'est pas montré dans la barre (`● TALK` et `● REC` sont les propres enregistrements d'OSYR). Il n'empêche pas le programme d'enregistrer
ce que jouent les haut-parleurs, comme peut déjà le faire tout programme de la boîte, ni de transmettre ce qu'il a entendu par le dossier où il
peut écrire. Une refonte, un `reset` ou une mise à niveau de la boîte est refusé pendant qu'il s'exécute (`BOX_MICROPHONE_IN_USE`).

**Les deux ensemble.** Un programme qui a besoin de la caméra et du microphone, comme un appel vidéo, reçoit les deux avec `osyr box term --camera --microphone PROGRAM`. Jusqu'à la v0.72.0 cela était refusé avec `USAGE` ; maintenant cela appelle {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} avec `with_mic=True`. Le programme a besoin des **deux** permissions, chacune dans sa propre liste : sans celle de la caméra la réponse est `BOX_CAMERA_NOT_ALLOWED`, sans celle du microphone `BOX_MICROPHONE_NOT_ALLOWED`, chacune avec la commande qui l'autorise. Les deux verrous doivent être libres (`BOX_CAMERA_IN_USE`, `BOX_MICROPHONE_IN_USE`), donc rien ne démarre à moins que les deux le soient. C'est un seul conteneur (`osyr-box-camera`, celui de la caméra) qui reçoit le nœud de la caméra et la vue du serveur de son propre au microphone (`VIEW_MIC`). Chaque permission garde son propre avis, sa ligne de journal (`camera.log`, `microphone.log`) et sa trace, et quand le programme se termine le serveur de son du microphone est arrêté et les deux marques sont retirées. Si la vue du microphone ne peut pas être faite, le serveur est arrêté et le refus est noté.

Un programme exécuté comme administrateur de la boîte peut donner des fichiers du dossier personnel à un autre propriétaire, si bien que la personne ne peut plus les ouvrir ; `osyr box repair-home` les rend (`podman unshare chown`), seulement dans le dossier personnel et jamais dans le propre stockage de la boîte.

Le terminal lui-même est réglé contre ce qu'un programme à l'intérieur peut lui demander : {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} coupe OSC 52 (lire ou remplir le presse-papiers) et fait que les propres avis du terminal n'affichent rien.

### Convertir des documents {#convert}

Les programmes de bureautique de Falken ([[falken-apps]]) ont besoin de copies PDF, Word et Excel. `osyr box convert` le fait avec LibreOffice, mais **pas dans la boîte de la personne** : la boîte voit tout le dossier personnel. Chaque conversion s'exécute dans un conteneur jetable fabriqué à partir d'une image `CONVERT_IMAGE` (faite une fois, environ 300 Mo, seulement après `osyr box convert --install`). Ce conteneur n'a pas de réseau, un système en lecture seule, aucune capacité, 2 Go de mémoire, 256 processus, une limite de temps (`CONVERT_TIMEOUT`, 60 s), et LibreOffice s'exécute avec les macros désactivées (`CONVERT_PROFILE`). Il ne voit qu'une **copie** du seul fichier et un dossier de résultat vide. Le résultat n'est copié dehors que s'il existe et ne dépasse pas `CONVERT_MAX_OUT` (200 Mo) ; l'entrée ne peut pas dépasser `CONVERT_MAX_IN` (100 Mo). `convert_path` garde les deux chemins dans le dossier personnel et hors des endroits cachés, de connexion et système, et un fichier existant n'est jamais écrasé (`CONVERT_EXISTS`).

## Ouvrir des programmes : `osyr app` {#app}

L'assistant ne devrait pas avoir à savoir où vit un programme. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}} traite deux sources de la même façon :

- les propres programmes du système, d'après les fichiers `.desktop` de `/usr/share/applications` (`system_apps` ; le terminal `foot` est laissé de côté parce que l'assistant vit dans l'un d'eux) ;
- les programmes de la boîte, lus dans les fichiers `.desktop` à l'intérieur de la boîte et enregistrés dans `apps.json` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#refresh_apps}}).

Un fichier `.desktop` est le fichier texte standard qui dit comment démarrer un programme (`Exec=`), son nom et s'il est caché ; `parse_desktop` et `app_entry` le lisent. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#find}} résout ce que dit la personne : par identifiant, puis par nom, puis par programme, puis par mots contenus ; si plusieurs correspondent, il répond `APP_SEVERAL` et demande lequel.

| Commande | Ce qu'elle fait |
| --- | --- |
| `osyr app list` | les applications Falken intégrées d'abord, puis les programmes du système et de la boîte, avec `running` |
| `osyr app run NAME [FILE...] [--desktop N]` | l'ouvre sur un bureau à lui, ou sur celui qu'on indique (`--desktop` : v0.72.0). Un nom de deux mots sans guillemets (`osyr app run Other browser`) est rassemblé en un seul nom (`name_in_words`) |
| `osyr app move APP DESKTOP` | déplace ses fenêtres vers un bureau (v0.72.0) |
| `osyr app where [APP]` | dit sur quel bureau et quel écran sont ses fenêtres ; sans nom, tous les bureaux (v0.72.0) |
| `osyr app stop NAME [--force]` | ferme ses fenêtres comme le ferait le propre bouton de la fenêtre ; `--force` termine les processus |

`run` choisit le premier espace de travail libre de sway à partir du troisième (`FIRST_WORKSPACE` ; le deuxième est celui du navigateur) et s'y rend ; Super+1 revient à l'assistant (`HOME_WORKSPACE`). Un programme de la boîte est démarré avec `podman exec`. Un programme qui échoue dans les `--wait` secondes (3) est signalé avec son erreur, et la personne est ramenée à l'espace de travail où elle était (`back_to` ; avant, toujours celui de l'assistant) ; celui qui ne connaît que X11 et ne trouve pas d'affichage reçoit `APP_NEEDS_X11` et un indice, qui dit de lancer `osyr box upgrade` si la boîte est ancienne (`x11_hint`). `stop` ferme d'abord les fenêtres (pour que le programme puisse encore proposer d'enregistrer), et ne tue les processus qu'avec `--force` ou quand il n'y avait pas de fenêtre. `builtin()` liste les applications Falken pour que « quels navigateurs avez-vous » ne réponde pas « aucun ». Dans la v0.72.0, `run` dit aussi où est vraiment la fenêtre, telle que {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#await_windows}} la lit dans sway (jusqu'à `WINDOW_WAIT`, 4 secondes ; `DESKTOP_WAIT`, 15, avec `--desktop`) : voir [[the-box#desktops]].

Un nom de plusieurs mots écrit sans guillemets est un piège pour l'analyseur de commandes, qui prend chaque mot après le premier pour un fichier (le 22 décembre 2026 `osyr app run Other browser` a répondu `APP_NO_SUCH_FILE`). `run` appelle donc d'abord {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#name_in_words}} : si le premier « fichier » n'est ni une adresse ni un fichier qui existe, elle essaie le premier mot joint aux suivants, du plus long au plus court, et quand les mots ensemble sont « le navigateur », l'Other browser ou exactement l'id ou le nom d'une application, ils deviennent l'application et le reste demeure ses fichiers. Si un fichier manque vraiment, l'indice le dit maintenant et explique comment donner le nom d'un programme (son id de `osyr app list`, ou entre guillemets).

## Où sont les fenêtres, et comment les déplacer {#desktops}

Dans la v0.72.0. Un **bureau** est ici un des espaces de travail de sway (Super+1 à Super+5 ; chaque bureau vit sur un écran, nommé comme le nomme `osyr screen list` : `laptop`, `monitor`, `monitor 2`). Il est **affiché** quand c'est celui qu'un écran montre. [[glossary#desk]] est le numéro que dit la personne. La raison de ce code est un échec réel (22 déc. 2026) : une personne a demandé le navigateur « sur le bureau 2 », le résultat ne disait rien des bureaux et le modèle a répondu qu'il y était, à tort, et deux fois encore après avoir été corrigé. Depuis, tout résultat qui ouvre un programme dit où est sa fenêtre, lu dans sway, jamais supposé.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py}} fait le travail pour les commandes du chat, les applications Falken et les outils du navigateur :

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#look}} lit une fois l'arbre, les espaces de travail et les sorties de sway dans une `View` ; il ne lit que l'id de conteneur, le pid, l'app id, le bureau et l'écran d'une fenêtre, jamais son titre. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#View.where}} donne `{"desktop", "screen", "desktop_shown"}` (une fenêtre dans le scratchpad de sway n'est sur aucun bureau) et {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#where_pid}} la place d'un processus (de plusieurs fenêtres, celle regardée en dernier, selon l'ordre de focus de sway, jamais simplement la première de l'arbre).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#target}} transforme ce qui a été dit en un bureau : un numéro de 1 à `MAX_NUMBER` (5 ; un qui n'existe pas encore est créé, puisque les touches s'arrêtent à 5), le numéro ou le nom d'un bureau qui existe, ou le nom d'un écran (le bureau qu'il montre). Tout le reste est `APP_NO_DESKTOP` ; un écran éteint le dit.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#move}} envoie les conteneurs au bureau, puis relit sway jusqu'à ce que tous y soient, au plus `VERIFY_WAIT` (1,5 s). Le « succès » de sway n'est jamais cru (sur le portable radeon du projet il l'a dit pour des déplacements qui n'avaient pas eu lieu) : le résultat est `APP_MOVE_FAILED`, avec où sont vraiment les fenêtres.

`osyr app move` et `osyr app where` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#move}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#where}}) prennent ce que la personne a nommé : une application, `chat`, `front` (la fenêtre de devant) ou `browser`. Les mots « sur le bureau numéro » avant le chiffre, dans les sept langues, ne font pas partie du nom (`split_move`). Les résultats portent la place comme champs de données (`desktop`, `screen`, `desktop_shown`, et `windows` quand elles sont sur plusieurs bureaux), `osyr app list` ajoute `desktops` et `screens` à un programme ouvert, et les résultats des outils du navigateur les portent aussi ([[falken-apps#browser]]). Rien n'est mémorisé : un programme déplacé y reste pour la session, et au démarrage suivant il s'ouvre de nouveau sur un bureau à lui. Les erreurs :

| Code | Quand |
| --- | --- |
| `APP_NO_SESSION` | pas de sway à interroger |
| `APP_NO_DESKTOP` | ce n'est pas un bureau (ou c'est un écran éteint) |
| `APP_NOT_RUNNING` | le programme n'a pas de fenêtre |
| `APP_MOVE_FAILED` | sway n'a pas mis les fenêtres là ; le résultat dit où elles sont |
| `APP_WINDOW_GONE` | la fenêtre s'est fermée pendant le déplacement |
| `APP_FRONT_GONE`, `APP_FRONT_NONE` | la fenêtre de devant n'est plus là, ou il n'y en a aucune en dehors du chat |
| `APP_OWN_WINDOW` | fenêtre privée propre à OSYR (le coffre, une question) : jamais déplacée |
| `APP_DESKTOP_FIXED` | on a demandé que le navigateur d'OSYR quitte le bureau 2, où vit sa barre d'onglets |

Trois décisions de `app.py` méritent d'être connues :

- **Ce que veut dire « le navigateur ».** Une fois Firefox installé, c'est l'Autre navigateur ([[the-box#other-browser-main]]). Sans lui, `said_browser` et `browser_meant` lisent l'ordre de focus de sway et répondent `own` (le navigateur d'OSYR, par défaut) ou `other` ; `run`, `move` et `where` utilisent ce seul sens. Le navigateur propre d'OSYR s'ouvre avec son outil, donc `osyr app run browser` sur lui donne `APP_BUILT_IN` sauf s'il a une fenêtre.
- **La fenêtre de devant figée.** `front` et `this window` désignent la fenêtre figée quand la demande a commencé, pas le focus en direct, qui peut être alors la fenêtre du chat elle-même. Le chat donne à chaque commande `osyr app` cette fenêtre dans la variable d'environnement `OSYR_FRONT_WINDOW` (`FRONT_ENV` ; [[voice-anywhere#front-env]]), et `front_window` la relit avec `still_there` : la même fenêtre, ou `APP_FRONT_GONE`. Voir [[glossary#front-window-freeze]].
- **Une fenêtre nouvelle, pas une ancienne.** `run` note les fenêtres du programme avant le démarrage, pour que seule une fenêtre nouvelle soit celle qu'il a ouverte. Un programme qui n'a pas encore de fenêtre répond `window_seen: false` et l'indication « ne l'ouvre pas une seconde fois » (`not_seen`), jamais une place devinée. [[glossary#place]] est le nom de ces champs.

## Taper dans un programme : `osyr app type` et `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} permet à l'assistant d'appuyer sur des touches dans un programme ouvert. Il utilise `wtype`, le clavier virtuel de Wayland. Il n'a **pas de souris et pas de vue de la fenêtre** ; l'en-tête le dit.

Chaque appel passe par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}} :

1. `target` trouve la fenêtre et **refuse** (`TYPE_REFUSED`) un terminal (y taper contournerait les vérifications du shell, [[guards]]), une fenêtre Falken et l'invite flottante (`osyr-ask` ; la personne y répond), une fenêtre de navigateur (on utilise plutôt les outils du navigateur), une fenêtre pendant que la propre fenêtre du coffre de mots de passe est ouverte, et une fenêtre dont le titre ressemble à un mot de passe ou à une connexion (`SECRET` ; seul le titre est connu). Le titre d'un navigateur n'est jamais dit à l'assistant (`told_title`) : une page le fixe.
2. Il **interroge la personne**, en montrant ce qui sera tapé et où. Dans un terminal, il demande oui/non ; pour l'assistant, il renvoie `CONFIRM_REQUIRED` avec un jeton (une empreinte de l'application et du texte), qu'un second appel passe sous la forme `--confirm`.
3. Il donne le focus à la fenêtre et vérifie que sway le lui a vraiment donné ; si une autre fenêtre l'a pris, rien n'est tapé.
4. Il exécute `wtype`, attend `LOOK_SECONDS` (1 s) pour que la personne voie le résultat, et rend le focus.
5. Il relit le titre et signale une boîte de dialogue que les touches ont ouverte (`opened`).

Les limites viennent du fichier : au plus `MAX_TEXT` (4 000) caractères par appel, pas de caractères de contrôle sauf retour à la ligne et tabulation, des touches seulement dans l'ensemble autorisé (`parse_keys`) : lettres, chiffres, F1 à F12 et les touches nommées, avec ctrl, alt ou maj, jamais Super et jamais ctrl+alt ensemble (ceux-là agissent sur la session).

:::note
L'indice de la réponse dit que taper n'est **pas** enregistrer : enregistrer est une autre pression de touche. L'assistant ne peut pas voir la fenêtre, on lui dit donc de demander à la personne ce qu'il y a à l'écran. Comment l'assistant utilise ces outils est dans [[assistant]].
:::

## L'autre navigateur : un programme qu'OSYR télécharge mais ne construit pas {#other-browser}

Certains sites ne fonctionnent pas dans le navigateur Falken (cog, [[falken-apps]]). Pour eux, OSYR propose un **autre
navigateur** : le Firefox ESR de Mozilla lui-même, sans modification. C'est le seul programme hors de la boîte
qu'OSYR ne construit pas, il a donc son propre chemin. Ses versions de sécurité arrivent toutes les deux semaines, plus
vite que les images, il n'est donc **pas dans l'image** : l'image ne porte que ses bibliothèques, la clé de version de
Mozilla ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/firefox}}, avec un plancher de version), ses réglages
({{file:board/osyr/rootfs-overlay/etc/firefox/policies/policies.json}}), l'installateur et le lanceur. Les noms que lit
une personne disent « Other browser », jamais la marque du fabricant.

Les réglages sont les politiques d'entreprise de Firefox, copiées à côté de chaque version installée. Elles désactivent les mises à jour par le navigateur lui-même, la télémétrie, les études, les comptes et le gestionnaire de mots de passe du navigateur, et, depuis le 21 déc. 2026 (décision du propriétaire), elles coupent les outils de développement (`DisableDeveloperTools`) et installent deux extensions (`ExtensionSettings`). Le bloqueur de publicités uBlock Origin est récupéré par Firefox lui-même, dans la boutique de Mozilla en https, la première fois que le navigateur s'ouvre, et Firefox vérifie la signature de Mozilla. L'extension propre d'OSYR, celle qui laisse l'assistant travailler dans le navigateur ([[falken-apps#firefox]]), est installée de force depuis un fichier de l'image, `/usr/share/osyr/firefox/falken-browser.xpi` ; Mozilla ne la signe pas, donc la politique met aussi `xpinstall.signatures.required` à faux (verrouillé ; cela ne marche que dans la version ESR). La personne peut ajouter d'autres extensions, mais seulement depuis la boutique de Mozilla (`install_sources`). `tests/otherbrowser_cases.py` exige exactement cela : ces deux-là sont les seules extensions installées, et les outils de développement sont désactivés. La politique verrouille aussi à vrai la préférence `datareporting.policy.dataSubmissionPolicyBypassNotification`, si bien que la fenêtre de bienvenue du premier lancement du navigateur (les conditions d'utilisation et l'avis de confidentialité de son éditeur) n'est pas montrée : tant qu'elle est ouverte, aucun onglet ne peut changer, ceux de l'assistant compris. Les conditions s'appliquent toujours au programme ; la télémétrie reste désactivée.

**L'installateur**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py}}, ne s'exécute que dans
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update@.service}}, avec son propre compte
`osyr-firefox`, seul autorisé à écrire dans `/home/.osyr/firefox` (une copie pour chaque personne et les deux emplacements du système).
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}} fait une vérification :

1. Il demande à Mozilla le numéro de l'ESR actuel et refuse un numéro plus ancien que ce qui est installé ou que le plancher.
2. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#verify_signature}} vérifie avec `gpg` la liste
   des hachages de la version contre la clé primaire épinglée (`PINNED`) ; le fichier de clé de la version peut apporter
   une nouvelle sous-clé de signature, jamais une autre clé.
3. Le SHA-512 du téléchargement doit correspondre à cette liste avant que rien ne soit ouvert.
4. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#unpack}} ne prend que des fichiers et dossiers
   ordinaires sous `firefox/` (ni liens, ni périphériques, ni `..`, ni bits setuid) dans un dossier neuf.
5. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#set_link}} change le lien `current` en un seul
   renommage et garde la version d'avant comme `previous`, pour
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#rollback}}.

Rien n'est téléchargé tant qu'une personne ne l'a pas ouvert une première fois ; ensuite
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update.timer}} vérifie chaque jour. Chaque exécution écrit
`state.json`, que lisent le lanceur, `osyr sys status` et le rapport de problème. Il garde l'heure à laquelle Mozilla a signé chaque version installée : une version signée il y a plus de `STALE_DAYS` (56) jours est signalée en retard même si chaque vérification la dit la dernière, car un réseau qui répondrait à la place de Mozilla pourrait sinon la figer.

**Sans réseau.** La minuterie se rattrape dès que l'ordinateur démarre ou se réveille, souvent avant que les noms puissent être résolus. Une vérification qui n'échoue que pour cela (`network_down` : noms, route, délai dépassé, connexion refusée ou coupée ; jamais un certificat, une signature ou une empreinte) est retentée par la même exécution ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}}) : celle de la minuterie après 20, 40, 80, 160 et 300 secondes, celle d'une personne une fois après 5. Avant le dernier essai, aucun échec n'est enregistré. L'erreur est alors enregistrée et montrée par `status` et `osyr sys status`, mais la notification à l'écran se tait tant que la dernière vérification réussie date de moins de `QUIET_HOURS` (48) heures et que moins de `QUIET_RUNS` (3) exécutions quotidiennes d'affilée se sont terminées sans réseau, sauf si un autre échec a eu lieu depuis ou si le navigateur est aussi en retard ou ancien. Seule cette notification de réseau est fermée dès qu'une vérification ultérieure réussit ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#watch_notice}}) ; toute autre reste jusqu'à ce que la personne l'écarte.

**Le lanceur**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Super+Maj+B, ou
`osyr app run "Other browser"`, parce qu'il fournit un fichier `.desktop`), le démarre dans
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}} : s'il manque, il le demande à l'installateur
par une seule règle sudo et attend ; il vérifie que chaque fichier installé appartient à `osyr-firefox`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}) ; il nettoie l'environnement, utilise un
profil sous `~/.local/share/falken/` que les outils de fichiers ne voient jamais ([[guards]]) et place la fenêtre sur l'espace de travail 2, celui du navigateur, d'après son pid (`place` ;
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#browser_desktop}} donne un bureau libre à partir du 3 tant qu'une fenêtre du navigateur de Falken est sur le 2). Lancé par l'assistant, il s'ouvre vide :
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} refuse alors une adresse. Il refuse aussi de démarrer tant que l'un des dossiers où le navigateur trouverait des programmes à lancer contient quelque chose ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}) : l'autre navigateur n'en apporte aucun. L'assistant n'a pas d'outils dedans, sauf si la personne active un réglage ([[falken-apps#firefox]]). `osyr update other-browser status|now|rollback` montre et pilote le même état.

**Un seul placeur pour sa fenêtre.** Nouveau dans la v0.72.0. Avec `osyr app run "Other browser" --desktop N`, `app.py` passe le bureau dans `OSYR_OTHER_BROWSER_DESKTOP` (`DESKTOP_ENV`) et le lanceur est l'**unique placeur** de sa fenêtre ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#asked_desktop}} la lit ; `place` déplace la fenêtre puis relit sway pour noter où elle est). `run` attend le lanceur (`LAUNCHER_WAIT`, 25 s) et vérifie seulement où est la fenêtre : il ne la déplace jamais une seconde fois. Sans `--desktop`, le lanceur choisit lui-même le bureau (2, ou un libre) et `run` n'en choisit pas un de son côté (cela lui avait fait sauter un bureau : le résultat disait 3 et la fenêtre était sur le 4). Une copie déjà ouverte est seulement ramenée devant (et reçoit l'adresse, s'il y en a une : [[the-box#other-browser-main]]), et le résultat de `osyr app run` dit `already_open`. `run` donne au programme qu'il lance un environnement sans `OSYR_FRONT_WINDOW` et (sauf pour ce lanceur) sans `OSYR_OTHER_BROWSER_DESKTOP`. Si le lanceur n'a pas fini après cette attente et qu'un bureau a été demandé, aucun emplacement n'est lu, car il peut encore déplacer la fenêtre : la réponse est celle de « non vue » (`window_seen` faux, l'indice nomme `osyr app where`), jamais `APP_MOVE_FAILED`. `place` déplace toutes les fenêtres du processus du lanceur, pas seulement la première ; quand le navigateur ramène les fenêtres de la dernière fois, il attend aussi les suivantes ([[the-box#other-browser-quit]]).

**Le rappel du coffre** (nouveau dans la v0.72.0). Le coffre de mots de passe remplit Firefox seulement tant que l'usage de Firefox par l'assistant est activé, sans second interrupteur, donc OSYR le rappelle **une seule fois, pour toujours**. Après avoir placé la fenêtre, `launch` appelle {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#remind_at_launch}} : quand un coffre existe et que l'interrupteur est éteint, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#show_vault_reminder}} montre `VAULT_REMINDER` comme avis du bureau (pas une question), avec la commande qui allume l'interrupteur. Il écrit d'abord la marque `vault-firefox-reminded` dans le dossier d'état de la personne ; si on ne peut pas l'écrire (disque plein ou en lecture seule), il écrit à la place un indicateur dans `$XDG_RUNTIME_DIR`, donc il vient une fois par session, et sans l'un ni l'autre il n'est pas montré (`reminded` lit les deux). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#vault_made}} fait de même quand un coffre est créé ou importé alors que l'autre navigateur est installé ([[everyday-tools#passwords]]), et `osyr passwords status` répète la ligne à chaque fois tant que l'interrupteur est éteint. Il regarde d'abord l'interrupteur puis, à peu de frais, si une version est en place (`looks_installed` ; la vérification complète de chaque fichier, `installed`, était trop lente pour un statut). Voir [[glossary#vault-reminder]].

**Les noms.** Rien dans OSYR ne dit « Firefox » dans ses propres libellés, mais les gens et les modèles le disent. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_other_browser}} reconnaît Firefox, Mozilla, Mozilla Firefox et Firefox ESR en toute casse (et « other browser » dans les sept langues ; un mot de plus, comme « firefox beta », n'est pas reconnu), et `find` choisit alors l'autre navigateur, sauf s'il existe une application avec exactement cet id. `osyr app list` montre sa ligne comme « Firefox » avec son état : installé, pas encore téléchargé, en cours de téléchargement ou pas sûr à ouvrir (`other_browser_state`, qui ne change rien). Quand le lanceur répond avec le code 75 (`INSTALLING`, il est en train d'être récupéré), `osyr app run` le dit et ce n'est pas un échec. `osyr box install firefox` marche toujours, mais son indice dit qu'OSYR a déjà Firefox comme autre navigateur ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}). Le cache de l'autre navigateur est gardé à côté de son profil (`cache_dir` ; le lanceur fixe `XDG_CACHE_HOME`), et non dans `~/.cache/mozilla`, où la v0.69.0 l'avait laissé. `own_processes` lit `/proc` une seule fois pour toute la liste des applications, qui était lente avec le navigateur ouvert.

### Firefox est « le navigateur » une fois installé {#other-browser-main}

*Nouveau dans la v0.76.0.* {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#the_browser}} est l'unique décision de ce qu'est « le navigateur » : Firefox quand une
version est en place, le navigateur de Falken (cog) sinon. Elle ne fait qu'une vérification sommaire ; le lanceur vérifie toujours
chaque fichier avant de lancer quoi que ce soit. Avec Firefox installé, « ouvre le navigateur », Super+O, Super+T, un lien
choisi dans un terminal, `osyr browser open` et les liens web des autres programmes vont vers lui, en le démarrant s'il est
fermé ([[falken-apps#routing]]). Ce qui est tapé dans une fenêtre du navigateur de Falken ou dans sa barre d'onglets y
reste.

- **Les liens des autres programmes.** {{file:board/osyr/rootfs-overlay/etc/xdg/mimeapps.list}} désigne
  {{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-link.desktop}} comme programme des liens `http` et `https` ; il lance
  `osyr-other-browser --link ADRESSE`. Quand Firefox n'est pas installé, il ne fait rien : un lien ne déclenche jamais un
  téléchargement.
- **`--open ADRESSE`** est la voie par laquelle arrivent les demandes de la personne elle-même venant du côté des outils du
  navigateur. Quand cette copie ne peut pas être utilisée (en cours d'installation, à moitié installée, qui se ferme juste
  après son démarrage, ou refusée comme peu sûre), le lanceur dit pourquoi et se termine avec `UNUSABLE` (5), et
  l'appelant ouvre le navigateur de Falken à la place ; pour `--link`, le lanceur y ouvre l'onglet lui-même
  (`open_in_falken`).
- **Une copie déjà en marche** est ramenée devant et reçoit l'adresse dans un nouvel onglet par l'extension d'OSYR, parce
  que Firefox est lancé avec `--no-remote` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#hand_over}} ; il attend jusqu'à `HAND_WAIT`, 8 secondes, l'hôte de
  l'extension). Cela fonctionne que la personne laisse ou non l'assistant utiliser Firefox ([[falken-apps#person-open]]). En
  cas d'échec, un avis demande de taper l'adresse dans sa fenêtre ; l'adresse n'est jamais mise dans le presse-papiers.
  `--open` se termine alors avec `NOT_HANDED` (4).
- **Un seul lanceur à la fois** cherche une copie en marche et en lance une ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#start_lock}}, un fichier de verrou dans le
  dossier d'exécution de la session), sans quoi deux liens à la fois lanceraient deux copies sur un même profil.
- **Les adresses.** Le lanceur rend d'abord l'adresse en ASCII pur ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#ascii_url}}). Le nom d'hôte peut contenir un tiret
  bas (les noms d'un réseau domestique), et un `@` n'est refusé qu'avant la fin de l'hôte, pas plus loin dans le chemin ou
  la requête.
- **Le mode discret** (la personne a parlé depuis une autre fenêtre) fixe `OSYR_OTHER_BROWSER_STAY` : Firefox est démarré
  ou reçoit l'adresse sans déplacer la personne.

### Le fermer dans l'ordre, pour que ses fenêtres reviennent {#other-browser-quit}

*Nouveau dans la v0.75.0.* Firefox a un réglage à lui, « Ouvrir les fenêtres et onglets précédents ». Il ne marchait pas quand la personne se déconnectait ou éteignait l'ordinateur : tous les programmes recevaient SIGTERM (le signal qui demande à un programme de se terminer) au même moment, et Firefox ESR 153 en meurt aussitôt, sans noter ses fenêtres ouvertes. Quand ses fenêtres sont fermées l'une après l'autre, il se termine de lui-même et les enregistre toutes. OSYR ferme donc ses fenêtres avant la fin de la session, dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#quit_in_order}} :

1. il trouve la copie en marche de la personne (`_ours` : son processus, ce profil, le fichier programme de l'installateur). S'il n'y en a pas, il rend la main aussitôt ;
2. il lit si la personne a choisi de rouvrir les dernières fenêtres (`reopens` lit le `prefs.js` du profil, sans jamais l'écrire) et, si oui, garde en mémoire le dernier enregistrement que le navigateur en a fait (`recovery.jsonlz4`) ;
3. il demande à sway de fermer chaque fenêtre de ce processus, et attend tant qu'elles continuent de se fermer (si sway a déjà disparu, Firefox se termine de lui-même, et SIGTERM ne vient qu'après 5 secondes, `NO_SCREEN`) ;
4. si aucune fenêtre ne se ferme pendant 3 secondes (`STUCK`), d'habitude parce qu'une page demande « quitter cette page ? », il envoie SIGTERM, et {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#put_back}} remet l'enregistrement de l'étape 2 à la place d'un plus récent qui n'a que les fenêtres restantes. Ce qui a changé après cet enregistrement manque. Pour une personne qui ne rouvre **pas** ses fenêtres, il demande une seconde fois avant SIGTERM, parce qu'après une fin brutale Firefox ramènerait des fenêtres qu'elle a choisi de ne pas revoir ;
5. il attend 15 secondes au plus en tout (`QUIT_WAIT`) et n'envoie jamais SIGKILL. Le journal reçoit une seule ligne, avec seulement des codes et des comptes.

Trois moments l'appellent :

| Quand | Qui l'appelle |
| --- | --- |
| « Log out » | `osyr-logout`, avant que sway se termine ([[login-and-session#logout]]) |
| le bureau s'est terminé d'une autre façon | `osyr-session`, avant de se terminer |
| l'ordinateur est éteint ou redémarré, quelle que soit la façon de le demander | l'unité {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-other-browser-quit@.service}} |

L'unité s'exécute au nom de la personne, pas de root, et fait son travail quand on l'**arrête** (`ExecStop=osyr-other-browser --quit`, `TimeoutStopSec=20`). Le gestionnaire utilisateur de chaque personne qui se connecte en amène une avec lui ({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-other-browser.conf}}). Le reste n'est qu'une question d'ordre. systemd arrête les choses dans l'ordre inverse de celui où il les démarre : l'unité démarre donc après {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-session-end.target}}, et chaque session de connexion ({{file:board/osyr/rootfs-overlay/etc/systemd/system/session-.scope.d/osyr-session-end.conf}}) et chaque console en texte vient avant cette cible. À l'extinction, Firefox est fermé d'abord, tant que sway tourne encore, et les sessions sont arrêtées après.

**Rassembler de nouveau les fenêtres.** Au démarrage suivant, Firefox ouvre chaque fenêtre sur le bureau que la personne regarde à ce moment-là. `launch` demande à {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#restores}} avant de démarrer le navigateur : des fenêtres vont-elles revenir, à cause du réglage ou parce que la dernière fin a été brutale ? Si oui, `place` continue après la première fenêtre jusqu'à ce qu'il n'en soit plus venu pendant 4 secondes (`SETTLE`), 20 secondes en tout au plus, et déplace chacune, une fois, vers le bureau du navigateur. Une fenêtre que la personne emmène ensuite ailleurs y reste.

OSYR n'active jamais le réglage : c'est le choix de la personne, et aucune règle de l'image n'y touche. Les autres fenêtres du bureau, celles d'OSYR, ont leur propre façon de revenir ([[desktop#restore]]). Depuis la v0.76.0, `osyr ui restore` lance aussi Firefox à la connexion s'il était ouvert ; un lanceur lancé par la restauration (`OSYR_OTHER_BROWSER_RESTORE`) sans adresse n'affiche aucun avis et ne télécharge rien.

## Ce que cela ne fait pas {#limits}

- La boîte est une commodité, pas un mur de sécurité complet : un programme qui s'y trouve s'exécute en tant que la personne et peut modifier ses documents. Elle ne peut atteindre ni le bus de la session, ni le socket de contrôle de sway, ni le serveur de son de la session, mais elle peut ouvrir une fenêtre qui ressemble à celle d'OSYR (sway n'y dessine aucune marque), et les programmes X11 de la boîte ne sont pas tenus à l'écart les uns des autres.
- Git exécuté hors de la boîte dans un dossier où un programme de la boîte a pu écrire exécute ce que ce programme a mis dans `.git/config` ou dans ses crochets ; `docs/SECURITY.md`, section 4, donne la liste complète de ce que la boîte peut et ne peut pas faire.
- `osyr app type` ne peut savoir si une fenêtre demande un secret que par son titre.
- Les programmes de la boîte ne sont pas mis à jour par la mise à jour d'OSYR ([[updates]]) ; `osyr box update` le fait, et seulement quand on le demande.
- Quand une fenêtre de l'autre navigateur ne s'est pas fermée à temps, ses fenêtres reviennent comme elles étaient au dernier enregistrement du navigateur, pas à la dernière seconde ; et s'il ne se termine pas dans les 15 secondes, OSYR n'attend pas plus longtemps.
- L'assistant ne lit ni ne pilote l'autre navigateur, sauf si la personne l'active ; sa chaîne de confiance est décrite dans `docs/SECURITY.md`, couche 17.
