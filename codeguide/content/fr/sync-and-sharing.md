---
id: sync-and-sharing
title: Synchronisation entre appareils et partage de fichiers
short: Synchronisation et partage
summary: La synchronisation chiffrée des appareils d'une personne par le serveur de synchronisation, et l'envoi de fichiers vers un téléphone du réseau domestique.
commit: 2e7aa764
---

## Pourquoi cette pièce existe {#why}

Deux besoins distincts vivent ici, avec un point commun : des données quittent l'ordinateur, donc le code fait attention à qui peut les lire.

- **La synchronisation.** Une personne peut avoir un ordinateur et un téléphone (ou deux ordinateurs). Elle veut les mêmes notes, documents, événements de calendrier, conversations
  et souvenirs de l'assistant sur tous, sans les confier à une entreprise. OSYR garde les données **scellées sur l'appareil**
  et n'utilise un petit serveur que comme boîte aux lettres d'éléments scellés.
- **Le partage.** La personne veut mettre une photo sur le téléphone, ou en récupérer une, sans câble, sans compte cloud et sans application sur le téléphone.
  `osyr share` sert les fichiers pendant quelques minutes au wifi de la maison et affiche un QR code.

Ce sont deux commandes de la personne. L'assistant n'a pas le droit de lancer `osyr sync`, et `osyr share` demande à la personne à chaque fois.

## La synchronisation : l'idée {#sync}

La règle est que **le serveur ne peut rien lire**. Chaque élément (une note, un événement, une conversation) est scellé avec AES-256-GCM
sur l'appareil avant d'en sortir, avec une clé que le serveur ne reçoit jamais. Le serveur détient une liste de blocs opaques, avec des
noms qui semblent aléatoires, et un compteur. Le protocole complet est dans `docs/SYNC-PROTOCOL.md` ; cette section suit le code.

Le paquet {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/}} comprend ces parties :

| Fichier | Rôle |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/cli.py}} | les commandes `osyr sync on`, `add`, `join`, `now`, `devices`, `forget`, `off` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/keys.py}} | les clés, les noms d'éléments, le scellement, l'appairage et le changement de clé |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/crypto.py}} | AES-256-GCM, X25519 et HKDF, appelés depuis `libcrypto` d'OpenSSL par `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/xwing.py}} | l'échange de clés post-quantique (X-Wing), partagé avec les appels privés ([[calls]]) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py}} | un cycle de synchronisation : quoi envoyer, quoi prendre, que faire en cas de conflit |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/sources.py}} | les sortes de données synchronisées, et comment chacune est lue et écrite |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/state.py}} | ce que cet appareil retient d'un cycle à l'autre |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/client.py}} | le client HTTP du serveur (bibliothèque standard seulement ; https, sauf pour `127.0.0.1` dans les tests ; pas de redirections) |

### Ce qui est synchronisé {#sources}

`sources.py` a une source pour chaque sorte :

| Sorte | Où elle vit | Identifiant de l'élément |
| --- | --- | --- |
| note | `~/Notes/*.md` | le nom du fichier |
| doc | `~/Documents` : `.odt .ods .odp .pdf .md .txt` | le chemin à l'intérieur |
| event | `~/Calendar/agenda.ics`, un élément par événement | l'UID de l'événement |
| chat | `~/.local/share/osyr/chats/*.json` | le nom du fichier |
| memory | `~/.local/share/osyr/memory.json`, un élément par note | une empreinte de son texte |

Ce qui vient d'un autre appareil est vérifié comme toute entrée venue de l'extérieur : un lien n'est jamais suivi (`O_NOFOLLOW`), les chemins restent dans
le dossier de la source, les dossiers cachés (`.versions`, `.trash`) sont ignorés, et un fichier de plus de `MAX_CONTENT` (47 Mio) n'est pas synchronisé. Les écritures sont atomiques.
Une note écrasée depuis un autre appareil garde sa version précédente dans `.versions`, et une note supprimée depuis un autre appareil va dans `.trash`.

### Les clés et le scellement {#keys}

