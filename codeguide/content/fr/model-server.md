---
id: model-server
title: Le serveur du modèle local et son garde-fou
short: Serveur de modèle et garde
summary: Comment llama-server fait tourner le modèle local sous son propre compte, pourquoi chaque programme l'atteint par osyr-llama-guard, et comment les modèles sont choisis, téléchargés et mesurés.
commit: 9db4fdde
---

## Pourquoi cette pièce existe {#why}

L'assistant ([[assistant]]) a besoin d'un modèle de langage, et OSYR en fait tourner un sur le processeur de l'ordinateur lui-même, pour que rien de ce que vous écrivez ne quitte l'ordinateur. Le modèle est exécuté par **llama-server**, un programme du projet llama.cpp. Il charge un fichier de modèle (un fichier `.gguf`) et répond par HTTP.

[[glossary#llama-server|llama-server]] a été conçu pour être lancé par une seule personne sur sa propre machine. Tel que livré, il répond à quiconque se connecte, et il garde ce qu'il a lu dans des **emplacements** (*slots*, un emplacement est une conversation qu'il retient, pour ne pas avoir à relire le même texte). Sa page `/slots` renvoie le texte de ces conversations, et d'autres pages les enregistrent ou les chargent. Sur un ordinateur avec plusieurs personnes ([[people-and-homes]]), c'est une fuite : le chat d'une personne, avec ses notes de mémoire dedans, pourrait être lu par une autre.

OSYR fait donc deux choses. Il fait tourner llama-server sous un compte à lui, sans réseau et sans vue sur le dossier personnel de qui que ce soit, à l'écoute sur un socket unix privé. Et il place devant un petit programme, **osyr-llama-guard**, qui est la seule porte d'entrée. La suite de ce chapitre montre les deux, puis les deux serveurs plus petits (vision et [[glossary#embedding|embeddings]]), puis comment un modèle est choisi, téléchargé et mesuré.

## Démarrer le serveur : osyr-llama {#start}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-llama}} est un script shell. Il lit {{file:board/osyr/rootfs-overlay/etc/osyr/llama.conf}}, calcule les options et finit en lançant `llama-server` (`exec`). Un seul script démarre trois serveurs, choisis par son premier mot : rien (le modèle de l'agent), `vision` ou `embed`.

Ce qu'il décide, dans l'ordre :

1. **Quel modèle.** `MODEL` dans `llama.conf` est soit un nom de fichier dans `/usr/share/osyr/models` (le modèle de l'image), soit un chemin complet (un modèle téléchargé). La fonction `resolve` le cherche. Si le fichier manque, le script le dit et prend le premier `.gguf` qu'il trouve qui n'est pas un projecteur de vision. Le projecteur (`MMPROJ`) est le fichier supplémentaire qui permet à un modèle de regarder des images.
2. **Quel contexte.** `CTX=auto` lance {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/gguf.py}}. Le contexte est le nombre de jetons (morceaux de mots) que le modèle peut garder en vue. `gguf.py` ne lit que l'en-tête du fichier du modèle (`metadata`), calcule combien d'octets chaque jeton coûte dans le cache (`model_info`) et choisit ce qui tient en RAM, après avoir gardé une réserve pour le système (`auto_context`). Il est plafonné à 16K jetons sous 12 Gio de RAM et à 32K au-dessus (`RESERVE`, `COMPUTE`, `cap` dans cette fonction). Si l'appel échoue, le script utilise 16384.
3. **Combien de threads.** Écrire la réponse est limité par la vitesse de la mémoire, donc `THREADS=auto` est le nombre de cœurs physiques. Lire le prompt (`THREADS_BATCH=auto`) utilise tous les threads sauf un, pour que le bureau reste réactif. Un plafond choisi par la personne (`CAP_THREADS` dans `/etc/osyr/llama-threads.conf`) abaisse les deux, et le profil de batterie (`/run/osyr/llama-power.conf`) peut les abaisser sur batterie.
4. **Processeur ou carte graphique.** `GPU=off` (la valeur par défaut) passe `--device none`. Sans cela, llama-server utiliserait toute carte qu'il trouve, et sur une petite carte intégrée cela peut être plus lent que le processeur.
5. **Deux emplacements.** Le serveur de l'agent tourne avec `-np 2 --kv-unified` : l'emplacement 0 est celui du chat, l'emplacement 1 sert à tout le reste (regard, diagnostic, conseil, tests du matériel), pour qu'une requête annexe n'efface pas le prompt déjà lu du chat. Un lot de 512 jetons (`BATCH`) est utilisé parce que llama-server ne remarque une requête annulée qu'entre deux lots ; le commentaire du script consigne la mesure derrière ce choix.
6. **Un modèle de chat stable.** `stable_template` dans `gguf.py` réécrit une ligne du modèle de chat Qwen, pour que les réponses précédentes soient toujours présentées de la même façon. Sans cela, le début du prompt change à chaque message et le modèle relit toute la conversation.
7. **Prompt fixe enregistré.** La partie fixe du prompt du chat (instructions et outils) peut être enregistrée sur le disque et restaurée, pour que le premier message n'attende pas qu'elle soit lue. Le script ne le permet que lorsque l'ordinateur a une seule personne (`one_person`) : le prompt enregistré contient les notes de mémoire de cette personne et vit en dehors de son dossier personnel chiffré. Avec plus de personnes, il supprime les fichiers enregistrés, ne donne pas de dossier d'enregistrement au serveur, et le garde refuse à la fois l'enregistrement et la restauration. Comment les fichiers sont nommés, gardés et utilisés : [[model-server#saved-prompts]].

Chaque serveur reçoit `--host <chemin du socket>` (un socket unix, pas un port) et `--cache-ram 0`. Le second désactive le cache de prompt en mémoire du serveur, qui est partagé par toutes les requêtes et laisserait réutiliser le prompt d'une personne pour une autre. Avant de se lier, `fresh_socket` retire un socket laissé par un serveur qui ne s'est pas terminé proprement.

## Le compte et le bac à sable {#units}

L'unité systemd {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama.service}} exécute le script avec `User=osyr-llama` et `DynamicUser=yes` : systemd crée le compte pendant que le service tourne et aucun fichier de ce compte n'existe sur le disque. Les autres unités de modèle utilisent le même nom, donc c'est un seul compte, et ce compte est le seul qui puisse ouvrir les sockets des serveurs.

Les réglages de l'unité rendent le serveur petit et aveugle :

- `RuntimeDirectory=osyr-llama` en mode `0700` est le dossier du socket, `/run/osyr-llama/llama.sock`. Seul ce compte peut y entrer.
- `RestrictAddressFamilies=AF_UNIX` et `IPAddressDeny=any` : le serveur n'a aucun réseau.
- `ProtectSystem=strict` et `ProtectHome=tmpfs` : le système est en lecture seule et `/home` est caché. Seul `/home/.osyr/models` (les modèles téléchargés) est montré, en lecture seule (`BindReadOnlyPaths`).
- `DevicePolicy=closed` avec `DeviceAllow=char-drm rw` : aucun périphérique sauf les nœuds de rendu des cartes graphiques, au cas où `GPU=on`.
- `Nice=5` et `OOMScoreAdjust=500` : l'agent et le bureau passent en premier, et si la mémoire s'épuise le noyau arrête le modèle, pas vos fichiers. Le service redémarre tout seul (`Restart=on-failure`). Il n'est pas démarré au démarrage (voir « Le modèle de l'agent à la demande »).

## Le garde-fou : osyr-llama-guard {#guard}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-guard}} est un programme Python sans autre dépendance que la bibliothèque standard. Personne d'autre ne peut atteindre llama-server, donc chaque programme (le chat, les commandes `osyr`, l'indexeur de documents) se connecte aux sockets du garde dans `/run/osyr-llama-guard/`. Ces sockets sont en mode `0666` : tout le monde peut se connecter, le garde décide de ce qu'on peut faire. Systemd les crée et les écoute ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.socket}}) et démarre le garde à la première connexion ; un programme qui se connecte avant que le garde tourne attend simplement.

Le garde a son propre bac à sable ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.service}}) : même compte, aucun appel système au-delà des ordinaires, `MemoryMax=512M`, aucune capacité. Il lit les requêtes de tous les programmes locaux, on lui donne donc le moins de pouvoir possible.

Ce qu'il fait pour chaque requête (`Guard.route` et `Guard.take`, et `Server.handle` autour) :

1. **Apprend du noyau qui demande.** Sur un socket unix, il lit `SO_PEERCRED` (`peer_uid_unix`) : le noyau donne le numéro d'utilisateur du programme qui se connecte, et il ne peut pas être falsifié. L'ancien port TCP `127.0.0.1:8083` est encore ouvert dans cette version pour les programmes écrits avant la v0.60 ; là, le garde trouve le propriétaire de la connexion dans `/proc/net/tcp` (`peer_uid_tcp`), et refuse root et les propriétaires inconnus. L'unité socket dit que ce port disparaîtra à la version suivante.
2. **Ne laisse passer que les chemins qu'OSYR utilise.** Les listes sont dans `multiuser.py` (`GUARD_PATHS`, `GUARD_GET_PATHS`) : `/completion`, `/v1/chat/completions`, `/tokenize`, `/props`, `/health`, `/slots`, `/apply-template`, `/v1/models`. Tout le reste est refusé. Les chemins contenant `%`, `//` ou `/.` sont refusés aussi.
3. **Choisit lui-même l'emplacement.** Le client dit seulement de quelle sorte est la requête, dans l'en-tête `X-OSYR-Slot` (`chat` ou `side` ; `slot_for` dans `multiuser.py`). Le garde fixe `id_slot` et retire `id_slot`, `slot_id`, `n` et `n_cmpl` de la requête, si bien qu'un programme ne peut pas atteindre un autre emplacement.
4. **Efface un emplacement quand son utilisateur change.** Si la personne qui utilise l'emplacement n'est pas celle qui l'a utilisé en dernier, le garde efface l'emplacement et envoie la requête avec `cache_prompt` à faux, si bien que le modèle lit depuis le début. Rien du prompt de A n'est réutilisé pour B, et le temps de réponse de B ne dit rien du texte de A. Un emplacement reste à son dernier utilisateur pendant `SLOT_HOLD_SECONDS` (10) après une requête, pour que de minuscules requêtes ne le fassent pas basculer sans cesse.
5. **Cache le texte des emplacements.** `GET /slots` reçoit sa réponse du garde lui-même, avec seulement `id` et `is_processing` (`slots_answer`).
6. **Limite l'enregistrement.** Un emplacement ne peut être enregistré ou restauré que sur un ordinateur d'une seule personne, seulement vers un fichier nommé d'après le numéro de l'appelant (`prefix-u<uid>-<hash>.bin` et, dans la v0.72.0, `head-u<uid>-<hash>.bin` ; `slot_file_ok`), et seulement si l'appelant a utilisé l'emplacement en dernier.
7. **Fixe des limites.** `MAX_CONNECTIONS` vaut 64 et `MAX_PER_UID` vaut 16, pour qu'une personne ne puisse pas prendre toutes les connexions. Une requête doit arriver dans `REQUEST_SECONDS` (60), un corps peut faire au plus `MAX_BODY` (48 Mo), et un client qui cesse de lire pendant `SEND_SECONDS` (30) est abandonné ; la connexion à llama-server est fermée, ce qui arrête le travail au lot suivant.
8. **Écrit une ligne dans le journal** par requête : le numéro d'utilisateur, la méthode, le chemin et le résultat. Jamais le contenu. Les requêtes `/health` et `/slots` réussies, que les programmes demandent souvent, ne sont pas écrites (`QUIET`).

:::why
Le garde existe parce que le point faible n'est pas le modèle mais le serveur web qui l'accompagne, qui n'a pas été fait pour distinguer les gens. Rendre llama-server privé et placer devant lui un petit programme strict garde la règle dans du code qu'OSYR possède : le noyau dit qui demande, et le garde décide. Le garde continue aussi de fonctionner si llama-server est remplacé par une version plus récente.
:::

Comment les clients l'atteignent : {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/llamaclient.py}} donne aux programmes l'URL `http://llama.osyr-guard`, un nom qui ne se résout jamais. Un petit gestionnaire urllib (`GuardHandler`) envoie toute requête pour ce nom au socket unix du garde au lieu du réseau, si bien que le code qui construit des requêtes HTTP ordinaires n'a pas eu besoin de changer. `urlopen(..., kind="chat")` ajoute l'en-tête d'emplacement.

## Les prompts enregistrés {#saved-prompts}

Les fichiers que désigne `--slot-save-path` sont les états enregistrés du prompt fixe du chat. Ils vivent dans `/var/cache/osyr-llama/slots`, dans le dossier de cache propre au compte du modèle, et seulement tant que l'ordinateur a une seule personne.

- **Les noms.** `warmup.slot_name` fait `prefix-u<uid>-<16 hex>.bin` : le numéro du compte, puis une empreinte du fichier du modèle (nom et taille), de la construction de llama.cpp et du prompt. Un nouveau modèle, une nouvelle construction ou un prompt changé donne un nouveau nom, donc un ancien état n'est jamais chargé pour la mauvaise chose. llama-server prend un simple nom de fichier dans un seul dossier, donc le numéro est dans le nom, pas dans un dossier. Dans la v0.72.0 un second genre existe, `head-u<uid>-<hash>.bin`, le début du prompt avant le premier outil d'application ; le côté du chat est dans [[assistant#saved-states]].
- **Ce qui est gardé.** À chaque démarrage, `osyr-llama` liste les fichiers `.bin`, du plus récent au plus ancien, et supprime tous sauf les 3 plus récents de chaque groupe (le groupe est le nom sans son empreinte : `prefix-u<uid>`, `head-u<uid>`, et `prefix` pour les anciens noms sans numéro). Les prompts entiers et les têtes sont comptés à part, donc un afflux des uns ne chasse jamais les autres.
- **Qui peut demander.** Le garde n'accepte un `save` ou un `restore` que pour un nom que `multiuser.slot_file_ok` dit être celui de l'appelant : `SLOT_FILE_RE` autorise `prefix` ou `head`, puis `-u<uid>-`, 16 chiffres hexadécimaux et `.bin`.
- **Les mises à jour le portent.** Une nouvelle image du système démarrerait sinon sans prompt enregistré, et le lire peut prendre des minutes sur un portable lent. `image.carry_llama_slot` copie le préfixe le plus récent puis, seulement si le préfixe est parti, la tête la plus récente dans le nouvel emplacement ([[updates#migrate]]).

:::note
**Le correctif** (v0.72.0). llama-server garde des *points de contrôle du contexte* pour un emplacement : des copies de sa mémoire à la fin de prompts précédents. Tel que livré, il les gardait quand le prompt de l'emplacement était remplacé par `/slots/N?action=restore`, par une restauration échouée (l'emplacement est vidé) ou par un effacement. Une requête ultérieure dont les jetons correspondaient au nouveau prompt au-delà d'un ancien point de contrôle pouvait alors charger la mémoire de la séquence que l'emplacement contenait avant. Le correctif {{dir:board/osyr/patches/llama-cpp}} (`0001-server-checkpoints-cleared-with-prompt.patch`, trois lignes ajoutées `prompt.checkpoints.clear()` dans `tools/server/server-context.cpp`) fait partir les points de contrôle avec le prompt. `external.mk` l'applique une fois les sources dépaquetées (`LLAMA_CPP_POST_PATCH_HOOKS`, [[build-and-image#externalmk]]). Le chat restaure sans cesse des prompts enregistrés dans son emplacement, donc il en a besoin.
:::

## Le modèle de l'agent à la demande {#on-demand}

Le llama-server de l'agent **n'est pas démarré au démarrage**, et il n'a pas de minuteur d'inactivité propre (le « s'arrête après 10 min d'inactivité » de `llama.conf` concerne le serveur de vision). Avec un fournisseur externe choisi, il garderait sinon un modèle de 2 Go chargé pour rien. Trois petites pièces le chargent quand quelque chose en a besoin et le relâchent ensuite.

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-wake}} est un programme qui ne fait que cela : il répond à chaque connexion par une ligne, `ready`, quand llama-server répond à `/health`, puis garde la connexion. Il tourne tant qu'une connexion est ouverte et s'arrête 600 secondes après la fermeture de la dernière (`Waker.idle`). Celui qui garde la connexion et envoie `R` avant de fermer dit qu'il a fini, et s'il était le dernier, le programme s'arrête après au moins 60 secondes (`MIN_KEEP`) : le modèle est donc démarré au plus une fois par minute, quelle que soit la façon dont les programmes se connectent et lâchent. Un compte peut garder au plus 8 connexions (`MAX_PER_UID`, lues avec `SO_PEERCRED`) ; le compte du modèle lui-même, le garde-fou, en est exempté. Si le programme se termine au moment où le garde-fou se connecte, il ne répond rien : le garde-fou réessaie une fois, puis refuse la requête par un 503 au lieu de l'envoyer à un modèle qui s'arrête.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-wake.socket}} écoute sur `/run/osyr-llama-guard/wake.sock`. Son service (`osyr-llama-wake.service`) a `Wants=osyr-llama.service`, alors que `osyr-llama.service` a `StopWhenUnneeded=yes` et aucune section `[Install]` : le modèle tourne exactement tant que le programme de réveil tourne.
- Qui se connecte : le garde-fou (`--wake`, `wake_model`), une fois par requête qui a besoin du modèle, en gardant la connexion jusqu'à la fin de la réponse ; et, avec le modèle local comme fournisseur choisi, le chat (`hold_model` dans `osyr-chat`) et la barre d'état (`model_hold` dans `osyr-status`) par `llamaclient.hold()`. La barre lâche la connexion quand le fournisseur devient un fournisseur externe, et le modèle s'arrête alors.

Ce qui ne le réveille pas : `GET /slots` et `GET /health` avec l'en-tête `X-OSYR-Poll` (`urlopen(..., poll=True)`, utilisé par la barre). Ils reçoivent un 502 tant que le modèle ne tourne pas et ne gardent jamais de connexion avec le programme de réveil : un programme qui ne fait que regarder le modèle ne peut donc pas le garder chargé. Depuis la v0.73.0, il en va de même pour lister les fournisseurs : `osyr ai list` et `osyr ai status` ne demandent son nom au modèle local que s'il est le fournisseur choisi ou déjà en marche, et l'autotest du diagnostic ne fait lui aussi que regarder (le commentaire de `llama.conf` liste les exceptions qui le chargent exprès : le passage au second modèle, la vision à la demande, `osyr ai advise`, et le repli quand le fournisseur extérieur est injoignable). Une tâche qui doit rester sur cet ordinateur (lire un écran avec le modèle local, `osyr ai advise`) l'appelle simplement : le garde-fou le réveille, et 10 minutes après la dernière utilisation il disparaît. `osyr ai local use` et le profil de batterie ne redémarrent le modèle que s'il tourne (`try-restart` ; `power.llama_busy` renvoie `None`) : un modèle arrêté n'est pas démarré pour un changement, il lit les nouveaux réglages à son prochain chargement.

:::why
Les serveurs de vision et d'embeddings s'arrêtaient déjà seuls, leur garde-fou attendant l'absence de connexions. Le modèle de l'agent ne le pouvait pas, parce que la barre et le chat le consultent sans cesse et que son garde-fou est toujours là. Séparer « quelqu'un l'utilise » (une connexion gardée) de « quelqu'un regarde seulement » (un sondage) est ce qui lui permet de s'arrêter.
:::

## Les serveurs de vision et d'embeddings {#others}

Deux serveurs plus petits ne tournent que lorsque c'est nécessaire. Les deux suivent le même schéma : un socket dans `/run/osyr-llama-guard/` que systemd écoute, un processus garde avec un rôle, et un serveur derrière sur un socket privé. Quand il n'y a pas eu de connexion depuis un moment, le garde se termine et le serveur s'arrête avec lui (`StopWhenUnneeded=yes`), libérant la mémoire.

| | Vision | Embeddings |
| --- | --- | --- |
| Utilisé par | `/look` et `osyr ai look` : le modèle lit une capture d'écran | la recherche de documents (`osyr files search`) et son indexeur |
| Démarré par | `osyr-llama vision` | `osyr-llama embed` |
| Unités | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision.service}}, son service de relais et son socket | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed.service}}, son service de relais et son socket |
| Modèle | le modèle de l'agent plus son projecteur | le premier `.gguf` de `/usr/share/osyr/models/embed` |
| Rôle du garde | `--role vision`, se termine après 600 s d'inactivité | `--role embed`, se termine après 300 s d'inactivité |
| Chemins passés | `/completion`, `/v1/chat/completions`, `/health`, `/props` | `/v1/embeddings`, `/embeddings`, `/embedding`, `/tokenize`, `/health` |
| Emplacements | un, contexte 8192 | aucun ; quatre passages à la fois, 2 threads, jamais la carte graphique |

