---
id: voice-anywhere
title: Voz em qualquer lado: a janela da frente e o prompt flutuante
short: Voz em qualquer lado
summary: Como o premir para falar, o modo de conversa e um prompt flutuante (Super+A) chegam ao assistente a partir de qualquer janela: a janela da frente congelada pelo sistema, a ferramenta front, perguntas feitas onde a pessoa está e turnos que deixam o ambiente de trabalho como estava.
commit: be28ecde
---

## Porque existe esta peça {#why}

O assistente vive numa janela de chat no primeiro espaço de trabalho. Até à v0.70.0, uma pessoa que falasse com o premir
para falar a partir de outra janela recebia uma resposta falada, mas qualquer pergunta que o assistente tivesse de fazer
("posso fazer isto?") só podia ser respondida no terminal do chat, e algumas ferramentas levavam a pessoa para outro
espaço de trabalho. Uma pessoa que não pode falar nem ouvir não tinha maneira nenhuma de perguntar sem ir ao chat.

Esta peça torna o assistente utilizável a partir de qualquer janela, em quatro partes:

1. **A janela da frente** é registada pelo sistema quando um pedido começa, nunca nomeada pelo modelo.
2. **A ferramenta `front`** deixa o modelo olhar para essa janela, só quando a pessoa se refere ao ecrã ("este email",
   "o que tenho aqui"), e só através do leitor da própria aplicação e das suas regras.
3. **O prompt flutuante** (Super+A) é uma pequena janela por cima de qualquer outra, onde a pessoa escreve ao assistente
   e lê as suas respostas: a mesma conversa do chat.
4. **Os turnos de fora ficam quietos**: um pedido feito enquanto a pessoa não está no chat não muda nenhum ambiente de
   trabalho nem nenhum foco, a não ser que a pessoa tenha pedido para ver algo.

Tudo continua a acontecer no processo do chat (`osyr-chat`, [[assistant]]): é o único sítio onde a conversa vive. A
própria voz é explicada em [[voice]].

:::why
Todas as partes seguem uma regra: o que o sistema sabe (que janela tinha o foco, que teclas a pessoa premiu) é de
confiança; o que uma página, um email ou o modelo dizem não é. Por isso a janela é congelada a partir dos eventos do
próprio sway, a ferramenta não tem argumentos, e uma pergunta só é respondida por uma tecla que a pessoa prime numa
janela que o chat arrancou.
:::

## A janela da frente {#front}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py}} guarda o registo. O seu
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#Watcher}} é uma thread do chat que executa
`swaymsg -t subscribe` e guarda, a cada momento, a última janela com foco que não é nem a do chat nem a do prompt
flutuante (os seus pids ficam de fora). Quando um pedido começa, o chat copia essa janela para ele (`Watcher.freeze`):

