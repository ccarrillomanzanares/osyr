---
id: osyr-cli
title: Il comando osyr e le sue risposte JSON
short: Il comando osyr
summary: Un solo comando per la persona e per l'assistente: come cli.py smista verso ogni spazio, la forma del risultato che ogni comando restituisce, l'aiuto per il modello e la traccia che ogni esecuzione lascia.
commit: be28ecde
---

## Perché esiste questo pezzo {#why}

OSYR è costruito per un piccolo modello locale. Un modello di pochi miliardi di parametri è bravo a seguire una ricetta
fissa e pessimo a leggere l'output libero degli strumenti di Linux: `nmcli`, `iw`, `lsblk` e `systemctl` stampano
tutti in modo diverso, e un errore nel leggerli è un'azione sbagliata. La risposta del progetto (vedi [[start-here]]) è
adattare il sistema al modello: dare all'intero sistema **un solo comando, `osyr`**, le cui risposte hanno sempre la
stessa forma.

Lo stesso comando lo usa la persona in un terminale. Quindi una persona che digita `osyr net status` e l'assistente che
lo esegue ottengono lo stesso programma, gli stessi controlli e, con `--json`, gli stessi campi. Questo capitolo spiega
come è composto quel comando: come trova il codice giusto per un comando, che aspetto ha ogni risposta, come funziona
l'aiuto per il modello e i pochi piccoli helper che ogni comando condivide. Cosa fa dentro ogni comando appartiene al
capitolo della sua area; l'elenco completo è in [[commands]].

## Dalla tastiera a un comando {#dispatch}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr}} è lungo undici righe. Dà al processo il nome `osyr`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}}), mette `/usr/lib/osyr` nel percorso di import e
chiama `main()` da {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#main}}. Tutto il resto è un pacchetto
Python, `osyr`, in `/usr/lib/osyr/osyr/` (l'`__init__.py` della cartella è una descrizione di un paragrafo del
contratto).

### Gli spazi e `register` {#register}

Uno **spazio** è la prima parola dopo `osyr`: `net`, `ui`, `files`, `update`... Ogni spazio è un modulo (o un piccolo
pacchetto) e ogni modulo ha una funzione `register(sub)`. Aggiunge il proprio sotto-parser al parser principale con
`sub.add_parser(name, help=...)`, aggiunge i suoi sotto-comandi e le sue opzioni, e collega la funzione che esegue
ciascuno con `set_defaults(func=...)`. `ui` è un buon esempio:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py#register}} registra da sé `brightness`, `keyboard`, `clock` e
`screenshot`, e chiede a `idle`, `theme` e `display` di aggiungere i propri ([[desktop]]). Aggiunge anche `ui restore`, un comando solo della persona: viene lasciato fuori quando il parser è costruito dentro la chat (`PERSON_COMMANDS` in `ui.py`, o `OSYR_CHAT_SESSION`).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}} è l'unico posto in cui esiste l'elenco degli
spazi. Importa ogni modulo e chiama il suo `register`, in un unico elenco fisso (quasi alfabetico); `people`
([[people-and-homes]]) viene caricato a parte, e solo se il suo file esiste (un errore al suo interno non viene
nascosto). Il parser è **argparse** della libreria standard di Python, avvolto in una piccola classe, `Parser`, il cui
`error()` solleva `UsageError` invece di stampare e uscire. È così che la chat dell'assistente può chiedere "questo
comando è valido?" senza che il parser scriva sullo schermo.

:::note
`--json` è accettato in qualsiasi posizione (`osyr net status --json`). `main` lo toglie dall'elenco degli argomenti
prima di analizzarlo, così nessun comando deve dichiararlo.
:::

### Eseguire un comando {#main}

`main(argv)` fa questo, in ordine:

1. Costruisce il parser e rimuove `--json`.
2. Controlla se la prima parola è un'**applicazione Falken** (`falken_app`): una parola che non è uno degli spazi
   propri di osyr ma è il nome di un'applicazione installata, come in `osyr notes list`. Quei comandi non sono nel
   parser; ogni applicazione dichiara i propri, e `falkencli.run` li gestisce ([[falken-apps]]). Uno spazio proprio di
   osyr vince sempre su un'applicazione con lo stesso nome.
