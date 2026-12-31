---
id: when-you-call
title: O que acontece quando faz uma chamada privada
summary: De "liga à Ana" até à voz dela: a sala no servidor de chamadas, a ligação por correio, as chaves e o código de verificação, o auxiliar de multimédia e o repetidor.
commit: be28ecde
---

Este percurso é uma **chamada privada 1:1** iniciada com `osyr call private`, tal como o assistente a faz quando diz "liga à Ana". Uma chamada de telefone ([[glossary#sip|SIP]]) é outro caminho ([[calls]]). Os números abaixo estão
pela ordem em que as coisas acontecem; os nomes a negrito são os programas em ação. O assistente inicia o comando, mas nunca vê a ligação, as chaves nem o código de verificação.

## Pedir e preparar a sala {#setup}

1. O **osyr-chat** executa `osyr call private Ana`, e o **osyr** chega a `private_call()` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}. Procura a Ana nos contactos ([[everyday-tools]]); tem de haver exatamente um.
   O `route()` escolhe um **toque** se a Ana tem um cartão de chamada OSYR, ou um **correio** para o endereço dela.
2. **A pergunta.** Enviar algo a uma pessoa é risco `send`, por isso pergunta-lhe de cada vez, nomeando a Ana (e o endereço no caso do correio). Na conversa, o comando devolve `CONFIRM_REQUIRED` e um token; a conversa pergunta e
   volta com o token só depois do seu sim ([[assistant]]). A ligação nunca vai na pergunta.
3. **A sala.** O `make_room()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}) sorteia um segredo de 32 bytes `s`, deriva dele o id da sala e um hash de entrada, pede ao **call-server.py** um desafio de prova de trabalho, resolve-o (16 bits a zero) e chama `room.create`. O servidor responde com um
   `cap` (uma capacidade que só quem chama tem). A ligação é o endereço da página mais `#v1.` e `s`; a parte depois de `#` nunca vai para o servidor.

## Chegar à Ana {#reach}

4. **Por correio:** o `send_link_mail()` envia o convite através da aplicação Mail com a ligação lá dentro (aplicam-se as regras do próprio Mail). Se a resposta diz que o correio pode ter saído, a sala é mantida e o comando diz para não o enviar de novo.
   **Por toque:** o `ring_seal()` sela o segredo para a chave do cartão da Ana e o `box.ring` deixa-o na caixa de correio dela no servidor; o **osyr-calld-ring** no computador dela, que mantém um long poll nessa caixa de correio, abre-o e mostra um aviso
   (Super+Alt+A atende, Super+Alt+H recusa, em 40 s). **Por correio a um contacto verificado**, o convite leva também etiquetas `X-OSYR-Ring`; se a Ana ligou o modo toque, o seu **osyr-mail-ring** verifica-as e faz tocar da mesma maneira, depois de um `room.peek` mostrar que a sala ainda espera ([[calls#ring-mode]]).
5. O **start_session()** inicia um processo separado, `private._main_session`, e dá-lhe o segredo na sua entrada padrão (nunca nos argumentos). Abre-se uma janela para o código de verificação, e vê "waiting" (a aguardar) e um aviso.
   O comando regressa; a chamada continua nesse processo.

## Fazer as chaves {#keys}

6. A Ana abre a ligação (a página, no navegador dela, ou o OSYR dela depois de um toque). **O lado dela (b)** chama `room.join` com o segredo de entrada e envia o **commit** da chave que vai revelar ([[calls#handshake]]).
7. **O seu lado (a)**, em `Peer` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}), está em long polling de `room.recv`. Responde ao **hello** com uma chave pública [[glossary#x-wing|X-Wing]] nova. A Ana encapsula e envia **reveal** e **confirm**; verifica o commit, desencapsula e envia o seu **confirm**
   (`Caller` e `Guest` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}).
8. Os dois lados derivam as mesmas chaves. O primeiro evento é `code`: escolhem-se **quatro imagens** a partir de um hash da sala, da sua chave pública e do nonce dela. O `Session.tell_code()` mostra-as num aviso e di-las em voz alta no seu
   computador (a menos que tenha desligado isso com `osyr call say-code off`). Se ligou a um cartão com uma chave comprovada, as imagens esperam pela **prova de identidade** (`id` e `idok`, 15 s no máximo); um contacto que verificou antes recebe "verified contact" (contacto verificado) em vez disso. Se a chamada terminar antes de a prova do outro lado ser aceite, o aviso depende do motivo: um alerta se a prova for errada, atrasada ou mal formada; caso contrário, normalmente, que a chamada terminou antes de ser verificada; e o aviso habitual se for você a desligar ([[calls#rings]]). Você e a Ana dizem as imagens um ao outro. Com um cartão, os dois lados calculam também uma **chave de toque do par** com a mesma troca; só é guardada para um contacto verificado e é o que permite ao computador da Ana confiar num convite posterior por correio ([[calls#ring-mode]]).

## Fazer o som {#sound}

9. Depois das chaves, o `_start_media()` pede ao servidor credenciais **TURN** de curta duração (`turn.cred`) e inicia o **osyr-call-rtc**. Dá ao auxiliar as duas chaves de multimédia pela sua entrada padrão (`give_keys`), e depois envia `start` com o papel
   (`offer` para si). O auxiliar nunca vê o segredo.
10. O auxiliar faz a oferta [[glossary#webrtc|WebRTC]]; o Python **sela-a** com a chave de sinalização e publica-a como um bloco (`room.send`). O lado da Ana responde da mesma maneira. Seguem-se os candidatos de rede, também selados. O servidor só vê blocos.
11. O WebRTC (**libdatachannel**) encontra um caminho: direto se puder, pelo repetidor se tiver de ser. Quando está de pé, o auxiliar diz `connected`.
12. **A guarda.** O auxiliar mantém o seu microfone em silêncio até ter selado e enviado frames e recebido um da Ana. Se isto não acontece em 3 segundos após `connected`, a chamada pára com `no_frames` (o código que vê é
    `NOT_PRIVATE`). Depois saem as primeiras frames de voz verdadeiras, cada uma selada
    com a chave de multimédia e preenchida até um tamanho fixo. O evento `guard` diz-o ao Python, que o regista no rasto. Uma mudança de rede faz os dois lados tentarem ligações novas durante até 45 segundos antes de a chamada terminar.

## Desligar {#end}

13. O `osyr call hangup` (ou o lado da Ana) termina-a: o `Session.finish` pede ao `Peer` que desligue, o que envia um `bye` selado, pára o auxiliar e chama `room.end` (o servidor esquece a sala 10 s depois e a ligação fica gasta); depois o histórico recebe uma linha (`store.add_history`).
    O rasto em `tools.log` tem o código do motivo (`ENDED`, `ENDED_OTHER`, `NOT_SECURE`, `NOT_PRIVATE`...), nunca um nome nem uma ligação.
