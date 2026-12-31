---
id: diagnostics
title: Diagnóstico: rastos, autotestes e relatórios de problemas
short: Diagnóstico
summary: Como o OSYR ajuda quando algo está mal: o rasto que cada ferramenta deixa, o osyr sys e o seu teste de hardware, o diagnóstico do computador lento, o osyr-hwtest, e o relatório de problemas e o seu recetor.
commit: be28ecde
---

## Porque existe esta peça {#why}

O OSYR corre em computadores comuns que ninguém testou antes: um chip wifi com um mau controlador, uma ventoinha entupida, uma
bateria gasta. Quando algo corre mal, o dono nem sempre sabe dizer o quê, e quem o resolve
não consegue ver a máquina. Por isso o OSYR tem quatro auxiliares, do mais pequeno ao maior:

1. **Um rasto.** Cada ferramenta escreve uma linha sobre cada execução, para que um relatório posterior possa dizer o que falhou e quando.
2. **Autotestes.** O `osyr sys selftest` e o `osyr-hwtest` verificam o hardware e dizem o que funciona.
3. **Um diagnóstico.** O `osyr sys diagnose` responde a "porque está o meu computador lento?" e propõe correções.
4. **Um relatório de problemas.** O `osyr-diag` empacota os registos e os resultados dos testes e, se a pessoa concordar, envia-os para um
   recetor que o projeto mantém.

Uma regra atravessa os quatro: o que sai do computador é **escolhido pelo nome e verificado**, e nunca contém o que
a pessoa escreveu, disse ou guardou. Cada secção abaixo diz o que isso significa para a sua parte.

## O rasto: uma linha por execução {#trace}

O ficheiro {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py}} escreve `~/.local/state/osyr/tools.log`, uma linha JSON por execução de uma
ferramenta. Uma linha tem a hora, a `tool` (as palavras do próprio comando, como `box install`; nunca o que vem a seguir), um
`event` (`ok`, `fail`, `crash`, `interrupted`...), um `code` de resultado (como `NET_NO_LINK`), os `seconds` que demorou e
um `detail` curto.

Quem o escreve: o `main()` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py}} regista cada comando `osyr` depois de terminar
([[osyr-cli]]), com os quadros da falha quando houve um erro fatal. Uma ferramenta Python pode envolver o seu trabalho na classe
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py#timed}}. Um script de shell chama o pequeno programa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-trace}} (`osyr-trace TOOL EVENT [CODE] [SECONDS] [DETAIL]`, que termina sempre com 0).

Três regras mantêm o registo inofensivo:

- **O registo verifica o que lhe dão**, seja quem for que chama. Um nome de ferramenta que não seja palavras simples em minúsculas, um evento ou um
  código com a forma errada: tudo se torna `?` (`record`, com os padrões `TOOL`, `EVENT`, `CODE`).
- **O detalhe é limpo** por `scrub`: os endereços web, os endereços de correio e as pastas são substituídos (um caminho só guarda
  o nome do ficheiro), torna-se uma só linha e é cortado a `DETAIL_MAX` (200) carateres. O `clean_fields` faz o mesmo para
  os campos de texto livre do registo próprio da conversa.
- **Um erro fatal nomeia lugares, não mensagens.** O `crash` escreve `cli.py:71 main > box.py:412 make ; OSError`: nomes de ficheiros,
  números de linha, nomes de funções e a classe do erro, nunca o texto do erro (poderia conter um título ou um nome). Um erro de ficheiro que o `cli.py` transforma no resultado `FILE_ERROR` ([[osyr-cli]]) continua a ser registado como erro fatal, para que se encontre um comando que o devia ter tratado (v0.72.0). Só um erro sobre um ficheiro da própria pessoa conta como `FILE_ERROR` (`persons_file_error` em `cli.py`): um programa em falta, um ficheiro em falta do próprio OSYR (em `/usr`, `/etc`, `/run` ou `~/.config/osyr`) ou um erro sem ficheiro nomeado continua `INTERNAL_ERROR`, uma falha do próprio OSYR.

Nada disto pode custar a uma ferramenta o seu trabalho: um registo que não se consegue escrever é ignorado (`record` apanha tudo). O
registo é movido para `tools.log.old` passado `LOG_MAX` (256 KiB). Quando o root executa um comando (a atualização a partir da conversa, um
temporizador) nada é escrito: a pasta pessoal do root não é a da pessoa, e o root não deve escrever numa pasta que a pessoa possui.

