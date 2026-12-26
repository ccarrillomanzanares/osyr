---
id: osyr-cli
title: La commande osyr et ses réponses JSON
short: La commande osyr
summary: Une seule commande pour la personne et l'assistant : comment cli.py répartit vers chaque espace, la forme du résultat que renvoie chaque commande, l'aide pour le modèle, et la trace que laisse chaque exécution.
commit: 3de4f73d
---

## Pourquoi cette pièce existe {#why}

OSYR est construit pour un petit modèle local. Un modèle de quelques milliards de paramètres suit bien une recette fixe et lit mal la sortie libre des outils Linux : `nmcli`, `iw`, `lsblk` et `systemctl` affichent tous différemment, et une erreur de lecture est une mauvaise action. La réponse du projet (voir [[start-here]]) est d'adapter le système au modèle : donner à tout le système **une seule commande, `osyr`**, dont les réponses ont toujours la même forme.

La même commande est utilisée par la personne dans un terminal. Ainsi, une personne qui tape `osyr net status` et l'assistant qui l'exécute obtiennent le même programme, les mêmes vérifications et, avec `--json`, les mêmes champs. Ce chapitre explique comment cette commande est assemblée : comment elle trouve le bon code pour une commande, à quoi ressemble chaque réponse, comment fonctionne l'aide pour le modèle, et les quelques petites aides que toutes les commandes partagent. Ce que chaque commande fait à l'intérieur relève du chapitre de son domaine ; la liste complète est dans [[commands]].

## Du clavier à une commande {#dispatch}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr}} fait onze lignes. Il nomme le processus `osyr` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}}), met `/usr/lib/osyr` dans le chemin d'import et appelle `main()` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#main}}. Tout le reste est un paquet Python, `osyr`, dans `/usr/lib/osyr/osyr/` (le `__init__.py` du dossier est une description d'un paragraphe du contrat).

### Les espaces et `register` {#register}

Un **espace** est le premier mot après `osyr` : `net`, `ui`, `files`, `update`... Chaque espace est un module (ou un petit paquet) et chaque module a une fonction `register(sub)`. Elle ajoute son propre sous-analyseur à l'analyseur principal avec `sub.add_parser(name, help=...)`, ajoute ses sous-commandes et ses options, et attache la fonction qui exécute chacune avec `set_defaults(func=...)`. `ui` en est un bon exemple : {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py#register}} enregistre lui-même `brightness`, `keyboard`, `clock` et `screenshot`, et demande à `idle`, `theme` et `display` d'ajouter les leurs ([[desktop]]). Il ajoute aussi `ui restore`, une commande réservée à la personne : elle est laissée de côté quand l'analyseur est construit dans le chat (`PERSON_COMMANDS` dans `ui.py`, ou `OSYR_CHAT_SESSION`).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}} est le seul endroit où la liste des espaces existe. Elle importe chaque module et appelle son `register`, dans une liste fixe (presque alphabétique) ; `people` ([[people-and-homes]]) est chargé à part, et seulement si son fichier existe (une erreur à l'intérieur n'est pas cachée). L'analyseur est **argparse** de la bibliothèque standard de Python, enveloppé dans une petite classe, `Parser`, dont `error()` lève `UsageError` au lieu d'afficher puis de quitter. C'est ainsi que le chat de l'assistant peut demander « cette commande est-elle valide ? » sans que l'analyseur écrive à l'écran.

:::note
`--json` est accepté à n'importe quelle position (`osyr net status --json`). `main` le retire de la liste d'arguments avant l'analyse, donc aucune commande n'a à le déclarer.
:::

### Exécuter une commande {#main}

`main(argv)` fait ceci, dans l'ordre :

