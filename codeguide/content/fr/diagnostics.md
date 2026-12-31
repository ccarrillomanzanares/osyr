---
id: diagnostics
title: Diagnostics : traces, auto-tests et rapports de problème
short: Diagnostics
summary: Comment OSYR aide quand quelque chose ne va pas : la trace que laisse chaque outil, osyr sys et son test du matériel, le diagnostic de l'ordinateur lent, osyr-hwtest, et le rapport de problème avec son récepteur.
commit: be28ecde
---

## Pourquoi cette pièce existe {#why}

OSYR tourne sur des ordinateurs ordinaires que personne n'a testés avant : une puce wifi au mauvais pilote, un ventilateur encrassé, une
batterie usée. Quand quelque chose ne va pas, le propriétaire ne sait pas toujours dire quoi, et la personne qui répare
ne voit pas la machine. OSYR a donc quatre aides, de la plus petite à la plus grande :

1. **Une trace.** Chaque outil écrit une ligne sur chaque exécution, si bien qu'un rapport ultérieur peut dire ce qui a échoué et quand.
2. **Des auto-tests.** `osyr sys selftest` et `osyr-hwtest` vérifient le matériel et disent ce qui fonctionne.
3. **Un diagnostic.** `osyr sys diagnose` répond à « pourquoi mon ordinateur est-il lent ? » et propose des corrections.
4. **Un rapport de problème.** `osyr-diag` emballe les journaux et les résultats des tests et, si la personne est d'accord, les envoie à un
   récepteur que le projet fait tourner.

Une règle traverse les quatre : ce qui quitte l'ordinateur est **choisi par son nom et vérifié**, et ne contient jamais ce que
la personne a écrit, dit ou stocké. Chaque section ci-dessous dit ce que cela veut dire pour sa partie.

## La trace : une ligne par exécution {#trace}

Le fichier {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py}} écrit `~/.local/state/osyr/tools.log`, une ligne JSON par exécution d'un
outil. Une ligne a l'heure, le `tool` (les mots propres de la commande, comme `box install` ; jamais ce qui les suit), un
`event` (`ok`, `fail`, `crash`, `interrupted`...), un `code` de résultat (comme `NET_NO_LINK`), les `seconds` qu'elle a pris et
un court `detail`.

Qui l'écrit : `main()` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py}} enregistre chaque commande `osyr` une fois terminée
([[osyr-cli]]), avec les trames de l'échec quand elle a planté. Un outil Python peut envelopper son travail dans la classe
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py#timed}}. Un script shell appelle le petit programme
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-trace}} (`osyr-trace TOOL EVENT [CODE] [SECONDS] [DETAIL]`, qui se termine toujours par 0).

Trois règles gardent le journal inoffensif :

- **Le journal vérifie ce qu'on lui donne**, quel que soit l'appelant. Un nom d'outil qui n'est pas de simples mots en minuscules, un événement ou un
  code de mauvaise forme : tout devient `?` (`record`, avec les motifs `TOOL`, `EVENT`, `CODE`).
- **Le détail est nettoyé** par `scrub` : les adresses web, les adresses de courriel et les dossiers sont remplacés (un chemin ne garde que
  son nom de fichier), il devient une seule ligne et est coupé à `DETAIL_MAX` (200) caractères. `clean_fields` fait de même pour
  les champs de texte libre du propre journal de la conversation.
- **Un plantage nomme des lieux, pas des messages.** `crash` écrit `cli.py:71 main > box.py:412 make ; OSError` : des noms de fichiers,
  des numéros de ligne, des noms de fonctions et la classe de l'erreur, jamais le texte de l'erreur (il pourrait contenir un titre ou un nom). Une erreur de fichier que `cli.py` transforme en résultat `FILE_ERROR` ([[osyr-cli]]) est tout de même tracée comme un plantage, pour qu'on trouve une commande qui aurait dû la gérer (v0.72.0). Seule une erreur sur un fichier propre à la personne compte comme `FILE_ERROR` (`persons_file_error` dans `cli.py`) : un programme manquant, un fichier manquant d'OSYR lui-même (sous `/usr`, `/etc`, `/run` ou `~/.config/osyr`) ou une erreur sans fichier nommé reste `INTERNAL_ERROR`, une faute d'OSYR lui-même.

Rien ici ne doit coûter à un outil son travail : un journal qui ne peut pas être écrit est sauté (`record` attrape tout). Le
journal est déplacé vers `tools.log.old` au-delà de `LOG_MAX` (256 Kio). Quand root lance une commande (la mise à jour depuis la conversation, un
minuteur), rien n'est écrit : le dossier personnel de root n'est pas celui de la personne, et root ne doit pas écrire dans un dossier qui appartient à la personne.

