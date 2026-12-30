---
id: when-an-update-arrives
title: Ce qui se passe quand une mise à jour arrive
summary: La vérification quotidienne, la notification, la signature et la copie dans l'autre emplacement, le démarrage à l'essai et la conservation de la nouvelle version ou le retour en arrière.
commit: be28ecde
---

Ce parcours suit une nouvelle **image système** (pas seulement du nouveau code) sur un OSYR installé sur un disque, du jour où le
projet la publie jusqu'à ce que l'ordinateur l'ait gardée. Les noms en gras sont les programmes qui agissent à chaque étape. Les
pièces sont expliquées dans [[updates]] ; ce qui se passe si le courant est coupé au milieu est dans
[[when-power-fails-during-update]].

## L'ordinateur l'apprend {#finds-out}

1. **systemd** démarre {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} 15 minutes après
   le démarrage, puis une fois par jour. Si l'ordinateur était éteint à ce moment, la vérification s'exécute quand on l'allume.
2. Le minuteur démarre `osyr-update-check.service`, qui lance `osyr update code notify` en root : `code_notify` dans
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_notify}}. Il s'arrête tout de suite si `AUTO_CHECK` dans
   `/etc/osyr/update.conf` n'est pas `yes`.
3. Sur un disque installé, il appelle `image_check` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_check}}).
   Il télécharge `osyr.img.xz.manifest` et son `.sig` depuis `IMAGE_URL`, vérifie la signature avec les clés de
   `/etc/osyr/update-signers` (`verify`), refuse un manifeste passé sa date `EXPIRES`, et demande à git si le commit
   qu'il nomme est plus récent que celui installé (`is_newer`). Sans réseau, il le dit et réessaie demain.
