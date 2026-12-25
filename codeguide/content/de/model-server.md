---
id: model-server
title: Der lokale Modell-Server und sein Wächter
short: Modell-Server & Wächter
summary: Wie llama-server das lokale Modell unter einem eigenen Konto ausführt, warum jedes Programm es über osyr-llama-guard erreicht und wie Modelle gewählt, heruntergeladen und gemessen werden.
commit: 4d608411
---

## Warum es diesen Baustein gibt {#why}

Der Assistent ([[assistant]]) braucht ein Sprachmodell, und OSYR führt eines auf dem Prozessor des Computers selbst aus, damit nichts, was man schreibt, den Computer verlässt. Das Modell wird von **llama-server** ausgeführt, einem Programm des Projekts llama.cpp. Es lädt eine Modelldatei (eine `.gguf`-Datei) und antwortet über HTTP.

[[glossary#llama-server|llama-server]] wurde dafür gebaut, von einer Person auf ihrer eigenen Maschine ausgeführt zu werden. So, wie es ausgeliefert wird, antwortet es jedem, der sich verbindet, und es behält, was es gelesen hat, in **Slots** (ein Slot ist ein Gespräch, das es sich merkt, damit es denselben Text nicht erneut lesen muss). Seine Seite `/slots` gibt den Text dieser Gespräche zurück, und andere Seiten speichern oder laden sie. Auf einem Computer mit mehreren Personen ([[people-and-homes]]) ist das ein Leck: Der Chat einer Person, mit ihren Merknotizen darin, könnte von einer anderen gelesen werden.

Also tut OSYR zwei Dinge. Es führt llama-server unter einem eigenen Konto aus, ohne Netzwerk und ohne Sicht auf das Home von irgendjemandem, lauschend auf einem privaten Unix-Socket. Und es stellt ein kleines Programm davor, den **osyr-llama-guard**, das die einzige Tür dorthin ist. Der Rest dieses Kapitels zeigt beides, dann die zwei kleineren Server (Vision und [[glossary#embedding|Embeddings]]), dann wie ein Modell gewählt, heruntergeladen und gemessen wird.

## Den Server starten: osyr-llama {#start}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-llama}} ist ein Shell-Skript. Es liest {{file:board/osyr/rootfs-overlay/etc/osyr/llama.conf}}, ermittelt die Optionen und endet damit, `llama-server` auszuführen (`exec`). Ein Skript startet drei Server, gewählt durch sein erstes Wort: nichts (das Modell des Agenten), `vision` oder `embed`.

Was es der Reihe nach entscheidet:

1. **Welches Modell.** `MODEL` in `llama.conf` ist entweder ein Dateiname in `/usr/share/osyr/models` (das Modell des Images) oder ein vollständiger Pfad (ein heruntergeladenes). Die Funktion `resolve` schlägt es nach. Fehlt die Datei, sagt das Skript das und nimmt die erste `.gguf`, die es findet und die kein Vision-Projektor ist. Der Projektor (`MMPROJ`) ist die zusätzliche Datei, mit der ein Modell Bilder ansehen kann.
2. **Wie viel Kontext.** `CTX=auto` führt {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/gguf.py}} aus. Der Kontext ist, wie viele Tokens (Wortstücke) das Modell im Blick behalten kann. `gguf.py` liest nur den Kopf der Modelldatei (`metadata`), berechnet, wie viele Bytes jedes Token im Cache kostet (`model_info`), und wählt, was in den RAM passt, nachdem es eine Reserve für das System behalten hat (`auto_context`). Es ist unter 12 GiB RAM auf 16K Tokens und darüber auf 32K begrenzt (`RESERVE`, `COMPUTE`, `cap` in dieser Funktion). Schlägt der Aufruf fehl, benutzt das Skript 16384.
3. **Wie viele Threads.** Das Schreiben der Antwort wird durch die Speichergeschwindigkeit begrenzt, also ist `THREADS=auto` die Zahl der physischen Kerne. Das Lesen des Prompts (`THREADS_BATCH=auto`) benutzt alle Threads außer einem, damit der Desktop reaktionsfähig bleibt. Eine von der Person gewählte Obergrenze (`CAP_THREADS` in `/etc/osyr/llama-threads.conf`) senkt beide, und das Akkuprofil (`/run/osyr/llama-power.conf`) kann sie senken, solange der Stecker gezogen ist.
4. **Prozessor oder Grafikkarte.** `GPU=off` (der Standard) übergibt `--device none`. Ohne das würde llama-server jede Karte nutzen, die es findet, und auf einer kleinen integrierten Karte kann das langsamer sein als der Prozessor.
5. **Zwei Slots.** Der Server des Agenten läuft mit `-np 2 --kv-unified`: Slot 0 gehört dem Chat, Slot 1 ist für alles andere (look, Diagnose, Rat, Hardwaretests), damit eine Nebenanfrage nicht den schon gelesenen Prompt des Chats löscht. Ein Batch von 512 Tokens (`BATCH`) wird benutzt, weil llama-server eine abgebrochene Anfrage nur zwischen Batches bemerkt; der Kommentar im Skript hält die Messung dahinter fest.
6. **Ein stabiles Chat-Template.** `stable_template` in `gguf.py` schreibt eine Zeile des Qwen-Chat-Templates um, damit die früheren Antworten immer gleich dargestellt werden. Ohne das ändert sich der Anfang des Prompts bei jeder Nachricht, und das Modell liest das ganze Gespräch erneut.
7. **Gespeicherter fester Prompt.** Der feste Teil des Prompts des Chats (Anweisungen und Werkzeuge) kann auf die Festplatte gespeichert und wiederhergestellt werden, damit die erste Nachricht nicht aufs Lesen warten muss. Das Skript erlaubt das nur, wenn der Computer eine Person hat (`one_person`): Der gespeicherte Prompt enthält die Merknotizen dieser Person und liegt außerhalb ihres verschlüsselten Homes. Bei mehr Personen löscht es die gespeicherten Dateien, gibt dem Server keinen Speicherordner, und der Wächter lehnt sowohl Speichern als auch Wiederherstellen ab. Wie die Dateien heißen, aufbewahrt und benutzt werden, steht in [[model-server#saved-prompts]].

Jeder Server bekommt `--host <Socket-Pfad>` (einen Unix-Socket, keinen Port) und `--cache-ram 0`. Letzteres schaltet den Prompt-Cache des Servers im Speicher aus, der von allen Anfragen geteilt wird und den Prompt einer Person für eine andere wiederverwenden ließe. Vor dem Binden entfernt `fresh_socket` einen Socket, den ein nicht sauber beendeter Server hinterlassen hat.

## Das Konto und die Sandbox {#units}

Die systemd-Unit {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama.service}} führt das Skript als `User=osyr-llama` mit `DynamicUser=yes` aus: systemd erzeugt das Konto, solange der Dienst läuft, und keine Datei davon existiert auf der Festplatte. Die anderen Modell-Units benutzen denselben Namen, sie sind also ein Konto, und dieses Konto ist das einzige, das die Sockets der Server öffnen kann.

Die Einstellungen der Unit machen den Server klein und blind:

- `RuntimeDirectory=osyr-llama` mit Modus `0700` ist der Ordner des Sockets, `/run/osyr-llama/llama.sock`. Nur dieses Konto kann ihn betreten.
- `RestrictAddressFamilies=AF_UNIX` und `IPAddressDeny=any`: Der Server hat überhaupt kein Netzwerk.
- `ProtectSystem=strict` und `ProtectHome=tmpfs`: Das System ist schreibgeschützt und `/home` versteckt. Nur `/home/.osyr/models` (heruntergeladene Modelle) wird gezeigt, schreibgeschützt (`BindReadOnlyPaths`).
- `DevicePolicy=closed` mit `DeviceAllow=char-drm rw`: keine Geräte außer den Render-Knoten der Grafikkarten, falls `GPU=on`.
- `Nice=5` und `OOMScoreAdjust=500`: Der Agent und der Desktop kommen zuerst, und wenn der Speicher ausgeht, stoppt der Kernel das Modell, nicht die eigenen Dateien. Der Dienst startet von selbst neu (`Restart=on-failure`). Es wird beim Start nicht gestartet (siehe „Das Modell des Agenten auf Abruf“).

## Der Wächter: osyr-llama-guard {#guard}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-guard}} ist ein Python-Programm ohne Abhängigkeiten außer der Standardbibliothek. Niemand sonst kann llama-server erreichen, also verbindet sich jedes Programm (der Chat, `osyr`-Befehle, der Dokumenten-Indexer) mit den Sockets des Wächters in `/run/osyr-llama-guard/`. Diese Sockets haben den Modus `0666`: Jeder darf sich verbinden, der Wächter entscheidet, was er darf. Systemd erzeugt sie und lauscht auf ihnen ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.socket}}) und startet den Wächter bei der ersten Verbindung; ein Programm, das sich verbindet, bevor der Wächter läuft, wartet einfach auf ihn.

Der Wächter hat seine eigene Sandbox ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.service}}): dasselbe Konto, keine Systemaufrufe über die gewöhnlichen hinaus, `MemoryMax=512M`, keine Capabilities. Er liest Anfragen von jedem lokalen Programm, also bekommt er so wenig Macht wie möglich.

Was er für jede Anfrage tut (`Guard.route` und `Guard.take`, und `Server.handle` darum herum):

1. **Erfährt vom Kernel, wer fragt.** Auf einem Unix-Socket liest er `SO_PEERCRED` (`peer_uid_unix`): Der Kernel nennt die Benutzernummer des verbindenden Programms, und sie lässt sich nicht fälschen. Der alte TCP-Port `127.0.0.1:8083` ist in dieser Version für vor v0.60 geschriebene Programme noch offen; dort findet der Wächter den Besitzer der Verbindung in `/proc/net/tcp` (`peer_uid_tcp`) und lehnt root und unbekannte Besitzer ab. Die Socket-Unit sagt, dass dieser Port in der nächsten Version verschwindet.
2. **Lässt nur die Pfade durch, die OSYR benutzt.** Die Listen stehen in `multiuser.py` (`GUARD_PATHS`, `GUARD_GET_PATHS`): `/completion`, `/v1/chat/completions`, `/tokenize`, `/props`, `/health`, `/slots`, `/apply-template`, `/v1/models`. Alles andere wird abgelehnt. Pfade mit `%`, `//` oder `/.` werden ebenfalls abgelehnt.
3. **Wählt den Slot selbst.** Der Client sagt nur, welche Art Anfrage es ist, im Header `X-OSYR-Slot` (`chat` oder `side`; `slot_for` in `multiuser.py`). Der Wächter setzt `id_slot` und wirft `id_slot`, `slot_id`, `n` und `n_cmpl` aus der Anfrage, sodass ein Programm keinen anderen Slot erreichen kann.
4. **Löscht einen Slot, wenn sein Benutzer wechselt.** Ist die Person, die den Slot benutzt, nicht die, die ihn zuletzt benutzt hat, löscht der Wächter den Slot und sendet die Anfrage mit `cache_prompt` auf false, sodass das Modell von vorn liest. Nichts vom Prompt von A wird für B wiederverwendet, und die Antwortzeit von B sagt nichts über den Text von A. Ein Slot bleibt nach einer Anfrage `SLOT_HOLD_SECONDS` (10) bei seinem letzten Benutzer, damit winzige Anfragen ihn nicht ständig umkippen lassen.
5. **Versteckt den Text der Slots.** `GET /slots` beantwortet der Wächter selbst, nur mit `id` und `is_processing` (`slots_answer`).
6. **Begrenzt das Speichern.** Ein Slot kann nur auf einem Ein-Personen-Computer gespeichert oder wiederhergestellt werden, nur in eine nach der Nummer des Aufrufers benannte Datei (`prefix-u<uid>-<hash>.bin` und, in v0.72.0, `head-u<uid>-<hash>.bin`; `slot_file_ok`) und nur, wenn der Aufrufer den Slot zuletzt benutzt hat.
7. **Setzt Grenzen.** `MAX_CONNECTIONS` ist 64 und `MAX_PER_UID` ist 16, sodass eine Person nicht alle Verbindungen belegen kann. Eine Anfrage muss innerhalb von `REQUEST_SECONDS` (60) eintreffen, ein Body darf höchstens `MAX_BODY` (48 MB) groß sein, und ein Client, der `SEND_SECONDS` (30) lang nicht mehr liest, wird fallen gelassen; die Verbindung zu llama-server wird geschlossen, was die Arbeit beim nächsten Batch stoppt.
8. **Schreibt pro Anfrage eine Zeile ins Journal**: die Benutzernummer, Methode, Pfad und Ergebnis. Nie den Inhalt. Erfolgreiche Anfragen an `/health` und `/slots`, die Programme oft stellen, werden nicht geschrieben (`QUIET`).

:::why
Den Wächter gibt es, weil die Schwachstelle nicht das Modell ist, sondern der Webserver, der mitgeliefert wird und nicht dafür gemacht war, Personen zu unterscheiden. llama-server privat zu machen und ein kleines, strenges Programm davorzustellen, hält die Regel in Code, den OSYR besitzt: Der Kernel sagt, wer fragt, und der Wächter entscheidet. Der Wächter funktioniert auch weiter, wenn llama-server durch eine neuere Version ersetzt wird.
:::

Wie die Clients ihn erreichen: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/llamaclient.py}} gibt Programmen die URL `http://llama.osyr-guard`, einen Namen, der nie aufgelöst wird. Ein kleiner urllib-Handler (`GuardHandler`) schickt jede Anfrage an diesen Namen stattdessen an den Unix-Socket des Wächters statt ins Netzwerk, sodass Code, der gewöhnliche HTTP-Anfragen baut, nicht geändert werden musste. `urlopen(..., kind="chat")` fügt den Slot-Header hinzu.

