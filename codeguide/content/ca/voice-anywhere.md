---
id: voice-anywhere
title: Veu a tot arreu: la finestra de davant i l'indicador flotant
short: Veu a tot arreu
summary: Com prémer per parlar, el mode de conversa i un indicador flotant (Súper+A) arriben a l'assistent des de qualsevol finestra: la finestra de davant congelada pel sistema, l'eina front, preguntes fetes on és la persona i torns que deixen l'escriptori com era.
commit: be28ecde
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
la finestra del xat quan es va congelar. Escrita al xat no és mai d'absència. El xat sol a la pantalla compta com a ser al xat
(`query_both` ho diu encara que no hi hagi cap altra finestra), i quan no es pot preguntar res a sway la persona es
considera al xat: mai l'indicador per defecte.

### La finestra congelada a les ordres del xat {#front-env}

Nou a la v0.72.0. La finestra congelada ([[glossary#front-window-freeze]]) respon també a «mou aquesta finestra a l'escriptori 2». Abans de cada ordre `osyr app`, `osyr-chat` posa la finestra de la petició a l'entorn de l'ordre com a `OSYR_FRONT_WINDOW` (`FRONT_ENV`; s'esborra abans, de manera que un valor vell no es queda mai). El valor el fa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#to_env}}: l'id de contenidor, el pid, l'hora d'arrencada del pid i l'app id o la classe X11, com a JSON, mai un títol, o `none` quan no hi havia finestra. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#from_env}} el llegeix de nou com un `Snapshot`, i `still_there` comprova una altra vegada que l'id, el pid, la seva hora d'arrencada i l'app id continuen sent els mateixos abans que `osyr app move front` o `osyr app where front` ([[the-box#desktops]]) toquin res; si no, la resposta és `APP_FRONT_GONE`. Des del xat no es fa servir mai el focus en viu: quan l'ordre s'executa pot ser la finestra mateixa del xat. Fora del xat (una ordre en un terminal) la variable no hi és i es fa servir el focus en viu, sense comptar les finestres del terminal mateix. `osyr-chat` treu la variable un altre cop tan bon punt acaba la crida (`_run_osyr_args`), de manera que res més del que arrenca no l'hereta, i `app run` la deixa fora dels programes que arrenca.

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
   lector (`FRONT_NO_READER`). Una finestra amb un dels app id del navegador és el navegador (aquests ids queden fora de la regla d'`osyr-`); qualsevol programa se'n pot atribuir un, de manera que el pas 5 comprova quin procés és.
5. Una vista Falken (una finestra que una aplicació ha obert per mostrar alguna cosa) es torna a llegir mitjançant la
   capacitat de lectura pròpia d'aquesta aplicació. El navegador es llegeix mitjançant `browser tabs` i `browser read`,
   només quan l'última finestra del navegador que s'ha mirat, segons la coneix l'enllaç del navegador, és del mateix
   procés que la congelada. El títol de la pestanya ha de ser a més el començament del títol de la finestra; sense el teu
   sí per veure la llista de pestanyes no hi ha cap títol per comparar abans de llegir, així que es comprova després, i
   si no coincideix el text es llença (`FRONT_MISMATCH`; una finestra privada no té pestanya actual). Com tota lectura
   d'una pàgina, necessita el teu sí ([[assistant#after-firefox]]); sense ell la resposta és `FRONT_NOT_ALLOWED`.

El pas 5 no llegeix mai la finestra mateixa: l'arbre de sway, `/proc` i el fitxer de petició d'una vista només diuen **quina** finestra és.
El contingut ve de `run_app` ([[assistant]]), de manera que s'apliquen totes les regles d'una crida d'aplicació: la pregunta per a un
proveïdor remot, la pregunta d'enviament després d'omplir amb la caixa de contrasenyes, i la marca de contingut de fora al final del resultat, que
tacha el torn. El títol d'un programa només es dona a un model local, marcat com a contingut de fora, i mai el d'un navegador.

Cada crida deixa una línia tènue al xat, també a l'indicador i a l'avís d'absència (`visible_line`):
`[looked at: Mail]`, `[looked at: a terminal (not read)]`, `[could not look: the screen is locked]`. Una mirada que la persona
no ha demanat es veu. El rastre només guarda codis, mai un títol ni el text d'una pàgina.

L'eina `front` es rebutja en un torn que ja ha llegit contingut de fora (un correu, una pàgina, una nota: el
`sess.read_outside` de l'agent, també en un torn del mode de conversa): la resposta és `FRONT_AFTER_OUTSIDE` i la línia
`[not looked at: this request already read outside text]`. Una mirada a la pantalla ha de venir de les paraules de la
persona, no d'un text que el model acaba de llegir.

## Els torns d'absència deixen l'escriptori com era {#away}

Quan un torn és d'absència, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.application_env}} dona a cada crida d'aplicació `FALKEN_STAY=1` a
l'entorn (mai heretat del propi del xat). OSYR Browser llavors obre i canvia de pestanya sense portar la
persona a la seva àrea de treball, tret que la crida digui que la persona ha demanat veure'l (`screen=true`; [[falken-apps]]).
`osyr app run` torna la persona a l'àrea de treball on era quan un programa no arrenca ([[the-box#app]]).
La resposta de Súper+Espai es parla com abans; amb l'indicador tancat, un torn de veu d'absència també mostra dos avisos tranquils
(`ask.notice_heard`, `ask.notice_answer`). Aquests avisos no porten cap paraula de la conversa (un avís viatja per una
línia d'ordres que altres comptes poden llegir): el primer diu «L'OSYR t'ha sentit.», el segon «Resposta a punt: Super+A la mostra.»,
amb com a molt el nom propi d'OSYR de l'aplicació que l'eina `front` ha mirat (`[Mail]`, mai un títol). Durant una
compartició de pantalla, una gravació de pantalla o darrere el bloqueig, el primer no es mostra i el segon no porta cap nom.

## L'indicador flotant {#prompt}

Súper+A executa `osyr-voice ask`, que envia al xat `ASK_SIGNAL` (`SIGRTMIN+7`). Sense cap xat obert, un avís ho diu.
El {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py#Server}} del xat llavors obre la finestra, o dona el focus a
la que ja és oberta:

1. Es nega mentre la pantalla és bloquejada, i tanca la finestra quan el bloqueig surt.
2. Primer acaba una finestra a pantalla completa (`end_fullscreen`), de manera que l'indicador no quedi mai amagat sota una pàgina que dibuixi un
   fals, i la barra mostra `● ASK` mentre l'indicador real és present (`osyr-status` pregunta a `ask.live_window`).
3. Fa un sòcol a la carpeta d'execució amagada (`$XDG_RUNTIME_DIR/osyr/`, 0700) i un testimoni aleatori, hi escriu el
   testimoni en un fitxer 0600, i arrenca {{file:board/osyr/rootfs-overlay/usr/bin/osyr-ask}} en una finestra foot (id
   d'aplicació `osyr-ask`) amb només el camí d'aquest fitxer a l'entorn (`OSYR_ASK_TOKEN_FILE`), mai el testimoni i mai a la
   línia d'ordres. La finestra llegeix el fitxer una vegada i l'elimina (`_take_token`), de manera que res del que foot arrenqui després el té.
4. Només accepta un parell: un procés del mateix usuari, sota la finestra foot que ha arrencat, que digui el testimoni
   (comparat en temps constant). Qualsevol altra cosa es tanca i es deixa rastre.

La finestra mostra els tres últims intercanvis (`HISTORY_EXCHANGES`), després el torn tal com s'escriu. Cada línia escrita es
posa a la cua del xat com un missatge `prompt` (`Server.line`) i es tracta com les paraules escrites de la persona. Una línia que sembla
una contrasenya es rebutja i no s'envia. Només alguns ordres del xat hi funcionen (`SLASH_OK`: `/new`, `/talk`, `/look`,
`/stop` i alguna més). `/stop`, Ctrl+C a l'indicador (enviat com a `/stop`) i `/talk off` actuen a l'acte, com al xat,
i no es posen mai a la cua (`control_line` a `osyr-chat`). Els altres, i qualsevol contrasenya o
secret, necessiten la finestra pròpia del xat, i l'indicador ho diu. El text enviat a la finestra es neteja dues vegades (pel xat i per
`osyr-ask`): només hi arriben caràcters imprimibles al terminal, mai una seqüència de control, marcat ni un enllaç. Escapada
en una línia buida el tanca. El text que s'hi enganxa és una sola línia i mai no s'envia sol, i Ctrl+Z i Ctrl+Y desfan i refan el que escrius ([[desktop]]).

## Les preguntes van on és la persona {#questions}

El `where_person` del xat decideix on es fa una pregunta de consentiment: al terminal del xat mentre la finestra del xat
té el focus, com abans; si no, a l'indicador flotant (`ask_in_prompt`, obert si cal), amb la regla de tecles de
la caixa de contrasenyes ([[everyday-tools]]; les tecles escrites o enganxades abans de la pregunta es descarten primer):

- una lletra aleatòria per opció (`KEYS`; mai Y, N ni altres lletres fàcils de prémer per costum);
- una lletra només compta premuda sola, després que la finestra hagi tingut el focus i 2 segons sense tecles;
- Escapada és no, i qualsevol altra tecla premuda sola és no (`wait_alone(other=True)`; la finestra pròpia de la caixa de
  contrasenyes manté la seva regla), de manera que una lletra no es pot trobar provant tecles; 60 segons sense resposta (`QUESTION_WAIT`) també és no. Una
  pregunta refusada per una altra tecla o pel límit de temps no es torna a fer en aquesta petició (es respon no fins a la
  petició següent de la persona, `Server.new_turn`);
- el text escrit mai no respon, ni tampoc una veu: el mode de conversa només diu les paraules fixes «A question is
  waiting in a window on the screen.»

El text de la pregunta, que pot portar una ordre o paraules d'una pàgina, es dibuixa en un bloc on cada línia comença amb
`│ `, com a molt 8 línies (`QUESTION_LINES`); les opcions són línies pròpies d'OSYR fora d'ell, de manera que un text no pot dibuixar una opció.
Escriure durant una pregunta no respon res; l'indicador diu que hi ha una pregunta esperant. Després de la resposta, un indicador obert
només per a la pregunta es tanca, i un que era obert torna el focus a la finestra que el tenia. El terminal del xat imprimeix on ha anat la pregunta i la resposta.

## El que això no fa {#limits}

- El model no tria mai la finestra que llegeix, i en llegeix com a màxim una per torn.
- Els terminals, les finestres de la caixa, les finestres pròpies d'OSYR i la pantalla de bloqueig no es llegeixen mai; una finestra privada del navegador no té
  pestanya actual i no es llegeix.
- El codi al qual la persona diu que sí (un guió, un intèrpret) s'executa com la persona i encara podria escriure a l'indicador o
  enviar un senyal al xat; el guarda del shell rebutja aquestes línies de l'assistent mateix i pregunta pel que resta ([[guards]]).
- Alguns comportaments necessiten un escriptori real per comprovar-los (una pregunta mentre la persona escriu en una pàgina, una resposta llarga a
  l'indicador); `docs/VOICE-ANYWHERE.md` els llista.
