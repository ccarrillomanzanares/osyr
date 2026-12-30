---
id: updates
title: "Actualizaciones: código firmado e imágenes nuevas del sistema"
short: Actualizaciones
summary: Cómo llega una versión nueva a un ordenador: etiquetas de git firmadas para el código, un manifiesto firmado para la imagen, la copia archivo a archivo en la otra ranura, el arranque a prueba y el camino de vuelta.
commit: be28ecde
---

## Por qué existe esta pieza {#why}

OSYR no tiene gestor de paquetes ([[the-box]]). Un ordenador recibe una versión nueva de una de dos formas, ambas ejecutadas por `osyr update`:

- **Código**: los scripts, los ajustes y los archivos Python de la carpeta overlay de la imagen (`board/osyr/rootfs-overlay`). Se
  traen del repositorio git del proyecto y se copian sobre el sistema en marcha, normalmente sin reiniciar. Esto
  es `osyr update code`.
- **Imagen**: un sistema entero nuevo, escrito en la *otra* ranura del sistema (A o B, véase [[boot-and-slots]]) mientras la
  actual sigue funcionando. El ordenador lo arranca una vez, a prueba, y solo lo conserva si funciona. Esto es
  `osyr update image`. Existe solo en un OSYR instalado en un disco; la memoria USB tiene una sola ranura.

Tres problemas dan forma al código:

1. **Confianza.** Un ordenador nunca debe instalar algo que el proyecto no haya hecho. Cada versión se firma con una clave que
   no está en el servidor de compilación, y el ordenador comprueba la firma con claves que ya tiene.
2. **Una versión mala no debe dejar el ordenador muerto.** El sistema antiguo queda intacto hasta que el nuevo ha demostrado
   que funciona, y el camino de vuelta es automático.
3. **Personas y contraseñas.** Desde la v0.60 varias personas comparten un ordenador, y cada ranura guarda su propia copia de los
   archivos de cuentas. Una actualización no debe perder una persona añadida, ni una contraseña cambiada, en la otra ranura.

Los dos recorridos siguen una actualización en el tiempo: [[when-an-update-arrives]] y [[when-power-fails-during-update]].

## Las órdenes {#commands}

Las registra `register` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#register}} (las
de imagen, `register` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#register}}). Casi todas necesitan
root; en el chat del asistente la persona escribe `/update`.

| Orden | Qué hace |
| --- | --- |
| `osyr update apply` | la que hay que recordar: en un disco instalado, una versión entera nueva si la hay (`image_apply`), y si no el código (`code_apply`); véase `update_apply` |
| `osyr update undo` | deshace la última actualización: una de código si hay copia de seguridad de ella, y si no la de imagen (`update_undo`) |
| `osyr update code check\|apply\|rollback\|notify` | la actualización de código, por pasos |
| `osyr update image check\|apply\|rollback\|status\|keep` | la actualización de imagen, por pasos; `keep` conserva una versión nueva que no se conservó en su primer arranque |
| `osyr update image confirm\|rearm\|notice\|fallback\|accounts` | no son para personas: las ejecutan las unidades de systemd y el escritorio (más abajo) |
| `osyr update browser status\|notice` | la versión del navegador y si es vieja; el navegador en sí llega con la imagen: [[the-box#other-browser]] |

`apply` y `rollback` preguntan primero: «y/N» en una terminal. Llamadas con `--json` (como hace el asistente) responden
`CONFIRM_REQUIRED` con un token corto, y la orden se ejecuta de nuevo con `--confirm TOKEN`. El token es un hash de lo que
va a ocurrir, así que no puede confirmar otra cosa (`token_for` en ambos archivos).

Toda orden `update` va envuelta por `logged` en `update.py`: los fallos, los cuelgues, los rechazos que solo significan «ahora no» y
cada `apply` con éxito van como una línea JSON a `/home/.osyr-update.log` y al journal (`log_event`). `/home` es
compartido por las dos ranuras, así que el registro sobrevive a la vuelta atrás; `osyr-diag` envía sus últimas líneas ([[diagnostics]]).

## En quién se confía: claves y firmas {#trust}

Tres archivos pequeños de `/etc/osyr/` deciden quién puede firmar y de dónde vienen las versiones:

- {{file:board/osyr/rootfs-overlay/etc/osyr/update-signers}}: las claves públicas que pueden firmar, en el formato «allowed signers»
  de `ssh-keygen`, cada una con sus `namespaces`: `git` para las etiquetas firmadas, `osyr-image` para los manifiestos de imagen.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update-revoked}}: claves retiradas; no se acepta nada de lo que firmaron. La clave
  que firmó hasta la v0.40.0 figura aquí.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update.conf}}: de dónde vienen las versiones (`REPO`, `BRANCH`, `IMAGE_URL`),
  el canal (`release`, el predeterminado, o `main`, sin firmar y solo para desarrollo) y `AUTO_CHECK`. Se puede añadir `FILE_UPDATE=no`
  para apagar la actualización archivo a archivo.

