---
id: boot-and-slots
title: L'arrencada, GRUB i les dues ranures del sistema
short: Arrencada i ranures A/B
summary: Què s'executa entre el botó d'engegada i l'inici de sessió: GRUB triant la ranura A o B, el kernel, systemd i els serveis que preparen el disc i l'estat de la màquina.
commit: 27f25347
---

## Per què existeix aquesta peça {#why}

Entre el botó d'engegada i la pantalla d'inici de sessió, un ordinador passa per diversos programes, cadascun dels
quals n'arrenca el següent: el microprogramari (*firmware*), un **carregador d'arrencada** ([[glossary#grub|GRUB]]), el kernel de Linux i **systemd**, el programa que arrenca cada servei. OSYR
canvia tres coses d'aquesta cadena, i cadascuna té el seu propi codi:

- **Dues còpies del sistema.** Una actualització mai no ha de deixar l'ordinador incapaç d'arrencar. Per això un disc
  instal·lat té dos sistemes complets, la **ranura A** i la **ranura B**. Un és el «bo» i l'altre rep l'actualització. GRUB tria quin
  s'arrenca, i una versió nova es prova **una sola vegada** abans de fiar-se'n.
- **Sense initramfs.** Molts sistemes Linux arrenquen un petit primer sistema (un *[[glossary#initramfs|initramfs]]*) que troba el disc i el desbloqueja.
  OSYR no en té: el kernel mateix munta l'arrel. Per tant l'arrel no es pot xifrar, i tot el que ha de ser privat
  (claus del wifi, el diari) es mou a `/home`, que és xifrat, després de l'arrencada.
- **Una imatge per a cada llapis i cada disc.** Els mateixos fitxers serveixen per al llapis USB i per a un disc instal·lat. El llapis
  creix fins a omplir el dispositiu, i el disc té la seva pròpia disposició.

Aquest capítol explica el codi d'aquestes tres coses. Qui omple una ranura (l'actualització) és a [[updates]]; com es
fa el disc des del principi és a [[install-and-first-start]]; tot el camí en ordre, com a passos, és a
[[when-you-press-power]].

## Els dos discos: llapis i instal·lat {#layouts}

| | Llapis USB (i l'OVA) | Disc instal·lat |
| --- | --- | --- |
| Partició 1 | partició d'arrencada FAT: GRUB per a UEFI, `boot/bzImage` (el kernel), `boot/grub/grub.cfg` | ESP, FAT32, 256 MB: `EFI/BOOT/BOOTX64.EFI`, `osyr/grub/grub.cfg`, `osyr/grub/grubenv` |
| Partició 2 | el sistema (ext4) | arrel **A** (ext4) |
| Partició 3 | cap | arrel **B** (ext4) |
| Partició 4 | cap | `/home`, xifrada amb LUKS2 tret que la persona hagi triat que no |
| On és el kernel | a la partició 1 | dins de cada arrel, com a `/boot/bzImage` |
| Inici de sessió | automàtic, com a persona `osyr` | sempre amb contrasenya ([[login-and-session]]) |

El llapis el construeix [[build-and-image]]; el disc instal·lat el fa `osyr-install`
([[install-and-first-start]]). El codi que ha de saber en quin dels dos s'executa busca `/etc/osyr/install.conf`, un fitxer
que només escriu `osyr-install`.

## GRUB: tres fitxers petits {#grub}

GRUB es compila dues vegades, i les dues compilacions només difereixen en el fitxer que busquen per trobar el seu propi disc:

- {{file:board/osyr/grub-embed.cfg}} està integrat al GRUB del llapis. Busca el fitxer
  `/boot/grub/grub.cfg` i posa `prefix` en aquesta carpeta.
- {{file:board/osyr/grub-embed-disk.cfg}} està integrat al GRUB del disc instal·lat. Busca
  `/osyr/grub/grub.cfg` en comptes d'això.

Els noms diferents són a propòsit: amb un llapis i un disc instal·lat connectats alhora, cadascun arrenca
el seu propi sistema i no els barreja. El GRUB del disc el fa `post-build.sh` (vegeu [[build-and-image#postbuild]]).
«Integrat» vol dir que el text és part del programa GRUB mateix, de manera que GRUB sap on mirar abans de poder llegir
cap disc.

Al llapis, el menú és {{file:board/osyr/grub.cfg}}. `post-image.sh` substitueix `@ROOT@` per `PARTUUID=a105a105-02`
(la signatura del disc i la partició 2). Té `timeout=0` i un menú ocult: l'ordinador arrenca de seguida. El seu
comentari diu que cal mantenir premut Maj per veure el menú. Hi ha dues entrades: «OSYR» (`quiet loglevel=3`, amb la consola tant al
port sèrie com a la pantalla) i «OSYR (recovery)» (recuperació), que arrenca `systemd.unit=rescue.target`, un mode de text mínim.

## Les ranures: slots.py {#slots}

Al disc instal·lat el menú no és un fitxer fix. Està **escrit per codi**: la funció
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}} de
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py}} retorna el text, i tant `osyr-install` (la primera vegada)
com `osyr update image` (després) el posen a `osyr/grub/grub.cfg` a l'[[glossary#esp|ESP]]. Rep la signatura del disc i els
UUID de les dues arrels.

L'estat que GRUB conserva entre arrencades és en un petit fitxer al costat, `grubenv` (1024 bytes, el «bloc d'entorn» de GRUB).
Té dues variables:

| Variable | Significat |
| --- | --- |
| `slot=a` o `b` | l'arrel **bona**: la que arrenca sempre |
| `try=a` o `b` | arrenca aquesta **altra** arrel **una sola vegada**: la que acaba d'actualitzar-se. Buida la major part del temps. |

El que fa el `grub.cfg` generat a cada arrencada, per ordre:

1. Posa `default="0"` i `fallback="1"`, un menú ocult amb `timeout="0"`.
2. `load_env` llegeix `slot` i `try` de `grubenv`. Comença amb la ranura bona.
3. Si `try` no és buit, arrenca aquella ranura en comptes d'això **i buida `try` de seguida** (`save_env`), abans que
   s'hagi carregat ni el kernel. Així la versió nova es prova exactament una vegada.
4. Posa les variables per a l'arrel triada: `PARTUUID=<signatura>-02` per a A o `-03` per a B, i l'altra com a
   «anterior».
5. L'entrada de menú 0, «OSYR», troba l'arrel triada pel UUID del seu sistema de fitxers, carrega el `/boot/bzImage` d'aquesta arrel i
   l'arrenca amb `root=PARTUUID=...`, `rootwait rw`, `panic=10`, `quiet loglevel=3`. Si l'entrada 0 ni tan sols es pot carregar, GRUB va a
   l'entrada `fallback` 1, «OSYR (previous version)» (versió anterior), que és l'altra arrel. L'entrada 2 és «OSYR (recovery)».

`panic=10` fa que el kernel es reiniciï deu segons després d'una fallada greu, de manera que una versió nova que entra en pànic no deixa
l'ordinador penjat: la propera arrencada, amb `try` ja buidat, torna a la ranura bona.

Com una versió nova esdevé bona és feina de l'actualització. El comentari de dalt de `slots.py` ho diu en un sol lloc:
`osyr-boot-ok` converteix `try` en `slot` quan la persona ha iniciat sessió i l'escriptori ha arrencat; si alguna cosa falla
abans (el kernel no es carrega, pànic, mode d'emergència, cap escriptori després de l'inici de sessió, un reinici), la propera arrencada torna a
`slot`. Això s'explica a [[updates]] i [[when-power-fails-during-update]]. Hi ha una última xarxa de seguretat als fitxers d'aquest
capítol: {{file:board/osyr/rootfs-overlay/etc/systemd/system/emergency.service.d/osyr-fallback.conf}} executa
`osyr update image fallback` davant del mode d'emergència de systemd. Si era una arrencada de prova, ho diu, espera deu
segons i reinicia amb la versió anterior.

Les altres funcions de `slots.py` són les eines petites que fa servir l'actualització:

| Funció | Què fa |
| --- | --- |
| `grubenv(slot, try_)` i `read_grubenv` | fan i llegeixen el bloc de 1024 bytes (una línia de capçalera, les dues variables i després farciment amb `#`) |
| `write_grubenv` | escriu **al mateix lloc**, sobre els mateixos blocs del fitxer, perquè el `save_env` de GRUB escriu sobre els blocs del fitxer (el docstring: «same blocks») |
| `running()` | diu quina ranura s'executa ara: llegeix `root=PARTUUID=<signatura>-02` o `-03` de `/proc/cmdline`. Llança `SlotError` al llapis, o si el disc no és el que es va instal·lar (`DISK_ID` a `install.conf`) |
| `part(sig, n)` | el dispositiu de la partició *n* d'aquell disc, pel PARTUUID. Si falten els enllaços d'udev (mode d'emergència), llegeix la signatura del disc, 4 bytes a la posició 440 de cada disc |
| `other(slot)` | l'altra lletra |

:::why
`grubenv` és un fitxer petit de mida fixa, 1024 bytes, que GRUB llegeix i que GRUB mateix reescriu (`save_env`, per buidar
`try`). Un canvi de ranura són, doncs, només dues variables, i una actualització escrita a mitges no pot fer que un sistema escrit a mitges
sigui el bo: `slot=` només es canvia després d'un inici de sessió real (`osyr-boot-ok`) o per un `keep` o una tornada enrere explícits, mai
per la còpia de fitxers.
:::

## growroot: el llapis ocupa tot el dispositiu {#growroot}

`osyr.img` és petita: una partició d'arrencada de 64 MB i una arrel de 7 GB. Un llapis de 32 o 64 GB malbarataria la resta, i la
carpeta personal de la persona i la caixa ([[the-box]]) viuen dins d'aquesta arrel. Per això a cada arrencada
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-growroot.service}} executa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-growroot}}, que crida `main()` a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/growroot.py}}. La unitat s'executa quan l'arrel ja és muntada en lectura i escriptura
i abans que comencin les sessions d'usuari, i `multi-user.target.d/10-osyr-growroot.conf` fa que l'objectiu (*target*) la vulgui.

