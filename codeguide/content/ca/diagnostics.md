---
id: diagnostics
title: Diagnòstics: traces, autoproves i informes de problemes
short: Diagnòstics
summary: Com ajuda OSYR quan alguna cosa va malament: la traça que deixa cada eina, osyr sys i la seva prova de maquinari, el diagnòstic de l'ordinador lent, osyr-hwtest, i l'informe de problema i el seu receptor.
commit: 2e7aa764
---

## Per què existeix aquesta peça {#why}

OSYR s'executa en ordinadors corrents que ningú no ha provat abans: un xip de wifi amb un controlador dolent, un ventilador embussat, una
bateria gastada. Quan alguna cosa va malament, el propietari no sempre sap dir què, i qui ho arregla
no pot veure la màquina. Per això OSYR té quatre ajudes, de la més petita a la més gran:

1. **Una traça.** Cada eina escriu una línia sobre cada execució, de manera que un informe posterior pugui dir què ha fallat i quan.
2. **Autoproves.** `osyr sys selftest` i `osyr-hwtest` comproven el maquinari i diuen què funciona.
3. **Un diagnòstic.** `osyr sys diagnose` respon «per què va lent el meu ordinador?» i proposa arranjaments.
4. **Un informe de problema.** `osyr-diag` empaqueta els registres i els resultats de les proves i, si la persona hi està d'acord, els envia a un
   receptor que executa el projecte.

Una regla travessa les quatre: el que surt de l'ordinador es **tria pel nom i es comprova**, i mai no conté el que
la persona ha escrit, dit o guardat. Cada secció de sota diu què vol dir això per a la seva part.

## La traça: una línia per execució {#trace}

El fitxer {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py}} escriu `~/.local/state/osyr/tools.log`, una línia JSON per cada execució d'una
eina. Una línia té l'hora, l'`tool` (les paraules pròpies de l'ordre, com `box install`; mai el que les segueix), un
`event` (`ok`, `fail`, `crash`, `interrupted`...), un `code` de resultat (com `NET_NO_LINK`), els `seconds` que ha trigat i
un `detail` curt.

Qui l'escriu: `main()` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py}} registra cada ordre `osyr` quan acaba
([[osyr-cli]]), amb els marcs de l'error quan s'ha caigut. Una eina de Python pot envoltar la seva feina amb la classe
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py#timed}}. Un script de shell crida el programa petit
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-trace}} (`osyr-trace TOOL EVENT [CODE] [SECONDS] [DETAIL]`, que sempre acaba amb 0).

Tres regles mantenen el registre inofensiu:

- **El registre comprova el que rep**, sigui qui sigui qui el cridi. Un nom d'eina que no són paraules simples en minúscules, un esdeveniment o un
  codi amb una forma equivocada: tot es converteix en `?` (`record`, amb els patrons `TOOL`, `EVENT`, `CODE`).
- **El detall es neteja** amb `scrub`: les adreces web, les adreces de correu i les carpetes es substitueixen (una ruta només conserva
  el nom del fitxer), es converteix en una sola línia i es talla a `DETAIL_MAX` (200) caràcters. `clean_fields` fa el mateix per als
  camps de text lliure del registre propi del xat.
- **Una caiguda anomena llocs, no missatges.** `crash` escriu `cli.py:71 main > box.py:412 make ; OSError`: noms de fitxer, nombres de
  línia, noms de funció i la classe de l'error, mai el text de l'error (podria contenir un títol o un nom). Un error de fitxer que `cli.py` converteix en el resultat `FILE_ERROR` ([[osyr-cli]]) es continua traçant com una caiguda, perquè es trobi una ordre que ho hauria d'haver gestionat (encara no publicat: després de la v0.71.0). Només un error sobre un fitxer propi de la persona compta com a `FILE_ERROR` (`persons_file_error` a `cli.py`): un programa que falta, un fitxer propi d'OSYR que falta (sota `/usr`, `/etc`, `/run` o `~/.config/osyr`) o un error sense cap fitxer anomenat continua sent `INTERNAL_ERROR`, una falta d'OSYR mateix.

Res d'això no pot fer que una eina perdi la seva feina: un registre que no es pot escriure s'omet (`record` ho captura tot). El
registre es mou a `tools.log.old` quan passa de `LOG_MAX` (256 KiB). Quan root executa una ordre (l'actualització des del xat, un
temporitzador) no s'escriu res: la carpeta personal del root no és la de la persona, i root no ha d'escriure en una carpeta que és de la persona.

