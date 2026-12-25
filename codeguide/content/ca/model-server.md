---
id: model-server
title: El servidor del model local i la seva guarda
short: Servidor del model i guarda
summary: Com llama-server executa el model local sota un compte propi, per què cada programa hi arriba mitjançant osyr-llama-guard, i com es trien, es baixen i es mesuren els models.
commit: 4d608411
---

## Per què existeix aquesta peça {#why}

L'assistent ([[assistant]]) necessita un model de llenguatge, i OSYR en executa un al processador del mateix ordinador, de manera que
res del que escrius surt de l'ordinador. El model l'executa **llama-server**, un programa del projecte llama.cpp.
Carrega un fitxer de model (un fitxer `.gguf`) i respon per HTTP.

[[glossary#llama-server|llama-server]] es va fer perquè una persona l'executi a la seva pròpia màquina. Tal com es lliura, respon a qui s'hi connecta, i
guarda el que ha llegit en **ranures** (una ranura és una conversa que recorda, de manera que no hagi de tornar a llegir el mateix
text). La seva pàgina `/slots` retorna el text d'aquestes converses, i altres pàgines les desen o les carreguen. En un
ordinador amb diverses persones ([[people-and-homes]]) això és una fuga: el xat d'una persona, amb les seves notes de memòria,
podria ser llegit per una altra.

Per això OSYR fa dues coses. Executa llama-server sota un compte propi, sense xarxa i sense veure la carpeta personal de ningú,
escoltant en un sòcol unix privat. I hi posa al davant un petit programa, **osyr-llama-guard**, que n'és l'única
porta. La resta d'aquest capítol mostra totes dues coses, després els dos servidors més petits (visió i [[glossary#embedding|embeddings]]), i després com es tria, es baixa i es mesura un
model.

## Arrencar el servidor: osyr-llama {#start}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-llama}} és un script de shell. Llegeix
{{file:board/osyr/rootfs-overlay/etc/osyr/llama.conf}}, calcula les opcions i acaba executant `llama-server`
(`exec`). Un sol script arrenca tres servidors, triats per la seva primera paraula: res (el model de l'agent), `vision` o `embed`.

El que decideix, per ordre:

1. **Quin model.** `MODEL` a `llama.conf` és o un nom de fitxer a `/usr/share/osyr/models` (el model de la imatge) o un
   camí complet (un de baixat). La funció `resolve` el busca. Si el fitxer falta, l'script ho diu i
   agafa el primer `.gguf` que troba que no sigui un projector de visió. El projector (`MMPROJ`) és el fitxer addicional que
   deixa que un model miri imatges.
2. **Quant de context.** `CTX=auto` executa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/gguf.py}}. El context és
   quants tokens (trossos de paraula) pot tenir a la vista el model. `gguf.py` només llegeix la capçalera del fitxer del model
   (`metadata`), calcula quants bytes costa cada token a la memòria cau (`model_info`) i tria el que cap a la RAM, després de
   guardar una reserva per al sistema (`auto_context`). Es limita a 16K tokens per sota de 12 GiB de RAM i a 32K per sobre
   (`RESERVE`, `COMPUTE`, `cap` en aquesta funció). Si la crida falla, l'script fa servir 16384.
3. **Quants fils.** Escriure la resposta està limitat per la velocitat de memòria, de manera que `THREADS=auto` és el nombre de nuclis
   físics. Llegir el prompt (`THREADS_BATCH=auto`) fa servir tots els fils menys un, de manera que l'escriptori continuï responent. Un límit
   triat per la persona (`CAP_THREADS` a `/etc/osyr/llama-threads.conf`) en baixa tots dos, i el perfil de bateria
   (`/run/osyr/llama-power.conf`) els pot baixar mentre no està endollat.
4. **Processador o targeta gràfica.** `GPU=off` (el valor per defecte) passa `--device none`. Sense això, llama-server faria servir
   qualsevol targeta que trobi, i en una targeta integrada petita pot ser més lent que el processador.
5. **Dues ranures.** El servidor de l'agent s'executa amb `-np 2 --kv-unified`: la ranura 0 és la del xat, la ranura 1 és per a tota la resta
   (mirar, diagnòstic, consell, proves de maquinari), de manera que una petició lateral no esborri el prompt ja llegit del xat. Es fa servir un
   lot de 512 tokens (`BATCH`) perquè llama-server només nota una petició cancel·lada entre lots; el
   comentari de l'script recull la mesura que hi ha al darrere.
6. **Una plantilla de xat estable.** `stable_template` a `gguf.py` reescriu una línia de la plantilla de xat de Qwen, de manera que les
   respostes anteriors es mostrin sempre de la mateixa manera. Sense això l'inici del prompt canvia a cada missatge i el
   model torna a llegir tota la conversa.
7. **Prompt fix desat.** La part fixa del prompt del xat (instruccions i eines) es pot desar al disc i
   restaurar, de manera que el primer missatge no esperi que es llegeixi. L'script ho permet només quan l'ordinador té
   una persona (`one_person`): el prompt desat conté les notes de memòria d'aquella persona i viu fora de la seva carpeta personal
   xifrada. Amb més persones esborra els fitxers desats, no dona al servidor una carpeta per desar, i la guarda rebutja tant
   desar com restaurar. Com es nomenen, es conserven i es fan servir els fitxers és a [[model-server#saved-prompts]].

Cada servidor rep `--host <camí del sòcol>` (un sòcol unix, no un port) i `--cache-ram 0`. El segon desactiva la memòria cau de
prompts del servidor, que és compartida per totes les peticions i deixaria que el prompt d'una persona es reutilitzi per a
una altra. Abans de lligar, `fresh_socket` treu un sòcol deixat per un servidor que no ha acabat netament.

## El compte i el sandbox {#units}

La unitat de systemd {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama.service}} executa l'script com a
`User=osyr-llama` amb `DynamicUser=yes`: systemd crea el compte mentre el servei s'executa i no n'existeix cap fitxer
al disc. Les altres unitats del model fan servir el mateix nom, de manera que són un sol compte, i aquest compte és l'únic que pot
obrir els sòcols dels servidors.

Els ajustos de la unitat fan el servidor petit i cec:

- `RuntimeDirectory=osyr-llama` amb mode `0700` és la carpeta del sòcol, `/run/osyr-llama/llama.sock`. Només aquest
  compte hi pot entrar.
- `RestrictAddressFamilies=AF_UNIX` i `IPAddressDeny=any`: el servidor no té cap xarxa.
- `ProtectSystem=strict` i `ProtectHome=tmpfs`: el sistema és de només lectura i `/home` és amagada. Només
  `/home/.osyr/models` (models baixats) es mostra, de només lectura (`BindReadOnlyPaths`).
- `DevicePolicy=closed` amb `DeviceAllow=char-drm rw`: cap dispositiu excepte els nodes de renderització de les targetes gràfiques, per si
  `GPU=on`.
- `Nice=5` i `OOMScoreAdjust=500`: l'agent i l'escriptori van primer, i si la memòria s'acaba el kernel atura el
  model, no els teus fitxers. El servei es reinicia per si mateix (`Restart=on-failure`). No s'arrenca en encendre l'ordinador (vegeu «El model de l'agent a demanda»).

## La guarda: osyr-llama-guard {#guard}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-guard}} és un programa Python sense dependències més enllà de la
biblioteca estàndard. Ningú més pot arribar a llama-server, de manera que cada programa (el xat, les ordres `osyr`, l'indexador de
documents) es connecta als sòcols de la guarda a `/run/osyr-llama-guard/`. Aquests sòcols tenen mode `0666`: qualsevol persona s'hi pot
connectar, la guarda decideix què pot fer. Systemd els crea i hi escolta
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.socket}}) i arrenca la guarda a la primera
connexió; un programa que es connecta abans que la guarda s'executi simplement l'espera.