El codi està fet per ser segur, perquè reescriu la taula de particions del disc des del qual s'executa. Tot és a
`plan()`, una funció que decideix a partir del que hi ha i no fa cap entrada ni sortida. **No fa res** tret que tot
això sigui cert:

- l'arrel és la partició 2 d'un disc amb taula MBR el id de la qual és el de la pròpia imatge, `0xa105a105` (`USB_DISK_ID`; l'instal·lador
  dona a cada disc un id aleatori), amb exactament dues particions: l'ESP (tipus `ef`) primer i l'arrel (tipus
  `83`) al final;
- no hi ha `/etc/osyr/install.conf`, de manera que no és un disc instal·lat;
- el dispositiu té almenys 64 MiB més que la partició (`MIN_GAIN`): mai no redueix res;
- el dispositiu és honest sobre la seva mida. Alguns llapis USB falsos diuen 64 GB, en tenen 8 GB i tornen a l'inici el que no poden
  guardar. `repeats()` llegeix 4 KiB a 8, 16, 32 GiB... i compara cadascun amb els primers 4 KiB del disc. Si un és
  igual, o una lectura falla, el llapis **no es fa créixer**, perquè créixer cap a l'espai replegat escriuria sobre el seu inici.

Quan tot va bé el pla té fins a tres passos, en aquest ordre: `write_table` (la partició conserva el seu inici, només es mou el seu final,
amb `sfdisk`), `tell_kernel` (se li diu al kernel la mida nova d'una partició muntada amb la crida `BLKPG`) i
`resize2fs` (ext4 creix mentre és muntat). Cada pas mira el que hi ha realment, no una marca, de manera que una arrencada
interrompuda l'acaba la següent. Una línia va al diari dient què ha trobat i què ha fet. Si falla, la
unitat acaba amb un error.

## L'estat privat: privstate.py {#privstate}

En un disc instal·lat només `/home` és xifrada; l'arrel és una còpia en clar de la imatge pública. Però el sistema escriu
algunes coses personals sota `/var`: les contrasenyes del wifi (`iwd`), les claus d'aparellament Bluetooth, els crontabs, el diari i el
prompt desat del model local, que conté les notes de memòria de la persona. Si es deixessin al seu lloc estarien en clar a l'arrel.

El disseny: cadascuna d'aquestes carpetes viu en un **magatzem**, `STORE = /home/.osyr-state`, una carpeta de root (mode 0700) al
volum xifrat. A cada arrencada el servei fa un **muntatge «bind»** de cadascuna al seu lloc habitual (un *[[glossary#bind-mount|muntatge bind]]* fa que la
mateixa carpeta aparegui en un segon camí). Els programes no s'adonen de res. `PLACES` les llista:

| Lloc | Nom al magatzem |
| --- | --- |
| `/var/lib/iwd` | `iwd` |
| `/var/lib/bluetooth` | `bluetooth` |
| `/var/spool/cron` | `cron` |
| `/var/log/journal` | `journal` |
| `/var/cache/private/osyr-llama` | `llama-cache` |

El magatzem també té una carpeta `homekeys`, de root amb 0700, per a les claus de cada persona ([[people-and-homes]]).

La unitat {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-private-state.service}} arrenca el programa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}, que crida `main()` a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}. L'ordre importa, i és escrit a la unitat:
**després** que `/home` sigui oberta, **abans** que el diari passi de `/run` a `/var/log/journal`, i abans d'`iwd`,
`bluetooth`, `crond` i `osyr-llama`. A l'aturada s'atura després d'aquests i desfà els muntatges, de manera que `/home` es pugui tancar.
`RefuseManualStop=yes` està posat perquè aturar-la a mà trauria les claus del wifi i el diari de sota dels serveis en
marxa. La vol `sysinit.target` mitjançant un fitxer *drop-in* (vegeu la secció «Drop-ins i el preset», més avall).

