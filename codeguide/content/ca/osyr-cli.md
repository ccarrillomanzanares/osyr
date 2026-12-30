---
id: osyr-cli
title: L'ordre osyr i les seves respostes JSON
short: L'ordre osyr
summary: Una sola ordre per a la persona i per a l'assistent: com cli.py reparteix cada ordre al seu espai, la forma del resultat que retorna cada ordre, l'ajuda per al model i la traça que deixa cada execució.
commit: be28ecde
---

## Per què existeix aquesta peça {#why}

OSYR està fet per a un model local petit. Un model d'uns quants milers de milions de paràmetres és bo seguint una recepta fixa i
dolent llegint la sortida lliure de les eines de Linux: `nmcli`, `iw`, `lsblk` i `systemctl` imprimeixen de maneres diferents, i
un error en llegir-los és una acció equivocada. La resposta del projecte (vegeu [[start-here]]) és adaptar el sistema al
model: donar a tot el sistema **una sola ordre, `osyr`**, les respostes de la qual tenen sempre la mateixa forma.

La mateixa ordre la fa servir la persona en un terminal. Així una persona que escriu `osyr net status` i l'assistent que l'executa
fan servir el mateix programa, les mateixes comprovacions i, amb `--json`, els mateixos camps. Aquest capítol explica com es munta aquesta ordre:
com troba el codi adequat per a una ordre, com és cada resposta, com funciona l'ajuda per al
model, i els pocs ajudants petits que comparteix cada ordre. El que fa cada ordre per dins pertany al capítol de la
seva àrea; la llista completa és a [[commands]].

## Del teclat a una ordre {#dispatch}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr}} fa onze línies. Dona nom `osyr` al procés
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}}), posa `/usr/lib/osyr` al camí d'importació i
crida `main()` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#main}}. Tota la resta és un paquet Python,
`osyr`, a `/usr/lib/osyr/osyr/` (el `__init__.py` de la carpeta és una descripció d'un paràgraf del
contracte).

### Espais i `register` {#register}

