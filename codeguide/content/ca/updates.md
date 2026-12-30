---
id: updates
title: Actualitzacions: codi signat i imatges noves del sistema
short: Actualitzacions
summary: Com arriba una versió nova a un ordinador: etiquetes de git signades per al codi, un manifest signat per a la imatge, la còpia fitxer a fitxer a l'altra ranura, l'arrencada de prova i el camí de tornada.
commit: be28ecde
---

## Per què existeix aquesta peça {#why}

OSYR no té gestor de paquets ([[the-box]]). Un ordinador rep una versió nova de dues maneres, totes dues dirigides per `osyr update`:

- **Codi**: els scripts, la configuració i els fitxers de Python de la carpeta de superposició de la imatge (`board/osyr/rootfs-overlay`). Es
  baixen del repositori git del projecte i es copien damunt del sistema que s'està executant, normalment sense reiniciar. Això
  és `osyr update code`.
- **Imatge**: un sistema sencer nou, escrit a l'*altra* ranura del sistema (A o B, vegeu [[boot-and-slots]]) mentre la
  actual continua funcionant. L'ordinador l'arrenca una vegada, de prova, i només el conserva si funciona. Això és
  `osyr update image`. Només existeix en un OSYR instal·lat en un disc; el llapis USB té una sola ranura.

Tres problemes donen forma al codi:

1. **Confiança.** Un ordinador mai no ha d'instal·lar res que el projecte no hagi fet. Cada versió es signa amb una clau que
   no és al servidor de compilació, i l'ordinador comprova la signatura amb claus que ja té.
2. **Una versió dolenta no ha de deixar l'ordinador mort.** El sistema antic no es toca fins que el nou ha demostrat
   que funciona, i el camí de tornada és automàtic.
3. **Persones i contrasenyes.** Des de la v0.60 diverses persones comparteixen un ordinador, i cada ranura té la seva còpia dels
   fitxers de comptes. Una actualització no pot perdre una persona afegida, ni una contrasenya canviada, a l'altra ranura.

Els dos recorreguts segueixen una actualització en el temps: [[when-an-update-arrives]] i [[when-power-fails-during-update]].

## Les ordres {#commands}

Les registra `register` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#register}} (les
d'imatge, `register` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#register}}). Gairebé totes necessiten
root; al xat de l'assistent la persona escriu `/update`.

| Ordre | Què fa |
| --- | --- |
| `osyr update apply` | la que cal recordar: en un disc instal·lat, una versió sencera nova si n'hi ha (`image_apply`), si no el codi (`code_apply`); vegeu `update_apply` |
| `osyr update undo` | desfà l'última actualització: una de codi si n'hi ha una còpia, si no la d'imatge (`update_undo`) |
| `osyr update code check\|apply\|rollback\|notify` | l'actualització de codi, per passos |
| `osyr update image check\|apply\|rollback\|status\|keep` | l'actualització d'imatge, per passos; `keep` conserva una versió nova que no es va conservar a la primera arrencada |
| `osyr update image confirm\|rearm\|notice\|fallback\|accounts` | no són per a les persones: les executen unitats de systemd i l'escriptori (més avall) |
| `osyr update browser status\|notice` | la versió del navegador i si és vella; el navegador mateix arriba amb la imatge: [[the-box#other-browser]] |

`apply` i `rollback` pregunten primer: «s/N» en un terminal. Cridats amb `--json` (com fa l'assistent) responen
`CONFIRM_REQUIRED` amb un testimoni curt, i l'ordre s'executa de nou amb `--confirm TOKEN`. El testimoni és un hash del que
passarà, de manera que no pot confirmar una altra cosa (`token_for` als dos fitxers).

Cada ordre d'`update` l'envolta `logged` a `update.py`: els errors, les caigudes, els refusos que només volen dir «ara no» i
cada `apply` reeixit van com una línia JSON a `/home/.osyr-update.log` i al diari (`log_event`). `/home` és
compartit per les dues ranures, de manera que el registre sobreviu a tornar enrere; `osyr-diag` n'envia les últimes línies ([[diagnostics]]).

## De qui es fia: claus i signatures {#trust}

Tres fitxers petits a `/etc/osyr/` decideixen qui pot signar i d'on vénen les versions:

- {{file:board/osyr/rootfs-overlay/etc/osyr/update-signers}}: les claus públiques que poden signar, en el format «allowed signers»
  d'`ssh-keygen`, cadascuna amb els seus `namespaces`: `git` per a les etiquetes signades, `osyr-image` per als manifests d'imatge.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update-revoked}}: claus retirades; no s'accepta res del que van signar. La clau
  que va signar fins a la v0.40.0 hi és llistada.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update.conf}}: d'on vénen les versions (`REPO`, `BRANCH`, `IMAGE_URL`),
  el canal (`release`, el de per defecte, o `main`, sense signar i només per a desenvolupament) i `AUTO_CHECK`. Es pot afegir `FILE_UPDATE=no`
  per apagar l'actualització fitxer a fitxer.

