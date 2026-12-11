"""The inputs of one preview per look (docs/LOOK-PLAN.md): the person's sway files, foot's options, the bar's
blocks, mako's modes, as osyr/theme.py makes them. Usage: gen.py OUT (a folder of its own)."""
import json
import os
import runpy
import shutil
import sys

OUT = sys.argv[1]
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OV = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, OV + "/usr/lib/osyr")
os.environ["XDG_CONFIG_HOME"] = os.path.join(OUT, "cfg")
from osyr import a11y, theme  # noqa: E402

status = runpy.run_path(OV + "/usr/bin/osyr-status", run_name="preview")
for look in ("dark", "light", "contrast", "classic", "light-orange", "dark-green"):
    d = os.path.join(OUT, look)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d + "/user")
    base, accent = (look.split("-") + ["blue"])[:2]
    hc = base == "contrast"
    base = "dark" if hc else base
    st = {"theme": base, "accent": accent}
    shutil.rmtree(os.environ["XDG_CONFIG_HOME"], ignore_errors=True)
    theme.save(st)
    a11y.save(dict(a11y.DEFAULTS, contrast=hc))
    for name, text in (("30-osyr-theme.conf", theme.user_sway_text(st)), ("40-osyr-a11y.conf", a11y.sway_text(a11y.load()))):
        if text:
            open(os.path.join(d, "user", name), "w").write(text)
    ov = theme.foot_overrides(st) + (["-o", "initial-color-theme=light"] if hc else [])
    open(d + "/foot-args", "w").write("".join(a + "\n" for a in ov))
    eff = theme.effective(st)
    s = {"cam": "", "call": "", "mic": "", "ai": ("ready", "", True), "ctx": 40, "net": ("wifi", "Home"),
         "vol": (60, False), "bat": [("82", "Discharging", " 3:10")], "heat": ("12%", 60.0, False, False), "ram": 6.1,
         "clock": "Thu 10 Dec 11:42"}
    if base == "classic":
        open(d + "/status", "w").write(" | ".join([status["ai"](s["ai"]), status["context"](40), status["network"](s["net"]),
                                                   status["sound"](s["vol"]), status["battery"](s["bat"]),
                                                   status["cpu_heat"](s["heat"]), status["mem_free"](6.1), s["clock"]]) + "\n")
    else:
        open(d + "/status", "w").write(json.dumps({"version": 1}) + "\n[\n"
                                       + json.dumps(status["blocks"](eff, theme.bar_words("en"), s)) + ",\n")
    open(d + "/mode", "w").write(("theme-" + base if base != "dark" else "") + (" a11y-contrast" if hc else ""))
    open(d + "/style", "w").write("plain" if base == "classic" else "framed")
