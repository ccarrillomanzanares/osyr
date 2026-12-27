---
id: calls
title: Les appels : SIP, appels privés, groupes et vidéo
short: Appels
summary: Les appels SIP avec baresip, et les appels privés chiffrés de bout en bout par lien : les clés en Python, l'aide multimédia en C++, le serveur d'appels, le relais et le relais de groupe en Go.
commit: 8a9d9847
---

## Pourquoi cette pièce existe {#why}

OSYR peut passer deux sortes d'appels, et ils n'ont presque rien en commun à l'intérieur.

- Les **appels SIP** sont des appels téléphoniques ordinaires. [[glossary#sip|SIP]] est le protocole standard des fournisseurs de téléphonie par Internet. Vous ajoutez un compte chez votre fournisseur, et OSYR peut appeler des numéros de téléphone et des adresses `sip:` et recevoir des appels. Le travail est fait par **baresip**, un petit programme SIP.
- Les **appels privés** n'ont besoin ni d'un numéro de téléphone ni d'un compte. Vous appelez une personne (ou un groupe de huit au plus) par un lien ou une « sonnerie » sur son OSYR. La voix est **chiffrée de bout en bout** : les clés n'existent que sur les deux ordinateurs, si bien que le serveur d'appels au milieu ne fait que présenter les deux côtés et ne peut rien entendre.

La seconde sorte est là où se trouve l'essentiel du code. La règle qui la guide : on ne fait pas confiance au serveur. Tout ce que le serveur transmet est scellé avec des clés qu'il ne voit jamais, tout ce qu'il garde est en mémoire, et une personne qui reçoit un lien n'a besoin que d'un navigateur web.

## Qui fait quoi {#who}

| Partie | Langage | Ce qu'elle fait |
| --- | --- | --- |
| `osyr call` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/cli.py}} et les autres fichiers de `osyr/call/`) | Python | les commandes, l'accord de clés, la session d'appel |
| **baresip**, **libre** | C | les appels SIP ({{dir:package/baresip/}}, {{dir:package/libre/}}) |
| `osyr-call-rtc` ({{dir:package/osyr-call-rtc/}}) | C++ | l'**aide multimédia** : WebRTC avec **libdatachannel**, la voix Opus, la vidéo VP8, le scellage de chaque trame |
| `osyr-call-capture`, `osyr-call-view` | C | la source caméra et écran, et la fenêtre vidéo ({{dir:package/osyr-call-capture/}}, {{dir:package/osyr-call-view/}}) |
| la page d'appel ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}}) | JavaScript | ce qu'un invité ouvre dans un navigateur ; le même protocole que le Python |
| {{file:scripts/call-server.py}} | Python | le serveur d'appels : salles, boîtes aux lettres, longue interrogation |
| `osyr-sfu` ({{dir:sfu/}}) | Go | le relais pour les appels de groupe |
| un relais TURN (`coturn`) | (hors de ce dépôt) | fait passer le flux multimédia de deux côtés qui ne peuvent pas s'atteindre directement |

**WebRTC** est la façon standard dont les navigateurs envoient voix et vidéo directement entre deux ordinateurs. **ICE** trouve un chemin entre eux ; **STUN** aide un ordinateur à connaître son adresse publique ; **TURN** est un relais de dernier recours quand aucun chemin direct ne marche. {{dir:package/libdatachannel/}} construit la bibliothèque [[glossary#webrtc|WebRTC]] (version v0.23.2, depuis git).

## Les appels SIP : `osyr-calld` {#sip}

Le programme {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld}} exécute `daemon.main()` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/daemon.py}}. C'est un service utilisateur ({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call.service}}) qui ne démarre que si `~/.config/osyr/call/accounts.json` existe (`ConditionPathExists`), si bien qu'une personne sans compte ne fait tourner rien.

