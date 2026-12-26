---
id: everyday-tools
title: Eines de cada dia: fitxers, còpies de seguretat, dispositius i rutines
short: Eines de cada dia
summary: La resta de l'ordre osyr: fitxers i cerca de documents, còpies de seguretat, la caixa de contrasenyes, arxius i formularis PDF, xarxa i Bluetooth, discos, impressió, escaneig, la càmera, reunions, rutines, horaris, recordatoris, el resum i la traducció.
commit: 1a440695
---

## Per què existeix aquesta peça {#why}

L'ordre `osyr` ([[osyr-cli]]) té un **espai** per a cada cosa que fa una persona. La majoria d'espais tenen un capítol
propi; aquest cobreix la resta, agrupada per famílies. Comparteixen unes quantes regles, i conèixer-les fa que cada família
es llegeixi ràpid:

- **Llegir és gratis, canviar pregunta.** Una ordre que només llegeix respon a l'acte. Una ordre que gasta alguna cosa
  (paper i tinta, una gravació, una baixada) o canvia alguna cosa important respon `CONFIRM_REQUIRED` amb un testimoni d'un sol ús
  que representa exactament el que passarà; el xat repeteix l'ordre amb `--confirm TOKEN` només després del sí de
  la persona. [[guards]] i [[assistant]] expliquen l'altra cara d'això.
- **L'assistent no veu mai un secret.** Les contrasenyes, les claus de còpia de seguretat i les [[glossary#recovery-phrase|frases de recuperació]] les escriu la persona al seu
  propi terminal. Les ordres que executa l'assistent no tenen terminal, de manera que aquestes ordres responen `USER_ONLY`.
- **Les traces són recomptes, mai continguts.** Cada ordre escriu una línia a `tools.log` amb les seves paraules i el codi de resultat,
  i de vegades recomptes (pàgines, fitxers, caràcters). Mai un nom de fitxer, una paraula cercada ni un passatge ([[diagnostics]]).
- **Primer en local.** La cerca, la traducció, les notes d'una reunió i l'escaneig s'executen tots a l'ordinador. Quan alguna cosa
  s'ha de baixar (un model de traducció), primer hi ha un sí.

Les seccions següents segueixen l'ordre de la taula.

| Família | Ordres | Fitxer principal |
| --- | --- | --- |
| Fitxers i cerca de documents | `osyr files ...` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}} |
| Còpies de seguretat | `osyr backup` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} |
| Caixa de contrasenyes | `osyr passwords` | {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}} |
| Arxius i formularis PDF | `osyr files archive`, `osyr pdf` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} |
| Xarxa i Bluetooth | `osyr net`, `osyr bt` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} |
| Discos | `osyr disk` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} |
| Impressió, escaneig, càmera | `osyr print`, `osyr scan`, `osyr camera` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}} |
| Reunions | `osyr meeting` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} |
| Feina programada | `osyr routine`, `osyr schedule`, `osyr remind`, `osyr brief` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}} i altres |
| Traducció | `osyr translate` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} |

## Fitxers i cerca de documents {#files}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}} és l'eina simple de fitxers: `osyr files find WORDS [--in FOLDER] [--content]`, `list`, `read [--from N]`
i `undo`. És **només de lectura**. Treballa a la carpeta personal, als discos muntats, a `/tmp` i a `/usr/share/osyr`
(`ALLOWED`), i mai no llegeix els llocs amagats que enumera `zones.py` (claus, contrasenyes, l'estat propi d'OSYR), ni tan sols
si se li demana. També rebutja un fitxer que comença com una clau privada, sigui on sigui. Una lectura torna uns `CHUNK` (3.000) caràcters cada vegada perquè un model petit ho pugui manejar, i llegeix els PDF
amb `pdftotext`. Amb un proveïdor de model remot, el xat pregunta abans d'enviar el contingut d'un fitxer fora. `files undo`
torna la versió anterior de l'últim fitxer que l'assistent ha canviat (el codi que fa aquests canvis, `edits.py`,
és a [[guards]]).

`osyr files search WORDS` troba documents per **el que diuen**, no només pel nom: «el PDF de l'assegurança de l'estiu».
Això és {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}}, totalment local. Un sol fitxer té l'índex, `~/.local/share/osyr/docsearch.db` (mode 0600,
dins de la carpeta pròpia d'OSYR, que l'assistent mai no llegeix i que la caixa no mostra mai, [[the-box]]). Combina dues
cerques:

- **paraules**: SQLite FTS5 (un índex de text complet), amb els accents plegats, de manera que `factura electrica` troba `Factura eléctrica`;
- **significat**: un petit model d'[[glossary#embedding|embedding]] multilingüe (`granite-embedding-107m-multilingual`, `DIM` = 384 nombres per
  passatge), servit pel `llama-server` propi de la imatge. Un **embedding** és una llista de nombres que situa un text pel
  seu significat, de manera que els textos semblants queden a prop.

Les dues llistes de resultats es fusionen per posició (**fusió de posicions recíproques**, `RRF_K`), amb un empenta per a un fitxer la data del qual encaixa
amb un mes, una estació o un any de la pregunta, o el tipus del qual (PDF, full de càlcul) anomena la pregunta. Un passatge ha d'arribar a
`SEMANTIC_MIN` (0,55) per comptar com a «sobre» la pregunta.

Què s'indexa: Documents, Downloads, Desktop i Notes, més les carpetes afegides amb `osyr files index add` i estrictament
dins de la carpeta personal. Mai una carpeta amagada, un enllaç, ni un fitxer el nom del qual diu que conté claus o contrasenyes
(`SECRET_NAME`). El text surt de PDF, ODF, fitxers d'Office i text simple, cadascun llegit en un **procés fill amb límits estrictes**
de processador, rellotge i memòria (`extract_isolated`, `EXTRACT_CPU`, `EXTRACT_WALL`, `EXTRACT_MEM`), perquè
un fitxer és una entrada no fiable. Les imatges s'ometen: la imatge no té cap programa d'OCR.

Indexar és una feina de fons. {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.timer}} inicia
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.service}} cinc minuts després que comenci la sessió i després 15 minuts després que
acabi cada execució. El servei executa `osyr files index run --background` amb la prioritat de processador i de disc més baixa (`Nice=19`,
planificació inactiva, `MemoryMax=400M`). L'execució és educada: s'atura amb bateria, sota càrrega, mentre el model de l'assistent
escriu, dins de `CHAT_QUIET` (120 s) de l'última línia del xat, durant una trucada o una gravació, i després de `RUN_BUDGET` (20
minuts). L'execució següent continua on s'havia aturat, i els fitxers que no han canviat (per mida i hora) no es tornen a llegir. Altres
subordres: `index status|pause|resume|rebuild|forget|folders|add|remove`.

## Còpies de seguretat {#backup}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} fa còpies **xifrades i incrementals** de tota la carpeta personal en un USB o un disc extern (o una
carpeta). Ordres: `now`, `list`, `files`, `status`, `verify`, `restore`, `forget`, `schedule`, `key show|enter`.

- Tot es segella amb AES-256-GCM amb claus derivades d'un secret de 256 bits, que és la **frase de recuperació**.
  La capçalera diu que és només simètric. La frase la mostra i l'escriu la persona en un terminal (`key show`,
  `key enter`); escriure-la en una instal·lació nova deixa que aquell ordinador llegeixi el disc antic. Sense terminal, totes dues responen `USER_ONLY`.
