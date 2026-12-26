---
id: when-you-log-in
title: Qué ocurre cuando escribes tu contraseña en la pantalla de entrada
summary: Paso a paso, de la lista de nombres a tu escritorio: osyr-getty, greetd, la pantalla dibujada en una terminal, las comprobaciones de PAM, la clave de tu carpeta personal que va al kernel, y osyr-session arrancando sway.
commit: acdc79aa
---

Este recorrido es el inicio de sesión de cada día en un OSYR **instalado**: el ordenador ha arrancado, el volumen cifrado de `/home`
está abierto y la pantalla de entrada muestra las personas del ordenador. (En la memoria USB no hay contraseña: su única
persona inicia sesión automáticamente, paso 1 de abajo.) Los nombres en negrita son los programas que actúan en cada paso.

## Antes de tocar una tecla {#before}

1. **osyr-getty** se ejecuta en la primera consola, [[glossary#tty1|tty1]], en lugar del `agetty` de siempre
   (lo arranca `getty@tty1.service.d/autologin.conf`). Decide cómo inician sesión las personas: en la memoria USB, un inicio de sesión
   automático como `osyr`; en un disco instalado, siempre una contraseña. Véase {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}.
2. Espera a una tarjeta gráfica real, hasta 45 segundos (`gpu_ready`): en un ordenador lento la tarjeta puede aparecer después de que
   haya empezado el inicio de sesión.
3. Ejecuta `osyr-homekey sweep`, que quita del kernel la clave de cada persona que no ha iniciado sesión, y
   se asegura de que cada carpeta personal tenga modo 0700 (`close_home`). Nada de esto lee dentro de una carpeta personal.
4. Escribe la lista de personas en `/run/osyr/login-users`, leída solo de `/etc/passwd` y `/etc/group`, y arranca
   **greetd** con {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.
5. [[glossary#greetd|greetd]] arranca la pantalla, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}, como la cuenta
   `osyr-greeter`: una cuenta sin contraseña, sin carpeta personal y sin acceso a la red. La pantalla primero pone un filtro a sus
   propias llamadas al sistema (`restrict_sockets` en `login.py`), luego arranca **cage** (una pantalla gráfica de una sola ventana) con la
   terminal **foot** a pantalla completa, y dibuja dentro la pantalla de entrada: el logo, el reloj, la lista de nombres. Sus
   colores, idioma y teclado vienen de `/var/lib/osyr/login-look.conf`, una copia que escribió la última sesión; la pantalla
   nunca lee la carpeta personal de nadie. La lista de nombres se vuelve a leer cada 2 segundos, así que una persona añadida o quitada entretanto aparece al momento ([[login-and-session#greeter]]).
6. La pantalla toca un archivo «ready» cada 5 segundos. **osyr-getty** lo vigila: si la pantalla no aparece
   en 3 minutos, o deja de responder durante 60 segundos, detiene greetd y da en su lugar el inicio de sesión de texto. Siempre
   hay una forma de entrar.

## Eliges tu nombre y escribes tu contraseña {#type}

7. Eliges tu nombre con las flechas o Tab y pulsas Intro (con una sola persona, la pantalla va directa a la
   contraseña). Cada carácter se muestra como un asterisco.
8. Cuando pulsas Intro, la pantalla llama a `login()` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#login}}.
   Habla con greetd por un socket local con pequeños mensajes JSON: `create_session` con tu nombre y luego, cuando greetd
   pide el secreto, `post_auth_message_response` con tu contraseña. La pantalla olvida la contraseña justo después.

## Las comprobaciones: PAM {#pam}

greetd entrega la contraseña a [[glossary#pam|PAM]], la biblioteca de Linux que ejecuta las comprobaciones enumeradas en
{{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}}. El `login` de la consola usa la misma lista.

9. **auth**, por orden:
   - `pam_faillock.so preauth`: ¿está esta cuenta bloqueada por demasiadas contraseñas erróneas? Si es así,
     **osyr-login-locked** imprime el motivo en tu idioma y el inicio de sesión se detiene. Los límites están en
     {{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}}: 10 contraseñas erróneas en 15 minutos bloquean la
     cuenta durante 5 minutos.
   - `pam_unix.so` compara la contraseña con `/etc/shadow`. Una errónea se cuenta (`pam_faillock.so authfail`) y
     greetd responde `auth_error`. La pantalla lo dice y, tras la tercera contraseña errónea, espera antes del siguiente intento
     (`backoff` en `login.py`: 5, 10, 15 ... hasta 30 segundos).
   - `pam_faillock.so authsucc` pone a cero la cuenta.
   - `pam_osyr_home.so stash` guarda una copia de la contraseña en la memoria de PAM para el paso 13
     (`pam_sm_authenticate` en {{file:package/osyr-pam-home/src/pam_osyr_home.c}}). La copia se borra por todos los caminos.
10. **account**: la cuenta no está bloqueada ni caducada; eres miembro de `osyr-people` (una cuenta del sistema nunca recibe
    un escritorio); y `pam_osyr_home.so check` ejecuta `osyr-homekey check`, que mira tu [[glossary#key-file|archivo de clave]]
    ([[people-and-homes#key-file]]). Un archivo de clave que falte o esté dañado no detiene aquí el inicio de sesión: tu sesión
    se abrirá bloqueada, y lo dirá (paso 13).
11. La pantalla pide a greetd `start_session` con la orden `/usr/bin/osyr-session --login`, escribe su archivo «session»
    (para que osyr-getty deje de vigilarla), dice que está arrancando y termina.

## Se abre tu carpeta personal {#open}

12. greetd abre ahora la sesión. Se ejecutan los pasos **session** de PAM: límites, entorno, tu idioma desde
    `/etc/locale.conf`, y luego `pam_systemd.so`, que registra la sesión en [[glossary#logind|logind]] (la parte de systemd que
    sabe quién ha iniciado sesión y dónde) y crea tu carpeta de ejecución `/run/user/<uid>`.
    Además arranca tu propio gestor de servicios (`systemd --user`), que lee su lista de servicios ahora, con tu
    carpeta personal todavía cerrada: lo que activaste en ella aún no se ve (el paso 14 lo compensa).
13. Por último, `pam_osyr_home.so open` ejecuta **osyr-homekey open** y escribe la contraseña guardada en su entrada estándar. En
    `cmd_open` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_open}}) el ayudante:
    - vuelve a comprobar la cuenta;
    - abre el sello de la clave de tu carpeta personal con la contraseña ([[glossary#argon2id|argon2id]], luego ChaCha20-Poly1305: unos 2 segundos a propósito);
    - comprueba que el identificador de la clave coincide con tu archivo de clave y con la política de cifrado propia de tu carpeta personal (`give_key`);
    - añade la clave al kernel. Desde este momento se pueden leer los archivos de `/home/<tú>`.

    Si algo de esto falla, la sesión se abre igualmente, pero con `OSYR_HOME_LOCKED=1`, y el paso 14 muestra un aviso en lugar
    de tu escritorio.

## Arranca tu escritorio {#desktop}

14. **osyr-session --login** se ejecuta desde `/usr`, no desde tu carpeta personal
    ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}}). Con una carpeta personal bloqueada muestra «your home could not be
    opened» (no se pudo abrir tu carpeta personal), espera a Intro y termina la sesión. Si un administrador fijó tu contraseña (`OSYR_MUST_CHANGE=1`), primero
    te pide una nueva, no la misma otra vez, y luego muestra tu propia [[glossary#recovery-phrase|frase de recuperación]] nueva, que escribes de vuelta
    en parte (`forced_change_main`, [[people-and-homes#must-change]]); desde entonces la contraseña y la frase del administrador
    ya no abren tu carpeta personal (la clave de la propia carpeta sigue siendo la misma: [[people-and-homes#limits]]). Si todavía se debe una frase de un primer inicio de sesión cortado así, solo pide esa.
    Después arranca tu shell de inicio de sesión.
    Antes, en segundo plano, **osyr-user-units** hace que tu gestor de servicios vuelva a leer su lista, ahora que tu
    carpeta personal está abierta, y arranque lo que activaste y nunca arrancó: tus propios servicios y temporizadores,
    `osyr schedule`, el escucha de llamadas si lo encendiste (`to_start` en
    {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#to_start}}, [[login-and-session#user-units]]).
    También crea la carpeta donde WirePlumber guarda tus volúmenes y dispositivos de sonido, y reinicia WirePlumber
    una vez si falló en esa carpeta porque arrancó antes de que tu carpeta personal estuviera abierta
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#wireplumber_state}}).
15. Tu shell lee `~/.bash_profile` (incluido en {{file:board/osyr/rootfs-overlay/usr/share/osyr/skel/.bash_profile}}),
    que, en tty1, arranca `osyr-session` otra vez, ahora para el escritorio. Lee tu idioma, actualiza los archivos de tu shell
    (`osyr-skel-sync`), copia tu aspecto a la pantalla de entrada en segundo plano (`osyr-login-sync`), espera a la
    tarjeta gráfica, elige un renderizador y arranca **sway** con {{file:board/osyr/rootfs-overlay/etc/sway/config}},
    con su salida guardada en un registro que no puede crecer sin límite (`osyr-logcap`, [[login-and-session#logcap]]).
16. [[glossary#sway|sway]] arranca la barra, las notificaciones, el vigilante del portapapeles, el servicio que recuerda la disposición de las pantallas ([[desktop#screens]]), el que vuelve a abrir las ventanas de tu última sesión (`osyr ui restore watch`, [[desktop#restore]]), el selector de ventanas de Alt+Tab (`osyr-switcher`, [[desktop#switcher]]) y la barra de pestañas del navegador (`osyr-tabbar`, [[falken-apps#tabbar]]), muestra un aviso si el otro navegador no se pudo mantener al día ([[the-box#other-browser]]), y abre `osyr-console` en el primer espacio de trabajo:
    las preguntas del primer arranque si este es tu primer inicio de sesión, y luego el asistente ([[desktop]], [[assistant]]).

## Cuando cierras la sesión {#logout}

17. Pulsas Super+Mayús+E (o escribes `osyr-logout` en el lanzador). **osyr-logout**
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py}}) enumera tus ventanas abiertas, ya que su trabajo sin guardar
    se pierde, con «Cancel» (Cancelar) primero. Cuando eliges «Log out» (Cerrar sesión), escribe una marca en `$XDG_RUNTIME_DIR/osyr/`, para que las ventanas que se cierren desde entonces no se registren como cerradas; luego cierra en orden el otro navegador, Firefox, si está abierto, para que sus ventanas puedan volver la próxima vez (como máximo 15 segundos, [[the-box#other-browser-quit]]), y le dice a sway que salga.
18. sway termina. **osyr-session** encuentra la marca y sale en lugar de dejar un shell en tty1 (solo se deja un shell
    cuando sway no consiguió arrancar, o tras cualquier fallo en la memoria USB; en un ordenador instalado un escritorio que se cae termina la sesión del mismo modo). Se lanzó con `exec`, así que tu inicio de sesión termina con él. Después
    `pam_osyr_home.so` ejecuta **osyr-homekey close**. Si no tienes otra sesión abierta, pide a tus programas restantes
    que terminen, les da hasta 5 segundos, mata lo que quede y quita tu clave del kernel: tu carpeta personal queda
    bloqueada antes de que termine el programa de inicio de sesión ([[people-and-homes#sweep]]). greetd vuelve a mostrar la
    pantalla de entrada, y osyr-getty ejecuta el barrido una vez más, por si algo se quedó.
    Véase [[login-and-session#logout]].

:::why
Cada programa de aquí hace un trabajo pequeño y retiene lo menos que puede. La pantalla no tiene privilegios y nunca ve tu
carpeta personal; greetd y PAM, que son estándar y están muy revisados, deciden si la contraseña es correcta; el módulo de PAM solo
lleva la contraseña de un paso al siguiente; y el único programa que maneja claves, `osyr-homekey`, recibe la
contraseña solo después de que pasaran todas las comprobaciones. Si la parte gráfica se rompe, el inicio de sesión de texto del paso 6 sigue funcionando.
:::

Las piezas con más detalle: [[login-and-session]] y [[people-and-homes]]. Qué ocurre si olvidaste la contraseña:
[[when-you-forget-your-password]].