:::why
La regla del propietari és que cada eina deixa una traça, i que els errors es mostren i mai no s'empassen. Sense la
traça, un informe diria «no ha funcionat» i res més. Amb ella, qui llegeix l'informe veu quina
ordre ha fallat, amb quin codi, al cap de quants segons, i en quina funció si ha caigut, i tot i així no pot veure
res del que ha escrit la persona.
:::

## Les ordres del sistema: `osyr sys` {#sys}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sys.py}} és propietari de l'ordre `osyr sys` i construeix les seves subordres a `register`; les
més pesades viuen als fitxers de sota. (Una subordre més, `sys sudo`, pertany a [[guards]].)

| Ordre | Fitxer | Què fa |
| --- | --- | --- |
| `osyr sys status` | `sys.py` | què necessita l'atenció de la persona: la contrasenya de fàbrica, i l'altre navegador quan no s'ha pogut mantenir al dia |
| `osyr sys selftest` | `sys.py` | prova el maquinari, una línia cadascun |
| `osyr sys thermal` | `thermal.py` | temperatura, velocitat i estrangulament de la CPU |
| `osyr sys power` | `power.py` | el perfil automàtic de bateria / endollat |
| `osyr sys diagnose`, `osyr sys fix` | `slow.py` | per què va lent, i els arranjaments |
| `osyr sys time` | `clock.py` | data, fus horari i sincronització del rellotge |

### L'autoprova {#selftest}

`selftest` a `sys.py` executa la llista `TESTS`: `cpu`, `gpu`, `displays`, `backlight`, `battery`, `thermal`, `wifi`,
`bluetooth`, `sound`, `model` i `voice`. Cada prova és una funció petita que torna un estat (`ok`, `warn` o
`fail`) i una línia de detall. Una prova que llança un error es converteix en un `fail` amb la classe i el missatge de l'error, de manera que una prova
trencada no atura mai les altres. L'ordre té èxit quan cap prova ha fallat; si n'hi ha, respon
`SELFTEST_FAILED` i la seva pista diu al lector que enviï un informe (`REPORT`).

La prova de so, `t_sound`, és la més interessant. Reprodueix un to de 1000 Hz pel altaveu mentre grava
amb el micròfon, i després busca aquest to a la gravació amb el mètode de Goertzel (`goertzel`: la part de l'energia
del senyal en una freqüència). Si la part és superior a 0,05, tant l'altaveu com el micròfon funcionen. Si el
micròfon només ha gravat silenci, ho diu, i anomena les causes probables. El volum només es puja durant la prova
i es torna a deixar com era. Se sent un pip curt expressament. Grava de l'entrada per defecte expressament: comprova que la sortida per defecte arriba a l'entrada per defecte, de manera que, a diferència de l'escolta d'OSYR, no passa per la regla única del micròfon de `micpick.py` ([[voice#micpick]]).

### Temperatura i estrangulament {#thermal}

El model local manté el processador ocupat durant minuts, i un ordinador prim llavors s'escalfa i baixa la seva pròpia velocitat
(*estrangulament*), de manera que les respostes van lentes sense cap motiu visible. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/thermal.py}} llegeix els
nombres de `/sys`: la temperatura (`cpu_temp`, del sensor propi de la CPU, si no de la zona del paquet, si no de la zona més
calenta), quantes vegades els comptadors d'Intel diuen que la CPU s'ha estrangulat des de l'arrencada (`throttle_count`), i la velocitat
mitjana com a proporció del màxim (`freq_percent`). A partir de `HOT = 90` graus avisa. `osyr sys thermal`, la barra,
l'autoprova (`selftest_check`) i el diagnòstic de l'ordinador lent llegeixen aquestes mateixes funcions.

### El perfil d'energia {#power}

Amb bateria un portàtil ha d'estalviar energia; endollat ha de funcionar a tota velocitat. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/power.py}}
ho fa sol: `apply` tria el perfil (`on_ac`) i després canvia tres coses, només si el perfil
ha canviat de debò:

- la preferència d'energia de la CPU (`set_epp`: `balance_power` amb bateria, `balance_performance` endollat), quan el
  controlador en té una;
- la lluminositat de la pantalla (`set_brightness`): es baixa a `BATTERY_BRIGHTNESS` si era més alta, i es restaura quan
  torna el carregador, tret que la persona l'hagi canviat entretant;
- els fils del model (`set_llama`): menys amb bateria. El servidor del model no pot canviar els fils mentre s'executa, de manera que
  `restart_llama_when_idle` el reinicia només quan no respon, i si no ho torna a provar un minut després.

Dues coses ho inicien: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power.service}} a l'arrencada, abans del model, i una regla d'udev,
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}}, cada vegada que canvia la font d'energia. Els paràmetres són a
{{file:board/osyr/rootfs-overlay/etc/osyr/power.conf}} (`ENABLED`, `BATTERY_BRIGHTNESS`, `BATTERY_LLAMA_THREADS`). La unitat està
confinada: només pot escriure a `/run` i a sysfs, i només pot parlar amb aquesta màquina. Vegeu [[model-server]] per al model.