- Il écrit la configuration de [[glossary#baresip|baresip]] dans le dossier d'exécution (`baresip_config`) : en mémoire, mode 0700, **sans aucun compte dedans**. Chaque compte est donné à baresip par son socket de contrôle avec la commande `uanew`, mot de passe compris, si bien que le mot de passe n'est jamais écrit en dehors de `~/.config/osyr/call/secrets/`. La propre sortie de baresip est jetée parce qu'elle peut afficher des numéros et des adresses.
- Le socket de contrôle est un **socket Unix**, jamais un port TCP. Le module baresip d'origine `ctrl_tcp` n'écoute qu'en TCP ; `package/baresip/0001-ctrl_tcp-listen-on-a-unix-socket.patch` ajoute le socket Unix. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ctrl.py}} lui parle en JSON dans des netstrings.
- baresip n'utilise que les modules listés dans `BARESIP_MODULES` de `baresip.mk` (account, menu, ctrl_tcp, uuid, g711, opus, srtp, stun, ice, turn, pipewire, auconv, auresamp). Par défaut, un compte utilise TLS et le certificat du fournisseur est vérifié (`sip_verify_server yes`) ; un compte ajouté avec `--plain` utilise de l'UDP simple, et la commande l'en avertit.
- Quand un appel SIP est composé ou décroché, le démon démarre un annulateur d'écho pour l'appel (`mic_on`), avec {{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/call-echo-cancel.conf}} : le même fichier que celui du mode conversation ([[voice]]) avec d'autres noms de nœuds (`osyr-call-source`, `osyr-call-sink`). Si l'annulateur manque, l'appel continue avec le micro et le haut-parleur par défaut (un casque évite alors l'écho). Les appels privés ne démarrent pas cet annulateur : l'aide multimédia enregistre et joue par le micro et le haut-parleur par défaut.
- Un appel entrant montre un avis et une sonnerie que le démon fabrique lui-même ; **Super+Alt+A** décroche et **Super+Alt+H** raccroche. En mode conversation, dire « answer » fonctionne aussi, mais seulement quand rien d'autre ne joue (`other_audio_playing` dans `cli.py`), pour qu'une vidéo qui dit ce mot ne puisse pas décrocher.
- Pendant qu'un appel utilise le micro, le mode conversation le lâche et revient ensuite (`store.mic_busy`, `pause_talk` ; voir [[voice]]).

**Qui est interrogé.** Composer n'est jamais silencieux. Un numéro de téléphone coûte de l'argent, donc c'est le risque `spend`. Une adresse `sip:` est aussi `spend` quand elle peut atteindre le réseau téléphonique (un numéro comme utilisateur, le propre serveur du compte, une adresse donnée par numéro) ; seul un utilisateur qui n'est pas un numéro sur un autre domaine est `send` (`classify` dans `store.py`). Les deux interrogent à chaque fois. `op_dial` revérifie que la requête porte le jeton que seul un oui dans le chat ou au terminal produit (`store.token`) ; sans lui, la réponse est `CALL_NOT_CONFIRMED`. Le mot de passe d'un compte est tapé à une invite de terminal et ne passe jamais par un argument ni par le chat. Voir [[guards]] pour l'idée générale de qui est interrogé, et {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/contacts.py}} pour savoir comment « Ana » devient un numéro ou une adresse (l'application Contacts, ou des fichiers vCard dans `~/Contacts`).

Ce qui est gardé est décrit en haut de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/store.py}} : les comptes et l'historique sont dans le propre dossier de la personne (`~/.config/osyr`, `~/.local/share/osyr`), que les outils de l'assistant ne lisent pas. Le journal des outils n'a que des codes et des durées, jamais un numéro ni un nom. Ajouter une ligne à l'historique (`add_history`) se fait sous un verrou : les deux côtés d'un appel et le surveillant de la messagerie peuvent écrire presque au même instant, dans des fils d'un seul processus ou dans deux processus de la même personne, et le fichier est réécrit en entier. La lecture, la nouvelle ligne et l'écriture passent donc sous un verrou du processus (`_HISTORY_LOCK`) et un `flock` du dossier ; là où `flock` n'est pas disponible, le verrou du processus est tout ce qu'il y a.

## Les appels privés : le lien {#link}

`osyr call private <contact>` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}) fait ceci, dans l'ordre :

