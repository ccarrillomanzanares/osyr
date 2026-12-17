---
id: voice
title: Veu: escoltar, parlar i conversar
short: Veu
summary: Prémer per parlar, el dictat i la conversa sense mans: gravar amb PipeWire, whisper.cpp per a les paraules, veus Piper mitjançant sherpa-onnx per a les respostes.
commit: 1bdfbf54
---

## Per què existeix aquesta peça {#why}

OSYR està pensat per a persones que potser no volen escriure. Per això es pot parlar a l'assistent i ell pot respondre en veu alta. Dues regles donen forma
a tot el codi:

- **La veu no surt mai de l'ordinador.** El reconeixement (de so a text) i la síntesi (de text a so) s'executen sempre en local,
  també quan el model del xat és un proveïdor de fora: només hi va el text (vegeu la capçalera de
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}}). L'àudio no es desa.
- **Ha de funcionar en un ordinador lent i vell.** Gran part del codi tracta de no deixar sense recursos un processador de quatre nuclis: una
  transcripció alhora, models que es mantenen carregats, prioritats baixes, mesurar l'ordinador i triar una manera més lleugera.

Hi ha tres maneres de parlar, i una manera d'escoltar la resposta.

| Manera | Com s'arrenca | Què passa amb les teves paraules |
| --- | --- | --- |
| Prémer per parlar | mantén **Súper+Espai**, parla, deixa anar | el text va al xat obert com si l'haguessis escrit |
| Dictat | mantén **Súper+Ctrl+Espai**, parla, deixa anar | el text s'escriu a la finestra que té el focus |
| Conversa | **Súper+Alt+Espai**, o `/talk` al xat | sense mans: el xat escolta tot el temps i respon en veu alta |
| (el `/voice` del xat) | escriu `/voice`, parla, prem Intro | com prémer per parlar, però grava fins a Intro |

Les tres tecles es fixen a {{file:board/osyr/rootfs-overlay/etc/sway/config}} i totes criden el programa
{{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} (vegeu [[desktop]] per a com [[glossary#sway|sway]] enllaça les tecles).

## Les peces {#pieces}

| Peça | Què és |
| --- | --- |
| **PipeWire** | el servidor de so del sistema. Tota gravació i reproducció hi passa (`pw-record`, `pw-play`). |
| **whisper.cpp** (`whisper-cli`, `whisper-server`) | converteix la veu en text. Compilat per {{dir:package/whisper-cpp/}}, instal·lat a `/opt/whisper`. |
| Veus **Piper**, executades per **sherpa-onnx** | converteixen text en veu natural. Compilat per {{dir:package/sherpa-onnx/}}, que només instal·la el programa `sherpa-onnx-offline-tts` i la seva biblioteca. |
| **espeak** | una veu petita i robòtica: el recurs per a una llengua sense veu Piper, i la veu «ràpida». |
| **Cancel·lador d'eco** | un mòdul de PipeWire que treu la veu pròpia de l'assistent del que sent el micròfon. |

Dos paquets només fan que el maquinari funcioni: {{dir:package/sof-bin/}} instal·la el microprogramari d'àudio d'Intel (SOF) a
`/lib/firmware/intel`, i {{dir:package/alsa-ucm-conf/}} instal·la els perfils UCM d'ALSA (les descripcions que diuen
al sistema com és cablejat el xip de so d'un portàtil). Sense ells alguns ordinadors no mostren cap micròfon.

El paquet de whisper porta un pedaç, `0001-server-listen-on-a-unix-socket.patch`: el `whisper-server` original
escolta en un port TCP al qual podria arribar qualsevol usuari local o pàgina web, i té una petició `/load` que podria canviar el model.
El pedaç afegeix `--unix CAMÍ`: un sòcol que només el seu propietari pot obrir, sense `/load` i sense fitxers estàtics.

## Prémer per parlar, pas a pas {#ptt}

El programa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} té aquestes ordres: `start`, `stop`, `dictate`,
`talk`, `transcribe FITXER` (per a proves) i `serve`. Cada pulsació és un procés, arrencat per sway.

1. **Tecla premuda: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}})
   permet una gravació alhora. `voice.start()` arrenca `pw-record` a 16 kHz, mono, 16 bits i escriu el número del seu procés
   en un fitxer pid a la carpeta d'execució (`/run/user/<uid>`). Només llavors silencia la veu pròpia d'OSYR
   (`stop_speaking`): els comentaris diuen que en un ordinador lent tot el que pot esperar va després del gravador.
