---
id: guards
title: Les garde-fous : ce que l'assistant peut exécuter, et les questions qu'il pose
short: Garde-fous et questions
summary: Le code fixe entre le modèle et le système : le classeur de commandes shell, les endroits protégés, la question oui/toujours/non, les commandes d'administrateur et le chemin de retour des outils de fichiers.
commit: be28ecde
---

## Pourquoi cette pièce existe {#why}

L'assistant est un petit modèle de langage. Il est utile parce qu'il peut exécuter des commandes, et il est dangereux pour la même raison : il peut mal lire une demande, copier une commande nuisible depuis une page web qu'il a lue, ou simplement se tromper. OSYR place donc du **code fixe** entre le modèle et le système. Le modèle propose ; ce code décide, et la personne a le dernier mot. Aucune partie de cette décision n'est prise par le modèle, et le modèle ne peut pas la changer.

Le code fait trois choses :

1. **Classer** chaque commande shell avant qu'elle s'exécute : la laisser passer, interroger la personne, ou la refuser.
2. **Protéger des endroits** : les clés, les mots de passe, les fichiers propres d'OSYR et les fichiers lus à la connexion ne sont jamais touchés en silence.
3. **Garder un chemin de retour** : les fichiers que l'assistant écrit sont d'abord sauvegardés, et `osyr files undo` les remet en place.

:::why
Le classeur est une liste de motifs, et une liste peut être contournée. Il protège contre les *erreurs* du modèle ; ce n'est pas un mur contre une attaque déterminée. Son propre en-tête le dit ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}}). Les vraies limites viennent d'ailleurs : le shell s'exécute en tant que la personne, jamais en root ; root demande `sudo` et le mot de passe de la personne ; et le système de base est remplacé en bloc par les mises à jour ([[security-hardening]]). La seule règle qui rend la liste sûre à utiliser est : **tout ce que le classeur ne comprend pas fait l'objet d'une question, jamais d'un passage.**
:::

## Où cela s'exécute {#where}

