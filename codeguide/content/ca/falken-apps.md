---
id: falken-apps
title: Les aplicacions Falken
short: Aplicacions Falken
summary: Notes, Agenda, Mail, el navegador i la resta: com una aplicació declara capacitats, com es converteixen en ordres i eines, a qui es pregunta, les vistes i el desfer.
commit: 17149501
---

## Per què existeix aquesta peça {#why}

OSYR ve amb quinze aplicacions petites: Notes, Agenda, Contacts, Mail, el navegador, Documents, Sheets, Slides,
Diagrams, Photos, Music, Videos, News, Weather i Maps. S'anomenen **aplicacions Falken**. Falken és un projecte
obert separat (un «agent-native application profile», un perfil d'aplicació pensat per a agents); OSYR en porta una còpia. La còpia és a
{{dir:board/osyr/rootfs-overlay/usr/lib/falken/}}, i {{file:board/osyr/rootfs-overlay/usr/lib/falken/VERSION}} registra de quin commit del repositori de Falken
ve.

El problema que Falken resol: una aplicació escrita per a una persona té botons i diàlegs, i un assistent no pot fer servir
això de manera segura. Una aplicació Falken **no té pantalla ni fa preguntes**. Només diu què pot fer (les seves
**capacitats**: «afegir una nota», «moure una cita», «enviar un correu») i quant de risc té cadascuna. El sistema operatiu,
que Falken anomena l'**amfitrió** (*host*), fa tot el que hi ha al voltant:

- decideix si la persona ha de dir que sí primer;
- comprova després que la cosa hagi passat de debò;
- escriu una línia en un registre;
- mostra els resultats en una finestra;
- desfà l'últim canvi quan se li demana.

Així quinze aplicacions es comporten de la mateixa manera, i cap no es pot oblidar de preguntar. El model rep ordres curtes i regulars,
i la seguretat viu en codi que no es pot saltar.

## Les parts {#parts}

| Part | On | Feina |
| --- | --- | --- |
| l'ajudant per escriure una aplicació | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} | un servidor MCP en poques línies: declarar capacitats amb `@app.capability(...)` |
| l'amfitrió | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py}} | arrenca aplicacions, pregunta, comprova, registra, desfà, obre vistes |
| la finestra de vista | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}} | dibuixa un resultat en una finestra de terminal |
| la línia d'ordres d'OSYR per a elles | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} | converteix capacitats en `osyr notes add ...` |
| les aplicacions | {{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/}} | un manifest `<nom>.json` i una carpeta cadascuna |
| el dibuix propi de l'ofimàtica | `falken/draw.py`, `pdf.py`, `ttf.py`, `picture.py` | gràfics, diapositives i PDF fets només amb la biblioteca estàndard |

Tot a la biblioteca de Falken fa servir només la biblioteca estàndard de Python, de manera que càpiga a la imatge.

## Una aplicació és un servidor MCP {#mcp}

**MCP** (Model Context Protocol) és una manera estàndard que un programa ofereixi «eines» a un assistent. Una aplicació
Falken és un servidor [[glossary#mcp|MCP]] per la seva entrada i sortida estàndard: un missatge JSON per línia.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/mcp.py}} és el mínim, escrit a mà perquè [[glossary#buildroot|Buildroot]] no té cap biblioteca MCP. Conté
el `Client` que l'amfitrió fa servir per arrencar una aplicació com a procés fill i parlar-hi, amb un límit de temps
(`timeout`, 30 s) per a cada resposta.

Una aplicació s'instal·la amb un **manifest**, per exemple {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes.json}}:
un `name`, una `description` (és el que l'assistent llegeix per decidir *quan* fer servir l'aplicació) i un `command`.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#load_manifests}} llegeix els fitxers `.json` de tres llocs, per ordre: la
carpeta `apps` al costat de la biblioteca (a OSYR és `/usr/lib/falken/apps`), `/usr/lib/falken/apps`, i el
`~/.local/share/falken/apps` de la persona; guanya el primer amb un nom donat, de manera que un fitxer d'una persona no pugui mai substituir una
aplicació del sistema.

### Declarar una capacitat {#capabilities}

A {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} una capacitat és una funció Python amb un decorador. El decorador pren:

- `risk`: un de `read`, `create`, `modify`, `delete`, `send`, `spend`, `grant` (donar un permís, aprovar), `stop` (aturar, reiniciar, restablir) (`RISKS` a `falken/__init__.py`);
- `params` i `required`: els arguments, com un esquema JSON;
- `postcondition`: com comprovar després que ha funcionat;
- `preview`: una funció que diu què *faria*, sense fer-ho;
- `undo`, `view`, `confirm`, `listed`, `network`, `secrets` i alguns més.

Això esdevé les pistes estàndard de l'eina MCP (`readOnlyHint`, `destructiveHint`; la taula `ANNOTATIONS`) i els camps propis de Falken
a `_meta` (claus com `falken/risk`, anomenades `META_RISK`... a `falken/__init__.py`). L'aplicació
mai no pregunta res a la persona i mai no escriu el registre: el fitxer ho diu a la capçalera. Quan l'amfitrió passa
`falken/dry_run`, l'aplicació només respon amb la seva vista prèvia.

Mirar {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes/notes_app.py}} mostra el patró: `list` i `find` són `read`; afegir una
nota és `create`; canviar-ne una part és `modify`; moure una nota a la paperera és `delete`. No es destrueix res: cada canvi
guarda la versió anterior a `~/Notes/.versions`, i esborrar mou la nota a `~/Notes/.trash`. Les notes
mateixes són fitxers Markdown normals a `~/Notes`, que qualsevol altre programa pot llegir; les altres aplicacions guarden les seves
dades de la mateixa manera, en formats normals (un calendari `.ics`, una llibreta d'adreces `.vcf`, `.odt`, `.ods`, `.odp`, `.drawio`,
Maildir).

## El que fa l'amfitrió per a cada crida {#host}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#call}} i el `_call` de dins fan això, per ordre:

1. **Arrencar** l'aplicació i llegir les seves capacitats.
2. **Mirar el risc.** Només `read`, `create` i `modify` s'executen sense preguntar (`UNASKED_RISKS`). Es pregunta primer a l'usuari amb qualsevol altre (`delete`, `send`, `spend`, `grant`, `stop`, una capacitat que no declara cap risc, `unknown`, o un risc que aquest amfitrió no coneix), i quan la capacitat porta `falken/confirm`. Encara no s'executa res. L'amfitrió
   demana a l'aplicació la seva **vista prèvia**, fa un **testimoni** aleatori d'un sol ús, en desa *només un hash*
   (`_key`) a `pending.json` a la carpeta d'estat, i respon `CONFIRM_REQUIRED` amb el testimoni. El testimoni és vàlid
   durant `TOKEN_TTL` (300 s).
3. La crida es **repeteix amb `--confirm TESTIMONI`**. El testimoni ha de ser el mateix, no caducat i per als mateixos
   arguments, o la resposta és `CONFIRM_INVALID`. L'assistent només pot passar el testimoni després del sí de la persona
   (com pregunta el xat és a [[assistant]]).
4. **Executar-la.**
5. **Comprovar-la**: si la capacitat té una `postcondition`, l'amfitrió crida una capacitat de *lectura* i compara
   (`verify`, `matches`); només una capacitat `read` pot fer la comprovació. Si la comprovació falla, la resposta passa a ser
   `NOT_VERIFIED`. Si la comprovació ni tan sols s'ha pogut executar, l'
   acció s'informa com a feta però «not confirmed» (no confirmada), i la pista diu que *no es repeteixi* (un correu que probablement s'ha enviat
   no s'ha d'enviar mai dues vegades).
