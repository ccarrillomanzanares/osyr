---
id: the-box
title: A caixa: programas que não estão no OSYR
short: A caixa
summary: Porque o sistema não tem gestor de pacotes, e como o osyr box mantém um contentor Debian por pessoa para tudo o resto, e como o osyr app abre programas e escreve neles.
commit: c938481d
---

## Porque existe esta peça {#why}

O sistema do OSYR é **substituído por inteiro** por uma atualização ([[updates]]): os ficheiros do sistema em
funcionamento são uma imagem, não algo que uma pessoa edite um pacote de cada vez. Por isso o OSYR não tem gestor de
pacotes (nem `apt`, nem `dnf`). O [[glossary#buildroot|Buildroot]], a ferramenta que constrói a imagem
([[build-and-image]]), nem sequer faz pacotes binários.

As pessoas continuam a querer mais programas: um leitor de vídeo, uma ferramenta de desenho, um módulo Python para um
script. A resposta do OSYR é **a caixa**: um contentor com Debian stable lá dentro, onde os programas se instalam com o
gestor de pacotes do próprio Debian. Um **contentor** é um conjunto de processos que veem a sua própria cópia dos
ficheiros do sistema enquanto partilham o kernel do computador. O programa que o executa é o **podman**, que trabalha
como a pessoa, sem root.

Há uma caixa por pessoa. É feita da primeira vez que algo é instalado. Vive na pasta da própria pessoa
(`~/.local/share/containers`), por isso uma atualização do sistema não lhe toca. O `box.py` não faz nada sobre cifra
por si: num disco instalado, a caixa está simplesmente dentro da pasta pessoal cifrada da pessoa
([[people-and-homes]]); na pen USB, cuja pasta pessoal não é cifrada, a caixa também não.

:::why
A caixa mantém primeiro o sistema limpo. Um programa na caixa corre como a pessoa, vê os ficheiros da pessoa, mostra
janelas e toca som, e pode ler e alterar os documentos (o cabeçalho do próprio ficheiro di-lo). O que *não* vê são as
pastas que guardam chaves e palavras-passe, o estado do próprio OSYR e os sockets da própria sessão, com os quais podia
agir fora da caixa, como a secção seguinte mostra.
:::

Três ficheiros fazem a peça:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}: a própria caixa, e `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}: `osyr app list|run|stop`, abrir programas (também os do
  próprio OSYR).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}}: `osyr app type` e `osyr app key`, o teclado de um
  programa aberto.

Os três são comandos do único programa `osyr` ([[osyr-cli]]) e respondem com a mesma forma de resultado.

## O que a caixa vê e não vê {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} constrói a caixa com um `podman create`;
o que ela vê é a lista de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view_args}}:

- a pasta pessoal da pessoa, no mesmo caminho (`-v $HOME:$HOME`);
- em vez da pasta de execução da sessão (`$XDG_RUNTIME_DIR`), **uma pasta própria** (`VIEW`, secção seguinte);
- `/etc/localtime`, só de leitura; `/dev/dri` (gráficos) se existir; e a pasta dos sockets X11 (`X11_DIR`,
  `/tmp/.X11-unix`) para que os programas que só falam X11 possam chegar ao Xwayland da sessão.

**Escondida** dela está a lista `HIDDEN` em `box.py`, que vem de `HIDDEN_DIRS` em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}: `.ssh`, `.gnupg`, `.password-store`, os chaveiros, as
definições, conversas e registos do OSYR, os registos do Falken, o armazenamento da própria caixa, as definições do próprio podman (`~/.config/containers`) e as pastas onde o navegador encontra programas para executar ou carregar (`BROWSER_CODE_DIRS`: `~/.mozilla/native-messaging-hosts` e as suas parentes, [[the-box#other-browser]]). Cada uma é coberta
por uma pasta vazia em memória (`COVER`, um pequeno `tmpfs` montado com `notmpcopyup`, para que o que está por baixo
não seja copiado para dentro). `~/osyr-keys`, pasta de chaves para o shell e as ferramentas de ficheiros, é a única que a caixa não cobre.

Dois pormenores fazem a cobertura aguentar:

1. Cada pasta escondida é **feita antes da caixa**, privada, para que uma pasta que apareça mais tarde também fique
   coberta.
2. Cada pasta *acima* de uma escondida (`~/.config` acima de `~/.config/osyr`) é montada sobre si própria
   (`folders_above_hidden`), porque um ponto de montagem não pode ser renomeado. Sem isto, um programa podia renomear
   `~/.config` e fazer um novo `.config/osyr` que o assistente passaria então a ler.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} recusa (`BOX_BAD_FOLDER`) quando uma destas
pastas é uma ligação, um ficheiro ou não é da pessoa: o motor poria a cobertura onde a ligação aponta e deixaria o nome
verdadeiro livre.

:::note
As variáveis da caixa são construídas do zero (`env_args`; o `podman exec` não passa nenhuma de quem chama): o ecrã, o
servidor de som, a língua. Não há `SWAYSOCK` nem socket de agente; o bus da sessão é desligado pelo nome
(`DBUS_SESSION_BUS_ADDRESS=disabled:`), por isso os avisos de ambiente de trabalho dos programas da caixa não aparecem;
`WAYLAND_DISPLAY` só é definido quando o socket em sandbox existe; o git na caixa guarda as suas definições em
`~/.config/osyr-box/gitconfig` (`GIT_CONFIG_GLOBAL`). A identidade lá dentro é a do utilizador (`--userns=keep-id`).
:::

### A pasta da sessão: uma lista de permitidos {#view}

A pasta de execução da sessão contém o bus da sessão, o socket do gestor de utilizador, o socket de controlo do sway, os
sockets do PipeWire e os ficheiros do próprio OSYR (a caixa de entrada da voz entre eles). Um programa que lhes chegasse
podia arrancar programas fora da caixa. Por isso, desde o layout 4, a caixa recebe `$XDG_RUNTIME_DIR/osyr-box`,
montada onde está a pasta da sessão, e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view}} põe nela só duas
coisas de cada vez que a caixa arranca (depois de a esvaziar):

- `pulse/native`, uma ligação rígida ao socket do servidor de som **próprio** da caixa (abaixo), nunca ao da sessão;
- `wayland-0`, uma ligação rígida a um socket Wayland que o sway trata como **em sandbox**.

Nada do que apareça depois na pasta da sessão é visto da caixa. O `box.py` só toca nesta pasta através de pastas abertas
sem seguir ligações, porque os programas da caixa podem escrever lá.

O socket em sandbox é feito por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wlsec.py#sandboxed_socket}}, umas
linhas de Python que falam diretamente o protocolo Wayland: pedem ao sway, através do protocolo
`wp_security_context_manager_v1`, um socket de escuta cujos clientes ficam marcados como em sandbox (motor
`org.osyr.box`, id da aplicação `osyr-box`). O sway esconde então a esses programas os protocolos privilegiados: escrever
ou apontar pela pessoa, copiar o ecrã, ler a área de transferência sem ter o foco, a lista de todas as janelas, painéis
por cima de tudo, o ecrã de bloqueio. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#wayland_listener}} faz um
destes sockets por sway (pelo id do processo do sway), na pasta do próprio OSYR, e reutiliza-o. Quando o sway recusa, a
caixa fica sem socket Wayland e os seus programas recorrem ao X11.

### O som: um servidor próprio {#sound}

O socket PulseAudio da sessão (servido pelo `pipewire-pulse`) carrega qualquer módulo que um cliente peça, e um módulo
corre fora da caixa. Por isso o `pulse/native` da caixa é o socket de
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-pulse.service}}, uma unidade de utilizador que o `box.py`
arranca quando é preciso (nunca ativada). Não carrega nenhum módulo que um cliente peça
(`pulse.allow-module-loading = false`), lê só as definições da imagem (`PIPEWIRE_CONFIG_DIR=/usr/share/pipewire`) e toca
no mesmo grafo de som. Quando não consegue arrancar, a caixa fica sem som, nunca com o socket da sessão.

Uma constante, `MICROPHONE` em `box.py` (`False` desde a v0.71.0, decisão do proprietário: os programas da caixa reproduzem som mas não podem gravar; nenhum comando o liga: o que abre o microfone é uma permissão para um programa, mais abaixo), escolhe o seu ficheiro de definições:
{{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse-mic.conf}} (som de saída e de entrada) ou
{{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse.conf}}, cujos clientes chegam com o acesso `osyr-box`;
o script do WirePlumber {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/scripts/client/osyr-box-access.lua}}
(carregado por {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/wireplumber.conf.d/50-osyr-box.conf}}) não lhes
dá então nenhum nó de captura. O próprio WirePlumber lê só as definições e os scripts da imagem
({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/wireplumber.service.d/osyr-config.conf}}), por isso um ficheiro
na pasta pessoal não pode devolver a captura. A escolha é escrita em `$XDG_RUNTIME_DIR/osyr/box-pulse.env`, que a caixa
não vê; quando esse ficheiro nomeia o outro (uma sessão iniciada com o interruptor ao contrário), o servidor é iniciado de novo.

*Novo na v0.72.0.* Um programa pode, ainda assim, receber o
microfone, através de um segundo servidor de som que não é o da caixa: ver "O terminal da pessoa, a câmara e o microfone"
([[the-box#terminal]]).

### Ficheiros que a sessão executa: só de leitura {#session-files}

Um programa da caixa escreve na pasta pessoal como a pessoa, e alguns ficheiros da pasta pessoal são executados depois
fora da caixa: pelo bash, o sway, o gestor de utilizador, o servidor de som, o git. Esses sítios estão listados em
`zones.py` (`SESSION_FILES`, `SESSION_DIRS`: `.bashrc`, `.profile`, `.config/sway`, `.config/systemd`,
`.config/autostart`, `.config/pipewire`, `.gitconfig` e mais) e `view_args` monta cada um sobre si próprio **só de
leitura** na caixa. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#session_places}} faz primeiro o que falta,
para que a montagem tenha onde ficar: vazio, exceto `.bash_profile` e `.inputrc`, feitos com o que o bash e o readline
leriam sem eles (`MADE_CONTENT`). Uma ligação lá pára a caixa com `BOX_BAD_FOLDER`. `~/.local/bin` e `~/.local/lib`
ficam graváveis de propósito: nada da sessão corre a partir deles.

### As definições do podman {#podman}

Sem ajuda, o podman também lê definições de `~/.config/containers`, onde um ficheiro podia dar ao contentor seguinte um
hook que corre fora dele ou montar nele qualquer pasta. Cada chamada ao podman do OSYR corre com
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#podman_env}}: `CONTAINERS_CONF`, `CONTAINERS_STORAGE_CONF` e
`REGISTRY_AUTH_FILE` apontam para os ficheiros da imagem em
{{dir:board/osyr/rootfs-overlay/usr/share/containers/osyr}}, e as variáveis que levariam o podman a outro sítio são
largadas (`PODMAN_ENV_DROP`). O que as variáveis não conseguem fechar fecha-se escondendo `~/.config/containers` da
caixa. O {{file:board/osyr/rootfs-overlay/usr/share/containers/osyr/containers.conf}} fixado diz também à rede da caixa
(pasta) para não mapear o endereço do próprio computador para dentro da caixa (`--map-guest-addr none`). Uma pasta que lá
não esteja vazia fica anotada uma vez por arranque no registo (`BOX_PODMAN_CONFIG_IGNORED`).

### O número da disposição {#layout}

O que a caixa esconde pode mudar entre versões do OSYR. A caixa leva uma etiqueta, `osyr.box.layout`, e `box.py` tem
`LAYOUT` (agora 4: o layout 3 acrescentou as pastas do navegador, o layout 4 a pasta de execução própria da caixa
e os ficheiros da sessão só de leitura). Uma montagem não pode ser acrescentada a uma caixa que existe, por isso, quando a etiqueta é
inferior a `LAYOUT`, o comando seguinte que usa a caixa faz-a outra vez com
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#remake}}, mantendo os seus programas (`ensure`). Uma caixa a
que só falta a pasta X11 não é refeita sozinha: `osyr box status` e `osyr app run` apontam para `osyr box upgrade`, que
a refaz à mão.

Uma caixa recebe o seu lugar quando a memória acaba no momento em que é feita (`--oom-score-adj=700`, [[login-and-session#memory]]). O layout 3 chegou na mesma versão, por isso uma caixa mais antiga refeita sozinha também recebe esse lugar. Uma caixa de layout 3 feita sem ele (só de uma compilação entre as duas alterações) nunca é refeita em silêncio: `memory_place` lê o valor com `podman inspect`, e o arranque da caixa e `osyr box status` dizem que `osyr box upgrade` a refaz.

## Refazer a caixa, com segurança {#remake}

`remake` é a parte cuidadosa de `box.py`:

1. Olha primeiro para tudo o que pode recusar (uma caixa antiga que sobrou, `BOX_UPGRADE_LEFTOVER`; as pastas; o
   espaço livre, cerca do tamanho da caixa mais `MIN_FREE_MB`) para que nada seja parado por uma refeitura que não pode
   acabar bem.
2. Pára a caixa e guarda-a como imagem (`podman commit`, nome `KEEP_IMAGE`).
3. Constrói a caixa nova a partir dessa imagem com outro nome (`NEW`, `osyr-box-new`) e arranca-a.
4. Só então os nomes mudam: a caixa antiga passa a `OLD`, a nova toma o nome, a antiga é apagada.

Se algo a parar (um erro, Ctrl+C, o limite de tempo do chat), a caixa antiga é posta de volta sob o seu nome. Um comando
que morre sem ter oportunidade de o fazer é arrumado depois pelo seguinte
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#settle}} e `tidy`), para que ninguém ouça "sem caixa" enquanto
os programas estão numa sobra. Um ficheiro de bloqueio (`remake.lock`, `remake_lock`) permite uma refeitura de cada vez;
outro comando recebe `BOX_BUSY`. Uma refeitura é recusada, sem parar nada, enquanto um programa da caixa corre
(`BOX_PROGRAMS_OPEN`, que os nomeia) ou tem a câmara (`BOX_CAMERA_IN_USE`) ou o microfone (`BOX_MICROPHONE_IN_USE`, v0.72.0). `osyr box upgrade` fá-lo à mão.

## Os comandos de `osyr box` {#box-commands}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#register}} lista-os:

| Comando | O que faz |
| --- | --- |
| `osyr box status` | se a caixa existe e corre, o que está instalado, espaço livre |
| `osyr box install NAME...` | faz a caixa se for preciso, depois `apt-get install` lá dentro |
| `osyr box remove NAME...` | `apt-get remove --autoremove`; só o que foi instalado através de `install` |
| `osyr box search WORDS...` | `apt-cache search`, pacotes de bibliotecas e `-dev` ordenados em último |
| `osyr box list` | os programas pedidos, e as aplicações encontradas na caixa |
| `osyr box run COMMAND...` | executa um comando na caixa (limite de tempo predefinido 120 s, `--timeout`) |
| `osyr box shell [FOLDER]` | um terminal dentro da caixa, só para a pessoa (secção seguinte) |
| `osyr box term PROGRAM...` | um programa da caixa com um terminal, só para a pessoa; `--camera` dá-lhe a câmara, `--microphone` o microfone (v0.72.0); `--camera --microphone` os dois num contentor (são precisas as duas permissões) |
| `osyr box camera [allow\|forget PROGRAM [FILE]]` | que programas da caixa podem usar a câmara, só para a pessoa |
| `osyr box microphone [allow\|forget PROGRAM [FILE]]` | que programas da caixa podem usar o microfone, só para a pessoa (v0.72.0) |
| `osyr box repair-home PATH...` | ficheiros da pasta pessoal que um programa da caixa deu a outro dono, outra vez da pessoa |
| `osyr box update` | `apt-get upgrade` na caixa; a sua sugestão diz que isto não é a atualização do OSYR |
| `osyr box upgrade` | refaz uma caixa mais antiga, mantendo os seus programas |
| `osyr box convert FILE --to FORMAT` | converte um documento com o LibreOffice (secção seguinte) |
| `osyr box reset` | apaga a caixa e os seus programas, nunca os ficheiros da pessoa; pergunta primeiro |

Alguns pormenores que vale a pena conhecer:

- **Os nomes são argumentos, nunca texto de shell.** O nome de um programa tem de coincidir por inteiro com `PACKAGE`
  (letras minúsculas, dígitos, `+`, `.`, `-`) e uma palavra de pesquisa com `SEARCH_WORD`; `check_names` recusa os
  outros com `BOX_BAD_NAME`. São entregues um a um ao `apt-get` através de `root(...)`. Dentro da caixa, a única linha
  de shell que resta é um ciclo fixo sem nenhuma palavra de fora (`refresh_apps`).
- **O "root" na caixa não é o root do computador.** `root()` executa `podman exec --user 0`, um administrador só dentro
  do contentor.
- **As listas de pacotes** são descarregadas de novo quando têm mais de um dia (`LISTS_MAX_AGE`); nada é instalado com
  menos de `MIN_FREE_MB` (500 MB) livres.
- **O estado** está em `~/.local/share/osyr/box/`: `installed.json` (o que foi pedido, não as dependências),
  `apps.json` (as aplicações encontradas, veja abaixo), `lists`, `remake.lock`, e `run.out`/`run.err`.
- **Nomes que as pessoas dizem e que não são os do Debian.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#resolve}} corre antes de `apt-get`. Um nome que não é um pacote do Debian (`is_package`, um `apt-cache show`) mas está na tabela revista {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box_names.json}} (25 nomes, por exemplo `firefox` para `firefox-esr`, `python` para `python3`, `node` para `nodejs`) é substituído pelo pacote que a tabela dá. A caixa di-lo enquanto trabalha (`firefox: installing Debian's firefox-esr`), o resultado lista-o em `chosen` e `installed.json` guarda o nome do pacote. `well_known` volta a ler a tabela como dados: uma entrada cujo nome ou destino não seja um nome de pacote válido é descartada. Se o destino também não existir no Debian da caixa, a resposta é `BOX_NO_SUCH_PROGRAM` com `debian_name` e a nota da tabela (para `telegram`, que o Debian 13 não leva `telegram-desktop` e que a versão web funciona no navegador). Um nome que já é um pacote nunca é substituído.
- **Os erros levam uma sugestão para o modelo**: `install` de um nome desconhecido devolve `BOX_NO_SUCH_PROGRAM`. O seu texto lista até cinco nomes próximos (`similar`, com `apt-cache search --names-only` para o nome e depois as suas duas partes mais longas, com as bibliotecas, os `-dev` e semelhantes no fim; também em `data.similar`) e diz para usar "osyr box search"; um módulo Python em falta em `run` sugere `python3-<nome>` (não há `pip` neste caminho).
- **`box run` e janelas.** Executa o comando com ficheiros para a saída, não pipes, e enquanto corre vigia as janelas do
  [[glossary#sway|sway]] ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#new_windows}}). Se aparece uma
  janela da caixa, o comando é deixado a correr num espaço de trabalho próprio e o resultado diz `running`; caso
  contrário espera pelo fim. A saída dada ao modelo é cortada em `OUT_MAX`.
- **Os comandos de leitura nunca criam a caixa.** `search` sem caixa diz `BOX_NOT_CREATED` e diz como instalar.

### O terminal da pessoa, a câmara e o microfone {#terminal}

`osyr box shell` e `osyr box term` abrem a caixa no terminal da própria pessoa: o `shell` executa o bash com o prompt
`(box)` e as teclas de anular e refazer do OSYR (Ctrl+Z, Ctrl+Y, [[desktop#editkeys]]; o `shell_rc` envia o texto delas junto, porque a caixa não vê o ficheiro), o `term` executa um programa (por exemplo uma ferramenta de linha de comandos que quer um terminal). Ambos usam
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#terminal_session}} (`podman exec -it`, numa pasta dentro da
pasta pessoal) e ambos são **recusados ao assistente**: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#person_only}}
responde `USER_ONLY` quando a entrada não é um terminal ou a variável do chat `OSYR_CHAT_SESSION` está definida.

A própria caixa nunca tem a câmara. A pessoa pode dá-la a **um programa**: `osyr box camera allow PROGRAM` regista o
ficheiro para onde ele resolve dentro da caixa (para um interpretador como o `python3`, o ficheiro do script, nunca o
interpretador sozinho) em `camera.json`, um ficheiro que a caixa não vê; `osyr box term --camera PROGRAM` arranca-o então.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} executa-o num segundo contentor, de vida
curta (`osyr-box-camera`), sobre os ficheiros da própria caixa, só de leitura, sem rede, com a pasta pessoal só de
leitura exceto a pasta em que foi arrancado (`camera_writable`), uma pasta de execução própria e apenas a câmara
escolhida, como `/dev/video0`. Um de cada vez (um bloqueio). Um aviso de ambiente de trabalho diz quando começa e
termina, a barra mostra `● CAM`, e o `camera.log` recebe uma linha nos dois extremos. Quando o programa terminou, o
`box.py` procura qualquer processo da pessoa que ainda tenha a câmara aberta (`camera.holders`, pelo próprio
dispositivo) e di-lo num aviso que fica (`BOX_CAMERA_STILL_IN_USE`).

**O microfone, da mesma forma** (*novo na v0.72.0*). O servidor de som da própria caixa
não pode gravar (`MICROPHONE = False`) e não distingue os programas dos seus clientes, por isso uma permissão "para um
programa" não se podia manter dentro da caixa. Assim, a permissão é para um programa arrancado à parte.
`osyr box microphone allow PROGRAM` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_allow}}) escreve o
programa, ou para um interpretador o ficheiro do script, em `microphone.json` (0600, escondido da caixa); `forget` retira-o,
e `osyr box microphone` sozinho lista-os. Ambos são só da pessoa
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#microphone_refused}}: `USER_ONLY` para o assistente ou sem
terminal, e o chat recusa o comando antes de correr). `osyr box term --microphone PROGRAM` chama então
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_session}}. Constrói o tipo de contentor da câmara
(`osyr-box-mic`: os ficheiros da caixa só de leitura, sem rede, a pasta pessoal só de leitura exceto a pasta em que foi
arrancado, um de cada vez por um bloqueio, sem câmara) com uma vista própria da
pasta da sessão (`VIEW_MIC`, feita por `camera_view(..., mic=True)`). O `pulse/native` da vista é o socket de
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-mic-pulse.service}}, um segundo servidor de som iniciado para
a execução e parado quando o programa termina. As suas definições
({{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-mic-pulse.conf}}) não carregam nenhum módulo que um cliente
peça e fazem os seus clientes chegar com o acesso `osyr-box-mic`; o script do WirePlumber `osyr-box-access.lua` dá-lhes os
microfones reais (um nó de captura de uma placa de som ou de um dispositivo Bluetooth) e esconde todos os outros nós de
captura, incluindo os virtuais ou pouco claros. Esse socket é ligado à vista desse único contentor e a mais nenhum lado, por
isso os programas da caixa nunca têm caminho até ele. Um aviso diz quando o microfone é dado e quando volta, o
`microphone.log` recebe uma linha em cada extremo (programa e horas, nunca o que se ouviu), e o `osyr box status` diz quem
o pode ter e se está em uso. Não aparece na barra (`● TALK` e `● REC` são as gravações do próprio OSYR). Não impede o
programa de gravar o que os altifalantes tocam, como já pode qualquer programa da caixa, nem de passar o que ouviu através
da pasta em que pode escrever. Uma refeitura, `reset` ou uma atualização da caixa é recusada enquanto corre (`BOX_MICROPHONE_IN_USE`).

