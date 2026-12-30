---
id: updates
title: Atualizações: código assinado e novas imagens do sistema
short: Atualizações
summary: Como uma versão nova chega a um computador: etiquetas git assinadas para o código, um manifesto assinado para a imagem, a cópia ficheiro a ficheiro para a outra ranhura, o arranque de teste e o caminho de volta.
commit: be28ecde
---

## Porque existe esta peça {#why}

O OSYR não tem gestor de pacotes ([[the-box]]). Um computador recebe uma versão nova de uma de duas maneiras, ambas executadas por `osyr update`:

- **Código**: os scripts, as definições e os ficheiros Python da pasta de sobreposição da imagem (`board/osyr/rootfs-overlay`). São
  obtidos do repositório git do projeto e copiados para cima do sistema em execução, normalmente sem reiniciar. Isto
  é o `osyr update code`.
- **Imagem**: um sistema novo inteiro, escrito na *outra* ranhura do sistema (A ou B, veja [[boot-and-slots]]) enquanto o
  atual continua a funcionar. O computador arranca-o uma vez, em teste, e só o mantém se funcionar. Isto é
  o `osyr update image`. Só existe num OSYR instalado num disco; a pen USB tem uma só ranhura.

Três problemas moldam o código:

1. **Confiança.** Um computador nunca deve instalar algo que o projeto não fez. Cada versão é assinada com uma chave que
   não está no servidor de construção, e o computador verifica a assinatura com chaves que já tem.
2. **Uma versão má não pode deixar o computador morto.** O sistema antigo fica intacto até o novo ter provado
   que funciona, e o caminho de volta é automático.
3. **Pessoas e palavras-passe.** Desde a v0.60 várias pessoas partilham um computador, e cada ranhura guarda a sua própria cópia dos
   ficheiros de contas. Uma atualização não pode perder uma pessoa acrescentada, ou uma palavra-passe alterada, na outra ranhura.

Os dois percursos seguem uma atualização no tempo: [[when-an-update-arrives]] e [[when-power-fails-during-update]].

## Os comandos {#commands}

São registados por `register` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#register}} (os
da imagem, por `register` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#register}}). Quase todos precisam de
root; na conversa do assistente a pessoa escreve `/update`.

| Comando | O que faz |
| --- | --- |
| `osyr update apply` | o que convém recordar: num disco instalado, uma versão inteira nova se houver (`image_apply`), caso contrário o código (`code_apply`); veja `update_apply` |
| `osyr update undo` | desfaz a última atualização: uma atualização de código se houver uma cópia de uma, caso contrário a da imagem (`update_undo`) |
| `osyr update code check\|apply\|rollback\|notify` | a atualização de código, por passos |
| `osyr update image check\|apply\|rollback\|status\|keep` | a atualização da imagem, por passos; `keep` mantém uma versão nova que não foi mantida no seu primeiro arranque |
| `osyr update image confirm\|rearm\|notice\|fallback\|accounts` | não são para pessoas: executados por unidades do systemd e pelo ambiente de trabalho (abaixo) |
| `osyr update browser status\|notice` | a versão do navegador e se é antiga; o próprio navegador chega com a imagem: [[the-box#other-browser]] |

O `apply` e o `rollback` perguntam primeiro: "y/N" num terminal. Chamados com `--json` (como faz o assistente) respondem
`CONFIRM_REQUIRED` com um token curto, e o comando é executado de novo com `--confirm TOKEN`. O token é um hash do que
vai acontecer, por isso não pode confirmar outra coisa (`token_for` nos dois ficheiros).

Cada comando `update` é envolvido por `logged` em `update.py`: as falhas, os erros fatais, as recusas que só querem dizer "agora não" e
cada `apply` bem-sucedido vão como uma linha JSON para `/home/.osyr-update.log` e para o journal (`log_event`). O `/home` é
partilhado pelas duas ranhuras, por isso o registo sobrevive a uma volta atrás; o `osyr-diag` envia as suas últimas linhas ([[diagnostics]]).

## Em quem se confia: chaves e assinaturas {#trust}

Três pequenos ficheiros em `/etc/osyr/` decidem quem pode assinar e de onde vêm as versões:

- {{file:board/osyr/rootfs-overlay/etc/osyr/update-signers}}: as chaves públicas que podem assinar, no formato "allowed signers"
  do `ssh-keygen`, cada uma com os seus `namespaces`: `git` para as etiquetas assinadas, `osyr-image` para os manifestos de imagem.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update-revoked}}: chaves retiradas; nada do que assinaram é aceite. A chave
  que assinou até à v0.40.0 está listada aqui.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update.conf}}: de onde vêm as versões (`REPO`, `BRANCH`, `IMAGE_URL`),
  o canal (`release`, o predefinido, ou `main`, sem assinatura e só para desenvolvimento) e `AUTO_CHECK`. Pode acrescentar-se `FILE_UPDATE=no`
  para desligar a atualização ficheiro a ficheiro.