`osyr sys power` sense paraules és `show`: diu si l'ordinador és endollat, el nivell de bateria, i,
per a una màquina sense bateria, ho diu clarament i dona una pista al model, perquè un model petit va respondre una vegada
«el nivell no es mostra» per a un portàtil a què havien tret la bateria.

### Hora i fus horari {#clock}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py}} mostra la data, la zona i si el rellotge s'ajusta des d'Internet
(`show`), llista les zones per país o ciutat (`list_zones`) i fixa una zona (`set_zone`). Fixar-la necessita root, de manera que
passa per l'ajudant `osyr-settings-root` amb una regla que només permet aquesta forma sense contrasenya. La veritat de la
zona és l'enllaç `/etc/localtime` (`link_zone`).

### Paràmetres específics de portàtils {#hardware-files}

Uns quants fitxers petits de la imatge existeixen a causa de portàtils reals:

- {{file:board/osyr/rootfs-overlay/etc/modprobe.d/rtl8723be.conf}} apaga l'estalvi d'energia del xip wifi Realtek RTL8723BE (comú als
  portàtils HP del 2014-2017): despertar la seva ràdio bloquejava una CPU durant minuts i congelava la màquina, i
  l'estalvi d'energia de l'enllaç mateix feia que perdés el punt d'accés. El seu comentari diu on es va mesurar això.
- {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-resumed}} s'executa després de cada represa i escriu el temps d'activitat a
  `/run/osyr/resumed`. L'assistent el llegeix (`since_resume` a `warmup.py`): just després de despertar espera una estona un
  model remot que la xarxa encara no pot assolir, en comptes de caure enrere de seguida, i no es creu una velocitat
  mesurada just després de despertar.
- {{dir:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/}} té un drop-in que fa que `sleep.target` porti la unitat que
  bloqueja la pantalla abans de dormir. El bloqueig en si s'explica a [[login-and-session]].

## «Per què va lent el meu ordinador?» {#slow}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} és el fitxer més llarg d'aquesta peça, i existeix perquè la queixa més comuna
en un ordinador vell és «va lent». `osyr sys diagnose` mira, en uns quants segons i sense canviar
res, el que sol causar-ho, i ordena les causes.

**Mirar.** `gather` recull els fets, cada part per separat, de manera que una que falla s'anota (una línia `step_fail` a
la traça, i una llista `skipped` a la resposta) i la resta continua: els processos i la càrrega de CPU (`processes`,
`sample`), la memòria i el swap (`memory`), l'espai lliure al disc i les esperes (`disks`), la temperatura i els ventiladors (`thermal`, `fans`),
el perfil d'energia, els serveis fallits o que es reinicien (`services`), els errors de l'última hora al diari (`journal`),
els fils i la memòria del model mateix (`model`), i les feines de fons (`background`). Les eines estàndard (`ps`,
`systemctl`, `journalctl`, `df`) i `/proc` i `/sys` són les fonts, de manera que les proves poden substituir tot un ordinador
per un de fals.

**Jutjar.** `analyse` converteix els fets en **causes**, cadascuna amb una puntuació, proves en paraules simples, i arranjaments
proposats. Exemples d'id de causa: `runaway-program`, `memory-full`, `disk-full`, `too-hot`, `model-threads`,
`power-saver-on`, `on-battery`, `service-loop`, `browser-tabs`, `background-jobs`, `log-errors`. Les cinc millors
surten ordenades de més a menys probable. El que només pot fer una persona (netejar les ventilacions, afegir memòria, canviar una bateria) és **consell**, mai
una acció.

