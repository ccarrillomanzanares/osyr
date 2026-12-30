---
id: osyr-cli
title: O comando osyr e as suas respostas em JSON
short: O comando osyr
summary: Um só comando para a pessoa e para o assistente: como o cli.py despacha para cada espaço, a forma do resultado que cada comando devolve, a ajuda para o modelo e o rasto que cada execução deixa.
commit: be28ecde
---

## Porque existe esta peça {#why}

O OSYR é feito para um modelo local pequeno. Um modelo de alguns milhares de milhões de parâmetros é bom a seguir uma
receita fixa e mau a ler o resultado livre das ferramentas do Linux: `nmcli`, `iw`, `lsblk` e `systemctl` escrevem
todos de maneira diferente, e um erro a lê-los é uma ação errada. A resposta do projeto (veja [[start-here]]) é adaptar
o sistema ao modelo: dar ao sistema inteiro **um só comando, `osyr`**, cujas respostas têm sempre a mesma forma.

O mesmo comando é usado pela pessoa num terminal. Assim, uma pessoa a escrever `osyr net status` e o assistente a
executá-lo recebem o mesmo programa, as mesmas verificações e, com `--json`, os mesmos campos. Este capítulo explica
como esse comando é montado: como encontra o código certo para um comando, como é cada resposta, como funciona a ajuda
para o modelo e os poucos pequenos auxiliares que todos os comandos partilham. O que cada comando faz por dentro
pertence ao capítulo da sua área; a lista completa está em [[commands]].

## Do teclado a um comando {#dispatch}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr}} tem onze linhas. Dá ao processo o nome `osyr`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}}), põe `/usr/lib/osyr` no caminho de importação e
chama `main()` de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#main}}. Tudo o resto é um pacote Python,
`osyr`, em `/usr/lib/osyr/osyr/` (o `__init__.py` da pasta é uma descrição de um parágrafo do contrato).

### Espaços e `register` {#register}

Um **espaço** é a primeira palavra a seguir a `osyr`: `net`, `ui`, `files`, `update`... Cada espaço é um módulo (ou um
pequeno pacote) e cada módulo tem uma função `register(sub)`. Acrescenta o seu próprio sub-analisador ao analisador
principal com `sub.add_parser(name, help=...)`, acrescenta os seus subcomandos e opções, e liga a função que executa
cada um com `set_defaults(func=...)`. `ui` é um bom exemplo:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py#register}} regista ele próprio `brightness`, `keyboard`,
`clock` e `screenshot`, e pede a `idle`, `theme` e `display` que acrescentem os seus ([[desktop]]). Acrescenta também `ui restore`, um comando só da pessoa: fica de fora quando o analisador é construído dentro do chat (`PERSON_COMMANDS` no `ui.py`, ou `OSYR_CHAT_SESSION`).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}} é o único sítio onde a lista de espaços
existe. Importa cada módulo e chama o seu `register`, numa lista fixa (quase alfabética); `people`
([[people-and-homes]]) é carregado à parte, e só quando o seu ficheiro existe (um erro dentro dele não é escondido). O
analisador é o **argparse** da biblioteca padrão do Python, embrulhado numa pequena classe, `Parser`, cujo `error()`
lança `UsageError` em vez de escrever e sair. É assim que o chat do assistente pode perguntar "este comando é
válido?" sem o analisador escrever no ecrã.

:::note
`--json` é aceite em qualquer posição (`osyr net status --json`). O `main` tira-o da lista de argumentos antes de
analisar, por isso nenhum comando tem de o declarar.
:::

### Executar um comando {#main}

`main(argv)` faz isto, por ordem:

1. Constrói o analisador e remove `--json`.
2. Verifica se a primeira palavra é uma **aplicação Falken** (`falken_app`): uma palavra que não é um dos espaços do
   próprio osyr mas é o nome de uma aplicação instalada, como em `osyr notes list`. Esses comandos não estão no
   analisador; cada aplicação declara os seus, e o `falkencli.run` trata deles ([[falken-apps]]). Um espaço do próprio
   osyr ganha sempre a uma aplicação com o mesmo nome.
3. Caso contrário, analisa os argumentos. Um erro torna-se o resultado `USAGE` com a sugestão "Run: osyr --help"
   (Execute: osyr --help).