Um endereço em `update.conf` tem de começar por `https://` a menos que o sistema seja um sistema de teste (`https_only`; um sistema de teste
tem o ficheiro `/etc/osyr/testing`, que nenhuma versão traz).

:::note
Estes três ficheiros **nunca são trazidos do sistema antigo** numa atualização de imagem (`NOT_KEPT` em `image.py`):
senão a cópia alterada de uma pessoa manteria para sempre uma chave retirada como de confiança. Só as escolhas sim/não `AUTO_CHECK` e
`FILE_UPDATE` do `update.conf` ficam (`CONF_KEPT`, `update_conf`). Uma atualização de código trata os dois primeiros ficheiros da mesma maneira
(`TRUST` em `update.py`).
:::

### Etiquetas assinadas: o código {#code-trust}

O `osyr update code` obtém o repositório para `/var/lib/osyr/src` com o git e chama
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#verified_tag}}. Toma a etiqueta `v*` mais alta que tenha uma
assinatura válida de uma chave em `update-signers` (`git verify-tag`, com a lista de revogadas) e leva o seu próprio nome
*dentro* do texto assinado (`tag_inside`; uma etiqueta assinada servida com outro nome é ignorada). Essa etiqueta não pode estar
assinada antes da versão aplicada por último, nem datada mais de um dia (`CLOCK_MARGIN`) à frente do relógio do computador;
caso contrário a atualização é recusada.

O nome e a data da versão aplicada por último ficam em `/var/lib/osyr/release` (`record_release`). É um piso:
uma versão assinada antiga oferecida de novo é recusada (`NoRelease`); um piso posterior ao relógio é explicado por
`floor_problem`.

### O manifesto assinado: a imagem {#image-trust}

Uma imagem é descrita por um pequeno ficheiro de texto, `osyr.img.xz.manifest`, com a sua assinatura (`.manifest.sig`). O `latest`
descarrega os dois e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#verify}} verifica a assinatura com
`ssh-keygen -Y verify` no namespace `osyr-image`. O manifesto contém a versão, o commit e o sha256 da
imagem comprimida, da partição raiz que lá está dentro e (para a atualização ficheiro a ficheiro) da lista de ficheiros. Uma raiz
nunca é mantida a menos que o que foi escrito corresponda ao hash assinado.

O manifesto tem também uma data `EXPIRES`, 90 dias depois de feito (`--days` em `image-manifest.py`). Um computador recusa
um manifesto expirado (`expired`): sem data, um servidor poderia mostrar para sempre a mesma versão assinada antiga. Não se confia
só no relógio: `today` toma o mais tardio entre o relógio, a data de construção da imagem em execução e a data da
versão aplicada por último.

A versão nunca recua: `is_newer` pergunta ao git se o commit novo descende do instalado. As imagens construídas
antes de o histórico do repositório ser recomeçado em 12 Nov 2026 são comparadas pela data.

## Atualizações de código: fusão a três vias {#code}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_apply}} copia os ficheiros da sobreposição que mudaram. A
pessoa pode ter editado alguns, por isso, para cada ficheiro, `plan` compara a **base** (o commit instalado), a **nova** (a versão)
e a **atual** (o ficheiro no disco):

| Situação | Resultado |
| --- | --- |
| só a versão o alterou | o ficheiro novo é instalado |
| só a pessoa o alterou | é mantido |
| ambos o alteraram | o ficheiro da pessoa é mantido, o novo fica ao lado como `<file>.osyr-new`; mas para `update-signers` e `update-revoked` ganha o novo |
| a versão removeu-o | removido se não foi tocado, mantido se a pessoa o alterou |