1. Il trouve le contact (il doit y en avoir exactement un) et choisit la voie (`route`) : une **sonnerie** si le contact a une carte d'appel OSYR, sinon un **lien par mail** à son adresse (`--ring` et `--mail` en imposent un ; avec plusieurs adresses la réponse est `CALL_AMBIGUOUS` et `--email` en choisit une).
2. Il interroge la personne (risque `send`), en nommant le contact et l'adresse. Le lien n'est jamais dans la question. À un terminal, la commande demande elle-même ; dans le chat, c'est le chat qui demande et renvoie un jeton.
3. Il fabrique une **salle** sur le serveur d'appels (`make_room` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}). Le secret `s` de la salle fait 32 octets aléatoires. Le **lien** est l'adresse de la page suivie de `#v1.` et de `s` en base64url. Tout ce qui est après `#` reste dans le navigateur : il n'est jamais envoyé au serveur.
4. Il envoie le lien par mail via l'application Mail (`send_link_mail`), ou une sonnerie (ci-dessous).
5. Il démarre l'appel lui-même dans un **processus détaché** (`start_session`) : le secret passe par son entrée standard, jamais sa ligne de commande. Ce processus est `private._main_session`, qui garde une `Session` jusqu'à la fin de l'appel.

Le serveur ne reçoit pas le secret. À partir de `s`, les deux côtés dérivent avec HKDF (`derive_link` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py#derive_link}}) : l'identifiant de la **salle**, un secret d'**entrée** (le serveur n'en stocke que le SHA-256, pour pouvoir distinguer un vrai invité d'un devineur), et une clé pré-partagée (`psk`) qui entre dans l'accord de clés. Une salle que personne n'ouvre vit au plus `DEFAULT_TTL` (3600 s) ; une fois rejointe, 4 heures au plus ; et un lien utilisé ne peut pas être réutilisé (le serveur garde une marque, une empreinte).

Créer une salle coûte à l'appelant une petite **preuve de travail** : le serveur donne un défi et l'appelant trouve une valeur numérique telle que le SHA-256 d'un préfixe fixe, du défi, de l'identifiant de la salle et de cette valeur commence par `POW_BITS` (16) bits à zéro (`solve_pow`). Cela freine les inondations ; les limites du serveur sont la vraie défense.

## Les appels privés : l'accord de clés {#handshake}

Cela s'exécute en Python pour OSYR ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}} qui appelle {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}) et en JavaScript dans la page ({{file:board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js}}) ; les deux donnent les mêmes octets, et les tests les comparent. Le haut de `callcrypto.js` est la définition exacte. Les deux côtés sont **a** (l'appelant, qui a fabriqué la salle) et **b** (l'invité). Les messages passent par le serveur comme des blocs opaques, dans cet ordre :

1. **b** envoie un **commit** : le SHA-256 d'un nombre aléatoire de 32 octets `nB` (`commit_of`). Il ne montre pas encore `nB`.
2. **a** répond **hello** : une clé publique **X-Wing** fraîche et sa chaîne de capacités (`CAPS` n'est que `codec=opus`, si bien que rien ne distingue OSYR d'un navigateur). [[glossary#x-wing|X-Wing]] est un échange de clés qui combine X25519 avec ML-KEM-768, un schéma post-quantique, si bien que les appels enregistrés restent sûrs même si des ordinateurs quantiques arrivent.
3. **b** encapsule un secret vers cette clé et envoie **reveal** : `nB` et le chiffré. Il envoie aussi son **confirm**.
4. **a** vérifie que `nB` correspond au commit, décapsule, et envoie son **confirm**.
5. Les deux calculent le **hachage de la transcription** de tout ce qui a été dit, et à partir du secret partagé, du `psk` et de la transcription, dérivent six valeurs (`key_schedule`) : une clé pour la signalisation (`sig`), une clé et un sel multimédia pour chaque direction, et une clé de confirmation. Un confirm est un HMAC sur la transcription ; s'il ne correspond pas, la négociation échoue (`NotSecure`).

S'engager sur `nB` avant de voir la clé empêche chaque côté d'orienter le **code de vérification**. Le code est quatre images (des émojis) choisies à partir d'un hachage de la salle, de la clé publique et de `nB` (`sas_of`, six bits chacune parmi les 64 de `SAS_EMOJI`). Les deux écrans les montrent, et les deux personnes les disent à voix haute : si elles diffèrent, quelqu'un est au milieu, et elles raccrochent. OSYR les lit aussi à voix haute avec la voix, sur cet ordinateur seulement (`osyr call say-code`).

Après cela, toute la signalisation (les offres et réponses WebRTC et les candidats réseau) est **scellée** avec AES-256-GCM sous `sig`, avec un compteur par côté (`seal_signal`) : le serveur ne voit que d'autres blocs opaques. Les messages portent un premier octet, `0x01` pour la négociation et `0x02` pour un message scellé (`_on_blob` dans `rtc.py`).

## Les appels privés : l'aide multimédia {#helper}

Python s'occupe des clés ; un programme séparé s'occupe du son. Pourquoi : le flux multimédia doit passer par une vraie pile WebRTC, et les clés doivent être détenues par un petit processus durci. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#RtcHelper}} démarre `osyr-call-rtc` et lui parle avec un objet JSON par ligne sur son entrée et sa sortie standard (le protocole est écrit en haut de `package/osyr-call-rtc/src/main.cpp`). L'aide ne voit jamais le secret du lien ; elle ne reçoit que les deux clés multimédia, avec `give_keys`, sur son entrée standard. Ses premières étapes sont `no_new_privs`, pas de core dump (un dump contiendrait les clés) et des limites sur les descripteurs et la mémoire.

Chaque trame de voix est scellée avec AES-256-GCM sous la clé de la direction avant d'être envoyée (`FrameSealer` dans `callcrypto.py`, le même dans l'aide et la page) : un en-tête avec le compteur, puis la trame complétée jusqu'à un multiple de 128 octets, si bien que chaque trame de voix a la même taille sur le fil. La clé est ratchetée tous les `FRAME_RATCHET` (2^20) trames, et le récepteur refuse les compteurs répétés ou anciens (`REPLAY_WINDOW`, 128). Une trame qui ne peut pas être scellée n'est pas envoyée.

Le **garde-fou** : l'aide remplace le micro par du silence jusqu'à ce qu'elle ait scellé et envoyé quelques trames et reçu au moins une trame scellée de l'autre côté ; si cela ne s'est pas produit 3 secondes après « connected » (`GUARD_MS` dans `main.cpp`), l'appel s'arrête avec `no_frames`. Python le revérifie (`GUARD_S`, 5 s). La personne voit le code `NOT_PRIVATE`. Ainsi, une construction où le scellage ne fait silencieusement rien ne peut pas produire un appel non protégé.

Si le chemin réseau se rompt (par exemple le wifi change), les deux côtés essaient de refaire une connexion (une **branche**) pendant `RECONNECT_S` (45 s) au plus, avec les mêmes clés et compteurs, avant que l'appel se termine avec `CONNECTION_LOST`.

## TURN {#turn}

Un chemin direct n'existe pas toujours. Une fois les clés convenues, `Peer._start_media` demande au serveur des identifiants de courte durée (`turn.cred`) et donne aussi à l'aide l'adresse du relais. Le relais ne fait passer que des trames scellées. Le serveur [[glossary#stun|STUN]] par défaut est `stun:stun.cloudflare.com:3478` (`DEFAULT_STUN`) ; la personne peut le changer dans `~/.config/osyr/call/private.json` (`settings`).

## Sonneries, cartes et identité {#rings}

Un lien par mail fonctionne pour n'importe qui. Pour un autre OSYR, il y a une façon plus agréable, la **carte d'appel** (`osyr call card`) : une clé X-Wing à long terme et une **boîte aux lettres** sur le serveur (un identifiant aléatoire). La chaîne de la carte commence par `osyr-call-card:v1.` ; vous la donnez aux personnes qui peuvent vous faire sonner (ou elle vient de l'application Contacts). `osyr call private` fait alors `box.ring` : le secret de la salle, scellé à la clé de la carte (`ring_seal`), est déposé dans la boîte aux lettres. Le service {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call-ring.service}} (désactivé jusqu'à ce que la personne l'active ; `osyr-calld-ring`) garde une longue interrogation sur la boîte aux lettres (`Listener`), ouvre chaque sonnerie, ignore les rejeux et les anciennes sonneries, et montre un avis. Vous avez `RING_ANSWER_S` (40 s) pour répondre.

Une sonnerie qui prouve la clé de carte de l'appelant donne à l'appel une **vérification d'identité** : chaque côté envoie à l'autre un chiffré vers sa clé de carte puis un MAC que seul le détenteur de la clé peut calculer (`_on_identity`) ; le flux multimédia ne démarre que lorsque c'est correct, et l'appel se termine avec `IDENTITY_FAILED` si la preuve ne vient pas dans `ID_S` (15 s). Une fois que la personne a comparé les quatre images avec ce contact, `osyr call verify` rend le contact **vérifié** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/trust.py}}) : l'appel suivant avec la même clé n'a pas besoin de comparaison ; si la clé change, un avertissement reste jusqu'à ce qu'elles comparent de nouveau.

