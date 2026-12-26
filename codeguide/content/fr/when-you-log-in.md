---
id: when-you-log-in
title: Ce qui se passe quand vous tapez votre mot de passe sur l'écran de connexion
summary: Pas à pas, de la liste des noms à votre bureau : osyr-getty, greetd, l'écran dessiné dans un terminal, les contrôles PAM, la clé de votre dossier personnel qui part vers le noyau, et osyr-session qui démarre sway.
commit: acdc79aa
---

Ce parcours est la connexion de tous les jours sur un OSYR **installé** : l'ordinateur a démarré, le volume chiffré `/home`
est ouvert, et l'écran de connexion montre les personnes de l'ordinateur. (Sur la clé USB, il n'y a pas de mot de passe : sa seule
personne est connectée automatiquement, étape 1 ci-dessous.) Les noms en gras sont les programmes qui agissent à chaque étape.

## Avant que vous touchiez une touche {#before}

1. **osyr-getty** s'exécute sur la première console, [[glossary#tty1|tty1]], à la place du `agetty` habituel
   (`getty@tty1.service.d/autologin.conf` le démarre). Il décide comment les personnes se connectent : sur la clé USB, une connexion
   automatique comme `osyr` ; sur un disque installé, toujours un mot de passe. Voir {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}.
2. Il attend une vraie carte graphique, jusqu'à 45 secondes (`gpu_ready`) : sur un ordinateur lent, la carte peut apparaître après que la
   connexion a commencé.
3. Il lance `osyr-homekey sweep`, qui retire du noyau la clé de chaque personne qui n'est pas connectée, et
   s'assure que chaque dossier personnel est en mode 0700 (`close_home`). Rien ici ne lit à l'intérieur d'un dossier personnel.
