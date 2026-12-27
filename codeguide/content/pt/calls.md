---
id: calls
title: Chamadas: SIP, chamadas privadas, grupos e vídeo
short: Chamadas
summary: Chamadas SIP com o baresip, e chamadas privadas cifradas de ponta a ponta por link: as chaves em Python, o auxiliar de media em C++, o servidor de chamadas, o repetidor e o reenviador de grupo em Go.
commit: 8a9d9847
---

## Porque existe esta peça {#why}

O OSYR pode fazer dois tipos de chamada, e por dentro quase nada têm em comum.

- **As chamadas SIP** são chamadas telefónicas normais. O [[glossary#sip|SIP]] é o protocolo padrão dos operadores de
  telefone pela Internet. Acrescenta uma conta do seu operador, e o OSYR pode ligar para números de telefone e
  endereços `sip:` e receber chamadas. O trabalho é feito pelo **baresip**, um pequeno programa SIP.
- **As chamadas privadas** não precisam de número de telefone nem de conta. Liga a uma pessoa (ou a um grupo até oito)
  por um link ou por um "toque" (ring) no seu OSYR. A voz é **cifrada de ponta a ponta**: as chaves só existem nos dois
  computadores, por isso o servidor de chamadas no meio só apresenta os dois lados e não consegue ouvir nada.

O segundo tipo é onde está a maior parte do código. A regra por trás: não se confia no servidor. Tudo o que o servidor
transmite é selado com chaves que ele nunca vê, tudo o que guarda está em memória, e uma pessoa que recebe um link só
precisa de um navegador web.

## Quem faz o quê {#who}

| Parte | Linguagem | O que faz |
| --- | --- | --- |
| `osyr call` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/cli.py}} e os outros ficheiros de `osyr/call/`) | Python | os comandos, o acordo de chaves, a sessão de chamada |
| **baresip**, **libre** | C | chamadas SIP ({{dir:package/baresip/}}, {{dir:package/libre/}}) |
| `osyr-call-rtc` ({{dir:package/osyr-call-rtc/}}) | C++ | o **auxiliar de media**: WebRTC com a **libdatachannel**, voz Opus, vídeo VP8, selar cada frame |
| `osyr-call-capture`, `osyr-call-view` | C | a origem da câmara e do ecrã, e a janela de vídeo ({{dir:package/osyr-call-capture/}}, {{dir:package/osyr-call-view/}}) |
| a página de chamada ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}}) | JavaScript | o que um convidado abre num navegador; o mesmo protocolo que o Python |
| {{file:scripts/call-server.py}} | Python | o servidor de chamadas: salas, caixas de correio, long polling |
| `osyr-sfu` ({{dir:sfu/}}) | Go | o reenviador das chamadas de grupo |
| um repetidor TURN (`coturn`) | (fora deste repositório) | passa a media de dois lados que não conseguem chegar um ao outro diretamente |

**WebRTC** é a forma padrão de os navegadores enviarem voz e vídeo diretamente entre dois computadores. O **ICE**
encontra um caminho entre eles; o **STUN** ajuda um computador a saber o seu endereço público; o **TURN** é um repetidor
de último recurso quando nenhum caminho direto funciona. {{dir:package/libdatachannel/}} constrói a biblioteca
[[glossary#webrtc|WebRTC]] (versão v0.23.2, do git).

## Chamadas SIP: `osyr-calld` {#sip}

O programa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld}} executa `daemon.main()` de
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/daemon.py}}. É um serviço de utilizador
({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call.service}}) que só arranca se
`~/.config/osyr/call/accounts.json` existir (`ConditionPathExists`), por isso uma pessoa sem conta não executa nada.