Un **espai** és la primera paraula després d'`osyr`: `net`, `ui`, `files`, `update`... Cada espai és un mòdul (o un petit
paquet) i cada mòdul té una funció `register(sub)`. Afegeix el seu propi subanalitzador a l'analitzador principal amb
`sub.add_parser(name, help=...)`, afegeix les seves subordres i opcions, i hi enllaça la funció que executa cadascuna
amb `set_defaults(func=...)`. `ui` n'és un bon exemple: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py#register}}
registra ell mateix `brightness`, `keyboard`, `clock` i `screenshot`, i demana a `idle`, `theme` i `display` que afegeixin les
seves ([[desktop]]). També hi afegeix `ui restore`, una ordre només de la persona: es deixa fora quan l'analitzador es construeix dins del xat (`PERSON_COMMANDS` a `ui.py`, o `OSYR_CHAT_SESSION`).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}} és l'únic lloc on existeix la llista d'espais.
Importa cada mòdul i crida el seu `register`, en una sola llista fixa (gairebé alfabètica); `people` ([[people-and-homes]]) es
carrega a part, i només quan el seu fitxer existeix (un error a dins no s'amaga). L'analitzador és **argparse** de la
biblioteca estàndard de Python, embolcallat en una classe petita, `Parser`, el `error()` de la qual llança `UsageError` en lloc d'imprimir
i sortir. Així el xat de l'assistent pot preguntar «aquesta ordre és vàlida?» sense que l'analitzador escrigui a la
pantalla.

:::note
`--json` s'accepta en qualsevol posició (`osyr net status --json`). `main` el treu de la llista d'arguments abans
d'analitzar, de manera que cap ordre no l'ha de declarar.
:::

### Executar una ordre {#main}

`main(argv)` fa això, per ordre:

1. Construeix l'analitzador i treu `--json`.
2. Comprova si la primera paraula és una **aplicació Falken** (`falken_app`): una paraula que no és cap dels espais propis d'osyr
   però és el nom d'una aplicació instal·lada, com a `osyr notes list`. Aquestes ordres no són a l'analitzador;
   cada aplicació declara les seves, i `falkencli.run` les gestiona ([[falken-apps]]). Un espai propi d'osyr guanya sempre
   sobre una aplicació amb el mateix nom.
3. En cas contrari analitza els arguments. Un error esdevé el resultat `USAGE` amb la pista «Run: osyr --help».
4. Executa la funció de l'ordre, `args.func(args)`, que retorna un `Result` (més avall).
5. Si res llança una excepció, la resposta continua sent un resultat, `INTERNAL_ERROR`, amb la pista «A fault in OSYR itself, not
   something to try again» (una fallada d'OSYR mateix, no cal tornar-ho a provar) i la línia que diu com informar-ne. Ctrl+C acaba amb el codi de sortida 130. Una classe de fallada no és una fallada d'OSYR: un `OSError` sobre un fitxer o una carpeta amb un dels números d'error de `FILE_ERRNOS` (disc de només lectura, sense permís, disc ple, no existeix la carpeta...) esdevé el resultat `FILE_ERROR`, amb el lloc i el motiu en paraules senzilles de `why_not` (`_WHY` a `result.py`), perquè és un problema de la persona. Una ordre que ho sap millor ja ha respost amb les seves paraules (com fa `osyr passwords export` amb `CANNOT_WRITE`), de manera que això és la xarxa de sota; el lloc es continua traçant com una caiguda, perquè es trobi una ordre que ho hauria d'haver recollit.
   Quin `OSError` compta ho decideix `persons_file_error` a `cli.py`: els errors de disc (`DISK_ERRNOS`: només lectura, ple, sense permís, entrada/sortida) compten sempre que anomenin un fitxer,
   però «no existeix el fitxer» i semblants només amb una ruta completa fora dels llocs propis d'OSYR (`SYSTEM_PLACES` i les carpetes `osyr` de la persona); un error en arrencar un programa, o un fitxer propi d'OSYR que falta,
   continua sent `INTERNAL_ERROR` ([[glossary#file-error]]).
   (Nou a la v0.72.0.)
6. **Deixa una traça** (`trace.record`) de les paraules de l'ordre, el seu codi de resultat i quant ha trigat. Mai
   els seus arguments ni la seva resposta. Les traces són el que recull l'informe de problema ([[diagnostics]]). Dues excepcions registren només
   les fallades: `clipboard record`, que s'executa a cada còpia, i un resultat marcat `quiet` (des de la v0.73.0: una resposta ok
   que no ha fet res, com l'execució per temporitzador dels recordatoris que no tenien res a dir, `remind.py`).
7. Imprimeix el resultat i surt amb 0 (`ok`) o 1.

## La forma de cada resposta: Result {#result}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/result.py#Result}} és l'única cosa que retorna una ordre. Els seus camps:

| Camp | Significat |
| --- | --- |
| `ok` | cert o fals |
| `code` | un codi estable en anglès, `OK` o un error com `NET_NO_LINK`; això és el que fan servir els scripts i el model per bifurcar |
| `data` | només el que cal, com un diccionari petit |
| `hint` | el pas següent suggerit, una línia |
| `confirm` | un testimoni, posat quan l'ordre es nega a fer una cosa destructiva fins que es confirma |
| `text` | la mateixa resposta per a una persona (no forma part del JSON) |
| `say` | per a la resposta d'una aplicació, una frase per dir en veu alta (només s'afegeix al JSON quan està posada) |
| `quiet` | una resposta ok que no deixa cap línia a la traça (no forma part del JSON) |
| `trace` | recomptes addicionals i paraules fixes per a la línia de la traça (mai el contingut) |

`emit(as_json)` l'imprimeix. Amb `--json` la línia és `{"ok", "code", "data", "hint", "confirm"}` (més `say`). Sense
això una persona rep el `text`, o `ERROR <codi>` quan no n'hi ha, després la pista; una fallada va a l'error estàndard.
`fail(code, hint, data, text)` és la manera curta de construir un resultat fallit. `REPORT` és una frase compartida («the user
types /report in the chat, or runs osyr-diag») que les pistes afegeixen després d'una fallada, de manera que el model sàpiga que no ha d'executar ell mateix el
diagnòstic.

:::why
Dues regles mantenen el model fora de problemes. El **codi** és estable i documentat, de manera que una recepta pot dir «si
`NET_NO_LINK`, fes X» en lloc d'analitzar paraules. La **pista** posa el pas següent a la resposta, de manera que el model no
l'ha de recordar. Una pista també és una instrucció que el model seguirà, de manera que les pistes s'escriuen amb cura.
:::

### Confirmar una cosa destructiva {#confirm}

Una ordre que esborra, substitueix o envia alguna cosa no ho fa la primera vegada. Retorna `ok: false`, el codi
`CONFIRM_REQUIRED` i un testimoni d'un sol ús a `confirm`, amb la pregunta a la pista (per exemple a `files.py`,
`archive.py`, `box.py`, `ai.py`). L'ordre només s'executa quan es crida de nou amb `--confirm <testimoni>`. Al xat, el
xat afegeix ell mateix `--confirm` després que la persona digui que sí; una ordre escrita pel model que ja porta
`--confirm` o `--elevated` es rebutja amb `USAGE` (a `osyr-chat`; vegeu [[guards]]).

## Ajuda per al model: help_for i validate {#help}

Les instruccions fixes de l'assistent anomenen les ordres però no poden contenir totes les opcions de totes les ordres. Per això el xat demana
ajuda a `cli.py` només quan cal:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#validate}} diu si una ordre existeix i s'analitza, i
  retorna l'error en cas contrari. El xat la crida abans de demanar a la persona que aprovi una ordre, de manera que a ningú no se li pregunta
  per una ordre que no existeix, i el model rep l'error per corregir-se. Per a una aplicació Falken
  accepta l'ordre: l'aplicació comprova els seus propis arguments.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_request}} diu si les paraules són una petició
  d'ajuda (`screen record --help`). Només compta quan cada paraula abans de `--help` és el nom d'una ordre: a
  `box run du -h x` el `-h` pertany a `du`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_for}} escriu aquesta ajuda: una línia d'ús, les
  subordres i les opcions, cadascuna amb el text d'ajuda de l'analitzador, tallat a 1.500 caràcters. Amaga el que el model
  no ha de veure: les opcions el nom de les quals coincideix amb `HIDDEN_OPTION` (`password`, `key`, `secret`, `token`, `insecure`, `yes`,
  `confirm`, `elevated`) i els passos que el sistema executa per si mateix (un text d'ajuda que comenci per `(at boot)`,
  `(emergency` o `(desktop start)`, o suprimit). L'ordre pròpia del mantenidor (`release`, a `UNLISTED` de `cli.py`) no és a cap línia d'ús, llista d'opcions ni ajuda, per a ningú: només s'hi arriba escrivint-la. El completat de l'intèrpret d'ordres sí que l'ofereix.