No passa res al llapis ni en una instal·lació sense xifrar: l'`ExecCondition` de la unitat executa
`osyr-private-state --check`, que només té èxit si `install.conf` diu `ENCRYPTED=yes` (`encrypted()`).

El que fa `setup()` per a cada lloc:

1. Si `/home` no és muntada, o el magatzem no és una carpeta real de root sense accés per als altres, no fa res i
   ho diu. `store_problem()` també repara el mode.
2. Si el lloc ja és un muntatge del mateix dispositiu, es deixa (ja fet). Si hi ha una altra cosa muntada allà,
   es deixa estar i es compta com a fallit.
3. Si el lloc a l'arrel encara conté fitxers en clar (la primera arrencada d'una instal·lació feta abans d'aquesta funció,
   o després de tornar a un sistema més antic), `place_one()` els copia primer **al** magatzem: en una carpeta nova,
   escrita al disc (`os.sync()`), reanomenada al seu lloc, i només llavors es buida la còpia en clar. Si s'atura a mig camí, la
   propera arrencada fa la resta.
4. Si el magatzem ja té la carpeta però l'arrel també conté fitxers, s'afegeix el que falta al magatzem i no se'n substitueix res
   del magatzem. Si algun fitxer difereix, tota la còpia en clar també es conserva al costat de la carpeta del magatzem, com a
   `<nom>.from-clear-<data>-<hora>`. Després la còpia en clar s'elimina de l'arrel.
