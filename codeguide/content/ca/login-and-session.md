---
id: login-and-session
title: La pantalla d'inici de sessió, la sessió i la pantalla de bloqueig
short: Inici de sessió i sessió
summary: Qui inicia sessió i com: osyr-getty a tty1, la pantalla d'inici de sessió de greetd dibuixada en un terminal, les piles de PAM, osyr-session arrencant sway, els serveis propis de la persona un cop oberta la seva carpeta personal, tancar la sessió i la pantalla de bloqueig.
commit: c938481d
---

## Per què existeix aquesta peça {#why}

Després que l'ordinador arrenqui, algú ha de decidir qui té permís per fer-lo servir, i després arrencar l'escriptori d'aquesta persona. A
OSYR això ha de funcionar en tres situacions diferents:

- al **llapis USB**, on hi ha una persona, `osyr`, i cap contrasenya: l'escriptori ha d'aparèixer sense més;
- en un **disc instal·lat**, on cada persona té una contrasenya i una carpeta personal xifrada ([[people-and-homes]]): una pantalla d'inici de
  sessió ha de llistar les persones, comprovar la contrasenya i passar-la al programa que obre la carpeta personal;
- quan alguna cosa **es trenca** (no hi ha targeta gràfica, la pantalla gràfica es bloqueja): ha de continuar havent-hi una manera d'entrar.

Una segona feina va al costat de la primera: quan una persona s'allunya de la taula, o l'ordinador s'adorm, la pantalla s'ha de bloquejar, i
la pantalla bloquejada ha de dir què cal fer.

El disseny és una cadena de programes petits, cadascun amb una sola feina i fiant-se tan poc com pot. Tot l'esdeveniment, pas
a pas, s'explica a [[when-you-log-in]]; aquest capítol explica cada peça de la cadena i on viu.

## La cadena d'un cop d'ull {#chain}

| Peça | Fitxer | S'executa com a | Feina |
| --- | --- | --- | --- |
| `osyr-getty` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}} | root | decideix com inicia sessió la gent a tty1, arrenca greetd, el vigila, recorre a l'inici de sessió de text |
| greetd | {{file:package/greetd/greetd.mk}} | root, després la persona | el dimoni d'inici de sessió: parla amb PAM i arrenca la sessió |
| `osyr-greeter` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} | `osyr-greeter` | la pantalla mateixa: cage i foot, la llista de noms, el camp de contrasenya |
| `login.py` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} | els dos costats | el que comparteixen la pantalla i les consoles: l'aspecte, les paraules, el client de greetd |
| piles de PAM | {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} i altres | dins de greetd | comproven la contrasenya, compten els errors, obren la sessió |
| `osyr-session` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} | la persona | el primer programa de la sessió: avisos, després sway |
| `osyr-console` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} | la persona | la finestra que sway obre primer: les preguntes de la primera arrencada, després l'assistent |
| la pantalla de bloqueig | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py}}, swaylock | la persona | la pantalla quan hi ha inactivitat o l'ordinador dorm |

### Paraules que es fan servir aquí {#terms}

- **tty1** és la primera consola de text. A OSYR és on es mostra l'inici de sessió, fins i tot quan la imatge és
  gràfica.
- **greetd** és un petit dimoni d'inici de sessió. No dibuixa res: un programa separat (el «greeter», la pantalla de benvinguda) li demana, per un
  sòcol local, que faci entrar algú.