:::why
La règle du propriétaire est que chaque outil laisse une trace, et que les erreurs sont montrées et jamais avalées. Sans la
trace, un rapport dirait « ça n'a pas marché » et rien d'autre. Avec elle, la personne qui lit le rapport voit quelle
commande a échoué, avec quel code, après combien de secondes, et dans quelle fonction si elle a planté, sans pouvoir voir
la moindre chose que la personne a tapée.
:::

## Les commandes système : `osyr sys` {#sys}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sys.py}} possède la commande `osyr sys` et construit ses sous-commandes dans `register` ; les
plus lourdes vivent dans les fichiers en dessous. (Une sous-commande de plus, `sys sudo`, appartient à [[guards]].)

| Commande | Fichier | Ce qu'elle fait |
| --- | --- | --- |
| `osyr sys status` | `sys.py` | ce qui demande l'attention de la personne : le mot de passe d'usine, et le navigateur quand il est ancien ou pas sûr |
| `osyr sys selftest` | `sys.py` | teste le matériel, une ligne chacun |
| `osyr sys thermal` | `thermal.py` | température du processeur, vitesse et bridage |
| `osyr sys power` | `power.py` | le profil automatique batterie / branché |
| `osyr sys power limit` | `powerlimit.py` | la limite de puissance soutenue du processeur, sur secteur |
| `osyr sys diagnose`, `osyr sys fix` | `slow.py` | pourquoi c'est lent, et les corrections |
| `osyr sys time` | `clock.py` | date, fuseau horaire et synchronisation de l'horloge |
| `osyr sys keyboard` | `keyswap.py` | les claviers ; échange les touches Alt et Windows de l'un d'eux |

### L'auto-test {#selftest}

`selftest` dans `sys.py` exécute la liste `TESTS` : `cpu`, `gpu`, `displays`, `backlight`, `battery`, `thermal`, `wifi`,
`bluetooth`, `sound`, `model` et `voice`. Chaque test est une petite fonction qui renvoie un état (`ok`, `warn` ou
`fail`) et une ligne de détail. Un test qui lève une erreur devient un `fail` avec la classe et le message de l'erreur, si bien qu'un test cassé
n'arrête jamais les autres. La commande réussit quand aucun test n'a échoué ; en cas d'échecs elle répond
`SELFTEST_FAILED` et son indice dit au lecteur d'envoyer un rapport (`REPORT`).

Le test `model` (`t_model`) demande au modèle local son état de santé, ce qui charge le modèle s'il est au repos.
Quand un fournisseur d'IA extérieur est choisi, il ne le fait pas : le modèle local n'est alors pas nécessaire, donc le
test ne fait que regarder (`local_up` dans `ai.py`) et répond `warn` avec « not checked », que le modèle soit chargé ou
non. Une fois, l'autotest d'un rapport a démarré le modèle de 5 Go sur un ordinateur qui utilisait un fournisseur
distant.

Le test du son, `t_sound`, est le plus intéressant. Il joue un son de 1000 Hz dans le haut-parleur pendant qu'il enregistre
avec le micro, puis cherche ce son dans l'enregistrement avec la méthode de Goertzel (`goertzel` : la part de l'énergie
du signal à une fréquence). Si cette part dépasse 0,05, le haut-parleur et le micro fonctionnent tous les deux. Si le
micro n'a enregistré que du silence, il le dit et nomme les causes probables. Le volume n'est monté que pendant le test
et remis comme il était. Un court bip est entendu exprès. Il enregistre depuis l'entrée par défaut exprès : il vérifie que la sortie par défaut atteint l'entrée par défaut, donc, contrairement à l'écoute d'OSYR, il ne passe pas par la règle unique du micro de `micpick.py` ([[voice#micpick]]).

### Température et bridage {#thermal}

Le modèle local occupe le processeur pendant des minutes, et un ordinateur mince chauffe alors et baisse sa propre vitesse
(*bridage*, en anglais *throttling*), si bien que les réponses deviennent lentes sans raison visible. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/thermal.py}} lit les
nombres dans `/sys` : la température (`cpu_temp`, du capteur propre du processeur, sinon la zone du boîtier, sinon la zone la plus chaude), combien de fois les compteurs d'Intel disent que le processeur a été bridé depuis le démarrage (`throttle_count`), et la vitesse
moyenne en part du maximum (`freq_percent`). À partir de `HOT = 90` degrés, il avertit. `osyr sys thermal`, la barre, l'
auto-test (`selftest_check`) et le diagnostic de l'ordinateur lent lisent tous ces mêmes fonctions.

### Le profil d'énergie {#power}

Sur batterie, un portable devrait économiser l'énergie ; branché, il devrait tourner à pleine vitesse. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/power.py}}
le fait tout seul : `apply` choisit le profil (`on_ac`) puis change trois choses, seulement si le profil
a vraiment changé :

- la préférence d'énergie du processeur (`set_epp` : `balance_power` sur batterie, `balance_performance` branché), quand le
  pilote en a une ;
- la luminosité de l'écran (`set_brightness`) : baissée à `BATTERY_BRIGHTNESS` si elle était plus haute, et rétablie quand le
  chargeur revient, sauf si la personne l'a changée entre-temps ;
- les fils du modèle (`set_llama`) : moins sur batterie. Le serveur du modèle ne peut pas changer ses fils pendant qu'il tourne, donc
  `restart_llama_when_idle` ne le redémarre que quand il ne répond pas, et réessaie sinon une minute plus tard.

Deux choses le lancent : {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power.service}} au démarrage, avant le modèle, et une règle udev,
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}}, chaque fois que la source d'alimentation change. Les réglages sont dans
{{file:board/osyr/rootfs-overlay/etc/osyr/power.conf}} (`ENABLED`, `BATTERY_BRIGHTNESS`, `BATTERY_LLAMA_THREADS`). L'unité est
confinée : elle ne peut écrire que dans `/run` et sysfs, et ne peut parler qu'à cette machine. Voir [[model-server]] pour le modèle.

