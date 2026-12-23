---
id: security-hardening
title: Endurecimiento y osyr security status
short: Endurecimiento y estado
summary: Las protecciones del propio sistema (cortafuegos, ajustes del kernel, reglas de sudo, programas setuid, carpetas privadas) y la comprobación de solo lectura que dice cuáles se cumplen.
commit: 9db4fdde
---

## Por qué existe esta pieza {#why}

Un ordenador con un asistente local que ejecuta órdenes, varias personas que lo comparten y una red en una cafetería: cada una de estas cosas
es una forma de que algo salga mal. Este capítulo trata de las protecciones del **propio sistema**, las que
están ahí sea quien sea quien use el ordenador, y de la orden que las comprueba.

Dos trabajos, separados a propósito:

1. **Poner las protecciones.** Archivos de configuración sencillos en la imagen: un cortafuegos, ajustes del kernel, reglas para `sudo`, una
   lista cerrada de programas que pueden ejecutarse con derechos extra, reglas de acceso al micrófono y a la cámara.
2. **Decir cuáles se cumplen.** `osyr security status` lee el ordenador en marcha e informa de una puntuación y de lo que falla. No
   cambia nada, no pide nada y nunca envía nada fuera.

Lo que protege al asistente (qué puede ejecutar, cuándo te pregunta) es otro capítulo: [[guards]]. Lo que protege los archivos de
una persona es [[people-and-homes]]. Este capítulo es el suelo bajo los dos.

## El cortafuegos {#firewall}

{{file:board/osyr/rootfs-overlay/etc/nftables.conf}} es el conjunto de reglas de **nftables**, el filtro de paquetes de Linux. Lo
carga {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firewall.service}}, que arranca antes que la red
(`Before=network-pre.target`, sin dependencias predeterminadas), así que nunca hay un momento con todo abierto. La unidad está
activada en la lista de preajustes de la imagen.

Las reglas, en palabras sencillas:

- Todo puede salir (`chain output`, política accept).
- Para lo que **entra**, la política es **drop** (`chain input`). Se deja pasar: el loopback del propio ordenador, las respuestas a conexiones
  abiertas desde aquí (`ct state established,related`), unos pocos tipos de ICMP (los tipos de error, y el ping despacio:
  5 por segundo), el descubrimiento de vecinos de IPv6, los anuncios de routers y las consultas de escucha multicast (IPv6 no funciona
  sin ellos), las respuestas del servidor DHCP y las respuestas de impresoras y escáneres a mDNS. Los paquetes con un estado de conexión
  no válido se descartan.
- El **reenvío** entre redes se descarta (`chain forward`).
- Una puerta más, **`share4`**: un conjunto de pares (subred de casa, puerto) con un tiempo límite. `osyr share` abre un puerto a la
  red de casa mientras se ejecuta, mediante un pequeño programa de root, y el kernel lo cierra solo cuando se acaba el tiempo
  ([[sync-and-sharing]]).

La tabla se llama `inet osyr`; el archivo empieza con `destroy table inet osyr` y la vuelve a crear, así que recargar nunca
toca las reglas de otros programas (contenedores, una VPN). Para abrir algo en local, una persona pone un archivo `*.nft` en
`/etc/nftables.d/` (véase {{file:board/osyr/rootfs-overlay/etc/nftables.d/README}}) y ejecuta
`sudo systemctl reload osyr-firewall`. La unidad usa solo unas pocas opciones de aislamiento (`NoNewPrivileges` y similares) y
dice por qué: un error en esta unidad es un ordenador sin cortafuegos.

:::note
Las llamadas no necesitan abrir nada aquí: el proveedor de telefonía envía las llamadas entrantes por la conexión que OSYR abrió primero, y
eso es una respuesta, que el cortafuegos deja pasar ([[calls]]).
:::

## Ajustes del kernel y de la red {#sysctl}

{{file:board/osyr/rootfs-overlay/etc/sysctl.d/80-osyr-hardening.conf}} lo lee `systemd-sysctl` al arrancar. Cada línea
lleva un comentario que dice lo que cuesta y lo que impide. Los grupos:

| Grupo | Ejemplos | Qué impide |
| --- | --- | --- |
| lo que el kernel cuenta a los programas | `kernel.kptr_restrict`, `dmesg_restrict`, `perf_event_paranoid` | que un programa de la persona conozca direcciones o registros del kernel |
| programa contra programa | `kernel.yama.ptrace_scope = 1`, `fs.suid_dumpable = 0`, `fs.protected_*` | leer la memoria de otro programa, volcados de memoria de programas con privilegios, trucos con enlaces y archivos en `/tmp` |
| cargar código en el kernel | `unprivileged_bpf_disabled`, `kexec_load_disabled`, `sysrq = 0` | que un programa cargue código propio en el kernel, otro kernel, la tecla SysRq |
| red | `accept_redirects = 0`, `send_redirects = 0`, `use_tempaddr = 2`, `ping_group_range` | que un router desvíe los paquetes de este ordenador; una dirección IPv6 estable que siga a la persona; y mantiene `ping` funcionando sin un programa setuid |

Cada clave existe en el kernel de la imagen (una prueba lee el `.config` del kernel), así que ninguna lleva un `-` delante: una clave que falte
debe verse en el arranque, no ignorarse. Los espacios de nombres de usuario **no** se desactivan a propósito: la caja ([[the-box]]) los necesita.

## Derechos de administrador: sudo {#sudo}

En OSYR una persona que es administradora es miembro del grupo `wheel`. Los archivos de
{{dir:board/osyr/rootfs-overlay/etc/sudoers.d/}} deciden lo que `sudo` les permite hacer:

- `00-osyr-defaults`: los ajustes propios de `sudo`, escritos para que no dependan del paquete. Un `secure_path` fijo,
  `env_reset`, `use_pty`, y una contraseña recordada solo para una terminal y como mucho 5 minutos (`timestamp_type=tty`,
  `timestamp_timeout=5`).
- `wheel`: `%wheel ALL=(ALL:ALL) ALL`. Un administrador puede hacer cualquier cosa, **con su contraseña**.
- `zz-osyr-*`: unas pocas órdenes exactas que **no necesitan contraseña**, por grupo y nunca por nombre de persona. Van después de
  `wheel` a propósito, porque `sudo` aplica la última regla que coincide, y la de `wheel` ganaría a estas.

