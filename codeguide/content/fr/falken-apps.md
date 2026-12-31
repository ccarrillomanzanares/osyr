---
id: falken-apps
title: Les applications Falken
short: Applications Falken
summary: Notes, Agenda, Mail, le navigateur et les autres : comment une application déclare ses capacités, comment elles deviennent des commandes et des outils, qui est interrogé, les vues et l'annulation.
commit: c938481d
---

## Pourquoi cette pièce existe {#why}

OSYR est livré avec quinze petites applications : Notes, Agenda, Contacts, Mail, le navigateur, Documents, Feuilles, Diapositives, Diagrammes, Photos, Musique, Vidéos, Actualités, Météo et Cartes. On les appelle les **applications Falken**. Falken est un projet ouvert séparé (un « profil d'application natif pour les agents ») ; OSYR en porte une copie. La copie est dans {{dir:board/osyr/rootfs-overlay/usr/lib/falken/}}, et {{file:board/osyr/rootfs-overlay/usr/lib/falken/VERSION}} consigne de quel commit du dépôt de Falken elle provient.

Le problème que Falken résout : une application écrite pour une personne a des boutons et des boîtes de dialogue, et un assistant ne peut pas s'en servir sans risque. Une application Falken **n'a pas d'écran et ne pose pas de questions**. Elle dit seulement ce qu'elle sait faire (ses **capacités** : « ajouter une note », « déplacer un rendez-vous », « envoyer un mail ») et le degré de risque de chacune. Le système d'exploitation, que Falken appelle l'**hôte**, fait tout ce qui entoure :

- il décide si la personne doit d'abord dire oui ;
- il vérifie après coup que la chose a bien eu lieu ;
- il écrit une ligne dans un journal ;
- il montre les résultats dans une fenêtre ;
- il annule le dernier changement quand on le lui demande.

Ainsi quinze applications se comportent de la même façon, et aucune ne peut oublier de demander. Le modèle reçoit des commandes courtes et régulières, et la sécurité vit dans du code qu'il ne peut pas sauter.

## Les parties {#parts}

| Partie | Où | Rôle |
| --- | --- | --- |
| l'aide pour écrire une application | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} | un serveur MCP en quelques lignes : déclarer des capacités avec `@app.capability(...)` |
| l'hôte | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py}} | démarre les applications, interroge, vérifie, journalise, annule, ouvre les vues |
| la fenêtre de vue | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}} | dessine un résultat dans une fenêtre de terminal |
| la ligne de commande OSYR pour elles | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} | transforme les capacités en `osyr notes add ...` |
| les applications | {{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/}} | un manifeste `<nom>.json` et un dossier chacune |
| le dessin propre à la suite bureautique | `falken/draw.py`, `pdf.py`, `ttf.py`, `picture.py` | graphiques, diapositives et PDF faits avec la seule bibliothèque standard |

Tout dans la bibliothèque Falken n'utilise que la bibliothèque standard de Python, si bien que cela tient dans l'image.

## Une application est un serveur MCP {#mcp}

**MCP** (Model Context Protocol) est une façon standard pour un programme d'offrir des « outils » à un assistant. Une application Falken est un serveur [[glossary#mcp|MCP]] sur son entrée et sa sortie standard : un message JSON par ligne. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/mcp.py}} est le strict minimum, écrit à la main parce que [[glossary#buildroot|Buildroot]] n'a pas de bibliothèque MCP. Il contient le `Client` que l'hôte utilise pour démarrer une application comme processus enfant et lui parler, avec une limite de temps (`timeout`, 30 s) pour chaque réponse.

Une application est installée par un **manifeste**, par exemple {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes.json}} : un `name`, une `description` (c'est ce que l'assistant lit pour décider *quand* utiliser l'application) et une `command`. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#load_manifests}} lit les fichiers `.json` à trois endroits, dans l'ordre : le dossier `apps` à côté de la bibliothèque (sur OSYR, c'est `/usr/lib/falken/apps`), `/usr/lib/falken/apps`, et `~/.local/share/falken/apps` de la personne ; le premier ayant un nom donné l'emporte, si bien que le fichier d'une personne ne peut jamais remplacer une application du système.

### Déclarer une capacité {#capabilities}

Dans {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}}, une capacité est une fonction Python avec un décorateur. Le décorateur prend :

- `risk` : l'un de `read`, `create`, `modify`, `delete`, `send`, `spend`, `grant` (donner une autorisation, approuver), `stop` (arrêter, redémarrer, réinitialiser) (`RISKS` dans `falken/__init__.py`) ;
- `params` et `required` : les arguments, sous forme de schéma JSON ;
- `postcondition` : comment vérifier après coup que cela a marché ;
- `preview` : une fonction qui dit ce qu'elle *ferait*, sans le faire ;
- `undo`, `view`, `confirm`, `listed`, `network`, `secrets` et quelques autres.

Ils deviennent les indications standard de l'outil MCP (`readOnlyHint`, `destructiveHint` ; la table `ANNOTATIONS`) et les propres champs de Falken dans `_meta` (des clés comme `falken/risk`, nommées `META_RISK`... dans `falken/__init__.py`). L'application ne demande jamais rien à la personne et n'écrit jamais le journal : l'en-tête du fichier le dit. Quand l'hôte passe `falken/dry_run`, l'application ne répond qu'avec son aperçu.

Un coup d'œil à {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes/notes_app.py}} montre le schéma : `list` et `find` sont `read` ; ajouter une note est `create` ; changer une partie est `modify` ; mettre une note à la corbeille est `delete`. Rien n'est détruit : chaque changement garde la version précédente dans `~/Notes/.versions`, et supprimer déplace la note dans `~/Notes/.trash`. Les notes elles-mêmes sont de simples fichiers Markdown dans `~/Notes`, que n'importe quel autre programme peut lire ; les autres applications stockent leurs données de la même façon, dans des formats ordinaires (un calendrier `.ics`, un carnet d'adresses `.vcf`, `.odt`, `.ods`, `.odp`, `.drawio`, Maildir).

