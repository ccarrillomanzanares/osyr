---
id: voice-anywhere
title: La voix partout : la fenêtre au premier plan et l'invite flottante
short: La voix partout
summary: Comment appuyer pour parler, le mode conversation et une invite flottante (Super+A) atteignent l'assistant depuis n'importe quelle fenêtre : la fenêtre au premier plan figée par le système, l'outil front, les questions posées là où est la personne, et des tours qui laissent le bureau comme il était.
commit: 259f4a4b
---

## Pourquoi cette pièce existe {#why}

L'assistant vit dans une fenêtre de chat sur le premier espace de travail. Jusqu'à la v0.70.0, une personne qui parlait avec appuyer pour parler depuis une autre fenêtre recevait une réponse à voix haute, mais toute question que l'assistant devait poser (« puis-je faire cela ? ») ne pouvait recevoir de réponse que dans le terminal du chat, et certains outils amenaient la personne sur un autre espace de travail. Une personne qui ne peut ni parler ni entendre n'avait aucun moyen de répondre sans aller au chat.

Cette pièce rend l'assistant utilisable depuis n'importe quelle fenêtre, en quatre parties :

1. **La fenêtre au premier plan** est notée par le système quand une demande commence, jamais nommée par le modèle.
2. **L'outil `front`** laisse le modèle regarder cette fenêtre, seulement quand la personne parle de l'écran (« ce courriel », « ce que j'ai ici »), et seulement par le propre lecteur de l'application et ses règles.
3. **L'invite flottante** (Super+A) est une petite fenêtre au-dessus de toute autre, où la personne tape à l'assistant et lit ses réponses : la même conversation que le chat.
4. **Les tours « à l'écart » ne bougent rien** : une demande faite quand la personne n'est pas dans le chat ne change ni bureau ni focus, sauf si la personne a demandé à voir quelque chose.

Tout se passe encore dans le processus du chat (`osyr-chat`, [[assistant]]) : c'est le seul endroit où vit la conversation. La voix elle-même est expliquée dans [[voice]].

:::why
Chaque partie suit une seule règle : ce que le système sait (quelle fenêtre avait le focus, quelles touches la personne a pressées) est digne de confiance ; ce que dit une page, un courriel ou le modèle ne l'est pas. La fenêtre est donc figée d'après les propres événements de sway, l'outil n'a pas d'arguments, et une question n'a de réponse que par une touche que la personne presse dans une fenêtre que le chat a démarrée.
:::

## La fenêtre au premier plan {#front}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py}} tient le relevé. Son {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#Watcher}} est un thread du chat qui exécute `swaymsg -t subscribe` et garde, à chaque instant, la dernière fenêtre ayant eu le focus qui n'est ni celle du chat ni celle de l'invite flottante (leurs pid sont laissés de côté). Quand une demande commence, le chat copie cette fenêtre dedans (`Watcher.freeze`) :

| Demande | Quand la fenêtre est figée |
| --- | --- |
| appuyer pour parler | à la pression de la touche : `osyr-voice start` envoie au chat `FRONT_SIGNAL` (`SIGRTMIN+6`) |
| mode conversation | au début de chaque énoncé (`on_speech` de `Talk`, [[voice#talk]]) |
| l'invite flottante | quand Super+A l'ouvre |
| tapé dans le chat | à Entrée |

Le relevé figé (`Snapshot`) nomme la fenêtre par l'identifiant de conteneur de sway, son pid avec l'heure de démarrage du pid, et son id d'application. Quand il est lu plus tard et que l'un des trois diffère, la réponse est `FRONT_GONE`. Un programme peut tout au plus faire figer au chat le vrai focus de sway à ce moment ; rien ne peut écrire une fenêtre dans le relevé.

`front.is_away` décide si une demande est une demande **à l'écart** : une demande par la voix, entendue ou par l'invite, dont la personne n'était pas dans la fenêtre du chat quand elle a été figée. Ce qui est tapé dans le chat n'est jamais à l'écart.

## L'outil `front` {#front-tool}

Le chat offre toujours au modèle un outil `front`. Il ne prend aucun argument et sert aux phrases qui parlent de l'écran. Le `tool_front` du chat appelle {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#describe}}, qui procède dans cet ordre :

1. Aucune fenêtre figée (la personne était dans le chat) : `FRONT_NONE`. Un second appel dans le même tour : `REPEATED`.
2. L'écran est verrouillé : `FRONT_LOCKED`. Quelque chose de privé est à l'écran (la fenêtre du coffre, un mot de passe affiché, un secret, la vidéo d'un appel ; les codes de `passwords/onscreen.py`) : `FRONT_GUARDED`.
3. La fenêtre a disparu ou changé : `FRONT_GONE`.
4. `classify` trie la fenêtre : celle d'OSYR (le coffre, la fenêtre de secret, la vidéo d'un appel, la question de réunion, une invite flottante que le chat n'a pas démarrée, tout id en `osyr-` ou `falken-` dont il n'est pas prouvé qu'il est ce qu'il nomme) n'est jamais lue (`FRONT_OWN`) ; un terminal n'est jamais lu (`FRONT_TERMINAL`) ; une fenêtre de la boîte ou d'un autre programme n'a pas de lecteur (`FRONT_NO_READER`).
5. Une vue Falken (une fenêtre qu'une application a ouverte pour montrer quelque chose) est relue par la propre capacité de lecture de cette application ; un onglet du navigateur Falken par `browser read` ; Firefox seulement quand la personne a autorisé l'assistant à travailler dans Firefox et a regardé cette fenêtre Firefox en dernier (sinon `FRONT_NOT_ALLOWED` ou `FRONT_MISMATCH`).

L'étape 5 ne lit jamais la fenêtre elle-même : l'arbre de sway, `/proc` et le fichier de requête d'une vue disent seulement **laquelle** c'est. Le contenu vient de `run_app` ([[assistant]]), si bien que chaque règle d'un appel d'application s'applique : la question pour un fournisseur extérieur, la question d'envoi après un remplissage du coffre, et la marque de contenu extérieur à la fin du résultat, qui souille le tour. Le titre d'un programme n'est donné qu'à un modèle local, marqué comme contenu extérieur, et jamais celui d'un navigateur.

Chaque appel laisse une ligne atténuée dans le chat, aussi dans l'invite et dans l'avis « à l'écart » (`visible_line`) : `[looked at: Mail]`, `[looked at: a terminal (not read)]`, `[could not look: the screen is locked]`. Un regard que la personne n'a pas demandé se voit. La trace ne garde que des codes, jamais un titre ni le texte d'une page.

L'outil `front` est refusé dans un tour qui a déjà lu du contenu extérieur (une page, un courriel, un résultat d'outil marqué comme contenu extérieur).

## Les tours à l'écart laissent le bureau comme il était {#away}

Quand un tour est à l'écart, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.application_env}} donne à chaque appel d'application `FALKEN_STAY=1` dans son environnement (jamais hérité de celui du chat). Le navigateur Falken ouvre alors et change d'onglet sans amener la personne sur son espace de travail, sauf si l'appel dit que la personne a demandé à le voir (`screen=true` ; [[falken-apps]]). `osyr app run` ramène la personne à l'espace de travail où elle était quand un programme ne démarre pas ([[the-box#app]]). La réponse de Super+Espace est dite comme avant ; avec l'invite fermée, un tour de voix à l'écart montre aussi deux avis discrets (`ask.notice_heard`, `ask.notice_answer`). Ces avis ne portent aucun mot de la conversation : l'un dit que la demande a été entendue, l'autre que la réponse est prête et que Super+A la montre.

## L'invite flottante {#prompt}

Super+A lance `osyr-voice ask`, qui envoie au chat `ASK_SIGNAL` (`SIGRTMIN+7`). Sans chat ouvert, un avis le dit. Le {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py#Server}} du chat ouvre alors la fenêtre, ou donne le focus à celle qui est ouverte :

1. Il refuse tant que l'écran est verrouillé, et ferme la fenêtre quand le verrou monte.
2. Il termine d'abord une fenêtre en plein écran (`end_fullscreen`), si bien que l'invite n'est jamais cachée sous une page qui en dessine une fausse, et la barre montre `● ASK` tant que la vraie invite est affichée (`osyr-status` interroge `ask.live_window`).
3. Il fabrique un socket dans le dossier d'exécution caché (`$XDG_RUNTIME_DIR/osyr/`, 0700) et un jeton aléatoire, et démarre {{file:board/osyr/rootfs-overlay/usr/bin/osyr-ask}} dans une fenêtre foot (id d'application `osyr-ask`) avec le jeton dans son environnement, jamais sur sa ligne de commande. La fenêtre le sort aussitôt de son environnement.
4. Il n'accepte qu'un seul pair : un processus du même utilisateur, sous la fenêtre foot qu'il a démarrée, qui dit le jeton (comparé en temps constant). Tout le reste est fermé et tracé.

La fenêtre montre les trois derniers échanges (`HISTORY_EXCHANGES`), puis le tour tel qu'il s'écrit. Chaque ligne tapée est mise en file pour le chat comme un message `prompt` (`Server.line`) et traitée comme les mots tapés de la personne. Une ligne qui ressemble à un mot de passe est refusée et n'est pas envoyée. Seules certaines commandes du chat y fonctionnent (`SLASH_OK` : `/new`, `/talk`, `/look`, `/stop` et quelques autres) ; `/stop` arrête le tour en cours, comme dans le chat. Les autres, et tout mot de passe ou secret, demandent la propre fenêtre du chat, et l'invite le dit. Le texte envoyé à la fenêtre est nettoyé deux fois (par le chat et par `osyr-ask`) : seuls des caractères imprimables arrivent au terminal, jamais une séquence de contrôle, un balisage ou un lien. Échap sur une ligne vide la ferme.

## Les questions vont là où est la personne {#questions}

Le `where_person` du chat décide où une question de consentement est posée : dans le terminal du chat tant que la fenêtre du chat a le focus, comme avant ; sinon dans l'invite flottante (`ask_in_prompt`, ouverte au besoin), avec la règle de touches du coffre de mots de passe ([[everyday-tools]]) :

- une lettre aléatoire par choix (`KEYS` ; jamais Y, N ni d'autres lettres faciles à presser par habitude) ;
- une lettre ne compte que pressée seule, après que la fenêtre a eu le focus et 2 secondes sans touches ;
- Échap est non, toute autre touche est non, et 60 secondes sans réponse (`QUESTION_WAIT`) est non ;
- un texte tapé ne répond jamais, ni une voix : le mode conversation ne dit que les mots fixes « A question is waiting in a window on the screen. » (Une question attend dans une fenêtre à l'écran.)

Le terminal du chat imprime où la question est allée et la réponse.

## Ce que cela ne fait pas {#limits}

- Le modèle ne choisit jamais la fenêtre qu'il lit, et il lit au plus une fenêtre par tour.
- Les terminaux, les fenêtres de la boîte, les fenêtres d'OSYR et l'écran de verrouillage ne sont jamais lus ; une fenêtre privée de Firefox n'a pas d'onglet courant et n'est pas lue.
- Un code auquel la personne dit oui (un script, un interpréteur) s'exécute en tant que la personne et pourrait encore taper dans l'invite ou envoyer un signal au chat ; la garde du shell refuse de telles lignes venant de l'assistant lui-même et demande pour le reste ([[guards]]).
- Certains comportements demandent un vrai bureau pour être vérifiés (une question pendant que la personne tape dans une page, une longue réponse dans l'invite) ; `docs/VOICE-ANYWHERE.md` les liste.
