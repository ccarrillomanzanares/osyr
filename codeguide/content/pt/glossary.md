---
id: glossary
title: Glossário
summary: As palavras que este guia usa, cada uma explicada numa ou duas frases, com o capítulo onde mais importa.
commit: 420e701b
---

Cada termo tem a sua própria âncora, para que um capítulo possa ligar-se a ele como `[[glossary#termo]]`. Os termos
seguem a ordem alfabética dos nomes originais em inglês. Algumas palavras significam duas coisas no OSYR (slot, space,
manifest, token, guard); as suas entradas dizem ambas.

### Ficheiro .osyr-new {#osyr-new}

Um ficheiro deixado ao lado de um que a pessoa alterou, quando uma atualização também o alterou: a versão da pessoa
fica no sítio e a nova espera como `<ficheiro>.osyr-new` para ser comparada. Veja [[updates#code]].

### Fusão de contas {#account-merge}

Trazer as pessoas, as palavras-passe e os administradores da outra ranhura do sistema para os ficheiros de contas desta
ranhura, para que ambas as ranhuras conheçam as mesmas pessoas. Corre antes de qualquer início de sessão no arranque
seguinte, e antes de uma atualização de imagem escrever a outra ranhura. Veja [[updates#accounts-merge]].

### Administrador {#administrator}

Uma pessoa que também está no grupo `wheel`. Só um administrador acrescenta e remove pessoas, atualiza o sistema e
muda os modelos. Veja [[people-and-homes#roles]].

### age {#age}

Um pequeno formato padrão de cifra de ficheiros. O cofre de palavras-passe do OSYR é um ficheiro age selado com a
palavra-passe mestra, por isso pode ser aberto com o programa `age` normal em qualquer computador. Veja
[[everyday-tools#passwords]].

### argon2id {#argon2id}

Uma função que transforma uma palavra-passe numa chave devagar e com muita memória, de propósito, para que adivinhar
palavras-passe custe tempo. O OSYR usa-a para as chaves das pastas pessoais e para o disco. Veja
[[people-and-homes#key-file]].

### Turno de fora {#away-turn}

Um pedido feito enquanto a pessoa não estava na janela do chat (premir para falar, modo de conversa ou o prompt
flutuante sobre outra janela). Nele, as aplicações não mudam nenhum ambiente de trabalho nem nenhum foco a não ser que a
pessoa tenha pedido para ver algo, e as perguntas vão para o prompt flutuante. Veja [[voice-anywhere#away]].

### Interjeição de escuta {#backchannel}

Um som de quem ouve ou uma palavra de «continue» (`mhm`, `uh huh`, `got it`). No modo conversa, uma frase feita só dessas palavras é deixada passar em silêncio, a menos que o assistente tenha acabado de fazer uma pergunta. Veja [[voice#talk]].

### baresip {#baresip}

Um pequeno programa de telefone SIP. As chamadas telefónicas normais do OSYR (`osyr call` com uma conta de operador)
passam por ele. Veja [[calls#sip]].

### bash {#bash}

A shell: o programa que lê os comandos escritos num terminal e os executa. Veja [[desktop#editkeys]].

### Bind mount {#bind-mount}

Fazer a mesma pasta aparecer num segundo caminho. O OSYR usa-o para mostrar pastas guardadas no `/home` cifrado (chaves
wifi, emparelhamentos Bluetooth) nos seus sítios habituais em `/var`. Veja [[boot-and-slots#privstate]].

### A caixa {#box}

O contentor de cada pessoa com Debian lá dentro, onde os programas extra são instalados com as ferramentas do próprio
Debian, já que o OSYR em si não tem gestor de pacotes. Veja [[the-box]].

### Colagem delimitada (bracketed paste) {#bracketed-paste}

O terminal marca onde começa e acaba um texto colado, para que um programa o distinga do que se escreve e uma quebra
de linha lá dentro não envie nem execute nada. Veja [[desktop#editkeys]].

### btusb {#btusb}

O controlador do kernel dos adaptadores Bluetooth USB. Num computador que se sabe perder o adaptador depois da suspensão, o OSYR descarrega-o antes de dormir, carrega-o de novo depois, e recarrega-o como primeiro passo de uma recuperação. Ainda não publicado. Veja [[everyday-tools#bt-recover]].

### Buildroot {#buildroot}

Uma ferramenta que compila um kernel Linux e um conjunto escolhido de programas numa só imagem de disco. O sistema
inteiro do OSYR é construído com ela. Veja [[build-and-image]].

### cage {#cage}

Um ecrã gráfico mínimo que mostra um programa em ecrã inteiro. O ecrã de início de sessão corre dentro dele. Veja
[[login-and-session#terms]].

### Cartão de chamada {#call-card}

Uma chave de longa duração de um OSYR que outro OSYR guarda, para que os dois possam ligar-se sem enviar um link de cada
vez. Veja [[calls]].

### Capacidade {#capability}

Uma coisa que uma aplicação Falken sabe fazer ("acrescentar uma nota", "enviar um correio"), declarada com o seu risco
(`read`, `create`, `modify`, `delete`, `send`, `spend`). O anfitrião decide, pelo risco, se se pergunta à pessoa. Veja
[[falken-apps#capabilities]].

### Código de verificação {#check-code}

Quatro pequenas imagens (emojis) que ambos os ecrãs mostram durante uma chamada privada. Se as duas pessoas veem as
mesmas quatro, ninguém está no meio da chamada. Veja [[calls#handshake]].

### Classificador {#classifier}

O código que lê um comando de shell que o assistente quer executar e o classifica como `pass` (só lê), `confirm`
(perguntar à pessoa) ou `block` (nunca executar). Veja [[guards#classifier]].

### Saturação {#clipping}

Tramas do microfone que chegam ao topo da escala, de modo que o som fica cortado. Quando são demasiadas, o OSYR baixa o ganho do microfone um passo e mede de novo. Veja [[voice#miclevel]].

### Cohere Transcribe {#cohere-transcribe}

O modelo de voz para texto que o OSYR usa (Cohere Transcribe 2.0 Nano), executado no computador pelo servidor do llama.cpp `asr-server`. Não entende catalão. Veja [[voice#pieces]].

### Compositor {#compositor}

O programa que coloca as janelas e desenha o ecrã num ambiente de trabalho Wayland. No OSYR é o sway. Veja
[[desktop]].

### Token de confirmação {#confirmation-token}

Um código curto que um comando dá com `CONFIRM_REQUIRED` em vez de fazer algo que apaga, substitui ou envia. O comando
só corre quando é chamado outra vez com `--confirm` e esse token, que o chat acrescenta depois de a pessoa dizer que
sim; o modelo nunca o vê. Veja [[osyr-cli#confirm]].

### Contentor {#container}

Um conjunto de programas que veem a sua própria cópia dos ficheiros do sistema enquanto partilham o kernel do
computador. O OSYR usa contentores para a caixa e para as sessões de teste do benchmark. Veja [[the-box]].

### Contexto {#context}

Quanto texto (contado em tokens) um modelo de linguagem consegue receber de uma vez: a conversa, as instruções e as
ferramentas têm de caber todas. Veja [[model-server]] e [[assistant#turn]].

### defconfig {#defconfig}

O ficheiro de opções escolhidas do Buildroot (`configs/osyr_x86_64_defconfig`): a arquitetura, o kernel, os pacotes e a
disposição da imagem. Veja [[build-and-image#defconfig]].

### Área de trabalho {#desk}

Um dos espaços de trabalho do sway (Super+1 a Super+5), cada um num ecrã. `osyr app move` e `osyr app run --desktop` indicam uma área de trabalho pelo número, por outra já existente ou pelo nome de um ecrã. Novo na v0.72.0. Ver [[the-box]].

### Nota de disco {#disk-note}

Um pequeno ficheiro em `/run/osyr-disks` que a montagem automática escreve sobre uma pen ou um disco que abriu, de root e de um grupo, modo 0640, com um campo `disk`. Novo na v0.72.0. Ver [[everyday-tools#disk]].

### Duplos de teste {#doubles}

Pequenos programas usados pelos testes que fazem as vezes dos verdadeiros (`iwctl`, `systemctl`, a bateria...) e
respondem no mesmo formato, para que o código possa ser testado sem o hardware. Veja [[tests-and-bench#doubles]].

### Embedding {#embedding}

Uma lista de números que representa o significado de um pedaço de texto, para que se possam encontrar textos de
significado semelhante. O OSYR corre um pequeno modelo de embeddings para a sua pesquisa de documentos. Veja
[[model-server#others]].

### ESP {#esp}

A partição de sistema EFI: a pequena partição FAT, a primeira num disco instalado, que contém o GRUB, o seu menu e o
`grubenv`. Veja [[boot-and-slots#layouts]].

### espeak {#espeak}

Um pequeno programa de fala, de som robótico, usado quando uma língua não tem voz Piper e para a voz rápida. Veja
[[voice#pieces]].

### Árvore externa {#external-tree}

A forma de o Buildroot manter os pacotes e definições próprios de um projeto fora do Buildroot (`BR2_EXTERNAL`). Este
repositório é uma. Veja [[build-and-image]].

### Palavra-passe de fábrica {#factory-password}

A palavra-passe conhecida `osyr` que a imagem traz para as suas contas `osyr` e `root`. O OSYR pede que seja mudada no
primeiro arranque e avisa enquanto estiver em vigor. Veja [[install-and-first-start#factory]].

### faillock {#faillock}

O módulo PAM que bloqueia uma conta durante algum tempo depois de demasiadas palavras-passe erradas. Veja
[[login-and-session#pam]].

### Aplicação Falken {#falken-application}

Uma das aplicações próprias do OSYR (Notas, Agenda, Correio, o navegador...). Não tem ecrã e não pergunta nada: só
declara as suas capacidades, e o anfitrião faz o perguntar, verificar e mostrar. O Falken é um projeto aberto separado
de que o OSYR leva uma cópia. Veja [[falken-apps]].

### Família {#family}

No benchmark, uma situação que o assistente tem de tratar, escrita como um ficheiro TOML: o estado inicial, o que a
pessoa diz (em várias formulações e línguas) e o que tem de ser verdade depois. Veja [[tests-and-bench#family]].

### Erro de ficheiro {#file-error}

O código de resultado `FILE_ERROR`: um erro do sistema operativo sobre um ficheiro ou pasta da própria pessoa, dito em palavras simples. Um programa em falta ou um ficheiro do OSYR em falta continua a ser `INTERNAL_ERROR` (decide `persons_file_error`). Novo na v0.72.0. Ver [[osyr-cli]].

### Atualização ficheiro a ficheiro {#file-by-file}

Uma atualização de imagem que constrói o sistema novo a partir dos ficheiros que o computador já tem e descarrega só os
que mudaram, tudo verificado contra uma lista assinada. Veja [[updates#file-by-file]].

### Prompt flutuante {#floating-prompt}

A pequena janela que o Super+A abre sobre qualquer outra, onde a pessoa escreve ao assistente e lê as suas respostas,
para quando não pode falar nem ouvir. É a própria conversa do chat, e a barra mostra `● ASK` enquanto está aberta. Veja
[[voice-anywhere#prompt]].

### foot {#foot}

Um programa de terminal. O OSYR usa-o para o seu terminal, para o texto do ecrã de início de sessão e para as vistas do
Falken. Veja [[login-and-session#terms]].

### Janela da frente fixada {#front-window-freeze}

A janela da frente é lida uma vez no início de um pedido e passada em `OSYR_FRONT_WINDOW`, para que um programa aberto entretanto não seja tomado por ela. Novo na v0.72.0. Ver [[voice-anywhere]].

### fscrypt {#fscrypt}

A cifra do próprio kernel Linux para pastas individuais. A pasta pessoal de cada pessoa é uma pasta fscrypt com a sua
própria chave. Veja [[people-and-homes#two-layers]].

### genimage {#genimage}

A ferramenta que junta as partições construídas numa só imagem de disco, seguindo `board/osyr/genimage.cfg`. Veja
[[build-and-image]].

### GGUF {#gguf}

O formato de ficheiro dos modelos de linguagem que o llama-server carrega (ficheiros `.gguf`). Veja [[model-server]].

### greetd {#greetd}

Um pequeno programa que executa um ecrã de início de sessão e arranca a sessão da pessoa que iniciou sessão. O ecrã de
início de sessão do OSYR corre sob ele. Veja [[when-you-log-in]].

### Greeter {#greeter}

O próprio programa do ecrã de início de sessão, que pede ao greetd que inicie sessão a uma pessoa. O do OSYR é o
`osyr-greeter`. Veja [[login-and-session#greeter]].

### GRUB {#grub}

O carregador de arranque: o primeiro programa que o computador executa a partir do disco. Escolhe que ranhura do
sistema arrancar e carrega o seu kernel. Veja [[boot-and-slots#grub]].

### grubenv {#grubenv}

Um ficheiro de 1024 bytes ao lado do menu do GRUB onde o GRUB guarda definições entre arranques. O OSYR guarda duas lá:
`slot`, o sistema bom, e `try`, um sistema a arrancar uma vez em teste. Veja [[boot-and-slots#grub]].

### Guarda {#guard}

Código fixo que o modelo não pode saltar. No assistente, as guardas decidem se uma chamada de ferramenta corre, pergunta
à pessoa ou é recusada ([[guards]]). A **guarda do modelo**, `osyr-llama-guard`, é a única porta para o servidor do
modelo local ([[model-server#guard]]).

### Família reservada {#held-out}

Uma família do benchmark cujas conversas nunca são usadas para treinar um modelo (`split = "heldout"`), para que uma
pontuação nela meça o que o modelo sabe fazer, não o que recorda. Veja [[tests-and-bench#family]].

### Sugestão {#hint}

O passo seguinte sugerido numa linha em cada resposta do `osyr`. O modelo segue-o, por isso as sugestões são escritas
com cuidado. Veja [[osyr-cli#result]].

### Recusa de salto {#hop-refusal}

A recusa do assistente em abrir mais uma aplicação enquanto uma já aberta para esta mensagem não teve nenhuma das suas ferramentas chamada. O resultado é `APP_NOT_OPENED`, que nomeia a aplicação aberta. Ainda não publicado. Veja [[assistant#hops]].

### Anfitrião {#host}

No Falken, a parte do sistema operativo que arranca as aplicações e faz tudo à volta de uma capacidade: perguntar,
verificar depois, registar, mostrar vistas e anular. Veja [[falken-apps#host]].

### ICE {#ice}

A parte do WebRTC que encontra um caminho de rede entre dois computadores, tentando primeiro endereços diretos e um
repetidor por último. Veja [[calls#who]].

### initramfs {#initramfs}

Um pequeno primeiro sistema que muitas versões do Linux arrancam antes do verdadeiro, para encontrar e desbloquear o
disco. O OSYR não tem nenhum: o seu kernel encontra sozinho a partição raiz. Veja [[boot-and-slots]].

### Disco instalado {#installed-disk}

Um computador onde o `osyr-install` pôs o OSYR no seu próprio disco, com duas ranhuras de sistema e `/home`. Só um disco
instalado tem atualizações de imagem e pastas pessoais cifradas. Compare [[glossary#stick]]. Veja
[[install-and-first-start]].

### Código de convite {#invite-code}

Um código curto, válido durante alguns minutos, que deixa um dispositivo novo juntar-se à sincronização de uma pessoa.
Veja [[sync-and-sharing#pairing]].

### Ficheiro de chave {#key-file}

Um pequeno ficheiro JSON por pessoa, guardado pelo root no volume `/home` cifrado, que contém a chave da pasta pessoal
da pessoa selada pela palavra-passe e pela frase de recuperação. Veja [[people-and-homes#key-file]].

### Fragmento do kernel {#kernel-fragment}

O pequeno ficheiro `board/osyr/kernel/osyr.fragment` que lista apenas as opções do kernel que o OSYR altera, com uma
razão ao lado de cada uma. Veja [[build-and-image#kernel]].

### KVM {#kvm}

O suporte do kernel para executar uma máquina virtual quase à velocidade total. O QEMU do servidor de construção não o
tem, por isso os testes da imagem aí são lentos. Veja [[tests-and-bench#qemu]].

### Superfície em camada (layer surface) {#layer-surface}

Uma superfície Wayland que não é uma janela normal: um programa coloca-a por cima ou ao lado das janelas, como uma
barra ou uma lista no meio do ecrã. Veja [[desktop#switcher]].

### Linger {#linger}

Uma definição do systemd que mantém os serviços próprios de uma pessoa a correr depois de terminar a sessão. O OSYR
retira-a em cada arranque, porque manteria uma pasta pessoal aberta. Veja [[people-and-homes]].

### llama-server {#llama-server}

O programa do projeto llama.cpp que executa um modelo de linguagem e responde por HTTP. O modelo local do OSYR corre
nele, atrás da guarda do modelo. Veja [[model-server]].

### Modelo local {#local-model}

O modelo de linguagem que corre no próprio processador do computador, para que nada saia do computador. O outro tipo de
fornecedor é um remoto. Veja [[assistant#providers]].

### logind {#logind}

A parte do systemd que sabe quem tem sessão iniciada, em que ecrã, e dá à pessoa ativa o teclado, o som e a placa
gráfica.

### LUKS {#luks}

O formato padrão do Linux para uma partição de disco cifrada (o OSYR usa a versão 2, LUKS2). Um OSYR instalado pode pôr
o `/home` num, aberto com a frase-chave de arranque ou a chave de recuperação. Veja
[[install-and-first-start#diskcrypt]].

### mako {#mako}

O programa que mostra notificações no ambiente de trabalho. Veja [[desktop#notify]].

### Manifesto {#manifest}

Duas coisas no OSYR. O **manifesto da imagem** é o pequeno ficheiro de texto assinado que descreve uma versão publicada
(o seu commit, tamanhos, hashes e data de validade); veja [[updates#image-trust]]. Um **manifesto Falken** é o ficheiro
`.json` que instala uma aplicação (o seu nome, descrição e comando); veja [[falken-apps#mcp]].

### MCP {#mcp}

Model Context Protocol: uma forma padrão de um programa oferecer ferramentas a um assistente. Cada aplicação Falken é um
servidor MCP que fala pela sua entrada e saída padrão. Veja [[falken-apps#mcp]].

### Família só de medição {#measure-only}

Uma família do benchmark usada apenas para medir, nunca para treinar, diga o que disser qualquer outro ficheiro (as de
francês, catalão, alemão, italiano e português). Está sempre reservada. Veja [[tests-and-bench#family]].

### Auxiliar de media {#media-helper}

`osyr-call-rtc`, o programa C++ que leva a voz e o vídeo de uma chamada privada com WebRTC e sela cada frame. Veja
[[calls#helper]].

### micpick {#micpick}

O módulo `micpick.py`: o único sítio que decide de que microfone grava cada escuta do OSYR (o escolhido, senão um auricular Bluetooth, senão o predefinido), fixo durante toda a sessão. Novo na v0.72.0. Ver [[everyday-tools]].

### MTP {#mtp}

O modo de transferência de ficheiros de telemóveis e câmaras ligados por cabo. O OSYR não o suporta: um telemóvel nesse modo não se abre como disco, e `osyr disk list` di-lo e aponta para `osyr share` ou uma pen USB. Veja [[everyday-tools#disk]].

### must_change {#must-change}

Uma marca no ficheiro de chave de uma pessoa, definida quando um administrador escolheu a palavra-passe
(`osyr people add`, `osyr people password`). No início de sessão seguinte a pessoa tem de escolher outra palavra-passe
e recebe uma nova frase de recuperação; a mesma escrita limpa a marca. Veja [[people-and-homes#must-change]].

### nftables {#nftables}

O filtro de pacotes do Linux. A firewall do OSYR é um conjunto de regras nftables que deixa sair tudo e entrar só
respostas. Veja [[security-hardening#firewall]].

### OSYR Browser {#osyr-browser}

O navegador web do OSYR: uma compilação própria do código do Firefox, incluída no sistema (app id `osyr-browser`) e
atualizada apenas com uma atualização da imagem. Veja [[falken-apps#firefox]] e [[the-box#other-browser]].

### Sobreposição (overlay) {#overlay}

A pasta `board/osyr/rootfs-overlay/`: os ficheiros próprios do OSYR (scripts, definições, unidades, o código `osyr`)
copiados tal como estão para cima do sistema construído. As atualizações de código substituem estes ficheiros. Veja
[[build-and-image#overlay]].

### PAM {#pam}

Pluggable Authentication Modules: a biblioteca do Linux que os programas de início de sessão usam para verificar uma
palavra-passe e abrir uma sessão, seguindo uma lista de passos escrita em `/etc/pam.d/`. Veja
[[when-you-log-in#pam]].

### PARTUUID {#partuuid}

O nome de uma partição feito da assinatura do disco e do número da partição. Diz-se ao kernel para encontrar a sua raiz
por ele (`root=PARTUUID=...-02` para a ranhura A). Veja [[boot-and-slots#grub]].

### Pessoa {#person}

Uma conta do computador no grupo `osyr-people`, com uma pasta pessoal que só ela pode abrir. Veja
[[people-and-homes#roles]].

### Lugar (place) {#place}

O campo do resultado de uma aplicação que diz onde está realmente a sua janela (área de trabalho e ecrã), lido da árvore do sway e nunca suposto. Novo na v0.72.0. Ver [[the-box]].

### Piper {#piper}

As vozes de som natural com que o OSYR fala, executadas pelo programa sherpa-onnx. Veja [[voice#pieces]].

### PipeWire {#pipewire}

O servidor de som: toda a gravação e reprodução passa por ele. Veja [[voice#pieces]].

### PKCS#11 {#pkcs11}

Uma interface padrão com que um programa usa uma chave guardada por outro. O OSYR Browser identifica-se com um
certificado pessoal através de um módulo PKCS#11 do OSYR, enquanto a chave fica no cofre de palavras-passe. Veja
[[everyday-tools#passwords]].

### PL1 {#pl1}

O nome que a Intel dá ao limite de potência sustentada de um processador: quantos watts pode consumir durante muito tempo. Muitos portáteis trazem-no mais baixo do que o processador permite; `osyr sys power limit` pode subi-lo. Veja [[diagnostics#power-limit]].

### podman {#podman}

O programa que executa contentores como a pessoa, sem root. A caixa usa-o. Veja [[the-box]].

### powercap e RAPL {#powercap}

A interface do kernel (`/sys/class/powercap`, com os domínios RAPL da Intel) para ler e definir os limites de potência de um processador. O OSYR só escreve lá o limite a longo prazo; um computador sem ela (uma máquina virtual, um processador AMD) responde `POWER_LIMIT_UNSUPPORTED`. Veja [[diagnostics#power-limit]].

### Chamada privada {#private-call}

Uma chamada entre OSYRs, ou com qualquer pessoa que abra um link num navegador, sem número de telefone e sem conta. É
cifrada de ponta a ponta: o servidor de chamadas só apresenta os dois lados. Veja [[calls]].

### Privstate {#privstate}

As pastas pessoais do sistema (chaves wifi, emparelhamentos Bluetooth, crontabs, o journal, os prompts guardados do
modelo) mantidas num armazém no `/home` cifrado e montadas no lugar (bind mount) em cada arranque. Veja
[[boot-and-slots#privstate]].

### Relatório de problemas {#problem-report}

O pacote de registos e resultados de testes que o `osyr-diag` junta e, depois de a pessoa dizer que sim, envia ao
recetor do projeto. Deixa de fora chaves e palavras-passe wifi, e das aplicações só leva contagens, nunca uma nota nem
um correio. Veja [[diagnostics#diag]].

### Cabeça do prompt {#prompt-head}

O início do prompt fixo do chat, até à primeira ferramenta de aplicação, guardado como estado próprio (`head-u<uid>-<hash>.bin`) ao lado do prompt inteiro. Novo na v0.72.0. Ver [[assistant#saved-states]].

### Protetor {#protector}

A chave da pasta pessoal selada com um segredo (a palavra-passe ou a frase de recuperação). Um ficheiro de chave tem um
de cada. Veja [[people-and-homes#key-file]].

### Fornecedor {#provider}

Um servidor que responde aos pedidos de chat do assistente: o modelo local, ou um servidor remoto que a pessoa
acrescentou. Veja [[assistant#providers]].

### QEMU {#qemu}

Um programa que finge ser um computador inteiro. Os testes da imagem do OSYR arrancam a imagem nele. Veja
[[tests-and-bench#qemu]].

### Chamada silenciosa {#quiet-call}

Uma chamada a uma ferramenta de uma aplicação que só lê e dá sempre a mesma resposta, e não lê nem o mundo aberto nem o ecrã. Não conta como uma mudança, e se for repetida igual diz-se ao modelo «Same as before». Ainda não publicado. Veja [[assistant#same-as-before]].

### readline {#readline}

A biblioteca com que o bash e outros programas leem uma linha escrita: andar nela, histórico, anular. Veja
[[desktop#editkeys]].

### Chave de recuperação {#recovery-key}

A segunda chave do volume `/home` cifrado, mostrada uma vez pelo instalador. Abre o disco no arranque quando a
frase-chave de arranque se perde. Não é o mesmo que a frase de recuperação de uma pessoa. Veja
[[install-and-first-start]].

### Frase de recuperação {#recovery-phrase}

Catorze grupos de quatro caracteres, mostrados uma vez quando uma pessoa é criada, que abrem a pasta pessoal da pessoa
quando a palavra-passe é esquecida. A frase que um administrador vê ao acrescentar ou repor uma pessoa é temporária: no
primeiro início de sessão da pessoa é substituída por uma frase nova só dela e deixa de funcionar. Veja
[[people-and-homes#recovery]] e [[people-and-homes#must-change]].

### Código de resultado {#result-code}

A palavra inglesa estável com que cada comando `osyr` responde, como `OK`, `NET_NO_LINK` ou `CONFIRM_REQUIRED`. Os
scripts e o modelo atuam sobre ela, não sobre o texto. Veja [[osyr-cli#result]].

### Reversão {#rollback}

Voltar ao sistema da outra ranhura depois de uma atualização de imagem (`osyr update image rollback`), ou repor os
ficheiros da última atualização de código (`osyr update code rollback`). Veja [[updates#trial]].

### Sem root (rootless) {#rootless}

Diz-se de contentores que correm como uma pessoa normal, não como root. Precisam de intervalos de ids de utilizador
livres, guardados em `/etc/subuid` e `/etc/subgid`. Veja [[the-box]].

### Disposição dos ecrãs {#screen-layout}

O que o OSYR recorda de um conjunto de ecrãs ligados: quais estão ligados, o seu modo, escala, rotação e posição, e que
ambientes de trabalho estão em quais. É reposto no início de sessão e quando um ecrã é ligado ou retirado. Veja
[[desktop#screens]].

### Selado {#sealed}

Cifrado de modo a que só quem tem uma chave o possa abrir, e que qualquer alteração seja notada. Os itens de
sincronização, a sinalização das chamadas e as chaves das pastas pessoais são selados. Veja [[sync-and-sharing#keys]].

### seccomp {#seccomp}

Um filtro do kernel que limita as chamadas de sistema que um programa pode fazer. As sessões do benchmark e o ecrã de
início de sessão usam um. Veja [[tests-and-bench#run]].

### Prompt guardado {#saved-prompt}

O estado guardado do prompt fixo do chat: um ficheiro `prefix-u<uid>-<hash>.bin` que o llama-server escreve e volta a ler, para que um arranque não tenha de ler o prompt todo outra vez. Ver [[model-server#saved-prompts]].

### Segundo modelo {#second-model}

Um modelo maior a quem o modelo local pode entregar uma tarefa inteira (a ferramenta `ask_server`), depois de a pessoa
concordar. Veja [[assistant#providers]].

### Contexto de segurança (security context) {#security-context}

Um protocolo Wayland com o qual um compositor como o sway marca como em sandbox os programas que se ligam por um socket
e lhes esconde os protocolos que atuam sobre todo o ambiente de trabalho (escrever pela pessoa, copiar o ecrã, a área de
transferência sem ter o foco). Os programas da caixa recebem um socket assim. Veja [[the-box#view]].

### Chaves do emissor (sender keys) {#sender-keys}

Numa chamada de grupo, as chaves com que cada membro sela a sua própria voz. Mudam quando alguém entra ou sai. Veja
[[calls#group]].

### setuid {#setuid}

Uma marca num programa que o faz correr com os direitos do seu dono (normalmente root) seja quem for que o arranque; o
setgid faz o mesmo para o grupo. O OSYR mantém uma lista curta e fechada deles. Veja [[security-hardening#setuid]].

### Código de configuração {#setup-code}

Um código de uso único que o administrador do servidor de sincronização cria para o espaço de uma pessoa; o primeiro
dispositivo da pessoa junta-se com ele. Veja [[sync-and-sharing#pairing]].

### SFU {#sfu}

Selective forwarding unit: um servidor que recebe a media selada de cada membro numa chamada de grupo e a passa aos
outros, sem chave nenhuma. O do OSYR é o `osyr-sfu`. Veja [[calls#group]].

### SIP {#sip}

O protocolo padrão dos operadores de telefone pela Internet. As chamadas telefónicas normais do OSYR usam-no. Veja
[[calls#sip]].

### Comando com barra {#slash-command}

Uma linha escrita no chat que começa por `/` (`/update`, `/report`, `/voice`). O chat trata dela ele próprio, sem o
modelo. Veja [[assistant#slash]].

### Ranhura (slot) {#slot}

Na maioria das vezes, uma das duas cópias do sistema num disco instalado, A e B: uma corre, uma atualização é escrita na
outra ([[boot-and-slots#slots]]). Também se usa para uma conversa que o llama-server guarda em memória
([[model-server]]), e para um lugar de chave de um volume LUKS ([[install-and-first-start]]).

### Espaço (space) {#space}

Duas coisas no OSYR. A primeira palavra a seguir a `osyr`, um grupo de comandos relacionados como `osyr net` ou
`osyr people` ([[osyr-cli]]). E o armazém de uma pessoa no servidor de sincronização, com um limite de tamanho
([[sync-and-sharing#server]]).

### Marca de desatualização {#stale-mark}

O ficheiro `/var/lib/osyr/accounts-stale` numa ranhura do sistema: diz que a outra ranhura tem contas mais recentes, por
isso o arranque seguinte desta ranhura junta-as primeiro. Veja [[updates#accounts-merge]].

### Frase-chave de arranque {#start-up-passphrase}

A frase-chave do volume `/home` cifrado, escrita em cada arranque de um disco instalado. É o cadeado da casa; cada
pessoa continua a ter a sua própria palavra-passe. Veja [[install-and-first-start]].

### Pen (stick) {#stick}

O OSYR a correr a partir da pen USB onde foi escrito: um sistema, uma pessoa chamada `osyr` com sessão iniciada
automaticamente, sem atualizações de imagem. Compare [[glossary#installed-disk]]. Veja [[boot-and-slots]].

### STUN {#stun}

Um pequeno serviço que diz a um computador o seu endereço de rede público, para que uma chamada possa tentar um
caminho direto. Veja [[calls#who]].

### sudo {#sudo}

O programa que executa um comando como root. No OSYR um administrador usa-o com a sua própria palavra-passe; alguns
comandos exatos podem correr sem uma. Veja [[security-hardening#sudo]].

### sway {#sway}

O programa que desenha o ambiente de trabalho e as suas janelas (um compositor Wayland). Veja [[desktop]].

### swayidle e swaylock {#swaylock}

O swayidle executa comandos depois de o computador estar inativo; o swaylock é o bloqueio de ecrã que ele arranca.
Veja [[login-and-session#lock]].

### Limpeza (sweep) {#sweep}

`osyr-homekey sweep`: retira do kernel a chave da pasta pessoal de cada pessoa que não tem sessão iniciada. Veja
[[people-and-homes#sweep]].

### sysctl {#sysctl}

Uma definição do kernel em execução, como `kernel.kptr_restrict`. O OSYR define uma lista delas em cada arranque. Veja
[[security-hardening#sysctl]].

### Turno contaminado {#tainted-turn}

Um turno em que o assistente leu texto que outra pessoa pode ter escrito (um correio, uma página web). Num turno
contaminado algumas ações perguntam outra vez à pessoa mesmo que ela tenha dito "sempre" antes. Veja [[when-you-ask]].

### Fusão de três vias {#three-way-merge}

Comparar a versão antiga entregue de um ficheiro, a sua versão nova e a cópia em disco, para saber o que a versão
alterou e o que a pessoa alterou. As atualizações de código e de imagem usam-na para as definições. Veja
[[updates#code]].

### Token {#token}

Duas coisas no OSYR. Um pedaço de uma palavra, a unidade em que um modelo de linguagem lê e escreve texto e em que o seu
contexto é contado ([[model-server]]). E um token de confirmação ([[glossary#confirmation-token]]).

### Ferramenta, chamada de ferramenta {#tool}

Uma ferramenta é algo que o modelo pode pedir para executar: o comando `osyr`, a shell, a capacidade de uma aplicação
Falken. Uma chamada de ferramenta é o pedido do modelo para executar uma; uma guarda decide se corre. Veja
[[assistant#tools]].

### Rasto (trace) {#trace}

A linha que cada ferramenta do OSYR escreve sobre cada execução em `~/.local/state/osyr/tools.log`: o que correu, como
terminou, quanto tempo demorou, nunca o que a pessoa escreveu. Veja [[diagnostics#trace]].

### Teste (trial) {#trial}

O primeiro arranque de uma versão do sistema recém-instalada. Só é mantida se alguém iniciar sessão e o ambiente de
trabalho e o modelo funcionarem; caso contrário o arranque seguinte volta à versão anterior. Veja [[updates#trial]].

### TURN {#turn-relay}

Um repetidor de último recurso que passa a media selada de uma chamada quando os dois lados não conseguem chegar um ao
outro diretamente. Veja [[calls#turn]].

### Turno {#turn}

Tudo desde uma pergunta da pessoa até à resposta final do assistente, com todas as chamadas de ferramentas pelo meio.
Veja [[assistant#turn]].

### tty1 {#tty1}

A primeira consola de texto do computador. No OSYR o início de sessão é mostrado lá, mesmo quando a imagem é gráfica.
Veja [[login-and-session#terms]].

### uaccess {#uaccess}

Uma etiqueta num dispositivo (som, câmara, gráficos) que dá acesso só à pessoa cuja sessão está ativa no ecrã. Veja
[[security-hardening#devices]].

### Variante {#variant}

Uma conversa concreta tirada de uma família do benchmark. A variante *n* é sempre o mesmo sorteio, por isso dois modelos
são comparados nas mesmas conversas. Veja [[tests-and-bench#family]].

### Verificador {#verifier}

`bench/verify.py`, que julga uma conversa do benchmark a partir do estado da máquina antes e depois dela e da conversa
guardada, nunca do que o assistente afirma. Veja [[tests-and-bench#verify]].

### Vetor de versões {#version-vector}

Uma pequena tabela "dispositivo: quantas alterações fez", guardada com cada item sincronizado para saber qual de duas
versões é mais nova ou se estão em conflito. Veja [[sync-and-sharing#cycle]].

### Vista {#view}

Uma janela que mostra à pessoa o documento ou a lista de uma aplicação Falken e se atualiza sozinha; o assistente só
recebe um resumo curto. Veja [[falken-apps#views]].

### Wayland {#wayland}

O protocolo entre os programas e o ecrã no ambiente de trabalho do OSYR. Veja [[desktop]].

### WebRTC {#webrtc}

A forma padrão de os navegadores enviarem voz e vídeo diretamente entre dois computadores. As chamadas privadas do OSYR
usam-na. Veja [[calls#who]].

### Janela da frente (window in front) {#window-in-front}

A janela que a pessoa tinha à frente quando um pedido começou, registada pelo chat a partir dos próprios eventos de foco
do sway, nunca nomeada pelo modelo. A ferramenta `front` lê só essa. Veja [[voice-anywhere#front]].

### WirePlumber {#wireplumber}

O programa que escolhe os dispositivos de som e guarda os seus volumes para o PipeWire. Arranca com o gestor da pessoa; o OSYR arranja a sua pasta de estado no início de sessão, e um guião do WirePlumber mantém a caixa longe do microfone. Veja [[login-and-session#user-units]].

### X-Wing {#x-wing}

Uma troca de chaves que combina o X25519 clássico com o ML-KEM-768 pós-quântico, para que o tráfego gravado fique
seguro mesmo contra um futuro computador quântico. As chamadas privadas e o emparelhamento da sincronização usam-na.
Veja [[calls#handshake]].

### Zona {#zone}

Nas guardas, o tipo de lugar em que um caminho está (por exemplo um sítio escondido, um ficheiro de início de sessão,
um ficheiro do sistema), que decide se o assistente o pode ler ou escrever. Veja [[guards#zones]].

### zram {#zram}

Espaço de swap que vive na memória, comprimido, para que um computador sem partição de swap possa comprimir a memória
pouco usada em vez de bloquear. Veja [[boot-and-slots#zram]].