La guarda té el seu propi sandbox ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.service}}): el mateix
compte, cap crida al sistema més enllà de les normals, `MemoryMax=512M`, cap capacitat. Llegeix peticions de tots els programes locals, de manera que
se li dona el mínim de poder possible.

El que fa per a cada petició (`Guard.route` i `Guard.take`, i `Server.handle` al voltant):

1. **Aprèn qui pregunta del kernel.** En un sòcol unix llegeix `SO_PEERCRED` (`peer_uid_unix`): el kernel diu
   el número d'usuari del programa que es connecta, i no es pot falsificar. L'antic port TCP `127.0.0.1:8083` continua
   obert en aquesta versió per a programes escrits abans de la v0.60; allà la guarda troba el propietari de la connexió a
   `/proc/net/tcp` (`peer_uid_tcp`), i rebutja root i els propietaris desconeguts. La unitat del sòcol diu que aquest port desapareix a
   la versió següent.
2. **Només deixa passar els camins que fa servir OSYR.** Les llistes són a `multiuser.py` (`GUARD_PATHS`, `GUARD_GET_PATHS`): `/completion`,
   `/v1/chat/completions`, `/tokenize`, `/props`, `/health`, `/slots`, `/apply-template`, `/v1/models`. Qualsevol altre és
   rebutjat. Els camins amb `%`, `//` o `/.` també es rebutgen.
