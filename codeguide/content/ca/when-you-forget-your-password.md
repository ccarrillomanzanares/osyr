---
id: when-you-forget-your-password
title: Què passa quan oblides la contrasenya
summary: El «Forgot your password?» de la pantalla d'inici de sessió, la frase de recuperació en una consola de text, i què pot i què no pot fer un administrador sense la frase.
commit: 4d608411
---

Aquest recorregut comença a la pantalla d'inici de sessió d'un OSYR **instal·lat**, quan una persona no recorda la seva contrasenya. Hi
ha dos camins. Amb la **frase de recuperació** (els 14 grups de lletres i nombres que es van mostrar, una vegada, quan es va fer
el compte) no es perd res. Sense ella, un administrador pot donar a la persona una contrasenya nova, però els fitxers antics
continuen bloquejats. Els noms en negreta són els programes que actuen a cada pas. Per què els fitxers estan lligats a la contrasenya és
explicat a [[people-and-homes]].

## Camí 1: la persona té la frase {#phrase}

1. A la pantalla d'inici de sessió ([[when-you-log-in]]) la llista de noms té una opció més al final, **Forgot your
   password?** (He oblidat la contrasenya) (`self.users + [self.w["forgot"]]` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}). La persona hi baixa
   i prem Intro.
2. **osyr-greeter** escriu un fitxer de marca petit (`recover`) i acaba. Això acaba **greetd**, i per tant acaba la pantalla
   gràfica expressament.
