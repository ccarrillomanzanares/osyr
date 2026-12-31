---
id: login-and-session
title: L'écran de connexion, la session et l'écran de verrouillage
short: Connexion et session
summary: Qui se connecte et comment : osyr-getty sur tty1, l'écran de connexion greetd dessiné dans un terminal, les piles PAM, osyr-session qui démarre sway, les services propres de la personne une fois son dossier personnel ouvert, la déconnexion, et l'écran de verrouillage.
commit: c938481d
---

## Pourquoi cette pièce existe {#why}

Une fois l'ordinateur démarré, quelqu'un doit décider qui a le droit de s'en servir, puis démarrer le bureau de cette personne. Sur OSYR, cela doit fonctionner dans trois situations différentes :

- sur la **clé USB**, où il y a une seule personne, `osyr`, et pas de mot de passe : le bureau doit simplement apparaître ;
- sur un **disque installé**, où chaque personne a un mot de passe et un dossier personnel chiffré ([[people-and-homes]]) : un écran de connexion doit lister les personnes, vérifier le mot de passe et le transmettre au programme qui ouvre le dossier personnel ;
- quand quelque chose **casse** (pas de carte graphique, l'écran graphique plante) : il doit quand même rester un moyen d'entrer.

Un second travail se tient à côté du premier : quand une personne quitte son poste, ou que l'ordinateur se met en veille, l'écran doit se verrouiller, et l'écran verrouillé doit dire quoi faire.

La conception est une chaîne de petits programmes, chacun faisant un seul travail et faisant confiance le moins possible. L'événement entier, pas à pas, est raconté dans [[when-you-log-in]] ; ce chapitre explique chaque pièce de la chaîne et où elle se trouve.

## La chaîne d'un coup d'œil {#chain}

| Pièce | Fichier | S'exécute en tant que | Rôle |
| --- | --- | --- | --- |
| `osyr-getty` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}} | root | décide comment les personnes se connectent sur tty1, démarre greetd, le surveille, retombe sur la connexion en texte |
| greetd | {{file:package/greetd/greetd.mk}} | root, puis la personne | le démon de connexion : parle à PAM et démarre la session |
| `osyr-greeter` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} | `osyr-greeter` | l'écran lui-même : cage et foot, la liste des noms, le champ du mot de passe |
| `login.py` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} | les deux côtés | ce que partagent l'écran et les consoles : l'apparence, les mots, le client greetd |
| les piles PAM | {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} et d'autres | dans greetd | vérifient le mot de passe, comptent les échecs, ouvrent la session |
| `osyr-session` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} | la personne | le premier programme de la session : les avis, puis sway |
| `osyr-console` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} | la personne | la fenêtre que sway ouvre en premier : les questions du premier démarrage, puis l'assistant |
| l'écran de verrouillage | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py}}, swaylock | la personne | l'écran au repos ou en veille |

### Les mots utilisés ici {#terms}

