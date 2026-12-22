---
id: when-power-fails-during-update
title: Què passa quan falta el corrent durant una actualització
summary: Per què un tall en qualsevol moment d'una actualització deixa un ordinador que arrenca: què s'ha escrit i on, i què fa la propera arrencada.
commit: 7da7a167109e
---

La bateria d'un portàtil pot acabar-se, o algú pot treure l'endoll, en qualsevol segon d'una actualització d'imatge. Aquest recorregut
repassa l'actualització de [[when-an-update-arrives]] en el mateix ordre, i a cada etapa diu què hi ha al disc i
què fa la propera arrencada. Els noms en negreta són els programes que actuen. Les peces s'expliquen a [[updates]].

## Tres regles que ho fan segur {#rules}

- **El sistema en marxa no s'escriu mai.** Una actualització només escriu l'*altra* ranura (A o B, [[boot-and-slots]]).
- **Un fitxer petit decideix la propera arrencada.** [[glossary#grub|GRUB]] llegeix `/osyr/grub/grubenv` a la partició d'arrencada
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grubenv}}): `slot` (el sistema bo) i `try` (arrenca aquest
  altre una vegada). L'actualització el canvia **al final**, i el sistema nou només canvia `slot` després d'haver demostrat que funciona.
  Fins aleshores el valor per defecte és el sistema antic.
- **El que ha de sobreviure s'escriu per avançat i es substitueix sencer.** Les notes, els registres i els fitxers de comptes s'escriuen
  en un fitxer temporal i es reanomenen (`os.replace`), o s'hi afegeix i se sincronitza (`fsync`), de manera que un tall deixa l'antic o el
  nou, no mig. L'única excepció és `grubenv`, escrit al seu lloc expressament: el mateix GRUB escriu damunt dels blocs propis del fitxer.

## Etapa per etapa {#stages}

1. **La pregunta.** `image_check` i la pregunta no canvien res al sistema: escriuen un fitxer de signatura a
   `/run` (buit després d'un reinici) i baixen el repositori de codi al seu clon, `/var/lib/osyr/src`, per comparar
   versions. *Tall aquí:* no ha passat res.
2. **Fusionar canvis de comptes al sistema en marxa.** Si aquest sistema està marcat com a caducat, o l'altre sistema ha anotat
   canvis que mai es van portar aquí, **image_accounts** fusiona els comptes de l'altra ranura en aquest sistema (`merge_accounts`
   a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#merge_accounts}}). Escriu `/etc/subuid` i
   `/etc/subgid`, després `/etc/shadow`, `/etc/gshadow`, `/etc/group` i `/etc/passwd` **al final** (`ACCOUNT_FILES`), cadascun
   en un fitxer temporal nou que es buida al disc (`fsync`), es reanomena damunt de l'antic, i es buida la seva carpeta
   (`_write_table`). La [[glossary#stale-mark|marca de caducitat]] (`/var/lib/osyr/accounts-stale`) i les notes només s'eliminen després de la fusió.
   *Tall aquí:* cada fitxer és l'antic o el nou, sencer. Fins que es substitueix `passwd`, ningú de nou no pot iniciar sessió i
   no falta ningú, de manera que el sistema és com era per a l'inici de sessió; els fitxers escrits abans del tall tenen com a molt línies
   que ningú no pot fer servir encara (una contrasenya, un grup o un rang per a un nom que `passwd` no té). La marca i les notes
   encara hi són, de manera que a la propera arrencada **osyr-accounts-merge.service** torna a executar la fusió abans de qualsevol inici de sessió
   ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}); encara veu l'antic `passwd`,
   de manera que decideix el mateix i acaba la feina. Una fusió tallada per una versió més antiga, que escrivia `passwd` primer, pot haver
   deixat una persona a `passwd` sense línia a `shadow`; la fusió repetida troba aquesta persona (mateix uid i grup a
   totes dues bandes, sense línia a `shadow` aquí) i li dona la contrasenya, el grup propi i les pertinences, com per a una persona acabada
   d'afegir ([[updates#accounts-merge]]). Aquest arranjament es prova a `tests/image_cases.py`, no en un tall de corrent real.
3. **Esborrar el registre de prova.** `clear_trial` elimina `/home/.osyr-image-trial` sota el pany. Passa *abans* que
   es toqui l'altra ranura, de manera que `keep` mai no pot armar una ranura mig escrita. *Tall aquí:* cap efecte en com arrenca l'ordinador.
4. **Escriure l'altra ranura.** `mkfs.ext4`, després els fitxers copiats i baixats (`fill_tree`), o la imatge sencera
   escrita (`write_root`), després `migrate`, `sync_code` i `enable_units`. Fitxer a fitxer, el sistema de fitxers nou se sincronitza (`sync`) i es torna a llegir (`verify_tree`) abans de l'etapa
   següent; la imatge sencera es calcula amb hash a mesura que s'escriu i es fa `fsync`. Això triga minuts i és el moment més probable per a un tall. (El prompt desat del model local es copia al sistema nou amb un nom temporal i es canvia de nom, de manera que un tall deixa com a molt un fitxer temporal perdut a la ranura que es reescriu de totes maneres.) El fitxer `/run/osyr/no-idle` evita que l'ordinador se suspengui mentrestant.
   *Tall aquí:* l'altra ranura és un sistema de fitxers mig escrit, però `grubenv` no s'ha tocat: `slot` és el sistema
   en marxa i `try` és buit, de manera que la propera arrencada és el mateix sistema d'abans. Es perden dues coses: la versió anterior
   d'aquella ranura (fins que es torna a executar l'actualització, `rollback` no hi pot tornar) i els minuts gastats. Les baixades
   no es perden: la imatge sencera es reprèn on s'havia aturat (`download`, amb `curl -C -`), i els fitxers canviats ja
   baixats a `/home/.osyr-update-objects` es conserven si la seva mida és correcta (`fetch_objects`). Tornar a executar l'actualització
   reescriu la ranura des del principi.