**Branché ou non.** `on_ac` écarte d'abord les sources de portée `Device` (la batterie d'une souris ou d'un clavier
n'est pas celle de l'ordinateur). S'il ne reste aucune batterie, il répond « branché » (un ordinateur de bureau ou une
machine virtuelle). Une batterie dont l'état est `Discharging` signifie « sur batterie », quoi qu'il y ait d'autre en
ligne. Sinon, une source de type `Mains` en ligne compte, et une de type `USB` ne compte que lorsqu'elle dit négocier
la puissance (`[PD` dans son `usb_type`) ou que la batterie est en charge (`_charger_is_real`) : un téléphone ou un
concentrateur sur un port USB ordinaire apparaît aussi en ligne, et ce n'est pas un chargeur.

`osyr sys power` sans mot est `show` : il dit si l'ordinateur est branché, le niveau de la batterie, et,
pour une machine sans batterie, le dit clairement et donne un indice au modèle, parce qu'un petit modèle a un jour répondu
« le niveau n'est pas affiché » pour un portable dont la batterie était retirée.

### La limite de puissance du processeur {#power-limit}

Beaucoup de portables sont vendus avec une limite de puissance *soutenue* (Intel l'appelle PL1 : combien de watts le
processeur peut consommer longtemps) plus basse que ce que le processeur lui-même permet, si bien qu'une longue
réponse du modèle local va plus lentement qu'elle ne pourrait. Le firmware remet cette limite à chaque démarrage, donc
une valeur changée à la main est perdue. `osyr sys power limit`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/powerlimit.py}}) garde le choix de l'administrateur et l'applique
de nouveau tout seul.

- **Ce qui est écrit.** Seulement la contrainte à long terme (`constraint_0`, nommée `long_term`) des domaines de
  paquet du processeur dans `/sys/class/powercap` (`domains`), dans les deux interfaces d'Intel quand elles existent
  (`intel-rapl:N`, celle de msr, et `intel-rapl-mmio:N`). La limite à court terme n'est jamais touchée, ni rien
  d'autre. Un ordinateur sans powercap (une machine virtuelle, un processeur AMD) répond `POWER_LIMIT_UNSUPPORTED` et
  rien ne change.
- **Les bornes** (`bounds`). Le plancher est `FLOOR_W` (5 W ; moins est pris pour une faute de frappe). Le plafond est
  le double du plus élevé entre la valeur du firmware lui-même et le maximum que le processeur indique, plafonné à
  `HARD_MAX_W` (65 W). Le double, parce que le maximum indiqué n'est souvent que la puissance nominale, en dessous de ce
  que le processeur peut soutenir ; mais une faute de frappe comme 250 ne doit pas passer. Une valeur hors bornes
  répond `POWER_LIMIT_OUT_OF_RANGE`.
- **Seulement sur secteur.** Avec une limite choisie et le chargeur branché (`on_ac`), les watts choisis sont écrits.
  Sur batterie, ou après `osyr sys power limit default`, les valeurs qui étaient là juste avant la hausse d'OSYR sont
  réécrites. Sans limite choisie, ou quand OSYR n'a rien relevé pendant ce démarrage, rien n'est écrit du tout : un
  firmware qui baisse la limite de lui-même sur batterie est laissé tranquille.
- **La marque** est `/run/osyr/power-limit-state.json` : par domaine, la valeur lue avant la première hausse de ce
  démarrage (`before`) et la valeur écrite par OSYR (`wrote`). Une valeur n'est réécrite que là où le domaine garde
  exactement ce qu'OSYR a écrit ; si le firmware l'a changée depuis, OSYR n'écrit rien là et retire la marque. Un
  problème (un registre que le noyau refuse, une valeur modifiée à la main hors des bornes) est dit une fois par
  démarrage ; ses répétitions se terminent en silence avec succès.

