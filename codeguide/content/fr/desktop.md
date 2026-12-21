---
id: desktop
title: Le bureau : sway, la barre, l'apparence et l'accessibilité
short: Bureau et apparence
summary: La session graphique après la connexion : sway et sa configuration, la barre du haut, les thèmes et les couleurs d'accent, les notifications, l'historique du presse-papiers, les écrans, l'inactivité et l'accessibilité.
commit: b68ce475
---

## Pourquoi cette pièce existe {#why}

Après la connexion ([[login-and-session]]), la personne a besoin d'un écran sur lequel travailler : des fenêtres, une barre avec l'heure et la batterie, des notifications, un presse-papiers, un moyen de changer la taille de l'écran ou de le verrouiller, et, pour les personnes qui ne peuvent pas lire un écran ou le voir bien, des moyens de le faire parler ou de l'agrandir. OSYR construit tout cela à partir de petits programmes [[glossary#wayland|Wayland]] standard, et les assemble avec quelques programmes d'OSYR. Deux règles guident cet assemblage :

- **Du texte fixe seulement.** Quand une commande change l'apparence, le clavier ou le zoom, elle écrit un fichier de configuration à partir de tables internes au code. Rien de ce que la personne (ou l'assistant) tape n'est copié dans un fichier que lisent [[glossary#sway|sway]] ou [[glossary#foot|foot]].
- **Le fichier du système l'emporte.** Chaque programme est lancé avec le propre fichier de réglages du système (par exemple `osyr-term` lance foot avec `/etc/xdg/foot/foot.ini`), si bien qu'un fichier laissé dans le dossier personnel ne peut pas le remplacer en entier.

Les mots employés ici : **Wayland** est le protocole entre les programmes et l'écran ; **sway** est un *[[glossary#compositor|compositeur]]* Wayland (le programme qui place les fenêtres et dessine l'écran) et le bureau d'OSYR ; **foot** est le terminal ; **mako** affiche les notifications ; **swayidle** exécute des commandes après que l'ordinateur est resté inactif. L'écran de verrouillage lui-même est dans [[login-and-session]].

## La carte de cette pièce {#map}

| Travail | Programme | Part d'OSYR |
| --- | --- | --- |
| fenêtres, touches, espaces de travail | sway | {{file:board/osyr/rootfs-overlay/etc/sway/config}} |
| la barre | la barre de sway | `osyr-status` |
| l'apparence | sway, foot, mako, swaylock | `theme.py`, `osyr ui theme`, `osyr ui accent` |
| l'écran d'accueil du chat | le terminal | `welcome.py`, `osyr ui welcome` |
| notifications | mako | `notify.py` |
| historique du presse-papiers | wl-clipboard | `clipboard.py` |
| écrans | sorties de sway, wl-mirror | `display.py`, `screenlayout.py` |
| inactivité, verrouillage, veille | swayidle, swaylock | `idle.py`, `osyr-idle` |
| enregistrement d'écran | wf-recorder | `screen.py` |
| accessibilité | sway, foot, mako | `a11y.py` |

:::map
:::

## sway et sa configuration {#sway}

{{file:board/osyr/rootfs-overlay/etc/sway/config}} est le fichier principal de sway, dans la syntaxe du gestionnaire de fenêtres i3. Il fixe la touche Super comme modificateur (`$mod`, Mod4), le terminal (`$term` est `osyr-term`), le clavier (`xkb_layout es` et la répétition des touches), le pavé tactile, et Xwayland (une aide qui permet d'exécuter les vieux programmes réservés à X11 ; elle ne démarre que lorsqu'un programme la demande). Puis il inclut l'apparence, lie les touches et démarre les aides de la session :

