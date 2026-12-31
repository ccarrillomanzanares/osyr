---
id: start-here
title: Comece aqui: o OSYR numa página
summary: De que é feito o OSYR, como as peças assentam umas nas outras, onde está cada uma no repositório e como ler o resto deste guia.
commit: c938481d
---

## O que é o OSYR {#what}

O OSYR é um sistema operativo para computadores comuns, com um assistente de IA que corre **no próprio computador**, no seu
processador, mesmo sem Internet. Fala ou escreve ao assistente e ele faz coisas no computador por si: ligar-se à wifi,
escrever uma nota, encontrar um documento, fazer uma chamada, atualizar o sistema.

Não é um programa instalado por cima de outro sistema. O sistema inteiro é construído a partir do código-fonte com o
**Buildroot**, uma ferramenta que compila um kernel Linux e um conjunto escolhido de programas numa única imagem de
disco. Essa imagem é a mesma numa pen USB, numa máquina virtual e nas máquinas de teste.

Este guia explica o **código**: o que faz cada peça, porque existe e que ficheiros abrir. Pressupõe que sabe executar
comandos num terminal, não que conhece este código. Cada capítulo foi verificado com o código de um commit, indicado no
fim do capítulo.

## O mapa {#map}

Cada caixa é um capítulo. Leia de baixo para cima: cada camada corre sobre as que estão por baixo.

:::map
O que usa | desktop, falken-apps, voice, voice-anywhere, calls, sync-and-sharing, everyday-tools, the-box
O assistente | assistant, guards, model-server
A única interface do sistema | osyr-cli
Quem está ao teclado | login-and-session, people-and-homes
Mantê-lo atual e seguro | updates, security-hardening, diagnostics
Arrancar o computador | boot-and-slots, install-and-first-start
Onde é feito e verificado | build-and-image, tests-and-bench
O computador | "processador, memória, disco", "ecrã, teclado, som, câmara", "rede"
:::

Por palavras, a partir de baixo:

- **A imagem** é construída num servidor de compilação a partir deste repositório ([[build-and-image]]) e verificada
  por testes e por um benchmark ([[tests-and-bench]]).
