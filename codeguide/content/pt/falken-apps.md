---
id: falken-apps
title: As aplicações Falken
short: Aplicações Falken
summary: Notas, Agenda, Correio, o navegador e o resto: como uma aplicação declara capacidades, como estas se tornam comandos e ferramentas, a quem se pergunta, as vistas e a anulação.
commit: 17149501
---

## Porque existe esta peça {#why}

O OSYR traz quinze pequenas aplicações: Notas, Agenda, Contactos, Correio, o navegador, Documentos, Folhas de cálculo,
Apresentações, Diagramas, Fotografias, Música, Vídeos, Notícias, Meteorologia e Mapas. Chamam-se **aplicações Falken**.
O Falken é um projeto aberto separado (um "perfil de aplicação nativo de agentes"); o OSYR leva uma cópia dele. A cópia
está em {{dir:board/osyr/rootfs-overlay/usr/lib/falken/}}, e {{file:board/osyr/rootfs-overlay/usr/lib/falken/VERSION}}
regista de que commit do repositório do Falken veio.

O problema que o Falken resolve: uma aplicação escrita para uma pessoa tem botões e janelas de diálogo, e um assistente
não os consegue usar em segurança. Uma aplicação Falken **não tem ecrã nem faz perguntas**. Só diz o que sabe fazer (as
suas **capacidades**: "acrescentar uma nota", "mover um compromisso", "enviar um correio") e quão arriscada é cada uma.
O sistema operativo, a que o Falken chama o **anfitrião** (host), faz tudo à volta:

- decide se a pessoa tem de dizer primeiro que sim;
- verifica depois que a coisa aconteceu mesmo;
- escreve uma linha num registo;
- mostra os resultados numa janela;
- desfaz a última alteração quando lho pedem.

Assim, quinze aplicações comportam-se da mesma maneira, e nenhuma se pode esquecer de perguntar. O modelo recebe
comandos curtos e regulares, e a segurança vive em código que ele não pode saltar.

## As partes {#parts}

| Parte | Onde | Trabalho |
| --- | --- | --- |
| o auxiliar para escrever uma aplicação | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} | um servidor MCP em poucas linhas: declarar capacidades com `@app.capability(...)` |
| o anfitrião | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py}} | arranca as aplicações, pergunta, verifica, regista, desfaz, abre vistas |
| a janela de vista | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}} | desenha um resultado numa janela de terminal |
| a linha de comandos do OSYR para elas | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} | transforma capacidades em `osyr notes add ...` |
| as aplicações | {{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/}} | um manifesto `<nome>.json` e uma pasta cada |
| o desenho próprio do escritório | `falken/draw.py`, `pdf.py`, `ttf.py`, `picture.py` | gráficos, apresentações e PDF feitos só com a biblioteca padrão |

Tudo na biblioteca do Falken usa apenas a biblioteca padrão do Python, para que caiba na imagem.

## Uma aplicação é um servidor MCP {#mcp}

