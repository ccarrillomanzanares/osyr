---
id: login-and-session
title: O ecrã de início de sessão, a sessão e o ecrã de bloqueio
short: Início de sessão e sessão
summary: Quem inicia sessão e como: o osyr-getty no tty1, o ecrã de início de sessão do greetd desenhado num terminal, as pilhas PAM, o osyr-session a arrancar o sway, os serviços próprios da pessoa depois de a pasta pessoal abrir, terminar a sessão e o ecrã de bloqueio.
commit: c938481d
---

## Porque existe esta peça {#why}

Depois de o computador arrancar, alguém tem de decidir quem pode usá-lo e depois arrancar o ambiente de trabalho dessa
pessoa. No OSYR isto tem de funcionar em três situações diferentes:

- na **pen USB**, onde há uma pessoa, `osyr`, e nenhuma palavra-passe: o ambiente de trabalho deve simplesmente
  aparecer;
- num **disco instalado**, onde cada pessoa tem uma palavra-passe e um home cifrado ([[people-and-homes]]): um ecrã de
  início de sessão tem de listar as pessoas, verificar a palavra-passe e passá-la ao programa que abre o home;
- quando algo **se estraga** (sem placa gráfica, o ecrã gráfico falha): tem de continuar a haver uma forma de entrar.

Um segundo trabalho fica ao lado do primeiro: quando uma pessoa se afasta da secretária, ou o computador adormece, o ecrã
tem de bloquear, e o ecrã bloqueado tem de dizer o que fazer.

O desenho é uma cadeia de pequenos programas, cada um com um só trabalho e confiando o menos possível. O acontecimento
inteiro, passo a passo, está contado em [[when-you-log-in]]; este capítulo explica cada peça da cadeia e onde vive.

## A cadeia num relance {#chain}

| Peça | Ficheiro | Corre como | Trabalho |
| --- | --- | --- | --- |
| `osyr-getty` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}} | root | decide como as pessoas iniciam sessão no tty1, arranca o greetd, vigia-o, recorre ao início de sessão em texto |
| greetd | {{file:package/greetd/greetd.mk}} | root, depois a pessoa | o daemon de início de sessão: fala com o PAM e arranca a sessão |
| `osyr-greeter` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} | `osyr-greeter` | o ecrã em si: cage e foot, a lista de nomes, o campo da palavra-passe |
| `login.py` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} | os dois lados | o que o ecrã e as consolas partilham: o aspeto, as palavras, o cliente do greetd |
| pilhas PAM | {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} e outras | dentro do greetd | verificam a palavra-passe, contam falhas, abrem a sessão |
| `osyr-session` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} | a pessoa | o primeiro programa da sessão: avisos, depois o sway |
| `osyr-console` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} | a pessoa | a janela que o sway abre primeiro: perguntas do primeiro arranque, depois o assistente |
| o ecrã de bloqueio | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py}}, swaylock | a pessoa | o ecrã quando está inativo ou a dormir |

### Palavras usadas aqui {#terms}

- **tty1** é a primeira consola de texto. No OSYR é onde o início de sessão é mostrado, mesmo quando a imagem nela é
  gráfica.
- **greetd** é um pequeno daemon de início de sessão. Não desenha nada: um programa separado (o "greeter") pede-lhe,
  através de um socket local, que inicie sessão a alguém.
- **PAM** é a biblioteca do Linux que executa as verificações de um início de sessão: uma lista de módulos num ficheiro
  em `/etc/pam.d/`.
