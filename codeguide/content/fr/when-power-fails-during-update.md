---
id: when-power-fails-during-update
title: Ce qui se passe quand le courant est coupé pendant une mise à jour
summary: Pourquoi une coupure à n'importe quel moment d'une mise à jour laisse un ordinateur qui démarre : ce qui a été écrit où, et ce que fait le démarrage suivant.
commit: 7da7a167109e
---

La batterie d'un portable peut se vider, ou quelqu'un peut débrancher la prise, à n'importe quelle seconde d'une mise à jour de l'image. Ce parcours reprend
la mise à jour de [[when-an-update-arrives]] dans le même ordre, et à chaque étape dit ce qu'il y a sur le disque et
ce que fait le démarrage suivant. Les noms en gras sont les programmes qui agissent. Les pièces sont expliquées dans [[updates]].

## Trois règles qui rendent cela sûr {#rules}

- **Le système en marche n'est jamais écrit.** Une mise à jour n'écrit que l'*autre* emplacement (A ou B, [[boot-and-slots]]).
- **Un petit fichier décide du démarrage suivant.** [[glossary#grub|GRUB]] lit `/osyr/grub/grubenv` sur la partition de démarrage
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grubenv}}) : `slot` (le bon système) et `try` (démarre cet
  autre une fois). La mise à jour le change **en dernier**, et le nouveau système ne change `slot` qu'après avoir prouvé qu'il fonctionne.
  D'ici là, la valeur par défaut est l'ancien système.
- **Ce qui doit survivre est écrit d'avance et remplacé en entier.** Les notes, les enregistrements et les fichiers de comptes sont écrits
  dans un fichier temporaire puis renommés (`os.replace`), ou ajoutés à la fin et synchronisés (`fsync`), si bien qu'une coupure laisse l'ancien ou le
  nouveau, pas la moitié. La seule exception est `grubenv`, écrit sur place exprès : GRUB lui-même écrit par-dessus les blocs propres du fichier.

## Étape par étape {#stages}

1. **La question.** `image_check` et la question ne changent rien dans le système : elles écrivent un fichier de signature dans
   `/run` (vide après un redémarrage) et récupèrent le dépôt du code dans son clone, `/var/lib/osyr/src`, pour comparer
   les versions. *Coupure ici :* il ne s'est rien passé.
