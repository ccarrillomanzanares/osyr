---
id: when-a-person-is-added
title: Què passa quan un administrador afegeix una persona
summary: D'osyr people add al terminal fins al primer inici de sessió de la persona nova: sudo, el compte, la carpeta personal xifrada, la frase de recuperació i l'altra ranura.
commit: c450bb41
---

Aquest recorregut segueix una ordre, `osyr people add ana`, escrita per un administrador en un OSYR **instal·lat**, fins que
l'Ana inicia sessió per primera vegada. (Al llapis USB l'ordre es refusa: el llapis només té una persona.) Els noms en
negreta són els programes que actuen a cada pas. Què són les peces, i per què una carpeta personal es xifra per persona, és a
[[people-and-homes]]; aquesta pàgina només segueix l'ordre dels esdeveniments.

## Abans que s'executi res {#before}

1. L'administrador obre un terminal i escriu `osyr people add ana` (afegeix `--admin` perquè l'Ana també sigui administradora).
   **osyr** ([[osyr-cli]]) troba l'ordre a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#add}}. Es nega
   a continuar sense terminal (`NEEDS_TERMINAL`: les preguntes mai es fan al xat, i l'assistent només
   pot executar `osyr people list`) i al llapis (`STICK`). També comprova ja el nom
   (`name_refusal` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}}: lletres minúscules, dígits, `_` i
   `-`, fins a 32 caràcters, no un nom de sistema, no un compte existent).
2. **osyr** crida `run_root`, que inicia l'ajudant de root {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} mitjançant
   `sudo`. **sudo** demana la **pròpia** contrasenya de l'administrador, en aquest terminal. La regla del grup `wheel`
   és `%wheel ALL=(ALL:ALL) ALL` (`/etc/sudoers.d/wheel`): expressament no hi ha cap regla que se salti la contrasenya per a
   aquest ajudant. Qui no és administrador s'atura aquí (`NOT_ADMIN`).

## L'ajudant de root s'inicia {#root}

