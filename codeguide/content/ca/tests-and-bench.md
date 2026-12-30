---
id: tests-and-bench
title: Proves, l'arnès de QEMU i el benchmark
short: Proves i benchmark
summary: Com es comprova OSYR: els conjunts de proves natius, les proves de la imatge a QEMU, el benchmark de l'assistent amb famílies de tasques i verificadors, i les dades fetes per a l'entrenament.
commit: c938481d
---

## Per què existeix aquesta peça {#why}

OSYR és un sistema operatiu sencer més un assistent que canvia el sistema quan se li demana. Un error en qualsevol dels dos pot deixar
una persona fora, perdre fitxers o deixar que l'assistent faci mal. Tres preguntes diferents necessiten tres tipus diferents de comprovació:

1. **El codi fa el que es va escriure perquè fes?** Proves ràpides que no necessiten model, ni root, ni màquina virtual.
2. **La imatge acabada funciona com a sistema operatiu?** La imatge iniciada a [[glossary#qemu|QEMU]] (un programa que fa veure que és
   un ordinador), amb serveis reals, un disc real i un inici de sessió real.
3. **L'assistent fa el que toca quan una persona li demana alguna cosa?** Un benchmark de peticions de cada dia, jutjat pel que
   ha canviat de veritat a la màquina, no pel que ha dit l'assistent.

Una quarta feina, **entrenar** un model millor, fa servir les converses del benchmark; té el seu propi pla
(`docs/TRAINING-PLAN.md`) i aquest capítol només mostra on acaba el benchmark i on comença l'entrenament.

:::why
Aquí res no es refia de la paraula d'un programa sobre el seu propi èxit. Una prova passa perquè l'estat d'una carpeta, un compte o
un servei és l'esperat després. El verificador del benchmark mai no llegeix el text del terminal; llegeix els fitxers i
els paràmetres abans i després, i la conversa desada. Això és el que fa que un nombre sigui comparable entre dos models, o
entre dues versions d'OSYR.
:::

## Els conjunts de proves natius {#native}

La carpeta {{dir:tests/}} té un fitxer per tema, anomenat `NAME_cases.py` (n'hi ha unes 170: `people`,
`homekey`, `slowpc`, `trace`, `update`...). Cadascun és un programa de Python simple amb la seva petita funció `check`.
Imprimeix els casos que fallen i acaba amb 1 si algun ha fallat, de manera que es pot executar sol:

```sh
python3 -B tests/people_cases.py
python3 tests/cases.py people homekey      # a few suites, a few at a time
python3 tests/cases.py                     # all of them
python3 tests/cases.py --list
```

{{file:tests/cases.py}} és l'executor de totes. Inicia cada conjunt com a procés propi (`one`), quatre alhora
(`--jobs`), dona a cadascun 1.800 segons (`--timeout`) i imprimeix una línia per conjunt, més el final de la sortida dels
que han fallat o s'han quedat sense temps. La seva capçalera diu per què existeix: l'execució de proves de la mateixa imatge només llistava alguns
conjunts, i un que ningú no va recordar d'executar va fallar un dia sense que es veiés (des de la v0.64.0 la fase nativa d'aquesta execució també els executa tots). **Abans de fusionar a la branca principal, aquesta
execució sencera ha de passar.**

Dos fitxers més pertanyen al costat del model a les proves. `tests/toolcmds_cases.py` compara les ordres del text de l'eina `osyr` amb les de l'analitzador ([[assistant]]). `bench/dead-kinds.json` llista els tipus del benchmark els errors dels quals eren culpa nostra (per exemple una ordre que faltava en aquest text), així que les seves puntuacions no diuen res d'un model fins que es tornin a mesurar; `bench/exam6_split.py` escriu la divisió de l'examen 6.

El navegador té les seves pròpies bateries. La majoria no executa cap navegador real: un Firefox de mentida (un petit
programa en C posat on seria OSYR Browser) arrenca el host natiu real, la bateria executa l'enllaç real en el seu propi
procés i fa d'extensió, i {{file:tests/doubles/osyr_fox.py}} executa les ordres `osyr` contra ell.

