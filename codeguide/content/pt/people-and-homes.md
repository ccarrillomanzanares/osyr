---
id: people-and-homes
title: Pessoas, pastas pessoais cifradas e recuperação
short: Pessoas e pastas pessoais
summary: Como um computador serve várias pessoas: contas e administradores, uma pasta pessoal cifrada com a chave de cada pessoa, como o início de sessão a abre, a frase de recuperação e como as duas ranhuras do sistema guardam as mesmas pessoas.
commit: 4d608411
---

## Porque existe esta peça {#why}

Até à versão 0.60, o OSYR tinha uma conta, chamada `osyr`, e tudo estava escrito para ela. Uma família partilha muitas
vezes um computador, por isso, desde a v0.60.0, um OSYR instalado pode ter várias **pessoas**. Cada uma tem um nome, uma
palavra-passe e uma pasta pessoal que as outras não conseguem ler.

Duas ideias moldam o código:

- **Uma pasta pessoal só abre com a palavra-passe da sua pessoa.** Os ficheiros em `/home/<nome>` são cifrados com uma
  chave que só é guardada numa forma selada. A palavra-passe de início de sessão desfaz o selo. Mais ninguém tem uma
  cópia, nem sequer um administrador.
- **O assistente nunca gere pessoas.** Acrescentar uma pessoa, remover uma ou repor uma palavra-passe é feito por uma
  pessoa, num terminal, com a palavra-passe de um administrador. O assistente só pode listar quem usa o computador.

A pen USB não muda: continua a ter uma pessoa, `osyr`, uma pasta pessoal simples (não cifrada) e um início de sessão
automático. Várias pessoas precisam do OSYR instalado num disco ([[install-and-first-start]]).

## Pessoas e administradores {#roles}

Uma **pessoa** é uma conta Linux normal que é membro do grupo `osyr-people`, com um número de utilizador (uid) entre
1000 e 59999 e uma pasta pessoal com modo 0700 (só o dono pode entrar). Um **administrador** é uma pessoa que também
está no grupo `wheel`. Estas regras estão escritas uma só vez, em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py}} (`GROUP`, `ADMIN_GROUP`, `FIRST_UID`, `LAST_UID`), e
todos os outros programas as leem de lá. A função {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#people}}
lista as pessoas diretamente de `/etc/passwd` e `/etc/group`; nunca olha para dentro de uma pasta pessoal. O número
fixo do grupo está em {{file:board/osyr/users.txt}}.

Só um administrador pode acrescentar ou remover pessoas, atualizar o sistema e mudar os modelos. Há sempre pelo menos um
administrador: remover ou despromover o último é recusado.

O comando para tudo isto é `osyr people`, em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py}}:

| Comando | Quem | O que faz |
| --- | --- | --- |
| `osyr people list` | todos, o assistente também | nomes e quem administra; nada mais |
| `osyr people add NAME [--admin]` | um administrador, num terminal | uma pessoa nova com uma pasta pessoal cifrada |
| `osyr people remove NAME` | um administrador | pergunta de cada vez: pôr a pasta pessoal cifrada de lado, ou apagá-la |
| `osyr people admin NAME on\|off` | um administrador | torna uma pessoa administradora ou não |
| `osyr people password NAME` | um administrador | uma reposição para quem perdeu a palavra-passe e a frase (os ficheiros antigos ficam trancados) |
| `osyr people recovery` | a pessoa | uma nova frase de recuperação para si mesma |

### Duas metades: a frente e o auxiliar de root {#root-helper}

O próprio `osyr people` corre como a pessoa que o escreveu. Para cada alteração arranca o auxiliar de root
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} através de `sudo`, e o `sudo` pede a palavra-passe
**própria** do administrador (não há, de propósito, nenhuma regra que a dispense). O código do auxiliar vive no mesmo
ficheiro, `people.py` (`root_main`, `root_add`, `root_remove`...), por isso o instalador e o comando executam
exatamente os mesmos passos.