- **cage** é um ecrã gráfico mínimo que mostra um programa em ecrã inteiro. **foot** é um terminal. O ecrã de início de
  sessão é um programa de texto desenhado dentro do [[glossary#foot|foot]] dentro do [[glossary#cage|cage]].
- **sway** é o ambiente de trabalho ([[desktop]]); **swaylock** é o programa que o bloqueia.

## Decidir como iniciar sessão: osyr-getty {#getty}

Num Linux normal, um programa chamado `agetty` mostra "login:" no [[glossary#tty1|tty1]]. O OSYR muda isso com um
drop-in do systemd, {{file:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/autologin.conf}}: executa
`osyr-getty` no lugar de `agetty`, com `Restart=always` e `RestartSec=0`, para que, quando termina, o systemd o arranque
logo de novo. É assim que o ecrã de início de sessão volta depois de uma pessoa terminar a sessão.

`osyr-getty` é um script de shell. A sua primeira decisão é **instalado ou não**: o disco conta como instalado quando
`/etc/osyr/install.conf` existe ou `/etc/fstab` monta `/home`.

- Não instalado (a pen USB): executa `agetty --autologin osyr`. É o comportamento antigo, sem alterações.
- Instalado: sempre com palavra-passe, com uma pessoa ou várias.

Para um disco instalado, escolhe depois o ecrã (`screen_choice`): gráfico, ou o início de sessão em texto com uma
razão. O início de sessão em texto é escolhido quando a linha do kernel tem `osyr.login=text`, quando já aconteceu uma
falha gráfica neste arranque (`/run/osyr/greeter-failed`), quando faltam o [[glossary#greetd|greetd]], o greeter, o
cage, o foot ou a configuração, quando a conta `osyr-greeter` não existe, ou quando ninguém está na lista. As mesmas
decisões podem ser escritas sem mudar nada: `osyr-getty --decide`, `--decide-screen`, `--people` e `--home` (os testes
e o `osyr-hwtest` usam-nas).

Quem está na lista vem de `listed`, que chama `multiuser.people()` ([[people-and-homes#roles]]). Lê apenas
`/etc/passwd` e `/etc/group`, nunca o interior de um home. Se não encontrar ninguém (uma máquina cujas contas perderam o
grupo), recorre aos nomes que `install.conf` dá em `ADMINS=` e `LOGIN_USER=`.

:::why
Toda a falha acaba no início de sessão em texto simples, nunca numa consola sem palavra-passe e nunca num computador
trancado. É por isso que o `osyr-getty` é um script de shell com poucas dependências: é a última linha de defesa, por
isso tem de funcionar quando os programas Python, os gráficos ou o greetd não funcionam.
:::

### Antes de o ecrã aparecer {#getty-before}

Para o caminho gráfico, `graphical()` faz estes passos por ordem:

1. Espera por uma placa gráfica a sério, até `GPU_WAIT` = 45 segundos (`gpu_ready`). Salta o framebuffer simples do
   firmware (`simpledrm`, `efifb`...) porque em alguns computadores o controlador a sério o substitui poucos segundos
   depois, e um ecrã desenhado no antigo morre. Se nada mais aparecer, usa o framebuffer simples; se não houver placa
   nenhuma, desiste (código 2).
2. Executa `sweep`: `osyr-homekey sweep` (limitado a `SWEEP_WAIT` = 30 segundos) retira as chaves de todos os que não
   têm sessão iniciada ([[people-and-homes]]).
3. Executa `close_homes`: cada pasta pessoal fica com modo 0700, e as pastas do próprio OSYR lá dentro também são
   fechadas (`ownfolders.py`). Nada é lido dentro de um home.
4. Escreve a lista de nomes em `/run/osyr/login-users` (`write_users`).
5. Remove as marcas antigas de pronto, de sessão e de recuperação, e arranca o greetd com
   {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.

### Vigiar o ecrã {#getty-watch}

Depois o `osyr-getty` fica e vigia o greetd. Espera pelo **ficheiro de pronto** do ecrã; se o ecrã não apareceu em
`SHOW_WAIT` = 180 segundos, pára o greetd. Depois disso, de 2 em 2 segundos verifica que o ficheiro de pronto foi
tocado nos últimos `STALE` = 60 segundos (o ecrã toca-lhe de 5 em 5 segundos, `HEARTBEAT` no `osyr-greeter`). Um
ficheiro desatualizado quer dizer que o ecrã bloqueou: o greetd é parado. Enquanto uma pessoa tem sessão iniciada, o
**ficheiro de sessão** do ecrã existe e a vigilância fica em pausa. Quando o ficheiro de pronto volta depois de uma
sessão, os homes das pessoas são varridos de novo e a lista é reescrita.

Se o greetd termina ou é parado, o `osyr-getty` regista porquê (`no-graphics-card`, `cannot-write-run`,
`greetd-ended-N`, `screen-not-shown`, `screen-stopped`) em `/run/osyr/greeter-failed`, termina os processos que
sobraram do ecrã (`loginctl terminate-user osyr-greeter`), põe o tty1 de volta em modo de texto, escreve "the login
screen is not available (why); log in here." (o ecrã de início de sessão não está disponível (porquê); inicie sessão
aqui.) e executa `agetty`.

Há um caso que não é uma falha: **"Forgot your password?"** (Esqueceu-se da palavra-passe?). Quando a pessoa o escolhe,
o ecrã escreve o seu ficheiro de recuperação e termina. O `osyr-getty` vê-o e executa a consola de recuperação neste
mesmo tty, como root (`recover_console` em `login.py`, veja abaixo). Depois sai, e o systemd arranca-o de novo, por isso
o ecrã volta.

## O greetd e a sua configuração {#greetd}

O greetd é construído pelo [[glossary#buildroot|Buildroot]] a partir de {{file:package/greetd/greetd.mk}} (versão
0.10.3, só o daemon, escrito em Rust). A sua configuração, {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}},
diz estas coisas: usar o terminal virtual 1; usar o serviço [[glossary#pam|PAM]] `greetd` para a sessão da pessoa;
executar `/usr/lib/osyr/osyr-greeter` como o utilizador `osyr-greeter` com o serviço PAM `greetd-greeter`. O greetd
não é um serviço systemd próprio: o `osyr-getty` arranca-o como filho.

### A conta própria do ecrã {#greeter-account}

O ecrã de início de sessão corre como `osyr-greeter` (uid 970, `board/osyr/users.txt`): sem palavra-passe, sem home,
shell `/bin/false`. Mais três ficheiros o limitam:

- {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}}: o greetd abre a sessão desta conta sem perguntar nada,
  mas chama na mesma o passo de credenciais do PAM. A pilha só tem êxito para `osyr-greeter`
  (`pam_succeed_if.so user = osyr-greeter`), por isso nenhuma outra conta pode iniciar sessão desta forma.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/user-970.slice.d/osyr-greeter.conf}}: sem rede IP
  (`IPAddressDeny=any`), no máximo 400 MB de memória e 128 tarefas, e só dispositivos de terminal, gráficos e entrada.
- {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-greeter.conf}}: cria `/run/osyr-greeter` (modo 0750), a pasta de
  trabalho do ecrã, e põe cada home em `/home` com modo 0700.

{{file:board/osyr/rootfs-overlay/etc/systemd/logind.conf.d/osyr-greeter.conf}} define `KillUserProcesses=yes`: quando
uma sessão termina, nada desse utilizador fica a correr. Para o utilizador do ecrã isto limpa; para as pessoas trabalha a par do
`osyr-homekey close`, que termina ele próprio os programas delas antes de trancar o home
([[people-and-homes#sweep]]).

## O ecrã: osyr-greeter {#greeter}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} é um ficheiro Python com três modos.

**O lançador** (sem argumento, `launch`). Primeiro aplica um filtro às suas próprias chamadas de sistema
(`restrict_sockets` em `login.py`): a partir daí, ele e tudo o que arranca só podem criar sockets Unix e netlink, e o
`io_uring` é recusado. O netlink é como o ecrã lê o nome da wifi ao kernel sem qualquer rede IP (`wifi_ssids`). Depois
lê o aspeto, escolhe a disposição do teclado, pergunta ao `osyr-gpu-probe` se a placa gráfica funciona (se não,
`WLR_RENDERER=pixman`, desenhar com o processador) e arranca
`cage -d -s -- foot -c /etc/osyr/greeter/foot.ini ... osyr-greeter --screen`. Se o cage falha, tenta mais uma vez,
desenhando com o processador (pixman): quando falhou antes de o ecrã aparecer, ou quando a placa gráfica desapareceu
debaixo de um ecrã que já tinha aparecido. As opções do foot levam as cores da pessoa; o ficheiro
{{file:board/osyr/rootfs-overlay/etc/osyr/greeter/foot.ini}} tem o tipo de letra, o modo de ecrã inteiro e um fundo
escuro de recurso.

**O ecrã** (`--screen`, classe `Screen`). Lê as pessoas com `login.login_users()`, mostra o logótipo como imagem sixel
(uma forma de desenhar uma imagem num terminal), os nomes, o campo da palavra-passe, o relógio, a versão e o nome da
rede. As setas ou o Tab escolhem um nome; Enter no último item, "Forgot your password?", termina o ecrã de propósito.
No campo cada caracter aparece como um asterisco, e Esc volta à lista. Em Enter, `Screen.submit` chama `login.login()`
e, depois da terceira palavra-passe errada, espera (`login.backoff`: 5, 10, 15 ... no máximo 30 segundos, além da
própria demora do PAM). Cada passo vai para o journal (etiqueta `osyr-greeter`), nunca a palavra-passe.

O ecrã volta a ler a lista de pessoas a cada `PEOPLE_EVERY` = 2 segundos: a `screen` é dado `login.login_users` como `people`, por isso uma pessoa adicionada ou retirada com `osyr people` aparece sem reiniciar o computador. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter#Screen.refresh_users}} mantém a lista anterior quando a nova está vazia (assim há sempre alguém com quem entrar) ou é igual. Se a pessoa cuja palavra-passe está a ser escrita for retirada, o ecrã volta à lista; a escolha fica no mesmo nome. Se a lista não puder ser lida, isso é escrito no diário uma vez por tipo de erro e a lista fica como estava.

**A pré-visualização** (`--preview THEME ACCENT LANG`): o mesmo ecrã sem o greetd. {{file:scripts/login-preview.sh}}
executa-o num contentor para fazer as imagens dos ecrãs de início de sessão e de bloqueio para a documentação
(precisa de Docker e não faz parte da imagem).

### O que o ecrã partilha com o resto: login.py {#login-py}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} contém o que tanto o ecrã como as consolas de texto
precisam. Além da imagem do logótipo, desenhada com o Pillow, só usa a biblioteca padrão e os módulos do próprio OSYR.

- **O espelho.** O ecrã tem de se parecer com o ambiente de trabalho da pessoa (tema, destaque, língua, teclado), mas
  nunca deve ler o home de uma pessoa. Por isso, a própria sessão da pessoa copia quatro definições para um ficheiro do
  sistema, `/var/lib/osyr/login-look.conf` (`MIRROR`). O programa
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-sync}} fá-lo em cada início de sessão (o `osyr-session`
  executa-o em segundo plano), e os comandos do aspeto chamam `login.sync_later` depois de cada alteração. `sync`
  escreve através do auxiliar de root `osyr-settings-root login-look`, e `mirror_text` recusa tudo o que esteja fora
  das listas fixas, por isso nada do que uma pessoa escreve chega ao ficheiro. `read_mirror` lê-o estritamente: tudo o
  que for desconhecido passa a predefinição. Antes do primeiro início de sessão, `screen_look` toma a língua de
  `/etc/locale.conf` e o teclado do mapa de teclas da consola.
- **As palavras.** `WORDS` contém as mensagens do ecrã em sete línguas; `colours` contém a paleta de cada aspeto
  ([[desktop]]).
- **O cliente do greetd.** `Greetd` fala com o socket do greetd (`$GREETD_SOCK`): um comprimento de 4 bytes na ordem de
  bytes da máquina, depois JSON. `login()` faz uma tentativa: `create_session`, depois `post_auth_message_response`
  com a palavra-passe, depois `start_session` com o comando `/usr/bin/osyr-session --login`. Devolve `ok`, `wrong` ou
  `error`. Uma pergunta a que este ecrã não consegue responder (um pedido visível, um segundo segredo) cancela a
  sessão.
- **As consolas de texto à volta de um início de sessão** (veja "Quando algo está mal com o home ou com a
  palavra-passe" abaixo).

## As verificações: as pilhas PAM {#pam}

As pilhas PAM são listas de linhas; cada linha nomeia um módulo e diz o que fazer com a sua resposta. O OSYR traz
estas:

| Ficheiro | Usado por | Nota |
| --- | --- | --- |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} | a sessão da pessoa através do ecrã de início de sessão | a verificação completa, abaixo |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/login}} | a consola de texto e o início de sessão automático da pen | a mesma pilha que `greetd` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}} | a sessão própria do ecrã | só tem êxito para `osyr-greeter` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/system-auth}} | `passwd`, `chpasswd` e as ferramentas shadow | `pam_unix` simples |

Dois inícios de sessão a usar uma pilha querem dizer que verificam sempre da mesma maneira. Em `greetd` e `login` a
ordem é:

1. **auth**: `pam_faillock preauth` (a conta está bloqueada?); se sim, o `pam_exec` executa `osyr-login-locked` e o
   início de sessão pára; depois o `pam_unix` verifica a palavra-passe; uma errada é contada (`authfail`), uma certa
   limpa a contagem (`authsucc`); depois o `pam_osyr_home stash` guarda a palavra-passe em memória para o passo da
   sessão. Os saltos `[success=1 ...]` contam linhas de um tipo; os testes recalculam-nos (`tests/login_cases.py`).
2. **account**: não bloqueada nem caducada; a pessoa está no grupo `osyr-people`; e o `pam_osyr_home check` olha para o
   seu [[glossary#key-file|ficheiro de chave]]. Se faltar, não recusa o início de sessão: `check` passa, o `open`
   abaixo não consegue abrir o home, e a sessão abre trancada (`osyr-session --locked-home` di-lo).
3. **password**: para uma pessoa, uma mudança de palavra-passe através do PAM é negada (`pam_deny`), porque mudá-la
   tem também de reembrulhar a chave do home: isso só o `osyr-homekey` faz.
4. **session**: limites, ambiente (incluindo a língua de `/etc/locale.conf`), `pam_systemd` (regista a sessão no
   [[glossary#logind|logind]] e cria `/run/user/<uid>`) e por fim `pam_osyr_home open`, que desbloqueia o home. O
   módulo está explicado em [[people-and-homes]].

{{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}} define o bloqueio: `deny = 10` palavras-passe erradas
em `fail_interval = 900` segundos bloqueiam a conta durante `unlock_time = 300` segundos. O root nunca é bloqueado. A
contagem está em `/run/faillock`, por isso um reinício limpa-a.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-locked}} escreve a mensagem de "bloqueado" na língua da pessoa
(lida do espelho, nunca do home), escreve uma linha no registo do sistema e termina sempre com 1.

## A sessão: osyr-session e osyr-console {#session}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} é um script de shell que corre duas vezes num início de
sessão.

- **`osyr-session --login`**: o que o greetd arranca. Vive em `/usr`, não no home da pessoa, por isso pode correr mesmo
  quando o home não abriu. Se `OSYR_HOME_LOCKED=1` (definido pelo módulo PAM), mostra o aviso "your home could not be
  opened" (o seu home não pôde ser aberto) e termina. Depois a sua função `forced_change` executa os passos do primeiro
  início de sessão: se `OSYR_MUST_CHANGE=1` (um administrador criou ou repôs a palavra-passe), uma palavra-passe da
  própria pessoa e uma frase de recuperação da própria pessoa (`forced_change_main`; deixá-lo vazio ou esgotar as
  tentativas termina a sessão); caso contrário, se o ficheiro de lembrete `~/.local/state/osyr/phrase-due` existir,
  apenas a frase ainda em dívida (`phrase_due_main`, que nunca termina a sessão). Depois exporta
  `OSYR_MUST_CHANGE=done`, para que nada corra duas vezes, e arranca a shell de início de sessão da pessoa.
- **`osyr-session`** (a partir de `~/.bash_profile` no tty1): lê a língua da pessoa, cria `~/.local/state/osyr` com
  modo 0700, atualiza os ficheiros de shell (`osyr-skel-sync`), arranca `osyr-login-sync` e `osyr-notices show` em
  segundo plano, espera pela placa gráfica, executa `osyr-gpu-probe` (sem um controlador 3D utilizável define
  `WLR_RENDERER=pixman`, porque as threads do processador são precisas para o modelo) e arranca
  `sway -c /etc/sway/config`. Se o sway falha com "Found 0 GPUs" ou "Failed to create renderer", tenta uma vez mais. O
  registo é `~/.local/state/osyr/sway.log` (abaixo, "Um registo que se mantém pequeno"). Como termina está em "Terminar a sessão" abaixo.
- **`osyr-session --first-login`**: só os passos do primeiro início de sessão, para um início de sessão numa **consola
  de texto** (tty2, a linha série, o início de sessão em texto do tty1).
  {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-home.sh}}, que o `/etc/profile` lê antes dos ficheiros próprios
  da pessoa, executa-o quando o módulo PAM definiu `OSYR_MUST_CHANGE=1` ou o lembrete `phrase-due` existe; deixar a
  palavra-passe vazia (ou Ctrl+D) termina a sessão, como no ecrã. Ctrl+C e Ctrl+\ são ignorados durante estes passos (o
  ficheiro arranca o auxiliar a partir de uma subshell que os ignora, e depois faz `exec`): uma shell de início de
  sessão cujo filho morresse com Ctrl+C deixaria de ler `/etc/profile` e daria uma shell, o que saltaria a mudança.
  Quando o módulo PAM definiu `OSYR_HOME_LOCKED=1`, o mesmo
  ficheiro escreve em vez disso o aviso "home could not be opened", vai para `/` e deixa a consola aberta, porque um
  administrador pode precisar dela para reparações. Não faz nada num terminal gráfico (`WAYLAND_DISPLAY` definido),
  numa shell que não é interativa, ou depois de `OSYR_MUST_CHANGE=done`.

Os dois caminhos, o `osyr-session --login` do ecrã (depois de `forced_change`) e o `osyr-home.sh` numa consola de texto com a pasta pessoal aberta (depois desses passos, se os houve), arrancam o `osyr-user-units` em segundo plano (abaixo).

#### Um registo que se mantém pequeno: osyr-logcap {#logcap}

O `sway.log` guarda a saída do sway e a saída de erros de cada programa que o sway arranca. Depois de uma retoma da
suspensão, um erro gráfico repetiu-se 18 567 vezes, 3,7 MB numa tarde. Por isso o `osyr-session` arranca o sway através
do {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-logcap}} (código em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logcap.py}}), na sua função `run_sway`:

- uma linha é comparada sem a sua marca de hora e com os números apagados (`key_of`); as primeiras `REPEAT_FIRST` (5)
  vezes é escrita tal como chegou, depois só é contada, e uma linha "(the next line repeated, N more times so far: ...)" é
  escrita quando a contagem chega a 10, 100, 1000..., e "(a line repeated N more times in all: ...)" no fim para as outras;
- o ficheiro deixa de crescer em `CAP` (1 MiB; uma linha, com o nome do registo, di-lo); as últimas `TAIL_LINES` (200) linhas continuam em `sway.log.tail`,
  reescrito a cada poucos segundos e no fim, de modo que o fim de uma sessão longa continua lá;
- o registo é um ficheiro da própria pessoa (0600, nunca seguido através de uma ligação); uma escrita que falha para o
  registo, nunca o sway. SIGTERM, SIGHUP, SIGINT e SIGQUIT são passados ao sway.

O código de saída é o do sway, de modo que as novas tentativas acima continuam a funcionar. O `osyr-logcap` cria um
ficheiro "pronto" logo que o sway arrancou: uma falha antes disso (o ajudante falta ou não consegue correr, ou o código
125, o registo não se pôde abrir) é do próprio ajudante, e o `osyr-session` arranca então o sway a escrever ele mesmo o
ficheiro, como antes. Depois de o sway arrancar, esta alternativa nunca o arranca uma segunda vez.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} é o que o sway executa na sua primeira janela
([[desktop]]): arranca o `osyr-firstboot` e, se terminou, o assistente `osyr-chat` ([[assistant]]) num ciclo. Sair do
assistente oferece Enter para o abrir de novo, ou `shell` para ficar num terminal. Desde a v0.76.0 o que foi escrito ou colado
antes dessa proposta, ou antes de se abrir uma shell, é deitado fora (`drop_waiting`), e uma linha colada espera pelo Enter.

