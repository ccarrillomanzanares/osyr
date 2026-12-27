---
id: install-and-first-start
title: Instalar no disco e o primeiro arranque
short: Instalar e 1.º arranque
summary: O osyr-install apaga um disco e cria as duas ranhuras do sistema e um /home cifrado; depois o osyr-firstboot pergunta, no primeiro arranque, a língua, o teclado, o fuso horário, a palavra-passe, a rede e o assistente.
commit: af94d714
---

## Porque existe esta peça {#why}

O OSYR é entregue como uma imagem que se escreve numa pen USB e se arranca. Isso chega para o experimentar, mas uma pen
é lenta, fácil de perder e tem uma pessoa fixa com uma palavra-passe que toda a gente conhece. Para usar o OSYR todos os
dias, tem de estar no disco do próprio computador, com as suas contas e com os ficheiros da pessoa cifrados. Dois
programas fazem isso:

- **`osyr-install`** corre uma vez, a partir da pen. Apaga um disco do computador e copia o sistema para lá.
- **`osyr-firstboot`** são as perguntas do primeiro arranque. Corre na primeira vez que cada pessoa inicia sessão.

O resto deste capítulo segue-os e depois os pequenos ficheiros que os acompanham: a verificação da
[[glossary#factory-password|palavra-passe de fábrica]], os ficheiros de shell de cada pessoa (`skel`) e algumas
predefinições em `/etc`.

## A palavra-passe de fábrica {#factory}

A imagem traz uma palavra-passe conhecida: a conta `osyr` e a conta `root` têm ambas a palavra-passe `osyr` (`FACTORY`
em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}; é definida em {{file:board/osyr/users.txt}} e no
[[glossary#defconfig|defconfig]], veja [[build-and-image]]). Uma palavra-passe conhecida é um buraco, por isso três
sítios se preocupam em saber se ainda está em vigor: as perguntas do primeiro arranque, o instalador e `osyr sys
status`. Todos usam `factorypw.py`, que contém três coisas:

1. **O teste.** `still_factory()` lê `/etc/shadow` (por isso tem de ser root) e verifica o hash de cada conta em
   `ACCOUNTS` contra a palavra `osyr`. O Python 3.13 não tem módulo `crypt`, por isso `matches()` chama a biblioteca C
   `libcrypt`, a que o próprio [[glossary#pam|PAM]] usa, através de `ctypes`. Responde verdadeiro, falso, ou `None`
   quando não pode saber.
2. **A regra para uma palavra-passe nova.** `refusal(password, user)` devolve `None` se a palavra-passe é aceite, ou
   uma frase simples. `refusal_code()` dá também um código (`CODES`: `LENGTH`, `FACTORY`, `NAME`, `KEYBOARD`,
   `REPEATED`, `COMMON`). O mínimo é `MIN_LEN = 12` caracteres; são recusadas a palavra de fábrica, o nome do próprio
   utilizador, filas do teclado, um ou dois caracteres repetidos e uma lista de palavras-passe comuns nas sete línguas.
   O comentário diz que não é um medidor de força: fecha as portas que estão abertas a qualquer pessoa. Um teste
   verifica que `MIN_LEN` é igual a `PASSWORD_MIN_LEN` em `multiuser.py`, porque a palavra-passe de uma pessoa também
   fecha os seus ficheiros.
3. **A marca.** `update_flag()` escreve `/run/osyr/factory-password` com os *nomes* das contas que ainda têm a
   palavra-passe de fábrica (nunca um segredo), e um segundo ficheiro vazio, `/run/osyr/factory-checked`, que quer
   dizer "a verificação foi feita". `warning()` lê a marca para `osyr sys status`; os utilizadores comuns não podem ler
   o ficheiro shadow, mas podem ler a marca.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-factory-check}} chama `update_flag()`. É arrancado como root por
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.service}} em cada arranque, e de novo por
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.path}} sempre que `/etc/shadow` muda
(`PathChanged`: `passwd` e `chpasswd` substituem esse ficheiro, por isso o aviso desaparece logo que a palavra-passe é
mudada).

## O instalador: osyr-install {#install}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-install}} é um programa Python executado como root a partir da pen
(`sudo osyr-install`). **Apaga o disco inteiro que lhe é dado**, por isso a maior parte do seu código é sobre ter
cuidado.