2. **Whisper comença a carregar-se mentre parles.** `ensure_server()` arrenca `osyr-voice serve` en segon pla. Aquest
   procés ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) executa `whisper-server` en un sòcol de
   la carpeta d'execució, amb el model carregat, i el manté durant `IDLE_S` (300 segons) després de l'última pulsació. Fa servir
   tots els nuclis menys un (com a màxim 4: `threads()`) amb nice 4, de manera que el servidor de so es quedi un nucli i el model local no
   es quedi sense recursos. Si el mode de conversa ja té un servidor en marxa, es fa servir aquest.
3. **Tecla deixada anar: `osyr-voice stop`.** `ptt.stop()` atura el gravador. Una gravació més curta que `MIN_SECONDS` (0,6 s,
   a `voice.py`) es descarta. Si el deixar anar s'ha executat abans que la pulsació hagi arrencat el gravador (un toc molt ràpid),
   un fitxer de marca `osyr-voice.released` diu a la pulsació que es rendeixi.
4. **Esperar el teu torn.** `ptt.queue()` dona un número a cada transcripció i les serveix per ordre, una alhora. El comentari en dona el motiu: dos `whisper-cli` amb quatre fils en quatre nuclis van trigar 31 s i 20 s per a 2 s de
   veu que sols en triga 5.
5. **Transcriure.** `voice.whisper()` fa servir el servidor carregat si n'hi ha, si no executa `whisper-cli` (que carrega el
   model cada vegada). Talla el context d'àudio de whisper a la longitud del clip (`fit_ctx` a `talk.py`; whisper
   si no codifica sempre 30 segons) i apaga el seu recurs de temperatura, que va convertir un bucle en 36-56 s.
6. **Triar la llengua.** `voice.transcribe_()` segueix aquest ordre: la llengua que has fixat amb
   `osyr audio voice language`; si no, l'última de què whisper estava segur (`heard` a `voice.json`) o la del sistema; per a un
   clip més curt que `SHORT` (5 s), o en un ordinador mesurat com a lent, aquesta llengua es dona directament. Un clip més llarg es detecta, i es torna a llegir en la
   llengua esperada quan whisper no n'està segur d'una altra. Amb `osyr audio voice detect on`, cada frase es
   detecta i es respon en la seva pròpia llengua.
7. **Lliurar.** `voice.deliver()` escriu `{"text", "lang"}` a `osyr-chat.inbox` a la carpeta d'execució i envia
   `SIGUSR1` al xat (el seu pid és a `osyr-chat.pid`). Si un missatge anterior encara no s'ha llegit, les paraules noves
   s'afegeixen després. Si no hi ha cap xat obert, sents «No chat window is open.» (No hi ha cap finestra de xat oberta.) ([[assistant]] explica què fa el xat
   amb això; [[when-you-speak]] segueix tot el camí.)

Cada pulsació deixa una línia al registre d'eines (`voice start`, `voice stop`) amb números i paraules fixes, mai les paraules
que has dit: quant de temps s'ha mantingut la tecla contra l'àudio conservat, el temps fins al primer àudio, quin whisper ha respost, l'espera
a la cua. Codis com `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` diuen com ha acabat.

:::note
Si la transcripció ha trigat més de `SLOW` (15 s, a `voice.py`), un avís et diu una vegada que existeix `osyr audio voice listen fast`:
el model «ràpid» (whisper base, 60 MB, baixat a la teva carpeta i comprovat amb SHA-256) és unes dues vegades més
ràpid amb més errors. El valor per defecte és el model de la imatge (whisper small).
:::

## Dictat {#dictation}

`osyr-voice dictate` fa els passos 3 a 6 i després escriu el text amb `wtype` a la finestra amb focus en lloc de
lliurar-lo al xat (`dictate()` a `osyr-voice`). No es lliura res si el text és buit (`NOTHING_HEARD`).

## Parlar: `voice.speak()` {#speak}

Qualsevol part d'OSYR que necessiti dir alguna cosa crida `speak()` a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}: les respostes del xat, els recordatoris, els avisos de bateria.
Mai no bloqueja. Què fa:

- **S'omet** si prémer per parlar està gravant (`VOICE_MIC_OPEN`): el micròfon no ha de sentir OSYR.
- **Tria el motor** amb `tts_engine()`: [[glossary#piper|Piper]] si la llengua té una veu a `/usr/share/osyr/models/piper/<llengua>`
  i l'elecció de la persona (`osyr audio voice engine auto|natural|fast`) ho permet; a `auto`, [[glossary#espeak|espeak]] es fa servir quan el
  mode de conversa ha mesurat Piper com a massa lent aquí (`TTS_SLOW_S`, `TTS_SLOW_RTF` a `talk.py`).
- **Arrenca un grup de processos de veu** i el registra a `.../osyr/speaking`. Una veu nova talla les més velles
  (`stop_speaking`), excepte un avís (`wait=True`), que espera fins a `WAIT_MAX` (30 s) la veu actual.
- **Amb Piper**, la resposta es talla en frases (`sentences()`) i s'escriu en un fitxer, i
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper}} les llegeix una per una: mentre una sona mitjançant `pw-play`,
  la següent es sintetitza, de manera que la parla comença en un parell de segons fins i tot per a una resposta llarga. Una frase que
  sona massa estona (una targeta de so que deixa d'agafar mostres) es talla amb `timeout`.
- **Amb espeak**, el text mai no és en una línia d'ordres (qualsevol usuari el podria llegir a `/proc`): s'escriu en un
  fitxer privat, s'obre, i el fitxer s'esborra abans que la veu comenci.
- **Quan la veu acaba**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done}} escriu una línia al registre d'eines
  (motor, llengua, temps, codi de sortida, la cua dels errors però mai el text parlat) i, si falla, deixa una paraula
  perquè el xat ho digui una vegada a la persona («The voice (piper/espeak) could not speak» (La veu (piper/espeak) no ha pogut parlar)).

## Mode de conversa {#talk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} és el fitxer més gran d'aquesta peça (unes 3.300 línies).
El procés del xat el posseeix: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) només l'activa i el
desactiva la persona. `Talk._start()` fa això, per ordre:

1. Si una trucada fa servir el micròfon, no arrenca (les trucades prenen el micròfon, vegeu [[calls]]).
2. Atura el whisper carregat de prémer per parlar (dos models no cabrien a la memòria d'un ordinador petit).
3. **Comprovació de velocitat** (`speed_check`): transcriu una frase de prova i en desa el resultat a `talk-speed.json`
   (a `~/.local/state/osyr`). Fins a `FAST_ENOUGH` (3,5 s) es fa servir el model de la imatge; si és més lent que `TOO_SLOW` (6 s)
   amb tots els models, el mode no s'ofereix i diu que faci servir prémer per parlar. La mateixa mesura tria el model
   per a prémer per parlar (`voice.chosen_model()`) i diu si Piper és massa lent.
4. Arrenca el seu propi `whisper-server` (classe `Stt`) en un sòcol amb mode 0600.
5. Tria si fer servir el cancel·lador d'eco (`choose_echo`): activat, tret que ho hagis apagat o l'ordinador s'hagi
   mesurat com a lent; llavors parla sense el cancel·lador i no escolta mentre parla (mode «light», lleuger).
6. Arrenca el **cancel·lador d'eco** (classe `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, un client de [[glossary#pipewire|PipeWire]] propi, amb
   nice -11 (vegeu més avall). El xat llavors grava des d'`osyr-talk-source` i reprodueix la seva veu a `osyr-talk-sink`,
   de manera que el cancel·lador pugui treure la veu del micròfon i puguis parlar per sobre de l'assistent.
7. Obre el micròfon: `pw-record --raw` a una canonada (sense fitxer), i arrenca dos fils: l'oient i un
   guardià.

L'oient talla el flux de fotogrames de 20 ms en enunciats amb `Vad`, un petit detector de veu: un fotograma és
«amb veu» quan és 10 dB per sobre d'un soroll de fons que segueix l'habitació, i la parla comença quan 6 dels últims 10 fotogrames
ho són. Un enunciat acaba després de `END_MS` (700 ms) de silenci, o es talla en una pausa a `MAX_S` (20 s). Els sons sense veu
(teclejar, cops, una tos) es deixen anar sense cridar whisper (`voice_seconds` busca un to que duri
tant com una vocal). Després `Talk._heard()` transcriu, descarta al·lucinacions i bucles, descarta el que és la veu pròpia de l'assistent
que torna (`echo_of`), i reté una frase que acaba en una paraula com «the» o «de» durant `HOLD_S` (2,5 s)
perquè s'uneixi amb la resta. Només llavors lliura el text al xat.

Quan parles per sobre de la resposta (**barge-in**, interrompre), `barge_in()` talla la veu a l'instant; la resposta del model s'atura al seu proper
tros. La resposta es parla frase per frase a mesura que el model l'escriu (`Sentences`, `Speaker`).

El guardià desactiva el mode després de `IDLE_S` (300 s) sense parla, quan el micròfon s'encalla, o quan el cancel·lador
d'eco mor, dient sempre per què. Quan comença una trucada, `pause_for_call()` deixa anar el micròfon i el mode
torna per si mateix quan la trucada acaba.

## La configuració del cancel·lador d'eco {#echo}

{{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf}} carrega el
`libpipewire-module-echo-cancel` de PipeWire amb la biblioteca webrtc. Els comentaris del fitxer contenen les lliçons: el cicle es fixa
a 1920 mostres a 48 kHz (40 ms) perquè l'arrodoniment per defecte de PipeWire donava una veu entretallada al portàtil de prova; el guany
automàtic és apagat perquè pujava una habitació silenciosa al volum d'una veu. Els seus nodes no són mai el micròfon per
defecte de la sessió. Si el connector webrtc falta, `Talk` no l'arrenca i puja el llindar del detector
en comptes d'això. Les trucades fan servir una còpia amb altres noms de node ([[calls]]).

{{file:board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf}} deixa que les persones del grup `osyr-people`
(i la persona `osyr` del llapis USB) baixin el nice d'un procés a -11, que és on s'executa el cancel·lador, com fa PipeWire.
Mai no dona prioritat de temps real.

## El nivell del micròfon {#miclevel}

Un micròfon posat massa alt fa un so **retallat** (*clipped*, pics tallats plans), i whisper ho llegeix com a res. L'informe que va portar a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} era d'un ordinador amb l'amplificació del micròfon i el guany de captura
al màxim: el 12-16 % dels fotogrames es retallaven. El mòdul llegeix i canvia el guany propi de la targeta de so mitjançant
`amixer`, o el volum de la font de PipeWire. En mode de conversa, quan dos segons de parla tenen més de
`CLIP_HIGH` (2 %) dels fotogrames retallats, baixa el guany un pas i torna a mesurar, mai per sota d'un mínim; es
diu una vegada a la persona. Després d'una gravació de prémer per parlar `review_wav()` fa el mateix, com a màxim un pas per gravació, i un
avís ho diu. Els nivells es conserven per micròfon a `~/.local/state/osyr/mic-level.json`; només un nivell que la persona ha triat
(`osyr audio mic level`) es torna a posar a l'inici de la sessió (una línia de la configuració de sway) i quan el mode de conversa
arrenca.
Una font sense targeta ALSA a sota (Bluetooth, virtual) es deixa estar.

## L'ordre `osyr audio` {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} registra `osyr audio` (`register()`); llegeix l'estat amb
`pw-dump` i canvia el volum amb `wpctl`. El volum màxim és el 100 %.

| Ordre | Què fa |
| --- | --- |
| `osyr audio status` | la sortida i el micròfon en ús i el seu volum |
| `osyr audio volume [up\|down\|0-100] [--mic]` | mostra o fixa el volum (passos de 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | silencia la sortida (o el micròfon) |
| `osyr audio mic [mute\|unmute\|level\|check]` | el micròfon: silenciar-lo, fixar el guany de la targeta (`low`, `medium`, `high`, un percentatge, `auto`), o gravar uns segons i jutjar el so |
| `osyr audio test [text]` | diu una frase de prova amb espeak |
| `osyr audio voice status` | veu, parlant, mode d'escolta, motor en ús |
| `osyr audio voice speaker N` | quin parlant de la veu Piper de la llengua llegeix en veu alta |
| `osyr audio voice language CODI\|auto` | la llengua en què parles |
| `osyr audio voice engine auto\|natural\|fast` | Piper o espeak |
| `osyr audio voice listen fast\|accurate` | whisper base (baixat) o small |
| `osyr audio voice echo on\|off\|auto` | el cancel·lador d'eco en mode de conversa |
| `osyr audio voice interrupt on\|off` | si parlar per sobre de la veu l'atura |
| `osyr audio voice detect on\|off` | detectar la llengua de cada frase |

Les opcions es desen a `~/.config/osyr/voice.json` (`PREFS` a `voice.py`). Les fallades són objectes `Result` amb codis
com `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER`,
`VOICE_DOWNLOAD_FAILED` (vegeu [[osyr-cli]]).

## El que això no fa {#limits}

- No escolta tot el temps: prémer per parlar i la conversa els arrenca la persona. Res no el desperta per una paraula.
- El mode de conversa no té paraula d'activació i s'apaga després de cinc minuts sense parla.
- Mentre prémer per parlar grava, OSYR calla; un toc molt ràpid no grava res.
- La qualitat del reconeixement depèn del model: el model «ràpid» fa més errors.
