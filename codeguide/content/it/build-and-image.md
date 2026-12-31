---
id: build-and-image
title: La build: da questo repository a un'immagine
short: Build e immagine
summary: Come Buildroot, il defconfig, i nostri pacchetti e gli script di post-build trasformano questo repository in osyr.img, e quali controlli fermano una build sbagliata.
commit: 420e701b
---

## Perché esiste questo pezzo {#why}

OSYR non è un programma che installi su un altro Linux. È un sistema operativo intero: un kernel, qualche centinaio di programmi, i file in `/etc` e il modello che ti risponde. Tutto questo deve finire in una sola immagine del disco, `osyr.img`, che puoi copiare su una chiavetta USB o scrivere su un disco. E deve finire uguale ogni volta, su qualunque macchina la costruisca, così che "l'immagine della versione 0.60.0" significhi una cosa esatta.

OSYR non lo fa da zero. Usa **Buildroot**, uno strumento esistente che costruisce un piccolo sistema Linux dal codice sorgente: scarica ogni programma, lo compila con un unico compilatore condiviso e mette i risultati in una cartella che diventa la radice del nuovo sistema. Questo repository è l'**albero esterno** (`BR2_EXTERNAL`) di [[glossary#buildroot|Buildroot]]: una cartella di aggiunte nostre che sta accanto a Buildroot e non lo modifica. Buildroot stesso non è conservato qui. Il Makefile ne scarica una versione fissa (`BR_VERSION`, 2026.08.1) in `build/buildroot` la prima volta.

Tutto ciò che la build produce va in `build/output`, che non fa parte di git. Quello che il repository contiene è la ricetta, in questi pezzi:

| Pezzo | Cosa dice | Dove |
| --- | --- | --- |
| Le opzioni scelte | quale architettura, kernel, pacchetti e struttura dell'immagine | {{file:configs/osyr_x86_64_defconfig}} |
| I nostri pacchetti | programmi che Buildroot non ha, o ha in un'altra forma | {{dir:package/}}, {{file:Config.in}}, {{file:external.mk}} |
| I nostri file | tutto ciò che finisce nel sistema così com'è: configurazioni, script, unit | `board/osyr/rootfs-overlay/` (l'overlay) |
| I nostri controlli e correzioni | cosa gira sulla radice finita, prima che sia impacchettata | {{file:board/osyr/post-build.sh}} |
| La struttura del disco | come la radice e la partizione di avvio diventano un'unica immagine | {{file:board/osyr/genimage.cfg}}, {{file:board/osyr/post-image.sh}} |

## Avviare una build: il Makefile {#makefile}

Il {{file:Makefile}} è un sottile strato di scorciatoie sopra Buildroot. Quelle che contano qui:

| Comando | Cosa fa |
| --- | --- |
| `make` | Esegue `scripts/disk-guard.sh`, poi Buildroot con `-j` impostato al numero di core (`JOBS`). La prima volta configura anche. |
| `make model` | Esegue {{file:scripts/download-model.sh}}: scarica i modelli in `models/` (vedi la sezione "Modelli" più sotto). |
| `make menuconfig`, `savedefconfig`, `linux-menuconfig` | I menu propri di Buildroot, per cambiare la configurazione. |
| `make qemu`, `make qemu-uefi` | Avvia `osyr.img` in QEMU (un computer virtuale), BIOS o UEFI. |
| `make test`, `test-native`, `test-vm`, `test-install` | Eseguono `tests/run.py`: vedi [[tests-and-bench]]. |
| `make prune` | Libera soltanto disco (vedi "Liberare spazio su disco" più sotto). |
| `make clean` | Cancella `build/output`, non il Buildroot scaricato. |

