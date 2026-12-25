---
id: sync-and-sharing
title: Sincronização entre dispositivos e partilha de ficheiros
short: Sincronização e partilha
summary: A sincronização cifrada dos dispositivos de uma pessoa através do servidor de sincronização, e o envio de ficheiros para um telemóvel na rede doméstica.
commit: 4d608411
---

## Porque existe esta peça {#why}

Há aqui duas necessidades distintas, com uma coisa em comum: os dados saem do computador, por isso o código tem cuidado com quem os pode ler.

- **Sincronização.** Uma pessoa pode ter um computador e um telemóvel (ou dois computadores). Quer as mesmas notas, documentos, eventos do calendário, conversas
  e memórias do assistente em todos, sem as entregar a uma empresa. O OSYR mantém os dados **selados no dispositivo**
  e usa um pequeno servidor apenas como caixa de correio de itens selados.
- **Partilha.** A pessoa quer pôr uma fotografia no telemóvel, ou buscar uma a ele, sem cabo, sem conta na nuvem e sem uma aplicação no telemóvel.
  O `osyr share` serve os ficheiros durante alguns minutos à wifi de casa e mostra um código QR.

Ambos são comandos da própria pessoa. O assistente não pode executar `osyr sync`, e o `osyr share` pergunta à pessoa de cada vez.

## Sincronização: a ideia {#sync}

A regra é que **o servidor não consegue ler nada**. Cada item (uma nota, um evento do calendário, uma conversa) é selado com AES-256-GCM
no dispositivo antes de sair dele, com uma chave que o servidor nunca recebe. O que o servidor guarda é uma lista de blocos opacos com
nomes de aspeto aleatório e um contador. O protocolo completo está em `docs/SYNC-PROTOCOL.md`; esta secção segue o código.

O pacote {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/}} tem estas partes:

| Ficheiro | Função |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/cli.py}} | os comandos `osyr sync on`, `add`, `join`, `now`, `devices`, `forget`, `off` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/keys.py}} | as chaves, os nomes dos itens, a selagem, o emparelhamento e a rotação de chaves |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/crypto.py}} | AES-256-GCM, X25519 e HKDF, chamados a partir da `libcrypto` do OpenSSL através de `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/xwing.py}} | a troca de chaves pós-quântica (X-Wing), partilhada com as chamadas privadas ([[calls]]) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py}} | um ciclo de sincronização: o que enviar, o que receber, o que fazer num conflito |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/sources.py}} | os tipos de dados que são sincronizados, e como cada um é lido e escrito |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/state.py}} | o que este dispositivo recorda entre ciclos |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/client.py}} | o cliente HTTP do servidor (só biblioteca padrão; https, exceto para `127.0.0.1` nos testes; sem redirecionamentos) |

### O que é sincronizado {#sources}

O `sources.py` tem uma fonte para cada tipo:

| Tipo | Onde está | Id do item |
| --- | --- | --- |
| note | `~/Notes/*.md` | o nome do ficheiro |
| doc | `~/Documents`: `.odt .ods .odp .pdf .md .txt` | o caminho lá dentro |
| event | `~/Calendar/agenda.ics`, um item por evento | o UID do evento |
| chat | `~/.local/share/osyr/chats/*.json` | o nome do ficheiro |
| memory | `~/.local/share/osyr/memory.json`, um item por nota | um hash do seu texto |

O que vem de outro dispositivo é verificado como qualquer entrada vinda de fora: uma ligação simbólica nunca é seguida (`O_NOFOLLOW`), os caminhos ficam dentro da
pasta da fonte, as pastas ocultas (`.versions`, `.trash`) são ignoradas, e um ficheiro acima de `MAX_CONTENT` (47 MiB) não é sincronizado. As escritas são atómicas.
Uma nota substituída a partir de outro dispositivo guarda a versão anterior em `.versions`, e uma apagada a partir de outro dispositivo vai para `.trash`.

### Chaves e selagem {#keys}

O primeiro dispositivo cria uma chave aleatória `K` (época 1) e uma chave de nomes (`SyncKeys.new`). O nome de um item no servidor é
`HMAC(name_key, kind + NUL + id)` cortado a 32 carateres hexadecimais (`item_name`), pelo que o servidor não vê nem o tipo nem o nome. Um item é
`OSY1 || epoch || AES-256-GCM(...)`, ligado ao seu nome (`seal_item`), para que o servidor não possa trocar um item por outro.
As chaves e a identidade do dispositivo ficam em `~/.local/share/osyr/sync/keys.json` (modo 0600 numa pasta 0700, recusado se estiver aberto a outros).

### Juntar um dispositivo: o emparelhamento {#pairing}

Um dispositivo novo precisa de `K`, e tem de a receber de uma forma que o servidor não possa adulterar. Os passos, tal como `add` e `join` em `sync/cli.py` os executam:

1. No primeiro dispositivo, a pessoa executa `osyr sync add`. O servidor dá um **código de convite** curto (8 letras, válido 10 minutos). É mostrado
   no ecrã, com um código QR quando existe `qrencode`.
2. No dispositivo novo, a pessoa executa `osyr sync join <server>` e escreve o código (o código é pedido, não dado na linha de comandos: outros
   utilizadores podem ler as linhas de comandos).
3. O dispositivo novo publica primeiro um **compromisso** com as suas chaves e o seu id (`commit`, ranhura `b_commit`). Só então quem convida publica um
   par de chaves feito só para este emparelhamento, e o dispositivo novo publica as suas chaves. Comprometer-se primeiro impede o servidor de escolher chaves à medida.
4. Os dois ecrãs mostram **6 dígitos** calculados a partir das duas chaves e dos dois ids (`check_digits`). A pessoa diz que sim no primeiro dispositivo só se
   o segundo mostrar os mesmos dígitos.
5. O primeiro dispositivo sela `K` para o novo (`wrap_for_pairing`) com uma chave feita a partir de uma troca **X-Wing** com a chave [[glossary#x-wing|X-Wing]] do dispositivo novo e de uma
   troca X25519 entre a chave de emparelhamento e a chave X25519 do dispositivo novo, de modo que um
   servidor que guarde hoje o invólucro não o consiga abrir, nem com um computador quântico no futuro. Depois confirma o dispositivo e acrescenta-o à lista
   `devices` selada.

Se terminar de qualquer outra forma (um não, um tempo esgotado), o servidor esquece o dispositivo que se inscreveu com o código. O primeiro dispositivo de todos é feito com um **código de configuração** que o
administrador do servidor cria (`sync-server.py add-space`).

### Um ciclo de sincronização {#cycle}

O `osyr sync now` é o que {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.service}} executa, iniciado por
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.timer}}. O temporizador está **desligado por omissão**: os comandos dizem à pessoa para executar
`systemctl --user enable --now osyr-sync.timer`. Quando ligado, corre dois minutos após o arranque e depois 5 minutos após o fim de cada execução (`OnUnitInactiveSec=5min`), com prioridade baixa (`Nice=10`, E/S ociosa).
O serviço não faz nada a menos que `~/.local/share/osyr/sync/keys.json` exista.

O motor ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py#Engine}}, método `cycle`) faz duas fases:

- **Para cima.** Cada fonte é percorrida. Um item cujo conteúdo difere do último sincronizado é selado e enviado com o contador seguinte deste dispositivo no seu
  **vetor de versões** (uma pequena tabela "dispositivo -> quantas alterações fez", que diz qual de duas versões é mais recente). O envio diz que versão espera (`If-Seq`); um 409
  significa que outro escreveu primeiro, e as duas são fundidas.
- **Para baixo.** As alterações do servidor desde o último número de sequência visto são obtidas e abertas. Uma versão mais antiga do que a conhecida é ignorada (uma repetição);
  uma mais nova é escrita localmente se a local não tiver mudado desde a última sincronização; caso contrário é um **conflito**.

A regra para os conflitos é que **nada se perde**. Uma nota, um documento ou uma conversa mantém a versão local e escreve a outra ao lado, como
`<name> (from <device>).<ext>`, e o assistente é informado no turno seguinte. Nos eventos do calendário ganha a hora mais tardia e o outro vai para o `.versions` da Agenda;
as notas de memória mantêm ambas. Uma edição ganha sempre a uma eliminação, e as eliminações viajam como pequenas marcas de eliminação seladas.

### Esquecer um dispositivo {#forget}

O `osyr sync forget <name>` serve para um dispositivo perdido ou oferecido. A partir daí o servidor recusa-o, e o dispositivo onde o comando é executado **roda a chave**: um novo `K` na
época seguinte é embrulhado para cada dispositivo que resta (`wrap_rotation`), e os itens são selados de novo com ela (`start_reseal`), para que o dispositivo esquecido não possa ler o que for
escrito depois. Os outros dispositivos adotam a chave nova na sincronização seguinte. Os dados que ele já tinha continuam, claro, nele.

### Quem o pode executar {#only-person}

Os comandos são da pessoa. O `run` em `sync/cli.py` recusa com `USER_ONLY` quando é chamado com `--json` ou de dentro de uma sessão de conversa (`OSYR_CHAT_SESSION`),
e os que mudam quem está dentro recusam sem um terminal. Também recusa executar como root (`NOT_AS_ROOT`).

## O servidor de sincronização {#server}

{{file:scripts/sync-server.py}} é um servidor Python de biblioteca padrão (HTTP e SQLite) que "keeps the encrypted items of one person's OSYR devices; it cannot read them" (guarda os itens cifrados dos dispositivos OSYR de uma pessoa; não os consegue ler). Escuta
atrás do Apache, em `/osyr-sync/v1/`. Os seus recursos, em `route`: `enroll`, `invite`, `changes`, `devices`, `pairing/<slot>`, `items/<name>`, `keys/<device>`.

- Um **espaço** é o armazém de uma pessoa, com um limite de tamanho (`DEFAULT_QUOTA`, 2 GiB). O administrador cria um no servidor com `add-space`, que mostra o código de configuração uma só vez; `list-spaces` e `remove-space` são os outros
  dois comandos de administração, executados no servidor, nunca por HTTP.
- Os tokens, os códigos de configuração e os códigos de convite são guardados apenas como hashes SHA-256. Os códigos de configuração duram 7 dias (`SETUP_TTL`), os de convite 10 minutos (`INVITE_TTL`).
- Os códigos errados têm limite de frequência por endereço (`WRONG_PER_ADDRESS`) e no total (`WRONG_ALL`). Um item tem no máximo 64 MiB (`MAX_ITEM`).
- O código de emparelhamento viaja num cabeçalho (`X-Pair-Code`), não no URL, porque os URL acabam nos registos do servidor web. Nomes, tokens e endereços não são registados.
- Um corpo JSON é descodificado como UTF-8 estrito; um que não o seja, ou que aninhe mais fundo do que o Python consegue analisar, recebe um `400`.

## `filekey.py`: segredos em repouso no telemóvel {#filekey}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/filekey.py}} é um pequeno auxiliar para a aplicação do telemóvel. No computador, os ficheiros secretos das chamadas e da sincronização são ficheiros simples com modo 0600 em pastas 0700, protegidos pela
cifra do disco. A aplicação Android acrescenta uma camada: dá a cada programa Python uma chave (ela própria guardada pelo keystore do Android) na entrada padrão, e o `set_key` faz com que
os escritores de ficheiros secretos os selem como `MAGIC || nonce || AES-256-GCM(...)`, com o nome do ficheiro nos dados autenticados, para que um ficheiro selado não possa ser posto no lugar de outro. Sem chave
(o computador), `seal` e `open` não fazem nada e cada ficheiro fica byte a byte como antes. Quando um ficheiro existe mas não pode ser aberto, os leitores lançam `Locked` e nunca o tratam como "ainda não há ficheiro", para que uma identidade de chamada nova ou chaves de sincronização novas
nunca sejam criadas por engano por cima de um ficheiro bom.

## Partilhar ficheiros com um telemóvel {#share}

O `osyr share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py}}) tem três formas:

| Comando | O que faz |
| --- | --- |
| `osyr share <files...> [--minutes N]` | serve os ficheiros; o telemóvel lê um código QR e descarrega-os (vários ficheiros: um zip) |
| `osyr share receive [--minutes N]` | o telemóvel abre uma página, escolhe ficheiros e envia-os; ficam em `~/Downloads/phone` |
| `osyr share stop` | termina o que está a ser partilhado |

Por omissão são 10 minutos (`DEFAULT_MINUTES`), no máximo 60. Porque HTTP simples e não HTTPS: um telemóvel mostra um aviso assustador para um certificado autoassinado (ensinando as pessoas a clicar sem ler), e não existe
nenhum certificado público para um endereço da rede doméstica. O cabeçalho do `share.py` enumera o que o torna seguro mesmo assim.

### Os passos {#share-steps}

1. **Onde estou?** O `lan.current()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lan.py}}) encontra a rede doméstica: uma interface física (wifi ou cabo, nunca uma VPN, uma ponte de contentores ou o loopback) com um endereço IPv4 privado
   (10/8, 172.16/12, 192.168/16) numa sub-rede não maior do que um /16. Um endereço público é recusado.
2. **Perguntar à pessoa.** O `start` faz uma pergunta que nomeia a rede (o nome da wifi ou "the cable", o cabo) e cada ficheiro, com um token de confirmação. Na conversa, esta é a pergunta do próprio comando
   (`CONFIRM_REQUIRED`), nunca respondida com "sempre". Os ficheiros que são segredos (`zones.hidden`: palavras-passe, chaves) são recusados.
3. **Abrir os ficheiros uma vez**, depois do sim (`Share`), e fazer um **token aleatório de 128 bits** (`secrets.token_urlsafe(16)`) que vai no endereço: `http://<address>:<port>/<token>/`. O endereço nunca corresponde a um caminho.
4. **Escutar** apenas no endereço da rede doméstica, numa porta aleatória (`Server`).
5. **Abrir a firewall para essa porta** com o `osyr-share-port` (abaixo).
6. **Mostrar o código QR** numa janela (`window_qr`) ou no terminal; o endereço passa por um ficheiro ou um pipe, nunca por uma linha de comandos.
7. **Servir** até ao descarregamento, ao limite de tempo, a Ctrl+C ou a `osyr share stop`; depois fechar a porta, a janela e os ficheiros. Só os endereços da sub-rede doméstica são atendidos (`allowed`); um token errado conta, e depois de `BAD_MAX` (50) pedidos errados pára
   (`PROBED`).

Receber escreve apenas em `~/Downloads/phone` com um nome limpo que nunca substitui um ficheiro, com limites: 4 GiB por ficheiro, 8 GiB no total, 500 ficheiros, e sempre `RECEIVE_KEEP_FREE` (1 GiB) livre no disco.
O registo da ferramenta guarda contagens, tamanhos e durações, nunca nomes, endereços nem o token.

### Abrir uma porta da firewall {#share-port}

A firewall normalmente recusa tudo o que entra ([[security-hardening]]). Uma partilha precisa de uma porta aberta à sub-rede doméstica. Isso precisa de root, e a pessoa não deve precisar de uma palavra-passe a cada partilha, por isso:

- {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-share}} deixa os membros de `osyr-people` executar `/usr/lib/osyr/osyr-share-port open *` e `close *` sem palavra-passe, e mais nada. O nome ordena-se depois de `wheel` de propósito: o sudo usa a última regra que corresponde.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-share-port}} corre como root e verifica tudo por si: a porta é 1024-65535, os minutos 1-60; calcula ele próprio a sub-rede (nunca a recebe de quem chama);
  só abre uma porta se um processo `osyr share` da pessoa que executou o sudo (`SUDO_UID`) estiver **a escutar nela nesse momento** no endereço doméstico (lê `/proc/net/tcp` e depois que processo detém esse socket);
  e nunca mais de `MAX_OPEN` (2) portas ao mesmo tempo. Assim nenhum outro programa o pode usar para abrir a firewall.
- A porta entra no conjunto [[glossary#nftables|nftables]] `share4` da tabela `inet osyr` **com um limite de tempo** (os minutos mais um). Se o `osyr share` for morto, o kernel fecha a porta quando o tempo acaba. Recarregar a firewall esvazia o conjunto.
  Fechar não precisa de verificações, já que só retira acesso.

## O que isto não faz {#limits}

- A sincronização esconde o **conteúdo**, não **que sincroniza**: o servidor vê quantos itens há, os seus tamanhos, quando mudam e de que endereço. Os nomes dos itens ficam escondidos.
- Um dispositivo que foi sincronizado e depois esquecido guarda o que já tinha.
- Uma partilha usa HTTP simples na rede doméstica: alguém na mesma wifi que consiga observar o tráfego poderia ver o ficheiro durante o descarregamento. O token, o descarregamento único e o limite de tempo reduzem o que poderia fazer.
- O OSYR não sabe qual é a sua wifi: pergunta de cada vez.
