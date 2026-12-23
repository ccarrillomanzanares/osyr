---
id: security-hardening
title: Endurecimento e osyr security status
short: Endurecimento e estado
summary: As proteções do próprio sistema (firewall, definições do kernel, regras do sudo, programas setuid, pastas privadas) e a verificação só de leitura que diz quais delas se mantêm.
commit: 9db4fdde
---

## Porque existe esta peça {#why}

Um computador com um assistente local que executa comandos, várias pessoas a partilhá-lo, e uma rede num café: cada uma
destas coisas é uma maneira de algo correr mal. Este capítulo trata das proteções do **próprio sistema**, as que estão
lá seja quem for que use o computador, e do comando que as verifica.

Dois trabalhos, mantidos separados de propósito:

1. **Definir as proteções.** Ficheiros de configuração simples na imagem: uma firewall, definições do kernel, regras para o `sudo`, uma
   lista fechada de programas que podem correr com direitos extra, regras de acesso ao microfone e à câmara.
2. **Dizer quais delas se mantêm.** O `osyr security status` lê o computador em funcionamento e relata uma pontuação e o que falha. Não
   altera nada, não pede nada, e nunca envia nada para fora.

O que protege o assistente (o que pode executar, quando lhe pergunta) é outro capítulo: [[guards]]. O que protege os
ficheiros de uma pessoa é [[people-and-homes]]. Este capítulo é o chão por baixo de ambos.

## A firewall {#firewall}

{{file:board/osyr/rootfs-overlay/etc/nftables.conf}} é o conjunto de regras do **nftables**, o filtro de pacotes do Linux. É
carregado por {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firewall.service}}, que arranca antes da rede
(`Before=network-pre.target`, sem dependências predefinidas), de modo que nunca há um momento com tudo aberto. A unidade
está ativada na lista de predefinições da imagem.

As regras, em palavras simples:

- Tudo pode **sair** (`chain output`, política accept).
- Na **entrada**, a política é **drop** (`chain input`). Deixa-se entrar: o loopback do próprio computador, as respostas a ligações
  abertas daqui (`ct state established,related`), alguns tipos de ICMP (os tipos de erro, e o ping devagar:
  5 por segundo), a descoberta de vizinhos do IPv6, os anúncios do router e as consultas de ouvintes multicast (o IPv6 não funciona
  sem eles), as respostas do servidor DHCP, e as respostas das impressoras e digitalizadores ao mDNS. Os pacotes com um estado de ligação
  inválido são largados.
- O **reencaminhamento** entre redes é largado (`chain forward`).
- Mais uma porta, **`share4`**: um conjunto de pares (sub-rede doméstica, porta) com um limite de tempo. O `osyr share` abre uma porta à
  rede doméstica enquanto corre, através de um pequeno programa root, e o kernel fecha-a sozinho quando o tempo acaba
  ([[sync-and-sharing]]).

A tabela chama-se `inet osyr`; o ficheiro começa com `destroy table inet osyr` e volta a fazê-la, de modo que recarregar nunca
toca nas regras de outros programas (contentores, uma VPN). Para abrir algo localmente, uma pessoa põe um ficheiro `*.nft` em
`/etc/nftables.d/` (veja {{file:board/osyr/rootfs-overlay/etc/nftables.d/README}}) e executa
`sudo systemctl reload osyr-firewall`. A unidade usa só algumas opções de caixa de areia (`NoNewPrivileges` e semelhantes) e
explica porquê: um erro nesta unidade é um computador sem firewall.

:::note
As chamadas não precisam de nada aberto aqui: o fornecedor de telefone envia as chamadas recebidas pela ligação que o OSYR abriu primeiro, e
isso é uma resposta, que a firewall deixa entrar ([[calls]]).
:::

## Definições do kernel e da rede {#sysctl}

{{file:board/osyr/rootfs-overlay/etc/sysctl.d/80-osyr-hardening.conf}} é lido no arranque pelo `systemd-sysctl`. Cada linha
tem um comentário que diz o que custa e o que impede. Os grupos:

| Grupo | Exemplos | O que impede |
| --- | --- | --- |
| o que o kernel diz aos programas | `kernel.kptr_restrict`, `dmesg_restrict`, `perf_event_paranoid` | um programa da pessoa aprender endereços ou registos do kernel |
| programa contra programa | `kernel.yama.ptrace_scope = 1`, `fs.suid_dumpable = 0`, `fs.protected_*` | ler a memória de outro programa, despejos de memória de programas privilegiados, truques com ligações e ficheiros em `/tmp` |
| carregar código no kernel | `unprivileged_bpf_disabled`, `kexec_load_disabled`, `sysrq = 0` | um programa carregar o seu próprio código no kernel, outro kernel, a tecla SysRq |
| rede | `accept_redirects = 0`, `send_redirects = 0`, `use_tempaddr = 2`, `ping_group_range` | um router desviar os pacotes deste computador; um endereço IPv6 estável que segue a pessoa; e mantém o `ping` a funcionar sem um programa setuid |

Cada chave existe no kernel da imagem (um teste lê o `.config` do kernel), por isso nenhuma tem um `-` à frente: uma chave em falta
deve ver-se no arranque, não ser ignorada. Os espaços de nomes de utilizador **não** estão desligados, de propósito: a caixa ([[the-box]]) precisa deles.

## Direitos de administrador: o sudo {#sudo}

No OSYR, uma pessoa que é administrador é membro do grupo `wheel`. Os ficheiros em
{{dir:board/osyr/rootfs-overlay/etc/sudoers.d/}} decidem o que o `sudo` lhe deixa fazer:

- `00-osyr-defaults`: as definições próprias do `sudo`, escritas por extenso para não dependerem do pacote. Um `secure_path` fixo,
  `env_reset`, `use_pty`, e uma palavra-passe recordada só para um terminal e no máximo 5 minutos (`timestamp_type=tty`,
  `timestamp_timeout=5`).
- `wheel`: `%wheel ALL=(ALL:ALL) ALL`. Um administrador pode fazer tudo, **com a sua palavra-passe**.
- `zz-osyr-*`: alguns comandos exatos que **não precisam de palavra-passe**, por grupo e nunca pelo nome da pessoa. Ordenam-se depois de
  `wheel` de propósito, porque o `sudo` aplica a última regra que corresponde, e a do `wheel` ganharia a elas.