- Escreve a configuração do [[glossary#baresip|baresip]] na pasta de execução (`baresip_config`): em memória, modo 0700,
  **sem nenhuma conta lá dentro**. Cada conta é dada ao baresip pelo seu socket de controlo com o comando `uanew`, com a
  palavra-passe incluída, por isso a palavra-passe nunca é escrita fora de `~/.config/osyr/call/secrets/`. A saída do
  próprio baresip é deitada fora porque pode escrever números e endereços.
- O socket de controlo é um **socket Unix**, nunca uma porta TCP. O módulo `ctrl_tcp` original do baresip só escuta em
  TCP; `package/baresip/0001-ctrl_tcp-listen-on-a-unix-socket.patch` acrescenta o socket Unix.
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ctrl.py}} fala com ele em JSON dentro de netstrings.
- O baresip usa apenas os módulos listados em `BARESIP_MODULES` de `baresip.mk` (account, menu, ctrl_tcp, uuid, g711,
  opus, srtp, stun, ice, turn, pipewire, auconv, auresamp). Por predefinição uma conta usa TLS e o certificado do
  operador é verificado (`sip_verify_server yes`); uma conta acrescentada com `--plain` usa UDP simples, e o comando
  avisa disso.
- Quando uma chamada SIP é marcada ou atendida, o daemon arranca um cancelador de eco para a chamada (`mic_on`), usando
  {{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/call-echo-cancel.conf}}: o mesmo ficheiro que o do modo de
  conversa ([[voice]]) com outros nomes de nós (`osyr-call-source`, `osyr-call-sink`). Se o cancelador faltar, a
  chamada continua com o microfone e o altifalante predefinidos (com auscultadores evita-se então o eco). As chamadas
  privadas não arrancam este cancelador: o auxiliar de media grava e toca através do microfone e do altifalante
  predefinidos.
- Uma chamada a chegar mostra um aviso e um toque que o próprio daemon faz; **Super+Alt+A** atende e **Super+Alt+H**
  desliga. No modo de conversa, dizer "answer" também funciona, mas só quando nada mais está a tocar
  (`other_audio_playing` em `cli.py`), para que um vídeo que diga a palavra não possa atender.
- Enquanto uma chamada usa o microfone, o modo de conversa larga-o e volta depois (`store.mic_busy`, `pause_talk`; veja
  [[voice]]).

**A quem se pergunta.** Marcar nunca é silencioso. Um número de telefone custa dinheiro, por isso é risco `spend`. Um
endereço `sip:` também é `spend` quando pode chegar à rede telefónica (um número como utilizador, o servidor da própria
conta, um endereço dado por número); só um utilizador que não seja número noutro domínio é `send` (`classify` em
`store.py`). Ambos perguntam de cada vez. `op_dial` verifica outra vez que o pedido leva o token que só um sim no chat
ou no terminal produz (`store.token`); sem ele a resposta é `CALL_NOT_CONFIRMED`. A palavra-passe de uma conta é escrita
num pedido de terminal e nunca passa por um argumento nem pelo chat. Veja [[guards]] para a ideia geral de a quem se
pergunta, e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/contacts.py}} para saber como "Ana" se torna um
número ou endereço (a aplicação Contactos, ou ficheiros vCard em `~/Contacts`).

O que é guardado está descrito no topo de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/store.py}}: as contas
e o histórico estão na pasta da própria pessoa (`~/.config/osyr`, `~/.local/share/osyr`), que as ferramentas do
assistente não leem. O registo de ferramentas só tem códigos e durações, nunca um número nem um nome. Acrescentar uma linha ao histórico (`add_history`) faz-se sob um bloqueio: os dois lados de
uma chamada e o vigia do correio podem escrever quase ao mesmo tempo, em fios de um só processo ou em dois processos da
mesma pessoa, e o ficheiro é reescrito por inteiro. Por isso a leitura, a linha nova e a escrita ficam sob um bloqueio do
processo (`_HISTORY_LOCK`) e um `flock` da pasta; onde o `flock` não está disponível, só existe o bloqueio do processo.

## Chamadas privadas: o link {#link}

`osyr call private <contacto>`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}) faz isto, por ordem:

1. Encontra o contacto (tem de ser exatamente um) e escolhe a forma (`route`): um **toque** se o contacto tem um cartão
   de chamada OSYR, senão um **link por correio** para o seu endereço (`--ring` e `--mail` forçam um; com vários
   endereços a resposta é `CALL_AMBIGUOUS` e `--email` escolhe um).
2. Pergunta à pessoa (risco `send`), nomeando o contacto e o endereço. O link nunca está na pergunta. Num terminal o
   próprio comando pergunta; no chat, o chat pergunta e devolve um token.
3. Faz uma **sala** no servidor de chamadas (`make_room` em
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}). O segredo da sala `s` são 32 bytes
   aleatórios. O **link** é o endereço da página seguido de `#v1.` e de `s` em base64url. Tudo o que vem depois do `#`
   fica no navegador: nunca é enviado ao servidor.
4. Envia o link por correio através da aplicação Correio (`send_link_mail`), ou um toque (abaixo).
5. Arranca ele próprio a chamada num **processo separado** (`start_session`): o segredo vai pela sua entrada padrão,
   nunca pela sua linha de comandos. Esse processo é `private._main_session`, que mantém uma `Session` até a chamada
   terminar.

O servidor não recebe o segredo. A partir de `s`, ambos os lados derivam com HKDF (`derive_link` em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py#derive_link}}): o id da **sala**, um segredo de
**entrada** (o servidor guarda só o seu SHA-256, para poder distinguir um convidado verdadeiro de alguém que adivinha),
e uma chave pré-partilhada (`psk`) que entra no acordo de chaves. Uma sala que ninguém abre vive no máximo
`DEFAULT_TTL` (3600 s); depois de alguém entrar, 4 horas no máximo; e um link usado não pode ser usado outra vez (o
servidor guarda uma marca, um hash).

Criar uma sala custa a quem chama uma pequena **prova de trabalho**: o servidor dá um desafio e quem chama encontra um
valor numérico tal que o SHA-256 de um prefixo fixo, do desafio, do id da sala e desse valor comece com `POW_BITS` (16)
bits a zero (`solve_pow`). Atrasa inundações; os limites do servidor são a defesa verdadeira.

## Chamadas privadas: o acordo de chaves {#handshake}

Isto corre em Python para o OSYR
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}} a chamar
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}) e em JavaScript na página
({{file:board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js}}); os dois dão os mesmos bytes, e os testes
comparam-nos. O topo de `callcrypto.js` é a definição exata. Os dois lados são **a** (quem chama, que fez a sala) e
**b** (o convidado). As mensagens viajam pelo servidor como blocos opacos, por esta ordem:

1. **b** envia um **commit**: o SHA-256 de um número aleatório de 32 bytes `nB` (`commit_of`). Ainda não mostra `nB`.
2. **a** responde **hello**: uma chave pública **X-Wing** nova e a sua cadeia de capacidades (`CAPS` é só `codec=opus`,
   para que nada distinga o OSYR de um navegador). O [[glossary#x-wing|X-Wing]] é uma troca de chaves que combina o
   X25519 com o ML-KEM-768, um esquema pós-quântico, para que as chamadas gravadas fiquem seguras mesmo que cheguem os
   computadores quânticos.
3. **b** encapsula um segredo para essa chave e envia **reveal**: `nB` e o texto cifrado. Envia também o seu
   **confirm**.
4. **a** verifica que `nB` coincide com o commit, desencapsula e envia o seu **confirm**.
5. Ambos calculam o **hash da transcrição** de tudo o que foi dito e, a partir do segredo partilhado, do `psk` e da
   transcrição, derivam seis valores (`key_schedule`): uma chave para a sinalização (`sig`), uma chave e um sal de media
   para cada direção, e uma chave de confirmação. Um confirm é um HMAC sobre a transcrição; se não coincide, o acordo
   falha (`NotSecure`).

Comprometer-se com `nB` antes de ver a chave impede qualquer dos lados de manipular o **código de verificação**. O
código são quatro imagens (emojis) escolhidas a partir de um hash da sala, da chave pública e de `nB` (`sas_of`, seis
bits cada um dos 64 em `SAS_EMOJI`). Os dois ecrãs mostram-nas, e as duas pessoas dizem-nas em voz alta: se diferem,
alguém está no meio, e desligam. O OSYR também as lê com a voz, só neste computador (`osyr call say-code`).

Depois disto, toda a sinalização (as ofertas e respostas WebRTC e os candidatos de rede) é **selada** com AES-256-GCM
sob `sig`, com um contador por lado (`seal_signal`): o servidor só vê mais blocos opacos. As mensagens levam um
primeiro byte, `0x01` para o acordo de chaves e `0x02` para uma selada (`_on_blob` em `rtc.py`).

## Chamadas privadas: o auxiliar de media {#helper}

O Python trata das chaves; um programa separado trata do som. Porquê: a media tem de passar por uma pilha WebRTC a
sério, e as chaves têm de ser guardadas por um processo pequeno e endurecido.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#RtcHelper}} arranca o `osyr-call-rtc` e fala com ele com
um objeto JSON por linha na sua entrada e saída padrão (o protocolo está escrito no topo de
`package/osyr-call-rtc/src/main.cpp`). O auxiliar nunca vê o segredo do link; recebe apenas as duas chaves de media,
com `give_keys`, na sua entrada padrão. Os seus primeiros passos são `no_new_privs`, sem core dump (um dump conteria as
chaves) e limites de descritores e de memória.

Cada frame de voz é selado com AES-256-GCM sob a chave da direção antes de ser enviado (`FrameSealer` em
`callcrypto.py`, igual no auxiliar e na página): um cabeçalho com o contador, depois o frame preenchido até um múltiplo
de 128 bytes, para que cada frame de voz tenha o mesmo tamanho na rede. A chave é rodada a cada `FRAME_RATCHET` (2^20)
frames, e o recetor recusa contadores repetidos ou antigos (`REPLAY_WINDOW`, 128). Um frame que não pode ser selado não
é enviado.

A **guarda**: o auxiliar substitui o microfone por silêncio até ter selado e enviado alguns frames e ter recebido pelo
menos um frame selado do outro lado; se isso não aconteceu 3 segundos depois de "connected" (`GUARD_MS` em `main.cpp`),
a chamada pára com `no_frames`. O Python verifica-o outra vez (`GUARD_S`, 5 s). A pessoa vê o código `NOT_PRIVATE`.
Desta forma, uma construção em que a selagem silenciosamente não faz nada não pode fazer uma chamada desprotegida.

Se o caminho da rede se parte (por exemplo a wifi muda), ambos os lados tentam fazer uma ligação nova (um **troço**)
durante até `RECONNECT_S` (45 s), com as mesmas chaves e contadores, antes de a chamada terminar com
`CONNECTION_LOST`.

## TURN {#turn}

Nem sempre existe um caminho direto. Depois de as chaves serem acordadas, `Peer._start_media` pede ao servidor
credenciais de curta duração (`turn.cred`) e dá também ao auxiliar o endereço do repetidor. O repetidor só passa frames
selados. O servidor [[glossary#stun|STUN]] predefinido é `stun:stun.cloudflare.com:3478` (`DEFAULT_STUN`); a pessoa pode
mudá-lo em `~/.config/osyr/call/private.json` (`settings`).

## Toques, cartões e identidade {#rings}

Um link por correio funciona para qualquer pessoa. Para outro OSYR há uma forma mais agradável, o **cartão de
chamada** (`osyr call card`): uma chave X-Wing de longa duração e uma **caixa de correio** no servidor (um id
aleatório). A cadeia do cartão começa por `osyr-call-card:v1.`; dá-a às pessoas que podem tocar-lhe (ou vem da
aplicação Contactos). `osyr call private` faz então `box.ring`: o segredo da sala, selado para a chave do cartão
(`ring_seal`), é largado na caixa de correio. O serviço
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call-ring.service}} (desligado até a pessoa o ativar;
`osyr-calld-ring`) mantém um long poll na caixa de correio (`Listener`), abre cada toque, ignora repetições e toques
antigos, e mostra um aviso. Tem `RING_ANSWER_S` (40 s) para atender.

Um toque que prova a chave de cartão de quem chama dá à chamada uma **verificação de identidade**: cada lado envia ao
outro um texto cifrado para a sua chave de cartão e depois um MAC que só quem tem a chave pode calcular
(`_on_identity`); a media só arranca quando está certo, e a chamada termina com `IDENTITY_FAILED` se a prova não chega
em `ID_S` (15 s). Depois de a pessoa ter comparado as quatro imagens com esse contacto, `osyr call verify` torna o
contacto **verificado** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/trust.py}}): a chamada seguinte com a
mesma chave não precisa de comparar; se a chave muda, um aviso fica até voltarem a comparar.