**Os dois juntos.** Um programa que precisa da câmara e do microfone, como uma videochamada, recebe ambos com `osyr box term --camera --microphone PROGRAM`. Até à v0.72.0 isto era recusado com `USAGE`; agora chama {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} com `with_mic=True`. O programa precisa das **duas** permissões, cada uma da sua própria lista: sem a da câmara a resposta é `BOX_CAMERA_NOT_ALLOWED`, sem a do microfone `BOX_MICROPHONE_NOT_ALLOWED`, cada uma com o comando que a permite. Os dois bloqueios têm de estar livres (`BOX_CAMERA_IN_USE`, `BOX_MICROPHONE_IN_USE`), por isso nada arranca a não ser que ambos estejam. É um único contentor (`osyr-box-camera`, o da câmara) que recebe o nó da câmara e a vista do servidor de som próprio do microfone (`VIEW_MIC`). Cada permissão mantém o seu próprio aviso, linha de registo (`camera.log`, `microphone.log`) e rasto, e quando o programa termina o servidor de som do microfone é parado e as duas marcas são retiradas. Se a vista do microfone não puder ser criada, o servidor é parado e a recusa é registada.

Um programa executado como administrador da caixa pode dar ficheiros da pasta pessoal a outro dono, de modo que a pessoa
já não os consegue abrir; `osyr box repair-home` devolve-os (`podman unshare chown`), só dentro da pasta pessoal e nunca
o armazenamento da própria caixa.

