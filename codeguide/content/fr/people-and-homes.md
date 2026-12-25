---
id: people-and-homes
title: Les personnes, les dossiers personnels chiffrés et la récupération
short: Personnes et dossiers
summary: Comment un ordinateur sert plusieurs personnes : comptes et administrateurs, un dossier personnel chiffré avec la clé propre de chacune, comment la connexion l'ouvre, la phrase de récupération, et comment les deux emplacements système connaissent les mêmes personnes.
commit: 4d608411
---

## Pourquoi cette pièce existe {#why}

Jusqu'à la version 0.60, OSYR avait un seul compte, appelé `osyr`, et tout était écrit pour lui. Un foyer partage souvent un seul ordinateur, donc depuis la v0.60.0 un OSYR installé peut avoir plusieurs **personnes**. Chacune a un nom, un mot de passe et un dossier personnel que les autres ne peuvent pas lire.

Deux idées guident le code :

- **Un dossier personnel ne s'ouvre qu'avec le mot de passe de sa personne.** Les fichiers de `/home/<nom>` sont chiffrés avec une clé qui n'est stockée que sous forme scellée. Le mot de passe de connexion la descelle. Personne d'autre n'en a une copie, pas même un administrateur.
- **L'assistant ne gère jamais les personnes.** Ajouter une personne, en retirer une ou réinitialiser un mot de passe, c'est une personne qui le fait, dans un terminal, avec le mot de passe d'un administrateur. L'assistant peut seulement lister qui utilise l'ordinateur.

La clé USB ne change pas : elle a toujours une seule personne, `osyr`, un dossier personnel simple (non chiffré) et une connexion automatique. Plusieurs personnes demandent qu'OSYR soit installé sur un disque ([[install-and-first-start]]).

## Personnes et administrateurs {#roles}

Une **personne** est un compte Linux ordinaire membre du groupe `osyr-people`, avec un numéro d'utilisateur (uid) entre 1000 et 59999 et un dossier personnel en mode 0700 (seul son propriétaire peut y entrer). Un **administrateur** est une personne qui est aussi dans le groupe `wheel`. Ces règles sont écrites une seule fois, dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py}} (`GROUP`, `ADMIN_GROUP`, `FIRST_UID`, `LAST_UID`), et tous les autres programmes les lisent à partir de là. La fonction {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#people}} liste les personnes directement depuis `/etc/passwd` et `/etc/group` ; elle ne regarde jamais à l'intérieur d'un dossier personnel. Le numéro fixe du groupe est dans {{file:board/osyr/users.txt}}.

Seul un administrateur peut ajouter ou retirer des personnes, mettre le système à jour et changer les modèles. Il y a toujours au moins un administrateur : retirer ou rétrograder le dernier est refusé.

La commande pour tout cela est `osyr people`, dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py}} :

| Commande | Qui | Ce qu'elle fait |
| --- | --- | --- |
| `osyr people list` | tout le monde, l'assistant aussi | les noms et qui administre ; rien d'autre |
| `osyr people add NAME [--admin]` | un administrateur, dans un terminal | une nouvelle personne avec un dossier personnel chiffré |
| `osyr people remove NAME` | un administrateur | demande à chaque fois : garder le dossier personnel chiffré de côté, ou le supprimer |
| `osyr people admin NAME on\|off` | un administrateur | fait d'une personne un administrateur, ou non |
| `osyr people password NAME` | un administrateur | une réinitialisation pour quelqu'un qui a perdu à la fois le mot de passe et la phrase (ses anciens fichiers restent verrouillés) |
| `osyr people recovery` | la personne | une nouvelle phrase de récupération pour soi-même |

### Deux moitiés : l'interface et l'aide root {#root-helper}