Uma chamada também pode terminar antes de a prova do outro lado ser aceite (`close_out` em `private.py`). Num toque por cartão, depois de existirem as chaves: uma prova errada ou atrasada, ou qualquer outra coisa anómala que chegue antes (uma prova mal formada, uma mensagem selada que não abre: `NOT_SECURE`), dá o alerta de que o outro lado não conseguiu provar quem é. Uma ligação perdida é comunicada juntamente com "A chamada com {who} terminou antes de ser verificada." Se for você a desligar, o aviso é o habitual. Qualquer outro fim, por exemplo o outro lado desligar primeiro, dá apenas essa frase, sem acusar ninguém. Um toque por correio dá-a seja como for que a chamada tenha terminado. Uma chamada que termina antes de existirem as chaves recebe o aviso do costume.

Uma pessoa também pode ter um **link pessoal** (`osyr call mylink`, links `r2.`): um endereço estável que qualquer
pessoa pode abrir num navegador para lhe tocar. A página faz uma sala nova e toca na caixa de correio do dono
(`link.ring`). O dono pode definir horas para ele, e um toque que chegue fora de horas é recusado.

O assistente nunca vê um link, um cartão, um código de verificação nem um endereço: estes só são mostrados a uma pessoa
num terminal (e postos na área de transferência marcados como sensíveis). O assistente pode saber que uma chamada foi
iniciada, terminada ou falhou, com um código.

## Modo toque: tocar com um convite por correio {#ring-mode}

Um toque de cartão exige que quem liga tenha o cartão de quem recebe. O **modo toque** dá o mesmo resultado («toca como um telefone») para uma
ligação por link que chega **por correio**, mas só se vier de um **contacto verificado**. Está desligado até a pessoa o ligar e funciona em quatro passos. O desenho e a sua revisão estão em
`docs/CALLS-PLAN.md`, secção 5.10.

1. **Um segredo entre dois titulares de cartão.** No fim de uma chamada com um cartão, os dois lados podem calcular uma **chave de toque do par** (`Peer.pair_ring_key` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}): um HKDF dos dois
   acordos de chaves dessa chamada e das duas chaves públicas, de modo que mais ninguém a pode conhecer e é nova em cada chamada. Uma sessão só a guarda para um cartão **verificado** (`Session.keep_pair_key`, logo se o
   contacto já está verificado, senão quando a pessoa confirma as quatro imagens). Vive em `~/.config/osyr/call/secrets/pairkeys.json` (0600), as 3 mais recentes por cartão, e desaparece quando a verificação desaparece:
   `osyr call unverify`, uma chave alterada, um cartão substituído (`trust.remember_pair`, tudo sob um único bloqueio, `locked` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ringkey.py}}; as chaves apagam-se *antes* da marca).