4. Executa a função do comando, `args.func(args)`, que devolve um `Result` (abaixo).
5. Se alguma coisa lançar uma exceção, a resposta continua a ser um resultado, `INTERNAL_ERROR`, com a sugestão "A fault
   in OSYR itself, not something to try again" (Uma falha do próprio OSYR, não algo para tentar de novo) e a linha que
   diz como a comunicar. Ctrl+C termina com o código de saída 130. Um tipo de falha não é uma falha do OSYR: um `OSError` sobre um ficheiro ou pasta com um dos números de erro em `FILE_ERRNOS` (disco só de leitura, sem permissão, disco cheio, pasta inexistente...) torna-se o resultado `FILE_ERROR`, com o lugar e o motivo em palavras simples vindos de `why_not` (`_WHY` em `result.py`), porque é um problema da pessoa. Um comando que sabe melhor já respondeu com as suas próprias palavras (como o `osyr passwords export` faz com `CANNOT_WRITE`), por isso esta é a rede por baixo dele; o lugar continua a ser registado como erro fatal, para que se encontre um comando que o devia ter apanhado.
   Que `OSError` conta decide-o `persons_file_error` em `cli.py`: os erros de disco (`DISK_ERRNOS`: só de leitura, cheio, sem permissão, entrada/saída) contam sempre que nomeiem um ficheiro,
   mas «não existe o ficheiro» e parecidos só com um caminho completo fora dos sítios próprios do OSYR (`SYSTEM_PLACES` e as pastas `osyr` da pessoa); um erro ao arrancar um programa, ou um ficheiro próprio do OSYR que falta,
   continua a ser `INTERNAL_ERROR` ([[glossary#file-error]]).
   (Novo na v0.72.0.)
6. **Deixa um rasto** (`trace.record`) das palavras do comando, do seu código de resultado e de quanto tempo demorou.
   Nunca dos seus argumentos nem da sua resposta. Os rastos são o que o relatório de problemas recolhe
   ([[diagnostics]]). Duas exceções registam só as falhas: `clipboard record`, que corre em cada cópia, e um resultado
   marcado `quiet` (desde a v0.73.0: uma resposta ok que não fez nada, como a execução, por um temporizador, dos
   lembretes que nada tinham a dizer, `remind.py`).
7. Escreve o resultado e termina com 0 (`ok`) ou 1.

## A forma de cada resposta: Result {#result}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/result.py#Result}} é a única coisa que um comando devolve. Os seus
campos:

| Campo | Significado |
| --- | --- |
| `ok` | verdadeiro ou falso |
| `code` | um código estável em inglês, `OK` ou um erro como `NET_NO_LINK`; é nisto que os scripts e o modelo se baseiam |
| `data` | só o que é preciso, como um pequeno dicionário |
| `hint` | o passo seguinte sugerido, uma linha |
| `confirm` | um token, definido quando o comando recusa fazer algo destrutivo até ser confirmado |
| `text` | a mesma resposta para uma pessoa (não faz parte do JSON) |
| `say` | para a resposta de uma aplicação, uma frase a ser dita em voz alta (só é acrescentada ao JSON quando definida) |
| `quiet` | uma resposta ok que não deixa linha no rasto (não faz parte do JSON) |
| `trace` | contagens extra e palavras fixas para a linha do rasto (nunca o conteúdo) |

`emit(as_json)` escreve-o. Com `--json` a linha é `{"ok", "code", "data", "hint", "confirm"}` (mais `say`). Sem ele,
uma pessoa recebe o `text`, ou `ERROR <código>` quando não há nenhum, depois a sugestão; uma falha vai para o erro
padrão. `fail(code, hint, data, text)` é a forma curta de construir um resultado falhado. `REPORT` é uma frase partilhada
("the user types /report in the chat, or runs osyr-diag", ou seja, a pessoa escreve /report no chat, ou executa
osyr-diag) que as sugestões acrescentam depois de uma falha, para que o modelo saiba que não deve executar ele próprio
o diagnóstico.

:::why
Duas regras mantêm o modelo longe de sarilhos. O **código** é estável e documentado, por isso uma receita pode dizer
"se `NET_NO_LINK`, faz X" em vez de analisar palavras. A **sugestão** põe o passo seguinte na resposta, para que o
modelo não tenha de o recordar. Uma sugestão é também uma instrução que o modelo vai seguir, por isso as sugestões são
escritas com cuidado.
:::

### Confirmar algo destrutivo {#confirm}

Um comando que apaga, substitui ou envia algo não o faz à primeira. Devolve `ok: false`, o código `CONFIRM_REQUIRED` e um
token de uso único em `confirm`, com a pergunta na sugestão (por exemplo em `files.py`, `archive.py`, `box.py`,
`ai.py`). O comando só corre quando é chamado outra vez com `--confirm <token>`. No chat, o próprio chat acrescenta
`--confirm` depois de a pessoa dizer que sim; um comando escrito pelo modelo que já leve `--confirm` ou `--elevated` é
recusado com `USAGE` (em `osyr-chat`; veja [[guards]]).

## Ajuda para o modelo: help_for e validate {#help}

As instruções fixas do assistente nomeiam os comandos mas não podem conter todas as opções de todos os comandos. Por
isso o chat pede ajuda ao `cli.py` só quando é preciso:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#validate}} diz se um comando existe e se é analisável, e
  devolve o erro caso contrário. O chat chama-o antes de pedir à pessoa que aprove um comando, para que ninguém seja
  questionado sobre um comando que não existe, e o modelo recebe o erro para se corrigir. Para uma aplicação Falken
  aceita o comando: a aplicação verifica os seus próprios argumentos.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_request}} diz se as palavras são um pedido de ajuda
  (`screen record --help`). Só conta quando todas as palavras antes de `--help` são o nome de um comando: em
  `box run du -h x` o `-h` pertence ao `du`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_for}} escreve essa ajuda: uma linha de utilização, os
  subcomandos e as opções, cada um com o texto de ajuda do analisador, cortado aos 1500 caracteres. Esconde o que o
  modelo não deve ver: as opções cujo nome coincide com `HIDDEN_OPTION` (`password`, `key`, `secret`, `token`,
  `insecure`, `yes`, `confirm`, `elevated`) e os passos que o sistema executa sozinho (um texto de ajuda que começa por
  `(at boot)`, `(emergency` ou `(desktop start)`, ou suprimido). O comando próprio do responsável pela manutenção (`release`, em `UNLISTED` de `cli.py`) não aparece em nenhuma linha de utilização, lista de escolhas ou ajuda, para ninguém: só se chega a ele escrevendo-o. O completamento da shell continua a oferecê-lo.