Le premier appareil fabrique une clé aléatoire `K` (époque 1) et une clé de noms (`SyncKeys.new`). Le nom d'un élément sur le serveur est
`HMAC(name_key, kind + NUL + id)` coupé à 32 caractères hexadécimaux (`item_name`), donc le serveur ne voit ni la sorte ni le nom. Un élément est
`OSY1 || epoch || AES-256-GCM(...)`, lié à son nom (`seal_item`), donc le serveur ne peut pas échanger un élément contre un autre.
Les clés et l'identité de l'appareil sont stockées dans `~/.local/share/osyr/sync/keys.json` (mode 0600 dans un dossier 0700, refusé s'il est ouvert aux autres).

### Ajouter un appareil : l'appairage {#pairing}

Un nouvel appareil a besoin de `K`, et il doit l'obtenir d'une façon que le serveur ne peut pas falsifier. Les étapes, comme `add` et `join` dans `sync/cli.py` les exécutent :

1. Sur le premier appareil, la personne lance `osyr sync add`. Le serveur donne un court **code d'invitation** (8 lettres, valable 10 minutes). Il s'affiche
   à l'écran, avec un QR code si `qrencode` existe.
2. Sur le nouvel appareil, la personne lance `osyr sync join <server>` et tape le code (le code est demandé, pas donné sur la ligne de commande : les autres
   utilisateurs peuvent lire les lignes de commande).
3. Le nouvel appareil publie d'abord un **engagement** sur ses clés et son identifiant (`commit`, emplacement `b_commit`). Alors seulement l'invitant publie une
   paire de clés faite pour cet appairage seul, puis le nouvel appareil publie ses clés. S'engager d'abord empêche le serveur de choisir des clés qui lui conviennent.
4. Les deux écrans affichent **6 chiffres** calculés sur les deux clés et les deux identifiants (`check_digits`). La personne dit oui sur le premier appareil seulement si
   le second affiche les mêmes chiffres.
5. Le premier appareil scelle `K` pour le nouveau (`wrap_for_pairing`) avec une clé issue à la fois d'un échange **X-Wing** vers la clé [[glossary#x-wing|X-Wing]] du nouvel appareil et d'un
   échange X25519 entre la clé d'appairage et la clé X25519 du nouvel appareil, de sorte qu'un
   serveur qui conserve l'enveloppe aujourd'hui ne puisse pas l'ouvrir, même avec un ordinateur quantique plus tard. Il confirme ensuite l'appareil et l'ajoute à la liste scellée
   `devices`.

Si l'appairage s'arrête autrement (un non, un délai dépassé), l'appareil qui s'était inscrit avec le code est oublié par le serveur. Le tout premier appareil se crée avec un **code de configuration** que
l'administrateur du serveur fabrique (`sync-server.py add-space`).

### Un cycle de synchronisation {#cycle}

`osyr sync now` est ce que lance {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.service}}, démarré par
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.timer}}. Le minuteur est **éteint par défaut** : les commandes disent à la personne de lancer
`systemctl --user enable --now osyr-sync.timer`. Une fois allumé, il se lance deux minutes après le démarrage, puis 5 minutes après la fin de chaque exécution (`OnUnitInactiveSec=5min`), à basse priorité (`Nice=10`, E/S au ralenti).
Le service ne fait rien si `~/.local/share/osyr/sync/keys.json` n'existe pas.

Le moteur ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py#Engine}}, méthode `cycle`) fait deux phases :

- **Montée.** Chaque source est parcourue. Un élément dont le contenu diffère du dernier synchronisé est scellé et envoyé avec le compteur suivant de cet appareil dans son
  **vecteur de versions** (un petit tableau « appareil -> combien de changements il a faits », qui dit laquelle de deux versions est la plus récente). L'envoi indique la version qu'il attend (`If-Seq`) ; un 409
  signifie que quelqu'un d'autre a écrit avant, et les deux sont fusionnées.
- **Descente.** Les changements du serveur depuis le dernier numéro de séquence vu sont récupérés et ouverts. Une version plus ancienne que celle connue est ignorée (un rejeu) ;
  une plus récente est écrite localement si la version locale n'a pas changé depuis la dernière synchronisation ; sinon c'est un **conflit**.

La règle pour les conflits est que **rien n'est perdu**. Une note, un document ou une conversation garde la version locale et écrit l'autre à côté sous le nom
`<name> (from <device>).<ext>`, et l'assistant en est informé à son tour suivant. Pour les événements de calendrier, l'heure la plus récente gagne et l'autre va dans le `.versions` de l'Agenda ;
les notes de mémoire gardent les deux. Une modification l'emporte toujours sur une suppression, et les suppressions voyagent sous forme de petites marques de suppression scellées.

### Oublier un appareil {#forget}

