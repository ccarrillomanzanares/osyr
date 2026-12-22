---
id: voice
title: Voz: ouvir, falar e conversar
short: Voz
summary: Premir para falar, ditado e a conversa de mãos livres: gravação com o PipeWire, Cohere Transcribe 2.0 Nano (executado pelo servidor do llama.cpp) para as palavras, vozes Piper através do sherpa-onnx para as respostas.
commit: 7da7a167109e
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
associa teclas). Funcionam sobre qualquer janela, sem ir ao chat; uma quarta tecla, Super+A, abre um prompt flutuante
para uma pessoa que não pode falar nem ouvir. O que o assistente faz com a janela da frente, e esse prompt, estão em
[[voice-anywhere]].

## As peças {#pieces}

| Peça | O que é |
| --- | --- |
| **PipeWire** | o servidor de som do sistema. Toda a gravação e reprodução passa por ele (`pw-record`, `pw-play`). |
| **Cohere Transcribe 2.0 Nano**, executado pelo `asr-server` | transforma fala em texto. O servidor é o `llama-server` v1.2.0 do llama.cpp, construído por {{dir:package/llama-cpp-asr/}} e instalado como `/opt/asr/bin/asr-server`. O modelo são dois ficheiros em `/usr/share/osyr/models/stt`: o descodificador (Q4_K_M, 54 MB) e o codificador de áudio (`mmproj-*.gguf`, 383 MB). Licença: Apache-2.0. |
| Vozes **Piper**, executadas pelo **sherpa-onnx** | transformam texto em fala natural. Construído por {{dir:package/sherpa-onnx/}}, que instala só o programa `sherpa-onnx-offline-tts` e a sua biblioteca. |
| **espeak** | uma pequena voz robótica: o recurso para uma língua sem voz Piper, e a voz "rápida". |
| **Cancelador de eco** | um módulo do PipeWire que retira a própria voz do assistente do que o microfone ouve. |

Dois pacotes só fazem o hardware funcionar: {{dir:package/sof-bin/}} instala o firmware de áudio da Intel (SOF) em
`/lib/firmware/intel`, e {{dir:package/alsa-ucm-conf/}} instala os perfis UCM do ALSA (as descrições que dizem ao
sistema como o chip de som de um portátil está ligado). Sem eles, alguns computadores não mostram microfone.

O reconhecedor não tem patch. O pacote {{dir:package/llama-cpp-asr/}} constrói só o servidor (`--target llama-server`), no CPU, com a sua própria cópia do ggml (a biblioteca que faz as contas) e todas as variantes de CPU em `/opt/asr/lib`, de modo que uma imagem corre num processador antigo e num novo. É um segundo llama.cpp porque o do assistente é mais antigo (veja [[model-server]]) e o Cohere Transcribe precisa da v1.2.0; as suas bibliotecas chocariam com as do assistente em `/usr/lib`, por isso tem a sua própria pasta. A construção deixa de fora a página web, as transferências, o HTTPS e os subprocessos. Em execução, `talk.asr_argv()` arranca-o com `--host` apontado a um socket Unix, `--no-webui --no-slots --offline` e um pedido de cada vez (`-np 1`), e `talk.asr_env()` dá-lhe um ambiente limpo (o llama.cpp lê opções de variáveis `LLAMA_ARG_*`). O socket é criado com modo 0600, numa pasta 0700, de modo que nenhum outro utilizador nem página web lhe chega. O servidor arranca também com uma pontuação OOM de 500 (`STT_OOM_ADJ`), para que, quando a memória acaba, seja ele a ir antes da sessão da pessoa, como o modelo do assistente.

