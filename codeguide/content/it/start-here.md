---
id: start-here
title: Da qui si parte: OSYR in una pagina
summary: Di cosa è fatto OSYR, come i pezzi si appoggiano uno sull'altro, dove vive ciascuno nel repository e come leggere il resto di questa guida.
commit: c938481d
---

## Cos'è OSYR {#what}

OSYR è un sistema operativo per computer comuni, con un assistente di intelligenza artificiale che gira **sul computer stesso**, sul suo processore, anche senza Internet. Parli o scrivi all'assistente e lui fa le cose al computer al posto tuo: collegarsi al wifi, scrivere una nota, trovare un documento, fare una chiamata, aggiornare il sistema.

Non è un programma installato sopra un altro sistema. L'intero sistema è costruito dal codice sorgente con **Buildroot**, uno strumento che compila un kernel Linux e un insieme scelto di programmi in un'unica immagine del disco. Quell'immagine è la stessa su una chiavetta USB, in una macchina virtuale e nelle macchine di prova.

Questa guida spiega il **codice**: cosa fa ogni pezzo, perché c'è e quali file aprire. Parte dal presupposto che tu sappia eseguire comandi in un terminale, non che tu conosca questo codice. Ogni capitolo è stato controllato sul codice di un solo commit, scritto in fondo al capitolo.

## La mappa {#map}

Ogni riquadro è un capitolo. Leggila dal basso verso l'alto: ogni livello gira su quelli sotto.

:::map
Ciò che usi | desktop, falken-apps, voice, voice-anywhere, calls, sync-and-sharing, everyday-tools, the-box
L'assistente | assistant, guards, model-server
L'unica interfaccia del sistema | osyr-cli
Chi è alla tastiera | login-and-session, people-and-homes
Tenerlo aggiornato e sicuro | updates, security-hardening, diagnostics
L'avvio del computer | boot-and-slots, install-and-first-start
Dove viene fatto e controllato | build-and-image, tests-and-bench
Il computer | "processore, memoria, disco", "schermo, tastiera, audio, fotocamera", "rete"
:::

In parole, dal basso:

- **L'immagine** viene costruita su un server di build a partire da questo repository ([[build-and-image]]) e controllata da test e da un benchmark ([[tests-and-bench]]).
- **Il disco** ha due copie del sistema, lo slot A e lo slot B, e una `/home` separata. [[glossary#grub|GRUB]] avvia uno slot; una nuova versione va nell'altro, così un aggiornamento sbagliato si può sempre annullare ([[boot-and-slots]], [[updates]]). L'installazione su disco e il primo avvio sono in [[install-and-first-start]].
- **Le persone** accedono da una schermata di accesso; la cartella personale di ciascuna è cifrata con la sua chiave ([[login-and-session]], [[people-and-homes]]).
- **Il comando `osyr`** è l'unica porta d'ingresso al sistema, sia per la persona sia per l'assistente: ogni azione è `osyr <spazio> <comando>` e ogni risposta è un breve JSON con un codice stabile ([[osyr-cli]]).
- **L'assistente** è un ciclo attorno a un modello linguistico: legge le tue parole, il modello sceglie uno strumento, un codice fisso decide se quello può partire o deve prima chiederti il permesso, e il risultato torna al modello ([[assistant]], [[guards]]). Il modello gira in un server separato, dietro una guardia ([[model-server]]).
- **Ciò che usi** sta in cima: il desktop [[glossary#sway|sway]], le applicazioni Falken (Note, Agenda, Posta...), il browser web (OSYR Browser, la compilazione di OSYR del codice di Firefox), la voce (anche da qualsiasi finestra, [[voice-anywhere]]), le chiamate, la sincronizzazione e i tanti comandi di ogni giorno. I programmi che OSYR non include vanno in un container, il box ([[the-box]]).
- **Tra una versione e l'altra**, un'attività pianificata sul server di build rivede ogni pacchetto dell'immagine e, la domenica sera,
  costruisce gli aggiornamenti sicuri della base e avvia il risultato; non pubblica mai ([[build-and-image#weekly]]; script del progetto, non nell'immagine).

## Sei regole dietro ogni decisione {#principles}

Vengono da `docs/ARCHITECTURE.md`. Quando del codice sembra strano, di solito il motivo è una di queste.

1. **Comanda il modello piccolo.** Tutto è progettato perché un modello piccolo (4 miliardi di parametri) che gira sul processore di un computer lo faccia bene. Ciò che richiede un modello grande è un extra.
2. **Il sistema parla in dati strutturati.** L'assistente lavora tramite `osyr ... --json`, mai leggendo il testo libero degli strumenti Linux, dove i modelli piccoli sbagliano di più.
3. **La conoscenza sta nei pesi e nella documentazione, non nel prompt.** Le istruzioni fisse date al modello sono tenute brevi; i dettagli si cercano con uno strumento (`osyr doc`, il `--help` di un comando).
4. **La sicurezza sta nel sistema.** Un sistema in sola lettura, gli slot A/B, le domande e i blocchi sono imposti dal codice, non chiesti gentilmente al modello.
5. **Tutto è verificabile.** Ogni funzione arriva con casi di prova e un controllo dello stato finale. Quelli sono anche il benchmark e i dati di addestramento.
6. **Un'unica immagine, ovunque.** Il computer, [[glossary#qemu|QEMU]] e le macchine di addestramento usano la stessa identica immagine.

## Dove sono le cose nel repository {#layout}

| Percorso | Cosa c'è |
| --- | --- |
| `configs/osyr_x86_64_defconfig` | l'elenco di Buildroot di ciò che entra nell'immagine |
| `package/` | i nostri pacchetti Buildroot: programmi che Buildroot non ha (greetd, llama-cpp-asr, gli strumenti delle chiamate...) |
| `browser-build/` | la ricetta che compila OSYR Browser dal codice di Firefox, a parte rispetto a Buildroot |
| `board/osyr/` | le impostazioni del kernel, GRUB, la struttura del disco e gli script eseguiti dopo la build |
| `board/osyr/rootfs-overlay/` | **tutto ciò che OSYR aggiunge al sistema**: il comando `osyr`, l'assistente, i servizi, le impostazioni |
| `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/` | il pacchetto Python dietro il comando `osyr`; qui sta la maggior parte della logica |
| `board/osyr/rootfs-overlay/usr/lib/falken/` | le applicazioni Falken |
| `sfu/` | il ripetitore delle chiamate di gruppo, in Go, che gira sul server |
| `scripts/` | pubblicazione, firma, i server delle chiamate e della sincronizzazione, le anteprime |
| `tests/` | i test (`make test`), con sostituti di hardware e servizi in `tests/doubles/` |
| `bench/`, `sandbox/` | il benchmark dell'assistente e la sua sessione di prova usa e getta |
| `docs/` | piani e decisioni; `ARCHITECTURE.md` e `SECURITY.md` sono i principali |
| `web/` | il sito web su ccmai.org/osyr |

:::note
**Come sono scritti i percorsi in questa guida.** Un file dell'overlay è mostrato come si trova su un OSYR in funzione: `/usr/lib/osyr/osyr/cli.py` è `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py` nel repository (punta il mouse su un link per vedere il percorso completo). Ogni nome di file è un link al file su GitHub. Gli altri percorsi, come `scripts/publish.sh`, sono relativi alla radice del repository.
:::

## Parole che incontrerai ovunque {#words}

- **Slot**: una delle due copie del sistema sul disco (A o B).
- **Spazio**: la prima parola dopo `osyr`, un gruppo di comandi (`osyr net`, `osyr box`, `osyr people`).
- **Strumento**: qualcosa che il modello può chiedere di eseguire: il comando `osyr`, la shell, una capacità di un'applicazione Falken.
- **Guardia**: codice fisso che decide se la chiamata di uno strumento parte, ti chiede il permesso o viene rifiutata.
- **Fornitore**: dove gira il modello: il modello locale, o un server remoto che hai aggiunto.
- **Persona**, **amministratore**: un account del computer; un amministratore può aggiungere persone e aggiornare il sistema.

Le altre sono nel [[glossary]].

## Come leggere questa guida {#how}

- **I pezzi** spiegano una parte ciascuno: perché esiste, come funziona e quali sono i suoi file. Leggi quelli che ti servono.
- **Cosa succede quando…** segue un evento attraverso più pezzi, passo per passo, nominando il programma e il file che agisce a ogni passo. Un buon primo esempio: [[when-you-log-in]].
- **Riferimento**: ogni comando `osyr` con il codice che lo realizza ([[commands]]) e il [[glossary]].

La guida non sostituisce mai il codice: quando non concordano, ha ragione il codice e il capitolo è invecchiato (la data del suo controllo è in fondo a ogni pagina).
