---
id: calls
title: Trucades: SIP, trucades privades, grups i vídeo
short: Trucades
summary: Trucades SIP amb baresip, i trucades privades xifrades d'extrem a extrem mitjançant un enllaç: les claus en Python, l'ajudant de mitjans en C++, el servidor de trucades, el repetidor i el reenviador de grups en Go.
commit: 8a9d9847
---

## Per què existeix aquesta peça {#why}

OSYR pot fer dues menes de trucada, i per dins gairebé no tenen res en comú.

- **Les trucades SIP** són trucades de telèfon normals. [[glossary#sip|SIP]] és el protocol estàndard dels proveïdors de telefonia per Internet. Afegeixes un
  compte del teu proveïdor, i OSYR pot trucar a números de telèfon i adreces `sip:` i rebre trucades. La feina la fa
  **baresip**, un programa SIP petit.
- **Les trucades privades** no necessiten número de telèfon ni compte. Truques a una persona (o a un grup de fins a vuit) mitjançant un enllaç o un
  «toc» (*ring*) al seu OSYR. La veu és **xifrada d'extrem a extrem**: les claus només existeixen als dos ordinadors, de manera que el
  servidor de trucades del mig només presenta els dos costats i no pot sentir res.

La segona mena és on hi ha la major part del codi. La regla que hi ha al darrere: no es fia del servidor. Tot el que el servidor
passa és segellat amb claus que mai no veu, tot el que guarda és a la memòria, i una persona que rep un enllaç només necessita un
navegador web.

## Qui fa què {#who}

| Part | Llenguatge | Què fa |
| --- | --- | --- |
| `osyr call` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/cli.py}} i els altres fitxers d'`osyr/call/`) | Python | les ordres, l'acord de claus, la sessió de trucada |
| **baresip**, **libre** | C | trucades SIP ({{dir:package/baresip/}}, {{dir:package/libre/}}) |
| `osyr-call-rtc` ({{dir:package/osyr-call-rtc/}}) | C++ | l'**ajudant de mitjans**: WebRTC amb **libdatachannel**, veu Opus, vídeo VP8, segellar cada fotograma |
| `osyr-call-capture`, `osyr-call-view` | C | la font de càmera i de pantalla, i la finestra de vídeo ({{dir:package/osyr-call-capture/}}, {{dir:package/osyr-call-view/}}) |
| la pàgina de trucada ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}}) | JavaScript | el que obre un convidat en un navegador; el mateix protocol que el Python |
| {{file:scripts/call-server.py}} | Python | el servidor de trucades: sales, bústies, long polling |
| `osyr-sfu` ({{dir:sfu/}}) | Go | el reenviador per a trucades de grup |
| un repetidor TURN (`coturn`) | (fora d'aquest repositori) | passa els mitjans de dos costats que no es poden arribar directament |

**WebRTC** és la manera estàndard que tenen els navegadors d'enviar veu i vídeo directament entre dos ordinadors. **ICE** troba un camí
entre ells; **STUN** ajuda un ordinador a conèixer la seva adreça pública; **TURN** és un repetidor d'últim recurs quan cap camí directe
funciona. {{dir:package/libdatachannel/}} construeix la biblioteca [[glossary#webrtc|WebRTC]] (versió v0.23.2, de git).

## Trucades SIP: `osyr-calld` {#sip}

El programa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld}} executa `daemon.main()` de
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/daemon.py}}. És un servei d'usuari
({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call.service}}) que només arrenca si
`~/.config/osyr/call/accounts.json` existeix (`ConditionPathExists`), de manera que una persona sense compte no executa res.

