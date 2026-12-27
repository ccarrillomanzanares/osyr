---
id: boot-and-slots
title: Arranque, GRUB e as duas ranhuras do sistema
short: Arranque e ranhuras A/B
summary: O que corre entre o botão de ligar e o início de sessão: o GRUB a escolher a ranhura A ou B, o kernel, o systemd e os serviços que preparam o disco e o estado da máquina.
commit: 27f25347
---

## Porque existe esta peça {#why}

Entre o botão de ligar e o ecrã de início de sessão, um computador passa por vários programas, cada um a arrancar o
seguinte: o firmware, um **carregador de arranque** ([[glossary#grub|GRUB]]), o kernel Linux e o **systemd**, o
programa que arranca cada serviço. O OSYR altera três coisas nesta cadeia, e cada uma tem o seu código:

- **Duas cópias do sistema.** Uma atualização nunca deve deixar o computador incapaz de arrancar. Por isso, um disco
  instalado tem dois sistemas completos, a **ranhura A** e a **ranhura B**. Um está "bom" e o outro recebe a
  atualização. O GRUB escolhe qual arrancar, e uma versão nova é experimentada **uma vez** antes de ser considerada de
  confiança.
- **Sem initramfs.** Muitos sistemas Linux arrancam um pequeno primeiro sistema (um *[[glossary#initramfs|initramfs]]*)
  que encontra o disco e o desbloqueia. O OSYR não tem nenhum: é o próprio kernel que monta a raiz. Por isso a raiz não
  pode ser cifrada, e tudo o que tem de ser privado (chaves wifi, o journal) é movido para o `/home` cifrado depois do
  arranque.
- **Uma imagem para cada pen e cada disco.** Os mesmos ficheiros servem na pen USB e num disco instalado. A pen cresce
  para ocupar o dispositivo todo, e o disco tem a sua própria disposição.

Este capítulo explica o código destas três coisas. Quem enche uma ranhura (a atualização) está em [[updates]]; como o
disco é feito, de início, está em [[install-and-first-start]]; o caminho inteiro por ordem, em passos, está em
[[when-you-press-power]].

## Os dois discos: pen e instalado {#layouts}

| | Pen USB (e o OVA) | Disco instalado |
| --- | --- | --- |
| Partição 1 | partição de arranque FAT: GRUB para UEFI, `boot/bzImage` (o kernel), `boot/grub/grub.cfg` | ESP, FAT32, 256 MB: `EFI/BOOT/BOOTX64.EFI`, `osyr/grub/grub.cfg`, `osyr/grub/grubenv` |
| Partição 2 | o sistema (ext4) | raiz **A** (ext4) |
| Partição 3 | nenhuma | raiz **B** (ext4) |
| Partição 4 | nenhuma | `/home`, cifrado com LUKS2, a não ser que a pessoa tenha escolhido que não |
| Onde está o kernel | na partição 1 | dentro de cada raiz, como `/boot/bzImage` |
| Início de sessão | automático, como a pessoa `osyr` | sempre com palavra-passe ([[login-and-session]]) |

A pen é construída por [[build-and-image]]; o disco instalado é feito pelo `osyr-install`
([[install-and-first-start]]). O código que precisa de saber em qual dos dois corre procura `/etc/osyr/install.conf`,
um ficheiro que só o `osyr-install` escreve.

## GRUB: três pequenos ficheiros {#grub}

O GRUB é construído duas vezes, e as duas construções diferem apenas no ficheiro que procuram para encontrar o seu
próprio disco:

- {{file:board/osyr/grub-embed.cfg}} está embutido no GRUB da pen. Procura o ficheiro `/boot/grub/grub.cfg` e define
  `prefix` como essa pasta.
- {{file:board/osyr/grub-embed-disk.cfg}} está embutido no GRUB do disco instalado. Procura `/osyr/grub/grub.cfg` em
  vez disso.

Os nomes diferentes são de propósito: com uma pen e um disco instalado ligados ao mesmo tempo, cada um arranca o seu
próprio sistema e não os confunde. O GRUB do disco é feito pelo `post-build.sh` (veja [[build-and-image#postbuild]]).
"Embutido" quer dizer que o texto faz parte do próprio programa GRUB, para que o GRUB saiba onde procurar antes de
conseguir ler qualquer disco.

Na pen, o menu é {{file:board/osyr/grub.cfg}}. O `post-image.sh` substitui `@ROOT@` por `PARTUUID=a105a105-02` (a
assinatura do disco e a partição 2). Tem `timeout=0` e um menu escondido: o computador arranca logo. O seu comentário
diz para manter Shift premido para ver o menu. Há duas entradas: "OSYR" (`quiet loglevel=3`, com a consola tanto na
porta série como no ecrã) e "OSYR (recovery)", que arranca `systemd.unit=rescue.target`, um modo de texto mínimo.

## As ranhuras: slots.py {#slots}

No disco instalado, o menu não é um ficheiro fixo. É **escrito por código**: a função
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}} em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py}} devolve o texto, e tanto o `osyr-install` (a primeira
vez) como o `osyr update image` (depois) o colocam em `osyr/grub/grub.cfg` na [[glossary#esp|ESP]]. Recebe a
assinatura do disco e os UUID das duas raízes.

O estado que o GRUB guarda entre arranques está num pequeno ficheiro ao lado, `grubenv` (1024 bytes, o "bloco de
ambiente" do GRUB). Tem duas variáveis:

| Variável | Significado |
| --- | --- |
| `slot=a` ou `b` | a raiz **boa**: a que arranca sempre |
| `try=a` ou `b` | arrancar esta **outra** raiz **uma vez**: a acabada de atualizar. Vazia na maior parte do tempo. |

O que o `grub.cfg` gerado faz em cada arranque, por ordem:

1. Define `default="0"` e `fallback="1"`, um menu escondido com `timeout="0"`.
2. `load_env` lê `slot` e `try` de `grubenv`. Começa pela ranhura boa.
3. Se `try` não estiver vazio, arranca essa ranhura em vez disso **e limpa `try` logo a seguir** (`save_env`), antes
   mesmo de o kernel ser carregado. Assim, a versão nova é experimentada exatamente uma vez.
4. Define as variáveis da raiz escolhida: `PARTUUID=<assinatura>-02` para A ou `-03` para B, e a outra como
   "anterior".
5. A entrada de menu 0, "OSYR", encontra a raiz escolhida pelo UUID do seu sistema de ficheiros, carrega o
   `/boot/bzImage` dessa raiz e arranca-o com `root=PARTUUID=...`, `rootwait rw`, `panic=10`, `quiet loglevel=3`. Se a
   entrada 0 nem sequer conseguir carregar, o GRUB passa à entrada `fallback` 1, "OSYR (previous version)", que é a
   outra raiz. A entrada 2 é "OSYR (recovery)".

`panic=10` faz o kernel reiniciar dez segundos depois de uma falha, por isso uma versão nova que entre em pânico não
deixa o computador bloqueado: o arranque seguinte, com `try` já limpo, volta à ranhura boa.

Como uma versão nova passa a boa é trabalho da atualização. O comentário no topo de `slots.py` di-lo num só sítio:
o `osyr-boot-ok` transforma `try` em `slot` quando a pessoa iniciou sessão e o ambiente de trabalho arrancou; se algo
falhar antes (o kernel não carrega, pânico, modo de emergência, nenhum ambiente de trabalho depois do início de sessão,
um reinício), o arranque seguinte volta a `slot`. Isso é explicado em [[updates]] e [[when-power-fails-during-update]].
Há uma última rede de segurança nos ficheiros deste capítulo:
{{file:board/osyr/rootfs-overlay/etc/systemd/system/emergency.service.d/osyr-fallback.conf}} executa
`osyr update image fallback` antes do modo de emergência do systemd. Se foi um arranque de teste, di-lo, espera dez
segundos e reinicia na versão anterior.

As outras funções de `slots.py` são as pequenas ferramentas que a atualização usa:

| Função | O que faz |
| --- | --- |
| `grubenv(slot, try_)` e `read_grubenv` | fazem e leem o bloco de 1024 bytes (uma linha de cabeçalho, as duas variáveis e depois preenchimento com `#`) |
| `write_grubenv` | escreve **no próprio sítio**, sobre os mesmos blocos do ficheiro, porque o `save_env` do próprio GRUB escreve sobre os blocos do ficheiro (a docstring: "same blocks") |
| `running()` | diz que ranhura está a correr agora: lê `root=PARTUUID=<assinatura>-02` ou `-03` de `/proc/cmdline`. Lança `SlotError` na pen, ou se o disco não for o que foi instalado (`DISK_ID` em `install.conf`) |
| `part(sig, n)` | o dispositivo da partição *n* desse disco, por PARTUUID. Se faltarem as ligações do udev (modo de emergência), lê a assinatura do disco, 4 bytes no deslocamento 440 de cada disco |
| `other(slot)` | a outra letra |

:::why
O `grubenv` é um pequeno ficheiro de tamanho fixo, 1024 bytes, que o GRUB lê e que o próprio GRUB reescreve (`save_env`,
para limpar `try`). Uma mudança de ranhura são, por isso, apenas duas variáveis, e uma atualização a meio da escrita
não pode tornar bom um sistema meio escrito: `slot=` só muda depois de um verdadeiro início de sessão
(`osyr-boot-ok`) ou por um `keep` ou reversão explícitos, nunca pela cópia de ficheiros.
:::

## growroot: a pen ocupa o dispositivo todo {#growroot}

O `osyr.img` é pequeno: uma partição de arranque de 64 MB e uma raiz de 7 GB. Uma pen de 32 ou 64 GB desperdiçaria o
resto, e a pasta pessoal da pessoa e a caixa ([[the-box]]) vivem dentro dessa raiz. Por isso, em cada arranque,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-growroot.service}} executa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-growroot}}, que chama `main()` em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/growroot.py}}. A unidade corre depois de a raiz estar montada em
leitura e escrita e antes de as sessões de utilizador arrancarem, e `multi-user.target.d/10-osyr-growroot.conf` faz o
alvo querê-la.

O código está feito para ser seguro, porque reescreve a tabela de partições do disco a partir do qual corre. Tudo está
em `plan()`, uma função que decide a partir do que lá está e não faz entrada nem saída. **Não faz nada** a não ser que
tudo isto seja verdade:

- a raiz é a partição 2 de um disco com tabela MBR cujo id é o próprio da imagem, `0xa105a105` (`USB_DISK_ID`; o
  instalador dá a cada disco um aleatório), com exatamente duas partições: primeiro a ESP (tipo `ef`) e por último a
  raiz (tipo `83`);
- não existe `/etc/osyr/install.conf`, por isso não é um disco instalado;
- o dispositivo tem pelo menos 64 MiB a mais do que a partição (`MIN_GAIN`): nunca encolhe nada;
- o dispositivo é honesto quanto ao seu tamanho. Algumas pens USB falsas dizem 64 GB, guardam 8 GB, e o que não
  conseguem guardar volta ao início. `repeats()` lê 4 KiB aos 8, 16, 32 GiB... e compara cada um com os primeiros
  4 KiB do disco. Se algum for igual, ou uma leitura falhar, a pen **não é aumentada**, porque crescer para o espaço
  que dá a volta escreveria por cima do seu início.

Quando tudo está bem, o plano tem até três passos, por esta ordem: `write_table` (a partição mantém o início, só o
fim se move, com `sfdisk`), `tell_kernel` (diz-se ao kernel o novo tamanho de uma partição montada com a chamada
`BLKPG`) e `resize2fs` (o ext4 cresce enquanto montado). Cada passo olha para o que lá está de facto, não para uma
marca, por isso um arranque interrompido é terminado pelo seguinte. Vai uma linha para o journal a dizer o que
encontrou e fez. Em caso de falha, a unidade termina com erro.

## O estado privado: privstate.py {#privstate}

Num disco instalado, só o `/home` é cifrado; a raiz é uma cópia simples da imagem pública. Mas o sistema escreve
algumas coisas pessoais em `/var`: as palavras-passe wifi (`iwd`), as chaves de emparelhamento Bluetooth, os crontabs,
o journal e o prompt guardado do modelo local, que contém as notas de memória da pessoa. Se ficassem no sítio, estariam
em claro na raiz.

O desenho: cada uma dessas pastas vive num **armazém** (store), `STORE = /home/.osyr-state`, uma pasta do root (modo
0700) no volume cifrado. Em cada arranque o serviço faz **bind mount** de cada uma para o seu sítio habitual (um
*[[glossary#bind-mount|bind mount]]* faz a mesma pasta aparecer num segundo caminho). Os programas não notam. `PLACES`
lista-as:

| Sítio | Nome no armazém |
| --- | --- |
| `/var/lib/iwd` | `iwd` |
| `/var/lib/bluetooth` | `bluetooth` |
| `/var/spool/cron` | `cron` |
| `/var/log/journal` | `journal` |
| `/var/cache/private/osyr-llama` | `llama-cache` |

O armazém tem também uma pasta `homekeys`, do root em 0700, para as chaves de cada pessoa ([[people-and-homes]]).

A unidade {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-private-state.service}} arranca o programa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}, que chama `main()` em
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}. A sua ordem importa e está escrita na unidade:
**depois** de o `/home` estar aberto, **antes** de o journal passar de `/run` para `/var/log/journal`, e antes de
`iwd`, `bluetooth`, `crond` e `osyr-llama`. No encerramento pára depois deles e desmonta, para que o `/home` possa ser
fechado. Tem `RefuseManualStop=yes` porque pará-la à mão retiraria as chaves wifi e o journal de debaixo de serviços
em funcionamento. É pretendida pelo `sysinit.target` através de um ficheiro drop-in (veja a secção "Drop-ins e o
preset" abaixo).

Não acontece nada na pen nem numa instalação sem cifra: o `ExecCondition` da unidade executa
`osyr-private-state --check`, que só tem êxito se `install.conf` disser `ENCRYPTED=yes` (`encrypted()`).

O que `setup()` faz em cada sítio:

1. Se o `/home` não estiver montado, ou o armazém não for uma pasta verdadeira do root sem acesso para os outros, não
   faz nada e di-lo. `store_problem()` também repara o modo.
2. Se o sítio já for uma montagem do mesmo dispositivo, deixa-o (já feito). Se houver outra coisa montada lá, deixa-o
   em paz e conta-o como falhado.
3. Se o sítio na raiz ainda tiver ficheiros em claro (o primeiro arranque de uma instalação feita antes desta
   funcionalidade, ou depois de voltar a um sistema mais antigo), `place_one()` copia-os primeiro **para dentro** do
   armazém: para uma pasta nova, escrita em disco (`os.sync()`), renomeada para o lugar, e só então a cópia em claro é
   esvaziada. Se parar a meio, o arranque seguinte faz o resto.
4. Se o armazém já tem a pasta mas a raiz também tem ficheiros, o que falta no armazém é acrescentado e nada no armazém
   é substituído. Se algum ficheiro diferir, a cópia em claro inteira é também guardada ao lado da pasta do armazém,
   como `<nome>.from-clear-<data>-<hora>`. Depois a cópia em claro é removida da raiz.
5. Faz o bind mount e volta a montar com `nosuid,nodev,noexec` (`BIND_OPTIONS`). Se o journald já escreve em
   `/var/log/journal` (o serviço arrancou tarde), primeiro pede ao journald que largue essa pasta
   (`journalctl --relinquish-var`) e que volte a escrever depois.

Quando algo foi movido, `mark_other_slot()` escreve a letra da outra ranhura em
`/var/lib/osyr/private-state-other-slot`, para que `osyr security status` possa dizer que a outra ranhura pode ainda
guardar cópias em claro ([[security-hardening]]). As falhas são ditas no journal, contadas, e nunca param o arranque.

O instalador usa `fill()` para fazer o armazém a partir do sistema da pen USB antes do primeiro arranque, para que
nada sensível toque alguma vez no disco em claro ([[install-and-first-start]]). Os sítios que nenhum serviço criou ainda são criados primeiro, e a pasta do journal e os prompts guardados do modelo chegam vazios ([[install-and-first-start#steps]]).

## zram: memória comprimida {#zram}

O modelo ocupa a maior parte da memória de um computador de 8 GB, e não há partição de swap. Sem ajuda, quando a
memória enche o sistema bloqueia ou o kernel mata algo. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-zram}}
(`start`/`stop`, chamado por {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-zram.service}}) cria **zram**:
espaço de swap que vive na RAM e é comprimido (cerca de 2 para 1), para que a memória pouco usada seja comprimida em
vez de perdida. O script carrega o módulo `zram`, define o tamanho como **metade da memória, no máximo 8 GiB**, executa
`mkswap` e `swapon -p 100`. Não faz nada se `/etc/osyr/zram.disable` existir.
{{file:board/osyr/rootfs-overlay/etc/sysctl.d/90-osyr-zram.conf}} define `vm.swappiness = 150` e
`vm.page-cluster = 0`: usá-la cedo, uma página de cada vez, porque comprimir na RAM é mais barato do que ler um disco.
A unidade está ordenada antes de `swap.target` e `osyr-llama.service`. Um comentário nela regista um erro real: dar-lhe
`After=local-fs.target` fez uma vez um ciclo na ordem de arranque, e o systemd largou a montagem de `/tmp`.

## A etiqueta de versão {#version-sync}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-version-sync.service}} executa `osyr version --sync` em cada
arranque. Um sistema pode ser atualizado só com código ([[updates]]), e então a versão escrita em
`/etc/osyr/build-info` e `os-release` tem de acompanhar o código que lá está de facto. O `-` antes do comando quer
dizer que uma falha é apenas um aviso no journal e nunca faz falhar o arranque.

## Drop-ins e o preset {#dropins}

Dois mecanismos do systemd importam para a forma como os serviços arrancam.

**Drop-ins.** Uma atualização de código entrega *ficheiros*, mas não as ligações que `systemctl enable` cria. Por
isso, um serviço que tem de arrancar num sistema já instalado é pretendido através de um pequeno ficheiro numa pasta
`*.target.d/`, que é um ficheiro simples:

| Ficheiro | Efeito |
| --- | --- |
| `sysinit.target.d/10-osyr-private-state.conf` | `Wants=osyr-private-state.service` |
| `multi-user.target.d/10-osyr-growroot.conf` | `Wants=osyr-growroot.service` |
| `multi-user.target.d/10-osyr-factory-check.conf` | `Wants` da verificação da palavra-passe de fábrica ([[install-and-first-start]]) |
| `multi-user.target.d/10-osyr-bt-note.conf` | `Wants=osyr-bt-note.service`, o registo do adaptador Bluetooth em cada arranque ([[everyday-tools#net-bt]]) |
| `emergency.service.d/osyr-fallback.conf` | o recurso descrito em "As ranhuras" |

**O preset.** {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}} diz ao systemd que serviços
estão ligados por predefinição. Desliga o `sshd` (a pessoa da pen USB tem uma palavra-passe bem conhecida), os
serviços de sistema do [[glossary#pipewire|PipeWire]] (correm por pessoa) e o serviço próprio do CUPS (arranca a partir
do seu socket quando um programa o pede). Liga a firewall, o perfil de energia e o limite de potência do processador ([[diagnostics#power-limit]]), a sincronização da versão, a
verificação diária de atualizações, o `osyr-boot-ok`, o `osyr-boot-rearm` ([[updates#trial]]), a verificação da palavra-passe de fábrica, o
[[glossary#zram|zram]], a vigilância de erros de disco (`osyr-diskwatch`), o localizador de wifi (`osyr-wififind`, [[everyday-tools#wififind]]), a guarda do modelo e os dois sockets proxy
que arrancam os servidores de visão e de [[glossary#embedding|embeddings]] quando usados ([[model-server]]), o
temporizador da limpeza das chaves das pastas pessoais e a fusão de contas ([[people-and-homes]]), a verificação diária do outro navegador ([[the-box#other-browser]]), o Avahi e o socket
do CUPS.

## O que não é feito {#limits}

- A raiz **não é cifrada**. É uma cópia de uma imagem pública; não guarda nada pessoal, porque o estado pessoal é
  movido para `/home`. A forma de a cifrar também precisa de um initramfs e é um plano, não código.
- O kernel e o GRUB não são verificados no arranque: nada confirma que são os que foram instalados.
- O `grubenv` é um ficheiro simples na ESP, legível pelo root, e qualquer pessoa com root pode mudar que ranhura
  arranca.
