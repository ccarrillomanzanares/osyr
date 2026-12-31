---
id: guards
title: Guardas: o que o assistente pode executar e as perguntas que faz
short: Guardas e perguntas
summary: O código fixo entre o modelo e o sistema: o classificador de shell, os sítios protegidos, a pergunta sim/sempre/não, os comandos de administrador e o caminho de volta das ferramentas de ficheiros.
commit: cce617bf
---

## Porque existe esta peça {#why}

O assistente é um pequeno modelo de linguagem. É útil porque pode executar comandos, e é perigoso pela mesma razão:
pode ler mal um pedido, copiar um comando nocivo de uma página web que leu, ou simplesmente estar errado. Por isso o
OSYR põe **código fixo** entre o modelo e o sistema. O modelo propõe; este código decide, e a pessoa tem a última
palavra. Nenhuma parte dessa decisão é tomada pelo modelo, e o modelo não a pode alterar.

O código faz três trabalhos:

1. **Classificar** cada comando de shell antes de correr: deixá-lo passar, perguntar à pessoa ou recusá-lo.
2. **Proteger sítios**: chaves, palavras-passe, os ficheiros do próprio OSYR e os ficheiros lidos no início de sessão
   nunca são tocados em silêncio.
3. **Guardar um caminho de volta**: os ficheiros que o assistente escreve são guardados primeiro, e `osyr files undo`
   repõe-nos.

:::why
O classificador é uma lista de padrões, e uma lista pode ser contornada. Protege contra os *erros* do modelo; não é um
muro contra um ataque determinado. O seu próprio cabeçalho di-lo
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}}). Os limites verdadeiros vêm de outro lado: a shell
corre como a pessoa, nunca como root; o root precisa de `sudo` e da palavra-passe da pessoa; e o sistema de base é
substituído por inteiro pelas atualizações ([[security-hardening]]). A única regra que torna a lista segura de usar é:
**tudo o que o classificador não compreende é perguntado, nunca deixado passar.**
:::

## Onde corre {#where}