`osyr people` lui-même s'exécute en tant que la personne qui l'a tapé. Pour chaque changement, il démarre l'aide root {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} par `sudo`, et `sudo` demande le mot de passe **propre** de l'administrateur (il n'y a volontairement aucune règle qui le saute). Le code de l'aide est dans le même fichier, `people.py` (`root_main`, `root_add`, `root_remove`...), si bien que l'installateur et la commande exécutent exactement les mêmes étapes.

:::why
Une aide root appelée avec `sudo` garde la partie dangereuse petite et contrôlée : c'est le seul code qui exécute `useradd` et `userdel`, il vérifie chaque nom avec {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}} (minuscules, pas un nom système, ne commençant pas par un point), et les secrets n'atteignent les autres programmes que sur leur entrée standard, jamais sur une ligne de commande où d'autres programmes pourraient les voir. L'aide se rend aussi « non dumpable » (`undumpable` dans `osyr-people-root`), si bien qu'aucun autre programme ne peut lire sa mémoire pendant qu'un mot de passe s'y trouve.
:::

L'assistant ne peut rien atteindre de tout cela. `osyr-chat` refuse toute commande `osyr people` sauf `list` avant de l'exécuter (cherchez `words[:1] == ["people"]` dans {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat}}), et dit au modèle de donner à la personne la commande à taper elle-même. Voir [[guards]] pour la règle générale.

## Deux couches de chiffrement {#two-layers}

Un disque installé avec chiffrement a deux verrous, l'un dans l'autre :

