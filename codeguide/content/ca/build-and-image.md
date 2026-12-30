---
id: build-and-image
title: La compilació: d'aquest repositori a una imatge
short: Compilació i imatge
summary: Com Buildroot, el defconfig, els nostres paquets i els scripts posteriors converteixen aquest repositori en osyr.img, i quines comprovacions aturen una compilació defectuosa.
commit: c938481d
---

## Per què existeix aquesta peça {#why}

OSYR no és un programa que s'instal·la sobre un altre Linux. És un sistema operatiu sencer: un kernel, unes quantes
centenes de programes, els fitxers de `/etc` i el model que et respon. Tot això ha d'acabar en una sola imatge de
disc, `osyr.img`, que pots copiar en un llapis USB o gravar en un disc. I ha d'acabar igual cada vegada, en qualsevol
màquina que la compili, perquè «la imatge de la versió 0.60.0» vulgui dir una cosa exacta.

OSYR no ho fa partint de zero. Fa servir **Buildroot**, una eina que ja existeix i que construeix un sistema Linux
petit a partir del codi font: baixa cada programa, el compila amb un únic compilador compartit i posa els resultats en
una carpeta que esdevé l'arrel del sistema nou. Aquest repositori és l'**arbre extern** (`BR2_EXTERNAL`) de [[glossary#buildroot|Buildroot]]: una carpeta
amb les nostres addicions que viu al costat de Buildroot i no el modifica. Buildroot mateix no és aquí. El Makefile en
baixa una versió fixa (`BR_VERSION`, 2026.08.1) a `build/buildroot` la primera vegada.

Tot el que produeix la compilació va a `build/output`, que no forma part de git. El que guarda el repositori és la
recepta, en aquestes peces:

| Peça | Què diu | On |
| --- | --- | --- |
| Les opcions triades | quina arquitectura, quin kernel, quins paquets i quina disposició de la imatge | {{file:configs/osyr_x86_64_defconfig}} |
| Els nostres paquets | programes que Buildroot no té, o que té amb una altra forma | {{dir:package/}}, {{file:Config.in}}, {{file:external.mk}} |
| Els nostres fitxers | tot el que entra al sistema tal qual: configuracions, scripts, unitats | `board/osyr/rootfs-overlay/` (la superposició, l'*overlay*) |
| Les nostres comprovacions i correccions | el que s'executa sobre l'arrel acabada, abans d'empaquetar-la | {{file:board/osyr/post-build.sh}} |
| La disposició del disc | com l'arrel i la partició d'arrencada es converteixen en una sola imatge | {{file:board/osyr/genimage.cfg}}, {{file:board/osyr/post-image.sh}} |

## Començar una compilació: el Makefile {#makefile}

El {{file:Makefile}} és una capa fina de dreceres sobre Buildroot. Les que importen aquí:

| Ordre | Què fa |
| --- | --- |
| `make` | Executa `scripts/disk-guard.sh` i després Buildroot amb `-j` igual al nombre de nuclis (`JOBS`). La primera vegada també configura. |
| `make model` | Executa {{file:scripts/download-model.sh}}: baixa els models a `models/` (vegeu la secció «Models baixats en compilar», més avall). |
| `make menuconfig`, `savedefconfig`, `linux-menuconfig` | Els menús propis de Buildroot, per canviar la configuració. |
| `make qemu`, `make qemu-uefi` | Arrenca `osyr.img` a QEMU (un ordinador virtual), en BIOS o en UEFI. |
| `make test`, `test-native`, `test-vm`, `test-install` | Executen `tests/run.py`: vegeu [[tests-and-bench]]. |
| `make prune` | Només allibera disc (vegeu «Espai lliure al disc», més avall). |
| `make clean` | Esborra `build/output`, però no el Buildroot baixat. |

La compilació llegeix el fitxer `build/output/.config`. Aquest fitxer es fa a partir del [[glossary#defconfig|defconfig]], i el Makefile
el torna a fer cada vegada que {{file:configs/osyr_x86_64_defconfig}} és més nou. Un comentari del Makefile n'explica
el motiu: un paquet activat al defconfig una vegada no va arribar a la imatge perquè es va conservar el `.config` antic.

## El defconfig: les decisions {#defconfig}

Un **defconfig** és la forma curta d'una configuració de Buildroot: només les opcions que difereixen de les per
defecte. {{file:configs/osyr_x86_64_defconfig}} es llegeix de dalt a baix com la llista de decisions. Les principals:

- **Base x86-64.** El sistema es compila per al PC de 64 bits més senzill, de manera que arrenca en qualsevol ordinador
  de 64 bits. La velocitat de la IA ve d'un altre lloc: vegeu llama.cpp a [[build-and-image#externalmk|external.mk]].
- **systemd** com a sistema d'inici (`BR2_INIT_SYSTEMD`), el programa que arrenca cada servei.
- **Enduriment de la compilació:** programes independents de la posició, RELRO complet, [[glossary#protector|protector]] de pila fort i fortify de nivell 2
  (`BR2_PIC_PIE`, `BR2_RELRO_FULL`, `BR2_SSP_STRONG`, `BR2_FORTIFY_SOURCE_2`). Els valors per defecte de Buildroot ja en
  donaven la majoria; s'escriuen perquè un valor per defecte nou no en pugui treure cap sense un canvi visible.
- **Una carpeta per paquet** (`BR2_PER_PACKAGE_DIRECTORIES`): Buildroot compila diversos paquets alhora, cadascun amb
  la seva còpia de les dependències. És ràpid i causa l'únic problema del qual la compilació s'ha de guardar: vegeu
  [[build-and-image#stale|Còpies velles]].
- **Kernel 6.18.10**, amb la nostra configuració (secció següent), **GRUB** per a BIOS i UEFI, i l'**arrel ext4** de
  7168 MB (`BR2_TARGET_ROOTFS_EXT2_SIZE`) amb l'etiqueta `osyr-root`.
- **Per on entren els nostres fitxers:** `BR2_ROOTFS_OVERLAY` (la superposició), `BR2_ROOTFS_USERS_TABLES` ({{file:board/osyr/users.txt}}),
  `BR2_ROOTFS_DEVICE_TABLE` (la taula de Buildroot i {{file:board/osyr/permissions.txt}}), i els dos scripts
  `BR2_ROOTFS_POST_BUILD_SCRIPT` i `BR2_ROOTFS_POST_IMAGE_SCRIPT`.
- **Enganxament delimitat** (*bracketed paste*) a [[glossary#readline|readline]] (`BR2_PACKAGE_READLINE_BRACKETED_PASTE`), perquè un salt de línia
  enganxat no executi cap ordre ([[desktop#editkeys]]).
- **Locales:** es generen set llengües (`BR2_GENERATE_LOCALE`), les mateixes set que la resta d'OSYR.
- **El navegador** ([[build-and-image#browser|OSYR Browser]]): `BR2_PACKAGE_OSYR_BROWSER` i
  `BR2_PACKAGE_OSYR_BROWSER_EXT`, les biblioteques que necessita i que la imatge no tenia (GTK 3 amb Wayland i X11, tres
  petites biblioteques d'X, les icones Adwaita de GTK), el mòdul PKCS#11 del clauer per a certificats personals
  (`BR2_PACKAGE_OSYR_VAULT_PKCS11`) i `BR2_STRIP_EXCLUDE_DIRS`, perquè l'`strip` de Buildroot deixi la carpeta del
  navegador tal com es va fixar.
- **Biblioteques que abans duia l'antic motor del navegador** (v0.77.0): `cog` i WPE WebKit, el motor del navegador que
  OSYR tenia abans, van sortir de la configuració. Algunes de les seves biblioteques les feien servir també altres
  programes, així que ara se n'anomenen quatre: `BR2_PACKAGE_NGHTTP2` (HTTP/2) i `BR2_PACKAGE_LIBPSL` (la llista de
  sufixos públics, que diu quines galetes pot posar un lloc) per a `curl` i `git`, `BR2_PACKAGE_BROTLI` (compressió:
  `curl`, `git`, les lletres WOFF2 de FreeType, GnuTLS, libass) i `BR2_PACKAGE_DAV1D` (vídeo AV1 a `ffmpeg` i `mpv`).
- **Una eina per a les proves** (`BR2_PACKAGE_HOST_OSYR_QJS`): {{dir:package/osyr-qjs/}} construeix un petit intèrpret
  de JavaScript només per a la màquina de compilació (QuickJS darrere d'`osyr-qjs.c`, instal·lat com a
  `build/output/host/bin/osyr-qjs`; no entra res a la imatge). S'hi prova el JavaScript de l'extensió del navegador
  ([[tests-and-bench]]).

## La configuració del kernel {#kernel}

El kernel de Linux té milers d'opcions. {{dir:board/osyr/kernel/}} conté dos fitxers:

- `kernel_base.config`: una configuració completa (unes 10.000 línies), la configuració pròpia d'Ubuntu per a PC de 64
  bits (kernel 6.11), generada a partir dels fitxers d'Ubuntu i no editada a mà. Els seus controladors són
  **mòduls**, fitxers de controlador que el kernel carrega quan veu el maquinari.
- {{file:board/osyr/kernel/osyr.fragment}}: només el que OSYR canvia a sobre, amb el motiu al costat de cada línia.
  Buildroot fusiona el fragment sobre la base (`BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES`).

La regla del fragment és escrita al principi: no s'hi llisten controladors, excepte els necessaris per muntar l'arrel
**sense initramfs** (el petit primer sistema que altres Linux fan servir per trobar el disc). OSYR no en té, de manera
que tot el que troba el disc ha de ser part del kernel mateix: SATA, NVMe, emmagatzematge USB, els controladors USB,
ext4 i VFAT. Els comentaris recullen les fallades que ho van ensenyar («una arrel en un llapis USB no apareix mai» sense
`xhci-pci`). La resta del fragment és de tres menes: ajustos de velocitat per a la IA local (preempció voluntària, 1000 Hz,
pàgines enormes a petició), les peces en què es basa la seguretat del sistema ([[glossary#fscrypt|fscrypt]] per a les carpetes personals xifrades, dm-crypt,
[[glossary#seccomp|seccomp]]) i «enduriment que no costa res» (sense FireWire, sense `/proc/kcore`, DMA estricte, sense debugfs).

**Hyper-V (experimental).** Des de la v0.61.0 el fragment té un bloc per executar OSYR com a convidat de Microsoft Hyper-V; el projecte no l'ha provat en un Hyper-V real. La configuració base ve d'Ubuntu, on `CONFIG_HYPERV` té tres estats (apagat, mòdul, dins del nucli); aquí és de sí o no, així que les línies `=m` de Hyper-V de la base es perdien sense avisar. El fragment posa `CONFIG_HYPERV=y` (dona VMBus, el bus amb què Hyper-V mostra els dispositius al convidat) i posa dins del nucli el disc SCSI sintètic (`CONFIG_HYPERV_STORAGE=y`): sense initramfs, el controlador del disc ha de formar part del nucli. Això exigeix també `CONFIG_SCSI_FC_ATTRS=y`, perquè les regles del nucli no deixen que un estigui dins mentre l'altre és mòdul. Xarxa, teclat, ratolí, vídeo (`hyperv_drm`; el controlador de framebuffer antic va apagat), apagada i hora, globus de memòria, PCI i vsock continuen sent mòduls que carrega udev. `scripts/publish.sh hyperv` fa la descàrrega a partir de la imatge publicada ([[updates#publishing]]).

## Els nostres paquets {#packages}

Buildroot coneix centenars de programes. Els que no té, o que té amb una altra forma, són a {{dir:package/}}:
una carpeta per programa, unes trenta ([[glossary#greetd|greetd]], llama-cpp-asr, sherpa-onnx, [[glossary#swaylock|swaylock]], [[glossary#baresip|baresip]] i més). Aquest
capítol explica com es fa un paquet; per a què serveix cadascun ho explica el capítol que el llista.

Un paquet és una carpeta petita, per exemple {{dir:package/greetd/}}:

- `Config.in`: l'entrada de menú (`BR2_PACKAGE_GREETD`), el seu text d'ajuda i el que necessita (`depends on`, `select`).
- `greetd.mk`: la recepta. Dona la versió, d'on s'obté el codi font (`GREETD_SITE`), la llicència, les
  dependències, i acaba amb una línia que diu quin tipus de paquet és (`generic-package`, `cargo-package`...).
  La recepta pot afegir passos, com fa `osyr-pam-home.mk` amb `OSYR_PAM_HOME_BUILD_CMDS`.
- `greetd.hash`: la suma de verificació del codi font baixat. Buildroot rebutja una baixada que no hi coincideix.
- De vegades, pedaços (fitxers `0001-...patch` a la carpeta del paquet). `llama-cpp-asr` no en té: compila només el servidor, en el seu propi prefix `/opt/asr`.

Un paquet el codi font del qual és en aquest repositori fa servir `SITE_METHOD = local`: {{dir:package/osyr-pam-home/}}
compila el fitxer C de la seva pròpia carpeta `src/`.

Dos fitxers fan que Buildroot vegi les carpetes. {{file:Config.in}} llista el `Config.in` de cada paquet, amb una línia
`source` cadascun, i s'ha d'editar a mà quan s'afegeix un paquet (el seu primer comentari ho diu). {{file:external.desc}} dona
nom a l'arbre, `OSYR`, que és del que es fa la variable `BR2_EXTERNAL_OSYR_PATH`. Després un paquet s'activa amb una
línia `BR2_PACKAGE_..=y` al defconfig.

## external.mk: canviar els paquets propis de Buildroot {#externalmk}

Buildroot llegeix {{file:external.mk}} després de totes les receptes de paquets. Primer inclou tots els nostres
`package/*/*.mk`, i després afegeix opcions a paquets que Buildroot ja té, sense copiar-los. Els seus canvis:

- **llama.cpp** (el programa que executa el model) es compila amb `GGML_CPU_ALL_VARIANTS` i `GGML_BACKEND_DL`: en lloc
  d'un sol programa, porta una família de biblioteques petites, una per a cada generació de CPU (AVX1 en un AMD antic,
  AVX-512 en un Intel nou). A l'arrencada, el programa tria la més ràpida que la CPU pot executar. Així una compilació
  de base continua sent ràpida. El backend Vulkan (targeta gràfica) necessita el compilador de shaders `host-shaderc`,
  que `external.mk` també demana. [[model-server]] explica com s'executa després el model.
- **Els punts de control de llama-server** (v0.72.0): `LLAMA_CPP_OSYR_CHECKPOINTS`, un hook de post-pegat, aplica
  els pegats de {{dir:board/osyr/patches/llama-cpp}} (un avui: els punts de control del context d'una ranura s'esborren juntament amb el seu prompt) amb l'`APPLY_PATCHES` de Buildroot, de la mateixa
  manera que s'apliquen les altres carpetes de pegats de `board/osyr/patches/`. Un llama.cpp compilat abans que existís el pegat necessita `make llama-cpp-dirclean`. El que el pegat corregeix és a
  [[model-server#saved-prompts]].
- **foot** (el terminal): `FOOT_OSYR_URL_LABELS`, un hook de post-pegat del mateix tipus, aplica els quatre pegats de
  {{dir:board/osyr/patches/foot}}: dos per a les etiquetes de salt del mode URL ([[desktop#small]]) i dos per copiar i per
  seleccionar amb el ratolí ([[desktop#editkeys]]). Un foot compilat abans necessita `make foot-dirclean`.
- **wmenu** (els indicadors de dalt de la pantalla): `WMENU_OSYR_KEYMAP` aplica els dos pegats de
  {{dir:board/osyr/patches/wmenu}}: un perquè no caigui quan el teclat que l'ha engegat ja no hi és, i un per a
  les tecles d'edició ([[desktop#editkeys]]). Una compilació anterior necessita `make wmenu-dirclean`.
- **bash**: `BASH_OSYR_SYSTEM_BASHRC` aplica {{dir:board/osyr/patches/bash}}, que fa que cada shell interactiu
  llegeixi `/etc/bash.bashrc`. Va amb el `BR2_PACKAGE_READLINE_BRACKETED_PASTE` del defconfig; una compilació anterior necessita
  `make bash-dirclean` i `make readline-dirclean`.
- **SQLite** amb cerca de text complet (`-DSQLITE_ENABLE_FTS5`), que la cerca de documents necessita i Buildroot no ofereix.
- **CUPS i SANE** (impressió i escaneig) es redueixen després d'instal·lar-los: s'esborren les pàgines web, els
  backends i el dimoni d'escàner de xarxa, i només queden la impressió i l'escaneig sense controlador.
- **Microprogramari** (*firmware*) d'un xip wifi s'afegeix a la llista de Buildroot.

## OSYR Browser: compilat a part i fixat pel hash {#browser}

El navegador d'OSYR és **OSYR Browser**, la nostra pròpia compilació del codi font de Firefox ESR (les versions de suport
llarg) de Mozilla, amb el nom i els dibuixos d'OSYR. No està associat amb Mozilla ni avalat per Mozilla. Buildroot no el
compila: té la seva pròpia recepta, {{dir:browser-build/}}, i la compilació de la imatge només n'instal·la el resultat.

- **La recepta.** {{file:browser-build/build.sh}} compila dins d'un contenidor. Comprova la signatura OpenPGP de Mozilla
  del codi font contra una clau fixada, i després el SHA-512; els compiladors que baixa estan fixats a
  `browser-build/toolchains.lock`. Els pedaços de {{dir:browser-build/patches}} i els fitxers de
  `browser-build/branding/osyr/` canvien el nom, els dibuixos i alguns valors per defecte. El resultat és un tarball,
  `osyr-browser-<version>-<number>.tar.xz`, i un `.json` que diu de què s'ha compilat. `browser-build/README.md` en té
  els detalls i enumera on queden marques de Mozilla.
- **El paquet.** {{file:package/osyr-browser/osyr-browser.mk}} anomena la versió de Mozilla
  (`OSYR_BROWSER_MOZILLA_VERSION`, 153.9.0esr) i el nostre número (`OSYR_BROWSER_RELEASE`, 4). Buildroot busca els dos
  fitxers a la seva carpeta de baixades i després a `https://ccmai.org/osyr/releases/browser`, i els rebutja si els seus
  SHA-256 no coincideixen amb `osyr-browser.hash`. El navegador va a `/usr/lib/osyr-browser`, sense cap enllaç a
  `/usr/bin` (l'arrenca el llançador d'OSYR); `release.json`, la llicència (MPL-2.0) i una nota que diu on és el codi
  font van a `/usr/share/osyr/browser/`.
- **L'extensió de Falken.** {{file:package/osyr-browser-ext/osyr-browser-ext.mk}} empaqueta
  `package/falken-browser-ext/firefox/src` i `reader.js` en un sol XPI amb
  {{file:package/falken-browser-ext/firefox/pack.py}}, els mateixos bytes a qualsevol màquina, i el posa a la carpeta
  `browser/extensions/` del navegador. No depèn del paquet del navegador: amb una carpeta per paquet, una dependència
  arrossegaria una còpia vella de tot el navegador. `falken-browser-ext` ja no és un paquet, només aquestes fonts
  ([[falken-apps#firefox]]).
- **La comprovació.** Després {{file:board/osyr/post-build.sh}} executa {{file:scripts/check-osyr-browser.py}} (pas 8 de
  [[build-and-image#postbuild|les comprovacions]]).

## La superposició i les dues taules {#overlay}

La **superposició** (*overlay*) és una carpeta, `board/osyr/rootfs-overlay/`, que es copia sobre l'arrel del sistema nou després
d'instal·lar tots els paquets. Un fitxer a `rootfs-overlay/etc/foo` esdevé `/etc/foo`. Gairebé tots els programes,
unitats, ajustos i pàgines d'OSYR són a la superposició. Per això els altres capítols d'aquesta guia mostren aquests
fitxers tal com són en un sistema en marxa.

Dues taules gestionen el que una còpia de fitxers no pot dir:

- {{file:board/osyr/users.txt}} llista els comptes i grups de la imatge, una línia cadascun: nom, uid, grup, gid,
  contrasenya, carpeta personal, shell, grups addicionals. Fa l'única persona del llapis USB, `osyr`, amb el número fix 1000 (un número
  inferior a 1000 faria que logind la tractés com un compte del sistema); el grup `osyr-people`, número 990, al qual s'afegeix cada
  persona de l'ordinador ([[people-and-homes]]); el compte de la pantalla `osyr-greeter`, sense contrasenya, sense
  carpeta personal i sense shell ([[login-and-session]]); i el compte del cercador de wifi `osyr-wififind`, un compte de sistema sense cap grup (un fitxer de política D-Bus el deixa cridar només el que fa servir), també sense contrasenya, carpeta personal ni shell ([[everyday-tools#wififind]]); i `osyr-firefox`, número 971, el compte de l'instal·lador del navegador de les versions v0.69.0 a v0.76.0 (ara el navegador és a la imatge): encara és propietari de `/home/.osyr/firefox`, que la ranura anterior necessita si l'ordinador hi torna. Ningú és als grups `audio`, `video` o `render`: la persona
  que és davant la pantalla rep la targeta de so, la càmera i la GPU de logind.
- {{file:board/osyr/permissions.txt}} fixa propietaris i modes. La compilació s'executa sense root, de manera que no pot fer `chown`; la
  taula s'aplica quan s'empaqueta la imatge. Fa `unix_chkpwd` setuid (el bloqueig de pantalla el necessita), manté el
  testimoni de diagnòstic llegible només per les persones (grup 990), posa la carpeta personal de la persona del llapis USB en 0700, i **treu el setuid** dels
  programes que no el necessiten (`chfn`, `chage`, `newgrp`, el mateix BusyBox, `passwd`...). Cada línia porta el seu motiu.
  `tests/hardening_cases.py` llegeix la llista.

{{file:board/osyr/busybox.fragment}} és la mateixa idea per a BusyBox, el petit conjunt d'ordres bàsiques: activa
`chpasswd` (el programa del primer arrencament posa una contrasenya sense posar-la en una línia d'ordres) i `tar` amb
`-z`, `-j` i `-J`, perquè les persones i els models escriuen primer `tar -czf`.

## post-build.sh: les comprovacions sobre l'arrel acabada {#postbuild}

Buildroot executa {{file:board/osyr/post-build.sh}} quan la carpeta arrel és completa i abans d'empaquetar-la. Fa dues
feines: acaba el sistema i **atura la compilació quan alguna cosa va malament**. Les comprovacions existeixen perquè
cadascuna va enxampar una imatge real feta malament. Aproximadament en l'ordre de l'script:

1. **Finals de línia i modes.** Els scripts editats a Windows poden arribar amb finals de línia CRLF, i llavors la seva
   primera línia falla. L'script treu `\r` dels programes `osyr`, dels fitxers Python del paquet `osyr` i del perfil
   del shell, i només després posa el bit d'executable. Els programes compilats s'ometen en aquest pas: treure bytes 0x0d en va
   trencar un a les versions 0.54 i 0.55. Les carpetes `__pycache__` velles s'esborren. També instal·la `scripts/sign-release.sh` com a `/usr/lib/osyr/sign-release.sh` ([[updates#publishing]]). També esborra els fitxers de l'antic actualitzador del navegador (tret a la v0.77.0) que una carpeta de compilació conservada d'una versió anterior encara tindria, perquè la superposició es copia sobre el destí sense esborrar. Després **atura la compilació si l'antic motor del navegador encara és al destí** (`cog`, `cogctl`, `WPEWebDriver`, `libcog*`, `libwpe*`, `libWPE*` o `wpe-webkit-*` sota `/usr/bin` o `/usr/lib`). Buildroot no esborra els fitxers d'un paquet tret de la configuració, així que una carpeta de compilació feta abans de la v0.77.0 no es pot reutilitzar: la primera compilació parteix d'un destí net (`make clean` i després `make`).
2. **Els fitxers de shell de cada persona.** Copia `usr/share/osyr/skel/` a `/home/osyr` (la persona del llapis USB) i a
   `/etc/skel` (amb el que comença la carpeta personal de cada persona nova). S'atura si falta `/etc/skel/.bash_profile`. Vegeu
   [[install-and-first-start]].
3. **Les variants de CPU de llama.cpp** es mouen a `/usr/lib/ggml`, on les busca el programa. Si no en troba cap,
   avisa que s'ha de revisar `external.mk`.
4. **Els models** (vegeu [[build-and-image#models|Models]]). El model de veu es comprova: l'script llegeix els noms de fitxer i les sumes SHA-256 fixats a `scripts/download-model.sh` i copia els dos fitxers a `/usr/share/osyr/models/stt`. Si en falta un o té una suma incorrecta, la compilació s'atura, perquè una imatge sense ells no pot escoltar gens. `OSYR_NO_STT=1` compila una imatge de desenvolupament sense ells, amb un avís.
5. **SQLite té FTS5.** Si la biblioteca no té `fts5vocab`, la compilació s'atura.
6. **systemd s'ha compilat amb ACL.** La comprovació busca ` +ACL ` a la biblioteca de systemd i la regla `uaccess` a
   `73-seat-late.rules`. Sense elles ningú té so, càmera ni GPU. En cas contrari la compilació s'atura.
7. **Cap còpia vella** de cap paquet recompilat: executa `scripts/per-package-stale.py` i s'atura si falla.
8. **OSYR Browser és complet.** Si el navegador està activat, l'script torna a deixar `/usr/lib/osyr-browser` com el paquet desempaquetat (el pas RPATH de Buildroot havia reescrit una biblioteca), conservant l'XPI de Falken, i executa {{file:scripts/check-osyr-browser.py}}. La compilació s'atura si la carpeta no és exactament això; si falta una biblioteca o una versió de símbol que el navegador necessita (també les que només carrega en marxa, per a imatge, so i vídeo); si l'extensió, `release.json`, el fitxer de polítiques o el manifest de missatgeria nativa falten o no concorden amb la resta; o si el mòdul PKCS#11 del clauer no està configurat.
9. **/home només té `osyr`.** El `/home` de l'objectiu només pot contenir la carpeta de la persona del llapis USB. Tot el
   que hi hagi a més és una deixalla (una vegada un programa de prova hi va escriure una carpeta perduda i va anar a parar a
   una imatge), i la compilació s'atura i la nomena. La comprovació només mira; no esborra res (`tests/buildchecks_cases.py`). La mateixa comprovació atura la compilació davant d'una entrada inesperada a l'arrel de l'objectiu (una carpeta perduda com un `/h` buit, o amagada; només es permet el que hi posen Buildroot i aquest arbre) i davant de qualsevol carpeta `/run/user`, perquè la carpeta de sessió de ningú no s'inclou a la imatge.
10. **Les carpetes de tipus de lletra es daten ara**, perquè la memòria cau de tipus de lletra de cada persona es
   torni a llegir després d'una actualització.
11. **La versió.** Llegeix l'entrada més nova de `web/changelog.html` (per exemple `v0.60.0`). Si el commit porta una
   etiqueta `v*` amb un altre número, la compilació s'atura: hi ha una sola font de veritat. Escriu la versió,
   el commit, la data i si l'arbre era net (`DIRTY=`) a `/etc/osyr/build-info`, i posa el nom i la versió d'OSYR a
   `os-release`. L'actualitzador de codi parteix d'aquest commit ([[updates]]).
12. **El testimoni de diagnòstic.** Si existeix `local/diag.token` (no és a git) s'instal·la; si no, es fa un fitxer
    buit i l'script avisa que no es poden pujar informes.
13. **So.** Enllaços que arrenquen PipeWire (el servidor de so) amb la sessió de cada persona, i el dimoni antic de
    PulseAudio desactivat.
14. **Serveis i seguretat.** Activa el servei del model, la neteja dels fitxers de *linger*, `cron`, els serveis de xarxa i
    Bluetooth; emmascara el sòcol d'impressió (trobat obert en una prova); fa que `/etc/resolv.conf` apunti a
    systemd-resolved; escriu una regla de tallafocs perquè només Avahi pugui enviar mDNS; fa SSH només amb claus i sense
    inici de sessió de root, per si mai s'activés (està desactivat); i s'assegura que `sudo` llegeixi `/etc/sudoers.d`.
15. **GRUB.** Esborra el `grub.cfg` genèric de Buildroot, que confonia la cerca del nostre.
16. **Les opcions del kernel.** Copia les línies `CONFIG_` del kernel compilat a `/usr/share/osyr/kernel.config`, de
    manera que una actualització o una tornada enrere pugui rebutjar un sistema el kernel del qual no pot obrir les
    carpetes personals xifrades ([[updates]]).
17. **GRUB per al disc intern.** Amb `grub-mkimage` construeix un segon GRUB, per a BIOS i per a UEFI, que busca
    `/osyr/grub/grub.cfg` en lloc del `/boot/grub/grub.cfg` del llapis USB. Acaben a `/usr/lib/osyr/boot`, i
    `osyr-install` els copia al disc. Amb un llapis i un disc instal·lat connectats alhora, cadascun arrenca el seu
    propi sistema. Vegeu [[boot-and-slots]] i [[install-and-first-start]].

## Models baixats en compilar {#models}

Un ordinador sense xarxa ha de tenir igualment un assistent, de manera que els models són **dins la imatge**. Són massa
grans per a git (`.gitignore` els deixa fora), de manera que viuen a la carpeta {{dir:models/}}, on només es fa el seguiment d'un `.gitkeep`.

{{file:scripts/download-model.sh}} (`make model`) l'omple:

- el model de llenguatge, Qwen3.5-4B en Q4_K_M, i el seu fitxer de visió, desat com a `Qwen3.5-4B-mmproj-F16.gguf`, des de
  Hugging Face;
- el model de reconeixement de veu, Cohere Transcribe 2.0 Nano: el descodificador (Q4_K_M, 54 MB) i el codificador d'àudio (`mmproj-...Q8_0.gguf`, 383 MB) a `stt/`, fixats a una sola revisió del repositori de ggml-org i comprovats amb SHA-256;
- el model d'*embedding* per a la cerca de documents (`embed/granite-embedding-107m-multilingual-Q8_0.gguf`);
- una veu Piper per a cadascuna de les set llengües, a `piper/<llengua>/`, triada amb llicències que permeten qualsevol ús.

La seva funció `get` omet un fitxer que ja hi és, reprèn amb `curl -C -` i, quan té una suma de verificació
(`sha256`), esborra la baixada si no coincideix. Les veus Piper porten les seves sumes a la llista `PIPER_VOICES`.

La imatge porta **un** model d'agent: el que `etc/osyr/llama.conf` anomena a `MODEL=` i `MMPROJ=`. En aquest commit és
el `Qwen3.5-4B-osyr-p5-Q4_K_M.gguf` afinat, que `make model` no baixa (ve de les execucions d'entrenament).
Si el model anomenat no és a `models/`, `post-build.sh` copia els fitxers `.gguf` que troba i mostra un
avís, i el servei del model en tria un per si mateix. El model de l'agent és la part més gran de la imatge. Vegeu
[[model-server]].

## Còpies velles a les carpetes per paquet {#stale}

Amb una carpeta per paquet, cada paquet es compila en una còpia de les seves dependències. Quan Buildroot recompila una
biblioteca, renova la carpeta d'aquesta biblioteca, però tots els paquets que en depenen conserven la còpia **vella**. Al
final Buildroot fusiona totes les carpetes a l'arrel final, per ordre alfabètic, de manera que la còpia vella de l'últim
paquet pot guanyar. Això va passar: SQLite sense FTS5 va arribar en dues versions; i systemd es va recompilar amb suport d'ACL, però la imatge va
agafar la còpia vella que 59 altres paquets encara tenien, de manera que la imatge de prova no tenia ni micròfon ni
càmera.

{{file:scripts/per-package-stale.py}} ho troba. Llegeix la llista de fitxers instal·lats de cada paquet, i per a cada
fitxer que ha instal·lat exactament un paquet, el compara amb la còpia de la carpeta de cadascun dels altres paquets. Un fitxer diferent,
o una cosa d'un altre tipus, és vell. Mostra cada cas i surt amb 1. Amb `--fix` substitueix el fitxer vell pel
fitxer del propietari (com a fitxer nou: les carpetes comparteixen fitxers amb enllaços durs, i escriure a través d'un
canviaria els altres). Mai no escriu a través d'un enllaç que surt de la carpeta. Només comprova la destinació (*target*), perquè només la
destinació arriba a la imatge. Després de `--fix`, executa `make` una altra vegada.

## Espai lliure al disc {#guard}

Una compilació completa fa servir uns 80 GB, i el disc es va omplir una vegada enmig d'una compilació. {{file:scripts/disk-guard.sh}} s'executa
abans de cada `make`:

1. Esborra el que es pot tornar a fer i ja no es fa servir: carpetes de compilació de paquets que ja no hi són o que han canviat de
   versió (trobades amb el `show-info` de Buildroot), imatges velles a `build/` que no són ni la publicada ni
   l'actual, còpies de versions anteriors excepte l'última, còpies web velles excepte les tres últimes, i les
   carpetes de treball d'una conversió de VirtualBox interrompuda.
2. Exigeix espai lliure: `OSYR_MIN_FREE_GB`, 30 GB quan existeix `build/output/build`, 100 GB per a una compilació des de zero.
   Si n'hi ha menys, la compilació no comença i l'script llista els elements més grans.

`make prune` només executa el pas 1.

## La compilació setmanal {#weekly}

*Nou a la v0.72.0: programes del projecte; res de la imatge no en depèn.* Dos programes
s'executen al servidor de compilació, com a unitats d'usuari del compte de compilació (unitats a {{dir:scripts/weekly/}}; res
no les instal·la, `docs/WEEKLY-BUILD.md` diu com activar-les i desactivar-les). No formen part de la imatge. El
disseny és en aquest document; això és el mapa del codi.

- {{file:scripts/weekly-review.py}} s'executa cada dia a les 06:00 (`osyr-weekly-review.timer`). Per a cada paquet de la imatge
  i per a allò que OSYR fixa fora de Buildroot (el mateix Buildroot, el kernel, OSYR Browser, els models) obté
  la versió del `make show-info` de Buildroot en una carpeta de prova, la versió més nova de l'origen i les CVE conegudes,
  i escriu `review.json` i `review.txt` a `~/.local/state/osyr-weekly`. Només llegeix l'arbre. Amb
  `--mail-on-change` només envia un correu quan hi ha alguna cosa nova que requereix atenció.
- {{file:scripts/weekly-build.py}} s'executa els diumenges a les 23:00 (`osyr-weekly-build.timer`). Només aplica ell sol les
  actualitzacions **segures**: una versió de manteniment de Buildroot de la mateixa sèrie l'etiqueta git signada de la qual es verifica amb les claus llistades a
  {{file:scripts/weekly/trusted-signers.txt}} i l'arbre nou de la qual no canvia cap opció, paquet, llicència ni hash en què confiem,
  i un nivell de pedaç del kernel el sha256 del qual ve de la llista signada de kernel.org. Tota la resta només s'informa com a
  «cal una persona». Treballa en una branca `weekly-YYYYMMDD`, compila, arrenca la imatge a QEMU i envia l'informe per correu.
  Si alguna cosa falla, torna a deixar la carpeta a l'últim commit bo. Mai no publica, signa, puja ni fusiona.
- **OSYR Browser** és la tercera classe d'actualització segura: una versió ESR més nova amb el mateix número major, o un
  canvi a `browser-build/`. La feina del diumenge el compila primer, en un contenidor sense root
  ({{file:scripts/weekly/osyr-weekly-browser.service}}), i després confirma la versió nova i els seus SHA-256 a
  `package/osyr-browser/`. Una sèrie major nova, o una versió que no és a `toolchains.lock`, espera una persona. Quan no
  es pot compilar el navegador, la imatge conserva l'anterior i l'informe ho diu.
- {{file:scripts/weekly-guard.py}} és la petita peça que crida la resta del repositori: diu si la compilació setmanal
  té la carpeta de compilació (un bloqueig a la carpeta d'estat, i el fitxer `build/WEEKLY-BUILD-RUNNING`, que es queda quan una
  execució mor). `scripts/publish.sh` el crida per a `img`, `vbox` i `hyperv` ([[updates#publishing]]) i `tests/run.py`
  per a `vm`, `install` i `all` ([[tests-and-bench#qemu]]); tots dos s'aturen amb el motiu quan surt amb 1. La comprovació
  d'arrencada de la mateixa compilació setmanal passa el testimoni de l'execució (`OSYR_WEEKLY_TOKEN`), que la marca porta.

:::why
Una compilació des de zero triga hores i reescriu `build/output`, la carpeta que també fan servir l'script de publicació i les
proves d'imatge. Un bloqueig i una marca visible fan de «ningú més no fa servir la carpeta mentrestant» una regla del codi, no
un costum, i una execució que ha mort deixa la marca, de manera que la carpeta no es fia fins que una persona l'ha mirada.
:::

## post-image.sh i genimage: la imatge {#image}

Al final, Buildroot té el fitxer d'arrel ext4 (`rootfs.ext4`) i executa {{file:board/osyr/post-image.sh}}. Prepara la
partició d'arrencada i després crida l'eina `genimage` de Buildroot amb {{file:board/osyr/genimage.cfg}}:

- La partició d'arrencada conté el GRUB de Buildroot per a UEFI, el kernel `bzImage` i el `grub.cfg` d'OSYR amb `@ROOT@`
  substituït per `PARTUUID=a105a105-02` (la signatura del disc més la partició 2). El `grub.cfg` s'escriu a **dos
  llocs**, `/boot/grub/` per a BIOS i `/EFI/BOOT/` per a UEFI: només amb el de Buildroot, UEFI donava una pantalla negra.
- `genimage.cfg` fa una sola imatge de disc que arrenca tant en BIOS com en UEFI (híbrida): el primer sector de GRUB (només els seus primers 440
  bytes, de manera que no es toquen la signatura del disc ni la taula de particions), després el nucli de GRUB al buit anterior a la primera partició, una partició FAT de 64 MB `OSYR_EFI`
  (tipus 0xEF) a 1 MB, i l'arrel ext4 com a partició 2.

El resultat és `build/output/images/osyr.img`. El que fa `grub.cfg` a l'arrencada és a [[boot-and-slots]]. Publicar la
imatge i signar-la és una altra feina ([[updates]]); també ho és l'aplicació virtual de VirtualBox, que fa `scripts/publish.sh`.

:::why
Tot el que es pot comprovar mentre es compila es comprova allà, i la compilació s'atura. Una imatge que és errònia d'una
manera silenciosa (sense cerca de text complet, sense so, una còpia vella d'una biblioteca) és molt més cara de trobar en un ordinador que de
rebutjar aquí. La majoria de comprovacions de `post-build.sh` porten un comentari amb la fallada que les va causar.
:::
