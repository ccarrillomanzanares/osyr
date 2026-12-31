---
id: glossary
title: Glossaire
summary: Les mots que ce guide emploie, chacun expliqué en une phrase ou deux, avec le chapitre où il compte le plus.
commit: c938481d
---

Chaque terme a sa propre ancre, si bien qu'un chapitre peut y renvoyer par `[[glossary#terme]]`. Les termes sont rangés dans l'ordre alphabétique de leur nom anglais (celui de l'ancre) ; le nom anglais est rappelé entre parenthèses quand il diffère. Quelques mots ont deux sens dans OSYR (emplacement, espace, manifeste, jeton, garde-fou) ; leurs entrées donnent les deux.

### Fichier .osyr-new {#osyr-new}

Un fichier laissé à côté de celui que la personne a modifié, quand une mise à jour l'a aussi modifié : la version de la personne reste en place et la nouvelle attend sous le nom `<fichier>.osyr-new` pour que la personne les compare. Voir [[updates#code]].

### Fusion des comptes (account merge) {#account-merge}

Faire entrer les personnes, les mots de passe et les administrateurs de l'autre emplacement système dans les fichiers de comptes de cet emplacement, pour que les deux emplacements connaissent les mêmes personnes. Elle s'exécute avant toute connexion au démarrage suivant, et avant qu'une mise à jour d'image écrive l'autre emplacement. Voir [[updates#accounts-merge]].

### Administrateur (administrator) {#administrator}

Une personne qui est aussi dans le groupe `wheel`. Seul un administrateur ajoute et retire des personnes, met à jour le système et change les modèles. Voir [[people-and-homes#roles]].

### age {#age}

Un petit format standard de chiffrement de fichiers. Le coffre de mots de passe d'OSYR est un fichier age scellé avec le mot de passe maître, si bien qu'il peut être ouvert avec le programme `age` ordinaire sur n'importe quel ordinateur. Voir [[everyday-tools#passwords]].

### Agencement des écrans (screen layout) {#screen-layout}

Ce qu'OSYR retient d'un ensemble d'écrans connectés : lesquels sont allumés, leur mode, leur échelle, leur rotation et leur position, et quels bureaux sont sur lequel. Il est remis à la connexion et quand un écran est branché ou retiré. Voir [[desktop#screens]].

### argon2id {#argon2id}

Une fonction qui transforme un mot de passe en clé lentement et avec beaucoup de mémoire, exprès, pour que deviner des mots de passe coûte du temps. OSYR l'utilise pour les clés des dossiers personnels et pour le disque. Voir [[people-and-homes#key-file]].

### Tour à l'écart (away turn) {#away-turn}

Une demande faite pendant que la personne n'était pas dans la fenêtre du chat (appuyer pour parler, mode conversation ou invite flottante au-dessus d'une autre fenêtre). Dans un tel tour, les applications ne changent ni bureau ni focus, sauf si la personne a demandé à voir quelque chose, et les questions vont dans l'invite flottante. Voir [[voice-anywhere#away]].

### Interjection d'écoute {#backchannel}

Un son de celui qui écoute ou un mot de « continue » (`mhm`, `uh huh`, `got it`). En mode conversation, une phrase faite seulement de ces mots est laissée passer en silence, sauf si l'assistant vient de poser une question. Voir [[voice#talk]].

### baresip {#baresip}

Un petit programme de téléphone SIP. Les appels téléphoniques ordinaires d'OSYR (`osyr call` avec un compte de fournisseur) passent par lui. Voir [[calls#sip]].

### bash {#bash}

Le shell : le programme qui lit les commandes tapées dans un terminal et les exécute. Voir [[desktop#editkeys]].

### Montage lié (bind mount) {#bind-mount}

Faire apparaître le même dossier à un second chemin. OSYR l'utilise pour montrer les dossiers gardés sur le `/home` chiffré (clés wifi, appairages Bluetooth) à leurs endroits habituels sous `/var`. Voir [[boot-and-slots#privstate]].

### La boîte (the box) {#box}

Le conteneur de chaque personne avec Debian à l'intérieur, où les programmes supplémentaires s'installent avec les propres outils de Debian, puisqu'OSYR lui-même n'a pas de gestionnaire de paquets. Voir [[the-box]].

### Collage encadré (bracketed paste) {#bracketed-paste}

Le terminal marque où un texte collé commence et finit, si bien qu'un programme peut le distinguer de la frappe et qu'un saut de ligne à l'intérieur n'envoie ni n'exécute rien. Voir [[desktop#editkeys]].

### btusb {#btusb}

Le pilote du noyau des adaptateurs Bluetooth USB. Sur un ordinateur connu pour perdre son adaptateur après la veille, OSYR le décharge avant la veille, le recharge après, et le recharge comme première étape d'une récupération. Pas encore publié. Voir [[everyday-tools#bt-recover]].

### Buildroot {#buildroot}

Un outil qui compile un noyau Linux et un ensemble choisi de programmes en une seule image disque. Tout le système d'OSYR est construit avec lui. Voir [[build-and-image]].

### cage {#cage}

Un affichage graphique minimal qui montre un seul programme en plein écran. L'écran de connexion s'exécute à l'intérieur. Voir [[login-and-session#terms]].

### Carte d'appel (call card) {#call-card}

Une clé à long terme d'un OSYR qu'un autre OSYR conserve, pour que les deux puissent s'appeler sans envoyer un lien à chaque fois. Voir [[calls]].

### Capacité (capability) {#capability}

Une chose qu'une application Falken sait faire (« ajouter une note », « envoyer un mail »), déclarée avec son risque (`read`, `create`, `modify`, `delete`, `send`, `spend`). L'hôte décide d'après le risque si la personne est interrogée. Voir [[falken-apps#capabilities]].

### Code de vérification (check code) {#check-code}

Quatre petites images (émojis) que les deux écrans montrent pendant un appel privé. Si les deux personnes voient les mêmes quatre, personne n'est au milieu de l'appel. Voir [[calls#handshake]].

### Classeur (classifier) {#classifier}

Le code qui lit une commande shell que l'assistant veut exécuter et la range en `pass` (ne fait que lire), `confirm` (interroger la personne) ou `block` (ne jamais exécuter). Voir [[guards#classifier]].

### Saturation {#clipping}

Des trames du microphone qui atteignent le haut de l'échelle, si bien que le son est écrêté. Quand il y en a trop, OSYR baisse le gain du microphone d'un cran et mesure à nouveau. Voir [[voice#miclevel]].

### Cohere Transcribe {#cohere-transcribe}

Le modèle de parole vers texte qu'OSYR utilise (Cohere Transcribe 2.0 Nano), exécuté sur l'ordinateur par le serveur de llama.cpp `asr-server`. Il ne comprend pas le catalan. Voir [[voice#pieces]].

### Compositeur (compositor) {#compositor}

Le programme qui place les fenêtres et dessine l'écran dans un bureau Wayland. Sur OSYR, c'est sway. Voir [[desktop]].

### Jeton de confirmation (confirmation token) {#confirmation-token}

Un court code qu'une commande donne avec `CONFIRM_REQUIRED` au lieu de faire quelque chose qui supprime, remplace ou envoie. La commande ne s'exécute que lorsqu'elle est rappelée avec `--confirm` et ce jeton, que le chat ajoute après que la personne a dit oui ; le modèle ne le voit jamais. Voir [[osyr-cli#confirm]].

### Conteneur (container) {#container}

Un ensemble de programmes qui voient leur propre copie des fichiers du système tout en partageant le noyau de l'ordinateur. OSYR utilise des conteneurs pour la boîte et pour les sessions de test du banc d'essai. Voir [[the-box]].

### Contexte (context) {#context}

La quantité de texte (comptée en jetons) qu'un modèle de langage peut prendre en compte d'un coup : la conversation, les instructions et les outils doivent tous y tenir. Voir [[model-server]] et [[assistant#turn]].

### defconfig {#defconfig}

Le fichier d'options choisies de Buildroot (`configs/osyr_x86_64_defconfig`) : l'architecture, le noyau, les paquets et la disposition de l'image. Voir [[build-and-image#defconfig]].

### Bureau {#desk}

L'un des espaces de travail de sway (Super+1 à Super+5), chacun sur un écran. `osyr app move` et `osyr app run --desktop` désignent un bureau par son numéro, par un autre qui existe déjà ou par le nom d'un écran. Nouveau dans la v0.72.0. Voir [[the-box]].

### Note de disque {#disk-note}

Un petit fichier dans `/run/osyr-disks` que le montage automatique écrit à propos d'une clé ou d'un disque qu'il a ouvert, à root et un groupe, mode 0640, avec un champ `disk`. Nouveau dans la v0.72.0. Voir [[everyday-tools#disk]].

### Doublures (doubles) {#doubles}

De petits programmes utilisés par les tests qui remplacent les vrais (`iwctl`, `systemctl`, la batterie...) et répondent dans le même format, pour que le code puisse être testé sans le matériel. Voir [[tests-and-bench#doubles]].

### Embedding (plongement) {#embedding}

Une liste de nombres qui représente le sens d'un morceau de texte, pour que des textes de sens voisin puissent être retrouvés. OSYR fait tourner un petit modèle d'embeddings pour sa recherche de documents. Voir [[model-server#others]].

### ESP {#esp}

La partition système EFI : la petite partition FAT, la première d'un disque installé, qui contient GRUB, son menu et `grubenv`. Voir [[boot-and-slots#layouts]].

### espeak {#espeak}

Un petit programme de parole à la voix robotique, utilisé quand une langue n'a pas de voix Piper et pour la voix rapide. Voir [[voice#pieces]].

### Arbre externe (external tree) {#external-tree}

La façon dont Buildroot garde les paquets et les réglages d'un projet en dehors de Buildroot (`BR2_EXTERNAL`). Ce dépôt en est un. Voir [[build-and-image]].

### Mot de passe d'usine (factory password) {#factory-password}

Le mot de passe connu `osyr` que l'image livre pour ses comptes `osyr` et `root`. OSYR demande de le changer au premier démarrage et avertit tant qu'il est en vigueur. Voir [[install-and-first-start#factory]].

### faillock {#faillock}

Le module PAM qui verrouille un compte pendant un temps après trop de mauvais mots de passe. Voir [[login-and-session#pam]].

### Application Falken (Falken application) {#falken-application}

L'une des applications propres d'OSYR (Notes, Agenda, Mail, le navigateur...). Elle n'a pas d'écran et ne demande rien : elle déclare seulement ses capacités, et l'hôte fait les questions, les vérifications et l'affichage. Falken est un projet ouvert séparé dont OSYR porte une copie. Voir [[falken-apps]].

### Famille (family) {#family}

Dans le banc d'essai, une situation que l'assistant doit gérer, écrite sous forme de fichier TOML : l'état de départ, ce que dit la personne (en plusieurs formulations et langues) et ce qui doit être vrai ensuite. Voir [[tests-and-bench#family]].

### Erreur de fichier {#file-error}

Le code de résultat `FILE_ERROR` : une erreur du système d'exploitation à propos d'un fichier ou d'un dossier de la personne, dite en mots simples. Un programme absent ou un fichier d'OSYR absent reste `INTERNAL_ERROR` (c'est `persons_file_error` qui décide). Nouveau dans la v0.72.0. Voir [[osyr-cli]].

### Mise à jour fichier par fichier (file-by-file update) {#file-by-file}

Une mise à jour d'image qui construit le nouveau système à partir des fichiers que l'ordinateur a déjà et ne télécharge que ceux qui ont changé, le tout vérifié par rapport à une liste signée. Voir [[updates#file-by-file]].

### Invite flottante (floating prompt) {#floating-prompt}

La petite fenêtre que Super+A ouvre au-dessus de n'importe quelle autre, où la personne tape à l'assistant et lit ses réponses, pour quand elle ne peut pas parler ou entendre. C'est la propre conversation du chat, et la barre montre `● ASK` tant qu'elle est affichée. Voir [[voice-anywhere#prompt]].

### foot {#foot}

Un programme de terminal. OSYR l'utilise pour son terminal, pour le texte de l'écran de connexion et pour les vues Falken. Voir [[login-and-session#terms]].

### Fenêtre de devant figée {#front-window-freeze}

La fenêtre de devant est lue une fois au début d'une demande et transmise dans `OSYR_FRONT_WINDOW`, pour qu'un programme ouvert entre-temps ne soit pas pris pour elle. Nouveau dans la v0.72.0. Voir [[voice-anywhere]].

### fscrypt {#fscrypt}

Le chiffrement propre au noyau Linux pour des dossiers individuels. Le dossier personnel de chaque personne est un dossier fscrypt avec sa propre clé. Voir [[people-and-homes#two-layers]].

### genimage {#genimage}

L'outil qui assemble les partitions construites en une seule image disque, d'après `board/osyr/genimage.cfg`. Voir [[build-and-image]].

### GGUF {#gguf}

Le format de fichier des modèles de langage que charge llama-server (fichiers `.gguf`). Voir [[model-server]].

### greetd {#greetd}

Un petit programme qui fait tourner un écran de connexion et démarre la session de la personne qui s'est connectée. L'écran de connexion d'OSYR tourne sous lui. Voir [[when-you-log-in]].

### Écran d'accueil (greeter) {#greeter}

Le programme de l'écran de connexion lui-même, qui demande à greetd de connecter une personne. Celui d'OSYR est `osyr-greeter`. Voir [[login-and-session#greeter]].

### GRUB {#grub}

Le chargeur de démarrage : le premier programme que l'ordinateur exécute depuis le disque. Il choisit quel emplacement système démarrer et charge son noyau. Voir [[boot-and-slots#grub]].

### grubenv {#grubenv}

Un fichier de 1 024 octets à côté du menu de GRUB où GRUB garde des réglages entre deux démarrages. OSYR y en garde deux : `slot`, le bon système, et `try`, un système à démarrer une fois à l'essai. Voir [[boot-and-slots#grub]].

### Garde-fou (guard) {#guard}

Du code fixe que le modèle ne peut pas sauter. Dans l'assistant, les garde-fous décident si un appel d'outil s'exécute, interroge la personne ou est refusé ([[guards]]). Le **garde du modèle**, `osyr-llama-guard`, est la seule porte vers le serveur du modèle local ([[model-server#guard]]).

### Famille mise de côté (held-out family) {#held-out}

Une famille du banc d'essai dont les conversations ne servent jamais à entraîner un modèle (`split = "heldout"`), si bien qu'un score sur elle mesure ce que le modèle sait faire, pas ce dont il se souvient. Voir [[tests-and-bench#family]].

### Indice (hint) {#hint}

L'étape suivante suggérée, en une ligne, dans chaque réponse d'`osyr`. Le modèle la suit, donc les indices sont écrits avec soin. Voir [[osyr-cli#result]].

### Refus de saut {#hop-refusal}

Le refus de l'assistant d'ouvrir une application de plus tant qu'une application déjà ouverte pour ce message n'a pas eu un seul de ses outils appelé. Le résultat est `APP_NOT_OPENED`, qui nomme l'application ouverte. Pas encore publié. Voir [[assistant#hops]].

### Hôte (host) {#host}

Dans Falken, la partie du système d'exploitation qui démarre les applications et fait tout ce qui entoure une capacité : interroger, vérifier après coup, journaliser, montrer des vues et annuler. Voir [[falken-apps#host]].

### ICE {#ice}

La partie de WebRTC qui trouve un chemin réseau entre deux ordinateurs, en essayant d'abord les adresses directes et un relais en dernier. Voir [[calls#who]].

### initramfs {#initramfs}

Un petit premier système que beaucoup de versions de Linux démarrent avant le vrai, pour trouver et déverrouiller le disque. OSYR n'en a pas : son noyau trouve tout seul la partition racine. Voir [[boot-and-slots]].

### Disque installé (installed disk) {#installed-disk}

Un ordinateur où `osyr-install` a mis OSYR sur son propre disque, avec deux emplacements système et `/home`. Seul un disque installé a des mises à jour d'image et des dossiers personnels chiffrés. À comparer avec [[glossary#stick]]. Voir [[install-and-first-start]].

### Code d'invitation (invite code) {#invite-code}

Un court code, valable quelques minutes, qui permet à un nouvel appareil de rejoindre la synchronisation d'une personne. Voir [[sync-and-sharing#pairing]].

### Fichier de clé (key file) {#key-file}

Un petit fichier JSON par personne, gardé par root sur le volume `/home` chiffré, qui contient la clé du dossier personnel de la personne scellée par le mot de passe et par la phrase de récupération. Voir [[people-and-homes#key-file]].

### Fragment de noyau (kernel fragment) {#kernel-fragment}

Le court fichier `board/osyr/kernel/osyr.fragment` qui ne liste que les options du noyau qu'OSYR change, avec une raison à côté de chacune. Voir [[build-and-image#kernel]].

### KVM {#kvm}

La prise en charge par le noyau de l'exécution d'une machine virtuelle à presque pleine vitesse. Le QEMU du serveur de compilation n'en a pas, donc les tests d'image y sont lents. Voir [[tests-and-bench#qemu]].

### Layer surface {#layer-surface}

Une surface Wayland qui n'est pas une fenêtre ordinaire : un programme la place au-dessus ou à côté des fenêtres, comme une barre ou une liste au milieu de l'écran. Voir [[desktop#switcher]].

### Linger {#linger}

Un réglage de systemd qui garde les services propres à une personne en marche après sa déconnexion. OSYR le retire à chaque démarrage, puisqu'il garderait un dossier personnel ouvert. Voir [[people-and-homes]].

### llama-server {#llama-server}

Le programme du projet llama.cpp qui fait tourner un modèle de langage et répond par HTTP. Le modèle local d'OSYR tourne dedans, derrière le garde du modèle. Voir [[model-server]].

### Modèle local (local model) {#local-model}

Le modèle de langage qui tourne sur le propre processeur de l'ordinateur, si bien que rien ne quitte l'ordinateur. L'autre sorte de fournisseur est un fournisseur distant. Voir [[assistant#providers]].

### logind {#logind}

La partie de systemd qui sait qui est connecté, sur quel écran, et donne à la personne active le clavier, le son et la carte graphique.

### LUKS {#luks}

Le format Linux standard pour une partition de disque chiffrée (OSYR utilise la version 2, LUKS2). Un OSYR installé peut y mettre `/home`, ouvert avec la phrase secrète de démarrage ou la clé de récupération. Voir [[install-and-first-start#diskcrypt]].

### mako {#mako}

Le programme qui affiche les notifications sur le bureau. Voir [[desktop#notify]].

### Manifeste (manifest) {#manifest}

Deux choses dans OSYR. Le **manifeste d'image** est le petit fichier texte signé qui décrit une version publiée (son commit, ses tailles, ses empreintes et sa date d'expiration) ; voir [[updates#image-trust]]. Un **manifeste Falken** est le fichier `.json` qui installe une application (son nom, sa description et sa commande) ; voir [[falken-apps#mcp]].

### MCP {#mcp}

Model Context Protocol : une façon standard pour un programme d'offrir des outils à un assistant. Chaque application Falken est un serveur MCP qui parle sur son entrée et sa sortie standard. Voir [[falken-apps#mcp]].

### Famille pour la mesure seulement (measure-only family) {#measure-only}

Une famille du banc d'essai utilisée seulement pour mesurer, jamais pour entraîner, quoi que dise tout autre fichier (celles en français, catalan, allemand, italien et portugais). Elle est toujours mise de côté. Voir [[tests-and-bench#family]].

### Aide multimédia (media helper) {#media-helper}

`osyr-call-rtc`, le programme C++ qui porte la voix et la vidéo d'un appel privé avec WebRTC et scelle chaque trame. Voir [[calls#helper]].

### micpick {#micpick}

Le module `micpick.py` : l'unique endroit qui décide de quel micro chaque écoute d'OSYR enregistre (celui choisi, sinon un casque Bluetooth, sinon celui par défaut), fixé pour toute la session. Nouveau dans la v0.72.0. Voir [[everyday-tools]].

### MTP {#mtp}

Le mode de transfert de fichiers des téléphones et appareils photo branchés par câble. OSYR ne le gère pas : un téléphone dans ce mode n'est pas ouvert comme un disque, et `osyr disk list` le dit et renvoie à `osyr share` ou à une clé USB. Voir [[everyday-tools#disk]].

### must_change {#must-change}

Un drapeau dans le fichier de clé d'une personne, fixé quand un administrateur a choisi le mot de passe (`osyr people add`, `osyr people password`). À la connexion suivante, la personne doit choisir un autre mot de passe et reçoit une nouvelle phrase de récupération ; la même écriture efface le drapeau. Voir [[people-and-homes#must-change]].

### nftables {#nftables}

Le filtre de paquets de Linux. Le pare-feu d'OSYR est un jeu de règles nftables qui laisse tout sortir et n'entrer que les réponses. Voir [[security-hardening#firewall]].

### OSYR Browser {#osyr-browser}

Le navigateur web d'OSYR : sa propre compilation du code de Firefox, incluse dans le système (app id `osyr-browser`) et
mise à jour seulement avec une mise à jour de l'image. Voir [[falken-apps#firefox]] et [[the-box#other-browser]].

### Surcouche (overlay) {#overlay}

Le dossier `board/osyr/rootfs-overlay/` : les propres fichiers d'OSYR (scripts, réglages, unités, le code `osyr`) copiés tels quels par-dessus le système construit. Les mises à jour du code remplacent ces fichiers. Voir [[build-and-image#overlay]].

### PAM {#pam}

Pluggable Authentication Modules : la bibliothèque Linux que les programmes de connexion utilisent pour vérifier un mot de passe et ouvrir une session, d'après une liste d'étapes écrite dans `/etc/pam.d/`. Voir [[when-you-log-in#pam]].

### PARTUUID {#partuuid}

Le nom d'une partition fait de la signature du disque et du numéro de la partition. On dit au noyau de trouver sa racine par ce nom (`root=PARTUUID=...-02` pour l'emplacement A). Voir [[boot-and-slots#grub]].

### Personne (person) {#person}

Un compte de l'ordinateur dans le groupe `osyr-people`, avec un dossier personnel que seule elle peut ouvrir. Voir [[people-and-homes#roles]].

### Emplacement (place) {#place}

Le champ du résultat d'une application qui dit où se trouve vraiment sa fenêtre (son bureau et son écran), lu dans l'arbre de sway et jamais supposé. Nouveau dans la v0.72.0. Voir [[the-box]].

### Piper {#piper}

Les voix naturelles avec lesquelles parle OSYR, exécutées par le programme sherpa-onnx. Voir [[voice#pieces]].

### PipeWire {#pipewire}

Le serveur de son : tout enregistrement et toute lecture passe par lui. Voir [[voice#pieces]].

### PKCS#11 {#pkcs11}

Une interface standard par laquelle un programme utilise une clé détenue par un autre. OSYR Browser s'identifie avec un
certificat personnel grâce à un module PKCS#11 d'OSYR, tandis que la clé reste dans le coffre de mots de passe. Voir
[[everyday-tools#passwords]].

### PL1 {#pl1}

Le nom que donne Intel à la limite de puissance soutenue d'un processeur : combien de watts il peut consommer longtemps. Beaucoup de portables l'ont plus basse que ce que le processeur permet ; `osyr sys power limit` peut la relever. Voir [[diagnostics#power-limit]].

### podman {#podman}

Le programme qui exécute des conteneurs en tant que la personne, sans root. La boîte l'utilise. Voir [[the-box]].

### powercap et RAPL {#powercap}

L'interface du noyau (`/sys/class/powercap`, avec les domaines RAPL d'Intel) pour lire et fixer les limites de puissance d'un processeur. OSYR n'y écrit que la limite à long terme ; un ordinateur qui n'en a pas (une machine virtuelle, un processeur AMD) répond `POWER_LIMIT_UNSUPPORTED`. Voir [[diagnostics#power-limit]].

### Appel privé (private call) {#private-call}

Un appel entre OSYR, ou avec toute personne qui ouvre un lien dans un navigateur, sans numéro de téléphone et sans compte. Il est chiffré de bout en bout : le serveur d'appels ne fait que présenter les deux côtés. Voir [[calls]].

### Privstate (état privé) {#privstate}

Les dossiers personnels du système (clés wifi, appairages Bluetooth, crontabs, le journal, les prompts enregistrés du modèle) gardés dans un magasin sur le `/home` chiffré et montés par montage lié à leur place à chaque démarrage. Voir [[boot-and-slots#privstate]].

### Rapport de problème (problem report) {#problem-report}

Le paquet de journaux et de résultats de tests qu'`osyr-diag` empaquette et, une fois que la personne a dit oui, envoie au récepteur du projet. Il laisse de côté les clés et les mots de passe wifi, et des applications il ne prend que des comptes, jamais une note ni un mail. Voir [[diagnostics#diag]].

### Tête du prompt {#prompt-head}

Le début du prompt fixe du chat, jusqu'au premier outil d'application, enregistré comme un état à part (`head-u<uid>-<hash>.bin`) à côté du prompt entier. Nouveau dans la v0.72.0. Voir [[assistant#saved-states]].

### Protecteur (protector) {#protector}

La clé du dossier personnel scellée avec un secret (le mot de passe ou la phrase de récupération). Un fichier de clé en contient un de chaque. Voir [[people-and-homes#key-file]].

### Fournisseur (provider) {#provider}

Un serveur qui répond aux requêtes de chat de l'assistant : le modèle local, ou un serveur distant que la personne a ajouté. Voir [[assistant#providers]].

### QEMU {#qemu}

Un programme qui fait semblant d'être un ordinateur entier. Les tests d'image d'OSYR y démarrent l'image. Voir [[tests-and-bench#qemu]].

### Appel silencieux {#quiet-call}

Un appel à un outil d'application qui ne fait que lire et donne la même réponse à chaque fois, et ne lit ni le monde ouvert ni l'écran. Il ne compte pas comme un changement, et s'il est répété à l'identique on dit au modèle « Same as before ». Pas encore publié. Voir [[assistant#same-as-before]].

### readline {#readline}

La bibliothèque avec laquelle bash et d'autres programmes lisent une ligne tapée : s'y déplacer, l'historique, annuler. Voir [[desktop#editkeys]].

### Clé de récupération (recovery key) {#recovery-key}

La seconde clé du volume `/home` chiffré, montrée une fois par l'installateur. Elle ouvre le disque au démarrage quand la phrase secrète de démarrage est perdue. Ce n'est pas la même chose que la phrase de récupération d'une personne. Voir [[install-and-first-start]].

### Phrase de récupération (recovery phrase) {#recovery-phrase}

Quatorze groupes de quatre caractères, montrés une fois quand une personne est créée, qui ouvrent le dossier personnel de la personne quand le mot de passe est oublié. La phrase qu'un administrateur voit en ajoutant ou en réinitialisant une personne est temporaire : à la première connexion de la personne, elle est remplacée par une nouvelle phrase à elle et cesse de fonctionner. Voir [[people-and-homes#recovery]] et [[people-and-homes#must-change]].

### Code de résultat (result code) {#result-code}

Le mot anglais stable avec lequel répond chaque commande `osyr`, comme `OK`, `NET_NO_LINK` ou `CONFIRM_REQUIRED`. Les scripts et le modèle agissent d'après lui, pas d'après la formulation. Voir [[osyr-cli#result]].

### Retour en arrière (rollback) {#rollback}

Revenir au système de l'autre emplacement après une mise à jour d'image (`osyr update image rollback`), ou remettre les fichiers de la dernière mise à jour du code (`osyr update code rollback`). Voir [[updates#trial]].

### Sans root (rootless) {#rootless}

Se dit des conteneurs qui s'exécutent en tant que personne ordinaire, pas en tant que root. Ils ont besoin de plages d'identifiants d'utilisateur libres, gardées dans `/etc/subuid` et `/etc/subgid`. Voir [[the-box]].

### Scellé (sealed) {#sealed}

Chiffré de sorte que seul le détenteur d'une clé puisse l'ouvrir, et que tout changement soit remarqué. Les éléments de synchronisation, la signalisation des appels et les clés des dossiers personnels sont scellés. Voir [[sync-and-sharing#keys]].

### seccomp {#seccomp}

Un filtre du noyau qui limite les appels système qu'un programme peut faire. Les sessions du banc d'essai et l'écran de connexion en utilisent un. Voir [[tests-and-bench#run]].

### Prompt enregistré {#saved-prompt}

L'état enregistré du prompt fixe du chat : un fichier `prefix-u<uid>-<hash>.bin` que llama-server écrit et relit, pour qu'un démarrage n'ait pas à relire tout le prompt. Voir [[model-server#saved-prompts]].

### Second modèle (second model) {#second-model}

Un modèle plus gros auquel le modèle local peut confier toute une tâche (l'outil `ask_server`), après l'accord de la personne. Voir [[assistant#providers]].

### Contexte de sécurité (security context) {#security-context}

Un protocole Wayland par lequel un compositeur comme sway marque les programmes qui se connectent par un même socket comme étant sous protection, et leur cache les protocoles qui agissent sur tout le bureau (taper à la place de la personne, copier l'écran, le presse-papiers sans avoir le focus). Les programmes de la boîte reçoivent un tel socket. Voir [[the-box#view]].

### Clés d'émetteur (sender keys) {#sender-keys}

Dans un appel de groupe, les clés avec lesquelles chaque membre scelle sa propre voix. Elles changent quand quelqu'un arrive ou part. Voir [[calls#group]].

### setuid {#setuid}

Une marque sur un programme qui le fait s'exécuter avec les droits de son propriétaire (généralement root) quel que soit celui qui le lance ; setgid fait la même chose pour le groupe. OSYR en garde une courte liste fermée. Voir [[security-hardening#setuid]].

### Code de configuration (setup code) {#setup-code}

Un code à usage unique que l'administrateur du serveur de synchronisation fabrique pour l'espace d'une personne ; le premier appareil de la personne le rejoint avec lui. Voir [[sync-and-sharing#pairing]].

### SFU {#sfu}

Selective forwarding unit : un serveur qui reçoit le flux scellé de chaque membre dans un appel de groupe et le transmet aux autres, sans aucune clé. Celui d'OSYR est `osyr-sfu`. Voir [[calls#group]].

### SIP {#sip}

Le protocole standard des fournisseurs de téléphonie par Internet. Les appels téléphoniques ordinaires d'OSYR l'utilisent. Voir [[calls#sip]].

### Commande à barre oblique (slash command) {#slash-command}

Une ligne tapée dans le chat qui commence par `/` (`/update`, `/report`, `/voice`). Le chat la traite lui-même, sans le modèle. Voir [[assistant#slash]].

### Emplacement (slot) {#slot}

Le plus souvent, l'une des deux copies du système sur un disque installé, A et B : l'une tourne, une mise à jour est écrite dans l'autre ([[boot-and-slots#slots]]). Le mot sert aussi pour une conversation que llama-server garde en mémoire ([[model-server]]), et pour un emplacement de clé d'un volume LUKS ([[install-and-first-start]]).

### Espace (space) {#space}

Deux choses dans OSYR. Le premier mot après `osyr`, un groupe de commandes liées comme `osyr net` ou `osyr people` ([[osyr-cli]]). Et le magasin d'une personne sur le serveur de synchronisation, avec une limite de taille ([[sync-and-sharing#server]]).

### Marque de péremption (stale mark) {#stale-mark}

Le fichier `/var/lib/osyr/accounts-stale` dans un emplacement système : il dit que l'autre emplacement a des comptes plus récents, si bien que le prochain démarrage de cet emplacement les fusionne d'abord. Voir [[updates#accounts-merge]].

### Phrase secrète de démarrage (start-up passphrase) {#start-up-passphrase}

La phrase secrète du volume `/home` chiffré, tapée à chaque démarrage d'un disque installé. C'est le verrou du foyer ; chaque personne a encore son propre mot de passe. Voir [[install-and-first-start]].

### Clé USB (stick) {#stick}

OSYR qui tourne depuis la clé USB sur laquelle il a été écrit : un système, une personne appelée `osyr` connectée automatiquement, pas de mises à jour d'image. À comparer avec [[glossary#installed-disk]]. Voir [[boot-and-slots]].

### STUN {#stun}

Un petit service qui dit à un ordinateur son adresse réseau publique, pour qu'un appel puisse essayer un chemin direct. Voir [[calls#who]].

### sudo {#sudo}

Le programme qui exécute une commande en tant que root. Sur OSYR, un administrateur l'utilise avec son propre mot de passe ; quelques commandes exactes peuvent s'exécuter sans. Voir [[security-hardening#sudo]].

### sway {#sway}

Le programme qui dessine le bureau et ses fenêtres (un compositeur Wayland). Voir [[desktop]].

### swayidle et swaylock {#swaylock}

swayidle exécute des commandes après que l'ordinateur est resté inactif ; swaylock est le verrouillage d'écran qu'il démarre. Voir [[login-and-session#lock]].

### Balayage (sweep) {#sweep}

`osyr-homekey sweep` : retire du noyau la clé du dossier personnel de chaque personne qui n'est pas connectée. Voir [[people-and-homes#sweep]].

### sysctl {#sysctl}

Un réglage du noyau en marche, comme `kernel.kptr_restrict`. OSYR en fixe une liste à chaque démarrage. Voir [[security-hardening#sysctl]].

### Tour souillé (tainted turn) {#tainted-turn}

Un tour dans lequel l'assistant a lu un texte que quelqu'un d'autre a pu écrire (un mail, une page web). Dans un tour souillé, certaines actions interrogent de nouveau la personne même si elle avait dit « toujours » avant. Voir [[when-you-ask]].

### Fusion à trois voies (three-way merge) {#three-way-merge}

Comparer l'ancienne version livrée d'un fichier, sa nouvelle version et la copie sur le disque, pour distinguer ce que la version a changé de ce que la personne a changé. Les mises à jour du code et d'image l'utilisent pour les réglages. Voir [[updates#code]].

### Jeton (token) {#token}

Deux choses dans OSYR. Un morceau de mot, l'unité dans laquelle un modèle de langage lit et écrit du texte et dans laquelle son contexte est compté ([[model-server]]). Et un jeton de confirmation ([[glossary#confirmation-token]]).

### Outil, appel d'outil (tool, tool call) {#tool}

Un outil est ce que le modèle peut demander d'exécuter : la commande `osyr`, le shell, la capacité d'une application Falken. Un appel d'outil est la demande du modèle d'en exécuter un ; un garde-fou décide s'il s'exécute. Voir [[assistant#tools]].

### Trace {#trace}

La ligne que chaque outil d'OSYR écrit sur chaque exécution dans `~/.local/state/osyr/tools.log` : ce qui s'est exécuté, comment cela s'est terminé, combien de temps cela a pris, jamais ce que la personne a tapé. Voir [[diagnostics#trace]].

### Essai (trial) {#trial}

Le premier démarrage d'une version de système nouvellement installée. Elle n'est gardée que si quelqu'un se connecte et que le bureau et le modèle fonctionnent ; sinon le démarrage suivant revient à la version précédente. Voir [[updates#trial]].

### TURN {#turn-relay}

Un relais de dernier recours qui fait passer le flux scellé d'un appel quand les deux côtés ne peuvent pas s'atteindre directement. Voir [[calls#turn]].

### Tour (turn) {#turn}

Tout ce qui va d'une question de la personne à la réponse finale de l'assistant, avec tous les appels d'outils entre les deux. Voir [[assistant#turn]].

### tty1 {#tty1}

La première console texte de l'ordinateur. Sur OSYR, la connexion y est affichée, même quand l'image est graphique. Voir [[login-and-session#terms]].

### uaccess {#uaccess}

Une étiquette sur un périphérique (son, caméra, graphismes) qui ne donne accès qu'à la personne dont la session est active à l'écran. Voir [[security-hardening#devices]].

### Variante (variant) {#variant}

Une conversation concrète tirée d'une famille du banc d'essai. La variante *n* est toujours le même tirage, si bien que deux modèles sont comparés sur les mêmes conversations. Voir [[tests-and-bench#family]].

### Vérificateur (verifier) {#verifier}

`bench/verify.py`, qui juge une conversation du banc d'essai d'après l'état de la machine avant et après elle et la conversation enregistrée, jamais d'après ce que l'assistant affirme. Voir [[tests-and-bench#verify]].

### Vecteur de versions (version vector) {#version-vector}

Une petite table « appareil : combien de changements il a faits », gardée avec chaque élément synchronisé pour savoir laquelle de deux versions est plus récente ou si elles sont en conflit. Voir [[sync-and-sharing#cycle]].

### Vue (view) {#view}

Une fenêtre qui montre à la personne le document ou la liste d'une application Falken et se rafraîchit toute seule ; l'assistant n'en reçoit qu'un court résumé. Voir [[falken-apps#views]].

### Wayland {#wayland}

Le protocole entre les programmes et l'écran sur le bureau d'OSYR. Voir [[desktop]].

### WebRTC {#webrtc}

La façon standard dont les navigateurs envoient voix et vidéo directement entre deux ordinateurs. Les appels privés d'OSYR l'utilisent. Voir [[calls#who]].

### Fenêtre au premier plan (window in front) {#window-in-front}

La fenêtre que la personne avait devant elle quand une demande a commencé, notée par le chat d'après les propres événements de focus de sway, jamais nommée par le modèle. L'outil `front` ne lit que celle-là. Voir [[voice-anywhere#front]].

### WirePlumber {#wireplumber}

Le programme qui choisit les périphériques de son et garde leurs volumes pour PipeWire. Il démarre avec le gestionnaire de la personne ; OSYR répare son dossier d'état à l'ouverture de session, et un script WirePlumber tient la boîte à l'écart du microphone. Voir [[login-and-session#user-units]].

### X-Wing {#x-wing}

Un échange de clés qui combine le X25519 classique avec le ML-KEM-768 post-quantique, pour que le trafic enregistré reste sûr même face à un futur ordinateur quantique. Les appels privés et l'appairage de la synchronisation l'utilisent. Voir [[calls#handshake]].

### Zone {#zone}

Dans les garde-fous, le genre d'endroit où se trouve un chemin (par exemple un endroit caché, un fichier de connexion, un fichier système), ce qui décide si l'assistant peut le lire ou l'écrire. Voir [[guards#zones]].

### zram {#zram}

De l'espace d'échange qui vit en mémoire, compressé, pour qu'un ordinateur sans partition d'échange puisse comprimer la mémoire peu utilisée au lieu de se figer. Voir [[boot-and-slots#zram]].