Tout commence dans `run_shell` de {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat#run_shell}}, la fonction derrière l'outil `shell` de l'assistant ([[assistant]]). Dans l'ordre :

1. `shellguard.classify()` donne un verdict.
2. Un blocage est renvoyé au modèle comme une erreur avec un indice ; rien ne s'exécute.
3. Si le contenu d'un fichier allait vers un fournisseur distant, la personne est interrogée d'abord.
4. Un verdict « confirm » est comparé aux permissions enregistrées ; si aucune ne convient, la personne est interrogée.
5. Si une partie de la commande utilise `sudo`, le mot de passe est vérifié (`security.verify`).
6. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py#run}} exécute la commande.
7. Chaque requête est écrite dans une ligne d'audit (`audit` dans `shell.py`) : la commande, la classe, la réponse, le code de sortie.

Le fichier d'audit est `~/.local/state/osyr/shell.log`. Il reste sur l'ordinateur et `osyr-diag` ne le collecte pas.

## Le classeur {#classifier}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#classify}} prend le texte de la commande, le dossier courant et le dossier personnel, et renvoie un dictionnaire. Sa `class` est l'un de trois mots :

| Classe | Sens | Ce que fait le chat |
| --- | --- | --- |
| `pass` | elle ne fait que lire | l'exécute sans demander |
| `confirm` | elle change quelque chose, ou ne peut pas être analysée | interroge la personne |
| `block` | ne jamais exécuter | ne l'exécute pas ; dit pourquoi au modèle |

Un blocage a aussi un `code`, pour que le modèle sache quoi faire ensuite : `BLOCKED` (dangereux), `INTERACTIVE` (a besoin d'un clavier), `USE_OSYR_TOOL` (utiliser l'outil `osyr` au lieu du shell), `USER_ONLY` (seule la personne peut le faire), `TOO_WIDE` (cela lirait tout un dossier avec un endroit caché à l'intérieur) et `USE_OTHER_COMMAND` (`dmesg`, fermé aux comptes ordinaires ici : l'indice nomme `journalctl -k`). Le dictionnaire liste aussi les fichiers dont le contenu atteindrait le modèle (`reads`), si `sudo` est utilisé (`root`), les fichiers de connexion qu'elle écrirait (`login`) et les noms qu'elle enverrait au réseau que la personne n'a pas tapés (`sends`).

### Les couches {#layers}

`classify` travaille par couches, du peu coûteux et strict au détaillé :

1. **Forme du texte.** Plus de 4 000 caractères, ou un caractère qui ne s'affiche pas à l'écran (un retour chariot, un caractère de contrôle, des marques de direction du texte) est bloqué : de tels caractères pourraient cacher une partie de la commande dans la question que lit la personne.
2. **Motifs bruts** (`RAW_BLOCK`) : une fork bomb, du code envoyé par `curl` ou `wget` dans un shell ou un interpréteur, et les propres sockets de contrôle d'OSYR sont bloqués où qu'ils apparaissent dans le texte.
3. **Analyse lexicale** (`lex`, `scan`) : le texte est découpé en commandes simples comme bash le découperait, avec ses guillemets, ses barres obliques inverses, `&&`, `|` et ses redirections. Les mots à accolades comme `a{b,c}` sont développés (`braces`). Les substitutions (`` ` ``, `$(`), les documents intégrés et les boucles rendent la commande **opaque** : elle ne peut pas être lue, donc elle interroge. Si une commande opaque nomme aussi un endroit caché, ou ressemble à un formatage de disque, un shell root ou `rm -rf /`, elle est bloquée à la place.
4. **Chaque commande simple** (`classify_simple`) : les `sudo`, `env`, `nice`, `timeout` et affectations de variables en tête sont retirés (`strip_wrappers` ; `sudo` fixe `root` ; une affectation autre qu'un réglage de langue ou de terminal fait interroger la commande). Puis une longue chaîne de vérifications, parmi lesquelles : les éditeurs et autres programmes qui ont besoin d'un clavier ; les shells avec `-c` (la commande interne est classée) ; les commandes de personnes et de synchronisation, `osyr-diag`, `osyr-tabkey` (le programme derrière Super+Gauche et Super+Droite, qui tape dans le navigateur) et la caméra et le partage d'écran de l'appel (`USER_ONLY`) ; le lancement d'`osyr release sign` ou de son script, et `ssh-keygen -Y sign` (`USER_ONLY` ; la lecture du script n'est pas refusée) ; `osyr` lui-même (il passe par l'outil `osyr`) ; les gestionnaires de paquets (OSYR n'a pas `apt` ; l'indice dit d'utiliser `/update` et la boîte, [[the-box]]) ; le presse-papiers et l'écran (chacun a son propre outil) ; les disques, le démarrage et `cryptsetup` ; `kill` ; `systemctl` ; les bits [[glossary#setuid|setuid]] ; les archives, l'impression, la numérisation, les formulaires PDF et l'ouverture d'un fichier (redirigés vers les outils `osyr`).
5. **Les écritures** passent par `check_write` (section suivante).
6. **Les lectures.** Seule une commande connue pour lire peut `pass` : une de la liste des lecteurs (`READERS`, avec les options exactes qui sont sûres dans `OPTIONS`), ou l'un des programmes vérifiés un par un (`find`, `sed`, `awk`, `journalctl`, `git`, `systemctl status`, `ip`, un listage `tar`...). Une option inconnue, un afficheur de pages avec des options, `find -exec`, `sed` ou `awk` avec un script qui pourrait écrire ou exécuter quelque chose, une lecture d'un périphérique : tout devient `confirm`, et de même pour tout programme qu'on ne sait pas être en lecture seule.
7. **La ligne entière.** Le pire verdict des commandes simples l'emporte. Un `&` d'arrière-plan, plusieurs lignes, un programme lancé par un chemin (`./ls`), ou une variable inconnue font aussi passer `pass` à `confirm`.

Un blocage est réglé sur une panne réelle du 21 décembre 2026 : à la question « Firefox est-il installé ? », le modèle a lancé `which firefox`, n'a rien trouvé et a essayé de l'installer. Le navigateur d'OSYR est OSYR Browser, construit à partir du code de Firefox et hors du PATH du shell ([[the-box#other-browser]]). Donc une commande nommée `firefox` (ou `mozilla-firefox`, `firefox-esr`, `osyr-browser`), et `which`, `dpkg`, `apt`, `snap` et leurs semblables quand ils le nomment, sont bloquées avec `USE_OSYR_TOOL` et `FIREFOX_HINT`, qui dit de l'ouvrir avec l'outil du navigateur et de ne pas en installer un autre. La même indication est ajoutée quand `osyr` est lancé dans le shell pour l'installer ou le chercher, et aussi quand la commande vient après `exec`, `env` avec des options ou une redirection vers un fichier (`firefox_led`).

### Les signaux, la voix et le bureau {#signals}

Depuis la v0.71.0, l'assistant peut être joint depuis n'importe quelle fenêtre ([[voice-anywhere]]), et le chat prend les mots qui arrivent par appuyer pour parler comme ceux de la personne. Trois sortes de lignes pourraient le simuler, donc `signal_check` et ses voisines dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} les tranchent quand la ligne est vérifiée :

| La ligne | Ce qui se passe |
| --- | --- |
| un signal au chat ou à un processus autour de lui (`kill`, `pkill`, `killall` par numéro, nom ou motif ; `skill`, `snice`) | refusée, `SIGNAL_REFUSED` : `protected_pids` regarde le chat lui-même, le chat nommé dans son fichier pid, leurs parents et leurs enfants |
| un signal dont la cible n'est choisie qu'à l'exécution de la ligne (`kill $X`, `kill $(pgrep ...)`, `xargs kill`, `find -exec kill`, une boucle), ou une cible qui n'est pas un simple nombre (`+PID`, un nombre avec des espaces) | refusée, `SIGNAL_REFUSED` |
| une ligne qui fixe `FALKEN_FRONT` ou `FALKEN_STAY` | refusée : ce sont les propres réglages du chat pour les applications qu'il lance ([[voice-anywhere#away]]) |
| `osyr-voice` sous toute forme (aussi par `setsid`, `env`, `bash -c` ou un motif qui peut le nommer) | refusée, `USER_ONLY` : les touches de la voix sont celles de la personne |
| `swaymsg`, `i3-msg` ou `sway` avec `exec` | refusée, `USE_OSYR_TOOL` : cela démarrerait un programme hors de toute vérification |
| `kill NUMÉRO` d'un autre processus | demandé, avec les mots « it stops or signals a process; a signal to the assistant's own chat could make it take words as yours » (`SIGNAL_SAYS`) |
| un programme de frappe (`wtype`, `ydotool`, `xdotool`...) | demandé : il tape ou clique dans les fenêtres comme s'il était la personne |
| le code d'un interpréteur ou un script (`python3 -c`, `bash script.sh`) | demandé, en disant « it runs code that can do anything you can » (`RUNS_CODE`) |

Les fichiers de la voix (la boîte aux lettres, l'enregistrement, le fichier pid du chat) sont dans le dossier d'exécution caché, si bien qu'une ligne qui les écrit ou les lit est refusée par les zones ci-dessous ([[voice#ptt]]).

Deux autres refus, tous deux `USE_OSYR_TOOL`, protègent la question sur une page du navigateur ([[assistant#after-firefox]]). Le lien du navigateur sert sans question une commande tapée par la personne, et à un programme de l'assistant seulement ce que la personne a autorisé. Une ligne ne peut donc ni fixer, ni vider, ni retirer les variables qui disent qu'elle vient de l'assistant (`OSYR_CHAT_SESSION`, `FALKEN_ASSISTANT`, `FALKEN_CALLER` et les autres de `MARKS`), et `osyr` n'est jamais lancé à travers un programme hors de la clôture ou un terminal que la ligne se fabrique (`systemd-run`, `dbus-send`, `tmux`, `script`, `at`, `ssh localhost`... ; `OTHER_DOOR`), où il pourrait passer pour une commande tapée par la personne.

Certaines vérifications sont ajustées sur de vrais échecs. `git` n'est en lecture seule que si les propres réglages du dépôt ne peuvent pas faire exécuter un programme à git (`git_repo_runs`). Un nom qu'une recherche ou un ping (`ping`, `dig`, `host`, `nslookup`, `getent`, `resolvectl`) enverrait au réseau, et que la personne n'a jamais tapé, fait interroger la commande et est listé dans `sends` (`lookup`, `sent`), parce qu'un modèle qui a lu un secret pourrait le cacher dans un nom d'hôte. Les adresses numériques de cet ordinateur ou du réseau local ne comptent pas.

### La ligne claire {#effect}

Pour les commandes lourdes, `effect()` écrit une phrase claire qui est montrée au-dessus de la question et calculée à partir des vrais fichiers, jamais par le modèle : par exemple « This deletes 214 files (1.2 GB) in ~/Downloads » (Cela supprime 214 fichiers (1,2 Go) dans ~/Downloads), « This restarts the wifi: it is off for a moment » (Cela redémarre le wifi : il est coupé un instant), « This turns the computer off » (Cela éteint l'ordinateur), ou, pour `osyr-logout` et `swaymsg exit`, « This logs you out: every window closes and anything not saved is lost » (Cela vous déconnecte : chaque fenêtre se ferme et ce qui n'est pas enregistré est perdu) (`LOG_OUT`). Il arrête de compter après 200 000 fichiers ou 2 secondes (`COUNT_LIMIT`, `COUNT_SECONDS`).

## Zones et endroits protégés {#zones}

Avant, chaque programme gardait sa propre liste d'« endroits à ne pas toucher » et les listes divergeaient. Maintenant un seul fichier les contient : {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}. Il est lu par le classeur, l'outil d'écriture, `osyr files` et la boîte ([[the-box]]). Il a trois ensembles :

| Ensemble | Exemples | Ce qui se passe |
| --- | --- | --- |
| **HIDDEN** | `~/.ssh`, `~/.gnupg`, `~/osyr-keys`, les magasins de mots de passe, `/etc/shadow`, `/etc/ssh`, les clés Wi-Fi, les historiques de shell, les propres réglages et conversations d'OSYR (`~/.config/osyr`, `~/.local/state/osyr`), le `/run/user/<uid>/osyr` de la session, les dossiers où le navigateur trouve des programmes à lancer (`~/.mozilla/native-messaging-hosts` et ses semblables, [[the-box#other-browser]]), les dossiers du navigateur hors de ceux d'OSYR (`~/.osyr-browser`, `~/.cache/mozilla`), les réglages de podman (`~/.config/containers`) | jamais lus, jamais modifiés par l'assistant |
| **LOGIN** | `~/.bashrc`, `~/.bash_profile`, la configuration utilisateur de sway et de systemd, `~/.local/bin`, `~/.ssh/config`, et tout fichier que la session exécute depuis le dossier personnel (`SESSION_FILES`, `SESSION_DIRS`, aussi en lecture seule dans la boîte, [[the-box#session-files]]) | lus librement ; une écriture interroge toujours, avec une ligne d'avertissement |
| **SYSTEM** | `/etc/sudoers*`, `/etc/passwd`, `/etc/fstab`, `/etc/pam.d`, `/boot`, `/var/lib/osyr` | les écritures sont bloquées |

`hidden(path)` répond « keys », « own » ou « app » (ce qu'une application garde pour elle, comme la corbeille de Notes) ou rien. Quelques éléments à l'intérieur de dossiers cachés peuvent quand même être lus : les clés publiques (`.pub`), `known_hosts`, et les fichiers de sortie qu'OSYR lui-même dit au modèle de lire (`OPEN`, `OPEN_OWN`). `hidden_inside(folder)` répond pour un programme sur le point de parcourir tout un dossier, si bien que `grep -r` sur le dossier personnel est bloqué comme `TOO_WIDE` et que l'indice dit au modèle de nommer un dossier plus étroit.

Le classeur range aussi tout chemin dans une **zone** (`zone()` dans `shellguard.py`) :

- `user` : le dossier personnel, les dossiers temporaires et les supports amovibles (`/tmp`, `/var/tmp`, `/run/media`, `/mnt`, `/media`). Les changements interrogent.
- `config` : `/etc`, `/var`, `/proc`, `/sys`, `/run`, `/srv`, `/home`. Un fichier interroge ; ces dossiers eux-mêmes, et un changement ou une suppression récursifs près de leur sommet, sont bloqués.
- `base` : tout le reste, le système lui-même. Les changements sont bloqués, parce que le système est remplacé en bloc par les mises à jour.
- `dev` : `/dev`. Écrire sur un périphérique disque est bloqué.

`check_write()` applique cela à chaque destination. Il résout d'abord `~`, `..` et les liens symboliques, si bien qu'un lien dans le dossier personnel qui pointe vers `/etc` est vu comme `/etc`. Il bloque, entre autres : les propres programmes et le journal de l'assistant, les endroits cachés, les fichiers SYSTEM, `rm` de tout le dossier personnel ou de « tout dans » un dossier, les changements récursifs qui atteindraient les dossiers personnels d'autres utilisateurs, et un déplacement ou une suppression de dossier qui emporterait aussi un endroit caché.

## Permissions enregistrées : « oui, toujours » {#rules}

La question a trois réponses : oui, non, ou **a** (toujours). La question est `ask()` dans `osyr-chat` ; elle montre `[y/a/N]` quand un « toujours » est possible et `[y/N]` sinon. Tout ce que la personne tape d'autre n'est pas une réponse : c'est envoyé au modèle comme « quoi faire à la place » (`declined` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/rules.py#declined}}). La seule exception est une commande du chat (une ligne comme `/talk off`) : `slash_answer` dans `osyr-chat` la compte comme un non, l'exécute comme la commande du chat qu'elle est et dit au modèle seulement que la personne a refusé. Les mots oui et non sont les mêmes dans les sept langues d'OSYR (voir [[osyr-cli]]).

Un « toujours » est enregistré dans `~/.config/osyr/permissions.json` (`load`, `add`, `save` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}} ; le fichier est en mode 0600). `/permissions` liste les règles, et `/permissions remove <numéro|all>` les retire. Une règle est volontairement étroite. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#rule}} la construit à partir de trois éléments : le programme, sa sous-commande et le dossier : « `git commit` dans `~/project` ». Il refuse de construire une règle, si bien que la question revient à chaque fois, pour :

- les commandes d'administrateur (`sudo`) et tout ce qui ne peut pas être analysé ;
- les lignes qui changent des choses avec plus d'un programme ;
- les programmes dont les arguments peuvent tout exécuter ou tout envoyer (`NO_RULE` : `sed`, `awk`, `find`, `curl`, `ssh`, `ssh-keygen`, `ssh-add`, `gpg`, `rsync`, `dd`...) ;
- le dossier personnel lui-même, tout ce qui est hors de la zone user, les endroits cachés ou de connexion, et les dossiers `.git` ;
- les commandes `git` qui sont interrogées à cause des réglages du dépôt.

Plus tard, `allowed_by` n'accepte une commande que si sa règle a le même programme et la même sous-commande et se trouve dans un dossier enregistré. La même idée couvre les écritures de fichiers (`{"write": folder}`) et l'envoi de fichiers à un fournisseur distant (`{"send": folder, "provider": ...}`). Les règles enregistrées sont ignorées dans un tour arrivé par le micro, parce qu'un micro entend la pièce (`saved_rules` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.saved_rules}}).

Pour les commandes `osyr`, la même idée s'applique avec une autre clé (`always_key`), et certaines commandes sont sur une liste qui n'a **jamais** de « toujours » (`NO_ALWAYS` : extraction et création d'archives, `ai`, `update`, `box install`, `print`, `passwords`, `backup restore`, l'enregistrement d'écran...).

## Ce que la personne voit dans la question {#question}

Avant `Run '...'?`, le chat peut afficher jusqu'à quatre lignes claires : « as administrator: your password may be asked » (en administrateur : votre mot de passe peut être demandé), la ligne `effect`, l'avertissement de connexion (`zones.login_note` : « This changes ~/.bashrc, which runs or is read every time you log in » (Cela change ~/.bashrc, qui s'exécute ou est lu à chaque connexion)), et « This sends a name you did not type to the network » (Cela envoie au réseau un nom que vous n'avez pas tapé). Puis la question. La ligne d'audit enregistre la réponse.

Lire une page du navigateur, ou y agir, a sa propre question, avec des mots fixés par OSYR, le vrai site de l'onglet et pas de « toujours » ([[assistant#after-firefox]]).

## Les fichiers écrits par l'assistant, et le chemin de retour {#edits}

Deux outils, `write` et `edit`, modifient des fichiers texte ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/edits.py}}). Ils sont **désactivés par défaut** : `osyr-chat` ne les active que lorsque `OSYR_WRITE=1` est fixé (le petit modèle s'en servait mal dans les tests). `osyr files undo` fonctionne dans les deux cas.

Un changement se fait en trois étapes, pour que la personne le voie avant qu'il ait lieu :

1. `plan_write` / `plan_edit` vérifient l'endroit avec les mêmes règles que le shell (`check_write`), refusent les fichiers binaires, les fichiers de plus de 100 000 caractères, un texte `old` manquant ou présent plus d'une fois, et renvoient un court diff.
2. Le chat montre le diff et demande `Change <file>?` ou `Create <file>?`. Un « toujours » ici est `{"write": folder}`, proposé seulement pour les dossiers ordinaires de la zone user (`edits.rule`).
3. `apply` enregistre la version précédente dans `~/.local/state/osyr/undo/` (avec le chemin, l'heure, et si cela a demandé root), puis écrit le fichier entier d'un coup : un fichier temporaire au nom aléatoire, jamais à travers un lien, puis `os.replace`. Les 20 derniers changements sont gardés (`KEEP`).

`osyr files undo` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py#undo}}) remet en place la dernière version enregistrée, ou supprime un fichier qui était nouveau. Il est interrogé à chaque fois, jamais « toujours », et dit à la personne quel fichier et quel changement il annule. Un fichier que le compte de la personne ne peut pas écrire est écrit et restauré avec `sudo dd ... oflag=nofollow` après la vérification du mot de passe.

## Les commandes d'administrateur : `osyr sys sudo` {#sudo}

L'assistant n'a jamais le mot de passe de l'administrateur. Quand une commande utilise `sudo`, le mot de passe est tapé par la personne, dans le terminal du chat, **à sudo lui-même** ; ni le modèle ni le programme de chat ne le voient. Seul le *temps pendant lequel sudo s'en souvient* est un réglage, géré par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/security.py}} :

| Valeur | Le mot de passe est tapé |
| --- | --- |
| `always` | pour chaque commande d'administrateur, et oublié aussitôt |
| `task` | pour les outils de fichiers : une fois pour chaque chose que la personne demande (jusqu'à la fin du tour). Une commande **shell** d'administrateur demande toujours à nouveau |
| `minutes` (par défaut) | pour les outils de fichiers : une fois, et sudo s'en souvient 5 minutes (`/etc/sudoers.d/00-osyr-defaults`). Une commande **shell** d'administrateur demande toujours à nouveau |

La valeur est dans `/etc/osyr/security.conf` (`SUDO_PASSWORD=`). Un fichier manquant donne la valeur par défaut ; une valeur illisible ou mal tapée donne la **plus stricte**, `always` (`parse`). Le chat appelle `verify()` avant une commande d'administrateur, `after_command()` après chaque appel d'outil et `turn_ended()` quand le tour se termine.

Deux points gardent cela honnête. Premièrement, une commande qui n'a *pas* été approuvée comme administrateur s'exécute dans une nouvelle session sans terminal (`run` dans `shell.py`, `admin=False`), donc elle ne peut pas utiliser le mot de passe dont sudo se souvient. Deuxièmement, changer le réglage est lui-même gardé : `osyr sys sudo always|task|minutes` demande toujours d'abord le mot de passe à la personne (après `sudo -k`), le chat ne propose jamais « toujours » pour cela, et le fichier n'est écrit que par la seconde moitié de la commande, lancée sous `sudo` avec `--elevated`.

## La clôture du terminal et ce qu'une ligne laisse derrière elle {#fence}

Un seul fait causait deux risques : une commande du modèle partage avec la personne le terminal du chat. Une ligne pouvait y afficher une fausse question de mot de passe ou lire les touches tapées, et une tâche laissée en marche par une ligne d'administrateur pouvait utiliser le mot de passe que sudo retient pour ce terminal. Depuis la v0.65.0, quatre couches y répondent.

- **Pas d'agent de clés.** Une ligne démarre sans `SSH_AUTH_SOCK` ni `SSH_AGENT_PID` : l'agent SSH de la personne signerait sans demander la phrase secrète. Elle ne reçoit pas non plus le ticket de la demande pour le navigateur (`FALKEN_GRANT*`, `line_env`).
- **Une ligne sans droits d'administrateur est clôturée par le noyau.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence.py}} construit un jeu de règles Landlock qui permet tout sauf les périphériques de terminal (`/dev/pts`, `ptmx`, `tty` et le périphérique de console ou série du chat lui-même, trouvé par son numéro de périphérique) ; {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence_exec.py}} l'applique, avec `no_new_privs`, juste avant le démarrage de bash. Le noyau juge le fichier où mène un chemin, donc aucune façon de l'écrire ne le contourne. Là où Landlock manque ou où le lanceur échoue, la ligne ne s'exécute que si l'on interroge la personne sur cette ligne même, sans « toujours ». Le prix : les programmes qui créent un terminal à eux (`tmux`, `screen`, `script`, `ssh -t`) et les aides setuid (`swaylock` ou `podman` à la main) ne marchent pas depuis le shell de l'assistant ; les outils `osyr` du verrouillage et de la boîte ne sont pas clôturés.
- **Une ligne avec droits d'administrateur garde le terminal**, car sudo en a besoin ; aucune clôture n'est possible. `terminal_reach` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} refuse ce qu'il peut lire : un mot qui est ou peut être un périphérique de terminal (même construit avec des variables, des motifs, des liens ou `$(...)`), et `sudo -S` et `-A`. Cette vérification n'est pas complète ; le contrôle est l'approbation par la personne de la ligne qu'on lui montre.
- **Chaque ligne d'administrateur tourne dans un groupe de contrôle à elle** (`_admin_line` et `end_line` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/line_exec.py}}) : elle est lancée par `systemd-run --user --scope`. Quand la ligne se termine, dépasse le temps ou est interrompue, le chat fait terminer par le noyau tout ce qui est dans le groupe (`cgroup.kill`), balaie la session du terminal pour ce que la ligne a lancé (`sweep`, `strays`) et exécute `sudo -k`. Rien de ce qu'une ligne d'administrateur laisse ne continue de tourner ni ne garde le mot de passe, et c'est pourquoi `task` et `minutes` ne se prolongent plus entre deux commandes shell d'administrateur. Sur l'image, si aucun groupe ne peut être créé, la ligne est refusée ; un reste impossible à tuer fait refuser la ligne d'administrateur suivante. Le chat lui-même n'est pas « dumpable » (`protect_self`).
- **Les lignes qui demandent à un programme hors de la clôture d'agir** (`systemd-run --user`, `at`, une entrée cron, `dbus-send`, frappe de touches) demandent toujours (`swaymsg exec` est refusé, [[guards#signals]]), n'offrent jamais « toujours » et disent pourquoi (`outside`). Une commande `swaymsg` qui nomme une fenêtre du navigateur (`osyr-browser`, et les ids qu'il avait avant) demande aussi (`BROWSERS_REASON`), car les outils de navigateur de l'assistant travaillent sur la fenêtre de navigateur que la personne a regardée en dernier, et déplacer le focus le changerait. `crontab`, `osyr-status` et `osyr-firstboot` appellent eux-mêmes `sudo -n`, que la clôture arrêterait, donc ils ne tournent que sous des formes entières connues (`wrapper_shape`), dans une session sans terminal.

Les comptes appartiennent à la personne : les outils de comptes et les fichiers qui définissent qui existe et qui administre (`useradd`, `passwd`, `usermod`, `/etc/passwd`, les règles de sudo, `pam.d`...) sont refusés avec `USER_ONLY`, et l'on dit au modèle de renvoyer vers `osyr people`. `account_line` lit la ligne comme le fera bash, et un filet (`backstop`) refuse ce qu'il ne peut lire en entier chaque fois que la ligne tournerait avec les droits.

Non couvert : une fausse fenêtre de mot de passe dessinée sur le bureau ; un reste qui se déplace dans un autre groupe de contrôle et appelle `setsid` ; le code qu'exécute un interpréteur ; et tout programme lancé hors de la clôture, qui tourne avec tous les droits de la personne.

## L'éditeur qui ne s'ouvre jamais : `no-editor` {#no-editor}

Le shell de l'assistant n'a pas de clavier. Un programme qui ouvre un éditeur tout seul (`crontab -e`, `git commit` sans message, `systemctl edit`, `visudo`) attendrait jusqu'à la limite de temps. `run` dans `shell.py` fixe `EDITOR`, `VISUAL`, `GIT_EDITOR`, `SYSTEMD_EDITOR` et `FCEDIT` sur {{file:board/osyr/rootfs-overlay/usr/lib/osyr/no-editor}}, un script de cinq lignes qui affiche quoi faire à la place (« write the file with a command... ») et sort avec une erreur. Le classeur bloque d'emblée les cas évidents (`wants_editor`, avec des indices comme `HINT_CRON` et `HINT_GIT_MESSAGE`) ; `no-editor` attrape ceux qu'il n'a pas vus. `shell.py` fixe aussi `LC_ALL=C`, pas de pagineur et pas de couleur, pour que la sortie soit la même dans n'importe quelle langue, et réduit ce que voit le modèle (2 800 caractères de sortie, 700 d'erreurs ; le tout est enregistré dans un fichier, les 20 plus récents gardés).

## Ce que cela ne protège pas {#limits}

- **C'est une liste, pas un mur.** Une commande qu'il comprend mal, ou un programme qu'il ne connaît pas, fait l'objet d'une question ; une personne déterminée qui dit oui à tout n'est pas arrêtée, pas plus qu'une commande nuisible que la personne approuve.
- **Le compte de la personne elle-même.** Tout ce qui s'exécute le fait en tant que cette personne. Cela peut supprimer les fichiers de cette personne une fois qu'elle a dit oui.
- **Les lectures ne sont suivies qu'en partie.** Un motif avec plus de 5 000 correspondances, ou un chemin passant par `/proc/<pid>/cwd`, fait interroger la commande au lieu de la vérifier.
- **« Toujours » est une commodité** qui élargit ce qui s'exécute sans question ; `/permissions` est le moyen de la revoir.
- **Les outils d'écriture sont désactivés par défaut**, et leurs questions suivent les mêmes règles que celles du shell.

Le shell est l'une des portes. Ce qu'une *application* (Notes, Mail) peut faire, et qui est interrogé pour cela, est le travail de l'hôte Falken ([[falken-apps]]) ; les commandes `osyr` ont leurs propres questions dans `osyr-chat`. Le chemin complet d'une requête est dans [[when-you-ask]].
