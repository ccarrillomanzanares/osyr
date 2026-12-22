---
id: when-power-fails-during-update
title: Qué ocurre cuando se va la luz durante una actualización
summary: Por qué un corte en cualquier momento de una actualización deja un ordenador que arranca: qué se escribió dónde y qué hace el siguiente arranque.
commit: 7da7a167109e
---

La batería de un portátil puede agotarse, o alguien puede tirar del enchufe, en cualquier segundo de una actualización de imagen. Este recorrido repasa
la actualización de [[when-an-update-arrives]] en el mismo orden, y en cada etapa dice qué hay en el disco y
qué hace el siguiente arranque. Los nombres en negrita son los programas que actúan. Las piezas se explican en [[updates]].

## Tres reglas que lo hacen seguro {#rules}

- **El sistema en marcha nunca se escribe.** Una actualización solo escribe la *otra* ranura (A o B, [[boot-and-slots]]).
- **Un archivo pequeño decide el siguiente arranque.** [[glossary#grub|GRUB]] lee `/osyr/grub/grubenv` en la partición de arranque
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grubenv}}): `slot` (el sistema bueno) y `try` (arranca este
  otro una vez). La actualización lo cambia **al final**, y el sistema nuevo cambia `slot` solo después de demostrar que funciona.
  Hasta entonces el valor por defecto es el sistema antiguo.
- **Lo que tiene que sobrevivir se escribe antes y se sustituye entero.** Las notas, los registros y los archivos de cuentas se escriben
  en un archivo temporal y se renombran (`os.replace`), o se añaden al final y se sincronizan (`fsync`), de modo que un corte deja el antiguo o el
  nuevo, no la mitad. La única excepción es `grubenv`, escrito en el sitio a propósito: GRUB escribe sobre los bloques del propio archivo.

## Etapa por etapa {#stages}

1. **La pregunta.** `image_check` y la pregunta no cambian nada del sistema: escriben un archivo de firma en
   `/run` (vacío tras un reinicio) y traen el repositorio de código a su clon, `/var/lib/osyr/src`, para comparar
   versiones. *Corte aquí:* no ocurrió nada.