- Escriu la configuració de [[glossary#baresip|baresip]] a la carpeta d'execució (`baresip_config`): a la memòria, mode 0700, **sense cap
  compte a dins**. Cada compte es dona a baresip pel seu sòcol de control amb l'ordre `uanew`, contrasenya
  inclosa, de manera que la contrasenya mai no s'escriu fora de `~/.config/osyr/call/secrets/`. La sortida pròpia de baresip es llença perquè pot
  imprimir números i adreces.
- El sòcol de control és un **sòcol Unix**, mai un port TCP. El mòdul original de baresip `ctrl_tcp` només escolta en TCP;
  `package/baresip/0001-ctrl_tcp-listen-on-a-unix-socket.patch` afegeix el sòcol Unix. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ctrl.py}} hi parla en
  JSON dins de netstrings.
- baresip només fa servir els mòduls de la llista `BARESIP_MODULES` de `baresip.mk` (account, menu, ctrl_tcp, uuid, g711, opus,
  srtp, stun, ice, turn, pipewire, auconv, auresamp). Per defecte un compte fa servir TLS i el certificat del proveïdor
  es comprova (`sip_verify_server yes`); un compte afegit amb `--plain` fa servir UDP simple, i l'ordre n'avisa.
- Quan es marca o es respon una trucada SIP, el dimoni arrenca un cancel·lador d'eco per a la trucada (`mic_on`), amb
  {{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/call-echo-cancel.conf}}: el mateix fitxer que el del mode de
  conversa ([[voice]]) amb altres noms de node (`osyr-call-source`, `osyr-call-sink`). Si el cancel·lador falta,
  la trucada continua amb el micròfon i l'altaveu per defecte (amb auriculars s'evita l'eco). Les trucades privades
  no arrenquen aquest cancel·lador: l'ajudant de mitjans grava i reprodueix amb el micròfon i l'altaveu per defecte.
- Una trucada entrant mostra un avís i un to de trucada que fa el dimoni mateix; **Súper+Alt+A** respon i
  **Súper+Alt+H** penja. En mode de conversa, dir «answer» (respon) també funciona, però només quan no hi ha res més sonant
  (`other_audio_playing` a `cli.py`), de manera que un vídeo que digui la paraula no pugui respondre.
- Mentre una trucada fa servir el micròfon, el mode de conversa el deixa anar i torna després
  (`store.mic_busy`, `pause_talk`; vegeu [[voice]]).

**A qui es pregunta.** Marcar no és mai silenciós. Un número de telèfon costa diners, de manera que és de risc `spend`. Una adreça `sip:` és
`spend` també quan pot arribar a la xarxa telefònica (un número com a usuari, el servidor del propi compte, una adreça donada per
número); només un usuari que no és un número en un altre domini és `send` (`classify` a `store.py`). Totes dues pregunten cada vegada. `op_dial` torna a comprovar que la petició porta el testimoni que només produeix un sí al xat o
al terminal (`store.token`); sense ell la resposta és `CALL_NOT_CONFIRMED`. La contrasenya d'un compte
s'escriu en una pregunta del terminal i mai passa per un argument ni pel xat. Vegeu [[guards]] per a la idea general de a qui es
pregunta, i {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/contacts.py}} per a com «Ana» esdevé un número o una adreça (l'aplicació Contacts, o fitxers vCard
a `~/Contacts`).

El que es desa es descriu a dalt de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/store.py}}: els comptes i l'historial són a la carpeta pròpia de la persona
(`~/.config/osyr`, `~/.local/share/osyr`), que les eines de l'assistent no llegeixen. El registre d'eines només té codis i
durades, mai un número ni un nom. Afegir una línia a l'historial (`add_history`) es fa sota un pany: els dos costats d'una
trucada i el vigilant del correu poden escriure gairebé al mateix moment, en fils d'un mateix procés o en dos processos
de la mateixa persona, i el fitxer es reescriu sencer. Per això la lectura, la línia nova i l'escriptura van sota un pany del procés
(`_HISTORY_LOCK`) i un `flock` de la carpeta; allà on `flock` no hi és, només hi ha el pany del procés.

## Trucades privades: l'enllaç {#link}

`osyr call private <contacte>` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}) fa això, per ordre:

1. Troba el contacte (n'ha de ser exactament un) i tria la manera (`route`): un **toc** (*ring*) si el contacte té una targeta de trucada
   d'OSYR, si no un **enllaç per correu** a la seva adreça (`--ring` i `--mail` n'obliguen un; amb diverses adreces la
   resposta és `CALL_AMBIGUOUS` i `--email` en tria una).
2. Pregunta a la persona (risc `send`), anomenant el contacte i l'adreça. L'enllaç mai no és a la pregunta. En un
   terminal l'ordre pregunta ella mateixa; al xat, el xat pregunta i retorna un testimoni.
3. Fa una **sala** al servidor de trucades (`make_room` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}). El secret de la sala `s` són 32
   bytes aleatoris. L'**enllaç** és l'adreça de la pàgina seguida de `#v1.` i `s` en base64url. Tot el que hi ha després de `#`
   es queda al navegador: mai no s'envia al servidor.
4. Envia l'enllaç per correu mitjançant l'aplicació Mail (`send_link_mail`), o un toc (més avall).
5. Arrenca la trucada ella mateixa en un **procés separat** (`start_session`): el secret passa per la seva entrada estàndard,
   mai per la seva línia d'ordres. Aquest procés és `private._main_session`, que manté una `Session` fins que la trucada acaba.