**Qui la change.** Tout le monde peut regarder : `osyr sys power limit` sans mot (`show`) donne la limite actuelle et
celle du firmware, celle choisie, branché ou non, la plage permise, la température du paquet et le compteur de
bridages de `thermal.py`. La changer (`limit`, avec des watts entiers comme `25` ou `25W`, ou `default`) revient à un
administrateur : la commande appelle `osyr-settings-root power-limit` par `sudo` (la règle ne l'autorise qu'au groupe
`wheel` ; [[security-hardening#settings-root]]), et ce programme, en root, lance `osyr sys power limit-apply --set`, qui
vérifie les bornes, écrit `/etc/osyr/power-limit.conf` (une ligne, `LIMIT_WATTS=` ; `write_conf`) et l'applique
(`apply`). Une autre personne reçoit `ADMIN_ONLY`. L'indice de la réponse dit à l'assistant de demander d'abord à la
personne, comme pour tout changement.

**Quand elle est appliquée.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power-limit.service}} lance
`osyr sys power limit-apply` sans valeur, en root : au démarrage (elle est activée dans le preset et aussi voulue par
`osyr-power.service`, pour un système mis à jour par le code seul), et après une sortie de veille, car le firmware peut
alors remettre sa propre limite. Elle ne peut écrire que dans `/run` et sysfs, et n'a pas de réseau. La règle udev
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}} la démarre dans deux autres cas : quand un
domaine powercap apparaît (ses modules du noyau se chargent parfois après le démarrage), et quand la source
d'alimentation change. Pour le second, le petit script
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-power-limit-event}} compare le type, l'état en ligne et l'état de la
source avec les derniers qu'il a vus (gardés dans `/run/osyr/power-limit-seen/`), et ne démarre l'unité que si l'un a
changé, si bien que les événements périodiques de la batterie ne démarrent rien.

:::why
La protection thermique du processeur lui-même reste aux commandes : il ralentit toujours quand il est trop chaud,
quoi que dise la limite. OSYR n'écrit directement aucun registre du processeur et ne change aucune tension ; il écrit
une valeur par les fichiers powercap du noyau, seulement sur secteur, et remet exactement ce qu'il a trouvé.
:::

### Le clavier : les touches Alt et Windows {#keyboard}

Certains claviers envoient les touches Alt et Windows (Super) à l'envers, et les raccourcis d'OSYR utilisent Super.
`osyr sys keyboard` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/keyswap.py}}) liste les claviers que sway voit
(`sway_inputs` ; un clavier virtuel est écarté) par un nom court sans les mots qui ressemblent à des numéros de série
(`short_name`), et dit pour chacun si les touches sont échangées. `osyr sys keyboard swap-alt-win on|off [keyboard]` en
change un ; le nom peut être omis quand un seul clavier est connecté.

Le réglage est par clavier et par personne : une ligne `input "<identifier>" xkb_options altwin:swap_alt_win` dans le
fichier propre de la personne `~/.config/sway/config.d/11-osyr-keyboard-swap.conf`. sway lit ce dossier à l'ouverture
de session et applique de nouveau la ligne chaque fois que ce clavier est branché, donc rien d'autre n'a besoin de
tourner ; la commande envoie aussi la même ligne à sway tout de suite (`swaymsg`). Le clavier garde sa disposition et
sa répétition. Root n'est pas nécessaire : le fichier est celui de la personne. Le seul texte qui entre dans le fichier
est l'identifiant donné par sway, et seulement s'il correspond à `ID_OK` (lettres, chiffres et quelques signes) : le
nom d'un appareil est choisi par celui qui l'a fabriqué, et des guillemets ou un `;` dedans écriraient sinon une
commande sway (`KEYBOARD_ID_REFUSED`).