El xat fa servir aquestes tres a `osyr-chat` (les crides `osyr_cli`, vegeu [[assistant]]); el nom de l'eina a la traça es
construeix amb `command_words`, que només conserva noms de subordres, mai un argument.

## Ajuda per a les persones i per al model: help.md {#doc}

Un sol fitxer conté la documentació d'usuari, {{file:board/osyr/rootfs-overlay/usr/share/osyr/help.md}}. És Markdown: cada
secció `##` és un tema. Tres programes el llegeixen:

- {{file:board/osyr/rootfs-overlay/usr/bin/osyr-help}} (Súper+F1 a [[glossary#sway|sway]]) el mostra en un terminal, en color, mitjançant
  `less`; amb `--plain` l'imprimeix en pla.
- La pàgina d'ajuda del web es fa a partir d'ell amb `scripts/render-web.py`.
- `osyr doc` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/doc.py}}) hi cerca, per a l'assistent i per a la
  persona.

`osyr doc` sense paraules llista els temes. Amb paraules, `doc` puntua cada secció (`score`): les paraules que són al
títol compten tres vegades, les del cos una, i una línia oculta `<!-- search: ... -->` al final d'una secció
afegeix més paraules (altres maneres de dir-ho, en castellà i en altres llengües) que mai es mostren; la pregunta sencera trobada com a frase en
aquestes paraules en suma dues més. Retorna les dues millors seccions,
tallades a `MAX_CHARS` = 3000 caràcters en total. Quan res coincideix, el codi és `DOC_NOT_FOUND` i la pista diu que
ho digui i que no s'inventi passos.

### Versions: `osyr doc changes` i `osyr version` {#version}

