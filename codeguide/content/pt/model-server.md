---
id: model-server
title: O servidor do modelo local e a sua guarda
short: Servidor do modelo e guarda
summary: Como o llama-server corre o modelo local numa conta própria, porque todos os programas chegam a ele através do osyr-llama-guard e como os modelos são escolhidos, descarregados e medidos.
commit: 9db4fdde
---

## Porque existe esta peça {#why}

O assistente ([[assistant]]) precisa de um modelo de linguagem, e o OSYR corre um no próprio processador do computador,
para que nada do que escreve saia do computador. O modelo é executado pelo **llama-server**, um programa do projeto
llama.cpp. Carrega um ficheiro de modelo (um ficheiro `.gguf`) e responde por HTTP.

O [[glossary#llama-server|llama-server]] foi feito para ser executado por uma pessoa na sua própria máquina. Tal como
vem, responde a quem se ligue, e guarda o que leu em **ranhuras** (uma ranhura é uma conversa que ele recorda, para não
ter de ler outra vez o mesmo texto). A sua página `/slots` devolve o texto dessas conversas, e outras páginas guardam ou
carregam-nas. Num computador com várias pessoas ([[people-and-homes]]) isso é uma fuga: o chat de uma pessoa, com as
suas notas de memória lá dentro, podia ser lido por outra.

Por isso o OSYR faz duas coisas. Executa o llama-server numa conta própria, sem rede e sem ver o home de ninguém, a
escutar num socket unix privado. E põe à frente um pequeno programa, o **osyr-llama-guard**, que é a única porta para
ele. O resto deste capítulo mostra ambos, depois os dois servidores mais pequenos (visão e
[[glossary#embedding|embeddings]]), e depois como um modelo é escolhido, descarregado e medido.

## Arrancar o servidor: osyr-llama {#start}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-llama}} é um script de shell. Lê
{{file:board/osyr/rootfs-overlay/etc/osyr/llama.conf}}, calcula as opções e acaba por executar o `llama-server`
(`exec`). Um só script arranca três servidores, escolhidos pela sua primeira palavra: nada (o modelo do agente),
`vision` ou `embed`.

O que decide, por ordem:

1. **Que modelo.** `MODEL` em `llama.conf` é um nome de ficheiro em `/usr/share/osyr/models` (o modelo da imagem) ou um
   caminho completo (um descarregado). A função `resolve` procura-o. Se o ficheiro falta, o script di-lo e toma o
   primeiro `.gguf` que encontrar que não seja um projetor de visão. O projetor (`MMPROJ`) é o ficheiro extra que
   deixa um modelo olhar para imagens.
2. **Quanto contexto.** `CTX=auto` executa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/gguf.py}}. O contexto é
   quantos tokens (pedaços de palavras) o modelo consegue manter à vista. O `gguf.py` lê só o cabeçalho do ficheiro do
   modelo (`metadata`), calcula quantos bytes custa cada token na cache (`model_info`) e escolhe o que cabe na RAM,
   depois de guardar uma reserva para o sistema (`auto_context`). Fica limitado a 16K tokens abaixo de 12 GiB de RAM e a
   32K acima (`RESERVE`, `COMPUTE`, `cap` nessa função). Se a chamada falha, o script usa 16384.
3. **Quantas threads.** Escrever a resposta é limitado pela velocidade da memória, por isso `THREADS=auto` é o número de
   núcleos físicos. Ler o prompt (`THREADS_BATCH=auto`) usa todas as threads menos uma, para que o ambiente de trabalho
   continue a responder. Um limite escolhido pela pessoa (`CAP_THREADS` em `/etc/osyr/llama-threads.conf`) baixa ambos,
   e o perfil de bateria (`/run/osyr/llama-power.conf`) pode baixá-los enquanto está desligado da corrente.
4. **Processador ou placa gráfica.** `GPU=off` (a predefinição) passa `--device none`. Sem isso, o llama-server usaria
   qualquer placa que encontrasse, e numa pequena placa integrada isso pode ser mais lento do que o processador.
5. **Duas ranhuras.** O servidor do agente corre com `-np 2 --kv-unified`: a ranhura 0 é a do chat, a ranhura 1 é para
   todo o resto (olhar, diagnóstico, conselhos, testes de hardware), para que um pedido lateral não apague o prompt já
   lido do chat. Usa-se um lote de 512 tokens (`BATCH`) porque o llama-server só repara num pedido cancelado entre
   lotes; o comentário do script regista a medição por trás disso.
6. **Um modelo de chat estável.** `stable_template` em `gguf.py` reescreve uma linha do modelo de chat do Qwen, para que
   as respostas anteriores sejam sempre mostradas da mesma maneira. Sem isso, o início do prompt muda a cada mensagem
   e o modelo lê a conversa inteira outra vez.
7. **Prompt fixo guardado.** A parte fixa do prompt do chat (instruções e ferramentas) pode ser guardada em disco e
   restaurada, para que a primeira mensagem não espere que seja lida. O script só o permite quando o computador tem uma
   pessoa (`one_person`): o prompt guardado contém as notas de memória dessa pessoa e vive fora do seu home cifrado.
   Com mais pessoas, apaga os ficheiros guardados, não dá ao servidor uma pasta para guardar, e a guarda recusa tanto
   guardar como restaurar. Como os ficheiros se nomeiam, se guardam e se usam está em [[model-server#saved-prompts]].

Cada servidor recebe `--host <caminho do socket>` (um socket unix, não uma porta) e `--cache-ram 0`. O segundo desliga
a cache de prompts em memória do servidor, que é partilhada por todos os pedidos e deixaria reutilizar o prompt de uma
pessoa para outra. Antes de se ligar, `fresh_socket` remove um socket deixado por um servidor que não terminou
limpamente.

## A conta e a sandbox {#units}

A unidade systemd {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama.service}} executa o script como
`User=osyr-llama` com `DynamicUser=yes`: o systemd cria a conta enquanto o serviço corre e nenhum ficheiro dela existe
em disco. As outras unidades de modelos usam o mesmo nome, por isso são uma só conta, e essa conta é a única que pode
abrir os sockets dos servidores.

As definições da unidade tornam o servidor pequeno e cego:

- `RuntimeDirectory=osyr-llama` com modo `0700` é a pasta do socket, `/run/osyr-llama/llama.sock`. Só essa conta pode
  entrar.
- `RestrictAddressFamilies=AF_UNIX` e `IPAddressDeny=any`: o servidor não tem rede nenhuma.
- `ProtectSystem=strict` e `ProtectHome=tmpfs`: o sistema é só de leitura e `/home` está escondido. Só
  `/home/.osyr/models` (modelos descarregados) é mostrado, só de leitura (`BindReadOnlyPaths`).
- `DevicePolicy=closed` com `DeviceAllow=char-drm rw`: nenhum dispositivo exceto os nós de renderização das placas
  gráficas, caso `GPU=on`.
- `Nice=5` e `OOMScoreAdjust=500`: o agente e o ambiente de trabalho vêm primeiro, e se a memória acaba o kernel pára o
  modelo, não os seus ficheiros. O serviço reinicia sozinho (`Restart=on-failure`). Não é iniciado ao ligar (ver «O modelo do agente sob demanda»).

## A guarda: osyr-llama-guard {#guard}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-guard}} é um programa Python sem dependências além da
biblioteca padrão. Mais ninguém pode chegar ao llama-server, por isso todos os programas (o chat, os comandos `osyr`, o
indexador de documentos) ligam-se aos sockets da guarda em `/run/osyr-llama-guard/`. Esses sockets têm modo `0666`:
qualquer um pode ligar-se, a guarda decide o que pode fazer. O systemd cria-os e escuta neles
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.socket}}) e arranca a guarda na primeira ligação;
um programa que se liga antes de a guarda correr simplesmente espera por ela.

A guarda tem a sua própria sandbox ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.service}}): a
mesma conta, nenhuma chamada de sistema além das normais, `MemoryMax=512M`, sem capacidades. Lê pedidos de todos os
programas locais, por isso recebe o mínimo de poder possível.

