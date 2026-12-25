---
id: when-you-forget-your-password
title: Qué ocurre cuando olvidas tu contraseña
summary: El «Forgot your password?» de la pantalla de entrada, la frase de recuperación en una consola de texto, y lo que un administrador puede y no puede hacer sin la frase.
commit: 4d608411
---

Este recorrido empieza en la pantalla de entrada de un OSYR **instalado**, cuando una persona no recuerda su contraseña. Hay
dos caminos. Con la **frase de recuperación** (los 14 grupos de letras y números que se mostraron, una sola vez, cuando se creó la
cuenta) no se pierde nada. Sin ella, un administrador puede dar a la persona una contraseña nueva, pero los archivos antiguos
siguen bloqueados. Los nombres en negrita son los programas que actúan en cada paso. Por qué los archivos están bloqueados con la contraseña
se explica en [[people-and-homes]].

## Camino 1: la persona tiene la frase {#phrase}

1. En la pantalla de entrada ([[when-you-log-in]]) la lista de nombres tiene una opción más al final, **Forgot your
   password?** (¿Olvidaste tu contraseña?) (`self.users + [self.w["forgot"]]` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}). La persona baja
   hasta ella y pulsa Intro.
2. **osyr-greeter** escribe un pequeño archivo de marca (`recover`) y termina. Eso termina **greetd**, y así termina
   a propósito la pantalla gráfica.
