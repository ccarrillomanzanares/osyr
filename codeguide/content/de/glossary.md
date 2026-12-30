---
id: glossary
title: Glossar
summary: Die Wörter, die dieser Leitfaden benutzt, jedes in ein oder zwei Sätzen erklärt, mit dem Kapitel, in dem es am meisten zählt.
commit: be28ecde
---

Jeder Begriff hat seinen eigenen Anker, sodass ein Kapitel ihn als `[[glossary#term]]` verlinken kann. Die Begriffe stehen in der alphabetischen Reihenfolge der englischen Fassung. Einige Wörter bedeuten bei OSYR zweierlei (Slot, Bereich, Manifest, Token, Wächter); ihre Einträge nennen beides.

### .osyr-new-Datei {#osyr-new}

Eine Datei, die neben einer von der Person geänderten liegen bleibt, wenn ein Update sie ebenfalls geändert hat: Die Version der Person bleibt an Ort und Stelle, und die neue wartet als `<Datei>.osyr-new` zum Vergleichen. Siehe [[updates#code]].

### Konten-Zusammenführung {#account-merge}

Die Personen, Passwörter und Administratoren des anderen System-Slots in die Kontodateien dieses Slots übernehmen, damit beide Slots dieselben Personen kennen. Sie läuft beim nächsten Start vor jeder Anmeldung und bevor ein Image-Update den anderen Slot schreibt. Siehe [[updates#accounts-merge]].

### Administrator {#administrator}

Eine Person, die auch in der Gruppe `wheel` ist. Nur ein Administrator fügt Personen hinzu und entfernt sie, aktualisiert das System und ändert die Modelle. Siehe [[people-and-homes#roles]].

### age {#age}

Ein kleines, standardisiertes Format zur Dateiverschlüsselung. Der Passwort-Tresor von OSYR ist eine age-Datei, mit dem Master-Passwort versiegelt, sodass er mit dem gewöhnlichen Programm `age` auf jedem Computer geöffnet werden kann. Siehe [[everyday-tools#passwords]].

### argon2id {#argon2id}

Eine Funktion, die aus einem Passwort absichtlich langsam und mit viel Speicher einen Schlüssel macht, sodass das Erraten von Passwörtern Zeit kostet. OSYR benutzt sie für die Home-Schlüssel und die Festplatte. Siehe [[people-and-homes#key-file]].

### Away-Runde {#away-turn}

Eine Anfrage, die gestellt wurde, während die Person nicht im Fenster des Chats war (Push-to-talk, Gesprächsmodus oder das schwebende Eingabefenster über einem anderen Fenster). In ihr ändern Anwendungen weder Desktop noch Fokus, außer die Person wollte etwas sehen, und Fragen gehen an das schwebende Eingabefenster. Siehe [[voice-anywhere#away]].

### Rückmeldelaut {#backchannel}

Ein Laut des Zuhörers oder ein „weiter“-Wort (`mhm`, `uh huh`, `got it`). Im Gesprächsmodus wird eine Äußerung, die nur aus solchen Wörtern besteht, still übergangen, außer der Assistent hat gerade eine Frage gestellt. Siehe [[voice#talk]].

### baresip {#baresip}

Ein kleines SIP-Telefonprogramm. OSYRs gewöhnliche Telefonanrufe (`osyr call` mit einem Konto eines Anbieters) laufen darüber. Siehe [[calls#sip]].

### bash {#bash}

Die Shell: das Programm, das die in einem Terminal getippten Befehle liest und ausführt. Siehe [[desktop#editkeys]].

### Bind-Mount {#bind-mount}

Denselben Ordner unter einem zweiten Pfad erscheinen lassen. OSYR benutzt es, um auf dem verschlüsselten `/home` gehaltene Ordner (WLAN-Schlüssel, Bluetooth-Kopplungen) an ihren gewohnten Orten unter `/var` zu zeigen. Siehe [[boot-and-slots#privstate]].

### Die Box {#box}

Der Container jeder Person mit Debian darin, in dem zusätzliche Programme mit Debians eigenen Werkzeugen installiert werden, da OSYR selbst keinen Paketmanager hat. Siehe [[the-box]].

### Bracketed paste {#bracketed-paste}

Das Terminal markiert, wo ein eingefügter Text beginnt und endet, sodass ein Programm ihn vom Tippen unterscheiden kann und ein
Zeilenumbruch darin nichts sendet oder ausführt. Siehe [[desktop#editkeys]].

### btusb {#btusb}

Der Kerneltreiber für USB-Bluetooth-Adapter. Auf einem Computer, der seinen Adapter nach dem Ruhezustand bekanntermaßen verliert, entlädt OSYR ihn vor dem Schlafen, lädt ihn danach wieder und lädt ihn als ersten Schritt einer Wiederherstellung neu. Noch nicht veröffentlicht. Siehe [[everyday-tools#bt-recover]].

### Buildroot {#buildroot}

Ein Werkzeug, das einen Linux-Kernel und eine ausgewählte Menge von Programmen zu einem Festplatten-Image kompiliert. Das ganze System von OSYR wird damit gebaut. Siehe [[build-and-image]].

### cage {#cage}

Eine minimale grafische Anzeige, die ein Programm im Vollbild zeigt. Der Anmeldebildschirm läuft darin. Siehe [[login-and-session#terms]].

### Anrufkarte {#call-card}

Ein langlebiger Schlüssel eines OSYR, den ein anderes OSYR aufbewahrt, damit die beiden einander anrufen können, ohne jedes Mal einen Link zu senden. Siehe [[calls]].

### Fähigkeit {#capability}

Eine Sache, die eine Falken-Anwendung tun kann („eine Notiz hinzufügen“, „eine Mail senden“), mit ihrem Risiko deklariert (`read`, `create`, `modify`, `delete`, `send`, `spend`). Der Host entscheidet anhand des Risikos, ob die Person gefragt wird. Siehe [[falken-apps#capabilities]].

### Prüfcode {#check-code}

Vier kleine Bilder (Emoji), die beide Bildschirme während eines privaten Anrufs zeigen. Sehen die zwei Personen dieselben vier, steht niemand mitten im Anruf dazwischen. Siehe [[calls#handshake]].

### Klassifizierer {#classifier}

Der Code, der einen Shell-Befehl liest, den der Assistent ausführen will, und ihn einsortiert als `pass` (nur Lesen), `confirm` (die Person fragen) oder `block` (nie ausführen). Siehe [[guards#classifier]].

### Übersteuerung {#clipping}

Frames des Mikrofons, die den Höchstwert der Skala erreichen, sodass der Ton abgeschnitten wird. Sind es zu viele, senkt OSYR die Verstärkung des Mikrofons um eine Stufe und misst erneut. Siehe [[voice#miclevel]].

### Cohere Transcribe {#cohere-transcribe}

Das Sprache-zu-Text-Modell, das OSYR benutzt (Cohere Transcribe 2.0 Nano), auf dem Computer vom Server `asr-server` von llama.cpp ausgeführt. Es versteht kein Katalanisch. Siehe [[voice#pieces]].

### Compositor {#compositor}

Das Programm, das in einem Wayland-Desktop die Fenster platziert und den Bildschirm zeichnet. Bei OSYR ist es sway. Siehe [[desktop]].

### Bestätigungs-Token {#confirmation-token}

Ein kurzer Code, den ein Befehl mit `CONFIRM_REQUIRED` gibt, statt etwas zu tun, das löscht, ersetzt oder sendet. Der Befehl läuft erst, wenn er erneut mit `--confirm` und diesem Token aufgerufen wird, was der Chat hinzufügt, nachdem die Person ja gesagt hat; das Modell sieht es nie. Siehe [[osyr-cli#confirm]].

### Container {#container}

Eine Menge von Programmen, die ihre eigene Kopie der Dateien des Systems sehen, während sie sich den Kernel des Computers teilen. OSYR benutzt Container für die Box und für die Testsitzungen des Benchmarks. Siehe [[the-box]].

### Kontext {#context}

Wie viel Text (in Tokens gezählt) ein Sprachmodell auf einmal aufnehmen kann: Das Gespräch, die Anweisungen und die Werkzeuge müssen alle hineinpassen. Siehe [[model-server]] und [[assistant#turn]].

### defconfig {#defconfig}

Buildroots Datei der gewählten Optionen (`configs/osyr_x86_64_defconfig`): die Architektur, der Kernel, die Pakete und das Image-Layout. Siehe [[build-and-image#defconfig]].

### Desktop (Arbeitsfläche) {#desk}

Einer der Arbeitsbereiche von sway (Super+1 bis Super+5), jeder auf einem Bildschirm. `osyr app move` und `osyr app run --desktop` benennen einen Desktop mit seiner Nummer, mit einem anderen vorhandenen oder mit dem Namen eines Bildschirms. Neu in v0.72.0. Siehe [[the-box]].

### Datenträger-Notiz {#disk-note}

Eine kleine Datei in `/run/osyr-disks`, die der automatische Einhängedienst über einen geöffneten Stick oder Datenträger schreibt, root und einer Gruppe gehörend, Modus 0640, mit einem Feld `disk`. Neu in v0.72.0. Siehe [[everyday-tools#disk]].

### Testattrappen {#doubles}

Kleine Programme, die die Tests anstelle der echten benutzen (`iwctl`, `systemctl`, der Akku ...) und im selben Format antworten, sodass der Code ohne die Hardware getestet werden kann. Siehe [[tests-and-bench#doubles]].

### Embedding {#embedding}

Eine Liste von Zahlen, die für die Bedeutung eines Textstücks steht, damit Texte ähnlicher Bedeutung gefunden werden können. OSYR führt ein kleines Embedding-Modell für seine Dokumentensuche aus. Siehe [[model-server#others]].

### ESP {#esp}

Die EFI-Systempartition: die kleine FAT-Partition, auf einer installierten Festplatte die erste, die GRUB, sein Menü und `grubenv` enthält. Siehe [[boot-and-slots#layouts]].

### espeak {#espeak}

Ein kleines, roboterhaft klingendes Sprachprogramm, benutzt, wenn eine Sprache keine Piper-Stimme hat, und für die schnelle Stimme. Siehe [[voice#pieces]].

### Externer Baum {#external-tree}

Buildroots Weg, die eigenen Pakete und Einstellungen eines Projekts außerhalb von Buildroot zu halten (`BR2_EXTERNAL`). Dieses Repository ist einer. Siehe [[build-and-image]].

### Werkspasswort {#factory-password}

Das bekannte Passwort `osyr`, das das Image für seine Konten `osyr` und `root` mitbringt. OSYR verlangt beim ersten Start, es zu ändern, und warnt, solange es gilt. Siehe [[install-and-first-start#factory]].

### faillock {#faillock}

Das PAM-Modul, das ein Konto nach zu vielen falschen Passwörtern eine Zeit lang sperrt. Siehe [[login-and-session#pam]].

### Falken-Anwendung {#falken-application}

Eine der eigenen Anwendungen von OSYR (Notizen, Kalender, Mail, der Browser ...). Sie hat keinen Bildschirm und fragt nichts: Sie deklariert nur ihre Fähigkeiten, und der Host erledigt das Fragen, Prüfen und Zeigen. Falken ist ein eigenes offenes Projekt, von dem OSYR eine Kopie mitträgt. Siehe [[falken-apps]].

### Familie {#family}

Im Benchmark eine Situation, die der Assistent bewältigen muss, als TOML-Datei geschrieben: der Ausgangszustand, was die Person sagt (in mehreren Formulierungen und Sprachen) und was danach wahr sein muss. Siehe [[tests-and-bench#family]].

### Dateifehler {#file-error}

Der Ergebniscode `FILE_ERROR`: ein Betriebssystemfehler zu einer eigenen Datei oder einem eigenen Ordner der Person, in einfachen Worten gesagt. Ein fehlendes Programm oder eine fehlende Datei von OSYR selbst bleibt `INTERNAL_ERROR` (`persons_file_error` entscheidet). Neu in v0.72.0. Siehe [[osyr-cli]].

### Datei-für-Datei-Update {#file-by-file}

Ein Image-Update, das das neue System aus den Dateien baut, die der Computer schon hat, und nur die herunterlädt, die sich geändert haben, alle gegen eine signierte Liste geprüft. Siehe [[updates#file-by-file]].

### Schwebendes Eingabefenster {#floating-prompt}

Das kleine Fenster, das Super+A über jedem anderen öffnet, in dem die Person dem Assistenten schreibt und seine Antworten liest, für den Fall, dass sie nicht sprechen oder hören kann. Es ist das eigene Gespräch des Chats, und die Leiste zeigt `● ASK`, solange es oben ist. Siehe [[voice-anywhere#prompt]].

### foot {#foot}

Ein Terminalprogramm. OSYR benutzt es für sein Terminal, für den Text des Anmeldebildschirms und für Falken-Ansichten. Siehe [[login-and-session#terms]].

### Festgehaltenes vorderstes Fenster {#front-window-freeze}

Das vorderste Fenster wird einmal beim Start einer Anfrage gelesen und in `OSYR_FRONT_WINDOW` weitergegeben, damit ein inzwischen geöffnetes Programm nicht für es gehalten wird. Neu in v0.72.0. Siehe [[voice-anywhere]].

### fscrypt {#fscrypt}

Die eigene Verschlüsselung einzelner Ordner im Linux-Kernel. Das Home jeder Person ist ein fscrypt-Ordner mit eigenem Schlüssel. Siehe [[people-and-homes#two-layers]].

### genimage {#genimage}

Das Werkzeug, das die gebauten Partitionen zu einem Festplatten-Image zusammenfügt, gemäß `board/osyr/genimage.cfg`. Siehe [[build-and-image]].

### GGUF {#gguf}

Das Dateiformat der Sprachmodelle, die llama-server lädt (`.gguf`-Dateien). Siehe [[model-server]].

### greetd {#greetd}

Ein kleines Programm, das einen Anmeldebildschirm ausführt und die Sitzung der angemeldeten Person startet. Der Anmeldebildschirm von OSYR läuft darunter. Siehe [[when-you-log-in]].

### Greeter {#greeter}

Das Programm des Anmeldebildschirms selbst, das greetd bittet, eine Person anzumelden. OSYRs ist `osyr-greeter`. Siehe [[login-and-session#greeter]].

### GRUB {#grub}

Der Bootloader: das erste Programm, das der Computer von der Festplatte ausführt. Er wählt, welcher System-Slot gestartet wird, und lädt dessen Kernel. Siehe [[boot-and-slots#grub]].

### grubenv {#grubenv}

Eine 1.024 Byte große Datei neben GRUBs Menü, in der GRUB Einstellungen zwischen den Starts behält. OSYR hält dort zwei: `slot`, das gute System, und `try`, ein System, das einmal zur Probe gestartet wird. Siehe [[boot-and-slots#grub]].

### Wächter {#guard}

Fester Code, den das Modell nicht überspringen kann. Im Assistenten entscheiden die Wächter, ob ein Werkzeugaufruf läuft, die Person fragt oder abgelehnt wird ([[guards]]). Der **Modell-Wächter**, `osyr-llama-guard`, ist die einzige Tür zum Server des lokalen Modells ([[model-server#guard]]).

### Zurückgehaltene Familie {#held-out}

Eine Benchmark-Familie, deren Gespräche nie zum Training eines Modells benutzt werden (`split = "heldout"`), sodass ein Ergebnis darauf misst, was das Modell kann, nicht, woran es sich erinnert. Siehe [[tests-and-bench#family]].

### Hinweis {#hint}

Der einzeilige vorgeschlagene nächste Schritt in jeder `osyr`-Antwort. Das Modell folgt ihm, deshalb werden Hinweise sorgfältig geschrieben. Siehe [[osyr-cli#result]].

### Sprungverweigerung {#hop-refusal}

Die Weigerung des Assistenten, noch eine Anwendung zu öffnen, solange von einer für diese Nachricht schon geöffneten Anwendung kein Werkzeug aufgerufen wurde. Das Ergebnis ist `APP_NOT_OPENED` und nennt die offene Anwendung. Noch nicht veröffentlicht. Siehe [[assistant#hops]].

### Host {#host}

In Falken der Teil des Betriebssystems, der die Anwendungen startet und alles um eine Fähigkeit herum erledigt: Fragen, Nachprüfen, Protokollieren, Ansichten zeigen und Rückgängigmachen. Siehe [[falken-apps#host]].

### ICE {#ice}

Der Teil von WebRTC, der einen Netzwerkweg zwischen zwei Computern findet, zuerst direkte Adressen versucht und zuletzt ein Relay. Siehe [[calls#who]].

### initramfs {#initramfs}

Ein kleines erstes System, das viele Linux-Versionen vor dem echten starten, um die Festplatte zu finden und zu entsperren. OSYR hat keins: Sein Kernel findet die Wurzelpartition selbst. Siehe [[boot-and-slots]].

### Installierte Festplatte {#installed-disk}

Ein Computer, auf dem `osyr-install` OSYR auf seine eigene Festplatte gebracht hat, mit zwei System-Slots und `/home`. Nur eine installierte Festplatte hat Image-Updates und verschlüsselte Homes. Vergleiche [[glossary#stick]]. Siehe [[install-and-first-start]].

### Einladungscode {#invite-code}

Ein kurzer, einige Minuten gültiger Code, mit dem ein neues Gerät der Synchronisation einer Person beitreten kann. Siehe [[sync-and-sharing#pairing]].

### Schlüsseldatei {#key-file}

Eine kleine JSON-Datei pro Person, von root auf dem verschlüsselten Volume `/home` gehalten, die den Home-Schlüssel der Person enthält, versiegelt durch das Passwort und durch den Wiederherstellungssatz. Siehe [[people-and-homes#key-file]].

### Kernel-Fragment {#kernel-fragment}

Die kurze Datei `board/osyr/kernel/osyr.fragment`, die nur die Kernel-Optionen auflistet, die OSYR ändert, mit einem Grund neben jeder. Siehe [[build-and-image#kernel]].

### KVM {#kvm}

Die Unterstützung des Kernels, eine virtuelle Maschine fast mit voller Geschwindigkeit auszuführen. Das QEMU des Build-Servers hat keine, deshalb sind die Image-Tests dort langsam. Siehe [[tests-and-bench#qemu]].

### Layer-Oberfläche {#layer-surface}

Eine Wayland-Oberfläche, die kein gewöhnliches Fenster ist: Ein Programm legt sie über oder neben die Fenster, wie eine Leiste oder eine
Liste in der Mitte des Bildschirms. Siehe [[desktop#switcher]].

### Linger {#linger}

Eine systemd-Einstellung, die die eigenen Dienste einer Person nach dem Abmelden weiterlaufen lässt. OSYR entfernt sie bei jedem Start, da sie ein Home offen halten würde. Siehe [[people-and-homes]].

### llama-server {#llama-server}

Das Programm aus dem Projekt llama.cpp, das ein Sprachmodell ausführt und über HTTP antwortet. Das lokale Modell von OSYR läuft darin, hinter dem Modell-Wächter. Siehe [[model-server]].

### Lokales Modell {#local-model}

Das Sprachmodell, das auf dem eigenen Prozessor des Computers läuft, sodass nichts den Computer verlässt. Die andere Art von Anbieter ist ein entfernter. Siehe [[assistant#providers]].

### logind {#logind}

Der Teil von systemd, der weiß, wer angemeldet ist, an welchem Bildschirm, und der aktiven Person Tastatur, Ton und Grafikkarte gibt.

### LUKS {#luks}

Das Standard-Linux-Format für eine verschlüsselte Festplattenpartition (OSYR benutzt Version 2, LUKS2). Ein installiertes OSYR kann `/home` darin ablegen, geöffnet mit der Startpassphrase oder dem Wiederherstellungsschlüssel. Siehe [[install-and-first-start#diskcrypt]].

### mako {#mako}

Das Programm, das Benachrichtigungen auf dem Desktop zeigt. Siehe [[desktop#notify]].

### Manifest {#manifest}

Zwei Dinge bei OSYR. Das **Image-Manifest** ist die kleine signierte Textdatei, die eine veröffentlichte Version beschreibt (ihren Commit, Größen, Hashes und Ablaufdatum); siehe [[updates#image-trust]]. Ein **Falken-Manifest** ist die `.json`-Datei, die eine Anwendung installiert (ihren Namen, ihre Beschreibung und ihren Befehl); siehe [[falken-apps#mcp]].

### MCP {#mcp}

Model Context Protocol: ein Standardweg, wie ein Programm einem Assistenten Werkzeuge anbietet. Jede Falken-Anwendung ist ein MCP-Server, der über seine Standardeingabe und -ausgabe spricht. Siehe [[falken-apps#mcp]].

### Nur-zum-Messen-Familie {#measure-only}

Eine Benchmark-Familie, die nur zum Messen benutzt wird, nie zum Training, was auch jede andere Datei sagt (die französischen, katalanischen, deutschen, italienischen und portugiesischen). Sie ist immer zurückgehalten. Siehe [[tests-and-bench#family]].

### Medienhelfer {#media-helper}

`osyr-call-rtc`, das C++-Programm, das Stimme und Video eines privaten Anrufs mit WebRTC trägt und jeden Frame versiegelt. Siehe [[calls#helper]].

### micpick {#micpick}

Das Modul `micpick.py`: die eine Stelle, die entscheidet, von welchem Mikrofon jedes Zuhören von OSYR aufnimmt (ein gewähltes, sonst ein Bluetooth-Headset, sonst das Standardmikrofon), für die ganze Sitzung festgelegt. Neu in v0.72.0. Siehe [[everyday-tools]].

### MTP {#mtp}

Der Dateiübertragungsmodus von Telefonen und Kameras, die per Kabel angeschlossen sind. OSYR unterstützt ihn nicht: Ein Telefon in diesem Modus wird nicht als Datenträger geöffnet, und `osyr disk list` sagt das und verweist auf `osyr share` oder einen USB-Stick. Siehe [[everyday-tools#disk]].

### must_change {#must-change}

Ein Flag in der Schlüsseldatei einer Person, gesetzt, wenn ein Administrator das Passwort gewählt hat (`osyr people add`, `osyr people password`). Bei der nächsten Anmeldung muss die Person ein anderes Passwort wählen und bekommt einen neuen Wiederherstellungssatz; dasselbe Schreiben löscht das Flag. Siehe [[people-and-homes#must-change]].

### nftables {#nftables}

Linux' Paketfilter. OSYRs Firewall ist ein nftables-Regelsatz, der alles hinauslässt und nur Antworten hinein. Siehe [[security-hardening#firewall]].

### OSYR Browser {#osyr-browser}

Der Webbrowser von OSYR: eine eigene Übersetzung des Firefox-Codes, Teil des Systems (App-ID `osyr-browser`) und nur
zusammen mit einem Image-Update aktualisiert. Siehe [[falken-apps#firefox]] und [[the-box#other-browser]].

### Overlay {#overlay}

Der Ordner `board/osyr/rootfs-overlay/`: OSYRs eigene Dateien (Skripte, Einstellungen, Units, der `osyr`-Code), unverändert über das gebaute System kopiert. Code-Updates ersetzen diese Dateien. Siehe [[build-and-image#overlay]].

### PAM {#pam}

Pluggable Authentication Modules: die Linux-Bibliothek, die Anmeldeprogramme benutzen, um ein Passwort zu prüfen und eine Sitzung zu öffnen, nach einer in `/etc/pam.d/` geschriebenen Liste von Schritten. Siehe [[when-you-log-in#pam]].

### PARTUUID {#partuuid}

Der Name einer Partition, gebildet aus der Signatur der Festplatte und der Nummer der Partition. Dem Kernel wird gesagt, seine Wurzel darüber zu finden (`root=PARTUUID=...-02` für Slot A). Siehe [[boot-and-slots#grub]].

### Person {#person}

Ein Konto des Computers in der Gruppe `osyr-people`, mit einem Home, das nur sie öffnen kann. Siehe [[people-and-homes#roles]].

### Ort (place) {#place}

Das Feld im Ergebnis einer Anwendung, das sagt, wo ihr Fenster wirklich ist (Desktop und Bildschirm), aus dem Baum von sway gelesen und nie angenommen. Neu in v0.72.0. Siehe [[the-box]].

### Piper {#piper}

Die natürlich klingenden Stimmen, mit denen OSYR spricht, ausgeführt vom Programm sherpa-onnx. Siehe [[voice#pieces]].

### PipeWire {#pipewire}

Der Sound-Server: Jede Aufnahme und Wiedergabe geht darüber. Siehe [[voice#pieces]].

### PKCS#11 {#pkcs11}

Eine Standardschnittstelle, über die ein Programm einen Schlüssel benutzt, den etwas anderes hält. OSYR Browser weist
sich über ein PKCS#11-Modul von OSYR mit einem persönlichen Zertifikat aus, während der Schlüssel im Passwort-Tresor
bleibt. Siehe [[everyday-tools#passwords]].

### PL1 {#pl1}

Intels Name für die dauerhafte Leistungsgrenze eines Prozessors: wie viele Watt er lange aufnehmen darf. Viele Laptops haben sie niedriger, als der Prozessor erlaubt; `osyr sys power limit` kann sie anheben. Siehe [[diagnostics#power-limit]].

### podman {#podman}

Das Programm, das Container als die Person ausführt, ohne root. Die Box benutzt es. Siehe [[the-box]].

### powercap und RAPL {#powercap}

Die Schnittstelle des Kernels (`/sys/class/powercap`, mit Intels RAPL-Domänen), um die Leistungsgrenzen eines Prozessors zu lesen und zu setzen. OSYR schreibt dort nur die Langzeitgrenze; ein Computer ohne sie (eine virtuelle Maschine, ein AMD-Prozessor) antwortet `POWER_LIMIT_UNSUPPORTED`. Siehe [[diagnostics#power-limit]].

### Privater Anruf {#private-call}

Ein Anruf zwischen OSYRs oder mit jedem, der einen Link in einem Browser öffnet, ohne Telefonnummer und ohne Konto. Er ist Ende-zu-Ende-verschlüsselt: Der Anrufserver stellt die zwei Seiten nur vor. Siehe [[calls]].

### Privstate {#privstate}

Die persönlichen Ordner des Systems (WLAN-Schlüssel, Bluetooth-Kopplungen, Crontabs, das Journal, die gespeicherten Prompts des Modells), in einem Speicher auf dem verschlüsselten `/home` gehalten und bei jedem Start an ihren Platz eingebunden. Siehe [[boot-and-slots#privstate]].

### Problembericht {#problem-report}

Das Bündel aus Protokollen und Testergebnissen, das `osyr-diag` packt und, nachdem die Person ja gesagt hat, an den Empfänger des Projekts sendet. Es lässt Schlüssel und WLAN-Passwörter aus und nimmt von den Anwendungen nur Zählwerte, nie eine Notiz oder eine Mail. Siehe [[diagnostics#diag]].

### Prompt-Kopf {#prompt-head}

Der Anfang des festen Prompts des Chats bis zum ersten Anwendungswerkzeug, als eigener Zustand gespeichert (`head-u<uid>-<hash>.bin`) neben dem ganzen Prompt. Neu in v0.72.0. Siehe [[assistant#saved-states]].

### Schlüsselschutz {#protector}

Der Schlüssel des Homes, mit einem Geheimnis versiegelt (dem Passwort oder dem Wiederherstellungssatz). Eine Schlüsseldatei enthält je einen. Siehe [[people-and-homes#key-file]].

### Anbieter {#provider}

Ein Server, der die Chat-Anfragen des Assistenten beantwortet: das lokale Modell oder ein entfernter Server, den die Person hinzugefügt hat. Siehe [[assistant#providers]].

### QEMU {#qemu}

Ein Programm, das einen ganzen Computer vortäuscht. OSYRs Image-Tests starten das Image darin. Siehe [[tests-and-bench#qemu]].

### Stiller Aufruf {#quiet-call}

Ein Aufruf eines Werkzeugs einer Anwendung, der nur liest und jedes Mal dieselbe Antwort gibt und weder die offene Welt noch den Bildschirm liest. Er zählt nicht als Änderung, und wird er unverändert wiederholt, bekommt das Modell „Same as before“ gesagt. Noch nicht veröffentlicht. Siehe [[assistant#same-as-before]].

### readline {#readline}

Die Bibliothek, mit der bash und andere Programme eine getippte Zeile lesen: sich darin bewegen, Verlauf, Rückgängig. Siehe
[[desktop#editkeys]].

### Wiederherstellungsschlüssel {#recovery-key}

Der zweite Schlüssel des verschlüsselten Volumes `/home`, vom Installer einmal gezeigt. Er öffnet die Festplatte beim Start, wenn die Startpassphrase verloren ist. Nicht dasselbe wie der Wiederherstellungssatz einer Person. Siehe [[install-and-first-start]].

### Wiederherstellungssatz {#recovery-phrase}

Vierzehn Gruppen zu je vier Zeichen, einmal gezeigt, wenn eine Person angelegt wird, die das Home der Person öffnen, wenn das Passwort vergessen wurde. Der Satz, den ein Administrator beim Hinzufügen oder Zurücksetzen einer Person sieht, ist vorläufig: Bei der ersten Anmeldung der Person wird er durch einen neuen, eigenen Satz ersetzt und funktioniert nicht mehr. Siehe [[people-and-homes#recovery]] und [[people-and-homes#must-change]].

### Ergebniscode {#result-code}

Das stabile englische Wort, mit dem jeder `osyr`-Befehl antwortet, wie `OK`, `NET_NO_LINK` oder `CONFIRM_REQUIRED`. Skripte und das Modell richten sich danach, nicht nach dem Wortlaut. Siehe [[osyr-cli#result]].

### Rollback {#rollback}

Nach einem Image-Update zum System im anderen Slot zurückgehen (`osyr update image rollback`) oder die Dateien des letzten Code-Updates zurücklegen (`osyr update code rollback`). Siehe [[updates#trial]].

### Rootless {#rootless}

Von Containern gesagt, die als gewöhnliche Person laufen, nicht als root. Sie brauchen Bereiche freier Benutzerkennungen, in `/etc/subuid` und `/etc/subgid` geführt. Siehe [[the-box]].

### Bildschirmanordnung {#screen-layout}

Was OSYR sich zu einer Gruppe angeschlossener Bildschirme merkt: welche an sind, ihr Modus, Maßstab, Drehung und Position, und welche
Desktops auf welchem sind. Sie wird bei der Anmeldung und beim Anstecken oder Entfernen eines Bildschirms wiederhergestellt. Siehe [[desktop#screens]].

### Versiegelt {#sealed}

So verschlüsselt, dass nur der Besitzer eines Schlüssels es öffnen kann und jede Änderung bemerkt wird. Sync-Einträge, die Signalisierung von Anrufen und Home-Schlüssel sind versiegelt. Siehe [[sync-and-sharing#keys]].

### seccomp {#seccomp}

Ein Kernel-Filter, der begrenzt, welche Systemaufrufe ein Programm machen darf. Die Sitzungen des Benchmarks und der Anmeldebildschirm benutzen einen. Siehe [[tests-and-bench#run]].

### Gespeicherter Prompt {#saved-prompt}

Der gespeicherte Zustand des festen Prompts des Chats: eine Datei `prefix-u<uid>-<hash>.bin`, die llama-server schreibt und wieder liest, damit ein Start nicht den ganzen Prompt neu lesen muss. Siehe [[model-server#saved-prompts]].

### Zweites Modell {#second-model}

Ein größeres Modell, dem das lokale Modell eine ganze Aufgabe übergeben darf (das Werkzeug `ask_server`), nachdem die Person zugestimmt hat. Siehe [[assistant#providers]].

### Sicherheitskontext (Security context) {#security-context}

Ein Wayland-Protokoll, mit dem ein Compositor wie sway die Programme, die sich über einen Socket verbinden, als abgeschirmt markiert und ihnen die Protokolle verbirgt, die auf den ganzen Desktop wirken (Tippen für die Person, den Bildschirm kopieren, die Zwischenablage ohne Fokus). Die Programme der Box bekommen einen solchen Socket. Siehe [[the-box#view]].

### Absenderschlüssel {#sender-keys}

In einem Gruppenanruf die Schlüssel, mit denen jedes Mitglied seine eigene Stimme versiegelt. Sie ändern sich, wenn jemand beitritt oder geht. Siehe [[calls#group]].

### setuid {#setuid}

Eine Markierung an einem Programm, die es mit den Rechten seines Besitzers (meist root) laufen lässt, wer es auch startet; setgid tut dasselbe für die Gruppe. OSYR hält eine kurze, geschlossene Liste davon. Siehe [[security-hardening#setuid]].

### Einrichtungscode {#setup-code}

Ein Einmalcode, den der Administrator des Sync-Servers für den Bereich einer Person erzeugt; das erste Gerät der Person tritt damit bei. Siehe [[sync-and-sharing#pairing]].

### SFU {#sfu}

Selective Forwarding Unit: ein Server, der in einem Gruppenanruf die versiegelten Medien jedes Mitglieds empfängt und an die anderen weitergibt, ohne einen Schlüssel. OSYRs ist `osyr-sfu`. Siehe [[calls#group]].

### SIP {#sip}

Das Standardprotokoll von Internet-Telefonanbietern. OSYRs gewöhnliche Telefonanrufe benutzen es. Siehe [[calls#sip]].

### Slash-Befehl {#slash-command}

Eine im Chat getippte Zeile, die mit `/` beginnt (`/update`, `/report`, `/voice`). Der Chat behandelt sie selbst, ohne das Modell. Siehe [[assistant#slash]].

### Slot {#slot}

Meistens eine der zwei Kopien des Systems auf einer installierten Festplatte, A und B: Eine läuft, ein Update wird in die andere geschrieben ([[boot-and-slots#slots]]). Auch gebraucht für ein Gespräch, das llama-server im Speicher hält ([[model-server]]), und für einen Schlüsselplatz eines LUKS-Volumes ([[install-and-first-start]]).

### Bereich {#space}

Zwei Dinge bei OSYR. Das erste Wort nach `osyr`, eine Gruppe verwandter Befehle wie `osyr net` oder `osyr people` ([[osyr-cli]]). Und der Speicher einer Person auf dem Sync-Server, mit einer Größenbegrenzung ([[sync-and-sharing#server]]).

### Veraltet-Markierung {#stale-mark}

Die Datei `/var/lib/osyr/accounts-stale` in einem System-Slot: Sie sagt, dass der andere Slot neuere Konten hat, sodass der nächste Start dieses Slots sie zuerst zusammenführt. Siehe [[updates#accounts-merge]].

### Startpassphrase {#start-up-passphrase}

Die Passphrase des verschlüsselten Volumes `/home`, bei jedem Start einer installierten Festplatte getippt. Sie ist das Schloss des Haushalts; jede Person hat weiterhin ihr eigenes Passwort. Siehe [[install-and-first-start]].

### USB-Stick {#stick}

OSYR, das von dem USB-Stick läuft, auf den es geschrieben wurde: ein System, eine automatisch angemeldete Person namens `osyr`, keine Image-Updates. Vergleiche [[glossary#installed-disk]]. Siehe [[boot-and-slots]].

### STUN {#stun}

Ein kleiner Dienst, der einem Computer seine öffentliche Netzwerkadresse sagt, damit ein Anruf einen direkten Weg versuchen kann. Siehe [[calls#who]].

### sudo {#sudo}

Das Programm, das einen Befehl als root ausführt. Bei OSYR benutzt ein Administrator es mit seinem eigenen Passwort; einige genaue Befehle dürfen ohne eines laufen. Siehe [[security-hardening#sudo]].

### sway {#sway}

Das Programm, das den Desktop und seine Fenster zeichnet (ein Wayland-Compositor). Siehe [[desktop]].

### swayidle und swaylock {#swaylock}

swayidle führt Befehle aus, nachdem der Computer im Leerlauf war; swaylock ist die Bildschirmsperre, die es startet. Siehe [[login-and-session#lock]].

### Aufräumlauf (Sweep) {#sweep}

`osyr-homekey sweep`: entfernt aus dem Kernel den Home-Schlüssel jeder Person, die nicht angemeldet ist. Siehe [[people-and-homes#sweep]].

### sysctl {#sysctl}

Eine Einstellung des laufenden Kernels, wie `kernel.kptr_restrict`. OSYR setzt bei jedem Start eine Liste davon. Siehe [[security-hardening#sysctl]].

### Verunreinigte Runde {#tainted-turn}

Eine Runde, in der der Assistent Text gelesen hat, den jemand anderes geschrieben haben kann (eine Mail, eine Webseite). In einer verunreinigten Runde fragen einige Aktionen die Person erneut, auch wenn sie früher „immer“ gesagt hat. Siehe [[when-you-ask]].

### Drei-Wege-Merge {#three-way-merge}

Die alte ausgelieferte Version einer Datei, ihre neue Version und die Kopie auf der Festplatte vergleichen, um zu erkennen, was das Release geändert hat und was die Person. Code-Updates und Image-Updates benutzen es für Einstellungen. Siehe [[updates#code]].

### Token {#token}

Zwei Dinge bei OSYR. Ein Wortstück, die Einheit, in der ein Sprachmodell Text liest und schreibt und in der sein Kontext gezählt wird ([[model-server]]). Und ein Bestätigungs-Token ([[glossary#confirmation-token]]).

### Werkzeug, Werkzeugaufruf {#tool}

Ein Werkzeug ist etwas, das das Modell auszuführen verlangen darf: der Befehl `osyr`, die Shell, die Fähigkeit einer Falken-Anwendung. Ein Werkzeugaufruf ist die Bitte des Modells, eines auszuführen; ein Wächter entscheidet, ob es läuft. Siehe [[assistant#tools]].

### Spur {#trace}

Die eine Zeile, die jedes OSYR-Werkzeug zu jedem Lauf in `~/.local/state/osyr/tools.log` schreibt: was lief, wie es endete, wie lange es dauerte, nie, was die Person getippt hat. Siehe [[diagnostics#trace]].

### Probestart {#trial}

Der erste Start einer neu installierten Systemversion. Sie wird nur behalten, wenn sich jemand anmeldet und der Desktop und das Modell funktionieren; sonst geht der nächste Start zur vorherigen Version zurück. Siehe [[updates#trial]].

### TURN {#turn-relay}

Ein Relay letzter Instanz, das die versiegelten Medien eines Anrufs weitergibt, wenn sich die zwei Seiten nicht direkt erreichen können. Siehe [[calls#turn]].

### Runde {#turn}

Alles von einer Frage der Person bis zur endgültigen Antwort des Assistenten, mit allen Werkzeugaufrufen dazwischen. Siehe [[assistant#turn]].

### tty1 {#tty1}

Die erste Textkonsole des Computers. Bei OSYR wird dort die Anmeldung gezeigt, auch wenn das Bild grafisch ist. Siehe [[login-and-session#terms]].

### uaccess {#uaccess}

Ein Tag an einem Gerät (Ton, Kamera, Grafik), das nur der Person Zugriff gibt, deren Sitzung am Bildschirm aktiv ist. Siehe [[security-hardening#devices]].

### Variante {#variant}

Ein konkretes Gespräch, gezogen aus einer Benchmark-Familie. Variante *n* ist immer dieselbe Ziehung, sodass zwei Modelle an denselben Gesprächen verglichen werden. Siehe [[tests-and-bench#family]].

### Prüfer {#verifier}

`bench/verify.py`, das ein Benchmark-Gespräch aus dem Zustand der Maschine davor und danach und dem gespeicherten Gespräch beurteilt, nie nach dem, was der Assistent behauptet. Siehe [[tests-and-bench#verify]].

### Versionsvektor {#version-vector}

Eine kleine Tabelle „Gerät: wie viele Änderungen es gemacht hat“, mit jedem synchronisierten Eintrag aufbewahrt, um zu erkennen, welche von zwei Versionen neuer ist oder ob sie in Konflikt stehen. Siehe [[sync-and-sharing#cycle]].

### Ansicht {#view}

Ein Fenster, das der Person das Dokument oder die Liste einer Falken-Anwendung zeigt und sich selbst aktualisiert; der Assistent bekommt nur eine kurze Zusammenfassung. Siehe [[falken-apps#views]].

### Wayland {#wayland}

Das Protokoll zwischen Programmen und dem Bildschirm auf OSYRs Desktop. Siehe [[desktop]].

### WebRTC {#webrtc}

Der Standardweg, wie Browser Sprache und Video direkt zwischen zwei Computern senden. OSYRs private Anrufe benutzen es. Siehe [[calls#who]].

### Vorderes Fenster {#window-in-front}

Das Fenster, das die Person vor sich hatte, als eine Anfrage begann, vom Chat aus swayss eigenen Fokusereignissen festgehalten und nie vom Modell benannt. Das Werkzeug `front` liest nur dieses. Siehe [[voice-anywhere#front]].

### WirePlumber {#wireplumber}

Das Programm, das für PipeWire die Tongeräte auswählt und ihre Lautstärken behält. Es startet mit dem Manager der Person; OSYR repariert seinen Statusordner bei der Anmeldung, und ein WirePlumber-Skript hält die Box vom Mikrofon fern. Siehe [[login-and-session#user-units]].

### X-Wing {#x-wing}

Ein Schlüsselaustausch, der das klassische X25519 mit dem Post-Quanten-ML-KEM-768 kombiniert, sodass aufgezeichneter Verkehr auch gegen einen künftigen Quantencomputer sicher bleibt. Private Anrufe und die Sync-Kopplung benutzen ihn. Siehe [[calls#handshake]].

### Zone {#zone}

Bei den Wächtern die Art von Ort, an dem ein Pfad liegt (zum Beispiel ein versteckter Ort, eine Anmeldedatei, eine Systemdatei), die entscheidet, ob der Assistent ihn lesen oder schreiben darf. Siehe [[guards#zones]].

### zram {#zram}

Swap-Platz, der komprimiert im Speicher liegt, sodass ein Computer ohne Swap-Partition wenig benutzten Speicher zusammenpressen kann, statt einzufrieren. Siehe [[boot-and-slots#zram]].