- Els fitxers es tallen en trossos (`PIECE`, 4 MB) i els trossos s'escriuen en paquets (`PACK`, uns 32 MB). Una instantània
  es nomena per data i hora i una etiqueta hexadecimal curta (`SNAP_RE`). La primera còpia fa la clau.
- `NEVER` enumera el que es deixa fora: `.cache`, la paperera, l'emmagatzematge de la caixa (`.local/share/containers`), les
  claus i l'estat propis de la còpia, les dades de sincronització, l'índex de cerca i el registre de les finestres de l'última sessió (`osyr ui restore`, [[desktop]]). Els fitxers de models (`MODEL_EXT`) també s'ometen.
- `now`, `verify` i `restore` s'executen **en segon pla** i acaben amb un avís, tret que hi hagi `--wait`.
- `restore` pregunta primer i **no esborra res**: torna fitxers a la carpeta personal (o a una altra carpeta amb `--to`). Un
  fitxer que difereix del de la còpia primer es posa a part a `~/.local/share/osyr/backup-aside` (`ASIDE`), no es perd.
- `schedule DISK --at HH:MM` fa que la còpia es repeteixi fent servir `osyr schedule` (més avall), i pregunta primer.

## La caixa de contrasenyes {#passwords}

La caixa ({{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}}) es construeix al voltant d'una promesa: **l'assistent no veu mai una contrasenya**. Les peces:

| Fitxer | Funció |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/cli.py}} | l'ordre `osyr passwords` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/vault.py}} | el fitxer de la caixa: `~/.local/share/osyr/passwords/vault.age`, mode 0600, JSON a dins |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/agefile.py}} | el format del fitxer: **age** v1, un destinatari amb una sola frase de contrasenya (scrypt) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/ossl.py}} | primitives de xifratge de `libcrypto` d'OpenSSL mitjançant `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/daemon.py}} | el procés propi de la caixa mentre està desbloquejada |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/prompt.py}} | la finestra petita on la persona confirma amb una tecla un emplenament automàtic |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/sendask.py}} | després d'un emplenament, la pregunta del xat «enviar el que ha respost el navegador al model remot?», en aquesta mateixa finestra |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/secure.py}} | entrada només de terminal, memòria que no es pot bolcar |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/kdbx.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/importcsv.py}} | importar i exportar (KeePass `.kdbx`, CSV del navegador); una entrada dolenta no atura mai una importació: una entrada sense títol ni adreça s'anomena «no name 1», «no name 2»..., i el resultat compta cada tipus (`import_text` a `cli.py`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/onscreen.py}} | diu a les eines de captura de pantalla si ara pot haver-hi una contrasenya a la pantalla |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/pkcs12.py}} | llegeix el fitxer `.p12` / `.pfx` d'un certificat personal (OpenSSL mitjançant `ctypes`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/certhelper.py}} | l'ajudant de certificats del navegador, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-cert}} |

La caixa és un fitxer **age** corrent: a qualsevol ordinador, `age -d vault.age` amb la contrasenya mestra l'obre, de manera que la
persona mai no queda lligada a OSYR. `osyr passwords unlock` (escrit en un terminal) l'obre i inicia
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault}}, que només té a la memòria la clau del fitxer de 16 bytes i res més; cada petició
torna a llegir el fitxer. Es bloqueja sol després de `LOCK_MINUTES` (10) sense ús, quan es bloqueja la pantalla, o quan se li diu.
La seva memòria està marcada com a no bolcable i bloquejada a la RAM (`harden`). Escolta en un socket d'una carpeta privada de la
sessió i només respon als programes del mateix usuari (`SO_PEERCRED`).

Quines ordres pot executar l'assistent? `list` (llocs i noms d'usuari, mai una contrasenya), `generate`, `fill`, `lock`,
`status` i `delete` (amb pregunta). Tot el que mostra o agafa una contrasenya (`show`, `copy`, `add`, `export`) necessita el
terminal on ha escrit la persona, de manera que es refusa a l'assistent amb `USER_ONLY`. `export` mira el lloc abans de demanar la contrasenya mestra (`writable_place`): una carpeta que no existeix, on no es pot escriure o que és en un disc de només lectura respon `CANNOT_WRITE` amb el motiu i un suggeriment (`cannot_write`); el fitxer s'escriu sencer amb un nom temporal i es posa al seu lloc sense sobreescriure (`write_new_file`; v0.72.0: vegeu
«On s'escriu una exportació» més avall). `copy` posa la contrasenya
al porta-retalls durant `COPY_SECONDS` (30) marcada com a contrasenya, de manera que l'historial del porta-retalls l'omet.

### On s'escriu una exportació {#export-place}

*Nou a la v0.72.0.* Una persona sovint exporta a una memòria USB, i les memòries FAT i exFAT no tenen enllaços durs, que la primera manera de posar el fitxer al seu lloc necessita. `write_new_file` escriu les dades en un nom temporal ocult a la mateixa carpeta (`.NAME.PID.RANDOM.tmp`, mode 0600) i després prova tres maneres, sense sobreescriure mai un fitxer que existeix:

1. un enllaç dur al nom final (`os.link`), i després se suprimeix el nom temporal;
2. allà on no hi ha enllaços durs (`NO_LINKS`: FAT, exFAT), `rename_noreplace`, la crida del sistema `renameat2` amb `RENAME_NOREPLACE`: el canvi de nom falla si el nom ha aparegut mentrestant;
3. allà on el sistema o el sistema de fitxers tampoc ho fa, `copy_exclusive`: el fitxer es crea només si no existeix (`O_CREAT|O_EXCL|O_NOFOLLOW`), s'hi escriu, i es torna a suprimir si l'escriptura falla.

Una exportació que s'interromp a mitges pot deixar el seu fitxer temporal, que pot contenir totes les contrasenyes en text pla; per això `clear_stale_temps` s'executa primer en aquella carpeta: només suprimeix els noms que encaixen amb `TEMP_NAME`, que són fitxers normals d'aquesta persona i el procés dels quals ja no existeix, i no segueix mai un enllaç. Si el fitxer ja és al seu lloc però el seu nom temporal no es pot suprimir, no és un error. Si una exportació falla i el fitxer temporal no es pot suprimir, `cannot_write` afegeix que pot quedar un fitxer ocult a la carpeta. El fitxer es fa llegible només per la persona (0600), però un disc FAT, exFAT o NTFS no guarda propietari per fitxer, així que qui tingui la memòria el pot llegir (l'ajuda ho diu i aconsella l'exportació kdbx o age per a una memòria).

L'**emplenament automàtic** lliga això amb el navegador ([[falken-apps]]). `osyr passwords fill` demana a la caixa que ompli un formulari d'inici de sessió.
La caixa demana el formulari a l'extensió web de la pàgina, i després obre la seva pròpia finestra
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-prompt}}) que mostra el lloc i els noms d'usuari, cadascun amb una lletra aleatòria. Només omple
la persona que prem una lletra; la contrasenya va directament a l'extensió, i només en una pàgina l'origen de la qual és
exactament el de l'entrada i només al marc principal. Després `onscreen.py` fa que les eines de captura de pantalla refusin mentre una pàgina emplenada
pugui mostrar encara la contrasenya. Tot ompliment (el Super+P de la persona, `osyr passwords fill` i l'autoompliment de l'assistent) passa primer per `browser_in_front` a `daemon.py`, que decideix el navegador: el navegador Falken, o l'altre navegador (Firefox) només mentre la persona ha deixat que l'assistent hi treballi, l'enllaç anomena Firefox com el navegador mirat per última vegada, i la finestra de davant és aquest mateix Firefox. Sempre que no es pugui saber, es nega amb `OTHER_BROWSER` i paraules per al cas (ajust apagat, Firefox encara no connectat, una finestra privada o cap pàgina, dubte), de manera que una contrasenya mai no es pot omplir en una pàgina que la persona no està mirant ([[falken-apps#firefox]]). Una finestra de Firefox al davant mai no deixa que un ompliment vagi al navegador Falken. A Firefox la caixa forta només omple el document superior de la pestanya activa, només una entrada de l'origen exacte d'aquesta pestanya, i l'origen es torna a comprovar per l'extensió i per l'script de la pàgina; quan no es pot saber el resultat, es diu a la persona que la pàgina pot haver estat emplenada (`MAYBE_FILLED`), i es distingeix una pàgina que llença un valor que no ha vist escriure (`NOT_KEPT`). Després d'un ompliment a Firefox, `onscreen.py` refusa captures de pantalla només mentre una pestanya de Firefox a la vista és en un lloc emplenat (`filled-fx`). Cada negativa a la tecla de la persona mostra un avís amb el motiu (`fill_notice` a `passwords/cli.py`); el seu propi no no mostra res.

*Nou a la v0.72.0.* Tres coses canvien en l'emplenament per a l'altre navegador.
Primera: quan la finestra pròpia de la caixa forta és al davant (Super+P amb la caixa forta bloquejada: s'hi escriu la contrasenya mestra i l'emplenament continua), `front_for_fill` a `daemon.py` pren la finestra on sway tenia el focus just abans, que troba `focus_order`; les finestres pròpies de la caixa forta són les que tenen l'id d'aplicació `VAULT_APP_ID` (`falken-passwords`). Qualsevol altra finestra al davant es pren tal com és. Segona: quan no hi ha enllaç però hi ha una finestra de Firefox oberta que no és la del davant, la negativa és `OTHER_BROWSER` (no segur), mai «el navegador no és obert», que enviava la persona pel camí equivocat (`firefox_window_open`). Tercera: cada `Refused` porta una paraula curta `at` que diu quina comprovació ha refusat; `note` l'escriu a `passwords.log` al costat del codi, de manera que es distingeixen dues negatives amb el mateix codi (continuen sent només paraules fixes). Pel costat del navegador, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} registra un enllaç que es tanca a l'instant sense dir res com un sol `unlinked` amb el motiu `refused` (l'interruptor de la persona és apagat), i després calla fins que un enllaç conserva l'amfitrió, en lloc d'escriure `linked` i `unlinked` cada dos segons. Una revisió posterior va fer tres regles més (també de la v0.72.0). La finestra que hi ha sota la de la caixa forta es pren només si és a l'espai de treball de la finestra de la caixa forta (`workspace_of`, de manera que una finestra que no es veu no és mai la bona) i només si la finestra de la caixa forta és de debò la seva (`vault_window_ours`): qualsevol programa pot reclamar l'id d'aplicació, així que el seu procés ha de ser el d'aquesta caixa forta o un que ella mateixa ha obert (`PROMPTS`). Quan el programa de l'extrem del navegador de l'enllaç no és el propi d'OSYR (`link_ok` diu que no), la negativa és `LINK_NOT_OURS`, una negativa de seguretat que no és mai «el navegador no és obert» ni «torna a prémer la tecla»: la caixa forta no hi envia res, i `fill_notice` diu a la persona que reiniciï l'ordinador i ho informi si torna a passar (`browser_in_front` la deixa passar sigui quina sigui la finestra del davant).

La caixa forta omple Firefox només mentre l'ús de Firefox per l'assistent (`browser.engine.firefox`) és activat: no hi ha un segon interruptor. Per això es recorda a la persona, a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}}: `remind_at_launch` mostra `VAULT_REMINDER` un cop com a avís d'escriptori la primera vegada que s'obre l'altre navegador mentre existeix una caixa forta i l'interruptor és apagat (un fitxer marcador ho recorda), i `vault_made` el mostra quan es crea o importa una caixa forta amb l'altre navegador instal·lat. `osyr passwords status` afegeix la mateixa línia mentre l'altre navegador és instal·lat i l'interruptor és apagat (`firefox_line`; `firefox_switch_off` a les dades). Nou a la v0.72.0: l'avís surt un sol cop, el que passi primer: `show_vault_reminder` no fa res quan `reminded` diu que ja s'ha mostrat, i escriu el marcador (`~/.local/state/osyr/vault-firefox-reminded`) abans de mostrar res. Si el marcador no es pot escriure (un disc ple o de només lectura), una marca a `$XDG_RUNTIME_DIR` ho limita a un cop per sessió; sense cap de les dues no es mostra, de manera que no surt mai a cada inici. `status` mira primer l'interruptor i només després, de manera barata, si el navegador hi és (`vault_reminder_line`, `looks_installed`), perquè una comprovació completa dels fitxers del navegador és massa lenta per a cada `status`.

**Després d'un emplenament**, una pàgina podria tornar a escriure la contrasenya d'una manera que el navegador no
pot amagar, així que un model remot rep el que respon el navegador només després del sí de la persona
([[when-you-ask#wrong]]). `sendask.py` ho pregunta en el mateix tipus de finestra que la caixa forta, amb
`daemon.ask_person` (`{"action": "send"}`): a l'escriptori que es veu, no al terminal del xat, que el navegador
acaba de tapar. `show_send` de `prompt.py` diu el lloc i el proveïdor; una lletra a l'atzar és «sí, aquesta vegada»,
una altra «sí per a aquest lloc fins que la caixa forta es bloquegi», Esc és no. `wait_alone` accepta una lletra només
quan la finestra té el focus (`sway_focused`, o l'avís de focus del terminal) i han passat `ARM` (2 s) sense cap tecla,
i només premuda sola (`ALONE`, 0,6 s): una frase escrita per al xat no respon res i torna a començar l'espera. Tancada
o sense resposta (`PROMPT_WAIT`, 60 s) és no respondre, i això no diu res al model. `marker_hold` manté `prompt.up`
mentre hi hagi alguna finestra d'aquest tipus. `vault_id` és el procés de la caixa forta oberta (el seu pid i la seva
hora d'inici mentre té el bloqueig de `vault.pid`): el xat hi guarda un «sí per a aquest lloc», així que el sí acaba
quan la caixa forta es bloqueja i aquest procés acaba.
Les finestres de la caixa forta demanen al terminal que marqui el que s'enganxa, i un enganxat marcat mai no compta com la tecla.

**Certificats personals.** Alguns llocs (sobretot administracions públiques) identifiquen una persona amb un certificat
durant el handshake TLS en lloc d'una contrasenya. La caixa també els guarda, en una llista `certificates` al costat de
les contrasenyes, al mateix fitxer xifrat, i el navegador en demana un només a través de la finestra de la caixa:

1. `osyr passwords certificate import FILE` (de la persona mateixa: `USER_ONLY` per a l'assistent, com totes les ordres
   de contrasenyes que no pot executar) llegeix el fitxer amb `pkcs12.py`. La contrasenya del fitxer s'escriu al
   terminal (`secure.read_secret`) i no es guarda mai: el que es guarda és el certificat, les autoritats que l'han
   emès (en ordre) i la clau com a PEM PKCS#8 sense xifrar, dins del fitxer age. Un certificat caducat, una
   contrasenya errònia o un fitxer sense la seva clau es refusa amb paraules clares. Les exportacions antigues de
   Windows (RC2-40) necessiten el proveïdor `legacy` d'OpenSSL, que `pkcs12.py` carrega. `vault.py` guarda un marcador
   buit, `certificates.on`, al costat de la caixa mentre en conté un, perquè el navegador sàpiga si ha de preguntar
   gens mentre la caixa està bloquejada.
2. Quan un lloc demana un certificat, el motor de la pestanya (cog, amb el pedaç d'OSYR; vegeu [[falken-apps]]) inicia
   `osyr-vault-cert` i escriu el servidor, el port i la pàgina a l'entrada estàndard. `certhelper.py` respon `NONE` a
   l'acte quan la caixa no conté cap certificat o el servidor té més de 100 lletres. Després comprova el servidor ell
   mateix amb una connexió TLS pròpia (`probe_server`, millor esforç, 8 segons com a màxim, s'omet darrere d'un
   servidor intermediari): en TLS 1.3 es pregunta al motor abans que hagi comprovat el servidor, de manera que un
   servidor en què el sistema no confia rep `NONE` sense finestra. Obre la finestra que demana la contrasenya mestra
   quan la caixa està bloquejada, i després envia `{"op": "certificate"}` a la caixa.
3. `daemon.py` respon aquesta petició només quan el procés que pregunta és el Python del sistema el pare del qual és
   el motor d'una de les pestanyes del navegador (`cert_helper_tab`: el seu pid i hora d'inici a `tabs.json`, el seu
   programa cog). Aleshores diu `{"asking": true}`, i l'ajudant es fa no bolcable abans que arribi res de secret.
   Pregunta a la persona a la seva finestra (`show_certificate` de `prompt.py`: el lloc que ho demana, després el lloc
   de la pàgina si és un altre, amb un avís, cada nom sencer; una lletra aleatòria per certificat; Esc no envia res;
   els caducats es mostren però no s'ofereixen; un bloqueig de la caixa acaba la pregunta). Després d'una lletra, i
   només llavors, respon el PEM, que l'ajudant escriu al motor amb la ruta del sòcol de la caixa: el motor només
   conserva el sí mentre aquest sòcol sigui el mateix. `passwords.log` només rep paraules fixes.

**Desat per a una altra adreça.** Un emplenament necessita exactament l'origen de la pàgina. Quan no n'hi ha cap
entrada, la negativa `NO_ENTRY_FOR_SITE` ara també diu si hi ha entrades desades per a una adreça propera (*nou a la
v0.73.0*). `near_sites` a `vault.py` busca entrades del mateix domini registrat (`registrable`, una regla aproximada
sense llista de sufixos públics). Només anomena les del mateix host, amb o sense un `www.` al davant (un altre esquema
o un altre port); les entrades d'altres hosts d'aquest domini només es compten, perquè `victim.github.io` i
`evil.github.io` s'assemblen i anomenar-ne una a la pàgina de l'altra empenyeria la persona a escriure-hi una
contrasenya desada. El dimoni posa els noms a la resposta només quan qui crida els demana (`"names": true`), i `fill` a
`cli.py` només els demana per a la persona: la seva tecla (Super+P, l'avís) o un terminal seu, mai quan l'executa el xat
(`OSYR_CHAT_SESSION`). `near_words` mostra llavors els noms (netejats per `clean_site`: només els caràcters d'una
adreça, com a màxim 80) amb l'adreça de la mateixa pàgina i l'advertència «si l'adreça sembla estranya, no escriguis la
contrasenya»; l'assistent només rep quantes n'hi ha, amb el consell de mirar `osyr passwords list` en un terminal. Mai
no aconsella afegir la contrasenya per a la pàgina que té davant: una adreça semblant és justament el que és el
phishing.

`list` i `status`, les dues respostes de la caixa que l'assistent pot llegir, no canvien: només compten i llisten
contrasenyes.

## Arxius i formularis PDF {#archive-pdf}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}} és `osyr files archive list|test|extract|create`, per a zip, tar (gz, xz, zst, bz2), 7z i rar
(un rar no es pot fer). Un arxiu és una entrada no fiable, i la capçalera del fitxer enumera contra què es protegeix:

- Tot es **comprova abans d'escriure un byte**: cap ruta absoluta ni `..`, enllaços que es queden a dins, cap fitxer de dispositiu,
  fifo ni bit [[glossary#setuid|setuid]], com a màxim `MAX_ENTRIES` (50.000) entrades i un límit de mida (`RATIO` 10 vegades l'arxiu,
  almenys `FLOOR`, i deixant sempre `MARGIN` d'espai lliure).
- S'extreu en una **carpeta nova** al costat de l'arxiu, primer en una carpeta de treball amagada, i es mou al seu lloc
  només després d'una segona comprovació. Mai no escriu damunt d'un fitxer existent sense un sí.
- Zip i tar fan servir els lectors del mateix Python; 7z i rar fan servir `bsdtar` (libarchive), que no pot obrir els xifrats.
  La contrasenya l'escriu la persona; mai és un argument ni surt en un resultat. El Python de la imatge té els mòduls `lzma`, `bz2` i `zstd` per als tar comprimits (activats al defconfig; abans de la v0.64.0 no en tenia cap, i tot `.tar.xz`, `.tar.bz2` i `.tar.zst` es donava per malmès).
- El `tarfile` de Python es refia de les mides i els comptes escrits a les capçaleres d'un arxiu. `GuardedInfo`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py#GuardedInfo}}) posa límits als seus lectors de capçaleres: un nom llarg
  o una capçalera pax de més de `HEADER_READ_MAX` (2 MB), més de `HEADER_CHAIN_MAX` (4) capçaleres o `HEADER_BYTES_MAX`
  (4 MB) davant d'un fitxer, una capçalera pax de més de `PAX_RECORDS_MAX` registres o un fitxer dispers en més de
  `SPARSE_MAX` trossos es rebutgen per absurds. També es rebutja un `.tar.zst` empaquetat amb una finestra de més de `ZSTD_WINDOW_MB` (128).
- `list`, `test` i `extract` llegeixen en un **procés fill** (`in_child`): una bifurcació (fork) del mateix programa, amb els
  mateixos permisos, amb la memòria limitada a `AS_LIMIT` (1 GiB) i el temps de CPU a `CPU_LIMIT` (600 s per a `list`,
  3.600 s per als altres); `bsdtar` n'hereta els límits. La resposta torna com a JSON per una canonada. Un fill que es
  queda sense recursos o mor respon `ARCHIVE_UNREADABLE` («massa gran per llegir-lo amb seguretat»), i el pare
  esborra la seva carpeta de treball oculta.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} és `osyr pdf form fields` (les caselles d'un formulari: número, etiqueta, tipus, opcions) i
`osyr pdf form fill FILE --values JSON`. Omple caselles **AcroForm** reals (text, caselles de verificació, botons d'opció, llistes)
amb `qpdf`, que és a la imatge com a part del sistema d'impressió. Un formulari pla o només XFA no es pot omplir, i
l'ordre ho diu. Una signatura no s'omple mai i res no se signa ni s'envia mai. L'original no es toca: el
resultat es fa en una carpeta privada, es torna a llegir i es compara amb el que s'havia demanat, i després es copia a
`<name>-filled.pdf` (el sufix es tradueix, `SUFFIX`), amb els scripts i les accions eliminats. `fill` pregunta primer.

Una sola mirada a un PDF decideix si és un formulari (`pdf_is_form`): un escombrat de bytes dels primers 8 MB i, per a objectes empaquetats o un fitxer més gran, `qpdf` amb límit de temps. Una petició que mira diversos fitxers (`osyr files find` assenyala formularis entre els seus tres primers resultats) comparteix un sol pressupost de 20 segons, així que un `qpdf` lent no pot gastar els 30 segons que té una petició.

## Xarxa i Bluetooth {#net-bt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}} és `osyr net status|firewall|wifi scan|wifi connect|wifi disconnect`. La wifi la gestiona **iwd**: l'estat
es llegeix per D-Bus amb `busctl` (JSON, sense analitzar text). Connectar fa servir `iwctl`, dirigit de manera que la contrasenya mai
surti en una llista de processos. `--password` existeix però la seva ajuda diu que un altre programa la pot veure; les millors maneres són
deixar que ho pregunti, o `--password-stdin`. El tallafoc és [[glossary#nftables|nftables]]; `net firewall` només el **llegeix**, amb una sola
ordre `sudo` sense contrasenya. Els fitxers que ho configuren:

- {{file:board/osyr/rootfs-overlay/etc/iwd/main.conf}}: iwd només s'associa (`EnableNetworkConfiguration=false`); `AddressRandomization=network`
  dona una adreça de maquinari diferent a cada xarxa però sempre la mateixa a la mateixa xarxa; l'espera
  entre cerques de fons creix fins a 30 s com a màxim (`MaximumPeriodicScanInterval`).
- {{file:board/osyr/rootfs-overlay/etc/systemd/network/20-wired.network|els dos fitxers .network}} i `25-wireless.network`: DHCP, amb el cable
  preferit (mètrica de ruta 100 contra 600).
- {{file:board/osyr/rootfs-overlay/etc/systemd/resolved.conf.d/10-osyr.conf}}: LLMNR, DNS multicast i DNSSEC apagats.

### El cercador de wifi {#wififind}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wififind.py}} és un petit servei, `osyr-wififind.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-wififind.service|la seva unitat}}, l'arrenca
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-wififind|un llançador de tres línies}}). Existeix perquè en un ordinador amb targeta Realtek RTL8723BE iwd va tardar 4,5 minuts després d'un arrencada a trobar una xarxa que coneixia, tot i que la ràdio sentia els veïns i un escaneig més la va trobar a l'instant; el diari no deia què veia cada escaneig, de manera que no es podia distingir entre la targeta i el router. Fa dues coses, i només mentre l'ordinador té un dispositiu wifi, iwd coneix una xarxa amb connexió automàtica, el wifi és encès i l'estació d'iwd és en `disconnected`:

- **Una traça.** `Service.tick` mira i escriu una línia JSON al diari amb l'etiqueta `osyr-wififind`: els segons des que va començar la cerca, l'estat de l'estació, quantes xarxes llista iwd, quantes no són conegudes i, de cada xarxa coneguda, si es va veure i amb quin senyal. Les xarxes conegudes són `known#1`, `known#2`... per l'ordre dels seus noms: **no es registra el nom de cap xarxa**. L'API D-Bus d'iwd no dona canal ni freqüència, de manera que, mentre falta una xarxa coneguda, cada línia du també un objecte `radio` que `Radio.probe` pregunta al nucli i a BlueZ (tres lectures d'`iw`, rfkill des de sysfs i l'estat de BlueZ; només comptes i números, mai un nom ni una adreça): les xarxes sentides per freqüència, el senyal més fort i el més feble, el domini reglamentari, el sondeig de canals del controlador, si la llista d'escaneig del propi nucli té la xarxa desada i en quina freqüència, i l'estat del Bluetooth. Això distingeix una ràdio sorda en alguns canals d'un punt d'accés mut i d'un Bluetooth que ocupa l'antena compartida. Un problema amb aquestes preguntes extra s'anota una vegada (`diag_error`), mai a cada mirada. `osyr-diag` ja recull el diari sencer de l'arrencada, de manera que les línies arriben a l'informe.
- **Una escala.** `Ladder.step` decideix, sense entrada ni sortida pròpies, a partir dels temps de `LADDER`:

  | Segons sense la xarxa | Què fa |
  | --- | --- |
  | 30 i 60 | demana un escaneig a iwd (`Client.scan`; «ocupat» no importa) |
  | 90 | apaga i encén la targeta (`Service.reset_card`: `Powered` d'iwd a false, una pausa, a true) i escaneja |
  | després cada 60 | un escaneig; com a màxim un reinici més de la targeta cada 10 minuts |
  | 900 | deixa de demanar; només traça cada 5 minuts. Una cerca nova comença quan iwd es connecta, el wifi s'apaga i s'encén, iwd es reinicia o l'ordinador es desperta de la suspensió |

No fa res quan la persona ha apagat el wifi (`Powered` a false, o un bloqueig rfkill d'aquesta targeta: `rfkill_blocked`),
mentre s'està fent una connexió (`connecting`), sense una xarxa coneguda, o quan iwd ja té la xarxa a la seva llista.
Tampoc no va mai contra una decisió de la persona: després d'un `Disconnect` (estat `disconnecting` vist en una mirada o
a la sortida de gdbus) no fa res en absolut, perquè iwd apaga l'autoconnexió d'aquesta estació i una targeta apagada i
encesa la tornaria a encendre; mentre un `iwctl`, o un `busctl` d'un altre, parla amb iwd (`foreign_wifi_activity`, una
ullada a la llista de processos) ni escaneja ni reinicia, ni durant 5 minuts després. Amb un cable que té ruta per
defecte (`wired_up`), o amb una altra targeta wifi connectada, continua escanejant però no reinicia mai la targeta. Cada
targeta wifi té la seva pròpia escala.

