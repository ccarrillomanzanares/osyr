---
id: desktop
title: L'escriptori: sway, la barra, l'aspecte i l'accessibilitat
short: Escriptori i aspecte
summary: La sessió gràfica després de l'inici de sessió: sway i la seva configuració, la barra superior, els temes i els colors d'accent, les notificacions, l'historial del porta-retalls, les pantalles, la inactivitat i l'accessibilitat.
commit: be28ecde
---

## Per què existeix aquesta peça {#why}

Després de l'inici de sessió ([[login-and-session]]) la persona necessita una pantalla on treballar: finestres, una barra amb l'hora i
la bateria, notificacions, un porta-retalls, una manera de canviar la mida de la pantalla o bloquejar-la, i, per a les persones que no poden
llegir una pantalla o no la veuen bé, maneres de fer-la parlar o més gran. OSYR construeix tot això amb programes petits i estàndard de [[glossary#wayland|Wayland]],
i els enganxa amb uns quants programes d'OSYR. Dues regles donen forma a l'enganxament:

- **Només text fix.** Quan una ordre canvia l'aspecte, el teclat o el zoom, escriu un fitxer de configuració a partir de
  taules dins del codi. Res del que escriu la persona (o l'assistent) es copia en un fitxer que llegeixen [[glossary#sway|sway]] o [[glossary#foot|foot]].
- **El fitxer del sistema guanya.** Cada programa s'arrenca amb el fitxer d'ajustos propi del sistema (per exemple `osyr-term`
  arrenca foot amb `/etc/xdg/foot/foot.ini`), de manera que un fitxer deixat a la carpeta personal no el pugui substituir sencer.

Paraules que es fan servir aquí: **Wayland** és el protocol entre els programes i la pantalla; **sway** és un *[[glossary#compositor|compositor]]* de Wayland (el
programa que col·loca les finestres i dibuixa la pantalla) i l'escriptori d'OSYR; **foot** és el terminal; **mako** mostra
les notificacions; **swayidle** executa ordres quan l'ordinador ha estat inactiu. La pantalla de bloqueig mateixa és a
[[login-and-session]].

## El mapa d'aquesta peça {#map}

| Feina | Programa | La part d'OSYR |
| --- | --- | --- |
| finestres, tecles, àrees de treball | sway | {{file:board/osyr/rootfs-overlay/etc/sway/config}} |
| Alt+Tab | els esdeveniments de sway | `switcher.py`, `osyr-switcher` |
| finestres que es tornen a obrir en iniciar la sessió | sway, foot | `restore.py`, `osyr ui restore` |
| copiar, enganxar, desfer, refer | foot, wmenu, bash | `foot.ini`, `editkeys.py`, `edit-keys.bash` |
| la barra | la barra de sway | `osyr-status` |
| l'aspecte | sway, foot, mako, swaylock | `theme.py`, `osyr ui theme`, `osyr ui accent` |
| la pantalla d'inici del xat | el terminal | `welcome.py`, `osyr ui welcome` |
| notificacions | mako | `notify.py` |
| historial del porta-retalls | wl-clipboard | `clipboard.py` |
| pantalles | sortides de sway, wl-mirror | `display.py`, `screenlayout.py`, `outputset.py` |
| inactivitat, bloqueig, son | swayidle, swaylock | `idle.py`, `osyr-idle` |
| gravació de pantalla | wf-recorder | `screen.py` |
| accessibilitat | sway, foot, mako | `a11y.py` |

:::map
:::

## sway i la seva configuració {#sway}

{{file:board/osyr/rootfs-overlay/etc/sway/config}} és el fitxer principal de sway, amb la sintaxi del gestor de finestres i3. Fixa la tecla Súper com a
modificador (`$mod`, Mod4), el terminal (`$term` és `osyr-term`), el teclat (`xkb_layout es` i la repetició de tecles), el
touchpad, i Xwayland (un ajudant que deixa executar programes vells només per a X11; només arrenca quan algun el demana). Després
inclou l'aspecte, enllaça les tecles i arrenca els ajudants de la sessió:

- **Tecles.** Súper+Intro obre un terminal; Súper+C l'assistent; Súper+D un llançador (`osyr-menu`); Súper+O demana una adreça o una cerca i l'obre a OSYR Browser (`osyr-web-prompt`; Súper+T en una pestanya nova); Súper+Maj+B obre OSYR Browser ([[the-box#other-browser]]); Súper+V l'historial del porta-retalls; Súper+F1 l'ajuda; Alt+Tab el commutador de finestres ([[desktop#switcher]]); Impr Pant, Maj+Impr Pant i Súper+Maj+S captures de pantalla ([[desktop#screenshots]]); Súper+Espai (mantinguda) parla amb
  l'assistent; Súper+Esquerra i Súper+Dreta mostren la pestanya anterior o següent quan la finestra amb el focus és la d'OSYR Browser, i mouen el focus
  a qualsevol altra finestra ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/tabkey.py}}: envia al navegador el seu propi Ctrl+RePàg o
  Ctrl+AvPàg, de manera que a la primera i l'última pestanya fa la volta); Súper+Ctrl+L bloqueja la pantalla; Súper+Maj+E tanca la sessió (`osyr-logout`, que pregunta primer i llista
  les finestres obertes, [[login-and-session#logout]]); les tecles de volum i de brillantor criden `osyr audio` i `osyr ui`. Les tecles
  marcades amb `--locked` també funcionen a la pantalla bloquejada: brillantor, volum i silenci, respondre o penjar una trucada,
  aturar una gravació de pantalla o de reunió, i llegir la pantalla en veu alta (que, allà, només diu que la pantalla és
  bloquejada).
- **Regles per a les finestres.** OSYR Browser no té cap regla: el seu llançador posa la seva finestra a l'àrea de treball 2;
  les finestres de les aplicacions Falken (finestres foot
  anomenades `falken-view`) s'obren sense agafar el teclat, de manera que la persona pugui continuar parlant ([[falken-apps]]); la
  finestra de la caixa de contrasenyes i la finestra de preguntes de la reunió suren damunt de totes les àrees de treball. Súper+A executa
  `osyr-voice ask`, l'indicador flotant (id d'aplicació `osyr-ask`), que sura enmig de la pantalla i no s'obre mai a la pantalla
  bloquejada ([[voice-anywhere#prompt]]).
- **Arrencada** (línies `exec`): `osyr clipboard watch`, `osyr screen layout watch` (més avall, Pantalles), `osyr ui restore watch` ([[desktop#restore]]), `/usr/lib/osyr/osyr-switcher` ([[desktop#switcher]]), `osyr a11y apply` (`exec_always`: a cada arrencada i recàrrega),
  `osyr-idle`, `mako`, la restauració de recordatoris i rutines, el nivell del micròfon, l'avís d'una actualització no conservada, l'avís que el navegador és antic (`osyr update browser notice`),
  i per últim la finestra de la consola, `osyr-console`, en un terminal titulat «OSYR».
- **Fitxers addicionals.** La configuració acaba incloent `/etc/sway/config.d/*` (els del sistema: només
  {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}}) i `~/.config/sway/config.d/*` (els de la persona, i els fitxers que
  hi escriuen les ordres d'OSYR: `10-osyr-keyboard.conf`, `30-osyr-theme.conf`, `40-osyr-a11y.conf`,
  `50-osyr-displays.conf`). Els fitxers es llegeixen en aquest ordre, de manera que un de posterior anul·la un d'anterior: l'alt contrast
  (40) guanya sempre sobre l'aspecte (30).

`osyr-session` arrenca sway ([[login-and-session]]). Els paquets venen del propi sway de [[glossary#buildroot|Buildroot]], de [[glossary#cage|cage]], foot i
wlroots (vegeu `configs/osyr_x86_64_defconfig`) i dels petits d'OSYR a `package/` (més avall).

## Alt+Tab: el commutador de finestres {#switcher}

*Nou a la v0.75.0.* Alt+Tab recorre totes les finestres de la sessió, de totes les àrees de treball, amb la que s'ha fet servir més recentment primer;
Alt+Maj+Tab va cap enrere, en deixar anar Alt es va a la finestra marcada, i Escapada et deixa on ets. sway no guarda
cap llista de finestres fetes servir recentment i no pot saber quan es deixa anar Alt després d'haver premut una altra tecla, així que un petit servei
per sessió fa totes dues coses: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-switcher}}, que executa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/switcher.py}}.

- Segueix els esdeveniments de finestra de sway i conserva l'ordre en què les finestres han tingut el focus.
- Les dues tecles són enllaços `nop` (no engeguen cap programa): sway avisa el servei amb el seu esdeveniment `binding`.
- La primera pulsació mostra la llista com una [[glossary#layer-surface|superfície de capa]] que agafa el teclat (un client
  Wayland mínim propi, dibuixat amb Pillow amb els colors de l'aspecte, com a màxim `MAX_ROWS` = 12 files alhora). Quan el
  compositor diu que Alt s'ha deixat anar, la finestra triada rep el focus a la seva àrea de treball; una finestra a pantalla completa que la taparia
  surt de la pantalla completa.
- Si la llista no es pot mostrar, cada pulsació posa el focus a la finestra següent a l'instant. Una llista que queda oberta es tanca després de
  `MAX_OPEN_SECONDS` (60) i no canvia res.

Les finestres del *scratchpad* de sway no es llisten, ni tampoc les barres; la finestra d'OSYR Browser porta l'etiqueta «Browser». Les tecles no són `--locked`, i el servei també ho pregunta al bloqueig: res no canvia en una
pantalla bloquejada. Els canvis i les fallades es tracen com a `alttab`, mai amb el títol d'una finestra.

## Les teves finestres es tornen a obrir {#restore}

*Nou a la v0.75.0.* Després de reiniciar, o de tancar la sessió i tornar-la a iniciar, les finestres que eren obertes tornen a les seves àrees de treball,
flotants o a pantalla completa tal com eren. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/restore.py}} és alhora el
servei (`osyr ui restore watch`, arrencat per sway) i l'ordre. Està activat tret que la persona el desactivi.

Restaura tres menes de finestra: els **terminals** amb el shell de la persona (cadascun a la seva carpeta) i les finestres de les
**aplicacions Falken** que tenen una vista (Notes, Agenda, Correu, Fotos, Documents, Fulls, Diapositives, Diagrames, Contactes,
Música, Vídeos; [[falken-apps]]).

**La tercera mena: OSYR Browser** (des de la v0.76.0). D'ell només es guarda que era obert i, de cada finestra seva, l'àrea de treball, l'ordre, si és flotant, a pantalla completa i té el focus; ni pantalla, ni títol, ni adreça, ni perfil. Va després dels terminals i les vistes: el seu llançador ([[the-box#other-browser]]) s'engega una sola vegada, sense adreça, en mode silenciós, i se li diu l'àrea de treball de la primera finestra quan és un número (`OSYR_OTHER_BROWSER_DESKTOP`). El navegador torna a obrir les seves finestres i pestanyes, com fa per defecte si la persona no ho ha canviat; quan el llançador ha acabat, les finestres noves es mouen a les àrees de treball guardades en l'ordre en què han arribat, fins on n'hi ha de totes dues. No s'engega si ja és en marxa. Si la comprovació del llançador no troba cap navegador instal·lat, les seves finestres es descarten sense cap avís. Primer s'acaben els terminals i les vistes, també el focus; tota la fase del navegador dura com a màxim 40 segons (`BROWSER_WAIT`). El navegador mai no és una finestra que no s'ha pogut obrir: ni avís ni res guardat a part, i una finestra que arriba tard es porta igualment a la seva àrea de treball. Aquesta engegada no mostra cap avís (`OSYR_OTHER_BROWSER_RESTORE`).

**El que no torna:** el que s'havia escrit o s'executava en un terminal, el text sense desar, les trucades, les gravacions, els programes de
la caixa i altres programes, i una foto o un correu triats pel seu número en una llista. El xat s'obre sol.

| Ordre | Què fa |
| --- | --- |
| `osyr ui restore [status]` | activat o desactivat, i quantes finestres es guarden |
| `osyr ui restore on` | l'activa (és el valor per defecte); les finestres que no s'han pogut obrir es descarten |
| `osyr ui restore off` | el desactiva i esborra el que hi ha guardat |
| `osyr ui restore pause` / `resume` | conserva el que hi ha i no anota canvis / torna a anotar |
| `osyr ui restore forget` | esborra el que hi ha guardat; el canvi següent es torna a anotar |
| `osyr ui restore now` | obre el que hi ha guardat i no és obert ja |

Aquestes ordres són de la persona: l'analitzador de l'assistent no les té (`PERSON_COMMANDS` a `ui.py`).

**Què es guarda**, a `~/.local/state/osyr/session.json` (mode 0600, amb la còpia anterior al costat): per a cada finestra,
la seva mena, àrea de treball, pantalla, ordre, si és flotant, a pantalla completa i té el focus, i o bé la carpeta del terminal o bé allò que es va
demanar a la vista que mostrés (cosa que pot incloure paraules de cerca i noms de notes, esdeveniments, contactes i documents). Mai el títol
d'una finestra, una adreça web ni una línia d'ordres. `osyr backup` deixa fora aquests fitxers ([[everyday-tools#backup]]).

**Quan es desa:** 2 segons després de l'últim esdeveniment de finestra de sway (`DEBOUNCE`) i cada 30 segons (`EVERY`). Menys
finestres que abans només es desen després de 10 segons de calma (`SHRINK`), i no es desa res un cop es veu un tancament de sessió o una
apagada: les finestres que es tanquen quan l'ordinador s'apaga no són una elecció de la persona.

**La restauració** s'executa una vegada, a l'inici de l'escriptori:

1. Espera que les pantalles s'hagin tornat a col·locar ([[desktop#screens]]; el servei de disposició deixa una marca), una pantalla
   desbloquejada i, mentre una versió nova del sistema és a prova, que aquesta versió es conservi ([[updates#trial]]). Una versió
   que no s'ha conservat no obre res ni anota res.
2. Obre les finestres d'una en una, sense donar-los el teclat, i mou cadascuna a la seva àrea de treball. Un terminal
   la carpeta del qual ja no hi és, o no és de la persona, s'obre a la carpeta personal.
3. La finestra que tenia el focus només el recupera si mentrestant la persona no ha tocat res.
4. Una finestra que no s'ha pogut obrir es guarda en un fitxer a part i es torna a provar al proper inici de sessió o amb `now`.

:::why
El fitxer es tracta com a no fiable: digui el que digui, només s'engeguen tres coses, cadascuna amb una llista d'arguments fixa i sense shell: el llançador d'OSYR Browser, el terminal d'OSYR, i una vista Falken per a una de les peticions de lectura llistades. I si l'escriptori cau
durant una restauració o en els 30 segons posteriors (`GUARD`), no es repeteix sola a cada inici de sessió: un avís ofereix
`osyr ui restore now`, i no s'anota res fins que la persona decideix.
:::

## Copiar, enganxar, desfer i refer {#editkeys}

*Nou a la v0.75.0.* Les mateixes tecles funcionen a totes les finestres, terminals inclosos: Ctrl+C copia, Ctrl+V enganxa, Ctrl+Z desfà
i Ctrl+Y refà el que escrius. En un terminal Ctrl+C també atura programes, així que només copia quan hi ha text seleccionat (i
treu la selecció); sense res seleccionat va al programa. Ctrl+Maj+C i Ctrl+Maj+V ja no fan res.
Un arrossegament simple del ratolí selecciona text també en un programa que agafa el ratolí (vim, htop); els clics i la roda continuen
anant al programa, Alt+arrossegar és del programa i Ctrl+arrossegar selecciona un rectangle.

| On | Com es fa |
| --- | --- |
| terminals | `foot.ini` i dos pegats de foot ({{dir:board/osyr/patches/foot}}): `0003` afegeix l'acció «copiar només amb una selecció» (una tecla mantinguda ho fa una sola vegada), `0004` l'opció `drag-selects` |
| els indicadors de dalt de la pantalla (Súper+D, Súper+O, Ctrl+L) | un pegat de `wmenu` ({{file:board/osyr/patches/wmenu/0002-same-editing-keys.patch}}): Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+Z, Ctrl+Y; Esc tanca. Una entrada de contrasenya mai no es copia |
| l'indicador del shell | {{file:board/osyr/rootfs-overlay/usr/share/osyr/edit-keys.bash}} |
| el xat i l'indicador flotant | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/editkeys.py}} |

- **El shell.** El terminal converteix Ctrl+Z en «suspendre» abans que el shell el pugui llegir, així que `edit-keys.bash` desactiva
  això mentre l'indicador espera i ho torna a activar abans que s'executi una ordre: Ctrl+Z continua suspenent un programa en marxa. El
  desfer i el refer necessiten les tecles habituals del shell (emacs). Cada [[glossary#bash|bash]] interactiu llegeix el fitxer:
  {{file:board/osyr/rootfs-overlay/etc/bash.bashrc}} (que bash només llegeix gràcies a
  {{file:board/osyr/patches/bash/0001-system-bashrc.patch}}), {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-keys.sh}}
  per als shells d'inici de sessió, el `.bashrc` que OSYR dona a cada persona, i el shell de la caixa, que rep el text
  ([[the-box]]).
- **El text enganxat espera l'Intro.** Amb l'[[glossary#bracketed-paste|enganxament delimitat]] un salt de línia dins d'un text enganxat
  no executa res. {{file:board/osyr/rootfs-overlay/etc/inputrc}} l'activa per a tots els programes que llegeixen línies amb
  [[glossary#readline|readline]], i `/etc/osyr/inputrc` per al xat. Al xat, `chatline.py` gestiona el que s'escriu i
  s'enganxa mentre l'assistent treballa ([[assistant#waiting]]).
- **Preguntes.** `fresh()` a `editkeys.py` descarta el que s'ha escrit o enganxat abans d'una pregunta, de manera que
  només les tecles premudes després la responen. Espera 350 ms de silenci (`QUIET`), més que el retard de repetició del
  teclat (`repeat_delay 300` a `/etc/sway/config`): una tecla premuda just abans de la pregunta i encara mantinguda no
  envia res fins a la primera repetició, i un Enter mantingut així hauria respost que sí a una pregunta `[Y/n]`. Un
  retard més llarg posat a mà, o el d'un altre ordinador que escriu per SSH, queda fora d'aquesta protecció. Des de la
  v0.76.0 la mateixa regla val per a la primera arrencada, la prova de maquinari, la consola que surt en deixar
  l'assistent, les peticions de contrasenya i la finestra de trucada (com pregunten les ordres `osyr` és a
  [[osyr-cli]]).
Un enganxat que encara arriba es descarta fins a la seva marca de final, fins que passin 3 s sense cap byte, o 6 s des del seu començament.

## Captures de pantalla {#screenshots}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-screenshot}} fa la imatge amb `grim`, la desa a
`~/Pictures/Screenshots` (es conserven les 50 més noves) i deixa traça del resultat.

| Com | Què obtens |
| --- | --- |
| Impr Pant | tota la pantalla, desada i copiada al porta-retalls |
| Maj+Impr Pant, Súper+Maj+S, `osyr ui screenshot --area` | un rectangle triat amb el ratolí (`slurp`), desat i copiat; Escapada ho cancel·la |
| `osyr ui screenshot` | tota la pantalla, desada |

Només es tria un rectangle alhora, la tria s'acaba sola al cap de 120 segons, i un de menys de 5 píxels no captura
res. L'ordre `osyr ui screenshot` (no les tecles, que són de la persona) es nega mentre pot haver-hi una contrasenya a
la pantalla o una trucada mostra vídeo; amb `--area` torna a mirar un cop triat el rectangle. L'historial del
porta-retalls no conserva imatges ([[desktop#clipboard]]).

## La barra: osyr-status {#bar}

sway executa una barra d'estat. A `/etc/osyr/theme/sway.conf` el `status_command` de la barra és
{{file:board/osyr/rootfs-overlay/usr/bin/osyr-status}}, un únic procés Python de llarga durada que imprimeix una línia cada 5 segons (o de seguida
quan rep el senyal SIGUSR1, que envien les ordres de veu i de tecles). En els aspectes fosc i clar parla el protocol JSON de
swaybar, amb colors i blocs; a l'aspecte clàssic imprimeix l'estat senzill d'una línia d'abans.
Mostra, quan escau: la càmera i el micròfon en ús, `● ASK` mentre l'indicador flotant real és present (només per a la
finestra que ha arrencat el xat, `ask.live_window`), l'assistent (a punt, arrencant o apagat per al model local; el proveïdor i el seu model per a un de remot), com de ple és el context del
xat, la xarxa, el volum, la bateria, la temperatura, la memòria lliure i l'hora. La xarxa fa servir
`osyr.net`, les mateixes funcions que `osyr net status` (`net.connection()`: `ip` i els objectes d'iwd per D-Bus, 15 s cadascun; un motiu nou pel qual no ho pot saber va una vegada al registre de la barra). Les paraules vénen a la llengua del sistema (`theme.bar_words`). Un assistent remot l'anomena {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#remote_label}} («VPS QWEN4 35B»: el proveïdor i un nom curt del model, `short_model()`), que també fa servir la pantalla d'inici del xat, de manera que totes dues l'anomenen igual.

## L'aspecte: temes i accent {#look}

Hi ha quatre aspectes: `dark` (el valor per defecte), `light`, `contrast` (alt contrast) i `classic` (l'antic fòsfor verd,
barra a baix). Hi ha vuit colors d'accent (`blue`, `green`, `teal`, `orange`, `pink`, `purple`, `amber`,
`phosphor`). L'elecció de la persona viu a `~/.config/osyr/theme.conf` (`THEME=`, `ACCENT=`), escrit per
`osyr ui theme` i `osyr ui accent` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#theme_cmd}} i
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#accent_cmd}}); l'instal·lador també l'escriu, a partir del del llapis, per a la primera persona del disc ([[install-and-first-start#carry]]). `contrast` no es desa a `theme.conf`: és l'interruptor d'accessibilitat
(`osyr a11y contrast`) damunt d'un dels altres aspectes, i `theme.effective()` els combina.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py}} conté les taules: `PALETTES` (colors de fosc i clar), `ACCENTS` (un color per a fosc i un
per a clar), `ANSI` (els 16 colors dels terminals), tipus de lletra (`UI_FONT` Inter, `TERM_FONT` JetBrains Mono, `MONO_FONT`
DejaVu Sans Mono) i els valors clàssics. D'aquí una funció, `sway_text`, produeix el text de la secció d'aspecte de sway;
el text de l'aspecte per defecte és el fitxer {{file:board/osyr/rootfs-overlay/etc/osyr/theme/sway.conf}}, entre marques «generated», i
una prova comprova que el fitxer sigui igual al que escriu la funció. Quan l'aspecte canvia, `apply_session`:

1. escriu `~/.config/sway/config.d/30-osyr-theme.conf` (`write_sway`, mitjançant `atomic_write`: un fitxer temporal i després un
   canvi de nom, de manera que mai no existeix un fitxer escrit a mitges; `changing()` pren un bloqueig perquè dos canvis alhora es conservin tots dos);
2. reescriu el fitxer d'accessibilitat, el tipus de lletra de la barra del qual segueix l'aspecte;
3. recarrega sway (barra inclosa) quan un fitxer ha canviat, i actualitza els espais i les vores de les finestres ja obertes;
4. si l'alt contrast no és activat, torna a acolorir els terminals oberts amb les seqüències d'escapament de color estàndard (OSC 4, 10, 11, 12) escrites als seus propis
   terminals (`recolour_terminals`);
5. diu a [[glossary#mako|mako]] quin mode ha de fer servir (`makoctl mode`, `mako_mode`).

Els terminals nous reben els colors d'`osyr-term`, que dona a foot la paleta com a opcions `-o`. La pantalla de bloqueig llegeix
el mateix fitxer ([[login-and-session]]). Després de cada canvi `login.sync_later` copia l'aspecte al mirall de la
pantalla d'inici de sessió ([[login-and-session#login-py]]). Fora d'una sessió gràfica el canvi es desa i l'ordre diu «(from
the next login)» (des del proper inici de sessió).

### Tipus de lletra {#fonts}

Inter (interfície) i JetBrains Mono (terminals) són fitxers de tipus de lletra variable únics obtinguts per paquets de Buildroot
({{file:package/inter-font/inter-font.mk}}, {{file:package/jetbrains-mono-font/jetbrains-mono-font.mk}}); Noto Color
Emoji ve de {{file:package/noto-emoji/noto-emoji.mk}}. {{file:board/osyr/rootfs-overlay/etc/fonts/local.conf}} diu a fontconfig que el
nom «Inter» vol dir «Inter Variable», i que DejaVu Sans Mono i després el tipus de lletra d'emojis en color són els recursos per als
caràcters que un tipus de lletra no té. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fontcache.py#refresh}} executa `fc-cache` una vegada després de cada imatge nova (a l'inici de sessió, des
d'`osyr-skel-sync`), perquè els tipus de lletra nous d'una imatge actualitzada no es veien darrere d'una memòria cau vella.

## La pantalla d'inici del xat {#welcome}

El que el xat mostra en obrir-se es tria com l'aspecte: `osyr ui welcome summary|greeting|brand`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#welcome_cmd}}), desat per a cada persona a
`~/.config/osyr/welcome.conf` (`WELCOME=`) i llegit de manera estricta: qualsevol altra cosa és `summary`, la de sèrie. `summary` saluda
la persona segons l'hora i mostra sempre tres targetes, també en un ordinador nou i buit: AVUI (les properes cites de l'agenda, o «Res avui ni demà» i una petició d'exemple), CORREU (els correus nous de la còpia local, o «Res de nou» i quan es va revisar per última vegada, o «Encara sense revisar»; sense compte, «Encara no hi ha compte de correu» i `/mail account`) i AQUEST ORDINADOR (l'assistent que respon, la xarxa, la bateria si n'hi ha, la versió o una actualització pendent); `greeting` mostra quatre peticions d'exemple; `brand` mostra OSYR en lletres grans i
només les afirmacions que són certes en aquest ordinador (una carpeta personal xifrada, no cal cap compte a internet). El xat la dibuixa amb
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#screen}}.
- **Afirmacions de privadesa només quan són del tot certes.** «Les teves converses es queden en aquest ordinador» i «Model local» només es mostren quan `strictly_local()` del xat ho diu: el model local és l'assistent triat, no hi ha cap segon proveïdor configurat i el xat no és al model local només perquè el de fora ha fallat. Si no, la línia al peu només anomena qui respon.

- **Només dades locals, en mig segon.** `Gather` llegeix cada targeta en un fil propi tan bon punt arrenca el xat,
  de fitxers que ja són a l'ordinador (el fitxer de l'agenda amb el lector de l'aplicació Agenda, la carpeta del correu i
  l'índex de Correu, `power.battery()`, la resposta desada de la comprovació d'actualitzacions) i, en un fil propi, `net.connection()`: dos programes locals (`ip`, i busctl preguntant a iwd) amb 1 s cadascun (`NET_TIMEOUT`), mai una petició cap a fora; el que no pot saber no dona línia, mai «Sense xarxa». El que no és a punt 0,5 s després es deixa fora; una
  targeta que falla es deixa fora i queda al registre del xat (`welcome_card`), igual que el motiu pel qual no s'ha pogut saber una part (`partial`).
- **Un sol nom per a l'assistent.** La targeta i el peu l'anomenen amb {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#assistant_label}}: un proveïdor remot, com l'anomena la barra. La barra no anomena el model local; la targeta l'anomena amb el nom curt del fitxer que indica `llama.conf` (llegit, mai preguntat al servidor) i el peu diu «Assistent en aquest ordinador».
- **Una sola regla per al punt de l'assistent.** La barra i el peu sota el prompt dibuixen el mateix punt, que calcula {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#dot_tone}}: verd quan {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#local_only}} diu que no hi ha res preparat per enviar una conversa fora (el model local és l'assistent triat i no hi ha segon proveïdor); ambre amb un proveïdor extern, amb un segon proveïdor extern (la barra diu «Assistent a punt (+ servidor)», el peu «Assistent en aquest ordinador + servidor») i, a la barra, mentre arrenca el model local; vermell quan l'assistent no respon. El peu no fa cap crida a la xarxa, així que amb un proveïdor extern surt ambre (només la barra passa a vermell quan deixa de respondre) i el peu surt vermell quan el xat ha tornat al model local. Amb alt contrast el punt és sempre groc i ho diuen les paraules. `strictly_local()` és `local_only()` més «no estar en una alternativa».
- **Es redibuixa en canviar de mida.** La pantalla d'inici es dibuixa de nou quan la finestra canvia de mida al primer prompt buit (`REDRAW` a `osyr-chat`), i les targetes es llegeixen un altre cop, així que un compte de correu desat mentrestant apareix. Si s'ha escrit alguna cosa més a la pantalla a l'inici (un avís, les notícies), no es redibuixa, perquè es perdria. La finestra del compte de correu que obre el xat (`held_command`) diu «Prem Retorn per tancar aquesta finestra» i es tanca amb Retorn, en la llengua del sistema.
- **Tranquil·la, i mai buida.** Com a molt tres línies sota cada etiqueta (`LINES`). Una línia de targeta és un `Line`: si no cap al seu requadre, diu el mateix en menys columnes (`short`: «Avui lliure», «Bat 64 %»); una pista atenuada ocupa les files lliures (`fit()`). Mai no es tallen: la bateria (un nom de wifi llarg cedeix, `fit_one()`), `/update` i `/mail account`; per sota de 70 columnes `one_line()` talla abans les altres parts i després deixa fora la bateria abans que un avís d'actualització. «T'ho llegeixo?» només s'ofereix quan una targeta té alguna cosa per llegir (cites, correu nou).
- **Text, no imatges.** Els requadres són línies Unicode mesurades en cel·les del terminal (`width()`: els accents ocupen una cel·la, el xinès, japonès o coreà
  dues), de manera que les vores queden rectes amb qualsevol nom. Per sota de 70 columnes les targetes passen a ser línies simples. `Style` agafa els
  colors de l'aspecte: el d'èmfasi en fosc i clar, només negreta i els colors del terminal en alt contrast i
  clàssic, res sense un terminal de color.
- **Set idiomes** a `TEXTS`. L'aspecte clàssic encara escriu abans el seu vell rètol i una frase de pel·lícula.

## Terminal, llançador i programes petits {#small}

| Programa | Què fa |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/bin/osyr-term}} | arrenca foot amb `/etc/xdg/foot/foot.ini` i el contrast i la mida de lletra de la persona (`a11y.foot_command`); si alguna cosa falla, igualment obre foot normal. Els seus programes són normals quan s'acaba la memòria (100, [[login-and-session#memory]]), llevat del terminal del mateix xat |
| {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} | els ajustos de foot: tipus de lletra, farciment, historial de 5000 línies, la paleta fosca; OSC 52 (un programa que llegeix o omple el porta-retalls) apagat i els avisos del propi terminal sense mostrar res, i les tecles de copiar, enganxar i arrossegar de [[desktop#editkeys]], perquè un programa de la caixa també s'executa a foot ([[the-box#terminal]]); `pipe-visible` enllaçat a una tecla que cap teclat no té (per llegir en veu alta) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-term-open-link}} | el que foot executa quan la persona tria un enllaç en el mode URL (`[url] launch` de `foot.ini`). Només passen `http://` i `https://` (foot lliura un enllaç `file:` com una ruta solta, que el navegador cercaria a la web); es rebutja una adreça amb un espai, una barra invertida, un caràcter que no es veu, un caràcter no ASCII o de més de 2000 caràcters. Abans d'obrir res, un avís de selecció (`osyr-menu`) anomena el lloc ("not secure" si és `http` simple) i té l'adreça sencera com a únic element: Retorn l'obre amb `osyr browser open --target=ADREÇA --new-tab` (a OSYR Browser), Esc surt, i el text escrit no obre res. Cada rebuig és un avís de l'escriptori, perquè foot no envia la sortida del programa enlloc |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu}} | `wmenu` (o `wmenu-run` amb `--run`) amb els colors i el tipus de lletra de l'aspecte de `theme.menu_args`; si falla, els colors clàssics. El que engega pren el lloc d'un programa normal quan s'acaba la memòria (100) |
| {{file:board/osyr/rootfs-overlay/etc/osyr/inputrc}} | les tecles de l'editor de línia de l'assistent (amb desfer i enganxament delimitat), llegit en lloc de `~/.inputrc` perquè un fitxer a la carpeta personal no pugui canviar el que escriu una tecla |
| `usr/share/X11/locale/` | la taula Compose de libX11 (llicència MIT), sense la qual les tecles mortes (accents) no funcionen amb la disposició castellana |

**Enllaços en un terminal sense ratolí** (v0.74.0). Un programa que imprimeix un enllaç llarg partit en diverses línies (un enllaç d'inici de sessió) no deixa al ratolí manera de seleccionar-lo, i el text d'un terminal no és de fiar, perquè el tria un programa. Per això `foot.ini` assigna Ctrl+Maj+Y (`show-urls-copy`) al mode URL de foot, que posa una etiqueta de lletra a cada enllaç de la pantalla; en teclejar una etiqueta es copia aquest enllaç al porta-retalls. Ctrl+Maj+O és la tecla pròpia de foot per a les mateixes etiquetes i obre l'enllaç a través de `osyr-term-open-link`. Les dues són pulsacions de la mateixa persona i la còpia la fa foot, així que continua en peu la decisió sobre OSC 52: un programa continua sense poder llegir ni omplir el porta-retalls. Dos dels pegats de foot ({{dir:board/osyr/patches/foot}}) fan honestes les etiquetes: `0001` fa que cada etiqueta porti l'adreça a la qual l'enllaç va de debò (el text que un programa imprimeix per a un enllaç pot dir una adreça i apuntar a una altra) i `0002` mou una etiqueta a l'esquerra quan la vora dreta de la finestra la tallaria. [[build-and-image#externalmk]] els aplica. Les etiquetes encara es poden tapar entre elles, i per això l'obridor pregunta abans amb un avís que no es pot tapar. El raonament de seguretat és a `docs/SECURITY.md`, «The terminal».

## Notificacions {#notify}

**mako** mostra les notificacions; els seus ajustos són {{file:board/osyr/rootfs-overlay/etc/xdg/mako/config}}: l'aspecte fosc per defecte, i els altres
aspectes com a *modes* (`theme-light`, `theme-classic`, i `a11y-contrast`, que ve després d'ells perquè guanyi). Els avisos crítics
es queden fins que es tanquen. Els avisos de la càmera i de la gravació van a la capa de superposició, damunt de les finestres a
pantalla completa. Un mode més, `call-share`, amaga tots els altres avisos mentre una trucada privada comparteix tota la pantalla.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/notify.py}} els envia sense libnotify: `send()` crida `org.freedesktop.Notifications.Notify` mitjançant
`busctl`; una etiqueta `replace` deixa que un avís nou prengui el lloc de l'antic. Per a diverses persones en un ordinador afegeix
`send_to_user` i la **cua dels administradors**: `send_to_admin` mostra un avís d'actualització o de salut a la persona de
la pantalla si és administradora; si no, `queue()` el guarda com a fitxer petit a `/var/lib/osyr/notices`
(com a màxim 50). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-notices}} (`osyr-notices show`, arrencat per `osyr-session`) els mostra i els treu
quan un administrador inicia la sessió; per a qualsevol altre no fa res.

## Historial del porta-retalls {#clipboard}

`osyr clipboard watch` (arrencat per sway) executa `wl-paste --watch osyr clipboard record`. Cada còpia de text passa per
`record` a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clipboard.py#record}}, que en conserva les 30 més noves (`MAX_ENTRIES`) a
`$XDG_RUNTIME_DIR/osyr/clipboard-history.json`, mode 0600, perdut en tancar la sessió tret que `osyr clipboard history keep on`
(llavors `~/.local/share/osyr/clipboard-history.json`).
Mai no conserva una còpia que sembli una contrasenya: una que l'origen marca (tipus amb «password», «sensitive» o
«secret» al nom), una feta mentre la finestra d'un gestor de contrasenyes té el focus (`MANAGERS`), o una sola paraula amb forma
de clau (`looks_secret`; pot ometre una paraula innocent, que és l'error més barat). Els textos de més de 100.000
caràcters i les imatges no es conserven. Súper+V executa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick}}: llista l'historial al
llançador i torna a posar l'elecció al porta-retalls; llavors prems Ctrl+V. (En aquesta llista Ctrl+C tria l'entrada, com Intro: la seva línia s'escurça, l'entrada és sencera.) L'assistent mai no rep l'historial excepte
mitjançant l'eina de porta-retalls del xat amb vistes prèvies curtes, i les ordres `osyr clipboard` li són rebutjades.

## Pantalles {#screens}

`osyr ui display` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/display.py}}) llista, encén i apaga, fixa la resolució o l'escala, estén o fa mirall de
les pantalles. Llegeix les sortides de sway (`swaymsg -t get_outputs`) i aplica cada canvi a l'instant (comprovat: vegeu «El sí de sway no es creu» més avall); també el recorda per
model de monitor (marca, model i número de sèrie) a `~/.config/sway/config.d/50-osyr-displays.conf`, de manera que un monitor tornat a endollar
torni com estava. Un ajust que no s'ha aplicat no s'hi escriu. Un mode que la pantalla no ofereix es refusa abans de preguntar a sway
(`UI_BAD_MODE`): sway diria que sí i tornaria al mode preferit de la pantalla. sway no pot fer mirall, de manera que `mirror` executa **wl-mirror**, una finestra a pantalla completa a la pantalla de destinació
que copia l'origen. `osyr ui brightness` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py}}) demana a [[glossary#logind|logind]] que posi la llum de fons (mai per sota del
5 %: una pantalla negra sense una manera fàcil de tornar). `osyr ui keyboard` escriu el fitxer del teclat i ho diu a sway a l'instant; la
consola de text conserva a propòsit la disposició triada a la primera arrencada, perquè una contrasenya escrita amb una disposició no es pot
escriure amb una altra. `osyr ui clock` tria un rellotge de 12 o 24 hores per a la barra i la pantalla de bloqueig.

### El sí de sway no es creu {#verified}

*Nou a la v0.72.0.* Al portàtil de 2014 del propietari (un xip gràfic d'AMD amb el controlador `radeon`, que no té modesetting atòmic), sway va respondre
`success: true` a `output HDMI-A-1 position 1366 0`, el seu propi registre deia que el canvi havia fallat, i `get_outputs` encara mostrava
el lloc antic. La disposició recordada es va tornar a posar sense efecte i el vigilant va desar després la disposició equivocada.
Des d'aleshores, cada ajust de sortida que envia el codi d'OSYR passa per una sola funció,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/outputset.py#change}}: la disposició recordada tornada a posar, cada escriptor d'
`osyr ui display`, `osyr screen on|off` i el zoom d'accessibilitat. Els seus passos:

1. Envia les ordres; una ordre que sway refusa amb un error es deixa estar i s'informa.
2. Torna a mirar `get_outputs` (fins a `PATIENCE` = 1,5 segons, perquè sway executa una ordre un moment després de
   respondre) i compara el que s'ha demanat (encesa o apagada, mode, escala, transformació, posició) amb el que hi ha (`matches`). Un
   mode es compara amb el que sway tria de la llista de la pròpia pantalla: la freqüència de refresc més propera d'aquella mida.
3. El que no s'ha aplicat s'envia **una vegada més, dins d'una seqüència d'alimentació** que va funcionar feta a mà: l'alimentació de totes
   les altres pantalles enceses apagada, `POWER_OFF_WAIT` (1 s), les ordres, `CHANGE_WAIT` (2 s), la seva alimentació tornada a encendre (sempre, en un
   `finally`, i mai a una pantalla que un `disable` de la seqüència acabi d'apagar). Després es torna a llegir l'alimentació: una
   pantalla que continua fosca rep un `power on` més, i si continua fosca el registre diu `POWER_STILL_OFF`. La pantalla que es deixa encesa
   és la primera externa d'entre les que no s'han aplicat. Sense cap altra pantalla encesa, es cicla l'alimentació de la mateixa pantalla;
   el codi diu que aquesta variant no s'ha provat en maquinari.
4. Torna a mirar i respon amb una paraula: `DIRECT` (s'ha aplicat de seguida), `RECOVERED` (s'ha aplicat en la seqüència), `FAILED`
   o `BUSY`. Mai no fa bucles i mai no executa més d'una seqüència per crida.

Les respostes que reben una persona o l'assistent: `osyr ui display` diu `SCREEN_NOT_CHANGED` («les pantalles no han canviat,
no s'ha desat res», amb la sortida: desendollar el cable del monitor i tornar-lo a endollar, o reiniciar amb ell connectat);
`osyr screen on` diu `SCREEN_NOT_ON` i `osyr screen off` diu `SCREEN_NOT_OFF`; el zoom també diu `SCREEN_NOT_CHANGED`
(més avall). Un canvi que només necessitava el segon intent simplement es registra (`RECOVERED`).

Dos processos no han d'executar la seqüència alhora, i el vigilant (més avall) no ha de desar l'estat a mig fer. Per això cada
canvi té un sol `flock` sobre `screen-change.lock` a la carpeta d'execució de la pròpia sessió (`$XDG_RUNTIME_DIR/osyr`); els usos
dins d'un mateix procés compten com un. Un canvi que no el pot aconseguir en `LOCK_WAIT` (15 s) no envia res i respon `BUSY`: les
ordres diuen `SCREENS_BUSY` («S'està executant un altre canvi de les pantalles; no s'ha canviat res»). Dos fitxers petits a la mateixa
carpeta porten fets d'un procés a un altre: `screen-failed.json` (l'identificador del procés i un termini `FAILED_KEEP` = 30 s endavant al
rellotge monòton de la màquina) diu que un canvi ha fallat, i `screen-dark.json` llista les pantalles que una seqüència ha apagat,
fins que tenen l'alimentació de nou. Si una seqüència s'interromp (SIGTERM es converteix en una excepció durant ella, de manera que el `finally`
s'executa; SIGKILL no ho pot ser), la llista es queda, i `recover_dark()` encén l'alimentació d'aquestes pantalles a la següent arrencada del vigilant i
cada cop que no hi ha cap pantalla il·luminada (`DARK_RECOVERED`). Les pantalles fosques sense aquesta llista són l'apagat del programa d'inactivitat
(`output * power off`, [[desktop#idle]]) i es deixen estar. Els fitxers es llegeixen com a no fiables: han de ser fitxers normals del
mateix usuari, petits i no enllaços.

**La disposició de les pantalles.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screenlayout.py}} (`osyr screen layout`)
recorda, per a cada *conjunt* de pantalles connectades, el que la persona ha fet: cada pantalla encesa o apagada, el mode, l'escala,
la rotació i la posició, i quins escriptoris (àrees de treball de sway) són a quina pantalla. Una pantalla es coneix per la marca, el model
i el número de sèrie de `swaymsg -t get_outputs` (pel nom del connector, com `eDP-1`, quan són buits o
«Unknown»); un conjunt és la llista ordenada d'aquestes, de manera que un portàtil sol i el mateix portàtil en una taula amb el seu monitor són dues
disposicions. El servei és `osyr screen layout watch`, arrencat per la configuració de sway. Torna a posar la disposició recordada
a l'inici de l'escriptori i cada cop que s'endolla o es treu una pantalla, i segueix els esdeveniments `output`
i `workspace` del mateix sway (`swaymsg -t subscribe`), de manera que es veu qualsevol manera de canviar una pantalla: `osyr ui display`, una
ordre `swaymsg`, o un escriptori mogut a mà. Una ràfega d'esdeveniments és un sol desat, fet `DEBOUNCE` (1,5) segons després de
l'últim (un canvi de les pantalles fet per OSYR mateix té el bloqueig de dalt, i el vigilant no desa mentre un altre procés el té:
`WAIT_OWN_CHANGE`, i torna a mirar després de la propera calma). `osyr ui display` també demana un desat a l'instant (`note_change`), de manera que un canvi es conserva fins i tot quan el vigilant no
està en marxa. El pas que veu un endoll o un desendoll aplica la disposició recordada del conjunt nou i mai no desa abans,
perquè la col·locació dels escriptoris que fa sway no és una elecció de la persona; un `swaymsg reload`, que OSYR mateix fa per
al tema i el zoom, es tracta de la mateixa manera.

La disposició recordada també es torna a posar mitjançant `outputset.change`. Si aquest canvi ha FALLAT (el seu o el `screen-failed.json` d'un altre procés), el que sway
mostra aleshores no és l'elecció de la persona: mentre les pantalles continuïn exactament així, el vigilant no desa res i registra `KEPT_AFTER_FAILED`, i el primer
canvi que la persona fa després es desa com sempre. Si un altre procés tenia el bloqueig i no s'ha enviat res, la disposició es torna a posar després de la propera calma (`BUSY`).

Dues regles ho mantenen segur. Una disposició recordada que apagaria totes les pantalles connectades no s'aplica mai (aquesta part
s'ignora), i després de cada aplicació, si no hi ha cap pantalla encesa *i il·luminada* (encesa amb l'alimentació posada), les pantalles que OSYR mateix ha enfosquit
tornen a tenir alimentació i, si això no basta, s'encén la interna (`eDP`, `LVDS` o `DSI`) o, si no, la primera que és apagada
(`NONE_ON_FIXED`; `NONE_LIT` quan hi ha pantalles enceses, cap és il·luminada i OSYR no hi pot fer res).
I el fitxer no és de fiar: l'estat és `~/.config/osyr/screen-layouts.json` (0600, escrit sencer i mogut
al seu lloc; com a màxim `MAX_SETS` = 16 conjunts, i es descarta el que fa més temps que es va fer servir), cada camp es comprova en llegir,
les ordres de sway es construeixen com a llistes d'arguments i mai per una shell, i un fitxer que no és nostre o que no es pot
llegir es posa a part com a `screen-layouts.json.bad`. Quan apareix una pantalla que sway mostra connectada però inactiva (vista en un
portàtil de 2014 el controlador gràfic del qual es va negar a encendre un monitor endollat amb la sessió oberta), el vigilant prova
una vegada, per a aquella aparició, la seqüència d'alimentació de `screencmd.bring_on` (més avall, ara `outputset.change`), tret que la disposició recordada digui que la
pantalla és apagada (`Watcher.hotplug`). `osyr screen layout [show]` diu què es recorda per a les pantalles
connectades ara i `osyr screen layout forget` ho oblida; la línia del registre té recomptes i la marca i el model de les pantalles, mai
un número de sèrie ni el nom d'un escriptori. Les comprovacions són a `tests/screenlayout_cases.py` (un sway de mentida) i a la
secció `[screen-layout]` de `tests/vm-checks.sh` (el sway real de la imatge, amb la seva única pantalla virtual).

**Pantalles pel nom.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py}} és `osyr screen list|on|off|move`:
la persona (o l'assistent, per veu) anomena una pantalla amb paraules corrents, «laptop» (la interna), «monitor»,
«monitor 2», o el nom propi de sway (`HDMI-A-1`). `list` dona el nom curt de cada pantalla, si és encesa o apagada, la mida i els escriptoris; `off`
no apaga mai l'última pantalla encesa; `move ESCRIPTORI QUINA` mou un escriptori (o `all`) a aquesta pantalla. Són
reversibles, de manera que l'assistent les executa sense preguntar. Canvien sway només en temps d'execució (no s'escriu res al
fitxer d'`osyr ui display`), i el vigilant les desa com a elecció de la persona. `on` comprova que la pantalla s'hagi encès de
debò; {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py#bring_on}} ara li ho demana a `outputset.change`
(la seqüència de dalt: l'alimentació de les altres pantalles apagada, un segon, enable, dos segons, torna a encendre-les, sempre en un
`finally`). Si això també falla, la resposta és `SCREEN_NOT_ON`, mai «fet»; `off` es comprova de la mateixa manera
(`SCREEN_NOT_OFF`); i quan un altre canvi té el bloqueig, tots dos diuen `SCREENS_BUSY`. `off` també es nega quan la pantalla és l'última *il·luminada*, no només l'última encesa (`SCREEN_LAST_ON`). El registre només té noms de connectors i recomptes
(`screen output`: `ON_RETRY`, `ON_RECOVERED`, `ON_FAILED`, i amb un prefix per a qui crida: `LAYOUT_`, `DISPLAY_`, `ZOOM_`, `HOTPLUG_`, `FALLBACK_`;
`POWER_STILL_OFF`, `DARK_RECOVERED`, `SCREENS_BUSY`).

## Inactivitat, bloqueig i son {#idle}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py}} conté els ajustos, i {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} fa la feina:

| Ordre | Ajust (a `~/.config/osyr/idle.conf`) | Per defecte |
| --- | --- | --- |
| `osyr ui lock [minuts\|off]` | `LOCK_MINUTES` (1-240) | 20 |
| `osyr ui screen-off [minuts\|off]` | `SCREEN_OFF_MINUTES` (1-240) | 5 minuts després del bloqueig |
| `osyr ui suspend [minuts\|off] [--battery\|--plugged]` | `SUSPEND_BATTERY_MINUTES`, `SUSPEND_PLUGGED_MINUTES` (5-480) | 30 cadascun |
| `osyr ui suspend now` | cap: suspèn a l'instant | n/d |
| `osyr ui lid [suspend\|lock\|nothing] [--plugged]` | el de logind, a `/etc/systemd/logind.conf.d/50-osyr-lid.conf`, escrit per un ajudant de root; amb bateria la tapa sempre suspèn, només `--plugged` pot bloquejar o no fer res | suspendre |

L'ajudant de root que hi ha darrere del paràmetre de la tapa es crida mitjançant {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#run_helper}}: `sudo -n` sense contrasenya, una línia JSON de tornada, i una resposta de fallada (`ADMIN_FAILED`) si no es pot executar o no contesta dins de `timeout` segons (60 per defecte; altres ordres que fan servir el mateix ajudant, com `osyr bt reset`, en passen un de més llarg: 150 davant dels 120 de l'ajudant mateix).

El fitxer només conté números simples. `osyr-idle` el llegeix amb `sed` (mai l'executa), en construeix una línia d'ordres de **swayidle**
i la fa amb `exec`; quan canvia un temps, `idle.relaunch` torna a arrencar swayidle. Desactivar el bloqueig
necessita la contrasenya de l'administrador. swayidle el compila {{file:package/swayidle/swayidle.mk}}.
Abans de suspendre automàticament, `osyr-idle suspend` pregunta a `osyr ui idle-busy`, que ho rebutja mentre hi ha una trucada, una gravació de pantalla o de
reunió, una gravació de veu, una actualització que s'està escrivint, o un inhibidor de son d'un programa actiu
(`idle.busy`). Una màquina virtual mai no dorm per si sola. Com passa llavors el bloqueig s'explica a
[[login-and-session#lock]].

`osyr ui suspend now` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#suspend_now}}) suspèn l'ordinador a l'instant. Executa `sudo -n /usr/bin/systemctl suspend`, l'única ordre que `/etc/sudoers.d/zz-osyr-power` deixa executar sense contrasenya a cada persona (els membres d'`osyr-people`); la imatge no té polkit, així que `systemctl suspend` sol respon "Access denied". La pantalla es bloqueja amb `osyr-sleep-lock.service`, que s'executa abans de cada suspensió ([[login-and-session#lock]]). L'ordre torna quan l'ordinador es desperta. Amb `--battery` o `--plugged` respon `USAGE`; si no es pot suspendre, respon `SUSPEND_FAILED`.

## Gravació de pantalla {#recording}

`osyr screen record start|stop|status` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screen.py}}) grava amb **wf-recorder**
({{file:package/wf-recorder/wf-recorder.mk}}); `--area` fa servir **slurp** ({{file:package/slurp/slurp.mk}}) per triar una
regió. Les regles, del mòdul mateix: una banda vermella ha de ser a la pantalla tot el temps (una segona barra de sway,
`osyr-rec`, definida a {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}} i mantinguda correcta per
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-recbar}}); si no es pot mostrar, no es grava res; i si deixa de mostrar-se, la
gravació s'atura al cap d'uns segons. El límit és de 30 minuts per defecte i 240 com a màxim, i s'atura quan queda menys d'1 GiB
lliure. El vídeo és un `.webm` a `~/Videos` (VP8 i Opus: sense H.264, per motius de llicència); la taxa de fotogrames depèn
del processador. Amb més d'una pantalla encesa, es grava la que té el focus (la primera si cap no el té).
El gravador és un programa propi, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-screenrec}}, que sobreviu a l'ordre.
`osyr-recbar`, quan es desperta després que swaybar l'aturés mentre la banda estava amagada, deixa passar una volta abans de
jutjar, per no amagar la banda d'una gravació que tot just comença. La mateixa banda també es mostra durant les reunions gravades i les trucades privades amb càmera o pantalla compartida.

## Accessibilitat {#a11y}

`osyr a11y` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py}}) té `read`, `stop`, `zoom`, `contrast`, `font`, `apply` i `status`. Els ajustos són a
`~/.config/osyr/a11y.json` (`zoom`, `contrast`, `font`).

- **Zoom** (d'1,0 a 3,0) multiplica l'escala de cada pantalla; l'escala base es recorda per sessió. Les escales passen
  per `outputset.change` com cada ajust de pantalla ([[desktop#verified]]); si una pantalla no ha aplicat la seva escala, l'
  ordre respon `SCREEN_NOT_CHANGED` («el zoom està desat, però les pantalles no han canviat; vindrà amb el proper
  inici de sessió»), i `SCREENS_BUSY` quan s'estava executant un altre canvi de les pantalles.
- **Contrast** escriu `~/.config/sway/config.d/40-osyr-a11y.conf` (text i números fixos), recarrega sway, fa un senyal als
  terminals oberts perquè canviïn de paleta, i posa el mode `a11y-contrast` de mako.
- **Font** (tipus de lletra, de 8 a 32, de 2 en 2) canvia els terminals i la barra.
- **Read** (llegir) parla la finestra amb el focus o, amb `--selection`, el text seleccionat. L'origen depèn de la finestra
  (`kind`): un terminal lliura el seu text visible mitjançant la tecla `pipe-visible` de foot, que `a11y` prem amb `wtype`; un
  fitxer de nonce assegura que no es prengui una resposta tardana d'una lectura anterior
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-a11y-take}}); qualsevol altra finestra, inclosa la d'OSYR Browser,
  l'escriu en segon pla el model de visió local. Es diuen com a màxim 8.000 caràcters. Abans de fer aquesta imatge s'aplica la regla de tota imatge de la pantalla: mentre
  hi pugui haver una contrasenya (la finestra de la caixa, una contrasenya mostrada, una pàgina del navegador que la caixa ha
  omplert) o una trucada mostri vídeo, `read` s'hi nega (`A11Y_HIDDEN`), perquè una pàgina pot dibuixar la contrasenya que
  se li ha donat.

:::why
El que es llegeix en veu alta va de la pantalla a la veu i mai al model: l'ordre només respon amb recomptes, i
la seva traça conté els mateixos recomptes. A la pantalla bloquejada `read` només diu que és bloquejada
(`lockscreen.is_locked`, `lockscreen.spoken`), mai el que hi ha darrere.
:::

## Els paquets ajudants de Wayland {#packages}

Programes petits compilats a partir de `package/` per Buildroot (com es compila un paquet: [[build-and-image]]): {{file:package/mako/mako.mk}}
(notificacions), {{file:package/swayidle/swayidle.mk}} (inactivitat), {{file:package/grim/grim.mk}} (captures),
{{file:package/slurp/slurp.mk}} (triar una regió), {{file:package/wtype/wtype.mk}} (escriure i prémer tecles mitjançant un
teclat virtual; el lector i `osyr app type` el fan servir), {{file:package/wl-clipboard/wl-clipboard.mk}} (`wl-copy`,
`wl-paste`), {{file:package/wl-mirror/wl-mirror.mk}} (fer mirall d'una pantalla), {{file:package/wf-recorder/wf-recorder.mk}}
(gravar), i els tres paquets de tipus de lletra anteriors.

## Previsualitzar l'aspecte {#preview}

{{file:scripts/look-preview.sh}} (amb {{dir:scripts/look-preview/}}) construeix imatges PNG de cada aspecte a partir dels fitxers de
configuració reals, en un contenidor Docker amb sway en marxa sense pantalla. Necessita Docker i no forma part de la imatge ni de les
proves; les imatges són per a la documentació.

## El que això no fa {#limits}

- L'aspecte només canvia valors fixos i llistats; no hi ha cap color ni tipus de lletra personalitzat.
- El zoom i el contrast s'apliquen a la sessió en marxa; fora d'una tenen efecte al proper inici de sessió.
- El porta-retalls només conserva text, i pot descartar una sola paraula innocent que sembli una clau.
- Les finestres que es tornen a obrir són només terminals i les vistes de l'assistent, sense el que hi havia a dins.
- Llegir en veu alta funciona per als terminals i, lentament, altres finestres (també la del navegador) mitjançant el model de visió; no llegeix
  el que hi ha darrere d'un bloqueig.
