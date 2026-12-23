---
id: security-hardening
title: Le durcissement et osyr security status
short: Durcissement et état
summary: Les protections propres au système (pare-feu, réglages du noyau, règles sudo, programmes setuid, dossiers privés) et le contrôle en lecture seule qui dit lesquelles tiennent.
commit: 9db4fdde
---

## Pourquoi cette pièce existe {#why}

Un ordinateur avec un assistant local qui lance des commandes, plusieurs personnes qui le partagent, et un réseau dans un café : chacun de ces éléments
est une façon pour quelque chose de mal tourner. Ce chapitre parle des protections du **système lui-même**, celles qui sont
là quelle que soit la personne qui utilise l'ordinateur, et de la commande qui les vérifie.

Deux tâches, séparées exprès :

1. **Mettre en place les protections.** De simples fichiers de configuration dans l'image : un pare-feu, des réglages du noyau, des règles pour `sudo`, une
   liste fermée de programmes qui peuvent s'exécuter avec des droits supplémentaires, des règles d'accès au micro et à la caméra.
2. **Dire lesquelles tiennent.** `osyr security status` lit l'ordinateur en marche et rapporte un score et ce qui échoue. Il
   ne change rien, ne demande rien, et n'envoie jamais rien à l'extérieur.

Ce qui protège l'assistant (ce qu'il peut lancer, quand il vous demande) est un autre chapitre : [[guards]]. Ce qui protège les fichiers d'une
personne est [[people-and-homes]]. Ce chapitre est le plancher sous les deux.

## Le pare-feu {#firewall}

{{file:board/osyr/rootfs-overlay/etc/nftables.conf}} est le jeu de règles de **nftables**, le filtre de paquets de Linux. Il est
chargé par {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firewall.service}}, qui démarre avant le réseau
(`Before=network-pre.target`, sans dépendances par défaut), si bien qu'il n'y a jamais un instant où tout est ouvert. L'unité est
activée dans la liste de préréglages de l'image.

Les règles, en mots simples :

- Tout peut **sortir** (`chain output`, politique accept).
- Pour ce qui **entre**, la politique est **drop** (`chain input`). Laissé entrer : le bouclage propre de l'ordinateur, les réponses aux connexions
  ouvertes d'ici (`ct state established,related`), quelques sortes d'ICMP (les types d'erreur, et le ping lentement :
  5 par seconde), la découverte de voisins d'IPv6, les annonces de routeur et les requêtes d'écoute multicast (IPv6 ne marche pas
  sans elles), les réponses du serveur DHCP, et les réponses des imprimantes et scanners à mDNS. Les paquets dont l'état de connexion est
  invalide sont jetés.
- Le **transfert** entre réseaux est jeté (`chain forward`).
- Une porte de plus, **`share4`** : un ensemble de paires (sous-réseau domestique, port) avec un délai. `osyr share` ouvre un port au
  réseau domestique pendant qu'il s'exécute, par un petit programme root, et le noyau le ferme tout seul quand le temps est écoulé
  ([[sync-and-sharing]]).

La table s'appelle `inet osyr` ; le fichier commence par `destroy table inet osyr` et la refait, si bien que recharger ne
touche jamais les règles d'autres programmes (conteneurs, un VPN). Pour ouvrir quelque chose en local, une personne met un fichier `*.nft` dans
`/etc/nftables.d/` (voir {{file:board/osyr/rootfs-overlay/etc/nftables.d/README}}) et lance
`sudo systemctl reload osyr-firewall`. L'unité n'utilise que quelques options de bac à sable (`NoNewPrivileges` et semblables) et
dit pourquoi : une erreur dans cette unité, c'est un ordinateur sans pare-feu.

:::note
Les appels n'ont besoin de rien d'ouvert ici : le fournisseur de téléphonie envoie les appels entrants par la connexion qu'OSYR a ouverte en premier, et
c'est une réponse, que le pare-feu laisse entrer ([[calls]]).
:::

## Réglages du noyau et du réseau {#sysctl}

{{file:board/osyr/rootfs-overlay/etc/sysctl.d/80-osyr-hardening.conf}} est lu au démarrage par `systemd-sysctl`. Chaque ligne
a un commentaire qui dit ce qu'elle coûte et ce qu'elle empêche. Les groupes :