## Die gespeicherten Prompts {#saved-prompts}

Die Dateien, auf die `--slot-save-path` zeigt, sind die gespeicherten Zustände des festen Prompts des Chats. Sie liegen in `/var/cache/osyr-llama/slots`, im eigenen Cache-Ordner des Modellkontos, und nur, solange der Computer eine Person hat.

- **Namen.** `warmup.slot_name` bildet `prefix-u<uid>-<16 hex>.bin`: die Nummer des Kontos, dann ein Hash von Modelldatei (Name und Größe), llama.cpp-Build und Prompt. Ein neues Modell, ein neuer Build oder ein geänderter Prompt ergibt einen neuen Namen, sodass nie ein alter Zustand für das Falsche geladen wird. llama-server nimmt einen bloßen Dateinamen in einem Ordner, deshalb steht die Nummer im Namen, nicht in einem Ordner. In v0.72.0 gibt es eine zweite Art, `head-u<uid>-<hash>.bin`, den Anfang des Prompts vor dem ersten Anwendungswerkzeug; die Seite des Chats steht in [[assistant#saved-states]].
- **Was aufbewahrt wird.** Bei jedem Start listet `osyr-llama` die `.bin`-Dateien, die neuesten zuerst, und entfernt alle bis auf die 3 neuesten jeder Gruppe (die Gruppe ist der Name ohne seinen Hash: `prefix-u<uid>`, `head-u<uid>` und `prefix` für die alten Namen ohne Nummer). Ganze Prompts und Köpfe werden getrennt gezählt, sodass eine Flut der einen die anderen nie verdrängt.
- **Wer fragen darf.** Der Wächter nimmt ein `save` oder `restore` nur für einen Namen an, den `multiuser.slot_file_ok` als den des Aufrufers bezeichnet: `SLOT_FILE_RE` erlaubt `prefix` oder `head`, dann `-u<uid>-`, 16 Hexziffern und `.bin`.
- **Updates nehmen ihn mit.** Ein neues Systemimage würde sonst ohne gespeicherten Prompt starten, und ihn zu lesen kann auf einem langsamen Laptop Minuten dauern. `image.carry_llama_slot` kopiert das neueste Präfix und dann, nur wenn das Präfix mitging, den neuesten Kopf in den neuen Slot ([[updates#migrate]]).

:::note
**Der Patch** (v0.72.0). llama-server hält für einen Slot *Kontext-Kontrollpunkte*: Kopien seines Gedächtnisses am Ende früherer Prompts. So ausgeliefert, behielt es sie, wenn der Prompt des Slots durch `/slots/N?action=restore`, durch eine gescheiterte Wiederherstellung (der Slot wird geleert) oder durch ein Löschen ersetzt wurde. Eine spätere Anfrage, deren Tokens über einen alten Kontrollpunkt hinaus zum neuen Prompt passten, konnte dann das Gedächtnis der Sequenz laden, die der Slot vorher hielt. Der Patch {{dir:board/osyr/patches/llama-cpp}} (`0001-server-checkpoints-cleared-with-prompt.patch`, drei hinzugefügte Zeilen `prompt.checkpoints.clear()` in `tools/server/server-context.cpp`) lässt die Kontrollpunkte mit dem Prompt verschwinden. `external.mk` wendet ihn an, nachdem der Quelltext entpackt ist (`LLAMA_CPP_POST_PATCH_HOOKS`, [[build-and-image#externalmk]]). Der Chat stellt ständig gespeicherte Prompts in seinen Slot wieder her, also braucht er das.
:::

## Das Modell des Agenten auf Abruf {#on-demand}

Der llama-server des Agenten wird **beim Start nicht gestartet**, und er hat keinen eigenen Leerlauf-Timer (das „hält nach 10 Min Leerlauf an“ in `llama.conf` bezieht sich auf den Vision-Server). Mit einem externen Anbieter würde er sonst ein 2-GB-Modell umsonst geladen halten. Drei kleine Teile laden es, wenn etwas es braucht, und lassen es danach wieder los.

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-wake}} ist ein Programm, das nur dies tut: Es beantwortet jede Verbindung mit einer Zeile, `ready`, sobald llama-server auf `/health` antwortet, und behält die Verbindung dann. Es läuft, solange eine Verbindung offen ist, und endet 600 Sekunden nach dem Schließen der letzten (`Waker.idle`). Wer die Verbindung hält und vor dem Schließen `R` sendet, sagt, dass er fertig ist; war er der Letzte, endet das Programm nach mindestens 60 Sekunden (`MIN_KEEP`), sodass das Modell höchstens einmal pro Minute gestartet wird, wie auch immer Programme sich verbinden und loslassen. Ein Konto darf höchstens 8 Verbindungen halten (`MAX_PER_UID`, mit `SO_PEERCRED` gelesen); das Konto des Modells selbst, der Wächter, ist ausgenommen. Endet das Programm gerade, wenn der Wächter sich verbindet, antwortet es nichts: Der Wächter versucht es noch einmal und weist die Anfrage dann mit 503 ab, statt sie an ein anhaltendes Modell zu senden.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-wake.socket}} lauscht auf `/run/osyr-llama-guard/wake.sock`. Sein Dienst (`osyr-llama-wake.service`) hat `Wants=osyr-llama.service`, während `osyr-llama.service` `StopWhenUnneeded=yes` und keinen `[Install]`-Abschnitt hat: Das Modell läuft genau so lange wie das Wake-Programm.
- Wer sich verbindet: der Wächter (`--wake`, `wake_model`), einmal je Anfrage, die das Modell braucht, und er hält die Verbindung, bis die Antwort zu Ende ist; und, wenn das lokale Modell der gewählte Anbieter ist, der Chat (`hold_model` in `osyr-chat`) und die Statusleiste (`model_hold` in `osyr-status`) über `llamaclient.hold()`. Die Leiste lässt los, wenn der Anbieter auf einen externen gewechselt wird; dann hält das Modell an.

Was es nicht weckt: `GET /slots` und `GET /health` mit dem Header `X-OSYR-Poll` (`urlopen(..., poll=True)`, von der Leiste benutzt). Sie werden mit 502 beantwortet, solange das Modell nicht läuft, und halten nie eine Verbindung zum Wake-Programm; ein Programm, das das Modell nur ansieht, kann es also nicht geladen halten. Seit v0.73.0 gilt dasselbe für das Auflisten der Anbieter: `osyr ai list` und `osyr ai status` fragen das lokale Modell nach seinem Namen nur, wenn es der gewählte Anbieter ist oder schon läuft, und auch der Selbsttest der Diagnose sieht nur nach (der Kommentar in `llama.conf` listet die Ausnahmen auf, die es absichtlich laden: die Übergabe an das zweite Modell, Vision auf Abruf, `osyr ai advise` und der Rückfall, wenn der äußere Anbieter nicht erreichbar ist). Eine Aufgabe, die auf diesem Computer bleiben muss (einen Bildschirm mit dem lokalen Modell lesen, `osyr ai advise`), ruft es einfach auf: Der Wächter weckt es, und 10 Minuten nach der letzten Benutzung ist es weg. `osyr ai local use` und das Akkuprofil starten das Modell nur neu, wenn es läuft (`try-restart`; `power.llama_busy` gibt `None` zurück); ein angehaltenes Modell wird also nicht für eine Änderung gestartet und liest die neuen Einstellungen beim nächsten Laden.

:::why
Die Vision- und Embedding-Server hielten schon von selbst an, mit ihrem Wächter, der auf Leerlauf wartet. Das Modell des Agenten konnte das nicht, weil Leiste und Chat es ständig abfragen und sein Wächter immer da ist. Das Trennen von „jemand benutzt es“ (eine gehaltene Verbindung) und „jemand schaut nur nach“ (eine Abfrage) ist es, was das Anhalten möglich macht.
:::

## Die Vision- und Embedding-Server {#others}

Zwei kleinere Server laufen nur bei Bedarf. Beide folgen demselben Muster: ein Socket in `/run/osyr-llama-guard/`, auf dem systemd lauscht, ein Wächter-Prozess mit einer Rolle und ein Server dahinter auf einem privaten Socket. Hat es eine Weile keine Verbindungen gegeben, beendet sich der Wächter, und der Server stoppt mit ihm (`StopWhenUnneeded=yes`), wodurch der Speicher frei wird.

| | Vision | Embeddings |
| --- | --- | --- |
| Benutzt von | `/look` und `osyr ai look`: Das Modell liest einen Screenshot | die Dokumentensuche (`osyr files search`) und ihr Indexer |
| Gestartet von | `osyr-llama vision` | `osyr-llama embed` |
| Units | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision.service}}, sein Proxy-Dienst und Socket | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed.service}}, sein Proxy-Dienst und Socket |
| Modell | das Modell des Agenten plus sein Projektor | die erste `.gguf` in `/usr/share/osyr/models/embed` |
| Rolle des Wächters | `--role vision`, beendet sich nach 600 s Leerlauf | `--role embed`, beendet sich nach 300 s Leerlauf |
| Durchgelassene Pfade | `/completion`, `/v1/chat/completions`, `/health`, `/props` | `/v1/embeddings`, `/embeddings`, `/embedding`, `/tokenize`, `/health` |
| Slots | einer, Kontext 8192 | keine; vier Passagen auf einmal, 2 Threads, nie die Grafikkarte |