O chat usa estas três no `osyr-chat` (as chamadas `osyr_cli`, veja [[assistant]]); o nome da ferramenta no rasto é
construído por `command_words`, que guarda só nomes de subcomandos, nunca um argumento.

## Ajuda para as pessoas e para o modelo: help.md {#doc}

Um ficheiro contém a documentação do utilizador, {{file:board/osyr/rootfs-overlay/usr/share/osyr/help.md}}. É Markdown:
cada secção `##` é um tema. Três programas lêem-no:

- {{file:board/osyr/rootfs-overlay/usr/bin/osyr-help}} (Super+F1 no [[glossary#sway|sway]]) mostra-o num terminal, a
  cores, através do `less`; com `--plain` escreve-o simples.
- A página de ajuda do site é feita a partir dele por `scripts/render-web.py`.
- `osyr doc` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/doc.py}}) pesquisa-o, para o assistente e para a
  pessoa.

`osyr doc` sem palavras lista os temas. Com palavras, o `doc` pontua cada secção (`score`): as palavras que estão no
título contam três vezes, as palavras no corpo uma, e uma linha escondida `<!-- search: ... -->` no fim de uma secção
acrescenta mais palavras (outras formas de o dizer, em espanhol e noutras línguas) que nunca são mostradas; a pergunta inteira
encontrada como frase nessas palavras acrescenta mais duas. Devolve as duas melhores secções, cortadas a `MAX_CHARS` =
3000 caracteres no total. Quando nada coincide, o código é `DOC_NOT_FOUND` e a sugestão diz para o dizer e não inventar
passos.

### Versões: `osyr doc changes` e `osyr version` {#version}

