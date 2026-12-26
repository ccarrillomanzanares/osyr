---
id: the-box
title: La caixa: programes que no són a OSYR
short: La caixa
summary: Per què el sistema no té gestor de paquets, com osyr box manté un contenidor Debian per persona per a tota la resta, i com osyr app obre programes i hi escriu.
commit: 5b8e5043
---

## Per què existeix aquesta peça {#why}

El sistema d'OSYR **se substitueix sencer** amb una actualització ([[updates]]): els fitxers del sistema en marxa són una imatge, no
una cosa que una persona edita paquet a paquet. Per això OSYR no té gestor de paquets (ni `apt` ni `dnf`). [[glossary#buildroot|Buildroot]], l'
eina que construeix la imatge ([[build-and-image]]), no fa paquets binaris en absolut.

La gent vol tanmateix més programes: un reproductor de vídeo, una eina de dibuix, un mòdul de Python per a un script. La resposta d'OSYR és
**la caixa**: un contenidor amb Debian stable a dins, on els programes s'instal·len amb el gestor de paquets propi de Debian.
Un **contenidor** és un conjunt de processos que veuen la seva pròpia còpia dels fitxers del sistema mentre comparteixen el
kernel de l'ordinador. El programa que l'executa és **podman**, que treballa com la persona, sense root.

Hi ha una caixa per persona. Es fa la primera vegada que s'instal·la alguna cosa. Viu a la carpeta pròpia de la persona
(`~/.local/share/containers`), de manera que una actualització del sistema no la toca. `box.py` no fa res sobre xifratge per si mateix:
en un disc instal·lat la caixa és simplement dins de la carpeta personal xifrada de la persona ([[people-and-homes]]); al llapis USB,
la carpeta personal del qual no és xifrada, la caixa tampoc.

:::why
La caixa manté net el sistema, primer de tot. Un programa de la caixa s'executa com la persona, veu els fitxers de la
persona, mostra finestres i reprodueix so, i pot llegir i canviar els documents (la capçalera del fitxer ho diu). El que
*no* veu són les carpetes que contenen claus i contrasenyes, l'estat propi d'OSYR i els sòcols propis de la sessió, amb
els quals podria actuar fora de la caixa, com mostra la secció següent.
:::

Tres fitxers fan la peça:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}: la caixa mateixa, i `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}: `osyr app list|run|stop`, obrir programes (també els propis d'OSYR).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}}: `osyr app type` i `osyr app key`, el teclat d'un programa obert.

Els tres són ordres del programa únic `osyr` ([[osyr-cli]]) i responen amb la mateixa forma de resultat.

## El que la caixa veu i el que no {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} construeix la caixa amb un sol `podman create`;
el que veu és la llista de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view_args}}:

- la carpeta personal de la persona, al mateix camí (`-v $HOME:$HOME`);
- en lloc de la carpeta d'execució de la sessió (`$XDG_RUNTIME_DIR`), **una carpeta pròpia** (`VIEW`, secció següent);
- `/etc/localtime`, de només lectura; `/dev/dri` (gràfics) si existeix; i la carpeta dels sòcols X11 (`X11_DIR`,
  `/tmp/.X11-unix`) perquè els programes que només parlen X11 puguin arribar a l'Xwayland de la sessió.

**Amagada** n'és la llista `HIDDEN` de `box.py`, que ve de `HIDDEN_DIRS` a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}: `.ssh`, `.gnupg`, `.password-store`, els clauers,
els ajustos, converses i registres d'OSYR, els registres de Falken, l'emmagatzematge propi de la caixa, els ajustos propis de podman
(`~/.config/containers`) i les carpetes on l'altre navegador troba programes per executar o carregar (`BROWSER_CODE_DIRS`: `~/.mozilla/native-messaging-hosts` i les seves parentes, [[the-box#other-browser]]). Cadascuna es cobreix amb una carpeta
buida a la memòria (`COVER`, un petit `tmpfs` muntat amb `notmpcopyup`, de manera que el que hi ha a sota no es copia a dins). `~/osyr-keys`, carpeta de claus per al shell i les eines de fitxers, és l'única que la caixa no cobreix.

Dos detalls fan que la coberta aguanti:

1. Cada carpeta amagada es **fa abans de la caixa**, privada, de manera que una carpeta que aparegui més tard també quedi coberta.
2. Cada carpeta *per damunt* d'una d'amagada (`~/.config` per damunt de `~/.config/osyr`) es munta sobre si mateixa
   (`folders_above_hidden`), perquè un punt de muntatge no es pot reanomenar. Sense això, un programa podria reanomenar `~/.config`
   i fer un `.config/osyr` nou que l'assistent llegiria llavors.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} ho rebutja (`BOX_BAD_FOLDER`) quan una d'aquestes
carpetes és un enllaç, un fitxer o no és de la persona: el motor posaria la coberta on apunta l'enllaç i deixaria el
nom real lliure.

:::note
Les variables de la caixa es construeixen de zero (`env_args`; `podman exec` no passa cap de les de qui crida): la pantalla, el
servidor de so, la llengua. No hi ha `SWAYSOCK` ni sòcol d'agent; el bus de la sessió s'apaga pel seu nom
(`DBUS_SESSION_BUS_ADDRESS=disabled:`), de manera que els avisos d'escriptori dels programes de la caixa no es mostren; `WAYLAND_DISPLAY` es
posa només quan existeix el sòcol aïllat; git a la caixa guarda els seus ajustos a `~/.config/osyr-box/gitconfig`
(`GIT_CONFIG_GLOBAL`). A dins és la identitat de l'usuari (`--userns=keep-id`).
:::

### La carpeta de la sessió: una llista permesa {#view}

La carpeta d'execució de la sessió conté el bus de la sessió, el sòcol del gestor d'usuari, el sòcol de control de sway, els
sòcols de PipeWire i els fitxers propis d'OSYR (la bústia de veu entre ells). Un programa que els pogués arribar podria arrencar programes fora de la
caixa. Per això, des del layout 4, la caixa rep `$XDG_RUNTIME_DIR/osyr-box`, muntada on és la carpeta de la sessió, i
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view}} només hi posa dues coses cada vegada que la caixa arrenca
(després de buidar-la):

- `pulse/native`, un enllaç dur al sòcol del servidor de so **propi** de la caixa (més avall), mai el de la sessió;
- `wayland-0`, un enllaç dur a un sòcol Wayland que sway tracta com a **aïllat**.

Res del que aparegui més tard a la carpeta de la sessió no es veu des de la caixa. `box.py` només toca la carpeta mitjançant
carpetes obertes sense seguir enllaços, perquè els programes de la caixa hi poden escriure.

El sòcol aïllat el fa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wlsec.py#sandboxed_socket}}, unes poques
línies de Python que parlen directament el protocol de fil de Wayland: demanen a sway, mitjançant el protocol
`wp_security_context_manager_v1`, un sòcol d'escolta els clients del qual queden marcats com a aïllats (motor
`org.osyr.box`, id d'aplicació `osyr-box`). Llavors sway amaga a aquests programes els protocols privilegiats: escriure o apuntar
en nom de la persona, copiar la pantalla, llegir el porta-retalls sense tenir el focus, la llista de totes les finestres, els panells per damunt de
tot, la pantalla de bloqueig. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#wayland_listener}} fa un d'aquests
sòcols per cada sway (pel número de procés de sway), a la carpeta pròpia d'OSYR, i el reutilitza. Quan sway ho rebutja, la caixa no rep cap
sòcol Wayland i els seus programes cauen en X11.

### El so: un servidor propi {#sound}

El sòcol PulseAudio de la sessió (que serveix `pipewire-pulse`) carrega qualsevol mòdul que un client demani, i un mòdul s'executa
fora de la caixa. Per això el `pulse/native` de la caixa és el sòcol de
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-pulse.service}}, una unitat d'usuari que `box.py` arrenca quan cal
(mai activada). No carrega cap mòdul que un client demani (`pulse.allow-module-loading = false`), només llegeix els
ajustos de la imatge (`PIPEWIRE_CONFIG_DIR=/usr/share/pipewire`) i reprodueix al mateix graf de so. Quan no pot arrencar, la caixa
no té so, mai el sòcol de la sessió.

Una constant, `MICROPHONE` a `box.py` (`False` des de la v0.71.0, decisió del propietari: els programes de la caixa reprodueixen so però no poden gravar; cap ordre no l'activa: el que obre el micròfon és un permís per a un programa, més avall), tria el seu fitxer d'ajustos:
{{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse-mic.conf}} (so de sortida i d'entrada) o
{{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse.conf}}, els clients del qual arriben amb accés `osyr-box`;
el guió de WirePlumber {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/scripts/client/osyr-box-access.lua}}
(carregat per {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/wireplumber.conf.d/50-osyr-box.conf}}) els dona llavors
cap node de captura. El mateix WirePlumber només llegeix els ajustos i guions de la imatge
({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/wireplumber.service.d/osyr-config.conf}}), de manera que un fitxer a la carpeta personal
no pot tornar la captura. L'elecció s'escriu a `$XDG_RUNTIME_DIR/osyr/box-pulse.env`, que la caixa no veu; quan aquest fitxer anomena l'altre (una sessió iniciada amb l'interruptor al revés), el servidor es torna a iniciar.

*Nou a la v0.72.0: el paràgraf següent.* Un programa tanmateix pot rebre el
micròfon, per un segon servidor de so que no és el de la caixa: vegeu «El terminal de la persona, la càmera i el micròfon»
([[the-box#terminal]]).

### Fitxers que executa la sessió: de només lectura {#session-files}

Un programa de la caixa escriu a la carpeta personal com la persona, i alguns fitxers de la carpeta personal s'executen fora de la caixa més tard: per
bash, sway, el gestor d'usuari, el servidor de so, git. Aquests llocs són llistats a `zones.py` (`SESSION_FILES`,
`SESSION_DIRS`: `.bashrc`, `.profile`, `.config/sway`, `.config/systemd`, `.config/autostart`, `.config/pipewire`,
`.gitconfig` i més) i `view_args` munta cadascun sobre si mateix de **només lectura** a la caixa.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#session_places}} en fa primer un de sol si falta, perquè el muntatge tingui
un lloc: buit, tret de `.bash_profile` i `.inputrc`, fets amb el que bash i readline llegirien sense ells
(`MADE_CONTENT`). Un enllaç allà atura la caixa amb `BOX_BAD_FOLDER`. `~/.local/bin` i `~/.local/lib` queden escrivibles
a propòsit: res de la sessió s'hi executa.

### Els ajustos de podman {#podman}

Sense ajuda, podman també llegeix ajustos de `~/.config/containers`, on un fitxer podria donar al contenidor següent
un ganxo que s'executi fora d'ell o muntar-hi qualsevol carpeta. Cada crida de podman d'OSYR s'executa amb
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#podman_env}}: `CONTAINERS_CONF`, `CONTAINERS_STORAGE_CONF`
i `REGISTRY_AUTH_FILE` apunten als fitxers de la imatge a {{dir:board/osyr/rootfs-overlay/usr/share/containers/osyr}}, i
les variables que enviarien podman a una altra banda s'eliminen (`PODMAN_ENV_DROP`). El que les variables no poden tancar es tanca
amagant `~/.config/containers` a la caixa. El
{{file:board/osyr/rootfs-overlay/usr/share/containers/osyr/containers.conf}} fixat també diu a la xarxa de la caixa (pasta)
que no hi mapi l'adreça pròpia de l'ordinador (`--map-guest-addr none`). Una carpeta que allà no sigui buida
es nota una vegada per arrencada al registre (`BOX_PODMAN_CONFIG_IGNORED`).

### El número de disposició {#layout}

El que amaga la caixa pot canviar entre versions d'OSYR. La caixa porta una etiqueta, `osyr.box.layout`, i `box.py` té
`LAYOUT` (ara 4: el layout 3 va afegir les carpetes de l'altre navegador, el layout 4 la carpeta d'execució pròpia de la caixa i els
fitxers de sessió de només lectura). No es pot afegir un muntatge a una caixa que ja existeix, de manera que quan l'etiqueta és inferior a `LAYOUT`, la propera
ordre que fa servir la caixa la torna a fer amb {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#remake}},
conservant-ne els programes (`ensure`). Una caixa que només no té la carpeta X11 no es torna a fer per si mateixa: `osyr box status`
i `osyr app run` apunten a `osyr box upgrade`, que la refà a mà.

Una caixa rep el seu lloc quan s'acaba la memòria en el moment de fer-la (`--oom-score-adj=700`, [[login-and-session#memory]]). El layout 3 va arribar a la mateixa versió, de manera que una caixa més antiga que es refà sola també rep aquest lloc. Una caixa de layout 3 feta sense ell (només d'una compilació entre tots dos canvis) mai no es refà en silenci: `memory_place` llegeix el valor amb `podman inspect`, i l'arrencada de la caixa i `osyr box status` diuen que `osyr box upgrade` la refà.

## Refer la caixa, amb seguretat {#remake}

`remake` és la part curosa de `box.py`:

1. Mira primer tot el que pot rebutjar (una caixa vella sobrant, `BOX_UPGRADE_LEFTOVER`; les carpetes; l'espai
   lliure, aproximadament la mida de la caixa més `MIN_FREE_MB`) de manera que no s'aturi res per a una refeta que no pot acabar bé.
2. Atura la caixa i la desa com a imatge (`podman commit`, nom `KEEP_IMAGE`).
3. Construeix la caixa nova a partir d'aquesta imatge amb un altre nom (`NEW`, `osyr-box-new`) i l'arrenca.
4. Només llavors canvien els noms: la caixa vella esdevé `OLD`, la nova pren el nom, la vella s'esborra.

Si res l'atura (un error, Ctrl+C, el límit de temps del xat), la caixa vella es torna a posar amb el seu nom. Una ordre que
mor sense tenir l'oportunitat de fer-ho la neteja la següent
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#settle}} i `tidy`), de manera que a ningú no se li digui «no hi ha caixa» mentre els
programes són en una de sobrant. Un fitxer de bloqueig (`remake.lock`, `remake_lock`) permet una sola refeta alhora; una altra ordre
rep `BOX_BUSY`. Una refeta es rebutja, sense aturar res, mentre un programa de la caixa s'executa (`BOX_PROGRAMS_OPEN`,
anomenant-los) o té la càmera (`BOX_CAMERA_IN_USE`) o el micròfon (`BOX_MICROPHONE_IN_USE`, v0.72.0). `osyr box upgrade` ho fa a mà.

## Les ordres d'`osyr box` {#box-commands}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#register}} les llista:

| Ordre | Què fa |
| --- | --- |
| `osyr box status` | si la caixa existeix i funciona, què hi ha instal·lat, espai lliure |
| `osyr box install NOM...` | fa la caixa si cal, després `apt-get install` a dins |
| `osyr box remove NOM...` | `apt-get remove --autoremove`; només el que s'ha instal·lat amb `install` |
| `osyr box search PARAULES...` | `apt-cache search`, els paquets de biblioteques i `-dev` ordenats al final |
| `osyr box list` | els programes demanats, i les aplicacions trobades a la caixa |
| `osyr box run ORDRE...` | executa una ordre a la caixa (límit de temps per defecte 120 s, `--timeout`) |
| `osyr box shell [CARPETA]` | un terminal dins de la caixa, només per a la persona (secció següent) |
| `osyr box term PROGRAMA...` | un programa de la caixa amb un terminal, només per a la persona; `--camera` li dona la càmera, `--microphone` el micròfon (v0.72.0); `--camera --microphone` tots dos en un contenidor (calen els dos permisos) |
| `osyr box camera [allow\|forget PROGRAMA [FITXER]]` | quins programes de la caixa poden fer servir la càmera, només per a la persona |
| `osyr box microphone [allow\|forget PROGRAMA [FITXER]]` | quins programes de la caixa poden fer servir el micròfon, només per a la persona (v0.72.0) |
| `osyr box repair-home CAMÍ...` | fitxers de la carpeta personal que un programa de la caixa va donar a un altre propietari, tornats a la persona |
| `osyr box update` | `apt-get upgrade` a la caixa; la seva pista diu que no és l'actualització d'OSYR |
| `osyr box upgrade` | torna a fer una caixa més antiga, conservant-ne els programes |
| `osyr box convert FITXER --to FORMAT` | converteix un document amb LibreOffice (secció següent) |
| `osyr box reset` | esborra la caixa i els seus programes, mai els fitxers de la persona; pregunta primer |

Alguns detalls que val la pena conèixer:

- **Els noms són arguments, mai text de shell.** El nom d'un programa ha de coincidir del tot amb `PACKAGE` (lletres minúscules, dígits,
  `+`, `.`, `-`) i una paraula de cerca amb `SEARCH_WORD`; `check_names` rebutja els altres amb `BOX_BAD_NAME`. Es passen un
  per un a `apt-get` mitjançant `root(...)`. A dins de la caixa, l'única línia de shell que queda és un bucle fix sense cap paraula de
  fora (`refresh_apps`).
- **«root» a la caixa no és root de l'ordinador.** `root()` executa `podman exec --user 0`, un administrador només dins del
  contenidor.
- **Les llistes de paquets** es tornen a baixar quan tenen més d'un dia (`LISTS_MAX_AGE`); no s'instal·la res per sota de
  `MIN_FREE_MB` (500 MB) lliures.
- **L'estat** és a `~/.local/share/osyr/box/`: `installed.json` (el que s'ha demanat, no les dependències),
  `apps.json` (les aplicacions trobades, vegeu més avall), `lists`, `remake.lock`, i `run.out`/`run.err`.
- **Noms que la gent diu i no són els de Debian.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#resolve}} s'executa abans d'`apt-get`. Un nom que no és un paquet de Debian (`is_package`, un `apt-cache show`) però és a la taula revisada {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box_names.json}} (25 noms, per exemple `firefox` per a `firefox-esr`, `python` per a `python3`, `node` per a `nodejs`) se substitueix pel paquet que dona la taula. La caixa ho diu mentre treballa (`firefox: installing Debian's firefox-esr`), el resultat ho llista a `chosen` i `installed.json` guarda el nom del paquet. `well_known` torna a llegir la taula com a dades: es descarta una entrada el nom o el destí de la qual no sigui un nom de paquet vàlid. Si el destí tampoc no és al Debian de la caixa, la resposta és `BOX_NO_SUCH_PROGRAM` amb `debian_name` i la nota de la taula (per a `telegram`, que Debian 13 no porta `telegram-desktop` i que la versió web funciona al navegador). Un nom que ja és un paquet no se substitueix mai.
- **Els errors porten una pista per al model**: `install` d'un nom desconegut retorna `BOX_NO_SUCH_PROGRAM`. El seu text llista fins a cinc noms propers (`similar`, amb `apt-cache search --names-only` per al nom i després les seves dues parts més llargues, amb les biblioteques, els `-dev` i similars al final; també a `data.similar`) i diu que facis servir «osyr box search»; un mòdul de Python que falta a `run` suggereix `python3-<nom>` (en aquest camí no hi ha `pip`).
- **`box run` i les finestres.** Executa l'ordre amb fitxers per a la sortida, no canonades, i mentre s'executa vigila les finestres de
  [[glossary#sway|sway]] ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#new_windows}}). Si apareix una finestra de la caixa,
  l'ordre es deixa en marxa en una àrea de treball pròpia i el resultat diu `running`; si no, espera
  el final. La sortida que es dona al model es talla a `OUT_MAX`.
- **Les ordres de lectura no creen mai la caixa.** `search` sense caixa diu `BOX_NOT_CREATED` i explica com instal·lar.

### El terminal de la persona, la càmera i el micròfon {#terminal}

`osyr box shell` i `osyr box term` obren la caixa al terminal propi de la persona: `shell` executa bash amb el prompt
`(box)` i les tecles de desfer i refer d'OSYR (Ctrl+Z, Ctrl+Y, [[desktop#editkeys]]; `shell_rc` n'envia el text, perquè la caixa no veu
el fitxer), `term` executa un programa (per exemple una eina d'ordres que vol un terminal). Tots dos fan servir
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#terminal_session}} (`podman exec -it`, en una carpeta dins de la
carpeta personal) i tots dos es **rebutgen a l'assistent**: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#person_only}}
respon `USER_ONLY` quan l'entrada no és un terminal o la variable del xat `OSYR_CHAT_SESSION` és definida.

La caixa mateixa no té mai la càmera. La persona la pot donar a **un sol programa**: `osyr box camera allow PROGRAMA`
n'anota el fitxer al qual es resol dins de la caixa (per a un intèrpret com `python3`, el fitxer del guió, mai l'intèrpret
sol) a `camera.json`, un fitxer que la caixa no veu; llavors `osyr box term --camera PROGRAMA` l'arrenca.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} l'executa en un segon contenidor de vida curta
(`osyr-box-camera`) sobre els fitxers propis de la caixa, de només lectura, sense xarxa, amb la carpeta personal de només lectura excepte la carpeta on
es va arrencar (`camera_writable`), una carpeta d'execució pròpia i només la càmera triada, com a `/dev/video0`. Un a la
vegada (un bloqueig). Un avís d'escriptori diu quan comença i acaba, la barra mostra `● CAM` i `camera.log` rep una línia als
dos extrems. Quan el programa ha acabat, `box.py` busca qualsevol procés de la persona que encara tingui la càmera oberta
(`camera.holders`, pel dispositiu mateix) i ho diu en un avís que es queda (`BOX_CAMERA_STILL_IN_USE`).

**El micròfon, de la mateixa manera** (*nou a la v0.72.0*). El servidor de so
propi de la caixa no pot gravar (`MICROPHONE = False`) i no sap distingir els programes dels seus clients, de manera que un permís
«per a un programa» no es podria mantenir dins la caixa. Per això el permís és per a un programa iniciat a part.
`osyr box microphone allow PROGRAMA` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_allow}}) escriu el
programa, o per a un intèrpret el fitxer del guió, a `microphone.json` (0600, amagat a la caixa); `forget` el torna a treure,
i `osyr box microphone` sol els llista. Tots dos són només de la persona
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#microphone_refused}}: `USER_ONLY` per a l'assistent o sense
terminal, i el xat rebutja l'ordre abans d'executar-la). Llavors `osyr box term --microphone PROGRAMA` crida
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_session}}. Construeix el tipus de contenidor de la càmera
(`osyr-box-mic`: els fitxers de la caixa de només lectura, sense xarxa, la carpeta personal de només lectura excepte la carpeta on
es va arrencar, un a la vegada per un bloqueig, sense càmera) amb una vista pròpia de la carpeta
d'execució de la sessió (`VIEW_MIC`, feta per `camera_view(..., mic=True)`). El `pulse/native` de la vista és el sòcol de
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-mic-pulse.service}}, un segon servidor de so iniciat per a
l'execució i aturat quan el programa acaba. Els seus ajustos
({{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-mic-pulse.conf}}) no carreguen cap mòdul que un client demani i fan que
els seus clients arribin amb accés `osyr-box-mic`; el guió de WirePlumber `osyr-box-access.lua` els dona els micròfons
reals (un node de captura d'una targeta de so o d'un dispositiu Bluetooth) i amaga tots els altres nodes de captura, també un de virtual o
poc clar. Aquest sòcol només és enllaçat a la vista d'aquell contenidor i enlloc més, de manera que els programes de la caixa
no hi tenen mai cap camí. Un avís diu quan es dona el micròfon i quan torna, `microphone.log` rep una línia a
cada extrem (programa i hores, mai el que s'ha sentit), i `osyr box status` diu qui el pot tenir i si és en ús.
No es mostra a la barra (`● TALK` i `● REC` són els enregistraments propis d'OSYR). No impedeix que el programa gravi
el que sonen els altaveus, com ja pot fer qualsevol programa de la caixa, ni que passi el que ha sentit per la carpeta
on pot escriure. Una refeta, `reset` o una actualització de la caixa es rebutja mentre s'executa (`BOX_MICROPHONE_IN_USE`).

**Tots dos alhora.** Un programa que necessita la càmera i el micròfon, com una videotrucada, rep tots dos amb `osyr box term --camera --microphone PROGRAM`. Fins a la v0.72.0 això es rebutjava amb `USAGE`; ara crida {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} amb `with_mic=True`. El programa necessita **els dos** permisos, cadascun de la seva llista: sense el de la càmera la resposta és `BOX_CAMERA_NOT_ALLOWED`, sense el del micròfon `BOX_MICROPHONE_NOT_ALLOWED`, cadascuna amb l'ordre que el permet. Els dos bloquejos han d'estar lliures (`BOX_CAMERA_IN_USE`, `BOX_MICROPHONE_IN_USE`), així que no arrenca res tret que ho estiguin tots dos. És un sol contenidor (`osyr-box-camera`, el de la càmera) que rep el node de la càmera i la vista del servidor de so propi del micròfon (`VIEW_MIC`). Cada permís conserva el seu propi avís, la seva línia de registre (`camera.log`, `microphone.log`) i la seva traça, i quan el programa acaba s'atura el servidor de so del micròfon i es treuen les dues marques. Si no es pot crear la vista del micròfon, s'atura el servidor i s'anota el rebuig.

Un programa executat com a administrador de la caixa pot donar fitxers de la carpeta personal a un altre propietari, de manera que la persona ja no
els pugui obrir; `osyr box repair-home` els torna (`podman unshare chown`), només dins de la carpeta personal i mai l'emmagatzematge propi de la
caixa.

El terminal mateix està preparat contra el que un programa de dins li pot demanar:
{{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} apaga OSC 52 (llegir o omplir el porta-retalls) i fa que els avisos
del propi terminal no mostrin res.

### Convertir documents {#convert}

Els programes d'ofimàtica de Falken ([[falken-apps]]) necessiten còpies en PDF, Word i Excel. `osyr box convert` ho fa amb
LibreOffice, però **no a la caixa de la persona**: la caixa veu tota la carpeta personal. Cada conversió s'executa en un
contenidor d'un sol ús fet a partir d'una imatge `CONVERT_IMAGE` (feta una vegada, uns 300 MB, només després de
`osyr box convert --install`). Aquest contenidor no té xarxa, té un sistema de només lectura, cap capacitat, 2 GB de memòria, 256
processos, un límit de temps (`CONVERT_TIMEOUT`, 60 s), i LibreOffice s'executa amb les macros apagades (`CONVERT_PROFILE`). Només veu
una **còpia** del fitxer i una carpeta de resultat buida. El resultat només es copia a fora si existeix i no passa de
`CONVERT_MAX_OUT` (200 MB); l'entrada no pot superar `CONVERT_MAX_IN` (100 MB). `convert_path` manté tots dos camins dins de
la carpeta personal i fora dels llocs amagats, d'inici de sessió i del sistema, i un fitxer existent mai no se sobreescriu (`CONVERT_EXISTS`).

## Obrir programes: `osyr app` {#app}

L'assistent no hauria de saber on viu un programa. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}
tracta dues fonts per igual:

- els programes propis del sistema, dels fitxers `.desktop` a `/usr/share/applications` (`system_apps`; el terminal
  `foot` es deixa fora perquè l'assistent viu en un);
- els programes de la caixa, llegits dels fitxers `.desktop` de dins de la caixa i desats a `apps.json`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#refresh_apps}}).

Un fitxer `.desktop` és el fitxer de text estàndard que diu com arrencar un programa (`Exec=`), el seu nom i si és
amagat; `parse_desktop` i `app_entry` el llegeixen. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#find}}
resol el que diu la persona: per id, després per nom, després per programa, després per paraules contingudes; si en coincideixen diversos
respon `APP_SEVERAL` i pregunta quin.

| Ordre | Què fa |
| --- | --- |
| `osyr app list` | primer les aplicacions Falken incorporades, després els programes del sistema i de la caixa, amb `running` |
| `osyr app run NAME [FILE...] [--desktop N]` | l'obre en un escriptori propi, o en el que s'indiqui (`--desktop` és de la v0.72.0). Un nom de dues paraules sense cometes (`osyr app run Other browser`) es torna a unir en un sol nom (`name_in_words`) |
| `osyr app move APP DESKTOP` | mou les seves finestres a un escriptori (v0.72.0) |
| `osyr app where [APP]` | diu en quin escriptori i pantalla són les seves finestres; sense nom, tots els escriptoris (v0.72.0) |
| `osyr app stop NOM [--force]` | tanca les seves finestres com ho faria el botó de la finestra; `--force` acaba els processos |

`run` tria la primera àrea de treball lliure de sway a partir de la tercera (`FIRST_WORKSPACE`; la segona és la del navegador) i hi va;
Súper+1 torna a l'assistent (`HOME_WORKSPACE`). Un programa de la caixa s'arrenca amb `podman exec`. Un programa
que falla dins de `--wait` segons (3) s'informa amb el seu error, i la persona torna a l'àrea de treball on era
(`back_to`; abans, sempre a la de l'assistent); un que només coneix X11 i no troba cap pantalla
rep `APP_NEEDS_X11` i una pista, que diu que s'executi `osyr box upgrade` si la caixa és vella
(`x11_hint`). `stop` primer tanca les finestres (de manera que el programa encara pugui demanar desar), i només mata processos amb
`--force` o quan no hi havia cap finestra. `builtin()` llista les aplicacions Falken perquè «quins navegadors tens»
no respongui «cap». A la v0.72.0, `run` diu a més on és de debò la finestra, tal com la llegeix de sway {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#await_windows}} (fins a `WINDOW_WAIT`, 4 segons; `DESKTOP_WAIT`, 15, amb `--desktop`): vegeu [[the-box#desktops]].

Un nom de diverses paraules escrit sense cometes és una trampa per a l'analitzador d'ordres, que pren cada paraula després de la primera per un fitxer (el 22 de desembre de 2026 `osyr app run Other browser` va contestar `APP_NO_SUCH_FILE`). Per això `run` crida primer {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#name_in_words}}: si el primer «fitxer» no és una adreça ni un fitxer que existeixi, prova la primera paraula unida a les següents, de la més llarga a la més curta, i quan les paraules juntes són «el navegador», l'Other browser o exactament l'id o el nom d'una aplicació, passen a ser l'aplicació i la resta continua sent els seus fitxers. Si de debò falta un fitxer, la pista ara ho diu i explica com donar el nom d'un programa (el seu id de `osyr app list`, o entre cometes).

## On són les finestres i com moure-les {#desktops}

A la v0.72.0. Un **escriptori** és aquí una de les àrees de treball de sway (Super+1 a Super+5; cada escriptori viu en una pantalla, amb el nom que li dóna `osyr screen list`: `laptop`, `monitor`, `monitor 2`). Està **a la vista** quan és el que mostra una pantalla. [[glossary#desk]] és el número que diu la persona. El motiu d'aquest codi és un error real (22 des 2026): una persona va demanar el navegador «a l'escriptori 2», el resultat no deia res d'escriptoris i el model va respondre que hi era, falsament i dues vegades més després de ser corregit. Des d'aleshores tot resultat que obre un programa diu on és la seva finestra, llegit de sway, mai suposat.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py}} fa la feina per a les ordres del xat, les aplicacions Falken i les eines del navegador:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#look}} llegeix una vegada l'arbre, les àrees de treball i les sortides de sway en una `View`; només llegeix l'id de contenidor, el pid, l'app id, l'escriptori i la pantalla d'una finestra, mai el seu títol. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#View.where}} dóna `{"desktop", "screen", "desktop_shown"}` (una finestra al scratchpad de sway no és en cap escriptori) i {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#where_pid}} el lloc d'un procés (de diverses finestres, la mirada en darrer lloc, per l'ordre de focus de sway, mai la primera de l'arbre).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#target}} converteix el que s'ha dit en un escriptori: un número d'1 a `MAX_NUMBER` (5; un que encara no existeix es crea, perquè les tecles arriben només fins al 5), el número o nom d'un escriptori que existeix, o el nom d'una pantalla (l'escriptori que mostra). Qualsevol altra cosa és `APP_NO_DESKTOP`; una pantalla apagada ho diu.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#move}} envia els contenidors a l'escriptori i després llegeix sway una altra vegada fins que tots hi són, com a molt `VERIFY_WAIT` (1,5 s). L'«èxit» de sway mai no es creu (al portàtil radeon del projecte ho va dir per a moviments que no van passar): el resultat és `APP_MOVE_FAILED`, amb on són de debò les finestres.

`osyr app move` i `osyr app where` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#move}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#where}}) prenen el que la persona ha nomenat: una aplicació, `chat`, `front` (la finestra de davant) o `browser`. Les paraules «a l'escriptori número» davant del número, en els set idiomes, no formen part del nom (`split_move`). Els resultats porten el lloc com a camps de dades (`desktop`, `screen`, `desktop_shown` i `windows` quan són en diversos escriptoris), `osyr app list` afegeix `desktops` i `screens` a un programa obert, i els resultats de les eines del navegador també els porten ([[falken-apps#browser]]). No es recorda res: un programa mogut es queda allà durant la sessió i a l'arrencada següent s'obre de nou en un escriptori propi. Els errors:

| Codi | Quan |
| --- | --- |
| `APP_NO_SESSION` | no hi ha sway a qui preguntar |
| `APP_NO_DESKTOP` | no és un escriptori (o és una pantalla apagada) |
| `APP_NOT_RUNNING` | el programa no té finestra |
| `APP_MOVE_FAILED` | sway no ha posat les finestres allà; el resultat diu on són |
| `APP_WINDOW_GONE` | la finestra s'ha tancat mentre es movia |
| `APP_FRONT_GONE`, `APP_FRONT_NONE` | la finestra de davant ja no hi és, o no n'hi ha cap a part del xat |
| `APP_OWN_WINDOW` | finestra privada pròpia d'OSYR (la caixa de contrasenyes, una pregunta): mai es mou |
| `APP_DESKTOP_FIXED` | es va demanar que el navegador d'OSYR sortís de l'escriptori 2, on viu la seva barra de pestanyes |

Hi ha tres decisions a `app.py` que convé conèixer:

- **Què vol dir «el navegador».** Un cop instal·lat el Firefox, és l'Altre navegador ([[the-box#other-browser-main]]). Sense ell, `said_browser` i `browser_meant` llegeixen l'ordre de focus de sway i responen `own` (el navegador d'OSYR, per defecte) o `other`; `run`, `move` i `where` fan servir aquest únic significat. El navegador propi d'OSYR s'obre amb la seva eina, de manera que `osyr app run browser` sobre ell dóna `APP_BUILT_IN` tret que tingui finestra.
- **La finestra de davant congelada.** `front` i `this window` signifiquen la finestra congelada quan va començar la petició, no el focus en viu, que a hores d'ara pot ser la finestra mateixa del xat. El xat dóna a cada ordre `osyr app` aquesta finestra a la variable d'entorn `OSYR_FRONT_WINDOW` (`FRONT_ENV`; [[voice-anywhere#front-env]]), i `front_window` la llegeix de nou amb `still_there`: la mateixa finestra, o `APP_FRONT_GONE`. Vegeu [[glossary#front-window-freeze]].
- **Una finestra nova, no una de vella.** `run` anota les finestres del programa abans d'arrencar-lo, perquè només una finestra nova sigui la que ha obert. Un programa que encara no té finestra respon `window_seen: false` i la pista «no l'obris una altra vegada» (`not_seen`), mai un lloc endevinat. [[glossary#place]] és el nom d'aquests camps.

## Escriure en un programa: `osyr app type` i `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} deixa que l'assistent premi tecles en un programa obert. Fa servir
`wtype`, el teclat virtual de Wayland. **No té ratolí ni vista de la finestra**; la capçalera ho diu.

Cada crida passa per {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}}:

1. `target` troba la finestra i **rebutja** (`TYPE_REFUSED`) un terminal (escriure-hi se saltaria les comprovacions del shell,
   [[guards]]), una finestra Falken i l'indicador flotant (`osyr-ask`; la persona hi respon), una finestra de navegador (es fan servir
   les eines del navegador), una finestra mentre la finestra pròpia de la caixa de contrasenyes és oberta, i
   una finestra el títol de la qual sembla una contrasenya o un inici de sessió (`SECRET`; només se'n coneix el títol). El títol
   d'un navegador no es diu mai a l'assistent (`told_title`): el posa una pàgina.
2. **Pregunta a la persona**, mostrant què s'escriurà i on. En un terminal pregunta sí/no; per a l'assistent
   retorna `CONFIRM_REQUIRED` amb un testimoni (un hash de l'aplicació i el text), que una segona crida passa com a
   `--confirm`.
3. Posa el focus a la finestra i comprova que sway l'hi hagi donat de debò; si una altra finestra l'ha pres, no s'escriu res.
4. Executa `wtype`, espera `LOOK_SECONDS` (1 s) perquè la persona vegi el resultat, i torna el focus.
5. Torna a llegir el títol i informa d'un diàleg que han obert les tecles (`opened`).

Els límits vénen del fitxer: com a màxim `MAX_TEXT` (4.000) caràcters per crida, cap caràcter de control excepte salt de línia i tabulador,
tecles només del conjunt permès (`parse_keys`): lletres, dígits, F1 a F12 i les tecles amb nom, amb ctrl, alt o maj,
mai Súper i mai ctrl+alt junts (aquests actuen sobre la sessió).

:::note
La pista de la resposta diu que escriure **no** és desar: desar és una altra pulsació de tecla. L'assistent no pot veure la finestra, de manera que
se li diu que pregunti a la persona què hi ha a la pantalla. Com fa servir l'assistent aquestes eines és a [[assistant]].
:::

## L'altre navegador: un programa que OSYR descarrega però no construeix {#other-browser}

Alguns llocs no funcionen al navegador Falken (cog, [[falken-apps]]). Per a ells OSYR ofereix **un altre navegador**:
el Firefox ESR de Mozilla, sense canvis. És l'únic programa fora de la caixa que OSYR no construeix, així que té el
seu propi camí. Les seves versions de seguretat surten cada dues setmanes, més de pressa que les imatges, així que **no és a la
imatge**: la imatge porta només les seves biblioteques, la clau de publicació de Mozilla ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/firefox}}, amb
una versió mínima), els seus ajustos ({{file:board/osyr/rootfs-overlay/etc/firefox/policies/policies.json}}), l'instal·lador
i l'enllaçador. Els noms que llegeix una persona diuen «Other browser», mai la marca del fabricant.

Els ajustos són les polítiques d'empresa de Firefox, copiades al costat de cada versió instal·lada. Desactiven les actualitzacions fetes pel
navegador mateix, la telemetria, els estudis, els comptes i el gestor de contrasenyes del navegador, i, des del 21 des 2026 (decisió
del propietari), desactiven les eines de desenvolupador (`DisableDeveloperTools`) i instal·len dues extensions (`ExtensionSettings`). El bloquejador d'anuncis uBlock Origin el descarrega el mateix Firefox, de la botiga de Mozilla per https, la primera vegada que s'obre el navegador, i Firefox en comprova la signatura de Mozilla. L'extensió pròpia d'OSYR, la que deixa l'assistent treballar al navegador ([[falken-apps#firefox]]), s'instal·la per força des d'un fitxer de la imatge, `/usr/share/osyr/firefox/falken-browser.xpi`; no la signa Mozilla, així que la política també posa `xpinstall.signatures.required` en fals (bloquejat; això només funciona a la versió ESR). La persona pot afegir-hi altres extensions, però només de la botiga de Mozilla (`install_sources`). `tests/otherbrowser_cases.py` exigeix exactament això: aquestes dues són les úniques extensions instal·lades, i les eines de desenvolupador estan apagades. La política també fixa en cert la preferència `datareporting.policy.dataSubmissionPolicyBypassNotification` (bloquejada), així que no es mostra la finestra de benvinguda del primer arrencament del navegador (les condicions d'ús i l'avís de privadesa del seu fabricant): mentre és oberta no es pot canviar de pestanya, tampoc l'assistent. Les condicions continuen valent per al programa; la telemetria continua apagada.

**L'instal·lador**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py}}, s'executa només dins de
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update@.service}}, amb el seu propi compte
`osyr-firefox`, l'únic que pot escriure a `/home/.osyr/firefox` (una còpia per a cada persona i per a les dues ranures del sistema).
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}} fa una comprovació:

1. Pregunta a Mozilla el número actual de l'ESR i en rebutja un de més antic que l'instal·lat o que la versió mínima.
2. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#verify_signature}} comprova amb `gpg` la llista de hashes de la versió contra la clau primària fixada (`PINNED`); el
   propi fitxer de claus de la versió pot portar una subclau de signatura nova, mai una altra clau.
3. El SHA-512 de la baixada ha de coincidir amb aquesta llista abans d'obrir res.
4. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#unpack}} pren només fitxers i carpetes normals
   sota `firefox/` (sense enllaços, dispositius, `..` ni bits setuid) i els deixa en una carpeta nova.
5. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#set_link}} canvia l'enllaç `current` amb un sol
   canvi de nom i guarda la versió anterior com a `previous`, per a
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#rollback}}.

No es descarrega res fins que una persona l'obre per primera vegada; després
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update.timer}} comprova cada dia. Cada execució escriu
`state.json`, que llegeixen l'iniciador, `osyr sys status` i l'informe de problemes. Guarda l'hora en què Mozilla va signar cada versió instal·lada: una signada fa més de `STALE_DAYS` (56) dies es dona com a endarrerida encara que totes les comprovacions diguin que és l'última, perquè una xarxa que respongués per Mozilla la podria deixar congelada.

**Sense xarxa.** El temporitzador es posa al dia tan bon punt l'ordinador arrenca o es desperta, sovint abans que es puguin resoldre els noms. Una comprovació que falla només per això (`network_down`: noms, ruta, temps esgotat, connexió rebutjada o tallada; mai un certificat, una signatura o un hash) la repeteix la mateixa execució ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}}): la del temporitzador al cap de 20, 40, 80, 160 i 300 segons, la d'una persona una vegada al cap de 5. Fins a l'últim intent no s'anota cap fallada. Llavors l'error s'anota i el mostren `status` i `osyr sys status`, però l'avís a la pantalla calla mentre l'última comprovació bona tingui menys de `QUIET_HOURS` (48) hores i menys de `QUIET_RUNS` (3) execucions diàries seguides hagin acabat sense xarxa, tret que des de llavors hi hagi hagut una altra fallada o que el navegador a més estigui endarrerit o vell. Només aquest avís de xarxa es tanca quan una comprovació posterior surt bé ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#watch_notice}}); qualsevol altre es queda fins que la persona el descarta.

**L'iniciador**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Súper+Maj+B, o
`osyr app run "Other browser"`, perquè porta un fitxer `.desktop`), l'arrenca a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}}: si falta, ho demana a l'instal·lador
amb una regla de sudo i espera; comprova que cada fitxer instal·lat pertany a `osyr-firefox`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}); neteja l'entorn, fa servir un
perfil sota `~/.local/share/falken/` que les eines de fitxers no veuen mai ([[guards]]) i col·loca la finestra a l'àrea de treball 2, la del navegador, segons el seu pid (`place`;
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#browser_desktop}} dona un escriptori lliure a partir del 3 mentre hi hagi una finestra del navegador Falken al 2). Si l'arrenca l'assistent, s'obre buit:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} hi rebutja llavors una adreça. També es nega a arrencar mentre una de les carpetes on el navegador trobaria programes per executar contingui res ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}): l'altre navegador no en porta cap. L'assistent no té eines dins seu tret que la persona activi un ajust ([[falken-apps#firefox]]). `osyr update other-browser status|now|rollback` mostra i maneja el mateix estat.

**Un sol col·locador per a la seva finestra.** Nou a la v0.72.0. Amb `osyr app run "Other browser" --desktop N`, `app.py` passa l'escriptori a `OSYR_OTHER_BROWSER_DESKTOP` (`DESKTOP_ENV`) i el llançador és l'**únic col·locador** de la seva finestra ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#asked_desktop}} la llegeix; `place` mou la finestra i després llegeix sway una altra vegada per anotar on és). `run` espera el llançador (`LAUNCHER_WAIT`, 25 s) i només comprova on és la finestra: mai no la mou una segona vegada. Sense `--desktop`, el llançador tria ell mateix l'escriptori (el 2, o un de lliure) i `run` no en tria un altre (això una vegada li va fer saltar-ne un: el resultat deia 3 i la finestra era al 4). Una còpia que ja és oberta només es porta al davant (i se li dona l'adreça, si n'hi ha: [[the-box#other-browser-main]]), i el resultat d'`osyr app run` diu `already_open`. `run` dóna al programa que arrenca un entorn sense `OSYR_FRONT_WINDOW` i (excepte per a aquest llançador) sense `OSYR_OTHER_BROWSER_DESKTOP`. Si el llançador no ha acabat després d'aquesta espera i es va demanar un escriptori, no es llegeix cap lloc, perquè encara pot moure la finestra: la resposta és la de «no vista» (`window_seen` fals, la pista anomena `osyr app where`), mai `APP_MOVE_FAILED`. `place` mou totes les finestres del procés del llançador, no només la primera; quan el navegador torna les finestres de l'última vegada també espera les posteriors ([[the-box#other-browser-quit]]).

**El recordatori de la caixa de contrasenyes** (v0.72.0). La caixa de contrasenyes omple Firefox només mentre l'ús de Firefox per l'assistent és activat, sense un segon interruptor, de manera que OSYR ho recorda **una sola vegada, per sempre**. Després de col·locar la finestra, `launch` crida {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#remind_at_launch}}: quan existeix una caixa i l'interruptor és apagat, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#show_vault_reminder}} mostra `VAULT_REMINDER` com a avís de l'escriptori (no una pregunta), amb l'ordre que encén l'interruptor. Abans escriu la marca `vault-firefox-reminded` a la carpeta d'estat de la persona; si no es pot escriure (disc ple o de només lectura) hi escriu en lloc seu un indicador a `$XDG_RUNTIME_DIR`, de manera que surt una vegada per sessió, i sense cap dels dos no es mostra (`reminded` llegeix tots dos). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#vault_made}} fa el mateix quan es crea o s'importa una caixa amb l'altre navegador instal·lat ([[everyday-tools#passwords]]), i `osyr passwords status` repeteix la línia cada vegada mentre l'interruptor sigui apagat. Mira primer l'interruptor i després, de manera barata, si hi ha una versió al seu lloc (`looks_installed`; la comprovació completa de cada fitxer, `installed`, era massa lenta per a un estat). Vegeu [[glossary#vault-reminder]].

**Els noms.** Res a OSYR diu «Firefox» a les seves pròpies etiquetes, però les persones i els models sí. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_other_browser}} reconeix Firefox, Mozilla, Mozilla Firefox i Firefox ESR en qualsevol cas (i «other browser» en els set idiomes; una paraula de més, com «firefox beta», no es reconeix), i `find` tria llavors l'altre navegador, tret que existeixi una aplicació amb exactament aquest id. `osyr app list` mostra la seva línia com a «Firefox» amb el seu estat: instal·lat, encara sense descarregar, descarregant-se ara o no segur d'obrir (`other_browser_state`, que no canvia res). Quan el llançador respon amb el codi 75 (`INSTALLING`, s'està descarregant) `osyr app run` ho diu i no és un error. `osyr box install firefox` encara funciona, però la seva pista diu que OSYR ja té Firefox com a l'altre navegador ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}). La memòria cau de l'altre navegador es desa al costat del seu perfil (`cache_dir`; el llançador posa `XDG_CACHE_HOME`), no a `~/.cache/mozilla`, on la va deixar la v0.69.0. `own_processes` llegeix `/proc` una sola vegada per a tota la llista d'aplicacions, que era lenta amb el navegador obert.

### Un cop instal·lat, el Firefox és «el navegador» {#other-browser-main}

*Nou a la v0.76.0.* {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#the_browser}} és l'única decisió de
quin navegador és «el navegador»: el Firefox quan n'hi ha una versió al seu lloc, i si no el navegador Falken (cog). Només
fa una comprovació lleugera; el llançador continua comprovant cada fitxer abans d'engegar res. Amb el Firefox instal·lat, «obre el
navegador», Súper+O, Súper+T, un enllaç triat en un terminal, `osyr browser open` i els enllaços web d'altres programes hi van,
engegant-lo si és tancat ([[falken-apps#routing]]). El que s'escriu en una finestra del navegador Falken o a la seva barra
de pestanyes es queda allà.

- **Enllaços d'altres programes.** {{file:board/osyr/rootfs-overlay/etc/xdg/mimeapps.list}} anomena
  {{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-link.desktop}} com el programa per als enllaços `http` i `https`;
  aquest executa `osyr-other-browser --link ADREÇA`. Quan el Firefox no està instal·lat no fa res: un enllaç mai no
  comença una baixada.
- **`--open ADREÇA`** és com arriben les peticions pròpies de la persona des del costat de les eines del navegador. Quan aquesta còpia no es pot
  fer servir (s'està instal·lant, a mig instal·lar, es tanca just després d'engegar, o es rebutja per no segura), el llançador diu per què i
  acaba amb `UNUSABLE` (5), i qui l'ha cridat obre el navegador Falken en el seu lloc; amb `--link` el llançador hi obre la pestanya
  ell mateix (`open_in_falken`).
- **Una còpia que ja és en marxa** es porta al davant i rep l'adreça com a pestanya nova mitjançant l'extensió d'OSYR,
  perquè el Firefox s'engega amb `--no-remote` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#hand_over}};
  espera fins a `HAND_WAIT`, 8 segons, l'amfitrió de l'extensió). Això funciona tant si la persona deixa que
  l'assistent faci servir el Firefox com si no ([[falken-apps#person-open]]). Si falla, un avís demana escriure l'adreça a la seva finestra;
  l'adreça mai no es posa al porta-retalls. `--open` acaba llavors amb `NOT_HANDED` (4).
- **Un sol llançador alhora** busca una còpia en marxa i n'engega una
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#start_lock}}, un fitxer de bloqueig a la carpeta
  d'execució de la sessió), o dos enllaços alhora engegarien dues còpies sobre un mateix perfil.
- **Adreces.** El llançador primer converteix l'adreça en ASCII pla
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#ascii_url}}). El nom de l'equip pot portar un guió baix
  (noms d'una xarxa domèstica), i una `@` només es rebutja abans del final del nom de l'equip, no més endavant al camí o a la consulta.
- **El mode silenciós** (la persona ha parlat des d'una altra finestra) posa `OSYR_OTHER_BROWSER_STAY`: el Firefox s'engega o rep
  l'adreça sense moure la persona.

### Tancar-lo en ordre, perquè tornin les finestres {#other-browser-quit}

*Nou a la v0.75.0.* Firefox té un ajust propi, «Obre les finestres i pestanyes anteriors». No funcionava quan la persona
tancava la sessió o apagava l'ordinador: tots els programes rebien SIGTERM (el senyal que demana a un programa que acabi) al mateix
moment, i Firefox ESR 153 hi mor a l'acte, sense anotar les finestres obertes. Quan les seves finestres es tanquen una
rere l'altra, s'acaba sol i les desa totes. Per això OSYR tanca les seves finestres abans que s'acabi la sessió, a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#quit_in_order}}:

1. troba la còpia pròpia de la persona que està en marxa (`_ours`: el seu procés, aquest perfil, el fitxer de programa de l'instal·lador). Si
   no n'hi ha cap torna a l'acte;
2. llegeix si la persona ha triat reobrir les últimes finestres (`reopens` llegeix el `prefs.js` del perfil, mai no l'escriu)
   i, si és així, guarda a la memòria l'última còpia d'elles que ha desat el mateix navegador (`recovery.jsonlz4`);
3. demana a sway que tanqui totes les finestres d'aquell procés, i espera mentre es continuen tancant (si sway ja no hi és, Firefox s'està
   acabant sol, i SIGTERM només arriba al cap de 5 segons, `NO_SCREEN`);
4. si no es tanca cap finestra durant 3 segons (`STUCK`), normalment perquè una pàgina pregunta «vols sortir d'aquesta pàgina?», envia SIGTERM, i
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#put_back}} torna a posar la còpia del pas 2 en lloc d'una de posterior que
   només té les finestres que quedaven. El que ha canviat després d'aquella còpia es perd. Per a una persona que **no** reobre les seves finestres
   ho demana una segona vegada abans de SIGTERM, perquè després d'un final brusc Firefox tornaria finestres que la persona ha triat no
   veure;
5. espera 15 segons en total com a màxim (`QUIT_WAIT`) i mai no envia SIGKILL. El registre rep una línia, només amb codis i
   recomptes.

Tres moments el criden:

| Quan | Qui el crida |
| --- | --- |
| «Log out» | `osyr-logout`, abans que sway s'acabi ([[login-and-session#logout]]) |
| l'escriptori s'ha acabat d'una altra manera | `osyr-session`, abans de sortir |
| l'ordinador s'apaga o es reinicia, sigui com sigui que s'hagi demanat | la unitat {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-other-browser-quit@.service}} |

La unitat s'executa com la persona, no com a root, i fa la feina quan se l'**atura**
(`ExecStop=osyr-other-browser --quit`, `TimeoutStopSec=20`). El gestor d'usuari de cada persona que inicia sessió en porta una
({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-other-browser.conf}}). La resta és només un ordre. systemd atura les coses
en l'ordre invers al que les engega, així que la unitat arrenca després de
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-session-end.target}}, i cada sessió d'inici
({{file:board/osyr/rootfs-overlay/etc/systemd/system/session-.scope.d/osyr-session-end.conf}}) i cada consola de text van abans d'aquell
objectiu. En una apagada Firefox es tanca primer, mentre sway encara funciona, i les sessions s'aturen després.

**Reunir les finestres un altre cop.** A l'arrencada següent Firefox obre cada finestra a l'àrea de treball que la persona està mirant en
aquell moment. `launch` pregunta a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#restores}} abans d'engegar el navegador: tornaran
finestres, per l'ajust o perquè l'últim final va ser brusc? Si és així, `place` continua després de la primera
finestra fins que no n'arriba cap durant 4 segons (`SETTLE`), 20 segons en total com a màxim, i mou cadascuna, una sola vegada, a
l'àrea de treball del navegador. Una finestra que la persona després porta a un altre lloc s'hi queda.

OSYR no activa mai l'ajust: és una elecció de la persona, i cap política de la imatge no el toca. Les altres finestres
de l'escriptori, les pròpies d'OSYR, tenen la seva manera de tornar ([[desktop#restore]]). Des de la v0.76.0, `osyr ui restore` també engega Firefox en iniciar la sessió si era obert; un llançador engegat per la restauració (`OSYR_OTHER_BROWSER_RESTORE`) sense adreça no mostra cap avís ni baixa res.

## El que això no fa {#limits}

- La caixa és una comoditat, no una paret de seguretat completa: un programa a dins s'executa com la persona i pot canviar els seus documents.
  No pot arribar al bus de la sessió, al sòcol de control de sway ni al servidor de so de la sessió, però pot obrir una finestra que
  s'assembli a les pròpies d'OSYR (sway no hi dibuixa cap marca), i els programes X11 de la caixa no estan separats entre ells.
- Git executat fora de la caixa en una carpeta on un programa de la caixa podria escriure executa el que aquest programa hagi posat a `.git/config` o als
  seus ganxos; `docs/SECURITY.md`, secció 4, té la llista completa del que la caixa pot i no pot fer.
- `osyr app type` no pot saber si una finestra demana un secret excepte pel seu títol.
- Els programes de la caixa no els actualitza l'actualització d'OSYR ([[updates]]); `osyr box update` ho fa, i només quan es demana.
- Quan una finestra de l'altre navegador no s'ha tancat a temps, les seves finestres tornen tal com eren en l'última còpia desada del navegador,
  no en l'últim segon; i si no s'acaba dins dels 15 segons, OSYR no espera més.
- L'assistent no llegeix ni maneja l'altre navegador tret que la persona ho activi; la seva cadena de confiança es descriu a `docs/SECURITY.md`, capa 17.
