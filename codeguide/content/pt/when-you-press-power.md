---
id: when-you-press-power
title: O que acontece quando prime o botão de ligar
summary: Do firmware ao ecrã de início de sessão, passo a passo: o GRUB, o kernel, o systemd, o /home cifrado, o estado da máquina e o início de sessão no tty1.
commit: 2e7aa764
---

Este percurso segue um arranque do computador, do botão de ligar ao ecrã de início de sessão. Há dois casos, e os
passos dizem de qual falam: **a pen USB**, e **um disco instalado** (que pode ter um `/home` cifrado).
Cada passo nomeia o programa a negrito. As peças são explicadas em [[boot-and-slots]] e
[[install-and-first-start]]; o último passo passa o testemunho a [[when-you-log-in]].

## Firmware e GRUB {#grub}

1. O **firmware** (BIOS ou UEFI) procura algo para arrancar. Num computador BIOS lê o primeiro setor do disco,
   que contém o início do [[glossary#grub|GRUB]] (`boot.img`), e esse carrega o núcleo do GRUB a partir do espaço mesmo antes da partição 1. Num computador
   UEFI arranca `EFI/BOOT/BOOTX64.EFI` a partir da partição FAT. A imagem tem ambos, por isso a mesma pen funciona em qualquer um
   ([[build-and-image#image]]).
2. O **GRUB**, o carregador de arranque, encontra os seus próprios ficheiros com o texto que tem embutido. O GRUB da pen procura
   `/boot/grub/grub.cfg` ({{file:board/osyr/grub-embed.cfg}}); o GRUB do disco instalado procura `/osyr/grub/grub.cfg`
   ({{file:board/osyr/grub-embed-disk.cfg}}), para que os dois nunca se misturem quando ambos estão ligados.
3. Na **pen**, o GRUB lê {{file:board/osyr/grub.cfg}}. O menu está escondido e o tempo limite é 0, por isso arranca logo a entrada "OSYR":
   o kernel `/boot/bzImage` da primeira partição, com `root=PARTUUID=a105a105-02`.
4. Num **disco instalado**, o GRUB lê o `grub.cfg` que {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}
   escreveu. Lê `slot` e `try` do `grubenv`. Se `try` está definido, usa essa ranhura **e limpa o `try` logo a seguir**, de modo que uma versão
   nova do sistema é experimentada só uma vez. Depois carrega `/boot/bzImage` da raiz escolhida (A ou B) com
   `root=PARTUUID=<signature>-02` ou `-03`, e `panic=10`. Se essa entrada não consegue carregar, o GRUB passa à outra raiz.

## O kernel {#kernel}

5. O **kernel Linux** arranca. O OSYR não tem [[glossary#initramfs|initramfs]], por isso os controladores precisos para encontrar o disco (SATA, NVMe, USB, ext4) estão
   embutidos no próprio kernel ([[build-and-image#kernel]]). Espera pelo dispositivo nomeado por `root=` (`rootwait`), monta-o
   em leitura e escrita, e arranca o **systemd** como primeiro programa.

## O systemd põe a máquina a funcionar {#systemd}

6. O **systemd** lê os ficheiros de unidades e a predefinição {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}}.
   A maior parte do que se segue arranca em paralelo; só a ordem escrita nas unidades é fixa.
7. **Num disco instalado cifrado**, o `cryptsetup` do systemd lê `/etc/crypttab`. **Pede a frase-chave de arranque** na
   consola (ou a [[glossary#recovery-key|chave de recuperação]]), pede de novo se for mal escrita, e abre o volume [[glossary#luks|LUKS]] como `/dev/mapper/home`. Depois o `/home`
   é montado (`nosuid,nodev`). Nada mais espera aqui por uma pessoa: esta é a frase-chave da casa, não um início de sessão.
8. O **osyr-zram** faz swap comprimido na RAM, metade da memória até 8 GiB, antes de o serviço do modelo arrancar.
9. O **osyr-growroot**, só na **pen**: se o dispositivo é maior do que a imagem, a segunda partição e o seu ext4 crescem para
   o preencher. Não faz nada num disco instalado nem quando a pen já está cheia. As suas verificações de segurança estão em
   [[boot-and-slots#growroot]].
10. O **osyr-private-state**, só num **disco instalado cifrado**, corre como parte de `sysinit.target`: depois de o `/home` estar aberto e
    antes de o journal, a wifi, o Bluetooth, o cron e o modelo arrancarem. Liga por bind as pastas de `/home/.osyr-state` a
    `/var/lib/iwd`, `/var/lib/bluetooth`, `/var/spool/cron`, `/var/log/journal` e à cache do modelo, movendo primeiro qualquer cópia deixada
    em claro. A condição da unidade é `osyr-private-state --check`, que procura `ENCRYPTED=yes` em `/etc/osyr/install.conf`
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}).
11. Arrancam os serviços normais: a firewall (antes de existir qualquer rede), os serviços de rede e Bluetooth, o `osyr-version-sync`
    (a etiqueta da versão), a verificação da palavra-passe de fábrica (deixa `/run/osyr/factory-password` se uma conta ainda tem
    a palavra-passe `osyr`), a limpeza que bloqueia as pastas pessoais das pessoas sem sessão iniciada, e o `cron`.
12. O **osyr-llama** inicia o servidor do modelo local ([[model-server]]) sem rede, a escutar só num socket privado. Os outros
    programas chegam a ele pela guarda, cujo socket o systemd também escuta a partir daqui. O modelo carrega em segundo plano:
    o início de sessão não espera por ele.
13. Num disco instalado, arranca o **osyr-boot-ok** (`osyr update image confirm`). Num arranque normal vê que a
    ranhura em execução já é a boa e termina logo. No arranque de teste de uma versão nova **espera** que uma pessoa
    inicie sessão, e só marca a ranhura nova como boa se o ambiente de trabalho e o modelo então funcionarem ([[updates]]). Se este arranque é um teste de uma versão nova e o sistema cai no modo de emergência, esse modo executa primeiro
    `osyr update image fallback`, que reinicia para a versão anterior ([[when-power-fails-during-update]]).

## O início de sessão no tty1 {#login}

14. O `getty@tty1` inicia o **osyr-getty** em vez do habitual `agetty` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}).
    Primeiro decide como iniciar sessão. Se **não há `install.conf` nem `/home` no fstab** (a pen), inicia o `agetty` com um
    início de sessão automático da pessoa `osyr`, e o ambiente de trabalho segue logo ([[login-and-session]]). Num **disco instalado**
    nunca inicia sessão sozinho: limpa as pastas pessoais, escreve a lista de pessoas e inicia o **greetd** com o ecrã de início
    de sessão gráfico. Se isso falha de qualquer maneira, recorre a um início de sessão de texto no [[glossary#tty1|tty1]].
15. No primeiro arranque, o primeiro início de sessão da pessoa executa o `osyr-firstboot` na primeira janela ([[install-and-first-start]]). O
    resto da história, da sua palavra-passe ao seu ambiente de trabalho, é [[when-you-log-in]].

:::note
Se o arranque anterior foi um **teste** de uma versão nova e não funcionou, o caminho de volta começa no passo 4:
o `try` já foi limpo, por isso o GRUB arranca o `slot`, a versão antiga e boa. É isto que protege o computador de uma atualização
má, e [[when-power-fails-during-update]] segue-o passo a passo.
:::
