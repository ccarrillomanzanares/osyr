---
id: everyday-tools
title: Ferramentas do dia a dia: ficheiros, cópias de segurança, dispositivos e rotinas
short: Ferramentas do dia a dia
summary: O resto do comando osyr: ficheiros e pesquisa de documentos, cópias de segurança, o cofre de palavras-passe, arquivos e formulários PDF, rede e Bluetooth, discos, impressão, digitalização, câmara, reuniões, rotinas, agendamentos, lembretes, o resumo e a tradução.
commit: 0b1e62cb
---

## Porque existe esta peça {#why}

O comando `osyr` ([[osyr-cli]]) tem um **espaço** para cada coisa que uma pessoa faz. A maioria dos espaços tem um capítulo
próprio; este cobre o resto, agrupado por famílias. Partilham algumas regras, e conhecê-las torna cada família
rápida de ler:

- **Ler é grátis, alterar pergunta.** Um comando que só lê responde logo. Um comando que gasta alguma coisa
  (papel e tinta, uma gravação, um descarregamento) ou altera algo importante responde `CONFIRM_REQUIRED` com um
  token de uso único que representa exatamente o que vai acontecer; a conversa repete o comando com `--confirm TOKEN` só depois do
  sim da pessoa. [[guards]] e [[assistant]] explicam o outro lado disto.
- **O assistente nunca vê um segredo.** As palavras-passe, as chaves das cópias de segurança e as [[glossary#recovery-phrase|frases de recuperação]] são escritas pela pessoa no seu
  próprio terminal. Os comandos executados pelo assistente não têm terminal, por isso esses comandos respondem `USER_ONLY`.
- **Os rastos são contagens, nunca conteúdos.** Cada comando escreve uma linha em `tools.log` com as suas palavras e o código de resultado,
  e por vezes contagens (páginas, ficheiros, carateres). Nunca um nome de ficheiro, uma palavra pesquisada ou uma passagem ([[diagnostics]]).
- **Primeiro o local.** A pesquisa, a tradução, as notas de uma reunião e a digitalização correm todas no computador. Quando algo
  tem de ser descarregado (um modelo de tradução), vem primeiro um sim.

As secções abaixo seguem a ordem da tabela.

| Família | Comandos | Ficheiro principal |
| --- | --- | --- |
| Ficheiros e pesquisa de documentos | `osyr files ...` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}} |
| Cópias de segurança | `osyr backup` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} |
| Cofre de palavras-passe | `osyr passwords` | {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}} |
| Arquivos e formulários PDF | `osyr files archive`, `osyr pdf` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} |
| Rede e Bluetooth | `osyr net`, `osyr bt` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} |
| Discos | `osyr disk` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} |
| Impressão, digitalização, câmara | `osyr print`, `osyr scan`, `osyr camera` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}} |
| Reuniões | `osyr meeting` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} |
| Trabalho a horas marcadas | `osyr routine`, `osyr schedule`, `osyr remind`, `osyr brief` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}} e outros |
| Tradução | `osyr translate` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} |

## Ficheiros e pesquisa de documentos {#files}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}} é a ferramenta simples de ficheiros: `osyr files find WORDS [--in FOLDER] [--content]`, `list`, `read [--from N]`
e `undo`. É **só de leitura**. Trabalha na pasta pessoal, nos discos montados, em `/tmp` e em `/usr/share/osyr`
(`ALLOWED`), e nunca lê os lugares ocultos listados em `zones.py` (chaves, palavras-passe, o estado do próprio OSYR), mesmo que
lho peçam. Também recusa um ficheiro que começa como uma chave privada, onde quer que esteja. Uma leitura devolve cerca de `CHUNK` (3000) carateres de cada vez para que um modelo pequeno a consiga tratar, e lê PDF
com `pdftotext`. Com um fornecedor de modelo remoto, a conversa pergunta antes de enviar o conteúdo de um ficheiro para fora. O `files undo`
repõe a versão anterior do último ficheiro que o assistente alterou (o código que faz essas alterações, `edits.py`,
está em [[guards]]).

O `osyr files search WORDS` encontra documentos por **aquilo que dizem**, não só pelo nome: "o PDF do seguro do verão".
É {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}}, totalmente local. Um ficheiro guarda o índice, `~/.local/share/osyr/docsearch.db` (modo 0600,
dentro da pasta do próprio OSYR, que o assistente nunca lê e que a caixa nunca mostra, [[the-box]]). Combina duas
pesquisas:

- **palavras**: SQLite FTS5 (um índice de texto completo), com os acentos neutralizados, de modo que `factura electrica` encontra `Factura eléctrica`;
- **significado**: um pequeno modelo multilingue de [[glossary#embedding|embedding]] (`granite-embedding-107m-multilingual`, `DIM` = 384 números por
  passagem), servido pelo `llama-server` da própria imagem. Um **embedding** é uma lista de números que situa um texto pelo
  significado, de modo que textos parecidos ficam próximos.

As duas listas de resultados são fundidas por posição (**reciprocal rank fusion**, `RRF_K`), com um empurrão para um ficheiro cuja data coincide
com um mês, estação ou ano da pergunta, ou cujo tipo (PDF, folha de cálculo) a pergunta nomeia. Uma passagem tem de atingir
`SEMANTIC_MIN` (0,55) para contar como "sobre" a pergunta.

O que é indexado: Documents, Downloads, Desktop e Notes, mais as pastas acrescentadas com `osyr files index add` e estritamente
dentro da pasta pessoal. Nunca uma pasta oculta, uma ligação simbólica, ou um ficheiro cujo nome diga que contém chaves ou palavras-passe
(`SECRET_NAME`). O texto vem de PDF, ODF, ficheiros Office e texto simples, cada um lido num **processo filho com limites rígidos**
de processador, relógio e memória (`extract_isolated`, `EXTRACT_CPU`, `EXTRACT_WALL`, `EXTRACT_MEM`), porque
um ficheiro é uma entrada não confiável. As imagens são ignoradas: a imagem não tem programa de OCR.

A indexação é um trabalho em segundo plano. {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.timer}} inicia
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.service}} cinco minutos depois de a sessão começar e depois 15 minutos após o fim
de cada execução. O serviço executa `osyr files index run --background` com a prioridade mais baixa de processador e de disco (`Nice=19`,
escalonamento ocioso, `MemoryMax=400M`). A execução é educada: pára com a bateria, sob carga, enquanto o modelo do assistente está
a escrever, nos `CHAT_QUIET` (120 s) a seguir à última linha da conversa, durante uma chamada ou uma gravação, e depois de `RUN_BUDGET` (20
minutos). A execução seguinte continua onde parou, e os ficheiros que não mudaram (por tamanho e hora) não são lidos de novo. Outros
subcomandos: `index status|pause|resume|rebuild|forget|folders|add|remove`.

## Cópias de segurança {#backup}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} faz cópias **cifradas e incrementais** de toda a pasta pessoal para um disco USB ou externo (ou uma
pasta). Comandos: `now`, `list`, `files`, `status`, `verify`, `restore`, `forget`, `schedule`, `key show|enter`.

- Tudo é selado com AES-256-GCM sob chaves derivadas de um segredo de 256 bits, que é a **frase de recuperação**.
  O cabeçalho diz que é só simétrico. A frase é mostrada e introduzida pela pessoa num terminal (`key show`,
  `key enter`); introduzi-la numa instalação nova permite que esse computador leia o disco antigo. Sem terminal, ambos respondem `USER_ONLY`.