Abans de qualsevol crida pregunta al bus si iwd té propietari (`NameHasOwner`), així que mai no arrenca iwd; després
pregunta a iwd amb `busctl` (`Client.snapshots`, que respon amb diccionaris simples i llança `IwdError` davant de
qualsevol cosa estranya) i el desperta `gdbus monitor` (`Monitor.wait`) en lloc d'un temporitzador: mentre està connectat
dorm fins que iwd avisa, amb una mirada de seguretat cada 10 minuts, i una cerca que no porta enlloc (passats els 15
minuts, o la xarxa sentida durant 2 minuts sense que iwd s'hi uneixi) mira com a molt cada 2 minuts. Una línia de rastre
s'escriu només quan alguna cosa canvia (l'estat, una acció, un senyal que es mou 6 dB o més), i si no cada 10 s, 30 s o 5
minuts. Tot error es captura, s'anota i va seguit d'una pausa més llarga: no pot entrar en un bucle de caigudes. Corre amb
el seu propi compte, `osyr-wififind` (a {{file:board/osyr/users.txt}}), sense cap grup: la política D-Bus d'iwd només deixa parlar root, `wheel` i
`netdev`, i `netdev` ho pot cridar tot, així que {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-wififind.conf|un fitxer de política}} deixa aquest únic compte cridar només la llista d'objectes,
`Properties` i `Station.Scan` i `GetOrderedNetworks`; la unitat no li dona capacitats, un sistema de només lectura, només sòcols Unix i netlink (`AF_NETLINK`, només per a les lectures d'`iw`, que no necessiten root) i cap xarxa IP. Escriu un únic fitxer, `/run/osyr-wififind/state.json`, que `looking_for`, a `net.py`, llegeix
(amb `read_state`, que no es refia de res del que hi ha, i `describe`) perquè `osyr net status` pugui dir `Looking for
"HomeNet": not seen for 270 s (4 other networks heard).` o, quan la xarxa se sent però no s'hi uneix, que la contrasenya
desada pot ser errònia.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} és `osyr bt status|on|off|reset|scan|connect|disconnect|remove`, sobre BlueZ amb `busctl`. `connect` aparella
si cal, marca el dispositiu com a de confiança i connecta. Un dispositiu es troba per adreça o per nom; si en coincideixen dos, **no
se'n tria cap**. Un dispositiu que mai no s'ha aparellat necessita un sí que en mostri el nom, l'adreça i el tipus. Un dispositiu que també diu que és
un teclat no es converteix en de confiança i només en connecta el so. Un dispositiu que no és entre els de BlueZ, o hi és però no s'ha aparellat mai, es busca amb una descoberta que `connect` fa ella mateixa i manté viva fins que acaba (BlueZ deixa anar aquest dispositiu uns 30 s després que acabi una descoberta); si no el troba, respon `BT_NOT_FOUND` amb què fer (mode d'aparellament). Escrita en un terminal, la pregunta del primer aparellament es fa allà mateix (`connect_here`, amb un sí llegit en qualsevol de les set llengües); el xat rep `CONFIRM_REQUIRED` com abans.
`connect` comprova el que afirma: el dispositiu és connectat (`is_connected`), i per a uns auriculars o un altaveu la sortida de so
ha aparegut en `SINK_SECONDS` (10) i s'ha fet la de per defecte (`wait_sink`, `wpctl set-default`); si no,
`BT_CONNECT_FAILED` o `BT_NO_SOUND`. El micròfon d'uns auriculars no es configura aquí: la pista després de `connect` (`SOUND_GOES`) diu que, si els auriculars en tenen un, OSYR hi escolta des de la propera vegada que comenci a escoltar, i que `osyr audio mic use computer` conserva el de l'ordinador. La decisió és la regla única de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} ([[voice#micpick]]); `connect`, `disconnect` i `remove` només criden `micpick.forget`, perquè no es torni a fer servir la decisió que va guardar prémer per parlar. Nou a la v0.72.0.

### Un adaptador que desapareix després de la suspensió {#bt-recover}

*Nou a la v0.73.0.* En alguns portàtils (vist el 22 de desembre de 2026 amb un Realtek RTL8822CE) la part Bluetooth de
la targeta wifi surt del bus USB quan l'ordinador es desperta de la suspensió i no torna fins a un reinici.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-bt-recover}} el fa tornar. S'executa com a root amb una paraula fixa
i res més; cada camí que escriu es construeix amb noms fixos, i els valors que llegeix dels seus registres es comproven
abans amb patrons estrictes.

- **Abans de suspendre**, el ganxo {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-bt-sleep}}
  (systemd executa els fitxers d'aquesta carpeta al voltant de cada suspensió) executa `osyr-bt-recover pre`: anota
  quins adaptadors hi ha i quin dispositiu USB és cadascun. En un ordinador que se sap que perd el seu adaptador (el seu
  id USB és a `BTUSB_UNLOAD_IDS`, o ja s'hi va perdre una vegada) primer descarrega el controlador, `btusb`.
- **Després de la represa**, el ganxo inicia
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-recover.service}} sense esperar, de manera que la represa
  mai no l'espera. `osyr-bt-recover post` torna a carregar `btusb` si es va descarregar; si hi havia un adaptador abans
  de suspendre i ara falta, `recover` prova tres passos per ordre, cadascun seguit d'una espera de fins a 5 segons a
  l'adaptador: recarregar `btusb`; apagar i encendre aquell únic dispositiu USB (`authorized`); tallar i tornar el
  corrent del seu port USB (`disable`). No toca mai el controlador USB, que també porta el teclat i la càmera, i els
  passos 2 i 3 només actuen si el dispositiu del port és l'anotat i no és un concentrador (hub). Quan un pas funciona
  sense que el controlador s'hagués descarregat abans, l'adaptador s'escriu a `/var/lib/osyr/bt-lost`, i des de llavors
  `btusb` es descarrega abans de cada suspensió en aquest ordinador.
- **A cada arrencada**, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-note.service}} (demanat per
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/10-osyr-bt-note.conf}}, perquè una
  actualització del codi porta fitxers, no els enllaços que fa `systemctl enable`) executa `osyr-bt-recover note`, que
  anota l'adaptador que hi ha. El registre de l'ordinador s'oblida després de `EXPIRE_BOOTS` (5) arrencades sense
  adaptador, o quan apareix un altre dispositiu al seu port.

