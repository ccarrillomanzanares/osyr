---
id: falken-apps
title: Les aplicacions Falken
short: Aplicacions Falken
summary: Notes, Agenda, Mail, el navegador i la resta: com una aplicació declara capacitats, com es converteixen en ordres i eines, a qui es pregunta, les vistes i el desfer.
commit: c938481d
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

L'aplicació del navegador ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) és la més delicada, perquè treballa al navegador de la mateixa persona, OSYR Browser, amb els comptes on té la sessió iniciada. OSYR Browser és la compilació que fa OSYR del codi de Firefox; com s'instal·la, s'engega, es col·loca i es tanca és a [[the-box#other-browser]]. Res no l'engega amb automatització, així que a cap lloc se li diu que el dirigeix un programa. Aquestes són les peces entre l'assistent i una pàgina:

| Peça | On | Feina |
| --- | --- | --- |
| l'aplicació | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py}} | les capacitats (`open`, `read`, `follow`, `fill`, `press`, `tabs`...), què faria cadascuna i quin risc té |
| l'enllaç | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}} | un petit programa en segon pla entre l'aplicació i el navegador; guarda els permisos de la persona i comprova cada petició ([[falken-apps#firefox]]) |
| l'amfitrió natiu | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} | l'engega el mateix navegador; passa missatges entre l'extensió i l'enllaç |
| l'extensió | {{dir:package/falken-browser-ext/}} | llegeix i actua dins d'una pàgina, només a la pestanya que diu l'enllaç |

Les regles del codi:

- **No es llegeix ni es fa res en una pàgina sense el sí de la persona**, donat per a una sola petició ([[falken-apps#grants]]). Obrir una adreça no necessita aquest sí, però llegir el que ha arribat sí que el necessita.
- L'extensió **rebutja** els camps de contrasenya, de codi d'un sol ús i de targeta: mai no en retorna els valors, i omplir-los es rebutja (`SENSITIVE_FIELD`). `policy.js` decideix quins camps són. És una versió de `policy.c`, que es conserva com a referència: les proves passen les mateixes dades per tots dos. La persona escriu aquest camp a la finestra, o l'omple la caixa de contrasenyes ([[everyday-tools#passwords]]) després de la tecla de la persona, a l'origen exacte, només al marc principal.
- Quan el gestor no troba cap contrasenya per al lloc exacte de la pàgina, `browser.autofill` (`autofill` a `browser_app.py`) contesta `NO_ENTRY_FOR_SITE`. Si el gestor diu que hi ha entrades desades per a altres adreces (`near_count`), la pista per a l'assistent només afegeix **quantes** i que la persona les pot veure amb `osyr passwords list` en un terminal; els noms dels llocs no es donen a l'assistent.
- Obrir una adreça fa servir la vista prèvia de la capacitat (`falken/address`), de manera que el sistema pugui preguntar per una adreça que la persona no ha escrit abans que res no surti.
- Escriure en un camp compta com a `send` (l'script de la pàgina el llegeix a l'instant), tret que siguin paraules que la persona ha escrit en aquesta conversa.
- Una baixada va a `~/Downloads` amb regles a `browser_download.py`: només http(s), un límit de mida, un nom nou, mai un fitxer executable.
- Les carpetes pròpies de l'aplicació les crea i comprova `private_dir`: es rebutja una carpeta que sigui un enllaç, i només hi pot entrar el seu propietari (mode 0700). Tota carpeta que falti pel camí es crea també amb aquest mode ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}), perquè `os.makedirs` de Python només dona el mode a l'última.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) és la tecla Súper+O: un menú petit on la persona escriu una adreça o paraules, i després executa `osyr browser open`, la mateixa ordre que fa servir l'assistent. Amb la seva única opció, `--new-tab` (Súper+T), afegeix `--new-tab` a aquesta ordre. Per a la persona les dues tecles acaben igual: un navegador que ja funciona rep l'adreça en una pestanya nova ([[falken-apps#person-open]]).

### Llegir i actuar en una pàgina {#basics}

`browser read` dona el text de la pàgina, tallat a 2.200 caràcters (`READ_MAX`; el triple amb `more`), i fins a 30 enllaços, botons i camps numerats (`ITEMS_MAX`). `follow`, `fill` i `press` fan servir aquests números. El número pertany a un document d'una pestanya: si la persona ha canviat de pestanya, o la pàgina és una altra, la resposta és `NO_SUCH_ITEM` («torna a llegir») i no es toca res.

- **`press`** mira primer. La seva vista prèvia diu què faria el botó, amb cada camp que enviaria un formulari, i rep de la pàgina un *tiquet*. La pulsació de debò porta aquest tiquet, i el lector de la pàgina només la fa si l'element encara és el que mostrava la vista prèvia. Un formulari amb més de 30 camps (`FIELDS_SHOWN`) es rebutja amb `TOO_MANY_FIELDS`: el prem la persona.
- **`follow`** obre l'adreça que s'ha mostrat a la persona. Si l'enllaç ha canviat mentrestant, la resposta és `PAGE_CHANGED`.
- **`open`** mai no escriu a sobre d'una pestanya on l'assistent no pot actuar: en crea una de nova. Quan la pàgina s'ha obert però encara no es pot llegir, la resposta ho diu i porta `grant`, i llavors el xat pregunta a la persona.
- **`back`, `forward`, `reload`** i els canvis de pestanya són operacions del mateix navegador, mai de la pàgina.
- **Marcadors i historial.** Els marcadors són `~/Bookmarks.html`, un format que altres navegadors importen. L'historial
  on busquen les eines és un petit fitxer propi (`history.tsv`) amb les pàgines a què una ordre ha passat i que a més ha
  pogut llegir en aquella mateixa crida (`open`, `follow`, `back`, `forward`, `reload`). Una pàgina que obre la persona,
  o una de llegida més tard amb `browser read`, no s'hi afegeix. Sense paraules de cerca, i res mentre la persona el té
  en pausa. `browser history` sempre es pregunta abans.

### Una crida, un límit de temps {#call-time}

L'amfitrió dona a una aplicació 30 segons per respondre una petició, i una sola crida al navegador pot haver d'esperar diverses vegades: l'enllaç, el navegador, una pàgina, el seu lector. Per això les esperes que només miren es tallen 25 segons després de començar la crida (`CALL_WAIT`). Abans d'una cosa que canvia una pàgina o el navegador, `room` a {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} comprova que la seva espera sencera encara acaba abans dels 28 segons (`HARD_WAIT`). Si no, no es fa res, i la resposta és la que aquella acció ja dona quan falla sense efecte, com ara `PAGE_NOT_ANSWERING`.

`PAGE_NOT_READY` vol dir una altra cosa: l'acció s'ha fet i la seva pàgina encara està arribant, així que el pas següent és `browser.read`. I quan la falta de temps ha retallat l'espera d'una pàgina, una pàgina que no ha canviat no es dona mai com la nova.

### On va una obertura {#routing}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} mira qui ho demana i què demana.

| Qui obre, i què | Què passa |
| --- | --- |
| qualsevol, sense adreça o només amb un nom com «Firefox» o «el navegador» | es mostra OSYR Browser, engegant-lo si cal ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| la persona (Súper+O, un enllaç d'un terminal, `osyr browser open`, el botó d'una vista), una adreça | el `--open` del llançador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}): engega el navegador amb l'adreça, o la dona al que ja funciona |
| l'assistent, una adreça | per l'enllaç; un navegador tancat s'engega abans sense adreça ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), i mai no s'escriu a sobre d'una pestanya restaurada |

Un navegador que OSYR no té (Chrome, Chromium, Edge, Safari) dona `NOT_ON_OSYR`, i no es busca res. Amb més paraules («firefox download») és una cerca. Una ordre compta com de l'assistent quan hi ha posades les variables d'entorn del xat, tret que vingui del botó d'una vista. El llançador no accepta cap adreça de l'assistent. Si l'obertura de la persona arriba a un navegador en marxa al qual no es pot donar l'adreça, el resultat ho diu (`delivered: false`).

**Quedar-se on és la persona.** Quan la persona ha parlat o escrit des d'una altra finestra ([[voice-anywhere#away]]), el xat posa `FALKEN_STAY=1` a l'entorn de l'aplicació ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} ho llegeix). Llavors `open` no posa el focus a la finestra del navegador, i un navegador que hagi d'engegar es col·loca sense moure la persona. Una crida amb `screen` cert (la persona ha demanat veure-ho) la mou com abans. OSYR no pot saber si el navegador ha mogut la pantalla ell mateix, així que la pista diu que no s'afirmi que la persona s'ha quedat (`FX_STAY_HINT`). Un canvi de pestanya que el navegador no ha fet falla amb `FIREFOX_NO_SWITCH` en lloc de dir que està fet.

**On és la finestra del navegador.** `browser open` i `browser tabs` afegeixen a les dades del seu resultat el lloc de la finestra del navegador: `desktop`, `screen` i `desktop_shown`, llegits de sway per {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (mitjançant `desks.where_pid`, [[the-box#desktops]]; de diverses finestres, la mirada en darrer lloc). Sense sway, o si encara no hi ha finestra, els camps no s'hi posen. El motiu és una conversa real del 22 de desembre de 2026 que va preguntar «on és el navegador?» sis vegades i no va rebre ni una paraula sobre escriptoris.

### Què pregunta el navegador {#browser-asks}

Aquestes preguntes se sumen al permís per actuar a la pàgina ([[falken-apps#grants]]). Són les preguntes normals de l'amfitrió sobre una acció amb risc, i mostren què passarà.

- **Tota pulsació es pregunta**, i també cada casella o opció d'un formulari i cada canvi o tancament de pestanya ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}), perquè allà els comptes de la persona tenen la sessió iniciada. Una pulsació simple compta com a `send`.
- **El que diu la pregunta** surt del que l'element de la pàgina diu d'ell mateix ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}): que sembla un pagament, o que envia, esborra, dona un permís o atura alguna cosa.
- **Només les paraules del mateix element**: el seu text, `aria-label`, `aria-labelledby`, `title` i l'`alt` d'una imatge que contingui (`own` a `reader.js`), mai el títol de la pàgina. `words_risk` les compara amb llistes de paraules en els set idiomes d'OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), sense tenir en compte majúscules, accents, caràcters invisibles ni lletres d'aspecte semblant. `judged_words` afegeix a la pregunta les paraules que han decidit quan no són les que es veuen.
- **Botons i enllaços són diferents.** En un botó una paraula compta sigui on sigui. Un enllaç gairebé sempre és navegació, així que allà només compta com l'acció de l'etiqueta (al començament, o al començament d'una part; en alemany també al final). Algunes etiquetes senceres són innòcues, com «continue reading» (continuar llegint) o l'«accept all» d'un avís de galetes (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Formularis.** Un camp de targeta o una adreça de pagament és `spend`. Qualsevol altre formulari que envia és `send`, tret d'un `get` al mateix lloc sense cap camp sensible, que es jutja per les paraules del seu botó.
- **Els enllaços també per l'adreça.** `path_risk` busca paraules com delete, logout, confirm o subscribe al camí, en una ruta després de `#` i en valors com `action=` (`PATH_WORDS`). Llavors `follow` pregunta, mostrant l'adreça.
- **Els números de pestanya** són els de l'última llista que s'ha mostrat a l'assistent: si les pestanyes han canviat, `switch` i `close` responen `TABS_CHANGED` i no es fa res.

Les llistes de paraules són paraules, no comprensió: un botó amb un altre nom es pregunta com una pulsació simple. El que el xat pregunta sobre adreces web després de llegir una pàgina és a [[assistant#after-firefox]].

## L'enllaç amb OSYR Browser {#firefox}

L'enllaç és l'únic camí de l'assistent a una pàgina. Escolta en dos sòcols a `$XDG_RUNTIME_DIR/falken/browser`, una carpeta on només pot entrar la persona: `control.sock` per als programes d'OSYR (l'aplicació, el xat, el llançador, la caixa de contrasenyes) i `engine.sock` per a l'amfitrió natiu del navegador.

- **L'extensió** és a {{dir:package/falken-browser-ext/firefox/src/}}: id `falken-browser@osyr.org`, no permesa a les finestres privades. `background.js` manté obert el port natiu i un port per cada pàgina que llegeix. **Cap pàgina no té un script seu fins que l'enllaç ho diu**: llavors el fons posa `policy.js`, `reader.js` i `content.js` en aquella única pestanya, només al marc principal i només en http(s). `rules.js` guarda les comprovacions com a funcions simples perquè les proves les puguin executar. El paquet {{dir:package/osyr-browser-ext/}} ho empaqueta tot amb `firefox/pack.py` en un sol fitxer a la carpeta de només lectura del mateix navegador, `/usr/lib/osyr-browser/browser/extensions/falken-browser@osyr.org.xpi`. Una pàgina que el navegador guarda per a «enrere» deixa anar el seu port (`pagehide`) i es torna a enllaçar quan es mostra (`pageshow`).
- **L'amfitrió natiu** l'engega el navegador mitjançant el manifest {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, que només permet aquesta extensió. No escolta enlloc: es connecta cap enfora amb l'enllaç i retransmet un missatge JSON en cada sentit. Res del que envia l'extensió no és de confiança: només passa una forma coneguda (la resposta a una petició que encara espera, la llista de documents d'una pestanya, una pestanya que ha anat a un altre lloc), i les adreces han de ser http(s). Cada vegada que s'engega, a més torna els processos del navegador al seu lloc per a quan s'acaba la memòria (800, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#browser_place}}), perquè el navegador escriu 0 per al seu propi procés principal quan s'engega ([[login-and-session#memory]]). Els valors només s'apugen, i el registre de l'amfitrió diu `placed`, `place_kept` o `place_refused`.
- **Qui es pot connectar com a amfitrió.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#host_peer}} accepta un procés només si és de la persona, és el Python del sistema executant exactament el fitxer de l'amfitrió amb el manifest i l'id de l'extensió, i el seu pare és l'OSYR Browser de la persona. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#browser_process}} decideix això últim: el programa de `/usr/lib/osyr-browser`, de root i que ningú més no pot escriure, amb exactament els arguments que dona el llançador (és a dir, sense cap opció de depuració o automatització) i un entorn que només té noms que posa el llançador o el reinici del mateix navegador. `osyr-browser` és un petit stub que es converteix en `osyr-browser-bin` en el mateix procés, així que `firefox_launched_as` accepta qualsevol dels dos.
- **Quina pestanya.** Una pàgina es coneix com a `fx.<tab>.<document>` i la seva pestanya com a `f<number>`. La pestanya on treballen les eines és la que és a la vista a l'última finestra normal que s'ha fet servir. Una finestra privada mai no es llista ni es llegeix: amb una al davant la resposta és `OTHER_BROWSER_NO_PAGE`.
- **«No és obert» es diu només quan és així.** La regla és a {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: el navegador no és obert només quan no hi ha cap amfitrió connectat i el navegador no funciona. Una resposta lenta, ocupada o il·legible és `PAGE_NOT_ANSWERING`.
- **Una pestanya que es queda al darrere.** El navegador no canvia de pestanya mentre té una finestra seva oberta sobre la pàgina. La resposta d'una pestanya nova diu si és al davant; si no hi és, `browser open` ho diu (`FX_BEHIND`), i la lectura següent diu que mostra la pestanya a la vista (`FX_READ_NOT_NEW`).
- **Les contrasenyes omplertes continuen amagades.** L'enllaç guarda les contrasenyes que ha omplert la caixa de contrasenyes, només a la memòria, i canvia cada còpia d'una, sencera o en trossos de 4 caràcters o més, per `[hidden]` a totes les respostes (`hide_all`). Només atrapa còpies tal qual: una pàgina encara podria escriure una contrasenya codificada.
- **La caixa de contrasenyes omple pel mateix camí**, amb la tecla de la persona a la finestra de la caixa, només a la pestanya activa de l'última finestra normal que s'ha fet servir, i només una entrada de l'origen exacte d'aquella pestanya. La caixa, el fons de l'extensió (`fillCheck` a `rules.js`) i l'script de la pàgina comproven l'origen, cadascun pel seu compte. El lector que es posa per a això només serveix per al formulari d'inici de sessió i no dona res a l'assistent. El que fa la caixa és a [[everyday-tools#passwords]].
- **Només per a l'eina `front`**, `browser tabs` afegeix `looked_pid`, el número de procés del navegador, quan el xat posa `FALKEN_FRONT=1`; el xat no el dona mai al model ([[voice-anywhere#front-tool]]).
- **Què es registra.** L'enllaç escriu paraules fixes a `browser-link.log` i l'amfitrió a `browser-host.log`, mai una adreça, un títol ni el que ha dit una pàgina. Un enllaç que accepta un amfitrió li diu `{"linked": true}`; un segon navegador rep `{"refused": "second_browser"}`, i l'amfitrió registra aquest motiu una vegada.

**Quant viu l'enllaç.** L'aplicació o el llançador l'engeguen quan cal (`ensure_link`), i també la caixa de
contrasenyes, per a un emplenament amb el navegador al davant. S'acaba sol.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.busy}} diu quan encara té alguna cosa
per la qual viure:

- el navegador que va connectar l'últim amfitrió encara funciona, també en els segons entre dos amfitrions. Les contrasenyes omplertes continuen amagades, i una adreça que obre la persona troba un enllaç encara que mai no s'hagi fet servir l'assistent;
- encara val un permís de la persona: un model lent pot pensar més que el temps d'inactivitat de l'enllaç entre el sí i la feina;
- s'està lliurant una adreça que ha obert la persona.

Sense res d'això s'acaba 15 segons després de l'última petició (`IDLE_END`). Una crida a una eina que l'hagi d'engegar l'espera fins a 30 segons (`LINK_WAIT`), retallats al que li queda a la crida ([[falken-apps#call-time]]).

### El permís, demanat cada vegada {#grants}

No hi ha cap ajust que deixi entrar l'assistent al navegador. Quan una ordre necessita una pàgina que no pot veure, l'aplicació no fa res i respon `NEEDS_GRANT`. El xat, mai l'aplicació, pregunta a la persona amb paraules que fixa OSYR, en anglès: «Let the assistant read the page on https://example.org in OSYR Browser, for this request only?» (deixar que l'assistent llegeixi la pàgina, només per a aquesta petició?) ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#grant_question}}). El lloc que hi surt és el que l'enllaç veu a la pestanya en aquell moment. Amb un model en un altre ordinador, la pregunta afegeix que el que es llegeixi se li envia. Es respon només amb el teclat. Un no val per a aquell lloc fins que s'acaba la petició.

| Tipus | Què permet el sí |
| --- | --- |
| `read` | llegir aquella pestanya mentre mostri aquell lloc |
| `act` | llegir, i a més prémer, escriure i moure's entre pàgines allà |
| `list` | veure el títol i l'adreça de totes les pestanyes obertes; sense això, `browser tabs` només diu quantes n'hi ha i el lloc de la que és al davant (l'adreça completa si aquesta petició ja pot llegir aquella pestanya) |

El sí és un **permís** (*grant*) guardat a la memòria de l'enllaç i mai al disc ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.grant}}). Un permís `read` o `act` val per a una petició, una pestanya i un origen (esquema, servidor i port), i l'enllaç torna a preguntar al navegador l'origen de la pestanya abans de cada ús ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.allowed}}). S'acaba quan s'acaba la petició, quan la pestanya va a un altre origen, al cap de 10 minuts (`GRANT_LIFE`), quan acaba el xat que l'ha demanat, o quan se'n va l'amfitrió o l'enllaç. Llavors l'extensió treu el seu lector de la pestanya. Un sí `list` no anomena cap pestanya: és només per a la petició.

**A qui es pregunta i a qui no.** L'enllaç esbrina qui demana pel kernel i `/proc`, mai pel que diu la petició ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#requester}}):

- **l'ordre de la mateixa persona**, escrita en primer pla en un terminal, sense cap marca de l'assistent en ella ni per sobre, no necessita permís. El lector es queda un minut en aquella pestanya (`PERSON_LIFE`);
- **la caixa de contrasenyes** tampoc no el necessita, però només pot demanar el formulari d'inici de sessió i omplir-lo;
- **tota la resta és l'assistent** i necessita un permís.

Només el xat pot anotar un permís (`chat_identity`). El *tiquet* de la petició, un número a l'atzar, viatja en un fitxer en memòria que només hereten els programes que engega el xat (`FALKEN_GRANT_FD` només conté el número del fitxer), així que cap línia d'ordres no el mostra, i només compta si ve d'una aplicació que ha engegat aquell xat (`own_application`).

:::why
Un sí que durés cobriria també pàgines i tasques en què la persona no pensava quan va respondre, amb els seus comptes oberts. Per això cada petició torna a preguntar, i el sí va lligat al lloc que anomenava la pregunta.
:::

### Una adreça que obre la persona: «person-open» {#person-open}

Una adreça que obre la persona no necessita permís: es converteix en una pestanya nova del navegador que ja funciona, i no es llegeix res. El navegador funciona amb `--no-remote`, així que cap altre programa no li pot donar una adreça, i el llançador passa per l'enllaç.

La petició (`{"op": "firefox", "tabs": "person-open", "url": ...}` a `control.sock`) s'atén només al llançador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): el mateix usuari, el Python del sistema, la línia d'ordres exacta del llançador amb aquella mateixa adreça, i cap sessió del xat al seu entorn. Qualsevol altre rep `NOT_THE_LAUNCHER`. Després venen un límit d'`OPENS_MAX` (8) obertures en `OPENS_WINDOW` (10) segons (`TOO_MANY`), la regla d'adreces pròpia de l'enllaç (`BAD_ADDRESS`), i `HOST_GONE` quan no hi ha cap amfitrió connectat (el llançador torna a demanar durant 8 segons com a màxim, i això no es compta dues vegades). De la resposta del navegador només es guarda que ha anat bé o un d'una llista fixa de codis (`OPEN_CODES`).

Les proves: `tests/browser_cases.py`, `tests/grant_cases.py`, `tests/browser_linkwait_cases.py`, `tests/stay_cases.py`, `tests/otherbrowser_b_cases.py` i `tests/otherbrowser_engine_cases.py`, i les comprovacions `[other-browser-b]` i `[browser-grants]` de la suite `vm` ([[tests-and-bench]]).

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

La pàgina de l'editor la mostra una segona còpia d'OSYR Browser amb un perfil i una carpeta personal propis, que es llencen al final: no es llegeix ni s'escriu res del navegador de la persona ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/diagrams/diagrams_editor.py#engine_command}}). L'ajudant és el seu proxy i rebutja qualsevol altre lloc. Només s'engega dins d'un domini de Landlock (una tanca del kernel) que li deixa connectar-se per TCP al port de l'ajudant i enlloc més. Sense aquesta tanca, o si algú altre pogués canviar el programa del navegador, l'editor no s'obre. La barra del navegador és amagada mentre la seva única pestanya és la de l'editor. Quan s'acaba la memòria, aquesta còpia es tanca tan aviat com les pàgines web (`ENGINE_OOM_ADJ`, 800; [[login-and-session#memory]]). El navegador escriu 0 per al seu propi procés principal quan s'engega, així que, abans de tancar-se els fitxers a si mateix, l'ajudant engega un petit programa (`place_engine`). Aquest torna el 800 a cada procés de la persona que executa un programa de la carpeta del navegador, unes quantes vegades mentre el motor s'engega, durant uns quatre minuts, i acaba.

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
- L'assistent només llegeix o actua en una pàgina d'OSYR Browser amb el sí de la persona per a aquella petició; obrir una adreça no el necessita. L'enllaç distingeix els programes de la persona dels de l'assistent pel que mostra el kernel. Un programa de la mateixa persona que imiti el llançador, el xat o la caixa de contrasenyes queda fora del que això protegeix.
- Una aplicació és codi de confiança de la imatge. L'amfitrió no la tanca en un sandbox; la regla és que fa el que declara.
- El risc el declara cada aplicació; l'amfitrió se'n fia (excepte per a `risk_by_preview`, on decideix la vista prèvia).
