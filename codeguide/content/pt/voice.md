---
id: voice
title: Voz: ouvir, falar e conversar
short: Voz
summary: Premir para falar, ditado e a conversa de mãos livres: gravação com o PipeWire, whisper.cpp para as palavras, vozes Piper através do sherpa-onnx para as respostas.
commit: 1bdfbf54
---

## Porque existe esta peça {#why}

O OSYR é pensado para pessoas que podem não querer escrever. Por isso o assistente pode ouvir e pode falar de volta.
Duas regras moldam todo o código:

- **A fala nunca sai do computador.** O reconhecimento (som para texto) e a síntese (texto para som) correm sempre
  localmente, mesmo quando o modelo do chat é um fornecedor de fora: só o texto vai para ele (veja o cabeçalho de
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}}). O áudio não é guardado.
- **Tem de funcionar num computador lento e antigo.** Grande parte do código é sobre não esgotar um processador de quatro
  núcleos: uma transcrição de cada vez, modelos mantidos carregados, prioridades baixas, medir o computador e escolher
  uma forma mais leve.

Há três formas de falar, e uma forma de ouvir a resposta.

| Forma | Como a inicia | O que acontece às suas palavras |
| --- | --- | --- |
| Premir para falar | mantenha **Super+Espaço**, fale, solte | o texto vai para o chat aberto como se o tivesse escrito |
| Ditado | mantenha **Super+Ctrl+Espaço**, fale, solte | o texto é escrito na janela que tem o foco |
| Conversa | **Super+Alt+Espaço**, ou `/talk` no chat | mãos livres: o chat ouve o tempo todo e responde em voz alta |
| (o `/voice` do chat) | escreva `/voice`, fale, prima Enter | como premir para falar, mas grava até Enter |

As três teclas estão definidas em {{file:board/osyr/rootfs-overlay/etc/sway/config}} e todas chamam o programa
{{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} (veja [[desktop]] para saber como o [[glossary#sway|sway]]
associa teclas).

## As peças {#pieces}

| Peça | O que é |
| --- | --- |
| **PipeWire** | o servidor de som do sistema. Toda a gravação e reprodução passa por ele (`pw-record`, `pw-play`). |
| **whisper.cpp** (`whisper-cli`, `whisper-server`) | transforma fala em texto. Construído por {{dir:package/whisper-cpp/}}, instalado em `/opt/whisper`. |
| Vozes **Piper**, executadas pelo **sherpa-onnx** | transformam texto em fala natural. Construído por {{dir:package/sherpa-onnx/}}, que instala só o programa `sherpa-onnx-offline-tts` e a sua biblioteca. |
| **espeak** | uma pequena voz robótica: o recurso para uma língua sem voz Piper, e a voz "rápida". |
| **Cancelador de eco** | um módulo do PipeWire que retira a própria voz do assistente do que o microfone ouve. |

Dois pacotes só fazem o hardware funcionar: {{dir:package/sof-bin/}} instala o firmware de áudio da Intel (SOF) em
`/lib/firmware/intel`, e {{dir:package/alsa-ucm-conf/}} instala os perfis UCM do ALSA (as descrições que dizem ao
sistema como o chip de som de um portátil está ligado). Sem eles, alguns computadores não mostram microfone.

O pacote do whisper leva uma correção (patch), `0001-server-listen-on-a-unix-socket.patch`: o `whisper-server` original
escuta numa porta TCP a que qualquer utilizador local ou página web podia chegar, e tem um pedido `/load` que podia
trocar o modelo. O patch acrescenta `--unix PATH`: um socket que só o seu dono pode abrir, sem `/load` e sem ficheiros
estáticos.

## Premir para falar, passo a passo {#ptt}

O programa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} tem estes comandos: `start`, `stop`, `dictate`,
`talk`, `transcribe FILE` (para testes) e `serve`. Cada pressão é um processo, arrancado pelo sway.

1. **Tecla premida: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}})
   permite uma gravação de cada vez. `voice.start()` arranca o `pw-record` a 16 kHz, mono, 16 bits e escreve o número do
   seu processo num ficheiro pid na pasta de execução (`/run/user/<uid>`). Só então silencia a voz do próprio OSYR
   (`stop_speaking`): os comentários dizem que num computador lento tudo o que pode esperar vai depois do gravador.