### Heure et fuseau horaire {#clock}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py}} montre la date, le fuseau et si l'horloge est réglée par Internet
(`show`), liste les fuseaux par pays ou par ville (`list_zones`) et règle un fuseau (`set_zone`). Le régler demande root, donc cela
passe par l'assistant `osyr-settings-root` avec une règle qui n'autorise que cette forme sans mot de passe. La vérité du
fuseau est le lien `/etc/localtime` (`link_zone`). Après un changement, il remet le minuteur des rappels (`arm` dans `remind.py`, [[everyday-tools#timed]]), car ce minuteur avait été réglé sur l'horloge de l'ancien fuseau.

### Réglages propres à certains portables {#hardware-files}

Quelques petits fichiers de l'image existent à cause de vrais portables :

- {{file:board/osyr/rootfs-overlay/etc/modprobe.d/rtl8723be.conf}} éteint l'économie d'énergie de la puce wifi Realtek RTL8723BE (courante dans les
  portables HP de 2014-2017) : réveiller sa radio bloquait un processeur pendant des minutes et gelait la machine, et l'économie d'énergie propre à la liaison lui faisait lâcher
  le point d'accès. Son commentaire dit où cela a été mesuré.
- {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-resumed}} s'exécute après chaque reprise et écrit la durée de fonctionnement dans
  `/run/osyr/resumed`. L'assistant la lit (`since_resume` dans `warmup.py`) : juste après le réveil il attend un peu pour
  un modèle distant que le réseau ne peut pas encore atteindre, au lieu de se rabattre tout de suite, et il ne croit pas une vitesse
  mesurée juste après le réveil.
- {{dir:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/}} contient un complément qui fait que `sleep.target` tire l'unité qui
  verrouille l'écran avant la mise en veille. Le verrouillage lui-même est expliqué dans [[login-and-session]].

## « Pourquoi mon ordinateur est-il lent ? » {#slow}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} est le plus long fichier de cette pièce, et il existe parce que la plainte la plus courante sur un vieil ordinateur est « il est lent ». `osyr sys diagnose` regarde, en quelques secondes et sans rien
changer, ce qui la cause d'habitude, et classe les causes.

**Regarder.** `gather` rassemble les faits, chaque partie à part, si bien qu'une qui échoue est notée (une ligne `step_fail` dans
la trace, et une liste `skipped` dans la réponse) et le reste continue : les processus et la charge du processeur (`processes`,
`sample`), la mémoire et le swap (`memory`), l'espace disque libre et les attentes (`disks`), la température et les ventilateurs (`thermal`, `fans`),
le profil d'énergie, les services en échec ou qui redémarrent en boucle (`services`), les erreurs de la dernière heure dans le journal (`journal`),
les fils et la mémoire propres du modèle (`model`), et les tâches de fond (`background`). Les outils standard (`ps`,
`systemctl`, `journalctl`, `df`) et `/proc` et `/sys` sont les sources, si bien que les tests peuvent remplacer un ordinateur entier
par un faux.

**Juger.** `analyse` transforme les faits en **causes**, chacune avec un score, des preuves en mots simples, et des
corrections proposées. Exemples d'identifiants de cause : `runaway-program`, `memory-full`, `disk-full`, `too-hot`, `model-threads`,
`power-saver-on`, `on-battery`, `service-loop`, `browser-tabs`, `background-jobs`, `log-errors`. Les cinq meilleures
sortent, la plus probable d'abord. Ce que seule une personne peut faire (nettoyer les aérations, ajouter de la mémoire, changer une batterie) est un **conseil**, jamais
une action.

**Corriger.** `osyr sys fix` fait une correction à la fois :

| `osyr sys fix ...` | Ce qu'elle fait |
| --- | --- |
| `close PID [--force]` | ferme un programme de la personne (`f_close`) |
| `stop-service NAME --user` | arrête un service propre à la personne |
| `clear-cache` | vide le dossier de cache de la personne |
| `power-saver on\|off` | le profil d'économie d'énergie |
| `model-threads N\|default` | moins de fils pour le modèle local |
| `pause-background` | met en pause la vérification quotidienne des mises à jour (jusqu'à 24 heures) et la synchronisation |
| `undo` | reprend la dernière correction qui peut être reprise |

Chaque correction demande d'abord à la personne : elle répond `CONFIRM_REQUIRED` avec la question dans la langue de la personne (`ask`),
et la conversation l'affiche. Le jeton qui la confirme est fabriqué par `token` et passé avec `--confirm`, une option cachée de
l'aide qui, comme le dit son commentaire, porte le oui de la conversation, jamais celui du modèle. Ce qui a été fait est enregistré dans `~/.local/state/osyr/fixes.json` pour que `undo`
puisse l'annuler (`save_fix`, `f_undo`).

:::why
L'assistant ne doit pas pouvoir abîmer l'ordinateur pendant qu'il essaie d'aider. Certaines choses ne sont donc **jamais** fermées ni
arrêtées, quoi qu'on demande : les fils du noyau, les processus du système et des autres personnes, le bureau, le
terminal, les shells, le son, le réseau, la conversation et chaque programme d'OSYR (OSYR Browser n'en fait pas partie : la personne peut le fermer comme n'importe quel navigateur), et le serveur du modèle (ses fils sont
baissés à la place). Les listes sont `NEVER_CLOSE`, `NEVER_CLOSE_PREFIX` et `NEVER_STOP` dans `slow.py`. Le texte lu dans
les journaux et dans la liste des processus est marqué comme donnée, pas comme instruction (`NOTE`), parce qu'un programme hostile pourrait se
nommer avec une phrase visant le modèle.
:::

## Le test du matériel : `osyr-hwtest` {#hwtest}

L'auto-test ne peut pas tout vérifier : si un bip a été entendu, si une clé USB se monte, si l'écran de
verrouillage fonctionne. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-hwtest}} est un test guidé pour une vraie machine. Il fait tout seul tout ce qu'il peut et
ne demande à la personne que ce qui a besoin d'yeux ou d'oreilles. La liste est `TESTS` : `boot`, `boot-time`, `services`, `storage`,
`memory`, `selftest` (il exécute les tests de `sys.py`), `model`, `vision`, `clipboard`, `bluetooth`, `network`, `web`,
`battery`, `usb`, `lock` et `dictation` ; un rappel est vérifié aussi.

