---
id: commands
title: Todas las órdenes de osyr
summary: La lista completa de órdenes de osyr, leída del propio analizador de la línea de órdenes cuando se construyó esta guía, con el archivo que implementa cada una y el capítulo que la explica.
commit: 4d608411
---

Esta lista no está escrita a mano: el constructor de la guía pregunta al analizador de la orden `osyr` por cada orden y
subórden ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}}), así que siempre está completa para
el código con el que se construyó. Cada espacio se registra desde su propio módulo (una función `register`); la columna
«Código» es el módulo cuya función ejecuta la orden. Los textos de ayuda son los del propio analizador, en inglés.

Los pasos marcados como internos los ejecuta el propio sistema (al arrancar, el escritorio) y están ocultos de la
ayuda del asistente; `ui restore` es solo tuya, y el asistente no la tiene. Cómo funciona la línea de órdenes se explica en [[osyr-cli]].

## Cómo leer la lista {#read}

Cada espacio (la primera palabra después de `osyr`) tiene su propia tabla. Las subórdenes aparecen con sangría bajo su orden madre. Las columnas:

- **Orden**: lo que escribes después de `osyr`. Toda orden acepta también `--json`, en cualquier posición, y responde con los
  mismos cinco campos ([[osyr-cli#result]]).
- **Qué hace**: el texto de ayuda del analizador, en inglés sea cual sea el idioma de la página.
- **Código**: el archivo cuya función ejecuta la orden (para un espacio con muchas partes, el módulo del que vienen la mayoría).
- **Capítulo**: el capítulo de esta guía que la explica. Si está vacío, ningún capítulo reclama todavía esa orden.

## Lo que no está en la lista {#not}

- **Aplicaciones Falken.** Órdenes como `osyr notes ...` las declara cada aplicación, no el analizador, así que
  el constructor las enumera aparte, después de los espacios, con la descripción de cada aplicación ([[falken-apps]]).
- **Opciones ocultas.** Las opciones que llevan un secreto o se saltan una pregunta (`--confirm`, `--yes`, `--password`...) se
  dejan fuera de la ayuda del asistente a propósito ([[osyr-cli#help]]).
- **Otros programas.** Muchos programas se llaman `osyr-algo` (`osyr-chat`, `osyr-diag`, `osyr-install`). Son
  programas propios, no partes de la orden `osyr`, y se explican en los capítulos de sus áreas.

:::commands
:::