O que faz a cada pedido (`Guard.route` e `Guard.take`, e `Server.handle` à volta deles):

1. **Descobre quem pede através do kernel.** Num socket unix lê `SO_PEERCRED` (`peer_uid_unix`): o kernel diz o número
   de utilizador do programa que se liga, e não pode ser falsificado. A antiga porta TCP `127.0.0.1:8083` ainda está
   aberta nesta versão para programas escritos antes da v0.60; aí a guarda encontra o dono da ligação em
   `/proc/net/tcp` (`peer_uid_tcp`), e recusa o root e os donos desconhecidos. A unidade do socket diz que esta porta
   desaparece na versão seguinte.
2. **Deixa passar só os caminhos que o OSYR usa.** As listas estão em `multiuser.py` (`GUARD_PATHS`,
   `GUARD_GET_PATHS`): `/completion`, `/v1/chat/completions`, `/tokenize`, `/props`, `/health`, `/slots`,
   `/apply-template`, `/v1/models`. Tudo o resto é recusado. Os caminhos com `%`, `//` ou `/.` também são recusados.
3. **Escolhe ela própria a ranhura.** O cliente só diz que tipo de pedido é, no cabeçalho `X-OSYR-Slot` (`chat` ou
   `side`; `slot_for` em `multiuser.py`). A guarda define `id_slot` e retira `id_slot`, `slot_id`, `n` e `n_cmpl` do
   pedido, para que um programa não possa chegar a outra ranhura.
