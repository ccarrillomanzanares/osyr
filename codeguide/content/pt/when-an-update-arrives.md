---
id: when-an-update-arrives
title: O que acontece quando chega uma atualização
summary: A verificação diária, o aviso, a assinatura e a cópia para a outra ranhura, o arranque de teste e manter a versão nova ou voltar atrás.
commit: be28ecde
---

Este percurso segue uma **imagem de sistema** nova (não apenas código novo) num OSYR instalado num disco, desde o dia em que o
projeto a publica até o computador a ter mantido. Os nomes a negrito são os programas que atuam em cada passo. As
peças são explicadas em [[updates]]; o que acontece se a energia faltar a meio está em
[[when-power-fails-during-update]].

## O computador descobre {#finds-out}

1. O **systemd** inicia {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} 15 minutos depois do
   arranque e depois uma vez por dia. Se o computador estava desligado nessa altura, a verificação corre quando é ligado.
2. O temporizador inicia o `osyr-update-check.service`, que executa `osyr update code notify` como root: `code_notify` em
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_notify}}. Pára logo se `AUTO_CHECK` em
   `/etc/osyr/update.conf` não for `yes`.
3. Num disco instalado chama `image_check` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_check}}).
   Descarrega `osyr.img.xz.manifest` e a sua `.sig` de `IMAGE_URL`, verifica a assinatura contra as chaves em
   `/etc/osyr/update-signers` (`verify`), recusa um manifesto para além da sua data `EXPIRES`, e pergunta ao git se o commit
   que ele nomeia é mais novo do que o instalado (`is_newer`). Sem rede di-lo e tenta de novo amanhã.
4. Se há uma versão mais nova, o **notify_once** avisa um administrador uma vez por versão: um aviso no ambiente de trabalho
   "New OSYR version available ... type /update in the OSYR chat" (Há uma versão nova do OSYR ... escreva /update na conversa do OSYR). Se um administrador está no ecrã vê-o agora;
   caso contrário espera pelo próximo administrador que inicie sessão. Nada foi instalado.

## A pessoa diz que sim {#apply}

5. Na conversa, um administrador escreve `/update`. Isto executa `osyr update apply` (`update_apply`), que verifica de novo
   e chama **image_apply**. O comando recusa primeiro uma versão que não consiga abrir pastas pessoais cifradas
   (`UPDATE_IMAGE_NO_HOMES`) e, a partir do registo do teste, uma atualização anterior ainda em teste (`UPDATE_IMAGE_TRIAL`). Diz
   quanto vai ser descarregado e pergunta "Update now?" (Atualizar agora?). Nada foi alterado ainda.
6. Depois do sim, `image_apply` toma o bloqueio da ranhura e, em `_apply_to_slot`, lê o `grubenv`: um keep ou rollback
   ainda à espera de um reinício é recusado aqui (`UPDATE_IMAGE_RESTART_FIRST`). Depois funde neste sistema quaisquer
   alterações de contas que a outra ranhura fez e que esta ainda não viu (`image_accounts`), e remove o registo
   de teste antigo. A partir daqui, a outra ranhura está a ser reescrita.
7. Constrói o sistema novo na outra ranhura. Normalmente **ficheiro a ficheiro** (`files_update`): um sistema de ficheiros novo, cada
   ficheiro copiado do sistema em execução quando o seu hash coincide com a lista assinada, só os ficheiros alterados descarregados, e
   depois tudo lido de volta e verificado contra a lista. Se isso falha, descarrega e escreve a imagem inteira
   em vez disso.
8. Move o estado deste computador para o sistema novo (`migrate`): língua, fuso horário, wifi e Bluetooth, as
   contas (pessoas, palavras-passe, administradores), as definições alteradas da pessoa em `/etc/osyr` e, num computador com uma pessoa, o prompt guardado mais recente do modelo local (`carry_llama_slot`: o prompt inteiro e a sua cabeça, a cabeça também quando é a única), para que a primeira resposta depois da atualização não espere para o ler. Depois `sync_code` põe o código do sistema novo na
   última versão assinada.