## Ce que fait l'hôte pour chaque appel {#host}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#call}} et le `_call` interne font ceci, dans l'ordre :

1. **Démarrer** l'application et lire ses capacités.
2. **Regarder le risque.** Seuls `read`, `create` et `modify` s'exécutent sans demander (`UNASKED_RISKS`). L'utilisateur est interrogé d'abord pour tout autre risque (`delete`, `send`, `spend`, `grant`, `stop`, une capacité qui ne déclare aucun risque, `unknown`, ou un risque que cet hôte ne connaît pas), et quand la capacité porte `falken/confirm`. Rien ne s'exécute encore. L'hôte demande à l'application son **aperçu**, fabrique un **jeton** aléatoire à usage unique, ne stocke que *son empreinte* (`_key`) dans `pending.json` dans le dossier d'état, et répond `CONFIRM_REQUIRED` avec le jeton. Le jeton est valable `TOKEN_TTL` (300 s).
3. L'appel est **répété avec `--confirm JETON`**. Le jeton doit être le même, non expiré et pour les mêmes arguments, sinon la réponse est `CONFIRM_INVALID`. L'assistant ne peut passer le jeton qu'après le oui de la personne (comment le chat demande est dans [[assistant]]).
4. **Exécuter.**
5. **Vérifier** : si la capacité a une `postcondition`, l'hôte appelle une capacité *read* et compare (`verify`, `matches`) ; seule une capacité `read` peut faire la vérification. Si la vérification échoue, la réponse devient `NOT_VERIFIED`. Si la vérification n'a même pas pu s'exécuter, l'action est annoncée faite mais « non confirmée », et l'indice dit de *ne pas la répéter* (un mail probablement envoyé ne doit jamais être envoyé deux fois).
6. **Journaliser**, dans le journal d'audit de la personne `~/.local/share/falken/audit.jsonl` (`audit`). Les arguments secrets sont remplacés par `[secret]`, et le texte libre de la capacité (le paramètre marqué `contentMediaType`) ne garde que ses 60 premiers caractères et sa longueur (`redact`, `LOG_TEXT`). Une requête qui attend un oui, et un jeton refusé, sont aussi journalisés.
7. **Montrer** une vue si la réponse en a une (section suivante).

Deux cas particuliers valent d'être connus. Une capacité marquée `risk_by_preview` (le « appuyer sur un bouton » du navigateur) a le risque que son aperçu rapporte (ce que le navigateur rapporte est dans [[falken-apps#browser-asks]]) ; l'aperçu est demandé d'abord à chaque appel qui ne porte pas de jeton, et peut relever le risque mais jamais l'abaisser. Et tout appel qui atteint le navigateur par le `call` de l'hôte (aussi un appel qu'une autre application fait à l'intérieur du sien, comme Actualités pour ouvrir un article) ajoute un octet à un fichier de la session (`note_browser_reached`). Le chat compare sa taille avant et après un appel, si bien qu'il sait quand un résultat peut porter le texte d'une page web.

