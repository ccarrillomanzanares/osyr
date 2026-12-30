---
id: voice-anywhere
title: Voce ovunque: la finestra davanti e il prompt flottante
short: Voce ovunque
summary: Come premi per parlare, la modalità conversazione e un prompt flottante (Super+A) raggiungono l'assistente da qualsiasi finestra: la finestra davanti congelata dal sistema, lo strumento front, le domande poste dove sta la persona e i turni che lasciano il desktop com'era.
commit: be28ecde
---

## Perché esiste questo pezzo {#why}

L'assistente vive in una finestra di chat nel primo spazio di lavoro. Fino alla v0.70.0 una persona che parlava con premi per parlare da
un'altra finestra riceveva una risposta a voce, ma qualsiasi domanda che l'assistente dovesse porre ("posso farlo?") poteva ricevere
risposta solo nel terminale della chat, e alcuni strumenti spostavano la persona in un altro spazio di lavoro. Chi non può parlare o
sentire non aveva alcun modo di chiedere senza andare alla chat.

Questo pezzo rende l'assistente utilizzabile da qualsiasi finestra, in quattro parti:

1. **La finestra davanti** viene registrata dal sistema quando inizia una richiesta, mai indicata dal modello.
2. **Lo strumento `front`** lascia che il modello guardi quella finestra, solo quando la persona si riferisce allo schermo ("questa mail",
   "quello che ho qui"), e solo attraverso il lettore proprio dell'applicazione e le sue regole.
3. **Il prompt flottante** (Super+A) è una piccola finestra sopra qualsiasi altra, dove la persona scrive all'assistente e
   legge le sue risposte: la stessa conversazione della chat.
4. **I turni da lontano restano fermi**: una richiesta fatta mentre la persona non è nella chat non cambia alcun desktop né alcun fuoco, a meno che
   la persona abbia chiesto di vedere qualcosa.

Tutto avviene ancora nel processo della chat (`osyr-chat`, [[assistant]]): è l'unico posto in cui vive la
conversazione. La voce in sé è spiegata in [[voice]].

:::why
Ogni parte segue una sola regola: ciò che il sistema sa (quale finestra aveva il fuoco, quali tasti ha premuto la persona) è
affidabile; ciò che dice una pagina, una mail o il modello non lo è. Così la finestra è congelata dagli eventi di sway stesso, lo strumento non ha
argomenti, e a una domanda si risponde solo con un tasto che la persona preme in una finestra avviata dalla chat.
:::

## La finestra davanti {#front}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py}} tiene la registrazione. Il suo
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#Watcher}} è un thread della chat che esegue
`swaymsg -t subscribe` e tiene, a ogni momento, l'ultima finestra col fuoco che non sia quella della chat né quella del prompt
flottante (i loro pid sono esclusi). Quando inizia una richiesta, la chat copia quella finestra in sé (`Watcher.freeze`):

| Richiesta | Quando la finestra viene congelata |
| --- | --- |
| premi per parlare | alla pressione del tasto: `osyr-voice start` invia alla chat `FRONT_SIGNAL` (`SIGRTMIN+6`) |
| modalità conversazione | all'inizio di ogni enunciato (`on_speech` di `Talk`, [[voice#talk]]) |
| il prompt flottante | quando Super+A lo apre |
| scritta nella chat | all'Invio |

La registrazione congelata (`Snapshot`) indica la finestra con l'id di contenitore di sway, il suo pid con l'ora di avvio del pid, e il suo app
id. Quando viene letta più tardi e uno dei tre differisce, la risposta è `FRONT_GONE`. Un programma può al massimo far sì che la chat
congeli il vero fuoco di sway in quel momento; nulla può scrivere una finestra nella registrazione.

