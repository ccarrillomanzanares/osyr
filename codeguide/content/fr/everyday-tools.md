---
id: everyday-tools
title: Les outils du quotidien : fichiers, sauvegardes, appareils et routines
short: Outils du quotidien
summary: Le reste de la commande osyr : fichiers et recherche de documents, sauvegardes, coffre de mots de passe, archives et formulaires PDF, réseau et Bluetooth, disques, impression, numérisation, caméra, réunions, routines, planifications, rappels, le point du matin et la traduction.
commit: 1a440695
---

## Pourquoi cette pièce existe {#why}

La commande `osyr` ([[osyr-cli]]) a un **espace** pour chaque chose que fait une personne. La plupart des espaces ont leur propre chapitre ; celui-ci couvre le reste, regroupé par famille. Ils partagent quelques règles, et les connaître rend chaque famille
rapide à lire :

- **Lire est gratuit, changer demande.** Une commande qui ne fait que lire répond tout de suite. Une commande qui dépense quelque chose
  (papier et encre, un enregistrement, un téléchargement) ou change quelque chose d'important répond `CONFIRM_REQUIRED` avec un jeton à usage unique
  qui représente exactement ce qui va se passer ; la conversation répète la commande avec `--confirm TOKEN` seulement après le oui de la
  personne. [[guards]] et [[assistant]] expliquent l'autre côté.
- **L'assistant ne voit jamais un secret.** Les mots de passe, les clés de sauvegarde et les [[glossary#recovery-phrase|phrases de récupération]] sont tapés par la personne dans son
  propre terminal. Les commandes lancées par l'assistant n'ont pas de terminal, donc de telles commandes répondent `USER_ONLY`.
- **Les traces sont des nombres, jamais des contenus.** Chaque commande écrit une ligne dans `tools.log` avec ses mots et son code de résultat,
  et parfois des nombres (pages, fichiers, caractères). Jamais un nom de fichier, un mot recherché ou un passage ([[diagnostics]]).
- **Le local d'abord.** La recherche, la traduction, les notes d'une réunion et la numérisation s'exécutent toutes sur l'ordinateur. Quand quelque chose
  doit être téléchargé (un modèle de traduction), un oui vient d'abord.

Les sections ci-dessous suivent l'ordre du tableau.

| Famille | Commandes | Fichier principal |
| --- | --- | --- |
| Fichiers et recherche de documents | `osyr files ...` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}} |
| Sauvegardes | `osyr backup` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} |
| Coffre de mots de passe | `osyr passwords` | {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}} |
| Archives et formulaires PDF | `osyr files archive`, `osyr pdf` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} |
| Réseau et Bluetooth | `osyr net`, `osyr bt` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} |
| Disques | `osyr disk` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} |
| Impression, numérisation, caméra | `osyr print`, `osyr scan`, `osyr camera` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}} |
| Réunions | `osyr meeting` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} |
| Travail à heure fixe | `osyr routine`, `osyr schedule`, `osyr remind`, `osyr brief` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}} et d'autres |
| Traduction | `osyr translate` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} |

## Fichiers et recherche de documents {#files}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}} est l'outil de fichiers ordinaire : `osyr files find WORDS [--in FOLDER] [--content]`, `list`, `read [--from N]`
et `undo`. Il est en **lecture seule**. Il travaille dans le dossier personnel, sur les disques montés, dans `/tmp` et dans `/usr/share/osyr`
(`ALLOWED`), et il ne lit jamais les lieux cachés listés dans `zones.py` (clés, mots de passe, état propre d'OSYR), même
si on le lui demande. Un fichier qui commence comme une clé privée est aussi refusé, où qu'il soit. Une lecture renvoie environ `CHUNK` (3 000) caractères à la fois pour qu'un petit modèle puisse la traiter, et lit les PDF
avec `pdftotext`. Avec un fournisseur de modèle distant, la conversation demande avant d'envoyer le contenu d'un fichier à l'extérieur. `files undo`
remet la version précédente du dernier fichier que l'assistant a modifié (le code qui fait ces changements, `edits.py`,
est dans [[guards]]).

`osyr files search WORDS` trouve des documents par **ce qu'ils disent**, pas seulement par leur nom : « le PDF de l'assurance de cet été ».
C'est {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}}, entièrement local. Un seul fichier contient l'index, `~/.local/share/osyr/docsearch.db` (mode 0600,
dans le dossier propre d'OSYR, que l'assistant ne lit jamais et que la boîte ne montre jamais, [[the-box]]). Il combine deux
recherches :

- **les mots** : SQLite FTS5 (un index plein texte), avec les accents ramenés à la lettre de base, si bien que `factura electrica` trouve `Factura eléctrica` ;
- **le sens** : un petit modèle multilingue de [[glossary#embedding|plongement]] (`granite-embedding-107m-multilingual`, `DIM` = 384 nombres par
  passage), servi par le propre `llama-server` de l'image. Un **plongement** est une liste de nombres qui place un texte selon son
  sens, si bien que des textes semblables sont proches.

Les deux listes de résultats sont fusionnées par rang (**fusion des rangs réciproques**, `RRF_K`), avec un coup de pouce pour un fichier dont la date correspond
à un mois, une saison ou une année de la question, ou dont le genre (PDF, tableur) est nommé par la question. Un passage doit atteindre
`SEMANTIC_MIN` (0,55) pour compter comme « à propos » de la question.

Ce qui est indexé : Documents, Downloads, Desktop et Notes, plus les dossiers ajoutés avec `osyr files index add` et strictement
à l'intérieur du dossier personnel. Jamais un dossier caché, un lien, ni un fichier dont le nom dit qu'il contient des clés ou des mots de passe
(`SECRET_NAME`). Le texte vient des PDF, des fichiers ODF, des fichiers Office et du texte simple, chacun lu dans un **processus enfant aux limites
strictes** de processeur, de temps et de mémoire (`extract_isolated`, `EXTRACT_CPU`, `EXTRACT_WALL`, `EXTRACT_MEM`), parce que
un fichier est une entrée non fiable. Les images sont ignorées : l'image système n'a pas de programme de reconnaissance de texte (OCR).

L'indexation est un travail de fond. {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.timer}} démarre
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.service}} cinq minutes après le début de la session, puis 15 minutes après
la fin de chaque exécution. Le service lance `osyr files index run --background` à la plus basse priorité de processeur et de disque (`Nice=19`,
ordonnancement au ralenti, `MemoryMax=400M`). L'exécution est polie : elle s'arrête sur batterie, sous forte charge, pendant que le modèle de l'assistant
écrit, dans les `CHAT_QUIET` (120 s) qui suivent la dernière ligne de la conversation, pendant un appel ou un enregistrement, et après `RUN_BUDGET` (20
minutes). L'exécution suivante reprend là où elle s'était arrêtée, et les fichiers inchangés (selon la taille et l'heure) ne sont pas relus. Autres
sous-commandes : `index status|pause|resume|rebuild|forget|folders|add|remove`.

## Les sauvegardes {#backup}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} fait des copies **chiffrées et incrémentales** de tout le dossier personnel sur une clé USB ou un disque externe (ou un
dossier). Commandes : `now`, `list`, `files`, `status`, `verify`, `restore`, `forget`, `schedule`, `key show|enter`.

- Tout est scellé avec AES-256-GCM sous des clés dérivées d'un secret de 256 bits, qui est la **phrase de récupération**.
  L'en-tête dit qu'il est uniquement symétrique. La phrase est affichée et saisie par la personne dans un terminal (`key show`,
  `key enter`) ; la saisir sur une nouvelle installation permet à cet ordinateur de lire l'ancien disque. Sans terminal, les deux répondent `USER_ONLY`.
