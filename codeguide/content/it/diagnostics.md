---
id: diagnostics
title: Diagnostica: tracce, autotest e segnalazioni di problemi
short: Diagnostica
summary: Come OSYR aiuta quando qualcosa non va: la traccia che ogni strumento lascia, osyr sys e il suo test dell'hardware, la diagnosi del computer lento, osyr-hwtest, e la segnalazione di problema con il suo ricevitore.
commit: be28ecde
---

## Perché esiste questo pezzo {#why}

OSYR gira su computer comuni che nessuno ha provato prima: un chip wifi con un driver difettoso, una ventola intasata, una
batteria consumata. Quando qualcosa va storto il proprietario non sempre sa dire cosa, e chi lo deve sistemare
non vede la macchina. Perciò OSYR ha quattro aiuti, dal più piccolo al più grande:

1. **Una traccia.** Ogni strumento scrive una riga su ogni esecuzione, così una segnalazione successiva può dire cosa è fallito e quando.
2. **Autotest.** `osyr sys selftest` e `osyr-hwtest` controllano l'hardware e dicono cosa funziona.
3. **Una diagnosi.** `osyr sys diagnose` risponde a "perché il mio computer è lento?" e propone rimedi.
4. **Una segnalazione di problema.** `osyr-diag` impacchetta i log e i risultati dei test e, se la persona è d'accordo, li invia a un
   ricevitore gestito dal progetto.

Una regola attraversa tutti e quattro: ciò che lascia il computer è **scelto per nome e controllato**, e non contiene mai ciò che
la persona ha scritto, detto o conservato. Ogni sezione qui sotto dice cosa significa per la sua parte.

## La traccia: una riga per esecuzione {#trace}

Il file {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py}} scrive `~/.local/state/osyr/tools.log`, una riga JSON per ogni esecuzione di uno
strumento. Una riga ha l'ora, il `tool` (le parole del comando stesso, come `box install`; mai ciò che le segue), un
`event` (`ok`, `fail`, `crash`, `interrupted`...), un `code` di risultato (come `NET_NO_LINK`), i `seconds` impiegati e
un breve `detail`.