2. **A etiqueta.** Quando `osyr call private` envia um link por correio a um contacto verificado, calcula também um cabeçalho `X-OSYR-Ring` por cada cartão desse contacto que tenha chave de par (no máximo 4; `ring_tag_make`): o id curto
   da chave, a hora, voz ou vídeo, e um MAC sobre a sala, o endereço do destinatário e as impressões digitais dos dois cartões na ordem remetente-destinatário (uma etiqueta nunca se verifica ao contrário). Os vários cartões vêm da funcionalidade
   **vários cartões por contacto**: um contacto tem um cartão principal e até 3 mais, um por cada outro dispositivo (`osyr call card save --device`, só da pessoa, num terminal; `trust.ring_cards` lista os verificados). `card devices`, `card remove` e `card save --device` encontram o contacto com {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#contact_name}}: um nome que já identifica um cartão, um dispositivo ou uma marca de verificado é usado tal como foi escrito; caso contrário basta o primeiro nome quando só um contacto coincide, várias coincidências são recusadas (nunca adivinhadas) e nada do que está guardado é renomeado nem juntado. As etiquetas
   chegam ao Mail no `_meta` do pedido, nunca como argumento, por isso nem uma palavra de um comando nem o assistente podem pôr um cabeçalho, e o Mail recusa uma etiqueta que não cumpra o padrão estrito ([[falken-apps#host]]).
   `--video` faz o mesmo convite para uma chamada de vídeo.
3. **O vigia.** `osyr call mailring on` (só da pessoa, num terminal: mostra o que vai acontecer, pergunta e oferece horas de silêncio) escreve `~/.config/osyr/call/mailring.json` e ativa a unidade de utilizador
   {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-mail-ring.service}}, que executa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-mail-ring}} (não despejável, sem ficheiro core, com limite de memória). É uma segunda ligação IMAP à própria conta de Mail da pessoa, só de leitura na INBOX, que espera com IDLE e
   **não marca, move nem apaga nada**. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailringcli.py#on_cmd}} é o comando; o assistente pode executar `status`, `off` e tudo o que torne o dispositivo mais calado, e recebe `USER_ONLY` para o que o faça tocar mais.
4. **As verificações e depois o toque.** Por cada correio novo, `Watcher._consider` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailring.py#Watcher}} segue uma ordem fixa e para no primeiro «não»: a forma da etiqueta; o seu id de chave entre as chaves de par deste dispositivo; exatamente um link
   de chamada do servidor configurado na parte de texto simples; o MAC (`ring_tag_check`); o cartão é **agora** um cartão verificado de um contacto; a hora da etiqueta face à data do fornecedor; um registo persistente de salas já vistas;
   frescura (3 minutos); limites (3 por contacto em 10 minutos, 12 por hora no total); silêncio e horas de silêncio; e só então **`room.peek`**, com um orçamento, para que uma enxurrada de correios velhos não gaste os limites do servidor.
   Se a sala está `gone` (quem ligava desligou, ou outro dispositivo da pessoa atendeu) não toca nada. Se tudo passa, o vigia entrega o toque ao ouvinte de cartões de [[calls#rings]] pelo seu socket de controlo (`ring_mail`; o ouvinte volta a verificar
   o id de utilizador do outro lado, o cartão e a hora, e toma o nome dos contactos, nunca do correio), ou executa um próprio. Enquanto toca, faz `peek` de 3 em 3 segundos. Depois a chamada é uma chamada privada normal e faz a prova
   de identidade do cartão; só uma prova que **chegou errada** apaga as chaves de par. O que não toca torna-se um aviso discreto de «chamada perdida» e uma linha no histórico.

Tudo o que um servidor de correio hostil envia é tratado como não fiável: literais de mais de 64 KB ou mais de 4 MB para uma resposta cortam a ligação (`mailring._guard`), um correio ilegível é saltado, nada do que um servidor diga termina o vigia, e as esperas de
reconexão crescem de 30 segundos a 15 minutos. Com várias pessoas num computador só toca para a pessoa com sessão iniciada (é uma unidade de utilizador); os convites das outras continuam a ser correios e passam a chamadas perdidas quando iniciam sessão. O que o
fornecedor de correio pode ver está no texto de consentimento, `MAILRING_WORDS` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py}}, e na ajuda.

