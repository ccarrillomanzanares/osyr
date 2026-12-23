---
id: voice
title: La voix : écouter, parler et converser
short: La voix
summary: Appuyer pour parler, la dictée et la conversation mains libres : l'enregistrement avec PipeWire, Cohere Transcribe 2.0 Nano (lancé par le serveur de llama.cpp) pour les mots, les voix Piper par sherpa-onnx pour les réponses.
commit: 9db4fdde
---

## Pourquoi cette pièce existe {#why}

OSYR est fait pour des personnes qui ne veulent peut-être pas taper. L'assistant peut donc recevoir la parole et répondre à voix haute. Deux règles guident tout le code :

- **La parole ne quitte jamais l'ordinateur.** La reconnaissance (du son vers le texte) et la synthèse (du texte vers le son) s'exécutent toujours en local, même lorsque le modèle du chat est un fournisseur extérieur : seul le texte lui est envoyé (voir l'en-tête de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}}). L'audio n'est pas enregistré.
- **Cela doit fonctionner sur un vieil ordinateur lent.** Une grande partie du code consiste à ne pas affamer un processeur à quatre cœurs : une seule transcription à la fois, les modèles gardés chargés, de faibles priorités, la mesure de l'ordinateur et le choix d'une voie plus légère.

Il y a trois façons de parler, et une façon d'écouter la réponse.

| Façon | Comment la lancer | Ce qui arrive à vos mots |
| --- | --- | --- |
| Appuyer pour parler | maintenez **Super+Espace**, parlez, relâchez | le texte va dans le chat ouvert comme si vous l'aviez tapé |
| Dictée | maintenez **Super+Ctrl+Espace**, parlez, relâchez | le texte est tapé dans la fenêtre qui a le focus |
| Conversation | **Super+Alt+Espace**, ou `/talk` dans le chat | mains libres : le chat écoute tout le temps et répond à voix haute |
| (le `/voice` du chat) | tapez `/voice`, parlez, appuyez sur Entrée | comme appuyer pour parler, mais il enregistre jusqu'à Entrée |

Les trois touches sont fixées dans {{file:board/osyr/rootfs-overlay/etc/sway/config}} et appellent toutes le programme {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} (voir [[desktop]] pour savoir comment [[glossary#sway|sway]] lie les touches). Elles fonctionnent au-dessus de n'importe quelle fenêtre, sans aller au chat ; une quatrième touche, Super+A, ouvre une invite flottante pour une personne qui ne peut ni parler ni entendre. Ce que l'assistant fait de la fenêtre au premier plan, et cette invite, sont dans [[voice-anywhere]].

## Les pièces {#pieces}

| Pièce | Ce que c'est |
| --- | --- |
| **PipeWire** | le serveur de son du système. Chaque enregistrement et chaque lecture passe par lui (`pw-record`, `pw-play`). |
| **Cohere Transcribe 2.0 Nano**, lancé par `asr-server` | transforme la parole en texte. Le serveur est le `llama-server` v1.2.0 de llama.cpp, construit par {{dir:package/llama-cpp-asr/}} et installé sous `/opt/asr/bin/asr-server`. Le modèle tient en deux fichiers dans `/usr/share/osyr/models/stt` : le décodeur (Q4_K_M, 54 Mo) et l'encodeur audio (`mmproj-*.gguf`, 383 Mo). Licence : Apache-2.0. |
| Les voix **Piper**, exécutées par **sherpa-onnx** | transforment le texte en parole naturelle. Construit par {{dir:package/sherpa-onnx/}}, qui n'installe que le programme `sherpa-onnx-offline-tts` et sa bibliothèque. |
| **espeak** | une petite voix robotique : le repli pour une langue sans voix Piper, et la voix « rapide ». |
| **Annulateur d'écho** | un module PipeWire qui retire la propre voix de l'assistant de ce qu'entend le micro. |

Deux paquets servent seulement à faire fonctionner le matériel : {{dir:package/sof-bin/}} installe le micrologiciel audio d'Intel (SOF) dans `/lib/firmware/intel`, et {{dir:package/alsa-ucm-conf/}} installe les profils ALSA UCM (les descriptions qui disent au système comment la puce son d'un portable est câblée). Sans eux, certains ordinateurs ne montrent aucun micro.

Le reconnaisseur n'a pas de correctif. Le paquet {{dir:package/llama-cpp-asr/}} ne construit que le serveur (`--target llama-server`), sur le processeur, avec sa propre copie de ggml (la bibliothèque qui fait les calculs) et toutes les variantes de processeur dans `/opt/asr/lib`, si bien qu'une même image tourne sur un processeur ancien comme sur un récent. C'est un second llama.cpp parce que celui de l'assistant est plus ancien (voir [[model-server]]) et que Cohere Transcribe demande la v1.2.0 ; ses bibliothèques entreraient en conflit avec celles de l'assistant dans `/usr/lib`, il a donc son propre dossier. Sa construction laisse de côté la page web, les téléchargements, HTTPS et les sous-processus. À l'exécution, `talk.asr_argv()` le démarre avec `--host` réglé sur un socket Unix, `--no-webui --no-slots --offline` et une seule requête à la fois (`-np 1`), et `talk.asr_env()` lui donne un environnement propre (llama.cpp lit des options dans des variables `LLAMA_ARG_*`). Le socket est créé en mode 0600, dans un dossier en 0700 : aucun autre utilisateur et aucune page web ne peut l'atteindre. Le serveur démarre aussi avec un score OOM de 500 (`STT_OOM_ADJ`) : quand la mémoire manque, il part avant la session de la personne, comme le modèle de l'assistant.

Le modèle comprend 14 langues, dont six sont celles d'OSYR : espagnol, anglais, français, allemand, italien et portugais. Il ne comprend pas le catalan ; voir [[voice#catalan]].

## Appuyer pour parler, pas à pas {#ptt}

Le programme {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} a ces commandes : `start`, `stop`, `dictate`, `talk`, `ask` (Super+A, [[voice-anywhere#prompt]]), `transcribe FILE` (pour les tests) et `serve`. Chaque pression est un processus, lancé par sway.

1. **Touche enfoncée : `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}) n'autorise qu'un enregistrement à la fois. `voice.start()` démarre `pw-record` à 16 kHz, mono, 16 bits et écrit son numéro de processus dans un fichier pid. L'enregistrement, ce fichier pid et les marques de pression vivent dans la partie **cachée** du dossier d'exécution, `$XDG_RUNTIME_DIR/osyr/` (fabriquée en 0700 par `voice.private_dir`), écrits en 0600 et lus sans suivre les liens (`voice.write_private`, `read_private`), pour qu'une commande que l'assistant exécute ne puisse pas déposer ni remplacer la voix sur le point d'être comprise. Ce n'est qu'ensuite qu'il fait taire la propre voix d'OSYR (`stop_speaking`) : les commentaires disent que sur un ordinateur lent tout ce qui peut attendre passe après l'enregistreur. La pression envoie aussi un signal au chat (`FRONT_SIGNAL`) pour qu'il note quelle fenêtre était au premier plan ([[voice-anywhere#front]]).
2. **Le reconnaisseur commence à se charger pendant que vous parlez.** `ensure_server()` démarre `osyr-voice serve` en arrière-plan. Ce processus ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) exécute `asr-server` sur un socket du dossier d'exécution, avec le modèle chargé, et le garde pendant `IDLE_S` (300 secondes) après la dernière pression. Il utilise tous les cœurs sauf un (au plus 4 : `threads()`) à nice 4, si bien que le serveur de son garde un cœur et que le modèle local n'est pas affamé. Si le mode conversation a déjà un serveur en marche, c'est celui-là qui est utilisé.
3. **Touche relâchée : `osyr-voice stop`.** `ptt.stop()` arrête l'enregistreur. Un enregistrement plus court que `MIN_SECONDS` (0,6 s, dans `voice.py`) est abandonné. Si le relâchement a eu lieu avant même que la pression ait démarré l'enregistreur (une tape très rapide), un fichier marque `voice.released` dans le même dossier caché dit à la pression d'abandonner.
4. **Attendre son tour.** `ptt.queue()` donne un ticket à chaque transcription et les sert dans l'ordre, une à la fois. Le commentaire en donne la raison : deux lectures séparées à quatre threads sur quatre cœurs ont pris 31 s et 20 s pour 2 s de parole qui, seule, en prend 5.
5. **Transcrire.** `voice.recognise()` utilise le serveur chargé s'il y en a un (`ptt.transcribe_with_server`). Si l'on n'a pu en avoir aucun, il en démarre un propre à cette seule lecture et l'arrête ensuite (`ptt.transcribe_own` : plus lent, car le modèle se charge d'abord). Dans les deux cas la requête passe par `Stt` dans `talk.py` : il envoie le son en WAV à `/v1/audio/transcriptions` avec une température de 0, et l'audio de plus de 30 s (`PIECE_S`) est envoyé par morceaux coupés à ses moments les plus calmes (`pieces()`). Un texte qui se répète plus que personne ne parle est dit une seule fois (`looping`, `unloop`). Un morceau **sans voix** n'est pas envoyé du tout (`talk.has_speech` : une hauteur de son qui dure `VOICE_MIN_S`, ou `WHISPER_S`, 0,3 s, de son au-dessus de la pièce et de `SILENT_DB`, -60 dBFS, ce qui couvre le chuchotement). La raison : Cohere Transcribe invente une phrase pour le silence ; 3 s des zéros numériques d'un micro coupé sont revenues comme une phrase anglaise entière. `Stt.transcribe` saute ces morceaux et les compte dans `stt.silent`. `recognise()` ne démarre un serveur à lui que si celui qui était chargé a disparu (`OSError`, `http.client.HTTPException`) ; un serveur occupé au-delà du délai, ou qui a répondu par une erreur, lève l'erreur, car un second serveur de 490 Mo à côté ne ferait qu'aggraver les choses.
6. **Choisir la langue.** `voice.transcribe_()` suit cet ordre : la langue que vous avez fixée avec `osyr audio voice language` est donnée au modèle. Sans langue fixée, un enregistrement plus court que `SHORT_HINT_S` (3 s) est lu dans la langue attendue (la dernière entendue, ou celle du système), car les courts extraits lus sans langue sortaient moins bien. Un enregistrement plus long est lu sans langue et la langue est devinée d'après les mots (`voice.guess_language` : mots courants et lettres révélatrices de chacune des sept langues ; il faut `GUESS_MIN` mots et une avance de `GUESS_SURE`, 0,3). Quand la supposition n'est pas claire, on prend la langue attendue. La langue entendue est retenue (`heard` dans `voice.json`) seulement après deux lectures de suite d'au moins `HEARD_WORDS` (6) mots dans cette langue (`voice.remember_heard`), si bien qu'un bruit mal lu ne la change jamais. Avec `osyr audio voice detect on`, chaque phrase est devinée et reçoit une réponse dans sa propre langue. Si la langue est le catalan, rien n'est transcrit : voir [[voice#catalan]].
7. **Livrer.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#deliver}} écrit `{"text", "lang"}` dans `$XDG_RUNTIME_DIR/osyr/chat.inbox` et envoie `SIGUSR1` au chat (son pid est dans `osyr/chat.pid`, là aussi). La boîte aux lettres est écrite comme un nouveau fichier privé renommé à sa place (`inbox_put`) ; le chat la prend en la renommant d'abord et ne lit qu'un fichier ordinaire de l'utilisateur, avec un seul nom, d'au plus `INBOX_MAX` (64 Ko) (`inbox_take`). Jusqu'à la v0.70.0, la boîte aux lettres était en haut du dossier d'exécution, où n'importe quel programme de la personne pouvait écrire des mots que le chat prenait pour de la parole. Si un message précédent n'a pas encore été lu, les nouveaux mots sont ajoutés après lui. Si aucun chat n'est ouvert, vous entendez « No chat window is open. » (Aucune fenêtre de chat n'est ouverte.) ([[assistant]] explique ce que le chat en fait ; [[when-you-speak]] suit tout le chemin.)

Chaque pression laisse une ligne dans le journal des outils (`voice start`, `voice stop`) avec des nombres et des mots fixes, jamais les mots que vous avez dits : combien de temps la touche a été tenue par rapport à l'audio gardé, le temps jusqu'au premier audio, quel serveur a répondu, l'attente dans la file. Des codes comme `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` disent comment cela s'est terminé.

:::note
Jusqu'à la v0.63.0, le reconnaisseur était whisper.cpp, avec un modèle « rapide » et un modèle « précis ». Cohere Transcribe s'est montré à la fois plus rapide et bien plus précis sur l'ordinateur de test : il y a donc un seul modèle maintenant, et rien à choisir.
:::

## La dictée {#dictation}

`osyr-voice dictate` fait les étapes 3 à 6 puis tape le texte avec `wtype` dans la fenêtre qui a le focus au lieu de le livrer au chat (`dictate()` dans `osyr-voice`). Rien n'est livré si le texte est vide (`NOTHING_HEARD`).

## Parler : `voice.speak()` {#speak}

Toute partie d'OSYR qui a besoin de dire quelque chose appelle `speak()` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}} : les réponses du chat, les rappels, les avertissements de batterie. Elle ne bloque jamais. Ce qu'elle fait :

- **Saute** si appuyer pour parler enregistre (`VOICE_MIC_OPEN`) : le micro ne doit pas entendre OSYR.
- **Choisit le moteur** avec `tts_engine()` : [[glossary#piper|Piper]] si la langue a une voix dans `/usr/share/osyr/models/piper/<lang>` et que le choix de la personne (`osyr audio voice engine auto|natural|fast`) le permet ; en `auto`, [[glossary#espeak|espeak]] est utilisé quand le mode conversation a mesuré Piper comme trop lent ici (voir « La voix naturelle est-elle trop lente ici ? » plus bas).
- **Démarre un groupe de processus de voix** et l'enregistre dans `.../osyr/speaking`. Une nouvelle voix coupe les plus anciennes (`stop_speaking`), sauf un avis (`wait=True`), qui attend jusqu'à `WAIT_MAX` (30 s) la voix en cours.
- **Avec Piper**, la réponse est coupée en phrases (`sentences()`) et écrite dans un fichier, et {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper}} les lit une par une : pendant que l'une joue par `pw-play`, la suivante est synthétisée, si bien que la parole commence en quelques secondes même pour une longue réponse. Une phrase qui joue beaucoup trop longtemps (une carte son qui cesse de prendre des échantillons) est coupée par `timeout`.
- **Avec espeak**, le texte n'est jamais sur une ligne de commande (n'importe quel utilisateur pourrait le lire dans `/proc`) : il est écrit dans un fichier privé, ouvert, et le fichier est supprimé avant que la voix démarre.
- **Quand la voix se termine**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done}} écrit une ligne dans le journal des outils (moteur, langue, durée, code de sortie, la fin des erreurs mais jamais le texte dit) et, en cas d'échec, laisse un mot pour que le chat le dise une fois à la personne (« The voice (piper/espeak) could not speak » (La voix (piper/espeak) n'a pas pu parler)).

## Le mode conversation {#talk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} est le plus gros fichier de cette pièce (environ 4 000 lignes). Le processus du chat le possède : `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) n'est activé et désactivé que par la personne. `Talk._start()` fait ceci, dans l'ordre :

1. Si un appel utilise le micro, il ne démarre pas (les appels prennent le micro, voir [[calls]]).
2. Il arrête le serveur chargé d'appuyer pour parler (deux modèles ne tiendraient pas dans la mémoire d'un petit ordinateur).
3. **Vérification de la langue.** Si la langue à écouter est le catalan (`unheard_language`), il ne démarre pas et le dit clairement ([[voice#catalan]]).
4. **Test de vitesse** (`speed_check`) : il transcrit une phrase de test avec le modèle de l'image et garde le résultat dans `talk-speed.json` (dans `~/.local/state/osyr`). Plus lent que `TOO_SLOW` (6 s, mesuré deux fois), le mode n'est pas proposé et dit d'utiliser appuyer pour parler. La même vérification dit si Piper est trop lent.
5. Il démarre son propre `asr-server` (classe `Stt`) sur un socket en mode 0600.
6. Il choisit d'utiliser ou non l'annulateur d'écho (`choose_echo`) : activé, sauf si vous l'avez désactivé ou que l'ordinateur a été mesuré lent ; alors il parle sans l'annulateur et n'écoute pas pendant qu'il parle (mode « light »).
7. Il démarre l'**annulateur d'écho** (classe `EchoCancel`) : `pipewire -c talk-echo-cancel.conf`, un client [[glossary#pipewire|PipeWire]] à lui, à nice -11 (voir plus bas). Le chat enregistre alors depuis `osyr-talk-source` et joue sa voix vers `osyr-talk-sink`, pour que l'annulateur puisse retirer la voix du micro et que vous puissiez parler par-dessus l'assistant.
8. Il ouvre le micro : `pw-record --raw` dans un tube (pas de fichier), et démarre deux threads : l'écouteur et un chien de garde.

L'écouteur découpe le flux de trames de 20 ms en énoncés avec `Vad`, un petit détecteur de voix : une trame est « voisée » quand elle est 10 dB au-dessus d'un plancher de bruit qui suit la pièce, et la parole commence quand 6 des 10 dernières trames le sont. Un énoncé se termine après `END_MS` (700 ms) de silence, ou est coupé à une pause à `MAX_S` (20 s). Les sons sans voix (taper, des coups, une toux) sont laissés passer sans appeler le reconnaisseur (`voice_seconds` cherche une hauteur de son qui dure aussi longtemps qu'une voyelle ; `has_speech` laisse aussi passer un chuchotement, mais jamais le silence numérique, un souffle ou un ronflement). Un extrait de 2,5 s ou plus avec moins de 0,5 s de voix est aussi laissé passer (`sparse`, `SPARSE_CLIP_S`, `SPARSE_VOICE_S` ; la voix est comptée une seule fois, par l'écouteur) : un pic de hauteur dans un long bruit, pas un mot. Les vraies réponses courtes dans une pièce calme sont des extraits de 0,5 à 1,2 s, et de 1,5 à 2,3 s avec un souffle ou des touches juste après le mot, si bien que la limite se place au-dessus ; un mot suivi de 2 s ou plus de touches serait laissé passer lui aussi (accepté ; chaque énoncé est tracé avec `voice_s` et `peak_over_floor_db`, et un extrait qui a coupé la parole de l'assistant n'est jamais jugé ainsi). Puis `Talk._heard()` transcrit, écarte les hallucinations et les boucles (un texte dans une écriture d'aucune langue écoutée par OSYR, comme `うん。`, est écarté par `OTHER_SCRIPT` dans `clean_text` ; et dans le mode conversation seulement, un texte dont au moins la moitié des mots ont une lettre hors des alphabets des sept langues du projet (`word_counts`, une liste autorisée, `PROJECT_LETTERS` ; « Mày ơi » 1 mot sur 2 et le grec sont écartés, « llama a Bjørn » 1 sur 3 est gardé entier ; un nom étranger dit seul est écarté aussi, accepté ; la parole poussée et les réunions ne l'utilisent pas)), écarte un texte qui a trop de mots pour le peu de voix qu'il y avait (`invented` : plus de `WORDS_FREE`, 3, plus `WORDS_PER_VOICED_S`, 12, par seconde de voix ; il remplace une garde fondée sur la confiance du reconnaisseur, que ce serveur ne donne pas), écarte ce qui est la propre voix de l'assistant qui revient (`echo_of`), et retient une phrase qui finit par un mot comme « the » ou « de » pendant `HOLD_S` (2,5 s) pour la joindre à la suite. Ce n'est qu'alors qu'il livre le texte au chat.

Deux autres règles évitent que le mode réponde à ce qui n'était pas une demande, ou qu'il reste sourd sans prévenir :

- **Bruits de fond.** Si tout l'énoncé est un son de celui qui écoute ou un mot de « continue » (`mhm`, `uh huh`, `aha`, `ajá` et, en anglais, `right right`, `i see`, `got it` : les ensembles `BACKCHANNEL`, que vérifie `backchannel()`), il est laissé passer en silence et seulement noté comme bruit avec le motif `backchannel`. Les mots qui répondent à une question (yes, sí, vale, ok...) ne sont jamais dans ces ensembles. Il compte comme une réponse, et passe, tant que l'assistant en attend une : `Talk.asked()` est vrai pendant `ASK_WINDOW_S` (120 s) après une réponse qui s'est terminée par une question (`_note_reply` regarde chaque phrase que dit l'assistant).
- **« Je ne vous entends pas bien ».** `Talk._rejected()` compte à la suite les énoncés qui avaient de la voix et n'ont pourtant abouti à rien (les motifs de `REJECT_REASONS` : `no words`, `unclear`, `sparse voice`) ; un énoncé retenu remet le compte à zéro. Ne comptent jamais un clic de touche, un coup, les mots inventés pour un bourdonnement ni un bruit de fond : ils ne disent rien du microphone. Après `DEAF_RUN` (3) à la suite, ou 2 à la suite quand le premier date de `DEAF_PAIR_S` (20 s) ou plus, `Talk._tell_deaf()` affiche et dit, une fois par conversation, que la personne n'est pas bien entendue, avec le nom du microphone utilisé. S'il y a un autre microphone, il ajoute comment changer : `osyr audio mic use headset` pour un casque, `osyr audio mic use computer` pour revenir du casque à l'ordinateur, et `osyr audio mic list` dans les autres cas. Les phrases existent dans les sept langues (`deaf`, `deaf_headset`, `deaf_computer`, `deaf_other` dans `WORDS`).

Quand vous parlez par-dessus la réponse (**barge-in**, interruption), `barge_in()` coupe la voix aussitôt ; la réponse du modèle s'arrête à son morceau suivant. La réponse est dite phrase par phrase à mesure que le modèle l'écrit (`Sentences`, `Speaker`).

Le chien de garde désactive le mode après `IDLE_S` (300 s) sans parole, quand le micro cale, ou quand l'annulateur d'écho meurt, en disant toujours pourquoi. Quand un appel démarre, `pause_for_call()` lâche le micro et le mode revient tout seul quand l'appel se termine.

## Quel micro : une règle pour toute écoute {#micpick}

*Nouveau dans la v0.72.0.* Dans v0.71.0 la règle était « jamais le micro d'un casque tout seul », parce qu'enregistrer depuis lui fait passer le casque de la qualité musique à son profil mains libres, et sur un vrai portable ce passage a coupé la liaison une fois. Cette règle avait un effet pire : une personne qui coupait le casque avec son propre bouton croyait qu'OSYR ne l'entendait pas, alors que le mode conversation écoutait avec le micro du portable. Le propriétaire a décidé autrement, et {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} est désormais le seul endroit qui décide quel micro l'écoute propre d'OSYR utilise : le mode conversation, appuyer pour parler, la dictée, l'invite flottante, le test du micro d'`osyr audio` et les enregistrements de réunions. Les appels et les enregistrements d'écran avec micro gardent leur propre choix. La règle, dans l'ordre ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py#decide}}) :

1. **Celui que la personne a choisi** (`osyr audio mic use`, gardé dans `voice.json` sous `mic`), et rien d'autre : s'il n'est pas là, l'écoute ne démarre pas et le dit (`MicMissing`, code `MIC_MISSING`).
2. **Sinon un casque connecté avec micro.** Seul un vrai casque compte (`is_headset_node`) : la source stable `bluez_input.<adresse>` de WirePlumber, pas un téléphone ni un lecteur qui envoient leur son ici.
3. **Sinon le micro par défaut** (ou le premier vrai micro quand le défaut n'est pas un micro).

Le nœud est **fixé** pour toute l'écoute : `record_argv()` donne à `pw-record` `--target <nœud>` et `node.dont-reconnect`, et le mode conversation fait pareil pour le flux de capture de l'annulateur d'écho. Sans cela, WirePlumber déplace en silence vers le défaut un flux dont l'appareil a disparu. Un casque est toujours enregistré depuis son nœud stable, et OSYR ne fixe aucun profil : WirePlumber le passe en mains libres tant que le flux est relié et de nouveau en musique 2 s après (`micpick.is_headset_profile`, `audio.wait_headset_profile` pour la vérification qui attend le changement). Quand le micro d'un casque est utilisé, le mode conversation le dit au démarrage, avec l'avertissement que le son du casque est de moins bonne qualité pendant qu'il écoute et que son bouton de sourdine coupe OSYR.

Appuyer pour parler décide avec `micpick.target()` et garde la décision 30 s (`CACHE_S`, dans `mic-pick.json` du dossier caché d'exécution), car lire PipeWire avant chaque appui couperait les premiers mots ; choisir un micro, ou qu'un casque se connecte ou parte, l'abandonne (`forget()`). Si le micro diffère de celui de la dernière fois, l'appui le dit une fois. Le mode conversation (`Talk`) regarde toutes les 3 s (`LOOK_S`, dans son propre fil, avec `micpick.node_names`) : quand son micro manque deux regards de suite (`LOST_LOOKS`), `Talk.mic_lost` éteint le mode et le dit à l'écran et à voix haute dans les sept langues, et **n'écoute jamais avec un autre micro à la place** ; un casque qui se connecte plus tard est proposé une fois, jamais pris ; et un nouveau choix de la personne (fait aussi par l'assistant) déplace le mode quand personne ne parle, en rouvrant seulement l'enregistreur et l'annulateur, pas le reconnaisseur. Un appel qui met le mode en pause le ramène sur le même micro, ou le laisse éteint en disant qu'il a été perdu.

Le côté de la personne est `osyr audio mic list` (les micros, numérotés, et celui qu'OSYR utilise) et `osyr audio mic use [auto|headset|computer|<numéro>]` (voir [[voice#audio]]) ; la description de l'outil `osyr` dans `osyr-chat` donne les deux à l'assistant. Les journaux ne gardent que des codes (`MIC_HEADSET`, `MIC_CHOSEN`, `MIC_DEFAULT`, `MIC_MISSING`, `MIC_UNREADABLE`, `NO_MIC`, `MIC_LOST`), jamais l'adresse ni le nom d'un casque (`public()` les masque).

## La voix naturelle est-elle trop lente ici ? {#tts-engine}

En `auto`, `tts_engine()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#tts_engine}}) répond `piper` sauf si une mesure dit que la voix naturelle est trop lente. La mesure est `measure_tts()` dans `talk.py` : Piper dit une phrase courte, chronométrée comme le mode conversation l'exécute. Elle est lente si elle dure plus de `TTS_SLOW_S` (2,0 s), ou plus de `TTS_SLOW_RTF` (0,7) de la durée de la phrase elle-même. (Jusqu'au 22 décembre 2026 les limites étaient 1,5 s et 0,5 : un portable dont le modèle local occupait le processeur gardait la voix robotique même avec un fournisseur distant, où Piper va bien.) La mesure est conservée avec ses conditions, dans `talk-speed.json` :

- **Fournisseur.** `provider` vaut `local` ou `remote` (`voice.provider_kind()`) : le modèle local occupe le processeur quand il travaille, un modèle distant non.
- **Processeur occupé.** Si la pression CPU du noyau sur les 10 dernières secondes (`/proc/pressure/cpu`) dépasse `BUSY_PRESSURE` (25) avant ou après une lecture lente (`cpu_busy()`), la lecture est `uncertain`, ne compte jamais comme lente et est refaite au prochain `/talk`. Après `UNCERTAIN_MAX` (3) lectures incertaines de suite, la lecture compte telle quelle (`settle_tts`).

`voice.tts_stale()` dit quand il faut mesurer de nouveau (pas de mesure, une mesure incertaine, ou prise avec un autre fournisseur que l'actuel) ; `tts_engine()` n'utilise une mesure lente que si elle n'est pas périmée, et sinon répond Piper. `speed_check` ne mesure alors de nouveau que la voix, pas le modèle de parole vers texte. L'avis « J'utilise la voix rapide... » (`FAST_VOICE`) est dit une fois ; il indique maintenant quoi dire pour changer (`utilise la voix naturelle`), et quand la voix naturelle était revenue et retombe, il est dit de nouveau (`_tell_engine`). `osyr audio voice` explique le verdict : `engine_line()` dans `audio.py` dit quel moteur parle, pourquoi, combien a duré la phrase courte et quand (`voice.tts_measured_when()`), et l'unique commande qui le change.

## La configuration de l'annulateur d'écho {#echo}

{{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf}} charge le `libpipewire-module-echo-cancel` de PipeWire avec la bibliothèque webrtc. Les commentaires du fichier contiennent les leçons : le cycle est fixé à 1920 échantillons à 48 kHz (40 ms) parce que l'arrondi par défaut de PipeWire donnait une voix hachée sur le portable de test ; le gain automatique est désactivé parce qu'il montait une pièce calme au volume d'une voix. Ses nœuds ne sont jamais le micro par défaut de la session. Si le greffon webrtc manque, `Talk` ne le démarre pas et relève à la place le seuil du détecteur. Les appels utilisent une copie avec d'autres noms de nœuds ([[calls]]).

{{file:board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf}} permet aux personnes du groupe `osyr-people` (et à `osyr` de la clé USB) d'abaisser la valeur nice d'un processus à -11, ce qui est l'endroit où s'exécute l'annulateur, comme PipeWire. Il n'accorde jamais de priorité temps réel.

## Le niveau du micro {#miclevel}

Un micro réglé trop fort fait un son **saturé** (des pics coupés à plat), et le reconnaisseur le lit comme rien. Le rapport qui a conduit à {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} venait d'un ordinateur dont l'amplification du micro et le gain de capture étaient au maximum : 12 à 16 % des trames saturaient. Le module lit et change le propre gain de la carte son par `amixer`, ou le volume de la source PipeWire. En mode conversation, quand deux secondes de parole ont plus de `CLIP_HIGH` (2 %) de leurs trames saturées, il abaisse le gain d'un cran et mesure de nouveau, jamais sous un plancher ; la personne en est informée une fois. Après un enregistrement d'appui pour parler, `review_wav()` fait de même, au plus un cran par enregistrement, et un avis le dit. Les niveaux sont gardés par micro dans `~/.local/state/osyr/mic-level.json` ; seul un niveau que la personne a choisi (`osyr audio mic level`) est remis au début de la session (une ligne de la configuration de sway) et quand le mode conversation démarre. Une source sans carte ALSA en dessous (Bluetooth, virtuelle) est laissée tranquille.

L'écrêtage n'est pas le seul signe. Un rapport du 22 décembre 2026 (un portable HP dont le microphone intégré était au maximum de la carte) a montré un microphone si chaud que presque tous les énoncés étaient laissés passer comme bruit, sans que rien n'écrête dans les trames que la surveillance juge. La surveillance (`Watch` dans `miclevel.py`) agit donc aussi d'après ce que le mode conversation laisse passer :

- **D'après ce qui a été laissé passer.** `Watch.rejected()` est informée de chaque énoncé que `Talk` a laissé passer comme bruit ou n'a pas compris. `REJECTED_IN_A_ROW` (2) à la suite, avec le plancher de bruit de la pièce au-dessus de `HOT_FLOOR_DB` (-50 dBFS) ou avec écrêtage, baissent le niveau d'un pas, au plus `REJECTED_MAX` (3) pas en tout ; un énoncé retenu remet le compte à zéro (`heard()`).
- **Au démarrage.** `Watch.start_check()` : `Talk` l'appelle 3 s après le début de la session (trame 150) et, si elle a fait un pas, une seconde fois 1,5 s plus tard, seulement tant que l'assistant se tait. Si le contrôle de capture d'une carte ALSA est au maximum (`capture_at_max()` : une carte après un démarrage) et que le plancher de bruit est élevé, elle fait un pas (3 dB) chaque fois, `START_STEPS` (2) en tout. Elle ne vaut pas pour un casque Bluetooth, une source sans carte ni un niveau choisi par la personne. Elle ne fixe pas de plafond, car rien n'a écrêté : si la personne est entendue trop bas ensuite, le niveau peut être remonté.
- **La voix de l'assistant ne compte pas comme écrêtage.** Un haut-parleur près du microphone produisait « 21 % » et un avertissement « trop fort » sans que personne ne parle ; les trames écrêtées pendant que l'assistant parle (`Talk._speaking()`) sont donc exclues et notées à part (`own_voice_clipped_pct`).

## La commande `osyr audio` {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} enregistre `osyr audio` (`register()`) ; il lit l'état avec `pw-dump` et change le volume avec `wpctl`. Le volume maximum est 100 %.

| Commande | Ce qu'elle fait |
| --- | --- |
| `osyr audio status` | la sortie et le micro utilisés et leur volume, et (v0.72.0) `listening` : le micro avec lequel OSYR écoute, pourquoi, le choix et comment le changer |
| `osyr audio volume [up\|down\|0-100] [--mic]` | montrer ou fixer le volume (par pas de 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | couper la sortie (ou le micro) |
| `osyr audio mic [mute\|unmute\|level\|check]` | le micro avec lequel OSYR écoute (pas le défaut, s'ils diffèrent ; v0.72.0) : le couper, fixer le gain de la carte (`low`, `medium`, `high`, un pourcentage, `auto`), ou enregistrer quelques secondes et juger le son |
| `osyr audio mic list` | (v0.72.0) les micros, numérotés, avec celui qu'OSYR utilise marqué |
| `osyr audio mic use [auto\|headset\|computer\|<numéro>]` | (v0.72.0) choisir le micro, gardé dans `voice.json` jusqu'au changement ; seul, il dit lequel et pourquoi |
| `osyr audio test [text]` | dire une phrase de test avec espeak |
| `osyr audio voice status` | voix, locuteur, mode d'écoute, moteur utilisé et pourquoi (la mesure et quand elle a été prise, et la commande pour le changer) |
| `osyr audio voice speaker N` | quel locuteur de la voix Piper de la langue lit à voix haute |
| `osyr audio voice language CODE\|auto` | la langue que vous parlez |
| `osyr audio voice engine auto\|natural\|fast` | Piper ou espeak |
| `osyr audio voice listen` | n'est plus un choix : il dit qu'il y a un seul modèle et supprime l'ancien choix enregistré |
| `osyr audio voice echo on\|off\|auto` | l'annulateur d'écho en mode conversation |
| `osyr audio voice interrupt on\|off` | si parler par-dessus la voix l'arrête |
| `osyr audio voice detect on\|off` | détecter la langue de chaque phrase |

Les choix sont enregistrés dans `~/.config/osyr/voice.json` (`PREFS` dans `voice.py`). Les échecs sont des objets `Result` avec des codes comme `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `AUDIO_BAD_MIC`, `AUDIO_UNREADABLE`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER` (voir [[osyr-cli]]).

## Le catalan n'est pas écouté {#catalan}

Cohere Transcribe ne connaît pas le catalan. Sur l'ordinateur de test (17 déc. 2026), 76 % des mots d'une phrase en catalan étaient faux, lus comme de l'espagnol. OSYR ne le cache pas : `voice.check_heard()` lève `LanguageNotHeard` pour une langue de `NOT_HEARD` (`("ca",)`), et la personne reçoit `voice.not_heard_line()`, une phrase dans sa propre langue qui dit qu'on ne peut pas encore écouter en catalan, qu'il faut écrire ou choisir une autre langue, et qu'OSYR parle toujours catalan. Il en va de même pour appuyer pour parler, le mode conversation, `osyr audio voice language ca` (enregistré, avec cette phrase), `osyr audio voice` (état) et les réunions (`MEETING_LANGUAGE_NOT_HEARD`, voir [[everyday-tools]]).

Quand le catalan n'est qu'une **supposition** (aucune langue fixée), il n'est refusé qu'avec des preuves : `voice.guessed_catalan()` exige `CATALAN_ONLY_MIN` (2) mots catalans et d'aucune autre langue connue d'OSYR (`voice.catalan_only`), ou un « l·l ». Un refus à tort est pire qu'un refus manqué : « Va a ser difícil » est de l'espagnol, et « va » est aussi un mot de l'espagnol, du français, de l'italien et du portugais. Sans cette preuve, la langue attendue est utilisée.

## Ce que cela ne fait pas {#limits}

- Il n'écoute pas tout le temps : appuyer pour parler et la conversation sont lancés par la personne. Aucun mot ne le réveille.
- Le mode conversation n'a pas de mot d'éveil et s'arrête après cinq minutes sans parole.
- Pendant qu'appuyer pour parler enregistre, OSYR reste silencieux ; une tape très rapide n'enregistre rien.
- Il ne peut pas écouter en catalan (section précédente).