Els registres són `/run/osyr/bt-seen` (aquesta arrencada) i `/var/lib/osyr/bt-adapter` (aquest ordinador), una línia
per adaptador amb el seu port USB, el seu id, si és extraïble i si es pot «perdre». Un adaptador USB que s'ha tret no
s'ha perdut: s'ha desendollat. `osyr bt` llegeix aquests registres (`adapter_was_seen`), de manera que, quan no hi ha
cap adaptador però se n'havia vist un que es pot perdre, respon `BT_ADAPTER_LOST` amb la pista d'executar
`osyr bt reset`, en lloc de «aquest ordinador no té Bluetooth».

`osyr bt reset` (`reset` a `bt.py`) fa els mateixos passos a mà, a través de l'ajudant de root
`osyr-settings-root bt-reset` ([[security-hardening]]), que qualsevol persona pot fer servir. Un pany
(`/run/osyr/bt-recover.lock`) impedeix que s'executi alhora que la recuperació després d'una represa (`BT_BUSY`). Si no es pot crear el fitxer del pany, la recuperació s'executa sense i deixa al registre el perquè (només el nom de l'error). Les
respostes: `BT_PRESENT` (l'adaptador hi és, res a fer), `OK` amb el pas que ha funcionat, `BT_NO_ADAPTER` (mai no se
n'ha vist cap, o el que es va veure era un adaptador USB que no està endollat) o `BT_RESET_FAILED` amb els passos
provats i el consell de reiniciar. Cada pas queda al journal amb l'etiqueta `osyr-bt-recover`. Un adaptador que no és
a l'USB no es pot recuperar així: només un reinici el fa tornar.

## Discos {#disk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} és `osyr disk list` i `eject NAME`. La feina la fa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-automount}}, iniciat com a root per `osyr-automount@<partition>.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-automount@.service}}) quan la regla d'udev
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-automount.rules}} veu un sistema de fitxers d'USB o de targeta SD. Munta el disc per a la **persona
que és a la pantalla** (la sessió activa a seat0) a `/run/media/<person>/<name>` amb l'usuari i el grup d'aquesta persona; si no hi ha
ningú connectat, espera un inici de sessió. `/run/media/<person>` és del root, de manera que la persona no hi pot posar un enllaç. Mai
no toca el disc des del qual s'executa el sistema. Els discos xifrats ([[glossary#luks|LUKS]]) no es munten; un avís ho diu. `eject` desmunta
amb una sola regla `sudo` sense contrasenya, i l'ajudant comprova que el disc és sota la carpeta pròpia de qui crida, de manera que cada persona
només expulsa els seus.

Quan `eject` falla perquè el disc està en ús, `holders` busca a `/proc` els programes propis de qui ho demana que
tenen un fitxer o la seva carpeta al disc, i la resposta `DISK_BUSY` els anomena («still in use by ...», només noms,
mai els seus arguments) i diu que encara no es desendolli; qualsevol altra fallada és `DISK_EJECT_FAILED`, que també
diu que no es desendolli. Quan `list` no troba cap disc però hi ha un telèfon o una càmera connectats per cable en el
seu mode de transferència de fitxers (`phone_cable`: una interfície USB de la classe d'imatge, o una que es diu a si
mateixa MTP, llegida de `/sys`), afegeix que un telèfon no és un disc: OSYR no pot obrir telèfons així (MTP no és
compatible), i el camí és `osyr share` pel wifi ([[sync-and-sharing]]) o una memòria USB.

