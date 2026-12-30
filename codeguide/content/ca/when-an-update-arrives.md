---
id: when-an-update-arrives
title: Què passa quan arriba una actualització
summary: La comprovació diària, l'avís, la signatura i la còpia a l'altra ranura, l'arrencada de prova i conservar la versió nova o tornar enrere.
commit: be28ecde
---

Aquest recorregut segueix una **imatge de sistema** nova (no només codi nou) en un OSYR instal·lat en un disc, des del dia que el
projecte la publica fins que l'ordinador l'ha conservada. Els noms en negreta són els programes que actuen a cada pas. Les
peces s'expliquen a [[updates]]; què passa si el corrent falta pel mig és a
[[when-power-fails-during-update]].

## L'ordinador ho descobreix {#finds-out}

1. **systemd** inicia {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} 15 minuts després de
   l'arrencada i després un cop al dia. Si l'ordinador era apagat en aquell moment, la comprovació s'executa quan s'engega.
2. El temporitzador inicia `osyr-update-check.service`, que executa `osyr update code notify` com a root: `code_notify` a
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_notify}}. S'atura a l'acte si `AUTO_CHECK` a
   `/etc/osyr/update.conf` no és `yes`.
3. En un disc instal·lat crida `image_check` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_check}}).
   Baixa `osyr.img.xz.manifest` i el seu `.sig` de `IMAGE_URL`, comprova la signatura contra les claus de
   `/etc/osyr/update-signers` (`verify`), refusa un manifest passat de la seva data `EXPIRES`, i pregunta a git si el commit
   que anomena és més nou que l'instal·lat (`is_newer`). Sense xarxa ho diu i ho torna a provar demà.
4. Si hi ha una versió més nova, **notify_once** avisa un administrador una vegada per versió: un avís d'escriptori
   «New OSYR version available ... type /update in the OSYR chat» (Hi ha una versió nova d'OSYR ... escriu /update al xat d'OSYR).
   Si un administrador és a la pantalla ho veu ara; si no, espera el proper administrador que iniciï sessió. No s'ha instal·lat res.

## La persona diu que sí {#apply}

5. Al xat, un administrador escriu `/update`. Això executa `osyr update apply` (`update_apply`), que ho torna a comprovar
   i crida **image_apply**. L'ordre primer refusa una versió que no pot obrir carpetes personals xifrades
   (`UPDATE_IMAGE_NO_HOMES`) i, pel registre de prova, una actualització anterior encara de prova (`UPDATE_IMAGE_TRIAL`). Diu
   quant es baixarà i pregunta «Update now?» (Actualitzar ara?). Encara no s'ha canviat res.
6. Després del sí, `image_apply` agafa el pany de la ranura i, a `_apply_to_slot`, llegeix `grubenv`: un keep o rollback
   que encara espera un reinici es refusa aquí (`UPDATE_IMAGE_RESTART_FIRST`). Després fusiona en aquest sistema qualsevol
   canvi de comptes que l'altra ranura hagi fet i que aquesta no hagi vist (`image_accounts`), i elimina l'antic registre de
   prova. A partir d'aquí, l'altra ranura s'està reescrivint.
7. Construeix el sistema nou a l'altra ranura. Normalment **fitxer a fitxer** (`files_update`): un sistema de fitxers nou, cada
   fitxer copiat del sistema en marxa quan el seu hash coincideix amb la llista signada, només es baixen els fitxers canviats, i
   després tot es torna a llegir i es comprova contra la llista. Si això falla, baixa i escriu la imatge sencera
   en comptes.
8. Mou l'estat d'aquest ordinador al sistema nou (`migrate`): llengua, fus horari, wifi i Bluetooth, els
   comptes (persones, contrasenyes, administradors), els paràmetres canviats de la persona a `/etc/osyr` i, en un ordinador d'una persona, el prompt desat més nou del model local (`carry_llama_slot`: el prompt sencer i el seu cap, el cap també quan és l'únic), de manera que la primera resposta després de l'actualització no esperi a llegir-lo. Després `sync_code` porta el codi del sistema nou a l'última
   versió signada.