O próprio terminal está preparado contra o que um programa lá dentro pode pedir-lhe:
{{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} desliga o OSC 52 (ler ou preencher a área de transferência) e
faz com que os avisos do próprio terminal não mostrem nada.

### Converter documentos {#convert}

Os programas de escritório do Falken ([[falken-apps]]) precisam de cópias em PDF, Word e Excel. `osyr box convert` faz
isso com o LibreOffice, mas **não na caixa da pessoa**: a caixa vê o home inteiro. Cada conversão corre num contentor
descartável feito a partir de uma imagem `CONVERT_IMAGE` (feita uma vez, cerca de 300 MB, só depois de
`osyr box convert --install`). Esse contentor não tem rede, tem um sistema só de leitura, nenhuma capacidade, 2 GB de
memória, 256 processos, um limite de tempo (`CONVERT_TIMEOUT`, 60 s), e o LibreOffice corre com macros desligadas
(`CONVERT_PROFILE`). Só vê uma **cópia** do único ficheiro e uma pasta de resultado vazia. O resultado só é copiado
para fora se existir e não passar de `CONVERT_MAX_OUT` (200 MB); a entrada não pode exceder `CONVERT_MAX_IN` (100 MB).
`convert_path` mantém ambos os caminhos dentro do home e fora de sítios escondidos, de início de sessão e do sistema, e
um ficheiro existente nunca é sobrescrito (`CONVERT_EXISTS`).

## Abrir programas: `osyr app` {#app}

O assistente não devia ter de saber onde vive um programa. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}
trata duas origens por igual:

- os programas do próprio sistema, dos ficheiros `.desktop` em `/usr/share/applications` (`system_apps`; o terminal
  `foot` fica de fora porque o assistente vive num);
- os programas da caixa, lidos dos ficheiros `.desktop` dentro da caixa e guardados em `apps.json`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#refresh_apps}}).

Um ficheiro `.desktop` é o ficheiro de texto padrão que diz como arrancar um programa (`Exec=`), o seu nome e se está
escondido; `parse_desktop` e `app_entry` lêem-no. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#find}}
resolve o que a pessoa diz: por id, depois por nome, depois por programa, depois por palavras contidas; se várias
coincidem responde `APP_SEVERAL` e pergunta qual.

| Comando | O que faz |
| --- | --- |
| `osyr app list` | primeiro as aplicações Falken incorporadas, depois o navegador e os outros programas do sistema e da caixa, com `running` |
| `osyr app run NAME [FILE...] [--desktop N]` | abre-o numa área de trabalho própria, ou na indicada (`--desktop` é da v0.72.0). Um nome de duas palavras sem aspas (`osyr app run OSYR Browser`) é juntado de novo num só nome (`name_in_words`) |
| `osyr app move APP DESKTOP` | move as suas janelas para uma área de trabalho (v0.72.0) |
| `osyr app where [APP]` | diz em que área de trabalho e ecrã estão as suas janelas; sem nome, todas as áreas de trabalho (v0.72.0) |
| `osyr app stop NAME [--force]` | fecha as suas janelas como o botão da própria janela faria; `--force` termina os processos |