Den Vision-Server gibt es, damit der Server des Agenten klein bleiben kann. Mit `VISION=ondemand` (der Standard) läuft der Server des Agenten ohne den Projektor; der Vision-Server lädt ihn nur, wenn `/look` benutzt wird. Beide teilen die Modelldatei im Speicher (sie wird mit `mmap` gelesen), sodass der zweite nur den Projektor hinzufügt. Der Vision-Dienst wartet, bis der Server `/health` beantwortet, bevor er als gestartet gilt (`ExecStartPost`), damit der Wächter keine Anfrage an einen Server weitergibt, der noch lädt.

Der Embedding-Server wandelt Text in Vektoren um (Listen von Zahlen, die für Texte ähnlicher Bedeutung nah beieinander liegen), womit die Dokumentensuche Passagen findet. Er läuft mit der niedrigsten Priorität (`Nice=19`, Idle-Scheduling), sodass das Indexieren im Hintergrund nie die Person oder den Agenten verlangsamt, und hat eine lange Startwartezeit (300 s), weil das Laden auf einem ausgelasteten Prozessor Minuten dauern kann. Sein Wächter löscht oder wählt keine Slots: Er ist zustandslos, und das Teilen ist beabsichtigt.

## Ein Modell wählen und herunterladen: osyr ai local {#models}

