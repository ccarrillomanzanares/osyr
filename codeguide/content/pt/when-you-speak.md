---
id: when-you-speak
title: O que acontece quando mantém Super+Espaço premido e fala
summary: Da tecla premida à resposta falada: a gravação, o Cohere Transcribe, o turno da conversa e a voz Piper.
commit: 4d608411
---

Este percurso é o **premir para falar**: mantém **Super+Espaço** premido, fala, larga, e o assistente responde no ecrã e em voz alta. (O ditado, **Super+Ctrl+Espaço**, partilha
os passos 1 a 8 e depois escreve o texto; a conversa de mãos livres é outro ciclo, descrito em [[voice]].) Tem de estar aberta uma janela de conversa, porque o texto é
entregue a ela. Os nomes a negrito são os programas que atuam em cada passo.

## Enquanto mantém a tecla premida {#hold}

1. O **sway** vê a tecla. Em {{file:board/osyr/rootfs-overlay/etc/sway/config}}, `bindsym --no-repeat $mod+space exec osyr-voice start` executa quando a tecla desce, e
   `bindsym --release $mod+space exec osyr-voice stop` quando sobe (`--no-repeat` para que manter a tecla premida não inicie muitos gravadores). Veja [[desktop]].
2. O **osyr-voice start** ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}}) chama `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}). Permite uma gravação de cada vez. Se uma gravação mais antiga foi iniciada por uma tecla há mais de
   `LOST_S` (120 s), a sua libertação perdeu-se, e ela é largada. Envia também ao chat `FRONT_SIGNAL`, para que o chat registe a janela que tinha à
   frente nesse momento ([[voice-anywhere#front]]).
3. `voice.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#start}}) inicia o **pw-record** (16 kHz, mono, 16 bits) a escrever um WAV na pasta escondida `/run/user/<uid>/osyr/`, e escreve aí o seu número de processo num ficheiro pid; o microfone é o que `micpick.target()` escolhe: o que escolheste, senão o de um auricular ligado, senão o predefinido, fixo para que a gravação nunca passe a outro (v0.72.0; a v0.71.0 nunca escolhia o de um auricular; [[voice#micpick]]). Se o que escolheste não está lá, a pressão di-lo e não grava nada.
   Só depois disso silencia a própria voz do OSYR (`stop_speaking`), para que o microfone não oiça o assistente, e pede à barra que mostre a marca de gravação.
4. `ptt.ensure_server()` inicia o **osyr-voice serve** em segundo plano se não há nenhum reconhecedor carregado. Esse processo corre o **asr-server** (o servidor do llama.cpp com o Cohere Transcribe) num socket da pasta de execução, de modo que o modelo carrega enquanto fala.
   Se o modo de conversa já tem um, usa-se esse. O servidor fica 300 segundos depois da última pressão (`IDLE_S`).

## Quando larga a tecla {#release}

5. O **osyr-voice stop** executa `ptt.stop()`, que pára o gravador com SIGINT (para que o WAV seja fechado como deve ser). Uma gravação com menos de 0,6 s (`MIN_SECONDS`) é deitada fora e nada acontece.
   Se a libertação foi tão rápida que a pressão ainda não tinha iniciado o gravador, deixa um ficheiro de marca e a pressão desiste (`RELEASED_FIRST`).
6. Uma gravação cortada baixa o ganho da placa um passo (`mic_review`, de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}}), com um aviso.
7. **A fila.** `voice.transcribe()` toma um bilhete (`ptt.queue`): só corre uma transcrição de cada vez, pela ordem pedida. Se já há uma a correr, um aviso diz "Still understanding what you said before" (Ainda a perceber o que disse antes).
8. O **asr-server** lê o som ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#recognise}}): através do servidor carregado se estiver pronto (espera até `LOAD_WAIT`, 60 s, por um servidor ainda a carregar), ou então através de um servidor arrancado para esta única leitura. A língua vem da sua definição
   (`osyr audio voice language`); sem nenhuma definida, é adivinhada a partir das palavras, recorrendo à última língua ouvida ou à do sistema ([[voice]] tem as regras). Uma gravação sem voz nunca é enviada ao modelo (inventaria uma frase), e uma com menos de 3 s é lida na língua esperada. O catalão não é ouvido: di-se-lhe isso claramente e nada é entregue. O resultado é o texto e a língua.

## Para a conversa e de volta {#chat}

9. O **osyr-voice** chama `voice.deliver()`, que escreve `{"text", "lang"}` em `chat.inbox` na pasta escondida `/run/user/<uid>/osyr/` e envia o sinal SIGUSR1 ao **osyr-chat** (o seu pid está aí em `chat.pid`).
   As palavras que já esperam na caixa de entrada são mantidas: as novas vão a seguir. Sem conversa aberta só ouve "No chat window is open." (Não há nenhuma janela de conversa aberta.) e o passo termina.
10. O **osyr-chat** acorda, lê a caixa de entrada (`read_inbox`) e toma as palavras como a sua mensagem seguinte. Inicia um turno com a língua falada, como se tivesse escrito a linha ([[assistant]] descreve um turno:
    o modelo, as ferramentas, as guardas). Se estava noutra janela, o turno é **de fora**: não muda nenhum ambiente de
    trabalho nem nenhum foco, e qualquer pergunta que tenha para si é feita no prompt flutuante ([[voice-anywhere]]).
11. Quando a resposta termina, `answered()` no `osyr-chat` vê que a sua mensagem foi falada (há uma língua falada definida) e chama `voice.speak()` com a resposta. (No modo de conversa a resposta já foi falada por partes.)

## A resposta falada {#answer}

12. `voice.speak()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}) verifica primeiro que o premir para falar não está de novo a gravar (se está, salta e o texto fica no ecrã). Tira as marcas de markdown, escolhe o motor com `tts_engine`
    (**Piper** se a língua tem uma voz e você não tenha escolhido o **espeak** e uma medição ainda válida não diga que o Piper é demasiado lento neste computador: [[voice#tts-engine]]), e inicia uma voz no seu próprio grupo de processos.
13. Com o [[glossary#piper|Piper]], o **osyr-say-piper** lê a resposta frase a frase: o **sherpa-onnx** escreve cada frase como um WAV enquanto o **pw-play** toca a anterior, de modo que a voz começa em poucos segundos.
14. Quando a voz termina, o **osyr-speak-done** escreve uma linha no registo de ferramentas (motor, língua, tempo e código de saída, nunca as palavras). Se a voz falhou, a conversa di-lo uma vez.

Se premir **Super+Espaço** de novo enquanto ela fala, o passo 3 corta-a logo.

## Onde olhar a seguir {#next}

- [[voice]] explica cada peça com mais profundidade: a fila, os modelos, os motores, o nível do microfone.
- [[voice-anywhere]] trata da janela da frente, do prompt flutuante (Super+A) e dos turnos de fora.
- [[calls]] trata do que acontece quando o microfone é preciso para uma chamada.
