---
id: glossary
title: Glossari
summary: Les paraules que fa servir aquesta guia, cadascuna explicada en una o dues frases, amb el capítol on importa més.
commit: 420e701b
---

Cada terme té la seva pròpia àncora, de manera que un capítol hi pot enllaçar com a `[[glossary#terme]]`. Els termes són en l'ordre alfabètic de l'original en anglès.
Algunes paraules signifiquen dues coses a OSYR (ranura, espai, manifest, token, guarda); les seves entrades diuen totes dues.

### Fitxer .osyr-new {#osyr-new}

Un fitxer que es deixa al costat d'un que la persona ha canviat, quan una actualització també l'ha canviat: la versió de la persona es queda al seu lloc i la
nova espera com a `<fitxer>.osyr-new` perquè la compari. Vegeu [[updates#code]].

### Fusió de comptes {#account-merge}

Portar les persones, contrasenyes i administradors de l'altra ranura del sistema als fitxers de comptes d'aquesta ranura, de manera que totes dues
ranures coneguin les mateixes persones. S'executa abans de qualsevol inici de sessió a la propera arrencada, i abans que una actualització d'imatge escrigui l'altra ranura. Vegeu
[[updates#accounts-merge]].

### Administrador {#administrator}

Una persona que també és al grup `wheel`. Només un administrador afegeix i treu persones, actualitza el sistema i
canvia els models. Vegeu [[people-and-homes#roles]].

### age {#age}

Un format estàndard petit de xifratge de fitxers. La caixa de contrasenyes d'OSYR és un fitxer age segellat amb la contrasenya mestra, de manera que
es pot obrir amb el programa `age` normal en qualsevol ordinador. Vegeu [[everyday-tools#passwords]].

### argon2id {#argon2id}

Una funció que converteix una contrasenya en una clau lentament i amb molta memòria, a propòsit, de manera que provar contrasenyes
costi temps. OSYR la fa servir per a les claus de les carpetes personals i el disc. Vegeu [[people-and-homes#key-file]].

### Torn d'absència {#away-turn}

Una petició feta mentre la persona no era a la finestra del xat (prémer per parlar, el mode de conversa o l'indicador flotant
sobre una altra finestra). En ella, les aplicacions no canvien cap escriptori ni cap focus tret que la persona hagi demanat veure alguna cosa,
i les preguntes van a l'indicador flotant. Vegeu [[voice-anywhere#away]].

### Interjecció d'escolta {#backchannel}

Un so de qui escolta o una paraula de «continua» (`mhm`, `uh huh`, `got it`). En el mode conversa, una frase feta només d'aquestes paraules es deixa passar en silenci, tret que l'assistent acabi de fer una pregunta. Mira [[voice#talk]].

### baresip {#baresip}

Un programa de telèfon SIP petit. Les trucades de telèfon normals d'OSYR (`osyr call` amb un compte de proveïdor) hi passen. Vegeu
[[calls#sip]].

### bash {#bash}

El shell: el programa que llegeix les ordres escrites en un terminal i les executa. Vegeu [[desktop#editkeys]].

### Muntatge bind {#bind-mount}

Fer que la mateixa carpeta aparegui en un segon camí. OSYR ho fa servir per mostrar carpetes guardades a la `/home` xifrada (claus del wifi,
aparellaments Bluetooth) als seus llocs habituals sota `/var`. Vegeu [[boot-and-slots#privstate]].

### La caixa {#box}

El contenidor de cada persona amb Debian a dins, on s'instal·len programes addicionals amb les eines pròpies de Debian, ja que el mateix
OSYR no té gestor de paquets. Vegeu [[the-box]].

### Enganxament delimitat (bracketed paste) {#bracketed-paste}

El terminal marca on comença i on acaba un text enganxat, de manera que un programa el pot distingir del que s'escriu i un salt de línia
a dins no envia ni executa res. Vegeu [[desktop#editkeys]].

### btusb {#btusb}

El controlador del nucli dels adaptadors Bluetooth USB. En un ordinador que se sap que perd l'adaptador després de la suspensió, OSYR el descarrega abans de dormir, el torna a carregar en despertar i el recarrega com a primer pas d'una recuperació. Encara no publicat. Mira [[everyday-tools#bt-recover]].

### Buildroot {#buildroot}

Una eina que compila un kernel de Linux i un conjunt triat de programes en una sola imatge de disc. Tot el sistema d'OSYR es construeix
amb ella. Vegeu [[build-and-image]].

### cage {#cage}

Una pantalla gràfica mínima que mostra un programa a pantalla completa. La pantalla d'inici de sessió s'hi executa a dins. Vegeu
[[login-and-session#terms]].

### Targeta de trucada {#call-card}

Una clau de llarga durada d'un OSYR que un altre OSYR conserva, de manera que tots dos es puguin trucar sense enviar un enllaç cada vegada.
Vegeu [[calls]].

### Capacitat {#capability}

Una cosa que una aplicació Falken pot fer («afegir una nota», «enviar un correu»), declarada amb el seu risc (`read`, `create`,
`modify`, `delete`, `send`, `spend`). L'amfitrió decideix pel risc si es pregunta a la persona. Vegeu
[[falken-apps#capabilities]].

### Codi de verificació {#check-code}

Quatre imatges petites (emojis) que les dues pantalles mostren durant una trucada privada. Si les dues persones veuen les mateixes quatre, ningú
és enmig de la trucada. Vegeu [[calls#handshake]].

### Classificador {#classifier}

El codi que llegeix una ordre de shell que l'assistent vol executar i l'ordena com a `pass` (només llegeix), `confirm` (pregunta a la
persona) o `block` (no s'executa mai). Vegeu [[guards#classifier]].

### Saturació {#clipping}

Trams del micròfon que arriben al topall de l'escala, de manera que el so queda tallat. Quan en són massa, OSYR baixa el guany del micròfon un pas i mesura de nou. Mira [[voice#miclevel]].

### Cohere Transcribe {#cohere-transcribe}

El model de veu a text que fa servir OSYR (Cohere Transcribe 2.0 Nano), executat a l'ordinador pel servidor de llama.cpp `asr-server`. No entén el català. Vegeu [[voice#pieces]].

### Compositor {#compositor}

El programa que col·loca les finestres i dibuixa la pantalla en un escriptori Wayland. A OSYR és sway. Vegeu
[[desktop]].

### Testimoni de confirmació {#confirmation-token}

Un codi curt que una ordre dona amb `CONFIRM_REQUIRED` en lloc de fer una cosa que esborra, substitueix o envia. L'
ordre només s'executa quan es crida de nou amb `--confirm` i aquest testimoni, que el xat afegeix després que la persona digui que sí;
el model mai no el veu. Vegeu [[osyr-cli#confirm]].

### Contenidor {#container}

Un conjunt de programes que veuen la seva pròpia còpia dels fitxers del sistema mentre comparteixen el kernel de l'ordinador. OSYR fa servir
contenidors per a la caixa i per a les sessions de prova del benchmark. Vegeu [[the-box]].

### Context {#context}

Quant de text (comptat en tokens) pot rebre alhora un model de llenguatge: la conversa, les instruccions i les
eines han de cabre-hi totes. Vegeu [[model-server]] i [[assistant#turn]].

### defconfig {#defconfig}

El fitxer d'opcions triades de Buildroot (`configs/osyr_x86_64_defconfig`): l'arquitectura, el kernel, els paquets i
la disposició de la imatge. Vegeu [[build-and-image#defconfig]].

### Escriptori {#desk}

Un dels espais de treball de sway (Super+1 a Super+5), cadascun en una pantalla. `osyr app move` i `osyr app run --desktop` anomenen un escriptori pel seu número, per un altre que ja existeixi o pel nom d'una pantalla. Nou a la v0.72.0. Mira [[the-box]].

### Nota de disc {#disk-note}

Un fitxer petit a `/run/osyr-disks` que el muntador automàtic escriu sobre un llapis o disc que ha obert, de root i un grup, mode 0640, amb un camp `disk`. Nou a la v0.72.0. Mira [[everyday-tools#disk]].

### Dobles {#doubles}

Programes petits que fan servir les proves en lloc dels reals (`iwctl`, `systemctl`, la bateria...) i que responen amb
el mateix format, de manera que el codi es pot provar sense el maquinari. Vegeu [[tests-and-bench#doubles]].

### Embedding {#embedding}

Una llista de números que representa el significat d'un tros de text, de manera que es puguin trobar textos de significat semblant. OSYR
executa un petit model d'embeddings per a la seva cerca de documents. Vegeu [[model-server#others]].

### ESP {#esp}

La partició de sistema EFI: la petita partició FAT, la primera d'un disc instal·lat, que conté GRUB, el seu menú i
`grubenv`. Vegeu [[boot-and-slots#layouts]].

### espeak {#espeak}

Un programa de veu petit, de so robòtic, que es fa servir quan una llengua no té veu Piper i per a la veu ràpida. Vegeu
[[voice#pieces]].

### Arbre extern {#external-tree}

La manera de Buildroot de mantenir els paquets i ajustos propis d'un projecte fora de Buildroot (`BR2_EXTERNAL`). Aquest repositori n'és
un. Vegeu [[build-and-image]].

### Contrasenya de fàbrica {#factory-password}

La contrasenya coneguda `osyr` que la imatge porta per als seus comptes `osyr` i `root`. OSYR demana que es canviï a la
primera arrencada i avisa mentre és vigent. Vegeu [[install-and-first-start#factory]].

### faillock {#faillock}

El mòdul PAM que bloqueja un compte durant una estona després de massa contrasenyes errònies. Vegeu [[login-and-session#pam]].

### Aplicació Falken {#falken-application}

Una de les aplicacions pròpies d'OSYR (Notes, Agenda, Mail, el navegador...). No té pantalla i no pregunta res: només
declara les seves capacitats, i l'amfitrió fa el preguntar, comprovar i mostrar. Falken és un projecte obert separat del qual
OSYR porta una còpia. Vegeu [[falken-apps]].

### Família {#family}

Al benchmark, una situació que l'assistent ha de gestionar, escrita com a fitxer TOML: l'estat inicial, el que diu la persona
(en diverses formulacions i llengües) i el que ha de ser cert després. Vegeu [[tests-and-bench#family]].

### Error de fitxer {#file-error}

El codi de resultat `FILE_ERROR`: un error del sistema operatiu sobre un fitxer o carpeta de la mateixa persona, dit amb paraules clares. Un programa que falta o un fitxer d'OSYR que falta continua sent `INTERNAL_ERROR` (ho decideix `persons_file_error`). Nou a la v0.72.0. Mira [[osyr-cli]].

### Actualització fitxer a fitxer {#file-by-file}

Una actualització d'imatge que construeix el sistema nou a partir dels fitxers que l'ordinador ja té i només baixa els que han
canviat, tot comprovat amb una llista signada. Vegeu [[updates#file-by-file]].

### Indicador flotant {#floating-prompt}

La finestra petita que Súper+A obre sobre qualsevol altra, on la persona escriu a l'assistent i en llegeix les respostes, per a
quan no pot parlar ni sentir. És la conversa mateixa del xat, i la barra mostra `● ASK` mentre és present. Vegeu
[[voice-anywhere#prompt]].

### foot {#foot}

Un programa de terminal. OSYR el fa servir per al seu terminal, per al text de la pantalla d'inici de sessió i per a les vistes de Falken. Vegeu
[[login-and-session#terms]].

### Finestra del davant fixada {#front-window-freeze}

La finestra del davant es llegeix una vegada en començar una petició i es passa a `OSYR_FRONT_WINDOW`, perquè un programa obert mentrestant no es prengui per ella. Nou a la v0.72.0. Mira [[voice-anywhere]].

### fscrypt {#fscrypt}

El xifratge propi del kernel de Linux per a carpetes soltes. La carpeta personal de cada persona és una carpeta fscrypt amb la seva pròpia clau. Vegeu
[[people-and-homes#two-layers]].

### genimage {#genimage}

L'eina que posa les particions construïdes juntes en una sola imatge de disc, seguint `board/osyr/genimage.cfg`. Vegeu
[[build-and-image]].

### GGUF {#gguf}

El format de fitxer dels models de llenguatge que carrega llama-server (fitxers `.gguf`). Vegeu [[model-server]].

### greetd {#greetd}

Un programa petit que executa una pantalla d'inici de sessió i arrenca la sessió de la persona que ha iniciat sessió. La pantalla d'inici de sessió d'OSYR
s'executa sota ell. Vegeu [[when-you-log-in]].

### Greeter (pantalla de benvinguda) {#greeter}

El programa de la pantalla d'inici de sessió mateix, que demana a greetd que faci entrar una persona. El d'OSYR és `osyr-greeter`. Vegeu
[[login-and-session#greeter]].

### GRUB {#grub}

El carregador d'arrencada: el primer programa que l'ordinador executa des del disc. Tria quina ranura del sistema s'arrenca i carrega
el seu kernel. Vegeu [[boot-and-slots#grub]].

### grubenv {#grubenv}

Un fitxer de 1.024 bytes al costat del menú de GRUB on GRUB guarda ajustos entre arrencades. OSYR n'hi guarda dos: `slot`, el
sistema bo, i `try`, un sistema que s'ha d'arrencar una vegada en prova. Vegeu [[boot-and-slots#grub]].

### Guarda {#guard}

Codi fix que el model no es pot saltar. A l'assistent, les guardes decideixen si una crida a una eina s'executa, pregunta a la persona
o es rebutja ([[guards]]). La **guarda del model**, `osyr-llama-guard`, és l'única porta al servidor del model local
([[model-server#guard]]).

### Família reservada (held-out) {#held-out}

Una família del benchmark les converses de la qual no es fan servir mai per entrenar un model (`split = "heldout"`), de manera que una puntuació en ella
mesuri el que el model pot fer, no el que recorda. Vegeu [[tests-and-bench#family]].

### Pista {#hint}

El pas següent suggerit d'una línia a cada resposta d'`osyr`. El model el segueix, de manera que les pistes s'escriuen amb cura. Vegeu
[[osyr-cli#result]].

### Rebuig de salt {#hop-refusal}

La negativa de l'assistent a obrir una aplicació més mentre una altra ja oberta per a aquest missatge no ha fet servir cap de les seves eines. El resultat és `APP_NOT_OPENED`, que anomena l'aplicació oberta. Encara no publicat. Mira [[assistant#hops]].

### Amfitrió (host) {#host}

A Falken, la part del sistema operatiu que arrenca les aplicacions i fa tot el que hi ha al voltant d'una capacitat:
preguntar, comprovar després, registrar, mostrar vistes i desfer. Vegeu [[falken-apps#host]].

### ICE {#ice}

La part de WebRTC que troba un camí de xarxa entre dos ordinadors, provant primer adreces directes i un repetidor en últim lloc.
Vegeu [[calls#who]].

### initramfs {#initramfs}

Un petit primer sistema que moltes versions de Linux arrenquen abans del real, per trobar i desbloquejar el disc. OSYR no en té:
el seu kernel troba la partició d'arrel per si mateix. Vegeu [[boot-and-slots]].

### Disc instal·lat {#installed-disk}

Un ordinador on `osyr-install` ha posat OSYR al seu propi disc, amb dues ranures del sistema i `/home`. Només un disc instal·lat
té actualitzacions d'imatge i carpetes personals xifrades. Compareu [[glossary#stick]]. Vegeu [[install-and-first-start]].

### Codi d'invitació {#invite-code}

Un codi curt, vàlid uns minuts, que deixa que un dispositiu nou s'uneixi a la sincronització d'una persona. Vegeu [[sync-and-sharing#pairing]].

### Fitxer de clau {#key-file}

Un petit fitxer JSON per persona, guardat per root al volum `/home` xifrat, que conté la clau de la carpeta personal de la persona segellada
amb la contrasenya i amb la frase de recuperació. Vegeu [[people-and-homes#key-file]].

### Fragment del kernel {#kernel-fragment}

El fitxer curt `board/osyr/kernel/osyr.fragment` que llista només les opcions del kernel que OSYR canvia, amb un motiu al costat de
cadascuna. Vegeu [[build-and-image#kernel]].

### KVM {#kvm}

El suport del kernel per executar una màquina virtual a gairebé tota velocitat. El QEMU del servidor de compilació no en té, de manera que les proves d'imatge
allà són lentes. Vegeu [[tests-and-bench#qemu]].

### Superfície de capa (layer surface) {#layer-surface}

Una superfície Wayland que no és una finestra normal: un programa la col·loca sobre les finestres o al costat, com una barra o una llista
al mig de la pantalla. Vegeu [[desktop#switcher]].

### Linger {#linger}

Un ajust de systemd que manté en marxa els serveis propis d'una persona després que tanqui la sessió. OSYR el treu a cada arrencada, ja que
mantindria una carpeta personal oberta. Vegeu [[people-and-homes]].

### llama-server {#llama-server}

El programa del projecte llama.cpp que executa un model de llenguatge i respon per HTTP. El model local d'OSYR s'executa
en ell, darrere de la guarda del model. Vegeu [[model-server]].

### Model local {#local-model}

El model de llenguatge que s'executa al processador del mateix ordinador, de manera que res no surt de l'ordinador. L'altra mena de proveïdor
és un de remot. Vegeu [[assistant#providers]].

### logind {#logind}

La part de systemd que sap qui ha iniciat sessió, en quina pantalla, i dona a la persona activa el teclat, el so
i la targeta gràfica.

### LUKS {#luks}

El format estàndard de Linux per a una partició de disc xifrada (OSYR fa servir la versió 2, LUKS2). Un OSYR instal·lat pot posar
`/home` en una, oberta amb la contrasenya d'arrencada o la clau de recuperació. Vegeu [[install-and-first-start#diskcrypt]].

### mako {#mako}

El programa que mostra les notificacions a l'escriptori. Vegeu [[desktop#notify]].

### Manifest {#manifest}

Dues coses a OSYR. El **manifest d'imatge** és el petit fitxer de text signat que descriu una versió publicada (el seu
commit, mides, hashes i data de caducitat); vegeu [[updates#image-trust]]. Un **manifest de Falken** és el fitxer `.json` que
instal·la una aplicació (el seu nom, descripció i ordre); vegeu [[falken-apps#mcp]].

### MCP {#mcp}

Model Context Protocol: una manera estàndard que un programa ofereixi eines a un assistent. Cada aplicació Falken és un
servidor MCP que parla per la seva entrada i sortida estàndard. Vegeu [[falken-apps#mcp]].

### Família només de mesura {#measure-only}

Una família del benchmark que només es fa servir per mesurar, mai per entrenar, digui el que digui qualsevol altre fitxer (les
franceses, catalanes, alemanyes, italianes i portugueses). Sempre és reservada (held-out). Vegeu [[tests-and-bench#family]].

### Ajudant de mitjans {#media-helper}

`osyr-call-rtc`, el programa C++ que porta la veu i el vídeo d'una trucada privada amb WebRTC i segella cada fotograma.
Vegeu [[calls#helper]].

### micpick {#micpick}

El mòdul `micpick.py`: l'únic lloc que decideix de quin micròfon grava cada escolta d'OSYR (l'escollit, si no uns auriculars Bluetooth, si no el predeterminat), fixat durant tota la sessió. Nou a la v0.72.0. Mira [[everyday-tools]].

### MTP {#mtp}

El mode de transferència de fitxers de mòbils i càmeres connectats per cable. OSYR no el suporta: un mòbil en aquest mode no s'obre com a disc, i `osyr disk list` ho diu i apunta a `osyr share` o a un llapis USB. Mira [[everyday-tools#disk]].

### must_change {#must-change}

Una marca al fitxer de clau d'una persona, posada quan un administrador ha triat la contrasenya (`osyr people add`, `osyr people
password`). Al següent inici de sessió la persona ha de triar una contrasenya diferent i rep una frase de recuperació nova; la mateixa
escriptura esborra la marca. Vegeu [[people-and-homes#must-change]].

### nftables {#nftables}

El filtre de paquets de Linux. El tallafocs d'OSYR és un conjunt de regles nftables que deixa sortir tot i entrar només les respostes. Vegeu
[[security-hardening#firewall]].

### OSYR Browser {#osyr-browser}

El navegador web d'OSYR: la seva pròpia compilació del codi de Firefox, inclosa al sistema (app id `osyr-browser`) i
actualitzada només amb una actualització de la imatge. Vegeu [[falken-apps#firefox]] i [[the-box#other-browser]].

### Overlay (superposició) {#overlay}

La carpeta `board/osyr/rootfs-overlay/`: els fitxers propis d'OSYR (scripts, ajustos, unitats, el codi d'`osyr`) copiats tal
com són damunt del sistema construït. Les actualitzacions de codi substitueixen aquests fitxers. Vegeu [[build-and-image#overlay]].

### PAM {#pam}

Pluggable Authentication Modules: la biblioteca de Linux que fan servir els programes d'inici de sessió per comprovar una contrasenya i obrir una sessió,
seguint una llista de passos escrita a `/etc/pam.d/`. Vegeu [[when-you-log-in#pam]].

### PARTUUID {#partuuid}

El nom d'una partició fet de la signatura del disc i el número de la partició. Al kernel se li diu que trobi la seva arrel per aquest nom
(`root=PARTUUID=...-02` per a la ranura A). Vegeu [[boot-and-slots#grub]].

### Persona {#person}

Un compte de l'ordinador al grup `osyr-people`, amb una carpeta personal que només ella pot obrir. Vegeu
[[people-and-homes#roles]].

### Lloc (place) {#place}

El camp del resultat d'una aplicació que diu on és realment la seva finestra (el seu escriptori i la seva pantalla), llegit de l'arbre de sway i mai suposat. Nou a la v0.72.0. Mira [[the-box]].

### Piper {#piper}

Les veus de so natural amb què parla OSYR, executades pel programa sherpa-onnx. Vegeu [[voice#pieces]].

### PipeWire {#pipewire}

El servidor de so: tota gravació i reproducció hi passa. Vegeu [[voice#pieces]].

### PKCS#11 {#pkcs11}

Una interfície estàndard amb què un programa fa servir una clau que en guarda un altre. OSYR Browser s'identifica amb
un certificat personal mitjançant un mòdul PKCS#11 d'OSYR, mentre la clau es queda a la caixa de contrasenyes. Vegeu
[[everyday-tools#passwords]].

### PL1 {#pl1}

El nom que dona Intel al límit de potència sostinguda d'un processador: quants watts pot consumir durant molt de temps. Molts portàtils el porten més baix del que admet el processador; `osyr sys power limit` el pot pujar. Mira [[diagnostics#power-limit]].

### podman {#podman}

El programa que executa contenidors com a la persona, sense root. La caixa el fa servir. Vegeu [[the-box]].

### powercap i RAPL {#powercap}

La interfície del nucli (`/sys/class/powercap`, amb els dominis RAPL d'Intel) per llegir i fixar els límits de potència d'un processador. OSYR només hi escriu el límit a llarg termini; un ordinador sense ella (una màquina virtual, un processador AMD) respon `POWER_LIMIT_UNSUPPORTED`. Mira [[diagnostics#power-limit]].

### Trucada privada {#private-call}

Una trucada entre OSYRs, o amb qualsevol que obri un enllaç en un navegador, sense número de telèfon ni compte. És
xifrada d'extrem a extrem: el servidor de trucades només presenta els dos costats. Vegeu [[calls]].

### Privstate {#privstate}

Les carpetes personals del sistema (claus del wifi, aparellaments Bluetooth, crontabs, el diari, els prompts desats del model) guardades
en un magatzem a la `/home` xifrada i muntades amb bind al seu lloc a cada arrencada. Vegeu [[boot-and-slots#privstate]].

### Informe de problema {#problem-report}

El paquet de registres i resultats de proves que `osyr-diag` empaqueta i, després que la persona digui que sí, envia al receptor del projecte.
Deixa fora claus i contrasenyes del wifi, i de les aplicacions només agafa recomptes, mai una nota ni un
correu. Vegeu [[diagnostics#diag]].

### Cap del prompt {#prompt-head}

El començament del prompt fix del xat, fins a la primera eina d'aplicació, desat com a estat propi (`head-u<uid>-<hash>.bin`) al costat del prompt sencer. Nou a la v0.72.0. Mira [[assistant#saved-states]].

### Protector {#protector}

La clau de la carpeta personal segellada amb un secret (la contrasenya o la frase de recuperació). Un fitxer de clau en conté un de cadascun. Vegeu
[[people-and-homes#key-file]].

### Proveïdor {#provider}

Un servidor que respon les peticions de xat de l'assistent: el model local, o un servidor remot que la persona ha afegit. Vegeu
[[assistant#providers]].

### QEMU {#qemu}

Un programa que simula un ordinador sencer. Les proves d'imatge d'OSYR hi arrenquen la imatge. Vegeu
[[tests-and-bench#qemu]].

### Crida silenciosa {#quiet-call}

Una crida a una eina d'una aplicació que només llegeix i dona la mateixa resposta cada vegada, i no llegeix ni el món obert ni la pantalla. No compta com un canvi, i si es repeteix igual es diu al model «Same as before». Encara no publicat. Mira [[assistant#same-as-before]].

### readline {#readline}

La biblioteca amb què bash i altres programes llegeixen una línia escrita: moure-s'hi, l'historial, desfer. Vegeu
[[desktop#editkeys]].

### Clau de recuperació {#recovery-key}

La segona clau del volum `/home` xifrat, mostrada una vegada per l'instal·lador. Obre el disc a l'arrencada quan la
contrasenya d'arrencada es perd. No és el mateix que la frase de recuperació d'una persona. Vegeu [[install-and-first-start]].

### Frase de recuperació {#recovery-phrase}

Catorze grups de quatre caràcters, mostrats una vegada quan es fa una persona, que obren la carpeta personal de la persona quan la contrasenya
s'oblida. La frase que veu un administrador en afegir o reiniciar una persona és temporal: al primer inici de sessió de la persona
se substitueix per una frase nova pròpia i deixa de funcionar. Vegeu [[people-and-homes#recovery]] i
[[people-and-homes#must-change]].

### Codi de resultat {#result-code}

La paraula estable en anglès amb què respon cada ordre `osyr`, com `OK`, `NET_NO_LINK` o `CONFIRM_REQUIRED`. Els scripts i
el model actuen segons ella, no segons el text. Vegeu [[osyr-cli#result]].

### Tornar enrere (rollback) {#rollback}

Tornar al sistema de l'altra ranura després d'una actualització d'imatge (`osyr update image rollback`), o tornar a posar els
fitxers de l'última actualització de codi (`osyr update code rollback`). Vegeu [[updates#trial]].

### Sense root (rootless) {#rootless}

Es diu dels contenidors que s'executen com a persona normal, no com a root. Necessiten intervals d'ids d'usuari de reserva, guardats a
`/etc/subuid` i `/etc/subgid`. Vegeu [[the-box]].

### Disposició de les pantalles {#screen-layout}

El que OSYR recorda d'un conjunt de pantalles connectades: quines són enceses, el mode, l'escala, la rotació i la posició, i quins
escriptoris són a quina. Es torna a posar en iniciar la sessió i quan s'endolla o es treu una pantalla. Vegeu [[desktop#screens]].

### Segellat {#sealed}

Xifrat de manera que només el posseïdor d'una clau el pugui obrir, i que es noti qualsevol canvi. Els elements de sincronització, la
senyalització de trucades i les claus de les carpetes personals són segellats. Vegeu [[sync-and-sharing#keys]].

### seccomp {#seccomp}

Un filtre del kernel que limita quines crides al sistema pot fer un programa. Les sessions del benchmark i la pantalla d'inici de sessió en fan servir
un. Vegeu [[tests-and-bench#run]].

### Prompt desat {#saved-prompt}

L'estat desat del prompt fix del xat: un fitxer `prefix-u<uid>-<hash>.bin` que llama-server escriu i torna a llegir, perquè una engegada no hagi de llegir tot el prompt una altra vegada. Mira [[model-server#saved-prompts]].

### Segon model {#second-model}

Un model més gran al qual el model local pot lliurar una tasca sencera (l'eina `ask_server`), després que la persona hi estigui d'acord. Vegeu
[[assistant#providers]].

### Context de seguretat {#security-context}

Un protocol de Wayland amb què un compositor com sway marca els programes que es connecten per un sòcol com a
aïllats, i els amaga els protocols que actuen sobre tot l'escriptori (escriure per la persona, copiar la pantalla,
el porta-retalls sense tenir el focus). Els programes de la caixa reben un sòcol així. Vegeu [[the-box#view]].

### Claus de remitent {#sender-keys}

En una trucada de grup, les claus amb què cada membre segella la seva pròpia veu. Canvien quan algú s'uneix o marxa. Vegeu
[[calls#group]].

### setuid {#setuid}

Una marca en un programa que fa que s'executi amb els drets del seu propietari (normalment root) sigui qui sigui qui l'arrenqui; setgid fa el mateix
per al grup. OSYR en manté una llista curta i tancada. Vegeu [[security-hardening#setuid]].

### Codi de configuració {#setup-code}

Un codi d'un sol ús que l'administrador del servidor de sincronització fa per a l'espai d'una persona; el primer dispositiu de la persona s'hi uneix amb ell.
Vegeu [[sync-and-sharing#pairing]].

### SFU {#sfu}

Selective forwarding unit (unitat de reenviament selectiu): un servidor que rep els mitjans segellats de cada membre en una trucada de grup i els passa als
altres, sense cap clau. El d'OSYR és `osyr-sfu`. Vegeu [[calls#group]].

### SIP {#sip}

El protocol estàndard dels proveïdors de telefonia per Internet. Les trucades de telèfon normals d'OSYR el fan servir. Vegeu [[calls#sip]].

### Ordre amb barra (slash command) {#slash-command}

Una línia escrita al xat que comença per `/` (`/update`, `/report`, `/voice`). El xat la gestiona ell mateix, sense el
model. Vegeu [[assistant#slash]].

### Ranura (slot) {#slot}

Normalment, una de les dues còpies del sistema d'un disc instal·lat, A i B: una s'executa, una actualització s'escriu a l'
altra ([[boot-and-slots#slots]]). També es fa servir per a una conversa que llama-server guarda a la memòria ([[model-server]]),
i per a un lloc de clau d'un volum LUKS ([[install-and-first-start]]).

### Espai (space) {#space}

Dues coses a OSYR. La primera paraula després d'`osyr`, un grup d'ordres relacionades com `osyr net` o `osyr people`
([[osyr-cli]]). I el magatzem d'una persona al servidor de sincronització, amb un límit de mida ([[sync-and-sharing#server]]).

### Marca de caducitat (stale mark) {#stale-mark}

El fitxer `/var/lib/osyr/accounts-stale` d'una ranura del sistema: diu que l'altra ranura té comptes més nous, de manera que la propera arrencada
d'aquesta ranura els fusiona primer. Vegeu [[updates#accounts-merge]].

### Contrasenya d'arrencada {#start-up-passphrase}

La contrasenya del volum `/home` xifrat, escrita a cada arrencada d'un disc instal·lat. És el pany de la llar;
cada persona té encara la seva pròpia contrasenya. Vegeu [[install-and-first-start]].

### Llapis USB (stick) {#stick}

OSYR executant-se des del llapis USB on s'ha gravat: un sistema, una persona anomenada `osyr` amb la sessió iniciada automàticament, sense
actualitzacions d'imatge. Compareu [[glossary#installed-disk]]. Vegeu [[boot-and-slots]].

### STUN {#stun}

Un servei petit que diu a un ordinador la seva adreça de xarxa pública, de manera que una trucada pugui provar un camí directe. Vegeu [[calls#who]].

### sudo {#sudo}

El programa que executa una ordre com a root. A OSYR un administrador el fa servir amb la seva pròpia contrasenya; unes quantes ordres exactes poden executar-se sense. Vegeu
[[security-hardening#sudo]].

### sway {#sway}

El programa que dibuixa l'escriptori i les seves finestres (un compositor de Wayland). Vegeu [[desktop]].

### swayidle i swaylock {#swaylock}

swayidle executa ordres després que l'ordinador hagi estat inactiu; swaylock és el bloqueig de pantalla que arrenca. Vegeu
[[login-and-session#lock]].

### Sweep (neteja de claus) {#sweep}

`osyr-homekey sweep`: treu del kernel la clau de la carpeta personal de cada persona que no té la sessió iniciada. Vegeu
[[people-and-homes#sweep]].

### sysctl {#sysctl}

Un ajust del kernel en marxa, com `kernel.kptr_restrict`. OSYR en fixa una llista a cada arrencada. Vegeu
[[security-hardening#sysctl]].

### Torn contaminat {#tainted-turn}

Un torn en què l'assistent ha llegit text que algú altre pot haver escrit (un correu, una pàgina web). En un torn contaminat
algunes accions tornen a preguntar a la persona encara que hagi dit «sempre» abans. Vegeu [[when-you-ask]].

### Fusió a tres bandes {#three-way-merge}

Comparar l'antiga versió lliurada d'un fitxer, la seva versió nova i la còpia del disc, per saber què ha canviat la versió respecte del que
ha canviat la persona. Les actualitzacions de codi i d'imatge ho fan servir per als ajustos. Vegeu [[updates#code]].

### Token {#token}

Dues coses a OSYR. Un tros d'una paraula, la unitat en què un model de llenguatge llegeix i escriu text i en què el seu
context es compta ([[model-server]]). I un testimoni de confirmació ([[glossary#confirmation-token]]).

### Eina, crida a una eina {#tool}

Una eina és alguna cosa que el model pot demanar d'executar: l'ordre `osyr`, el shell, la capacitat d'una aplicació Falken. Una crida a una
eina és la petició del model d'executar-ne una; una guarda decideix si s'executa. Vegeu [[assistant#tools]].

### Traça {#trace}

La línia que cada eina d'OSYR escriu sobre cada execució a `~/.local/state/osyr/tools.log`: què s'ha executat, com ha acabat, quant ha
trigat, mai el que ha escrit la persona. Vegeu [[diagnostics#trace]].

### Prova (trial) {#trial}

La primera arrencada d'una versió nova del sistema instal·lada. Només es conserva si algú inicia la sessió i l'escriptori i el model
funcionen; si no, la propera arrencada torna a la versió anterior. Vegeu [[updates#trial]].

### TURN {#turn-relay}

Un repetidor d'últim recurs que passa els mitjans segellats d'una trucada quan els dos costats no es poden arribar directament. Vegeu
[[calls#turn]].

### Torn (turn) {#turn}

Tot des d'una pregunta de la persona fins a la resposta final de l'assistent, amb totes les crides a eines pel mig. Vegeu
[[assistant#turn]].

### tty1 {#tty1}

La primera consola de text de l'ordinador. A OSYR l'inici de sessió es mostra allà, fins i tot quan la imatge és gràfica. Vegeu
[[login-and-session#terms]].

### uaccess {#uaccess}

Una etiqueta en un dispositiu (so, càmera, gràfics) que dona accés només a la persona la sessió de la qual és activa a la
pantalla. Vegeu [[security-hardening#devices]].

### Variant {#variant}

Una conversa concreta treta d'una família del benchmark. La variant *n* és sempre el mateix sorteig, de manera que dos models es
comparen amb les mateixes converses. Vegeu [[tests-and-bench#family]].

### Verificador {#verifier}

`bench/verify.py`, que jutja una conversa del benchmark a partir de l'estat de la màquina abans i després i de la conversa desada,
mai pel que l'assistent afirma. Vegeu [[tests-and-bench#verify]].

### Vector de versions {#version-vector}

Una petita taula «dispositiu: quants canvis ha fet», guardada amb cada element sincronitzat per saber quina de dues versions és més nova
o si estan en conflicte. Vegeu [[sync-and-sharing#cycle]].

### Vista {#view}

Una finestra que mostra el document o la llista d'una aplicació Falken a la persona i s'actualitza sola; l'assistent només rep
un resum curt. Vegeu [[falken-apps#views]].

### Wayland {#wayland}

El protocol entre els programes i la pantalla a l'escriptori d'OSYR. Vegeu [[desktop]].

### WebRTC {#webrtc}

La manera estàndard que els navegadors envien veu i vídeo directament entre dos ordinadors. Les trucades privades d'OSYR el fan servir. Vegeu
[[calls#who]].

### Finestra de davant {#window-in-front}

La finestra que la persona tenia al davant quan va començar una petició, registrada pel xat a partir dels esdeveniments de focus
propis de sway, mai anomenada pel model. L'eina `front` només llegeix aquesta. Vegeu [[voice-anywhere#front]].

### WirePlumber {#wireplumber}

El programa que tria els dispositius de so i guarda els seus volums per a PipeWire. Arrenca amb el gestor de la persona; OSYR arregla la seva carpeta d'estat en iniciar sessió, i un guió de WirePlumber manté la caixa lluny del micròfon. Mira [[login-and-session#user-units]].

### X-Wing {#x-wing}

Un intercanvi de claus que combina el X25519 clàssic amb el ML-KEM-768 postquàntic, de manera que el trànsit gravat continuï sent segur
fins i tot davant d'un futur ordinador quàntic. Les trucades privades i l'aparellament de sincronització el fan servir. Vegeu [[calls#handshake]].

### Zona {#zone}

A les guardes, la mena de lloc en què és un camí (per exemple un lloc amagat, un fitxer d'inici de sessió, un fitxer del sistema), que decideix
si l'assistent el pot llegir o escriure. Vegeu [[guards#zones]].

### zram {#zram}

Espai d'intercanvi que viu a la memòria, comprimit, de manera que un ordinador sense partició d'intercanvi pugui espremer la memòria poc usada
en lloc de bloquejar-se. Vegeu [[boot-and-slots#zram]].