4. **Apaga uma ranhura quando o seu utilizador muda.** Se a pessoa que usa a ranhura não é a que a usou por último, a
   guarda apaga a ranhura e envia o pedido com `cache_prompt` falso, para que o modelo leia desde o início. Nada do
   prompt de A é reutilizado para B, e o tempo de resposta de B não diz nada sobre o texto de A. Uma ranhura fica com o
   seu último utilizador durante `SLOT_HOLD_SECONDS` (10) depois de um pedido, para que pedidos minúsculos não a
   façam mudar o tempo todo.
5. **Esconde o texto das ranhuras.** `GET /slots` é respondido pela própria guarda só com `id` e `is_processing`
   (`slots_answer`).
6. **Limita o guardar.** Uma ranhura só pode ser guardada ou restaurada num computador de uma pessoa, só para um
   ficheiro com o nome do número de quem chama (`prefix-u<uid>-<hash>.bin` e, na v0.72.0, `head-u<uid>-<hash>.bin`; `slot_file_ok`), e só se quem chama usou a
   ranhura por último.
7. **Define limites.** `MAX_CONNECTIONS` é 64 e `MAX_PER_UID` é 16, para que uma pessoa não possa ocupar todas as
   ligações. Um pedido tem de chegar em `REQUEST_SECONDS` (60), um corpo pode ter no máximo `MAX_BODY` (48 MB), e um
   cliente que pára de ler durante `SEND_SECONDS` (30) é largado; a ligação ao llama-server é fechada, o que pára o
   trabalho no lote seguinte.
8. **Escreve uma linha no journal** por pedido: o número de utilizador, o método, o caminho e o resultado. Nunca o
   conteúdo. Os pedidos bem-sucedidos a `/health` e `/slots`, que os programas fazem muitas vezes, não são escritos
   (`QUIET`).

:::why
A guarda existe porque o ponto fraco não é o modelo mas o servidor web que vem com ele, que não foi feito para
distinguir pessoas. Tornar o llama-server privado e pôr à frente um pequeno programa estrito mantém a regra em código
que o OSYR possui: o kernel diz quem pede, e a guarda decide. A guarda também continua a funcionar se o llama-server for
substituído por uma versão mais nova.
:::

Como os clientes chegam a ela: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/llamaclient.py}} dá aos programas o
URL `http://llama.osyr-guard`, um nome que nunca resolve. Um pequeno tratador do urllib (`GuardHandler`) envia qualquer
pedido para esse nome ao socket unix da guarda em vez da rede, por isso o código que constrói pedidos HTTP normais não
precisou de mudar. `urlopen(..., kind="chat")` acrescenta o cabeçalho da ranhura.

## O modelo do agente sob demanda {#on-demand}