- **tty1** est la première console texte. Sur OSYR, c'est là que la connexion s'affiche, même quand l'image qui s'y trouve est graphique.
- **greetd** est un petit démon de connexion. Il ne dessine rien : un programme séparé (l'« accueil », *greeter*) lui demande, par un socket local, de connecter quelqu'un.
- **PAM** est la bibliothèque Linux qui exécute les vérifications d'une connexion : une liste de modules dans un fichier sous `/etc/pam.d/`.
- **cage** est un affichage graphique minimal qui montre un programme en plein écran. **foot** est un terminal. L'écran de connexion est un programme texte dessiné dans [[glossary#foot|foot]] dans [[glossary#cage|cage]].
- **sway** est le bureau ([[desktop]]) ; **swaylock** est le programme qui le verrouille.

## Décider comment se connecter : osyr-getty {#getty}

Sur un Linux normal, un programme appelé `agetty` affiche « login: » sur [[glossary#tty1|tty1]]. OSYR change cela avec un drop-in systemd, {{file:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/autologin.conf}} : il lance `osyr-getty` à la place d'`agetty`, avec `Restart=always` et `RestartSec=0`, si bien que lorsqu'il se termine systemd le relance aussitôt. C'est ainsi que l'écran de connexion revient après qu'une personne s'est déconnectée.

`osyr-getty` est un script shell. Sa première décision est **installé ou non** : le disque compte comme installé quand `/etc/osyr/install.conf` existe ou que `/etc/fstab` monte `/home`.

- Non installé (la clé USB) : il lance `agetty --autologin osyr`. C'est l'ancien comportement, inchangé.
- Installé : toujours un mot de passe, avec une personne ou plusieurs.

Pour un disque installé, il choisit ensuite l'écran (`screen_choice`) : graphique, ou la connexion en texte avec une raison. La connexion en texte est choisie quand la ligne du noyau contient `osyr.login=text`, quand un échec graphique s'est déjà produit à ce démarrage (`/run/osyr/greeter-failed`), quand [[glossary#greetd|greetd]], l'accueil, cage, foot ou la configuration manquent, quand le compte `osyr-greeter` n'existe pas, ou quand personne n'est listé. Les mêmes décisions peuvent être affichées sans rien changer : `osyr-getty --decide`, `--decide-screen`, `--people` et `--home` (les tests et `osyr-hwtest` les utilisent).

Qui est listé vient de `listed`, qui appelle `multiuser.people()` ([[people-and-homes#roles]]). Elle lit seulement `/etc/passwd` et `/etc/group`, jamais l'intérieur d'un dossier personnel. Si elle ne trouve personne (une machine dont les comptes ont perdu le groupe), elle retombe sur les noms que `install.conf` donne dans `ADMINS=` et `LOGIN_USER=`.

:::why
Chaque échec se termine dans la connexion en texte simple, jamais dans une console sans mot de passe et jamais dans un ordinateur verrouillé dehors. C'est pourquoi `osyr-getty` est un script shell avec peu de dépendances : c'est la dernière ligne de défense, il doit donc fonctionner quand les programmes Python, les graphismes ou greetd ne fonctionnent pas.
:::

### Avant que l'écran apparaisse {#getty-before}

Pour le chemin graphique, `graphical()` fait ces étapes dans l'ordre :

1. Attend une vraie carte graphique, jusqu'à `GPU_WAIT` = 45 secondes (`gpu_ready`). Elle ignore le framebuffer simple du micrologiciel (`simpledrm`, `efifb`...) parce que, sur certains ordinateurs, le vrai pilote le remplace quelques secondes plus tard, et un écran dessiné sur l'ancien meurt. Si rien d'autre ne vient, elle utilise le framebuffer simple ; s'il n'y a aucune carte, elle abandonne (code 2).
2. Lance `sweep` : `osyr-homekey sweep` (limité à `SWEEP_WAIT` = 30 secondes) retire les clés de toutes les personnes qui ne sont pas connectées ([[people-and-homes]]).
3. Lance `close_homes` : chaque dossier personnel passe en mode 0700, et les dossiers propres à OSYR à l'intérieur sont fermés aussi (`ownfolders.py`). Rien n'est lu à l'intérieur d'un dossier personnel.
4. Écrit la liste des noms dans `/run/osyr/login-users` (`write_users`).
5. Retire les anciennes marques « prêt », « session » et « récupération », et démarre greetd avec {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.

### Surveiller l'écran {#getty-watch}

Ensuite `osyr-getty` reste et surveille greetd. Il attend le **fichier « prêt »** de l'écran ; si l'écran ne s'est pas montré dans `SHOW_WAIT` = 180 secondes, il arrête greetd. Après cela, toutes les 2 secondes, il vérifie que le fichier « prêt » a été touché dans les `STALE` = 60 secondes (l'écran le touche toutes les 5 secondes, `HEARTBEAT` dans `osyr-greeter`). Un fichier périmé veut dire que l'écran s'est figé : greetd est arrêté. Pendant qu'une personne est connectée, le **fichier de session** de l'écran existe et la surveillance se met en pause. Quand le fichier « prêt » revient après une session, les dossiers personnels sont balayés de nouveau et la liste est réécrite.

Si greetd se termine ou est arrêté, `osyr-getty` enregistre pourquoi (`no-graphics-card`, `cannot-write-run`, `greetd-ended-N`, `screen-not-shown`, `screen-stopped`) dans `/run/osyr/greeter-failed`, termine les processus restants de l'écran (`loginctl terminate-user osyr-greeter`), remet tty1 en mode texte, affiche « the login screen is not available (why); log in here. » (l'écran de connexion n'est pas disponible (pourquoi) ; connectez-vous ici.) et lance `agetty`.

Il y a un cas qui n'est pas un échec : **« Forgot your password? »** (Mot de passe oublié ?). Quand la personne le choisit, l'écran écrit son fichier de récupération et se termine. `osyr-getty` le voit, et lance la console de récupération sur ce même tty, en root (`recover_console` dans `login.py`, voir plus bas). Ensuite il se termine, et systemd le relance, si bien que l'écran revient.

## greetd et sa configuration {#greetd}

greetd est construit par [[glossary#buildroot|Buildroot]] à partir de {{file:package/greetd/greetd.mk}} (version 0.10.3, seulement le démon, écrit en Rust). Sa configuration, {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}, dit ces choses : utiliser le terminal virtuel 1 ; utiliser le service [[glossary#pam|PAM]] `greetd` pour la session de la personne ; lancer `/usr/lib/osyr/osyr-greeter` comme utilisateur `osyr-greeter` avec le service PAM `greetd-greeter`. greetd n'est pas un service systemd à lui : `osyr-getty` le démarre comme enfant.

### Le compte propre à l'écran {#greeter-account}

L'écran de connexion s'exécute en tant que `osyr-greeter` (uid 970, `board/osyr/users.txt`) : pas de mot de passe, pas de dossier personnel, shell `/bin/false`. Trois autres fichiers le limitent :

- {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}} : greetd ouvre la session de ce compte sans rien demander, mais appelle quand même l'étape d'identifiants de PAM. La pile ne réussit que pour `osyr-greeter` (`pam_succeed_if.so user = osyr-greeter`), donc aucun autre compte ne peut être connecté de cette façon.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/user-970.slice.d/osyr-greeter.conf}} : pas de réseau IP (`IPAddressDeny=any`), au plus 400 Mo de mémoire et 128 tâches, et seulement des terminaux, des périphériques graphiques et d'entrée.
- {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-greeter.conf}} : crée `/run/osyr-greeter` (mode 0750), le dossier de travail de l'écran, et met chaque dossier personnel de `/home` en mode 0700.

{{file:board/osyr/rootfs-overlay/etc/systemd/logind.conf.d/osyr-greeter.conf}} fixe `KillUserProcesses=yes` : quand une session se termine, rien de cet utilisateur ne continue de tourner. Pour l'utilisateur de l'écran, cela nettoie ; pour les personnes, cela agit à côté d'`osyr-homekey close`, qui termine lui-même leurs programmes avant de verrouiller le dossier personnel ([[people-and-homes#sweep]]).

## L'écran : osyr-greeter {#greeter}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} est un seul fichier Python avec trois modes.

**Le lanceur** (sans argument, `launch`). Il applique d'abord un filtre sur ses propres appels système (`restrict_sockets` dans `login.py`) : à partir de là, lui et tout ce qu'il démarre ne peuvent créer que des sockets Unix et netlink, et `io_uring` est refusé. Netlink est la façon dont l'écran lit le nom du Wi-Fi depuis le noyau sans aucun réseau IP (`wifi_ssids`). Il lit ensuite l'apparence, choisit la disposition du clavier, demande à `osyr-gpu-probe` si la carte graphique fonctionne (sinon, `WLR_RENDERER=pixman`, dessin par le processeur), et démarre `cage -d -s -- foot -c /etc/osyr/greeter/foot.ini ... osyr-greeter --screen`. Si cage échoue, il essaie une fois de plus, en dessinant avec le processeur (pixman) : quand il a échoué avant que l'écran s'affiche, ou quand la carte graphique a disparu sous un écran qui s'était affiché. Les options de foot portent les couleurs de la personne ; le fichier {{file:board/osyr/rootfs-overlay/etc/osyr/greeter/foot.ini}} a la police, le mode plein écran et un repli sombre.

**L'écran** (`--screen`, classe `Screen`). Il lit les personnes avec `login.login_users()`, montre le logo sous forme d'image sixel (une façon de dessiner une image dans un terminal), les noms, le champ du mot de passe, l'horloge, la version et le nom du réseau. Les flèches ou Tab choisissent un nom ; Entrée sur le dernier élément, « Forgot your password? », termine volontairement l'écran. Dans le champ, chaque caractère s'affiche comme un astérisque, et Échap revient à la liste. Sur Entrée, `Screen.submit` appelle `login.login()` et, après le troisième mauvais mot de passe, attend (`login.backoff` : 5, 10, 15 ... au plus 30 secondes, en plus du propre délai de PAM). Chaque étape va dans le journal (étiquette `osyr-greeter`), jamais le mot de passe.

L'écran relit la liste des personnes toutes les `PEOPLE_EVERY` = 2 secondes : `screen` reçoit `login.login_users` comme `people`, donc une personne ajoutée ou retirée avec `osyr people` apparaît sans redémarrer l'ordinateur. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter#Screen.refresh_users}} garde l'ancienne liste quand la nouvelle est vide (il y a donc toujours quelqu'un avec qui entrer) ou identique. Si la personne dont on tape le mot de passe est retirée, l'écran revient à la liste ; le choix reste sur le même nom. Si la liste ne peut pas être lue, cela est écrit au journal une fois par type d'erreur et la liste reste comme elle était.

**L'aperçu** (`--preview THEME ACCENT LANG`) : le même écran sans greetd. {{file:scripts/login-preview.sh}} le lance dans un conteneur pour fabriquer les images des écrans de connexion et de verrouillage de la documentation (il a besoin de Docker et ne fait pas partie de l'image).

### Ce que l'écran partage avec le reste : login.py {#login-py}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} contient ce dont l'écran et les consoles texte ont tous deux besoin. À part l'image du logo, dessinée avec Pillow, il n'utilise que la bibliothèque standard et les propres modules d'OSYR.

- **Le miroir.** L'écran doit ressembler au bureau de la personne (thème, accent, langue, clavier), mais il ne doit jamais lire le dossier personnel d'une personne. Donc la propre session de la personne copie quatre réglages dans un fichier système, `/var/lib/osyr/login-look.conf` (`MIRROR`). Le programme {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-sync}} le fait à chaque connexion (`osyr-session` le lance en arrière-plan), et les commandes d'apparence appellent `login.sync_later` après chaque changement. `sync` écrit par l'aide root `osyr-settings-root login-look`, et `mirror_text` refuse tout ce qui est hors des listes fixes, si bien que rien de ce qu'une personne tape n'atteint le fichier. `read_mirror` le lit strictement : tout ce qui est inconnu devient la valeur par défaut. Avant la première connexion, `screen_look` prend la langue dans `/etc/locale.conf` et le clavier dans la disposition de la console.
- **Les mots.** `WORDS` contient les messages de l'écran en sept langues ; `colours` contient la palette de chaque apparence ([[desktop]]).
- **Le client greetd.** `Greetd` parle au socket de greetd (`$GREETD_SOCK`) : une longueur de 4 octets dans l'ordre des octets de la machine, puis du JSON. `login()` fait un essai : `create_session`, puis `post_auth_message_response` avec le mot de passe, puis `start_session` avec la commande `/usr/bin/osyr-session --login`. Elle renvoie `ok`, `wrong` ou `error`. Une question à laquelle cet écran ne peut pas répondre (une invite visible, un second secret) annule la session.
- **Les consoles texte autour d'une connexion** (voir « Quand quelque chose ne va pas avec le dossier personnel ou le mot de passe » plus bas).

## Les vérifications : les piles PAM {#pam}

Les piles PAM sont des listes de lignes ; chaque ligne nomme un module et dit quoi faire de sa réponse. OSYR en livre ces fichiers :

| Fichier | Utilisé par | Remarque |
| --- | --- | --- |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} | la session de la personne par l'écran de connexion | la vérification complète, ci-dessous |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/login}} | la console texte et la connexion automatique de la clé | la même pile que `greetd` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}} | la session propre de l'écran | ne réussit que pour `osyr-greeter` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/system-auth}} | `passwd`, `chpasswd` et les outils shadow | `pam_unix` simple |

Deux connexions qui utilisent une même pile veulent dire qu'elles vérifient toujours de la même façon. Dans `greetd` et `login`, l'ordre est :

1. **auth** : `pam_faillock preauth` (le compte est-il verrouillé ?) ; si oui, `pam_exec` lance `osyr-login-locked` et la connexion s'arrête ; puis `pam_unix` vérifie le mot de passe ; un mauvais est compté (`authfail`), un bon efface le compte (`authsucc`) ; puis `pam_osyr_home stash` garde le mot de passe en mémoire pour l'étape de session. Les sauts `[success=1 ...]` comptent des lignes d'un même type ; les tests les recalculent (`tests/login_cases.py`).
2. **account** : ni verrouillé ni expiré ; la personne est dans le groupe `osyr-people` ; et `pam_osyr_home check` regarde son [[glossary#key-file|fichier de clé]]. Un fichier manquant ne refuse pas la connexion : `check` passe, `open` plus bas ne peut pas ouvrir le dossier personnel, et la session s'ouvre verrouillée (`osyr-session --locked-home` le dit).
3. **password** : pour une personne, un changement de mot de passe par PAM est refusé (`pam_deny`), parce que le changer doit aussi ré-envelopper la clé du dossier personnel : cela n'est fait que par `osyr-homekey`.
4. **session** : limites, environnement (dont la langue de `/etc/locale.conf`), `pam_systemd` (enregistre la session auprès de [[glossary#logind|logind]] et fabrique `/run/user/<uid>`), et enfin `pam_osyr_home open`, qui déverrouille le dossier personnel. Le module est expliqué dans [[people-and-homes]].

{{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}} fixe le verrou : `deny = 10` mauvais mots de passe dans `fail_interval = 900` secondes verrouillent le compte pendant `unlock_time = 300` secondes. Root n'est jamais verrouillé. Le compte est dans `/run/faillock`, donc un redémarrage l'efface. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-locked}} affiche le message « verrouillé » dans la langue de la personne (lue dans le miroir, jamais dans le dossier personnel), écrit une ligne dans le journal système, et sort toujours avec 1.

## La session : osyr-session et osyr-console {#session}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} est un script shell qui s'exécute deux fois dans une connexion.

- **`osyr-session --login`** : ce que greetd démarre. Il vit dans `/usr`, pas dans le dossier personnel de la personne, donc il peut s'exécuter même quand le dossier personnel ne s'est pas ouvert. Si `OSYR_HOME_LOCKED=1` (fixé par le module PAM), il affiche l'avis « your home could not be opened » (votre dossier personnel n'a pas pu être ouvert) et se termine. Ensuite sa fonction `forced_change` lance les étapes de première connexion : si `OSYR_MUST_CHANGE=1` (un administrateur a fixé ou réinitialisé le mot de passe), un mot de passe propre à la personne et une phrase de récupération propre (`forced_change_main` ; le laisser vide ou épuiser les essais termine la session) ; sinon, si le fichier de rappel `~/.local/state/osyr/phrase-due` est là, seulement la phrase encore due (`phrase_due_main`, qui ne termine jamais la session). Il exporte ensuite `OSYR_MUST_CHANGE=done`, pour que rien ne s'exécute deux fois, et démarre le shell de connexion de la personne.
- **`osyr-session`** (depuis `~/.bash_profile` sur tty1) : lit la langue de la personne, crée `~/.local/state/osyr` en mode 0700, met à jour les fichiers de shell (`osyr-skel-sync`), lance `osyr-login-sync` et `osyr-notices show` en arrière-plan, attend la carte graphique, lance `osyr-gpu-probe` (sans pilote 3D utilisable, il fixe `WLR_RENDERER=pixman`, parce que les threads du processeur sont nécessaires au modèle), et démarre `sway -c /etc/sway/config`. Si sway échoue avec « Found 0 GPUs » ou « Failed to create renderer », il réessaie une fois. Le journal est `~/.local/state/osyr/sway.log` (plus bas, « Un journal qui reste petit »). Comment cela se termine est dans « La déconnexion » plus bas.
- **`osyr-session --first-login`** : seulement les étapes de première connexion, pour une connexion sur une **console texte** (tty2, la ligne série, la connexion texte de tty1). {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-home.sh}}, que `/etc/profile` lit avant les propres fichiers de la personne, le lance quand le module PAM a fixé `OSYR_MUST_CHANGE=1` ou que le rappel `phrase-due` est là ; laisser le mot de passe vide (ou Ctrl+D) déconnecte, comme sur l'écran. Ctrl+C et Ctrl+\ sont ignorés pendant ces étapes (le fichier lance l'aide depuis un sous-shell qui les ignore, puis `exec`) : un shell de connexion dont l'enfant est mort de Ctrl+C cesserait de lire `/etc/profile` et donnerait un shell, ce qui sauterait le changement. Quand le module PAM a fixé `OSYR_HOME_LOCKED=1`, le même fichier affiche à la place l'avis « home could not be opened », va dans `/`, et laisse la console ouverte, parce qu'un administrateur peut en avoir besoin pour des réparations. Il ne fait rien dans un terminal graphique (`WAYLAND_DISPLAY` fixé), dans un shell non interactif, ou une fois que `OSYR_MUST_CHANGE=done`.

Les deux chemins, `osyr-session --login` de l'écran (après `forced_change`) et `osyr-home.sh` sur une console texte avec le dossier personnel ouvert (après ces étapes, s'il y en a eu), lancent `osyr-user-units` en arrière-plan (ci-dessous).