3. Altrimenti analizza gli argomenti. Un errore diventa il risultato `USAGE` con il suggerimento "Run: osyr --help".
4. Esegue la funzione del comando, `args.func(args)`, che restituisce un `Result` (sotto).
5. Se qualcosa solleva un'eccezione, la risposta è comunque un risultato, `INTERNAL_ERROR`, con il suggerimento "A
   fault in OSYR itself, not something to try again" (Un guasto di OSYR stesso, non qualcosa da riprovare) e la riga
   che dice come segnalarlo. Ctrl+C termina con codice di uscita 130. Un tipo di guasto non è un guasto di OSYR: un `OSError` su un file o una cartella con uno dei numeri di errore in `FILE_ERRNOS` (disco di sola lettura, nessun permesso, disco pieno, cartella inesistente...) diventa il risultato `FILE_ERROR`, con il luogo e il motivo in parole semplici da `why_not` (`_WHY` in `result.py`), perché è un problema della persona. Un comando che sa fare meglio ha già risposto con parole sue (come fa `osyr passwords export` con `CANNOT_WRITE`), quindi questa è la rete sotto di lui; il luogo viene comunque tracciato come crash, così si trova un comando che avrebbe dovuto intercettarlo.
   Quale `OSError` conta lo decide `persons_file_error` in `cli.py`: gli errori del disco (`DISK_ERRNOS`: sola lettura, pieno, nessun permesso, ingresso/uscita) contano sempre quando nominano un file,
   ma «nessun file di questo nome» e simili solo per un percorso completo fuori dai luoghi propri di OSYR (`SYSTEM_PLACES` e le cartelle `osyr` della persona); un errore nell'avvio di un programma, o un file proprio di OSYR che manca,
   resta `INTERNAL_ERROR` ([[glossary#file-error]]).
   (Novità della v0.72.0.)
6. **Lascia una traccia** (`trace.record`) delle parole del comando, del suo codice di risultato e di quanto tempo è
   durato. Mai i suoi argomenti né la sua risposta. Le tracce sono ciò che raccoglie la segnalazione di problema
   ([[diagnostics]]). Due eccezioni registrano solo i fallimenti: `clipboard record`, che viene eseguito a ogni copia, e un
   risultato segnato `quiet` (dalla v0.73.0: una risposta ok che non ha fatto nulla, come l'esecuzione da parte di un timer dei promemoria che non avevano
   nulla da dire, `remind.py`).
7. Stampa il risultato ed esce con 0 (`ok`) o 1.

## La forma di ogni risposta: Result {#result}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/result.py#Result}} è l'unica cosa che un comando restituisce. I
suoi campi:

| Campo | Significato |
| --- | --- |
| `ok` | vero o falso |
| `code` | un codice stabile in inglese, `OK` o un errore come `NET_NO_LINK`; è su questo che si basano gli script e il modello |
| `data` | solo ciò che serve, come un piccolo dizionario |
| `hint` | il passo successivo suggerito, in una riga |
| `confirm` | un token, impostato quando il comando rifiuta di fare qualcosa di distruttivo finché non viene confermato |
| `text` | la stessa risposta per una persona (non fa parte del JSON) |
| `say` | per la risposta di un'applicazione, una frase da pronunciare (aggiunta al JSON solo quando è impostata) |
| `quiet` | una risposta ok che non lascia nessuna riga nella traccia (non fa parte del JSON) |
| `trace` | conteggi aggiuntivi e parole fisse per la riga della traccia (mai il contenuto) |

`emit(as_json)` lo stampa. Con `--json` la riga è `{"ok", "code", "data", "hint", "confirm"}` (più `say`). Senza,
una persona riceve il `text`, oppure `ERROR <code>` quando non ce n'è, poi il suggerimento; un fallimento va sullo
standard error. `fail(code, hint, data, text)` è il modo breve per costruire un risultato fallito. `REPORT` è una frase
condivisa ("the user types /report in the chat, or runs osyr-diag", l'utente digita /report nella chat, oppure esegue
osyr-diag) che i suggerimenti aggiungono dopo un guasto, così il modello sa che non deve eseguire lui stesso la
diagnostica.

:::why
Due regole tengono il modello lontano dai guai. Il **codice** è stabile e documentato, quindi una ricetta può dire "se
`NET_NO_LINK`, fai X" invece di analizzare delle parole. Il **suggerimento** mette il passo successivo nella risposta,
così il modello non deve ricordarlo. Un suggerimento è anche un'istruzione che il modello seguirà, quindi i
suggerimenti vengono scritti con cura.
:::

### Confermare qualcosa di distruttivo {#confirm}

Un comando che elimina, sostituisce o invia qualcosa non lo fa la prima volta. Restituisce `ok: false`, il codice
`CONFIRM_REQUIRED` e un token monouso in `confirm`, con la domanda nel suggerimento (per esempio in `files.py`,
`archive.py`, `box.py`, `ai.py`). Il comando viene eseguito solo quando è richiamato con `--confirm <token>`. Nella
chat, è la chat stessa ad aggiungere `--confirm` dopo che la persona ha detto di sì; un comando scritto dal modello che
porta già `--confirm` o `--elevated` viene rifiutato con `USAGE` (in `osyr-chat`; vedi [[guards]]).

## Aiuto per il modello: help_for e validate {#help}

Le istruzioni fisse dell'assistente nominano i comandi ma non possono contenere ogni opzione di ogni comando. Quindi
la chat chiede aiuto a `cli.py` solo quando serve:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#validate}} dice se un comando esiste e si analizza, e
  altrimenti restituisce l'errore. La chat lo chiama prima di chiedere alla persona di approvare un comando, così a
  nessuno viene chiesto di un comando che non esiste, e il modello riceve l'errore per correggersi. Per
  un'applicazione Falken accetta il comando: l'applicazione controlla da sé i propri argomenti.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_request}} dice se le parole sono una richiesta di
  aiuto (`screen record --help`). Conta solo quando ogni parola prima di `--help` è il nome di un comando: in
  `box run du -h x` il `-h` appartiene a `du`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_for}} scrive quell'aiuto: una riga di utilizzo, i
  sotto-comandi e le opzioni, ciascuno con il testo di aiuto del parser, tagliato a 1.500 caratteri. Nasconde ciò che
  il modello non deve vedere: le opzioni il cui nome corrisponde a `HIDDEN_OPTION` (`password`, `key`, `secret`,
  `token`, `insecure`, `yes`, `confirm`, `elevated`) e i passi che il sistema esegue da solo (un testo di aiuto che
  inizia con `(at boot)`, `(emergency` o `(desktop start)`, oppure soppresso). Il comando proprio del manutentore (`release`, in `UNLISTED` di `cli.py`) non compare in nessuna riga di utilizzo, elenco di scelte o aiuto, per nessuno: ci si arriva solo digitandolo. Il completamento della shell lo propone comunque.