1. Construit l'analyseur et retire `--json`.
2. Vérifie si le premier mot est une **application Falken** (`falken_app`) : un mot qui n'est pas l'un des espaces propres d'osyr mais qui est le nom d'une application installée, comme dans `osyr notes list`. Ces commandes ne sont pas dans l'analyseur ; chaque application déclare les siennes, et `falkencli.run` les traite ([[falken-apps]]). Un espace propre d'osyr l'emporte toujours sur une application du même nom.
3. Sinon, analyse les arguments. Une erreur devient le résultat `USAGE` avec l'indice « Run: osyr --help ».
4. Exécute la fonction de la commande, `args.func(args)`, qui renvoie un `Result` (ci-dessous).
5. Si quoi que ce soit lève une exception, la réponse reste un résultat, `INTERNAL_ERROR`, avec l'indice « A fault in OSYR itself, not something to try again » (un défaut d'OSYR lui-même, pas quelque chose à réessayer) et la ligne qui dit comment le signaler. Ctrl+C se termine avec le code de sortie 130. Une sorte de défaut n'est pas un défaut d'OSYR : une `OSError` sur un fichier ou un dossier avec l'un des numéros d'erreur de `FILE_ERRNOS` (disque en lecture seule, pas de permission, disque plein, dossier inexistant...) devient le résultat `FILE_ERROR`, avec l'endroit et la raison en mots simples issus de `why_not` (`_WHY` dans `result.py`), parce que c'est le problème de la personne. Une commande qui sait mieux a déjà répondu avec ses propres mots (comme le fait `osyr passwords export` avec `CANNOT_WRITE`), donc ceci est le filet en dessous ; l'endroit est tout de même tracé comme un plantage, pour qu'on trouve une commande qui aurait dû le rattraper.
   Quelle `OSError` compte, c'est `persons_file_error` dans `cli.py` qui le décide : les erreurs de disque (`DISK_ERRNOS` : lecture seule, plein, pas de permission, entrée/sortie) comptent toujours quand elles nomment un fichier,
   mais « fichier inexistant » et les cas voisins seulement pour un chemin complet hors des endroits propres à OSYR (`SYSTEM_PLACES` et les dossiers `osyr` de la personne) ; une erreur au lancement d'un programme, ou un fichier propre à OSYR qui manque,
   reste `INTERNAL_ERROR` ([[glossary#file-error]]).
   (Nouveau dans la v0.72.0.)
6. **Laisse une trace** (`trace.record`) des mots de la commande, de son code de résultat et de sa durée. Jamais ses arguments ni sa réponse. Les traces sont ce que collecte le rapport de problème ([[diagnostics]]). Deux exceptions n'enregistrent que les échecs : `clipboard record`, qui s'exécute à chaque copie, et un résultat marqué `quiet` (depuis la v0.73.0 : une réponse ok qui n'a rien fait, comme l'exécution par un minuteur des rappels qui n'avaient rien à dire, `remind.py`).
7. Affiche le résultat et sort avec 0 (`ok`) ou 1.

## La forme de chaque réponse : Result {#result}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/result.py#Result}} est la seule chose qu'une commande renvoie. Ses champs :

| Champ | Sens |
| --- | --- |
| `ok` | vrai ou faux |
| `code` | un code stable en anglais, `OK` ou une erreur comme `NET_NO_LINK` ; c'est sur quoi s'appuient les scripts et le modèle |
| `data` | seulement ce qui est nécessaire, sous la forme d'un petit dictionnaire |
| `hint` | l'étape suivante suggérée, une ligne |
| `confirm` | un jeton, fixé quand la commande refuse de faire quelque chose de destructeur tant que ce n'est pas confirmé |
| `text` | la même réponse pour une personne (ne fait pas partie du JSON) |
| `say` | pour la réponse d'une application, une phrase à dire à voix haute (ajouté au JSON seulement s'il est fixé) |
| `quiet` | une réponse ok qui ne laisse aucune ligne dans la trace (ne fait pas partie du JSON) |
| `trace` | des comptes et des mots fixes en plus pour la ligne de trace (jamais le contenu) |

`emit(as_json)` l'affiche. Avec `--json`, la ligne est `{"ok", "code", "data", "hint", "confirm"}` (plus `say`). Sans cela, une personne reçoit le `text`, ou `ERROR <code>` quand il n'y en a pas, puis l'indice ; un échec va sur la sortie d'erreur standard. `fail(code, hint, data, text)` est la façon courte de construire un résultat en échec. `REPORT` est une phrase partagée (« the user types /report in the chat, or runs osyr-diag ») que les indices ajoutent après un défaut, pour que le modèle sache qu'il ne doit pas lancer lui-même le diagnostic.

:::why
Deux règles tiennent le modèle hors des ennuis. Le **code** est stable et documenté, si bien qu'une recette peut dire « si `NET_NO_LINK`, faire X » au lieu d'analyser des mots. L'**indice** met l'étape suivante dans la réponse, pour que le modèle n'ait pas à s'en souvenir. Un indice est aussi une instruction que le modèle suivra, donc les indices sont écrits avec soin.
:::

### Confirmer quelque chose de destructeur {#confirm}

Une commande qui supprime, remplace ou envoie quelque chose ne le fait pas la première fois. Elle renvoie `ok: false`, le code `CONFIRM_REQUIRED` et un jeton à usage unique dans `confirm`, avec la question dans l'indice (par exemple dans `files.py`, `archive.py`, `box.py`, `ai.py`). La commande ne s'exécute que lorsqu'elle est rappelée avec `--confirm <jeton>`. Dans le chat, c'est lui qui ajoute `--confirm` après que la personne a dit oui ; une commande écrite par le modèle qui porte déjà `--confirm` ou `--elevated` est refusée avec `USAGE` (dans `osyr-chat` ; voir [[guards]]).

## L'aide pour le modèle : help_for et validate {#help}

Les instructions fixes de l'assistant nomment les commandes mais ne peuvent pas contenir chaque option de chaque commande. Donc le chat demande de l'aide à `cli.py` seulement quand c'est nécessaire :

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#validate}} dit si une commande existe et s'analyse, et renvoie l'erreur sinon. Le chat l'appelle avant de demander à la personne d'approuver une commande, si bien que personne n'est interrogé sur une commande qui n'existe pas, et le modèle reçoit l'erreur pour se corriger. Pour une application Falken, elle accepte la commande : l'application vérifie ses propres arguments.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_request}} dit si les mots sont une demande d'aide (`screen record --help`). Elle ne compte que lorsque chaque mot avant `--help` est le nom d'une commande : dans `box run du -h x`, le `-h` appartient à `du`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_for}} écrit cette aide : une ligne d'usage, les sous-commandes et les options, chacune avec le texte d'aide de l'analyseur, coupé à 1 500 caractères. Elle cache ce que le modèle ne doit pas voir : les options dont le nom correspond à `HIDDEN_OPTION` (`password`, `key`, `secret`, `token`, `insecure`, `yes`, `confirm`, `elevated`) et les étapes que le système exécute tout seul (un texte d'aide commençant par `(at boot)`, `(emergency` ou `(desktop start)`, ou supprimé). La commande propre au mainteneur (`release`, dans `UNLISTED` de `cli.py`) ne figure dans aucune ligne d'usage, liste de choix ni aide, pour personne : on ne l'atteint qu'en la tapant. La complétion du shell la propose toujours.

Le chat utilise ces trois fonctions dans `osyr-chat` (les appels `osyr_cli`, voir [[assistant]]) ; le nom de l'outil dans la trace est construit par `command_words`, qui ne garde que des noms de sous-commandes, jamais un argument.

## L'aide pour les personnes et pour le modèle : help.md {#doc}

Un seul fichier contient la documentation utilisateur, {{file:board/osyr/rootfs-overlay/usr/share/osyr/help.md}}. C'est du Markdown : chaque section `##` est un sujet. Trois programmes le lisent :

- {{file:board/osyr/rootfs-overlay/usr/bin/osyr-help}} (Super+F1 dans [[glossary#sway|sway]]) l'affiche dans un terminal, en couleur, par `less` ; avec `--plain` il l'affiche en clair.
- La page d'aide du site web en est fabriquée par `scripts/render-web.py`.
- `osyr doc` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/doc.py}}) le parcourt, pour l'assistant et pour la personne.

`osyr doc` sans mots liste les sujets. Avec des mots, `doc` note chaque section (`score`) : les mots qui sont dans le titre comptent trois fois, les mots du corps une fois, et une ligne cachée `<!-- search: ... -->` à la fin d'une section ajoute d'autres mots (d'autres façons de le dire, en espagnol et dans d'autres langues) qui ne sont jamais montrés ; la question entière trouvée comme expression dans ces mots en ajoute deux de plus. Il renvoie les deux meilleures sections, coupées à `MAX_CHARS` = 3000 caractères en tout. Quand rien ne correspond, le code est `DOC_NOT_FOUND` et l'indice dit de le dire et de ne pas inventer d'étapes.

### Les versions : `osyr doc changes` et `osyr version` {#version}

`osyr doc changes [vX.Y.Z]` lit {{file:board/osyr/rootfs-overlay/usr/share/osyr/changes.md}} : une section `##` par version. Le fichier est une copie en texte brut du journal des changements du site web, écrite par {{file:scripts/changes-md.py}}, qui garde les `KEEP` = 6 versions les plus récentes (`tests/doc_cases.py` échoue tant que les deux diffèrent). La première section est la version du **code** installé, parce que le fichier arrive avec une mise à jour du code.

`osyr version` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/version.py}}) affiche la version, le commit et la date de la construction, l'emplacement système (A ou B, [[boot-and-slots]]), le commit de la dernière mise à jour du code et le modèle d'IA. La version qu'il montre est `newest()` de `changes.md`, en se rabattant sur le `build-info` de l'image. `osyr version --sync` (caché de l'aide) est lancé en root à chaque démarrage par `osyr-version-sync.service` : il écrit cette version dans `/etc/osyr/build-info` et `/etc/os-release`, pour que les deux restent justes après une mise à jour du code ou un retour en arrière ([[updates]]).

## Les petites aides que toutes les commandes partagent {#helpers}

| Fichier | Ce qu'il fournit |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/yesno.py}} | `yes()`, `no()` et `always()` : une réponse tapée à une question dans les sept langues (`y`, `sí`, `oui`, `ja`, `sì`, `sim`...). Une réponse vide est la valeur par défaut de la question. Écrit après que « oui » et « ja » ont été pris pour un non. `typed()` pose la question d'une commande à la place de `input()` : seules les touches pressées après la question comptent, et un texte collé attend Entrée. Quand des touches continuent d'arriver, la réponse est `stuck` (vide, ou « n » là où le défaut est oui) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/term.py#read_password}} | lit un mot de passe en montrant un `*` par caractère ; Retour arrière et Ctrl+U fonctionnent. Ce qui a été tapé ou collé avant l'invite est retiré, et, si les touches ne s'arrêtent pas, on attend le silence (v0.76.0), si bien qu'un seul collage ne peut pas répondre à un mot de passe et à sa répétition |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}} | donne au processus son propre nom dans `ps`, `pgrep` et `top`, pour que `pkill python3` ne termine jamais l'assistant ni les services d'OSYR |