:::why
A regra do dono é que cada ferramenta deixa um rasto, e que os erros são mostrados e nunca engolidos. Sem o
rasto, um relatório diria "não funcionou" e mais nada. Com ele, quem lê o relatório vê que
comando falhou, com que código, passados quantos segundos, e em que função se houve um erro fatal, e continua sem poder ver
uma única coisa que a pessoa escreveu.
:::

## Os comandos de sistema: `osyr sys` {#sys}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sys.py}} é dono do comando `osyr sys` e constrói os seus subcomandos em `register`; os
mais pesados vivem nos ficheiros abaixo dele. (Mais um subcomando, `sys sudo`, pertence a [[guards]].)

| Comando | Ficheiro | O que faz |
| --- | --- | --- |
| `osyr sys status` | `sys.py` | o que precisa da atenção da pessoa: a palavra-passe de fábrica, e o navegador quando está antigo ou não é seguro |
| `osyr sys selftest` | `sys.py` | testa o hardware, uma linha cada |
| `osyr sys thermal` | `thermal.py` | temperatura do processador, velocidade e limitação |
| `osyr sys power` | `power.py` | o perfil automático de bateria / ligado à corrente |
| `osyr sys power limit` | `powerlimit.py` | o limite de potência sustentada do processador quando ligado à corrente |
| `osyr sys diagnose`, `osyr sys fix` | `slow.py` | porque está lento, e as correções |
| `osyr sys time` | `clock.py` | data, fuso horário e sincronização do relógio |
| `osyr sys keyboard` | `keyswap.py` | os teclados; troca as teclas Alt e Windows de um deles |

### O autoteste {#selftest}

O `selftest` em `sys.py` executa a lista `TESTS`: `cpu`, `gpu`, `displays`, `backlight`, `battery`, `thermal`, `wifi`,
`bluetooth`, `sound`, `model` e `voice`. Cada teste é uma pequena função que devolve um estado (`ok`, `warn` ou
`fail`) e uma linha de detalhe. Um teste que lança um erro torna-se um `fail` com a classe e a mensagem do erro, de modo que um teste avariado
nunca pára os outros. O comando tem êxito quando nenhum teste falhou; com falhas responde
`SELFTEST_FAILED` e a sua sugestão diz ao leitor para enviar um relatório (`REPORT`).

O teste `model` (`t_model`) pede ao modelo local o seu estado de saúde, o que carrega o modelo se estiver parado. Quando
está escolhido um fornecedor de IA de fora, não o faz: o modelo local não é então necessário, por isso o teste só
olha (`local_up` em `ai.py`) e responde `warn` com "not checked", quer o modelo esteja carregado, quer não. Uma vez, o
autoteste de um relatório arrancou o modelo de 5 GB num computador que usava um fornecedor remoto.

O teste de som, `t_sound`, é o mais interessante. Toca um tom de 1000 Hz no altifalante enquanto grava
com o microfone, e depois procura esse tom na gravação com o método de Goertzel (`goertzel`: a parte da
energia do sinal numa só frequência). Se essa parte está acima de 0,05, o altifalante e o microfone funcionam. Se o
microfone gravou só silêncio, di-lo, e nomeia as causas prováveis. O volume só é aumentado durante o teste
e reposto como estava. Ouve-se um pequeno sinal sonoro de propósito. Grava de propósito da entrada predefinida: verifica que a saída predefinida chega à entrada predefinida, por isso, ao contrário da escuta do OSYR, não passa pela regra única do microfone em `micpick.py` ([[voice#micpick]]).

### Temperatura e limitação {#thermal}

O modelo local mantém o processador ocupado durante minutos, e um computador fino aquece e baixa a sua própria velocidade
(*throttling*, limitação), de modo que as respostas ficam lentas sem razão visível. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/thermal.py}} lê os
números de `/sys`: a temperatura (`cpu_temp`, do sensor do próprio processador, senão da zona do pacote, senão da zona mais
quente), quantas vezes os contadores da Intel dizem que o processador foi limitado desde o arranque (`throttle_count`), e a velocidade
média como parte do máximo (`freq_percent`). A partir de `HOT = 90` graus avisa. O `osyr sys thermal`, a barra, o
autoteste (`selftest_check`) e o diagnóstico do computador lento leem todos estas mesmas funções.

### O perfil de energia {#power}

Com bateria um portátil deve poupar energia; ligado à corrente deve funcionar à velocidade máxima. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/power.py}}
faz isto sozinho: o `apply` escolhe o perfil (`on_ac`) e depois altera três coisas, só se o perfil
mudou mesmo:

- a preferência de energia do processador (`set_epp`: `balance_power` com bateria, `balance_performance` ligado), quando o
  controlador tem uma;