- Les fichiers sont coupés en morceaux (`PIECE`, 4 Mo) et les morceaux sont écrits dans des paquets (`PACK`, environ 32 Mo). Un instantané est
  nommé par la date et l'heure et par une courte étiquette hexadécimale (`SNAP_RE`). La première sauvegarde fabrique la clé.
- `NEVER` liste ce qui est laissé de côté : `.cache`, la corbeille, le stockage de la boîte (`.local/share/containers`), les clés et l'état
  propres à la sauvegarde, les données de synchronisation, l'index de recherche et le relevé des fenêtres de la dernière session (`osyr ui restore`, [[desktop]]). Les fichiers de modèles (`MODEL_EXT`) sont aussi ignorés.
- `now`, `verify` et `restore` s'exécutent **en arrière-plan** et finissent par une notification, sauf avec `--wait`.
- `restore` demande d'abord et **ne supprime rien** : il ramène des fichiers dans le dossier personnel (ou dans un autre dossier avec `--to`). Un
  fichier qui diffère de celui de la sauvegarde est d'abord mis de côté dans `~/.local/share/osyr/backup-aside` (`ASIDE`), pas perdu.
- `schedule DISK --at HH:MM` fait répéter la sauvegarde grâce à `osyr schedule` (ci-dessous), et demande d'abord.

## Le coffre de mots de passe {#passwords}

Le coffre ({{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}}) est construit autour d'une promesse : **l'assistant ne voit jamais un mot de passe**. Les pièces :

