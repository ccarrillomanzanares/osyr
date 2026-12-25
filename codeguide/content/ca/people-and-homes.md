---
id: people-and-homes
title: Persones, carpetes personals xifrades i recuperació
short: Persones i carpetes
summary: Com un ordinador serveix diverses persones: comptes i administradors, una carpeta personal xifrada amb la clau pròpia de cada persona, com l'inici de sessió l'obre, la frase de recuperació i com les dues ranures del sistema coneixen les mateixes persones.
commit: 4d608411
---

## Per què existeix aquesta peça {#why}

Fins a la versió 0.60, OSYR tenia un sol compte, anomenat `osyr`, i tot estava escrit per a ell. Sovint una llar
comparteix un ordinador, de manera que des de la v0.60.0 un OSYR instal·lat pot tenir diverses **persones**. Cadascuna té un nom, una contrasenya
i una carpeta personal que les altres no poden llegir.

Dues idees donen forma al codi:

- **Una carpeta personal només s'obre amb la contrasenya de la seva persona.** Els fitxers de `/home/<nom>` estan xifrats amb una clau que
  només es guarda en forma segellada. La contrasenya d'inici de sessió la desfà. Ningú més en té una còpia, ni tan sols un administrador.
- **L'assistent no gestiona mai les persones.** Afegir una persona, treure'n una o reiniciar una contrasenya ho fa una persona,
  en un terminal, amb la contrasenya d'un administrador. L'assistent només pot llistar qui fa servir l'ordinador.

El llapis USB no canvia: continua tenint una persona, `osyr`, una carpeta personal normal (no xifrada) i un inici de sessió automàtic.
Diverses persones necessiten OSYR instal·lat en un disc ([[install-and-first-start]]).

## Persones i administradors {#roles}

Una **persona** és un compte Linux normal que és membre del grup `osyr-people`, amb un número d'usuari (uid)
entre 1000 i 59999 i una carpeta personal de mode 0700 (només el seu propietari hi pot entrar). Un **administrador** és una persona que és
també al grup `wheel`. Aquestes regles s'escriuen una sola vegada, a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py}}
(`GROUP`, `ADMIN_GROUP`, `FIRST_UID`, `LAST_UID`), i tots els altres programes les hi llegeixen. La funció
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#people}} llista les persones directament de
`/etc/passwd` i `/etc/group`; mai no mira dins d'una carpeta personal. El número fix del grup és a
{{file:board/osyr/users.txt}}.

Només un administrador pot afegir o treure persones, actualitzar el sistema i canviar els models. Sempre hi ha com a mínim un
administrador: treure o degradar l'últim es rebutja.

L'ordre per a tot això és `osyr people`, a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py}}:

| Ordre | Qui | Què fa |
| --- | --- | --- |
| `osyr people list` | tothom, l'assistent també | noms i qui administra; res més |
| `osyr people add NOM [--admin]` | un administrador, en un terminal | una persona nova amb una carpeta personal xifrada |
| `osyr people remove NOM` | un administrador | pregunta cada vegada: guardar a part la carpeta personal xifrada, o esborrar-la |
| `osyr people admin NOM on\|off` | un administrador | fa que una persona sigui administradora o no |
| `osyr people password NOM` | un administrador | un reinici per a qui ha perdut la contrasenya i la frase (els seus fitxers antics queden bloquejats) |
| `osyr people recovery` | la persona | una frase de recuperació nova per a un mateix |

### Dues meitats: la part de davant i l'ajudant de root {#root-helper}

`osyr people` s'executa com la persona que l'ha escrit. Per a cada canvi arrenca l'ajudant de root
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} mitjançant `sudo`, i `sudo` demana la contrasenya
**pròpia** de l'administrador (a propòsit no hi ha cap regla que ho eviti). El codi de l'ajudant viu al mateix
fitxer, `people.py` (`root_main`, `root_add`, `root_remove`...), de manera que l'instal·lador i l'ordre executen exactament els mateixos
passos.

