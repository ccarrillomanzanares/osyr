---
id: when-an-update-arrives
title: Qué ocurre cuando llega una actualización
summary: La comprobación diaria, el aviso, la firma y la copia en la otra ranura, el arranque a prueba y conservar la versión nueva o volver atrás.
commit: be28ecde
---

Este recorrido sigue una **imagen de sistema** nueva (no solo código nuevo) en un OSYR instalado en un disco, desde el día en que el
proyecto la publica hasta que el ordenador la ha conservado. Los nombres en negrita son los programas que actúan en cada paso. Las
piezas se explican en [[updates]]; lo que ocurre si se va la luz a mitad está en
[[when-power-fails-during-update]].

## El ordenador se entera {#finds-out}

1. **systemd** lanza {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} 15 minutos después del
   arranque y luego una vez al día. Si el ordenador estaba apagado a esa hora, la comprobación se ejecuta cuando se enciende.
2. El temporizador lanza `osyr-update-check.service`, que ejecuta `osyr update code notify` como root: `code_notify` en
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_notify}}. Se detiene enseguida si `AUTO_CHECK` en
   `/etc/osyr/update.conf` no es `yes`.
3. En un disco instalado llama a `image_check` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_check}}).
   Descarga `osyr.img.xz.manifest` y su `.sig` de `IMAGE_URL`, comprueba la firma con las claves de
   `/etc/osyr/update-signers` (`verify`), rechaza un manifiesto pasada su fecha `EXPIRES`, y pregunta a git si el commit
   que nombra es más nuevo que el instalado (`is_newer`). Sin red lo dice y vuelve a intentarlo mañana.
4. Si hay una versión más nueva, **notify_once** avisa a un administrador una vez por versión: un aviso de escritorio
   «New OSYR version available ... type /update in the OSYR chat» (Hay una versión nueva de OSYR ... escribe /update en el chat de OSYR). Si hay un administrador en pantalla lo ve ahora;
   si no, espera al siguiente administrador que inicie sesión. No se ha instalado nada.

## La persona dice que sí {#apply}

5. En el chat, un administrador escribe `/update`. Esto ejecuta `osyr update apply` (`update_apply`), que vuelve a comprobar
   y llama a **image_apply**. La orden primero rechaza una versión que no puede abrir carpetas personales cifradas
   (`UPDATE_IMAGE_NO_HOMES`) y, según el registro de la prueba, una actualización anterior que sigue a prueba (`UPDATE_IMAGE_TRIAL`). Dice
   cuánto se va a descargar y pregunta «Update now?» (¿Actualizar ahora?). Todavía no se ha cambiado nada.
6. Tras el sí, `image_apply` toma el cerrojo de la ranura y, en `_apply_to_slot`, lee `grubenv`: un keep o un rollback
   que todavía espera un reinicio se rechaza aquí (`UPDATE_IMAGE_RESTART_FIRST`). Después fusiona en este sistema los cambios de
   cuentas que hizo la otra ranura y que esta no ha visto (`image_accounts`), y quita el registro de prueba antiguo. A partir de aquí, la otra ranura se está reescribiendo.
7. Construye el sistema nuevo en la otra ranura. Normalmente **archivo a archivo** (`files_update`): un sistema de archivos nuevo, cada
   archivo copiado del sistema en marcha cuando su hash coincide con la lista firmada, solo se descargan los archivos cambiados, y
   luego se lee todo de vuelta y se comprueba con la lista. Si eso falla, descarga y escribe en su lugar la imagen
   entera.
8. Pasa el estado de este ordenador al sistema nuevo (`migrate`): idioma, zona horaria, wifi y Bluetooth, las
   cuentas (personas, contraseñas, administradores), los ajustes cambiados de la persona en `/etc/osyr` y, en un ordenador con una persona, el prompt guardado más nuevo del modelo local (`carry_llama_slot`: el prompt entero y su cabeza, la cabeza también cuando es la única), para que la primera respuesta tras la actualización no espere a leerlo. Luego `sync_code` pone el código del sistema nuevo al día con la
   última versión firmada.