1. **Le volume `/home`** ([[glossary#luks|LUKS2]], fabriqué par `osyr-install`). Toute personne qui démarre l'ordinateur tape sa phrase secrète de démarrage. Il protège ce qui appartient à la machine : les clés wifi, les appairages Bluetooth, le journal du système, les prompts enregistrés du modèle (gardés seulement sur un ordinateur d'une seule personne, nommés d'après le numéro de cette personne : `prefix-u<uid>-...` et, dans la v0.72.0, `head-u<uid>-...`, voir `slot_file_ok` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#slot_file_ok}} et [[model-server#saved-prompts]]), et les clés scellées des personnes. C'est le verrou du foyer, pas celui d'une personne.
2. **Le dossier personnel de chaque personne**, `/home/<nom>`. C'est un dossier chiffré par le noyau Linux lui-même (*[[glossary#fscrypt|fscrypt]]*, politique version 2 : AES-256-XTS pour le contenu, AES-256-CTS pour les noms de fichiers) avec sa propre clé aléatoire de 64 octets. Sans cette clé, les fichiers et même leurs noms sont illisibles, pour une autre personne, pour un administrateur tant que la personne est déconnectée, ou pour quelqu'un qui a la [[glossary#start-up-passphrase|phrase secrète de démarrage]] et démarre un autre système.

Ce chapitre traite de la seconde couche. La première est dans [[install-and-first-start]].

## Le fichier de clé {#key-file}

La clé du dossier personnel n'est jamais stockée telle quelle. Elle est gardée dans un **fichier de clé**, un par personne, dans `/home/.osyr-state/homekeys/` (dossier de root, mode 0700 ; fichiers 0600). Ce dossier est sur le volume `/home` chiffré, donc les deux emplacements système voient les mêmes [[glossary#key-file|fichiers de clé]] ([[boot-and-slots]]).

Un fichier de clé est un petit document JSON (`validate_keyfile` dans `multiuser.py` vérifie sa forme exacte). Il contient l'uid de la personne, son nom et son dossier personnel, un identifiant aléatoire du dossier (qui est aussi le nom du fichier), l'identifiant de la clé pour le noyau (`key_id`), et une liste de **protecteurs**. Un [[glossary#protector|protecteur]] est la clé du dossier personnel scellée avec un secret :

- un protecteur `password`, scellé avec le mot de passe de connexion ;
- un protecteur `recovery`, scellé avec la [[glossary#recovery-phrase|phrase de récupération]] de la personne.

Pour sceller, l'aide transforme le secret en une clé d'enveloppe de 32 octets avec **argon2id** (une fonction volontairement lente, pour que deviner des mots de passe hors ligne coûte du temps et de la mémoire), puis chiffre la clé du dossier personnel avec **ChaCha20-Poly1305**. Les paramètres sont des constantes dans `multiuser.py` : `KDF_T = 2`, `KDF_M_KIB = 327680` (320 Mio de mémoire), `KDF_P = 1`, mesurés à environ 2 secondes par essai sur le portable de test le plus lent. Un fichier de clé en dessous des planchers de `FLOORS` est refusé comme trop faible (`PARAMS_TOO_WEAK`).

Chaque scellage authentifie aussi une étiquette, construite par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#aad}} à partir de la version, de l'uid, du nom, de l'identifiant du dossier, de l'identifiant de la clé, du genre et des paramètres [[glossary#argon2id|argon2id]]. Un protecteur copié dans le fichier d'une autre personne, changé de genre, ou doté de paramètres plus faibles échoue donc à s'ouvrir.

:::note
L'écriture d'un fichier de clé est atomique (`write_keyfile` dans `homekey.py`) : un fichier temporaire, `fsync`, renommage, puis `fsync` du dossier, le tout sous un verrou (`flock` sur `homekeys/.lock`). Une coupure de courant laisse soit l'ancien fichier soit le nouveau, jamais la moitié de chacun.
:::

## osyr-homekey : le seul programme qui touche aux clés {#helper}

Tout le travail sur les clés est fait par un seul programme root, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, dont le code est {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}. Ses commandes sont listées dans son propre en-tête : `create`, `open`, `check`, `close`, `lock`, `sweep`, `passwd`, `recover`, `recovery`, `reset` et `status`.

Ses règles, tirées du haut de `homekey.py` :

- il se durcit d'abord lui-même (`harden()` : pas de core dump, non dumpable), avant de lire le moindre secret ;
- les secrets arrivent seulement sur l'entrée standard, un par ligne, et une nouvelle phrase de récupération ne sort que sur le descripteur de fichier 3 ; ils sont gardés dans des tampons `bytearray` et effacés après usage ;
- la clé va au noyau par un appel `ioctl` de ce même processus (`Kernel.add_key`), donc aucun autre programme ne la voit jamais ;
- la personne pour laquelle il travaille vient de l'environnement [[glossary#pam|PAM]] (`PAM_USER`) ou, par `sudo`, de `SUDO_UID`, jamais d'un nom sur la ligne de commande pour ces commandes ;
- il répond avec une ligne JSON, `{"ok": ..., "code": ...}`, comme le fait la commande `osyr` ([[osyr-cli]]).

Tout ce qui touche au système passe par une seule classe, `System`, pour que les tests puissent remplacer le noyau et les programmes par des doublures (`tests/doubles/fscrypt_fake.py`) et exécuter le tout sans root.

### Fabriquer un dossier personnel {#create}

`osyr people add` demande le nouveau mot de passe deux fois et le vérifie (`password_problem` dans `people.py` : au moins 12 caractères, pas le nom d'utilisateur, pas un mot de passe courant ou d'usine, la règle de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}). Puis `create_account` :

1. lance `useradd -M` (pas encore de dossier personnel) avec un numéro d'utilisateur jamais donné auparavant (`next_uid`) et les groupes `osyr-people` et, pour un administrateur, `wheel`. Le compte ne peut pas encore se connecter ;
2. appelle `osyr-homekey create`, dont `make_home` fabrique le dossier vide, crée une clé aléatoire, l'ajoute au noyau, fixe la politique de chiffrement sur le dossier vide, écrit le fichier de clé avec les deux protecteurs, copie `/etc/skel` dans le dossier personnel **pendant que la clé est chargée**, retire de nouveau la clé et seulement alors donne le dossier à la personne (aucun processus de cet uid ne peut y entrer tant que la clé est chargée) et fixe le mot de passe avec `chpasswd` (sur son entrée standard). `osyr people add` l'appelle sous la forme `osyr-homekey create NAME --must-change` (`create_account(..., must_change=True)` dans `_add`), donc le fichier de clé est marqué `must_change` : le mot de passe est celui de l'administrateur, pas celui de la personne (voir « Les mots de passe » plus bas). La première personne de l'installateur a tapé son propre mot de passe, donc l'installateur laisse le drapeau désactivé ;
3. fixe le mot de passe une fois de plus par `chpasswd` et efface tous les champs de vieillissement du mot de passe avec `chage`, parce qu'un changement forcé dans OSYR n'est jamais que le `must_change` du fichier de clé, jamais l'expiration du fichier shadow.

La phrase de récupération est montrée une fois dans le terminal (14 groupes de 4 caractères, `phrase_of` dans `multiuser.py`), et l'administrateur doit en retaper deux groupes (`confirm_phrase`). Si cela échoue, tout est défait (`undo_create`) : aucun compte sans dossier personnel qui fonctionne et sans phrase notée n'est jamais laissé derrière. Pour `add` et pour une réinitialisation, `confirm_phrase(..., temporary=True)` dit que la phrase est **temporaire** : l'administrateur la donne à la personne avec le mot de passe, et les deux cessent d'ouvrir le dossier personnel à la première connexion de la personne, qui fabrique une phrase à elle (voir « Les mots de passe » plus bas).

## Ouvrir le dossier personnel à la connexion {#login-open}

Les programmes de connexion (l'écran de connexion graphique et le `login` texte) utilisent PAM, la bibliothèque Linux standard qui exécute une liste de vérifications, la *pile*, écrite dans `/etc/pam.d/greetd` et `/etc/pam.d/login`. OSYR ajoute son propre petit module PAM, `pam_osyr_home.so`, écrit en C dans {{file:package/osyr-pam-home/src/pam_osyr_home.c}}. Il ne contient aucune cryptographie : il garde seulement le mot de passe un instant et lance `osyr-homekey`.

| Étape PAM | Ligne | Ce qui se passe |
| --- | --- | --- |
| `auth` | `pam_osyr_home.so stash` | une fois le mot de passe accepté, une copie est gardée en mémoire (`pam_sm_authenticate`) |
| `account` | `pam_osyr_home.so check` | `osyr-homekey check` : le fichier de clé est-il là et valide ? Un fichier de clé manquant, abîmé ou trop faible laisse quand même passer la connexion : la session s'ouvre alors verrouillée et le dit |
| `session` | `pam_osyr_home.so open` | `osyr-homekey open` reçoit le mot de passe sur son entrée standard ; la copie est effacée |
| fin de session | (la même ligne) | `osyr-homekey close` : si c'était la dernière session de la personne, elle termine ses programmes et retire la clé ([[people-and-homes#sweep]]) |

`cmd_open` dans `homekey.py` revérifie le compte (ni verrouillé ni expiré dans `/etc/shadow`), descelle la clé avec le mot de passe, vérifie que l'identifiant de la clé est celui du fichier de clé **et** celui que nomme la propre politique du dossier personnel (`give_key`), et seulement alors la donne au noyau. La séquence complète, pas à pas, est le parcours [[when-you-log-in]].

Si le dossier personnel ne peut pas être ouvert (un fichier de clé manquant, une incohérence), la connexion réussit quand même, mais le module met `OSYR_HOME_LOCKED=1` dans l'environnement de la session. `osyr-session` affiche alors « your home could not be opened » et propose de se déconnecter, et n'exécute jamais rien depuis le dossier personnel verrouillé ([[login-and-session]]).

:::why
Le dossier personnel s'ouvre à l'étape `session`, pas à `auth`, donc il ne s'ouvre que pour une connexion que PAM a pleinement acceptée : les vérifications du compte (`account`) passent d'abord. Dans cet ordre, rien n'a besoin d'être réparé après coup. Et le module lui-même reste petit et sans cryptographie ; tout le code délicat est dans une seule aide Python avec des tests natifs.
:::

### Reverrouiller les dossiers personnels {#sweep}

`close` s'exécute quand une session se termine, appelé par le module PAM à l'intérieur du programme de connexion qui se termine, et verrouille le dossier personnel sur-le-champ, sauf si la personne a une autre session ouverte. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.live_sessions}} le décide à partir des fichiers de logind dans `/run/systemd/sessions`. Trois sortes de session ne comptent pas :

- celle que logind marque déjà comme en train de se fermer ;
- la session du propre gestionnaire de services de la personne (`systemd --user` ; les classes de `NOT_THE_PERSON`), qui reste « active » environ 10 secondes après la dernière déconnexion ;
- pour `close`, la session même qu'on ferme. Le fichier de logind dit encore « active » jusqu'à la fin du programme de connexion, donc `close` la reconnaît à son meneur (leader) : le processus qui a appelé l'aide.

Toute autre classe de session, une inconnue comprise, garde le dossier personnel ouvert. Jusqu'à la v0.74.0, les deux dernières comptaient, si bien que `close` laissait le dossier personnel ouvert et que seul le balayage de la minute suivante le verrouillait.

Comme seconde ligne de défense, `osyr-homekey sweep` retire la clé de chaque personne qui n'a **aucune** session logind. Il s'exécute chaque minute ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-homekey-sweep.timer}}), et `osyr-getty` le lance chaque fois que l'écran de connexion apparaît.

Avant de retirer une clé, les programmes restants de la personne sont terminés, parce que le noyau ne peut pas oublier complètement une clé tant que des fichiers sont ouverts avec elle. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.kill_uid}} le fait en deux étapes (nouveau dans la v0.75.0) : d'abord SIGTERM, le signal qui demande à un programme de finir, puis, après au plus 5 secondes (`KILL_GRACE`, une seule limite pour toute l'exécution, quel que soit le nombre de personnes qu'un balayage verrouille), SIGKILL pour ce qui reste. Il continue dès qu'ils sont tous terminés. Si la personne se reconnecte pendant cette attente, `close` et `sweep` ne tuent plus rien et laissent le dossier personnel ouvert. Quand la clé est encore en cours d'utilisation après cela, `lock_key` attend 2 secondes et essaie une fois de plus, cette fois avec SIGKILL d'emblée ; si cela échoue aussi, la réponse est `BUSY`, et le balayage suivant réessaie.

:::why
`close` ne demande pas à logind de terminer les sessions de la personne (`loginctl terminate-user`) : l'aide et le programme de connexion s'exécutent à l'intérieur de la session qu'on ferme, et systemd les terminait avec elle avant que la clé soit retirée. Seules les commandes `lock` et `reset`, qui sont lancées de l'extérieur, le demandent d'abord à logind, et elles lui laissent au plus 10 secondes (`LOGINCTL_WAIT`).
:::

À chaque démarrage, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-linger-clear.service}} retire tout réglage « linger » d'une personne (le linger garderait ses programmes en marche après la déconnexion, et donc son dossier personnel ouvert).