#### Un journal qui reste petit : osyr-logcap {#logcap}

`sway.log` contient la sortie de sway et la sortie d'erreurs de chaque programme que sway lance. Après une sortie de
veille, une erreur graphique a été répétée 18 567 fois, 3,7 Mo en un après-midi. C'est pourquoi `osyr-session` lance
sway à travers {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-logcap}} (code dans
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logcap.py}}), dans sa fonction `run_sway` :

- une ligne est comparée sans son horodatage et avec ses nombres effacés (`key_of`) ; les `REPEAT_FIRST` (5) premières
  fois elle est écrite telle quelle, ensuite elle est seulement comptée, et une ligne « (the next line repeated, N more
  times so far: ...) » est écrite quand le compte atteint 10, 100, 1000..., et « (a line repeated N more times in all: ...) » à la fin pour les autres ;
- le fichier cesse de grandir à `CAP` (1 Mio ; une ligne, qui nomme le journal, le dit) ; les `TAIL_LINES` (200) dernières lignes continuent dans
  `sway.log.tail`, réécrit toutes les quelques secondes et à la fin, si bien que la fin d'une longue session est
  toujours là ;
- le journal est un fichier de la personne (0600, jamais suivi à travers un lien) ; une écriture qui échoue arrête le
  journal, jamais sway. SIGTERM, SIGHUP, SIGINT et SIGQUIT sont transmis à sway.

