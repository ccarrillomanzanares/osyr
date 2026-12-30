---
id: when-you-call
title: Què passa quan fas una trucada privada
summary: De «truca l'Ana» a la seva veu: la sala al servidor de trucades, l'enllaç per correu, les claus i el codi de verificació, l'ajudant de mitjans i el repetidor.
commit: be28ecde
---

Aquest recorregut és una **trucada privada 1:1** iniciada amb `osyr call private`, tal com ho fa l'assistent quan dius «truca l'Ana». Una trucada de telèfon ([[glossary#sip|SIP]]) és un camí diferent ([[calls]]). Els nombres de sota són en
l'ordre en què passen les coses; els noms en negreta són els programes que treballen. L'assistent inicia l'ordre, però mai no veu l'enllaç, les claus ni el codi de verificació.

## Demanar i preparar la sala {#setup}

1. **osyr-chat** executa `osyr call private Ana`, i **osyr** arriba a `private_call()` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}. Busca l'Ana als contactes ([[everyday-tools]]); n'hi ha d'haver exactament un.
   `route()` tria un **so de trucada** si l'Ana té una targeta de trucada d'OSYR, o un **correu** a la seva adreça.
2. **La pregunta.** Enviar alguna cosa a una persona és risc `send`, de manera que et pregunta cada vegada, anomenant l'Ana (i l'adreça per al correu). Al xat, l'ordre torna `CONFIRM_REQUIRED` i un testimoni; el xat pregunta i
   torna amb el testimoni només després del teu sí ([[assistant]]). L'enllaç no és mai a la pregunta.
3. **La sala.** `make_room()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}) treu un secret de 32 bytes `s`, en deriva l'id de la sala i un hash d'unió, demana a **call-server.py** un repte de prova de treball, el resol (16 bits a zero) i crida `room.create`. El servidor respon amb un
   `cap` (una capacitat que només té qui crida). L'enllaç és l'adreça de la pàgina més `#v1.` i `s`; la part després de `#` no va mai al servidor.

## Arribar a l'Ana {#reach}

4. **Per correu:** `send_link_mail()` envia la invitació mitjançant l'aplicació de Correu amb l'enllaç a dins (s'apliquen les regles pròpies del Correu). Si la resposta diu que el correu pot haver sortit, la sala es conserva i l'ordre diu que no el tornis a enviar.
   **Per so de trucada:** `ring_seal()` segella el secret amb la clau de la targeta de l'Ana i `box.ring` el deixa a la seva bústia del servidor; **osyr-calld-ring** al seu ordinador, que manté una consulta llarga d'aquella bústia, l'obre i mostra un avís
   (Súper+Alt+A respon, Súper+Alt+H refusa, dins de 40 s). **Per correu a un contacte verificat**, la invitació porta també etiquetes `X-OSYR-Ring`; si l'Ana ha activat el mode toc, el seu **osyr-mail-ring** les comprova i fa sonar igual, després que un `room.peek` mostri que la sala encara espera ([[calls#ring-mode]]).
5. **start_session()** inicia un procés separat, `private._main_session`, i li dona el secret per la seva entrada estàndard (mai als seus arguments). S'obre una finestra per al codi de verificació, i veus «waiting» (esperant) i un avís.
   L'ordre torna; la trucada continua en aquell procés.

## Fer les claus {#keys}

6. L'Ana obre l'enllaç (la pàgina, al seu navegador, o el seu OSYR després d'un so de trucada). **El seu costat (b)** crida `room.join` amb el secret d'unió i envia el **commit** a la clau que revelarà ([[calls#handshake]]).
7. **El teu costat (a)**, a `Peer` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}), fa una consulta llarga a `room.recv`. Respon **hello** amb una clau pública [[glossary#x-wing|X-Wing]] nova. L'Ana l'encapsula i envia **reveal** i **confirm**; tu comproves el commit, desencapsules i envies el teu **confirm**
   (`Caller` i `Guest` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}).
8. Tots dos costats deriven les mateixes claus. El primer esdeveniment és `code`: es trien **quatre imatges** a partir d'un hash de la sala, la teva clau pública i el nonce d'ella. `Session.tell_code()` les mostra en un avís i les diu en veu alta al teu
   ordinador (tret que ho hagis apagat amb `osyr call say-code off`). Si has trucat a una targeta amb una clau provada, les imatges esperen la **prova d'identitat** (`id` i `idok`, 15 s com a màxim); un contacte que has verificat abans obté «verified contact» (contacte verificat) en comptes d'això. Si la trucada acaba abans que s'accepti la prova de l'altre costat, l'avís depèn del motiu: una advertència si la prova és errònia, arriba tard o està mal formada; si no, normalment que la trucada ha acabat abans de comprovar qui era; i l'avís de sempre si penges tu ([[calls#rings]]). Tu i l'Ana us dieu les imatges. Amb una targeta, els dos costats calculen també una **clau de toc del parell** amb el mateix intercanvi; es guarda només per a un contacte verificat i és el que permet a l'ordinador de l'Ana refiar-se d'una invitació posterior per correu ([[calls#ring-mode]]).

## Fer el so {#sound}

9. Després de les claus, `_start_media()` demana al servidor credencials **TURN** de vida curta (`turn.cred`) i inicia **osyr-call-rtc**. Dona a l'ajudant les dues claus de mitjans per la seva entrada estàndard (`give_keys`), després envia `start` amb el rol
   (`offer` per a tu). L'ajudant no veu mai el secret.
10. L'ajudant fa l'oferta [[glossary#webrtc|WebRTC]]; Python la **segella** amb la clau de senyalització i la publica com a blob (`room.send`). El costat de l'Ana respon de la mateixa manera. Segueixen els candidats de xarxa, també segellats. El servidor només veu blobs.
11. WebRTC (**libdatachannel**) troba un camí: directe si pot, pel repetidor si cal. Quan és actiu, l'ajudant diu `connected`.
12. **La guarda.** L'ajudant manté el teu micròfon en silenci fins que ha segellat i enviat fotogrames i n'ha rebut un de l'Ana. Si això no passa dins de 3 segons de `connected`, la trucada s'atura amb `no_frames` (el codi que veus és
    `NOT_PRIVATE`). Després surten els primers fotogrames de veu reals, cadascun segellat
    amb la clau de mitjans i amb farciment fins a una mida fixa. L'esdeveniment `guard` ho diu a Python, que en deixa traça. Un canvi de xarxa fa que tots dos costats provin connexions noves fins a 45 segons abans que la trucada acabi.

## Penjar {#end}

13. `osyr call hangup` (o el costat de l'Ana) l'acaba: `Session.finish` demana al `Peer` que pengi, el qual envia un `bye` segellat, atura l'ajudant i crida `room.end` (el servidor oblida la sala 10 s després i l'enllaç queda gastat); després l'historial rep una línia (`store.add_history`).
    La traça a `tools.log` té el codi del motiu (`ENDED`, `ENDED_OTHER`, `NOT_SECURE`, `NOT_PRIVATE`...), mai un nom ni un enllaç.