:::why
Um auxiliar de root chamado com `sudo` mantém pequena e verificada a parte perigosa: é o único código que executa
`useradd` e `userdel`, verifica cada nome com
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}} (minúsculas, não um nome de sistema,
sem começar por ponto), e os segredos só chegam a outros programas na sua entrada padrão, nunca numa linha de comandos
onde outros programas os podiam ver. O auxiliar também se torna "não despejável" (`undumpable` em `osyr-people-root`),
para que nenhum outro programa possa ler a sua memória enquanto lá está uma palavra-passe.
:::

O assistente não consegue chegar a nada disto. O `osyr-chat` recusa todos os comandos `osyr people` exceto `list` antes
de os executar (procure `words[:1] == ["people"]` em {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat}}) e diz ao
modelo para dar à pessoa o comando a escrever. Veja [[guards]] para a regra geral.

## Duas camadas de cifra {#two-layers}

Um disco instalado com cifra tem dois cadeados, um dentro do outro:

1. **O volume `/home`** ([[glossary#luks|LUKS2]], feito pelo `osyr-install`). Todos os que arrancam o computador
   escrevem a sua frase-chave de arranque. Protege o que pertence à máquina: chaves wifi, emparelhamentos Bluetooth, o
   journal do sistema, os prompts guardados do modelo (só num computador com uma pessoa, com o nome do número dessa pessoa: `prefix-u<uid>-...` e, na v0.72.0, `head-u<uid>-...`; veja `slot_file_ok` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#slot_file_ok}} e [[model-server#saved-prompts]]) e as chaves seladas das pessoas. É o cadeado da casa, não de uma
   pessoa.
2. **A pasta pessoal de cada pessoa**, `/home/<nome>`. É uma pasta cifrada pelo próprio kernel Linux
   (*[[glossary#fscrypt|fscrypt]]*, política versão 2: AES-256-XTS para o conteúdo, AES-256-CTS para os nomes dos
   ficheiros) com a sua própria chave aleatória de 64 bytes. Sem essa chave, os ficheiros e até os seus nomes são
   ilegíveis, para outra pessoa, para um administrador enquanto a pessoa não tem sessão iniciada, ou para alguém que
   tenha a [[glossary#start-up-passphrase|frase-chave de arranque]] e arranque outro sistema.

Este capítulo trata da segunda camada. A primeira está em [[install-and-first-start]].

## O ficheiro de chave {#key-file}

A chave da pasta pessoal nunca é guardada tal como é. Fica num **ficheiro de chave**, um por pessoa, em
`/home/.osyr-state/homekeys/` (pasta do root, modo 0700; ficheiros 0600). Essa pasta está no volume `/home` cifrado,
por isso as duas ranhuras do sistema veem os mesmos [[glossary#key-file|ficheiros de chave]] ([[boot-and-slots]]).

Um ficheiro de chave é um pequeno documento JSON (`validate_keyfile` em `multiuser.py` verifica a sua forma exata).
Contém o uid, o nome e a pasta pessoal da pessoa, um id aleatório da pasta (que é também o nome do ficheiro), o
identificador da chave no kernel (`key_id`) e uma lista de **protetores**. Um [[glossary#protector|protetor]] é a chave
da pasta pessoal selada com um segredo:

- um protetor `password`, selado com a palavra-passe de início de sessão;
- um protetor `recovery`, selado com a [[glossary#recovery-phrase|frase de recuperação]] da pessoa.

Para selar, o auxiliar transforma o segredo numa chave de embrulho de 32 bytes com **argon2id** (uma função
deliberadamente lenta, para que adivinhar palavras-passe fora de linha custe tempo e memória) e depois cifra a chave da
pasta pessoal com **ChaCha20-Poly1305**. Os parâmetros são constantes em `multiuser.py`: `KDF_T = 2`,
`KDF_M_KIB = 327680` (320 MiB de memória), `KDF_P = 1`, medidos em cerca de 2 segundos por tentativa no portátil de
teste mais lento. Um ficheiro de chave abaixo dos mínimos de `FLOORS` é recusado por demasiado fraco
(`PARAMS_TOO_WEAK`).

Cada selo também autentica uma etiqueta, construída por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#aad}}
a partir da versão, uid, nome, id da pasta, id da chave, tipo e parâmetros do [[glossary#argon2id|argon2id]]. Um
protetor copiado para o ficheiro de outra pessoa, transformado noutro tipo ou com parâmetros mais fracos, não abre.

:::note
Escrever um ficheiro de chave é atómico (`write_keyfile` em `homekey.py`): um ficheiro temporário, `fsync`, renomear e
depois `fsync` da pasta, tudo sob um bloqueio (`flock` em `homekeys/.lock`). Um corte de energia deixa o ficheiro antigo
ou o novo, nunca metade de cada.
:::

## osyr-homekey: o único programa que toca nas chaves {#helper}

Todo o trabalho com chaves é feito por um programa de root, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}},
cujo código é {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}. Os seus comandos estão listados no
próprio cabeçalho: `create`, `open`, `check`, `close`, `lock`, `sweep`, `passwd`, `recover`, `recovery`, `reset` e
`status`.

As suas regras, do topo de `homekey.py`:

- protege-se a si próprio primeiro (`harden()`: sem core dump, não despejável), antes de ler qualquer segredo;
- os segredos vêm só na entrada padrão, um por linha, e uma frase de recuperação nova sai só no descritor de ficheiro
  3; são mantidos em buffers `bytearray` e apagados depois de usados;
- a chave vai para o kernel por uma chamada `ioctl` deste mesmo processo (`Kernel.add_key`), por isso nenhum outro
  programa a vê;
- a pessoa para quem trabalha vem do ambiente do [[glossary#pam|PAM]] (`PAM_USER`) ou, através de `sudo`, de
  `SUDO_UID`, nunca de um nome numa linha de comandos para esses comandos;
- responde com uma linha JSON, `{"ok": ..., "code": ...}`, como faz o comando `osyr` ([[osyr-cli]]).

Tudo o que toca no sistema passa por uma classe, `System`, para que os testes possam substituir o kernel e os
programas por substitutos (`tests/doubles/fscrypt_fake.py`) e executar tudo sem root.

### Fazer uma pasta pessoal {#create}

`osyr people add` pede a palavra-passe nova duas vezes e verifica-a (`password_problem` em `people.py`: pelo menos 12
caracteres, não o nome de utilizador, nem uma palavra-passe comum ou de fábrica, a regra em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}). Depois `create_account`:

1. executa `useradd -M` (ainda sem pasta pessoal) com um número de utilizador nunca dado antes (`next_uid`) e os
   grupos `osyr-people` e, para um administrador, `wheel`. A conta ainda não pode iniciar sessão;
2. chama `osyr-homekey create`, cujo `make_home` faz a pasta vazia, cria uma chave aleatória, acrescenta-a ao kernel,
   define a política de cifra na pasta vazia, escreve o ficheiro de chave com os dois protetores, copia `/etc/skel`
   para a pasta pessoal **enquanto a chave está carregada**, retira a chave outra vez e só então dá a pasta à pessoa (nenhum processo desse uid consegue entrar enquanto a chave está carregada) e define a palavra-passe com `chpasswd` (na sua entrada padrão). `osyr people add` chama-o como
   `osyr-homekey create NAME --must-change` (`create_account(..., must_change=True)` em `_add`), por isso o ficheiro
   de chave fica marcado `must_change`: a palavra-passe é do administrador, não da pessoa (veja "Palavras-passe"
   abaixo). A primeira pessoa do instalador escreveu a sua própria palavra-passe, por isso o instalador deixa a marca
   desligada;
3. define a palavra-passe mais uma vez com `chpasswd` e limpa todos os campos de envelhecimento da palavra-passe com
   `chage`, porque uma mudança forçada no OSYR é sempre apenas o `must_change` do ficheiro de chave, nunca a caducidade
   do ficheiro shadow.

A frase de recuperação é mostrada uma só vez no terminal (14 grupos de 4 caracteres, `phrase_of` em `multiuser.py`), e
o administrador tem de escrever de volta dois dos seus grupos (`confirm_phrase`). Se isso falhar, tudo é desfeito
(`undo_create`): nunca fica uma conta sem uma pasta pessoal que funcione e uma frase anotada. Em `add` e numa
reposição, `confirm_phrase(..., temporary=True)` diz que a frase é **temporária**: o administrador dá-a à pessoa com a
palavra-passe, e ambas deixam de abrir a pasta pessoal no primeiro início de sessão da pessoa, que faz uma frase
própria (veja "Palavras-passe" abaixo).

## Abrir a pasta pessoal no início de sessão {#login-open}

Os programas de início de sessão (o ecrã gráfico de início de sessão e o `login` de texto) usam o PAM, a biblioteca
padrão do Linux que executa uma lista de verificações, a *pilha*, escrita em `/etc/pam.d/greetd` e `/etc/pam.d/login`.
O OSYR acrescenta o seu próprio pequeno módulo PAM, `pam_osyr_home.so`, escrito em C em
{{file:package/osyr-pam-home/src/pam_osyr_home.c}}. Não tem criptografia: só guarda a palavra-passe por um momento e
executa o `osyr-homekey`.

| Passo PAM | Linha | O que acontece |
| --- | --- | --- |
| `auth` | `pam_osyr_home.so stash` | depois de a palavra-passe ser aceite, uma cópia é mantida em memória (`pam_sm_authenticate`) |
| `account` | `pam_osyr_home.so check` | `osyr-homekey check`: o ficheiro de chave está lá e é válido? Um ficheiro de chave em falta, danificado ou fraco de mais deixa passar o início de sessão: a sessão abre então trancada e di-lo |
| `session` | `pam_osyr_home.so open` | `osyr-homekey open` recebe a palavra-passe na sua entrada padrão; a cópia é apagada |
| fim da sessão | (a mesma linha) | `osyr-homekey close`: se era a última sessão da pessoa, termina os programas dela e retira a chave ([[people-and-homes#sweep]]) |

`cmd_open` em `homekey.py` verifica a conta outra vez (não bloqueada nem caducada em `/etc/shadow`), desfaz o selo da
chave com a palavra-passe, verifica que o identificador da chave é o do ficheiro de chave **e** o que a própria
política da pasta pessoal nomeia (`give_key`), e só então a dá ao kernel. A sequência inteira, passo a passo, é a
viagem [[when-you-log-in]].

Se a pasta pessoal não puder ser aberta (um ficheiro de chave em falta, uma discordância), o início de sessão continua
a ter êxito, mas o módulo põe `OSYR_HOME_LOCKED=1` no ambiente da sessão. O `osyr-session` mostra então "your home
could not be opened" (a sua pasta pessoal não pôde ser aberta) e oferece-se para terminar a sessão, e nunca executa
nada da pasta pessoal trancada ([[login-and-session]]).

:::why
A pasta pessoal abre no passo `session`, não em `auth`, por isso só abre para um início de sessão que o PAM aceitou por
completo: as verificações da conta (`account`) vêm primeiro. Fazê-lo por esta ordem quer dizer que nada tem de ser
reparado depois. E o próprio módulo fica pequeno e sem criptografia; todo o código delicado está num auxiliar Python
com testes nativos.
:::

### Voltar a trancar as pastas pessoais {#sweep}

`close` corre quando uma sessão termina, chamado pelo módulo PAM dentro do programa de início de sessão que está a
terminar, e tranca o home logo ali, a não ser que a pessoa tenha outra sessão aberta.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.live_sessions}} decide isso a partir dos ficheiros
do logind em `/run/systemd/sessions`. Três tipos de sessão não contam:

- uma que o logind já marque como estando a fechar;
- a sessão do gestor de serviços da própria pessoa (`systemd --user`; as classes em `NOT_THE_PERSON`), que fica
  «active» cerca de 10 segundos depois do último fim de sessão;
- para o `close`, a própria sessão que está a ser fechada. O ficheiro do logind continua a dizer «active» até o
  programa de início de sessão terminar, por isso o `close` reconhece-a pelo seu líder: o processo que chamou o
  auxiliar.

Qualquer outra classe de sessão, incluindo uma desconhecida, mantém o home aberto. Até à v0.74.0 as duas últimas
contavam, por isso o `close` deixava o home aberto e só a limpeza do minuto seguinte o trancava.

Como segunda linha de defesa, `osyr-homekey sweep` retira a chave de cada pessoa que **não** tem sessão no logind. Corre
todos os minutos ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-homekey-sweep.timer}}), e o `osyr-getty`
executa-o de cada vez que o ecrã de início de sessão aparece.

Antes de uma chave ser retirada, os programas que restam da pessoa são terminados, porque o kernel não pode esquecer
por completo uma chave enquanto há ficheiros abertos com ela.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.kill_uid}} fá-lo em dois passos (novo na v0.75.0):
primeiro SIGTERM, o sinal que pede a um programa que termine, depois, ao fim de no máximo 5 segundos (`KILL_GRACE`, um
só limite para toda a execução, por muitas pessoas que uma limpeza tranque), SIGKILL para o que sobrar. Avança assim
que todos tiverem terminado. Se a pessoa voltar a iniciar sessão durante essa espera, o `close` e o `sweep` não matam
mais nada e deixam o home aberto. Quando a chave ainda está em uso depois disso, o `lock_key` espera 2 segundos e tenta
mais uma vez, desta vez logo com SIGKILL; se também isso falhar, a resposta é `BUSY` e a limpeza seguinte volta a tentar.

:::why
O `close` não pede ao logind que termine as sessões da pessoa (`loginctl terminate-user`): o auxiliar e o programa de
início de sessão correm dentro da sessão que está a ser fechada, e o systemd terminava-os com ela antes de a chave ser
retirada. Só os comandos `lock` e `reset`, que são executados de fora, pedem primeiro ao logind, e dão-lhe no máximo 10
segundos (`LOGINCTL_WAIT`).
:::

Em cada arranque, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-linger-clear.service}} retira qualquer
definição "linger" de uma pessoa (o linger manteria os programas dela a correr depois de terminar a sessão, e por isso
a sua pasta pessoal aberta).

## Palavras-passe {#passwords}

A palavra-passe de uma pessoa é agora também a chave dos seus ficheiros. Por isso só pode mudar através do
`osyr-homekey`, que mantém o ficheiro de chave e a conta em passo:

- `passwd` é o pequeno programa do próprio OSYR ({{file:board/osyr/rootfs-overlay/usr/bin/passwd}}), não o habitual
  setuid. Chama `sudo osyr-homekey passwd`; a regra em {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-homekey}}
  deixa cada pessoa executar exatamente isso sem palavra-passe (e `recovery` e `status`, também só para si própria), e
  o auxiliar verifica ele próprio a palavra-passe antiga.
- As pilhas PAM negam qualquer outra forma de mudar a palavra-passe de uma pessoa (`pam_deny.so` para os membros de
  `osyr-people`).
- `change_password` acrescenta primeiro o novo protetor, depois executa `chpasswd`, depois larga o protetor antigo. Uma
  falha entre quaisquer dois passos deixa uma palavra-passe que ainda abre a pasta pessoal; o início de sessão seguinte
  arruma (`heal`).
- As palavras-passe antigas erradas são contadas por pessoa e por comando (`tries_allowed`): 5 em 15 minutos, depois
  uma tentativa por minuto (`TRIES_FREE`, `TRIES_WINDOW`, `TRIES_SLOW_EVERY` em `multiuser.py`).

### O primeiro início de sessão depois de um administrador escolher a palavra-passe {#must-change}

Quando um administrador escolhe a palavra-passe de uma pessoa, o ficheiro de chave leva `must_change`: para uma pessoa
acrescentada com `osyr people add`, e depois de uma reposição com `osyr people password` (`cmd_reset` faz a pasta
pessoal nova com `must_change=True`). O administrador viu então tanto a palavra-passe como a frase de recuperação, por
isso, no início de sessão seguinte, a pessoa recebe ambas as suas, antes de o ambiente de trabalho arrancar
(`forced_change_main` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}}; numa consola de texto os
mesmos passos, veja [[login-and-session]]). `cmd_passwd` em `homekey.py`, enquanto `must_change` está definido:

1. recusa a mesma palavra-passe outra vez (`SAME_PASSWORD`, comparada com `hmac.compare_digest`; nada muda);
2. faz um novo segredo de recuperação (`new_phrase_secret`) e sela-o **antes** de qualquer coisa ser escrita;
3. chama `change_password` com esse segredo: a sua última escrita do ficheiro de chave larga o protetor antigo da
   palavra-passe, põe o novo protetor de recuperação no lugar do antigo **e** limpa `must_change`, tudo numa só escrita
   atómica. Assim nunca há uma marca limpa com a frase do administrador ainda em vigor;
4. dá a frase nova uma só vez: no descritor de ficheiro 3 ou, através de `sudo` (que fecha o descritor 3), como
   `"phrase"` na sua resposta JSON.

Quem chamou mostra então a frase e pede dois grupos de volta (`own_phrase_step` em `people.py`, com
`show_new_phrase`: até cinco voltas). Antes de chamar o auxiliar, quem chama escreve um ficheiro de lembrete na própria
pasta pessoal da pessoa, `~/.local/state/osyr/phrase-due` (`PHRASE_DUE`, `mark_phrase_due`), e só o remove quando a
frase foi escrita de volta (`phrase_done`). Se a frase nunca foi vista (um corte de energia, Ctrl+D), o início de
sessão seguinte encontra o lembrete e faz outra com `osyr-homekey recovery` (`phrase_due_main` em `login.py`); isto
nunca termina a sessão. O lembrete é só um lembrete, não um bloqueio: a frase do administrador já deixou de funcionar no
passo 3. O que muda são os protetores que envolvem a chave do home, não a própria chave (veja
[[people-and-homes#limits]]).

A mesma primeira mudança também pode acontecer em `passwd` (pergunta ao `osyr-homekey status` se `must_change` está
definido, `first_change`; só conta a linha da própria pessoa que chama, porque o `status` de um administrador lista toda a gente) e no `osyr-firstboot` ([[install-and-first-start]]). A primeira pessoa do instalador
escolheu a sua própria palavra-passe, por isso não lhe é pedido outra vez.

## Recuperação {#recovery}

- **Palavra-passe esquecida, frase à mão.** A última escolha do ecrã de início de sessão, "Forgot your password?"
  (Esqueceu-se da palavra-passe?), termina o ecrã e o `osyr-getty` executa uma consola de texto (`recover_console` em
  `login.py`). Pede o nome, a frase e uma palavra-passe nova, e `osyr-homekey recover` (`cmd_recover`) desfaz o selo da
  chave com a frase e muda a palavra-passe como acima, mas mantém o `must_change` como estava (`clear=False`): a frase
  usada pode ser a que um administrador viu, por isso a mudança do primeiro início de sessão ainda vem. O seu serviço
  PAM, {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, é estreito de propósito: não autentica ninguém e só
  pergunta se a conta pode ser recuperada. Veja [[when-you-forget-your-password]].
- **Uma frase nova.** `osyr people recovery` pede a sua palavra-passe e substitui o seu protetor de recuperação
  (`cmd_recovery`): a frase antiga deixa de funcionar. Depois de escrita de volta, também remove um lembrete
  `phrase-due`.
- **Nem palavra-passe nem frase.** Um administrador executa `osyr people password NAME`. `cmd_reset` move a pasta
  pessoal antiga **e o seu ficheiro de chave juntos** para `/home/.osyr-removed/<nome>-<data>-<hora>` (ainda se pode
  abrir se a frase aparecer) e faz uma pasta pessoal nova e vazia. Não há cópia de administrador da chave de ninguém:
  isso anularia o objetivo.

`osyr people remove` pergunta de cada vez se se guarda a pasta pessoal: as pastas guardadas vão para a mesma pasta
`/home/.osyr-removed/` com o seu ficheiro de chave ao lado (`_remove_files` em `people.py`).

## As duas ranhuras do sistema conhecem as mesmas pessoas {#both-slots}

O OSYR tem duas ranhuras de sistema, A e B ([[boot-and-slots]]). As contas (`/etc/passwd`, `/etc/shadow`, `/etc/group`,
`/etc/subuid`, `/etc/subgid`) vivem dentro de cada ranhura, mas as pastas pessoais e os ficheiros de chave são
partilhados. Se uma pessoa fosse acrescentada em A e o computador arrancasse depois B, B não a conheceria, ou ainda
aceitaria uma palavra-passe antiga.

Por isso cada alteração de contas é **escrita antes de ser feita** (`accounts_changing` em `people.py`, uma nota em
`/home/.osyr-accounts/pending`) e depois levada para a outra ranhura (`accounts_carry`). Se a energia falhar entretanto,
o arranque seguinte encontra a nota: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}
executa `osyr update image accounts` antes de qualquer início de sessão e junta as contas (`merge_accounts` em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py}}). As regras da fusão (quem fica com a administração
quando ambos os lados mudaram, que palavra-passe ganha) são longas e precisas; estão em `docs/MULTIUSER-PLAN.md`, secção
2.3.5, e em [[updates]].

## O que isto protege, e o que não protege {#limits}

Os ficheiros de uma pessoa estão a salvo de quem tiver o computador enquanto essa pessoa **não tem sessão iniciada**,
com ou sem a frase-chave de arranque. **Não** estão a salvo de um administrador enquanto a pessoa tem sessão iniciada
(o root pode ler uma pasta pessoal aberta), nem de um administrador que altere o sistema para capturar a palavra-passe
no início de sessão seguinte. A suspensão mantém as chaves na memória. Até uma pessoa acrescentada ou reposta por um
administrador ter iniciado sessão uma vez, a palavra-passe e a frase que o administrador viu ainda abrem essa pasta
pessoal. A primeira mudança substitui a palavra-passe e a frase que desembrulham a chave do home, não a própria chave: um
administrador que tenha copiado o ficheiro de chave (ou a chave desembrulhada: sabia a palavra-passe e é root) antes
desse primeiro início de sessão ainda pode abrir o home depois, sem alterar o sistema. Uma chave nova na primeira
mudança é trabalho planeado (`docs/MULTIUSER-PLAN.md`, 3.3). Um início de sessão por SSH não tem passo de pasta pessoal (`/etc/pam.d/sshd` não tem `pam_osyr_home.so`),
por isso nem abre a pasta pessoal nem pede a mudança do primeiro início de sessão. A lista completa e honesta está em
`docs/SECURITY.md`, camada 16.

## Onde olhar a seguir

- O ecrã de início de sessão e a sessão: [[login-and-session]].
- As verificações que `osyr security status` faz às pastas pessoais (política, protetor de recuperação, sem linger):
  [[security-hardening]].
- Os testes: `tests/people_cases.py`, `tests/homekey_cases.py`, `tests/pamhome_cases.py`, `tests/multiuser_cases.py`
  ([[tests-and-bench]]).