### O que recusa {#refuses}

- Se `/etc/osyr/install.conf` já existe, isto é um sistema instalado, e pára.
- Se `root` ainda tem a palavra-passe de fábrica (`factory_problem()`), pára, porque o sistema, incluindo a conta do
  root, é copiado para o disco. Diz à pessoa para executar `osyr-firstboot --force` ou `sudo usermod -L root`.
- Se falta uma ferramenta necessária (`sfdisk`, `mkfs.vfat`, `mkfs.ext4`, `cryptsetup`...) ou os ficheiros do
  [[glossary#grub|GRUB]] do disco não estão em `/usr/lib/osyr/boot`.
- O disco de origem, um disco só de leitura, ou um com menos de 24 GB (`MIN_DISK`) é marcado como inutilizável por
  `disks()` e não pode ser escolhido. `needed_space()` também recusa um disco onde o sistema não cabe numa ranhura ou
  onde ficariam menos de 2 GiB para ficheiros.
- Nada é apagado a não ser que a pessoa escreva outra vez o nome do disco (`--confirm` nos scripts).

### As perguntas {#questions}

O que foi escrito ou colado antes de uma pergunta simples é deitado fora, não é tomado como resposta (`yesno.typed`). Por ordem: que disco; um resumo do que lá está e da nova disposição; o nome do disco para confirmar; **cifrar o
`/home`?** (S por predefinição); se sim, a **frase-chave de arranque** (`passphrase_problem()`: pelo menos
`MIN_PASSPHRASE = 12` caracteres, não os mesmos poucos caracteres repetidos, nada feito sobretudo de "osyr", de um nome
de utilizador, de palavras-passe comuns, de filas do teclado ou de contagens; conta o comprimento, não os tipos de
caracteres); o nome de utilizador e a palavra-passe da **primeira pessoa**; e, se for cifrado, a **chave de
recuperação**. A pessoa tem de escrever de volta um grupo da chave, escolhido ao acaso (`show_recovery_key()`), antes de
algo ser apagado. Com `--passphrase-file` a chave é escrita num ficheiro novo (`--recovery-key-file`, modo 0600). A
frase-chave é para a casa: é pedida em cada arranque, e cada pessoa continua a ter a sua própria palavra-passe.

### O que constrói {#layout}

`partition()` escreve esta disposição com `sfdisk`, com uma assinatura de disco aleatória (para que uma pen e um disco
instalado nunca partilhem uma):

| Partição | Tamanho | Conteúdo |
| --- | --- | --- |
| 1 | 256 MiB (`ESP_MIB`) | FAT32 `OSYR_EFI`: o GRUB de UEFI, `grub.cfg` e o estado das ranhuras ([[boot-and-slots]]) |
| 2 | um oitavo do disco, de 8 a 16 GiB (`slot_size()`) | raiz A, ext4, etiqueta `osyr-a` |
| 3 | o mesmo | raiz B, ext4, etiqueta `osyr-b`, vazia até à primeira atualização |
| 4 | o resto | `/home`, etiqueta `osyr-home` |

### Os passos de `install()` {#steps}

1. **Libertar o disco** (`free_disk()`: desmontar, fechar, desligar o swap) e parar se algo ainda estiver em uso, antes
   de tocar na tabela. A partir daqui `ERASED` é verdadeiro, para que uma mensagem de falha possa dizer que o disco já
   não arranca.
2. **Particionar** e criar os sistemas de ficheiros.
3. **Cifrar o `/home`** se pedido: `luks_format()` executa `cryptsetup luksFormat` com as opções de
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} (veja abaixo), a frase-chave na ranhura de chave
   0 e a [[glossary#recovery-key|chave de recuperação]] na 1, ambas através de um pipe, nunca de uma linha de comandos
   ou de um ficheiro. O volume pessoal é depois feito com `mkfs.ext4 -O encrypt`, para que a pasta de cada pessoa possa
   mais tarde ter a sua própria chave ([[people-and-homes]]).
4. **Montar** a raiz nova, o sistema em execução (um [[glossary#bind-mount|bind mount]] vê a raiz sem o que está montado
   por cima), a [[glossary#esp|ESP]] e o home. Esse bind mount do sistema em execução é depois tornado privado (`mount --make-private`), para que o que se monte sobre ele a seguir não tape também o sistema em execução.
5. **Esconder o que a cópia grande não deve levar.** Algumas pastas dessa montagem são cobertas por `tmpfs` vazios (sistemas de ficheiros em memória):
   - o que pertence só a este arranque: `/tmp`, `/var/tmp` (onde os serviços têm as suas pastas temporárias privadas) e o
     journal (`VOLATILE_PLACES`). Chegam como pastas vazias, `/tmp` e `/var/tmp` abertas a todos como habitualmente
     (`temp_dirs()`). Copiá-las falharia: a pasta de um serviço desaparece quando ele para, e o journald muda o nome e
     apaga os seus ficheiros;
   - o estado que os serviços em execução reescrevem (`LIVE_STATE`: wifi, Bluetooth, crontabs, a cache do modelo e
     `/var/lib/osyr`), copiado à parte depois;
   - se for cifrado, os sítios privados de `privstate.PLACES` (wifi, Bluetooth, crontabs, journal, cache do modelo), que
     vão para o volume cifrado e nunca para o disco em claro ([[boot-and-slots#privstate]]). Antes,
     `make_private_places()` cria os que nenhum serviço criou ainda, para que fiquem todos escondidos; uma ligação ou um
     ficheiro no caminho interrompe a instalação.
6. **Copiar o sistema** com `cp -a`, com uma percentagem. O `/home` da pen não é copiado. Depois as máscaras são retiradas
   e `copy_live()` copia as pastas de estado uma a uma; se for cifrado, `privstate.fill()` põe as privadas em
   `/home/.osyr-state`. Assim as redes wifi da pen são mantidas. Nos dois casos, uma pasta em que um ficheiro desapareceu
   ou foi substituído durante a cópia é copiada de novo, com no máximo `VANISH_TRIES` tentativas no total (3, em
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}). Os prompts guardados do modelo não são
   copiados: a sua pasta chega vazia. Qualquer outro erro de cópia interrompe a instalação.
7. **Fazer a primeira pessoa** dentro do sistema novo (`first_person()`, com `chroot`): remove a conta `osyr` da pen,
   cria a pasta de estado e chama `people.create_account()` com `admin=True`. Isso cria a conta, a pasta pessoal
   cifrada e a [[glossary#recovery-phrase|frase de recuperação]]. A pessoa escreveu ela própria esta palavra-passe, por
   isso o `must_change` do ficheiro de chave fica desligado (ao contrário de `osyr people add`). A pessoa é um
   administrador ([[people-and-homes]]).
   Depois, **levar as respostas do primeiro arranque da pen** (`carry_first_start()`, veja [[install-and-first-start#carry|abaixo]]), se o primeiro arranque da pen terminou.
8. **Configurar a raiz** (`configure_root()`): `/etc/crypttab`, uma linha em `/etc/fstab` e `/etc/osyr/install.conf`
   (veja abaixo).
9. **Instalar o GRUB** (`install_grub()`): os primeiros 440 bytes de `boot.img` no primeiro setor (a tabela de
   partições fica em paz), o núcleo BIOS no espaço antes da partição 1, `BOOTX64.EFI` na ESP, e o `grub.cfg` e o
   `grubenv` feitos por `slots.grub_cfg()` e `slots.grubenv("a")` ([[boot-and-slots]]).
10. **Sincronizar e arrumar.** Tudo o que estava montado é desmontado outra vez em `finally`. Durante a cópia, o
    bloqueio do ecrã fica em pausa (`/run/osyr/no-idle`), porque o ecrã já ficou preto no fim de uma cópia longa.

Depois, a pessoa vê a frase de recuperação e escreve de volta dois grupos (`check_phrase()`, até cinco voltas). Com
`--user-phrase-file` a frase é escrita num ficheiro novo.

Os ficheiros que escreve na raiz nova:

| Ficheiro | Conteúdo |
| --- | --- |
| `/etc/crypttab` | `home UUID=... none luks,tries=0`: o systemd pede a frase-chave na consola no arranque, e de novo se for mal escrita (o root está bloqueado, por isso o modo de emergência não ajudaria). Não há `discard`, que diria a quem tivesse o disco quais blocos estão vazios. |
| `/etc/fstab` | `/dev/mapper/home` (ou o UUID simples) em `/home`, ext4, `defaults,nosuid,nodev` |
| `/etc/osyr/install.conf` | `DATE`, `DISK_ID` (a assinatura), `SLOT=a`, `MODEL`, `ENCRYPTED=yes\|no`, `ADMINS=<nome>`. Modo 0644: nomes e um id, nenhum segredo. Muitos programas lêem-no para saber "isto é um disco instalado". |

Ninguém inicia sessão automaticamente num disco: o ecrã de início de sessão pergunta ([[login-and-session]]).

### As respostas da pen vão com a primeira pessoa: carry.py {#carry}

A pasta pessoal da pen não é copiada, mas o que o seu primeiro arranque perguntou não devia ser perguntado duas vezes.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/carry.py}} tem uma lista explícita, e só essa lista é levada:

| Resposta | Ficheiro na pasta pessoal |
| --- | --- |
| idioma | `~/.config/osyr/lang` |
| teclado | `~/.config/sway/config.d/10-osyr-keyboard.conf` |
| aspeto | `~/.config/osyr/theme.conf` (e o ficheiro do sway feito a partir dele), e `~/.config/osyr/welcome.conf`, o ecrã inicial do chat ([[desktop#welcome]]) |
| assistente | `~/.config/osyr/ai.json`: os fornecedores, **com as suas chaves de API**, o ativo e o segundo, a temperatura |

As respostas da máquina (o seu idioma, fuso horário, teclado da consola, wifi) já estão na cópia do sistema. Nada mais
da pasta da pen vai: nem as conversas, nem as notas, nem o correio, nem os dados do navegador.

O instalador trata a pasta da pen como dados que a sua conta pode ter preparado. `carry.read_file()` abre cada ficheiro
a partir da pasta, um nome de cada vez, sem seguir nenhuma ligação, e só aceita um ficheiro normal abaixo de um tamanho
máximo; depois cada ficheiro é analisado (um idioma e um teclado das listas do primeiro arranque, os nomes próprios do
aspeto, `ai.json` campo a campo, com endereços `http(s)` e chaves sem caracteres de controlo). O que se escreve é feito
com os valores que passaram, nunca com os bytes lidos; qualquer erro em `ai.json` deixa para trás o ficheiro inteiro.

Tudo o que o `osyr ai` pode ter escrito passa e tudo o que não pode ter escrito é recusado; uma ligação física também
é recusada. Nenhum erro aí pode parar a instalação, nem sequer um ficheiro aninhado fundo demais para o analisador de
JSON.

Um fornecedor para onde as conversas seriam enviadas (o ativo ou o segundo), ou um marcado como inseguro, não é usado no
disco sem o sim da pessoa. Antes de apagar o que quer que seja, o instalador mostra cada um com a frase que o
`osyr ai use` mostra («Your conversations will be sent to ...», e «sem verificar o certificado do servidor» se for
inseguro) e pergunta uma vez; Enter é sim. Com um não, ou numa instalação por guião (`--user`), os fornecedores são
levados mas o disco começa com o modelo local: `active` é `local`, `second` é `off` e não vai nenhuma marca `insecure`.
A linha que diz o que foi levado nomeia o fornecedor em uso e o seu servidor.

Escrever precisa da pasta nova aberta: está cifrada com a chave própria da pessoa ([[people-and-homes]]). O instalador
verifica que a pasta tem a sua política de cifra, corre `osyr-homekey open` com a palavra-passe da pessoa pela entrada
padrão (como faz o módulo PAM do início de sessão), escreve cada ficheiro 0600 (as pastas novas 0700) em nome da pessoa
através de um ficheiro temporário que é renomeado para o seu lugar, e depois tira a chave ele próprio através do
núcleo, aconteça o que acontecer à volta do `open` (um tempo esgotado, Ctrl+C, um erro). Nunca usa o `close` nem o
`lock` do ajudante: terminam todos os processos do uid da pessoa. Três coisas mantêm a sessão da própria pen fora da
pasta nova enquanto a sua chave está carregada: toda a montagem do destino vive sob a pasta do instalador
`/run/osyr-install`, de root e 0700 seja qual for a umask (uma pasta que lá fique e não seja de root para a instalação
antes de tocar no disco); a primeira pessoa nunca recebe o uid da conta da pen (`first_person()` regista-o como dado
antes de tirar a conta, por isso recebe o seguinte); e o `osyr-homekey create` só entrega a pasta à pessoa quando a sua
chave já lá não está. Se no fim falhar uma desmontagem ou tirar a chave, o instalador di-lo e pede para desligar o
computador antes de o deixar.

Quando o primeiro arranque da pen terminou, o instalador também escreve a marca da máquina
`/var/lib/osyr/machine-setup-done`, e o `firstboot-done` da pessoa quando tudo o que foi respondido foi levado. Diz numa
linha o que levou. Se algo não pôde ser levado, diz o quê e porquê, a instalação continua e o primeiro arranque no disco
volta a perguntar. Se o primeiro arranque da pen nunca terminou, não se leva nada.

### Os parâmetros de cifra: diskcrypt.py {#diskcrypt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} tem 33 linhas e só contém os parâmetros, para que
nenhuma predefinição de um `cryptsetup` mais novo os possa mudar em silêncio: LUKS2, a cifra `aes-xts-plain64` com uma
chave de 512 bits (o XTS divide-a, por isso AES-256 para os dados) e a derivação de chave `argon2id`. A sua memória e o
seu tempo ficam a cargo do `cryptsetup` (`PBKDF_MEMORY_KIB = None`), que mede o computador e limita a memória pela sua
RAM, para que um computador de 2014 com 4 GB ainda consiga abrir o disco, em cerca de 2 segundos. `format_options()` e
`pbkdf_options()` dão as opções de linha de comandos; o `osyr-install` e o `osyr security status` usam ambos.

:::note
As partições raiz não são cifradas: o OSYR arranca sem initramfs, por isso o kernel tem de ler a raiz sozinho
([[boot-and-slots]]). Só o `/home` é cifrado, e o estado pessoal do sistema é movido para lá.
:::

## O primeiro arranque: osyr-firstboot {#firstboot}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-firstboot}} é arrancado pelo `osyr-console`, a janela do primeiro espaço
de trabalho, antes do assistente ([[desktop]]). Não faz nada se o ficheiro de marca da pessoa
`~/.local/state/osyr/firstboot-done` existir, a não ser que corra com `--force`. Escreve esse ficheiro quando termina
bem; o instalador também o escreve, para a primeira pessoa, quando levou todas as respostas do primeiro arranque
da pen ([[install-and-first-start#carry|acima]]), por isso não se volta a perguntar nada a essa pessoa.

Cada pergunta só é respondida por teclas premidas depois dela (`ask` no programa, através de `yesno.typed`; v0.76.0). O
"Press Enter" do primeiro aviso é pedido outra vez enquanto continuarem a chegar teclas, e uma pergunta "[Y/n]" conta então como não.

Trabalha num de dois **modos**, vindos de `mode()`:

- **pen**: sem `install.conf`, ou uma conta que não está em `osyr-people`. Uma execução, com os passos antigos.
- **pessoa**: um disco instalado. Há passos *pessoais* para cada pessoa, e passos *da máquina* só para um
  administrador quando a máquina não foi configurada (a marca do root `/var/lib/osyr/machine-setup-done`).

| Modo | Passos, por ordem |
| --- | --- |
| pen | língua, teclado, fuso horário, palavra-passe, rede, assistente |
| pessoa | palavra-passe (só se um administrador a escolheu por ela), língua (a sua), teclado, aspeto, o seu próprio assistente; depois, para um administrador numa máquina ainda não configurada: língua (a da máquina), fuso horário, rede, assistente |

Cada passo é uma função. O que fazem:

- **Antes de começar:** um aviso de que o OSYR está em desenvolvimento, pode cometer erros, e de que não deve dar-lhe
  dados sensíveis. O chat volta a mostrá-lo uma única vez e só a uma pessoa sem rasto deste passo (sem a marca `firstboot-done`, por exemplo um chat aberto antes de o primeiro arranque correr), e depois lembra-se disso (`welcome.disclaimer_due()`, [[desktop#welcome]]).
- **Língua** (pen, máquina): escreve `/etc/locale.conf` através de `sudo`. A língua própria de uma pessoa vai para
  `~/.config/osyr/lang` (`LANG=xx_YY`), lida pelo `osyr-session`. As sete línguas estão em `LANGUAGES`.
- **Teclado:** escreve `~/.config/sway/config.d/10-osyr-keyboard.conf` e avisa o sway; na pen escreve também
  `/etc/vconsole.conf`.
- **Fuso horário:** um de doze fusos ou um nome escrito; liga `/etc/localtime` com `sudo`.
- **Palavra-passe** (`set_password`, pen): **não pode ser saltada**. Pede uma palavra-passe nova que passe
  `factorypw.refusal()`, define-a com `chpasswd` (através de `sudo -S`, a palavra-passe na entrada padrão) e depois
  **bloqueia o root** (`usermod -L root`). Se terminar sem isso, a marca não é escrita e a pergunta volta no arranque
  seguinte. Ctrl+D sai; Ctrl+C pergunta outra vez.
- **Palavra-passe** (`personal_password`, pessoa): só quando um administrador fez a primeira palavra-passe desta pessoa
  (`must_change_pending()` através de `osyr-homekey status`). Executa `osyr-homekey passwd` com a palavra-passe antiga
  e a nova na entrada padrão, porque a palavra-passe também fecha os ficheiros da pessoa e a sua chave tem de ser
  reembrulhada ([[people-and-homes]]). Nunca `chpasswd`. A mesma palavra-passe outra vez é recusada
  (`SAME_PASSWORD`). O auxiliar também substitui a frase de recuperação que o administrador viu, e o passo mostra a
  nova, da própria pessoa, e pede dois grupos de volta (`people.own_phrase_step`; veja
  [[people-and-homes#must-change]]). Quando não há mudança de palavra-passe a fazer mas ainda se deve uma frase (o
  lembrete `phrase-due` de um primeiro início de sessão interrompido), `owed_phrase_step` pede a palavra-passe e faz
  uma frase nova; se for deixado vazio, volta mais tarde e nunca bloqueia o primeiro arranque. É pedida uma vez por início de sessão:
  o `osyr-session` pede-a antes do ambiente de trabalho e exporta `OSYR_MUST_CHANGE=done`, que este passo herda, por
  isso uma frase saltada ali espera pelo início de sessão seguinte.
- **Rede:** mostra as redes wifi (`osyr net wifi scan`), pede uma e liga-se. A palavra-passe vai com
  `--password-stdin`.
- **Aspeto:** escuro, claro ou clássico, com `osyr ui theme`.
- **Assistente:** `osyr ai advise --measure` mede a velocidade do modelo local e mostra onde deve correr
  ([[model-server]]). Nada muda a não ser que a pessoa o peça (`osyr ai pair`). O passo do assistente próprio de uma
  pessoa só oferece ligar um modelo seu; a chave fica no seu home.

Os segredos nunca vão numa linha de comandos. O programa também escreve uma linha no rasto quando termina
(`trace.timed("firstboot")`), a dizer "finished" ou que passos falharam, nunca o que foi escrito
([[diagnostics]]). Um passo que falha não repete o primeiro arranque todo: escreve como o executar outra vez, e os dois
passos de palavra-passe são os únicos que voltam.

## Os ficheiros de shell: skel {#skel}

O home de cada pessoa começa com dois ficheiros, `.bashrc` e `.bash_profile`, de uma só origem:
{{dir:board/osyr/rootfs-overlay/usr/share/osyr/skel/}}. O `post-build.sh` instala-os em `/etc/skel`, que o
`osyr-homekey create` copia para cada novo home cifrado, e em `/home/osyr` para a pen ([[build-and-image#postbuild]]).

- `.bash_profile` lê `.bashrc` e, se nenhuma sessão gráfica estiver a correr e o terminal for `/dev/tty1`, executa
  `exec /usr/bin/osyr-session`. É assim que um início de sessão na primeira consola se torna um ambiente de trabalho
  ([[when-you-log-in]]).
- `.bashrc` define um prompt colorido e dois aliases, `ls` com cores e `chat` para `osyr-chat`, só em shells
  interativas, e carrega o completar com Tab do comando `osyr` ([[osyr-cli#completion]]) e Ctrl+Z / Ctrl+Y para anular e refazer o que escreve no indicador ([[desktop]]).

Os ficheiros num home são da pessoa, e o root nunca deve escrever lá: uma ligação plantada num home podia fazer o root
mudar outra coisa. Por isso as atualizações não podem alterar estes ficheiros diretamente. Em vez disso,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-skel-sync}} corre **como a pessoa**, chamado pelo `osyr-session` em
cada início de sessão, e chama `sync()` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/skel.py}}. Segue a mesma
regra de três vias do atualizador de código, com três cópias de cada ficheiro: o entregue agora (*new*), o entregue
copiado da última vez (*base*, guardado em `~/.local/state/osyr/skel-base`) e o ficheiro da pessoa (*current*):

| Caso | Resultado |
| --- | --- |
| o ficheiro da pessoa é igual ao novo | `current`: nada a fazer |
| o ficheiro da pessoa é igual ao base (nunca alterado) | `installed`: o novo é escrito |
| só a pessoa o alterou | `kept` |
| ambos alteraram, ou o base é desconhecido | `conflict`: o da pessoa é mantido, e o novo é guardado como `<ficheiro>.osyr-new` |
| a pessoa apagou-o | `kept`: não é trazido de volta, enquanto o ficheiro entregue não tiver mudado desde então; se mudou, o novo é escrito (`installed`) |
| o ficheiro é uma ligação, ou algo que não é um ficheiro | `skipped` (uma ligação é arranjo da própria pessoa, por exemplo uma ferramenta de dotfiles) |

O `osyr-skel-sync` também reconstrói a cache de tipos de letra da pessoa uma vez por imagem (`osyr/fontcache.py`), e
nunca impede a sessão de arrancar.

A pasta {{dir:board/osyr/rootfs-overlay/home/osyr/}} contém cópias **congeladas** dos mesmos dois ficheiros. Nunca
devem ser editadas nem removidas: um sistema cujo atualizador seja mais antigo do que `skel/` veria que desapareceram
da árvore nova e apagá-los-ia do home da pessoa, e o `.bash_profile` é o que arranca a sessão. `FROZEN` em `skel.py` tem
os seus hashes, por isso um ficheiro que ainda seja um deles conta como intacto.

## Predefinições em /etc {#etc}

Três pequenos ficheiros com que o instalador e o primeiro arranque trabalham:

- {{file:board/osyr/rootfs-overlay/etc/locale.conf}}: `LANG=es_ES.UTF-8`, para que o sistema arranque em espanhol até
  que uma pessoa ou um administrador escolha outra língua.
- {{file:board/osyr/rootfs-overlay/etc/vconsole.conf}}: `KEYMAP=es`, o teclado espanhol nas consolas de texto. Na pen,
  o primeiro arranque reescreve-o; num disco instalado, a escolha de teclado da pessoa vai só para o sway.
- {{file:board/osyr/rootfs-overlay/etc/login.defs}}: o que as ferramentas shadow (`useradd` e outras) lêem. Aqui:
  `HOME_MODE 0700` (um home novo fica fechado aos outros), números de utilizador e de grupo de 1000 a 59999 (o mesmo
  intervalo de `FIRST_UID` e `LAST_UID` em `multiuser.py`), hashes de palavra-passe `SHA512` e os intervalos dos
  números que os contentores sem root usam (`SUB_UID_*`, `SUB_GID_*`, veja [[the-box]]).

## O que isto não faz {#limits}

- Não instala num disco ao lado de outro sistema: o disco escolhido é apagado por inteiro.
- Só o `/home` é cifrado. A raiz do sistema instalado é uma cópia da imagem pública.
- A frase-chave de arranque pertence à casa: quem a sabe pode arrancar o computador, mas não abrir o home de uma
  pessoa, o que precisa da palavra-passe dessa pessoa.
- Uma frase-chave esquecida só pode ser substituída pela chave de recuperação, que o OSYR não guarda.