2. **Fusionner les changements de comptes dans le système en marche.** Si ce système est marqué périmé, ou si l'autre système a noté
   des changements jamais transportés ici, **image_accounts** fusionne les comptes de l'autre emplacement dans ce système (`merge_accounts`
   dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#merge_accounts}}). Il écrit `/etc/subuid` et
   `/etc/subgid`, puis `/etc/shadow`, `/etc/gshadow`, `/etc/group` et `/etc/passwd` **en dernier** (`ACCOUNT_FILES`), chacun
   dans un nouveau fichier temporaire vidé sur le disque (`fsync`), renommé par-dessus l'ancien, puis son dossier vidé
   (`_write_table`). La [[glossary#stale-mark|marque périmée]] (`/var/lib/osyr/accounts-stale`) et les notes ne sont retirées qu'après la fusion.
   *Coupure ici :* chaque fichier est l'ancien ou le nouveau, en entier. Tant que `passwd` n'est pas remplacé, personne de nouveau ne peut se connecter et
   personne ne manque, donc le système est comme il était pour la connexion ; les fichiers écrits avant la coupure contiennent au plus des lignes
   que personne ne peut encore utiliser (un mot de passe, un groupe ou une plage pour un nom que `passwd` n'a pas). La marque et les notes sont encore
   là, donc au démarrage suivant **osyr-accounts-merge.service** relance la fusion avant toute connexion
   ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}) ; il voit encore l'ancien `passwd`,
   donc il décide la même chose et finit le travail. Une fusion interrompue par une ancienne version, qui écrivait `passwd` d'abord, a pu
   laisser une personne dans `passwd` sans ligne `shadow` ; la fusion répétée trouve une telle personne (même uid et même groupe des
   deux côtés, pas de ligne `shadow` ici) et lui donne son mot de passe, son propre groupe et ses appartenances, comme pour une personne tout juste
   ajoutée ([[updates#accounts-merge]]). Cette réparation est testée dans `tests/image_cases.py`, pas sur une vraie coupure de courant.
3. **Effacer l'enregistrement d'essai.** `clear_trial` supprime `/home/.osyr-image-trial` sous le verrou. Cela arrive *avant* que
   l'autre emplacement soit touché, si bien que `keep` ne peut jamais armer un emplacement à moitié écrit. *Coupure ici :* aucun effet sur la façon dont l'ordinateur démarre.
4. **Écrire l'autre emplacement.** `mkfs.ext4`, puis les fichiers copiés et téléchargés (`fill_tree`), ou l'image entière
   écrite (`write_root`), puis `migrate`, `sync_code` et `enable_units`. Fichier par fichier, le nouveau système de fichiers est synchronisé (`sync`) et relu (`verify_tree`) avant l'
   étape suivante ; l'image entière est hachée pendant qu'elle est écrite et `fsync`ée. Cela prend des minutes et c'est le moment le plus probable d'une coupure. (Le prompt enregistré du modèle local est copié dans le nouveau système sous un nom temporaire puis renommé, donc une coupure laisse au plus un fichier temporaire égaré dans l'emplacement qui est de toute façon réécrit.) Le fichier `/run/osyr/no-idle` empêche l'ordinateur de se mettre en veille pendant ce temps.
   *Coupure ici :* l'autre emplacement est un système de fichiers à moitié écrit, mais `grubenv` n'a pas été touché : `slot` est le système en marche
   et `try` est vide, donc le démarrage suivant est le même système qu'avant. Deux choses sont perdues : la version précédente
   dans cet emplacement (tant que la mise à jour n'est pas relancée, `rollback` ne peut pas y revenir) et les minutes passées. Les téléchargements
   ne sont pas perdus : l'image entière reprend là où elle s'était arrêtée (`download`, avec `curl -C -`), et les fichiers modifiés déjà
   téléchargés dans `/home/.osyr-update-objects` sont gardés si leur taille est bonne (`fetch_objects`). Relancer la mise à jour
   réécrit l'emplacement depuis le début.
5. **Écrire les fichiers de GRUB.** `set_boot` écrit `grub.cfg` sous un nom temporaire et le renomme, puis écrit `grubenv`
   sur place (les mêmes 1 024 octets, `write_grubenv`, avec `fsync`) et lance `sync`. *Coupure avant l'écriture de `grubenv` :* comme à
   l'étape 4. *Coupure après :* `slot` est l'ancien système et `try` est le nouveau, ce qui est exactement l'état terminé ; l'
   enregistrement d'essai manque, mais le confirm du nouveau système fait le sien (étape 9). *Coupure au milieu de cette
   unique écriture :* les lignes `slot=` et `try=` sont dans les 40 premiers octets du fichier, dans son premier secteur de disque ; ce qu'un disque garde
   d'un secteur interrompu pendant l'écriture dépend du disque, et le code d'OSYR ne le vérifie pas. `grub.cfg` met `slot=a`
   et un `try` vide avant `load_env`, donc si GRUB ne peut pas lire le fichier du tout, ces valeurs restent (comportement de GRUB,
   non testé sur OSYR) : le système A démarre, qui peut être l'ancien système ou le nouveau.
6. **L'enregistrement d'essai.** `write_trial` écrit `/home/.osyr-image-trial` (fichier temporaire, renommage) avec l'état `pending`.
   *Coupure ici :* comme à l'étape 5.
7. **Attendre le redémarrage.** Rien ne change sur le disque. *Coupure ici :* le démarrage suivant est le démarrage à l'essai, qui est
   ce qu'aurait été le redémarrage.
8. **Le premier démarrage du nouveau système.** **GRUB** efface `try` et l'enregistre (`save_env`) *avant* de charger le noyau. Donc
   quoi qu'il arrive de mal à partir de là, le démarrage suivant est `slot`, l'ancien système. La ligne du noyau a `panic=10`, donc une
   panique du noyau redémarre après 10 secondes. Si GRUB ne peut pas charger le nouveau noyau, `fallback="1"` dans `grub.cfg` lui fait
   essayer l'entrée 1, le système précédent. Si le nouveau système atteint le mode d'urgence, `osyr update image fallback` redémarre
   après 10 secondes. *Coupure de courant ici :* l'ancien système démarre. Son **osyr-boot-ok.service** (`image_confirm`) voit
   l'enregistrement d'essai, le marque `unkept` avec la raison « the new version did not start » (la nouvelle version n'a pas démarré), et le journalise. Au démarrage du bureau,
   **osyr update image notice** l'affiche une fois. La notification ne peut pas distinguer une coupure de courant d'une mauvaise version ; la personne peut
   réessayer avec `osyr update image keep`.
9. **L'essai : attendre la connexion et le bureau.** `image_confirm` écrit l'enregistrement `waiting`.
   *Coupure de courant avant la connexion, ou avant que le bureau soit monté depuis 45 secondes :* le démarrage suivant est l'ancien système
   (`grubenv` dit encore `slot=<old>`), et son confirm marque l'enregistrement `unkept` avec « the computer was restarted before
   the new version could be checked » (l'ordinateur a été redémarré avant que la nouvelle version puisse être vérifiée) (`LATE` ; après plusieurs démarrages, « restarted N times »). *Un arrêt ordonné ici* est différent :
   **osyr-boot-rearm.service** lance `osyr update image rearm` pendant que le système s'arrête et arme de nouveau `try` (3 démarrages au plus en tout),
   sauf si la vérification échouait déjà, si bien que le démarrage suivant est de nouveau la nouvelle version ([[updates#trial]]). Une coupure de courant ne le lance jamais.
10. **La garder.** Quand le nouveau système est sain, confirm écrit `slot=<new>` dans `grubenv` (sur place, avec `fsync`),
    puis `SLOT=` dans `/etc/osyr/install.conf`, puis supprime l'enregistrement. *Coupure après l'écriture de `grubenv` :* le nouveau système
    est le bon. Si l'enregistrement est resté, `settled_trial` voit que `grubenv` démarre déjà ce système et
    n'arme rien, supprime l'enregistrement, et journalise `trial-record-cleared` ; sans cette règle, un enregistrement resté refuserait
    toute mise à jour ultérieure (`UPDATE_IMAGE_TRIAL`). `migrate` avait déjà écrit le bon `SLOT=` dans le `install.conf` du nouveau système,
    donc une coupure avant cette ligne ne perd rien.

## Quand la coupure tombe pendant un changement de compte {#accounts}

`osyr people add`, `remove`, `admin` et un changement de mot de passe touchent les fichiers de comptes de l'emplacement en marche, et l'autre
emplacement doit l'apprendre ([[people-and-homes#both-slots]]). Le code le rend sûr en écrivant d'avance :

1. **accounts_changing** (`people.py`) écrit une note dans `/home/.osyr-accounts/pending` (`pending_add` : ajout à la fin, `fsync`),
   *avant* de lancer `useradd`, `userdel`, `gpasswd` ou `chpasswd`. La note nomme l'emplacement qui a fait le changement et, pour
   une suppression, le nom et l'uid de la personne.
2. Après le changement, il le transporte : il monte l'autre emplacement, retire une personne supprimée de ses fichiers de comptes et y écrit
   la marque périmée (`accounts_carry`, `mark_stale`). La note passe d'abord dans `pending.taking` et n'est supprimée que
   quand le transport est terminé (`pending_take`, `pending_done`).
3. *Coupure n'importe où entre les deux :* la note est toujours sur `/home`, que les deux emplacements voient. Au démarrage suivant,
   **osyr-accounts-merge.service** (il ne s'exécute que si la marque périmée ou une note existe) lance `image_accounts` avant toute
   connexion. Des notes écrites par **l'autre** système veulent dire que celui-ci est le plus ancien : les comptes de l'autre emplacement sont fusionnés dans
   lui et les personnes qui y ont été supprimées sont retirées. Les notes écrites par ce système sont transportées vers l'autre emplacement.
4. Une note pour un changement qui n'a finalement pas eu lieu est inoffensive : l'autre emplacement fusionne les comptes de celui-ci, inchangés. Une
   suppression dont le `userdel` a échoué est transformée en simple note « périmé » (`pending_withdraw`) pour que personne de ceux qui sont encore là ne soit
   retiré.
5. Si la note ne peut pas être écrite (`/home` non monté, en lecture seule, plein), un changement qui retire quelque chose
   (`people remove`, retrait d'administrateur) est refusé avant que quoi que ce soit change ; les autres changements continuent et sont transportés depuis
   la mémoire.

Une mise à jour du *code* (`osyr update code apply`) est plus simple : elle sauvegarde les anciens fichiers, écrit chaque nouveau fichier sous un nom temporaire
puis le renomme, et écrit le nouveau commit en dernier (`write_current` : un fichier temporaire vidé sur le disque puis renommé, si bien que
le fichier du commit n'est jamais vide). Après une coupure, la même commande, relancée, finit les fichiers qui sont
encore anciens.

:::why
Une coupure ne peut laisser qu'un de trois disques : un où rien n'a changé, un où seul l'emplacement *inutilisé* est abîmé, ou
un où le nouveau système est armé pour un seul essai. Dans chacun, `grubenv` nomme encore l'ancien système comme celui où
revenir. Le prix est honnête : une coupure pendant l'étape 4 coûte la copie de la version précédente dans l'ancien emplacement, pas l'ordinateur.
:::