| Pedido | Quando a janela é congelada |
| --- | --- |
| premir para falar | ao premir a tecla: `osyr-voice start` envia ao chat `FRONT_SIGNAL` (`SIGRTMIN+6`) |
| modo de conversa | no início de cada enunciado (`on_speech` do `Talk`, [[voice#talk]]) |
| o prompt flutuante | quando o Super+A o abre |
| escrito no chat | ao premir Enter |

O registo congelado (`Snapshot`) nomeia a janela pelo id de contentor do sway, pelo seu pid com a hora de arranque do pid
e pelo seu id de aplicação. Quando é lido mais tarde e qualquer um dos três difere, a resposta é `FRONT_GONE`. Um
programa pode, no máximo, fazer o chat congelar o foco real do sway nesse momento; nada pode escrever uma janela no
registo.

`front.is_away` decide se um pedido é **de fora**: um pedido por voz, ouvido ou do prompt cuja pessoa não estava na
janela do chat quando foi congelado. Escrito no chat nunca é de fora. O chat sozinho no ecrã conta como estar no chat (`query_both` di-lo mesmo quando não há
outra janela), e quando não se pode perguntar nada ao sway a pessoa é dada como estando no chat: nunca o prompt por
predefinição.

### A janela congelada nos comandos do chat {#front-env}

Novo na v0.72.0. A janela congelada ([[glossary#front-window-freeze]]) responde também a «move esta janela para a área de trabalho 2». Antes de cada comando `osyr app`, o `osyr-chat` põe a janela do pedido no ambiente do comando como `OSYR_FRONT_WINDOW` (`FRONT_ENV`; é retirada primeiro, para que um valor velho nunca fique). O valor é feito por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#to_env}}: o id do contentor, o pid, a hora de arranque do pid e o app id ou a classe X11, como JSON, nunca um título, ou `none` quando não havia janela. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#from_env}} lê-o de novo como um `Snapshot`, e `still_there` verifica outra vez que o id, o pid, a sua hora de arranque e o app id continuam os mesmos antes de `osyr app move front` ou `osyr app where front` ([[the-box#desktops]]) tocarem em algo; se não, a resposta é `APP_FRONT_GONE`. A partir do chat nunca se usa o foco em direto: quando o comando corre pode ser a própria janela do chat. Fora do chat (um comando num terminal) a variável não existe e usa-se o foco em direto, sem contar as janelas do próprio terminal. `osyr-chat` retira de novo a variável logo que a chamada acaba (`_run_osyr_args`), de modo que nada mais do que arranca a herda, e `app run` deixa-a fora dos programas que arranca.

## A ferramenta `front` {#front-tool}

O chat oferece sempre ao modelo uma ferramenta `front`. Não leva argumentos e destina-se a frases que se referem ao ecrã. O
`tool_front` do chat chama {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/front.py#describe}}, que funciona por esta
ordem:

1. Nenhuma janela congelada (a pessoa estava no chat): `FRONT_NONE`. Uma segunda chamada no mesmo turno: `REPEATED`.
2. O ecrã está bloqueado: `FRONT_LOCKED`. Algo privado está no ecrã (a janela do cofre, uma palavra-passe mostrada, um
   segredo, o vídeo de uma chamada; os códigos de `passwords/onscreen.py`): `FRONT_GUARDED`.
3. A janela desapareceu ou mudou: `FRONT_GONE`.
4. `classify` classifica a janela: uma do próprio OSYR (o cofre, a janela do segredo, o vídeo de uma chamada, a pergunta
   da reunião, um prompt flutuante que o chat não arrancou, qualquer id `osyr-` ou `falken-` que não esteja provado ser
   o que nomeia) nunca é lida (`FRONT_OWN`); um terminal nunca é lido (`FRONT_TERMINAL`); uma janela da caixa ou de outro
   programa não tem leitor (`FRONT_NO_READER`). Uma janela com um dos app id do navegador é o navegador (esses ids ficam fora da regra de `osyr-`); qualquer programa se pode atribuir um, por isso o passo 5 verifica que processo é.
5. Uma vista Falken (uma janela que uma aplicação abriu para mostrar algo) é lida de novo através da capacidade de
   leitura da própria aplicação. O navegador é lido através de `browser tabs` e `browser read`, só quando a última janela
   do navegador que foi olhada, tal como a ligação do navegador a conhece, é do mesmo processo que a congelada. O título
   do separador tem também de ser o início do título da janela; sem o teu sim para ver a lista de separadores não há
   título para comparar antes da leitura, por isso verifica-se depois, e se não coincidir o texto é deitado fora
   (`FRONT_MISMATCH`; uma janela privada não tem separador atual). Como qualquer leitura de uma página, precisa do teu
   sim ([[assistant#after-firefox]]); sem ele a resposta é `FRONT_NOT_ALLOWED`.

O passo 5 nunca lê a janela em si: a árvore do sway, o `/proc` e o ficheiro de pedido de uma vista só dizem **qual** é a
janela. O conteúdo vem de `run_app` ([[assistant]]), por isso aplicam-se todas as regras de uma chamada a uma aplicação:
a pergunta para um fornecedor de fora, a pergunta de envio depois de um preenchimento do cofre, e a marca de conteúdo de
fora no fim do resultado, que contamina o turno. O título de um programa só é dado a um modelo local, marcado como
conteúdo de fora, e nunca o de um navegador.

Cada chamada deixa uma linha ténue no chat, também no prompt e no aviso de fora (`visible_line`):
`[looked at: Mail]`, `[looked at: a terminal (not read)]`, `[could not look: the screen is locked]`. Um olhar que a
pessoa não pediu vê-se. O registo guarda só códigos, nunca um título nem o texto de uma página.

A ferramenta `front` é recusada num turno que já leu conteúdo de fora (um email, uma página, uma nota: o
`sess.read_outside` do agente, também num turno do modo de conversa): a resposta é `FRONT_AFTER_OUTSIDE` e a linha
`[not looked at: this request already read outside text]`. Um olhar para o ecrã tem de vir das palavras da própria
pessoa, não de um texto que o modelo acabou de ler.

## Os turnos de fora deixam o ambiente de trabalho como estava {#away}

Quando um turno é de fora, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.application_env}} dá a
cada chamada a uma aplicação `FALKEN_STAY=1` no seu ambiente (nunca herdado do próprio do chat). O OSYR Browser abre
então e muda de separador sem levar a pessoa ao seu espaço de trabalho, a não ser que a chamada diga que a pessoa pediu
para o ver (`screen=true`; [[falken-apps]]). O `osyr app run` traz a pessoa de volta ao espaço de trabalho em que estava
quando um programa falha ao arrancar ([[the-box#app]]). A resposta do Super+Espaço é falada como antes; com o prompt
fechado, um turno de voz de fora mostra também dois avisos calmos (`ask.notice_heard`, `ask.notice_answer`). Estes
avisos não levam nenhuma palavra da conversa (um aviso viaja numa linha de comandos que outras contas podem ler): o
primeiro diz "O OSYR ouviu-te.", o segundo "Resposta pronta: Super+A mostra-a.", com no máximo o nome que o próprio
OSYR dá à aplicação que a ferramenta `front` olhou (`[Mail]`, nunca um título). Durante uma partilha de ecrã, uma
gravação do ecrã ou atrás do bloqueio, o primeiro não é mostrado e o segundo não leva nome.

## O prompt flutuante {#prompt}

O Super+A executa `osyr-voice ask`, que envia ao chat `ASK_SIGNAL` (`SIGRTMIN+7`). Sem nenhum chat aberto, um aviso di-lo.
O {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py#Server}} do chat abre então a janela, ou dá o foco à que já
está aberta:

1. Recusa enquanto o ecrã está bloqueado, e fecha a janela quando o bloqueio aparece.
2. Termina primeiro uma janela em ecrã inteiro (`end_fullscreen`), para que o prompt nunca fique escondido por baixo de
   uma página que desenha um falso, e a barra mostra `● ASK` enquanto o prompt verdadeiro está aberto (o `osyr-status`
   pergunta a `ask.live_window`).
3. Faz um socket na pasta de execução escondida (`$XDG_RUNTIME_DIR/osyr/`, 0700) e um token aleatório, escreve o token num ficheiro 0600 aí, e arranca o
   {{file:board/osyr/rootfs-overlay/usr/bin/osyr-ask}} numa janela do foot (id de aplicação `osyr-ask`) só com o caminho
   desse ficheiro no seu ambiente (`OSYR_ASK_TOKEN_FILE`), nunca o token e nunca na linha de comandos. A janela lê o ficheiro
   uma vez e remove-o (`_take_token`), de modo que nada do que o foot arranque depois o tem.
4. Aceita um só interlocutor: um processo do mesmo utilizador, por baixo da janela do foot que arrancou, que diga o token
   (comparado em tempo constante). Qualquer outro é fechado e registado.

A janela mostra as últimas três trocas (`HISTORY_EXCHANGES`), depois o turno tal como vai sendo escrito. Cada linha
escrita é posta em fila para o chat como uma mensagem `prompt` (`Server.line`) e tratada como as palavras escritas da
pessoa. Uma linha que parece uma palavra-passe é recusada e não é enviada. Só alguns comandos do chat funcionam lá
(`SLASH_OK`: `/new`, `/talk`, `/look`, `/stop` e mais alguns). O `/stop`, o Ctrl+C no prompt (enviado como `/stop`) e o `/talk off` atuam logo, como no chat, e
nunca ficam em fila (`control_line` no `osyr-chat`). Os outros, e
toda a palavra-passe ou segredo, precisam da janela do próprio chat, e o prompt di-lo. O texto enviado à janela é limpo
duas vezes (pelo chat e pelo `osyr-ask`): só chegam ao terminal caracteres imprimíveis, nunca uma sequência de controlo,
marcação ou uma ligação. Escape numa linha vazia fecha-o. O texto colado nele é uma só linha e nunca se envia sozinho, e Ctrl+Z e Ctrl+Y anulam e refazem o que escreve ([[desktop]]).

## As perguntas vão para onde a pessoa está {#questions}

O `where_person` do chat decide onde se faz uma pergunta de consentimento: no terminal do chat enquanto a janela do chat
tem o foco, como antes; senão, no prompt flutuante (`ask_in_prompt`, aberto se for preciso), com a regra de teclas do
cofre de palavras-passe ([[everyday-tools]]; as teclas premidas ou coladas antes da pergunta são deitadas fora primeiro):

- uma letra aleatória por escolha (`KEYS`; nunca Y, N nem outras letras fáceis de premir por hábito);
- uma letra só conta premida sozinha, depois de a janela ter tido o foco e 2 segundos sem teclas;
- Escape é não, e qualquer outra tecla premida sozinha é não (`wait_alone(other=True)`; a janela do próprio cofre mantém a
  sua regra), de modo que uma letra não se descobre a tentar teclas; 60 segundos sem resposta (`QUESTION_WAIT`) também é
  não. Uma pergunta recusada por outra tecla ou pelo limite de tempo não é feita outra vez nesse pedido (é respondida não
  até ao pedido seguinte da pessoa, `Server.new_turn`);
- o texto escrito nunca responde, nem uma voz: o modo de conversa diz só as palavras fixas "Há uma pergunta à espera
  numa janela do ecrã."

O texto da pergunta, que pode levar um comando ou palavras de uma página, é desenhado num bloco em que cada linha começa
por `│ `, no máximo 8 linhas (`QUESTION_LINES`); as escolhas são linhas do próprio OSYR fora dele, de modo que um texto não
pode desenhar uma escolha. Escrever durante uma pergunta não responde a nada; o prompt diz que há uma pergunta à espera.
Depois da resposta, um prompt aberto só para a pergunta fecha-se, e um que estava aberto devolve o foco à janela que o
tinha. O terminal do chat imprime para onde a pergunta foi e a resposta.

## O que isto não faz {#limits}

- O modelo nunca escolhe a janela que lê, e lê no máximo uma janela por turno.
- Os terminais, as janelas da caixa, as janelas do próprio OSYR e o ecrã de bloqueio nunca são lidos; uma janela privada do navegador não tem separador atual e não é lida.
- O código a que a pessoa diz sim (um script, um interpretador) corre como a pessoa e ainda podia escrever no prompt ou
  enviar um sinal ao chat; a guarda da shell recusa tais linhas vindas do próprio assistente e pergunta pelas restantes
  ([[guards]]).
- Alguns comportamentos precisam de um ambiente de trabalho real para serem verificados (uma pergunta enquanto a pessoa
  escreve numa página, uma resposta longa no prompt); o `docs/VOICE-ANYWHERE.md` lista-os.