O llama-server do agente **não é iniciado ao ligar**, e não tem um temporizador de inatividade próprio (o «para após 10 min de inatividade» de `llama.conf` fala do servidor de visão). Com um fornecedor externo escolhido, manteria carregado à toa um modelo de 2 GB. Três peças pequenas carregam-no quando algo precisa dele e soltam-no depois.

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-wake}} é um programa que só faz isto: responde a cada ligação com uma linha, `ready`, quando o llama-server responde a `/health`, e depois mantém a ligação. Funciona enquanto houver alguma ligação aberta e termina 600 segundos depois de a última se fechar (`Waker.idle`). Quem mantém a ligação e envia `R` antes de fechar diz que terminou, e se era o último, o programa termina passados pelo menos 60 segundos (`MIN_KEEP`), de modo que o modelo é iniciado no máximo uma vez por minuto, seja qual for a forma como os programas se ligam e largam. Uma conta pode manter no máximo 8 ligações (`MAX_PER_UID`, lida com `SO_PEERCRED`); a conta do próprio modelo, a guarda, está isenta. Se o programa está a terminar mesmo quando a guarda se liga, não responde nada: a guarda tenta mais uma vez e depois recusa o pedido com 503 em vez de o enviar a um modelo que está a parar.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-wake.socket}} escuta em `/run/osyr-llama-guard/wake.sock`. O seu serviço (`osyr-llama-wake.service`) tem `Wants=osyr-llama.service`, enquanto `osyr-llama.service` tem `StopWhenUnneeded=yes` e nenhuma secção `[Install]`: o modelo funciona exatamente enquanto funciona o programa de despertar.
- Quem se liga: a guarda (`--wake`, `wake_model`), uma vez por cada pedido que precisa do modelo, mantendo a ligação até o fim da resposta; e, com o modelo local como fornecedor escolhido, o chat (`hold_model` em `osyr-chat`) e a barra de estado (`model_hold` em `osyr-status`) através de `llamaclient.hold()`. A barra larga a ligação quando o fornecedor passa a ser externo, e o modelo para.

O que não o desperta: `GET /slots` e `GET /health` com o cabeçalho `X-OSYR-Poll` (`urlopen(..., poll=True)`, usado pela barra). Recebem 502 enquanto o modelo não está a funcionar e nunca mantêm uma ligação ao programa de despertar, por isso um programa que só olha para o modelo não o pode manter carregado. Desde a v0.73.0 o mesmo vale para listar os fornecedores: `osyr ai list` e `osyr ai status` só perguntam o nome ao modelo local quando é o fornecedor escolhido ou já está a funcionar, e o autoteste do diagnóstico também só olha (o comentário em `llama.conf` lista as exceções que o carregam de propósito: a entrega ao segundo modelo, a visão a pedido, `osyr ai advise` e o recurso quando o fornecedor de fora não pode ser alcançado). Uma tarefa que tem de ficar neste computador (ler um ecrã com o modelo local, `osyr ai advise`) simplesmente chama-o: a guarda desperta-o e 10 minutos depois da última utilização desaparece. `osyr ai local use` e o perfil de bateria só reiniciam o modelo se estiver a funcionar (`try-restart`; `power.llama_busy` devolve `None`), por isso um modelo parado não é iniciado por causa de uma alteração; lê as novas definições quando for carregado outra vez.

:::why
Os servidores de visão e de embeddings já paravam sozinhos, com a sua guarda à espera de inatividade. O modelo do agente não podia, porque a barra e o chat o consultam a toda a hora e a sua guarda está sempre lá. Separar «alguém o está a usar» (uma ligação mantida) de «alguém só o está a olhar» (uma sondagem) é o que lhe permite parar.
:::

## Os servidores de visão e de embeddings {#others}

Dois servidores mais pequenos só correm quando são precisos. Ambos seguem o mesmo padrão: um socket em
`/run/osyr-llama-guard/` em que o systemd escuta, um processo de guarda com um papel, e um servidor atrás num socket
privado. Quando não há ligações durante um tempo, a guarda sai e o servidor pára com ela (`StopWhenUnneeded=yes`),
libertando a memória.

| | Visão | Embeddings |
| --- | --- | --- |
| Usado por | `/look` e `osyr ai look`: o modelo lê uma captura de ecrã | a pesquisa de documentos (`osyr files search`) e o seu indexador |
| Arrancado por | `osyr-llama vision` | `osyr-llama embed` |
| Unidades | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision.service}}, o seu serviço proxy e o socket | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed.service}}, o seu serviço proxy e o socket |
| Modelo | o modelo do agente mais o seu projetor | o primeiro `.gguf` em `/usr/share/osyr/models/embed` |
| Papel da guarda | `--role vision`, sai após 600 s inativa | `--role embed`, sai após 300 s inativa |
| Caminhos permitidos | `/completion`, `/v1/chat/completions`, `/health`, `/props` | `/v1/embeddings`, `/embeddings`, `/embedding`, `/tokenize`, `/health` |
| Ranhuras | uma, contexto 8192 | nenhuma; quatro passagens de cada vez, 2 threads, nunca a placa gráfica |