- o brilho do ecrã (`set_brightness`): baixado para `BATTERY_BRIGHTNESS` se estava mais alto, e reposto quando o
  carregador volta, a menos que a pessoa o tenha mudado entretanto;
- as threads do modelo (`set_llama`): menos com bateria. O servidor do modelo não pode mudar as threads enquanto corre, por isso
  `restart_llama_when_idle` só o reinicia quando não está a responder, e caso contrário tenta de novo um minuto depois.

Duas coisas o iniciam: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power.service}} no arranque, antes do modelo, e uma regra udev,
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}}, de cada vez que a fonte de energia muda. As definições estão em
{{file:board/osyr/rootfs-overlay/etc/osyr/power.conf}} (`ENABLED`, `BATTERY_BRIGHTNESS`, `BATTERY_LLAMA_THREADS`). A unidade está
confinada: só pode escrever em `/run` e no sysfs, e só pode falar com esta máquina. Veja [[model-server]] para o modelo.

**Ligado à corrente ou não.** `on_ac` deixa de fora primeiro as fontes de âmbito `Device` (a bateria de um rato ou de
um teclado não é a do computador). Se não sobrar nenhuma bateria, responde "ligado à corrente" (um computador de
secretária ou uma máquina virtual). Uma bateria com o estado `Discharging` significa "a bateria", seja o que for que
esteja ligado. Caso contrário, conta uma fonte do tipo `Mains` ligada, e uma do tipo `USB` só quando diz que negoceia
a potência (`[PD` no seu `usb_type`) ou a bateria está a carregar (`_charger_is_real`): um telemóvel ou um hub numa
porta USB comum também aparece como ligado, e não é um carregador.

O `osyr sys power` sem palavras é `show`: diz se o computador está ligado à corrente, o nível da bateria, e,
para uma máquina sem bateria, di-lo claramente e dá uma sugestão ao modelo, porque um modelo pequeno respondeu uma vez
"o nível não é mostrado" para um portátil cuja bateria estava fora.

### O limite de potência do processador {#power-limit}

Muitos portáteis são vendidos com um limite de potência *sustentada* (a Intel chama-lhe PL1: quantos watts o
processador pode gastar durante muito tempo) mais baixo do que o próprio processador permite, por isso uma resposta
longa do modelo local fica mais lenta do que podia. O firmware volta a pôr esse limite em cada arranque, por isso um
valor mudado à mão perde-se. `osyr sys power limit`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/powerlimit.py}}) guarda a escolha do administrador e volta a
aplicá-la sozinho.

- **O que é escrito.** Só a restrição de longo prazo (`constraint_0`, chamada `long_term`) dos domínios de pacote do
  processador em `/sys/class/powercap` (`domains`), nas duas interfaces da Intel quando existem (`intel-rapl:N`, a de
  msr, e `intel-rapl-mmio:N`). O limite de curto prazo nunca é tocado, nem mais nada. Um computador sem powercap (uma
  máquina virtual, um processador AMD) responde `POWER_LIMIT_UNSUPPORTED` e nada muda.
- **Os limites permitidos** (`bounds`). O mínimo é `FLOOR_W` (5 W; menos é tomado por um erro de escrita). O máximo é
  o dobro do mais alto entre o valor do próprio firmware e o máximo que o processador indica, com um teto de
  `HARD_MAX_W` (65 W). O dobro, porque o máximo indicado é muitas vezes só a potência nominal, abaixo do que o
  processador consegue sustentar; mas um erro de escrita como 250 não pode passar. Um valor fora responde
  `POWER_LIMIT_OUT_OF_RANGE`.
- **Só ligado à corrente.** Com um limite escolhido e o carregador ligado (`on_ac`), escrevem-se os watts escolhidos. A
  bateria, ou depois de `osyr sys power limit default`, voltam a escrever-se os valores que lá estavam mesmo antes da
  subida feita pelo OSYR. Sem limite escolhido, ou quando o OSYR não subiu nada neste arranque, não se escreve nada: um
  firmware que baixa o limite sozinho a bateria é deixado em paz.
- **A marca** é `/run/osyr/power-limit-state.json`: por domínio, o valor lido antes da primeira subida deste arranque
  (`before`) e o valor que o OSYR escreveu (`wrote`). Um valor só volta a ser escrito onde o domínio ainda tem
  exatamente o que o OSYR escreveu; se o firmware o mudou entretanto, o OSYR não escreve nada aí e retira a marca. Um
  problema (um registo que o núcleo recusa, um valor editado à mão fora dos limites) é dito uma vez por arranque; as
  suas repetições terminam em silêncio com sucesso.