**MCP** (Model Context Protocol) é uma forma padrão de um programa oferecer "ferramentas" a um assistente. Uma aplicação
Falken é um servidor [[glossary#mcp|MCP]] sobre a sua entrada e saída padrão: uma mensagem JSON por linha.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/mcp.py}} é o mínimo, escrito à mão porque o
[[glossary#buildroot|Buildroot]] não tem biblioteca MCP. Contém o `Client` que o anfitrião usa para arrancar uma
aplicação como processo filho e falar com ela, com um limite de tempo (`timeout`, 30 s) para cada resposta.

Uma aplicação é instalada por um **manifesto**, por exemplo
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes.json}}: um `name`, uma `description` (é o que o assistente lê
para decidir *quando* usar a aplicação) e um `command`.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#load_manifests}} lê os ficheiros `.json` de três sítios,
por ordem: a pasta `apps` ao lado da biblioteca (no OSYR é `/usr/lib/falken/apps`), `/usr/lib/falken/apps`, e o
`~/.local/share/falken/apps` da pessoa; o primeiro com um dado nome ganha, por isso um ficheiro de uma pessoa nunca pode
substituir uma aplicação do sistema.

### Declarar uma capacidade {#capabilities}

Em {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} uma capacidade é uma função Python com um
decorador. O decorador recebe:

- `risk`: um de `read`, `create`, `modify`, `delete`, `send`, `spend`, `grant` (dar uma permissão, aprovar), `stop` (parar, reiniciar, repor) (`RISKS` em `falken/__init__.py`);
- `params` e `required`: os argumentos, como um esquema JSON;
- `postcondition`: como verificar depois que funcionou;
- `preview`: uma função que diz o que *faria*, sem o fazer;
- `undo`, `view`, `confirm`, `listed`, `network`, `secrets` e mais alguns.

Estes tornam-se as dicas padrão da ferramenta MCP (`readOnlyHint`, `destructiveHint`; a tabela `ANNOTATIONS`) e os
campos próprios do Falken em `_meta` (chaves como `falken/risk`, com nomes `META_RISK`... em `falken/__init__.py`). A
aplicação nunca pergunta nada à pessoa e nunca escreve o registo: o ficheiro di-lo no cabeçalho. Quando o anfitrião
passa `falken/dry_run`, a aplicação só responde com a sua pré-visualização.

Olhar para {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes/notes_app.py}} mostra o padrão: `list` e `find`
são `read`; acrescentar uma nota é `create`; alterar uma parte é `modify`; mover uma nota para o lixo é `delete`. Nada é
destruído: cada alteração guarda a versão anterior em `~/Notes/.versions`, e apagar move a nota para `~/Notes/.trash`.
As próprias notas são ficheiros Markdown simples em `~/Notes`, que qualquer outro programa pode ler; as outras
aplicações guardam os seus dados da mesma maneira, em formatos comuns (um calendário `.ics`, uma lista de endereços
`.vcf`, `.odt`, `.ods`, `.odp`, `.drawio`, Maildir).

## O que o anfitrião faz em cada chamada {#host}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#call}} e o `_call` interior fazem isto, por ordem:

1. **Arrancar** a aplicação e ler as suas capacidades.
2. **Olhar para o risco.** Só `read`, `create` e `modify` correm sem perguntar (`UNASKED_RISKS`). O utilizador é questionado primeiro com qualquer outro (`delete`, `send`, `spend`, `grant`, `stop`, uma capacidade que não declara risco nenhum, `unknown`, ou um risco que este anfitrião não conhece), e quando a capacidade leva `falken/confirm`. Nada corre
   ainda. O anfitrião pede à aplicação a sua **pré-visualização**, faz um **token** aleatório de uso único, guarda
   *apenas um hash dele* (`_key`) em `pending.json` na pasta de estado, e responde `CONFIRM_REQUIRED` com o token. O
   token é válido durante `TOKEN_TTL` (300 s).
3. A chamada é **repetida com `--confirm TOKEN`**. O token tem de ser o mesmo, não caducado e para os mesmos
   argumentos, ou a resposta é `CONFIRM_INVALID`. O assistente só pode passar o token depois do sim da pessoa (como o
   chat pergunta está em [[assistant]]).
4. **Executar** a chamada.
5. **Verificar**: se a capacidade tem uma `postcondition`, o anfitrião chama uma capacidade de *leitura* e compara
   (`verify`, `matches`); só uma capacidade `read` pode fazer a verificação. Se a verificação falha, a resposta passa
   a `NOT_VERIFIED`. Se a verificação nem sequer pôde correr, a ação é comunicada como feita mas "não confirmada", e a
   sugestão diz para *não a repetir* (um correio que provavelmente foi enviado nunca deve ser enviado duas vezes).
6. **Registar**, no registo de auditoria da pessoa `~/.local/share/falken/audit.jsonl` (`audit`). Os argumentos secretos
   são substituídos por `[secret]`, e o texto livre da capacidade (o parâmetro marcado `contentMediaType`) guarda
   apenas os seus primeiros 60 caracteres e o seu comprimento (`redact`, `LOG_TEXT`). Um pedido que espera um sim, e um
   token que é recusado, também são registados.
7. **Mostrar** uma vista se a resposta tiver uma (secção seguinte).

Há dois casos especiais que vale a pena conhecer. Uma capacidade marcada `risk_by_preview` (o "premir um botão" do
navegador) tem o risco que a sua pré-visualização indica (o que o navegador indica está em [[falken-apps#browser-asks]]); a pré-visualização é pedida primeiro em cada chamada que não leve token, e pode subir o
risco mas nunca baixá-lo. E cada chamada que chega ao navegador através do `call` do anfitrião (também a que outra
aplicação faz dentro da sua própria chamada, como as Notícias fazem para abrir uma história) acrescenta um byte a um
ficheiro da sessão (`note_browser_reached`). O chat compara o seu tamanho antes e depois de uma chamada, para saber
quando um resultado pode levar o texto de uma página web.

Há mais uma entrada, para programas do OSYR e nunca para o assistente: `request_meta` de `_call` (o argumento `meta` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}). Outro comando do OSYR no mesmo processo pode acrescentar chaves ao `_meta` da chamada real; viajam pela entrada padrão da aplicação, não se escrevem no registo de auditoria, e a aplicação lê-as como `app.meta`. O modo toque usa-o para que o Mail acrescente cabeçalhos `X-OSYR-Ring` a um convite de chamada ([[calls#ring-mode]]): a aplicação Mail só os aceita vindos de `_meta`, só na forma estrita e só para um correio com um destinatário.

:::why
O token é guardado com hash porque `pending.json` está na pasta da pessoa, que um programa do assistente pode conseguir
ler. O que está em disco não serve para repetir uma chamada; o token verdadeiro só viaja até quem pergunta à pessoa.
:::

## Vistas: o que a pessoa olha {#views}

Uma capacidade de leitura pode responder com uma **vista**: um documento ou uma lista pensada para os olhos da pessoa. A
aplicação não desenha nada. O anfitrião escreve um pequeno ficheiro de pedido na pasta da sessão (`view-<app>.json`:
que capacidade e argumentos), abre uma janela com {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#open_view}},
e a janela ({{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}}) chama essa capacidade outra vez a cada
0,3 segundos (`POLL`), por isso mostra sempre o trabalho como está agora. A janela é o terminal do OSYR, `foot`, a
executar `falken.view`; desenha só com o negrito, o esbatido, o itálico e o inverso do próprio terminal, e mostra
imagens como sixel (um formato de imagem de terminal) quando pode. Uma vista que está aberta tem um bloqueio
(`view_alive`), para que nenhum número de processo antigo possa estar errado. O assistente recebe só o `data` curto da
resposta, não a vista.

Novo na v0.72.0: os `data` da chamada dizem também onde está a janela da vista. Depois de uma vista se abrir, o anfitrião chama {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#view_place}}, que pergunta a `desks.where_view` do OSYR ([[the-box#desktops]]) e acrescenta `desktop`, `screen` e `desktop_shown` ([[glossary#place]]); sem sway ou sem OSYR não acrescenta nada.

`osyr <app> hide` fecha a janela. Uma janela que falha deixa o seu traceback em `~/.local/state/falken/views.err`
(`error_file`); passados 64 KB (`ERR_MAX`) o ficheiro é posto de lado como `views.err.old` e começa-se um novo.

## Anular {#undo}

Cada resposta bem-sucedida pode levar um `undo`: a chamada que desfaz a ação. O anfitrião guarda-o na entrada do
registo. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#undo}} encontra a última ação que correu bem,
tem um `undo` e ainda não foi desfeita (`last_undoable`), e executa essa chamada **pela mesma porta que qualquer
chamada**: se o undo for ele próprio uma eliminação, a pessoa é questionada. Pedir outra vez desfaz a anterior. Quando a
chamada vem do chat, `OSYR_CHAT_SESSION` mantém as conversas separadas: "desfaz isso" num chat nunca desfaz a alteração
de outro chat. Num terminal não há sessão, e o undo desfaz a última alteração.

## Das capacidades aos comandos `osyr` {#commands}

O assistente e a pessoa usam as aplicações como comandos `osyr` normais: `osyr notes add ...`, `osyr agenda list`.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} faz isto. Os comandos **não** estão no analisador de
[[osyr-cli]]; o despachante em `cli.py` vê que a primeira palavra é uma aplicação instalada (`names()`) e chama
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}.

Nada em `falkencli.py` conhece nenhuma aplicação. A partir do esquema de cada capacidade constrói:

- a **linha de utilização** (`usage`): argumentos obrigatórios por ordem, os opcionais como `--nome valor`;
- o texto que o modelo lê (`command_lines`), com as próprias `instructions` da aplicação;
- dois comandos que cada aplicação recebe do anfitrião: `undo` e (se tiver vista) `hide`.

Um texto livre (o parâmetro cujo esquema tem `contentMediaType`) vai em último, entre aspas, ou à parte em `--text`
para textos longos com aspas ou linhas.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#parse}} lê o que um modelo pequeno escreve de forma
solta: uma frase entre aspas é um argumento, palavras sem aspas juntam-se num só, um número vai para onde se quer um
número, uma lista é aceite como JSON ou como uma palavra. Quando as palavras podem ser lidas de **duas** maneiras,
recusa e diz como escrevê-las (`readings`); nunca adivinha.

Três comandos são só para a pessoa: `osyr mail account` (pede uma palavra-passe sem eco, e recusa com `USER_ONLY`
quando não há terminal ou se usa `--json`) e o `history_clear` e o `history_pause` do navegador (`PERSON_ONLY`). O
assistente nunca deve pedir a palavra-passe do correio no chat.

`osyr mail account` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/mail/mail_account.py}}) faz as suas perguntas na língua da pessoa, nas sete (`T`); a letra do sim é a local (`s`, `o`, `j`, `y`) e `y` vale sempre. As mensagens de erro do próprio servidor de correio continuam em inglês. Em Documentos, `documents.new` a partir de uma nota começa o documento com a linha de título da nota, se ela tiver uma (`'# '`), e lista as partes numeradas na resposta (`part_numbers`, até 40 partes), para que uma alteração posterior nomeie a parte certa. Quando uma parte reescrita de um documento ou de uma nota guarda no máximo um quarto das palavras da antiga (`lost_words`), a resposta acrescenta uma só indicação para desfazer. O conselho de Folhas para somar só algumas linhas (não há `SUMIF`): uma coluna de `IF(...)` e um `SUM` dela.

Algumas respostas pequenas ficaram mais claras: a lista do correio diz «, none unread» quando nada está por ler; o desfazer de Folhas nomeia as células com erro da folha restaurada (no máximo 10, depois «and N more»); e a Agenda lê um mês isolado («dezembro», «dezembro de 2026») como o fim de uma repetição no último dia desse mês (`month_end`).

`find_event` da Agenda (`agenda_app.py`) só age sobre um compromisso quando **todas** as palavras do pedido estão no seu título; as palavras de dia e hora («o jantar com a Ana na sexta») não são palavras do título, e um dia dito assim é lido como o dia. Quando só algumas palavras coincidem não se altera nem apaga nada: a resposta é `NOT_FOUND` com os compromissos mais próximos em `next`. `find` do Correio pára depois dos `MAX_FIND_SCAN` (3000) correios mais recentes de uma pasta e di-lo, nomeando as pastas, sem sugerir «outra data»; a lista de correio diz quantos correios de toda a pasta estão por ler quando isso difere dos listados (assim «, none unread» já não pode esconder um correio antigo por ler).

Como estas capacidades se tornam as ferramentas do assistente num turno de chat está em [[assistant]]; o que faz o
sim/não da janela também está lá. Este capítulo pára na resposta do anfitrião.

## O navegador {#browser}

O navegador ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) é a aplicação mais delicada. O motor é o
`cog` (WPE WebKit), arrancado sem automação para que os sítios não saibam que é controlado. Cada separador é uma janela
no espaço de trabalho 2. O assistente lê e age através de uma **extensão web** que corre dentro de cada página, o
pacote {{dir:package/falken-browser-ext/}} (código C; o `policy.c` é testado à parte por `test_policy.c`). As regras no
código:

- O processo da página liga-se a um socket da pasta da sessão, e a ligação
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}}) conhece cada página pela palavra do
  próprio kernel para o seu processo (`SO_PEERCRED`), ligada ao seu separador, para que uma página só possa falar por
  si própria.