Le code de sortie est celui de sway, si bien que les nouvelles tentatives décrites plus haut fonctionnent toujours.
`osyr-logcap` crée un fichier « prêt » dès que sway a démarré : un échec avant cela (l'assistant manque ou ne peut pas
s'exécuter, ou le code 125, le journal n'a pas pu être ouvert) est celui de l'assistant lui-même, et `osyr-session`
lance alors sway en écrivant le fichier lui-même, comme avant. Une fois sway démarré, ce repli ne le lance jamais une
seconde fois.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} est ce que sway exécute dans sa première fenêtre ([[desktop]]) : il démarre `osyr-firstboot`, et si celui-ci s'est terminé, l'assistant `osyr-chat` ([[assistant]]) dans une boucle. Quitter l'assistant propose Entrée pour le rouvrir, ou `shell` pour rester dans un terminal. Depuis la v0.76.0, ce qui a été tapé ou collé avant cette proposition, ou avant l'ouverture d'un shell, est retiré (`drop_waiting`), et une ligne collée attend Entrée.

### Les services propres de la personne : osyr-user-units {#user-units}

`pam_systemd` démarre le gestionnaire utilisateur systemd de la personne (`systemd --user`) et l'attend, et c'est
seulement ensuite que `pam_osyr_home open` ajoute la clé du dossier personnel, environ trois secondes plus tard. Quand
le gestionnaire démarre, il lit ses dossiers d'unités et calcule ce que veut `default.target` : avec le dossier
personnel encore verrouillé, il ne peut pas lire `~/.config/systemd/user`. Ainsi les services et minuteries qu'une
personne avait faits, les liens de `systemctl --user enable` (aussi vers des unités livrées dans
`/usr/lib/systemd/user`, comme `osyr-call-ring` ou `osyr-sync.timer`), chaque `osyr schedule` et
`~/.config/environment.d` étaient invisibles à la connexion, et une unité livrée dont la condition regarde dans le
dossier personnel (`osyr-call.service`) était sautée. Vu sur un portable le 17 Dec 2026 : deux unités activées n'ont
démarré qu'après un `systemctl --user restart` à la main.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-user-units}} (code dans
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py}}) répare cela une fois le dossier personnel ouvert. Il
s'exécute en tant que la personne, jamais en root, et jamais quand `OSYR_HOME_LOCKED=1` :

