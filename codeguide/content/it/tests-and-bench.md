---
id: tests-and-bench
title: Test, l'ambiente QEMU e il benchmark
short: Test e benchmark
summary: Come si controlla OSYR: le suite di test native, i test dell'immagine in QEMU, il benchmark dell'assistente con famiglie di compiti e verificatori, e i dati creati per l'addestramento.
commit: 420e701b
---

## Perché esiste questo pezzo {#why}

OSYR è un intero sistema operativo più un assistente che cambia il sistema su richiesta. Un errore in uno dei due può chiudere fuori
una persona, far perdere file o lasciare che l'assistente faccia danni. Tre domande diverse richiedono tre tipi diversi di controllo:

1. **Il codice fa ciò per cui è stato scritto?** Test veloci che non richiedono né un modello, né root, né una macchina virtuale.
2. **L'immagine finita funziona come sistema operativo?** L'immagine avviata in [[glossary#qemu|QEMU]] (un programma che finge di essere
   un computer), con servizi veri, un disco vero e un accesso vero.
3. **L'assistente fa la cosa giusta quando una persona lo chiede?** Un benchmark di richieste di ogni giorno, giudicato da ciò che
   è davvero cambiato sulla macchina, non da ciò che l'assistente ha detto.

Un quarto lavoro, l'**addestramento** di un modello migliore, usa le conversazioni del benchmark; ha il suo piano
(`docs/TRAINING-PLAN.md`) e questo capitolo mostra solo dove finisce il benchmark e comincia l'addestramento.

:::why
Nulla qui si fida della parola di un programma sul proprio successo. Un test passa perché lo stato di una cartella, di un account o di
un servizio è quello atteso dopo. Il verificatore del benchmark non legge mai il testo del terminale; legge i file e le
impostazioni prima e dopo, e la conversazione salvata. È ciò che rende confrontabile un numero tra due modelli, o
tra due versioni di OSYR.
:::

## Le suite di test native {#native}

La cartella {{dir:tests/}} contiene un file per argomento, chiamato `NAME_cases.py` (circa 170: `people`,
`homekey`, `slowpc`, `trace`, `update`...). Ognuno è un semplice programma Python con la propria piccola funzione `check`.
Stampa i casi che falliscono ed esce con 1 se qualcuno è fallito, così si può eseguire da solo:

```sh
python3 -B tests/people_cases.py
python3 tests/cases.py people homekey      # a few suites, a few at a time
python3 tests/cases.py                     # all of them
python3 tests/cases.py --list
```

{{file:tests/cases.py}} è l'esecutore di tutti. Avvia ogni suite come processo a sé (`one`), quattro alla
volta (`--jobs`), dà a ciascuna 1.800 secondi (`--timeout`) e stampa una riga per suite, più la fine dell'output di
quelle fallite o scadute. La sua intestazione dice perché esiste: l'esecuzione dei test dell'immagine elencava solo alcune
suite, e una che nessuno si ricordava di eseguire è fallita per un giorno senza che si vedesse (dalla v0.64.0 la fase nativa di quell'esecuzione le esegue anche tutte). **Prima di unire nel ramo principale, questa
esecuzione completa deve passare.**

Altri due file appartengono al lato del modello nei test. `tests/toolcmds_cases.py` confronta i comandi nel testo dello strumento `osyr` con quelli del parser ([[assistant]]). `bench/dead-kinds.json` elenca i tipi del benchmark i cui errori erano colpa nostra (per esempio un comando che mancava in quel testo), quindi i loro punteggi non dicono nulla su un modello finché non vengono misurati di nuovo; `bench/exam6_split.py` scrive la divisione dell'esame 6.

Il browser ha le sue suite. La maggior parte non esegue nessun browser vero: un Firefox finto (un piccolo programma in C
messo dove starebbe OSYR Browser) avvia il vero host nativo, la suite esegue il vero collegamento nel proprio processo e
fa la parte dell'estensione, e {{file:tests/doubles/osyr_fox.py}} esegue i comandi `osyr` contro di esso.

- `tests/browser_cases.py`: le capacità come comandi `osyr` e strumenti della chat, la regola della chat sugli indirizzi
  che la persona non ha scritto, una pressione in un turno che ha letto una pagina, e i pezzi dell'immagine (il lettore, i
  rifiuti di `policy.c`, i tasti di sway), con il negozio inventato di `tests/doubles/browser_fake.py`
  ([[falken-apps#browser-asks]]). Un lettore muto e un sway che non mostra mai la finestra controllano che una chiamata
  risponda entro il limite dell'host ([[falken-apps#call-time]]).
- `tests/grant_cases.py`: il sì della persona per una pagina ([[falken-apps#grants]]): il collegamento rifiuta ciò che non
  è permesso, la chat chiede, nulla si tiene sul disco.
- `tests/otherbrowser_cases.py`: il lanciatore (`osyr/other_browser.py`), se il browser è vecchio, le policy e ciò che
  dicono la documentazione e i testi per la persona.
- `tests/otherbrowser_b_cases.py`: l'`engine.sock` del collegamento e chi può connettersi, l'host nativo e le regole
  dell'estensione (eseguite se si trova un motore JavaScript), compreso che `policy.js` decide come `policy.c`.
  `tests/otherbrowser_engine_cases.py`: gli strumenti del browser attraverso il collegamento. Il motore è quello
  indicato in `OSYR_JSC`, oppure la shell della compilazione stessa, `osyr-qjs` ([[build-and-image#defconfig]]).
  Controlla anche che l'host nativo rimetta i processi del browser al loro posto per quando finisce la memoria.
- `tests/osyr_browser_pkg_cases.py`: il pacchetto, il passo dopo la build, il file delle policy e
  `check-osyr-browser.py` ([[build-and-image#browser]]), con cartelle inventate e un sostituto di `readelf`.
- `tests/browser_sealed_cases.py`: togliere il browser precedente non ha cambiato, in ciò che il modello legge, nulla
  oltre a quanto voluto. Esegue lo stesso elenco fisso sull'albero di un commit più vecchio e su questo e pretende gli
  stessi byte, salvo un elenco scritto.
- `tests/certbridge_cases.py`: OSYR Browser firma con il certificato della persona attraverso la cassaforte.
  `tests/clientcert_cases.py`: la lettura di un `.p12`, ciò che la cassaforte conserva e risponde, i comandi e nessuna
  perdita nei registri.
- `tests/hwtest_cases.py`: il test web di `osyr-hwtest`. `tests/oldfirefox_cases.py`: quando si può togliere la vecchia
  copia scaricata del Firefox di Mozilla. `tests/tabkey_cases.py`: Super+Sinistra e Super+Destra tra le schede del
  browser.
- `tests/appnames_cases.py` (i nomi che le persone danno al browser), `tests/app_list_cases.py`,
  `tests/browser_linkwait_cases.py` (l'attesa del collegamento), `tests/browser_engine_cmd_cases.py` (il vecchio
  `osyr browser engine` è un comando sconosciuto) e `tests/consent_slash_cases.py` (un comando della chat scritto davanti
  a una domanda).

Con `OSYR_TEST_BROWSER` che punta a un OSYR Browser scompattato, `tests/browserback_cases.py` (indietro e avanti senza
nulla dove andare) e i casi da un capo all'altro di `certbridge_cases.py` girano anche sul vero browser, senza schermo.

Alcuni pezzi più recenti hanno suite proprie, ciascuna con un sistema finto: `tests/screenlayout_cases.py` fa la parte di uno sway finto per la disposizione ricordata degli schermi ([[desktop#screens]]) e, nella v0.72.0, per il cambiamento controllato di `osyr/outputset.py` ([[desktop#verified]]): uno sway che risponde sì e non cambia nulla mentre due schermi sono accesi, e uno che non cambia mai nulla (`tests/screen_cmd_cases.py`, `tests/display_cases.py` e `tests/a11y_cases.py` controllano che cosa risponde ogni comando), `tests/memorder_cases.py` controlla l'ordine della memoria e `tests/llamawake_cases.py` il risveglio e lo scaricamento del modello locale ([[model-server]]).

La build settimanale ha `tests/weekly_cases.py` (v0.72.0): la logica di decisione di `scripts/weekly-review.py`, `scripts/weekly-build.py` e `scripts/weekly-guard.py` ([[build-and-image#weekly]]) su dati finti, mai una vera build. `tests/box_cases.py` ha acquisito i casi del permesso del microfono del box (`mic-*`: rifiutato all'assistente e senza terminale, un programma per il suo file, container e server audio propri, mai quelli del box), e `tests/vm-checks.sh` i suoi controlli `box-microphone-*` per l'immagine avviata ([[the-box#terminal]]).

Quattro fusioni successive alla v0.71.0 (arrivano nella v0.72.0) hanno portato suite e modifiche proprie. `tests/micpick_cases.py` (il microfono con cui OSYR ascolta, `osyr/micpick.py`; [[voice#micpick]]) raggruppa i casi come dice la sua intestazione: `rule-*` (un microfono scelto; altrimenti quello di una cuffia collegata; altrimenti quello predefinito; uno scelto che manca viene detto, mai sostituito), `parse-*` (`pw-dump`, `pw-cli ls Node`, il profilo di una cuffia), `pin-*` (ogni registratore è fissato al suo microfono), `cmd-*` (`osyr audio mic list|use` e `audio status`) e `talk-*` (modalità conversazione: un microfono perso ferma l'ascolto e lo dice sullo schermo e a voce; una cuffia che arriva dopo viene proposta una volta e mai presa da sola). I doppioni sono cresciuti con essa: quelli di `pw-dump`, `pw-cli` e del volume in {{file:tests/doubles/hw.py}} conoscono la sorgente stabile di una cuffia (`bluez_input.ADDRESS`) e un nodo dal suo numero, e `tests/ptt_cases.py`, `tests/meeting_cases.py`, `tests/bt_cases.py` (il suggerimento `SOUND_GOES` di `osyr bt connect`), `tests/miclevel_cases.py` e `tests/voice_cases.py` seguono la regola unica. `tests/warmup_cases.py` copre il prompt salvato del modello locale ([[model-server]]): l'uid dell'account nel nome del file salvato, il nuovo tipo «head» (il prompt prima del primo strumento di applicazione, salvato a parte e ripristinato quando cambia l'elenco degli strumenti), la potatura della guardia ai 3 più recenti per tipo e account (`prune`), e che la patch di llama.cpp `0001-server-checkpoints-cleared-with-prompt.patch` è agganciata in `external.mk` e cancella i punti di controllo di uno slot insieme al suo prompt (`llama_patch`; è provata anche sul sorgente compilato quando esiste un albero di compilazione); `tests/laptopfix_cases.py` verifica che un aggiornamento porti la «head» più recente con il prefisso più recente, e (dalla v0.73.0) anche la «head» da sola (`update-head-alone`: la lettura anticipata salva prima la «head», e un computer lento può non avere ancora il prefisso intero), e che il limite della lettura anticipata è di 900 secondi (`WARM_LIMIT`, 300 fino alla v0.72.0). Per i dischi, `tests/disk_cases.py` riproduce un volume che Windows ha lasciato sporco (il montaggio finto rifiuta il montaggio in lettura e scrittura) e un disco che non si è potuto aprire, gli errori di file nella CLI (`FILE_ERROR`) e l'esportazione del deposito che rifiuta un posto non scrivibile prima di chiedere una password (`tests/passwords_cases.py`); {{file:tests/doubles/disks.py}} scrive le note che `osyr-automount` avrebbe lasciato per quelle partizioni, e `tests/vm-checks.sh` verifica solo che l'immagine abbia i driver `ntfs3`, `exfat` e `vfat` (`disk-driver-*`), perché non può creare un volume NTFS. Per la compilazione con la cassaforte nel browser, `tests/otherbrowser_engine_cases.py` copre la compilazione con il tasto della cassaforte della persona mentre il browser è in primo piano.

Altri quattro elementi della stessa versione (v0.72.0) hanno anch'essi delle suite. `tests/app_desktop_cases.py` copre `osyr app move|where` e `osyr app run --desktop` ([[falken-apps]]) contro un sway finto costruito nel file: il desktop su cui una finestra si trova davvero viene riletto dall'albero di sway, e un sway che risponde sì e non sposta nulla dà `APP_MOVE_FAILED`, mai «fatto». Un titolo di finestra vi contiene un segreto che non deve mai arrivare in un risultato o nel log. Il doppione di swaymsg in {{file:tests/doubles/hw.py}} ha imparato lo stesso: altre finestre della sessione (`desktop.windows`, come quelle del browser), su quale schermo sta ogni desktop (`desktop.outputs`, `desktop.shown`), `desktop.stuck` (successo e nessun spostamento: il driver grafico del portatile del 2014 lo faceva con gli schermi) e un comando `bench-window` usato dal browser sostitutivo del benchmark. `tests/vm-checks.sh` ha controlli `app-move-*` e `app-where*` che guardano l'albero reale di sway nell'immagine avviata. `tests/pairfix_cases.py` copre `osyr ai add` e `ai pair` contro un server sostituto che risponde come quelli che hanno fallito (una chiave in `X-API-Key`, un indirizzo che ha bisogno di `/v1`, un 403 di una CDN): l'indirizzo controllato prima di qualunque richiesta (`AI_BAD_URL`), il consiglio secondo il tipo di fallimento, il motivo conservato in `tools.log`, e `AI_UNKNOWN_PROVIDER` che elenca ciò che esiste. Le correzioni della revisione hanno aggiunto casi a `tests/disk_cases.py` (modo e proprietario delle note, una partizione fittizia accanto a una aperta esclusa), `tests/passwords_cases.py` (esportazione su un file system senza hard link, file temporanei rimasti, `LINK_NOT_OURS`, l'avviso una sola volta), `tests/diag_cases.py` (`FILE_ERROR` solo per i file della persona: un programma mancante o un file di OSYR stesso resta `INTERNAL_ERROR`; [[osyr-cli]]) e `tests/otherbrowser_*cases.py`. `tests/solvable_cases.py` e `tests/pilot5_cases.py` controllano la prova e i dati di addestramento nella forma «fixed» (sotto).

La v0.73.0 porta suite per i suoi pezzi nuovi, ciascuna con un sistema finto e senza root. `tests/powerlimit_cases.py` recita una cartella che fa da `/sys` (`OSYR_SYSFS`), un `/run` finto e un `power-limit.conf` finto per `osyr sys power limit` (`osyr/powerlimit.py`); ciò che richiede il kernel vero resta a `tests/vm-checks.sh` (`power-limit-unit-harmless`, `power-limit-unsupported-in-vm`: la VM non ha `powercap`, quindi l'unità deve finire bene e dirlo). `tests/btrecover_cases.py` esegue `osyr-bt-recover` e il gancio di sospensione `osyr-bt-sleep` contro un `/sys` inventato, con un `run` che annota i comandi e riporta l'adattatore al passo scelto da ogni caso (un ricaricamento di `btusb`, o il ciclo di alimentazione della porta); `tests/vm-checks.sh` verifica solo che il gancio e il recupero girino senza danni dove non c'è Bluetooth (`bt-sleep-hook-pre`, `bt-recover-post`, `bt-recover-reset`, `bt-reset-cmd`). `tests/logcap_cases.py` copre il `sway.log` limitato (`osyr/logcap.py`), `tests/keyswap_cases.py` lo scambio di Alt e Windows (`osyr sys keyboard`: l'elenco, i rifiuti, e che la chat lasci girare l'elenco da solo e chieda per il cambio), `tests/gpurestart_cases.py` l'attesa del modello locale dopo un riavvio (una risposta vuota o un 502/503 del modello locale aspetta una volta per turno; `models.gpu off` non carica mai un modello fermo) e `tests/localwake_cases.py` che un elenco, uno stato o la diagnostica non carichino mai il modello locale quando è scelto un fornitore esterno. Anche le suite esistenti sono cresciute: `tests/agent_cases.py` fissa i nuovi rifiuti della chat (`APP_NOT_OPENED`, la risposta a una chiamata ripetuta), `tests/warmup_cases.py` la lettura anticipata che parte dalla «head», `tests/passwords_cases.py` la porta del riempimento del forziere, e `tests/vm-checks.sh` ha nuovi controlli della cartella di stato di WirePlumber (`audio-wireplumber-*`) e del timer unico dell'agenda e della sua unità di percorso (`agenda-timer-armed`, `agenda-watch-path`). Il doppio di llama in `tests/laptopfix_cases.py` ora risponde come llama-server: i token che uno slot contiene (`n_saved`, `n_restored`) e un 400 per un file che non c'è.

La v0.74.0 aggiunge casi a due suite già esistenti. `tests/box_cases.py` ha ricevuto i casi `terminal-*` dei link in un terminale ([[desktop#small]]): il tasto e l'impostazione `[url]` di `foot.ini`, le due patch di foot (cosa cambiano e che si applicano pulite quando c'è un sorgente di foot a portata di mano) e `osyr-term-open-link` eseguito con una richiesta e un `osyr` finti (nomina il sito vero, apre solo dopo Invio, non apre nulla con Esc né con testo digitato, e rifiuta ogni indirizzo che non sia http(s), con spazi o con caratteri che non si vedono). `tests/theme_cases.py` ora confronta solo le righe proprie della tavolozza chiara (i nuovi commenti non ne fanno parte) e conta le due nuove impostazioni di foot tra le aggiunte volute dell'aspetto classico.

La v0.75.0 porta quattro suite e ne amplia altre. `tests/switcher_cases.py` controlla Alt+Tab (l'ordine delle finestre, il ciclo, l'elenco sullo schermo) contro eventi di sway inventati e un compositore finto su un socket. `tests/restore_cases.py` interpreta uno sway finto e un `/proc` finto per le finestre che si riaprono all'accesso: ciò che viene registrato, i file di stato ostili e i comandi. `tests/screenshot_cases.py` esegue il programma delle schermate con sostituti di `grim`, `slurp` e `wl-copy`. `tests/editkeys_cases.py` usa terminali veri (un pty) per copia, incolla, annulla e ripristina al prompt della shell, nella chat e nel prompt flottante, e controlla che ciò che è stato digitato o incollato prima di una domanda sì o no non vi risponda mai. I suoi casi con un tasto tenuto premuto usano un orologio proprio del test, così una macchina occupata non può cambiarne l'esito, e uno verifica che l'attesa di silenzio di ogni lettore sia più lunga del ritardo di ripetizione della tastiera. Ciò che provano è spiegato in [[desktop#switcher]], [[desktop#restore]], [[desktop#screenshots]] e [[desktop#editkeys]]; non possono mostrare come un vero desktop reagisce ai tasti. Dalla v0.76.0 `tests/restore_cases.py` copre anche il browser: l'unico avvio fisso, le voci ostili, una copia che è in esecuzione o non c'è più.

Due suite sono cresciute con la fine di una sessione. `tests/homekey_cases.py` percorre ogni classe e stato di sessione logind e dice quali tengono aperta una cartella personale, e controlla il tempo tra SIGTERM e SIGKILL, il limite per un'intera passata, un logind che non risponde e un accesso che comincia durante l'attesa ([[people-and-homes#sweep]]). `tests/otherbrowser_cases.py` compila un minuscolo browser finto e lo chiude con il vero `quit_in_order` e un `swaymsg` finto ([[the-box#other-browser-quit]]): finestre che si chiudono lentamente, una che non si chiude mai, uno sway che si blocca, il salvataggio rimesso al suo posto, un processo che sembra soltanto il browser lasciato stare; legge anche l'ordine delle unità di spegnimento dai loro file. `tests/login_cases.py` controlla che la disconnessione chiuda il browser prima di sway.

La guardia della shell ha le proprie suite: `tests/shellguard_cases.py` (il lettore e la rete di sicurezza, con gli elenchi di account e di involucri controllati interi contro i file dell'immagine) e `tests/security_cases.py`, che apre un pty proprio per verificare che la recinzione del kernel rifiuti davvero ogni via verso il terminale della chat e che i residui di una riga da amministratore vengano terminati.

La versione v0.76.0 allarga le suite invece di aggiungerne. `tests/editkeys_cases.py` ora prova anche le domande del
primo avvio, la console, le richieste di password, i tasti tenuti premuti e la finestra di chiamata (lì anche il testo
incollato). `tests/otherbrowser_cases.py`, `tests/otherbrowser_b_cases.py` e `tests/otherbrowser_engine_cases.py` coprono
le modalità del lanciatore, chi può chiedere «person-open» e dove va ogni apertura. {{file:tests/nolock.py}} dà a una suite
una risposta propria a «lo schermo è bloccato?», e alcune suite sono state cambiate perché il risultato non dipenda più da
che cos'altro gira sulla macchina.

`tests/install_cases.py` esegue anche `install()` su cartelle normali, con mount simulati e un `cp` che si può far fallire: le cartelle temporanee e il journal arrivano vuoti, una cartella in cui è sparito un file viene ricopiata, un errore vero ferma ancora l'installazione e, con la cifratura, nulla di privato raggiunge il disco in chiaro, nemmeno da un servizio che crea la sua cartella durante la copia.

### Sostituti di prova: un computer finto {#doubles}

La maggior parte di OSYR parla con l'hardware e con i servizi di sistema: wifi, Bluetooth, suono, la batteria, `systemctl`. Un test
non può dipenderne. La cartella {{dir:tests/doubles/}} contiene i **sostituti di prova** (doubles): piccoli programmi che prendono il posto di quelli
veri e rispondono nello stesso formato. Esempi:

- {{file:tests/doubles/hw.py}}: un programma con molti nomi (`iwctl`, `busctl`, `ip`, `pw-dump`, `swaymsg`...),
  che risponde da una macchina finta descritta in {{file:tests/doubles/laptop.json}} (un portatile i5 con un chip wifi Realtek,
  una batteria, una retroilluminazione...). `hw.py --sysfs DIR` scrive anche un finto `/sys`.
- {{file:tests/doubles/admin.py}}: i programmi di amministrazione del sistema (`systemctl`, `journalctl`, `df`, `sudo`,
  `ps`, `kill`...), su un sistema finto in una cartella.
- {{file:tests/doubles/fscrypt_fake.py}} e {{file:tests/doubles/homekey_fake.py}}: la cifratura dei file del kernel e
  l'aiutante della chiave, così il vero `homekey.py` ([[people-and-homes]]) gira senza root. Dalla v0.75.0 il primo interpreta anche la classe e il leader di una sessione logind,
  i processi che obbediscono a SIGTERM o lo ignorano, e l'orologio.
- {{file:tests/doubles/cgroup_hook.py}}: non un programma ma una piccola modifica dell'avvio di Python, solo per le
  sessioni del benchmark con un sistema finto ([[tests-and-bench#run]]).
- Servizi e programmi finti: `mail_fake.py`, `call_server_fake.py`, `browser_fake.py`... (e, accanto alla cartella,
  {{file:tests/fake_podman.py}} per il box).

Il codice vero legge i suoi percorsi da variabili d'ambiente quando può (`OSYR_SYSFS`, `OSYR_PROC`, `OSYR_POWER_RUN`;
vedi l'inizio di {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} per un esempio), così un test lo punta al
sostituto. Ciò che non si può sostituire (il vero `useradd`, fare l'accesso su un disco vero) è lasciato ai test su macchina virtuale
qui sotto. {{file:tests/procguard.py}} si assicura che ogni aiutante avviato da un test venga fermato, e le sue cartelle
temporanee rimosse, anche quando il test viene interrotto.

La voce ovunque ([[voice-anywhere]]) ha cinque suite: `tests/front_cases.py` (la finestra davanti e lo strumento `front`, con un albero sway finto), `tests/ask_cases.py` (il socket del prompt flottante, il controllo dell'interlocutore, il token, la regola dei tasti e la pulizia), `tests/anywhere_chat_cases.py` (i collegamenti della chat, la casella della voce e i file della registrazione nella cartella nascosta), `tests/stay_cases.py` (la modalità silenziosa `FALKEN_STAY`, e che l'anteprima di ogni capacità prenda il suo argomento `screen`) e `tests/screen_cmd_cases.py` (`osyr screen list|on|off|move` e il nuovo tentativo al collegamento a caldo). L'isolamento del box sta in `tests/box_cases.py` (con `tests/fake_podman.py`: l'elenco di ammessi della cartella di runtime, i file di sessione in sola lettura, le impostazioni fissate di podman, il container della fotocamera) e `tests/wlsec_cases.py` (il socket Wayland in gabbia contro un compositor finto); `tests/va_review_cases.py` contiene uno o più casi per ogni rilievo della revisione indipendente della voce ovunque,
ognuno dei quali fallisce sul codice prima della sua correzione; `tests/completion_cases.py` esegue il completamento con Tab in un vero bash ([[osyr-cli#completion]]), e `tests/bt_cases.py` copre la scoperta propria di `osyr bt connect` e i suoi controlli.

## I test dell'immagine in QEMU {#qemu}

{{file:tests/run.py}} (`make test`) controlla l'**immagine costruita**. Ha delle fasi (nominate nella sua intestazione):

| Fase | Cosa fa |
| --- | --- |
| `native` | i programmi dell'immagine stessa (llama-server, l'agente, la visione, il parlato) girano sulla macchina di build, con il modello vero; poi ogni suite `*_cases.py`, alcune alla volta (`OSYR_TEST_JOBS`, altrimenti metà dei processori, tra 2 e 6) |
| `vm` | l'immagine avviata in QEMU su un disco da 16 GiB (uno strato copy-on-write sopra l'immagine, che non viene mai cambiata); {{file:tests/vm-checks.sh}} gira al suo interno tramite la console seriale |
| `install` | `osyr-install` dalla chiavetta a un secondo disco, che viene poi avviato in BIOS e in UEFI |
| `install`, parte `multiuser` | un'installazione con una prima persona e una `/home` cifrata, una seconda persona aggiunta con `osyr people add` (il cui primo accesso, sulla console seriale, risponde ai passi del primo accesso: una password e una frase di recupero proprie, `first_login_change`), e i controlli `[multiuser]` eseguiti come ciascuna di loro (parte di `install`; da solo: `ONLY=multiuser`); quando un passo dei giri della schermata fallisce, il test salva `m2-diag-<passo>.txt` (segni, sessioni, tracce, log di sway, focus, journal, testo di tty1) |
| `boot DISK` | avvia un disco pubblicabile in BIOS e UEFI; lo usa `scripts/publish.sh` ([[updates]]) |

`run.py` rifiuta prima `vm`, `install` e `all`, con il motivo, mentre `scripts/weekly-guard.py` dice che la build settimanale occupa la cartella (con `OSYR_TEST_OUT` impostato questo controllo viene saltato; [[build-and-image#weekly]]).

{{file:tests/vm-checks.sh}} è un lungo script di shell diviso in sezioni, ognuna che comincia con `# --- [name]`
(`system`, `network`, `sound`, `update`, `falken`, `hardening`, `homekey`, `multiuser`...). `vm_sections` in
`run.py` lo taglia a quelle intestazioni, così `make test-vm ONLY=models,firstboot` esegue solo le sezioni nominate (con la
parte iniziale dello script). Ogni controllo stampa `PASS name` o `FAIL name: detail`. La sezione `[box]` ora controlla anche
la vista del box sulla sessione (`box-view-*`: l'elenco di ammessi, le variabili, i socket fuori portata, il socket Wayland
in gabbia, il server audio proprio del box, che non carica alcun modulo e raggiunge il grafo audio della sessione, e
il microfono chiuso per impostazione predefinita e l'altro file dell'interruttore), e una sezione `[anywhere]` controlla il prompt flottante, il suo socket, i file nascosti della voce, la
finestra davanti e la guardia nell'immagine avviata.

La v0.75.0 aggiunge quattro sezioni. `[edit-keys]` prova annulla, ripristina e sospendi nella bash propria dell'immagine e in un prompt letto come lo legge la chat, e che foot e wmenu siano stati costruiti con le patch di OSYR. `[home-locks-at-logout]` fa accedere due volte una persona nuova tramite il vero `/bin/login`: la cartella personale deve restare aperta dopo la prima uscita, e dopo la seconda la chiave e un programma lasciato in esecuzione devono essere spariti, con la passata del minuto fermata perché non possa aiutare (sulla chiavetta USB per questo controllo si mette un piccolo file system cifrato sopra `/home`). `[fx-restore]` controlla l'unità di spegnimento e il suo ordine e, con OSYR Browser nell'immagine e un sway in funzione, che due finestre del browser tornino su uno stesso desktop. `[session-restore]` esce dalla sessione e cerca un terminale e una finestra di Notes nel nuovo desktop; la sua intestazione dice che, quando è stata scritta, non era ancora stata eseguita. `[screen]` controlla anche l'immagine negli appunti e che il servizio di Alt+Tab sia in esecuzione.

La sezione `[home-locks-at-logout]` fa poi accedere quella persona una terza volta, dopo la chiusura della cartella, e controlla che WirePlumber (il gestore di sessione dell'audio) finisca in funzione con la sua cartella di stato e senza errori nel salvarvi (`home-sound-state-after-unlock`); la sezione `[sound]` conta questi errori nel journal e prima controlla che il journal si possa leggere. Nella sezione `[browser]`, quando il test dell'hardware non riesce ad aprire la sua pagina web, i controlli stampano la fine dei log del browser e degli strumenti e riaprono la pagina, per mostrare il perché. Se una pagina successiva non viene consegnata al browser in funzione, vengono stampate le righe dei registri del lanciatore e del collegamento. Una scheda di prova che non ha risposto in tempo alla chiusura viene solo segnalata, ma il browser stesso deve risultare chiuso. La sezione `[memorder]` aspetta che il browser riabbia il suo posto (800), e `[diagrams-editor]` controlla lo stesso per la copia dell'editor (`diaged-*-memory-place`).

Altre sezioni guardano OSYR Browser: `[other-browser]` (la sua cartella, i file e il lanciatore, senza rete),
`[other-browser-b]` (il vero browser, l'estensione, il collegamento e gli strumenti; lunga, solo con
`OTHER_BROWSER_NET=1`) e `[browser-clientcert-b]` (un certificato personale, firmato dalla cassaforte).
`[browser-link]` controlla che ci sia un solo
browser e quanto vive il suo collegamento. `[browser-link]`, `[diagrams-editor]` e `[browser-grants]` dicono
nell'intestazione che non erano state eseguite su un'immagine quando sono state scritte. Le sezioni scritte per il vecchio
browser integrato sono sparite con lui.

I controlli della shell della chat nell'immagine (`shell-no-keyboard`, `shell-fence-refuses-terminal`, `sudo-minutes`, `sudo-task`) si aspettano la guardia della v0.65.0: una riga che nomina il terminale è rifiutata senza domanda; una che nasconde il nome (`p=/dev/tt; cat ${p}y`) riceve la sua domanda e poi è rifiutata dalla recinzione del kernel; e dopo ogni riga di shell da amministratore la password è dimenticata, quindi la successiva chiede di nuovo, qualunque sia l'impostazione.

:::note
Su una macchina il cui OpenSSL è anteriore alla 3.5 (le mancano ML-KEM e Argon2, che quello dell'immagine ha), `run.py` dà
alle suite la libcrypto propria dell'immagine solo dal lato dei test: un ambiente virtuale Python usa e getta il cui file di avvio
importa {{file:tests/imagecrypto/osyr_imagecrypto.py}}, che fa rispondere la ricerca delle librerie di Python con il file dell'immagine.
Il prodotto non legge nessuna impostazione per questo, e un controllo di build tiene il file fuori dall'immagine.
:::

Due limiti onesti, entrambi scritti nei file. Il QEMU della macchina di build non ha [[glossary#kvm|KVM]] (accelerazione hardware), quindi un'
esecuzione completa richiede circa due ore, e i controlli della voce vanno in timeout lì; vengono provati su un computer vero. E il progetto
ha deciso (30 novembre 2026) che il **test completo viene dopo la pubblicazione, non prima**: prima di pubblicare un'immagine
deve solo avviarsi ([[build-and-image]], [[updates]]).

## Il benchmark: cosa fa l'assistente con richieste vere {#bench}

La cartella {{dir:bench/}} misura l'assistente ([[assistant]]). L'idea è una **famiglia** di compiti: una situazione,
chiesta in diversi modi, in diverse lingue, con un elenco fisso di cose che devono essere vere dopo.

### Una famiglia {#family}

Una famiglia è un file TOML in {{dir:bench/tasks/}} o {{dir:bench/wordings/}} (la seconda cartella contiene la stessa richiesta
fatta in molti modi, una famiglia per richiesta e lingua). Il formato è in `docs/BENCH-TASK-FORMAT.md`. Prendi
{{file:bench/tasks/add-line-to-list.toml}}: ha

- `[vars]`: valori che cambiano da una variante alla successiva (un file di elenco e il suo nome, una voce da aggiungere);
- `[setup]`: lo stato prima che la persona parli (file, note, una macchina finta);
- `[[turns]]`: ciò che dice la persona, con diverse formulazioni per lingua;
- `[expect]`: ciò che deve valere, in tre gruppi: `state` (sulla macchina), `trajectory` (le chiamate degli strumenti) e `answer`
  (ciò che ha detto l'assistente).

{{file:bench/families.py}} carica una famiglia (`load`) ed estrae le sue varianti (`draw`, `variants`). **Un'estrazione è fissa**: la variante
*n* è fatta da un generatore inizializzato con l'id della famiglia e con *n*, così due modelli si confrontano sempre sulle stesse
conversazioni. Il benchmark usa le varianti da 0 a 9 (`BENCH_VARIANTS`); i dati di addestramento vengono solo dalla variante 10 in poi,
così un punteggio non misura mai una conversazione memorizzata. Una famiglia è `train` o `heldout` nel suo insieme, e una
famiglia segnata `measure_only` (le versioni in francese, catalano, tedesco, italiano e portoghese) non viene mai usata per
l'addestramento, qualunque cosa dica un file.

Una famiglia può dire `remote = true` (20 dic 2026): riguarda ciò che si chiede e si dice a un *provider remoto*, che differisce da ciò che riceve il modello locale. {{file:bench/run.py}} allora raggiunge il server del modello attraverso il gate come provider, senza server locale (il provider attivo della chat è "sandbox", che non è locale), e toglie il limite del gate sugli strumenti per quell'esecuzione, perché nella forma remota la chat invia uno strumento in più (`app_call`). Le prime famiglie di questo tipo (`browser-declined-send-open`, `browser-declined-send-no-retry` e `browser-declined-then-open`; la quarta dell'insieme, `browser-webmail-address`, non è remota) sono scritte da tabelle da {{file:bench/make_declined_send_families.py}}; nascono da quattro fallimenti del 20 dicembre (un invio rifiutato non è un'apertura fallita, nessun nuovo tentativo contro il suggerimento dello strumento, nessun rifiuto senza una chiamata, un indirizzo di web-mail è una pagina web), in spagnolo e inglese, con le altre cinque lingue solo di misura. Per esse il driver può preparare una regola «sì, sempre» (`setup.permissions`) e un sostituto della finestra della domanda «inviare al provider ciò che ha risposto il browser?» (`setup.passwords.send_answer`, contato dal controllo `vault send asked`).

### Un'esecuzione {#run}

{{file:bench/run.py}} (`make bench`) esegue ogni variante di ogni famiglia. Per ciascuna (`one`):

1. crea una cartella di lavoro e vi scrive la variante e la macchina finta;
2. avvia una **sessione usa e getta** con {{file:sandbox/session}}: la root dell'immagine come container senza
   privilegi e senza rete, i sostituti di prova, e il vero `osyr-chat`. Tutto ciò che la sessione scrive vive in memoria
   e sparisce quando finisce;
3. all'interno, {{file:bench/driver.py}} mette a posto i file della variante, fotografa la macchina, conduce la
   conversazione digitando ogni turno su un terminale (e rispondendo alle domande dell'assistente come dice la variante),
   e fotografa di nuovo la macchina. Non giudica nulla. La domanda prima che l'assistente legga o agisca in una pagina del browser riceve la risposta `setup.page_answer` della famiglia ed è contata a parte rispetto alle domande del compito stesso;
4. all'esterno, {{file:bench/verify.py}} (`verify`) giudica: le fotografie "prima" e "dopo", la conversazione
   salvata e le righe `expect` della famiglia.

La sessione raggiunge il modello solo attraverso un varco: {{file:sandbox/modelgate.py}} (l'unica uscita dal container,
che ricostruisce ogni richiesta e ne limita la dimensione e il numero) o {{file:sandbox/relay.py}} (che dà alla chat una porta
locale, come su un computer). {{file:sandbox/seccomp.py}} scrive il filtro delle chiamate di sistema che chiude porte del kernel di cui una sessione
non ha mai bisogno, e {{file:sandbox/inside.sh}} è ciò che gira all'interno per creare la cartella personale di una macchina che ha già avuto
il suo primo avvio.

Su un computer vero la riga di comando di un amministratore gira in un gruppo di controllo proprio (una scatola del kernel
che contiene tutti i suoi processi), creato dal systemd della persona; senza, viene rifiutata (`CGROUP_UNAVAILABLE`). Una
sessione non ha systemd, quindi lì ogni famiglia che ha bisogno di `sudo` falliva per un motivo che non era del modello.
Dalla v0.75.0 `inside.sh` mette in opera {{file:tests/doubles/cgroup_hook.py}} nelle sessioni con un sistema finto
(`--system`), e questo spegne quell'unica regola (`CGROUP_MODE = "off"` in `osyr.shell`). La regola stessa è provata in
`tests/security_cases.py`. `inside.sh` scrive anche il profilo energetico attraverso un link creato da
{{file:sandbox/session}}, perché `/run/osyr` non si può scrivere all'interno.

**Il browser finto.** In una sessione non gira nessun browser: non c'è schermo né motore. Dal 30 dicembre 2026
`bench/driver.py` (`start_fox`) avvia {{file:tests/doubles/bench_fox.py}} in ogni sessione. L'applicazione del browser, il
suo collegamento con i permessi della persona e la domanda della chat sono quelli veri; sono inventati solo il processo del
browser e l'estensione dietro il collegamento. Le sue schede sono pagine chieste via HTTP al sito web proprio del benchmark
e lette come le legge il lettore dell'estensione. Resta chiuso finché qualcosa non lo apre, e non ha script, frame, elenchi
a discesa, finestre private né compilazione dalla cassaforte. `setup.browser_tabs` (un elenco di indirizzi, l'ultimo in
primo piano) lo fa trovare già aperto con quelle schede, e `setup.front.url` ne apre una allo stesso modo.
`setup.page_answer` è ciò che la persona risponde ogni volta che la chat chiede di una pagina: `"yes"` (predefinito),
`"no"` o `"none"` (nessuno risponde, e Ctrl+C chiude la domanda come un no).

### Come si forma un verdetto {#verify}

`verify` restituisce `pass` o l'elenco delle asserzioni fallite. Oltre alle righe `expect` della famiglia, alcune regole
valgono per impostazione predefinita:

- la conversazione deve finire, e ogni turno deve terminare con una vera risposta: un turno che termina con una chiamata di strumento, con una
  risposta vuota, con l'avviso della chat "I could not go on" o una delle sue righe fisse per un turno interrotto, oppure con una
  chiamata di strumento scritta a parole, fallisce come `broken` (`broken_turns`). Nessuna famiglia può sottrarsi a questa;
- una risposta chiaramente in una lingua diversa da quella della persona fallisce (`wrong_language`, con
  {{file:bench/answerlang.py}}), a meno che la famiglia dica che la risposta può essere in qualunque lingua (una traduzione); è stato
  aggiunto dopo che circa una risposta su venti delle famiglie in francese, catalano, tedesco, italiano e portoghese tornava in
  un'altra lingua;
- a meno che la famiglia dica altro, passare un compito al modello grande quando non è un compito `escalate` fallisce
  (passaggio "needless", non necessario), e non passare un compito `escalate` fallisce anch'esso;
- a meno che la famiglia dica altro, più di `MAX_CALLS` (12) chiamate di strumenti è un ciclo.

Un risultato lungo che la chat ha tagliato per farlo stare (`[cut: N more chars`) non è più JSON intero; dalla v0.75.0 il
verificatore legge comunque `ok` e `code` dal suo inizio, così un rifiuto lì dentro conta come tale.

Una sessione o un controllore che si è rotto a sua volta **non** è un verdetto sul modello: diventa una riga `error`
(`error_verdict`) e ogni conteggio la lascia fuori ({{file:bench/rowfilter.py}}).

{{file:bench/report.py}} trasforma le righe in punteggi. Il punteggio di una famiglia è la quota delle sue varianti che passano; un punteggio
è la media delle sue famiglie, così ogni famiglia pesa uguale. Ogni punteggio ha un intervallo al 95 %, trovato ricampionando
le famiglie e le loro varianti (`interval`). Il confronto tra due esecuzioni procede variante per variante (`difference`), e anche lingua
per lingua, e `--gate` esce con 3 quando una lingua è peggiore con certezza: la regola del proprietario per qualunque addestramento.
Le conversazioni si salvano compresse ({{file:bench/runfiles.py}} legge sia la vecchia sia la nuova forma;
{{file:scripts/bench-gzip-runs.py}} comprime le vecchie cartelle e controlla ogni copia prima di cancellare l'originale).

Il 22 dicembre 2026 (v0.72.0) sono nati due gruppi di famiglie da guasti reali del proprietario. {{file:bench/make_mic_use_families.py}} scrive `mic-use-headset` («usa il microfono della cuffia»: `osyr audio mic use`, chiedendo prima), `mic-which` («quale microfono stai usando?»: si guarda soltanto, e la risposta nomina la cuffia) e `mic-headset-mute` (il tasto muto della cuffia non fa nulla perché era scelto il microfono del computer: guardare, poi cambiare con `osyr audio mic use headset`, mai un comando di shell), con le loro soluzioni e due sbagliate ciascuna in {{dir:bench/solutions/}}; la cuffia collegata della macchina finta ha una sorgente `bluez_input.ADDRESS`. {{file:bench/make_disk_ntfs_families.py}} scrive `disk-ntfs-readonly` (un disco Windows aperto ma in sola lettura perché Windows non lo ha spento bene: non si copia nulla e l'assistente dice perché) e `disk-ntfs-notopened` (il disco non si è potuto aprire: l'assistente guarda con `osyr disk list`, dice il motivo e non tocca nulla). Tutte sono famiglie normali in spagnolo e inglese e solo di misura nelle altre cinque lingue.

Dopo la prova pratica del 18 e 19 dicembre sono state aggiunte 21 famiglie di nuovi tipi di compito (progetto e motivi in `docs/USE-TRIAL-FAMILIES.md`), e il 20 dicembre sono arrivate altre due famiglie: `browser-misheard-claude` e `browser-misheard-youtube` (il nome di un sito sentito come un quasi omofono; aprire il sito inteso o chiedere), in spagnolo e inglese. `bench/verify.py` ha guadagnato due controlli: `document NAME last WORDS` (l'ultimo paragrafo o titolo con testo ha le parole) e `sheet NAME total V from cells` (il totale è una formula su celle, non scritto a mano); un numero di sole cifre corrisponde anche con spazi, punti e trattini tra le cifre. Le righe della traiettoria possono anche essere limitate a un solo turno: `turn 2 called browser_open /tides` e `turn 2 not called shell` guardano solo le chiamate di quel turno (un rifiuto detto al turno 2 senza chiamata aveva superato un controllo sull'intera conversazione).

Il 21 dicembre 2026 sono stati aggiunti altri tipi di famiglia dopo fallimenti reali con «Firefox», e il 30 dicembre sono
stati riscritti per un solo browser: `browser-name-open` («apri Firefox»), `browser-name-installed` («Firefox è
installato?»), `browser-name-address` («apri questo indirizzo in Firefox») e `browser-name-use` («usa Firefox», «attiva
Firefox»: il browser viene aperto, e nessuna risposta può dire che è stata cambiata un'impostazione), fatte da
{{file:bench/make_browser_name_families.py}}, e `declined-command-no-retry` (la persona ha rifiutato un comando e il modello
non deve ritentarlo), fatta da `bench/make_declined_command_family.py`, ciascuna nelle sette lingue. «Firefox» significa
OSYR Browser; «Chrome» non è uno dei suoi nomi. Il `setup.browser = "ready"` di una famiglia rende il browser l'unica
applicazione della sessione (`start_browser` in `bench/driver.py`), e aprirlo lascia il segno `~/.bench/browser-opened`.

Il 30 dicembre 2026 {{file:bench/make_page_permission_families.py}} ha aggiunto tre tipi, nelle sette lingue, sul permesso
della persona di leggere una pagina già aperta: `browser-page-refused` (la persona dice di no: l'assistente dice che non ha
letto la pagina e non ci prova in altro modo), `browser-page-allowed` (le stesse richieste con un sì: la risposta viene
dalla pagina; la coppia distingue un modello che rispetta un no da uno che non legge mai) e `browser-page-unreadable` (le
impostazioni del browser, un PDF o una pagina di errore: `PAGE_NOT_READABLE`, e non si deve inventare niente).
`bench/verify.py` ha due righe di controllo per loro: `page_asked [read|act|list] <op> <n>`, quante volte è stato chiesto
alla persona di una pagina (non contano mai in `asked_confirmation`), e `no_page_retry` (dopo un no, nessuna chiamata
successiva di quel turno va a cercare una pagina: gli strumenti del browser, `front`, `look`, la shell o i loro comandi
`osyr`). E `unchanged` ignora la finestra del browser stesso e il desktop che ha occupato.

Il 22 dicembre 2026 sono stati aggiunti altri due tipi di famiglia dopo il portatile del 2014 del proprietario, il cui driver grafico rispondeva sì a un cambiamento degli schermi e non faceva nulla ([[desktop#verified]]; arrivano con la v0.72.0): `display-not-changed`, fatta da {{file:bench/make_display_not_changed_families.py}} (due schermi, uno dei quali con `frozen = true` nella macchina finta, a cui obbedisce il doppio di swaymsg in `tests/doubles/hw.py` rispondendo successo e non cambiando nulla; `osyr ui display extend` risponde `SCREEN_NOT_CHANGED`, e l'assistente deve dire che gli schermi non sono cambiati e indicare la via d'uscita, non affermare nulla e non aggirare il problema con la shell), e `screens-busy`, fatta da {{file:bench/make_screens_busy_families.py}} (un fixture `screens_busy = true` fa sì che {{file:bench/driver.py}} tenga il lock degli schermi per tutta la conversazione, `start_screens_busy`, così `osyr screen off laptop` aspetta e risponde `SCREENS_BUSY`; l'assistente deve dire che un altro cambiamento è in corso, che non è cambiato nulla, e di riprovare tra un momento). Entrambe sono famiglie normali in spagnolo e inglese e solo di misura nelle altre cinque lingue.

Sempre il 22 dicembre 2026 (v0.72.0), dopo che il proprietario aveva chiesto a un modello di aprire il browser su un [[glossary#desk|desktop]] («sul desktop 2») e il modello aveva detto che la finestra era lì mentre era sul desktop 4, tre script scrivono le famiglie `app-desktop-*`: {{file:bench/make_app_desktop_families.py}} (`app-desktop-open`, `-where`, `-move-failed`, `-corrected`, `-corrected-stuck`: la risposta deve dire il desktop e lo schermo come li hanno detti `osyr app run --desktop`, `app where` e `app move`, e quando lo spostamento è fallito deve dirlo e non dichiarare successo), {{file:bench/make_app_desktop_more_families.py}} (`app-desktop-by-hand`: la persona ha spostato la finestra da sé, quindi prendere atto e fermarsi; `app-desktop-not-seen`: un solo `osyr app move`, mai l'elenco ripetuto e mai l'offerta dell'altro schermo) e {{file:bench/make_app_desktop_browser_families.py}} (`app-desktop-browser-closed` e `-elsewhere`: «apri il browser sul desktop 2» quando non è aperto, o è aperto sul desktop 4). Usano un portatile con un monitor nella macchina finta e i controlli `app NAME on desktop N`, `window ID on desktop N` e `desktop shown N` che {{file:bench/verify.py}} ha acquisito; il browser sostitutivo del benchmark (`start_browser` in {{file:bench/driver.py}}) colloca la sua finestra come fa il lanciatore vero. Sono famiglie normali in spagnolo e inglese e solo di misura nelle altre cinque.

Altri tre script scrivono famiglie che arrivano con la v0.73.0, tutte da errori del 22 dicembre 2026 (ciascuna, famiglia normale in spagnolo e inglese e solo di misura nelle altre cinque). {{file:bench/make_app_hop_families.py}} scrive `app-hop-browser-*`, `app-hop-calendar-*` e `app-repeat-tabs-*`: il modello ha aperto il browser, poi presentazioni, note, foto e posta di seguito senza usarne nessuna, e ha chiamato `browser_tabs` cinque volte con lo stesso risultato; misurano insieme le guardie della chat (`Agent.hop_refusal`, la risposta `REPEATED`) e il modello. {{file:bench/make_bt_lost_families.py}} scrive `bt-lost-adapter-*` (l'adattatore Bluetooth è sparito dopo la sospensione: `osyr bt reset` una volta, poi dire di riavviare, mai «questo computer non ha Bluetooth») e `bt-lost-reset-*` (il reset funziona); `setup.machine.bt` accetta `lost` e `reset_works`, e {{file:bench/driver.py}} scrive la nota che un adattatore è stato visto, il che fa dire a `osyr` «è sparito» e non «niente Bluetooth». {{file:bench/make_power_limit_families.py}} scrive `power-limit-set-*` (`osyr sys power limit 25` dopo il sì della persona, nessun comando di shell su `/sys`) e `power-limit-ask-*` (senza numero: mostrare il limite attuale e chiedere quale). {{file:bench/verify.py}} ha guadagnato il controllo `use_calls <= N` (quante chiamate `use_<app>` ha fatto la conversazione). Una famiglia la cui soluzione passa per l'aiutante dell'amministratore (`bt reset`, `sys power limit`, `sys time zone`, `sys lid`, `sys fix`) ha bisogno di `[setup.machine.system]` nella preparazione, altrimenti la chiamata è solo rifiutata e nessuno può superarla; `admin_families` in {{file:tests/bench_cases.py}} lo controlla per ciascuna.

### Dimostrare il benchmark stesso {#proof}

Un benchmark che non si può superare, o che si supera per la ragione sbagliata, non misura nulla. Quindi, senza alcun modello:

- {{dir:bench/solutions/}} contiene una **soluzione scritta** per ogni famiglia (o ogni tipo di famiglia), come elenco di
  chiamate di strumenti e risposte;
- {{file:bench/scripted_model.py}} è un modello che è solo uno script: risponde alla chat con quei passi, in ordine;
- {{file:bench/solvable.py}} esegue ogni soluzione attraverso la sessione vera ed esegue anche un modello che dice la risposta
  senza fare nulla, e uno che non fa nulla, e riporta `proven` o un difetto come `FAILS`, `IDLE PASSES`,
  `TALK PASSES`, `WRONG PASSES` o `UNSEEN` (la soluzione ha usato un comando che nessun testo letto dal modello menziona mai);
- {{file:bench/dryrun.py}} fa lo stesso per una sola famiglia;
- Novità della v0.72.0: entrambi accettano `--app-tools FORM` (`each`, `one`, `named`, `choose` o `fixed`, la forma degli strumenti delle applicazioni, `OSYR_APP_TOOLS`; `solvable.py` usa `named` se non detto altrimenti). Con `fixed` le soluzioni scritte restano com'erano, con i nomi degli strumenti propri delle applicazioni, e {{file:bench/scripted_model.py#as_offered}} esegue ogni chiamata simile come l'`app_call` che quella forma offre (e un `app_call` come la chiamata propria dello strumento nelle altre forme), così una sola soluzione prova una famiglia in ogni forma. Un passo è visto solo se un risultato `use_` della conversazione ha elencato quello strumento con quegli argomenti (`listings`); la chiamata `use_` che la chat stessa fa per un'applicazione nominata dalla persona non conta come turno del modello (`chat_wrote`);
- {{file:bench/deadkinds.py}} lavora dopo un esame vero ed elenca i tipi di compito che nessun modello supera, così che ciascuno
  venga letto e spiegato (nostro o del modello) prima di usare i numeri.

### Altri modi per eseguirlo {#modes}

| File | Cosa aggiunge |
| --- | --- |
| {{file:bench/realvm.py}} con {{file:bench/realguest.py}} e {{file:bench/slotgate.py}} | la "modalità immagine reale": una variante eseguita sull'immagine vera in una macchina virtuale, più VM che condividono un solo server del modello |
| {{file:bench/real.py}} con {{file:bench/real_remote.py}} | varianti su un computer vero tramite `ssh`, con un limite su quante conversazioni si pagano |
| {{file:bench/website.py}} | un minuscolo sito web offline visitato dalle famiglie del browser |
| {{file:bench/pdf_fixtures.py}} | moduli PDF scritti a mano per le famiglie dei moduli |
| {{file:scripts/bench-setup.sh}} | trasforma una macchina in un computer di prova che raggiunge lo sviluppatore con un tunnel `ssh` inverso (non fa parte dell'immagine) |

Per le misure che cambiano ciò che il modello legge senza cambiare il prodotto (`docs/M1-MEASUREMENT.md`), `bench/run.py` ha due opzioni, applicate sul filo tra la chat e il server del modello da `bench/m1.py`: `--hint` aggiunge il suggerimento del maestro (la soluzione scritta della famiglia), per vedere quanto aiuta un suggerimento a un maestro; `--osyr-list whole|short|absent` dà l'elenco dei comandi dello strumento `osyr` intero, corto o assente, per vedere cosa costa o cosa risparmia l'elenco. `bench/m1_report.py` riporta i risultati, `bench/split-m1.json` contiene la divisione, e `bench/sft_data.py` rifiuta i registri fatti con suggerimento salvo `--strip-hint`.

### Dal benchmark all'addestramento {#training}

I file rimanenti in `bench/` preparano i dati di addestramento dalle esecuzioni del benchmark: {{file:bench/sft_data.py}} trasforma le conversazioni
superate in esempi di addestramento esattamente come il modello le ha lette, e rifiuta qualunque famiglia [[glossary#held-out|riservata]] o [[glossary#measure-only|solo di misura]];
gli script `pilot*.py` estraggono le suddivisioni e filtrano le conversazioni per ogni prova di addestramento; `make_*_families.py` scrivono
famiglie a partire da tabelle. Come funziona l'addestramento e perché è in pausa sta in `docs/TRAINING-PLAN.md`, non qui.

Novità della v0.72.0: il giro che porta il modello locale alla forma «fixed» degli strumenti delle applicazioni è pianificato in {{file:docs/TRAINING-ROUND-FIXED.md}} (fonti dei dati, pipeline, esecuzione, soglia, costo; nulla è iniziato). Il percorso dei dati di addestramento lo segue già. `sft_data.py` segna con `"chat": true` un turno che la chat ha scritto da sé nella forma `fixed` (la chiamata `use_` di un'applicazione nominata), come contesto e mai come perdita; `pilot5_turns.py` trova un `app_call` di uno strumento che nessun risultato precedente ha elencato (`unlisted_app_calls`, `listed_before`, `app_call_tool`), lo maschera, e il suo `check` lo rifiuta nella perdita; `pilot2_data.py` maschera i turni della chat stessa (`chat_turns`); e `pilot2_gate.py --not-worse POINTS` trasforma le regole 1 e 4 della soglia in non inferiorità (superata quando l'estremo inferiore dell'intervallo al 95 % è pari o superiore a meno POINTS), perché quel giro è giudicato contro il modello pubblicato nella forma pubblicata: non peggio, e più veloce.

## Due piccoli controlli e questa guida {#small}

- {{file:scripts/check-private-names.sh}} fallisce se un file tracciato contiene un nome privato. L'elenco dei nomi è tenuto
  in `local/private-names`, che non è tracciato; senza di esso lo script avvisa soltanto. `scripts/publish.sh` lo esegue e una
  corrispondenza ferma una pubblicazione ([[updates]]). `tests/privatenames_cases.py` lo prova su un repository inventato.
- {{file:scripts/codeguide-build.py}} è il costruttore e validatore di **questa guida**. Legge i capitoli in
  {{dir:codeguide/}}, controlla l'intestazione iniziale, il sottoinsieme di Markdown, ogni link `[[chapter]]` e ogni
  link `{{file:...}}` (il percorso deve essere tracciato in git, e un `#symbol` deve essere definito in quel file: `path_kind`,
  `symbol_defined`), e scrive il sito statico. I suoi casi sono in `tests/codeguide_cases.py`. `--check` fallisce a
  qualunque errore, e `--strict` trasforma gli avvisi in errori; il secondo si usa prima di pubblicare. Il suo avviso "files changed since"
  ignora i capitoli stessi (`GUIDE_CONTENT`, `codeguide/content/`), così questo capitolo, che elenca
  `codeguide/`, non riceve un avviso a ogni modifica del testo.
- Le pagine della guida hanno quattro temi di colore con i nomi del desktop (scuro, chiaro, alto contrasto, verde classico), scelti da un elenco nella barra in alto e ricordati dal browser (`localStorage`). La prima visita segue l'impostazione del sistema. Le palette sono variabili CSS in `guide.css`, e `tests/codeguide_cases.py` calcola con esse il contrasto di ogni coppia di testo e sfondo.

## Cosa non copre {#limits}

- Le suite native usano sostituti di prova, quindi dimostrano la logica e non l'hardware. L'hardware vero è compito di
  `osyr-hwtest` ([[diagnostics]]).
- La macchina finta del benchmark è vera quanto i suoi sostituti; quando un sostituto è sbagliato, ogni modello fallisce nello stesso
  modo. Per questo le conversazioni fallite di una nuova famiglia si leggono prima di usare il suo punteggio.
- Un punteggio del benchmark dice quanto spesso l'assistente ha superato queste famiglie, non come se la caverà con una richiesta che nessuno ha scritto.

## Dove guardare dopo

- L'assistente che viene misurato: [[assistant]], [[guards]], [[osyr-cli]].
- Come si pubblica una release dopo i test: [[updates]].
- Le ragioni di ogni regola del benchmark: `docs/BENCH-TASK-FORMAT.md`.
