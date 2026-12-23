---
id: security-hardening
title: Enduriment i osyr security status
short: Enduriment i estat
summary: Les proteccions del sistema mateix (tallafoc, paràmetres del kernel, regles de sudo, programes setuid, carpetes privades) i la comprovació de només lectura que diu quines es compleixen.
commit: 9db4fdde
---

## Per què existeix aquesta peça {#why}

Un ordinador amb un assistent local que executa ordres, diverses persones que el comparteixen, i una xarxa en un cafè: cadascuna d'aquestes coses
és una manera que alguna cosa vagi malament. Aquest capítol tracta de les proteccions del **sistema mateix**, les que hi són
sigui qui sigui qui faci servir l'ordinador, i de l'ordre que les comprova.

Dues feines, mantingudes separades expressament:

1. **Posar les proteccions.** Fitxers de configuració simples a la imatge: un tallafoc, paràmetres del kernel, regles per a `sudo`, una
   llista tancada de programes que poden executar-se amb drets addicionals, regles d'accés al micròfon i a la càmera.
2. **Dir quines es compleixen.** `osyr security status` llegeix l'ordinador en marxa i informa d'una puntuació i del que falla. No
   canvia res, no demana res, i no envia mai res enlloc.

El que protegeix l'assistent (què pot executar, quan et pregunta) és un altre capítol: [[guards]]. El que protegeix els fitxers d'una
persona és [[people-and-homes]]. Aquest capítol és el terra sota tots dos.

## El tallafoc {#firewall}

{{file:board/osyr/rootfs-overlay/etc/nftables.conf}} és el conjunt de regles de **nftables**, el filtre de paquets de Linux. El carrega
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firewall.service}}, que s'inicia abans de la xarxa
(`Before=network-pre.target`, sense dependències per defecte), de manera que mai hi ha un moment amb tot obert. La unitat està
habilitada a la llista de preajustos de la imatge.

Les regles, en paraules simples:

- Tot pot sortir (`chain output`, política d'acceptar).
- Pel que **entra**, la política és **descartar** (`chain input`). Deixa entrar: el loopback de l'ordinador mateix, les respostes a connexions
  obertes des d'aquí (`ct state established,related`), uns quants tipus d'ICMP (els tipus d'error, i el ping lentament:
  5 per segon), el descobriment de veïns d'IPv6, els anuncis de router i les consultes d'oients multicast (IPv6 no funciona
  sense ells), les respostes del servidor DHCP, i les respostes d'impressores i escàners a mDNS. Els paquets amb un estat de
  connexió no vàlid es descarten.
- El **reenviament** entre xarxes es descarta (`chain forward`).
- Una porta més, **`share4`**: un conjunt de parells (subxarxa de casa, port) amb un temps límit. `osyr share` obre un port a la
  xarxa de casa mentre s'executa, mitjançant un petit programa de root, i el kernel el tanca sol quan s'acaba el temps
  ([[sync-and-sharing]]).

La taula es diu `inet osyr`; el fitxer comença amb `destroy table inet osyr` i la torna a fer, de manera que tornar a carregar mai no
toca les regles d'altres programes (contenidors, una VPN). Per obrir alguna cosa en local, una persona posa un fitxer `*.nft` a
`/etc/nftables.d/` (vegeu {{file:board/osyr/rootfs-overlay/etc/nftables.d/README}}) i executa
`sudo systemctl reload osyr-firewall`. La unitat només fa servir unes poques opcions de sandbox (`NoNewPrivileges` i semblants) i
n'explica el motiu: un error en aquesta unitat és un ordinador sense tallafoc.

:::note
Les trucades no necessiten res d'obert aquí: el proveïdor de telefonia envia les trucades entrants per la connexió que OSYR ha obert primer, i
això és una resposta, que el tallafoc deixa entrar ([[calls]]).
:::

## Paràmetres del kernel i de la xarxa {#sysctl}

{{file:board/osyr/rootfs-overlay/etc/sysctl.d/80-osyr-hardening.conf}} el llegeix `systemd-sysctl` a l'arrencada. Cada línia
té un comentari que diu què costa i què atura. Els grups:

| Grup | Exemples | Què atura |
| --- | --- | --- |
| el que el kernel diu als programes | `kernel.kptr_restrict`, `dmesg_restrict`, `perf_event_paranoid` | un programa de la persona que s'assabenta d'adreces o registres del kernel |
| programa contra programa | `kernel.yama.ptrace_scope = 1`, `fs.suid_dumpable = 0`, `fs.protected_*` | llegir la memòria d'un altre programa, bolcats de memòria de programes privilegiats, trucs amb enllaços i fitxers a `/tmp` |
| carregar codi al kernel | `unprivileged_bpf_disabled`, `kexec_load_disabled`, `sysrq = 0` | un programa que carrega el seu propi codi al kernel, un altre kernel, la tecla SysRq |
| xarxa | `accept_redirects = 0`, `send_redirects = 0`, `use_tempaddr = 2`, `ping_group_range` | un router que dirigeix els paquets d'aquest ordinador; una adreça IPv6 estable que segueix la persona; i manté `ping` funcionant sense un programa setuid |

Cada clau existeix al kernel de la imatge (una prova llegeix el `.config` del kernel), de manera que cap no té un `-` al davant: una clau que falta
s'ha de veure a l'arrencada, no s'ha d'ignorar. Els espais de noms d'usuari **no** s'apaguen expressament: la caixa ([[the-box]]) els necessita.

## Drets d'administrador: sudo {#sudo}

A OSYR una persona que és administradora és membre del grup `wheel`. Els fitxers de
{{dir:board/osyr/rootfs-overlay/etc/sudoers.d/}} decideixen què els deixa fer `sudo`:

- `00-osyr-defaults`: els paràmetres propis de `sudo`, escrits explícitament perquè no depenguin del paquet. Un `secure_path` fix,
  `env_reset`, `use_pty`, i una contrasenya recordada per a un sol terminal i 5 minuts com a màxim (`timestamp_type=tty`,
  `timestamp_timeout=5`).
- `wheel`: `%wheel ALL=(ALL:ALL) ALL`. Un administrador pot fer qualsevol cosa, **amb la seva contrasenya**.
- `zz-osyr-*`: unes quantes ordres exactes que **no necessiten contrasenya**, per grup i mai pel nom d'una persona. S'ordenen després de
  `wheel` expressament, perquè `sudo` aplica l'última regla que coincideix, i la de `wheel` guanyaria a aquestes.

| Fitxer | Qui | L'ordre, i res més |
| --- | --- | --- |
| `zz-osyr-cron` | tothom (`%osyr-people`) | `osyr-crontab`, el crontab propi de la persona |
| `zz-osyr-disk` | tothom | `osyr-automount eject *`, un disc muntat per a ells |
| `zz-osyr-firewall` | tothom | `nft list ruleset`, que només llegeix |
| `zz-osyr-power` | tothom | `systemctl suspend`, quan s'acaba la bateria |
| `zz-osyr-share` | tothom | `osyr-share-port open *` i `close *` |
| `zz-osyr-firefox` | tothom | `systemctl start --no-block osyr-firefox-update@person.service`: instal·la o actualitza l'altre navegador, amb el seu propi compte ([[the-box#other-browser]]) |
| `zz-osyr-homekey` | tothom | `osyr-homekey passwd`, `recovery`, `status`: la contrasenya i la frase pròpies de la persona ([[people-and-homes]]) |
| `zz-osyr-settings` | tothom, i `wheel` | `osyr-settings-root` amb una primera paraula fixa (més avall) |

{{file:board/osyr/rootfs-overlay/etc/pam.d/sudo}} és la còpia pròpia d'OSYR del fitxer [[glossary#pam|PAM]] de sudo, sense l'opció que
accepta una contrasenya buida, i sense cap línia de clau de la carpeta personal: escriure una contrasenya a `sudo` no ha d'obrir mai la carpeta personal de ningú. La
seva línia `pam_wheel.so use_uid` vol dir que només un membre de `wheel` (o root) pot passar la comprovació de contrasenya de `sudo`; les
regles sense contrasenya de dalt se salten aquesta comprovació.

### L'ajudant de root per a la configuració {#settings-root}

`osyr-settings-root` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root}}) és un programa petit que les
persones poden executar com a root mitjançant `sudo` sense contrasenya, i només amb aquests arguments:

| Paraula | Qui | Què |
| --- | --- | --- |
| `timezone AREA/CITY` | una persona o un administrador | apunta `/etc/localtime` a una zona del tzdata de la imatge |
| `lid suspend\|lock\|ignore` | una persona o un administrador | què fa tancar la tapa quan és endollat (amb bateria sempre se suspèn) |
| `power battery\|auto` | una persona o un administrador | el perfil d'energia ara |
| `bt-reset` | una persona o un administrador | recupera un adaptador Bluetooth que ha desaparegut després de la suspensió (`osyr bt reset`, [[everyday-tools#net-bt]]): executa `osyr-bt-recover reset` i en passa l'única línia de JSON; cap paraula de qui crida arriba a aquest programa |
| `login-look THEME ACCENT LANG KEYBOARD` | només la crida d'un administrador; si no, no fa res i ho diu | la còpia de l'aspecte de la pantalla d'inici de sessió |
| `llama-threads N\|default` | un administrador | fils per al model local |
| `power-limit WATTS\|default` | un administrador | el límit de potència sostinguda del processador mentre és endollat: d'1 a 3 xifres ASCII o `default`; executa `osyr sys power limit-apply --set`, que comprova els marges, desa i aplica ([[diagnostics#power-limit]]) |
| `background pause\|resume` | un administrador | la comprovació diària d'actualitzacions en pausa 24 hores com a màxim |

La regla de sudoers **no és mai l'únic pany**. L'ajudant torna a comprovar qui el crida a partir de `SUDO_UID` i dels fitxers de comptes
(`caller`; un nom donat com a argument no es creu mai), comprova cada paraula (una zona ha de ser un fitxer compilat real dins
de la carpeta del tzdata, mai un enllaç cap a fora), i imprimeix una línia de JSON. És la raó per la qual una persona pot canviar el fus
horari sense ser administradora, i una persona no pot canviar els fils del model ni el límit de potència del processador.

La comprovació `admin.passwordless_rules` ([[security-hardening#status]] més avall) té les mateixes regles, paraula
per paraula, a `PEOPLE_RULES` i `WHEEL_RULES` de `secchecks.py`: una regla afegida a `zz-osyr-settings` s'hi ha
d'afegir també, o la comprovació falla. La v0.73.0 va afegir `bt-reset` a la primera llista i `power-limit` a la segona.

### Cada quant pregunta l'assistent {#sudo-password}

{{file:board/osyr/rootfs-overlay/etc/osyr/security.conf}} té una línia, `SUDO_PASSWORD`: `always`, `task` o `minutes`
(la de per defecte: una vegada, i no de nou durant 5 minuts). És cada quant les ordres d'administrador de l'*assistent* demanen la
contrasenya. Es canvia amb `osyr sys sudo`, que demana primer la contrasenya, de manera que l'assistent no pot afeblir el seu propi
límit ([[guards]]).

El paràmetre regeix les eines de l'assistent que escriuen o editen fitxers. Una ordre de **shell** com a administrador demana sempre la contrasenya de nou, sigui quin sigui el valor: quan acaba, tot el que va deixar en marxa s'atura i `sudo -k` fa que sudo oblidi la contrasenya ([[guards#fence]]).

## Programes amb drets addicionals {#setuid}

Un programa amb un bit **setuid** o **setgid** s'executa amb els drets del seu propietari, el que l'iniciï. Així funciona `sudo`,
i així funcionen també molts atacs. Per això la llista és tancada:
{{file:board/osyr/rootfs-overlay/usr/share/osyr/privileged-programs.txt}} anomena els pocs que té la imatge:
`newuidmap` i `newgidmap` (per als contenidors [[glossary#rootless|sense root]]), `sudo`, l'ajudant d'inici de D-Bus i `unix_chkpwd` de PAM. El fitxer
diu quins han perdut el bit i quan (`passwd`, per exemple, a la v0.60.0: la contrasenya d'una persona també és la clau de la seva carpeta personal,
de manera que només `osyr-homekey` la canvia). Una línia nova necessita un motiu escrit. Tres coses comparen la llista amb la realitat: una
prova de la imatge compilada, una prova de la imatge arrencada, i la comprovació `admin.privileged_programs` a l'ordinador
en marxa.

## Dispositius i fitxers petits {#devices}

- {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/71-osyr-uaccess.rules}} etiqueta els dispositius de so, càmera i gràfics
  amb `uaccess`: [[glossary#logind|logind]] dona accés a la persona la sessió de la qual és activa a la pantalla i el treu quan aquella
  sessió no és l'activa. Així les persones **no** es posen als grups `audio`, `video` ni `render`, i una persona que
  ha tancat la sessió, o que és bloquejada darrere la sessió d'una altra, no pot obrir el micròfon ni la càmera.
- {{file:board/osyr/rootfs-overlay/etc/pam.d/sshd}} és el fitxer SSH de [[glossary#buildroot|Buildroot]] amb un canvi: sense `nullok`, de manera que un compte
  amb contrasenya buida no pot iniciar sessió per SSH.
- {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-avahi.conf}} deixa que qualsevol *busqui* impressores i escàners
  mitjançant Avahi, però només root pot *publicar* un servei: un programa de la persona no pot anunciar res a la xarxa
  local.

## Carpetes que els programes tanquen {#folders}

**Carpetes pròpies.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ownfolders.py}} coneix les carpetes pròpies d'OSYR i de Falken
dins d'una carpeta personal (`FOLDERS`, com `.config/osyr`). `makedirs` fa que cada carpeta que crea tingui mode 0700 (el
`os.makedirs` de Python dona el mode només a l'última). `close` s'executa com a root des d'`osyr-getty` a cada arrencada i tanca qualsevol
que una versió antiga hagi deixat oberta. Obre cada carpeta pel nom des de la carpeta personal oberta, sense seguir mai un enllaç, i canvia
el mode a través de la carpeta oberta: un enllaç posat al seu lloc no pot enviar root a un altre lloc. La carpeta personal mateixa ja és
0700, de manera que això és un segon pany.

**Qui és al teclat.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/seat.py}} respon «qui és la persona a la
pantalla?» per als serveis que s'executen com a root sense ningú a qui preguntar. `active_person` pregunta a logind per la sessió local activa a
`seat0` i torna la persona, o res si no hi ha ningú connectat o només hi és la pantalla d'inici de sessió. `is_admin` i
`in_group` llegeixen els fitxers de comptes. Mai no mira dins d'una carpeta personal. L'avís d'actualització el fa servir ([[updates]]: una actualització és
cosa dels administradors) i també el muntador de discos.

## osyr security status {#status}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secstatus.py#status}} és l'ordre. `secchecks.py` és la llista.

```sh
osyr security status            # a score for each category, and what fails
osyr security status network    # one category
osyr security status --all      # what passes too
osyr security list              # every check and the value it expects; reads nothing
```

### Una llista tancada de comprovacions {#checks}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secchecks.py#check}} és un decorador. Cada comprovació té un id amb la seva
categoria (`kernel.ptrace_scope`), un títol, el valor que espera, una frase d'arranjament, i una **sonda**: una funció petita que
llegeix una cosa i respon `(state, found)`. Hi ha 62 comprovacions en set categories (`CATEGORIES`):

| Categoria | Comprovacions | Exemples |
| --- | --- | --- |
| boot | 11 | carpeta personal xifrada, xifratge del disc fort, cap manera d'esquivar l'inici de sessió a la línia d'ordres del kernel, cap swap al disc |
| kernel | 12 | la majoria dels paràmetres del fitxer sysctl de dalt, disposició de memòria aleatòria (ASLR), mòduls del kernel signats |
| network | 8 | tallafoc en marxa, política d'entrada i reenviament en descartar, res escoltant, redireccions apagades |
| login | 16 | cap contrasenya de fàbrica, bloqueig després de contrasenyes equivocades, cap contrasenya buida, SSH apagat o només amb claus, la carpeta personal de cada persona xifrada i tancada |
| admin | 6 | paràmetres de sudo fixos, només les ordres que s'inclouen sense contrasenya, root bloquejat, només els programes setuid llistats |
| updates | 4 | claus de signatura protegides, només https, no en mode de proves, fitxers del sistema de root i tancats |
| assistant | 5 | el model només escolta en aquest ordinador i s'hi arriba només a través de la seva guarda |

Una sonda respon un de quatre estats: `pass`, `fail`, `unknown` (no s'ha pogut llegir: «needs sudo», o el nom d'una excepció) i `na` (no
s'aplica: sense UEFI, sense registre d'instal·lació al llapis USB, sense SSH). **Una sonda no llança mai una excepció fora de
`run`**: una excepció es converteix en `unknown`, i les altres s'executen igualment. Quatre comprovacions (Secure Boot, un sistema de només lectura, el bloqueig
del kernel, els mòduls signats) són `ships=False`: previstes a `docs/SECURITY-PLAN.md` però no a la imatge. Encara llegeixen
el valor real, de manera que en un OSYR normalment fallen (o són `na`/`unknown`, com Secure Boot sense UEFI), i la
sortida anomena la secció del pla que les cobreix (`plan_label`).

### Llegir sense tocar {#reading}

Cada sonda llegeix a través d'un sol prefix, `OSYR_SEC_ROOT` (`P`), de manera que les proves i el benchmark es poden executar en un arbre inventat i
mai a la màquina real. Els programes que ha d'executar (`systemctl`, la lectura del tallafoc) passen per una sola funció, `command`: en
un sistema real els executa, amb el camí complet, perquè no es fia del `PATH` de la persona; amb un prefix només respon
des d'un fitxer de l'arbre. L'única regla sense contrasenya que fa servir la comprovació és `nft list ruleset`.

Mai no es posa res de personal a `found`: només recomptes, nombres, paraules fixes i noms de fitxers del sistema. Un resultat sobre
persones diu quantes, mai quines. Un administrador es compta sobre totes les persones; una persona normal només sobre la seva
pròpia fila, de manera que no s'assabenta de res de ningú més.

### La puntuació {#score}

`summarize` i `score` a `secstatus.py` calculen, per categoria i per a tot l'ordinador, el **percentatge dels paràmetres
llegits que es compleixen**: aprovats de (aprovats + suspesos), arrodonit al nombre enter més proper. `unknown` i `na` no es compten.
El text sempre diu «this counts settings, it is not a guarantee» (això compta paràmetres, no és una garantia). Aquesta redacció es va afegir perquè l'assistent solia
llegir «89/100» com una nota de com de segur és l'ordinador.

L'ordre té èxit sempre que les comprovacions s'hagin executat. Una puntuació baixa no és un error. L'únic error és `NO_SYSTEM`: ni
`/etc/passwd` ni `/proc/cmdline` existeixen, com quan un `OSYR_SEC_ROOT` equivocat es llegiria altrament com un ordinador on
falta tot. Quan algunes comprovacions són `unknown` i qui crida no és root, la pista diu que la persona pot executar
`sudo osyr security status` en un terminal per incloure-les, i que l'assistent no ho ha de fer.

:::why
La comprovació està feta per ser creguda. Llegeix l'estat, no les intencions; diu «no s'ha pogut llegir» en lloc de suposar; no
canvia mai el que mesura; i la seva puntuació es redacta com un recompte. Una eina de seguretat que informa de 100 per no res és
pitjor que cap.
:::

## El que això no fa {#limits}

- No repara res. Cada comprovació que falla té una frase `fix` perquè una persona la segueixi.
- Llegeix paràmetres, no comportament: no pot saber que un programa està compromès.
- No cobreix les decisions pròpies de l'assistent ([[guards]]) ni el xifratge d'una carpeta personal més enllà del que l'ajudant
  de claus informa ([[people-and-homes]]).
- Quatre proteccions previstes encara no són a la imatge (dalt).