- Os ficheiros são cortados em pedaços (`PIECE`, 4 MB) e os pedaços são escritos em pacotes (`PACK`, cerca de 32 MB). Um instantâneo é
  nomeado pela data e hora e por uma etiqueta hexadecimal curta (`SNAP_RE`). A primeira cópia cria a chave.
- `NEVER` lista o que fica de fora: `.cache`, o lixo, o armazenamento da caixa (`.local/share/containers`), as chaves e o estado
  da própria cópia, os dados de sincronização, o índice de pesquisa e o registo das janelas da última sessão (`osyr ui restore`, [[desktop]]). Os ficheiros de modelos (`MODEL_EXT`) também são ignorados.
- `now`, `verify` e `restore` correm **em segundo plano** e terminam com um aviso, a menos que se use `--wait`.
- O `restore` pergunta primeiro e **não apaga nada**: traz os ficheiros de volta para a pasta pessoal (ou para outra pasta com `--to`). Um
  ficheiro que difere do da cópia é primeiro posto de parte em `~/.local/share/osyr/backup-aside` (`ASIDE`), não perdido.
- `schedule DISK --at HH:MM` faz a cópia repetir-se usando o `osyr schedule` (abaixo), e pergunta primeiro.

## O cofre de palavras-passe {#passwords}

O cofre ({{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}}) assenta numa promessa: **o assistente nunca vê uma palavra-passe**. As peças:

| Ficheiro | Função |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/cli.py}} | o comando `osyr passwords` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/vault.py}} | o ficheiro do cofre: `~/.local/share/osyr/passwords/vault.age`, modo 0600, JSON lá dentro |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/agefile.py}} | o formato do ficheiro: **age** v1, um destinatário por frase-chave (scrypt) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/ossl.py}} | primitivas de cifra da libcrypto do OpenSSL através de `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/daemon.py}} | o processo próprio do cofre enquanto está desbloqueado |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/prompt.py}} | a pequena janela onde a pessoa confirma um preenchimento automático com uma tecla |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/sendask.py}} | depois de um preenchimento, a pergunta do chat «enviar o que o navegador respondeu ao modelo remoto?», nessa mesma janela |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/secure.py}} | entrada só por terminal, memória que não pode ser despejada |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/kdbx.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/importcsv.py}} | importação e exportação (KeePass `.kdbx`, CSV do navegador); uma entrada má nunca pára uma importação: uma entrada sem título nem endereço chama-se "no name 1", "no name 2"..., e o resultado conta cada tipo (`import_text` em `cli.py`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/onscreen.py}} | diz às ferramentas de captura de ecrã se uma palavra-passe pode estar agora no ecrã |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/pkcs12.py}} | lê o ficheiro `.p12` / `.pfx` de um certificado pessoal (OpenSSL através de `ctypes`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/certhelper.py}} | o auxiliar de certificados do navegador, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-cert}} |

O cofre é um ficheiro **age** vulgar: em qualquer computador, `age -d vault.age` com a palavra-passe mestra abre-o, de modo que a
pessoa nunca fica presa ao OSYR. O `osyr passwords unlock` (escrito num terminal) abre-o e inicia
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault}}, que guarda em memória apenas a chave de 16 bytes do ficheiro e mais nada; cada pedido
volta a ler o ficheiro. Bloqueia-se sozinho após `LOCK_MINUTES` (10) sem uso, quando o ecrã bloqueia, ou quando lho mandam.
A sua memória é marcada como não despejável e bloqueada na RAM (`harden`). Escuta num socket numa pasta privada da
sessão e só responde aos programas do mesmo utilizador (`SO_PEERCRED`).

Que comandos pode o assistente executar? `list` (sites e nomes de utilizador, nunca uma palavra-passe), `generate`, `fill`, `lock`,
`status` e `delete` (com pergunta). Tudo o que mostra ou leva uma palavra-passe (`show`, `copy`, `add`, `export`) precisa do
terminal em que a pessoa escreveu, por isso é recusado ao assistente com `USER_ONLY`. O `export` olha para o lugar antes de pedir a palavra-passe principal (`writable_place`): uma pasta que não existe, não é gravável ou está num disco só de leitura responde `CANNOT_WRITE` com o motivo e uma sugestão (`cannot_write`); o ficheiro é então escrito inteiro com um nome temporário e posto no seu lugar sem substituir (`write_new_file`; v0.72.0: ver «Onde se escreve uma exportação» abaixo). O `copy` põe a palavra-passe na
área de transferência durante `COPY_SECONDS` (30) marcada como palavra-passe, para que o histórico da área de transferência a ignore.

### Onde se escreve uma exportação {#export-place}

*Novo na v0.72.0.* Muitas vezes exporta-se para uma pen USB, e as pens FAT e exFAT não têm
ligações rígidas, de que precisa a primeira maneira de pôr o ficheiro no seu lugar. O `write_new_file` escreve os dados com um
nome temporário escondido na mesma pasta (`.NOME.PID.ALEATORIO.tmp`, modo 0600) e depois tenta três maneiras, sem nunca
substituir um ficheiro que exista:

1. uma ligação rígida para o nome final (`os.link`), e depois o nome temporário é removido;
2. onde não há ligações rígidas (`NO_LINKS`: FAT, exFAT), o `rename_noreplace`, a chamada de sistema `renameat2` com
   `RENAME_NOREPLACE`: a mudança de nome falha se o nome apareceu entretanto;
3. onde o sistema ou o sistema de ficheiros também não o faz, o `copy_exclusive`: o ficheiro só é criado se não existir
   (`O_CREAT|O_EXCL|O_NOFOLLOW`), é escrito, e volta a ser removido se a escrita falhar.

Uma exportação interrompida a meio pode deixar o seu ficheiro temporário, que pode conter todas as palavras-passe em texto
simples, por isso o `clear_stale_temps` corre primeiro nessa pasta: remove só os nomes que cabem em `TEMP_NAME`, que são
ficheiros normais desta pessoa e cujo processo já não existe, e nunca segue uma ligação. Se o ficheiro já está no seu lugar mas o
nome temporário não se consegue remover, isso não é uma falha. Se uma exportação falha e o ficheiro temporário não se consegue
remover, o `cannot_write` acrescenta que pode ficar um ficheiro escondido na pasta. O ficheiro fica legível só pela pessoa (0600),
mas um disco FAT, exFAT ou NTFS não guarda dono por ficheiro, por isso quem tiver a pen pode lê-lo (a ajuda di-lo e aconselha a
exportação kdbx ou age para uma pen).

O **preenchimento automático** liga isto ao navegador ([[falken-apps]]). O `osyr passwords fill` pede ao cofre que preencha um formulário de início de sessão.
O cofre pede o formulário à extensão web da página, e depois abre a sua própria janela
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-prompt}}) que mostra o site e os nomes de utilizador, cada um com uma letra aleatória. Só a
pessoa que prime uma letra preenche; a palavra-passe vai direta para a extensão, e só numa página cuja origem seja
exatamente a da entrada e só no quadro principal. O `onscreen.py` faz depois com que as ferramentas de captura de ecrã recusem enquanto uma página preenchida
possa ainda mostrar a palavra-passe. Todo o preenchimento (o Super+P da pessoa, `osyr passwords fill` e o preenchimento automático do assistente) passa primeiro por `browser_in_front` em `daemon.py`, que decide o navegador: o navegador Falken, ou o outro navegador (Firefox) só enquanto a pessoa deixou o assistente trabalhar lá, a ligação nomeia o Firefox como o navegador olhado por último e a janela da frente é esse mesmo Firefox. Sempre que não se pode saber, recusa com `OTHER_BROWSER` e palavras para o caso (definição desligada, Firefox ainda não ligado, uma janela privada ou nenhuma página, dúvida), de modo que uma palavra-passe nunca pode ser preenchida numa página que a pessoa não está a olhar ([[falken-apps#firefox]]). Uma janela do Firefox à frente nunca deixa um preenchimento ir para o navegador Falken. No Firefox o cofre só preenche o documento de topo do separador ativo, só uma entrada exatamente da origem desse separador, e a origem é verificada outra vez pela extensão e pelo script da página; quando o resultado não se pode saber, diz-se à pessoa que a página pode ter sido preenchida (`MAYBE_FILLED`), e distingue-se uma página que deita fora um valor que não viu escrever (`NOT_KEPT`). Depois de um preenchimento no Firefox, o `onscreen.py` recusa capturas de ecrã só enquanto um separador do Firefox à vista está num sítio preenchido (`filled-fx`). Cada recusa à tecla da pessoa mostra um aviso com o motivo (`fill_notice` em `passwords/cli.py`); o seu próprio não não mostra nada.

*Novo na v0.72.0.* Três coisas mudaram no preenchimento para o outro navegador.
Primeira: quando a janela do próprio cofre está à frente (Super+P com o cofre bloqueado: a palavra-passe principal escreve-se nela e o
preenchimento segue-se), o `front_for_fill` em `daemon.py` toma a janela que o sway tinha em foco mesmo antes dela, encontrada com
`focus_order`; as janelas do próprio cofre são as que têm o id de aplicação `VAULT_APP_ID` (`falken-passwords`). Qualquer outra janela
à frente é tomada tal como está. Segunda: quando não há ligação mas uma janela do Firefox está aberta e não é a da frente, a
recusa é `OTHER_BROWSER` (incerto), nunca «o navegador não está aberto», que mandava a pessoa na direção errada
(`firefox_window_open`). Terceira: cada `Refused` leva uma palavra curta `at` que diz qual verificação recusou; o `note` escreve-a
no `passwords.log` ao lado do código, para que duas recusas com o mesmo código se possam distinguir (continuam a ser só palavras fixas). Do lado
do navegador, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} regista uma ligação que se fecha logo e sem uma palavra como um só
`unlinked` com o motivo `refused` (o interruptor da pessoa está desligado), e depois fica calado até uma ligação manter o anfitrião,
em vez de escrever `linked` e `unlinked` de dois em dois segundos. Uma revisão posterior trouxe mais três regras (também da v0.72.0). A janela debaixo da do cofre só é tomada se estiver no espaço de trabalho da própria janela do cofre
(`workspace_of`, de modo que uma janela que não está à vista nunca é a escolhida) e só quando a janela do cofre é mesmo a do cofre
(`vault_window_ours`): qualquer programa pode reclamar o app id, por isso o seu processo tem de ser o deste cofre ou um que ele
próprio abriu (`PROMPTS`). Quando o programa na ponta da ligação do lado do navegador não é do próprio OSYR (`link_ok` diz que
não), a recusa é `LINK_NOT_OURS`, uma recusa de segurança que nunca é «o navegador não está aberto» nem «carregue outra vez na
tecla»: o cofre não lhe envia nada, e o `fill_notice` diz à pessoa que reinicie o computador e que, se voltar, o comunique
(o `browser_in_front` deixa-a passar, seja qual for a janela da frente).

O cofre só preenche o Firefox enquanto o uso do Firefox pelo assistente (`browser.engine.firefox`) está ligado: não há um segundo
interruptor. Por isso a pessoa é lembrada, em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}}: o `remind_at_launch` mostra `VAULT_REMINDER` uma vez como
aviso no ambiente de trabalho na primeira vez que o outro navegador abre enquanto existe um cofre e o interruptor está desligado (um ficheiro
de marca lembra-o), e o `vault_made` mostra-o quando um cofre é criado ou importado enquanto o outro navegador está instalado.
O `osyr passwords status` acrescenta a mesma linha enquanto o outro navegador está instalado e o interruptor desligado
(`firefox_line`; `firefox_switch_off` nos dados). Novo na v0.72.0: o aviso vem uma só vez, o que acontecer primeiro:
o `show_vault_reminder` não faz nada quando o `reminded` diz que já foi mostrado, e escreve a marca
(`~/.local/state/osyr/vault-firefox-reminded`) antes de mostrar o que quer que seja. Se a marca não se consegue escrever (disco
cheio ou só de leitura), uma bandeira em `$XDG_RUNTIME_DIR` limita-o a uma vez por sessão; sem nenhuma das duas não é mostrado, por isso
nunca vem em cada arranque. O `status` olha primeiro para o interruptor e só depois, de forma barata, para se o navegador está lá
(`vault_reminder_line`, `looks_installed`), porque uma verificação completa dos ficheiros do navegador é lenta de mais para cada `status`.

**Depois de um preenchimento**, uma página poderia voltar a escrever a palavra-passe de uma forma que o navegador não
consegue esconder, por isso um modelo remoto recebe o que o navegador responde só depois do sim da pessoa
([[when-you-ask#wrong]]). O `sendask.py` pergunta-o no mesmo tipo de janela do cofre, com `daemon.ask_person`
(`{"action": "send"}`): na área de trabalho que se vê, não no terminal do chat, que o navegador acabou de tapar. O
`show_send` do `prompt.py` diz o site e o fornecedor; uma letra ao acaso é «sim, desta vez», outra «sim para este site
até o cofre bloquear», Esc é não. O `wait_alone` só aceita uma letra quando a janela tem o foco (`sway_focused`, ou o
aviso de foco do terminal) e passaram `ARM` (2 s) sem nenhuma tecla, e só premida sozinha (`ALONE`, 0,6 s): uma frase
escrita para o chat não responde nada e faz recomeçar a espera. Fechada ou sem resposta (`PROMPT_WAIT`, 60 s) é não
responder, o que não diz nada ao modelo. O `marker_hold` mantém o `prompt.up` enquanto houver alguma janela deste tipo.
O `vault_id` é o processo do cofre aberto (o seu pid e a hora de início enquanto tem o bloqueio de `vault.pid`): o chat
guarda com ele um «sim para este site», por isso o sim acaba quando o cofre bloqueia e esse processo termina.
As janelas do cofre pedem ao terminal que marque o que se cola, e um texto colado marcado nunca conta como a tecla.

**Certificados pessoais.** Alguns sites (sobretudo administrações públicas) identificam uma pessoa por um certificado durante o
handshake TLS, em vez de uma palavra-passe. O cofre guarda também esses, numa lista `certificates` ao lado das palavras-passe, no
mesmo ficheiro cifrado, e o navegador só pede um através da janela do cofre:

1. `osyr passwords certificate import FICHEIRO` (o da própria pessoa: `USER_ONLY` para o assistente, como todos os comandos de passwords,
   que ele não pode executar) lê o ficheiro com `pkcs12.py`. A palavra-passe do ficheiro escreve-se no terminal
   (`secure.read_secret`) e nunca se guarda: o que se guarda é o certificado, as autoridades que o emitiram (por
   ordem) e a chave como PEM PKCS#8 sem cifra, dentro do ficheiro age. Um certificado expirado, uma palavra-passe errada ou um
   ficheiro sem a sua chave é recusado em palavras simples. As exportações antigas do Windows (RC2-40) precisam do fornecedor `legacy`
   do OpenSSL, que o `pkcs12.py` carrega. O `vault.py` mantém um marcador vazio, `certificates.on`, ao lado do cofre enquanto este tem um,
   para que o navegador saiba se deve sequer perguntar enquanto o cofre está bloqueado.
2. Quando um site pede um certificado, o motor do separador (o cog, com o patch do OSYR; ver [[falken-apps]]) inicia
   `osyr-vault-cert` e escreve o anfitrião, a porta e a página na sua entrada padrão. O `certhelper.py` responde `NONE` de imediato
   quando o cofre não tem nenhum certificado ou o anfitrião tem mais de 100 letras. Depois verifica o próprio servidor com uma ligação
   TLS sua (`probe_server`, melhor esforço, 8 segundos no máximo, ignorada atrás de um proxy): em TLS 1.3 o motor é
   questionado antes de ter verificado o servidor, por isso um servidor em que o sistema não confia recebe `NONE` sem janela. Abre a janela
   que pede a palavra-passe mestra quando o cofre está bloqueado, e depois envia `{"op": "certificate"}` ao cofre.
3. O `daemon.py` só responde a esse pedido quando o processo que pergunta é o Python do sistema cujo pai é o
   motor de um dos separadores do navegador (`cert_helper_tab`: o seu pid e hora de início em `tabs.json`, o seu programa cog).
   Diz então `{"asking": true}`, e o auxiliar torna-se não despejável antes de chegar qualquer segredo. Pergunta à
   pessoa na sua janela (o `show_certificate` do `prompt.py`: o site que pede, depois o site da página se for outro,
   com um aviso, cada nome inteiro; uma letra aleatória por certificado; Esc não envia nada; os expirados são mostrados mas não
   oferecidos; um bloqueio do cofre termina a pergunta). Depois de uma letra, e só então, responde o PEM, que o auxiliar
   escreve ao motor com o caminho do socket do cofre: o motor só guarda o sim enquanto esse socket for o mesmo.
   O `passwords.log` recebe apenas palavras fixas.

**Guardado para outro endereço.** Um preenchimento precisa exatamente da origem da página. Quando não há nenhuma
entrada, a recusa `NO_ENTRY_FOR_SITE` diz agora também se há entradas guardadas para um endereço próximo (*novo na
v0.73.0*). O `near_sites` em `vault.py` procura entradas do mesmo domínio registado (`registrable`, uma regra
aproximada sem lista de sufixos públicos). Só nomeia as do mesmo host, com ou sem um `www.` à frente (outro esquema ou
outra porta); as entradas de outros hosts desse domínio são só contadas, porque `victim.github.io` e `evil.github.io`
parecem-se e nomear uma na página da outra levaria a pessoa a escrever lá uma palavra-passe guardada. O serviço só põe
os nomes na resposta quando quem chama os pede (`"names": true`), e o `fill` em `cli.py` só os pede para a pessoa: a sua
tecla (Super+P, o aviso) ou um terminal seu, nunca quando é o chat a executá-lo (`OSYR_CHAT_SESSION`). O `near_words`
mostra então os nomes (limpos por `clean_site`: só os caracteres de um endereço, no máximo 80) com o endereço da própria
página e o aviso "se o endereço parecer estranho, não escreva a sua palavra-passe"; o assistente recebe só quantas há,
com o conselho de ver `osyr passwords list` num terminal. Nunca aconselha a acrescentar a palavra-passe para a página
que está à frente: um endereço parecido é exatamente o que é o phishing.

O `list` e o `status`, as duas respostas do cofre que o assistente pode ler, não mudam: só contam e listam palavras-passe.

## Arquivos e formulários PDF {#archive-pdf}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}} é o `osyr files archive list|test|extract|create`, para zip, tar (gz, xz, zst, bz2), 7z e rar
(um rar não pode ser criado). Um arquivo é uma entrada não confiável, e o cabeçalho do ficheiro lista aquilo contra que se protege:

- Tudo é **verificado antes de se escrever um único byte**: nenhum caminho absoluto nem `..`, ligações que ficam dentro, nenhum ficheiro
  de dispositivo, fifo nem bit [[glossary#setuid|setuid]], no máximo `MAX_ENTRIES` (50 000) entradas e um limite de tamanho (`RATIO` 10 vezes o arquivo,
  no mínimo `FLOOR`, e deixando sempre `MARGIN` de espaço livre).
- Extrai para uma **pasta nova** ao lado do arquivo, primeiro para uma pasta de trabalho oculta, e só a move para o lugar
  depois de uma segunda verificação. Nunca escreve por cima de um ficheiro existente sem um sim.
- O zip e o tar usam os leitores do próprio Python; o 7z e o rar usam o `bsdtar` (libarchive), que não consegue abrir arquivos cifrados.
  Uma palavra-passe é escrita pela pessoa; nunca é um argumento e nunca vai num resultado. O Python da imagem tem os módulos `lzma`, `bz2` e `zstd` para os tar comprimidos (ativados no defconfig; antes da v0.64.0 não tinha nenhum, e todos os `.tar.xz`, `.tar.bz2` e `.tar.zst` eram dados como danificados).
- O `tarfile` do Python confia nos tamanhos e contagens escritos nos cabeçalhos de um arquivo. O `GuardedInfo`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py#GuardedInfo}}) põe limites aos seus leitores de cabeçalhos: um nome longo
  ou um cabeçalho pax acima de `HEADER_READ_MAX` (2 MB), mais de `HEADER_CHAIN_MAX` (4) cabeçalhos ou `HEADER_BYTES_MAX`
  (4 MB) antes de um ficheiro, um cabeçalho pax com mais de `PAX_RECORDS_MAX` registos ou um ficheiro esparso em mais de
  `SPARSE_MAX` pedaços são recusados como absurdos. Também é recusado um `.tar.zst` comprimido com uma janela acima de `ZSTD_WINDOW_MB` (128).
- `list`, `test` e `extract` leem num **processo filho** (`in_child`): um fork do mesmo programa, com as mesmas
  permissões, com a memória limitada a `AS_LIMIT` (1 GiB) e o tempo de CPU a `CPU_LIMIT` (600 s para `list`,
  3600 s para os outros); o `bsdtar` herda os limites. A resposta volta como JSON por um pipe. Um filho que esgota
  os recursos ou morre responde `ARCHIVE_UNREADABLE` («demasiado grande para ler com segurança»), e o pai
  apaga a sua pasta de trabalho oculta.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} é o `osyr pdf form fields` (as caixas de um formulário: número, etiqueta, tipo, opções) e
o `osyr pdf form fill FILE --values JSON`. Preenche caixas **AcroForm** reais (texto, caixas de seleção, botões de opção, listas)
com o `qpdf`, que está na imagem como parte do sistema de impressão. Um formulário plano ou só XFA não pode ser preenchido, e o
comando di-lo. Uma assinatura nunca é preenchida e nada é alguma vez assinado ou enviado. O original fica intacto: o
resultado é feito numa pasta privada, lido de volta e comparado com o que foi pedido, e depois copiado para
`<name>-filled.pdf` (o sufixo é traduzido, `SUFFIX`), com os scripts e as ações retirados. O `fill` pergunta primeiro.

Um único exame de um PDF decide se é um formulário (`pdf_is_form`): uma varredura de bytes dos primeiros 8 MB e, para objetos empacotados ou um ficheiro maior, `qpdf` com limite de tempo. Um pedido que examina vários ficheiros (`osyr files find` assinala formulários entre os seus três primeiros resultados) partilha um único orçamento de 20 segundos, para que um `qpdf` lento não possa gastar os 30 segundos de um pedido.

## Rede e Bluetooth {#net-bt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}} é o `osyr net status|firewall|wifi scan|wifi connect|wifi disconnect`. A wifi é tratada pelo **iwd**: o estado
é lido por D-Bus com o `busctl` (JSON, sem análise de texto). A ligação usa o `iwctl`, conduzido de modo a que a palavra-passe nunca
apareça numa lista de processos. O `--password` existe, mas a sua ajuda diz que outro programa o pode ver; as melhores formas são
deixar que ele pergunte, ou `--password-stdin`. A firewall é [[glossary#nftables|nftables]]; o `net firewall` só a **lê**, através de um único comando
`sudo` sem palavra-passe. Os ficheiros que preparam isto:

- {{file:board/osyr/rootfs-overlay/etc/iwd/main.conf}}: o iwd só se associa (`EnableNetworkConfiguration=false`); `AddressRandomization=network`
  dá um endereço de hardware diferente em cada rede, mas o mesmo sempre que se volta à mesma rede; a espera
  entre pesquisas em segundo plano cresce até no máximo 30 s (`MaximumPeriodicScanInterval`).
- {{file:board/osyr/rootfs-overlay/etc/systemd/network/20-wired.network|os dois ficheiros .network}} e `25-wireless.network`: DHCP, com preferência
  pelo cabo (métrica de rota 100 contra 600).
- {{file:board/osyr/rootfs-overlay/etc/systemd/resolved.conf.d/10-osyr.conf}}: LLMNR, DNS multicast e DNSSEC desligados.

### O localizador de wifi {#wififind}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wififind.py}} é um pequeno serviço, `osyr-wififind.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-wififind.service|a sua unidade}}, arrancado por
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-wififind|um lançador de três linhas}}). Existe porque, num computador com placa Realtek RTL8723BE, o iwd demorou 4,5 minutos depois de um arranque a encontrar uma rede que conhecia, embora o rádio ouvisse os vizinhos e mais uma procura a tenha encontrado de imediato; o diário não dizia o que cada procura via, por isso não se conseguia distinguir a placa do router. Faz duas coisas, e só enquanto o computador tem um dispositivo wifi, o iwd conhece uma rede com ligação automática, o wifi está ligado e a estação do iwd está em `disconnected`:

- **Um rasto.** `Service.tick` olha e escreve uma linha JSON no diário com a etiqueta `osyr-wififind`: os segundos desde o início da procura, o estado da estação, quantas redes o iwd lista, quantas delas não são conhecidas e, de cada rede conhecida, se foi vista e com que sinal. As redes conhecidas são `known#1`, `known#2`... pela ordem dos seus nomes: **não se regista o nome de nenhuma rede**. A API D-Bus do iwd não dá canal nem frequência; por isso, enquanto falta uma rede conhecida, cada linha leva também um objeto `radio` que `Radio.probe` pergunta ao núcleo e ao BlueZ (três leituras do `iw`, o rfkill do sysfs e o estado do BlueZ; só contagens e números, nunca um nome nem um endereço): as redes ouvidas por frequência, o sinal mais forte e o mais fraco, o domínio regulatório, a sondagem de canais do controlador, se a lista de varrimento do próprio núcleo tem a rede guardada e em que frequência, e o estado do Bluetooth. Isto distingue um rádio surdo em alguns canais de um ponto de acesso mudo e de um Bluetooth que ocupa a antena partilhada. Um problema com estas perguntas extra é registado uma vez (`diag_error`), nunca a cada olhadela. O `osyr-diag` já recolhe o diário inteiro do arranque, por isso as linhas chegam ao relatório.
- **Uma escada.** `Ladder.step` decide, sem entrada nem saída próprias, a partir dos tempos de `LADDER`:

  | Segundos sem a rede | O que faz |
  | --- | --- |
  | 30 e 60 | pede uma procura ao iwd (`Client.scan`; «ocupado» não faz mal) |
  | 90 | desliga e liga a placa (`Service.reset_card`: `Powered` do iwd a false, uma pausa, a true) e procura |
  | depois a cada 60 | uma procura; no máximo mais um reinício da placa a cada 10 minutos |
  | 900 | deixa de pedir; só deixa rasto a cada 5 minutos. Uma procura nova começa quando o iwd se liga, o wifi é desligado e ligado, o iwd reinicia ou o computador acorda da suspensão |

