---
id: when-you-log-in
title: O que acontece quando escreve a sua palavra-passe no ecrã de início de sessão
summary: Passo a passo, da lista de nomes ao seu ambiente de trabalho: o osyr-getty, o greetd, o ecrã desenhado num terminal, as verificações do PAM, a chave da sua pasta pessoal a ir para o kernel, e o osyr-session a iniciar o sway.
commit: acdc79aa
---

Este percurso é o início de sessão de todos os dias num OSYR **instalado**: o computador arrancou, o volume `/home` cifrado
está aberto, e o ecrã de início de sessão mostra as pessoas do computador. (Na pen USB não há palavra-passe: a sua única
pessoa inicia sessão automaticamente, passo 1 abaixo.) Os nomes a negrito são os programas que atuam em cada passo.

## Antes de tocar numa tecla {#before}

1. O **osyr-getty** corre na primeira consola, o [[glossary#tty1|tty1]], no lugar do habitual `agetty`
   (o `getty@tty1.service.d/autologin.conf` inicia-o). Decide como as pessoas iniciam sessão: na pen USB, um início de sessão
   automático como `osyr`; num disco instalado, sempre com palavra-passe. Veja {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}.
2. Espera por uma placa gráfica a sério, até 45 segundos (`gpu_ready`): num computador lento a placa pode aparecer depois de o
   início de sessão ter começado.
3. Executa `osyr-homekey sweep`, que retira do kernel a chave de cada pessoa que não tem sessão iniciada, e
   garante que cada pasta pessoal tem o modo 0700 (`close_home`). Nada aqui lê o interior de uma pasta pessoal.
4. Escreve a lista de pessoas em `/run/osyr/login-users`, lida só de `/etc/passwd` e `/etc/group`, e inicia o
   **greetd** com {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.
5. O [[glossary#greetd|greetd]] inicia o ecrã, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}, como a conta
   `osyr-greeter`: uma conta sem palavra-passe, sem pasta pessoal e sem acesso à rede. O ecrã põe primeiro um filtro nas suas
   próprias chamadas do sistema (`restrict_sockets` em `login.py`), depois inicia o **cage** (um ecrã gráfico de uma só janela) com o
   terminal **foot** em ecrã inteiro, e desenha lá dentro o ecrã de início de sessão: o logótipo, o relógio, a lista de nomes. As suas
   cores, língua e teclado vêm de `/var/lib/osyr/login-look.conf`, uma cópia que a última sessão escreveu; o ecrã
   nunca lê a pasta pessoal de ninguém. A lista de nomes é lida de novo a cada 2 segundos, por isso uma pessoa adicionada ou retirada entretanto aparece logo ([[login-and-session#greeter]]).
6. O ecrã toca num ficheiro "ready" a cada 5 segundos. O **osyr-getty** vigia-o: se o ecrã não aparece
   em 3 minutos, ou deixa de responder durante 60 segundos, pára o greetd e dá em vez disso o início de sessão de texto simples. Há
   sempre uma maneira de entrar.

## Escolhe o seu nome e escreve a sua palavra-passe {#type}

7. Escolhe o seu nome com as setas ou o Tab e prime Enter (com uma só pessoa, o ecrã vai direto à
   palavra-passe). Cada carácter aparece como um asterisco.
8. Quando prime Enter, o ecrã chama `login()` em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#login}}.
   Fala com o greetd por um socket local com pequenas mensagens JSON: `create_session` com o seu nome, depois, quando o greetd
   pede o segredo, `post_auth_message_response` com a sua palavra-passe. O ecrã esquece a palavra-passe logo a seguir.

## As verificações: PAM {#pam}

O greetd entrega a palavra-passe ao [[glossary#pam|PAM]], a biblioteca Linux que executa as verificações listadas em
{{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}}. O `login` da consola usa a mesma lista.

9. **auth**, por ordem:
   - `pam_faillock.so preauth`: esta conta está bloqueada por demasiadas palavras-passe erradas? Se sim, o
     **osyr-login-locked** imprime o motivo na sua língua e o início de sessão pára. Os limites estão em
     {{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}}: 10 palavras-passe erradas em 15 minutos bloqueiam a
     conta durante 5 minutos.
   - `pam_unix.so` compara a palavra-passe com `/etc/shadow`. Uma errada é contada (`pam_faillock.so authfail`) e o
     greetd responde `auth_error`. O ecrã di-lo e, depois da terceira palavra-passe errada, espera antes da tentativa seguinte
     (`backoff` em `login.py`: 5, 10, 15 ... até 30 segundos).
   - `pam_faillock.so authsucc` limpa a contagem.
   - `pam_osyr_home.so stash` guarda uma cópia da palavra-passe na memória do PAM para o passo 13
     (`pam_sm_authenticate` em {{file:package/osyr-pam-home/src/pam_osyr_home.c}}). A cópia é apagada em todos os caminhos.
10. **account**: a conta não está bloqueada nem expirada; é membro de `osyr-people` (uma conta de sistema nunca recebe
    um ambiente de trabalho); e o `pam_osyr_home.so check` executa `osyr-homekey check`, que olha para o seu [[glossary#key-file|ficheiro de chave]]
    ([[people-and-homes#key-file]]). Um ficheiro de chave em falta ou danificado não pára aqui o início de sessão: a sua sessão
    abrirá bloqueada, e di-lo (passo 13).
11. O ecrã pede ao greetd que faça `start_session` com o comando `/usr/bin/osyr-session --login`, escreve o seu ficheiro "session"
    (para que o osyr-getty deixe de o vigiar), diz que está a iniciar e termina.

## A sua pasta pessoal abre-se {#open}

12. O greetd abre agora a sessão. Correm os passos **session** do PAM: limites, ambiente, a sua língua a partir de
    `/etc/locale.conf`, depois o `pam_systemd.so`, que regista a sessão no [[glossary#logind|logind]] (a parte do systemd que
    sabe quem tem sessão iniciada e onde) e faz a sua pasta de execução `/run/user/<uid>`.
    Arranca também o seu próprio gestor de serviços (`systemd --user`), que lê agora a sua lista de serviços, com a
    sua pasta pessoal ainda fechada: o que lá ativou ainda não se vê (o passo 14 compensa isso).
13. Por fim, o `pam_osyr_home.so open` executa o **osyr-homekey open** e escreve a palavra-passe guardada na sua entrada padrão. Em
    `cmd_open` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_open}}) o auxiliar:
    - verifica de novo a conta;
    - desbloqueia a chave da sua pasta pessoal com a palavra-passe ([[glossary#argon2id|argon2id]], depois ChaCha20-Poly1305: cerca de 2 segundos de propósito);
    - verifica que o identificador da chave coincide com o seu ficheiro de chave e com a política de cifra da própria pasta pessoal (`give_key`);
    - acrescenta a chave ao kernel. A partir deste momento os ficheiros em `/home/<you>` podem ser lidos.

    Se qualquer destas coisas falha, a sessão abre na mesma, mas com `OSYR_HOME_LOCKED=1`, e o passo 14 mostra um aviso em vez
    do seu ambiente de trabalho.

## O seu ambiente de trabalho arranca {#desktop}

14. O **osyr-session --login** corre a partir de `/usr`, não da sua pasta pessoal
    ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}}). Com uma pasta pessoal bloqueada mostra "your home could not be
    opened" (a sua pasta pessoal não pôde ser aberta), espera por Enter e termina a sessão. Se um administrador definiu a sua palavra-passe (`OSYR_MUST_CHANGE=1`), pede-lhe
    primeiro uma nova, não a mesma outra vez, e depois mostra a sua nova [[glossary#recovery-phrase|frase de recuperação]] própria, que escreve de volta
    em parte (`forced_change_main`, [[people-and-homes#must-change]]); a partir daí a palavra-passe e a
    frase do administrador deixam de abrir a sua pasta pessoal (a chave do próprio home mantém-se: [[people-and-homes#limits]]). Se ainda está em dívida uma frase de um primeiro início de sessão interrompido,
    pede só essa. Depois inicia a sua shell de início de sessão.
    Antes, em segundo plano, o **osyr-user-units** faz o seu gestor de serviços voltar a ler a lista, agora que a sua
    pasta pessoal está aberta, e arrancar o que ativou e ele nunca arrancou: os seus serviços e temporizadores,
    `osyr schedule`, a escuta de chamadas se a ligou (`to_start` em
    {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#to_start}}, [[login-and-session#user-units]]).
    Também cria a pasta onde o WirePlumber guarda os seus volumes e dispositivos de som, e reinicia o WirePlumber uma
    vez se ele falhou nessa pasta por ter arrancado antes de a sua pasta pessoal estar aberta
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#wireplumber_state}}).
15. A sua shell lê `~/.bash_profile` (fornecido em {{file:board/osyr/rootfs-overlay/usr/share/osyr/skel/.bash_profile}}),
    que, no tty1, inicia o `osyr-session` de novo, desta vez para o ambiente de trabalho. Lê a sua língua, atualiza os ficheiros da sua
    shell (`osyr-skel-sync`), copia o seu aspeto para o ecrã de início de sessão em segundo plano (`osyr-login-sync`), espera pela
    placa gráfica, escolhe um renderizador e inicia o **sway** com {{file:board/osyr/rootfs-overlay/etc/sway/config}},
    com a sua saída guardada num registo que não pode crescer sem limite (`osyr-logcap`, [[login-and-session#logcap]]).
16. O [[glossary#sway|sway]] inicia a barra, as notificações, o vigia da área de transferência, o serviço que recorda a disposição dos ecrãs ([[desktop#screens]]), o que volta a abrir as janelas da sua última sessão (`osyr ui restore watch`, [[desktop#restore]]), o alternador de janelas do Alt+Tab (`osyr-switcher`, [[desktop#switcher]]) e a barra de separadores do navegador (`osyr-tabbar`, [[falken-apps#tabbar]]), mostra um aviso se o outro navegador não pôde ser mantido atualizado ([[the-box#other-browser]]), e abre o `osyr-console` no primeiro espaço de trabalho:
    as perguntas do primeiro arranque se este é o seu primeiro início de sessão, depois o assistente ([[desktop]], [[assistant]]).

## Quando termina a sessão {#logout}

17. Prime Super+Shift+E (ou escreve `osyr-logout` no lançador). O **osyr-logout**
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py}}) lista as suas janelas abertas, já que o trabalho por guardar
    se perde, com "Cancel" (Cancelar) primeiro. Quando escolhe "Log out" (Terminar sessão), escreve uma marca em `$XDG_RUNTIME_DIR/osyr/`, para que as janelas que se fechem a partir daí não sejam registadas como fechadas; depois fecha por ordem o outro navegador, o Firefox, se estiver aberto, para que as suas janelas possam voltar da próxima vez (no máximo 15 segundos, [[the-box#other-browser-quit]]), e diz ao sway para sair.
18. O sway termina. O **osyr-session** encontra a marca e sai em vez de deixar uma shell no tty1 (só se deixa uma shell
    quando o sway falhou ao arrancar, ou após qualquer falha na pen USB; num computador instalado, um ambiente de
    trabalho que dá erro termina a sessão da mesma maneira). Foi iniciado com `exec`, por isso o seu início de sessão termina com ele. Depois
    o `pam_osyr_home.so` executa o **osyr-homekey close**. Se não tem outra sessão aberta, pede aos seus
    programas restantes que terminem, dá-lhes até 5 segundos, mata o que sobrar e retira a sua chave do kernel: a sua
    pasta pessoal fica trancada antes de o programa de início de sessão terminar ([[people-and-homes#sweep]]). O greetd mostra de novo o ecrã de início de sessão, e o osyr-getty executa a limpeza mais uma vez, caso tenha ficado alguma coisa.
    Veja [[login-and-session#logout]].

:::why
Cada programa aqui faz um pequeno trabalho e guarda o menos que pode. O ecrã não tem privilégios e nunca vê a sua
pasta pessoal; o greetd e o PAM, que são padrão e bem revistos, decidem se a palavra-passe está certa; o módulo PAM só
leva a palavra-passe de um passo ao seguinte; e o único programa que trata das chaves, o `osyr-homekey`, só recebe a
palavra-passe depois de todas as verificações passarem. Se a parte gráfica avariar, o início de sessão de texto do passo 6 continua a funcionar.
:::

As peças com mais profundidade: [[login-and-session]] e [[people-and-homes]]. O que acontece se esqueceu a palavra-passe:
[[when-you-forget-your-password]].