El servidor no rep el secret. De `s`, tots dos costats deriven amb HKDF (`derive_link` a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py#derive_link}}): l'id de la **sala**, un secret d'**unió** (el servidor només en desa el SHA-256, de manera que pot distingir un
convidat real d'algú que endevina), i una clau compartida prèvia (`psk`) que entra a l'acord de claus. Una sala que ningú obre viu com a màxim
`DEFAULT_TTL` (3600 s); un cop unida, 4 hores com a màxim; i un enllaç usat no es pot tornar a fer servir (el servidor conserva una marca, un hash).

Crear una sala costa a qui truca una petita **prova de treball** (*proof of work*): el servidor dona un repte i qui truca troba un número
tal que el SHA-256 d'un prefix fix, el repte, l'id de la sala i aquell valor comenci amb `POW_BITS` (16)
bits a zero (`solve_pow`). Alenteix les inundacions; els límits del servidor són la defensa real.

## Trucades privades: l'acord de claus {#handshake}

Això s'executa en Python per a OSYR ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}} cridant {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}) i en JavaScript a la pàgina
({{file:board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js}}); tots dos donen els mateixos bytes, i les proves els comparen. La
part de dalt de `callcrypto.js` és la definició exacta. Els dos costats són **a** (qui truca, que ha fet la sala) i **b** (el convidat).
Els missatges viatgen pel servidor com a blocs opacs, en aquest ordre:

1. **b** envia un **commit** (compromís): el SHA-256 d'un número aleatori de 32 bytes `nB` (`commit_of`). Encara no mostra `nB`.
2. **a** respon **hello**: una clau pública **X-Wing** nova i la seva cadena de capacitats (`CAPS` és només `codec=opus`, de manera que res
   distingeix OSYR d'un navegador). [[glossary#x-wing|X-Wing]] és un intercanvi de claus que combina X25519 amb ML-KEM-768, un esquema postquàntic, de manera que les trucades gravades continuïn sent segures
   encara que arribin els ordinadors quàntics.
3. **b** encapsula un secret a aquella clau i envia **reveal**: `nB` i el text xifrat. També envia el seu **confirm**.
4. **a** comprova que `nB` coincideixi amb el commit, desencapsula, i envia el seu **confirm**.
5. Tots dos calculen el **hash de la transcripció** de tot el que s'ha dit, i del secret compartit, el `psk` i la transcripció, deriven sis valors (`key_schedule`):
   una clau per a la senyalització (`sig`), una clau de mitjans i una sal per a cada direcció, i una clau de confirmació. Un confirm és un HMAC sobre la transcripció;
   si no coincideix, l'acord falla (`NotSecure`).

Comprometre's amb `nB` abans de veure la clau impedeix que cap costat dirigeixi el **codi de verificació**. El codi són quatre imatges
(emojis) triades d'un hash de la sala, la clau pública i `nB` (`sas_of`, sis bits cadascuna dels 64 de `SAS_EMOJI`). Totes dues
pantalles les mostren, i les dues persones les diuen en veu alta: si difereixen, algú és enmig, i pengen. OSYR també
les llegeix amb la veu, només en aquest ordinador (`osyr call say-code`).

Després d'això, tota la senyalització (les ofertes i respostes de WebRTC i els candidats de xarxa) es **segella** amb AES-256-GCM
sota `sig`, amb un comptador per costat (`seal_signal`): el servidor només veu més blocs opacs. Els missatges porten un primer byte, `0x01` per a
l'acord i `0x02` per a un de segellat (`_on_blob` a `rtc.py`).

## Trucades privades: l'ajudant de mitjans {#helper}

Python fa les claus; un programa separat fa el so. Per què: els mitjans han de passar per una pila WebRTC real, i
les claus les ha de tenir un procés petit i enfortit. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#RtcHelper}} arrenca
`osyr-call-rtc` i hi parla amb un objecte JSON per línia a la seva entrada i sortida estàndard (el protocol és escrit a
dalt de `package/osyr-call-rtc/src/main.cpp`). L'ajudant mai no veu el secret de l'enllaç; només rep les dues claus de mitjans,
amb `give_keys`, a la seva entrada estàndard. Els seus primers passos són `no_new_privs`, cap bolcat de memòria (un bolcat contindria les claus) i límits
de descriptors i de memòria.

Cada fotograma de veu es segella amb AES-256-GCM sota la clau de la direcció abans d'enviar-se (`FrameSealer` a `callcrypto.py`,
el mateix a l'ajudant i a la pàgina): una capçalera amb el comptador, després el fotograma farcit fins a un múltiple de 128 bytes, de manera que cada fotograma de veu tingui la
mateixa mida al cable. La clau es fa girar cada `FRAME_RATCHET` (2^20) fotogrames, i el receptor rebutja comptadors repetits o vells
(`REPLAY_WINDOW`, 128). Un fotograma que no es pot segellar no s'envia.

La **guarda**: l'ajudant substitueix el micròfon per silenci fins que ha segellat i enviat alguns fotogrames i ha rebut com a mínim un
fotograma segellat de l'altre costat; si això no ha passat 3 segons després de «connected» (`GUARD_MS` a `main.cpp`), la
trucada s'atura amb `no_frames`. Python ho torna a comprovar (`GUARD_S`, 5 s). La persona veu el codi `NOT_PRIVATE`. D'aquesta manera una compilació on segellar no fa res en silenci no pot fer una trucada sense protecció.

Si el camí de xarxa es trenca (per exemple el wifi canvia), tots dos costats intenten fer una connexió nova (un **tram**, *leg*) durant fins a `RECONNECT_S`
(45 s), amb les mateixes claus i comptadors, abans que la trucada acabi amb `CONNECTION_LOST`.

## TURN {#turn}

Un camí directe no sempre existeix. Després d'acordar les claus, `Peer._start_media` demana al servidor credencials de vida curta
(`turn.cred`) i també dona a l'ajudant l'adreça del repetidor. El repetidor només passa fotogrames segellats. El servidor [[glossary#stun|STUN]] per defecte és
`stun:stun.cloudflare.com:3478` (`DEFAULT_STUN`); la persona el pot canviar a `~/.config/osyr/call/private.json` (`settings`).

## Tocs, targetes i identitat {#rings}

Un enllaç per correu funciona per a qualsevol. Per a un altre OSYR hi ha una manera més agradable, la **targeta de trucada** (`osyr call card`): una clau X-Wing de llarga durada
i una **bústia** al servidor (un id aleatori). La cadena de la targeta comença per `osyr-call-card:v1.`; la dones a les persones que et poden trucar
(o ve de l'aplicació Contacts). `osyr call private` fa llavors `box.ring`: el secret de la sala, segellat a la clau de la targeta
(`ring_seal`), es deixa a la bústia. El servei {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call-ring.service}}
(apagat fins que la persona l'activa; `osyr-calld-ring`) manté un long poll a la bústia (`Listener`), obre cada toc, ignora repeticions i tocs vells,
i mostra un avís. Tens `RING_ANSWER_S` (40 s) per respondre.

Un toc que prova la clau de la targeta de qui truca dona a la trucada una **comprovació d'identitat**: cada costat envia a l'altre un text xifrat a la seva clau de targeta
i després un MAC que només el posseïdor de la clau pot calcular (`_on_identity`); els mitjans només comencen quan és correcte, i la trucada acaba amb
`IDENTITY_FAILED` si la prova no arriba dins de `ID_S` (15 s). Quan la persona ha comparat les quatre imatges amb aquell contacte, `osyr call verify` fa que el
contacte sigui **verificat** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/trust.py}}): la trucada següent amb la mateixa clau no necessita comparar; si la clau canvia, un avís es queda fins que tornin a comparar.

Una trucada també pot acabar abans que s'accepti la prova de l'altre costat (`close_out` a `private.py`). En un toc de targeta, un cop existeixen les claus: una prova errònia o que arriba tard, o qualsevol altra cosa incorrecta que arribi abans (una prova mal formada, un missatge segellat que no s'obre: `NOT_SECURE`), dona l'avís que l'altre costat no ha pogut demostrar qui és. Una connexió perduda es comunica juntament amb «La trucada amb {who} ha acabat abans de comprovar qui era.» Si penges tu, l'avís és el de sempre. Qualsevol altre final, per exemple que l'altre costat pengi primer, dona només aquesta frase, sense acusar ningú. Un toc per correu la dona acabi com acabi la trucada. Una trucada que acaba abans que existeixin les claus dona l'avís habitual.

Una persona també pot tenir un **enllaç personal** (`osyr call mylink`, enllaços `r2.`): una adreça estable que qualsevol pot obrir en un navegador per trucar-li.
La pàgina fa una sala nova i truca a la bústia del propietari (`link.ring`). El propietari hi pot posar un horari, i un toc que arriba fora d'horari es rebutja.

L'assistent mai no veu un enllaç, una targeta, un codi de verificació ni una adreça: només es mostren a una persona en un terminal (i es posen al porta-retalls
marcats com a sensibles). L'assistent pot saber que una trucada s'ha començat, acabat o fallat, amb un codi.

## Mode toc: sonar amb una invitació per correu {#ring-mode}

Un toc de targeta exigeix que qui truca tingui la targeta de qui rep. El **mode toc** dóna el mateix resultat («sona com un telèfon») per a un
enllaç de trucada que arriba **per correu**, però només si ve d'un **contacte verificat**. Està apagat fins que la persona l'encén i funciona en quatre passos. El disseny i la seva revisió són a
`docs/CALLS-PLAN.md`, apartat 5.10.

1. **Un secret entre dos titulars de targeta.** Al final d'una trucada amb targeta, els dos costats poden calcular una **clau de toc del parell** (`Peer.pair_ring_key` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}): un HKDF dels dos
   acords de claus d'aquella trucada i de les dues claus públiques, de manera que ningú més la pot conèixer i és nova a cada trucada. Una sessió la guarda només per a una targeta **verificada** (`Session.keep_pair_key`, a l'instant si el
   contacte ja és verificat, i si no quan la persona confirma les quatre imatges). Viu a `~/.config/osyr/call/secrets/pairkeys.json` (0600), les 3 més recents per targeta, i desapareix quan desapareix la verificació:
   `osyr call unverify`, una clau canviada, una targeta substituïda (`trust.remember_pair`, tot sota un mateix pany, `locked` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ringkey.py}}; les claus s'esborren *abans* que la marca).
