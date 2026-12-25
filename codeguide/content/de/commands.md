---
id: commands
title: Jeder osyr-Befehl
summary: Die vollständige Liste der osyr-Befehle, beim Bau dieses Leitfadens aus dem eigenen Parser der Befehlszeile gelesen, mit der Datei, die jeden umsetzt, und dem Kapitel, das ihn erklärt.
commit: 4d608411
---

Diese Liste ist nicht von Hand geschrieben: Der Builder des Leitfadens fragt den Parser des Befehls `osyr` nach jedem Befehl und
Unterbefehl ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}}), sodass sie für
den Code, aus dem sie gebaut wurde, immer vollständig ist. Jeder Bereich (space) meldet sich aus seinem eigenen Modul an (eine Funktion `register`); die Spalte „Code“
ist das Modul, dessen Funktion den Befehl ausführt. Die Hilfetexte sind die des Parsers, auf Englisch.

Als intern markierte Schritte führt das System selbst aus (beim Start, vom Desktop), und sie sind der Hilfe des Assistenten
verborgen; `ui restore` gehört der Person allein, und der Assistent hat den Befehl nicht. Wie die Befehlszeile funktioniert, erklärt [[osyr-cli]].

## So liest man die Liste {#read}

Jeder Bereich (das erste Wort nach `osyr`) hat eine eigene Tabelle. Unterbefehle sind unter ihrem übergeordneten eingerückt. Die Spalten:

- **Befehl**: was man nach `osyr` tippt. Jeder Befehl akzeptiert außerdem `--json`, an jeder Stelle, und antwortet mit denselben
  fünf Feldern ([[osyr-cli#result]]).
- **Was er tut**: der Hilfetext des Parsers, auf Englisch, welche Sprache die Seite auch hat.
- **Code**: die Datei, deren Funktion den Befehl ausführt (bei einem Bereich mit vielen Teilen das Modul, aus dem die meisten
  stammen).
- **Kapitel**: das Kapitel dieses Leitfadens, das ihn erklärt. Ist sie leer, beansprucht noch kein Kapitel diesen Befehl.

## Was nicht in der Liste steht {#not}

- **Falken-Anwendungen.** Befehle wie `osyr notes ...` werden von jeder Anwendung deklariert, nicht vom Parser, deshalb
  listet der Builder sie getrennt, nach den Bereichen, mit der Beschreibung jeder Anwendung ([[falken-apps]]).
- **Versteckte Optionen.** Optionen, die ein Geheimnis tragen oder eine Frage überspringen (`--confirm`, `--yes`, `--password` ...), sind
  mit Absicht aus der Hilfe des Assistenten weggelassen ([[osyr-cli#help]]).
- **Andere Programme.** Viele Programme heißen `osyr-something` (`osyr-chat`, `osyr-diag`, `osyr-install`). Sie sind eigene
  Programme, keine Teile des Befehls `osyr`, und werden in den Kapiteln ihrer Bereiche erklärt.

:::commands
:::
