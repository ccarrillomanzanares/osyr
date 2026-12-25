---
id: commands
title: Totes les ordres d'osyr
summary: La llista completa d'ordres d'osyr, llegida de l'analitzador de la línia d'ordres mateixa quan es va construir aquesta guia, amb el fitxer que implementa cadascuna i el capítol que l'explica.
commit: 4d608411
---

Aquesta llista no s'escriu a mà: el constructor de la guia demana a l'analitzador de l'ordre `osyr` totes les ordres i
subordres ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}}), de manera que sempre és completa per al
codi des del qual es va construir. Cada espai es registra des del seu propi mòdul (una funció `register`); la columna
«Code» és el mòdul la funció del qual executa l'ordre. Els textos d'ajuda són els de l'analitzador mateix, en anglès.

Els passos marcats com a interns els executa el sistema mateix (a l'arrencada, l'escriptori) i s'amaguen de l'ajuda de l'assistent; `ui restore` és només teu, i l'assistent no el té.
Com funciona la línia d'ordres s'explica a [[osyr-cli]].

## Com llegir la llista {#read}

Cada espai (la primera paraula després d'`osyr`) té la seva pròpia taula. Les subordres van sagnades sota la seva ordre mare. Les columnes:

- **Command**: el que escrius després d'`osyr`. Cada ordre també accepta `--json`, en qualsevol posició, i respon amb els
  mateixos cinc camps ([[osyr-cli#result]]).
- **What it does**: el text d'ajuda de l'analitzador, en anglès sigui quina sigui la llengua de la pàgina.
- **Code**: el fitxer la funció del qual executa l'ordre (per a un espai amb moltes parts, el mòdul d'on en vénen
  la majoria).
- **Chapter**: el capítol d'aquesta guia que l'explica. Quan és buit, cap capítol no reclama encara aquesta ordre.

## Què no és a la llista {#not}

- **Aplicacions de Falken.** Ordres com `osyr notes ...` les declara cada aplicació, no l'analitzador, de manera que
  el constructor les llista a part, després dels espais, amb la descripció de cada aplicació ([[falken-apps]]).
- **Opcions amagades.** Les opcions que porten un secret o se salten una pregunta (`--confirm`, `--yes`, `--password`...) es
  deixen fora de l'ajuda de l'assistent expressament ([[osyr-cli#help]]).
- **Altres programes.** Molts programes es diuen `osyr-something` (`osyr-chat`, `osyr-diag`, `osyr-install`). Són
  programes propis, no parts de l'ordre `osyr`, i s'expliquen als capítols de les seves àrees.

:::commands
:::
