---
id: when-a-person-is-added
title: Qué ocurre cuando un administrador añade a una persona
summary: De osyr people add en la terminal al primer inicio de sesión de la persona nueva: sudo, la cuenta, la carpeta personal cifrada, la frase de recuperación y la otra ranura.
commit: 2e7aa764
---

Este recorrido sigue una orden, `osyr people add ana`, escrita por un administrador en un OSYR **instalado**, hasta que
Ana inicia sesión por primera vez. (En la memoria USB la orden se rechaza: la memoria guarda una sola persona.) Los nombres en
negrita son los programas que actúan en cada paso. Qué son las piezas, y por qué una carpeta personal se cifra por persona, está en
[[people-and-homes]]; esta página solo sigue el orden de los acontecimientos.

## Antes de que se ejecute nada {#before}

1. El administrador abre una terminal y escribe `osyr people add ana` (añade `--admin` para hacer a Ana administradora
   también). **osyr** ([[osyr-cli]]) encuentra la orden en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#add}}. Se niega
   a continuar sin una terminal (`NEEDS_TERMINAL`: las preguntas nunca se hacen en el chat, y el asistente solo
   puede ejecutar `osyr people list`) y en la memoria USB (`STICK`). También comprueba ya el nombre
   (`name_refusal` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}}: letras minúsculas, dígitos, `_` y
   `-`, hasta 32 caracteres, que no sea un nombre del sistema ni una cuenta existente).
2. **osyr** llama a `run_root`, que lanza el ayudante de root {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} mediante
   `sudo`. **sudo** pide la contraseña **propia** del administrador, en esta terminal. La regla para el grupo `wheel`
   es `%wheel ALL=(ALL:ALL) ALL` (`/etc/sudoers.d/wheel`): a propósito no hay ninguna regla que se salte la contraseña para
   este ayudante. Quien no sea administrador se detiene aquí (`NOT_ADMIN`).

## Arranca el ayudante de root {#root}

