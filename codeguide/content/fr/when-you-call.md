---
id: when-you-call
title: Ce qui se passe quand vous passez un appel privé
summary: De « appelle Ana » à sa voix : la salle sur le serveur d'appels, le lien par courriel, les clés et le code de vérification, l'assistant média et le relais.
commit: be28ecde
---

Ce parcours est un **appel privé 1:1** lancé avec `osyr call private`, comme le fait l'assistant quand vous dites « appelle Ana ». Un appel téléphonique ([[glossary#sip|SIP]]) est un autre chemin ([[calls]]). Les numéros ci-dessous suivent
l'ordre des événements ; les noms en gras sont les programmes à l'œuvre. L'assistant lance la commande, mais il ne voit jamais le lien, les clés ni le code de vérification.

## Demander et préparer la salle {#setup}

1. **osyr-chat** lance `osyr call private Ana`, et **osyr** arrive à `private_call()` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}. Il cherche Ana dans les contacts ([[everyday-tools]]) ; il doit y en avoir exactement une.
   `route()` choisit une **sonnerie** si Ana a une carte d'appel OSYR, ou un **courriel** à son adresse.
2. **La question.** Envoyer quelque chose à une personne est un risque `send`, donc cela vous demande à chaque fois, en nommant Ana (et l'adresse pour un courriel). Dans la conversation, la commande renvoie `CONFIRM_REQUIRED` et un jeton ; la conversation demande et
   ne revient avec le jeton qu'après votre oui ([[assistant]]). Le lien n'est jamais dans la question.
3. **La salle.** `make_room()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}) tire un secret de 32 octets `s`, en dérive l'identifiant de la salle et une empreinte de jonction, demande à **call-server.py** un défi de preuve de travail, le résout (16 bits à zéro) et appelle `room.create`. Le serveur répond avec une
   `cap` (une capacité que seul l'appelant possède). Le lien est l'adresse de la page plus `#v1.` et `s` ; la partie après `#` ne va jamais au serveur.

## Joindre Ana {#reach}

4. **Par courriel :** `send_link_mail()` envoie l'invitation par l'application Mail avec le lien dedans (les règles propres à Mail s'appliquent). Si la réponse dit que le courriel a peut-être été envoyé, la salle est gardée et la commande dit de ne pas le renvoyer.
   **Par sonnerie :** `ring_seal()` scelle le secret avec la clé de la carte d'Ana et `box.ring` le dépose dans sa boîte aux lettres sur le serveur ; **osyr-calld-ring** sur son ordinateur, qui garde une longue interrogation sur cette boîte, l'ouvre et affiche une notification
   (Super+Alt+A répond, Super+Alt+H refuse, dans les 40 s). **Par mail à un contact vérifié**, l'invitation porte aussi des étiquettes `X-OSYR-Ring` ; si Ana a activé le mode sonnerie, son **osyr-mail-ring** les vérifie et fait sonner de la même façon, après qu'un `room.peek` a montré que la salle attend encore ([[calls#ring-mode]]).
5. **start_session()** démarre un processus détaché, `private._main_session`, et lui donne le secret sur son entrée standard (jamais dans ses arguments). Une fenêtre s'ouvre pour le code de vérification, et vous voyez « waiting » (en attente) et une notification.
   La commande rend la main ; l'appel continue dans ce processus.

## Fabriquer les clés {#keys}

6. Ana ouvre le lien (la page, dans son navigateur, ou son OSYR après une sonnerie). **Son côté (b)** appelle `room.join` avec le secret de jonction et envoie l'**engagement** sur la clé qu'il va révéler ([[calls#handshake]]).
7. **Votre côté (a)**, dans `Peer` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}), fait de l'interrogation longue sur `room.recv`. Il répond à **hello** avec une clé publique [[glossary#x-wing|X-Wing]] toute neuve. Ana encapsule et envoie **reveal** et **confirm** ; vous vérifiez l'engagement, décapsulez et envoyez votre **confirm**
   (`Caller` et `Guest` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}).
8. Les deux côtés dérivent les mêmes clés. Le premier événement est `code` : **quatre images** sont choisies à partir d'une empreinte de la salle, de votre clé publique et du nonce d'Ana. `Session.tell_code()` les montre dans une notification et les dit à voix haute sur votre
   ordinateur (sauf si vous l'avez éteint avec `osyr call say-code off`). Si vous avez appelé une carte avec une clé prouvée, les images attendent la **preuve d'identité** (`id` et `idok`, 15 s au plus) ; un contact que vous avez vérifié avant reçoit « verified contact » (contact vérifié) à la place. Si l'appel se termine avant que la preuve de l'autre côté soit acceptée, l'avis dépend de la raison : un avertissement si la preuve est fausse, tardive ou mal formée ; sinon, en général, que l'appel s'est terminé avant d'être vérifié ; et l'avis habituel si c'est vous qui raccrochez ([[calls#rings]]). Vous et Ana vous dites les images l'un à l'autre. Avec une carte, les deux côtés calculent aussi une **clé de sonnerie de la paire** avec le même échange ; elle n'est gardée que pour un contact vérifié et c'est elle qui permet à l'ordinateur d'Ana de faire confiance à une invitation ultérieure par mail ([[calls#ring-mode]]).

## Fabriquer le son {#sound}

9. Après les clés, `_start_media()` demande au serveur des identifiants **TURN** de courte durée (`turn.cred`) et démarre **osyr-call-rtc**. Il donne à l'assistant les deux clés média par son entrée standard (`give_keys`), puis envoie `start` avec le rôle
   (`offer` pour vous). L'assistant ne voit jamais le secret.
10. L'assistant fabrique l'offre [[glossary#webrtc|WebRTC]] ; Python la **scelle** avec la clé de signalisation et la publie comme un bloc (`room.send`). Le côté d'Ana répond de la même façon. Les candidats réseau suivent, scellés aussi. Le serveur ne voit que des blocs.
11. WebRTC (**libdatachannel**) trouve un chemin : direct s'il le peut, par le relais s'il le faut. Quand il est monté, l'assistant dit `connected`.
12. **Le garde-fou.** L'assistant garde votre micro muet jusqu'à ce qu'il ait scellé et envoyé des trames et reçu l'une de celles d'Ana. Si cela n'arrive pas dans les 3 secondes qui suivent `connected`, l'appel s'arrête avec `no_frames` (le code que vous voyez est
    `NOT_PRIVATE`). Puis les premières vraies trames de voix partent, chacune scellée
    sous la clé média et complétée à une taille fixe. L'événement `guard` le dit à Python, qui le trace. Un changement de réseau fait essayer de nouvelles connexions aux deux côtés pendant jusqu'à 45 secondes avant la fin de l'appel.

## Raccrocher {#end}

13. `osyr call hangup` (ou le côté d'Ana) y met fin : `Session.finish` demande au `Peer` de raccrocher, ce qui envoie un `bye` scellé, arrête l'assistant et appelle `room.end` (le serveur oublie la salle 10 s plus tard et le lien est épuisé) ; puis l'historique reçoit une ligne (`store.add_history`).
    La trace dans `tools.log` porte le code de raison (`ENDED`, `ENDED_OTHER`, `NOT_SECURE`, `NOT_PRIVATE`...), jamais un nom ni un lien.