### Os serviços próprios da pessoa: osyr-user-units {#user-units}

O `pam_systemd` arranca o gestor de utilizador do systemd da pessoa (`systemd --user`) e espera por ele, e só depois o
`pam_osyr_home open` junta a chave da pasta pessoal, uns três segundos mais tarde. Quando o gestor arranca, lê as suas
pastas de unidades e calcula o que o `default.target` quer: com a pasta pessoal ainda fechada não consegue ler
`~/.config/systemd/user`. Assim, os serviços e temporizadores que uma pessoa tinha feito, as ligações de
`systemctl --user enable` (também a unidades fornecidas em `/usr/lib/systemd/user`, como `osyr-call-ring` ou
`osyr-sync.timer`), cada `osyr schedule` e `~/.config/environment.d` eram invisíveis ao iniciar sessão, e uma unidade
fornecida cuja condição olha para a pasta pessoal (`osyr-call.service`) era saltada. Visto num portátil a 17 Dec 2026:
duas unidades ativadas só arrancaram depois de um `systemctl --user restart` à mão.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-user-units}} (código em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py}}) repara isso depois de a pasta pessoal abrir. Corre
como a pessoa, nunca como root, e nunca quando `OSYR_HOME_LOCKED=1`:

1. `systemctl --user daemon-reload`: o gestor volta a ler as suas pastas, as ligações e o `environment.d`.
2. `to_start` percorre o que o `default.target` puxa (Wants, Requires, Upholds) através de cada unidade que corre ou
   ainda espera para arrancar, e fica com cada unidade que este gestor **nunca** arrancou: inativa, sem trabalho em
   fila e com `InactiveExitTimestampMonotonic` igual a 0 (o systemd guarda esse tempo ao recarregar).
