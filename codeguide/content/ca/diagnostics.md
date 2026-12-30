---
id: diagnostics
title: Diagnòstics: traces, autoproves i informes de problemes
short: Diagnòstics
summary: Com ajuda OSYR quan alguna cosa va malament: la traça que deixa cada eina, osyr sys i la seva prova de maquinari, el diagnòstic de l'ordinador lent, osyr-hwtest, i l'informe de problema i el seu receptor.
commit: be28ecde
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
  línia, noms de funció i la classe de l'error, mai el text de l'error (podria contenir un títol o un nom). Un error de fitxer que `cli.py` converteix en el resultat `FILE_ERROR` ([[osyr-cli]]) es continua traçant com una caiguda, perquè es trobi una ordre que ho hauria d'haver gestionat (v0.72.0). Només un error sobre un fitxer propi de la persona compta com a `FILE_ERROR` (`persons_file_error` a `cli.py`): un programa que falta, un fitxer propi d'OSYR que falta (sota `/usr`, `/etc`, `/run` o `~/.config/osyr`) o un error sense cap fitxer anomenat continua sent `INTERNAL_ERROR`, una falta d'OSYR mateix.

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
| `osyr sys status` | `sys.py` | què necessita l'atenció de la persona: la contrasenya de fàbrica, i el navegador quan és antic o no és segur |
| `osyr sys selftest` | `sys.py` | prova el maquinari, una línia cadascun |
| `osyr sys thermal` | `thermal.py` | temperatura, velocitat i estrangulament de la CPU |
| `osyr sys power` | `power.py` | el perfil automàtic de bateria / endollat |
| `osyr sys power limit` | `powerlimit.py` | el límit de potència sostinguda del processador mentre és endollat |
| `osyr sys diagnose`, `osyr sys fix` | `slow.py` | per què va lent, i els arranjaments |
| `osyr sys time` | `clock.py` | data, fus horari i sincronització del rellotge |
| `osyr sys keyboard` | `keyswap.py` | els teclats; intercanvia les tecles Alt i Windows d'un |

### L'autoprova {#selftest}

`selftest` a `sys.py` executa la llista `TESTS`: `cpu`, `gpu`, `displays`, `backlight`, `battery`, `thermal`, `wifi`,
`bluetooth`, `sound`, `model` i `voice`. Cada prova és una funció petita que torna un estat (`ok`, `warn` o
`fail`) i una línia de detall. Una prova que llança un error es converteix en un `fail` amb la classe i el missatge de l'error, de manera que una prova
trencada no atura mai les altres. L'ordre té èxit quan cap prova ha fallat; si n'hi ha, respon
`SELFTEST_FAILED` i la seva pista diu al lector que enviï un informe (`REPORT`).

La prova `model` (`t_model`) demana al model local el seu estat de salut, cosa que carrega el model si està aturat.
Quan hi ha triat un proveïdor d'IA de fora no ho fa: aleshores el model local no cal, així que la prova només mira
(`local_up` a `ai.py`) i respon `warn` amb "not checked", tant si el model està carregat com si no. Una vegada
l'autoprova d'un informe va engegar el model de 5 GB en un ordinador que feia servir un proveïdor remot.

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

**Endollat o no.** `on_ac` deixa fora primer les fonts d'abast `Device` (la bateria d'un ratolí o d'un teclat no és
la de l'ordinador). Si no en queda cap bateria respon "endollat" (un ordinador de sobretaula o una màquina virtual).
Una bateria amb l'estat `Discharging` vol dir "amb bateria", sigui el que sigui el que estigui connectat. Si no, compta
una font de tipus `Mains` connectada, i una de tipus `USB` només quan diu que negocia la potència (`[PD` al seu
`usb_type`) o la bateria s'està carregant (`_charger_is_real`): un mòbil o un concentrador en un port USB normal
també surt com a connectat, i no és un carregador.

`osyr sys power` sense paraules és `show`: diu si l'ordinador és endollat, el nivell de bateria, i,
per a una màquina sense bateria, ho diu clarament i dona una pista al model, perquè un model petit va respondre una vegada
«el nivell no es mostra» per a un portàtil a què havien tret la bateria.