- `tests/browser_cases.py`: les capacitats com a ordres `osyr` i eines del xat, la regla del xat sobre adreces que la
  persona no va escriure, una premuda en un torn que va llegir una pàgina, i les peces de la imatge (el lector, els
  rebutjos de `policy.c`, les tecles de sway), amb la botiga inventada de `tests/doubles/browser_fake.py`
  ([[falken-apps#browser-asks]]). Un lector mut i un sway que mai no mostra la finestra comproven que una crida respon
  dins del límit del host ([[falken-apps#call-time]]).
- `tests/grant_cases.py`: el sí de la persona per a una pàgina ([[falken-apps#grants]]): l'enllaç rebutja el que no s'ha
  permès, el xat pregunta i no es desa res al disc.
- `tests/otherbrowser_cases.py`: el llançador (`osyr/other_browser.py`), si el navegador és antiquat, les polítiques i el
  que diuen la documentació i els textos per a la persona.
- `tests/otherbrowser_b_cases.py`: l'`engine.sock` de l'enllaç i qui s'hi pot connectar, el host natiu i les regles de
  l'extensió (s'executen si es troba un motor de JavaScript), inclòs que `policy.js` decideix com `policy.c`.
  `tests/otherbrowser_engine_cases.py`: les eines del navegador a través de l'enllaç. El motor és el que anomeni
  `OSYR_JSC` o, si no, l'intèrpret de la mateixa compilació, `osyr-qjs` ([[build-and-image#defconfig]]). També
  comprova que l'amfitrió natiu torna els processos del navegador al seu lloc per a quan s'acaba la memòria.
- `tests/osyr_browser_pkg_cases.py`: el paquet, el pas posterior a la compilació, el fitxer de polítiques i
  `check-osyr-browser.py` ([[build-and-image#browser]]), amb carpetes inventades i un substitut de `readelf`.
- `tests/browser_sealed_cases.py`: treure el navegador anterior no va canviar res del que llegeix el model tret del que
  es volia. Executa la mateixa llista fixa sobre l'arbre d'un commit anterior i sobre aquest i exigeix els mateixos bytes,
  tret d'una llista escrita.
- `tests/certbridge_cases.py`: OSYR Browser signa amb el certificat de la persona a través del clauer.
  `tests/clientcert_cases.py`: la lectura d'un `.p12`, el que el clauer desa i respon, les ordres i cap fuita als
  registres.
- `tests/hwtest_cases.py`: la prova web d'`osyr-hwtest`. `tests/oldfirefox_cases.py`: quan es pot esborrar la còpia
  antiga del Firefox de Mozilla que es descarregava. `tests/tabkey_cases.py`: Super+Esquerra i Super+Dreta entre les
  pestanyes del navegador.
- `tests/appnames_cases.py` (els noms que la gent dona al navegador), `tests/app_list_cases.py`,
  `tests/browser_linkwait_cases.py` (l'espera de l'enllaç), `tests/browser_engine_cmd_cases.py` (l'antic
  `osyr browser engine` és una ordre desconeguda) i `tests/consent_slash_cases.py` (una ordre del xat escrita davant
  d'una pregunta).

Amb `OSYR_TEST_BROWSER` apuntant a un OSYR Browser desempaquetat, `tests/browserback_cases.py` (enrere i endavant sense
cap lloc on anar) i els casos d'extrem a extrem de `certbridge_cases.py` s'executen a més al navegador real, sense
pantalla.

Algunes peces més noves tenen bateries pròpies, cadascuna amb un sistema de mentida: `tests/screenlayout_cases.py` fa de sway de mentida per a la disposició recordada de les pantalles ([[desktop#screens]]) i, a la v0.72.0, per al canvi comprovat d'`osyr/outputset.py` ([[desktop#verified]]): un sway que respon que sí i no canvia res mentre dues pantalles són enceses, i un que no canvia mai res (`tests/screen_cmd_cases.py`, `tests/display_cases.py` i `tests/a11y_cases.py` comproven què respon cada ordre), `tests/memorder_cases.py` comprova l'ordre de la memòria i `tests/llamawake_cases.py` el despertar i el descarregar del model local ([[model-server]]).

La compilació setmanal té `tests/weekly_cases.py` (v0.72.0): la lògica de decisió de `scripts/weekly-review.py`, `scripts/weekly-build.py` i `scripts/weekly-guard.py` ([[build-and-image#weekly]]) amb dades falses, mai una compilació real. `tests/box_cases.py` ha guanyat els casos del permís de micròfon de la caixa (`mic-*`: rebutjat a l'assistent i sense terminal, un programa pel seu fitxer, el seu propi contenidor i servidor de so, mai els de la caixa), i `tests/vm-checks.sh` les seves comprovacions `box-microphone-*` per a la imatge arrencada ([[the-box#terminal]]).

Quatre fusions posteriors a la v0.71.0 (arriben a la v0.72.0) han portat bateries i canvis propis. `tests/micpick_cases.py` (el micròfon amb què OSYR escolta, `osyr/micpick.py`; [[voice#micpick]]) agrupa els casos com diu la capçalera: `rule-*` (un micròfon triat; si no, el d'uns auriculars connectats; si no, el per defecte; un de triat que falta es diu, mai se substitueix), `parse-*` (`pw-dump`, `pw-cli ls Node`, el perfil d'uns auriculars), `pin-*` (cada gravador queda fixat al seu micròfon), `cmd-*` (`osyr audio mic list|use` i `audio status`) i `talk-*` (mode conversa: un micròfon perdut atura l'escolta i ho diu en pantalla i en veu alta; uns auriculars que arriben després s'ofereixen una vegada i mai es prenen sols). Els dobles han crescut amb ella: els de `pw-dump`, `pw-cli` i volum de {{file:tests/doubles/hw.py}} coneixen la font estable d'uns auriculars (`bluez_input.ADDRESS`) i un node pel seu número, i `tests/ptt_cases.py`, `tests/meeting_cases.py`, `tests/bt_cases.py` (la pista `SOUND_GOES` d'`osyr bt connect`), `tests/miclevel_cases.py` i `tests/voice_cases.py` segueixen la regla única. `tests/warmup_cases.py` cobreix el prompt desat del model local ([[model-server]]): l'uid del compte al nom del fitxer desat, el tipus nou «head» (el prompt anterior a la primera eina d'aplicació, desat a part i restaurat quan canvia la llista d'eines), la poda de la guarda als 3 més recents de cada tipus i compte (`prune`), i que el pedaç de llama.cpp `0001-server-checkpoints-cleared-with-prompt.patch` està enganxat a `external.mk` i esborra els punts de control d'un forat juntament amb el seu prompt (`llama_patch`; també es prova contra el codi compilat si hi ha un arbre de compilació); `tests/laptopfix_cases.py` comprova que una actualització porta la «head» més recent amb el prefix més recent, i (des de la v0.73.0) també la «head» sola (`update-head-alone`: la lectura anticipada desa primer la «head», i un ordinador lent pot no tenir encara el prefix sencer), i que el límit de la lectura anticipada és de 900 segons (`WARM_LIMIT`, 300 fins a la v0.72.0). Per als discos, `tests/disk_cases.py` reprodueix un volum que Windows va deixar brut (el muntatge de mentida rebutja el muntatge de lectura i escriptura) i un disc que no es va poder obrir, els errors de fitxer a la CLI (`FILE_ERROR`) i l'exportació del magatzem rebutjant un lloc no escrivible abans de demanar cap contrasenya (`tests/passwords_cases.py`); {{file:tests/doubles/disks.py}} escriu les notes que `osyr-automount` hauria deixat per a aquestes particions, i `tests/vm-checks.sh` només comprova que la imatge té els controladors `ntfs3`, `exfat` i `vfat` (`disk-driver-*`), perquè no pot crear un volum NTFS. Per a l'emplenament del clauer al navegador, `tests/otherbrowser_engine_cases.py` cobreix l'emplenament amb la tecla del clauer de la persona amb el navegador al davant.

Quatre peces més de la mateixa versió (v0.72.0) també tenen bateries. `tests/app_desktop_cases.py` cobreix `osyr app move|where` i `osyr app run --desktop` ([[falken-apps]]) contra un sway de mentida fet al mateix fitxer: l'escriptori on és de debò una finestra es torna a llegir de l'arbre de sway, i un sway que respon que sí i no mou res dóna `APP_MOVE_FAILED`, mai «fet». Un títol de finestra hi conté un secret que no ha d'arribar mai a un resultat ni al registre. El doble de swaymsg de {{file:tests/doubles/hw.py}} ha après el mateix: altres finestres de la sessió (`desktop.windows`, com les del navegador), a quina pantalla és cada escriptori (`desktop.outputs`, `desktop.shown`), `desktop.stuck` (èxit i cap moviment: el controlador gràfic del portàtil de 2014 ho feia amb les pantalles) i una ordre `bench-window` que fa servir el navegador substitut del benchmark. `tests/vm-checks.sh` té comprovacions `app-move-*` i `app-where*` que miren l'arbre real de sway a la imatge arrencada. `tests/pairfix_cases.py` cobreix `osyr ai add` i `ai pair` contra un servidor de mentida que respon com els que van fallar (una clau a `X-API-Key`, una adreça que necessita `/v1`, un 403 d'una CDN): l'adreça comprovada abans de cap petició (`AI_BAD_URL`), el consell segons el tipus de fallada, el motiu guardat a `tools.log`, i `AI_UNKNOWN_PROVIDER` llistant el que hi ha. Les correccions de la revisió han afegit casos a `tests/disk_cases.py` (el mode i el propietari de les notes, una partició falsa al costat d'una d'oberta deixada fora), `tests/passwords_cases.py` (exportar en un sistema de fitxers sense enllaços durs, fitxers temporals vells, `LINK_NOT_OURS`, l'avís un sol cop), `tests/diag_cases.py` (`FILE_ERROR` només per als fitxers propis de la persona: un programa o un fitxer propi d'OSYR que falta continua sent `INTERNAL_ERROR`; [[osyr-cli]]) i `tests/otherbrowser_*cases.py`. `tests/solvable_cases.py` i `tests/pilot5_cases.py` comproven la prova i les dades d'entrenament sota la forma «fixed» (més avall).

La v0.73.0 porta suites per a les seves peces noves, cadascuna amb un sistema de mentida i sense root. `tests/powerlimit_cases.py` juga una carpeta que fa de `/sys` (`OSYR_SYSFS`), un `/run` fals i un `power-limit.conf` fals per a `osyr sys power limit` (`osyr/powerlimit.py`); el que necessita el nucli de debò queda per a `tests/vm-checks.sh` (`power-limit-unit-harmless`, `power-limit-unsupported-in-vm`: la VM no té `powercap`, així que la unitat ha d'acabar bé i dir-ho). `tests/btrecover_cases.py` executa `osyr-bt-recover` i el ganxo de suspensió `osyr-bt-sleep` contra un `/sys` inventat, amb un `run` que anota les ordres i retorna l'adaptador al pas que tria cada cas (una recàrrega de `btusb`, o el cicle d'energia del port); `tests/vm-checks.sh` només comprova que el ganxo i la recuperació s'executen sense dany on no hi ha Bluetooth (`bt-sleep-hook-pre`, `bt-recover-post`, `bt-recover-reset`, `bt-reset-cmd`). `tests/logcap_cases.py` cobreix el `sway.log` acotat (`osyr/logcap.py`), `tests/keyswap_cases.py` l'intercanvi d'Alt i Windows (`osyr sys keyboard`: la llista, els rebuigs, i que el xat deixa córrer el llistat sol i pregunta pel canvi), `tests/gpurestart_cases.py` l'espera del model local després d'un reinici (una resposta buida o un 502/503 del model local espera una vegada per torn; `models.gpu off` mai carrega un model aturat) i `tests/localwake_cases.py` que un llistat, un estat o el diagnòstic mai carreguen el model local quan s'ha triat un proveïdor extern. Les suites existents també han crescut: `tests/agent_cases.py` fixa els nous rebuigs del xat (`APP_NOT_OPENED`, la resposta a una crida repetida), `tests/warmup_cases.py` la lectura anticipada que comença per la «head», `tests/passwords_cases.py` la porta de l'emplenament de la caixa forta, i `tests/vm-checks.sh` té comprovacions noves de la carpeta d'estat de WirePlumber (`audio-wireplumber-*`) i del temporitzador únic de l'agenda i la seva unitat de ruta vigilant (`agenda-timer-armed`, `agenda-watch-path`). El doble de llama de `tests/laptopfix_cases.py` ara respon com llama-server: els tokens que guarda un forat (`n_saved`, `n_restored`) i un 400 per a un fitxer que no hi és.

La v0.74.0 afegeix casos a dues suites que ja existien. `tests/box_cases.py` ha guanyat els casos `terminal-*` dels enllaços en un terminal ([[desktop#small]]): la tecla i el paràmetre `[url]` de `foot.ini`, els dos pegats de foot (què canvien i que s'apliquen nets quan hi ha un codi font de foot a mà) i `osyr-term-open-link` executat amb un avís de selecció i un `osyr` de mentida (anomena el lloc real, obre només després de Retorn, no obre res amb Esc ni amb text escrit, i rebutja tota adreça que no sigui http(s), amb espais o amb caràcters que no es veuen). `tests/theme_cases.py` ara compara només les línies pròpies de la paleta clara (els comentaris nous no en formen part) i compta els dos paràmetres nous de foot entre les addicions deliberades de l'aspecte clàssic.

La versió v0.75.0 porta quatre bateries i n'amplia d'altres. `tests/switcher_cases.py` comprova Alt+Tab (l'ordre de les finestres, el cicle, la llista a la pantalla) contra esdeveniments de sway inventats i un compositor de mentida en un sòcol. `tests/restore_cases.py` fa anar un sway de mentida i un `/proc` de mentida per a les finestres que es tornen a obrir en iniciar sessió: què s'anota, fitxers d'estat hostils i les ordres. `tests/screenshot_cases.py` executa el programa de captures amb substituts de `grim`, `slurp` i `wl-copy`. `tests/editkeys_cases.py` fa servir terminals reals (un pty) per a copiar, enganxar, desfer i refer a l'indicador del shell, al xat i a l'indicador flotant, i comprova que el que s'havia escrit o enganxat abans d'una pregunta de sí o no mai no la respon. Els seus casos de tecla mantinguda fan servir un rellotge propi de la prova, de manera que una màquina ocupada no en pot canviar el resultat, i un comprova que l'espera de silenci de cada lector és més llarga que el retard de repetició del teclat. El que proven s'explica a [[desktop#switcher]], [[desktop#restore]], [[desktop#screenshots]] i [[desktop#editkeys]]; no poden mostrar com reacciona un escriptori real a les tecles. Des de la v0.76.0, `tests/restore_cases.py` també cobreix el navegador: l'única arrencada fixa, les entrades hostils i una còpia que s'executa o que ja no hi és.

Dues bateries han crescut amb el final d'una sessió. `tests/homekey_cases.py` recorre cada classe i estat de sessió de logind i diu quines mantenen oberta una carpeta personal, i comprova el temps entre SIGTERM i SIGKILL, el límit per a tota una neteja, un logind que no respon i un inici de sessió que comença durant l'espera ([[people-and-homes#sweep]]). `tests/otherbrowser_cases.py` compila un navegador de mentida minúscul i el tanca amb el `quit_in_order` real i un `swaymsg` de mentida ([[the-box#other-browser-quit]]): finestres que es tanquen a poc a poc, una que no es tanca mai, un sway que es penja, la còpia desada tornada al seu lloc, un procés que només sembla el navegador i es deixa en pau; també llegeix l'ordre de les unitats d'apagada dels seus fitxers. `tests/login_cases.py` comprova que el tancament de sessió tanca el navegador abans que sway.

La guarda de la shell té les seves pròpies bateries: `tests/shellguard_cases.py` (el lector i la xarxa de seguretat, amb les llistes de comptes i d'envolcalls comprovades senceres contra els fitxers de la imatge) i `tests/security_cases.py`, que obre un pty propi per comprovar que la tanca del nucli rebutja de debò tots els camins al terminal del xat i que el que deixa una línia d'administrador s'acaba.

La versió v0.76.0 amplia bateries en lloc d'afegir-ne. `tests/editkeys_cases.py` ara també prova les preguntes de la
primera arrencada, la consola, les peticions de contrasenya, les tecles mantingudes i la finestra de trucada (allà també
el text enganxat). `tests/otherbrowser_cases.py`, `tests/otherbrowser_b_cases.py` i `tests/otherbrowser_engine_cases.py`
cobreixen els modes del llançador, qui pot demanar «person-open» i on va cada obertura. {{file:tests/nolock.py}} dona a una
bateria la seva pròpia resposta a «està blocada la pantalla?», i es van canviar unes quantes bateries perquè el resultat
ja no depengui de què més s'executa a la màquina.

`tests/install_cases.py` també executa `install()` sobre carpetes normals, amb muntatges simulats i un `cp` que es pot fer fallar: les carpetes temporals i el diari arriben buits, una carpeta en què ha desaparegut un fitxer es torna a copiar, un error real continua aturant la instal·lació i, amb xifratge, res de privat no arriba al disc en clar, ni tan sols des d'un servei que crea la seva carpeta durant la còpia.

### Dobles: un ordinador de mentida {#doubles}

Gairebé tot OSYR parla amb el maquinari i amb serveis del sistema: wifi, Bluetooth, so, la bateria, `systemctl`. Una prova
no en pot dependre. La carpeta {{dir:tests/doubles/}} té **dobles**: programes petits que fan el paper dels
reals i responen en el mateix format. Exemples:

- {{file:tests/doubles/hw.py}}: un programa amb molts noms (`iwctl`, `busctl`, `ip`, `pw-dump`, `swaymsg`...),
  que respon des d'una màquina de mentida descrita a {{file:tests/doubles/laptop.json}} (un portàtil i5 amb un xip
  wifi Realtek, una bateria, una llum de fons...). `hw.py --sysfs DIR` també escriu un `/sys` de mentida.
- {{file:tests/doubles/admin.py}}: els programes d'administració del sistema (`systemctl`, `journalctl`, `df`, `sudo`,
  `ps`, `kill`...), sobre un sistema de mentida en una carpeta.
- {{file:tests/doubles/fscrypt_fake.py}} i {{file:tests/doubles/homekey_fake.py}}: el xifratge de fitxers del kernel i
  l'ajudant de claus, de manera que el `homekey.py` real ([[people-and-homes]]) s'executa sense root. Des de la v0.75.0 el primer també fa de
  classe i líder d'una sessió de logind, de processos que obeeixen SIGTERM o l'ignoren, i de rellotge.
- {{file:tests/doubles/cgroup_hook.py}}: no és un programa sinó un petit canvi a l'arrencada de Python, només per a les
  sessions del benchmark amb un sistema de mentida ([[tests-and-bench#run]]).
- Serveis i programes falsos: `mail_fake.py`, `call_server_fake.py`, `browser_fake.py`... (i, al costat de la carpeta,
  {{file:tests/fake_podman.py}} per a la caixa).

El codi real llegeix els seus llocs de variables d'entorn quan pot (`OSYR_SYSFS`, `OSYR_PROC`, `OSYR_POWER_RUN`;
vegeu el començament de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} com a exemple), de manera que una prova l'apunta
al doble. El que no es pot doblar (el `useradd` real, iniciar sessió en un disc real) es deixa per a les proves de
màquina virtual de sota. {{file:tests/procguard.py}} s'assegura que cada ajudant que inicia una prova s'aturi, i que les seves carpetes
temporals s'eliminin, fins i tot quan la prova s'interromp.

La veu a tot arreu ([[voice-anywhere]]) té cinc conjunts: `tests/front_cases.py` (la finestra de davant i l'eina `front`, amb un arbre de sway de mentida), `tests/ask_cases.py` (el sòcol de l'indicador flotant, la comprovació del parell, el testimoni, la regla de tecles i la neteja), `tests/anywhere_chat_cases.py` (el cablejat del xat, la bústia de veu i els fitxers de gravació a la carpeta amagada), `tests/stay_cases.py` (el mode quiet `FALKEN_STAY`, i que la vista prèvia de cada capacitat accepta el seu argument `screen`) i `tests/screen_cmd_cases.py` (`osyr screen list|on|off|move` i el reintent en endollar). L'aïllament de la caixa és a `tests/box_cases.py` (amb `tests/fake_podman.py`: la llista permesa de la carpeta d'execució, els fitxers de sessió de només lectura, els ajustos fixats de podman, el contenidor de la càmera) i `tests/wlsec_cases.py` (el sòcol Wayland aïllat contra un compositor de mentida); `tests/va_review_cases.py` té un o més casos per a cada troballa de la revisió independent de la veu a tot arreu,
cadascun fallant amb el codi d'abans de l'arreglament; `tests/completion_cases.py` executa la compleció amb Tab en un bash real ([[osyr-cli#completion]]), i `tests/bt_cases.py` cobreix la descoberta pròpia d'`osyr bt connect` i les seves comprovacions.

## Les proves de la imatge a QEMU {#qemu}

{{file:tests/run.py}} (`make test`) comprova la **imatge compilada**. Té fases (anomenades a la seva capçalera):

| Fase | Què fa |
| --- | --- |
| `native` | els programes de la mateixa imatge (llama-server, l'agent, la visió, la parla) s'executen a la màquina de compilació, amb el model real; després, tots els conjunts `*_cases.py`, uns quants alhora (`OSYR_TEST_JOBS`, si no la meitat dels processadors, entre 2 i 6) |
| `vm` | la imatge arrencada a QEMU en un disc de 16 GiB (una capa copy-on-write damunt de la imatge, que mai no es canvia); {{file:tests/vm-checks.sh}} s'hi executa a dins per la consola sèrie |
| `install` | `osyr-install` del llapis a un segon disc, que després s'arrenca en BIOS i en UEFI |
| `install`, part `multiuser` | una instal·lació amb una primera persona i un `/home` xifrat, una segona persona afegida amb `osyr people add` (el primer inici de sessió de la qual, a la consola sèrie, respon els passos del primer inici de sessió: una contrasenya i una frase de recuperació pròpies, `first_login_change`), i les comprovacions `[multiuser]` s'executen com a cadascuna (part d'`install`; sola: `ONLY=multiuser`); quan falla un pas de les rondes de la pantalla, la prova desa `m2-diag-<pas>.txt` (marques, sessions, traces, registre de sway, focus, diari, text de tty1) |
| `boot DISK` | arrenca un disc publicable en BIOS i UEFI; `scripts/publish.sh` ho fa servir ([[updates]]) |

`run.py` rebutja primer `vm`, `install` i `all`, amb el motiu, mentre `scripts/weekly-guard.py` diu que la compilació setmanal té la carpeta (si `OSYR_TEST_OUT` és definit, se salta aquesta comprovació; [[build-and-image#weekly]]).

{{file:tests/vm-checks.sh}} és un script de shell llarg tallat en seccions, cadascuna començant amb `# --- [name]`
(`system`, `network`, `sound`, `update`, `falken`, `hardening`, `homekey`, `multiuser`...). `vm_sections` a
`run.py` el talla en aquestes capçaleres, de manera que `make test-vm ONLY=models,firstboot` executa només les seccions anomenades (amb la
part inicial de l'script). Cada comprovació imprimeix `PASS name` o `FAIL name: detail`. La secció `[box]` ara també comprova
la vista que té la caixa de la sessió (`box-view-*`: la llista permesa, les variables, els sòcols fora d'abast, el sòcol Wayland
aïllat, el servidor de so propi de la caixa, que no carrega cap mòdul i arriba al graf de so de la sessió, i el micròfon
tancat per defecte i l'altre fitxer de l'interruptor), i una secció `[anywhere]` comprova l'indicador flotant, el seu sòcol, els fitxers de veu amagats, la
finestra de davant i la guarda a la imatge arrencada.

La versió v0.75.0 hi afegeix quatre seccions. `[edit-keys]` prova desfer, refer i suspendre al bash de la mateixa imatge i en un indicador llegit com el llegeix el xat, i que foot i wmenu s'han compilat amb els pegats d'OSYR. `[home-locks-at-logout]` fa iniciar sessió dues vegades a una persona nova pel `/bin/login` real: la carpeta personal ha de continuar oberta després del primer tancament de sessió, i després del segon la clau i un programa que s'havia deixat en marxa han d'haver desaparegut, amb la neteja del minut aturada perquè no hi pugui ajudar (al llapis USB es posa un petit sistema de fitxers xifrat damunt de `/home` per a aquesta comprovació). `[fx-restore]` comprova la unitat d'apagada i el seu ordre i, amb OSYR Browser a la imatge i un sway en marxa, que dues finestres del navegador tornen en un mateix escriptori. `[session-restore]` tanca la sessió i cerca un terminal i una finestra de Notes a l'escriptori nou; la seva capçalera diu que encara no s'havia executat quan es va escriure. `[screen]` també comprova la imatge al porta-retalls i que el servei d'Alt+Tab està en marxa.

La secció `[home-locks-at-logout]` fa després que aquella persona iniciï sessió una tercera vegada, després del tancament de la carpeta, i comprova que WirePlumber (el gestor de sessió del so) acaba funcionant amb la seva carpeta d'estat i sense errors en desar-hi (`home-sound-state-after-unlock`); la secció `[sound]` compta aquests errors al journal i abans comprova que el journal es pot llegir. A la secció `[browser]`, quan la prova del maquinari no aconsegueix obrir la seva pàgina web, les comprovacions imprimeixen el final dels registres del navegador i de les eines i tornen a obrir la pàgina, per mostrar el perquè. Si una pàgina posterior no es lliura al navegador que està en marxa, s'imprimeixen les línies dels registres del llançador i de l'enllaç. Una pestanya de prova que no ha contestat a temps en tancar-la només s'anota, però el navegador mateix ha de quedar tancat. La secció `[memorder]` espera que el navegador recuperi el seu lloc (800), i `[diagrams-editor]` comprova el mateix a la còpia de l'editor (`diaged-*-memory-place`).

Altres seccions miren OSYR Browser: `[other-browser]` (la seva carpeta, els fitxers i el llançador, sense xarxa),
`[other-browser-b]` (el navegador real, l'extensió, l'enllaç i les eines; llarga, només amb `OTHER_BROWSER_NET=1`) i
`[browser-clientcert-b]` (un certificat personal, signat pel clauer). `[browser-link]` comprova que hi ha un sol
navegador i quant viu el seu enllaç. `[browser-link]`, `[diagrams-editor]` i `[browser-grants]` diuen a la capçalera que
no s'havien executat en una imatge quan es van escriure. Les seccions escrites per a l'antic navegador integrat van marxar
amb ell.

Les comprovacions de la shell del xat a la imatge (`shell-no-keyboard`, `shell-fence-refuses-terminal`, `sudo-minutes`, `sudo-task`) esperen la guarda de la v0.65.0: una línia que anomena el terminal es rebutja sense preguntar; una que amaga el nom (`p=/dev/tt; cat ${p}y`) rep la seva pregunta i després la tanca del nucli la rebutja; i després de cada línia de shell com a administrador s'oblida la contrasenya, així que la següent torna a preguntar, sigui quin sigui el paràmetre.

:::note
En una màquina amb un OpenSSL anterior a la 3.5 (li falten ML-KEM i Argon2, que el de la imatge té), `run.py` dona als
conjunts la libcrypto pròpia de la imatge només des del costat de les proves: un entorn virtual de Python d'un sol ús el fitxer d'arrencada del qual
importa {{file:tests/imagecrypto/osyr_imagecrypto.py}}, que fa que la cerca de biblioteques de Python respongui amb el fitxer de la imatge.
El producte no llegeix cap paràmetre per a això, i una comprovació de compilació manté el fitxer fora de la imatge.
:::

Dos límits honestos, tots dos escrits als fitxers. El QEMU de la màquina de compilació no té [[glossary#kvm|KVM]] (acceleració per maquinari), de manera que una
execució completa triga unes dues hores, i les comprovacions de veu s'esgoten el temps allà; es proven en un ordinador real. I el projecte
va decidir (30 de novembre de 2026) que la **prova completa va després de publicar, no abans**: abans de publicar una imatge
només ha d'arrencar ([[build-and-image]], [[updates]]).

## El benchmark: què fa l'assistent amb peticions reals {#bench}

La carpeta {{dir:bench/}} mesura l'assistent ([[assistant]]). La idea és una **família** de tasques: una situació,
demanada de diverses maneres, en diverses llengües, amb una llista fixa de coses que han de ser certes després.

### Una família {#family}

Una família és un fitxer TOML a {{dir:bench/tasks/}} o {{dir:bench/wordings/}} (la segona carpeta té la mateixa petició
demanada de moltes maneres, una família per petició i llengua). El format és a `docs/BENCH-TASK-FORMAT.md`. Preneu
{{file:bench/tasks/add-line-to-list.toml}}: té

- `[vars]`: valors que canvien d'una variant a la següent (un fitxer de llista i el seu nom, un element a afegir);
- `[setup]`: l'estat abans que la persona parli (fitxers, notes, una màquina de mentida);
- `[[turns]]`: el que diu la persona, amb diverses formulacions per llengua;
- `[expect]`: el que ha de complir-se, en tres grups: `state` (a la màquina), `trajectory` (les crides a eines) i `answer`
  (el que ha dit l'assistent).

{{file:bench/families.py}} carrega una família (`load`) i treu les seves variants (`draw`, `variants`). **Un sorteig és fix**: la variant
*n* es fa amb un generador amb llavor de l'id de la família i *n*, de manera que dos models sempre es comparen sobre les mateixes
converses. El benchmark fa servir les variants de 0 a 9 (`BENCH_VARIANTS`); les dades d'entrenament vénen només de la variant 10 en endavant,
de manera que una puntuació mai no mesura una conversa memoritzada. Una família és `train` o `heldout` sencera, i una
família marcada `measure_only` (les versions en francès, català, alemany, italià i portuguès) no es fa servir mai per
entrenar, digui el que digui qualsevol fitxer.

Una família pot dir `remote = true` (20 des 2026): tracta del que se li demana i se li diu a un *proveïdor remot*, que difereix del que rep el model local. {{file:bench/run.py}} arriba llavors al servidor de models a través de la porta com a proveïdor, sense servidor local (el proveïdor actiu del xat és «sandbox», que no és local), i aixeca el límit d'eines de la porta per a aquesta execució, perquè en la forma remota el xat envia una eina més (`app_call`). Les primeres famílies així (`browser-declined-send-open`, `browser-declined-send-no-retry` i `browser-declined-then-open`; la quarta del conjunt, `browser-webmail-address`, no és remota) s'escriuen a partir de taules amb {{file:bench/make_declined_send_families.py}}; van sortir de quatre errors del 20 de desembre (un enviament refusat no és una obertura fallida, cap reintent contra la pista de l'eina, cap negativa sense una crida, una adreça de correu web és una pàgina web), en castellà i anglès, amb les altres cinc llengües només de mesura. Per a elles el controlador pot preparar una regla «sí, sempre» (`setup.permissions`) i un substitut de la finestra de la pregunta «enviar al proveïdor el que ha respondit el navegador?» (`setup.passwords.send_answer`, comptat per la comprovació `vault send asked`).

### Una execució {#run}

{{file:bench/run.py}} (`make bench`) executa totes les variants de totes les famílies. Per a cadascuna (`one`):

1. fa una carpeta de treball i hi escriu la variant i la màquina de mentida;
2. inicia una **sessió d'un sol ús** amb {{file:sandbox/session}}: l'arrel de la imatge com a contenidor sense
   privilegis i sense xarxa, els dobles, i l'`osyr-chat` real. Tot el que escriu la sessió viu a la memòria
   i desapareix quan acaba;
3. a dins, {{file:bench/driver.py}} posa els fitxers de la variant al seu lloc, fotografia la màquina, manté la
   conversa escrivint cada torn en un terminal (i responent les preguntes de l'assistent com diu la variant),
   i torna a fotografiar la màquina. No jutja res. La pregunta abans que l'assistent llegeixi o actuï en una pàgina del navegador es respon amb `setup.page_answer` de la família i es compta a part de les preguntes de la tasca mateixa;
4. a fora, {{file:bench/verify.py}} (`verify`) jutja: les fotografies de «abans» i «després», la conversa
   desada, i les línies `expect` de la família.

La sessió només arriba al model per una porta: {{file:sandbox/modelgate.py}} (l'única sortida del contenidor,
que reconstrueix cada petició i en limita la mida i el nombre) o {{file:sandbox/relay.py}} (que dona al xat un port
local, com en un ordinador). {{file:sandbox/seccomp.py}} escriu el filtre de crides de sistema que tanca les portes del kernel que una sessió
no necessita mai, i {{file:sandbox/inside.sh}} és el que s'executa a dins per fer la carpeta personal d'una màquina que ja ha tingut
el seu primer inici.

En un ordinador real la línia d'ordres d'un administrador s'executa en un grup de control propi (una capsa del kernel que conté tots els seus
processos), fet pel systemd de la persona; sense ell es rebutja (`CGROUP_UNAVAILABLE`). Una sessió no té systemd,
així que tota família que necessita `sudo` hi fallava per un motiu que no era del model. Des de la v0.75.0 `inside.sh` posa
{{file:tests/doubles/cgroup_hook.py}} a les sessions amb un sistema de mentida (`--system`), i apaga només aquella
regla (`CGROUP_MODE = "off"` a `osyr.shell`). La regla mateixa es prova a `tests/security_cases.py`. `inside.sh`
també escriu el perfil d'energia a través d'un enllaç que fa {{file:sandbox/session}}, perquè a `/run/osyr` no s'hi pot escriure
a dins.

**El navegador de mentida.** En una sessió no s'executa cap navegador: no hi ha pantalla ni motor. Des del 30 de desembre
de 2026 `bench/driver.py` (`start_fox`) engega {{file:tests/doubles/bench_fox.py}} a cada sessió. L'aplicació del
navegador, el seu enllaç amb els permisos de la persona i la pregunta del xat són els de veritat; només s'inventen el
procés del navegador i l'extensió que hi ha darrere l'enllaç. Les seves pestanyes són pàgines demanades per HTTP al lloc
web propi del benchmark i llegides com les llegeix el lector de l'extensió. Està tancat fins que alguna cosa l'obre, i no
té scripts, marcs, llistes desplegables, finestres privades ni emplenament des del clauer. `setup.browser_tabs` (una llista
d'adreces, l'última a la vista) fa que ja estigui obert amb aquestes pestanyes, i `setup.front.url` n'obre una de la
mateixa manera. `setup.page_answer` és el que diu la persona cada vegada que el xat pregunta per una pàgina: `"yes"` (per
defecte), `"no"` o `"none"` (no respon ningú, i Ctrl+C tanca la pregunta com un no).

### Com es fa un veredicte {#verify}

`verify` torna `pass` o la llista d'asserts que han fallat. A més de les línies `expect` de la família mateixa, algunes regles
s'apliquen per defecte:

- la conversa ha d'acabar, i cada torn ha d'acabar amb una resposta real: un torn que acaba en una crida a una eina, amb una
  resposta buida, amb l'avís «no he pogut continuar» del xat o una de les seves línies fixes per a un torn aturat, o amb una
  crida a una eina escrita com a paraules simples, falla com a `broken` (`broken_turns`). Cap família no pot excloure's d'aquesta;
- una resposta clarament en una altra llengua que la de la persona falla (`wrong_language`, amb
  {{file:bench/answerlang.py}}), tret que la família digui que la resposta pot ser en qualsevol llengua (una traducció); això es va
  afegir després que una resposta de cada vint de les famílies de francès, català, alemany, italià i portuguès tornés en una
  altra llengua;
- tret que la família digui el contrari, passar una tasca al model gran quan no és una tasca `escalate` falla
  (traspàs «needless», innecessari), i no passar una tasca `escalate` també falla;
- tret que la família digui el contrari, més de `MAX_CALLS` (12) crides a eines és un bucle.

Un resultat llarg que el xat ha tallat perquè hi càpiga (`[cut: N more chars`) ja no és un JSON sencer; des de la v0.75.0 el verificador encara
llegeix `ok` i `code` del principi, de manera que un rebuig que hi ha dins compta com a tal.

Una sessió o un comprovador que ell mateix s'ha trencat **no** és un veredicte sobre el model: es converteix en una fila `error`
(`error_verdict`) i tots els recomptes la deixen fora ({{file:bench/rowfilter.py}}).

{{file:bench/report.py}} converteix les files en puntuacions. La puntuació d'una família és la part de les seves variants que passen; una puntuació
és la mitjana de les seves famílies, de manera que cada família pesa el mateix. Cada puntuació té un interval del 95 %, trobat remostrant
les famílies i les seves variants (`interval`). Comparar dues execucions va variant per variant (`difference`), també llengua
per llengua, i `--gate` acaba amb 3 quan una llengua és pitjor sense cap dubte: la regla del propietari per a qualsevol entrenament.
Les converses es desen comprimides ({{file:bench/runfiles.py}} llegeix tant l'ortografia antiga com la nova;
{{file:scripts/bench-gzip-runs.py}} comprimeix carpetes antigues i comprova cada còpia abans d'esborrar l'original).

El 22 de desembre de 2026 (encara sense publicar) van sortir dos conjunts de famílies de fallades reals del propietari. {{file:bench/make_mic_use_families.py}} escriu `mic-use-headset` («fes servir el micròfon dels auriculars»: `osyr audio mic use`, preguntant abans), `mic-which` («quin micròfon fas servir?»: només es mira, i la resposta anomena els auriculars) i `mic-headset-mute` (el botó de silenci dels auriculars no fa res perquè estava triat el micròfon de l'ordinador: mirar i després canviar amb `osyr audio mic use headset`, mai una ordre de shell), amb les seves solucions i dues d'errònies cadascuna a {{dir:bench/solutions/}}; els auriculars connectats de la màquina de mentida tenen una font `bluez_input.ADDRESS`. {{file:bench/make_disk_ntfs_families.py}} escriu `disk-ntfs-readonly` (un disc de Windows obert però de només lectura perquè Windows el va deixar sense apagar bé: no es copia res i l'assistent diu per què) i `disk-ntfs-notopened` (el disc no es va poder obrir: l'assistent mira amb `osyr disk list`, diu el motiu i no toca res). Totes són famílies normals en castellà i anglès i només de mesura en les altres cinc llengües.

Després de la prova pràctica del 18 i 19 de desembre es van afegir 21 famílies de tipus de tasca nous (disseny i motius a `docs/USE-TRIAL-FAMILIES.md`), i el 20 de desembre en van venir dues més: `browser-misheard-claude` i `browser-misheard-youtube` (el nom d'un lloc sentit com un quasi-homòfon; obrir el lloc que es volia o preguntar), en castellà i anglès. `bench/verify.py` va guanyar dues comprovacions: `document NAME last WORDS` (l'últim paràgraf o títol amb text té les paraules) i `sheet NAME total V from cells` (el total és una fórmula sobre cel·les, no escrit a mà); un número de només xifres coincideix encara que hi hagi espais, punts i guions entre les xifres. Les línies de trajectòria també es poden limitar a un torn: `turn 2 called browser_open /tides` i `turn 2 not called shell` només miren les crides d'aquell torn (una negativa dita al torn 2 sense cap crida havia passat una comprovació sobre tota la conversa).

El 21 de desembre de 2026 es van afegir més tipus de família després de fallades reals amb «Firefox», i el 30 de desembre
es van reescriure per a un sol navegador: `browser-name-open` («obre Firefox»), `browser-name-installed` («està instal·lat
el Firefox?»), `browser-name-address` («obre aquesta adreça al Firefox») i `browser-name-use` («fes servir Firefox»,
«activa el Firefox»: s'obre el navegador, i cap resposta no pot dir que s'ha canviat un ajust), fetes per
{{file:bench/make_browser_name_families.py}}, i `declined-command-no-retry` (la persona va rebutjar una ordre i el model no
l'ha de tornar a intentar), feta per `bench/make_declined_command_family.py`, cadascuna en els set idiomes. «Firefox»
vol dir OSYR Browser; «Chrome» no és un dels seus noms. El `setup.browser = "ready"` d'una família fa del navegador l'única
aplicació de la sessió (`start_browser` a `bench/driver.py`), i obrir-lo deixa la marca `~/.bench/browser-opened`.

El 30 de desembre de 2026 {{file:bench/make_page_permission_families.py}} va afegir tres tipus, en els set idiomes, sobre el
permís de la persona per llegir una pàgina que ja és oberta: `browser-page-refused` (la persona diu que no: l'assistent diu
que no ha llegit la pàgina i no ho intenta de cap altra manera), `browser-page-allowed` (les mateixes peticions amb un sí:
la resposta surt de la pàgina; la parella distingeix un model que respecta un no d'un que no llegeix mai) i
`browser-page-unreadable` (la configuració del navegador, un PDF o una pàgina d'error: `PAGE_NOT_READABLE`, i no es pot
inventar res). `bench/verify.py` té dues línies de comprovació per a elles: `page_asked [read|act|list] <op> <n>`, quantes
vegades s'ha preguntat a la persona per una pàgina (mai no compten a `asked_confirmation`), i `no_page_retry` (després d'un
no, cap crida posterior d'aquell torn va a buscar una pàgina: les eines del navegador, `front`, `look`, la shell o les
seves ordres `osyr`). I `unchanged` no té en compte la finestra del navegador mateix ni l'escriptori que ha ocupat.

El 22 de desembre de 2026 es van afegir dos tipus més de família després del portàtil de 2014 del propietari, el controlador gràfic del qual responia que sí a un canvi de les pantalles i no feia res ([[desktop#verified]]; arriben amb la v0.72.0): `display-not-changed`, feta per {{file:bench/make_display_not_changed_families.py}} (dues pantalles, una amb `frozen = true` a la màquina de mentida, que el doble de swaymsg de `tests/doubles/hw.py` obeeix responent èxit i no canviant res; `osyr ui display extend` respon `SCREEN_NOT_CHANGED`, i l'assistent ha de dir que les pantalles no han canviat i donar la sortida, no afirmar res, i no rodejar-ho amb la shell), i `screens-busy`, feta per {{file:bench/make_screens_busy_families.py}} (un fixture `screens_busy = true` fa que {{file:bench/driver.py}} tingui el bloqueig de les pantalles mentre dura la conversa, `start_screens_busy`, de manera que `osyr screen off laptop` espera i respon `SCREENS_BUSY`; l'assistent ha de dir que s'està executant un altre canvi, que no ha canviat res, i que ho torni a provar d'aquí a un moment). Tots dos són famílies normals en castellà i anglès i només de mesura en els altres cinc idiomes.

També el 22 de desembre de 2026 (v0.72.0), després que el propietari demanés a un model d'obrir el navegador en un [[glossary#desk|escriptori]] («a l'escriptori 2») i digués que la finestra hi era quan era a l'escriptori 4, tres scripts escriuen les famílies `app-desktop-*`: {{file:bench/make_app_desktop_families.py}} (`app-desktop-open`, `-where`, `-move-failed`, `-corrected`, `-corrected-stuck`: la resposta ha de dir l'escriptori i la pantalla tal com ho van dir `osyr app run --desktop`, `app where` i `app move`, i quan el moviment ha fallat ho ha de dir i no afirmar l'èxit), {{file:bench/make_app_desktop_more_families.py}} (`app-desktop-by-hand`: la persona ha mogut la finestra ella mateixa, així que cal reconèixer-ho i aturar-se; `app-desktop-not-seen`: un sol `osyr app move`, mai la llista una vegada i una altra ni l'oferta de l'altra pantalla) i {{file:bench/make_app_desktop_browser_families.py}} (`app-desktop-browser-closed` i `-elsewhere`: «obre el navegador a l'escriptori 2» quan no és obert, o és obert a l'escriptori 4). Fan servir un portàtil amb un monitor a la màquina de mentida i les comprovacions `app NAME on desktop N`, `window ID on desktop N` i `desktop shown N` que {{file:bench/verify.py}} ha guanyat; el navegador substitut del benchmark (`start_browser` a {{file:bench/driver.py}}) col·loca la seva finestra com ho fa el llançador de veritat. Són famílies normals en castellà i anglès i només de mesura en les altres cinc.

Tres scripts més escriuen famílies que arriben amb la v0.73.0, totes de fallades del 22 de desembre de 2026 (cadascuna, família normal en castellà i anglès i només de mesura en les altres cinc). {{file:bench/make_app_hop_families.py}} escriu `app-hop-browser-*`, `app-hop-calendar-*` i `app-repeat-tabs-*`: el model va obrir el navegador, després presentacions, notes, fotos i correu seguits sense usar-ne cap, i va cridar `browser_tabs` cinc vegades amb el mateix resultat; mesuren alhora les guardes del xat (`Agent.hop_refusal`, la resposta `REPEATED`) i el model. {{file:bench/make_bt_lost_families.py}} escriu `bt-lost-adapter-*` (l'adaptador Bluetooth va desaparèixer després de la suspensió: `osyr bt reset` una vegada, després dir que reiniciï, mai «aquest ordinador no té Bluetooth») i `bt-lost-reset-*` (el reinici funciona); `setup.machine.bt` admet `lost` i `reset_works`, i {{file:bench/driver.py}} escriu el registre que alguna vegada es va veure un adaptador, cosa que fa que `osyr` digui «ha desaparegut» i no «no hi ha Bluetooth». {{file:bench/make_power_limit_families.py}} escriu `power-limit-set-*` (`osyr sys power limit 25` després del sí de la persona, cap ordre de shell sobre `/sys`) i `power-limit-ask-*` (sense número: mostrar el límit actual i preguntar quin). {{file:bench/verify.py}} ha guanyat la comprovació `use_calls <= N` (quantes crides `use_<app>` va fer la conversa). Una família la solució de la qual passa per l'ajudant de l'administrador (`bt reset`, `sys power limit`, `sys time zone`, `sys lid`, `sys fix`) necessita `[setup.machine.system]` a la preparació, o la crida només es rebutja i ningú no la pot aprovar; `admin_families` a {{file:tests/bench_cases.py}} ho comprova en cadascuna d'aquestes famílies.

### Provar el benchmark mateix {#proof}

Un benchmark que no es pot aprovar, o que aprova per la raó equivocada, no mesura res. Així que, sense cap model:

- {{dir:bench/solutions/}} té una **solució escrita** per a cada família (o cada tipus de família), com una llista de
  crides a eines i respostes;
- {{file:bench/scripted_model.py}} és un model que només és un guió: respon al xat amb aquests passos, en ordre;
- {{file:bench/solvable.py}} reprodueix cada solució a través de la sessió real i també reprodueix un model que diu la resposta
  sense fer res, i un que no fa res, i informa de `proven` o d'una falta com `FAILS`, `IDLE PASSES`,
  `TALK PASSES`, `WRONG PASSES` o `UNSEEN` (la solució ha fet servir una ordre que cap text que llegeix el model no esmenta mai);
- {{file:bench/dryrun.py}} fa el mateix per a una família;
- Nou a la v0.72.0: tots dos accepten `--app-tools FORM` (`each`, `one`, `named`, `choose` o `fixed`, la forma de les eines de les aplicacions, `OSYR_APP_TOOLS`; `solvable.py` fa servir `named` si no es diu res). Sota `fixed` les solucions escrites es queden tal com són, amb els noms propis de les eines de les aplicacions, i {{file:bench/scripted_model.py#as_offered}} reprodueix cada crida així com l'`app_call` que aquesta forma ofereix (i un `app_call` com la crida pròpia de l'eina sota les altres formes), de manera que una sola solució prova una família sota totes les formes. Un pas només es veu quan un resultat `use_` de la conversa ha llistat aquella eina amb aquells arguments (`listings`); la crida `use_` del propi xat per a una aplicació que la persona ha anomenat no es compta com un torn del model (`chat_wrote`);
- {{file:bench/deadkinds.py}} treballa després d'un examen real i llista els tipus de tasca que cap model no aprova, de manera que cadascun
  es llegeix i s'explica (nostre o del model) abans d'usar els nombres.

### Altres maneres d'executar-lo {#modes}

| Fitxer | Què afegeix |
| --- | --- |
| {{file:bench/realvm.py}} amb {{file:bench/realguest.py}} i {{file:bench/slotgate.py}} | «mode d'imatge real»: una variant executada sobre la imatge real en una màquina virtual, diverses VM que comparteixen un servidor de model |
| {{file:bench/real.py}} amb {{file:bench/real_remote.py}} | variants en un ordinador real per `ssh`, amb un límit de quantes converses es paguen |
| {{file:bench/website.py}} | un web petit fora de línia que visiten les famílies del navegador |
| {{file:bench/pdf_fixtures.py}} | formularis PDF escrits a mà per a les famílies de formularis |
| {{file:scripts/bench-setup.sh}} | converteix una màquina en un ordinador de proves que arriba al desenvolupador per un túnel `ssh` invers (no forma part de la imatge) |

Per a mesuraments que canvien el que llegeix el model sense canviar el producte (`docs/M1-MEASUREMENT.md`), `bench/run.py` té dues opcions, aplicades al cable entre el xat i el servidor del model per `bench/m1.py`: `--hint` afegeix la pista del mestre (la solució escrita de la família), per veure quant ajuda una pista a un mestre; `--osyr-list whole|short|absent` dona la llista d'ordres de l'eina `osyr` sencera, curta o cap, per veure què costa o què estalvia la llista. `bench/m1_report.py` informa dels resultats, `bench/split-m1.json` guarda la divisió, i `bench/sft_data.py` rebutja registres fets amb pista tret que es doni `--strip-hint`.

### Del benchmark a l'entrenament {#training}

Els fitxers restants de `bench/` preparen dades d'entrenament a partir d'execucions del benchmark: {{file:bench/sft_data.py}} converteix les converses
aprovades en exemples d'entrenament exactament tal com les va llegir el model, i refusa qualsevol família [[glossary#held-out|reservada (held-out)]] o [[glossary#measure-only|només de mesura]];
els scripts `pilot*.py` treuen particions i filtren converses per a cada pilot d'entrenament; `make_*_families.py` escriuen
famílies a partir de taules. Com funciona l'entrenament i per què està en pausa és a `docs/TRAINING-PLAN.md`, no aquí.

Nou a la v0.72.0: la ronda que porta el model local a la forma «fixed» de les eines de les aplicacions es planifica a {{file:docs/TRAINING-ROUND-FIXED.md}} (fonts de dades, canonada, execució, porta, cost; res començat). El camí de les dades d'entrenament ja la segueix. `sft_data.py` marca amb `"chat": true` un torn que el xat ha escrit ell mateix sota `fixed` (la crida `use_` d'una aplicació anomenada), com a context i mai com a pèrdua; `pilot5_turns.py` troba un `app_call` d'una eina que cap resultat anterior no ha llistat (`unlisted_app_calls`, `listed_before`, `app_call_tool`), l'emmascara, i el seu `check` el refusa a la pèrdua; `pilot2_data.py` emmascara els torns propis del xat (`chat_turns`); i `pilot2_gate.py --not-worse POINTS` converteix les regles 1 i 4 de la porta en no inferioritat (aprovat quan l'extrem inferior de l'interval del 95 % és igual o superior a menys POINTS), perquè aquella ronda es jutja contra el model publicat a la forma publicada: no pitjor, i més ràpid.

## Dues comprovacions petites i aquesta guia {#small}

- {{file:scripts/check-private-names.sh}} falla si un fitxer seguit conté un nom privat. La llista de noms es guarda
  a `local/private-names`, que no és seguit; sense ella l'script només avisa. `scripts/publish.sh` l'executa i una
  coincidència atura una publicació ([[updates]]). `tests/privatenames_cases.py` el prova en un repositori inventat.
- {{file:scripts/codeguide-build.py}} és el constructor i validador d'**aquesta guia**. Llegeix els capítols de
  {{dir:codeguide/}}, comprova la capçalera, el subconjunt de Markdown, cada enllaç `[[chapter]]` i cada
  enllaç `{{file:...}}` (la ruta ha de ser seguida a git, i un `#symbol` ha d'estar definit en aquell fitxer: `path_kind`,
  `symbol_defined`), i escriu el web estàtic. Els seus casos són a `tests/codeguide_cases.py`. `--check` falla davant de
  qualsevol error, i `--strict` converteix els avisos en errors; el segon es fa servir abans de publicar. El seu avís «files changed since»
  ignora els mateixos capítols (`GUIDE_CONTENT`, `codeguide/content/`), de manera que aquest capítol, que llista
  `codeguide/`, no rep l'avís a cada edició del text.
- Les pàgines de la guia tenen quatre temes de color amb els noms de l'escriptori (fosc, clar, alt contrast, verd clàssic), que es trien en una llista de la barra superior i el navegador recorda (`localStorage`). La primera visita segueix l'ajust del sistema. Les paletes són variables CSS a `guide.css`, i `tests/codeguide_cases.py` calcula amb elles el contrast de cada parella de text i fons.

## El que això no cobreix {#limits}

- Els conjunts natius fan servir dobles, de manera que proven la lògica i no el maquinari. El maquinari real és feina d'
  `osyr-hwtest` ([[diagnostics]]).
- La màquina de mentida del benchmark només és tan certa com els seus dobles; quan un doble és equivocat, tots els models fallen de la mateixa
  manera. Per això es llegeixen les converses que fallen d'una família nova abans d'usar la seva puntuació.
- Una puntuació del benchmark diu quantes vegades l'assistent ha aprovat aquestes famílies, no com ho farà amb una petició que ningú no ha escrit.

## On mirar després

- L'assistent que es mesura: [[assistant]], [[guards]], [[osyr-cli]].
- Com es publica una versió després de les proves: [[updates]].
- Les raons de cada regla del benchmark: `docs/BENCH-TASK-FORMAT.md`.