Das Image enthält ein kleines Modell. Ein größeres passt nicht in die Systempartition, also liegen heruntergeladene Modelle in `/home/.osyr/models`, das auch Image-Updates übersteht. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py}} ist der Befehl `osyr ai local`:

| Befehl | Was er tut |
| --- | --- |
| `list` | das Modell des Images (`small` genannt) und was heruntergeladen werden kann; `*` markiert das benutzte |
| `get <id>` | lädt ein Modell herunter (nur Administrator) |
| `use <id>` | schreibt `MODEL` und `MMPROJ` in `llama.conf` und startet den Dienst neu (nur Administrator) |
| `remove <id>` | löscht ein heruntergeladenes Modell, das nicht benutzt wird |

Die Liste der herunterladbaren Modelle ist die Tabelle `CATALOG`: heute ein Eintrag, `large` (ein Qwen-Modell mit 35 Milliarden Parametern, etwa 23 GB). Jede Datei hat ihre Adresse, Größe und `sha256`; die Adresse ist auf eine Revision festgelegt, damit sich die Datei nicht unter der Prüfsumme ändern kann. `ram_gb` ist der Speicher, ab dem das Modell angeboten wird.

`get` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#get}}) prüft zuerst den freien Platz und fragt dann nach Bestätigung (ein Token `--confirm download-<id>`, damit der Assistent keinen 23-GB-Download starten kann, ohne dass eine Person zustimmt). `fetch` lädt in eine `.part`-Datei, setzt sie mit einer `Range`-Anfrage fort, wenn die Verbindung abbricht (8 Versuche), und vergleicht die `sha256`, bevor die Datei umbenannt wird. Eine falsche Prüfsumme löscht die Datei (`MODEL_BAD_CHECKSUM`). `use` lehnt ein Modell ab, das mehr Speicher braucht, als der Computer hat, außer `--force` wird gegeben (`MODEL_TOO_BIG`).

