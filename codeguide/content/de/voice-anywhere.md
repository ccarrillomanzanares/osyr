---
id: voice-anywhere
title: "Sprache überall: das vordere Fenster und das schwebende Eingabefenster"
short: Sprache überall
summary: "Wie Push-to-talk, der Gesprächsmodus und ein schwebendes Eingabefenster (Super+A) den Assistenten aus jedem Fenster erreichen: das vordere Fenster vom System festgehalten, das Werkzeug front, Fragen dort gestellt, wo die Person ist, und Runden, die den Desktop lassen, wie er war."
commit: be28ecde
---

## Warum es diesen Baustein gibt {#why}

Der Assistent lebt in einem Chat-Fenster auf dem ersten Arbeitsbereich. Bis v0.70.0 bekam eine Person, die per Push-to-talk aus einem anderen Fenster sprach, zwar eine gesprochene Antwort, aber jede Frage, die der Assistent stellen musste („Darf ich das tun?“), konnte nur im Terminal des Chats beantwortet werden, und einige Werkzeuge brachten die Person auf einen anderen Arbeitsbereich. Eine Person, die nicht sprechen oder hören kann, hatte gar keine Möglichkeit zu fragen, ohne zum Chat zu gehen.

Dieser Baustein macht den Assistenten aus jedem Fenster benutzbar, in vier Teilen:

1. **Das vordere Fenster** wird vom System festgehalten, wenn eine Anfrage beginnt, und nie vom Modell benannt.
2. **Das Werkzeug `front`** lässt das Modell dieses Fenster ansehen, nur wenn die Person sich auf den Bildschirm bezieht („diese Mail“, „was ich hier habe“), und nur über den eigenen Leser der Anwendung und deren Regeln.
3. **Das schwebende Eingabefenster** (Super+A) ist ein kleines Fenster über jedem anderen, in dem die Person dem Assistenten schreibt und seine Antworten liest: dasselbe Gespräch wie im Chat.
4. **Away-Runden bleiben still**: Eine Anfrage, die gestellt wird, während die Person nicht im Chat ist, ändert weder den Desktop noch den Fokus, außer die Person hat darum gebeten, etwas zu sehen.

Alles geschieht weiterhin im Chat-Prozess (`osyr-chat`, [[assistant]]): Nur dort lebt das Gespräch. Die Stimme selbst ist in [[voice]] erklärt.

:::why
Jeder Teil folgt einer Regel: Was das System weiß (welches Fenster den Fokus hatte, welche Tasten die Person gedrückt hat), wird vertraut; was eine Seite, eine Mail oder das Modell sagt, nicht. Deshalb wird das Fenster aus swayss eigenen Ereignissen festgehalten, hat das Werkzeug keine Argumente, und eine Frage wird nur durch eine Taste beantwortet, die die Person in einem Fenster drückt, das der Chat gestartet hat.
:::

## Das vordere Fenster {#front}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py}} hält die Aufzeichnung. Sein {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#Watcher}} ist ein Thread des Chats, der `swaymsg -t subscribe` ausführt und in jedem Moment das zuletzt fokussierte Fenster behält, das weder das des Chats noch das des schwebenden Eingabefensters ist (deren pids werden ausgelassen). Beginnt eine Anfrage, kopiert der Chat dieses Fenster in sie (`Watcher.freeze`):

