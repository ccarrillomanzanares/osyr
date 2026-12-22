---
id: when-power-fails-during-update
title: O que acontece quando a energia falta durante uma atualização
summary: Porque é que um corte em qualquer momento de uma atualização deixa um computador que arranca: o que foi escrito onde, e o que faz o arranque seguinte.
commit: 7da7a167109e
---

A bateria de um portátil pode acabar, ou alguém pode puxar a ficha, em qualquer segundo de uma atualização de imagem. Este percurso
percorre a atualização de [[when-an-update-arrives]] pela mesma ordem, e em cada etapa diz o que está no disco e
o que faz o arranque seguinte. Os nomes a negrito são os programas que atuam. As peças são explicadas em [[updates]].

## Três regras que tornam isto seguro {#rules}

- **O sistema em execução nunca é escrito.** Uma atualização só escreve a *outra* ranhura (A ou B, [[boot-and-slots]]).
- **Um pequeno ficheiro decide o arranque seguinte.** O [[glossary#grub|GRUB]] lê `/osyr/grub/grubenv` na partição de arranque
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grubenv}}): `slot` (o sistema bom) e `try` (arranca este
  outro uma vez). A atualização altera-o **por último**, e o sistema novo só altera `slot` depois de ter provado que funciona.
  Até então o valor predefinido é o sistema antigo.
- **O que tem de sobreviver é escrito antecipadamente e substituído por inteiro.** As notas, os registos e os ficheiros de contas são escritos
  num ficheiro temporário e renomeados (`os.replace`), ou acrescentados e sincronizados (`fsync`), de modo que um corte deixa o antigo ou o
  novo, não metade. A única exceção é o `grubenv`, escrito no próprio sítio de propósito: o próprio GRUB escreve por cima dos blocos do ficheiro.

## Etapa a etapa {#stages}

1. **A pergunta.** O `image_check` e a pergunta não alteram nada no sistema: escrevem um ficheiro de assinatura em
   `/run` (vazio após um reinício) e obtêm o repositório do código para o seu clone, `/var/lib/osyr/src`, para comparar
   versões. *Corte aqui:* nada aconteceu.