9. Al final, `set_boot` escriu els fitxers de [[glossary#grub|GRUB]]: `slot=` continua sent el sistema **antic**, `try=` anomena el **nou**. `write_trial`
   anota «sistema nou de prova» a `/home/.osyr-image-trial`. L'ordre acaba amb «Restart the computer to start
   it.» (Reinicia l'ordinador per iniciar-lo.)

## L'arrencada de prova {#trial}

10. La persona reinicia. **GRUB** llegeix `grubenv` ([[boot-and-slots]]): `try` està fixat, de manera que arrenca el sistema nou
    **una vegada** i esborra `try` abans de fer-ho.
11. Si els comptes d'aquest sistema estan marcats com a caducats, o esperen notes de canvis de comptes, **osyr-accounts-merge.service**
    els fusiona abans que ningú pugui iniciar sessió ([[people-and-homes#both-slots]]).
12. **osyr-boot-ok.service** ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}}) executa
    `osyr update image confirm`, `image_confirm`. Veu que la ranura en marxa no és la que `grubenv` diu bona, de manera que
    això és una prova: escriu el registre com a `waiting` i comença a vigilar.
13. La persona inicia sessió ([[when-you-log-in]]). Confirm anota l'hora de l'inici de sessió i comprova cada pocs segons que
    [[glossary#sway|sway]] respon i que el model no ha fallat.

## Conservada, o enrere {#kept}

14. Quan totes dues coses han aguantat 45 segons (confirm es rendeix si no han arrencat dins de 5 minuts de l'inici de sessió), escriu `slot=` com aquest sistema a
    `grubenv`, actualitza `SLOT=` a `/etc/osyr/install.conf` i elimina el registre de prova. A partir d'ara aquest és el sistema
    bo, i l'antic de l'altra ranura és la versió anterior a què torna `osyr update image rollback`.
    Quan acaba la comprovació, la unitat també arrenca {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}}. Només si la versió en marxa és la que es conserva,
    esborra la còpia del Firefox de Mozilla que les versions fins a la v0.76.0 baixaven a `/home/.osyr/firefox` i que la ranura anterior necessitava.
15. Si l'escriptori o el model no arrenquen a temps, confirm escriu `unkept` amb el motiu, mostra un avís crític
    a l'administrador i **no** canvia `grubenv`. El proper reinici torna al sistema antic.
16. Si el sistema nou no arriba mai a confirm (el kernel no es carrega, un pànic, el mode d'emergència, l'ordinador
    s'ha reiniciat abans de l'inici de sessió), la propera arrencada és el sistema antic igualment, perquè `grubenv` no ha canviat mai. El mode d'emergència
    en una arrencada de prova reinicia sol després de 10 segons (`osyr update image fallback`). El confirm propi del sistema antic llavors marca la prova
    com a `unkept`, i a l'inici de l'escriptori `osyr update image notice` diu «The new OSYR version was not kept» (La versió nova d'OSYR no s'ha conservat), amb com
    tornar-ho a provar (`osyr update image keep`).

:::note
Una persona que apaga l'ordinador de manera ordenada mentre es comprova la versió nova no perd la prova.
Quan el sistema s'atura, **osyr-boot-rearm.service** executa `osyr update image rearm`, que torna a armar `try` si fins ara no
havia fallat res i s'han fet servir menys de tres arrencades; la propera arrencada torna a ser la versió nova. Un tall de corrent o una
caiguda no l'executen, així que acaben com diu el pas 16. Vegeu [[updates#trial]]. Mentre la comprovació s'executa, un avís a l'escriptori ho diu,
i un altre diu quan la versió es conserva.
:::

:::why
Tot el que hi ha abans del pas 9 pot fallar sense fer mal: el sistema en marxa no s'escriu mai. Tot el que hi ha després
ho decideix un sol fitxer petit que llegeix GRUB, i el valor per defecte d'aquest fitxer és el sistema antic. Una versió nova es
conserva només quan la persona l'ha pogut fer servir de debò.
:::