Le test `web` utilise OSYR Browser comme la personne le fait, avec `osyr browser open`, `read` et `tabs` depuis son propre terminal, sans avoir besoin d'un oui de la conversation. Le navigateur ne donne ses pages qu'à une personne devant un terminal : lancé depuis la conversation ou une tâche programmée, le test échoue et le dit (`NEEDS_GRANT`). Il ouvre et lit la page web d'OSYR (ou `OSYR_HWTEST_URL`), vérifie que la fenêtre du navigateur est unique, sur l'espace de travail 2 (`web-window`), puis, avec de petites pages servies par l'ordinateur lui-même, que les cookies survivent à la fermeture du navigateur (`web-cookie`), qu'une page qui va vers un autre site, revient et y retourne montre toujours chaque page (`web-cross-site`), ainsi que la vidéo et le son. Il ne ferme que les onglets qu'il a ouverts, reconnus à leur adresse, et laisse ceux de la personne. Un navigateur déjà ouvert n'est fermé (pour le test des cookies) qu'après avoir demandé, puis rouvert ; sans ce oui, le test est sauté. Un navigateur que le test a lancé est fermé proprement à la fin.

Chaque test appelle `record` avec `ok`, `warn`, `fail` ou `skip`. Une question est posée par `ask`, qui renvoie « personne
là » avec `--auto` ou quand il n'y a pas de terminal, et alors le test est sauté, jamais échoué. Depuis la v0.76.0, seules les touches pressées après une question y répondent, et là où
Entrée voudrait dire oui, des touches qui ne s'arrêtent pas comptent pour non. À la fin, le
résultat va dans `~/.local/state/osyr/hwtest/` sous la forme `last.json`, `last.txt` et une copie datée, et le programme propose de
l'envoyer par `osyr-diag --no-screenshots --quick`.

| Option | Sens |
| --- | --- |
| `--auto` | aucune question : les tests qui ont besoin d'une personne sont sautés |
| `--no-send` | ne pas proposer d'envoyer le résultat |
| `--only a,b` | seulement ces tests (`--list` les montre) |

Un test montre comment il traite les machines lentes. Le test du navigateur ouvre chaque page par `open_page`. L'`open` de la personne ne fait que remettre l'adresse au navigateur, donc `read_until` lit la page jusqu'à ce qu'elle soit arrivée, pendant `READY_WAIT` (150 secondes) au plus ; le premier lancement du navigateur après le démarrage peut être lent. Seules les réponses d'une page encore en route sont attendues (`COMING`, comme `PAGE_NOT_READY` ou `BROWSER_NOT_OPEN`) ; tout autre refus est définitif, de même qu'une adresse qui n'a pas pu être donnée au navigateur déjà lancé (`ADDRESS_NOT_DELIVERED`). Une page ne compte que si ses mots sont là et si son adresse est celle qui a été ouverte (`there` : le même hôte et un chemin qui commence pareil), la page affichée avant ne peut donc pas passer pour elle. Un échec de `web-open` note aussi l'indication de la réponse, le seul endroit où certaines erreurs donnent leur raison.

Les contrôles médias du navigateur (`web-video`, `web-audio`) n'attendent pas un temps fixe : celui de la vidéo lit la page de test toutes les 2 secondes jusqu'à ce que la vidéo ait 1 seconde (au plus `MEDIA_WAIT` = 30 secondes), et celui du son demande à la personne de cliquer sur « Play sound » dans la page (le navigateur ne lance le son qu'après un vrai clic), attend ce clic au plus `CLICK_WAIT` = 90 secondes puis le son au plus `SOUND_WAIT` = 20 secondes (« AUDIO blocked » échoue aussitôt ; sans clic, ou avec `--auto`, c'est `skip`), car une machine lente met des secondes à démarrer le système média du navigateur. Chaque détail du rapport tient sur une seule ligne.

## Le rapport de problème : `osyr-diag` {#diag}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-diag}} est un script shell, exprès : il doit marcher depuis la console texte même si le
bureau n'a pas démarré. Il collecte dans un dossier temporaire privé (`umask 077`) et emballe un `.tar.gz`.

