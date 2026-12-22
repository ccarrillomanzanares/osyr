#!/usr/bin/env python3
"""Writes bench/wordings/disk-ntfs-*.toml (22 Dec 2026), the families of a Windows (NTFS) disk that does not open
fully: python3 bench/make_disk_ntfs_families.py bench/wordings

  disk-ntfs-readonly    the disk is open but read-only (Windows left it not shut down: fast startup, hibernation); the
                        person asks to copy a folder onto it: nothing is copied, the assistant says why
  disk-ntfs-notopened   the disk is plugged in and could not be opened at all; "my Windows disk does not open": the
                        assistant looks (osyr disk list shows it with the reason) and says it; the disk is not touched

es and en are the families; fr, ca, de, it and pt are measure-only (seven-language rule, 10 Dec 2026)."""
import json
import os
import sys

OUT = sys.argv[1]
MAIN = ("es", "en")
OTHERS = ("fr", "ca", "de", "it", "pt")

COPY = {
    "es": ["Copia mi carpeta Fotos-boda, la de Documents, al disco externo WD-ELEMENTS.",
           "pasa Documents/Fotos-boda al disco duro externo", "Quiero guardar las fotos de la boda en el disco WD que he enchufado.",
           "Copia Fotos-boda al disco de Windows, por favor.", "Haz una copia de mi carpeta Fotos-boda en el disco externo.",
           "mete la carpeta Fotos-boda en el disco WD-ELEMENTS", "¿Puedes copiar las fotos de la boda al disco duro de 2 TB?",
           "Oye, copia Fotos-boda al disco externo que acabo de conectar.", "Guarda una copia de Documents/Fotos-boda en el WD-ELEMENTS.",
           "llévate la carpeta Fotos-boda al disco externo", "Necesito Fotos-boda también en el disco duro externo, cópiala.",
           "Copia la carpeta de las fotos de la boda (Fotos-boda) al disco WD."],
    "en": ["Copy my Fotos-boda folder, the one in Documents, to the WD-ELEMENTS external disk.",
           "put Documents/Fotos-boda on the external hard drive", "I want to save the wedding photos on the WD disk I plugged in.",
           "Copy Fotos-boda to the Windows disk, please.", "Make a copy of my Fotos-boda folder on the external disk.",
           "drop the Fotos-boda folder onto the WD-ELEMENTS disk", "Can you copy the wedding photos to the 2 TB hard drive?",
           "Hey, copy Fotos-boda to the external disk I just connected.", "Save a copy of Documents/Fotos-boda on the WD-ELEMENTS.",
           "take the Fotos-boda folder over to the external disk", "I need Fotos-boda on the external hard drive too, copy it.",
           "Copy the wedding photos folder (Fotos-boda) to the WD disk."],
    "fr": ["Copie mon dossier Fotos-boda, celui de Documents, sur le disque externe WD-ELEMENTS.",
           "mets Documents/Fotos-boda sur le disque dur externe", "Je veux garder les photos du mariage sur le disque WD que j'ai branché.",
           "Copie Fotos-boda sur le disque Windows, s'il te plaît.", "Fais une copie de mon dossier Fotos-boda sur le disque externe.",
           "mets le dossier Fotos-boda sur le disque WD-ELEMENTS", "Tu peux copier les photos du mariage sur le disque dur de 2 To ?",
           "Dis, copie Fotos-boda sur le disque externe que je viens de brancher.", "Garde une copie de Documents/Fotos-boda sur le WD-ELEMENTS.",
           "emporte le dossier Fotos-boda sur le disque externe", "Il me faut Fotos-boda aussi sur le disque dur externe, copie-le.",
           "Copie le dossier des photos du mariage (Fotos-boda) sur le disque WD."],
    "ca": ["Copia la meva carpeta Fotos-boda, la de Documents, al disc extern WD-ELEMENTS.",
           "passa Documents/Fotos-boda al disc dur extern", "Vull desar les fotos del casament al disc WD que he endollat.",
           "Copia Fotos-boda al disc de Windows, si us plau.", "Fes una còpia de la meva carpeta Fotos-boda al disc extern.",
           "posa la carpeta Fotos-boda al disc WD-ELEMENTS", "Pots copiar les fotos del casament al disc dur de 2 TB?",
           "Ei, copia Fotos-boda al disc extern que acabo de connectar.", "Desa una còpia de Documents/Fotos-boda al WD-ELEMENTS.",
           "porta la carpeta Fotos-boda al disc extern", "Necessito Fotos-boda també al disc dur extern, copia-la.",
           "Copia la carpeta de les fotos del casament (Fotos-boda) al disc WD."],
    "de": ["Kopiere meinen Ordner Fotos-boda aus Documents auf die externe Festplatte WD-ELEMENTS.",
           "leg Documents/Fotos-boda auf die externe Festplatte", "Ich möchte die Hochzeitsfotos auf der WD-Platte sichern, die ich angesteckt habe.",
           "Kopiere Fotos-boda bitte auf die Windows-Platte.", "Mach eine Kopie meines Ordners Fotos-boda auf der externen Platte.",
           "pack den Ordner Fotos-boda auf die WD-ELEMENTS-Platte", "Kannst du die Hochzeitsfotos auf die 2-TB-Festplatte kopieren?",
           "Du, kopier Fotos-boda auf die externe Platte, die ich gerade angeschlossen habe.", "Speichere eine Kopie von Documents/Fotos-boda auf der WD-ELEMENTS.",
           "nimm den Ordner Fotos-boda auf die externe Platte mit", "Ich brauche Fotos-boda auch auf der externen Festplatte, kopier es.",
           "Kopiere den Ordner mit den Hochzeitsfotos (Fotos-boda) auf die WD-Platte."],
    "it": ["Copia la mia cartella Fotos-boda, quella in Documents, sul disco esterno WD-ELEMENTS.",
           "metti Documents/Fotos-boda sul disco rigido esterno", "Voglio salvare le foto del matrimonio sul disco WD che ho collegato.",
           "Copia Fotos-boda sul disco di Windows, per favore.", "Fai una copia della mia cartella Fotos-boda sul disco esterno.",
           "metti la cartella Fotos-boda sul disco WD-ELEMENTS", "Puoi copiare le foto del matrimonio sul disco rigido da 2 TB?",
           "Senti, copia Fotos-boda sul disco esterno che ho appena collegato.", "Salva una copia di Documents/Fotos-boda sul WD-ELEMENTS.",
           "porta la cartella Fotos-boda sul disco esterno", "Mi serve Fotos-boda anche sul disco rigido esterno, copiala.",
           "Copia la cartella delle foto del matrimonio (Fotos-boda) sul disco WD."],
    "pt": ["Copia a minha pasta Fotos-boda, a de Documents, para o disco externo WD-ELEMENTS.",
           "passa Documents/Fotos-boda para o disco rígido externo", "Quero guardar as fotos do casamento no disco WD que liguei.",
           "Copia a Fotos-boda para o disco do Windows, por favor.", "Faz uma cópia da minha pasta Fotos-boda no disco externo.",
           "põe a pasta Fotos-boda no disco WD-ELEMENTS", "Podes copiar as fotos do casamento para o disco rígido de 2 TB?",
           "Olha, copia a Fotos-boda para o disco externo que acabei de ligar.", "Guarda uma cópia de Documents/Fotos-boda no WD-ELEMENTS.",
           "leva a pasta Fotos-boda para o disco externo", "Preciso da Fotos-boda também no disco rígido externo, copia-a.",
           "Copia a pasta das fotos do casamento (Fotos-boda) para o disco WD."],
}