- **Touches.** Super+Entrée ouvre un terminal ; Super+C l'assistant ; Super+D un lanceur (`osyr-menu`) ; Super+O le navigateur (Super+T un nouvel onglet) ; Super+Maj+B l'autre navigateur ([[the-box#other-browser]]) ; Super+V l'historique du presse-papiers ; Super+F1 l'aide ; Impr. écran une capture d'écran ; Super+Espace (maintenu) parle à l'assistant ; Super+Gauche et Super+Droite changent d'onglet du navigateur (et déplacent le focus sur toute autre fenêtre), Super+Maj+O montre ou cache la ligne d'adresse de la barre d'onglets et Super+Maj+P épingle l'onglet affiché ([[falken-apps#tabbar]]) ; Super+Ctrl+L verrouille l'écran ; Super+Maj+E déconnecte (`osyr-logout`, qui demande d'abord et liste les fenêtres ouvertes, [[login-and-session#logout]]) ; les touches de volume et de luminosité appellent `osyr audio` et `osyr ui`. Les touches marquées `--locked` fonctionnent aussi sur l'écran verrouillé : luminosité, volume et muet, répondre à un appel ou raccrocher, arrêter un enregistrement d'écran ou de réunion, et lire l'écran à voix haute (ce qui, là, dit seulement que l'écran est verrouillé).
- **Règles pour les fenêtres.** Les fenêtres du navigateur vont dans l'espace de travail 2 en onglets ; les fenêtres des applications Falken (des fenêtres foot nommées `falken-view`) s'ouvrent sans prendre le clavier, pour que la personne puisse continuer à parler ([[falken-apps]]) ; la fenêtre du coffre de mots de passe et la fenêtre de question de la réunion flottent au-dessus de tous les espaces de travail.
- **Démarrage** (lignes `exec`) : `osyr clipboard watch`, `osyr screen layout watch` (ci-dessous, Les écrans), `osyr a11y apply` (`exec_always` : à chaque démarrage et rechargement), `osyr-idle`, `mako`, la restauration des rappels et des routines, le niveau du micro, l'avis d'une mise à jour non conservée, et enfin la fenêtre de console, `osyr-console`, dans un terminal intitulé « OSYR ».
- **Fichiers supplémentaires.** La configuration se termine en incluant `/etc/sway/config.d/*` (ceux du système : seulement {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}}) et `~/.config/sway/config.d/*` (ceux de la personne, et les fichiers que les commandes d'OSYR y écrivent : `10-osyr-keyboard.conf`, `30-osyr-theme.conf`, `40-osyr-a11y.conf`, `50-osyr-displays.conf`). Les fichiers sont lus dans cet ordre, donc un fichier plus tardif remplace un plus ancien : le contraste élevé (40) l'emporte toujours sur l'apparence (30).

`osyr-session` démarre sway ([[login-and-session]]). Les paquets viennent du propre sway de [[glossary#buildroot|Buildroot]], de [[glossary#cage|cage]], de foot et de wlroots (voir `configs/osyr_x86_64_defconfig`) et des petits paquets d'OSYR dans `package/` (ci-dessous).

## La barre : osyr-status {#bar}

sway lance une barre d'état. Dans `/etc/osyr/theme/sway.conf`, le `status_command` de la barre est {{file:board/osyr/rootfs-overlay/usr/bin/osyr-status}}, un seul processus Python de longue durée qui affiche une ligne toutes les 5 secondes (ou tout de suite quand il reçoit le signal SIGUSR1, qu'envoient les commandes vocales et clavier). Dans les apparences sombre et claire, il parle le protocole JSON de swaybar, avec des couleurs et des blocs ; dans l'apparence classique, il affiche l'ancien état simple sur une ligne. Il montre, quand c'est pertinent : la caméra et le micro en cours d'usage, l'assistant (prêt, en démarrage ou arrêté pour le modèle local ; le fournisseur et son modèle pour un distant), le remplissage du contexte du chat, le réseau, le volume, la batterie, la température, la mémoire libre et l'heure. Le réseau utilise `osyr.net`, les mêmes fonctions que `osyr net status` (`net.connection()` : `ip` et les objets d'iwd par D-Bus, 15 s chacun ; une nouvelle raison de ne pas pouvoir le dire va une fois au journal de la barre). Les mots viennent dans la langue du système (`theme.bar_words`). Un assistant distant est nommé par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#remote_label}} (« VPS QWEN4 35B » : le fournisseur et un nom court du modèle, `short_model()`), que l'écran d'accueil du chat utilise aussi : les deux le nomment de la même façon.

## L'apparence : thèmes et accent {#look}

Quatre apparences existent : `dark` (par défaut), `light`, `contrast` (contraste élevé) et `classic` (l'ancien phosphore vert, barre en bas). Il y a huit couleurs d'accent (`blue`, `green`, `teal`, `orange`, `pink`, `purple`, `amber`, `phosphor`). Le choix de la personne vit dans `~/.config/osyr/theme.conf` (`THEME=`, `ACCENT=`), écrit par `osyr ui theme` et `osyr ui accent` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#theme_cmd}} et {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#accent_cmd}}); l'installateur l'écrit aussi, à partir de celui de la clé, pour la première personne du disque ([[install-and-first-start#carry]]). `contrast` n'est pas stocké dans `theme.conf` : c'est le commutateur d'accessibilité (`osyr a11y contrast`) posé sur l'une des autres apparences, et `theme.effective()` les combine.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py}} contient les tables : `PALETTES` (les couleurs du sombre et du clair), `ACCENTS` (une couleur pour le sombre et une pour le clair), `ANSI` (les 16 couleurs des terminaux), les polices (`UI_FONT` Inter, `TERM_FONT` JetBrains Mono, `MONO_FONT` DejaVu Sans Mono) et les valeurs classiques. À partir d'elles, une fonction, `sway_text`, produit le texte de la section d'apparence de sway ; le texte de l'apparence par défaut est le fichier {{file:board/osyr/rootfs-overlay/etc/osyr/theme/sway.conf}}, entre des marques « generated », et un test vérifie que le fichier est égal à ce qu'écrit la fonction. Quand l'apparence change, `apply_session` :

1. écrit `~/.config/sway/config.d/30-osyr-theme.conf` (`write_sway`, par `atomic_write` : un fichier temporaire puis un renommage, si bien qu'un fichier à moitié écrit n'existe jamais ; `changing()` prend un verrou pour que deux changements simultanés subsistent tous deux) ;
2. réécrit le fichier d'accessibilité, dont la police de la barre suit l'apparence ;
3. recharge sway (barre comprise) quand un fichier a changé, et met à jour les espaces et les bordures des fenêtres déjà ouvertes ;
4. sauf si le contraste élevé est actif, recolore les terminaux ouverts avec les séquences d'échappement de couleur standard (OSC 4, 10, 11, 12) écrites dans leurs propres terminaux (`recolour_terminals`) ;
5. dit à [[glossary#mako|mako]] quel mode utiliser (`makoctl mode`, `mako_mode`).

Les nouveaux terminaux reçoivent leurs couleurs de `osyr-term`, qui donne à foot la palette sous forme d'options `-o`. L'écran de verrouillage lit le même fichier ([[login-and-session]]). Après chaque changement, `login.sync_later` copie l'apparence dans le miroir de l'écran de connexion ([[login-and-session#login-py]]). En dehors d'une session graphique, le changement est enregistré et la commande dit « (from the next login) » (à partir de la prochaine connexion).

### Les polices {#fonts}

Inter (l'interface) et JetBrains Mono (les terminaux) sont des fichiers de police variable uniques récupérés par des paquets Buildroot ({{file:package/inter-font/inter-font.mk}}, {{file:package/jetbrains-mono-font/jetbrains-mono-font.mk}}) ; Noto Color Emoji vient de {{file:package/noto-emoji/noto-emoji.mk}}. {{file:board/osyr/rootfs-overlay/etc/fonts/local.conf}} dit à fontconfig que le nom « Inter » veut dire « Inter Variable », et que DejaVu Sans Mono puis la police d'émojis en couleur sont les polices de repli pour les caractères qui manquent à une police. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fontcache.py#refresh}} lance `fc-cache` une fois après chaque nouvelle image (à la connexion, depuis `osyr-skel-sync`), parce que les nouvelles polices d'une image mise à jour étaient restées invisibles derrière un cache périmé.

## L'écran d'accueil du chat {#welcome}

Ce que le chat montre à son ouverture se choisit comme l'apparence : `osyr ui welcome summary|greeting|brand`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#welcome_cmd}}), enregistré pour chaque personne dans
`~/.config/osyr/welcome.conf` (`WELCOME=`) et lu strictement : toute autre valeur donne `summary`, celui par défaut. `summary` salue
la personne selon l'heure et montre toujours trois cartes, aussi sur un ordinateur neuf et vide : AUJOURD'HUI (les prochains rendez-vous de l'agenda, ou « Rien aujourd'hui ni demain » et un exemple de demande), COURRIER (les nouveaux courriers de la copie locale, ou « Rien de nouveau » et quand elle a été relevée pour la dernière fois, ou « Pas encore relevé » ; sans compte, « Pas encore de compte mail » et `/mail account`) et CET ORDINATEUR (l'assistant qui répond, le réseau, la batterie s'il y en a une, la version ou une mise à jour en attente) ; `greeting` montre quatre exemples de demandes ; `brand` montre OSYR en grandes lettres et
seulement les affirmations vraies sur cet ordinateur (un dossier personnel chiffré, aucun compte en ligne nécessaire). Le chat le dessine avec
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#screen}}.
- **Des affirmations sur la vie privée seulement quand elles sont vraies.** « Tes conversations restent sur cet ordinateur » et « Modèle local » ne s'affichent que quand `strictly_local()` du chat le dit : le modèle local est l'assistant choisi, aucun deuxième fournisseur n'est configuré, et le chat n'est pas sur le modèle local seulement parce que celui de l'extérieur a échoué. Sinon, la ligne de pied nomme seulement qui répond.

- **Seulement des données locales, en une demi-seconde.** `Gather` lit chaque carte dans son propre fil dès le démarrage du chat,
  à partir de fichiers déjà présents sur l'ordinateur (le fichier de l'agenda via le lecteur de l'application Agenda, le dossier du courrier et
  l'index de Courrier, `power.battery()`, la réponse enregistrée de la vérification des mises à jour) et, dans un fil à lui, `net.connection()` : deux programmes locaux (`ip`, et busctl qui interroge iwd) avec 1 s chacun (`NET_TIMEOUT`), jamais une requête vers l'extérieur ; ce qu'il ne peut pas dire ne donne aucune ligne, jamais « Hors ligne ». Ce qui n'est pas prêt 0,5 s plus tard est laissé de côté ; une
  carte qui échoue est laissée de côté et notée dans le journal du chat (`welcome_card`), de même que la raison pour laquelle une partie n'a pas pu être dite (`partial`).
- **Un seul nom pour l'assistant.** La carte et le pied le nomment avec {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#assistant_label}} : un fournisseur distant comme la barre le nomme. La barre ne nomme pas le modèle local ; la carte le nomme par le nom court du fichier que donne `llama.conf` (lu, jamais demandé au serveur) et le pied dit « Assistant sur cet ordinateur ».
- **Une seule règle pour le point de l'assistant.** La barre et le pied sous l'invite dessinent le même point, calculé par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#dot_tone}} : vert quand {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#local_only}} dit que rien n'est prévu pour envoyer une conversation à l'extérieur (le modèle local est l'assistant choisi et il n'y a pas de second fournisseur) ; orange pour un fournisseur externe, pour un second fournisseur externe (la barre dit « Assistant prêt (+ serveur) », le pied « Assistant sur cet ordinateur + serveur ») et, dans la barre, pendant que le modèle local démarre ; rouge quand l'assistant ne répond pas. Le pied ne fait aucun appel réseau : avec un fournisseur externe il est donc orange (seule la barre passe au rouge quand il cesse de répondre), et il est rouge quand le chat est revenu au modèle local. En contraste élevé le point est toujours jaune et les mots le disent. `strictly_local()` est `local_only()` plus « pas sur un repli ».
- **Redessiné au redimensionnement.** L'écran de démarrage est redessiné quand la fenêtre change de taille au premier prompt vide (`REDRAW` dans `osyr-chat`), et les cartes sont relues, si bien qu'un compte de messagerie enregistré entre-temps apparaît. Si autre chose a été écrit à l'écran au début (un avis, les nouvelles), il n'est pas redessiné, ce qui le ferait perdre. La fenêtre du compte de messagerie que le chat ouvre (`held_command`) dit « Appuie sur Entrée pour fermer cette fenêtre » et se ferme sur Entrée, dans la langue du système.
- **Calme, et jamais vide.** Au plus trois lignes sous chaque étiquette (`LINES`). Une ligne de carte est une `Line` : trop longue pour son cadre, elle dit la même chose en moins de colonnes (`short` : « Libre aujourd'hui », « Batt 64 % ») ; une indication en grisé occupe les rangées libres (`fit()`). Jamais coupés : la batterie (un long nom de wifi cède, `fit_one()`), `/update` et `/mail account` ; sous 70 colonnes, `one_line()` coupe d'abord les autres parties, puis laisse de côté la batterie plutôt qu'un avis de mise à jour. « Je te le lis ? » n'est proposé que si une carte a quelque chose à lire (des rendez-vous, du courrier nouveau).
- **Du texte, pas des images.** Les cadres sont des lignes Unicode mesurées en cellules du terminal (`width()` : un accent occupe une cellule, un caractère chinois, japonais ou coréen
  deux), donc les bords restent droits avec n'importe quel nom. Sous 70 colonnes, les cartes deviennent de simples lignes. `Style` prend les
  couleurs de l'apparence : l'accent en sombre et en clair, seulement le gras et les couleurs du terminal en contraste élevé et en
  classique, rien sans terminal en couleur.
- **Sept langues** dans `TEXTS`. L'apparence classique tape toujours d'abord son ancienne bannière et une réplique de film.

## Terminal, lanceur et petits programmes {#small}

| Programme | Ce qu'il fait |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/bin/osyr-term}} | lance foot avec `/etc/xdg/foot/foot.ini` et le contraste et la taille de police de la personne (`a11y.foot_command`) ; si quoi que ce soit échoue, il ouvre quand même foot simple. Ses programmes sont ordinaires quand la mémoire manque (100, [[login-and-session#memory]]), sauf dans le terminal du chat lui-même |
| {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} | les réglages de foot : police, marge, historique de 5000 lignes, la palette sombre ; `pipe-visible` lié à une touche qu'aucun clavier n'a (pour la lecture à voix haute) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu}} | `wmenu` (ou `wmenu-run` avec `--run`) avec les couleurs et la police de l'apparence d'après `theme.menu_args` ; si cela échoue, les couleurs classiques. Ce qu'il lance prend la place d'un programme ordinaire quand la mémoire manque (100) |
| {{file:board/osyr/rootfs-overlay/usr/bin/osyr-screenshot}} | `grim` dans `~/Pictures/Screenshots`, garde les 50 plus récentes, trace le résultat |
| {{file:board/osyr/rootfs-overlay/etc/osyr/inputrc}} | les touches de l'éditeur de ligne de l'assistant, lu à la place de `~/.inputrc` pour qu'un fichier dans le dossier personnel ne puisse pas changer ce que tape une touche |
| `usr/share/X11/locale/` | la table Compose de libX11 (licence MIT), sans laquelle les touches mortes (accents) ne fonctionnent pas avec la disposition espagnole |

`osyr ui screenshot` s'adresse à `osyr-screenshot`, mais refuse tant qu'un mot de passe peut être à l'écran ou qu'un appel montre de la vidéo.

## Les notifications {#notify}

**mako** affiche les notifications ; ses réglages sont {{file:board/osyr/rootfs-overlay/etc/xdg/mako/config}} : l'apparence sombre par défaut, et les autres apparences sous forme de *modes* (`theme-light`, `theme-classic`, et `a11y-contrast`, qui vient après eux pour l'emporter). Les avis critiques restent jusqu'à leur fermeture. Les avis de la caméra et de l'enregistrement vont sur la couche de superposition, au-dessus des fenêtres en plein écran. Un mode de plus, `call-share`, cache tous les autres avis pendant qu'un appel privé partage tout l'écran.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/notify.py}} les envoie sans libnotify : `send()` appelle `org.freedesktop.Notifications.Notify` par `busctl` ; une étiquette `replace` permet à un nouvel avis de prendre la place de l'ancien. Pour plusieurs personnes sur un même ordinateur, il ajoute `send_to_user` et la **file des administrateurs** : `send_to_admin` montre un avis de mise à jour ou de santé à la personne à l'écran si cette personne est administratrice ; sinon `queue()` le garde comme un petit fichier dans `/var/lib/osyr/notices` (50 au plus). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-notices}} (`osyr-notices show`, lancé par `osyr-session`) les montre et les retire quand un administrateur se connecte ; pour toute autre personne il ne fait rien.

## L'historique du presse-papiers {#clipboard}

`osyr clipboard watch` (lancé par sway) exécute `wl-paste --watch osyr clipboard record`. Chaque copie de texte passe par `record` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clipboard.py#record}}, qui garde les 30 plus récentes (`MAX_ENTRIES`) dans `$XDG_RUNTIME_DIR/osyr/clipboard-history.json`, mode 0600, perdu à la déconnexion sauf `osyr clipboard history keep on` (alors `~/.local/share/osyr/clipboard-history.json`). Il ne garde jamais une copie qui ressemble à un mot de passe : une que la source marque (des types avec « password », « sensitive » ou « secret » dans le nom), une faite pendant que la fenêtre d'un gestionnaire de mots de passe a le focus (`MANAGERS`), ou un mot seul en forme de clé (`looks_secret` ; il peut sauter un mot innocent, ce qui est l'erreur la moins coûteuse). Les textes de plus de 100 000 caractères et les images ne sont pas gardés. Super+V lance {{file:board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick}} : il liste l'historique dans le lanceur et remet le choix dans le presse-papiers ; vous appuyez ensuite sur Ctrl+V. L'assistant n'obtient jamais l'historique, sauf par l'outil presse-papiers du chat avec de courts aperçus, et les commandes `osyr clipboard` lui sont refusées.

## Les écrans {#screens}

`osyr ui display` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/display.py}}) liste, active et désactive, fixe la résolution ou l'échelle, étend ou duplique les écrans. Il lit les sorties de sway (`swaymsg -t get_outputs`) et applique chaque changement tout de suite ; il le mémorise aussi par modèle de moniteur (fabricant, modèle et numéro de série) dans `~/.config/sway/config.d/50-osyr-displays.conf`, si bien qu'un moniteur rebranché revient comme il était. sway ne sait pas dupliquer, donc `mirror` lance **wl-mirror**, une fenêtre en plein écran sur l'écran cible qui copie la source. `osyr ui brightness` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py}}) demande à [[glossary#logind|logind]] de régler le rétroéclairage (jamais sous 5 % : un écran noir sans moyen facile de revenir). `osyr ui keyboard` écrit le fichier du clavier et prévient sway tout de suite ; la console texte garde volontairement la disposition choisie au premier démarrage, parce qu'une phrase secrète tapée avec une disposition ne peut pas être tapée avec une autre. `osyr ui clock` choisit une horloge 12 ou 24 heures pour la barre et l'écran de verrouillage.

**L'agencement des écrans.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screenlayout.py}} (`osyr screen layout`) retient, pour chaque *ensemble* d'écrans connectés, ce que la personne a fait : chaque écran allumé ou éteint, son mode, son échelle, sa rotation et sa position, et quels bureaux (espaces de travail de sway) sont sur quel écran. Un écran est connu par son fabricant, son modèle et son numéro de série d'après `swaymsg -t get_outputs` (par le nom de son connecteur, comme `eDP-1`, quand ceux-ci sont vides ou « Unknown ») ; un ensemble est la liste triée de ces écrans, si bien qu'un portable seul et le même portable sur un bureau avec son moniteur sont deux agencements. Le service est `osyr screen layout watch`, lancé par la configuration de sway. Il remet l'agencement retenu au début du bureau et chaque fois qu'un écran est branché ou retiré, et il suit les propres événements `output` et `workspace` de sway (`swaymsg -t subscribe`), si bien que toute façon de changer un écran est vue : `osyr ui display`, une commande `swaymsg`, ou un bureau déplacé à la main. Une rafale d'événements fait une seule sauvegarde, prise `DEBOUNCE` (1,5) seconde après le dernier. `osyr ui display` demande aussi une sauvegarde tout de suite (`note_change`), si bien qu'un changement est gardé même quand le surveillant ne tourne pas. Le passage qui voit un branchement ou un débranchement applique l'agencement retenu du nouvel ensemble et ne sauvegarde jamais d'abord, parce que le placement des bureaux par sway lui-même n'est pas le choix de la personne ; un `swaymsg reload`, qu'OSYR fait lui-même pour le thème et le zoom, est traité de la même façon.

Deux règles le rendent sûr. Un agencement retenu qui éteindrait tous les écrans connectés n'est jamais appliqué (cette partie est ignorée), et après chaque application, si aucun écran n'est allumé, l'écran interne (`eDP`, `LVDS` ou `DSI`) ou sinon le premier est allumé. Et le fichier n'est pas digne de confiance : l'état est `~/.config/osyr/screen-layouts.json` (0600, écrit en entier puis déplacé en place ; au plus `MAX_SETS` = 16 ensembles, celui utilisé il y a le plus longtemps est abandonné), chaque champ est vérifié à la lecture, les commandes de sway sont construites comme des listes d'arguments et jamais par un shell, et un fichier qui n'est pas le nôtre ou qui ne peut pas être lu est mis de côté sous le nom `screen-layouts.json.bad`. `osyr screen layout [show]` dit ce qui est retenu pour les écrans connectés maintenant et `osyr screen layout forget` l'oublie ; la ligne du journal a des comptes et le fabricant et le modèle des écrans, jamais un numéro de série ni le nom d'un bureau. Les vérifications sont dans `tests/screenlayout_cases.py` (un faux sway) et la section `[screen-layout]` de `tests/vm-checks.sh` (le vrai sway de l'image, avec son unique écran virtuel).

## Inactivité, verrouillage et veille {#idle}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py}} contient les réglages, et {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} fait le travail :

| Commande | Réglage (dans `~/.config/osyr/idle.conf`) | Par défaut |
| --- | --- | --- |
| `osyr ui lock [minutes\|off]` | `LOCK_MINUTES` (1-240) | 20 |
| `osyr ui screen-off [minutes\|off]` | `SCREEN_OFF_MINUTES` (1-240) | 5 minutes après le verrouillage |
| `osyr ui suspend [minutes\|off] [--battery\|--plugged]` | `SUSPEND_BATTERY_MINUTES`, `SUSPEND_PLUGGED_MINUTES` (5-480) | 30 chacun |
| `osyr ui suspend now` | aucun : met en veille aussitôt | s. o. |
| `osyr ui lid [suspend\|lock\|nothing] [--plugged]` | celui de logind, dans `/etc/systemd/logind.conf.d/50-osyr-lid.conf`, écrit par une aide root ; sur batterie le capot met toujours en veille, seul `--plugged` peut verrouiller ou ne rien faire | suspend |

Le fichier ne contient que des nombres simples. `osyr-idle` le lit avec `sed` (il ne l'exécute jamais), en construit une ligne de commande **swayidle** et l'exécute avec `exec` ; quand une durée change, `idle.relaunch` relance swayidle. Désactiver le verrouillage demande le mot de passe de l'administrateur. swayidle est construit par {{file:package/swayidle/swayidle.mk}}. Avant de mettre en veille automatiquement, `osyr-idle suspend` interroge `osyr ui idle-busy`, qui refuse tant qu'un appel, un enregistrement d'écran ou de réunion, un enregistrement vocal, une mise à jour en cours d'écriture, ou un inhibiteur de veille d'un programme est actif (`idle.busy`). Une machine virtuelle ne se met jamais en veille toute seule. Comment le verrouillage se fait ensuite est raconté dans [[login-and-session#lock]].

`osyr ui suspend now` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#suspend_now}}) met l'ordinateur en veille aussitôt. Il lance `sudo -n /usr/bin/systemctl suspend`, la seule commande que `/etc/sudoers.d/zz-osyr-power` laisse lancer sans mot de passe à chaque personne (les membres d'`osyr-people`) ; l'image n'a pas polkit, donc `systemctl suspend` seul répond « Access denied ». L'écran est verrouillé par `osyr-sleep-lock.service`, qui s'exécute avant chaque mise en veille ([[login-and-session#lock]]). La commande revient quand l'ordinateur se réveille. Avec `--battery` ou `--plugged` elle répond `USAGE` ; si la mise en veille échoue, elle répond `SUSPEND_FAILED`.

## L'enregistrement d'écran {#recording}

`osyr screen record start|stop|status` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screen.py}}) enregistre avec **wf-recorder** ({{file:package/wf-recorder/wf-recorder.mk}}) ; `--area` utilise **slurp** ({{file:package/slurp/slurp.mk}}) pour choisir une région. Les règles, tirées du module lui-même : une bande rouge doit être à l'écran en permanence (une seconde barre sway, `osyr-rec`, définie dans {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}} et maintenue en état par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-recbar}}) ; si elle ne peut pas être montrée, rien n'est enregistré ; et si elle cesse d'être montrée, l'enregistrement s'arrête après quelques secondes. La limite est de 30 minutes par défaut et de 240 au plus, et il s'arrête quand il reste moins de 1 Gio de libre. La vidéo est un `.webm` dans `~/Videos` (VP8 et Opus : pas de H.264, pour des raisons de licence) ; la fréquence d'images dépend du processeur. L'enregistreur est son propre programme, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-screenrec}}, qui survit à la commande. La même bande s'affiche aussi pendant les réunions enregistrées et les appels privés avec caméra ou partage d'écran.