2. **L'etiqueta.** Quan `osyr call private` envia un enllaç per correu a un contacte verificat, calcula també una capçalera `X-OSYR-Ring` per cada targeta d'aquell contacte que tingui clau de parell (com a màxim 4; `ring_tag_make`): l'id curt
   de la clau, l'hora, veu o vídeo, i un MAC sobre la sala, l'adreça del destinatari i les empremtes de les dues targetes en l'ordre remitent-destinatari (una etiqueta mai es comprova a l'inrevés). Les diverses targetes venen de la funció
   **diverses targetes per contacte**: un contacte té una targeta principal i fins a 3 més, una per cada altre dispositiu (`osyr call card save --device`, només de la persona, en un terminal; `trust.ring_cards` llista les verificades). `card devices`, `card remove` i `card save --device` troben el contacte amb {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#contact_name}}: un nom que ja identifica una targeta, un dispositiu o una marca de verificat s'usa tal com s'ha escrit; si no, n'hi ha prou amb el nom de pila quan coincideix un sol contacte, diverses coincidències es rebutgen (mai no s'endevina) i no es reanomena ni s'uneix res del que hi ha desat. Les etiquetes
   arriben a Mail al `_meta` de la petició, mai com a argument, així que ni una paraula d'una ordre ni l'assistent poden posar una capçalera, i Mail refusa una etiqueta que no compleixi el patró estricte ([[falken-apps#host]]).
   `--video` fa la mateixa invitació per a una videotrucada.
3. **El vigilant.** `osyr call mailring on` (només de la persona, en un terminal: mostra què passarà, pregunta i ofereix hores de silenci) escriu `~/.config/osyr/call/mailring.json` i activa la unitat d'usuari
   {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-mail-ring.service}}, que executa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-mail-ring}} (no bolcable, sense fitxer core, amb límit de memòria). És una segona connexió IMAP al propi compte de Mail de la persona, de només lectura a INBOX, que espera amb IDLE i
   **no marca, mou ni esborra res**. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailringcli.py#on_cmd}} és l'ordre; l'assistent pot executar `status`, `off` i tot el que faci el dispositiu més callat, i rep `USER_ONLY` per al que el faci sonar més.
4. **Les comprovacions i després el toc.** Per cada correu nou, `Watcher._consider` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailring.py#Watcher}} segueix un ordre fix i s'atura al primer «no»: la forma de l'etiqueta; el seu id de clau entre les claus de parell d'aquest dispositiu; exactament un enllaç
   de trucada del servidor configurat a la part de text pla; el MAC (`ring_tag_check`); que la targeta sigui **ara** una targeta verificada d'un contacte; l'hora de l'etiqueta davant la data del proveïdor; un registre persistent de sales ja vistes;
   frescor (3 minuts); límits (3 per contacte en 10 minuts, 12 per hora en total); silenci i hores de silenci; i només aleshores **`room.peek`**, amb un pressupost, perquè una allau de correus vells no gasti els límits del servidor.
   Si la sala és `gone` (qui trucava ha penjat, o ha contestat un altre dispositiu de la persona) no sona res. Si ho passa tot, el vigilant lliura el toc a l'escoltador de targeta de [[calls#rings]] pel seu sòcol de control (`ring_mail`; l'escoltador comprova
   l'id d'usuari de l'altre costat, la targeta i l'hora una altra vegada, i pren el nom dels contactes, mai del correu), o executa un de propi. Mentre sona, fa `peek` cada 3 segons. Després la trucada és una trucada privada normal i fa la prova
   d'identitat de la targeta; només una prova que **ha arribat malament** esborra les claus de parell. El que no sona es converteix en un avís discret de «trucada perduda» i una línia a l'historial.