| Fichier | Rôle |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/cli.py}} | la commande `osyr passwords` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/vault.py}} | le fichier du coffre : `~/.local/share/osyr/passwords/vault.age`, mode 0600, du JSON à l'intérieur |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/agefile.py}} | le format de fichier : **age** v1, un seul destinataire par phrase secrète (scrypt) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/ossl.py}} | les primitives de chiffrement de la libcrypto d'OpenSSL par `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/daemon.py}} | le processus propre du coffre tant qu'il est déverrouillé |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/prompt.py}} | la petite fenêtre où la personne confirme un remplissage automatique avec une touche |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/sendask.py}} | après un remplissage, la question du chat « envoyer ce que le navigateur a répondu au modèle distant ? », dans cette même fenêtre |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/secure.py}} | saisie réservée au terminal, mémoire qui ne peut pas être copiée sur disque |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/kdbx.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/importcsv.py}} | import et export (KeePass `.kdbx`, CSV du navigateur) ; une mauvaise entrée n'arrête jamais un import : une entrée sans titre ni adresse est nommée « no name 1 », « no name 2 »..., et le résultat compte chaque sorte (`import_text` dans `cli.py`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/onscreen.py}} | dit aux outils de capture d'écran si un mot de passe peut être à l'écran en ce moment |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/pkcs12.py}} | lit le fichier `.p12` / `.pfx` d'un certificat personnel (OpenSSL par `ctypes`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/certhelper.py}} | l'assistant de certificat du navigateur, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-cert}} |

Le coffre est un fichier **age** ordinaire : sur n'importe quel ordinateur, `age -d vault.age` avec le mot de passe principal l'ouvre, donc la
personne n'est jamais enfermée dans OSYR. `osyr passwords unlock` (tapé dans un terminal) l'ouvre et démarre
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault}}, qui ne garde en mémoire que la clé de 16 octets du fichier et rien d'autre ; chaque requête
relit le fichier. Il se verrouille tout seul après `LOCK_MINUTES` (10) sans usage, quand l'écran se verrouille, ou quand on le lui dit.
Sa mémoire est marquée non copiable et verrouillée en RAM (`harden`). Il écoute sur une prise dans un dossier privé de la
session et ne répond qu'aux programmes du même utilisateur (`SO_PEERCRED`).

Quelles commandes l'assistant peut-il lancer ? `list` (sites et noms d'utilisateur, jamais un mot de passe), `generate`, `fill`, `lock`,
`status` et `delete` (avec demande). Tout ce qui montre ou prend un mot de passe (`show`, `copy`, `add`, `export`) a besoin du
terminal où la personne a tapé, donc il est refusé à l'assistant avec `USER_ONLY`. `export` regarde l'endroit avant de demander le mot de passe maître (`writable_place`) : un dossier qui n'existe pas, où l'on ne peut pas écrire ou qui est sur un disque en lecture seule répond `CANNOT_WRITE` avec la raison et une suggestion (`cannot_write`) ; le fichier est ensuite écrit en entier sous un nom temporaire et mis en place sans écraser (`write_new_file` ; v0.72.0 : voir « Où un export est écrit » plus bas). `copy` met le mot de passe dans le
presse-papiers pendant `COPY_SECONDS` (30), marqué comme mot de passe, si bien que l'historique du presse-papiers l'ignore.

### Où un export est écrit {#export-place}

*Nouveau dans la v0.72.0.* Une personne exporte souvent vers une clé USB, et les clés FAT et exFAT n'ont pas de liens physiques, dont a besoin la première façon de mettre le fichier en place. `write_new_file` écrit les données sous un nom temporaire caché dans le même dossier (`.NOM.PID.ALEA.tmp`, mode 0600), puis essaie trois façons, sans jamais écraser un fichier existant :

1. un lien physique vers le nom final (`os.link`), puis le nom temporaire est retiré ;
2. là où il n'y a pas de liens physiques (`NO_LINKS` : FAT, exFAT), `rename_noreplace`, l'appel système `renameat2` avec `RENAME_NOREPLACE` : le renommage échoue si le nom est apparu entre-temps ;
3. là où le système ou le système de fichiers ne le fait pas non plus, `copy_exclusive` : le fichier n'est créé que s'il n'existe pas (`O_CREAT|O_EXCL|O_NOFOLLOW`), écrit, et retiré de nouveau si l'écriture échoue.

Un export interrompu en cours de route peut laisser son fichier temporaire, qui peut contenir tous les mots de passe en clair ; `clear_stale_temps` passe donc d'abord dans ce dossier : il ne retire que les noms qui correspondent à `TEMP_NAME`, qui sont des fichiers ordinaires de cette personne et dont le processus a disparu, et ne suit jamais un lien. Si le fichier est en place mais que son nom temporaire ne peut pas être retiré, ce n'est pas un échec. Si un export échoue et que le fichier temporaire ne peut pas être retiré, `cannot_write` ajoute qu'un fichier caché peut rester dans le dossier. Le fichier n'est lisible que par la personne (0600), mais un disque FAT, exFAT ou NTFS ne garde pas de propriétaire par fichier : quiconque tient la clé peut le lire (l'aide le dit et conseille l'export kdbx ou age pour une clé).

Le **remplissage automatique** relie cela au navigateur ([[falken-apps]]). `osyr passwords fill` demande au coffre de remplir un formulaire de connexion.
Le coffre demande le formulaire à l'extension web de la page, puis ouvre sa propre fenêtre
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-prompt}}) qui montre le site et les noms d'utilisateur, chacun avec une lettre au hasard. Seule la
personne qui appuie sur une lettre remplit ; le mot de passe va directement à l'extension, et seulement sur une page dont l'origine est
exactement celle de l'entrée et seulement dans le cadre principal. `onscreen.py` fait ensuite refuser les outils de capture d'écran tant qu'une page remplie
peut encore montrer le mot de passe. Tout remplissage (le Super+P de la personne, `osyr passwords fill` et le remplissage automatique de l'assistant) passe d'abord par `browser_in_front` dans `daemon.py`, qui décide du navigateur : le navigateur Falken, ou l'autre navigateur (Firefox) seulement tant que la personne y a laissé travailler l'assistant, que le lien nomme Firefox comme le navigateur regardé en dernier, et que la fenêtre au premier plan est bien ce Firefox. Chaque fois qu'on ne peut pas le savoir, il refuse avec `OTHER_BROWSER` et des mots pour le cas (réglage désactivé, Firefox pas encore connecté, fenêtre privée ou pas de page, incertain), si bien qu'un mot de passe ne peut jamais être rempli dans une page que la personne ne regarde pas ([[falken-apps#firefox]]). Une fenêtre de Firefox au premier plan ne laisse jamais un remplissage aller au navigateur Falken. Dans Firefox, le coffre ne remplit que le document de premier niveau de l'onglet actif, seulement une entrée de l'origine exacte de cet onglet, et l'origine est revérifiée par l'extension et par le script de la page ; quand on ne peut pas connaître le résultat, la personne est prévenue que la page a peut-être été remplie (`MAYBE_FILLED`), et une page qui jette une valeur qu'elle n'a pas vu taper est distinguée (`NOT_KEPT`). Après un remplissage dans Firefox, `onscreen.py` ne refuse les captures d'écran que tant qu'un onglet Firefox affiché est sur un site rempli (`filled-fx`). Chaque refus de la touche de la personne montre une notification avec la raison (`fill_notice` dans `passwords/cli.py`) ; son propre non ne montre rien.

*Nouveau dans la v0.72.0.* Trois choses changent dans le remplissage pour l'autre navigateur.
Première : quand la fenêtre propre du coffre est au premier plan (Super+P avec le coffre verrouillé : le mot de passe maître y est tapé et le remplissage suit), `front_for_fill` dans `daemon.py` prend la fenêtre où sway avait le focus juste avant, que trouve `focus_order` ; les fenêtres propres du coffre sont celles qui ont l'identifiant d'application `VAULT_APP_ID` (`falken-passwords`). Toute autre fenêtre au premier plan est prise telle quelle. Deuxième : quand il n'y a pas de lien mais qu'une fenêtre Firefox est ouverte sans être celle du premier plan, le refus est `OTHER_BROWSER` (pas sûr), jamais « le navigateur n'est pas ouvert », qui envoyait la personne dans la mauvaise direction (`firefox_window_open`). Troisième : chaque `Refused` porte un mot court `at` qui dit quelle vérification a refusé ; `note` l'écrit dans `passwords.log` à côté du code, si bien qu'on distingue deux refus ayant le même code (toujours des mots fixes seulement). Du côté du navigateur, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} consigne un lien qui se ferme aussitôt sans un mot comme un seul `unlinked` avec la raison `refused` (l'interrupteur de la personne est éteint), puis se tait jusqu'à ce qu'un lien garde l'hôte, au lieu d'écrire `linked` et `unlinked` toutes les deux secondes. Une revue ultérieure a ajouté trois règles (aussi v0.72.0). La fenêtre sous celle du coffre n'est prise que si elle est sur le bureau de travail propre à la fenêtre du coffre (`workspace_of` : une fenêtre qui n'est pas affichée n'est jamais la bonne) et seulement si la fenêtre du coffre est vraiment celle du coffre (`vault_window_ours`) : n'importe quel programme peut réclamer l'identifiant d'application, donc son processus doit être celui de ce coffre ou un qu'il a ouvert lui-même (`PROMPTS`). Quand le programme au bout du lien côté navigateur n'est pas celui d'OSYR (`link_ok` dit non), le refus est `LINK_NOT_OURS`, un refus de sécurité qui n'est jamais « le navigateur n'est pas ouvert » ni « appuyez de nouveau sur la touche » : le coffre ne lui envoie rien, et `fill_notice` dit à la personne de redémarrer l'ordinateur et de le signaler si cela revient (`browser_in_front` le laisse passer quelle que soit la fenêtre au premier plan).

Le coffre ne remplit Firefox que tant que l'usage de Firefox par l'assistant (`browser.engine.firefox`) est activé : il n'y a pas de second interrupteur. La personne en est donc avertie, dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} : `remind_at_launch` affiche `VAULT_REMINDER` une fois comme notification de bureau la première fois que l'autre navigateur s'ouvre alors qu'un coffre existe et que l'interrupteur est éteint (un fichier marqueur s'en souvient), et `vault_made` l'affiche quand un coffre est créé ou importé alors que l'autre navigateur est installé. `osyr passwords status` ajoute la même ligne tant que l'autre navigateur est installé et que l'interrupteur est éteint (`firefox_line` ; `firefox_switch_off` dans les données). Nouveau dans la v0.72.0 : la notification ne vient qu'une fois, selon ce qui arrive en premier : `show_vault_reminder` ne fait rien quand `reminded` dit qu'elle a déjà été montrée, et il écrit le marqueur (`~/.local/state/osyr/vault-firefox-reminded`) avant de montrer quoi que ce soit. Si le marqueur ne peut pas être écrit (disque plein ou en lecture seule), un drapeau dans `$XDG_RUNTIME_DIR` la limite à une fois par session ; sans l'un ni l'autre elle n'est pas montrée, donc elle ne revient jamais à chaque démarrage. `status` regarde d'abord l'interrupteur, puis seulement, à bas coût, si le navigateur est là (`vault_reminder_line`, `looks_installed`), car une vérification complète des fichiers du navigateur est trop lente pour chaque status.

**Après un remplissage**, une page pourrait réécrire le mot de passe sous une forme que le navigateur ne peut pas
cacher : un modèle distant ne reçoit donc ce que répond le navigateur qu'après le oui de la personne
([[when-you-ask#wrong]]). `sendask.py` le demande dans le même genre de fenêtre que le coffre, par `daemon.ask_person`
(`{"action": "send"}`) : sur l'espace de travail affiché, pas dans le terminal du chat, que le navigateur vient de
couvrir. `show_send` de `prompt.py` nomme le site et le fournisseur ; une lettre au hasard veut dire « oui, cette
fois », une autre « oui pour ce site jusqu'au verrouillage du coffre », Échap veut dire non. `wait_alone` ne prend une
lettre qu'une fois que la fenêtre a le focus (`sway_focused`, ou le signal de focus du terminal) et que `ARM` (2 s) se
sont écoulées sans aucune touche, et seulement pressée seule (`ALONE`, 0,6 s) : une phrase tapée pour le chat ne
répond rien et fait recommencer l'attente. Fermée ou sans réponse (`PROMPT_WAIT`, 60 s), c'est une absence de réponse,
qui ne dit rien au modèle. `marker_hold` garde `prompt.up` tant qu'une fenêtre de ce genre est ouverte. `vault_id` est
le processus du coffre ouvert (son pid et son heure de démarrage tant qu'il tient le verrou de `vault.pid`) : le chat
garde avec lui un « oui pour ce site », qui prend donc fin quand le coffre se verrouille et que ce processus s'arrête.
Les fenêtres du coffre demandent au terminal de marquer les collages, et un collage marqué ne compte jamais comme la touche.

**Certificats personnels.** Certains sites (surtout des administrations publiques) identifient une personne par un certificat pendant la poignée de main TLS, au lieu d'un mot de passe. Le coffre les garde aussi, dans une liste `certificates` à côté des mots de passe, dans le même fichier chiffré, et le navigateur n'en demande un que par la fenêtre du coffre :

1. `osyr passwords certificate import FILE` (celui de la personne : `USER_ONLY` pour l'assistant, comme toute commande de mots de passe, qu'il ne peut pas lancer) lit le fichier avec `pkcs12.py`. Le mot de passe du fichier est tapé dans le terminal (`secure.read_secret`) et jamais gardé : ce qui est gardé, c'est le certificat, les autorités qui l'ont délivré (dans l'ordre) et la clé en PEM PKCS#8 non chiffré, à l'intérieur du fichier age. Un certificat expiré, un mauvais mot de passe ou un fichier sans sa clé est refusé en mots simples. Les anciens exports de Windows (RC2-40) demandent le fournisseur `legacy` d'OpenSSL, que `pkcs12.py` charge. `vault.py` garde un marqueur vide, `certificates.on`, à côté du coffre tant qu'il en contient un, pour que le navigateur sache s'il doit demander quoi que ce soit quand le coffre est verrouillé.
2. Quand un site demande un certificat, le moteur de l'onglet (cog, avec le correctif d'OSYR ; voir [[falken-apps]]) lance `osyr-vault-cert` et écrit l'hôte, le port et la page sur son entrée standard. `certhelper.py` répond `NONE` aussitôt quand le coffre ne contient aucun certificat ou que l'hôte dépasse 100 lettres. Ensuite il vérifie lui-même le serveur par une connexion TLS à lui (`probe_server`, au mieux, 8 secondes au plus, sautée derrière un proxy) : en TLS 1.3 le moteur est interrogé avant d'avoir vérifié le serveur, si bien qu'un serveur auquel le système ne fait pas confiance reçoit `NONE` sans fenêtre. Il ouvre la fenêtre qui demande le mot de passe maître quand le coffre est verrouillé, puis envoie `{"op": "certificate"}` au coffre.
3. `daemon.py` ne répond à cette demande que si le processus qui la fait est le Python du système dont le parent est le moteur d'un des onglets du navigateur (`cert_helper_tab` : son pid et son heure de démarrage dans `tabs.json`, son programme cog). Il dit alors `{"asking": true}`, et l'assistant se rend non extractible (not dumpable) avant que quoi que ce soit de secret n'arrive. Il demande à la personne dans sa fenêtre (`show_certificate` de `prompt.py` : le site qui demande, puis le site de la page s'il est autre, avec un avertissement, chaque nom en entier ; une lettre au hasard par certificat ; Échap n'envoie rien ; les certificats expirés sont montrés mais pas proposés ; un verrouillage du coffre met fin à la question). Après une lettre, et seulement alors, il répond le PEM, que l'assistant écrit au moteur avec le chemin du socket du coffre : le moteur ne garde le oui que tant que ce socket est le même. `passwords.log` ne reçoit que des mots fixes.

**Enregistré pour une autre adresse.** Un remplissage exige exactement l'origine de la page. Quand il n'y a aucune
entrée, le refus `NO_ENTRY_FOR_SITE` dit maintenant aussi si des entrées sont enregistrées pour une adresse proche
(*nouveau dans la v0.73.0*). `near_sites` dans `vault.py` cherche les entrées du même domaine enregistré
(`registrable`, une règle approximative sans liste de suffixes publics). Il ne nomme que celles du même hôte, avec ou
sans `www.` devant (un autre schéma ou un autre port) ; les entrées d'autres hôtes de ce domaine sont seulement
comptées, parce que `victim.github.io` et `evil.github.io` se ressemblent et que nommer l'une sur la page de l'autre
pousserait la personne à y taper un mot de passe enregistré. Le démon ne met les noms dans la réponse que si l'appelant
les demande (`"names": true`), et `fill` dans `cli.py` ne les demande que pour la personne : sa touche (Super+P, la
notification) ou un terminal à elle, jamais quand c'est le chat qui le lance (`OSYR_CHAT_SESSION`). `near_words`
affiche alors les noms (nettoyés par `clean_site` : seulement les caractères d'une adresse, 80 au plus) avec l'adresse
de la page elle-même et l'avertissement « si l'adresse paraît bizarre, ne tapez pas votre mot de passe » ; l'assistant
ne reçoit que leur nombre, avec le conseil de regarder `osyr passwords list` dans un terminal. Il ne conseille jamais
d'ajouter le mot de passe pour la page affichée : une adresse qui ressemble à une autre, c'est justement le
hameçonnage.

`list` et `status`, les deux réponses du coffre que l'assistant peut lire, ne changent pas : elles comptent et listent seulement les mots de passe.

## Archives et formulaires PDF {#archive-pdf}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}} est `osyr files archive list|test|extract|create`, pour zip, tar (gz, xz, zst, bz2), 7z et rar
(un rar ne peut pas être créé). Une archive est une entrée non fiable, et l'en-tête du fichier liste ce dont il se protège :

- Tout est **vérifié avant d'écrire un seul octet** : pas de chemin absolu ni de `..`, des liens qui restent à l'intérieur, pas de fichiers de
  périphérique, de tubes nommés ni de bits [[glossary#setuid|setuid]], au plus `MAX_ENTRIES` (50 000) entrées et une limite de taille (`RATIO`, 10 fois l'archive,
  au moins `FLOOR`, et en laissant toujours `MARGIN` d'espace libre).
- Elle extrait dans un **nouveau dossier** à côté de l'archive, d'abord dans un dossier de travail caché, et le met en place
  seulement après une seconde vérification. Elle n'écrit jamais par-dessus un fichier existant sans un oui.
- Zip et tar utilisent les lecteurs propres de Python ; 7z et rar utilisent `bsdtar` (libarchive), qui ne peut pas ouvrir les archives chiffrées.
  Un mot de passe est tapé par la personne ; il n'est jamais un argument ni dans un résultat. Le Python de l'image a les modules `lzma`, `bz2` et `zstd` pour les tar compressés (activés dans le defconfig ; avant la v0.64.0 il n'en avait aucun, et chaque `.tar.xz`, `.tar.bz2` et `.tar.zst` était déclaré endommagé).
- Le `tarfile` de Python se fie aux tailles et aux nombres écrits dans les en-têtes d'une archive. `GuardedInfo`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py#GuardedInfo}}) met des limites à ses lecteurs d'en-têtes : un nom long
  ou un en-tête pax de plus de `HEADER_READ_MAX` (2 Mo), plus de `HEADER_CHAIN_MAX` (4) en-têtes ou `HEADER_BYTES_MAX`
  (4 Mo) devant un fichier, un en-tête pax de plus de `PAX_RECORDS_MAX` enregistrements ou un fichier creux en plus de
  `SPARSE_MAX` morceaux sont refusés comme absurdes. Un `.tar.zst` compressé avec une fenêtre de plus de `ZSTD_WINDOW_MB` (128) est refusé aussi.
- `list`, `test` et `extract` lisent dans un **processus enfant** (`in_child`) : un fork du même programme, avec les
  mêmes droits, dont la mémoire est limitée à `AS_LIMIT` (1 Gio) et le temps CPU à `CPU_LIMIT` (600 s pour `list`,
  3 600 s pour les autres) ; `bsdtar` hérite des limites. La réponse revient en JSON par un tube. Un enfant qui
  épuise ses ressources ou meurt répond `ARCHIVE_UNREADABLE` (« trop grande pour être lue sans risque »), et le parent
  supprime son dossier de travail caché.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} est `osyr pdf form fields` (les cases d'un formulaire : numéro, étiquette, genre, options) et
`osyr pdf form fill FILE --values JSON`. Il remplit de vraies cases **AcroForm** (texte, cases à cocher, boutons radio, listes)
avec `qpdf`, qui est dans l'image avec le système d'impression. Un formulaire à plat ou seulement XFA ne peut pas être rempli, et la
commande le dit. Une signature n'est jamais remplie et rien n'est jamais signé ni envoyé. L'original reste intact : le
résultat est fabriqué dans un dossier privé, relu et comparé à ce qui était demandé, puis copié dans
`<name>-filled.pdf` (le suffixe est traduit, `SUFFIX`), avec les scripts et les actions retirés. `fill` demande d'abord.

Un seul examen d'un PDF décide s'il s'agit d'un formulaire (`pdf_is_form`) : un balayage des octets des 8 premiers Mo et, pour des objets empaquetés ou un fichier plus gros, `qpdf` sous limite de temps. Une requête qui examine plusieurs fichiers (`osyr files find` signale les formulaires parmi ses trois premiers résultats) partage un seul budget de 20 secondes, si bien qu'un `qpdf` lent ne peut pas épuiser les 30 secondes d'une requête.

## Réseau et Bluetooth {#net-bt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}} est `osyr net status|firewall|wifi scan|wifi connect|wifi disconnect`. Le wifi est géré par **iwd** : l'état
est lu par D-Bus avec `busctl` (JSON, aucune analyse de texte). La connexion utilise `iwctl`, piloté de sorte que le mot de passe
n'apparaisse jamais dans la liste des processus. `--password` existe, mais son aide dit qu'un autre programme peut le voir ; les meilleures façons sont de
le laisser demander, ou `--password-stdin`. Le pare-feu est [[glossary#nftables|nftables]] ; `net firewall` ne fait que le **lire**, par une seule commande
`sudo` sans mot de passe. Les fichiers qui mettent cela en place :

- {{file:board/osyr/rootfs-overlay/etc/iwd/main.conf}} : iwd ne fait que s'associer (`EnableNetworkConfiguration=false`) ; `AddressRandomization=network`
  donne une adresse matérielle différente sur chaque réseau mais la même à chaque fois sur un même réseau ; l'attente
  entre les recherches de fond grandit jusqu'à 30 s au plus (`MaximumPeriodicScanInterval`).
- {{file:board/osyr/rootfs-overlay/etc/systemd/network/20-wired.network|les deux fichiers .network}} et `25-wireless.network` : DHCP, avec le filaire
  préféré (métrique de route 100 contre 600).
- {{file:board/osyr/rootfs-overlay/etc/systemd/resolved.conf.d/10-osyr.conf}} : LLMNR, DNS multicast et DNSSEC éteints.

### Le chercheur de wifi {#wififind}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wififind.py}} est un petit service, `osyr-wififind.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-wififind.service|son unité}}, démarré par
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-wififind|un lanceur de trois lignes}}). Il existe parce que, sur un ordinateur à carte Realtek RTL8723BE, iwd a mis 4,5 minutes après un démarrage à trouver un réseau qu'il connaissait, alors que la radio entendait les voisins et qu'un scan de plus l'a trouvé aussitôt ; le journal ne disait pas ce que voyait chaque scan, donc on ne pouvait pas distinguer la carte du routeur. Il fait deux choses, et seulement quand l'ordinateur a un périphérique wifi, qu'iwd connaît un réseau avec connexion automatique, que le wifi est allumé et que la station d'iwd est en `disconnected` :

