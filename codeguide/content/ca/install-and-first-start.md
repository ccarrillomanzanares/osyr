---
id: install-and-first-start
title: Instal·lar al disc i la primera arrencada
short: Instal·lació i 1a arrencada
summary: osyr-install esborra un disc i hi prepara les dues ranures del sistema i un /home xifrat; osyr-firstboot pregunta després, a la primera arrencada, la llengua, el teclat, el fus horari, la contrasenya, la xarxa i l'assistent.
commit: af94d714
---

## Per què existeix aquesta peça {#why}

OSYR es lliura com una sola imatge que graves en un llapis USB i arrenques. Això basta per provar-lo, però un llapis és lent,
fàcil de perdre i té una persona fixa amb una contrasenya que tothom coneix. Per fer servir OSYR cada dia ha d'estar al
disc de l'ordinador, amb els seus propis comptes i amb els fitxers de la persona xifrats. Dos programes ho fan:

- **`osyr-install`** s'executa una vegada, des del llapis. Esborra un disc de l'ordinador i hi copia el sistema.
- **`osyr-firstboot`** són les preguntes de la primera arrencada. S'executa la primera vegada que cada persona inicia sessió.

La resta d'aquest capítol els segueix, i després els fitxers petits que els acompanyen: la comprovació de la [[glossary#factory-password|contrasenya de fàbrica]], els
fitxers de shell de cada persona (`skel`) i alguns valors per defecte a `/etc`.

## La contrasenya de fàbrica {#factory}