La chat usa questi tre in `osyr-chat` (le chiamate `osyr_cli`, vedi [[assistant]]); il nome dello strumento nella
traccia è costruito da `command_words`, che tiene solo i nomi dei sotto-comandi, mai un argomento.

## Aiuto per le persone e per il modello: help.md {#doc}

Un solo file contiene la documentazione per l'utente, {{file:board/osyr/rootfs-overlay/usr/share/osyr/help.md}}. È
Markdown: ogni sezione `##` è un argomento. Lo leggono tre programmi:

- {{file:board/osyr/rootfs-overlay/usr/bin/osyr-help}} (Super+F1 in [[glossary#sway|sway]]) lo mostra in un terminale,
  a colori, tramite `less`; con `--plain` lo stampa senza formattazione.
- La pagina di aiuto del sito web è prodotta da esso con `scripts/render-web.py`.
- `osyr doc` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/doc.py}}) lo cerca, per l'assistente e per la
  persona.

`osyr doc` senza parole elenca gli argomenti. Con delle parole, `doc` assegna un punteggio a ogni sezione (`score`): le
parole che sono nel titolo contano tre volte, quelle nel corpo una, e una riga nascosta `<!-- search: ... -->` alla
fine di una sezione aggiunge altre parole (altri modi di dirlo, in spagnolo e in altre lingue) che non vengono mai mostrate;
l'intera domanda trovata come frase in quelle parole ne aggiunge altri due. Restituisce le due sezioni migliori,
tagliate a `MAX_CHARS` = 3000 caratteri in tutto. Quando nulla corrisponde, il codice è `DOC_NOT_FOUND` e il
suggerimento dice di dirlo e di non inventare passi.

### Versioni: `osyr doc changes` e `osyr version` {#version}