2. **O whisper começa a carregar enquanto fala.** `ensure_server()` arranca `osyr-voice serve` em segundo plano. Esse
   processo ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) executa o `whisper-server` num socket
   na pasta de execução, com o modelo carregado, e mantém-no durante `IDLE_S` (300 segundos) depois da última pressão.
   Usa todos os núcleos menos um (no máximo 4: `threads()`) com nice 4, para que o servidor de som fique com um núcleo e
   o modelo local não seja esgotado. Se o modo de conversa já tem um servidor a correr, usa-se esse.
3. **Tecla solta: `osyr-voice stop`.** `ptt.stop()` pára o gravador. Uma gravação mais curta que `MIN_SECONDS` (0,6 s,
   em `voice.py`) é largada. Se a tecla foi solta antes de a pressão ter sequer arrancado o gravador (um toque muito
   rápido), um ficheiro de marca `osyr-voice.released` diz à pressão para desistir.
4. **Esperar a sua vez.** `ptt.queue()` dá a cada transcrição um bilhete e serve-as por ordem, uma de cada vez. O
   comentário dá a razão: dois `whisper-cli` com quatro threads em quatro núcleos levaram 31 s e 20 s para 2 s de fala
   que sozinha leva 5 s.
5. **Transcrever.** `voice.whisper()` usa o servidor carregado se houver um, senão executa `whisper-cli` (que carrega o
   modelo de cada vez). Corta o contexto de áudio do whisper para o comprimento do clipe (`fit_ctx` em `talk.py`; o
   whisper, de outra forma, codifica sempre 30 segundos) e desliga o seu recurso de temperatura, que transformou um
   ciclo em 36-56 s.
6. **Escolher a língua.** `voice.transcribe_()` segue esta ordem: a língua que definiu com
   `osyr audio voice language`; senão aquela de que o whisper esteve certo da última vez (`heard` em `voice.json`) ou a
   do sistema; para um clipe mais curto que `SHORT` (5 s), ou num computador medido como lento, essa língua é dada
   diretamente. Um clipe mais longo é detetado, e lido outra vez na língua esperada quando o whisper não tem certeza de
   outra. Com `osyr audio voice detect on`, cada frase é detetada e respondida na sua própria língua.
7. **Entregar.** `voice.deliver()` escreve `{"text", "lang"}` em `osyr-chat.inbox` na pasta de execução e envia
   `SIGUSR1` ao chat (o seu pid está em `osyr-chat.pid`). Se uma mensagem anterior ainda não foi lida, as palavras novas
   são acrescentadas depois dela. Se nenhum chat está aberto, ouve "No chat window is open." (Nenhuma janela de chat
   está aberta.) ([[assistant]] explica o que o chat faz com isso; [[when-you-speak]] segue o caminho todo.)

Cada pressão deixa uma linha no registo de ferramentas (`voice start`, `voice stop`) com números e palavras fixas, nunca
as palavras que disse: quanto tempo a tecla esteve premida contra o áudio guardado, tempo até ao primeiro áudio, que
whisper respondeu, a espera na fila. Códigos como `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`,
`NO_CHAT` dizem como terminou.

:::note
Se a transcrição demorou mais de `SLOW` (15 s, em `voice.py`), um aviso diz-lhe uma vez que existe
`osyr audio voice listen fast`: o modelo "rápido" (whisper base, 60 MB, descarregado para a sua pasta e verificado por
SHA-256) é cerca de duas vezes mais rápido com mais erros. A predefinição é o modelo da imagem (whisper small).
:::

## Ditado {#dictation}

`osyr-voice dictate` faz os passos 3 a 6 e depois escreve o texto com o `wtype` na janela em foco em vez de o entregar
ao chat (`dictate()` em `osyr-voice`). Nada é entregue se o texto estiver vazio (`NOTHING_HEARD`).

## Falar: `voice.speak()` {#speak}

Qualquer parte do OSYR que precise de dizer algo chama `speak()` em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}: as respostas do chat, lembretes, avisos de
bateria. Nunca bloqueia. O que faz:

- **Salta** se o premir para falar está a gravar (`VOICE_MIC_OPEN`): o microfone não deve ouvir o OSYR.
- **Escolhe o motor** com `tts_engine()`: o [[glossary#piper|Piper]] se a língua tem uma voz em
  `/usr/share/osyr/models/piper/<língua>` e a escolha da pessoa (`osyr audio voice engine auto|natural|fast`) o
  permite; em `auto`, usa-se o [[glossary#espeak|espeak]] quando o modo de conversa mediu o Piper como demasiado lento
  aqui (`TTS_SLOW_S`, `TTS_SLOW_RTF` em `talk.py`).
- **Arranca um grupo de processos de voz** e regista-o em `.../osyr/speaking`. Uma voz nova corta as mais antigas
  (`stop_speaking`), exceto um aviso (`wait=True`), que espera até `WAIT_MAX` (30 s) pela voz atual.
- **Com o Piper**, a resposta é cortada em frases (`sentences()`) e escrita num ficheiro, e
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper}} lê-as uma a uma: enquanto uma toca através do
  `pw-play`, a seguinte é sintetizada, por isso a fala começa em um par de segundos mesmo para uma resposta longa. Uma
  frase que toca demasiado tempo (uma placa de som que deixa de aceitar amostras) é cortada por `timeout`.
- **Com o espeak**, o texto nunca está numa linha de comandos (qualquer utilizador o podia ler em `/proc`): é escrito
  num ficheiro privado, aberto, e o ficheiro é apagado antes de a voz arrancar.
- **Quando a voz termina**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done}} escreve uma linha no
  registo de ferramentas (motor, língua, tempo, código de saída, o fim dos erros mas nunca o texto dito) e, em caso de
  falha, deixa uma palavra para que o chat o diga uma vez à pessoa ("The voice (piper/espeak) could not speak", a voz
  (piper/espeak) não conseguiu falar).

## O modo de conversa {#talk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} é o maior ficheiro desta peça (cerca de 3300 linhas). O
processo do chat é o seu dono: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) só é ligado e
desligado pela pessoa. `Talk._start()` faz isto, por ordem:

1. Se uma chamada usa o microfone, não arranca (as chamadas tomam o microfone, veja [[calls]]).
2. Pára o whisper carregado do premir para falar (dois modelos não caberiam na memória de um computador pequeno).
3. **Verificação de velocidade** (`speed_check`): transcreve uma frase de teste e guarda o resultado em
   `talk-speed.json` (em `~/.local/state/osyr`). Até `FAST_ENOUGH` (3,5 s) usa-se o modelo da imagem; mais lento que
   `TOO_SLOW` (6 s) com todos os modelos, o modo não é oferecido e diz para usar o premir para falar. A mesma medida
   escolhe o modelo para o premir para falar (`voice.chosen_model()`) e diz se o Piper é demasiado lento.
4. Arranca o seu próprio `whisper-server` (classe `Stt`) num socket com modo 0600.
5. Escolhe se usa o cancelador de eco (`choose_echo`): ligado, a não ser que o tenha desligado ou o computador tenha
   sido medido como lento; então fala sem o cancelador e não ouve enquanto fala (modo "light", leve).