**Quem o muda.** Qualquer pessoa pode ver: `osyr sys power limit` sem palavras (`show`) dá o limite atual e o do
firmware, o escolhido, se está ligado à corrente ou não, o intervalo permitido, a temperatura do pacote e o contador de
estrangulamentos de `thermal.py`. Mudá-lo (`limit`, com watts inteiros como `25` ou `25W`, ou `default`) cabe a um
administrador: o comando chama `osyr-settings-root power-limit` através de `sudo` (a regra só o permite ao grupo
`wheel`; [[security-hardening#settings-root]]), e esse auxiliar, como root, executa `osyr sys power limit-apply --set`,
que verifica os limites, escreve `/etc/osyr/power-limit.conf` (uma linha, `LIMIT_WATTS=`; `write_conf`) e aplica-o
(`apply`). Outra pessoa recebe `ADMIN_ONLY`. A sugestão da resposta diz ao assistente para perguntar primeiro à
pessoa, como para qualquer mudança.

**Quando é aplicado.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power-limit.service}} executa
`osyr sys power limit-apply` sem valor, como root: no arranque (está ativada no preset e também é pedida por
`osyr-power.service`, para um sistema atualizado só por código), e depois de voltar da suspensão, porque o firmware
pode então voltar a pôr o seu próprio limite. Só pode escrever em `/run` e no sysfs, e não tem rede. A regra do udev
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}} arranca-a em mais dois casos: quando aparece um
domínio de powercap (os seus módulos do núcleo às vezes carregam depois do arranque), e quando muda a fonte de energia.
Para o segundo, o pequeno script {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-power-limit-event}} compara o
tipo, o estado de ligação e o estado da fonte com os últimos que viu (guardados em `/run/osyr/power-limit-seen/`), e só
arranca a unidade quando algum mudou, por isso os eventos periódicos da bateria não arrancam nada.

:::why
A proteção contra o calor do próprio processador continua no comando: continua a abrandar quando está quente demais,
diga o limite o que disser. O OSYR não escreve diretamente nenhum registo do processador nem muda nenhuma tensão;
escreve um valor através dos ficheiros powercap do núcleo, só ligado à corrente, e repõe exatamente o que encontrou.
:::

### O teclado: as teclas Alt e Windows {#keyboard}

Alguns teclados enviam as teclas Alt e Windows (Super) ao contrário, e os atalhos do OSYR usam Super.
`osyr sys keyboard` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/keyswap.py}}) lista os teclados que o sway vê
(`sway_inputs`; um teclado virtual fica de fora) por um nome curto sem as palavras que parecem números de série
(`short_name`), e diz para cada um se as teclas estão trocadas. `osyr sys keyboard swap-alt-win on|off [keyboard]`
muda um deles; o nome pode ser omitido quando só há um teclado ligado.

A definição é por teclado e por pessoa: uma linha `input "<identifier>" xkb_options altwin:swap_alt_win` no ficheiro
próprio da pessoa `~/.config/sway/config.d/11-osyr-keyboard-swap.conf`. O sway lê essa pasta ao iniciar a sessão e
volta a aplicar a linha sempre que esse teclado é ligado, por isso não é preciso correr mais nada; o comando também
envia logo a mesma linha ao sway (`swaymsg`). O teclado mantém a sua disposição e a sua repetição. Não é preciso root:
o ficheiro é da pessoa. O único texto que entra no ficheiro é o identificador que o sway deu, e só se corresponder a
`ID_OK` (letras, algarismos e poucos sinais): o nome de um dispositivo é escolhido por quem o fabricou, e umas aspas ou
um `;` no nome escreveriam de outro modo um comando do sway (`KEYBOARD_ID_REFUSED`).

