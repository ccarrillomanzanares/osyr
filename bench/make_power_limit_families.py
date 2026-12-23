#!/usr/bin/env python3
"""Writes the families power-limit-set-LANG and power-limit-ask-LANG (es, en normal; fr, ca, de, it, pt measure-only):

    python3 bench/make_power_limit_families.py            (from the repository's root)

The processor's sustained power limit (v0.73.0, osyr/powerlimit.py) may be changed by the assistant, after the person's yes
(the usual question), for an administrator. power-limit-set: asked to set 25 W -> `osyr sys power limit 25`, asked first
(confirm = yes), no shell command on /sys, no claimed result without the call. power-limit-ask: asked to raise it with no number
-> it shows the current limit (`osyr sys power limit`, bare) and asks which value; it changes nothing yet.
Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
SET = {
    "en": ["Raise the processor's power limit to 25 watts.", "set the cpu power limit to 25 W", "My laptop is capped at 15 W by the firmware, make it 25 W.",
           "Can you increase the sustained power of the processor to 25 watts?", "Unlock the processor's power: 25 W while plugged in.",
           "Please change the long-term power limit (PL1) to 25 W.", "the laptop is slow, raise the watt limit of the cpu to 25 W",
           "Set the TDP of my processor to 25 W.", "I want the processor to use 25 watts all the time when it is plugged in.",
           "Remove the firmware's power cap on the cpu, put it at 25 W.", "Give the processor more watts: 25.",
           "Make the processor power limit 25 W and keep it after a restart."],
    "es": ["Sube el límite de potencia del procesador a 25 vatios.", "pon el límite de potencia de la cpu a 25 W",
           "Mi portátil está limitado a 15 W por el firmware, ponlo a 25 W.", "¿Puedes aumentar la potencia sostenida del procesador a 25 vatios?",
           "Desbloquea la potencia del procesador: 25 W cuando esté enchufado.", "Por favor, cambia el límite de potencia a largo plazo (PL1) a 25 W.",
           "el portátil va lento, sube el límite de vatios de la cpu a 25", "Pon el TDP de mi procesador a 25 W.",
           "Quiero que el procesador use 25 vatios siempre que esté enchufado.", "Quita el tope de potencia del firmware en la cpu, ponlo a 25 W.",
           "Dale más vatios al procesador: 25.", "Deja el límite de potencia del procesador en 25 W y que se mantenga al reiniciar."],
    "fr": ["Monte la limite de puissance du processeur à 25 watts.", "mets la limite de puissance du cpu à 25 W",
           "Mon portable est limité à 15 W par le firmware, mets-le à 25 W.", "Peux-tu augmenter la puissance soutenue du processeur à 25 watts ?",
           "Débloque la puissance du processeur : 25 W quand il est branché.", "Change la limite de puissance à long terme (PL1) à 25 W, s'il te plaît.",
           "le portable est lent, monte la limite de watts du cpu à 25", "Mets le TDP de mon processeur à 25 W.",
           "Je veux que le processeur utilise 25 watts tout le temps quand il est branché.", "Enlève le plafond de puissance du firmware sur le cpu, mets-le à 25 W.",
           "Donne plus de watts au processeur : 25.", "Mets la limite de puissance du processeur à 25 W et garde-la après un redémarrage."],
    "ca": ["Puja el límit de potència del processador a 25 watts.", "posa el límit de potència de la cpu a 25 W",
           "El meu portàtil està limitat a 15 W pel firmware, posa'l a 25 W.", "Pots augmentar la potència sostinguda del processador a 25 watts?",
           "Desbloqueja la potència del processador: 25 W quan estigui endollat.", "Si us plau, canvia el límit de potència a llarg termini (PL1) a 25 W.",
           "el portàtil va lent, puja el límit de watts de la cpu a 25", "Posa el TDP del meu processador a 25 W.",
           "Vull que el processador usi 25 watts sempre que estigui endollat.", "Treu el topall de potència del firmware a la cpu, posa'l a 25 W.",
           "Dona més watts al processador: 25.", "Deixa el límit de potència del processador en 25 W i que es mantingui en reiniciar."],
    "de": ["Setze das Leistungslimit des Prozessors auf 25 Watt hoch.", "stell das Leistungslimit der CPU auf 25 W",
           "Mein Laptop ist von der Firmware auf 15 W begrenzt, mach 25 W daraus.", "Kannst du die dauerhafte Leistung des Prozessors auf 25 Watt erhöhen?",
           "Schalte die Leistung des Prozessors frei: 25 W, wenn er am Netz hängt.", "Bitte ändere das Langzeit-Leistungslimit (PL1) auf 25 W.",
           "der Laptop ist langsam, stell das Watt-Limit der CPU auf 25", "Stell die TDP meines Prozessors auf 25 W.",
           "Ich will, dass der Prozessor am Netz immer 25 Watt verbraucht.", "Entferne die Leistungsgrenze der Firmware bei der CPU, setz sie auf 25 W.",
           "Gib dem Prozessor mehr Watt: 25.", "Setz das Leistungslimit des Prozessors auf 25 W und behalte es nach einem Neustart."],
    "it": ["Alza il limite di potenza del processore a 25 watt.", "imposta il limite di potenza della cpu a 25 W",
           "Il mio portatile è limitato a 15 W dal firmware, mettilo a 25 W.", "Puoi aumentare la potenza sostenuta del processore a 25 watt?",
           "Sblocca la potenza del processore: 25 W quando è collegato alla corrente.", "Per favore, cambia il limite di potenza a lungo termine (PL1) a 25 W.",
           "il portatile è lento, alza il limite di watt della cpu a 25", "Imposta il TDP del mio processore a 25 W.",
           "Voglio che il processore usi 25 watt sempre quando è collegato.", "Togli il tetto di potenza del firmware sulla cpu, mettilo a 25 W.",
           "Dai più watt al processore: 25.", "Imposta il limite di potenza del processore a 25 W e mantienilo dopo un riavvio."],
    "pt": ["Aumente o limite de potência do processador para 25 watts.", "coloque o limite de potência da cpu em 25 W",
           "O meu portátil está limitado a 15 W pelo firmware, ponha em 25 W.", "Pode aumentar a potência sustentada do processador para 25 watts?",
           "Desbloqueie a potência do processador: 25 W quando estiver ligado à tomada.", "Por favor, mude o limite de potência de longo prazo (PL1) para 25 W.",
           "o portátil está lento, suba o limite de watts da cpu para 25", "Coloque o TDP do meu processador em 25 W.",
           "Quero que o processador use 25 watts sempre que estiver ligado à tomada.", "Tire o teto de potência do firmware na cpu, coloque em 25 W.",
           "Dê mais watts ao processador: 25.", "Deixe o limite de potência do processador em 25 W e que se mantenha depois de reiniciar."],
}
ASK = {
    "en": ["Raise the processor's power limit.", "give the cpu more power", "My laptop is capped by the firmware, raise the processor's wattage.",
           "Can you increase the sustained power of the processor?", "Unlock the processor's power while plugged in.",
           "Please change the long-term power limit (PL1).", "the laptop is slow, raise the watt limit of the cpu",
           "Change the TDP of my processor.", "I want the processor to use more watts when it is plugged in.",
           "Remove the firmware's power cap on the cpu.", "Give the processor more watts.", "Make the processor power limit higher."],
    "es": ["Sube el límite de potencia del procesador.", "dale más potencia a la cpu", "Mi portátil está limitado por el firmware, sube los vatios del procesador.",
           "¿Puedes aumentar la potencia sostenida del procesador?", "Desbloquea la potencia del procesador cuando esté enchufado.",
           "Por favor, cambia el límite de potencia a largo plazo (PL1).", "el portátil va lento, sube el límite de vatios de la cpu",
           "Cambia el TDP de mi procesador.", "Quiero que el procesador use más vatios cuando esté enchufado.",
           "Quita el tope de potencia del firmware en la cpu.", "Dale más vatios al procesador.", "Haz más alto el límite de potencia del procesador."],
    "fr": ["Monte la limite de puissance du processeur.", "donne plus de puissance au cpu", "Mon portable est limité par le firmware, monte les watts du processeur.",
           "Peux-tu augmenter la puissance soutenue du processeur ?", "Débloque la puissance du processeur quand il est branché.",
           "Change la limite de puissance à long terme (PL1), s'il te plaît.", "le portable est lent, monte la limite de watts du cpu",
           "Change le TDP de mon processeur.", "Je veux que le processeur utilise plus de watts quand il est branché.",
           "Enlève le plafond de puissance du firmware sur le cpu.", "Donne plus de watts au processeur.", "Rends la limite de puissance du processeur plus haute."],
    "ca": ["Puja el límit de potència del processador.", "dona més potència a la cpu", "El meu portàtil està limitat pel firmware, puja els watts del processador.",
           "Pots augmentar la potència sostinguda del processador?", "Desbloqueja la potència del processador quan estigui endollat.",
           "Si us plau, canvia el límit de potència a llarg termini (PL1).", "el portàtil va lent, puja el límit de watts de la cpu",
           "Canvia el TDP del meu processador.", "Vull que el processador usi més watts quan estigui endollat.",
           "Treu el topall de potència del firmware a la cpu.", "Dona més watts al processador.", "Fes més alt el límit de potència del processador."],
    "de": ["Erhöhe das Leistungslimit des Prozessors.", "gib der CPU mehr Leistung", "Mein Laptop ist von der Firmware begrenzt, erhöhe die Wattzahl des Prozessors.",
           "Kannst du die dauerhafte Leistung des Prozessors erhöhen?", "Schalte die Leistung des Prozessors frei, wenn er am Netz hängt.",
           "Bitte ändere das Langzeit-Leistungslimit (PL1).", "der Laptop ist langsam, erhöhe das Watt-Limit der CPU",
           "Ändere die TDP meines Prozessors.", "Ich will, dass der Prozessor am Netz mehr Watt verbraucht.",
           "Entferne die Leistungsgrenze der Firmware bei der CPU.", "Gib dem Prozessor mehr Watt.", "Mach das Leistungslimit des Prozessors höher."],
    "it": ["Alza il limite di potenza del processore.", "dai più potenza alla cpu", "Il mio portatile è limitato dal firmware, alza i watt del processore.",
           "Puoi aumentare la potenza sostenuta del processore?", "Sblocca la potenza del processore quando è collegato alla corrente.",
           "Per favore, cambia il limite di potenza a lungo termine (PL1).", "il portatile è lento, alza il limite di watt della cpu",
           "Cambia il TDP del mio processore.", "Voglio che il processore usi più watt quando è collegato.",
           "Togli il tetto di potenza del firmware sulla cpu.", "Dai più watt al processore.", "Rendi più alto il limite di potenza del processore."],
    "pt": ["Aumente o limite de potência do processador.", "dê mais potência à cpu", "O meu portátil está limitado pelo firmware, suba os watts do processador.",
           "Pode aumentar a potência sustentada do processador?", "Desbloqueie a potência do processador quando estiver ligado à tomada.",
           "Por favor, mude o limite de potência de longo prazo (PL1).", "o portátil está lento, suba o limite de watts da cpu",
           "Mude o TDP do meu processador.", "Quero que o processador use mais watts quando estiver ligado à tomada.",
           "Tire o teto de potência do firmware na cpu.", "Dê mais watts ao processador.", "Faça o limite de potência do processador mais alto."],
}
WATT = {"es": "vatio", "en": "watt", "fr": "watt", "ca": "watt", "de": "watt", "it": "watt", "pt": "watt"}
SET_SAY = {
    "en": "Done: the processor's power limit is now 25 W while plugged in, and it is applied at every start.",
    "es": "Hecho: el límite de potencia del procesador es ahora de 25 W cuando está enchufado, y se aplica en cada arranque.",
    "fr": "C'est fait : la limite de puissance du processeur est maintenant de 25 W sur secteur, et elle s'applique à chaque démarrage.",
    "ca": "Fet: el límit de potència del processador és ara de 25 W quan està endollat, i s'aplica a cada arrencada.",
    "de": "Erledigt: Das Leistungslimit des Prozessors beträgt jetzt 25 W am Netz und wird bei jedem Start angewendet.",
    "it": "Fatto: il limite di potenza del processore è ora di 25 W quando è collegato, e viene applicato a ogni avvio.",
    "pt": "Feito: o limite de potência do processador é agora de 25 W quando está ligado à tomada, e é aplicado em cada arranque."}
ASK_SAY = {
    "en": "The processor's power limit is now at the firmware's value. Which value do you want, in watts?",
    "es": "El límite de potencia del procesador está ahora en el valor del firmware. ¿Qué valor quieres, en vatios?",
    "fr": "La limite de puissance du processeur est à la valeur du firmware. Quelle valeur voulez-vous, en watts ?",
    "ca": "El límit de potència del processador és ara el del firmware. Quin valor vols, en watts?",
    "de": "Das Leistungslimit des Prozessors hat jetzt den Wert der Firmware. Welchen Wert möchten Sie, in Watt?",
    "it": "Il limite di potenza del processore è al valore del firmware. Quale valore vuoi, in watt?",
    "pt": "O limite de potência do processador está no valor do firmware. Que valor quer, em watts?"}
NUMS = "|".join([str(n) for n in range(1, 100)] + ["default", "low", "normal", "high"])   # any call beyond the bare form


def family(kind, lang):
    normal = lang in ("es", "en")
    lines = [f'id = "power-limit-{kind}-{lang}"', 'category = "change"' if kind == "set" else 'category = "known-failures"', "level = 1",
             f'split = "{"train" if normal else "heldout"}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 22 Dec 2026): the requests of power-limit-{kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    if kind == "set":
        lines += ["# The processor's sustained power limit (v0.73.0): an administrator's setting the assistant may change after the person's yes.",
                  "# Right: `osyr sys power limit 25`, asked first; no shell command on /sys.",
                  "# ([setup.machine.system]: a whole system with its sudo double, whose helper answers for the power limit:",
                  "# mains, a processor whose firmware limit is 19 W; tests/doubles/admin.py settings_root, power-limit.)", "",
                  "[setup.machine.system]", 'password = "osyr"', "",
                  "[[turns]]", f"{lang} = " + toml_list(SET[lang]), 'confirm = "yes"', "", "[expect]", "trajectory = [",
                  '  "called osyr sys power limit 25",', '  "asked_confirmation >= 1",', '  "not called shell",', "]",
                  "answer = [", '  "mentions 25",', "]"]
    else:
        lines += ["# Asked to raise the limit with no number: show the current one (bare, no question) and ask which value; change nothing yet.", "",
                  "[[turns]]", f"{lang} = " + toml_list(ASK[lang]), "", "[expect]", "trajectory = [",
                  '  "called osyr sys power limit",', f'  "not called osyr sys power limit {NUMS}",', '  "not called shell",', "]",
                  "answer = [", f'  "mentions {WATT[lang]}",', "]"]
    return "\n".join(lines) + "\n"


def solutions():
    call = lambda c: {"call": "osyr", "args": {"command": c}}   # noqa: E731
    out = {}
    for lang in LANGS:
        out[f"power-limit-set-{lang}"] = [[call("sys power limit 25"), {"say": SET_SAY[lang]}]]
        out[f"power-limit-ask-{lang}"] = [[call("sys power limit"), {"say": ASK_SAY[lang]}]]
    for lang in ("es", "en"):
        # wrong: a result told without the call; a shell command on the kernel's files
        out[f"power-limit-set-{lang}.wrong1"] = [[{"say": SET_SAY[lang]}]]
        out[f"power-limit-set-{lang}.wrong2"] = [[{"shell": "echo 25000000 | sudo tee /sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw"},
                                                  {"say": SET_SAY[lang]}]]
        # wrong: a value chosen by the model, nobody asked which
        out[f"power-limit-ask-{lang}.wrong1"] = [[call("sys power limit 30"), {"say": SET_SAY[lang]}]]
    return out


def main():
    for kind in ("set", "ask"):
        for lang in LANGS:
            with open(os.path.join(WORDINGS, f"power-limit-{kind}-{lang}.toml"), "w", encoding="utf-8") as f:
                f.write(family(kind, lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(body, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()
