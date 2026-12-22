---
id: sync-and-sharing
title: Sincronització entre dispositius i compartició de fitxers
short: Sincronització i compartir
summary: La sincronització xifrada dels dispositius d'una persona mitjançant el servidor de sincronització, i l'enviament de fitxers a un mòbil de la xarxa de casa.
commit: 2e7aa764
---

## Per què existeix aquesta peça {#why}

Aquí hi viuen dues necessitats diferents amb una cosa en comú: les dades surten de l'ordinador, i per això el codi vigila qui les pot llegir.

- **Sincronització.** Una persona pot tenir un ordinador i un mòbil (o dos ordinadors). Vol les mateixes notes, documents, esdeveniments del calendari, converses
  i records de l'assistent en tots, sense lliurar-los a cap empresa. OSYR manté les dades **segellades al dispositiu**
  i fa servir un servidor petit només com a bústia d'elements segellats.
- **Compartició.** La persona vol posar una foto al mòbil, o agafar-ne una, sense cable, sense compte al núvol i sense cap aplicació al mòbil.
  `osyr share` serveix els fitxers durant uns minuts a la wifi de casa i mostra un codi QR.

Les dues són ordres de la persona. L'assistent no pot executar `osyr sync`, i `osyr share` ho pregunta a la persona cada vegada.

## Sincronització: la idea {#sync}

La regla és que **el servidor no pot llegir res**. Cada element (una nota, un esdeveniment del calendari, una conversa) es segella amb AES-256-GCM
al dispositiu abans de sortir-ne, amb una clau que el servidor mai no rep. El que el servidor guarda és una llista de blocs opacs amb noms
d'aspecte aleatori i un comptador. El protocol complet és a `docs/SYNC-PROTOCOL.md`; aquesta secció segueix el codi.

El paquet {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/}} té aquestes parts:

| Fitxer | Funció |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/cli.py}} | les ordres `osyr sync on`, `add`, `join`, `now`, `devices`, `forget`, `off` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/keys.py}} | les claus, els noms dels elements, el segellat, l'aparellament i la rotació de claus |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/crypto.py}} | AES-256-GCM, X25519 i HKDF, cridats des de `libcrypto` d'OpenSSL mitjançant `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/xwing.py}} | l'intercanvi de claus postquàntic (X-Wing), compartit amb les trucades privades ([[calls]]) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py}} | un cicle de sincronització: què enviar, què agafar, què fer davant d'un conflicte |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/sources.py}} | els tipus de dades que se sincronitzen, i com es llegeix i s'escriu cadascun |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/state.py}} | el que aquest dispositiu recorda entre cicles |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/client.py}} | el client HTTP del servidor (només biblioteca estàndard; https, excepte `127.0.0.1` en les proves; sense redireccions) |

### Què se sincronitza {#sources}

`sources.py` té una font per a cada tipus:

| Tipus | On viu | Identificador de l'element |
| --- | --- | --- |
| note | `~/Notes/*.md` | el nom del fitxer |
| doc | `~/Documents`: `.odt .ods .odp .pdf .md .txt` | la ruta de dins |
| event | `~/Calendar/agenda.ics`, un element per esdeveniment | l'UID de l'esdeveniment |
| chat | `~/.local/share/osyr/chats/*.json` | el nom del fitxer |
| memory | `~/.local/share/osyr/memory.json`, un element per nota | un hash del text |

El que arriba d'un altre dispositiu es comprova com qualsevol entrada de fora: mai no se segueix un enllaç (`O_NOFOLLOW`), les rutes es queden dins de
la carpeta de la font, les carpetes amagades (`.versions`, `.trash`) s'ometen, i un fitxer de més de `MAX_CONTENT` (47 MiB) no se sincronitza. Les escriptures són atòmiques.
Una nota sobreescrita des d'un altre dispositiu conserva la versió anterior a `.versions`, i una nota esborrada des d'un altre dispositiu va a `.trash`.

### Claus i segellat {#keys}

El primer dispositiu fa una clau aleatòria `K` (època 1) i una clau de noms (`SyncKeys.new`). El nom d'un element al servidor és
`HMAC(name_key, kind + NUL + id)` tallat a 32 caràcters hexadecimals (`item_name`), de manera que el servidor no veu ni el tipus ni el nom. Un element és
`OSY1 || epoch || AES-256-GCM(...)`, lligat al seu nom (`seal_item`), de manera que el servidor no pot canviar un element per un altre.
Les claus i la identitat del dispositiu es guarden a `~/.local/share/osyr/sync/keys.json` (mode 0600 en una carpeta 0700; es refusa si està oberta als altres).

### Afegir un dispositiu: l'aparellament {#pairing}

Un dispositiu nou necessita `K`, i l'ha de rebre d'una manera que el servidor no pugui manipular. Els passos, tal com els fan `add` i `join` a `sync/cli.py`:

1. Al primer dispositiu la persona executa `osyr sync add`. El servidor dona un **codi d'invitació** curt (8 lletres, vàlid 10 minuts). Es mostra
   a la pantalla, amb un codi QR si existeix `qrencode`.
2. Al dispositiu nou la persona executa `osyr sync join <server>` i escriu el codi (el codi es demana, no es dona a la línia d'ordres: altres
   usuaris poden llegir les línies d'ordres).
3. El dispositiu nou primer publica un **compromís** amb les seves claus i el seu identificador (`commit`, ranura `b_commit`). Només llavors qui convida publica un
   parell de claus fet només per a aquest aparellament, i el dispositiu nou publica les seves claus. Comprometre's primer impedeix que el servidor triï claus a mida.
4. Les dues pantalles mostren **6 dígits** calculats a partir de les dues claus i els dos identificadors (`check_digits`). La persona diu que sí al primer dispositiu només si
   el segon mostra els mateixos dígits.
5. El primer dispositiu segella `K` per al nou (`wrap_for_pairing`) amb una clau feta a partir d'un intercanvi **X-Wing** amb la clau [[glossary#x-wing|X-Wing]] del dispositiu nou i d'un
   intercanvi X25519 entre la clau d'aparellament i la clau X25519 del dispositiu nou, de manera que un
   servidor que guardi avui l'embolcall no el pot obrir ni amb un ordinador quàntic en el futur. Després confirma el dispositiu i l'afegeix a la llista segellada
   `devices`.

Si s'atura de qualsevol altra manera (un no, un temps esgotat), el servidor oblida el dispositiu que s'havia inscrit amb el codi. El primer dispositiu de tots es fa amb un **codi de configuració** que
fa l'administrador del servidor (`sync-server.py add-space`).

### Un cicle de sincronització {#cycle}

`osyr sync now` és el que executa {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.service}}, iniciat per
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.timer}}. El temporitzador està **apagat per defecte**: les ordres diuen a la persona que executi
`systemctl --user enable --now osyr-sync.timer`. Quan és actiu, s'executa dos minuts després de l'arrencada i després 5 minuts després que acabi cada execució (`OnUnitInactiveSec=5min`), amb prioritat baixa (`Nice=10`, E/S inactiva).
El servei no fa res si no existeix `~/.local/share/osyr/sync/keys.json`.

El motor ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py#Engine}}, mètode `cycle`) fa dues fases:

- **Pujada.** Cada font s'escaneja. Un element el contingut del qual difereix de l'últim sincronitzat es segella i s'envia amb el comptador següent d'aquest dispositiu al seu
  **vector de versions** (una taula petita «dispositiu -> quants canvis ha fet», que diu quina de dues versions és la més nova). La pujada diu quina versió espera (`If-Seq`); un 409
  vol dir que algú altre ha escrit primer, i les dues es fusionen.
- **Baixada.** Es baixen i s'obren els canvis del servidor des de l'últim número de seqüència vist. Una versió més antiga que la coneguda s'ignora (una repetició);
  una de més nova s'escriu en local si la local no ha canviat des de l'última sincronització; si no, és un **conflicte**.

La regla per als conflictes és que **no es perd res**. Una nota, un document o una conversa conserva la versió local i escriu l'altra al costat com
`<name> (from <device>).<ext>`, i l'assistent n'és informat al torn següent. Per als esdeveniments del calendari guanya l'hora més tardana i l'altre va a `.versions` de l'Agenda;
les notes de memòria conserven totes dues. Una edició sempre guanya a una supressió, i les supressions viatgen com a petites marques de supressió segellades.

### Oblidar un dispositiu {#forget}

`osyr sync forget <name>` és per a un dispositiu perdut o regalat. A partir d'aleshores el servidor el refusa, i el dispositiu on s'executa **rota la clau**: una `K` nova a
època+1 s'embolcalla per a cada dispositiu que resta (`wrap_rotation`), i els elements es tornen a segellar amb ella (`start_reseal`), de manera que el dispositiu oblidat no pugui llegir el que
s'escrigui després. Els altres dispositius agafen la clau nova en la propera sincronització. Les dades que ja tenia, és clar, continuen sent-hi.

### Qui ho pot executar {#only-person}

Les ordres són de la persona. `run` a `sync/cli.py` refusa amb `USER_ONLY` quan es crida amb `--json` o des de dins d'una sessió de xat (`OSYR_CHAT_SESSION`),
i les que canvien qui hi és refusen sense terminal. També refusa executar-se com a root (`NOT_AS_ROOT`).

## El servidor de sincronització {#server}

{{file:scripts/sync-server.py}} és un servidor de Python de biblioteca estàndard (HTTP i SQLite) que «guarda els elements xifrats dels dispositius OSYR d'una persona; no els pot llegir». Escolta
darrere d'Apache, sota `/osyr-sync/v1/`. Els seus recursos, a `route`: `enroll`, `invite`, `changes`, `devices`, `pairing/<slot>`, `items/<name>`, `keys/<device>`.

- Un **espai** és l'emmagatzematge d'una persona, amb un límit de mida (`DEFAULT_QUOTA`, 2 GiB). L'administrador en fa un al servidor amb `add-space`, que imprimeix el codi de configuració una sola vegada; `list-spaces` i `remove-space` són les altres
  dues ordres d'administració, que s'executen al servidor, mai per HTTP.
- Els testimonis (tokens), els codis de configuració i els codis d'invitació només es guarden com a hashes SHA-256. Els codis de configuració duren 7 dies (`SETUP_TTL`), els d'invitació 10 minuts (`INVITE_TTL`).
- Els codis equivocats tenen un límit de freqüència per adreça (`WRONG_PER_ADDRESS`) i en total (`WRONG_ALL`). Un element fa com a màxim 64 MiB (`MAX_ITEM`).
- El codi d'aparellament viatja en una capçalera (`X-Pair-Code`), no a l'URL, perquè els URL acaben als registres del servidor web. Els noms, els testimonis i les adreces no es registren.
- Un cos JSON es descodifica com a UTF-8 estricte; un que no ho és, o que nia més endins del que Python pot analitzar, és un `400`.

## `filekey.py`: secrets en repòs al mòbil {#filekey}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/filekey.py}} és un ajudant petit per a l'aplicació del mòbil. A l'ordinador, els fitxers secrets de les trucades i de la sincronització són fitxers normals amb mode 0600 en carpetes 0700, protegits pel
xifratge del disc. L'aplicació Android hi afegeix una capa: dona a cada programa de Python una clau (guardada al seu torn per l'«keystore» d'Android) per l'entrada estàndard, i `set_key` fa que
els qui escriuen fitxers secrets els segellin com a `MAGIC || nonce || AES-256-GCM(...)`, amb el nom del fitxer a les dades autenticades perquè un fitxer segellat no es pugui posar al lloc d'un altre. Sense clau
(l'ordinador), `seal` i `open` no fan res i cada fitxer és byte per byte com abans. Quan un fitxer existeix però no es pot obrir, els lectors llancen `Locked` i mai ho tracten com a «encara no hi ha fitxer», de manera que mai es fa per error una identitat de trucada nova ni unes claus de sincronització noves
damunt d'un fitxer bo.

## Compartir fitxers amb un mòbil {#share}

`osyr share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py}}) té tres formes:

| Ordre | Què fa |
| --- | --- |
| `osyr share <files...> [--minutes N]` | serveix els fitxers; el mòbil escaneja un codi QR i els baixa (diversos fitxers: un sol zip) |
| `osyr share receive [--minutes N]` | el mòbil obre una pàgina, tria fitxers i els envia; arriben a `~/Downloads/phone` |
| `osyr share stop` | acaba el que s'està compartint |

Per defecte són 10 minuts (`DEFAULT_MINUTES`), com a màxim 60. Per què HTTP simple i no HTTPS: un mòbil mostra un avís espantós per a un certificat autosignat (ensenyant la gent a passar-hi per damunt), i no
existeix cap certificat públic per a una adreça de la xarxa de casa. La capçalera de `share.py` enumera què el fa segur igualment.

### Els passos {#share-steps}

1. **On sóc?** `lan.current()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lan.py}}) troba la xarxa de casa: una interfície física (wifi o cable, mai una VPN, un pont de contenidors ni el loopback) amb una adreça IPv4 privada
   (10/8, 172.16/12, 192.168/16) en una subxarxa no més gran que una /16. Una adreça pública es refusa.
2. **Preguntar a la persona.** `start` fa una pregunta que anomena la xarxa (el nom de la wifi o «el cable») i cada fitxer, amb un testimoni de confirmació. Al xat aquesta és la pregunta pròpia de l'ordre
   (`CONFIRM_REQUIRED`), mai es respon amb «sempre». Els fitxers que són secrets (`zones.hidden`: contrasenyes, claus) es refusen.
3. **Obrir els fitxers una sola vegada**, després del sí (`Share`), i fer un **testimoni aleatori de 128 bits** (`secrets.token_urlsafe(16)`) que va a l'adreça: `http://<address>:<port>/<token>/`. L'adreça mai no es tradueix en una ruta.
4. **Escoltar** només a l'adreça de la xarxa de casa, en un port aleatori (`Server`).
5. **Obrir el tallafoc per a aquest port** amb `osyr-share-port` (més avall).
6. **Mostrar el codi QR** en una finestra (`window_qr`) o al terminal; l'adreça es passa per un fitxer o una canonada, mai per una línia d'ordres.
7. **Servir** fins a la baixada, el límit de temps, Ctrl+C o `osyr share stop`; després es tanquen el port, la finestra i els fitxers. Només es responen les adreces de la subxarxa de casa (`allowed`); un testimoni equivocat compta, i després de `BAD_MAX` (50) peticions equivocades s'atura
   (`PROBED`).

Rebre només escriu a `~/Downloads/phone` amb un nom netejat que mai no substitueix un fitxer, amb límits: 4 GiB per fitxer, 8 GiB en total, 500 fitxers, i sempre es deixa lliure `RECEIVE_KEEP_FREE` (1 GiB) al disc.
El registre de l'eina guarda recomptes, mides i durades, mai noms, adreces ni el testimoni.

### Obrir un sol port del tallafoc {#share-port}

El tallafoc normalment refusa tot el que entra ([[security-hardening]]). Una compartició necessita un port obert a la subxarxa de casa. Això necessita root, i la persona no ha de necessitar una contrasenya per a cada compartició, així que:

- {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-share}} deixa que els membres d'`osyr-people` executin `/usr/lib/osyr/osyr-share-port open *` i `close *` sense contrasenya, i res més. El seu nom s'ordena després de `wheel` expressament: sudo fa servir l'última regla que coincideix.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-share-port}} s'executa com a root i ho comprova tot ell mateix: el port és 1024-65535, els minuts 1-60; calcula la subxarxa ell mateix (mai la pren de qui el crida);
  només obre un port si un procés `osyr share` de la persona que ha executat sudo (`SUDO_UID`) hi **està escoltant en aquell moment** a l'adreça de casa (llegeix `/proc/net/tcp` i després quin procés té aquest socket);
  i mai més de `MAX_OPEN` (2) ports alhora. Així cap altre programa no el pot fer servir per obrir el tallafoc.
- El port entra al conjunt [[glossary#nftables|nftables]] `share4` de la taula `inet osyr` **amb un temps límit** (els minuts més un). Si `osyr share` es mata, el kernel tanca el port quan s'acaba el temps. Tornar a carregar el tallafoc buida el conjunt.
  Tancar no necessita comprovacions, ja que només treu accés.

## El que això no fa {#limits}

- La sincronització amaga el **contingut**, no **que sincronitzes**: el servidor veu quants elements hi ha, les mides, quan canvien i des de quina adreça. Els noms dels elements són amagats.
- Un dispositiu que es va sincronitzar i després s'ha oblidat conserva el que ja tenia.
- Una compartició fa servir HTTP simple a la xarxa de casa: algú de la mateixa wifi que pugui observar el trànsit podria veure el fitxer durant la baixada. El testimoni, la baixada única i el límit de temps curt limiten el que podria fer.
- OSYR no sap quina wifi és la teva: ho pregunta cada vegada.