Le serveur de vision existe pour que le serveur de l'agent puisse rester petit. Avec `VISION=ondemand` (la valeur par défaut), le serveur de l'agent tourne sans le projecteur ; le serveur de vision ne le charge que lorsque `/look` est utilisé. Les deux partagent le fichier du modèle en mémoire (il est lu avec `mmap`), donc le second n'ajoute que le projecteur. Le service de vision attend que le serveur réponde à `/health` avant de compter comme démarré (`ExecStartPost`), pour que le garde ne passe pas une requête à un serveur qui charge encore.

Le serveur d'embeddings transforme du texte en vecteurs (des listes de nombres proches pour des textes de sens voisin), ce qui permet à la recherche de documents de trouver des passages. Il tourne à la priorité la plus basse (`Nice=19`, ordonnancement inactif), si bien que l'indexation en arrière-plan ne ralentit jamais la personne ni l'agent, et il a une longue attente de démarrage (300 s) parce que sur un processeur occupé le chargement peut prendre des minutes. Son garde n'efface ni ne choisit d'emplacements : il est sans état, et le partager est voulu.

## Choisir et télécharger un modèle : osyr ai local {#models}

L'image porte un petit modèle. Un plus gros ne tient pas dans la partition système, donc les modèles téléchargés vivent dans `/home/.osyr/models`, qui survit aussi aux mises à jour de l'image. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py}} est la commande `osyr ai local` :