## Grafikkarte und Rat {#gpu}

`osyr ai gpu on` (`gpu_set` in `models.py`) probiert die Grafikkarte aus und behält sie nur, wenn sie schneller ist:

1. Es listet die Karten auf, die llama-server benutzen kann (`gpu_devices`, aus `llama-server --list-devices`; AMD und Intel mit Vulkan).
2. Es nimmt die gespeicherte Geschwindigkeit des Prozessors oder misst sie.
3. Es schreibt `GPU=on`, startet das Modell neu und wartet darauf (`wait_ready`).
4. Es misst erneut. Ist die Karte bei einer einfachen Anfrage nicht schneller (`GPU_SLOWER`) oder startet das Modell nicht, geht es zurück zum Prozessor. `--keep` überschreibt den ersten Fall.

Seit v0.73.0 gilt eine Messung, die auf ein noch ladendes Modell trifft, nicht als Fehler der Karte: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#measure_when_ready}} behandelt ein 502, ein 503 oder eine abgelehnte oder geschlossene Verbindung als „lädt noch“, wartet, bis das Modell auf `/health` antwortet (bis zu 300 Sekunden), und misst erneut, insgesamt dreimal. `osyr ai gpu off` und der Weg zurück zum Prozessor warten nur dann auf das erneute Laden des Modells, wenn es vorher lief (`is_loaded`), sodass ein angehaltenes Modell nicht umsonst gestartet wird; auch das `/gpu` des Chats wartet vor der nächsten Frage ([[assistant#slash]]).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/advise.py}} ist `osyr ai advise`. `machine` liest den Speicher, die Prozessor-Flags (AVX2) und die Karten. `measure` sendet eine Anfrage von etwa 200 Tokens durch den Wächter auf dem Nebenslot und liest die Lese- und Schreibgeschwindigkeit aus den eigenen Zeitangaben von llama-server. `request_seconds` macht aus den Geschwindigkeiten die Wartezeit für „eine einfache Anfrage“ (350 Tokens gelesen, 100 geschrieben); bis `FAST` (15 s) ist es komfortabel, und jenseits von `SLOW` (30 s) wird ein Modell auf einer anderen Maschine empfohlen. Die Funktion `advise` ist rein: Sie nimmt die Maschine und die Geschwindigkeit und gibt die Optionen (das kleine Modell, das große, ein Modell auf einer anderen Maschine) und die empfohlene zurück; nichts wird geändert, die Person wählt. Die gemessene Geschwindigkeit wird in der `ai-speed.json` der Person gespeichert, und das Vorauslesen des Chats ([[assistant]]) benutzt sie.

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-gpu-probe}} ist etwas anderes: Es fragt, ob die **Anzeige** einen echten 3D-Treiber hat (`osyr-session` ruft es auf, bevor es [[glossary#sway|sway]] startet, siehe [[login-and-session]]), damit sway nicht auf dem Prozessor zeichnet, den das Modell braucht. Es berührt den Modell-Server nicht.

## Was das schützt und was nicht {#limits}

- Es hält die Prompts einer Person von denen einer anderen fern: durch den Besitzer des Slots und das Löschen, den privaten Socket, den versteckten Text von `/slots` und die Namen der gespeicherten Prompts pro Person.
- Es verbirgt nicht, dass das Modell beschäftigt ist: `is_processing` wird gezeigt, und die Anfrage einer anderen Person wartet auf den Slot.
- Bis der alte Port verschwindet, kann sich jedes Programm noch mit `127.0.0.1:8083` verbinden; der Wächter unterscheidet es weiter an der Benutzernummer, aber es ist eine schwächere Tür als der Unix-Socket.