La imatge porta una contrasenya coneguda: el compte `osyr` i el compte `root` tenen tots dos la contrasenya `osyr`
(`FACTORY` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}; es posa a
{{file:board/osyr/users.txt}} i al [[glossary#defconfig|defconfig]], vegeu [[build-and-image]]). Una contrasenya coneguda és un forat, de manera que tres
llocs vigilen si encara és vigent: les preguntes de la primera arrencada, l'instal·lador i `osyr sys status`.
Tots fan servir `factorypw.py`, que conté tres coses:

1. **La prova.** `still_factory()` llegeix `/etc/shadow` (així que ha de ser root) i comprova el hash de cada compte d'`ACCOUNTS`
   amb la paraula `osyr`. Python 3.13 no té el mòdul `crypt`, així que `matches()` crida la biblioteca C `libcrypt`, la mateixa
   que fa servir [[glossary#pam|PAM]], mitjançant `ctypes`. Respon cert, fals, o `None` quan no ho pot saber.
2. **La regla per a una contrasenya nova.** `refusal(password, user)` retorna `None` si la contrasenya s'accepta, o una
   frase senzilla. `refusal_code()` també dona un codi (`CODES`: `LENGTH`, `FACTORY`, `NAME`, `KEYBOARD`, `REPEATED`,
   `COMMON`). El mínim és `MIN_LEN = 12` caràcters; es rebutgen la paraula de fàbrica, el nom d'usuari mateix, files del teclat, un o dos
   caràcters repetits, i una llista de contrasenyes comunes en les set llengües. El comentari diu que no és
   un mesurador de fortalesa: tanca les portes que són obertes a tothom. Una prova comprova que `MIN_LEN` sigui igual a
   `PASSWORD_MIN_LEN` de `multiuser.py`, perquè la contrasenya d'una persona també bloqueja els seus fitxers.
3. **La marca.** `update_flag()` escriu `/run/osyr/factory-password` amb els *noms* dels comptes que encara tenen la
   contrasenya de fàbrica (mai un secret), i un segon fitxer buit, `/run/osyr/factory-checked`, que vol dir «s'ha fet la comprovació».
   `warning()` llegeix la marca per a `osyr sys status`; els usuaris normals no poden llegir el fitxer shadow, però poden llegir
   la marca.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-factory-check}} crida `update_flag()`. L'arrenca com a root
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.service}} a cada arrencada, i de nou
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.path}} sempre que `/etc/shadow` canvia
(`PathChanged`: `passwd` i `chpasswd` substitueixen aquest fitxer, de manera que l'avís desapareix tan bon punt es canvia la contrasenya).

## L'instal·lador: osyr-install {#install}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-install}} és un programa Python que s'executa com a root des del llapis
(`sudo osyr-install`). **Esborra tot el disc que se li dona**, de manera que la major part del seu codi tracta d'anar amb cura.

### El que rebutja {#refuses}

- Si `/etc/osyr/install.conf` ja existeix, és un sistema instal·lat, i s'atura.
- Si `root` encara té la contrasenya de fàbrica (`factory_problem()`), s'atura, perquè el sistema, inclòs el compte de root,
  es copia al disc. Diu a la persona que executi `osyr-firstboot --force` o `sudo usermod -L root`.
- Si falta una eina necessària (`sfdisk`, `mkfs.vfat`, `mkfs.ext4`, `cryptsetup`...) o els fitxers de [[glossary#grub|GRUB]] del disc no són a
  `/usr/lib/osyr/boot`.
- El disc d'origen, un disc de només lectura, o un de menys de 24 GB (`MIN_DISK`) el marca com a inutilitzable `disks()` i no es pot
  triar. `needed_space()` també rebutja un disc on el sistema no cap en una ranura o on quedarien menys de 2 GiB per als fitxers.
- No s'esborra res tret que la persona torni a escriure el nom del disc (`--confirm` en scripts).

### Les preguntes {#questions}

El que s'havia escrit o enganxat abans d'una pregunta senzilla es descarta, no es pren com a resposta (`yesno.typed`). Per ordre: quin disc; un resum del que hi ha i de la disposició nova; el nom del disc per confirmar; **xifrar `/home`?** (sí per defecte);
si sí, la **contrasenya d'arrencada** (`passphrase_problem()`: com a mínim `MIN_PASSPHRASE = 12` caràcters, no els mateixos pocs
caràcters una vegada i una altra, res fet majoritàriament d'«osyr», un nom d'usuari, paraules de contrasenya comunes, files del teclat o comptar; compta la longitud, no la mena de
caràcters); el nom d'usuari i la contrasenya de la **primera persona**; i, si és xifrat, la **clau de recuperació**. La persona ha de
tornar a escriure un grup de la clau, triat a l'atzar (`show_recovery_key()`), abans que s'esborri res. Amb
`--passphrase-file` la clau s'escriu en un fitxer nou (`--recovery-key-file`, mode 0600). La contrasenya d'arrencada és per a la llar:
es demana a cada arrencada, i cada persona té encara la seva pròpia contrasenya.

### El que construeix {#layout}

`partition()` escriu aquesta disposició amb `sfdisk`, amb una signatura de disc aleatòria (de manera que un llapis i un disc instal·lat no
en comparteixin mai):

| Partició | Mida | Contingut |
| --- | --- | --- |
| 1 | 256 MiB (`ESP_MIB`) | FAT32 `OSYR_EFI`: el GRUB d'UEFI, `grub.cfg` i l'estat de les ranures ([[boot-and-slots]]) |
| 2 | una vuitena part del disc, de 8 a 16 GiB (`slot_size()`) | arrel A, ext4, etiqueta `osyr-a` |
| 3 | la mateixa | arrel B, ext4, etiqueta `osyr-b`, buida fins a la primera actualització |
| 4 | la resta | `/home`, etiqueta `osyr-home` |

### Els passos d'`install()` {#steps}

1. **Alliberar el disc** (`free_disk()`: desmuntar, tancar, apagar l'intercanvi) i aturar-se si res és encara en ús, abans de tocar la taula.
   A partir d'aquí `ERASED` és cert, de manera que un missatge d'error pot dir que el disc ja no arrenca.
2. **Particionar** i fer els sistemes de fitxers.
3. **Xifrar `/home`** si es demana: `luks_format()` executa `cryptsetup luksFormat` amb les opcions de
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} (vegeu més avall), la contrasenya a la ranura de clau 0 i la [[glossary#recovery-key|clau de recuperació]] a la 1, totes dues
   per una canonada, mai per una línia d'ordres ni un fitxer. El volum de la carpeta personal es fa després amb `mkfs.ext4 -O encrypt`, de manera que
   la carpeta de cada persona pugui tenir després la seva pròpia clau ([[people-and-homes]]).
4. **Muntar** l'arrel nova, el sistema en marxa (un [[glossary#bind-mount|muntatge bind]] veu l'arrel sense el que hi ha muntat a sobre), l'[[glossary#esp|ESP]] i la carpeta personal. Després, aquest muntatge bind del sistema en marxa es fa privat (`mount --make-private`), perquè el que s'hi munti a continuació no tapi també el sistema en marxa.
5. **Amagar el que la còpia gran no s'ha d'endur.** Algunes carpetes d'aquest muntatge es cobreixen amb `tmpfs` buits (sistemes de fitxers en memòria):
   - el que és només d'aquesta arrencada: `/tmp`, `/var/tmp` (on els serveis tenen les seves carpetes temporals privades)
     i el diari (`VOLATILE_PLACES`). Arriben com a carpetes buides, `/tmp` i `/var/tmp` obertes a tothom com sempre
     (`temp_dirs()`). Copiar-les fallaria: la carpeta d'un servei desapareix quan s'atura, i journald reanomena i
     esborra els seus fitxers;
   - l'estat que els serveis en marxa reescriuen (`LIVE_STATE`: wifi, Bluetooth, crontabs, la memòria cau del model i
     `/var/lib/osyr`), que es copia a part després;
   - si és xifrat, els llocs privats de `privstate.PLACES` (wifi, Bluetooth, crontabs, diari, memòria cau del model), que
     van al volum xifrat i mai al disc en clar ([[boot-and-slots#privstate]]). Abans, `make_private_places()` crea els
     que cap servei no ha creat encara, perquè quedin tots amagats; un enllaç o un fitxer al seu camí atura la
     instal·lació.
6. **Copiar el sistema** amb `cp -a`, amb un percentatge. El `/home` del llapis USB no es copia. Després es treuen les
   màscares i `copy_live()` copia les carpetes d'estat una a una; si és xifrat, `privstate.fill()` posa les privades a
   `/home/.osyr-state`. Així es conserven les xarxes wifi del llapis USB. En tots dos casos, una carpeta en què un fitxer
   ha desaparegut o ha estat substituït durant la còpia es torna a copiar, amb `VANISH_TRIES` intents en total com a màxim (3, a
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}). Els prompts desats del model no es
   copien: la seva carpeta arriba buida. Qualsevol altre error de còpia atura la instal·lació.
7. **Fer la primera persona** dins del sistema nou (`first_person()`, amb `chroot`): treu el compte `osyr` del llapis USB,
   fa la carpeta d'estat i crida `people.create_account()` amb `admin=True`. Això fa el compte, la carpeta personal xifrada i
   la [[glossary#recovery-phrase|frase de recuperació]]. La persona ha escrit aquesta contrasenya ella mateixa, de manera que el `must_change` del fitxer de clau queda apagat (a diferència de
   `osyr people add`). La persona és administradora ([[people-and-homes]]).
   Després, **portar les respostes de la primera arrencada del llapis** (`carry_first_start()`, vegeu [[install-and-first-start#carry|més avall]]), si la primera arrencada del llapis es va acabar.
8. **Configurar l'arrel** (`configure_root()`): `/etc/crypttab`, una línia a `/etc/fstab` i `/etc/osyr/install.conf`
   (vegeu més avall).
9. **Instal·lar GRUB** (`install_grub()`): els primers 440 bytes de `boot.img` al primer sector (la taula de particions es deixa
   estar), el nucli BIOS al buit abans de la partició 1, `BOOTX64.EFI` a l'ESP, i el `grub.cfg` i el `grubenv` fets per
   `slots.grub_cfg()` i `slots.grubenv("a")` ([[boot-and-slots]]).
10. **Sincronitzar i netejar.** Tot el que és muntat es desmunta de nou a `finally`. Durant la còpia, el bloqueig de pantalla es posa en pausa
    (`/run/osyr/no-idle`), perquè la pantalla es va quedar una vegada en negre al final d'una còpia llarga.

Després la persona veu la frase de recuperació i n'ha de tornar a escriure dos grups (`check_phrase()`, fins a cinc rondes). Amb
`--user-phrase-file` la frase s'escriu en un fitxer nou.

Els fitxers que escriu a l'arrel nova:

| Fitxer | Contingut |
| --- | --- |
| `/etc/crypttab` | `home UUID=... none luks,tries=0`: systemd demana la contrasenya a la consola a l'arrencada, i de nou si s'escriu malament (root és bloquejat, de manera que el mode d'emergència no ajudaria). No hi ha `discard`, que diria a qualsevol que tingui el disc quins blocs són buits. |
| `/etc/fstab` | `/dev/mapper/home` (o el UUID simple) a `/home`, ext4, `defaults,nosuid,nodev` |
| `/etc/osyr/install.conf` | `DATE`, `DISK_ID` (la signatura), `SLOT=a`, `MODEL`, `ENCRYPTED=yes\|no`, `ADMINS=<nom>`. Mode 0644: noms i un id, cap secret. Molts programes el llegeixen per saber «aquest és un disc instal·lat». |

Ningú no inicia sessió automàticament en un disc: la pantalla d'inici de sessió ho demana ([[login-and-session]]).

### Les respostes del llapis van amb la primera persona: carry.py {#carry}

La carpeta personal del llapis no es copia, però el que va preguntar la seva primera arrencada no s'hauria de preguntar
dues vegades. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/carry.py}} té una llista explícita, i només es porta
aquesta llista:

| Resposta | Fitxer a la carpeta personal |
| --- | --- |
| idioma | `~/.config/osyr/lang` |
| teclat | `~/.config/sway/config.d/10-osyr-keyboard.conf` |
| aspecte | `~/.config/osyr/theme.conf` (i el fitxer de sway fet a partir d'ell), i `~/.config/osyr/welcome.conf`, la pantalla d'inici del xat ([[desktop#welcome]]) |
| assistent | `~/.config/osyr/ai.json`: els proveïdors, **amb les seves claus d'API**, l'actiu i el segon, la temperatura |

Les respostes de la màquina (el seu idioma, fus horari, teclat de la consola, wifi) ja són a la còpia del sistema. Res
més de la carpeta del llapis no hi va: ni els xats, ni les notes, ni el correu, ni les dades del navegador.

L'instal·lador tracta la carpeta del llapis com a dades que el seu compte podria haver preparat. `carry.read_file()`
obre cada fitxer des de la carpeta cap avall, un nom cada vegada, sense seguir cap enllaç, i només accepta un fitxer
normal per sota d'una mida màxima; després cada fitxer s'analitza (un idioma i un teclat de les llistes de la primera
arrencada, els noms propis de l'aspecte, `ai.json` camp per camp, amb adreces `http(s)` i claus sense caràcters de
control). El que s'escriu es fa amb els valors que han passat, mai amb els bytes llegits; qualsevol error a `ai.json`
deixa enrere el fitxer sencer.

Tot el que `osyr ai` podria haver escrit passa i tot el que no podria haver escrit es rebutja; un enllaç dur també es
rebutja. Cap error aquí no pot aturar la instal·lació, ni tan sols un fitxer imbricat massa endins per a l'analitzador de
JSON.

Un proveïdor a qui s'enviarien les converses (l'actiu o el segon), o un de marcat com a insegur, no es fa servir al disc
sense el sí de la persona. Abans d'esborrar res, l'instal·lador mostra cadascun amb la frase que mostra `osyr ai use`
(«Your conversations will be sent to ...», i «sense comprovar el certificat del servidor» si és insegur) i pregunta una
vegada; Retorn és sí. Amb un no, o en una instal·lació per guió (`--user`), els proveïdors s'hi porten però el disc
comença amb el model local: `active` és `local`, `second` és `off` i no hi va cap marca `insecure`. La línia que diu el
que s'ha portat anomena el proveïdor en ús i el seu servidor.

Escriure necessita la carpeta nova oberta: està xifrada amb la clau pròpia de la persona ([[people-and-homes]]).
L'instal·lador comprova que la carpeta té la seva política de xifratge, executa `osyr-homekey open` amb la contrasenya de
la persona per l'entrada estàndard (com fa el mòdul PAM de l'inici de sessió), escriu cada fitxer 0600 (les carpetes
noves 0700) a nom de la persona mitjançant un fitxer temporal que es reanomena al seu lloc, i després treu la clau ell
mateix a través del nucli, passi el que passi al voltant d'`open` (un temps esgotat, Ctrl+C, un error). Mai no fa servir
`close` ni `lock` de l'ajudant: acaben tots els processos de l'uid de la persona. Tres coses mantenen la sessió del
mateix llapis fora de la carpeta nova mentre la seva clau és carregada: tot muntatge del destí viu sota la carpeta de
l'instal·lador `/run/osyr-install`, de root i 0700 sigui quina sigui la umask (una carpeta que hi quedi i no sigui de
root atura la instal·lació abans de tocar el disc); la primera persona mai no rep l'uid del compte del llapis
(`first_person()` l'anota com a donat abans de treure el compte, de manera que rep el següent); i `osyr-homekey create`
dona la carpeta a la persona només quan la seva clau ja no hi és. Si al final falla un desmuntatge o treure la clau,
l'instal·lador ho diu i demana apagar l'ordinador abans de deixar-lo.

Quan la primera arrencada del llapis es va acabar, l'instal·lador també escriu la marca de la màquina
`/var/lib/osyr/machine-setup-done`, i el `firstboot-done` de la persona quan s'ha portat tot el que es va respondre. Diu
en una línia el que ha portat. Si alguna cosa no s'ha pogut portar, diu què i per què, la instal·lació continua i la
primera arrencada al disc torna a preguntar. Si la primera arrencada del llapis no es va acabar mai, no es porta res.

### Els paràmetres de xifratge: diskcrypt.py {#diskcrypt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} fa 33 línies i només conté els paràmetres, de manera que cap
valor per defecte d'un `cryptsetup` més nou els pugui canviar en silenci: LUKS2, el xifratge `aes-xts-plain64` amb una clau de 512 bits (XTS
la divideix, de manera que AES-256 per a les dades) i la derivació de clau `argon2id`. La seva memòria i temps es deixen a `cryptsetup`
(`PBKDF_MEMORY_KIB = None`), que mesura l'ordinador i limita la memòria per la seva RAM, de manera que un ordinador de 4 GB de 2014 encara
pot obrir el disc, en uns 2 segons. `format_options()` i `pbkdf_options()` donen les opcions de línia d'ordres;
`osyr-install` i `osyr security status` les fan servir totes dues.

:::note
Les particions d'arrel no són xifrades: OSYR arrenca sense initramfs, de manera que el kernel ha de llegir l'arrel per si mateix
([[boot-and-slots]]). Només `/home` és xifrada, i l'estat personal del sistema s'hi mou.
:::

## La primera arrencada: osyr-firstboot {#firstboot}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-firstboot}} l'arrenca `osyr-console`, la finestra de
la primera àrea de treball, abans de l'assistent ([[desktop]]). No fa res si el fitxer de marca de la persona
`~/.local/state/osyr/firstboot-done` existeix, tret que s'executi amb `--force`. Escriu aquest fitxer quan acaba bé; l'instal·lador també l'escriu, per a la primera persona, quan ha portat totes les respostes de la primera arrencada del llapis ([[install-and-first-start#carry|més amunt]]), de manera que a aquesta persona no se li torna a preguntar res.

Cada pregunta només la responen les tecles premudes després d'ella (`ask` al programa, mitjançant `yesno.typed`; v0.76.0). El
«Press Enter» del primer avís es torna a demanar mentre continuen arribant tecles, i una pregunta «[Y/n]» compta llavors com a no.

Treballa d'un de dos **modes**, segons `mode()`:

- **llapis** (*stick*): no hi ha `install.conf`, o un compte que no és a `osyr-people`. Una execució, amb els passos antics.
- **persona**: un disc instal·lat. Hi ha passos *personals* per a cada persona, i passos *de màquina* només per a un administrador
  quan la màquina no s'ha configurat (la marca de root `/var/lib/osyr/machine-setup-done`).

| Mode | Passos, per ordre |
| --- | --- |
| llapis | llengua, teclat, fus horari, contrasenya, xarxa, assistent |
| persona | contrasenya (només si un administrador l'ha triada per a ella), llengua (la seva), teclat, aspecte, el seu propi assistent; després, per a un administrador en una màquina no configurada encara: llengua (la de la màquina), fus horari, xarxa, assistent |

Cada pas és una funció. Què fan:

- **Abans de començar:** un avís que OSYR és en desenvolupament, pot cometre errors, i que no li donis dades sensibles. El xat el torna a mostrar una sola vegada i només a una persona sense rastre d'aquest pas (sense la marca `firstboot-done`, per exemple un xat obert abans que s'executés el primer inici), i després ho recorda (`welcome.disclaimer_due()`, [[desktop#welcome]]).
- **Llengua** (llapis, màquina): escriu `/etc/locale.conf` mitjançant `sudo`. La llengua pròpia d'una persona va a `~/.config/osyr/lang` (`LANG=xx_YY`), que llegeix
  `osyr-session`. Les set llengües són a `LANGUAGES`.
- **Teclat:** escriu `~/.config/sway/config.d/10-osyr-keyboard.conf` i ho diu a sway; al llapis també escriu `/etc/vconsole.conf`.
- **Fus horari:** un de dotze fusos o un nom escrit; enllaça `/etc/localtime` amb `sudo`.
- **Contrasenya** (`set_password`, llapis): **no es pot saltar**. Demana una contrasenya nova que passi `factorypw.refusal()`, la posa amb `chpasswd`
  (mitjançant `sudo -S`, la contrasenya per l'entrada estàndard), i després **bloqueja root** (`usermod -L root`). Si acaba sense això, la marca
  no s'escriu i la pregunta torna a la propera arrencada. Ctrl+D surt; Ctrl+C torna a preguntar.
- **Contrasenya** (`personal_password`, persona): només quan un administrador ha fet la primera contrasenya d'aquesta persona
  (`must_change_pending()` mitjançant `osyr-homekey status`). Executa `osyr-homekey passwd` amb la contrasenya vella i la nova
  per l'entrada estàndard, perquè la contrasenya també bloqueja els fitxers de la persona i la seva clau s'ha de tornar a embolcallar
  ([[people-and-homes]]). Mai `chpasswd`. La mateixa contrasenya una altra vegada es rebutja (`SAME_PASSWORD`). L'ajudant també
  substitueix la frase de recuperació que ha vist l'administrador, i el pas mostra la nova frase pròpia de la persona i en demana dos grups
  (`people.own_phrase_step`; vegeu [[people-and-homes#must-change]]). Quan no toca cap canvi de contrasenya però encara
  es deu una frase (el recordatori `phrase-due` d'un primer inici de sessió interromput), `owed_phrase_step` demana la contrasenya i fa
  una frase nova; si es deixa buit, torna més tard i mai no bloqueja la primera arrencada. Només es demana una vegada per inici de sessió:
  `osyr-session` la demana abans de l'escriptori i exporta `OSYR_MUST_CHANGE=done`, que aquest pas hereta, de manera que una frase
  omesa allà espera fins al proper inici de sessió.
- **Xarxa:** mostra les xarxes wifi (`osyr net wifi scan`), en demana una i connecta. La contrasenya va amb
  `--password-stdin`.
- **Aspecte:** fosc, clar o clàssic, amb `osyr ui theme`.
- **Assistent:** `osyr ai advise --measure` mesura la velocitat amb què s'executa el model local i mostra on s'hauria d'executar
  ([[model-server]]). No canvia res tret que la persona ho demani (`osyr ai pair`). El pas de l'assistent propi d'una persona només
  ofereix connectar un model propi; la seva clau es queda a la seva carpeta personal.

Els secrets mai no van en una línia d'ordres. El programa també escriu una línia a la traça quan acaba
(`trace.timed("firstboot")`), dient «finished» (acabat) o quins passos han fallat, mai el que s'ha escrit
([[diagnostics]]). Un pas que falla no repeteix tota la primera arrencada: mostra com tornar-lo a executar, i
els dos passos de contrasenya són els únics que sí tornen.

## Els fitxers de shell: skel {#skel}

La carpeta personal de cada persona comença amb dos fitxers, `.bashrc` i `.bash_profile`, d'una sola font:
{{dir:board/osyr/rootfs-overlay/usr/share/osyr/skel/}}. `post-build.sh` els instal·la a `/etc/skel`, que
`osyr-homekey create` copia a cada carpeta personal xifrada nova, i a `/home/osyr` per al llapis ([[build-and-image#postbuild]]).

- `.bash_profile` llegeix `.bashrc`, i si no hi ha cap sessió gràfica en marxa i el terminal és `/dev/tty1`, executa
  `exec /usr/bin/osyr-session`. Així un inici de sessió a la primera consola esdevé un escriptori ([[when-you-log-in]]).
- `.bashrc` posa un indicador de colors i dos àlies, `ls` amb colors i `chat` per a `osyr-chat`, només en shells interactius, i carrega la compleció amb Tab de l'ordre `osyr` ([[osyr-cli#completion]]) i Ctrl+Z / Ctrl+Y per desfer i refer el que escrius a l'indicador ([[desktop]]).

Els fitxers d'una carpeta personal són de la persona, i root no hi ha d'escriure mai: un enllaç plantat en una carpeta personal podria fer que root canviï
una altra cosa. Per tant les actualitzacions no poden canviar aquests fitxers directament. En canvi,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-skel-sync}} s'executa **com a persona**, cridat per `osyr-session` a
cada inici de sessió, i crida `sync()` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/skel.py}}. Segueix la mateixa
regla de tres bandes que l'actualitzador de codi, amb tres còpies de cada fitxer: el lliurat ara (*new*), el lliurat
copiat l'última vegada (*base*, guardat a `~/.local/state/osyr/skel-base`) i el fitxer de la persona (*current*):

| Cas | Resultat |
| --- | --- |
| el fitxer de la persona és igual al nou | `current`: res a fer |
| el fitxer de la persona és igual a la base (mai canviat) | `installed`: s'escriu el nou |
| només l'ha canviat la persona | `kept` |
| tots dos han canviat, o la base és desconeguda | `conflict`: es conserva el de la persona, i el nou es desa com a `<fitxer>.osyr-new` |
| la persona l'ha esborrat | `kept`: no es torna a posar, mentre el fitxer lliurat no hagi canviat des de llavors; si ha canviat, s'escriu el nou (`installed`) |
| el fitxer és un enllaç, o alguna cosa que no és un fitxer | `skipped` (un enllaç és un arranjament propi de la persona, per exemple una eina de dotfiles) |

`osyr-skel-sync` també torna a construir la memòria cau de tipus de lletra de la persona una vegada per imatge (`osyr/fontcache.py`), i mai
no impedeix que la sessió arrenqui.

La carpeta {{dir:board/osyr/rootfs-overlay/home/osyr/}} conté còpies **congelades** dels mateixos dos fitxers. Mai no s'han d'editar
ni treure: un sistema amb un actualitzador més antic que `skel/` els veuria desaparèguts de l'arbre nou i els esborraria de la carpeta personal de la
persona, i `.bash_profile` és el que arrenca la sessió. `FROZEN` a `skel.py` en té els hashes, de manera que un fitxer que encara és un d'aquests
compta com a no tocat.

## Valors per defecte a /etc {#etc}

Tres fitxers petits amb què treballen l'instal·lador i la primera arrencada:

- {{file:board/osyr/rootfs-overlay/etc/locale.conf}}: `LANG=es_ES.UTF-8`, de manera que el sistema arrenca en castellà fins que una persona o un
  administrador tria una altra llengua.
- {{file:board/osyr/rootfs-overlay/etc/vconsole.conf}}: `KEYMAP=es`, el teclat castellà a les consoles de text. Al llapis la primera arrencada
  el reescriu; en un disc instal·lat l'elecció de teclat de la persona va només a sway.
- {{file:board/osyr/rootfs-overlay/etc/login.defs}}: el que llegeixen les eines shadow (`useradd` i altres). Aquí:
  `HOME_MODE 0700` (una carpeta personal nova és tancada als altres), números d'usuari i de grup de 1000 a 59999 (el mateix
  interval que `FIRST_UID` i `LAST_UID` de `multiuser.py`), hashes de contrasenya `SHA512`, i els intervals dels números que fan servir els contenidors
  sense root (`SUB_UID_*`, `SUB_GID_*`, vegeu [[the-box]]).

## El que això no fa {#limits}

- No s'instal·la en un disc al costat d'un altre sistema: s'esborra tot el disc triat.
- Només `/home` és xifrada. L'arrel del sistema instal·lat és una còpia de la imatge pública.
- La contrasenya d'arrencada és de la llar: qui la sap pot arrencar l'ordinador, però no obrir la carpeta personal d'una persona,
  que necessita la contrasenya d'aquella persona.
- Una contrasenya d'arrencada oblidada només es pot substituir per la clau de recuperació, que OSYR no guarda.
