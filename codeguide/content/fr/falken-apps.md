---
id: falken-apps
title: Les applications Falken
short: Applications Falken
summary: Notes, Agenda, Mail, le navigateur et les autres : comment une application déclare ses capacités, comment elles deviennent des commandes et des outils, qui est interrogé, les vues et l'annulation.
commit: 17149501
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

Le navigateur ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) est l'application la plus délicate. Le moteur est `cog` (WPE WebKit), démarré sans automatisation pour que les sites ne sachent pas qu'il est piloté. Chaque onglet est une fenêtre de l'espace de travail 2. L'assistant lit et agit par une **extension web** qui s'exécute à l'intérieur de chaque page, paquet {{dir:package/falken-browser-ext/}} (du code C ; `policy.c` est testé à part par `test_policy.c`). Les règles dans le code :

- Le processus de la page se connecte à un socket du dossier de la session, et le lien ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}}) connaît chaque page par le propre mot du noyau pour son processus (`SO_PEERCRED`), lié à son onglet, si bien qu'une page ne peut parler que pour elle-même.
- L'extension **refuse** les champs de mot de passe, de code à usage unique et de carte (`falken_sensitive`, `falken_card` dans `policy.h`) : elle ne renvoie jamais leurs valeurs, et les remplir est refusé. La personne les tape dans la fenêtre, ou le coffre de mots de passe les remplit ([[everyday-tools]]) après la clé de la personne, sur l'origine exacte, dans le cadre principal seulement.
- Quand le coffre ne trouve aucun mot de passe pour le site exact de la page, `browser.autofill` (`autofill` dans `browser_app.py`) répond `NO_ENTRY_FOR_SITE`. Si le coffre dit que des entrées sont enregistrées pour d'autres adresses (`near_count`), l'indice pour l'assistant ajoute seulement **combien** et que la personne peut les voir avec `osyr passwords list` dans un terminal ; les noms des sites ne sont pas donnés à l'assistant.
- Ouvrir une adresse utilise l'aperçu de la capacité (`falken/address`), pour que le système puisse interroger sur une adresse que la personne n'a pas tapée avant que quoi que ce soit parte.
- Écrire dans un champ compte comme `send` (le script de la page le lit aussitôt), sauf s'il s'agit de mots que la personne a tapés dans cette conversation.
- Un téléchargement va dans `~/Downloads` avec les règles de `browser_download.py` : http(s) seulement, un plafond de taille, un nouveau nom, jamais un fichier exécutable.
- cog est corrigé (`package/falken-browser-ext/cog/`, appliqués dans l'ordre depuis `external.mk`) : `0001` laisse le processus de page en bac à sable lire le dossier du lien ; `0002` et `0003` donnent à la fenêtre son titre et son adresse et font des fenêtres surgissantes d'une page des vues à part ; `0005` écrit le petit fichier que lit la barre d'onglets et ajoute les touches d'onglet ([[falken-apps#tabbar]]) ; `0006` ajoute Ctrl+T, le menu d'adresse pour un nouvel onglet ; `0007` marque un onglet qui garde un oui à un certificat, pour qu'il ne soit pas mis en veille ; `0008` à `0010` sont l'essentiel ([[falken-apps#basics]]) ; `0004` ajoute `--client-certificate-helper`. Quand un site demande un certificat client TLS, WebKit émet `authenticate` dans le processus propre de cog (le processus de la page n'est pas concerné) ; le correctif, par un crochet d'émission qui couvre chaque vue et chaque fenêtre surgissante, interroge l'assistant que le navigateur lui donne (celui du coffre de mots de passe, [[everyday-tools]]), une demande à la fois, et remet à WebKit le certificat qu'il répond, ou aucun (la poignée de main continue sans). Un oui est retenu pour cet hôte et ce port tant que le coffre reste déverrouillé ; un non ou toute autre réponse, dix minutes ; au plus cinq fenêtres par onglet, quels que soient l'hôte ou le port. Un cog sans correctif annule un tel chargement.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) est la touche Super+O : un petit menu où la personne tape une adresse ou des mots, puis lance `osyr browser open`, la même porte d'entrée que l'assistant (le navigateur qu'elle ouvre : [[falken-apps#routing]]). Quand elle a été lancée depuis une fenêtre du navigateur de Falken, elle fixe `OSYR_BROWSER_KEEP=cog`, et la barre d'onglets fait de même ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-tabbar}}) : ce qui y est tapé y reste. Avec sa seule option, `--new-tab` (Super+T, Ctrl+T dans une fenêtre du navigateur, le « + » de la barre d'onglets), le menu s'ouvre vide, sans rien d'aucune fenêtre, et ce qui est tapé s'ouvre dans un nouvel onglet (`osyr browser open --new-tab`).

### Un appel, une limite de temps {#call-time}

L'hôte laisse à une application 30 secondes pour répondre à une demande, et un seul appel au navigateur peut devoir attendre plusieurs fois : le lien, une fenêtre, une page, son lecteur. Les attentes qui ne font que regarder sont donc coupées 25 secondes après le début de l'appel (`CALL_WAIT`). Avant une action qui change une page ou le navigateur, `room` dans {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} vérifie que son attente entière se termine encore avant 28 secondes (`HARD_WAIT`). Sinon, rien n'est fait, et la réponse est celle que cette action donne déjà quand elle échoue sans effet, comme `PAGE_NOT_ANSWERING` ou `BROWSER_NOT_OPEN`.

`PAGE_NOT_READY` veut dire autre chose : l'action a été faite et sa page est encore en route, l'étape suivante est donc `browser.read`. `open`, `follow`, précédent, suivant et recharger répondent aussi cela quand le lecteur de pages du navigateur Falken n'a pas répondu à temps, sauf si le moteur s'est arrêté (`BROWSER_NOT_OPEN`). Et quand le manque de temps a raccourci l'attente d'une page, une page qui n'a pas changé n'est jamais donnée pour la nouvelle.

### Vers quel navigateur va une ouverture {#routing}

*Nouveau dans la v0.76.0.* Une fois Firefox installé, c'est lui « le navigateur » ([[the-box#other-browser-main]]), et
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} dirige chaque ouverture. Sans Firefox, avec `OSYR_BROWSER_KEEP=cog`, ou quand Firefox ne peut
pas être utilisé, le navigateur de Falken le fait comme avant.

| Qui ouvre, et quoi | Où cela va |
| --- | --- |
| n'importe qui, sans adresse ou avec seulement le nom de l'autre navigateur | Firefox est montré, démarré au besoin ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| la personne (Super+O, un lien d'un terminal, `osyr browser open`, le bouton d'une vue), une adresse | le `--open` du lanceur ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}), dans les deux états du réglage ci-dessous |
| l'assistant, une adresse, réglage activé | Firefox, par les outils ; démarré d'abord sans adresse s'il est fermé ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), et un onglet restauré n'est jamais écrasé |
| l'assistant, une adresse, réglage désactivé | le navigateur de Falken : Firefox ne reçoit aucune adresse de l'assistant |

Une commande compte comme venant de l'assistant quand les variables d'environnement du chat sont fixées, sauf si elle vient
du bouton d'une vue. Si l'ouverture de la personne atteint un Firefox en marche à qui l'adresse ne peut pas être donnée, le
résultat le dit (`delivered: false`).

**Rester là où est la personne.** Quand la personne a parlé ou tapé depuis une autre fenêtre ([[voice-anywhere#away]]), le chat fixe `FALKEN_STAY=1` dans l'environnement de l'application. `quiet()` dans {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} fait alors que `open`, `tabs` et `follow --new-tab` placent un onglet nouveau ou changé dans l'espace de travail 2 sans déplacer la personne (`switch=False`), et le résultat le dit (`STAY_HINT`). Un appel avec `screen` vrai (la personne a demandé à le voir) la déplace comme avant. Pour Firefox, OSYR ne peut pas savoir si Firefox a déplacé l'écran lui-même, et l'indice dit de ne pas affirmer que la personne est restée. Un changement d'onglet de Firefox que Firefox n'a pas fait échoue avec `FIREFOX_NO_SWITCH` au lieu de dire fait.

**Où est la fenêtre du navigateur** (v0.72.0). `browser open` et `browser tabs` ajoutent aux données de leur résultat la place de la fenêtre affichée : `desktop`, `screen` et `desktop_shown`, lus dans sway par {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (via `desks.where_pid`, [[the-box#desktops]] ; de plusieurs fenêtres d'un processus, celle regardée en dernier). Un nouvel onglet de cog est mis sur le bureau 2 par une règle de sway, donc après un open ou un changement la fenêtre est relue jusqu'à `PLACE_SETTLE` (1 s) jusqu'à ce qu'elle y soit, et la place dite est celle où elle reste. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#with_place}} le fait pour les résultats de `tabs`. Sans sway, sans fenêtre encore, ou avec un onglet derrière celui qui est affiché, les champs sont omis. La raison est une vraie conversation du 22 déc. 2026 qui a demandé six fois « où est le navigateur ? » sans recevoir un mot sur les bureaux.

**Où se trouve la personne.** La fenêtre n'a pas de barre à elle : la plateforme Wayland de cog garde le titre « Cog » pour toujours, si bien qu'un deuxième correctif de cog ({{file:package/falken-browser-ext/cog/0002-window-title-and-address.patch}}, appliqué depuis `external.mk` comme le premier) fixe le titre de chaque fenêtre `falken-browser.*` à partir de la vue elle-même : `<site> | <titre de la page>`. Le site est l'hôte de l'adresse du moteur lui-même, toujours en premier (un hôte long est coupé par la gauche, pour que sa fin reste), suivi de « (not secure) » pour du http simple ; le titre de la page est normalisé et réduit à des lettres, des chiffres et une ponctuation simple, puis coupé à 60 caractères, pour qu'une page ne puisse imiter ni le site ni le séparateur. Une vue sans adresse web dit « (no site) ». La barre d'onglets propre du navigateur ([[falken-apps#tabbar]]) montre ce titre pour chaque onglet, et sway dessine la barre de titre ; seule une page en plein écran DOM les cache. Précédent, suivant et recharger sont les touches de cog (Alt+Gauche, Alt+Droite, F5). Le correctif ajoute Ctrl+L, qui lance `osyr-web-prompt` avec l'identifiant de la fenêtre et l'adresse du moteur dans son environnement : l'étiquette du menu est le site (« (not secure) » après http), l'adresse entière est le premier élément du menu sur son entrée standard (jamais sur une ligne de commande), et ce qui est tapé s'ouvre dans l'onglet de cette fenêtre. Le code du titre est compilé à part par `tests/browser_cases.py` (`tests/data/cog_title_test.c`).

**Les fenêtres qu'une page ouvre.** cog chargeait chaque nouvelle fenêtre demandée par une page dans la vue de la page elle-même, ce qui casse les fenêtres de connexion : la dernière page de Google envoie sa réponse à `window.opener`, et il n'y en avait pas. Un troisième correctif ({{file:package/falken-browser-ext/cog/0003-page-opened-windows-as-related-views.patch}}) répond au signal `create` de WebKit dans la plateforme Wayland de cog : une fenêtre ouverte par le script d'une page devient une vue à elle, faite avec `related-view` (la session, les réglages, les filtres de contenu et les règles de l'ouvreur), montrée au premier plan dans la même fenêtre, parce qu'une fenêtre surgissante doit vivre dans le processus de son ouvreur et que chaque onglet est un cog avec une fenêtre. Chaque vue a son propre exportable ; les images d'une vue qui n'est pas montrée sont rendues aussitôt, et un exportable n'est libéré que lorsque WebKit et le compositeur en ont tous deux fini. `window.close()`, Ctrl+W ou la fermeture de la fenêtre montre de nouveau l'ouvreur. Aucune fenêtre ne s'ouvre sans un clic ou une touche de la personne, 3 au plus par onglet, une fenêtre surgissante refuse toute permission, et un lien `target=_blank` se charge toujours sur place (un formulaire `target=_blank` ouvre une fenêtre surgissante, si bien que son POST arrive). Une nouvelle vue reste cachée jusqu'à ce qu'elle soit prête à être montrée ; une vue qui ne l'est pas au bout de 5 secondes est fermée. Les vues sont prévenues quand elles sont cachées, si bien que `document.visibilityState` est vrai et que le `hello` du lecteur dit `shown` : `browser_app.pages()` met en premier la page que le moteur montre, et l'assistant agit sur la fenêtre surgissante tant qu'elle est là. Le titre, les touches, précédent, suivant et recharger suivent la vue montrée ; une adresse ouverte par la télécommande de cog ferme d'abord les fenêtres surgissantes. Une vue qui passe au premier plan reçoit un tampon uni jusqu'à ce qu'elle s'affiche ; un onglet dont la page se ferme elle-même ferme ses fenêtres surgissantes et prend fin. `tests/browser_cases.py` lit le correctif ; le contrôle vm `browser-popup` lance une fenêtre surgissante qui parle à son ouvreur.

### Sélectionner, le presse-papiers, envoyer des fichiers {#basics}

Trois correctifs font faire à cog ce que fait tout navigateur.
`0008` ({{file:package/falken-browser-ext/cog/0008-pointer-buttons-and-modifiers.patch}}) met les boutons enfoncés et les modificateurs du clavier dans chaque événement du pointeur (l'original
comparait le bouton à de mauvais nombres, si bien qu'un glisser ne sélectionnait jamais de texte) et prend la position
du pointeur dans son événement d'entrée. `0009` ({{file:package/falken-browser-ext/cog/0009-desktop-clipboard.patch}}) relie la page au presse-papiers du bureau (le `wl_data_device`
de Wayland) : le presse-papiers propre à WebKit est une table dans le processus de cog, gardée vide. Au Ctrl+V de la
personne, cog lit le presse-papiers du bureau et l'envoie à l'extension web comme message utilisateur ; l'extension
(`on_user_message` dans `extension.c`) donne à l'élément qui a le focus un événement `paste` avec le texte, ou une
image PNG comme fichier. Une page ne peut **écrire** dans le presse-papiers que par suite du propre clic, d'Entrée, d'Espace ou de la touche de copie de la personne dans l'onglet affiché, et seule la première écriture qui atteint cog dans les 10 secondes de ce geste sort (avant le 21 décembre 2026 cog attendait une seconde, et le bouton « copier » d'une page chargée disait « copié » alors que rien ne sortait). La copie n'est que du texte, d'au plus 100 000 caractères, et montre un avis de bureau « Copied from <site> » sans rien du contenu. Le `browser press` de l'assistant ne compte jamais comme un geste de la personne. Un script de la page, seul, ne le lit jamais. WPE WebKit n'exécute
Ctrl+C et Ctrl+A que dans les champs, donc après ces touches l'extension dit si cog doit lancer le Copier ou le Tout
sélectionner du moteur lui-même. `0010` ({{file:package/falken-browser-ext/cog/0010-file-chooser.patch}}) répond au bouton de fichier d'une page par `osyr-file-pick` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-file-pick}}), un
menu à l'apparence de la personne. Il liste le dossier personnel et les disques USB, jamais de noms cachés ni les
lieux que nomme `zones.hidden()`, et montre le chemin complet de chaque fichier avant qu'il parte. Il imprime les
chemins choisis, et cog ne donne à la page que des fichiers ordinaires. Le journal du moteur dit ce qui s'est passé en
mots fixes, jamais de contenu ni de noms. Le monde isolé de l'extension est dans chaque cadre, donc un collage va au
cadre qui a le focus, quel que soit son site ; une touche tenue colle une seule fois. Une case cochée, un choix fait
ou un fichier donné marquent l'onglet « typed », qui n'est donc pas mis en veille ([[falken-apps#tabbar]]).

### Ce que le navigateur demande {#browser-asks}

Le navigateur décide du risque d'un appui ou d'un lien d'après ce que l'élément de la page dit de lui-même ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}).

- **Seulement les mots de l'élément lui-même** : son texte, `aria-label`, `aria-labelledby`, `title` et le `alt` d'une image qu'il contient (`own` dans `reader.js`), jamais le titre de la page. `words_risk` les compare à des listes de mots dans les sept langues d'OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), sans tenir compte des majuscules, des accents, des caractères invisibles ni des lettres d'aspect semblable. `judged_words` ajoute à la question les mots qui ont décidé quand ce ne sont pas ceux qu'on voit.
- **Boutons et liens diffèrent.** Sur un bouton, un mot compte où qu'il soit. Un lien sert surtout à naviguer : là, il ne compte que comme l'action du libellé (au début, ou au début d'une de ses parties ; en allemand aussi à la fin). Certains libellés entiers sont anodins, comme « continue reading » (continuer la lecture) ou le « accept all » d'une bannière de cookies (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Formulaires.** Un champ de carte ou une adresse de paiement est `spend`. Tout autre formulaire qui envoie est `send`, sauf un `get` vers le même site sans champ sensible, jugé par les mots de son bouton. Un bouton sans aucun de ces mots est `modify`.
- **Les liens aussi par leur adresse.** `path_risk` cherche des mots comme delete, logout, confirm ou subscribe dans le chemin, dans une route après `#` et dans des valeurs comme `action=` (`PATH_WORDS`). `follow` demande alors, en montrant l'adresse.
- **Dans Firefox on demande davantage**, parce que les comptes de la personne y sont connectés ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#on_firefox}}) : chaque appui, chaque case ou choix d'un formulaire, et chaque changement ou fermeture d'onglet ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}).
- **Les numéros d'onglet** sont ceux de la dernière liste montrée à l'assistant : si les onglets ont changé, `switch` et `close` répondent `TABS_CHANGED` et rien n'est fait.

Des listes de mots restent des mots, pas de la compréhension : un bouton nommé autrement est un simple bouton. Ce que le chat demande sur les adresses web après la lecture d'une page dans Firefox est dans [[assistant#after-firefox]].

## L'autre navigateur, Firefox {#firefox}

L'assistant peut aussi travailler dans l'autre navigateur (le Firefox de Mozilla, [[the-box#other-browser]]), mais seulement quand la personne l'active. Le réglage est `browser.engine.firefox`, désactivé par défaut, gardé dans `~/.local/share/falken/browser/engine.conf` (un dossier que ni la boîte ni les outils de fichiers ne voient). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#firefox_on}} ne le tient pour activé que si ce fichier est un fichier ordinaire de la personne elle-même que personne d'autre ne peut écrire, de 4 096 octets au plus, et si la dernière ligne sur ce réglage dit `on`. La personne le change avec `osyr browser engine firefox on` ou `off` ; `osyr browser engine` seul montre l'état. Cette commande est à elle seule : `falkencli.py` répond `USER_ONLY` quand elle arrive avec `--json` ou sans terminal, et `osyr-chat` refuse tout mot en plus après `browser engine` ([[assistant]]), car une page pourrait convaincre l'assistant d'élargir sa propre portée. Avec le réglage désactivé, les outils de l'assistant ne touchent pas à Firefox et fonctionnent comme avant ; la seule chose qui reste est qu'une adresse ouverte par la personne atteint un Firefox en marche ([[falken-apps#person-open]]).

- **L'extension** est dans {{dir:package/falken-browser-ext/firefox/src/}} : id `falken-browser@osyr.org`, pas de fenêtres privées, un script d'arrière-plan qui garde ouvert un port natif et un port par page. Dans chaque page à adresse http(s) (le cadre principal seulement) s'exécutent `policy.js` (un portage de `policy.c`, donc les mêmes champs de mot de passe, de code et de carte sont refusés), `reader.js` (le même fichier que celui de l'extension de cog) et `content.js`. `rules.js` garde les vérifications sous forme de fonctions simples pour que les tests puissent les exécuter. `firefox/pack.py` les emballe dans un seul fichier, `/usr/share/osyr/firefox/falken-browser.xpi`, que la politique de l'autre navigateur installe ([[the-box#other-browser]]). Une page que Firefox garde pour « précédent » lâche son port (`pagehide`) et se relie quand elle est montrée (`pageshow`), si bien qu'un onglet n'a jamais un second document muet. Le `create` de l'arrière-plan met le nouvel onglet devant et répond si Firefox dit qu'il est devant ; sinon `browser open` le dit (`FX_BEHIND`). L'ouverture lit le nouvel onglet par son id ; la lecture suivante dit qu'elle montre l'onglet à l'écran (`FX_READ_NOT_NEW`), et les éléments numérotés restent liés au dernier document lu (`NO_SUCH_ITEM`, « lisez à nouveau »). Comme cette fenêtre de bienvenue est désactivée, un nouvel onglet passe normalement devant ; les indices « reste derrière » servent de secours pour toute autre fenêtre propre du navigateur.
- **L'hôte natif**, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}}, est lancé par Firefox lui-même grâce au manifeste {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, qui n'autorise que cette extension. Il n'écoute nulle part : il se connecte vers l'extérieur au lien et relaie un message JSON dans chaque sens. Tout ce que l'extension envoie est traité comme non fiable : seuls passent une forme connue, une réponse à une demande encore en attente ou une liste de documents, et les adresses doivent être http(s).
- **Le lien** reçoit une troisième socket, `engine.sock`, dans le même dossier privé que les autres. `host_peer` n'accepte un processus que s'il a l'identifiant d'utilisateur de la personne, s'il est le Python du système exécutant exactement le fichier de l'hôte avec le manifeste et l'id de l'extension comme arguments, et si son parent est le Firefox de la personne : un programme dans `/home/.osyr/firefox` que seul le compte de l'installateur possède, lancé avec exactement les arguments que donne le lanceur. Le fichier `firefox` de Mozilla est un petit stub qui devient `firefox-bin` dans le même processus ; `firefox_launched_as` accepte donc le programme tel quel, ou le stub à côté de son `firefox-bin`. Une page de Firefox est connue sous le nom `fx.<onglet>.<document>`, son onglet sous `f<numéro>`, et le lien masque ce que le coffre a rempli comme pour cog. Tant que le réglage est désactivé, le même hôte n'est accepté que pour ouvrir des adresses ([[falken-apps#person-open]]).
- **Quel navigateur.** Le lien suit les événements de fenêtre de sway (`Link.focus_event`) pour savoir quelle fenêtre de navigateur la personne a regardée en dernier. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#in_use}} choisit le navigateur une fois par appel d'outil : Firefox quand c'est le dernier regardé, cog quand c'était cog et qu'il a un onglet, sinon celui qui a un onglet : cog d'abord, ou Firefox d'abord une fois qu'il est « le navigateur » (v0.76.0). Un appel marqué `OSYR_BROWSER_KEEP=cog` obtient toujours cog. La règle qui commande est dans {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}} : seules deux choses signifient cog, le réglage désactivé, ou aucun hôte connecté alors que Firefox n'était pas le dernier regardé. Tout le reste (une réponse lente, occupée ou illisible, ou Firefox regardé en dernier sans hôte) échoue avec un code comme `PAGE_NOT_ANSWERING`, et l'outil **ne se rabat jamais sur cog**. Firefox au premier plan sans page d'une fenêtre normale donne `OTHER_BROWSER_NO_PAGE`. Le premier appel d'outil lance le lien et l'attend jusqu'à 30 secondes (`LINK_WAIT`), ramenées à ce qui reste à cet appel ([[falken-apps#call-time]]), mais cesse d'attendre dès qu'il répond ; si le lien démarre encore quand le temps est écoulé, la réponse est `PAGE_NOT_ANSWERING`, et non « le lien n'a pas démarré ».
- **Les noms.** `browser open` avec seulement le nom d'un navigateur n'est pas une recherche web : `browser_name_only` répond `OTHER_BROWSER` pour Firefox et `NOT_ON_OSYR` pour Chrome, Edge ou Safari, et l'indice dit de l'ouvrir avec `app run Other browser`. Avec plus de mots (« firefox download »), c'est toujours une recherche. Une fois Firefox devenu « le navigateur » (v0.76.0), son nom seul montre Firefox à la place ([[falken-apps#routing]]).
- **Le réglage appartient à la personne.** `osyr browser engine firefox on|off` est refusé à un programme (pas de terminal). Dans le chat, l'assistant peut le demander, et la personne répond à une question dont OSYR fixe les mots ([[assistant#tools]]) ; seul son oui écrit le réglage.
- **Le lien dit ce qu'il a fait ; l'hôte ne fait que le consigner.** Nouveau dans la v0.72.0. Un lien qui accepte un hôte lui envoie la ligne `{"linked": true}` (`HOST_LINKED`), et un qui le refuse, `{"refused": WHY}` avec un mot fixe (`refuse_word` ; `second_browser`, le seul refus que rencontre désormais le Firefox propre de la personne). L'hôte ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#link_word}}, `Host.read_link`) consigne `linked` quand il entend `{"linked": true}` ou la première requête du lien, `refused` avec la raison (comme `link_second_browser` ; une fois, jusqu'à ce qu'un lien reprenne l'hôte) quand il entend un refus, et un lien qui se ferme aussitôt sans rien dire (le lien qui redémarre, un programme qui n'est pas le lien) comme un seul `dropped` avec `link_closed`, jamais comme un refus. Avant, l'hôte consignait `linked` et `unlinked` toutes les deux secondes quand le réglage était éteint, puis un seul `unlinked` avec `refused`.
- **Le coffre remplit là aussi**, avec le réglage activé, par la touche de la personne dans la fenêtre du coffre, seulement dans l'onglet actif de la fenêtre normale de Firefox regardée en dernier, son document de premier niveau, et seulement une entrée de l'origine exacte de cet onglet ([[everyday-tools#passwords]]). Le mot de passe va du coffre au lien, à l'hôte, à l'arrière-plan, au script de la page et au champ, en mémoire seulement ; le chemin `fill` du lien et l'hôte font passer les refus comme des codes et masquent chaque réponse. L'origine est vérifiée trois fois avec des faits frais : par le coffre, par l'arrière-plan de l'extension (`tabs.get` : actif, non privé, dans la dernière fenêtre normale ayant eu le focus) et par le script de la page. Une fenêtre privée n'est jamais listée, lue ni remplie : avec une au premier plan, le coffre refuse. Après un remplissage, les mêmes règles que sur cog s'appliquent (le même lecteur, le même masquage, la même question d'envoi). Quand la fenêtre propre du coffre est devant (Super+P), le remplissage vise la fenêtre qui avait le focus juste avant, et un refus porte désormais un mot court qui dit quelle vérification a refusé, seulement dans `passwords.log`. Nouveau dans la v0.72.0 : la fenêtre que suit le remplissage n'est cherchée que dans l'espace de travail de la fenêtre propre du coffre, et seulement si cette fenêtre est vraiment celle du coffre ; et un lien qui n'est pas celui d'OSYR donne le refus `LINK_NOT_OURS`, jamais « le navigateur n'est pas ouvert » (détails dans [[everyday-tools#passwords]]).
- **Pour l'outil `front` seulement**, `browser tabs` ajoute `engine`, `firefox` et `looked_pid` quand le chat fixe `FALKEN_FRONT=1`, et le chat les retire avant que quoi que ce soit n'atteigne le modèle ([[voice-anywhere#front-tool]]).

### Une adresse que la personne ouvre : « person-open » {#person-open}

*Nouveau dans la v0.76.0.* Avec le réglage désactivé, le lien refusait l'hôte de Firefox. Il l'accepte désormais
**seulement pour ouvrir** ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#OpenOnlyHost}}), pour qu'une adresse ouverte par la personne puisse devenir
un nouvel onglet dans le Firefox déjà en marche. Cet hôte d'ouverture est tenu à part (`Link.opener`, jamais `Link.host`) :
toute autre demande répond comme s'il n'y avait pas d'hôte, on ne peut lui demander que de créer un onglet, et de ce qu'il
envoie seule la réponse à cette demande est lue, gardée comme ok ou comme l'un d'une liste fixe de codes (`OPEN_CODES`).
Les autres lignes, comme les listes de pages de l'extension avec leurs adresses, sont jetées sans être analysées. Il ne
maintient pas le lien en marche. Quand le réglage change, l'hôte est lâché et se reconnecte dans l'autre mode.

La demande (`{"op": "firefox", "tabs": "person-open", "url": ...}` sur `control.sock`) n'est servie, dans les deux états
du réglage, qu'au lanceur de l'autre navigateur ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}) : même utilisateur, le Python du
système, la ligne de commande exacte du lanceur avec cette adresse même, et aucune session de chat dans son environnement.
Tout autre reçoit `NOT_THE_LAUNCHER`. Viennent ensuite une limite de `OPENS_MAX` (8) ouvertures en `OPENS_WINDOW` (10)
secondes (`TOO_MANY`), la règle d'adresse propre au lien (`BAD_ADDRESS`), et `HOST_GONE` quand aucun hôte n'est connecté
(le lanceur redemande, ce qui n'est pas compté deux fois). Un programme du même utilisateur pourrait imiter le lanceur ou
simplement l'exécuter : il obtient une adresse ouverte, comme quand Firefox est fermé, et rien de Firefox.

## La barre d'onglets propre du navigateur {#tabbar}

La disposition en onglets de sway ne pouvait montrer que des titres de fenêtres, et elle ne distinguait pas une fenêtre de connexion d'une page. Le navigateur
a donc une barre d'onglets à lui. La conception et les raisons sont dans `docs/BROWSER-PLAN.md`, section 14. Elle a quatre parties.

**Les fenêtres.** L'espace de travail 2 montre une seule fenêtre du navigateur, l'onglet affiché. Les autres onglets attendent dans le *scratchpad* de sway (une
étagère cachée pour les fenêtres flottantes). `show_command` dans
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_command}} construit l'unique commande sway qui affiche un onglet
et cache le précédent ; la barre construit la même commande à partir du même arbre, et un test les compare. Sway n'a plus
de règle pour les fenêtres `falken-browser.*`, parce que n'importe quel programme peut donner cet identifiant d'application à sa fenêtre. Une fenêtre
compte comme l'onglet `t<N>` seulement quand l'identifiant de processus que sway tire de la prise Wayland est celui du moteur que
l'application a lancé pour cet onglet, et l'application elle-même déplace la fenêtre de son moteur vers l'espace de travail 2.

**La barre** ({{dir:package/falken-tabbar/}}, en C, construite par {{file:package/falken-tabbar/falken-tabbar.mk}}) est une surface Wayland *layer-shell* : une bande
que le compositeur réserve en haut de l'écran, sur la couche du bas pour que la fenêtre du coffre reste au-dessus, sans focus clavier. Elle est dessinée avec cairo et pango sur la sortie de l'espace de travail 2, seulement quand cet espace montre un
onglet du navigateur. La rangée 1 a un onglet par fenêtre, dans l'ordre où elles ont été ouvertes : une pastille colorée avec la première lettre du
site (ou son icône), le site en gras et le titre de la page en italique. Des mots comme « Popup », « not secure » et
« not loaded » sont dessinés par la barre sur des étiquettes colorées ; une page ne peut pas les dessiner. La rangée 2 est facultative et montre l'adresse de la
page affichée. Un clic gauche affiche un onglet, le bouton du milieu le ferme et le bouton droit l'épingle (tenu 600 ms, il met l'onglet en veille). Après les onglets, la barre dessine un bouton « + » (deux traits, pas une lettre) dans une place que la disposition lui réserve : aucun onglet ne peut le couvrir ni le déplacer ; un clic gauche lance `osyr-web-prompt --new-tab`. `sway.c` lit
l'arbre de sway, `strip.c` ordonne les onglets, `text.c` coupe et nettoie chaque texte. Ses mots viennent de deux endroits : le titre de la
fenêtre (correctif `0002`) et un petit fichier que le cog corrigé écrit pour l'onglet affiché, `$XDG_RUNTIME_DIR/falken/browser-bar/t<N>`
(correctif `0005` : le pid du moteur, si la vue est une page ou une fenêtre surgissante, et l'adresse qu'elle a validée). La barre
lit les deux comme des octets d'un inconnu : ASCII imprimable seulement, des limites de taille, une requête coupée en `?…`, et les lettres qui ressemblent à un
crochet ou à une barre retirées (une seule liste, `lookalike.h`, partagée avec le code du titre). Elle n'ouvre ni n'exécute jamais ce qu'elle lit.
`/usr/lib/osyr/osyr-tabbar` la lance depuis la config de sway dans l'apparence de la personne et la maintient en marche ; ses erreurs vont dans
`browser-bar.err` dans le dossier d'état de Falken. Le rapport de problème compte ses lignes (`ERR_FILES` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}}) et copie celles qui ont exactement la forme des messages fixes de la barre (`bar_steps` : une heure, une phrase fixe, des numéros d'onglet et de sortie ; aucun appel de la barre n'enregistre une adresse ni un titre) ; les autres lignes du fichier, comme le traceback d'un programme que la barre a lancé, sont seulement comptées.

**Les touches.** `falken-tabbar --send WORD` (`left`, `right`, `next`, `prev`, `address`, `pin`, `1` à `9`) fonctionne que la barre tourne ou non.
La config de sway ([[desktop]]) lui lie Super+Gauche et Super+Droite (avec le simple focus en
secours), Super+Maj+O montre ou cache la rangée 2 et Super+Maj+P épingle l'onglet affiché. Dans la fenêtre du navigateur,
le correctif `0005` ajoute Ctrl+Tab, Ctrl+Maj+Tab, Ctrl+PgPréc, Ctrl+PgSuiv et Alt+1 à Alt+9 (le neuvième est le dernier onglet). Super+T, et Ctrl+T dans la fenêtre (correctif `0006`, qui retire de l'environnement du menu l'identifiant et l'adresse de la fenêtre), ouvrent le menu vide pour un nouvel onglet.

**Onglets épinglés, onglets non chargés, restauration.** Les onglets de la personne sont gardés dans `strip.json` dans le dossier de données du navigateur
(`~/.local/share/falken/browser/`, caché de la boîte et des pages). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_strip.py}} le lit et l'écrit
comme un fichier d'un inconnu (taille plafonnée, un fichier de mauvaise forme est mis de côté sous le nom `strip.json.damaged-N`, chaque emplacement vérifié
séparément). Les onglets épinglés viennent d'abord et gardent l'adresse qu'ils avaient quand ils ont été épinglés. Au début d'une session, chaque emplacement
revient **non chargé** : les épinglés, puis au plus `RESTORE_MAX` (30) autres. Un onglet non chargé n'a pas de processus
et n'utilise pas de mémoire jusqu'à ce que la personne clique dessus ou y aille avec les touches. Le programme pour cela est
{{file:board/osyr/rootfs-overlay/usr/bin/falken-tabs}} (`list`, `pin`, `unpin`, `load`, `drop`, `sync`) ; il est **à la personne seule**.
Il refuse de tourner avec les marques de l'assistant (`USER_ONLY`), et le garde du shell refuse toute ligne qui nomme
`falken-tabs`, `falken-tabbar`, `browser_strip` ou `browser_icon` ([[guards]]). La liste d'onglets, les outils et les
réponses de l'assistant ne changent pas : il ne voit que les onglets ouverts, et « le deuxième onglet » les compte dans l'ordre où ils ont été ouverts.
Le fichier garde une requête (une page restaurée en a besoin) mais jamais un fragment, ne garde que les onglets épinglés tant que l'historique
est en pause, et `history_clear` oublie les autres.

**Onglets en veille.** Un onglet coûte de 160 à 600 Mo, et le portable fait aussi tourner le modèle. Toutes les 5 secondes, la barre lit les chiffres de mémoire du noyau lui-même, `/proc/meminfo` et le fichier de pression `/proc/pressure/memory` (sans root). {{file:package/falken-tabbar/src/mem.c}} décide si la mémoire **manque** : beaucoup d'attente pour la mémoire, peu de mémoire disponible avec peu de swap libre, ou le swap presque plein avec peu de mémoire. Elle manque jusqu'à ce que tous les chiffres « assez » soient de nouveau atteints, si bien que l'état ne bascule pas sans cesse à une limite. Tant qu'elle manque, la barre lance `falken-tabs sleep --auto`, au plus une fois toutes les 30 secondes et jamais juste après un changement d'onglet. Sous le verrou de l'application, `falken-tabs` choisit l'onglet ouvert qui est resté le plus longtemps sans être affiché. Il sait quand chaque onglet a été affiché pour la dernière fois grâce à un fichier que la barre écrit, `browser-bar/shown`. Il arrête le moteur de cet onglet par le pid que l'application a enregistré et vérifié, jamais par son nom. L'emplacement reste dans la barre, marqué « asleep », et le choisir le recharge. Certains onglets ne sont jamais choisis :

- l'onglet affiché, et un onglet affiché dans les 5 dernières minutes ;
- l'onglet courant de l'assistant ;
- un onglet dont le cog écrit `keep` dans son fichier (correctif `0005`) : du son joue, du travail non envoyé depuis son dernier chargement (une touche tapée, ou une case cochée, un choix ou un fichier donné, que l'extension web ou le correctif `0010` signale à cog), une fenêtre de connexion est ouverte, ou un oui à un certificat est gardé (correctif `0007`).

Un onglet en veille perd ce qui ne vivait que dans son processus : les cookies de session, `sessionStorage`, la position de défilement et une page atteinte en envoyant un formulaire. L'aide le dit. La personne peut mettre un onglet en veille à la main (le bouton droit tenu), sauf un onglet avec du travail non envoyé ou une fenêtre de connexion ouverte (une notification dit pourquoi), et `falken-tabs sleep off|on|status` coupe ou rétablit le tout. Comme la liste de l'assistant est celle des moteurs en marche, un onglet en veille n'est pas un onglet pour lui, et sa prochaine action numérotée après un tel changement est refusée avec « The page changed ». Chaque mise en veille laisse une ligne dans `browser-bar.err`, avec seulement des nombres et des mots fixes.

**Icônes des sites.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_icon.py}} récupère `https://<site>/favicon.ico` pour un site qu'un onglet
a validé, jamais la barre. Un travailleur lancé par `falken-tabs sync` le récupère sans cookie, vers des adresses publiques seulement (le
nom est résolu une fois et cette adresse est utilisée), avec une limite de taille, de temps et de redirections, et rien du tout tant qu'un
mandataire est réglé ou que l'historique est en pause. L'image est décodée dans `bubblewrap` sans réseau (ICO, PNG, GIF, JPEG ou
WebP seulement) en exactement 4096 octets de 32x32 pixels, et gardée en cache dans le dossier de données (500 au plus, récupérée de nouveau après une
semaine). La barre ne dessine qu'un fichier de cette taille exacte, et seulement quand l'origine qu'elle dessine est celle de l'onglet.

**Les dossiers privés.** Les dossiers propres au navigateur sont créés et vérifiés par `private_dir`, l'un dans `browser_app.py` et l'autre dans `browser_icon.py` : un dossier qui est un lien est refusé, et il n'est ouvert qu'à son propriétaire (mode 0700). Depuis la v0.75.0, chaque dossier manquant sur le chemin est aussi créé avec ce mode ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}). Le `os.makedirs` de Python ne donne le mode qu'au dernier dossier : la première fois que le navigateur créait `~/.local/share/falken`, ce dossier restait donc ouvert aux autres comptes jusqu'au démarrage suivant.

**Un correctif dans l'affichage.** {{dir:board/osyr/patches/wpebackend-fdo/}} contient un correctif de WPEBackend-fdo, la bibliothèque qui donne son affichage au processus web
du moteur, appliqué depuis `external.mk`. Sans lui, un processus web réutilisé après une navigation vers un autre site était coupé de l'affichage et l'onglet ne montrait aucune nouvelle page.

**Quand la mémoire manque.** Les pages web sont terminées en premier ([[login-and-session#memory]]).
`browser_app.start_engine` lance le moteur de chaque onglet à 800, une valeur dont héritent les processus de WebKit,
et, quand le gestionnaire d'utilisateur de la personne tourne, dans un scope à lui (`systemd-run --user --scope` dans
`osyr-web.slice`, `OOMPolicy=kill`) : systemd-oomd ou le noyau terminent ainsi un onglet entier, jamais une moitié. La
barre lance aussi `falken-tabs sync` quand l'onglet affiché change, et `order_for_memory` passe à 900 les onglets qui
ne sont pas affichés. Un onglet terminé ainsi est un plantage pour la bande : il reste, non chargé. Quand la mémoire
manquait (`memory_short` : le compte des terminations du noyau faute de mémoire a monté, ou la pression mémoire est
forte), la personne voit un avis, « A page was closed to free memory », et le journal de la barre reçoit une ligne.
Le moteur de l'éditeur de diagrammes démarre lui aussi à 800.

`--expand-environment=no` empêche systemd-run de remplacer `${NAME}` dans l'adresse de la page par l'environnement de la personne. Un petit shell écrit un octet dans un tube une fois la portée faite, si bien qu'un moteur qui s'arrête aussitôt n'est pas pris pour un refus ; un vrai refus relance l'onglet sans portée. Les processus de l'onglet sont lus dans le `cgroup.procs` de sa portée, et ceux qui ne peuvent pas être déplacés parce qu'ils ne sont pas à la personne (non vidables) sont comptés dans le journal de la barre.

Les tests : `tests/browser_strip_cases.py`, `tests/memorder_cases.py`, `tests/browser_icon_cases.py`, `tests/tabbar_headless.py` (le sway de l'image,
sans écran, avec la barre), les tests en C dans {{dir:package/falken-tabbar/src/}} et les vérifications `[browser-bar]` et `[browser-tabs]`
de la suite `vm` ([[tests-and-bench]]).

## News : être appelé à l'heure {#news}

News ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/}}) a du travail à faire sans que personne ne le demande : il prépare le résumé quotidien à l'heure choisie par la personne et vérifie les alertes. OSYR appelle son `tick()` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#tick}}), qui renvoie les avis à montrer et ne parle jamais. Jusqu'à la v0.72.0 cet appel avait lieu chaque minute. Maintenant le minuteur est armé pour l'heure à laquelle News dit en avoir besoin de nouveau : {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#next_due}} suit les mêmes règles que `tick` et donne cette heure, ou `None` quand News n'a rien à faire (pas de sources, ou ni alertes ni résumé quotidien choisis).

- **Alertes :** `ALERT_EVERY` (45 minutes) après la dernière vérification.
- **Résumé quotidien :** à son heure aujourd'hui, jamais avant le jour dont il part. Après un essai raté le suivant a lieu `READY_RETRY` (600 s) plus tard ; quand le résumé est prêt pour le jour, ou que les `READY_TRIES` (3) essais sont épuisés, l'heure suivante est celle du lendemain.
- La réponse n'est jamais dans le passé.

Le minuteur est armé par `next_wake` dans `remind.py` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py#next_wake}}, voir [[everyday-tools#timed]]) : le premier entre le prochain rappel d'Agenda et l'heure de News, jamais plus tard que `AGENDA_CAP` (12 heures) à partir de maintenant ni avant la minute suivante. Un News sans `next_due` revient à chaque minute.

## L'éditeur de diagrammes {#drawio}

Diagrammes garde chaque diagramme dans un fichier `.drawio`. Pour « ouvre-le que je le modifie », OSYR livre l'éditeur draw.io, hors ligne : {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} télécharge les fichiers web de la version (empreinte vérifiée) et **supprime** ce qui ne doit pas être là : servlets, services distants (OneDrive, plugins, PlantUML, pages d'export), modèles et toutes les langues sauf les sept d'OSYR. `PreConfig.js` et `PostConfig.js` désactivent tout service distant. L'éditeur est servi sur 127.0.0.1 par l'aide de l'application Diagrammes, avec une Content-Security-Policy qui ne le laisse rien charger d'autre.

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
- L'assistant ne lit et ne pilote l'autre navigateur que lorsque le réglage de la personne est activé ; quand il est désactivé, la seule chose qui atteint Firefox est une adresse que la personne ouvre. Le coffre de mots de passe n'y remplit que lorsque le réglage est activé.
- Une application est du code de confiance de l'image. L'hôte ne la met pas en bac à sable ; la règle est qu'elle fait ce qu'elle déclare.
- Le risque est déclaré par chaque application ; l'hôte le croit (sauf pour `risk_by_preview`, où c'est l'aperçu qui décide).