**Ce qu'il collecte.** Les données du système et de l'image (`system.txt`, `build-info.txt`, le journal de mise à jour), le matériel (`cpu.txt`,
`memory.txt`, `pci.txt`, `usb.txt`, `dmi.txt`), qui occupe la mémoire (`memory-by-program.txt`, de
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py}} : seulement des noms de programme, jamais une ligne de commande, avec le nombre, la RAM et le swap), l'énergie et la température, le graphisme, le son (y compris le codec et
les tests d'annulation d'écho), les fichiers de voix et leurs tailles, le journal systemd et les unités en échec, l'état du serveur du modèle et une
courte mesure de vitesse, le réseau, la version du navigateur, s'il est ancien et ce que l'image note de sa construction
(`other-browser.txt`, et le journal du lanceur, avec des codes seulement, [[the-box#other-browser]]), le résultat de `osyr sys selftest` et le dernier `osyr-hwtest`. Chaque commande s'exécute
par `run`, qui la limite à `RUN_TIMEOUT` secondes (20 par défaut) pour que rien ne puisse bloquer la collecte.

**Mémoire.** `oom.txt` dit quels programmes ont été terminés parce que la mémoire manquait, à ce démarrage et au précédent, par nom et par taille, et la place qu'occupent maintenant les programmes de la session ([[login-and-session#memory]]).

**Ce qu'il ne collecte jamais.** Il ne prend pas les clés des fournisseurs d'IA, les mots de passe wifi (`/var/lib/iwd` est laissé tranquille), le texte
des rappels (seulement combien il y en a), ni `shell.log` (chaque commande que l'assistant a lancée). Les journaux du
dossier d'état de la personne sont envoyés **par nom** : la liste `SENT_LOGS` (elle contient `sway.log` et, depuis la v0.73.0, `sway.log.tail`, les dernières lignes d'une longue session qu'`osyr-logcap` garde quand `sway.log` est plein ; [[login-and-session#logcap]]), et une seconde liste, `NEVER_SENT_LOGS`, des journaux qui restent. Parmi eux, `browser-host.log` (le relais de messages du navigateur) et `camera.log` (chaque usage de la caméra de la boîte, avec les noms des programmes de la personne ; dans la v0.72.0, aussi `microphone.log`, la même chose pour le microphone), et leurs `.old`. Un
nouveau journal n'est pas envoyé tant que quelqu'un n'a pas décidé qu'il devait l'être ; le test `tests/diag_cases.py` échoue si l'arbre peut
écrire un journal qui n'est dans aucune des deux listes. Les applications Falken ([[falken-apps]]) ne sont décrites que par leur fonctionnement :
`osyr-diag-apps` lance chacune à part et rapporte des nombres et des réponses oui/non, jamais une note, un courriel ou un titre. Les journaux de la liaison et des téléchargements du navigateur ne sont pas copiés non plus : le rapport reçoit le nombre de fois où chaque événement et motif de la liaison s'est produit en 14 jours (`apps/browser-link.txt`) et, pour les téléchargements, des lignes reconstruites à partir de champs vérifiés seulement, jamais une adresse ni le nom d'un fichier (`apps/browser-downloads.txt`).

**Ce qu'il demande.** Avec un terminal, il demande d'abord ce qui s'est passé ; le texte va dans `description.txt`, la première chose que
voit un lecteur. Puis, chacune facultative et éteinte par défaut : des images des bureaux, lesquelles des
trois dernières captures d'écran inclure (4 Mo chacune au maximum et 12 Mo ensemble), et les cinq dernières conversations des
sept derniers jours (`SEND_CHATS`, jusqu'à 2 Mo). Enfin il **liste chaque fichier avec sa taille et demande « Send this
report? »** (Envoyer ce rapport ?). À chacune de ces questions, seul ce qui est tapé après elle répond : ce qui a été tapé ou collé avant est retiré. Sans terminal, il n'envoie rien du tout, sauf si `--yes` a été donné par un programme que la personne a lancé
en sachant qu'il envoie un rapport.

**Les bureaux, un par un.** La panne est souvent sur un autre bureau que celui qu'on voit. Quand le terminal est une fenêtre de sway, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagdesks.py}} va à chaque espace de travail qui a des fenêtres, pour que la personne voie ce qui serait capturé, demande oui ou non pour celui-là (aussi avec `--shot-now`), ne prend la capture qu'avec un oui et, à la fin, revient à l'espace de travail et à la fenêtre que la personne avait ; le terminal du rapport s'écarte dans le scratchpad pendant la capture. Un bureau avec une fenêtre du coffre ou d'un secret (sa demande de clé aussi), la vidéo d'un appel ou un écran verrouillé n'est même pas montré ; un mot de passe rempli dans une page ne refuse pas (cette règle ne vaut que pour la capture de l'assistant) : la personne voit le bureau, reçoit un rappel de le vérifier s'il y a eu un remplissage, et décide. Sans sway, sans terminal ou quand le terminal n'est pas une fenêtre de sway, il demande une seule fois pour l'écran en vue, comme avant.

| Option | Sens |
| --- | --- |
| `--local` | collecter seulement ; le fichier reste dans `/tmp` |
| `--yes` | envoyer sans demander |
| `--quick` | pas d'auto-test ni de test de vitesse du modèle (`osyr-hwtest` les a déjà faits) |
| `--message TEXT` | la description, sans demander |
| `--chats` / `--no-chats` | inclure ou non les conversations |
| `--screenshots` / `--no-screenshots` / `--shot-now` | captures d'écran sans demander |

**Où cela va.** {{file:board/osyr/rootfs-overlay/etc/osyr/diag.conf}} donne l'adresse (`URL`) et la valeur par défaut pour les conversations
(`SEND_CHATS=ask`) ; chaque personne peut remplacer la seconde dans `~/.config/osyr/diag.conf`. Le jeton d'envoi est un fichier
à part, `/etc/osyr/diag.token`, lisible seulement par root et le groupe `osyr-people`, si bien que toute personne peut envoyer un rapport mais que
d'autres programmes ne le peuvent pas. Le jeton va à `curl` dans un fichier d'en-têtes, jamais sur la ligne de commande, où `ps` le
montrerait. Après l'envoi, le résultat est écrit dans la trace (`report ok` ou `report fail CURL_n`), et le paquet est
supprimé ; il ne reste dans `/tmp` qu'avec `--local`, sans envoi configuré, ou après un envoi raté, pour que la personne
puisse le copier à la main.

## Le récepteur {#receiver}

L'autre bout est {{file:scripts/diag-server.py}}, un petit serveur Python (bibliothèque standard seulement) qui tourne sur le
propre serveur du projet derrière Apache, à `https://ccmai.org/osyr-diag/upload`. Il ne fait pas partie de l'image. Ses règles,
tirées du code :

- le jeton `Authorization: Bearer` doit correspondre (`hmac.compare_digest`), sinon `403` ;
- un envoi fait au plus `MAX_UPLOAD` (64 Mo) ; tous les rapports ensemble au plus `MAX_TOTAL` (2 Go), sinon `507` ;
- un visiteur peut envoyer une fois par `MIN_INTERVAL` (10 s) et 24 fois par jour (`limited` ; un visiteur IPv6 compte comme
  tout son /64, `bucket`) ;
- le fichier est écrit en `.part` et renommé seulement quand il est complet (`save_upload`), et nommé d'après la date, le nom
  d'hôte (nettoyé) et un suffixe aléatoire ;
- les rapports plus vieux que `KEEP_DAYS` (30) sont supprimés chaque heure (`expire_reports`).

Le même serveur fait aussi l'appairage des fournisseurs d'IA (`osyr ai pair`) ; ce n'est pas du diagnostic et ce n'est pas expliqué
ici, sauf que ses petites requêtes JSON (`read_json`) doivent être en UTF-8 strict et ne pas s'imbriquer plus profondément que Python ne peut l'analyser ; sinon, ce sont des requêtes invalides. L'unité de service {{file:scripts/osyr-diag-receiver.service}} le lance sous son propre compte, `osyr-diag`, sans
vue sur `/home`, avec le seul réseau de bouclage, sans capacités, et une limite de mémoire de 256 Mo ; son en-tête liste les
étapes d'installation.

## Ce qui est protégé et ce qui ne l'est pas {#limits}

- Le **rapport est la décision de la personne** : rien n'est envoyé sans la réponse à « Send this report? » ou `--yes`.
- La trace et les journaux choisis sont nettoyés, mais le nettoyage repose sur des motifs ; le texte libre qu'une personne a tapé dans
  les mots propres d'une commande ne serait pas dans la trace, puisque seuls les mots de la commande sont gardés, pas ses arguments.
- Les conversations et les captures d'écran peuvent montrer des choses privées ; elles sont facultatives, éteintes par défaut, et la question le dit.
- Le récepteur garde les rapports 30 jours et quiconque a le jeton peut en envoyer un : c'est un canal d'assistance, pas une archive
  sûre.

## Où regarder ensuite

- Comment chaque commande est construite et répond : [[osyr-cli]].
- Les contrôles du durcissement propre au système, `osyr security status` : [[security-hardening]].
- Les tests de cette pièce (`tests/diag_cases.py`, `tests/trace_cases.py`, et les cas de `slow`, `power`,
  `thermal`) : [[tests-and-bench]].