| Commande | Ce qu'elle fait |
| --- | --- |
| `list` | le modèle de l'image (appelé `small`) et ce qui peut être téléchargé ; `*` marque celui qui est utilisé |
| `get <id>` | télécharge un modèle (administrateur seulement) |
| `use <id>` | écrit `MODEL` et `MMPROJ` dans `llama.conf` et redémarre le service (administrateur seulement) |
| `remove <id>` | supprime un modèle téléchargé qui n'est pas utilisé |

La liste des modèles téléchargeables est la table `CATALOG` : aujourd'hui une entrée, `large` (un modèle Qwen de 35 milliards de paramètres, environ 23 Go). Chaque fichier a son adresse, sa taille et son `sha256` ; l'adresse est épinglée sur une révision pour que le fichier ne puisse pas changer sous la somme de contrôle. `ram_gb` est la mémoire à partir de laquelle le modèle est proposé.

`get` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#get}}) vérifie d'abord l'espace libre, puis demande confirmation (un jeton `--confirm download-<id>`, pour que l'assistant ne puisse pas lancer un téléchargement de 23 Go sans l'accord d'une personne). `fetch` télécharge vers un fichier `.part`, le reprend avec une requête `Range` si la connexion tombe (8 tentatives) et compare le `sha256` avant de renommer le fichier. Une mauvaise somme de contrôle supprime le fichier (`MODEL_BAD_CHECKSUM`). `use` refuse un modèle qui demande plus de mémoire que l'ordinateur n'en a, sauf si `--force` est donné (`MODEL_TOO_BIG`).