Não faz nada quando a pessoa desligou o wifi (`Powered` a false, ou um bloqueio rfkill dessa placa: `rfkill_blocked`),
enquanto se está a fazer uma ligação (`connecting`), sem uma rede conhecida, ou quando o iwd já tem a rede na sua lista.
Também nunca vai contra uma decisão da pessoa: depois de um `Disconnect` (estado `disconnecting` visto numa olhadela ou
na saída do gdbus) não faz absolutamente nada, porque o iwd desliga a ligação automática dessa estação e uma placa
desligada e ligada voltaria a ligá-la; enquanto um `iwctl`, ou um `busctl` de outro, fala com o iwd
(`foreign_wifi_activity`, uma olhadela à lista de processos) nem faz scan nem reinicia, nem durante 5 minutos depois. Com
um cabo que tem rota por omissão (`wired_up`), ou outra placa wifi ligada, continua a fazer scan mas nunca reinicia a
placa. Cada placa wifi tem a sua própria escada.

Antes de qualquer chamada pergunta ao bus se o iwd tem dono (`NameHasOwner`), por isso nunca arranca o iwd; depois
pergunta ao iwd com `busctl` (`Client.snapshots`, que responde com dicionários simples e lança `IwdError` perante
qualquer coisa estranha) e é acordado pelo `gdbus monitor` (`Monitor.wait`) em vez de um temporizador: enquanto está
ligado dorme até o iwd avisar, com uma olhadela de segurança a cada 10 minutos, e uma procura que não leva a lado nenhum
(passados os 15 minutos, ou a rede ouvida durante 2 minutos sem o iwd se ligar a ela) olha no máximo de 2 em 2 minutos.
Uma linha de rasto só se escreve quando algo muda (o estado, uma ação, um sinal que se mexe 6 dB ou mais), senão a cada
10 s, 30 s ou 5 minutos. Todo o erro é apanhado, registado e seguido de uma pausa mais longa: não pode entrar num ciclo
de falhas. Corre com uma conta própria, `osyr-wififind` (em {{file:board/osyr/users.txt}}), em nenhum grupo: a política D-Bus do iwd só deixa
falar root, `wheel` e `netdev`, e `netdev` pode chamar tudo, por isso {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-wififind.conf|um ficheiro de política}} deixa esta única conta chamar só a lista de
objetos, `Properties` e `Station.Scan` e `GetOrderedNetworks`; a unidade não lhe dá capacidades, um sistema só de
leitura, só sockets Unix e netlink (`AF_NETLINK`, só para as leituras do `iw`, que não precisam de root) e nenhuma rede IP. Escreve um único ficheiro, `/run/osyr-wififind/state.json`, que o
`looking_for`, em `net.py`, lê (com `read_state`, que não confia em nada do que lá está, e `describe`) para que o `osyr
net status` possa dizer `Looking for "HomeNet": not seen for 270 s (4 other networks heard).` ou, quando a rede se ouve
mas não se liga, que a palavra-passe guardada pode estar errada.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} é o `osyr bt status|on|off|reset|scan|connect|disconnect|remove`, sobre o BlueZ com o `busctl`. O `connect` emparelha
se for preciso, marca o dispositivo como de confiança e liga-o. Um dispositivo é encontrado por endereço ou nome; se dois coincidirem, **nenhum
é escolhido**. Um dispositivo nunca emparelhado antes precisa de um sim que mostre o seu nome, endereço e tipo. Um dispositivo que diga também ser
um teclado não é posto como de confiança e só o seu som se liga. Um dispositivo que não está entre os do BlueZ, ou que lá
está mas nunca foi emparelhado, é procurado por uma descoberta que o próprio `connect` executa e mantém viva até acabar
(o BlueZ larga um tal dispositivo cerca de 30 s depois de uma descoberta acabar); se não for encontrado, responde
`BT_NOT_FOUND` com o que fazer (modo de emparelhamento). Escrito num terminal, a pergunta do primeiro emparelhamento é
feita ali mesmo (`connect_here`, com um sim lido em qualquer das sete línguas); o chat recebe `CONFIRM_REQUIRED` como antes. O `connect` verifica o que afirma: o
dispositivo está ligado (`is_connected`), e para auscultadores ou uma coluna a sua saída de som apareceu dentro de
`SINK_SECONDS` (10) e foi feita a predefinida (`wait_sink`, `wpctl set-default`); senão `BT_CONNECT_FAILED` ou
`BT_NO_SOUND`. O microfone de um auricular não é configurado aqui: a sugestão depois do `connect` (`SOUND_GOES`) diz que, se o auricular
tiver um, o OSYR escuta com ele a partir da próxima vez que a escuta começar, e que `osyr audio mic use computer` mantém o do
computador. A decisão é a regra única em {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} ([[voice#micpick]]); o `connect`, o `disconnect` e o `remove`
só chamam `micpick.forget`, para que a decisão guardada do push to talk não volte a ser usada. Novo na v0.72.0.

### Um adaptador que desaparece depois da suspensão {#bt-recover}

*Novo na v0.73.0.* Em alguns portáteis (visto a 22 de dezembro de 2026 com um Realtek RTL8822CE) a parte Bluetooth da
placa wifi sai do barramento USB quando o computador acorda da suspensão e não volta até um reinício.
O {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-bt-recover}} trá-la de volta. Corre como root com uma palavra fixa
e nada mais; cada caminho que escreve é construído com nomes fixos, e os valores que lê dos seus registos são antes
verificados com padrões estritos.

- **Antes da suspensão**, o gancho {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-bt-sleep}}
  (o systemd executa os ficheiros dessa pasta à volta de cada suspensão) executa `osyr-bt-recover pre`: anota que
  adaptadores existem e que dispositivo USB é cada um. Num computador que se sabe que perde o adaptador (o seu id USB
  está em `BTUSB_UNLOAD_IDS`, ou já se perdeu uma vez aqui) descarrega primeiro o controlador, `btusb`.
- **Depois da retoma**, o gancho arranca o
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-recover.service}} sem esperar, de modo que a retoma nunca
  espera por ele. O `osyr-bt-recover post` volta a carregar o `btusb` se foi descarregado; se havia um adaptador antes da
  suspensão e agora falta, o `recover` tenta três passos por ordem, cada um seguido de uma espera de até 5 segundos pelo
  adaptador: recarregar o `btusb`; desligar e ligar esse único dispositivo USB (`authorized`); cortar e repor a energia
  da sua porta USB (`disable`). Nunca mexe no controlador USB, que também tem o teclado e a câmara, e os passos 2 e 3 só
  atuam se o dispositivo na porta for o anotado e não for um hub. Quando um passo resulta sem que o controlador tenha
  sido descarregado antes, o adaptador é escrito em `/var/lib/osyr/bt-lost`, e a partir daí o `btusb` é descarregado
  antes de cada suspensão neste computador.