Tot el que envia un servidor de correu hostil es tracta com a no fiable: els literals de més de 64 KB o més de 4 MB per a una resposta tallen la connexió (`mailring._guard`), un correu que no pot llegir se salta, res del que digui un servidor acaba el vigilant, i les esperes de
reconnexió creixen de 30 segons a 15 minuts. Amb diverses persones en un ordinador només sona per a la persona amb sessió oberta (és una unitat d'usuari); les invitacions de les altres continuen sent correus i passen a trucades perdudes quan inicien sessió. El que pot veure el
proveïdor de correu és al text de consentiment, `MAILRING_WORDS` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py}}, i a l'ajuda.

## El servidor de trucades {#server}

{{file:scripts/call-server.py}} és el servidor. «Només presenta dos costats»: un servidor HTTP Python de la biblioteca estàndard amb un sol URL,
`POST /api/v1`, que pren un objecte JSON amb un `op`. Els ids no apareixen mai al registre d'un servidor web. Les operacions principals, tal com es llisten a la seva capçalera:

| Op | Significat |
| --- | --- |
| `pow.challenge` | un repte nou de prova de treball |
| `room.create`, `room.join` | fer una sala (costat a), o unir-s'hi amb el secret d'unió (costat b, una vegada) |
| `room.send`, `room.recv` | passar un bloc a l'altre costat; `recv` és un long poll (respon als 25 s sense res) |
| `room.peek` | només lectura: la sala de l'enllaç encara espera el seu convidat (`waiting`) o no (`gone`)? El fa servir el mode toc |
| `room.end` | acabar la sala; s'oblida 10 s després |
| `turn.cred` | credencials TURN de vida curta per als dos costats d'una sala viva |
| `box.open`, `box.ring`, `box.wait` | bústies per als tocs |
| `link.set`, `link.get`, `link.ring`, `link.off` | l'enllaç personal |
| `group.*` | sales de grup: trucar, admetre, enviar, rebre, bitllet de reenviador |

