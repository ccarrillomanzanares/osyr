---
id: voice-anywhere
title: Veu a tot arreu: la finestra de davant i l'indicador flotant
short: Veu a tot arreu
summary: Com prémer per parlar, el mode de conversa i un indicador flotant (Súper+A) arriben a l'assistent des de qualsevol finestra: la finestra de davant congelada pel sistema, l'eina front, preguntes fetes on és la persona i torns que deixen l'escriptori com era.
commit: 259f4a4b
---

## Per què existeix aquesta peça {#why}

L'assistent viu en una finestra de xat a la primera àrea de treball. Fins a la v0.70.0, una persona que parlava amb prémer per
parlar des d'una altra finestra rebia una resposta parlada, però qualsevol pregunta que l'assistent havia de fer («ho puc fer?») només es
podia respondre al terminal del xat, i algunes eines portaven la persona a una altra àrea de treball. Una persona que no pot parlar ni
sentir no tenia manera de preguntar sense anar al xat.

Aquesta peça fa que l'assistent es pugui fer servir des de qualsevol finestra, en quatre parts:

1. **La finestra de davant** la registra el sistema quan comença una petició, mai la nomena el model.
2. **L'eina `front`** deixa que el model miri aquesta finestra, només quan la persona es refereix a la pantalla («aquest
   correu», «el que tinc aquí») i només mitjançant el lector propi de l'aplicació i les seves regles.
3. **L'indicador flotant** (Súper+A) és una finestra petita per damunt de qualsevol altra, on la persona escriu a l'assistent i
   en llegeix les respostes: la mateixa conversa que el xat.
4. **Els torns d'absència es queden quiets**: una petició feta mentre la persona no és al xat no canvia cap escriptori ni cap focus tret que
   la persona hagi demanat veure alguna cosa.

Tot continua passant al procés del xat (`osyr-chat`, [[assistant]]): és l'únic lloc on viu la
conversa. La veu mateixa s'explica a [[voice]].

:::why
Cada part segueix una sola regla: el que el sistema sap (quina finestra tenia el focus, quines tecles ha premut la persona) es té per fiable;
el que diu una pàgina, un correu o el model, no. Per això la finestra es congela a partir dels esdeveniments propis de sway, l'eina no té
arguments, i una pregunta només es respon amb una tecla que la persona prem en una finestra que el xat ha arrencat.
:::