4. Il écrit la liste des personnes dans `/run/osyr/login-users`, lue seulement dans `/etc/passwd` et `/etc/group`, et démarre
   **greetd** avec {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.
5. [[glossary#greetd|greetd]] démarre l'écran, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}, sous le compte
   `osyr-greeter` : un compte sans mot de passe, sans dossier personnel et sans accès au réseau. L'écran pose d'abord un filtre sur ses
   propres appels système (`restrict_sockets` dans `login.py`), puis démarre **cage** (un affichage graphique à une seule fenêtre) avec le
   terminal **foot** en plein écran, et dessine l'écran de connexion à l'intérieur : le logo, l'horloge, la liste des noms. Ses
   couleurs, sa langue et son clavier viennent de `/var/lib/osyr/login-look.conf`, une copie que la dernière session a écrite ; l'écran
   ne lit jamais le dossier personnel de personne. La liste des noms est relue toutes les 2 secondes : une personne ajoutée ou retirée entre-temps apparaît aussitôt ([[login-and-session#greeter]]).
6. L'écran touche un fichier « ready » toutes les 5 secondes. **osyr-getty** le surveille : si l'écran n'apparaît pas
   en 3 minutes, ou cesse de répondre pendant 60 secondes, il arrête greetd et donne à la place la connexion en texte simple. Il y a
   toujours un moyen d'entrer.

## Vous choisissez votre nom et tapez votre mot de passe {#type}

7. Vous choisissez votre nom avec les flèches ou Tab et vous appuyez sur Entrée (avec une seule personne, l'écran va directement au
   mot de passe). Chaque caractère s'affiche comme un astérisque.
8. Quand vous appuyez sur Entrée, l'écran appelle `login()` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#login}}.
   Il parle à greetd par une prise locale avec de petits messages JSON : `create_session` avec votre nom, puis, quand greetd
   demande le secret, `post_auth_message_response` avec votre mot de passe. L'écran oublie le mot de passe tout de suite après.

## Les contrôles : PAM {#pam}

greetd remet le mot de passe à [[glossary#pam|PAM]], la bibliothèque Linux qui exécute les contrôles listés dans
{{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}}. Le `login` de la console utilise la même liste.

9. **auth**, dans l'ordre :
   - `pam_faillock.so preauth` : ce compte est-il verrouillé après trop de mauvais mots de passe ? Si oui,
     **osyr-login-locked** affiche la raison dans votre langue et la connexion s'arrête. Les limites sont dans
     {{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}} : 10 mauvais mots de passe en 15 minutes verrouillent le
     compte pendant 5 minutes.
   - `pam_unix.so` compare le mot de passe avec `/etc/shadow`. Un mauvais est compté (`pam_faillock.so authfail`) et
     greetd répond `auth_error`. L'écran le dit et, après le troisième mauvais mot de passe, attend avant l'essai suivant
     (`backoff` dans `login.py` : 5, 10, 15 ... jusqu'à 30 secondes).
   - `pam_faillock.so authsucc` remet le compte à zéro.
   - `pam_osyr_home.so stash` garde une copie du mot de passe dans la mémoire de PAM pour l'étape 13
     (`pam_sm_authenticate` dans {{file:package/osyr-pam-home/src/pam_osyr_home.c}}). La copie est effacée sur tous les chemins.
10. **account** : le compte n'est ni verrouillé ni expiré ; vous êtes membre de `osyr-people` (un compte système n'a jamais
    de bureau) ; et `pam_osyr_home.so check` lance `osyr-homekey check`, qui regarde votre [[glossary#key-file|fichier de clé]]
    ([[people-and-homes#key-file]]). Un fichier de clé manquant ou abîmé n'arrête pas la connexion ici : votre session
    s'ouvrira verrouillée, et le dira (étape 13).
11. L'écran demande à greetd de `start_session` avec la commande `/usr/bin/osyr-session --login`, écrit son fichier « session »
    (pour qu'osyr-getty cesse de le surveiller), dit qu'il démarre et se termine.

## Votre dossier personnel s'ouvre {#open}

12. greetd ouvre maintenant la session. Les étapes **session** de PAM s'exécutent : limites, environnement, votre langue d'après
    `/etc/locale.conf`, puis `pam_systemd.so`, qui enregistre la session auprès de [[glossary#logind|logind]] (la partie de systemd qui
    sait qui est connecté où) et fabrique votre dossier d'exécution `/run/user/<uid>`.
    Il démarre aussi votre propre gestionnaire de services (`systemd --user`), qui lit sa liste de services maintenant,
    alors que votre dossier personnel est encore verrouillé : ce que vous y avez activé n'est pas encore visible (l'étape 14
    le rattrape).
13. Enfin, `pam_osyr_home.so open` lance **osyr-homekey open** et écrit le mot de passe gardé sur son entrée standard. Dans
    `cmd_open` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_open}}), l'assistant :
    - revérifie le compte ;
    - descelle la clé de votre dossier personnel avec le mot de passe ([[glossary#argon2id|argon2id]], puis ChaCha20-Poly1305 : environ 2 secondes, exprès) ;
    - vérifie que l'identifiant de la clé correspond à votre fichier de clé et à la politique de chiffrement propre à votre dossier personnel (`give_key`) ;
    - ajoute la clé au noyau. À partir de ce moment, les fichiers de `/home/<you>` peuvent être lus.

    Si l'une de ces étapes échoue, la session s'ouvre quand même, mais avec `OSYR_HOME_LOCKED=1`, et l'étape 14 affiche un avis à la place
    de votre bureau.

## Votre bureau démarre {#desktop}

14. **osyr-session --login** s'exécute depuis `/usr`, pas depuis votre dossier personnel
    ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}}). Avec un dossier personnel verrouillé, il affiche « your home could not be
    opened » (votre dossier personnel n'a pas pu être ouvert), attend Entrée et termine la session. Si un administrateur a réglé votre mot de passe (`OSYR_MUST_CHANGE=1`), il
    vous en demande d'abord un nouveau, pas le même, puis vous montre votre propre nouvelle [[glossary#recovery-phrase|phrase de récupération]], que vous retapez
    en partie (`forced_change_main`, [[people-and-homes#must-change]]) ; dès lors, le mot de passe et la phrase de l'administrateur
    n'ouvrent plus votre dossier personnel (la clé du dossier personnel reste la même : [[people-and-homes#limits]]). Si une phrase est encore due après une première connexion interrompue, il ne demande que
    celle-là. Puis il démarre votre shell de connexion.
    Avant cela, en arrière-plan, **osyr-user-units** fait relire sa liste à votre gestionnaire de services, maintenant
    que votre dossier personnel est ouvert, et démarrer ce que vous avez activé et qu'il n'a jamais démarré : vos propres
    services et minuteries, `osyr schedule`, l'écoute des appels si vous l'avez allumée (`to_start` dans
    {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#to_start}}, [[login-and-session#user-units]]).
    Il crée aussi le dossier où WirePlumber garde vos volumes et vos périphériques audio, et redémarre WirePlumber une
    fois s'il a échoué sur ce dossier parce qu'il a démarré avant que votre dossier personnel soit ouvert
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#wireplumber_state}}).
15. Votre shell lit `~/.bash_profile` (livré dans {{file:board/osyr/rootfs-overlay/usr/share/osyr/skel/.bash_profile}}),
    qui, sur tty1, démarre `osyr-session` de nouveau, cette fois pour le bureau. Il lit votre langue, met à jour vos fichiers
    de shell (`osyr-skel-sync`), copie votre apparence vers l'écran de connexion en arrière-plan (`osyr-login-sync`), attend la
    carte graphique, choisit un moteur de rendu, et démarre **sway** avec {{file:board/osyr/rootfs-overlay/etc/sway/config}},
    sa sortie étant gardée dans un journal qui ne peut pas grandir sans limite (`osyr-logcap`, [[login-and-session#logcap]]).
16. [[glossary#sway|sway]] démarre la barre, les notifications, le surveillant du presse-papiers, le service qui retient l'agencement des écrans ([[desktop#screens]]), celui qui rouvre les fenêtres de votre dernière session (`osyr ui restore watch`, [[desktop#restore]]), le sélecteur de fenêtres d'Alt+Tab (`osyr-switcher`, [[desktop#switcher]]) et la barre d'onglets du navigateur (`osyr-tabbar`, [[falken-apps#tabbar]]), affiche un avis si l'autre navigateur n'a pas pu être tenu à jour ([[the-box#other-browser]]), et ouvre `osyr-console` sur le premier espace de travail :
    les questions du premier démarrage si c'est votre première connexion, puis l'assistant ([[desktop]], [[assistant]]).

## Quand vous vous déconnectez {#logout}

17. Vous appuyez sur Super+Maj+E (ou tapez `osyr-logout` dans le lanceur). **osyr-logout**
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py}}) liste vos fenêtres ouvertes, puisque leur travail non enregistré
    est perdu, avec « Cancel » (Annuler) en premier. Quand vous choisissez « Log out » (Se déconnecter), il écrit un repère dans `$XDG_RUNTIME_DIR/osyr/`, pour que les fenêtres qui se ferment à partir de là ne soient pas enregistrées comme fermées ; puis il ferme l'autre navigateur, Firefox, dans l'ordre s'il est ouvert, pour que ses fenêtres puissent revenir la prochaine fois (15 secondes au plus, [[the-box#other-browser-quit]]), et dit à sway de quitter.
18. sway se termine. **osyr-session** trouve le repère et quitte au lieu de laisser un shell sur tty1 (un shell n'est laissé que
    quand sway n'a pas pu démarrer, ou après tout échec sur la clé USB ; sur un ordinateur installé, un bureau qui plante termine la session de la même façon). Il a été lancé avec `exec`, donc votre connexion se termine avec lui. Puis
    `pam_osyr_home.so` lance **osyr-homekey close**. Si vous n'avez pas d'autre session ouverte, il demande à vos programmes restants
    de se terminer, leur laisse jusqu'à 5 secondes, tue ce qui reste et retire votre clé du noyau : votre dossier personnel est verrouillé
    avant la fin du programme de connexion ([[people-and-homes#sweep]]). greetd réaffiche l'écran de connexion, et osyr-getty refait le balayage une fois de plus, au cas où quelque chose serait resté.
    Voir [[login-and-session#logout]].

:::why
Chaque programme ici fait un petit travail et en retient le moins possible. L'écran n'a aucun privilège et ne voit jamais votre
dossier personnel ; greetd et PAM, qui sont standard et bien relus, décident si le mot de passe est bon ; le module PAM ne fait que
porter le mot de passe d'une étape à la suivante ; et le seul programme qui manipule des clés, `osyr-homekey`, ne reçoit le
mot de passe qu'après que tous les contrôles ont réussi. Si la partie graphique casse, la connexion en texte de l'étape 6 fonctionne toujours.
:::

Les pièces en détail : [[login-and-session]] et [[people-and-homes]]. Ce qui se passe si vous avez oublié le mot de passe :
[[when-you-forget-your-password]].
