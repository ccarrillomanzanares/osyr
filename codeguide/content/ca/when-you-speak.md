---
id: when-you-speak
title: Què passa quan mantens premut Súper+Espai i parles
summary: De prémer la tecla a la resposta en veu: la gravació, Cohere Transcribe, el torn del xat i la veu de Piper.
commit: 4d608411
---

Aquest recorregut és **prem per parlar**: mantens premut **Súper+Espai**, parles, deixes anar, i l'assistent respon a la pantalla i en veu alta. (El dictat, **Súper+Ctrl+Espai**, comparteix
els passos 1 a 8 i després escriu el text; la conversa sense mans és un altre bucle, descrit a [[voice]].) Cal que hi hagi una finestra de xat oberta, perquè el text
s'hi lliura. Els noms en negreta són els programes que actuen a cada pas.

## Mentre mantens la tecla {#hold}

1. **sway** veu la tecla. A {{file:board/osyr/rootfs-overlay/etc/sway/config}}, `bindsym --no-repeat $mod+space exec osyr-voice start` s'executa quan la tecla baixa, i
   `bindsym --release $mod+space exec osyr-voice stop` quan puja (`--no-repeat` perquè mantenir la tecla no iniciï molts gravadors). Vegeu [[desktop]].
2. **osyr-voice start** ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}}) crida `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}). Permet una sola gravació alhora. Si una gravació més antiga es va iniciar amb una tecla fa més de
   `LOST_S` (120 s), s'ha perdut el seu alliberament, i s'abandona. També envia al xat `FRONT_SIGNAL`, de manera que el xat
   registra la finestra que tenies al davant en aquell moment ([[voice-anywhere#front]]).
3. `voice.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#start}}) inicia **pw-record** (16 kHz, mono, 16 bits) escrivint un WAV a la carpeta amagada `/run/user/<uid>/osyr/`, i hi escriu el seu número de procés en un fitxer pid; el micròfon és el que tria `micpick.target()`: el que vas triar, si no el d'uns auriculars connectats, si no el per defecte, fixat perquè la gravació no passi mai a un altre (v0.72.0; v0.71.0 no triava mai el d'uns auriculars; [[voice#micpick]]). Si el que vas triar no hi és, la pulsació ho diu i no grava res.
   Només després silencia la veu pròpia d'OSYR (`stop_speaking`), de manera que el micròfon no pugui sentir l'assistent, i demana a la barra que mostri la marca de gravació.
4. `ptt.ensure_server()` inicia **osyr-voice serve** en segon pla si no hi ha cap reconeixedor carregat. Aquest procés executa **asr-server** (el servidor de llama.cpp amb Cohere Transcribe) en un socket de la carpeta d'execució, de manera que el model es carrega mentre parles.
   Si el mode de conversa ja en té un, es fa servir aquell. El servidor es queda 300 segons després de l'última pulsació (`IDLE_S`).

## Quan deixes anar {#release}

5. **osyr-voice stop** executa `ptt.stop()`, que atura el gravador amb SIGINT (perquè el WAV es tanqui bé). Una gravació de menys de 0,6 s (`MIN_SECONDS`) es llança i no passa res.
   Si l'alliberament ha anat tan de pressa que la pulsació encara no havia iniciat el gravador, deixa un fitxer de marca i la pulsació es rendeix (`RELEASED_FIRST`).
6. Una gravació saturada baixa un pas el guany de la targeta (`mic_review`, de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}}), amb un avís.
7. **La cua.** `voice.transcribe()` agafa un tiquet (`ptt.queue`): només s'executa una transcripció alhora, en l'ordre en què es demanen. Si ja n'hi ha una en marxa, un avís diu «Still understanding what you said before» (Encara estic entenent el que has dit abans).
8. **asr-server** llegeix el so ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#recognise}}): a través del servidor carregat si és a punt (espera fins a `LOAD_WAIT`, 60 s, per a un servidor que encara es carrega), o si no a través d'un servidor arrencat per a aquesta sola lectura. La llengua ve del teu paràmetre
   (`osyr audio voice language`); si no n'hi ha cap, es dedueix de les paraules, recorrent a l'última llengua sentida o a la del sistema ([[voice]] té les regles). Un enregistrament sense veu no s'envia mai al model (s'inventaria una frase), i un de menys de 3 s es llegeix en la llengua esperada. El català no s'escolta: se't diu clarament i no es lliura res. El resultat és el text i la llengua.

## Al xat i de tornada {#chat}

9. **osyr-voice** crida `voice.deliver()`, que escriu `{"text", "lang"}` a `chat.inbox` a la carpeta amagada `/run/user/<uid>/osyr/` i envia el senyal SIGUSR1 a **osyr-chat** (el seu pid és a `chat.pid`, allà mateix).
   Les paraules que ja esperen a la safata d'entrada es conserven: les noves van després. Sense cap xat obert només sents «No chat window is open.» (No hi ha cap finestra de xat oberta.) i el pas acaba.
10. **osyr-chat** es desperta, llegeix la safata d'entrada (`read_inbox`) i pren les paraules com el teu missatge següent. Inicia un torn amb la llengua parlada, com si haguessis escrit la línia ([[assistant]] descriu un torn:
    el model, les eines, les guardes). Si ets en una altra finestra, el torn és **d'absència**: no canvia cap escriptori ni
    cap focus, i qualsevol pregunta que et faci es fa a l'indicador flotant ([[voice-anywhere]]).
11. Quan la resposta s'acaba, `answered()` a `osyr-chat` veu que el teu missatge va ser parlat (hi ha una llengua parlada fixada) i crida `voice.speak()` amb la resposta. (En el mode de conversa la resposta ja s'havia dit tros a tros.)

## La resposta en veu {#answer}

12. `voice.speak()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}) primer comprova que prem per parlar no estigui gravant de nou (si ho fa, s'omet i el text es queda a la pantalla). Treu les marques de markdown, tria el motor amb `tts_engine`
    (**Piper** si la llengua té una veu i tu no hagis triat **espeak** i una mesura encara vàlida no digui que Piper és massa lent en aquest ordinador: [[voice#tts-engine]]), i inicia una veu al seu propi grup de processos.
13. Amb [[glossary#piper|Piper]], **osyr-say-piper** llegeix la resposta frase a frase: **sherpa-onnx** escriu cada frase com a WAV mentre **pw-play** reprodueix l'anterior, de manera que la veu comença en un parell de segons.
14. Quan la veu acaba, **osyr-speak-done** escriu una línia al registre d'eines (motor, llengua, temps i codi de sortida, mai les paraules). Si la veu ha fallat, el xat t'ho diu una vegada.

Si prems **Súper+Espai** de nou mentre parla, el pas 3 la talla a l'acte.

## On mirar després {#next}

- [[voice]] explica cada peça amb més profunditat: la cua, els models, els motors, el nivell del micròfon.
- [[voice-anywhere]] cobreix la finestra de davant, l'indicador flotant (Súper+A) i els torns d'absència.
- [[calls]] cobreix què passa quan el micròfon fa falta per a una trucada.