| Groupe | Exemples | Ce que cela empêche |
| --- | --- | --- |
| ce que le noyau dit aux programmes | `kernel.kptr_restrict`, `dmesg_restrict`, `perf_event_paranoid` | un programme de la personne qui apprend des adresses ou des journaux du noyau |
| programme contre programme | `kernel.yama.ptrace_scope = 1`, `fs.suid_dumpable = 0`, `fs.protected_*` | lire la mémoire d'un autre programme, des copies de mémoire de programmes privilégiés, des astuces avec des liens et des fichiers dans `/tmp` |
| charger du code dans le noyau | `unprivileged_bpf_disabled`, `kexec_load_disabled`, `sysrq = 0` | un programme qui charge son propre code dans le noyau, un autre noyau, la touche SysRq |
| réseau | `accept_redirects = 0`, `send_redirects = 0`, `use_tempaddr = 2`, `ping_group_range` | un routeur qui détourne les paquets de cet ordinateur ; une adresse IPv6 stable qui suit la personne ; et cela garde `ping` fonctionnel sans programme setuid |

Chaque clé existe dans le noyau de l'image (un test lit le `.config` du noyau), donc aucune n'a de `-` devant : une clé manquante
doit se voir au démarrage, pas être ignorée. Les espaces de noms utilisateur ne sont **pas** éteints, exprès : la boîte ([[the-box]]) en a besoin.

## Droits d'administrateur : sudo {#sudo}

Sur OSYR, une personne qui est administrateur est membre du groupe `wheel`. Les fichiers de
{{dir:board/osyr/rootfs-overlay/etc/sudoers.d/}} décident ce que `sudo` leur permet de faire :

- `00-osyr-defaults` : les propres réglages de `sudo`, écrits en toutes lettres pour ne pas dépendre du paquet. Un `secure_path` fixe,
  `env_reset`, `use_pty`, et un mot de passe retenu pour un seul terminal et 5 minutes au plus (`timestamp_type=tty`,
  `timestamp_timeout=5`).
- `wheel` : `%wheel ALL=(ALL:ALL) ALL`. Un administrateur peut tout faire, **avec son mot de passe**.
- `zz-osyr-*` : quelques commandes exactes qui n'ont **pas besoin de mot de passe**, par groupe et jamais par nom de personne. Elles se classent après
  `wheel` exprès, parce que `sudo` applique la dernière règle qui correspond, et celle de `wheel` l'emporterait sur elles.

| Fichier | Qui | La commande, rien d'autre |
| --- | --- | --- |
| `zz-osyr-cron` | tout le monde (`%osyr-people`) | `osyr-crontab`, la crontab propre de la personne |
| `zz-osyr-disk` | tout le monde | `osyr-automount eject *`, un disque monté pour elle |
| `zz-osyr-firewall` | tout le monde | `nft list ruleset`, qui ne fait que lire |
| `zz-osyr-power` | tout le monde | `systemctl suspend`, quand la batterie se vide |
| `zz-osyr-share` | tout le monde | `osyr-share-port open *` et `close *` |
| `zz-osyr-firefox` | tout le monde | `systemctl start --no-block osyr-firefox-update@person.service` : installe ou met à jour l'autre navigateur, avec son propre compte ([[the-box#other-browser]]) |
| `zz-osyr-homekey` | tout le monde | `osyr-homekey passwd`, `recovery`, `status` : le mot de passe et la phrase propres de la personne ([[people-and-homes]]) |
| `zz-osyr-settings` | tout le monde, et `wheel` | `osyr-settings-root` avec un premier mot fixe (ci-dessous) |

{{file:board/osyr/rootfs-overlay/etc/pam.d/sudo}} est la copie propre à OSYR du fichier [[glossary#pam|PAM]] de sudo, sans l'option qui
accepte un mot de passe vide, et sans ligne de clé du dossier personnel : taper un mot de passe pour `sudo` ne doit jamais ouvrir le dossier de personne. Sa
ligne `pam_wheel.so use_uid` veut dire que seul un membre de `wheel` (ou root) peut passer le contrôle du mot de passe de `sudo` ; les
règles sans mot de passe ci-dessus sautent ce contrôle.

### L'assistant root pour les réglages {#settings-root}

`osyr-settings-root` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root}}) est un petit programme que
les personnes peuvent lancer en root par `sudo` sans mot de passe, et seulement avec ces arguments :

