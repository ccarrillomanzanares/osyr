---
id: when-you-forget-your-password
title: Ce qui se passe quand vous oubliez votre mot de passe
summary: Le « Forgot your password? » de l'écran de connexion, la phrase de récupération sur une console texte, et ce qu'un administrateur peut et ne peut pas faire sans la phrase.
commit: 4d608411
---

Ce parcours commence sur l'écran de connexion d'un OSYR **installé**, quand une personne ne se souvient plus de son mot de passe. Il y
a deux chemins. Avec la **phrase de récupération** (les 14 groupes de lettres et de chiffres qui ont été montrés, une seule fois, quand le
compte a été créé), rien n'est perdu. Sans elle, un administrateur peut donner à la personne un nouveau mot de passe, mais les anciens fichiers
restent verrouillés. Les noms en gras sont les programmes qui agissent à chaque étape. Pourquoi les fichiers sont verrouillés par le mot de passe est
expliqué dans [[people-and-homes]].

## Chemin 1 : la personne a la phrase {#phrase}

1. Sur l'écran de connexion ([[when-you-log-in]]), la liste des noms a un choix de plus à la fin, **Forgot your
   password?** (Mot de passe oublié ?) (`self.users + [self.w["forgot"]]` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}). La personne descend
   jusqu'à lui et appuie sur Entrée.