4. S'il y a une version plus récente, **notify_once** prévient un administrateur une fois par version : une notification du bureau
   « New OSYR version available ... type /update in the OSYR chat » (Nouvelle version d'OSYR disponible ... tapez /update dans la conversation OSYR). Si un administrateur est à l'écran, il la voit tout de suite ;
   sinon elle attend le prochain administrateur qui se connecte. Rien n'a été installé.

## La personne dit oui {#apply}

5. Dans la conversation, un administrateur tape `/update`. Cela lance `osyr update apply` (`update_apply`), qui revérifie
   et appelle **image_apply**. La commande refuse d'abord une version qui ne peut pas ouvrir les dossiers personnels chiffrés
   (`UPDATE_IMAGE_NO_HOMES`) et, d'après l'enregistrement d'essai, une mise à jour précédente encore à l'essai (`UPDATE_IMAGE_TRIAL`). Elle
   dit quelle quantité sera téléchargée et demande « Update now? » (Mettre à jour maintenant ?). Rien n'a encore été changé.
6. Après le oui, `image_apply` prend le verrou de l'emplacement et, dans `_apply_to_slot`, lit `grubenv` : un keep ou un rollback
   qui attend encore un redémarrage est refusé ici (`UPDATE_IMAGE_RESTART_FIRST`). Puis il fusionne dans ce système tous les
   changements de comptes que l'autre emplacement a faits et que celui-ci n'a pas vus (`image_accounts`), et supprime l'ancien enregistrement
   d'essai. À partir de là, l'autre emplacement est en cours de réécriture.
7. Il construit le nouveau système dans l'autre emplacement. Normalement **fichier par fichier** (`files_update`) : un système de fichiers neuf, chaque
   fichier copié depuis le système en marche quand son empreinte correspond à la liste signée, seuls les fichiers modifiés téléchargés, puis
   tout est relu et vérifié par rapport à la liste. Si cela échoue, il télécharge et écrit l'image entière
   à la place.
8. Il déplace l'état de cet ordinateur dans le nouveau système (`migrate`) : langue, fuseau horaire, wifi et Bluetooth, les
   comptes (personnes, mots de passe, administrateurs), les réglages modifiés de la personne dans `/etc/osyr` et, sur un ordinateur d'une seule personne, le prompt enregistré le plus récent du modèle local (`carry_llama_slot` : le prompt entier et sa tête, la tête aussi quand elle est seule), pour que la première réponse après la mise à jour n'attende pas de le lire. `sync_code` amène ensuite le code du nouveau système à la
   dernière version signée.
9. Enfin, `set_boot` écrit les fichiers de [[glossary#grub|GRUB]] : `slot=` reste l'**ancien** système, `try=` nomme le **nouveau**. `write_trial`
   enregistre « nouveau système à l'essai » dans `/home/.osyr-image-trial`. La commande se termine par « Restart the computer to start
   it. » (Redémarrez l'ordinateur pour le démarrer.)

## Le démarrage à l'essai {#trial}

10. La personne redémarre. **GRUB** lit `grubenv` ([[boot-and-slots]]) : `try` est défini, donc il démarre le nouveau système
    **une fois** et efface `try` avant de le faire.
11. Si les comptes de ce système sont marqués périmés, ou si des notes de changements de comptes attendent, **osyr-accounts-merge.service**
    les fusionne avant que quiconque puisse se connecter ([[people-and-homes#both-slots]]).
12. **osyr-boot-ok.service** ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}}) lance
    `osyr update image confirm`, `image_confirm`. Il voit que l'emplacement en marche n'est pas celui que `grubenv` appelle bon, donc
    c'est un essai : il écrit l'enregistrement comme `waiting` et commence à surveiller.
13. La personne se connecte ([[when-you-log-in]]). Confirm note l'heure de la connexion et vérifie toutes les quelques secondes que
    [[glossary#sway|sway]] répond et que le modèle n'a pas échoué.

## Gardée, ou retour {#kept}

14. Quand les deux ont tenu 45 secondes (confirm abandonne s'ils ne sont pas montés dans les 5 minutes qui suivent la connexion), il écrit `slot=` comme ce système dans
    `grubenv`, met à jour `SLOT=` dans `/etc/osyr/install.conf` et supprime l'enregistrement d'essai. Dès lors, c'est le bon
    système, et l'ancien dans l'autre emplacement est la version précédente vers laquelle revient `osyr update image rollback`.
    Quand la vérification est finie, l'unité lance aussi {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}}. Seulement si la version en marche est celle qui est gardée,
    il supprime la copie de Firefox de Mozilla que les versions jusqu'à v0.76.0 téléchargeaient dans `/home/.osyr/firefox`, dont l'emplacement précédent avait besoin.
15. Si le bureau ou le modèle ne monte pas à temps, confirm écrit `unkept` avec la raison, affiche une notification critique
    à l'administrateur et ne change **pas** `grubenv`. Le redémarrage suivant revient à l'ancien système.
16. Si le nouveau système n'atteint jamais confirm (le noyau ne se charge pas, une panique, le mode d'urgence, l'ordinateur
    a redémarré avant la connexion), le démarrage suivant est de toute façon l'ancien système, parce que `grubenv` n'a jamais changé. Le mode d'urgence
    lors d'un démarrage à l'essai redémarre tout seul après 10 secondes (`osyr update image fallback`). Le confirm propre à l'ancien système marque alors l'essai
    `unkept`, et au démarrage du bureau `osyr update image notice` dit « The new OSYR version was not kept » (La nouvelle version d'OSYR n'a pas été gardée), avec la façon de
    réessayer (`osyr update image keep`).

:::note
Une personne qui éteint l'ordinateur de façon ordonnée pendant la vérification de la nouvelle version ne perd pas l'essai.
Quand le système s'arrête, **osyr-boot-rearm.service** lance `osyr update image rearm`, qui arme de nouveau `try` si rien n'avait
échoué jusque-là et si moins de trois démarrages ont été utilisés ; le démarrage suivant est de nouveau la nouvelle version. Une coupure de courant ou un
plantage ne le lance pas, donc ceux-là finissent encore comme le dit l'étape 16. Voir [[updates#trial]]. Pendant la vérification, une notification du bureau le dit,
et une autre dit quand la version est gardée.
:::

:::why
Tout ce qui précède l'étape 9 peut échouer sans dommage : on n'écrit jamais dans le système en marche. Tout ce qui la suit
est décidé par un seul petit fichier que lit GRUB, et la valeur par défaut de ce fichier est l'ancien système. Une nouvelle version est
gardée seulement quand la personne a vraiment pu s'en servir.
:::