3. **Tria ella mateixa la ranura.** El client només diu quina mena de petició és, a la capçalera `X-OSYR-Slot` (`chat` o
   `side`; `slot_for` a `multiuser.py`). La guarda posa `id_slot` i treu `id_slot`, `slot_id`, `n` i `n_cmpl`
   de la petició, de manera que un programa no pugui arribar a una altra ranura.
4. **Esborra una ranura quan canvia el seu usuari.** Si la persona que fa servir la ranura no és la que l'ha fet servir l'última vegada, la guarda
   esborra la ranura i envia la petició amb `cache_prompt` fals, de manera que el model llegeixi des de l'inici. Res del prompt d'A
   es reutilitza per a B, i el temps de resposta de B no diu res del text d'A. Una ranura es queda amb el seu últim usuari durant
   `SLOT_HOLD_SECONDS` (10) després d'una petició, de manera que peticions minúscules no la facin canviar tot el temps.
5. **Amaga el text de les ranures.** `GET /slots` el respon la guarda mateixa amb només `id` i `is_processing`
   (`slots_answer`).
6. **Limita el desat.** Una ranura només es pot desar o restaurar en un ordinador d'una sola persona, només en un fitxer amb el nom del
   número de qui crida (`prefix-u<uid>-<hash>.bin` i, a la v0.72.0, `head-u<uid>-<hash>.bin`; `slot_file_ok`), i només si qui crida ha fet servir la ranura l'última.
7. **Posa límits.** `MAX_CONNECTIONS` és 64 i `MAX_PER_UID` és 16, de manera que una persona no pugui ocupar totes les connexions.
   Una petició ha d'arribar dins de `REQUEST_SECONDS` (60), un cos pot ser com a màxim de `MAX_BODY` (48 MB), i un client que
   deixa de llegir durant `SEND_SECONDS` (30) es descarta; la connexió a llama-server es tanca, cosa que atura la feina al
   seu proper lot.
8. **Escriu una línia al diari** per petició: el número d'usuari, el mètode, el camí i el resultat. Mai el contingut.
   Les peticions `/health` i `/slots` reeixides, que els programes demanen sovint, no s'escriuen (`QUIET`).

:::why
La guarda existeix perquè el punt feble no és el model sinó el servidor web que l'acompanya, que no es va fer per
distingir persones. Fer llama-server privat i posar-hi al davant un programa petit i estricte manté la regla en codi que
OSYR posseeix: el kernel diu qui pregunta, i la guarda decideix. La guarda també continua funcionant si llama-server se substitueix
per una versió més nova.
:::

Com hi arriben els clients: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/llamaclient.py}} dona als programes l'URL
`http://llama.osyr-guard`, un nom que mai no es resol. Un petit gestor d'urllib (`GuardHandler`) envia qualsevol petició per a
aquest nom al sòcol unix de la guarda en lloc de la xarxa, de manera que el codi que construeix peticions HTTP normals no ha hagut de
canviar. `urlopen(..., kind="chat")` afegeix la capçalera de ranura.

## Els prompts desats {#saved-prompts}

Els fitxers a què apunta `--slot-save-path` són els estats desats del prompt fix del xat. Viuen a
`/var/cache/osyr-llama/slots`, a la carpeta de memòria cau pròpia del compte del model, i només mentre l'ordinador té una persona.