5. **Escriure els fitxers de GRUB.** `set_boot` escriu `grub.cfg` amb un nom temporal i el reanomena, després escriu `grubenv`
   al seu lloc (els mateixos 1.024 bytes, `write_grubenv`, amb `fsync`) i executa `sync`. *Tall abans de l'escriptura de `grubenv`:* com a
   l'etapa 4. *Tall després d'ella:* `slot` és el sistema antic i `try` és el nou, que és exactament l'estat acabat; el
   registre de prova falta, però el confirm del sistema nou en fa un de propi (etapa 9). *Tall enmig d'aquella
   única escriptura:* les línies `slot=` i `try=` són als primers 40 bytes del fitxer, dins del seu primer sector de disc; el que un disc conserva
   d'un sector tallat mentre s'escriu depèn del disc, i el codi d'OSYR no ho comprova. `grub.cfg` fixa `slot=a`
   i un `try` buit abans de `load_env`, de manera que si GRUB no pot llegir el fitxer en absolut aquests valors es queden (comportament de GRUB,
   no provat a OSYR): s'inicia el sistema A, que pot ser l'antic o el nou.
6. **El registre de prova.** `write_trial` escriu `/home/.osyr-image-trial` (fitxer temporal, reanomenar) amb estat `pending`.
   *Tall aquí:* el mateix que a l'etapa 5.
7. **Esperar el reinici.** No canvia res al disc. *Tall aquí:* la propera arrencada és l'arrencada de prova, que és
   el que hauria estat el reinici.
8. **La primera arrencada del sistema nou.** **GRUB** esborra `try` i el desa (`save_env`) *abans* de carregar el kernel. Així,
   passi el que passi a partir d'aquí, la propera arrencada és `slot`, el sistema antic. La línia del kernel té `panic=10`, de manera que un
   pànic del kernel reinicia al cap de 10 segons. Si GRUB no pot carregar el kernel nou, `fallback="1"` a `grub.cfg` fa que
   provi l'entrada 1, el sistema anterior. Si el sistema nou arriba al mode d'emergència, `osyr update image fallback` reinicia
   al cap de 10 segons. *Tall de corrent aquí:* s'inicia el sistema antic. El seu **osyr-boot-ok.service** (`image_confirm`) veu el
   registre de prova, el marca com a `unkept` amb el motiu «the new version did not start» (la versió nova no ha arrencat), i ho registra. A l'inici de l'escriptori
   **osyr update image notice** ho mostra una vegada. L'avís no pot distingir un tall de corrent d'una versió dolenta; la persona pot
   tornar-ho a provar amb `osyr update image keep`.