- **PAM** és la biblioteca de Linux que executa les comprovacions d'un inici de sessió: una llista de mòduls en un fitxer de `/etc/pam.d/`.
- **cage** és una pantalla gràfica mínima que mostra un programa a pantalla completa. **foot** és un terminal. La pantalla d'inici de
  sessió és un programa de text dibuixat dins de [[glossary#foot|foot]] dins de [[glossary#cage|cage]].
- **sway** és l'escriptori ([[desktop]]); **swaylock** és el programa que el bloqueja.

## Decidir com s'inicia la sessió: osyr-getty {#getty}

En un Linux normal, un programa anomenat `agetty` mostra «login:» a [[glossary#tty1|tty1]]. OSYR ho canvia amb un drop-in de systemd,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/autologin.conf}}: executa `osyr-getty` en lloc d'`agetty`, amb `Restart=always` i `RestartSec=0`, de manera que quan acaba systemd l'arrenca de nou a l'instant. Així
torna la pantalla d'inici de sessió després que una persona tanqui la sessió.

`osyr-getty` és un script de shell. La seva primera decisió és **instal·lat o no**: el disc compta com a instal·lat quan
existeix `/etc/osyr/install.conf` o `/etc/fstab` munta `/home`.

- No instal·lat (el llapis USB): executa `agetty --autologin osyr`. Aquest és el comportament antic, sense canvis.
- Instal·lat: sempre amb contrasenya, amb una persona o amb diverses.

Per a un disc instal·lat tria després la pantalla (`screen_choice`): gràfica, o l'inici de sessió de text amb un motiu. L'inici de sessió de
text es tria quan la línia del kernel té `osyr.login=text`, quan ja ha passat una fallada gràfica en aquesta
arrencada (`/run/osyr/greeter-failed`), quan falten [[glossary#greetd|greetd]], el greeter, cage, foot o la configuració, quan el
compte `osyr-greeter` no existeix, o quan no hi ha ningú a la llista. Les mateixes decisions es poden mostrar sense canviar
res: `osyr-getty --decide`, `--decide-screen`, `--people` i `--home` (les fan servir les proves i `osyr-hwtest`).

Qui apareix a la llista ve de `listed`, que crida `multiuser.people()` ([[people-and-homes#roles]]). Només llegeix
`/etc/passwd` i `/etc/group`, mai l'interior d'una carpeta personal. Si no troba ningú (una màquina els comptes de la qual han perdut el
grup), recorre als noms que dona `install.conf` a `ADMINS=` i `LOGIN_USER=`.

:::why
Tota fallada acaba a l'inici de sessió de text senzill, mai en una consola sense contrasenya i mai en un ordinador
bloquejat per a tothom. Per això `osyr-getty` és un script de shell amb poques dependències: és l'última línia de defensa, de manera que ha de
funcionar quan els programes Python, els gràfics o greetd no ho fan.
:::

### Abans que aparegui la pantalla {#getty-before}

Per al camí gràfic, `graphical()` fa aquests passos per ordre:

1. Espera una targeta gràfica real, fins a `GPU_WAIT` = 45 segons (`gpu_ready`). Ignora el framebuffer simple del
   microprogramari (`simpledrm`, `efifb`...) perquè en alguns ordinadors el controlador real el substitueix uns segons més tard, i
   una pantalla dibuixada sobre l'antic mor. Si no en ve cap altre, fa servir el framebuffer simple; si no hi ha cap targeta, es
   dona per vençut (codi 2).
2. Executa `sweep`: `osyr-homekey sweep` (limitat a `SWEEP_WAIT` = 30 segons) treu les claus de tothom que no té
   la sessió iniciada ([[people-and-homes]]).
3. Executa `close_homes`: cada carpeta personal es posa en mode 0700, i les carpetes pròpies d'OSYR que hi ha dins també es tanquen
   (`ownfolders.py`). No es llegeix res dins d'una carpeta personal.
4. Escriu la llista de noms a `/run/osyr/login-users` (`write_users`).
5. Treu les antigues marques de preparat, sessió i recuperació, i arrenca greetd amb
   {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.

### Vigilar la pantalla {#getty-watch}

Després `osyr-getty` es queda i vigila greetd. Espera el **fitxer de preparat** de la pantalla; si la pantalla no ha aparegut en
`SHOW_WAIT` = 180 segons, atura greetd. Després, cada 2 segons comprova que el fitxer de preparat s'hagi tocat
dins dels últims `STALE` = 60 segons (la pantalla el toca cada 5 segons, `HEARTBEAT` a `osyr-greeter`). Un fitxer caducat
vol dir que la pantalla s'ha congelat: greetd s'atura. Mentre una persona té la sessió iniciada, existeix el **fitxer de sessió** de la pantalla i
la vigilància es pausa. Quan el fitxer de preparat torna després d'una sessió, es tornen a netejar les carpetes personals de la gent i la llista es
reescriu.

Si greetd acaba o s'atura, `osyr-getty` registra per què (`no-graphics-card`, `cannot-write-run`,
`greetd-ended-N`, `screen-not-shown`, `screen-stopped`) a `/run/osyr/greeter-failed`, acaba els processos que ha deixat la pantalla
(`loginctl terminate-user osyr-greeter`), torna a posar tty1 en mode text, imprimeix «the login screen is not
available (why); log in here.» (la pantalla d'inici de sessió no està disponible (motiu); inicia la sessió aquí) i executa `agetty`.

Hi ha un cas que no és una fallada: **«Forgot your password?»** (Has oblidat la contrasenya?). Quan la persona el tria, la pantalla escriu el seu
fitxer de recuperació i acaba. `osyr-getty` ho veu, i executa la consola de recuperació en aquest mateix tty, com a root
(`recover_console` a `login.py`, vegeu més avall). Després surt, i systemd l'arrenca de nou, de manera que la pantalla
torna.

## greetd i la seva configuració {#greetd}

greetd el compila [[glossary#buildroot|Buildroot]] a partir de {{file:package/greetd/greetd.mk}} (versió 0.10.3, només el dimoni, escrit en
Rust). La seva configuració, {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}, diu això: fes servir el terminal
virtual 1; fes servir el servei [[glossary#pam|PAM]] `greetd` per a la sessió de la persona; executa `/usr/lib/osyr/osyr-greeter` com a usuari
`osyr-greeter` amb el servei PAM `greetd-greeter`. greetd no és un servei de systemd per si sol:
`osyr-getty` l'arrenca com a fill.

### El compte propi de la pantalla {#greeter-account}

La pantalla d'inici de sessió s'executa com a `osyr-greeter` (uid 970, `board/osyr/users.txt`): sense contrasenya, sense carpeta personal, shell `/bin/false`.
Tres fitxers més la limiten:

- {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}}: greetd obre la sessió d'aquest compte sense preguntar
  res, però igualment crida el pas de credencials de PAM. La pila només té èxit per a `osyr-greeter`
  (`pam_succeed_if.so user = osyr-greeter`), de manera que cap altre compte pot iniciar sessió d'aquesta manera.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/user-970.slice.d/osyr-greeter.conf}}: sense xarxa IP
  (`IPAddressDeny=any`), com a màxim 400 MB de memòria i 128 tasques, i només dispositius de terminal, gràfics i d'entrada.
- {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-greeter.conf}}: crea `/run/osyr-greeter` (mode 0750), la
  carpeta de treball de la pantalla, i posa cada carpeta personal de `/home` en mode 0700.

{{file:board/osyr/rootfs-overlay/etc/systemd/logind.conf.d/osyr-greeter.conf}} posa `KillUserProcesses=yes`: quan una
sessió acaba, no queda res d'aquell usuari en marxa. Per a l'usuari de la pantalla això neteja; per a les persones treballa
al costat d'`osyr-homekey close`, que acaba ell mateix els seus programes abans de bloquejar la carpeta personal ([[people-and-homes#sweep]]).

## La pantalla: osyr-greeter {#greeter}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} és un sol fitxer Python amb tres modes.

**L'iniciador** (sense argument, `launch`). Primer aplica un filtre a les seves pròpies crides al sistema
(`restrict_sockets` a `login.py`): a partir d'aquí, ell i tot el que arrenca només poden crear sòcols Unix i netlink, i
`io_uring` es rebutja. Netlink és com la pantalla llegeix el nom del wifi del kernel sense cap xarxa IP
(`wifi_ssids`). Després llegeix l'aspecte, tria la disposició del teclat, pregunta a `osyr-gpu-probe` si la targeta gràfica
funciona (si no, `WLR_RENDERER=pixman`, dibuixant amb el processador), i arrenca
`cage -d -s -- foot -c /etc/osyr/greeter/foot.ini ... osyr-greeter --screen`. Si cage falla, ho intenta una vegada més,
dibuixant amb el processador (pixman): quan va fallar abans que aparegués la pantalla, o quan la targeta gràfica va desaparèixer
sota una pantalla que ja havia aparegut. Les opcions de foot porten els colors de la persona; el fitxer
{{file:board/osyr/rootfs-overlay/etc/osyr/greeter/foot.ini}} té el tipus de lletra, el mode de pantalla completa i un color fosc de reserva.

**La pantalla** (`--screen`, classe `Screen`). Llegeix les persones amb `login.login_users()`, mostra el logotip com a
imatge sixel (una manera de dibuixar una imatge en un terminal), els noms, el camp de contrasenya, el rellotge, la versió i el
nom de la xarxa. Les tecles de fletxa o Tab trien un nom; Intro a l'últim element, «Forgot your password?», acaba la pantalla a
propòsit. Al camp cada caràcter es mostra com un asterisc, i Esc torna a la llista. En prémer Intro, `Screen.submit`
crida `login.login()` i, després de la tercera contrasenya errònia, espera (`login.backoff`: 5, 10, 15 ... com a màxim 30
segons, a més de la demora pròpia de PAM). Cada pas va al diari (etiqueta `osyr-greeter`), mai la contrasenya.

La pantalla torna a llegir la llista de persones cada `PEOPLE_EVERY` = 2 segons: a `screen` se li dona `login.login_users` com a `people`, així que una persona afegida o treta amb `osyr people` apareix sense reiniciar l'equip. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter#Screen.refresh_users}} conserva la llista anterior quan la nova és buida (així sempre hi ha algú amb qui entrar) o és igual. Si es treu la persona de qui s'està escrivint la contrasenya, la pantalla torna a la llista; la selecció es queda al mateix nom. Si no es pot llegir la llista, s'anota al diari una vegada per tipus d'error i la llista queda com estava.

**La vista prèvia** (`--preview THEME ACCENT LANG`): la mateixa pantalla sense greetd. {{file:scripts/login-preview.sh}} l'executa
en un contenidor per fer les imatges de les pantalles d'inici de sessió i de bloqueig per a la documentació (necessita Docker i no forma
part de la imatge).

### El que la pantalla comparteix amb la resta: login.py {#login-py}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} conté el que necessiten tant la pantalla com les consoles de text.
A part de la imatge del logotip, dibuixada amb Pillow, només fa servir la biblioteca estàndard i els mòduls propis d'OSYR.

- **El mirall.** La pantalla ha de semblar-se a l'escriptori de la persona (tema, color d'accent, llengua, teclat), però no
  ha de llegir mai la carpeta personal d'una persona. Per això la sessió de la mateixa persona copia quatre ajustos en un fitxer del sistema,
  `/var/lib/osyr/login-look.conf` (`MIRROR`). El programa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-sync}}
  ho fa a cada inici de sessió (`osyr-session` l'executa en segon pla), i les ordres de l'aspecte criden
  `login.sync_later` després de cada canvi. `sync` escriu mitjançant l'ajudant de root `osyr-settings-root login-look`, i
  `mirror_text` rebutja tot el que és fora de les llistes fixes, de manera que res del que escriu una persona arriba al fitxer. `read_mirror`
  el llegeix estrictament: tot el que és desconegut passa al valor per defecte. Abans del primer inici de sessió, `screen_look` agafa la llengua
  de `/etc/locale.conf` i el teclat del mapa de teclat de la consola.
- **Les paraules.** `WORDS` conté els missatges de la pantalla en set llengües; `colours` conté la paleta de cada aspecte
  ([[desktop]]).
- **El client de greetd.** `Greetd` parla amb el sòcol de greetd (`$GREETD_SOCK`): una longitud de 4 bytes en l'ordre de bytes de la
  màquina, després JSON. `login()` fa un intent: `create_session`, després `post_auth_message_response` amb la contrasenya,
  després `start_session` amb l'ordre `/usr/bin/osyr-session --login`. Retorna `ok`, `wrong` o `error`. Una
  pregunta que aquesta pantalla no pot respondre (una pregunta visible, un segon secret) cancel·la la sessió.
- **Les consoles de text al voltant d'un inici de sessió** (vegeu «Quan alguna cosa va malament amb la carpeta personal o la contrasenya», més avall).

## Les comprovacions: les piles de PAM {#pam}

Les piles de PAM són llistes de línies; cada línia anomena un mòdul i diu què fer amb la seva resposta. OSYR en porta aquestes:

| Fitxer | Fet servir per | Nota |
| --- | --- | --- |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} | la sessió de la persona mitjançant la pantalla d'inici de sessió | la comprovació completa, més avall |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/login}} | la consola de text i l'inici de sessió automàtic del llapis | la mateixa pila que `greetd` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}} | la sessió pròpia de la pantalla | només té èxit per a `osyr-greeter` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/system-auth}} | `passwd`, `chpasswd` i les eines shadow | `pam_unix` senzill |

Dos inicis de sessió que fan servir una pila vol dir que sempre comproven de la mateixa manera. A `greetd` i `login` l'ordre és:

1. **auth**: `pam_faillock preauth` (el compte és bloquejat?); si ho és, `pam_exec` executa `osyr-login-locked` i l'inici de sessió
   s'atura; després `pam_unix` comprova la contrasenya; una errònia es compta (`authfail`), una correcta esborra el compte
   (`authsucc`); després `pam_osyr_home stash` guarda la contrasenya a la memòria per al pas de sessió. Els salts `[success=1 ...]`
   compten línies d'un mateix tipus; les proves els tornen a calcular (`tests/login_cases.py`).
2. **account**: no bloquejat ni caducat; la persona és al grup `osyr-people`; i `pam_osyr_home check` mira el seu
   [[glossary#key-file|fitxer de clau]]. Si falta, no es rebutja l'inici de sessió: `check` passa, `open`, més avall, no pot obrir la carpeta personal, i la
   sessió s'obre bloquejada (`osyr-session --locked-home` ho diu).
3. **password**: per a una persona, un canvi de contrasenya mitjançant PAM es denega (`pam_deny`), perquè canviar-la també ha de
   tornar a embolcallar la clau de la carpeta personal: això només ho fa `osyr-homekey`.
4. **session**: límits, entorn (inclosa la llengua de `/etc/locale.conf`), `pam_systemd` (registra la
   sessió a [[glossary#logind|logind]] i fa `/run/user/<uid>`), i per últim `pam_osyr_home open`, que desbloqueja la carpeta personal. El
   mòdul s'explica a [[people-and-homes]].

{{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}} fixa el bloqueig: `deny = 10` contrasenyes errònies dins de
`fail_interval = 900` segons bloquegen el compte durant `unlock_time = 300` segons. Root mai no es bloqueja. El recompte és a
`/run/faillock`, de manera que un reinici l'esborra. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-locked}} imprimeix el
missatge de «bloquejat» a la llengua de la persona (llegida del mirall, mai de la carpeta personal), escriu una línia al registre del sistema,
i surt sempre amb 1.

## La sessió: osyr-session i osyr-console {#session}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} és un script de shell que s'executa dues vegades en un inici de sessió.

- **`osyr-session --login`**: el que arrenca greetd. Viu a `/usr`, no a la carpeta personal de la persona, de manera que pot executar-se fins i tot
  quan la carpeta personal no s'ha obert. Si `OSYR_HOME_LOCKED=1` (posat pel mòdul PAM), mostra l'avís «your home could not be
  opened» (la teva carpeta personal no s'ha pogut obrir) i acaba. Després la seva funció `forced_change` executa els passos del primer inici de sessió: si `OSYR_MUST_CHANGE=1` (un
  administrador ha fet o reiniciat la contrasenya), una contrasenya pròpia de la persona i una frase de recuperació pròpia
  (`forced_change_main`; deixar-ho buit o quedar-se sense intents acaba la sessió); en cas contrari, si el fitxer de recordatori
  `~/.local/state/osyr/phrase-due` hi és, només la frase que es deu encara (`phrase_due_main`, que mai no acaba la
  sessió). Després exporta `OSYR_MUST_CHANGE=done`, de manera que res s'executa dues vegades, i arrenca el shell d'inici de sessió de la persona.
- **`osyr-session`** (des de `~/.bash_profile` a tty1): llegeix la llengua de la persona, crea `~/.local/state/osyr`
  amb mode 0700, actualitza els fitxers de shell (`osyr-skel-sync`), arrenca `osyr-login-sync` i `osyr-notices show` en
  segon pla, espera la targeta gràfica, executa `osyr-gpu-probe` (sense un controlador 3D utilitzable posa
  `WLR_RENDERER=pixman`, perquè el model necessita els fils del processador), i arrenca
  `sway -c /etc/sway/config`. Si sway falla amb «Found 0 GPUs» o «Failed to create renderer», ho reintenta una vegada. El
  registre és `~/.local/state/osyr/sway.log` (més avall, «Un registre que es manté petit»). Com acaba és a «Tancar la sessió», més avall.
- **`osyr-session --first-login`**: només els passos del primer inici de sessió, per a un inici de sessió en una **consola de text** (tty2, la línia
  sèrie, l'inici de sessió de text de tty1). {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-home.sh}}, que `/etc/profile` llegeix
  abans dels fitxers propis de la persona, l'executa quan el mòdul PAM ha posat `OSYR_MUST_CHANGE=1` o el recordatori `phrase-due` hi
  és; deixar la contrasenya buida (o Ctrl+D) tanca la sessió, com a la pantalla. Ctrl+C i Ctrl+\ s'ignoren durant
  aquests passos (el fitxer inicia l'ajudant des d'un subshell que els ignora, i després `exec`): un shell d'inici de sessió el fill del qual
  hagués mort per Ctrl+C deixaria de llegir `/etc/profile` i donaria un shell, que ometria el canvi. Quan el mòdul PAM ha posat `OSYR_HOME_LOCKED=1`, el mateix
  fitxer imprimeix l'avís «home could not be opened», va a `/` i deixa la consola oberta, perquè
  un administrador la pot necessitar per fer reparacions. No fa res en un terminal gràfic (`WAYLAND_DISPLAY` posat), en un shell
  que no és interactiu, o un cop `OSYR_MUST_CHANGE=done`.

Els dos camins, `osyr-session --login` de la pantalla (després de `forced_change`) i `osyr-home.sh` en una consola de text amb la carpeta personal oberta (després d'aquests passos, si n'hi ha hagut), arrenquen `osyr-user-units` en segon pla (a sota).

#### Un registre que es manté petit: osyr-logcap {#logcap}

`sway.log` desa la sortida de sway i la sortida d'errors de cada programa que sway inicia. Després d'una represa de la
suspensió, un error gràfic es va repetir 18.567 vegades, 3,7 MB en una tarda. Per això `osyr-session` inicia sway a
través de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-logcap}} (codi a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logcap.py}}), a la seva funció `run_sway`:

- una línia es compara sense la seva marca d'hora i amb els números en blanc (`key_of`); les primeres `REPEAT_FIRST`
  (5) vegades s'escriu tal com ha arribat, després només es compta, i una línia «(the next line repeated, N more
  times so far: ...)» s'escriu quan el compte arriba a 10, 100, 1000..., i «(a line repeated N more times in all: ...)» al final per a les altres;
- el fitxer deixa de créixer a `CAP` (1 MiB; una línia, amb el nom del registre, ho diu); les darreres `TAIL_LINES` (200) línies continuen a `sway.log.tail`, que
  es reescriu cada pocs segons i al final, de manera que el final d'una sessió llarga encara hi és;
- el registre és un fitxer propi de la persona (0600, mai no se segueix a través d'un enllaç); una escriptura que falla
  atura el registre, mai sway. SIGTERM, SIGHUP, SIGINT i SIGQUIT es passen a sway.

El codi de sortida és el de sway, de manera que els reintents de més amunt continuen funcionant. `osyr-logcap` crea un
fitxer «preparat» tan bon punt sway ha arrencat: una fallada abans d'això (l'ajudant falta o no es pot executar, o el
codi 125, no s'ha pogut obrir el registre) és del mateix ajudant, i `osyr-session` llavors inicia sway escrivint ell
mateix el fitxer, com abans. Un cop sway ha arrencat, aquesta alternativa mai no l'inicia una segona vegada.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} és el que sway executa a la seva primera finestra ([[desktop]]):
arrenca `osyr-firstboot`, i si ha acabat, l'assistent `osyr-chat` ([[assistant]]) en un bucle. En sortir de
l'assistent s'ofereix Intro per tornar-lo a obrir, o `shell` per quedar-se en un terminal. Des de la v0.76.0 el que s'ha escrit o enganxat abans d'aquest oferiment, o abans d'obrir una shell, es descarta (`drop_waiting`), i una línia enganxada espera l'Intro.

### Els serveis propis de la persona: osyr-user-units {#user-units}

`pam_systemd` arrenca el gestor d'usuari de systemd de la persona (`systemd --user`) i l'espera, i només després
`pam_osyr_home open` afegeix la clau de la carpeta personal, uns tres segons més tard. Quan el gestor arrenca, llegeix
les seves carpetes d'unitats i calcula què vol `default.target`: amb la carpeta personal encara tancada no pot llegir
`~/.config/systemd/user`. Així, els serveis i temporitzadors que una persona havia fet, els enllaços de
`systemctl --user enable` (també a unitats incloses a `/usr/lib/systemd/user`, com `osyr-call-ring` o
`osyr-sync.timer`), cada `osyr schedule` i `~/.config/environment.d` eren invisibles en iniciar la sessió, i una unitat
inclosa amb una condició que mira a la carpeta personal (`osyr-call.service`) se saltava. Vist en un portàtil el 17 Dec
2026: dues unitats activades només van arrencar després d'un `systemctl --user restart` a mà.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-user-units}} (codi a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py}}) ho repara un cop oberta la carpeta personal.
S'executa com la persona, mai com a root, i mai quan `OSYR_HOME_LOCKED=1`:

1. `systemctl --user daemon-reload`: el gestor torna a llegir les seves carpetes, els enllaços i `environment.d`.
2. `to_start` recorre el que arrossega `default.target` (Wants, Requires, Upholds) a través de cada unitat que
   funciona o encara espera per arrencar, i es queda cada unitat que aquest gestor **mai** no ha arrencat: inactiva,
   sense cap feina a la cua i amb `InactiveExitTimestampMonotonic` igual a 0 (systemd conserva aquest temps en una
   recàrrega).
3. Un `systemctl --user start --no-block` per a cadascuna d'aquestes unitats, de manera que una que ni tan sols es pot
   posar a la cua (requereix una unitat que no existeix) falla sola. `names_of` llegeix els noms desfent les cometes de
   systemd: un nom escapat, com la instància d'una plantilla feta amb `systemd-escape`, arriba entre cometes dobles i
   amb la barra inversa doblada.
4. `wireplumber_state` arregla els ajustos de so. WirePlumber (el programa que tria els dispositius de so i desa els
   seus volums) arrenca amb el gestor, abans que s'obri la carpeta personal; no podia crear
   `~/.local/state/wireplumber` («Required key not available») i no ho tornava a provar, de manera que els volums, el
   nivell del micròfon i el dispositiu per defecte s'oblidaven a cada inici de sessió (vist en un portàtil amb la v0.72,
   22 de desembre de 2026). Ara la carpeta es crea aquí (0700), i WirePlumber es reinicia **una vegada** (`--no-block`)
   només quan el journal de la seva execució actual (el seu `InvocationID`, llegit per `journal_has_failure`) mostra
   aquesta fallada (`WP_FAILED`). Sense fallada al journal es deixa en pau, de manera que un inici de sessió posterior
   en la mateixa arrencada mai no reinicia un WirePlumber sa. El WirePlumber de la pantalla d'inici pertany a un altre
   compte i no es toca.

Res no arrenca dues vegades: una unitat que funciona, un oneshot que ja s'ha executat, una unitat que ha fallat i una
que la persona ha aturat tenen totes un temps i es deixen estar. Un simple `systemctl --user start default.target` es
va provar i es va descartar: tornava a executar un oneshot ja acabat i no arrencava els temporitzadors nous, perquè
`timers.target` ja era actiu. Dos inicis de sessió al mateix moment es van alternant amb un pany a
`$XDG_RUNTIME_DIR/osyr`. El resultat és una línia `user-units` a `tools.log` ([[diagnostics]]); un error mai no atura
l'inici de sessió. Arrencat des de l'arbre, per exemple per una prova a l'ordinador d'un desenvolupador, no fa res
llevat que la prova ho demani (`OSYR_USER_UNITS_TREE=1`), de manera que mai no toca el gestor propi del
desenvolupador.

S'executa una vegada per inici de sessió: el primer shell d'entrada exporta `OSYR_USER_UNITS=started`, de manera que un
`bash -l` niat o una finestra de tmux no el tornen a executar, i `sudo -i` (root) mai no l'executa. La línia
`user-units` de `tools.log` porta només comptes, per exemple `ok OK "3 started, 0 failed, 0 skipped"`, o
`partial PARTIAL` quan una unitat ha fallat; skipped compta els noms que no són noms d'unitat, i ", walk cut" diu que
el límit de 1000 unitats ha tallat el recorregut. ", wireplumber restarted" (o "restart_failed") s'afegeix quan el pas 4 l'ha reiniciat. Si ni tan sols es pot carregar el codi d'OSYR, el programa deixa
igualment `user-units fail IMPORT` mitjançant `osyr-trace`. `osyr-call-ring` i `osyr-sync.timer` tenen una secció
`[Install]` perquè `enable` funcioni, i continuen apagats per a tothom gràcies a
{{file:board/osyr/rootfs-overlay/etc/systemd/user-preset/10-osyr.preset}}.

### Tancar la sessió {#logout}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-logout}} (codi a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py#main}}) és el que executa Súper+Maj+E ([[desktop]]), i també es pot
escriure al llançador (Súper+D). Primer pregunta, a la llengua de la persona, amb el menú del llançador
(`osyr-menu`): «Cancel» (Cancel·la) és la primera línia, després «Log out» (Tanca la sessió), després els títols de les finestres obertes (`windows()` llegeix
l'arbre de sway; com a màxim `MAX_LISTED` = 8, després «and N more», i N més), perquè el seu treball sense desar es perd. Escape o «Cancel»
no canvia res. En «Log out», `close_browser()` primer fa que OSYR Browser tanqui les seves finestres en ordre mentre
encara tenen una pantalla, perquè puguin tornar la propera vegada ([[the-box#other-browser-quit]]): espera com a màxim 15
segons, gens quan aquest navegador no està en marxa, i una fallada s'anota al registre (`BROWSER_STILL_RUNNING`,
`BROWSER_QUIT_FAILED`) però mai no atura el tancament de sessió. Des de la v0.76.0, el fitxer de marca que s'anomena a continuació ja s'ha escrit abans (`mark()`), perquè allò que es tanca no s'anoti com a tancat. Després `leave()` escriu un fitxer de marca, `$XDG_RUNTIME_DIR/osyr/logout` (mode 0600, mai
mitjançant un enllaç), i executa `swaymsg exit`; si sway no ho accepta, la marca es treu de nou i un avís diu que la
sessió continua oberta. Un `exit` fallit compta igualment com a acceptat si sway ja no respon just després (`sway_answers()` pregunta `swaymsg -t get_version` fins a tres vegades): sway sovint acaba abans d'enviar la resposta a `exit`, i sense això la marca es trauria encara que la sessió s'estigués tancant. `osyr-logout --now` se salta la pregunta. Fora de l'escriptori es nega (sortida 2,
`NOT_IN_DESKTOP`).

Quan sway acaba, `osyr-session` decideix què ha passat. Treu qualsevol marca antiga abans que sway arrenqui i mesura quant
de temps ha estat en marxa sway:

| Com ha acabat sway | Què fa `osyr-session` |
| --- | --- |
| la marca hi és (un fitxer real, no un enllaç) | la persona ha tancat la sessió: surt |
| codi de sortida 0 després d'almenys `QUICK` = 10 segons (`OSYR_SESSION_QUICK`): `swaymsg exit` escrit a mà, logind acabant la sessió | el mateix: surt |
| en un ordinador instal·lat (hi és `/etc/osyr/install.conf`): sway ha funcionat almenys 10 segons i després ha fallat (una caiguda) | diu «the desktop stopped» (l'escriptori s'ha aturat) amb el camí del registre, escriu un rastre (`session crash-end`), espera 5 segons i surt: la sessió acaba, la carpeta personal es bloqueja i torna la pantalla d'inici de sessió |
| sway no ha pogut arrencar o ha acabat en menys de 10 segons, o qualsevol fallada al llapis USB | un shell a tty1 amb el camí del registre i «Type 'exec osyr-session' to retry» (escriu «exec osyr-session» per tornar-ho a provar), l'única manera de reparar, mai un bucle d'inici de sessió |

Un escriptori que s'ha acabat sense `osyr-logout` (la segona i la tercera fila) no ha tancat abans el navegador. Aquest
navegador llavors s'està acabant sol i anota les finestres obertes, de manera que `osyr-session` l'espera (`browser_quit`,
amb el mateix màxim de 15 segons) abans de sortir, ja que el final de la sessió atura tots els programes de cop. Després
d'`osyr-logout` no espera una segona vegada. Quan l'ordinador s'apaga o es reinicia, una unitat del sistema fa aquesta
feina abans que s'aturin les sessions ([[the-box#other-browser-quit]]).

Com que `~/.bash_profile` va arrencar `osyr-session` amb `exec`, la seva sortida acaba l'inici de sessió: PAM tanca la sessió
(`osyr-homekey close` acaba els programes de la persona i treu la clau de la carpeta personal, tret que tingui una altra sessió oberta, [[people-and-homes#sweep]]) i greetd
mostra de nou la pantalla d'inici de sessió, que `osyr-getty` veu com el fitxer de preparat que torna (vegeu «Vigilar la pantalla»). Al llapis USB l'inici de sessió automàtic arrenca de nou l'escriptori.

Una caiguda en un ordinador instal·lat acaba la sessió perquè un shell deixat a tty1 amb la carpeta personal oberta seria una manera
de saltar-se la pantalla de bloqueig (un sway que cau sota swaylock). Un escriptori que mai no ha arrencat sí que rep el shell, ja que
s'hi pot reparar des de la pantalla; no és un bucle, perquè la pantalla d'inici de sessió torna a demanar una contrasenya. Al
llapis USB totes les fallades reben el shell: el seu inici de sessió automàtic arrencaria un escriptori que cau una vegada i una altra. Abans de
la v0.60.0, Súper+Maj+E executava `swaymsg exit` i deixava sempre un shell a tty1, amb la sessió iniciada, per a qui vingués després.

## Quan alguna cosa va malament amb la carpeta personal o la contrasenya {#consoles}

Quatre pantalles de text petites viuen a `login.py`, a la llengua de la pantalla, com a programes de terminal senzills (`Console` llegeix
una resposta amb un temps límit i sense eco per als secrets; l'eco s'apaga abans de mostrar la pregunta, de manera que el que s'escriu després que aparegui ni es veu ni es perd):

| Pantalla | Arrencada per | Quan | Què fa |
| --- | --- | --- | --- |
| `locked_main` | `osyr-session --locked-home` | la carpeta personal no s'ha obert | ho diu, i espera Intro; la sessió acaba |
| `forced_change_main` | `osyr-session` | la contrasenya l'ha posat un administrador (`OSYR_MUST_CHANGE=1`) | demana la contrasenya actual i la nova (dues vegades; la mateixa una altra vegada es rebutja, `SAME_PASSWORD`), després crida `osyr-homekey passwd`, després mostra la nova frase de recuperació pròpia de la persona i en demana dos grups (`own_phrase_step`, [[people-and-homes#must-change]]); 5 intents |
| `phrase_due_main` | `osyr-session` | una frase de recuperació que es deu encara (`phrase-due`) | demana la contrasenya, `osyr-homekey recovery` fa una frase nova, es mostra i s'escriu de nou; si es deixa buit, torna al proper inici de sessió; 3 intents; mai no acaba la sessió |
| `recover_console` | `osyr-getty`, com a root | «Forgot your password?» | demana el nom, la frase de recuperació i una contrasenya nova i crida `osyr-homekey recover`; 3 intents |

Abans de recuperar ningú, `recover_account_ok` pregunta a la pila de compte `osyr-recover` de PAM ({{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}},
[[people-and-homes]]) si el compte es pot recuperar en absolut, mitjançant la biblioteca C amb `ctypes`. Després d'una
recuperació reeixida, `reset_faillock` esborra el recompte d'errors, de manera que els intents erronis de la contrasenya oblidada no
bloquegin la nova. Els secrets només van a l'entrada estàndard de l'ajudant i mai no es registren.

## La pantalla de bloqueig {#lock}

El mateix aspecte es torna a fer servir quan la pantalla es bloqueja. El bloqueig passa en tres situacions:

| Quan | Qui ho demana | Fitxer |
| --- | --- | --- |
| temps d'inactivitat (20 minuts per defecte) | `swayidle`, arrencat per `osyr-idle` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} ([[desktop]]) |
| una tecla, o el bloqueig de logind (la tapa, `loginctl lock-session`) | `osyr-idle lock-now` (Súper+Ctrl+L), `osyr-idle lock-fast` | el mateix |
| abans de cada son | `osyr-sleep-lock`, executat per systemd | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-sleep-lock}} |

Els tres acaben de la mateixa manera: `osyr-idle` executa `osyr-lockimage`, després `swaylock` amb l'aspecte de la persona
({{file:board/osyr/rootfs-overlay/etc/swaylock/config}} per a l'aspecte fosc per defecte; els altres aspectes tenen el seu fitxer a
`/etc/osyr/theme/`). `swaylock` es compila a partir de {{file:package/swaylock/swaylock.mk}} (versió 1.8.6, amb PAM activat).

**La imatge.** swaylock dibuixa un anell però cap text. Per dir a la persona què ha de fer, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-lockimage}}
crida `lockscreen.render` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py#render}}), que dibuixa una
imatge amb Pillow amb la disposició de la pantalla d'inici de sessió: el logotip, el nom de la persona, el lloc de l'anell, «Locked · Type
your password and press Enter.» (Bloquejat · Escriu la contrasenya i prem Intro.), i una línia inferior amb la versió, l'hora del bloqueig i la xarxa. El text és en
set llengües (`WORDS`). No mostra res de privat. L'hora és el moment del bloqueig, no un rellotge en directe, i ho diu
(«Locked at 14:32»). Si el dibuix falla, `osyr-idle` bloqueja sense la imatge: un bloqueig mai no espera una imatge.

:::why
Es podria modificar swaylock perquè dibuixi un rellotge i text. L'explicació pròpia del mòdul per no fer-ho: swaylock és el
programa que guarda la sessió, de manera que un pedaç (codi C) hi corre el risc de deixar la persona davant d'una pantalla sense manera d'entrar. Una
imatge separada, feta per un petit programa Python i mostrada per un swaylock sense modificar, manté petita la guarda. El
preu és que el rellotge no és en directe.
:::

**Està bloquejat?** `lockscreen.is_locked` falla cap al tancat: diu «bloquejat» si el fitxer de marca
`$XDG_RUNTIME_DIR/osyr/locked` existeix, si un swaylock d'aquesta persona està en marxa, o si no ho pot saber. El lector de pantalla
([[desktop]]) el fa servir perquè mai no llegeixi en veu alta el que hi ha darrere del bloqueig.

**Bloquejar abans de dormir.** El ganxo «before sleep» propi de swayidle no pot funcionar aquí: sense polkit, logind no dona
a la persona un inhibidor de son, de manera que el bloqueig venia després de despertar. En canvi, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-sleep-lock.service}}
s'executa com a root abans de `sleep.target` (que l'hi fa arribar
{{file:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/osyr-sleep-lock.conf}}). El programa troba cada
sway d'una persona (uid 1000 o més), demana a cadascun, com a aquella persona, que executi `osyr-idle sleep-lock`, i espera fins que
swaylock escrigui el seu fitxer de preparat amb un swaylock d'aquell escriptori en marxa (`Desktop.locked`). Si no es pot demanar a sway,
fa servir `loginctl lock-sessions`. Espera com a màxim `WAIT` = 8 segons (`OSYR_SLEEP_LOCK_WAIT`); després l'ordinador
dorm igualment, i el diari diu «screen NOT locked» (pantalla NO bloquejada): un portàtil al 3 % no ha de morir despert.

## Quan s'acaba la memòria {#memory}

Quan un portàtil es queda sense memòria, el nucli acaba el programa amb la puntuació més alta: la seva mida més el seu
`oom_score_adj`. En un portàtil de 7 GB amb set pestanyes del navegador va acabar una vegada el so i el bus de
missatges de la sessió abans que la pàgina web gran que ocupava la memòria, perquè systemd dona 200 a tots els serveis
de l'usuari. Ara cada mena de programa té el seu lloc, escrit a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/memorder.py}}: primer OSYR Browser (800, ho posa el seu llançador, com el motor de l'editor de diagrames i el model d'embeddings), després la caixa (700), els models
(600 i 500), els serveis normals de l'usuari i el que executen la persona o l'assistent (100), els serveis del sistema (0) i al final la sessió (-100) i el
bloqueig de pantalla (-200). El navegador escriu 0 per al seu propi procés principal quan s'engega, així que el seu
800 se li dona una segona vegada quan ja està en marxa: al navegador de la persona, l'amfitrió natiu de l'extensió
([[falken-apps#firefox]]); a la còpia de l'editor de Diagrames, un petit programa del mateix editor
([[falken-apps#drawio]]). Els canvis posteriors del mateix navegador estan desactivats per política.

Un programa pot pujar el seu valor, i baixar-lo només fins a un terra que root va donar a un dels seus pares. Per això
els terres es posen des del costat del sistema: l'inici de sessió a tty1 a -200 ({{dir:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/}}), el gestor d'usuari de la
persona a -100 ({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-memorder.conf}}), el valor per defecte dels serveis de l'usuari a 100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user.conf.d/}}), i el bus de missatges, PipeWire i
WirePlumber a -100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user/}}). `osyr-session` posa sway a -100 abans d'engegar-lo, i `osyr-idle` posa swaylock a -200. Si
swaylock acaba igualment, sway manté la pantalla bloquejada, i `osyr-idle` engega un bloqueig nou, que se'n fa càrrec.

Tot el que engega sway n'hereta el -100, així que els programes que executen la persona o l'assistent pugen a 100 en arrencar (`memorder.at_least`): el terminal (`osyr-term`, llevat del que executa el xat), el llançador (`osyr-menu`), cada ordre `osyr`, les línies d'ordres de l'assistent i les aplicacions de Falken. Així un programa desbocat acaba abans que els models i la sessió, mai després.

**systemd-oomd**, que pot actuar abans que el nucli hagi de triar, manté els seus límits a {{dir:board/osyr/rootfs-overlay/etc/systemd/oomd.conf.d/}}
(swap ple al 90 %, o aturat esperant memòria el 40 % del temps durant 15 segons) per a les unitats que demanin ser
vigilades. Cap unitat d'OSYR ho demana, de manera que qui tria és el nucli. L'`oom.txt` de l'informe de problemes
([[diagnostics#diag]]) diu què ha acabat qualsevol dels dos.

## Què protegeix això, i què no {#limits}

- La pantalla d'inici de sessió no pot llegir una carpeta personal i no té xarxa IP; el seu aspecte ve d'una còpia del sistema de quatre ajustos.
- Les contrasenyes errònies es limiten amb faillock (10 en 15 minuts, 5 minuts d'espera) i amb les esperes de la mateixa pantalla.
- Una fallada de l'inici de sessió gràfic acaba sempre en un inici de sessió de text amb contrasenya, mai en una consola oberta.
- El llapis USB **no té contrasenya**: la seva única persona inicia sessió automàticament. Això és deliberat (vegeu
  [[people-and-homes]]).
- El recompte de faillock es guarda a `/run`, de manera que reiniciar l'ordinador l'esborra.
- El bloqueig abans de dormir espera com a màxim 8 segons. Si sway no respon a temps, l'ordinador dorm sense bloquejar, i
  només ho registra el diari.

Tot el camí en una sola història: [[when-you-log-in]]. L'escriptori que arrenca al final: [[desktop]].