3. **osyr-people-root** comprova que s'executa com a root, fixa la seva umask a 0077, apaga els fitxers de bolcat i es fa «no
   bolcable» (`undumpable`), perquè cap altre programa pugui llegir la seva memòria mentre hi ha una contrasenya nova i una [[glossary#recovery-phrase|frase de recuperació]].
   Després `root_main` a `people.py` llegeix l'ordre i crida `root_add`.
4. `root_add` comprova, en ordre: que és un disc instal·lat; que el disc pot donar una carpeta personal xifrada (`encryption_problem`:
   un ordinador instal·lat abans de la v0.60 no té carpeta per a les claus de la carpeta personal, o té un `/home` fet
   sense suport de xifratge, i se li diu que reinstal·li); i el nom de nou, ara amb els fitxers de comptes reals.
5. Demana la contrasenya de l'Ana, dues vegades (`ask_new_password`, tres intents). La regla (`password_problem`): almenys
   `PASSWORD_MIN_LEN` (12) caràcters, i res que `factorypw.refusal` rebutgi (la [[glossary#factory-password|contrasenya de fàbrica]], el
   nom, una fila del teclat, una paraula que tothom prova). El motiu és estricte: aquesta contrasenya també és la clau dels fitxers de l'Ana.

## Es fan el compte i la carpeta personal {#create}

6. Abans que canviï res, `accounts_changing` crida `accounts_note`, que escriu una línia al fitxer de pendents a
   `/home` dient que els comptes d'aquesta ranura estan a punt de canviar. Les dues ranures del sistema veuen `/home`, de manera que si falta el corrent
   a mig camí l'altra ranura ho sap igualment ([[boot-and-slots]]).
7. `create_account` tria el número d'usuari (`next_uid`: per sobre de qualsevol número que hagi tingut mai una persona, de manera que el número d'una
   persona eliminada no es dona mai a una de nova) i executa `useradd -M -U -u ...` amb els grups `osyr-people` (i
   `wheel` per a `--admin`). `-M` vol dir «no facis carpeta personal»: la fa l'ajudant, xifrada des del primer moment.
8. S'executa **osyr-homekey create** ([[people-and-homes#create]], codi a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}).
   La contrasenya arriba per la seva entrada estàndard; la frase de recuperació nova torna pel descriptor de fitxer 3. A `make_home`
   fa el `/home/ana` buit, tira una clau aleatòria, dona la clau al kernel, fixa la política de xifratge a la
   carpeta buida, escriu el [[glossary#key-file|fitxer de clau]] amb dos [[glossary#protector|protectors]] (un segellat per la contrasenya, un per la frase de recuperació),
   copia `/etc/skel` a la carpeta personal mentre la clau és carregada, torna a treure la clau i només llavors dona la carpeta a l'Ana i fixa la seva contrasenya amb `chpasswd`. Com que ha triat aquesta contrasenya un administrador, `create_account` la crida com
   `osyr-homekey create ana --must-change`, i el fitxer de clau es marca amb `must_change`. Després `people.py` torna a fixar la contrasenya i treu qualsevol caducitat de contrasenya (`set_password`).
9. Si alguna cosa dels passos 7 o 8 falla, el compte es torna a eliminar (`userdel`) i la carpeta personal nova i el fitxer de clau
   s'esborren: no queda cap compte que pugui iniciar sessió sense una carpeta personal xifrada.

## La frase de recuperació {#phrase}

10. **osyr-people-root** mostra la frase una vegada, al terminal: 14 grups de 4 caràcters (`phrase_of`). A
    l'administrador se li demana que l'escrigui en paper i després que torni a escriure **dos** grups triats a l'atzar
    (`confirm_phrase`, `CONFIRM_GROUPS = 2`; Intro torna a mostrar la frase, tres intents equivocats ho aturen). Quan és correcte
    la pantalla s'esborra. El text diu que la frase és **temporal** (`temporary=True`): l'administrador la dona
    a l'Ana amb la contrasenya, i només li obre els fitxers fins al seu primer inici de sessió (pas 16).
11. Si la frase no es confirma, o l'administrador escriu `cancel`, `undo_create` torna a eliminar el compte i la
    carpeta personal, i el resultat és `PHRASE_NOT_CONFIRMED`: no s'afegeix ningú. OSYR no guarda cap còpia de la frase i cap
    administrador pot obrir els fitxers de l'Ana sense ella, de manera que una frase que ningú no ha escrit seria pitjor que cap compte.

Per a instal·lacions automatitzades hi ha una segona manera: `--password-file` i `--phrase-file` junts. Llavors la frase
s'escriu en un fitxer nou amb mode 0600 (`write_new_file`) en lloc de mostrar-se.

## L'altra ranura, i el final de l'ordre {#slot}

12. `update_admins_record` actualitza la línia `ADMINS=` de `/etc/osyr/install.conf` perquè segueixi el grup
    `wheel`.
13. Quan acaba el bloc d'`accounts_changing`, `accounts_carry` marca l'arrel de l'**altra** ranura del sistema com a caducada
    (`image.mark_stale`): a la propera arrencada d'aquella ranura, **osyr-accounts-merge** hi fusiona el compte nou abans de qualsevol
    inici de sessió (`osyr update image accounts`, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}). Una persona en
    una ranura i no a l'altra és exactament el problema que això resol; les regles són a [[updates]]. Si la nota no s'ha pogut
    escriure, una addició continua igualment (una eliminació es refusaria).
14. **osyr-people-root** imprimeix una línia JSON (`{"ok": true, ...}`); **osyr** la converteix en «ana was added. ana logs
    in with that password on the login screen, and there chooses a password of their own and gets a recovery phrase
    of their own: yours then stop opening ana's files.» (ana s'ha afegit. ana inicia sessió amb aquesta contrasenya a la pantalla d'inici de sessió, i allà tria una contrasenya pròpia i rep una frase de recuperació
    pròpia: les teves deixen aleshores d'obrir els fitxers d'ana.) La part de l'administrador s'ha acabat.

## El primer inici de sessió de l'Ana {#first-login}

15. La propera vegada que apareix la pantalla d'inici de sessió, **osyr-getty** torna a llistar les persones de `/etc/passwd` i
    `/etc/group`, de manera que el nom de l'Ana hi és. El recorregut a partir d'aquí és [[when-you-log-in]]: contrasenya, [[glossary#pam|PAM]], i
    `osyr-homekey open` que desfà el segell de la clau.
16. L'administrador ha triat la primera contrasenya de l'Ana, de manera que el seu fitxer de clau porta `must_change`. Quan `osyr-homekey open`
    desfà el segell de la seva carpeta personal ho diu, i el mòdul PAM posa `OSYR_MUST_CHANGE=1` a la seva sessió. **osyr-session --login**
    li demana llavors, abans que comenci el seu escriptori, la seva contrasenya actual i una de nova pròpia
    (`forced_change_main` a `login.py`). La mateixa contrasenya de nou es refusa (`SAME_PASSWORD`). Primer escriu el
    recordatori `~/.local/state/osyr/phrase-due` a la seva carpeta personal (`mark_phrase_due`); després **osyr-homekey passwd** afegeix la
    contrasenya nova, i en una última escriptura del fitxer de clau elimina la contrasenya de l'administrador, substitueix el protector de recuperació
    per un d'una **frase nova** i esborra la marca ([[people-and-homes#must-change]]). La frase nova torna a la
    resposta de l'ajudant; l'Ana la veu una vegada i torna a escriure dos grups (`own_phrase_step`), i el recordatori desapareix. A partir
    d'ara ni la contrasenya ni la frase que l'administrador va veure obren la seva carpeta personal (la clau mateixa de la carpeta personal continua sent la mateixa:
    [[people-and-homes#limits]]). Si deixa la contrasenya
    buida, la sessió acaba i la pregunta torna al proper inici de sessió; si s'atura abans de tornar a escriure la frase,
    el seu proper inici de sessió li en fa una altra (`phrase_due_main`). En una consola de text els mateixos passos s'executen des de
    `/etc/profile.d/osyr-home.sh` ([[login-and-session#session]]). Un restabliment fet per un administrador
    (`osyr people password`) acaba igual; vegeu [[when-you-forget-your-password]].
17. La carpeta personal de l'Ana encara no té el fitxer `firstboot-done`, de manera que **osyr-firstboot** s'executa una vegada per a l'Ana: les preguntes personals
    (llengua, teclat, aspecte, i un assistent propi opcional). La seva pregunta de contrasenya s'omet, perquè la
    marca es va esborrar al pas 16. Les preguntes sobre la màquina mateixa només
    es fan a un administrador i només una vegada per màquina. Vegeu [[install-and-first-start]].

:::why
L'ordre es parteix en dues expressament. La part frontal s'executa com a administrador i només pregunta i mostra; l'ajudant de root
fa totes les coses perilloses, comprova ell mateix cada nom, i només rep secrets per l'entrada estàndard. I el
compte no queda mai a mig fer: cada pas que pot fallar va seguit del seu desfer, i l'altra ranura s'avisa
**abans** del canvi, no després, de manera que un tall de corrent no perd res.
:::

## Què pot anar malament {#fails}

| Què passa | El codi de resultat |
| --- | --- |
| un nom que no es permet, o ja usat | `BAD_NAME`, `SYSTEM_NAME`, `EXISTS` |
| la contrasenya és massa curta o massa fàcil | `WEAK_PASSWORD` |
| no s'ha triat cap contrasenya | `NO_PASSWORD` |
| la frase no s'ha tornat a escriure bé | `PHRASE_NOT_CONFIRMED` |
| una instal·lació antiga sense claus de carpeta personal | `NO_ENCRYPTION` |
| s'executa des del llapis USB | `STICK` |
| al primer inici de sessió, la contrasenya de l'administrador escrita de nou com a nova | `SAME_PASSWORD` |

Les ordres de les persones es proven sense root amb `tests/people_cases.py`, amb els dobles de
[[tests-and-bench]] fent de kernel.