Una adreça a `update.conf` ha de començar per `https://` tret que el sistema sigui un sistema de proves (`https_only`; un sistema
de proves té el fitxer `/etc/osyr/testing`, que cap versió no inclou).

:::note
Aquests tres fitxers **mai no es porten del sistema antic** en una actualització d'imatge (`NOT_KEPT` a `image.py`):
si no, la còpia canviada d'una persona mantindria de confiança per sempre una clau retirada. Només es queden les opcions sí/no `AUTO_CHECK` i
`FILE_UPDATE` d'`update.conf` (`CONF_KEPT`, `update_conf`). Una actualització de codi tracta els dos primers fitxers igual
(`TRUST` a `update.py`).
:::

### Etiquetes signades: el codi {#code-trust}

`osyr update code` baixa el repositori a `/var/lib/osyr/src` amb git i crida
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#verified_tag}}. Agafa l'etiqueta `v*` més alta que tingui una
signatura vàlida d'una clau de `update-signers` (`git verify-tag`, amb la llista de revocades) i que porti el seu propi nom
*dins* del text signat (`tag_inside`; una etiqueta signada servida amb un altre nom s'omet). Aquesta etiqueta no ha d'estar
signada abans de l'última versió aplicada, ni datada més d'un dia (`CLOCK_MARGIN`) per davant del rellotge de l'ordinador;
si no, l'actualització es refusa.

El nom i la data de l'última versió aplicada es guarden a `/var/lib/osyr/release` (`record_release`). És un terra:
una versió signada antiga que s'ofereix de nou es refusa (`NoRelease`); un terra posterior al rellotge l'explica
`floor_problem`.

### El manifest signat: la imatge {#image-trust}

Una imatge la descriu un fitxer de text petit, `osyr.img.xz.manifest`, amb la seva signatura (`.manifest.sig`). `latest`
baixa tots dos i {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#verify}} comprova la signatura amb
`ssh-keygen -Y verify` al namespace `osyr-image`. El manifest conté la versió, el commit i el sha256 de la
imatge comprimida, de la partició root que hi ha a dins i (per a l'actualització fitxer a fitxer) de la llista de fitxers. Una root
no es conserva mai tret que el que s'ha escrit coincideixi amb el hash signat.

El manifest també té una data `EXPIRES`, 90 dies després que es faci (`--days` a `image-manifest.py`). Un ordinador refusa
un manifest caducat (`expired`): sense data, un servidor podria mostrar per sempre la mateixa versió signada antiga. El rellotge
no es fa servir com a única garantia: `today` pren el més tardà entre el rellotge, la data de compilació de la imatge en marxa i la data de
l'última versió aplicada.

La versió mai no retrocedeix: `is_newer` pregunta a git si el commit nou descendeix de l'instal·lat. Les imatges compilades
abans que l'historial del repositori es reiniciés el 12 de novembre de 2026 es comparen per data.

## Actualitzacions de codi: fusió a tres bandes {#code}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_apply}} copia els fitxers de la superposició que han canviat. La
persona n'ha pogut editar alguns, de manera que per a cada fitxer `plan` compara la **base** (el commit instal·lat), la **nova** (la versió)
i l'**actual** (el fitxer al disc):

| Situació | Resultat |
| --- | --- |
| només la versió l'ha canviat | s'instal·la el fitxer nou |
| només la persona l'ha canviat | es conserva |
| tots dos l'han canviat | es conserva el fitxer de la persona, el nou es deixa al costat com a `<file>.osyr-new`; però per a `update-signers` i `update-revoked` guanya el nou |
| la versió l'ha eliminat | s'elimina si no s'ha tocat, es conserva si la persona l'ha canviat |

Abans de tocar res, els fitxers antics es copien a `/var/lib/osyr/updates/<date>/` amb un `manifest.json`;
`code_rollback` els torna tal com eren (propietari, mode, enllaços). Els fitxers s'escriuen amb un nom temporal i es mouen al seu
lloc (`write_file`), de manera que un script mai no queda mig escrit. El commit en què és el codi, `/var/lib/osyr/code-commit`
(`CURRENT`), es substitueix de la mateixa manera amb `write_current`, buidat al disc amb la seva carpeta, de manera que un tall de corrent deixa
el commit antic o el nou, mai un fitxer buit. No es llegeix ni s'escriu res de sota `home/`: root no treballa mai a
la carpeta d'una persona (`USER_AREA`). Els canvis que necessiten una imatge nova (kernel, `package/`, el [[glossary#defconfig|defconfig]]) només es llisten
(`IMAGE_PATHS`; l'script de signatura de la versió n'és un).

Després `go_live` pregunta a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py#plan}} què ha de passar perquè no calgui
reiniciar:

- la majoria d'ordres, biblioteques i configuracions es llegeixen a cada ús: no cal fer res;
- alguns serveis es reinicien (`SERVICE_FILES`: el model, el tallafoc, els serveis d'energia...);
- parts de la sessió ([[glossary#sway|sway]], la barra, el bloqueig per inactivitat, les notificacions, el xat) s'escriuen a `/run/osyr/session-reload`,
  i el xat les torna a llançar quan torna de `/update` (`SESSION_FILES`);
- tot el que es llegeix a l'arrencada (`REBOOT_PREFIXES`) **i qualsevol fitxer que no coneix** demana un reinici, la opció segura per defecte.

## Actualitzacions d'imatge: l'altra ranura {#image}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_apply}} és llarg perquè cada pas és un lloc on pot faltar
el corrent ([[when-power-fails-during-update]]). En resum:

1. `image_check`: baixar i verificar el manifest, comparar versions, dir quant es baixaria.
2. En una màquina amb carpetes personals xifrades, refusar una versió anterior a la 0.60, que no les pot obrir (`homekey_gap`). Després que la
   ranura s'escrigui, la mateixa comprovació hi mira a dins `osyr-homekey`, el mòdul [[glossary#pam|PAM]] i les opcions [[glossary#fscrypt|fscrypt]] del kernel.
3. Refusar quan una prova no ha acabat (`boot_pending`, vegeu [[updates#refusals]]).
4. Preguntar a la persona. Després agafar el pany de la ranura i, a `_apply_to_slot`, fusionar els canvis de comptes de l'altra ranura en aquest
   sistema ([[updates#accounts-merge]]) i **esborrar el registre de la prova**.
5. Construir el sistema nou a l'altra ranura, fitxer a fitxer o des de la imatge sencera (més avall).
6. Moure-hi l'estat del sistema (`migrate`), portar-ne el codi a l'última versió signada (`sync_code`), habilitar
   els serveis A/B (`enable_units`).
7. Al final, `set_boot` escriu els fitxers de [[glossary#grub|GRUB]] i `write_trial` anota que el sistema nou és de prova.

Mentre s'executa, el fitxer `/run/osyr/no-idle` existeix, de manera que l'ordinador no se suspèn.

### Fitxer a fitxer {#file-by-file}

Si el manifest anomena una llista de fitxers (`has_files`; s'apaga amb `FILE_UPDATE=no`), el sistema nou es construeix a partir del
que s'està executant. La llista es fa en publicar amb {{file:scripts/image-files.py#build}}: una línia per entrada de l'arrel
de la imatge amb tots els seus atributs i sha256, i un *objecte* comprimit per cada contingut de fitxer diferent (els models grans
no en tenen: es copien del sistema en marxa). El sha256 de la llista és al manifest signat, de manera que cada byte i
cada atribut queda cobert per la signatura de la versió.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#files_update}} comprova que el sistema nou càpiga a la ranura,
hi fa un sistema de fitxers ext4 nou (`mkfs.ext4`), i `fill_tree` recorre la llista: un fitxer el sha256 del qual coincideix amb el del
sistema en marxa es copia (`copy_verified`); els altres es baixen com a objectes (`fetch_objects`, amb `curl -q`, que no llegeix cap `.curlrc` de la carpeta personal, a
`/home/.osyr-update-objects`) i es desempaqueten (`unpack_object`), cadascun comprovat contra el seu sha256. Després la ranura es munta
de nou en **només lectura** i `verify_tree` comprova cada entrada contra la llista (tipus, mode, propietari, hora, enllaços, atributs,
contingut) i que no hi hagi res més.

Quan ha canviat poc, només es baixen uns quants megabytes. Si els objectes necessaris serien més de la meitat de tota la
baixada (`files_limit`), o més de 2.000 (`MAX_OBJECTS`), es fa servir la imatge sencera: una sola petició
represa que es comprova com un sol hash. El mateix passa davant de qualsevol error: `_apply_to_slot` registra un esdeveniment `fallback` i continua amb
la imatge sencera.

### La imatge sencera {#whole-image}

`download` baixa la imatge a `/home/.osyr-update`, la reprèn si es talla, i comprova la mida i el sha256. Quan
aquest ordinador ja té els models de la versió nova, baixa la `osyr-update.img.xz` més petita (la root sense els
models) i hi copia els seus propis models (`plan`, `copy_models`). `write_root` envia la partició root a l'altra
ranura en flux, calculant el hash pel camí, i la compara amb `ROOT_SHA256`. Després `e2fsck`, un UUID aleatori nou (`tune2fs -U random`:
GRUB troba la root per UUID, i el llapis té el mateix) i `resize2fs`.

### Moure l'estat {#migrate}

La root nova és una imatge neta. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#migrate}} hi copia
el que fa que aquest ordinador sigui *aquest* ordinador: llengua, nom de la màquina, identificador de la màquina, fus horari, claus de host SSH, dades de wifi i Bluetooth,
crontabs i unes quantes coses més (`COPY_FILES`, `COPY_DIRS`; no `/etc/subuid` ni `/etc/subgid`, que els porta la fusió de
comptes, ni `/etc/login.defs`, on la còpia pròpia de la imatge nova és la correcta), el clon del repositori de codi, els fitxers canviats de la persona
a `/etc/osyr` (`merge_osyr_conf`, una [[glossary#three-way-merge|fusió a tres bandes]] com l'anterior), el terra de `/var/lib/osyr/release`, i la línia de `/home`
de `fstab`, amb `nosuid,nodev` afegit (`home_line`). L'indicador desat del model només es porta quan hi ha com a
màxim una persona ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#carry_llama_slot}}): el prompt sencer més nou (`prefix-...`) i el cap més nou
(`head-...`, l'inici del prompt abans de la primera eina d'aplicació). El cap també va sol: des de la v0.73.0 la lectura anticipada desa primer el cap, i un ordinador lent pot tenir només el cap. Cadascun passa per `carry_one`: només un fitxer del número de la
persona única, obert sense seguir enllaços (`open_newest_slot`, perquè el compte del model podria posar enllaços en aquella carpeta), copiat amb un nom temporal
i canviat de nom, i només si hi ha espai de sobra. Un error es diu i l'actualització continua: és només una memòria cau ([[model-server#saved-prompts]]). Els llocs que viuen al disc de carpeta personal xifrada no es copien en clar
(`privstate`, vegeu [[people-and-homes]]). Els comptes també es fusionen (més avall).

## Prova, conservar i tornar enrere {#trial}

GRUB llegeix dues opcions de `/osyr/grub/grubenv` a la partició d'arrencada ([[boot-and-slots]]; l'script de GRUB
l'escriu {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}):

- `slot` és el sistema bo, el que sempre arrenca;
- `try` és «arrenca aquest altre una vegada». GRUB l'esborra quan l'arrenca.

Després d'un `apply` reeixit, `slot` continua sent el sistema antic i `try` és el nou. Així el nou s'inicia **una vegada**. Si
alguna cosa va malament, la propera arrencada és l'antic, sense que ningú hagi de fer res.

**Confirmar.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}} executa
`osyr update image confirm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_confirm}}) a cada
arrencada d'un sistema instal·lat. En una arrencada de prova escriu `slot=<aquest>` a [[glossary#grubenv|grubenv]], però només després que `healthy` ho
digui: algú ha iniciat sessió a [[glossary#tty1|tty1]], sway respon al seu socket i el servei del model no ha fallat, tots dos durant 45 segons
seguits (`STABLE`), dins de 300 segons (`HEALTH_WAIT`) de l'inici de sessió. Fins a l'inici de sessió espera tant com calgui,
perquè un disc sense xifratge demana la contrasenya a tty1; si es tanca la sessió durant la comprovació, espera un inici de sessió nou. Arribar al target multiusuari no n'hi ha prou: amb una
pila gràfica trencada s'hi arriba igualment, en una consola de text. Si el sistema nou no és sa, confirm anota
`unkept` amb el motiu, ho diu en pantalla a un administrador i deixa grubenv tal com és: el proper reinici torna enrere. Quan la comprovació s'acaba, la unitat engega `osyr-old-firefox.service`. Si aquesta versió és la conservada, aquest servei esborra la
còpia del navegador que van baixar les versions v0.69.0 a v0.76.0 ([[the-box#other-browser]]).

**Una aturada ordenada durant la comprovació.** Una persona pot apagar l'ordinador mentre la versió nova encara es comprova,
i això no és una comprovació fallida. {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service}} no fa res en arrencar, però el seu `ExecStop`
executa `osyr update image rearm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_rearm}}) quan l'apagada l'atura. La unitat s'ordena perquè s'aturi abans
d'`osyr-boot-ok` i del servei del model. Sota el pany, `rearm` torna a escriure `try` (primer grubenv, després el registre com a `pending`)
només si es compleix tot això: el registre és d'aquest sistema, encara és `waiting` i sense cap problema; hi ha una feina d'apagada a la cua
(`shutting_down`: un reinici amb `kexec` no llegeix mai `try`, així que no en compta); confirm no ha deixat cap marca de fallada
(`FAILING`, `/run/osyr-image-failing`, escrita mentre l'escriptori o el model fallen passats `FAIL_GRACE` segons) i el model funciona; i el registre compta
menys de `MAX_STARTS` (3) arrencades (confirm suma una a `starts` a cada arrencada). Així, una versió nova costa com a màxim tres
arrencades. Un bloqueig, una caiguda o un tall de corrent no executen mai la unitat: GRUB ja havia esborrat `try`, i la versió anterior arrenca com abans.
Una comprovació fallida, un keep i un rollback guanyen a un nou armat: confirm torna a treure `try` (`_disarm`) quan la comprovació falla, i
un confirm d'una prova que ja ha fallat mai no n'inicia una de nova. Mentre la comprovació s'executa, la persona rep un avís
(`CHECKING`, un per a cada arrencada), i un altre quan la versió es conserva (`KEPT`).

**El registre.** `/home/.osyr-image-trial` (`TRIAL`) és un fitxer JSON petit que veuen les dues ranures. Anomena la ranura de prova,
el seu commit d'imatge, el nombre d'arrencades (`starts`) i un estat: `pending` (armat), `waiting` (l'arrencada de prova espera l'inici de sessió) o `unkept` (amb el
motiu). Cada registre té un id aleatori, i confirm només escriu mentre el registre encara és el seu (`still`). Quan el sistema antic
torna després d'una prova fallida, el seu confirm marca el registre com a `unkept` (`NO_START` o `LATE`), i a l'inici de l'escriptori
`osyr update image notice` mostra un avís fins que es tanca (`image_notice`).

**Mode d'emergència.** Si el sistema de prova cau al mode d'emergència, un drop-in d'`emergency.service` executa
`osyr update image fallback`, que espera 10 segons i reinicia cap al sistema anterior.

**Conservar i tornar enrere.** `image_keep` al sistema nou escriu `slot` a l'acte; des del sistema antic fusiona comptes,
torna a moure l'estat a la ranura nova i arma una altra prova. `image_rollback` torna a fer bona l'altra ranura,
amb l'estat actual mogut cap a ella; si aquella ranura té una versió nova de prova, fa el que fa keep, de manera que
la comprovació no s'omet. `apply` i `rollback` refusen un sistema que no pot obrir les carpetes personals de les persones
(`UPDATE_IMAGE_NO_HOMES`).

### Refusos i panys {#refusals}

`apply` mai no canvia el que la persona o el sistema han fixat per a la propera arrencada, i mai no escriu la ranura que GRUB arrencarà
a continuació:

| Codi | Quan | Què cal fer |
| --- | --- | --- |
| `UPDATE_IMAGE_TRIAL` | el sistema en marxa és una versió nova que encara no s'ha conservat (encara es comprova, o `unkept`) | esperar, conservar-la, o tornar enrere |
| `UPDATE_IMAGE_RESTART_FIRST` | hi ha un keep o un rollback armat a grubenv i l'ordinador no s'ha reiniciat | reiniciar, i després actualitzar |
| `UPDATE_IMAGE_BUSY` | `keep` o `rollback`: un altre apply, keep o rollback té l'altra ranura. `apply`: aquella ranura és muntada | esperar i executar de nou |

Els dos primers es registren com a «més tard», no com a errors (`LATER`). Un registre de prova sobrant d'un sistema que grubenv ja
arrenca (el corrent va faltar just després de confirm) l'elimina `settled_trial`, de manera que no pot refusar totes les actualitzacions per sempre.

Dos fitxers de pany mantenen separades les ordres: `/run/osyr-update.lock` (`LOCK`, passos curts sobre el registre de prova i grubenv)
i `/run/osyr-update-slot.lock` (`SLOT_LOCK`, mantingut mentre l'altra ranura es llegeix, s'escriu o s'hi fusiona). Un segon
`apply` l'espera; `keep` i `rollback` refusen a l'acte. Qui canvia comptes prova els dos panys durant 5
segons com a màxim (`other_slot_free`); si estan ocupats, el canvi queda com a nota i l'actualització el porta quan s'alliberen
(`accounts_later`).

## Comptes: la fusió entre ranures {#accounts-merge}

Cada ranura té els seus propis `/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/gshadow`, `/etc/subuid` i `/etc/subgid`. Les
carpetes personals de les persones i els seus fitxers de clau són a `/home`, compartit. Així, quan l'ordinador arrenca l'altra ranura, aquella ranura ha de
conèixer les mateixes persones ([[people-and-homes#both-slots]]). Les regles són a `merge_accounts` a `image.py`; la banda
d'escriptura és `accounts_note` i `accounts_carry` a `people.py`:

- **Una persona que només és a una banda s'afegeix** a l'altra. Una persona a totes dues pren la línia de la banda considerada més nova.
- **Les persones eliminades continuen eliminades.** Una fusió només afegeix, de manera que una eliminació es porta com a pas propi (`drop_account`, amb l'uid de la
  persona, perquè una persona nova amb el mateix nom no es toqui).
- **Administradors.** A `wheel` i `osyr-people` (`MANAGED_GROUPS`), la pertinença de la banda més nova substitueix la de l'altra
  per a cada persona que té, de manera que treure algú com a administrador es manté a totes dues ranures. Si totes dues ranures han canviat des que
  es van posar d'acord per última vegada (totes dues porten la marca de caducitat), una persona es queda en aquests grups només si totes dues bandes ho diuen, tret que això no deixi
  cap administrador (`_admins_left`).
- **Contrasenyes.** En aquest cas de canvi a totes dues bandes guanya la línia de shadow canviada més tard; el mateix dia, la banda que s'ha executat més
  recentment (`_newer_password`).
- **El compte de fàbrica.** La imatge inclou la persona del llapis `osyr`, amb la contrasenya de fàbrica. Si el sistema des del qual es fusiona té
  persones però cap compte així, la còpia de la ranura nova s'elimina (`drop_stick_user`), de manera que una actualització mai no torna a portar
  una contrasenya coneguda.
- **Els rangs d'id subordinats** (que fan servir els contenidors sense root) es fusionen tret que se superposin amb els d'una altra persona
  (`merge_subids`). Una persona pot tenir diversos rangs (`usermod --add-subuids` en dona un segon): es porten tots (`_subid_lines` llegeix els fitxers com a llistes de línies, i `_write_table` accepta una llista simple per a ells); un rang que se superposa amb el d'una altra persona es deixa i s'avisa del nom, mentre que els altres rangs d'aquella persona sí que passen, i les línies d'altres noms a la destinació es queden com estan.

**Escriure abans.** Cada canvi de compte primer s'anota a `/home/.osyr-accounts/pending` (`pending_add`; carpeta del root,
mode 0700, afegit i sincronitzat, i només mentre `/home` és muntat), després es fa, després es porta a l'altra ranura:
aquella ranura rep la marca `/var/lib/osyr/accounts-stale` (`mark_stale`) i s'hi eliminen les persones eliminades. La nota
només s'esborra quan s'ha acabat de portar (`pending_take`, `pending_done`). A cada arrencada, si hi ha la marca o una nota,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} executa `osyr update image accounts`
(`image_accounts`) abans de qualsevol inici de sessió. `apply`, `keep` i `rollback` fan primer la mateixa fusió, abans d'escriure l'altra
ranura.

**Escriure els fitxers.** Cada fitxer de comptes es substitueix sencer per `_write_table`: un fitxer nou (mai a través d'un enllaç),
escrit i buidat al disc (`fsync`), reanomenat damunt de l'antic, i després la carpeta buidada. Els fitxers s'escriuen
en un ordre fix, `ACCOUNT_FILES`: primer els rangs subordinats (`merge_subids`), després `shadow`, `gshadow`, `group`,
i `passwd` **al final**. Un nom només existeix per a l'inici de sessió a través de la seva línia de `passwd`, de manera que un tall en qualsevol punt abans de l'últim
reanomenament deixa el sistema com era per iniciar sessió, més com a molt línies que ningú no pot fer servir; i una fusió repetida encara veu
el `passwd` de la destinació tal com era i decideix el mateix. `drop_account` fa servir el mateix ordre. La marca de caducitat i les
notes només s'eliminen després de la fusió, de manera que una fusió tallada pel corrent s'executa de nou a la propera arrencada.

:::note
Abans de l'arranjament de la v0.60.0 l'ordre era `passwd` primer, sense `fsync`, i un tall podia deixar una persona acabada d'afegir a
`passwd` però no a `shadow`. `merge_accounts` també ho repara: una persona que totes dues bandes tenen amb el mateix uid i
grup, que falta al `shadow` de la destinació però és al de l'origen (`half`), es tracta com a afegida (la
contrasenya de l'origen, el grup propi i les pertinences), i el grup propi d'una persona trobat sense la seva línia de `gshadow` la recupera.
:::

## Publicar: com es fa una versió {#publishing}

Aquesta part s'executa al servidor de compilació i a l'ordinador del propietari, no als ordinadors.

1. **Compilar.** `make` compila `osyr.img`, des d'un commit net. La versió necessita una entrada a `web/changelog.html`.
2. **Primera execució: `scripts/publish.sh img vX.Y.Z`.** Puja `main` (l'script de signatura baixa el commit de
   GitHub), comprimeix la imatge, i {{file:scripts/image-manifest.py}} escriu el manifest (el sha256 de tot,
   `EXPIRES`) i la imatge d'actualització petita sense models; amb `OSYR_FILE_UPDATE=1` també fa la llista de fitxers i
   els objectes (`files_build`, que crida `scripts/image-files.py`). La clau **no** és al servidor: el manifest s'escriu
   *sense signar*; l'script anota la versió que espera (versió, commit i el sha256 del manifest) a
   `build/pending-release`, imprimeix què cal executar i s'atura.
3. **Signar, a l'ordinador del propietari.** En un ordinador amb OSYR, el propietari executa `osyr release sign`: la imatge porta
   l'script ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/release.py}} l'executa, només per a una persona en
   un terminal; l'assistent no pot). En els altres és `sh sign-release.sh`. Sense arguments, l'script llegeix aquesta nota del servidor (tres
   línies, cadascuna comprovada en la seva forma exacta); els valors també es poden escriure. La clau es busca a `~/.ssh` (`OSYR_KEY` tria un altre camí). {{file:scripts/sign-release.sh}} baixa llavors el commit de GitHub, el mostra i
   pregunta. Signa l'etiqueta `vX.Y.Z` (amb «OSYR vX.Y.Z» i el sha256 de la imatge a dins) i el manifest, verifica tots dos
   contra els `update-signers` d'aquell mateix commit, i només llavors els envia al servidor.
4. **Segona execució, la mateixa ordre.** (Les dues execucions d'`img`, `vbox` i `hyperv` demanen primer a `scripts/weekly-guard.py`
   si la compilació setmanal té la carpeta de compilació, i s'aturen si la té: [[build-and-image#weekly]]; un programa del projecte, no és a la imatge.) Puja `main` i l'etiqueta, comprova la signatura del manifest i que l'etiqueta
   anomeni el sha256 d'aquesta imatge, després publica la imatge d'actualització, la imatge, la llista i els objectes, i el manifest
   **al final** (qui el llegeix ja hi troba el que anomena), comprovant des de fora que el web serveix els mateixos
   bytes. Un cop la signatura és bona, esborra `build/pending-release`. `scripts/publish.sh vbox` fa després el `.ova` de VirtualBox. `scripts/publish.sh hyperv` fa igual `osyr.vhdx.zip` (experimental, sense provar a Hyper-V): un VHDX dinàmic de 32 GiB, comprovat amb `qemu-img` i arrencat a QEMU en BIOS i en UEFI, i posat en un zip. Abans de les imatges publica el paquet del navegador (`browser_publish`, a `releases/browser/`), perquè
   el codi publicat es pugui compilar; les dues execucions comproven primer que el paquet hi és i és el que fixa el commit de la
   imatge (`browser_check`).
5. **Cap versió nova en 90 dies?** {{file:scripts/renew-manifest.sh}} fa el mateix manifest amb un `EXPIRES` posterior,
   signat de la mateixa manera (`sign-release.sh renew`).

{{file:scripts/render-web.py}} omple les plantilles del web amb el que s'ha publicat, i {{file:scripts/make-og.py}}
fa la imatge de previsualització que mostren les xarxes socials.
{{file:scripts/publish-prune.sh}} treu de `build/` el que deixa una publicació, i només els fitxers que el web
ja serveix byte a byte (o més antics). {{file:scripts/release.sh}} signava etiquetes amb una clau del servidor
fins a la v0.40.0 i no es fa servir des de la v0.41.0.

Les pàgines que omple són sis: la principal, sobre, resultats (la comparació mesurada del model amb un de més gran), ajuda, el registre de canvis i les baixades; `publish.sh` copia les mateixes sis.

:::why
La clau de versions no toca mai el servidor de compilació, de manera que qui hi entrés podria compilar una imatge però no signar-la.
L'ordinador comprova dues vegades més: el manifest ha d'anomenar el hash del que baixa, i la llista signada ha de coincidir amb
cada fitxer que escriu.
:::

## La comprovació diària {#check}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} inicia
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service}} 15 minuts després de l'arrencada i després cada dia
(`Persistent=true`, de manera que un ordinador que era apagat es posa al dia; fins a 30 minuts de retard aleatori). El servei executa
`osyr update code notify` (`code_notify`) com a root, amb límits de systemd, i **no instal·la res**. Si `AUTO_CHECK=yes`,
comprova si hi ha una imatge nova (disc instal·lat), després codi nou, i avisa un administrador una vegada per versió
(`notify_once`, recordat a `/var/lib/osyr/update-notified`; `send_to_admin` a `notify.py` guarda l'avís per al
proper administrador que iniciï sessió si cap no és a la pantalla). Si no hi ha xarxa, s'omet en silenci. `osyr sys fix` pot posar en pausa la comprovació
fins a 24 hores ([[diagnostics]]).

## El que això no fa {#limits}

- Res no s'instal·la sol: una persona sempre diu que sí.
- Una actualització de codi no pot canviar el kernel ni el carregador d'arrencada d'un sistema en marxa: això arriba amb una imatge.
- Al canal `main` no es comprova cap signatura, i la pregunta ho diu cada vegada.
- El codi d'actualització s'executa com a root i es fia de l'etiqueta signada; no pot protegir contra una clau de signatura robada i
  encara no retirada.
