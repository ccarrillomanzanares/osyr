---
id: when-a-person-is-added
title: Ce qui se passe quand un administrateur ajoute une personne
summary: De osyr people add dans le terminal à la première connexion de la nouvelle personne : sudo, le compte, le dossier personnel chiffré, la phrase de récupération et l'autre emplacement.
commit: 2e7aa764
---

Ce parcours suit une commande, `osyr people add ana`, tapée par un administrateur sur un OSYR **installé**, jusqu'à ce que
Ana se connecte pour la première fois. (Sur la clé USB, la commande est refusée : la clé ne garde qu'une personne.) Les noms en
gras sont les programmes qui agissent à chaque étape. Ce que sont les pièces, et pourquoi un dossier personnel est chiffré par personne, est dans
[[people-and-homes]] ; cette page ne suit que l'ordre des événements.

## Avant que quoi que ce soit s'exécute {#before}

1. L'administrateur ouvre un terminal et tape `osyr people add ana` (ajoutez `--admin` pour faire aussi d'Ana une
   administratrice). **osyr** ([[osyr-cli]]) trouve la commande dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#add}}. Il refuse
   de continuer sans terminal (`NEEDS_TERMINAL` : les questions ne sont jamais posées dans la conversation, et l'assistant ne peut
   lancer que `osyr people list`) et sur la clé (`STICK`). Il vérifie aussi déjà le nom
   (`name_refusal` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}} : lettres minuscules, chiffres, `_` et
   `-`, jusqu'à 32 caractères, pas un nom système, pas un compte existant).
2. **osyr** appelle `run_root`, qui démarre l'assistant root {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} par
   `sudo`. **sudo** demande le mot de passe **propre** de l'administrateur, dans ce terminal. La règle du groupe `wheel`
   est `%wheel ALL=(ALL:ALL) ALL` (`/etc/sudoers.d/wheel`) : il n'existe volontairement aucune règle qui saute le mot de passe pour
   cet assistant. Quiconque n'est pas administrateur s'arrête ici (`NOT_ADMIN`).

## L'assistant root démarre {#root}