Tudo começa em `run_shell` em {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat#run_shell}}, a função por trás da
ferramenta `shell` do assistente ([[assistant]]). Por ordem:

1. `shellguard.classify()` dá um veredicto.
2. Um bloqueio é devolvido ao modelo como um erro com uma sugestão; nada corre.
3. Se o conteúdo de um ficheiro fosse para um fornecedor remoto, a pessoa é questionada primeiro.
4. Um veredicto "confirm" é verificado contra as permissões guardadas; se nenhuma serve, a pessoa é questionada.
5. Se parte do comando usa `sudo`, a palavra-passe é verificada (`security.verify`).
6. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py#run}} executa o comando.
7. Cada pedido é escrito numa linha de auditoria (`audit` em `shell.py`): comando, classe, resposta, código de saída.

O ficheiro de auditoria é `~/.local/state/osyr/shell.log`. Fica no computador e o `osyr-diag` não o recolhe.

## O classificador {#classifier}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#classify}} recebe o texto do comando, a pasta atual e a
pasta pessoal, e devolve um dicionário. A sua `class` é uma de três palavras:

| Classe | Significado | O que o chat faz |
| --- | --- | --- |
| `pass` | só lê | executa-o sem perguntar |
| `confirm` | altera algo, ou não pode ser analisado | pergunta à pessoa |
| `block` | nunca executar | não o executa; diz ao modelo porquê |

Um bloqueio tem também um `code`, para que o modelo saiba o que fazer a seguir: `BLOCKED` (perigoso), `INTERACTIVE`
(precisa de um teclado), `USE_OSYR_TOOL` (use a ferramenta `osyr` em vez da shell), `USER_ONLY` (só a pessoa o pode
fazer), `TOO_WIDE` (leria uma pasta inteira com um sítio escondido lá dentro) e `USE_OTHER_COMMAND` (`dmesg`, que aqui
está fechado às contas normais: a sugestão nomeia `journalctl -k`). O dicionário também lista os ficheiros cujo
conteúdo chegaria ao modelo (`reads`), se se usa `sudo` (`root`), os ficheiros de início de sessão que escreveria
(`login`) e os nomes que enviaria para a rede e que a pessoa não escreveu (`sends`).

### As camadas {#layers}

`classify` trabalha em camadas, das baratas e estritas às detalhadas:

1. **Forma do texto.** Mais de 4000 caracteres, ou um caracter que não aparece no ecrã (um retorno de carro, um
   caracter de controlo, marcas de direção do texto) é bloqueado: esses caracteres podiam esconder parte do comando na
   pergunta que a pessoa lê.
2. **Padrões em bruto** (`RAW_BLOCK`): uma bomba fork, código encaminhado de `curl` ou `wget` para uma shell ou
   interpretador, e os próprios sockets de controlo do OSYR são bloqueados onde quer que apareçam no texto.
3. **Análise léxica** (`lex`, `scan`): o texto é cortado em comandos simples como o bash o cortaria, com as suas
   aspas, barras invertidas, `&&`, `|` e redirecionamentos. As palavras com chavetas como `a{b,c}` são abertas
   (`braces`). As substituições (`` ` ``, `$(`), os here-documents e os ciclos tornam o comando **opaco**: não pode ser
   lido, por isso pergunta. Se um comando opaco também nomeia um sítio escondido, ou parece uma formatação de disco,
   uma shell de root ou `rm -rf /`, é bloqueado em vez disso.
4. **Cada comando simples** (`classify_simple`): `sudo`, `env`, `nice`, `timeout` e atribuições de variáveis do início
   são retirados (`strip_wrappers`; `sudo` define `root`; uma atribuição que não seja de língua ou de terminal faz o
   comando perguntar). Depois, uma longa cadeia de verificações, entre elas: editores e outros programas que precisam
   de teclado; shells com `-c` (o comando interior é classificado); comandos de pessoas e de sincronização,
   `osyr-diag`, `osyr-tabkey` (o programa por trás de Super+Esquerda e Super+Direita, que escreve no navegador) e a câmara e a partilha de ecrã da chamada (`USER_ONLY`); executar `osyr release sign` ou o seu script, e `ssh-keygen -Y sign` (`USER_ONLY`; ler o script não é recusado); o próprio `osyr` (passa pela ferramenta
   `osyr`); gestores de pacotes (o OSYR não tem `apt`; a sugestão diz para usar `/update` e a caixa, [[the-box]]); a
   área de transferência e o ecrã (cada um tem a sua ferramenta); discos, arranque e `cryptsetup`; `kill`;
   `systemctl`; bits [[glossary#setuid|setuid]]; arquivos, impressão, digitalização, formulários PDF e abrir um
   ficheiro (redirecionados para as ferramentas `osyr`).
5. **As escritas** passam por `check_write` (secção seguinte).
6. **As leituras.** Só um comando que se sabe que lê pode `pass`: um da lista de leitores (`READERS`, com as opções
   exatas que são seguras em `OPTIONS`), ou um dos programas verificados um a um (`find`, `sed`, `awk`, `journalctl`,
   `git`, `systemctl status`, `ip`, uma listagem de `tar`...). Uma opção desconhecida, um paginador com opções,
   `find -exec`, `sed` ou `awk` com um script que podia escrever ou executar algo, uma leitura de um dispositivo:
   tudo passa a `confirm`, e o mesmo acontece com qualquer programa que não se saiba ser só de leitura.
7. **A linha inteira.** Ganha o pior veredicto dos comandos simples. Um `&` em segundo plano, várias linhas, um programa
   arrancado de um caminho (`./ls`), ou uma variável desconhecida também baixam `pass` para `confirm`.

Um bloqueio está afinado com uma falha real de 21 de dezembro de 2026: perguntado «o Firefox está instalado?», o modelo correu `which firefox`, não encontrou nada e tentou instalá-lo. O navegador do OSYR é o OSYR Browser, construído a partir do código do Firefox e fora do PATH da shell ([[the-box#other-browser]]). Assim, um comando chamado `firefox` (ou `mozilla-firefox`, `firefox-esr`, `osyr-browser`), e `which`, `dpkg`, `apt`, `snap` e semelhantes quando o nomeiam, são bloqueados com `USE_OSYR_TOOL` e `FIREFOX_HINT`, que diz para o abrir com a ferramenta do navegador e não instalar outro. A mesma dica é acrescentada quando `osyr` é corrido na shell para o instalar ou procurar, e também quando o comando vem depois de `exec`, de `env` com opções ou de um redirecionamento para um ficheiro (`firefox_led`).

### Sinais, a voz e o ambiente de trabalho {#signals}

Desde a v0.71.0 o assistente pode ser alcançado a partir de qualquer janela ([[voice-anywhere]]), e o chat toma as
palavras que chegam pelo premir para falar como da própria pessoa. Três tipos de linhas podiam falsificar isso, por isso
`signal_check` e os seus vizinhos em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} decidem-nas
quando a linha é verificada:

| A linha | O que acontece |
| --- | --- |
| um sinal ao chat ou a um processo à sua volta (`kill`, `pkill`, `killall` por número, nome ou padrão; `skill`, `snice`) | recusada, `SIGNAL_REFUSED`: `protected_pids` olha para o próprio chat, o chat nomeado no seu ficheiro de pid, os seus pais e os seus filhos |
| um sinal cujo alvo só é escolhido quando a linha corre (`kill $X`, `kill $(pgrep ...)`, `xargs kill`, `find -exec kill`, um ciclo), ou um alvo que não é um número simples (`+PID`, um número com espaços) | recusada, `SIGNAL_REFUSED` |
| uma linha que define `FALKEN_FRONT` ou `FALKEN_STAY` | recusada: são definições do próprio chat para as aplicações que executa ([[voice-anywhere#away]]) |
| `osyr-voice` em qualquer forma (também através de `setsid`, `env`, `bash -c` ou de um padrão que o possa nomear) | recusada, `USER_ONLY`: as teclas de voz são da pessoa |
| `swaymsg`, `i3-msg` ou `sway` com `exec` | recusada, `USE_OSYR_TOOL`: arrancaria um programa fora de todas as verificações |
| `kill NÚMERO` de outro processo | pergunta, com as palavras "it stops or signals a process; a signal to the assistant's own chat could make it take words as yours" (`SIGNAL_SAYS`) |
| um programa que escreve (`wtype`, `ydotool`, `xdotool`...) | pergunta: escreve ou clica nas janelas como se fosse a pessoa |
| o código de um interpretador ou um script (`python3 -c`, `bash script.sh`) | pergunta, dizendo "it runs code that can do anything you can" (`RUNS_CODE`) |

Os ficheiros da voz (a caixa de entrada, a gravação, o ficheiro de pid do chat) estão na pasta de execução escondida,
por isso uma linha que os escreva ou leia é recusada pelas zonas abaixo ([[voice#ptt]]).

Outras duas recusas, ambas `USE_OSYR_TOOL`, protegem a pergunta sobre uma página do navegador ([[assistant#after-firefox]]). A ligação do navegador serve sem perguntar um comando escrito pela pessoa, e a um programa do assistente só o que a pessoa permitiu. Por isso uma linha não pode definir, esvaziar nem retirar as variáveis que dizem que é do assistente (`OSYR_CHAT_SESSION`, `FALKEN_ASSISTANT`, `FALKEN_CALLER` e as restantes de `MARKS`), e o `osyr` nunca é corrido através de um programa de fora da cerca ou de um terminal criado pela própria linha (`systemd-run`, `dbus-send`, `tmux`, `script`, `at`, `ssh localhost`...; `OTHER_DOOR`), onde poderia passar por um comando escrito pela pessoa.

Algumas verificações estão afinadas por falhas reais. O `git` só é de leitura se as definições do próprio repositório
não conseguirem fazer o git executar um programa (`git_repo_runs`). Um nome que uma consulta ou um ping (`ping`, `dig`,
`host`, `nslookup`, `getent`, `resolvectl`) enviaria para a rede, e que a pessoa nunca escreveu, faz o comando
perguntar e fica listado em `sends` (`lookup`, `sent`), porque um modelo que tenha lido um segredo podia escondê-lo num
nome de anfitrião. Os endereços numéricos deste computador ou da rede doméstica não contam.

### A linha simples {#effect}

Para comandos pesados, `effect()` escreve uma frase simples que é mostrada acima da pergunta e é calculada a partir dos
ficheiros reais, nunca pelo modelo: por exemplo "This deletes 214 files (1.2 GB) in ~/Downloads" (Isto apaga 214
ficheiros (1,2 GB) em ~/Downloads), "This restarts the wifi: it is off for a moment" (Isto reinicia a wifi: fica
desligada por um momento), "This turns the computer off" (Isto desliga o computador) ou, para `osyr-logout` e
`swaymsg exit`, "This logs you out: every window closes and anything not saved is lost" (Isto termina a sua sessão:
todas as janelas fecham e o que não estiver guardado perde-se) (`LOG_OUT`). Pára de contar aos 200 000 ficheiros ou
aos 2 segundos (`COUNT_LIMIT`, `COUNT_SECONDS`).

## Zonas e sítios protegidos {#zones}

Antes, cada programa tinha a sua própria lista de "sítios a não tocar" e as listas discordavam. Agora um ficheiro
guarda-as: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}. É lido pelo classificador, pela ferramenta
de escrita, pelo `osyr files` e pela caixa ([[the-box]]). Tem três conjuntos:

| Conjunto | Exemplos | O que acontece |
| --- | --- | --- |
| **HIDDEN** | `~/.ssh`, `~/.gnupg`, `~/osyr-keys`, armazéns de palavras-passe, `/etc/shadow`, `/etc/ssh`, chaves wifi, históricos da shell, as definições e conversas do próprio OSYR (`~/.config/osyr`, `~/.local/state/osyr`), o `/run/user/<uid>/osyr` da sessão, as pastas onde o navegador encontra programas para executar (`~/.mozilla/native-messaging-hosts` e as suas parentes, [[the-box#other-browser]]), as pastas do próprio navegador fora das do OSYR (`~/.osyr-browser`, `~/.cache/mozilla`), as definições do podman (`~/.config/containers`) | nunca lidos, nunca alterados pelo assistente |
| **LOGIN** | `~/.bashrc`, `~/.bash_profile`, configuração do sway e do systemd do utilizador, `~/.local/bin`, `~/.ssh/config`, e todos os ficheiros que a sessão executa a partir da pasta pessoal (`SESSION_FILES`, `SESSION_DIRS`, também só de leitura na caixa, [[the-box#session-files]]) | lidos livremente; uma escrita pergunta sempre, com uma linha de aviso |
| **SYSTEM** | `/etc/sudoers*`, `/etc/passwd`, `/etc/fstab`, `/etc/pam.d`, `/boot`, `/var/lib/osyr` | as escritas são bloqueadas |

`hidden(path)` responde "keys", "own" ou "app" (o que uma aplicação guarda para si, como o lixo das notas) ou nada.
Algumas coisas dentro de pastas escondidas ainda podem ser lidas: chaves públicas (`.pub`), `known_hosts`, e os
ficheiros de saída que o próprio OSYR diz ao modelo para ler (`OPEN`, `OPEN_OWN`). `hidden_inside(folder)` responde
por um programa que vai percorrer uma pasta inteira, por isso `grep -r` sobre a pasta pessoal é bloqueado como
`TOO_WIDE` e a sugestão diz ao modelo para nomear uma pasta mais estreita.

O classificador também põe qualquer caminho numa **zona** (`zone()` em `shellguard.py`):

- `user`: a pasta pessoal, as pastas temporárias e os suportes amovíveis (`/tmp`, `/var/tmp`, `/run/media`, `/mnt`,
  `/media`). As alterações perguntam.
- `config`: `/etc`, `/var`, `/proc`, `/sys`, `/run`, `/srv`, `/home`. Um ficheiro pergunta; estas pastas em si, e uma
  alteração ou eliminação recursiva perto do seu topo, são bloqueadas.
- `base`: tudo o resto, o próprio sistema. As alterações são bloqueadas, porque o sistema é substituído por inteiro
  pelas atualizações.
- `dev`: `/dev`. Escrever num dispositivo de disco é bloqueado.

`check_write()` aplica isto a cada destino. Primeiro resolve `~`, `..` e ligações simbólicas, por isso uma ligação na
pasta pessoal que aponta para `/etc` é vista como `/etc`. Bloqueia, entre outros: os programas e o registo do próprio
assistente, os sítios escondidos, os ficheiros SYSTEM, `rm` da pasta pessoal inteira ou de "tudo dentro" de uma
pasta, alterações recursivas que chegariam às pastas pessoais de outros utilizadores, e uma mudança ou eliminação de
pasta que levasse também consigo um sítio escondido.

## Permissões guardadas: "sim, sempre" {#rules}

A pergunta tem três respostas: sim, não, ou **a** (sempre). A pergunta é `ask()` em `osyr-chat`; mostra `[y/a/N]`
quando um "sempre" é possível e `[y/N]` quando não. O que mais a pessoa escreva não é uma resposta: é enviado ao modelo
como "o que fazer em vez disso" (`declined` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/rules.py#declined}}). A única exceção é um comando do chat (uma linha como `/talk off`): `slash_answer` no `osyr-chat` conta-o como um não, executa-o como o comando do chat que é e diz ao modelo apenas que a pessoa recusou.
As palavras de sim e de não são as mesmas nas sete línguas do OSYR (veja [[osyr-cli]]).

Um "sempre" é guardado em `~/.config/osyr/permissions.json` (`load`, `add`, `save` em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}; o ficheiro tem modo 0600). `/permissions` lista as
regras, e `/permissions remove <número|all>` retira-as. Uma regra é deliberadamente estreita.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#rule}} constrói-a com três coisas: o programa, o seu
subcomando e a pasta: "`git commit` em `~/project`". Recusa construir uma regra, para que a pergunta venha sempre,
para:

- comandos de administrador (`sudo`) e tudo o que não possa ser analisado;
- linhas que alteram coisas com mais de um programa;
- programas cujos argumentos podem executar ou enviar qualquer coisa (`NO_RULE`: `sed`, `awk`, `find`, `curl`, `ssh`, `ssh-keygen`, `ssh-add`, `gpg`, `rsync`, `dd`...);
- a própria pasta pessoal, tudo fora da zona do utilizador, os sítios escondidos ou de início de sessão, e as pastas
  `.git`;
- comandos `git` sobre os quais se pergunta por causa das definições do repositório.

Mais tarde, `allowed_by` só aceita um comando se a sua regra tem o mesmo programa e subcomando e fica dentro de uma
pasta guardada. A mesma ideia cobre as escritas de ficheiros (`{"write": folder}`) e o envio de ficheiros a um
fornecedor remoto (`{"send": folder, "provider": ...}`). As regras guardadas são ignoradas num turno que veio pelo
microfone, porque um microfone ouve a sala (`saved_rules` em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.saved_rules}}).

Para os comandos `osyr` a mesma ideia aplica-se com outra chave (`always_key`), e alguns comandos estão numa lista que
**nunca** é "sempre" (`NO_ALWAYS`: extrair e criar arquivos, `ai`, `update`, `box install`, `print`, `passwords`,
`backup restore`, gravação do ecrã...).

## O que a pessoa vê na pergunta {#question}

Antes de `Run '...'?` (Executar '...'?) o chat pode escrever até quatro linhas simples: "as administrator: your
password may be asked" (como administrador: pode ser pedida a sua palavra-passe), a linha `effect`, o aviso de início
de sessão (`zones.login_note`: "This changes ~/.bashrc, which runs or is read every time you log in" (Isto altera
~/.bashrc, que é executado ou lido de cada vez que inicia sessão)) e "This sends a name you did not type to the
network" (Isto envia para a rede um nome que não escreveu). Depois a pergunta. A linha de auditoria regista a resposta.

Ler uma página do navegador, ou agir nela, tem uma pergunta própria, com palavras fixas do OSYR, o sítio real do separador e sem «sempre» ([[assistant#after-firefox]]).

## Ficheiros escritos pelo assistente, e o caminho de volta {#edits}

Duas ferramentas, `write` e `edit`, alteram ficheiros de texto
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/edits.py}}). Estão **desligadas por predefinição**: o `osyr-chat`
só as liga quando `OSYR_WRITE=1` está definido (o modelo pequeno usava-as mal nos testes). `osyr files undo` funciona
das duas maneiras.

Uma alteração faz-se em três passos, para que a pessoa a veja antes de acontecer:

1. `plan_write` / `plan_edit` verificam o sítio com as mesmas regras da shell (`check_write`), recusam ficheiros
   binários, ficheiros com mais de 100 000 caracteres, um texto `old` que falta ou aparece mais de uma vez, e devolvem
   um diff curto.
2. O chat mostra o diff e pergunta `Change <file>?` (Alterar <ficheiro>?) ou `Create <file>?` (Criar <ficheiro>?). Um
   "sempre" aqui é `{"write": folder}`, oferecido só para pastas normais da zona do utilizador (`edits.rule`).
3. `apply` guarda a versão anterior em `~/.local/state/osyr/undo/` (com o caminho, a hora e se precisou de root) e
   depois escreve o ficheiro inteiro de uma só vez: um ficheiro temporário com um nome aleatório, nunca através de uma
   ligação, depois `os.replace`. As últimas 20 alterações são guardadas (`KEEP`).

`osyr files undo` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py#undo}}) repõe a última versão guardada,
ou apaga um ficheiro que era novo. É perguntado sempre, nunca "sempre", e diz à pessoa que ficheiro e que alteração
desfaz. Um ficheiro em que a conta da pessoa não pode escrever é escrito e restaurado com `sudo dd ... oflag=nofollow`
depois da verificação da palavra-passe.

## Comandos de administrador: `osyr sys sudo` {#sudo}

O assistente nunca tem a palavra-passe de administrador. Quando um comando usa `sudo`, a palavra-passe é escrita pela
pessoa, no terminal do chat, **para o próprio sudo**; nem o modelo nem o programa de chat a veem. Só o *tempo que o sudo
a recorda* é uma definição, tratada por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/security.py}}:

| Valor | A palavra-passe é escrita |
| --- | --- |
| `always` | para cada comando de administrador, e esquecida logo |
| `task` | para as ferramentas de ficheiros: uma vez por cada coisa que a pessoa pede (até o turno acabar). Um comando de **shell** como administrador pergunta sempre de novo |
| `minutes` (por defeito) | para as ferramentas de ficheiros: uma vez, e o sudo lembra-a 5 minutos (`/etc/sudoers.d/00-osyr-defaults`). Um comando de **shell** como administrador pergunta sempre de novo |

O valor está em `/etc/osyr/security.conf` (`SUDO_PASSWORD=`). Um ficheiro em falta dá a predefinição; um valor ilegível
ou mal escrito dá o **mais estrito**, `always` (`parse`). O chat chama `verify()` antes de um comando de administrador,
`after_command()` depois de cada chamada de ferramenta e `turn_ended()` quando o turno termina.

Dois pontos mantêm isto honesto. Primeiro, um comando que *não* foi aprovado como administrador corre numa sessão nova
sem terminal (`run` em `shell.py`, `admin=False`), por isso não pode usar a palavra-passe que o sudo recorda. Segundo,
mudar a definição é ele próprio guardado: `osyr sys sudo always|task|minutes` pede sempre primeiro a palavra-passe à
pessoa (depois de `sudo -k`), o chat nunca oferece "sempre" para isso, e o ficheiro só é escrito pela segunda metade do
comando, arrancada sob `sudo` com `--elevated`.

## A vedação do terminal e o que uma linha deixa para trás {#fence}

Um só facto causava dois riscos: um comando do modelo partilha com a pessoa o terminal do chat. Uma linha podia imprimir ali uma falsa pergunta de palavra-passe ou ler as teclas premidas, e um trabalho que uma linha de administrador deixou a correr podia usar a palavra-passe que o sudo lembra para esse terminal. Desde a v0.65.0 quatro camadas respondem.

- **Sem agente de chaves.** Uma linha arranca sem `SSH_AUTH_SOCK` nem `SSH_AGENT_PID`: o agente SSH da pessoa assinaria sem pedir a frase-passe. Também não recebe o bilhete do pedido para o navegador (`FALKEN_GRANT*`, `line_env`).
- **Uma linha sem direitos de administrador é vedada pelo kernel.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence.py}} constrói um conjunto de regras Landlock que permite tudo exceto os dispositivos de terminal (`/dev/pts`, `ptmx`, `tty` e o dispositivo de consola ou série do próprio chat, achado pelo seu número de dispositivo); {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence_exec.py}} aplica-o, com `no_new_privs`, mesmo antes de o bash arrancar. O kernel julga o ficheiro a que um caminho leva, por isso nenhuma forma de o escrever o contorna. Onde falta o Landlock ou o lançador falha, a linha não corre a menos que se pergunte à pessoa por essa mesma linha, sem «sempre». O preço: os programas que criam um terminal próprio (`tmux`, `screen`, `script`, `ssh -t`) e os auxiliares setuid (`swaylock` ou `podman` à mão) não funcionam a partir da shell do assistente; as ferramentas `osyr` do bloqueio e da caixa não são vedadas.
- **Uma linha com direitos de administrador mantém o terminal**, porque o sudo precisa dele, logo não se pode vedar. `terminal_reach` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} recusa o que consegue ler: uma palavra que é ou pode ser um dispositivo de terminal (também construída com variáveis, padrões, ligações ou `$(...)`), e `sudo -S` e `-A`. Esta verificação não é completa; o controlo é a aprovação da pessoa da linha que lhe é mostrada.
- **Cada linha de administrador corre num grupo de controlo próprio** (`_admin_line` e `end_line` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/line_exec.py}}): é lançada com `systemd-run --user --scope`. Quando a linha acaba, esgota o tempo ou é interrompida, o chat faz o kernel terminar tudo o que está no grupo (`cgroup.kill`), varre a sessão do terminal à procura do que a linha lançou (`sweep`, `strays`) e executa `sudo -k`. Nada do que uma linha de administrador deixa continua a correr nem guarda a palavra-passe, e por isso `task` e `minutes` já não se arrastam entre dois comandos de shell como administrador. Na imagem, se não se puder criar o grupo a linha é recusada; um resto que não se consiga matar faz recusar a linha de administrador seguinte. O próprio chat não é despejável (`protect_self`).
- **As linhas que pedem a um programa fora da vedação que aja** (`systemd-run --user`, `at`, uma entrada do cron, `dbus-send`, premir teclas) perguntam sempre (`swaymsg exec` é recusado, [[guards#signals]]), nunca oferecem «sempre» e dizem porquê (`outside`). Um comando `swaymsg` que nomeia uma janela do navegador (`osyr-browser`, e os ids que teve antes) também pergunta (`BROWSERS_REASON`), porque as ferramentas de navegador do assistente trabalham na janela de navegador que a pessoa olhou por último, e mudar o foco alteraria isso. `crontab`, `osyr-status` e `osyr-firstboot` chamam eles próprios `sudo -n`, que a vedação travaria, por isso só correm em formas inteiras conhecidas (`wrapper_shape`), numa sessão sem terminal.

As contas são da pessoa: as ferramentas de contas e os ficheiros que definem quem existe e quem administra (`useradd`, `passwd`, `usermod`, `/etc/passwd`, as regras do sudo, `pam.d`...) são recusados com `USER_ONLY`, e diz-se ao modelo que remeta para `osyr people`. `account_line` lê a linha como o bash fará, e uma rede de segurança (`backstop`) recusa o que não consegue ler por inteiro sempre que a linha correria com os direitos.

Não coberto: uma falsa janela de palavra-passe desenhada no ambiente de trabalho; um resto que se muda para outro grupo de controlo e chama `setsid`; o código que um intérprete executa; e qualquer programa arrancado fora da vedação, que corre com todos os direitos da pessoa.

## O editor que nunca abre: `no-editor` {#no-editor}

A shell do assistente não tem teclado. Um programa que abre sozinho um editor (`crontab -e`, `git commit` sem
mensagem, `systemctl edit`, `visudo`) esperaria até ao limite de tempo. `run` em `shell.py` define `EDITOR`, `VISUAL`,
`GIT_EDITOR`, `SYSTEMD_EDITOR` e `FCEDIT` como {{file:board/osyr/rootfs-overlay/usr/lib/osyr/no-editor}}, um script de
cinco linhas que escreve o que fazer em vez disso ("write the file with a command...", escreva o ficheiro com um
comando...) e termina com um erro. O classificador bloqueia à partida os casos óbvios (`wants_editor`, com sugestões
como `HINT_CRON` e `HINT_GIT_MESSAGE`); o `no-editor` apanha os que não viu. O `shell.py` também define `LC_ALL=C`,
sem paginador e sem cor, para que a saída seja a mesma em qualquer língua, e corta o que o modelo vê (2800 caracteres
de saída, 700 de erros; o todo é guardado num ficheiro, mantendo os 20 mais recentes).

## O que isto não protege {#limits}

- **É uma lista, não um muro.** Um comando que compreende mal, ou um programa que não conhece, é perguntado; uma pessoa
  determinada que diga sim a tudo não é travada, e um comando nocivo que a pessoa aprove também não.
- **A própria conta da pessoa.** Tudo o que corre fá-lo como essa pessoa. Pode apagar os ficheiros dessa pessoa depois
  de ela dizer que sim.
- **As leituras só são seguidas em parte.** Um padrão com mais de 5000 correspondências, ou um caminho através de
  `/proc/<pid>/cwd`, faz um comando perguntar em vez de ser verificado.
- **"Sempre" é uma comodidade** que alarga o que corre sem pergunta; `/permissions` é como a rever.
- **As ferramentas de escrita estão desligadas por predefinição**, e as suas perguntas seguem as mesmas regras da
  shell.

A shell é uma das portas. O que uma *aplicação* (Notas, Correio) pode fazer, e a quem se pergunta, é trabalho do
anfitrião Falken ([[falken-apps]]); os comandos `osyr` têm as suas próprias perguntas dentro do `osyr-chat`. O caminho
inteiro de um pedido está em [[when-you-ask]].
