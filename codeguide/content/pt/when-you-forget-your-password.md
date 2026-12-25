---
id: when-you-forget-your-password
title: O que acontece quando se esquece da palavra-passe
summary: O "Forgot your password?" do ecrã de início de sessão, a frase de recuperação numa consola de texto, e o que um administrador pode e não pode fazer sem a frase.
commit: 4d608411
---

Este percurso começa no ecrã de início de sessão de um OSYR **instalado**, quando uma pessoa não se lembra da palavra-passe. Há
dois caminhos. Com a **frase de recuperação** (os 14 grupos de letras e números que foram mostrados, uma vez, quando a
conta foi feita) nada se perde. Sem ela, um administrador pode dar à pessoa uma palavra-passe nova, mas os ficheiros antigos
ficam trancados. Os nomes a negrito são os programas que atuam em cada passo. Porque é que os ficheiros estão trancados à palavra-passe
é explicado em [[people-and-homes]].

## Caminho 1: a pessoa tem a frase {#phrase}

1. No ecrã de início de sessão ([[when-you-log-in]]) a lista de nomes tem mais uma escolha no fim, **Forgot your
   password?** (Esqueceu-se da palavra-passe?) (`self.users + [self.w["forgot"]]` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}). A pessoa desce
   até ela e prime Enter.
2. O **osyr-greeter** escreve um pequeno ficheiro de marca (`recover`) e termina. Isso termina o **greetd**, e portanto termina o ecrã gráfico
   de propósito.