## O servidor de chamadas {#server}

{{file:scripts/call-server.py}} é o servidor. Só "apresenta dois lados": um servidor HTTP em Python da biblioteca padrão
com um URL, `POST /api/v1`, que recebe um objeto JSON com um `op`. Os ids nunca aparecem no registo de um servidor web.
As operações principais, como listadas no seu cabeçalho:

| Op | Significado |
| --- | --- |
| `pow.challenge` | um desafio novo de prova de trabalho |
| `room.create`, `room.join` | fazer uma sala (lado a), ou entrar com o segredo de entrada (lado b, uma vez) |
| `room.send`, `room.recv` | passar um bloco ao outro lado; `recv` é um long poll (responde após 25 s sem nada) |
| `room.peek` | só leitura: a sala do link ainda espera pelo seu convidado (`waiting`) ou não (`gone`)? Usado pelo modo toque |
| `room.end` | terminar a sala; é esquecida 10 s depois |
| `turn.cred` | credenciais TURN de curta duração para os dois lados de uma sala viva |
| `box.open`, `box.ring`, `box.wait` | caixas de correio para toques |
| `link.set`, `link.get`, `link.ring`, `link.off` | o link pessoal |
| `group.*` | salas de grupo: bater à porta, admitir, enviar, receber, bilhete sfu |

