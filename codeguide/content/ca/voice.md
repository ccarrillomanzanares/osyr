---
id: voice
title: Veu: escoltar, parlar i conversar
short: Veu
summary: Prémer per parlar, el dictat i la conversa sense mans: gravar amb PipeWire, Cohere Transcribe 2.0 Nano (executat pel servidor de llama.cpp) per a les paraules, veus Piper mitjançant sherpa-onnx per a les respostes.
commit: 9db4fdde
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
Funcionen sobre qualsevol finestra, sense anar al xat; una quarta tecla, Súper+A, obre un indicador flotant per a una persona
que no pot parlar ni sentir. Què fa l'assistent amb la finestra de davant, i aquest indicador, són a [[voice-anywhere]].

## Les peces {#pieces}

| Peça | Què és |
| --- | --- |
| **PipeWire** | el servidor de so del sistema. Tota gravació i reproducció hi passa (`pw-record`, `pw-play`). |
| **Cohere Transcribe 2.0 Nano**, executat per `asr-server` | converteix la veu en text. El servidor és el `llama-server` v1.2.0 de llama.cpp, compilat per {{dir:package/llama-cpp-asr/}} i instal·lat com a `/opt/asr/bin/asr-server`. El model són dos fitxers a `/usr/share/osyr/models/stt`: el descodificador (Q4_K_M, 54 MB) i el codificador d'àudio (`mmproj-*.gguf`, 383 MB). Llicència: Apache-2.0. |
| Veus **Piper**, executades per **sherpa-onnx** | converteixen text en veu natural. Compilat per {{dir:package/sherpa-onnx/}}, que només instal·la el programa `sherpa-onnx-offline-tts` i la seva biblioteca. |
| **espeak** | una veu petita i robòtica: el recurs per a una llengua sense veu Piper, i la veu «ràpida». |
| **Cancel·lador d'eco** | un mòdul de PipeWire que treu la veu pròpia de l'assistent del que sent el micròfon. |

Dos paquets només fan que el maquinari funcioni: {{dir:package/sof-bin/}} instal·la el microprogramari d'àudio d'Intel (SOF) a
`/lib/firmware/intel`, i {{dir:package/alsa-ucm-conf/}} instal·la els perfils UCM d'ALSA (les descripcions que diuen
al sistema com és cablejat el xip de so d'un portàtil). Sense ells alguns ordinadors no mostren cap micròfon.

El reconeixedor no té cap pedaç. El paquet {{dir:package/llama-cpp-asr/}} compila només el servidor (`--target llama-server`), a la CPU, amb la seva
pròpia còpia de ggml (la biblioteca que fa els càlculs) i totes les variants de CPU a `/opt/asr/lib`, de manera que una sola imatge funciona en un processador vell i en un de nou. És un segon llama.cpp perquè el de l'assistent és més antic (vegeu [[model-server]]) i Cohere Transcribe necessita la v1.2.0; les seves
biblioteques xocarien amb les de l'assistent a `/usr/lib`, i per això té la seva pròpia carpeta. La seva compilació deixa fora la pàgina web, les baixades, HTTPS i
els subprocessos. En temps d'execució `talk.asr_argv()` l'arrenca amb `--host` apuntant a un sòcol Unix, `--no-webui --no-slots --offline` i una
sola petició alhora (`-np 1`), i `talk.asr_env()` li dona un entorn net (llama.cpp llegeix opcions de variables `LLAMA_ARG_*`). El
sòcol es crea amb mode 0600, en una carpeta que és 0700, de manera que cap altre usuari ni cap pàgina web hi pot arribar. El servidor també s'arrenca amb una puntuació OOM de 500 (`STT_OOM_ADJ`), de manera que quan es queda sense memòria se'n va abans que la sessió de la persona, com fa el model de l'assistent.