`osyr sync forget <name>` sert pour un appareil perdu ou donné. Le serveur le refuse dès lors, et l'appareil où la commande est lancée **change la clé** : un nouveau `K` à
l'époque+1 est enveloppé pour chaque appareil restant (`wrap_rotation`), et les éléments sont scellés de nouveau avec lui (`start_reseal`), si bien que l'appareil oublié ne peut pas lire ce qui est
écrit ensuite. Les autres appareils prennent la nouvelle clé à leur prochaine synchronisation. Les données qu'il avait déjà sont, bien sûr, toujours sur lui.

### Qui peut la lancer {#only-person}

Les commandes sont celles de la personne. `run` dans `sync/cli.py` refuse avec `USER_ONLY` quand on l'appelle avec `--json` ou depuis une session de conversation (`OSYR_CHAT_SESSION`),
et celles qui changent qui est dans le groupe refusent sans terminal. Il refuse aussi de s'exécuter en root (`NOT_AS_ROOT`).

## Le serveur de synchronisation {#server}

{{file:scripts/sync-server.py}} est un serveur Python de bibliothèque standard (HTTP et SQLite) qui « garde les éléments chiffrés des appareils OSYR d'une personne ; il ne peut pas les lire ». Il écoute
derrière Apache, sous `/osyr-sync/v1/`. Ses ressources, dans `route` : `enroll`, `invite`, `changes`, `devices`, `pairing/<slot>`, `items/<name>`, `keys/<device>`.

- Un **espace** est le stockage d'une personne, avec une limite de taille (`DEFAULT_QUOTA`, 2 Gio). L'administrateur en crée un sur le serveur avec `add-space`, qui affiche le code de configuration une seule fois ; `list-spaces` et `remove-space` sont les deux
  autres commandes d'administration, lancées sur le serveur, jamais par HTTP.
- Les jetons, les codes de configuration et les codes d'invitation ne sont stockés que sous forme d'empreintes SHA-256. Les codes de configuration durent 7 jours (`SETUP_TTL`), les codes d'invitation 10 minutes (`INVITE_TTL`).
- Les mauvais codes sont limités par adresse (`WRONG_PER_ADDRESS`) et au total (`WRONG_ALL`). Un élément fait au plus 64 Mio (`MAX_ITEM`).
- Le code d'appairage voyage dans un en-tête (`X-Pair-Code`), pas dans l'URL, parce que les URL finissent dans les journaux du serveur web. Les noms, les jetons et les adresses ne sont pas journalisés.
- Un corps JSON est décodé en UTF-8 strict ; un corps qui ne l'est pas, ou qui s'imbrique plus profondément que Python ne peut l'analyser, reçoit un `400`.

## `filekey.py` : les secrets au repos sur le téléphone {#filekey}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/filekey.py}} est un petit assistant pour l'application du téléphone. Sur l'ordinateur, les fichiers secrets des appels et de la synchronisation sont des fichiers simples en mode 0600 dans des dossiers 0700, protégés par le
chiffrement du disque. L'application Android ajoute une couche : elle donne à chaque programme Python une clé (elle-même gardée par le coffre de clés d'Android) sur l'entrée standard, et `set_key` fait
que les écrivains de fichiers secrets les scellent sous la forme `MAGIC || nonce || AES-256-GCM(...)`, avec le nom du fichier dans les données authentifiées pour qu'un fichier scellé ne puisse pas être mis à la place d'un autre. Sans clé
(l'ordinateur), `seal` et `open` ne font rien et chaque fichier est identique octet pour octet à avant. Quand un fichier existe mais ne peut pas être ouvert, les lecteurs lèvent `Locked` et ne le traitent jamais comme « pas encore de fichier », si bien qu'une nouvelle identité d'appel ou de nouvelles clés de synchronisation ne sont
jamais créées par erreur par-dessus un bon fichier.

## Partager des fichiers avec un téléphone {#share}

`osyr share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py}}) a trois formes :

| Commande | Ce qu'elle fait |
| --- | --- |
| `osyr share <files...> [--minutes N]` | sert les fichiers ; le téléphone scanne un QR code et les télécharge (plusieurs fichiers : un seul zip) |
| `osyr share receive [--minutes N]` | le téléphone ouvre une page, choisit des fichiers et les envoie ; ils arrivent dans `~/Downloads/phone` |
| `osyr share stop` | met fin à ce qui est partagé |

La valeur par défaut est 10 minutes (`DEFAULT_MINUTES`), 60 au plus. Pourquoi du HTTP simple et pas du HTTPS : un téléphone affiche un avertissement effrayant pour un certificat auto-signé (ce qui apprend aux gens à passer outre), et aucun
certificat public n'existe pour une adresse du réseau domestique. L'en-tête de `share.py` énumère ce qui le rend sûr malgré tout.

### Les étapes {#share-steps}

1. **Où suis-je ?** `lan.current()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lan.py}}) trouve le réseau domestique : une interface physique (wifi ou câble, jamais un VPN, un pont de conteneur ou le bouclage) avec une adresse IPv4 privée
   (10/8, 172.16/12, 192.168/16) sur un sous-réseau pas plus grand qu'un /16. Une adresse publique est refusée.
