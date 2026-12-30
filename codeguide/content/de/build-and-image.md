---
id: build-and-image
title: "Der Build: von diesem Repository zu einem Image"
short: Build & Image
summary: Wie Buildroot, die Defconfig, unsere Pakete und die Post-Build-Skripte dieses Repository zu osyr.img machen und welche Prüfungen einen fehlerhaften Build stoppen.
commit: c938481d
---

## Warum es diesen Baustein gibt {#why}

OSYR ist kein Programm, das man auf einem anderen Linux installiert. Es ist ein ganzes Betriebssystem: ein Kernel, einige hundert Programme, die Dateien in `/etc` und das Modell, das antwortet. All das muss in einem einzigen Festplatten-Image landen, `osyr.img`, das man auf einen USB-Stick kopieren oder auf eine Festplatte schreiben kann. Und es muss jedes Mal gleich herauskommen, auf jeder Maschine, die es baut, damit „das Image der Version 0.60.0“ genau eine Sache bedeutet.

OSYR macht das nicht von Grund auf. Es nutzt **Buildroot**, ein bestehendes Werkzeug, das aus Quellcode ein kleines Linux-System baut: Es lädt jedes Programm herunter, übersetzt es mit einem gemeinsamen Compiler und legt die Ergebnisse in einen Ordner, der zur Wurzel des neuen Systems wird. Dieses Repository ist der **externe Baum** (`BR2_EXTERNAL`) von [[glossary#buildroot|Buildroot]]: ein Ordner mit unseren eigenen Ergänzungen, der neben Buildroot liegt und es nicht verändert. Buildroot selbst liegt nicht hier. Das Makefile lädt beim ersten Mal eine feste Version davon (`BR_VERSION`, 2026.08.1) nach `build/buildroot`.

Alles, was der Build erzeugt, geht nach `build/output`, das nicht zu git gehört. Das Repository enthält das Rezept, in diesen Teilen:

| Teil | Was er sagt | Wo |
| --- | --- | --- |
| Die gewählten Optionen | welche Architektur, welcher Kernel, welche Pakete und welches Image-Layout | {{file:configs/osyr_x86_64_defconfig}} |
| Unsere eigenen Pakete | Programme, die Buildroot nicht hat oder in anderer Form hat | {{dir:package/}}, {{file:Config.in}}, {{file:external.mk}} |
| Unsere Dateien | alles, was unverändert im System landet: Konfigurationen, Skripte, Units | `board/osyr/rootfs-overlay/` (das Overlay) |
| Unsere Prüfungen und Korrekturen | was auf der fertigen Wurzel läuft, bevor sie gepackt wird | {{file:board/osyr/post-build.sh}} |
| Das Festplatten-Layout | wie aus der Wurzel und der Boot-Partition ein Image wird | {{file:board/osyr/genimage.cfg}}, {{file:board/osyr/post-image.sh}} |

## Einen Build starten: das Makefile {#makefile}

Das {{file:Makefile}} ist eine dünne Schicht von Abkürzungen über Buildroot. Die, auf die es hier ankommt:

| Befehl | Was er tut |
| --- | --- |
| `make` | Führt `scripts/disk-guard.sh` aus, dann Buildroot mit `-j` gleich der Zahl der Kerne (`JOBS`). Beim ersten Mal konfiguriert es auch. |
| `make model` | Führt {{file:scripts/download-model.sh}} aus: lädt die Modelle nach `models/` (siehe den Abschnitt „Modelle“ unten). |
| `make menuconfig`, `savedefconfig`, `linux-menuconfig` | Buildroots eigene Menüs, um die Konfiguration zu ändern. |
| `make qemu`, `make qemu-uefi` | Startet `osyr.img` in QEMU (einem virtuellen Computer), BIOS oder UEFI. |
| `make test`, `test-native`, `test-vm`, `test-install` | Führen `tests/run.py` aus: siehe [[tests-and-bench]]. |
| `make prune` | Gibt nur Speicherplatz frei (siehe „Speicherplatz freihalten“ unten). |
| `make clean` | Löscht `build/output`, nicht das heruntergeladene Buildroot. |

Der Build liest die Datei `build/output/.config`. Diese Datei wird aus der [[glossary#defconfig|Defconfig]] erzeugt, und das Makefile erzeugt sie neu, sobald {{file:configs/osyr_x86_64_defconfig}} neuer ist. Ein Kommentar im Makefile sagt, warum: Ein Paket, das in der Defconfig aktiviert war, erreichte einmal das Image nicht, weil die alte `.config` behalten wurde.

## Die Defconfig: die Entscheidungen {#defconfig}

Eine **Defconfig** ist die Kurzform einer Buildroot-Konfiguration: nur die Optionen, die von den Standardwerten abweichen. {{file:configs/osyr_x86_64_defconfig}} liest man von oben nach unten als Liste der Entscheidungen. Die wichtigsten:

- **Baseline x86-64.** Das System wird für den schlichtesten 64-Bit-PC übersetzt, startet also auf jedem 64-Bit-Computer. Die Geschwindigkeit der KI kommt von woanders: siehe llama.cpp in [[build-and-image#externalmk|external.mk]].
- **systemd** als Init-System (`BR2_INIT_SYSTEMD`), das Programm, das jeden Dienst startet.
- **Härtung des Builds:** positionsunabhängige Programme, volles RELRO, starker Stack-[[glossary#protector|Schutz]] und Fortify-Stufe 2 (`BR2_PIC_PIE`, `BR2_RELRO_FULL`, `BR2_SSP_STRONG`, `BR2_FORTIFY_SOURCE_2`). Die Standardwerte von Buildroot brachten das meiste schon mit; es ist aufgeschrieben, damit ein neuer Standardwert keines davon ohne sichtbare Änderung entfernen kann.
- **Ein Ordner pro Paket** (`BR2_PER_PACKAGE_DIRECTORIES`): Buildroot baut mehrere Pakete gleichzeitig, jedes in seiner eigenen Kopie seiner Abhängigkeiten. Das ist schnell und verursacht das eine Problem, vor dem der Build sich schützen muss: siehe [[build-and-image#stale|Veraltete Kopien]].
- **Kernel 6.18.10** mit unserer Konfiguration (nächster Abschnitt), **GRUB** für BIOS und UEFI und die **ext4-Wurzel** von 7168 MB (`BR2_TARGET_ROOTFS_EXT2_SIZE`) mit dem Label `osyr-root`.
- **Wo unsere eigenen Dateien hineinkommen:** `BR2_ROOTFS_OVERLAY` (das Overlay), `BR2_ROOTFS_USERS_TABLES` ({{file:board/osyr/users.txt}}), `BR2_ROOTFS_DEVICE_TABLE` (Buildroots Tabelle und {{file:board/osyr/permissions.txt}}) und die beiden Skripte `BR2_ROOTFS_POST_BUILD_SCRIPT` und `BR2_ROOTFS_POST_IMAGE_SCRIPT`.
- **Bracketed paste** in [[glossary#readline|readline]] (`BR2_PACKAGE_READLINE_BRACKETED_PASTE`), damit ein eingefügter
  Zeilenumbruch keinen Befehl ausführt ([[desktop#editkeys]]).
- **Locales:** Sieben Sprachen werden erzeugt (`BR2_GENERATE_LOCALE`), dieselben sieben wie im Rest von OSYR.
- **Der Browser** ([[build-and-image#browser|OSYR Browser]]): `BR2_PACKAGE_OSYR_BROWSER` und
  `BR2_PACKAGE_OSYR_BROWSER_EXT`, die Bibliotheken, die er braucht und die dem Image fehlten (GTK 3 mit Wayland und X11,
  drei kleine X-Bibliotheken, die Adwaita-Symbole von GTK), das PKCS#11-Modul des Tresors für persönliche Zertifikate
  (`BR2_PACKAGE_OSYR_VAULT_PKCS11`) und `BR2_STRIP_EXCLUDE_DIRS`, damit Buildroots `strip` den Ordner des Browsers so
  lässt, wie er festgelegt wurde.
- **Bibliotheken, die früher die alte Browser-Engine mitbrachte** (v0.77.0): `cog` und WPE WebKit, die Engine des
  früheren Browsers von OSYR, sind aus der Konfiguration verschwunden. Einige ihrer Bibliotheken nutzten auch andere
  Programme, deshalb werden jetzt vier genannt: `BR2_PACKAGE_NGHTTP2` (HTTP/2) und `BR2_PACKAGE_LIBPSL` (die Liste der
  öffentlichen Suffixe, die sagt, welche Cookies eine Seite setzen darf) für `curl` und `git`, `BR2_PACKAGE_BROTLI`
  (Kompression: `curl`, `git`, die WOFF2-Schriften von FreeType, GnuTLS, libass) und `BR2_PACKAGE_DAV1D` (AV1-Video in
  `ffmpeg` und `mpv`).
- **Ein Werkzeug für die Tests** (`BR2_PACKAGE_HOST_OSYR_QJS`): {{dir:package/osyr-qjs/}} baut eine kleine
  JavaScript-Shell nur für den Build-Rechner (QuickJS hinter `osyr-qjs.c`, installiert als
  `build/output/host/bin/osyr-qjs`; nichts kommt ins Image). Darin wird das JavaScript der Browser-Erweiterung
  getestet ([[tests-and-bench]]).

## Die Kernel-Konfiguration {#kernel}

Der Linux-Kernel hat Tausende von Optionen. {{dir:board/osyr/kernel/}} enthält zwei Dateien:

- `kernel_base.config`: eine vollständige Konfiguration (etwa 10.000 Zeilen), Ubuntus eigene Konfiguration für 64-Bit-PCs (Kernel 6.11), aus Ubuntus Dateien erzeugt und nicht von Hand bearbeitet. Ihre Treiber sind **Module**, Treiberdateien, die der Kernel lädt, wenn er die Hardware sieht.
- {{file:board/osyr/kernel/osyr.fragment}}: nur das, was OSYR obendrauf ändert, mit dem Grund neben jeder Zeile. Buildroot legt das Fragment über die Basis (`BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES`).

Die Regel des Fragments steht an seinem Anfang: Treiber werden dort nicht aufgelistet, außer was nötig ist, um die Wurzel **ohne initramfs** einzubinden (das kleine erste System, mit dem andere Linux-Versionen die Festplatte finden). OSYR hat keins, also muss alles, was die Festplatte findet, Teil des Kernels selbst sein: SATA, NVMe, USB-Speicher, die USB-Controller, ext4 und VFAT. Die Kommentare halten die Fehler fest, die das lehrten („eine Wurzel auf einem USB-Stick taucht nie auf“ ohne `xhci-pci`). Der Rest des Fragments hat drei Arten: Geschwindigkeitseinstellungen für die lokale KI (freiwillige Verdrängung, 1000 Hz, Huge Pages auf Anforderung), die Teile, auf denen die Sicherheit des Systems beruht ([[glossary#fscrypt|fscrypt]] für die verschlüsselten Home-Ordner, dm-crypt, [[glossary#seccomp|seccomp]]) und „Härtung, die nichts kostet“ (kein FireWire, kein `/proc/kcore`, strenges DMA, kein debugfs).

**Hyper-V (experimentell).** Seit v0.61.0 hat das Fragment einen Block, um OSYR als Gast von Microsoft Hyper-V laufen zu lassen; das Projekt hat es auf einem echten Hyper-V nicht getestet. Die Basiskonfiguration stammt von Ubuntu, wo `CONFIG_HYPERV` drei Zustände hat (aus, Modul, im Kernel); hier ist es ein Ja/Nein, daher gingen die `=m`-Zeilen für Hyper-V aus der Basis unbemerkt verloren. Das Fragment setzt `CONFIG_HYPERV=y` (das ergibt VMBus, den Bus, über den Hyper-V dem Gast die Geräte zeigt) und baut die synthetische SCSI-Platte fest in den Kernel ein (`CONFIG_HYPERV_STORAGE=y`): ohne initramfs muss der Plattentreiber Teil des Kernels sein. Dafür braucht es auch `CONFIG_SCSI_FC_ATTRS=y`, weil die Regeln des Kernels nicht erlauben, dass das eine eingebaut und das andere ein Modul ist. Netzwerk, Tastatur, Maus, Video (`hyperv_drm`; der ältere Framebuffer-Treiber ist aus), Herunterfahren und Zeitabgleich, Speicher-Ballooning, PCI und vsock bleiben Module, die udev lädt. `scripts/publish.sh hyperv` macht den Download aus dem veröffentlichten Image ([[updates#publishing]]).

## Unsere eigenen Pakete {#packages}

Buildroot kennt Hunderte von Programmen. Die, die es nicht hat oder in anderer Gestalt hat, liegen in {{dir:package/}}: ein Ordner pro Programm, etwa dreißig davon ([[glossary#greetd|greetd]], llama-cpp-asr, sherpa-onnx, [[glossary#swaylock|swaylock]], [[glossary#baresip|baresip]] und mehr). Dieses Kapitel erklärt, wie ein Paket gemacht wird; wofür jedes gut ist, erklärt das Kapitel, das es auflistet.

Ein Paket ist ein kleiner Ordner, zum Beispiel {{dir:package/greetd/}}:

- `Config.in`: der Menüeintrag (`BR2_PACKAGE_GREETD`), sein Hilfetext und was er braucht (`depends on`, `select`).
- `greetd.mk`: das Rezept. Es nennt die Version, woher der Quellcode kommt (`GREETD_SITE`), die Lizenz, die Abhängigkeiten und endet mit einer Zeile, die sagt, welche Art Paket es ist (`generic-package`, `cargo-package` ...). Das Rezept kann Schritte hinzufügen, wie `osyr-pam-home.mk` es mit `OSYR_PAM_HOME_BUILD_CMDS` tut.
- `greetd.hash`: die Prüfsumme des heruntergeladenen Quellcodes. Buildroot weist einen Download zurück, der nicht passt.
- Manchmal Patches (`0001-...patch`-Dateien im Paketordner). `llama-cpp-asr` hat keine: Es baut nur den Server, in einem eigenen Präfix `/opt/asr`.

Ein Paket, dessen Quellcode in diesem Repository liegt, nutzt `SITE_METHOD = local`: {{dir:package/osyr-pam-home/}} baut die C-Datei in seinem eigenen Ordner `src/`.

Zwei Dateien lassen Buildroot die Ordner sehen. {{file:Config.in}} listet die `Config.in` jedes Pakets in je einer `source`-Zeile auf und muss von Hand bearbeitet werden, wenn ein Paket hinzukommt (ihr erster Kommentar sagt das). {{file:external.desc}} gibt dem Baum seinen Namen, `OSYR`, aus dem die Variable `BR2_EXTERNAL_OSYR_PATH` gebildet wird. Eingeschaltet wird ein Paket dann durch eine Zeile `BR2_PACKAGE_..=y` in der Defconfig.

## external.mk: Buildroots eigene Pakete ändern {#externalmk}

{{file:external.mk}} wird von Buildroot nach allen Paketrezepten gelesen. Es bindet zuerst jede `package/*/*.mk` von uns ein und fügt dann Optionen zu Paketen hinzu, die Buildroot schon hat, ohne sie zu kopieren. Seine Änderungen:

- **llama.cpp** (das Programm, das das Modell ausführt) wird mit `GGML_CPU_ALL_VARIANTS` und `GGML_BACKEND_DL` gebaut: Statt eines Programms liefert es eine Familie kleiner Bibliotheken, eine für jede CPU-Generation (AVX1 auf einem alten AMD, AVX-512 auf einem neuen Intel). Beim Start wählt das Programm die schnellste, die die CPU ausführen kann. So ist ein Baseline-Build trotzdem schnell. Das Vulkan-Backend (Grafikkarte) braucht den Shader-Compiler `host-shaderc`, den `external.mk` ebenfalls bestellt. [[model-server]] erklärt, wie das Modell dann läuft.
- **Die Kontrollpunkte von llama-server** (v0.72.0): `LLAMA_CPP_OSYR_CHECKPOINTS`, ein Post-Patch-Hook, wendet die
  Patches in {{dir:board/osyr/patches/llama-cpp}} an (heute einer: Die Kontext-Kontrollpunkte eines Slots werden zusammen mit
  seinem Prompt verworfen), mit `APPLY_PATCHES` von Buildroot, genauso wie die anderen Patch-Ordner unter
  `board/osyr/patches/`. Ein llama.cpp, das gebaut wurde, bevor es den Patch gab, braucht `make llama-cpp-dirclean`. Was der
  Patch behebt, steht in [[model-server#saved-prompts]].
- **foot** (das Terminal): `FOOT_OSYR_URL_LABELS`, ein Post-Patch-Hook derselben Art, wendet die vier Patches in
  {{dir:board/osyr/patches/foot}} an: zwei für die Sprungetiketten des URL-Modus ([[desktop#small]]) und zwei für das Kopieren und für
  das Markieren mit der Maus ([[desktop#editkeys]]). Ein davor gebautes foot braucht `make foot-dirclean`.
- **wmenu** (die Abfragen oben am Bildschirm): `WMENU_OSYR_KEYMAP` wendet die zwei Patches in
  {{dir:board/osyr/patches/wmenu}} an: einen, damit es nicht abstürzt, wenn die Tastatur, die es gestartet hat, weg ist, einen für
  die Bearbeitungstasten ([[desktop#editkeys]]). Ein älterer Build braucht `make wmenu-dirclean`.
- **bash**: `BASH_OSYR_SYSTEM_BASHRC` wendet {{dir:board/osyr/patches/bash}} an, wodurch jede interaktive Shell
  `/etc/bash.bashrc` liest. Es gehört zu `BR2_PACKAGE_READLINE_BRACKETED_PASTE` in der Defconfig; ein älterer Build braucht
  `make bash-dirclean` und `make readline-dirclean`.
- **SQLite** mit Volltextsuche (`-DSQLITE_ENABLE_FTS5`), die die Dokumentensuche braucht und die Buildroot nicht anbietet.
- **CUPS und SANE** (Drucken und Scannen) werden nach der Installation beschnitten: Webseiten, Backends und der Netzwerk-Scanner-Daemon werden gelöscht, übrig bleiben nur treiberloses Drucken und Scannen.
- **Firmware** für einen WLAN-Chip wird zu Buildroots Liste hinzugefügt.

## OSYR Browser: getrennt gebaut, per Hash festgelegt {#browser}

Der Browser von OSYR ist **OSYR Browser**, unser eigener Build des Quellcodes von Mozillas Firefox ESR (den Versionen mit
langer Unterstützung), unter dem Namen und mit den Grafiken von OSYR. Er ist weder mit Mozilla verbunden noch von Mozilla
gebilligt. Buildroot kompiliert ihn nicht: Er hat sein eigenes Rezept, {{dir:browser-build/}}, und der Image-Build
installiert nur das Ergebnis.

- **Das Rezept.** {{file:browser-build/build.sh}} baut in einem Container. Es prüft Mozillas OpenPGP-Signatur des
  Quellcodes gegen einen festgelegten Schlüssel, dann die SHA-512; die heruntergeladenen Compiler sind in
  `browser-build/toolchains.lock` festgelegt. Die Patches in {{dir:browser-build/patches}} und die Dateien in
  `browser-build/branding/osyr/` ändern Name, Grafiken und einige Voreinstellungen. Das Ergebnis ist ein Tarball,
  `osyr-browser-<version>-<number>.tar.xz`, und eine `.json`, die sagt, woraus er gebaut wurde.
  `browser-build/README.md` hat die Einzelheiten und nennt, wo Marken von Mozilla bleiben.
- **Das Paket.** {{file:package/osyr-browser/osyr-browser.mk}} nennt Mozillas Version
  (`OSYR_BROWSER_MOZILLA_VERSION`, 153.9.0esr) und unsere Nummer (`OSYR_BROWSER_RELEASE`, 4). Buildroot sucht die zwei
  Dateien in seinem Download-Ordner und dann auf `https://ccmai.org/osyr/releases/browser` und lehnt sie ab, wenn ihre
  SHA-256 nicht zu `osyr-browser.hash` passen. Der Browser kommt nach `/usr/lib/osyr-browser`, ohne Link in `/usr/bin`
  (OSYRs Startprogramm startet ihn); `release.json`, die Lizenz (MPL-2.0) und ein Hinweis, wo der Quellcode ist, kommen
  nach `/usr/share/osyr/browser/`.
- **Die Erweiterung von Falken.** {{file:package/osyr-browser-ext/osyr-browser-ext.mk}} packt
  `package/falken-browser-ext/firefox/src` und `reader.js` mit {{file:package/falken-browser-ext/firefox/pack.py}} in eine
  XPI, mit denselben Bytes auf jeder Maschine, und legt sie in den Ordner `browser/extensions/` des Browsers. Sie hängt
  nicht vom Paket des Browsers ab: Bei einem Ordner pro Paket würde eine Abhängigkeit eine alte Kopie des ganzen Browsers
  mitbringen. `falken-browser-ext` selbst ist kein Paket mehr, nur noch diese Quellen ([[falken-apps#firefox]]).
- **Die Prüfung.** Danach führt {{file:board/osyr/post-build.sh}} {{file:scripts/check-osyr-browser.py}} aus (Schritt 8
  [[build-and-image#postbuild|der Prüfungen]]).

## Das Overlay und die zwei Tabellen {#overlay}

Das **Overlay** ist ein Ordner, `board/osyr/rootfs-overlay/`, der über die Wurzel des neuen Systems kopiert wird, nachdem alle Pakete installiert sind. Eine Datei `rootfs-overlay/etc/foo` wird zu `/etc/foo`. Fast jedes OSYR-Programm, jede Unit, Einstellung und Seite liegt im Overlay. Deshalb zeigen die anderen Kapitel dieses Leitfadens diese Dateien so, wie sie auf einem laufenden System liegen.

Zwei Tabellen regeln, was eine Dateikopie nicht sagen kann:

- {{file:board/osyr/users.txt}} listet die Konten und Gruppen des Images auf, je eine Zeile: Name, uid, Gruppe, gid, Passwort, Home, Shell, weitere Gruppen. Sie legt die eine Person des USB-Sticks an, `osyr`, mit der festen Nummer 1000 (eine Nummer unter 1000 ließe logind es als Systemkonto behandeln); die Gruppe `osyr-people`, Nummer 990, der jede Person des Computers beitritt ([[people-and-homes]]); das Konto des Bildschirms `osyr-greeter`, ohne Passwort, ohne Home und ohne Shell ([[login-and-session]]); und das Konto des WLAN-Suchers `osyr-wififind`, ein Systemkonto in keiner Gruppe (eine D-Bus-Richtliniendatei lässt es nur aufrufen, was es braucht), ebenfalls ohne Passwort, Home und Shell ([[everyday-tools#wififind]]); und `osyr-firefox`, Nummer 971, das Konto des Browser-Installers der Versionen v0.69.0 bis v0.76.0 (jetzt steckt der Browser im Image): Ihm gehört noch `/home/.osyr/firefox`, das der vorige Systemplatz braucht, falls der Rechner zu ihm zurückkehrt. Niemand ist in den Gruppen `audio`, `video` oder `render`: Die Person am Bildschirm bekommt Soundkarte, Kamera und GPU von logind.
- {{file:board/osyr/permissions.txt}} setzt Besitzer und Modi. Der Build läuft ohne root, kann also kein `chown` ausführen; die Tabelle wird angewendet, wenn das Image gepackt wird. Sie macht `unix_chkpwd` setuid (die Bildschirmsperre braucht das), hält das Diagnose-Token nur für die Personen lesbar (Gruppe 990), setzt das Home der USB-Person auf 0700 und **entfernt setuid** bei Programmen, die es nicht brauchen (`chfn`, `chage`, `newgrp`, BusyBox selbst, `passwd` ...). Jede Zeile trägt ihren Grund. `tests/hardening_cases.py` liest die Liste.

{{file:board/osyr/busybox.fragment}} ist dieselbe Idee für BusyBox, die kleine Menge von Grundbefehlen: Es schaltet `chpasswd` ein (das Programm des ersten Starts setzt ein Passwort, ohne es in eine Befehlszeile zu schreiben) und `tar` mit `-z`, `-j` und `-J`, weil Menschen und Modelle zuerst `tar -czf` tippen.

## post-build.sh: die Prüfungen an der fertigen Wurzel {#postbuild}

Buildroot führt {{file:board/osyr/post-build.sh}} aus, sobald der Wurzelordner vollständig ist und bevor er gepackt wird. Es erledigt zwei Aufgaben: Es vervollständigt das System, und es **stoppt den Build, wenn etwas nicht stimmt**. Die Prüfungen gibt es, weil jede ein tatsächlich falsch gebautes Image aufgedeckt hat. Ungefähr in der Reihenfolge des Skripts:

1. **Zeilenenden und Modi.** Skripte, die unter Windows bearbeitet wurden, können mit CRLF-Zeilenenden ankommen, und ihre erste Zeile schlägt dann fehl. Das Skript entfernt `\r` aus den `osyr`-Programmen, den Python-Dateien des Pakets `osyr` und dem Shell-Profil und setzt erst danach das Ausführungsbit. Kompilierte Programme werden in diesem Durchgang übersprungen: Das Entfernen von 0x0d-Bytes hat eins in den Versionen 0.54 und 0.55 kaputt gemacht. Veraltete `__pycache__`-Ordner werden gelöscht. Außerdem installiert es `scripts/sign-release.sh` als `/usr/lib/osyr/sign-release.sh` ([[updates#publishing]]). Es löscht auch die Dateien des alten Browser-Aktualisierers (in v0.77.0 entfernt), die ein von einer früheren Version behaltener Build-Ordner noch enthielte, weil das Overlay ohne Löschen über das Ziel kopiert wird. Danach **bricht es den Build ab, wenn die alte Browser-Engine noch im Ziel liegt** (`cog`, `cogctl`, `WPEWebDriver`, `libcog*`, `libwpe*`, `libWPE*` oder `wpe-webkit-*` unter `/usr/bin` oder `/usr/lib`). Buildroot löscht die Dateien eines aus der Konfiguration genommenen Pakets nicht, deshalb lässt sich ein vor v0.77.0 erzeugter Build-Ordner nicht weiterverwenden: Der erste Build beginnt mit einem sauberen Ziel (`make clean`, dann `make`).
2. **Die Shell-Dateien jeder Person.** Es kopiert `usr/share/osyr/skel/` nach `/home/osyr` (die USB-Person) und nach `/etc/skel` (womit das Home jeder neuen Person beginnt). Es stoppt, wenn `/etc/skel/.bash_profile` fehlt. Siehe [[install-and-first-start]].
3. **Die CPU-Varianten von llama.cpp** werden nach `/usr/lib/ggml` verschoben, wo das Programm sie sucht. Wird keine gefunden, warnt es, dass `external.mk` geprüft werden sollte.
4. **Die Modelle** (siehe [[build-and-image#models|Modelle]]). Das Sprachmodell wird geprüft: Das Skript liest die in `scripts/download-model.sh` festgelegten Dateinamen und SHA-256-Summen und kopiert beide Dateien nach `/usr/share/osyr/models/stt`. Fehlt eine oder hat sie die falsche Summe, bricht der Build ab, denn ein Image ohne sie kann gar nicht zuhören. `OSYR_NO_STT=1` baut ein Entwicklungs-Image ohne sie, mit einer Warnung.
5. **SQLite hat FTS5.** Hat die Bibliothek kein `fts5vocab`, stoppt der Build.
6. **systemd wurde mit ACL gebaut.** Die Prüfung sucht ` +ACL ` in der Bibliothek von systemd und die `uaccess`-Regel in `73-seat-late.rules`. Ohne sie hat niemand Ton, Kamera oder GPU. Sonst stoppt der Build.
7. **Keine veralteten Kopien** eines neu gebauten Pakets: Es führt `scripts/per-package-stale.py` aus und stoppt, wenn das fehlschlägt.
8. **OSYR Browser ist vollständig.** Ist der Browser aktiviert, macht das Skript `/usr/lib/osyr-browser` wieder zum entpackten Paket (Buildroots RPATH-Schritt hatte eine Bibliothek umgeschrieben), behält dabei Falkens XPI und führt {{file:scripts/check-osyr-browser.py}} aus. Der Build stoppt, wenn der Ordner nicht genau das ist; wenn eine Bibliothek oder Symbolversion fehlt, die der Browser braucht (auch die, die er erst im Betrieb für Bild, Ton und Video lädt); wenn die Erweiterung, `release.json`, die Richtliniendatei oder das Manifest für Native Messaging fehlt oder nicht zum Rest passt; oder wenn das PKCS#11-Modul des Tresors nicht eingerichtet ist.
9. **/home enthält nur `osyr`.** Das `/home` des Ziels darf nur den Ordner der USB-Person enthalten. Alles andere ist ein Überbleibsel (ein Testprogramm schrieb einmal einen fremden Ordner dorthin, und er landete in einem Image), und der Build stoppt und nennt es. Die Prüfung schaut nur nach; sie löscht nichts (`tests/buildchecks_cases.py`). Dieselbe Prüfung stoppt den Build bei einem unerwarteten Eintrag auf oberster Ebene des Ziels (ein fremder Ordner wie ein leeres `/h`, oder ein versteckter; erlaubt ist nur, was Buildroot und dieser Baum dort ablegen) und bei jedem Ordner `/run/user`, denn der Sitzungsordner von niemandem wird ausgeliefert.
10. **Schriftordner werden jetzt datiert**, damit der Schriftcache jeder Person nach einem Update neu gelesen wird.
11. **Die Version.** Es liest den neuesten Eintrag von `web/changelog.html` (zum Beispiel `v0.60.0`). Trägt der Commit ein `v*`-Tag mit einer anderen Nummer, stoppt der Build: Es gibt eine einzige Quelle der Wahrheit. Es schreibt die Version, den Commit, das Datum und ob der Baum sauber war (`DIRTY=`) nach `/etc/osyr/build-info` und setzt OSYRs Namen und Version in `os-release`. Der Code-Updater beginnt bei diesem Commit ([[updates]]).
12. **Das Diagnose-Token.** Existiert `local/diag.token` (es ist nicht in git), wird es installiert; sonst wird eine leere Datei erzeugt und das Skript warnt, dass keine Berichte hochgeladen werden können.
13. **Ton.** Links, die PipeWire (den Sound-Server) mit der Sitzung jeder Person starten, und der alte PulseAudio-Daemon ausgeschaltet.
14. **Dienste und Sicherheit.** Es aktiviert den Modelldienst, die Bereinigung der Linger-Dateien, `cron`, die Netzwerk- und Bluetooth-Dienste; maskiert den Druck-Socket (in einem Test offen gefunden); lässt `/etc/resolv.conf` auf systemd-resolved zeigen; schreibt eine Firewall-Regel, sodass nur Avahi mDNS senden darf; macht SSH schlüsselbasiert und ohne root-Anmeldung, falls es je eingeschaltet würde (es ist aus); und stellt sicher, dass `sudo` `/etc/sudoers.d` liest.
15. **GRUB.** Es löscht Buildroots generische `grub.cfg`, die die Suche nach unserer verwirrte.
16. **Die Optionen des Kernels.** Es kopiert die `CONFIG_`-Zeilen des gebauten Kernels nach `/usr/share/osyr/kernel.config`, damit ein Update oder Rollback ein System ablehnen kann, dessen Kernel die verschlüsselten Home-Ordner nicht öffnen kann ([[updates]]).
17. **GRUB für die interne Festplatte.** Mit `grub-mkimage` baut es ein zweites GRUB, für BIOS und für UEFI, das nach `/osyr/grub/grub.cfg` sucht statt nach der `/boot/grub/grub.cfg` des USB-Sticks. Sie landen in `/usr/lib/osyr/boot`, und `osyr-install` kopiert sie auf die Festplatte. Sind Stick und installierte Festplatte beide eingesteckt, startet jede ihr eigenes System. Siehe [[boot-and-slots]] und [[install-and-first-start]].

## Beim Build heruntergeladene Modelle {#models}

Ein Computer ohne Netz muss trotzdem einen Assistenten haben, also stecken die Modelle **im Image**. Sie sind zu groß für git (`.gitignore` lässt sie aus), deshalb liegen sie im Ordner {{dir:models/}}, in dem nur eine `.gitkeep` verfolgt wird.

{{file:scripts/download-model.sh}} (`make model`) füllt ihn:

- das Sprachmodell, Qwen3.5-4B in Q4_K_M, und seine Vision-Datei, gespeichert als `Qwen3.5-4B-mmproj-F16.gguf`, von Hugging Face;
- das Spracherkennungsmodell, Cohere Transcribe 2.0 Nano: der Decoder (Q4_K_M, 54 MB) und der Audio-Encoder (`mmproj-...Q8_0.gguf`, 383 MB) in `stt/`, auf einen Commit des ggml-org-Repositorys festgelegt und per SHA-256 geprüft;
- das Embedding-Modell für die Dokumentensuche (`embed/granite-embedding-107m-multilingual-Q8_0.gguf`);
- eine Piper-Stimme für jede der sieben Sprachen, in `piper/<Sprache>/`, ausgewählt mit Lizenzen, die jede Nutzung erlauben.

Seine Funktion `get` überspringt eine Datei, die schon da ist, setzt mit `curl -C -` fort und löscht, wenn eine Prüfsumme (`sha256`) vorliegt, den Download, falls sie nicht passt. Die Piper-Stimmen tragen ihre Prüfsummen in der Liste `PIPER_VOICES`.

Das Image liefert **ein** Agent-Modell: das, das `etc/osyr/llama.conf` in `MODEL=` und `MMPROJ=` nennt. Bei diesem Commit ist es das feinabgestimmte `Qwen3.5-4B-osyr-p5-Q4_K_M.gguf`, das `make model` nicht herunterlädt (es stammt aus den Trainingsläufen). Ist das genannte Modell nicht in `models/`, kopiert `post-build.sh`, welche `.gguf`-Dateien es auch findet, und gibt eine Warnung aus, und der Modelldienst wählt selbst eines. Das Agent-Modell ist der größte Teil des Images. Siehe [[model-server]].

## Veraltete Kopien in den Paketordnern {#stale}

Mit einem Ordner pro Paket baut jedes Paket in einer Kopie seiner Abhängigkeiten. Wenn Buildroot eine Bibliothek neu baut, erneuert es den eigenen Ordner der Bibliothek, aber jedes Paket, das von ihr abhängt, behält die **alte** Kopie. Am Ende führt Buildroot alle Ordner in alphabetischer Reihenfolge zur endgültigen Wurzel zusammen, sodass die alte Kopie des letzten Pakets gewinnen kann. Das ist passiert: SQLite ohne FTS5 wurde in zwei Versionen ausgeliefert; und systemd wurde mit ACL-Unterstützung neu gebaut, aber das Image nahm die alte Kopie, die 59 andere Pakete noch hielten, sodass das Test-Image kein Mikrofon und keine Kamera hatte.

{{file:scripts/per-package-stale.py}} findet das. Es liest die Liste der installierten Dateien jedes Pakets und vergleicht für jede Datei, die genau ein Paket installiert hat, mit der Kopie im Ordner jedes anderen Pakets. Eine andere Datei oder eine andere Art von Ding ist alt. Es gibt jede aus und endet mit 1. Mit `--fix` ersetzt es die alte Datei durch die Datei des Besitzers (als neue Datei: Die Ordner teilen Dateien über harte Links, und ein Schreiben durch einen würde die anderen ändern). Es schreibt nie durch einen Link, der aus dem Ordner hinausführt. Es prüft nur das Target, weil nur das Target das Image erreicht. Nach `--fix` wieder `make` ausführen.

## Speicherplatz freihalten {#guard}

Ein vollständiger Build braucht etwa 80 GB, und die Festplatte lief einmal mitten in einem Build voll. {{file:scripts/disk-guard.sh}} läuft vor jedem `make`:

1. Es löscht, was sich neu erzeugen lässt und nicht mehr benutzt wird: Build-Ordner von Paketen, die verschwunden sind oder die Version gewechselt haben (gefunden mit Buildroots `show-info`), ältere Images in `build/`, die weder das veröffentlichte noch das aktuelle sind, Kopien früherer Releases außer der letzten, alte Web-Kopien außer den letzten drei und die Arbeitsordner einer unterbrochenen VirtualBox-Umwandlung.
2. Es verlangt freien Platz: `OSYR_MIN_FREE_GB`, 30 GB, wenn `build/output/build` existiert, 100 GB für einen Build von Grund auf. Ist weniger da, beginnt der Build nicht, und das Skript listet die größten Posten auf.

`make prune` führt nur Schritt 1 aus.

## Der wöchentliche Build {#weekly}

*Neu in v0.72.0: Skripte des Projekts; nichts im Image hängt von ihnen ab.* Zwei Programme laufen auf dem Build-Server, als Benutzer-Units des Build-Kontos (die Units liegen in {{dir:scripts/weekly/}}; nichts installiert sie, `docs/WEEKLY-BUILD.md` sagt, wie man sie ein- und ausschaltet). Sie gehören nicht zum Image. Der Entwurf steht in diesem Dokument; hier ist die Karte des Codes.

- {{file:scripts/weekly-review.py}} läuft jeden Tag um 06:00 (`osyr-weekly-review.timer`). Für jedes Paket des Images und für das, was OSYR außerhalb von Buildroot festlegt (Buildroot selbst, den Kernel, OSYR Browser, die Modelle), holt es die Version aus Buildroots eigenem `make show-info` in einem Wegwerf-Ordner, die neueste Version des Ursprungs und die bekannten CVEs und schreibt `review.json` und `review.txt` nach `~/.local/state/osyr-weekly`. Es liest den Baum nur. Mit `--mail-on-change` schickt es nur dann eine Mail, wenn etwas Neues Aufmerksamkeit braucht.
- {{file:scripts/weekly-build.py}} läuft sonntags um 23:00 (`osyr-weekly-build.timer`). Es wendet von sich aus nur **sichere** Updates an: einen Buildroot-Punkt-Release derselben Serie, dessen signiertes Git-Tag gegen die Schlüssel in {{file:scripts/weekly/trusted-signers.txt}} geprüft wird und dessen neuer Baum keine Option, kein Paket, keine Lizenz und keinen Hash ändert, auf die wir uns stützen, und eine Kernel-Patchstufe, deren sha256 aus der signierten Liste von kernel.org stammt. Alles andere wird nur als „braucht eine Person“ gemeldet. Es arbeitet auf einem Zweig `weekly-YYYYMMDD`, baut, startet das Image in QEMU und schickt den Bericht per Mail. Schlägt etwas fehl, baut es den Ordner auf den letzten guten Commit zurück. Es veröffentlicht, signiert, pusht oder mergt nie.
- **OSYR Browser** ist die dritte Art sicherer Aktualisierung: eine neuere ESR-Version mit derselben Hauptnummer oder
  eine Änderung in `browser-build/`. Die Sonntagsaufgabe baut ihn zuerst, in einem Container ohne root
  ({{file:scripts/weekly/osyr-weekly-browser.service}}), und übernimmt dann die neue Version und ihre SHA-256 in
  `package/osyr-browser/`. Eine neue Hauptserie oder eine Version, die nicht in `toolchains.lock` steht, wartet auf einen
  Menschen. Kann der Browser nicht gebaut werden, behält das Image den vorigen, und der Bericht sagt es.
- {{file:scripts/weekly-guard.py}} ist das kleine Stück, das der Rest des Repositorys aufruft: Es sagt, ob der wöchentliche Build den Build-Ordner hält (eine Sperre im Zustandsordner und die Datei `build/WEEKLY-BUILD-RUNNING`, die bleibt, wenn ein Lauf stirbt). `scripts/publish.sh` ruft es für `img`, `vbox` und `hyperv` auf ([[updates#publishing]]) und `tests/run.py` für `vm`, `install` und `all` ([[tests-and-bench#qemu]]); beide halten mit dem Grund an, wenn es mit 1 endet. Die eigene Startprüfung des wöchentlichen Builds gibt das Kennzeichen des Laufs weiter (`OSYR_WEEKLY_TOKEN`), das die Markierung trägt.

:::why
Ein Build von Grund auf dauert Stunden und überschreibt `build/output`, den Ordner, den auch das Veröffentlichungsskript und die Image-Tests benutzen. Eine Sperre und eine sichtbare Markierung machen „niemand sonst benutzt den Ordner in der Zwischenzeit“ zu einer Regel des Codes statt einer Gewohnheit, und ein Lauf, der gestorben ist, lässt die Markierung zurück, sodass dem Ordner nicht getraut wird, bis eine Person nachgesehen hat.
:::

## post-image.sh und genimage: das Image {#image}

Am Ende hat Buildroot die ext4-Wurzeldatei (`rootfs.ext4`) und führt {{file:board/osyr/post-image.sh}} aus. Es bereitet die Boot-Partition vor und ruft dann Buildroots Werkzeug `genimage` mit {{file:board/osyr/genimage.cfg}} auf:

- Die Boot-Partition enthält Buildroots GRUB für UEFI, den Kernel `bzImage` und OSYRs `grub.cfg`, in der `@ROOT@` durch `PARTUUID=a105a105-02` ersetzt ist (die Festplattensignatur plus Partition 2). Die `grub.cfg` wird an **zwei Orte** geschrieben, `/boot/grub/` für BIOS und `/EFI/BOOT/` für UEFI: Mit nur der von Buildroot gab UEFI einen schwarzen Bildschirm.
- `genimage.cfg` macht ein einziges Festplatten-Image, das sowohl auf BIOS als auch auf UEFI startet (hybrid): GRUBs ersten Sektor (nur seine ersten 440 Bytes, sodass Festplattensignatur und Partitionstabelle unberührt bleiben), dann GRUBs Kern in der Lücke vor der ersten Partition, eine 64-MB-FAT-Partition `OSYR_EFI` (Typ 0xEF) bei 1 MB und die ext4-Wurzel als Partition 2.

Das Ergebnis ist `build/output/images/osyr.img`. Was `grub.cfg` beim Start tut, steht in [[boot-and-slots]]. Das Image zu veröffentlichen und zu signieren ist eine andere Aufgabe ([[updates]]); ebenso die VirtualBox-Appliance, die `scripts/publish.sh` erzeugt.

:::why
Alles, was sich beim Bauen prüfen lässt, wird dort geprüft, und der Build stoppt. Ein Image, das auf stille Weise falsch ist (keine Volltextsuche, kein Ton, eine alte Kopie einer Bibliothek), ist auf einem Computer viel teurer zu finden, als es hier abzulehnen. Die meisten Prüfungen in `post-build.sh` tragen einen Kommentar mit dem Fehler, der sie verursacht hat.
:::