Tudo vive em memória e nada é escrito em disco. Os limites de bytes e de tempo (`MAX_BYTES`, limites por endereço)
recusam antes de a memória acabar. O corpo tem de ser UTF-8 estrito, e o `json_depth` ({{file:scripts/call-server.py#json_depth}}) recusa JSON aninhado a mais de `MAX_DEPTH` (32) níveis antes de o analisar: cada pedido é um objeto plano, e com o Python 3.12 um aninhamento profundo derrubava o servidor inteiro na pilha pequena de uma thread de pedido. Uma prova errada recebe `gone`, a mesma resposta que uma sala em falta, para que a
resposta não diga a ninguém que salas existem. Como está instalado em ccmai.org é descrito por
{{file:scripts/osyr-call.service}} (conta própria, sem `/home`, limite de memória) e
{{file:scripts/osyr-call-apache.conf}} (o Apache passa `/api/` e `/sfu/`); está fora deste capítulo.

## A página {#page}

{{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}} é o que um convidado abre: `call.html`, `call.js`,
`callcrypto.js` e os workers, com as bibliotecas de criptografia noble incluídas em `vendor/` (os seus hashes em
`vendor/HASHES`). Nada é carregado de fora. O segredo do link é lido só do fragmento do endereço. A transformação de
áudio do próprio WebKit não era de confiança no ambiente de trabalho do OSYR (o cabeçalho de `rtc.py` diz que o WPE
WebKit não tem Encoded Transform que funcione), e é por isso que o OSYR usa o auxiliar em vez da página para as suas
próprias chamadas.

{{file:scripts/call-page-pin.py}} fixa a página: escreve em `call.html` um import map com o SHA-384 de cada módulo
JavaScript que a página importa (os module workers não têm import map, por isso `transform-worker.js` e o que importa
não estão cobertos), e escreve `csp.txt`, o cabeçalho Content-Security-Policy com o SHA-256 desse mapa inline e
nenhum outro script inline permitido. O teste da página executa-o com `--check`.

## Vídeo e partilha de ecrã {#video}

As chamadas privadas podem levar uma câmara e um ecrã partilhado, como vídeo VP8, selado por frame como a voz. O
auxiliar envia-o e recebe-o mas **nunca descodifica** o vídeo do outro lado: passa os frames abertos, ainda
codificados, ao `osyr-call-view`, que os descodifica na sua própria sandbox (`media.py`). O `osyr-call-capture` lê a
câmara ou o ecrã e dá frames em bruto ao auxiliar através de um descritor de ficheiro. A câmara é controlada: o programa
de captura não abre nada até lhe ser dada uma palavra de uso único, e isso só é dado depois de a barra ter desenhado
"CAM call" (`CAMERA_NO_INDICATOR` caso contrário). Uma partilha do ecrã inteiro envia frames pretos enquanto uma janela
privada (o cofre de palavras-passe) está no ecrã, e a pessoa é avisada. Os comandos são `osyr call camera on|off` e
`osyr call share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/videocli.py}}); ligar uma câmara é sempre um
ato da própria pessoa.

## A janela da chamada {#window}

`osyr call window` mostra a chamada até ela terminar; `h` desliga e `m` silencia o microfone
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#window_main}}). Desde a v0.76.0 uma resposta só conta
para a pergunta que estava no ecrã quando a tecla foi premida: `y` para verificar e, num grupo, `a` (admitir), `d` (recusar),
`r N` ou `q N` (remover). Quando muda quem ou o que é perguntado, o que se tinha escrito antes é posto de lado como resposta
(é lido, não apagado da memória intermédia, para que um desligar ou um silenciar nunca se percam), e enquanto continuarem a chegar teclas nada
responde ainda à nova pergunta.
Um texto colado é posto de lado por inteiro e nunca responde às perguntas da janela nem vale como `h` ou `m`; a janela diz que não o aceitou.

## Chamadas de grupo {#group}

Uma chamada de grupo privada tem até 8 pessoas. `osyr call group` (em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcli.py}},
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/group.py}},
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/grouppeer.py}},
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcrypto.py}}) faz uma sala de grupo; os contactos recebem um
toque com um bilhete de uso único, e qualquer outra pessoa com o link do grupo **bate à porta** e espera num átrio até
o anfitrião a admitir (`admit`, `deny`, `remove`, `lock`). Cada par de membros faz o acordo de chaves acima; a voz é
selada com **chaves do emissor** (sender keys) que mudam (épocas) quando alguém entra ou sai. Quando o servidor de
chamadas tem um reenviador, todos os grupos o usam desde o início e nunca voltam atrás; até `SFU_MAX` = 8 pessoas. Sem
um, cada par de membros tem a sua própria ligação (uma "malha"), sempre através do repetidor [[glossary#turn-relay|TURN]],
nunca de um caminho direto (sem repetidor quer dizer `no_relay`), e cabem no máximo `MAX` = 4.

O reenviador, o **osyr-sfu** ({{dir:sfu/}}, escrito em Go com a biblioteca WebRTC Pion), recebe os frames selados de cada
membro e envia-os aos outros. Não tem chave nenhuma e não abre nada; não descodifica, não mistura e não escolhe quem
fala. Cada membro tem uma ligação a ele. O servidor de chamadas dá a um membro admitido um bilhete de 60 segundos
(`group.sfu`) e avisa o reenviador quando alguém sai (uma expulsão) ou renova a concessão de cada membro presente de
dois em dois minutos; uma ligação não renovada a tempo é fechada. Em `consent.go`, o reenviador só envia media a um
endereço enquanto esse endereço continuar a responder às suas próprias verificações, para que um membro não possa
fazê-lo enviar uma inundação a um desconhecido. A unidade systemd do reenviador é `sfu/deploy/osyr-sfu.service`.

## O que isto não faz {#limits}

- O servidor de chamadas e o repetidor veem **quem fala com quem, quando e quanto** (endereços e tamanhos), não o que se
  diz.
- O código de verificação só protege se as duas pessoas o compararem mesmo. Um contacto verificado não precisa dele
  outra vez.
- Um toque ou uma chamada SIP só chega enquanto o serviço correspondente corre: o `osyr-call.service` precisa de uma
  conta, e o `osyr-call-ring.service` e o `osyr-mail-ring.service` estão desligados até a pessoa os ativar (`osyr call mailring on` ativa o segundo).
- A voz é Opus a uma taxa fixa e os frames são preenchidos, por isso os comprimentos dizem pouco, mas o ritmo de uma
  conversa ainda pode ser visto pelo repetidor.