- **Une trace.** `Service.tick` regarde et écrit une ligne JSON dans le journal sous l'étiquette `osyr-wififind` : les secondes depuis le début de la recherche, l'état de la station, combien de réseaux iwd liste, combien d'entre eux ne sont pas connus et, pour chaque réseau connu, s'il a été vu et avec quel signal. Les réseaux connus sont `known#1`, `known#2`... dans l'ordre de leurs noms : **aucun nom de réseau n'est enregistré**. L'API D-Bus d'iwd ne donne ni canal ni fréquence ; tant qu'un réseau connu manque, chaque ligne porte donc aussi un objet `radio` que `Radio.probe` demande au noyau et à BlueZ (trois lectures d'`iw`, rfkill depuis sysfs et l'état de BlueZ ; seulement des comptes et des nombres, jamais un nom ni une adresse) : les réseaux entendus par fréquence, le signal le plus fort et le plus faible, le domaine réglementaire, le sondage des canaux du pilote, si la liste de scan du noyau contient le réseau enregistré et sur quelle fréquence, et l'état du Bluetooth. Cela distingue une radio sourde sur certains canaux d'un point d'accès muet et d'un Bluetooth qui occupe l'antenne partagée. Un problème avec ces questions supplémentaires est tracé une fois (`diag_error`), jamais à chaque regard. `osyr-diag` collecte déjà tout le journal du démarrage, donc les lignes arrivent dans le rapport.
- **Une échelle.** `Ladder.step` décide, sans entrée ni sortie propres, d'après les durées de `LADDER` :

  | Secondes sans le réseau | Ce qu'il fait |
  | --- | --- |
  | 30 et 60 | demande un scan à iwd (`Client.scan` ; « occupé » ne gêne pas) |
  | 90 | éteint et rallume la carte (`Service.reset_card` : `Powered` d'iwd à false, une pause, à true) et scanne |
  | puis toutes les 60 | un scan ; au plus une remise à zéro de la carte de plus toutes les 10 minutes |
  | 900 | il arrête de demander ; il ne fait plus que tracer toutes les 5 minutes. Une nouvelle recherche commence quand iwd se connecte, que le wifi est éteint puis rallumé, qu'iwd redémarre ou que l'ordinateur sort de veille |

Il ne fait rien quand la personne a éteint le wifi (`Powered` à false, ou un blocage rfkill de cette carte : `rfkill_blocked`),
pendant qu'une connexion se fait (`connecting`), sans réseau connu, ou quand iwd a déjà le réseau dans sa liste. Il ne va
jamais non plus contre un choix de la personne : après un `Disconnect` (état `disconnecting` vu dans un regard ou dans la
sortie de gdbus) il ne fait rien du tout, car iwd coupe la connexion automatique de cette station et une carte éteinte
puis rallumée la remettrait ; pendant qu'un `iwctl`, ou un `busctl` d'un autre, parle à iwd (`foreign_wifi_activity`, un
coup d'œil à la liste des processus) il ne scanne ni ne réinitialise, ni pendant 5 minutes après. Avec un câble qui a une
route par défaut (`wired_up`), ou une autre carte wifi connectée, il scanne encore mais ne réinitialise jamais la carte.
Chaque carte wifi a sa propre échelle.

Avant tout appel il demande au bus si iwd a un propriétaire (`NameHasOwner`), donc il ne démarre jamais iwd ; puis il
interroge iwd avec `busctl` (`Client.snapshots`, qui répond par des dictionnaires simples et lève `IwdError` pour tout ce
qui est bizarre) et il est réveillé par `gdbus monitor` (`Monitor.wait`) plutôt que par une minuterie : tant que c'est
connecté il dort jusqu'à ce qu'iwd signale, avec un regard de sécurité toutes les 10 minutes, et une recherche qui ne mène
nulle part (les 15 minutes passées, ou le réseau entendu pendant 2 minutes sans qu'iwd le rejoigne) regarde au plus toutes
les 2 minutes. Une ligne de trace n'est écrite que quand quelque chose change (l'état, une action, un signal qui bouge de
6 dB ou plus), sinon toutes les 10 s, 30 s ou 5 minutes. Toute erreur est attrapée, tracée et suivie d'une pause plus
longue : il ne peut pas boucler en plantant. Il tourne sous son propre compte, `osyr-wififind` (dans {{file:board/osyr/users.txt}}), sans aucun
groupe : la politique D-Bus d'iwd ne laisse parler que root, `wheel` et `netdev`, et `netdev` peut tout appeler, donc {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-wififind.conf|un fichier de politique}}
laisse ce seul compte n'appeler que la liste des objets, `Properties` et `Station.Scan` et `GetOrderedNetworks` ; l'unité
ne lui donne aucune capacité, un système en lecture seule, seulement des sockets Unix et netlink (`AF_NETLINK`, seulement pour les lectures d'`iw`, qui n'ont pas besoin de root) et aucun réseau IP. Il écrit un seul
fichier, `/run/osyr-wififind/state.json`, que `looking_for`, dans `net.py`, lit (par `read_state`, qui ne se fie à rien de
ce qu'il contient, et `describe`) pour que `osyr net status` puisse dire `Looking for "HomeNet": not seen for 270 s (4
other networks heard).` ou, quand le réseau est entendu mais pas rejoint, que le mot de passe enregistré est peut-être
faux.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} est `osyr bt status|on|off|reset|scan|connect|disconnect|remove`, par BlueZ avec `busctl`. `connect` appaire
si besoin, marque l'appareil comme de confiance et se connecte. Un appareil se trouve par son adresse ou son nom ; si deux correspondent, **rien n'est
choisi**. Un appareil jamais appairé auparavant demande un oui qui montre son nom, son adresse et son genre. Un appareil qui dit aussi être
un clavier n'est pas mis en confiance et seul son son se connecte. Un appareil qui n'est pas parmi ceux de BlueZ, ou qui y est mais n'a jamais été appairé, est cherché par une découverte que `connect` lance lui-même et garde active jusqu'à la fin (BlueZ oublie un tel appareil environ 30 s après la fin d'une découverte) ; s'il n'est pas trouvé, il répond `BT_NOT_FOUND` avec ce qu'il faut faire (mode d'appairage). Tapée dans un terminal, la question du premier appairage est posée là même (`connect_here`, avec un oui lu dans n'importe laquelle des sept langues) ; le chat reçoit `CONFIRM_REQUIRED` comme avant. `connect` vérifie ce qu'il affirme : l'appareil est connecté (`is_connected`), et pour un casque ou une enceinte sa sortie son est apparue dans les `SINK_SECONDS` (10) et a été rendue la sortie par défaut (`wait_sink`, `wpctl set-default`) ; sinon `BT_CONNECT_FAILED` ou `BT_NO_SOUND`. Le micro d'un casque n'est pas réglé ici : l'indice qui suit `connect` (`SOUND_GOES`) dit que, si le casque en a un, OSYR écoute avec lui dès la prochaine fois que l'écoute commence, et que `osyr audio mic use computer` garde celui de l'ordinateur. La décision est la règle unique de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} ([[voice#micpick]]) ; `connect`, `disconnect` et `remove` appellent seulement `micpick.forget`, pour que la décision gardée par l'appui pour parler ne soit plus utilisée. Nouveau dans la v0.72.0.

### Un adaptateur qui disparaît après la mise en veille {#bt-recover}

*Nouveau dans la v0.73.0.* Sur certains portables (vu le 22 décembre 2026 avec un Realtek RTL8822CE), la partie
Bluetooth de la carte wifi quitte le bus USB quand l'ordinateur sort de veille et ne revient pas avant un redémarrage.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-bt-recover}} la fait revenir. Il s'exécute en root avec un mot fixe
et rien d'autre ; chaque chemin qu'il écrit est construit à partir de noms fixes, et les valeurs qu'il lit dans ses
relevés sont d'abord vérifiées par des motifs stricts.

- **Avant la veille**, le crochet {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-bt-sleep}}
  (systemd exécute les fichiers de ce dossier autour de chaque mise en veille) lance `osyr-bt-recover pre` : il note
  quels adaptateurs sont là et quel périphérique USB est chacun. Sur un ordinateur connu pour perdre son adaptateur (son
  identifiant USB est dans `BTUSB_UNLOAD_IDS`, ou il a déjà été perdu une fois ici), il décharge d'abord le pilote,
  `btusb`.
- **Après la reprise**, le crochet démarre
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-recover.service}} sans attendre, si bien que la reprise ne
  l'attend jamais. `osyr-bt-recover post` recharge `btusb` s'il avait été déchargé ; si un adaptateur était là avant la
  veille et manque maintenant, `recover` essaie trois étapes dans l'ordre, chacune suivie d'une attente de 5 secondes au
  plus pour l'adaptateur : recharger `btusb` ; éteindre et rallumer ce seul périphérique USB (`authorized`) ; couper et
  rendre le courant de son port USB (`disable`). Il ne touche jamais le contrôleur USB, qui porte aussi le clavier et la
  caméra, et les étapes 2 et 3 n'agissent que si le périphérique sur le port est celui qui a été noté et n'est pas un
  concentrateur (hub). Quand une étape réussit sans que le pilote ait été déchargé avant, l'adaptateur est écrit dans
  `/var/lib/osyr/bt-lost`, et dès lors `btusb` est déchargé avant chaque mise en veille sur cet ordinateur.
- **À chaque démarrage**, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-note.service}} (voulu par
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/10-osyr-bt-note.conf}}, parce qu'une mise à
  jour du code apporte des fichiers, pas les liens que crée `systemctl enable`) lance `osyr-bt-recover note`, qui note
  l'adaptateur présent. Le relevé de l'ordinateur est oublié après `EXPIRE_BOOTS` (5) démarrages sans adaptateur, ou
  quand un autre périphérique se trouve sur son port.

Les relevés sont `/run/osyr/bt-seen` (ce démarrage) et `/var/lib/osyr/bt-adapter` (cet ordinateur), une ligne par
adaptateur avec son port USB, son identifiant, s'il est amovible et s'il peut être « perdu ». Une clé USB Bluetooth
qu'on a retirée n'est pas perdue : elle a été débranchée. `osyr bt` lit ces relevés (`adapter_was_seen`), si bien que,
quand aucun adaptateur n'est là mais qu'on en a vu un qui peut être perdu, il répond `BT_ADAPTER_LOST` avec le conseil
de lancer `osyr bt reset`, au lieu de « cet ordinateur n'a pas de Bluetooth ».

`osyr bt reset` (`reset` dans `bt.py`) fait les mêmes étapes à la main, par l'assistant root
`osyr-settings-root bt-reset` ([[security-hardening]]), que toute personne peut utiliser. Un verrou
(`/run/osyr/bt-recover.lock`) l'empêche de tourner en même temps que la récupération après une reprise (`BT_BUSY`). Si le fichier du verrou ne peut pas être créé, la récupération tourne sans lui et note pourquoi dans le journal (le nom de l'erreur seulement).
Les réponses : `BT_PRESENT` (l'adaptateur est là, rien à faire), `OK` avec l'étape qui a réussi, `BT_NO_ADAPTER`
(aucun n'a jamais été vu, ou celui qu'on a vu était une clé USB qui n'est pas branchée) ou `BT_RESET_FAILED` avec les
étapes essayées et le conseil de redémarrer. Chaque étape est écrite dans le journal avec l'étiquette
`osyr-bt-recover`. Un adaptateur qui n'est pas sur l'USB ne peut pas être récupéré ainsi : seul un redémarrage le fait
revenir.

## Les disques {#disk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} est `osyr disk list` et `eject NAME`. Le travail est fait par
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-automount}}, lancé en root par `osyr-automount@<partition>.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-automount@.service}}) quand la règle udev
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-automount.rules}} voit un système de fichiers de clé USB ou de carte SD. Il monte le disque pour la **personne
à l'écran** (la session active sur seat0) dans `/run/media/<person>/<name>` avec l'utilisateur et le groupe de cette personne ; si
personne n'est connecté, il attend une connexion. `/run/media/<person>` appartient à root, donc la personne ne peut pas y déposer un lien. Il
ne touche jamais le disque depuis lequel le système tourne. Les disques chiffrés ([[glossary#luks|LUKS]]) ne sont pas montés ; une notification le dit. `eject` démonte
par une règle `sudo` sans mot de passe, et l'assistant vérifie que le disque est sous le dossier de l'appelant, si bien que chaque personne
n'éjecte que les siens.

Quand `eject` échoue parce que le disque est utilisé, `holders` cherche dans `/proc` les programmes de l'appelant qui
ont un fichier ou leur dossier sur le disque, et la réponse `DISK_BUSY` les nomme (« still in use by ... », des noms
seulement, jamais leurs arguments) et dit de ne pas encore débrancher ; tout autre échec est `DISK_EJECT_FAILED`, qui
dit aussi de ne pas débrancher. Quand `list` ne trouve aucun disque mais qu'un téléphone ou un appareil photo est
branché par câble dans son mode de transfert de fichiers (`phone_cable` : une interface USB de la classe image, ou une
qui se nomme elle-même MTP, lue dans `/sys`), il ajoute qu'un téléphone n'est pas un disque : OSYR ne peut pas ouvrir
les téléphones de cette façon (MTP n'est pas pris en charge), et la voie est `osyr share` par le wifi
([[sync-and-sharing]]) ou une clé USB.

**Disques que Windows a laissés sales** (nouveau dans la v0.72.0). Un volume que Windows n'a pas fermé proprement (démarrage rapide, hibernation, retiré sans éjection) est refusé en écriture par le noyau. Quand le premier `mount` échoue, `add` dans `osyr-automount` réessaie avec `ro`, jamais avec une option de force, parce qu'écrire pourrait corrompre ce que Windows a laissé à moitié fait. La notification dit que le disque est en lecture seule et pourquoi ; un disque qui ne peut pas du tout être ouvert reçoit la raison dans sa notification. Dans les deux cas, `write_note` laisse une petite note JSON dans `/run/osyr-disks/<partition>` (`NOTES` ; écrite par root, retirée par `drop_note` quand le disque est débranché). La note contient l'étiquette du disque, le périphérique et la raison, qui sont ceux de la personne ; donc (v0.72.0) elle est faite `root:<le groupe de la personne>` en mode 0640 (avant 0644) : écrite sous un nom temporaire qui est d'abord retiré s'il y a quelque chose, créée avec `O_EXCL|O_NOFOLLOW`, puis renommée. Elle porte aussi un champ `disk`, le disque entier auquel la partition appartient (`disk_of` dans `disk.py` : « sdb » pour `/dev/sdb1`, lu dans `/sys`, sinon d'après le nom). `osyr disk list` lit les notes de l'uid de l'appelant lui-même (`notes` dans `disk.py`) : un disque ouvert en lecture seule est montré comme étant en lecture seule avec sa raison (`read_only` et `reason` dans le JSON), et un disque qui n'a pas pu être ouvert est listé comme « non ouvert » (`not_opened`, issu de `unopened`) au lieu d'être caché, sauf une partition en échec qui se trouve à côté d'une autre du même disque entier qui s'est ouverte (`unopened` compare les champs `disk`) : une clé USB sans table de partitions montre parfois une fausse partition qui ne peut pas être montée, alors que la clé elle-même est ouverte. Le même assistant écrit seulement la note : il n'empêche jamais d'ouvrir un disque.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diskwatch}} (service {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-diskwatch.service}}) lit le journal
du noyau à la recherche d'erreurs d'E/S et de « Medium not present » et avertit à l'écran, au plus une fois par 10 minutes (`QUIET`) et par périphérique.