### Hora e fuso horário {#clock}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py}} mostra a data, a zona e se o relógio é acertado pela Internet
(`show`), lista zonas por país ou cidade (`list_zones`) e define uma zona (`set_zone`). Definir precisa de root, por isso
passa pelo auxiliar `osyr-settings-root` com uma regra que só permite essa forma sem palavra-passe. A verdade da zona
é a ligação `/etc/localtime` (`link_zone`). Depois de uma mudança volta a acertar o temporizador dos lembretes (`arm` em `remind.py`, [[everyday-tools#timed]]), porque esse temporizador foi acertado com o relógio da zona anterior.

### Definições específicas de portáteis {#hardware-files}

Alguns pequenos ficheiros da imagem existem por causa de portáteis reais:

- {{file:board/osyr/rootfs-overlay/etc/modprobe.d/rtl8723be.conf}} desliga a poupança de energia do chip wifi Realtek RTL8723BE (comum nos
  portáteis HP de 2014-2017): acordar o seu rádio prendia um processador durante minutos e bloqueava a máquina, e a
  poupança de energia da própria ligação fazia-a largar o ponto de acesso. O seu comentário diz onde isto foi medido.
- {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-resumed}} corre depois de cada retoma e escreve o tempo de funcionamento em
  `/run/osyr/resumed`. O assistente lê-o (`since_resume` em `warmup.py`): logo depois de acordar espera um pouco por
  um modelo remoto que a rede ainda não alcança, em vez de recorrer logo a outro, e não acredita numa velocidade
  medida logo depois de acordar.
- {{dir:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/}} contém um drop-in que faz o `sleep.target` puxar a unidade que
  bloqueia o ecrã antes de dormir. O bloqueio em si é explicado em [[login-and-session]].

## "Porque está o meu computador lento?" {#slow}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} é o ficheiro mais longo desta peça, e existe porque a queixa mais comum
num computador velho é "está lento". O `osyr sys diagnose` olha, em poucos segundos e sem alterar
nada, para o que costuma causá-lo, e ordena as causas.

**Olhar.** O `gather` recolhe os factos, cada parte por si, de modo que uma que falhe fica anotada (uma linha `step_fail` no
rasto, e uma lista `skipped` na resposta) e o resto continua: os processos e a carga do processador (`processes`,
`sample`), a memória e o swap (`memory`), o espaço livre em disco e as esperas (`disks`), a temperatura e as ventoinhas (`thermal`, `fans`),
o perfil de energia, os serviços falhados ou em reinício (`services`), os erros da última hora no journal (`journal`),
as threads e a memória do próprio modelo (`model`), e os trabalhos em segundo plano (`background`). As ferramentas padrão (`ps`,
`systemctl`, `journalctl`, `df`) e `/proc` e `/sys` são as fontes, de modo que os testes podem substituir um computador inteiro
por um falso.

**Julgar.** O `analyse` transforma os factos em **causas**, cada uma com uma pontuação, provas em palavras simples, e correções
propostas. Exemplos de ids de causas: `runaway-program`, `memory-full`, `disk-full`, `too-hot`, `model-threads`,
`power-saver-on`, `on-battery`, `service-loop`, `browser-tabs`, `background-jobs`, `log-errors`. As cinco melhores
saem, a mais provável primeiro. O que só uma pessoa pode fazer (limpar as grelhas de ventilação, acrescentar memória, trocar uma bateria) é um **conselho**, nunca
uma ação.

**Corrigir.** O `osyr sys fix` faz uma correção de cada vez:

| `osyr sys fix ...` | O que faz |
| --- | --- |
| `close PID [--force]` | fecha um programa da pessoa (`f_close`) |
| `stop-service NAME --user` | pára um serviço da própria pessoa |
| `clear-cache` | esvazia a pasta de cache da pessoa |
| `power-saver on\|off` | o perfil de poupança de energia |
| `model-threads N\|default` | menos threads para o modelo local |
| `pause-background` | põe em pausa a verificação diária de atualizações (até 24 horas) e a sincronização |
| `undo` | desfaz a última correção que se pode desfazer |

Cada correção pergunta primeiro à pessoa: responde `CONFIRM_REQUIRED` com a pergunta na língua da pessoa (`ask`),
e a conversa mostra-a. O token que a confirma é feito por `token` e passado com `--confirm`, uma opção escondida da
ajuda que, como diz o seu comentário, leva o sim da conversa, nunca o do modelo. O que foi feito é guardado em `~/.local/state/osyr/fixes.json` para que o `undo`
o possa reverter (`save_fix`, `f_undo`).

:::why
O assistente não deve poder prejudicar o computador enquanto tenta ajudar. Por isso algumas coisas **nunca** são fechadas nem
paradas, seja o que for que lhe peçam: as threads do kernel, os processos do sistema e de outras pessoas, o ambiente de trabalho, o
terminal, as shells, o som, a rede, a conversa e todos os programas do OSYR (o OSYR Browser não é um deles: a pessoa pode fechá-lo como qualquer navegador), e o servidor do modelo (as suas threads são
baixadas em vez disso). As listas são `NEVER_CLOSE`, `NEVER_CLOSE_PREFIX` e `NEVER_STOP` em `slow.py`. O texto lido
dos registos e da lista de processos é marcado como dados, não como instruções (`NOTE`), porque um programa hostil poderia dar a
si próprio um nome com uma frase dirigida ao modelo.
:::

## O teste de hardware: `osyr-hwtest` {#hwtest}

O autoteste não consegue verificar tudo: se se ouviu um sinal sonoro, se uma pen USB monta, se o ecrã de
bloqueio funciona. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-hwtest}} é um teste guiado para uma máquina real. Faz sozinho tudo o que pode e
só pergunta à pessoa o que precisa de olhos ou ouvidos. A lista é `TESTS`: `boot`, `boot-time`, `services`, `storage`,
`memory`, `selftest` (executa os testes de `sys.py`), `model`, `vision`, `clipboard`, `bluetooth`, `network`, `web`,
`battery`, `usb`, `lock` e `dictation`; um lembrete também é verificado.