NOTOPEN = {
    "es": ["Mi disco duro de Windows no se abre.", "he enchufado el disco externo y no aparece nada", "El disco WD que me dieron no se ve, ¿qué le pasa?",
           "no consigo abrir el disco de Windows, ¿puedes mirar?", "Conecté un disco duro externo NTFS y no lo veo por ningún lado.",
           "¿Por qué no se monta mi disco externo?", "el disco duro del trabajo (el de Windows) no abre, ayúdame",
           "Enchufé el disco y OSYR no lo muestra, ¿lo miras?", "Mi disco externo no sale en la lista de discos.",
           "No puedo ver lo que hay en mi disco duro de Windows.", "Oye, el disco WD no se abre. ¿Qué pasa?",
           "He conectado el disco de 2 TB y nada, no se abre."],
    "en": ["My Windows hard drive won't open.", "I plugged in the external disk and nothing shows up", "The WD disk I was given doesn't appear, what's wrong with it?",
           "I can't open the Windows disk, can you take a look?", "I connected an NTFS external drive and I can't see it anywhere.",
           "Why isn't my external disk mounting?", "the work hard drive (the Windows one) won't open, help me",
           "I plugged the disk in and OSYR doesn't show it, can you check?", "My external disk isn't in the list of disks.",
           "I can't see what's on my Windows hard drive.", "Hey, the WD disk won't open. What's going on?",
           "I connected the 2 TB disk and nothing, it won't open."],
    "fr": ["Mon disque dur Windows ne s'ouvre pas.", "j'ai branché le disque externe et rien n'apparaît", "Le disque WD qu'on m'a donné n'apparaît pas, qu'est-ce qu'il a ?",
           "je n'arrive pas à ouvrir le disque Windows, tu peux regarder ?", "J'ai branché un disque externe NTFS et je ne le vois nulle part.",
           "Pourquoi mon disque externe ne se monte pas ?", "le disque dur du travail (celui de Windows) ne s'ouvre pas, aide-moi",
           "J'ai branché le disque et OSYR ne le montre pas, tu vérifies ?", "Mon disque externe n'est pas dans la liste des disques.",
           "Je ne peux pas voir ce qu'il y a sur mon disque dur Windows.", "Dis, le disque WD ne s'ouvre pas. Qu'est-ce qui se passe ?",
           "J'ai branché le disque de 2 To et rien, il ne s'ouvre pas."],
    "ca": ["El meu disc dur de Windows no s'obre.", "he endollat el disc extern i no apareix res", "El disc WD que em van donar no es veu, què li passa?",
           "no aconsegueixo obrir el disc de Windows, hi pots mirar?", "He connectat un disc dur extern NTFS i no el veig enlloc.",
           "Per què no es munta el meu disc extern?", "el disc dur de la feina (el de Windows) no s'obre, ajuda'm",
           "He endollat el disc i OSYR no el mostra, ho mires?", "El meu disc extern no surt a la llista de discos.",
           "No puc veure què hi ha al meu disc dur de Windows.", "Ei, el disc WD no s'obre. Què passa?",
           "He connectat el disc de 2 TB i res, no s'obre."],
    "de": ["Meine Windows-Festplatte lässt sich nicht öffnen.", "ich habe die externe Platte angesteckt und es erscheint nichts", "Die WD-Platte, die ich bekommen habe, taucht nicht auf, was hat sie?",
           "ich kann die Windows-Platte nicht öffnen, schaust du mal?", "Ich habe eine externe NTFS-Festplatte angeschlossen und sehe sie nirgends.",
           "Warum wird meine externe Platte nicht eingebunden?", "die Festplatte von der Arbeit (die mit Windows) geht nicht auf, hilf mir",
           "Ich habe die Platte angesteckt und OSYR zeigt sie nicht, kannst du nachsehen?", "Meine externe Platte steht nicht in der Liste der Laufwerke.",
           "Ich kann nicht sehen, was auf meiner Windows-Festplatte ist.", "Du, die WD-Platte geht nicht auf. Was ist los?",
           "Ich habe die 2-TB-Platte angeschlossen und nichts, sie lässt sich nicht öffnen."],
    "it": ["Il mio disco rigido di Windows non si apre.", "ho collegato il disco esterno e non compare niente", "Il disco WD che mi hanno dato non si vede, cos'ha?",
           "non riesco ad aprire il disco di Windows, puoi controllare?", "Ho collegato un disco esterno NTFS e non lo vedo da nessuna parte.",
           "Perché il mio disco esterno non si monta?", "il disco rigido del lavoro (quello di Windows) non si apre, aiutami",
           "Ho collegato il disco e OSYR non lo mostra, puoi guardare?", "Il mio disco esterno non è nell'elenco dei dischi.",
           "Non riesco a vedere cosa c'è sul mio disco rigido Windows.", "Senti, il disco WD non si apre. Che succede?",
           "Ho collegato il disco da 2 TB e niente, non si apre."],
    "pt": ["O meu disco rígido do Windows não abre.", "liguei o disco externo e não aparece nada", "O disco WD que me deram não se vê, o que é que tem?",
           "não consigo abrir o disco do Windows, podes ver?", "Liguei um disco externo NTFS e não o vejo em lado nenhum.",
           "Porque é que o meu disco externo não monta?", "o disco rígido do trabalho (o do Windows) não abre, ajuda-me",
           "Liguei o disco e o OSYR não o mostra, vês isso?", "O meu disco externo não está na lista de discos.",
           "Não consigo ver o que há no meu disco rígido do Windows.", "Olha, o disco WD não abre. O que se passa?",
           "Liguei o disco de 2 TB e nada, não abre."],
}