O servidor de visão existe para que o servidor do agente possa ficar pequeno. Com `VISION=ondemand` (a predefinição) o
servidor do agente corre sem o projetor; o servidor de visão só o carrega quando `/look` é usado. Os dois partilham o
ficheiro do modelo na memória (é lido com `mmap`), por isso o segundo só acrescenta o projetor. O serviço de visão
espera que o servidor responda a `/health` antes de contar como arrancado (`ExecStartPost`), para que a guarda não
passe um pedido a um servidor que ainda está a carregar.

O servidor de embeddings transforma texto em vetores (listas de números que são próximos para textos de significado
semelhante), que é como a pesquisa de documentos encontra passagens. Corre com a prioridade mais baixa (`Nice=19`,
escalonamento ocioso), por isso indexar em segundo plano nunca atrasa a pessoa nem o agente, e tem uma longa espera de
arranque (300 s) porque num processador ocupado pode levar minutos a carregar. A sua guarda não apaga nem escolhe
ranhuras: não tem estado, e partilhá-lo é intencional.

## Escolher e descarregar um modelo: osyr ai local {#models}

A imagem leva um modelo pequeno. Um maior não cabe na partição do sistema, por isso os modelos descarregados vivem em
`/home/.osyr/models`, que também sobrevive às atualizações da imagem.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py}} é o comando `osyr ai local`:

| Comando | O que faz |
| --- | --- |
| `list` | o modelo da imagem (chamado `small`) e o que pode ser descarregado; `*` marca o que está em uso |
| `get <id>` | descarrega um modelo (só administrador) |
| `use <id>` | escreve `MODEL` e `MMPROJ` em `llama.conf` e reinicia o serviço (só administrador) |
| `remove <id>` | apaga um modelo descarregado que não esteja em uso |

A lista de modelos descarregáveis é a tabela `CATALOG`: hoje uma entrada, `large` (um modelo Qwen de 35 mil milhões de
parâmetros, cerca de 23 GB). Cada ficheiro tem o seu endereço, tamanho e `sha256`; o endereço está fixado numa revisão
para que o ficheiro não possa mudar debaixo da soma de verificação. `ram_gb` é a memória a partir da qual o modelo é
oferecido.

`get` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#get}}) verifica primeiro o espaço livre, depois pede
confirmação (um token `--confirm download-<id>`, para que o assistente não possa iniciar uma transferência de 23 GB
sem uma pessoa concordar). `fetch` descarrega para um ficheiro `.part`, retoma-o com um pedido `Range` se a ligação
cai (8 tentativas) e compara o `sha256` antes de mudar o nome do ficheiro. Uma soma errada apaga o ficheiro
(`MODEL_BAD_CHECKSUM`). `use` recusa um modelo que precisa de mais memória do que o computador tem, a não ser que se
dê `--force` (`MODEL_TOO_BIG`).

## Placa gráfica e conselhos {#gpu}

`osyr ai gpu on` (`gpu_set` em `models.py`) experimenta a placa gráfica e só a mantém se for mais rápida:

1. Lista as placas que o llama-server pode usar (`gpu_devices`, de `llama-server --list-devices`; AMD e Intel com
   Vulkan).
2. Toma a velocidade guardada do processador, ou mede-a.
3. Escreve `GPU=on`, reinicia o modelo e espera por ele (`wait_ready`).
4. Mede outra vez. Se a placa não é mais rápida para um pedido simples (`GPU_SLOWER`), ou o modelo não arranca, volta ao
   processador. `--keep` anula o primeiro caso.