Antes de tocar em seja o que for, os ficheiros antigos são copiados para `/var/lib/osyr/updates/<date>/` com um `manifest.json`;
`code_rollback` repõe-nos tal como estavam (dono, modo, ligações). Os ficheiros são escritos com um nome temporário e movidos para
o lugar (`write_file`), de modo que um script nunca fica meio escrito. O commit em que o código está, `/var/lib/osyr/code-commit`
(`CURRENT`), é substituído da mesma maneira por `write_current`, gravado no disco com a sua pasta, de modo que um corte de energia deixa
o commit antigo ou o novo, nunca um ficheiro vazio. Nada debaixo de `home/` é lido nem escrito: o root nunca trabalha na
pasta de uma pessoa (`USER_AREA`). As alterações que pedem uma imagem nova (kernel, `package/`, o [[glossary#defconfig|defconfig]]) são apenas listadas
(`IMAGE_PATHS`; o script de assinatura da versão é um deles).

Depois, `go_live` pergunta a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py#plan}} o que tem de acontecer para que não
seja preciso reiniciar:

- a maioria dos comandos, bibliotecas e definições é lida a cada uso: nada a fazer;
- alguns serviços são reiniciados (`SERVICE_FILES`: o modelo, a firewall, os serviços de energia...);
- partes da sessão ([[glossary#sway|sway]], a barra, o bloqueio por inatividade, as notificações, a conversa) são escritas em `/run/osyr/session-reload`,
  e a conversa volta a lançá-las quando regressa de `/update` (`SESSION_FILES`);
- tudo o que é lido no arranque (`REBOOT_PREFIXES`) **e qualquer ficheiro que não conheça** pede um reinício, a predefinição segura.

## Atualizações de imagem: a outra ranhura {#image}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_apply}} é longo porque cada passo é um sítio onde
a energia pode faltar ([[when-power-fails-during-update]]). Em resumo:

1. `image_check`: descarregar e verificar o manifesto, comparar versões, dizer quanto seria descarregado.
2. Numa máquina com pastas pessoais cifradas, recusar uma versão abaixo da 0.60, que não as consegue abrir (`homekey_gap`). Depois de a
   ranhura ser escrita, a mesma verificação procura lá dentro o `osyr-homekey`, o módulo [[glossary#pam|PAM]] e as opções [[glossary#fscrypt|fscrypt]] do kernel.
3. Recusar quando um teste não está terminado (`boot_pending`, veja [[updates#refusals]]).
4. Perguntar à pessoa. Depois tomar o bloqueio da ranhura e, em `_apply_to_slot`, fundir as alterações de contas da outra ranhura neste
   sistema ([[updates#accounts-merge]]) e **limpar o registo do teste**.
5. Construir o sistema novo na outra ranhura, ficheiro a ficheiro ou a partir da imagem inteira (abaixo).
6. Mover o estado do sistema para lá (`migrate`), pôr o seu código na última versão assinada (`sync_code`), ativar
   os serviços A/B (`enable_units`).
7. Por fim, `set_boot` escreve os ficheiros do [[glossary#grub|GRUB]] e `write_trial` regista que o sistema novo está em teste.

Enquanto corre, o ficheiro `/run/osyr/no-idle` existe, para que o computador não entre em suspensão.

### Ficheiro a ficheiro {#file-by-file}

Se o manifesto nomear uma lista de ficheiros (`has_files`; desligada com `FILE_UPDATE=no`), o sistema novo é construído a partir do
que está em execução. A lista é feita na publicação por {{file:scripts/image-files.py#build}}: uma linha por entrada da
raiz da imagem com todos os seus atributos e sha256, e um *objeto* comprimido por cada conteúdo de ficheiro diferente (os modelos grandes
não têm: são copiados do sistema em execução). O sha256 da lista está no manifesto assinado, por isso cada byte e
atributo é coberto pela assinatura da versão.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#files_update}} verifica que o sistema novo cabe na ranhura,
cria lá um sistema de ficheiros ext4 novo (`mkfs.ext4`), e `fill_tree` percorre a lista: um ficheiro cujo sha256 coincide com o do
sistema em execução é copiado (`copy_verified`); os outros são descarregados como objetos (`fetch_objects`, com `curl -q`, que não lê nenhum `.curlrc` da pasta pessoal, para
`/home/.osyr-update-objects`) e desempacotados (`unpack_object`), cada um verificado pelo seu sha256. Depois a ranhura é montada
de novo **só de leitura** e `verify_tree` verifica cada entrada contra a lista (tipo, modo, dono, hora, ligações, atributos,
conteúdo) e que não há mais nada lá.

Quando mudou pouco, só se descarregam alguns megabytes. Se os objetos necessários fossem mais de metade de todo o
descarregamento (`files_limit`), ou mais de 2000 (`MAX_OBJECTS`), usa-se antes a imagem inteira: um único pedido
retomável verificado como um só hash. O mesmo acontece em qualquer erro: `_apply_to_slot` regista um evento `fallback` e continua
com a imagem inteira.

### A imagem inteira {#whole-image}

O `download` obtém a imagem para `/home/.osyr-update`, retoma se for cortado, e verifica o tamanho e o sha256. Quando
este computador já tem os modelos da versão nova, obtém o `osyr-update.img.xz` mais pequeno (a raiz sem os
modelos) e copia lá os seus próprios modelos (`plan`, `copy_models`). O `write_root` envia a partição raiz em fluxo para a outra
ranhura, calculando o hash pelo caminho, e compara com `ROOT_SHA256`. Depois `e2fsck`, um UUID aleatório novo (`tune2fs -U random`:
o GRUB encontra a raiz pelo UUID, e a pen tem o mesmo) e `resize2fs`.

### Mover o estado {#migrate}

A raiz nova é uma imagem limpa. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#migrate}} copia para lá
o que faz deste computador *este* computador: língua, nome da máquina, id da máquina, fuso horário, chaves de anfitrião SSH, dados de wifi e Bluetooth,
crontabs e mais algumas coisas (`COPY_FILES`, `COPY_DIRS`; não `/etc/subuid` e `/etc/subgid`, que a fusão de contas transporta,
e não `/etc/login.defs`, onde a cópia da própria imagem nova é a certa), o clone do repositório do código, os ficheiros alterados da pessoa
em `/etc/osyr` (`merge_osyr_conf`, uma [[glossary#three-way-merge|fusão a três vias]] como acima), o piso de `/var/lib/osyr/release`, e a linha de `/home`
do `fstab`, com `nosuid,nodev` acrescentado (`home_line`). O prompt guardado do modelo só é levado quando há no
máximo uma pessoa ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#carry_llama_slot}}): o prompt inteiro mais recente (`prefix-...`) e a cabeça mais recente
(`head-...`, o início do prompt antes da primeira ferramenta de aplicação). A cabeça vai também sozinha: desde a v0.73.0 a leitura antecipada guarda primeiro a cabeça, e um computador lento pode ter só a cabeça. Cada um passa por `carry_one`: só um ficheiro do número da
única pessoa, aberto sem seguir ligações (`open_newest_slot`, porque a conta do modelo poderia pôr ligações nessa pasta), copiado com um nome
temporário e renomeado, e só havendo espaço de sobra. Uma falha é dita e a atualização continua: é só uma cache ([[model-server#saved-prompts]]). Os lugares que vivem no disco pessoal cifrado não são copiados em claro
(`privstate`, veja [[people-and-homes]]). As contas também são fundidas (abaixo).

## Teste, manter e reversão {#trial}

O GRUB lê duas definições de `/osyr/grub/grubenv` na partição de arranque ([[boot-and-slots]]; o script do GRUB é
escrito por {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}):

- `slot` é o sistema bom, o que arranca sempre;
- `try` é "arranca este outro uma vez". O GRUB limpa-o ao arrancá-lo.

Depois de um `apply` bem-sucedido, `slot` continua a ser o sistema antigo e `try` é o novo. Assim o novo arranca **uma vez**. Se
algo correr mal, o arranque seguinte é o do antigo, sem ninguém fazer nada.

**Confirmar.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}} executa
`osyr update image confirm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_confirm}}) em cada
arranque de um sistema instalado. Num arranque de teste escreve `slot=<this one>` no [[glossary#grubenv|grubenv]], mas só depois de `healthy` o
dizer: alguém iniciou sessão no [[glossary#tty1|tty1]], o sway responde no seu socket e o serviço do modelo não falhou, ambos durante 45 segundos
seguidos (`STABLE`), dentro de 300 segundos (`HEALTH_WAIT`) do início de sessão. Até ao início de sessão espera o tempo que for preciso,
porque um disco sem cifra pede a palavra-passe no tty1; um fim de sessão durante a verificação faz-no esperar de novo por um início de sessão. Chegar ao alvo multi-user não basta: com uma pilha gráfica
avariada é alcançado na mesma, numa consola de texto. Se o sistema novo não está saudável, o confirm regista
`unkept` com o motivo, avisa um administrador no ecrã e deixa o grubenv como está: o reinício seguinte volta atrás. Quando a verificação acaba, a unidade arranca o `osyr-old-firefox.service`. Se esta versão é a que foi mantida, esse serviço remove a
cópia do navegador que as versões v0.69.0 a v0.76.0 descarregaram ([[the-box#other-browser]]).

**Um desligar ordenado durante a verificação.** Uma pessoa pode desligar o computador enquanto a versão nova ainda está a ser verificada,
e isso não é uma verificação falhada. {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service}} não faz nada ao arrancar, mas o seu `ExecStop`
executa `osyr update image rearm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_rearm}}) quando o desligar o pára. A unidade está ordenada para parar antes de
`osyr-boot-ok` e do serviço do modelo. Sob o bloqueio, o `rearm` escreve `try` de novo (primeiro o grubenv, depois o registo como `pending`)
só se tudo isto se cumprir: o registo é deste sistema, ainda `waiting` e sem problema; há um trabalho de desligar na fila
(`shutting_down`: um reinício por `kexec` nunca lê `try`, por isso não conta); o confirm não deixou nenhuma marca de falha
(`FAILING`, `/run/osyr-image-failing`, escrita enquanto o ambiente de trabalho ou o modelo falha passados `FAIL_GRACE` segundos) e o modelo funciona; e o registo conta
menos de `MAX_STARTS` (3) arranques (o confirm soma um a `starts` em cada arranque). Assim, uma versão nova custa no máximo três
arranques. Um bloqueio, uma falha ou um corte de energia nunca executa a unidade: o `try` foi apagado pelo GRUB, e a versão anterior arranca como antes.
Uma verificação falhada, um keep e uma reversão ganham a um novo armar: o confirm tira o `try` outra vez (`_disarm`) quando a verificação falha, e
um confirm de um teste que já falhou nunca começa um novo. Enquanto a verificação corre, a pessoa recebe um aviso
(`CHECKING`, uma vez em cada arranque), e outro quando a versão é mantida (`KEPT`).

**O registo.** `/home/.osyr-image-trial` (`TRIAL`) é um pequeno ficheiro JSON que as duas ranhuras veem. Nomeia a ranhura em teste,
o commit da sua imagem, o número de `starts` (arranques) e um estado: `pending` (armado), `waiting` (o arranque de teste espera pelo início de sessão) ou `unkept` (com o
motivo). Cada registo tem um id aleatório, e o confirm só escreve enquanto o registo ainda é o seu (`still`). Quando o sistema
antigo volta depois de um teste falhado, o seu confirm marca o registo `unkept` (`NO_START` ou `LATE`), e no arranque do
ambiente de trabalho `osyr update image notice` mostra um aviso até ser fechado (`image_notice`).

**Modo de emergência.** Se o sistema em teste cai para o modo de emergência, um drop-in do `emergency.service` executa
`osyr update image fallback`, que espera 10 segundos e reinicia para o sistema anterior.

**Manter e reverter.** O `image_keep` no sistema novo escreve `slot` logo; a partir do sistema antigo funde as contas,
move o estado de novo para a ranhura nova e arma outro teste. O `image_rollback` torna a outra ranhura a boa
outra vez, com o estado atual movido para lá; se essa ranhura tem uma versão nova em teste, faz o que o keep faz em vez disso,
para que a verificação não seja saltada. O `apply` e o `rollback` recusam um sistema que não consegue abrir as pastas pessoais
(`UPDATE_IMAGE_NO_HOMES`).

### Recusas e bloqueios {#refusals}

O `apply` nunca altera o que a pessoa ou o sistema definiu para o próximo arranque, e nunca escreve a ranhura que o GRUB vai arrancar
a seguir:

| Código | Quando | O que fazer |
| --- | --- | --- |
| `UPDATE_IMAGE_TRIAL` | o sistema em execução é uma versão nova ainda não mantida (ainda a ser verificada, ou `unkept`) | esperar, mantê-la, ou voltar atrás |
| `UPDATE_IMAGE_RESTART_FIRST` | um keep ou um rollback está armado no grubenv e o computador não reiniciou | reiniciar, depois atualizar |
| `UPDATE_IMAGE_BUSY` | `keep` ou `rollback`: outro apply, keep ou rollback detém a outra ranhura. `apply`: essa ranhura está montada | esperar e executar de novo |

Os dois primeiros são registados como "mais tarde", não como falhas (`LATER`). Um registo de teste que ficou de um sistema que o grubenv já
arranca (a energia faltou logo a seguir ao confirm) é removido por `settled_trial`, para que não possa recusar todas as atualizações para sempre.

Dois ficheiros de bloqueio mantêm os comandos separados: `/run/osyr-update.lock` (`LOCK`, passos curtos sobre o registo do teste e o grubenv)
e `/run/osyr-update-slot.lock` (`SLOT_LOCK`, mantido enquanto a outra ranhura é lida, escrita ou fundida). Um segundo
`apply` espera por ele; `keep` e `rollback` recusam logo. Quem altera contas tenta os dois bloqueios durante no máximo 5
segundos (`other_slot_free`); se estiverem ocupados, a alteração fica como nota e a atualização leva-a quando o bloqueio é largado
(`accounts_later`).

## Contas: a fusão entre ranhuras {#accounts-merge}

Cada ranhura tem os seus próprios `/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/gshadow`, `/etc/subuid` e `/etc/subgid`. As
pastas pessoais das pessoas e os seus ficheiros de chave estão em `/home`, partilhado. Por isso, quando o computador arranca a outra ranhura, essa ranhura tem de
conhecer as mesmas pessoas ([[people-and-homes#both-slots]]). As regras estão em `merge_accounts` em `image.py`; o lado
que escreve é `accounts_note` e `accounts_carry` em `people.py`:

- **Uma pessoa que só está de um lado é acrescentada** ao outro. Uma pessoa que está nos dois fica com a linha do lado tomado como mais novo.
- **As pessoas removidas continuam removidas.** Uma fusão só acrescenta, por isso uma remoção é transportada como passo próprio (`drop_account`, com o
  uid da pessoa, para que uma pessoa nova com o mesmo nome não seja tocada).
- **Administradores.** Em `wheel` e `osyr-people` (`MANAGED_GROUPS`), a pertença do lado mais novo substitui a do outro
  para cada pessoa que ele tenha, de modo que retirar alguém de administrador vale nas duas ranhuras. Se as duas ranhuras mudaram desde que
  concordaram pela última vez (ambas levam a marca de desatualização), uma pessoa só fica nesses grupos se ambos os lados o disserem, a menos que isso deixe
  nenhum administrador (`_admins_left`).
- **Palavras-passe.** Nesse caso de ambos terem mudado, ganha a linha shadow alterada por último; no mesmo dia, o lado que correu mais
  recentemente (`_newer_password`).
- **A conta de fábrica.** A imagem traz a pessoa da pen, `osyr`, com a palavra-passe de fábrica. Se o sistema de onde se funde
  tem pessoas mas não essa conta, a cópia da ranhura nova é descartada (`drop_stick_user`), para que uma atualização nunca traga
  de volta uma palavra-passe conhecida.
- **Intervalos de ids subordinados** (usados por contentores sem root) são fundidos a menos que se sobreponham aos de outra pessoa
  (`merge_subids`). Uma pessoa pode ter vários intervalos (`usermod --add-subuids` dá um segundo): todos são levados (`_subid_lines` lê os ficheiros como listas de linhas, e `_write_table` aceita uma lista simples para eles); um intervalo que se sobrepõe ao de outra pessoa fica para trás e o nome é assinalado, enquanto os outros intervalos da pessoa passam, e as linhas de outros nomes no destino ficam como estão.

**Escrever primeiro.** Cada alteração de conta é primeiro escrita em `/home/.osyr-accounts/pending` (`pending_add`; pasta do
root, modo 0700, acrescentada e sincronizada, e só enquanto `/home` está montado), depois feita, depois levada para a outra ranhura:
essa ranhura recebe a marca `/var/lib/osyr/accounts-stale` (`mark_stale`) e as pessoas removidas são retiradas dela. A nota
só é apagada quando o transporte termina (`pending_take`, `pending_done`). A cada arranque, se a marca ou uma nota existir,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} executa `osyr update image accounts`
(`image_accounts`) antes de qualquer início de sessão. O `apply`, o `keep` e o `rollback` fazem primeiro a mesma fusão, antes de escreverem a outra
ranhura.

**Escrever os ficheiros.** Cada ficheiro de contas é substituído por inteiro por `_write_table`: um ficheiro novo (nunca através de uma ligação),
escrito e gravado no disco (`fsync`), renomeado por cima do antigo, e depois a pasta gravada. Os ficheiros são escritos
por uma ordem fixa, `ACCOUNT_FILES`: primeiro os intervalos subordinados (`merge_subids`), depois `shadow`, `gshadow`, `group`,
e `passwd` **em último**. Um nome só existe para o início de sessão através da sua linha de `passwd`, por isso um corte em qualquer ponto antes da última
renomeação deixa o sistema como estava para o início de sessão, mais no máximo linhas que ninguém pode usar; e uma fusão repetida ainda vê
o `passwd` do destino como estava e decide o mesmo. O `drop_account` usa a mesma ordem. A marca de desatualização e as
notas só são removidas depois da fusão, de modo que uma fusão interrompida pela falta de energia corre de novo no arranque seguinte.

:::note
Antes da correção da v0.60.0 a ordem era `passwd` primeiro, sem `fsync`, e um corte podia deixar uma pessoa recém-acrescentada no
`passwd` mas não no `shadow`. O `merge_accounts` também repara isso: uma pessoa que os dois lados têm com o mesmo uid e
grupo, em falta no `shadow` do destino mas presente no da origem (`half`), é tratada como acrescentada (a palavra-passe da origem, o grupo próprio
e as pertenças), e o grupo próprio de uma pessoa encontrado sem a sua linha de `gshadow` volta a tê-la.
:::

## Publicar: como se faz uma versão {#publishing}

Esta parte corre no servidor de construção e no computador do dono, não nos computadores.

1. **Construir.** O `make` constrói o `osyr.img`, a partir de um commit limpo. A versão precisa de uma entrada em `web/changelog.html`.
2. **Primeira execução: `scripts/publish.sh img vX.Y.Z`.** Envia o `main` (o script de assinatura obtém o commit do
   GitHub), comprime a imagem, e {{file:scripts/image-manifest.py}} escreve o manifesto (o sha256 de tudo,
   `EXPIRES`) e a pequena imagem de atualização sem modelos; com `OSYR_FILE_UPDATE=1` faz também a lista de ficheiros e
   os objetos (`files_build`, que chama `scripts/image-files.py`). A chave **não** está no servidor: o manifesto é
   escrito *sem assinatura*; o script anota a versão que fica à espera (versão, commit e o sha256 do manifesto) em
   `build/pending-release`, imprime o que executar e pára.
3. **Assinatura, no computador do dono.** Num computador com OSYR, o dono executa `osyr release sign`: a imagem traz o
   script ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/release.py}} executa-o, só para uma pessoa num
   terminal; o assistente não consegue). Noutros é `sh sign-release.sh`. Sem argumentos, o script lê essa nota do servidor (três
   linhas, cada uma verificada na sua forma exata); os valores também se podem escrever. A chave é procurada em `~/.ssh`, (`OSYR_KEY` escolhe outro caminho). {{file:scripts/sign-release.sh}} obtém então o commit do GitHub, mostra-o e
   pergunta. Assina a etiqueta `vX.Y.Z` (com "OSYR vX.Y.Z" e o sha256 da imagem lá dentro) e o manifesto, verifica ambos
   contra os `update-signers` desse mesmo commit, e só então os envia para o servidor.
4. **Segunda execução, o mesmo comando.** (As duas execuções de `img`, `vbox` e `hyperv` perguntam primeiro ao `scripts/weekly-guard.py`
   se a construção semanal tem a pasta de construção, e param se a tiver: [[build-and-image#weekly]]; um script do projeto, não está na imagem.) Envia o `main` e a etiqueta, verifica a assinatura do manifesto e que a etiqueta
   nomeia o sha256 desta imagem, depois publica a imagem de atualização, a imagem, a lista e os objetos, e o manifesto
   **por último** (quem o lê já encontra o que ele nomeia), verificando de fora que o site serve os mesmos
   bytes. Quando a assinatura está boa, remove `build/pending-release`. O `scripts/publish.sh vbox` faz depois o `.ova` do VirtualBox. O `scripts/publish.sh hyperv` faz da mesma forma o `osyr.vhdx.zip` (experimental, não testado no Hyper-V): um VHDX dinâmico de 32 GiB, verificado com `qemu-img` e arrancado no QEMU em BIOS e em UEFI, e posto num zip. Antes das imagens publica o pacote do navegador (`browser_publish`, em `releases/browser/`), para que
   o código publicado possa ser construído; as duas execuções verificam primeiro que o pacote está lá e é o que o commit da
   imagem fixa (`browser_check`).
5. **Sem versão nova em 90 dias?** {{file:scripts/renew-manifest.sh}} faz o mesmo manifesto com um `EXPIRES` posterior,
   assinado da mesma maneira (`sign-release.sh renew`).

{{file:scripts/render-web.py}} preenche os modelos do site com o que está publicado, e {{file:scripts/make-og.py}}
faz a imagem de pré-visualização que as redes sociais mostram.
{{file:scripts/publish-prune.sh}} remove de `build/` o que uma publicação deixa para trás, e só ficheiros que o site
já serve byte a byte (ou mais antigos). {{file:scripts/release.sh}} assinava etiquetas com uma chave no servidor
até à v0.40.0 e não é usado desde a v0.41.0.

As páginas que preenche são seis: a principal, sobre, resultados (a comparação medida do modelo com um maior), ajuda, o registo de alterações e as transferências; o `publish.sh` copia as mesmas seis.

:::why
A chave de publicação nunca toca no servidor de construção, de modo que alguém que o tenha invadido poderia construir uma imagem mas não assinar uma.
O computador verifica ainda duas vezes: o manifesto tem de nomear o hash do que descarrega, e a lista assinada tem de coincidir com
cada ficheiro que escreve.
:::

## A verificação diária {#check}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} inicia
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service}} 15 minutos após o arranque e depois todos os dias
(`Persistent=true`, de modo que um computador que esteve desligado se põe em dia; até 30 minutos de atraso aleatório). O serviço executa
`osyr update code notify` (`code_notify`) como root, com limites do systemd, e **não instala nada**. Se `AUTO_CHECK=yes`,
verifica se há uma imagem nova (disco instalado), depois código novo, e avisa um administrador uma vez por versão
(`notify_once`, recordado em `/var/lib/osyr/update-notified`; `send_to_admin` em `notify.py` guarda o aviso para o
próximo administrador que inicie sessão se não houver nenhum no ecrã). A falta de rede é ignorada em silêncio. O `osyr sys fix` pode pôr a verificação em pausa
até 24 horas ([[diagnostics]]).

## O que isto não faz {#limits}

- Nada se instala sozinho: uma pessoa diz sempre que sim.
- Uma atualização de código não pode alterar o kernel nem o carregador de arranque de um sistema em execução: esses chegam com uma imagem.
- No canal `main` nenhuma assinatura é verificada, e a pergunta di-lo de cada vez.
- O código de atualização corre como root e confia na etiqueta assinada; não pode proteger contra uma chave de assinatura que seja roubada e
  ainda não retirada.