`osyr doc changes [vX.Y.Z]` legge {{file:board/osyr/rootfs-overlay/usr/share/osyr/changes.md}}: una sezione `##` per
versione. Il file è una copia in testo semplice del registro delle modifiche del sito web, scritta da
{{file:scripts/changes-md.py}}, che tiene le `KEEP` = 6 versioni più recenti (`tests/doc_cases.py` fallisce finché i
due differiscono). La prima sezione è la versione del **codice** installato, perché il file arriva con un
aggiornamento del codice.

`osyr version` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/version.py}}) stampa la versione, il commit e la
data della build, lo slot del sistema (A o B, [[boot-and-slots]]), il commit dell'ultimo aggiornamento del codice e il
modello di IA. La versione che mostra è `newest()` da `changes.md`, con ripiego su `build-info` dell'immagine.
`osyr version --sync` (nascosto dall'aiuto) viene eseguito come root a ogni avvio da `osyr-version-sync.service`:
scrive quella versione in `/etc/osyr/build-info` e `/etc/os-release`, così i due restano corretti dopo un
aggiornamento del codice o un ripristino della versione precedente ([[updates]]).

## Piccoli helper che ogni comando condivide {#helpers}

| File | Cosa offre |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/yesno.py}} | `yes()`, `no()` e `always()`: una risposta digitata a una domanda nelle sette lingue (`y`, `sí`, `oui`, `ja`, `sì`, `sim`...). Una risposta vuota è il valore predefinito della domanda. Scritto dopo che "oui" e "ja" erano stati presi per un no. `typed()` pone la domanda di un comando al posto di `input()`: contano solo i tasti premuti dopo la domanda, e un testo incollato aspetta Invio. Quando i tasti continuano ad arrivare, la risposta è `stuck` (vuota, oppure "n" dove il predefinito è sì) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/term.py#read_password}} | legge una password mostrando un `*` per carattere; Backspace e Ctrl+U funzionano. Ciò che è stato digitato o incollato prima della richiesta viene scartato, e, se i tasti non si fermano, si aspetta che finiscano (v0.76.0), così un solo incolla non può rispondere a una password e alla sua ripetizione |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}} | dà al processo un nome proprio in `ps`, `pgrep` e `top`, così `pkill python3` non termina mai l'assistente né i servizi di OSYR |

`procname.own` scrive il nome breve del kernel (`/proc/self/comm`, 15 byte) e poi la riga di comando nella memoria
stessa del processo (`/proc/self/mem`), senza alcun pacchetto aggiuntivo. Se non ci riesce, lascia il nome com'era:
non può mai impedire l'avvio di un programma.

## Completamento con Tab {#completion}

In un terminale, Tab completa i comandi `osyr`. Le parole vengono dal parser del comando stesso:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/completion.py}} percorre `build_parser()` e dà, a ogni livello,
i suoi sottocomandi e le sue opzioni, e nomi di file solo dove un argomento prende un file (dal suo nome: `file`, `path`,
`folder`...). Le opzioni che portano un segreto o saltano una domanda, e i passi eseguiti all'avvio, sono lasciate fuori, come
nell'aiuto dell'assistente (`cli.HIDDEN_OPTION`). Le parole sono **statiche**: nulla viene letto dal vault, dai file o dal
sistema quando si preme Tab, quindi è istantaneo e non può rivelare un segreto.

{{file:scripts/gen-osyr-completion.py}} scrive il risultato come uno script bash autonomo,
{{file:board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash}} (l'immagine ha il completamento incorporato di bash ma non
il pacchetto bash-completion), e `--check` fallisce quando il file consegnato non è quello che dà ora il parser. Il `.bashrc`
della persona lo carica con `source` ([[install-and-first-start]]). `tests/completion_cases.py` esegue completamenti veri in bash.

## Cosa dà e cosa non dà {#limits}

- Il contratto è lo stesso per tutti i comandi, ma ogni comando riempie `data` come gli serve; la pagina
  [[commands]] della guida elenca i comandi, non i campi.
- L'aiuto per il modello (`help_for`) è una comodità, non una misura di sicurezza: ciò che il modello può eseguire è
  deciso dalle guardie ([[guards]]).
- `osyr doc` trova le sezioni per parole in comune, non per significato, quindi un argomento ha bisogno delle parole che
  le persone usano (è a questo che servono le righe nascoste `search:`).