Una dirección de `update.conf` debe empezar por `https://` salvo que el sistema sea de pruebas (`https_only`; un sistema
de pruebas tiene el archivo `/etc/osyr/testing`, que ninguna versión incluye).

:::note
Estos tres archivos **nunca se traen del sistema antiguo** en una actualización de imagen (`NOT_KEPT` en `image.py`):
si no, la copia cambiada de una persona mantendría para siempre de confianza una clave retirada. Solo se quedan las opciones de sí o no `AUTO_CHECK` y
`FILE_UPDATE` de `update.conf` (`CONF_KEPT`, `update_conf`). Una actualización de código trata igual los dos primeros archivos
(`TRUST` en `update.py`).
:::

### Etiquetas firmadas: el código {#code-trust}

`osyr update code` trae el repositorio a `/var/lib/osyr/src` con git y llama a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#verified_tag}}. Toma la etiqueta `v*` más alta que tenga una
firma válida de una clave de `update-signers` (`git verify-tag`, con la lista de revocadas) y lleva su propio nombre
*dentro* del texto firmado (`tag_inside`; una etiqueta firmada servida con otro nombre se salta). Esa etiqueta no debe estar
firmada antes de la última versión aplicada, ni fechada más de un día (`CLOCK_MARGIN`) por delante del reloj del ordenador;
si no, la actualización se rechaza.

El nombre y la fecha de la última versión aplicada se guardan en `/var/lib/osyr/release` (`record_release`). Es un suelo:
una versión firmada antigua que se ofrece de nuevo se rechaza (`NoRelease`); un suelo posterior al reloj lo explica
`floor_problem`.

### El manifiesto firmado: la imagen {#image-trust}

