---
id: desktop
title: Il desktop: sway, la barra, l'aspetto e l'accessibilità
short: Desktop e aspetto
summary: La sessione grafica dopo l'accesso: sway e la sua configurazione, la barra in alto, temi e colori di accento, notifiche, la cronologia degli appunti, schermi, inattività e accessibilità.
commit: be28ecde
---

## Perché esiste questo pezzo {#why}

Dopo l'accesso ([[login-and-session]]) la persona ha bisogno di uno schermo su cui lavorare: finestre, una barra con l'ora e
la batteria, notifiche, gli appunti, un modo per cambiare la dimensione dello schermo o bloccarlo e, per chi non può
leggere uno schermo o lo vede male, modi per farlo parlare o ingrandirlo. OSYR costruisce tutto questo con piccoli programmi
standard [[glossary#wayland|Wayland]], e li incolla insieme con pochi programmi OSYR. Due regole danno forma alla colla:

- **Solo testo fisso.** Quando un comando cambia l'aspetto, la tastiera o lo zoom, scrive un file di configurazione a partire da tabelle
  dentro il codice. Niente di ciò che la persona (o l'assistente) digita viene copiato in un file che [[glossary#sway|sway]] o [[glossary#foot|foot]] leggono.
- **Vince il file del sistema.** Ogni programma viene avviato con il file di impostazioni del sistema (per esempio `osyr-term`
  avvia foot con `/etc/xdg/foot/foot.ini`), così un file lasciato nella cartella personale non può sostituirlo per intero.

Parole usate qui: **Wayland** è il protocollo tra i programmi e lo schermo; **sway** è un *[[glossary#compositor|compositor]]* Wayland (il
programma che dispone le finestre e disegna lo schermo) ed è il desktop di OSYR; **foot** è il terminale; **mako** mostra le
notifiche; **swayidle** esegue comandi dopo che il computer è rimasto inattivo. La schermata di blocco è in
[[login-and-session]].

## La mappa di questo pezzo {#map}

| Compito | Programma | La parte di OSYR |
| --- | --- | --- |
| finestre, tasti, aree di lavoro | sway | {{file:board/osyr/rootfs-overlay/etc/sway/config}} |
| Alt+Tab | gli eventi di sway | `switcher.py`, `osyr-switcher` |
| le finestre che si riaprono all'accesso | sway, foot | `restore.py`, `osyr ui restore` |
| copia, incolla, annulla, ripristina | foot, wmenu, bash | `foot.ini`, `editkeys.py`, `edit-keys.bash` |
| la barra | la barra di sway | `osyr-status` |
| l'aspetto | sway, foot, mako, swaylock | `theme.py`, `osyr ui theme`, `osyr ui accent` |
| la schermata iniziale della chat | il terminale | `welcome.py`, `osyr ui welcome` |
| notifiche | mako | `notify.py` |
| cronologia degli appunti | wl-clipboard | `clipboard.py` |
| schermi | uscite di sway, wl-mirror | `display.py`, `screenlayout.py`, `outputset.py` |
| inattività, blocco, sospensione | swayidle, swaylock | `idle.py`, `osyr-idle` |
| registrazione dello schermo | wf-recorder | `screen.py` |
| accessibilità | sway, foot, mako | `a11y.py` |

:::map
:::

## sway e la sua configurazione {#sway}

{{file:board/osyr/rootfs-overlay/etc/sway/config}} è il file principale di sway, nella sintassi del gestore di finestre i3. Imposta il tasto Super come
modificatore (`$mod`, Mod4), il terminale (`$term` è `osyr-term`), la tastiera (`xkb_layout es` e la ripetizione dei tasti), il
touchpad e Xwayland (un aiuto che permette di far girare i vecchi programmi solo X11; parte solo quando uno lo chiede). Poi
include l'aspetto, associa i tasti e avvia gli aiuti della sessione:

- **Tasti.** Super+Invio apre un terminale; Super+C l'assistente; Super+D un lanciatore (`osyr-menu`); Super+O chiede un indirizzo o una ricerca e li apre in OSYR Browser (`osyr-web-prompt`; Super+T in una nuova scheda); Super+Maiusc+B apre OSYR Browser ([[the-box#other-browser]]); Super+V la cronologia degli appunti; Super+F1 l'aiuto; Alt+Tab il selettore delle finestre ([[desktop#switcher]]); Stamp (Print Screen), Maiusc+Stamp e Super+Maiusc+S le schermate ([[desktop#screenshots]]); Super+Spazio (tenuto premuto) parla con
  l'assistente; Super+Sinistra e Super+Destra mostrano la scheda precedente o successiva quando la finestra con il focus è quella di OSYR Browser, e spostano il focus
  su qualsiasi altra finestra ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/tabkey.py}}: manda al browser il suo stesso Ctrl+PagSu o
  Ctrl+PagGiù, quindi alla prima e all'ultima scheda fa il giro); Super+Ctrl+L blocca lo schermo; Super+Maiusc+E esce dalla sessione (`osyr-logout`, che chiede prima ed elenca
  le finestre aperte, [[login-and-session#logout]]); i tasti del volume e della luminosità chiamano `osyr audio` e `osyr ui`. I tasti
  marcati `--locked` funzionano anche sullo schermo bloccato: luminosità, volume e muto, rispondere o riagganciare una chiamata,
  fermare la registrazione di uno schermo o di una riunione, e la lettura ad alta voce dello schermo (che, lì, dice solo che lo schermo è
  bloccato).
- **Regole per le finestre.** OSYR Browser non ha alcuna regola: il suo programma di avvio mette la sua finestra nell'area di lavoro 2;
  le finestre delle applicazioni Falken (finestre foot
  chiamate `falken-view`) si aprono senza prendere la tastiera, così la persona può continuare a parlare ([[falken-apps]]); la finestra
  del vault delle password e la finestra delle domande della riunione galleggiano sopra ogni area di lavoro. Super+A esegue
  `osyr-voice ask`, il prompt flottante (app id `osyr-ask`), che galleggia al centro dello schermo e non si apre mai sullo schermo
  bloccato ([[voice-anywhere#prompt]]).
- **Avvio** (righe `exec`): `osyr clipboard watch`, `osyr screen layout watch` (sotto, Schermi), `osyr ui restore watch` ([[desktop#restore]]), `/usr/lib/osyr/osyr-switcher` ([[desktop#switcher]]), `osyr a11y apply` (`exec_always`: a ogni avvio e ricaricamento),
  `osyr-idle`, `mako`, il ripristino dei promemoria e delle routine, il livello del microfono, l'avviso di un aggiornamento non confermato, l'avviso che il browser è vecchio (`osyr update browser notice`),
  e per ultima la finestra della console, `osyr-console`, in un terminale intitolato "OSYR".
- **File extra.** La configurazione finisce includendo `/etc/sway/config.d/*` (quella del sistema: solo
  {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}}) e `~/.config/sway/config.d/*` (quella della persona, e i file che
  i comandi di OSYR vi scrivono: `10-osyr-keyboard.conf`, `30-osyr-theme.conf`, `40-osyr-a11y.conf`,
  `50-osyr-displays.conf`). I file vengono letti in quell'ordine, quindi uno successivo scavalca uno precedente: l'alto contrasto
  (40) vince sempre sull'aspetto (30).

`osyr-session` avvia sway ([[login-and-session]]). I pacchetti vengono da sway, [[glossary#cage|cage]], foot e
wlroots di [[glossary#buildroot|Buildroot]] (vedi `configs/osyr_x86_64_defconfig`) e da quelli piccoli di OSYR in `package/` (sotto).

## Alt+Tab: il selettore delle finestre {#switcher}

*Novità della v0.75.0.* Alt+Tab passa in rassegna tutte le finestre della sessione, su ogni desktop, prima quelle usate
più di recente; Alt+Maiusc+Tab va all'indietro, lasciando Alt si va alla finestra segnata ed Esc ti lascia dove sei. sway
non tiene un elenco delle finestre usate di recente e non sa dire quando Alt viene lasciato dopo che è stato premuto un
altro tasto, quindi un piccolo servizio per sessione fa entrambe le cose: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-switcher}},
che esegue {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/switcher.py}}.

- Segue gli eventi delle finestre di sway e tiene l'ordine in cui le finestre hanno avuto il focus.
- I due tasti sono associazioni `nop` (non avviano alcun programma): sway avvisa il servizio con il suo evento
  `binding`.
- La prima pressione mostra l'elenco come una [[glossary#layer-surface|superficie layer]] che prende la tastiera (un
  client Wayland minimo proprio, disegnato con Pillow con i colori dell'aspetto, al massimo `MAX_ROWS` = 12 righe per
  volta). Quando il compositore dice che Alt è su, la finestra scelta riceve il focus sul suo desktop; una finestra a
  schermo intero che la nasconderebbe esce dallo schermo intero.
- Se l'elenco non si può mostrare, ogni pressione mette subito il focus sulla finestra successiva. Un elenco lasciato
  aperto si chiude dopo `MAX_OPEN_SECONDS` (60) e non cambia nulla.

Le finestre nello scratchpad di sway non sono elencate, e nemmeno le barre; la finestra di OSYR Browser ha l'etichetta «Browser». I tasti non sono `--locked`, e il servizio interroga anche il blocco: su uno
schermo bloccato non si cambia nulla. I cambi e gli errori sono tracciati come `alttab`, mai con il titolo di una
finestra.

## Le tue finestre si riaprono {#restore}

*Novità della v0.75.0.* Dopo un riavvio, o un'uscita e un nuovo accesso, le finestre che erano aperte tornano sui loro
desktop, flottanti o a schermo intero com'erano. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/restore.py}} è sia il
servizio (`osyr ui restore watch`, avviato da sway) sia il comando. È attivo se la persona non lo spegne.

Ripristina tre tipi di finestra: i **terminali** con la shell della persona (ciascuno nella sua cartella) e le finestre
delle **applicazioni Falken** che hanno una vista (Notes, Agenda, Mail, Photos, Documents, Sheets, Slides, Diagrams,
Contacts, Music, Videos; [[falken-apps]]).

**Il terzo tipo: OSYR Browser** (dalla v0.76.0). Di lui si conserva solo che era aperto e, per ciascuna sua finestra, il desktop, l'ordine, se è flottante, a schermo intero e con il focus; né schermo, né titolo, né indirizzo, né profilo. Viene dopo i terminali e le viste: il suo programma di avvio ([[the-box#other-browser]]) è avviato una sola volta, senza indirizzo, in modalità silenziosa, e gli si indica il desktop della prima finestra quando è un numero (`OSYR_OTHER_BROWSER_DESKTOP`). Il browser riapre da sé finestre e schede, come fa in modo predefinito se la persona non lo ha cambiato; quando il programma di avvio è terminato, le finestre nuove vengono spostate sui desktop conservati nell'ordine in cui sono arrivate, finché ce ne sono di entrambi. Non viene avviato se è già in esecuzione. Se il controllo del programma di avvio non trova nessun browser installato, le sue finestre vengono scartate senza avvisi. Prima si completano i terminali e le viste, anche il focus; l'intera fase del browser dura al massimo 40 secondi (`BROWSER_WAIT`). Il browser non è mai una finestra che non si è potuta aprire: nessun avviso e nulla conservato a parte, e una finestra che arriva tardi viene comunque portata sul suo desktop. Questo avvio non mostra alcun avviso (`OSYR_OTHER_BROWSER_RESTORE`).

**Che cosa non torna:** ciò che era scritto o in esecuzione in un terminale, il testo non salvato, le chiamate, le
registrazioni, i programmi del box e gli altri programmi, e una foto o una email scelta con il suo numero in un elenco. La chat si apre da sola.

| Comando | Che cosa fa |
| --- | --- |
| `osyr ui restore [status]` | attivo o spento, e quante finestre sono conservate |
| `osyr ui restore on` | lo attiva (il valore predefinito); le finestre che non si sono potute aprire vengono scartate |
| `osyr ui restore off` | lo spegne e cancella ciò che è conservato |
| `osyr ui restore pause` / `resume` | tiene quello che c'è e non registra modifiche / riprende a registrare |
| `osyr ui restore forget` | cancella ciò che è conservato; la modifica successiva viene di nuovo registrata |
| `osyr ui restore now` | apre ciò che è conservato e non è già aperto |

Questi comandi sono della persona: il parser dell'assistente non li ha (`PERSON_COMMANDS` in `ui.py`).

**Che cosa si conserva**, in `~/.local/state/osyr/session.json` (modalità 0600, con accanto la copia precedente): per ogni
finestra il tipo, il desktop, lo schermo, l'ordine, se è flottante, a schermo intero e con il focus, e la cartella del
terminale o ciò che la vista aveva avuto l'ordine di mostrare (che può includere parole di ricerca e nomi di note,
eventi, contatti e documenti). Mai il titolo di una finestra, un indirizzo web o una riga di comando. `osyr backup` lascia
fuori questi file ([[everyday-tools#backup]]).

**Quando si salva:** 2 secondi dopo l'ultimo evento di finestra di sway (`DEBOUNCE`) e ogni 30 secondi (`EVERY`). Un
numero di finestre minore di prima si salva solo dopo 10 secondi di quiete (`SHRINK`), e nulla dopo che si è vista
un'uscita dalla sessione o uno spegnimento: le finestre che si chiudono mentre il computer si spegne non sono una scelta
della persona.

**Il ripristino** si esegue una volta, all'avvio del desktop:

1. Aspetta che gli schermi siano rimessi a posto ([[desktop#screens]]; il servizio della disposizione lascia un segno),
   che lo schermo sia sbloccato e, mentre una nuova versione del sistema è in prova, che quella versione sia confermata
   ([[updates#trial]]). Una versione che non è stata confermata non apre nulla e non registra nulla.
2. Apre le finestre una alla volta, senza dare loro la tastiera, e sposta ciascuna sul suo desktop. Un terminale la cui
   cartella non c'è più, o non è della persona, si apre nella cartella personale.
3. La finestra che aveva il focus lo riprende solo se nel frattempo la persona non ha toccato nulla.
4. Una finestra che non si è potuta aprire è conservata in un file a parte e ritentata al prossimo accesso o con `now`.

:::why
Il file è trattato come non attendibile: qualunque cosa dica, si avviano sempre e solo tre cose, ciascuna con un elenco di argomenti fisso e senza shell: il programma di avvio di OSYR Browser, il terminale di OSYR e una vista Falken per una delle richieste di lettura elencate. E
se il desktop cade durante un ripristino o entro 30 secondi dopo (`GUARD`), non viene ripetuto da sé a ogni accesso: un
avviso propone `osyr ui restore now`, e nulla viene registrato finché la persona non decide.
:::

## Copia, incolla, annulla e ripristina {#editkeys}

*Novità della v0.75.0.* Gli stessi tasti funzionano in ogni finestra, terminali compresi: Ctrl+C copia, Ctrl+V incolla,
Ctrl+Z annulla e Ctrl+Y ripristina ciò che digiti. In un terminale Ctrl+C ferma anche i programmi, quindi copia solo
quando c'è del testo selezionato (e toglie la selezione); senza nulla selezionato va al programma. Ctrl+Maiusc+C e
Ctrl+Maiusc+V non fanno più nulla. Un semplice trascinamento del mouse seleziona il testo anche in un programma che si
prende il mouse (vim, htop); i clic e la rotellina vanno comunque al programma, Alt+trascinamento è del programma e
Ctrl+trascinamento seleziona un rettangolo.

| Dove | Come si fa |
| --- | --- |
| terminali | `foot.ini` e due patch di foot ({{dir:board/osyr/patches/foot}}): `0003` aggiunge l'azione «copia solo con una selezione» (un tasto tenuto premuto la esegue una volta), `0004` l'opzione `drag-selects` |
| le richieste in cima allo schermo (Super+D, Super+O, Ctrl+L) | una patch di `wmenu` ({{file:board/osyr/patches/wmenu/0002-same-editing-keys.patch}}): Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+Z, Ctrl+Y; Esc chiude. Un campo password non viene mai copiato |
| il prompt della shell | {{file:board/osyr/rootfs-overlay/usr/share/osyr/edit-keys.bash}} |
| la chat e il prompt flottante | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/editkeys.py}} |

- **La shell.** Il terminale trasforma Ctrl+Z in «sospendi» prima che la shell possa leggerlo, quindi `edit-keys.bash`
  lo disattiva mentre il prompt è in attesa e lo riattiva prima che si esegua un comando: Ctrl+Z sospende ancora un
  programma in esecuzione. L'annulla e il ripristina richiedono i tasti soliti (emacs) della shell. Ogni
  [[glossary#bash|bash]] interattiva legge il file: {{file:board/osyr/rootfs-overlay/etc/bash.bashrc}} (che bash legge
  solo grazie a {{file:board/osyr/patches/bash/0001-system-bashrc.patch}}),
  {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-keys.sh}} per le shell di accesso, il `.bashrc` che OSYR dà a ogni
  persona, e la shell del box, a cui viene passato il testo ([[the-box]]).
- **Il testo incollato aspetta Invio.** Con l'[[glossary#bracketed-paste|incolla delimitato]] un'interruzione di riga
  dentro un testo incollato non esegue nulla. {{file:board/osyr/rootfs-overlay/etc/inputrc}} lo attiva per ogni programma
  che legge righe con [[glossary#readline|readline]], e `/etc/osyr/inputrc` per la chat. Nella chat, `chatline.py`
  gestisce la digitazione e l'incollare mentre l'assistente lavora ([[assistant#waiting]]).
- **Domande.** `fresh()` in `editkeys.py` scarta ciò che è stato digitato o incollato prima di una domanda, così
  rispondono solo i tasti premuti dopo. Aspetta 350 ms di silenzio (`QUIET`), più del ritardo di ripetizione della
  tastiera (`repeat_delay 300` in `/etc/sway/config`): un tasto premuto subito prima della domanda e ancora tenuto non
  invia nulla fino alla prima ripetizione, e un Invio tenuto così avrebbe risposto sì a una domanda `[Y/n]`. Un ritardo
  più lungo impostato a mano, o quello di un altro computer che scrive via SSH, resta fuori da questa protezione. Dalla
  v0.76.0 la stessa regola vale per il primo avvio, il test dell'hardware, la console che si ottiene uscendo
  dall'assistente, le richieste di password e la finestra della chiamata (come chiedono i comandi `osyr` è in
  [[osyr-cli]]).
Un testo incollato che sta ancora arrivando viene scartato fino al suo segno di fine, finché passano 3 s senza alcun byte, o 6 s dal suo inizio.

## Schermate {#screenshots}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-screenshot}} scatta l'immagine con `grim`, la salva in
`~/Pictures/Screenshots` (si conservano le 50 più recenti) e traccia il risultato.

| Come | Che cosa ottieni |
| --- | --- |
| Stamp (Print Screen) | tutto lo schermo, salvato e copiato negli appunti |
| Maiusc+Stamp, Super+Maiusc+S, `osyr ui screenshot --area` | un rettangolo scelto con il mouse (`slurp`), salvato e copiato; Esc annulla |
| `osyr ui screenshot` | tutto lo schermo, salvato |

Si sceglie un solo rettangolo alla volta, la scelta termina da sé dopo 120 secondi, e uno sotto i 5 pixel non prende
nulla. Il comando `osyr ui screenshot` (non i tasti, che sono della persona) si rifiuta mentre sullo schermo potrebbe
esserci una password o una chiamata mostra il video; con `--area` controlla di nuovo dopo che il rettangolo è stato
scelto. La cronologia degli appunti non conserva le immagini ([[desktop#clipboard]]).

## La barra: osyr-status {#bar}

sway fa girare una barra di stato. In `/etc/osyr/theme/sway.conf` lo `status_command` della barra è
{{file:board/osyr/rootfs-overlay/usr/bin/osyr-status}}, un unico processo Python di lunga durata che stampa una riga ogni 5 secondi (o subito
quando riceve il segnale SIGUSR1, che i comandi vocali e dei tasti inviano). Negli aspetti scuro e chiaro parla il protocollo
JSON di swaybar, con colori e blocchi; nell'aspetto classico stampa lo stato semplice su una riga di prima.
Mostra, quando serve: la fotocamera e il microfono in uso, `● ASK` finché c'è il vero prompt flottante (solo per la
finestra avviata dalla chat, `ask.live_window`), l'assistente (pronto, in avvio o spento per il modello locale; il fornitore e il suo modello per uno remoto), quanto è pieno il contesto
della chat, rete, volume, batteria, temperatura, memoria libera e l'ora. La rete usa
`osyr.net`, le stesse funzioni di `osyr net status` (`net.connection()`: `ip` e gli oggetti di iwd via D-Bus, 15 s ciascuno; un nuovo motivo per cui non può dirlo va una volta nel registro della barra). Le parole sono nella lingua del sistema (`theme.bar_words`). Un assistente remoto viene nominato da {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#remote_label}} («VPS QWEN4 35B»: il fornitore e un nome breve del modello, `short_model()`), che usa anche la schermata iniziale della chat, così entrambe lo chiamano allo stesso modo.

## L'aspetto: temi e accento {#look}

Esistono quattro aspetti: `dark` (il predefinito), `light`, `contrast` (alto contrasto) e `classic` (il vecchio fosforo verde,
barra in basso). Ci sono otto colori di accento (`blue`, `green`, `teal`, `orange`, `pink`, `purple`, `amber`,
`phosphor`). La scelta della persona sta in `~/.config/osyr/theme.conf` (`THEME=`, `ACCENT=`), scritto da
`osyr ui theme` e `osyr ui accent` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#theme_cmd}} e
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#accent_cmd}}); anche l'installatore lo scrive, a partire da quello della chiavetta, per la prima persona del disco ([[install-and-first-start#carry]]). `contrast` non è memorizzato in `theme.conf`: è l'interruttore di accessibilità
(`osyr a11y contrast`) sopra uno degli altri aspetti, e `theme.effective()` li combina.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py}} contiene le tabelle: `PALETTES` (i colori di scuro e chiaro), `ACCENTS` (un colore per lo scuro e uno
per il chiaro), `ANSI` (i 16 colori dei terminali), i caratteri (`UI_FONT` Inter, `TERM_FONT` JetBrains Mono, `MONO_FONT`
DejaVu Sans Mono) e i valori classici. Da queste una sola funzione, `sway_text`, produce il testo della sezione di aspetto di
sway; il testo dell'aspetto predefinito è il file {{file:board/osyr/rootfs-overlay/etc/osyr/theme/sway.conf}}, tra marcatori "generated", e
un test verifica che il file sia uguale a ciò che la funzione scrive. Quando l'aspetto cambia, `apply_session`:

1. scrive `~/.config/sway/config.d/30-osyr-theme.conf` (`write_sway`, tramite `atomic_write`: un file temporaneo poi una
   rinomina, così non esiste mai un file scritto a metà; `changing()` prende un blocco così due modifiche simultanee restano entrambe);
2. riscrive il file di accessibilità, il cui carattere della barra segue l'aspetto;
3. ricarica sway (barra compresa) quando un file è cambiato, e aggiorna gli spazi e i bordi delle finestre già aperte;
4. a meno che l'alto contrasto sia attivo, ricolora i terminali aperti con le sequenze di escape standard dei colori (OSC 4, 10, 11, 12) scritte nei loro
   terminali (`recolour_terminals`);
5. dice a [[glossary#mako|mako]] quale modalità usare (`makoctl mode`, `mako_mode`).

I nuovi terminali ricevono i loro colori da `osyr-term`, che dà a foot la palette come opzioni `-o`. La schermata di blocco legge
lo stesso file ([[login-and-session]]). Dopo ogni cambiamento `login.sync_later` copia l'aspetto nello specchio della
schermata di accesso ([[login-and-session#login-py]]). Fuori da una sessione grafica il cambiamento viene salvato e il comando dice "(from
the next login)" (dal prossimo accesso).

### Caratteri {#fonts}

Inter (interfaccia) e JetBrains Mono (terminali) sono singoli file di carattere variabile scaricati da pacchetti Buildroot
({{file:package/inter-font/inter-font.mk}}, {{file:package/jetbrains-mono-font/jetbrains-mono-font.mk}}); Noto Color
Emoji viene da {{file:package/noto-emoji/noto-emoji.mk}}. {{file:board/osyr/rootfs-overlay/etc/fonts/local.conf}} dice a fontconfig che il
nome "Inter" significa "Inter Variable", e che DejaVu Sans Mono e poi il carattere emoji a colori sono i ripieghi per i
caratteri che un carattere non ha. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fontcache.py#refresh}} esegue `fc-cache` una volta dopo ogni nuova immagine (all'accesso, da
`osyr-skel-sync`), perché i caratteri nuovi di un'immagine aggiornata erano rimasti invisibili dietro una cache vecchia.

## La schermata iniziale della chat {#welcome}

Quello che la chat mostra quando si apre si sceglie come l'aspetto: `osyr ui welcome summary|greeting|brand`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#welcome_cmd}}), salvato per ogni persona in
`~/.config/osyr/welcome.conf` (`WELCOME=`) e letto in modo rigoroso: qualsiasi altra cosa è `summary`, quella predefinita. `summary` saluta
la persona secondo l'ora e mostra sempre tre schede, anche su un computer nuovo e vuoto: OGGI (i prossimi impegni dell'agenda, oppure «Niente oggi né domani» e una richiesta di esempio), POSTA (le nuove mail della copia locale, oppure «Niente di nuovo» e quando è stata controllata l'ultima volta, oppure «Ancora da controllare»; senza account, «Ancora nessun account di posta» e `/mail account`) e QUESTO COMPUTER (l'assistente che risponde, la rete, la batteria se c'è, la versione o un aggiornamento in attesa); `greeting` mostra quattro richieste di esempio; `brand` mostra OSYR a lettere grandi e
solo le affermazioni vere su questo computer (una cartella personale cifrata, nessun account online necessario). La chat la disegna con
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#screen}}.
- **Affermazioni sulla privacy solo quando sono davvero vere.** «Le tue conversazioni restano su questo computer» e «Modello locale» compaiono solo quando `strictly_local()` della chat lo dice: il modello locale è l'assistente scelto, nessun secondo fornitore è configurato e la chat non è sul modello locale solo perché quello esterno non ha risposto. Altrimenti la riga a piè di pagina nomina solo chi risponde.

- **Solo dati locali, in mezzo secondo.** `Gather` legge ogni scheda in un thread proprio appena la chat parte,
  da file che sono già sul computer (il file dell'agenda tramite il lettore dell'applicazione Agenda, la cartella della posta e
  l'indice di Posta, `power.battery()`, la risposta salvata del controllo degli aggiornamenti) e, in un thread suo, `net.connection()`: due programmi locali (`ip`, e busctl che interroga iwd) con 1 s ciascuno (`NET_TIMEOUT`), mai una richiesta verso l'esterno; ciò che non può dire non dà nessuna riga, mai «Offline». Ciò che non è pronto 0,5 s dopo viene lasciato fuori; una
  scheda che fallisce viene lasciata fuori e finisce nel registro della chat (`welcome_card`), così come il motivo per cui una parte non si è potuta dire (`partial`).
- **Un solo nome per l'assistente.** La scheda e il piè di pagina lo nominano con {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#assistant_label}}: un fornitore remoto come lo nomina la barra. La barra non nomina il modello locale; la scheda lo nomina con il nome breve del file indicato da `llama.conf` (letto, mai chiesto al server) e il piè di pagina dice «Assistente su questo computer».
- **Una sola regola per il pallino dell'assistente.** La barra e il piede sotto il prompt disegnano lo stesso pallino, calcolato da {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#dot_tone}}: verde quando {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#local_only}} dice che non c'è nulla predisposto per mandare una conversazione fuori (il modello locale è l'assistente scelto e non c'è un secondo fornitore); ambra con un fornitore esterno, con un secondo fornitore esterno (la barra dice «Assistente pronto (+ server)», il piede «Assistente su questo computer + server») e, nella barra, mentre il modello locale si avvia; rosso quando l'assistente non risponde. Il piede non fa chiamate di rete, quindi con un fornitore esterno è ambra (solo la barra diventa rossa quando smette di rispondere) ed è rosso quando la chat è tornata al modello locale. Con alto contrasto il pallino è sempre giallo e lo dicono le parole. `strictly_local()` è `local_only()` più «non su un ripiego».
- **Ridisegnata al ridimensionamento.** La schermata iniziale viene ridisegnata quando la finestra cambia dimensione al primo prompt vuoto (`REDRAW` in `osyr-chat`), e le schede vengono lette di nuovo, così un account di posta salvato nel frattempo compare. Se all'avvio è stato scritto altro sullo schermo (un avviso, le notizie), non si ridisegna, perché andrebbe perso. La finestra dell'account di posta che la chat apre (`held_command`) dice «Premi Invio per chiudere questa finestra» e si chiude con Invio, nella lingua del sistema.
- **Calma, e mai vuota.** Al massimo tre righe sotto ogni etichetta (`LINES`). Una riga di scheda è una `Line`: se non entra nel suo riquadro, dice lo stesso in meno colonne (`short`: «Oggi libero», «Batt 64 %»); un suggerimento attenuato occupa le righe libere (`fit()`). Mai tagliati: la batteria (un nome wifi lungo cede, `fit_one()`), `/update` e `/mail account`; sotto le 70 colonne `one_line()` taglia prima le altre parti e poi lascia fuori la batteria piuttosto che un avviso di aggiornamento. «Te lo leggo?» viene offerto solo quando una scheda ha qualcosa da leggere (impegni, nuova posta).
- **Testo, non immagini.** I riquadri sono linee Unicode misurate in celle del terminale (`width()`: un accento occupa una cella, il cinese, il giapponese o il coreano
  due), così i bordi restano dritti con qualsiasi nome. Sotto le 70 colonne le schede diventano righe semplici. `Style` prende i
  colori dall'aspetto: l'accento in scuro e chiaro, solo grassetto e i colori del terminale in alto contrasto e
  classico, niente senza un terminale a colori.
- **Sette lingue** in `TEXTS`. L'aspetto classico scrive ancora prima il suo vecchio striscione e una battuta di film.

## Terminale, lanciatore e piccoli programmi {#small}

| Programma | Che cosa fa |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/bin/osyr-term}} | avvia foot con `/etc/xdg/foot/foot.ini` e il contrasto e la dimensione del carattere della persona (`a11y.foot_command`); se qualcosa fallisce apre comunque foot semplice. I suoi programmi sono normali quando la memoria finisce (100, [[login-and-session#memory]]), tranne nel terminale della chat stessa |
| {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} | le impostazioni di foot: carattere, margini, scrollback di 5000 righe, la palette scura; OSC 52 (un programma che legge o riempie gli appunti) spento e gli avvisi propri del terminale che non mostrano nulla, e i tasti di copia, incolla e trascinamento di [[desktop#editkeys]], perché anche un programma del box gira in foot ([[the-box#terminal]]); `pipe-visible` associato a un tasto che nessuna tastiera ha (per la lettura ad alta voce) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-term-open-link}} | ciò che foot esegue quando la persona sceglie un link in modalità URL (`[url] launch` di `foot.ini`). Passano solo `http://` e `https://` (foot consegna un link `file:` come un semplice percorso, che il browser cercherebbe sul web); un indirizzo con uno spazio, una barra rovesciata, un carattere che non si vede, un carattere non ASCII o di più di 2000 caratteri viene rifiutato. Prima di aprire qualsiasi cosa, una richiesta (`osyr-menu`) nomina il sito ("not secure" per un semplice `http`) e ha l'indirizzo intero come unica voce: Invio lo apre con `osyr browser open --target=INDIRIZZO --new-tab` (in OSYR Browser), Esc esce, e il testo digitato non apre nulla. Ogni rifiuto è un avviso del desktop, perché foot non manda da nessuna parte l'output del programma |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu}} | `wmenu` (o `wmenu-run` con `--run`) con i colori e il carattere dell'aspetto da `theme.menu_args`; se fallisce, i colori classici. Ciò che avvia prende il posto di un programma normale quando la memoria finisce (100) |
| {{file:board/osyr/rootfs-overlay/etc/osyr/inputrc}} | i tasti dell'editor di riga dell'assistente (con annulla e incolla delimitato), letto al posto di `~/.inputrc` così un file nella cartella personale non può cambiare ciò che scrive un tasto |
| `usr/share/X11/locale/` | la tabella Compose di libX11 (licenza MIT), senza la quale i tasti morti (gli accenti) non funzionano con la tastiera spagnola |

**Link in un terminale senza il mouse** (v0.74.0). Un programma che stampa un link lungo spezzato su più righe (un link di accesso) non lascia al mouse modo di selezionarlo, e al testo di un terminale non ci si può affidare, perché lo sceglie un programma. Perciò `foot.ini` assegna Ctrl+Maiusc+Y (`show-urls-copy`) alla modalità URL di foot, che mette un'etichetta di lettera su ogni link dello schermo; digitare un'etichetta copia quel link negli appunti. Ctrl+Maiusc+O è il tasto proprio di foot per le stesse etichette e apre il link tramite `osyr-term-open-link`. Entrambe sono pressioni della persona stessa e la copia la fa foot, quindi resta valida la decisione su OSC 52: un programma continua a non poter né leggere né riempire gli appunti. Due delle patch di foot ({{dir:board/osyr/patches/foot}}) rendono oneste le etichette: `0001` fa portare a ogni etichetta l'indirizzo a cui il link va davvero (il testo che un programma stampa per un link può dire un indirizzo e puntare a un altro) e `0002` sposta a sinistra un'etichetta che il bordo destro della finestra taglierebbe. [[build-and-image#externalmk]] le applica. Le etichette possono ancora coprirsi a vicenda, ed è per questo che l'apritore chiede prima con una richiesta che non si può coprire. Il ragionamento sulla sicurezza è in `docs/SECURITY.md`, «The terminal».

## Notifiche {#notify}

**mako** mostra le notifiche; le sue impostazioni sono {{file:board/osyr/rootfs-overlay/etc/xdg/mako/config}}: l'aspetto scuro per impostazione predefinita, e gli altri
aspetti come *modalità* (`theme-light`, `theme-classic`, e `a11y-contrast`, che viene dopo di esse così vince). Gli avvisi critici
restano finché non vengono chiusi. Gli avvisi della fotocamera e della registrazione vanno sullo strato overlay, sopra le finestre a
tutto schermo. Un'altra modalità, `call-share`, nasconde ogni altro avviso mentre una chiamata privata condivide tutto lo schermo.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/notify.py}} li invia senza libnotify: `send()` chiama `org.freedesktop.Notifications.Notify` tramite
`busctl`; un'etichetta `replace` permette a un nuovo avviso di prendere il posto del vecchio. Per più persone su un solo computer aggiunge
`send_to_user` e la **coda degli amministratori**: `send_to_admin` mostra un avviso di aggiornamento o di salute alla persona sullo
schermo se è un amministratore; altrimenti `queue()` lo conserva come un piccolo file in `/var/lib/osyr/notices`
(al massimo 50). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-notices}} (`osyr-notices show`, avviato da `osyr-session`) li mostra e li rimuove
quando un amministratore accede; per chiunque altro non fa nulla.

## Cronologia degli appunti {#clipboard}

`osyr clipboard watch` (avviato da sway) esegue `wl-paste --watch osyr clipboard record`. Ogni copia di testo passa da
`record` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clipboard.py#record}}, che conserva le 30 più recenti (`MAX_ENTRIES`) in
`$XDG_RUNTIME_DIR/osyr/clipboard-history.json`, modalità 0600, perse all'uscita dalla sessione a meno che `osyr clipboard history keep on`
(allora `~/.local/share/osyr/clipboard-history.json`).
Non conserva mai una copia che somigli a una password: una che la sorgente marca (tipi con "password", "sensitive" o
"secret" nel nome), una fatta mentre la finestra di un gestore di password ha il focus (`MANAGERS`), o una singola parola con la forma
di una chiave (`looks_secret`; può saltare una parola innocente, che è l'errore meno costoso). I testi oltre 100.000
caratteri e le immagini non vengono conservati. Super+V esegue {{file:board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick}}: elenca la cronologia nel
lanciatore e rimette la scelta negli appunti; poi premi Ctrl+V. (In questo elenco Ctrl+C sceglie la voce, come Invio: la riga è accorciata, la voce è intera.) L'assistente non riceve mai la cronologia se non
attraverso lo strumento degli appunti della chat con brevi anteprime, e i comandi `osyr clipboard` gli sono rifiutati.

## Schermi {#screens}

`osyr ui display` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/display.py}}) elenca, accende e spegne, imposta la risoluzione o la scala, estende o rispecchia
i display. Legge le uscite di sway (`swaymsg -t get_outputs`) e applica ogni cambiamento subito (controllato: vedi «Il sì di sway non è creduto» più sotto); lo ricorda anche per
modello di monitor (marca, modello e numero di serie) in `~/.config/sway/config.d/50-osyr-displays.conf`, così un monitor collegato
di nuovo torna com'era. Un'impostazione che non ha avuto effetto non viene scritta lì. Una modalità che lo schermo non offre viene rifiutata
prima di interpellare sway (`UI_BAD_MODE`): sway risponderebbe sì e ripiegherebbe sulla modalità preferita dallo schermo. sway non sa rispecchiare, perciò `mirror` esegue **wl-mirror**, una finestra a tutto schermo sul display
di destinazione che copia la sorgente. `osyr ui brightness` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py}}) chiede a [[glossary#logind|logind]] di impostare la retroilluminazione (mai sotto il
5 %: uno schermo nero senza un modo facile di tornare indietro). `osyr ui keyboard` scrive il file della tastiera e lo comunica a sway subito; la
console di testo mantiene di proposito la disposizione scelta al primo avvio, perché una passphrase digitata con una disposizione non si può
digitare con un'altra. `osyr ui clock` sceglie un orologio a 12 o 24 ore per la barra e la schermata di blocco.

### Il sì di sway non è creduto {#verified}

*Novità della v0.72.0.* Sul portatile del 2014 del proprietario (un chip grafico AMD con il driver
`radeon`, che non ha l'atomic modesetting), sway ha risposto `success: true` a `output HDMI-A-1 position 1366 0`, il suo stesso registro diceva
che il cambiamento era fallito, e `get_outputs` mostrava ancora il vecchio posto. La disposizione ricordata veniva rimessa senza effetto e poi
l'osservatore salvava la sistemazione sbagliata. Da allora ogni impostazione delle uscite che il codice di OSYR stesso invia passa per una sola funzione,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/outputset.py#change}}: la disposizione ricordata rimessa a posto, ogni scrittore di
`osyr ui display`, `osyr screen on|off` e lo zoom di accessibilità. I suoi passi:

1. Invia i comandi; un comando che sway rifiuta con un errore viene lasciato stare e segnalato.
2. Guarda di nuovo `get_outputs` (fino a `PATIENCE` = 1,5 secondi, perché sway esegue un comando un attimo dopo aver
   risposto) e confronta ciò che era stato chiesto (acceso o spento, modalità, scala, trasformazione, posizione) con ciò che c'è (`matches`). Una
   modalità viene confrontata con quella che sway sceglie dall'elenco dello schermo stesso: la frequenza di aggiornamento più vicina di quella dimensione.
3. Ciò che non ha avuto effetto viene inviato **un'altra volta, dentro una sequenza di alimentazione** che ha funzionato quando fatta a mano: l'alimentazione di ogni
   altro schermo acceso spenta, `POWER_OFF_WAIT` (1 s), i comandi, `CHANGE_WAIT` (2 s), la loro alimentazione riaccesa (sempre, in un
   `finally`, e mai a uno schermo che un `disable` della sequenza ha appena spento). L'alimentazione viene poi riletta: uno
   schermo ancora buio riceve un altro `power on`, e se resta buio il registro dice `POWER_STILL_OFF`. Lo schermo lasciato acceso
   è il primo esterno tra quelli che non hanno avuto effetto. Senza altri schermi accesi, si cicla invece l'alimentazione dello schermo stesso; il codice dice che questa variante non è provata sull'hardware.
4. Guarda ancora e risponde con una parola: `DIRECT` (ha avuto effetto subito), `RECOVERED` (ha avuto effetto nella sequenza), `FAILED`
   o `BUSY`. Non fa mai cicli e non esegue mai più di una sequenza per chiamata.

Le risposte che una persona o l'assistente ricevono: `osyr ui display` dice `SCREEN_NOT_CHANGED` («gli schermi non sono cambiati,
non è stato salvato nulla», con la via d'uscita: scollegare il cavo del monitor e ricollegarlo, oppure riavviare con il monitor collegato);
`osyr screen on` dice `SCREEN_NOT_ON` e `osyr screen off` dice `SCREEN_NOT_OFF`; anche lo zoom dice `SCREEN_NOT_CHANGED`
(sotto). Un cambiamento che ha avuto bisogno solo del secondo tentativo viene soltanto registrato (`RECOVERED`).

Due processi non devono eseguire la sequenza insieme, e l'osservatore (sotto) non deve salvare lo stato a metà. Perciò ogni
cambiamento tiene un solo `flock` su `screen-change.lock` nella cartella di esecuzione propria della sessione (`$XDG_RUNTIME_DIR/osyr`); gli usi
dentro un solo processo contano come uno. Un cambiamento che non riesce a ottenerlo entro `LOCK_WAIT` (15 s) non invia nulla e risponde `BUSY`: i
comandi dicono `SCREENS_BUSY` («Un altro cambiamento degli schermi è in corso; non è stato cambiato nulla»). Due piccoli file nella stessa
cartella portano fatti tra i processi: `screen-failed.json` (l'id del processo e una scadenza `FAILED_KEEP` = 30 s più avanti sull'orologio
monotono della macchina) dice che un cambiamento è fallito, e `screen-dark.json` elenca gli schermi che una sequenza ha spento,
finché la loro alimentazione non è tornata. Se una sequenza viene interrotta (SIGTERM diventa un'eccezione durante la sequenza, così il `finally`
viene eseguito; SIGKILL no), l'elenco resta, e `recover_dark()` riaccende quegli schermi al successivo avvio dell'osservatore e
ogni volta che nessuno schermo è acceso (`DARK_RECOVERED`). Gli schermi bui senza un tale elenco sono lo spegnimento del programma di inattività
(`output * power off`, [[desktop#idle]]) e vengono lasciati stare. I file vengono letti come non fidati: devono essere file regolari
dello stesso utente, piccoli e non collegamenti.

**La disposizione degli schermi.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screenlayout.py}} (`osyr screen layout`)
ricorda, per ogni *insieme* di schermi collegati, ciò che ha fatto la persona: ogni schermo acceso o spento, la sua modalità, scala,
rotazione e posizione, e quali desktop (aree di lavoro di sway) stanno su quale schermo. Uno schermo è riconosciuto dalla marca, dal modello
e dal numero di serie di `swaymsg -t get_outputs` (dal nome del connettore, come `eDP-1`, quando sono vuoti o
"Unknown"); un insieme è l'elenco ordinato di questi, perciò un portatile da solo e lo stesso portatile su una scrivania con il suo monitor sono due
disposizioni. Il servizio è `osyr screen layout watch`, avviato dalla configurazione di sway. Rimette a posto la disposizione ricordata
all'avvio del desktop e ogni volta che uno schermo viene collegato o rimosso, e segue gli eventi `output`
e `workspace` di sway (`swaymsg -t subscribe`), così vede ogni modo di cambiare uno schermo: `osyr ui display`, un
comando `swaymsg`, o un desktop spostato a mano. Una raffica di eventi è un solo salvataggio, fatto `DEBOUNCE` (1,5) secondi dopo
l'ultimo (un cambiamento degli schermi fatto da OSYR stesso tiene il lock sopra, e l'osservatore non salva mentre un altro processo lo tiene:
`WAIT_OWN_CHANGE`, e guarda di nuovo dopo la prossima quiete). Anche `osyr ui display` chiede subito un salvataggio (`note_change`), così un cambiamento si conserva anche quando l'osservatore non è
in esecuzione. Il ciclo che vede un collegamento o uno scollegamento applica la disposizione ricordata del nuovo insieme e non salva mai prima,
perché la sistemazione dei desktop fatta da sway non è una scelta della persona; un `swaymsg reload`, che OSYR stesso fa per
il tema e lo zoom, viene trattato allo stesso modo.

Anche la disposizione ricordata viene rimessa a posto tramite `outputset.change`. Se quel cambiamento è FALLITO (il suo o il `screen-failed.json` di un altro
processo), ciò che sway mostra allora non è la scelta della persona: finché gli schermi restano esattamente così, l'osservatore
non salva nulla e registra `KEPT_AFTER_FAILED`, e il primo cambiamento che la persona fa dopo viene salvato come al solito. Se un altro
processo teneva il lock e non è stato inviato nulla, la disposizione viene rimessa di nuovo dopo la prossima quiete (`BUSY`).

Due regole la rendono sicura. Una disposizione ricordata che spegnerebbe tutti gli schermi collegati non viene mai applicata (quella parte
viene ignorata), e dopo ogni applicazione, se nessuno schermo è acceso *e illuminato* (acceso con la sua alimentazione accesa), gli schermi che OSYR stesso ha oscurato
riavranno l'alimentazione e, se non basta, si accende quello interno (`eDP`, `LVDS` o `DSI`) o altrimenti il primo che è spento
(`NONE_ON_FIXED`; `NONE_LIT` quando ci sono schermi accesi, nessuno è illuminato e OSYR non può fare nulla).
E il file non è fidato: lo stato è `~/.config/osyr/screen-layouts.json` (0600, scritto intero e spostato
a posto; al massimo `MAX_SETS` = 16 insiemi, quello usato da più tempo viene scartato), ogni campo viene controllato alla lettura,
i comandi di sway sono costruiti come elenchi di argomenti e mai attraverso una shell, e un file che non è nostro o non si può
leggere viene messo da parte come `screen-layouts.json.bad`. Quando compare uno schermo che sway mostra collegato ma inattivo (visto su un
portatile del 2014 il cui driver grafico rifiutava di accendere un monitor collegato a sessione aperta), l'osservatore prova
una volta, per quella comparsa, la sequenza di alimentazione di `screencmd.bring_on` (sotto, ora `outputset.change`), a meno che la disposizione ricordata dica che lo
schermo è spento (`Watcher.hotplug`). `osyr screen layout [show]` dice che cosa è ricordato per gli schermi
collegati ora e `osyr screen layout forget` lo dimentica; la riga del registro ha conteggi e la marca e il modello degli schermi, mai
un numero di serie o il nome di un'area di lavoro. I controlli stanno in `tests/screenlayout_cases.py` (uno sway finto) e nella
sezione `[screen-layout]` di `tests/vm-checks.sh` (il vero sway dell'immagine, con il suo unico schermo virtuale).

**Schermi per nome.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py}} è `osyr screen list|on|off|move`:
la persona (o l'assistente, a voce) nomina uno schermo con parole semplici, "laptop" (quello interno), "monitor",
"monitor 2", o il nome stesso di sway (`HDMI-A-1`). `list` dà di ogni schermo il nome breve, se è acceso o spento, la dimensione e i desktop; `off`
non spegne mai l'ultimo schermo acceso; `move DESKTOP WHICH` sposta un desktop (o `all`) su quello schermo. Sono azioni
reversibili, quindi l'assistente le esegue senza domanda. Cambiano sway solo durante l'esecuzione (nulla viene scritto nel
file di `osyr ui display`), e l'osservatore le salva come scelta della persona. `on` controlla che lo schermo si sia davvero
acceso; {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py#bring_on}} ora lo chiede a `outputset.change`
(la sequenza di sopra: alimentazione degli altri schermi spenta, un secondo, enable, due secondi, la loro alimentazione riaccesa, sempre in un
`finally`). Se anche questo fallisce, la risposta è `SCREEN_NOT_ON`, mai "fatto"; `off` viene controllato allo stesso modo
(`SCREEN_NOT_OFF`); e quando un altro cambiamento tiene il lock entrambi dicono `SCREENS_BUSY`. `off` rifiuta anche quando lo schermo è l'ultimo *illuminato*, non solo l'ultimo acceso (`SCREEN_LAST_ON`). Il registro ha solo nomi di connettori e conteggi
(`screen output`: `ON_RETRY`, `ON_RECOVERED`, `ON_FAILED`, e con un prefisso per chi chiama: `LAYOUT_`, `DISPLAY_`, `ZOOM_`, `HOTPLUG_`, `FALLBACK_`;
`POWER_STILL_OFF`, `DARK_RECOVERED`, `SCREENS_BUSY`).

## Inattività, blocco e sospensione {#idle}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py}} contiene le impostazioni, e {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} fa il lavoro:

| Comando | Impostazione (in `~/.config/osyr/idle.conf`) | Predefinito |
| --- | --- | --- |
| `osyr ui lock [minutes\|off]` | `LOCK_MINUTES` (1-240) | 20 |
| `osyr ui screen-off [minutes\|off]` | `SCREEN_OFF_MINUTES` (1-240) | 5 minuti dopo il blocco |
| `osyr ui suspend [minutes\|off] [--battery\|--plugged]` | `SUSPEND_BATTERY_MINUTES`, `SUSPEND_PLUGGED_MINUTES` (5-480) | 30 ciascuno |
| `osyr ui suspend now` | nessuna: sospende subito | n/d |
| `osyr ui lid [suspend\|lock\|nothing] [--plugged]` | quella di logind, in `/etc/systemd/logind.conf.d/50-osyr-lid.conf`, scritta da un aiuto con i permessi di root; a batteria il coperchio sospende sempre, solo `--plugged` può bloccare o non fare nulla | sospendi |

L'helper di root dietro l'impostazione del coperchio viene chiamato tramite {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#run_helper}}: `sudo -n` senza password, una riga JSON di ritorno, e una risposta di errore (`ADMIN_FAILED`) se non può girare o non risponde entro `timeout` secondi (60 per impostazione predefinita; altri comandi che usano lo stesso helper, come `osyr bt reset`, ne passano uno più lungo: 150 contro i 120 dell'helper stesso).

Il file contiene solo numeri semplici. `osyr-idle` lo legge con `sed` (non lo esegue mai), ne costruisce una riga di comando di **swayidle**
e la `exec`ute; quando un tempo cambia, `idle.relaunch` avvia di nuovo swayidle. Spegnere il blocco
richiede la password dell'amministratore. swayidle è compilato da {{file:package/swayidle/swayidle.mk}}.
Prima di sospendere automaticamente, `osyr-idle suspend` chiede a `osyr ui idle-busy`, che rifiuta mentre una chiamata, la registrazione di uno schermo o di una
riunione, una registrazione vocale, un aggiornamento in scrittura o un inibitore di sospensione di un programma sono attivi
(`idle.busy`). Una macchina virtuale non si sospende mai da sola. Come avviene poi il blocco è spiegato in
[[login-and-session#lock]].

`osyr ui suspend now` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#suspend_now}}) mette subito il computer in sospensione. Esegue `sudo -n /usr/bin/systemctl suspend`, l'unico comando che `/etc/sudoers.d/zz-osyr-power` lascia eseguire senza password a ogni persona (i membri di `osyr-people`); l'immagine non ha polkit, quindi `systemctl suspend` da solo risponde "Access denied". La schermata viene bloccata da `osyr-sleep-lock.service`, che parte prima di ogni sospensione ([[login-and-session#lock]]). Il comando ritorna quando il computer si risveglia. Con `--battery` o `--plugged` risponde `USAGE`; se la sospensione fallisce, risponde `SUSPEND_FAILED`.

## Registrazione dello schermo {#recording}

`osyr screen record start|stop|status` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screen.py}}) registra con **wf-recorder**
({{file:package/wf-recorder/wf-recorder.mk}}); `--area` usa **slurp** ({{file:package/slurp/slurp.mk}}) per scegliere una
regione. Le regole, dal modulo stesso: una fascia rossa deve essere sullo schermo per tutto il tempo (una seconda barra di sway,
`osyr-rec`, definita in {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}} e tenuta a posto da
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-recbar}}); se non può essere mostrata, non si registra nulla; e se smette di essere mostrata, la
registrazione si ferma dopo pochi secondi. Il limite è 30 minuti per impostazione predefinita e 240 al massimo, e si ferma quando restano meno di 1 GiB
liberi. Il video è un `.webm` in `~/Videos` (VP8 e Opus: niente H.264, per ragioni di licenza); la frequenza dei fotogrammi dipende
dal processore. Con più di uno schermo acceso si registra quello con il focus (il primo se nessuno ce l'ha).
Il registratore è un programma a sé, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-screenrec}}, che sopravvive al comando.
`osyr-recbar`, risvegliato dopo che swaybar l'aveva fermato mentre la fascia era nascosta, lascia passare un giro prima di
giudicare, per non nascondere la fascia di una registrazione che sta iniziando. La stessa fascia compare anche durante le riunioni registrate e le chiamate private con fotocamera o condivisione dello schermo.

## Accessibilità {#a11y}

`osyr a11y` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py}}) ha `read`, `stop`, `zoom`, `contrast`, `font`, `apply` e `status`. Le impostazioni sono in
`~/.config/osyr/a11y.json` (`zoom`, `contrast`, `font`).

- **Zoom** (da 1,0 a 3,0) moltiplica la scala propria di ogni schermo; la scala di base viene ricordata per sessione. Le scale passano
  per `outputset.change` come ogni impostazione degli schermi ([[desktop#verified]]); se uno schermo non ha accettato la sua scala il
  comando risponde `SCREEN_NOT_CHANGED` («lo zoom è salvato, ma gli schermi non sono cambiati; arriverà con il prossimo
  accesso»), e `SCREENS_BUSY` quando era in corso un altro cambiamento degli schermi.
- **Contrasto** scrive `~/.config/sway/config.d/40-osyr-a11y.conf` (testo fisso e numeri), ricarica sway, segnala ai
  terminali aperti di cambiare palette e imposta la modalità `a11y-contrast` di mako.
- **Carattere** (da 8 a 32, a passi di 2) cambia i terminali e la barra.
- **Leggere** pronuncia la finestra con il focus o, con `--selection`, il testo selezionato. La fonte dipende dalla finestra
  (`kind`): un terminale consegna il suo testo visibile tramite il tasto `pipe-visible` di foot, che `a11y` preme con `wtype`; un
  file nonce assicura che la risposta tardiva di una lettura precedente non venga presa
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-a11y-take}}); qualunque altra finestra, compresa quella di OSYR Browser,
  viene trascritta in background dal modello locale con la vista. Vengono pronunciati al massimo 8.000 caratteri. Prima di scattare un'immagine del genere vale la regola di ogni immagine
  dello schermo: finché può esserci una password (la finestra del vault, una password mostrata, una pagina del browser che il
  vault ha compilato) o una chiamata mostra un video, `read` rifiuta (`A11Y_HIDDEN`), perché una pagina può disegnare la
  password che le è stata data.

:::why
Ciò che viene letto ad alta voce va dallo schermo alla voce e non arriva mai al modello: il comando risponde solo con dei conteggi, e
la sua traccia contiene gli stessi conteggi. Sullo schermo bloccato `read` dice solo che è bloccato
(`lockscreen.is_locked`, `lockscreen.spoken`), mai che cosa c'è dietro.
:::

## I pacchetti di aiuto Wayland {#packages}

Piccoli programmi compilati da `package/` con Buildroot (come si compila un pacchetto: [[build-and-image]]): {{file:package/mako/mako.mk}}
(notifiche), {{file:package/swayidle/swayidle.mk}} (inattività), {{file:package/grim/grim.mk}} (schermate),
{{file:package/slurp/slurp.mk}} (scegliere una regione), {{file:package/wtype/wtype.mk}} (scrivere e premere tasti attraverso una
tastiera virtuale; lo usano il lettore e `osyr app type`), {{file:package/wl-clipboard/wl-clipboard.mk}} (`wl-copy`,
`wl-paste`), {{file:package/wl-mirror/wl-mirror.mk}} (rispecchiare un display), {{file:package/wf-recorder/wf-recorder.mk}}
(registrare), e i tre pacchetti di caratteri sopra.

## Vedere l'aspetto in anteprima {#preview}

{{file:scripts/look-preview.sh}} (con {{dir:scripts/look-preview/}}) costruisce immagini PNG di ogni aspetto a partire dai veri
file di configurazione, in un container Docker con sway che gira senza schermo. Richiede Docker e non fa parte dell'immagine né dei
test; le immagini servono per la documentazione.

## Che cosa questo non fa {#limits}

- L'aspetto cambia solo valori fissi, elencati; non esistono colori o caratteri personalizzati.
- Zoom e contrasto si applicano alla sessione in corso; fuori da una sessione hanno effetto al prossimo accesso.
- Gli appunti conservano solo testo, e possono scartare una singola parola innocente che somigli a una chiave.
- Le finestre che si riaprono sono solo i terminali e le viste dell'assistente, senza ciò che contenevano.
- La lettura ad alta voce funziona per i terminali e, lentamente, per altre finestre (anche quella del browser) tramite il modello con la vista; non legge
  ciò che sta dietro un blocco.