3. O **osyr-getty** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}) vê que o [[glossary#greetd|greetd]] terminou e que a marca existe. Isto não é
   uma falha, por isso não recorre ao início de sessão de texto com a sua mensagem "screen not available" (ecrã não disponível). Pára a
   sessão de utilizador do próprio ecrã, passa a primeira consola para texto, limpa-a, e executa a consola de recuperação como root,
   a ler e a escrever nessa mesma consola.
4. A consola é `recover_console` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#recover_console}}. Imprime um título e
   uma breve explicação na língua do ecrã de início de sessão (as sete línguas do OSYR estão em `console_words`) e pergunta o
   **nome de utilizador**. Uma resposta vazia termina-a; um nome que não está na lista de pessoas é recusado (`no_person`).
5. Antes de pedir a frase, a consola pergunta ao [[glossary#pam|PAM]] se esta conta pode ser recuperada
   (`recover_account_ok`). O serviço PAM usado é {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, estreito de propósito:
   - `auth` é `pam_deny.so`: **ninguém se autentica por ele**, a frase é a prova;
   - `account` só pede que a pessoa esteja em `osyr-people`, não esteja bloqueada pelo `pam_faillock.so`, e não esteja bloqueada nem
     expirada em `/etc/shadow` (`pam_unix.so`);
   - `password` e `session` também são `pam_deny.so`: este serviço não pode mudar uma palavra-passe através do PAM e nunca abre
     uma sessão, e nunca carrega o `pam_osyr_home.so`.

   Se a conta é recusada, a pessoa vê `ACCOUNT_LOCKED` e pode tentar outro nome.
6. A consola pede a **frase de recuperação** (escrita oculta). O `secret_of` em
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#secret_of}} verifica primeiro a sua forma: os espaços, os traços e as maiúsculas
   não importam, `O`, `I` e `L` são lidos como `0`, `1` e `1`, tem de haver 14 grupos de 4, e um pequeno valor de verificação dentro
   da frase apanha um erro de escrita. Uma frase com um erro de escrita é recusada aqui ("check the 14 groups and type it
   again", verifique os 14 grupos e escreva-a de novo) e **não é contada** para o limite de tentativas do passo 8 (o auxiliar nem sequer é chamado).
7. Pede a **palavra-passe nova** duas vezes (`_new_password`; pelo menos 12 carateres; o auxiliar recusa depois uma fraca). A
   consola desiste após três rondas (`tries=3`) ou após 300 segundos de silêncio (`timeout`).
8. A consola inicia o **osyr-homekey recover** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, código em
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) e escreve o nome, a frase e a palavra-passe nova na sua entrada
   padrão, nunca numa linha de comandos. O `Homekey.cmd_recover` do auxiliar
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_recover}}):
   - verifica de novo que o nome é de uma pessoa e que a conta não está bloqueada (`account_refusal`);
   - aplica o limite de tentativas para esta pessoa e este tipo de tentativa (`tries_allowed`): 5 tentativas erradas em 15 minutos, depois
     uma por minuto. Para além disso a resposta é `RATE_LIMITED` e a consola deixa de perguntar;
   - desbloqueia o **protetor de recuperação** do [[glossary#key-file|ficheiro de chave]] com a frase (`unwrap`, [[glossary#argon2id|argon2id]] e ChaCha20-Poly1305,
     cerca de 2 segundos de propósito). Uma frase errada é `BAD_SECRET` e é contada;
   - verifica que a palavra-passe nova é forte o suficiente, depois chama `Homekey.change_password`: acrescenta um novo [[glossary#protector|protetor]] de palavra-passe
     selado com a palavra-passe nova, executa `chpasswd`, e só então larga o protetor da palavra-passe antiga. Um corte de energia a
     meio deixa sempre uma palavra-passe que abre a pasta pessoal. Mantém o `must_change` do ficheiro de chave como estava
     (`clear=False`): a frase usada pode ser a que um administrador viu, por isso uma pessoa que ainda tinha de escolher a sua
     própria palavra-passe e frase é questionada no início de sessão seguinte como antes ([[people-and-homes#must-change]]).
9. A chave da própria pasta pessoal nunca muda, por isso **nada na pasta pessoal é cifrado de novo** e nenhum ficheiro se perde. A palavra-passe antiga
   simplesmente deixa de a abrir. Como em qualquer mudança de palavra-passe, a alteração é anotada para a outra ranhura do sistema
   antes de o `chpasswd` correr, e levada para essa ranhura depois, para que esta não continue a aceitar a palavra-passe antiga depois de um
   reinício (`then_stale_other`; veja [[updates]]).
10. Em caso de êxito, a consola limpa a contagem de inícios de sessão falhados da pessoa (`reset_faillock`: `faillock --user NAME --reset`).
    Sem isso, as tentativas erradas feitas com a palavra-passe esquecida poderiam bloquear a nova. Diz "Your new
    password is ready" (A sua palavra-passe nova está pronta) e espera por Enter.
11. O **osyr-getty** termina e o systemd inicia-o de novo: o ecrã de início de sessão volta, e a pessoa inicia sessão com a palavra-passe
    nova como em [[when-you-log-in]].

A frase continua válida. Se uma pessoa quer uma nova, o `osyr people recovery` substitui-a (é o `cmd_recovery`; depois
disso a frase antiga deixa de funcionar).

:::why
A recuperação corre numa consola de texto, como root, iniciada pelo `osyr-getty`, e não dentro do ecrã gráfico. O
ecrã não tem privilégios de propósito: é uma conta sem palavra-passe, sem pasta pessoal e sem rede. Um passo que precisa de
root e trata de uma [[glossary#recovery-phrase|frase de recuperação]] não pertence lá. O custo é que o ecrã termina por um momento; o ganho é
que o código do ecrã nunca vê uma frase.
:::

## Caminho 2: sem frase, um administrador repõe {#reset}

Se a frase também está perdida, os ficheiros não podem ser abertos por ninguém: a chave que os abre está selada apenas pela
palavra-passe e pela frase, e não há cópia do administrador ([[people-and-homes#recovery]]). O que um administrador
pode fazer é recomeçar a pessoa do zero.

1. Um administrador, num terminal, executa `osyr people password NAME` (`password` em
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#password}}). Imprime claramente que os ficheiros da pessoa se perdem para ela,
   que são postos de parte **ainda cifrados**, e que o "forgot password" do ecrã de início de sessão é melhor se a frase
   existir. Pergunta `[y/N]`.
2. O **osyr** inicia o **osyr-people-root** com o `sudo`; o sudo pede a palavra-passe do próprio administrador
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}}). O `root_password` recusa repor **a si próprio** (`SELF`: use `passwd`)
   e pede a palavra-passe nova duas vezes.
3. Dentro da alteração que é anotada para a outra ranhura (`accounts_changing`), o auxiliar
   **osyr-homekey reset** (`Homekey.cmd_reset`) recusa enquanto a pessoa tem sessão iniciada (`BUSY`), depois termina
   qualquer programa dela e retira a chave se ainda estiver no kernel ([[people-and-homes#sweep]]), e move a pasta pessoal antiga **e o seu ficheiro de chave juntos** para `/home/.osyr-removed/NAME-DATE-TIME`. Se a frase
   aparecer mais tarde, essa pasta ainda pode ser aberta com ela.
4. O `cmd_reset` chama depois `make_home` como para uma pessoa nova: uma pasta pessoal nova, vazia e cifrada, um ficheiro de chave novo com uma nova
   frase de recuperação, e `must_change=True`, como para uma pessoa acrescentada por um administrador: a palavra-passe foi escolhida por um
   administrador, não pela pessoa.
5. A frase nova é mostrada e dois grupos dela são verificados (`confirm_phrase`, com `temporary=True`), como em
   [[when-a-person-is-added]]: é temporária, e o **osyr** di-lo: "At the next login NAME chooses a password of
   their own and gets a recovery phrase of their own: the ones shown here then stop working." (No início de sessão seguinte, NAME escolhe uma palavra-passe
   própria e recebe uma frase de recuperação própria: as que aqui se mostram deixam então de funcionar.)
6. A pessoa inicia sessão com a palavra-passe que o administrador escolheu. O **osyr-homekey open** relata `must_change`, por isso
   o **osyr-session** inicia `forced_change_main` antes do ambiente de trabalho: a pessoa tem de escolher uma palavra-passe própria,
   não a mesma de novo (`SAME_PASSWORD`). O `osyr-homekey passwd` substitui depois também a frase de recuperação e limpa
   a marca na mesma escrita, e a pessoa vê a sua nova frase própria uma vez e escreve dois grupos de volta. Se deixa
   a palavra-passe vazia ou falha cinco vezes, a sessão termina.

Uma pessoa cuja pasta pessoal foi feita antes da v0.60 (uma pasta simples, sem ficheiro de chave) é mais simples: só a palavra-passe da conta
muda, nada é movido, e o `osyr people password` di-lo no seu resultado.

## O que um administrador não pode fazer {#limits}

- Um administrador **não pode** ler os ficheiros de uma pessoa, nem devolver a palavra-passe antiga: não existe cópia da chave fora
  dos dois protetores selados.
- Um administrador **não pode** repor a sua própria palavra-passe com o comando; precisa da frase, ou de outro
  administrador.
- Uma pessoa que não tem nem a palavra-passe nem a frase perde os seus ficheiros. A reposição guarda a cópia cifrada só para
  que uma frase encontrada mais tarde ainda funcione.

Os testes dos dois caminhos estão em `tests/login_cases.py` (a consola) e `tests/homekey_cases.py` (`recover`,
`reset`), executados com o kernel falso descrito em [[tests-and-bench]].
