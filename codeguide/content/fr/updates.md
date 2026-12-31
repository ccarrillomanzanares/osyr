---
id: updates
title: Les mises à jour : code signé et nouvelles images système
short: Mises à jour
summary: Comment une nouvelle version arrive sur un ordinateur : des tags git signés pour le code, un manifeste signé pour l'image, la copie fichier par fichier dans l'autre emplacement, le démarrage à l'essai et le retour en arrière.
commit: be28ecde
---

## Pourquoi cette pièce existe {#why}

OSYR n'a pas de gestionnaire de paquets ([[the-box]]). Un ordinateur reçoit une nouvelle version de deux façons, toutes deux lancées par `osyr update` :

- **Le code** : les scripts, réglages et fichiers Python du dossier de surcouche de l'image (`board/osyr/rootfs-overlay`). Ils
  sont récupérés dans le dépôt git du projet et copiés par-dessus le système en marche, en général sans redémarrage. C'est
  `osyr update code`.
- **L'image** : un système entièrement nouveau, écrit dans *l'autre* emplacement système (A ou B, voir [[boot-and-slots]]) pendant que
  l'actuel continue de tourner. L'ordinateur le démarre une fois, à l'essai, et ne le garde que s'il fonctionne. C'est
  `osyr update image`. Cela n'existe que pour un OSYR installé sur un disque ; la clé USB n'a qu'un emplacement.

Trois problèmes façonnent le code :

1. **La confiance.** Un ordinateur ne doit jamais installer quelque chose que le projet n'a pas fait. Chaque version est signée avec une clé qui
   n'est pas sur le serveur de compilation, et l'ordinateur vérifie la signature avec des clés qu'il a déjà.
2. **Une mauvaise version ne doit pas laisser l'ordinateur mort.** L'ancien système reste intact jusqu'à ce que le nouveau ait prouvé
   qu'il fonctionne, et le retour en arrière est automatique.
3. **Les personnes et les mots de passe.** Depuis la v0.60, plusieurs personnes partagent un ordinateur, et chaque emplacement garde sa propre copie des
   fichiers de comptes. Une mise à jour ne doit pas perdre une personne ajoutée, ni un mot de passe changé, sur l'autre emplacement.

Les deux parcours suivent une mise à jour dans le temps : [[when-an-update-arrives]] et [[when-power-fails-during-update]].

## Les commandes {#commands}

Elles sont enregistrées par `register` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#register}} (celles de
l'image par `register` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#register}}). Presque toutes demandent
root ; dans la conversation de l'assistant, la personne tape `/update`.

| Commande | Ce qu'elle fait |
| --- | --- |
| `osyr update apply` | celle à retenir : sur un disque installé, une version entièrement nouvelle s'il y en a une (`image_apply`), sinon le code (`code_apply`) ; voir `update_apply` |
| `osyr update undo` | annule la dernière mise à jour : une mise à jour du code s'il en existe une sauvegarde, sinon celle de l'image (`update_undo`) |
| `osyr update code check\|apply\|rollback\|notify` | la mise à jour du code, par étapes |
| `osyr update image check\|apply\|rollback\|status\|keep` | la mise à jour de l'image, par étapes ; `keep` garde une nouvelle version qui n'a pas été gardée à son premier démarrage |
| `osyr update image confirm\|rearm\|notice\|fallback\|accounts` | pas pour les personnes : lancées par des unités systemd et le bureau (ci-dessous) |
| `osyr update browser status\|notice` | la version du navigateur et si elle est vieille ; le navigateur lui-même arrive avec l'image : [[the-box#other-browser]] |

`apply` et `rollback` demandent d'abord : « y/N » dans un terminal. Appelées avec `--json` (comme le fait l'assistant), elles répondent
`CONFIRM_REQUIRED` avec un court jeton, et la commande est relancée avec `--confirm TOKEN`. Le jeton est une empreinte de ce qui
va se passer, donc il ne peut pas confirmer autre chose (`token_for` dans les deux fichiers).

Chaque commande `update` est enveloppée par `logged` dans `update.py` : les échecs, les plantages, les refus qui veulent seulement dire « pas maintenant » et
chaque `apply` réussi vont, sous forme d'une ligne JSON, dans `/home/.osyr-update.log` et dans le journal (`log_event`). `/home` est
partagé par les deux emplacements, donc le journal survit au retour en arrière ; `osyr-diag` envoie ses dernières lignes ([[diagnostics]]).