| Ficheiro | Quem | O comando, e nada mais |
| --- | --- | --- |
| `zz-osyr-cron` | toda a gente (`%osyr-people`) | `osyr-crontab`, o crontab da própria pessoa |
| `zz-osyr-disk` | toda a gente | `osyr-automount eject *`, um disco montado para ela |
| `zz-osyr-firewall` | toda a gente | `nft list ruleset`, que só lê |
| `zz-osyr-power` | toda a gente | `systemctl suspend`, quando a bateria acaba |
| `zz-osyr-share` | toda a gente | `osyr-share-port open *` e `close *` |
| `zz-osyr-firefox` | toda a gente | `systemctl start --no-block osyr-firefox-update@person.service`: instala ou atualiza o outro navegador, com a sua própria conta ([[the-box#other-browser]]) |
| `zz-osyr-homekey` | toda a gente | `osyr-homekey passwd`, `recovery`, `status`: a palavra-passe e a frase da própria pessoa ([[people-and-homes]]) |
| `zz-osyr-settings` | toda a gente, e `wheel` | `osyr-settings-root` com uma primeira palavra fixa (abaixo) |

{{file:board/osyr/rootfs-overlay/etc/pam.d/sudo}} é a cópia própria do OSYR do ficheiro [[glossary#pam|PAM]] do sudo, sem a opção que
aceita uma palavra-passe vazia, e sem linha da chave da pasta pessoal: escrever uma palavra-passe no `sudo` nunca deve abrir a pasta pessoal de ninguém. A sua
linha `pam_wheel.so use_uid` quer dizer que só um membro de `wheel` (ou o root) pode passar a verificação de palavra-passe do `sudo`; as
regras sem palavra-passe acima saltam essa verificação.

### O auxiliar root para as definições {#settings-root}

`osyr-settings-root` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root}}) é um pequeno programa que
as pessoas podem executar como root através do `sudo` sem palavra-passe, e só com estes argumentos:

| Palavra | Quem | O quê |
| --- | --- | --- |
| `timezone AREA/CITY` | uma pessoa ou um administrador | aponta `/etc/localtime` para uma zona do tzdata da imagem |
| `lid suspend\|lock\|ignore` | uma pessoa ou um administrador | o que fechar a tampa faz quando está ligado à corrente (com bateria suspende sempre) |
| `power battery\|auto` | uma pessoa ou um administrador | o perfil de energia agora |
| `bt-reset` | uma pessoa ou um administrador | traz de volta um adaptador Bluetooth que desapareceu depois da suspensão (`osyr bt reset`, [[everyday-tools#net-bt]]): executa `osyr-bt-recover reset` e passa a sua única linha de JSON; nenhuma palavra de quem chama chega a esse programa |
| `login-look THEME ACCENT LANG KEYBOARD` | só por chamada de um administrador; caso contrário não faz nada e di-lo | a cópia do aspeto do ecrã de início de sessão |
| `llama-threads N\|default` | um administrador | threads para o modelo local |
| `power-limit WATTS\|default` | um administrador | o limite de potência sustentada do processador quando ligado à corrente: 1 a 3 algarismos ASCII ou `default`; executa `osyr sys power limit-apply --set`, que verifica os limites, guarda e aplica ([[diagnostics#power-limit]]) |
| `background pause\|resume` | um administrador | a verificação diária de atualizações em pausa durante 24 horas no máximo |

A regra do sudoers **nunca é o único cadeado**. O auxiliar verifica o chamador de novo a partir de `SUDO_UID` e dos ficheiros de contas
(`caller`; um nome dado como argumento nunca é de confiança), verifica cada palavra (uma zona tem de ser um ficheiro compilado real dentro
da pasta do tzdata, nunca uma ligação para fora dela), e imprime uma linha de JSON. É a razão pela qual uma pessoa pode mudar o fuso
horário sem ser administrador, e não pode mudar as threads do modelo nem o limite de potência do processador.

A verificação `admin.passwordless_rules` ([[security-hardening#status]] mais abaixo) tem as mesmas regras, palavra
a palavra, em `PEOPLE_RULES` e `WHEEL_RULES` de `secchecks.py`: uma regra acrescentada a `zz-osyr-settings` tem de ser
acrescentada também aí, ou a verificação falha. A v0.73.0 acrescentou `bt-reset` à primeira lista e `power-limit` à
segunda.

### Com que frequência o assistente pergunta {#sudo-password}

{{file:board/osyr/rootfs-overlay/etc/osyr/security.conf}} tem uma só linha, `SUDO_PASSWORD`: `always`, `task` ou `minutes`
(o predefinido: uma vez, e depois não de novo durante 5 minutos). É a frequência com que os comandos de administrador do *assistente* pedem a
palavra-passe. Muda-se com `osyr sys sudo`, que pede primeiro a palavra-passe, para que o assistente não possa enfraquecer o seu próprio
limite ([[guards]]).

A definição rege as ferramentas do assistente que escrevem ou editam ficheiros. Um comando de **shell** como administrador pede sempre a palavra-passe de novo, seja qual for o valor: quando acaba, tudo o que deixou a correr é parado e `sudo -k` faz o sudo esquecer a palavra-passe ([[guards#fence]]).

## Programas com direitos extra {#setuid}

Um programa com um bit **setuid** ou **setgid** corre com os direitos do seu dono, seja quem for que o inicie. É assim que o `sudo` funciona,
e também é assim que funcionam muitos ataques. Por isso a lista é fechada:
{{file:board/osyr/rootfs-overlay/usr/share/osyr/privileged-programs.txt}} nomeia os poucos que a imagem tem:
`newuidmap` e `newgidmap` (para contentores [[glossary#rootless|sem root]]), `sudo`, o auxiliar de arranque do D-Bus e o `unix_chkpwd` do PAM. O ficheiro
diz quais perderam o bit e quando (o `passwd`, por exemplo, na v0.60.0: a palavra-passe de uma pessoa é também a chave da sua pasta pessoal,
por isso só o `osyr-homekey` a muda). Uma linha nova precisa de uma razão escrita. Três coisas comparam a lista com a realidade: um
teste da imagem construída, um teste na imagem arrancada, e a verificação `admin.privileged_programs` no computador
em funcionamento.

## Dispositivos e pequenos ficheiros {#devices}

- {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/71-osyr-uaccess.rules}} marca os dispositivos de som, câmara e gráficos com
  `uaccess`: o [[glossary#logind|logind]] dá acesso à pessoa cuja sessão está ativa no ecrã e retira-o quando essa
  sessão não é a ativa. Assim as pessoas **não** são postas nos grupos `audio`, `video` ou `render`, e uma pessoa que
  não tem sessão iniciada, ou está bloqueada atrás da sessão de outra, não pode abrir o microfone nem a câmara.
- {{file:board/osyr/rootfs-overlay/etc/pam.d/sshd}} é o ficheiro SSH do [[glossary#buildroot|Buildroot]] com uma alteração: sem `nullok`, de modo que uma conta
  com palavra-passe vazia não pode iniciar sessão por SSH.
- {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-avahi.conf}} deixa qualquer pessoa *procurar* impressoras e digitalizadores
  através do Avahi, mas só o root pode *publicar* um serviço: um programa da pessoa não pode anunciar nada na rede
  local.

## Pastas que os programas fecham {#folders}

**Pastas próprias.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ownfolders.py}} conhece as pastas próprias do OSYR e do Falken
numa pasta pessoal (`FOLDERS`, como `.config/osyr`). O `makedirs` faz cada pasta que cria com o modo 0700 (o `os.makedirs` do Python dá o modo
só à última). O `close` corre como root a partir do `osyr-getty` em cada arranque e fecha as que uma versão mais antiga deixou abertas.
Abre cada pasta pelo nome a partir da pasta pessoal aberta, nunca seguindo uma ligação, e altera
o modo através da pasta aberta: uma ligação posta no seu lugar não pode mandar o root para outro sítio. A própria pasta pessoal já está
a 0700, por isso este é um segundo cadeado.

**Quem está ao teclado.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/seat.py}} responde a "quem é a pessoa que está no
ecrã?" para serviços que correm como root sem ninguém a quem perguntar. O `active_person` pergunta ao logind pela sessão local ativa em
`seat0` e devolve a pessoa, ou nada se ninguém tem sessão iniciada ou só está o ecrã de início de sessão. O `is_admin` e
o `in_group` leem os ficheiros de contas. Nunca olha para dentro de uma pasta pessoal. O aviso de atualização usa-o ([[updates]]: uma atualização é
assunto dos administradores) e o montador de discos também.

## osyr security status {#status}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secstatus.py#status}} é o comando. O `secchecks.py` é a lista.

```sh
osyr security status            # a score for each category, and what fails
osyr security status network    # one category
osyr security status --all      # what passes too
osyr security list              # every check and the value it expects; reads nothing
```

### Uma lista fechada de verificações {#checks}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secchecks.py#check}} é um decorador. Cada verificação tem um id com a sua
categoria (`kernel.ptrace_scope`), um título, o valor que espera, uma frase de correção, e uma **sonda**: uma pequena função que
lê uma coisa e responde `(state, found)`. Há 62 verificações em sete categorias (`CATEGORIES`):

| Categoria | Verificações | Exemplos |
| --- | --- | --- |
| boot | 11 | pasta pessoal cifrada, cifra do disco forte, nenhuma forma de contornar o início de sessão na linha de comandos do kernel, sem swap no disco |
| kernel | 12 | a maioria das definições do ficheiro sysctl acima, disposição da memória aleatória (ASLR), módulos do kernel assinados |
| network | 8 | firewall a correr, política de entrada e de reencaminhamento drop, nada à escuta, redirecionamentos desligados |
| login | 16 | sem palavra-passe de fábrica, bloqueio após palavras-passe erradas, sem palavras-passe vazias, SSH desligado ou só com chaves, a pasta pessoal de cada pessoa cifrada e fechada |
| admin | 6 | definições do sudo fixas, só os comandos fornecidos sem palavra-passe, root bloqueado, só os programas setuid listados |
| updates | 4 | chaves de assinatura protegidas, só https, não em modo de teste, ficheiros do sistema do root e fechados |
| assistant | 5 | o modelo escuta só neste computador e só se chega a ele pela sua guarda |

Uma sonda responde um de quatro estados: `pass`, `fail`, `unknown` (não pôde ser lida: "needs sudo", ou o nome de uma
exceção) e `na` (não se aplica: sem UEFI, sem registo de instalação na pen USB, sem SSH). **Uma sonda nunca lança uma exceção para fora de
`run`**: uma exceção torna-se `unknown`, e as outras continuam a correr. Quatro verificações (Secure Boot, um sistema só de leitura, o bloqueio
do kernel, os módulos assinados) são `ships=False`: previstas em `docs/SECURITY-PLAN.md` mas não na imagem. Ainda assim leem
o valor real, por isso num OSYR normalmente falham (ou são `na`/`unknown`, como o Secure Boot sem UEFI), e a
saída nomeia a secção do plano que as cobre (`plan_label`).

### Ler sem tocar {#reading}

Cada sonda lê através de um só prefixo, `OSYR_SEC_ROOT` (`P`), para que os testes e o benchmark possam correr numa árvore inventada e
nunca na máquina real. Os programas que tem de executar (`systemctl`, a leitura da firewall) passam por uma só função, `command`: num
sistema real executa-os, pelo caminho completo, porque o `PATH` da pessoa não é de confiança; com um prefixo responde apenas
a partir de um ficheiro da árvore. A única regra sem palavra-passe que a verificação usa é `nft list ruleset`.

Nada de pessoal é alguma vez posto em `found`: só contagens, números, palavras fixas e nomes de ficheiros do sistema. Uma descoberta sobre
pessoas diz quantas, nunca quais. Um administrador é contado sobre todas as pessoas; uma pessoa comum, só sobre a sua
própria linha, de modo que não fica a saber nada sobre mais ninguém.

### A pontuação {#score}

`summarize` e `score` em `secstatus.py` calculam, por categoria e para o computador todo, a **percentagem das definições
lidas que se mantêm**: aprovadas de (aprovadas + falhadas), arredondada ao número inteiro mais próximo. `unknown` e `na` não contam.
O texto diz sempre "this counts settings, it is not a guarantee" (isto conta definições, não é uma garantia). Esta formulação foi acrescentada porque o assistente
lia "89/100" como uma nota de quão seguro é o computador.

O comando tem êxito sempre que as verificações correram. Uma pontuação baixa não é um erro. A única falha é `NO_SYSTEM`: nem
`/etc/passwd` nem `/proc/cmdline` existem, como quando um `OSYR_SEC_ROOT` errado seria lido como um computador onde
falta tudo. Quando algumas verificações são `unknown` e quem chama não é root, a sugestão diz que a pessoa pode executar
`sudo osyr security status` num terminal para as incluir, e que o assistente não o deve fazer.

:::why
A verificação é construída para ser acreditada. Lê o estado, não as intenções; diz "não foi possível ler" em vez de adivinhar;
nunca altera o que mede; e a sua pontuação é redigida como uma contagem. Uma ferramenta de segurança que relata 100 por nada é
pior do que nenhuma.
:::

## O que isto não faz {#limits}

- Não repara nada. Cada verificação que falha tem uma frase `fix` para uma pessoa seguir.
- Lê definições, não comportamento: não consegue dizer que um programa está comprometido.
- Não cobre as decisões do próprio assistente ([[guards]]) nem a cifra de uma pasta pessoal para lá do que o auxiliar de chaves
  relata ([[people-and-homes]]).
- Quatro proteções previstas ainda não estão na imagem (acima).