`osyr doc changes [vX.Y.Z]` llegeix {{file:board/osyr/rootfs-overlay/usr/share/osyr/changes.md}}: una secció `##` per
versió. El fitxer és una còpia en text pla del registre de canvis del web, escrita per {{file:scripts/changes-md.py}}, que
conserva les `KEEP` = 6 versions més noves (`tests/doc_cases.py` falla mentre les dues difereixen). La primera secció és la
versió del **codi** instal·lat, perquè el fitxer arriba amb una actualització de codi.

`osyr version` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/version.py}}) imprimeix la versió, el commit i
la data de la compilació, la ranura del sistema (A o B, [[boot-and-slots]]), el commit de l'última actualització de codi i el model d'IA.
La versió que mostra és `newest()` de `changes.md`, amb el `build-info` de la imatge com a recurs. `osyr version --sync`
(amagat de l'ajuda) s'executa com a root a cada arrencada per `osyr-version-sync.service`: escriu aquesta versió a
`/etc/osyr/build-info` i `/etc/os-release`, de manera que tots dos continuïn bé després d'una actualització de codi o d'una tornada enrere
([[updates]]).

## Ajudants petits que comparteix cada ordre {#helpers}

| Fitxer | Què dona |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/yesno.py}} | `yes()`, `no()` i `always()`: una resposta escrita a una pregunta en les set llengües (`y`, `sí`, `oui`, `ja`, `sì`, `sim`...). Una resposta buida és el valor per defecte de la pregunta. Escrit després que «oui» i «ja» es prenguessin per un no. `typed()` fa la pregunta d'una ordre en lloc d'`input()`: només compten les tecles premudes després de la pregunta, i un text enganxat espera l'Intro. Quan continuen arribant tecles, la resposta és `stuck` (buida, o "n" on el valor per defecte és sí) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/term.py#read_password}} | llegeix una contrasenya mostrant un `*` per caràcter; Retrocés i Ctrl+U funcionen. El que s'ha escrit o enganxat abans de la petició es descarta, i, si les tecles no paren, s'espera que ho facin (v0.76.0), de manera que un sol enganxat no pot respondre una contrasenya i la seva repetició |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}} | dona al procés el seu propi nom a `ps`, `pgrep` i `top`, de manera que `pkill python3` mai acabi l'assistent ni els serveis d'OSYR |

`procname.own` escriu el nom curt del kernel (`/proc/self/comm`, 15 bytes) i després la línia d'ordres a la memòria pròpia del
procés (`/proc/self/mem`), sense cap paquet addicional. Si no pot, deixa el nom com era: mai no pot
impedir que un programa arrenqui.

## Compleció amb Tab {#completion}

En un terminal, Tab completa les ordres d'`osyr`. Les paraules vénen de l'analitzador de l'ordre mateixa:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/completion.py}} recorre `build_parser()` i dona, a cada nivell,
les seves subordres i opcions, i noms de fitxer només on un argument en pren un (pel seu nom: `file`, `path`,
`folder`...). Les opcions que porten un secret o se salten una pregunta, i els passos que s'executen a l'arrencada, es deixen fora, com a
l'ajuda de l'assistent (`cli.HIDDEN_OPTION`). Les paraules són **estàtiques**: no es llegeix res de la caixa forta, dels fitxers ni del
sistema quan es prem Tab, de manera que és instantani i no pot revelar cap secret.

{{file:scripts/gen-osyr-completion.py}} escriu el resultat com un script de bash autocontingut,
{{file:board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash}} (la imatge té la compleció incorporada de bash però no
el paquet bash-completion), i `--check` falla quan el fitxer lliurat no és el que dona l'analitzador ara. El
`.bashrc` de la persona l'carrega ([[install-and-first-start]]). `tests/completion_cases.py` executa compleccions reals a bash.

## El que això dona i el que no {#limits}

- El contracte és el mateix per a totes les ordres, però cada ordre omple `data` com li cal; la pàgina [[commands]] de la guia
  llista les ordres, no els camps.
- L'ajuda per al model (`help_for`) és una comoditat, no una mesura de seguretat: el que el model pot executar ho decideixen les
  guardes ([[guards]]).
- `osyr doc` troba seccions per paraules compartides, no pel significat, de manera que un tema necessita les paraules que fa servir la gent (per això
  són les línies `search:` ocultes).
