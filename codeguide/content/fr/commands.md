---
id: commands
title: Toutes les commandes osyr
summary: La liste complète des commandes osyr, lue dans l'analyseur propre à la ligne de commande lors de la construction de ce guide, avec le fichier qui implémente chacune et le chapitre qui l'explique.
commit: 4d608411
---

Cette liste n'est pas écrite à la main : le constructeur du guide demande à l'analyseur de la commande `osyr` toutes les commandes et
sous-commandes ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}}), si bien qu'elle est toujours complète pour
le code à partir duquel elle a été construite. Chaque espace s'enregistre depuis son propre module (une fonction `register`) ; la colonne
« Code » est le module dont la fonction lance la commande. Les textes d'aide sont ceux de l'analyseur, en anglais.

Les étapes marquées comme internes sont lancées par le système lui-même (au démarrage, par le bureau) et sont cachées de l'aide
de l'assistant ; `ui restore` n'appartient qu'à vous, et l'assistant ne l'a pas. Le fonctionnement de la ligne de commande est expliqué dans [[osyr-cli]].

## Comment lire la liste {#read}

Chaque espace (le premier mot après `osyr`) a son propre tableau. Les sous-commandes sont en retrait sous leur parent. Les colonnes :

- **Commande** : ce que vous tapez après `osyr`. Chaque commande accepte aussi `--json`, à n'importe quelle position, et répond avec les
  mêmes cinq champs ([[osyr-cli#result]]).
- **Ce qu'elle fait** : le texte d'aide de l'analyseur, en anglais quelle que soit la langue de la page.
- **Code** : le fichier dont la fonction lance la commande (pour un espace de nombreuses parties, le module d'où viennent la plupart
  d'entre elles).
- **Chapitre** : le chapitre de ce guide qui l'explique. Quand il est vide, aucun chapitre ne revendique encore cette commande.

## Ce qui n'est pas dans la liste {#not}

- **Les applications Falken.** Des commandes comme `osyr notes ...` sont déclarées par chaque application, pas par l'analyseur, donc
  le constructeur les liste à part, après les espaces, avec la description de chaque application ([[falken-apps]]).
- **Les options cachées.** Les options qui portent un secret ou sautent une question (`--confirm`, `--yes`, `--password`...) sont
  laissées hors de l'aide de l'assistant exprès ([[osyr-cli#help]]).
- **Les autres programmes.** Beaucoup de programmes s'appellent `osyr-something` (`osyr-chat`, `osyr-diag`, `osyr-install`). Ce sont
  des programmes à part entière, pas des parties de la commande `osyr`, et ils sont expliqués dans les chapitres de leurs domaines.

:::commands
:::