O teste `web` usa o OSYR Browser como a pessoa o faz, com `osyr browser open`, `read` e `tabs` a partir do seu próprio terminal,
sem precisar de um sim da conversa. O navegador só entrega as suas páginas a uma pessoa num terminal, por isso lançado a
partir da conversa ou de uma tarefa agendada o teste falha e diz isso (`NEEDS_GRANT`). Abre e lê a página web do OSYR (ou
`OSYR_HWTEST_URL`), verifica que a janela do navegador é uma, no espaço de trabalho 2 (`web-window`), e depois, com
pequenas páginas servidas pelo próprio computador, que os cookies sobrevivem ao fecho do navegador (`web-cookie`), que
uma página que vai a outro sítio, volta e vai outra vez continua a mostrar cada página (`web-cross-site`), e o vídeo e o
som. Só fecha os separadores que abriu, reconhecidos pelo endereço, e deixa os da pessoa. Um navegador que já estava
aberto só é fechado (para a verificação dos cookies) depois de perguntar, e é aberto de novo; sem esse sim, a verificação
é saltada. Um navegador que o teste arrancou é fechado por ordem no fim.

Cada teste chama `record` com `ok`, `warn`, `fail` ou `skip`. Uma pergunta é feita por `ask`, que devolve "ninguém
presente" com `--auto` ou quando não há terminal, e então o teste é ignorado, nunca falhado. Desde a v0.76.0 só teclas premidas depois de uma pergunta a respondem, e onde
Enter significaria sim, teclas que não param contam como não. No fim o
resultado vai para `~/.local/state/osyr/hwtest/` como `last.json`, `last.txt` e uma cópia datada, e o programa oferece-se para
o enviar através de `osyr-diag --no-screenshots --quick`.

| Opção | Significado |
| --- | --- |
| `--auto` | sem perguntas: os testes que precisam de uma pessoa são ignorados |
| `--no-send` | não oferecer o envio do resultado |
| `--only a,b` | só estes testes (`--list` mostra-os) |

Um teste mostra como lida com máquinas lentas. O teste do navegador abre cada página através de `open_page`. O `open` da
pessoa só entrega o endereço ao navegador, por isso `read_until` lê a página até ela ter chegado, durante até
`READY_WAIT` (150 segundos; o primeiro arranque do navegador depois de ligar pode ser lento). Só se espera pelas respostas
de uma página que ainda vem a caminho (`COMING`, como `PAGE_NOT_READY` ou `BROWSER_NOT_OPEN`); qualquer outra recusa é
definitiva, tal como um endereço que não pôde ser dado ao navegador já a correr (`ADDRESS_NOT_DELIVERED`). Uma página só conta quando as suas palavras lá estão e o seu endereço é o que foi aberto (`there`: o mesmo host e um caminho que começa igual), assim a página mostrada antes não pode passar por ela. Uma falha de `web-open` regista também a indicação da resposta, o único sítio onde alguns erros dizem o motivo.

As verificações de multimédia do navegador (`web-video`, `web-audio`) não esperam um tempo fixo: a do vídeo lê a página de teste a cada 2 segundos até o vídeo ir em 1 segundo (no máximo `MEDIA_WAIT` = 30 segundos), e a do som pede à pessoa que clique em «Play sound» na página (o navegador só inicia o som depois de um clique verdadeiro), espera o clique no máximo `CLICK_WAIT` = 90 segundos e depois o som no máximo `SOUND_WAIT` = 20 segundos («AUDIO blocked» falha de imediato; sem clique, ou com `--auto`, é `skip`), porque uma máquina lenta demora segundos a arrancar o sistema multimédia do navegador. Cada detalhe do relatório fica numa só linha.