Il existe une entrée de plus, pour les programmes d'OSYR et jamais pour l'assistant : `request_meta` de `_call` (l'argument `meta` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}). Une autre commande d'OSYR du même processus peut ajouter des clés au `_meta` de l'appel réel ; elles voyagent sur l'entrée standard de l'application, ne sont pas écrites dans le journal d'audit, et l'application les lit comme `app.meta`. Le mode sonnerie s'en sert pour que Mail ajoute des en-têtes `X-OSYR-Ring` à une invitation d'appel ([[calls#ring-mode]]) : l'application Mail ne les accepte que depuis `_meta`, que sous la forme stricte et que pour un mail à un seul destinataire.

:::why
Le jeton est stocké sous forme d'empreinte parce que `pending.json` est dans le dossier de la personne, qu'un programme de l'assistant pourrait réussir à lire. Ce qui est sur le disque ne sert à rien pour répéter un appel ; le vrai jeton ne voyage que vers celui qui interroge la personne.
:::

## Les vues : ce que la personne regarde {#views}

Une capacité de lecture peut répondre avec une **vue** : un document ou une liste destinée aux yeux de la personne. L'application ne dessine rien. L'hôte écrit un petit fichier de requête dans le dossier de la session (`view-<app>.json` : quelle capacité et quels arguments), ouvre une fenêtre avec {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#open_view}}, et la fenêtre ({{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}}) rappelle cette capacité toutes les 0,3 seconde (`POLL`), si bien qu'elle montre toujours le travail tel qu'il est maintenant. La fenêtre est le terminal d'OSYR, `foot`, qui exécute `falken.view` ; elle dessine avec seulement le gras, l'atténué, l'italique et l'inversé du terminal, et montre les images en sixel (un format d'image de terminal) quand elle le peut. Une vue ouverte détient un verrou (`view_alive`), si bien qu'aucun numéro de processus périmé ne peut se tromper. L'assistant ne reçoit que les courtes `data` de la réponse, pas la vue.

Nouveau dans la v0.72.0 : le `data` de l'appel dit aussi où est la fenêtre de la vue. Après l'ouverture d'une vue, l'hôte appelle {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#view_place}}, qui interroge `desks.where_view` d'OSYR ([[the-box#desktops]]) et ajoute `desktop`, `screen` et `desktop_shown` ([[glossary#place]]) ; sans sway ou sans OSYR il n'ajoute rien.

`osyr <app> hide` ferme la fenêtre. Une fenêtre qui plante laisse sa trace dans `~/.local/state/falken/views.err` (`error_file`) ; au-delà de 64 Ko (`ERR_MAX`), le fichier est mis de côté sous `views.err.old` et un nouveau est commencé.

## L'annulation {#undo}

Chaque réponse réussie peut porter un `undo` : l'appel qui défait l'action. L'hôte le garde dans l'entrée du journal. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#undo}} trouve la dernière action qui s'est bien passée, qui a un `undo`, et qui n'a pas déjà été annulée (`last_undoable`), et exécute cet appel **par la même porte que n'importe quel appel** : si l'annulation est elle-même une suppression, la personne est interrogée. Redemander défait celle d'avant. Quand l'appel vient du chat, `OSYR_CHAT_SESSION` garde les conversations séparées : « annule ça » dans un chat n'annule jamais le changement d'un autre chat. Depuis un terminal, il n'y a pas de session, et l'annulation prend le dernier changement.

## Des capacités aux commandes `osyr` {#commands}

L'assistant et la personne utilisent les applications comme des commandes `osyr` ordinaires : `osyr notes add ...`, `osyr agenda list`. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} s'en charge. Les commandes ne sont **pas** dans l'analyseur d'[[osyr-cli]] ; le répartiteur de `cli.py` voit que le premier mot est une application installée (`names()`) et appelle {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}.

Rien dans `falkencli.py` ne connaît aucune application. À partir du schéma de chaque capacité, il construit :

- la **ligne d'usage** (`usage`) : les arguments obligatoires dans l'ordre, les facultatifs sous la forme `--name value` ;
- le texte que lit le modèle (`command_lines`), avec les propres `instructions` de l'application ;
- deux commandes que chaque application reçoit de l'hôte : `undo` et (si elle a une vue) `hide`.

Un texte libre (le paramètre dont le schéma a `contentMediaType`) va en dernier, entre guillemets, ou à part dans `--text` pour un long texte avec des guillemets ou des lignes. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#parse}} lit ce qu'un petit modèle écrit sans rigueur : une expression entre guillemets est un seul argument, des mots sans guillemets se joignent en un seul, un nombre va là où l'on veut un nombre, une liste est acceptée en JSON ou en un seul mot. Quand les mots peuvent se lire de **deux** façons, il refuse et dit comment les écrire (`readings`) ; il ne devine jamais.

Trois commandes sont réservées à la personne : `osyr mail account` (il demande un mot de passe sans écho, et refuse avec `USER_ONLY` quand il n'y a pas de terminal ou que `--json` est utilisé) et `history_clear` et `history_pause` du navigateur (`PERSON_ONLY`). L'assistant ne doit jamais demander le mot de passe du mail dans le chat.

`osyr mail account` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/mail/mail_account.py}}) pose ses questions dans la langue de la personne, dans les sept (`T`) ; la lettre du oui est la locale (`s`, `o`, `j`, `y`) et `y` marche toujours. Les messages d'erreur du serveur de messagerie restent en anglais. Dans Documents, `documents.new` à partir d'une note commence le document par la ligne de titre de la note quand elle en a une (`'# '`), et énumère les parties numérotées dans sa réponse (`part_numbers`, jusqu'à 40 parties), pour qu'une modification ultérieure nomme la bonne partie. Quand une partie réécrite d'un document ou d'une note ne garde qu'au plus le quart des mots de l'ancienne partie (`lost_words`), la réponse ajoute une seule indication pour l'annuler. Le conseil de Feuilles pour additionner seulement certaines lignes (pas de `SUMIF`) : une colonne de `IF(...)` et un `SUM` de celle-ci.

De petites réponses ont été clarifiées : la liste du courrier dit « , none unread » quand rien n'est non lu ; l'annulation de Feuilles nomme les cellules en erreur de la feuille restaurée (10 au plus, puis « and N more ») ; et Agenda lit un mois seul (« décembre », « décembre 2026 ») comme la fin d'une répétition au dernier jour de ce mois (`month_end`).

`find_event` d'Agenda (`agenda_app.py`) n'agit sur un rendez-vous que si **tous** les mots de la demande sont dans son titre ; les mots de jour et d'heure (« le dîner avec Ana vendredi ») ne sont pas des mots du titre, et un jour dit ainsi est lu comme le jour. Quand seuls quelques mots correspondent, rien n'est changé ni supprimé : la réponse est `NOT_FOUND` avec les rendez-vous les plus proches dans `next`. `find` de Courrier s'arrête après les `MAX_FIND_SCAN` (3 000) courriers les plus récents d'un dossier et le dit, en nommant les dossiers, sans suggérer « une autre date » ; la liste du courrier dit combien de courriers de tout le dossier sont non lus quand cela diffère de ceux listés (ainsi « , none unread » ne peut plus cacher un ancien courrier non lu).

Comment ces capacités deviennent les outils de l'assistant dans un tour de chat est dans [[assistant]] ; ce que fait le oui/non de la fenêtre y est aussi. Ce chapitre s'arrête à la réponse de l'hôte.

## Le navigateur {#browser}

L'application du navigateur ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) est la plus délicate, parce qu'elle travaille dans le navigateur de la personne elle-même, OSYR Browser, avec les comptes où elle est connectée. OSYR Browser est la version qu'OSYR compile du code de Firefox ; comment il est installé, lancé, placé et fermé est dans [[the-box#other-browser]]. Rien ne le lance avec de l'automatisation : aucun site n'apprend qu'il est piloté. Voici les pièces entre l'assistant et une page :

| Pièce | Où | Rôle |
| --- | --- | --- |
| l'application | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py}} | les capacités (`open`, `read`, `follow`, `fill`, `press`, `tabs`...), ce que chacune ferait et son risque |
| le lien | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}} | un petit programme en arrière-plan entre l'application et le navigateur ; il garde les autorisations de la personne et vérifie chaque demande ([[falken-apps#firefox]]) |
| l'hôte natif | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} | lancé par le navigateur lui-même ; fait passer les messages entre l'extension et le lien |
| l'extension | {{dir:package/falken-browser-ext/}} | lit et agit dans une page, seulement dans l'onglet que dit le lien |