Tot viu a la memòria i no s'escriu res al disc. Els límits de bytes i de temps (`MAX_BYTES`, límits per adreça) rebutgen abans que la memòria
s'acabi. El cos ha de ser UTF-8 estricte, i `json_depth` ({{file:scripts/call-server.py#json_depth}}) rebutja el JSON niat a més de `MAX_DEPTH` (32) nivells abans d'analitzar-lo: tota petició és un objecte pla, i amb Python 3.12 un niament profund feia caure el servidor sencer a la pila petita d'un fil de petició. Una prova errònia rep `gone`, la mateixa resposta que una sala que falta, de manera que la resposta no diu a ningú quines sales existeixen. Com s'instal·la a ccmai.org es
descriu a {{file:scripts/osyr-call.service}} (el seu propi compte, sense `/home`, límit de memòria) i {{file:scripts/osyr-call-apache.conf}}
(Apache passa `/api/` i `/sfu/`); és fora d'aquest capítol.

## La pàgina {#page}

{{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}} és el que obre un convidat: `call.html`, `call.js`, `callcrypto.js` i els workers, amb les biblioteques de
criptografia noble incorporades a `vendor/` (els seus hashes a `vendor/HASHES`). No es carrega res de fora. El secret de l'enllaç es
llegeix només del fragment de l'adreça. No es podia confiar en la transformació d'àudio pròpia de WebKit a l'escriptori d'OSYR (la capçalera de `rtc.py` diu que WPE WebKit no té cap Encoded
Transform que funcioni), per això OSYR fa servir l'ajudant en lloc de la pàgina per a les seves pròpies trucades.

{{file:scripts/call-page-pin.py}} fixa la pàgina: escriu a `call.html` un import map amb el SHA-384 de cada mòdul JavaScript que la
pàgina importa (els workers de mòdul no tenen import map, de manera que `transform-worker.js` i el que importa no estan coberts), i escriu `csp.txt`, la
capçalera Content-Security-Policy amb el SHA-256 d'aquell mapa en línia i cap altre script en línia permès. La prova de la pàgina l'executa amb `--check`.

## Vídeo i compartir pantalla {#video}

