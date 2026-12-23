---
id: when-you-speak
title: Ce qui se passe quand vous maintenez Super+Espace et parlez
summary: De l'appui sur la touche à la réponse parlée : l'enregistrement, Cohere Transcribe, le tour de conversation et la voix Piper.
commit: 9db4fdde
---

Ce parcours est l'**appuyer pour parler** : vous maintenez **Super+Espace**, vous parlez, vous relâchez, et l'assistant répond à l'écran et à voix haute. (La dictée, **Super+Ctrl+Espace**, partage
les étapes 1 à 8 puis tape le texte à la place ; la conversation mains libres est une autre boucle, décrite dans [[voice]].) Une fenêtre de conversation doit être ouverte, parce que le texte lui
est remis. Les noms en gras sont les programmes qui agissent à chaque étape.

## Pendant que vous maintenez la touche {#hold}

1. **sway** voit la touche. Dans {{file:board/osyr/rootfs-overlay/etc/sway/config}}, `bindsym --no-repeat $mod+space exec osyr-voice start` s'exécute quand la touche s'enfonce, et
   `bindsym --release $mod+space exec osyr-voice stop` quand elle remonte (`--no-repeat` pour que maintenir la touche ne démarre pas de nombreux enregistreurs). Voir [[desktop]].
2. **osyr-voice start** ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}}) appelle `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}). Il n'autorise qu'un enregistrement à la fois. Si un ancien enregistrement a été lancé par une touche il y a plus de
   `LOST_S` (120 s), son relâchement a été perdu, et il est abandonné. Il envoie aussi au chat `FRONT_SIGNAL`, pour que le chat note la fenêtre que vous aviez au premier plan à ce moment ([[voice-anywhere#front]]).
3. `voice.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#start}}) démarre **pw-record** (16 kHz, mono, 16 bits) qui écrit un WAV dans le dossier caché `/run/user/<uid>/osyr/`, et y écrit son numéro de processus dans un fichier pid ; le micro est celui que choisit `micpick.target()` : celui que vous avez choisi, sinon celui d'un casque connecté, sinon le défaut, fixé pour que l'enregistrement ne passe jamais à un autre (v0.72.0 ; v0.71.0 ne choisissait jamais celui d'un casque ; [[voice#micpick]]). Si celui que vous avez choisi n'est pas là, l'appui le dit et n'enregistre rien.
   Seulement après cela, il fait taire la voix propre d'OSYR (`stop_speaking`), pour que le micro ne puisse pas entendre l'assistant, et demande à la barre d'afficher la marque d'enregistrement.
4. `ptt.ensure_server()` démarre **osyr-voice serve** en arrière-plan si aucun reconnaisseur n'est chargé. Ce processus lance **asr-server** (le serveur de llama.cpp avec Cohere Transcribe) sur une prise dans le dossier d'exécution, si bien que le modèle se charge pendant que vous parlez.
   Si le mode conversation en a déjà un, celui-là est utilisé. Le serveur reste 300 secondes après le dernier appui (`IDLE_S`).

## Quand vous relâchez {#release}

5. **osyr-voice stop** lance `ptt.stop()`, qui arrête l'enregistreur avec SIGINT (pour que le WAV soit bien refermé). Un enregistrement de moins de 0,6 s (`MIN_SECONDS`) est jeté et il ne se passe rien.
   Si le relâchement a été si rapide que l'appui n'avait pas encore démarré l'enregistreur, il laisse un fichier repère et l'appui abandonne (`RELEASED_FIRST`).
6. Un enregistrement écrêté baisse le gain de la carte d'un cran (`mic_review`, de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}}), avec une notification.
7. **La file.** `voice.transcribe()` prend un ticket (`ptt.queue`) : une seule transcription s'exécute à la fois, dans l'ordre des demandes. Si une est déjà en cours, une notification dit « Still understanding what you said before » (Je comprends encore ce que vous avez dit avant).
8. **asr-server** lit le son ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#recognise}}) : par le serveur chargé s'il est prêt (il attend jusqu'à `LOAD_WAIT`, 60 s, un serveur encore en chargement), sinon par un serveur démarré pour cette seule lecture. La langue vient de votre réglage
   (`osyr audio voice language`) ; sans réglage, elle est devinée d'après les mots, avec repli sur la dernière langue entendue ou celle du système ([[voice]] donne les règles). Un enregistrement sans voix n'est jamais envoyé au modèle (il inventerait une phrase), et un enregistrement de moins de 3 s est lu dans la langue attendue. Le catalan n'est pas écouté : on vous le dit clairement et rien n'est livré. Le résultat est le texte et la langue.

## Vers la conversation et retour {#chat}

9. **osyr-voice** appelle `voice.deliver()`, qui écrit `{"text", "lang"}` dans `chat.inbox` dans le dossier caché `/run/user/<uid>/osyr/` et envoie le signal SIGUSR1 à **osyr-chat** (son pid est dans `chat.pid`, là aussi).
   Les mots déjà en attente dans la boîte de réception sont gardés : les nouveaux viennent après eux. Sans conversation ouverte, vous entendez seulement « No chat window is open. » (Aucune fenêtre de conversation n'est ouverte.) et l'étape se termine.
10. **osyr-chat** se réveille, lit la boîte de réception (`read_inbox`) et prend les mots comme votre message suivant. Il commence un tour avec la langue parlée, comme si vous aviez tapé la ligne ([[assistant]] décrit un tour :
    le modèle, les outils, les garde-fous). Si vous étiez dans une autre fenêtre, le tour est **à l'écart** : il ne change ni bureau ni focus, et toute question qu'il a pour vous est posée dans l'invite flottante ([[voice-anywhere]]).
11. Quand la réponse est terminée, `answered()` dans `osyr-chat` voit que votre message était parlé (une langue parlée est définie) et appelle `voice.speak()` avec la réponse. (En mode conversation, la réponse a déjà été dite morceau par morceau.)

## La réponse parlée {#answer}

12. `voice.speak()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}) vérifie d'abord que l'appuyer pour parler n'enregistre pas de nouveau (si c'est le cas, il saute et le texte reste à l'écran). Il retire les marques markdown, choisit le moteur avec `tts_engine`
    (**Piper** si la langue a une voix et que vous n'avez pas choisi **espeak** et qu'une mesure encore valable ne dit pas que Piper est trop lent sur cet ordinateur : [[voice#tts-engine]]), et démarre une voix dans son propre groupe de processus.
13. Avec [[glossary#piper|Piper]], **osyr-say-piper** lit la réponse phrase par phrase : **sherpa-onnx** écrit chaque phrase en WAV pendant que **pw-play** joue la précédente, si bien que la voix démarre en quelques secondes.
14. Quand la voix se termine, **osyr-speak-done** écrit une ligne dans le journal des outils (moteur, langue, durée et code de sortie, jamais les mots). Si la voix a échoué, la conversation vous le dit une fois.

Si vous appuyez de nouveau sur **Super+Espace** pendant qu'elle parle, l'étape 3 la coupe tout de suite.

## Où regarder ensuite {#next}

- [[voice]] explique chaque pièce plus en détail : la file, les modèles, les moteurs, le niveau du micro.
- [[voice-anywhere]] couvre la fenêtre au premier plan, l'invite flottante (Super+A) et les tours à l'écart.
- [[calls]] couvre ce qui se passe quand le micro est nécessaire pour un appel à la place.