- A extensão **recusa** campos de palavra-passe, de código de uso único e de cartão (`falken_sensitive`, `falken_card`
  em `policy.h`): nunca devolve os seus valores, e preenchê-los é recusado. A pessoa escreve-os na janela, ou o cofre de
  palavras-passe preenche-os ([[everyday-tools]]) depois da chave da pessoa, na origem exata, só na moldura principal.
- Quando o cofre não encontra palavra-passe para o site exato da página, `browser.autofill` (`autofill` em `browser_app.py`) responde `NO_ENTRY_FOR_SITE`. Se o cofre diz que há entradas guardadas para outros endereços (`near_count`), a pista para o assistente acrescenta só **quantas** e que a pessoa as pode ver com `osyr passwords list` num terminal; os nomes dos sites não são dados ao assistente.
- Abrir um endereço usa a pré-visualização da capacidade (`falken/address`), para que o sistema possa perguntar por um
  endereço que a pessoa não escreveu antes de qualquer coisa sair.
- Escrever num campo conta como `send` (o script da página lê-o logo), a não ser que sejam palavras que a pessoa
  escreveu nesta conversa.
- Uma transferência vai para `~/Downloads` com as regras em `browser_download.py`: só http(s), um limite de tamanho, um
  nome novo, nunca um ficheiro executável.