Un appel peut aussi se terminer avant que la preuve de l'autre côté soit acceptée (`close_out` dans `private.py`). Lors d'une sonnerie par carte, une fois que les clés existent : une preuve fausse ou tardive, ou toute autre chose anormale arrivée avant elle (une preuve mal formée, un message scellé qui ne s'ouvre pas : `NOT_SECURE`), donne l'avertissement que l'autre côté n'a pas pu prouver qui il est. Une connexion perdue est signalée avec « L'appel avec {who} s'est terminé avant d'être vérifié. » Si c'est vous qui raccrochez, l'avis est l'avis habituel. Toute autre fin, par exemple quand l'autre côté raccroche le premier, donne cette phrase seule, sans accuser personne. Une sonnerie par mail la donne quelle que soit la façon dont l'appel s'est terminé. Un appel qui se termine avant que les clés existent reçoit l'avis habituel.

Une personne peut aussi avoir un **lien personnel** (`osyr call mylink`, liens `r2.`) : une adresse stable que n'importe qui peut ouvrir dans un navigateur pour la faire sonner. La page fabrique une nouvelle salle et fait sonner la boîte aux lettres du propriétaire (`link.ring`). Le propriétaire peut y fixer des horaires, et une sonnerie qui arrive hors horaires est refusée.

L'assistant ne voit jamais un lien, une carte, un code de vérification ni une adresse : ils ne sont montrés qu'à une personne devant un terminal (et mis dans le presse-papiers marqués comme sensibles). L'assistant peut savoir qu'un appel a été lancé, terminé ou a échoué, avec un code.

## Mode sonnerie : sonner avec une invitation par mail {#ring-mode}

Une sonnerie de carte exige que l'appelant ait la carte du destinataire. Le **mode sonnerie** donne le même résultat (« ça sonne comme un téléphone ») pour un
lien d'appel qui arrive **par mail**, mais seulement s'il vient d'un **contact vérifié**. Il est éteint tant que la personne ne l'allume pas et fonctionne en quatre étapes. La conception et sa revue sont dans
`docs/CALLS-PLAN.md`, section 5.10.

1. **Un secret entre deux titulaires de carte.** À la fin d'un appel avec une carte, les deux côtés peuvent calculer une **clé de sonnerie de la paire** (`Peer.pair_ring_key` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}) : un HKDF des deux
   accords de clés de cet appel et des deux clés publiques, si bien que personne d'autre ne peut la connaître et qu'elle est nouvelle à chaque appel. Une session ne la garde que pour une carte **vérifiée** (`Session.keep_pair_key`, aussitôt si le
   contact est déjà vérifié, sinon quand la personne confirme les quatre images). Elle vit dans `~/.config/osyr/call/secrets/pairkeys.json` (0600), les 3 plus récentes par carte, et disparaît quand la vérification disparaît :
   `osyr call unverify`, une clé changée, une carte remplacée (`trust.remember_pair`, le tout sous un même verrou, `locked` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ringkey.py}} ; les clés sont effacées *avant* la marque).