| Archivo | Quién | La orden, y nada más |
| --- | --- | --- |
| `zz-osyr-cron` | todos (`%osyr-people`) | `osyr-crontab`, el crontab propio de la persona |
| `zz-osyr-disk` | todos | `osyr-automount eject *`, un disco montado para ellos |
| `zz-osyr-firewall` | todos | `nft list ruleset`, que solo lee |
| `zz-osyr-power` | todos | `systemctl suspend`, cuando se acaba la batería |
| `zz-osyr-share` | todos | `osyr-share-port open *` y `close *` |
| `zz-osyr-firefox` | todos | `systemctl start --no-block osyr-firefox-update@person.service`: instala o actualiza el otro navegador, con su propia cuenta ([[the-box#other-browser]]) |
| `zz-osyr-homekey` | todos | `osyr-homekey passwd`, `recovery`, `status`: la contraseña y la frase propias de la persona ([[people-and-homes]]) |
| `zz-osyr-settings` | todos, y `wheel` | `osyr-settings-root` con una primera palabra fija (más abajo) |

{{file:board/osyr/rootfs-overlay/etc/pam.d/sudo}} es la copia propia de OSYR del archivo [[glossary#pam|PAM]] de sudo, sin la opción que
acepta una contraseña vacía, y sin línea de clave de la carpeta personal: escribir una contraseña en `sudo` nunca debe abrir la carpeta personal de nadie. Su
línea `pam_wheel.so use_uid` significa que solo un miembro de `wheel` (o root) puede pasar la comprobación de contraseña de `sudo`; las
reglas sin contraseña de arriba se saltan esa comprobación.

### El ayudante de root para los ajustes {#settings-root}

`osyr-settings-root` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root}}) es un programa pequeño que
las personas pueden ejecutar como root mediante `sudo` sin contraseña, y solo con estos argumentos:

| Palabra | Quién | Qué |
| --- | --- | --- |
| `timezone AREA/CIUDAD` | una persona o un administrador | apunta `/etc/localtime` a una zona del tzdata de la imagen |
| `lid suspend\|lock\|ignore` | una persona o un administrador | qué hace cerrar la tapa cuando está enchufado (con batería siempre suspende) |
| `power battery\|auto` | una persona o un administrador | el perfil de energía ahora |
| `bt-reset` | una persona o un administrador | recupera un adaptador Bluetooth que desapareció tras la suspensión (`osyr bt reset`, [[everyday-tools#net-bt]]): ejecuta `osyr-bt-recover reset` y pasa su única línea de JSON; ninguna palabra de quien llama llega a ese programa |
| `login-look THEME ACCENT LANG KEYBOARD` | solo la llamada de un administrador; si no, no hace nada y lo dice | la copia del aspecto en la pantalla de entrada |
| `llama-threads N\|default` | un administrador | hilos para el modelo local |
| `power-limit WATTS\|default` | un administrador | el límite de potencia sostenida del procesador mientras está enchufado: de 1 a 3 cifras ASCII o `default`; ejecuta `osyr sys power limit-apply --set`, que comprueba los márgenes, guarda y aplica ([[diagnostics#power-limit]]) |
| `background pause\|resume` | un administrador | la comprobación diaria de actualizaciones, en pausa como mucho 24 horas |

La regla de sudoers **nunca es el único cerrojo**. El ayudante vuelve a comprobar a quien llama a partir de `SUDO_UID` y de los archivos de cuentas
(`caller`; un nombre dado como argumento nunca es de fiar), comprueba cada palabra (una zona debe ser un archivo compilado real dentro de la
carpeta de tzdata, nunca un enlace que salga de ella), e imprime una línea de JSON. Es la razón de que una persona pueda cambiar la zona
horaria sin ser administradora, y de que una persona no pueda cambiar los hilos del modelo ni el límite de potencia del procesador.

La comprobación `admin.passwordless_rules` ([[security-hardening#status]] más abajo) tiene las mismas reglas, palabra
por palabra, en `PEOPLE_RULES` y `WHEEL_RULES` de `secchecks.py`: una regla añadida a `zz-osyr-settings` debe añadirse
también ahí, o la comprobación falla. La v0.73.0 añadió `bt-reset` a la primera lista y `power-limit` a la segunda.

### Con qué frecuencia pregunta el asistente {#sudo-password}

{{file:board/osyr/rootfs-overlay/etc/osyr/security.conf}} tiene una línea, `SUDO_PASSWORD`: `always`, `task` o `minutes`
(la predeterminada: una vez, y no otra durante 5 minutos). Es la frecuencia con que las órdenes de administrador del *asistente* piden la
contraseña. Se cambia con `osyr sys sudo`, que pide primero la contraseña, de modo que el asistente no puede debilitar su propio
límite ([[guards]]).

El ajuste rige las herramientas del asistente que escriben o editan archivos. Un comando de **shell** como administrador pide siempre la contraseña de nuevo, sea cual sea el valor: cuando acaba, todo lo que dejó en marcha se detiene y `sudo -k` hace que sudo olvide la contraseña ([[guards#fence]]).

## Programas con derechos extra {#setuid}

Un programa con un bit **setuid** o **setgid** se ejecuta con los derechos de su propietario, lo lance quien lo lance. Así funciona `sudo`,
y también así funcionan muchos ataques. Por eso la lista es cerrada:
{{file:board/osyr/rootfs-overlay/usr/share/osyr/privileged-programs.txt}} nombra los pocos que tiene la imagen:
`newuidmap` y `newgidmap` (para contenedores [[glossary#rootless|rootless]]), `sudo`, el ayudante de arranque de D-Bus y `unix_chkpwd` de PAM. El archivo
dice cuáles perdieron el bit y cuándo (`passwd`, por ejemplo, en la v0.60.0: la contraseña de una persona es también la clave de su carpeta personal,
así que solo `osyr-homekey` la cambia). Una línea nueva necesita una razón escrita. Tres cosas comparan la lista con la realidad: una
prueba de la imagen construida, una prueba de la imagen arrancada y la comprobación `admin.privileged_programs` en el ordenador
en marcha.

## Dispositivos y archivos pequeños {#devices}

- {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/71-osyr-uaccess.rules}} marca los dispositivos de sonido, cámara y gráficos con
  `uaccess`: [[glossary#logind|logind]] da acceso a la persona cuya sesión está activa en la pantalla y se lo quita cuando esa
  sesión deja de ser la activa. Por eso a las personas **no** se las mete en los grupos `audio`, `video` o `render`, y una persona que
  ha cerrado sesión, o que está bloqueada tras la sesión de otra, no puede abrir el micrófono ni la cámara.
- {{file:board/osyr/rootfs-overlay/etc/pam.d/sshd}} es el archivo SSH de [[glossary#buildroot|Buildroot]] con un cambio: sin `nullok`, así que una cuenta
  con contraseña vacía no puede iniciar sesión por SSH.
- {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-avahi.conf}} deja que cualquiera *busque* impresoras y escáneres
  mediante Avahi, pero solo root puede *publicar* un servicio: un programa de la persona no puede anunciar nada en la red
  local.

## Carpetas que cierran los programas {#folders}

**Carpetas propias.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ownfolders.py}} conoce las carpetas propias de OSYR y de Falken
dentro de una carpeta personal (`FOLDERS`, como `.config/osyr`). `makedirs` da modo 0700 a cada carpeta que crea (el
`os.makedirs` de Python da el modo solo a la última). `close` se ejecuta como root desde `osyr-getty` en cada arranque y cierra las
que una versión anterior dejó abiertas. Abre cada carpeta por su nombre desde la carpeta personal abierta, sin seguir nunca un enlace, y cambia
el modo a través de la carpeta abierta: un enlace puesto en su lugar no puede llevar a root a otro sitio. La carpeta personal ya es
0700, así que esto es un segundo cerrojo.

**Quién está al teclado.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/seat.py}} responde a «¿quién es la persona que está en
pantalla?» para los servicios que se ejecutan como root sin nadie a quien preguntar. `active_person` pregunta a logind por la sesión local activa en
`seat0` y devuelve la persona, o nada si nadie ha iniciado sesión o solo está la pantalla de entrada. `is_admin` y
`in_group` leen los archivos de cuentas. Nunca mira dentro de una carpeta personal. Lo usa el aviso de actualización ([[updates]]: una actualización es
asunto de los administradores) y también el montador de discos.

## osyr security status {#status}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secstatus.py#status}} es la orden. `secchecks.py` es la lista.

```sh
osyr security status            # a score for each category, and what fails
osyr security status network    # one category
osyr security status --all      # what passes too
osyr security list              # every check and the value it expects; reads nothing
```

### Una lista cerrada de comprobaciones {#checks}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secchecks.py#check}} es un decorador. Cada comprobación tiene un id con su
categoría (`kernel.ptrace_scope`), un título, el valor que espera, una frase de arreglo y una **sonda**: una función pequeña que
lee una cosa y responde `(state, found)`. Hay 62 comprobaciones en siete categorías (`CATEGORIES`):

| Categoría | Comprobaciones | Ejemplos |
| --- | --- | --- |
| boot (arranque) | 11 | carpeta personal cifrada, cifrado de disco fuerte, ninguna forma de saltarse el inicio de sesión en la línea de órdenes del kernel, sin swap en disco |
| kernel | 12 | la mayoría de los ajustes del archivo sysctl de arriba, disposición de memoria aleatoria (ASLR), módulos del kernel firmados |
| network (red) | 8 | cortafuegos en marcha, política drop en entrada y reenvío, nada escuchando, redirecciones apagadas |
| login (inicio de sesión) | 16 | ninguna contraseña de fábrica, bloqueo tras contraseñas erróneas, ninguna contraseña vacía, SSH apagado o solo con claves, la carpeta personal de cada persona cifrada y cerrada |
| admin | 6 | ajustes de sudo fijos, solo las órdenes incluidas sin contraseña, root bloqueado, solo los programas setuid de la lista |
| updates (actualizaciones) | 4 | claves de firma protegidas, solo https, no en modo de pruebas, archivos del sistema de root y cerrados |
| assistant (asistente) | 5 | el modelo escucha solo en este ordenador y solo se llega a él a través de su guardia |

Una sonda responde uno de cuatro estados: `pass`, `fail`, `unknown` (no se pudo leer: «needs sudo» (necesita sudo), o el nombre de una excepción)
y `na` (no se aplica: sin UEFI, sin registro de instalación en la memoria USB, sin SSH). **Una sonda nunca lanza una excepción fuera de
`run`**: una excepción se convierte en `unknown`, y las demás siguen ejecutándose. Cuatro comprobaciones (Secure Boot, un sistema de solo lectura, el kernel
lockdown, los módulos firmados) son `ships=False`: previstas en `docs/SECURITY-PLAN.md` pero no incluidas en la imagen. Aun así leen
el valor real, así que en un OSYR normalmente fallan (o son `na`/`unknown`, como Secure Boot sin UEFI), y la
salida nombra la sección del plan que las cubre (`plan_label`).

### Leer sin tocar {#reading}

Cada sonda lee a través de un solo prefijo, `OSYR_SEC_ROOT` (`P`), de modo que las pruebas y el benchmark pueden ejecutarse sobre un árbol inventado y
nunca sobre la máquina real. Los programas que debe ejecutar (`systemctl`, la lectura del cortafuegos) pasan por una función, `command`: en
un sistema real los ejecuta, con la ruta completa, porque no se fía del `PATH` de la persona; con un prefijo responde solo
a partir de un archivo del árbol. La única regla sin contraseña que usa la comprobación es `nft list ruleset`.

Nunca se pone nada personal en `found`: solo recuentos, números, palabras fijas y nombres de archivos del sistema. Un hallazgo sobre
personas dice cuántas, nunca cuáles. A un administrador se le cuenta sobre todas las personas; a una persona corriente solo sobre su propia
fila, de modo que no se entera de nada sobre nadie más.

### La puntuación {#score}

`summarize` y `score` en `secstatus.py` calculan, por categoría y para todo el ordenador, el **porcentaje de los ajustes
leídos que se cumplen**: aprobados entre (aprobados + fallidos), redondeado al entero más cercano. `unknown` y `na` no cuentan.
El texto dice siempre «this counts settings, it is not a guarantee» (esto cuenta ajustes, no es una garantía). Esta redacción se añadió porque el asistente solía
leer «89/100» como una nota de lo seguro que es el ordenador.

La orden tiene éxito siempre que las comprobaciones se hayan ejecutado. Una puntuación baja no es un error. El único fallo es `NO_SYSTEM`: no existen ni
`/etc/passwd` ni `/proc/cmdline`, como cuando un `OSYR_SEC_ROOT` equivocado se leería, si no, como un ordenador donde
falta todo. Cuando algunas comprobaciones son `unknown` y quien llama no es root, la pista dice que la persona puede ejecutar
`sudo osyr security status` en una terminal para incluirlas, y que el asistente no debe hacerlo.

:::why
La comprobación está hecha para que se la crea. Lee estados, no intenciones; dice «no se pudo leer» en vez de adivinar;
nunca cambia lo que mide; y su puntuación está redactada como un recuento. Una herramienta de seguridad que da 100 por nada es
peor que ninguna.
:::

## Lo que esto no hace {#limits}

- No repara nada. Cada comprobación que falla tiene una frase `fix` que una persona puede seguir.
- Lee ajustes, no comportamientos: no puede saber que un programa está comprometido.
- No cubre las decisiones del propio asistente ([[guards]]) ni el cifrado de una carpeta personal más allá de lo que
  informa el ayudante de claves ([[people-and-homes]]).
- Cuatro protecciones previstas todavía no están en la imagen (arriba).