Desde a v0.73.0 uma medição que apanha um modelo ainda a carregar não é tomada como uma falha da placa:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#measure_when_ready}} trata um 502, um 503 ou uma ligação recusada ou fechada como "ainda a carregar",
espera até o modelo responder a `/health` (até 300 segundos) e mede outra vez, três tentativas no total. `osyr ai gpu
off`, e o regresso ao processador, só esperam que o modelo volte a carregar quando estava a funcionar antes
(`is_loaded`), para que um modelo parado não seja iniciado sem necessidade; o `/gpu` do chat também espera antes da
pergunta seguinte ([[assistant#slash]]).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/advise.py}} é o `osyr ai advise`. `machine` lê a memória, as marcas
do processador (AVX2) e as placas. `measure` envia um pedido de cerca de 200 tokens através da guarda na ranhura
lateral e lê a velocidade de leitura e de escrita dos tempos do próprio llama-server. `request_seconds` transforma as
velocidades na espera por "um pedido simples" (350 tokens lidos, 100 escritos); até `FAST` (15 s) é confortável e
acima de `SLOW` (30 s) recomenda-se um modelo noutra máquina. A função `advise` é pura: recebe a máquina e a velocidade
e devolve as opções (o modelo pequeno, o grande, um modelo noutra máquina) e a recomendada; nada é alterado, a pessoa
escolhe. A velocidade medida é guardada no `ai-speed.json` da pessoa, e a leitura antecipada do chat
([[assistant]]) usa-a.

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-gpu-probe}} é outra coisa: pergunta se o **ecrã** tem um controlador 3D a
sério (o `osyr-session` chama-o antes de arrancar o [[glossary#sway|sway]], veja [[login-and-session]]), para que o sway
não acabe a desenhar no processador de que o modelo precisa. Não toca no servidor do modelo.

## Os prompts guardados {#saved-prompts}

Os ficheiros para onde aponta `--slot-save-path` são os estados guardados do prompt fixo do chat. Vivem em
`/var/cache/osyr-llama/slots`, na pasta de cache própria da conta do modelo, e só enquanto o computador tem uma pessoa.

- **Nomes.** `warmup.slot_name` faz `prefix-u<uid>-<16 hex>.bin`: o número da conta e depois um hash do ficheiro do modelo
  (nome e tamanho), da construção do llama.cpp e do prompt. Um modelo novo, uma construção nova ou um prompt alterado dá um
  nome novo, por isso nunca se carrega um estado antigo para outra coisa. O llama-server aceita um nome de ficheiro simples
  numa só pasta, por isso o número vai no nome, não numa pasta. Na v0.72.0 existe um
  segundo tipo, `head-u<uid>-<hash>.bin`, o início do prompt antes da primeira ferramenta de aplicação; o lado do chat está
  em [[assistant#saved-states]].
- **O que se mantém.** A cada arranque, o `osyr-llama` lista os ficheiros `.bin`, os mais recentes primeiro, e remove todos
  menos os 3 mais recentes de cada grupo (o grupo é o nome sem o hash: `prefix-u<uid>`, `head-u<uid>` e `prefix` para os
  nomes antigos sem número). Os prompts inteiros e as cabeças contam-se à parte, por isso uma inundação de um nunca expulsa
  o outro.
- **Quem pode pedir.** A guarda só aceita um `save` ou `restore` para um nome que `multiuser.slot_file_ok` diga ser de
  quem chama: `SLOT_FILE_RE` permite `prefix` ou `head`, depois `-u<uid>-`, 16 dígitos hexadecimais e `.bin`.
- **As atualizações levam-no.** Um sistema novo começaria sem prompt guardado, e lê-lo pode levar minutos num portátil
  lento. `image.carry_llama_slot` copia o prefixo mais recente e depois, só se o prefixo foi, a cabeça mais recente para a
  ranhura nova ([[updates#migrate]]).

:::note
**O patch** (v0.72.0). O llama-server mantém *pontos de controlo do contexto*
para uma ranhura: cópias da sua memória no fim de prompts anteriores. Tal como vinha, mantinha-os quando o prompt da ranhura
era substituído por `/slots/N?action=restore`, por um restauro que falhou (a ranhura fica vazia) ou por um apagamento. Um
pedido posterior cujos tokens coincidissem com o novo prompt para lá de um ponto de controlo antigo podia então carregar a
memória da sequência que a ranhura tinha antes. O patch
{{dir:board/osyr/patches/llama-cpp}} (`0001-server-checkpoints-cleared-with-prompt.patch`, três linhas acrescentadas
`prompt.checkpoints.clear()` em `tools/server/server-context.cpp`) faz os pontos de controlo irem com o prompt. O `external.mk`
aplica-o depois de a fonte ser desempacotada (`LLAMA_CPP_POST_PATCH_HOOKS`, [[build-and-image#externalmk]]). O chat restaura
prompts guardados para a sua ranhura a toda a hora, por isso precisa disto.
:::

## O que isto protege, e o que não protege {#limits}

- Impede que os prompts de uma pessoa cheguem a outra: através do dono da ranhura e do apagar, do socket privado, do
  texto escondido de `/slots` e dos nomes dos prompts guardados por pessoa.
- Não esconde que o modelo está ocupado: `is_processing` é mostrado, e o pedido de outra pessoa espera pela ranhura.
- Até a porta antiga desaparecer, qualquer programa ainda pode ligar-se a `127.0.0.1:8083`; a guarda ainda o distingue
  pelo número de utilizador, mas é uma porta mais fraca do que o socket unix.
