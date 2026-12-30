---
id: guards
title: Guardes: què pot executar l'assistent i les preguntes que fa
short: Guardes i preguntes
summary: El codi fix entre el model i el sistema: el classificador del shell, els llocs protegits, la pregunta sí/sempre/no, les ordres d'administrador i el camí de tornada de les eines de fitxers.
commit: be28ecde
---

## Per què existeix aquesta peça {#why}

L'assistent és un model de llenguatge petit. És útil perquè pot executar ordres, i és perillós pel mateix
motiu: pot entendre malament una petició, copiar una ordre nociva d'una pàgina web que ha llegit, o simplement equivocar-se. Per això OSYR posa
**codi fix** entre el model i el sistema. El model proposa; aquest codi decideix, i la persona té l'última
paraula. Cap part d'aquesta decisió la pren el model, i el model no la pot canviar.

El codi fa tres feines:

1. **Classificar** cada ordre del shell abans que s'executi: deixar-la passar, preguntar a la persona, o rebutjar-la.
2. **Protegir llocs**: les claus, les contrasenyes, els fitxers propis d'OSYR i els fitxers que es llegeixen en iniciar la sessió no es toquen mai en silenci.
3. **Mantenir un camí de tornada**: els fitxers que escriu l'assistent es desen primer, i `osyr files undo` els torna a posar.

:::why
El classificador és una llista de patrons, i una llista es pot esquivar. Es guarda dels *errors* del model; no és una
paret contra un atac decidit. La seva pròpia capçalera ho diu ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}}). Els límits reals vénen d'altres llocs:
el shell s'executa com a persona, mai com a root; root necessita `sudo` i la contrasenya de la persona; i el sistema de
base se substitueix sencer amb les actualitzacions ([[security-hardening]]). L'única regla que fa que la llista sigui segura és: **tot allò que el
classificador no entén es pregunta, mai no es deixa passar.**
:::

## On s'executa {#where}