- **Noms.** `warmup.slot_name` fa `prefix-u<uid>-<16 hex>.bin`: el número del compte, després un hash del fitxer del model
  (nom i mida), la compilació de llama.cpp i el prompt. Un model nou, una compilació nova o un prompt canviat dona un nom nou, de manera que
  mai no es carrega un estat vell per a una cosa que no és. llama-server accepta un nom de fitxer sense camí en una sola carpeta, així que el número és
  al nom, no en una carpeta. A la v0.72.0 existeix un segon tipus, `head-u<uid>-<hash>.bin`,
  l'inici del prompt abans de la primera eina d'aplicació; el costat del xat és a [[assistant#saved-states]].
- **Què es conserva.** A cada arrencada, `osyr-llama` llista els fitxers `.bin`, els més nous primer, i elimina tots menys els 3 més nous de
  cada grup (el grup és el nom sense el hash: `prefix-u<uid>`, `head-u<uid>`, i `prefix` per als noms vells sense
  número). Els prompts sencers i els caps es compten per separat, de manera que una allau d'un no expulsi mai l'altre.
- **Qui ho pot demanar.** La guarda accepta un `save` o `restore` només per a un nom que `multiuser.slot_file_ok` diu que és el
  de qui crida: `SLOT_FILE_RE` permet `prefix` o `head`, després `-u<uid>-`, 16 dígits hexadecimals i `.bin`.
- **Les actualitzacions ho porten.** Una imatge de sistema nova començaria altrament sense cap prompt desat, i llegir-lo pot trigar minuts en
  un portàtil lent. `image.carry_llama_slot` copia el prefix més nou i després, només si el prefix ha anat, el cap més nou
  a la ranura nova ([[updates#migrate]]).

:::note
**El pegat** (v0.72.0). llama-server conserva *punts de control del context* per a una ranura:
còpies de la seva memòria al final de prompts anteriors. Tal com s'envia, els conservava quan el prompt de la ranura es reemplaçava per
`/slots/N?action=restore`, per una restauració fallida (la ranura es buida) o per un esborrat. Una petició posterior els tokens de la qual coincidissin amb el prompt nou
més enllà d'un punt de control vell podia carregar la memòria de la seqüència que la ranura tenia abans. El pegat
{{dir:board/osyr/patches/llama-cpp}} (`0001-server-checkpoints-cleared-with-prompt.patch`, tres línies afegides
`prompt.checkpoints.clear()` a `tools/server/server-context.cpp`) fa que els punts de control se'n vagin amb el prompt. `external.mk`
l'aplica després de desempaquetar el codi font (`LLAMA_CPP_POST_PATCH_HOOKS`, [[build-and-image#externalmk]]). El xat restaura prompts desats
a la seva ranura tot el temps, així que ho necessita.
:::

## El model de l'agent a demanda {#on-demand}

El llama-server de l'agent **no s'arrenca en encendre l'ordinador**, i no té un temporitzador d'inactivitat propi (el «s'atura als 10 min sense ús» de `llama.conf` parla del servidor de visió). Amb un proveïdor extern triat, mantindria carregat un model de 2 GB per a res. Tres peces petites el carreguen quan alguna cosa el necessita i el deixen anar després.

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-wake}} és un programa que només fa això: respon a cada connexió amb una línia, `ready`, quan llama-server contesta a `/health`, i després manté la connexió. Funciona mentre hi hagi alguna connexió oberta i acaba 600 segons després que es tanqui l'última (`Waker.idle`). Qui sosté la connexió i envia `R` abans de tancar diu que ha acabat, i si era l'últim, el programa acaba passats almenys 60 segons (`MIN_KEEP`), de manera que el model s'arrenca com a molt una vegada per minut, sigui com sigui que els programes es connectin i deixin anar. Un compte pot sostenir com a molt 8 connexions (`MAX_PER_UID`, llegida amb `SO_PEERCRED`); el compte del propi model, la guàrdia, n'està exempt. Si el programa està acabant just quan la guàrdia es connecta, no respon res: la guàrdia ho prova una vegada més i després rebutja la petició amb 503 en lloc d'enviar-la a un model que s'atura.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-wake.socket}} escolta a `/run/osyr-llama-guard/wake.sock`. El seu servei (`osyr-llama-wake.service`) té `Wants=osyr-llama.service`, mentre que `osyr-llama.service` té `StopWhenUnneeded=yes` i cap secció `[Install]`: el model funciona exactament mentre funciona el programa de desvetllament.
- Qui es connecta: la guàrdia (`--wake`, `wake_model`), una vegada per cada petició que necessita el model, i manté la connexió fins que acaba la resposta; i, amb el model local com a proveïdor triat, el xat (`hold_model` a `osyr-chat`) i la barra d'estat (`model_hold` a `osyr-status`) mitjançant `llamaclient.hold()`. La barra deixa anar la connexió quan el proveïdor passa a ser un d'extern, i aleshores el model s'atura.

El que no el desperta: `GET /slots` i `GET /health` amb la capçalera `X-OSYR-Poll` (`urlopen(..., poll=True)`, que fa servir la barra). Es contesten amb 502 mentre el model no funciona i mai sostenen una connexió amb el programa de desvetllament, de manera que un programa que només mira el model no el pot mantenir carregat. Des de la v0.73.0 el mateix val per a llistar els proveïdors: `osyr ai list` i `osyr ai status` només pregunten el nom al model local quan és el proveïdor triat o ja funciona, i l'autoprova del diagnòstic també només mira (el comentari de `llama.conf` enumera les excepcions que el carreguen a propòsit: el traspàs al segon model, la visió sota demanda, `osyr ai advise` i el recurs quan no s'arriba al proveïdor de fora). Una tasca que s'ha de quedar en aquest ordinador (llegir una pantalla amb el model local, `osyr ai advise`) simplement el crida: la guàrdia el desperta i 10 minuts després de l'últim ús desapareix. `osyr ai local use` i el perfil de bateria reinicien el model només si està funcionant (`try-restart`; `power.llama_busy` retorna `None`), de manera que un model aturat no s'arrenca per a un canvi; llegeix els ajustos nous quan es carregui de nou.

:::why
Els servidors de visió i d'embeddings ja s'aturaven sols, amb la seva guàrdia esperant que no hi hagués connexions. El model de l'agent no podia, perquè la barra i el xat el consulten tot el temps i la seva guàrdia sempre hi és. Separar «algú l'està fent servir» (una connexió sostinguda) d'«algú només el mira» (un sondeig) és el que permet que s'aturi.
:::

## Els servidors de visió i d'embeddings {#others}

Dos servidors més petits s'executen només quan cal. Tots dos segueixen el mateix patró: un sòcol a `/run/osyr-llama-guard/` en què
escolta systemd, un procés de guarda amb un rol, i un servidor al darrere en un sòcol privat. Quan no hi ha hagut connexions durant
una estona, la guarda surt i el servidor s'atura amb ella (`StopWhenUnneeded=yes`), alliberant la memòria.

| | Visió | Embeddings |
| --- | --- | --- |
| Fet servir per | `/look` i `osyr ai look`: el model llegeix una captura de pantalla | la cerca de documents (`osyr files search`) i el seu indexador |
| Arrencat per | `osyr-llama vision` | `osyr-llama embed` |
| Unitats | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision.service}}, el seu servei intermediari i el sòcol | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed.service}}, el seu servei intermediari i el sòcol |
| Model | el model de l'agent més el seu projector | el primer `.gguf` a `/usr/share/osyr/models/embed` |
| Rol de la guarda | `--role vision`, surt després de 600 s inactiu | `--role embed`, surt després de 300 s inactiu |
| Camins que deixa passar | `/completion`, `/v1/chat/completions`, `/health`, `/props` | `/v1/embeddings`, `/embeddings`, `/embedding`, `/tokenize`, `/health` |
| Ranures | una, context 8192 | cap; quatre passatges alhora, 2 fils, mai la targeta gràfica |