Les règles du code :

- **Rien n'est lu ni fait dans une page sans le oui de la personne**, donné pour une seule demande ([[falken-apps#grants]]). Ouvrir une adresse n'a pas besoin de ce oui, mais lire ce qui est arrivé, si.
- L'extension **refuse** les champs de mot de passe, de code à usage unique et de carte : elle ne renvoie jamais leur valeur, et les remplir est refusé (`SENSITIVE_FIELD`). `policy.js` décide quels champs le sont. C'est une adaptation de `policy.c`, qui reste la référence : les tests passent les mêmes données dans les deux. La personne tape ce champ dans la fenêtre, ou le coffre de mots de passe le remplit ([[everyday-tools#passwords]]) après la touche de la personne, sur l'origine exacte, seulement dans le cadre principal.
- Quand le coffre ne trouve aucun mot de passe pour le site exact de la page, `browser.autofill` (`autofill` dans `browser_app.py`) répond `NO_ENTRY_FOR_SITE`. Si le coffre dit que des entrées sont enregistrées pour d'autres adresses (`near_count`), l'indice pour l'assistant ajoute seulement **combien** et que la personne peut les voir avec `osyr passwords list` dans un terminal ; les noms des sites ne sont pas donnés à l'assistant.
- Ouvrir une adresse utilise l'aperçu de la capacité (`falken/address`), pour que le système puisse interroger sur une adresse que la personne n'a pas tapée avant que quoi que ce soit parte.
- Écrire dans un champ compte comme `send` (le script de la page le lit aussitôt), sauf s'il s'agit de mots que la personne a tapés dans cette conversation.
- Un téléchargement va dans `~/Downloads` avec les règles de `browser_download.py` : http(s) seulement, un plafond de taille, un nouveau nom, jamais un fichier exécutable.
- Les dossiers propres à l'application sont créés et vérifiés par `private_dir` : un dossier qui est un lien est refusé, et seul son propriétaire peut y entrer (mode 0700). Tout dossier manquant sur le chemin est créé avec ce mode aussi ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}), car `os.makedirs` de Python ne donne le mode qu'au dernier.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) est la touche Super+O : un petit menu où la personne tape une adresse ou des mots, puis lance `osyr browser open`, la même commande que celle de l'assistant. Avec sa seule option, `--new-tab` (Super+T), il ajoute `--new-tab` à cette commande. Pour la personne, les deux touches finissent de la même façon : un navigateur déjà lancé reçoit l'adresse dans un nouvel onglet ([[falken-apps#person-open]]).

### Lire et agir dans une page {#basics}

`browser read` donne le texte de la page, coupé à 2 200 caractères (`READ_MAX` ; le triple avec `more`), et jusqu'à 30 liens, boutons et champs numérotés (`ITEMS_MAX`). `follow`, `fill` et `press` utilisent ces numéros. Le numéro appartient à un document d'un onglet : si la personne a changé d'onglet, ou si la page est une autre, la réponse est `NO_SUCH_ITEM` (« relisez ») et rien n'est touché.

- **`press`** regarde d'abord. Son aperçu dit ce que ferait le bouton, avec chaque champ qu'enverrait un formulaire, et reçoit de la page un *ticket*. Le vrai appui porte ce ticket, et le lecteur de la page ne le fait que si l'élément est encore celui que montrait l'aperçu. Un formulaire de plus de 30 champs (`FIELDS_SHOWN`) est refusé avec `TOO_MANY_FIELDS` : c'est la personne qui appuie.
- **`follow`** ouvre l'adresse montrée à la personne. Si le lien a changé entre-temps, la réponse est `PAGE_CHANGED`.
- **`open`** n'écrit jamais par-dessus un onglet où l'assistant n'a pas le droit d'agir : il en crée un nouveau. Quand la page est ouverte mais ne peut pas encore être lue, la réponse le dit et porte `grant`, et le chat demande alors à la personne.
- **`back`, `forward`, `reload`** et les changements d'onglet sont des opérations du navigateur lui-même, jamais de la page.
- **Favoris et historique.** Les favoris sont `~/Bookmarks.html`, un format que d'autres navigateurs importent.
  L'historique où cherchent les outils est un petit fichier à eux (`history.tsv`) avec les pages vers lesquelles une
  commande est allée et qu'elle a aussi pu lire dans le même appel (`open`, `follow`, `back`, `forward`, `reload`). Une
  page que la personne ouvre, ou lue plus tard avec `browser read`, n'est pas ajoutée. Aucun mot de recherche, et rien
  tant que la personne l'a mis en pause. `browser history` est toujours demandé d'abord.

### Un appel, une limite de temps {#call-time}

L'hôte laisse à une application 30 secondes pour répondre à une demande, et un seul appel au navigateur peut devoir attendre plusieurs fois : le lien, le navigateur, une page, son lecteur. Les attentes qui ne font que regarder sont donc coupées 25 secondes après le début de l'appel (`CALL_WAIT`). Avant une action qui change une page ou le navigateur, `room` dans {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} vérifie que son attente entière se termine encore avant 28 secondes (`HARD_WAIT`). Sinon, rien n'est fait, et la réponse est celle que cette action donne déjà quand elle échoue sans effet, comme `PAGE_NOT_ANSWERING`.

`PAGE_NOT_READY` veut dire autre chose : l'action a été faite et sa page est encore en route, l'étape suivante est donc `browser.read`. Et quand le manque de temps a raccourci l'attente d'une page, une page qui n'a pas changé n'est jamais donnée pour la nouvelle.

### Où va une ouverture {#routing}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} regarde qui demande, et quoi.

| Qui ouvre, et quoi | Ce qui se passe |
| --- | --- |
| n'importe qui, sans adresse ou avec seulement un nom comme « Firefox » ou « le navigateur » | OSYR Browser est affiché, lancé s'il le faut ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| la personne (Super+O, un lien d'un terminal, `osyr browser open`, le bouton d'une vue), une adresse | le `--open` du lanceur ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}) : il lance le navigateur avec l'adresse, ou la donne à celui qui tourne |
| l'assistant, une adresse | par le lien ; un navigateur fermé est d'abord lancé sans adresse ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), et un onglet restauré n'est jamais remplacé |

Un navigateur qu'OSYR n'a pas (Chrome, Chromium, Edge, Safari) donne `NOT_ON_OSYR`, et rien n'est cherché. Avec plus de mots (« firefox download »), c'est une recherche. Une commande compte comme celle de l'assistant quand les variables d'environnement du chat sont présentes, sauf si elle vient du bouton d'une vue. Le lanceur n'accepte aucune adresse de l'assistant. Si l'ouverture de la personne atteint un navigateur lancé auquel l'adresse ne peut pas être donnée, le résultat le dit (`delivered: false`).

**Rester là où est la personne.** Quand la personne a parlé ou tapé depuis une autre fenêtre ([[voice-anywhere#away]]), le chat fixe `FALKEN_STAY=1` dans l'environnement de l'application ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} le lit). Alors `open` ne met pas le focus sur la fenêtre du navigateur, et un navigateur qu'il doit lancer est placé sans déplacer la personne. Un appel avec `screen` vrai (la personne a demandé à le voir) la déplace comme avant. OSYR ne peut pas savoir si le navigateur a lui-même changé d'écran, donc l'indication dit de ne pas affirmer que la personne est restée (`FX_STAY_HINT`). Un changement d'onglet que le navigateur n'a pas fait échoue avec `FIREFOX_NO_SWITCH` au lieu d'être dit fait.

**Où est la fenêtre du navigateur.** `browser open` et `browser tabs` ajoutent aux données de leur résultat la place de la fenêtre du navigateur : `desktop`, `screen` et `desktop_shown`, lus dans sway par {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (via `desks.where_pid`, [[the-box#desktops]] ; de plusieurs fenêtres, celle regardée en dernier). Sans sway, ou sans fenêtre encore, ces champs sont absents. La raison est une vraie conversation du 22 décembre 2026 qui a demandé six fois « où est le navigateur ? » sans recevoir un mot sur les bureaux.

### Ce que le navigateur demande {#browser-asks}

Ces questions s'ajoutent à l'autorisation d'agir dans la page ([[falken-apps#grants]]). Ce sont les questions ordinaires de l'hôte sur une action risquée, et elles montrent ce qui va se passer.

- **Chaque appui est demandé**, de même que chaque case ou choix d'un formulaire et chaque changement ou fermeture d'onglet ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}), parce que les comptes de la personne y sont connectés. Un simple appui compte comme `send`.
- **Ce que dit la question** vient de ce que l'élément de la page dit de lui-même ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}) : qu'il ressemble à un paiement, ou qu'il envoie, supprime, donne une autorisation ou arrête quelque chose.
- **Seulement les mots de l'élément lui-même** : son texte, `aria-label`, `aria-labelledby`, `title` et le `alt` d'une image qu'il contient (`own` dans `reader.js`), jamais le titre de la page. `words_risk` les compare à des listes de mots dans les sept langues d'OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), sans tenir compte des majuscules, des accents, des caractères invisibles ni des lettres d'aspect semblable. `judged_words` ajoute à la question les mots qui ont décidé quand ce ne sont pas ceux qu'on voit.
- **Boutons et liens diffèrent.** Sur un bouton, un mot compte où qu'il soit. Un lien sert surtout à naviguer : là, il ne compte que comme l'action du libellé (au début, ou au début d'une de ses parties ; en allemand aussi à la fin). Certains libellés entiers sont anodins, comme « continue reading » (continuer la lecture) ou le « accept all » d'une bannière de cookies (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Formulaires.** Un champ de carte ou une adresse de paiement est `spend`. Tout autre formulaire qui envoie est `send`, sauf un `get` vers le même site sans champ sensible, jugé par les mots de son bouton.
- **Les liens aussi par leur adresse.** `path_risk` cherche des mots comme delete, logout, confirm ou subscribe dans le chemin, dans une route après `#` et dans des valeurs comme `action=` (`PATH_WORDS`). `follow` demande alors, en montrant l'adresse.
- **Les numéros d'onglet** sont ceux de la dernière liste montrée à l'assistant : si les onglets ont changé, `switch` et `close` répondent `TABS_CHANGED` et rien n'est fait.

Des listes de mots restent des mots, pas de la compréhension : un bouton nommé autrement est demandé comme un simple appui. Ce que le chat demande sur les adresses web après la lecture d'une page est dans [[assistant#after-firefox]].

## Le lien avec OSYR Browser {#firefox}

Le lien est le seul chemin de l'assistant vers une page. Il écoute sur deux sockets dans `$XDG_RUNTIME_DIR/falken/browser`, un dossier où seule la personne peut entrer : `control.sock` pour les programmes d'OSYR (l'application, le chat, le lanceur, le coffre) et `engine.sock` pour l'hôte natif du navigateur.

- **L'extension** est dans {{dir:package/falken-browser-ext/firefox/src/}} : id `falken-browser@osyr.org`, non permise dans les fenêtres privées. `background.js` garde ouverts le port natif et un port par page lue. **Aucune page n'a de script à elle tant que le lien ne le dit pas** : l'arrière-plan met alors `policy.js`, `reader.js` et `content.js` dans ce seul onglet, cadre principal seulement, http(s) seulement. `rules.js` contient les vérifications sous forme de fonctions simples, pour que les tests puissent les exécuter. Le paquet {{dir:package/osyr-browser-ext/}} emballe le tout avec `firefox/pack.py` en un seul fichier dans le dossier en lecture seule du navigateur lui-même, `/usr/lib/osyr-browser/browser/extensions/falken-browser@osyr.org.xpi`. Une page que le navigateur garde pour « précédent » lâche son port (`pagehide`) et se relie quand elle est de nouveau affichée (`pageshow`).
- **L'hôte natif** est lancé par le navigateur grâce au manifeste {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, qui n'autorise que cette extension. Il n'écoute sur rien : il se connecte vers le lien et relaie un message JSON dans chaque sens. Rien de ce qu'envoie l'extension n'est digne de confiance : seule une forme connue passe (la réponse à une demande encore en attente, la liste des documents d'un onglet, un onglet parti vers un autre site), et les adresses doivent être en http(s). À chaque démarrage, il remet aussi les processus du navigateur à leur place pour le cas où la mémoire manque (800, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#browser_place}}), parce que le navigateur écrit 0 pour son propre processus principal en démarrant ([[login-and-session#memory]]). Les valeurs ne sont que relevées, et le journal de l'hôte dit `placed`, `place_kept` ou `place_refused`.
- **Qui peut se connecter comme hôte.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#host_peer}} n'accepte un processus que s'il appartient à la personne, s'il est le Python du système exécutant exactement le fichier de l'hôte avec le manifeste et l'id de l'extension, et si son parent est l'OSYR Browser de la personne. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#browser_process}} décide de ce dernier point : le programme de `/usr/lib/osyr-browser`, à root et que personne d'autre ne peut écrire, avec exactement les arguments que donne le lanceur (donc sans option de débogage ni d'automatisation) et un environnement où ne figurent que des noms posés par le lanceur ou par le redémarrage du navigateur lui-même. `osyr-browser` est un petit programme relais qui devient `osyr-browser-bin` dans le même processus, donc `firefox_launched_as` accepte l'un et l'autre.
- **Quel onglet.** Une page est connue comme `fx.<tab>.<document>` et son onglet comme `f<number>`. L'onglet sur lequel travaillent les outils est celui affiché dans la dernière fenêtre normale utilisée. Une fenêtre privée n'est jamais listée ni lue : s'il y en a une devant, la réponse est `OTHER_BROWSER_NO_PAGE`.
- **« Pas ouvert » n'est dit que quand c'est vrai.** La règle est dans {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}} : le navigateur n'est pas ouvert seulement quand aucun hôte n'est connecté et que le navigateur ne tourne pas. Une réponse lente, occupée ou illisible est `PAGE_NOT_ANSWERING`.
- **Un onglet qui reste derrière.** Le navigateur ne change pas d'onglet tant qu'une fenêtre à lui est ouverte par-dessus la page. La réponse d'un nouvel onglet dit s'il est devant ; sinon, `browser open` le dit (`FX_BEHIND`), et la lecture suivante dit qu'elle montre l'onglet affiché (`FX_READ_NOT_NEW`).
- **Les mots de passe remplis restent cachés.** Le lien garde les mots de passe que le coffre a remplis, en mémoire seulement, et remplace chaque copie, entière ou par morceaux de 4 caractères ou plus, par `[hidden]` dans toutes les réponses (`hide_all`). Il n'attrape que les copies telles quelles : une page pourrait encore écrire un mot de passe codé.
- **Le coffre remplit par le même chemin**, par la touche de la personne dans la fenêtre du coffre, seulement dans l'onglet actif de la dernière fenêtre normale utilisée, et seulement une entrée de l'origine exacte de cet onglet. Le coffre, l'arrière-plan de l'extension (`fillCheck` dans `rules.js`) et le script de la page vérifient chacun l'origine. Le lecteur mis en place pour cela ne sert que pour le formulaire de connexion et ne donne rien à l'assistant. Ce que fait le coffre est dans [[everyday-tools#passwords]].
- **Pour l'outil `front` seulement**, `browser tabs` ajoute `looked_pid`, le numéro de processus du navigateur, quand le chat fixe `FALKEN_FRONT=1` ; le chat ne le donne jamais au modèle ([[voice-anywhere#front-tool]]).
- **Ce qui est noté.** Le lien écrit des mots fixes dans `browser-link.log` et l'hôte dans `browser-host.log`, jamais une adresse, un titre ni ce qu'a dit une page. Un lien qui accepte un hôte lui dit `{"linked": true}` ; un second navigateur reçoit `{"refused": "second_browser"}`, et l'hôte note cette raison une fois.

**Combien de temps vit le lien.** L'application ou le lanceur le démarre quand il le faut (`ensure_link`), et le coffre
de mots de passe aussi, pour un remplissage avec le navigateur devant. Il s'arrête de lui-même.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.busy}} dit quand il a encore une
raison de vivre :

- le navigateur dont l'hôte s'est connecté en dernier tourne encore, même dans les secondes entre deux hôtes. Les mots de passe remplis restent cachés, et une adresse que la personne ouvre trouve un lien, même si l'assistant n'a jamais servi ;
- une autorisation de la personne vaut encore : un modèle lent peut réfléchir plus longtemps que le temps d'inactivité du lien entre le oui et le travail ;
- une adresse que la personne a ouverte est en train d'être transmise.

Sans rien de cela, il s'arrête 15 secondes après la dernière demande (`IDLE_END`). Un appel d'outil qui doit le démarrer l'attend jusqu'à 30 secondes (`LINK_WAIT`), réduites à ce qui reste à l'appel ([[falken-apps#call-time]]).

### L'autorisation, demandée à chaque fois {#grants}

Il n'y a aucun réglage qui laisse entrer l'assistant dans le navigateur. Quand une commande a besoin d'une page qu'elle n'a pas le droit de voir, l'application ne fait rien et répond `NEEDS_GRANT`. C'est le chat, jamais l'application, qui demande à la personne, avec des mots fixés par OSYR, en anglais : « Let the assistant read the page on https://example.org in OSYR Browser, for this request only? » (laisser l'assistant lire la page, pour cette demande seulement ?) ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#grant_question}}). Le site qui y figure est celui que le lien voit dans l'onglet à ce moment. Avec un modèle sur un autre ordinateur, la question ajoute que ce qui est lu lui est envoyé. On y répond seulement au clavier. Un non vaut pour ce site jusqu'à la fin de la demande.

| Genre | Ce que permet le oui |
| --- | --- |
| `read` | lire cet onglet tant qu'il montre ce site |
| `act` | lire, et aussi appuyer, écrire et passer d'une page à l'autre |
| `list` | voir le titre et l'adresse de tous les onglets ouverts ; sans lui, `browser tabs` ne donne que leur nombre et le site de celui de devant (son adresse complète si cette demande peut déjà lire cet onglet) |

Le oui est une **autorisation** (*grant*) gardée dans la mémoire du lien et jamais sur le disque ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.grant}}). Une autorisation `read` ou `act` vaut pour une demande, un onglet et une origine (schéma, hôte et port), et le lien redemande au navigateur l'origine de l'onglet avant chaque usage ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.allowed}}). Elle prend fin quand la demande se termine, quand l'onglet passe à une autre origine, au bout de 10 minutes (`GRANT_LIFE`), quand le chat qui l'a demandée se termine, ou quand l'hôte ou le lien s'en va. L'extension retire alors son lecteur de l'onglet. Un oui `list` ne nomme aucun onglet : il ne vaut que pour la demande.

**À qui l'on demande, et à qui non.** Le lien découvre qui demande d'après le noyau et `/proc`, jamais d'après ce que dit la demande ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#requester}}) :

- **la propre commande de la personne**, tapée au premier plan d'un terminal, sans marque de l'assistant sur elle ni au-dessus, n'a pas besoin d'autorisation. Le lecteur reste une minute dans cet onglet (`PERSON_LIFE`) ;
- **le coffre** n'en a pas besoin non plus, mais ne peut que demander le formulaire de connexion et le remplir ;
- **tout le reste est l'assistant** et a besoin d'une autorisation.

Seul le chat peut enregistrer une autorisation (`chat_identity`). Le *ticket* de la demande, un nombre au hasard, voyage dans un fichier en mémoire dont seuls héritent les programmes que lance le chat (`FALKEN_GRANT_FD` ne contient que le numéro du fichier) : aucune ligne de commande ne le montre, et il ne compte que venant d'une application lancée par ce chat (`own_application`).

:::why
Un oui qui durerait couvrirait aussi des pages et des tâches auxquelles la personne ne pensait pas en répondant, avec ses comptes connectés. Chaque demande repose donc la question, et le oui est lié au site que nommait la question.
:::

### Une adresse que la personne ouvre : « person-open » {#person-open}

Une adresse que la personne ouvre n'a pas besoin d'autorisation : elle devient un nouvel onglet du navigateur qui tourne, et rien n'est lu. Le navigateur tourne avec `--no-remote`, donc aucun autre programme ne peut lui donner une adresse, et le lanceur passe par le lien.

La demande (`{"op": "firefox", "tabs": "person-open", "url": ...}` sur `control.sock`) n'est servie qu'au lanceur ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}) : même utilisateur, le Python du système, la ligne de commande exacte du lanceur avec cette adresse même, et aucune session du chat dans son environnement. Tout autre reçoit `NOT_THE_LAUNCHER`. Viennent ensuite une limite de `OPENS_MAX` (8) ouvertures en `OPENS_WINDOW` (10) secondes (`TOO_MANY`), la règle d'adresse propre au lien (`BAD_ADDRESS`), et `HOST_GONE` quand aucun hôte n'est connecté (le lanceur redemande pendant 8 secondes au plus, ce qui n'est pas compté deux fois). De la réponse du navigateur, on ne garde que la réussite ou un code d'une liste fixe (`OPEN_CODES`).

Les tests : `tests/browser_cases.py`, `tests/grant_cases.py`, `tests/browser_linkwait_cases.py`, `tests/stay_cases.py`, `tests/otherbrowser_b_cases.py` et `tests/otherbrowser_engine_cases.py`, et les vérifications `[other-browser-b]` et `[browser-grants]` de la suite `vm` ([[tests-and-bench]]).

## News : être appelé à l'heure {#news}

News ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/}}) a du travail à faire sans que personne ne le demande : il prépare le résumé quotidien à l'heure choisie par la personne et vérifie les alertes. OSYR appelle son `tick()` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#tick}}), qui renvoie les avis à montrer et ne parle jamais. Jusqu'à la v0.72.0 cet appel avait lieu chaque minute. Maintenant le minuteur est armé pour l'heure à laquelle News dit en avoir besoin de nouveau : {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#next_due}} suit les mêmes règles que `tick` et donne cette heure, ou `None` quand News n'a rien à faire (pas de sources, ou ni alertes ni résumé quotidien choisis).

- **Alertes :** `ALERT_EVERY` (45 minutes) après la dernière vérification.
- **Résumé quotidien :** à son heure aujourd'hui, jamais avant le jour dont il part. Après un essai raté le suivant a lieu `READY_RETRY` (600 s) plus tard ; quand le résumé est prêt pour le jour, ou que les `READY_TRIES` (3) essais sont épuisés, l'heure suivante est celle du lendemain.
- La réponse n'est jamais dans le passé.

Le minuteur est armé par `next_wake` dans `remind.py` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py#next_wake}}, voir [[everyday-tools#timed]]) : le premier entre le prochain rappel d'Agenda et l'heure de News, jamais plus tard que `AGENDA_CAP` (12 heures) à partir de maintenant ni avant la minute suivante. Un News sans `next_due` revient à chaque minute.

## L'éditeur de diagrammes {#drawio}

Diagrammes garde chaque diagramme dans un fichier `.drawio`. Pour « ouvre-le que je le modifie », OSYR livre l'éditeur draw.io, hors ligne : {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} télécharge les fichiers web de la version (empreinte vérifiée) et **supprime** ce qui ne doit pas être là : servlets, services distants (OneDrive, plugins, PlantUML, pages d'export), modèles et toutes les langues sauf les sept d'OSYR. `PreConfig.js` et `PostConfig.js` désactivent tout service distant. L'éditeur est servi sur 127.0.0.1 par l'aide de l'application Diagrammes, avec une Content-Security-Policy qui ne le laisse rien charger d'autre.