Les trucades privades poden portar una càmera i una pantalla compartida, com a vídeo VP8, segellat per fotograma igual que la veu. L'ajudant l'envia i el rep
però **mai no descodifica** el vídeo de l'altre costat: passa els fotogrames oberts, encara codificats, a `osyr-call-view`, que els descodifica al seu propi sandbox
(`media.py`). `osyr-call-capture` llegeix la càmera o la pantalla i dona fotogrames en brut a l'ajudant mitjançant un descriptor de fitxer.
La càmera és vigilada: el programa de captura no obre res fins que se li dona una paraula d'un sol ús, i això només es dona després que la barra hagi dibuixat «CAM call»
(`CAMERA_NO_INDICATOR` en cas contrari). Compartir tota la pantalla envia fotogrames negres mentre una finestra privada (la caixa de contrasenyes) és a la pantalla, i es diu a la persona.
Les ordres són `osyr call camera on|off` i `osyr call share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/videocli.py}}); encendre una càmera és sempre un acte propi de la persona.

## La finestra de la trucada {#window}

`osyr call window` mostra la trucada fins que s'acaba; `h` penja i `m` silencia
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#window_main}}). Des de la v0.76.0 una resposta només compta
per a la pregunta que hi havia a la pantalla quan es va prémer la tecla: `y` per verificar i, en un grup, `a` (admetre), `d` (denegar),
`r N` o `q N` (treure). Quan canvia sobre qui o sobre què es pregunta, el que s'havia escrit abans es descarta com a resposta (es
llegeix, no s'esborra de la memòria intermèdia, de manera que mai no es perd un penjar o un silenciar), i mentre continuen arribant tecles res no respon encara la
pregunta nova.
Un enganxat es descarta sencer i mai no respon les preguntes de la finestra ni val com a `h` o `m`; la finestra avisa que no l'ha agafat.

## Trucades de grup {#group}

Una trucada de grup privada té fins a 8 persones. `osyr call group` (a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcli.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/group.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/grouppeer.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcrypto.py}})
fa una sala de grup; els contactes reben un toc amb un bitllet d'un sol ús, i qualsevol altre amb l'enllaç del grup **truca a la porta** (*knocks*) i espera en una sala d'espera fins que l'amfitrió l'admet (`admit`, `deny`, `remove`, `lock`).
Cada parell de membres fa l'acord anterior; la veu es segella amb **claus de remitent** (*sender keys*) que canvien (èpoques) quan algú s'uneix o marxa.
Quan el servidor de trucades té un reenviador, cada grup el fa servir des del principi i no torna enrere; fins a `SFU_MAX` = 8 persones. Sense un, cada
parell de membres té la seva pròpia connexió (una «malla»), sempre mitjançant el repetidor [[glossary#turn-relay|TURN]], mai un camí directe (sense repetidor vol dir `no_relay`), i com a
màxim hi caben `MAX` = 4.

El reenviador, **osyr-sfu** ({{dir:sfu/}}, escrit en Go amb la biblioteca WebRTC Pion), rep els fotogrames segellats de cada membre i els envia als altres. No té cap clau i no obre res; no
descodifica, no barreja ni tria qui parla. Cada membre hi té una connexió. El servidor de trucades dona a un membre admès un bitllet de 60 segons (`group.sfu`) i diu al reenviador quan
algú se'n va (una expulsió) o renova el lloguer de cada membre present cada dos minuts; una connexió no renovada a temps es tanca. A `consent.go`, el reenviador només envia mitjans a una adreça mentre aquella adreça continua responent les seves pròpies comprovacions, de manera que un membre
no pugui fer que enviï una inundació a un desconegut. La unitat de systemd del reenviador és `sfu/deploy/osyr-sfu.service`.

## El que això no fa {#limits}

- El servidor de trucades i el repetidor veuen **qui parla amb qui, quan i quant** (adreces i mides), no el que es diu.
- El codi de verificació només protegeix si les dues persones el comparen de debò. Un contacte verificat no el necessita de nou.
- Un toc o una trucada SIP només arriba mentre el servei corresponent s'executa: `osyr-call.service` necessita un compte, i `osyr-call-ring.service` i `osyr-mail-ring.service` són apagats fins que la persona els activa (`osyr call mailring on` activa el segon).
- La veu és Opus a una taxa fixa i els fotogrames es farceixen, de manera que les longituds diuen poc, però el ritme d'una conversa encara el pot veure el repetidor.