## Les mots de passe {#passwords}

Le mot de passe d'une personne est désormais aussi la clé de ses fichiers. Il ne peut donc changer que par `osyr-homekey`, qui garde le fichier de clé et le compte en phase :

- `passwd` est le propre petit programme d'OSYR ({{file:board/osyr/rootfs-overlay/usr/bin/passwd}}), pas le programme setuid habituel. Il appelle `sudo osyr-homekey passwd` ; la règle de {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-homekey}} laisse chaque personne exécuter exactement cela sans mot de passe (ainsi que `recovery` et `status`, aussi seulement pour elle-même), et l'aide vérifie elle-même l'ancien mot de passe.
- Les piles PAM refusent toute autre façon de changer le mot de passe d'une personne (`pam_deny.so` pour les membres de `osyr-people`).
- `change_password` ajoute d'abord le nouveau protecteur, puis lance `chpasswd`, puis abandonne l'ancien protecteur. Un plantage entre deux étapes quelconques laisse un mot de passe qui ouvre encore le dossier personnel ; la connexion suivante remet de l'ordre (`heal`).
- Les mauvais anciens mots de passe sont comptés par personne et par commande (`tries_allowed`) : 5 en 15 minutes, puis un essai par minute (`TRIES_FREE`, `TRIES_WINDOW`, `TRIES_SLOW_EVERY` dans `multiuser.py`).