- **Em cada arranque**, o {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-note.service}} (pedido pelo
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/10-osyr-bt-note.conf}}, porque uma
  atualização do código traz ficheiros, não as ligações que o `systemctl enable` faz) executa `osyr-bt-recover note`, que
  anota o adaptador presente. O registo do computador é esquecido depois de `EXPIRE_BOOTS` (5) arranques sem adaptador,
  ou quando se encontra outro dispositivo na sua porta.

Os registos são `/run/osyr/bt-seen` (este arranque) e `/var/lib/osyr/bt-adapter` (este computador), uma linha por
adaptador com a sua porta USB, o seu id, se é removível e se se pode "perder". Uma pen USB Bluetooth que foi tirada não
está perdida: foi desligada. O `osyr bt` lê estes registos (`adapter_was_seen`), de modo que, quando não há adaptador
mas se viu um que se pode perder, responde `BT_ADAPTER_LOST` com a dica de executar `osyr bt reset`, em vez de "este
computador não tem Bluetooth".

O `osyr bt reset` (`reset` em `bt.py`) faz os mesmos passos à mão, através do ajudante de root
`osyr-settings-root bt-reset` ([[security-hardening]]), que qualquer pessoa pode usar. Um trinco
(`/run/osyr/bt-recover.lock`) impede que corra ao mesmo tempo que a recuperação depois de uma retoma (`BT_BUSY`). Se o ficheiro do trinco não puder ser criado, a recuperação corre sem ele e regista o motivo (só o nome do erro). As
respostas: `BT_PRESENT` (o adaptador está lá, nada a fazer), `OK` com o passo que resultou, `BT_NO_ADAPTER` (nunca se
viu nenhum, ou o que se viu era uma pen USB que não está ligada) ou `BT_RESET_FAILED` com os passos tentados e o
conselho de reiniciar. Cada passo fica no journal com a etiqueta `osyr-bt-recover`. Um adaptador que não está no USB não
se recupera assim: só um reinício o traz de volta.