2. **Fusionar cambios de cuentas en el sistema en marcha.** Si este sistema está marcado como desfasado, o el otro sistema anotó
   cambios que nunca se trajeron aquí, **image_accounts** fusiona las cuentas de la otra ranura en este sistema (`merge_accounts`
   en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#merge_accounts}}). Escribe `/etc/subuid` y
   `/etc/subgid`, luego `/etc/shadow`, `/etc/gshadow`, `/etc/group` y `/etc/passwd` **el último** (`ACCOUNT_FILES`), cada uno
   en un archivo temporal nuevo que se vuelca al disco (`fsync`), se renombra sobre el antiguo, y se vuelca su carpeta
   (`_write_table`). La [[glossary#stale-mark|marca de desfase]] (`/var/lib/osyr/accounts-stale`) y las notas se quitan solo después de la fusión.
   *Corte aquí:* cada archivo es el antiguo o el nuevo, entero. Hasta que se sustituye `passwd`, nadie nuevo puede iniciar sesión y
   no falta nadie, de modo que el sistema está como estaba para el inicio de sesión; los archivos escritos antes del corte contienen a lo sumo líneas
   que todavía nadie puede usar (una contraseña, un grupo o un rango para un nombre que `passwd` no tiene). La marca y las notas siguen
   ahí, así que en el siguiente arranque **osyr-accounts-merge.service** ejecuta la fusión de nuevo antes de cualquier inicio de sesión
   ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}); sigue viendo el `passwd` antiguo,
   así que decide lo mismo y termina el trabajo. Una fusión cortada por una versión anterior, que escribía `passwd` primero, puede haber
   dejado a una persona en `passwd` sin línea en `shadow`; la fusión repetida encuentra a esa persona (mismo uid y grupo en
   ambos lados, sin línea en `shadow` aquí) y le da su contraseña, su propio grupo y sus pertenencias, como a una persona recién
   añadida ([[updates#accounts-merge]]). Esta reparación se prueba en `tests/image_cases.py`, no con un corte de luz real.
3. **Borrar el registro de prueba.** `clear_trial` quita `/home/.osyr-image-trial` bajo el cerrojo. Ocurre *antes* de tocar la
   otra ranura, de modo que `keep` nunca pueda armar una ranura a medio escribir. *Corte aquí:* sin efecto en cómo arranca el ordenador.
4. **Escribir la otra ranura.** `mkfs.ext4`, luego los archivos copiados y descargados (`fill_tree`), o la imagen entera
   escrita (`write_root`), luego `migrate`, `sync_code` y `enable_units`. Archivo a archivo, el sistema de archivos nuevo se sincroniza (`sync`) y se lee de vuelta (`verify_tree`) antes de la
   etapa siguiente; la imagen entera se calcula su hash al escribirse y se hace `fsync`. Esto tarda minutos y es el momento más probable para un corte. (El prompt guardado del modelo local se copia al sistema nuevo con un nombre temporal y se renombra, así que un corte deja a lo sumo un archivo temporal suelto en la ranura que de todos modos se reescribe.) El archivo `/run/osyr/no-idle` evita entretanto que el ordenador se suspenda.
   *Corte aquí:* la otra ranura es un sistema de archivos a medio escribir, pero `grubenv` no se ha tocado: `slot` es el sistema
   en marcha y `try` está vacío, así que el siguiente arranque es el mismo sistema de antes. Se pierden dos cosas: la versión anterior
   en esa ranura (hasta que se vuelva a ejecutar la actualización, `rollback` no puede volver a ella) y los minutos empleados. Las descargas
   no se pierden: la imagen entera se reanuda donde se detuvo (`download`, con `curl -C -`), y los archivos cambiados ya
   descargados en `/home/.osyr-update-objects` se conservan si su tamaño es correcto (`fetch_objects`). Ejecutar la actualización de nuevo
   reescribe la ranura desde el principio.
5. **Escribir los archivos de GRUB.** `set_boot` escribe `grub.cfg` con un nombre temporal y lo renombra, luego escribe `grubenv`
   en el sitio (los mismos 1.024 bytes, `write_grubenv`, con `fsync`) y ejecuta `sync`. *Corte antes de escribir `grubenv`:* como en
   la etapa 4. *Corte después:* `slot` es el sistema antiguo y `try` es el nuevo, que es exactamente el estado terminado; falta el
   registro de prueba, pero el confirm del sistema nuevo hace el suyo (etapa 9). *Corte en mitad de esa
   escritura:* las líneas `slot=` y `try=` están en los primeros 40 bytes del archivo, dentro de su primer sector de disco; lo que un disco conserva
   de un sector cortado mientras se escribe depende del disco, y el código de OSYR no lo comprueba. `grub.cfg` fija `slot=a`
   y un `try` vacío antes de `load_env`, así que si GRUB no puede leer el archivo en absoluto esos valores se quedan (comportamiento de GRUB,
   no probado en OSYR): arranca el sistema A, que puede ser el sistema antiguo o el nuevo.
6. **El registro de prueba.** `write_trial` escribe `/home/.osyr-image-trial` (archivo temporal, renombrado) con el estado `pending`.
   *Corte aquí:* igual que en la etapa 5.
7. **Esperar el reinicio.** No cambia nada en el disco. *Corte aquí:* el siguiente arranque es el arranque a prueba, que es
   lo que habría sido el reinicio.
8. **El primer arranque del sistema nuevo.** **GRUB** borra `try` y lo guarda (`save_env`) *antes* de cargar el kernel. Así,
   salga lo que salga mal a partir de este punto, el siguiente arranque es `slot`, el sistema antiguo. La línea del kernel lleva `panic=10`, así que un
   panic del kernel reinicia tras 10 segundos. Si GRUB no puede cargar el kernel nuevo, `fallback="1"` en `grub.cfg` le hace
   probar la entrada 1, el sistema anterior. Si el sistema nuevo llega al modo de emergencia, `osyr update image fallback` reinicia
   tras 10 segundos. *Corte de luz aquí:* arranca el sistema antiguo. Su **osyr-boot-ok.service** (`image_confirm`) ve el
   registro de prueba, lo marca `unkept` con el motivo «the new version did not start» (la versión nueva no arrancó), y lo registra. Al empezar el escritorio
   **osyr update image notice** lo muestra una vez. El aviso no puede distinguir un corte de luz de una versión mala; la persona puede
   volver a intentarlo con `osyr update image keep`.
9. **La prueba: esperar el inicio de sesión y el escritorio.** `image_confirm` escribe el registro `waiting`.
   *Corte de luz antes del inicio de sesión, o antes de que el escritorio lleve 45 segundos en marcha:* el siguiente arranque es el sistema antiguo
   (`grubenv` sigue diciendo `slot=<antiguo>`), y su confirm marca el registro `unkept` con «the computer was restarted before
   the new version could be checked» (el ordenador se reinició antes de poder comprobar la versión nueva) (`LATE`; tras varios arranques, «restarted N times»). *Un apagado ordenado aquí* es distinto: **osyr-boot-rearm.service** ejecuta `osyr update image rearm` mientras el sistema se detiene y arma `try` otra vez (como mucho 3 arranques en total), salvo que la comprobación ya estuviera fallando, así que el siguiente arranque vuelve a ser la versión nueva ([[updates#trial]]). Un corte de luz nunca la ejecuta.
10. **Conservarla.** Cuando el sistema nuevo está sano, confirm escribe `slot=<nuevo>` en `grubenv` (en el sitio, con `fsync`),
    luego `SLOT=` en `/etc/osyr/install.conf`, y luego quita el registro. *Corte después de escribir `grubenv`:* el sistema nuevo
    es el bueno. Si el registro se queda atrás, `settled_trial` ve que `grubenv` ya arranca este sistema y
    no arma nada, quita el registro y registra `trial-record-cleared`; sin esa regla un registro sobrante rechazaría
    todas las actualizaciones posteriores (`UPDATE_IMAGE_TRIAL`). `migrate` ya había escrito el `SLOT=` correcto en el
    `install.conf` del sistema nuevo, así que un corte antes de esa línea no pierde nada.

## Cuando el corte llega en un cambio de cuentas {#accounts}

`osyr people add`, `remove`, `admin` y un cambio de contraseña tocan los archivos de cuentas de la ranura en marcha, y la otra
ranura debe enterarse ([[people-and-homes#both-slots]]). El código lo hace seguro anotando antes:

1. **accounts_changing** (`people.py`) escribe una nota en `/home/.osyr-accounts/pending` (`pending_add`: añadida al final, `fsync`),
   *antes* de ejecutar `useradd`, `userdel`, `gpasswd` o `chpasswd`. La nota nombra la ranura que hizo el cambio y, para
   una eliminación, el nombre y el uid de la persona.
2. Tras el cambio, lo lleva: monta la otra ranura, quita a una persona eliminada de sus archivos de cuentas y escribe
   allí la marca de desfase (`accounts_carry`, `mark_stale`). La nota pasa antes a `pending.taking` y se borra solo
   cuando termina el traslado (`pending_take`, `pending_done`).
3. *Corte en cualquier punto intermedio:* la nota sigue en `/home`, que ven las dos ranuras. En el siguiente arranque
   **osyr-accounts-merge.service** (que se ejecuta solo si existe la marca de desfase o una nota) ejecuta `image_accounts` antes de cualquier
   inicio de sesión. Las notas escritas por el **otro** sistema significan que este es el más antiguo: las cuentas de la otra ranura se fusionan en
   él y las personas eliminadas allí se quitan. Las notas escritas por este sistema se llevan a la otra ranura.
4. Una nota de un cambio que luego no ocurrió es inofensiva: la otra ranura fusiona las cuentas de esta, sin cambios. Una
   eliminación cuyo `userdel` falló se convierte en una simple nota de «desfase» (`pending_withdraw`) para que no se descarte a nadie que siga aquí.
5. Si la nota no se puede escribir (`/home` no montado, de solo lectura, lleno), un cambio que quita algo
   (`people remove`, quitar a un administrador) se rechaza antes de que cambie nada; los demás cambios siguen y se llevan desde
   memoria.

Una actualización de *código* (`osyr update code apply`) es más sencilla: guarda los archivos antiguos, escribe cada archivo nuevo con un nombre temporal
y lo renombra, y escribe el commit nuevo al final (`write_current`: un archivo temporal volcado al disco y renombrado, de modo que
el archivo del commit nunca está vacío). Tras un corte, la misma orden, ejecutada de nuevo, termina los archivos que
siguen antiguos.

:::why
Un corte solo puede dejar uno de tres discos: uno donde no cambió nada, uno donde solo está dañada la ranura *sin usar*, o
uno donde el sistema nuevo está armado para un único intento. En todos, `grubenv` sigue nombrando al sistema antiguo como aquel al que
volver. El precio es honesto: un corte durante la etapa 4 cuesta la copia que la ranura antigua tenía de la versión anterior, no el ordenador.
:::