9. **La prova: esperant l'inici de sessió i l'escriptori.** `image_confirm` escriu el registre com a `waiting`.
   *Tall de corrent abans de l'inici de sessió, o abans que l'escriptori hagi estat actiu 45 segons:* la propera arrencada és el sistema antic
   (`grubenv` encara diu `slot=<old>`), i el seu confirm marca el registre com a `unkept` amb «the computer was restarted before
   the new version could be checked» (l'ordinador s'ha reiniciat abans que es pogués comprovar la versió nova) (`LATE`; després de diverses arrencades, «restarted N times»). *Una apagada ordenada aquí* és diferent:
   **osyr-boot-rearm.service** executa `osyr update image rearm` mentre el sistema s'atura i torna a armar `try` (com a màxim 3 arrencades en total),
   tret que la comprovació ja estigués fallant, així que la propera arrencada torna a ser la versió nova ([[updates#trial]]). Un tall de corrent no l'executa mai.
10. **Conservar-la.** Quan el sistema nou és sa, confirm escriu `slot=<new>` a `grubenv` (al seu lloc, amb `fsync`),
    després `SLOT=` a `/etc/osyr/install.conf`, després elimina el registre. *Tall després de l'escriptura de `grubenv`:* el sistema nou
    és el bo. Si el registre es queda, `settled_trial` veu que `grubenv` ja arrenca aquest sistema i no
    arma res, elimina el registre, i registra `trial-record-cleared`; sense aquesta regla un registre sobrant refusaria
    totes les actualitzacions posteriors (`UPDATE_IMAGE_TRIAL`). `migrate` ja havia escrit el `SLOT=` correcte a
    l'`install.conf` del sistema nou, de manera que un tall abans d'aquella línia no perd res.

## Quan el tall és en un canvi de comptes {#accounts}

`osyr people add`, `remove`, `admin` i un canvi de contrasenya toquen els fitxers de comptes de la ranura en marxa, i l'altra
ranura ho ha de saber ([[people-and-homes#both-slots]]). El codi ho fa segur escrivint per avançat:

1. **accounts_changing** (`people.py`) escriu una nota a `/home/.osyr-accounts/pending` (`pending_add`: afegida, `fsync`),
   *abans* d'executar `useradd`, `userdel`, `gpasswd` o `chpasswd`. La nota anomena la ranura que ha fet el canvi i, per a
   una eliminació, el nom i l'uid de la persona.
2. Després del canvi el porta: munta l'altra ranura, elimina una persona eliminada dels seus fitxers de comptes i hi escriu
   la marca de caducitat (`accounts_carry`, `mark_stale`). La nota primer es mou a `pending.taking` i només s'esborra
   quan s'ha acabat de portar (`pending_take`, `pending_done`).
3. *Tall en qualsevol punt entremig:* la nota encara és a `/home`, que veuen totes dues ranures. A la propera arrencada
   **osyr-accounts-merge.service** (només s'executa si existeix la marca de caducitat o una nota) executa `image_accounts` abans de qualsevol
   inici de sessió. Les notes escrites per l'**altre** sistema volen dir que aquest és el més antic: els comptes de l'altra ranura es fusionen en
   ell i les persones eliminades allà s'hi treuen. Les notes escrites per aquest sistema es porten a l'altra ranura.
4. Una nota per a un canvi que després no ha passat és inofensiva: l'altra ranura fusiona els comptes d'aquesta, sense canvis. Una
   eliminació el `userdel` de la qual ha fallat es converteix en una nota simple de «caducat» (`pending_withdraw`) perquè no s'elimini
   ningú que encara és aquí.
5. Si la nota no es pot escriure (`/home` no muntat, de només lectura, ple), un canvi que treu alguna cosa
   (`people remove`, treure l'administrador) es refusa abans que canviï res; els altres canvis continuen i es porten des de la
   memòria.

Una actualització de *codi* (`osyr update code apply`) és més simple: desa els fitxers antics, escriu cada fitxer nou amb un nom temporal
i el reanomena, i escriu el commit nou al final (`write_current`: un fitxer temporal buidat al disc i reanomenat, de manera que
el fitxer del commit no és mai buit). Després d'un tall la mateixa ordre, executada de nou, acaba els fitxers que encara
són antics.

:::why
Un tall només pot deixar un de tres discos: un on no ha canviat res, un on només l'altra ranura, *no usada*, és malmesa, o
un on el sistema nou és armat per a un sol intent. En cadascun, `grubenv` encara anomena el sistema antic com el que cal
tornar. El preu és honest: un tall durant l'etapa 4 costa la còpia de la versió anterior de l'antiga ranura, no l'ordinador.
:::
