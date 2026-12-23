---
id: security-hardening
title: Rafforzamento e osyr security status
short: Rafforzamento e stato
summary: Le protezioni del sistema stesso (firewall, impostazioni del kernel, regole sudo, programmi setuid, cartelle private) e il controllo di sola lettura che dice quali reggono.
commit: 9db4fdde
---

## Perché esiste questo pezzo {#why}

Un computer con un assistente locale che esegue comandi, più persone che lo condividono, e una rete in un bar: ognuna di queste cose
è un modo in cui qualcosa può andare storto. Questo capitolo parla delle protezioni del **sistema stesso**, quelle che ci sono
chiunque usi il computer, e del comando che le controlla.

Due compiti, tenuti separati di proposito:

1. **Impostare le protezioni.** Semplici file di configurazione nell'immagine: un firewall, impostazioni del kernel, regole per `sudo`, un
   elenco chiuso di programmi che possono girare con diritti in più, regole di accesso per il microfono e la fotocamera.
2. **Dire quali reggono.** `osyr security status` legge il computer in funzione e riporta un punteggio e ciò che fallisce. Non
   cambia nulla, non chiede nulla, e non manda mai nulla all'esterno.

Ciò che protegge l'assistente (cosa può eseguire, quando ti chiede) è un altro capitolo: [[guards]]. Ciò che protegge i file di una
persona è [[people-and-homes]]. Questo capitolo è il pavimento sotto entrambi.

## Il firewall {#firewall}

{{file:board/osyr/rootfs-overlay/etc/nftables.conf}} è l'insieme di regole di **nftables**, il filtro dei pacchetti di Linux. Viene
caricato da {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firewall.service}}, che parte prima della rete
(`Before=network-pre.target`, nessuna dipendenza predefinita), così non c'è mai un momento con tutto aperto. L'unità è
abilitata nell'elenco dei preset dell'immagine.

Le regole, in parole semplici:

- Tutto può andare **fuori** (`chain output`, policy accept).
- Per ciò che arriva **dentro**, la policy è **drop** (`chain input`). Entrano: il loopback del computer stesso, le risposte a connessioni
  aperte da qui (`ct state established,related`), alcuni tipi di ICMP (i tipi di errore, e il ping lentamente:
  5 al secondo), la neighbour discovery di IPv6, gli annunci dei router e le richieste di ascolto multicast (IPv6 non funziona
  senza), le risposte del server DHCP, e le risposte di stampanti e scanner a mDNS. I pacchetti con uno stato di connessione
  non valido vengono scartati.
- L'**inoltro** tra reti viene scartato (`chain forward`).
- Un'altra porta, **`share4`**: un insieme di coppie (sottorete di casa, porta) con un timeout. `osyr share` apre una porta verso la
  rete di casa mentre gira, tramite un piccolo programma root, e il kernel la chiude da solo quando il tempo scade
  ([[sync-and-sharing]]).

La tabella si chiama `inet osyr`; il file comincia con `destroy table inet osyr` e la ricrea, così ricaricare non
tocca mai le regole di altri programmi (container, una VPN). Per aprire qualcosa in locale, una persona mette un file `*.nft` in
`/etc/nftables.d/` (vedi {{file:board/osyr/rootfs-overlay/etc/nftables.d/README}}) ed esegue
`sudo systemctl reload osyr-firewall`. L'unità usa solo poche opzioni di sandbox (`NoNewPrivileges` e simili) e
dice perché: un errore in questa unità è un computer senza firewall.

:::note
Le chiamate non hanno bisogno di nulla di aperto qui: il fornitore del telefono invia le chiamate in arrivo lungo la connessione che OSYR ha aperto per prima, e
quella è una risposta, che il firewall lascia entrare ([[calls]]).
:::

## Impostazioni del kernel e della rete {#sysctl}

{{file:board/osyr/rootfs-overlay/etc/sysctl.d/80-osyr-hardening.conf}} viene letto all'avvio da `systemd-sysctl`. Ogni riga
ha un commento che dice quanto costa e cosa impedisce. I gruppi:

| Gruppo | Esempi | Cosa impedisce |
| --- | --- | --- |
| ciò che il kernel dice ai programmi | `kernel.kptr_restrict`, `dmesg_restrict`, `perf_event_paranoid` | che un programma della persona venga a sapere indirizzi o log del kernel |
| programma contro programma | `kernel.yama.ptrace_scope = 1`, `fs.suid_dumpable = 0`, `fs.protected_*` | leggere la memoria di un altro programma, scaricare la memoria dei programmi privilegiati, trucchi con link e file in `/tmp` |
| caricare codice nel kernel | `unprivileged_bpf_disabled`, `kexec_load_disabled`, `sysrq = 0` | che un programma carichi il proprio codice nel kernel, un altro kernel, il tasto SysRq |
| rete | `accept_redirects = 0`, `send_redirects = 0`, `use_tempaddr = 2`, `ping_group_range` | un router che dirige i pacchetti di questo computer; un indirizzo IPv6 stabile che segue la persona; e fa funzionare `ping` senza un programma setuid |

Ogni chiave esiste nel kernel dell'immagine (un test legge il `.config` del kernel), quindi nessuna ha un `-` davanti: una chiave mancante
deve vedersi all'avvio, non essere ignorata. I namespace utente **non** sono spenti di proposito: il box ([[the-box]]) ne ha bisogno.

## Diritti da amministratore: sudo {#sudo}

In OSYR una persona che è amministratore è membro del gruppo `wheel`. I file in
{{dir:board/osyr/rootfs-overlay/etc/sudoers.d/}} decidono cosa `sudo` le lascia fare:

- `00-osyr-defaults`: le impostazioni di `sudo` stesso, scritte per esteso così non dipendono dal pacchetto. Un `secure_path` fisso,
  `env_reset`, `use_pty`, e una password ricordata per un solo terminale e al massimo 5 minuti (`timestamp_type=tty`,
  `timestamp_timeout=5`).
- `wheel`: `%wheel ALL=(ALL:ALL) ALL`. Un amministratore può fare qualunque cosa, **con la sua password**.
- `zz-osyr-*`: pochi comandi esatti che **non richiedono password**, per gruppo e mai per nome di persona. Ordinano dopo
  `wheel` di proposito, perché `sudo` applica l'ultima regola che corrisponde, e quella di `wheel` vincerebbe su di loro.

| File | Chi | Il comando, nient'altro |
| --- | --- | --- |
| `zz-osyr-cron` | tutti (`%osyr-people`) | `osyr-crontab`, il crontab della persona stessa |
| `zz-osyr-disk` | tutti | `osyr-automount eject *`, un disco montato per loro |
| `zz-osyr-firewall` | tutti | `nft list ruleset`, che legge soltanto |
| `zz-osyr-power` | tutti | `systemctl suspend`, quando la batteria si esaurisce |
| `zz-osyr-share` | tutti | `osyr-share-port open *` e `close *` |
| `zz-osyr-homekey` | tutti | `osyr-homekey passwd`, `recovery`, `status`: la password e la frase della persona stessa ([[people-and-homes]]) |
| `zz-osyr-firefox` | tutti | `systemctl start --no-block osyr-firefox-update@person.service`: installa o aggiorna l'altro browser, con il suo account ([[the-box#other-browser]]) |
| `zz-osyr-settings` | tutti, e `wheel` | `osyr-settings-root` con una prima parola fissa (sotto) |

{{file:board/osyr/rootfs-overlay/etc/pam.d/sudo}} è la copia propria di OSYR del file [[glossary#pam|PAM]] di sudo, senza l'opzione che
accetta una password vuota, e senza la riga della chiave della cartella personale: digitare una password per `sudo` non deve mai aprire la cartella di nessuno. La sua
riga `pam_wheel.so use_uid` significa che solo un membro di `wheel` (o root) può superare il controllo della password di `sudo`; le
regole senza password qui sopra saltano quel controllo.

### L'aiutante root per le impostazioni {#settings-root}

`osyr-settings-root` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root}}) è un piccolo programma che
le persone possono eseguire come root tramite `sudo` senza password, e solo con questi argomenti:

| Parola | Chi | Cosa |
| --- | --- | --- |
| `timezone AREA/CITY` | una persona o un amministratore | fa puntare `/etc/localtime` a una zona del tzdata dell'immagine |
| `lid suspend\|lock\|ignore` | una persona o un amministratore | cosa fa chiudere il coperchio con la corrente collegata (a batteria sospende sempre) |
| `power battery\|auto` | una persona o un amministratore | il profilo di alimentazione adesso |
| `bt-reset` | una persona o un amministratore | riporta un adattatore Bluetooth sparito dopo la sospensione (`osyr bt reset`, [[everyday-tools#net-bt]]): esegue `osyr-bt-recover reset` e passa la sua unica riga di JSON; nessuna parola di chi chiama arriva a quel programma |
| `login-look THEME ACCENT LANG KEYBOARD` | solo la chiamata di un amministratore; altrimenti non fa nulla e lo dice | la copia dell'aspetto per la schermata di accesso |
| `llama-threads N\|default` | un amministratore | i thread per il modello locale |
| `power-limit WATTS\|default` | un amministratore | il limite di potenza sostenuta del processore con l'alimentatore collegato: da 1 a 3 cifre ASCII o `default`; esegue `osyr sys power limit-apply --set`, che controlla i limiti, salva e applica ([[diagnostics#power-limit]]) |
| `background pause\|resume` | un amministratore | il controllo giornaliero degli aggiornamenti in pausa per al massimo 24 ore |

La regola sudoers **non è mai l'unico lucchetto**. L'aiutante controlla di nuovo chi chiama da `SUDO_UID` e dai file degli account
(`caller`; un nome dato come argomento non è mai considerato affidabile), controlla ogni parola (una zona deve essere un vero file compilato dentro
la cartella tzdata, mai un link che ne esce), e stampa una riga di JSON. È il motivo per cui una persona può cambiare il fuso
orario senza essere amministratore, e una persona non può cambiare i thread del modello né il limite di potenza del processore.

Il controllo `admin.passwordless_rules` ([[security-hardening#status]] più sotto) contiene le stesse regole, parola
per parola, in `PEOPLE_RULES` e `WHEEL_RULES` di `secchecks.py`: una regola aggiunta a `zz-osyr-settings` va aggiunta
anche lì, altrimenti il controllo fallisce. La v0.73.0 ha aggiunto `bt-reset` al primo elenco e `power-limit` al
secondo.

### Quanto spesso chiede l'assistente {#sudo-password}

{{file:board/osyr/rootfs-overlay/etc/osyr/security.conf}} ha una sola riga, `SUDO_PASSWORD`: `always`, `task` o `minutes`
(il valore predefinito: una volta, poi non più per 5 minuti). È quanto spesso i comandi da amministratore dell'*assistente* chiedono la
password. Si cambia con `osyr sys sudo`, che chiede prima la password, così l'assistente non può indebolire il proprio
limite ([[guards]]).

L'impostazione governa gli strumenti dell'assistente che scrivono o modificano file. Un comando di **shell** da amministratore chiede sempre di nuovo la password, qualunque sia il valore: quando finisce, tutto ciò che ha lasciato in esecuzione viene fermato e `sudo -k` fa dimenticare la password a sudo ([[guards#fence]]).

## Programmi con diritti in più {#setuid}

Un programma con un bit **setuid** o **setgid** gira con i diritti del suo proprietario, chiunque lo avvii. È così che funziona `sudo`,
ed è anche così che funzionano molti attacchi. Quindi l'elenco è chiuso:
{{file:board/osyr/rootfs-overlay/usr/share/osyr/privileged-programs.txt}} nomina i pochi che l'immagine ha:
`newuidmap` e `newgidmap` (per i container [[glossary#rootless|rootless]]), `sudo`, l'aiutante di avvio di D-Bus e `unix_chkpwd` di PAM. Il file
dice quali hanno perso il bit e quando (`passwd`, per esempio, nella v0.60.0: la password di una persona è anche la chiave della sua cartella personale,
quindi solo `osyr-homekey` la cambia). Una nuova riga richiede una ragione scritta. Tre cose confrontano l'elenco con la realtà: un
test dell'immagine costruita, un test sull'immagine avviata, e il controllo `admin.privileged_programs` sul computer
in funzione.

## Dispositivi e piccoli file {#devices}

- {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/71-osyr-uaccess.rules}} marca i dispositivi audio, della fotocamera e grafici
  `uaccess`: [[glossary#logind|logind]] dà accesso alla persona la cui sessione è attiva sullo schermo e lo toglie quando quella
  sessione non è quella attiva. Quindi le persone **non** vengono messe nei gruppi `audio`, `video` o `render`, e una persona che
  ha fatto la disconnessione, o è bloccata dietro la sessione di un'altra, non può aprire il microfono né la fotocamera.
- {{file:board/osyr/rootfs-overlay/etc/pam.d/sshd}} è il file SSH di [[glossary#buildroot|Buildroot]] con una modifica: niente `nullok`, così un account
  con una password vuota non può accedere via SSH.
- {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-avahi.conf}} permette a chiunque di *cercare* stampanti e scanner
  tramite Avahi, ma solo root può *pubblicare* un servizio: un programma della persona non può annunciare nulla sulla rete
  locale.

## Cartelle che i programmi chiudono {#folders}

**Cartelle proprie.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ownfolders.py}} conosce le cartelle proprie di OSYR e di Falken
in una cartella personale (`FOLDERS`, come `.config/osyr`). `makedirs` dà modo 0700 a ogni cartella che crea (`os.makedirs` di Python
dà il modo solo all'ultima). `close` gira come root da `osyr-getty` a ogni avvio e chiude quelle
che una versione precedente ha lasciato aperte. Apre ogni cartella per nome dalla cartella personale aperta, senza mai seguire un link, e cambia
il modo attraverso la cartella aperta: un link messo al suo posto non può mandare root da un'altra parte. La cartella personale stessa è già
0700, quindi questo è un secondo lucchetto.

**Chi è alla tastiera.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/seat.py}} risponde a "chi è la persona davanti
allo schermo?" per i servizi che girano come root senza nessuno a cui chiedere. `active_person` chiede a logind la sessione locale attiva su
`seat0` e restituisce la persona, o niente se nessuno ha fatto l'accesso o c'è solo la schermata di accesso. `is_admin` e
`in_group` leggono i file degli account. Non guarda mai dentro una cartella personale. L'avviso di aggiornamento lo usa ([[updates]]: un aggiornamento è
affare degli amministratori) e lo usa anche chi monta i dischi.

## osyr security status {#status}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secstatus.py#status}} è il comando. `secchecks.py` è l'elenco.

```sh
osyr security status            # a score for each category, and what fails
osyr security status network    # one category
osyr security status --all      # what passes too
osyr security list              # every check and the value it expects; reads nothing
```

### Un unico elenco chiuso di controlli {#checks}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secchecks.py#check}} è un decoratore. Ogni controllo ha un id con la sua
categoria (`kernel.ptrace_scope`), un titolo, il valore che si aspetta, una frase di rimedio, e una **sonda**: una piccola funzione che
legge una cosa e risponde `(state, found)`. Ci sono 62 controlli in sette categorie (`CATEGORIES`):

| Categoria | Controlli | Esempi |
| --- | --- | --- |
| boot | 11 | cartella personale cifrata, cifratura del disco robusta, nessun modo di aggirare l'accesso dalla riga di comando del kernel, nessuno swap su disco |
| kernel | 12 | la maggior parte delle impostazioni del file sysctl qui sopra, disposizione della memoria casuale (ASLR), moduli del kernel firmati |
| network | 8 | firewall in funzione, policy di input e forward drop, niente in ascolto, redirect spenti |
| login | 16 | nessuna password di fabbrica, blocco dopo password sbagliate, nessuna password vuota, SSH spento o solo con chiavi, la cartella personale di ogni persona cifrata e chiusa |
| admin | 6 | impostazioni di sudo fisse, solo i comandi forniti senza password, root bloccato, solo i programmi setuid elencati |
| updates | 4 | chiavi di firma protette, solo https, non in modalità di prova, file di sistema di root e chiusi |
| assistant | 5 | il modello ascolta solo su questo computer e si raggiunge solo attraverso la sua guardia |

Una sonda risponde con uno di quattro stati: `pass`, `fail`, `unknown` (non si è potuto leggere: "needs sudo", o il nome di un'eccezione)
e `na` (non si applica: niente UEFI, nessun registro di installazione sulla chiavetta USB, niente SSH). **Una sonda non solleva mai un'eccezione fuori da
`run`**: un'eccezione diventa `unknown`, e le altre girano comunque. Quattro controlli (Secure Boot, un sistema in sola lettura, il lockdown
del kernel, i moduli firmati) sono `ships=False`: previsti in `docs/SECURITY-PLAN.md` ma non nell'immagine. Leggono comunque
il valore reale, quindi su un OSYR normalmente falliscono (o sono `na`/`unknown`, come Secure Boot senza UEFI), e
l'output nomina la sezione del piano che li copre (`plan_label`).

### Leggere senza toccare {#reading}

Ogni sonda legge attraverso un unico prefisso, `OSYR_SEC_ROOT` (`P`), così i test e il benchmark possono girare su un albero inventato e
mai sulla macchina vera. I programmi che deve eseguire (`systemctl`, la lettura del firewall) passano per una sola funzione, `command`: su
un sistema reale li esegue, con il percorso completo, perché il `PATH` della persona non è affidabile; con un prefisso risponde solo
da un file nell'albero. L'unica regola senza password che il controllo usa è `nft list ruleset`.

Nulla di personale viene mai messo in `found`: solo conteggi, numeri, parole fisse e nomi di file di sistema. Un risultato sulle persone
dice quante, mai quali. Un amministratore viene contato su tutte le persone; una persona normale solo sulla propria
riga, così non viene a sapere nulla di nessun altro.

### Il punteggio {#score}

`summarize` e `score` in `secstatus.py` calcolano, per categoria e per l'intero computer, la **percentuale delle impostazioni
lette che reggono**: superate su (superate + fallite), arrotondata all'intero più vicino. `unknown` e `na` non vengono contati.
Il testo dice sempre "this counts settings, it is not a guarantee" (questo conta impostazioni, non è una garanzia). Questa formulazione è stata aggiunta perché l'assistente
leggeva "89/100" come un voto di quanto sia sicuro il computer.

Il comando riesce ogni volta che i controlli sono stati eseguiti. Un punteggio basso non è un errore. L'unico fallimento è `NO_SYSTEM`: né
`/etc/passwd` né `/proc/cmdline` esistono, come quando un `OSYR_SEC_ROOT` sbagliato verrebbe altrimenti letto come un computer in cui
manca tutto. Quando alcuni controlli sono `unknown` e chi chiama non è root, il suggerimento dice che la persona può eseguire
`sudo osyr security status` in un terminale per includerli, e che l'assistente non deve farlo.

:::why
Il controllo è fatto per essere creduto. Legge lo stato, non le intenzioni; dice "non si è potuto leggere" invece di indovinare;
non cambia mai ciò che misura; e il suo punteggio è formulato come un conteggio. Uno strumento di sicurezza che riporta 100 per niente è
peggio di nessuno.
:::

## Cosa non fa {#limits}

- Non ripara nulla. Ogni controllo che fallisce ha una frase `fix` che una persona può seguire.
- Legge impostazioni, non comportamenti: non può dire che un programma è compromesso.
- Non copre le decisioni dell'assistente stesso ([[guards]]) né la cifratura di una cartella personale oltre ciò che l'aiutante della chiave
  riporta ([[people-and-homes]]).
- Quattro protezioni previste non sono ancora nell'immagine (sopra).