**Arreglar.** `osyr sys fix` fa un arranjament cada vegada:

| `osyr sys fix ...` | Què fa |
| --- | --- |
| `close PID [--force]` | tanca un programa de la persona (`f_close`) |
| `stop-service NAME --user` | atura un servei propi de la persona |
| `clear-cache` | buida la carpeta de memòria cau de la persona |
| `power-saver on\|off` | el perfil d'estalvi d'energia |
| `model-threads N\|default` | menys fils per al model local |
| `pause-background` | posa en pausa la comprovació diària d'actualitzacions (fins a 24 hores) i la sincronització |
| `undo` | desfà l'últim arranjament que es pot desfer |

Cada arranjament primer pregunta a la persona: respon `CONFIRM_REQUIRED` amb la pregunta a la llengua de la persona (`ask`),
i el xat la mostra. El testimoni que ho confirma el fa `token` i es passa amb `--confirm`, una opció amagada de
l'ajuda que, com diu el seu comentari, porta el sí del xat, mai el del model. El que s'ha fet es desa a `~/.local/state/osyr/fixes.json` perquè `undo`
ho pugui revertir (`save_fix`, `f_undo`).

:::why
L'assistent no ha de poder fer mal a l'ordinador mentre intenta ajudar. Així que algunes coses **no** es tanquen ni s'aturen mai,
digui's el que es digui: els fils del kernel, els processos del sistema i d'altres persones, l'escriptori, el
terminal, els shells, el so, la xarxa, el xat i tots els programes d'OSYR, i el servidor del model (se li baixen els fils
en comptes). Les llistes són `NEVER_CLOSE`, `NEVER_CLOSE_PREFIX` i `NEVER_STOP` a `slow.py`. El text llegit dels
registres i de la llista de processos es marca com a dades, no com a instruccions (`NOTE`), perquè un programa hostil podria posar-se
un nom amb una frase dirigida al model.
:::

## La prova de maquinari: `osyr-hwtest` {#hwtest}

