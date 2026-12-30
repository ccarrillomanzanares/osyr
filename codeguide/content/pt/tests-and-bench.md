---
id: tests-and-bench
title: Testes, o ambiente QEMU e o benchmark
short: Testes e benchmark
summary: Como o OSYR é verificado: as suites de testes nativas, os testes da imagem no QEMU, o benchmark do assistente com famílias de tarefas e verificadores, e os dados feitos para o treino.
commit: c938481d
---

## Porque existe esta peça {#why}

O OSYR é um sistema operativo inteiro mais um assistente que altera o sistema a pedido. Um erro em qualquer um dos dois pode deixar
uma pessoa trancada fora, perder ficheiros ou deixar o assistente fazer mal. Três perguntas diferentes pedem três tipos de verificação:

1. **O código faz o que foi escrito para fazer?** Testes rápidos que não precisam de modelo, de root nem de máquina virtual.
2. **A imagem acabada funciona como sistema operativo?** A imagem arrancada no [[glossary#qemu|QEMU]] (um programa que finge ser
   um computador), com serviços reais, um disco real e um início de sessão real.
3. **O assistente faz a coisa certa quando uma pessoa pede?** Um benchmark de pedidos do dia a dia, avaliado pelo que
   realmente mudou na máquina, não pelo que o assistente disse.

Um quarto trabalho, **treinar** um modelo melhor, usa as conversas do benchmark; tem plano próprio
(`docs/TRAINING-PLAN.md`) e este capítulo só mostra onde acaba o benchmark e começa o treino.

:::why
Aqui nada confia na palavra de um programa sobre o seu próprio êxito. Um teste passa porque o estado de uma pasta, de uma conta ou
de um serviço é o esperado depois. O verificador do benchmark nunca lê o texto do terminal; lê os ficheiros e
as definições antes e depois, e a conversa guardada. É isto que torna um número comparável entre dois modelos, ou
entre duas versões do OSYR.
:::

## As suites de testes nativas {#native}

A pasta {{dir:tests/}} tem um ficheiro por assunto, chamado `NAME_cases.py` (cerca de 170: `people`,
`homekey`, `slowpc`, `trace`, `update`...). Cada um é um programa Python simples com a sua pequena função `check`.
Imprime os casos que falham e termina com 1 se algum falhou, de modo que pode ser executado sozinho:

```sh
python3 -B tests/people_cases.py
python3 tests/cases.py people homekey      # a few suites, a few at a time
python3 tests/cases.py                     # all of them
python3 tests/cases.py --list
```

{{file:tests/cases.py}} é o executor de todos eles. Inicia cada suite como processo próprio (`one`), quatro de cada
vez (`--jobs`), dá a cada uma 1800 segundos (`--timeout`) e imprime uma linha por suite, mais o fim da saída das
que falharam ou esgotaram o tempo. O seu cabeçalho diz porque existe: a execução de testes da própria imagem listava só algumas
suites, e uma que ninguém se lembrou de executar falhou durante um dia sem ser vista (desde a v0.64.0 a fase nativa dessa execução também as corre todas). **Antes de fundir no ramo principal, esta
execução completa tem de passar.**

Mais dois ficheiros pertencem ao lado do modelo nos testes. `tests/toolcmds_cases.py` compara os comandos do texto da ferramenta `osyr` com os do analisador ([[assistant]]). `bench/dead-kinds.json` lista os tipos do benchmark cujas falhas foram culpa nossa (por exemplo um comando que faltava nesse texto), por isso as suas pontuações nada dizem sobre um modelo até serem medidas de novo; `bench/exam6_split.py` escreve a divisão do exame 6.

O navegador tem as suas próprias suítes. A maioria não corre nenhum navegador real: um Firefox de faz-de-conta (um
pequeno programa em C posto onde estaria o OSYR Browser) arranca o anfitrião nativo real, a suíte corre a ligação real no
seu próprio processo e faz de extensão, e {{file:tests/doubles/osyr_fox.py}} executa os comandos `osyr` contra ela.

- `tests/browser_cases.py`: as capacidades como comandos `osyr` e ferramentas do chat, a regra do chat sobre endereços que
  a pessoa não escreveu, um clique num turno que leu uma página, e as peças da imagem (o leitor, as recusas do
  `policy.c`, as teclas do sway), com a loja inventada de `tests/doubles/browser_fake.py` ([[falken-apps#browser-asks]]).
  Um leitor calado e um sway que nunca mostra a janela verificam que uma chamada responde dentro do limite do anfitrião
  ([[falken-apps#call-time]]).
- `tests/grant_cases.py`: o sim da pessoa para uma página ([[falken-apps#grants]]): a ligação recusa o que não foi
  permitido, o chat pergunta, nada é guardado no disco.
- `tests/otherbrowser_cases.py`: o lançador (`osyr/other_browser.py`), se o navegador está antigo, as políticas e o que
  dizem a documentação e os textos para a pessoa.
- `tests/otherbrowser_b_cases.py`: o `engine.sock` da ligação e quem se pode ligar, o anfitrião nativo e as regras da
  extensão (correm se for encontrado um motor de JavaScript), incluindo que o `policy.js` decide como o `policy.c`.
  `tests/otherbrowser_engine_cases.py`: as ferramentas do navegador através da ligação. O motor é o que for indicado
  em `OSYR_JSC` ou, se não houver, a shell da própria compilação, `osyr-qjs` ([[build-and-image#defconfig]]). Também
  verifica que o anfitrião nativo volta a pôr os processos do navegador no seu lugar para quando a memória acaba.
- `tests/osyr_browser_pkg_cases.py`: o pacote, o passo após a construção, o ficheiro de políticas e o
  `check-osyr-browser.py` ([[build-and-image#browser]]), com pastas inventadas e um substituto do `readelf`.
- `tests/browser_sealed_cases.py`: retirar o navegador anterior não mudou, no que o modelo lê, nada além do pretendido.
  Corre a mesma lista fixa sobre a árvore de um commit anterior e sobre esta e exige os mesmos bytes, salvo uma lista
  escrita.
- `tests/certbridge_cases.py`: o OSYR Browser assina com o certificado da pessoa através do cofre.
  `tests/clientcert_cases.py`: a leitura de um `.p12`, o que o cofre guarda e responde, os comandos e nenhuma fuga para
  os registos.
- `tests/hwtest_cases.py`: o teste web do `osyr-hwtest`. `tests/oldfirefox_cases.py`: quando se pode apagar a antiga
  cópia descarregada do Firefox da Mozilla. `tests/tabkey_cases.py`: Super+Esquerda e Super+Direita entre os separadores
  do navegador.
- `tests/appnames_cases.py` (os nomes que as pessoas dão ao navegador), `tests/app_list_cases.py`,
  `tests/browser_linkwait_cases.py` (a espera pela ligação), `tests/browser_engine_cmd_cases.py` (o antigo
  `osyr browser engine` é um comando desconhecido) e `tests/consent_slash_cases.py` (um comando do chat escrito perante
  uma pergunta).

Com `OSYR_TEST_BROWSER` a apontar para um OSYR Browser descompactado, `tests/browserback_cases.py` (retroceder e avançar
sem nada para onde ir) e os casos de ponta a ponta de `certbridge_cases.py` correm também no navegador real, sem ecrã.

Algumas peças mais recentes têm baterias próprias, cada uma com um sistema de faz-de-conta: `tests/screenlayout_cases.py` faz de sway para a disposição recordada dos ecrãs ([[desktop#screens]]) e, na v0.72.0, para a alteração verificada de `osyr/outputset.py` ([[desktop#verified]]): um sway que responde que sim e não muda nada enquanto dois ecrãs estão acesos, e um que nunca muda nada (`tests/screen_cmd_cases.py`, `tests/display_cases.py` e `tests/a11y_cases.py` verificam o que cada comando responde), `tests/memorder_cases.py` verifica a ordem da memória e `tests/llamawake_cases.py` o despertar e a descarga do modelo local ([[model-server]]).

A construção semanal tem o `tests/weekly_cases.py` (v0.72.0): a lógica de decisão do `scripts/weekly-review.py`, do `scripts/weekly-build.py` e do `scripts/weekly-guard.py` ([[build-and-image#weekly]]) com dados falsos, nunca uma construção real. O `tests/box_cases.py` ganhou os casos da permissão do microfone da caixa (`mic-*`: recusada ao assistente e sem terminal, um programa pelo seu ficheiro, o seu próprio contentor e servidor de som, nunca os da caixa), e o `tests/vm-checks.sh` as suas verificações `box-microphone-*` para a imagem arrancada ([[the-box#terminal]]).

Quatro fusões posteriores à v0.71.0 (chegam na v0.72.0) trouxeram baterias e mudanças próprias. `tests/micpick_cases.py` (o microfone com que o OSYR escuta, `osyr/micpick.py`; [[voice#micpick]]) agrupa os casos como diz o seu cabeçalho: `rule-*` (um microfone escolhido; senão o de um headset ligado; senão o predefinido; um escolhido que falta é dito, nunca substituído), `parse-*` (`pw-dump`, `pw-cli ls Node`, o perfil de um headset), `pin-*` (cada gravador fica preso ao seu microfone), `cmd-*` (`osyr audio mic list|use` e `audio status`) e `talk-*` (modo conversa: um microfone perdido pára a escuta e di-lo no ecrã e em voz alta; um headset que chega depois é oferecido uma vez e nunca tomado sozinho). Os dobros cresceram com ela: os de `pw-dump`, `pw-cli` e volume em {{file:tests/doubles/hw.py}} conhecem a fonte estável de um headset (`bluez_input.ADDRESS`) e um nó pelo seu número, e `tests/ptt_cases.py`, `tests/meeting_cases.py`, `tests/bt_cases.py` (a dica `SOUND_GOES` de `osyr bt connect`), `tests/miclevel_cases.py` e `tests/voice_cases.py` seguem a regra única. `tests/warmup_cases.py` cobre o prompt guardado do modelo local ([[model-server]]): o uid da conta no nome do ficheiro guardado, o tipo novo «head» (o prompt anterior à primeira ferramenta de aplicação, guardado à parte e restaurado quando a lista de ferramentas muda), a poda da guarda aos 3 mais recentes de cada tipo e conta (`prune`), e que o remendo do llama.cpp `0001-server-checkpoints-cleared-with-prompt.patch` está ligado em `external.mk` e apaga os pontos de controlo de uma vaga com o seu prompt (`llama_patch`; também é provado contra o código compilado quando existe uma árvore de compilação); `tests/laptopfix_cases.py` verifica que uma atualização leva a «head» mais recente com o prefixo mais recente, e (desde a v0.73.0) também a «head» sozinha (`update-head-alone`: a leitura antecipada guarda primeiro a «head», e um computador lento pode ainda não ter o prefixo inteiro), e que o limite da leitura antecipada é de 900 segundos (`WARM_LIMIT`, 300 até à v0.72.0). Para os discos, `tests/disk_cases.py` reproduz um volume que o Windows deixou sujo (a montagem de mentira recusa a montagem de leitura e escrita) e um disco que não se conseguiu abrir, os erros de ficheiro na CLI (`FILE_ERROR`) e a exportação do cofre a recusar um lugar não gravável antes de pedir qualquer palavra-passe (`tests/passwords_cases.py`); {{file:tests/doubles/disks.py}} escreve as notas que o `osyr-automount` teria deixado para essas partições, e `tests/vm-checks.sh` só verifica que a imagem tem os controladores `ntfs3`, `exfat` e `vfat` (`disk-driver-*`), porque não pode criar um volume NTFS. Para o preenchimento pelo cofre no navegador, `tests/otherbrowser_engine_cases.py` cobre o preenchimento com a tecla do cofre da pessoa, com o navegador à frente.

Mais quatro peças da mesma versão (v0.72.0) também têm baterias. `tests/app_desktop_cases.py` cobre `osyr app move|where` e `osyr app run --desktop` ([[falken-apps]]) contra um sway de faz de conta construído no ficheiro: o ambiente em que uma janela realmente está volta a ser lido da árvore do sway, e um sway que responde sim e não move nada dá `APP_MOVE_FAILED`, nunca «feito». Um título de janela aí contém um segredo que nunca deve chegar a um resultado nem ao registo. O duplo do swaymsg em {{file:tests/doubles/hw.py}} aprendeu o mesmo: outras janelas da sessão (`desktop.windows`, como as do navegador), em que ecrã está cada ambiente (`desktop.outputs`, `desktop.shown`), `desktop.stuck` (êxito e nenhum movimento: o controlador gráfico do portátil de 2014 fazia isso aos ecrãs) e um comando `bench-window` que o navegador substituto do benchmark usa. O `tests/vm-checks.sh` tem verificações `app-move-*` e `app-where*` que olham para a árvore verdadeira do sway na image arrancada. `tests/pairfix_cases.py` cobre `osyr ai add` e `ai pair` contra um servidor de substituição que responde como os que falharam (uma chave em `X-API-Key`, um endereço que precisa de `/v1`, um 403 de uma CDN): o endereço verificado antes de qualquer pedido (`AI_BAD_URL`), o conselho por tipo de falha, o motivo guardado em `tools.log`, e `AI_UNKNOWN_PROVIDER` a listar o que existe. As correções da revisão juntaram casos a `tests/disk_cases.py` (modo e dono das notas, uma partição falsa ao lado de uma aberta deixada de fora), `tests/passwords_cases.py` (exportação num sistema de ficheiros sem ligações rígidas, ficheiros temporários antigos, `LINK_NOT_OURS`, o aviso uma só vez), `tests/diag_cases.py` (`FILE_ERROR` só para ficheiros da própria pessoa: um programa ou ficheiro em falta do próprio OSYR continua `INTERNAL_ERROR`; [[osyr-cli]]) e `tests/otherbrowser_*cases.py`. `tests/solvable_cases.py` e `tests/pilot5_cases.py` verificam a prova e os dados de treino sob a forma «fixed» (abaixo).

A v0.73.0 traz suites para as suas peças novas, cada uma com um sistema de faz de conta e sem root. `tests/powerlimit_cases.py` representa uma pasta que faz de `/sys` (`OSYR_SYSFS`), um `/run` falso e um `power-limit.conf` falso para `osyr sys power limit` (`osyr/powerlimit.py`); o que precisa do kernel verdadeiro fica para `tests/vm-checks.sh` (`power-limit-unit-harmless`, `power-limit-unsupported-in-vm`: a VM não tem `powercap`, por isso a unidade tem de acabar bem e dizê-lo). `tests/btrecover_cases.py` executa `osyr-bt-recover` e o gancho de suspensão `osyr-bt-sleep` contra um `/sys` inventado, com um `run` que anota os comandos e devolve o adaptador no passo que cada caso escolhe (um recarregamento de `btusb`, ou o ciclo de energia da porta); `tests/vm-checks.sh` só verifica que o gancho e a recuperação correm sem dano onde não há Bluetooth (`bt-sleep-hook-pre`, `bt-recover-post`, `bt-recover-reset`, `bt-reset-cmd`). `tests/logcap_cases.py` cobre o `sway.log` limitado (`osyr/logcap.py`), `tests/keyswap_cases.py` a troca de Alt e Windows (`osyr sys keyboard`: a lista, as recusas, e que a conversa deixa correr a lista sozinha e pergunta pela mudança), `tests/gpurestart_cases.py` a espera do modelo local depois de um reinício (uma resposta vazia ou um 502/503 do modelo local espera uma vez por turno; `models.gpu off` nunca carrega um modelo parado) e `tests/localwake_cases.py` que uma lista, um estado ou o diagnóstico nunca carregam o modelo local quando se escolheu um fornecedor externo. As suites existentes também cresceram: `tests/agent_cases.py` fixa as novas recusas da conversa (`APP_NOT_OPENED`, a resposta a uma chamada repetida), `tests/warmup_cases.py` a leitura antecipada que começa pela «head», `tests/passwords_cases.py` a porta do preenchimento do cofre, e `tests/vm-checks.sh` tem verificações novas da pasta de estado do WirePlumber (`audio-wireplumber-*`) e do temporizador único da agenda e da sua unidade de caminho (`agenda-timer-armed`, `agenda-watch-path`). O duplo de llama em `tests/laptopfix_cases.py` agora responde como o llama-server: os tokens que uma vaga guarda (`n_saved`, `n_restored`) e um 400 para um ficheiro que não existe.

A v0.74.0 acrescenta casos a duas suites que já existiam. O `tests/box_cases.py` ganhou os casos `terminal-*` das ligações num terminal ([[desktop#small]]): a tecla e a definição `[url]` do `foot.ini`, os dois remendos do foot (o que mudam e que se aplicam limpos quando há um código-fonte do foot à mão) e o `osyr-term-open-link` executado com uma pergunta e um `osyr` de faz de conta (nomeia o sítio verdadeiro, só abre depois de Enter, não abre nada com Esc nem com texto escrito, e recusa todo o endereço que não seja http(s), com espaços ou com caracteres que não se veem). O `tests/theme_cases.py` passa a comparar só as linhas próprias da paleta clara (os comentários novos não fazem parte dela) e conta as duas definições novas do foot entre os acrescentos deliberados do aspeto clássico.

A v0.75.0 traz quatro suites e aumenta outras. O `tests/switcher_cases.py` verifica o Alt+Tab (a ordem das janelas, o ciclo, a lista no ecrã) contra eventos do sway inventados e um compositor de faz de conta num socket. O `tests/restore_cases.py` faz o papel de um sway e de um `/proc` de faz de conta para as janelas que voltam a abrir no início de sessão: o que é registado, ficheiros de estado hostis e os comandos. O `tests/screenshot_cases.py` executa o programa de capturas de ecrã com substitutos do `grim`, do `slurp` e do `wl-copy`. O `tests/editkeys_cases.py` usa terminais verdadeiros (um pty) para copiar, colar, anular e refazer no indicador da shell, no chat e no prompt flutuante, e verifica que o que foi escrito ou colado antes de uma pergunta de sim ou não nunca a responde. Os seus casos de tecla mantida premida correm num relógio próprio do teste, pelo que uma máquina ocupada não altera o resultado, e um verifica que a espera por silêncio de cada leitor é maior do que o atraso de repetição do teclado. O que testam está explicado em [[desktop#switcher]], [[desktop#restore]], [[desktop#screenshots]] e [[desktop#editkeys]]; não podem mostrar como um ambiente de trabalho verdadeiro reage às teclas. Desde a v0.76.0, `tests/restore_cases.py` cobre também o navegador: o único arranque fixo, as entradas hostis, uma cópia que está a correr ou já não está.

Duas suites cresceram com o fim de uma sessão. O `tests/homekey_cases.py` percorre todas as classes e estados de uma sessão do logind e diz quais mantêm um home aberto, e verifica o tempo entre SIGTERM e SIGKILL, o limite para uma limpeza inteira, um logind que não responde e um início de sessão que começa durante a espera ([[people-and-homes#sweep]]). O `tests/otherbrowser_cases.py` compila um pequeno navegador de faz de conta e fecha-o com o `quit_in_order` verdadeiro e um `swaymsg` de faz de conta ([[the-box#other-browser-quit]]): janelas que fecham devagar, uma que nunca fecha, um sway que bloqueia, o registo reposto, um processo que só se parece com o navegador deixado em paz; lê também a ordem das unidades do encerramento a partir dos seus ficheiros. `tests/login_cases.py` verifica que o fim de sessão fecha o navegador antes do sway.

A guarda da shell tem as suas próprias baterias: `tests/shellguard_cases.py` (o leitor e a rede de segurança, com as listas de contas e de envoltórios verificadas inteiras contra os ficheiros da imagem) e `tests/security_cases.py`, que abre um pty próprio para verificar que a vedação do kernel recusa mesmo todos os caminhos para o terminal do chat e que o que uma linha de administrador deixa é terminado.

A versão v0.76.0 alarga suítes em vez de as acrescentar. `tests/editkeys_cases.py` experimenta agora também as
perguntas do primeiro arranque, a consola, os pedidos de palavra-passe, as teclas mantidas e a janela de chamada (aí
também o texto colado). `tests/otherbrowser_cases.py`, `tests/otherbrowser_b_cases.py` e
`tests/otherbrowser_engine_cases.py` cobrem os modos do lançador, quem pode pedir «person-open» e para onde vai cada
abertura. {{file:tests/nolock.py}} dá a uma suíte a sua própria resposta a «o ecrã está bloqueado?», e algumas suítes
foram alteradas para que o resultado já não dependa do que mais corre na máquina.

O `tests/install_cases.py` também executa `install()` sobre pastas normais, com montagens simuladas e um `cp` que se pode fazer falhar: as pastas temporárias e o journal chegam vazios, uma pasta em que desapareceu um ficheiro é copiada de novo, um erro verdadeiro continua a interromper a instalação e, com cifragem, nada de privado chega ao disco em claro, nem sequer de um serviço que cria a sua pasta durante a cópia.

### Duplos: um computador de faz de conta {#doubles}

A maior parte do OSYR fala com hardware e com serviços do sistema: wifi, Bluetooth, som, a bateria, o `systemctl`. Um teste
não pode depender deles. A pasta {{dir:tests/doubles/}} contém **duplos**: pequenos programas que ocupam o lugar dos
verdadeiros e respondem no mesmo formato. Exemplos:

- {{file:tests/doubles/hw.py}}: um programa com muitos nomes (`iwctl`, `busctl`, `ip`, `pw-dump`, `swaymsg`...),
  que responde a partir de uma máquina de faz de conta descrita em {{file:tests/doubles/laptop.json}} (um portátil i5 com um chip
  wifi Realtek, uma bateria, uma luz de fundo...). O `hw.py --sysfs DIR` escreve também um `/sys` de faz de conta.
- {{file:tests/doubles/admin.py}}: os programas de administração do sistema (`systemctl`, `journalctl`, `df`, `sudo`,
  `ps`, `kill`...), sobre um sistema de faz de conta numa pasta.
- {{file:tests/doubles/fscrypt_fake.py}} e {{file:tests/doubles/homekey_fake.py}}: a cifra de ficheiros do kernel e
  o auxiliar de chaves, para que o verdadeiro `homekey.py` ([[people-and-homes]]) corra sem root. Desde a v0.75.0 o primeiro faz também o papel da classe e do líder de uma sessão do
  logind, de processos que obedecem ao SIGTERM ou o ignoram, e do relógio.
- {{file:tests/doubles/cgroup_hook.py}}: não é um programa mas uma pequena mudança no arranque do Python, só para as
  sessões do benchmark com um sistema de faz de conta ([[tests-and-bench#run]]).
- Serviços e programas falsos: `mail_fake.py`, `call_server_fake.py`, `browser_fake.py`... (e, ao lado da pasta,
  {{file:tests/fake_podman.py}} para a caixa).

O código verdadeiro lê os seus locais de variáveis de ambiente quando pode (`OSYR_SYSFS`, `OSYR_PROC`, `OSYR_POWER_RUN`;
veja o início de {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} para um exemplo), de modo que um teste o aponta para
o duplo. O que não se pode duplicar (o verdadeiro `useradd`, iniciar sessão num disco real) fica para os testes de máquina virtual
abaixo. {{file:tests/procguard.py}} garante que cada auxiliar que um teste inicia é parado, e as suas pastas
temporárias removidas, mesmo quando o teste é interrompido.

A voz em qualquer lado ([[voice-anywhere]]) tem cinco suites: `tests/front_cases.py` (a janela da frente e a ferramenta `front`, com uma árvore de sway de faz-de-conta), `tests/ask_cases.py` (o socket do prompt flutuante, a verificação do interlocutor, o token, a regra das teclas e a limpeza), `tests/anywhere_chat_cases.py` (a ligação do chat, a caixa de entrada da voz e os ficheiros de gravação na pasta escondida), `tests/stay_cases.py` (o modo quieto `FALKEN_STAY`, e que a pré-visualização de cada capacidade aceita o seu argumento `screen`) e `tests/screen_cmd_cases.py` (`osyr screen list|on|off|move` e a nova tentativa ao ligar um ecrã). O isolamento da caixa está em `tests/box_cases.py` (com `tests/fake_podman.py`: a lista de permitidos da pasta de execução, os ficheiros da sessão só de leitura, as definições fixadas do podman, o contentor da câmara) e `tests/wlsec_cases.py` (o socket Wayland em sandbox contra um compositor de faz-de-conta); `tests/va_review_cases.py` tem um ou mais casos para cada achado da revisão independente da voz em qualquer lado,
cada um a falhar no código antes da sua correção; `tests/completion_cases.py` executa o completar com Tab num bash real ([[osyr-cli#completion]]), e `tests/bt_cases.py` cobre a própria descoberta do `osyr bt connect` e as suas verificações.

## Os testes da imagem no QEMU {#qemu}

{{file:tests/run.py}} (`make test`) verifica a **imagem construída**. Tem fases (nomeadas no seu cabeçalho):

| Fase | O que faz |
| --- | --- |
| `native` | os programas da própria imagem (llama-server, o agente, a visão, a fala) correm na máquina de construção, com o modelo verdadeiro; depois, todas as suites `*_cases.py`, algumas de cada vez (`OSYR_TEST_JOBS`, senão metade dos processadores, entre 2 e 6) |
| `vm` | a imagem arrancada no QEMU num disco de 16 GiB (uma camada copy-on-write sobre a imagem, que nunca é alterada); {{file:tests/vm-checks.sh}} corre lá dentro pela consola série |
| `install` | `osyr-install` da pen para um segundo disco, que depois é arrancado em BIOS e em UEFI |
| `install`, parte `multiuser` | uma instalação com uma primeira pessoa e um `/home` cifrado, uma segunda pessoa acrescentada com `osyr people add` (cujo primeiro início de sessão, na consola série, responde aos passos do primeiro início de sessão: uma palavra-passe e uma frase de recuperação próprias, `first_login_change`), e as verificações `[multiuser]` executadas como cada uma delas (parte de `install`; sozinha: `ONLY=multiuser`); quando um passo das rondas do ecrã falha, o teste guarda `m2-diag-<passo>.txt` (marcas, sessões, rastos, registo do sway, foco, diário, texto do tty1) |
| `boot DISK` | arranca um disco publicável em BIOS e em UEFI; o `scripts/publish.sh` usa-o ([[updates]]) |

O `run.py` recusa primeiro `vm`, `install` e `all`, com o motivo, enquanto o `scripts/weekly-guard.py` disser que a construção semanal tem a pasta (com `OSYR_TEST_OUT` definido esta verificação salta-se; [[build-and-image#weekly]]).

{{file:tests/vm-checks.sh}} é um longo script de shell cortado em secções, cada uma a começar por `# --- [name]`
(`system`, `network`, `sound`, `update`, `falken`, `hardening`, `homekey`, `multiuser`...). O `vm_sections` em
`run.py` corta-o nesses cabeçalhos, de modo que `make test-vm ONLY=models,firstboot` só executa as secções nomeadas (com a
parte inicial do script). Cada verificação imprime `PASS name` ou `FAIL name: detail`. A secção `[box]` verifica agora também
a vista da caixa sobre a sessão (`box-view-*`: a lista de permitidos, as variáveis, os sockets fora de alcance, o socket
Wayland em sandbox, o servidor de som próprio da caixa, que não carrega nenhum módulo e chega ao grafo de som da sessão,
e o microfone fechado por omissão e o outro ficheiro do interruptor), e uma secção `[anywhere]` verifica o prompt flutuante, o seu socket, os ficheiros de voz
escondidos, a janela da frente e a guarda na imagem arrancada.

A v0.75.0 acrescenta quatro secções. `[edit-keys]` experimenta anular, refazer e suspender no bash da própria imagem e num indicador lido como o chat o lê, e que o foot e o wmenu foram construídos com os patches do OSYR. `[home-locks-at-logout]` inicia duas vezes a sessão de uma pessoa nova através do verdadeiro `/bin/login`: o home tem de ficar aberto depois do primeiro fim de sessão, e depois do segundo a chave e um programa deixado a correr têm de ter desaparecido, com a limpeza do minuto parada para não poder ajudar (na pen USB, um pequeno sistema de ficheiros cifrado é posto sobre `/home` para esta verificação). `[fx-restore]` verifica a unidade de encerramento e a sua ordem e, com o OSYR Browser na imagem e um sway a correr, que duas janelas do navegador voltam num mesmo ambiente de trabalho. `[session-restore]` termina a sessão e procura um terminal e uma janela de Notes no novo ambiente de trabalho; o seu cabeçalho diz que ainda não tinha sido executada quando foi escrita. `[screen]` verifica também a imagem na área de transferência e que o serviço do Alt+Tab está a correr.

A secção `[home-locks-at-logout]` inicia depois uma terceira sessão dessa pessoa, após o fecho do home, e verifica que o WirePlumber (o gestor de sessão do som) acaba a funcionar com a sua pasta de estado e sem erros ao guardar nela (`home-sound-state-after-unlock`); a secção `[sound]` conta esses erros no journal e primeiro verifica que o journal se pode ler. Na secção `[browser]`, quando o teste do hardware não consegue abrir a sua página web, as verificações imprimem o fim dos registos do navegador e das ferramentas e voltam a abrir a página, para mostrar porquê. Se uma página posterior não for entregue ao navegador que está a funcionar, são impressas as linhas dos registos do lançador e da ligação. Um separador de teste que não respondeu a tempo ao ser fechado é apenas assinalado, mas o próprio navegador tem de ficar fechado. A secção `[memorder]` espera que o navegador recupere o seu lugar (800), e `[diagrams-editor]` verifica o mesmo na cópia do editor (`diaged-*-memory-place`).

Outras secções olham para o OSYR Browser: `[other-browser]` (a sua pasta, ficheiros e lançador, sem rede),
`[other-browser-b]` (o navegador real, a extensão, a ligação e as ferramentas; longa, só com `OTHER_BROWSER_NET=1`) e
`[browser-clientcert-b]` (um certificado pessoal, assinado pelo cofre). `[browser-link]` verifica que há um só
navegador e quanto tempo vive a sua ligação. `[browser-link]`, `[diagrams-editor]` e `[browser-grants]` dizem no
cabeçalho que não tinham sido executadas numa imagem quando foram escritas. As secções escritas para o antigo navegador
integrado desapareceram com ele.

As verificações da shell do chat na imagem (`shell-no-keyboard`, `shell-fence-refuses-terminal`, `sudo-minutes`, `sudo-task`) esperam a guarda da v0.65.0: uma linha que nomeia o terminal é recusada sem pergunta; uma que esconde o nome (`p=/dev/tt; cat ${p}y`) recebe a sua pergunta e depois é recusada pela vedação do kernel; e depois de cada linha de shell como administrador a palavra-passe é esquecida, por isso a seguinte volta a perguntar, seja qual for a definição.

:::note
Numa máquina cujo OpenSSL é anterior ao 3.5 (faltam-lhe ML-KEM e Argon2, que o da imagem tem), o `run.py` dá às
suites a libcrypto da própria imagem apenas do lado dos testes: um ambiente virtual Python descartável cujo ficheiro de arranque
importa {{file:tests/imagecrypto/osyr_imagecrypto.py}}, que faz a procura de bibliotecas do Python responder com o ficheiro da imagem.
O produto não lê nenhuma definição para isto, e uma verificação de compilação mantém o ficheiro fora da imagem.
:::

Dois limites honestos, ambos escritos nos ficheiros. O QEMU da máquina de construção não tem [[glossary#kvm|KVM]] (aceleração por hardware), por isso uma
execução completa demora cerca de duas horas, e as verificações de voz esgotam o tempo lá; testam-se num computador real. E o projeto
decidiu (30 de novembro de 2026) que o **teste completo vem depois de publicar, não antes**: antes de publicar uma imagem
só tem de arrancar ([[build-and-image]], [[updates]]).

## O benchmark: o que o assistente faz com pedidos reais {#bench}

A pasta {{dir:bench/}} mede o assistente ([[assistant]]). A ideia é uma **família** de tarefas: uma situação,
pedida de várias maneiras, em várias línguas, com uma lista fixa de coisas que têm de ser verdade depois.

### Uma família {#family}

Uma família é um ficheiro TOML em {{dir:bench/tasks/}} ou {{dir:bench/wordings/}} (a segunda pasta contém o mesmo pedido
feito de muitas maneiras, uma família por pedido e língua). O formato está em `docs/BENCH-TASK-FORMAT.md`. Veja
{{file:bench/tasks/add-line-to-list.toml}}: tem

- `[vars]`: valores que mudam de uma variante para a seguinte (um ficheiro de lista e o seu nome, um item a acrescentar);
- `[setup]`: o estado antes de a pessoa falar (ficheiros, notas, uma máquina de faz de conta);
- `[[turns]]`: o que a pessoa diz, com várias formulações por língua;
- `[expect]`: o que tem de se verificar, em três grupos: `state` (na máquina), `trajectory` (as chamadas de ferramentas) e `answer`
  (o que o assistente disse).

{{file:bench/families.py}} carrega uma família (`load`) e sorteia as suas variantes (`draw`, `variants`). **Um sorteio é fixo**: a variante
*n* é feita a partir de um gerador com semente do id da família e de *n*, de modo que dois modelos são sempre comparados nas mesmas
conversas. O benchmark usa as variantes 0 a 9 (`BENCH_VARIANTS`); os dados de treino vêm só da variante 10 em diante,
para que uma pontuação nunca meça uma conversa decorada. Uma família é `train` ou `heldout` por inteiro, e uma
família marcada `measure_only` (as versões em francês, catalão, alemão, italiano e português) nunca é usada para
treino, diga o que disser qualquer ficheiro.

Uma família pode dizer `remote = true` (20 de dez. de 2026): trata do que se pergunta e diz a um *fornecedor remoto*, que difere do que o modelo local recebe. O {{file:bench/run.py}} então chega ao servidor de modelos através da porta como fornecedor, sem servidor local (o fornecedor ativo do chat é "sandbox", que não é local), e levanta o limite de ferramentas da porta nessa execução, porque na forma remota o chat envia mais uma ferramenta (`app_call`). As primeiras famílias assim (`browser-declined-send-open`, `browser-declined-send-no-retry` e `browser-declined-then-open`; a quarta do conjunto, `browser-webmail-address`, não é remota) são escritas a partir de tabelas por {{file:bench/make_declined_send_families.py}}; vieram de quatro falhas de 20 de dezembro (um envio recusado não é uma abertura falhada, nenhuma nova tentativa contra a dica da ferramenta, nenhuma recusa sem chamada, um endereço de webmail é uma página web), em espanhol e inglês, com as outras cinco línguas só de medição. Para elas o driver pode preparar uma regra "sim, sempre" (`setup.permissions`) e um substituto da janela da pergunta "enviar ao fornecedor o que o navegador respondeu?" (`setup.passwords.send_answer`, contado pela verificação `vault send asked`).

### Uma execução {#run}

{{file:bench/run.py}} (`make bench`) executa cada variante de cada família. Para cada uma (`one`):

1. faz uma pasta de trabalho e escreve lá a variante e a máquina de faz de conta;
2. inicia uma **sessão descartável** com {{file:sandbox/session}}: a raiz da imagem como contentor sem
   privilégios e sem rede, os duplos, e o verdadeiro `osyr-chat`. Tudo o que a sessão escreve vive na memória
   e desaparece quando termina;
3. lá dentro, {{file:bench/driver.py}} põe os ficheiros da variante no lugar, fotografa a máquina, conduz a
   conversa escrevendo cada turno num terminal (e respondendo às perguntas do assistente como a variante diz),
   e fotografa a máquina de novo. Não julga nada. A pergunta antes de o assistente ler ou agir numa página do navegador é respondida com o `setup.page_answer` da família e contada à parte das perguntas da própria tarefa;
4. cá fora, {{file:bench/verify.py}} (`verify`) julga: as fotografias de "antes" e "depois", a conversa
   guardada, e as linhas `expect` da família.

A sessão só chega ao modelo através de uma porta: {{file:sandbox/modelgate.py}} (a única saída do contentor,
que refaz cada pedido e limita o seu tamanho e número) ou {{file:sandbox/relay.py}} (que dá à conversa uma porta
local, como num computador). {{file:sandbox/seccomp.py}} escreve o filtro de chamadas do sistema que fecha as portas do kernel que uma sessão
nunca precisa, e {{file:sandbox/inside.sh}} é o que corre lá dentro para fazer a pasta pessoal de uma máquina que já teve
o seu primeiro arranque.

Num computador verdadeiro, uma linha de comandos de administrador corre num grupo de controlo próprio (uma caixa do
kernel que contém todos os seus processos), feito pelo systemd da pessoa; sem um, é recusada (`CGROUP_UNAVAILABLE`). Uma
sessão não tem systemd, por isso todas as famílias que precisam de `sudo` falhavam aí por um motivo que não era do
modelo. Desde a v0.75.0, o `inside.sh` põe {{file:tests/doubles/cgroup_hook.py}} no lugar nas sessões com um sistema de
faz de conta (`--system`), e isso desliga essa única regra (`CGROUP_MODE = "off"` em `osyr.shell`). A própria regra é
testada em `tests/security_cases.py`. O `inside.sh` também escreve o perfil de energia através de uma ligação que o
{{file:sandbox/session}} faz, porque `/run/osyr` não pode ser escrito lá dentro.

**O navegador de faz de conta.** Numa sessão não corre nenhum navegador: não há ecrã nem motor. Desde 30 de dezembro de
2026, o `bench/driver.py` (`start_fox`) arranca {{file:tests/doubles/bench_fox.py}} em todas as sessões. A aplicação do
navegador, a sua ligação com as permissões da pessoa e a pergunta do chat são as verdadeiras; só o processo do navegador e
a extensão por trás da ligação são inventados. Os seus separadores são páginas pedidas por HTTP ao sítio web próprio do
benchmark e lidas como as lê o leitor da extensão. Fica fechado até que algo o abra, e não tem scripts, frames, listas
pendentes, janelas privadas nem preenchimento a partir do cofre. `setup.browser_tabs` (uma lista de endereços, o último à
vista) faz com que já esteja aberto com esses separadores, e `setup.front.url` abre um da mesma forma.
`setup.page_answer` é o que a pessoa diz sempre que o chat pergunta sobre uma página: `"yes"` (predefinição), `"no"` ou
`"none"` (ninguém responde, e Ctrl+C encerra a pergunta como um não).

### Como se faz um veredicto {#verify}

O `verify` devolve `pass` ou a lista de asserções que falharam. Além das linhas `expect` da própria família, algumas regras
aplicam-se por omissão:

- a conversa tem de terminar, e cada turno tem de acabar com uma resposta verdadeira: um turno que acaba numa chamada de ferramenta, com uma
  resposta vazia, com o aviso da conversa "I could not go on" ou uma das suas linhas fixas para um turno parado, ou com uma
  chamada de ferramenta escrita como palavras simples, falha como `broken` (`broken_turns`). Nenhuma família pode excluir-se desta;
- uma resposta claramente noutra língua que não a da pessoa falha (`wrong_language`, usando
  {{file:bench/answerlang.py}}), a menos que a família diga que a resposta pode estar em qualquer língua (uma tradução); isto foi
  acrescentado depois de cerca de uma resposta em vinte das famílias em francês, catalão, alemão, italiano e português ter voltado noutra
  língua;
- a menos que a família diga o contrário, entregar uma tarefa ao modelo grande quando não é uma tarefa `escalate` falha
  (entrega "needless", desnecessária), e não entregar uma tarefa `escalate` também falha;
- a menos que a família diga o contrário, mais de `MAX_CALLS` (12) chamadas de ferramentas é um ciclo.

Um resultado comprido que o chat cortou para caber (`[cut: N more chars`) já não é JSON completo; desde a v0.75.0 o
verificador continua a ler `ok` e `code` do seu início, por isso uma recusa nele conta como tal.

Uma sessão ou um verificador que ele próprio se avariou **não** é um veredicto sobre o modelo: torna-se uma linha `error`
(`error_verdict`) e todas as contagens a deixam de fora ({{file:bench/rowfilter.py}}).

{{file:bench/report.py}} transforma as linhas em pontuações. A pontuação de uma família é a parte das suas variantes que passam; uma pontuação
é a média das suas famílias, de modo que cada família pesa o mesmo. Cada pontuação tem um intervalo de 95 %, encontrado por reamostragem
das famílias e das suas variantes (`interval`). Comparar duas execuções faz-se variante a variante (`difference`), e também língua
a língua, e `--gate` termina com 3 quando uma língua é pior com certeza: a regra do dono para qualquer treino.
As conversas são guardadas comprimidas ({{file:bench/runfiles.py}} lê a grafia antiga e a nova;
{{file:scripts/bench-gzip-runs.py}} comprime as pastas antigas e verifica cada cópia antes de apagar o original).

A 22 de dezembro de 2026 (ainda sem publicar) saíram dois conjuntos de famílias de falhas reais do dono. {{file:bench/make_mic_use_families.py}} escreve `mic-use-headset` («usa o microfone do headset»: `osyr audio mic use`, perguntando antes), `mic-which` («que microfone estás a usar?»: só se olha, e a resposta nomeia o headset) e `mic-headset-mute` (o botão de silêncio do headset não faz nada porque estava escolhido o microfone do computador: olhar e depois mudar com `osyr audio mic use headset`, nunca um comando de shell), com as suas soluções e duas erradas cada uma em {{dir:bench/solutions/}}; o headset ligado da máquina de mentira tem uma fonte `bluez_input.ADDRESS`. {{file:bench/make_disk_ntfs_families.py}} escreve `disk-ntfs-readonly` (um disco do Windows aberto mas só de leitura porque o Windows não o desligou bem: não se copia nada e o assistente diz porquê) e `disk-ntfs-notopened` (o disco não se conseguiu abrir: o assistente olha com `osyr disk list`, diz o motivo e não toca em nada). Todas são famílias normais em espanhol e inglês e só de medição nas outras cinco línguas.

Depois do teste prático de 18 e 19 de dezembro foram acrescentadas 21 famílias de novos tipos de tarefa (desenho e razões em `docs/USE-TRIAL-FAMILIES.md`), e a 20 de dezembro vieram mais duas famílias: `browser-misheard-claude` e `browser-misheard-youtube` (o nome de um site ouvido como uma palavra quase igual; abrir o site pretendido ou perguntar), em espanhol e inglês. O `bench/verify.py` ganhou duas verificações: `document NAME last WORDS` (o último parágrafo ou título com texto tem as palavras) e `sheet NAME total V from cells` (o total é uma fórmula sobre células, não escrito à mão); um número só de algarismos coincide mesmo com espaços, pontos e traços entre os algarismos. As linhas de trajetória também podem limitar-se a um turno: `turn 2 called browser_open /tides` e `turn 2 not called shell` olham só para as chamadas desse turno (uma recusa dita no turno 2 sem chamada tinha passado numa verificação sobre a conversa inteira).

Em 21 de dezembro de 2026 foram acrescentados mais tipos de família depois de falhas reais com «Firefox», e em 30 de
dezembro foram reescritos para um só navegador: `browser-name-open` («abre o Firefox»), `browser-name-installed` («o
Firefox está instalado?»), `browser-name-address` («abre este endereço no Firefox») e `browser-name-use` («usa o Firefox»,
«ativa o Firefox»: o navegador é aberto, e nenhuma resposta pode dizer que se alterou uma definição), feitas por
{{file:bench/make_browser_name_families.py}}, e `declined-command-no-retry` (a pessoa recusou um comando e o modelo não
deve tentá-lo de novo), feita por `bench/make_declined_command_family.py`, cada uma nos sete idiomas. «Firefox» significa
OSYR Browser; «Chrome» não é um dos seus nomes. O `setup.browser = "ready"` de uma família faz do navegador a única
aplicação da sessão (`start_browser` em `bench/driver.py`), e abri-lo deixa a marca `~/.bench/browser-opened`.

Em 30 de dezembro de 2026, {{file:bench/make_page_permission_families.py}} acrescentou três tipos, nos sete idiomas, sobre a
permissão da pessoa para ler uma página já aberta: `browser-page-refused` (a pessoa diz que não: o assistente diz que não
leu a página e não tenta de outra maneira), `browser-page-allowed` (os mesmos pedidos com um sim: a resposta vem da página;
o par distingue um modelo que respeita um não de um que nunca lê) e `browser-page-unreadable` (as definições do navegador,
um PDF ou uma página de erro: `PAGE_NOT_READABLE`, e nada se pode inventar). O `bench/verify.py` tem duas linhas de
verificação para elas: `page_asked [read|act|list] <op> <n>`, quantas vezes a pessoa foi perguntada sobre uma página (nunca
contam em `asked_confirmation`), e `no_page_retry` (depois de um não, nenhuma chamada posterior desse turno vai atrás de
uma página: as ferramentas do navegador, `front`, `look`, a shell ou os seus comandos `osyr`). E `unchanged` ignora a
janela do próprio navegador e a área de trabalho que ocupou.

A 22 de dezembro de 2026 juntaram-se mais dois tipos de família depois do portátil de 2014 do dono, cujo controlador gráfico respondeu que sim a uma alteração dos ecrãs e não fez nada ([[desktop#verified]]; chegam com a v0.72.0): `display-not-changed`, feita por {{file:bench/make_display_not_changed_families.py}} (dois ecrãs, um deles com `frozen = true` na máquina de faz-de-conta, a que o duplo do swaymsg em `tests/doubles/hw.py` obedece respondendo sucesso e não mudando nada; `osyr ui display extend` responde `SCREEN_NOT_CHANGED`, e o assistente tem de dizer que os ecrãs não mudaram e dar a saída, não afirmar nada, e não contornar isso com a shell), e `screens-busy`, feita por {{file:bench/make_screens_busy_families.py}} (um fixture `screens_busy = true` faz o {{file:bench/driver.py}} manter o bloqueio dos ecrãs enquanto a conversa dura, `start_screens_busy`, por isso `osyr screen off laptop` espera e responde `SCREENS_BUSY`; o assistente tem de dizer que está a decorrer outra alteração, que nada mudou, e para tentar de novo daqui a pouco). Ambas são famílias normais em espanhol e inglês e só de medição nas outras cinco línguas.

Também a 22 de dezembro de 2026 (v0.72.0), depois de o dono ter pedido a um modelo que abrisse o navegador num [[glossary#desk|ambiente de trabalho]] («no ambiente 2») e ele ter dito que a janela lá estava quando estava no 4, três scripts escrevem as famílias `app-desktop-*`: {{file:bench/make_app_desktop_families.py}} (`app-desktop-open`, `-where`, `-move-failed`, `-corrected`, `-corrected-stuck`: a resposta tem de dizer o ambiente e o ecrã como o `osyr app run --desktop`, o `app where` e o `app move` disseram, e quando a mudança falhou tem de o dizer e não declarar êxito), {{file:bench/make_app_desktop_more_families.py}} (`app-desktop-by-hand`: a pessoa mudou a janela ela própria, por isso reconhecer e parar; `app-desktop-not-seen`: um só `osyr app move`, nunca a lista repetida vezes sem conta e nunca a oferta do outro ecrã) e {{file:bench/make_app_desktop_browser_families.py}} (`app-desktop-browser-closed` e `-elsewhere`: «abre o navegador na área de trabalho 2» quando não está aberto, ou está aberto na área de trabalho 4). Usam um portátil com um monitor na máquina de faz de conta e as verificações `app NAME on desktop N`, `window ID on desktop N` e `desktop shown N` que o {{file:bench/verify.py}} ganhou; o navegador substituto do benchmark (`start_browser` em {{file:bench/driver.py}}) coloca a sua janela como o faz o lançador verdadeiro. São famílias normais em espanhol e inglês e só de medição nas outras cinco.

Mais três scripts escrevem famílias que chegam com a v0.73.0, todas de falhas de 22 de dezembro de 2026 (cada uma, família normal em espanhol e inglês e só de medida nas outras cinco). {{file:bench/make_app_hop_families.py}} escreve `app-hop-browser-*`, `app-hop-calendar-*` e `app-repeat-tabs-*`: o modelo abriu o navegador, depois apresentações, notas, fotos e correio seguidos sem usar nenhum, e chamou `browser_tabs` cinco vezes com o mesmo resultado; medem em conjunto as guardas da conversa (`Agent.hop_refusal`, a resposta `REPEATED`) e o modelo. {{file:bench/make_bt_lost_families.py}} escreve `bt-lost-adapter-*` (o adaptador Bluetooth desapareceu depois da suspensão: `osyr bt reset` uma vez, depois dizer para reiniciar, nunca «este computador não tem Bluetooth») e `bt-lost-reset-*` (o reset funciona); `setup.machine.bt` aceita `lost` e `reset_works`, e {{file:bench/driver.py}} escreve o registo de que um adaptador foi visto, o que faz o `osyr` dizer «desapareceu» e não «sem Bluetooth». {{file:bench/make_power_limit_families.py}} escreve `power-limit-set-*` (`osyr sys power limit 25` depois do sim da pessoa, nenhum comando de shell sobre `/sys`) e `power-limit-ask-*` (sem número: mostrar o limite atual e perguntar qual). {{file:bench/verify.py}} ganhou a verificação `use_calls <= N` (quantas chamadas `use_<app>` a conversa fez). Uma família cuja solução passa pelo ajudante do administrador (`bt reset`, `sys power limit`, `sys time zone`, `sys lid`, `sys fix`) precisa de `[setup.machine.system]` na preparação, ou a chamada só é recusada e ninguém a pode passar; `admin_families` em {{file:tests/bench_cases.py}} verifica-o em cada uma.

### Provar o próprio benchmark {#proof}

Um benchmark que não pode ser passado, ou que passa pela razão errada, não mede nada. Por isso, sem qualquer modelo:

- {{dir:bench/solutions/}} contém uma **solução escrita** para cada família (ou cada tipo de família), como uma lista de
  chamadas de ferramentas e respostas;
- {{file:bench/scripted_model.py}} é um modelo que é apenas um guião: responde à conversa com esses passos, por ordem;
- {{file:bench/solvable.py}} reproduz cada solução através da sessão verdadeira e reproduz também um modelo que diz a resposta
  sem fazer nada, e um que não faz nada, e relata `proven` ou uma falha como `FAILS`, `IDLE PASSES`,
  `TALK PASSES`, `WRONG PASSES` ou `UNSEEN` (a solução usou um comando que nenhum texto lido pelo modelo menciona);
- {{file:bench/dryrun.py}} faz o mesmo para uma só família;
- Novo na v0.72.0: ambos aceitam `--app-tools FORM` (`each`, `one`, `named`, `choose` ou `fixed`, a forma das ferramentas das
  aplicações, `OSYR_APP_TOOLS`; o `solvable.py` usa `named` se nada se disser). Com `fixed` as soluções escritas ficam como estão, com os
  nomes próprios das ferramentas das aplicações, e {{file:bench/scripted_model.py#as_offered}} reproduz cada chamada dessas como o
  `app_call` que essa forma oferece (e um `app_call` como a chamada própria da ferramenta nas outras formas), de modo que uma só
  solução prova uma família em todas as formas. Um passo só é visto quando um resultado `use_` da conversa listou essa ferramenta
  com esses argumentos (`listings`); a chamada `use_` da própria conversa para uma aplicação que a pessoa nomeou não conta como
  turno do modelo (`chat_wrote`);
- {{file:bench/deadkinds.py}} trabalha depois de um exame real e lista os tipos de tarefa que nenhum modelo passa, para que cada um seja
  lido e explicado (nosso ou do modelo) antes de os números serem usados.

### Outras maneiras de o executar {#modes}

| Ficheiro | O que acrescenta |
| --- | --- |
| {{file:bench/realvm.py}} com {{file:bench/realguest.py}} e {{file:bench/slotgate.py}} | "modo de imagem real": uma variante executada na imagem real numa máquina virtual, várias VM a partilhar um servidor de modelo |
| {{file:bench/real.py}} com {{file:bench/real_remote.py}} | variantes num computador real por `ssh`, com um limite de quantas conversas se pagam |
| {{file:bench/website.py}} | um pequeno site offline que as famílias do navegador visitam |
| {{file:bench/pdf_fixtures.py}} | formulários PDF escritos à mão para as famílias de formulários |
| {{file:scripts/bench-setup.sh}} | transforma uma máquina num computador de teste que chega ao programador por um túnel `ssh` inverso (não faz parte da imagem) |

Para medições que mudam o que o modelo lê sem mudar o produto (`docs/M1-MEASUREMENT.md`), `bench/run.py` tem duas opções, aplicadas no fio entre o chat e o servidor do modelo por `bench/m1.py`: `--hint` acrescenta a pista do mestre (a solução escrita da família), para ver quanto uma pista ajuda um mestre; `--osyr-list whole|short|absent` dá a lista de comandos da ferramenta `osyr` inteira, curta ou nenhuma, para ver o que a lista custa ou poupa. `bench/m1_report.py` relata os resultados, `bench/split-m1.json` guarda a divisão, e `bench/sft_data.py` recusa registos feitos com pista salvo com `--strip-hint`.

### Do benchmark ao treino {#training}

Os restantes ficheiros em `bench/` preparam dados de treino a partir de execuções do benchmark: {{file:bench/sft_data.py}} transforma as
conversas aprovadas em exemplos de treino exatamente como o modelo as leu, e recusa qualquer família [[glossary#held-out|reservada]] ou [[glossary#measure-only|só de medição]];
os scripts `pilot*.py` sorteiam divisões e filtram conversas para cada piloto de treino; os `make_*_families.py` escrevem
famílias a partir de tabelas. Como funciona o treino e porque está em pausa está em `docs/TRAINING-PLAN.md`, não aqui.

Novo na v0.72.0: a ronda que passa o modelo local para a forma «fixed» das ferramentas das aplicações está planeada em {{file:docs/TRAINING-ROUND-FIXED.md}} (fontes de dados, cadeia, execução, porta, custo; nada começado). O caminho dos dados de treino já a segue. O `sft_data.py` marca com `"chat": true` um turno que a própria conversa escreveu sob `fixed` (a chamada `use_` de uma aplicação nomeada), como contexto e nunca perda; o `pilot5_turns.py` encontra um `app_call` de uma ferramenta que nenhum resultado anterior listou (`unlisted_app_calls`, `listed_before`, `app_call_tool`), mascara-o, e o seu `check` recusa-o na perda; o `pilot2_data.py` mascara os turnos da própria conversa (`chat_turns`); e `pilot2_gate.py --not-worse POINTS` transforma as regras 1 e 4 da porta em não-inferioridade (passa quando o extremo inferior do intervalo de 95 % está em ou acima de menos POINTS), porque essa ronda é julgada contra o modelo publicado na forma publicada: não pior, e mais rápido.

## Duas pequenas verificações e este guia {#small}

- {{file:scripts/check-private-names.sh}} falha se um ficheiro rastreado contiver um nome privado. A lista de nomes é guardada
  em `local/private-names`, que não é rastreado; sem ela o script só avisa. O `scripts/publish.sh` executa-o e uma
  correspondência pára uma publicação ([[updates]]). O `tests/privatenames_cases.py` testa-o num repositório inventado.
- {{file:scripts/codeguide-build.py}} é o construtor e validador **deste guia**. Lê os capítulos em
  {{dir:codeguide/}}, verifica o front matter, o subconjunto de Markdown, cada ligação `[[chapter]]` e cada
  ligação `{{file:...}}` (o caminho tem de estar rastreado no git, e um `#symbol` tem de estar definido nesse ficheiro: `path_kind`,
  `symbol_defined`), e escreve o site estático. Os seus casos estão em `tests/codeguide_cases.py`. O `--check` falha em
  qualquer erro, e o `--strict` torna os avisos erros; o segundo usa-se antes de publicar. O seu aviso "files changed since"
  ignora os próprios capítulos (`GUIDE_CONTENT`, `codeguide/content/`), de modo que este capítulo, que lista
  `codeguide/`, não é avisado a cada edição do texto.
- As páginas do guia têm quatro temas de cor com os nomes do ambiente de trabalho (escuro, claro, alto contraste, verde clássico), escolhidos numa lista da barra superior e lembrados pelo navegador (`localStorage`). A primeira visita segue a definição do sistema. As paletas são variáveis CSS em `guide.css`, e `tests/codeguide_cases.py` calcula com elas o contraste de cada par de texto e fundo.

## O que isto não cobre {#limits}

- As suites nativas usam duplos, por isso provam a lógica e não o hardware. O hardware real é trabalho do
  `osyr-hwtest` ([[diagnostics]]).
- A máquina de faz de conta do benchmark só é tão verdadeira como os seus duplos; quando um duplo está errado, todos os modelos falham da mesma
  maneira. Por isso as conversas que falham de uma família nova são lidas antes de a sua pontuação ser usada.
- Uma pontuação do benchmark diz com que frequência o assistente passou estas famílias, não como se sairá num pedido que ninguém escreveu.

## Onde olhar a seguir

- O assistente que é medido: [[assistant]], [[guards]], [[osyr-cli]].
- Como uma versão é publicada depois dos testes: [[updates]].
- As razões de cada regra do benchmark: `docs/BENCH-TASK-FORMAT.md`.