3. **osyr-people-root** vérifie qu'il s'exécute en root, règle son umask à 0077, éteint les fichiers core et se rend « non
   copiable » (`undumpable`), pour qu'aucun autre programme ne puisse lire sa mémoire pendant qu'un nouveau mot de passe et une [[glossary#recovery-phrase|phrase de récupération]]
   y sont. Puis `root_main` dans `people.py` lit la commande et appelle `root_add`.
4. `root_add` vérifie, dans l'ordre : que c'est un disque installé ; que le disque peut donner un dossier personnel chiffré
   (`encryption_problem` : un ordinateur installé avant la v0.60 n'a pas de dossier pour les clés des dossiers personnels, ou a un `/home` fait
   sans prise en charge du chiffrement, et on lui dit de réinstaller) ; et le nom de nouveau, maintenant avec les vrais fichiers de comptes.
5. Il demande le mot de passe d'Ana, deux fois (`ask_new_password`, trois essais). La règle (`password_problem`) : au moins
   `PASSWORD_MIN_LEN` (12) caractères, et rien que `factorypw.refusal` rejette (le [[glossary#factory-password|mot de passe d'usine]], le
   nom, une rangée du clavier, un mot que tout le monde essaie). La raison est stricte : ce mot de passe est aussi la clé des fichiers d'Ana.

## Le compte et le dossier personnel sont créés {#create}

6. Avant que quoi que ce soit change, `accounts_changing` appelle `accounts_note`, qui écrit une ligne dans le fichier d'attente sur
   `/home` disant que les comptes de cet emplacement vont changer. Les deux emplacements système voient `/home`, donc si le courant est coupé
   à mi-chemin, l'autre emplacement en entend quand même parler ([[boot-and-slots]]).
7. `create_account` choisit le numéro d'utilisateur (`next_uid` : au-dessus de tout numéro qu'une personne ait jamais eu, si bien que le numéro d'une
   personne supprimée n'est jamais donné à une nouvelle) et lance `useradd -M -U -u ...` avec les groupes `osyr-people` (et
   `wheel` pour `--admin`). `-M` veut dire « ne fabrique pas de dossier personnel » : l'assistant le fabrique, chiffré dès son premier instant.
8. **osyr-homekey create** ([[people-and-homes#create]], code dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) s'exécute.
   Le mot de passe arrive sur son entrée standard ; la nouvelle phrase de récupération revient sur le descripteur de fichier 3. Dans `make_home`
   il fabrique le `/home/ana` vide, tire une clé au hasard, donne la clé au noyau, pose la politique de chiffrement sur le
   dossier vide, écrit le [[glossary#key-file|fichier de clé]] avec deux [[glossary#protector|protecteurs]] (un scellé par le mot de passe, un par la phrase de récupération),
   copie `/etc/skel` dans le dossier personnel pendant que la clé est chargée, retire la clé de nouveau et seulement alors donne le dossier à Ana et règle son mot de passe avec `chpasswd`. Parce qu'un administrateur a choisi ce mot de passe, `create_account` l'appelle comme
   `osyr-homekey create ana --must-change`, et le fichier de clé est marqué `must_change`. Puis `people.py` règle le mot de passe une fois de plus et retire tout vieillissement de mot de passe (`set_password`).
9. Si quoi que ce soit échoue aux étapes 7 ou 8, le compte est de nouveau supprimé (`userdel`) et le nouveau dossier personnel et le fichier de clé sont
   supprimés : aucun compte qui pourrait se connecter n'est laissé sans dossier personnel chiffré.

## La phrase de récupération {#phrase}

10. **osyr-people-root** montre la phrase une fois, sur le terminal : 14 groupes de 4 caractères (`phrase_of`). On demande à
    l'administrateur de l'écrire sur papier puis de retaper **deux** groupes tirés au hasard
    (`confirm_phrase`, `CONFIRM_GROUPS = 2` ; Entrée montre de nouveau la phrase, trois mauvais essais l'arrêtent). Quand c'est juste,
    l'écran est effacé. Le texte dit que la phrase est **temporaire** (`temporary=True`) : l'administrateur la donne
    à Ana avec le mot de passe, et elle n'ouvre ses fichiers que jusqu'à sa première connexion (étape 16).
11. Si la phrase n'est pas confirmée, ou si l'administrateur tape `cancel`, `undo_create` supprime de nouveau le compte et le
    dossier personnel, et le résultat est `PHRASE_NOT_CONFIRMED` : personne n'est ajouté. OSYR ne garde aucune copie de la phrase et aucun
    administrateur ne peut ouvrir les fichiers d'Ana sans elle, donc une phrase que personne n'a notée serait pire que pas de compte.

Pour les installations par script, il existe une seconde voie : `--password-file` et `--phrase-file` ensemble. La phrase est alors
écrite dans un nouveau fichier de mode 0600 (`write_new_file`) au lieu d'être montrée.

## L'autre emplacement, et la fin de la commande {#slot}

12. `update_admins_record` met à jour la ligne `ADMINS=` de `/etc/osyr/install.conf` pour qu'elle suive le groupe
    `wheel`.
13. Quand le bloc de `accounts_changing` se termine, `accounts_carry` marque la racine de l'**autre** emplacement système comme périmée
    (`image.mark_stale`) : au prochain démarrage de cet emplacement, **osyr-accounts-merge** fusionne le nouveau compte avant toute
    connexion (`osyr update image accounts`, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}). Une personne présente dans
    un emplacement et pas dans l'autre est exactement le problème que cela résout ; les règles sont dans [[updates]]. Si la note n'a pas pu
    être écrite, un ajout continue quand même (une suppression serait refusée).
14. **osyr-people-root** affiche une ligne JSON (`{"ok": true, ...}`) ; **osyr** la transforme en « ana was added. ana logs
    in with that password on the login screen, and there chooses a password of their own and gets a recovery phrase
    of their own: yours then stop opening ana's files. » (ana a été ajoutée. ana se connecte avec ce mot de passe sur l'écran de connexion, y choisit un mot de passe à elle et reçoit une phrase de récupération
    à elle : les vôtres cessent alors d'ouvrir les fichiers d'ana.) La part de l'administrateur est terminée.

## La première connexion d'Ana {#first-login}

15. La prochaine fois que l'écran de connexion apparaît, **osyr-getty** liste de nouveau les personnes depuis `/etc/passwd` et
    `/etc/group`, donc le nom d'Ana y est. Le parcours à partir d'ici est [[when-you-log-in]] : mot de passe, [[glossary#pam|PAM]], et
    `osyr-homekey open` qui descelle la clé.
16. L'administrateur a choisi le premier mot de passe d'Ana, donc son fichier de clé porte `must_change`. Quand `osyr-homekey open`
    descelle son dossier personnel, il le dit, et le module PAM met `OSYR_MUST_CHANGE=1` dans sa session. **osyr-session --login**
    lui demande alors, avant que son bureau démarre, son mot de passe actuel et un nouveau à elle
    (`forced_change_main` dans `login.py`). Le même mot de passe de nouveau est refusé (`SAME_PASSWORD`). D'abord il écrit le
    rappel `~/.local/state/osyr/phrase-due` dans son dossier personnel (`mark_phrase_due`) ; puis **osyr-homekey passwd** ajoute le
    nouveau mot de passe, et en une dernière écriture du fichier de clé retire le mot de passe de l'administrateur, remplace le protecteur de récupération
    par un protecteur d'une **nouvelle phrase** et efface la marque ([[people-and-homes#must-change]]). La nouvelle phrase revient dans
    la réponse de l'assistant ; Ana la voit une fois et retape deux groupes (`own_phrase_step`), et le rappel disparaît. Dès
    lors, ni le mot de passe ni la phrase que l'administrateur a vus n'ouvrent son dossier personnel (la clé du dossier personnel reste la même : [[people-and-homes#limits]]). Si elle laisse le mot de passe
    vide, la session se termine et la question revient à la connexion suivante ; si elle s'arrête avant de retaper la phrase,
    sa connexion suivante lui en fait une autre (`phrase_due_main`). Sur une console texte, les mêmes étapes s'exécutent depuis
    `/etc/profile.d/osyr-home.sh` ([[login-and-session#session]]). Une réinitialisation faite par un administrateur
    (`osyr people password`) se termine de la même façon ; voir [[when-you-forget-your-password]].
17. Le dossier personnel d'Ana n'a pas encore de fichier `firstboot-done`, donc **osyr-firstboot** s'exécute une fois pour Ana : les questions personnelles
    (langue, clavier, apparence, et un assistant à elle facultatif). Sa question sur le mot de passe est sautée, parce que la
    marque a été effacée à l'étape 16. Les questions sur la machine elle-même ne sont
    posées qu'à un administrateur et une seule fois par machine. Voir [[install-and-first-start]].

:::why
La commande est coupée en deux exprès. La partie avant s'exécute comme l'administrateur et ne fait que demander et montrer ; l'assistant
root fait tout ce qui est dangereux, vérifie lui-même chaque nom, et ne reçoit les secrets que sur l'entrée standard. Et le
compte n'est jamais laissé à moitié fait : chaque étape qui peut échouer est suivie de son annulation, et l'autre emplacement est prévenu
**avant** le changement, pas après, si bien qu'une coupure de courant ne perd rien.
:::

## Ce qui peut mal se passer {#fails}

| Ce qui arrive | Le code de résultat |
| --- | --- |
| un nom non permis, ou déjà utilisé | `BAD_NAME`, `SYSTEM_NAME`, `EXISTS` |
| le mot de passe est trop court ou trop facile | `WEAK_PASSWORD` |
| aucun mot de passe choisi | `NO_PASSWORD` |
| la phrase n'a pas été retapée correctement | `PHRASE_NOT_CONFIRMED` |
| une ancienne installation sans clés de dossier personnel | `NO_ENCRYPTION` |
| exécution depuis la clé USB | `STICK` |
| à la première connexion, le mot de passe de l'administrateur retapé comme nouveau | `SAME_PASSWORD` |

Les commandes des personnes sont testées sans root par `tests/people_cases.py`, avec les doublures de
[[tests-and-bench]] à la place du noyau.