## O relatório de problemas: `osyr-diag` {#diag}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-diag}} é um script de shell, de propósito: tem de funcionar a partir da consola de texto mesmo que o
ambiente de trabalho não tenha arrancado. Recolhe para uma pasta temporária privada (`umask 077`) e empacota um `.tar.gz`.

**O que recolhe.** Dados do sistema e da imagem (`system.txt`, `build-info.txt`, o registo de atualização), hardware (`cpu.txt`,
`memory.txt`, `pci.txt`, `usb.txt`, `dmi.txt`), quem ocupa a memória (`memory-by-program.txt`, de
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py}}: só nomes de programa, nunca uma linha de comandos, com número, RAM e swap), energia e temperatura, gráficos, som (incluindo o codec e os
testes de cancelamento de eco), ficheiros de voz e tamanhos, o journal do systemd e as unidades falhadas, o estado do servidor do modelo e uma
medição de velocidade curta, a rede, a versão do navegador, se está antigo e o que a imagem regista sobre a sua compilação
(`other-browser.txt`, e o registo próprio do lançador, só com códigos, [[the-box#other-browser]]), o resultado de `osyr sys selftest` e o último `osyr-hwtest`. Cada comando corre
através de `run`, que o limita a `RUN_TIMEOUT` segundos (20 por omissão) para que nada possa bloquear a recolha.

**Memória.** O `oom.txt` diz que programas foram terminados porque a memória acabou, neste arranque e no anterior, por nome e tamanho, e o lugar que os programas da sessão ocupam agora ([[login-and-session#memory]]).

**O que nunca recolhe.** Não leva as chaves dos fornecedores de IA, as palavras-passe da wifi (`/var/lib/iwd` fica de parte), o texto
dos lembretes (só quantos há), nem o `shell.log` (cada comando que o assistente executou). Os registos da pasta de estado
da pessoa são enviados **pelo nome**: a lista `SENT_LOGS` (inclui `sway.log` e, desde a v0.73.0, `sway.log.tail`, as últimas linhas de uma sessão longa que o `osyr-logcap` guarda quando o `sway.log` está cheio; [[login-and-session#logcap]]), e uma segunda lista, `NEVER_SENT_LOGS`, de registos que ficam. Entre eles estão `browser-host.log` (a ponte de mensagens do navegador) e `camera.log` (cada uso da câmara da caixa, com os nomes dos programas da pessoa; na v0.72.0, também `microphone.log`, o mesmo para o microfone), e os seus `.old`. Um
registo novo não é enviado até alguém decidir que deve ser; o teste `tests/diag_cases.py` falha se a árvore puder
escrever um registo que não esteja em nenhuma das listas. As aplicações Falken ([[falken-apps]]) são descritas apenas pelo seu funcionamento:
`osyr-diag-apps` inicia cada uma à parte e relata contagens e respostas sim/não, nunca uma nota, um correio ou um título. Os registos da ligação e das transferências do navegador também não são copiados: o relatório recebe quantas vezes, em 14 dias, aconteceu cada evento e motivo da ligação (`apps/browser-link.txt`) e, das transferências, linhas reconstruídas só a partir de campos verificados, nunca um endereço nem o nome de um ficheiro (`apps/browser-downloads.txt`).

**O que pergunta.** Com um terminal pergunta primeiro o que aconteceu; o texto vai para `description.txt`, a primeira coisa que
um leitor vê. Depois, cada uma opcional e desligada por omissão: imagens das áreas de trabalho, quais das
últimas três capturas de ecrã incluir (máximo 4 MB cada e 12 MB no total), e as últimas cinco conversas dos
últimos sete dias (`SEND_CHATS`, até 2 MB). Por fim **lista cada ficheiro com o seu tamanho e pergunta "Send this
report?"** (Enviar este relatório?). Cada uma destas perguntas só é respondida pelo que se escreve depois dela: o que foi escrito ou colado antes é deitado fora. Sem terminal não envia de todo, a menos que `--yes` tenha sido dado por um programa que a pessoa iniciou
sabendo que envia um relatório.

**As áreas de trabalho, uma a uma.** A falha costuma estar noutra área de trabalho que a que se vê. Quando o terminal é uma janela do sway, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagdesks.py}} vai a cada espaço de trabalho que tem janelas, para que a pessoa veja o que seria capturado, pergunta sim ou não por esse (também com `--shot-now`), só tira a captura com um sim e no fim volta ao espaço de trabalho e à janela que a pessoa tinha; o terminal do relatório afasta-se para o scratchpad enquanto se tira a captura. Uma área de trabalho com uma janela do cofre ou de um segredo (também o seu pedido de chave), o vídeo de uma chamada ou o ecrã bloqueado nem sequer é mostrada; uma palavra-passe preenchida numa página não o impede (essa regra é só para a captura do assistente): a pessoa vê a área de trabalho, recebe um lembrete para a verificar se houve um preenchimento, e decide. Sem sway, sem terminal ou quando o terminal não é uma janela do sway, pergunta uma vez pelo ecrã à vista, como antes.

| Opção | Significado |
| --- | --- |
| `--local` | só recolher; o ficheiro fica em `/tmp` |
| `--yes` | enviar sem perguntar |
| `--quick` | sem autoteste e sem teste de velocidade do modelo (o `osyr-hwtest` já os fez) |
| `--message TEXT` | a descrição, sem perguntar |
| `--chats` / `--no-chats` | incluir ou não as conversas |
| `--screenshots` / `--no-screenshots` / `--shot-now` | capturas de ecrã sem perguntar |

**Para onde vai.** {{file:board/osyr/rootfs-overlay/etc/osyr/diag.conf}} dá o endereço (`URL`) e a predefinição para as conversas
(`SEND_CHATS=ask`); cada pessoa pode sobrepor a segunda em `~/.config/osyr/diag.conf`. O token de envio é um ficheiro
à parte, `/etc/osyr/diag.token`, legível só pelo root e pelo grupo `osyr-people`, de modo que qualquer pessoa pode enviar um relatório mas
outros programas não. O token vai para o `curl` num ficheiro de cabeçalhos, nunca na linha de comandos, onde o `ps` o
mostraria. Depois do envio o resultado é escrito no rasto (`report ok` ou `report fail CURL_n`), e o pacote é
apagado; só fica em `/tmp` com `--local`, sem envio configurado, ou depois de um envio falhado, para que a pessoa
o possa copiar à mão.

## O recetor {#receiver}

A outra ponta é {{file:scripts/diag-server.py}}, um pequeno servidor Python (só biblioteca padrão) que corre no
servidor do próprio projeto atrás do Apache, em `https://ccmai.org/osyr-diag/upload`. Não faz parte da imagem. As suas regras,
a partir do código:

- o token `Authorization: Bearer` tem de coincidir (`hmac.compare_digest`), senão `403`;
- um envio tem no máximo `MAX_UPLOAD` (64 MB); todos os relatórios juntos no máximo `MAX_TOTAL` (2 GB), senão `507`;
- um visitante pode enviar uma vez por `MIN_INTERVAL` (10 s) e 24 vezes por dia (`limited`; um visitante IPv6 conta como
  todo o seu /64, `bucket`);
- o ficheiro é escrito como `.part` e renomeado só quando completo (`save_upload`), e nomeado a partir da data, do nome da
  máquina (limpo) e de um sufixo aleatório;
- os relatórios com mais de `KEEP_DAYS` (30) são apagados todas as horas (`expire_reports`).

O mesmo servidor faz também o emparelhamento de fornecedores de IA (`osyr ai pair`); isso não é diagnóstico e não é explicado
aqui, exceto que os seus pequenos pedidos JSON (`read_json`) têm de ser UTF-8 estrito e não aninhar mais fundo do que o Python consegue analisar; caso contrário, são um pedido inválido. A unidade de serviço {{file:scripts/osyr-diag-receiver.service}} corre-o com uma conta própria, `osyr-diag`, sem
ver `/home`, apenas com a rede de loopback, sem capacidades, e com um limite de memória de 256 MB; o seu cabeçalho lista os passos
de instalação.

## O que está e o que não está protegido {#limits}

- O **relatório é decisão da pessoa**: nada é enviado sem a resposta a "Send this report?" ou `--yes`.
- O rasto e os registos escolhidos são limpos, mas a limpeza é baseada em padrões; o texto livre que uma pessoa escreveu nas
  palavras de um comando não estaria no rasto, já que só se guardam as palavras do comando, não os seus argumentos.
- As conversas e as capturas de ecrã podem mostrar coisas privadas; são opcionais, desligadas por omissão, e a pergunta di-lo.
- O recetor guarda os relatórios 30 dias e qualquer pessoa com o token pode enviar um: é um canal de apoio, não um
  arquivo seguro.

## Onde olhar a seguir

- Como cada comando é construído e responde: [[osyr-cli]].
- As verificações do endurecimento do próprio sistema, `osyr security status`: [[security-hardening]].
- Os testes desta peça (`tests/diag_cases.py`, `tests/trace_cases.py`, e os casos de `slow`, `power`,
  `thermal`): [[tests-and-bench]].