`run` escolhe o primeiro espaço de trabalho livre do sway a partir do terceiro (`FIRST_WORKSPACE`; o segundo é o do
navegador) e vai para lá; Super+1 volta ao assistente (`HOME_WORKSPACE`). Um programa da caixa é arrancado com
`podman exec`. Um programa que falha dentro de `--wait` segundos (3) é comunicado com o seu erro, e a pessoa é levada de volta ao espaço de trabalho em que estava (`back_to`; antes, sempre ao
do assistente); um que só conhece X11
e não encontra ecrã recebe `APP_NEEDS_X11` e uma sugestão, que diz para executar `osyr box upgrade` se a caixa é antiga
(`x11_hint`). `stop` fecha primeiro as janelas (para que o programa possa ainda pedir para guardar), e mata processos
só com `--force` ou quando não havia janela. Com o navegador, cujas janelas desaparecem antes de ele acabar de escrever o que traz de volta da próxima vez, `stop` espera até `ENDING_WAIT` (15 segundos) que ele termine. `builtin()` lista as aplicações Falken para que "que aplicações tens" não responda só com os programas da caixa. Na v0.72.0, `run` diz também onde está de facto a janela, tal como {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#await_windows}} a lê no sway (até `WINDOW_WAIT`, 4 segundos; `DESKTOP_WAIT`, 15, com `--desktop`): ver [[the-box#desktops]].

Um nome de várias palavras escrito sem aspas é uma armadilha para o analisador de comandos, que toma cada palavra depois da primeira por um ficheiro (a 22 de dezembro de 2026 `osyr app run Other browser` respondeu `APP_NO_SUCH_FILE`). Por isso `run` chama primeiro {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#name_in_words}}: se o primeiro «ficheiro» não é um endereço nem um ficheiro que exista, experimenta a primeira palavra junta às seguintes, da mais longa à mais curta, e quando as palavras juntas significam o navegador (`said_browser`) ou são exatamente o id ou o nome de uma aplicação, passam a ser a aplicação e o resto continua a ser os seus ficheiros. Se um ficheiro de facto falta, a pista agora di-lo e explica como dar o nome de um programa (o seu id de `osyr app list`, ou entre aspas).

## Onde estão as janelas e como movê-las {#desktops}

Na v0.72.0. Uma **área de trabalho** é aqui um dos espaços de trabalho do sway (Super+1 a Super+5; cada área de trabalho vive num ecrã, com o nome que lhe dá `osyr screen list`: `laptop`, `monitor`, `monitor 2`). Está **à vista** quando é a que um ecrã mostra. [[glossary#desk]] é o número que a pessoa diz. A razão deste código é uma falha real (22 dez 2026): uma pessoa pediu o navegador «na área de trabalho 2», o resultado não dizia nada sobre áreas de trabalho e o modelo respondeu que estava lá, falsamente, e mais duas vezes depois de ser corrigido. Desde então todo o resultado que abre um programa diz onde está a sua janela, lido do sway, nunca suposto.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py}} faz o trabalho para os comandos do chat, as aplicações Falken e as ferramentas do navegador:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#look}} lê uma vez a árvore, os espaços de trabalho e as saídas do sway numa `View`; lê apenas o id do contentor, o pid, o app id, a área de trabalho e o ecrã de uma janela, nunca o seu título. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#View.where}} dá `{"desktop", "screen", "desktop_shown"}` (uma janela no scratchpad do sway não está em nenhuma área de trabalho) e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#where_pid}} o lugar de um processo (de várias janelas, a olhada em último lugar, pela ordem de foco do sway, nunca simplesmente a primeira da árvore).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#target}} transforma o que foi dito numa área de trabalho: um número de 1 a `MAX_NUMBER` (5; uma que ainda não existe é criada, porque as teclas só vão até 5), o número ou nome de uma área de trabalho que existe, ou o nome de um ecrã (a área de trabalho que ele mostra). Tudo o resto é `APP_NO_DESKTOP`; um ecrã desligado di-lo.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#move}} envia os contentores para a área de trabalho e depois lê o sway outra vez até estarem todos lá, no máximo `VERIFY_WAIT` (1,5 s). O «sucesso» do sway nunca é acreditado (no portátil radeon do projeto disse-o para movimentos que não aconteceram): o resultado é `APP_MOVE_FAILED`, com onde estão de facto as janelas.

`osyr app move` e `osyr app where` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#move}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#where}}) recebem o que a pessoa nomeou: uma aplicação, `chat`, `front` (a janela da frente) ou `browser`. As palavras «para a área de trabalho número» antes do número, nas sete línguas, não fazem parte do nome (`split_move`). Os resultados trazem o lugar como campos de dados (`desktop`, `screen`, `desktop_shown` e `windows` quando estão em várias áreas de trabalho), `osyr app list` acrescenta `desktops` e `screens` a um programa aberto, e os resultados das ferramentas do navegador também os trazem ([[falken-apps#browser]]). Nada é lembrado: um programa movido fica lá durante a sessão e no arranque seguinte abre-se de novo numa área de trabalho própria. Os erros:

| Código | Quando |
| --- | --- |
| `APP_NO_SESSION` | não há sway a quem perguntar |
| `APP_NO_DESKTOP` | não é uma área de trabalho (ou é um ecrã desligado) |
| `APP_NOT_RUNNING` | o programa não tem janela |
| `APP_MOVE_FAILED` | o sway não pôs as janelas lá; o resultado diz onde estão |
| `APP_WINDOW_GONE` | a janela fechou-se enquanto era movida |
| `APP_FRONT_GONE`, `APP_FRONT_NONE` | a janela da frente já não está, ou não há nenhuma além do chat |
| `APP_OWN_WINDOW` | janela privada própria do OSYR (o cofre, uma pergunta): nunca é movida |

Há três decisões em `app.py` que convém conhecer:

- **O que significa «o navegador».** É sempre o OSYR Browser, tal como «Firefox» ([[the-box#other-browser-main]]): `run`, `move` e `where` usam este único significado. A sua janela pode ser movida para qualquer área de trabalho, como a de qualquer outro programa.
- **A janela da frente congelada.** `front` e `this window` significam a janela congelada quando o pedido começou, não o foco em direto, que entretanto pode ser a própria janela do chat. O chat dá a cada comando `osyr app` essa janela na variável de ambiente `OSYR_FRONT_WINDOW` (`FRONT_ENV`; [[voice-anywhere#front-env]]), e `front_window` volta a lê-la com `still_there`: a mesma janela, ou `APP_FRONT_GONE`. Ver [[glossary#front-window-freeze]].
- **Uma janela nova, não uma velha.** `run` anota as janelas do programa antes do arranque, para que só uma janela nova seja a que abriu. Um programa que ainda não tem janela responde `window_seen: false` e a dica «não o abras outra vez» (`not_seen`), nunca um lugar adivinhado. [[glossary#place]] é o nome destes campos.

## Escrever num programa: `osyr app type` e `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} deixa o assistente premir teclas num programa aberto.
Usa o `wtype`, o teclado virtual do Wayland. **Não tem rato nem vista da janela**; o cabeçalho di-lo.

Cada chamada passa por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}}:

1. `target` encontra a janela e **recusa** (`TYPE_REFUSED`) um terminal (escrever lá saltaria as verificações da shell,
   [[guards]]), uma janela Falken e o prompt flutuante (`osyr-ask`; a pessoa responde aí), uma janela de navegador (usam-se
   antes as ferramentas do navegador), uma janela enquanto a janela do cofre de palavras-passe está aberta, e uma janela
   cujo título parece uma palavra-passe ou um início de sessão (`SECRET`; só se conhece o título). O título de um
   navegador nunca é dito ao assistente (`told_title`): é uma página que o define.
2. **Pergunta à pessoa**, mostrando o que será escrito e onde. Num terminal pergunta sim/não; para o assistente devolve
   `CONFIRM_REQUIRED` com um token (um hash da aplicação e do texto), que uma segunda chamada passa como `--confirm`.
3. Dá o foco à janela e verifica que o sway lho deu mesmo; se outra janela o tomou, nada é escrito.
4. Executa o `wtype`, espera `LOOK_SECONDS` (1 s) para que a pessoa veja o resultado, e devolve o foco.
5. Lê o título outra vez e comunica uma janela de diálogo que as teclas abriram (`opened`).

Os limites vêm do ficheiro: no máximo `MAX_TEXT` (4000) caracteres por chamada, nenhum caracter de controlo além de
nova linha e tabulação, teclas só do conjunto permitido (`parse_keys`): letras, dígitos, F1 a F12 e as teclas com nome,
com ctrl, alt ou shift, nunca Super e nunca ctrl+alt juntos (esses atuam sobre a sessão).

:::note
A sugestão da resposta diz que escrever **não** é guardar: guardar é outra tecla premida. O assistente não consegue ver
a janela, por isso é-lhe dito para perguntar à pessoa o que está no ecrã. Como o assistente usa estas ferramentas está
em [[assistant]].
:::

## OSYR Browser: o navegador dentro da imagem {#other-browser}

O OSYR tem um só navegador, o **[[glossary#osyr-browser|OSYR Browser]]** («Navegador OSYR» no menu). É a compilação própria do OSYR do código-fonte do
Firefox ESR, a versão de suporte longo da Mozilla ([[build-and-image]] diz como é feita). Faz parte da imagem do sistema, em
`/usr/lib/osyr-browser`: uma cópia para todas as pessoas, propriedade de root, num sistema que ninguém edita. No computador não se
descarrega nada para o instalar ou atualizar, e não há um atualizador à parte: um navegador mais novo chega com uma imagem do OSYR
mais nova ([[updates]]). Uma atualização de código (`osyr update code`) não o traz.

Esta secção explica como é iniciado, como se vigia a sua idade e como é fechado. O que o assistente pode fazer nele, e a
extensão com que trabalha, estão em [[falken-apps]]. Alguns nomes de ficheiros ainda dizem «other browser» (`other_browser.py`,
`osyr-other-browser`, a pasta do perfil), do tempo em que o OSYR tinha um segundo.

**As suas definições** são o ficheiro de políticas
{{file:board/osyr/rootfs-overlay/etc/osyr-browser/policies/policies.json}}, que o navegador lê da imagem. Desliga
as atualizações feitas pelo próprio navegador, a telemetria, os estudos, as contas, o seu gestor de palavras-passe e os cartões
guardados, e as ferramentas de programação (`DisableDeveloperTools`). Além disso:

- instala o bloqueador de anúncios uBlock Origin (`ExtensionSettings`), que o próprio navegador vai buscar à loja da Mozilla;
  a política permite também instalar extensões dessa loja (`install_sources`); uma extensão tem de estar assinada;
- carrega o módulo do cofre de palavras-passe para os certificados pessoais (`SecurityDevices`, [[everyday-tools#passwords]]);
- desliga a alteração, pelo próprio navegador, do lugar dos seus processos para quando a memória acaba
  (`dom.ipc.processPriorityManager.enabled`, bloqueado), para que se mantenha o lugar que o OSYR lhe dá
  ([[login-and-session#memory]]).

A extensão do próprio OSYR não é nomeada ali: vem na pasta do próprio navegador, `browser/extensions/`, o único lugar
de onde a compilação aceita uma extensão sem assinatura. Dois valores predefinidos que uma política não pode fixar estão em
{{file:board/osyr/rootfs-overlay/etc/osyr-browser/defaults/pref/osyr.js}}; ambos dizem respeito a certificados.

**O lançador**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Super+Shift+B, ou
`osyr app run "OSYR Browser"`, porque tem um ficheiro `.desktop`,
{{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-browser.desktop}}), é a única forma de iniciar o navegador
da pessoa (o editor de diagramas corre uma cópia à parte com um perfil descartável, [[falken-apps#drawio]]): não há
nenhum
`osyr-browser` em `/usr/bin`. De cada vez, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}}:

1. verifica o programa ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}): a sua pasta,
   todas as pastas acima, os seus dois programas e o `application.ini` têm de ser de root, reais (não ligações) e sem que mais ninguém
   possa escrever neles. Senão, não é iniciado (`UNSAFE_INSTALL`); se a imagem não tiver navegador, um aviso di-lo (`NOT_INSTALLED`);
2. avisa quando a versão é antiga (mais abaixo);
3. cria o perfil da pessoa, privado, em `~/.local/share/falken/other-browser/profile`, com a cache ao lado. As
   ferramentas de ficheiros do assistente nunca veem essa pasta ([[guards]]);
4. recusa-se a iniciar enquanto uma das pastas onde o navegador encontraria programas para executar tiver alguma coisa
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}): o OSYR Browser não usa nada
   dali;
5. se já houver uma cópia a correr, trá-la para a frente. Senão, recusa um perfil usado pela última vez por uma versão principal mais nova
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_profile_version}}), porque um navegador mais
   antigo o poderia danificar, e inicia o programa com um ambiente limpo
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#clean_env}}) e `--no-remote`;
6. coloca a janela na área de trabalho 2, a do navegador (`place`, pelo identificador do processo).

Iniciado pelo assistente, não recebe nenhum endereço, mas as janelas e os separadores da última vez voltam na mesma se o
navegador estiver definido para os reabrir (é a predefinição):
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} recusa então um endereço.

**Quando é antigo.** A imagem traz `/usr/share/osyr/browser/release.json`, com a data em que a Mozilla assinou essa versão.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#condition}} dá o navegador como atrasado quando isso foi há
mais de `STALE_DAYS` (35) dias, ou quando não se consegue saber a data. A pessoa recebe então um aviso no início de sessão e cada
vez que o abre, e o `osyr sys status` tem uma linha. Nunca é recusado pela idade.

| Comando | O que faz |
| --- | --- |
| `osyr update browser status` | a sua versão e se é antiga |
| `osyr update browser notice` | o aviso no início de sessão (executado pela configuração do sway) |

As palavras antigas `osyr update other-browser` só respondem `COMMAND_MOVED`.

**Um só a colocar a sua janela.** Com `osyr app run "OSYR Browser" --desktop N`, o `app.py` passa a área de trabalho em
`OSYR_OTHER_BROWSER_DESKTOP` (`DESKTOP_ENV`) e o lançador é o **único a colocar** a sua janela
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#asked_desktop}} lê-a; o `place` move a janela
e depois volta a ler o sway para anotar onde está). O `run` espera pelo lançador (`LAUNCHER_WAIT`, 25 s) e só verifica
onde está a janela: nunca a move uma segunda vez. Uma cópia que já está a correr é apenas trazida para a frente, e
o resultado diz `already_open`; com `--desktop`, o `run` move então ele próprio as suas janelas. O `run` dá ao programa que inicia
um ambiente sem `OSYR_FRONT_WINDOW` nem (exceto para este lançador) `OSYR_OTHER_BROWSER_DESKTOP`. Se o
lançador não tiver terminado depois dessa espera e se tiver pedido uma área de trabalho, não se lê nenhum lugar, porque ainda pode mover a janela:
a resposta é a de janela não vista (`window_seen` falso, a pista nomeia `osyr app where`), nunca `APP_MOVE_FAILED`. O `place`
move todas as janelas do processo do lançador, não só a primeira; quando o navegador está a trazer de volta as janelas da última
vez, espera também pelas seguintes ([[the-box#other-browser-quit]]).

**Computadores que tinham a cópia descarregada.** Da v0.69.0 à v0.76.0 cada computador descarregava o Firefox da própria Mozilla para
`/home/.osyr/firefox`. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/oldfirefox.py}} remove essa pasta, e
mais nada, quando a versão do sistema em execução é a que foi mantida: até lá, um regresso à versão anterior ainda tem de
encontrar a sua cópia. É executado por {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}}, iniciada quando
o `osyr-boot-ok` termina ([[updates#trial]]). O perfil da pessoa continua a ser o mesmo; antes de um arranque o lançador tira
dele a cópia da extensão do OSYR que essas versões lá puseram
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#remove_old_extension}}).

### O que significa «o navegador», e como lhe chegam as ligações {#other-browser-main}

As pessoas e os modelos dizem «o navegador» ou «Firefox». Ambos significam o OSYR Browser:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_browser}} reconhece «o navegador» nas sete
línguas, o seu próprio nome, «outro navegador», Firefox, Mozilla, e Firefox ESR, em maiúsculas ou minúsculas. «Chrome» não é um deles: o OSYR não tem esse navegador. Uma palavra a mais
(«firefox beta») não é reconhecida, e o id ou o nome exato de um programa instalado tem prioridade, por isso
`osyr app run firefox-esr` abre o da caixa. A resposta diz então o que é («Firefox is OSYR Browser: it is
open on…»). O `osyr app list` põe-no antes dos outros programas, com esses nomes e o seu estado, instalado ou não seguro para
abrir (`other_browser_state`, que não muda nada). O `osyr box install firefox` ainda funciona, mas a sua pista diz que o OSYR
já o tem.

«Abre o navegador», Super+O, Super+T, uma ligação escolhida num terminal, `osyr browser open` e as ligações web de outros
programas vão todos para ele, iniciando-o se estiver fechado.

- **Ligações de outros programas.** {{file:board/osyr/rootfs-overlay/etc/xdg/mimeapps.list}} nomeia
  {{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-link.desktop}} como o programa para as ligações `http` e `https`;
  executa `osyr-other-browser --link ENDEREÇO`.
- **`--open ENDEREÇO`** é como chegam os pedidos da própria pessoa vindos do lado das ferramentas do navegador. Quando o
  navegador não pode ser iniciado, o lançador diz porquê e termina com 1, e quem chamou responde `BROWSER_NOT_OPEN`.
- **Uma cópia que já está a correr** é trazida para a frente e recebe o endereço como separador novo através da extensão
  do OSYR, porque o navegador é iniciado com `--no-remote`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#hand_over}}, [[falken-apps#person-open]]; espera até `HAND_WAIT`, 8
  segundos, pelo anfitrião da extensão). Se falhar, um aviso pede que se escreva o endereço na janela dele; o endereço nunca é
  posto na área de transferência. `--open` termina então com `NOT_HANDED` (4).
- **Um lançador de cada vez** procura uma cópia a correr e inicia uma
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#start_lock}}, um ficheiro de bloqueio na pasta de
  execução da sessão), senão duas ligações ao mesmo tempo iniciariam duas cópias sobre o mesmo perfil.
- **Endereços.** O lançador primeiro torna o endereço ASCII simples
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#ascii_url}}). O nome do anfitrião pode ter um
  sublinhado (nomes numa rede doméstica), e um `@` só é recusado antes do fim do anfitrião, não mais adiante no caminho ou na consulta.
- **O modo discreto** (a pessoa falou de outra janela) define `OSYR_OTHER_BROWSER_STAY`: o navegador é iniciado ou recebe o
  endereço sem levar a pessoa.

### Fechá-lo por ordem, para que as janelas voltem {#other-browser-quit}

*Novo na v0.75.0.* O OSYR Browser volta a abrir no arranque as janelas e separadores da última vez, a não ser que
a pessoa o desligue nas definições dele. Terminar a sessão ou desligar o computador estragava isso: todos os programas recebiam SIGTERM (o sinal que pede a um
programa que termine) no mesmo momento, e o Firefox ESR 153 morre logo com ele, sem anotar as janelas abertas. Quando as
suas janelas são fechadas uma a uma, ele termina sozinho e guarda-as todas. Por isso o OSYR fecha as janelas dele antes
de a sessão terminar, em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#quit_in_order}}:

1. procura a cópia em execução da própria pessoa (`_ours`: o processo dela, este perfil, o programa em `/usr/lib/osyr-browser`). Se não houver nenhuma, volta logo;
2. lê se as últimas janelas devem voltar (`reopens`: sim, a não ser que o `prefs.js` do perfil, que nunca escreve, diga
   outra coisa) e, se sim,
   mantém em memória a última gravação delas feita pelo próprio navegador (`recovery.jsonlz4`);
3. pede ao sway que feche todas as janelas desse processo e espera enquanto elas continuarem a fechar (se o sway já
   desapareceu, o OSYR Browser está a terminar sozinho e o SIGTERM só vem ao fim de 5 segundos, `NO_SCREEN`);
4. se nenhuma janela fechar durante 3 segundos (`STUCK`), geralmente porque uma página pergunta «sair desta página?»,
   envia SIGTERM, e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#put_back}} repõe a gravação do
   passo 2 no lugar de uma posterior que só tem as janelas que sobraram. O que mudou depois dessa gravação perde-se. No
   caso de uma pessoa que **não** reabre as janelas, pede uma segunda vez antes do SIGTERM, porque depois de um fim
   não limpo o OSYR Browser traria de volta janelas que ela escolheu não ver;
5. espera no máximo 15 segundos no total (`QUIT_WAIT`) e nunca envia SIGKILL. O registo recebe uma linha, só com
   códigos e contagens.

Três momentos chamam-no:

| Quando | Quem o chama |
| --- | --- |
| «Log out» (Terminar sessão) | o `osyr-logout`, antes de o sway terminar ([[login-and-session#logout]]) |
| o ambiente de trabalho terminou de outra forma | o `osyr-session`, antes de sair |
| o computador é desligado ou reiniciado, seja como for pedido | a unidade {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-other-browser-quit@.service}} |

A unidade corre como a pessoa, não como root, e faz o seu trabalho quando é **parada**
(`ExecStop=osyr-other-browser --quit`, `TimeoutStopSec=20`). O gestor de utilizador de cada pessoa que inicia sessão
traz uma consigo
({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-other-browser.conf}}). O resto é só uma ordem.
O systemd para as coisas na ordem inversa à do arranque, por isso a unidade arranca depois de
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-session-end.target}}, e cada sessão de início
({{file:board/osyr/rootfs-overlay/etc/systemd/system/session-.scope.d/osyr-session-end.conf}}) e cada consola de texto
vêm antes desse alvo. Num encerramento, o OSYR Browser é fechado primeiro, enquanto o sway ainda corre, e as sessões são
paradas depois.

**Juntar as janelas outra vez.** No arranque seguinte, o OSYR Browser abre cada janela na área de trabalho que a pessoa está
a ver nesse momento. O `launch` pergunta a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#restores}} antes de arrancar o navegador: vão voltar
janelas, por causa da definição ou porque o último fim não foi limpo? Se sim, o `place` continua depois da primeira
janela até não chegar nenhuma durante 4 segundos (`SETTLE`), no máximo 20 segundos no total, e leva cada uma, uma vez,
para a área de trabalho do navegador. Uma janela que a pessoa depois leve para outro lado fica lá.

Reabrir as janelas é um valor predefinido da compilação do OSYR, não uma política: a pessoa pode desligá-lo, e o OSYR
nunca escreve a definição. As outras janelas da
área de trabalho, as do próprio OSYR, têm a sua maneira de voltar ([[desktop#restore]]). Desde a v0.76.0, o `osyr ui restore` também arranca o navegador no início de sessão se estava aberto; um lançador arrancado pela reposição (`OSYR_OTHER_BROWSER_RESTORE`) sem endereço não mostra aviso nenhum.

## O que isto não faz {#limits}

- A caixa é uma comodidade, não um muro de segurança completo: um programa nela corre como a pessoa e pode alterar os
  seus documentos. Não chega ao bus da sessão, ao socket de controlo do sway nem ao servidor de som da sessão, mas pode
  abrir uma janela parecida com as do próprio OSYR (o sway não lhe desenha marca) e os programas X11 da caixa não estão
  isolados uns dos outros.
- O git executado fora da caixa numa pasta onde um programa da caixa podia escrever executa o que esse programa pôs em
  `.git/config` ou nos seus hooks; `docs/SECURITY.md`, secção 4, tem a lista completa do que a caixa pode e não pode
  fazer.
- `osyr app type` não consegue saber se uma janela pede um segredo a não ser pelo seu título.
- Os programas da caixa não são atualizados pela atualização do OSYR ([[updates]]); `osyr box update` fá-lo, e só
  quando pedido.
- Quando uma janela do navegador não fechou a tempo, as suas janelas voltam como estavam na última gravação do
  navegador, não no último segundo; e se ele não terminar nos 15 segundos, o OSYR não espera mais.
- Uma correção de segurança do navegador só chega a um computador com uma imagem nova do OSYR; até lá, há apenas o aviso sobre a idade.
- O assistente só lê uma página do navegador ou age nela com o sim da pessoa ([[falken-apps#grants]]).