2. **Demander à la personne.** `start` fabrique une question qui nomme le réseau (le nom du wifi ou « le câble ») et chaque fichier, avec un jeton de confirmation. Dans la conversation, c'est la propre question de la commande
   (`CONFIRM_REQUIRED`), jamais répondue par « toujours ». Les fichiers secrets (`zones.hidden` : mots de passe, clés) sont refusés.
3. **Ouvrir les fichiers une fois**, après le oui (`Share`), et fabriquer un **jeton aléatoire de 128 bits** (`secrets.token_urlsafe(16)`) qui va dans l'adresse : `http://<address>:<port>/<token>/`. L'adresse ne correspond jamais à un chemin.
4. **Écouter** sur la seule adresse du réseau domestique, sur un port aléatoire (`Server`).
5. **Ouvrir le pare-feu pour ce port** avec `osyr-share-port` (ci-dessous).
6. **Afficher le QR code** dans une fenêtre (`window_qr`) ou dans le terminal ; l'adresse passe par un fichier ou un tube, jamais par une ligne de commande.
7. **Servir** jusqu'au téléchargement, à la limite de temps, à Ctrl+C ou à `osyr share stop` ; puis fermer le port, la fenêtre et les fichiers. Seules les adresses du sous-réseau domestique reçoivent une réponse (`allowed`) ; un mauvais jeton compte, et après `BAD_MAX` (50) mauvaises requêtes, il s'arrête
   (`PROBED`).

La réception écrit seulement dans `~/Downloads/phone` sous un nom nettoyé qui ne remplace jamais un fichier, avec des limites : 4 Gio par fichier, 8 Gio au total, 500 fichiers, et toujours `RECEIVE_KEEP_FREE` (1 Gio) laissé libre sur le disque.
Le journal de l'outil garde des nombres, des tailles et des durées, jamais les noms, les adresses ni le jeton.

### Ouvrir un seul port du pare-feu {#share-port}

Le pare-feu refuse normalement tout ce qui arrive ([[security-hardening]]). Un partage a besoin d'un port ouvert au sous-réseau domestique. Cela demande root, et la personne ne doit pas avoir besoin d'un mot de passe à chaque partage, donc :

- {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-share}} laisse les membres de `osyr-people` lancer `/usr/lib/osyr/osyr-share-port open *` et `close *` sans mot de passe, et rien d'autre. Son nom se classe après `wheel` exprès : sudo utilise la dernière règle qui correspond.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-share-port}} s'exécute en root et vérifie tout lui-même : le port est entre 1024 et 65535, les minutes entre 1 et 60 ; il calcule lui-même le sous-réseau (jamais pris de l'appelant) ;
  il n'ouvre un port que si un processus `osyr share` de la personne qui a lancé sudo (`SUDO_UID`) **écoute dessus à cet instant** sur l'adresse domestique (il lit `/proc/net/tcp` puis regarde quel processus tient cette prise) ;
  et jamais plus de `MAX_OPEN` (2) ports à la fois. Aucun autre programme ne peut donc s'en servir pour ouvrir le pare-feu.
- Le port entre dans l'ensemble [[glossary#nftables|nftables]] `share4` de la table `inet osyr` **avec un délai** (les minutes plus une). Si `osyr share` est tué, le noyau ferme le port quand le temps est écoulé. Recharger le pare-feu vide l'ensemble.
  Fermer n'a besoin d'aucune vérification, puisque cela ne fait que retirer un accès.

## Ce que cela ne fait pas {#limits}

- La synchronisation cache le **contenu**, pas **le fait que vous synchronisez** : le serveur voit combien il y a d'éléments, leurs tailles, quand ils changent et depuis quelle adresse. Les noms des éléments sont cachés.
- Un appareil qui a été synchronisé puis oublié garde ce qu'il avait déjà.
- Un partage utilise du HTTP simple sur le réseau domestique : quelqu'un sur le même wifi qui peut observer le trafic pourrait voir le fichier pendant le téléchargement. Le jeton, le téléchargement unique et la courte durée limitent ce qu'il pourrait faire.
- OSYR ne sait pas quel wifi est le vôtre : il demande à chaque fois.