La build legge il file `build/output/.config`. Quel file è fatto dal [[glossary#defconfig|defconfig]], e il Makefile lo rifà ogni volta che {{file:configs/osyr_x86_64_defconfig}} è più recente. Un commento nel Makefile ne spiega il motivo: un pacchetto abilitato nel defconfig una volta non è arrivato nell'immagine perché era stato tenuto il vecchio `.config`.

## Il defconfig: le scelte {#defconfig}

Un **defconfig** è la forma breve di una configurazione Buildroot: solo le opzioni che differiscono da quelle predefinite. {{file:configs/osyr_x86_64_defconfig}} si legge dall'alto in basso come l'elenco delle decisioni. Le principali:

- **x86-64 di base.** Il sistema è compilato per il PC a 64 bit più semplice, così parte su qualunque computer a 64 bit. La velocità dell'IA viene da un'altra parte: vedi llama.cpp in [[build-and-image#externalmk|external.mk]].
- **systemd** come sistema di init (`BR2_INIT_SYSTEMD`), il programma che avvia ogni servizio.
- **Rafforzamento della build:** programmi indipendenti dalla posizione, RELRO completo, [[glossary#protector|protettore]] dello stack forte e fortify di livello 2 (`BR2_PIC_PIE`, `BR2_RELRO_FULL`, `BR2_SSP_STRONG`, `BR2_FORTIFY_SOURCE_2`). I valori predefiniti di Buildroot ne davano già la maggior parte; sono scritti esplicitamente perché un nuovo valore predefinito non possa toglierne uno senza una modifica visibile.
- **Una cartella per pacchetto** (`BR2_PER_PACKAGE_DIRECTORIES`): Buildroot costruisce più pacchetti nello stesso tempo, ciascuno nella propria copia delle sue dipendenze. È veloce e causa l'unico problema da cui la build deve difendersi: vedi [[build-and-image#stale|Copie vecchie]].
- **Kernel 6.18.71**, con la nostra configurazione (prossima sezione), **GRUB** per BIOS e UEFI, e la **radice ext4** di 7168 MB (`BR2_TARGET_ROOTFS_EXT2_SIZE`) con etichetta `osyr-root`.
- **Dove entrano i nostri file:** `BR2_ROOTFS_OVERLAY` (l'overlay), `BR2_ROOTFS_USERS_TABLES` ({{file:board/osyr/users.txt}}), `BR2_ROOTFS_DEVICE_TABLE` (la tabella di Buildroot e {{file:board/osyr/permissions.txt}}), e i due script `BR2_ROOTFS_POST_BUILD_SCRIPT` e `BR2_ROOTFS_POST_IMAGE_SCRIPT`.
- **Incolla delimitato** in [[glossary#readline|readline]] (`BR2_PACKAGE_READLINE_BRACKETED_PASTE`), così che
  un'interruzione di riga incollata non esegua un comando ([[desktop#editkeys]]).
- **Lingue:** vengono generate sette lingue (`BR2_GENERATE_LOCALE`), le stesse sette del resto di OSYR.
- **Il browser** ([[build-and-image#browser|OSYR Browser]]): `BR2_PACKAGE_OSYR_BROWSER` e
  `BR2_PACKAGE_OSYR_BROWSER_EXT`, le librerie che gli servono e che l'immagine non aveva (GTK 3 con Wayland e X11, tre
  piccole librerie X, le icone Adwaita di GTK), il modulo PKCS#11 della cassaforte per i certificati personali
  (`BR2_PACKAGE_OSYR_VAULT_PKCS11`) e `BR2_STRIP_EXCLUDE_DIRS`, perché lo `strip` di Buildroot lasci la cartella del
  browser com'è stata fissata.
- **Le librerie che prima arrivavano con il vecchio motore del browser** (v0.77.0): `cog` e WPE WebKit, il motore del
  browser che OSYR aveva prima, sono usciti dalla configurazione. Alcune delle loro librerie servivano anche ad altri
  programmi, quindi ora ne sono nominate quattro: `BR2_PACKAGE_NGHTTP2` (HTTP/2) e `BR2_PACKAGE_LIBPSL` (l'elenco dei
  suffissi pubblici, che dice quali cookie un sito può impostare) per `curl` e `git`, `BR2_PACKAGE_BROTLI` (compressione:
  `curl`, `git`, i font WOFF2 di FreeType, GnuTLS, libass) e `BR2_PACKAGE_DAV1D` (video AV1 in `ffmpeg` e `mpv`).
- **Uno strumento per i test** (`BR2_PACKAGE_HOST_OSYR_QJS`): {{dir:package/osyr-qjs/}} costruisce una piccola shell
  JavaScript solo per la macchina di compilazione (QuickJS dietro `osyr-qjs.c`, installata come
  `build/output/host/bin/osyr-qjs`; nell'immagine non entra nulla). Vi si prova il JavaScript dell'estensione del
  browser ([[tests-and-bench]]).

## La configurazione del kernel {#kernel}

Il kernel Linux ha migliaia di opzioni. {{dir:board/osyr/kernel/}} contiene due file:

- `kernel_base.config`: una configurazione completa (circa 10.000 righe), la configurazione di Ubuntu stessa per i PC a 64 bit (kernel 6.11), generata dai file di Ubuntu e non modificata a mano. I suoi driver sono **moduli**, file di driver che il kernel carica quando vede l'hardware.
- {{file:board/osyr/kernel/osyr.fragment}}: solo ciò che OSYR cambia sopra, con il motivo accanto a ogni riga. Buildroot unisce il frammento sopra la base (`BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES`).

La regola del frammento è scritta in cima: i driver non vi sono elencati, tranne quelli necessari per montare la radice **senza initramfs** (il piccolo primo sistema che altri Linux usano per trovare il disco). OSYR non ne ha, quindi tutto ciò che trova il disco deve far parte del kernel stesso: SATA, NVMe, archiviazione USB, i controller USB, ext4 e VFAT. I commenti registrano i guasti che lo hanno insegnato ("una radice su una chiavetta USB non compare mai" senza `xhci-pci`). Il resto del frammento è di tre tipi: impostazioni di velocità per l'IA locale (preemption volontaria, 1000 Hz, huge page su richiesta), i pezzi su cui si regge la sicurezza del sistema ([[glossary#fscrypt|fscrypt]] per le cartelle personali cifrate, dm-crypt, [[glossary#seccomp|seccomp]]) e "rafforzamento che non costa nulla" (niente FireWire, niente `/proc/kcore`, DMA rigoroso, niente debugfs).

**Hyper-V (sperimentale).** Dalla v0.61.0 il frammento ha un blocco per eseguire OSYR come ospite di Microsoft Hyper-V; il progetto non l'ha provato su un Hyper-V reale. La configurazione di base viene da Ubuntu, dove `CONFIG_HYPERV` ha tre stati (spento, modulo, nel kernel); qui è un sì o no, quindi le righe `=m` di Hyper-V della base andavano perse senza avviso. Il frammento imposta `CONFIG_HYPERV=y` (dà VMBus, il bus con cui Hyper-V mostra i dispositivi all'ospite) e include nel kernel il disco SCSI sintetico (`CONFIG_HYPERV_STORAGE=y`): senza initramfs, il driver del disco deve far parte del kernel. Serve anche `CONFIG_SCSI_FC_ATTRS=y`, perché le regole del kernel non permettono che uno sia incluso mentre l'altro è un modulo. Rete, tastiera, mouse, video (`hyperv_drm`; il vecchio driver di framebuffer è spento), spegnimento e ora, ballooning della memoria, PCI e vsock restano moduli caricati da udev. `scripts/publish.sh hyperv` crea il download dall'immagine pubblicata ([[updates#publishing]]).

## I nostri pacchetti {#packages}

Buildroot conosce centinaia di programmi. Quelli che non ha, o ha in un'altra forma, sono in {{dir:package/}}: una cartella per programma, una trentina in tutto ([[glossary#greetd|greetd]], llama-cpp-asr, sherpa-onnx, [[glossary#swaylock|swaylock]], [[glossary#baresip|baresip]] e altri). Questo capitolo spiega come si fa un pacchetto; a cosa serve ciascuno lo spiega il capitolo che lo elenca.

Un pacchetto è una piccola cartella, per esempio {{dir:package/greetd/}}:

- `Config.in`: la voce di menu (`BR2_PACKAGE_GREETD`), il suo testo di aiuto e ciò di cui ha bisogno (`depends on`, `select`).
- `greetd.mk`: la ricetta. Nomina la versione, dove prendere il sorgente (`GREETD_SITE`), la licenza, le dipendenze, e finisce con una riga che dice di che tipo di pacchetto si tratta (`generic-package`, `cargo-package`...). La ricetta può aggiungere passi, come fa `osyr-pam-home.mk` con `OSYR_PAM_HOME_BUILD_CMDS`.
- `greetd.hash`: il checksum del sorgente scaricato. Buildroot rifiuta un download che non corrisponde.
- A volte delle patch (file `0001-...patch` nella cartella del pacchetto). `llama-cpp-asr` non ne ha: costruisce solo il server, nel proprio prefisso `/opt/asr`.

Un pacchetto il cui sorgente è in questo repository usa `SITE_METHOD = local`: {{dir:package/osyr-pam-home/}} costruisce il file C nella propria cartella `src/`.

Due file fanno vedere le cartelle a Buildroot. {{file:Config.in}} elenca il `Config.in` di ogni pacchetto con una riga `source` ciascuno, e va modificato a mano quando si aggiunge un pacchetto (lo dice il suo primo commento). {{file:external.desc}} dà all'albero il suo nome, `OSYR`, da cui è fatta la variabile `BR2_EXTERNAL_OSYR_PATH`. Un pacchetto si attiva poi con una riga `BR2_PACKAGE_..=y` nel defconfig.

## external.mk: modificare i pacchetti di Buildroot {#externalmk}

{{file:external.mk}} viene letto da Buildroot dopo tutte le ricette dei pacchetti. Prima include ogni `package/*/*.mk` nostro, poi aggiunge opzioni a pacchetti che Buildroot ha già, senza copiarli. Le sue modifiche:

- **llama.cpp** (il programma che fa girare il modello) è costruito con `GGML_CPU_ALL_VARIANTS` e `GGML_BACKEND_DL`: invece di un solo programma, include una famiglia di piccole librerie, una per ogni generazione di CPU (AVX1 su un vecchio AMD, AVX-512 su un Intel nuovo). All'avvio il programma sceglie la più veloce che la CPU può eseguire. Così una build di base resta comunque veloce. Il backend Vulkan (scheda grafica) richiede il compilatore di shader `host-shaderc`, che `external.mk` ordina a sua volta. [[model-server]] spiega come il modello poi gira.
- **I checkpoint di llama-server** (v0.72.0): `LLAMA_CPP_OSYR_CHECKPOINTS`, un hook post-patch, applica
  le patch in {{dir:board/osyr/patches/llama-cpp}} (oggi una: i checkpoint di contesto di uno slot vengono scartati insieme al suo prompt) con `APPLY_PATCHES` di Buildroot, nello stesso
  modo in cui si applicano le altre cartelle di patch sotto `board/osyr/patches/`. Un llama.cpp costruito prima dell'esistenza della patch richiede `make llama-cpp-dirclean`. Ciò che la patch corregge è in
  [[model-server#saved-prompts]].
- **foot** (il terminale): `FOOT_OSYR_URL_LABELS`, un hook post-patch dello stesso tipo, applica le quattro patch di
  {{dir:board/osyr/patches/foot}}: due per le etichette di salto della modalità URL ([[desktop#small]]) e due per
  copiare e per selezionare con il mouse ([[desktop#editkeys]]). Un foot costruito prima richiede `make foot-dirclean`.
- **wmenu** (le richieste in cima allo schermo): `WMENU_OSYR_KEYMAP` applica le due patch di
  {{dir:board/osyr/patches/wmenu}}: una perché non vada in crash quando la tastiera che l'ha avviato non c'è più, una
  per i tasti di modifica ([[desktop#editkeys]]). Una compilazione più vecchia richiede `make wmenu-dirclean`.
- **bash**: `BASH_OSYR_SYSTEM_BASHRC` applica {{dir:board/osyr/patches/bash}}, che fa leggere `/etc/bash.bashrc` a ogni
  shell interattiva. Va insieme a `BR2_PACKAGE_READLINE_BRACKETED_PASTE` del defconfig; una compilazione più vecchia
  richiede `make bash-dirclean` e `make readline-dirclean`.
- **SQLite** con la ricerca a testo pieno (`-DSQLITE_ENABLE_FTS5`), di cui ha bisogno la ricerca nei documenti e che Buildroot non offre.
- **CUPS e SANE** (stampa e scansione) vengono ridotti dopo l'installazione: pagine web, backend e il demone dello scanner di rete sono cancellati, lasciando solo la stampa e la scansione senza driver.
- **Firmware** per un chip wifi viene aggiunto all'elenco di Buildroot.

## OSYR Browser: compilato a parte, fissato con l'hash {#browser}

Il browser di OSYR è **OSYR Browser**, la nostra compilazione del codice sorgente di Firefox ESR (le versioni a supporto
lungo) di Mozilla, con il nome e i disegni di OSYR. Non è associato a Mozilla né approvato da Mozilla. Buildroot non lo
compila: ha una sua ricetta, {{dir:browser-build/}}, e la build dell'immagine si limita a installare il risultato.

- **La ricetta.** {{file:browser-build/build.sh}} compila dentro un contenitore. Controlla la firma OpenPGP di Mozilla
  del sorgente con una chiave fissata, poi lo SHA-512; i compilatori scaricati sono fissati in
  `browser-build/toolchains.lock`. Le patch in {{dir:browser-build/patches}} e i file in `browser-build/branding/osyr/`
  cambiano il nome, i disegni e alcuni valori predefiniti. Il risultato è un tarball,
  `osyr-browser-<version>-<number>.tar.xz`, e un `.json` che dice da che cosa è stato compilato.
  `browser-build/README.md` ha i dettagli ed elenca dove restano marchi di Mozilla.
- **Il pacchetto.** {{file:package/osyr-browser/osyr-browser.mk}} indica la versione di Mozilla
  (`OSYR_BROWSER_MOZILLA_VERSION`, 153.9.0esr) e il nostro numero (`OSYR_BROWSER_RELEASE`, 4). Buildroot cerca i due file
  nella sua cartella di download e poi su `https://ccmai.org/osyr/releases/browser`, e li rifiuta se i loro SHA-256 non
  corrispondono a `osyr-browser.hash`. Il browser va in `/usr/lib/osyr-browser`, senza collegamenti in `/usr/bin` (lo
  avvia il lanciatore di OSYR); `release.json`, la licenza (MPL-2.0) e una nota che dice dov'è il sorgente vanno in
  `/usr/share/osyr/browser/`.
- **L'estensione di Falken.** {{file:package/osyr-browser-ext/osyr-browser-ext.mk}} impacchetta
  `package/falken-browser-ext/firefox/src` e `reader.js` in un solo XPI con
  {{file:package/falken-browser-ext/firefox/pack.py}}, gli stessi byte su qualsiasi macchina, e lo mette nella cartella
  `browser/extensions/` del browser. Non dipende dal pacchetto del browser: con una cartella per pacchetto, una dipendenza
  porterebbe con sé una copia vecchia dell'intero browser. `falken-browser-ext` non è più un pacchetto, sono solo queste
  sorgenti ([[falken-apps#firefox]]).
- **Il controllo.** Poi {{file:board/osyr/post-build.sh}} esegue {{file:scripts/check-osyr-browser.py}} (passo 8
  [[build-and-image#postbuild|dei controlli]]).

## L'overlay e le due tabelle {#overlay}

L'**overlay** è una cartella, `board/osyr/rootfs-overlay/`, copiata sopra la radice del nuovo sistema dopo l'installazione di tutti i pacchetti. Un file in `rootfs-overlay/etc/foo` diventa `/etc/foo`. Quasi ogni programma, unit, impostazione e pagina di OSYR è nell'overlay. Per questo gli altri capitoli di questa guida mostrano quei file come sono su un sistema in funzione.

Due tabelle gestiscono ciò che una copia di file non sa dire:

- {{file:board/osyr/users.txt}} elenca gli account e i gruppi dell'immagine, una riga ciascuno: nome, uid, gruppo, gid, password, cartella personale, shell, gruppi extra. Crea l'unica persona della chiavetta USB, `osyr`, con numero fisso 1000 (un numero sotto 1000 farebbe trattare l'account a logind come un account di sistema); il gruppo `osyr-people`, numero 990, a cui si unisce ogni persona del computer ([[people-and-homes]]); l'account dello schermo `osyr-greeter`, senza password, senza cartella personale e senza shell ([[login-and-session]]); e l'account del cercatore di wifi `osyr-wififind`, un account di sistema in nessun gruppo (un file di politica D-Bus gli lascia chiamare solo ciò che usa), anch'esso senza password, cartella personale né shell ([[everyday-tools#wififind]]); e `osyr-firefox`, numero 971, l'account dell'installatore del browser delle versioni da v0.69.0 a v0.76.0 (ora il browser è nell'immagine): possiede ancora `/home/.osyr/firefox`, che lo slot precedente richiede se il computer torna a esso. Nessuno è nei gruppi `audio`, `video` o `render`: la persona davanti allo schermo riceve scheda audio, fotocamera e GPU da logind.
- {{file:board/osyr/permissions.txt}} imposta proprietari e permessi. La build gira senza root, quindi non può fare `chown`; la tabella è applicata quando l'immagine viene impacchettata. Rende `unix_chkpwd` setuid (il blocco dello schermo ne ha bisogno), tiene il token di diagnostica leggibile solo dalle persone (gruppo 990), rende 0700 la cartella personale della persona della chiavetta e **toglie il setuid** ai programmi che non ne hanno bisogno (`chfn`, `chage`, `newgrp`, BusyBox stesso, `passwd`...). Ogni riga porta il suo motivo. `tests/hardening_cases.py` legge l'elenco.

{{file:board/osyr/busybox.fragment}} è la stessa idea per BusyBox, il piccolo insieme di comandi di base: attiva `chpasswd` (il programma del primo avvio imposta una password senza metterla su una riga di comando) e `tar` con `-z`, `-j` e `-J`, perché persone e modelli scrivono `tar -czf` per primo.

## post-build.sh: i controlli sulla radice finita {#postbuild}

Buildroot esegue {{file:board/osyr/post-build.sh}} quando la cartella radice è completa e prima che sia impacchettata. Fa due lavori: finisce il sistema e **ferma la build quando qualcosa non va**. I controlli esistono perché ciascuno ha scoperto un'immagine vera costruita male. Più o meno nell'ordine dello script:

1. **Fine riga e permessi.** Gli script modificati su Windows possono arrivare con fine riga CRLF, e allora la loro prima riga fallisce. Lo script toglie `\r` dai programmi `osyr`, dai file Python del pacchetto `osyr` e dal profilo della shell, e solo dopo imposta il bit di esecuzione. I programmi compilati sono saltati in questo passaggio: togliere i byte 0x0d ne ha rotto uno nelle versioni 0.54 e 0.55. Le cartelle `__pycache__` vecchie vengono cancellate. Installa anche `scripts/sign-release.sh` come `/usr/lib/osyr/sign-release.sh` ([[updates#publishing]]). Cancella anche i file del vecchio aggiornatore del browser (rimosso nella v0.77.0) che una cartella di build conservata da una versione precedente avrebbe ancora, perché l'overlay viene copiato sul target senza cancellare. Poi **ferma la compilazione se il vecchio motore del browser è ancora nella destinazione** (`cog`, `cogctl`, `WPEWebDriver`, `libcog*`, `libwpe*`, `libWPE*` o `wpe-webkit-*` sotto `/usr/bin` o `/usr/lib`). Buildroot non cancella i file di un pacchetto tolto dalla configurazione, quindi una cartella di compilazione fatta prima della v0.77.0 non si può riusare: la prima compilazione parte da una destinazione pulita (`make clean`, poi `make`).
2. **I file della shell di ogni persona.** Copia `usr/share/osyr/skel/` in `/home/osyr` (la persona della chiavetta) e in `/etc/skel` (da cui parte la cartella personale di ogni nuova persona). Si ferma se manca `/etc/skel/.bash_profile`. Vedi [[install-and-first-start]].
3. **Le varianti CPU di llama.cpp** vengono spostate in `/usr/lib/ggml`, dove il programma le cerca. Se non ne trova nessuna, avvisa che bisogna controllare `external.mk`.
4. **I modelli** (vedi [[build-and-image#models|Modelli]]). Il modello vocale viene controllato: lo script legge i nomi dei file e le somme SHA-256 fissati in `scripts/download-model.sh` e copia entrambi i file in `/usr/share/osyr/models/stt`. Se uno manca o ha la somma sbagliata, la build si ferma, perché un'immagine senza di essi non può ascoltare affatto. `OSYR_NO_STT=1` costruisce un'immagine di sviluppo senza di essi, con un avviso.
5. **SQLite ha FTS5.** Se la libreria non ha `fts5vocab`, la build si ferma.
6. **systemd è stato costruito con ACL.** Il controllo cerca ` +ACL ` nella libreria di systemd e la regola `uaccess` in `73-seat-late.rules`. Senza di essi nessuno ha audio, fotocamera o GPU. Altrimenti la build si ferma.
7. **Nessuna copia vecchia** di alcun pacchetto ricostruito: esegue `scripts/per-package-stale.py` e si ferma se fallisce.
8. **OSYR Browser è completo.** Se il browser è attivato, lo script rende di nuovo `/usr/lib/osyr-browser` uguale al pacchetto scompattato (il passo RPATH di Buildroot aveva riscritto una libreria), conservando l'XPI di Falken, ed esegue {{file:scripts/check-osyr-browser.py}}. La build si ferma se la cartella non è esattamente questo; se manca una libreria o una versione di simbolo di cui il browser ha bisogno (anche quelle che carica solo in esecuzione, per immagine, audio e video); se l'estensione, `release.json`, il file delle policy o il manifest della messaggistica nativa manca o non concorda con il resto; o se il modulo PKCS#11 della cassaforte non è configurato.
9. **/home contiene solo `osyr`.** Il `/home` del target può contenere solo la cartella della persona della chiavetta USB. Qualsiasi altra cosa è un residuo (una volta un programma di test vi scrisse una cartella estranea e finì in un'immagine), e la build si ferma nominandola. Il controllo si limita a guardare; non cancella nulla (`tests/buildchecks_cases.py`). Lo stesso controllo ferma la build davanti a una voce inattesa al livello superiore del target (una cartella estranea come un `/h` vuoto, o nascosta; è ammesso solo ciò che vi mettono Buildroot e questo albero) e davanti a qualsiasi cartella `/run/user`, perché la cartella di sessione di nessuno viene distribuita.
10. **Le cartelle dei font vengono datate adesso**, così la cache dei font di ogni persona viene riletta dopo un aggiornamento.
11. **La versione.** Legge la voce più recente di `web/changelog.html` (per esempio `v0.60.0`). Se il commit porta un tag `v*` che è un numero diverso, la build si ferma: c'è un'unica fonte di verità. Scrive la versione, il commit, la data e se l'albero era pulito (`DIRTY=`) in `/etc/osyr/build-info`, e mette il nome e la versione di OSYR in `os-release`. L'aggiornatore del codice parte da quel commit ([[updates]]).
12. **Il token di diagnostica.** Se `local/diag.token` esiste (non è in git) viene installato; se no, viene creato un file vuoto e lo script avvisa che i rapporti non si possono caricare.
13. **Audio.** Collegamenti che avviano PipeWire (il server audio) con la sessione di ogni persona, e il vecchio demone PulseAudio spento.
14. **Servizi e sicurezza.** Abilita il servizio del modello, la pulizia dei file linger, `cron`, i servizi di rete e Bluetooth; maschera il socket di stampa (trovato aperto in un test); fa puntare `/etc/resolv.conf` a systemd-resolved; scrive una regola del firewall perché solo Avahi possa inviare mDNS; rende SSH solo con chiavi e senza accesso come root, nel caso venga mai attivato (è spento); e si assicura che `sudo` legga `/etc/sudoers.d`.
15. **GRUB.** Cancella il `grub.cfg` generico di Buildroot, che confondeva la ricerca del nostro.
16. **Le opzioni del kernel.** Copia le righe `CONFIG_` del kernel costruito in `/usr/share/osyr/kernel.config`, così un aggiornamento o un ripristino della versione precedente può rifiutare un sistema il cui kernel non sa aprire le cartelle personali cifrate ([[updates]]).
17. **GRUB per il disco interno.** Con `grub-mkimage` costruisce un secondo GRUB, per BIOS e per UEFI, che cerca `/osyr/grub/grub.cfg` invece del `/boot/grub/grub.cfg` della chiavetta USB. Finiscono in `/usr/lib/osyr/boot`, e `osyr-install` li copia sul disco. Con una chiavetta e un disco installato collegati insieme, ciascuno avvia il proprio sistema. Vedi [[boot-and-slots]] e [[install-and-first-start]].

## Modelli scaricati durante la build {#models}

Un computer senza rete deve avere comunque un assistente, quindi i modelli sono **dentro l'immagine**. Sono troppo grandi per git (`.gitignore` li esclude), quindi vivono nella cartella {{dir:models/}}, dove è tracciato solo un `.gitkeep`.

{{file:scripts/download-model.sh}} (`make model`) la riempie:

- il modello linguistico, Qwen3.5-4B in Q4_K_M, e il suo file di visione, salvato come `Qwen3.5-4B-mmproj-F16.gguf`, da Hugging Face;
- il modello di riconoscimento vocale, Cohere Transcribe 2.0 Nano: il decodificatore (Q4_K_M, 54 MB) e il codificatore audio (`mmproj-...Q8_0.gguf`, 383 MB) in `stt/`, fissati a un solo commit del repository ggml-org e controllati con SHA-256;
- il modello di embedding per la ricerca nei documenti (`embed/granite-embedding-107m-multilingual-Q8_0.gguf`);
- una voce Piper per ciascuna delle sette lingue, in `piper/<language>/`, scelte con licenze che permettono qualunque uso.

La sua funzione `get` salta un file già presente, riprende con `curl -C -` e, quando ha un checksum (`sha256`), cancella il download se non corrisponde. Le voci Piper portano i loro checksum nell'elenco `PIPER_VOICES`.

L'immagine include **un solo** modello per l'agente: quello che `etc/osyr/llama.conf` nomina in `MODEL=` e `MMPROJ=`. A questo commit è il `Qwen3.5-4B-osyr-p5-Q4_K_M.gguf` rifinito, che `make model` non scarica (viene dalle sessioni di addestramento). Se il modello nominato non è in `models/`, `post-build.sh` copia i file `.gguf` che trova e stampa un avviso, e il servizio del modello ne sceglie uno da solo. Il modello dell'agente è la parte più grande dell'immagine. Vedi [[model-server]].

## Copie vecchie nelle cartelle per pacchetto {#stale}

Con una cartella per pacchetto, ogni pacchetto si costruisce in una copia delle sue dipendenze. Quando Buildroot ricostruisce una libreria, rinnova la cartella della libreria stessa, ma ogni pacchetto che ne dipende tiene la copia **vecchia**. Alla fine Buildroot unisce tutte le cartelle nella radice finale, in ordine alfabetico, quindi può vincere la copia vecchia dell'ultimo pacchetto. È successo: SQLite senza FTS5 è uscito in due versioni; e systemd è stato ricostruito con il supporto ACL, ma l'immagine ha preso la vecchia copia che altri 59 pacchetti tenevano ancora, così l'immagine di prova non aveva né microfono né fotocamera.

{{file:scripts/per-package-stale.py}} lo scopre. Legge l'elenco dei file installati di ogni pacchetto e, per ogni file che è stato installato da un solo pacchetto, lo confronta con la copia nella cartella di ogni altro pacchetto. Un file diverso, o una cosa di tipo diverso, è vecchio. Stampa ognuno ed esce con 1. Con `--fix` sostituisce il file vecchio con quello del proprietario (come file nuovo: le cartelle condividono i file con hard link, e scrivere attraverso uno cambierebbe gli altri). Non scrive mai attraverso un link che porta fuori dalla cartella. Controlla solo la destinazione (target), perché solo la destinazione arriva nell'immagine. Dopo `--fix`, esegui di nuovo `make`.

## Liberare spazio su disco {#guard}

Una build completa usa circa 80 GB, e il disco una volta si è riempito a metà di una build. {{file:scripts/disk-guard.sh}} gira prima di ogni `make`:

1. Cancella ciò che si può rifare e non serve più: le cartelle di build di pacchetti scomparsi o che hanno cambiato versione (trovate con `show-info` di Buildroot), le immagini più vecchie in `build/` che non sono né quella pubblicata né quella attuale, le copie delle versioni precedenti tranne l'ultima, le vecchie copie del sito web tranne le ultime tre, e le cartelle di lavoro di una conversione VirtualBox interrotta.
2. Richiede spazio libero: `OSYR_MIN_FREE_GB`, 30 GB quando `build/output/build` esiste, 100 GB per una build da zero. Se ce n'è meno, la build non parte e lo script elenca gli elementi più grandi.

`make prune` esegue solo il passo 1.

## La build settimanale {#weekly}

*Novità della v0.72.0: script del progetto; nulla nell'immagine ne dipende.* Due
programmi girano sul server di build, come unit utente dell'account di build (le unit sono in {{dir:scripts/weekly/}}; nulla
le installa, `docs/WEEKLY-BUILD.md` dice come attivarle e disattivarle). Non fanno parte dell'immagine. Il
progetto è in quel documento; questa è la mappa del codice.

- {{file:scripts/weekly-review.py}} gira ogni giorno alle 06:00 (`osyr-weekly-review.timer`). Per ogni pacchetto dell'immagine
  e per ciò che OSYR fissa fuori da Buildroot (Buildroot stesso, il kernel, OSYR Browser, i modelli) ricava
  la versione dal `make show-info` di Buildroot stesso in una cartella temporanea, la versione più recente a monte e i CVE noti,
  e scrive `review.json` e `review.txt` in `~/.local/state/osyr-weekly`. Legge soltanto l'albero. Con
  `--mail-on-change` manda una email solo quando qualcosa di nuovo richiede attenzione.
- {{file:scripts/weekly-build.py}} gira la domenica alle 23:00 (`osyr-weekly-build.timer`). Applica da solo solo gli
  aggiornamenti **sicuri**: una point release di Buildroot della stessa serie il cui tag git firmato si verifica con le chiavi elencate in
  {{file:scripts/weekly/trusted-signers.txt}} e il cui nuovo albero non cambia nessuna opzione, pacchetto, licenza o hash su cui contiamo,
  e un livello di patch del kernel il cui sha256 proviene dall'elenco firmato di kernel.org. Tutto il resto è solo segnalato come
  "serve una persona". Lavora su un ramo `weekly-YYYYMMDD`, costruisce, avvia l'immagine in QEMU e manda il rapporto per email.
  Se qualcosa fallisce riporta la cartella all'ultimo commit buono. Non pubblica, firma, invia o unisce mai.
- **OSYR Browser** è il terzo tipo di aggiornamento sicuro: una versione ESR più nuova con lo stesso numero principale,
  oppure una modifica in `browser-build/`. Il lavoro della domenica lo compila per primo, in un contenitore senza root
  ({{file:scripts/weekly/osyr-weekly-browser.service}}), poi registra la nuova versione e i suoi SHA-256 in
  `package/osyr-browser/`. Una nuova serie principale, o una versione che manca in `toolchains.lock`, aspetta una persona.
  Quando il browser non si può compilare, l'immagine tiene quello precedente e il rapporto lo dice.
- {{file:scripts/weekly-guard.py}} è il piccolo pezzo che il resto del repository chiama: dice se la build settimanale
  occupa la cartella di build (un blocco nella cartella di stato, e il file `build/WEEKLY-BUILD-RUNNING`, che resta quando una
  esecuzione muore). `scripts/publish.sh` lo chiama per `img`, `vbox` e `hyperv` ([[updates#publishing]]) e `tests/run.py`
  per `vm`, `install` e `all` ([[tests-and-bench#qemu]]); entrambi si fermano con il motivo quando esce con 1. Il controllo di avvio
  della build settimanale passa il token dell'esecuzione (`OSYR_WEEKLY_TOKEN`), che il segno porta con sé.

:::why
Una build da zero richiede ore e riscrive `build/output`, la cartella che usano anche lo script di pubblicazione e i test
dell'immagine. Un blocco e un segno visibile fanno di "nessun altro usa la cartella nel frattempo" una regola del codice, non
un'abitudine, e un'esecuzione morta lascia il segno, così la cartella non è considerata affidabile finché una persona non l'ha guardata.
:::

## post-image.sh e genimage: l'immagine {#image}

Alla fine Buildroot ha il file radice ext4 (`rootfs.ext4`) ed esegue {{file:board/osyr/post-image.sh}}. Prepara la partizione di avvio, poi chiama lo strumento `genimage` di Buildroot con {{file:board/osyr/genimage.cfg}}:

- La partizione di avvio contiene il GRUB di Buildroot per UEFI, il kernel `bzImage` e il `grub.cfg` di OSYR con `@ROOT@` sostituito da `PARTUUID=a105a105-02` (la firma del disco più la partizione 2). Il `grub.cfg` è scritto in **due posti**, `/boot/grub/` per il BIOS e `/EFI/BOOT/` per l'UEFI: con solo quello di Buildroot, l'UEFI dava uno schermo nero.
- `genimage.cfg` fa un'unica immagine del disco che parte sia da BIOS sia da UEFI (ibrida): il primo settore di GRUB (solo i suoi primi 440 byte, così la firma del disco e la tabella delle partizioni non vengono toccate), poi il core di GRUB nello spazio prima della prima partizione, una partizione FAT da 64 MB `OSYR_EFI` (tipo 0xEF) a 1 MB, e la radice ext4 come partizione 2.

Il risultato è `build/output/images/osyr.img`. Cosa fa `grub.cfg` all'avvio è in [[boot-and-slots]]. Pubblicare l'immagine e firmarla è un altro lavoro ([[updates]]); così come l'appliance VirtualBox, che crea `scripts/publish.sh`.

:::why
Tutto ciò che si può controllare durante la build viene controllato lì, e la build si ferma. Un'immagine sbagliata in modo silenzioso (niente ricerca a testo pieno, niente audio, una vecchia copia di una libreria) costa molto di più da trovare su un computer che da rifiutare qui. La maggior parte dei controlli di `post-build.sh` porta un commento con il guasto che li ha causati.
:::