2. **Fundir alterações de contas no sistema em execução.** Se este sistema está marcado como desatualizado, ou o outro sistema registou
   alterações nunca trazidas para aqui, o **image_accounts** funde as contas da outra ranhura neste sistema (`merge_accounts`
   em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#merge_accounts}}). Escreve `/etc/subuid` e
   `/etc/subgid`, depois `/etc/shadow`, `/etc/gshadow`, `/etc/group` e `/etc/passwd` **em último** (`ACCOUNT_FILES`), cada um
   num ficheiro temporário novo que é gravado no disco (`fsync`), renomeado por cima do antigo, e a sua pasta gravada
   (`_write_table`). A [[glossary#stale-mark|marca de desatualização]] (`/var/lib/osyr/accounts-stale`) e as notas só são removidas depois da fusão.
   *Corte aqui:* cada ficheiro é o antigo ou o novo, inteiro. Até o `passwd` ser substituído, ninguém novo pode iniciar sessão e
   ninguém falta, por isso o sistema está como estava para o início de sessão; os ficheiros escritos antes do corte contêm no máximo linhas
   que ninguém pode ainda usar (uma palavra-passe, um grupo ou um intervalo para um nome que o `passwd` não tem). A marca e as notas ainda
   lá estão, por isso no arranque seguinte o **osyr-accounts-merge.service** executa a fusão de novo antes de qualquer início de sessão
   ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}); ainda vê o `passwd` antigo,
   por isso decide o mesmo e termina o trabalho. Uma fusão cortada por uma versão mais antiga, que escrevia o `passwd` primeiro, pode ter
   deixado uma pessoa no `passwd` sem linha no `shadow`; a fusão repetida encontra essa pessoa (mesmo uid e grupo em
   ambos os lados, sem linha `shadow` aqui) e dá-lhe a palavra-passe, o grupo próprio e as pertenças, como a uma pessoa recém
   acrescentada ([[updates#accounts-merge]]). Esta reparação é testada em `tests/image_cases.py`, não num corte de energia real.
3. **Limpar o registo do teste.** O `clear_trial` remove `/home/.osyr-image-trial` sob o bloqueio. Acontece *antes* de a
   outra ranhura ser tocada, de modo que o `keep` nunca pode armar uma ranhura meio escrita. *Corte aqui:* nenhum efeito na maneira como o computador arranca.
4. **Escrever a outra ranhura.** O `mkfs.ext4`, depois os ficheiros copiados e descarregados (`fill_tree`), ou a imagem inteira
   escrita (`write_root`), depois `migrate`, `sync_code` e `enable_units`. Ficheiro a ficheiro, o sistema de ficheiros novo é sincronizado (`sync`) e lido de volta (`verify_tree`) antes da
   etapa seguinte; a imagem inteira tem o hash calculado à medida que é escrita e é gravada com `fsync`. Isto demora minutos e é o momento mais provável para um corte. (O prompt guardado do modelo local é copiado para o sistema novo com um nome temporário e renomeado, por isso um corte deixa no máximo um ficheiro temporário perdido na ranhura, que é reescrita de qualquer maneira.) O ficheiro `/run/osyr/no-idle` impede entretanto o computador de suspender.
   *Corte aqui:* a outra ranhura é um sistema de ficheiros meio escrito, mas o `grubenv` não foi tocado: `slot` é o sistema em
   execução e `try` está vazio, por isso o arranque seguinte é o mesmo sistema de antes. Perdem-se duas coisas: a versão anterior
   nessa ranhura (até a atualização ser executada de novo, o `rollback` não pode voltar a ela) e os minutos gastos. Os descarregamentos
   não se perdem: a imagem inteira retoma onde parou (`download`, com `curl -C -`), e os ficheiros alterados já
   descarregados para `/home/.osyr-update-objects` são mantidos se o seu tamanho estiver certo (`fetch_objects`). Executar a atualização de novo
   reescreve a ranhura desde o princípio.
5. **Escrever os ficheiros do GRUB.** O `set_boot` escreve `grub.cfg` com um nome temporário e renomeia-o, depois escreve o `grubenv`
   no próprio sítio (os mesmos 1024 bytes, `write_grubenv`, com `fsync`) e executa `sync`. *Corte antes da escrita do `grubenv`:* como na
   etapa 4. *Corte depois dela:* `slot` é o sistema antigo e `try` é o novo, que é exatamente o estado final; o
   registo do teste falta, mas o confirm do sistema novo faz o seu (etapa 9). *Corte a meio dessa
   escrita:* as linhas `slot=` e `try=` estão nos primeiros 40 bytes do ficheiro, dentro do seu primeiro setor do disco; o que um disco guarda
   de um setor cortado enquanto é escrito depende do disco, e o código do OSYR não o verifica. O `grub.cfg` define `slot=a`
   e um `try` vazio antes de `load_env`, por isso se o GRUB não consegue ler o ficheiro de todo esses valores ficam (comportamento do GRUB,
   não testado no OSYR): arranca o sistema A, que pode ser o sistema antigo ou o novo.
6. **O registo do teste.** O `write_trial` escreve `/home/.osyr-image-trial` (ficheiro temporário, renomeação) com o estado `pending`.
   *Corte aqui:* o mesmo que na etapa 5.
7. **À espera do reinício.** Nada muda no disco. *Corte aqui:* o arranque seguinte é o arranque de teste, que é
   o que o reinício teria sido.
8. **O primeiro arranque do sistema novo.** O **GRUB** limpa o `try` e grava-o (`save_env`) *antes* de carregar o kernel. Assim
   o que quer que corra mal a partir daqui, o arranque seguinte é `slot`, o sistema antigo. A linha do kernel tem `panic=10`, por isso um
   pânico do kernel reinicia ao fim de 10 segundos. Se o GRUB não consegue carregar o kernel novo, `fallback="1"` no `grub.cfg` faz com que
   tente a entrada 1, o sistema anterior. Se o sistema novo chega ao modo de emergência, o `osyr update image fallback` reinicia
   ao fim de 10 segundos. *Corte de energia aqui:* arranca o sistema antigo. O seu **osyr-boot-ok.service** (`image_confirm`) vê o
   registo do teste, marca-o `unkept` com o motivo "the new version did not start" (a versão nova não arrancou), e regista-o. No arranque do ambiente de trabalho
   o **osyr update image notice** mostra-o uma vez. O aviso não consegue distinguir um corte de energia de uma versão má; a pessoa pode
   tentar de novo com `osyr update image keep`.
9. **O teste: à espera do início de sessão e do ambiente de trabalho.** O `image_confirm` escreve o registo `waiting`.
   *Corte de energia antes do início de sessão, ou antes de o ambiente de trabalho estar ativo durante 45 segundos:* o arranque seguinte é o sistema antigo
   (o `grubenv` ainda diz `slot=<old>`), e o seu confirm marca o registo `unkept` com "the computer was restarted before
   the new version could be checked" (o computador foi reiniciado antes de a versão nova poder ser verificada) (`LATE`; depois de vários arranques, "restarted N times" (reiniciado N vezes)). *Um desligar ordenado aqui* é diferente:
   o **osyr-boot-rearm.service** executa `osyr update image rearm` enquanto o sistema pára e arma `try` de novo (no máximo 3 arranques ao todo),
   a menos que a verificação já estivesse a falhar, de modo que o arranque seguinte volta a ser a versão nova ([[updates#trial]]). Um corte de energia nunca o executa.
10. **Mantê-la.** Quando o sistema novo está saudável, o confirm escreve `slot=<new>` no `grubenv` (no próprio sítio, com `fsync`),
    depois `SLOT=` em `/etc/osyr/install.conf`, e depois remove o registo. *Corte depois da escrita do `grubenv`:* o sistema novo
    é o bom. Se o registo fica para trás, o `settled_trial` vê que o `grubenv` já arranca este sistema e
    não arma nada, remove o registo, e regista `trial-record-cleared`; sem essa regra um registo que sobrou recusaria
    todas as atualizações seguintes (`UPDATE_IMAGE_TRIAL`). O `migrate` já tinha escrito o `SLOT=` certo no `install.conf`
    do sistema novo, por isso um corte antes dessa linha não perde nada.

## Quando o corte é numa alteração de contas {#accounts}

`osyr people add`, `remove`, `admin` e uma mudança de palavra-passe tocam nos ficheiros de contas da ranhura em execução, e a outra
ranhura tem de o saber ([[people-and-homes#both-slots]]). O código torna isto seguro escrevendo antecipadamente:

1. O **accounts_changing** (`people.py`) escreve uma nota em `/home/.osyr-accounts/pending` (`pending_add`: acrescentada, `fsync`),
   *antes* de executar `useradd`, `userdel`, `gpasswd` ou `chpasswd`. A nota nomeia a ranhura que fez a alteração e, para
   uma remoção, o nome e o uid da pessoa.
2. Depois da alteração leva-a: monta a outra ranhura, retira uma pessoa removida dos seus ficheiros de contas e escreve
   lá a marca de desatualização (`accounts_carry`, `mark_stale`). A nota passa primeiro para `pending.taking` e só é apagada
   quando o transporte termina (`pending_take`, `pending_done`).
3. *Corte em qualquer ponto pelo meio:* a nota continua em `/home`, que as duas ranhuras veem. No arranque seguinte
   o **osyr-accounts-merge.service** (só corre se a marca de desatualização ou uma nota existir) executa `image_accounts` antes de qualquer
   início de sessão. As notas escritas pelo **outro** sistema significam que este é o mais antigo: as contas da outra ranhura são fundidas
   nele e as pessoas aí removidas são retiradas. As notas escritas por este sistema são levadas para a outra ranhura.
4. Uma nota de uma alteração que depois não aconteceu é inofensiva: a outra ranhura funde as contas desta, inalteradas. Uma
   remoção cujo `userdel` falhou é transformada numa simples nota "stale" (`pending_withdraw`) para que ninguém que ainda cá está seja
   retirado.
5. Se a nota não pode ser escrita (`/home` não montado, só de leitura, cheio), uma alteração que tira algo
   (`people remove`, administrador desligado) é recusada antes de algo mudar; as outras alterações seguem e são levadas a partir da
   memória.

Uma atualização de *código* (`osyr update code apply`) é mais simples: guarda os ficheiros antigos, escreve cada ficheiro novo com um nome temporário
e renomeia-o, e escreve o commit novo por último (`write_current`: um ficheiro temporário gravado no disco e renomeado, de modo que
o ficheiro do commit nunca fica vazio). Depois de um corte, o mesmo comando, executado de novo, termina os ficheiros que
ainda são antigos.

:::why
Um corte só pode deixar um de três discos: um onde nada mudou, um onde só a ranhura *não usada* está danificada, ou
um onde o sistema novo está armado para uma só tentativa. Em cada um, o `grubenv` continua a nomear o sistema antigo como aquele para onde
voltar. O preço é honesto: um corte durante a etapa 4 custa a cópia da versão anterior na ranhura antiga, não o computador.
:::