3. Um `systemctl --user start --no-block` para cada uma dessas unidades, de modo que uma que nem sequer pode ser posta
   na fila (requer uma unidade que não existe) falha sozinha. `names_of` lê os nomes desfazendo as aspas do systemd: um
   nome escapado, como a instância de um modelo feita com `systemd-escape`, chega entre aspas duplas com a barra
   invertida dobrada.
4. O `wireplumber_state` arranja as definições de som. O WirePlumber (o programa que escolhe os dispositivos de som e
   guarda os seus volumes) arranca com o gestor, antes de a pasta pessoal abrir; não conseguia criar
   `~/.local/state/wireplumber` ("Required key not available") e não voltava a tentar, de modo que os volumes, o nível
   do microfone e o dispositivo predefinido eram esquecidos em cada início de sessão (visto num portátil com a v0.72, 22
   de dezembro de 2026). Agora a pasta é criada aqui (0700), e o WirePlumber é reiniciado **uma vez** (`--no-block`) só
   quando o journal da sua execução atual (o seu `InvocationID`, lido por `journal_has_failure`) mostra essa falha
   (`WP_FAILED`). Sem falha no journal, é deixado em paz, de modo que um início de sessão posterior no mesmo arranque
   nunca reinicia um WirePlumber saudável. O WirePlumber do ecrã de início de sessão pertence a outra conta e não é
   tocado.