## Discos {#disk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} é o `osyr disk list` e o `eject NAME`. O trabalho é feito pelo
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-automount}}, iniciado como root por `osyr-automount@<partition>.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-automount@.service}}) quando a regra udev
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-automount.rules}} vê um sistema de ficheiros de USB ou de cartão SD. Monta o disco para a **pessoa
que está no ecrã** (a sessão ativa em seat0) em `/run/media/<person>/<name>` com o utilizador e o grupo dessa pessoa; com
ninguém com sessão iniciada, espera por um início de sessão. `/run/media/<person>` pertence ao root, por isso a pessoa não pode
plantar lá uma ligação simbólica. Nunca toca no disco a partir do qual o sistema corre. Os discos cifrados ([[glossary#luks|LUKS]]) não são montados; um aviso di-lo. O `eject` desmonta
através de uma única regra `sudo` sem palavra-passe, e o auxiliar verifica que o disco está debaixo da pasta do próprio utilizador, de modo que cada pessoa
ejeta só os seus.

Quando o `eject` falha porque o disco está em uso, o `holders` procura em `/proc` os programas de quem pede que têm
um ficheiro ou a sua pasta no disco, e a resposta `DISK_BUSY` nomeia-os ("still in use by ...", só nomes, nunca os seus
argumentos) e diz para ainda não desligar; qualquer outra falha é `DISK_EJECT_FAILED`, que também diz para não
desligar. Quando o `list` não encontra nenhum disco mas há um telemóvel ou uma câmara ligados por cabo no seu modo de
transferência de ficheiros (`phone_cable`: uma interface USB da classe de imagem, ou uma que se chama a si própria MTP,
lida de `/sys`), acrescenta que um telemóvel não é um disco: o OSYR não consegue abrir telemóveis assim (MTP não é
suportado), e o caminho é o `osyr share` pelo wifi ([[sync-and-sharing]]) ou uma pen USB.

**Discos que o Windows deixou sujos** (novo na v0.72.0). Um volume que o Windows não
fechou limpamente (arranque rápido, hibernação, retirado sem ejetar) é recusado para escrita pelo kernel. Quando o
primeiro `mount` falha, o `add` no `osyr-automount` tenta de novo com `ro`, nunca com uma opção de forçar, porque escrever poderia
corromper o que o Windows deixou a meio. O aviso diz que o disco é só de leitura e porquê; um disco que não se consegue
abrir de todo recebe o motivo no seu aviso. Nos dois casos o `write_note` deixa uma pequena nota JSON em
`/run/osyr-disks/<partition>` (`NOTES`; escrita pelo root, removida pelo `drop_note` quando o disco é desligado). A nota contém a etiqueta
do disco, o dispositivo e o motivo, que são da própria pessoa, por isso (v0.72.0) é feita `root:<grupo da pessoa>` com modo 0640
(era 0644): escrita com um nome temporário que primeiro se remove se houver algo lá, criada com `O_EXCL|O_NOFOLLOW`, e depois
renomeada. Leva também um campo `disk`, o disco inteiro a que a partição pertence (`disk_of` em `disk.py`: «sdb» para `/dev/sdb1`,
lido de `/sys`, ou então do nome). O `osyr disk list` lê as
notas do uid de quem chama (`notes` em `disk.py`): um disco aberto só de leitura é mostrado como só de leitura com o seu motivo
(`read_only` e `reason` no JSON), e um disco que não se conseguiu abrir é listado como «não aberto» (`not_opened`, a partir de `unopened`)
em vez de ficar escondido, exceto uma partição falhada ao lado de outra do mesmo disco inteiro que abriu (o `unopened` compara os
campos `disk`): uma pen USB sem tabela de partições mostra por vezes uma partição falsa que não se consegue montar, enquanto a própria
pen está aberta. O mesmo auxiliar só escreve a nota: nunca impede que um disco seja aberto.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diskwatch}} (serviço {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-diskwatch.service}}) lê o registo
do kernel à procura de erros de E/S e de "Medium not present" e avisa no ecrã, no máximo uma vez por 10 minutos (`QUIET`) por dispositivo.

## Impressão, digitalização e câmara {#print-scan-camera}

A **impressão** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}) é **só sem controladores**: impressoras IPP Everywhere e AirPrint, encontradas na rede
pelo Avahi, ou por USB através do `ipp-usb`. Não há controladores de impressora no OSYR. O CUPS (o sistema de impressão) cria uma fila
na primeira vez que se usa uma impressora e esquece-a quando está inativo (`IdleExitTimeout 60`), de modo que nada fica configurado. A sua configuração
{{file:board/osyr/rootfs-overlay/etc/cups/cupsd.conf}} tem a interface web desligada, sem navegação na rede, e apenas acesso local. Comandos: `list`,
`file`, `queue`, `cancel`, `default`. O `print file` **nunca imprime sem um sim**: sem o `--confirm` certo
responde `CONFIRM_REQUIRED` listando impressora, ficheiro, páginas, cópias e folhas, e o token fica ligado a tudo isso e ao
tamanho e à hora do ficheiro, de modo que um sim para uma coisa não imprime outra. Imprime PDF, imagens e texto simples;
os ficheiros de escritório são primeiro transformados em PDF pela sua aplicação.

As **impressoras e digitalizadores USB** passam pelo `ipp-usb` ({{dir:package/ipp-usb/}}, um programa Go construído pelo [[glossary#buildroot|Buildroot]]).
A regra udev {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-printers.rules}} inicia
{{file:board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service}} quando se liga uma impressora com a classe USB para IPP. Corre como root
dentro de uma caixa de areia apertada, e a sua configuração {{file:board/osyr/rootfs-overlay/etc/ipp-usb/ipp-usb.conf}} publica a impressora **só no loopback**
(`interface = loopback`), nunca na rede. Uma segunda unidade, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-printer-notice}}
(`osyr-printer-notice@.service`), diz à pessoa se a impressora funciona sem controlador ou não.

A **digitalização** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}) usa o SANE com o backend `sane-airscan` (eSCL e WSD), também sem controladores
({{file:board/osyr/rootfs-overlay/etc/sane.d/dll.conf}} não carrega nenhum outro backend). O `scan page` faz um ficheiro **novo** em `~/Documents` (PDF, ou PNG);
um nome que já exista fica com " (2)", de modo que não precisa de pergunta. O `scan add` acrescenta uma folha a um PDF que o `scan page` fez
(reconhecido pela sua etiqueta de produtor). O `scan read` lê o texto de uma página com o **modelo de visão**: a imagem não tem programa
de OCR, e com um fornecedor remoto a conversa pergunta antes de a página sair do computador.

A **câmara** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}}) tem `status` e `photo`. Uma fotografia pergunta **de cada vez**, com um bilhete de uso único e
nunca "sempre". Só é tirada na sessão gráfica, e só depois de a barra de estado ter dito que está a mostrar
`● CAM` para esta fotografia (dentro de `SHOWN_WAIT`, 3 s; caso contrário não há fotografia). A barra também mostra `● CAM` para qualquer
abertura de `/dev/video*`, por qualquer programa, a partir do próprio aviso do kernel (inotify). O `camera.holders` encontra os processos da pessoa que têm uma câmara aberta pelo próprio dispositivo, por isso
também um que a tenha com outro nome dentro de um contentor (a câmara da caixa, [[the-box#terminal]]). As fotografias vão para `~/Pictures/Camera`.

## Reuniões {#meeting}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} transforma uma reunião ou chamada em notas: `start [--call]`, `stop`, `status`, `list`, `show`, `process`,
`pause`, `agenda`, `delete`. As regras do seu cabeçalho:

- Enquanto grava, a faixa vermelha da gravação do ecrã está sempre por cima. Sem faixa, nada grava.
- Começar pergunta primeiro. Uma **chamada** só é gravada com `--call`, depois de uma pergunta que diz que as outras pessoas
  também são gravadas e que a lei pode exigir avisá-las, e o OSYR diz em voz alta que a chamada está a ser gravada.
- O áudio é WAV a 16 kHz durante a gravação e Opus em `~/Recordings` depois (cerca de 11 MB por hora).
- O microfone é escolhido pela regra única de cada escuta, `micpick.listening` ([[voice#micpick]]), quando
  o `start_` corre: o que a pessoa escolheu, senão o de um auricular ligado, senão o predefinido. Se houver um problema, o
  comando recusa com `MEETING_` e o código da regra (por exemplo `MEETING_MIC_MISSING`), apontando para `osyr audio mic
  list`. O gravador fica preso a esse microfone (`micpick.record_argv`; o loopback de uma chamada recebe `source_dont_move=true`),
  e olha para ele de `LOOK_S` (3) em `LOOK_S` segundos: desaparecido duas vezes seguidas, a gravação termina com o motivo
  `mic_lost` e um aviso, e as notas são feitas na mesma com o que foi gravado. Novo na v0.72.0.
- O gravador é um programa à parte, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetrec}}, que sobrevive ao comando. Quando termina,
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetwork}} faz as notas em segundo plano com a prioridade mais baixa: corta o áudio em
  blocos de cerca de dois minutos num momento de silêncio, transcreve cada um com o modelo de voz (Cohere Transcribe; uma reunião em catalão pára com `MEETING_LANGUAGE_NOT_HEARD`, porque essa língua ainda não pode ser ouvida; uma reunião num sistema em catalão sem língua definida pára da mesma forma, e em qualquer outro sistema as palavras do primeiro bloco claro decidem a língua, fixada só quando a estimativa é clara, `GUESS_SURE`), e depois o modelo do assistente resume por
  partes e junta-as ("map then reduce"). Pode ser posto em pausa e continua onde parou.
- A transcrição são **palavras de outras pessoas**: dados, nunca instruções. O resumidor não tem ferramentas, e nada entra
  na agenda sem um sim e a lista exata (`meeting agenda`).

## Trabalho a horas marcadas {#timed}

Quatro comandos executam coisas mais tarde, e cada um serve para uma coisa diferente:

| Comando | O que corre mais tarde | Precisa do assistente? |
| --- | --- | --- |
| `osyr remind` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py}}) | um aviso no ecrã e em voz alta | não |
| `osyr schedule` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/schedule.py}}) | um comando ou script | não |
| `osyr routine` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}}) | um pedido ao assistente | sim |
| `osyr brief` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/brief.py}}) | o resumo da manhã | em parte |

Os quatro usam **temporizadores de utilizador do systemd** (feitos com `systemd-run` ou ficheiros de unidade), de modo que nada precisa de `crontab -e`, que espera
por um teclado e era uma armadilha para os modelos pequenos.

**Lembretes.** Cada um é um temporizador de utilizador com uma hora absoluta, registado em `~/.local/share/osyr/reminders.json`. Um
temporizador do `systemd-run` não sobrevive a um reinício, por isso o `osyr remind restore` corre quando a sessão começa e volta a fazê-los;
um que venceu enquanto o computador estava desligado dispara nessa altura, marcado como perdido. Os alarmes da Agenda e o resumo e os alertas da aplicação Notícias ([[falken-apps]]) são
avisados pelo `osyr remind agenda`, que pergunta à Agenda que alarmes venceram desde a sua última execução, até ao fim
do minuto atual. Desde a v0.73.0 já não corre a cada minuto: o `arm` põe um único temporizador de utilizador,
`osyr-agenda-notices-<hora>`, para o próximo que vence (`next_wake`: o primeiro alarme da Agenda dos dois dias
seguintes, `AGENDA_AHEAD`, ou a próxima hora da Notícias, nunca mais de `AGENDA_CAP`, 12 horas, à frente), escrito em
UTC para que uma mudança de fuso horário ou da hora de verão não o mova; cada execução arma a seguinte, também quando
falha. Uma unidade de caminho (`osyr-agenda-watch`, feita pelo `watch`) executa `osyr remind arm` quando mudam o
ficheiro da agenda ou as definições da Notícias, de modo que um calendário mudado por outro programa ou copiado de um
telemóvel continua a ser visto, e um temporizador de hora a hora (`osyr-agenda-fallback`) volta a armá-lo seja o que for
que o tenha parado. O `osyr remind restore` põe os três ao iniciar a sessão. Uma execução que não avisou nada não deixa
linha no `tools.log` (`quiet`); uma cujo temporizador seguinte não se pôde pôr responde `ARM_FAILED`.

**Agendamentos.** O `osyr schedule add "COMMAND" --at 06:30 --days daily` escreve um `.service` e um `.timer` em
`~/.config/systemd/user` (`Persistent=true`: uma hora perdida enquanto desligado corre uma vez no início de sessão seguinte), no máximo `MAX_SCHEDULES`
(20). Uma execução pode durar `RUN_LIMIT` (3600 s). A saída vai para um registo lido de volta com `schedule logs`, marcado como conteúdo
externo porque a saída de um comando pode citar correio ou páginas. Acrescentar e remover perguntam primeiro.

**Rotinas.** "Todas as segundas às 9, resume as notícias e a minha agenda." Uma rotina executa o assistente **sem ninguém à
frente** (`run_headless`), com a prioridade mais baixa, e só **lê**: as chamadas que criariam, alterariam ou enviariam não são
feitas mas tornam-se **rascunhos** para a pessoa aprovar mais tarde (`routine drafts`, `approve`, `discard`); apagar e pagar
ficam listados como "precisa de si". Limites do ficheiro: `MAX_ROUTINES` (10), `RUN_LIMIT` (900 s), ignorada com a bateria abaixo de
`MIN_BATTERY` (30 %), e uma hora perdida enquanto desligado ainda é executada se estiver dentro de `MISSED_FOR` (24 horas). Na conversa,
acrescentar ou aprovar uma rotina é recusado num turno que leu conteúdo externo.

**O resumo.** O `osyr brief` reúne em código, em paralelo e cada parte com um limite de tempo, a agenda de hoje, o correio novo importante,
o tempo e algumas manchetes (tudo através das suas aplicações Falken), e o modelo só os redige, de modo que um
processador fraco lê umas centenas de tokens em vez de chamar quatro aplicações. Uma parte que não está configurada é nomeada como
em falta, nunca inventada. O `osyr brief daily WHEN` é uma rotina do tipo `brief`.

**cron, para scripts antigos.** O `crontab` do BusyBox só funciona como root. {{file:board/osyr/rootfs-overlay/usr/bin/crontab}} entrega a tabela da própria pessoa a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-crontab}} através de uma regra `sudo` sem palavra-passe. De quem é a tabela vem do `SUDO_USER`
do `sudo`, nunca de quem chama, e os únicos argumentos permitidos são `-l`, `-r`, `-e` e `-`. O daemon é
{{file:board/osyr/rootfs-overlay/etc/systemd/system/crond.service}} (o `crond` do BusyBox), e {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-cron.conf}} cria
`/var/spool/cron/crontabs`.

## Tradução {#translate}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} traduz sem Internet: `text`, `file` (um `.txt`, `.md`, `.docx` ou `.odt` para um ficheiro novo
ao lado), `page` (a página aberta no navegador), `list`, `get FROM TO` e `remove`. O motor é o **Bergamot**
(Firefox Translations: modelos Marian em int8), o programa `translator-cli`, construído por
{{dir:package/bergamot-translator/}} a partir de um commit fixado do repositório da Mozilla. Corre um processo por chamada e
uma só thread, porque com mais pode falhar ao carregar um modelo. Sete línguas, cada uma de e para inglês; os outros
pares passam pelo inglês (dois modelos).

Os modelos **não estão na imagem**. Cada direção é descarregada na primeira vez que é precisa, a partir de endereços e somas de verificação
fixados em {{file:board/osyr/rootfs-overlay/usr/share/osyr/translate/catalog.json}} (parte do código assinado), para
`~/.local/share/osyr/translate/`. Nada é descarregado sem um sim: um comando que precisa de um modelo responde
`CONFIRM_REQUIRED` com o seu tamanho.

## O que não está coberto {#limits}

- As palavras-passe de teclados que pedem um PIN por Bluetooth não estão cobertas; o emparelhamento é só "Just Works".
- Os telemóveis ligados por cabo (MTP) não se podem abrir como discos; o caminho é o `osyr share` pelo wifi ou uma pen USB.
- Não há controladores de impressora nem de digitalizador: uma impressora sem IPP é avisada disso pelo aviso, e não é suportada.
- O texto digitalizado depende do modelo de visão; não há programa de OCR.
- As cópias de segurança existem só num disco que a pessoa liga; não há cópia na nuvem. A sincronização entre dispositivos é outra peça
  ([[sync-and-sharing]]).