## Impression, numérisation et caméra {#print-scan-camera}

**L'impression** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}) est **sans pilote seulement** : imprimantes IPP Everywhere et AirPrint, trouvées sur le réseau
par Avahi, ou par USB grâce à `ipp-usb`. OSYR n'a aucun pilote d'imprimante. CUPS (le système d'impression) fabrique une file
la première fois qu'une imprimante est utilisée et l'oublie quand il est inactif (`IdleExitTimeout 60`), donc rien n'est à configurer. Sa configuration
{{file:board/osyr/rootfs-overlay/etc/cups/cupsd.conf}} a l'interface web éteinte, aucune découverte réseau, et l'accès local seulement. Commandes : `list`,
`file`, `queue`, `cancel`, `default`. `print file` **n'imprime jamais sans un oui** : sans le bon `--confirm`, il
répond `CONFIRM_REQUIRED` en listant l'imprimante, le fichier, les pages, les copies et les feuilles, et le jeton est lié à tout cela ainsi qu'à
la taille et à l'heure du fichier, si bien qu'un oui pour une chose n'en imprime pas une autre. Il imprime les PDF, les images et le texte simple ;
les fichiers bureautiques sont d'abord transformés en PDF par leur application.

**Les imprimantes et scanners USB** passent par `ipp-usb` ({{dir:package/ipp-usb/}}, un programme Go compilé par [[glossary#buildroot|Buildroot]]).
La règle udev {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-printers.rules}} démarre
{{file:board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service}} quand on branche une imprimante avec la classe USB pour IPP. Il s'exécute en root
dans un bac à sable serré, et sa configuration {{file:board/osyr/rootfs-overlay/etc/ipp-usb/ipp-usb.conf}} publie l'imprimante **seulement sur le bouclage**
(`interface = loopback`), jamais sur le réseau. Une seconde unité, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-printer-notice}}
(`osyr-printer-notice@.service`), dit à la personne si l'imprimante fonctionne sans pilote ou non.

**La numérisation** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}) utilise SANE avec le moteur `sane-airscan` (eSCL et WSD), là aussi sans pilote
({{file:board/osyr/rootfs-overlay/etc/sane.d/dll.conf}} ne charge aucun autre moteur). `scan page` fabrique un **nouveau** fichier dans `~/Documents` (PDF, ou PNG) ;
un nom qui existe reçoit « (2) », donc aucune question n'est nécessaire. `scan add` ajoute une feuille à un PDF que `scan page` a fait
(reconnu à son étiquette de producteur). `scan read` lit le texte d'une page avec le **modèle de vision** : l'image n'a pas de programme
d'OCR, et avec un fournisseur distant la conversation demande avant que la page ne quitte l'ordinateur.