`front.is_away` decide se una richiesta è **da lontano** (away): una richiesta a voce, sentita o dal prompt la cui persona non era nella
finestra della chat quando è stata congelata. Ciò che si scrive nella chat non è mai da lontano. La chat da sola sullo schermo conta come essere nella
chat (`query_both` lo dice anche quando non c'è altra finestra), e quando sway non si può interrogare affatto si ritiene che la persona sia nella
chat: mai il prompt per impostazione predefinita.

### La finestra congelata nei comandi della chat {#front-env}

Novità della v0.72.0. La finestra congelata ([[glossary#front-window-freeze]]) risponde anche a «sposta questa finestra sulla scrivania 2». Prima di ogni comando `osyr app`, `osyr-chat` mette la finestra della richiesta nell'ambiente del comando come `OSYR_FRONT_WINDOW` (`FRONT_ENV`; viene prima rimossa, così un valore vecchio non resta mai). Il valore lo fa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#to_env}}: l'id del contenitore, il pid, l'ora di avvio del pid e l'app id o la classe X11, come JSON, mai un titolo, oppure `none` quando non c'era una finestra. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#from_env}} lo rilegge come `Snapshot`, e `still_there` controlla di nuovo che l'id, il pid, la sua ora di avvio e l'app id siano ancora gli stessi prima che `osyr app move front` o `osyr app where front` ([[the-box#desktops]]) tocchino qualcosa; altrimenti la risposta è `APP_FRONT_GONE`. Dalla chat il focus dal vivo non si usa mai: quando il comando gira può essere la finestra stessa della chat. Fuori dalla chat (un comando in un terminale) la variabile manca e si usa il focus dal vivo, escluse le finestre del terminale stesso. `osyr-chat` toglie di nuovo la variabile appena la chiamata finisce (`_run_osyr_args`), così nient'altro di ciò che avvia la eredita, e `app run` la tiene fuori dai programmi che avvia.

## Lo strumento `front` {#front-tool}

La chat offre sempre al modello uno strumento `front`. Non prende argomenti ed è pensato per frasi che si riferiscono allo schermo.
Il `tool_front` della chat chiama {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#describe}}, che procede
in quest'ordine:

1. Nessuna finestra congelata (la persona era nella chat): `FRONT_NONE`. Una seconda chiamata nello stesso turno: `REPEATED`.
2. Lo schermo è bloccato: `FRONT_LOCKED`. Sullo schermo c'è qualcosa di privato (la finestra del portachiavi, una password mostrata, un
   segreto, il video di una chiamata; i codici di `passwords/onscreen.py`): `FRONT_GUARDED`.
3. La finestra non c'è più o è cambiata: `FRONT_GONE`.
4. `classify` ordina la finestra: quelle proprie di OSYR (il portachiavi, la finestra del segreto, il video di una chiamata, la domanda della riunione, un
   prompt flottante che la chat non ha avviato, qualsiasi id `osyr-` o `falken-` non provato essere ciò che dice) non vengono mai
   lette (`FRONT_OWN`); un terminale non viene mai letto (`FRONT_TERMINAL`); una finestra del box o di un altro programma non ha
   lettore (`FRONT_NO_READER`). Una finestra con uno degli app id del browser è il browser (questi id sono esclusi dalla regola `osyr-`); qualsiasi programma può attribuirsene uno, quindi il passo 5 controlla di quale processo si tratta.
5. Una vista Falken (una finestra che un'applicazione ha aperto per mostrare qualcosa) viene riletta con la capacità di
   lettura propria di quell'applicazione. Il browser si legge con `browser tabs` e `browser read`, solo quando l'ultima
   finestra del browser guardata, come la conosce il collegamento del browser, è dello stesso processo di quella
   congelata. Il titolo della scheda deve inoltre essere l'inizio del titolo della finestra; senza il tuo sì a vedere
   l'elenco delle schede non c'è un titolo da confrontare prima della lettura, quindi si controlla dopo, e se non
   coincide il testo viene scartato (`FRONT_MISMATCH`; una finestra privata non ha una scheda corrente). Come ogni
   lettura di una pagina, richiede il tuo sì ([[assistant#after-firefox]]); senza, la risposta è `FRONT_NOT_ALLOWED`.

Il passo 5 non legge mai la finestra stessa: l'albero di sway, `/proc` e il file di richiesta di una vista dicono solo **quale** finestra è.
Il contenuto viene da `run_app` ([[assistant]]), quindi valgono tutte le regole di una chiamata di applicazione: la domanda per un
fornitore remoto, la domanda di invio dopo un riempimento del portachiavi, e il segno di contenuto esterno alla fine del risultato, che
contamina il turno. Il titolo di un programma viene dato solo a un modello locale, segnato come contenuto esterno, e mai quello di un browser.

Ogni chiamata lascia una riga attenuata nella chat, anche nel prompt e nell'avviso da lontano (`visible_line`):
`[looked at: Mail]`, `[looked at: a terminal (not read)]`, `[could not look: the screen is locked]`. Uno sguardo che la persona
non ha chiesto si vede. La traccia conserva solo codici, mai un titolo né il testo di una pagina.

Lo strumento `front` è rifiutato in un turno che ha già letto contenuto esterno (una mail, una pagina, una nota: il
`sess.read_outside` dell'agente, anche in un turno della modalità conversazione): la risposta è `FRONT_AFTER_OUTSIDE` e la riga
`[not looked at: this request already read outside text]`. Uno sguardo allo schermo deve venire dalle parole stesse della persona,
non da un testo che il modello ha appena letto.

## I turni da lontano lasciano il desktop com'era {#away}

Quando un turno è da lontano, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.application_env}} dà a ogni chiamata di applicazione `FALKEN_STAY=1` nel suo
ambiente (mai ereditato da quello della chat). OSYR Browser allora apre e cambia scheda senza spostare la
persona nel suo spazio di lavoro, a meno che la chiamata dica che la persona ha chiesto di vederlo (`screen=true`; [[falken-apps]]).
`osyr app run` riporta la persona nello spazio di lavoro in cui era quando un programma non riesce ad avviarsi ([[the-box#app]]).
La risposta di Super+Spazio viene detta a voce come prima; con il prompt chiuso, un turno vocale da lontano mostra anche due avvisi
discreti (`ask.notice_heard`, `ask.notice_answer`). Questi avvisi non portano parole della conversazione (un avviso viaggia in una
riga di comando che altri account possono leggere): il primo dice "OSYR ti ha sentito.", il secondo "Risposta pronta: Super+A la mostra.",
con al più il nome proprio di OSYR dell'applicazione guardata dallo strumento `front` (`[Mail]`, mai un titolo). Durante una condivisione dello
schermo, una registrazione dello schermo o dietro il blocco, il primo non viene mostrato e il secondo non porta alcun nome.

## Il prompt flottante {#prompt}

Super+A esegue `osyr-voice ask`, che invia alla chat `ASK_SIGNAL` (`SIGRTMIN+7`). Senza chat aperta, un avviso lo dice.
Il {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py#Server}} della chat apre allora la finestra, o dà il fuoco a quella
aperta:

1. Rifiuta mentre lo schermo è bloccato, e chiude la finestra quando arriva il blocco.
2. Prima termina una finestra a schermo intero (`end_fullscreen`), così il prompt non è mai nascosto sotto una pagina che ne disegna uno
   finto, e la barra mostra `● ASK` finché c'è il vero prompt (`osyr-status` chiede a `ask.live_window`).
3. Crea un socket nella cartella di runtime nascosta (`$XDG_RUNTIME_DIR/osyr/`, 0700) e un token casuale, vi scrive il
   token in un file 0600, e avvia {{file:board/osyr/rootfs-overlay/usr/bin/osyr-ask}} in una finestra foot (app id
   `osyr-ask`) con nel suo ambiente solo il percorso di quel file (`OSYR_ASK_TOKEN_FILE`), mai il token e mai nella
   riga di comando. La finestra legge il file una volta e lo rimuove (`_take_token`), così nulla che foot avvii dopo lo ha.
4. Accetta un solo interlocutore: un processo dello stesso utente, sotto la finestra foot che ha avviato, che dice il token
   (confrontato in tempo costante). Qualsiasi altro viene chiuso e tracciato.

La finestra mostra gli ultimi tre scambi (`HISTORY_EXCHANGES`), poi il turno così come viene scritto. Ogni riga scritta viene
messa in coda per la chat come messaggio `prompt` (`Server.line`) e trattata come parole scritte dalla persona. Una riga che sembra
una password viene rifiutata e non inviata. Funzionano lì solo alcuni comandi della chat (`SLASH_OK`: `/new`, `/talk`, `/look`,
`/stop` e pochi altri). `/stop`, Ctrl+C nel prompt (inviato come `/stop`) e `/talk off` agiscono subito, come nella chat,
e non vengono mai messi in coda (`control_line` in `osyr-chat`). Gli altri, e ogni password o
segreto, richiedono la finestra propria della chat, e il prompt lo dice. Il testo inviato alla finestra viene ripulito due volte (dalla chat e da
`osyr-ask`): al terminale arrivano solo caratteri stampabili, mai una sequenza di controllo, markup o un collegamento. Esc
su una riga vuota lo chiude. Il testo incollato lì è una sola riga e non parte mai da solo, e Ctrl+Z e Ctrl+Y annullano e ripristinano ciò che digiti ([[desktop]]).

## Le domande vanno dove sta la persona {#questions}

Il `where_person` della chat decide dove si pone una domanda di consenso: nel terminale della chat finché la finestra della chat
ha il fuoco, come prima; altrimenti nel prompt flottante (`ask_in_prompt`, aperto se serve), con la regola dei tasti del
portachiavi delle password ([[everyday-tools]]; i tasti digitati o incollati prima della domanda vengono prima scartati):

- una lettera casuale per ogni scelta (`KEYS`; mai Y, N o altre lettere facili da premere per abitudine);
- una lettera conta solo se premuta da sola, dopo che la finestra aveva il fuoco e 2 secondi senza tasti;
- Esc è no, e qualsiasi altro tasto premuto da solo è no (`wait_alone(other=True)`; la finestra propria del portachiavi
  mantiene la sua regola), così una lettera non si può trovare provando i tasti; anche 60 secondi senza risposta (`QUESTION_WAIT`) sono no. Una
  domanda rifiutata da un altro tasto o dal limite di tempo non viene posta di nuovo in quella richiesta (riceve no fino
  alla richiesta successiva della persona, `Server.new_turn`);
- il testo scritto non risponde mai, e nemmeno una voce: la modalità conversazione dice solo le parole fisse "A question is
  waiting in a window on the screen."

Il testo della domanda, che può portare un comando o le parole di una pagina, è disegnato in un blocco in cui ogni riga inizia con
`│ `, al massimo 8 righe (`QUESTION_LINES`); le scelte sono righe proprie di OSYR fuori da esso, così un testo non può disegnare una scelta.
Scrivere durante una domanda non risponde a nulla; il prompt dice che una domanda è in attesa. Dopo la risposta, un prompt aperto
solo per la domanda si chiude, e uno che era aperto ridà il fuoco alla finestra che lo aveva. Il terminale della chat stampa dove è andata la domanda e la risposta.

## Che cosa non fa {#limits}

- Il modello non sceglie mai la finestra che legge, e ne legge al massimo una per turno.
- Terminali, finestre del box, finestre proprie di OSYR e schermata di blocco non vengono mai letti; una finestra privata del browser non ha
  scheda corrente e non viene letta.
- Il codice a cui la persona dice sì (uno script, un interprete) gira come la persona e potrebbe ancora scrivere nel prompt o
  inviare segnali alla chat; la guardia della shell rifiuta tali righe dall'assistente stesso e chiede per il resto ([[guards]]).
- Alcuni comportamenti richiedono un vero desktop per essere verificati (una domanda mentre la persona scrive in una pagina, una risposta lunga nel
  prompt); `docs/VOICE-ANYWHERE.md` li elenca.