- O cog tem patches (`package/falken-browser-ext/cog/`, aplicados por ordem a partir de `external.mk`): o `0001` deixa o processo
  da página, em sandbox, ler a pasta da ligação; o `0002` e o `0003` dão à janela o seu título e endereço e fazem dos popups
  de uma página vistas próprias; o `0005` escreve o pequeno ficheiro que a barra de separadores lê e acrescenta as teclas dos separadores ([[falken-apps#tabbar]]); o `0006` acrescenta Ctrl+T, o menu de endereços para um separador novo; o `0007` marca um separador que guarda um sim a um certificado, para não ser posto a dormir; o `0008` ao `0010` são o básico ([[falken-apps#basics]]); o `0004` acrescenta `--client-certificate-helper`. Quando um site pede um certificado de
  cliente TLS, o WebKit emite `authenticate` no processo do próprio cog (o processo da página não intervém); o patch,
  através de um gancho de emissão que cobre todas as vistas e popups, pergunta ao auxiliar que o navegador lhe dá (o do
  cofre de palavras-passe, [[everyday-tools]]), um pedido de cada vez, e entrega ao WebKit o certificado que este
  responde, ou nenhum (o handshake continua sem ele). Um sim guarda-se para esse anfitrião e porta enquanto o cofre
  continuar desbloqueado; um não ou qualquer outra coisa, dez minutos; no máximo cinco janelas por separador, seja qual
  for o anfitrião ou a porta. O cog sem patch cancela esse carregamento.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) é a tecla Super+O: um pequeno menu onde a
pessoa escreve um endereço ou palavras, e depois executa `osyr browser open`, o mesmo ponto de entrada do assistente (que navegador abre: [[falken-apps#routing]]). Quando foi iniciado a partir de uma janela do navegador Falken, define `OSYR_BROWSER_KEEP=cog`, e a barra de separadores faz o mesmo ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-tabbar}}): o que se escreve ali fica ali. Com a sua única opção, `--new-tab` (Super+T, Ctrl+T numa janela do navegador, o "+" da barra de separadores), o menu abre vazio, sem nada de nenhuma janela, e o que se escreve abre num separador novo (`osyr browser open --new-tab`).

### Uma chamada, um limite de tempo {#call-time}

O anfitrião dá a uma aplicação 30 segundos para responder a um pedido, e uma só chamada ao navegador pode ter de esperar várias vezes: pela ligação, por uma janela, por uma página, pelo seu leitor. Por isso as esperas que só observam são cortadas 25 segundos depois do início da chamada (`CALL_WAIT`). Antes de algo que muda uma página ou o navegador, `room` em {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} verifica se a sua espera completa ainda termina antes dos 28 segundos (`HARD_WAIT`). Se não, nada é feito, e a resposta é a que essa ação já dá quando falha sem efeito, como `PAGE_NOT_ANSWERING` ou `BROWSER_NOT_OPEN`.

`PAGE_NOT_READY` significa outra coisa: a ação foi feita e a sua página ainda está a chegar, por isso o passo seguinte é `browser.read`. `open`, `follow`, retroceder, avançar e recarregar também respondem assim quando o leitor de páginas do navegador Falken não respondeu a tempo, a não ser que o motor tenha terminado (`BROWSER_NOT_OPEN`). E quando a falta de tempo encurtou a espera por uma página, uma página que não mudou nunca é dada como a nova.

### Para que navegador vai uma abertura {#routing}

*Novo na v0.76.0.* Depois de instalado, o Firefox é «o navegador» ([[the-box#other-browser-main]]), e
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} encaminha cada abertura. Sem o Firefox,
com `OSYR_BROWSER_KEEP=cog`, ou quando o Firefox não pode ser usado, o navegador Falken faz como antes.

| Quem abre, e o quê | Para onde vai |
| --- | --- |
| qualquer um, sem endereço ou só o nome do outro navegador | mostra-se o Firefox, iniciado se for preciso ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| a pessoa (Super+O, uma ligação de um terminal, `osyr browser open`, o botão de uma vista), um endereço | o `--open` do lançador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}), nos dois estados da definição abaixo |
| o assistente, um endereço, definição ligada | o Firefox, através das ferramentas; se estiver fechado é primeiro iniciado sem endereço ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), e nunca se escreve por cima de um separador restaurado |
| o assistente, um endereço, definição desligada | o navegador Falken: o Firefox não aceita endereço nenhum do assistente |

Um comando conta como do assistente quando as variáveis de ambiente do chat estão definidas, a não ser que venha do botão de
uma vista. Se a abertura da pessoa chega a um Firefox em execução ao qual não se consegue dar o endereço, o resultado di-lo
(`delivered: false`).

**Ficar onde a pessoa está.** Quando a pessoa falou ou escreveu a partir de outra janela ([[voice-anywhere#away]]), o chat
define `FALKEN_STAY=1` no ambiente da aplicação. `quiet()` em
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} faz então com que `open`, `tabs` e
`follow --new-tab` ponham um separador novo ou mudado no espaço de trabalho 2 sem levar a pessoa (`switch=False`), e o
resultado di-lo (`STAY_HINT`). Uma chamada com `screen` verdadeiro (a pessoa pediu para o ver) leva-a como antes. Para o
Firefox o OSYR não pode saber se o Firefox moveu o ecrã por si, e a pista diz para não afirmar que a pessoa ficou. Uma
mudança de separador no Firefox que o Firefox não fez falha com `FIREFOX_NO_SWITCH` em vez de dizer feito.

**Onde está a janela do navegador** (v0.72.0). `browser open` e `browser tabs` acrescentam aos dados do seu resultado o lugar da janela à vista: `desktop`, `screen` e `desktop_shown`, lidos do sway por {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (através de `desks.where_pid`, [[the-box#desktops]]; de várias janelas de um processo, a olhada em último lugar). Um separador novo do cog é posto na área de trabalho 2 por uma regra do sway, pelo que depois de um open ou de uma troca a janela é lida outra vez até `PLACE_SETTLE` (1 s) até estar lá, e o lugar dito é aquele em que fica. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#with_place}} fá-lo para os resultados de `tabs`. Sem sway, sem janela ainda, ou com um separador atrás do que está à vista, os campos são omitidos. A razão é uma conversa real de 22 dez 2026 que perguntou seis vezes «onde está o navegador?» sem receber uma palavra sobre áreas de trabalho.

**Onde a pessoa está.** A janela não tem barra própria: a plataforma Wayland do cog mantém para sempre o título "Cog", por
isso um segundo patch do cog ({{file:package/falken-browser-ext/cog/0002-window-title-and-address.patch}}, aplicado a partir de
`external.mk` como o primeiro) define o título de cada janela `falken-browser.*` a partir da própria vista:
`<site> | <título da página>`. O site é o anfitrião do endereço do próprio motor, sempre primeiro (um muito longo é cortado
pela esquerda, para que o fim se mantenha), com "(not secure)" depois dele para http simples; o título da página é normalizado e reduzido a
letras, algarismos e pontuação simples, e depois cortado aos 60 carateres, para que uma página não possa imitar o site nem
o separador. Uma vista sem endereço web diz "(no site)". A barra de separadores própria do navegador ([[falken-apps#tabbar]]) mostra este título em cada separador, e
o sway desenha a barra de título; só uma página em ecrã inteiro do DOM as esconde. Recuar, avançar e recarregar são teclas do próprio cog (Alt+Esquerda, Alt+Direita, F5). O patch acrescenta Ctrl+L, que inicia
o `osyr-web-prompt` com o id da janela e o endereço do motor no seu ambiente: a etiqueta do menu é o site
("(not secure)" depois de http), o endereço inteiro é o primeiro item do menu na sua entrada padrão (nunca numa linha de
comandos), e o que se escreve abre-se no separador dessa janela. O código do título é compilado à parte por
`tests/browser_cases.py` (`tests/data/cog_title_test.c`).

**Janelas que uma página abre.** O cog carregava cada nova janela pedida por uma página na vista da própria página, o que estraga os
popups de início de sessão: a última página da Google envia a resposta para `window.opener`, e não havia nenhum. Um terceiro patch
({{file:package/falken-browser-ext/cog/0003-page-opened-windows-as-related-views.patch}}) responde ao sinal `create`
do WebKit na plataforma Wayland do cog: uma janela aberta pelo script de uma página passa a ser uma vista própria, criada com
`related-view` (a sessão, as definições, os filtros de conteúdo e as políticas de quem a abriu), mostrada por cima na mesma janela,
porque um popup tem de viver no processo de quem o abriu e cada separador é um cog com uma janela. Cada vista tem o seu próprio
exportável; as imagens de uma vista que não está à mostra são devolvidas de imediato, e um exportável só é libertado quando o WebKit e o
compositor terminaram ambos com ele. `window.close()`, Ctrl+W ou fechar a janela volta a mostrar quem a abriu. Nenhuma janela
abre sem um clique ou tecla da pessoa, no máximo 3 por separador, um popup nega todas as permissões, e uma
ligação `target=_blank` continua a carregar no mesmo sítio (um formulário `target=_blank` abre um popup, por isso o seu POST chega). Uma vista nova fica escondida até
estar pronta para mostrar; uma que não esteja pronta em 5 segundos é fechada. As vistas são avisadas quando são escondidas, por isso `document.visibilityState` é verdadeiro e
o `hello` do leitor diz `shown`: `browser_app.pages()` põe primeiro a página que o motor mostra, e o assistente
atua sobre o popup enquanto este está aberto. O título, as teclas, recuar, avançar e recarregar seguem a vista que está à mostra; um endereço
aberto pelo controlo remoto do cog fecha primeiro os popups. Uma vista que passa a ser mostrada recebe um buffer simples até
pintar; um separador cuja própria página se fecha fecha os seus popups e termina. O `tests/browser_cases.py` lê o patch; a verificação de vm `browser-popup` corre um popup
que fala com quem o abriu.

### Selecionar, a área de transferência, enviar ficheiros {#basics}

Três patches fazem o cog fazer o que qualquer navegador faz.
O `0008` ({{file:package/falken-browser-ext/cog/0008-pointer-buttons-and-modifiers.patch}}) põe os botões premidos e os modificadores do teclado em cada evento do ponteiro (o original comparava
o botão com números errados, por isso arrastar nunca selecionava texto) e toma a posição do ponteiro do seu evento de
entrada. O `0009` ({{file:package/falken-browser-ext/cog/0009-desktop-clipboard.patch}}) liga a página à área de transferência do ambiente de trabalho (o `wl_data_device` do
Wayland): a área de transferência própria do WebKit é uma tabela dentro do processo do cog, mantida vazia. Com o
Ctrl+V da pessoa, o cog lê a área de transferência do ambiente de trabalho e envia-a à extensão web como mensagem de
utilizador; a extensão (`on_user_message` em `extension.c`) dá ao elemento com o foco um evento `paste` com o texto, ou
uma imagem PNG como ficheiro. Uma página só pode **escrever** na área de transferência como resultado de um clique, Enter, Espaço ou tecla de copiar
da própria pessoa no separador à vista, e só sai a primeira escrita que chega ao cog dentro de 10 segundos desse gesto
(antes de 21 de dezembro de 2026 o cog esperava um segundo, e o botão "copiar" de uma página ocupada dizia "copiado"
sem sair nada). A cópia é só texto, no máximo 100 000 caracteres, e mostra um aviso de ambiente de trabalho "Copied from
<site>" sem nada do conteúdo. O `browser press` do assistente nunca conta como gesto da pessoa. Um script da página, sozinho, nunca a lê. O
WPE WebKit só executa Ctrl+C e Ctrl+A nos campos, por isso depois dessas teclas a extensão diz se o cog deve executar
o Copiar ou Selecionar tudo do próprio motor. O `0010` ({{file:package/falken-browser-ext/cog/0010-file-chooser.patch}}) responde ao botão de ficheiro de uma página com
`osyr-file-pick` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-file-pick}}), um menu com o aspeto da pessoa. Lista a pasta pessoal e os discos USB, nunca nomes ocultos
nem os lugares que `zones.hidden()` nomeia, e mostra o caminho completo de cada ficheiro antes de ir. Imprime os
caminhos escolhidos, e o cog dá à página apenas ficheiros normais. O registo do motor diz o que aconteceu com palavras
fixas, nunca conteúdo nem nomes. O mundo isolado da extensão está em cada frame, por isso o que se cola vai para o
frame que tem o foco, seja de que site for; uma tecla mantida cola uma vez. Uma caixa marcada, uma escolha feita ou
um ficheiro entregue marcam o separador como "typed", e assim não é posto a dormir ([[falken-apps#tabbar]]).

### O que o navegador pergunta {#browser-asks}

O navegador decide o risco de um premir ou de uma ligação pelo que o elemento da página diz de si próprio ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}).

- **Só as palavras do próprio elemento**: o seu texto, `aria-label`, `aria-labelledby`, `title` e o `alt` de uma imagem dentro dele (`own` em `reader.js`), nunca o título da página. `words_risk` compara-as com listas de palavras nas sete línguas do OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), sem ligar a maiúsculas, acentos, caracteres invisíveis nem letras de aspeto parecido. `judged_words` acrescenta à pergunta as palavras que decidiram quando não são as que estão à vista.
- **Botões e ligações são diferentes.** Num botão uma palavra conta esteja onde estiver. Uma ligação é quase sempre navegação, por isso ali só conta como a ação do rótulo (no início, ou no início de uma parte; em alemão também no fim). Alguns rótulos inteiros são inofensivos, como «continue reading» (continuar a ler) ou o «accept all» de um aviso de cookies (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Formulários.** Um campo de cartão ou um endereço de pagamento é `spend`. Qualquer outro formulário que envia é `send`, exceto um `get` para o mesmo sítio sem campos sensíveis, julgado pelas palavras do seu botão. Um botão sem nenhuma dessas palavras é `modify`.
- **As ligações também pelo endereço.** `path_risk` procura palavras como delete, logout, confirm ou subscribe no caminho, numa rota depois de `#` e em valores como `action=` (`PATH_WORDS`). Então `follow` pergunta, mostrando o endereço.
- **No Firefox pergunta-se mais**, porque ali as contas da pessoa têm sessão iniciada ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#on_firefox}}): cada premir, cada caixa ou escolha de um formulário, e cada troca ou fecho de separador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}).
- **Os números dos separadores** são os da última lista mostrada ao assistente: se os separadores mudaram, `switch` e `close` respondem `TABS_CHANGED` e nada se faz.

As listas de palavras são palavras, não compreensão: um botão com outro nome é um botão simples. O que o chat pergunta sobre endereços web depois de ler uma página no Firefox está em [[assistant#after-firefox]].

## O outro navegador, Firefox {#firefox}

O assistente também pode trabalhar no outro navegador (o Firefox da Mozilla, [[the-box#other-browser]]), mas só quando a pessoa o liga. A definição é `browser.engine.firefox`, desligada por omissão, guardada em `~/.local/share/falken/browser/engine.conf` (uma pasta que nem a caixa nem as ferramentas de ficheiros veem). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#firefox_on}} só a dá por ligada quando esse ficheiro é um ficheiro normal da própria pessoa que mais ninguém pode escrever, com no máximo 4.096 bytes, e a última linha sobre a definição diz `on`. A pessoa muda-a com `osyr browser engine firefox on` ou `off`; `osyr browser engine` sozinho mostra o estado. Este comando é só dela: `falkencli.py` responde `USER_ONLY` quando chega com `--json` ou sem terminal, e o `osyr-chat` recusa qualquer palavra a mais depois de `browser engine` ([[assistant]]), porque uma página podia convencer o assistente a alargar o seu próprio alcance. Com a definição desligada as ferramentas do assistente não tocam no Firefox e funcionam como antes; a única coisa que resta é que um endereço aberto pela pessoa chega a um Firefox em execução ([[falken-apps#person-open]]).

- **A extensão** está em {{dir:package/falken-browser-ext/firefox/src/}}: id `falken-browser@osyr.org`, sem janelas privadas, um script de fundo que mantém aberta uma porta nativa e uma porta por página. Em cada página com endereço http(s) (só o quadro principal) correm `policy.js` (uma adaptação de `policy.c`, por isso são recusados os mesmos campos de palavra-passe, código e cartão), `reader.js` (o mesmo ficheiro que a extensão do cog usa) e `content.js`. `rules.js` guarda as verificações como funções simples para que os testes as possam executar. `firefox/pack.py` empacota-os num só ficheiro, `/usr/share/osyr/firefox/falken-browser.xpi`, que a política do outro navegador instala ([[the-box#other-browser]]). Uma página que o Firefox guarda para «voltar» larga a sua porta (`pagehide`) e volta a ligar-se quando é mostrada (`pageshow`), de modo que um separador nunca tem um segundo documento mudo. O `create` do fundo põe o separador novo à frente e responde se o Firefox diz que está à frente; se não está, `browser open` diz-o (`FX_BEHIND`). A abertura lê o separador novo pelo seu id; a leitura seguinte diz que mostra o separador à vista (`FX_READ_NOT_NEW`), e os itens numerados continuam ligados ao documento lido por último (`NO_SUCH_ITEM`, «lê outra vez»). Como essa janela de boas-vindas está desligada, um separador novo costuma passar para a frente; as pistas «fica atrás» são o recurso para qualquer outra janela própria do navegador.
- **O anfitrião nativo**, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}}, é iniciado pelo próprio Firefox através do manifesto {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, que só permite essa extensão. Não escuta em lado nenhum: liga-se para fora à ligação e retransmite uma mensagem JSON em cada sentido. Tudo o que a extensão envia é tratado como não fiável: só passa uma forma conhecida, uma resposta a um pedido ainda à espera ou uma lista de documentos, e os endereços têm de ser http(s).
- **A ligação** recebe um terceiro socket, `engine.sock`, na mesma pasta privada dos outros. `host_peer` só aceita um processo se tiver o id de utilizador da pessoa, for o Python do sistema a executar exatamente o ficheiro do anfitrião com o manifesto e o id da extensão como argumentos, e o seu pai for o Firefox da pessoa: um programa em `/home/.osyr/firefox` que só a conta do instalador possui, iniciado com exatamente os argumentos que o lançador dá. O ficheiro `firefox` da Mozilla é um pequeno stub que se torna `firefox-bin` no mesmo processo, por isso `firefox_launched_as` aceita o programa tal como está, ou o stub ao lado do seu `firefox-bin`. Uma página do Firefox conhece-se como `fx.<separador>.<documento>`, o seu separador como `f<número>`, e a ligação mascara o que o cofre preencheu como no cog. Com a definição desligada o mesmo anfitrião é aceite só para abrir endereços ([[falken-apps#person-open]]).
- **Que navegador.** A ligação segue os eventos de janela do sway (`Link.focus_event`) para saber que janela de navegador a pessoa olhou por último. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#in_use}} escolhe o navegador uma vez por chamada a uma ferramenta: o Firefox quando foi o último olhado, o cog quando foi o cog e tem um separador, senão o que tiver um separador: primeiro o cog, ou primeiro o Firefox quando já é «o navegador» (v0.76.0). Uma chamada marcada com `OSYR_BROWSER_KEEP=cog` recebe sempre o cog. A regra que manda está em {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: só duas coisas significam cog, a definição desligada, ou nenhum anfitrião ligado enquanto o Firefox não era o último olhado. Tudo o resto (uma resposta lenta, ocupada ou ilegível, ou o Firefox olhado por último sem anfitrião) falha com um código como `PAGE_NOT_ANSWERING`, e a ferramenta **nunca passa para o cog**. O Firefox à frente sem página de uma janela normal dá `OTHER_BROWSER_NO_PAGE`. A primeira chamada a uma ferramenta inicia a ligação e espera por ela até 30 segundos (`LINK_WAIT`), reduzidos ao que restar a essa chamada ([[falken-apps#call-time]]), mas deixa de esperar assim que ela responde; se a ligação ainda estiver a arrancar quando o tempo acaba, a resposta é `PAGE_NOT_ANSWERING`, e não «a ligação não arrancou».
- **Nomes.** `browser open` só com o nome de um navegador não é uma pesquisa na web: `browser_name_only` responde `OTHER_BROWSER` para o Firefox e `NOT_ON_OSYR` para o Chrome, Edge ou Safari, e a pista diz para o abrir com `app run Other browser`. Com mais palavras («firefox download») continua a ser uma pesquisa. Depois de o Firefox ser «o navegador» (v0.76.0), basta o seu nome para, em vez disso, se mostrar o Firefox ([[falken-apps#routing]]).
- **A definição é da pessoa.** `osyr browser engine firefox on|off` é recusado a um programa (sem terminal). No chat o assistente pode pedi-lo, e a pessoa responde a uma pergunta cujas palavras o OSYR fixa ([[assistant#tools]]); só o seu sim escreve a definição.
- **A ligação diz o que fez; o anfitrião só o regista.** Novo na v0.72.0. Uma ligação que aceita um anfitrião envia-lhe a linha `{"linked": true}` (`HOST_LINKED`), e uma que o recusa, `{"refused": WHY}` com uma palavra fixa (`refuse_word`; `second_browser`, a única recusa que o Firefox da própria pessoa agora encontra). O anfitrião ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#link_word}}, `Host.read_link`) regista `linked` quando ouve `{"linked": true}` ou o primeiro pedido da ligação, `refused` com o motivo (como `link_second_browser`; uma vez, até uma ligação voltar a aceitar o anfitrião) quando ouve uma recusa, e uma ligação que se fecha logo sem dizer nada (a ligação a reiniciar, um programa que não é a ligação) como um único `dropped` com `link_closed`, nunca como recusa. Antes, o anfitrião registava `linked` e `unlinked` de dois em dois segundos com a definição desligada, e depois um único `unlinked` com `refused`.
- **O cofre também preenche lá**, com a definição ligada, pela tecla da pessoa na janela do cofre, só no separador ativo da janela normal do Firefox olhada por último, o seu documento de topo, e só uma entrada exatamente da origem desse separador ([[everyday-tools#passwords]]). A palavra-passe vai do cofre, à ligação, ao anfitrião, ao fundo, ao script da página e ao campo só em memória; o caminho `fill` da ligação e o anfitrião passam as recusas como códigos e mascaram cada resposta. A origem é verificada três vezes com factos novos: pelo cofre, pelo fundo da extensão (`tabs.get`: ativo, não privado, na última janela normal com foco) e pelo script da página. Uma janela privada nunca é listada, lida nem preenchida: com uma à frente o cofre recusa. Quando a janela do próprio cofre está à frente (Super+P), o preenchimento é para a janela que estava em foco mesmo antes, e uma recusa leva agora uma palavra curta que diz qual verificação recusou, só no `passwords.log` (v0.72.0; ver [[everyday-tools#passwords]]). Depois de um preenchimento valem as mesmas regras que no cog (o mesmo leitor, a mesma máscara, a mesma pergunta de envio). Novo na v0.72.0: a janela que o preenchimento acompanha só é procurada no espaço de trabalho da janela própria do cofre, e só se essa janela for mesmo a do cofre; e uma ligação que não é a própria do OSYR dá a recusa `LINK_NOT_OURS`, nunca «o navegador não está aberto» (detalhes em [[everyday-tools#passwords]]).
- **Só para a ferramenta `front`**, `browser tabs` acrescenta `engine`, `firefox` e `looked_pid` quando o chat define `FALKEN_FRONT=1`, e o chat tira-os antes de qualquer coisa chegar ao modelo ([[voice-anywhere#front-tool]]).

### Um endereço que a pessoa abre: «person-open» {#person-open}

*Novo na v0.76.0.* Com a definição desligada, a ligação recusava o anfitrião do Firefox. Agora aceita-o **só para abrir**
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#OpenOnlyHost}}), para que um endereço que a pessoa abre se possa tornar um separador novo no Firefox que já está a
correr. O anfitrião só-para-abrir é mantido à parte (`Link.opener`, nunca `Link.host`): qualquer outro pedido responde como
se não houvesse anfitrião, só se lhe pode pedir que crie um separador, e do que ele envia só se lê a resposta a esse
pedido, guardada como ok ou como um de uma lista fixa de códigos (`OPEN_CODES`). As outras linhas, como as listas de páginas
da extensão com os seus endereços, são deitadas fora sem serem analisadas. Não mantém a ligação a correr. Quando a definição
muda, o anfitrião é largado e volta a ligar-se no outro modo.

O pedido (`{"op": "firefox", "tabs": "person-open", "url": ...}` em `control.sock`) é servido, nos dois estados da
definição, só ao lançador do outro navegador
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): o mesmo utilizador, o Python do sistema, a linha de comandos exata do lançador com esse mesmo
endereço, e nenhuma sessão de chat no seu ambiente. Qualquer outro recebe `NOT_THE_LAUNCHER`. Vêm depois um limite de
`OPENS_MAX` (8) aberturas em `OPENS_WINDOW` (10) segundos (`TOO_MANY`), a própria regra de endereços da ligação
(`BAD_ADDRESS`), e `HOST_GONE` quando não há anfitrião ligado (o lançador volta a pedir, o que não é contado duas vezes).
Um programa do mesmo utilizador poderia imitar o lançador ou simplesmente executá-lo: o que consegue é um endereço aberto,
como quando o Firefox está fechado, e nada do Firefox.

## A barra de separadores do navegador {#tabbar}

O layout em separadores do sway só sabia mostrar títulos de janelas, e não distinguia um popup de início de sessão de uma página.
Por isso o navegador tem uma barra de separadores própria. O desenho e as razões estão em `docs/BROWSER-PLAN.md`, secção 14. Tem quatro partes.

**As janelas.** O espaço de trabalho 2 mostra uma janela do navegador, o separador à vista. Os outros separadores esperam no *scratchpad* do sway (uma
prateleira escondida para janelas flutuantes). O `show_command` em
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_command}} constrói o único comando do sway que põe um separador à vista
e esconde o anterior; a barra constrói o mesmo comando a partir da mesma árvore, e um teste compara-os. O sway já não tem nenhuma
regra para janelas `falken-browser.*`, porque qualquer programa pode dar essa identidade de aplicação à sua janela. Uma janela
conta como o separador `t<N>` só quando o id de processo que o sway tira do socket Wayland é o do motor que a
aplicação arrancou para esse separador, e é a própria aplicação que move a janela do seu motor para o espaço de trabalho 2.

**A barra** ({{dir:package/falken-tabbar/}}, em C, construída por {{file:package/falken-tabbar/falken-tabbar.mk}}) é uma superfície Wayland *layer-shell*: uma faixa
que o compositor reserva no topo do ecrã, na camada de baixo para que a janela do cofre fique por cima, sem foco do teclado. É desenhada com cairo e pango na saída do espaço de trabalho 2, só enquanto esse espaço mostra um
separador do navegador. A linha 1 tem um separador por janela, pela ordem em que foram abertas: um mosaico colorido com a primeira letra do
site (ou o seu ícone), o site a negrito e o título da página em itálico. Palavras como "Popup", "not secure" e
"not loaded" são desenhadas pela barra em etiquetas coloridas; uma página não as pode desenhar. A linha 2 é opcional e mostra o endereço da
página à vista. Um clique esquerdo mostra um separador, o botão do meio fecha-o e o botão direito fixa-o (mantido 600 ms, põe o separador a dormir). Depois dos separadores a barra desenha um botão "+" (duas linhas, não uma letra) num espaço que a disposição lhe reserva, por isso nenhum separador o pode tapar nem mover; um clique esquerdo inicia `osyr-web-prompt --new-tab`. O `sway.c` lê a
árvore do sway, o `strip.c` ordena os separadores, o `text.c` corta e limpa cada texto. As palavras vêm de dois sítios: o título da janela
(patch `0002`) e um pequeno ficheiro que o cog com patch escreve para o separador à vista, `$XDG_RUNTIME_DIR/falken/browser-bar/t<N>`
(patch `0005`: o pid do motor, se a vista é uma página ou um popup, e o endereço que confirmou). A barra
lê ambos como bytes de um estranho: só ASCII imprimível, limites de tamanho, uma query cortada a `?…`, e removidas as letras que parecem um
parêntese ou uma barra (uma só lista, `lookalike.h`, partilhada com o código do título). Nunca abre nem executa o que lê.
O `/usr/lib/osyr/osyr-tabbar` arranca-a a partir da configuração do sway no aspeto da pessoa e mantém-na a correr; os seus erros vão para
`browser-bar.err` na pasta de estado do Falken. O relatório de problemas conta as suas linhas (`ERR_FILES` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}}) e copia as que têm a forma exata das mensagens fixas da barra (`bar_steps`: uma hora, uma frase fixa, números de separador e de saída; nenhuma chamada da barra regista um endereço nem um título); as outras linhas do ficheiro, como o traceback de um programa que a barra iniciou, só são contadas.

**As teclas.** O `falken-tabbar --send WORD` (`left`, `right`, `next`, `prev`, `address`, `pin`, `1` a `9`) funciona com a barra a correr ou não.
A configuração do sway ([[desktop]]) associa-lhe Super+Esquerda e Super+Direita (com o simples foco como
alternativa), Super+Shift+O mostra ou esconde a linha 2 e Super+Shift+P fixa o separador à vista. Dentro da janela do navegador,
o patch `0005` acrescenta Ctrl+Tab, Ctrl+Shift+Tab, Ctrl+PgUp, Ctrl+PgDn e Alt+1 a Alt+9 (o nono é o último separador). Super+T, e Ctrl+T dentro da janela (patch `0006`, que retira do ambiente do menu o identificador e o endereço da janela), abrem o menu vazio para um separador novo.

**Separadores fixados, separadores não carregados, restauro.** Os separadores da pessoa ficam guardados em `strip.json` na pasta de dados do navegador
(`~/.local/share/falken/browser/`, escondida da caixa e das páginas). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_strip.py}} lê-o e escreve-o
como ficheiro de um estranho (limite de tamanho, um ficheiro de forma errada é posto de lado como `strip.json.damaged-N`, cada posição verificada
por si). Os separadores fixados vêm primeiro e mantêm o endereço que tinham quando foram fixados. No início de uma sessão cada posição
volta **não carregada**: primeiro as fixadas, depois no máximo `RESTORE_MAX` (30) outras. Um separador não carregado não tem processo
nem usa memória até a pessoa clicar nele ou ir até ele com as teclas. O programa para isto é
{{file:board/osyr/rootfs-overlay/usr/bin/falken-tabs}} (`list`, `pin`, `unpin`, `load`, `drop`, `sync`); é **só da pessoa**.
Recusa-se a correr com as marcas do assistente (`USER_ONLY`), e a guarda da shell recusa qualquer linha que nomeie
`falken-tabs`, `falken-tabbar`, `browser_strip` ou `browser_icon` ([[guards]]). A lista de separadores do assistente, as ferramentas e as
respostas não mudam: só vê os separadores abertos, e "o segundo separador" conta-os pela ordem em que foram abertos.
A faixa guarda uma query (uma página restaurada precisa dela) mas nunca um fragmento, guarda só os separadores fixados enquanto o histórico
está em pausa, e o `history_clear` esquece os outros.

**Separadores a dormir.** Um separador custa de 160 a 600 MB, e o portátil também corre o modelo. A cada 5 segundos a barra lê os números de memória do próprio núcleo, `/proc/meminfo` e o ficheiro de pressão `/proc/pressure/memory` (sem root). O {{file:package/falken-tabbar/src/mem.c}} decide se a memória **escasseia**: muita espera por memória, pouca memória disponível com pouco swap livre, ou o swap quase cheio com pouca memória. Continua a escassear até voltarem a valer todos os números de «suficiente», por isso o estado não oscila num limite. Enquanto escasseia, a barra corre `falken-tabs sleep --auto`, no máximo uma vez a cada 30 segundos e nunca logo a seguir a uma troca de separador. Sob o cadeado da aplicação, o `falken-tabs` escolhe o separador aberto que está há mais tempo sem estar à vista. Sabe quando cada separador esteve à vista pela última vez por um ficheiro que a barra escreve, `browser-bar/shown`. Termina o motor desse separador pelo pid que a aplicação registou e verificou, nunca pelo nome. O espaço fica na barra, marcado «asleep», e ao selecioná-lo volta a carregar. Alguns separadores nunca são escolhidos:

- o separador à vista, e um que esteve à vista nos últimos 5 minutos;
- o separador atual do assistente;
- um separador cujo cog escreve `keep` no seu ficheiro (patch `0005`): toca som, há trabalho por enviar desde o último carregamento (uma tecla escrita, ou uma caixa marcada, uma escolha ou um ficheiro entregue, que a extensão web ou o patch `0010` comunicam ao cog), há uma janela de início de sessão aberta, ou guarda-se um sim a um certificado (patch `0007`).

Um separador a dormir perde o que só vivia no seu processo: os cookies de sessão, o `sessionStorage`, a posição de deslocamento e uma página a que se chegou enviando um formulário. A ajuda di-lo. A pessoa pode pôr um separador a dormir à mão (o botão direito mantido), exceto um com trabalho por enviar ou com uma janela de início de sessão aberta (um aviso diz porquê), e `falken-tabs sleep off|on|status` desliga ou liga tudo. Como a lista do assistente são os motores em funcionamento, um separador a dormir não é um separador para ele, e a sua ação numerada seguinte depois de uma mudança assim é recusada com «The page changed». Cada separador posto a dormir deixa uma linha em `browser-bar.err`, só com números e palavras fixas.

**Ícones dos sites.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_icon.py}} vai buscar `https://<site>/favicon.ico` de um site que um separador
confirmou, nunca a barra. Um trabalhador iniciado pelo `falken-tabs sync` vai buscar sem cookies, só a endereços públicos (o
nome é resolvido uma vez e usa-se esse endereço), com limite de tamanho, de tempo e de redirecionamentos, e nada de nada enquanto um
proxy está definido ou o histórico está em pausa. A imagem é descodificada no `bubblewrap` sem rede (só ICO, PNG, GIF, JPEG ou
WebP) para exatamente 4096 bytes de 32x32 pixéis, e guardada em cache na pasta de dados (no máximo 500, buscada de novo passada uma
semana). A barra só desenha um ficheiro com exatamente esse tamanho, e só quando a origem que desenha é a do separador.

**Pastas privadas.** As pastas do próprio navegador são criadas e verificadas por `private_dir`, um no
`browser_app.py` e outro no `browser_icon.py`: uma pasta que seja uma ligação é recusada, e só o dono lhe tem acesso
(modo 0700). Desde a v0.75.0, também todas as pastas em falta pelo caminho são criadas com esse modo
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}). O `os.makedirs` do
Python só dá o modo à última pasta, por isso, da primeira vez que o navegador criava `~/.local/share/falken`, essa
pasta ficava aberta a outras contas até ao arranque seguinte.

**Um arranjo no ecrã.** {{dir:board/osyr/patches/wpebackend-fdo/}} contém um patch ao WPEBackend-fdo, a biblioteca que dá ao processo web do motor o seu ecrã, aplicado a partir do `external.mk`. Sem ele, um processo web reutilizado depois de uma
navegação entre sites ficava cortado do ecrã e o separador não mostrava nenhuma página nova.

**Quando a memória acaba.** As páginas web são as primeiras a terminar ([[login-and-session#memory]]).
`browser_app.start_engine` arranca o motor de cada separador a 800, um valor que os processos do WebKit herdam, e,
quando o gestor de utilizador da pessoa está a correr, num âmbito próprio (`systemd-run --user --scope` em
`osyr-web.slice`, `OOMPolicy=kill`), de modo que o systemd-oomd ou o núcleo terminam um separador inteiro, nunca
metade. A barra também corre `falken-tabs sync` quando muda o separador à vista, e `order_for_memory` passa a 900 os
separadores que não estão à vista. Um separador terminado assim é uma falha para a tira: fica, sem carregar. Quando
faltava memória (`memory_short`: a contagem de terminações do núcleo por falta de memória subiu, ou a pressão de
memória é alta), a pessoa vê um aviso, "A page was closed to free memory", e o registo da barra recebe uma linha. O
motor do editor de diagramas também arranca a 800.

`--expand-environment=no` impede o systemd-run de substituir `${NAME}` no endereço da página pelo ambiente da pessoa. Uma pequena shell escreve um byte num pipe quando o âmbito está feito, por isso um motor que termina logo não é tomado por uma recusa; uma recusa a sério volta a arrancar o separador sem âmbito. Os processos do separador são lidos do `cgroup.procs` do seu âmbito, e os que não se podem mover por não serem da pessoa (não despejáveis) são contados no registo da barra.

Os testes: `tests/browser_strip_cases.py`, `tests/memorder_cases.py`, `tests/browser_icon_cases.py`, `tests/tabbar_headless.py` (o sway da imagem,
sem ecrã, com a barra), os testes em C em {{dir:package/falken-tabbar/src/}} e as verificações `[browser-bar]` e `[browser-tabs]`
da bateria `vm` ([[tests-and-bench]]).

## News: ser chamado a tempo {#news}

O News ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/}}) tem trabalho a fazer sem que ninguém o peça: prepara o resumo diário à hora que a pessoa escolheu e verifica os alertas. O OSYR chama o seu `tick()` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#tick}}), que devolve os avisos a mostrar e nunca fala. Até à v0.72.0 essa chamada acontecia todos os minutos. Agora o temporizador é armado para a hora em que o News diz que será precisa de novo: {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#next_due}} segue as mesmas regras que `tick` e dá essa hora, ou `None` quando o News não tem nada a fazer (sem fontes, ou nem alertas nem resumo diário escolhidos).

- **Alertas:** `ALERT_EVERY` (45 minutos) depois da última verificação.
- **Resumo diário:** à sua hora de hoje, nunca antes do dia a partir do qual começa. Depois de uma tentativa falhada a seguinte é `READY_RETRY` (600 s) depois; quando o resumo está pronto para o dia, ou as `READY_TRIES` (3) tentativas se esgotaram, a hora seguinte é a do dia seguinte.
- A resposta nunca está no passado.

O temporizador é armado por `next_wake` em `remind.py` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py#next_wake}}, ver [[everyday-tools#timed]]): o primeiro entre o próximo lembrete da Agenda e a hora do News, nunca mais tarde que `AGENDA_CAP` (12 horas) a partir de agora nem antes do minuto seguinte. Um News sem `next_due` volta a cada minuto.

## O editor de diagramas {#drawio}

Os Diagramas guardam cada diagrama como um ficheiro `.drawio`. Para "abre-o para eu o editar" o OSYR traz o editor
draw.io, sem rede: {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} descarrega os ficheiros web da versão
(com verificação do hash) e **apaga** o que não deve lá estar: servlets, serviços remotos (OneDrive, plugins, PlantUML,
páginas de exportação), modelos e todas as línguas exceto as sete do OSYR. `PreConfig.js` e `PostConfig.js` desligam
todos os serviços remotos. O editor é servido em 127.0.0.1 pelo auxiliar da aplicação Diagramas, com uma
Content-Security-Policy que não o deixa carregar mais nada.

Um diagrama escrito como caixas simples, sem dizer de que tipo é, passa a ser um diagrama de infraestrutura quando as suas caixas se chamam como tal: `plain_infrastructure()` em `diagrams_app.py` exige pelo menos três tipos de infraestrutura diferentes, um deles uma palavra que não é outra coisa (uma firewall, um balanceador de carga ou uma caixa chamada DMZ). Router, switch ou nuvem sozinhos não contam, porque «Serra -> Router -> Lixadeira» é um fluxograma. As palavras dos tipos (`diagrams_kinds.py`) são conhecidas nos sete idiomas, no singular e no plural.

Ler ou encontrar um PDF que contém um formulário (`pdf_is_form` em `documents_app.py`, que usa o mesmo exame que `osyr files`, com um único orçamento de 20 segundos para todos os exames de um pedido) acrescenta uma indicação: é um formulário com caixas por preencher, por isso não se escreve um documento novo; o caminho são `osyr pdf form fields` e `osyr pdf form fill`. Antes, um modelo seguia a indicação de copiar um documento, escrevia um `.odt` novo e dizia que o formulário estava preenchido.

## Manter a cópia atualizada {#sync}

O Falken é desenvolvido no seu próprio repositório. {{file:scripts/falken-sync.sh}} copia a biblioteca, o anfitrião e as
quinze aplicações que o OSYR traz para `usr/lib/falken`, recusa um checkout com alterações por confirmar, e escreve
`VERSION` (commit e data). O script diz para fazer commit dos dois juntos. Assim, os testes, o benchmark e a atualização
ficheiro a ficheiro usam todos esta árvore tal como está, não uma transferência.

## Como se verifica quando algo corre mal {#diag}

Quando uma pessoa envia um relatório de problemas ([[diagnostics]]),
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}} diz como as aplicações funcionam **sem nunca dizer o que
contêm**. Tem duas metades:

- `record` escreve uma linha em `~/.local/state/osyr/apps.log` por cada chamada que o assistente faz: hora, aplicação,
  capacidade, código de resultado, segundos e, se a aplicação falhou, os nomes dos ficheiros, as linhas e o tipo de
  erro. Nunca os argumentos, o texto nem a mensagem de erro, que podem conter um título ou um nome de ficheiro.
- `collect` (executado através de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diag-apps}}) escreve a secção
  `apps/` do relatório: para cada aplicação instalada, se arranca e quantas capacidades tem; contagens (notas, eventos,
  canções, fotografias...); e algumas verificações de sim/não (uma conta de correio configurada, o LibreOffice
  presente). Nunca um nome, um título, um endereço ou um correio. O registo do próprio anfitrião tem as palavras da
  pessoa, por isso só os seus campos fixos são lidos.

## O que isto não faz {#limits}

- A confirmação do anfitrião protege contra o *assistente* agir por si. O comando próprio de uma pessoa num terminal
  passa pelo mesmo anfitrião e recebe a mesma resposta `CONFIRM_REQUIRED`, mas o `falkencli.py` não faz aí nenhuma
  pergunta de sim/não: a resposta em texto simples mostra o que aconteceria, e o token só está no campo `confirm` da
  resposta `--json`.
- O assistente só lê e controla o outro navegador com a definição da pessoa ligada; com ela desligada, a única coisa que chega ao Firefox é um endereço que a pessoa abre. O cofre de palavras-passe só preenche lá com a definição ligada.
- Uma aplicação é código de confiança da imagem. O anfitrião não a põe numa sandbox; a regra é que faz o que declara.
- O risco é declarado por cada aplicação; o anfitrião acredita nele (exceto em `risk_by_preview`, onde decide a
  pré-visualização).
