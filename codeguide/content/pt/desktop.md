---
id: desktop
title: O ambiente de trabalho: sway, a barra, o aspeto e a acessibilidade
short: Ambiente e aspeto
summary: A sessão gráfica depois do início de sessão: o sway e a sua configuração, a barra de cima, temas e cores de destaque, notificações, o histórico da área de transferência, ecrãs, inatividade e acessibilidade.
commit: be28ecde
---

## Porque existe esta peça {#why}

Depois do início de sessão ([[login-and-session]]) a pessoa precisa de um ecrã onde possa trabalhar: janelas, uma barra
com a hora e a bateria, notificações, uma área de transferência, uma forma de mudar o tamanho do ecrã ou de o bloquear
e, para quem não consegue ler um ecrã ou não o vê bem, formas de o fazer falar ou ficar maior. O OSYR constrói tudo
isto a partir de pequenos programas [[glossary#wayland|Wayland]] padrão e cola-os com alguns programas do OSYR. Duas
regras moldam a cola:

- **Só texto fixo.** Quando um comando muda o aspeto, o teclado ou o zoom, escreve um ficheiro de configuração a partir
  de tabelas dentro do código. Nada do que a pessoa (ou o assistente) escreve é copiado para um ficheiro que o
  [[glossary#sway|sway]] ou o [[glossary#foot|foot]] leia.
- **O ficheiro do sistema ganha.** Cada programa é arrancado com o ficheiro de definições do próprio sistema (por
  exemplo o `osyr-term` arranca o foot com `/etc/xdg/foot/foot.ini`), para que um ficheiro deixado na pasta pessoal não
  o possa substituir por inteiro.

Palavras usadas aqui: **Wayland** é o protocolo entre os programas e o ecrã; **sway** é um *[[glossary#compositor|compositor]]*
Wayland (o programa que coloca as janelas e desenha o ecrã) e o ambiente de trabalho do OSYR; **foot** é o terminal;
**mako** mostra as notificações; **swayidle** executa comandos depois de o computador estar inativo. O próprio ecrã de
bloqueio está em [[login-and-session]].

## O mapa desta peça {#map}

| Trabalho | Programa | A parte do OSYR |
| --- | --- | --- |
| janelas, teclas, espaços de trabalho | sway | {{file:board/osyr/rootfs-overlay/etc/sway/config}} |
| Alt+Tab | os eventos do sway | `switcher.py`, `osyr-switcher` |
| janelas que voltam a abrir no início de sessão | sway, foot | `restore.py`, `osyr ui restore` |
| copiar, colar, anular, refazer | foot, wmenu, bash | `foot.ini`, `editkeys.py`, `edit-keys.bash` |
| a barra | a barra do sway | `osyr-status` |
| o aspeto | sway, foot, mako, swaylock | `theme.py`, `osyr ui theme`, `osyr ui accent` |
| o ecrã inicial do chat | o terminal | `welcome.py`, `osyr ui welcome` |
| notificações | mako | `notify.py` |
| histórico da área de transferência | wl-clipboard | `clipboard.py` |
| ecrãs | saídas do sway, wl-mirror | `display.py`, `screenlayout.py`, `outputset.py` |
| inatividade, bloqueio, suspensão | swayidle, swaylock | `idle.py`, `osyr-idle` |
| gravação do ecrã | wf-recorder | `screen.py` |
| acessibilidade | sway, foot, mako | `a11y.py` |

:::map
:::

## O sway e a sua configuração {#sway}

{{file:board/osyr/rootfs-overlay/etc/sway/config}} é o ficheiro principal do sway, na sintaxe do gestor de janelas i3.
Define a tecla Super como modificador (`$mod`, Mod4), o terminal (`$term` é `osyr-term`), o teclado (`xkb_layout es` e
a repetição de teclas), o touchpad e o Xwayland (um auxiliar que deixa correr programas antigos só de X11; só arranca
quando algum o pede). Depois inclui o aspeto, associa as teclas e arranca os auxiliares da sessão:

- **Teclas.** Super+Enter abre um terminal; Super+C o assistente; Super+D um lançador (`osyr-menu`); Super+O pede um endereço ou uma pesquisa e abre-o no OSYR Browser (`osyr-web-prompt`; Super+T num separador novo); Super+Shift+B abre o OSYR Browser ([[the-box#other-browser]]); Super+V o histórico da área de transferência; Super+F1 a ajuda; Alt+Tab o alternador de janelas ([[desktop#switcher]]); Print Screen, Shift+Print Screen e Super+Shift+S capturas de ecrã ([[desktop#screenshots]]);
  Super+Espaço (mantido) fala ao assistente; Super+Esquerda e Super+Direita mostram o separador anterior ou seguinte quando a janela em foco é a do OSYR Browser, e movem o foco em qualquer
  outra janela ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/tabkey.py}}: envia ao navegador o seu próprio Ctrl+PageUp ou
  Ctrl+PageDown, por isso no primeiro e no último separador dá a volta); Super+Ctrl+L bloqueia o ecrã; Super+Shift+E termina a sessão
  (`osyr-logout`, que pergunta primeiro e lista as janelas abertas, [[login-and-session#logout]]); as teclas de volume
  e de brilho chamam `osyr audio` e `osyr ui`. As teclas marcadas `--locked` também funcionam no ecrã bloqueado:
  brilho, volume e silêncio, atender ou desligar uma chamada, parar uma gravação de ecrã ou de reunião, e ler o ecrã em
  voz alta (o que, aí, diz apenas que o ecrã está bloqueado).
- **Regras para janelas.** O OSYR Browser não tem regra nenhuma: o seu lançador põe a janela no espaço de trabalho 2;
  as janelas das
  aplicações Falken (janelas foot chamadas `falken-view`) abrem sem tomar o teclado, para que a pessoa possa continuar
  a falar ([[falken-apps]]); a janela do cofre de palavras-passe e a janela de perguntas da reunião flutuam por cima de
  todos os espaços de trabalho. O Super+A executa `osyr-voice ask`, o prompt flutuante (id de aplicação `osyr-ask`), que
  flutua no meio do ecrã e nunca abre no ecrã bloqueado ([[voice-anywhere#prompt]]).
- **Arranque** (linhas `exec`): `osyr clipboard watch`, `osyr screen layout watch` (abaixo, Ecrãs), `osyr ui restore watch` ([[desktop#restore]]), `/usr/lib/osyr/osyr-switcher` ([[desktop#switcher]]), `osyr a11y apply` (`exec_always`: em cada arranque e
  recarregamento), `osyr-idle`, `mako`, a restauração de lembretes e rotinas, o nível do microfone, o aviso de uma atualização não mantida, o aviso de que o navegador está antigo (`osyr update browser notice`) e, por fim, a janela da consola, `osyr-console`, num terminal com o título "OSYR".
- **Ficheiros extra.** A configuração termina a incluir `/etc/sway/config.d/*` (os do sistema: só
  {{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}}) e `~/.config/sway/config.d/*` (os da
  pessoa, e os ficheiros que os comandos do OSYR lá escrevem: `10-osyr-keyboard.conf`, `30-osyr-theme.conf`,
  `40-osyr-a11y.conf`, `50-osyr-displays.conf`). Os ficheiros são lidos por essa ordem, por isso um posterior anula um
  anterior: o alto contraste (40) ganha sempre ao aspeto (30).

O `osyr-session` arranca o sway ([[login-and-session]]). Os pacotes vêm do sway do próprio [[glossary#buildroot|Buildroot]],
do [[glossary#cage|cage]], do foot e do wlroots (veja `configs/osyr_x86_64_defconfig`) e dos pequenos do OSYR em
`package/` (abaixo).

## Alt+Tab: o alternador de janelas {#switcher}

*Novo na v0.75.0.* Alt+Tab percorre todas as janelas da sessão, em todos os espaços de trabalho, as usadas mais
recentemente primeiro; Alt+Shift+Tab anda para trás, largar o Alt vai para a janela marcada e Escape fica onde está. O
sway não guarda uma lista das janelas usadas recentemente e não sabe dizer quando o Alt é largado depois de se premir
outra tecla, por isso um pequeno serviço por sessão faz as duas coisas:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-switcher}}, que executa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/switcher.py}}.

- Segue os eventos de janelas do sway e mantém a ordem pela qual as janelas tiveram o foco.
- As duas teclas são associações `nop` (não arrancam nenhum programa): o sway avisa o serviço pelo seu evento
  `binding`.
- O primeiro toque mostra a lista como uma [[glossary#layer-surface|superfície em camada]] que toma o teclado (um
  cliente Wayland mínimo próprio, desenhado com o Pillow nas cores do aspeto, no máximo `MAX_ROWS` = 12 linhas de cada
  vez). Quando o compositor diz que o Alt foi largado, a janela escolhida recebe o foco no seu espaço de trabalho; uma
  janela em ecrã inteiro que a taparia sai do ecrã inteiro.
- Se não for possível mostrar a lista, cada toque foca logo a janela seguinte. Uma lista deixada aberta é fechada ao
  fim de `MAX_OPEN_SECONDS` (60) e nada muda.

As janelas no scratchpad do sway não são listadas, nem as barras; a janela do OSYR Browser tem a etiqueta «Browser». As teclas não são `--locked`, e o serviço também pergunta ao bloqueio: nada
muda num ecrã bloqueado. As mudanças e as falhas ficam registadas no rasto como `alttab`, nunca com o título de uma
janela.

## As suas janelas voltam a abrir {#restore}

*Novo na v0.75.0.* Depois de um reinício, ou de terminar e iniciar sessão, as janelas que estavam abertas voltam aos
seus espaços de trabalho, flutuantes ou em ecrã inteiro como estavam.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/restore.py}} é ao mesmo tempo o serviço (`osyr ui restore watch`,
arrancado pelo sway) e o comando. Está ligado a não ser que a pessoa o desligue.

Repõe três tipos de janela: os **terminais** com a shell da pessoa (cada um na sua pasta) e as janelas das
**aplicações Falken** que têm uma vista (Notes, Agenda, Mail, Photos, Documents, Sheets, Slides, Diagrams, Contacts,
Music, Videos; [[falken-apps]]).

**O terceiro tipo: o OSYR Browser** (desde a v0.76.0). Dele só se guarda que estava aberto e, de cada uma das suas janelas, o espaço de trabalho, a ordem, flutuante, ecrã inteiro e foco; nem ecrã, nem título, nem endereço, nem perfil. Vem depois dos terminais e das vistas: o seu lançador ([[the-box#other-browser]]) é arrancado uma só vez, sem endereço, no modo silencioso, e é-lhe dito o espaço de trabalho da primeira janela quando é um número (`OSYR_OTHER_BROWSER_DESKTOP`). O navegador volta a abrir as suas janelas e separadores, como faz por predefinição se a pessoa não o tiver mudado; depois de o lançador terminar, as janelas novas são levadas para os espaços de trabalho guardados pela ordem em que chegaram, enquanto houver de ambos. Não é arrancado se já estiver a correr. Se a verificação do lançador não encontrar nenhum navegador instalado, as suas janelas são retiradas sem aviso. Primeiro terminam-se os terminais e as vistas, também o foco; toda a fase do navegador demora no máximo 40 segundos (`BROWSER_WAIT`). O navegador nunca é uma janela que não pôde ser aberta: nem aviso nem nada guardado à parte, e uma janela que chega tarde é levada na mesma para o seu espaço de trabalho. Este arranque não mostra aviso nenhum (`OSYR_OTHER_BROWSER_RESTORE`).

**O que não volta:** o que estava escrito ou a correr num terminal, texto por guardar, chamadas, gravações, programas da
caixa e outros programas, e uma fotografia ou um correio escolhido pelo número numa lista. O chat abre sozinho.

| Comando | O que faz |
| --- | --- |
| `osyr ui restore [status]` | ligado ou desligado, e quantas janelas estão guardadas |
| `osyr ui restore on` | liga-o (a predefinição); as janelas que não puderam ser abertas são retiradas |
| `osyr ui restore off` | desliga-o e apaga o que está guardado |
| `osyr ui restore pause` / `resume` | guarda o que há e não regista mudanças / volta a registar |
| `osyr ui restore forget` | apaga o que está guardado; a mudança seguinte volta a ser registada |
| `osyr ui restore now` | abre o que está guardado e ainda não está aberto |

Estes comandos são da pessoa: o analisador do assistente não os tem (`PERSON_COMMANDS` no `ui.py`).

**O que é guardado**, em `~/.local/state/osyr/session.json` (modo 0600, com a cópia anterior ao lado): para cada janela,
o seu tipo, espaço de trabalho, ecrã, ordem, flutuante, ecrã inteiro e foco, e ou a pasta do terminal ou o que se pediu
à vista que mostrasse (o que pode incluir palavras de pesquisa e nomes de notas, eventos, contactos e documentos). Nunca
o título de uma janela, um endereço web ou uma linha de comandos. O `osyr backup` deixa estes ficheiros de fora
([[everyday-tools#backup]]).

**Quando é guardado:** 2 segundos depois do último evento de janelas do sway (`DEBOUNCE`) e a cada 30 segundos
(`EVERY`). Menos janelas do que antes só são guardadas após 10 segundos de sossego (`SHRINK`), e nada depois de se ver
um fim de sessão ou um encerramento: as janelas que se fecham quando o computador se desliga não são uma escolha da
pessoa.

**A reposição** corre uma vez, no arranque do ambiente de trabalho:

1. Espera que os ecrãs sejam repostos ([[desktop#screens]]; o serviço da disposição deixa uma marca), por um ecrã
   desbloqueado e, enquanto uma nova versão do sistema estiver à experiência, que essa versão seja mantida
   ([[updates#trial]]). Uma versão que não foi mantida não abre nada e não regista nada.
2. Abre as janelas uma de cada vez, sem lhes dar o teclado, e leva cada uma para o seu espaço de trabalho. Um terminal
   cuja pasta desapareceu, ou não é da pessoa, abre na pasta pessoal.
3. A janela que tinha o foco só o recupera se a pessoa entretanto não tiver tocado em nada.
4. Uma janela que não pôde ser aberta é guardada num ficheiro à parte e tentada de novo no início de sessão seguinte
   ou com `now`.

:::why
O ficheiro é tratado como não fiável: diga o que disser, só três coisas são alguma vez arrancadas, cada uma com uma lista de argumentos fixa e sem shell: o lançador do OSYR Browser, o terminal do OSYR e uma vista Falken para um dos pedidos de leitura listados. E
se o ambiente de trabalho cair durante uma reposição, ou nos 30 segundos a seguir (`GUARD`), ela não se repete sozinha
em cada início de sessão: um aviso propõe `osyr ui restore now`, e nada é registado até a pessoa decidir.
:::

## Copiar, colar, anular e refazer {#editkeys}

*Novo na v0.75.0.* As mesmas teclas funcionam em todas as janelas, terminais incluídos: Ctrl+C copia, Ctrl+V cola,
Ctrl+Z anula e Ctrl+Y refaz o que escreve. Num terminal, Ctrl+C também para programas, por isso só copia quando há texto
selecionado (e limpa a seleção); sem nada selecionado vai para o programa. Ctrl+Shift+C e Ctrl+Shift+V já não fazem
nada. Um arrastar simples do rato seleciona texto também num programa que toma o rato (vim, htop); os cliques e a roda
continuam a ir para o programa, Alt+arrastar é do programa e Ctrl+arrastar seleciona um retângulo.

| Onde | Como é feito |
| --- | --- |
| terminais | o `foot.ini` e dois patches ao foot ({{dir:board/osyr/patches/foot}}): o `0003` acrescenta a ação «copiar só com uma seleção» (uma tecla mantida fá-lo uma vez), o `0004` a opção `drag-selects` |
| as perguntas no topo do ecrã (Super+D, Super+O, Ctrl+L) | um patch ao `wmenu` ({{file:board/osyr/patches/wmenu/0002-same-editing-keys.patch}}): Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+Z, Ctrl+Y; Esc fecha. O que se escreve num campo de palavra-passe nunca é copiado |
| o indicador da shell | {{file:board/osyr/rootfs-overlay/usr/share/osyr/edit-keys.bash}} |
| o chat e o prompt flutuante | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/editkeys.py}} |

- **A shell.** O terminal transforma Ctrl+Z em «suspender» antes de a shell o poder ler, por isso o `edit-keys.bash`
  desliga isso enquanto o indicador espera e volta a ligá-lo antes de um comando correr: Ctrl+Z continua a suspender um
  programa em execução. Anular e refazer precisam das teclas habituais da shell (emacs). Todo o
  [[glossary#bash|bash]] interativo lê o ficheiro: {{file:board/osyr/rootfs-overlay/etc/bash.bashrc}} (que o bash só lê
  por causa de {{file:board/osyr/patches/bash/0001-system-bashrc.patch}}),
  {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-keys.sh}} para as shells de entrada, o `.bashrc` que o OSYR dá a
  cada pessoa, e a shell da caixa, à qual o texto é entregue ([[the-box]]).
- **O texto colado espera pelo Enter.** Com a [[glossary#bracketed-paste|colagem delimitada]], uma quebra de linha
  dentro de uma colagem não executa nada. {{file:board/osyr/rootfs-overlay/etc/inputrc}} liga-a para todos os programas
  que leem linhas com o [[glossary#readline|readline]], e `/etc/osyr/inputrc` para o chat. No chat, o `chatline.py`
  trata de escrever e colar enquanto o assistente trabalha ([[assistant#waiting]]).
- **Perguntas.** O `fresh()` no `editkeys.py` deita fora o que foi escrito ou colado antes de uma pergunta, para que só
  teclas premidas depois dela a respondam. Espera por 350 ms de silêncio (`QUIET`), mais do que o atraso de repetição do
  teclado (`repeat_delay 300` em `/etc/sway/config`): uma tecla premida mesmo antes da pergunta e ainda mantida não
  envia nada até à primeira repetição, e um Enter mantido assim teria respondido sim a uma pergunta `[Y/n]`. Um atraso
  maior definido à mão, ou o de outro computador que escreve por SSH, fica fora desta proteção. Desde a v0.76.0 a mesma
  regra cobre o primeiro arranque, o teste de hardware, a consola que aparece ao sair do assistente, os pedidos de
  palavra-passe e a janela da chamada (como os comandos `osyr` perguntam está em [[osyr-cli]]).
Um texto colado que ainda está a chegar é deitado fora até à sua marca de fim, até passarem 3 s sem nenhum byte, ou 6 s depois do seu início.

## Capturas de ecrã {#screenshots}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-screenshot}} tira a imagem com o `grim`, guarda-a em
`~/Pictures/Screenshots` (ficam as 50 mais recentes) e regista o resultado no rasto.

| Como | O que obtém |
| --- | --- |
| Print Screen | o ecrã inteiro, guardado e copiado para a área de transferência |
| Shift+Print Screen, Super+Shift+S, `osyr ui screenshot --area` | um retângulo escolhido com o rato (`slurp`), guardado e copiado; Escape cancela |
| `osyr ui screenshot` | o ecrã inteiro, guardado |

Só se escolhe um retângulo de cada vez, a escolha termina sozinha passados 120 segundos e um com menos de 5 pixéis não
tira nada. O comando `osyr ui screenshot` (não as teclas, que são da própria pessoa) recusa enquanto uma palavra-passe
pode estar no ecrã ou uma chamada mostra vídeo; com `--area` volta a olhar depois de o retângulo ter sido escolhido. O
histórico da área de transferência não guarda imagens ([[desktop#clipboard]]).

## A barra: osyr-status {#bar}

O sway executa uma barra de estado. Em `/etc/osyr/theme/sway.conf` o `status_command` da barra é
{{file:board/osyr/rootfs-overlay/usr/bin/osyr-status}}, um processo Python de longa duração que escreve uma linha a cada
5 segundos (ou logo que recebe o sinal SIGUSR1, que os comandos de voz e de teclas enviam). Nos aspetos escuro e claro
fala o protocolo JSON da swaybar, com cores e blocos; no aspeto clássico escreve o estado simples de uma linha de
antes. Mostra, quando relevante: a câmara e o microfone em uso, `● ASK` enquanto o prompt flutuante verdadeiro está aberto (só para a janela que o chat
arrancou, `ask.live_window`), o assistente (pronto, a arrancar ou desligado para o modelo local; o fornecedor e o seu modelo para um remoto), quão cheio
está o contexto do chat, a rede, o volume, a bateria, a temperatura, a memória livre e a hora. A rede usa `osyr.net`, o
mesmas funções do `osyr net status` (`net.connection()`: o `ip` e os objetos do iwd por D-Bus, 15 s cada um; um motivo novo por que não o consegue saber vai uma vez para o registo da barra). As palavras vêm na língua do sistema (`theme.bar_words`). Um assistente remoto é nomeado por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#remote_label}} («VPS QWEN4 35B»: o fornecedor e um nome curto do modelo, `short_model()`), que o ecrã inicial do chat também usa, por isso ambos o nomeiam da mesma forma.

## O aspeto: temas e destaque {#look}

Existem quatro aspetos: `dark` (o predefinido), `light`, `contrast` (alto contraste) e `classic` (o antigo fósforo
verde, barra em baixo). Há oito cores de destaque (`blue`, `green`, `teal`, `orange`, `pink`, `purple`, `amber`,
`phosphor`). A escolha da pessoa vive em `~/.config/osyr/theme.conf` (`THEME=`, `ACCENT=`), escrita por
`osyr ui theme` e `osyr ui accent` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#theme_cmd}} e
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py#accent_cmd}}); o instalador também o escreve, a partir do da pen, para a primeira pessoa do disco ([[install-and-first-start#carry]]). `contrast` não é guardado em `theme.conf`: é
o interruptor de acessibilidade (`osyr a11y contrast`) sobre um dos outros aspetos, e `theme.effective()` combina-os.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/theme.py}} contém as tabelas: `PALETTES` (cores de escuro e claro),
`ACCENTS` (uma cor para escuro e uma para claro), `ANSI` (as 16 cores dos terminais), tipos de letra (`UI_FONT` Inter,
`TERM_FONT` JetBrains Mono, `MONO_FONT` DejaVu Sans Mono) e os valores clássicos. Destas, uma função, `sway_text`,
produz o texto da secção de aspeto do sway; o texto do aspeto predefinido é o ficheiro
{{file:board/osyr/rootfs-overlay/etc/osyr/theme/sway.conf}}, entre marcas "generated", e um teste verifica que o ficheiro
é igual ao que a função escreve. Quando o aspeto muda, `apply_session`:

1. escreve `~/.config/sway/config.d/30-osyr-theme.conf` (`write_sway`, através de `atomic_write`: um ficheiro
   temporário e depois uma mudança de nome, para que nunca exista um ficheiro meio escrito; `changing()` toma um
   bloqueio para que duas mudanças ao mesmo tempo fiquem ambas);
2. reescreve o ficheiro de acessibilidade, cujo tipo de letra da barra segue o aspeto;
3. recarrega o sway (barra incluída) quando um ficheiro mudou, e atualiza os espaços e bordas das janelas já abertas;
4. a não ser que o alto contraste esteja ligado, recolore os terminais abertos com as sequências de escape de cor padrão
   (OSC 4, 10, 11, 12) escritas nos seus próprios terminais (`recolour_terminals`);
5. diz ao [[glossary#mako|mako]] que modo usar (`makoctl mode`, `mako_mode`).

Os terminais novos recebem as suas cores do `osyr-term`, que dá ao foot a paleta como opções `-o`. O ecrã de bloqueio
lê o mesmo ficheiro ([[login-and-session]]). Depois de cada mudança, `login.sync_later` copia o aspeto para o espelho
do ecrã de início de sessão ([[login-and-session#login-py]]). Fora de uma sessão gráfica a mudança é guardada e o
comando diz "(from the next login)" (a partir do próximo início de sessão).

### Tipos de letra {#fonts}

A Inter (interface) e a JetBrains Mono (terminais) são ficheiros únicos de tipo de letra variável obtidos por pacotes
do Buildroot ({{file:package/inter-font/inter-font.mk}}, {{file:package/jetbrains-mono-font/jetbrains-mono-font.mk}});
o Noto Color Emoji vem de {{file:package/noto-emoji/noto-emoji.mk}}.
{{file:board/osyr/rootfs-overlay/etc/fonts/local.conf}} diz ao fontconfig que o nome "Inter" quer dizer "Inter
Variable", e que o DejaVu Sans Mono e depois o tipo de letra de emojis a cores são os recursos para caracteres que um
tipo de letra não tem. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fontcache.py#refresh}} executa `fc-cache` uma
vez depois de cada imagem nova (no início de sessão, a partir de `osyr-skel-sync`), porque os tipos de letra novos de
uma imagem atualizada tinham ficado por ver atrás de uma cache antiga.

## O ecrã inicial do chat {#welcome}

O que o chat mostra ao abrir escolhe-se como o aspeto: `osyr ui welcome summary|greeting|brand`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#welcome_cmd}}), guardado para cada pessoa em
`~/.config/osyr/welcome.conf` (`WELCOME=`) e lido de forma estrita: qualquer outra coisa é `summary`, o predefinido. `summary` cumprimenta
a pessoa conforme a hora e mostra sempre três cartões, também num computador novo e vazio: HOJE (as próximas marcações da agenda, ou «Nada hoje nem amanhã» e um pedido de exemplo), CORREIO (os correios novos da cópia local, ou «Nada de novo» e quando foi verificado pela última vez, ou «Ainda não verificado»; sem conta, «Ainda sem conta de correio» e `/mail account`) e ESTE COMPUTADOR (o assistente que responde, a rede, a bateria se houver, a versão ou uma atualização pendente); `greeting` mostra quatro pedidos de exemplo; `brand` mostra OSYR em letras grandes e
só as afirmações que são verdadeiras neste computador (uma pasta pessoal cifrada, nenhuma conta online necessária). O chat desenha-o com
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/welcome.py#screen}}.
- **Afirmações de privacidade só quando são mesmo verdadeiras.** «As tuas conversas ficam neste computador» e «Modelo local» só aparecem quando `strictly_local()` do chat o diz: o modelo local é o assistente escolhido, não há um segundo fornecedor configurado e o chat não está no modelo local só porque o de fora falhou. Caso contrário, a linha de rodapé só nomeia quem responde.

- **Só dados locais, em meio segundo.** `Gather` lê cada cartão numa thread própria logo que o chat arranca,
  a partir de ficheiros que já estão no computador (o ficheiro da agenda através do leitor da aplicação Agenda, a pasta do correio e
  o índice do Correio, `power.battery()`, a resposta guardada da verificação de atualizações) e, num fio próprio, `net.connection()`: dois programas locais (`ip`, e busctl a perguntar ao iwd) com 1 s cada um (`NET_TIMEOUT`), nunca um pedido para fora; o que não consegue saber não dá linha, nunca «Sem rede». O que não está pronto 0,5 s depois fica de fora; um
  cartão que falha fica de fora e fica registado no registo do chat (`welcome_card`), tal como o motivo por que não se conseguiu saber uma parte (`partial`).
- **Um só nome para o assistente.** O cartão e o rodapé nomeiam-no com {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#assistant_label}}: um fornecedor remoto como a barra o nomeia. A barra não nomeia o modelo local; o cartão nomeia-o pelo nome curto do ficheiro que o `llama.conf` indica (lido, nunca perguntado ao servidor) e o rodapé diz «Assistente neste computador».
- **Uma só regra para o ponto do assistente.** A barra e o rodapé sob o prompt desenham o mesmo ponto, calculado por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#dot_tone}}: verde quando {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py#local_only}} diz que nada está preparado para enviar uma conversa para fora (o modelo local é o assistente escolhido e não há segundo fornecedor); âmbar com um fornecedor externo, com um segundo fornecedor externo (a barra diz «Assistente pronto (+ servidor)», o rodapé «Assistente neste computador + servidor») e, na barra, enquanto o modelo local arranca; vermelho quando o assistente não responde. O rodapé não faz nenhuma chamada à rede: com um fornecedor externo fica âmbar (só a barra passa a vermelho quando ele deixa de responder) e fica vermelho quando o chat voltou ao modelo local. Com alto contraste o ponto é sempre amarelo e as palavras dizem-no. `strictly_local()` é `local_only()` mais «não estar numa alternativa».
- **Redesenhado ao mudar de tamanho.** O ecrã inicial é desenhado de novo quando a janela muda de tamanho no primeiro prompt vazio (`REDRAW` em `osyr-chat`), e os cartões são lidos outra vez, por isso uma conta de correio guardada entretanto aparece. Se algo mais foi escrito no ecrã ao início (um aviso, as notícias), não se redesenha, para não o perder. A janela da conta de correio que o chat abre (`held_command`) diz «Prime Enter para fechar esta janela» e fecha com Enter, na língua do sistema.
- **Calmo, e nunca vazio.** No máximo três linhas sob cada etiqueta (`LINES`). Uma linha de cartão é uma `Line`: se não cabe na sua caixa, diz o mesmo em menos colunas (`short`: «Hoje livre», «Bat 64 %»); uma dica esbatida ocupa as linhas livres (`fit()`). Nunca cortados: a bateria (um nome de wifi longo cede, `fit_one()`), `/update` e `/mail account`; abaixo de 70 colunas `one_line()` corta primeiro as outras partes e depois deixa de fora a bateria antes de um aviso de atualização. «Leio-te isto?» só é oferecido quando um cartão tem algo para ler (marcações, correio novo).
- **Texto, não imagens.** As caixas são linhas Unicode medidas em células do terminal (`width()`: um acento ocupa uma célula, o chinês, o japonês ou o coreano
  duas), por isso as margens ficam direitas com qualquer nome. Abaixo de 70 colunas os cartões passam a linhas simples. `Style` vai buscar as
  cores ao aspeto: a cor de destaque em escuro e claro, só negrito e as cores do terminal em alto contraste e
  clássico, nada sem um terminal a cores.
- **Sete línguas** em `TEXTS`. O aspeto clássico continua a escrever antes o seu velho letreiro e uma frase de filme.

## Terminal, lançador e pequenos programas {#small}

| Programa | O que faz |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/bin/osyr-term}} | arranca o foot com `/etc/xdg/foot/foot.ini` e o contraste e o tamanho de letra da pessoa (`a11y.foot_command`); se algo falhar, abre mesmo assim o foot simples. Os seus programas são normais quando a memória acaba (100, [[login-and-session#memory]]), exceto no terminal do próprio chat |
| {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} | as definições do foot: tipo de letra, margens, histórico de 5000 linhas, a paleta escura; o OSC 52 (um programa a ler ou preencher a área de transferência) desligado e os avisos do próprio terminal sem mostrar nada, e as teclas de copiar, colar e arrastar de [[desktop#editkeys]], porque um programa da caixa também corre no foot ([[the-box#terminal]]); `pipe-visible` associado a uma tecla que nenhum teclado tem (para ler em voz alta) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-term-open-link}} | o que o foot executa quando a pessoa escolhe uma ligação no modo URL (`[url] launch` do `foot.ini`). Só passam `http://` e `https://` (o foot entrega uma ligação `file:` como um simples caminho, que o navegador procuraria na web); um endereço com um espaço, uma barra invertida, um carácter que não se vê, um carácter não ASCII ou com mais de 2000 caracteres é recusado. Antes de abrir seja o que for, uma pergunta (`osyr-menu`) nomeia o sítio ("not secure" no `http` simples) e traz o endereço inteiro como único item: Enter abre-o com `osyr browser open --target=ENDEREÇO --new-tab` (no OSYR Browser), Esc sai, e o texto escrito não abre nada. Cada recusa é um aviso do ambiente de trabalho, porque o foot não envia a saída do programa para lado nenhum |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu}} | `wmenu` (ou `wmenu-run` com `--run`) com as cores e o tipo de letra do aspeto vindos de `theme.menu_args`; se falhar, as cores clássicas. O que arranca toma o lugar de um programa normal quando a memória acaba (100) |
| {{file:board/osyr/rootfs-overlay/etc/osyr/inputrc}} | as teclas do editor de linha do assistente (com anular e colagem delimitada), lido em vez de `~/.inputrc` para que um ficheiro no home não possa mudar o que uma tecla escreve |
| `usr/share/X11/locale/` | a tabela Compose da libX11 (licença MIT), sem a qual as teclas mortas (acentos) não funcionam com a disposição espanhola |

**Ligações num terminal sem rato** (v0.74.0). Um programa que escreve uma ligação comprida partida em várias linhas (uma ligação de início de sessão) não deixa ao rato maneira de a selecionar, e não se pode confiar no texto de um terminal, porque quem o escolhe é um programa. Por isso o `foot.ini` atribui Ctrl+Shift+Y (`show-urls-copy`) ao modo URL do foot, que põe uma etiqueta de letra em cada ligação do ecrã; escrever uma etiqueta copia essa ligação para a área de transferência. Ctrl+Shift+O é a tecla própria do foot para as mesmas etiquetas e abre a ligação através de `osyr-term-open-link`. Ambas são teclas premidas pela própria pessoa e a cópia é feita pelo foot, pelo que a decisão sobre o OSC 52 se mantém: um programa continua sem poder ler nem preencher a área de transferência. Dois dos remendos do foot ({{dir:board/osyr/patches/foot}}) tornam as etiquetas honestas: o `0001` faz cada etiqueta trazer o endereço para onde a ligação vai de facto (o texto que um programa escreve para uma ligação pode dizer um endereço e apontar para outro) e o `0002` move para a esquerda uma etiqueta que a margem direita da janela cortaria. [[build-and-image#externalmk]] aplica-os. As etiquetas ainda se podem tapar umas às outras, e é por isso que o abridor pergunta primeiro com uma pergunta que não se pode tapar. O raciocínio de segurança está em `docs/SECURITY.md`, «The terminal».

## Notificações {#notify}

O **mako** mostra as notificações; as suas definições são {{file:board/osyr/rootfs-overlay/etc/xdg/mako/config}}: o
aspeto escuro por predefinição, e os outros aspetos como *modos* (`theme-light`, `theme-classic`, e `a11y-contrast`, que
vem depois deles para ganhar). Os avisos críticos ficam até serem fechados. Os avisos da câmara e da gravação vão para a
camada de sobreposição, por cima das janelas em ecrã inteiro. Mais um modo, `call-share`, esconde todos os outros avisos
enquanto uma chamada privada partilha o ecrã inteiro.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/notify.py}} envia-os sem libnotify: `send()` chama
`org.freedesktop.Notifications.Notify` através de `busctl`; uma etiqueta `replace` deixa um aviso novo tomar o lugar do
antigo. Para várias pessoas num computador acrescenta `send_to_user` e a **fila dos administradores**: `send_to_admin`
mostra um aviso de atualização ou de saúde à pessoa que está no ecrã se for administrador; caso contrário `queue()`
guarda-o como um pequeno ficheiro em `/var/lib/osyr/notices` (no máximo 50).
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-notices}} (`osyr-notices show`, arrancado pelo `osyr-session`)
mostra-os e remove-os quando um administrador inicia sessão; para qualquer outra pessoa não faz nada.

## Histórico da área de transferência {#clipboard}

`osyr clipboard watch` (arrancado pelo sway) executa `wl-paste --watch osyr clipboard record`. Cada cópia de texto passa
por `record` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clipboard.py#record}}, que guarda as 30 mais recentes
(`MAX_ENTRIES`) em `$XDG_RUNTIME_DIR/osyr/clipboard-history.json`, modo 0600, perdidas ao terminar a sessão a não ser
que `osyr clipboard history keep on` (então `~/.local/share/osyr/clipboard-history.json`). Nunca guarda uma cópia que
pareça uma palavra-passe: uma que a origem marque (tipos com "password", "sensitive" ou "secret" no nome), uma feita
enquanto a janela de um gestor de palavras-passe tem o foco (`MANAGERS`), ou uma só palavra com forma de chave
(`looks_secret`; pode saltar uma palavra inocente, que é o erro mais barato). Textos com mais de 100 000 caracteres e
imagens não são guardados. Super+V executa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick}}: lista o
histórico no lançador e põe a escolha de volta na área de transferência; depois prime Ctrl+V. (Nesta lista, Ctrl+C escolhe a entrada, como Enter: a sua linha é encurtada, a entrada está inteira.) O assistente nunca recebe
o histórico a não ser através da ferramenta de área de transferência do chat com pré-visualizações curtas, e os
comandos `osyr clipboard` são-lhe recusados.

## Ecrãs {#screens}

`osyr ui display` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/display.py}}) lista, liga e desliga, define a
resolução ou a escala, estende ou espelha ecrãs. Lê as saídas do sway (`swaymsg -t get_outputs`) e aplica cada alteração
logo (verificada: ver «O sim do sway não é de confiança» abaixo); também a recorda por modelo de monitor (marca, modelo
e número de série) em `~/.config/sway/config.d/50-osyr-displays.conf`, para que um monitor ligado outra vez volte como
estava. Uma definição que não pegou não é escrita aí. Um modo que o ecrã não oferece é recusado antes de se perguntar ao
sway (`UI_BAD_MODE`): o sway responderia que sim e recorreria ao modo preferido do ecrã. O sway não sabe
espelhar, por isso `mirror` executa o **wl-mirror**, uma janela em ecrã inteiro no ecrã de destino que copia a origem.
`osyr ui brightness` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py}}) pede ao [[glossary#logind|logind]] que
defina a luz de fundo (nunca abaixo de 5 %: um ecrã preto sem forma fácil de voltar). `osyr ui keyboard` escreve o
ficheiro do teclado e avisa o sway logo; a consola de texto mantém de propósito a disposição escolhida no primeiro
arranque, porque uma frase-chave escrita com uma disposição não pode ser escrita com outra. `osyr ui clock` escolhe um
relógio de 12 ou 24 horas para a barra e o ecrã de bloqueio.

### O sim do sway não é de confiança {#verified}

*Novo na v0.72.0.* No portátil de 2014 do dono (um chip gráfico AMD com o
controlador `radeon`, que não tem modesetting atómico), o sway respondeu `success: true` a
`output HDMI-A-1 position 1366 0`, o seu próprio registo dizia que a alteração falhara, e o `get_outputs` continuava a
mostrar o lugar antigo. A disposição recordada foi reposta sem efeito e o vigilante gravou depois a disposição errada.
Desde então todas as definições de saída que o código do próprio OSYR envia passam por uma só função,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/outputset.py#change}}: a disposição recordada reposta, cada escritor
de `osyr ui display`, `osyr screen on|off` e o zoom da acessibilidade. Os seus passos:

1. Envia os comandos; um comando que o sway recusa com um erro é deixado em paz e comunicado.
2. Olha outra vez para o `get_outputs` (até `PATIENCE` = 1,5 segundos, porque o sway executa um comando um instante
   depois de responder) e compara o que foi pedido (ligado ou desligado, modo, escala, transformação, posição) com o que
   lá está (`matches`). Um modo compara-se com o que o sway escolhe da lista do próprio ecrã: a taxa de atualização mais
   próxima desse tamanho.
3. O que não pegou é enviado **mais uma vez, dentro de uma sequência de energia** que funcionou quando feita à mão: a
   energia de todos os outros ecrãs acesos desligada, `POWER_OFF_WAIT` (1 s), os comandos, `CHANGE_WAIT` (2 s), a energia
   deles ligada de novo (sempre, num `finally`, e nunca a um ecrã que um `disable` da sequência acabou de desligar). A
   energia é depois lida de volta: um ecrã ainda escuro recebe mais um `power on`, e se continuar escuro o registo diz
   `POWER_STILL_OFF`. O ecrã que fica aceso é o primeiro externo entre os que não pegaram. Sem nenhum outro ecrã aceso,
   cicla-se em vez disso a energia do próprio ecrã; o código diz que essa variante não foi testada em hardware.
4. Olha outra vez e responde com uma palavra: `DIRECT` (pegou logo), `RECOVERED` (pegou na sequência), `FAILED` ou
   `BUSY`. Nunca repete em ciclo e nunca executa mais de uma sequência por chamada.

As respostas que uma pessoa ou o assistente recebe: `osyr ui display` diz `SCREEN_NOT_CHANGED` («os ecrãs não mudaram,
nada foi gravado», com a saída: desligar o cabo do monitor e voltar a ligá-lo, ou reiniciar com ele ligado); `osyr screen
on` diz `SCREEN_NOT_ON` e `osyr screen off` diz `SCREEN_NOT_OFF`; o zoom também diz `SCREEN_NOT_CHANGED` (abaixo). Uma
alteração que só precisou da segunda tentativa fica apenas registada (`RECOVERED`).

Dois processos não podem executar a sequência ao mesmo tempo, e o vigilante (abaixo) não deve gravar o estado a meio.
Por isso cada alteração mantém um `flock` em `screen-change.lock`, na pasta de execução da própria sessão
(`$XDG_RUNTIME_DIR/osyr`); os usos dentro de um mesmo processo contam como um. Uma alteração que não o consegue obter em
`LOCK_WAIT` (15 s) não envia nada e responde `BUSY`: os comandos dizem `SCREENS_BUSY` («Está a decorrer outra alteração
dos ecrãs; nada foi alterado»). Dois ficheiros pequenos na mesma pasta levam factos entre processos: `screen-failed.json`
(o identificador do processo e um prazo `FAILED_KEEP` = 30 s à frente no relógio monótono da máquina) diz que uma
alteração falhou, e `screen-dark.json` lista os ecrãs que uma sequência desligou, até a sua energia voltar. Se uma
sequência é cortada a meio (o SIGTERM é transformado numa exceção durante ela, para o `finally` correr; o SIGKILL não
pode ser), a lista fica, e `recover_dark()` volta a ligar a energia desses ecrãs no arranque seguinte do vigilante e
sempre que nenhum ecrã esteja aceso (`DARK_RECOVERED`). Os ecrãs escuros sem essa lista são o apagamento do programa de
inatividade (`output * power off`, [[desktop#idle]]) e são deixados em paz. Os ficheiros são lidos como não fiáveis:
têm de ser ficheiros normais do mesmo utilizador, pequenos e não ligações.

**A disposição dos ecrãs.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screenlayout.py}} (`osyr screen layout`)
recorda, para cada *conjunto* de ecrãs ligados, o que a pessoa fez: cada ecrã ligado ou desligado, o seu modo, escala,
rotação e posição, e que ambientes de trabalho (espaços de trabalho do sway) estão em que ecrã. Um ecrã é conhecido
pela sua marca, modelo e número de série vindos de `swaymsg -t get_outputs` (pelo nome do conector, como `eDP-1`,
quando estes estão vazios ou "Unknown"); um conjunto é a lista ordenada deles, por isso um portátil sozinho e o mesmo
portátil numa secretária com o seu monitor são duas disposições. O serviço é `osyr screen layout watch`, iniciado pela
configuração do sway. Repõe a disposição recordada no arranque do ambiente de trabalho e sempre que um ecrã é ligado
ou retirado, e segue os próprios eventos `output` e `workspace` do sway (`swaymsg -t subscribe`), por isso vê todas as
maneiras de alterar um ecrã: `osyr ui display`, um comando `swaymsg`, ou um ambiente de trabalho mudado à mão. Uma
rajada de eventos é uma só gravação, feita `DEBOUNCE` (1,5) segundos depois do último (uma alteração dos ecrãs feita pelo próprio OSYR mantém o bloqueio
acima, e o vigilante não grava enquanto outro processo o mantiver: `WAIT_OWN_CHANGE`, e volta a olhar depois da
calma seguinte). O `osyr ui display` também pede
logo uma gravação (`note_change`), por isso uma alteração fica guardada mesmo quando o vigia não está a correr. O ciclo
que vê um ecrã ligado ou desligado aplica a disposição recordada do novo conjunto e nunca grava antes, porque a
colocação dos ambientes de trabalho feita pelo próprio sway não é a escolha da pessoa; um `swaymsg reload`, que o
próprio OSYR faz para o tema e o zoom, é tratado da mesma maneira.

A disposição recordada também é reposta através de `outputset.change`. Se essa alteração FALHOU (a sua, ou o
`screen-failed.json` de outro processo), o que o sway mostra então não é a escolha da pessoa: enquanto os ecrãs
ficarem exatamente assim, o vigilante não grava nada e regista `KEPT_AFTER_FAILED`, e a primeira alteração que a pessoa
fizer depois é gravada como de costume. Se outro processo mantinha o bloqueio e nada foi enviado, a disposição é reposta
outra vez depois da calma seguinte (`BUSY`).

Duas regras mantêm isto seguro. Uma disposição recordada que desligasse todos os ecrãs ligados nunca é aplicada (essa
parte é ignorada), e, depois de cada aplicação, se nenhum ecrã estiver ligado *e aceso* (ligado com a energia ligada), os ecrãs que o
próprio OSYR escureceu recebem a energia de volta e, se isso não chegar, liga-se o interno (`eDP`, `LVDS` ou `DSI`)
ou, se não houver, o primeiro que esteja desligado (`NONE_ON_FIXED`; `NONE_LIT` quando há ecrãs ligados, nenhum está
aceso e o OSYR nada pode fazer). E o ficheiro não é de confiança: o estado está em `~/.config/osyr/screen-layouts.json`
(0600, escrito por inteiro e movido para o lugar; no máximo `MAX_SETS` = 16 conjuntos, deixa-se cair o usado há mais
tempo), cada campo é verificado ao ler, os comandos do sway são construídos como listas de argumentos e nunca através
de uma shell, e um ficheiro que não é nosso ou que não se consegue ler é posto de lado como `screen-layouts.json.bad`. Quando aparece um ecrã que o sway mostra ligado mas inativo (visto num
portátil de 2014 cujo controlador gráfico recusou acender um monitor ligado com a sessão aberta), o vigilante tenta
uma vez, para essa aparição, a sequência de energia de `screencmd.bring_on` (abaixo, agora `outputset.change`), a não ser que a disposição
recordada diga que o ecrã está desligado (`Watcher.hotplug`). `osyr screen layout [show]` diz o que está recordado para os ecrãs ligados agora e `osyr screen layout forget` esquece-o;
a linha do registo tem contagens e a marca e o modelo dos ecrãs, nunca um número de série nem o nome de um espaço de
trabalho. As verificações estão em `tests/screenlayout_cases.py` (um sway de faz-de-conta) e na secção `[screen-layout]`
de `tests/vm-checks.sh` (o sway verdadeiro da imagem, com o seu único ecrã virtual).

**Ecrãs pelo nome.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py}} é `osyr screen list|on|off|move`:
a pessoa (ou o assistente, por voz) nomeia um ecrã em palavras simples, "laptop" (o interno), "monitor", "monitor 2", ou
o próprio nome do sway (`HDMI-A-1`). `list` dá o nome curto de cada ecrã, se está ligado ou desligado, o tamanho e os
ambientes de trabalho; `off` nunca desliga o último ecrã ligado; `move DESKTOP WHICH` move um ambiente de trabalho (ou
`all`) para esse ecrã. Estas ações são reversíveis, por isso o assistente executa-as sem perguntar. Mudam o sway só em
tempo de execução (nada é escrito no ficheiro de `osyr ui display`), e o vigilante guarda-as como escolha da pessoa. O
`on` verifica que o ecrã acendeu mesmo;
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screencmd.py#bring_on}} pede-o agora a `outputset.change` (a
sequência acima: a energia dos outros ecrãs desliga-se, um segundo, enable, dois segundos, a energia deles volta a
ligar-se, sempre num `finally`). Se isso também falha, a resposta é `SCREEN_NOT_ON`, nunca "feito"; o `off` é
verificado da mesma maneira (`SCREEN_NOT_OFF`); e quando outra alteração mantém o bloqueio ambos dizem `SCREENS_BUSY`. O
`off` também recusa quando o ecrã é o último *aceso*, e não só o último ligado (`SCREEN_LAST_ON`). O registo só tem
nomes de conectores e contagens (`screen output`: `ON_RETRY`, `ON_RECOVERED`, `ON_FAILED`, e com um prefixo para quem
chama: `LAYOUT_`, `DISPLAY_`, `ZOOM_`, `HOTPLUG_`, `FALLBACK_`; `POWER_STILL_OFF`, `DARK_RECOVERED`, `SCREENS_BUSY`).

## Inatividade, bloqueio e suspensão {#idle}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py}} contém as definições, e
{{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} faz o trabalho:

| Comando | Definição (em `~/.config/osyr/idle.conf`) | Predefinição |
| --- | --- | --- |
| `osyr ui lock [minutes\|off]` | `LOCK_MINUTES` (1-240) | 20 |
| `osyr ui screen-off [minutes\|off]` | `SCREEN_OFF_MINUTES` (1-240) | 5 minutos depois do bloqueio |
| `osyr ui suspend [minutes\|off] [--battery\|--plugged]` | `SUSPEND_BATTERY_MINUTES`, `SUSPEND_PLUGGED_MINUTES` (5-480) | 30 cada |
| `osyr ui suspend now` | nenhuma: suspende de imediato | n/d |
| `osyr ui lid [suspend\|lock\|nothing] [--plugged]` | do logind, em `/etc/systemd/logind.conf.d/50-osyr-lid.conf`, escrito por um auxiliar de root; com bateria a tampa suspende sempre, só `--plugged` pode bloquear ou não fazer nada | suspender |

O auxiliar de root por trás da definição da tampa é chamado por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#run_helper}}: `sudo -n` sem palavra-passe, uma linha JSON de volta, e uma resposta de falha (`ADMIN_FAILED`) se não puder correr ou não responder dentro de `timeout` segundos (60 por omissão; outros comandos que usam o mesmo auxiliar, como `osyr bt reset`, passam um mais longo: 150 contra os 120 do próprio auxiliar).

O ficheiro contém apenas números simples. O `osyr-idle` lê-o com `sed` (nunca o executa), constrói com ele uma linha de
comandos do **swayidle** e faz `exec`; quando um tempo muda, `idle.relaunch` arranca o swayidle outra vez. Desligar o
bloqueio precisa da palavra-passe do administrador. O swayidle é construído por {{file:package/swayidle/swayidle.mk}}.
Antes de suspender automaticamente, `osyr-idle suspend` pergunta a `osyr ui idle-busy`, que recusa enquanto uma
chamada, uma gravação de ecrã ou de reunião, uma gravação de voz, uma atualização a ser escrita ou um inibidor de
suspensão de um programa estiver ativo (`idle.busy`). Uma máquina virtual nunca suspende sozinha. Como o bloqueio
acontece depois está contado em [[login-and-session#lock]].

O `osyr ui suspend now` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/idle.py#suspend_now}}) suspende o computador de imediato. Executa `sudo -n /usr/bin/systemctl suspend`, o único comando que `/etc/sudoers.d/zz-osyr-power` deixa cada pessoa (os membros de `osyr-people`) executar sem palavra-passe; a imagem não tem polkit, por isso `systemctl suspend` sozinho responde "Access denied". O ecrã é bloqueado pelo `osyr-sleep-lock.service`, que corre antes de cada suspensão ([[login-and-session#lock]]). O comando regressa quando o computador acorda. Com `--battery` ou `--plugged` responde `USAGE`; se a suspensão falhar, responde `SUSPEND_FAILED`.

## Gravação do ecrã {#recording}

`osyr screen record start|stop|status` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/screen.py}}) grava com o
**wf-recorder** ({{file:package/wf-recorder/wf-recorder.mk}}); `--area` usa o **slurp**
({{file:package/slurp/slurp.mk}}) para escolher uma região. As regras, do próprio módulo: uma faixa vermelha tem de estar
no ecrã durante todo o tempo (uma segunda barra do sway, `osyr-rec`, definida em
{{file:board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf}} e mantida certa por
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-recbar}}); se não puder ser mostrada, nada é gravado; e se deixar de
ser mostrada, a gravação pára passados alguns segundos. O limite é 30 minutos por predefinição e 240 no máximo, e pára
quando há menos de 1 GiB livre. O vídeo é um `.webm` em `~/Videos` (VP8 e Opus: sem H.264, por razões de licença); a
taxa de imagens depende do processador. Com mais de um ecrã ligado, é gravado o que tem o foco (o primeiro se nenhum o
tiver). O gravador é um programa próprio,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-screenrec}}, que sobrevive ao comando. O `osyr-recbar`, acordado depois de o swaybar o ter parado enquanto a faixa estava escondida, deixa passar uma volta antes
de julgar, para não esconder a faixa de uma gravação que está a começar. A mesma faixa também aparece
durante reuniões gravadas e chamadas privadas com câmara ou partilha de ecrã.

## Acessibilidade {#a11y}

`osyr a11y` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py}}) tem `read`, `stop`, `zoom`, `contrast`,
`font`, `apply` e `status`. As definições estão em `~/.config/osyr/a11y.json` (`zoom`, `contrast`, `font`).

- **Zoom** (1,0 a 3,0) multiplica a escala própria de cada ecrã; a escala de base é recordada por sessão. As escalas
  passam por `outputset.change` como toda a definição de ecrã ([[desktop#verified]]); se um ecrã não aceitou a sua
  escala, o comando responde `SCREEN_NOT_CHANGED` («o zoom está guardado, mas os ecrãs não mudaram; chega com o próximo
  início de sessão»), e `SCREENS_BUSY` quando estava a decorrer outra alteração dos ecrãs.
- **Contraste** escreve `~/.config/sway/config.d/40-osyr-a11y.conf` (texto e números fixos), recarrega o sway, avisa os
  terminais abertos para mudarem de paleta e define o modo `a11y-contrast` do mako.
- **Tipo de letra** (8 a 32, de 2 em 2) muda os terminais e a barra.
- **Read** fala a janela em foco ou, com `--selection`, o texto selecionado. A origem depende da janela (`kind`): um
  terminal entrega o seu texto visível pela tecla `pipe-visible` do foot, que o `a11y` prime com o `wtype`; um
  ficheiro nonce garante que uma resposta tardia de uma leitura anterior não é tomada
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-a11y-take}}); qualquer outra janela, incluindo a do OSYR Browser,
  é escrita em segundo plano pelo modelo de visão local. No máximo 8000 caracteres são ditos. Antes de tirar uma imagem assim aplica-se a regra de qualquer imagem do ecrã:
  enquanto puder lá estar uma palavra-passe (a janela do cofre, uma palavra-passe mostrada, uma página do navegador que o
  cofre preencheu) ou uma chamada mostrar vídeo, o `read` recusa (`A11Y_HIDDEN`), porque uma página pode desenhar a
  palavra-passe que lhe foi dada.

:::why
O que é lido em voz alta vai do ecrã para a voz e nunca para o modelo: o comando só responde com contagens, e o seu
rasto contém as mesmas contagens. No ecrã bloqueado, `read` diz apenas que está bloqueado (`lockscreen.is_locked`,
`lockscreen.spoken`), nunca o que está por trás.
:::

## Os pacotes auxiliares do Wayland {#packages}

Pequenos programas construídos a partir de `package/` pelo Buildroot (como um pacote é construído:
[[build-and-image]]): {{file:package/mako/mako.mk}} (notificações), {{file:package/swayidle/swayidle.mk}}
(inatividade), {{file:package/grim/grim.mk}} (capturas de ecrã), {{file:package/slurp/slurp.mk}} (escolher uma
região), {{file:package/wtype/wtype.mk}} (escrever e premir teclas através de um teclado virtual; o leitor e
`osyr app type` usam-no), {{file:package/wl-clipboard/wl-clipboard.mk}} (`wl-copy`, `wl-paste`),
{{file:package/wl-mirror/wl-mirror.mk}} (espelhar um ecrã), {{file:package/wf-recorder/wf-recorder.mk}} (gravar), e
os três pacotes de tipos de letra acima.

## Pré-visualizar o aspeto {#preview}

{{file:scripts/look-preview.sh}} (com {{dir:scripts/look-preview/}}) constrói imagens PNG de cada aspeto a partir dos
ficheiros de configuração reais, num contentor Docker com o sway a correr sem ecrã. Precisa de Docker e não faz parte
da imagem nem dos testes; as imagens são para a documentação.

## O que isto não faz {#limits}

- O aspeto só muda valores fixos e listados; não há cor nem tipo de letra personalizados.
- O zoom e o contraste aplicam-se à sessão em curso; fora de uma, têm efeito no início de sessão seguinte.
- A área de transferência guarda só texto, e pode largar uma palavra isolada inocente que pareça uma chave.
- As janelas que voltam a abrir são só terminais e as vistas do assistente, sem o que lá estava.
- A leitura em voz alta funciona para terminais e, devagar, para outras janelas (também a do navegador) através do
  modelo de visão; não lê o que está por trás de um bloqueio.