9. Por fim, `set_boot` escreve os ficheiros do [[glossary#grub|GRUB]]: `slot=` continua a ser o sistema **antigo**, `try=` nomeia o **novo**. `write_trial`
   regista "sistema novo em teste" em `/home/.osyr-image-trial`. O comando termina com "Restart the computer to start
   it." (Reinicie o computador para o arrancar.)

## O arranque de teste {#trial}

10. A pessoa reinicia. O **GRUB** lê o `grubenv` ([[boot-and-slots]]): `try` está definido, por isso arranca o sistema novo
    **uma vez** e limpa o `try` antes de o fazer.
11. Se as contas deste sistema estão marcadas como desatualizadas, ou há notas de alterações de contas à espera, o **osyr-accounts-merge.service**
    funde-as antes de alguém poder iniciar sessão ([[people-and-homes#both-slots]]).
12. O **osyr-boot-ok.service** ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}}) executa
    `osyr update image confirm`, `image_confirm`. Vê que a ranhura em execução não é a que o `grubenv` chama boa, por isso
    isto é um teste: escreve o registo como `waiting` e começa a vigiar.
13. A pessoa inicia sessão ([[when-you-log-in]]). O confirm anota a hora do início de sessão e verifica de poucos em poucos segundos que o
    [[glossary#sway|sway]] responde e que o modelo não falhou.

## Mantida, ou de volta {#kept}

14. Quando ambos se mantiveram durante 45 segundos (o confirm desiste se não subirem em 5 minutos após o início de sessão), escreve `slot=` como este sistema no
    `grubenv`, atualiza `SLOT=` em `/etc/osyr/install.conf` e remove o registo do teste. A partir de agora este é o sistema
    bom, e o antigo na outra ranhura é a versão anterior para a qual `osyr update image rollback` volta.
    Terminada a verificação, a unidade arranca também {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}}. Só se a versão em execução for a mantida,
    apaga a cópia do Firefox da Mozilla que as versões até à v0.76.0 descarregavam em `/home/.osyr/firefox` e de que a ranhura anterior precisava.
15. Se o ambiente de trabalho ou o modelo não sobe a tempo, o confirm escreve `unkept` com o motivo, mostra um aviso crítico
    ao administrador e **não** altera o `grubenv`. O reinício seguinte volta ao sistema antigo.
16. Se o sistema novo nunca chega sequer ao confirm (o kernel não carrega, um pânico, o modo de emergência, o computador
    reiniciou antes do início de sessão), o arranque seguinte é de qualquer modo o sistema antigo, porque o `grubenv` nunca mudou. O modo de emergência
    num arranque de teste reinicia sozinho ao fim de 10 segundos (`osyr update image fallback`). O confirm do próprio sistema antigo marca então o teste
    como `unkept`, e no arranque do ambiente de trabalho o `osyr update image notice` diz "The new OSYR version was not kept" (A versão nova do OSYR não foi mantida), com a maneira de
    tentar de novo (`osyr update image keep`).

:::note
Uma pessoa que desliga o computador de forma ordenada enquanto a versão nova está a ser verificada não perde o teste.
Quando o sistema pára, o **osyr-boot-rearm.service** executa `osyr update image rearm`, que arma `try` de novo se até
agora nada tinha falhado e se foram usados menos de três arranques; o arranque seguinte volta a ser a versão nova. Um corte de energia ou um
bloqueio não o executa, por isso esses casos acabam como diz o passo 16. Veja [[updates#trial]]. Enquanto a verificação corre, um aviso no ambiente de trabalho di-lo,
e outro avisa quando a versão é mantida.
:::

:::why
Tudo antes do passo 9 pode falhar sem fazer mal: o sistema em execução nunca é escrito. Tudo o que vem depois
é decidido por um pequeno ficheiro que o GRUB lê, e o valor predefinido desse ficheiro é o sistema antigo. Uma versão nova é
mantida só quando a pessoa conseguiu realmente usá-la.
:::
