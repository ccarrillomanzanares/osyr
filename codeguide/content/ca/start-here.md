---
id: start-here
title: Comença aquí: OSYR en una pàgina
summary: De què està fet OSYR, com les peces se situen les unes damunt de les altres, on viu cadascuna al repositori, i com llegir la resta d'aquesta guia.
commit: c938481d
---

## Què és OSYR {#what}

OSYR és un sistema operatiu per a ordinadors normals amb un assistent d'IA que s'executa **al mateix ordinador**, al seu
processador, fins i tot sense Internet. Parles o escrius a l'assistent, i ell fa coses a l'ordinador per tu:
connectar al wifi, escriure una nota, trobar un document, fer una trucada, actualitzar el sistema.

No és un programa instal·lat damunt d'un altre sistema. Tot el sistema es construeix a partir del codi font amb **Buildroot**, una
eina que compila un kernel de Linux i un conjunt triat de programes en una sola imatge de disc. Aquesta imatge és la mateixa en un llapis
USB, en una màquina virtual i a les màquines de prova.

Aquesta guia explica el **codi**: què fa cada peça, per què hi és i quins fitxers cal obrir. Suposa que pots
executar ordres en un terminal, no que coneguis aquest codi. Cada capítol s'ha comprovat amb el codi d'un sol commit,
escrit al peu.

## El mapa {#map}

Cada caixa és un capítol. Llegeix-lo de baix cap a dalt: cada capa s'executa sobre les de sota.

:::map
El que fas servir | desktop, falken-apps, voice, voice-anywhere, calls, sync-and-sharing, everyday-tools, the-box
L'assistent | assistant, guards, model-server
L'única interfície del sistema | osyr-cli
Qui és al teclat | login-and-session, people-and-homes
Mantenir-lo al dia i segur | updates, security-hardening, diagnostics
Arrencar l'ordinador | boot-and-slots, install-and-first-start
On es fa i es comprova | build-and-image, tests-and-bench
L'ordinador | "processador, memòria, disc", "pantalla, teclat, so, càmera", "xarxa"
:::

En paraules, de baix cap a dalt:

- **La imatge** es construeix en un servidor de compilació a partir d'aquest repositori ([[build-and-image]]) i es comprova amb proves i un
  benchmark ([[tests-and-bench]]).
- **El disc** té dues còpies del sistema, la ranura A i la ranura B, i un `/home` separat. [[glossary#grub|GRUB]] arrenca una ranura; una versió nova
  va a l'altra, de manera que una actualització dolenta sempre es pot desfer ([[boot-and-slots]], [[updates]]). La instal·lació al disc i la primera arrencada són a
  [[install-and-first-start]].
- **Les persones** inicien la sessió en una pantalla d'inici de sessió; la carpeta personal de cada persona és xifrada amb la seva pròpia clau
  ([[login-and-session]], [[people-and-homes]]).
- **L'ordre `osyr`** és l'única porta al sistema, tant per a la persona com per a l'assistent: cada acció és
  `osyr <espai> <ordre>`, i cada resposta és un JSON curt amb un codi estable ([[osyr-cli]]).
- **L'assistent** és un bucle al voltant d'un model de llenguatge: llegeix les teves paraules, el model tria una eina, codi fix
  decideix si això pot executar-se o t'ha de preguntar primer, i el resultat torna al model ([[assistant]],
  [[guards]]). El model mateix s'executa en un servidor separat darrere d'una guarda ([[model-server]]).
- **El que fas servir** és a dalt de tot: l'escriptori [[glossary#sway|sway]], les aplicacions Falken (Notes, Agenda, Mail...), el navegador web (OSYR Browser, la compilació pròpia d'OSYR del codi de Firefox), la veu
  (també des de qualsevol finestra, [[voice-anywhere]]), les trucades, la sincronització, i les moltes ordres de cada dia. Els programes que OSYR no inclou van en un contenidor, la caixa
  ([[the-box]]).
- **Entre versions**, una tasca programada al servidor de compilació revisa cada paquet de la imatge i, les nits de diumenge,
  compila les actualitzacions segures de la base i n'arrenca el resultat; mai no publica ([[build-and-image#weekly]]; programes del projecte, no són a la imatge).

## Sis regles darrere de cada decisió {#principles}

Vénen de `docs/ARCHITECTURE.md`. Quan algun codi sembla estrany, una d'aquestes sol ser el motiu.

