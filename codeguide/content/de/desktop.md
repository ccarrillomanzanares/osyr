---
id: desktop
title: "Der Desktop: sway, die Leiste, das Aussehen und Barrierefreiheit"
short: Desktop & Aussehen
summary: Die grafische Sitzung nach der Anmeldung: sway und seine Konfiguration, die obere Leiste, Themen und Akzentfarben, Benachrichtigungen, der Verlauf der Zwischenablage, Bildschirme, Leerlauf und Barrierefreiheit.
commit: 9db4fdde
---

## Warum es diesen Baustein gibt {#why}

Nach der Anmeldung ([[login-and-session]]) braucht die Person einen Bildschirm, auf dem sie arbeiten kann: Fenster, eine Leiste mit Uhrzeit und Akku, Benachrichtigungen, eine Zwischenablage, eine Möglichkeit, die Größe des Bildschirms zu ändern oder ihn zu sperren, und, für Personen, die einen Bildschirm nicht lesen oder schlecht sehen können, Wege, ihn sprechen zu lassen oder zu vergrößern. OSYR baut all das aus kleinen Standard-[[glossary#wayland|Wayland]]-Programmen und verklebt sie mit einigen OSYR-Programmen. Zwei Regeln prägen den Kleber:

- **Nur fester Text.** Ändert ein Befehl das Aussehen, die Tastatur oder den Zoom, schreibt er eine Konfigurationsdatei aus Tabellen im Code. Nichts, was die Person (oder der Assistent) tippt, wird in eine Datei kopiert, die [[glossary#sway|sway]] oder [[glossary#foot|foot]] liest.
- **Die Datei des Systems gewinnt.** Jedes Programm wird mit der eigenen Einstellungsdatei des Systems gestartet (zum Beispiel startet `osyr-term` foot mit `/etc/xdg/foot/foot.ini`), sodass eine im Home-Ordner liegen gelassene Datei sie nicht ganz ersetzen kann.

Hier benutzte Wörter: **Wayland** ist das Protokoll zwischen Programmen und Bildschirm; **sway** ist ein Wayland-*[[glossary#compositor|Compositor]]* (das Programm, das Fenster platziert und den Bildschirm zeichnet) und der Desktop von OSYR; **foot** ist das Terminal; **mako** zeigt Benachrichtigungen; **swayidle** führt Befehle aus, nachdem der Computer im Leerlauf war. Der Sperrbildschirm selbst steht in [[login-and-session]].

## Die Karte dieses Bausteins {#map}

| Aufgabe | Programm | OSYRs Teil |
| --- | --- | --- |
| Fenster, Tasten, Arbeitsbereiche | sway | {{file:board/osyr/rootfs-overlay/etc/sway/config}} |
| die Leiste | die Leiste von sway | `osyr-status` |
| das Aussehen | sway, foot, mako, swaylock | `theme.py`, `osyr ui theme`, `osyr ui accent` |
| der Startbildschirm des Chats | das Terminal | `welcome.py`, `osyr ui welcome` |
| Benachrichtigungen | mako | `notify.py` |
| Verlauf der Zwischenablage | wl-clipboard | `clipboard.py` |
| Bildschirme | Ausgaben von sway, wl-mirror | `display.py`, `screenlayout.py`, `outputset.py` |
| Leerlauf, Sperre, Schlaf | swayidle, swaylock | `idle.py`, `osyr-idle` |
| Bildschirmaufnahme | wf-recorder | `screen.py` |
| Barrierefreiheit | sway, foot, mako | `a11y.py` |

:::map
:::

## sway und seine Konfiguration {#sway}

{{file:board/osyr/rootfs-overlay/etc/sway/config}} ist die Hauptdatei von sway, in der Syntax des Fenstermanagers i3. Sie setzt die Super-Taste als Modifikator (`$mod`, Mod4), das Terminal (`$term` ist `osyr-term`), die Tastatur (`xkb_layout es` und Tastenwiederholung), das Touchpad und Xwayland (ein Helfer, mit dem alte, nur für X11 gemachte Programme laufen; er startet nur, wenn eines danach fragt). Dann bindet sie das Aussehen ein, belegt die Tasten und startet die Helfer der Sitzung:

- **Tasten.** Super+Enter öffnet ein Terminal; Super+C den Assistenten; Super+D einen Launcher (`osyr-menu`); Super+O den Browser (Super+T einen neuen Tab); Super+Umschalt+B den anderen Browser ([[the-box#other-browser]]); Super+V den Verlauf der Zwischenablage; Super+F1 die Hilfe; Druck einen Screenshot; Super+Leertaste (gehalten) spricht mit dem Assistenten; Super+Links und Super+Rechts wechseln den Tab des Browsers (und bewegen den Fokus bei jedem anderen Fenster), Super+Umschalt+O zeigt oder verbirgt die Adresszeile der Tab-Leiste und Super+Umschalt+P heftet den Tab an, der gerade zu sehen ist ([[falken-apps#tabbar]]); Super+Strg+L sperrt den Bildschirm; Super+Umschalt+E meldet ab (`osyr-logout`, das zuerst fragt und die offenen Fenster auflistet, [[login-and-session#logout]]); die Lautstärke- und Helligkeitstasten rufen `osyr audio` und `osyr ui` auf. Mit `--locked` markierte Tasten funktionieren auch auf dem gesperrten Bildschirm: Helligkeit, Lautstärke und Stummschaltung, einen Anruf annehmen oder auflegen, eine Bildschirm- oder Meeting-Aufnahme anhalten und den Bildschirm vorlesen (was dort nur sagt, dass der Bildschirm gesperrt ist).
- **Regeln für Fenster.** Browserfenster gehen in Tabs auf Arbeitsbereich 2 (ein cog-Fenster wird dorthin verschoben; seit v0.71.0 wird die Person dabei nicht mehr mitgeschaltet); die Fenster von Falken-Anwendungen (foot-Fenster mit dem Namen `falken-view`) öffnen sich, ohne die Tastatur zu nehmen, sodass die Person weitersprechen kann ([[falken-apps]]); das Fenster des Passwort-Tresors und das Fragefenster des Meetings schweben über jedem Arbeitsbereich. Super+A führt `osyr-voice ask` aus, das schwebende Eingabefenster (App-Id `osyr-ask`), das in der Mitte des Bildschirms schwebt und sich nie auf dem gesperrten Bildschirm öffnet ([[voice-anywhere#prompt]]).
- **Start** (`exec`-Zeilen): `osyr clipboard watch`, `osyr screen layout watch` (unten, Bildschirme), `osyr a11y apply` (`exec_always`: bei jedem Start und Neuladen), `osyr-idle`, `mako`, die Wiederherstellung von Erinnerungen und Routinen, der Mikrofonpegel, der Hinweis auf ein nicht behaltenes Update und zuletzt das Konsolenfenster, `osyr-console`, in einem Terminal mit dem Titel „OSYR“.
- **Zusätzliche Dateien.** Die Konfiguration endet damit, `/etc/sway/config.d/*` einzubinden (die des Systems: nur {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}}) und `~/.config/sway/config.d/*` (die der Person und die Dateien, die OSYRs Befehle dorthin schreiben: `10-osyr-keyboard.conf`, `30-osyr-theme.conf`, `40-osyr-a11y.conf`, `50-osyr-displays.conf`). Die Dateien werden in dieser Reihenfolge gelesen, sodass eine spätere eine frühere überschreibt: Hoher Kontrast (40) gewinnt immer gegen das Aussehen (30).

`osyr-session` startet sway ([[login-and-session]]). Die Pakete stammen aus dem eigenen sway, [[glossary#cage|cage]], foot und wlroots von [[glossary#buildroot|Buildroot]] (siehe `configs/osyr_x86_64_defconfig`) und OSYRs kleinen in `package/` (unten).

## Die Leiste: osyr-status {#bar}

sway führt eine Statusleiste aus. In `/etc/osyr/theme/sway.conf` ist das `status_command` der Leiste {{file:board/osyr/rootfs-overlay/usr/bin/osyr-status}}, ein lang laufender Python-Prozess, der alle 5 Sekunden eine Zeile ausgibt (oder sofort, wenn er das Signal SIGUSR1 bekommt, das Sprach- und Tastenbefehle senden). In den dunklen und hellen Aussehen spricht er das JSON-Protokoll von swaybar, mit Farben und Blöcken; im klassischen Aussehen gibt er den einfachen einzeiligen Status von früher aus. Er zeigt, wenn relevant: die benutzte Kamera und das Mikrofon, `● ASK`, solange das echte schwebende Eingabefenster oben ist (nur für das Fenster, das der Chat gestartet hat, `ask.live_window`), den Assistenten (bereit, startet oder aus beim lokalen Modell; Anbieter und Modell bei einem entfernten), wie voll der Kontext des Chats ist, Netzwerk, Lautstärke, Akku, Temperatur, freien Speicher und die Uhrzeit. Das Netzwerk benutzt `osyr.net`, dieselben Funktionen wie `osyr net status` (`net.connection()`: `ip` und die Objekte von iwd über D-Bus, je 15 s; ein neuer Grund, warum es nichts sagen kann, geht einmal ins Protokoll der Leiste). Die Wörter kommen in der Sprache des Systems (`theme.bar_words`). Einen entfernten Assistenten benennt {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#remote_label}} („VPS QWEN4 35B“: der Anbieter und ein kurzer Modellname, `short_model()`), das auch der Startbildschirm des Chats benutzt, sodass beide ihn gleich nennen.

## Das Aussehen: Themen und Akzent {#look}

Es gibt vier Aussehen: `dark` (der Standard), `light`, `contrast` (hoher Kontrast) und `classic` (das alte grüne Phosphor, Leiste unten). Es gibt acht Akzentfarben (`blue`, `green`, `teal`, `orange`, `pink`, `purple`, `amber`, `phosphor`). Die Wahl der Person liegt in `~/.config/osyr/theme.conf` (`THEME=`, `ACCENT=`), geschrieben von `osyr ui theme` und `osyr ui accent` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#theme_cmd}} und {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#accent_cmd}}); das Installationsprogramm schreibt sie auch, aus der des Sticks, für die erste Person auf der Festplatte ([[install-and-first-start#carry]]). `contrast` wird nicht in `theme.conf` gespeichert: Es ist der Schalter der Barrierefreiheit (`osyr a11y contrast`) über einem der anderen Aussehen, und `theme.effective()` kombiniert sie.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py}} enthält die Tabellen: `PALETTES` (Farben von dunkel und hell), `ACCENTS` (eine Farbe für dunkel und eine für hell), `ANSI` (die 16 Farben der Terminals), Schriften (`UI_FONT` Inter, `TERM_FONT` JetBrains Mono, `MONO_FONT` DejaVu Sans Mono) und die klassischen Werte. Daraus erzeugt eine Funktion, `sway_text`, den Text des Aussehen-Abschnitts von sway; der Text des Standard-Aussehens ist die Datei {{file:board/osyr/rootfs-overlay/etc/osyr/theme/sway.conf}}, zwischen „generated“-Markierungen, und ein Test prüft, dass die Datei dem entspricht, was die Funktion schreibt. Ändert sich das Aussehen, tut `apply_session`:

1. schreibt `~/.config/sway/config.d/30-osyr-theme.conf` (`write_sway`, über `atomic_write`: eine temporäre Datei, dann ein Umbenennen, sodass nie eine halb geschriebene Datei existiert; `changing()` nimmt eine Sperre, damit zwei gleichzeitige Änderungen beide bestehen bleiben);
2. schreibt die Barrierefreiheitsdatei neu, deren Leistenschrift dem Aussehen folgt;
3. lädt sway (samt Leiste) neu, wenn sich eine Datei geändert hat, und aktualisiert die Abstände und Ränder schon geöffneter Fenster;
4. färbt, sofern hoher Kontrast nicht an ist, die offenen Terminals mit den Standard-Farb-Escape-Sequenzen (OSC 4, 10, 11, 12) um, die in ihre eigenen Terminals geschrieben werden (`recolour_terminals`);
5. sagt [[glossary#mako|mako]], welchen Modus es benutzen soll (`makoctl mode`, `mako_mode`).

Neue Terminals bekommen ihre Farben von `osyr-term`, das foot die Palette als `-o`-Optionen gibt. Der Sperrbildschirm liest dieselbe Datei ([[login-and-session]]). Nach jeder Änderung kopiert `login.sync_later` das Aussehen in den Spiegel des Anmeldebildschirms ([[login-and-session#login-py]]). Außerhalb einer grafischen Sitzung wird die Änderung gespeichert, und der Befehl sagt „(from the next login)“ (ab der nächsten Anmeldung).

### Schriften {#fonts}

Inter (Oberfläche) und JetBrains Mono (Terminals) sind einzelne variable Schriftdateien, die von Buildroot-Paketen geholt werden ({{file:package/inter-font/inter-font.mk}}, {{file:package/jetbrains-mono-font/jetbrains-mono-font.mk}}); Noto Color Emoji kommt aus {{file:package/noto-emoji/noto-emoji.mk}}. {{file:board/osyr/rootfs-overlay/etc/fonts/local.conf}} sagt fontconfig, dass der Name „Inter“ „Inter Variable“ bedeutet und dass DejaVu Sans Mono und dann die farbige Emoji-Schrift die Ersatzschriften für Zeichen sind, die einer Schrift fehlen. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fontcache.py#refresh}} führt nach jedem neuen Image einmal `fc-cache` aus (bei der Anmeldung, aus `osyr-skel-sync`), weil die neuen Schriften eines aktualisierten Images hinter einem veralteten Cache unbemerkt geblieben waren.

## Der Startbildschirm des Chats {#welcome}

Was der Chat beim Öffnen zeigt, wird wie das Aussehen gewählt: `osyr ui welcome summary|greeting|brand`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#welcome_cmd}}), für jede Person gespeichert in
`~/.config/osyr/welcome.conf` (`WELCOME=`) und streng gelesen: alles andere ist `summary`, die Voreinstellung. `summary` begrüßt
die Person nach der Tageszeit und zeigt immer drei Karten, auch auf einem neuen, leeren Computer: HEUTE (die nächsten Kalendereinträge, oder „Nichts heute oder morgen“ und eine Beispielanfrage), MAIL (die neuen Mails der lokalen Kopie, oder „Nichts Neues“ und wann zuletzt abgerufen wurde, oder „Noch nicht abgerufen“; ohne Konto „Noch kein Mailkonto“ und `/mail account`) und DIESER COMPUTER (der antwortende Assistent, das Netzwerk, der Akku, wenn es einen gibt, die Version oder ein wartendes Update); `greeting` zeigt vier Beispielanfragen; `brand` zeigt OSYR in großen Buchstaben und
nur die Aussagen, die auf diesem Computer stimmen (ein verschlüsselter persönlicher Ordner, kein Online-Konto nötig). Der Chat zeichnet ihn mit
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#screen}}.
- **Aussagen zur Privatsphäre nur, wenn sie wirklich stimmen.** „Deine Gespräche bleiben auf diesem Computer“ und „Lokales Modell“ erscheinen nur, wenn `strictly_local()` des Chats es sagt: Das lokale Modell ist der gewählte Assistent, kein zweiter Anbieter ist eingerichtet, und der Chat ist nicht nur deshalb beim lokalen Modell, weil der externe ausgefallen ist. Sonst nennt die Fußzeile nur, wer antwortet.

- **Nur lokale Daten, in einer halben Sekunde.** `Gather` liest jede Karte in einem eigenen Thread, sobald der Chat startet,
  aus Dateien, die schon auf dem Computer liegen (die Kalenderdatei über den Leser der Anwendung Agenda, der Mail-Ordner und
  der Index von Mail, `power.battery()`, die gespeicherte Antwort der Update-Prüfung) und, in einem eigenen Thread, `net.connection()`: zwei lokale Programme (`ip`, und busctl, das iwd fragt) mit je 1 s (`NET_TIMEOUT`), nie eine Anfrage nach außen; was es nicht sagen kann, gibt keine Zeile, nie „Offline“. Was 0,5 s später nicht fertig ist, fällt weg; eine
  Karte, die scheitert, fällt weg und landet im Protokoll des Chats (`welcome_card`), ebenso der Grund, warum ein Teil nicht gesagt werden konnte (`partial`).
- **Ein Name für den Assistenten.** Karte und Fußzeile nennen ihn mit {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#assistant_label}}: einen entfernten Anbieter so, wie die Leiste ihn nennt. Die Leiste nennt kein lokales Modell; die Karte nennt es mit dem kurzen Namen der Datei, die `llama.conf` angibt (gelesen, nie beim Server erfragt), und die Fußzeile sagt „Assistent auf diesem Computer“.
- **Eine Regel für den Punkt des Assistenten.** Die Leiste und die Fußzeile unter der Eingabe zeichnen denselben Punkt, berechnet von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#dot_tone}}: grün, wenn {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#local_only}} sagt, dass nichts eingerichtet ist, um ein Gespräch nach außen zu schicken (das lokale Modell ist der gewählte Assistent und es gibt keinen zweiten Anbieter); gelb-orange bei einem externen Anbieter, bei einem zweiten externen Anbieter (die Leiste sagt „Assistent bereit (+ Server)", die Fußzeile „Assistent auf diesem Computer + Server") und in der Leiste, solange das lokale Modell startet; rot, wenn der Assistent nicht antwortet. Die Fußzeile fragt das Netz nicht ab; bei einem externen Anbieter ist sie daher gelb-orange (nur die Leiste wird rot, wenn er nicht mehr antwortet), und sie ist rot, wenn der Chat auf das lokale Modell zurückgefallen ist. Bei hohem Kontrast ist der Punkt immer gelb, und die Wörter sagen es. `strictly_local()` ist `local_only()` plus „nicht auf einem Rückfall".
- **Neu gezeichnet bei Größenänderung.** Der Startbildschirm wird neu gezeichnet, wenn sich die Fenstergröße an der ersten, leeren Eingabe ändert (`REDRAW` in `osyr-chat`), und die Karten werden neu gelesen, sodass ein inzwischen gespeichertes Mailkonto erscheint. Wurde beim Start etwas anderes auf den Bildschirm geschrieben (ein Hinweis, die Nachrichten), wird nicht neu gezeichnet, weil es sonst verloren ginge. Das Fenster für das Mailkonto, das der Chat öffnet (`held_command`), sagt „Drücke die Eingabetaste, um dieses Fenster zu schließen" und schließt sich mit der Eingabetaste, in der Sprache des Systems.
- **Ruhig, und nie leer.** Höchstens drei Zeilen unter jeder Beschriftung (`LINES`). Eine Kartenzeile ist eine `Line`: Passt sie nicht in ihren Rahmen, sagt sie dasselbe in weniger Spalten (`short`: „Heute frei“, „Akku 64 %“); ein gedimmter Hinweis füllt die freien Zeilen (`fit()`). Nie gekürzt: der Akku (ein langer WLAN-Name weicht, `fit_one()`), `/update` und `/mail account`; unter 70 Spalten kürzt `one_line()` zuerst die anderen Teile und lässt dann eher den Akku weg als einen Update-Hinweis. „Soll ich es dir vorlesen?“ wird nur angeboten, wenn eine Karte etwas zum Vorlesen hat (Termine, neue Mail).
- **Text, keine Bilder.** Die Rahmen sind Unicode-Linien, gemessen in Terminalzellen (`width()`: ein Akzent belegt eine Zelle, Chinesisch, Japanisch oder Koreanisch
  zwei), so bleiben die Ränder mit jedem Namen gerade. Unter 70 Spalten werden die Karten zu einfachen Zeilen. `Style` nimmt die
  Farben des Aussehens: die Akzentfarbe in Dunkel und Hell, nur Fett und die Farben des Terminals in hohem Kontrast und
  Klassisch, nichts ohne Farbterminal.
- **Sieben Sprachen** in `TEXTS`. Das klassische Aussehen tippt vorher weiterhin sein altes Banner und ein Filmzitat.

## Terminal, Launcher und kleine Programme {#small}

| Programm | Was es tut |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/bin/osyr-term}} | startet foot mit `/etc/xdg/foot/foot.ini` und dem Kontrast und der Schriftgröße der Person (`a11y.foot_command`); schlägt etwas fehl, öffnet es trotzdem ein schlichtes foot. Seine Programme sind gewöhnliche, wenn der Speicher ausgeht (100, [[login-and-session#memory]]), außer im eigenen Terminal des Chats |
| {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} | die Einstellungen von foot: Schrift, Innenabstand, Scrollback von 5000 Zeilen, die dunkle Palette; OSC 52 (ein Programm liest oder füllt die Zwischenablage) aus und die eigenen Hinweise des Terminals zeigen nichts, weil auch ein Programm der Box in foot läuft ([[the-box#terminal]]); `pipe-visible` an eine Taste gebunden, die keine Tastatur hat (zum Vorlesen) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu}} | `wmenu` (oder `wmenu-run` mit `--run`) mit den Farben und der Schrift des Aussehens aus `theme.menu_args`; schlägt das fehl, die klassischen Farben. Was er startet, nimmt den Platz eines gewöhnlichen Programms ein, wenn der Speicher ausgeht (100) |
| {{file:board/osyr/rootfs-overlay/usr/bin/osyr-screenshot}} | `grim` nach `~/Pictures/Screenshots`, behält die 50 neuesten, zeichnet das Ergebnis in der Spur auf |
| {{file:board/osyr/rootfs-overlay/etc/osyr/inputrc}} | die Tasten des Zeileneditors des Assistenten, anstelle von `~/.inputrc` gelesen, damit eine Datei im Home nicht ändern kann, was eine Taste tippt |
| `usr/share/X11/locale/` | die Compose-Tabelle von libX11 (MIT-Lizenz), ohne die Tottasten (Akzente) mit dem spanischen Layout nicht funktionieren |

`osyr ui screenshot` fragt `osyr-screenshot`, lehnt aber ab, solange ein Passwort auf dem Bildschirm sein könnte oder ein Anruf Video zeigt.

## Benachrichtigungen {#notify}

**mako** zeigt Benachrichtigungen; seine Einstellungen sind {{file:board/osyr/rootfs-overlay/etc/xdg/mako/config}}: standardmäßig das dunkle Aussehen, und die anderen Aussehen als *Modi* (`theme-light`, `theme-classic` und `a11y-contrast`, das danach kommt und daher gewinnt). Kritische Hinweise bleiben, bis sie geschlossen werden. Die Hinweise zu Kamera und Aufnahme gehen auf die Overlay-Ebene, über Vollbildfenstern. Ein weiterer Modus, `call-share`, verbirgt jeden anderen Hinweis, während ein privater Anruf den ganzen Bildschirm teilt.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/notify.py}} sendet sie ohne libnotify: `send()` ruft `org.freedesktop.Notifications.Notify` über `busctl` auf; ein `replace`-Tag lässt einen neuen Hinweis den Platz des alten einnehmen. Für mehrere Personen auf einem Computer fügt es `send_to_user` und die **Warteschlange der Administratoren** hinzu: `send_to_admin` zeigt einen Update- oder Gesundheitshinweis der Person am Bildschirm, wenn diese Person Administrator ist; sonst hält `queue()` ihn als kleine Datei in `/var/lib/osyr/notices` (höchstens 50). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-notices}} (`osyr-notices show`, von `osyr-session` gestartet) zeigt und entfernt sie, wenn sich ein Administrator anmeldet; für alle anderen tut es nichts.

## Verlauf der Zwischenablage {#clipboard}

`osyr clipboard watch` (von sway gestartet) führt `wl-paste --watch osyr clipboard record` aus. Jedes Kopieren von Text geht durch `record` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clipboard.py#record}}, das die neuesten 30 (`MAX_ENTRIES`) in `$XDG_RUNTIME_DIR/osyr/clipboard-history.json` behält, Modus 0600, bei der Abmeldung verloren, außer `osyr clipboard history keep on` (dann `~/.local/share/osyr/clipboard-history.json`). Es behält nie eine Kopie, die wie ein Passwort aussieht: eine, die die Quelle markiert (Typen mit „password“, „sensitive“ oder „secret“ im Namen), eine, die gemacht wurde, während das Fenster eines Passwortmanagers den Fokus hat (`MANAGERS`), oder ein einzelnes Wort in der Form eines Schlüssels (`looks_secret`; es kann ein harmloses Wort überspringen, was der billigere Fehler ist). Texte über 100.000 Zeichen und Bilder werden nicht behalten. Super+V führt {{file:board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick}} aus: Es listet den Verlauf im Launcher und legt die Wahl zurück in die Zwischenablage; dann drückt man Strg+V. Der Assistent bekommt den Verlauf nie, außer über das Zwischenablage-Werkzeug des Chats mit kurzen Vorschauen, und die `osyr clipboard`-Befehle werden ihm verweigert.

## Bildschirme {#screens}

`osyr ui display` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/display.py}}) listet Anzeigen auf, schaltet sie ein und aus, setzt die Auflösung oder Skalierung, erweitert oder spiegelt sie. Es liest die Ausgaben von sway (`swaymsg -t get_outputs`) und wendet jede Änderung sofort an (geprüft: siehe „Swayss Ja wird nicht geglaubt“ unten); es merkt sie sich auch pro Monitormodell (Hersteller, Modell und Seriennummer) in `~/.config/sway/config.d/50-osyr-displays.conf`, sodass ein erneut eingesteckter Monitor so zurückkommt, wie er war. Eine Einstellung, die nicht gegriffen hat, wird dort nicht geschrieben. Ein Modus, den der Bildschirm nicht anbietet, wird abgelehnt, bevor sway gefragt wird (`UI_BAD_MODE`): sway würde mit Ja antworten und auf den bevorzugten Modus des Bildschirms zurückfallen. sway kann nicht spiegeln, also führt `mirror` **wl-mirror** aus, ein Vollbildfenster auf der Zielanzeige, das die Quelle kopiert. `osyr ui brightness` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py}}) bittet [[glossary#logind|logind]], die Hintergrundbeleuchtung zu setzen (nie unter 5 %: ein schwarzer Bildschirm ohne einfachen Weg zurück). `osyr ui keyboard` schreibt die Tastaturdatei und teilt es sway sofort mit; die Textkonsole behält absichtlich das beim ersten Start gewählte Layout, weil eine mit einem Layout getippte Passphrase mit einem anderen nicht getippt werden kann. `osyr ui clock` wählt eine 12- oder 24-Stunden-Uhr für die Leiste und den Sperrbildschirm.

### Swayss Ja wird nicht geglaubt {#verified}

*Neu in v0.72.0.* Auf dem Laptop des Besitzers von 2014 (ein AMD-Grafikchip mit dem Treiber `radeon`, der kein atomares Modesetting hat) antwortete sway auf `output HDMI-A-1 position 1366 0` mit `success: true`, sein eigenes Protokoll sagte, die Änderung sei fehlgeschlagen, und `get_outputs` zeigte weiterhin den alten Platz. Die gemerkte Anordnung wurde ohne Wirkung zurückgesetzt, und der Beobachter speicherte dann die falsche Anordnung. Seitdem läuft jede Ausgabe-Einstellung, die der eigene Code von OSYR sendet, über eine Funktion, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/outputset.py#change}}: das Zurücksetzen der gemerkten Anordnung, jeder Schreiber von `osyr ui display`, `osyr screen on|off` und der Zoom der Barrierefreiheit. Ihre Schritte:

1. Sie sendet die Befehle; ein Befehl, den sway mit einem Fehler ablehnt, bleibt unberührt und wird gemeldet.
2. Sie schaut erneut in `get_outputs` (bis zu `PATIENCE` = 1,5 Sekunden, weil sway einen Befehl einen Moment nach seiner Antwort ausführt) und vergleicht, was verlangt wurde (an oder aus, Modus, Maßstab, Drehung, Position), mit dem, was da ist (`matches`). Ein Modus wird mit dem verglichen, den sway aus der eigenen Liste des Bildschirms wählt: die nächste Bildwiederholrate dieser Größe.
3. Was nicht gegriffen hat, wird **noch einmal gesendet, in einer Stromfolge**, die von Hand ausgeführt funktioniert hat: der Strom jedes anderen leuchtenden Bildschirms aus, `POWER_OFF_WAIT` (1 s), die Befehle, `CHANGE_WAIT` (2 s), ihr Strom wieder an (immer, in einem `finally`, und nie für einen Bildschirm, den ein `disable` der Folge gerade ausgeschaltet hat). Danach wird der Strom zurückgelesen: Ein Bildschirm, der noch dunkel ist, bekommt ein weiteres `power on`, und bleibt er dunkel, sagt das Protokoll `POWER_STILL_OFF`. Der leuchtend belassene Bildschirm ist der erste externe unter denen, die nicht gegriffen haben. Gibt es keinen anderen leuchtenden Bildschirm, wird stattdessen der Strom des Bildschirms selbst durchgeschaltet; der Code sagt, diese Variante sei auf Hardware ungetestet.
4. Sie schaut noch einmal und antwortet mit einem Wort: `DIRECT` (es hat sofort gegriffen), `RECOVERED` (es hat in der Folge gegriffen), `FAILED` oder `BUSY`. Sie läuft nie in einer Schleife und führt pro Aufruf nie mehr als eine Folge aus.

Die Antworten, die eine Person oder der Assistent bekommt: `osyr ui display` sagt `SCREEN_NOT_CHANGED` („die Bildschirme haben sich nicht geändert, nichts wurde gespeichert“, mit dem Ausweg: das Kabel des Monitors abziehen und wieder anstecken oder mit angeschlossenem Monitor neu starten); `osyr screen on` sagt `SCREEN_NOT_ON` und `osyr screen off` sagt `SCREEN_NOT_OFF`; der Zoom sagt ebenfalls `SCREEN_NOT_CHANGED` (unten). Eine Änderung, die erst im zweiten Versuch gegriffen hat, wird nur protokolliert (`RECOVERED`).

Zwei Prozesse dürfen die Folge nicht gleichzeitig ausführen, und der Beobachter (unten) darf den halb fertigen Zustand nicht speichern. Deshalb hält jede Änderung ein `flock` auf `screen-change.lock` im eigenen Laufzeitordner der Sitzung (`$XDG_RUNTIME_DIR/osyr`); Verwendungen innerhalb eines Prozesses zählen als eine. Eine Änderung, die es nicht innerhalb von `LOCK_WAIT` (15 s) bekommt, sendet nichts und antwortet `BUSY`: Die Befehle sagen `SCREENS_BUSY` („Eine andere Änderung der Bildschirme läuft; nichts wurde geändert“). Zwei kleine Dateien im selben Ordner tragen Fakten zwischen den Prozessen: `screen-failed.json` (die Prozess-ID und eine Frist `FAILED_KEEP` = 30 s voraus auf der monotonen Uhr der Maschine) sagt, dass eine Änderung fehlgeschlagen ist, und `screen-dark.json` listet die Bildschirme auf, die eine Folge ausgeschaltet hat, bis ihr Strom wieder an ist. Wird eine Folge abgebrochen (SIGTERM wird währenddessen in eine Ausnahme umgewandelt, sodass das `finally` läuft; SIGKILL kann es nicht), bleibt die Liste, und `recover_dark()` schaltet diese Bildschirme beim nächsten Start des Beobachters und immer dann ein, wenn kein Bildschirm leuchtet (`DARK_RECOVERED`). Bildschirme, die ohne eine solche Liste dunkel sind, gehören zum Abdunkeln des Leerlaufprogramms (`output * power off`, [[desktop#idle]]) und bleiben unberührt. Die Dateien werden als nicht vertrauenswürdig gelesen: Sie müssen reguläre Dateien desselben Benutzers sein, klein und keine Links.

**Die Anordnung der Bildschirme.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screenlayout.py}} (`osyr screen layout`)
merkt sich für jede *Gruppe* angeschlossener Bildschirme, was die Person eingestellt hat: jeden Bildschirm an oder aus, seinen Modus, Maßstab,
Drehung und Position, und welche Desktops (sway-Arbeitsbereiche) auf welchem Bildschirm sind. Ein Bildschirm wird an Hersteller, Modell
und Seriennummer aus `swaymsg -t get_outputs` erkannt (an seinem Anschlussnamen, etwa `eDP-1`, wenn diese leer oder
„Unknown“ sind); eine Gruppe ist die sortierte Liste davon, ein Laptop allein und derselbe Laptop am Schreibtisch mit seinem Monitor
sind also zwei Anordnungen. Der Dienst ist `osyr screen layout watch`, von der sway-Konfiguration gestartet. Er stellt die gemerkte
Anordnung zu Beginn des Desktops und immer wieder her, wenn ein Bildschirm angesteckt oder entfernt wird, und folgt den eigenen
`output`- und `workspace`-Ereignissen von sway (`swaymsg -t subscribe`), sodass jede Art, einen Bildschirm zu ändern, bemerkt wird: `osyr ui display`, ein
`swaymsg`-Befehl oder ein von Hand verschobener Desktop. Eine Folge von Ereignissen ist ein Speichern, `DEBOUNCE` (1,5) Sekunden nach dem
letzten (eine Änderung der Bildschirme durch OSYR selbst hält die obige Sperre, und der Beobachter speichert nicht, solange ein anderer Prozess sie hält: `WAIT_OWN_CHANGE`; er schaut nach der nächsten Ruhe erneut). `osyr ui display` bittet außerdem sofort um ein Speichern (`note_change`), sodass eine Änderung auch gemerkt wird, wenn der Beobachter nicht
läuft. Der Durchlauf, der ein Anstecken oder Abziehen sieht, wendet die gemerkte Anordnung der neuen Gruppe an und speichert nie zuerst,
denn die eigene Platzierung der Desktops durch sway ist nicht die Wahl der Person; ein `swaymsg reload`, das OSYR selbst für
das Thema und den Zoom ausführt, wird ebenso behandelt.

Die gemerkte Anordnung wird ebenfalls über `outputset.change` zurückgesetzt. Ist diese Änderung FAILED (die eigene oder die `screen-failed.json` eines anderen Prozesses), ist das, was sway dann zeigt, nicht die Wahl der Person: Solange die Bildschirme genau so bleiben, speichert der Beobachter nichts und protokolliert `KEPT_AFTER_FAILED`, und die erste Änderung, die die Person danach macht, wird wie üblich gespeichert. Hielt ein anderer Prozess die Sperre und wurde nichts gesendet, wird die Anordnung nach der nächsten Ruhe erneut zurückgesetzt (`BUSY`).

Zwei Regeln halten es sicher. Eine gemerkte Anordnung, die jeden angeschlossenen Bildschirm ausschalten würde, wird nie angewendet (dieser Teil
wird ignoriert), und nach jedem Anwenden bekommen, falls kein Bildschirm an *und leuchtend* ist (an, mit eingeschaltetem Strom), die von OSYR selbst abgedunkelten Bildschirme ihren Strom zurück und, wenn das nicht reicht, wird der interne (`eDP`, `LVDS` oder `DSI`) oder sonst der erste ausgeschaltete eingeschaltet (`NONE_ON_FIXED`; `NONE_LIT`, wenn Bildschirme an sind, keiner leuchtet und OSYR nichts tun kann). Und die Datei ist nicht vertrauenswürdig: Der Zustand liegt in `~/.config/osyr/screen-layouts.json` (0600, ganz geschrieben und an ihren Platz verschoben;
höchstens `MAX_SETS` = 16 Gruppen, die am längsten nicht benutzte wird verworfen), jedes Feld wird beim Lesen geprüft,
die sway-Befehle werden als Argumentlisten gebaut und nie über eine Shell, und eine Datei, die nicht uns gehört oder sich nicht
lesen lässt, wird als `screen-layouts.json.bad` beiseitegelegt. Erscheint ein Bildschirm, den sway als verbunden, aber inaktiv zeigt (gesehen an einem Laptop von 2014, dessen Grafiktreiber einen bei offener Sitzung angesteckten Monitor nicht einschalten wollte), versucht der Beobachter es einmal pro Erscheinen mit der Einschaltfolge von `screencmd.bring_on` (unten, jetzt `outputset.change`), außer das gemerkte Layout sagt, dass der Bildschirm aus ist (`Watcher.hotplug`). `osyr screen layout [show]` sagt, was für die jetzt
angeschlossenen Bildschirme gemerkt ist, und `osyr screen layout forget` vergisst es; die Protokollzeile hat Zahlen und Hersteller und Modell der Bildschirme, nie
eine Seriennummer oder den Namen eines Arbeitsbereichs. Die Prüfungen stehen in `tests/screenlayout_cases.py` (ein vorgetäuschtes sway) und im
Abschnitt `[screen-layout]` von `tests/vm-checks.sh` (das echte sway des Images mit seinem einen virtuellen Bildschirm).

**Bildschirme beim Namen.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py}} ist `osyr screen list|on|off|move`: Die Person (oder der Assistent, per Stimme) nennt einen Bildschirm in einfachen Worten, „laptop“ (der eingebaute), „monitor“, „monitor 2“, oder swayss eigenen Namen (`HDMI-A-1`). `list` gibt zu jedem Bildschirm den kurzen Namen, an oder aus, Größe und Arbeitsflächen; `off` schaltet nie den letzten Bildschirm aus, der an ist; `move DESKTOP WHICH` verschiebt eine Arbeitsfläche (oder `all`) auf diesen Bildschirm. Das ist umkehrbar, deshalb führt der Assistent es ohne Frage aus. Es ändert sway nur zur Laufzeit (nichts wird in die Datei von `osyr ui display` geschrieben), und der Beobachter speichert es als Wahl der Person. `on` prüft, dass der Bildschirm wirklich angegangen ist; {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py#bring_on}} fragt dafür jetzt `outputset.change` (die Folge oben: der Strom der anderen Bildschirme aus, eine Sekunde, enable, zwei Sekunden, ihr Strom wieder an, immer in einem `finally`). Scheitert auch das, lautet die Antwort `SCREEN_NOT_ON`, nie „erledigt“; `off` wird ebenso geprüft (`SCREEN_NOT_OFF`); und hält eine andere Änderung die Sperre, sagen beide `SCREENS_BUSY`. `off` lehnt auch ab, wenn der Bildschirm der letzte *leuchtende* ist, nicht nur der letzte, der an ist (`SCREEN_LAST_ON`). Das Protokoll hat nur Anschlussnamen und Zahlen (`screen output`: `ON_RETRY`, `ON_RECOVERED`, `ON_FAILED` und mit einem Präfix für den Aufrufer: `LAYOUT_`, `DISPLAY_`, `ZOOM_`, `HOTPLUG_`, `FALLBACK_`; `POWER_STILL_OFF`, `DARK_RECOVERED`, `SCREENS_BUSY`).

## Leerlauf, Sperre und Schlaf {#idle}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py}} enthält die Einstellungen, und {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} erledigt die Arbeit:

| Befehl | Einstellung (in `~/.config/osyr/idle.conf`) | Standard |
| --- | --- | --- |
| `osyr ui lock [minutes\|off]` | `LOCK_MINUTES` (1-240) | 20 |
| `osyr ui screen-off [minutes\|off]` | `SCREEN_OFF_MINUTES` (1-240) | 5 Minuten nach der Sperre |
| `osyr ui suspend [minutes\|off] [--battery\|--plugged]` | `SUSPEND_BATTERY_MINUTES`, `SUSPEND_PLUGGED_MINUTES` (5-480) | je 30 |
| `osyr ui suspend now` | keine: sofort in den Ruhezustand | entfällt |
| `osyr ui lid [suspend\|lock\|nothing] [--plugged]` | die von logind, in `/etc/systemd/logind.conf.d/50-osyr-lid.conf`, von einem root-Helfer geschrieben; im Akkubetrieb geht der Deckel immer in den Ruhezustand, nur `--plugged` darf sperren oder nichts tun | suspend |

Der Root-Helfer hinter der Deckel-Einstellung wird über {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#run_helper}} aufgerufen: `sudo -n` ohne Passwort, eine JSON-Zeile zurück und eine Fehlerantwort (`ADMIN_FAILED`), wenn er nicht laufen kann oder nicht innerhalb von `timeout` Sekunden antwortet (standardmäßig 60; andere Befehle, die denselben Helfer brauchen, wie `osyr bt reset`, geben einen längeren an: 150 gegenüber den 120 des Helfers selbst).

Die Datei enthält nur einfache Zahlen. `osyr-idle` liest sie mit `sed` (es führt sie nie aus), baut daraus eine **swayidle**-Befehlszeile und führt sie mit `exec` aus; ändert sich eine Zeit, startet `idle.relaunch` swayidle erneut. Die Sperre auszuschalten braucht das Passwort des Administrators. swayidle wird von {{file:package/swayidle/swayidle.mk}} gebaut. Vor dem automatischen Ruhezustand fragt `osyr-idle suspend` `osyr ui idle-busy`, das ablehnt, solange ein Anruf, eine Bildschirm- oder Meeting-Aufnahme, eine Sprachaufnahme, ein geschriebenes Update oder der Schlaf-Inhibitor eines Programms aktiv ist (`idle.busy`). Eine virtuelle Maschine schläft nie von selbst. Wie die Sperre dann geschieht, steht in [[login-and-session#lock]].

`osyr ui suspend now` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#suspend_now}}) schickt den Computer sofort in den Ruhezustand. Es führt `sudo -n /usr/bin/systemctl suspend` aus, den einzigen Befehl, den `/etc/sudoers.d/zz-osyr-power` jeder Person (den Mitgliedern von `osyr-people`) ohne Passwort erlaubt; das Image hat kein polkit, deshalb antwortet ein blankes `systemctl suspend` mit "Access denied". Der Bildschirm wird von `osyr-sleep-lock.service` gesperrt, das vor jedem Ruhezustand läuft ([[login-and-session#lock]]). Der Befehl kehrt zurück, wenn der Computer aufwacht. Mit `--battery` oder `--plugged` antwortet er `USAGE`; schlägt der Ruhezustand fehl, antwortet er `SUSPEND_FAILED`.

## Bildschirmaufnahme {#recording}

`osyr screen record start|stop|status` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screen.py}}) nimmt mit **wf-recorder** auf ({{file:package/wf-recorder/wf-recorder.mk}}); `--area` benutzt **slurp** ({{file:package/slurp/slurp.mk}}), um einen Bereich zu wählen. Die Regeln, aus dem Modul selbst: Ein rotes Band muss die ganze Zeit auf dem Bildschirm sein (eine zweite sway-Leiste, `osyr-rec`, definiert in {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}} und von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-recbar}} in Ordnung gehalten); lässt es sich nicht zeigen, wird nichts aufgenommen; und hört es auf, gezeigt zu werden, stoppt die Aufnahme nach einigen Sekunden. Das Limit beträgt standardmäßig 30 Minuten und höchstens 240, und sie stoppt, wenn weniger als 1 GiB frei ist. Das Video ist eine `.webm` in `~/Videos` (VP8 und Opus: kein H.264, aus Lizenzgründen); die Bildrate hängt vom Prozessor ab. Der Recorder ist ein eigenes Programm, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-screenrec}}, das den Befehl überlebt. Dasselbe Band erscheint auch bei aufgezeichneten Meetings und privaten Anrufen mit Kamera oder Bildschirmfreigabe.

## Barrierefreiheit {#a11y}

`osyr a11y` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py}}) hat `read`, `stop`, `zoom`, `contrast`, `font`, `apply` und `status`. Die Einstellungen stehen in `~/.config/osyr/a11y.json` (`zoom`, `contrast`, `font`).

- **Zoom** (1,0 bis 3,0) multipliziert die eigene Skalierung jedes Bildschirms; die Basisskalierung wird pro Sitzung gemerkt. Die Skalierungen laufen wie jede Bildschirmeinstellung über `outputset.change` ([[desktop#verified]]); hat ein Bildschirm seine Skalierung nicht übernommen, antwortet der Befehl `SCREEN_NOT_CHANGED` („der Zoom ist gespeichert, aber die Bildschirme haben sich nicht geändert; er kommt mit der nächsten Anmeldung“), und `SCREENS_BUSY`, wenn eine andere Änderung der Bildschirme lief.
- **Kontrast** schreibt `~/.config/sway/config.d/40-osyr-a11y.conf` (fester Text und Zahlen), lädt sway neu, signalisiert den offenen Terminals, die Palette zu wechseln, und setzt den mako-Modus `a11y-contrast`.
- **Schrift** (8 bis 32, in Schritten von 2) ändert die Terminals und die Leiste.
- **Read** spricht das fokussierte Fenster oder, mit `--selection`, den ausgewählten Text. Die Quelle hängt vom Fenster ab (`kind`): Ein Terminal gibt seinen sichtbaren Text über die Taste `pipe-visible` von foot heraus, die `a11y` mit `wtype` drückt; eine Nonce-Datei stellt sicher, dass eine späte Antwort eines früheren Vorlesens nicht genommen wird ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-a11y-take}}); der Falken-Browser liefert den Text seiner Seite; jedes andere Fenster wird im Hintergrund vom lokalen Vision-Modell ausgeschrieben. Es werden höchstens 8.000 Zeichen gesagt.

:::why
Was vorgelesen wird, geht vom Bildschirm zur Stimme und nie zum Modell: Der Befehl antwortet nur mit Zählwerten, und seine Spur enthält dieselben Zählwerte. Auf dem gesperrten Bildschirm sagt `read` nur, dass er gesperrt ist (`lockscreen.is_locked`, `lockscreen.spoken`), nie, was dahinter liegt.
:::

## Die Wayland-Hilfspakete {#packages}

Kleine Programme, von Buildroot aus `package/` gebaut (wie ein Paket gebaut wird: [[build-and-image]]): {{file:package/mako/mako.mk}} (Benachrichtigungen), {{file:package/swayidle/swayidle.mk}} (Leerlauf), {{file:package/grim/grim.mk}} (Screenshots), {{file:package/slurp/slurp.mk}} (einen Bereich wählen), {{file:package/wtype/wtype.mk}} (Tasten über eine virtuelle Tastatur tippen und drücken; der Vorleser und `osyr app type` benutzen es), {{file:package/wl-clipboard/wl-clipboard.mk}} (`wl-copy`, `wl-paste`), {{file:package/wl-mirror/wl-mirror.mk}} (eine Anzeige spiegeln), {{file:package/wf-recorder/wf-recorder.mk}} (aufnehmen) und die drei Schriftpakete oben.

## Das Aussehen in der Vorschau {#preview}

{{file:scripts/look-preview.sh}} (mit {{dir:scripts/look-preview/}}) baut PNG-Bilder jedes Aussehens aus den echten Konfigurationsdateien, in einem Docker-Container mit headless laufendem sway. Es braucht Docker und gehört weder zum Image noch zu den Tests; die Bilder sind für die Dokumentation.

## Was das nicht tut {#limits}

- Das Aussehen ändert nur feste, aufgelistete Werte; es gibt keine eigene Farbe oder Schrift.
- Zoom und Kontrast gelten für die laufende Sitzung; außerhalb einer solchen wirken sie bei der nächsten Anmeldung.
- Die Zwischenablage behält nur Text und kann ein harmloses einzelnes Wort verwerfen, das wie ein Schlüssel aussieht.
- Das Vorlesen funktioniert für Terminals, den OSYR-Browser und, langsam, für andere Fenster über das Vision-Modell; es liest nicht, was hinter einer Sperre liegt.