| Anfrage | Wann das Fenster festgehalten wird |
| --- | --- |
| Push-to-talk | beim Tastendruck: `osyr-voice start` sendet dem Chat `FRONT_SIGNAL` (`SIGRTMIN+6`) |
| Gesprächsmodus | am Anfang jeder Äußerung (`on_speech` von `Talk`, [[voice#talk]]) |
| das schwebende Eingabefenster | wenn Super+A es öffnet |
| im Chat getippt | bei Enter |

Die festgehaltene Aufzeichnung (`Snapshot`) benennt das Fenster mit swayss Container-Id, seiner pid samt Startzeit der pid und seiner App-Id. Unterscheidet sich beim späteren Lesen eines der drei, lautet die Antwort `FRONT_GONE`. Ein Programm kann höchstens erreichen, dass der Chat in diesem Moment swayss echten Fokus festhält; nichts kann ein Fenster in die Aufzeichnung schreiben.

`front.is_away` entscheidet, ob eine Anfrage eine **Away**-Anfrage ist: eine Anfrage per Stimme, gehört oder per Eingabefenster, deren Person beim Festhalten nicht im Fenster des Chats war. Im Chat Getipptes ist nie away. Der Chat allein auf dem Bildschirm zählt als „in dem Chat“ (`query_both` sagt das auch, wenn es kein anderes Fenster gibt), und kann sway gar nicht gefragt werden, gilt die Person als im Chat: nie standardmäßig im Eingabefenster.

### Das eingefrorene Fenster in den Befehlen des Chats {#front-env}

Neu in v0.72.0. Das eingefrorene Fenster ([[glossary#front-window-freeze]]) beantwortet auch „verschiebe dieses Fenster auf Arbeitsfläche 2“. Vor jedem `osyr app`-Befehl legt `osyr-chat` das Fenster der Anfrage als `OSYR_FRONT_WINDOW` in die Umgebung des Befehls (`FRONT_ENV`; sie wird zuerst entfernt, damit nie ein alter Wert bleibt). Den Wert erzeugt {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#to_env}}: Container-ID, pid, Startzeit der pid und app id oder X11-Klasse, als JSON, nie ein Titel, oder `none`, wenn es kein Fenster gab. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#from_env}} liest ihn wieder als `Snapshot`, und `still_there` prüft erneut, dass ID, pid, deren Startzeit und app id noch dieselben sind, bevor `osyr app move front` oder `osyr app where front` ([[the-box#desktops]]) etwas anfassen; sonst lautet die Antwort `APP_FRONT_GONE`. Aus dem Chat wird der Live-Fokus nie benutzt: Wenn der Befehl läuft, kann er das Fenster des Chats selbst sein. Außerhalb des Chats (ein Befehl in einem Terminal) fehlt die Variable und der Live-Fokus wird benutzt, die Fenster des Terminals selbst ausgenommen. `osyr-chat` entfernt die Variable gleich nach dem Aufruf wieder (`_run_osyr_args`), sodass nichts anderes, was es startet, sie erbt, und `app run` hält sie von den gestarteten Programmen fern.

## Das Werkzeug `front` {#front-tool}

Der Chat bietet dem Modell immer ein Werkzeug `front` an. Es nimmt keine Argumente und ist für Sätze gedacht, die sich auf den Bildschirm beziehen. Das `tool_front` des Chats ruft {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#describe}} auf, das in dieser Reihenfolge arbeitet:

1. Kein festgehaltenes Fenster (die Person war im Chat): `FRONT_NONE`. Ein zweiter Aufruf in derselben Runde: `REPEATED`.
2. Der Bildschirm ist gesperrt: `FRONT_LOCKED`. Etwas Privates ist auf dem Bildschirm (das Fenster des Tresors, ein angezeigtes Passwort, ein Geheimnis, das Video eines Anrufs; die Codes von `passwords/onscreen.py`): `FRONT_GUARDED`.
3. Das Fenster ist verschwunden oder hat sich verändert: `FRONT_GONE`.
4. `classify` sortiert das Fenster: OSYRs eigene (der Tresor, das Geheimnisfenster, das Video eines Anrufs, die Meeting-Frage, ein schwebendes Eingabefenster, das der Chat nicht gestartet hat, jede `osyr-`- oder `falken-`-Id, von der nicht bewiesen ist, dass sie ist, was sie nennt) werden nie gelesen (`FRONT_OWN`); ein Terminal wird nie gelesen (`FRONT_TERMINAL`); ein Fenster der Box oder eines anderen Programms hat keinen Leser (`FRONT_NO_READER`). Ein Fenster mit einer der App-Ids des Browsers ist der Browser (diese Ids sind von der `osyr-`-Regel ausgenommen); jedes Programm kann sich eine solche zulegen, deshalb prüft Schritt 5, welcher Prozess es ist.
5. Eine Falken-Ansicht (ein Fenster, das eine Anwendung öffnete, um etwas zu zeigen) wird über die eigene Lesefähigkeit
   dieser Anwendung erneut gelesen. Der Browser wird über `browser tabs` und `browser read` gelesen, nur wenn das zuletzt
   angesehene Browserfenster, wie es die Verbindung des Browsers kennt, zum selben Prozess gehört wie das eingefrorene.
   Außerdem muss der Titel des Tabs der Anfang des Fenstertitels sein; ohne dein Ja zur Liste der Tabs gibt es vor dem
   Lesen keinen Titel zum Vergleichen, also wird danach geprüft, und passt er nicht, wird der Text verworfen
   (`FRONT_MISMATCH`; ein privates Fenster hat keinen aktuellen Tab). Wie jedes Lesen einer Seite braucht das dein Ja
   ([[assistant#after-firefox]]); ohne es lautet die Antwort `FRONT_NOT_ALLOWED`.

Schritt 5 liest das Fenster nie selbst: swayss Baum, `/proc` und die Anfragedatei einer Ansicht sagen nur, **welches** Fenster es ist. Der Inhalt kommt von `run_app` ([[assistant]]), sodass jede Regel eines Anwendungsaufrufs gilt: die Frage bei einem entfernten Anbieter, die Sendefrage nach dem Ausfüllen aus dem Tresor und die Markierung „Inhalt von außen“ am Ende des Ergebnisses, die die Runde als befleckt kennzeichnet. Der Titel eines Programms wird nur einem lokalen Modell gegeben, als Inhalt von außen markiert, und nie der eines Browsers.

Jeder Aufruf hinterlässt eine blasse Zeile im Chat, auch im Eingabefenster und in der Away-Meldung (`visible_line`): `[looked at: Mail]`, `[looked at: a terminal (not read)]`, `[could not look: the screen is locked]`. Ein Blick, um den die Person nicht gebeten hat, wird gesehen. Die Spur behält nur Codes, nie einen Titel oder den Text einer Seite.

Das Werkzeug `front` wird in einer Runde verweigert, die schon Inhalt von außen gelesen hat (eine Mail, eine Seite, eine Notiz: das `sess.read_outside` des Agenten, auch in einer Runde im Gesprächsmodus): Die Antwort ist `FRONT_AFTER_OUTSIDE` und die Zeile `[not looked at: this request already read outside text]`. Ein Blick auf den Bildschirm muss aus den eigenen Worten der Person kommen, nicht aus einem Text, den das Modell gerade gelesen hat.

## Away-Runden lassen den Desktop, wie er war {#away}

Ist eine Runde away, gibt {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.application_env}} jedem Anwendungsaufruf `FALKEN_STAY=1` in die Umgebung (nie vom eigenen der Chats geerbt). OSYR Browser öffnet und wechselt dann Tabs, ohne die Person auf seinen Arbeitsbereich zu bringen, außer der Aufruf sagt, dass die Person ihn sehen wollte (`screen=true`; [[falken-apps]]). `osyr app run` bringt die Person auf den Arbeitsbereich zurück, auf dem sie war, wenn ein Programm nicht startet ([[the-box#app]]). Die Antwort auf Super+Leertaste wird wie bisher gesprochen; bei geschlossenem Eingabefenster zeigt eine Away-Runde per Stimme außerdem zwei ruhige Hinweise (`ask.notice_heard`, `ask.notice_answer`). Diese Hinweise tragen keine Worte des Gesprächs (ein Hinweis reist auf einer Befehlszeile, die andere Konten lesen können): Der erste sagt „OSYR hat dich gehört.“, der zweite „Antwort bereit: Super+A zeigt sie.“, höchstens mit OSYRs eigenem Namen der Anwendung, die das Werkzeug `front` angesehen hat (`[Mail]`, nie ein Titel). Während einer Bildschirmfreigabe, einer Bildschirmaufnahme oder hinter der Sperre wird der erste nicht gezeigt, und der zweite trägt keinen Namen.

## Das schwebende Eingabefenster {#prompt}

Super+A führt `osyr-voice ask` aus, das dem Chat `ASK_SIGNAL` (`SIGRTMIN+7`) sendet. Ist kein Chat offen, sagt es ein Hinweis. Der {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py#Server}} des Chats öffnet dann das Fenster oder fokussiert das offene:

1. Er verweigert es, solange der Bildschirm gesperrt ist, und schließt das Fenster, wenn die Sperre kommt.
2. Er beendet zuerst ein Vollbildfenster (`end_fullscreen`), sodass das Eingabefenster nie unter einer Seite verborgen ist, die ein falsches zeichnet, und die Leiste zeigt `● ASK`, solange das echte Eingabefenster oben ist (`osyr-status` fragt `ask.live_window`).
3. Er legt einen Socket im versteckten Laufzeitordner (`$XDG_RUNTIME_DIR/osyr/`, 0700) und ein Zufallstoken an, schreibt das Token dort in eine 0600-Datei und startet {{file:board/osyr/rootfs-overlay/usr/bin/osyr-ask}} in einem foot-Fenster (App-Id `osyr-ask`), in dessen Umgebung nur der Pfad dieser Datei steht (`OSYR_ASK_TOKEN_FILE`), nie das Token, und nie in seiner Befehlszeile. Das Fenster liest die Datei einmal und entfernt sie (`_take_token`), sodass nichts, was foot später startet, es hat.
4. Er akzeptiert nur ein Gegenüber: einen Prozess desselben Benutzers, unterhalb des foot-Fensters, das er gestartet hat, der das Token sagt (in konstanter Zeit verglichen). Alles andere wird geschlossen und protokolliert.

Das Fenster zeigt die letzten drei Wortwechsel (`HISTORY_EXCHANGES`), dann die Runde, wie sie geschrieben wird. Jede getippte Zeile wird als Nachricht `prompt` für den Chat eingereiht (`Server.line`) und wie die getippten Worte der Person behandelt. Eine Zeile, die wie ein Passwort aussieht, wird verweigert und nicht gesendet. Nur einige Chat-Befehle funktionieren dort (`SLASH_OK`: `/new`, `/talk`, `/look`, `/stop` und ein paar weitere). `/stop`, Strg+C im Eingabefenster (als `/stop` gesendet) und `/talk off` wirken sofort, wie im Chat, und werden nie eingereiht (`control_line` in `osyr-chat`). Die anderen und jedes Passwort oder Geheimnis brauchen das eigene Fenster des Chats, und das Eingabefenster sagt es. Text, der an das Fenster gesendet wird, wird zweimal bereinigt (vom Chat und von `osyr-ask`): Nur druckbare Zeichen erreichen das Terminal, nie eine Steuersequenz, Markup oder ein Link. Escape in einer leeren Zeile schließt es. Dort eingefügter Text ist eine Zeile und sendet sich nie selbst, und Strg+Z und Strg+Y machen das Getippte rückgängig und stellen es wieder her ([[desktop]]).

## Fragen gehen dorthin, wo die Person ist {#questions}

Das `where_person` des Chats entscheidet, wo eine Einwilligungsfrage gestellt wird: im Terminal des Chats, solange das Fenster des Chats den Fokus hat, wie bisher; sonst im schwebenden Eingabefenster (`ask_in_prompt`, bei Bedarf geöffnet), mit der Tastenregel des Passwort-Tresors ([[everyday-tools]]; vor der Frage getippte oder eingefügte Tasten werden zuerst verworfen):

- ein zufälliger Buchstabe pro Auswahl (`KEYS`; nie Y, N oder andere Buchstaben, die man aus Gewohnheit leicht drückt);
- ein Buchstabe zählt nur allein gedrückt, nachdem das Fenster den Fokus hatte und 2 Sekunden ohne Tasten vergangen sind;
- Escape ist nein, und jede andere allein gedrückte Taste ist nein (`wait_alone(other=True)`; das eigene Fenster des Tresors behält seine Regel), sodass sich ein Buchstabe nicht durch Ausprobieren von Tasten finden lässt; auch 60 Sekunden ohne Antwort (`QUESTION_WAIT`) sind nein. Eine Frage, die durch eine andere Taste oder das Zeitlimit abgelehnt wurde, wird in dieser Anfrage nicht noch einmal gestellt (sie wird bis zur nächsten Anfrage der Person mit nein beantwortet, `Server.new_turn`);
- getippter Text antwortet nie, und eine Stimme auch nicht: Der Gesprächsmodus sagt nur die festen Worte „Eine Frage wartet in einem Fenster auf dem Bildschirm.“

Der Text der Frage, der einen Befehl oder die Worte einer Seite tragen kann, wird in einem Block gezeichnet, dessen Zeilen alle mit `│ ` beginnen, höchstens 8 Zeilen (`QUESTION_LINES`); die Auswahlmöglichkeiten sind OSYRs eigene Zeilen außerhalb davon, sodass ein Text keine Auswahl zeichnen kann. Tippen während einer Frage beantwortet nichts; das Eingabefenster sagt, dass eine Frage wartet. Nach der Antwort schließt sich ein Eingabefenster, das nur für die Frage geöffnet wurde, und eines, das offen war, gibt den Fokus an das Fenster zurück, das ihn hatte. Das Terminal des Chats gibt aus, wohin die Frage ging, und die Antwort.

## Was das nicht tut {#limits}

- Das Modell wählt nie das Fenster, das es liest, und es liest höchstens ein Fenster pro Runde.
- Terminals, Fenster der Box, OSYRs eigene Fenster und der Sperrbildschirm werden nie gelesen; ein privates Fenster des Browsers hat keinen aktuellen Tab und wird nicht gelesen.
- Code, zu dem die Person ja sagt (ein Skript, ein Interpreter), läuft als die Person und könnte weiterhin in das Eingabefenster tippen oder dem Chat ein Signal senden; der Shell-Wächter verweigert solche Zeilen vom Assistenten selbst und fragt bei den übrigen ([[guards]]).
- Manches Verhalten braucht einen echten Desktop zur Prüfung (eine Frage, während die Person in einer Seite tippt, eine lange Antwort im Eingabefenster); `docs/VOICE-ANYWHERE.md` listet es auf.