L'autoprova no ho pot comprovar tot: si s'ha sentit un pip, si un llapis USB es munta, si la pantalla
de bloqueig funciona. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-hwtest}} és una prova guiada per a una màquina real. Fa sol tot el que pot i
només pregunta a la persona el que necessita ulls o orelles. La llista és `TESTS`: `boot`, `boot-time`, `services`, `storage`,
`memory`, `selftest` (executa les proves de `sys.py`), `model`, `vision`, `clipboard`, `bluetooth`, `network`, `web`,
`battery`, `usb`, `lock` i `dictation`; també es comprova un recordatori. La prova `web` també comprova que les
finestres del navegador són una de visible a l'àrea de treball 2 i les altres al *scratchpad*, i que una pàgina que va a un altre lloc, torna enrere i
hi torna a anar continua mostrant cada pàgina (`web-cross-site`; [[falken-apps#tabbar]]).

Cada prova crida `record` amb `ok`, `warn`, `fail` o `skip`. Una pregunta la fa `ask`, que torna «ningú
allà» amb `--auto` o quan no hi ha terminal, i llavors la prova s'omet, mai falla. Al final el
resultat va a `~/.local/state/osyr/hwtest/` com a `last.json`, `last.txt` i una còpia amb data, i el programa ofereix
enviar-lo mitjançant `osyr-diag --no-screenshots --quick`.

| Opció | Significat |
| --- | --- |
| `--auto` | sense preguntes: les proves que necessiten una persona s'ometen |
| `--no-send` | no oferir enviar el resultat |
| `--only a,b` | només aquestes proves (`--list` les mostra) |

Una prova mostra com tracta les màquines lentes. La prova del navegador obre cada pàgina mitjançant `open_page`. Si el
navegador respon `PAGE_NOT_READY` (el seu motor encara s'està iniciant), la pàgina normalment encara arriba, de manera que
`read_until` la torna a llegir fins a `READY_WAIT` (150 segons) fins que hi són les paraules pròpies de la pàgina. Un navegador que
no és obert, una pàgina d'error o una pàgina que no arriba mai continuen fallant.

Les comprovacions de mitjans del navegador (`web-video`, `web-audio`) no esperen un temps fix: la del vídeo llegeix la pàgina de prova cada 2 segons fins que el vídeo porta 1 segon (com a molt `MEDIA_WAIT` = 30 segons), i la del so fins que la pàgina informa del so (com a molt `SOUND_WAIT` = 20 segons després de prémer; «AUDIO blocked» falla a l'instant), perquè un equip lent triga segons a arrencar el sistema de mitjans del navegador. Cada detall de l'informe es guarda en una sola línia.

## L'informe de problema: `osyr-diag` {#diag}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-diag}} és un script de shell, expressament: ha de funcionar des de la consola de text encara que
l'escriptori no hagi arrencat. Recull en una carpeta temporal privada (`umask 077`) i empaqueta un `.tar.gz`.

**Què recull.** Dades del sistema i de la imatge (`system.txt`, `build-info.txt`, el registre d'actualitzacions), maquinari (`cpu.txt`,
`memory.txt`, `pci.txt`, `usb.txt`, `dmi.txt`), qui ocupa la memòria (`memory-by-program.txt`, de
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py}}: només noms de programa, mai una línia d'ordres, amb nombre, RAM i swap), energia i temperatura, gràfics, so (incloent-hi les proves del còdec i de
cancel·lació d'eco), fitxers de veu i mides, el diari de systemd i les unitats fallides, l'estat del servidor del model i una
mesura curta de velocitat, la xarxa, l'estat d'instal·lació de l'altre navegador i el diari del seu instal·lador
(`other-browser.txt`, i el registre propi del llançador, només amb codis, [[the-box#other-browser]]), el resultat d'`osyr sys selftest` i l'últim `osyr-hwtest`. Cada ordre s'executa
mitjançant `run`, que la limita a `RUN_TIMEOUT` segons (20 per defecte) perquè res no pugui penjar la recollida.

**Memòria.** `oom.txt` diu quins programes s'han acabat perquè s'ha acabat la memòria, en aquesta arrencada i en l'anterior, per nom i mida, i el lloc que ocupen ara els programes de la sessió ([[login-and-session#memory]]).

**Què no recull mai.** No agafa les claus dels proveïdors d'IA, les contrasenyes de wifi (`/var/lib/iwd` es deixa estar), el text
dels recordatoris (només quants n'hi ha), ni `shell.log` (cada ordre que ha executat l'assistent). Els registres de la carpeta
d'estat de la persona s'envien **pel nom**: la llista `SENT_LOGS`, i una segona llista, `NEVER_SENT_LOGS`, de registres que es queden. Entre ells hi ha `browser-host.log` (el pont de missatges de l'altre navegador) i `camera.log` (cada ús de la càmera de la caixa, amb els noms dels programes de la persona; a la versió posterior a la v0.71.0, encara no publicada, també `microphone.log`, el mateix per al micròfon), i els seus `.old`. Un
registre nou no s'envia fins que algú decideix que s'ha d'enviar; la prova `tests/diag_cases.py` falla si l'arbre pot
escriure un registre que no és a cap de les dues llistes. Les aplicacions de Falken ([[falken-apps]]) només es descriuen pel seu funcionament:
`osyr-diag-apps` en inicia cadascuna a part i informa de recomptes i respostes sí/no, mai d'una nota, un correu ni un títol.

**Què pregunta.** Amb terminal primer pregunta què ha passat; el text va a `description.txt`, el primer que veu un
lector. Després, cadascun opcional i apagat per defecte: imatges dels escriptoris, quina de les
tres últimes captures s'inclou (màxim 4 MB cadascuna i 12 MB en total), i les cinc últimes converses dels
últims set dies (`SEND_CHATS`, fins a 2 MB). Finalment **llista cada fitxer amb la seva mida i pregunta «Send this
report?»** (Enviar aquest informe?). Sense terminal no puja res, tret que un programa que la persona ha iniciat sabent que envia un informe doni `--yes`.

**Els escriptoris, un per un.** L'error sol ser en un altre escriptori que el que es veu. Quan el terminal és una finestra de sway, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagdesks.py}} va a cada espai de treball que té finestres, perquè la persona vegi el que es capturaria, pregunta sí o no per aquest (també amb `--shot-now`), fa la captura només amb un sí i al final torna a l'espai de treball i a la finestra que la persona tenia; el terminal de l'informe s'aparta al scratchpad mentre es fa la captura. Un escriptori amb una finestra de la caixa forta o d'un secret (també la seva petició de clau), el vídeo d'una trucada o la pantalla bloquejada ni tan sols es mostra; una contrasenya omplerta en una pàgina no ho impedeix (aquesta regla és només per a la captura de l'assistent): la persona veu l'escriptori, rep un recordatori de revisar-lo si hi ha hagut un farciment, i decideix. Sense sway, sense terminal o quan el terminal no és una finestra de sway, pregunta una vegada per la pantalla a la vista, com abans.

| Opció | Significat |
| --- | --- |
| `--local` | només recollir; el fitxer es queda a `/tmp` |
| `--yes` | pujar sense preguntar |
| `--quick` | sense autoprova ni prova de velocitat del model (`osyr-hwtest` ja les ha fet) |
| `--message TEXT` | la descripció, sense preguntar |
| `--chats` / `--no-chats` | incloure o no les converses |
| `--screenshots` / `--no-screenshots` / `--shot-now` | captures de pantalla sense preguntar |

**On va.** {{file:board/osyr/rootfs-overlay/etc/osyr/diag.conf}} dona l'adreça (`URL`) i el valor per defecte per a les converses
(`SEND_CHATS=ask`); cada persona pot substituir el segon a `~/.config/osyr/diag.conf`. El testimoni de pujada és un fitxer a part,
`/etc/osyr/diag.token`, llegible només per root i pel grup `osyr-people`, de manera que qualsevol persona pot enviar un informe però
altres programes no. El testimoni va a `curl` en un fitxer de capçaleres, mai a la línia d'ordres, on `ps` el mostraria.
Després de la pujada el resultat s'escriu a la traça (`report ok` o `report fail CURL_n`), i el paquet s'esborra; només es queda
a `/tmp` amb `--local`, sense cap pujada configurada, o després d'una pujada fallida, perquè la persona el pugui copiar a mà.

## El receptor {#receiver}

L'altre extrem és {{file:scripts/diag-server.py}}, un servidor petit de Python (només biblioteca estàndard) que s'executa al
servidor del mateix projecte darrere d'Apache, a `https://ccmai.org/osyr-diag/upload`. No forma part de la imatge. Les seves regles,
segons el codi:

- el testimoni `Authorization: Bearer` ha de coincidir (`hmac.compare_digest`), si no `403`;
- una pujada fa com a màxim `MAX_UPLOAD` (64 MB); tots els informes junts com a màxim `MAX_TOTAL` (2 GB), si no `507`;
- un visitant pot pujar una vegada cada `MIN_INTERVAL` (10 s) i 24 vegades al dia (`limited`; un visitant IPv6 compta com a
  tota la seva /64, `bucket`);
- el fitxer s'escriu com a `.part` i només es reanomena quan és complet (`save_upload`), i es nomena a partir de la data, el nom
  del host (netejat) i un sufix aleatori;
- els informes més antics de `KEEP_DAYS` (30) s'esborren cada hora (`expire_reports`).

El mateix servidor també fa l'aparellament de proveïdors d'IA (`osyr ai pair`); això no són diagnòstics i no s'explica
aquí, tret que les seves petites peticions JSON (`read_json`) han de ser UTF-8 estricte i no niar més endins del que Python pot analitzar; si no, són una petició incorrecta. La unitat de servei {{file:scripts/osyr-diag-receiver.service}} l'executa com a compte propi, `osyr-diag`, sense
veure `/home`, només amb la xarxa de loopback, sense capacitats, i amb un límit de memòria de 256 MB; la seva capçalera enumera els passos
d'instal·lació.

## Què és protegit i què no {#limits}

- **L'informe és decisió de la persona**: res no s'envia sense la resposta a «Send this report?» o `--yes`.
- La traça i els registres triats es netegen, però la neteja es basa en patrons; el text lliure que una persona hagi escrit a
  les paraules pròpies d'una ordre no seria a la traça, ja que només es guarden les paraules de l'ordre, no els seus arguments.
- Les converses i les captures de pantalla poden mostrar coses privades; són opcionals, apagades per defecte, i la pregunta ho diu.
- El receptor guarda els informes 30 dies i qualsevol que tingui el testimoni en pot enviar un: és un canal de suport, no un
  arxiu segur.

## On mirar després

- Com es construeix i respon cada ordre: [[osyr-cli]].
- Les comprovacions de l'enduriment del sistema mateix, `osyr security status`: [[security-hardening]].
- Les proves d'aquesta peça (`tests/diag_cases.py`, `tests/trace_cases.py`, i els casos de `slow`, `power`,
  `thermal`): [[tests-and-bench]].