2. **L'étiquette.** Quand `osyr call private` envoie un lien par mail à un contact vérifié, il calcule aussi un en-tête `X-OSYR-Ring` par carte de ce contact qui a une clé de paire (4 au plus ; `ring_tag_make`) : l'identifiant court
   de la clé, l'heure, voix ou vidéo, et un MAC sur la salle, l'adresse du destinataire et les empreintes des deux cartes dans l'ordre expéditeur-destinataire (une étiquette n'est jamais vérifiée dans l'autre sens). Les plusieurs cartes viennent de la fonction
   **plusieurs cartes par contact** : un contact garde une carte principale et jusqu'à 3 autres, une par autre appareil (`osyr call card save --device`, réservé à la personne, dans un terminal ; `trust.ring_cards` liste les vérifiées). `card devices`, `card remove` et `card save --device` trouvent le contact avec {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#contact_name}} : un nom qui désigne déjà une carte, un appareil ou une marque de vérification est pris tel quel ; sinon un prénom suffit quand un seul contact correspond, plusieurs correspondances sont refusées (jamais devinées), et rien de ce qui est enregistré n'est renommé ni fusionné. Les étiquettes
   vont à Mail dans le `_meta` de la requête, jamais en argument, si bien ni un mot d'une commande ni l'assistant ne peuvent poser un en-tête, et Mail refuse une étiquette qui ne respecte pas le motif strict ([[falken-apps#host]]).
   `--video` fait la même invitation pour un appel vidéo.
3. **Le veilleur.** `osyr call mailring on` (réservé à la personne, dans un terminal : il montre ce qui va se passer, demande et propose des heures de silence) écrit `~/.config/osyr/call/mailring.json` et active l'unité utilisateur
   {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-mail-ring.service}}, qui lance {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-mail-ring}} (non vidable, sans fichier core, avec une limite de mémoire). C'est une seconde connexion IMAP au propre compte Mail de la personne, en lecture seule sur INBOX, qui attend avec IDLE et
   **ne marque, ne déplace et n'efface rien**. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailringcli.py#on_cmd}} est la commande ; l'assistant peut lancer `status`, `off` et tout ce qui rend l'appareil plus discret, et reçoit `USER_ONLY` pour ce qui le fait sonner davantage.
4. **Les vérifications, puis la sonnerie.** Pour chaque nouveau mail, `Watcher._consider` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailring.py#Watcher}} suit un ordre fixe et s'arrête au premier « non » : la forme de l'étiquette ; son identifiant de clé parmi les clés de paire de cet appareil ; exactement un lien
   d'appel du serveur configuré dans la partie en texte brut ; le MAC (`ring_tag_check`) ; la carte est **maintenant** une carte vérifiée d'un contact ; l'heure de l'étiquette face à la date du fournisseur ; un registre persistant des salles déjà vues ;
   fraîcheur (3 minutes) ; limites (3 par contact en 10 minutes, 12 par heure en tout) ; sourdine et heures de silence ; et seulement alors **`room.peek`**, avec un budget, pour qu'un flot de vieux mails n'épuise pas les limites du serveur.
   Si la salle est `gone` (l'appelant a raccroché, ou un autre appareil de la personne a répondu), rien ne sonne. Si tout passe, le veilleur confie la sonnerie à l'écouteur de carte de [[calls#rings]] par sa socket de contrôle (`ring_mail` ; l'écouteur revérifie
   l'identifiant d'utilisateur de l'autre côté, la carte et l'heure, et prend le nom dans les contacts, jamais dans le mail), ou lance le sien. Pendant qu'elle sonne, il fait un `peek` toutes les 3 secondes. Ensuite l'appel est un appel privé ordinaire et fait la preuve
   d'identité de la carte ; seule une preuve qui **est arrivée fausse** efface les clés de paire. Ce qui ne sonne pas devient un discret avis d'« appel manqué » et une ligne dans l'historique.

Tout ce qu'envoie un serveur de mail hostile est traité comme non fiable : les littéraux de plus de 64 Ko ou plus de 4 Mo pour une réponse coupent la connexion (`mailring._guard`), un mail illisible est sauté, rien de ce que dit un serveur ne met fin au veilleur, et les attentes de
reconnexion passent de 30 secondes à 15 minutes. Avec plusieurs personnes sur un ordinateur, seule la personne connectée est appelée (c'est une unité utilisateur) ; les invitations des autres restent des mails et deviennent des appels manqués à leur connexion. Ce que le
fournisseur de mail peut voir est dans le texte de consentement, `MAILRING_WORDS` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py}}, et dans l'aide.

## Le serveur d'appels {#server}

{{file:scripts/call-server.py}} est le serveur. Il « ne fait que présenter deux côtés » : un serveur HTTP Python de la bibliothèque standard avec une seule URL, `POST /api/v1`, qui prend un objet JSON avec un `op`. Les identifiants n'apparaissent jamais dans le journal d'un serveur web. Les principales opérations, telles que listées dans son en-tête :

| Op | Sens |
| --- | --- |
| `pow.challenge` | un nouveau défi de preuve de travail |
| `room.create`, `room.join` | fabriquer une salle (côté a), ou la rejoindre avec le secret d'entrée (côté b, une fois) |
| `room.send`, `room.recv` | passer un bloc à l'autre côté ; `recv` est une longue interrogation (répond après 25 s sans rien) |
| `room.peek` | lecture seule : la salle du lien attend-elle encore son invité (`waiting`) ou non (`gone`) ? Utilisé par le mode sonnerie |
| `room.end` | terminer la salle ; elle est oubliée 10 s plus tard |
| `turn.cred` | des identifiants TURN de courte durée pour les deux côtés d'une salle active |
| `box.open`, `box.ring`, `box.wait` | des boîtes aux lettres pour les sonneries |
| `link.set`, `link.get`, `link.ring`, `link.off` | le lien personnel |
| `group.*` | les salles de groupe : frapper, admettre, envoyer, recevoir, ticket sfu |

Tout vit en mémoire et rien n'est écrit sur le disque. Des limites d'octets et de temps (`MAX_BYTES`, des limites par adresse) refusent avant que la mémoire s'épuise. Le corps doit être en UTF-8 strict, et `json_depth` ({{file:scripts/call-server.py#json_depth}}) refuse un JSON imbriqué sur plus de `MAX_DEPTH` (32) niveaux avant de l'analyser : chaque requête est un objet plat, et avec Python 3.12 une imbrication profonde faisait tomber tout le serveur dans la petite pile d'un fil de requête. Une mauvaise preuve reçoit `gone`, la même réponse qu'une salle absente, si bien que la réponse ne dit à personne quelles salles existent. Comment il est installé sur ccmai.org est décrit par {{file:scripts/osyr-call.service}} (son propre compte, pas de `/home`, limite de mémoire) et {{file:scripts/osyr-call-apache.conf}} (Apache fait passer `/api/` et `/sfu/`) ; cela est hors de ce chapitre.

## La page {#page}

{{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}} est ce qu'un invité ouvre : `call.html`, `call.js`, `callcrypto.js` et les workers, avec les bibliothèques de cryptographie noble embarquées dans `vendor/` (leurs empreintes dans `vendor/HASHES`). Rien n'est chargé de l'extérieur. Le secret du lien est lu uniquement dans le fragment de l'adresse. La propre transformation audio de WebKit ne pouvait pas être utilisée sur le bureau d'OSYR (l'en-tête de `rtc.py` dit que WPE WebKit n'a pas d'Encoded Transform qui fonctionne), ce qui est la raison pour laquelle OSYR utilise l'aide plutôt que la page pour ses propres appels.

{{file:scripts/call-page-pin.py}} épingle la page : il écrit dans `call.html` une import map avec le SHA-384 de chaque module JavaScript que la page importe (les workers de modules n'ont pas d'import map, donc `transform-worker.js` et ce qu'il importe ne sont pas couverts), et écrit `csp.txt`, l'en-tête Content-Security-Policy avec le SHA-256 de cette map intégrée et aucun autre script intégré autorisé. Le test de la page le lance avec `--check`.

## Vidéo et partage d'écran {#video}

Les appels privés peuvent porter une caméra et un écran partagé, en vidéo VP8, scellés par trame comme la voix. L'aide les envoie et les reçoit mais ne **décode jamais** la vidéo de l'autre côté : elle passe les trames ouvertes, encore encodées, à `osyr-call-view`, qui les décode dans son propre bac à sable (`media.py`). `osyr-call-capture` lit la caméra ou l'écran et donne des trames brutes à l'aide par un descripteur de fichier. La caméra est verrouillée : le programme de capture n'ouvre rien tant qu'on ne lui a pas donné un mot à usage unique, et celui-ci n'est donné qu'après que la barre a dessiné « CAM call » (`CAMERA_NO_INDICATOR` sinon). Un partage d'écran entier envoie des trames noires pendant qu'une fenêtre privée (le coffre de mots de passe) est à l'écran, et la personne en est informée. Les commandes sont `osyr call camera on|off` et `osyr call share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/videocli.py}}) ; allumer une caméra est toujours un acte propre à la personne.

## La fenêtre d'appel {#window}

`osyr call window` montre l'appel jusqu'à sa fin ; `h` raccroche et `m` coupe le micro
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#window_main}}). Depuis la v0.76.0, une réponse ne compte que pour la question qui
était à l'écran quand la touche a été pressée : `y` pour vérifier, et dans un groupe `a` (admettre), `d` (refuser),
`r N` ou `q N` (retirer). Quand la personne ou l'objet de la question change, ce qui avait été tapé avant est écarté en
tant que réponse (c'est lu, et non purgé du tampon, si bien qu'un raccrochage ou une coupure du micro n'est jamais perdu), et tant que
des touches continuent d'arriver, rien ne répond encore à la nouvelle question.
Un collage est écarté en entier et ne répond jamais aux questions de la fenêtre ni ne vaut pour `h` ou `m` ; la fenêtre dit qu'il n'a pas été pris.

## Les appels de groupe {#group}

Un appel de groupe privé compte jusqu'à 8 personnes. `osyr call group` (dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcli.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/group.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/grouppeer.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcrypto.py}}) fabrique une salle de groupe ; les contacts sont appelés avec un ticket à usage unique, et toute autre personne qui a le lien du groupe **frappe** et attend dans un salon jusqu'à ce que l'hôte l'admette (`admit`, `deny`, `remove`, `lock`). Chaque paire de membres fait la négociation ci-dessus ; la voix est scellée avec des **clés d'émetteur** qui changent (époques) quand quelqu'un arrive ou part. Quand le serveur d'appels a un relais, chaque groupe l'utilise dès le départ et ne revient jamais en arrière ; jusqu'à `SFU_MAX` = 8 personnes. Sans relais, chaque paire de membres a sa propre connexion (un « maillage »), toujours par le relais [[glossary#turn-relay|TURN]], jamais un chemin direct (pas de relais veut dire `no_relay`), et au plus `MAX` = 4 y tiennent.

Le relais, **osyr-sfu** ({{dir:sfu/}}, écrit en Go avec la bibliothèque WebRTC Pion), reçoit les trames scellées de chaque membre et les transmet aux autres. Il ne détient aucune clé et n'ouvre rien ; il ne décode pas, ne mixe pas, ne choisit pas les locuteurs. Chaque membre a une connexion avec lui. Le serveur d'appels donne à un membre admis un ticket de 60 secondes (`group.sfu`) et dit au relais quand quelqu'un part (une expulsion) ou renouvelle le bail de chaque membre présent toutes les deux minutes ; une connexion non renouvelée à temps est fermée. Dans `consent.go`, le relais n'envoie du flux à une adresse que tant que cette adresse continue de répondre à ses propres vérifications, si bien qu'un membre ne peut pas lui faire envoyer une inondation à un inconnu. L'unité systemd du relais est `sfu/deploy/osyr-sfu.service`.

## Ce que cela ne fait pas {#limits}

- Le serveur d'appels et le relais voient **qui parle à qui, quand, et combien** (adresses et tailles), pas ce qui est dit.
- Le code de vérification ne protège que si les deux personnes le comparent vraiment. Un contact vérifié n'en a plus besoin ensuite.
- Une sonnerie ou un appel SIP n'arrive que pendant que le service correspondant tourne : `osyr-call.service` a besoin d'un compte, et `osyr-call-ring.service` et `osyr-mail-ring.service` sont désactivés jusqu'à ce que la personne les active (`osyr call mailring on` active le second).
- La voix est de l'Opus à débit fixe et les trames sont complétées, donc les longueurs disent peu, mais le rythme d'une conversation peut quand même être vu par le relais.