El servidor de visió existeix perquè el servidor de l'agent es pugui mantenir petit. Amb `VISION=ondemand` (el valor per defecte) el servidor de l'agent
s'executa sense el projector; el servidor de visió el carrega només quan es fa servir `/look`. Tots dos comparteixen el fitxer del model a la
memòria (es llegeix amb `mmap`), de manera que el segon només afegeix el projector. El servei de visió espera fins que el servidor
respon `/health` abans que compti com a arrencat (`ExecStartPost`), de manera que la guarda no passi una petició a un servidor que
encara s'està carregant.

El servidor d'embeddings converteix text en vectors (llistes de números que són pròxims per a textos de significat semblant), que
és com la cerca de documents troba passatges. S'executa amb la prioritat més baixa (`Nice=19`, planificació inactiva), de manera que indexar en
segon pla no alenteixi mai la persona ni l'agent, i té una espera d'arrencada llarga (300 s) perquè en un processador ocupat
pot trigar minuts a carregar-se. La seva guarda no esborra ni tria ranures: no té estat, i compartir-lo és intencionat.

## Triar i baixar un model: osyr ai local {#models}

La imatge porta un model petit. Un de més gran no cap a la partició del sistema, de manera que els models baixats viuen a
`/home/.osyr/models`, que també sobreviu a les actualitzacions d'imatge. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py}}
és l'ordre `osyr ai local`:

| Ordre | Què fa |
| --- | --- |
| `list` | el model de la imatge (anomenat `small`) i el que es pot baixar; `*` marca el que s'està fent servir |
| `get <id>` | baixa un model (només administrador) |
| `use <id>` | escriu `MODEL` i `MMPROJ` a `llama.conf` i reinicia el servei (només administrador) |
| `remove <id>` | esborra un model baixat que no s'està fent servir |

La llista de models baixables és la taula `CATALOG`: avui una entrada, `large` (un model Qwen de 35.000 milions de paràmetres,
uns 23 GB). Cada fitxer té la seva adreça, mida i `sha256`; l'adreça es fixa a una revisió perquè el fitxer no pugui
canviar sota la suma de verificació. `ram_gb` és la memòria a partir de la qual s'ofereix el model.

`get` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#get}}) comprova primer l'espai lliure, després demana
confirmació (un testimoni `--confirm download-<id>`, de manera que l'assistent no pugui començar una baixada de 23 GB sense que una persona
hi estigui d'acord). `fetch` baixa a un fitxer `.part`, el reprèn amb una petició `Range` si la connexió cau (8 intents)
i compara el `sha256` abans de reanomenar el fitxer. Una suma de verificació errònia esborra el fitxer (`MODEL_BAD_CHECKSUM`). `use`
rebutja un model que necessita més memòria que la que té l'ordinador, tret que es doni `--force` (`MODEL_TOO_BIG`).

## Targeta gràfica i consell {#gpu}

`osyr ai gpu on` (`gpu_set` a `models.py`) prova la targeta gràfica i només la conserva si és més ràpida:

1. Llista les targetes que llama-server pot fer servir (`gpu_devices`, de `llama-server --list-devices`; AMD i Intel amb
   Vulkan).
2. Agafa la velocitat desada del processador, o la mesura.
3. Escriu `GPU=on`, reinicia el model i l'espera (`wait_ready`).
4. Torna a mesurar. Si la targeta no és més ràpida per a una petició simple (`GPU_SLOWER`), o el model no arrenca,
   torna al processador. `--keep` anul·la el primer cas.

Des de la v0.73.0 una mesura que troba un model encara carregant-se no es pren com una fallada de la targeta:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#measure_when_ready}} tracta un 502, un 503 o una connexió
rebutjada o tancada com a «encara carregant», espera que el model respongui a `/health` (fins a 300 segons) i torna a
mesurar, tres intents en total. `osyr ai gpu off`, i el camí de tornada al processador, esperen que el model es torni a
carregar només quan funcionava abans (`is_loaded`), de manera que un model aturat no s'arrenca per no res; el `/gpu` del
xat també espera abans de la pregunta següent ([[assistant#slash]]).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/advise.py}} és `osyr ai advise`. `machine` llegeix la memòria, les
marques del processador (AVX2) i les targetes. `measure` envia una petició d'uns 200 tokens mitjançant la guarda a la ranura
lateral i llegeix la velocitat de lectura i d'escriptura dels temps del mateix llama-server. `request_seconds` converteix les velocitats
en l'espera d'«una petició simple» (350 tokens llegits, 100 escrits); fins a `FAST` (15 s) és còmode i passat
`SLOW` (30 s) es recomana un model en una altra màquina. La funció `advise` és pura: pren la màquina i la
velocitat i retorna les opcions (el model petit, el gran, un model en una altra màquina) i la recomanada;
no es canvia res, la persona tria. La velocitat mesurada es desa a l'`ai-speed.json` de la persona, i la lectura anticipada del xat
([[assistant]]) la fa servir.

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-gpu-probe}} és una altra cosa: pregunta si la **pantalla** té un
controlador 3D real (`osyr-session` el crida abans d'arrencar [[glossary#sway|sway]], vegeu [[login-and-session]]), de manera que sway no acabi
dibuixant amb el processador que el model necessita. No toca el servidor del model.

## Què protegeix això, i què no {#limits}

- Evita que els prompts d'una persona arribin a una altra: mitjançant el propietari de la ranura i l'esborrat, el sòcol privat, el text
  de `/slots` amagat i els noms dels prompts desats per persona.
- No amaga que el model està ocupat: `is_processing` es mostra, i la petició d'una altra persona espera la
  ranura.
- Fins que el port antic desaparegui, qualsevol programa encara es pot connectar a `127.0.0.1:8083`; la guarda encara el distingeix pel
  número d'usuari, però és una porta més feble que el sòcol unix.