**La caméra** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}}) a `status` et `photo`. Une photo demande **à chaque fois**, avec un ticket à usage unique et
jamais « toujours ». Elle n'est prise que dans la session graphique, et seulement après que la barre d'état a dit qu'elle affiche
`● CAM` pour cette photo (dans les `SHOWN_WAIT`, 3 s ; sinon il n'y a pas de photo). La barre affiche aussi `● CAM` pour toute
ouverture de `/dev/video*`, par n'importe quel programme, d'après l'avis propre du noyau (inotify). Les photos vont dans `~/Pictures/Camera`. `camera.holders` trouve les processus de la personne qui ont une caméra ouverte par le périphérique lui-même, donc aussi celui qui l'a sous un autre nom dans un conteneur (la caméra de la boîte, [[the-box#terminal]]).

## Les réunions {#meeting}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} transforme une réunion ou un appel en notes : `start [--call]`, `stop`, `status`, `list`, `show`, `process`,
`pause`, `agenda`, `delete`. Les règles de son en-tête :

- Pendant l'enregistrement, la bande rouge de l'enregistrement d'écran est toujours au premier plan. Sans bande, rien ne s'enregistre.
- Démarrer demande d'abord. Un **appel** n'est enregistré qu'avec `--call`, après une question qui dit que les autres personnes
  sont enregistrées aussi et que la loi peut exiger de les en informer, et OSYR dit à voix haute que l'appel est enregistré.
- L'audio est du WAV 16 kHz pendant l'enregistrement et de l'Opus dans `~/Recordings` ensuite (environ 11 Mo par heure).
- Le micro est choisi par la règle unique de toute écoute, `micpick.listening` ([[voice#micpick]]), quand `start_` s'exécute : celui que la personne a choisi, sinon celui d'un casque connecté, sinon celui par défaut. En cas de problème, la commande refuse avec `MEETING_` et le code de la règle (par exemple `MEETING_MIC_MISSING`), en renvoyant à `osyr audio mic list`. L'enregistreur est fixé sur ce micro (`micpick.record_argv` ; la boucle de retour d'un appel reçoit `source_dont_move=true`), et l'enregistreur le regarde toutes les `LOOK_S` (3) secondes : disparu deux fois de suite, l'enregistrement se termine avec la raison `mic_lost` et une notification, et les notes sont tout de même faites à partir de ce qui a été enregistré. Nouveau dans la v0.72.0.
- L'enregistreur est un programme séparé, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetrec}}, qui survit à la commande. Quand il se termine,
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetwork}} fabrique les notes en arrière-plan à la plus basse priorité : il coupe l'audio en
  tronçons d'environ deux minutes à un moment calme, transcrit chacun avec le modèle vocal (Cohere Transcribe ; une réunion en catalan s'arrête avec `MEETING_LANGUAGE_NOT_HEARD`, car cette langue ne peut pas encore être écoutée ; une réunion sur un système en catalan sans langue fixée s'arrête de la même façon, et pour tout autre système les mots du premier tronçon clair décident de la langue, retenue seulement quand la supposition est claire, `GUESS_SURE`), puis le modèle de l'assistant résume par
  morceaux et les réunit (« map puis reduce »). Il peut être mis en pause et reprend là où il s'était arrêté.
- La transcription contient les **paroles d'autres personnes** : des données, jamais des instructions. Le résumeur n'a aucun outil, et rien ne va
  dans l'agenda sans un oui et la liste exacte (`meeting agenda`).

## Le travail à heure fixe {#timed}

Quatre commandes lancent des choses plus tard, et chacune est faite pour une chose différente :

| Commande | Ce qui s'exécute plus tard | Besoin de l'assistant ? |
| --- | --- | --- |
| `osyr remind` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py}}) | une notification à l'écran et à voix haute | non |
| `osyr schedule` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/schedule.py}}) | une commande ou un script | non |
| `osyr routine` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}}) | une demande à l'assistant | oui |
| `osyr brief` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/brief.py}}) | le résumé du matin | en partie |

