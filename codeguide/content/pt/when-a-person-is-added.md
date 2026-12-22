---
id: when-a-person-is-added
title: O que acontece quando um administrador acrescenta uma pessoa
summary: O osyr people add do terminal ao primeiro início de sessão da pessoa nova: o sudo, a conta, a pasta pessoal cifrada, a frase de recuperação e a outra ranhura.
commit: 2e7aa764
---

Este percurso segue um comando, `osyr people add ana`, escrito por um administrador num OSYR **instalado**, até
a Ana iniciar sessão pela primeira vez. (Na pen USB o comando é recusado: a pen guarda uma só pessoa.) Os nomes a
negrito são os programas que atuam em cada passo. O que são as peças, e porque é que uma pasta pessoal é cifrada por pessoa, está em
[[people-and-homes]]; esta página só segue a ordem dos acontecimentos.

## Antes de algo correr {#before}

1. O administrador abre um terminal e escreve `osyr people add ana` (acrescente `--admin` para fazer da Ana também administradora).
   O **osyr** ([[osyr-cli]]) encontra o comando em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#add}}. Recusa
   continuar sem um terminal (`NEEDS_TERMINAL`: as perguntas nunca são feitas na conversa, e o assistente só
   pode executar `osyr people list`) e na pen (`STICK`). Verifica também já o nome
   (`name_refusal` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}}: letras minúsculas, dígitos, `_` e
   `-`, até 32 carateres, não um nome de sistema, não uma conta existente).
2. O **osyr** chama `run_root`, que inicia o auxiliar root {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} através do
   `sudo`. O **sudo** pede a palavra-passe **própria** do administrador, neste terminal. A regra do grupo `wheel`
   é `%wheel ALL=(ALL:ALL) ALL` (`/etc/sudoers.d/wheel`): deliberadamente não há nenhuma regra que dispense a palavra-passe para
   este auxiliar. Quem não é administrador pára aqui (`NOT_ADMIN`).

## O auxiliar root arranca {#root}

3. O **osyr-people-root** verifica que corre como root, põe a sua umask a 0077, desliga os ficheiros core e torna-se "não
   despejável" (`undumpable`), para que nenhum outro programa possa ler a sua memória enquanto uma palavra-passe nova e uma [[glossary#recovery-phrase|frase de recuperação]]
   lá estão. Depois `root_main` em `people.py` lê o comando e chama `root_add`.
4. O `root_add` verifica, por ordem: que este é um disco instalado; que o disco consegue dar uma pasta pessoal cifrada
   (`encryption_problem`: um computador instalado antes da v0.60 não tem pasta para as chaves das pastas pessoais, ou tem um `/home` feito
   sem suporte de cifra, e manda reinstalar); e o nome de novo, agora com os ficheiros de contas verdadeiros.