| Mot | Qui | Quoi |
| --- | --- | --- |
| `timezone AREA/CITY` | une personne ou un administrateur | fait pointer `/etc/localtime` vers une zone du tzdata de l'image |
| `lid suspend\|lock\|ignore` | une personne ou un administrateur | ce que fait la fermeture du capot quand l'ordinateur est branché (sur batterie il se met toujours en veille) |
| `power battery\|auto` | une personne ou un administrateur | le profil d'énergie maintenant |
| `bt-reset` | une personne ou un administrateur | ramène un adaptateur Bluetooth disparu après une mise en veille (`osyr bt reset`, [[everyday-tools#net-bt]]) : il lance `osyr-bt-recover reset` et transmet sa seule ligne de JSON ; aucun mot de l'appelant n'atteint ce programme |
| `login-look THEME ACCENT LANG KEYBOARD` | seulement à l'appel d'un administrateur ; sinon il ne fait rien et le dit | la copie de l'apparence pour l'écran de connexion |
| `llama-threads N\|default` | un administrateur | les fils du modèle local |
| `power-limit WATTS\|default` | un administrateur | la limite de puissance soutenue du processeur sur secteur : 1 à 3 chiffres ASCII ou `default` ; il lance `osyr sys power limit-apply --set`, qui vérifie les bornes, enregistre et applique ([[diagnostics#power-limit]]) |
| `background pause\|resume` | un administrateur | la vérification quotidienne des mises à jour mise en pause 24 heures au plus |

La règle sudoers n'est **jamais le seul verrou**. L'assistant revérifie l'appelant à partir de `SUDO_UID` et des fichiers de comptes
(`caller` ; un nom donné en argument n'est jamais cru), vérifie chaque mot (une zone doit être un vrai fichier compilé dans
le dossier tzdata, jamais un lien qui en sort), et affiche une seule ligne de JSON. C'est la raison pour laquelle une personne peut changer le fuseau
horaire sans être administrateur, et qu'une personne ne peut pas changer les fils du modèle ni la limite de puissance du processeur.

La vérification `admin.passwordless_rules` ([[security-hardening#status]] plus bas) contient les mêmes règles, mot
pour mot, dans `PEOPLE_RULES` et `WHEEL_RULES` de `secchecks.py` : une règle ajoutée à `zz-osyr-settings` doit y être
ajoutée aussi, sinon la vérification échoue. La v0.73.0 a ajouté `bt-reset` à la première liste et `power-limit` à la
seconde.

### À quelle fréquence l'assistant demande {#sudo-password}

{{file:board/osyr/rootfs-overlay/etc/osyr/security.conf}} a une seule ligne, `SUDO_PASSWORD` : `always`, `task` ou `minutes`
(la valeur par défaut : une fois, puis plus pendant 5 minutes). C'est la fréquence à laquelle les commandes d'administrateur *de l'assistant* demandent le
mot de passe. Elle se change avec `osyr sys sudo`, qui demande d'abord le mot de passe, si bien que l'assistant ne peut pas affaiblir sa propre
limite ([[guards]]).

Le réglage gouverne les outils de l'assistant qui écrivent ou modifient des fichiers. Une commande **shell** d'administrateur redemande toujours le mot de passe, quelle que soit la valeur : quand elle se termine, tout ce qu'elle a laissé en marche est arrêté et `sudo -k` fait oublier le mot de passe à sudo ([[guards#fence]]).

## Les programmes avec des droits supplémentaires {#setuid}

Un programme avec un bit **setuid** ou **setgid** s'exécute avec les droits de son propriétaire, quelle que soit la personne qui le lance. C'est ainsi que `sudo` fonctionne,
et aussi ainsi que fonctionnent beaucoup d'attaques. La liste est donc fermée :
{{file:board/osyr/rootfs-overlay/usr/share/osyr/privileged-programs.txt}} nomme les rares que l'image possède :
`newuidmap` et `newgidmap` (pour les conteneurs [[glossary#rootless|sans root]]), `sudo`, l'assistant de lancement de D-Bus et `unix_chkpwd` de PAM. Le fichier
dit lesquels ont perdu le bit et quand (`passwd`, par exemple, dans la v0.60.0 : le mot de passe d'une personne est aussi la clé de son dossier personnel,
donc seul `osyr-homekey` le change). Une nouvelle ligne demande une raison écrite. Trois choses comparent la liste avec la réalité : un
test de l'image compilée, un test sur l'image démarrée, et le contrôle `admin.privileged_programs` sur l'ordinateur en
marche.

## Périphériques et petits fichiers {#devices}

- {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/71-osyr-uaccess.rules}} marque les périphériques de son, de caméra et de graphisme
  `uaccess` : [[glossary#logind|logind]] donne l'accès à la personne dont la session est active à l'écran et le retire quand cette
  session n'est plus l'active. Les personnes ne sont donc **pas** mises dans les groupes `audio`, `video` ou `render`, et une personne qui
  est déconnectée, ou verrouillée derrière la session d'une autre, ne peut pas ouvrir le micro ni la caméra.
- {{file:board/osyr/rootfs-overlay/etc/pam.d/sshd}} est le fichier SSH de [[glossary#buildroot|Buildroot]] avec un seul changement : pas de `nullok`, si bien qu'un compte
  avec un mot de passe vide ne peut pas se connecter par SSH.
- {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-avahi.conf}} laisse n'importe qui *chercher* des imprimantes et des scanners
  par Avahi, mais seul root peut *publier* un service : un programme de la personne ne peut rien annoncer sur le réseau
  local.

## Les dossiers que les programmes ferment {#folders}

**Dossiers propres.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ownfolders.py}} connaît les dossiers propres d'OSYR et de Falken dans un
dossier personnel (`FOLDERS`, comme `.config/osyr`). `makedirs` donne le mode 0700 à chaque dossier qu'il crée (le `os.makedirs` de Python ne donne le mode
qu'au dernier). `close` s'exécute en root depuis `osyr-getty` à chaque démarrage et ferme tous ceux qu'une ancienne version a laissés ouverts. Il ouvre chaque dossier par son nom depuis le dossier personnel ouvert, sans jamais suivre un lien, et change
le mode à travers le dossier ouvert : un lien mis à sa place ne peut pas envoyer root ailleurs. Le dossier personnel lui-même est déjà
en 0700, donc c'est un second verrou.

**Qui est au clavier.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/seat.py}} répond à « qui est la personne à
l'écran ? » pour les services qui s'exécutent en root sans personne à qui demander. `active_person` demande à logind la session locale active sur
`seat0` et renvoie la personne, ou rien si personne n'est connecté ou si seul l'écran de connexion l'est. `is_admin` et
`in_group` lisent les fichiers de comptes. Il ne regarde jamais à l'intérieur d'un dossier personnel. La notification de mise à jour s'en sert ([[updates]] : une mise à jour est
l'affaire des administrateurs) et le monteur de disques aussi.

## osyr security status {#status}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secstatus.py#status}} est la commande. `secchecks.py` est la liste.

```sh
osyr security status            # a score for each category, and what fails
osyr security status network    # one category
osyr security status --all      # what passes too
osyr security list              # every check and the value it expects; reads nothing
```

### Une seule liste fermée de contrôles {#checks}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secchecks.py#check}} est un décorateur. Chaque contrôle a un identifiant avec sa
catégorie (`kernel.ptrace_scope`), un titre, la valeur attendue, une phrase de correction, et une **sonde** : une petite fonction qui
lit une chose et répond `(state, found)`. Il y a 62 contrôles dans sept catégories (`CATEGORIES`) :

| Catégorie | Contrôles | Exemples |
| --- | --- | --- |
| boot | 11 | dossier personnel chiffré, chiffrement du disque solide, aucun moyen de contourner la connexion sur la ligne de commande du noyau, pas de swap sur le disque |
| kernel | 12 | la plupart des réglages du fichier sysctl ci-dessus, disposition de la mémoire aléatoire (ASLR), modules du noyau signés |
| network | 8 | pare-feu en marche, politique d'entrée et de transfert drop, rien n'écoute, redirections éteintes |
| login | 16 | pas de mot de passe d'usine, verrouillage après de mauvais mots de passe, pas de mots de passe vides, SSH éteint ou par clés seulement, dossier personnel de chaque personne chiffré et fermé |
| admin | 6 | réglages de sudo fixés, seules les commandes livrées sans mot de passe, root verrouillé, seuls les programmes setuid listés |
| updates | 4 | clés de signature protégées, https seulement, pas en mode test, fichiers système à root et fermés |
| assistant | 5 | le modèle n'écoute que sur cet ordinateur et n'est atteint que par son garde-fou |

Une sonde répond par l'un de quatre états : `pass`, `fail`, `unknown` (elle n'a pas pu lire : « needs sudo », ou le nom d'une
exception) et `na` (ne s'applique pas : pas d'UEFI, pas d'enregistrement d'installation sur la clé USB, pas de SSH). **Une sonde ne lève jamais d'exception hors de
`run`** : une exception devient `unknown`, et les autres s'exécutent quand même. Quatre contrôles (Secure Boot, un système en lecture seule, le verrouillage
du noyau, les modules signés) sont `ships=False` : prévus dans `docs/SECURITY-PLAN.md` mais pas dans l'image. Ils lisent tout de même
la vraie valeur, donc sur un OSYR ils échouent normalement (ou sont `na`/`unknown`, comme Secure Boot sans UEFI), et la
sortie nomme la section du plan qui les couvre (`plan_label`).

### Lire sans toucher {#reading}

Chaque sonde lit à travers un seul préfixe, `OSYR_SEC_ROOT` (`P`), si bien que les tests et le banc d'essai peuvent s'exécuter sur un arbre inventé et
jamais sur la vraie machine. Les programmes qu'il doit lancer (`systemctl`, la lecture du pare-feu) passent par une seule fonction, `command` : sur
un vrai système, elle les lance, par chemin complet, parce que le `PATH` de la personne n'est pas de confiance ; avec un préfixe, elle ne répond qu'à partir
d'un fichier de l'arbre. La seule règle sans mot de passe que le contrôle utilise est `nft list ruleset`.

Rien de personnel n'est jamais mis dans `found` : seulement des nombres, des mots fixes et des noms de fichiers système. Une constatation sur
les personnes dit combien, jamais lesquelles. Un administrateur est compté sur toutes les personnes ; une personne ordinaire sur sa propre
ligne seulement, si bien qu'elle n'apprend rien sur personne d'autre.

### Le score {#score}

`summarize` et `score` dans `secstatus.py` calculent, par catégorie et pour tout l'ordinateur, le **pourcentage des réglages
lus qui tiennent** : réussis sur (réussis + échoués), arrondi à l'entier le plus proche. `unknown` et `na` ne sont pas comptés.
Le texte dit toujours « this counts settings, it is not a guarantee » (cela compte des réglages, ce n'est pas une garantie). Cette formulation a été ajoutée parce que l'assistant lisait « 89/100 » comme une note sur la sécurité de l'ordinateur.

La commande réussit chaque fois que les contrôles se sont exécutés. Un score bas n'est pas une erreur. Le seul échec est `NO_SYSTEM` : ni
`/etc/passwd` ni `/proc/cmdline` n'existe, comme quand un mauvais `OSYR_SEC_ROOT` se lirait sinon comme un ordinateur où
tout manque. Quand certains contrôles sont `unknown` et que l'appelant n'est pas root, l'indice dit que la personne peut lancer
`sudo osyr security status` dans un terminal pour les inclure, et que l'assistant ne doit pas le faire.

:::why
Le contrôle est construit pour être cru. Il lit l'état, pas les intentions ; il dit « n'a pas pu lire » plutôt que de deviner ; il
ne change jamais ce qu'il mesure ; et son score est formulé comme un décompte. Un outil de sécurité qui annonce 100 pour rien est
pire que pas d'outil.
:::

## Ce que cela ne fait pas {#limits}

- Il ne répare rien. Chaque contrôle qui échoue a une phrase `fix` qu'une personne peut suivre.
- Il lit des réglages, pas un comportement : il ne peut pas dire qu'un programme est compromis.
- Il ne couvre pas les propres décisions de l'assistant ([[guards]]) ni le chiffrement d'un dossier personnel au-delà de ce que l'assistant de clé
  rapporte ([[people-and-homes]]).
- Quatre protections prévues ne sont pas encore dans l'image (ci-dessus).
