---
id: when-you-log-in
title: Què passa quan escrius la contrasenya a la pantalla d'inici de sessió
summary: Pas a pas de la llista de noms al teu escriptori: osyr-getty, greetd, la pantalla dibuixada en un terminal, les comprovacions de PAM, la clau de la teva carpeta personal que va al kernel, i osyr-session que inicia sway.
commit: acdc79aa
---

Aquest recorregut és l'inici de sessió de cada dia en un OSYR **instal·lat**: l'ordinador ha arrencat, el volum `/home` xifrat
és obert, i la pantalla d'inici de sessió mostra les persones de l'ordinador. (Al llapis USB no hi ha contrasenya: la seva única
persona entra automàticament, pas 1 de sota.) Els noms en negreta són els programes que actuen a cada pas.

## Abans que toquis cap tecla {#before}

1. **osyr-getty** s'executa a la primera consola, [[glossary#tty1|tty1]], en lloc de l'`agetty` habitual
   (`getty@tty1.service.d/autologin.conf` l'inicia). Decideix com entren les persones: al llapis USB, un inici de sessió automàtic com a
   `osyr`; en un disc instal·lat, sempre una contrasenya. Vegeu {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}.
2. Espera una targeta gràfica real, fins a 45 segons (`gpu_ready`): en un ordinador lent la targeta pot aparèixer després que
   l'inici de sessió hagi començat.
3. Executa `osyr-homekey sweep`, que treu del kernel la clau de cada persona que no ha iniciat sessió, i
   s'assegura que cada carpeta personal tingui mode 0700 (`close_home`). Res d'això no llegeix dins d'una carpeta personal.
4. Escriu la llista de persones a `/run/osyr/login-users`, llegida només de `/etc/passwd` i `/etc/group`, i inicia
   **greetd** amb {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.
5. [[glossary#greetd|greetd]] inicia la pantalla, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}, com a compte
   `osyr-greeter`: un compte sense contrasenya, sense carpeta personal i sense accés a la xarxa. La pantalla primer posa un filtre a les seves
   pròpies crides de sistema (`restrict_sockets` a `login.py`), després inicia **cage** (una pantalla gràfica d'una sola finestra) amb el
   terminal **foot** a pantalla completa, i dibuixa la pantalla d'inici de sessió a dins: el logotip, el rellotge, la llista de noms. Els seus
   colors, llengua i teclat vénen de `/var/lib/osyr/login-look.conf`, una còpia que va escriure l'última sessió; la pantalla
   no llegeix mai la carpeta personal de ningú. La llista de noms es torna a llegir cada 2 segons, així que una persona afegida o treta entretant apareix a l'instant ([[login-and-session#greeter]]).
6. La pantalla toca un fitxer «ready» cada 5 segons. **osyr-getty** el vigila: si la pantalla no apareix
   en 3 minuts, o deixa de respondre durant 60 segons, atura greetd i dona l'inici de sessió de text simple. Sempre
   hi ha una manera d'entrar.

## Tries el teu nom i escrius la contrasenya {#type}

7. Tries el teu nom amb les fletxes o Tab i prems Intro (amb una sola persona, la pantalla va directament a la
   contrasenya). Cada caràcter es mostra com un asterisc.
8. Quan prems Intro, la pantalla crida `login()` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#login}}.
   Parla amb greetd per un socket local amb missatges JSON petits: `create_session` amb el teu nom, i després, quan greetd
   demana el secret, `post_auth_message_response` amb la teva contrasenya. La pantalla oblida la contrasenya just després.

## Les comprovacions: PAM {#pam}

greetd passa la contrasenya a [[glossary#pam|PAM]], la biblioteca de Linux que executa les comprovacions llistades a
{{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}}. El `login` de la consola fa servir la mateixa llista.

9. **auth**, en ordre:
   - `pam_faillock.so preauth`: aquest compte està bloquejat per massa contrasenyes equivocades? Si és així,
     **osyr-login-locked** imprimeix el motiu a la teva llengua i l'inici de sessió s'atura. Els límits són a
     {{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}}: 10 contrasenyes equivocades en 15 minuts bloquegen el
     compte durant 5 minuts.
   - `pam_unix.so` compara la contrasenya amb `/etc/shadow`. Una d'equivocada es compta (`pam_faillock.so authfail`) i
     greetd respon `auth_error`. La pantalla ho diu i, després de la tercera contrasenya equivocada, espera abans del proper intent
     (`backoff` a `login.py`: 5, 10, 15 ... fins a 30 segons).
   - `pam_faillock.so authsucc` esborra el recompte.
   - `pam_osyr_home.so stash` guarda una còpia de la contrasenya a la memòria de PAM per al pas 13
     (`pam_sm_authenticate` a {{file:package/osyr-pam-home/src/pam_osyr_home.c}}). La còpia s'esborra per tots els camins.
10. **account**: el compte no és bloquejat ni caducat; ets membre d'`osyr-people` (un compte de sistema no obté mai
    un escriptori); i `pam_osyr_home.so check` executa `osyr-homekey check`, que mira el teu [[glossary#key-file|fitxer de clau]]
    ([[people-and-homes#key-file]]). Un fitxer de clau que falta o és malmès no atura aquí l'inici de sessió: la teva sessió
    s'obrirà bloquejada, i ho dirà (pas 13).
11. La pantalla demana a greetd que faci `start_session` amb l'ordre `/usr/bin/osyr-session --login`, escriu el seu fitxer
    «session» (de manera que osyr-getty deixa de vigilar-la), diu que s'està iniciant i acaba.

## La teva carpeta personal s'obre {#open}

12. greetd obre ara la sessió. S'executen els passos de **session** de PAM: límits, entorn, la teva llengua de
    `/etc/locale.conf`, i després `pam_systemd.so`, que registra la sessió a [[glossary#logind|logind]] (la part de systemd que
    sap qui ha iniciat sessió on) i fa la teva carpeta d'execució `/run/user/<uid>`.
    També arrenca el teu propi gestor de serveis (`systemd --user`), que llegeix la seva llista de serveis ara, amb la
    teva carpeta personal encara tancada: el que hi has activat encara no es veu (el pas 14 ho compensa).
13. Finalment, `pam_osyr_home.so open` executa **osyr-homekey open** i escriu la contrasenya guardada a la seva entrada estàndard. A
    `cmd_open` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_open}}) l'ajudant:
    - torna a comprovar el compte;
    - desfà el segell de la clau de la teva carpeta personal amb la contrasenya ([[glossary#argon2id|argon2id]], després ChaCha20-Poly1305: uns 2 segons expressament);
    - comprova que l'identificador de la clau coincideix amb el teu fitxer de clau i amb la política de xifratge pròpia de la teva carpeta personal (`give_key`);
    - afegeix la clau al kernel. A partir d'aquest moment es poden llegir els fitxers de `/home/<you>`.

    Si alguna d'aquestes coses falla, la sessió s'obre igualment, però amb `OSYR_HOME_LOCKED=1`, i el pas 14 mostra un avís en lloc
    del teu escriptori.

## El teu escriptori s'inicia {#desktop}

14. **osyr-session --login** s'executa des de `/usr`, no des de la teva carpeta personal
    ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}}). Amb una carpeta personal bloquejada mostra «your home could not be
    opened» (la teva carpeta personal no s'ha pogut obrir), espera Intro i acaba la sessió. Si un administrador ha fixat la teva contrasenya (`OSYR_MUST_CHANGE=1`), primer
    et demana una de nova, no la mateixa, i després et mostra la teva pròpia [[glossary#recovery-phrase|frase de recuperació]] nova, que escrius de nou
    en part (`forced_change_main`, [[people-and-homes#must-change]]); a partir d'aleshores la contrasenya i la
    frase de l'administrador ja no obren la teva carpeta personal (la clau mateixa de la carpeta personal continua sent la mateixa: [[people-and-homes#limits]]). Si encara s'ha de fer una frase d'un primer inici de sessió tallat, només demana
    això. Després inicia el teu shell d'inici de sessió.
    Abans, en segon pla, **osyr-user-units** fa que el teu gestor de serveis torni a llegir la seva llista, ara que la
    teva carpeta personal és oberta, i arrenqui el que has activat i mai no ha arrencat: els teus serveis i
    temporitzadors, `osyr schedule`, l'escolta de trucades si l'has engegada (`to_start` a
    {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#to_start}}, [[login-and-session#user-units]]).
    També crea la carpeta on WirePlumber desa els teus volums i dispositius de so, i reinicia WirePlumber una vegada
    si ha fallat en aquesta carpeta perquè ha arrencat abans que la teva carpeta personal fos oberta
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#wireplumber_state}}).
15. El teu shell llegeix `~/.bash_profile` (inclòs a {{file:board/osyr/rootfs-overlay/usr/share/osyr/skel/.bash_profile}}),
    que, a tty1, torna a iniciar `osyr-session`, aquesta vegada per a l'escriptori. Llegeix la teva llengua, actualitza els teus fitxers
    de shell (`osyr-skel-sync`), copia el teu aspecte a la pantalla d'inici de sessió en segon pla (`osyr-login-sync`), espera la
    targeta gràfica, tria un renderitzador, i inicia **sway** amb {{file:board/osyr/rootfs-overlay/etc/sway/config}},
    amb la seva sortida desada en un registre que no pot créixer sense límit (`osyr-logcap`, [[login-and-session#logcap]]).
16. [[glossary#sway|sway]] inicia la barra, les notificacions, el vigilant del porta-retalls, el servei que recorda la disposició de les pantalles ([[desktop#screens]]), el que torna a obrir les finestres de la teva última sessió (`osyr ui restore watch`, [[desktop#restore]]), el commutador de finestres d'Alt+Tab (`osyr-switcher`, [[desktop#switcher]]) i la barra de pestanyes del navegador (`osyr-tabbar`, [[falken-apps#tabbar]]), mostra un avís si l'altre navegador no s'ha pogut mantenir al dia ([[the-box#other-browser]]), i obre `osyr-console` a la primera àrea de treball:
    les preguntes de la primera arrencada si és el teu primer inici de sessió, i després l'assistent ([[desktop]], [[assistant]]).

## Quan tanques la sessió {#logout}

17. Prems Súper+Maj+E (o escrius `osyr-logout` al llançador). **osyr-logout**
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py}}) llista les teves finestres obertes, ja que la feina sense desar
    es perd, amb «Cancel» primer. Quan tries «Log out», escriu una marca a `$XDG_RUNTIME_DIR/osyr/`, perquè les finestres que es tanquin a partir d'aleshores no s'anotin com a tancades; després tanca en ordre l'altre navegador, Firefox, si és obert, perquè les seves finestres puguin tornar la propera vegada (com a màxim 15 segons, [[the-box#other-browser-quit]]), i diu a sway que surti.
18. sway acaba. **osyr-session** troba la marca i surt en lloc de deixar un shell a tty1 (només es deixa un shell
    quan sway no ha pogut iniciar-se, o després de qualsevol fallada al llapis USB; en un ordinador instal·lat un escriptori que
    cau acaba la sessió de la mateixa manera). Es va iniciar amb `exec`, de manera que el teu inici de sessió acaba amb ell. Després
    `pam_osyr_home.so` executa **osyr-homekey close**, Si no tens cap altra sessió oberta, demana als teus programes restants
    que acabin, els dona fins a 5 segons, mata el que quedi i treu la teva clau del kernel: la teva carpeta personal queda bloquejada
    abans que el programa d'inici de sessió s'acabi ([[people-and-homes#sweep]]). greetd torna a mostrar la pantalla d'inici de sessió, i osyr-getty torna a executar la neteja, per si hi havia quedat res.
    Vegeu [[login-and-session#logout]].

:::why
Cada programa d'aquí fa una feina petita i guarda tan poc com pot. La pantalla no té privilegis i no veu mai la teva
carpeta personal; greetd i PAM, que són estàndard i molt revisats, decideixen si la contrasenya és correcta; el mòdul de PAM només
porta la contrasenya d'un pas al següent; i l'únic programa que maneja claus, `osyr-homekey`, rep la
contrasenya només després que totes les comprovacions hagin passat. Si la part gràfica es trenca, l'inici de sessió de text del pas 6 continua funcionant.
:::

Les peces amb més profunditat: [[login-and-session]] i [[people-and-homes]]. Què passa si has oblidat la contrasenya:
[[when-you-forget-your-password]].