5. Fa el muntatge bind, i després el torna a muntar amb `nosuid,nodev,noexec` (`BIND_OPTIONS`). Si journald ja escriu a
   `/var/log/journal` (el servei va arrencar tard), primer li demana que deixi anar aquella carpeta
   (`journalctl --relinquish-var`) i que ho torni a bolcar després.

Quan s'ha mogut alguna cosa, `mark_other_slot()` escriu la lletra de l'altra ranura a
`/var/lib/osyr/private-state-other-slot`, de manera que `osyr security status` pugui dir que l'altra ranura encara pot tenir còpies
en clar ([[security-hardening]]). Els errors es diuen al diari, es compten i mai no aturen l'arrencada.

L'instal·lador fa servir `fill()` per fer el magatzem a partir del sistema del llapis USB abans de la primera arrencada, de manera que res de sensible no
toqui mai el disc en clar ([[install-and-first-start]]). Els llocs que cap servei no ha creat encara es creen abans, i la carpeta del diari i els prompts desats del model arriben buits ([[install-and-first-start#steps]]).

## zram: memòria comprimida {#zram}

El model ocupa la major part de la memòria d'un ordinador de 8 GB, i no hi ha partició d'intercanvi (*swap*). Sense ajuda, quan la memòria s'omple, el
sistema es bloqueja o el kernel mata alguna cosa. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-zram}} (`start`/`stop`,
cridat per {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-zram.service}}) fa **zram**: espai d'intercanvi que viu
a la RAM i és comprimit (uns 2 a 1), de manera que la memòria poc usada s'espremi en comptes de perdre's. L'script carrega el mòdul `zram`,
posa la mida a **la meitat de la memòria, com a màxim 8 GiB**, executa `mkswap` i `swapon -p 100`. No fa res si
existeix `/etc/osyr/zram.disable`.
{{file:board/osyr/rootfs-overlay/etc/sysctl.d/90-osyr-zram.conf}} posa `vm.swappiness = 150` i `vm.page-cluster = 0`:
fer-lo servir aviat, una pàgina cada vegada, perquè comprimir a la RAM és més barat que llegir un disc. La unitat s'ordena abans de
`swap.target` i `osyr-llama.service`. Un comentari seu recull un error real: donar-li `After=local-fs.target`
va fer un cicle en l'ordre d'arrencada, i systemd va descartar el muntatge de `/tmp`.

