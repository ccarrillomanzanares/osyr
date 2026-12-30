---
id: when-you-call
title: Qué ocurre cuando haces una llamada privada
summary: De «llama a Ana» a su voz: la sala en el servidor de llamadas, el enlace por correo, las claves y el código de comprobación, el ayudante de medios y el repetidor.
commit: be28ecde
---

Este recorrido es una **llamada privada 1:1** iniciada con `osyr call private`, tal como la inicia el asistente cuando dices «llama a Ana». Una llamada telefónica ([[glossary#sip|SIP]]) es otro camino ([[calls]]). Los números de abajo siguen
el orden en que ocurren las cosas; los nombres en negrita son los programas que trabajan. El asistente lanza la orden, pero nunca ve el enlace, las claves ni el código de comprobación.

## Pedir y preparar la sala {#setup}

1. **osyr-chat** ejecuta `osyr call private Ana`, y **osyr** llega a `private_call()` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}. Busca a Ana en los contactos ([[everyday-tools]]); debe haber exactamente una.
   `route()` elige un **timbre** si Ana tiene una tarjeta de llamada de OSYR, o un **correo** a su dirección.
2. **La pregunta.** Enviar algo a una persona es riesgo `send`, así que te pregunta cada vez, nombrando a Ana (y la dirección si es correo). En el chat, la orden devuelve `CONFIRM_REQUIRED` y un token; el chat pregunta y
   vuelve con el token solo después de tu sí ([[assistant]]). El enlace nunca está en la pregunta.
3. **La sala.** `make_room()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}) sortea un secreto `s` de 32 bytes, deriva de él el id de la sala y un hash de unión, pide a **call-server.py** un reto de prueba de trabajo, lo resuelve (16 bits a cero) y llama a `room.create`. El servidor responde con un
   `cap` (una capacidad que solo tiene quien llama). El enlace es la dirección de la página más `#v1.` y `s`; la parte después de `#` nunca va al servidor.

## Llegar hasta Ana {#reach}

4. **Por correo:** `send_link_mail()` envía la invitación mediante la aplicación Mail con el enlace dentro (se aplican las reglas propias de Mail). Si la respuesta dice que el correo puede haber salido, la sala se conserva y la orden dice que no lo vuelvas a enviar.
   **Por timbre:** `ring_seal()` sella el secreto a la clave de la tarjeta de Ana y `box.ring` lo deja en su buzón del servidor; **osyr-calld-ring** en su ordenador, que mantiene una consulta larga sobre ese buzón, lo abre y muestra un aviso
   (Super+Alt+A responde, Super+Alt+H rechaza, en 40 s). **Por correo a un contacto verificado**, la invitación lleva además etiquetas `X-OSYR-Ring`; si Ana activó el modo timbre, su **osyr-mail-ring** las comprueba y hace sonar igual, después de que un `room.peek` muestre que la sala sigue esperando ([[calls#ring-mode]]).
5. **start_session()** lanza un proceso independiente, `private._main_session`, y le da el secreto por su entrada estándar (nunca en sus argumentos). Se abre una ventana para el código de comprobación, y ves «waiting» (esperando) y un aviso.
   La orden vuelve; la llamada sigue en ese proceso.

## Hacer las claves {#keys}

6. Ana abre el enlace (la página, en su navegador, o su OSYR tras un timbre). **Su lado (b)** llama a `room.join` con el secreto de unión y envía el **compromiso** con la clave que revelará ([[calls#handshake]]).
7. **Tu lado (a)**, en `Peer` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}), está haciendo una consulta larga a `room.recv`. Responde **hello** con una clave pública [[glossary#x-wing|X-Wing]] nueva. Ana encapsula y envía **reveal** y **confirm**; tú compruebas el compromiso, desencapsulas y envías tu **confirm**
   (`Caller` y `Guest` en {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}).
8. Los dos lados derivan las mismas claves. El primer evento es `code`: se eligen **cuatro imágenes** a partir de un hash de la sala, tu clave pública y el nonce de ella. `Session.tell_code()` las muestra en un aviso y las dice en voz alta en tu
   ordenador (salvo que lo hayas apagado con `osyr call say-code off`). Si llamaste a una tarjeta con una clave probada, las imágenes esperan a la **prueba de identidad** (`id` e `idok`, 15 s como máximo); un contacto que verificaste antes recibe «verified contact» (contacto verificado) en su lugar. Si la llamada termina antes de que se acepte la prueba del otro lado, el aviso depende del motivo: una advertencia si la prueba es errónea, tardía o mal formada; si no, normalmente que la llamada terminó antes de comprobar quién era; y el aviso de siempre si cuelgas tú ([[calls#rings]]). Tú y Ana os decís las imágenes el uno al otro. Con una tarjeta, los dos lados calculan además una **clave de timbre del par** con el mismo intercambio; se guarda solo para un contacto verificado y es lo que permite al ordenador de Ana fiarse de una invitación posterior por correo ([[calls#ring-mode]]).

## Hacer el sonido {#sound}

9. Tras las claves, `_start_media()` pide al servidor credenciales **TURN** de corta duración (`turn.cred`) y lanza **osyr-call-rtc**. Da al ayudante las dos claves de medios por su entrada estándar (`give_keys`), y luego envía `start` con el papel
   (`offer` para ti). El ayudante nunca ve el secreto.
10. El ayudante hace la oferta [[glossary#webrtc|WebRTC]]; Python la **sella** con la clave de señalización y la publica como un bloque (`room.send`). El lado de Ana responde igual. Siguen los candidatos de red, también sellados. El servidor solo ve bloques.
11. WebRTC (**libdatachannel**) encuentra un camino: directo si puede, por el repetidor si debe. Cuando está listo, el ayudante dice `connected`.
12. **La guardia.** El ayudante mantiene tu micrófono en silencio hasta que ha sellado y enviado fotogramas y ha recibido uno de Ana. Si esto no ocurre en los 3 segundos siguientes a `connected`, la llamada se detiene con `no_frames` (el código que ves es
    `NOT_PRIVATE`). Entonces salen los primeros fotogramas reales de voz, cada uno sellado
    con la clave de medios y rellenado hasta un tamaño fijo. El evento `guard` se lo dice a Python, que lo traza. Un cambio de red hace que ambos lados prueben conexiones nuevas durante hasta 45 segundos antes de que la llamada termine.

## Colgar {#end}

13. `osyr call hangup` (o el lado de Ana) la termina: `Session.finish` pide a `Peer` que cuelgue, lo que envía un `bye` sellado, detiene el ayudante y llama a `room.end` (el servidor olvida la sala 10 s después y el enlace queda gastado); luego el historial recibe una línea (`store.add_history`).
    La traza en `tools.log` tiene el código del motivo (`ENDED`, `ENDED_OTHER`, `NOT_SECURE`, `NOT_PRIVATE`...), nunca un nombre ni un enlace.