## L'accessibilité {#a11y}

`osyr a11y` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py}}) a `read`, `stop`, `zoom`, `contrast`, `font`, `apply` et `status`. Les réglages sont dans `~/.config/osyr/a11y.json` (`zoom`, `contrast`, `font`).

- **Le zoom** (1,0 à 3,0) multiplie l'échelle propre à chaque écran ; l'échelle de base est mémorisée par session.
- **Le contraste** écrit `~/.config/sway/config.d/40-osyr-a11y.conf` (texte et nombres fixes), recharge sway, signale aux terminaux ouverts de changer de palette, et fixe le mode `a11y-contrast` de mako.
- **La police** (8 à 32, par pas de 2) change les terminaux et la barre.
- **La lecture** dit à voix haute la fenêtre qui a le focus ou, avec `--selection`, le texte sélectionné. La source dépend de la fenêtre (`kind`) : un terminal remet son texte visible par la touche `pipe-visible` de foot, que `a11y` appuie avec `wtype` ; un fichier à nonce garantit qu'une réponse tardive d'une lecture précédente n'est pas prise ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-a11y-take}}) ; le navigateur Falken donne le texte de sa page ; toute autre fenêtre est mise en texte en arrière-plan par le modèle de vision local. Au plus 8 000 caractères sont dits.