6. **Registrar-la**, al registre d'auditoria de la persona `~/.local/share/falken/audit.jsonl` (`audit`). Els arguments secrets se substitueixen per
   `[secret]`, i el text lliure de la capacitat (el paràmetre marcat `contentMediaType`) només conserva els seus primers 60
   caràcters i la seva longitud (`redact`, `LOG_TEXT`). Una petició que espera un sí, i un testimoni que es rebutja, es
   registren també.
7. **Mostrar** una vista si la resposta en té una (secció següent).

Val la pena conèixer dos casos especials. Una capacitat marcada `risk_by_preview` (el «prémer un botó» del navegador) té el
risc que informa la seva vista prèvia (el que informa el navegador és a [[falken-apps#browser-asks]]); la
vista prèvia es demana primer a cada crida que no porti testimoni, i pot pujar el risc però mai baixar-lo. I cada crida
que arriba al navegador mitjançant el `call` de l'amfitrió (també una que una altra aplicació fa dins de la seva pròpia crida, com fa News
per obrir una notícia) afegeix un byte a un fitxer de la sessió (`note_browser_reached`). El xat compara la seva mida abans i
després d'una crida, de manera que sap quan un resultat pot portar el text d'una pàgina web.

Hi ha una entrada més, per a programes d'OSYR i mai per a l'assistent: `request_meta` de `_call` (l'argument `meta` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}). Una altra ordre d'OSYR del mateix procés pot afegir claus al `_meta` de la crida real; viatgen per l'entrada estàndard de l'aplicació, no s'escriuen al registre d'auditoria, i l'aplicació les llegeix com a `app.meta`. El mode toc ho fa servir perquè Mail afegeixi capçaleres `X-OSYR-Ring` a una invitació de trucada ([[calls#ring-mode]]): l'aplicació Mail les accepta només des de `_meta`, només amb la forma estricta i només per a un correu amb un destinatari.

:::why
El testimoni es desa en hash perquè `pending.json` és a la carpeta de la persona, que un programa de l'assistent pot
arribar a llegir. El que hi ha al disc no serveix per repetir una crida; el testimoni real només viatja a qui pregunta a la persona.
:::

## Vistes: el que mira la persona {#views}

Una capacitat de lectura pot respondre amb una **vista**: un document o una llista pensats per als ulls de la persona. L'aplicació
no dibuixa res. L'amfitrió escriu un petit fitxer de petició a la carpeta de la sessió
(`view-<app>.json`: quina capacitat i quins arguments), obre una finestra amb
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#open_view}}, i la finestra ({{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}}) torna a cridar aquella
capacitat cada 0,3 segons (`POLL`), de manera que sempre mostra la feina tal com és ara. La finestra és el terminal d'OSYR,
`foot`, que executa `falken.view`; dibuixa només amb el negreta, tènue, cursiva i invers del propi terminal, i mostra imatges
com a sixel (un format d'imatge per a terminals) quan pot. Una vista que és oberta té un bloqueig (`view_alive`), de manera que cap número de procés
vell pugui ser erroni. L'assistent només rep el `data` curt de la resposta, no la vista.

Nou a la v0.72.0: els `data` de la crida diuen també on és la finestra de la vista. Després d'obrir-se una vista, l'amfitrió crida {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#view_place}}, que pregunta a `desks.where_view` d'OSYR ([[the-box#desktops]]) i afegeix `desktop`, `screen` i `desktop_shown` ([[glossary#place]]); sense sway o sense OSYR no afegeix res.

`osyr <app> hide` tanca la finestra. Una finestra que es bloqueja deixa el seu traceback a `~/.local/state/falken/views.err`
(`error_file`); passats 64 KB (`ERR_MAX`) el fitxer es mou a part a `views.err.old` i se'n comença un de nou.

## Desfer {#undo}

Cada resposta reeixida pot portar un `undo`: la crida que desfà l'acció. L'amfitrió el conserva a l'entrada del registre.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#undo}} troba l'última acció que ha anat bé, té un `undo`, i no s'ha
desfet ja (`last_undoable`), i executa aquella crida **per la mateixa porta que qualsevol crida**: si el desfer és en si mateix un
esborrat, es pregunta a la persona. Tornar-ho a demanar desfà l'anterior. Quan la crida ve del xat, `OSYR_CHAT_SESSION`
manté les converses separades: «desfes això» en un xat mai no desfà el canvi d'un altre xat. Des d'un terminal no hi ha cap
sessió, i el desfer agafa l'últim canvi.

## De les capacitats a les ordres `osyr` {#commands}

L'assistent i la persona fan servir les aplicacions com a ordres `osyr` normals: `osyr notes add ...`, `osyr agenda list`.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} ho fa. Les ordres **no** són a l'analitzador d'[[osyr-cli]]; el
distribuïdor de `cli.py` veu que la primera paraula és una aplicació instal·lada (`names()`) i crida
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}.

Res a `falkencli.py` coneix cap aplicació. A partir de l'esquema de cada capacitat construeix:

- la **línia d'ús** (`usage`): els arguments obligatoris per ordre, els opcionals com a `--nom valor`;
- el text que llegeix el model (`command_lines`), amb les `instructions` pròpies de l'aplicació;
- dues ordres que cada aplicació rep de l'amfitrió: `undo` i (si té una vista) `hide`.

Un text lliure (el paràmetre l'esquema del qual té `contentMediaType`) va l'últim, entre cometes, o a part a `--text` per a text llarg
amb cometes o línies. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#parse}} llegeix el que escriu un model petit de manera imprecisa: una
frase entre cometes és un sol argument, les paraules sense cometes s'uneixen en una, un número va on es vol un número, una llista
s'accepta com a JSON o com a una paraula. Quan les paraules es poden llegir de **dues** maneres, ho rebutja i diu com escriure-les
(`readings`); mai no endevina.

Tres ordres són només per a la persona: `osyr mail account` (demana una contrasenya sense eco, i ho rebutja amb
`USER_ONLY` quan no hi ha terminal o es fa servir `--json`) i les `history_clear` i `history_pause` del navegador
(`PERSON_ONLY`). L'assistent no ha de demanar mai la contrasenya del correu al xat.

`osyr mail account` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/mail/mail_account.py}}) fa les preguntes en la llengua de la persona, en les set (`T`); la lletra del sí és la local (`s`, `o`, `j`, `y`) i `y` sempre val. Els missatges d'error del servidor de correu mateix segueixen en anglès. A Documents, `documents.new` a partir d'una nota comença el document amb la línia de títol de la nota si en té (`'# '`) i enumera les parts numerades a la resposta (`part_numbers`, fins a 40 parts), perquè un canvi posterior anomeni la part correcta. Quan una part reescrita d'un document o d'una nota conserva com a molt una quarta part de les paraules de l'antiga (`lost_words`), la resposta afegeix una sola indicació per desfer-ho. El consell de Fulls per sumar només algunes files (no hi ha `SUMIF`): una columna d'`IF(...)` i un `SUM` d'aquesta.

S'han aclarit respostes petites: en llistar el correu es diu «, none unread» quan no hi ha res sense llegir; el desfer de Fulls anomena les cel·les amb error del full restaurat (fins a 10, després «and N more»); i Agenda llegeix un mes sol («desembre», «desembre de 2026») com el final d'una repetició a l'últim dia d'aquell mes (`month_end`).

`find_event` d'Agenda (`agenda_app.py`) només actua sobre una cita quan **totes** les paraules de la petició són al seu títol; les paraules de dia i hora («el sopar amb l'Ana divendres») no són paraules del títol, i un dia dit així es llegeix com el dia. Quan només coincideixen algunes paraules no es canvia ni s'esborra res: la resposta és `NOT_FOUND` amb les cites més properes a `next`. `find` de Correu s'atura després dels `MAX_FIND_SCAN` (3000) correus més nous d'una carpeta i ho diu, anomenant les carpetes, sense suggerir «una altra data»; la llista de correu diu quants correus de tota la carpeta estan sense llegir quan això difereix dels llistats (així «, none unread» ja no pot amagar un correu antic sense llegir).

Com aquestes capacitats esdevenen les eines de l'assistent en un torn de xat és a [[assistant]]; què fa el sí/no de la finestra és
allà també. Aquest capítol s'atura a la resposta de l'amfitrió.

## El navegador {#browser}

El navegador ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) és l'aplicació més delicada. El motor és `cog`
(WPE WebKit), arrencat sense automatització perquè no es digui als llocs que és dirigit. Cada pestanya és una finestra a l'àrea de treball 2. L'
assistent llegeix i actua mitjançant una **extensió web** que s'executa dins de cada pàgina, el paquet
{{dir:package/falken-browser-ext/}} (codi C; `policy.c` es prova a part amb `test_policy.c`). Les regles del codi:

- El procés de la pàgina es connecta a un sòcol de la carpeta de la sessió, i l'enllaç
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}}) coneix cada pàgina per la paraula del propi kernel per al seu procés
  (`SO_PEERCRED`), lligada a la seva pestanya, de manera que una pàgina només pugui parlar per si mateixa.
- L'extensió **rebutja** els camps de contrasenya, de codi d'un sol ús i de targeta (`falken_sensitive`, `falken_card` a
  `policy.h`): mai no en retorna els valors, i omplir-los es rebutja. La persona els escriu a la finestra, o la
  caixa de contrasenyes els omple ([[everyday-tools]]) després de la clau de la persona, a l'origen exacte, només al marc principal.
- Quan el gestor no troba cap contrasenya per al lloc exacte de la pàgina, `browser.autofill` (`autofill` a `browser_app.py`) contesta `NO_ENTRY_FOR_SITE`. Si el gestor diu que hi ha entrades desades per a altres adreces (`near_count`), la pista per a l'assistent només afegeix **quantes** i que la persona les pot veure amb `osyr passwords list` en un terminal; els noms dels llocs no es donen a l'assistent.
- Obrir una adreça fa servir la vista prèvia de la capacitat (`falken/address`), de manera que el sistema pugui preguntar per una adreça que la
  persona no ha escrit abans que res no surti.
- Escriure en un camp compta com a `send` (l'script de la pàgina el llegeix a l'instant), tret que siguin paraules que la persona ha escrit en
  aquesta conversa.
- Una baixada va a `~/Downloads` amb regles a `browser_download.py`: només http(s), un límit de mida, un nom nou, mai un
  fitxer executable.