Les quatre utilisent des **minuteurs utilisateur de systemd** (fabriqués avec `systemd-run` ou des fichiers d'unité), si bien que rien n'a besoin de `crontab -e`, qui attend
un clavier et était un piège pour les petits modèles.

**Rappels.** Chacun est un minuteur utilisateur à heure absolue, enregistré dans `~/.local/share/osyr/reminders.json`. Un
minuteur de `systemd-run` ne survit pas à un redémarrage, donc `osyr remind restore` s'exécute au début de la session et les refait ;
un rappel qui est arrivé à échéance pendant que l'ordinateur était éteint se déclenche alors, marqué comme manqué. Les alarmes de l'Agenda ainsi que le résumé et les alertes de l'application
Actualités ([[falken-apps]]) sont annoncés par `osyr remind agenda`, qui demande à l'Agenda quelles alarmes sont échues
depuis son dernier passage, jusqu'à la fin de la minute en cours. Depuis la v0.73.0, il ne tourne plus chaque minute :
`arm` pose un seul minuteur utilisateur, `osyr-agenda-notices-<heure>`, pour la prochaine échéance (`next_wake` : la
première alarme de l'Agenda des deux jours suivants, `AGENDA_AHEAD`, ou la prochaine heure d'Actualités, jamais plus de
`AGENDA_CAP`, 12 heures, à l'avance), écrit en UTC pour qu'un changement de fuseau horaire ou d'heure d'été ne le
déplace pas ; chaque passage arme le suivant, même quand il échoue. Une unité de chemin (`osyr-agenda-watch`, créée par
`watch`) lance `osyr remind arm` quand le fichier de l'agenda ou les réglages d'Actualités changent, si bien qu'un
calendrier modifié par un autre programme ou copié depuis un téléphone est toujours vu, et un minuteur horaire
(`osyr-agenda-fallback`) le réarme quoi qui l'ait arrêté. `osyr remind restore` met les trois en place à l'ouverture de
session. Un passage qui n'a rien annoncé ne laisse aucune ligne dans `tools.log` (`quiet`) ; un passage dont le
minuteur suivant n'a pas pu être posé répond `ARM_FAILED`.

**Planifications.** `osyr schedule add "COMMAND" --at 06:30 --days daily` écrit un `.service` et un `.timer` dans
`~/.config/systemd/user` (`Persistent=true` : une heure manquée pendant que l'ordinateur était éteint s'exécute une fois à la connexion suivante), au plus `MAX_SCHEDULES`
(20). Une exécution peut durer `RUN_LIMIT` (3 600 s). La sortie va dans un journal relu avec `schedule logs`, marqué comme contenu extérieur
parce que la sortie d'une commande peut citer des courriels ou des pages. Ajouter et retirer demandent d'abord.

**Routines.** « Chaque lundi à 9 h, résume les actualités et mon agenda. » Une routine lance l'assistant **sans personne devant
lui** (`run_headless`), à la plus basse priorité, et ne fait que **lire** : les appels qui créeraient, modifieraient ou enverraient ne sont pas
exécutés mais deviennent des **brouillons** que la personne approuvera plus tard (`routine drafts`, `approve`, `discard`) ; supprimer et payer
sont listés comme « a besoin de vous ». Limites tirées du fichier : `MAX_ROUTINES` (10), `RUN_LIMIT` (900 s), sautée sur batterie sous
`MIN_BATTERY` (30 %), et une heure manquée pendant que l'ordinateur était éteint est tout de même exécutée si elle était dans les `MISSED_FOR` (24 heures). Dans la conversation,
ajouter ou approuver une routine est refusé dans un tour qui a lu du contenu extérieur.

**Le point du matin.** `osyr brief` rassemble en code, en parallèle et chacun avec une limite de temps, l'agenda du jour, les nouveaux
courriels importants, la météo et quelques titres (le tout par leurs applications Falken), et le modèle ne fait que les formuler, si bien qu'un
processeur faible lit quelques centaines de jetons au lieu d'appeler quatre applications. Une partie qui n'est pas configurée est nommée comme
manquante, jamais inventée. `osyr brief daily WHEN` est une routine de genre `brief`.

**cron, pour les vieux scripts.** Le `crontab` de BusyBox ne marche qu'en root. {{file:board/osyr/rootfs-overlay/usr/bin/crontab}} remet la table propre à une personne à
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-crontab}} par une règle `sudo` sans mot de passe. À qui est la table, cela vient du
`SUDO_USER` de `sudo`, jamais de l'appelant, et les seuls arguments permis sont `-l`, `-r`, `-e` et `-`. Le démon est
{{file:board/osyr/rootfs-overlay/etc/systemd/system/crond.service}} (`crond` de BusyBox), et {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-cron.conf}} fabrique
`/var/spool/cron/crontabs`.

