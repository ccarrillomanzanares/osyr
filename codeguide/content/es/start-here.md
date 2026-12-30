---
id: start-here
title: "Empieza aquí: OSYR en una página"
summary: De qué está hecho OSYR, cómo se apoyan unas piezas en otras, dónde vive cada una en el repositorio y cómo leer el resto de esta guía.
commit: 934d8e2c
---

## Qué es OSYR {#what}

OSYR es un sistema operativo para ordenadores corrientes con un asistente de IA que funciona **en el propio ordenador**, con su procesador, incluso sin Internet. Hablas o escribes al asistente y él hace cosas en el ordenador por ti: conectarse al wifi, escribir una nota, buscar un documento, hacer una llamada, actualizar el sistema.

No es un programa instalado sobre otro sistema. Todo el sistema se construye desde el código fuente con **Buildroot**, una herramienta que compila un kernel de Linux y un conjunto elegido de programas en una sola imagen de disco. Esa imagen es la misma en una memoria USB, en una máquina virtual y en las máquinas de pruebas.

Esta guía explica el **código**: qué hace cada pieza, por qué está ahí y qué archivos abrir. Supone que sabes ejecutar órdenes en una terminal, no que conozcas este código. Cada capítulo se ha comprobado con el código de un commit, escrito al final.

## El mapa {#map}

Cada caja es un capítulo. Léelo de abajo arriba: cada capa funciona sobre las de debajo.

:::map
Lo que usas | desktop, falken-apps, voice, voice-anywhere, calls, sync-and-sharing, everyday-tools, the-box
El asistente | assistant, guards, model-server
La única interfaz del sistema | osyr-cli
Quién está al teclado | login-and-session, people-and-homes
Mantenerlo al día y seguro | updates, security-hardening, diagnostics
Arrancar el ordenador | boot-and-slots, install-and-first-start
Dónde se hace y se comprueba | build-and-image, tests-and-bench
El ordenador | "procesador, memoria, disco", "pantalla, teclado, sonido, cámara", "red"
:::

Con palabras, desde abajo:

- **La imagen** se construye en un servidor de construcción a partir de este repositorio ([[build-and-image]]) y se comprueba con pruebas y un benchmark ([[tests-and-bench]]).
- **El disco** tiene dos copias del sistema, la ranura A y la ranura B, y una carpeta `/home` aparte. [[glossary#grub|GRUB]] arranca una ranura; la versión nueva se escribe en la otra, así que una mala actualización siempre se puede deshacer ([[boot-and-slots]], [[updates]]). La instalación en disco y el primer arranque están en [[install-and-first-start]].
- **Las personas** inician sesión en una pantalla de entrada; la carpeta personal de cada una está cifrada con su propia clave ([[login-and-session]], [[people-and-homes]]).
- **La orden `osyr`** es la única puerta al sistema, tanto para la persona como para el asistente: toda acción es `osyr <espacio> <orden>`, y toda respuesta es un JSON corto con un código estable ([[osyr-cli]]).
- **El asistente** es un bucle alrededor de un modelo de lenguaje: lee tus palabras, el modelo elige una herramienta, un código fijo decide si eso puede ejecutarse o si debe preguntarte antes, y el resultado vuelve al modelo ([[assistant]], [[guards]]). El modelo en sí funciona en un servidor aparte, detrás de una guardia ([[model-server]]).
- **Lo que usas** está encima: el escritorio [[glossary#sway|sway]], las aplicaciones Falken (Notas, Agenda, Correo...), el navegador web (OSYR Browser, la compilación propia de OSYR del código de Firefox), la voz (también desde cualquier ventana, [[voice-anywhere]]), las llamadas, la sincronización y las muchas órdenes de cada día. Los programas que OSYR no incluye van en un contenedor, la caja ([[the-box]]).
- **Entre versiones**, una tarea programada en el servidor de construcción revisa cada paquete de la imagen y, las noches de domingo, construye las actualizaciones seguras de la base y arranca el resultado; nunca publica ([[build-and-image#weekly]]; programas del proyecto, no están en la imagen).

## Seis reglas detrás de cada decisión {#principles}

Vienen de `docs/ARCHITECTURE.md`. Cuando un trozo de código parece raro, casi siempre una de ellas es la razón.

1. **Manda el modelo pequeño.** Todo está pensado para que un modelo pequeño (4 000 millones de parámetros) que funciona en el procesador de un ordenador lo haga bien. Lo que necesite un modelo grande es un extra.
2. **El sistema habla con datos estructurados.** El asistente trabaja con `osyr ... --json`, nunca leyendo el texto libre de las herramientas de Linux, donde más fallan los modelos pequeños.
3. **El conocimiento va en los pesos y en la documentación, no en el prompt.** Las instrucciones fijas que se dan al modelo son cortas; los detalles se consultan con una herramienta (`osyr doc`, el `--help` de una orden).
4. **La seguridad vive en el sistema.** Un sistema de solo lectura, las ranuras A/B, las preguntas y los bloqueos los imponen el código, no se le piden al modelo por favor.
5. **Todo se puede verificar.** Cada función viene con casos de prueba y una comprobación del estado final. Esos casos son también el benchmark y los datos de entrenamiento.
6. **Una imagen, en todas partes.** El ordenador, [[glossary#qemu|QEMU]] y las máquinas de entrenamiento ejecutan exactamente la misma imagen.

## Dónde está cada cosa en el repositorio {#layout}

| Ruta | Qué hay |
| --- | --- |
| `configs/osyr_x86_64_defconfig` | la lista de Buildroot de lo que entra en la imagen |
| `package/` | nuestros propios paquetes de Buildroot: programas que Buildroot no tiene (greetd, llama-cpp-asr, los ayudantes de llamadas...) |
| `browser-build/` | la receta que compila OSYR Browser a partir del código de Firefox, aparte de Buildroot |
| `board/osyr/` | los ajustes del kernel, GRUB, la disposición del disco y los scripts que se ejecutan tras la construcción |
| `board/osyr/rootfs-overlay/` | **todo lo que OSYR añade al sistema**: la orden `osyr`, el asistente, los servicios, los ajustes |
| `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/` | el paquete de Python que hay detrás de la orden `osyr`; aquí está la mayor parte de la lógica |
| `board/osyr/rootfs-overlay/usr/lib/falken/` | las aplicaciones Falken |
| `sfu/` | el reenviador de llamadas de grupo, en Go, que funciona en el servidor |
| `scripts/` | publicación, firma, los servidores de llamadas y de sincronización, vistas previas |
| `tests/` | las pruebas (`make test`), con sustitutos del hardware y de los servicios en `tests/doubles/` |
| `bench/`, `sandbox/` | el benchmark del asistente y su sesión de pruebas desechable |
| `docs/` | planes y decisiones; `ARCHITECTURE.md` y `SECURITY.md` son los principales |
| `web/` | el sitio web en ccmai.org/osyr |

:::note
**Cómo se escriben las rutas en esta guía.** Un archivo del overlay se muestra tal como está en un OSYR en marcha: `/usr/lib/osyr/osyr/cli.py` es `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py` en el repositorio (apunta con el cursor a un enlace para ver la ruta completa). Cada nombre de archivo es un enlace al archivo en GitHub. Las demás rutas, como `scripts/publish.sh`, son relativas a la raíz del repositorio.
:::

## Palabras que encontrarás por todas partes {#words}

- **Ranura** (slot): una de las dos copias del sistema que hay en el disco (A o B).
- **Espacio** (space): la primera palabra después de `osyr`, un grupo de órdenes (`osyr net`, `osyr box`, `osyr people`).
- **Herramienta** (tool): algo que el modelo puede pedir que se ejecute: la orden `osyr`, el shell, la capacidad de una aplicación Falken.
- **Guardia** (guard): código fijo que decide si una llamada a una herramienta se ejecuta, te pregunta o se rechaza.
- **Proveedor** (provider): dónde funciona el modelo: el modelo local, o un servidor remoto que hayas añadido.
- **Persona**, **administrador**: una cuenta del ordenador; un administrador puede añadir personas y actualizar el sistema.

El resto están en el [[glossary]].

## Cómo leer esta guía {#how}

- **Las piezas** explican una parte cada una: por qué existe, cómo funciona y cuáles son sus archivos. Lee las que necesites.
- **Qué pasa cuando…** sigue un suceso a través de varias piezas, paso a paso, nombrando el programa y el archivo que actúa en cada uno. Un buen primero: [[when-you-log-in]].
- **Referencia**: cada orden `osyr` con el código que la implementa ([[commands]]), y el [[glossary]].

La guía nunca sustituye al código: cuando no coinciden, el código tiene razón y el capítulo está desfasado (la fecha de su comprobación está al final de cada página).