### La première connexion après qu'un administrateur a choisi le mot de passe {#must-change}

Quand un administrateur choisit le mot de passe d'une personne, le fichier de clé porte `must_change` : pour une personne ajoutée avec `osyr people add`, et après une réinitialisation avec `osyr people password` (`cmd_reset` fabrique le nouveau dossier personnel avec `must_change=True`). L'administrateur a alors vu à la fois le mot de passe et la phrase de récupération, donc à la connexion suivante la personne en reçoit deux qui sont les siens, avant le démarrage du bureau (`forced_change_main` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} ; sur une console texte, les mêmes étapes, voir [[login-and-session]]). `cmd_passwd` dans `homekey.py`, tant que `must_change` est fixé :

1. refuse le même mot de passe de nouveau (`SAME_PASSWORD`, comparé avec `hmac.compare_digest` ; rien ne change) ;
2. fabrique un nouveau secret de récupération (`new_phrase_secret`) et le scelle **avant** que quoi que ce soit soit écrit ;
3. appelle `change_password` avec ce secret : sa dernière écriture du fichier de clé abandonne l'ancien protecteur de mot de passe, met le nouveau protecteur de récupération à la place de l'ancien **et** efface `must_change`, en une seule écriture atomique. Il n'y a donc jamais un drapeau effacé avec la phrase de l'administrateur encore en vigueur ;
4. donne la nouvelle phrase une fois : sur le descripteur de fichier 3, ou, par `sudo` (qui ferme le descripteur 3), sous la forme `"phrase"` dans sa réponse JSON.