2. **osyr-greeter** écrit un petit fichier repère (`recover`) et se termine. Cela termine **greetd**, et donc l'écran graphique, exprès.
3. **osyr-getty** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}) voit que [[glossary#greetd|greetd]] s'est terminé et que le repère existe. Ce n'est pas
   un échec, donc il ne se rabat pas sur la connexion en texte avec son message « screen not available » (écran non disponible). Il arrête la
   session utilisateur propre à l'écran, passe la première console en texte, l'efface, et lance la console de récupération en root,
   qui lit et écrit sur cette même console.
4. La console est `recover_console` dans {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#recover_console}}. Elle affiche un titre et
   une courte explication dans la langue de l'écran de connexion (les sept langues d'OSYR sont dans `console_words`) et demande le
   **nom d'utilisateur**. Une réponse vide la termine ; un nom qui n'est pas dans la liste des personnes est refusé (`no_person`).
5. Avant de demander la phrase, la console demande à [[glossary#pam|PAM]] si ce compte peut être récupéré
   (`recover_account_ok`). Le service PAM utilisé est {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, étroit exprès :
   - `auth` est `pam_deny.so` : **personne ne s'authentifie par lui**, la phrase est la preuve ;
   - `account` demande seulement que la personne soit dans `osyr-people`, ne soit pas verrouillée par `pam_faillock.so`, et ne soit ni verrouillée ni
     expirée dans `/etc/shadow` (`pam_unix.so`) ;
   - `password` et `session` sont aussi `pam_deny.so` : ce service ne peut pas changer un mot de passe par PAM et n'ouvre jamais
     une session, et il ne charge jamais `pam_osyr_home.so`.

   Si le compte est refusé, la personne voit `ACCOUNT_LOCKED` et peut essayer un autre nom.
6. La console demande la **phrase de récupération** (saisie cachée). `secret_of` dans
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#secret_of}} vérifie d'abord sa forme : les espaces, les tirets et la casse ne
   comptent pas, `O`, `I` et `L` sont lus comme `0`, `1` et `1`, il doit y avoir 14 groupes de 4, et une petite valeur de contrôle dans
   la phrase attrape une faute de frappe. Une phrase avec une faute est refusée ici (« check the 14 groups and type it
   again », vérifiez les 14 groupes et retapez-la) et **n'est pas comptée** dans la limite de fréquence de l'étape 8 (l'assistant n'est même pas appelé).
7. Elle demande le **nouveau mot de passe** deux fois (`_new_password` ; au moins 12 caractères ; l'assistant en refuse ensuite un faible). La
   console abandonne après trois tours (`tries=3`) ou après 300 secondes de silence (`timeout`).
8. La console démarre **osyr-homekey recover** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, code dans
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) et écrit le nom, la phrase et le nouveau mot de passe sur son entrée
   standard, jamais sur une ligne de commande. `Homekey.cmd_recover` de l'assistant
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_recover}}) :
   - vérifie encore une fois que le nom est une personne et que le compte n'est pas verrouillé (`account_refusal`) ;
   - applique la limite de fréquence pour cette personne et cette sorte d'essai (`tries_allowed`) : 5 mauvais essais en 15 minutes, puis
     un par minute. Au-delà, la réponse est `RATE_LIMITED` et la console cesse de demander ;
   - descelle le **protecteur de récupération** du [[glossary#key-file|fichier de clé]] avec la phrase (`unwrap`, [[glossary#argon2id|argon2id]] et ChaCha20-Poly1305,
     environ 2 secondes, exprès). Une mauvaise phrase donne `BAD_SECRET` et est comptée ;
   - vérifie que le nouveau mot de passe est assez fort, puis appelle `Homekey.change_password` : il ajoute un nouveau [[glossary#protector|protecteur]] de mot de passe
     scellé avec le nouveau mot de passe, lance `chpasswd`, et seulement ensuite retire l'ancien protecteur de mot de passe. Une coupure de courant entre
     les deux laisse toujours un mot de passe qui ouvre le dossier personnel. Il garde le `must_change` du fichier de clé tel qu'il était
     (`clear=False`) : la phrase utilisée peut être celle qu'un administrateur a vue, donc une personne qui devait encore choisir son
     propre mot de passe et sa propre phrase est interrogée à la connexion suivante comme avant ([[people-and-homes#must-change]]).
9. La clé propre du dossier personnel ne change jamais, donc **rien dans le dossier personnel n'est rechiffré** et aucun fichier n'est perdu. L'ancien mot de passe
   cesse simplement de l'ouvrir. Comme pour tout changement de mot de passe, le changement est noté pour l'autre emplacement système
   avant que `chpasswd` s'exécute, et transporté vers cet emplacement ensuite, si bien qu'il ne continue pas à accepter l'ancien mot de passe après un
   redémarrage (`then_stale_other` ; voir [[updates]]).
10. En cas de succès, la console remet à zéro le compte des connexions ratées de la personne (`reset_faillock` : `faillock --user NAME --reset`).
    Sans cela, les mauvais essais faits avec le mot de passe oublié pourraient verrouiller le nouveau. Elle dit « Your new
    password is ready » (Votre nouveau mot de passe est prêt) et attend Entrée.
11. **osyr-getty** se termine et systemd le redémarre : l'écran de connexion revient, et la personne se connecte avec le nouveau
    mot de passe comme dans [[when-you-log-in]].

La phrase reste valable. Si une personne en veut une nouvelle, `osyr people recovery` la remplace (c'est `cmd_recovery` ; ensuite l'ancienne phrase cesse de fonctionner).

:::why
La récupération s'exécute dans une console texte, en root, lancée par `osyr-getty`, et pas dans l'écran graphique. L'
écran n'a aucun privilège exprès : c'est un compte sans mot de passe, sans dossier personnel et sans réseau. Une étape qui demande
root et manipule une [[glossary#recovery-phrase|phrase de récupération]] n'y a pas sa place. Le coût est que l'écran se termine un instant ; le gain est
que le code de l'écran ne voit jamais une phrase.
:::

## Chemin 2 : pas de phrase, un administrateur réinitialise {#reset}

Si la phrase est perdue aussi, les fichiers ne peuvent être ouverts par personne : la clé qui les ouvre n'est scellée que par le
mot de passe et la phrase, et il n'existe aucune copie d'administrateur ([[people-and-homes#recovery]]). Ce qu'un administrateur
peut faire, c'est repartir de zéro pour la personne.

1. Un administrateur, dans un terminal, lance `osyr people password NAME` (`password` dans
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#password}}). Il affiche clairement que les fichiers de la personne sont perdus pour elle,
   qu'ils sont mis de côté **encore chiffrés**, et que le « forgot password » de l'écran de connexion est préférable si la phrase
   existe. Il demande `[y/N]`.
2. **osyr** démarre **osyr-people-root** avec `sudo` ; sudo demande le mot de passe propre de l'administrateur
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}}). `root_password` refuse de réinitialiser **soi-même** (`SELF` : utilisez `passwd`)
   et demande le nouveau mot de passe deux fois.
3. À l'intérieur du changement noté pour l'autre emplacement (`accounts_changing`), l'assistant
   **osyr-homekey reset** (`Homekey.cmd_reset`) refuse tant que la personne est connectée (`BUSY`), puis termine tout programme à elle
   et retire la clé si elle est encore dans le noyau ([[people-and-homes#sweep]]), et déplace l'ancien dossier personnel **avec son fichier de clé** dans `/home/.osyr-removed/NAME-DATE-TIME`. Si la phrase
   réapparaît plus tard, ce dossier peut encore être ouvert avec elle.
4. `cmd_reset` appelle ensuite `make_home` comme pour une nouvelle personne : un nouveau dossier personnel vide et chiffré, un nouveau fichier de clé avec une nouvelle
   phrase de récupération, et `must_change=True`, comme pour une personne qu'un administrateur ajoute : le mot de passe a été choisi par un
   administrateur, pas par la personne.
5. La nouvelle phrase est montrée et deux groupes en sont vérifiés (`confirm_phrase`, avec `temporary=True`), comme dans
   [[when-a-person-is-added]] : elle est temporaire, et **osyr** le dit : « At the next login NAME chooses a password of
   their own and gets a recovery phrase of their own: the ones shown here then stop working. » (À la prochaine connexion, NAME choisit un mot de passe à elle et reçoit une phrase de récupération à elle : ceux montrés ici cessent alors de fonctionner.)
6. La personne se connecte avec le mot de passe que l'administrateur a choisi. **osyr-homekey open** signale `must_change`, donc
   **osyr-session** lance `forced_change_main` avant le bureau : la personne doit choisir un mot de passe à elle,
   pas le même de nouveau (`SAME_PASSWORD`). `osyr-homekey passwd` remplace alors aussi la phrase de récupération et efface
   le drapeau dans la même écriture, et la personne voit sa propre nouvelle phrase une fois et retape deux groupes. Si elle laisse
   le mot de passe vide ou échoue cinq fois, la session se termine.

Une personne dont le dossier personnel a été fait avant la v0.60 (un dossier simple, sans fichier de clé) est plus simple : seul le mot de passe du compte
change, rien n'est déplacé, et `osyr people password` le dit dans son résultat.

## Ce qu'un administrateur ne peut pas faire {#limits}

- Un administrateur **ne peut pas** lire les fichiers d'une personne, ni rendre l'ancien mot de passe : aucune copie de la clé n'existe hors des
  deux protecteurs scellés.
- Un administrateur **ne peut pas** réinitialiser son propre mot de passe avec la commande ; il lui faut la phrase, ou un autre
  administrateur.
- Une personne qui n'a ni le mot de passe ni la phrase perd ses fichiers. La réinitialisation ne garde la copie chiffrée que pour
  qu'une phrase retrouvée plus tard fonctionne encore.

Les tests des deux chemins sont dans `tests/login_cases.py` (la console) et `tests/homekey_cases.py` (`recover`,
`reset`), exécutés avec le faux noyau décrit dans [[tests-and-bench]].