1. `systemctl --user daemon-reload` : le gestionnaire relit ses dossiers, les liens et `environment.d`.
2. `to_start` parcourt ce que `default.target` entraîne (Wants, Requires, Upholds) à travers chaque unité qui tourne
   ou attend encore de démarrer, et garde chaque unité que ce gestionnaire n'a **jamais** démarrée : inactive, sans
   tâche en attente, et avec `InactiveExitTimestampMonotonic` égal à 0 (systemd garde ce temps à travers un
   rechargement).
3. Un `systemctl --user start --no-block` pour chacune de ces unités, si bien qu'une unité qui ne peut même pas être
   mise en file (elle requiert une unité qui n'existe pas) échoue seule. `names_of` lit les noms en défaisant les
   guillemets de systemd : un nom échappé, comme l'instance d'un modèle faite avec `systemd-escape`, arrive entre
   guillemets doubles avec sa barre oblique inverse doublée.
4. `wireplumber_state` répare les réglages du son. WirePlumber (le programme qui choisit les périphériques audio et
   garde leurs volumes) démarre avec le gestionnaire, avant l'ouverture du dossier personnel ; il ne pouvait pas créer
   `~/.local/state/wireplumber` (« Required key not available ») et ne réessayait pas, si bien que les volumes, le
   niveau du micro et le périphérique par défaut étaient oubliés à chaque connexion (vu sur un portable en v0.72, le
   22 décembre 2026). Désormais le dossier est créé ici (0700), et WirePlumber est redémarré **une fois**
   (`--no-block`) seulement quand le journal de son exécution actuelle (son `InvocationID`, lu par
   `journal_has_failure`) montre cet échec (`WP_FAILED`). Sans échec dans le journal, il est laissé tranquille, si bien
   qu'une connexion ultérieure dans le même démarrage ne redémarre jamais un WirePlumber sain. Le WirePlumber de
   l'écran de connexion appartient à un autre compte et n'est pas touché.

Rien ne démarre deux fois : une unité qui tourne, un oneshot déjà exécuté, une unité en échec et une que la personne a
arrêtée ont toutes un temps et sont laissées tranquilles. Un simple `systemctl --user start default.target` a été
essayé et écarté : il relançait un oneshot déjà terminé et ne démarrait pas les nouvelles minuteries, parce que
`timers.target` était déjà actif. Deux connexions au même moment passent chacune à leur tour grâce à un verrou dans
`$XDG_RUNTIME_DIR/osyr`. Le résultat est une ligne `user-units` dans `tools.log` ([[diagnostics]]) ; une erreur
n'arrête jamais la connexion. Lancé depuis l'arbre, par exemple par un test sur l'ordinateur d'un développeur, il ne
fait rien sauf si le test le demande (`OSYR_USER_UNITS_TREE=1`), il ne touche donc jamais le gestionnaire du
développeur.

Il s'exécute une fois par connexion : le premier shell de connexion exporte `OSYR_USER_UNITS=started`, si bien qu'un
`bash -l` imbriqué ou une fenêtre tmux ne le relance pas, et `sudo -i` (root) ne le lance jamais. La ligne
`user-units` de `tools.log` ne porte que des comptes, par exemple `ok OK "3 started, 0 failed, 0 skipped"`, ou
`partial PARTIAL` quand une unité a échoué ; skipped compte les noms qui ne sont pas des noms d'unité, et ", walk cut"
dit que la limite de 1000 unités a arrêté le parcours. ", wireplumber restarted" (ou "restart_failed") est ajouté quand l'étape 4 l'a redémarré. Si le code d'OSYR ne peut même pas être chargé, le programme
laisse quand même `user-units fail IMPORT` grâce à `osyr-trace`. `osyr-call-ring` et `osyr-sync.timer` ont une section
`[Install]` pour que `enable` fonctionne, et restent éteints pour tout le monde grâce à
{{file:board/osyr/rootfs-overlay/etc/systemd/user-preset/10-osyr.preset}}.

### La déconnexion {#logout}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-logout}} (code dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py#main}}) est ce que lance Super+Maj+E ([[desktop]]), et on peut aussi le taper dans le lanceur (Super+D). Il demande d'abord, dans la langue de la personne, avec le menu du lanceur (`osyr-menu`) : « Cancel » est la première ligne, puis « Log out », puis les titres des fenêtres ouvertes (`windows()` lit l'arbre de sway ; au plus `MAX_LISTED` = 8, puis « and N more »), parce que leur travail non enregistré est perdu. Échap ou « Cancel » ne change rien. Sur « Log out », `close_browser()` fait d'abord fermer ses fenêtres dans l'ordre à OSYR Browser tant qu'elles ont encore un écran, pour qu'elles puissent revenir la prochaine fois ([[the-box#other-browser-quit]]) : elle attend au plus 15 secondes, pas du tout quand ce navigateur ne tourne pas, et un échec est écrit dans le journal (`BROWSER_STILL_RUNNING`, `BROWSER_QUIT_FAILED`) mais n'arrête jamais la déconnexion. Depuis la v0.76.0, le fichier marqueur nommé ensuite est déjà écrit avant cela (`mark()`), pour que ce qui se ferme ne soit pas enregistré comme fermé. Puis `leave()` écrit un fichier marqueur, `$XDG_RUNTIME_DIR/osyr/logout` (mode 0600, jamais à travers un lien), et lance `swaymsg exit` ; si sway ne le prend pas, le marqueur est retiré de nouveau et un avis dit que la session est toujours ouverte. Un `exit` en échec compte tout de même comme accepté si sway ne répond plus juste après (`sway_answers()` interroge `swaymsg -t get_version` jusqu'à trois fois) : sway se termine souvent avant d'envoyer sa réponse à `exit`, et sans cela le marqueur serait retiré alors que la session se ferme. `osyr-logout --now` saute la question. En dehors du bureau, il refuse (sortie 2, `NOT_IN_DESKTOP`).

Quand sway se termine, `osyr-session` décide de ce qui s'est passé. Il retire tout ancien marqueur avant le démarrage de sway et chronomètre la durée d'exécution de sway :

| Comment sway s'est terminé | Ce que fait `osyr-session` |
| --- | --- |
| le marqueur est là (un vrai fichier, pas un lien) | la personne s'est déconnectée : il se termine |
| code de sortie 0 après au moins `QUICK` = 10 secondes (`OSYR_SESSION_QUICK`) : `swaymsg exit` tapé à la main, logind qui termine la session | pareil : il se termine |
| sur un ordinateur installé (`/etc/osyr/install.conf` est là) : sway a tourné au moins 10 secondes puis a échoué (un plantage) | il dit « the desktop stopped » (le bureau s'est arrêté) avec le chemin du journal, écrit une trace (`session crash-end`), attend 5 secondes et se termine : la session se termine, le dossier personnel se verrouille et l'écran de connexion revient |
| sway n'a pas pu démarrer ou s'est terminé en moins de 10 secondes, ou tout échec sur la clé USB | un shell sur tty1 avec le chemin du journal et « Type 'exec osyr-session' to retry » (tapez 'exec osyr-session' pour réessayer), le seul moyen de réparer, jamais une boucle de connexion |

Un bureau qui s'est terminé sans `osyr-logout` (les deuxième et troisième lignes) n'a pas d'abord fermé le navigateur. Ce navigateur est alors en train de se terminer de lui-même et de noter ses fenêtres ouvertes : `osyr-session` l'attend donc (`browser_quit`, les mêmes 15 secondes au plus) avant de se terminer, puisque la fin de la session arrête tous les programmes d'un coup. Après `osyr-logout`, il n'attend pas une seconde fois. Quand l'ordinateur est éteint ou redémarré, une unité du système fait ce travail avant que les sessions soient arrêtées ([[the-box#other-browser-quit]]).

Comme `~/.bash_profile` a démarré `osyr-session` avec `exec`, sa fin termine la connexion : PAM ferme la session (`osyr-homekey close` termine les programmes de la personne et retire la clé du dossier personnel, sauf si elle a une autre session ouverte, [[people-and-homes#sweep]]) et greetd affiche de nouveau l'écran de connexion, ce qu'`osyr-getty` voit comme le retour du fichier « prêt » (voir « Surveiller l'écran »). Sur la clé USB, la connexion automatique redémarre le bureau.

Un plantage sur un ordinateur installé termine la session, parce qu'un shell laissé sur tty1 avec le dossier personnel ouvert serait un moyen de contourner l'écran de verrouillage (un sway qui plante sous swaylock). Un bureau qui n'a jamais démarré reçoit quand même le shell, puisque c'est le seul moyen de réparer depuis l'écran ; il n'y a pas de boucle, car l'écran de connexion redemande un mot de passe. Sur la clé USB, tout échec donne le shell : sa connexion automatique relancerait sans cesse un bureau qui plante. Avant la v0.60.0, Super+Maj+E lançait `swaymsg exit` et laissait toujours un shell sur tty1, connecté, pour la personne suivante.

## Quand quelque chose ne va pas avec le dossier personnel ou le mot de passe {#consoles}

Quatre petits écrans texte vivent dans `login.py`, dans la langue de l'écran, comme de simples programmes de terminal (`Console` lit une réponse avec un délai et sans écho pour les secrets ; l'écho est coupé avant que la question ne s'affiche, donc ce qui est tapé après son apparition n'est ni montré ni perdu) :

| Écran | Lancé par | Quand | Ce qu'il fait |
| --- | --- | --- | --- |
| `locked_main` | `osyr-session --locked-home` | le dossier personnel ne s'est pas ouvert | le dit, et attend Entrée ; la session se termine |
| `forced_change_main` | `osyr-session` | le mot de passe a été fixé par un administrateur (`OSYR_MUST_CHANGE=1`) | demande le mot de passe actuel et le nouveau (deux fois ; le même est refusé, `SAME_PASSWORD`), puis appelle `osyr-homekey passwd`, puis montre la nouvelle phrase de récupération propre à la personne et lui fait retaper deux groupes (`own_phrase_step`, [[people-and-homes#must-change]]) ; 5 essais |
| `phrase_due_main` | `osyr-session` | une phrase de récupération encore due (`phrase-due`) | demande le mot de passe, `osyr-homekey recovery` fabrique une nouvelle phrase, montrée et retapée ; laissé vide, il revient à la connexion suivante ; 3 essais ; ne termine jamais la session |
| `recover_console` | `osyr-getty`, en root | « Forgot your password? » | demande le nom, la phrase de récupération et un nouveau mot de passe et appelle `osyr-homekey recover` ; 3 essais |

Avant de récupérer qui que ce soit, `recover_account_ok` demande à la pile de compte PAM `osyr-recover` ({{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, [[people-and-homes]]) si le compte peut être récupéré, par la bibliothèque C avec `ctypes`. Après une récupération réussie, `reset_faillock` efface le compte des échecs, pour que les mauvais essais du mot de passe oublié ne verrouillent pas le nouveau. Les secrets vont seulement sur l'entrée standard de l'aide et ne sont jamais journalisés.

## L'écran de verrouillage {#lock}

La même apparence est réutilisée quand l'écran se verrouille. Le verrouillage a lieu dans trois situations :

| Quand | Qui le demande | Fichier |
| --- | --- | --- |
| temps d'inactivité (20 minutes par défaut) | `swayidle`, démarré par `osyr-idle` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} ([[desktop]]) |
| une touche, ou le verrou de logind (le capot, `loginctl lock-session`) | `osyr-idle lock-now` (Super+Ctrl+L), `osyr-idle lock-fast` | pareil |
| avant chaque mise en veille | `osyr-sleep-lock`, lancé par systemd | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-sleep-lock}} |

Les trois finissent de la même façon : `osyr-idle` lance `osyr-lockimage`, puis `swaylock` avec l'apparence de la personne ({{file:board/osyr/rootfs-overlay/etc/swaylock/config}} pour l'apparence sombre par défaut ; les autres apparences ont leur fichier dans `/etc/osyr/theme/`). `swaylock` est construit à partir de {{file:package/swaylock/swaylock.mk}} (version 1.8.6, PAM activé).

**L'image.** swaylock dessine un anneau mais pas de texte. Pour dire à la personne quoi faire, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-lockimage}} appelle `lockscreen.render` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py#render}}), qui dessine avec Pillow une image dans la disposition de l'écran de connexion : le logo, le nom de la personne, la place de l'anneau, « Locked · Type your password and press Enter. » (Verrouillé · Tapez votre mot de passe et appuyez sur Entrée.), et une ligne du bas avec la version, l'heure du verrouillage et le réseau. Le texte est en sept langues (`WORDS`). Elle ne montre rien de privé. L'heure est le moment du verrouillage, pas une horloge en direct, et elle le dit (« Locked at 14:32 »). Si le dessin échoue, `osyr-idle` verrouille sans l'image : un verrouillage n'attend jamais une image.

:::why
On pourrait modifier swaylock pour qu'il dessine une horloge et du texte. L'explication du module lui-même pour ne pas le faire : swaylock est le programme qui garde la session, donc une modification en lui (du code C) risque de laisser la personne devant un écran sans moyen d'entrer. Une image séparée, fabriquée par un petit programme Python et montrée par un swaylock non modifié, garde le gardien petit. Le prix est que l'horloge n'est pas en direct.
:::

**Est-ce verrouillé ?** `lockscreen.is_locked` échoue en fermant : il dit « verrouillé » si le fichier marqueur `$XDG_RUNTIME_DIR/osyr/locked` existe, si un swaylock de cette personne tourne, ou s'il ne peut pas savoir. Le lecteur d'écran ([[desktop]]) l'utilise pour ne jamais lire à voix haute ce qui se trouve derrière le verrou.

**Verrouiller avant la veille.** Le crochet « avant la veille » de swayidle ne peut pas fonctionner ici : sans polkit, logind ne donne pas à la personne d'inhibiteur de veille, donc le verrouillage venait auparavant après le réveil. À la place, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-sleep-lock.service}} s'exécute en root avant `sleep.target` (tiré par {{file:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/osyr-sleep-lock.conf}}). Le programme trouve chaque sway d'une personne (uid 1000 ou plus), demande à chacun, en tant que cette personne, de lancer `osyr-idle sleep-lock`, et attend que swaylock écrive son fichier « prêt » avec un swaylock de ce bureau en marche (`Desktop.locked`). Si sway ne peut pas être sollicité, il utilise `loginctl lock-sessions`. Il attend au plus `WAIT` = 8 secondes (`OSYR_SLEEP_LOCK_WAIT`) ; ensuite l'ordinateur se met en veille quand même, et le journal dit « screen NOT locked » : un portable à 3 % ne doit pas mourir éveillé.

## Quand la mémoire manque {#memory}

Quand un portable manque de mémoire, le noyau termine le programme au score le plus haut : sa taille plus son
`oom_score_adj`. Sur un portable de 7 Go avec sept onglets du navigateur, il a un jour terminé le son et le bus de
messages de la session avant la grande page web qui tenait la mémoire, parce que systemd donne 200 à tous les services
de l'utilisateur. Désormais chaque sorte de programme a sa place, écrite dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/memorder.py}} : d'abord OSYR Browser (800, fixé par son lanceur, comme le moteur de l'éditeur de diagrammes et le modèle d'embeddings), puis la boîte (700), les
modèles (600 et 500), les services ordinaires de l'utilisateur et ce que la personne ou l'assistant lance (100), les services du système (0), et en dernier la
session (-100) et le verrouillage de l'écran (-200). Le navigateur écrit 0 pour son propre processus principal en
démarrant ; son 800 lui est donc redonné une fois qu'il tourne : au navigateur de la personne par l'hôte natif de
l'extension ([[falken-apps#firefox]]), à la copie de l'éditeur de Diagrammes par un petit programme de l'éditeur
([[falken-apps#drawio]]). Les changements que le navigateur ferait ensuite lui-même sont désactivés par la politique.

Un programme peut monter sa valeur, et ne la descendre que jusqu'à un plancher que root a donné à l'un de ses parents.
Les planchers sont donc posés côté système : la connexion sur tty1 à -200 ({{dir:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/}}), le gestionnaire d'utilisateur de
la personne à -100 ({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-memorder.conf}}), la valeur par défaut des services de l'utilisateur à 100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user.conf.d/}}), et le bus de messages,
PipeWire et WirePlumber à -100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user/}}). `osyr-session` met sway à -100 avant de le lancer, et `osyr-idle` met swaylock
à -200. Si swaylock est terminé malgré tout, sway garde l'écran verrouillé, et `osyr-idle` lance un nouveau
verrouillage, qui reprend le verrou.

Tout ce que sway démarre hérite de son -100 ; les programmes que lance la personne ou l'assistant montent donc à 100 à leur démarrage (`memorder.at_least`) : le terminal (`osyr-term`, sauf celui qui fait tourner le chat), le lanceur (`osyr-menu`), chaque commande `osyr`, les lignes de commande de l'assistant et les applications Falken. Un programme emballé est alors terminé avant les modèles et la session, jamais après.

**systemd-oomd**, qui peut agir avant que le noyau ait à choisir, garde ses limites dans {{dir:board/osyr/rootfs-overlay/etc/systemd/oomd.conf.d/}} (swap plein à 90 %, ou bloqué en attente de mémoire 40 % du temps pendant 15 secondes) pour les unités qui demandent à être surveillées. Aucune unité d'OSYR ne le demande, c'est donc le noyau qui choisit. Le fichier `oom.txt` du rapport de problème ([[diagnostics#diag]]) dit ce que l'un ou l'autre a terminé.

## Ce que cela protège, et ce que cela ne protège pas {#limits}

- L'écran de connexion ne peut pas lire un dossier personnel et n'a pas de réseau IP ; son apparence vient d'une copie système de quatre réglages.
- Les mauvais mots de passe sont limités par faillock (10 en 15 minutes, 5 minutes d'attente) et par les propres attentes de l'écran.
- Un échec de la connexion graphique se termine toujours dans une connexion texte avec mot de passe, jamais dans une console ouverte.
- La clé USB n'a **pas de mot de passe** : sa seule personne est connectée automatiquement. C'est voulu (voir [[people-and-homes]]).
- Le compte de faillock est gardé dans `/run`, donc redémarrer l'ordinateur l'efface.
- Le verrouillage avant la veille attend au plus 8 secondes. Si sway ne répond pas à temps, l'ordinateur se met en veille déverrouillé, et seul le journal le consigne.

Tout le chemin en une histoire : [[when-you-log-in]]. Le bureau qui démarre à la fin : [[desktop]].