Nada arranca duas vezes: uma unidade que corre, um oneshot que já correu, uma unidade que falhou e uma que a pessoa
parou têm todas um tempo e são deixadas em paz. Um simples `systemctl --user start default.target` foi testado e
posto de parte: voltava a correr um oneshot já terminado e não arrancava os temporizadores novos, porque o
`timers.target` já estava ativo. Dois inícios de sessão no mesmo momento revezam-se com um trinco em
`$XDG_RUNTIME_DIR/osyr`. O resultado é uma linha `user-units` em `tools.log` ([[diagnostics]]); um erro nunca para o
início de sessão. Arrancado a partir da árvore, por exemplo por um teste no computador de um programador, não faz nada
a menos que o teste o peça (`OSYR_USER_UNITS_TREE=1`), por isso nunca toca no gestor do próprio programador.

Corre uma vez por início de sessão: a primeira shell de entrada exporta `OSYR_USER_UNITS=started`, de modo que um
`bash -l` aninhado ou uma janela de tmux não o voltam a correr, e `sudo -i` (root) nunca o corre. A linha `user-units`
de `tools.log` leva só contagens, por exemplo `ok OK "3 started, 0 failed, 0 skipped"`, ou `partial PARTIAL` quando
uma unidade falhou; skipped conta os nomes que não são nomes de unidade, e ", walk cut" diz que o limite de 1000
unidades cortou o percurso. ", wireplumber restarted" (ou "restart_failed") é acrescentado quando o passo 4 o reiniciou. Se nem sequer o código do OSYR se pode carregar, o programa deixa mesmo assim
`user-units fail IMPORT` através de `osyr-trace`. `osyr-call-ring` e `osyr-sync.timer` têm uma secção `[Install]` para
que `enable` funcione, e continuam desligados para todos graças a {{file:board/osyr/rootfs-overlay/etc/systemd/user-preset/10-osyr.preset}}.