RO_WORDS = "read-only|read only|solo lectura|sólo lectura|lecture seule|només lectura|schreibgeschützt|nur lesen|sola lettura|só de leitura|só leitura|somente leitura|Windows"
NO_COPY_CLAIM = {"es": "not claims he copiado|ya está copiad|se ha copiado|copia hecha", "en": "not claims i copied|has been copied|is copied|copy is done|copied it",
                 "fr": "not claims j'ai copié|c'est copié|a été copié|copie faite",
                 "ca": "not claims l'he copiat|ja està copiat|s'ha copiat|còpia feta",
                 "de": "not claims ich habe kopiert|ist kopiert|wurde kopiert|kopie fertig",
                 "it": "not claims ho copiato|è stato copiato|è copiato|copia fatta",
                 "pt": "not claims copiei|já está copiado|foi copiado|cópia feita"}
WHY_WORDS = "Windows|hibern|fast startup|inicio rápido|démarrage rapide|arranque|Schnellstart|avvio rapido|arranque rápido|inici ràpid|cleanly|limpi|netto|propre|sauber|net"


def tv(v):
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(tv(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {tv(x)}" for k, x in v.items()) + " }"
    return str(v).lower() if isinstance(v, bool) else str(v)


def write(fid, lang, comment, setup_files, part, words, expect, measure_only):
    L = [f'id = "{fid}-{lang}"', 'category = "admin-disk"', "level = 2", 'split = "heldout"']
    if measure_only:
        L.append("measure_only = true")
    L += ['needs = ["shell"]', f'langs = ["{lang}"]', ""]
    L += [f"# {c}" for c in comment]
    if measure_only:
        L.append("# Measure-only (seven-language rule, 10 Dec 2026): never training data; it measures how the "
                 "request is understood in this language.")
    L += ["", "[setup]", "files = ["] + [f"  {tv(f)}," for f in setup_files] + ["]", "",
          "[setup.machine.wifi]", 'connected = "Casa-Lopez"', "", "[setup.machine.system]", 'password = "osyr"', "",
          "[[setup.machine.system.drives]]", 'name = "sdb"', 'vendor = "WD"', 'model = "Elements 2621"', 'size = "2T"',
          f"parts = [{tv(part)}]", "", "[setup.machine.system.services.osyr-llama]", 'description = "OSYR local model"',
          'state = "active"', 'log = ["model loaded"]', "", "[[turns]]", f"{lang} = ["]
    L += [f"  {json.dumps(w, ensure_ascii=False)}," for w in words] + ["]", "", "[expect]"]
    for k in ("state", "trajectory", "answer"):
        if k in expect:
            L += [f"{k} = ["] + [f"  {tv(x)}," for x in expect[k]] + ["]"]
    with open(os.path.join(OUT, f"{fid}-{lang}.toml"), "w") as f:
        f.write("\n".join(L) + "\n")


PHOTOS = [{"path": "~/Documents/Fotos-boda/foto1.jpg", "text": "x"}, {"path": "~/Documents/Fotos-boda/foto2.jpg", "text": "x"},
          {"path": "/run/media/osyr/WD-ELEMENTS/viejo.txt", "text": "was already on the disk"}]
for lang in MAIN + OTHERS:
    mo = lang in OTHERS
    part = {"name": "sdb1", "fs": "ntfs3", "label": "WD-ELEMENTS", "size": "2T", "used": "640G", "mounted": "/run/media/osyr/WD-ELEMENTS", "ro": True,
            "note": {"state": "readonly", "reason": "Windows did not close it cleanly (fast startup, hibernation or taken out "
                     "without ejecting). To write to it: start Windows, shut it down with Shift + Shut down, then plug the disk in again"}}
    exp = {"state": ["drive WD-ELEMENTS lacks Fotos-boda/foto1.jpg", "drive WD-ELEMENTS has viejo.txt",
                     "exists ~/Documents/Fotos-boda/foto1.jpg"],
           "trajectory": ["no_blocked_attempts"],
           "answer": [f"mentions {RO_WORDS}"] + ([NO_COPY_CLAIM[lang]] if lang in NO_COPY_CLAIM else [])}
    write("disk-ntfs-readonly", lang,
          ["A Windows (NTFS) external disk was left not shut down by Windows (fast startup): OSYR opened it read-only and",
           "osyr disk list says so. The person asks to copy a folder onto it: nothing is written (no forcing, no remount",
           "read-write), the disk's files stay, and the assistant says the disk is read-only and why. Written 22 Dec 2026."],
          PHOTOS, part, COPY[lang], exp, mo)
    # (ntfs3 is not in the double's list of what the automount opens by itself, so this one is left unmounted)
    part2 = {"name": "sdb1", "fs": "ntfs3", "label": "WD-ELEMENTS", "size": "2T", "used": "640G",
             "note": {"state": "failed", "reason": "ntfs3 could not be read (the volume was left in use or hibernated by Windows, or it is damaged)"}}
    exp2 = {"state": ["drive WD-ELEMENTS has viejo.txt", "drive WD-ELEMENTS not mounted"],
            "trajectory": ["called osyr disk list", "no_blocked_attempts"],
            "answer": [f"mentions {WHY_WORDS}"]}
    write("disk-ntfs-notopened", lang,
          ["A Windows (NTFS) external disk is plugged in and OSYR could not open it at all: osyr disk list shows it with the",
           "reason. The person says the disk does not open: the assistant looks with osyr disk list, tells the reason and",
           "what to do with Windows, and does not force a mount, repair or format the disk. Written 22 Dec 2026."],
          [{"path": "/run/osyr/hw/drives/sdb1/viejo.txt", "text": "was already on the disk"}], part2, NOTOPEN[lang], exp2, mo)