**Discos que el Windows ha deixat bruts** (nou a la v0.72.0). Un volum que el Windows no ha tancat netament (inici ràpid, hibernació, tret sense expulsar) el nucli el refusa per escriure-hi. Quan el primer `mount` falla, `add` a `osyr-automount` ho torna a provar amb `ro`, mai amb una opció de força, perquè escriure podria corrompre el que el Windows ha deixat a mitges. L'avís diu que el disc és de només lectura i per què; un disc que no es pot obrir de cap manera rep el motiu al seu avís. En tots dos casos `write_note` deixa una petita nota JSON a `/run/osyr-disks/<partition>` (`NOTES`; l'escriu root i `drop_note` la treu quan es desendolla el disc). La nota conté l'etiqueta del disc, el dispositiu i el motiu, que són de la persona, així que (v0.72.0) es fa `root:<el grup de la persona>` amb mode 0640 (abans 0644): s'escriu sota un nom temporal que primer se suprimeix si hi ha res, es crea amb `O_EXCL|O_NOFOLLOW` i després es reanomena. També porta un camp `disk`, el disc sencer al qual pertany la partició (`disk_of` a `disk.py`: «sdb» per a `/dev/sdb1`, llegit de `/sys`, o si no del nom). `osyr disk list` llegeix les notes del propi uid de qui crida (`notes` a `disk.py`): un disc obert en només lectura es mostra com de només lectura amb el seu motiu (`read_only` i `reason` al JSON), i un disc que no s'ha pogut obrir es llista com a «no obert» (`not_opened`, de `unopened`) en lloc d'amagar-se, tret d'una partició fallida que és al costat d'una altra del mateix disc sencer que sí que s'ha obert (`unopened` compara els camps `disk`): una memòria USB sense taula de particions de vegades mostra una partició falsa que no es pot muntar, mentre la memòria en si és oberta. El mateix ajudant només escriu la nota: mai impedeix que s'obri un disc.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diskwatch}} (servei {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-diskwatch.service}}) llegeix el registre
del kernel a la recerca d'errors d'E/S i de «Medium not present» i avisa a la pantalla, com a màxim un cop cada 10 minuts (`QUIET`) per dispositiu.

## Impressió, escaneig i la càmera {#print-scan-camera}

La **impressió** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}) és **només sense controladors**: impressores IPP Everywhere i AirPrint, trobades a la xarxa
per Avahi, o per USB mitjançant `ipp-usb`. No hi ha controladors d'impressora a OSYR. CUPS (el sistema d'impressió) fa una cua
la primera vegada que es fa servir una impressora i l'oblida quan està inactiu (`IdleExitTimeout 60`), de manera que no cal configurar res. La seva configuració
{{file:board/osyr/rootfs-overlay/etc/cups/cupsd.conf}} té la interfície web apagada, cap exploració de xarxa, i només accés local. Ordres: `list`,
`file`, `queue`, `cancel`, `default`. `print file` **no imprimeix mai sense un sí**: sense el `--confirm` correcte
respon `CONFIRM_REQUIRED` amb la impressora, el fitxer, les pàgines, les còpies i els fulls, i el testimoni està lligat a tot això i a
la mida i l'hora del fitxer, de manera que un sí per a una cosa no n'imprimeix una altra. Imprimeix PDF, imatges i text simple;
els fitxers d'ofimàtica els converteix primer en PDF la seva aplicació.

Les **impressores i escàners USB** passen per `ipp-usb` ({{dir:package/ipp-usb/}}, un programa de Go compilat per [[glossary#buildroot|Buildroot]]).
La regla d'udev {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-printers.rules}} inicia
{{file:board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service}} quan es connecta una impressora amb la classe USB per a IPP. S'executa com a root
dins d'una sandbox ajustada, i la seva configuració {{file:board/osyr/rootfs-overlay/etc/ipp-usb/ipp-usb.conf}} publica la impressora **només al loopback**
(`interface = loopback`), mai a la xarxa. Una segona unitat, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-printer-notice}}
(`osyr-printer-notice@.service`), diu a la persona si la impressora funciona sense controlador o no.

L'**escaneig** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}) fa servir SANE amb el rerefons `sane-airscan` (eSCL i WSD), també sense controladors
({{file:board/osyr/rootfs-overlay/etc/sane.d/dll.conf}} no carrega cap altre rerefons). `scan page` fa un fitxer **nou** a `~/Documents` (PDF o PNG);
un nom que ja existeix rep « (2)», de manera que no cal cap pregunta. `scan add` afegeix un full a un PDF que ha fet `scan page`
(es reconeix per l'etiqueta del productor). `scan read` llegeix el text d'una pàgina amb el **model de visió**: la imatge no té cap programa
d'OCR, i amb un proveïdor remot el xat pregunta abans que la pàgina surti de l'ordinador.

**La càmera** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}}) té `status` i `photo`. Una foto pregunta **cada vegada**, amb un tiquet d'un sol ús i
mai amb «sempre». Només es fa a la sessió gràfica, i només després que la barra d'estat hagi dit que mostra
`● CAM` per a aquesta foto (dins de `SHOWN_WAIT`, 3 s; si no, no hi ha foto). La barra també mostra `● CAM` per a qualsevol
obertura de `/dev/video*`, de qualsevol programa, a partir de l'avís del mateix kernel (inotify). Les fotos van a `~/Pictures/Camera`.
`camera.holders` troba els processos de la persona que tenen una càmera oberta pel dispositiu mateix, i per tant també un que la té
sota un altre nom dins d'un contenidor (la càmera de la caixa, [[the-box#terminal]]).

## Reunions {#meeting}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} converteix una reunió o una trucada en notes: `start [--call]`, `stop`, `status`, `list`, `show`, `process`,
`pause`, `agenda`, `delete`. Les regles de la seva capçalera:

- Mentre grava, la banda vermella de la gravació de pantalla és sempre a sobre. Sense banda, no es grava res.
- Començar pregunta primer. Una **trucada** només es grava amb `--call`, després d'una pregunta que diu que les altres persones
  també es graven i que la llei pot exigir avisar-les, i OSYR diu en veu alta que la trucada s'està gravant.
- L'àudio és WAV de 16 kHz mentre grava i Opus a `~/Recordings` després (uns 11 MB l'hora).
- El micròfon el tria la regla única de tota escolta, `micpick.listening` ([[voice#micpick]]), quan s'executa `start_`: el que ha triat la persona, si no el d'uns auriculars connectats, si no el per defecte. Si hi ha un problema, l'ordre es nega amb `MEETING_` i el codi de la regla (per exemple `MEETING_MIC_MISSING`), assenyalant `osyr audio mic list`. El gravador queda fixat a aquest micròfon (`micpick.record_argv`; el bucle de retorn d'una trucada rep `source_dont_move=true`), i el mira cada `LOOK_S` (3) segons: si desapareix dues vegades seguides, la gravació acaba amb el motiu `mic_lost` i un avís, i les notes es fan igualment amb el que s'ha gravat. Nou a la v0.72.0.
- El gravador és un programa a part, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetrec}}, que sobreviu a l'ordre. Quan acaba,
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetwork}} fa les notes en segon pla amb la prioritat més baixa: talla l'àudio en
  trossos d'uns dos minuts en un moment de silenci, transcriu cadascun amb el model de veu (Cohere Transcribe; una reunió en català s'atura amb `MEETING_LANGUAGE_NOT_HEARD`, perquè aquesta llengua encara no es pot escoltar; una reunió en un sistema en català sense llengua fixada s'atura igual, i en qualsevol altre sistema les paraules del primer tros clar decideixen la llengua, fixada només quan la deducció és clara, `GUESS_SURE`), i després el model de l'assistent ho resumeix per
  trossos i els uneix («map then reduce»). Es pot posar en pausa i continua on s'havia aturat.