`osyr doc changes [vX.Y.Z]` lê {{file:board/osyr/rootfs-overlay/usr/share/osyr/changes.md}}: uma secção `##` por
versão. O ficheiro é uma cópia em texto simples do registo de alterações do site, escrita por
{{file:scripts/changes-md.py}}, que guarda as `KEEP` = 6 versões mais recentes (`tests/doc_cases.py` falha enquanto os
dois diferirem). A primeira secção é a versão do **código** instalado, porque o ficheiro chega com uma atualização de
código.

`osyr version` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/version.py}}) escreve a versão, o commit e a data da
construção, a ranhura do sistema (A ou B, [[boot-and-slots]]), o commit da última atualização de código e o modelo de
IA. A versão que mostra é `newest()` de `changes.md`, recorrendo ao `build-info` da imagem. `osyr version --sync`
(escondido da ajuda) é executado como root em cada arranque por `osyr-version-sync.service`: escreve essa versão em
`/etc/osyr/build-info` e `/etc/os-release`, para que os dois fiquem certos depois de uma atualização de código ou de
uma reversão ([[updates]]).

## Pequenos auxiliares que todos os comandos partilham {#helpers}

| Ficheiro | O que dá |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/yesno.py}} | `yes()`, `no()` e `always()`: uma resposta escrita a uma pergunta nas sete línguas (`y`, `sí`, `oui`, `ja`, `sì`, `sim`...). Uma resposta vazia é a predefinição da pergunta. Escrito depois de "oui" e "ja" terem sido tomados como um não. `typed()` faz a pergunta de um comando em vez do `input()`: só contam as teclas premidas depois da pergunta, e um texto colado espera pelo Enter. Quando as teclas continuam a chegar, a resposta é `stuck` (vazia, ou "n" onde a predefinição é sim) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/term.py#read_password}} | lê uma palavra-passe mostrando um `*` por caracter; Backspace e Ctrl+U funcionam. O que foi escrito ou colado antes do pedido é deitado fora, e, se as teclas não param, espera-se que parem (v0.76.0), para que uma única colagem não possa responder a uma palavra-passe e à sua repetição |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}} | dá ao processo o seu próprio nome em `ps`, `pgrep` e `top`, para que `pkill python3` nunca termine o assistente nem os serviços do OSYR |

`procname.own` escreve o nome curto do kernel (`/proc/self/comm`, 15 bytes) e depois a linha de comandos na própria
memória do processo (`/proc/self/mem`), sem qualquer pacote extra. Se não consegue, deixa o nome como estava: nunca
pode impedir um programa de arrancar.

## Completar com Tab {#completion}

Num terminal, o Tab completa os comandos `osyr`. As palavras vêm do próprio analisador do comando:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/completion.py}} percorre `build_parser()` e dá, para cada nível, os
seus subcomandos e opções, e nomes de ficheiros só onde um argumento leva um ficheiro (pelo seu nome: `file`, `path`,
`folder`...). As opções que levam um segredo ou saltam uma pergunta, e os passos que correm no arranque, ficam de fora,
como na ajuda do assistente (`cli.HIDDEN_OPTION`). As palavras são **estáticas**: nada é lido do cofre, dos ficheiros nem
do sistema quando se prime Tab, por isso é instantâneo e não pode revelar um segredo.

{{file:scripts/gen-osyr-completion.py}} escreve o resultado como um script bash autónomo,
{{file:board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash}} (a imagem tem o completar embutido do bash mas
não o pacote bash-completion), e `--check` falha quando o ficheiro entregue não é o que o analisador dá agora. O
`.bashrc` da pessoa carrega-o ([[install-and-first-start]]). `tests/completion_cases.py` executa completações reais no
bash.

## O que isto dá e o que não dá {#limits}

- O contrato é o mesmo para todos os comandos, mas cada comando preenche `data` como precisa; a página [[commands]] do
  guia lista os comandos, não os campos.
- A ajuda para o modelo (`help_for`) é uma conveniência, não uma medida de segurança: o que o modelo pode executar é
  decidido pelas guardas ([[guards]]).
- O `osyr doc` encontra secções por palavras partilhadas, não por significado, por isso um tema precisa das palavras que
  as pessoas usam (é para isso que servem as linhas `search:` escondidas).