9. Por último, `set_boot` escribe los archivos de [[glossary#grub|GRUB]]: `slot=` sigue siendo el sistema **antiguo**, `try=` nombra el **nuevo**. `write_trial`
   anota «sistema nuevo a prueba» en `/home/.osyr-image-trial`. La orden termina con «Restart the computer to start
   it.» (Reinicia el ordenador para arrancarlo.)

## El arranque a prueba {#trial}

10. La persona reinicia. **GRUB** lee `grubenv` ([[boot-and-slots]]): `try` tiene valor, así que arranca el sistema nuevo
    **una vez** y borra `try` antes de hacerlo.
11. Si las cuentas de este sistema están marcadas como desfasadas, o esperan notas de cambios de cuentas, **osyr-accounts-merge.service**
    las fusiona antes de que nadie pueda iniciar sesión ([[people-and-homes#both-slots]]).
12. **osyr-boot-ok.service** ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}}) ejecuta
    `osyr update image confirm`, `image_confirm`. Ve que la ranura en marcha no es la que `grubenv` llama buena, así que
    esto es una prueba: escribe el registro como `waiting` y empieza a vigilar.
13. La persona inicia sesión ([[when-you-log-in]]). Confirm anota la hora del inicio de sesión y comprueba cada pocos segundos que
    [[glossary#sway|sway]] responde y que el modelo no ha fallado.

## Conservada, o vuelta atrás {#kept}

14. Cuando ambas cosas se han mantenido 45 segundos (confirm se rinde si no han funcionado en los 5 minutos siguientes al inicio de sesión), escribe `slot=` con este sistema en
    `grubenv`, actualiza `SLOT=` en `/etc/osyr/install.conf` y quita el registro de prueba. Desde ahora este es el sistema
    bueno, y el antiguo, en la otra ranura, es la versión anterior a la que vuelve `osyr update image rollback`.
    Cuando termina la comprobación, la unidad arranca además {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}}. Solo si la versión en marcha es la que se conserva,
    borra la copia de Firefox de Mozilla que las versiones hasta la v0.76.0 descargaban en `/home/.osyr/firefox` y que la ranura anterior necesitaba.
15. Si el escritorio o el modelo no arrancan a tiempo, confirm escribe `unkept` con el motivo, muestra un aviso crítico
    al administrador y **no** cambia `grubenv`. El siguiente reinicio vuelve al sistema antiguo.
16. Si el sistema nuevo no llega a confirm en absoluto (el kernel no carga, un panic, el modo de emergencia, el ordenador
    se reinició antes del inicio de sesión), el siguiente arranque es el sistema antiguo de todos modos, porque `grubenv` nunca cambió. El modo de emergencia
    en un arranque a prueba reinicia solo tras 10 segundos (`osyr update image fallback`). El confirm propio del sistema antiguo marca entonces la prueba como
    `unkept`, y al empezar el escritorio `osyr update image notice` dice «The new OSYR version was not kept» (No se conservó la versión nueva de OSYR), con cómo
    volver a intentarlo (`osyr update image keep`).

:::note
Una persona que apaga el ordenador de forma ordenada mientras se comprueba la versión nueva no pierde la prueba. Al detenerse el sistema, **osyr-boot-rearm.service** ejecuta `osyr update image rearm`, que arma `try` otra vez si hasta ahora nada había fallado y se han usado menos de tres arranques; el siguiente arranque vuelve a ser la versión nueva. Un corte de luz o un fallo no la ejecutan, así que esos siguen acabando como dice el paso 16. Mira [[updates#trial]]. Mientras la comprobación corre, un aviso en el escritorio lo dice, y otro avisa cuando la versión se conserva.
:::

:::why
Todo lo que hay antes del paso 9 puede fallar sin hacer daño: nunca se escribe en el sistema en marcha. Todo lo que hay después
lo decide un archivo pequeño que lee GRUB, y el valor por defecto de ese archivo es el sistema antiguo. Una versión nueva se
conserva solo cuando la persona ha podido usarla de verdad.
:::