3. **osyr-getty** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}) veu que [[glossary#greetd|greetd]] ha acabat i que la marca existeix. Això no és
   un error, de manera que no torna a l'inici de sessió de text amb el seu missatge «screen not available» (pantalla no disponible). Atura la
   sessió d'usuari pròpia de la pantalla, canvia la primera consola a text, l'esborra, i executa la consola de recuperació com a root,
   llegint i escrivint aquesta mateixa consola.
4. La consola és `recover_console` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#recover_console}}. Imprimeix un títol i
   una explicació curta a la llengua de la pantalla d'inici de sessió (les set llengües d'OSYR són a `console_words`) i demana el
   **nom d'usuari**. Una resposta buida l'acaba; un nom que no és a la llista de persones es refusa (`no_person`).
5. Abans de demanar la frase, la consola pregunta a [[glossary#pam|PAM]] si aquest compte es pot recuperar en absolut
   (`recover_account_ok`). El servei PAM que es fa servir és {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, estret expressament:
   - `auth` és `pam_deny.so`: **ningú no s'hi autentica**, la frase és la prova;
   - `account` només demana que la persona sigui a `osyr-people`, no sigui bloquejada per `pam_faillock.so`, i no sigui bloquejada ni
     caducada a `/etc/shadow` (`pam_unix.so`);
   - `password` i `session` també són `pam_deny.so`: aquest servei no pot canviar una contrasenya mitjançant PAM i no obre mai
     una sessió, i no carrega mai `pam_osyr_home.so`.

   Si el compte es refusa, la persona veu `ACCOUNT_LOCKED` i pot provar un altre nom.
6. La consola demana la **frase de recuperació** (escrita amagada). `secret_of` a
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#secret_of}} primer comprova la seva forma: els espais, els guions i les majúscules no
   importen, `O`, `I` i `L` es llegeixen com `0`, `1` i `1`, hi ha d'haver 14 grups de 4, i un petit valor de comprovació dins de
   la frase atrapa un error d'escriptura. Una frase amb una errada es refusa aquí («check the 14 groups and type it
   again», comprova els 14 grups i torna-la a escriure) i **no es compta** contra el límit de freqüència del pas 8 (ni tan sols es crida l'ajudant).
7. Demana la **contrasenya nova** dues vegades (`_new_password`; almenys 12 caràcters; l'ajudant després en refusa una de feble). La
   consola es rendeix després de tres rondes (`tries=3`) o després de 300 segons de silenci (`timeout`).
8. La consola inicia **osyr-homekey recover** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, codi a
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) i escriu el nom, la frase i la contrasenya nova a la seva entrada
   estàndard, mai en una línia d'ordres. El `Homekey.cmd_recover` de l'ajudant
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_recover}}):
   - comprova que el nom és una persona i que el compte no és bloquejat (`account_refusal`) una vegada més;
   - aplica el límit de freqüència per a aquesta persona i aquest tipus d'intent (`tries_allowed`): 5 intents equivocats en 15 minuts, després
     un per minut. Passat això la resposta és `RATE_LIMITED` i la consola deixa de preguntar;
   - desfà el segell del **protector de recuperació** del [[glossary#key-file|fitxer de clau]] amb la frase (`unwrap`, [[glossary#argon2id|argon2id]] i ChaCha20-Poly1305,
     uns 2 segons expressament). Una frase equivocada és `BAD_SECRET` i es compta;
   - comprova que la contrasenya nova és prou forta, i després crida `Homekey.change_password`: afegeix un [[glossary#protector|protector]] de contrasenya nou
     segellat amb la contrasenya nova, executa `chpasswd`, i només llavors elimina l'antic protector de contrasenya. Un tall de corrent entremig
     deixa sempre una contrasenya que obre la carpeta personal. Manté el `must_change` del fitxer de clau tal com era
     (`clear=False`): la frase que s'ha fet servir pot ser la que va veure un administrador, de manera que una persona que encara havia de triar la seva
     pròpia contrasenya i frase se'ls demana al proper inici de sessió com abans ([[people-and-homes#must-change]]).
9. La clau pròpia de la carpeta personal no canvia mai, de manera que **res de la carpeta personal es torna a xifrar** i no es perd cap fitxer. L'antiga contrasenya
   simplement deixa d'obrir-la. Com amb tots els canvis de contrasenya, el canvi s'anota per a l'altra ranura del sistema
   abans que s'executi `chpasswd`, i es porta a aquella ranura després, de manera que no continuï acceptant l'antiga contrasenya després d'un
   reinici (`then_stale_other`; vegeu [[updates]]).
10. Si té èxit, la consola esborra el recompte d'inicis de sessió fallits de la persona (`reset_faillock`: `faillock --user NAME --reset`).
    Sense això, els intents equivocats fets amb la contrasenya oblidada podrien bloquejar la nova. Diu «Your new
    password is ready» (La teva contrasenya nova és a punt) i espera Intro.
11. **osyr-getty** acaba i systemd el torna a iniciar: la pantalla d'inici de sessió torna, i la persona inicia sessió amb la contrasenya
    nova com a [[when-you-log-in]].

La frase continua sent vàlida. Si una persona en vol una de nova, `osyr people recovery` la substitueix (això és `cmd_recovery`; després
d'això l'antiga frase deixa de funcionar).

:::why
La recuperació s'executa en una consola de text, com a root, iniciada per `osyr-getty`, i no dins de la pantalla gràfica. La
pantalla no té privilegis expressament: és un compte sense contrasenya, sense carpeta personal i sense xarxa. Un pas que necessita
root i maneja una [[glossary#recovery-phrase|frase de recuperació]] no hi pertany. El cost és que la pantalla acaba un moment; el guany és
que el codi de la pantalla no veu mai una frase.
:::

## Camí 2: sense frase, un administrador restableix {#reset}

Si la frase també es perd, ningú no pot obrir els fitxers: la clau que els obre només és segellada per la
contrasenya i la frase, i no hi ha cap còpia d'administrador ([[people-and-homes#recovery]]). El que un administrador
pot fer és començar la persona de nou.

1. Un administrador, en un terminal, executa `osyr people password NAME` (`password` a
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#password}}). Imprimeix clarament que els fitxers de la persona s'han perdut per a ella,
   que es mouen a part **encara xifrats**, i que el «forgot password» de la pantalla d'inici de sessió és millor si la frase
   existeix. Pregunta `[y/N]`.
2. **osyr** inicia **osyr-people-root** amb `sudo`; sudo demana la contrasenya pròpia de l'administrador
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}}). `root_password` es nega a restablir **un mateix** (`SELF`: fes servir `passwd`)
   i demana la contrasenya nova dues vegades.
3. Dins del canvi que s'anota per a l'altra ranura (`accounts_changing`), l'ajudant
   **osyr-homekey reset** (`Homekey.cmd_reset`) es nega mentre la persona és connectada (`BUSY`), després acaba qualsevol programa seu
   i treu la clau si encara és al kernel ([[people-and-homes#sweep]]), i mou l'antiga carpeta personal **i el seu fitxer de clau junts** a `/home/.osyr-removed/NAME-DATE-TIME`. Si la frase
   apareix més tard, aquella carpeta encara es pot obrir amb ella.
4. `cmd_reset` després crida `make_home` com per a una persona nova: una carpeta personal nova, buida i xifrada, un fitxer de clau nou amb una frase
   de recuperació nova, i `must_change=True`, com per a una persona que afegeix un administrador: la contrasenya l'ha triada un
   administrador, no la persona.
5. La frase nova es mostra i se'n comproven dos grups (`confirm_phrase`, amb `temporary=True`), com a
   [[when-a-person-is-added]]: és temporal, i **osyr** ho diu: «At the next login NAME chooses a password of
   their own and gets a recovery phrase of their own: the ones shown here then stop working.» (Al proper inici de sessió NAME tria una contrasenya
   pròpia i obté una frase de recuperació pròpia: les mostrades aquí deixen aleshores de funcionar.)
6. La persona inicia sessió amb la contrasenya que ha triat l'administrador. **osyr-homekey open** informa `must_change`, de manera que
   **osyr-session** inicia `forced_change_main` abans de l'escriptori: la persona ha de triar una contrasenya pròpia,
   no la mateixa de nou (`SAME_PASSWORD`). `osyr-homekey passwd` substitueix també la frase de recuperació i esborra
   l'indicador en la mateixa escriptura, i la persona veu la seva frase nova una vegada i torna a escriure dos grups. Si deixa
   la contrasenya buida o falla cinc vegades, la sessió acaba.

Una persona la carpeta personal de la qual es va fer abans de la v0.60 (una carpeta simple, sense fitxer de clau) és més senzill: només canvia la contrasenya del
compte, no es mou res, i `osyr people password` ho diu al seu resultat.

## Què no pot fer un administrador {#limits}

- Un administrador **no pot** llegir els fitxers d'una persona, ni tornar la contrasenya antiga: no existeix cap còpia de la clau fora dels
  dos protectors segellats.
- Un administrador **no pot** restablir la seva pròpia contrasenya amb l'ordre; necessita la frase, o un altre
  administrador.
- Una persona que no té ni la contrasenya ni la frase perd els seus fitxers. El restabliment només conserva la còpia xifrada perquè
  una frase trobada més tard encara funcioni.

Les proves dels dos camins són a `tests/login_cases.py` (la consola) i `tests/homekey_cases.py` (`recover`,
`reset`), executades amb el kernel fals descrit a [[tests-and-bench]].