L'appelant montre ensuite la phrase et fait retaper deux groupes (`own_phrase_step` dans `people.py`, avec `show_new_phrase` : jusqu'à cinq tours). Avant d'appeler l'aide, l'appelant écrit un fichier de rappel dans le propre dossier personnel de la personne, `~/.local/state/osyr/phrase-due` (`PHRASE_DUE`, `mark_phrase_due`), et ne le retire qu'une fois la phrase retapée (`phrase_done`). Si la phrase n'a jamais été vue (une coupure de courant, Ctrl+D), la connexion suivante trouve le rappel et en fabrique une autre avec `osyr-homekey recovery` (`phrase_due_main` dans `login.py`) ; cela ne termine jamais la session. Le rappel n'est qu'un rappel, pas un verrou : la phrase de l'administrateur a déjà cessé de fonctionner à l'étape 3. Ce qui change, ce sont les protecteurs qui enveloppent la clé du dossier personnel, pas la clé elle-même (voir [[people-and-homes#limits]]).

Le même premier changement peut aussi avoir lieu dans `passwd` (il demande à `osyr-homekey status` si `must_change` est fixé, `first_change` ; seule la ligne de l'appelant compte, car le `status` d'un administrateur liste tout le monde) et dans `osyr-firstboot` ([[install-and-first-start]]). La première personne de l'installateur a choisi son propre mot de passe, donc on ne le lui redemande pas.

## La récupération {#recovery}