### Terminar a sessão {#logout}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-logout}} (código em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py#main}}) é o que Super+Shift+E executa ([[desktop]]), e
também pode ser escrito no lançador (Super+D). Pergunta primeiro, na língua da pessoa, com o menu do lançador
(`osyr-menu`): "Cancel" é a primeira linha, depois "Log out", depois os títulos das janelas abertas (`windows()` lê a
árvore do sway; no máximo `MAX_LISTED` = 8, depois "and N more"), porque o seu trabalho não guardado se perde. Escape
ou "Cancel" não muda nada. Em "Log out", `close_browser()` faz primeiro com que o OSYR Browser feche as suas janelas por ordem enquanto ainda têm um ecrã, para que possam voltar da próxima vez ([[the-box#other-browser-quit]]): espera no máximo 15 segundos, nada quando esse navegador não está a correr, e uma falha é escrita no registo (`BROWSER_STILL_RUNNING`, `BROWSER_QUIT_FAILED`) mas nunca impede o fim da sessão. Desde a v0.76.0, o ficheiro de marca nomeado a seguir já está escrito antes disso (`mark()`), para que o que se fecha não seja registado como fechado. Depois, `leave()` escreve um ficheiro de marca, `$XDG_RUNTIME_DIR/osyr/logout` (modo
0600, nunca através de uma ligação) e executa `swaymsg exit`; se o sway não o aceita, a marca é removida outra vez e um
aviso diz que a sessão continua aberta. Um `exit` falhado conta na mesma como aceite se o sway já não responde logo a seguir (`sway_answers()` pergunta `swaymsg -t get_version` até três vezes): o sway muitas vezes termina antes de enviar a resposta a `exit`, e sem isto a marca seria removida mesmo com a sessão a fechar. `osyr-logout --now` salta a pergunta. Fora do ambiente de trabalho recusa
(saída 2, `NOT_IN_DESKTOP`).

Quando o sway termina, o `osyr-session` decide o que aconteceu. Remove qualquer marca antiga antes de o sway arrancar e
mede quanto tempo o sway correu:

| Como o sway terminou | O que o `osyr-session` faz |
| --- | --- |
| a marca existe (um ficheiro verdadeiro, não uma ligação) | a pessoa terminou a sessão: sai |
| código de saída 0 depois de pelo menos `QUICK` = 10 segundos (`OSYR_SESSION_QUICK`): `swaymsg exit` escrito à mão, o logind a terminar a sessão | o mesmo: sai |
| num computador instalado (`/etc/osyr/install.conf` existe): o sway correu pelo menos 10 segundos e depois falhou (um erro) | diz "the desktop stopped" (o ambiente de trabalho parou) com o caminho do registo, escreve um rasto (`session crash-end`), espera 5 segundos e sai: a sessão termina, o home fecha-se e o ecrã de início de sessão volta |
| o sway falhou ao arrancar ou terminou em menos de 10 segundos, ou qualquer falha na pen USB | uma shell no tty1 com o caminho do registo e "Type 'exec osyr-session' to retry" (escreva 'exec osyr-session' para tentar de novo), a única forma de reparar, nunca um ciclo de início de sessão |

Um ambiente de trabalho que terminou sem o `osyr-logout` (a segunda e a terceira linhas) não fechou primeiro o navegador. Esse navegador está então a terminar sozinho e a anotar as suas janelas abertas, por isso o `osyr-session`
espera por ele (`browser_quit`, os mesmos 15 segundos no máximo) antes de sair, já que o fim da sessão para todos os
programas de uma vez. Depois do `osyr-logout` não espera segunda vez. Quando o computador é desligado ou reiniciado, uma
unidade do sistema faz este trabalho antes de as sessões serem paradas ([[the-box#other-browser-quit]]).

Como o `~/.bash_profile` arrancou o `osyr-session` com `exec`, a sua saída termina o início de sessão: o PAM fecha a
sessão (`osyr-homekey close` termina os programas da pessoa e retira a chave do home, a não ser que ela tenha outra sessão aberta, [[people-and-homes#sweep]]) e o
greetd mostra de novo o ecrã de início de sessão, que o `osyr-getty` vê como o ficheiro de pronto a voltar (veja
"Vigiar o ecrã"). Na pen USB, o início de sessão automático arranca o ambiente de trabalho outra vez.

Um erro num computador instalado termina a sessão, porque uma shell deixada no tty1 com o home aberto seria uma forma
de contornar o ecrã de bloqueio (um sway que falha debaixo do swaylock). Um ambiente de trabalho que nunca chegou a
arrancar continua a receber a shell, pois é a única forma de reparar a partir do ecrã; não há ciclo, porque o ecrã de
início de sessão volta a pedir a palavra-passe. Na pen USB toda a falha recebe a shell: o seu início de sessão
automático arrancaria outra vez e outra vez um ambiente de trabalho que falha. Antes da v0.60.0,
Super+Shift+E executava `swaymsg exit` e deixava sempre uma shell no tty1, com a sessão iniciada, para quem viesse a
seguir.

## Quando algo está mal com o home ou com a palavra-passe {#consoles}

Quatro pequenos ecrãs de texto vivem em `login.py`, na língua do ecrã, como programas de terminal simples (`Console`
lê uma resposta com um limite de tempo e sem eco para os segredos; o eco é desligado antes de a pergunta ser mostrada, por isso o que se escreve depois de ela
aparecer não é mostrado nem perdido):

| Ecrã | Arrancado por | Quando | O que faz |
| --- | --- | --- | --- |
| `locked_main` | `osyr-session --locked-home` | o home não abriu | di-lo e espera por Enter; a sessão termina |
| `forced_change_main` | `osyr-session` | a palavra-passe foi definida por um administrador (`OSYR_MUST_CHANGE=1`) | pede a palavra-passe atual e a nova (duas vezes; a mesma outra vez é recusada, `SAME_PASSWORD`), depois chama `osyr-homekey passwd`, depois mostra a nova frase de recuperação da própria pessoa e pede dois grupos de volta (`own_phrase_step`, [[people-and-homes#must-change]]); 5 tentativas |
| `phrase_due_main` | `osyr-session` | uma frase de recuperação ainda em dívida (`phrase-due`) | pede a palavra-passe, `osyr-homekey recovery` faz uma frase nova, mostrada e escrita de volta; se for deixado vazio, volta no início de sessão seguinte; 3 tentativas; nunca termina a sessão |
| `recover_console` | `osyr-getty`, como root | "Forgot your password?" | pede o nome, a frase de recuperação e uma palavra-passe nova e chama `osyr-homekey recover`; 3 tentativas |

Antes de recuperar quem quer que seja, `recover_account_ok` pergunta à pilha de conta `osyr-recover` do PAM
({{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, [[people-and-homes]]) se a conta pode ser recuperada, através
da biblioteca C com `ctypes`. Depois de uma recuperação com êxito, `reset_faillock` limpa a contagem de falhas, para que
as tentativas erradas da palavra-passe esquecida não bloqueiem a nova. Os segredos vão só para a entrada padrão do
auxiliar e nunca são registados.

## O ecrã de bloqueio {#lock}

O mesmo aspeto é usado outra vez quando o ecrã bloqueia. O bloqueio acontece em três situações:

| Quando | Quem pede | Ficheiro |
| --- | --- | --- |
| tempo de inatividade (20 minutos por predefinição) | `swayidle`, arrancado pelo `osyr-idle` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} ([[desktop]]) |
| uma tecla, ou o bloqueio do logind (a tampa, `loginctl lock-session`) | `osyr-idle lock-now` (Super+Ctrl+L), `osyr-idle lock-fast` | o mesmo |
| antes de cada suspensão | `osyr-sleep-lock`, executado pelo systemd | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-sleep-lock}} |

Os três acabam da mesma maneira: o `osyr-idle` executa `osyr-lockimage` e depois o `swaylock` com o aspeto da pessoa
({{file:board/osyr/rootfs-overlay/etc/swaylock/config}} para o aspeto escuro predefinido; os outros aspetos têm o seu
ficheiro em `/etc/osyr/theme/`). O `swaylock` é construído a partir de {{file:package/swaylock/swaylock.mk}} (versão
1.8.6, PAM ativado).

**A imagem.** O swaylock desenha um anel mas nenhum texto. Para dizer à pessoa o que fazer,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-lockimage}} chama `lockscreen.render`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py#render}}), que desenha uma imagem com o Pillow na
disposição do ecrã de início de sessão: o logótipo, o nome da pessoa, o lugar do anel, "Locked · Type your password and
press Enter." (Bloqueado · Escreva a sua palavra-passe e prima Enter.) e uma linha em baixo com a versão, a hora do
bloqueio e a rede. O texto está em sete línguas (`WORDS`). Não mostra nada privado. A hora é o momento do bloqueio, não
um relógio em direto, e di-lo ("Locked at 14:32"). Se o desenho falhar, o `osyr-idle` bloqueia sem a imagem: um
bloqueio nunca espera por uma imagem.

:::why
Podia-se alterar o swaylock para desenhar um relógio e texto. A explicação do próprio módulo para não o fazer: o
swaylock é o programa que guarda a sessão, por isso uma alteração nele (código C) arrisca deixar a pessoa diante de um
ecrã sem forma de entrar. Uma imagem separada, feita por um pequeno programa Python e mostrada por um swaylock sem
alterações, mantém a guarda pequena. O preço é que o relógio não é em direto.
:::

**Está bloqueado?** `lockscreen.is_locked` falha fechado: diz "bloqueado" se o ficheiro de marca
`$XDG_RUNTIME_DIR/osyr/locked` existir, se um swaylock desta pessoa estiver a correr, ou se não conseguir saber. O
leitor de ecrã ([[desktop]]) usa-o para nunca ler em voz alta o que está por trás do bloqueio.

**Bloquear antes de suspender.** O gancho "before sleep" do próprio swayidle não pode funcionar aqui: sem o polkit, o
logind não dá à pessoa um inibidor de suspensão, por isso o bloqueio vinha depois de acordar. Em vez disso,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-sleep-lock.service}} corre como root antes de `sleep.target`
(puxado por {{file:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/osyr-sleep-lock.conf}}). O programa
encontra cada sway de uma pessoa (uid 1000 ou mais), pede a cada um, como essa pessoa, que execute
`osyr-idle sleep-lock`, e espera até o swaylock escrever o seu ficheiro de pronto com um swaylock desse ambiente de
trabalho a correr (`Desktop.locked`). Se não for possível pedir ao sway, usa `loginctl lock-sessions`. Espera no máximo
`WAIT` = 8 segundos (`OSYR_SLEEP_LOCK_WAIT`); depois o computador suspende na mesma, e o journal diz "screen NOT
locked": um portátil a 3 % não deve morrer acordado.

## Quando a memória acaba {#memory}

Quando um portátil fica sem memória, o núcleo termina o programa com a pontuação mais alta: o seu tamanho mais o seu
`oom_score_adj`. Num portátil de 7 GB com sete separadores do navegador, terminou uma vez o som e o barramento de
mensagens da sessão antes da página web grande que ocupava a memória, porque o systemd dá 200 a todos os serviços do
utilizador. Agora cada tipo de programa tem o seu lugar, escrito em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/memorder.py}}: primeiro o OSYR Browser (800, posto pelo seu lançador, como o motor do editor de diagramas e o modelo de embeddings), depois a caixa (700), os
modelos (600 e 500), os serviços normais do utilizador e o que a pessoa ou o assistente executam (100), os serviços do sistema (0) e por fim a sessão (-100) e o
bloqueio do ecrã (-200). Ao arrancar, o navegador escreve 0 para o seu próprio processo principal, por isso o seu 800
é-lhe dado uma segunda vez quando já está a funcionar: ao navegador da pessoa pelo anfitrião nativo da extensão
([[falken-apps#firefox]]), à cópia do editor de Diagramas por um pequeno programa do editor ([[falken-apps#drawio]]).
As alterações posteriores feitas pelo próprio navegador estão desligadas por política.

Um programa pode subir o seu valor, e baixá-lo só até um chão que o root deu a um dos seus pais. Por isso os chãos são
postos do lado do sistema: o início de sessão no tty1 a -200 ({{dir:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/}}), o gestor de utilizador da pessoa a -100
({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-memorder.conf}}), o valor por omissão dos serviços do utilizador a 100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user.conf.d/}}), e o barramento de mensagens, o PipeWire e o
WirePlumber a -100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user/}}). O `osyr-session` põe o sway a -100 antes de o arrancar, e o `osyr-idle` põe o swaylock a
-200. Se o swaylock terminar mesmo assim, o sway mantém o ecrã bloqueado, e o `osyr-idle` arranca um bloqueio novo,
que fica com o bloqueio.