1. **El model petit mana.** Tot està dissenyat perquè un model petit (4.000 milions de paràmetres) que s'executa al
   processador d'un ordinador ho pugui fer bé. Tot el que necessita un model gran és un extra.
2. **El sistema parla amb dades estructurades.** L'assistent treballa mitjançant `osyr ... --json`, mai llegint el text
   lliure de les eines de Linux, on els models petits fallen més.
3. **El coneixement va als pesos i a la documentació, no al prompt.** Les instruccions fixes que es donen al
   model es mantenen curtes; els detalls es consulten amb una eina (`osyr doc`, el `--help` d'una ordre).
4. **La seguretat viu al sistema.** Un sistema de només lectura, ranures A/B, preguntes i bloquejos són imposats pel codi, no
   demanats amablement al model.
5. **Tot és verificable.** Cada funció ve amb casos de prova i una comprovació de l'estat final. Això també és
   el benchmark i les dades d'entrenament.
6. **Una imatge, a tot arreu.** L'ordinador, [[glossary#qemu|QEMU]] i les màquines d'entrenament executen exactament la mateixa imatge.

## On és cada cosa al repositori {#layout}

| Camí | Què hi ha |
| --- | --- |
| `configs/osyr_x86_64_defconfig` | la llista de Buildroot del que entra a la imatge |
| `package/` | els nostres propis paquets de Buildroot: programes que Buildroot no té (greetd, llama-cpp-asr, els ajudants de trucades...) |
| `browser-build/` | la recepta que compila OSYR Browser a partir del codi de Firefox, a part de Buildroot |
| `board/osyr/` | els ajustos del kernel, GRUB, la disposició del disc i els scripts que s'executen després de la compilació |
| `board/osyr/rootfs-overlay/` | **tot el que OSYR afegeix al sistema**: l'ordre `osyr`, l'assistent, els serveis, els ajustos |
| `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/` | el paquet Python que hi ha darrere de l'ordre `osyr`; la major part de la lògica és aquí |
| `board/osyr/rootfs-overlay/usr/lib/falken/` | les aplicacions Falken |
| `sfu/` | el reenviador de trucades de grup, en Go, que s'executa al servidor |
| `scripts/` | publicar, signar, els servidors de trucades i de sincronització, vistes prèvies |
| `tests/` | les proves (`make test`), amb dobles de maquinari i serveis a `tests/doubles/` |
| `bench/`, `sandbox/` | el benchmark de l'assistent i la seva sessió de prova d'un sol ús |
| `docs/` | plans i decisions; `ARCHITECTURE.md` i `SECURITY.md` són els principals |
| `web/` | el lloc web a ccmai.org/osyr |

:::note
**Com s'escriuen els camins en aquesta guia.** Un fitxer de l'*overlay* (la superposició) es mostra tal com és en un OSYR en marxa: `/usr/lib/osyr/osyr/cli.py`
és `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py` al repositori (apunta a un enllaç per veure el camí complet).
Cada nom de fitxer és un enllaç al fitxer a GitHub. Els altres camins, com `scripts/publish.sh`, són relatius a la part de dalt del
repositori.
:::

## Paraules que trobaràs a tot arreu {#words}

- **Ranura** (*slot*): una de les dues còpies del sistema al disc (A o B).
- **Espai** (*space*): la primera paraula després d'`osyr`, un grup d'ordres (`osyr net`, `osyr box`, `osyr people`).
- **Eina** (*tool*): alguna cosa que el model pot demanar d'executar: l'ordre `osyr`, el shell, la capacitat d'una aplicació Falken.
- **Guarda** (*guard*): codi fix que decideix si una crida a una eina s'executa, et pregunta, o es rebutja.
- **Proveïdor** (*provider*): on s'executa el model: el model local, o un servidor remot que has afegit.
- **Persona**, **administrador**: un compte de l'ordinador; un administrador pot afegir persones i actualitzar el sistema.

La resta són al [[glossary]].

## Com llegir aquesta guia {#how}

- **Les peces** expliquen cadascuna una part: per què existeix, com funciona i els seus fitxers. Llegeix les que necessitis.
- **Què passa quan…** segueix un esdeveniment a través de diverses peces, pas a pas, anomenant el programa i el fitxer que
  actua a cada pas. Un bon primer: [[when-you-log-in]].
- **Referència**: cada ordre `osyr` amb el codi que la implementa ([[commands]]), i el [[glossary]].

La guia no substitueix mai el codi: quan no coincideixen, el codi té raó, i el capítol és desfasat (la data
de la seva comprovació és al peu de cada pàgina).