## La carte graphique et les conseils {#gpu}

`osyr ai gpu on` (`gpu_set` dans `models.py`) essaie la carte graphique et ne la garde que si elle est plus rapide :

1. Il liste les cartes que llama-server peut utiliser (`gpu_devices`, d'après `llama-server --list-devices` ; AMD et Intel avec Vulkan).
2. Il prend la vitesse enregistrée du processeur, ou la mesure.
3. Il écrit `GPU=on`, redémarre le modèle et l'attend (`wait_ready`).
4. Il mesure de nouveau. Si la carte n'est pas plus rapide pour une requête simple (`GPU_SLOWER`), ou si le modèle ne démarre pas, il revient au processeur. `--keep` annule le premier cas.

Depuis la v0.73.0, une mesure qui tombe sur un modèle encore en cours de chargement n'est pas prise pour un échec de la carte : {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#measure_when_ready}} traite un 502, un 503 ou une connexion refusée ou fermée comme « encore en chargement », attend que le modèle réponde à `/health` (jusqu'à 300 secondes) et mesure de nouveau, trois essais en tout. `osyr ai gpu off`, et le retour au processeur, n'attendent le rechargement du modèle que s'il tournait avant (`is_loaded`), pour qu'un modèle arrêté ne soit pas démarré pour rien ; le `/gpu` du chat attend aussi avant la question suivante ([[assistant#slash]]).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/advise.py}} est `osyr ai advise`. `machine` lit la mémoire, les drapeaux du processeur (AVX2) et les cartes. `measure` envoie une requête d'environ 200 jetons par le garde sur l'emplacement annexe et lit la vitesse de lecture et d'écriture dans les propres mesures de temps de llama-server. `request_seconds` transforme les vitesses en attente pour « une requête simple » (350 jetons lus, 100 écrits) ; jusqu'à `FAST` (15 s) c'est confortable et au-delà de `SLOW` (30 s) un modèle sur une autre machine est recommandé. La fonction `advise` est pure : elle prend la machine et la vitesse et renvoie les options (le petit modèle, le gros, un modèle sur une autre machine) et la recommandée ; rien n'est changé, la personne choisit. La vitesse mesurée est enregistrée dans le `ai-speed.json` de la personne, et la lecture anticipée du chat ([[assistant]]) l'utilise.

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-gpu-probe}} est autre chose : il demande si l'**affichage** a un vrai pilote 3D (`osyr-session` l'appelle avant de démarrer [[glossary#sway|sway]], voir [[login-and-session]]), pour que sway ne finisse pas par dessiner sur le processeur dont le modèle a besoin. Il ne touche pas au serveur du modèle.

## Ce que cela protège, et ce que cela ne protège pas {#limits}

- Cela empêche les prompts d'une personne d'arriver chez une autre : par le propriétaire de l'emplacement et son effacement, le socket privé, le texte caché de `/slots` et les noms de prompts enregistrés par personne.
- Cela ne cache pas que le modèle est occupé : `is_processing` est montré, et la requête d'une autre personne attend l'emplacement.
- Tant que l'ancien port n'a pas disparu, n'importe quel programme peut encore se connecter à `127.0.0.1:8083` ; le garde le distingue toujours par numéro d'utilisateur, mais c'est une porte plus faible que le socket unix.
