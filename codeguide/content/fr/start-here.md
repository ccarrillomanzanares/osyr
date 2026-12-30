---
id: start-here
title: Pour commencer : OSYR en une page
summary: De quoi OSYR est fait, comment les pièces s'empilent, où chacune se trouve dans le dépôt, et comment lire le reste de ce guide.
commit: 934d8e2c
---

## Ce qu'est OSYR {#what}

OSYR est un système d'exploitation pour des ordinateurs ordinaires, avec un assistant IA qui tourne **sur l'ordinateur lui-même**, sur son processeur, même sans Internet. Vous parlez ou vous écrivez à l'assistant, et il fait des choses sur l'ordinateur à votre place : se connecter au wifi, écrire une note, retrouver un document, passer un appel, mettre le système à jour.

Ce n'est pas un programme installé par-dessus un autre système. Tout le système est construit à partir des sources avec **Buildroot**, un outil qui compile un noyau Linux et un ensemble choisi de programmes en une seule image disque. Cette image est la même sur une clé USB, dans une machine virtuelle et sur les machines de test.

Ce guide explique le **code** : ce que fait chaque pièce, pourquoi elle existe, et quels fichiers ouvrir. Il suppose que vous savez lancer des commandes dans un terminal, pas que vous connaissez ce code. Chaque chapitre a été vérifié sur le code d'un commit précis, indiqué en bas de la page.

## La carte {#map}

Chaque case est un chapitre. Lisez-la de bas en haut : chaque couche s'appuie sur celles du dessous.

:::map
Ce que vous utilisez | desktop, falken-apps, voice, voice-anywhere, calls, sync-and-sharing, everyday-tools, the-box
L'assistant | assistant, guards, model-server
L'interface unique du système | osyr-cli
Qui est au clavier | login-and-session, people-and-homes
Rester à jour et sûr | updates, security-hardening, diagnostics
Démarrer l'ordinateur | boot-and-slots, install-and-first-start
Où il est fabriqué et vérifié | build-and-image, tests-and-bench
L'ordinateur | "processeur, mémoire, disque", "écran, clavier, son, caméra", "réseau"
:::

En clair, depuis le bas :