Tot comença a `run_shell` de {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat#run_shell}}, la funció que hi ha darrere de l'eina
`shell` de l'assistent ([[assistant]]). Per ordre:

1. `shellguard.classify()` dona un veredicte.
2. Un bloqueig es retorna al model com un error amb una pista; no s'executa res.
3. Si el contingut d'un fitxer anés a un proveïdor remot, es pregunta primer a la persona.
4. Un veredicte «confirm» es comprova amb els permisos desats; si cap no hi encaixa, es pregunta a la persona.
5. Si una part de l'ordre fa servir `sudo`, es comprova la contrasenya (`security.verify`).
6. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py#run}} executa l'ordre.
7. Cada petició s'escriu en una línia d'auditoria (`audit` a `shell.py`): ordre, classe, resposta, codi de sortida.

El fitxer d'auditoria és `~/.local/state/osyr/shell.log`. Es queda a l'ordinador i `osyr-diag` no el recull.

## El classificador {#classifier}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#classify}} agafa el text de l'ordre, la carpeta actual i la carpeta personal, i retorna un
diccionari. La seva `class` és una de tres paraules:

| Classe | Significat | Què fa el xat |
| --- | --- | --- |
| `pass` | només llegeix | l'executa sense preguntar |
| `confirm` | canvia alguna cosa, o no es pot analitzar | pregunta a la persona |
| `block` | no s'executa mai | no l'executa; diu al model per què |

Un bloqueig també té un `code`, de manera que el model sàpiga què fer després: `BLOCKED` (perillós), `INTERACTIVE` (necessita un
teclat), `USE_OSYR_TOOL` (fes servir l'eina `osyr` en lloc del shell), `USER_ONLY` (només ho pot fer la persona),
`TOO_WIDE` (llegiria una carpeta sencera amb un lloc amagat a dins) i `USE_OTHER_COMMAND` (`dmesg`, que aquí és tancat
als comptes normals: la pista anomena `journalctl -k`). El diccionari també llista els fitxers el
contingut dels quals arribaria al model (`reads`), si es fa servir `sudo` (`root`), els fitxers d'inici de sessió que escriuria (`login`) i
els noms que enviaria a la xarxa que la persona no ha escrit (`sends`).

### Les capes {#layers}

`classify` treballa per capes, de barat i estricte a detallat:

1. **Forma del text.** Més de 4.000 caràcters, o un caràcter que no es veu a la pantalla (un retorn de carro, un caràcter de
   control, marques de direcció del text) es bloqueja: aquests caràcters podrien amagar una part de l'ordre a
   la pregunta que llegeix la persona.
2. **Patrons en brut** (`RAW_BLOCK`): una bomba fork, codi canalitzat de `curl` o `wget` a un shell o intèrpret, i
   els sòcols de control propis d'OSYR es bloquegen allà on apareguin al text.
3. **Anàlisi lèxica** (`lex`, `scan`): el text es talla en ordres simples tal com ho faria bash, amb les seves cometes,
   barres invertides, `&&`, `|` i redireccions. Les paraules amb claus com `a{b,c}` s'obren (`braces`). Les substitucions
   (`` ` ``, `$(`), els documents aquí i els bucles fan que l'ordre sigui **opaca**: no es pot llegir, de manera que pregunta. Si una ordre opaca
   també anomena un lloc amagat, o s'assembla a un format de disc, un shell de root o `rm -rf /`, es bloqueja.
4. **Cada ordre simple** (`classify_simple`): els `sudo`, `env`, `nice`, `timeout` i assignacions de variables del davant
   se separen (`strip_wrappers`; `sudo` posa `root`; una assignació diferent d'un ajust d'idioma o de terminal fa que l'
   ordre pregunti). Després una cadena llarga de comprovacions, entre les quals: editors i altres
   programes que necessiten un teclat; shells amb `-c` (es classifica l'ordre de dins); ordres de persones i de sincronització,
   `osyr-diag`, `osyr-tabkey` (el programa que hi ha darrere de Super+Esquerra i Super+Dreta, que teclega al navegador) i la càmera i la pantalla compartida de la trucada (`USER_ONLY`); executar `osyr release sign` o el seu script, i `ssh-keygen -Y sign` (`USER_ONLY`; llegir l'script no es rebutja); `osyr` mateix (passa per l'eina
   `osyr`); gestors de paquets (OSYR no té `apt`; la pista diu que facis servir `/update` i la caixa, [[the-box]]); el
   porta-retalls i la pantalla (cadascun té la seva pròpia eina); discos, arrencada i `cryptsetup`; `kill`; `systemctl`; bits [[glossary#setuid|setuid]];
   arxius, impressió, escaneig, formularis PDF i obrir un fitxer (redirigits a les eines `osyr`).
5. **Les escriptures** passen per `check_write` (secció següent).
6. **Les lectures.** Només una ordre coneguda per llegir pot fer `pass`: una de la llista de lectors (`READERS`, amb les opcions exactes
   que són segures a `OPTIONS`), o un dels programes comprovats un a un (`find`, `sed`, `awk`, `journalctl`, `git`,
   `systemctl status`, `ip`, un llistat de `tar`...). Una opció desconeguda, un paginador amb opcions, `find -exec`, `sed` o `awk`
   amb un script que podria escriure o executar alguna cosa, una lectura d'un dispositiu: tot passa a `confirm`, i també qualsevol programa
   que no se sàpiga que és de només lectura.
7. **La línia sencera.** Guanya el pitjor veredicte de les ordres simples. Un `&` en segon pla, diverses línies, un programa
   arrencat des d'un camí (`./ls`), o una variable desconeguda també baixen `pass` a `confirm`.

Un bloqueig està ajustat a una fallada real del 21 de desembre de 2026: quan li van preguntar «està instal·lat Firefox?», el model va executar `which firefox`, no va trobar res i va intentar instal·lar-lo. El navegador d'OSYR és OSYR Browser, construït a partir del codi de Firefox i fora del PATH de l'intèrpret d'ordres ([[the-box#other-browser]]). Així que una ordre anomenada `firefox` (o `mozilla-firefox`, `firefox-esr`, `osyr-browser`), i `which`, `dpkg`, `apt`, `snap` i similars quan el nomenen, es bloquegen amb `USE_OSYR_TOOL` i `FIREFOX_HINT`, que diu que s'obri amb l'eina del navegador i que no se n'instal·li cap altre. La mateixa pista s'afegeix quan s'executa `osyr` a l'intèrpret per instal·lar-lo o cercar-lo, i també quan l'ordre va després de `exec`, d'`env` amb opcions o d'una redirecció a un fitxer (`firefox_led`).

### Senyals, la veu i l'escriptori {#signals}

Des de la v0.71.0 es pot arribar a l'assistent des de qualsevol finestra ([[voice-anywhere]]), i el xat pren les paraules que arriben per
prémer per parlar com a pròpies de la persona. Tres tipus de línies ho podrien falsificar, i per això `signal_check` i els seus veïns a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} les decideixen quan es comprova la línia:

| La línia | Què passa |
| --- | --- |
| un senyal al xat o a un procés del voltant (`kill`, `pkill`, `killall` per número, nom o patró; `skill`, `snice`) | es refusa, `SIGNAL_REFUSED`: `protected_pids` mira el xat mateix, el xat anomenat al seu fitxer de pid, els seus pares i els seus fills |
| un senyal l'objectiu del qual només es tria quan la línia s'executa (`kill $X`, `kill $(pgrep ...)`, `xargs kill`, `find -exec kill`, un bucle), o un objectiu que no és un número simple (`+PID`, un número amb espais) | es refusa, `SIGNAL_REFUSED` |
| una línia que posa `FALKEN_FRONT` o `FALKEN_STAY` | es refusa: són ajustos del xat mateix per a les aplicacions que executa ([[voice-anywhere#away]]) |
| `osyr-voice` de qualsevol forma (també mitjançant `setsid`, `env`, `bash -c` o un patró que el pugui anomenar) | es refusa, `USER_ONLY`: les tecles de veu són de la persona |
| `swaymsg`, `i3-msg` o `sway` amb `exec` | es refusa, `USE_OSYR_TOOL`: arrencaria un programa fora de totes les comprovacions |
| `kill NÚMERO` d'un altre procés | es pregunta, amb les paraules «it stops or signals a process; a signal to the assistant's own chat could make it take words as yours» (`SIGNAL_SAYS`) |
| un programa que escriu (`wtype`, `ydotool`, `xdotool`...) | es pregunta: escriu o fa clics a les finestres com si fos la persona |
| el codi d'un intèrpret o un guió (`python3 -c`, `bash script.sh`) | es pregunta, dient «it runs code that can do anything you can» (`RUNS_CODE`) |

Els fitxers de la veu (la bústia, la gravació, el fitxer de pid del xat) són a la carpeta d'execució amagada, de manera que una línia que els escrigui
o els llegeixi es refusa per les zones següents ([[voice#ptt]]).

Dos rebutjos més, tots dos `USE_OSYR_TOOL`, protegeixen la pregunta sobre una pàgina del navegador ([[assistant#after-firefox]]). L'enllaç del navegador atén sense preguntar una ordre que la persona ha escrit, i a un programa de l'assistent només el que la persona ha permès. Per això una línia no pot posar, buidar ni treure les variables que diuen que és de l'assistent (`OSYR_CHAT_SESSION`, `FALKEN_ASSISTANT`, `FALKEN_CALLER` i la resta de `MARKS`), i `osyr` no s'executa mai a través d'un programa de fora de la tanca ni d'un terminal que la línia es fabriqui (`systemd-run`, `dbus-send`, `tmux`, `script`, `at`, `ssh localhost`...; `OTHER_DOOR`), on podria passar per una ordre escrita per la persona.

Algunes comprovacions estan ajustades a fallades reals. `git` és de només lectura només si els ajustos del propi repositori no poden fer que git executi un
programa (`git_repo_runs`). Un nom que una consulta o un ping (`ping`, `dig`, `host`, `nslookup`, `getent`, `resolvectl`) enviaria a la
xarxa, i que la persona no ha escrit mai, fa que l'ordre pregunti i es llista a `sends` (`lookup`, `sent`), perquè
un model que ha llegit un secret el podria amagar en un nom de màquina. Les adreces numèriques d'aquest ordinador o de la xarxa de casa no
compten.

### La línia senzilla {#effect}

Per a ordres pesades, `effect()` escriu una frase senzilla que es mostra damunt de la pregunta i es calcula a partir dels
fitxers reals, mai pel model: per exemple «This deletes 214 files (1.2 GB) in ~/Downloads» (Això esborra 214 fitxers (1,2 GB) a ~/Downloads), «This restarts the wifi:
it is off for a moment» (Això reinicia el wifi: s'apaga un moment), «This turns the computer off» (Això apaga l'ordinador), o, per a `osyr-logout` i `swaymsg exit`, «This logs you out:
every window closes and anything not saved is lost» (Això tanca la teva sessió: totes les finestres es tanquen i tot el que no s'ha desat es perd) (`LOG_OUT`). Deixa de comptar després de 200.000 fitxers o 2 segons
(`COUNT_LIMIT`, `COUNT_SECONDS`).

## Zones i llocs protegits {#zones}

Abans, cada programa tenia la seva pròpia llista de «llocs que no s'han de tocar» i les llistes no coincidien. Ara un sol fitxer les conté:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}. El llegeixen el classificador, l'eina d'escriptura, `osyr files` i la caixa ([[the-box]]).
Té tres conjunts:

| Conjunt | Exemples | Què passa |
| --- | --- | --- |
| **HIDDEN** | `~/.ssh`, `~/.gnupg`, `~/osyr-keys`, magatzems de contrasenyes, `/etc/shadow`, `/etc/ssh`, claus del wifi, historials del shell, els ajustos i converses propis d'OSYR (`~/.config/osyr`, `~/.local/state/osyr`), el `/run/user/<uid>/osyr` de la sessió, les carpetes on el navegador troba programes per executar (`~/.mozilla/native-messaging-hosts` i les seves parentes, [[the-box#other-browser]]), les carpetes del mateix navegador fora de les d'OSYR (`~/.osyr-browser`, `~/.cache/mozilla`), els ajustos de podman (`~/.config/containers`) | l'assistent no els llegeix ni els canvia mai |
| **LOGIN** | `~/.bashrc`, `~/.bash_profile`, la configuració d'usuari de sway i de systemd, `~/.local/bin`, `~/.ssh/config`, i cada fitxer que la sessió executa des de la carpeta personal (`SESSION_FILES`, `SESSION_DIRS`, també de només lectura a la caixa, [[the-box#session-files]]) | es llegeixen lliurement; una escriptura sempre pregunta, amb una línia d'avís |
| **SYSTEM** | `/etc/sudoers*`, `/etc/passwd`, `/etc/fstab`, `/etc/pam.d`, `/boot`, `/var/lib/osyr` | les escriptures es bloquegen |

`hidden(path)` respon «keys», «own» o «app» (el que una aplicació guarda per a si mateixa, com la paperera de les notes) o
res. Algunes coses dins de carpetes amagades encara es poden llegir: claus públiques (`.pub`), `known_hosts`, i els fitxers de
sortida que el mateix OSYR diu al model que llegeixi (`OPEN`, `OPEN_OWN`). `hidden_inside(folder)` respon per a un programa que
està a punt de recórrer una carpeta sencera, de manera que `grep -r` sobre la carpeta personal es bloqueja com a `TOO_WIDE` i la pista diu al model que
n'anomeni una de més estreta.

El classificador també ordena qualsevol camí en una **zona** (`zone()` a `shellguard.py`):

- `user`: la carpeta personal, les carpetes temporals i els suports extraïbles (`/tmp`, `/var/tmp`, `/run/media`, `/mnt`,
  `/media`). Els canvis pregunten.
- `config`: `/etc`, `/var`, `/proc`, `/sys`, `/run`, `/srv`, `/home`. Un fitxer pregunta; aquestes carpetes mateixes, i
  un canvi o esborrat recursiu a prop del seu nivell superior, es bloquegen.
- `base`: tota la resta, el sistema mateix. Els canvis es bloquegen, perquè el sistema se substitueix sencer amb les actualitzacions.
- `dev`: `/dev`. Escriure un dispositiu de disc es bloqueja.

`check_write()` aplica això a cada destinació. Primer resol `~`, `..` i els enllaços simbòlics, de manera que un enllaç a la carpeta
personal que apunta a `/etc` es veu com a `/etc`. Bloqueja, entre altres: els programes i el registre propis de l'assistent, els llocs
amagats, els fitxers SYSTEM, `rm` de tota la carpeta personal o de «tot el que hi ha» en una carpeta, els canvis recursius que
arribarien a les carpetes personals d'altres usuaris, i un moviment o esborrat de carpeta que s'enduria també un lloc amagat.

## Permisos desats: «sí, sempre» {#rules}

La pregunta té tres respostes: sí, no, o **a** (sempre; *always*). La pregunta és `ask()` a `osyr-chat`; mostra `[y/a/N]`
quan és possible un «sempre» i `[y/N]` quan no. Tot el que escrigui la persona a més no és una resposta: s'envia al
model com a «què fer en comptes d'això» (`declined` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/rules.py#declined}}). L'única excepció és una ordre del xat (una línia com `/talk off`): `slash_answer` a `osyr-chat` la compta com un no, l'executa com l'ordre del xat que és i diu al model només que la persona ha refusat. Les paraules de sí i no són les mateixes en les set llengües d'OSYR (vegeu [[osyr-cli]]).

Un «sempre» es desa a `~/.config/osyr/permissions.json` (`load`, `add`, `save` a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}; el fitxer és de mode 0600). `/permissions` llista les regles, i `/permissions remove <número|all>`
les treu. Una regla és deliberadament estreta. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#rule}} la construeix amb tres coses: el programa,
la seva subordre i la carpeta: «`git commit` a `~/project`». Es nega a construir una regla, de manera que la pregunta ve cada
vegada, per a:

- ordres d'administrador (`sudo`) i qualsevol cosa que no es pugui analitzar;
- línies que canvien coses amb més d'un programa;
- programes els arguments dels quals poden executar o enviar qualsevol cosa (`NO_RULE`: `sed`, `awk`, `find`, `curl`, `ssh`, `ssh-keygen`, `ssh-add`, `gpg`, `rsync`, `dd`...);
- la carpeta personal mateixa, qualsevol cosa fora de la zona d'usuari, els llocs amagats o d'inici de sessió, i les carpetes `.git`;
- ordres `git` sobre les quals es pregunta a causa dels ajustos del repositori.

Més tard, `allowed_by` només accepta una ordre si la seva regla té el mateix programa i subordre i és dins d'una carpeta
desada. La mateixa idea cobreix les escriptures de fitxers (`{"write": carpeta}`) i enviar fitxers a un proveïdor remot
(`{"send": carpeta, "provider": ...}`). Les regles desades s'ignoren en un torn que ha entrat per micròfon, perquè un
micròfon sent l'habitació (`saved_rules` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.saved_rules}}).

Per a les ordres `osyr` s'aplica la mateixa idea amb una clau diferent (`always_key`), i algunes ordres són en una llista que
**mai** admet «sempre» (`NO_ALWAYS`: extreure i crear arxius, `ai`, `update`, `box install`, `print`, `passwords`,
`backup restore`, gravar la pantalla...).

## El que veu la persona a la pregunta {#question}

Abans de `Run '...'?` (Vols executar '...'?) el xat pot imprimir fins a quatre línies senzilles: «as administrator: your password may be asked» (com a administrador: es pot demanar la teva contrasenya), la
línia d'`effect`, l'avís d'inici de sessió (`zones.login_note`: «This changes ~/.bashrc, which runs or is read every time you
log in» (Això canvia ~/.bashrc, que s'executa o es llegeix cada vegada que inicies la sessió)), i «This sends a name you did not type to the network» (Això envia a la xarxa un nom que no has escrit). Després la pregunta. La línia d'auditoria registra la
resposta.

Llegir una pàgina del navegador, o actuar-hi, té la seva pròpia pregunta, amb paraules fixes d'OSYR, el lloc real de la pestanya i sense «sempre» ([[assistant#after-firefox]]).

## Fitxers escrits per l'assistent, i el camí de tornada {#edits}

Dues eines, `write` i `edit`, canvien fitxers de text ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/edits.py}}). Són **apagades per defecte**: `osyr-chat`
les activa només quan `OSYR_WRITE=1` està posat (el model petit les feia servir malament en les proves). `osyr files undo` funciona
d'una manera o altra.

Un canvi va en tres passos, de manera que la persona el veu abans que passi:

1. `plan_write` / `plan_edit` comproven el lloc amb les mateixes regles que el shell (`check_write`), rebutgen els fitxers binaris,
   els fitxers de més de 100.000 caràcters, un text `old` que falta o apareix més d'una vegada, i retornen un diff curt.
2. El xat mostra el diff i pregunta `Change <file>?` o `Create <file>?` (Vols canviar/crear <fitxer>?). Un «sempre» aquí és `{"write": carpeta}`,
   que s'ofereix només per a carpetes normals de la zona d'usuari (`edits.rule`).
3. `apply` desa la versió anterior a `~/.local/state/osyr/undo/` (amb el camí, l'hora, i si necessitava
   root), i després escriu tot el fitxer d'una vegada: un fitxer temporal amb un nom aleatori, mai a través d'un enllaç, després
   `os.replace`. Es conserven els últims 20 canvis (`KEEP`).

`osyr files undo` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py#undo}}) torna a posar l'última versió desada, o esborra un fitxer que era nou. Es
pregunta cada vegada, mai «sempre», i diu a la persona quin fitxer i quin canvi desfà. Un fitxer que el compte de la persona
no pot escriure s'escriu i es restaura amb `sudo dd ... oflag=nofollow` després de la comprovació de la contrasenya.

## Ordres d'administrador: `osyr sys sudo` {#sudo}

L'assistent mai no té la contrasenya d'administrador. Quan una ordre fa servir `sudo`, la contrasenya la escriu la persona,
al terminal del xat, **al mateix sudo**; ni el model ni el programa del xat la veuen. Només el *temps que sudo
la recorda* és un ajust, gestionat per {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/security.py}}:

| Valor | La contrasenya s'escriu |
| --- | --- |
| `always` | per a cada ordre d'administrador, i s'oblida de seguida |
| `task` | per a les eines de fitxers: una vegada per cada cosa que demana la persona (fins que acaba el torn). Una ordre de **shell** com a administrador pregunta sempre de nou |
| `minutes` (per defecte) | per a les eines de fitxers: una vegada, i sudo la recorda 5 minuts (`/etc/sudoers.d/00-osyr-defaults`). Una ordre de **shell** com a administrador pregunta sempre de nou |

El valor és a `/etc/osyr/security.conf` (`SUDO_PASSWORD=`). Un fitxer que falta dona el valor per defecte; un valor il·legible o
mal escrit dona el **més estricte**, `always` (`parse`). El xat crida `verify()` abans d'una ordre d'administrador,
`after_command()` després de cada crida a una eina i `turn_ended()` quan acaba el torn.

Dos punts ho mantenen honest. Primer, una ordre que *no* s'ha aprovat com a administrador s'executa en una sessió nova sense
terminal (`run` a `shell.py`, `admin=False`), de manera que no pot fer servir la contrasenya que sudo recorda. Segon, canviar
l'ajust és en si mateix vigilat: `osyr sys sudo always|task|minutes` demana sempre primer la contrasenya a la persona (després de
`sudo -k`), el xat mai no hi ofereix «sempre», i el fitxer només l'escriu la segona meitat de l'ordre, arrencada
sota `sudo` amb `--elevated`.

## La tanca del terminal i el que una línia deixa enrere {#fence}

Un sol fet causava dos riscos: una ordre del model comparteix amb la persona el terminal del xat. Una línia podia imprimir-hi una falsa pregunta de contrasenya o llegir les tecles premudes, i una feina que una línia d'administrador va deixar en marxa podia fer servir la contrasenya que sudo recorda per a aquell terminal. Des de la v0.65.0 quatre capes ho resolen.

- **Sense agent de claus.** Una línia arrenca sense `SSH_AUTH_SOCK` ni `SSH_AGENT_PID`: l'agent SSH de la persona signaria sense demanar la frase de pas. Tampoc no rep el tiquet de la petició per al navegador (`FALKEN_GRANT*`, `line_env`).
- **Una línia sense drets d'administrador queda tancada pel nucli.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence.py}} construeix un conjunt de regles de Landlock que permet tot excepte els dispositius de terminal (`/dev/pts`, `ptmx`, `tty` i el dispositiu de consola o sèrie del mateix xat, trobat pel seu número de dispositiu); {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence_exec.py}} l'aplica, amb `no_new_privs`, just abans que arrenqui bash. El nucli jutja el fitxer on porta una ruta, així que cap manera d'escriure-la l'esquiva. On falta Landlock o falla el llançador, la línia no s'executa tret que es pregunti a la persona per aquella mateixa línia, sense «sempre». El preu: els programes que creen un terminal propi (`tmux`, `screen`, `script`, `ssh -t`) i els ajudants setuid (`swaylock` o `podman` a mà) no funcionen des de la shell de l'assistent; les eines `osyr` del bloqueig i la caixa no estan tancades.
- **Una línia amb drets d'administrador conserva el terminal**, perquè sudo el necessita, així que no es pot tancar. `terminal_reach` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} rebutja el que pot llegir: una paraula que és o pot ser un dispositiu de terminal (també construïda amb variables, patrons, enllaços o `$(...)`), i `sudo -S` i `-A`. Aquesta comprovació no és completa; el control és l'aprovació de la persona de la línia que se li mostra.
- **Cada línia d'administrador corre en un grup de control propi** (`_admin_line` i `end_line` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/line_exec.py}}): es llança amb `systemd-run --user --scope`. Quan la línia acaba, vença el temps o s'interromp, el xat fa que el nucli acabi tot el que hi ha al grup (`cgroup.kill`), escombra la sessió del terminal buscant el que la línia ha arrencat (`sweep`, `strays`) i executa `sudo -k`. Res del que deixa una línia d'administrador continua en marxa ni conserva la contrasenya, i per això `task` i `minutes` ja no s'arrosseguen entre dues ordres de shell com a administrador. A la imatge, si no es pot crear el grup la línia es rebutja; un romanent que no es pot matar fa que es rebutgi la línia d'administrador següent. El xat mateix no és bolcable (`protect_self`).
- **Les línies que demanen a un programa fora de la tanca que actuï** (`systemd-run --user`, `at`, una entrada de cron, `dbus-send`, prémer tecles) pregunten sempre (`swaymsg exec` es refusa, [[guards#signals]]), mai ofereixen «sempre» i diuen per què (`outside`). Una ordre `swaymsg` que anomena una finestra del navegador (`osyr-browser`, i els ids que havia tingut) també pregunta (`BROWSERS_REASON`), perquè les eines de navegador de l'assistent treballen a la finestra de navegador que la persona va mirar per última vegada, i moure el focus ho canviaria. `crontab`, `osyr-status` i `osyr-firstboot` criden ells mateixos `sudo -n`, que la tanca aturaria, així que només corren en formes senceres conegudes (`wrapper_shape`), en una sessió sense terminal.

Els comptes són de la persona: les eines de comptes i els fitxers que defineixen qui existeix i qui administra (`useradd`, `passwd`, `usermod`, `/etc/passwd`, les regles de sudo, `pam.d`...) es rebutgen amb `USER_ONLY`, i es diu al model que remeti a `osyr people`. `account_line` llegeix la línia com ho farà bash, i una xarxa de seguretat (`backstop`) rebutja el que no pot llegir sencer sempre que la línia correria amb els drets.

Sense cobrir: una falsa finestra de contrasenya dibuixada a l'escriptori; un romanent que es mou a un altre grup de control i crida `setsid`; el codi que executa un intèrpret; i qualsevol programa arrencat fora de la tanca, que corre amb tots els drets de la persona.

## L'editor que no s'obre mai: `no-editor` {#no-editor}

El shell de l'assistent no té teclat. Un programa que obre un editor per si mateix (`crontab -e`, `git commit` sense
missatge, `systemctl edit`, `visudo`) esperaria fins al límit de temps. `run` a `shell.py` posa `EDITOR`, `VISUAL`,
`GIT_EDITOR`, `SYSTEMD_EDITOR` i `FCEDIT` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/no-editor}}, un script de cinc línies
que imprimeix què fer en comptes d'això («write the file with a command...» (escriu el fitxer amb una ordre...)) i surt amb un error. El classificador bloqueja
els casos evidents per endavant (`wants_editor`, amb pistes com `HINT_CRON` i `HINT_GIT_MESSAGE`); `no-editor` agafa
els que no ha vist. `shell.py` també posa `LC_ALL=C`, cap paginador i cap color, de manera que la sortida sigui la mateixa en qualsevol
llengua, i retalla el que veu el model (2.800 caràcters de sortida, 700 d'errors; el total es desa en un fitxer,
es conserven els 20 més nous).

## El que això no protegeix {#limits}

- **És una llista, no una paret.** Una ordre que entén malament, o un programa que no coneix, es pregunta; una
  persona decidida que digui que sí a tot no s'atura, ni tampoc una ordre nociva que la persona aprova.
- **El compte de la persona mateixa.** Tot el que s'executa ho fa com aquella persona. Pot esborrar els fitxers d'aquella persona un cop
  la persona diu que sí.
- **Les lectures només es segueixen en part.** Un patró amb més de 5.000 coincidències, o un camí a través de `/proc/<pid>/cwd`, fa que una
  ordre pregunti en lloc de ser comprovada.
- **«Sempre» és una comoditat** que amplia el que s'executa sense pregunta; `/permissions` és com revisar-ho.
- **Les eines d'escriptura són apagades per defecte**, i les seves preguntes segueixen les mateixes regles que les del shell.

El shell és una de les portes. El que pot fer una *aplicació* (Notes, Mail), i a qui es pregunta, és feina de l'amfitrió
de Falken ([[falken-apps]]); les ordres `osyr` tenen les seves pròpies preguntes dins d'`osyr-chat`. Tot el camí d'una sola
petició és a [[when-you-ask]].
