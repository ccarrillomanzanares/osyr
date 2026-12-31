---
id: build-and-image
title: La construction : de ce dépôt à une image
short: Construction et image
summary: Comment Buildroot, le defconfig, nos paquets et les scripts de post-construction transforment ce dépôt en osyr.img, et quelles vérifications arrêtent une mauvaise construction.
commit: 420e701b
---

## Pourquoi cette pièce existe {#why}

OSYR n'est pas un programme que l'on installe sur un autre Linux. C'est un système d'exploitation complet : un noyau, quelques centaines de programmes, les fichiers de `/etc`, et le modèle qui vous répond. Tout cela doit finir dans une seule image disque, `osyr.img`, que l'on peut copier sur une clé USB ou écrire sur un disque. Et le résultat doit être le même à chaque fois, sur n'importe quelle machine qui le construit, pour que « l'image de la version 0.60.0 » désigne une chose exacte.

OSYR ne part pas de zéro. Il utilise **Buildroot**, un outil existant qui construit un petit système Linux à partir du code source : il télécharge chaque programme, le compile avec un compilateur commun, et range les résultats dans un dossier qui devient la racine du nouveau système. Ce dépôt est l'**arbre externe** (`BR2_EXTERNAL`) de [[glossary#buildroot|Buildroot]] : un dossier de nos propres ajouts qui se place à côté de Buildroot sans le modifier. Buildroot lui-même n'est pas stocké ici. Le Makefile en télécharge une version fixe (`BR_VERSION`, 2026.08.1) dans `build/buildroot` la première fois.

Tout ce que la construction produit va dans `build/output`, qui ne fait pas partie de git. Ce que le dépôt contient, c'est la recette, en ces morceaux :

| Morceau | Ce qu'il dit | Où |
| --- | --- | --- |
| Les options choisies | quelle architecture, quel noyau, quels paquets, quelle disposition d'image | {{file:configs/osyr_x86_64_defconfig}} |
| Nos propres paquets | des programmes que Buildroot n'a pas, ou a sous une autre forme | {{dir:package/}}, {{file:Config.in}}, {{file:external.mk}} |
| Nos fichiers | tout ce qui arrive tel quel dans le système : configurations, scripts, unités | `board/osyr/rootfs-overlay/` (la surcouche) |
| Nos vérifications et corrections | ce qui s'exécute sur la racine terminée, avant qu'elle soit empaquetée | {{file:board/osyr/post-build.sh}} |
| La disposition du disque | comment la racine et la partition de démarrage deviennent une seule image | {{file:board/osyr/genimage.cfg}}, {{file:board/osyr/post-image.sh}} |

## Lancer une construction : le Makefile {#makefile}

Le {{file:Makefile}} est une fine couche de raccourcis au-dessus de Buildroot. Ceux qui comptent ici :