- cog porta pedaços (`package/falken-browser-ext/cog/`, aplicats en ordre des de `external.mk`): `0001` deixa que el
  procés de la pàgina, dins del sandbox, llegeixi la carpeta de l'enllaç; `0002` i `0003` donen a la finestra el títol i
  l'adreça i fan que els elements emergents d'una pàgina siguin vistes pròpies; `0005` escriu el fitxer petit que llegeix la barra de pestanyes i afegeix les tecles de pestanya ([[falken-apps#tabbar]]); `0006` afegeix Ctrl+T, el menú d'adreces per a una pestanya nova; `0007` marca una pestanya que guarda un sí a un certificat, perquè no s'adormi; `0008` a `0010` són el bàsic ([[falken-apps#basics]]); `0004` afegeix
  `--client-certificate-helper`. Quan un lloc demana un certificat de client TLS, WebKit emet `authenticate` al procés
  propi de cog (el procés de la pàgina no hi intervé); el pedaç, mitjançant un ganxo d'emissió que cobreix totes les
  vistes i els elements emergents, pregunta a l'ajudant que li dona el navegador (el de la caixa de contrasenyes,
  [[everyday-tools]]), una petició cada vegada, i lliura a WebKit el certificat que respon, o cap (el handshake continua
  sense). Un sí es guarda per a aquell servidor i port mentre la caixa continua desbloquejada; un no o qualsevol altra
  cosa, deu minuts; com a màxim cinc finestres per pestanya, sigui quin sigui el servidor o el port. Un cog sense el
  pedaç cancel·la aquesta càrrega.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) és la tecla Súper+O: un menú petit on la persona escriu una adreça
o paraules, i després executa `osyr browser open`, el mateix punt d'entrada que l'assistent (quin navegador obre: [[falken-apps#routing]]). Quan s'ha engegat des d'una finestra del navegador Falken, posa `OSYR_BROWSER_KEEP=cog`, i la barra de pestanyes fa el mateix ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-tabbar}}): el que s'hi escriu es queda allà. Amb la seva única opció, `--new-tab` (Súper+T, Ctrl+T en una finestra del navegador, el "+" de la barra de pestanyes), el menú surt buit, sense res de cap finestra, i el que s'escriu s'obre en una pestanya nova (`osyr browser open --new-tab`).

### Una crida, un límit de temps {#call-time}

L'amfitrió dona a una aplicació 30 segons per respondre una petició, i una sola crida al navegador pot haver d'esperar diverses vegades: l'enllaç, una finestra, una pàgina, el seu lector. Per això les esperes que només miren es tallen 25 segons després de començar la crida (`CALL_WAIT`). Abans d'una cosa que canvia una pàgina o el navegador, `room` a {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} comprova que la seva espera sencera encara acaba abans dels 28 segons (`HARD_WAIT`). Si no, no es fa res, i la resposta és la que aquella acció ja dona quan falla sense efecte, com ara `PAGE_NOT_ANSWERING` o `BROWSER_NOT_OPEN`.

`PAGE_NOT_READY` vol dir una altra cosa: l'acció s'ha fet i la seva pàgina encara està arribant, així que el pas següent és `browser.read`. `open`, `follow`, enrere, endavant i tornar a carregar també responen això quan el lector de pàgines del navegador Falken no ha contestat a temps, tret que el motor hagi acabat (`BROWSER_NOT_OPEN`). I quan la falta de temps ha retallat l'espera d'una pàgina, una pàgina que no ha canviat no es dona mai com la nova.

### A quin navegador va una obertura {#routing}

*Nou a la v0.76.0.* Un cop instal·lat, el Firefox és «el navegador» ([[the-box#other-browser-main]]), i
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} encamina cada obertura. Sense Firefox,
amb `OSYR_BROWSER_KEEP=cog`, o quan el Firefox no es pot fer servir, ho fa el navegador Falken com abans.

| Qui obre, i què | On va |
| --- | --- |
| qualsevol, sense adreça o només amb el nom de l'altre navegador | es mostra el Firefox, engegant-lo si cal ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| la persona (Súper+O, un enllaç d'un terminal, `osyr browser open`, el botó d'una vista), una adreça | el `--open` del llançador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}), en tots dos estats de l'ajust de més avall |
| l'assistent, una adreça, l'ajust encès | el Firefox, a través de les eines; si és tancat, primer s'engega sense adreça ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), i mai no s'escriu damunt d'una pestanya restaurada |
| l'assistent, una adreça, l'ajust apagat | el navegador Falken: el Firefox no accepta cap adreça de l'assistent |

Una ordre compta com de l'assistent quan hi ha posades les variables d'entorn del xat, tret que vingui del botó d'una vista.
Si l'obertura de la persona arriba a un Firefox en marxa a qui no es pot donar l'adreça, el resultat ho diu
(`delivered: false`).

**Quedar-se on és la persona.** Quan la persona ha parlat o escrit des d'una altra finestra ([[voice-anywhere#away]]), el xat
posa `FALKEN_STAY=1` a l'entorn de l'aplicació. `quiet()` a
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} fa llavors que `open`, `tabs` i
`follow --new-tab` posin una pestanya nova o canviada a l'àrea de treball 2 sense moure la persona (`switch=False`), i el
resultat ho diu (`STAY_HINT`). Una crida amb `screen` cert (la persona ha demanat veure-ho) la mou com abans. Per a Firefox
OSYR no pot saber si Firefox ha mogut la pantalla ell mateix, i la pista diu que no s'afirmi que la persona s'ha quedat. Un canvi de
pestanya de Firefox que Firefox no ha fet falla amb `FIREFOX_NO_SWITCH` en lloc de dir fet.

**On és la finestra del navegador** (v0.72.0). `browser open` i `browser tabs` afegeixen a les dades del seu resultat el lloc de la finestra a la vista: `desktop`, `screen` i `desktop_shown`, llegits de sway per {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (mitjançant `desks.where_pid`, [[the-box#desktops]]; de diverses finestres d'un procés, la mirada en darrer lloc). Una pestanya nova de cog la posa a l'escriptori 2 una regla de sway, de manera que després d'un open o d'un canvi es torna a llegir la finestra fins a `PLACE_SETTLE` (1 s) fins que hi és, i el lloc que es diu és en el qual es queda. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#with_place}} ho fa per als resultats de `tabs`. Sense sway, sense finestra encara, o amb una pestanya darrere de la que és a la vista, els camps s'ometen. El motiu és una conversa real del 22 des 2026 que va preguntar sis vegades «on és el navegador?» i no va rebre ni una paraula sobre escriptoris.

**On és la persona.** La finestra no té barra pròpia: la plataforma Wayland de cog manté el títol «Cog» per sempre, així que
un segon pedaç de cog ({{file:package/falken-browser-ext/cog/0002-window-title-and-address.patch}}, aplicat des de
`external.mk` com el primer) posa el títol de cada finestra `falken-browser.*` a partir de la vista mateixa:
`<lloc> | <títol de la pàgina>`. El lloc és el servidor de l'adreça del propi motor, sempre primer (si és llarg, es talla
per l'esquerra, de manera que se'n conserva el final), amb «(not secure)» al darrere si és http senzill; el títol de la
pàgina es normalitza i es redueix a lletres, xifres i puntuació simple, i després es talla a 60 caràcters, de manera que
una pàgina no pugui imitar el lloc ni el separador. Una vista sense adreça web diu «(no site)». La barra de pestanyes pròpia del navegador ([[falken-apps#tabbar]]) mostra aquest títol per a cada pestanya, i
sway dibuixa la barra de títol; només una pàgina en pantalla completa del DOM les amaga. Enrere, endavant i recarrega són les
tecles de cog mateix (Alt+Esquerra, Alt+Dreta, F5). El pedaç afegeix Ctrl+L, que inicia `osyr-web-prompt` amb l'id de la
finestra i l'adreça del motor a l'entorn: l'etiqueta del prompt és el lloc («(not secure)» després de http), l'adreça
sencera és el primer element del menú a l'entrada estàndard (mai en una línia d'ordres), i el que s'escriu s'obre a la
pestanya d'aquella finestra. El codi del títol es compila a part a `tests/browser_cases.py`
(`tests/data/cog_title_test.c`).

**Finestres que obre una pàgina.** cog carregava cada finestra nova que demanava una pàgina a la vista de la pàgina
mateixa, cosa que trenca els elements emergents d'inici de sessió: l'última pàgina de Google publica la resposta a
`window.opener`, i no n'hi havia. Un tercer pedaç
({{file:package/falken-browser-ext/cog/0003-page-opened-windows-as-related-views.patch}}) respon al senyal `create` de
WebKit a la plataforma Wayland de cog: una finestra oberta per l'script d'una pàgina passa a ser una vista pròpia, feta
amb `related-view` (la sessió, la configuració, els filtres de contingut i les polítiques de qui l'obre), mostrada a
sobre dins la mateixa finestra, perquè un element emergent ha de viure al procés de qui l'obre i cada pestanya és un cog
amb una finestra. Cada vista té el seu propi exportable; els fotogrames d'una vista que no es mostra es retornen a l'acte,
i un exportable només s'allibera quan WebKit i el compositor n'han acabat tots dos. `window.close()`, Ctrl+W o tancar la
finestra torna a mostrar qui l'ha obert. Cap finestra s'obre sense un clic o una tecla de la persona, com a màxim 3 per
pestanya, un element emergent denega tots els permisos, i un enllaç `target=_blank` continua carregant-se al mateix lloc
(un formulari `target=_blank` obre un element emergent, així que el seu POST arriba). Una vista nova resta amagada fins
que està a punt per mostrar-se; la que no ho és en 5 segons es tanca. S'avisa les vistes quan s'amaguen, de manera que
`document.visibilityState` és cert i el `hello` del lector diu `shown`: `browser_app.pages()` posa primer la pàgina que
mostra el motor, i l'assistent actua sobre l'element emergent mentre hi és. El títol, les tecles, enrere, endavant i
recarrega segueixen la vista que es mostra; una adreça oberta pel control remot de cog tanca primer els elements
emergents. Una vista que passa a mostrar-se rep un buffer llis fins que pinta; una pestanya la pàgina pròpia de la qual
es tanca tanca els seus elements emergents i acaba. `tests/browser_cases.py` llegeix el pedaç; la comprovació de vm
`browser-popup` executa un element emergent que parla amb qui l'ha obert.

### Seleccionar, el porta-retalls, enviar fitxers {#basics}

Tres pedaços fan que cog faci el que fa qualsevol navegador.
`0008` ({{file:package/falken-browser-ext/cog/0008-pointer-buttons-and-modifiers.patch}}) posa els botons premuts i els modificadors del teclat a cada esdeveniment del punter (l'original
comparava el botó amb números equivocats, així que arrossegar mai no seleccionava text) i pren la posició del punter
del seu esdeveniment d'entrada. `0009` ({{file:package/falken-browser-ext/cog/0009-desktop-clipboard.patch}}) uneix la pàgina al porta-retalls de l'escriptori (el `wl_data_device` de
Wayland): el porta-retalls propi de WebKit és una taula dins del procés de cog, que es manté buida. Amb el Ctrl+V de
la persona, cog llegeix el porta-retalls de l'escriptori i l'envia a l'extensió web com a missatge d'usuari;
l'extensió (`on_user_message` a `extension.c`) dona a l'element amb el focus un esdeveniment `paste` amb el text, o
una imatge PNG com a fitxer. Una pàgina només pot **escriure** al porta-retalls com a resultat d'un clic, Intro, Espai o tecla de copiar de la persona a la
pestanya a la vista, i només la primera escriptura que arriba a cog dins dels 10 segons d'aquest gest surt (abans del 21 de
desembre de 2026 cog esperava un segon, i el botó «copia» d'una pàgina ocupada deia «copiat» sense que res sortís). La còpia és només
text, de com a màxim 100.000 caràcters, i mostra un avís d'escriptori «Copied from <lloc>» sense res del contingut. El
`browser press` de l'assistent no compta mai com a gest de la persona. Un script de la pàgina, tot sol, mai no el llegeix. WPE
WebKit executa Ctrl+C i Ctrl+A només als camps, així que després d'aquestes tecles l'extensió diu si cog ha
d'executar el Copia o Selecciona-ho tot del motor mateix. `0010` ({{file:package/falken-browser-ext/cog/0010-file-chooser.patch}}) respon al botó de fitxer d'una pàgina amb
`osyr-file-pick` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-file-pick}}), un menú amb l'aspecte de la persona. Llista la carpeta personal i els discos USB, mai noms
ocults ni els llocs que anomena `zones.hidden()`, i mostra el camí complet de cada fitxer abans d'enviar-lo. Imprimeix
els camins triats, i cog dona a la pàgina només fitxers normals. El registre del motor diu el que ha passat amb
paraules fixes, mai contingut ni noms. El món aïllat de l'extensió és a cada marc, així que el que s'enganxa va al
marc que té el focus, sigui del lloc que sigui; una tecla mantinguda enganxa una vegada. Una casella marcada, una
opció triada o un fitxer donat marquen la pestanya com a "typed", de manera que no s'adorm ([[falken-apps#tabbar]]).

### Què pregunta el navegador {#browser-asks}

El navegador decideix el risc d'una pulsació o d'un enllaç a partir del que l'element de la pàgina diu d'ell mateix ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}).

- **Només les paraules del mateix element**: el seu text, `aria-label`, `aria-labelledby`, `title` i l'`alt` d'una imatge que contingui (`own` a `reader.js`), mai el títol de la pàgina. `words_risk` les compara amb llistes de paraules en els set idiomes d'OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), sense tenir en compte majúscules, accents, caràcters invisibles ni lletres d'aspecte semblant. `judged_words` afegeix a la pregunta les paraules que han decidit quan no són les que es veuen.
- **Botons i enllaços són diferents.** En un botó una paraula compta sigui on sigui. Un enllaç gairebé sempre és navegació, així que allà només compta com l'acció de l'etiqueta (al començament, o al començament d'una part; en alemany també al final). Algunes etiquetes senceres són innòcues, com «continue reading» (continuar llegint) o l'«accept all» d'un avís de galetes (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Formularis.** Un camp de targeta o una adreça de pagament és `spend`. Qualsevol altre formulari que envia és `send`, tret d'un `get` al mateix lloc sense cap camp sensible, que es jutja per les paraules del seu botó. Un botó sense cap d'aquestes paraules és `modify`.
- **Els enllaços també per l'adreça.** `path_risk` busca paraules com delete, logout, confirm o subscribe al camí, en una ruta després de `#` i en valors com `action=` (`PATH_WORDS`). Llavors `follow` pregunta, mostrant l'adreça.
- **Al Firefox es pregunta més**, perquè allà els comptes de la persona tenen la sessió iniciada ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#on_firefox}}): cada pulsació, cada casella o opció d'un formulari, i cada canvi o tancament de pestanya ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}).
- **Els números de pestanya** són els de l'última llista que s'ha mostrat a l'assistent: si les pestanyes han canviat, `switch` i `close` responen `TABS_CHANGED` i no es fa res.

Les llistes de paraules són paraules, no comprensió: un botó amb un altre nom és un botó simple. El que el xat pregunta sobre adreces web després de llegir una pàgina al Firefox és a [[assistant#after-firefox]].

## L'altre navegador, Firefox {#firefox}

L'assistent també pot treballar a l'altre navegador (el Firefox de Mozilla, [[the-box#other-browser]]), però només quan la persona ho activa. L'ajust és `browser.engine.firefox`, apagat per defecte, desat a `~/.local/share/falken/browser/engine.conf` (una carpeta que ni la caixa ni les eines de fitxers veuen). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#firefox_on}} el dona per activat només quan aquest fitxer és un fitxer normal de la mateixa persona que ningú més pot escriure, de no més de 4.096 bytes, i l'última línia sobre l'ajust diu `on`. La persona el canvia amb `osyr browser engine firefox on` o `off`; `osyr browser engine` tot sol mostra l'estat. Aquesta ordre és només seva: `falkencli.py` respon `USER_ONLY` quan arriba amb `--json` o sense terminal, i `osyr-chat` refusa qualsevol paraula de més després de `browser engine` ([[assistant]]), perquè una pàgina podria convèncer l'assistent d'ampliar el seu propi abast. Amb l'ajust apagat les eines de l'assistent no toquen el Firefox i funcionen com abans; l'única cosa que queda és que una adreça que obre la persona arriba a un Firefox en marxa ([[falken-apps#person-open]]).

- **L'extensió** és a {{dir:package/falken-browser-ext/firefox/src/}}: id `falken-browser@osyr.org`, sense finestres privades, un script de fons que manté obert un port natiu i un port per pàgina. A cada pàgina amb adreça http(s) (només el marc principal) s'executen `policy.js` (un port de `policy.c`, de manera que es refusen els mateixos camps de contrasenya, codi i targeta), `reader.js` (el mateix fitxer que fa servir l'extensió de cog) i `content.js`. `rules.js` guarda les comprovacions com a funcions simples perquè les proves les puguin executar. `firefox/pack.py` les empaqueta en un sol fitxer, `/usr/share/osyr/firefox/falken-browser.xpi`, que instal·la la política de l'altre navegador ([[the-box#other-browser]]). Una pàgina que Firefox guarda per a «enrere» deixa anar el seu port (`pagehide`) i es torna a enllaçar quan es mostra (`pageshow`), de manera que una pestanya mai no té un segon document mut. El `create` del fons posa la pestanya nova al davant i respon si Firefox diu que és al davant; si no ho és, `browser open` ho diu (`FX_BEHIND`). L'obertura llegeix la pestanya nova pel seu id; la lectura següent diu que mostra la pestanya a la vista (`FX_READ_NOT_NEW`), i els elements numerats continuen lligats al document llegit per últim cop (`NO_SUCH_ITEM`, «llegeix de nou»). Com que aquesta finestra de benvinguda és apagada, una pestanya nova sol passar al davant; els avisos de «es queda darrere» són el recurs per a qualsevol altra finestra pròpia del navegador.
- **L'amfitrió natiu**, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}}, l'arrenca el mateix Firefox mitjançant el manifest {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, que només permet aquesta extensió. No escolta enlloc: es connecta cap enfora amb l'enllaç i retransmet un missatge JSON en cada sentit. Tot el que envia l'extensió es tracta com a no fiable: només passa una forma coneguda, una resposta a una petició que encara espera o una llista de documents, i les adreces han de ser http(s).
- **L'enllaç** rep un tercer sòcol, `engine.sock`, a la mateixa carpeta privada que els altres. `host_peer` accepta un procés només si té l'id d'usuari de la persona, és el Python del sistema executant exactament el fitxer de l'amfitrió amb el manifest i l'id de l'extensió com a arguments, i el seu pare és el Firefox de la persona: un programa a `/home/.osyr/firefox` que només posseeix el compte de l'instal·lador, arrencat amb exactament els arguments que dona el llançador. El fitxer `firefox` de Mozilla és un petit stub que es converteix en `firefox-bin` en el mateix procés, així que `firefox_launched_as` accepta el programa tal qual, o l'stub al costat del seu `firefox-bin`. Una pàgina de Firefox es coneix com `fx.<pestanya>.<document>`, la seva pestanya com `f<número>`, i l'enllaç emmascara el que ha omplert la caixa forta igual que amb cog. Mentre l'ajust és apagat, el mateix amfitrió s'accepta només per obrir adreces ([[falken-apps#person-open]]).
- **Quin navegador.** L'enllaç segueix els esdeveniments de finestra de sway (`Link.focus_event`) per saber quina finestra de navegador va mirar la persona per última vegada. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#in_use}} tria el navegador un cop per crida a una eina: Firefox quan va ser l'últim que es va mirar, cog quan ho va ser cog i té una pestanya, i si no el que tingui una pestanya: primer cog, o primer el Firefox un cop és «el navegador» (v0.76.0). Una crida marcada amb `OSYR_BROWSER_KEEP=cog` sempre rep cog. La regla que mana és a {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: només dues coses signifiquen cog, l'ajust apagat, o cap amfitrió connectat mentre Firefox no era l'últim mirat. Tota la resta (una resposta lenta, ocupada o il·legible, o Firefox mirat en últim lloc sense amfitrió) falla amb un codi com `PAGE_NOT_ANSWERING`, i l'eina **mai passa a cog**. Firefox al davant sense pàgina d'una finestra normal dona `OTHER_BROWSER_NO_PAGE`. La primera crida a una eina arrenca l'enllaç i l'espera fins a 30 segons (`LINK_WAIT`), retallats al que li quedi a aquella crida ([[falken-apps#call-time]]), però deixa d'esperar tan bon punt respon; si l'enllaç encara s'està iniciant quan s'acaba el temps, la resposta és `PAGE_NOT_ANSWERING`, no «l'enllaç no ha arrencat».
- **Noms.** `browser open` amb només el nom d'un navegador no és una cerca web: `browser_name_only` respon `OTHER_BROWSER` per a Firefox i `NOT_ON_OSYR` per a Chrome, Edge o Safari, i la pista diu que s'obri amb `app run Other browser`. Amb més paraules («firefox download») continua sent una cerca. Un cop el Firefox és «el navegador» (v0.76.0), n'hi ha prou amb el seu nom perquè, en canvi, es mostri el Firefox ([[falken-apps#routing]]).
- **L'ajust és de la persona.** `osyr browser engine firefox on|off` es refusa a un programa (sense terminal). Al xat l'assistent el pot demanar, i la persona respon una pregunta amb paraules que fixa OSYR ([[assistant#tools]]); només el seu sí escriu l'ajust.
- **L'enllaç diu què ha fet; l'amfitrió només ho registra.** Nou a la v0.72.0. Un enllaç que accepta un amfitrió li envia la línia `{"linked": true}` (`HOST_LINKED`), i un que el rebutja, `{"refused": WHY}` amb una paraula fixa (`refuse_word`; `second_browser`, l'únic rebuig que troba ara el Firefox propi de la persona). L'amfitrió ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#link_word}}, `Host.read_link`) registra `linked` quan sent `{"linked": true}` o la primera petició de l'enllaç, `refused` amb el motiu (com `link_second_browser`; una vegada, fins que un enllaç torna a acceptar l'amfitrió) quan sent un rebuig, i un enllaç que es tanca de seguida sense dir res (l'enllaç reiniciant-se, un programa que no és l'enllaç) com un sol `dropped` amb `link_closed`, mai com un rebuig. Abans, l'amfitrió registrava `linked` i `unlinked` cada dos segons amb l'ajust apagat, i després un sol `unlinked` amb `refused`.
- **La caixa forta omple també allà**, amb l'ajust activat, per la tecla de la persona a la finestra de la caixa forta, només a la pestanya activa de la finestra normal de Firefox mirada per última vegada, el seu document superior, i només una entrada de l'origen exacte d'aquesta pestanya ([[everyday-tools#passwords]]). La contrasenya va caixa forta, enllaç, amfitrió, fons, script de la pàgina i camp només a la memòria; el camí `fill` de l'enllaç i l'amfitrió passen les negatives com a codis i emmascaren cada resposta. L'origen es comprova tres vegades amb fets nous: per la caixa forta, pel fons de l'extensió (`tabs.get`: activa, no privada, a l'última finestra normal amb el focus) i per l'script de la pàgina. Una finestra privada mai no es llista, es llegeix ni s'omple: amb una al davant la caixa forta es nega. Després d'un ompliment, valen les mateixes regles que a cog (el mateix lector, el mateix emmascarament, la mateixa pregunta d'enviament). Quan la finestra mateixa de la caixa és al davant (Super+P), l'emplenament és per a la finestra que tenia el focus just abans, i un rebuig porta ara una paraula curta que diu quina comprovació ha rebutjat, només a `passwords.log`. Nou a la v0.72.0: la finestra que segueix l'emplenament es busca només a l'àrea de treball de la finestra mateixa de la caixa, i només si aquesta finestra és de debò la de la caixa; i un enllaç que no és el propi d'OSYR dóna el rebuig `LINK_NOT_OURS`, mai «el navegador no és obert» (detalls a [[everyday-tools#passwords]]).
- **Només per a l'eina `front`**, `browser tabs` afegeix `engine`, `firefox` i `looked_pid` quan el xat posa `FALKEN_FRONT=1`, i el xat els treu abans que res arribi al model ([[voice-anywhere#front-tool]]).

### Una adreça que obre la persona: «person-open» {#person-open}

*Nou a la v0.76.0.* Amb l'ajust apagat, l'enllaç abans refusava l'amfitrió del Firefox. Ara l'accepta **només per obrir**
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#OpenOnlyHost}}), perquè una adreça que obre la
persona pugui ser una pestanya nova al Firefox que ja és en marxa. L'amfitrió de només obrir es desa a part (`Link.opener`,
mai `Link.host`): totes les altres peticions responen com si no hi hagués amfitrió, només se li pot demanar que creï una pestanya, i del
que envia només es llegeix la resposta a aquella petició, desada com a correcta o com un d'una llista fixa de codis (`OPEN_CODES`).
Les altres línies, com les llistes de pàgines de l'extensió amb les seves adreces, es descarten sense analitzar-les. No
manté l'enllaç en marxa. Quan canvia l'ajust, l'amfitrió es deixa anar i es torna a connectar en l'altre mode.

La petició (`{"op": "firefox", "tabs": "person-open", "url": ...}` a `control.sock`) s'atén, en tots dos estats de
l'ajust, només per al llançador de l'altre navegador
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): el mateix usuari, el Python
del sistema, la línia d'ordres exacta del llançador amb aquella mateixa adreça, i cap sessió de xat al seu entorn. Qualsevol altre
rep `NOT_THE_LAUNCHER`. Després venen un límit d'`OPENS_MAX` (8) obertures en `OPENS_WINDOW` (10) segons (`TOO_MANY`), la
regla d'adreces pròpia de l'enllaç (`BAD_ADDRESS`), i `HOST_GONE` quan no hi ha cap amfitrió connectat (el llançador torna a demanar, i això
no es compta dues vegades). Un programa del mateix usuari podria imitar el llançador o senzillament executar-lo: el que aconsegueix és que s'obri
una adreça, com quan el Firefox és tancat, i res del Firefox.

## La barra de pestanyes del navegador {#tabbar}

El disseny en pestanyes de sway només podia mostrar títols de finestra, i no sabia distingir una finestra emergent d'inici de sessió d'una pàgina. Per això el navegador té una
barra de pestanyes pròpia. El disseny i els motius són a `docs/BROWSER-PLAN.md`, secció 14. Té quatre parts.

**Les finestres.** L'àrea de treball 2 mostra una finestra del navegador, la pestanya visible. Les altres pestanyes esperen al *scratchpad* de sway (un
prestatge amagat per a finestres flotants). `show_command` a
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_command}} construeix l'única ordre de sway que mostra una pestanya
i amaga l'anterior; la barra construeix la mateixa ordre a partir del mateix arbre, i una prova les compara. Sway ja no té cap
regla per a les finestres `falken-browser.*`, perquè qualsevol programa pot donar aquest identificador d'aplicació a la seva finestra. Una finestra
compta com a pestanya `t<N>` només quan l'id de procés que sway treu del socket de Wayland és el del motor que l'aplicació
ha iniciat per a aquella pestanya, i és la mateixa aplicació qui mou la finestra del seu motor a l'àrea de treball 2.

**La barra** ({{dir:package/falken-tabbar/}}, en C, compilada per {{file:package/falken-tabbar/falken-tabbar.mk}}) és una superfície *layer-shell* de Wayland: una franja
que el compositor reserva a dalt de la pantalla, a la capa de sota perquè la finestra de la caixa de contrasenyes quedi per damunt, sense focus de teclat. Es dibuixa amb cairo i pango a la sortida de l'àrea de treball 2, només mentre aquesta àrea mostra una
pestanya del navegador. La fila 1 té una pestanya per finestra, en l'ordre en què es van obrir: una rajola de color amb la primera lletra del
lloc (o la seva icona), el lloc en negreta i el títol de la pàgina en cursiva. Paraules com «Popup», «not secure» i
«not loaded» les dibuixa la barra en etiquetes de color; una pàgina no les pot dibuixar. La fila 2 és opcional i mostra l'adreça de la
pàgina visible. Un clic esquerre mostra una pestanya, el botó del mig la tanca i el botó dret la fixa (mantingut 600 ms, adorm la pestanya). Després de les pestanyes la barra dibuixa un botó "+" (dues línies, no una lletra) en un espai que la disposició li reserva, de manera que cap pestanya no el pot tapar ni moure; un clic esquerre engega `osyr-web-prompt --new-tab`. `sway.c` llegeix
l'arbre de sway, `strip.c` ordena les pestanyes, `text.c` talla i neteja cada text. Les seves paraules vénen de dos llocs: el títol de la finestra
(pedaç `0002`) i un fitxer petit que el cog amb pedaços escriu per a la pestanya visible, `$XDG_RUNTIME_DIR/falken/browser-bar/t<N>`
(pedaç `0005`: el pid del motor, si la vista és una pàgina o un element emergent, i l'adreça que ha confirmat). La barra
llegeix tots dos com a bytes d'un desconegut: només ASCII imprimible, límits de mida, una consulta tallada a `?…`, i les lletres que s'assemblen a un
parèntesi o a una barra eliminades (una sola llista, `lookalike.h`, compartida amb el codi del títol). Mai no obre ni executa el que llegeix.
`/usr/lib/osyr/osyr-tabbar` l'inicia des de la configuració de sway dins l'aspecte de la persona i el manté en marxa; els seus errors van a
`browser-bar.err` a la carpeta d'estat de Falken. L'informe de problemes compta les seves línies (`ERR_FILES` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}}) i copia les que tenen la forma exacta dels missatges fixos de la barra (`bar_steps`: una hora, una frase fixa, nombres de pestanya i de sortida; cap crida de la barra registra una adreça ni un títol); les altres línies del fitxer, com el traceback d'un programa que la barra ha engegat, només es compten.

**Les tecles.** `falken-tabbar --send WORD` (`left`, `right`, `next`, `prev`, `address`, `pin`, `1` a `9`) funciona amb la barra en marxa o sense.
La configuració de sway ([[desktop]]) hi lliga Súper+Esquerra i Súper+Dreta (amb el focus normal com a
alternativa), Súper+Maj+O mostra o amaga la fila 2 i Súper+Maj+P fixa la pestanya visible. Dins de la finestra del navegador, el
pedaç `0005` afegeix Ctrl+Tab, Ctrl+Maj+Tab, Ctrl+AvPàg, Ctrl+RePàg i Alt+1 a Alt+9 (la novena és l'última pestanya). Súper+T, i Ctrl+T dins la finestra (pedaç `0006`, que treu de l'entorn del menú l'identificador i l'adreça de la finestra), obren el menú buit per a una pestanya nova.

**Pestanyes fixades, pestanyes no carregades, restaurar.** Les pestanyes de la persona es guarden a `strip.json` a la carpeta de dades del navegador
(`~/.local/share/falken/browser/`, amagada de la caixa i de les pàgines). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_strip.py}} el llegeix i l'escriu
com a fitxer d'un desconegut (límit de mida, un fitxer de forma incorrecta es deixa a part com a `strip.json.damaged-N`, cada espai es comprova
per separat). Les pestanyes fixades van primer i conserven l'adreça que tenien en fixar-se. A l'inici d'una sessió cada espai
torna **no carregat**: primer els fixats, després com a màxim `RESTORE_MAX` (30) més. Una pestanya no carregada no té procés
i no fa servir memòria fins que la persona hi fa clic o hi va amb les tecles. El programa per a això és
{{file:board/osyr/rootfs-overlay/usr/bin/falken-tabs}} (`list`, `pin`, `unpin`, `load`, `drop`, `sync`); és **només de la persona**.
Es nega a executar-se amb les marques de l'assistent (`USER_ONLY`), i la guàrdia del shell rebutja qualsevol línia que nomeni
`falken-tabs`, `falken-tabbar`, `browser_strip` o `browser_icon` ([[guards]]). La llista de pestanyes, les eines i les
respostes de l'assistent no canvien: només veu les pestanyes obertes, i «la segona pestanya» les compta en l'ordre en què es van obrir.
La franja conserva una consulta (una pàgina restaurada la necessita) però mai un fragment, només conserva les pestanyes fixades mentre l'historial
està en pausa, i `history_clear` oblida les altres.

**Pestanyes adormides.** Una pestanya costa de 160 a 600 MB, i el portàtil també executa el model. Cada 5 segons la barra llegeix les xifres de memòria del mateix nucli, `/proc/meminfo` i el fitxer de pressió `/proc/pressure/memory` (no cal root). {{file:package/falken-tabbar/src/mem.c}} decideix si la memòria **escasseja**: molta espera per memòria, poca memòria disponible amb poc swap lliure, o el swap gairebé ple amb poca memòria. Continua escassejant fins que tornen a complir-se totes les xifres de «prou», de manera que l'estat no oscil·la en una vora. Mentre escasseja, la barra executa `falken-tabs sleep --auto`, com a molt un cop cada 30 segons i mai just després d'un canvi de pestanya. Sota el pany de l'aplicació, `falken-tabs` tria la pestanya oberta que fa més temps que no és visible. Sap quan va ser visible cada pestanya per última vegada gràcies a un fitxer que escriu la barra, `browser-bar/shown`. Acaba el motor d'aquesta pestanya pel pid que l'aplicació va registrar i comprovar, mai pel nom. L'espai es queda a la barra, marcat «asleep», i en seleccionar-lo es torna a carregar. Algunes pestanyes no s'escullen mai:

- la pestanya visible, i una que ha estat visible en els últims 5 minuts;
- la pestanya actual de l'assistent;
- una pestanya el cog de la qual diu `keep` al seu fitxer (pedaç `0005`): sona àudio, hi ha feina sense enviar des de l'última càrrega (una tecla escrita, o una casella marcada, una opció o un fitxer donat, que l'extensió web o el pedaç `0010` comuniquen a cog), hi ha una finestra d'inici de sessió oberta, o es guarda un sí a un certificat (pedaç `0007`).

Una pestanya adormida perd el que només vivia en el seu procés: les galetes de sessió, `sessionStorage`, la posició de desplaçament i una pàgina a la qual s'havia arribat enviant un formulari. L'ajuda ho diu. La persona pot adormir una pestanya a mà (el botó dret mantingut), excepte una amb feina sense enviar o amb una finestra d'inici de sessió oberta (un avís diu per què), i `falken-tabs sleep off|on|status` ho apaga o ho encén tot. Com que la llista de l'assistent són els motors en marxa, una pestanya adormida no és una pestanya per a ell, i la seva acció numerada següent després d'un canvi així es rebutja amb «The page changed». Cada vegada que una pestanya s'adorm queda una línia a `browser-bar.err`, només amb números i paraules fixes.

**Icones dels llocs.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_icon.py}} obté `https://<lloc>/favicon.ico` d'un lloc que una pestanya
ha confirmat, mai la barra. Un treballador que inicia `falken-tabs sync` ho obté sense cap galeta, només d'adreces públiques (el
nom es resol una vegada i es fa servir aquella adreça), amb un límit de mida, de temps i de redireccions, i no fa res mentre hi ha
un servidor intermediari configurat o l'historial està en pausa. La imatge es descodifica a `bubblewrap` sense xarxa (només ICO, PNG, GIF, JPEG o
WebP) a exactament 4096 bytes de 32x32 píxels, i es guarda a la memòria cau de la carpeta de dades (com a màxim 500, tornades a obtenir al cap d'una
setmana). La barra només dibuixa un fitxer d'exactament aquesta mida, i només quan l'origen que dibuixa és el de la pestanya.

**Carpetes privades.** Les carpetes pròpies del navegador les crea i comprova `private_dir`, una a `browser_app.py` i una a
`browser_icon.py`: una carpeta que és un enllaç es rebutja, i només és oberta al seu propietari (mode 0700). Des de la v0.75.0
totes les carpetes que falten pel camí també es creen amb aquest mode
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}). L'`os.makedirs` de Python només dona el mode
a l'última carpeta, així que la primera vegada que el navegador creava `~/.local/share/falken`, aquella carpeta era oberta als altres comptes
fins a la següent arrencada.

**Un arranjament a la pantalla.** {{dir:board/osyr/patches/wpebackend-fdo/}} conté un pedaç per a WPEBackend-fdo, la biblioteca que dona la pantalla al
procés web del motor, aplicat des d'`external.mk`. Sense ell, un procés web reutilitzat després d'una navegació entre llocs
quedava tallat de la pantalla i la pestanya no mostrava cap pàgina nova.

**Quan s'acaba la memòria.** Les pàgines web són el primer que s'acaba ([[login-and-session#memory]]).
`browser_app.start_engine` engega el motor de cada pestanya a 800, un valor que hereten els processos de WebKit, i,
quan corre el gestor d'usuari de la persona, en un àmbit propi (`systemd-run --user --scope` a `osyr-web.slice`,
`OOMPolicy=kill`), de manera que systemd-oomd o el nucli acaben una pestanya sencera, mai mitja. La barra també
executa `falken-tabs sync` quan canvia la pestanya a la vista, i `order_for_memory` passa a 900 les pestanyes que no
són a la vista. Una pestanya acabada així és una fallada per a la tira: s'hi queda, sense carregar. Quan faltava
memòria (`memory_short`: ha pujat el compte d'acabaments del nucli per manca de memòria, o la pressió de memòria és
alta), la persona veu un avís, "A page was closed to free memory", i el registre de la barra rep una línia. El motor
de l'editor de diagrames també engega a 800.

`--expand-environment=no` impedeix que systemd-run substitueixi `${NAME}` a l'adreça de la pàgina per l'entorn de la persona. Un petit shell escriu un byte en una canonada quan l'àmbit està fet, així que un motor que acaba de seguida no es pren per un refús; un refús de debò torna a engegar la pestanya sense àmbit. Els processos de la pestanya es llegeixen del `cgroup.procs` del seu àmbit, i els que no es poden moure perquè no són de la persona (no bolcables) es compten al registre de la barra.

Les proves: `tests/browser_strip_cases.py`, `tests/memorder_cases.py`, `tests/browser_icon_cases.py`, `tests/tabbar_headless.py` (el sway de la imatge,
sense pantalla, amb la barra), les proves en C a {{dir:package/falken-tabbar/src/}} i les comprovacions `[browser-bar]` i `[browser-tabs]`
de la bateria `vm` ([[tests-and-bench]]).

## News: ser cridat a temps {#news}

News ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/}}) té feina a fer sense que ningú la demani: prepara el resum diari a l'hora que ha triat la persona i comprova les alertes. OSYR crida el seu `tick()` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#tick}}), que retorna els avisos que cal mostrar i mai no parla. Fins a la v0.72.0 aquesta crida passava cada minut. Ara el temporitzador s'arma per a l'hora en què News diu que tornarà a fer falta: {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#next_due}} segueix les mateixes regles que `tick` i dona aquesta hora, o `None` quan News no té res a fer (no hi ha fonts, o no s'ha triat ni alertes ni resum diari).

- **Alertes:** `ALERT_EVERY` (45 minuts) després de l'última comprovació.
- **Resum diari:** a la seva hora d'avui, mai abans del dia des del qual comença. Després d'un intent fallit el següent és `READY_RETRY` (600 s) després; quan el resum ja és a punt per al dia, o s'han esgotat els `READY_TRIES` (3) intents, l'hora següent és la del dia següent.
- La resposta mai no és al passat.

El temporitzador l'arma `next_wake` a `remind.py` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py#next_wake}}, vegeu [[everyday-tools#timed]]): la primera entre el proper recordatori d'Agenda i l'hora de News, mai més tard de `AGENDA_CAP` (12 hores) a partir d'ara ni abans del minut següent. Un News sense `next_due` torna a cada minut.

## L'editor de diagrames {#drawio}

Diagrams guarda cada diagrama com a fitxer `.drawio`. Per a «obre'l perquè el pugui editar» OSYR porta l'editor draw.io,
fora de línia: {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} baixa els fitxers web de la versió (amb hash comprovat) i
**esborra** el que no hi ha de ser: servlets, serveis remots (OneDrive, connectors, PlantUML, pàgines d'exportació), plantilles i
totes les llengües excepte les set d'OSYR. `PreConfig.js` i `PostConfig.js` desactiven tots els serveis remots. L'editor es serveix
a 127.0.0.1 per l'ajudant de l'aplicació Diagrams, amb una Content-Security-Policy que no el deixa carregar res més.

Un diagrama escrit com a caixes senzilles, sense dir de quin tipus és, passa a ser un diagrama d'infraestructura quan les seves caixes es diuen com a tal: `plain_infrastructure()` a `diagrams_app.py` demana almenys tres tipus d'infraestructura diferents, un d'ells una paraula que no és cap altra cosa (un tallafocs, un balancejador de càrrega o una caixa anomenada DMZ). Router, switch o núvol sols no compten, perquè «Serra -> Router -> Llima» és un diagrama de flux. Les paraules dels tipus (`diagrams_kinds.py`) es coneixen en els set idiomes, en singular i en plural.

Llegir o trobar un PDF que conté un formulari (`pdf_is_form` a `documents_app.py`, que fa servir el mateix examen que `osyr files`, amb un sol pressupost de 20 segons per a tots els exàmens d'una petició) afegeix una indicació: és un formulari amb caselles per omplir, així que no s'escriu un document nou; el camí són `osyr pdf form fields` i `osyr pdf form fill`. Abans, un model va seguir la indicació de copiar un document, va escriure un `.odt` nou i va dir que el formulari estava omplert.

## Mantenir la còpia al dia {#sync}

Falken es desenvolupa al seu propi repositori. {{file:scripts/falken-sync.sh}} copia la biblioteca, l'amfitrió i les quinze
aplicacions que OSYR porta a `usr/lib/falken`, rebutja una còpia de treball amb canvis sense desar, i escriu `VERSION`
(commit i data). L'script diu que es facin commit dels dos junts. Així les proves, el benchmark i l'actualització fitxer a fitxer
fan servir aquest arbre tal com és, no una baixada.

## Com es comprova quan alguna cosa va malament {#diag}

Quan una persona envia un informe de problema ([[diagnostics]]), {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}} diu com
treballen les aplicacions **sense dir mai què contenen**. Té dues meitats:

- `record` escriu una línia a `~/.local/state/osyr/apps.log` per cada crida que fa l'assistent: hora, aplicació,
  capacitat, codi de resultat, segons, i, si l'aplicació s'ha bloquejat, els noms de fitxer, les línies i el tipus d'error. Mai els
  arguments, el text ni el missatge d'error, que poden contenir un títol o un nom de fitxer.
- `collect` (executat mitjançant {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diag-apps}}) escriu la secció `apps/` de l'informe: per a cada
  aplicació instal·lada, si arrenca i quantes capacitats té; recomptes (notes, esdeveniments, cançons, fotos...);
  i unes quantes comprovacions de sí/no (un compte de correu configurat, LibreOffice present). Mai un nom, un títol, una adreça ni un correu.
  El propi registre de l'amfitrió té les paraules de la persona, de manera que només se'n llegeixen els camps fixos.

## El que això no fa {#limits}

- La confirmació de l'amfitrió protegeix contra l'*assistent* que actua per si mateix. L'ordre pròpia d'una persona en un terminal
  passa per el mateix amfitrió i rep la mateixa resposta `CONFIRM_REQUIRED`, però `falkencli.py` no hi fa cap pregunta de sí/no:
  la resposta en text pla mostra què passaria, i el testimoni només és al camp `confirm` de la resposta
  `--json`.
- L'assistent només llegeix i maneja l'altre navegador amb l'ajust de la persona activat; amb l'ajust apagat, l'única cosa que arriba al Firefox és una adreça que obre la persona. La caixa forta de contrasenyes només hi omple amb l'ajust activat.
- Una aplicació és codi de confiança de la imatge. L'amfitrió no la tanca en un sandbox; la regla és que fa el que declara.
- El risc el declara cada aplicació; l'amfitrió se'n fia (excepte per a `risk_by_preview`, on decideix la vista prèvia).