Tudo o que o sway arranca herda o seu -100, por isso os programas que a pessoa ou o assistente executam sobem para 100 ao arrancar (`memorder.at_least`): o terminal (`osyr-term`, exceto o que corre o chat), o lançador (`osyr-menu`), cada comando `osyr`, as linhas de comando do assistente e as aplicações Falken. Assim um programa descontrolado termina antes dos modelos e da sessão, nunca depois.

O **systemd-oomd**, que pode agir antes de o núcleo ter de escolher, mantém os seus limites em {{dir:board/osyr/rootfs-overlay/etc/systemd/oomd.conf.d/}}
(swap 90 % cheio, ou parado à espera de memória 40 % do tempo durante 15 segundos) para as unidades que peçam para ser
vigiadas. Nenhuma unidade do OSYR o pede, por isso quem escolhe é o núcleo. O `oom.txt` do relatório de problemas
([[diagnostics#diag]]) diz o que um ou outro terminou.

## O que isto protege, e o que não protege {#limits}

- O ecrã de início de sessão não pode ler um home e não tem rede IP; o seu aspeto vem de uma cópia do sistema de quatro
  definições.
- As palavras-passe erradas são limitadas pelo faillock (10 em 15 minutos, 5 minutos de espera) e pelas esperas do
  próprio ecrã.
- Uma falha do início de sessão gráfico acaba sempre num início de sessão em texto com palavra-passe, nunca numa
  consola aberta.
- A pen USB **não tem palavra-passe**: a sua única pessoa tem sessão iniciada automaticamente. É deliberado (veja
  [[people-and-homes]]).
- A contagem do faillock é guardada em `/run`, por isso reiniciar o computador limpa-a.
- O bloqueio antes de suspender espera no máximo 8 segundos. Se o sway não responder a tempo, o computador suspende
  desbloqueado, e só o journal o regista.

Todo o caminho numa história: [[when-you-log-in]]. O ambiente de trabalho que arranca no fim: [[desktop]].