| Commande | Ce qu'elle fait |
| --- | --- |
| `make` | Lance `scripts/disk-guard.sh`, puis Buildroot avec `-j` réglé sur le nombre de cœurs (`JOBS`). La première fois, elle configure aussi. |
| `make model` | Lance {{file:scripts/download-model.sh}} : télécharge les modèles dans `models/` (voir la section « Les modèles » plus bas). |
| `make menuconfig`, `savedefconfig`, `linux-menuconfig` | Les menus propres à Buildroot, pour changer la configuration. |
| `make qemu`, `make qemu-uefi` | Démarre `osyr.img` dans QEMU (un ordinateur virtuel), en BIOS ou en UEFI. |
| `make test`, `test-native`, `test-vm`, `test-install` | Lancent `tests/run.py` : voir [[tests-and-bench]]. |
| `make prune` | Libère seulement du disque (voir « Libérer de l'espace disque » plus bas). |
| `make clean` | Supprime `build/output`, pas le Buildroot téléchargé. |

La construction lit le fichier `build/output/.config`. Ce fichier est fabriqué à partir du [[glossary#defconfig|defconfig]], et le Makefile le refait chaque fois que {{file:configs/osyr_x86_64_defconfig}} est plus récent. Un commentaire du Makefile dit pourquoi : un paquet activé dans le defconfig n'avait une fois pas atteint l'image parce que l'ancien `.config` avait été conservé.

## Le defconfig : les choix {#defconfig}

Un **defconfig** est la forme courte d'une configuration Buildroot : seulement les options qui diffèrent des valeurs par défaut. {{file:configs/osyr_x86_64_defconfig}} se lit de haut en bas comme la liste des décisions. Les principales :

- **Base x86-64.** Le système est compilé pour le PC 64 bits le plus simple, donc il démarre sur n'importe quel ordinateur 64 bits. La vitesse de l'IA vient d'ailleurs : voir llama.cpp dans [[build-and-image#externalmk|external.mk]].
- **systemd** comme système d'initialisation (`BR2_INIT_SYSTEMD`), le programme qui démarre chaque service.
- **Durcissement de la construction :** programmes indépendants de la position, RELRO complet, [[glossary#protector|protection de pile]] forte et fortify niveau 2 (`BR2_PIC_PIE`, `BR2_RELRO_FULL`, `BR2_SSP_STRONG`, `BR2_FORTIFY_SOURCE_2`). Les valeurs par défaut de Buildroot en donnaient déjà la plupart ; elles sont écrites pour qu'une nouvelle valeur par défaut ne puisse pas en retirer une sans changement visible.
- **Un dossier par paquet** (`BR2_PER_PACKAGE_DIRECTORIES`) : Buildroot construit plusieurs paquets en même temps, chacun dans sa propre copie de ses dépendances. C'est rapide, et cela cause le seul problème dont la construction doit se garder : voir [[build-and-image#stale|Copies périmées]].
- **Noyau 6.18.71**, avec notre configuration (section suivante), **GRUB** pour BIOS et UEFI, et la **racine ext4** de 7168 Mo (`BR2_TARGET_ROOTFS_EXT2_SIZE`) étiquetée `osyr-root`.
- **Où entrent nos propres fichiers :** `BR2_ROOTFS_OVERLAY` (la surcouche), `BR2_ROOTFS_USERS_TABLES` ({{file:board/osyr/users.txt}}), `BR2_ROOTFS_DEVICE_TABLE` (la table de Buildroot et {{file:board/osyr/permissions.txt}}), et les deux scripts `BR2_ROOTFS_POST_BUILD_SCRIPT` et `BR2_ROOTFS_POST_IMAGE_SCRIPT`.
- **Collage encadré** (bracketed paste) dans [[glossary#readline|readline]] (`BR2_PACKAGE_READLINE_BRACKETED_PASTE`), pour qu'un saut de ligne collé n'exécute pas de commande ([[desktop#editkeys]]).
- **Langues locales :** sept langues sont générées (`BR2_GENERATE_LOCALE`), les mêmes sept que dans le reste d'OSYR.
- **Le navigateur** ([[build-and-image#browser|OSYR Browser]]) : `BR2_PACKAGE_OSYR_BROWSER` et
  `BR2_PACKAGE_OSYR_BROWSER_EXT`, les bibliothèques dont il a besoin et que l'image n'avait pas (GTK 3 avec Wayland et
  X11, trois petites bibliothèques X, les icônes Adwaita de GTK), le module PKCS#11 du coffre pour les certificats
  personnels (`BR2_PACKAGE_OSYR_VAULT_PKCS11`) et `BR2_STRIP_EXCLUDE_DIRS`, pour que le `strip` de Buildroot laisse le
  dossier du navigateur tel qu'il a été fixé.
- **Les bibliothèques que l'ancien moteur du navigateur apportait** (v0.77.0) : `cog` et WPE WebKit, le moteur du
  navigateur qu'OSYR avait auparavant, ont quitté la configuration. Certaines de leurs bibliothèques servaient aussi à
  d'autres programmes, quatre sont donc désormais nommées : `BR2_PACKAGE_NGHTTP2` (HTTP/2) et `BR2_PACKAGE_LIBPSL` (la
  liste des suffixes publics, qui dit quels cookies un site peut poser) pour `curl` et `git`, `BR2_PACKAGE_BROTLI`
  (compression : `curl`, `git`, les polices WOFF2 de FreeType, GnuTLS, libass) et `BR2_PACKAGE_DAV1D` (la vidéo AV1 dans
  `ffmpeg` et `mpv`).
- **Un outil pour les tests** (`BR2_PACKAGE_HOST_OSYR_QJS`) : {{dir:package/osyr-qjs/}} construit un petit
  interpréteur JavaScript pour la seule machine de construction (QuickJS derrière `osyr-qjs.c`, installé comme
  `build/output/host/bin/osyr-qjs` ; rien n'entre dans l'image). Le JavaScript de l'extension du navigateur y est
  testé ([[tests-and-bench]]).

## La configuration du noyau {#kernel}

Le noyau Linux a des milliers d'options. {{dir:board/osyr/kernel/}} contient deux fichiers :

- `kernel_base.config` : une configuration complète (environ 10 000 lignes), celle d'Ubuntu pour les PC 64 bits (noyau 6.11), générée à partir des fichiers d'Ubuntu et non modifiée à la main. Ses pilotes sont des **modules**, des fichiers de pilotes que le noyau charge quand il voit le matériel.
- {{file:board/osyr/kernel/osyr.fragment}} : seulement ce qu'OSYR change par-dessus, avec la raison à côté de chaque ligne. Buildroot fusionne le fragment sur la base (`BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES`).

La règle du fragment est écrite en haut : les pilotes n'y sont pas listés, sauf ce qu'il faut pour monter la racine **sans initramfs** (le petit premier système que d'autres Linux utilisent pour trouver le disque). OSYR n'en a pas, donc tout ce qui trouve le disque doit faire partie du noyau lui-même : SATA, NVMe, stockage USB, les contrôleurs USB, ext4 et VFAT. Les commentaires gardent la trace des échecs qui l'ont appris (« une racine sur une clé USB n'apparaît jamais » sans `xhci-pci`). Le reste du fragment est de trois sortes : des réglages de vitesse pour l'IA locale (préemption volontaire, 1000 Hz, grandes pages à la demande), les éléments sur lesquels repose la sécurité du système ([[glossary#fscrypt|fscrypt]] pour les dossiers personnels chiffrés, dm-crypt, [[glossary#seccomp|seccomp]]), et un « durcissement qui ne coûte rien » (pas de FireWire, pas de `/proc/kcore`, DMA strict, pas de debugfs).

**Hyper-V (expérimental).** Depuis la v0.61.0, le fragment contient un bloc pour faire tourner OSYR comme invité de Microsoft Hyper-V ; le projet ne l'a pas essayé sur un vrai Hyper-V. La configuration de base vient d'Ubuntu, où `CONFIG_HYPERV` a trois états (éteint, module, dans le noyau) ; ici c'est un oui ou non, donc les lignes `=m` de Hyper-V de la base étaient perdues sans avertissement. Le fragment met `CONFIG_HYPERV=y` (cela donne VMBus, le bus par lequel Hyper-V montre les périphériques à l'invité) et intègre au noyau le disque SCSI synthétique (`CONFIG_HYPERV_STORAGE=y`) : sans initramfs, le pilote du disque doit faire partie du noyau. Cela demande aussi `CONFIG_SCSI_FC_ATTRS=y`, car les règles du noyau interdisent que l'un soit intégré pendant que l'autre est un module. Réseau, clavier, souris, vidéo (`hyperv_drm` ; l'ancien pilote de framebuffer est éteint), arrêt et heure, ballon de mémoire, PCI et vsock restent des modules chargés par udev. `scripts/publish.sh hyperv` fabrique le téléchargement à partir de l'image publiée ([[updates#publishing]]).

## Nos propres paquets {#packages}

Buildroot connaît des centaines de programmes. Ceux qu'il n'a pas, ou qu'il a sous une autre forme, sont dans {{dir:package/}} : un dossier par programme, une trentaine en tout ([[glossary#greetd|greetd]], llama-cpp-asr, sherpa-onnx, [[glossary#swaylock|swaylock]], [[glossary#baresip|baresip]] et d'autres). Ce chapitre explique comment un paquet est fait ; à quoi sert chacun est expliqué par le chapitre qui le liste.

Un paquet est un petit dossier, par exemple {{dir:package/greetd/}} :

- `Config.in` : l'entrée de menu (`BR2_PACKAGE_GREETD`), son texte d'aide et ce dont il a besoin (`depends on`, `select`).
- `greetd.mk` : la recette. Elle nomme la version, l'endroit où prendre la source (`GREETD_SITE`), la licence, les dépendances, et se termine par une ligne qui dit de quel genre de paquet il s'agit (`generic-package`, `cargo-package`...). La recette peut ajouter des étapes, comme le fait `osyr-pam-home.mk` avec `OSYR_PAM_HOME_BUILD_CMDS`.
- `greetd.hash` : la somme de contrôle de la source téléchargée. Buildroot refuse un téléchargement qui ne correspond pas.
- Parfois des correctifs (des fichiers `0001-...patch` dans le dossier du paquet). `llama-cpp-asr` n'en a pas : il ne construit que le serveur, dans son propre préfixe `/opt/asr`.

Un paquet dont la source est dans ce dépôt utilise `SITE_METHOD = local` : {{dir:package/osyr-pam-home/}} compile le fichier C de son propre dossier `src/`.

Deux fichiers font voir les dossiers à Buildroot. {{file:Config.in}} liste le `Config.in` de chaque paquet, une ligne `source` chacun, et il faut le modifier à la main quand on ajoute un paquet (son premier commentaire le dit). {{file:external.desc}} donne son nom à l'arbre, `OSYR`, dont est tirée la variable `BR2_EXTERNAL_OSYR_PATH`. Un paquet est ensuite activé par une ligne `BR2_PACKAGE_..=y` dans le defconfig.

## external.mk : modifier les paquets de Buildroot {#externalmk}

{{file:external.mk}} est lu par Buildroot après toutes les recettes de paquets. Il inclut d'abord chaque `package/*/*.mk` à nous, puis ajoute des options à des paquets que Buildroot a déjà, sans les copier. Ses changements :

- **llama.cpp** (le programme qui fait tourner le modèle) est construit avec `GGML_CPU_ALL_VARIANTS` et `GGML_BACKEND_DL` : au lieu d'un seul programme, il fournit une famille de petites bibliothèques, une par génération de processeur (AVX1 sur un vieil AMD, AVX-512 sur un Intel récent). Au démarrage, le programme choisit la plus rapide que le processeur sait exécuter. C'est ainsi qu'une construction de base reste rapide. Le moteur Vulkan (carte graphique) a besoin du compilateur de shaders `host-shaderc`, que `external.mk` commande aussi. [[model-server]] explique comment le modèle tourne ensuite.
- **foot** (le terminal) : `FOOT_OSYR_URL_LABELS`, un hook de post-correctif du même genre, applique les quatre correctifs de {{dir:board/osyr/patches/foot}} : deux pour les étiquettes de saut du mode URL ([[desktop#small]]) et deux pour la copie et la sélection à la souris ([[desktop#editkeys]]). Un foot construit avant eux demande `make foot-dirclean`.
- **wmenu** (les invites en haut de l'écran) : `WMENU_OSYR_KEYMAP` applique les deux correctifs de {{dir:board/osyr/patches/wmenu}} : l'un pour qu'il ne plante pas quand le clavier qui l'a lancé a disparu, l'autre pour les touches d'édition ([[desktop#editkeys]]). Une construction plus ancienne demande `make wmenu-dirclean`.
- **bash** : `BASH_OSYR_SYSTEM_BASHRC` applique {{dir:board/osyr/patches/bash}}, qui fait lire `/etc/bash.bashrc` à tout shell interactif. Il va avec le `BR2_PACKAGE_READLINE_BRACKETED_PASTE` du defconfig ; une construction plus ancienne demande `make bash-dirclean` et `make readline-dirclean`.
- **SQLite** avec la recherche en texte intégral (`-DSQLITE_ENABLE_FTS5`), dont la recherche de documents a besoin et que Buildroot ne propose pas.
- **CUPS et SANE** (impression et numérisation) sont allégés après l'installation : les pages web, les moteurs et le démon de numérisation réseau sont supprimés, ne laissant que l'impression et la numérisation sans pilote.
- **Le micrologiciel** d'une puce wifi est ajouté à la liste de Buildroot.

## OSYR Browser : construit à part, fixé par son empreinte {#browser}

Le navigateur d'OSYR est **OSYR Browser**, notre propre compilation des sources de Firefox ESR (les versions à support
long) de Mozilla, sous le nom et avec les dessins d'OSYR. Il n'est ni associé à Mozilla ni approuvé par Mozilla.
Buildroot ne le compile pas : il a sa propre recette, {{dir:browser-build/}}, et la construction de l'image ne fait
qu'installer le résultat.

- **La recette.** {{file:browser-build/build.sh}} construit dans un conteneur. Elle vérifie la signature OpenPGP de
  Mozilla sur les sources avec une clé fixée, puis le SHA-512 ; les compilateurs téléchargés sont fixés dans
  `browser-build/toolchains.lock`. Les correctifs de {{dir:browser-build/patches}} et les fichiers de
  `browser-build/branding/osyr/` changent le nom, les dessins et quelques réglages par défaut. Le résultat est une
  archive, `osyr-browser-<version>-<number>.tar.xz`, et un `.json` qui dit à partir de quoi elle a été construite.
  `browser-build/README.md` donne les détails et liste les endroits où restent des marques de Mozilla.
- **Le paquet.** {{file:package/osyr-browser/osyr-browser.mk}} nomme la version de Mozilla
  (`OSYR_BROWSER_MOZILLA_VERSION`, 153.9.0esr) et notre numéro (`OSYR_BROWSER_RELEASE`, 4). Buildroot cherche les deux
  fichiers dans son dossier de téléchargement puis sur `https://ccmai.org/osyr/releases/browser`, et les refuse si leurs
  SHA-256 ne correspondent pas à `osyr-browser.hash`. Le navigateur va dans `/usr/lib/osyr-browser`, sans lien dans
  `/usr/bin` (le lanceur d'OSYR le démarre) ; `release.json`, la licence (MPL-2.0) et une note indiquant où sont les
  sources vont dans `/usr/share/osyr/browser/`.
- **L'extension de Falken.** {{file:package/osyr-browser-ext/osyr-browser-ext.mk}} empaquette
  `package/falken-browser-ext/firefox/src` et `reader.js` en un seul XPI avec
  {{file:package/falken-browser-ext/firefox/pack.py}}, les mêmes octets sur toute machine, et le place dans le dossier
  `browser/extensions/` du navigateur. Il ne dépend pas du paquet du navigateur : avec un dossier par paquet, une
  dépendance apporterait une vieille copie de tout le navigateur. `falken-browser-ext` lui-même n'est plus un paquet,
  seulement ces sources ([[falken-apps#firefox]]).
- **La vérification.** Ensuite {{file:board/osyr/post-build.sh}} lance {{file:scripts/check-osyr-browser.py}} (étape 8
  [[build-and-image#postbuild|des vérifications]]).

## La surcouche et les deux tables {#overlay}

La **surcouche** est un dossier, `board/osyr/rootfs-overlay/`, copié sur la racine du nouveau système une fois tous les paquets installés. Un fichier `rootfs-overlay/etc/foo` devient `/etc/foo`. Presque tous les programmes, unités, réglages et pages d'OSYR sont dans la surcouche. C'est pourquoi les autres chapitres de ce guide montrent ces fichiers tels qu'ils sont sur un système en marche.

Deux tables prennent en charge ce qu'une copie de fichier ne peut pas dire :

- {{file:board/osyr/users.txt}} liste les comptes et les groupes de l'image, une ligne chacun : nom, uid, groupe, gid, mot de passe, dossier personnel, shell, groupes supplémentaires. Elle crée l'unique personne de la clé USB, `osyr`, avec le numéro fixe 1000 (un numéro inférieur à 1000 ferait traiter le compte comme un compte système par logind) ; le groupe `osyr-people`, numéro 990, que rejoint chaque personne de l'ordinateur ([[people-and-homes]]) ; le compte de l'écran, `osyr-greeter`, sans mot de passe, sans dossier personnel et sans shell ([[login-and-session]]) ; et le compte du chercheur de wifi, `osyr-wififind`, un compte système sans aucun groupe (un fichier de politique D-Bus ne lui laisse appeler que ce qu'il utilise), lui aussi sans mot de passe, dossier personnel ni shell ([[everyday-tools#wififind]]) ; et `osyr-firefox`, numéro 971, le compte de l'installateur du navigateur des versions v0.69.0 à v0.76.0 (le navigateur est maintenant dans l'image) : il possède toujours `/home/.osyr/firefox`, dont l'emplacement précédent a besoin si l'ordinateur y revient. Personne n'est dans les groupes `audio`, `video` ou `render` : la personne devant l'écran reçoit la carte son, la caméra et le GPU de la part de logind.
- {{file:board/osyr/permissions.txt}} fixe les propriétaires et les modes. La construction tourne sans root, donc elle ne peut pas faire `chown` ; la table est appliquée quand l'image est empaquetée. Elle rend `unix_chkpwd` setuid (le verrouillage d'écran en a besoin), garde le jeton de diagnostic lisible par les personnes seulement (groupe 990), met le dossier personnel de la personne de la clé USB en 0700, et **retire setuid** aux programmes qui n'en ont pas besoin (`chfn`, `chage`, `newgrp`, BusyBox lui-même, `passwd`...). Chaque ligne porte sa raison. `tests/hardening_cases.py` lit la liste.

{{file:board/osyr/busybox.fragment}} est la même idée pour BusyBox, le petit ensemble de commandes de base : il active `chpasswd` (le programme du premier démarrage fixe un mot de passe sans le mettre sur une ligne de commande) et `tar` avec `-z`, `-j` et `-J`, parce que les personnes et les modèles tapent d'abord `tar -czf`.

## post-build.sh : les vérifications sur la racine terminée {#postbuild}

Buildroot lance {{file:board/osyr/post-build.sh}} une fois le dossier racine complet et avant qu'il soit empaqueté. Le script fait deux choses : il termine le système, et il **arrête la construction quand quelque chose ne va pas**. Les vérifications existent parce que chacune a attrapé une vraie image mal construite. À peu près dans l'ordre du script :

1. **Fins de ligne et modes.** Les scripts modifiés sous Windows peuvent arriver avec des fins de ligne CRLF, et leur première ligne échoue alors. Le script retire `\r` des programmes `osyr`, des fichiers Python du paquet `osyr` et du profil du shell, et ne met le bit exécutable qu'ensuite. Les programmes compilés sont ignorés à cette étape : retirer des octets 0x0d en a cassé un dans les versions 0.54 et 0.55. Les dossiers `__pycache__` périmés sont supprimés. Il installe aussi `scripts/sign-release.sh` sous `/usr/lib/osyr/sign-release.sh` ([[updates#publishing]]). Il supprime aussi les fichiers de l'ancien programme de mise à jour du navigateur (retiré en v0.77.0) qu'un dossier de construction conservé d'une version précédente contiendrait encore, car la surcouche est copiée sur la cible sans rien supprimer. Puis il **arrête la construction si l'ancien moteur du navigateur est encore dans la cible** (`cog`, `cogctl`, `WPEWebDriver`, `libcog*`, `libwpe*`, `libWPE*` ou `wpe-webkit-*` sous `/usr/bin` ou `/usr/lib`). Buildroot ne supprime pas les fichiers d'un paquet retiré de la configuration : un dossier de construction fait avant la v0.77.0 ne peut donc pas être réutilisé, et la première construction part d'une cible propre (`make clean`, puis `make`).
2. **Les fichiers du shell de chaque personne.** Il copie `usr/share/osyr/skel/` vers `/home/osyr` (la personne de la clé USB) et vers `/etc/skel` (ce que contient au départ le dossier personnel de chaque nouvelle personne). Il s'arrête si `/etc/skel/.bash_profile` manque. Voir [[install-and-first-start]].
3. **Les variantes de processeur de llama.cpp** sont déplacées dans `/usr/lib/ggml`, où le programme les cherche. Si aucune n'est trouvée, il avertit qu'il faut vérifier `external.mk`.
4. **Les modèles** (voir [[build-and-image#models|Les modèles]]). Le modèle vocal est vérifié : le script lit les noms de fichiers et les sommes SHA-256 fixés dans `scripts/download-model.sh` et copie les deux fichiers dans `/usr/share/osyr/models/stt`. Si l'un manque ou a une mauvaise somme, la construction s'arrête, car une image sans eux ne peut pas écouter du tout. `OSYR_NO_STT=1` construit une image de développement sans eux, avec un avertissement.
5. **SQLite a FTS5.** Si la bibliothèque n'a pas `fts5vocab`, la construction s'arrête.
6. **systemd a été construit avec ACL.** La vérification cherche ` +ACL ` dans la bibliothèque de systemd et la règle `uaccess` dans `73-seat-late.rules`. Sans elles, personne n'a le son, la caméra ni le GPU. Sinon la construction s'arrête.
7. **Pas de copies périmées** d'un paquet reconstruit : il lance `scripts/per-package-stale.py` et s'arrête en cas d'échec.
8. **OSYR Browser est complet.** Si le navigateur est activé, le script remet `/usr/lib/osyr-browser` à l'identique du paquet dépaqueté (l'étape RPATH de Buildroot avait réécrit une bibliothèque), en gardant le XPI de Falken, et lance {{file:scripts/check-osyr-browser.py}}. La construction s'arrête si le dossier n'est pas exactement cela ; s'il manque une bibliothèque ou une version de symbole dont le navigateur a besoin (y compris celles qu'il ne charge qu'en fonctionnement, pour l'image, le son et la vidéo) ; si l'extension, `release.json`, le fichier de politiques ou le manifeste de messagerie native manque ou ne concorde pas avec le reste ; ou si le module PKCS#11 du coffre n'est pas en place.
9. **`/home` ne contient que `osyr`.** Le `/home` de la cible ne peut contenir que le dossier de la personne de la clé USB. Tout le reste est un reste (un programme de test a un jour écrit un dossier perdu là et il s'est retrouvé dans une image), et la construction s'arrête en le nommant. La vérification ne fait que regarder ; elle ne supprime rien (`tests/buildchecks_cases.py`). La même vérification arrête la construction devant une entrée inattendue à la racine de la cible (un dossier perdu comme un `/h` vide, ou caché ; seul ce que posent Buildroot et cet arbre est permis) et devant tout dossier `/run/user`, car le dossier de session de personne n'est livré.
10. **Les dossiers de polices reçoivent la date du jour**, pour que le cache de polices de chaque personne soit relu après une mise à jour.
11. **La version.** Il lit l'entrée la plus récente de `web/changelog.html` (par exemple `v0.60.0`). Si le commit porte une étiquette `v*` qui est un autre numéro, la construction s'arrête : il n'y a qu'une source de vérité. Il écrit la version, le commit, la date et si l'arbre était propre (`DIRTY=`) dans `/etc/osyr/build-info`, et met le nom et la version d'OSYR dans `os-release`. Le programme de mise à jour du code part de ce commit ([[updates]]).
12. **Le jeton de diagnostic.** Si `local/diag.token` existe (il n'est pas dans git), il est installé ; sinon un fichier vide est créé et le script avertit que les rapports ne peuvent pas être envoyés.
13. **Le son.** Des liens qui démarrent PipeWire (le serveur de son) avec la session de chaque personne, et l'ancien démon PulseAudio désactivé.
14. **Services et sûreté.** Il active le service du modèle, le nettoyage des fichiers linger, `cron`, les services réseau et Bluetooth ; masque le socket d'impression (trouvé ouvert lors d'un test) ; fait pointer `/etc/resolv.conf` vers systemd-resolved ; écrit une règle de pare-feu pour que seul Avahi puisse émettre du mDNS ; met SSH en clés seulement et sans connexion root, au cas où il serait un jour activé (il est désactivé) ; et s'assure que `sudo` lit `/etc/sudoers.d`.
15. **GRUB.** Il supprime le `grub.cfg` générique de Buildroot, qui brouillait la recherche du nôtre.
16. **Les options du noyau.** Il copie les lignes `CONFIG_` du noyau construit vers `/usr/share/osyr/kernel.config`, pour qu'une mise à jour ou un retour en arrière puisse refuser un système dont le noyau ne peut pas ouvrir les dossiers personnels chiffrés ([[updates]]).
17. **GRUB pour le disque interne.** Avec `grub-mkimage`, il construit un second GRUB, pour BIOS et pour UEFI, qui cherche `/osyr/grub/grub.cfg` au lieu du `/boot/grub/grub.cfg` de la clé USB. Ils se retrouvent dans `/usr/lib/osyr/boot`, et `osyr-install` les copie sur le disque. Avec une clé et un disque installé branchés ensemble, chacun démarre son propre système. Voir [[boot-and-slots]] et [[install-and-first-start]].

## Les modèles téléchargés à la construction {#models}

Un ordinateur sans réseau doit tout de même avoir un assistant, donc les modèles sont **dans l'image**. Ils sont trop gros pour git (`.gitignore` les laisse de côté), ils vivent donc dans le dossier {{dir:models/}}, où seul un `.gitkeep` est suivi.

{{file:scripts/download-model.sh}} (`make model`) le remplit :

- le modèle de langage, Qwen3.5-4B en Q4_K_M, et son fichier de vision, enregistré sous `Qwen3.5-4B-mmproj-F16.gguf`, depuis Hugging Face ;
- le modèle de reconnaissance vocale, Cohere Transcribe 2.0 Nano : le décodeur (Q4_K_M, 54 Mo) et l'encodeur audio (`mmproj-...Q8_0.gguf`, 383 Mo) dans `stt/`, fixés à un commit du dépôt ggml-org et vérifiés par SHA-256 ;
- le modèle d'embedding pour la recherche de documents (`embed/granite-embedding-107m-multilingual-Q8_0.gguf`) ;
- une voix Piper pour chacune des sept langues, dans `piper/<langue>/`, choisies avec des licences qui permettent tout usage.

Sa fonction `get` saute un fichier déjà présent, reprend avec `curl -C -`, et quand elle a une somme de contrôle (`sha256`) supprime le téléchargement s'il ne correspond pas. Les voix Piper portent leurs sommes de contrôle dans la liste `PIPER_VOICES`.

L'image fournit **un seul** modèle d'agent : celui que `etc/osyr/llama.conf` nomme dans `MODEL=` et `MMPROJ=`. À ce commit, c'est le `Qwen3.5-4B-osyr-p5-Q4_K_M.gguf` affiné, que `make model` ne télécharge pas (il vient des séances d'entraînement). Si le modèle nommé n'est pas dans `models/`, `post-build.sh` copie les fichiers `.gguf` qu'il trouve et affiche un avertissement, et le service du modèle en choisit un tout seul. Le modèle d'agent est la plus grosse partie de l'image. Voir [[model-server]].

## Copies périmées dans les dossiers par paquet {#stale}

Avec un dossier par paquet, chaque paquet se construit dans une copie de ses dépendances. Quand Buildroot reconstruit une bibliothèque, il renouvelle le dossier de cette bibliothèque, mais chaque paquet qui en dépend garde l'**ancienne** copie. À la fin, Buildroot fusionne tous les dossiers dans la racine finale, par ordre alphabétique, si bien que l'ancienne copie du dernier paquet peut l'emporter. Cela est arrivé : SQLite sans FTS5 a été livré dans deux versions ; et systemd a été reconstruit avec la prise en charge d'ACL, mais l'image a pris l'ancienne copie que 59 autres paquets gardaient encore, si bien que l'image de test n'avait ni micro ni caméra.

{{file:scripts/per-package-stale.py}} trouve cela. Il lit la liste des fichiers installés de chaque paquet et, pour chaque fichier qu'un seul paquet a installé, le compare à la copie du dossier de chacun des autres paquets. Un fichier différent, ou une chose d'un autre genre, est périmé. Il affiche chacun et sort avec le code 1. Avec `--fix`, il remplace l'ancien fichier par celui du propriétaire (en nouveau fichier : les dossiers partagent des fichiers par des liens physiques, et écrire à travers l'un changerait les autres). Il n'écrit jamais à travers un lien qui sort du dossier. Il ne vérifie que la cible, parce que seule la cible atteint l'image. Après `--fix`, relancez `make`.

## Libérer de l'espace disque {#guard}

Une construction complète utilise environ 80 Go, et le disque s'est un jour rempli au milieu d'une construction. {{file:scripts/disk-guard.sh}} s'exécute avant chaque `make` :

1. Il supprime ce qui peut être refait et ne sert plus : les dossiers de construction de paquets disparus ou ayant changé de version (trouvés avec `show-info` de Buildroot), les images plus anciennes dans `build/` qui ne sont ni la publiée ni l'actuelle, les copies des versions précédentes sauf la dernière, les anciennes copies du web sauf les trois dernières, et les dossiers de travail d'une conversion VirtualBox interrompue.
2. Il exige de l'espace libre : `OSYR_MIN_FREE_GB`, 30 Go quand `build/output/build` existe, 100 Go pour une construction depuis zéro. S'il y en a moins, la construction ne démarre pas et le script liste les éléments les plus gros.

`make prune` ne lance que l'étape 1.

## La construction hebdomadaire {#weekly}

*Nouveau dans la v0.72.0 : des scripts du projet ; rien dans l'image n'en dépend.* Deux
programmes tournent sur le serveur de construction, comme unités utilisateur du compte de construction (unités dans {{dir:scripts/weekly/}} ; rien
ne les installe, `docs/WEEKLY-BUILD.md` dit comment les activer et les désactiver). Ils ne font pas partie de l'image. La
conception est dans ce document ; ceci est la carte du code.

- {{file:scripts/weekly-review.py}} s'exécute chaque jour à 06:00 (`osyr-weekly-review.timer`). Pour chaque paquet de l'image
  et pour ce qu'OSYR fixe hors de Buildroot (Buildroot lui-même, le noyau, OSYR Browser, les modèles), il obtient
  la version par le propre `make show-info` de Buildroot dans un dossier de travail, la version amont la plus récente et les CVE connues,
  et écrit `review.json` et `review.txt` dans `~/.local/state/osyr-weekly`. Il ne fait que lire l'arbre. Avec
  `--mail-on-change`, il n'envoie un courriel que lorsque quelque chose de nouveau demande de l'attention.
- {{file:scripts/weekly-build.py}} s'exécute le dimanche à 23:00 (`osyr-weekly-build.timer`). Il n'applique seul que les mises à jour **sûres** :
  une version corrective de Buildroot de la même série dont le tag git signé se vérifie contre les clés listées dans
  {{file:scripts/weekly/trusted-signers.txt}} et dont le nouvel arbre ne change aucune option, aucun paquet, aucune licence ni aucune somme
  dont nous dépendons, et un niveau de correctif du noyau dont le sha256 vient de la liste signée de kernel.org. Tout le reste est seulement signalé comme
  « demande une personne ». Il travaille sur une branche `weekly-YYYYMMDD`, construit, démarre l'image dans QEMU et envoie le rapport par courriel.
  Si quoi que ce soit échoue, il remet le dossier de construction sur le dernier bon commit. Il ne publie, ne signe, ne pousse ni ne fusionne jamais.
- **OSYR Browser** est le troisième genre de mise à jour sûre : une version ESR plus récente avec le même numéro majeur,
  ou un changement dans `browser-build/`. La tâche du dimanche le construit d'abord, dans un conteneur sans root
  ({{file:scripts/weekly/osyr-weekly-browser.service}}), puis valide la nouvelle version et ses SHA-256 dans
  `package/osyr-browser/`. Une nouvelle série majeure, ou une version absente de `toolchains.lock`, attend une personne.
  Quand le navigateur ne peut pas être construit, l'image garde le précédent et le rapport le dit.
- {{file:scripts/weekly-guard.py}} est la petite pièce que le reste du dépôt appelle : il dit si la construction hebdomadaire
  tient le dossier de construction (un verrou dans le dossier d'état, et le fichier `build/WEEKLY-BUILD-RUNNING`, qui reste quand une
  exécution meurt). `scripts/publish.sh` l'appelle pour `img`, `vbox` et `hyperv` ([[updates#publishing]]) et `tests/run.py`
  pour `vm`, `install` et `all` ([[tests-and-bench#qemu]]) ; tous deux s'arrêtent en donnant la raison quand il sort avec 1. Le propre
  contrôle de démarrage de la construction hebdomadaire passe le jeton de l'exécution (`OSYR_WEEKLY_TOKEN`), que la marque porte.

:::why
Une construction depuis zéro prend des heures et réécrit `build/output`, le dossier que le script de publication et les tests d'image
utilisent aussi. Un seul verrou et une seule marque visible font de « personne d'autre n'utilise le dossier entre-temps » une règle du code, pas une habitude, et une
exécution morte laisse la marque, si bien que le dossier n'est pas considéré sûr tant qu'une personne ne l'a pas regardé.
:::

## post-image.sh et genimage : l'image {#image}

À la fin, Buildroot a le fichier racine ext4 (`rootfs.ext4`) et lance {{file:board/osyr/post-image.sh}}. Il prépare la partition de démarrage, puis appelle l'outil `genimage` de Buildroot avec {{file:board/osyr/genimage.cfg}} :

- La partition de démarrage contient le GRUB de Buildroot pour UEFI, le noyau `bzImage`, et le `grub.cfg` d'OSYR avec `@ROOT@` remplacé par `PARTUUID=a105a105-02` (la signature du disque plus la partition 2). Le `grub.cfg` est écrit en **deux endroits**, `/boot/grub/` pour le BIOS et `/EFI/BOOT/` pour l'UEFI : avec seulement celui de Buildroot, l'UEFI donnait un écran noir.
- `genimage.cfg` fabrique une seule image disque qui démarre en BIOS comme en UEFI (hybride) : le premier secteur de GRUB (ses 440 premiers octets seulement, pour ne toucher ni la signature du disque ni la table de partitions), puis le noyau de GRUB dans l'espace avant la première partition, une partition FAT de 64 Mo `OSYR_EFI` (type 0xEF) à 1 Mo, et la racine ext4 en partition 2.

Le résultat est `build/output/images/osyr.img`. Ce que fait `grub.cfg` au démarrage est dans [[boot-and-slots]]. Publier l'image et la signer est un autre travail ([[updates]]) ; de même pour l'appliance VirtualBox, que fabrique `scripts/publish.sh`.

:::why
Tout ce qui peut être vérifié pendant la construction y est vérifié, et la construction s'arrête. Une image fausse de façon silencieuse (pas de recherche en texte intégral, pas de son, une ancienne copie d'une bibliothèque) coûte bien plus cher à trouver sur un ordinateur qu'à rejeter ici. La plupart des vérifications de `post-build.sh` portent un commentaire avec l'échec qui les a causées.
:::