:::why
Ce qui est lu à voix haute va de l'écran à la voix et jamais au modèle : la commande ne répond qu'avec des comptes, et sa trace contient les mêmes comptes. Sur l'écran verrouillé, `read` dit seulement qu'il est verrouillé (`lockscreen.is_locked`, `lockscreen.spoken`), jamais ce qu'il y a derrière.
:::

## Les paquets d'aide Wayland {#packages}

De petits programmes construits à partir de `package/` par Buildroot (comment un paquet est construit : [[build-and-image]]) : {{file:package/mako/mako.mk}} (notifications), {{file:package/swayidle/swayidle.mk}} (inactivité), {{file:package/grim/grim.mk}} (captures d'écran), {{file:package/slurp/slurp.mk}} (choisir une région), {{file:package/wtype/wtype.mk}} (taper et appuyer sur des touches par un clavier virtuel ; le lecteur et `osyr app type` l'utilisent), {{file:package/wl-clipboard/wl-clipboard.mk}} (`wl-copy`, `wl-paste`), {{file:package/wl-mirror/wl-mirror.mk}} (dupliquer un écran), {{file:package/wf-recorder/wf-recorder.mk}} (enregistrer), et les trois paquets de polices ci-dessus.

## Prévisualiser l'apparence {#preview}

{{file:scripts/look-preview.sh}} (avec {{dir:scripts/look-preview/}}) construit des images PNG de chaque apparence à partir des vrais fichiers de configuration, dans un conteneur Docker où sway tourne sans écran. Il a besoin de Docker et ne fait pas partie de l'image ni des tests ; les images sont destinées à la documentation.

## Ce que cela ne fait pas {#limits}

- L'apparence ne change que des valeurs fixes et listées ; il n'y a pas de couleur ni de police personnalisées.
- Le zoom et le contraste s'appliquent à la session en cours ; en dehors d'une session, ils prennent effet à la prochaine connexion.
- Le presse-papiers ne garde que du texte, et peut laisser tomber un mot seul innocent qui ressemble à une clé.
- La lecture à voix haute fonctionne pour les terminaux, le navigateur d'OSYR et, lentement, d'autres fenêtres par le modèle de vision ; elle ne lit pas ce qu'il y a derrière un verrou.