- **L'image** est construite sur un serveur de compilation à partir de ce dépôt ([[build-and-image]]) et vérifiée par des tests et un banc d'essai ([[tests-and-bench]]).
- **Le disque** contient deux copies du système, l'emplacement A et l'emplacement B, et un `/home` séparé. [[glossary#grub|GRUB]] démarre un emplacement ; une nouvelle version est écrite dans l'autre, si bien qu'une mauvaise mise à jour peut toujours être annulée ([[boot-and-slots]], [[updates]]). L'installation sur disque et le premier démarrage sont dans [[install-and-first-start]].
- **Les personnes** se connectent sur un écran de connexion ; le dossier personnel de chacune est chiffré avec sa propre clé ([[login-and-session]], [[people-and-homes]]).
- **La commande `osyr`** est l'unique porte d'entrée du système, pour la personne comme pour l'assistant : chaque action est `osyr <espace> <commande>`, et chaque réponse est un court JSON avec un code stable ([[osyr-cli]]).
- **L'assistant** est une boucle autour d'un modèle de langage : il lit vos mots, le modèle choisit un outil, du code fixe décide si l'appel peut s'exécuter ou s'il doit d'abord vous demander, et le résultat retourne au modèle ([[assistant]], [[guards]]). Le modèle lui-même tourne dans un serveur séparé, derrière un garde-fou ([[model-server]]).
- **Ce que vous utilisez** se trouve au-dessus : le bureau [[glossary#sway|sway]], les applications Falken (Notes, Agenda, Mail...), le navigateur web (OSYR Browser, la compilation du code de Firefox faite par OSYR), la voix (aussi depuis n'importe quelle fenêtre, [[voice-anywhere]]), les appels, la synchronisation et les nombreuses commandes de tous les jours. Les programmes qu'OSYR n'inclut pas vont dans un conteneur, la boîte ([[the-box]]).
- **Entre deux versions**, une tâche planifiée sur le serveur de construction passe en revue chaque paquet de l'image et, le dimanche soir,
  construit les mises à jour sûres de la base et démarre le résultat ; elle ne publie jamais ([[build-and-image#weekly]], des scripts du projet, pas dans l'image).

## Six règles derrière chaque décision {#principles}

Elles viennent de `docs/ARCHITECTURE.md`. Quand un bout de code paraît étrange, l'une d'elles en est généralement la raison.

1. **Le petit modèle commande.** Tout est conçu pour qu'un petit modèle (4 milliards de paramètres) qui tourne sur le processeur d'un ordinateur s'en sorte bien. Ce qui demande un gros modèle est un supplément.
2. **Le système parle en données structurées.** L'assistant travaille par `osyr ... --json`, jamais en lisant le texte libre des outils Linux, là où les petits modèles échouent le plus.
3. **Le savoir va dans les poids et la documentation, pas dans le prompt.** Les instructions fixes données au modèle restent courtes ; les détails se cherchent avec un outil (`osyr doc`, le `--help` d'une commande).
4. **La sécurité vit dans le système.** Un système en lecture seule, des emplacements A/B, des questions et des blocages sont imposés par du code, pas demandés poliment au modèle.
5. **Tout est vérifiable.** Chaque fonction vient avec des cas de test et une vérification de l'état final. Ce sont aussi le banc d'essai et les données d'entraînement.
6. **Une seule image, partout.** L'ordinateur, [[glossary#qemu|QEMU]] et les machines d'entraînement font tourner exactement la même image.

## Où se trouvent les choses dans le dépôt {#layout}

| Chemin | Ce qui s'y trouve |
| --- | --- |
| `configs/osyr_x86_64_defconfig` | la liste de Buildroot de ce qui entre dans l'image |
| `package/` | nos propres paquets Buildroot : les programmes que Buildroot n'a pas (greetd, llama-cpp-asr, les aides d'appel...) |
| `browser-build/` | la recette qui compile OSYR Browser à partir du code de Firefox, à part de Buildroot |
| `board/osyr/` | les réglages du noyau, GRUB, la disposition du disque et les scripts lancés après la construction |
| `board/osyr/rootfs-overlay/` | **tout ce qu'OSYR ajoute au système** : la commande `osyr`, l'assistant, les services, les réglages |
| `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/` | le paquet Python derrière la commande `osyr` ; l'essentiel de la logique est ici |
| `board/osyr/rootfs-overlay/usr/lib/falken/` | les applications Falken |
| `sfu/` | le relais des appels de groupe, en Go, qui tourne sur le serveur |
| `scripts/` | la publication, la signature, les serveurs d'appels et de synchronisation, les aperçus |
| `tests/` | les tests (`make test`), avec des doublures du matériel et des services dans `tests/doubles/` |
| `bench/`, `sandbox/` | le banc d'essai de l'assistant et sa session de test jetable |
| `docs/` | les plans et les décisions ; `ARCHITECTURE.md` et `SECURITY.md` sont les principaux |
| `web/` | le site web ccmai.org/osyr |

:::note
**Comment les chemins sont écrits dans ce guide.** Un fichier de la surcouche est montré tel qu'il est sur un OSYR en marche : `/usr/lib/osyr/osyr/cli.py` est `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py` dans le dépôt (pointez le lien pour voir le chemin complet). Chaque nom de fichier est un lien vers le fichier sur GitHub. Les autres chemins, comme `scripts/publish.sh`, sont relatifs à la racine du dépôt.
:::

## Des mots que vous rencontrerez partout {#words}

- **Emplacement** (slot) : l'une des deux copies du système sur le disque (A ou B).
- **Espace** (space) : le premier mot après `osyr`, un groupe de commandes (`osyr net`, `osyr box`, `osyr people`).
- **Outil** (tool) : ce que le modèle peut demander d'exécuter : la commande `osyr`, le shell, une capacité d'une application Falken.
- **Garde-fou** (guard) : du code fixe qui décide si un appel d'outil s'exécute, vous interroge ou est refusé.
- **Fournisseur** (provider) : l'endroit où tourne le modèle : le modèle local, ou un serveur distant que vous avez ajouté.
- **Personne**, **administrateur** : un compte de l'ordinateur ; un administrateur peut ajouter des personnes et mettre le système à jour.

Les autres sont dans le [[glossary]].

## Comment lire ce guide {#how}

- **Les pièces** expliquent chacune une partie : pourquoi elle existe, comment elle fonctionne, et ses fichiers. Lisez celles dont vous avez besoin.
- **Que se passe-t-il quand…** suit un événement à travers plusieurs pièces, pas à pas, en nommant le programme et le fichier qui agit à chaque étape. Un bon premier choix : [[when-you-log-in]].
- **Référence** : chaque commande `osyr` avec le code qui l'implémente ([[commands]]), et le [[glossary]].

Le guide ne remplace jamais le code : quand ils divergent, le code a raison et le chapitre est périmé (la date de sa vérification est en bas de chaque page).