O modelo entende 14 línguas, seis delas do OSYR: espanhol, inglês, francês, alemão, italiano e português. Não entende catalão; veja [[voice#catalan]].

## Premir para falar, passo a passo {#ptt}

O programa {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} tem estes comandos: `start`, `stop`, `dictate`,
`talk`, `ask` (Super+A, [[voice-anywhere#prompt]]), `transcribe FILE` (para testes) e `serve`. Cada pressão é um processo, arrancado pelo sway.

1. **Tecla premida: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}})
   permite uma gravação de cada vez. `voice.start()` arranca o `pw-record` a 16 kHz, mono, 16 bits e escreve o número do
   seu processo num ficheiro pid. A gravação, esse ficheiro pid e as marcas das pressões vivem na parte **escondida** da
   pasta de execução, `$XDG_RUNTIME_DIR/osyr/` (feita 0700 por `voice.private_dir`), escritos com 0600 e lidos sem seguir
   ligações (`voice.write_private`, `read_private`), para que um comando que o assistente execute não possa plantar nem
   substituir a voz que está prestes a ser entendida. Só então silencia a voz do próprio OSYR
   (`stop_speaking`): os comentários dizem que num computador lento tudo o que pode esperar vai depois do gravador.
   A pressão envia também ao chat um sinal (`FRONT_SIGNAL`) para que registe que janela estava à frente
   ([[voice-anywhere#front]]).
2. **O reconhecedor começa a carregar enquanto fala.** `ensure_server()` arranca `osyr-voice serve` em segundo plano. Esse
   processo ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) executa o `asr-server` num socket
   na pasta de execução, com o modelo carregado, e mantém-no durante `IDLE_S` (300 segundos) depois da última pressão.
   Usa todos os núcleos menos um (no máximo 4: `threads()`) com nice 4, para que o servidor de som fique com um núcleo e
   o modelo local não seja esgotado. Se o modo de conversa já tem um servidor a correr, usa-se esse.
3. **Tecla solta: `osyr-voice stop`.** `ptt.stop()` pára o gravador. Uma gravação mais curta que `MIN_SECONDS` (0,6 s,
   em `voice.py`) é largada. Se a tecla foi solta antes de a pressão ter sequer arrancado o gravador (um toque muito
   rápido), um ficheiro de marca `voice.released` na mesma pasta escondida diz à pressão para desistir.
4. **Esperar a sua vez.** `ptt.queue()` dá a cada transcrição um bilhete e serve-as por ordem, uma de cada vez. O
   comentário dá a razão: duas leituras separadas com quatro threads em quatro núcleos levaram 31 s e 20 s para 2 s de fala
   que sozinha leva 5 s.
5. **Transcrever.** `voice.recognise()` usa o servidor carregado se houver um (`ptt.transcribe_with_server`). Se não foi possível ter nenhum, arranca um servidor próprio para esta leitura e termina-o depois (`ptt.transcribe_own`: mais lento, porque o modelo carrega primeiro). De qualquer forma o pedido passa por `Stt` em `talk.py`: envia o som como WAV para `/v1/audio/transcriptions` com temperatura 0, e o áudio com mais de 30 s (`PIECE_S`) vai em pedaços cortados nos seus momentos mais calmos (`pieces()`). Um texto que se repete mais do que alguém fala é dito uma só vez (`looping`, `unloop`). Um pedaço **sem voz** nunca é enviado (`talk.has_speech`: um tom que dura `VOICE_MIN_S`, ou `WHISPER_S`, 0,3 s, de som acima da sala e acima de `SILENT_DB`, -60 dBFS, o que cobre o sussurro). A razão é que o Cohere Transcribe inventa uma frase para o silêncio: 3 s dos zeros digitais de um microfone silenciado voltaram como uma frase inglesa completa. `Stt.transcribe` salta esses pedaços e conta-os em `stt.silent`. `recognise()` só arranca um servidor próprio quando o carregado desapareceu (`OSError`, `http.client.HTTPException`); um servidor ocupado para além do tempo limite, ou que respondeu com um erro, levanta a exceção, porque um segundo servidor de 490 MB ao lado só pioraria as coisas.
6. **Escolher a língua.** `voice.transcribe_()` segue esta ordem: a língua que definiu com `osyr audio voice language` é dada ao modelo. Sem nenhuma definida, uma gravação mais curta que `SHORT_HINT_S` (3 s) é lida na língua esperada (a última ouvida, ou a do sistema), porque os cortes curtos lidos sem língua saíam piores. Uma mais longa é lida sem língua e a língua é adivinhada a partir das palavras (`voice.guess_language`: palavras comuns e letras características de cada uma das sete línguas; precisa de `GUESS_MIN` palavras e de uma vantagem de `GUESS_SURE`, 0,3). Quando a estimativa não é clara, usa-se a língua esperada. A língua ouvida é recordada (`heard` em `voice.json`) só depois de duas leituras seguidas de pelo menos `HEARD_WORDS` (6) palavras nessa língua (`voice.remember_heard`), de modo que um ruído mal lido nunca a muda. Com `osyr audio voice detect on`, cada frase é adivinhada e respondida na sua própria língua. Se a língua é o catalão, nada é transcrito: veja [[voice#catalan]].
7. **Entregar.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#deliver}} escreve `{"text", "lang"}` em
   `$XDG_RUNTIME_DIR/osyr/chat.inbox` e envia `SIGUSR1` ao chat (o seu pid está em `osyr/chat.pid`, aí). A caixa de
   entrada é escrita como um ficheiro privado novo renomeado para o seu lugar (`inbox_put`); o chat toma-a renomeando-a
   primeiro e lê só um ficheiro simples do utilizador com um só nome, de no máximo `INBOX_MAX` (64 KB) (`inbox_take`).
   Até à v0.70.0 a caixa de entrada ficava no topo da pasta de execução, onde qualquer programa da pessoa podia escrever
   palavras que o chat tomava por faladas. Se uma mensagem anterior ainda não foi lida, as palavras novas
   são acrescentadas depois dela. Se nenhum chat está aberto, ouve "No chat window is open." (Nenhuma janela de chat
   está aberta.) ([[assistant]] explica o que o chat faz com isso; [[when-you-speak]] segue o caminho todo.)

Cada pressão deixa uma linha no registo de ferramentas (`voice start`, `voice stop`) com números e palavras fixas, nunca
as palavras que disse: quanto tempo a tecla esteve premida contra o áudio guardado, tempo até ao primeiro áudio, que
servidor respondeu, a espera na fila. Códigos como `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`,
`NO_CHAT` dizem como terminou.

:::note
Até à v0.63.0 o reconhecedor anterior tinha um modelo "rápido" e outro "preciso". O Cohere Transcribe foi mais rápido e muito mais preciso no portátil de teste, por isso há agora um só modelo e nada a escolher.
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
2. Pára o servidor carregado do premir para falar (dois modelos não caberiam na memória de um computador pequeno).
3. **Verificação da língua.** Se a língua em que ouvir é o catalão (`unheard_language`), não arranca e di-lo claramente ([[voice#catalan]]).
4. **Verificação de velocidade** (`speed_check`): transcreve uma frase de teste com o modelo da imagem e guarda o resultado em `talk-speed.json` (em `~/.local/state/osyr`). Mais lento que `TOO_SLOW` (6 s, medido duas vezes), o modo não é oferecido e diz para usar o premir para falar. A mesma verificação diz se o Piper é demasiado lento.
5. Arranca o seu próprio `asr-server` (classe `Stt`) num socket com modo 0600.
6. Escolhe se usa o cancelador de eco (`choose_echo`): ligado, a não ser que o tenha desligado ou o computador tenha
   sido medido como lento; então fala sem o cancelador e não ouve enquanto fala (modo "light", leve).
7. Arranca o **cancelador de eco** (classe `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, um cliente
   [[glossary#pipewire|PipeWire]] próprio, com nice -11 (veja abaixo). O chat grava então de `osyr-talk-source` e toca
   a sua voz em `osyr-talk-sink`, para que o cancelador possa retirar a voz do microfone e possa falar por cima do
   assistente.
8. Abre o microfone: `pw-record --raw` para um pipe (sem ficheiro), e arranca duas threads: o ouvinte e um cão de
   guarda.

O ouvinte corta o fluxo de frames de 20 ms em falas com `Vad`, um pequeno detetor de voz: um frame é "com voz" quando
está 10 dB acima de um chão de ruído que segue a sala, e a fala começa quando 6 dos últimos 10 frames o são. Uma fala
termina após `END_MS` (700 ms) de silêncio, ou é cortada numa pausa aos `MAX_S` (20 s). Os sons sem voz (escrever,
pancadas, uma tosse) são largados sem chamar o reconhecedor (`voice_seconds` procura um tom que dure tanto como uma vogal; `has_speech` deixa também passar um sussurro, mas nunca o silêncio digital, um chiado ou um zumbido). Um clipe de 2,5 s ou mais com menos de 0,5 s de voz também é largado (`sparse`, `SPARSE_CLIP_S`, `SPARSE_VOICE_S`; a voz é contada uma só vez, pelo ouvinte): um pico de tom num ruído longo, não uma palavra. As respostas curtas reais numa sala calma são clipes de 0,5-1,2 s, e de 1,5-2,3 s com uma respiração ou teclas logo depois da palavra, por isso o limite fica acima disso; uma palavra seguida de 2 s ou mais de teclas também seria largada (aceite; cada enunciado fica registado com `voice_s` e `peak_over_floor_db`, e um clipe que cortou a fala do assistente nunca é julgado assim).
Depois `Talk._heard()` transcreve, larga alucinações e ciclos (o texto numa escrita de nenhuma língua que o OSYR ouve, como `うん。`, é largado por `OTHER_SCRIPT` em `clean_text`; e só no modo de conversa, um texto em que pelo menos metade das palavras tem uma letra fora dos alfabetos das sete línguas do projeto (`word_counts`, uma lista de permitidos, `PROJECT_LETTERS`; "Mày ơi" 1 de 2 e o grego são largados, "llama a Bjørn" 1 de 3 fica inteiro; um nome estrangeiro dito sozinho também é largado, aceite; carregar para falar e as reuniões não o usam)), larga um texto com demasiadas palavras para a pouca voz que havia (`invented`: mais de `WORDS_FREE`, 3, mais `WORDS_PER_VOICED_S`, 12, por segundo de voz; substituiu uma guarda que usava a confiança do próprio reconhecedor, que este servidor não dá), larga o que é a própria voz do assistente a voltar
(`echo_of`), e retém uma frase que acaba numa palavra como "the" ou "de" durante `HOLD_S` (2,5 s) para se juntar ao
resto. Só então entrega o texto ao chat.

Quando fala por cima da resposta (**barge-in**), `barge_in()` corta a voz logo; a resposta do modelo pára na sua peça
seguinte. A resposta é dita frase a frase à medida que o modelo a escreve (`Sentences`, `Speaker`).

O cão de guarda desliga o modo após `IDLE_S` (300 s) sem fala, quando o microfone encrava, ou quando o cancelador de eco
morre, dizendo sempre porquê. Quando uma chamada começa, `pause_for_call()` larga o microfone e o modo volta sozinho
quando a chamada termina.

## Que microfone: uma regra para toda a escuta {#micpick}

*Ainda não publicado: chega na versão seguinte à v0.71.0.* Na v0.71.0 a regra era «nunca o microfone de um auricular por si só», porque gravar dele muda o auricular da qualidade de música para o seu perfil de mãos livres, e num portátil real essa mudança cortou a ligação uma vez. Essa regra tinha um efeito pior: quem silenciava o auricular com o seu próprio botão achava que o OSYR não o ouvia, enquanto o modo conversa ouvia com o microfone do portátil. O dono decidiu de outra forma, e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} é agora o único sítio que decide que microfone a escuta própria do OSYR usa: o modo conversa, premir para falar, o ditado, a janela flutuante, a verificação do microfone do `osyr audio` e as gravações de reuniões. As chamadas e as gravações de ecrã com microfone mantêm a sua própria escolha. A regra, por ordem ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py#decide}}):

1. **O que a pessoa escolheu** (`osyr audio mic use`, guardado em `voice.json` como `mic`), e mais nada: se não está lá, a escuta não começa e di-lo (`MicMissing`, código `MIC_MISSING`).
2. **Senão, um auricular ligado com microfone.** Só conta um auricular a sério (`is_headset_node`): a fonte estável `bluez_input.<endereço>` do WirePlumber, não um telemóvel nem um leitor que mandam o seu som para aqui.
3. **Senão, o microfone predefinido** (ou o primeiro microfone real quando o predefinido não é um microfone).

O nó fica **fixo** durante toda a escuta: `record_argv()` dá ao `pw-record` `--target <nó>` e `node.dont-reconnect`, e o modo conversa faz o mesmo ao fluxo de captura do cancelador de eco. Sem isso, o WirePlumber move em silêncio para o predefinido um fluxo cujo dispositivo desapareceu. Um auricular grava-se sempre do seu nó estável, e o OSYR não fixa nenhum perfil: o WirePlumber passa-o a mãos livres enquanto o fluxo está ligado e de volta a música 2 s depois (`micpick.is_headset_profile`, `audio.wait_headset_profile` para a verificação que espera pela mudança). Quando se usa o microfone de um auricular, o modo conversa di-lo ao começar, com o aviso de que o som do auricular é de pior qualidade enquanto escuta e de que o seu botão de silêncio silencia o OSYR.

Premir para falar decide com `micpick.target()` e guarda a decisão 30 s (`CACHE_S`, em `mic-pick.json` na pasta escondida de execução), porque ler o PipeWire antes de cada pressão cortaria as primeiras palavras; escolher um microfone, ou um auricular que se liga ou se vai, descarta-a (`forget()`). Se o microfone for diferente do da última vez, a pressão di-lo uma vez. O modo conversa (`Talk`) olha de 3 em 3 s (`LOOK_S`, na sua própria thread, com `micpick.node_names`): quando o seu microfone falta em duas olhadelas seguidas (`LOST_LOOKS`), `Talk.mic_lost` desliga o modo e di-lo no ecrã e em voz alta nos sete idiomas, e **nunca escuta com outro microfone no seu lugar**; um auricular que se liga depois é oferecido uma vez, nunca tomado; e uma escolha nova da pessoa (também feita pelo assistente) move o modo quando ninguém fala, reabrindo só o gravador e o cancelador, não o reconhecedor. Uma chamada que pausa o modo devolve-o ao mesmo microfone, ou deixa-o desligado dizendo que se perdeu.

O lado da pessoa é `osyr audio mic list` (os microfones, numerados, e o que o OSYR usa) e `osyr audio mic use [auto|headset|computer|<número>]` (ver [[voice#audio]]); a descrição da ferramenta `osyr` em `osyr-chat` dá as duas ao assistente. Os registos guardam só códigos (`MIC_HEADSET`, `MIC_CHOSEN`, `MIC_DEFAULT`, `MIC_MISSING`, `MIC_UNREADABLE`, `NO_MIC`, `MIC_LOST`), nunca o endereço nem o nome de um auricular (`public()` oculta-os).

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

Um microfone com o volume demasiado alto faz som **saturado** (picos cortados a direito), e o reconhecedor lê isso como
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
| `osyr audio status` | a saída e o microfone em uso e o seu volume, e (ainda não publicado) `listening`: o microfone com que o OSYR escuta, porquê, a escolha e como a mudar |
| `osyr audio volume [up\|down\|0-100] [--mic]` | mostrar ou definir o volume (de 5 em 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | silenciar a saída (ou o microfone) |
| `osyr audio mic [mute\|unmute\|level\|check]` | o microfone com que o OSYR escuta (não o predefinido, se forem diferentes; ainda não publicado): silenciá-lo, definir o ganho da placa (`low`, `medium`, `high`, uma percentagem, `auto`), ou gravar alguns segundos e avaliar o som |
| `osyr audio mic list` | (ainda não publicado) os microfones, numerados, com o que o OSYR usa assinalado |
| `osyr audio mic use [auto\|headset\|computer\|<número>]` | (ainda não publicado) escolher o microfone, guardado em `voice.json` até mudar; sem valor, diz qual e porquê |
| `osyr audio test [text]` | dizer uma frase de teste com o espeak |
| `osyr audio voice status` | voz, falante, modo de escuta, motor em uso |
| `osyr audio voice speaker N` | que falante da voz Piper da língua lê em voz alta |
| `osyr audio voice language CODE\|auto` | a língua que fala |
| `osyr audio voice engine auto\|natural\|fast` | Piper ou espeak |
| `osyr audio voice listen` | já não é uma escolha: diz que há um só modelo e apaga a antiga escolha guardada |
| `osyr audio voice echo on\|off\|auto` | o cancelador de eco no modo de conversa |
| `osyr audio voice interrupt on\|off` | se falar por cima da voz a pára |
| `osyr audio voice detect on\|off` | detetar a língua de cada frase |

As escolhas são guardadas em `~/.config/osyr/voice.json` (`PREFS` em `voice.py`). As falhas são objetos `Result` com
códigos como `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `AUDIO_BAD_MIC`, `AUDIO_UNREADABLE`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER`
(veja [[osyr-cli]]).

## O catalão não é ouvido {#catalan}

O Cohere Transcribe não conhece o catalão. No portátil de teste (17 Dez 2026), 76 % das palavras de uma frase em catalão saíram erradas, lidas como espanhol. O OSYR não o esconde: `voice.check_heard()` levanta `LanguageNotHeard` para uma língua em `NOT_HEARD` (`("ca",)`), e a pessoa recebe `voice.not_heard_line()`, uma frase na sua própria língua que diz que ainda não consegue ouvir em catalão, que escreva ou escolha outra língua, e que continua a falar catalão. O mesmo acontece no premir para falar, no modo de conversa, em `osyr audio voice language ca` (guardado, com essa linha), em `osyr audio voice` (estado) e nas reuniões (`MEETING_LANGUAGE_NOT_HEARD`, veja [[everyday-tools]]).

Quando o catalão é só uma **estimativa** (nenhuma língua definida), só é recusado com provas: `voice.guessed_catalan()` precisa de `CATALAN_ONLY_MIN` (2) palavras que sejam catalãs e de nenhuma outra língua que o OSYR conhece (`voice.catalan_only`), ou de um "l·l". Uma recusa errada é pior que uma falhada: "Va a ser difícil" é espanhol, e "va" é também uma palavra do espanhol, do francês, do italiano e do português. Sem essas provas usa-se a língua esperada.

## O que isto não faz {#limits}

- Não ouve o tempo todo: o premir para falar e a conversa são iniciados pela pessoa. Nada o acorda por uma palavra.
- O modo de conversa não tem palavra de ativação e desliga-se após cinco minutos sem fala.
- Enquanto o premir para falar grava, o OSYR fica em silêncio; um toque muito rápido não grava nada.
- Não consegue ouvir em catalão (a secção anterior).
