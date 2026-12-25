---
id: commands
title: Tutti i comandi osyr
summary: L'elenco completo dei comandi osyr, letto dal parser della riga di comando quando è stata costruita questa guida, con il file che implementa ciascuno e il capitolo che lo spiega.
commit: 4d608411
---

Questo elenco non è scritto a mano: il costruttore della guida chiede al parser del comando `osyr` ogni comando e
sottocomando ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}}), quindi è sempre completo per
il codice da cui è stato costruito. Ogni spazio si registra dal proprio modulo (una funzione `register`); la colonna "Code"
è il modulo la cui funzione esegue il comando. I testi di aiuto sono quelli del parser stesso, in inglese.

I passi segnati come interni vengono eseguiti dal sistema stesso (all'avvio, dal desktop) e sono nascosti all'aiuto dell'assistente; `ui restore` è solo tuo, e l'assistente non ce l'ha.
Come funziona la riga di comando è spiegato in [[osyr-cli]].

## Come leggere l'elenco {#read}

Ogni spazio (la prima parola dopo `osyr`) ha una tabella propria. I sottocomandi sono rientrati sotto il loro genitore. Le colonne:

- **Command**: ciò che digiti dopo `osyr`. Ogni comando accetta anche `--json`, in qualunque posizione, e risponde con gli stessi
  cinque campi ([[osyr-cli#result]]).
- **What it does**: il testo di aiuto del parser, in inglese qualunque sia la lingua della pagina.
- **Code**: il file la cui funzione esegue il comando (per uno spazio con molte parti, il modulo da cui vengono la maggior parte
  di esse).
- **Chapter**: il capitolo di questa guida che lo spiega. Dove è vuoto, nessun capitolo rivendica ancora quel comando.

## Cosa non è nell'elenco {#not}

- **Applicazioni Falken.** Comandi come `osyr notes ...` sono dichiarati da ogni applicazione, non dal parser, quindi
  il costruttore li elenca a parte, dopo gli spazi, con la descrizione di ogni applicazione ([[falken-apps]]).
- **Opzioni nascoste.** Le opzioni che portano un segreto o saltano una domanda (`--confirm`, `--yes`, `--password`...) sono
  lasciate fuori di proposito dall'aiuto dell'assistente ([[osyr-cli#help]]).
- **Altri programmi.** Molti programmi si chiamano `osyr-something` (`osyr-chat`, `osyr-diag`, `osyr-install`). Sono
  programmi a sé, non parti del comando `osyr`, e sono spiegati nei capitoli delle loro aree.

:::commands
:::