Una imagen se describe con un pequeño archivo de texto, `osyr.img.xz.manifest`, con su firma (`.manifest.sig`). `latest`
descarga ambos y {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#verify}} comprueba la firma con
`ssh-keygen -Y verify` en el espacio de nombres `osyr-image`. El manifiesto contiene la versión, el commit y el sha256 de la
imagen comprimida, de la partición raíz que lleva dentro y (para la actualización archivo a archivo) de la lista de archivos. Una raíz
nunca se conserva si lo que se escribió no coincide con el hash firmado.

El manifiesto también tiene una fecha `EXPIRES`, 90 días después de hacerse (`--days` en `image-manifest.py`). Un ordenador rechaza
un manifiesto caducado (`expired`): sin fecha, un servidor podría mostrar para siempre la misma versión firmada antigua. No se confía
solo en el reloj: `today` toma lo más tardío entre el reloj, la fecha de compilación de la imagen en marcha y la fecha de la
última versión aplicada.

La versión nunca retrocede: `is_newer` pregunta a git si el commit nuevo desciende del instalado. Las imágenes compiladas
antes de que el historial del repositorio se reiniciara el 12 de noviembre de 2026 se comparan por fecha.

## Actualizaciones de código: fusión a tres bandas {#code}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_apply}} copia los archivos del overlay que cambiaron. La
persona puede haber editado algunos, así que para cada archivo `plan` compara la **base** (el commit instalado),
lo **nuevo** (la versión) y lo **actual** (el archivo en el disco):

| Situación | Resultado |
| --- | --- |
| solo lo cambió la versión | se instala el archivo nuevo |
| solo lo cambió la persona | se conserva |
| lo cambiaron los dos | se conserva el archivo de la persona, el nuevo queda a su lado como `<archivo>.osyr-new`; pero en `update-signers` y `update-revoked` gana el nuevo |
| la versión lo quitó | se quita si no se tocó, se conserva si la persona lo cambió |

Antes de tocar nada, los archivos antiguos se copian a `/var/lib/osyr/updates/<fecha>/` con un `manifest.json`;
`code_rollback` los devuelve tal como estaban (propietario, modo, enlaces). Los archivos se escriben con un nombre temporal y se mueven a su
sitio (`write_file`), de modo que un script nunca queda a medio escribir. El commit en el que está el código, `/var/lib/osyr/code-commit`
(`CURRENT`), se sustituye de la misma forma con `write_current`, volcado al disco junto con su carpeta, de modo que un corte de luz deja
el commit antiguo o el nuevo, nunca un archivo vacío. No se lee ni se escribe nada bajo `home/`: root nunca trabaja en
la carpeta de una persona (`USER_AREA`). Los cambios que necesitan una imagen nueva (kernel, `package/`, el [[glossary#defconfig|defconfig]]) solo se enumeran
(`IMAGE_PATHS`; el script de firma de la versión es uno de ellos).

Después `go_live` pregunta a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py#plan}} qué debe ocurrir para que no
haga falta reiniciar:

- la mayoría de las órdenes, bibliotecas y ajustes se leen en cada uso: no hay nada que hacer;
- algunos servicios se reinician (`SERVICE_FILES`: el modelo, el cortafuegos, los servicios de energía...);
- partes de la sesión ([[glossary#sway|sway]], la barra, el bloqueo por inactividad, las notificaciones, el chat) se escriben en `/run/osyr/session-reload`,
  y el chat las vuelve a lanzar cuando regresa de `/update` (`SESSION_FILES`);
- todo lo que se lee en el arranque (`REBOOT_PREFIXES`) **y cualquier archivo que no conozca** pide un reinicio, que es lo más seguro por defecto.

## Actualizaciones de imagen: la otra ranura {#image}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_apply}} es larga porque cada paso es un lugar donde
se puede ir la luz ([[when-power-fails-during-update]]). En resumen:

1. `image_check`: descargar y verificar el manifiesto, comparar versiones, decir cuánto se descargaría.
2. En una máquina con carpetas personales cifradas, rechazar una versión anterior a la 0.60, que no puede abrirlas (`homekey_gap`). Cuando la
   ranura está escrita, la misma comprobación busca dentro de ella `osyr-homekey`, el módulo [[glossary#pam|PAM]] y las opciones de [[glossary#fscrypt|fscrypt]] del kernel.
3. Rechazar cuando una prueba no ha terminado (`boot_pending`, véase [[updates#refusals]]).
4. Preguntar a la persona. Después tomar el cerrojo de la ranura y, en `_apply_to_slot`, fusionar los cambios de cuentas de la otra ranura en este
   sistema ([[updates#accounts-merge]]) y **borrar el registro de la prueba**.
5. Construir el sistema nuevo en la otra ranura, archivo a archivo o a partir de la imagen entera (más abajo).
6. Pasarle el estado del sistema (`migrate`), poner su código al día con la última versión firmada (`sync_code`), activar
   los servicios A/B (`enable_units`).
7. Por último, `set_boot` escribe los archivos de [[glossary#grub|GRUB]] y `write_trial` anota que el sistema nuevo está a prueba.

Mientras se ejecuta existe el archivo `/run/osyr/no-idle`, para que el ordenador no se suspenda.

### Archivo a archivo {#file-by-file}

Si el manifiesto nombra una lista de archivos (`has_files`; se apaga con `FILE_UPDATE=no`), el sistema nuevo se construye a partir del
que está en marcha. La lista se hace al publicar con {{file:scripts/image-files.py#build}}: una línea por cada entrada de la
raíz de la imagen con todos sus atributos y su sha256, y un *objeto* comprimido por cada contenido de archivo distinto (los modelos grandes
no tienen: se copian del sistema en marcha). El sha256 de la lista está en el manifiesto firmado, así que cada byte y
cada atributo quedan cubiertos por la firma de la versión.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#files_update}} comprueba que el sistema nuevo cabe en la ranura,
crea allí un sistema de archivos ext4 limpio (`mkfs.ext4`), y `fill_tree` recorre la lista: un archivo cuyo sha256 coincide con el del
sistema en marcha se copia (`copy_verified`); los demás se descargan como objetos (`fetch_objects`, con `curl -q`, que no lee ningún `.curlrc` de la carpeta personal, a
`/home/.osyr-update-objects`) y se desempaquetan (`unpack_object`), comprobando cada uno con su sha256. Después la ranura se monta
de nuevo **de solo lectura** y `verify_tree` comprueba cada entrada con la lista (tipo, modo, propietario, hora, enlaces, atributos,
contenido) y que no haya nada más.

Cuando ha cambiado poco, solo se descargan unos pocos megabytes. Si los objetos necesarios fueran más de la mitad de la descarga
entera (`files_limit`), o más de 2.000 (`MAX_OBJECTS`), se usa en su lugar la imagen entera: una sola petición
reanudable comprobada como un solo hash. Lo mismo ocurre ante cualquier error: `_apply_to_slot` registra un evento `fallback` y sigue con
la imagen entera.

### La imagen entera {#whole-image}

`download` trae la imagen a `/home/.osyr-update`, la reanuda si se corta, y comprueba el tamaño y el sha256. Cuando
este ordenador ya tiene los modelos de la versión nueva, trae la `osyr-update.img.xz` más pequeña (la raíz sin los
modelos) y copia dentro sus propios modelos (`plan`, `copy_models`). `write_root` vuelca la partición raíz a la otra
ranura, calculando el hash sobre la marcha, y lo compara con `ROOT_SHA256`. Después `e2fsck`, un UUID aleatorio nuevo (`tune2fs -U random`:
GRUB encuentra la raíz por UUID, y la memoria USB tiene el mismo) y `resize2fs`.

### Pasar el estado {#migrate}

La raíz nueva es una imagen limpia. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#migrate}} copia en ella
lo que hace que este ordenador sea *este* ordenador: idioma, nombre de la máquina, identificador de máquina, zona horaria, claves de host de SSH, datos de wifi y Bluetooth,
crontabs y alguna cosa más (`COPY_FILES`, `COPY_DIRS`; no `/etc/subuid` ni `/etc/subgid`, que lleva la fusión de
cuentas, ni `/etc/login.defs`, donde la copia propia de la imagen nueva es la correcta), el clon del repositorio de código, los archivos cambiados de la persona
en `/etc/osyr` (`merge_osyr_conf`, una [[glossary#three-way-merge|fusión a tres bandas]] como la de arriba), el suelo de `/var/lib/osyr/release`, y la línea de `/home`
de `fstab`, con `nosuid,nodev` añadido (`home_line`). El prompt guardado del modelo solo se traslada cuando hay como
mucho una persona ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#carry_llama_slot}}): el prompt entero más nuevo (`prefix-...`) y la cabeza más nueva (`head-...`, el comienzo del prompt anterior a la primera herramienta de aplicación). La cabeza se lleva también sola: desde la v0.73.0 la lectura anticipada guarda primero la cabeza, y un ordenador lento puede tener solo la cabeza. Cada uno pasa por `carry_one`: solo un archivo del número de la única persona, abierto sin seguir enlaces (`open_newest_slot`, porque la cuenta del modelo podría poner enlaces en esa carpeta), copiado con un nombre temporal y renombrado, y solo si sobra espacio. Un fallo se dice y la actualización sigue: es solo una caché ([[model-server#saved-prompts]]). Los lugares que viven en el disco cifrado de `/home` no se copian en claro
(`privstate`, véase [[people-and-homes]]). Las cuentas también se fusionan (más abajo).

## Prueba, conservar y vuelta atrás {#trial}

GRUB lee dos ajustes de `/osyr/grub/grubenv` en la partición de arranque ([[boot-and-slots]]; el script de GRUB lo
escribe {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}):

- `slot` es el sistema bueno, el que siempre arranca;
- `try` es «arranca este otro una vez». GRUB lo borra al arrancarlo.

Tras un `apply` con éxito, `slot` sigue siendo el sistema antiguo y `try` es el nuevo. Así el nuevo arranca **una vez**. Si
algo sale mal, el siguiente arranque es el antiguo, sin que nadie haga nada.

**Confirmar.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}} ejecuta
`osyr update image confirm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_confirm}}) en cada
arranque de un sistema instalado. En un arranque a prueba escribe `slot=<esta>` en [[glossary#grubenv|grubenv]], pero solo después de que `healthy` lo
diga: alguien ha iniciado sesión en [[glossary#tty1|tty1]], sway responde en su socket y el servicio del modelo no ha fallado, ambos durante 45 segundos
seguidos (`STABLE`), dentro de los 300 segundos (`HEALTH_WAIT`) desde el inicio de sesión. Hasta el inicio de sesión espera todo lo que haga falta,
porque un disco sin cifrado pide la contraseña en tty1; un cierre de sesión durante la comprobación la hace esperar otra vez un inicio de sesión. Llegar al objetivo multiusuario no basta: con una
pila gráfica rota se llega igualmente, a una consola de texto. Si el sistema nuevo no está sano, confirm anota
`unkept` con el motivo, avisa en pantalla a un administrador y deja grubenv como está: el siguiente reinicio vuelve atrás. Cuando la comprobación acaba, la unidad arranca `osyr-old-firefox.service`. Si esta versión es la conservada, ese servicio borra la
copia del navegador que descargaron las versiones v0.69.0 a v0.76.0 ([[the-box#other-browser]]).

**Una parada ordenada durante la comprobación.** Una persona puede apagar el ordenador mientras la versión nueva aún se está comprobando, y eso no es una comprobación fallida. {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service}} no hace nada al arrancar, pero su `ExecStop` ejecuta `osyr update image rearm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_rearm}}) cuando el apagado la detiene. La unidad está ordenada para detenerse antes que `osyr-boot-ok` y que el servicio del modelo. Bajo el cerrojo, `rearm` vuelve a escribir `try` (primero grubenv, luego el registro como `pending`) solo si se cumple todo esto: el registro es de este sistema, sigue `waiting` y sin problema; hay un trabajo de apagado en cola (`shutting_down`: un reinicio con `kexec` nunca lee `try`, así que no cuenta); confirm no ha dejado ninguna marca de fallo (`FAILING`, `/run/osyr-image-failing`, que se escribe mientras el escritorio o el modelo fallan pasados `FAIL_GRACE` segundos) y el modelo funciona; y el registro cuenta menos de `MAX_STARTS` (3) arranques (confirm suma uno a `starts` en cada arranque). Así que una versión nueva cuesta como mucho tres arranques. Un cuelgue, un fallo o un corte de luz nunca ejecutan la unidad: GRUB ya borró `try`, y la versión anterior arranca como antes. Una comprobación fallida, un «conservar» y una vuelta atrás ganan a un rearme: confirm vuelve a quitar `try` (`_disarm`) cuando la comprobación falla, y un confirm de una prueba que ya falló nunca empieza una nueva. Mientras la comprobación corre, la persona recibe un aviso (`CHECKING`, una vez por arranque), y otro cuando la versión se conserva (`KEPT`).

**El registro.** `/home/.osyr-image-trial` (`TRIAL`) es un pequeño archivo JSON que ven las dos ranuras. Nombra la ranura a prueba,
el commit de su imagen, el número de arranques (`starts`) y un estado: `pending` (armada), `waiting` (el arranque a prueba espera al inicio de sesión) o `unkept` (con el
motivo). Cada registro tiene un id aleatorio, y confirm escribe solo mientras el registro siga siendo el suyo (`still`). Cuando el sistema antiguo
vuelve tras una prueba fallida, su confirm marca el registro como `unkept` (`NO_START` o `LATE`), y al empezar el
escritorio `osyr update image notice` muestra un aviso hasta que se cierra (`image_notice`).

**Modo de emergencia.** Si el sistema a prueba cae al modo de emergencia, un drop-in de `emergency.service` ejecuta
`osyr update image fallback`, que espera 10 segundos y reinicia en el sistema anterior.

**Conservar y vuelta atrás.** `image_keep` en el sistema nuevo escribe `slot` de inmediato; desde el sistema antiguo fusiona las cuentas,
vuelve a pasar el estado a la ranura nueva y arma otra prueba. `image_rollback` hace que la otra ranura vuelva a ser la buena,
con el estado actual pasado a ella; si esa ranura tiene una versión nueva a prueba, hace en su lugar lo que hace keep,
para no saltarse la comprobación. `apply` y `rollback` rechazan un sistema que no pueda abrir las carpetas personales de las personas
(`UPDATE_IMAGE_NO_HOMES`).

### Rechazos y cerrojos {#refusals}

`apply` nunca cambia lo que la persona o el sistema fijaron para el siguiente arranque, y nunca escribe la ranura que GRUB va a arrancar
a continuación:

| Código | Cuándo | Qué hacer |
| --- | --- | --- |
| `UPDATE_IMAGE_TRIAL` | el sistema en marcha es una versión nueva aún no conservada (todavía se comprueba, o está `unkept`) | esperar, conservarla o volver atrás |
| `UPDATE_IMAGE_RESTART_FIRST` | hay un keep o un rollback armado en grubenv y el ordenador no se ha reiniciado | reiniciar y luego actualizar |
| `UPDATE_IMAGE_BUSY` | `keep` o `rollback`: otro apply, keep o rollback tiene la otra ranura. `apply`: esa ranura está montada | esperar y ejecutar de nuevo |

Los dos primeros se registran como «más tarde», no como fallos (`LATER`). Un registro de prueba sobrante de un sistema que grubenv ya
arranca (la luz se fue justo después de confirm) lo quita `settled_trial`, para que no pueda rechazar todas las actualizaciones para siempre.

Dos archivos de cerrojo mantienen separadas las órdenes: `/run/osyr-update.lock` (`LOCK`, pasos cortos sobre el registro de la prueba y grubenv)
y `/run/osyr-update-slot.lock` (`SLOT_LOCK`, retenido mientras se lee, se escribe o se fusiona sobre la otra ranura). Un segundo
`apply` lo espera; `keep` y `rollback` lo rechazan de inmediato. Quien cambia cuentas prueba los dos cerrojos durante un máximo de 5
segundos (`other_slot_free`); si están ocupados, el cambio queda como una nota y la actualización lo lleva cuando se libera
(`accounts_later`).

## Cuentas: la fusión entre ranuras {#accounts-merge}

Cada ranura tiene sus propios `/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/gshadow`, `/etc/subuid` y `/etc/subgid`. Las
carpetas personales de las personas y sus archivos de clave están en `/home`, compartido. Así que cuando el ordenador arranca la otra ranura, esa ranura debe
conocer a las mismas personas ([[people-and-homes#both-slots]]). Las reglas están en `merge_accounts` en `image.py`; la parte
que escribe son `accounts_note` y `accounts_carry` en `people.py`:

- **Una persona que solo está en un lado se añade** al otro. Una persona que está en los dos toma la línea del lado considerado más nuevo.
- **Las personas eliminadas siguen eliminadas.** Una fusión solo añade, así que una eliminación se lleva como paso propio (`drop_account`, con el
  uid de la persona, para no tocar a una persona nueva con el mismo nombre).
- **Administradores.** En `wheel` y `osyr-people` (`MANAGED_GROUPS`), la pertenencia del lado más nuevo sustituye a la del otro
  para cada persona que tiene, de modo que quitar a alguien como administrador vale en las dos ranuras. Si las dos ranuras cambiaron desde la
  última vez que coincidieron (las dos llevan la marca de desfase), una persona se queda en esos grupos solo si los dos lados lo dicen, salvo que eso no deje
  ningún administrador (`_admins_left`).
- **Contraseñas.** En ese caso de que cambiaron las dos, gana la línea de shadow cambiada más tarde; si es el mismo día, el lado que se ejecutó más
  recientemente (`_newer_password`).
- **La cuenta de fábrica.** La imagen incluye la persona de la memoria USB, `osyr`, con la contraseña de fábrica. Si el sistema del que se fusiona
  tiene personas pero no esa cuenta, se descarta la copia de la ranura nueva (`drop_stick_user`), de modo que una actualización nunca devuelve
  una contraseña conocida.
- **Los rangos de id subordinados** (usados por los contenedores sin root) se fusionan salvo que se solapen con los de otra persona
  (`merge_subids`). Una persona puede tener varios rangos (`usermod --add-subuids` da un segundo): se llevan todos (`_subid_lines` lee los archivos como listas de líneas, y `_write_table` acepta una lista simple para ellos); un rango que se solapa con el de otra persona se deja y se avisa del nombre, mientras los demás rangos de esa persona sí pasan, y las líneas de otros nombres en el destino se quedan como están.

**Apuntar antes de escribir.** Cada cambio de cuentas se anota primero en `/home/.osyr-accounts/pending` (`pending_add`; carpeta
de root, modo 0700, añadido al final y sincronizado, y solo mientras `/home` está montado), luego se hace, y luego se lleva a la otra ranura:
esa ranura recibe la marca `/var/lib/osyr/accounts-stale` (`mark_stale`) y se le quitan las personas eliminadas. La nota
se borra solo cuando termina el traslado (`pending_take`, `pending_done`). En cada arranque, si existe la marca o una nota,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} ejecuta `osyr update image accounts`
(`image_accounts`) antes de cualquier inicio de sesión. `apply`, `keep` y `rollback` hacen antes la misma fusión, antes de escribir la otra
ranura.

**Escribir los archivos.** Cada archivo de cuentas se sustituye entero con `_write_table`: un archivo nuevo (nunca a través de un enlace),
escrito y volcado al disco (`fsync`), renombrado sobre el antiguo, y después se vuelca la carpeta. Los archivos se escriben
en un orden fijo, `ACCOUNT_FILES`: primero los rangos subordinados (`merge_subids`), luego `shadow`, `gshadow`, `group`,
y `passwd` **el último**. Un nombre existe para el inicio de sesión solo a través de su línea de `passwd`, así que un corte en cualquier punto antes del último
renombrado deja el sistema como estaba para iniciar sesión, más a lo sumo líneas que nadie puede usar; y una fusión repetida sigue viendo
el `passwd` del destino como estaba y decide lo mismo. `drop_account` usa el mismo orden. La marca de desfase y las
notas se quitan solo después de la fusión, así que una fusión cortada por la luz se ejecuta de nuevo en el siguiente arranque.

:::note
Antes del arreglo de la v0.60.0 el orden era `passwd` primero, sin `fsync`, y un corte podía dejar a una persona recién añadida en
`passwd` pero no en `shadow`. `merge_accounts` también repara eso: una persona que los dos lados tienen con el mismo uid y
grupo, que falta en el `shadow` del destino pero está en el del origen (`half`), se trata como añadida (la contraseña del origen,
su propio grupo y sus pertenencias), y el grupo propio de una persona que se encuentra sin su línea de `gshadow` la recupera.
:::

## Publicar: cómo se hace una versión {#publishing}

Esta parte se ejecuta en el servidor de compilación y en el ordenador del propietario, no en los ordenadores.

1. **Compilar.** `make` construye `osyr.img`, a partir de un commit limpio. La versión necesita una entrada en `web/changelog.html`.
2. **Primera ejecución: `scripts/publish.sh img vX.Y.Z`.** Sube `main` (el script de firma trae el commit de
   GitHub), comprime la imagen, y {{file:scripts/image-manifest.py}} escribe el manifiesto (el sha256 de todo,
   `EXPIRES`) y la pequeña imagen de actualización sin modelos; con `OSYR_FILE_UPDATE=1` también hace la lista de archivos y
   los objetos (`files_build`, que llama a `scripts/image-files.py`). La clave **no** está en el servidor: el manifiesto se
   escribe *sin firmar*; el script anota la versión que espera (versión, commit y el sha256 del manifiesto) en
   `build/pending-release`, imprime qué ejecutar y se detiene.
3. **Firmar, en el ordenador del propietario.** En un ordenador con OSYR, el propietario ejecuta `osyr release sign`: la imagen lleva el
   script ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/release.py}} lo ejecuta, solo para una persona en un
   terminal; el asistente no puede). En los demás es `sh sign-release.sh`. Sin argumentos, el script lee esa nota del servidor (tres
   líneas, cada una comprobada en su forma exacta); los valores también se pueden escribir. La clave se busca en `~/.ssh` (`OSYR_KEY` elige otra ruta). {{file:scripts/sign-release.sh}} trae después el commit de GitHub, lo muestra y
   pregunta. Firma la etiqueta `vX.Y.Z` (con «OSYR vX.Y.Z» y el sha256 de la imagen dentro) y el manifiesto, verifica ambos
   con los `update-signers` de ese mismo commit, y solo entonces los envía al servidor.
4. **Segunda ejecución, la misma orden.** (Las dos ejecuciones de `img`, `vbox` y `hyperv` preguntan primero a `scripts/weekly-guard.py` si la construcción semanal tiene la carpeta de construcción, y se detienen si es así: [[build-and-image#weekly]]; un programa del proyecto, no está en la imagen.) Sube `main` y la etiqueta, comprueba la firma del manifiesto y que la etiqueta
   nombre el sha256 de esta imagen, y luego publica la imagen de actualización, la imagen, la lista y los objetos, y el manifiesto
   **el último** (quien lo lea ya encuentra lo que nombra), comprobando desde fuera que el sitio web sirve los mismos
   bytes. Una vez que la firma es buena, borra `build/pending-release`. `scripts/publish.sh vbox` hace después el `.ova` de VirtualBox. `scripts/publish.sh hyperv` hace igual `osyr.vhdx.zip` (experimental, sin probar en Hyper-V): un VHDX dinámico de 32 GiB, comprobado con `qemu-img` y arrancado en QEMU en BIOS y en UEFI, y metido en un zip. Antes de las imágenes publica el paquete del navegador (`browser_publish`, en `releases/browser/`), para que
   el código publicado se pueda construir; las dos ejecuciones comprueban primero que el paquete está y es el que fija el commit de la
   imagen (`browser_check`).
5. **¿Sin versión nueva en 90 días?** {{file:scripts/renew-manifest.sh}} hace el mismo manifiesto con un `EXPIRES` posterior,
   firmado de la misma forma (`sign-release.sh renew`).

{{file:scripts/render-web.py}} rellena las plantillas del sitio web con lo publicado, y {{file:scripts/make-og.py}}
hace la imagen de vista previa que muestran las redes sociales.
{{file:scripts/publish-prune.sh}} quita de `build/` lo que deja una publicación, y solo los ficheros que el sitio web
ya sirve byte a byte (o más antiguos). {{file:scripts/release.sh}} firmaba etiquetas con una clave del servidor
hasta la v0.40.0 y no se usa desde la v0.41.0.

Las páginas que rellena son seis: la principal, acerca de, resultados (la comparación medida del modelo con uno mayor), ayuda, el registro de cambios y las descargas; `publish.sh` copia las mismas seis.

:::why
La clave de publicación nunca toca el servidor de compilación, así que alguien que entrara en él podría construir una imagen pero no firmar ninguna.
El ordenador comprueba dos veces más: el manifiesto debe nombrar el hash de lo que descarga, y la lista firmada debe coincidir con
cada archivo que escribe.
:::

## La comprobación diaria {#check}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} lanza
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service}} 15 minutos después del arranque y luego a diario
(`Persistent=true`, así que un ordenador que estuvo apagado se pone al día; hasta 30 minutos de retraso aleatorio). El servicio ejecuta
`osyr update code notify` (`code_notify`) como root, con límites de systemd, y **no instala nada**. Si `AUTO_CHECK=yes`,
busca una imagen nueva (disco instalado), luego código nuevo, y avisa a un administrador una vez por versión
(`notify_once`, recordado en `/var/lib/osyr/update-notified`; `send_to_admin` en `notify.py` guarda el aviso para el
siguiente administrador que inicie sesión si no hay ninguno en pantalla). Si no hay red, se salta en silencio. `osyr sys fix` puede pausar la comprobación
hasta 24 horas ([[diagnostics]]).

## Lo que esto no hace {#limits}

- Nada se instala solo: una persona siempre dice que sí.
- Una actualización de código no puede cambiar el kernel ni el cargador de arranque de un sistema en marcha: esos llegan con una imagen.
- En el canal `main` no se comprueba ninguna firma, y la pregunta lo dice cada vez.
- El código de actualización se ejecuta como root y confía en la etiqueta firmada; no puede proteger contra una clave de firma robada y
  aún no retirada.