### El límit de potència del processador {#power-limit}

Molts portàtils es venen amb un límit de potència *sostinguda* (Intel en diu PL1: quants watts pot gastar el
processador durant molt de temps) més baix del que el mateix processador permet, així que una resposta llarga del
model local va més lenta del que podria. El firmware torna a posar aquest límit a cada arrencada, així que un valor
canviat a mà es perd. `osyr sys power limit`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/powerlimit.py}}) guarda la tria de l'administrador i l'aplica de
nou tot sol.

- **Què s'escriu.** Només la restricció a llarg termini (`constraint_0`, anomenada `long_term`) dels dominis de paquet
  del processador a `/sys/class/powercap` (`domains`), en les dues interfícies d'Intel quan hi són (`intel-rapl:N`, la
  de msr, i `intel-rapl-mmio:N`). El límit a curt termini no es toca mai, ni res més. Un ordinador sense powercap (una
  màquina virtual, un processador AMD) respon `POWER_LIMIT_UNSUPPORTED` i no canvia res.
- **Els marges** (`bounds`). El mínim és `FLOOR_W` (5 W; menys es pren per un error en teclejar). El màxim és el doble
  del més alt entre el valor del mateix firmware i el màxim que informa el processador, amb un topall de `HARD_MAX_W`
  (65 W). El doble, perquè el màxim informat sovint és només la potència nominal, per sota del que el processador pot
  sostenir; però un error en teclejar com 250 no ha de passar. Un valor fora respon `POWER_LIMIT_OUT_OF_RANGE`.
- **Només endollat.** Amb un límit triat i el carregador posat (`on_ac`), s'escriuen els watts triats. Amb bateria, o
  després de `osyr sys power limit default`, es tornen a escriure els valors que hi havia just abans de la pujada
  d'OSYR. Sense límit triat, o quan OSYR no va pujar res en aquesta arrencada, no s'escriu res: un firmware que abaixa
  el límit tot sol amb bateria es deixa tranquil.
- **La marca** és `/run/osyr/power-limit-state.json`: per domini, el valor llegit abans de la primera pujada d'aquesta
  arrencada (`before`) i el valor que va escriure OSYR (`wrote`). Un valor només es torna a escriure on el domini
  conserva exactament el que va escriure OSYR; si el firmware el va canviar després, OSYR no hi escriu res i treu la
  marca. Un problema (un registre que el nucli rebutja, un valor editat a mà fora dels marges) es diu una vegada per
  arrencada; les seves repeticions acaben en silenci amb èxit.