- **O disco** tem duas cópias do sistema, a ranhura A e a ranhura B, e um `/home` separado. O [[glossary#grub|GRUB]]
  arranca uma ranhura; uma versão nova vai para a outra, por isso uma má atualização pode sempre ser desfeita
  ([[boot-and-slots]], [[updates]]). A instalação no disco e o primeiro arranque estão em
  [[install-and-first-start]].
- **As pessoas** iniciam sessão num ecrã de início de sessão; a pasta pessoal de cada pessoa é cifrada com a sua
  própria chave ([[login-and-session]], [[people-and-homes]]).
- **O comando `osyr`** é a única porta para o sistema, tanto para a pessoa como para o assistente: cada ação é
  `osyr <espaço> <comando>` e cada resposta é um JSON curto com um código estável ([[osyr-cli]]).
- **O assistente** é um ciclo à volta de um modelo de linguagem: lê as suas palavras, o modelo escolhe uma ferramenta,
  código fixo decide se isso pode correr ou se tem de lhe perguntar primeiro, e o resultado volta ao modelo
  ([[assistant]], [[guards]]). O próprio modelo corre num servidor separado, atrás de uma guarda ([[model-server]]).
- **O que usa** fica por cima: o ambiente de trabalho [[glossary#sway|sway]], as aplicações Falken (Notas, Agenda,
  Correio...), o navegador web (OSYR Browser, a compilação própria do OSYR do código do Firefox), a voz
  (também a partir de qualquer janela, [[voice-anywhere]]), as chamadas, a sincronização e os muitos comandos do dia a dia. Os programas que o
  OSYR não inclui vão para um contentor, a caixa ([[the-box]]).
- **Entre versões**, uma tarefa agendada no servidor de construção revê todos os pacotes da imagem e, nas noites de domingo,
  constrói as atualizações seguras da base e arranca o resultado; nunca publica ([[build-and-image#weekly]]; scripts do projeto, não estão na imagem).

## Seis regras por trás de cada decisão {#principles}

Vêm de `docs/ARCHITECTURE.md`. Quando um código parece estranho, costuma haver uma delas por trás.

1. **O modelo pequeno manda.** Tudo é desenhado para que um modelo pequeno (4 mil milhões de parâmetros) a correr no
   processador de um computador o faça bem. O que exigir um modelo grande é um extra.
2. **O sistema fala em dados estruturados.** O assistente trabalha através de `osyr ... --json`, nunca lendo o texto
   livre das ferramentas do Linux, onde os modelos pequenos mais falham.
3. **O conhecimento vai nos pesos e na documentação, não no prompt.** As instruções fixas dadas ao modelo são
   mantidas curtas; os detalhes consultam-se com uma ferramenta (`osyr doc`, o `--help` de um comando).
4. **A segurança vive no sistema.** Um sistema só de leitura, ranhuras A/B, perguntas e bloqueios são impostos por
   código, não pedidos ao modelo com delicadeza.
5. **Tudo é verificável.** Cada funcionalidade traz casos de teste e uma verificação do estado final. Esses são também
   o benchmark e os dados de treino.
6. **Uma imagem, em todo o lado.** O computador, o [[glossary#qemu|QEMU]] e as máquinas de treino correm exatamente a
   mesma imagem.

## Onde estão as coisas no repositório {#layout}

| Caminho | O que lá está |
| --- | --- |
| `configs/osyr_x86_64_defconfig` | a lista do Buildroot do que entra na imagem |
| `package/` | os nossos pacotes do Buildroot: programas que o Buildroot não tem (greetd, llama-cpp-asr, os auxiliares de chamadas...) |
| `browser-build/` | a receita que compila o OSYR Browser a partir do código do Firefox, à parte do Buildroot |
| `board/osyr/` | as definições do kernel, o GRUB, a disposição do disco e os scripts executados depois da construção |
| `board/osyr/rootfs-overlay/` | **tudo o que o OSYR acrescenta ao sistema**: o comando `osyr`, o assistente, os serviços, as definições |
| `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/` | o pacote Python por trás do comando `osyr`; a maior parte da lógica está aqui |
| `board/osyr/rootfs-overlay/usr/lib/falken/` | as aplicações Falken |
| `sfu/` | o reenviador de chamadas de grupo, em Go, que corre no servidor |
| `scripts/` | publicação, assinatura, os servidores de chamadas e de sincronização, pré-visualizações |
| `tests/` | os testes (`make test`), com substitutos de hardware e serviços em `tests/doubles/` |
| `bench/`, `sandbox/` | o benchmark do assistente e a sua sessão de teste descartável |
| `docs/` | planos e decisões; `ARCHITECTURE.md` e `SECURITY.md` são os principais |
| `web/` | o site em ccmai.org/osyr |

:::note
**Como os caminhos são escritos neste guia.** Um ficheiro da sobreposição (overlay) aparece como está num OSYR em
funcionamento: `/usr/lib/osyr/osyr/cli.py` é `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py` no repositório
(aponte para a ligação para ver o caminho completo). Cada nome de ficheiro é uma ligação para o ficheiro no GitHub.
Outros caminhos, como `scripts/publish.sh`, são relativos ao topo do repositório.
:::

## Palavras que vai encontrar em todo o lado {#words}

- **Ranhura** (slot): uma das duas cópias do sistema no disco (A ou B).
- **Espaço** (space): a primeira palavra a seguir a `osyr`, um grupo de comandos (`osyr net`, `osyr box`,
  `osyr people`).
- **Ferramenta**: algo que o modelo pode pedir para executar: o comando `osyr`, a shell, uma capacidade de uma
  aplicação Falken.
- **Guarda**: código fixo que decide se uma chamada de ferramenta corre, lhe pergunta, ou é recusada.
- **Fornecedor**: onde corre o modelo: o modelo local, ou um servidor remoto que acrescentou.
- **Pessoa**, **administrador**: uma conta do computador; um administrador pode acrescentar pessoas e atualizar o
  sistema.

As restantes estão no [[glossary]].

## Como ler este guia {#how}

- **As peças** explicam uma parte cada: porque existe, como funciona e quais são os seus ficheiros. Leia as que
  precisar.
- **O que acontece quando…** segue um acontecimento através de várias peças, passo a passo, indicando o programa e o
  ficheiro que atua em cada passo. Um bom primeiro: [[when-you-log-in]].
- **Referência**: cada comando `osyr` com o código que o implementa ([[commands]]) e o [[glossary]].

O guia nunca substitui o código: quando discordam, o código tem razão e o capítulo está desatualizado (a data da
verificação está no fim de cada página).