:::why
Un ajudant de root cridat amb `sudo` manté petita i comprovada la part perillosa: és l'únic codi que executa
`useradd` i `userdel`, comprova cada nom amb
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}} (minúscules, no un nom de sistema, que no
comenci amb un punt), i els secrets arriben a altres programes només per la seva entrada estàndard, mai en una línia d'ordres on
altres programes els podrien veure. L'ajudant també es fa a si mateix «no bolcable» (`undumpable` a `osyr-people-root`), de manera que
cap altre programa pugui llegir la seva memòria mentre hi ha una contrasenya.
:::

L'assistent no pot arribar a res d'això. `osyr-chat` rebutja totes les ordres `osyr people` excepte `list` abans que
s'executin (busqueu `words[:1] == ["people"]` a {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat}}), i diu al
model que doni a la persona l'ordre perquè l'escrigui. Vegeu [[guards]] per a la regla general.

## Dues capes de xifratge {#two-layers}

Un disc instal·lat amb xifratge té dos panys, un dins de l'altre:

1. **El volum `/home`** ([[glossary#luks|LUKS2]], fet per `osyr-install`). Tothom qui arrenca l'ordinador escriu la seva contrasenya
   d'arrencada. Protegeix el que pertany a la màquina: claus del wifi, aparellaments Bluetooth, el diari del sistema, els
   prompts desats del model (només es conserven en un ordinador d'una persona, amb el nom del número d'aquella persona: `prefix-u<uid>-...` i, a la v0.72.0, `head-u<uid>-...`, vegeu `slot_file_ok` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#slot_file_ok}} i [[model-server#saved-prompts]]), i les claus segellades de les persones. És el pany de la llar, no el d'una persona.
2. **La carpeta personal de cada persona**, `/home/<nom>`. És una carpeta xifrada pel mateix kernel de Linux (*[[glossary#fscrypt|fscrypt]]*, política
   versió 2: AES-256-XTS per als continguts, AES-256-CTS per als noms de fitxer) amb la seva pròpia clau aleatòria de 64 bytes. Sense
   aquesta clau, els fitxers i fins i tot els seus noms són il·legibles, per a una altra persona, per a un administrador mentre la persona
   no té la sessió iniciada, o per a algú que té la [[glossary#start-up-passphrase|contrasenya d'arrencada]] i arrenca un altre sistema.

Aquest capítol tracta la segona capa. La primera és a [[install-and-first-start]].

## El fitxer de clau {#key-file}

La clau de la carpeta personal no s'emmagatzema mai tal com és. Es guarda en un **fitxer de clau**, un per persona, a
`/home/.osyr-state/homekeys/` (carpeta de root, mode 0700; fitxers 0600). Aquesta carpeta és al volum `/home`
xifrat, de manera que les dues ranures del sistema veuen els mateixos [[glossary#key-file|fitxers de clau]] ([[boot-and-slots]]).

Un fitxer de clau és un petit document JSON (`validate_keyfile` a `multiuser.py` en comprova la forma exacta). Conté l'uid,
el nom i la carpeta personal de la persona, un identificador aleatori de la carpeta (que també és el nom del fitxer), l'identificador de la clau al kernel
(`key_id`), i una llista de **protectors**. Un [[glossary#protector|protector]] és la clau de la carpeta personal segellada amb un secret:

- un protector `password`, segellat amb la contrasenya d'inici de sessió;
- un protector `recovery`, segellat amb la [[glossary#recovery-phrase|frase de recuperació]] de la persona.

Per segellar, l'ajudant converteix el secret en una clau d'embolcall de 32 bytes amb **argon2id** (una funció deliberadament lenta,
de manera que provar contrasenyes fora de línia costa temps i memòria), i després xifra la clau de la carpeta personal amb **ChaCha20-Poly1305**.
Els paràmetres són constants a `multiuser.py`: `KDF_T = 2`, `KDF_M_KIB = 327680` (320 MiB de memòria), `KDF_P = 1`,
mesurats en uns 2 segons per intent al portàtil de prova més lent. Un fitxer de clau per sota dels mínims de `FLOORS` es rebutja com a
massa feble (`PARAMS_TOO_WEAK`).

Cada segell també autentica una etiqueta, construïda per {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#aad}}
a partir de la versió, l'uid, el nom, l'identificador de la carpeta, l'identificador de la clau, el tipus i els paràmetres d'[[glossary#argon2id|argon2id]]. Un protector copiat al fitxer d'una altra persona,
convertit en un altre tipus o amb paràmetres més febles no s'obre, doncs.

:::note
Escriure un fitxer de clau és atòmic (`write_keyfile` a `homekey.py`): un fitxer temporal, `fsync`, canvi de nom, després `fsync` de
la carpeta, tot sota un bloqueig (`flock` a `homekeys/.lock`). Un tall de corrent deixa o el fitxer antic o el nou,
mai la meitat de cadascun.
:::

## osyr-homekey: l'únic programa que toca claus {#helper}

Tota la feina amb claus la fa un únic programa de root, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, el codi del qual
és {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}. Les seves ordres es llisten a la seva pròpia capçalera:
`create`, `open`, `check`, `close`, `lock`, `sweep`, `passwd`, `recover`, `recovery`, `reset` i `status`.

Les seves regles, des de dalt de `homekey.py`:

- primer s'enfortirà a si mateix (`harden()`: sense bolcat de memòria, no bolcable), abans de llegir cap secret;
- els secrets vénen només per l'entrada estàndard, un per línia, i una frase de recuperació nova surt només pel descriptor de fitxer 3;
  es guarden en memòries intermèdies `bytearray` i s'esborren després de l'ús;
- la clau va al kernel mitjançant una crida `ioctl` d'aquest mateix procés (`Kernel.add_key`), de manera que cap altre programa mai
  la veu;
- la persona per a qui treballa ve de l'entorn de [[glossary#pam|PAM]] (`PAM_USER`) o, mitjançant `sudo`, de `SUDO_UID`, mai d'un
  nom a la línia d'ordres per a aquestes ordres;
- respon amb una línia JSON, `{"ok": ..., "code": ...}`, com fa l'ordre `osyr` ([[osyr-cli]]).

Tot el que toca el sistema passa per una sola classe, `System`, de manera que les proves poden substituir el kernel i els
programes per dobles (`tests/doubles/fscrypt_fake.py`) i executar-ho tot sense root.

### Fer una carpeta personal {#create}

`osyr people add` demana dues vegades la contrasenya nova i la comprova (`password_problem` a `people.py`: com a mínim 12
caràcters, no el nom d'usuari, no una contrasenya comuna ni de fàbrica, la regla és a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}). Després `create_account`:

1. executa `useradd -M` (encara sense carpeta personal) amb un número d'usuari mai donat abans (`next_uid`) i els grups
   `osyr-people` i, per a un administrador, `wheel`. El compte encara no pot iniciar sessió;
2. crida `osyr-homekey create`, el `make_home` del qual fa la carpeta buida, crea una clau aleatòria, l'afegeix al
   kernel, fixa la política de xifratge a la carpeta buida, escriu el fitxer de clau amb tots dos protectors, copia
   `/etc/skel` a la carpeta personal **mentre la clau és carregada**, torna a treure la clau i només llavors dona la carpeta a la persona (cap procés d'aquest uid no hi pot entrar mentre la clau és carregada) i posa la contrasenya amb `chpasswd` (per la seva entrada estàndard). `osyr people add` el crida com
   `osyr-homekey create NOM --must-change` (`create_account(..., must_change=True)` a `_add`), de manera que el fitxer de clau queda
   marcat `must_change`: la contrasenya és la de l'administrador, no la de la persona (vegeu «Contrasenyes», més avall). La
   primera persona de l'instal·lador va escriure la seva contrasenya, de manera que l'instal·lador deixa la marca apagada;
3. torna a posar la contrasenya mitjançant `chpasswd` i esborra tots els camps de caducitat de contrasenya amb `chage`, perquè
   un canvi forçat a OSYR només és mai el `must_change` del fitxer de clau, mai la caducitat del fitxer shadow.

La frase de recuperació es mostra una vegada al terminal (14 grups de 4 caràcters, `phrase_of` a `multiuser.py`), i
l'administrador n'ha de tornar a escriure dos grups (`confirm_phrase`). Si això falla, tot es desfà
(`undo_create`): mai no es deixa enrere un compte sense una carpeta personal que funcioni i una frase apuntada. Per a `add` i per a
un reinici, `confirm_phrase(..., temporary=True)` diu que la frase és **temporal**: l'administrador la dona a la
persona amb la contrasenya, i totes dues deixen d'obrir la carpeta personal al primer inici de sessió de la persona, que fa una frase
pròpia (vegeu «Contrasenyes», més avall).

## Obrir la carpeta personal en iniciar la sessió {#login-open}

Els programes d'inici de sessió (la pantalla gràfica d'inici de sessió i el `login` de text) fan servir PAM, la biblioteca estàndard de Linux que executa una
llista de comprovacions, la *pila*, escrita a `/etc/pam.d/greetd` i `/etc/pam.d/login`. OSYR hi afegeix el seu propi petit mòdul
PAM, `pam_osyr_home.so`, escrit en C a {{file:package/osyr-pam-home/src/pam_osyr_home.c}}. No conté cap
criptografia: només guarda un moment la contrasenya i executa `osyr-homekey`.

| Pas de PAM | Línia | Què passa |
| --- | --- | --- |
| `auth` | `pam_osyr_home.so stash` | després que s'ha acceptat la contrasenya, se'n guarda una còpia a la memòria (`pam_sm_authenticate`) |
| `account` | `pam_osyr_home.so check` | `osyr-homekey check`: el fitxer de clau hi és i és vàlid? Un fitxer de clau que falta, malmès o massa feble deixa passar l'inici de sessió igualment: la sessió s'obre llavors bloquejada i ho diu |
| `session` | `pam_osyr_home.so open` | `osyr-homekey open` rep la contrasenya per la seva entrada estàndard; la còpia s'esborra |
| final de la sessió | (la mateixa línia) | `osyr-homekey close`: si aquesta era l'última sessió de la persona, acaba els seus programes i treu la clau ([[people-and-homes#sweep]]) |

`cmd_open` a `homekey.py` torna a comprovar el compte (no bloquejat ni caducat a `/etc/shadow`), desfà el segell de la clau amb
la contrasenya, comprova que l'identificador de la clau sigui el del fitxer de clau **i** el que anomena la política de la
carpeta personal (`give_key`), i només llavors la dona al kernel. Tota la seqüència, pas a pas, és el recorregut
[[when-you-log-in]].

Si la carpeta personal no es pot obrir (un fitxer de clau que falta, una discrepància), l'inici de sessió tanmateix reïx, però el mòdul posa
`OSYR_HOME_LOCKED=1` a l'entorn de la sessió. `osyr-session` mostra llavors «your home could not be opened» (la teva carpeta personal no s'ha pogut obrir) i
ofereix tancar la sessió, i mai no executa res de la carpeta personal bloquejada ([[login-and-session]]).

:::why
La carpeta personal s'obre al pas `session`, no a `auth`, de manera que només s'obre per a un inici de sessió que PAM ha acceptat del tot: les
comprovacions de compte (`account`) van primer. Fer-ho en aquest ordre vol dir que no cal reparar res després. I el
mòdul mateix es manté petit i sense criptografia; tot el codi delicat és en un sol ajudant Python amb proves natives.
:::

### Tornar a bloquejar les carpetes personals {#sweep}

`close` s'executa quan acaba una sessió, cridat pel mòdul PAM dins del programa d'inici de sessió que s'està acabant, i bloqueja la carpeta personal
allà mateix, tret que la persona tingui una altra sessió oberta. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.live_sessions}} ho decideix
a partir dels fitxers de logind a `/run/systemd/sessions`. Tres menes de sessió no compten:

- una que logind ja marca com a tancant-se;
- la sessió del gestor de serveis propi de la persona (`systemd --user`; les classes de `NOT_THE_PERSON`), que continua
  «activa» uns 10 segons després de l'últim tancament de sessió;
- per a `close`, la mateixa sessió que s'està tancant. El fitxer de logind encara diu «active» fins que el programa d'inici de sessió s'acaba, així que
  `close` la reconeix pel seu líder: el procés que ha cridat l'ajudant.

Qualsevol altra classe de sessió, incloosa una de desconeguda, manté la carpeta personal oberta. Fins a la v0.74.0 les dues últimes sí que comptaven, així que
`close` deixava la carpeta personal oberta, i només la neteja del minut següent la bloquejava.

Com a segona línia de defensa, `osyr-homekey sweep` treu la clau de cada persona que **no** té cap sessió de logind.
S'executa cada minut ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-homekey-sweep.timer}}), i `osyr-getty` l'executa cada
vegada que apareix la pantalla d'inici de sessió.

Abans de treure una clau s'acaben els programes que queden de la persona, perquè el kernel no pot oblidar del tot una clau mentre
hi ha fitxers oberts amb ella. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.kill_uid}} ho fa en dos passos (nou a la v0.75.0): primer SIGTERM,
el senyal que demana a un programa que acabi, i després, al cap de 5 segons com a màxim (`KILL_GRACE`, un sol límit per a tota l'execució,
per moltes persones que bloquegi una neteja), SIGKILL per al que quedi. Continua tan bon punt tots s'han acabat. Si la
persona torna a iniciar sessió durant aquesta espera, `close` i `sweep` no maten res més i deixen la carpeta personal oberta. Quan la clau
encara s'usa després d'això, `lock_key` espera 2 segons i ho torna a provar una vegada, aquesta amb SIGKILL a l'acte; si
també falla, la resposta és `BUSY`, i la neteja següent ho torna a provar.

:::why
`close` no demana a logind que acabi les sessions de la persona (`loginctl terminate-user`): l'ajudant i el programa d'inici de sessió
s'executen dins de la sessió que s'està tancant, i systemd els acabava amb ella abans que es tragués la clau. Només les ordres
`lock` i `reset`, que s'executen des de fora, ho demanen primer a logind, i li donen com a màxim 10 segons (`LOGINCTL_WAIT`).
:::

A cada arrencada, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-linger-clear.service}} treu qualsevol
ajust de «linger» d'una persona (el linger mantindria els seus programes en marxa després de tancar la sessió, i per tant la seva carpeta personal oberta).

## Contrasenyes {#passwords}

La contrasenya d'una persona és ara també la clau dels seus fitxers. Per tant només pot canviar mitjançant `osyr-homekey`, que manté
sincronitzats el fitxer de clau i el compte:

- `passwd` és el petit programa propi d'OSYR ({{file:board/osyr/rootfs-overlay/usr/bin/passwd}}), no l'habitual amb setuid.
  Crida `sudo osyr-homekey passwd`; la regla de {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-homekey}}
  deixa que cada persona executi exactament això sense contrasenya (i `recovery` i `status`, també només per a si mateixa), i
  l'ajudant comprova ell mateix la contrasenya vella.
- Les piles de PAM denegen qualsevol altra manera de canviar la contrasenya d'una persona (`pam_deny.so` per als membres d'`osyr-people`).
- `change_password` afegeix primer el protector nou, després executa `chpasswd`, i després treu el protector vell. Una fallada entre
  dos passos qualssevol deixa una contrasenya que encara obre la carpeta personal; el proper inici de sessió ho ordena (`heal`).
- Les contrasenyes velles errònies es compten per persona i per ordre (`tries_allowed`): 5 en 15 minuts, després un intent per
  minut (`TRIES_FREE`, `TRIES_WINDOW`, `TRIES_SLOW_EVERY` a `multiuser.py`).

### El primer inici de sessió després que un administrador hagi triat la contrasenya {#must-change}

Quan un administrador tria la contrasenya d'una persona, el fitxer de clau porta `must_change`: per a una persona afegida amb
`osyr people add`, i després d'un reinici amb `osyr people password` (`cmd_reset` fa la carpeta personal nova amb
`must_change=True`). L'administrador ha vist llavors la contrasenya i la frase de recuperació, de manera que al següent inici de sessió
la persona en rep totes dues de pròpies, abans que arrenqui l'escriptori (`forced_change_main` a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}}; en una consola de text els mateixos passos, vegeu
[[login-and-session]]). `cmd_passwd` a `homekey.py`, mentre `must_change` està posat:

1. rebutja la mateixa contrasenya una altra vegada (`SAME_PASSWORD`, comparada amb `hmac.compare_digest`; no canvia res);
2. fa un secret de recuperació nou (`new_phrase_secret`) i el segella **abans** que s'escrigui res;
3. crida `change_password` amb aquest secret: la seva última escriptura del fitxer de clau treu el protector de contrasenya vell, posa el nou
   protector de recuperació al lloc del vell **i** esborra `must_change`, tot en una sola escriptura atòmica. Així mai no hi ha
   una marca esborrada amb la frase de l'administrador encara vigent;
4. dona la frase nova una vegada: pel descriptor de fitxer 3, o, mitjançant `sudo` (que tanca el descriptor 3), com a `"phrase"` a la
   seva resposta JSON.

Després qui l'ha cridat mostra la frase i en demana dos grups (`own_phrase_step` a `people.py`, amb
`show_new_phrase`: fins a cinc rondes). Abans de cridar l'ajudant, qui crida escriu un fitxer de recordatori a la carpeta personal
de la persona, `~/.local/state/osyr/phrase-due` (`PHRASE_DUE`, `mark_phrase_due`), i només el treu quan la frase s'ha
tornat a escriure (`phrase_done`). Si la frase no s'ha vist mai (un tall de corrent, Ctrl+D), el proper inici de sessió troba el recordatori i
en fa una altra amb `osyr-homekey recovery` (`phrase_due_main` a `login.py`); això mai no acaba la sessió. El
recordatori és només un recordatori, no un bloqueig: la frase de l'administrador ja va deixar de funcionar al pas 3. El que canvia són els protectors que embolcallen la clau de la carpeta personal, no la clau mateixa (vegeu [[people-and-homes#limits]]).

El mateix primer canvi també pot passar a `passwd` (pregunta a `osyr-homekey status` si `must_change` està posat,
`first_change`; només compta la fila de qui crida, perquè l'`status` d'un administrador llista tothom) i a `osyr-firstboot` ([[install-and-first-start]]). La primera persona de l'instal·lador va triar la seva pròpia
contrasenya, de manera que no se li torna a demanar.

## Recuperació {#recovery}

- **Contrasenya oblidada, amb la frase a mà.** L'última opció de la pantalla d'inici de sessió, «Forgot your password?» (Has oblidat la contrasenya?), acaba la pantalla
  i `osyr-getty` executa una consola de text (`recover_console` a `login.py`). Demana el nom, la frase i una contrasenya
  nova, i `osyr-homekey recover` (`cmd_recover`) desfà el segell de la clau amb la frase i canvia la contrasenya com
  més amunt, però conserva `must_change` com era (`clear=False`): la frase feta servir pot ser la que ha vist un administrador, de manera que
  el canvi del primer inici de sessió encara ve. El seu servei PAM, {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, és estret a propòsit: no
  autentica ningú i només pregunta si el compte es pot recuperar. Vegeu
  [[when-you-forget-your-password]].
- **Una frase nova.** `osyr people recovery` demana la teva contrasenya i substitueix el teu protector de recuperació (`cmd_recovery`):
  la frase vella deixa de funcionar. Quan s'ha tornat a escriure, també treu un recordatori `phrase-due`.
- **Ni contrasenya ni frase.** Un administrador executa `osyr people password NOM`. `cmd_reset` mou la carpeta personal vella
  **i el seu fitxer de clau junts** a `/home/.osyr-removed/<nom>-<data>-<hora>` (encara es pot obrir si la frase apareix) i
  fa una carpeta personal nova i buida. No hi ha cap còpia d'administrador de la clau de ningú: això trencaria el sentit de tot plegat.

`osyr people remove` pregunta cada vegada si es vol guardar la carpeta personal: les carpetes guardades van a la mateixa carpeta `/home/.osyr-removed/`
amb el seu fitxer de clau al costat (`_remove_files` a `people.py`).

## Les dues ranures del sistema coneixen les mateixes persones {#both-slots}

OSYR té dues ranures del sistema, A i B ([[boot-and-slots]]). Els comptes (`/etc/passwd`, `/etc/shadow`, `/etc/group`,
`/etc/subuid`, `/etc/subgid`) viuen dins de cada ranura, però les carpetes personals i els fitxers de clau es comparteixen. Si s'afegís una persona
a A i l'ordinador arrenqués després B, B no la coneixeria, o encara acceptaria una contrasenya vella.

Per això cada canvi de compte **s'apunta abans de fer-lo** (`accounts_changing` a `people.py`, una nota a
`/home/.osyr-accounts/pending`), i després es porta a l'altra ranura (`accounts_carry`). Si se'n va el corrent entremig, la
propera arrencada troba la nota: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} executa
`osyr update image accounts` abans de qualsevol inici de sessió i fusiona els comptes (`merge_accounts` a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py}}). Les regles de fusió (qui conserva l'administració quan els dos
costats han canviat, quina contrasenya guanya) són llargues i precises; són a `docs/MULTIUSER-PLAN.md`, secció 2.3.5, i a
[[updates]].

## Què protegeix això, i què no {#limits}

Els fitxers d'una persona són segurs davant de qualsevol que tingui l'ordinador mentre aquella persona **no té la sessió iniciada**, amb o sense la
contrasenya d'arrencada. **No** són segurs davant d'un administrador mentre la persona té la sessió iniciada (root pot llegir una
carpeta personal oberta), ni davant d'un administrador que canviï el sistema per capturar la contrasenya al proper inici de sessió. Suspendre conserva
les claus a la memòria. Fins que una persona afegida o reiniciada per un administrador no hagi iniciat sessió una vegada, la contrasenya i la
frase que ha vist l'administrador continuen obrint aquella carpeta personal. El primer canvi substitueix la contrasenya i la frase que desembolcallen la clau de la
carpeta personal, no la clau mateixa: un administrador que hagi copiat el fitxer de clau (o la clau desembolcallada: coneixia la contrasenya
i és root) abans d'aquell primer inici de sessió pot obrir la carpeta personal després, sense canviar el sistema. Una clau nova en el primer
canvi és feina planificada (`docs/MULTIUSER-PLAN.md`, 3.3). Un inici de sessió per SSH no té cap pas de carpeta personal (`/etc/pam.d/sshd` no té
`pam_osyr_home.so`), de manera que ni obre la carpeta personal ni demana el canvi del primer inici de sessió. La llista completa i honesta és a
`docs/SECURITY.md`, capa 16.

## On mirar després

- La pantalla d'inici de sessió i la sessió: [[login-and-session]].
- Les comprovacions que `osyr security status` fa a les carpetes personals (política, protector de recuperació, sense linger): [[security-hardening]].
- Les proves: `tests/people_cases.py`, `tests/homekey_cases.py`, `tests/pamhome_cases.py`, `tests/multiuser_cases.py`
  ([[tests-and-bench]]).
