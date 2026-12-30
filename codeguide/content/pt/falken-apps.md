---
id: falken-apps
title: As aplicações Falken
short: Aplicações Falken
summary: Notas, Agenda, Correio, o navegador e o resto: como uma aplicação declara capacidades, como estas se tornam comandos e ferramentas, a quem se pergunta, as vistas e a anulação.
commit: c938481d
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

A aplicação do navegador ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) é a mais delicada, porque trabalha no navegador da própria pessoa, o OSYR Browser, com as contas em que ela tem sessão iniciada. O OSYR Browser é a compilação que o OSYR faz do código do Firefox; como se instala, arranca, coloca e fecha está em [[the-box#other-browser]]. Nada o arranca com automatização, por isso nenhum sítio fica a saber que é conduzido. Estas são as peças entre o assistente e uma página:

| Peça | Onde | Tarefa |
| --- | --- | --- |
| a aplicação | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py}} | as capacidades (`open`, `read`, `follow`, `fill`, `press`, `tabs`...), o que cada uma faria e o risco que tem |
| a ligação | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}} | um pequeno programa em segundo plano entre a aplicação e o navegador; guarda as permissões da pessoa e verifica cada pedido ([[falken-apps#firefox]]) |
| o anfitrião nativo | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} | arrancado pelo próprio navegador; passa mensagens entre a extensão e a ligação |
| a extensão | {{dir:package/falken-browser-ext/}} | lê e age dentro de uma página, só no separador que a ligação diz |

As regras no código:

- **Nada se lê nem se faz numa página sem o sim da pessoa**, dado para um só pedido ([[falken-apps#grants]]). Abrir um endereço não precisa desse sim, mas ler o que chegou precisa.
- A extensão **recusa** os campos de palavra-passe, de código de uso único e de cartão: nunca devolve os seus valores, e preenchê-los é recusado (`SENSITIVE_FIELD`). `policy.js` decide que campos são. É uma versão de `policy.c`, que se mantém como referência: os testes dão os mesmos dados aos dois. A pessoa escreve um campo desses na janela, ou o cofre de palavras-passe preenche-o ([[everyday-tools#passwords]]) depois da tecla da pessoa, na origem exata, só na moldura principal.
- Quando o cofre não encontra palavra-passe para o site exato da página, `browser.autofill` (`autofill` em `browser_app.py`) responde `NO_ENTRY_FOR_SITE`. Se o cofre diz que há entradas guardadas para outros endereços (`near_count`), a pista para o assistente acrescenta só **quantas** e que a pessoa as pode ver com `osyr passwords list` num terminal; os nomes dos sites não são dados ao assistente.
- Abrir um endereço usa a pré-visualização da capacidade (`falken/address`), para que o sistema possa perguntar por um endereço que a pessoa não escreveu antes de qualquer coisa sair.
- Escrever num campo conta como `send` (o script da página lê-o logo), a não ser que sejam palavras que a pessoa escreveu nesta conversa.
- Uma transferência vai para `~/Downloads` com as regras em `browser_download.py`: só http(s), um limite de tamanho, um nome novo, nunca um ficheiro executável.
- As pastas próprias da aplicação são criadas e verificadas por `private_dir`: uma pasta que seja uma ligação simbólica é recusada, e só o dono pode entrar (modo 0700). Toda a pasta que falte pelo caminho é criada também com esse modo ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}), porque o `os.makedirs` do Python só dá o modo à última.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) é a tecla Super+O: um pequeno menu onde a pessoa escreve um endereço ou palavras, e depois executa `osyr browser open`, o mesmo comando do assistente. Com a sua única opção, `--new-tab` (Super+T), acrescenta `--new-tab` a esse comando. Para a pessoa as duas teclas acabam da mesma forma: um navegador já em funcionamento recebe o endereço num separador novo ([[falken-apps#person-open]]).

### Ler e agir numa página {#basics}

`browser read` dá o texto da página, cortado aos 2.200 caracteres (`READ_MAX`; o triplo com `more`), e até 30 ligações, botões e campos numerados (`ITEMS_MAX`). `follow`, `fill` e `press` usam esses números. O número pertence a um documento de um separador: se a pessoa mudou de separador, ou a página é outra, a resposta é `NO_SUCH_ITEM` («leia outra vez») e nada é tocado.

- **`press`** olha primeiro. A sua pré-visualização diz o que o botão faria, com cada campo que um formulário enviaria, e recebe da página um *bilhete*. O premir a sério leva esse bilhete, e o leitor da página só o faz se o elemento ainda for o que a pré-visualização mostrou. Um formulário com mais de 30 campos (`FIELDS_SHOWN`) é recusado com `TOO_MANY_FIELDS`: é a pessoa que o prime.
- **`follow`** abre o endereço que foi mostrado à pessoa. Se a ligação mudou entretanto, a resposta é `PAGE_CHANGED`.
- **`open`** nunca escreve por cima de um separador em que o assistente não pode agir: cria um novo. Quando a página foi aberta mas ainda não se pode ler, a resposta di-lo e traz `grant`, e então o chat pergunta à pessoa.
- **`back`, `forward`, `reload`** e as trocas de separador são operações do próprio navegador, nunca da página.
- **Marcadores e histórico.** Os marcadores são `~/Bookmarks.html`, um formato que outros navegadores importam. O
  histórico em que as ferramentas procuram é um pequeno ficheiro delas (`history.tsv`) com as páginas para que um
  comando passou e que também pôde ler nessa mesma chamada (`open`, `follow`, `back`, `forward`, `reload`). Uma página
  que a pessoa abre, ou lida mais tarde com `browser read`, não é acrescentada. Sem palavras de pesquisa, e nada
  enquanto a pessoa o tiver em pausa. `browser history` é sempre perguntado antes.

### Uma chamada, um limite de tempo {#call-time}

O anfitrião dá a uma aplicação 30 segundos para responder a um pedido, e uma só chamada ao navegador pode ter de esperar várias vezes: pela ligação, pelo navegador, por uma página, pelo seu leitor. Por isso as esperas que só observam são cortadas 25 segundos depois do início da chamada (`CALL_WAIT`). Antes de algo que muda uma página ou o navegador, `room` em {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} verifica se a sua espera completa ainda termina antes dos 28 segundos (`HARD_WAIT`). Se não, nada é feito, e a resposta é a que essa ação já dá quando falha sem efeito, como `PAGE_NOT_ANSWERING`.

`PAGE_NOT_READY` significa outra coisa: a ação foi feita e a sua página ainda está a chegar, por isso o passo seguinte é `browser.read`. E quando a falta de tempo encurtou a espera por uma página, uma página que não mudou nunca é dada como a nova.

### Para onde vai uma abertura {#routing}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} vê quem pede e o que pede.

| Quem abre, e o quê | O que acontece |
| --- | --- |
| qualquer um, sem endereço ou só com um nome como «Firefox» ou «o navegador» | mostra-se o OSYR Browser, arrancado se for preciso ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| a pessoa (Super+O, uma ligação de um terminal, `osyr browser open`, o botão de uma vista), um endereço | o `--open` do lançador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}): arranca o navegador com o endereço, ou dá-o ao que já funciona |
| o assistente, um endereço | pela ligação; um navegador fechado é primeiro arrancado sem endereço ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), e nunca se escreve por cima de um separador restaurado |

Um navegador que o OSYR não tem (Chrome, Chromium, Edge, Safari) dá `NOT_ON_OSYR`, e nada se pesquisa. Com mais palavras («firefox download») é uma pesquisa. Um comando conta como do assistente quando as variáveis de ambiente do chat estão definidas, exceto se vier do botão de uma vista. O lançador não aceita nenhum endereço do assistente. Se a abertura da pessoa chegar a um navegador em funcionamento a que não se pode dar o endereço, o resultado di-lo (`delivered: false`).

**Ficar onde a pessoa está.** Quando a pessoa falou ou escreveu noutra janela ([[voice-anywhere#away]]), o chat define `FALKEN_STAY=1` no ambiente da aplicação ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} lê-o). Então `open` não põe o foco na janela do navegador, e um navegador que tenha de arrancar é colocado sem mover a pessoa. Uma chamada com `screen` verdadeiro (a pessoa pediu para ver) move-a como antes. O OSYR não pode saber se o navegador mudou o ecrã por si, por isso a dica diz para não afirmar que a pessoa ficou (`FX_STAY_HINT`). Uma troca de separador que o navegador não fez falha com `FIREFOX_NO_SWITCH` em vez de se dizer feita.

**Onde está a janela do navegador.** `browser open` e `browser tabs` acrescentam aos dados do seu resultado o lugar da janela do navegador: `desktop`, `screen` e `desktop_shown`, lidos do sway por {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (através de `desks.where_pid`, [[the-box#desktops]]; de várias janelas, a olhada em último lugar). Sem sway, ou se ainda não há janela, os campos não aparecem. O motivo é uma conversa real de 22 de dezembro de 2026 que perguntou seis vezes «onde está o navegador?» e não recebeu uma palavra sobre áreas de trabalho.

### O que o navegador pergunta {#browser-asks}

Estas perguntas somam-se à permissão para agir na página ([[falken-apps#grants]]). São as perguntas normais do anfitrião sobre uma ação com risco, e mostram o que vai acontecer.

- **Todo o premir é perguntado**, e também cada caixa ou escolha de um formulário e cada troca ou fecho de separador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}), porque ali as contas da pessoa têm sessão iniciada. Um premir simples conta como `send`.
- **O que a pergunta diz** vem do que o elemento da página diz de si próprio ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}): que parece um pagamento, ou que envia, apaga, dá uma permissão ou para alguma coisa.
- **Só as palavras do próprio elemento**: o seu texto, `aria-label`, `aria-labelledby`, `title` e o `alt` de uma imagem dentro dele (`own` em `reader.js`), nunca o título da página. `words_risk` compara-as com listas de palavras nas sete línguas do OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), sem ligar a maiúsculas, acentos, caracteres invisíveis nem letras de aspeto parecido. `judged_words` acrescenta à pergunta as palavras que decidiram quando não são as que estão à vista.
- **Botões e ligações são diferentes.** Num botão uma palavra conta esteja onde estiver. Uma ligação é quase sempre navegação, por isso ali só conta como a ação do rótulo (no início, ou no início de uma parte; em alemão também no fim). Alguns rótulos inteiros são inofensivos, como «continue reading» (continuar a ler) ou o «accept all» de um aviso de cookies (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Formulários.** Um campo de cartão ou um endereço de pagamento é `spend`. Qualquer outro formulário que envia é `send`, exceto um `get` para o mesmo sítio sem campos sensíveis, julgado pelas palavras do seu botão.
- **As ligações também pelo endereço.** `path_risk` procura palavras como delete, logout, confirm ou subscribe no caminho, numa rota depois de `#` e em valores como `action=` (`PATH_WORDS`). Então `follow` pergunta, mostrando o endereço.
- **Os números dos separadores** são os da última lista mostrada ao assistente: se os separadores mudaram, `switch` e `close` respondem `TABS_CHANGED` e nada se faz.

As listas de palavras são palavras, não compreensão: um botão com outro nome é perguntado como um premir simples. O que o chat pergunta sobre endereços web depois de ler uma página está em [[assistant#after-firefox]].

## A ligação ao OSYR Browser {#firefox}

A ligação é o único caminho do assistente até uma página. Escuta em dois sockets em `$XDG_RUNTIME_DIR/falken/browser`, uma pasta em que só a pessoa pode entrar: `control.sock` para os programas do OSYR (a aplicação, o chat, o lançador, o cofre) e `engine.sock` para o anfitrião nativo do navegador.

- **A extensão** está em {{dir:package/falken-browser-ext/firefox/src/}}: id `falken-browser@osyr.org`, não permitida em janelas privadas. `background.js` mantém aberta a porta nativa e uma porta por cada página que lê. **Nenhuma página tem um script seu até a ligação o dizer**: então o fundo põe `policy.js`, `reader.js` e `content.js` nesse único separador, só na moldura principal e só em http(s). `rules.js` guarda as verificações como funções simples para que os testes as possam executar. O pacote {{dir:package/osyr-browser-ext/}} empacota tudo com `firefox/pack.py` num só ficheiro na pasta só de leitura do próprio navegador, `/usr/lib/osyr-browser/browser/extensions/falken-browser@osyr.org.xpi`. Uma página que o navegador guarda para «retroceder» larga a sua porta (`pagehide`) e volta a ligar-se quando é mostrada (`pageshow`).
- **O anfitrião nativo** é arrancado pelo navegador através do manifesto {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, que só permite essa extensão. Não escuta em nada: liga-se para fora à ligação e retransmite uma mensagem JSON em cada sentido. Nada do que a extensão envia é de confiança: só passa uma forma conhecida (a resposta a um pedido que ainda espera, a lista de documentos de um separador, um separador que foi para outro sítio), e os endereços têm de ser http(s). De cada vez que arranca, também volta a pôr os processos do navegador no seu lugar para quando a memória acaba (800, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#browser_place}}), porque o navegador escreve 0 para o seu próprio processo principal ao arrancar ([[login-and-session#memory]]). Os valores só são subidos, e o registo do anfitrião diz `placed`, `place_kept` ou `place_refused`.
- **Quem se pode ligar como anfitrião.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#host_peer}} aceita um processo só se for da pessoa, for o Python do sistema a executar exatamente o ficheiro do anfitrião com o manifesto e o id da extensão, e o seu pai for o OSYR Browser da pessoa. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#browser_process}} decide este último ponto: o programa em `/usr/lib/osyr-browser`, do root e que mais ninguém pode escrever, com exatamente os argumentos que o lançador dá (portanto sem opções de depuração ou automatização) e um ambiente só com nomes que o lançador ou o reinício do próprio navegador definem. `osyr-browser` é um pequeno stub que se transforma em `osyr-browser-bin` no mesmo processo, por isso `firefox_launched_as` aceita qualquer dos dois.
- **Que separador.** Uma página é conhecida como `fx.<tab>.<document>` e o seu separador como `f<number>`. O separador em que as ferramentas trabalham é o que está à vista na última janela normal usada. Uma janela privada nunca é listada nem lida: com uma à frente a resposta é `OTHER_BROWSER_NO_PAGE`.
- **«Não está aberto» só se diz quando é verdade.** A regra está em {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: o navegador só não está aberto quando não há nenhum anfitrião ligado e o navegador não está em funcionamento. Uma resposta lenta, ocupada ou ilegível é `PAGE_NOT_ANSWERING`.
- **Um separador que fica atrás.** O navegador não troca de separador enquanto uma janela sua estiver aberta sobre a página. A resposta de um separador novo diz se está à frente; se não estiver, `browser open` di-lo (`FX_BEHIND`), e a leitura seguinte diz que mostra o separador à vista (`FX_READ_NOT_NEW`).
- **As palavras-passe preenchidas continuam escondidas.** A ligação guarda as palavras-passe que o cofre preencheu, só em memória, e troca cada cópia, inteira ou em pedaços de 4 caracteres ou mais, por `[hidden]` em todas as respostas (`hide_all`). Só apanha cópias tal e qual: uma página ainda poderia escrever uma palavra-passe codificada.
- **O cofre preenche pelo mesmo caminho**, com a tecla da pessoa na janela do cofre, só no separador ativo da última janela normal usada, e só uma entrada da origem exata desse separador. O cofre, o fundo da extensão (`fillCheck` em `rules.js`) e o script da página verificam a origem, cada um por si. O leitor posto para isto serve só para o formulário de início de sessão e não dá nada ao assistente. O que o cofre faz está em [[everyday-tools#passwords]].
- **Só para a ferramenta `front`**, `browser tabs` acrescenta `looked_pid`, o número de processo do navegador, quando o chat define `FALKEN_FRONT=1`; o chat nunca o dá ao modelo ([[voice-anywhere#front-tool]]).
- **O que fica registado.** A ligação escreve palavras fixas em `browser-link.log` e o anfitrião em `browser-host.log`, nunca um endereço, um título nem o que uma página disse. Uma ligação que aceita um anfitrião diz-lhe `{"linked": true}`; um segundo navegador recebe `{"refused": "second_browser"}`, e o anfitrião regista esse motivo uma vez.

**Quanto tempo vive a ligação.** A aplicação ou o lançador arrancam-na quando é precisa (`ensure_link`), e também o
cofre de palavras-passe, para um preenchimento com o navegador à frente. Termina sozinha.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.busy}} diz quando ainda tem alguma
coisa por que viver:

- o navegador cujo anfitrião se ligou por último ainda está em funcionamento, mesmo nos segundos entre dois anfitriões. As palavras-passe preenchidas continuam escondidas, e um endereço que a pessoa abre encontra uma ligação, mesmo que o assistente nunca tenha sido usado;
- ainda vale uma permissão da pessoa: um modelo lento pode pensar mais do que o tempo de inatividade da ligação entre o sim e o trabalho;
- está a ser entregue um endereço que a pessoa abriu.

Sem nada disto termina 15 segundos depois do último pedido (`IDLE_END`). Uma chamada a uma ferramenta que tenha de a arrancar espera por ela até 30 segundos (`LINK_WAIT`), reduzidos ao que resta à chamada ([[falken-apps#call-time]]).

### A permissão, pedida de cada vez {#grants}

Não há nenhuma definição que deixe o assistente entrar no navegador. Quando um comando precisa de uma página que não pode ver, a aplicação não faz nada e responde `NEEDS_GRANT`. O chat, nunca a aplicação, pergunta à pessoa com palavras fixadas pelo OSYR, em inglês: «Let the assistant read the page on https://example.org in OSYR Browser, for this request only?» (deixar o assistente ler a página, só para este pedido?) ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#grant_question}}). O sítio que lá aparece é o que a ligação vê no separador nesse momento. Com um modelo noutro computador, a pergunta acrescenta que o que se ler lhe é enviado. Responde-se só com o teclado. Um não vale para esse sítio até o pedido acabar.

| Tipo | O que o sim permite |
| --- | --- |
| `read` | ler esse separador enquanto mostrar esse sítio |
| `act` | ler, e também premir, escrever e andar entre páginas ali |
| `list` | ver o título e o endereço de todos os separadores abertos; sem ele, `browser tabs` só diz quantos são e o sítio do que está à frente (o endereço completo se este pedido já puder ler esse separador) |

O sim é uma **permissão** (*grant*) guardada na memória da ligação e nunca no disco ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.grant}}). Uma permissão `read` ou `act` vale para um pedido, um separador e uma origem (esquema, servidor e porta), e a ligação volta a perguntar ao navegador a origem do separador antes de cada uso ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.allowed}}). Acaba quando o pedido acaba, quando o separador vai para outra origem, ao fim de 10 minutos (`GRANT_LIFE`), quando termina o chat que a pediu, ou quando o anfitrião ou a ligação se vão. A extensão tira então o seu leitor do separador. Um sim `list` não nomeia nenhum separador: é só para o pedido.

**A quem se pergunta e a quem não.** A ligação descobre quem pede pelo kernel e por `/proc`, nunca pelo que o pedido diz ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#requester}}):

- **o comando da própria pessoa**, escrito em primeiro plano num terminal, sem nenhuma marca do assistente nele nem acima, não precisa de permissão. O leitor fica um minuto nesse separador (`PERSON_LIFE`);
- **o cofre** também não precisa, mas só pode pedir o formulário de início de sessão e preenchê-lo;
- **tudo o resto é o assistente** e precisa de uma permissão.

Só o chat pode registar uma permissão (`chat_identity`). O *bilhete* do pedido, um número ao acaso, viaja num ficheiro em memória que só herdam os programas que o chat arranca (`FALKEN_GRANT_FD` só contém o número do ficheiro), por isso nenhuma linha de comandos o mostra, e só conta se vier de uma aplicação arrancada por esse chat (`own_application`).

:::why
Um sim que durasse cobriria também páginas e tarefas em que a pessoa não pensava quando respondeu, com as suas contas abertas. Por isso cada pedido volta a perguntar, e o sim fica preso ao sítio que a pergunta nomeou.
:::

### Um endereço que a pessoa abre: «person-open» {#person-open}

Um endereço que a pessoa abre não precisa de permissão: torna-se um separador novo do navegador em funcionamento, e nada é lido. O navegador funciona com `--no-remote`, por isso nenhum outro programa lhe pode dar um endereço, e o lançador passa pela ligação.

O pedido (`{"op": "firefox", "tabs": "person-open", "url": ...}` em `control.sock`) só é atendido ao lançador ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): o mesmo utilizador, o Python do sistema, a linha de comandos exata do lançador com esse mesmo endereço, e nenhuma sessão do chat no seu ambiente. Qualquer outro recebe `NOT_THE_LAUNCHER`. Depois vêm um limite de `OPENS_MAX` (8) aberturas em `OPENS_WINDOW` (10) segundos (`TOO_MANY`), a regra de endereços da própria ligação (`BAD_ADDRESS`), e `HOST_GONE` quando não há nenhum anfitrião ligado (o lançador volta a pedir durante 8 segundos no máximo, e isso não se conta duas vezes). Da resposta do navegador só se guarda que correu bem ou um de uma lista fixa de códigos (`OPEN_CODES`).

Os testes: `tests/browser_cases.py`, `tests/grant_cases.py`, `tests/browser_linkwait_cases.py`, `tests/stay_cases.py`, `tests/otherbrowser_b_cases.py` e `tests/otherbrowser_engine_cases.py`, e as verificações `[other-browser-b]` e `[browser-grants]` da suite `vm` ([[tests-and-bench]]).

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

A página do editor é mostrada por uma segunda cópia do OSYR Browser com um perfil e uma pasta pessoal próprios, deitados fora no fim: nada do navegador da pessoa é lido nem escrito ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/diagrams/diagrams_editor.py#engine_command}}). O ajudante é o seu proxy e recusa qualquer outro sítio. Só é arrancada dentro de um domínio Landlock (uma vedação do kernel) que a deixa ligar-se por TCP à porta do ajudante e a mais lado nenhum. Sem essa vedação, ou se outra pessoa pudesse mudar o programa do navegador, o editor não se abre. A barra do navegador está escondida enquanto o seu único separador for o do editor. Quando a memória acaba, esta cópia é terminada tão cedo como as páginas web (`ENGINE_OOM_ADJ`, 800; [[login-and-session#memory]]). Ao arrancar, o navegador escreve 0 para o seu próprio processo principal, por isso, antes de fechar a si próprio o acesso aos ficheiros, o ajudante arranca um pequeno programa (`place_engine`). Este devolve o 800 a cada processo da pessoa que executa um programa da pasta do navegador, algumas vezes enquanto o motor arranca, durante cerca de quatro minutos, e termina.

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
- O assistente só lê ou age numa página do OSYR Browser com o sim da pessoa para esse pedido; abrir um endereço não precisa dele. A ligação distingue os programas da pessoa dos do assistente pelo que o kernel mostra. Um programa da própria pessoa que imite o lançador, o chat ou o cofre fica fora do que isto protege.
- Uma aplicação é código de confiança da imagem. O anfitrião não a põe numa sandbox; a regra é que faz o que declara.
- O risco é declarado por cada aplicação; o anfitrião acredita nele (exceto em `risk_by_preview`, onde decide a
  pré-visualização).