## L'etiqueta de versió {#version-sync}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-version-sync.service}} executa `osyr version --sync` a cada arrencada.
Un sistema es pot actualitzar només amb codi ([[updates]]), i llavors la versió escrita a `/etc/osyr/build-info` i
`os-release` ha de seguir el codi que hi ha de debò. El `-` abans de l'ordre vol dir que una fallada és només un avís
al diari i mai no fa fallar l'arrencada.

## Drop-ins i el preset {#dropins}

Dos mecanismes de systemd importen per a com arrenquen els serveis.

**Drop-ins.** Una actualització de codi lliura *fitxers*, però no els enllaços que crea `systemctl enable`. Per això un servei que ha
d'arrencar en un sistema ja instal·lat es demana mitjançant un fitxer petit en una carpeta `*.target.d/`, que és un fitxer normal:

| Fitxer | Efecte |
| --- | --- |
| `sysinit.target.d/10-osyr-private-state.conf` | `Wants=osyr-private-state.service` |
| `multi-user.target.d/10-osyr-growroot.conf` | `Wants=osyr-growroot.service` |
| `multi-user.target.d/10-osyr-factory-check.conf` | `Wants` la comprovació de la contrasenya de fàbrica ([[install-and-first-start]]) |
| `multi-user.target.d/10-osyr-bt-note.conf` | `Wants=osyr-bt-note.service`, el registre de l'adaptador Bluetooth a cada arrencada ([[everyday-tools#net-bt]]) |
| `emergency.service.d/osyr-fallback.conf` | el recurs de seguretat descrit a «Les ranures» |

**El preset.** {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}} diu a systemd quins serveis
són activats per defecte. Desactiva `sshd` (la persona del llapis USB té una contrasenya coneguda per tothom), els serveis de sistema de [[glossary#pipewire|PipeWire]] (en canvi
s'executen per persona) i el servei propi de CUPS (arrenca des del seu sòcol quan un programa ho demana). Activa el
tallafocs, el perfil d'energia i el límit de potència del processador ([[diagnostics#power-limit]]), la sincronització de versió, la comprovació diària d'actualitzacions, `osyr-boot-ok`, `osyr-boot-rearm` ([[updates#trial]]), la comprovació de la contrasenya de fàbrica,
[[glossary#zram|zram]], la vigilància d'errors de disc (`osyr-diskwatch`), el cercador de wifi (`osyr-wififind`, [[everyday-tools#wififind]]), la guarda del model i els dos sòcols intermediaris que arrenquen els servidors de visió i d'[[glossary#embedding|embedding]] quan es fan servir
([[model-server]]), el temporitzador de neteja de claus de carpeta personal i la fusió de comptes ([[people-and-homes]]), la comprovació diària de l'altre navegador ([[the-box#other-browser]]), Avahi i el sòcol de CUPS.

## El que no es fa {#limits}

- L'arrel **no és xifrada**. És una còpia d'una imatge pública; no conté res de personal, perquè l'estat personal
  es mou a `/home`. La manera de xifrar-la també necessita un initramfs i és un pla, no codi.
- El kernel i GRUB no es verifiquen a l'arrencada: res no comprova que siguin els que es van instal·lar.
- `grubenv` és un fitxer normal a l'ESP, llegible per root, i qualsevol persona amb root pot canviar quina ranura arrenca.