## Qui est de confiance : clés et signatures {#trust}

Trois petits fichiers dans `/etc/osyr/` décident qui peut signer et d'où viennent les versions :

- {{file:board/osyr/rootfs-overlay/etc/osyr/update-signers}} : les clés publiques qui peuvent signer, au format « allowed signers »
  de `ssh-keygen`, chacune avec ses `namespaces` : `git` pour les tags signés, `osyr-image` pour les manifestes d'image.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update-revoked}} : les clés retirées ; rien de ce qu'elles ont signé n'est accepté. La clé
  qui a signé jusqu'à la v0.40.0 y figure.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update.conf}} : d'où viennent les versions (`REPO`, `BRANCH`, `IMAGE_URL`),
  le canal (`release`, par défaut, ou `main`, non signé et réservé au développement) et `AUTO_CHECK`. On peut ajouter `FILE_UPDATE=no`
  pour éteindre la mise à jour fichier par fichier.

Une adresse dans `update.conf` doit commencer par `https://` sauf si le système est un système de test (`https_only` ; un système de test
a le fichier `/etc/osyr/testing`, qu'aucune version ne livre).

:::note
Ces trois fichiers ne sont **jamais repris de l'ancien système** lors d'une mise à jour de l'image (`NOT_KEPT` dans `image.py`) :
sinon la copie modifiée d'une personne garderait pour toujours de confiance une clé retirée. Seuls les choix oui/non `AUTO_CHECK` et
`FILE_UPDATE` de `update.conf` restent (`CONF_KEPT`, `update_conf`). Une mise à jour du code traite les deux premiers fichiers de la même façon
(`TRUST` dans `update.py`).
:::

### Les tags signés : le code {#code-trust}

`osyr update code` récupère le dépôt dans `/var/lib/osyr/src` avec git et appelle
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#verified_tag}}. Il prend le tag `v*` le plus haut qui a une
signature valide d'une clé de `update-signers` (`git verify-tag`, avec la liste des clés retirées) et qui porte son propre nom
*à l'intérieur* du texte signé (`tag_inside` ; un tag signé servi sous un autre nom est ignoré). Ce tag ne doit pas être
signé avant la version appliquée en dernier, ni daté de plus d'un jour (`CLOCK_MARGIN`) après l'horloge de l'ordinateur ;
sinon la mise à jour est refusée.

Le nom et la date de la version appliquée en dernier sont gardés dans `/var/lib/osyr/release` (`record_release`). C'est un plancher :
une ancienne version signée proposée de nouveau est refusée (`NoRelease`) ; un plancher postérieur à l'horloge est expliqué par
`floor_problem`.

### Le manifeste signé : l'image {#image-trust}

Une image est décrite par un petit fichier texte, `osyr.img.xz.manifest`, avec sa signature (`.manifest.sig`). `latest`
télécharge les deux et {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#verify}} vérifie la signature avec
`ssh-keygen -Y verify` dans le namespace `osyr-image`. Le manifeste contient la version, le commit et le sha256 de l'image
compressée, de la partition racine qu'elle contient et (pour la mise à jour fichier par fichier) de la liste des fichiers. Une racine n'est
jamais gardée si ce qui a été écrit ne correspond pas à l'empreinte signée.

Le manifeste a aussi une date `EXPIRES`, 90 jours après sa fabrication (`--days` dans `image-manifest.py`). Un ordinateur refuse
un manifeste expiré (`expired`) : sans date, un serveur pourrait montrer pour toujours la même ancienne version signée. L'horloge
n'est pas crue seule : `today` prend la plus récente entre l'horloge, la date de compilation de l'image en marche et la date de la
version appliquée en dernier.

La version ne recule jamais : `is_newer` demande à git si le nouveau commit descend de celui qui est installé. Les images compilées
avant le redémarrage de l'historique du dépôt le 12 nov 2026 sont comparées par la date.

## Mises à jour du code : fusion à trois voies {#code}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_apply}} copie les fichiers de la surcouche qui ont changé. La
personne en a peut-être modifié certains, donc pour chaque fichier `plan` compare la **base** (le commit installé), la **nouvelle** version (la version publiée)
et l'**actuelle** (le fichier sur le disque) :

| Situation | Résultat |
| --- | --- |
| seule la version publiée l'a changé | le nouveau fichier est installé |
| seule la personne l'a changé | il est gardé |
| les deux l'ont changé | le fichier de la personne est gardé, le nouveau est laissé à côté sous le nom `<file>.osyr-new` ; mais pour `update-signers` et `update-revoked` le nouveau l'emporte |
| la version publiée l'a supprimé | supprimé s'il est intact, gardé si la personne l'a changé |

Avant de toucher à quoi que ce soit, les anciens fichiers sont copiés dans `/var/lib/osyr/updates/<date>/` avec un `manifest.json` ;
`code_rollback` les remet tels qu'ils étaient (propriétaire, mode, liens). Les fichiers sont écrits sous un nom temporaire puis déplacés à
leur place (`write_file`), si bien qu'un script n'est jamais à moitié écrit. Le commit auquel est le code, `/var/lib/osyr/code-commit`
(`CURRENT`), est remplacé de la même façon par `write_current`, vidé sur le disque avec son dossier, si bien qu'une coupure de courant laisse
l'ancien commit ou le nouveau, jamais un fichier vide. Rien sous `home/` n'est lu ni écrit : root ne travaille jamais dans
le dossier d'une personne (`USER_AREA`). Les changements qui demandent une nouvelle image (noyau, `package/`, la [[glossary#defconfig|defconfig]]) sont seulement listés
(`IMAGE_PATHS`; le script de signature de la version en fait partie).

Ensuite `go_live` demande à {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py#plan}} ce qui doit se passer pour qu'aucun
redémarrage ne soit nécessaire :

- la plupart des commandes, bibliothèques et réglages sont lus à chaque usage : rien à faire ;
- certains services sont redémarrés (`SERVICE_FILES` : le modèle, le pare-feu, les services d'alimentation...) ;
- des parties de la session ([[glossary#sway|sway]], la barre, le verrouillage au repos, les notifications, la conversation) sont écrites dans `/run/osyr/session-reload`,
  et la conversation les relance quand elle revient de `/update` (`SESSION_FILES`) ;
- tout ce qui est lu au démarrage (`REBOOT_PREFIXES`) **et tout fichier qu'il ne connaît pas** demande un redémarrage, le choix sûr par défaut.

## Mises à jour de l'image : l'autre emplacement {#image}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_apply}} est long parce que chaque étape est un endroit où le courant
peut être coupé ([[when-power-fails-during-update]]). En bref :

1. `image_check` : télécharger et vérifier le manifeste, comparer les versions, dire quelle quantité serait téléchargée.
2. Sur une machine avec des dossiers personnels chiffrés, refuser une version inférieure à 0.60, qui ne peut pas les ouvrir (`homekey_gap`). Une fois
   l'emplacement écrit, la même vérification y cherche `osyr-homekey`, le module [[glossary#pam|PAM]] et les options [[glossary#fscrypt|fscrypt]] du noyau.
3. Refuser quand un essai n'est pas terminé (`boot_pending`, voir [[updates#refusals]]).
4. Demander à la personne. Puis prendre le verrou de l'emplacement et, dans `_apply_to_slot`, fusionner les changements de comptes de l'autre emplacement dans ce
   système ([[updates#accounts-merge]]) et **effacer l'enregistrement d'essai**.
5. Construire le nouveau système dans l'autre emplacement, fichier par fichier ou à partir de l'image entière (ci-dessous).
6. Y déplacer l'état du système (`migrate`), amener son code à la dernière version signée (`sync_code`), activer
   les services A/B (`enable_units`).
7. Enfin, `set_boot` écrit les fichiers de [[glossary#grub|GRUB]] et `write_trial` enregistre que le nouveau système est à l'essai.

Pendant qu'elle s'exécute, le fichier `/run/osyr/no-idle` existe, si bien que l'ordinateur ne se met pas en veille.

### Fichier par fichier {#file-by-file}

Si le manifeste nomme une liste de fichiers (`has_files` ; éteint avec `FILE_UPDATE=no`), le nouveau système est construit à partir du
système en marche. La liste est faite à la publication par {{file:scripts/image-files.py#build}} : une ligne par entrée de la racine
de l'image avec tous ses attributs et son sha256, et un *objet* compressé par contenu de fichier différent (les gros modèles
n'en ont pas : ils sont copiés depuis le système en marche). Le sha256 de la liste est dans le manifeste signé, si bien que chaque octet et
chaque attribut est couvert par la signature de la version.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#files_update}} vérifie que le nouveau système tient dans l'emplacement,
y fabrique un système de fichiers ext4 tout neuf (`mkfs.ext4`), et `fill_tree` parcourt la liste : un fichier dont le sha256 correspond à celui du
système en marche est copié (`copy_verified`) ; les autres sont téléchargés comme objets (`fetch_objects`, avec `curl -q`, qui ne lit aucun `.curlrc` du dossier personnel, dans
`/home/.osyr-update-objects`) et dépaquetés (`unpack_object`), chacun vérifié par son sha256. Ensuite l'emplacement est monté
de nouveau en **lecture seule** et `verify_tree` vérifie chaque entrée par rapport à la liste (type, mode, propriétaire, heure, liens, attributs,
contenu) et qu'il n'y a rien d'autre.

Quand peu de choses ont changé, seuls quelques mégaoctets sont téléchargés. Si les objets nécessaires dépassaient la moitié de tout le
téléchargement (`files_limit`), ou plus de 2 000 objets (`MAX_OBJECTS`), l'image entière est utilisée à la place : une seule requête
reprenable, vérifiée comme une seule empreinte. La même chose arrive à la moindre erreur : `_apply_to_slot` journalise un événement `fallback` et continue
avec l'image entière.

### L'image entière {#whole-image}

`download` récupère l'image dans `/home/.osyr-update`, reprend si la connexion est coupée, et vérifie la taille et le sha256. Quand
cet ordinateur a déjà les modèles de la nouvelle version, il récupère le plus petit `osyr-update.img.xz` (la racine sans les
modèles) et y copie ses propres modèles (`plan`, `copy_models`). `write_root` envoie la partition racine en flux dans l'autre
emplacement, en calculant l'empreinte au fil de l'eau, et compare avec `ROOT_SHA256`. Puis `e2fsck`, un nouvel UUID aléatoire (`tune2fs -U random` :
GRUB trouve la racine par son UUID, et la clé USB a le même) et `resize2fs`.

### Déplacer l'état {#migrate}

La nouvelle racine est une image propre. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#migrate}} y copie
ce qui fait que cet ordinateur est *cet* ordinateur : langue, nom de machine, identifiant de machine, fuseau horaire, clés d'hôte SSH, données
wifi et Bluetooth, crontabs et quelques autres (`COPY_FILES`, `COPY_DIRS` ; pas `/etc/subuid` et `/etc/subgid`, que la fusion des
comptes transporte, ni `/etc/login.defs`, où la copie propre de la nouvelle image est la bonne), le clone du dépôt du code, les fichiers modifiés de la personne
dans `/etc/osyr` (`merge_osyr_conf`, une [[glossary#three-way-merge|fusion à trois voies]] comme ci-dessus), le plancher de `/var/lib/osyr/release`, et la ligne
`/home` de `fstab`, avec `nosuid,nodev` ajouté (`home_line`). Le prompt enregistré du modèle n'est repris que quand il y a au
plus une personne ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#carry_llama_slot}}) : le prompt entier le plus récent (`prefix-...`) et la tête la plus récente
(`head-...`, le début du prompt avant le premier outil d'application). La tête part aussi seule : depuis la v0.73.0 la lecture anticipée enregistre d'abord la tête, et un ordinateur lent peut n'avoir que la tête. Chacun passe par `carry_one` : seulement un fichier du numéro de la
personne unique, ouvert sans suivre les liens (`open_newest_slot`, parce que le compte du modèle pourrait mettre des liens dans ce dossier), copié sous un nom
temporaire puis renommé, et seulement s'il reste de la place. Un échec est dit et la mise à jour continue : ce n'est qu'un cache ([[model-server#saved-prompts]]). Les endroits qui vivent sur le disque personnel chiffré ne sont pas copiés en clair
(`privstate`, voir [[people-and-homes]]). Les comptes sont aussi fusionnés (ci-dessous).

## Essai, conservation et retour en arrière {#trial}

GRUB lit deux réglages dans `/osyr/grub/grubenv` sur la partition de démarrage ([[boot-and-slots]] ; le script GRUB est
écrit par {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}) :

- `slot` est le bon système, celui qui démarre toujours ;
- `try` veut dire « démarre cet autre une fois ». GRUB l'efface en le démarrant.

Après un `apply` réussi, `slot` est encore l'ancien système et `try` est le nouveau. Le nouveau démarre donc **une fois**. Si
quoi que ce soit se passe mal, le démarrage suivant est celui de l'ancien, sans que personne ne fasse rien.

**Confirmer.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}} lance
`osyr update image confirm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_confirm}}) à chaque
démarrage d'un système installé. Lors d'un démarrage à l'essai, il écrit `slot=<this one>` dans [[glossary#grubenv|grubenv]], mais seulement après que `healthy` l'a
dit : quelqu'un s'est connecté sur [[glossary#tty1|tty1]], sway répond sur sa prise et le service du modèle n'a pas échoué, les deux pendant 45 secondes
d'affilée (`STABLE`), dans les 300 secondes (`HEALTH_WAIT`) qui suivent la connexion. Jusqu'à la connexion, il attend aussi longtemps qu'il le faut,
parce qu'un disque sans chiffrement demande le mot de passe sur tty1 ; une déconnexion pendant la vérification le fait attendre de nouveau une connexion. Atteindre la cible multi-utilisateur ne suffit pas : avec une pile
graphique cassée, elle est atteinte quand même, sur une console texte. Si le nouveau système n'est pas sain, confirm enregistre
`unkept` avec la raison, prévient un administrateur à l'écran et laisse grubenv tel quel : le redémarrage suivant revient en arrière. Quand la vérification est finie, l'unité démarre `osyr-old-firefox.service`. Si cette version est celle qui est gardée, ce service supprime la
copie du navigateur que les versions v0.69.0 à v0.76.0 avaient téléchargée ([[the-box#other-browser]]).

**Un arrêt ordonné pendant la vérification.** Une personne peut éteindre l'ordinateur alors que la nouvelle version est encore en cours de vérification,
et ce n'est pas une vérification ratée. {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service}} ne fait rien quand il démarre, mais son `ExecStop`
lance `osyr update image rearm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_rearm}}) quand l'arrêt le stoppe. L'unité est ordonnée pour s'arrêter avant
`osyr-boot-ok` et le service du modèle. Sous le verrou, `rearm` écrit de nouveau `try` (grubenv d'abord, puis l'enregistrement comme `pending`)
seulement si tout ceci est vrai : l'enregistrement est celui de ce système, encore `waiting` et sans problème ; une tâche d'arrêt est en file
(`shutting_down` : un redémarrage par `kexec` ne lit jamais `try`, donc ce n'en est pas un) ; confirm n'a laissé aucune marque d'échec
(`FAILING`, `/run/osyr-image-failing`, écrite quand le bureau ou le modèle échoue après `FAIL_GRACE` secondes) et le modèle fonctionne ; et l'enregistrement compte
moins de `MAX_STARTS` (3) démarrages (confirm ajoute un à `starts` à chaque démarrage). Une nouvelle version coûte donc au plus trois
démarrages. Un blocage, un plantage ou une coupure de courant n'exécute jamais l'unité : `try` a été effacé par GRUB, et la version précédente démarre comme avant.
Une vérification ratée, un keep et un rollback l'emportent sur un réarmement : confirm retire de nouveau `try` (`_disarm`) quand la vérification échoue, et
un confirm d'un essai déjà raté n'en commence jamais un nouveau. Pendant la vérification, la personne reçoit une notification
(`CHECKING`, une fois par démarrage), et une autre quand la version est gardée (`KEPT`).

**L'enregistrement.** `/home/.osyr-image-trial` (`TRIAL`) est un petit fichier JSON que les deux emplacements voient. Il nomme l'emplacement à l'essai,
le commit de son image, le nombre de démarrages (`starts`) et un état : `pending` (armé), `waiting` (le démarrage à l'essai attend la connexion) ou `unkept` (avec la
raison). Chaque enregistrement a un identifiant aléatoire, et confirm n'écrit que tant que l'enregistrement est encore le sien (`still`). Quand l'ancien
système revient après un essai raté, son confirm marque l'enregistrement `unkept` (`NO_START` ou `LATE`), et au démarrage
du bureau `osyr update image notice` affiche une notification jusqu'à ce qu'elle soit fermée (`image_notice`).

**Mode d'urgence.** Si le système à l'essai tombe en mode d'urgence, un complément d'`emergency.service` lance
`osyr update image fallback`, qui attend 10 secondes et redémarre sur le système précédent.

**Garder et revenir en arrière.** `image_keep` sur le nouveau système écrit `slot` tout de suite ; depuis l'ancien système, il fusionne les comptes,
déplace de nouveau l'état dans le nouvel emplacement et arme un autre essai. `image_rollback` refait de l'autre emplacement le bon
système, avec l'état actuel déplacé dedans ; si cet emplacement contient une nouvelle version à l'essai, il fait ce que fait keep à la place,
si bien que la vérification n'est pas sautée. `apply` et `rollback` refusent un système qui ne peut pas ouvrir les dossiers personnels des gens
(`UPDATE_IMAGE_NO_HOMES`).

### Refus et verrous {#refusals}

`apply` ne change jamais ce que la personne ou le système a réglé pour le prochain démarrage, et n'écrit jamais l'emplacement que GRUB démarrera
ensuite :

| Code | Quand | Que faire |
| --- | --- | --- |
| `UPDATE_IMAGE_TRIAL` | le système en marche est une nouvelle version pas encore gardée (encore en vérification, ou `unkept`) | attendre, la garder, ou revenir en arrière |
| `UPDATE_IMAGE_RESTART_FIRST` | un keep ou un rollback est armé dans grubenv et l'ordinateur n'a pas redémarré | redémarrer, puis mettre à jour |
| `UPDATE_IMAGE_BUSY` | `keep` ou `rollback` : un autre apply, keep ou rollback tient l'autre emplacement. `apply` : cet emplacement est monté | attendre et relancer |

Les deux premiers sont journalisés comme « plus tard », pas comme des échecs (`LATER`). Un enregistrement d'essai resté d'un système que grubenv
démarre déjà (le courant a été coupé juste après confirm) est retiré par `settled_trial`, si bien qu'il ne peut pas refuser toutes les mises à jour pour toujours.

Deux fichiers de verrou séparent les commandes : `/run/osyr-update.lock` (`LOCK`, courtes étapes sur l'enregistrement d'essai et grubenv)
et `/run/osyr-update-slot.lock` (`SLOT_LOCK`, tenu pendant que l'autre emplacement est lu, écrit ou fusionné). Un second
`apply` l'attend ; `keep` et `rollback` refusent tout de suite. Celui qui change des comptes essaie les deux verrous pendant 5
secondes au plus (`other_slot_free`) ; s'ils sont occupés, le changement reste sous forme de note et la mise à jour le reprend quand ils sont libérés
(`accounts_later`).

## Les comptes : la fusion entre emplacements {#accounts-merge}

Chaque emplacement a ses propres `/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/gshadow`, `/etc/subuid` et `/etc/subgid`. Les
dossiers personnels des gens et leurs fichiers de clé sont sur `/home`, partagé. Donc quand l'ordinateur démarre l'autre emplacement, cet emplacement doit
connaître les mêmes personnes ([[people-and-homes#both-slots]]). Les règles sont dans `merge_accounts` dans `image.py` ; le côté
écriture est `accounts_note` et `accounts_carry` dans `people.py` :

- **Une personne présente d'un seul côté est ajoutée** à l'autre. Une personne présente des deux côtés prend la ligne du côté jugé plus récent.
- **Les personnes supprimées restent supprimées.** Une fusion ne fait qu'ajouter, donc une suppression est transportée comme une étape à part (`drop_account`, avec l'uid de la
  personne, pour qu'une nouvelle personne du même nom ne soit pas touchée).
- **Administrateurs.** Dans `wheel` et `osyr-people` (`MANAGED_GROUPS`), l'appartenance du côté le plus récent remplace celle de l'autre
  pour chaque personne qu'il a, si bien que retirer quelqu'un des administrateurs tient sur les deux emplacements. Si les deux emplacements ont changé depuis leur
  dernier accord (les deux portent la marque périmée), une personne ne reste dans ces groupes que si les deux côtés le disent, sauf si cela ne laisse
  aucun administrateur du tout (`_admins_left`).
- **Mots de passe.** Dans ce cas où les deux ont changé, la ligne shadow changée en dernier l'emporte ; le même jour, le côté qui s'est exécuté le plus
  récemment (`_newer_password`).
- **Le compte d'usine.** L'image livre la personne de la clé, `osyr`, avec le mot de passe d'usine. Si le système dont on fusionne a des personnes mais pas ce
  compte, la copie du nouvel emplacement est supprimée (`drop_stick_user`), si bien qu'une mise à jour ne ramène jamais
  un mot de passe connu.
- **Les plages d'identifiants subordonnés** (utilisées par les conteneurs sans root) sont fusionnées sauf si elles chevauchent celles d'une autre personne
  (`merge_subids`). Une personne peut avoir plusieurs plages (`usermod --add-subuids` en donne une seconde) : toutes sont reportées (`_subid_lines` lit les fichiers comme des listes de lignes, et `_write_table` accepte une simple liste pour eux) ; une plage qui chevauche celle d'une autre personne est laissée et le nom est signalé, tandis que les autres plages de la personne passent, et les lignes des autres noms dans la destination restent telles quelles.

**Écrire d'abord.** Chaque changement de compte est d'abord noté dans `/home/.osyr-accounts/pending` (`pending_add` ; dossier de
root, mode 0700, ajouté à la fin et synchronisé, et seulement tant que `/home` est monté), puis fait, puis transporté vers l'autre emplacement :
cet emplacement reçoit la marque `/var/lib/osyr/accounts-stale` (`mark_stale`) et les personnes supprimées y sont retirées. La note
n'est effacée que quand le transport est fini (`pending_take`, `pending_done`). À chaque démarrage, si la marque ou une note existe,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} lance `osyr update image accounts`
(`image_accounts`) avant toute connexion. `apply`, `keep` et `rollback` font d'abord la même fusion, avant d'écrire l'autre
emplacement.

**Écrire les fichiers.** Chaque fichier de comptes est remplacé en entier par `_write_table` : un nouveau fichier (jamais à travers un lien),
écrit et vidé sur le disque (`fsync`), renommé par-dessus l'ancien, puis le dossier vidé. Les fichiers sont écrits
dans un ordre fixe, `ACCOUNT_FILES` : les plages subordonnées d'abord (`merge_subids`), puis `shadow`, `gshadow`, `group`,
et `passwd` **en dernier**. Un nom n'existe pour la connexion que par sa ligne `passwd`, donc une coupure avant le dernier
renommage laisse le système tel qu'il était pour se connecter, plus au plus des lignes que personne ne peut utiliser ; et une fusion répétée voit encore
le `passwd` de la destination tel qu'il était et décide la même chose. `drop_account` utilise le même ordre. La marque périmée et les
notes ne sont retirées qu'après la fusion, si bien qu'une fusion interrompue par une coupure de courant se relance au démarrage suivant.

:::note
Avant le correctif de la v0.60.0, l'ordre était `passwd` d'abord, sans `fsync`, et une coupure pouvait laisser une personne tout juste ajoutée dans
`passwd` mais pas dans `shadow`. `merge_accounts` répare cela aussi : une personne que les deux côtés ont avec le même uid et le même
groupe, absente du `shadow` de la destination mais présente dans celui de la source (`half`), est traitée comme ajoutée (le
mot de passe de la source, son propre groupe et ses appartenances), et le groupe propre d'une personne trouvé sans sa ligne `gshadow` la retrouve.
:::

## Publier : comment une version est faite {#publishing}

Cette partie s'exécute sur le serveur de compilation et sur l'ordinateur du propriétaire, pas sur les ordinateurs.

1. **Compiler.** `make` construit `osyr.img`, à partir d'un commit propre. La version a besoin d'une entrée dans `web/changelog.html`.
2. **Première exécution : `scripts/publish.sh img vX.Y.Z`.** Elle pousse `main` (le script de signature récupère le commit sur
   GitHub), compresse l'image, et {{file:scripts/image-manifest.py}} écrit le manifeste (le sha256 de tout,
   `EXPIRES`) et la petite image de mise à jour sans modèles ; avec `OSYR_FILE_UPDATE=1` elle fait aussi la liste des fichiers et
   les objets (`files_build`, qui appelle `scripts/image-files.py`). La clé **n'est pas** sur le serveur : le manifeste est
   écrit *non signé* ; le script note la version qui attend (version, commit et sha256 du manifeste) dans
   `build/pending-release`, affiche quoi lancer et s'arrête.
3. **Signature, sur l'ordinateur du propriétaire.** Sur un ordinateur sous OSYR, le propriétaire lance `osyr release sign` : l'image contient
   le script ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/release.py}} le lance, seulement pour une personne
   devant un terminal ; l'assistant ne le peut pas). Ailleurs, c'est `sh sign-release.sh`. Sans argument, le script lit cette note sur le serveur (trois
   lignes, chacune vérifiée pour sa forme exacte) ; les valeurs peuvent aussi être écrites à la main. La clé est cherchée
   dans `~/.ssh` (`OSYR_KEY` choisit un autre chemin). {{file:scripts/sign-release.sh}} récupère ensuite le commit sur GitHub, le montre et
   demande. Il signe le tag `vX.Y.Z` (avec « OSYR vX.Y.Z » et le sha256 de l'image à l'intérieur) et le manifeste, vérifie les deux
   par rapport aux `update-signers` de ce même commit, et seulement alors les envoie au serveur.
4. **Seconde exécution, la même commande.** (Les deux exécutions de `img`, `vbox` et `hyperv` demandent d'abord à `scripts/weekly-guard.py`
   si la construction hebdomadaire tient le dossier de construction, et s'arrêtent si c'est le cas : [[build-and-image#weekly]] ; un script du projet, pas dans l'image.) Elle pousse `main` et le tag, vérifie la signature du manifeste et que le tag
   nomme le sha256 de cette image, puis publie l'image de mise à jour, l'image, la liste et les objets, et le manifeste
   **en dernier** (celui qui le lit trouve déjà ce qu'il nomme), en vérifiant de l'extérieur que le site web sert les mêmes
   octets. Une fois la signature bonne, elle retire `build/pending-release`. `scripts/publish.sh vbox` fabrique ensuite le `.ova` de VirtualBox. `scripts/publish.sh hyperv` fabrique de la même façon `osyr.vhdx.zip` (expérimental, non essayé sur Hyper-V) : un VHDX dynamique de 32 GiB, vérifié avec `qemu-img` et démarré dans QEMU en BIOS et en UEFI, puis mis dans un zip. Avant les images, elle publie le paquet du navigateur (`browser_publish`, dans `releases/browser/`), pour que
   le code publié puisse être construit ; les deux exécutions vérifient d'abord que le paquet est là et que c'est celui que fixe le commit de
   l'image (`browser_check`).
5. **Pas de nouvelle version en 90 jours ?** {{file:scripts/renew-manifest.sh}} fait le même manifeste avec un `EXPIRES` plus tardif,
   signé de la même façon (`sign-release.sh renew`).

{{file:scripts/render-web.py}} remplit les modèles du site web avec ce qui est publié, et {{file:scripts/make-og.py}}
fabrique l'image d'aperçu que montrent les réseaux sociaux.
{{file:scripts/publish-prune.sh}} retire de `build/` ce qu'une publication laisse derrière elle, et seulement des fichiers que le
site sert déjà octet pour octet (ou de plus anciens). {{file:scripts/release.sh}} signait des tags avec une clé sur le serveur
jusqu'à la v0.40.0 et n'est plus utilisé depuis la v0.41.0.

Les pages qu'il remplit sont au nombre de six : la page d'accueil, à propos, résultats (la comparaison mesurée du modèle avec un plus grand), l'aide, le journal des changements et les téléchargements ; `publish.sh` copie les mêmes six.

:::why
La clé de publication ne touche jamais le serveur de compilation, si bien que quelqu'un qui s'y serait introduit pourrait construire une image mais pas en signer une.
L'ordinateur vérifie encore deux fois : le manifeste doit nommer l'empreinte de ce qu'il télécharge, et la liste signée doit correspondre à
chaque fichier qu'il écrit.
:::

## La vérification quotidienne {#check}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} démarre
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service}} 15 minutes après le démarrage, puis chaque jour
(`Persistent=true`, si bien qu'un ordinateur éteint rattrape son retard ; jusqu'à 30 minutes de délai aléatoire). Le service lance
`osyr update code notify` (`code_notify`) en root, avec des limites systemd, et **n'installe rien**. Si `AUTO_CHECK=yes`,
il cherche une nouvelle image (disque installé), puis du nouveau code, et prévient un administrateur une fois par version
(`notify_once`, retenu dans `/var/lib/osyr/update-notified` ; `send_to_admin` dans `notify.py` garde la notification pour le
prochain administrateur qui se connecte si aucun n'est à l'écran). Pas de réseau : on saute en silence. `osyr sys fix` peut mettre la vérification en pause
jusqu'à 24 heures ([[diagnostics]]).

## Ce que cela ne fait pas {#limits}

- Rien ne s'installe tout seul : une personne dit toujours oui.
- Une mise à jour du code ne peut pas changer le noyau ni le chargeur de démarrage d'un système en marche : ils arrivent avec une image.
- Sur le canal `main`, aucune signature n'est vérifiée, et la question le dit à chaque fois.
- Le code de mise à jour s'exécute en root et fait confiance au tag signé ; il ne peut pas protéger contre une clé de signature volée
  et pas encore retirée.