6. Arranca o **cancelador de eco** (classe `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, um cliente
   [[glossary#pipewire|PipeWire]] próprio, com nice -11 (veja abaixo). O chat grava então de `osyr-talk-source` e toca
   a sua voz em `osyr-talk-sink`, para que o cancelador possa retirar a voz do microfone e possa falar por cima do
   assistente.
7. Abre o microfone: `pw-record --raw` para um pipe (sem ficheiro), e arranca duas threads: o ouvinte e um cão de
   guarda.

O ouvinte corta o fluxo de frames de 20 ms em falas com `Vad`, um pequeno detetor de voz: um frame é "com voz" quando
está 10 dB acima de um chão de ruído que segue a sala, e a fala começa quando 6 dos últimos 10 frames o são. Uma fala
termina após `END_MS` (700 ms) de silêncio, ou é cortada numa pausa aos `MAX_S` (20 s). Os sons sem voz (escrever,
pancadas, uma tosse) são largados sem chamar o whisper (`voice_seconds` procura um tom que dure tanto como uma vogal).
Depois `Talk._heard()` transcreve, larga alucinações e ciclos, larga o que é a própria voz do assistente a voltar
(`echo_of`), e retém uma frase que acaba numa palavra como "the" ou "de" durante `HOLD_S` (2,5 s) para se juntar ao
resto. Só então entrega o texto ao chat.

Quando fala por cima da resposta (**barge-in**), `barge_in()` corta a voz logo; a resposta do modelo pára na sua peça
seguinte. A resposta é dita frase a frase à medida que o modelo a escreve (`Sentences`, `Speaker`).

O cão de guarda desliga o modo após `IDLE_S` (300 s) sem fala, quando o microfone encrava, ou quando o cancelador de eco
morre, dizendo sempre porquê. Quando uma chamada começa, `pause_for_call()` larga o microfone e o modo volta sozinho
quando a chamada termina.

## A configuração do cancelador de eco {#echo}

{{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf}} carrega o
`libpipewire-module-echo-cancel` do PipeWire com a biblioteca webrtc. Os comentários do ficheiro guardam as lições: o
ciclo está definido em 1920 amostras a 48 kHz (40 ms) porque o arredondamento predefinido do PipeWire dava uma voz
entrecortada no portátil de teste; o ganho automático está desligado porque subia uma sala silenciosa até ao volume de
uma voz. Os seus nós nunca são o microfone predefinido da sessão. Se falta o plugin webrtc, o `Talk` não o arranca e
sobe antes o limiar do detetor. As chamadas usam uma cópia com outros nomes de nós ([[calls]]).

{{file:board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf}} deixa as pessoas do grupo `osyr-people` (e a
pessoa `osyr` da pen USB) baixar a niceness de um processo para -11, que é onde o cancelador corre, tal como o PipeWire.
Nunca concede prioridade de tempo real.

## O nível do microfone {#miclevel}

Um microfone com o volume demasiado alto faz som **saturado** (picos cortados a direito), e o whisper lê isso como
nada. O relatório que levou a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} foi um computador cujo
reforço do microfone e ganho de captura estavam no máximo: 12-16 % dos frames saturavam. O módulo lê e altera o ganho da
própria placa de som através do `amixer`, ou o volume da fonte do PipeWire. No modo de conversa, quando dois segundos
de fala têm mais de `CLIP_HIGH` (2 %) dos seus frames saturados, baixa o ganho um passo e mede outra vez, nunca abaixo
de um mínimo; a pessoa é avisada uma vez. Depois de uma gravação de premir para falar, `review_wav()` faz o mesmo, no
máximo um passo por gravação, e um aviso di-lo. Os níveis são guardados por microfone em
`~/.local/state/osyr/mic-level.json`; só um nível que a pessoa escolheu (`osyr audio mic level`) é posto de volta no
início da sessão (uma linha da configuração do sway) e quando o modo de conversa arranca. Uma fonte sem placa ALSA por
baixo (Bluetooth, virtual) é deixada em paz.

## O comando `osyr audio` {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} regista `osyr audio` (`register()`); lê o estado com
`pw-dump` e muda o volume com `wpctl`. O volume máximo é 100 %.

| Comando | O que faz |
| --- | --- |
| `osyr audio status` | a saída e o microfone em uso e o seu volume |
| `osyr audio volume [up\|down\|0-100] [--mic]` | mostrar ou definir o volume (de 5 em 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | silenciar a saída (ou o microfone) |
| `osyr audio mic [mute\|unmute\|level\|check]` | o microfone: silenciá-lo, definir o ganho da placa (`low`, `medium`, `high`, uma percentagem, `auto`), ou gravar alguns segundos e avaliar o som |
| `osyr audio test [text]` | dizer uma frase de teste com o espeak |
| `osyr audio voice status` | voz, falante, modo de escuta, motor em uso |
| `osyr audio voice speaker N` | que falante da voz Piper da língua lê em voz alta |
| `osyr audio voice language CODE\|auto` | a língua que fala |
| `osyr audio voice engine auto\|natural\|fast` | Piper ou espeak |
| `osyr audio voice listen fast\|accurate` | whisper base (descarregado) ou small |
| `osyr audio voice echo on\|off\|auto` | o cancelador de eco no modo de conversa |
| `osyr audio voice interrupt on\|off` | se falar por cima da voz a pára |
| `osyr audio voice detect on\|off` | detetar a língua de cada frase |

As escolhas são guardadas em `~/.config/osyr/voice.json` (`PREFS` em `voice.py`). As falhas são objetos `Result` com
códigos como `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER`,
`VOICE_DOWNLOAD_FAILED` (veja [[osyr-cli]]).

## O que isto não faz {#limits}

- Não ouve o tempo todo: o premir para falar e a conversa são iniciados pela pessoa. Nada o acorda por uma palavra.
- O modo de conversa não tem palavra de ativação e desliga-se após cinco minutos sem fala.
- Enquanto o premir para falar grava, o OSYR fica em silêncio; um toque muito rápido não grava nada.
- A qualidade do reconhecimento depende do modelo: o modelo "rápido" comete mais erros.