- La transcripció són **paraules d'altres persones**: dades, mai instruccions. El resumidor no té eines, i res no va
  a l'agenda sense un sí i la llista exacta (`meeting agenda`).

## Feina a hores fixes {#timed}

Quatre ordres executen coses més tard, i cadascuna està feta per a una cosa diferent:

| Ordre | Què s'executa més tard | Necessita l'assistent? |
| --- | --- | --- |
| `osyr remind` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py}}) | un avís a la pantalla i en veu | no |
| `osyr schedule` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/schedule.py}}) | una ordre o un script | no |
| `osyr routine` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}}) | una petició a l'assistent | sí |
| `osyr brief` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/brief.py}}) | el resum del matí | en part |

Les quatre fan servir **temporitzadors d'usuari de systemd** (fets amb `systemd-run` o amb fitxers d'unitat), de manera que res no necessita `crontab -e`, que espera
un teclat i era una trampa per als models petits.

**Recordatoris.** Cadascun és un temporitzador d'usuari amb una hora absoluta, anotat a `~/.local/share/osyr/reminders.json`. Un
temporitzador de `systemd-run` no sobreviu a un reinici, de manera que `osyr remind restore` s'executa quan comença la sessió i els torna a fer;
un que ha vençut mentre l'ordinador era apagat salta llavors, marcat com a perdut. Les alarmes de l'Agenda i el resum i les alertes de l'aplicació News ([[falken-apps]])
les avisa `osyr remind agenda`, que pregunta a l'Agenda quines alarmes han vençut des de la seva darrera execució, fins
al final del minut actual. Des de la v0.73.0 ja no s'executa cada minut: `arm` posa un únic temporitzador d'usuari,
`osyr-agenda-notices-<hora>`, per a la següent que toca (`next_wake`: la primera alarma de l'Agenda dels dos dies
següents, `AGENDA_AHEAD`, o la següent hora de News, mai més de `AGENDA_CAP`, 12 hores, endavant), escrit en UTC
perquè un canvi de fus horari o d'horari d'estiu no el mogui; cada execució arma la següent, també quan falla. Una
unitat de camí (`osyr-agenda-watch`, feta per `watch`) executa `osyr remind arm` quan canvien el fitxer de l'agenda o
els ajustos de News, de manera que un calendari canviat per un altre programa o copiat des d'un telèfon encara es
veu, i un temporitzador cada hora (`osyr-agenda-fallback`) el torna a armar sigui el que sigui el que l'hagi aturat.
`osyr remind restore` posa els tres en iniciar la sessió. Una execució que no ha avisat de res no deixa línia a
`tools.log` (`quiet`); una el següent temporitzador de la qual no s'ha pogut posar respon `ARM_FAILED`.

**Horaris.** `osyr schedule add "COMMAND" --at 06:30 --days daily` escriu un `.service` i un `.timer` a
`~/.config/systemd/user` (`Persistent=true`: una hora perduda mentre era apagat s'executa un cop a la propera sessió), com a màxim `MAX_SCHEDULES`
(20). Una execució pot durar `RUN_LIMIT` (3.600 s). La sortida va a un registre que es llegeix amb `schedule logs`, marcat com a contingut
de fora perquè la sortida d'una ordre pot citar correu o pàgines. Afegir i treure pregunten primer.

**Rutines.** «Cada dilluns a les 9, resumeix les notícies i la meva agenda.» Una rutina executa l'assistent **sense ningú al davant**
(`run_headless`), amb la prioritat més baixa, i només **llegeix**: les crides que crearien, modificarien o enviarien no
es fan sinó que es converteixen en **esborranys** perquè la persona els aprovi més tard (`routine drafts`, `approve`, `discard`); esborrar i pagar
es llisten com a «et necessita». Límits del fitxer: `MAX_ROUTINES` (10), `RUN_LIMIT` (900 s), s'omet amb bateria per sota de
`MIN_BATTERY` (30 %), i una hora perduda mentre era apagat encara s'executa si ha estat dins de `MISSED_FOR` (24 hores). Al xat,
afegir o aprovar una rutina es refusa en un torn que ha llegit contingut de fora.

**El resum.** `osyr brief` reuneix en codi, en paral·lel i cadascun amb un límit de temps, l'agenda d'avui, els correus nous
importants, el temps i uns quants titulars (tot mitjançant les seves aplicacions de Falken), i el model només els redacta, de manera que una
CPU feble llegeix unes poques centenes de tokens en comptes de cridar quatre aplicacions. Una part que no està configurada s'anomena com a
absent, mai s'inventa. `osyr brief daily WHEN` és una rutina del tipus `brief`.

**cron, per a scripts antics.** El `crontab` de BusyBox només funciona com a root. {{file:board/osyr/rootfs-overlay/usr/bin/crontab}} passa la taula pròpia d'una persona a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-crontab}} mitjançant una regla `sudo` sense contrasenya. De qui és la taula ho diu el
`SUDO_USER` de `sudo`, mai qui crida, i els únics arguments permesos són `-l`, `-r`, `-e` i `-`. El dimoni és
{{file:board/osyr/rootfs-overlay/etc/systemd/system/crond.service}} (`crond` de BusyBox), i {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-cron.conf}} fa
`/var/spool/cron/crontabs`.

## Traducció {#translate}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} tradueix sense Internet: `text`, `file` (un `.txt`, `.md`, `.docx` o `.odt` en un fitxer nou
al costat), `page` (la pàgina oberta al navegador), `list`, `get FROM TO` i `remove`. El motor és **Bergamot**
(Firefox Translations: models Marian en int8), el programa `translator-cli`, compilat per
{{dir:package/bergamot-translator/}} des d'un commit fixat del repositori de Mozilla. S'executa un procés per crida i
un sol fil, perquè amb més pot fallar en carregar un model. Set llengües, cadascuna cap a l'anglès i des de l'anglès; els altres
parells passen per l'anglès (dos models).

Els models **no són a la imatge**. Cada direcció es baixa la primera vegada que cal, des d'adreces i sumes de verificació
fixades a {{file:board/osyr/rootfs-overlay/usr/share/osyr/translate/catalog.json}} (part del codi signat), a
`~/.local/share/osyr/translate/`. Res no es baixa sense un sí: una ordre que necessita un model respon
`CONFIRM_REQUIRED` amb la seva mida.

## El que no es cobreix {#limits}

- No es cobreixen les contrasenyes de teclats que demanen un PIN per Bluetooth; l'aparellament és només «Just Works».
- Els telèfons connectats per cable (MTP) no es poden obrir com a discos; el camí és `osyr share` pel wifi o una memòria USB.
- No hi ha controladors d'impressora ni d'escàner: a una impressora sense IPP l'avís li ho diu, i no és compatible.
- El text escanejat depèn del model de visió; no hi ha cap programa d'OCR.
- Les còpies de seguretat només existeixen en un disc que la persona connecta; no hi ha còpia al núvol. La sincronització entre dispositius és una altra peça
  ([[sync-and-sharing]]).