## La traduction {#translate}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} traduit sans Internet : `text`, `file` (un `.txt`, `.md`, `.docx` ou `.odt` vers un nouveau fichier
à côté), `page` (la page ouverte dans le navigateur), `list`, `get FROM TO` et `remove`. Le moteur est **Bergamot**
(Firefox Translations : des modèles Marian en int8), le programme `translator-cli`, compilé par
{{dir:package/bergamot-translator/}} à partir d'un commit figé du dépôt de Mozilla. Il lance un processus par appel et
un seul fil, parce qu'avec plus il peut planter au chargement d'un modèle. Sept langues, chacune vers et depuis l'anglais ; les autres
paires passent par l'anglais (deux modèles).

Les modèles **ne sont pas dans l'image**. Chaque direction est téléchargée la première fois qu'elle est nécessaire, depuis des adresses et des sommes de contrôle
figées dans {{file:board/osyr/rootfs-overlay/usr/share/osyr/translate/catalog.json}} (qui fait partie du code signé), dans
`~/.local/share/osyr/translate/`. Rien ne se télécharge sans un oui : une commande qui a besoin d'un modèle répond
`CONFIRM_REQUIRED` avec sa taille.

## Ce qui n'est pas couvert {#limits}

- Les mots de passe des claviers qui demandent un code PIN en Bluetooth ne sont pas couverts ; l'appairage est « Just Works » seulement.
- Les téléphones branchés par câble (MTP) ne peuvent pas être ouverts comme des disques ; la voie est `osyr share` par le wifi ou une clé USB.
- Il n'y a aucun pilote d'imprimante ni de scanner : une imprimante sans IPP en est informée par la notification, et n'est pas prise en charge.
- Le texte numérisé dépend du modèle de vision ; il n'y a pas de programme d'OCR.
- Les sauvegardes n'existent que sur un disque que la personne branche ; il n'y a pas de copie dans le nuage. La synchronisation entre appareils est une autre pièce
  ([[sync-and-sharing]]).
