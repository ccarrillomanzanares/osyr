---
id: commands
title: Todos os comandos osyr
summary: A lista completa dos comandos osyr, lida do próprio analisador da linha de comandos quando este guia foi construído, com o ficheiro que implementa cada um e o capítulo que o explica.
commit: 4d608411
---

Esta lista não é escrita à mão: o construtor do guia pergunta ao analisador do comando `osyr` por cada comando e
subcomando ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}}), por isso está sempre completa para
o código a partir do qual foi construída. Cada espaço regista-se a partir do seu próprio módulo (uma função `register`); a coluna
"Code" (Código) é o módulo cuja função executa o comando. Os textos de ajuda são os do próprio analisador, em inglês.

Os passos marcados como internos são executados pelo próprio sistema (no arranque, pelo ambiente de trabalho) e ficam escondidos da
ajuda do assistente; `ui restore` é só seu, e o assistente não o tem. Como funciona a linha de comandos é explicado em [[osyr-cli]].

## Como ler a lista {#read}

Cada espaço (a primeira palavra depois de `osyr`) tem a sua própria tabela. Os subcomandos aparecem indentados debaixo do pai. As colunas:

- **Command** (Comando): o que se escreve depois de `osyr`. Todos os comandos aceitam também `--json`, em qualquer posição, e respondem com os
  mesmos cinco campos ([[osyr-cli#result]]).
- **What it does** (O que faz): o texto de ajuda do analisador, em inglês seja qual for a língua da página.
- **Code** (Código): o ficheiro cuja função executa o comando (para um espaço com muitas partes, o módulo de onde vem a maioria
  delas).
- **Chapter** (Capítulo): o capítulo deste guia que o explica. Quando está vazio, nenhum capítulo reclama ainda esse comando.

## O que não está na lista {#not}

- **Aplicações Falken.** Comandos como `osyr notes ...` são declarados por cada aplicação, não pelo analisador, por isso
  o construtor lista-os à parte, depois dos espaços, com a descrição de cada aplicação ([[falken-apps]]).
- **Opções escondidas.** As opções que levam um segredo ou saltam uma pergunta (`--confirm`, `--yes`, `--password`...) ficam
  de fora da ajuda do assistente de propósito ([[osyr-cli#help]]).
- **Outros programas.** Muitos programas chamam-se `osyr-something` (`osyr-chat`, `osyr-diag`, `osyr-install`). São
  programas à parte, não partes do comando `osyr`, e são explicados nos capítulos das suas áreas.

:::commands
:::