## La finestra de davant {#front}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py}} guarda el registre. El seu
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#Watcher}} és un fil del xat que executa
`swaymsg -t subscribe` i guarda, a cada moment, l'última finestra amb focus que no és ni la del xat ni la de l'indicador
flotant (els seus pids s'exclouen). Quan una petició comença, el xat hi copia aquesta finestra (`Watcher.freeze`):

| Petició | Quan es congela la finestra |
| --- | --- |
| prémer per parlar | en prémer la tecla: `osyr-voice start` envia al xat `FRONT_SIGNAL` (`SIGRTMIN+6`) |
| mode de conversa | al començament de cada enunciat (`on_speech` de `Talk`, [[voice#talk]]) |
| l'indicador flotant | quan Súper+A l'obre |
| escrit al xat | en prémer Intro |

El registre congelat (`Snapshot`) anomena la finestra pel número de contenidor de sway, el seu pid amb l'hora d'inici del pid i el seu id
d'aplicació. Quan es llegeix més tard i qualsevol dels tres difereix, la resposta és `FRONT_GONE`. Un programa com a molt pot fer que el xat
congeli el focus real de sway en aquell moment; res no pot escriure una finestra al registre.

`front.is_away` decideix si una petició és **d'absència**: una petició de veu, sentida o d'indicador la persona de la qual no era a
la finestra del xat quan es va congelar. Escrita al xat no és mai d'absència.

## L'eina `front` {#front-tool}

El xat ofereix sempre al model una eina `front`. No té arguments i serveix per a frases que es refereixen a la pantalla.
El `tool_front` del xat crida {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#describe}}, que treballa en aquest
ordre:

1. Cap finestra congelada (la persona era al xat): `FRONT_NONE`. Una segona crida en el mateix torn: `REPEATED`.
2. La pantalla és bloquejada: `FRONT_LOCKED`. Hi ha alguna cosa privada a la pantalla (la finestra de la caixa de contrasenyes, una contrasenya mostrada, un
   secret, el vídeo d'una trucada; els codis de `passwords/onscreen.py`): `FRONT_GUARDED`.
3. La finestra ha desaparegut o ha canviat: `FRONT_GONE`.
4. `classify` classifica la finestra: les pròpies d'OSYR (la caixa de contrasenyes, la finestra de secrets, el vídeo d'una trucada, la pregunta de la reunió, un
   indicador flotant que el xat no ha arrencat, qualsevol id `osyr-` o `falken-` que no es demostri que és el que diu) no es llegeixen mai
   (`FRONT_OWN`); un terminal no es llegeix mai (`FRONT_TERMINAL`); una finestra de la caixa o d'un altre programa no té
   lector (`FRONT_NO_READER`).
5. Una vista Falken (una finestra que una aplicació ha obert per mostrar alguna cosa) es torna a llegir mitjançant la capacitat de lectura pròpia d'aquesta aplicació; una pestanya del navegador Falken mitjançant `browser read`; Firefox només quan la persona ha permès que l'assistent
   hi treballi i ha mirat aquesta mateixa finestra de Firefox per última vegada (si no, `FRONT_NOT_ALLOWED` o `FRONT_MISMATCH`).

El pas 5 no llegeix mai la finestra mateixa: l'arbre de sway, `/proc` i el fitxer de petició d'una vista només diuen **quina** finestra és.
El contingut ve de `run_app` ([[assistant]]), de manera que s'apliquen totes les regles d'una crida d'aplicació: la pregunta per a un
proveïdor remot, la pregunta d'enviament després d'omplir amb la caixa de contrasenyes, i la marca de contingut de fora al final del resultat, que
tacha el torn. El títol d'un programa només es dona a un model local, marcat com a contingut de fora, i mai el d'un navegador.

Cada crida deixa una línia tènue al xat, també a l'indicador i a l'avís d'absència (`visible_line`):
`[looked at: Mail]`, `[looked at: a terminal (not read)]`, `[could not look: the screen is locked]`. Una mirada que la persona
no ha demanat es veu. El rastre només guarda codis, mai un títol ni el text d'una pàgina.

L'eina `front` es rebutja en un torn que ja ha llegit contingut de fora (una pàgina, un correu, un resultat d'eina marcat com a
contingut de fora).

## Els torns d'absència deixen l'escriptori com era {#away}

Quan un torn és d'absència, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.application_env}} dona a cada crida d'aplicació `FALKEN_STAY=1` a
l'entorn (mai heretat del propi del xat). El navegador Falken llavors obre i canvia de pestanya sense portar la
persona a la seva àrea de treball, tret que la crida digui que la persona ha demanat veure'l (`screen=true`; [[falken-apps]]).
`osyr app run` torna la persona a l'àrea de treball on era quan un programa no arrenca ([[the-box#app]]).
La resposta de Súper+Espai es parla com abans; amb l'indicador tancat, un torn de veu d'absència també mostra dos avisos tranquils
(`ask.notice_heard`, `ask.notice_answer`). Aquests avisos no porten cap paraula de la conversa: un diu que la petició s'ha
sentit, l'altre que la resposta és a punt i que Súper+A la mostra.

## L'indicador flotant {#prompt}

Súper+A executa `osyr-voice ask`, que envia al xat `ASK_SIGNAL` (`SIGRTMIN+7`). Sense cap xat obert, un avís ho diu.
El {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py#Server}} del xat llavors obre la finestra, o dona el focus a
la que ja és oberta:

1. Es nega mentre la pantalla és bloquejada, i tanca la finestra quan el bloqueig surt.
2. Primer acaba una finestra a pantalla completa (`end_fullscreen`), de manera que l'indicador no quedi mai amagat sota una pàgina que dibuixi un
   fals, i la barra mostra `● ASK` mentre l'indicador real és present (`osyr-status` pregunta a `ask.live_window`).
3. Fa un sòcol a la carpeta d'execució amagada (`$XDG_RUNTIME_DIR/osyr/`, 0700) i un testimoni aleatori, i arrenca
   {{file:board/osyr/rootfs-overlay/usr/bin/osyr-ask}} en una finestra foot (id d'aplicació `osyr-ask`) amb el testimoni al seu
   entorn, mai a la línia d'ordres. La finestra se'l treu de l'entorn de seguida.
4. Només accepta un parell: un procés del mateix usuari, sota la finestra foot que ha arrencat, que digui el testimoni
   (comparat en temps constant). Qualsevol altra cosa es tanca i es deixa rastre.

La finestra mostra els tres últims intercanvis (`HISTORY_EXCHANGES`), després el torn tal com s'escriu. Cada línia escrita es
posa a la cua del xat com un missatge `prompt` (`Server.line`) i es tracta com les paraules escrites de la persona. Una línia que sembla
una contrasenya es rebutja i no s'envia. Només alguns ordres del xat hi funcionen (`SLASH_OK`: `/new`, `/talk`, `/look`,
`/stop` i alguna més); `/stop` atura el torn que s'està executant, com al xat. Els altres, i qualsevol contrasenya o
secret, necessiten la finestra pròpia del xat, i l'indicador ho diu. El text enviat a la finestra es neteja dues vegades (pel xat i per
`osyr-ask`): només hi arriben caràcters imprimibles al terminal, mai una seqüència de control, marcat ni un enllaç. Escapada
en una línia buida el tanca.

## Les preguntes van on és la persona {#questions}

El `where_person` del xat decideix on es fa una pregunta de consentiment: al terminal del xat mentre la finestra del xat
té el focus, com abans; si no, a l'indicador flotant (`ask_in_prompt`, obert si cal), amb la regla de tecles de
la caixa de contrasenyes ([[everyday-tools]]):

- una lletra aleatòria per opció (`KEYS`; mai Y, N ni altres lletres fàcils de prémer per costum);
- una lletra només compta premuda sola, després que la finestra hagi tingut el focus i 2 segons sense tecles;
- Escapada és no, qualsevol altra tecla és no, i 60 segons sense resposta (`QUESTION_WAIT`) és no;
- el text escrit mai no respon, ni tampoc una veu: el mode de conversa només diu les paraules fixes «A question is
  waiting in a window on the screen.»

El terminal del xat imprimeix on ha anat la pregunta i la resposta.

## El que això no fa {#limits}

- El model no tria mai la finestra que llegeix, i en llegeix com a màxim una per torn.
- Els terminals, les finestres de la caixa, les finestres pròpies d'OSYR i la pantalla de bloqueig no es llegeixen mai; una finestra privada de Firefox no té
  pestanya actual i no es llegeix.
- El codi al qual la persona diu que sí (un guió, un intèrpret) s'executa com la persona i encara podria escriure a l'indicador o
  enviar un senyal al xat; el guarda del shell rebutja aquestes línies de l'assistent mateix i pregunta pel que resta ([[guards]]).
- Alguns comportaments necessiten un escriptori real per comprovar-los (una pregunta mentre la persona escriu en una pàgina, una resposta llarga a
  l'indicador); `docs/VOICE-ANYWHERE.md` els llista.