El model entén 14 llengües, sis de les quals són d'OSYR: castellà, anglès, francès, alemany, italià i portuguès. No entén
el català; vegeu [[voice#catalan]].

## Prémer per parlar, pas a pas {#ptt}

El programa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} té aquestes ordres: `start`, `stop`, `dictate`,
`talk`, `ask` (Súper+A, [[voice-anywhere#prompt]]), `transcribe FITXER` (per a proves) i `serve`. Cada pulsació és un procés, arrencat per sway.

1. **Tecla premuda: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}})
   permet una gravació alhora. `voice.start()` arrenca `pw-record` a 16 kHz, mono, 16 bits i escriu el número del seu procés
   en un fitxer pid. La gravació, aquest fitxer pid i les marques de pulsació viuen a la part **amagada** de la carpeta
   d'execució, `$XDG_RUNTIME_DIR/osyr/` (feta amb mode 0700 per `voice.private_dir`), s'hi escriuen amb mode 0600 i es llegeixen sense
   seguir enllaços (`voice.write_private`, `read_private`), de manera que una ordre que executi l'assistent no pugui plantar ni
   substituir la veu que està a punt d'entendre's. Només llavors silencia la veu pròpia d'OSYR
   (`stop_speaking`): els comentaris diuen que en un ordinador lent tot el que pot esperar va després del gravador.
   La pulsació també envia al xat un senyal (`FRONT_SIGNAL`) perquè registri quina finestra era al davant
   ([[voice-anywhere#front]]).
2. **El reconeixedor comença a carregar-se mentre parles.** `ensure_server()` arrenca `osyr-voice serve` en segon pla. Aquest
   procés ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) executa `asr-server` en un sòcol de
   la carpeta d'execució, amb el model carregat, i el manté durant `IDLE_S` (300 segons) després de l'última pulsació. Fa servir
   tots els nuclis menys un (com a màxim 4: `threads()`) amb nice 4, de manera que el servidor de so es quedi un nucli i el model local no
   es quedi sense recursos. Si el mode de conversa ja té un servidor en marxa, es fa servir aquest.
3. **Tecla deixada anar: `osyr-voice stop`.** `ptt.stop()` atura el gravador. Una gravació més curta que `MIN_SECONDS` (0,6 s,
   a `voice.py`) es descarta. Si el deixar anar s'ha executat abans que la pulsació hagi arrencat el gravador (un toc molt ràpid),
   un fitxer de marca `voice.released` a la mateixa carpeta amagada diu a la pulsació que es rendeixi.
4. **Esperar el teu torn.** `ptt.queue()` dona un número a cada transcripció i les serveix per ordre, una alhora. El comentari en dona el motiu: dues lectures separades amb quatre fils en quatre nuclis van trigar 31 s i 20 s per a 2 s de
   veu que sols en triga 5.
5. **Transcriure.** `voice.recognise()` fa servir el servidor carregat si n'hi ha (`ptt.transcribe_with_server`). Si no se n'ha pogut tenir cap, n'arrenca
   un de propi per a aquesta lectura i l'acaba després (`ptt.transcribe_own`: més lent, perquè primer es carrega el model). De qualsevol manera la petició passa per `Stt` a `talk.py`: envia el so com a WAV a `/v1/audio/transcriptions` amb temperatura 0, i
   l'àudio de més de 30 s (`PIECE_S`) s'envia en trossos tallats en els seus moments més tranquils (`pieces()`). Un text que es repeteix més del que ningú parla es diu una vegada (`looping`, `unloop`). Un tros **sense veu** no s'envia mai (`talk.has_speech`: un to que duri `VOICE_MIN_S`, o `WHISPER_S`, 0,3 s, de so per sobre de l'habitació i de `SILENT_DB`, -60 dBFS, cosa que cobreix el xiuxiueig). El motiu és que Cohere Transcribe s'inventa una frase per al silenci: 3 s dels zeros digitals d'un micròfon silenciat van tornar com una frase sencera en anglès. `Stt.transcribe` salta aquests trossos i els compta a `stt.silent`. `recognise()` arrenca un servidor propi només quan el carregat ha desaparegut (`OSError`, `http.client.HTTPException`); un servidor ocupat més enllà del temps límit, o que ha respost amb un error, llença l'error, perquè un segon servidor de 490 MB al costat només empitjoraria les coses.
6. **Triar la llengua.** `voice.transcribe_()` segueix aquest ordre: la llengua que has fixat amb
   `osyr audio voice language` es dona al model. Si no n'hi ha cap de fixada, un enregistrament més curt que `SHORT_HINT_S` (3 s) es llegeix en la llengua esperada (l'última sentida, o la del sistema), perquè els talls curts llegits sense llengua sortien pitjor. Un de més llarg es llegeix sense llengua i la llengua es dedueix de
   les paraules (`voice.guess_language`: paraules comunes i lletres característiques de cadascuna de les set llengües; necessita `GUESS_MIN` paraules i un
   avantatge de `GUESS_SURE`, 0,3). Quan la deducció no és clara, es fa servir la llengua esperada. La llengua sentida es recorda (`heard` a `voice.json`) només després de dues lectures seguides d'almenys `HEARD_WORDS` (6) paraules en aquesta llengua (`voice.remember_heard`), de manera que un soroll mal llegit no la canvia mai. Amb
   `osyr audio voice detect on`, cada frase es dedueix i es respon en la seva pròpia llengua. Si la llengua és el català, no es transcriu res:
   vegeu [[voice#catalan]].
7. **Lliurar.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#deliver}} escriu `{"text", "lang"}` a
   `$XDG_RUNTIME_DIR/osyr/chat.inbox` i envia `SIGUSR1` al xat (el seu pid és a `osyr/chat.pid`, allà mateix). La
   bústia s'escriu com un fitxer privat nou que es reanomena al seu lloc (`inbox_put`); el xat se l'emporta reanomenant-lo
   primer i només llegeix un fitxer normal de l'usuari amb un sol nom, com a màxim `INBOX_MAX` (64 KB) (`inbox_take`). Fins a la v0.70.0 la bústia
   era a dalt de tot de la carpeta d'execució, on qualsevol programa de la persona podia escriure paraules que el xat prenia per dites. Si un missatge anterior encara no s'ha llegit, les paraules noves
   s'afegeixen després. Si no hi ha cap xat obert, sents «No chat window is open.» (No hi ha cap finestra de xat oberta.) ([[assistant]] explica què fa el xat
   amb això; [[when-you-speak]] segueix tot el camí.)

Cada pulsació deixa una línia al registre d'eines (`voice start`, `voice stop`) amb números i paraules fixes, mai les paraules
que has dit: quant de temps s'ha mantingut la tecla contra l'àudio conservat, el temps fins al primer àudio, quin servidor ha respost, l'espera
a la cua. Codis com `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` diuen com ha acabat.

:::note
Fins a la v0.63.0 el reconeixedor era whisper.cpp, amb un model «ràpid» i un d'«exacte». Cohere Transcribe va ser alhora més ràpid i molt
més exacte al portàtil de proves, de manera que ara hi ha un sol model i res a triar.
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
  mode de conversa ha mesurat Piper com a massa lent aquí (vegeu «La veu natural és massa lenta aquí?» més avall).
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

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} és el fitxer més gran d'aquesta peça (unes 4.000 línies).
El procés del xat el posseeix: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) només l'activa i el
desactiva la persona. `Talk._start()` fa això, per ordre:

1. Si una trucada fa servir el micròfon, no arrenca (les trucades prenen el micròfon, vegeu [[calls]]).
2. Atura el servidor carregat de prémer per parlar (dos models no cabrien a la memòria d'un ordinador petit).
3. **Comprovació de llengua.** Si la llengua en què s'ha d'escoltar és el català (`unheard_language`), no arrenca i ho diu clarament
   ([[voice#catalan]]).
4. **Comprovació de velocitat** (`speed_check`): transcriu una frase de prova amb el model de la imatge i en desa el resultat a `talk-speed.json`
   (a `~/.local/state/osyr`). Si és més lent que `TOO_SLOW` (6 s, mesurat dues vegades), el mode no s'ofereix i diu que faci servir prémer per parlar.
   La mateixa comprovació diu si Piper és massa lent.
5. Arrenca el seu propi `asr-server` (classe `Stt`) en un sòcol amb mode 0600.
6. Tria si fer servir el cancel·lador d'eco (`choose_echo`): activat, tret que ho hagis apagat o l'ordinador s'hagi
   mesurat com a lent; llavors parla sense el cancel·lador i no escolta mentre parla (mode «light», lleuger).
7. Arrenca el **cancel·lador d'eco** (classe `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, un client de [[glossary#pipewire|PipeWire]] propi, amb
   nice -11 (vegeu més avall). El xat llavors grava des d'`osyr-talk-source` i reprodueix la seva veu a `osyr-talk-sink`,
   de manera que el cancel·lador pugui treure la veu del micròfon i puguis parlar per sobre de l'assistent.
8. Obre el micròfon: `pw-record --raw` a una canonada (sense fitxer), i arrenca dos fils: l'oient i un
   guardià.

L'oient talla el flux de fotogrames de 20 ms en enunciats amb `Vad`, un petit detector de veu: un fotograma és
«amb veu» quan és 10 dB per sobre d'un soroll de fons que segueix l'habitació, i la parla comença quan 6 dels últims 10 fotogrames
ho són. Un enunciat acaba després de `END_MS` (700 ms) de silenci, o es talla en una pausa a `MAX_S` (20 s). Els sons sense veu
(teclejar, cops, una tos) es deixen anar sense cridar el reconeixedor (`voice_seconds` busca un to que duri
tant com una vocal; `has_speech` també deixa passar un xiuxiueig, però mai el silenci digital, un xiulet ni un brunzit). Un clip de 2,5 s o més amb menys de 0,5 s de veu també es deixa anar (`sparse`, `SPARSE_CLIP_S`, `SPARSE_VOICE_S`; la veu la compta una sola vegada l'escoltador): un pic de to dins un soroll llarg, no una paraula. Les respostes curtes reals en una habitació tranquil·la són clips de 0,5-1,2 s, i d'1,5-2,3 s amb una respiració o tecles just després de la paraula, de manera que el límit queda per sobre; una paraula seguida de 2 s o més de tecles també es deixaria anar (acceptat; cada enunciat es traça amb `voice_s` i `peak_over_floor_db`, i un clip que va tallar la parla de l'assistent no es jutja mai així). Després `Talk._heard()` transcriu,
descarta al·lucinacions i bucles (el text en una escriptura de cap llengua que OSYR escolti, com `うん。`, el descarta `OTHER_SCRIPT` a `clean_text`; i només en mode conversa, un text del qual almenys la meitat de les paraules tenen una lletra fora dels alfabets dels set idiomes del projecte (`word_counts`, una llista de permesos, `PROJECT_LETTERS`; «Mày ơi» 1 de 2 i el grec es descarten, «llama a Bjørn» 1 de 3 es conserva sencer; un nom estranger dit sol també es descarta, acceptat); la veu per prémer i parlar i les reunions no la fan servir)),
descarta un text amb massa paraules per a la poca veu que hi havia (`invented`: més de `WORDS_FREE`, 3, més `WORDS_PER_VOICED_S`, 12, per segon
de veu: va substituir una guarda que feia servir la confiança del mateix reconeixedor, que aquest servidor no dona), descarta el que és la veu pròpia de l'assistent
que torna (`echo_of`), i reté una frase que acaba en una paraula com «the» o «de» durant `HOLD_S` (2,5 s)
perquè s'uneixi amb la resta. Només llavors lliura el text al xat.

Altres dues regles eviten que el mode respongui a allò que no era una petició, o que es quedi sord sense avisar:

- **Sons de fons.** Si tot l'enunciat és un so de qui escolta o una paraula de «continua» (`mhm`, `uh huh`, `aha`, `ajá` i, en anglès, `right right`, `i see`, `got it`: els conjunts `BACKCHANNEL`, que comprova `backchannel()`), es deixa passar en silenci i només s'anota com a soroll amb el motiu `backchannel`. Les paraules que contesten una pregunta (yes, sí, vale, ok...) mai no hi són. Compta com a resposta, i passa, mentre l'assistent n'espera una: `Talk.asked()` és cert durant `ASK_WINDOW_S` (120 s) després d'una resposta que ha acabat en pregunta (`_note_reply` mira cada frase que diu l'assistent).
- **«No et sento bé».** `Talk._rejected()` compta seguits els enunciats que tenien veu i tot i així han quedat en res (els motius de `REJECT_REASONS`: `no words`, `unclear`, `sparse voice`); un enunciat acceptat reinicia el compte. Mai no compten el clic d'una tecla, un cop, les paraules inventades per a un brunzit ni un so de fons: no diuen res del micròfon. Després de `DEAF_RUN` (3) seguits, o 2 seguits quan el primer va ser fa `DEAF_PAIR_S` (20 s) o més, `Talk._tell_deaf()` mostra i diu, un cop per conversa, que no se sent bé la persona, amb el nom del micròfon en ús. Si hi ha un altre micròfon, afegeix com canviar: `osyr audio mic use headset` per a uns auriculars, `osyr audio mic use computer` per tornar dels auriculars a l'ordinador, i `osyr audio mic list` en els altres casos. Les frases existeixen en els set idiomes (`deaf`, `deaf_headset`, `deaf_computer`, `deaf_other` a `WORDS`).

Quan parles per sobre de la resposta (**barge-in**, interrompre), `barge_in()` talla la veu a l'instant; la resposta del model s'atura al seu proper
tros. La resposta es parla frase per frase a mesura que el model l'escriu (`Sentences`, `Speaker`).

El guardià desactiva el mode després de `IDLE_S` (300 s) sense parla, quan el micròfon s'encalla, o quan el cancel·lador
d'eco mor, dient sempre per què. Quan comença una trucada, `pause_for_call()` deixa anar el micròfon i el mode
torna per si mateix quan la trucada acaba.

## Quin micròfon: una regla per a tota escolta {#micpick}

*Nou a la v0.72.0.* A v0.71.0 la regla era «mai el micròfon d'uns auriculars per si mateix», perquè gravar-hi passa els auriculars de la qualitat de música al seu perfil de mans lliures, i en un portàtil real aquest canvi va tallar l'enllaç una vegada. Aquesta regla tenia un efecte pitjor: qui silenciava els auriculars amb el seu propi botó creia que OSYR no l'sentia, mentre el mode conversa escoltava amb el micròfon del portàtil. El propietari va decidir una altra cosa, i {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} és ara l'únic lloc que decideix quin micròfon fa servir l'escolta pròpia d'OSYR: el mode conversa, prémer per parlar, el dictat, la finestra flotant, la comprovació del micròfon d'`osyr audio` i les gravacions de reunions. Les trucades i les gravacions de pantalla amb micròfon conserven la seva pròpia elecció. La regla, per ordre ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py#decide}}):

1. **El que la persona va triar** (`osyr audio mic use`, desat a `voice.json` com a `mic`), i res més: si no hi és, l'escolta no comença i ho diu (`MicMissing`, codi `MIC_MISSING`).
2. **Si no, uns auriculars connectats amb micròfon.** Només compta un auricular de debò (`is_headset_node`): la font estable `bluez_input.<adreça>` de WirePlumber, no un mòbil ni un reproductor que envien el seu so cap aquí.
3. **Si no, el micròfon per defecte** (o el primer micròfon real quan el per defecte no és un micròfon).

El node queda **fixat** durant tota l'escolta: `record_argv()` dona a `pw-record` `--target <node>` i `node.dont-reconnect`, i el mode conversa fa el mateix amb el flux de captura del cancel·lador d'eco. Sense això, WirePlumber mou en silenci al per defecte un flux el dispositiu del qual ha desaparegut. Uns auriculars es graven sempre des del seu node estable, i OSYR no fixa cap perfil: WirePlumber els passa a mans lliures mentre el flux està enllaçat i de nou a música 2 s després (`micpick.is_headset_profile`, `audio.wait_headset_profile` per a la comprovació que espera el canvi). Quan es fa servir el micròfon d'uns auriculars, el mode conversa ho diu en començar, amb l'avís que el so dels auriculars és de pitjor qualitat mentre escolta i que el seu botó de silenci silencia OSYR.

Prémer per parlar decideix amb `micpick.target()` i conserva la decisió 30 s (`CACHE_S`, a `mic-pick.json` a la carpeta oculta d'execució), perquè llegir PipeWire abans de cada pulsació tallaria les primeres paraules; triar un micròfon, o que uns auriculars es connectin o se'n vagin, la descarta (`forget()`). Si el micròfon és diferent del de l'última vegada, la pulsació ho diu una vegada. El mode conversa (`Talk`) mira cada 3 s (`LOOK_S`, en el seu propi fil, amb `micpick.node_names`): quan el seu micròfon falta dues mirades seguides (`LOST_LOOKS`), `Talk.mic_lost` apaga el mode i ho diu en pantalla i en veu alta en els set idiomes, i **mai no escolta amb un altre micròfon en el seu lloc**; uns auriculars que es connecten després s'ofereixen una vegada, mai no es prenen; i una elecció nova de la persona (també feta per l'assistent) mou el mode quan ningú no parla, reobrint només el gravador i el cancel·lador, no el reconeixedor. Una trucada que posa el mode en pausa el torna al mateix micròfon, o el deixa apagat dient que es va perdre.

El costat de la persona és `osyr audio mic list` (els micròfons, numerats, i el que OSYR fa servir) i `osyr audio mic use [auto|headset|computer|<número>]` (mira [[voice#audio]]); la descripció de l'eina `osyr` a `osyr-chat` les dona totes dues a l'assistent. Els registres guarden només codis (`MIC_HEADSET`, `MIC_CHOSEN`, `MIC_DEFAULT`, `MIC_MISSING`, `MIC_UNREADABLE`, `NO_MIC`, `MIC_LOST`), mai l'adreça ni el nom d'uns auriculars (`public()` els oculta).

## La veu natural és massa lenta aquí? {#tts-engine}

En `auto`, `tts_engine()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#tts_engine}}) contesta `piper` tret que una mesura digui que la veu natural és massa lenta. La mesura és `measure_tts()` a `talk.py`: Piper diu una frase curta, cronometrada tal com la fa servir el mode conversa. És lenta si triga més de `TTS_SLOW_S` (2,0 s), o més de `TTS_SLOW_RTF` (0,7) de la durada de la mateixa frase. (Fins al 22 de desembre de 2026 els límits eren 1,5 s i 0,5: un portàtil el model local del qual ocupava la CPU es quedava amb la veu robòtica fins i tot amb un proveïdor remot, on Piper va bé.) La mesura es guarda amb les seves condicions, a `talk-speed.json`:

- **Proveïdor.** `provider` és `local` o `remote` (`voice.provider_kind()`): el model local ocupa la CPU mentre treballa, un de remot no.
- **CPU ocupada.** Si la pressió de CPU del nucli en els últims 10 s (`/proc/pressure/cpu`) supera `BUSY_PRESSURE` (25) abans o després d'una lectura lenta (`cpu_busy()`), la lectura és `uncertain`, mai no compta com a lenta i es torna a mesurar en el `/talk` següent. Després de `UNCERTAIN_MAX` (3) lectures incertes seguides, la lectura compta tal com és (`settle_tts`).

`voice.tts_stale()` diu quan cal mesurar de nou (no hi ha mesura, és incerta, o es va prendre amb un altre proveïdor que l'actual); `tts_engine()` fa servir una mesura lenta només si no és caducada, i si no contesta Piper. Aleshores `speed_check` només torna a mesurar la veu, no el model de veu a text. L'avís «Faig servir la veu ràpida...» (`FAST_VOICE`) es diu un cop; ara indica què dir per canviar (`fes servir la veu natural`), i quan la veu natural havia tornat i cau una altra vegada, es diu de nou (`_tell_engine`). `osyr audio voice` explica el veredicte: `engine_line()` a `audio.py` diu quin motor parla, per què, quant ha trigat la frase curta i quan (`voice.tts_measured_when()`), i l'única ordre que el canvia.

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

Un micròfon posat massa alt fa un so **retallat** (*clipped*, pics tallats plans), i el reconeixedor ho llegeix com a res. L'informe que va portar a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} era d'un ordinador amb l'amplificació del micròfon i el guany de captura
al màxim: el 12-16 % dels fotogrames es retallaven. El mòdul llegeix i canvia el guany propi de la targeta de so mitjançant
`amixer`, o el volum de la font de PipeWire. En mode de conversa, quan dos segons de parla tenen més de
`CLIP_HIGH` (2 %) dels fotogrames retallats, baixa el guany un pas i torna a mesurar, mai per sota d'un mínim; es
diu una vegada a la persona. Després d'una gravació de prémer per parlar `review_wav()` fa el mateix, com a màxim un pas per gravació, i un
avís ho diu. Els nivells es conserven per micròfon a `~/.local/state/osyr/mic-level.json`; només un nivell que la persona ha triat
(`osyr audio mic level`) es torna a posar a l'inici de la sessió (una línia de la configuració de sway) i quan el mode de conversa
arrenca.
Una font sense targeta ALSA a sota (Bluetooth, virtual) es deixa estar.

Les retallades no són l'única senyal. Un informe del 22 de desembre de 2026 (un portàtil HP el micròfon integrat del qual estava al màxim de la targeta) va mostrar un micròfon tan calent que gairebé tots els enunciats es deixaven passar com a soroll, sense que res es retallés en els fotogrames que la vigilància jutja. Per això la vigilància (`Watch` a `miclevel.py`) també actua segons el que el mode conversa deixa passar:

- **Pel que es va deixar passar.** `Watch.rejected()` s'assabenta de cada enunciat que `Talk` ha deixat passar com a soroll o no ha entès. `REJECTED_IN_A_ROW` (2) seguits, amb el terra de soroll de la sala per sobre de `HOT_FLOOR_DB` (-50 dBFS) o amb retallades, baixen el nivell un pas, com a màxim `REJECTED_MAX` (3) passos en total; un enunciat acceptat reinicia el compte (`heard()`).
- **Al començar.** `Watch.start_check()`: `Talk` la crida als 3 s de la sessió (fotograma 150) i, si ha fet un pas, una altra vegada 1,5 s després, només mentre l'assistent calla. Si el control de captura d'una targeta ALSA és al màxim (`capture_at_max()`: una targeta després d'un arrencada) i el terra de soroll és alt, fa un pas (3 dB) cada vegada, `START_STEPS` (2) en total. No val per a uns auriculars Bluetooth, una font sense targeta ni un nivell triat per la persona. No fixa cap sostre, perquè res no s'ha retallat, de manera que si després se sent massa baix la persona es pot tornar a pujar el nivell.
- **La veu de l'assistent mateix no compta com a retallada.** Un altaveu al costat del micròfon produïa «21 %» i un avís de «massa alt» sense que ningú parlés, així que els fotogrames retallats mentre parla l'assistent (`Talk._speaking()`) es deixen fora i s'anoten a part (`own_voice_clipped_pct`).

## L'ordre `osyr audio` {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} registra `osyr audio` (`register()`); llegeix l'estat amb
`pw-dump` i canvia el volum amb `wpctl`. El volum màxim és el 100 %.

| Ordre | Què fa |
| --- | --- |
| `osyr audio status` | la sortida i el micròfon en ús i el seu volum, i (v0.72.0) `listening`: el micròfon amb què OSYR escolta, per què, l'elecció i com canviar-la |
| `osyr audio volume [up\|down\|0-100] [--mic]` | mostra o fixa el volum (passos de 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | silencia la sortida (o el micròfon) |
| `osyr audio mic [mute\|unmute\|level\|check]` | el micròfon amb què OSYR escolta (no el per defecte, si són diferents; v0.72.0): silenciar-lo, fixar el guany de la targeta (`low`, `medium`, `high`, un percentatge, `auto`), o gravar uns segons i jutjar el so |
| `osyr audio mic list` | (v0.72.0) els micròfons, numerats, amb el que OSYR fa servir marcat |
| `osyr audio mic use [auto\|headset\|computer\|<número>]` | (v0.72.0) triar el micròfon, desat a `voice.json` fins que canviï; sense valor, diu quin i per què |
| `osyr audio test [text]` | diu una frase de prova amb espeak |
| `osyr audio voice status` | veu, parlant, mode d'escolta, motor en ús i per què (la mesura i quan es va fer, i l'ordre per canviar-lo) |
| `osyr audio voice speaker N` | quin parlant de la veu Piper de la llengua llegeix en veu alta |
| `osyr audio voice language CODI\|auto` | la llengua en què parles |
| `osyr audio voice engine auto\|natural\|fast` | Piper o espeak |
| `osyr audio voice listen` | ja no és una opció: diu que hi ha un sol model i descarta l'antiga opció desada |
| `osyr audio voice echo on\|off\|auto` | el cancel·lador d'eco en mode de conversa |
| `osyr audio voice interrupt on\|off` | si parlar per sobre de la veu l'atura |
| `osyr audio voice detect on\|off` | detectar la llengua de cada frase |

Les opcions es desen a `~/.config/osyr/voice.json` (`PREFS` a `voice.py`). Les fallades són objectes `Result` amb codis
com `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `AUDIO_BAD_MIC`, `AUDIO_UNREADABLE`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER`
(vegeu [[osyr-cli]]).

## El català no s'escolta {#catalan}

Cohere Transcribe no coneix el català. Al portàtil de proves (17 de desembre de 2026) el 76 % de les paraules d'una frase en català eren errònies, llegides com a
castellà. OSYR no ho amaga: `voice.check_heard()` llança `LanguageNotHeard` per a una llengua de `NOT_HEARD` (`("ca",)`), i la
persona rep `voice.not_heard_line()`, una frase en la seva pròpia llengua que diu que encara no pot escoltar en català, que escrigui o triï
una altra llengua, i que encara parla català. Passa el mateix a prémer per parlar, al mode de conversa, a `osyr audio voice language ca`
(desat, amb aquesta línia), a `osyr audio voice` (estat) i a les reunions (`MEETING_LANGUAGE_NOT_HEARD`, vegeu [[everyday-tools]]).

Quan el català és només una **deducció** (no s'ha fixat cap llengua), només es refusa amb proves: `voice.guessed_catalan()` necessita `CATALAN_ONLY_MIN` (2) paraules que siguin catalanes i de cap altra llengua que OSYR conegui (`voice.catalan_only`), o una «l·l». Un refús equivocat és pitjor que un de perdut: «Va a ser difícil» és castellà, i «va» és també una paraula del castellà, el francès, l'italià i el portuguès. Sense aquestes proves es fa servir la llengua esperada.

## El que això no fa {#limits}

- No escolta tot el temps: prémer per parlar i la conversa els arrenca la persona. Res no el desperta per una paraula.
- El mode de conversa no té paraula d'activació i s'apaga després de cinc minuts sense parla.
- Mentre prémer per parlar grava, OSYR calla; un toc molt ràpid no grava res.
- No pot escoltar en català (secció següent).