3. **osyr-people-root** comprueba que se ejecuta como root, fija su umask a 0077, desactiva los archivos core y se hace «no
   volcable» (`undumpable`), de modo que ningún otro programa pueda leer su memoria mientras hay en ella una contraseña nueva y una [[glossary#recovery-phrase|frase de recuperación]].
   Después `root_main` en `people.py` lee la orden y llama a `root_add`.
4. `root_add` comprueba, por orden: que esto es un disco instalado; que el disco puede dar una carpeta personal cifrada
   (`encryption_problem`: un ordenador instalado antes de la v0.60 no tiene carpeta para las claves de las carpetas personales, o tiene un `/home` hecho
   sin soporte de cifrado, y se le dice que reinstale); y otra vez el nombre, ahora con los archivos de cuentas reales.
5. Pide la contraseña de Ana, dos veces (`ask_new_password`, tres intentos). La regla (`password_problem`): al menos
   `PASSWORD_MIN_LEN` (12) caracteres, y nada que `factorypw.refusal` rechace (la [[glossary#factory-password|contraseña de fábrica]], el
   nombre, una fila del teclado, una palabra que todo el mundo prueba). La razón es estricta: esta contraseña es también la clave de los archivos de Ana.

## Se crean la cuenta y la carpeta personal {#create}

6. Antes de que cambie nada, `accounts_changing` llama a `accounts_note`, que escribe una línea en el archivo de pendientes de
   `/home` diciendo que las cuentas de esta ranura están a punto de cambiar. Las dos ranuras del sistema ven `/home`, así que si se va la luz
   a mitad la otra ranura sigue enterándose ([[boot-and-slots]]).
7. `create_account` elige el número de usuario (`next_uid`: por encima de cualquier número que haya tenido una persona, de modo que el número de una
   persona eliminada nunca se da a una nueva) y ejecuta `useradd -M -U -u ...` con los grupos `osyr-people` (y
   `wheel` con `--admin`). `-M` significa «no crees carpeta personal»: la crea el ayudante, cifrada desde su primer momento.
8. Se ejecuta **osyr-homekey create** ([[people-and-homes#create]], código en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}).
   La contraseña llega por su entrada estándar; la frase de recuperación nueva vuelve por el descriptor de archivo 3. En `make_home`
   crea el `/home/ana` vacío, sortea una clave aleatoria, da la clave al kernel, fija la política de cifrado en la
   carpeta vacía, escribe el [[glossary#key-file|archivo de clave]] con dos [[glossary#protector|protectores]] (uno sellado por la contraseña, otro por la frase de recuperación),
   copia `/etc/skel` a la carpeta personal mientras la clave está cargada, vuelve a quitar la clave y solo entonces da la carpeta a Ana y fija su contraseña con `chpasswd`. Como un administrador eligió esta contraseña, `create_account` la llama como
   `osyr-homekey create ana --must-change`, y el archivo de clave queda marcado como `must_change`. Después `people.py` fija la contraseña una vez más y quita cualquier caducidad de contraseña (`set_password`).
9. Si algo en los pasos 7 u 8 falla, la cuenta se vuelve a eliminar (`userdel`) y la carpeta personal nueva y el archivo de clave se
   borran: no queda ninguna cuenta que pueda iniciar sesión sin una carpeta personal cifrada.

## La frase de recuperación {#phrase}

10. **osyr-people-root** muestra la frase una vez, en la terminal: 14 grupos de 4 caracteres (`phrase_of`). Al
    administrador se le pide que la escriba en papel y que luego escriba de vuelta **dos** grupos elegidos al azar
    (`confirm_phrase`, `CONFIRM_GROUPS = 2`; Intro muestra la frase otra vez, tres intentos erróneos la detienen). Cuando es correcta
    se borra la pantalla. El texto dice que la frase es **temporal** (`temporary=True`): el administrador se la da
    a Ana junto con la contraseña, y abre sus archivos solo hasta su primer inicio de sesión (paso 16).
11. Si la frase no se confirma, o el administrador escribe `cancel`, `undo_create` quita otra vez la cuenta y la
    carpeta personal, y el resultado es `PHRASE_NOT_CONFIRMED`: no se añade a nadie. OSYR no guarda ninguna copia de la frase y ningún
    administrador puede abrir los archivos de Ana sin ella, así que una frase que nadie anotó sería peor que ninguna cuenta.

Para las instalaciones con guion hay una segunda forma: `--password-file` y `--phrase-file` juntos. Entonces la frase se
escribe en un archivo nuevo con modo 0600 (`write_new_file`) en lugar de mostrarse.

## La otra ranura, y el final de la orden {#slot}

12. `update_admins_record` actualiza la línea `ADMINS=` de `/etc/osyr/install.conf` para que siga al grupo
    `wheel`.
13. Cuando termina el bloque de `accounts_changing`, `accounts_carry` marca la raíz de la **otra** ranura del sistema como desfasada
    (`image.mark_stale`): en el siguiente arranque de esa ranura, **osyr-accounts-merge** fusiona la cuenta nueva antes de cualquier
    inicio de sesión (`osyr update image accounts`, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}). Una persona que está en
    una ranura y no en la otra es exactamente el problema que esto resuelve; las reglas están en [[updates]]. Si no se pudo
    escribir la nota, una alta sigue adelante (una baja se rechazaría).
14. **osyr-people-root** imprime una línea JSON (`{"ok": true, ...}`); **osyr** la convierte en «ana was added. ana logs
    in with that password on the login screen, and there chooses a password of their own and gets a recovery phrase
    of their own: yours then stop opening ana's files.» (se añadió a ana. ana inicia sesión con esa contraseña en la pantalla de entrada, y allí elige una contraseña propia y recibe una frase de recuperación
    propia: las tuyas dejan entonces de abrir los archivos de ana.) La parte del administrador ha terminado.

## El primer inicio de sesión de Ana {#first-login}

15. La siguiente vez que aparece la pantalla de entrada, **osyr-getty** vuelve a enumerar las personas desde `/etc/passwd` y
    `/etc/group`, así que el nombre de Ana está ahí. El recorrido a partir de aquí es [[when-you-log-in]]: contraseña, [[glossary#pam|PAM]], y
    `osyr-homekey open` abriendo el sello de la clave.
16. El administrador eligió la primera contraseña de Ana, así que su archivo de clave lleva `must_change`. Cuando `osyr-homekey open`
    abre el sello de su carpeta personal lo dice, y el módulo PAM pone `OSYR_MUST_CHANGE=1` en su sesión. **osyr-session --login**
    le pide entonces, antes de que arranque su escritorio, su contraseña actual y una nueva propia
    (`forced_change_main` en `login.py`). La misma contraseña otra vez se rechaza (`SAME_PASSWORD`). Primero escribe el
    recordatorio `~/.local/state/osyr/phrase-due` en su carpeta personal (`mark_phrase_due`); luego **osyr-homekey passwd** añade la
    contraseña nueva, y en una última escritura del archivo de clave quita la contraseña del administrador, sustituye el protector de recuperación
    por uno de una **frase nueva** y borra la marca ([[people-and-homes#must-change]]). La frase nueva vuelve en
    la respuesta del ayudante; Ana la ve una vez y escribe dos grupos de vuelta (`own_phrase_step`), y el recordatorio desaparece. Desde
    ahora ni la contraseña ni la frase que vio el administrador abren su carpeta personal (la clave de la propia carpeta sigue siendo la misma: [[people-and-homes#limits]]). Si deja la contraseña
    vacía, la sesión termina y la pregunta vuelve en el siguiente inicio de sesión; si se detiene antes de escribir la frase
    de vuelta, su siguiente inicio de sesión le hace otra (`phrase_due_main`). En una consola de texto los mismos pasos se ejecutan desde
    `/etc/profile.d/osyr-home.sh` ([[login-and-session#session]]). Un restablecimiento hecho por un administrador
    (`osyr people password`) acaba igual; véase [[when-you-forget-your-password]].
17. La carpeta personal de Ana todavía no tiene el archivo `firstboot-done`, así que **osyr-firstboot** se ejecuta una vez para Ana: las preguntas personales
    (idioma, teclado, aspecto, y un asistente propio opcional). Su pregunta de contraseña se salta, porque la
    marca se borró en el paso 16. Las preguntas sobre la propia máquina
    se hacen solo a un administrador y solo una vez por máquina. Véase [[install-and-first-start]].

:::why
La orden se divide en dos a propósito. El frente se ejecuta como el administrador y solo pregunta y muestra; el
ayudante de root hace todo lo peligroso, comprueba cada nombre él mismo y recibe los secretos solo por la entrada estándar. Y
la cuenta nunca queda a medio hacer: cada paso que puede fallar va seguido de su deshacer, y se avisa a la otra ranura
**antes** del cambio, no después, de modo que un corte de luz no pierde nada.
:::

## Qué puede salir mal {#fails}

| Qué ocurre | El código de resultado |
| --- | --- |
| un nombre que no está permitido, o ya usado | `BAD_NAME`, `SYSTEM_NAME`, `EXISTS` |
| la contraseña es demasiado corta o demasiado fácil | `WEAK_PASSWORD` |
| no se eligió contraseña | `NO_PASSWORD` |
| la frase no se escribió de vuelta bien | `PHRASE_NOT_CONFIRMED` |
| una instalación antigua sin claves de carpeta personal | `NO_ENCRYPTION` |
| se ejecuta desde la memoria USB | `STICK` |
| en el primer inicio de sesión, la contraseña del administrador escrita otra vez como la nueva | `SAME_PASSWORD` |

Las órdenes de las personas se prueban sin root con `tests/people_cases.py`, con los dobles de
[[tests-and-bench]] en el lugar del kernel.
