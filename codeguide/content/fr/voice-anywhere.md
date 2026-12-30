---
id: voice-anywhere
title: La voix partout : la fenêtre au premier plan et l'invite flottante
short: La voix partout
summary: Comment appuyer pour parler, le mode conversation et une invite flottante (Super+A) atteignent l'assistant depuis n'importe quelle fenêtre : la fenêtre au premier plan figée par le système, l'outil front, les questions posées là où est la personne, et des tours qui laissent le bureau comme il était.
commit: be28ecde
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

`front.is_away` décide si une demande est une demande **à l'écart** : une demande par la voix, entendue ou par l'invite, dont la personne n'était pas dans la fenêtre du chat quand elle a été figée. Ce qui est tapé dans le chat n'est jamais à l'écart. Le chat seul à l'écran compte comme être dans le chat (`query_both` le dit même quand il n'y a aucune autre fenêtre), et quand on ne peut pas interroger sway du tout, la personne est supposée être dans le chat : jamais l'invite par défaut.

### La fenêtre figée dans les commandes du chat {#front-env}

Nouveau dans la v0.72.0. La fenêtre figée ([[glossary#front-window-freeze]]) répond aussi à « déplace cette fenêtre sur le bureau 2 ». Avant chaque commande `osyr app`, `osyr-chat` met la fenêtre de la demande dans l'environnement de la commande sous le nom `OSYR_FRONT_WINDOW` (`FRONT_ENV` ; elle est d'abord retirée, donc une ancienne valeur ne reste jamais). La valeur est faite par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#to_env}} : l'id de conteneur, le pid, l'heure de démarrage du pid et l'app id ou la classe X11, en JSON, jamais un titre, ou `none` quand il n'y avait pas de fenêtre. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#from_env}} la relit comme un `Snapshot`, et `still_there` vérifie de nouveau que l'id, le pid, son heure de démarrage et l'app id sont toujours les mêmes avant que `osyr app move front` ou `osyr app where front` ([[the-box#desktops]]) ne touche à quoi que ce soit ; sinon la réponse est `APP_FRONT_GONE`. Depuis le chat, le focus en direct n'est jamais utilisé : quand la commande s'exécute, ce peut être la fenêtre du chat elle-même. Hors du chat (une commande dans un terminal) la variable est absente et le focus en direct sert, les fenêtres du terminal elles-mêmes mises de côté. `osyr-chat` retire de nouveau la variable dès la fin de l'appel (`_run_osyr_args`), si bien rien d'autre de ce qu'il lance ne l'hérite, et `app run` la tient hors des programmes qu'il démarre.

## L'outil `front` {#front-tool}

Le chat offre toujours au modèle un outil `front`. Il ne prend aucun argument et sert aux phrases qui parlent de l'écran. Le `tool_front` du chat appelle {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#describe}}, qui procède dans cet ordre :

1. Aucune fenêtre figée (la personne était dans le chat) : `FRONT_NONE`. Un second appel dans le même tour : `REPEATED`.
2. L'écran est verrouillé : `FRONT_LOCKED`. Quelque chose de privé est à l'écran (la fenêtre du coffre, un mot de passe affiché, un secret, la vidéo d'un appel ; les codes de `passwords/onscreen.py`) : `FRONT_GUARDED`.
3. La fenêtre a disparu ou changé : `FRONT_GONE`.
4. `classify` trie la fenêtre : celle d'OSYR (le coffre, la fenêtre de secret, la vidéo d'un appel, la question de réunion, une invite flottante que le chat n'a pas démarrée, tout id en `osyr-` ou `falken-` dont il n'est pas prouvé qu'il est ce qu'il nomme) n'est jamais lue (`FRONT_OWN`) ; un terminal n'est jamais lu (`FRONT_TERMINAL`) ; une fenêtre de la boîte ou d'un autre programme n'a pas de lecteur (`FRONT_NO_READER`). Une fenêtre qui porte un des app id du navigateur est le navigateur (ces ids échappent à la règle `osyr-`) ; n'importe quel programme peut s'en attribuer un, et l'étape 5 vérifie donc de quel processus il s'agit.
5. Une vue Falken (une fenêtre qu'une application a ouverte pour montrer quelque chose) est relue par la propre capacité
   de lecture de cette application. Le navigateur est lu par `browser tabs` et `browser read`, seulement quand la
   dernière fenêtre du navigateur regardée, telle que le lien du navigateur la connaît, est du même processus que la
   fenêtre figée. Le titre de l'onglet doit aussi être le début du titre de la fenêtre ; sans votre oui pour voir la
   liste des onglets, il n'y a pas de titre à comparer avant la lecture, on le vérifie donc après, et s'il ne correspond
   pas le texte est jeté (`FRONT_MISMATCH` ; une fenêtre privée n'a pas d'onglet courant). Comme toute lecture d'une
   page, cela demande votre oui ([[assistant#after-firefox]]) ; sans lui la réponse est `FRONT_NOT_ALLOWED`.

L'étape 5 ne lit jamais la fenêtre elle-même : l'arbre de sway, `/proc` et le fichier de requête d'une vue disent seulement **laquelle** c'est. Le contenu vient de `run_app` ([[assistant]]), si bien que chaque règle d'un appel d'application s'applique : la question pour un fournisseur extérieur, la question d'envoi après un remplissage du coffre, et la marque de contenu extérieur à la fin du résultat, qui souille le tour. Le titre d'un programme n'est donné qu'à un modèle local, marqué comme contenu extérieur, et jamais celui d'un navigateur.

Chaque appel laisse une ligne atténuée dans le chat, aussi dans l'invite et dans l'avis « à l'écart » (`visible_line`) : `[looked at: Mail]`, `[looked at: a terminal (not read)]`, `[could not look: the screen is locked]`. Un regard que la personne n'a pas demandé se voit. La trace ne garde que des codes, jamais un titre ni le texte d'une page.

L'outil `front` est refusé dans un tour qui a déjà lu du contenu extérieur (un courriel, une page, une note : le `sess.read_outside` de l'agent, aussi dans un tour du mode conversation) : la réponse est `FRONT_AFTER_OUTSIDE` et la ligne `[not looked at: this request already read outside text]`. Un regard sur l'écran doit venir des propres mots de la personne, pas d'un texte que le modèle vient de lire.

## Les tours à l'écart laissent le bureau comme il était {#away}

Quand un tour est à l'écart, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.application_env}} donne à chaque appel d'application `FALKEN_STAY=1` dans son environnement (jamais hérité de celui du chat). OSYR Browser ouvre alors et change d'onglet sans amener la personne sur son espace de travail, sauf si l'appel dit que la personne a demandé à le voir (`screen=true` ; [[falken-apps]]). `osyr app run` ramène la personne à l'espace de travail où elle était quand un programme ne démarre pas ([[the-box#app]]). La réponse de Super+Espace est dite comme avant ; avec l'invite fermée, un tour de voix à l'écart montre aussi deux avis discrets (`ask.notice_heard`, `ask.notice_answer`). Ces avis ne portent aucun mot de la conversation (un avis voyage sur une ligne de commande que d'autres comptes peuvent lire) : le premier dit « OSYR vous a entendu. », le second « Réponse prête : Super+A la montre. », avec au plus le nom qu'OSYR donne à l'application que l'outil `front` a regardée (`[Mail]`, jamais un titre). Pendant un partage d'écran, un enregistrement de l'écran ou derrière le verrou, le premier n'est pas montré et le second ne porte aucun nom.

## L'invite flottante {#prompt}

Super+A lance `osyr-voice ask`, qui envoie au chat `ASK_SIGNAL` (`SIGRTMIN+7`). Sans chat ouvert, un avis le dit. Le {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py#Server}} du chat ouvre alors la fenêtre, ou donne le focus à celle qui est ouverte :

1. Il refuse tant que l'écran est verrouillé, et ferme la fenêtre quand le verrou monte.
2. Il termine d'abord une fenêtre en plein écran (`end_fullscreen`), si bien que l'invite n'est jamais cachée sous une page qui en dessine une fausse, et la barre montre `● ASK` tant que la vraie invite est affichée (`osyr-status` interroge `ask.live_window`).
3. Il fabrique un socket dans le dossier d'exécution caché (`$XDG_RUNTIME_DIR/osyr/`, 0700) et un jeton aléatoire, écrit le jeton dans un fichier 0600 de ce dossier, et démarre {{file:board/osyr/rootfs-overlay/usr/bin/osyr-ask}} dans une fenêtre foot (id d'application `osyr-ask`) avec dans son environnement seulement le chemin de ce fichier (`OSYR_ASK_TOKEN_FILE`), jamais le jeton, et jamais sur sa ligne de commande. La fenêtre lit le fichier une fois et le supprime (`_take_token`), si bien que rien de ce que foot démarre ensuite ne l'a.
4. Il n'accepte qu'un seul pair : un processus du même utilisateur, sous la fenêtre foot qu'il a démarrée, qui dit le jeton (comparé en temps constant). Tout le reste est fermé et tracé.

La fenêtre montre les trois derniers échanges (`HISTORY_EXCHANGES`), puis le tour tel qu'il s'écrit. Chaque ligne tapée est mise en file pour le chat comme un message `prompt` (`Server.line`) et traitée comme les mots tapés de la personne. Une ligne qui ressemble à un mot de passe est refusée et n'est pas envoyée. Seules certaines commandes du chat y fonctionnent (`SLASH_OK` : `/new`, `/talk`, `/look`, `/stop` et quelques autres). `/stop`, Ctrl+C dans l'invite (envoyé comme `/stop`) et `/talk off` agissent aussitôt, comme dans le chat, et ne sont jamais mis en file (`control_line` dans `osyr-chat`). Les autres, et tout mot de passe ou secret, demandent la propre fenêtre du chat, et l'invite le dit. Le texte envoyé à la fenêtre est nettoyé deux fois (par le chat et par `osyr-ask`) : seuls des caractères imprimables arrivent au terminal, jamais une séquence de contrôle, un balisage ou un lien. Échap sur une ligne vide la ferme. Le texte qu'on y colle tient sur une ligne et ne s'envoie jamais tout seul, et Ctrl+Z et Ctrl+Y annulent et rétablissent ce que vous tapez ([[desktop]]).

## Les questions vont là où est la personne {#questions}

Le `where_person` du chat décide où une question de consentement est posée : dans le terminal du chat tant que la fenêtre du chat a le focus, comme avant ; sinon dans l'invite flottante (`ask_in_prompt`, ouverte au besoin), avec la règle de touches du coffre de mots de passe ([[everyday-tools]] ; les touches tapées ou collées avant la question sont d'abord retirées) :

- une lettre aléatoire par choix (`KEYS` ; jamais Y, N ni d'autres lettres faciles à presser par habitude) ;
- une lettre ne compte que pressée seule, après que la fenêtre a eu le focus et 2 secondes sans touches ;
- Échap est non, et toute autre touche pressée seule est non (`wait_alone(other=True)` ; la propre fenêtre du coffre garde sa règle), si bien qu'on ne peut pas trouver une lettre en essayant des touches ; 60 secondes sans réponse (`QUESTION_WAIT`) est non aussi. Une question refusée par une autre touche ou par le délai n'est pas reposée dans cette demande (la réponse est non jusqu'à la demande suivante de la personne, `Server.new_turn`) ;
- un texte tapé ne répond jamais, ni une voix : le mode conversation ne dit que les mots fixes « A question is waiting in a window on the screen. » (Une question attend dans une fenêtre à l'écran.)

Le texte de la question, qui peut porter une commande ou les mots d'une page, est dessiné dans un bloc dont chaque ligne commence par `│ `, au plus 8 lignes (`QUESTION_LINES`) ; les choix sont des lignes d'OSYR hors de lui, si bien qu'un texte ne peut pas dessiner un choix. Taper pendant une question ne répond à rien ; l'invite dit qu'une question attend. Après la réponse, une invite ouverte seulement pour la question se ferme, et une qui était ouverte rend le focus à la fenêtre qui l'avait. Le terminal du chat imprime où la question est allée et la réponse.

## Ce que cela ne fait pas {#limits}

- Le modèle ne choisit jamais la fenêtre qu'il lit, et il lit au plus une fenêtre par tour.
- Les terminaux, les fenêtres de la boîte, les fenêtres d'OSYR et l'écran de verrouillage ne sont jamais lus ; une fenêtre privée du navigateur n'a pas d'onglet courant et n'est pas lue.
- Un code auquel la personne dit oui (un script, un interpréteur) s'exécute en tant que la personne et pourrait encore taper dans l'invite ou envoyer un signal au chat ; la garde du shell refuse de telles lignes venant de l'assistant lui-même et demande pour le reste ([[guards]]).
- Certains comportements demandent un vrai bureau pour être vérifiés (une question pendant que la personne tape dans une page, une longue réponse dans l'invite) ; `docs/VOICE-ANYWHERE.md` les liste.