3. **osyr-getty** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}) ve que [[glossary#greetd|greetd]] terminó y que la marca existe. Esto no es
   un fallo, así que no recurre al inicio de sesión de texto con su mensaje «screen not available» (pantalla no disponible). Detiene la
   sesión de usuario propia de la pantalla, cambia la primera consola a texto, la limpia, y ejecuta la consola de recuperación como root,
   leyendo y escribiendo en esa misma consola.
4. La consola es `recover_console` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#recover_console}}. Imprime un título y
   una breve explicación en el idioma de la pantalla de entrada (los siete idiomas de OSYR están en `console_words`) y pide el
   **nombre de usuario**. Una respuesta vacía la termina; un nombre que no está en la lista de personas se rechaza (`no_person`).
5. Antes de pedir la frase, la consola pregunta a [[glossary#pam|PAM]] si esta cuenta puede recuperarse siquiera
   (`recover_account_ok`). El servicio PAM usado es {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, estrecho a propósito:
   - `auth` es `pam_deny.so`: **nadie se autentica por él**, la frase es la prueba;
   - `account` pide solo que la persona esté en `osyr-people`, no esté bloqueada por `pam_faillock.so`, y no esté bloqueada ni
     caducada en `/etc/shadow` (`pam_unix.so`);
   - `password` y `session` también son `pam_deny.so`: este servicio no puede cambiar una contraseña mediante PAM y nunca abre
     una sesión, y nunca carga `pam_osyr_home.so`.

   Si la cuenta se rechaza, la persona ve `ACCOUNT_LOCKED` y puede probar con otro nombre.
6. La consola pide la **frase de recuperación** (escrita oculta). `secret_of` en
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#secret_of}} comprueba primero su forma: los espacios, los guiones y las mayúsculas no
   importan, `O`, `I` y `L` se leen como `0`, `1` y `1`, debe haber 14 grupos de 4, y un pequeño valor de comprobación dentro de
   la frase detecta un error al teclear. Una frase con una errata se rechaza aquí («check the 14 groups and type it
   again», comprueba los 14 grupos y escríbela de nuevo) y **no se cuenta** para el límite de frecuencia del paso 8 (ni siquiera se llama al ayudante).
7. Pide la **contraseña nueva** dos veces (`_new_password`; al menos 12 caracteres; el ayudante rechaza luego una débil). La
   consola se rinde tras tres rondas (`tries=3`) o tras 300 segundos de silencio (`timeout`).
8. La consola lanza **osyr-homekey recover** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, código en
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) y escribe el nombre, la frase y la contraseña nueva en su entrada
   estándar, nunca en una línea de órdenes. `Homekey.cmd_recover` del ayudante
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_recover}}):
   - vuelve a comprobar que el nombre es una persona y que la cuenta no está bloqueada (`account_refusal`);
   - aplica el límite de frecuencia para esta persona y esta clase de intento (`tries_allowed`): 5 intentos erróneos en 15 minutos, luego
     uno por minuto. Pasado eso la respuesta es `RATE_LIMITED` y la consola deja de preguntar;
   - abre el sello del **protector de recuperación** del [[glossary#key-file|archivo de clave]] con la frase (`unwrap`, [[glossary#argon2id|argon2id]] y ChaCha20-Poly1305,
     unos 2 segundos a propósito). Una frase equivocada es `BAD_SECRET` y se cuenta;
   - comprueba que la contraseña nueva es lo bastante fuerte, y luego llama a `Homekey.change_password`: añade un [[glossary#protector|protector]] de contraseña nuevo
     sellado con la contraseña nueva, ejecuta `chpasswd`, y solo entonces quita el protector de la contraseña antigua. Un corte de luz
     en medio siempre deja una contraseña que abre la carpeta personal. Mantiene el `must_change` del archivo de clave como estaba
     (`clear=False`): la frase usada puede ser la que vio un administrador, así que a una persona que todavía tenía que elegir su
     propia contraseña y frase se le pide en el siguiente inicio de sesión como antes ([[people-and-homes#must-change]]).
9. La clave propia de la carpeta personal nunca cambia, así que **no se vuelve a cifrar nada de la carpeta personal** y no se pierde ningún archivo. La contraseña antigua
   simplemente deja de abrirla. Como en todo cambio de contraseña, el cambio se anota para la otra ranura del sistema
   antes de que se ejecute `chpasswd`, y se lleva a esa ranura después, de modo que no siga aceptando la contraseña antigua tras un
   reinicio (`then_stale_other`; véase [[updates]]).
10. Si todo sale bien, la consola borra la cuenta de inicios de sesión fallidos de la persona (`reset_faillock`: `faillock --user NOMBRE --reset`).
    Sin eso, los intentos erróneos hechos con la contraseña olvidada podrían bloquear la nueva. Dice «Your new
    password is ready» (Tu contraseña nueva está lista) y espera a Intro.
11. **osyr-getty** termina y systemd lo vuelve a lanzar: vuelve la pantalla de entrada, y la persona inicia sesión con la contraseña
    nueva como en [[when-you-log-in]].

La frase sigue siendo válida. Si una persona quiere una nueva, `osyr people recovery` la sustituye (esto es `cmd_recovery`; después de
eso la frase antigua deja de funcionar).

:::why
La recuperación se ejecuta en una consola de texto, como root, lanzada por `osyr-getty`, y no dentro de la pantalla gráfica. La
pantalla no tiene privilegios a propósito: es una cuenta sin contraseña, sin carpeta personal y sin red. Un paso que necesita
root y maneja una [[glossary#recovery-phrase|frase de recuperación]] no pertenece a ella. El coste es que la pantalla termina un momento; la ganancia es
que el código de la pantalla nunca ve una frase.
:::

## Camino 2: sin frase, un administrador restablece {#reset}

Si la frase también se ha perdido, nadie puede abrir los archivos: la clave que los abre está sellada solo por la
contraseña y la frase, y no hay copia del administrador ([[people-and-homes#recovery]]). Lo que un administrador
puede hacer es empezar de nuevo con la persona.

1. Un administrador, en una terminal, ejecuta `osyr people password NOMBRE` (`password` en
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#password}}). Imprime con claridad que los archivos de la persona se pierden para ella,
   que se apartan **todavía cifrados**, y que el «forgot password» de la pantalla de entrada es mejor si la frase
   existe. Pregunta `[y/N]`.
2. **osyr** lanza **osyr-people-root** con `sudo`; sudo pide la contraseña propia del administrador
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}}). `root_password` se niega a restablecer a **uno mismo** (`SELF`: usa `passwd`)
   y pide la contraseña nueva dos veces.
3. Dentro del cambio que se anota para la otra ranura (`accounts_changing`), el ayudante
   **osyr-homekey reset** (`Homekey.cmd_reset`) se niega mientras la persona tiene la sesión iniciada (`BUSY`), luego termina cualquier programa suyo y quita la clave
   si sigue en el kernel ([[people-and-homes#sweep]]), y mueve la carpeta personal antigua **y su archivo de clave juntos** a `/home/.osyr-removed/NOMBRE-FECHA-HORA`. Si la frase
   aparece más tarde, esa carpeta todavía se puede abrir con ella.
4. `cmd_reset` llama entonces a `make_home` como para una persona nueva: una carpeta personal nueva, vacía y cifrada, un archivo de clave nuevo con una frase de
   recuperación nueva, y `must_change=True`, como para una persona que añade un administrador: la contraseña la eligió un
   administrador, no la persona.
5. La frase nueva se muestra y se comprueban dos grupos de ella (`confirm_phrase`, con `temporary=True`), como en
   [[when-a-person-is-added]]: es temporal, y **osyr** lo dice: «At the next login NAME chooses a password of
   their own and gets a recovery phrase of their own: the ones shown here then stop working.» (En el siguiente inicio de sesión NOMBRE elige una contraseña propia y recibe una frase de recuperación
   propia: las que se muestran aquí dejan entonces de funcionar.)
6. La persona inicia sesión con la contraseña que eligió el administrador. **osyr-homekey open** informa de `must_change`, así que
   **osyr-session** lanza `forced_change_main` antes del escritorio: la persona debe elegir una contraseña propia,
   no la misma otra vez (`SAME_PASSWORD`). `osyr-homekey passwd` sustituye entonces también la frase de recuperación y borra
   la marca en la misma escritura, y la persona ve su propia frase nueva una vez y escribe dos grupos de vuelta. Si deja
   la contraseña vacía o falla cinco veces, la sesión termina.

Una persona cuya carpeta personal se hizo antes de la v0.60 (una carpeta sencilla, sin archivo de clave) es más simple: solo cambia la contraseña de la
cuenta, no se mueve nada, y `osyr people password` lo dice en su resultado.

## Lo que un administrador no puede hacer {#limits}

- Un administrador **no puede** leer los archivos de una persona, ni devolver la contraseña antigua: no existe ninguna copia de la clave fuera de
  los dos protectores sellados.
- Un administrador **no puede** restablecer su propia contraseña con la orden; necesita la frase, u otro
  administrador.
- Una persona que no tiene ni la contraseña ni la frase pierde sus archivos. El restablecimiento conserva la copia cifrada solo para
  que una frase encontrada más tarde siga funcionando.

Las pruebas de los dos caminos están en `tests/login_cases.py` (la consola) y `tests/homekey_cases.py` (`recover`,
`reset`), ejecutadas con el kernel falso descrito en [[tests-and-bench]].
