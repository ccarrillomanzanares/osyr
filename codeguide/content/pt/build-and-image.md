---
id: build-and-image
title: A construção: deste repositório até uma imagem
short: Construção e imagem
summary: Como o Buildroot, o defconfig, os nossos pacotes e os scripts de pós-construção transformam este repositório em osyr.img, e que verificações travam uma construção errada.
commit: c938481d
---

## Porque existe esta peça {#why}

O OSYR não é um programa que se instala noutro Linux. É um sistema operativo completo: um kernel, algumas centenas de
programas, os ficheiros em `/etc` e o modelo que lhe responde. Tudo isso tem de acabar numa única imagem de disco,
`osyr.img`, que se pode copiar para uma pen USB ou escrever num disco. E tem de acabar igual de cada vez, em qualquer
máquina que a construa, para que "a imagem da versão 0.60.0" signifique uma coisa exata.

O OSYR não faz isto de raiz. Usa o **Buildroot**, uma ferramenta existente que constrói um pequeno sistema Linux a
partir do código-fonte: descarrega cada programa, compila-o com um compilador partilhado e põe os resultados numa pasta
que passa a ser a raiz do novo sistema. Este repositório é a **árvore externa** (`BR2_EXTERNAL`) do
[[glossary#buildroot|Buildroot]]: uma pasta com as nossas adições que fica ao lado do Buildroot e não o altera. O
próprio Buildroot não está guardado aqui. O Makefile descarrega uma versão fixa dele (`BR_VERSION`, 2026.08.1) para
`build/buildroot` na primeira vez.

Tudo o que a construção produz vai para `build/output`, que não faz parte do git. O que o repositório guarda é a
receita, nestas peças:

| Peça | O que diz | Onde |
| --- | --- | --- |
| As opções escolhidas | que arquitetura, kernel, pacotes e disposição da imagem | {{file:configs/osyr_x86_64_defconfig}} |
| Os nossos pacotes | programas que o Buildroot não tem, ou tem de outra forma | {{dir:package/}}, {{file:Config.in}}, {{file:external.mk}} |
| Os nossos ficheiros | tudo o que entra no sistema tal como está: configurações, scripts, unidades | `board/osyr/rootfs-overlay/` (a sobreposição) |
| As nossas verificações e correções | o que corre sobre a raiz terminada, antes de ser empacotada | {{file:board/osyr/post-build.sh}} |
| A disposição do disco | como a raiz e a partição de arranque se tornam uma só imagem | {{file:board/osyr/genimage.cfg}}, {{file:board/osyr/post-image.sh}} |

## Começar uma construção: o Makefile {#makefile}

O {{file:Makefile}} é uma camada fina de atalhos sobre o Buildroot. Os que importam aqui:

| Comando | O que faz |
| --- | --- |
| `make` | Executa `scripts/disk-guard.sh` e depois o Buildroot com `-j` igual ao número de núcleos (`JOBS`). Na primeira vez, também configura. |
| `make model` | Executa {{file:scripts/download-model.sh}}: descarrega os modelos para `models/` (veja a secção "Modelos descarregados na construção" abaixo). |
| `make menuconfig`, `savedefconfig`, `linux-menuconfig` | Os menus do próprio Buildroot, para alterar a configuração. |
| `make qemu`, `make qemu-uefi` | Arranca `osyr.img` no QEMU (um computador virtual), em BIOS ou UEFI. |
| `make test`, `test-native`, `test-vm`, `test-install` | Executam `tests/run.py`: veja [[tests-and-bench]]. |
| `make prune` | Só liberta disco (veja "Espaço livre em disco" abaixo). |
| `make clean` | Apaga `build/output`, não o Buildroot descarregado. |

A construção lê o ficheiro `build/output/.config`. Esse ficheiro é feito a partir do [[glossary#defconfig|defconfig]], e
o Makefile refá-lo sempre que {{file:configs/osyr_x86_64_defconfig}} é mais recente. Um comentário no Makefile explica
porquê: um pacote ativado no defconfig, uma vez, não chegou à imagem porque o `.config` antigo foi mantido.

## O defconfig: as escolhas {#defconfig}

Um **defconfig** é a forma curta de uma configuração do Buildroot: apenas as opções que diferem das predefinidas.
{{file:configs/osyr_x86_64_defconfig}} lê-se de cima para baixo como a lista de decisões. As principais:

- **x86-64 de base.** O sistema é compilado para o PC de 64 bits mais simples, por isso arranca em qualquer computador de
  64 bits. A velocidade da IA vem de outro lado: veja o llama.cpp em [[build-and-image#externalmk|external.mk]].
- **systemd** como sistema de init (`BR2_INIT_SYSTEMD`), o programa que arranca cada serviço.
- **Endurecimento da construção:** programas independentes da posição, RELRO completo, [[glossary#protector|protetor]]
  de pilha forte e fortify de nível 2 (`BR2_PIC_PIE`, `BR2_RELRO_FULL`, `BR2_SSP_STRONG`, `BR2_FORTIFY_SOURCE_2`). As
  predefinições do Buildroot já davam quase tudo; ficam escritas para que uma nova predefinição não possa retirar
  nenhuma sem uma alteração visível.
- **Uma pasta por pacote** (`BR2_PER_PACKAGE_DIRECTORIES`): o Buildroot constrói vários pacotes ao mesmo tempo, cada um
  na sua própria cópia das suas dependências. É rápido e causa o único problema contra o qual a construção tem de se
  proteger: veja [[build-and-image#stale|Cópias antigas]].
- **Kernel 6.18.10**, com a nossa configuração (próxima secção), **GRUB** para BIOS e UEFI, e a **raiz ext4** de
  7168 MB (`BR2_TARGET_ROOTFS_EXT2_SIZE`) com a etiqueta `osyr-root`.
- **Por onde entram os nossos ficheiros:** `BR2_ROOTFS_OVERLAY` (a sobreposição), `BR2_ROOTFS_USERS_TABLES`
  ({{file:board/osyr/users.txt}}), `BR2_ROOTFS_DEVICE_TABLE` (a tabela do Buildroot e
  {{file:board/osyr/permissions.txt}}), e os dois scripts `BR2_ROOTFS_POST_BUILD_SCRIPT` e
  `BR2_ROOTFS_POST_IMAGE_SCRIPT`.
- **Colagem delimitada** no [[glossary#readline|readline]] (`BR2_PACKAGE_READLINE_BRACKETED_PASTE`), para que uma
  quebra de linha colada não execute um comando ([[desktop#editkeys]]).
- **Locales:** são geradas sete línguas (`BR2_GENERATE_LOCALE`), as mesmas sete do resto do OSYR.
- **O navegador** ([[build-and-image#browser|OSYR Browser]]): `BR2_PACKAGE_OSYR_BROWSER` e
  `BR2_PACKAGE_OSYR_BROWSER_EXT`, as bibliotecas de que precisa e que a imagem não tinha (GTK 3 com Wayland e X11, três
  pequenas bibliotecas X, os ícones Adwaita do GTK), o módulo PKCS#11 do cofre para certificados pessoais
  (`BR2_PACKAGE_OSYR_VAULT_PKCS11`) e `BR2_STRIP_EXCLUDE_DIRS`, para que o `strip` do Buildroot deixe a pasta do
  navegador tal como foi fixada.
- **Bibliotecas que antes vinham com o antigo motor do navegador** (v0.77.0): o `cog` e o WPE WebKit, o motor do
  navegador que o OSYR tinha antes, saíram da configuração. Algumas das suas bibliotecas também serviam a outros
  programas, por isso agora são nomeadas quatro: `BR2_PACKAGE_NGHTTP2` (HTTP/2) e `BR2_PACKAGE_LIBPSL` (a lista de sufixos
  públicos, que diz que cookies um site pode definir) para o `curl` e o `git`, `BR2_PACKAGE_BROTLI` (compressão: `curl`,
  `git`, as fontes WOFF2 do FreeType, GnuTLS, libass) e `BR2_PACKAGE_DAV1D` (vídeo AV1 no `ffmpeg` e no `mpv`).
- **Uma ferramenta para os testes** (`BR2_PACKAGE_HOST_OSYR_QJS`): {{dir:package/osyr-qjs/}} constrói uma pequena
  shell de JavaScript só para a máquina de compilação (QuickJS por trás de `osyr-qjs.c`, instalada como
  `build/output/host/bin/osyr-qjs`; nada entra na imagem). Nela se testa o JavaScript da extensão do navegador
  ([[tests-and-bench]]).

## A configuração do kernel {#kernel}

O kernel Linux tem milhares de opções. {{dir:board/osyr/kernel/}} contém dois ficheiros:

- `kernel_base.config`: uma configuração completa (cerca de 10 000 linhas), a configuração do próprio Ubuntu para PC de
  64 bits (kernel 6.11), gerada a partir dos ficheiros do Ubuntu e não editada à mão. Os seus controladores são
  **módulos**, ficheiros de controladores que o kernel carrega quando vê o hardware.
- {{file:board/osyr/kernel/osyr.fragment}}: apenas o que o OSYR altera por cima, com a razão ao lado de cada linha.
  O Buildroot junta o fragmento à base (`BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES`).

A regra do fragmento está escrita no topo: os controladores não são listados aí, exceto o que é preciso para montar a
raiz **sem initramfs** (o pequeno primeiro sistema que outros Linux usam para encontrar o disco). O OSYR não tem
nenhum, por isso tudo o que encontra o disco tem de fazer parte do próprio kernel: SATA, NVMe, armazenamento USB, os
controladores USB, ext4 e VFAT. Os comentários registam as falhas que ensinaram isto ("uma raiz numa pen USB nunca
aparece" sem `xhci-pci`). O resto do fragmento é de três tipos: definições de velocidade para a IA local (preempção
voluntária, 1000 Hz, páginas grandes a pedido), as peças de que depende a segurança do sistema ([[glossary#fscrypt|fscrypt]]
para as pastas pessoais cifradas, dm-crypt, [[glossary#seccomp|seccomp]]) e "endurecimento que não custa nada" (sem
FireWire, sem `/proc/kcore`, DMA estrito, sem debugfs).

**Hyper-V (experimental).** Desde a v0.61.0 o fragmento tem um bloco para executar o OSYR como convidado do Microsoft Hyper-V; o projeto não o testou num Hyper-V real. A configuração base vem do Ubuntu, onde `CONFIG_HYPERV` tem três estados (desligado, módulo, dentro do núcleo); aqui é sim ou não, por isso as linhas `=m` do Hyper-V da base perdiam-se sem aviso. O fragmento põe `CONFIG_HYPERV=y` (dá o VMBus, o barramento com que o Hyper-V mostra os dispositivos ao convidado) e inclui no núcleo o disco SCSI sintético (`CONFIG_HYPERV_STORAGE=y`): sem initramfs, o controlador do disco tem de fazer parte do núcleo. Isso exige também `CONFIG_SCSI_FC_ATTRS=y`, porque as regras do núcleo não deixam um estar incluído enquanto o outro é módulo. Rede, teclado, rato, vídeo (`hyperv_drm`; o controlador de framebuffer antigo está desligado), desligar e hora, balão de memória, PCI e vsock continuam módulos carregados pelo udev. O `scripts/publish.sh hyperv` faz a transferência a partir da imagem publicada ([[updates#publishing]]).

## Os nossos próprios pacotes {#packages}

O Buildroot conhece centenas de programas. Os que não tem, ou tem de outra forma, estão em {{dir:package/}}: uma pasta
por programa, cerca de trinta ([[glossary#greetd|greetd]], llama-cpp-asr, sherpa-onnx, [[glossary#swaylock|swaylock]],
[[glossary#baresip|baresip]] e mais). Este capítulo explica como se faz um pacote; para que serve cada um é explicado
pelo capítulo que o lista.

Um pacote é uma pequena pasta, por exemplo {{dir:package/greetd/}}:

- `Config.in`: a entrada de menu (`BR2_PACKAGE_GREETD`), o seu texto de ajuda e o que precisa (`depends on`,
  `select`).
- `greetd.mk`: a receita. Indica a versão, onde obter o código-fonte (`GREETD_SITE`), a licença, as dependências, e
  termina com uma linha que diz que tipo de pacote é (`generic-package`, `cargo-package`...). A receita pode
  acrescentar passos, como faz `osyr-pam-home.mk` com `OSYR_PAM_HOME_BUILD_CMDS`.
- `greetd.hash`: a soma de verificação do código-fonte descarregado. O Buildroot recusa uma transferência que não
  coincida.
- Por vezes, correções (ficheiros `0001-...patch` na pasta do pacote). O `llama-cpp-asr` não tem nenhuma: constrói só o servidor, no seu próprio prefixo `/opt/asr`.

Um pacote cujo código-fonte está neste repositório usa `SITE_METHOD = local`: {{dir:package/osyr-pam-home/}} constrói o
ficheiro C que está na sua própria pasta `src/`.

Dois ficheiros fazem o Buildroot ver as pastas. {{file:Config.in}} lista o `Config.in` de cada pacote numa linha
`source` cada, e tem de ser editado à mão quando se acrescenta um pacote (o seu primeiro comentário di-lo).
{{file:external.desc}} dá à árvore o seu nome, `OSYR`, de que é feita a variável `BR2_EXTERNAL_OSYR_PATH`. Depois, um
pacote liga-se com uma linha `BR2_PACKAGE_..=y` no defconfig.

## external.mk: alterar os pacotes do próprio Buildroot {#externalmk}

O {{file:external.mk}} é lido pelo Buildroot depois de todas as receitas de pacotes. Primeiro inclui todos os
`package/*/*.mk` nossos e depois acrescenta opções a pacotes que o Buildroot já tem, sem os copiar. As suas
alterações:

- **llama.cpp** (o programa que corre o modelo) é construído com `GGML_CPU_ALL_VARIANTS` e `GGML_BACKEND_DL`: em vez de
  um programa, traz uma família de pequenas bibliotecas, uma para cada geração de CPU (AVX1 num AMD antigo, AVX-512
  num Intel novo). No arranque, o programa escolhe a mais rápida que o CPU consegue correr. É assim que uma construção
  de base continua a ser rápida. O backend Vulkan (placa gráfica) precisa do compilador de shaders `host-shaderc`, que
  o `external.mk` também encomenda. O [[model-server]] explica como o modelo corre depois.
- **foot** (o terminal): `FOOT_OSYR_URL_LABELS`, um gancho pós-patch do mesmo tipo, aplica os quatro patches em
  {{dir:board/osyr/patches/foot}}: dois para as etiquetas de salto do modo URL ([[desktop#small]]) e dois para copiar e
  para selecionar com o rato ([[desktop#editkeys]]). Um foot construído antes deles precisa de `make foot-dirclean`.
- **wmenu** (as perguntas no topo do ecrã): `WMENU_OSYR_KEYMAP` aplica os dois patches em
  {{dir:board/osyr/patches/wmenu}}: um para que não rebente quando o teclado que o arrancou já não existe, outro para
  as teclas de edição ([[desktop#editkeys]]). Uma construção mais antiga precisa de `make wmenu-dirclean`.
- **bash**: `BASH_OSYR_SYSTEM_BASHRC` aplica {{dir:board/osyr/patches/bash}}, que faz com que todas as shells
  interativas leiam `/etc/bash.bashrc`. Vai a par do `BR2_PACKAGE_READLINE_BRACKETED_PASTE` do defconfig; uma
  construção mais antiga precisa de `make bash-dirclean` e de `make readline-dirclean`.
- **SQLite** com pesquisa de texto completo (`-DSQLITE_ENABLE_FTS5`), de que a pesquisa de documentos precisa e que o
  Buildroot não oferece.
- **CUPS e SANE** (impressão e digitalização) são reduzidos depois da instalação: páginas web, backends e o daemon de
  digitalização em rede são apagados, ficando só a impressão e a digitalização sem controladores.
- **Os pontos de controlo do llama-server** (v0.72.0): `LLAMA_CPP_OSYR_CHECKPOINTS`, um gancho
  pós-patch, aplica os patches de {{dir:board/osyr/patches/llama-cpp}} (hoje um: os pontos de controlo do contexto de uma ranhura
  são largados juntamente com o seu prompt) com o `APPLY_PATCHES` do Buildroot, da mesma maneira que as outras pastas de patches
  em `board/osyr/patches/`. Um llama.cpp construído antes de o patch existir precisa de `make llama-cpp-dirclean`. O que o patch
  corrige está em [[model-server#saved-prompts]].
- **Firmware** para um chip wifi é acrescentado à lista do Buildroot.

## OSYR Browser: compilado à parte, fixado pelo hash {#browser}

O navegador do OSYR é o **OSYR Browser**, a nossa própria compilação do código-fonte do Firefox ESR (as versões de
suporte prolongado) da Mozilla, com o nome e os desenhos do OSYR. Não está associado à Mozilla nem tem o seu aval. O
Buildroot não o compila: tem a sua própria receita, {{dir:browser-build/}}, e a construção da imagem só instala o
resultado.

- **A receita.** {{file:browser-build/build.sh}} compila dentro de um contentor. Verifica a assinatura OpenPGP da Mozilla
  no código-fonte com uma chave fixada, e depois o SHA-512; os compiladores que descarrega estão fixados em
  `browser-build/toolchains.lock`. Os patches de {{dir:browser-build/patches}} e os ficheiros de
  `browser-build/branding/osyr/` mudam o nome, os desenhos e alguns valores predefinidos. O resultado é um tarball,
  `osyr-browser-<version>-<number>.tar.xz`, e um `.json` que diz a partir de quê foi compilado.
  `browser-build/README.md` tem os pormenores e indica onde ficam marcas da Mozilla.
- **O pacote.** {{file:package/osyr-browser/osyr-browser.mk}} indica a versão da Mozilla
  (`OSYR_BROWSER_MOZILLA_VERSION`, 153.9.0esr) e o nosso número (`OSYR_BROWSER_RELEASE`, 4). O Buildroot procura os dois
  ficheiros na sua pasta de descargas e depois em `https://ccmai.org/osyr/releases/browser`, e recusa-os se os SHA-256 não
  coincidirem com `osyr-browser.hash`. O navegador vai para `/usr/lib/osyr-browser`, sem ligação em `/usr/bin` (é o
  lançador do OSYR que o arranca); `release.json`, a licença (MPL-2.0) e uma nota que diz onde está o código-fonte vão
  para `/usr/share/osyr/browser/`.
- **A extensão do Falken.** {{file:package/osyr-browser-ext/osyr-browser-ext.mk}} empacota
  `package/falken-browser-ext/firefox/src` e `reader.js` num único XPI com
  {{file:package/falken-browser-ext/firefox/pack.py}}, os mesmos bytes em qualquer máquina, e põe-no na pasta
  `browser/extensions/` do navegador. Não depende do pacote do navegador: com uma pasta por pacote, uma dependência traria
  atrás uma cópia antiga do navegador inteiro. O próprio `falken-browser-ext` já não é um pacote, são só estas fontes
  ([[falken-apps#firefox]]).
- **A verificação.** Depois o {{file:board/osyr/post-build.sh}} corre o {{file:scripts/check-osyr-browser.py}} (passo 8
  [[build-and-image#postbuild|das verificações]]).

## A sobreposição e as duas tabelas {#overlay}

A **sobreposição** (overlay) é uma pasta, `board/osyr/rootfs-overlay/`, copiada para a raiz do novo sistema depois de
todos os pacotes estarem instalados. Um ficheiro em `rootfs-overlay/etc/foo` passa a ser `/etc/foo`. Quase todos os
programas, unidades, definições e páginas do OSYR estão na sobreposição. Por isso, os outros capítulos deste guia
mostram esses ficheiros como estão num sistema em funcionamento.

Duas tabelas tratam do que uma cópia de ficheiros não consegue dizer:

- {{file:board/osyr/users.txt}} lista as contas e os grupos da imagem, uma linha cada: nome, uid, grupo, gid,
  palavra-passe, pasta pessoal, shell, grupos extra. Cria a única pessoa da pen USB, `osyr`, com o número fixo 1000 (um
  número abaixo de 1000 faria o logind tratá-la como conta de sistema); o grupo `osyr-people`, número 990, a que se
  junta cada pessoa do computador ([[people-and-homes]]); a conta do ecrã, `osyr-greeter`, sem palavra-passe, sem
  pasta pessoal e sem shell ([[login-and-session]]); e a conta do localizador de wifi, `osyr-wififind`, uma conta de sistema em nenhum grupo (um ficheiro de política D-Bus deixa-a chamar só o que usa), também sem palavra-passe, pasta pessoal nem shell ([[everyday-tools#wififind]]); e `osyr-firefox`, número 971, a conta do instalador do navegador das versões v0.69.0 a v0.76.0 (agora o navegador vem na imagem): ainda é dona de `/home/.osyr/firefox`, de que a ranhura anterior precisa se o computador voltar a ela. Ninguém está nos grupos `audio`, `video` ou `render`: a pessoa que
  está no ecrã recebe a placa de som, a câmara e a GPU através do logind.
- {{file:board/osyr/permissions.txt}} define donos e modos. A construção corre sem root, por isso não pode fazer
  `chown`; a tabela é aplicada quando a imagem é empacotada. Torna `unix_chkpwd` setuid (o bloqueio de ecrã precisa
  disso), mantém o token de diagnóstico legível só pelas pessoas (grupo 990), põe a pasta pessoal da pessoa da pen USB
  em 0700 e **retira o setuid** aos programas que não precisam dele (`chfn`, `chage`, `newgrp`, o próprio BusyBox,
  `passwd`...). Cada linha traz a sua razão. `tests/hardening_cases.py` lê a lista.

{{file:board/osyr/busybox.fragment}} é a mesma ideia para o BusyBox, o pequeno conjunto de comandos básicos: ativa
`chpasswd` (o programa do primeiro arranque define uma palavra-passe sem a pôr numa linha de comandos) e `tar` com
`-z`, `-j` e `-J`, porque as pessoas e os modelos escrevem `tar -czf` primeiro.

## post-build.sh: as verificações sobre a raiz terminada {#postbuild}

O Buildroot executa {{file:board/osyr/post-build.sh}} quando a pasta raiz está completa e antes de ser empacotada.
Faz dois trabalhos: termina o sistema e **pára a construção quando algo está errado**. As verificações existem porque
cada uma apanhou uma imagem real construída mal. Mais ou menos pela ordem do script:

1. **Fins de linha e modos.** Os scripts editados no Windows podem chegar com fins de linha CRLF, e a sua primeira
   linha falha então. O script remove `\r` dos programas `osyr`, dos ficheiros Python do pacote `osyr` e do perfil da
   shell, e só depois define o bit de execução. Os programas compilados são ignorados nesta passagem: remover bytes
   0x0d estragou um nas versões 0.54 e 0.55. As pastas `__pycache__` antigas são apagadas. Também instala `scripts/sign-release.sh` como `/usr/lib/osyr/sign-release.sh` ([[updates#publishing]]). Também apaga os ficheiros do antigo atualizador do navegador (retirado na v0.77.0) que uma pasta de construção guardada de uma versão anterior ainda teria, porque a sobreposição é copiada sobre o destino sem apagar. Depois **interrompe a compilação se o antigo motor do navegador ainda estiver no destino** (`cog`, `cogctl`, `WPEWebDriver`, `libcog*`, `libwpe*`, `libWPE*` ou `wpe-webkit-*` em `/usr/bin` ou `/usr/lib`). O Buildroot não apaga os ficheiros de um pacote retirado da configuração, por isso uma pasta de compilação feita antes da v0.77.0 não pode ser reutilizada: a primeira compilação parte de um destino limpo (`make clean` e depois `make`).
2. **Os ficheiros de shell de cada pessoa.** Copia `usr/share/osyr/skel/` para `/home/osyr` (a pessoa da pen USB) e
   para `/etc/skel` (com o que começa a pasta pessoal de cada nova pessoa). Pára se faltar `/etc/skel/.bash_profile`.
   Veja [[install-and-first-start]].
3. **As variantes de CPU do llama.cpp** são movidas para `/usr/lib/ggml`, onde o programa as procura. Se não encontrar
   nenhuma, avisa que se deve verificar o `external.mk`.
4. **Os modelos** (veja [[build-and-image#models|Modelos]]). O modelo de voz é verificado: o script lê os nomes de ficheiro e as somas SHA-256 fixados em `scripts/download-model.sh` e copia os dois ficheiros para `/usr/share/osyr/models/stt`. Se um falta ou tem a soma errada, a construção pára, porque uma imagem sem eles não consegue ouvir de todo. `OSYR_NO_STT=1` constrói uma imagem de desenvolvimento sem eles, com um aviso.
5. **O SQLite tem FTS5.** Se a biblioteca não tiver `fts5vocab`, a construção pára.
6. **O systemd foi construído com ACL.** A verificação procura ` +ACL ` na biblioteca do systemd e a regra `uaccess`
   em `73-seat-late.rules`. Sem elas ninguém tem som, câmara nem GPU. Caso contrário, a construção pára.
7. **Sem cópias antigas** de nenhum pacote reconstruído: executa `scripts/per-package-stale.py` e pára se falhar.
8. **O OSYR Browser está completo.** Se o navegador estiver ativado, o script volta a deixar `/usr/lib/osyr-browser` igual ao pacote desempacotado (o passo RPATH do Buildroot tinha reescrito uma biblioteca), mantendo o XPI do Falken, e corre o {{file:scripts/check-osyr-browser.py}}. A construção pára se a pasta não for exatamente isso; se faltar uma biblioteca ou uma versão de símbolo de que o navegador precisa (também as que só carrega em funcionamento, para imagem, som e vídeo); se a extensão, `release.json`, o ficheiro de políticas ou o manifesto de mensagens nativas faltar ou não concordar com o resto; ou se o módulo PKCS#11 do cofre não estiver configurado.
9. **/home só tem `osyr`.** O `/home` do alvo só pode conter a pasta da pessoa da pen USB. Qualquer outra coisa é um
   resto (um programa de teste escreveu uma vez uma pasta perdida ali e foi parar a uma imagem), e a construção pára
   indicando-a. A verificação só olha; não apaga nada (`tests/buildchecks_cases.py`). A mesma verificação pára a construção perante uma entrada inesperada no topo do alvo (uma pasta perdida como um `/h` vazio, ou oculta; só é permitido o que o Buildroot e esta árvore ali põem) e perante qualquer pasta `/run/user`, porque a pasta de sessão de ninguém é distribuída.
10. **As pastas de tipos de letra ficam com a data de agora**, para que a cache de tipos de letra de cada pessoa seja
   lida de novo depois de uma atualização.
11. **A versão.** Lê a entrada mais recente de `web/changelog.html` (por exemplo `v0.60.0`). Se o commit tiver uma
   etiqueta `v*` com um número diferente, a construção pára: há uma única fonte de verdade. Escreve a versão, o commit,
   a data e se a árvore estava limpa (`DIRTY=`) em `/etc/osyr/build-info`, e põe o nome e a versão do OSYR no
   `os-release`. O atualizador de código parte desse commit ([[updates]]).
12. **O token de diagnóstico.** Se `local/diag.token` existir (não está no git) é instalado; se não, é criado um
    ficheiro vazio e o script avisa que os relatórios não podem ser enviados.
13. **Som.** Ligações que arrancam o PipeWire (o servidor de som) com a sessão de cada pessoa, e o antigo daemon
    PulseAudio desligado.
14. **Serviços e segurança.** Ativa o serviço do modelo, a limpeza dos ficheiros linger, o `cron`, e os serviços de
    rede e de Bluetooth; mascara o socket de impressão (encontrado aberto num teste); faz `/etc/resolv.conf` apontar
    para o systemd-resolved; escreve uma regra de firewall para que só o Avahi possa enviar mDNS; torna o SSH só por
    chaves e sem início de sessão de root, caso alguma vez seja ligado (está desligado); e garante que o `sudo` lê
    `/etc/sudoers.d`.
15. **GRUB.** Apaga o `grub.cfg` genérico do Buildroot, que confundia a procura do nosso.
16. **As opções do kernel.** Copia as linhas `CONFIG_` do kernel construído para `/usr/share/osyr/kernel.config`, para
    que uma atualização ou reversão possa recusar um sistema cujo kernel não consegue abrir as pastas pessoais
    cifradas ([[updates]]).
17. **GRUB para o disco interno.** Com `grub-mkimage` constrói um segundo GRUB, para BIOS e para UEFI, que procura
    `/osyr/grub/grub.cfg` em vez de `/boot/grub/grub.cfg` da pen USB. Ficam em `/usr/lib/osyr/boot`, e o
    `osyr-install` copia-os para o disco. Com uma pen e um disco instalado ligados, cada um arranca o seu próprio
    sistema. Veja [[boot-and-slots]] e [[install-and-first-start]].

## Modelos descarregados na construção {#models}

Um computador sem rede tem de ter, mesmo assim, um assistente, por isso os modelos estão **dentro da imagem**. São
grandes de mais para o git (o `.gitignore` deixa-os de fora), por isso vivem na pasta {{dir:models/}}, onde só um
`.gitkeep` é seguido.

{{file:scripts/download-model.sh}} (`make model`) enche-a:

- o modelo de linguagem, Qwen3.5-4B em Q4_K_M, e o seu ficheiro de visão, guardado como
  `Qwen3.5-4B-mmproj-F16.gguf`, do Hugging Face;
- o modelo de reconhecimento de voz, Cohere Transcribe 2.0 Nano: o descodificador (Q4_K_M, 54 MB) e o codificador de áudio (`mmproj-...Q8_0.gguf`, 383 MB) em `stt/`, fixados a um commit do repositório ggml-org e verificados por SHA-256;
- o modelo de embeddings para a pesquisa de documentos (`embed/granite-embedding-107m-multilingual-Q8_0.gguf`);
- uma voz Piper para cada uma das sete línguas, em `piper/<língua>/`, escolhidas com licenças que permitem qualquer
  uso.

A sua função `get` salta um ficheiro que já lá esteja, retoma com `curl -C -` e, quando há soma de verificação
(`sha256`), apaga a transferência se não coincidir. As vozes Piper levam as suas somas na lista `PIPER_VOICES`.

A imagem leva **um** modelo de agente: o que `etc/osyr/llama.conf` indica em `MODEL=` e `MMPROJ=`. Neste commit é o
`Qwen3.5-4B-osyr-p5-Q4_K_M.gguf` com ajuste fino, que `make model` não descarrega (vem das execuções de treino). Se o
modelo indicado não estiver em `models/`, o `post-build.sh` copia os ficheiros `.gguf` que encontrar e escreve um
aviso, e o serviço do modelo escolhe um sozinho. O modelo do agente é a maior parte da imagem. Veja [[model-server]].

## Cópias antigas nas pastas por pacote {#stale}

Com uma pasta por pacote, cada pacote constrói-se numa cópia das suas dependências. Quando o Buildroot reconstrói uma
biblioteca, renova a pasta da própria biblioteca, mas cada pacote que depende dela mantém a cópia **antiga**. No fim,
o Buildroot junta todas as pastas na raiz final, por ordem alfabética, por isso a cópia antiga do último pacote pode
ganhar. Isto aconteceu: o SQLite sem FTS5 foi entregue em duas versões; e o systemd foi reconstruído com suporte de ACL,
mas a imagem ficou com a cópia antiga que ainda tinham outros 59 pacotes, pelo que a imagem de teste não tinha
microfone nem câmara.

{{file:scripts/per-package-stale.py}} encontra isto. Lê a lista de ficheiros instalados de cada pacote e, para cada
ficheiro que exatamente um pacote instalou, compara-o com a cópia na pasta de cada um dos outros pacotes. Um ficheiro
diferente, ou um tipo de coisa diferente, é antigo. Escreve cada um e termina com 1. Com `--fix` substitui o ficheiro
antigo pelo ficheiro do dono (como ficheiro novo: as pastas partilham ficheiros por ligações físicas, e escrever
através de uma alteraria as outras). Nunca escreve através de uma ligação que saia da pasta. Verifica só o destino,
porque só o destino chega à imagem. Depois de `--fix`, execute `make` outra vez.

## Espaço livre em disco {#guard}

Uma construção completa usa cerca de 80 GB, e o disco já se encheu a meio de uma construção.
{{file:scripts/disk-guard.sh}} corre antes de cada `make`:

1. Apaga o que pode ser refeito e já não se usa: pastas de construção de pacotes que já não existem ou mudaram de
   versão (encontradas com o `show-info` do Buildroot), imagens antigas em `build/` que não são nem a publicada nem a
   atual, cópias de versões anteriores exceto a última, cópias antigas da web exceto as três últimas, e as pastas de
   trabalho de uma conversão VirtualBox interrompida.
2. Exige espaço livre: `OSYR_MIN_FREE_GB`, 30 GB quando `build/output/build` existe, 100 GB para uma construção de
   raiz. Se houver menos, a construção não arranca e o script lista os maiores itens.

`make prune` executa só o passo 1.

## A construção semanal {#weekly}

*Novo na v0.72.0: scripts do projeto; nada na imagem depende deles.* Dois programas correm
no servidor de construção, como unidades de utilizador da conta de construção (unidades em {{dir:scripts/weekly/}}; nada as
instala, o `docs/WEEKLY-BUILD.md` diz como as ligar e desligar). Não fazem parte da imagem. O desenho está nesse documento;
isto é o mapa do código.

- {{file:scripts/weekly-review.py}} corre todos os dias às 06:00 (`osyr-weekly-review.timer`). Para cada pacote da imagem
  e para o que o OSYR fixa fora do Buildroot (o próprio Buildroot, o kernel, OSYR Browser, os modelos) obtém a versão
  pelo próprio `make show-info` do Buildroot numa pasta temporária, a versão mais recente a montante e os CVE conhecidos,
  e escreve `review.json` e `review.txt` em `~/.local/state/osyr-weekly`. Só lê a árvore. Com `--mail-on-change` só envia
  correio quando algo novo precisa de atenção.
- {{file:scripts/weekly-build.py}} corre aos domingos às 23:00 (`osyr-weekly-build.timer`). Aplica sozinho apenas
  atualizações **seguras**: uma versão pontual do Buildroot da mesma série cuja etiqueta git assinada se verifica contra as
  chaves listadas em {{file:scripts/weekly/trusted-signers.txt}} e cuja árvore nova não altera nenhuma opção, pacote,
  licença ou hash em que confiamos, e um nível de patch do kernel cujo sha256 vem da lista assinada do kernel.org. Tudo o
  resto é só relatado como "precisa de uma pessoa". Trabalha num ramo `weekly-YYYYMMDD`, constrói, arranca a imagem no
  QEMU e envia o relatório por correio. Se algo falhar, reconstrói a pasta até ao último commit bom. Nunca publica, assina,
  envia nem junta.
- O **OSYR Browser** é o terceiro tipo de atualização segura: uma versão ESR mais recente com o mesmo número principal,
  ou uma alteração em `browser-build/`. A tarefa de domingo compila-o primeiro, num contentor sem root
  ({{file:scripts/weekly/osyr-weekly-browser.service}}), e depois regista a nova versão e os seus SHA-256 em
  `package/osyr-browser/`. Uma nova série principal, ou uma versão que falta em `toolchains.lock`, espera por uma pessoa.
  Quando o navegador não se consegue compilar, a imagem fica com o anterior e o relatório diz isso.
- {{file:scripts/weekly-guard.py}} é a pequena peça que o resto do repositório chama: diz se a construção semanal tem a
  pasta de construção (um bloqueio na pasta de estado, e o ficheiro `build/WEEKLY-BUILD-RUNNING`, que fica quando uma
  execução morre). O `scripts/publish.sh` chama-o para `img`, `vbox` e `hyperv` ([[updates#publishing]]) e o `tests/run.py`
  para `vm`, `install` e `all` ([[tests-and-bench#qemu]]); ambos param com o motivo quando sai com 1. A verificação de
  arranque da própria construção semanal passa o testemunho da execução (`OSYR_WEEKLY_TOKEN`), que a marca contém.

:::why
Uma construção de raiz demora horas e reescreve `build/output`, a pasta que o script de publicação e os testes da imagem
também usam. Um bloqueio e uma marca visível fazem de "ninguém mais usa a pasta entretanto" uma regra do código, não um
hábito, e uma execução que morreu deixa a marca, de modo que a pasta não é de confiança até uma pessoa a ter visto.
:::

## post-image.sh e genimage: a imagem {#image}

No fim, o Buildroot tem o ficheiro raiz ext4 (`rootfs.ext4`) e executa {{file:board/osyr/post-image.sh}}. Este prepara
a partição de arranque e depois chama a ferramenta `genimage` do Buildroot com {{file:board/osyr/genimage.cfg}}:

- A partição de arranque contém o GRUB do Buildroot para UEFI, o kernel `bzImage` e o `grub.cfg` do OSYR com `@ROOT@`
  substituído por `PARTUUID=a105a105-02` (a assinatura do disco mais a partição 2). O `grub.cfg` é escrito em **dois
  sítios**, `/boot/grub/` para BIOS e `/EFI/BOOT/` para UEFI: só com o do Buildroot, o UEFI dava ecrã preto.
- `genimage.cfg` faz uma imagem de disco que arranca tanto em BIOS como em UEFI (híbrida): o primeiro setor do GRUB
  (só os seus primeiros 440 bytes, para não tocar na assinatura do disco nem na tabela de partições), depois o núcleo
  do GRUB no espaço antes da primeira partição, uma partição FAT de 64 MB `OSYR_EFI` (tipo 0xEF) a 1 MB, e a raiz ext4
  como partição 2.

O resultado é `build/output/images/osyr.img`. O que o `grub.cfg` faz no arranque está em [[boot-and-slots]]. Publicar a
imagem e assiná-la é outro trabalho ([[updates]]); o mesmo vale para o dispositivo virtual do VirtualBox, que o
`scripts/publish.sh` faz.

:::why
Tudo o que pode ser verificado durante a construção é verificado aí, e a construção pára. Uma imagem errada de forma
silenciosa (sem pesquisa de texto completo, sem som, uma cópia antiga de uma biblioteca) é muito mais cara de encontrar
num computador do que de rejeitar aqui. A maioria das verificações do `post-build.sh` leva um comentário com a falha que
as causou.
:::