- **Mot de passe oublié, phrase à portée de main.** Le dernier choix de l'écran de connexion, « Forgot your password? », termine l'écran et `osyr-getty` lance une console texte (`recover_console` dans `login.py`). Elle demande le nom, la phrase et un nouveau mot de passe, et `osyr-homekey recover` (`cmd_recover`) descelle la clé avec la phrase et change le mot de passe comme ci-dessus, mais il garde `must_change` tel qu'il était (`clear=False`) : la phrase utilisée peut être celle qu'un administrateur a vue, donc le changement de première connexion vient quand même. Son service PAM, {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, est étroit volontairement : il n'authentifie personne et demande seulement si le compte peut être récupéré. Voir [[when-you-forget-your-password]].
- **Une nouvelle phrase.** `osyr people recovery` demande votre mot de passe et remplace votre protecteur de récupération (`cmd_recovery`) : l'ancienne phrase cesse de fonctionner. Une fois retapée, elle retire aussi un rappel `phrase-due`.
- **Ni mot de passe ni phrase.** Un administrateur lance `osyr people password NAME`. `cmd_reset` déplace l'ancien dossier personnel **et son fichier de clé ensemble** vers `/home/.osyr-removed/<nom>-<date>-<heure>` (encore ouvrable si la phrase réapparaît) et fabrique un nouveau dossier personnel vide. Il n'existe aucune copie administrateur de la clé de qui que ce soit : cela irait contre le but recherché.

`osyr people remove` demande à chaque fois s'il faut garder le dossier personnel : les dossiers gardés vont dans le même dossier `/home/.osyr-removed/` avec leur fichier de clé à côté (`_remove_files` dans `people.py`).

## Les deux emplacements système connaissent les mêmes personnes {#both-slots}

OSYR a deux emplacements système, A et B ([[boot-and-slots]]). Les comptes (`/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/subuid`, `/etc/subgid`) vivent dans chaque emplacement, mais les dossiers personnels et les fichiers de clé sont partagés. Si une personne était ajoutée sur A et que l'ordinateur démarrait ensuite B, B ne la connaîtrait pas, ou accepterait encore un ancien mot de passe.

Donc chaque changement de compte est **noté avant d'être fait** (`accounts_changing` dans `people.py`, une note dans `/home/.osyr-accounts/pending`), puis porté vers l'autre emplacement (`accounts_carry`). Si le courant saute entre les deux, le démarrage suivant trouve la note : {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} lance `osyr update image accounts` avant toute connexion et fusionne les comptes (`merge_accounts` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py}}). Les règles de fusion (qui garde l'administration quand les deux côtés ont changé, quel mot de passe l'emporte) sont longues et précises ; elles sont dans `docs/MULTIUSER-PLAN.md`, section 2.3.5, et dans [[updates]].

## Ce que cela protège, et ce que cela ne protège pas {#limits}

Les fichiers d'une personne sont à l'abri de quiconque détient l'ordinateur pendant que cette personne est **déconnectée**, avec ou sans la phrase secrète de démarrage. Ils ne sont **pas** à l'abri d'un administrateur pendant que la personne est connectée (root peut lire un dossier personnel ouvert), ni d'un administrateur qui modifie le système pour capter le mot de passe à la connexion suivante. La mise en veille garde les clés en mémoire. Tant qu'une personne ajoutée ou réinitialisée par un administrateur ne s'est pas connectée une fois, le mot de passe et la phrase que l'administrateur a vus ouvrent encore ce dossier personnel. Le premier changement remplace le mot de passe et la phrase qui déverrouillent la clé du dossier personnel, pas la clé elle-même : un administrateur qui a copié le fichier de clé (ou la clé déverrouillée : il connaissait le mot de passe et est root) avant cette première connexion peut encore ouvrir le dossier personnel ensuite, sans modifier le système. Une nouvelle clé au premier changement est un travail prévu (`docs/MULTIUSER-PLAN.md`, 3.3). Une connexion par SSH n'a pas d'étape de dossier personnel (`/etc/pam.d/sshd` n'a pas `pam_osyr_home.so`), donc elle n'ouvre pas le dossier personnel et ne demande pas non plus le changement de première connexion. La liste complète et honnête est dans `docs/SECURITY.md`, couche 16.

## Où regarder ensuite

- L'écran de connexion et la session : [[login-and-session]].
- Les vérifications que lance `osyr security status` sur les dossiers personnels (politique, protecteur de récupération, pas de linger) : [[security-hardening]].
- Les tests : `tests/people_cases.py`, `tests/homekey_cases.py`, `tests/pamhome_cases.py`, `tests/multiuser_cases.py` ([[tests-and-bench]]).