`procname.own` écrit le nom court du noyau (`/proc/self/comm`, 15 octets) puis la ligne de commande dans la propre mémoire du processus (`/proc/self/mem`), sans aucun paquet supplémentaire. S'il n'y arrive pas, il laisse le nom tel quel : il ne peut jamais empêcher un programme de démarrer.

## La complétion par Tab {#completion}

Dans un terminal, Tab complète les commandes `osyr`. Les mots viennent de l'analyseur propre de la commande : {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/completion.py}} parcourt `build_parser()` et donne, pour chaque niveau, ses sous-commandes et options, et des noms de fichiers seulement là où un argument prend un fichier (d'après son nom : `file`, `path`, `folder`...). Les options qui portent un secret ou sautent une question, et les étapes lancées au démarrage, sont laissées de côté, comme dans l'aide de l'assistant (`cli.HIDDEN_OPTION`). Les mots sont **statiques** : rien n'est lu dans le coffre, les fichiers ou le système quand on presse Tab, si bien que c'est instantané et ne peut pas trahir un secret.

{{file:scripts/gen-osyr-completion.py}} écrit le résultat sous la forme d'un script bash autonome, {{file:board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash}} (l'image a la complétion intégrée de bash mais pas le paquet bash-completion), et `--check` échoue quand le fichier livré n'est pas ce que donne l'analyseur maintenant. Le `.bashrc` de la personne le charge ([[install-and-first-start]]). `tests/completion_cases.py` exécute de vraies complétions dans bash.

## Ce que cela donne et ne donne pas {#limits}

- Le contrat est le même pour toutes les commandes, mais chaque commande remplit `data` comme elle en a besoin ; la page [[commands]] du guide liste les commandes, pas les champs.
- L'aide pour le modèle (`help_for`) est une commodité, pas une mesure de sécurité : ce que le modèle peut exécuter est décidé par les garde-fous ([[guards]]).
- `osyr doc` trouve les sections par des mots communs, pas par le sens, donc un sujet a besoin des mots que les gens emploient (c'est à cela que servent les lignes cachées `search:`).