**Qui el canvia.** Qualsevol pot mirar: `osyr sys power limit` sense paraules (`show`) dona el límit actual i el del
firmware, el triat, si és endollat o no, el marge permès, la temperatura del paquet i el comptador d'escanyaments de
`thermal.py`. Canviar-lo (`limit`, amb watts sencers com `25` o `25W`, o `default`) és cosa d'un administrador: l'ordre
crida `osyr-settings-root power-limit` a través de `sudo` (la regla només ho permet al grup `wheel`;
[[security-hardening#settings-root]]), i aquest ajudant, com a root, executa `osyr sys power limit-apply --set`, que
comprova els marges, escriu `/etc/osyr/power-limit.conf` (una línia, `LIMIT_WATTS=`; `write_conf`) i l'aplica
(`apply`). Una altra persona rep `ADMIN_ONLY`. La pista de la resposta diu a l'assistent que pregunti abans a la
persona, com per a qualsevol canvi.

**Quan s'aplica.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power-limit.service}} executa
`osyr sys power limit-apply` sense valor, com a root: en arrencar (està activat al preset i també el demana
`osyr-power.service`, per a un sistema actualitzat només per codi), i després de tornar de la suspensió, perquè el
firmware hi pot tornar a posar el seu propi límit. Només pot escriure a `/run` i a sysfs, i no té xarxa. La regla
d'udev {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}} l'engega en dos casos més: quan apareix
un domini de powercap (els seus mòduls del nucli de vegades es carreguen després de l'arrencada), i quan canvia la font
d'energia. Per al segon, el petit script {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-power-limit-event}}
compara el tipus, l'estat de connexió i l'estat de la font amb els últims que va veure (guardats a
`/run/osyr/power-limit-seen/`), i engega la unitat només quan algun ha canviat, així que els esdeveniments periòdics de
la bateria no engeguen res.

:::why
La protecció contra la calor del mateix processador continua manant: continua baixant la velocitat quan és massa
calent, digui el que digui el límit. OSYR no escriu directament cap registre del processador ni canvia cap voltatge;
escriu un valor a través dels fitxers powercap del nucli, només endollat, i deixa exactament el que hi va trobar.
:::

### El teclat: les tecles Alt i Windows {#keyboard}

Alguns teclats envien les tecles Alt i Windows (Super) al revés, i les dreceres d'OSYR fan servir Super.
`osyr sys keyboard` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/keyswap.py}}) llista els teclats que veu sway
(`sway_inputs`; un teclat virtual es deixa fora) per un nom curt sense les paraules que semblen números de sèrie
(`short_name`), i diu de cadascun si les tecles estan intercanviades. `osyr sys keyboard swap-alt-win on|off [keyboard]`
en canvia un; el nom es pot ometre quan només hi ha un teclat connectat.

El paràmetre és per teclat i per persona: una línia `input "<identifier>" xkb_options altwin:swap_alt_win` al fitxer
propi de la persona `~/.config/sway/config.d/11-osyr-keyboard-swap.conf`. sway llegeix aquesta carpeta en iniciar la
sessió i torna a aplicar la línia cada vegada que es connecta aquell teclat, així que no cal que s'executi res més;
l'ordre també envia la mateixa línia a sway al moment (`swaymsg`). El teclat conserva la seva distribució i la seva
repetició. No cal root: el fitxer és de la persona. L'únic text que entra al fitxer és l'identificador que va donar
sway, i només si encaixa amb `ID_OK` (lletres, xifres i uns pocs signes): el nom d'un dispositiu el tria qui va fabricar
el dispositiu, i unes cometes o un `;` dins seu escriurien si no una ordre de sway (`KEYBOARD_ID_REFUSED`).

### Hora i fus horari {#clock}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py}} mostra la data, la zona i si el rellotge s'ajusta des d'Internet
(`show`), llista les zones per país o ciutat (`list_zones`) i fixa una zona (`set_zone`). Fixar-la necessita root, de manera que
passa per l'ajudant `osyr-settings-root` amb una regla que només permet aquesta forma sense contrasenya. La veritat de la
zona és l'enllaç `/etc/localtime` (`link_zone`). Després d'un canvi torna a posar el temporitzador dels recordatoris (`arm` a `remind.py`, [[everyday-tools#timed]]), perquè aquell temporitzador es va posar amb el rellotge de la zona anterior.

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
terminal, els shells, el so, la xarxa, el xat i tots els programes d'OSYR (OSYR Browser no n'és un: la persona el pot tancar com qualsevol navegador), i el servidor del model (se li baixen els fils
en comptes). Les llistes són `NEVER_CLOSE`, `NEVER_CLOSE_PREFIX` i `NEVER_STOP` a `slow.py`. El text llegit dels
registres i de la llista de processos es marca com a dades, no com a instruccions (`NOTE`), perquè un programa hostil podria posar-se
un nom amb una frase dirigida al model.
:::

## La prova de maquinari: `osyr-hwtest` {#hwtest}

L'autoprova no ho pot comprovar tot: si s'ha sentit un pip, si un llapis USB es munta, si la pantalla
de bloqueig funciona. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-hwtest}} és una prova guiada per a una màquina real. Fa sol tot el que pot i
només pregunta a la persona el que necessita ulls o orelles. La llista és `TESTS`: `boot`, `boot-time`, `services`, `storage`,
`memory`, `selftest` (executa les proves de `sys.py`), `model`, `vision`, `clipboard`, `bluetooth`, `network`, `web`,
`battery`, `usb`, `lock` i `dictation`; també es comprova un recordatori.

La prova `web` fa servir OSYR Browser com ho fa la persona, amb `osyr browser open`, `read` i `tabs` des del seu propi terminal,
sense necessitar cap sí del xat. El navegador només dona les seves pàgines a una persona en un terminal, de manera que
llançada des del xat o des d'una tasca programada la prova falla i ho diu (`NEEDS_GRANT`). Obre i llegeix la pàgina web
d'OSYR (o `OSYR_HWTEST_URL`), comprova que la finestra del navegador és una, a l'àrea de treball 2 (`web-window`), i
després, amb petites pàgines servides des del mateix ordinador, que les galetes sobreviuen al tancament del navegador
(`web-cookie`), que una pàgina que va a un altre lloc, torna enrere i hi torna a anar continua mostrant cada pàgina
(`web-cross-site`), i el vídeo i el so. Només tanca les pestanyes que ha obert, que reconeix per l'adreça, i deixa les de
la persona. Un navegador que ja era obert només es tanca (per a la prova de les galetes) després de preguntar, i es torna
a obrir; sense aquest sí, la prova s'omet. Un navegador que ha engegat la prova es tanca en ordre al final.

Cada prova crida `record` amb `ok`, `warn`, `fail` o `skip`. Una pregunta la fa `ask`, que torna «ningú
allà» amb `--auto` o quan no hi ha terminal, i llavors la prova s'omet, mai falla. Des de la v0.76.0 només responen una pregunta les tecles premudes després d'ella, i on
l'Intro voldria dir sí, unes tecles que no paren compten com a no. Al final el
resultat va a `~/.local/state/osyr/hwtest/` com a `last.json`, `last.txt` i una còpia amb data, i el programa ofereix
enviar-lo mitjançant `osyr-diag --no-screenshots --quick`.

| Opció | Significat |
| --- | --- |
| `--auto` | sense preguntes: les proves que necessiten una persona s'ometen |
| `--no-send` | no oferir enviar el resultat |
| `--only a,b` | només aquestes proves (`--list` les mostra) |

Una prova mostra com tracta les màquines lentes. La prova del navegador obre cada pàgina mitjançant `open_page`. L'`open` de
la persona només lliura l'adreça al navegador, de manera que `read_until` llegeix la pàgina fins que ha arribat, durant
fins a `READY_WAIT` (150 segons; la primera engegada del navegador després d'arrencar pot ser lenta). Només s'esperen les
respostes d'una pàgina que encara està de camí (`COMING`, com `PAGE_NOT_READY` o `BROWSER_NOT_OPEN`); qualsevol altre
rebuig és definitiu, igual que una adreça que no s'ha pogut donar al navegador ja en marxa (`ADDRESS_NOT_DELIVERED`).
Una pàgina només compta quan hi són les seves paraules i la seva adreça és la que s'ha obert (`there`: el mateix host i un camí que comença igual), així la pàgina que es veia abans no pot passar per ella. Una fallada de `web-open` també anota la pista de la resposta, l'únic lloc on alguns errors diuen el motiu.

Les comprovacions de mitjans del navegador (`web-video`, `web-audio`) no esperen un temps fix: la del vídeo llegeix la pàgina de prova cada 2 segons fins que el vídeo porta 1 segon (com a molt `MEDIA_WAIT` = 30 segons), i la del so demana a la persona que faci clic a «Play sound» a la pàgina (el navegador només engega el so després d'un clic de debò), espera el clic com a molt `CLICK_WAIT` = 90 segons i després el so com a molt `SOUND_WAIT` = 20 segons («AUDIO blocked» falla a l'instant; sense clic, o amb `--auto`, és `skip`), perquè un equip lent triga segons a arrencar la reproducció de mitjans del navegador. Cada detall de l'informe es guarda en una sola línia.

## L'informe de problema: `osyr-diag` {#diag}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-diag}} és un script de shell, expressament: ha de funcionar des de la consola de text encara que
l'escriptori no hagi arrencat. Recull en una carpeta temporal privada (`umask 077`) i empaqueta un `.tar.gz`.

**Què recull.** Dades del sistema i de la imatge (`system.txt`, `build-info.txt`, el registre d'actualitzacions), maquinari (`cpu.txt`,
`memory.txt`, `pci.txt`, `usb.txt`, `dmi.txt`), qui ocupa la memòria (`memory-by-program.txt`, de
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py}}: només noms de programa, mai una línia d'ordres, amb nombre, RAM i swap), energia i temperatura, gràfics, so (incloent-hi les proves del còdec i de
cancel·lació d'eco), fitxers de veu i mides, el diari de systemd i les unitats fallides, l'estat del servidor del model i una
mesura curta de velocitat, la xarxa, la versió del navegador, si és antic i el que la imatge anota de la seva compilació
(`other-browser.txt`, i el registre propi del llançador, només amb codis, [[the-box#other-browser]]), el resultat d'`osyr sys selftest` i l'últim `osyr-hwtest`. Cada ordre s'executa
mitjançant `run`, que la limita a `RUN_TIMEOUT` segons (20 per defecte) perquè res no pugui penjar la recollida.

**Memòria.** `oom.txt` diu quins programes s'han acabat perquè s'ha acabat la memòria, en aquesta arrencada i en l'anterior, per nom i mida, i el lloc que ocupen ara els programes de la sessió ([[login-and-session#memory]]).

**Què no recull mai.** No agafa les claus dels proveïdors d'IA, les contrasenyes de wifi (`/var/lib/iwd` es deixa estar), el text
dels recordatoris (només quants n'hi ha), ni `shell.log` (cada ordre que ha executat l'assistent). Els registres de la carpeta
d'estat de la persona s'envien **pel nom**: la llista `SENT_LOGS` (inclou `sway.log` i, des de la v0.73.0, `sway.log.tail`, les últimes línies d'una sessió llarga que `osyr-logcap` guarda quan `sway.log` és ple; [[login-and-session#logcap]]), i una segona llista, `NEVER_SENT_LOGS`, de registres que es queden. Entre ells hi ha `browser-host.log` (el pont de missatges del navegador) i `camera.log` (cada ús de la càmera de la caixa, amb els noms dels programes de la persona; a la v0.72.0, també `microphone.log`, el mateix per al micròfon), i els seus `.old`. Un
registre nou no s'envia fins que algú decideix que s'ha d'enviar; la prova `tests/diag_cases.py` falla si l'arbre pot
escriure un registre que no és a cap de les dues llistes. Les aplicacions de Falken ([[falken-apps]]) només es descriuen pel seu funcionament:
`osyr-diag-apps` en inicia cadascuna a part i informa de recomptes i respostes sí/no, mai d'una nota, un correu ni un títol. Els registres de l'enllaç i de les baixades del navegador tampoc no es copien: l'informe rep quantes vegades ha passat cada esdeveniment i motiu de l'enllaç en 14 dies (`apps/browser-link.txt`) i, de les baixades, línies reconstruïdes només amb camps comprovats, mai una adreça ni el nom d'un fitxer (`apps/browser-downloads.txt`).

**Què pregunta.** Amb terminal primer pregunta què ha passat; el text va a `description.txt`, el primer que veu un
lector. Després, cadascun opcional i apagat per defecte: imatges dels escriptoris, quina de les
tres últimes captures s'inclou (màxim 4 MB cadascuna i 12 MB en total), i les cinc últimes converses dels
últims set dies (`SEND_CHATS`, fins a 2 MB). Finalment **llista cada fitxer amb la seva mida i pregunta «Send this
report?»** (Enviar aquest informe?). Sense terminal no puja res, tret que un programa que la persona ha iniciat sabent que envia un informe doni `--yes`. Cadascuna d'aquestes preguntes només es respon amb el que s'escriu després: el que s'havia escrit o enganxat abans es descarta.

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