La page de l'éditeur est affichée par une seconde copie d'OSYR Browser avec un profil et un dossier personnel à elle, jetés à la fin : rien du navigateur de la personne n'est lu ni écrit ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/diagrams/diagrams_editor.py#engine_command}}). L'aide de Diagrammes est son proxy et refuse tout autre site. Elle n'est lancée que dans un domaine Landlock (une clôture du noyau) qui la laisse se connecter en TCP au port de cette aide et nulle part ailleurs. Sans cette clôture, ou si quelqu'un d'autre pouvait changer le programme du navigateur, l'éditeur ne s'ouvre pas. La barre du navigateur est cachée tant que son seul onglet est celui de l'éditeur. Quand la mémoire manque, cette copie est arrêtée aussi tôt que les pages web (`ENGINE_OOM_ADJ`, 800 ; [[login-and-session#memory]]). Le navigateur écrit 0 pour son propre processus principal en démarrant ; avant de se fermer l'accès aux fichiers, le programme d'aide lance donc un petit programme (`place_engine`). Celui-ci redonne 800 à chaque processus de la personne qui exécute un programme du dossier du navigateur, quelques fois pendant que le moteur démarre, durant environ quatre minutes, puis se termine.

Un diagramme écrit en simples boîtes, sans dire de quel genre il est, devient un diagramme d'infrastructure quand ses boîtes sont nommées comme telles : `plain_infrastructure()` dans `diagrams_app.py` demande au moins trois types d'infrastructure différents, dont un mot qui ne veut rien dire d'autre (un pare-feu, un répartiteur de charge ou une boîte appelée DMZ). Routeur, commutateur ou nuage seuls ne comptent pas, car « Scie -> Routeur -> Ponceuse » est un organigramme. Les mots des types (`diagrams_kinds.py`) sont connus dans les sept langues, au singulier et au pluriel.

Lire ou trouver un PDF qui contient un formulaire (`pdf_is_form` dans `documents_app.py`, qui utilise le même examen que `osyr files`, avec un seul budget de 20 secondes pour tous les examens d'une requête) ajoute une indication : c'est un formulaire avec des cases à remplir, donc on n'écrit pas un nouveau document ; la voie est `osyr pdf form fields` et `osyr pdf form fill`. Avant, un modèle suivait l'indication pour copier un document, écrivait un nouveau `.odt` et disait que le formulaire était rempli.

## Garder la copie à jour {#sync}

Falken est développé dans son propre dépôt. {{file:scripts/falken-sync.sh}} copie la bibliothèque, l'hôte et les quinze applications qu'OSYR livre dans `usr/lib/falken`, refuse un dépôt avec des changements non validés, et écrit `VERSION` (commit et date). Le script dit de valider les deux ensemble. Ainsi les tests, le banc d'essai et la mise à jour fichier par fichier utilisent tous cet arbre tel qu'il est, pas un téléchargement.

## Comment c'est vérifié quand quelque chose ne va pas {#diag}

Quand une personne envoie un rapport de problème ([[diagnostics]]), {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}} dit comment les applications fonctionnent **sans jamais dire ce qu'elles contiennent**. Il a deux moitiés :

- `record` écrit une ligne dans `~/.local/state/osyr/apps.log` pour chaque appel que fait l'assistant : l'heure, l'application, la capacité, le code de résultat, les secondes, et, si l'application a planté, les noms de fichiers, les lignes et la sorte d'erreur. Jamais les arguments, le texte ni le message d'erreur, qui peuvent contenir un titre ou un nom de fichier.
- `collect` (lancé par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diag-apps}}) écrit la section `apps/` du rapport : pour chaque application installée, si elle démarre et combien de capacités elle a ; des comptes (notes, événements, morceaux, photos...) ; et quelques vérifications oui/non (un compte de mail configuré, LibreOffice présent). Jamais un nom, un titre, une adresse ni un mail. Le journal propre à l'hôte contient les mots de la personne, donc seuls ses champs fixes sont lus.

## Ce que cela ne fait pas {#limits}

- La confirmation de l'hôte protège contre l'*assistant* qui agirait de lui-même. La propre commande d'une personne dans un terminal passe par le même hôte et reçoit la même réponse `CONFIRM_REQUIRED`, mais `falkencli.py` n'y pose aucune question oui/non : la réponse en texte clair montre ce qui se passerait, et le jeton n'est que dans le champ `confirm` de la réponse `--json`.
- L'assistant ne lit ou n'agit dans une page d'OSYR Browser qu'avec le oui de la personne pour cette demande ; ouvrir une adresse n'en a pas besoin. Le lien distingue les programmes de la personne de ceux de l'assistant d'après ce que montre le noyau. Un programme de la personne elle-même qui imiterait le lanceur, le chat ou le coffre est hors de ce que cela protège.
- Une application est du code de confiance de l'image. L'hôte ne la met pas en bac à sable ; la règle est qu'elle fait ce qu'elle déclare.
- Le risque est déclaré par chaque application ; l'hôte le croit (sauf pour `risk_by_preview`, où c'est l'aperçu qui décide).