5. Pede a palavra-passe da Ana, duas vezes (`ask_new_password`, três tentativas). A regra (`password_problem`): pelo menos
   `PASSWORD_MIN_LEN` (12) carateres, e nada que o `factorypw.refusal` rejeite (a [[glossary#factory-password|palavra-passe de fábrica]], o
   nome, uma fila do teclado, uma palavra que toda a gente tenta). A razão é rigorosa: esta palavra-passe é também a chave dos ficheiros da Ana.

## A conta e a pasta pessoal são feitas {#create}

6. Antes de algo mudar, `accounts_changing` chama `accounts_note`, que escreve uma linha no ficheiro de pendentes em
   `/home` a dizer que as contas desta ranhura vão mudar. As duas ranhuras do sistema veem `/home`, por isso se a energia falha
   a meio a outra ranhura ainda sabe ([[boot-and-slots]]).
7. O `create_account` escolhe o número de utilizador (`next_uid`: acima de todos os números que uma pessoa alguma vez teve, de modo que o número de uma
   pessoa removida nunca é dado a uma nova) e executa `useradd -M -U -u ...` com os grupos `osyr-people` (e
   `wheel` para `--admin`). O `-M` quer dizer "não fazer pasta pessoal": o auxiliar faz a pasta, cifrada desde o primeiro momento.
8. O **osyr-homekey create** ([[people-and-homes#create]], código em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) corre.
   A palavra-passe chega na sua entrada padrão; a frase de recuperação nova volta no descritor de ficheiro 3. Em `make_home`
   faz a `/home/ana` vazia, sorteia uma chave aleatória, dá a chave ao kernel, define a política de cifra na
   pasta vazia, escreve o [[glossary#key-file|ficheiro de chave]] com dois [[glossary#protector|protetores]] (um selado pela palavra-passe, outro pela frase de recuperação),
   copia `/etc/skel` para a pasta pessoal enquanto a chave está carregada, retira a chave de novo e só então entrega a pasta à Ana e define a palavra-passe dela com `chpasswd`. Como foi um administrador que escolheu esta palavra-passe, o `create_account` chama-o como
   `osyr-homekey create ana --must-change`, e o ficheiro de chave fica marcado `must_change`. Depois o `people.py` define a palavra-passe mais uma vez e remove qualquer envelhecimento de palavra-passe (`set_password`).
9. Se algo nos passos 7 ou 8 falha, a conta é removida de novo (`userdel`) e a pasta pessoal nova e o ficheiro de chave são
   apagados: não fica nenhuma conta que possa iniciar sessão sem uma pasta pessoal cifrada.

## A frase de recuperação {#phrase}

10. O **osyr-people-root** mostra a frase uma vez, no terminal: 14 grupos de 4 carateres (`phrase_of`). Pede-se ao
    administrador que a escreva em papel e depois que escreva de volta **dois** grupos escolhidos ao acaso
    (`confirm_phrase`, `CONFIRM_GROUPS = 2`; Enter mostra a frase de novo, três tentativas erradas param tudo). Quando está certo
    o ecrã é limpo. O texto diz que a frase é **temporária** (`temporary=True`): o administrador entrega-a
    à Ana com a palavra-passe, e ela abre os ficheiros dela só até ao primeiro início de sessão (passo 16).
11. Se a frase não é confirmada, ou o administrador escreve `cancel`, o `undo_create` remove a conta e a
    pasta pessoal de novo, e o resultado é `PHRASE_NOT_CONFIRMED`: ninguém é acrescentado. O OSYR não guarda nenhuma cópia da frase e nenhum
    administrador consegue abrir os ficheiros da Ana sem ela, por isso uma frase que ninguém anotou seria pior do que nenhuma conta.

Para instalações automatizadas há uma segunda maneira: `--password-file` e `--phrase-file` juntos. A frase é então
escrita num ficheiro novo com modo 0600 (`write_new_file`) em vez de ser mostrada.

## A outra ranhura, e o fim do comando {#slot}

12. O `update_admins_record` atualiza a linha `ADMINS=` de `/etc/osyr/install.conf` para que acompanhe o grupo
    `wheel`.
13. Quando o bloco de `accounts_changing` termina, o `accounts_carry` marca a raiz da **outra** ranhura do sistema como desatualizada
    (`image.mark_stale`): no arranque seguinte dessa ranhura, o **osyr-accounts-merge** funde a conta nova antes de qualquer
    início de sessão (`osyr update image accounts`, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}). Uma pessoa numa
    ranhura e não na outra é exatamente o problema que isto resolve; as regras estão em [[updates]]. Se a nota não pôde
    ser escrita, um acrescento continua na mesma (uma remoção seria recusada).
14. O **osyr-people-root** imprime uma linha JSON (`{"ok": true, ...}`); o **osyr** transforma-a em "ana was added. ana logs
    in with that password on the login screen, and there chooses a password of their own and gets a recovery phrase
    of their own: yours then stop opening ana's files." (a ana foi acrescentada. A ana inicia sessão com essa palavra-passe no ecrã de início de sessão, e aí escolhe uma palavra-passe própria e recebe uma frase de recuperação
    própria: as suas deixam então de abrir os ficheiros da ana.) A parte do administrador acabou.

## O primeiro início de sessão da Ana {#first-login}

15. Da próxima vez que o ecrã de início de sessão aparecer, o **osyr-getty** lista as pessoas de novo a partir de `/etc/passwd` e
    `/etc/group`, e o nome da Ana lá está. O percurso a partir daqui é [[when-you-log-in]]: palavra-passe, [[glossary#pam|PAM]], e o
    `osyr-homekey open` a desbloquear a chave.
16. O administrador escolheu a primeira palavra-passe da Ana, por isso o ficheiro de chave dela leva `must_change`. Quando o `osyr-homekey open`
    desbloqueia a pasta pessoal di-lo, e o módulo PAM põe `OSYR_MUST_CHANGE=1` na sessão dela. O **osyr-session --login**
    pergunta-lhe então, antes de o ambiente de trabalho arrancar, a palavra-passe atual e uma nova só dela
    (`forced_change_main` em `login.py`). A mesma palavra-passe de novo é recusada (`SAME_PASSWORD`). Primeiro escreve o
    lembrete `~/.local/state/osyr/phrase-due` na pasta pessoal dela (`mark_phrase_due`); depois o **osyr-homekey passwd** acrescenta a
    palavra-passe nova, e numa última escrita do ficheiro de chave larga a palavra-passe do administrador, substitui o protetor de recuperação
    por um de uma **frase nova** e limpa a marca ([[people-and-homes#must-change]]). A frase nova volta na
    resposta do auxiliar; a Ana vê-a uma vez e escreve dois grupos de volta (`own_phrase_step`), e o lembrete desaparece. A partir de
    agora nem a palavra-passe nem a frase que o administrador viu abrem a pasta pessoal dela (a chave do próprio home mantém-se:
    [[people-and-homes#limits]]). Se ela deixa a palavra-passe
    vazia, a sessão termina e a pergunta volta no início de sessão seguinte; se pára antes de escrever a frase
    de volta, o início de sessão seguinte faz-lhe outra (`phrase_due_main`). Numa consola de texto os mesmos passos correm a partir de
    `/etc/profile.d/osyr-home.sh` ([[login-and-session#session]]). Uma reposição feita por um administrador
    (`osyr people password`) acaba da mesma maneira; veja [[when-you-forget-your-password]].
17. A pasta pessoal da Ana ainda não tem o ficheiro `firstboot-done`, por isso o **osyr-firstboot** corre uma vez para a Ana: as perguntas pessoais
    (língua, teclado, aspeto, e um assistente opcional só dela). A pergunta da palavra-passe é saltada, porque a
    marca foi limpa no passo 16. As perguntas sobre a própria máquina são
    feitas só a um administrador e só uma vez por máquina. Veja [[install-and-first-start]].

:::why
O comando divide-se em dois de propósito. A parte da frente corre como administrador e só pergunta e mostra; o auxiliar
root faz tudo o que é perigoso, verifica cada nome ele próprio, e recebe os segredos só pela entrada padrão. E a
conta nunca fica meio feita: cada passo que pode falhar é seguido do seu desfazer, e a outra ranhura é avisada
**antes** da alteração, não depois, de modo que um corte de energia não perde nada.
:::

## O que pode correr mal {#fails}

| O que acontece | O código de resultado |
| --- | --- |
| um nome que não é permitido, ou já usado | `BAD_NAME`, `SYSTEM_NAME`, `EXISTS` |
| a palavra-passe é curta ou fácil demais | `WEAK_PASSWORD` |
| nenhuma palavra-passe escolhida | `NO_PASSWORD` |
| a frase não foi escrita de volta corretamente | `PHRASE_NOT_CONFIRMED` |
| uma instalação antiga sem chaves de pasta pessoal | `NO_ENCRYPTION` |
| a correr a partir da pen USB | `STICK` |
| no primeiro início de sessão, a palavra-passe do administrador escrita de novo como a nova | `SAME_PASSWORD` |

Os comandos das pessoas são testados sem root por `tests/people_cases.py`, com os duplos de
[[tests-and-bench]] no lugar do kernel.