Chi la scrive: `main()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py}} registra ogni comando `osyr` dopo che è finito
([[osyr-cli]]), con i frame dell'errore se è andato in crash. Uno strumento Python può avvolgere il proprio lavoro nella classe
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py#timed}}. Uno script di shell chiama il piccolo programma
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-trace}} (`osyr-trace TOOL EVENT [CODE] [SECONDS] [DETAIL]`, che esce sempre con 0).

Tre regole mantengono il log innocuo:

- **Il log controlla ciò che riceve**, chiunque chiami. Un nome di strumento che non è fatto di semplici parole minuscole, un evento o un
  codice di forma sbagliata: diventano tutti `?` (`record`, con i modelli `TOOL`, `EVENT`, `CODE`).
- **Il dettaglio viene ripulito** da `scrub`: indirizzi web, indirizzi email e cartelle vengono sostituiti (un percorso conserva solo
  il nome del file), diventa una sola riga e viene tagliato a `DETAIL_MAX` (200) caratteri. `clean_fields` fa lo stesso per
  i campi di testo libero del log della chat.
- **Un crash nomina luoghi, non messaggi.** `crash` scrive `cli.py:71 main > box.py:412 make ; OSError`: nomi di file,
  numeri di riga, nomi di funzioni e la classe dell'errore, mai il testo dell'errore (potrebbe contenere un titolo o un nome). Un errore di file che `cli.py` trasforma nel risultato `FILE_ERROR` ([[osyr-cli]]) viene comunque tracciato come crash, così si trova un comando che avrebbe dovuto gestirlo (v0.72.0). Solo un errore su un file della persona conta come `FILE_ERROR` (`persons_file_error` in `cli.py`): un programma mancante, un file mancante di OSYR stesso (sotto `/usr`, `/etc`, `/run` o `~/.config/osyr`) o un errore senza file indicato resta `INTERNAL_ERROR`, un difetto di OSYR stesso.

Nulla qui può costare a uno strumento il suo lavoro: un log che non si può scrivere viene saltato (`record` cattura tutto). Il
log viene spostato in `tools.log.old` oltre `LOG_MAX` (256 KiB). Quando root esegue un comando (l'aggiornamento dalla chat, un
timer) non si scrive nulla: la cartella personale di root non è quella della persona, e root non deve scrivere in una cartella che la persona possiede.

:::why
La regola del proprietario è che ogni strumento lascia una traccia, e che gli errori si mostrano e non si inghiottono mai. Senza la
traccia una segnalazione direbbe "non ha funzionato" e nient'altro. Con la traccia chi legge la segnalazione vede quale
comando è fallito, con quale codice, dopo quanti secondi, e in quale funzione se è andato in crash, e non può comunque vedere
una sola cosa che la persona ha digitato.
:::

## I comandi di sistema: `osyr sys` {#sys}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sys.py}} possiede il comando `osyr sys` e costruisce i suoi sottocomandi in `register`; quelli
più pesanti vivono nei file sotto di esso. (Un altro sottocomando, `sys sudo`, appartiene a [[guards]].)

| Comando | File | Cosa fa |
| --- | --- | --- |
| `osyr sys status` | `sys.py` | ciò che richiede l'attenzione della persona: la password di fabbrica e il browser quando è vecchio o non è sicuro |
| `osyr sys selftest` | `sys.py` | prova l'hardware, una riga ciascuno |
| `osyr sys thermal` | `thermal.py` | temperatura della CPU, velocità e throttling |
| `osyr sys power` | `power.py` | il profilo automatico batteria / alimentatore collegato |
| `osyr sys power limit` | `powerlimit.py` | il limite di potenza sostenuta del processore con l'alimentatore collegato |
| `osyr sys diagnose`, `osyr sys fix` | `slow.py` | perché è lento, e i rimedi |
| `osyr sys time` | `clock.py` | data, fuso orario e sincronizzazione dell'orologio |
| `osyr sys keyboard` | `keyswap.py` | le tastiere; scambia i tasti Alt e Windows di una |

### L'autotest {#selftest}

`selftest` in `sys.py` esegue l'elenco `TESTS`: `cpu`, `gpu`, `displays`, `backlight`, `battery`, `thermal`, `wifi`,
`bluetooth`, `sound`, `model` e `voice`. Ogni test è una piccola funzione che restituisce uno stato (`ok`, `warn` o
`fail`) e una riga di dettaglio. Un test che solleva un errore diventa un `fail` con la classe e il messaggio dell'errore, così un test rotto
non ferma mai gli altri. Il comando riesce quando nessun test è fallito; con fallimenti risponde
`SELFTEST_FAILED` e il suo suggerimento dice a chi legge di inviare una segnalazione (`REPORT`).

Il test `model` (`t_model`) chiede al modello locale il suo stato di salute, cosa che carica il modello se è fermo.
Quando è scelto un fornitore di IA esterno non lo fa: allora il modello locale non serve, quindi il test si limita a
guardare (`local_up` in `ai.py`) e risponde `warn` con "not checked", che il modello sia caricato o no. Una volta il
test automatico di una segnalazione ha avviato il modello da 5 GB su un computer che usava un fornitore remoto.

Il test del suono, `t_sound`, è il più interessante. Riproduce un tono a 1000 Hz dall'altoparlante mentre registra
con il microfono, poi cerca quel tono nella registrazione con il metodo di Goertzel (`goertzel`: la quota dell'energia
del segnale a una frequenza). Se la quota è sopra 0,05, funzionano sia l'altoparlante sia il microfono. Se il
microfono ha registrato solo silenzio lo dice, e nomina le cause probabili. Il volume viene alzato solo durante il test
e rimesso com'era. Si sente un breve bip di proposito. Registra apposta dall'ingresso predefinito: controlla che l'uscita predefinita raggiunga l'ingresso predefinito, quindi, a differenza dell'ascolto di OSYR, non passa per la regola unica del microfono in `micpick.py` ([[voice#micpick]]).

### Temperatura e throttling {#thermal}

Il modello locale tiene il processore occupato per minuti, e un computer sottile allora si scalda e abbassa la propria velocità
(*throttling*), così le risposte diventano lente senza una ragione visibile. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/thermal.py}} legge i
numeri da `/sys`: la temperatura (`cpu_temp`, dal sensore della CPU stessa, altrimenti dalla zona del package, altrimenti dalla zona più
calda), quante volte i contatori di Intel dicono che la CPU è stata rallentata dall'avvio (`throttle_count`), e la velocità
media come quota del massimo (`freq_percent`). Da `HOT = 90` gradi avvisa. `osyr sys thermal`, la barra, l'
autotest (`selftest_check`) e la diagnosi del computer lento leggono tutti queste stesse funzioni.

### Il profilo di alimentazione {#power}

A batteria un portatile dovrebbe risparmiare energia; collegato dovrebbe andare a piena velocità. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/power.py}}
lo fa da solo: `apply` sceglie il profilo (`on_ac`) e poi cambia tre cose, solo se il profilo
è davvero cambiato:

- la preferenza energetica della CPU (`set_epp`: `balance_power` a batteria, `balance_performance` collegato), quando il
  driver ne ha una;
- la luminosità dello schermo (`set_brightness`): abbassata a `BATTERY_BRIGHTNESS` se era più alta, e ripristinata quando
  torna il caricabatterie, a meno che la persona non l'abbia cambiata nel frattempo;
- i thread del modello (`set_llama`): meno a batteria. Il server del modello non può cambiare i thread mentre gira, quindi
  `restart_llama_when_idle` lo riavvia solo quando non sta rispondendo, e altrimenti riprova un minuto dopo.

Due cose lo avviano: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power.service}} all'avvio, prima del modello, e una regola udev,
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}}, ogni volta che cambia la fonte di alimentazione. Le impostazioni sono in
{{file:board/osyr/rootfs-overlay/etc/osyr/power.conf}} (`ENABLED`, `BATTERY_BRIGHTNESS`, `BATTERY_LLAMA_THREADS`). L'unità è
confinata: può scrivere solo `/run` e sysfs, e può parlare solo con questa macchina. Per il modello vedi [[model-server]].

**Collegato o no.** `on_ac` lascia fuori prima le fonti con ambito `Device` (la batteria di un mouse o di una tastiera
non è quella del computer). Se non resta nessuna batteria risponde "collegato" (un computer fisso o una macchina
virtuale). Una batteria con stato `Discharging` significa "a batteria", qualunque altra cosa sia collegata. Altrimenti
conta una fonte di tipo `Mains` collegata, e una di tipo `USB` solo quando dice di negoziare la potenza (`[PD` nel suo
`usb_type`) o quando la batteria si sta caricando (`_charger_is_real`): un telefono o un hub su una normale porta USB
appare anch'esso collegato, e non è un caricatore.

`osyr sys power` senza parole è `show`: dice se il computer è collegato, il livello della batteria, e,
per una macchina senza batteria, lo dice chiaramente e dà un suggerimento al modello, perché una volta un piccolo modello ha risposto
"il livello non è mostrato" per un portatile con la batteria tolta.

### Il limite di potenza del processore {#power-limit}

Molti portatili sono venduti con un limite di potenza *sostenuta* (Intel lo chiama PL1: quanti watt il processore può
consumare a lungo) più basso di quello che il processore stesso permette, così una risposta lunga del modello locale
va più lenta di quanto potrebbe. Il firmware rimette quel limite a ogni avvio, quindi un valore cambiato a mano si
perde. `osyr sys power limit` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/powerlimit.py}}) conserva la scelta
dell'amministratore e la applica di nuovo da solo.

- **Che cosa si scrive.** Solo il vincolo a lungo termine (`constraint_0`, chiamato `long_term`) dei domini di package
  del processore in `/sys/class/powercap` (`domains`), in entrambe le interfacce di Intel quando ci sono
  (`intel-rapl:N`, quella msr, e `intel-rapl-mmio:N`). Il limite a breve termine non viene mai toccato, né altro. Un
  computer senza powercap (una macchina virtuale, un processore AMD) risponde `POWER_LIMIT_UNSUPPORTED` e non cambia
  niente.
- **I limiti ammessi** (`bounds`). Il minimo è `FLOOR_W` (5 W; meno è preso per un errore di battitura). Il massimo è
  il doppio del più alto tra il valore del firmware stesso e il massimo che il processore riporta, con un tetto di
  `HARD_MAX_W` (65 W). Il doppio, perché il massimo riportato spesso è solo la potenza nominale, sotto quello che il
  processore può sostenere; ma un errore di battitura come 250 non deve passare. Un valore fuori risponde
  `POWER_LIMIT_OUT_OF_RANGE`.
- **Solo con l'alimentatore.** Con un limite scelto e il caricatore collegato (`on_ac`), si scrivono i watt scelti. A
  batteria, o dopo `osyr sys power limit default`, si riscrivono i valori che c'erano subito prima dell'aumento di
  OSYR. Senza limite scelto, o quando OSYR non ha alzato niente in questo avvio, non si scrive niente: un firmware che
  abbassa il limite da solo a batteria viene lasciato in pace.
- **Il segno** è `/run/osyr/power-limit-state.json`: per dominio, il valore letto prima del primo aumento di questo
  avvio (`before`) e il valore scritto da OSYR (`wrote`). Un valore viene riscritto solo dove il dominio conserva
  esattamente quello che OSYR ha scritto; se il firmware l'ha cambiato nel frattempo, OSYR lì non scrive niente e toglie
  il segno. Un problema (un registro che il kernel rifiuta, un valore modificato a mano fuori dai limiti) viene detto
  una volta per avvio; le sue ripetizioni finiscono in silenzio con successo.

**Chi lo cambia.** Chiunque può guardare: `osyr sys power limit` senza parole (`show`) dà il limite attuale e quello
del firmware, quello scelto, se è collegato o no, l'intervallo permesso, la temperatura del package e il contatore dei
rallentamenti di `thermal.py`. Cambiarlo (`limit`, con watt interi come `25` o `25W`, oppure `default`) spetta a un
amministratore: il comando chiama `osyr-settings-root power-limit` tramite `sudo` (la regola lo permette solo al gruppo
`wheel`; [[security-hardening#settings-root]]), e quell'aiutante, come root, esegue `osyr sys power limit-apply --set`,
che controlla i limiti, scrive `/etc/osyr/power-limit.conf` (una riga, `LIMIT_WATTS=`; `write_conf`) e lo applica
(`apply`). Un'altra persona riceve `ADMIN_ONLY`. Il suggerimento della risposta dice all'assistente di chiedere prima
alla persona, come per ogni modifica.

**Quando viene applicato.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power-limit.service}} esegue
`osyr sys power limit-apply` senza valore, come root: all'avvio (è attivato nel preset ed è anche voluto da
`osyr-power.service`, per un sistema aggiornato solo dal codice), e dopo il risveglio dalla sospensione, perché allora
il firmware può rimettere il suo limite. Può scrivere solo in `/run` e in sysfs, e non ha rete. La regola udev
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}} lo avvia in altri due casi: quando compare un
dominio powercap (i suoi moduli del kernel a volte si caricano dopo l'avvio), e quando cambia la fonte di
alimentazione. Per il secondo, il piccolo script
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-power-limit-event}} confronta il tipo, lo stato di collegamento e lo
stato della fonte con gli ultimi visti (conservati in `/run/osyr/power-limit-seen/`), e avvia l'unità solo quando uno è
cambiato, così gli eventi periodici della batteria non avviano niente.

:::why
La protezione dal calore del processore stesso resta al comando: rallenta comunque quando è troppo caldo, qualunque
cosa dica il limite. OSYR non scrive direttamente nessun registro del processore e non cambia nessuna tensione; scrive
un valore attraverso i file powercap del kernel, solo con l'alimentatore collegato, e rimette esattamente quello che ha
trovato.
:::

### La tastiera: i tasti Alt e Windows {#keyboard}

Alcune tastiere inviano i tasti Alt e Windows (Super) al contrario, e le scorciatoie di OSYR usano Super.
`osyr sys keyboard` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/keyswap.py}}) elenca le tastiere che sway vede
(`sway_inputs`; una tastiera virtuale resta fuori) con un nome corto senza le parole che sembrano numeri di serie
(`short_name`), e dice per ognuna se i tasti sono scambiati. `osyr sys keyboard swap-alt-win on|off [keyboard]` ne
cambia una; il nome si può omettere quando è collegata una sola tastiera.

L'impostazione è per tastiera e per persona: una riga `input "<identifier>" xkb_options altwin:swap_alt_win` nel file
della persona `~/.config/sway/config.d/11-osyr-keyboard-swap.conf`. sway legge quella cartella all'accesso e applica di
nuovo la riga ogni volta che quella tastiera viene collegata, quindi non deve girare nient'altro; il comando invia
anche la stessa riga a sway subito (`swaymsg`). La tastiera mantiene il suo layout e la sua ripetizione. Non serve
root: il file è della persona. L'unico testo che entra nel file è l'identificativo dato da sway, e solo se corrisponde
a `ID_OK` (lettere, cifre e pochi segni): il nome di un dispositivo lo sceglie chi l'ha costruito, e delle virgolette o
un `;` al suo interno scriverebbero altrimenti un comando di sway (`KEYBOARD_ID_REFUSED`).

### Ora e fuso orario {#clock}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py}} mostra la data, la zona e se l'orologio è impostato da Internet
(`show`), elenca le zone per paese o città (`list_zones`) e imposta una zona (`set_zone`). Impostare richiede root, quindi
passa dall'aiutante `osyr-settings-root` con una regola che permette senza password solo quella forma. La verità
della zona è il link `/etc/localtime` (`link_zone`). Dopo una modifica reimposta il timer dei promemoria (`arm` in `remind.py`, [[everyday-tools#timed]]), perché quel timer era stato impostato con l'orologio della zona precedente.

### Impostazioni specifiche per portatili {#hardware-files}

Alcuni piccoli file nell'immagine esistono a causa di portatili reali:

- {{file:board/osyr/rootfs-overlay/etc/modprobe.d/rtl8723be.conf}} spegne il risparmio energetico del chip wifi Realtek RTL8723BE (comune nei
  portatili HP del 2014-2017): svegliare la sua radio bloccava una CPU per minuti e congelava la macchina, e il
  risparmio energetico del collegamento stesso gli faceva perdere il punto di accesso. Il suo commento dice dove è stato misurato.
- {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-resumed}} gira dopo ogni ripresa e scrive il tempo di attività in
  `/run/osyr/resumed`. L'assistente lo legge (`since_resume` in `warmup.py`): subito dopo il risveglio aspetta un po' un
  modello remoto che la rete non riesce ancora a raggiungere, invece di ripiegare subito, e non crede a una velocità
  misurata subito dopo il risveglio.
- {{dir:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/}} contiene un drop-in che fa sì che `sleep.target` tiri dentro l'unità che
  blocca lo schermo prima della sospensione. Il blocco stesso è spiegato in [[login-and-session]].

## "Perché il mio computer è lento?" {#slow}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} è il file più lungo di questo pezzo, ed esiste perché la lamentela più comune
su un vecchio computer è "è lento". `osyr sys diagnose` guarda, in pochi secondi e senza cambiare
nulla, ciò che di solito lo causa, e mette le cause in classifica.

**Guardare.** `gather` raccoglie i fatti, ogni parte per conto suo, così una che fallisce viene annotata (una riga `step_fail` nella
traccia, e un elenco `skipped` nella risposta) e il resto prosegue: i processi e il carico della CPU (`processes`,
`sample`), memoria e swap (`memory`), spazio libero sul disco e attese (`disks`), temperatura e ventole (`thermal`, `fans`),
il profilo di alimentazione, i servizi falliti o che si riavviano di continuo (`services`), gli errori dell'ultima ora nel journal (`journal`),
i thread e la memoria del modello stesso (`model`), e i lavori in secondo piano (`background`). Gli strumenti standard (`ps`,
`systemctl`, `journalctl`, `df`) e `/proc` e `/sys` sono le fonti, così i test possono sostituire un intero computer
con uno finto.

**Giudicare.** `analyse` trasforma i fatti in **cause**, ciascuna con un punteggio, prove in parole semplici e rimedi
proposti. Esempi di id di causa: `runaway-program`, `memory-full`, `disk-full`, `too-hot`, `model-threads`,
`power-saver-on`, `on-battery`, `service-loop`, `browser-tabs`, `background-jobs`, `log-errors`. Le cinque migliori
escono con la più probabile per prima. Ciò che solo una persona può fare (pulire le prese d'aria, aggiungere memoria, cambiare una batteria) è un **consiglio**, mai
un'azione.

**Rimediare.** `osyr sys fix` fa un rimedio alla volta:

| `osyr sys fix ...` | Cosa fa |
| --- | --- |
| `close PID [--force]` | chiude un programma della persona (`f_close`) |
| `stop-service NAME --user` | ferma un servizio della persona stessa |
| `clear-cache` | svuota la cartella della cache della persona |
| `power-saver on\|off` | il profilo di risparmio energetico |
| `model-threads N\|default` | meno thread per il modello locale |
| `pause-background` | mette in pausa il controllo giornaliero degli aggiornamenti (fino a 24 ore) e la sincronizzazione |
| `undo` | annulla l'ultimo rimedio che si può annullare |

Ogni rimedio prima chiede alla persona: risponde `CONFIRM_REQUIRED` con la domanda nella lingua della persona (`ask`),
e la chat la mostra. Il token che lo conferma è creato da `token` e viene passato con `--confirm`, un'opzione nascosta dall'
aiuto che, come dice il suo commento, porta il sì della chat, mai quello del modello. Ciò che è stato fatto viene salvato in `~/.local/state/osyr/fixes.json` così `undo`
può invertirlo (`save_fix`, `f_undo`).

:::why
L'assistente non deve poter danneggiare il computer mentre cerca di aiutare. Perciò alcune cose non vengono **mai** chiuse o
fermate, qualunque cosa si chieda: i thread del kernel, i processi del sistema e di altre persone, il desktop, il
terminale, le shell, il suono, la rete, la chat e ogni programma di OSYR (OSYR Browser non è tra questi: la persona può chiuderlo come qualsiasi browser), e il server del modello (si abbassano invece i suoi thread). Gli elenchi sono `NEVER_CLOSE`, `NEVER_CLOSE_PREFIX` e `NEVER_STOP` in `slow.py`. Il testo letto dai
log e dall'elenco dei processi è segnato come dato, non come istruzione (`NOTE`), perché un programma ostile potrebbe darsi
da solo un nome che è una frase rivolta al modello.
:::

## Il test dell'hardware: `osyr-hwtest` {#hwtest}

L'autotest non può controllare tutto: se un bip è stato sentito, se una chiavetta USB si monta, se la schermata di
blocco funziona. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-hwtest}} è un test guidato per una macchina reale. Fa da solo tutto ciò che può e
chiede alla persona solo ciò che richiede occhi o orecchie. L'elenco è `TESTS`: `boot`, `boot-time`, `services`, `storage`,
`memory`, `selftest` (esegue i test di `sys.py`), `model`, `vision`, `clipboard`, `bluetooth`, `network`, `web`,
`battery`, `usb`, `lock` e `dictation`; si controlla anche un promemoria.

Il test `web` usa OSYR Browser come fa la persona, con `osyr browser open`, `read` e `tabs` dal suo terminale, senza bisogno di un sì dalla chat. Il browser consegna le sue pagine solo a una persona a un terminale, quindi lanciato dalla chat o da un'attività programmata il test fallisce e lo dice (`NEEDS_GRANT`). Apre e legge la pagina web di OSYR (o `OSYR_HWTEST_URL`), controlla che la finestra del browser sia una, sullo spazio di lavoro 2 (`web-window`), e poi, con piccole pagine servite dal computer stesso, che i cookie sopravvivano alla chiusura del browser (`web-cookie`), che una pagina che va su un altro sito, torna indietro e ci va di nuovo mostri ancora ogni pagina (`web-cross-site`), e il video e l'audio. Chiude solo le schede che ha aperto, riconosciute dall'indirizzo, e lascia quelle della persona. Un browser che era già aperto viene chiuso (per la prova dei cookie) solo dopo aver chiesto, e poi riaperto; senza quel sì la prova si salta. Un browser avviato dal test viene chiuso in ordine alla fine.

Ogni test chiama `record` con `ok`, `warn`, `fail` o `skip`. Una domanda la fa `ask`, che restituisce "nessuno
presente" con `--auto` o quando non c'è un terminale, e allora il test viene saltato, mai fatto fallire. Dalla v0.76.0 a una domanda rispondono solo i tasti premuti dopo, e dove
Invio significherebbe sì, i tasti che non si fermano contano come no. Alla fine il
risultato va in `~/.local/state/osyr/hwtest/` come `last.json`, `last.txt` e una copia datata, e il programma offre di
inviarlo tramite `osyr-diag --no-screenshots --quick`.

| Opzione | Significato |
| --- | --- |
| `--auto` | nessuna domanda: i test che richiedono una persona vengono saltati |
| `--no-send` | non offrire di inviare il risultato |
| `--only a,b` | solo questi test (`--list` li mostra) |

Un test mostra come si tratta con le macchine lente. Il test del browser apre ogni pagina tramite `open_page`. L'`open` della persona consegna soltanto l'indirizzo al browser, quindi `read_until` legge la pagina finché non è arrivata, per al massimo `READY_WAIT` (150 secondi); il primo avvio del browser dopo l'accensione può essere lento. Si aspettano solo le risposte di una pagina ancora in arrivo (`COMING`, come `PAGE_NOT_READY` o `BROWSER_NOT_OPEN`); ogni altro rifiuto è definitivo, come un indirizzo che non si è potuto consegnare al browser già in esecuzione (`ADDRESS_NOT_DELIVERED`). Una pagina conta solo quando ci sono le sue parole e il suo indirizzo è quello aperto (`there`: lo stesso host e un percorso che comincia uguale), così la pagina mostrata prima non può passare per lei. Un fallimento di `web-open` registra anche il suggerimento della risposta, l'unico posto in cui alcuni errori dicono il motivo.

I controlli multimediali del browser (`web-video`, `web-audio`) non aspettano un tempo fisso: quello del video legge la pagina di prova ogni 2 secondi finché il video è a 1 secondo (al massimo `MEDIA_WAIT` = 30 secondi), e quello del suono chiede alla persona di fare clic su «Play sound» nella pagina (il browser avvia il suono solo dopo un clic vero), aspetta il clic al massimo `CLICK_WAIT` = 90 secondi e poi il suono al massimo `SOUND_WAIT` = 20 secondi («AUDIO blocked» fallisce subito; senza clic, o con `--auto`, è `skip`), perché una macchina lenta impiega secondi ad avviare il sistema multimediale del browser. Ogni dettaglio del rapporto sta su una sola riga.

## La segnalazione di problema: `osyr-diag` {#diag}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-diag}} è uno script di shell, di proposito: deve funzionare dalla console di testo anche se il
desktop non è partito. Raccoglie in una cartella temporanea privata (`umask 077`) e impacchetta un `.tar.gz`.

**Cosa raccoglie.** Dati del sistema e dell'immagine (`system.txt`, `build-info.txt`, il log degli aggiornamenti), hardware (`cpu.txt`,
`memory.txt`, `pci.txt`, `usb.txt`, `dmi.txt`), chi occupa la memoria (`memory-by-program.txt`, da
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py}}: solo nomi di programma, mai una riga di comando, con numero, RAM e swap), alimentazione e temperatura, grafica, suono (inclusi il codec e i
test dell'eliminazione dell'eco), file e dimensioni della voce, il journal di systemd e le unità fallite, lo stato del server del modello e una
breve misura di velocità, la rete, la versione del browser, se è vecchio e ciò che l'immagine annota della sua compilazione
(`other-browser.txt`, e il registro del lanciatore, solo con codici, [[the-box#other-browser]]), il risultato di `osyr sys selftest` e l'ultimo `osyr-hwtest`. Ogni comando gira
attraverso `run`, che lo limita a `RUN_TIMEOUT` secondi (20 per impostazione predefinita) così nulla può bloccare la raccolta.

**Memoria.** `oom.txt` dice quali programmi sono stati terminati perché la memoria era finita, in questo avvio e in quello precedente, per nome e dimensione, e il posto che occupano ora i programmi della sessione ([[login-and-session#memory]]).

**Cosa non raccoglie mai.** Non prende le chiavi dei fornitori di IA, le password del wifi (`/var/lib/iwd` viene lasciata stare), il testo
dei promemoria (solo quanti sono), né `shell.log` (ogni comando che l'assistente ha eseguito). I log dalla cartella di stato della persona
vengono inviati **per nome**: l'elenco `SENT_LOGS` (contiene `sway.log` e, dalla v0.73.0, `sway.log.tail`, le ultime righe di una sessione lunga che `osyr-logcap` conserva quando `sway.log` è pieno; [[login-and-session#logcap]]), e un secondo elenco, `NEVER_SENT_LOGS`, di log che restano. Tra questi ci sono `browser-host.log` (il ponte di messaggi del browser) e `camera.log` (ogni uso della fotocamera del box, con i nomi dei programmi della persona; nella v0.72.0, anche `microphone.log`, lo stesso per il microfono), e i loro `.old`. Un
nuovo log non viene inviato finché qualcuno non decide che deve esserlo; il test `tests/diag_cases.py` fallisce se l'albero può
scrivere un log che non sta in nessuno dei due elenchi. Le applicazioni Falken ([[falken-apps]]) sono descritte solo da come
funzionano: `osyr-diag-apps` ne avvia ciascuna a parte e riporta conteggi e risposte sì/no, mai una nota, una email o un titolo. Neanche i log del collegamento e dei download del browser vengono copiati: il rapporto riceve quante volte in 14 giorni è avvenuto ogni evento del collegamento con il suo motivo (`apps/browser-link.txt`) e, per i download, righe ricostruite solo da campi controllati, mai un indirizzo né il nome di un file (`apps/browser-downloads.txt`).

**Cosa chiede.** Con un terminale chiede prima cosa è successo; il testo va in `description.txt`, la prima cosa che
vede chi legge. Poi, ognuna facoltativa e spenta per impostazione predefinita: immagini dei desktop, quali delle
ultime tre schermate includere (al massimo 4 MB ciascuna e 12 MB in tutto), e le ultime cinque conversazioni degli
ultimi sette giorni (`SEND_CHATS`, fino a 2 MB). Infine **elenca ogni file con la sua dimensione e chiede "Send this
report?"** (Inviare questa segnalazione?). A ognuna di queste domande risponde solo ciò che si digita dopo di essa: quanto digitato o incollato prima viene scartato. Senza un terminale non carica affatto, a meno che `--yes` non sia stato dato da un programma che la persona ha avviato
sapendo che invia una segnalazione.

**I desktop, uno alla volta.** Il guasto è spesso su un altro desktop da quello in vista. Quando il terminale è una finestra di sway, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagdesks.py}} va a ogni spazio di lavoro che ha finestre, perché la persona veda ciò che verrebbe catturato, chiede sì o no per quello (anche con `--shot-now`), scatta solo con un sì e alla fine torna allo spazio di lavoro e alla finestra che la persona aveva; il terminale del rapporto si sposta nello scratchpad mentre si scatta. Un desktop con una finestra della cassaforte o di un segreto (anche la sua richiesta di chiave), il video di una chiamata o lo schermo bloccato non viene nemmeno mostrato; una password compilata in una pagina non lo impedisce (quella regola vale solo per la cattura dell'assistente): la persona vede il desktop, riceve un promemoria per controllarlo se c'è stata una compilazione, e decide. Senza sway, senza terminale o quando il terminale non è una finestra di sway, chiede una volta per lo schermo in vista, come prima.

| Opzione | Significato |
| --- | --- |
| `--local` | raccogli soltanto; il file resta in `/tmp` |
| `--yes` | carica senza chiedere |
| `--quick` | niente autotest e niente test della velocità del modello (`osyr-hwtest` li ha già fatti) |
| `--message TEXT` | la descrizione, senza chiedere |
| `--chats` / `--no-chats` | includi o no le conversazioni |
| `--screenshots` / `--no-screenshots` / `--shot-now` | schermate senza chiedere |

**Dove va.** {{file:board/osyr/rootfs-overlay/etc/osyr/diag.conf}} dà l'indirizzo (`URL`) e il valore predefinito per le conversazioni
(`SEND_CHATS=ask`); ogni persona può cambiare il secondo in `~/.config/osyr/diag.conf`. Il token di caricamento è un file
separato, `/etc/osyr/diag.token`, leggibile solo da root e dal gruppo `osyr-people`, così qualunque persona può inviare una segnalazione ma
altri programmi no. Il token va a `curl` in un file di intestazioni, mai sulla riga di comando, dove `ps` lo
mostrerebbe. Dopo il caricamento l'esito viene scritto nella traccia (`report ok` o `report fail CURL_n`), e il pacchetto viene
cancellato; resta in `/tmp` solo con `--local`, senza un caricamento configurato, o dopo un caricamento fallito, così la persona
può copiarlo a mano.

## Il ricevitore {#receiver}

L'altro capo è {{file:scripts/diag-server.py}}, un piccolo server Python (solo libreria standard) che gira sul
server proprio del progetto dietro Apache, a `https://ccmai.org/osyr-diag/upload`. Non fa parte dell'immagine. Le sue regole,
dal codice:

- il token `Authorization: Bearer` deve corrispondere (`hmac.compare_digest`), altrimenti `403`;
- un caricamento è al massimo `MAX_UPLOAD` (64 MB); tutte le segnalazioni insieme al massimo `MAX_TOTAL` (2 GB), altrimenti `507`;
- un visitatore può caricare una volta ogni `MIN_INTERVAL` (10 s) e 24 volte al giorno (`limited`; un visitatore IPv6 conta come
  tutta la sua /64, `bucket`);
- il file viene scritto come `.part` e rinominato solo quando è completo (`save_upload`), e prende il nome dalla data, dal nome
  dell'host (ripulito) e da un suffisso casuale;
- le segnalazioni più vecchie di `KEEP_DAYS` (30) vengono cancellate ogni ora (`expire_reports`).

Lo stesso server fa anche l'abbinamento dei fornitori di IA (`osyr ai pair`); non è diagnostica e non viene spiegato
qui, tranne che le sue piccole richieste JSON (`read_json`) devono essere UTF-8 rigoroso e non annidarsi più a fondo di quanto Python possa analizzare; altrimenti sono una richiesta errata. L'unità di servizio {{file:scripts/osyr-diag-receiver.service}} lo esegue con un proprio account, `osyr-diag`, senza
vedere `/home`, solo con la rete di loopback, senza capability, e con un limite di memoria di 256 MB; la sua intestazione elenca i passi
di installazione.

## Cosa è e cosa non è protetto {#limits}

- La **segnalazione è una decisione della persona**: nulla viene inviato senza la risposta a "Send this report?" o `--yes`.
- La traccia e i log scelti vengono ripuliti, ma la pulizia si basa su modelli; il testo libero che una persona ha digitato nelle
  parole proprie di un comando non sarebbe nella traccia, perché si conservano solo le parole del comando, non i suoi argomenti.
- Le conversazioni e le schermate possono mostrare cose private; sono facoltative, spente per impostazione predefinita, e la domanda lo dice.
- Il ricevitore conserva le segnalazioni per 30 giorni e chiunque abbia il token può inviarne una: è un canale di assistenza, non un
  archivio sicuro.

## Dove guardare dopo

- Come è costruito e risponde ogni comando: [[osyr-cli]].
- I controlli del rafforzamento del sistema stesso, `osyr security status`: [[security-hardening]].
- I test di questo pezzo (`tests/diag_cases.py`, `tests/trace_cases.py`, e i casi di `slow`, `power`,
  `thermal`): [[tests-and-bench]].
