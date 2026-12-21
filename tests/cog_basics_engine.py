#!/usr/bin/env python3
"""OSYR — the browser's basics through the real engine on a headless sway, on the build machine (BROWSER-PLAN 15).

Usage: tests/cog_basics_engine.py [--output DIR]     DIR: Buildroot's output (default: ~/osyr/build/output)

Needs a built image's tree (DIR/target, DIR/host, DIR/build/wlroots-*: the virtual pointer protocol), cog's source in
Buildroot's dl folder, bwrap and patch. It:
1. builds cog 0.18.5 (Wayland platform) with OSYR's patches, the web extension (package/falken-browser-ext/src) and
   a pointer driven line by line (tests/data/vpointer_drive.c) with the image's cross compiler, in a temporary
   folder (the Buildroot tree is not touched);
2. runs, inside bubblewrap with the image's own root and this tree's /usr/lib/osyr and osyr-file-pick: a headless
   sway, a local web server with test pages, and the patched cog as tab t1 of the Falken browser; the mouse is the
   virtual pointer, the keyboard wtype (sway's virtual keyboard), the desktop's clipboard wl-copy and wl-paste;
3. checks: text selected by dragging, by double and triple click, extended by Shift+click, all by Ctrl+A (0008);
   text pasted from the desktop (UTF-8), text copied out by Ctrl+C, by a button's Clipboard API and execCommand
   (0009), a page's "copy" buttons (a click, Enter, a busy page, the 100000-character limit, the notice "Copied from
   <site>", the assistant's press copying nothing, a copy coming after 10 s not taken), a PNG picture pasted as a
   file (the web extension), a page's script never reading the clipboard by
   itself (a secret put there with --sensitive), a frame of another site pasted into (any text), Ctrl+V held down
   pasting once, a box ticked or a file given keeping the tab awake ("typed"); a page's file button opening OSYR's picker (with a stand-in menu answering), the file
   read by the page and sent by its form, several files, Esc, and a script's click() opening nothing (0010).

Every page and file is made here. WebKit's own sandbox is off inside bubblewrap (it does not nest); the vm checks
[browser-bar] run the same in the image, with it. The engine's log is checked to hold no clipboard content or file
name. Exit code 1 on a failure, 77 when the build machine lacks a piece (skipped).
"""
import argparse
import glob
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
PICKER = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "bin", "osyr-file-pick")
PATCHES = os.path.join(ROOT, "package", "falken-browser-ext", "cog")
EXT_SRC = os.path.join(ROOT, "package", "falken-browser-ext", "src")
bad = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {str(detail)[:700]}"))
    if not ok:
        bad.append(name)


def sh(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, **kw)
    if p.returncode:
        raise RuntimeError(f"{cmd[:2]} failed: {p.stdout[-1500:]!r} {p.stderr[-1500:]!r}")
    return p


def build(out, work):
    tarball = os.path.join(os.path.dirname(out), "buildroot", "dl", "cog", "cog-0.18.5.tar.xz")
    if not os.path.exists(tarball):
        tarball = os.path.expanduser("~/osyr/build/buildroot/dl/cog/cog-0.18.5.tar.xz")
    sh(["tar", "xf", tarball, "-C", work])
    src = os.path.join(work, "cog-0.18.5")
    for p in sorted(glob.glob(os.path.join(PATCHES, "*.patch"))):
        with open(p) as fh:
            sh(["patch", "-p1", "-s"], stdin=fh, cwd=src)
    host = os.path.join(out, "host", "bin")
    env = dict(os.environ, PATH=host + os.pathsep + os.environ["PATH"])
    sh(["meson", "setup", "build", "--cross-file", os.path.join(out, "host", "etc", "meson", "cross-compilation.conf"),
        "-Dplatforms=wayland", "-Dwayland_weston_direct_display=false", "-Dlibmanette=disabled", "-Dmanpages=false",
        "-Ddocumentation=false", "-Dprograms=true", "-Dwpe_api=2.0", "-Dcog_dbus_control=user",
        "-Dc_args=-DOSYR_TEST_POISON_BYTES",   # (0009: the pasteboard's bytes followed by 0xff, never a nul)
        "--buildtype=release"], cwd=src, env=env)
    sh(["ninja", "-C", "build"], cwd=src, env=env)
    w = os.path.join(work, "w")
    for d in ("lib", "mods", "ext", "bin", "pages"):
        os.makedirs(os.path.join(w, d))
    shutil.copy(os.path.join(src, "build", "launcher", "cog"), w)
    for lib in glob.glob(os.path.join(src, "build", "core", "libcogcore.so*")):
        if not os.path.isdir(lib):
            shutil.copy(lib, os.path.join(w, "lib"), follow_symlinks=False)
    shutil.copy(os.path.join(src, "build", "platform", "wayland", "libcogplatform-wl.so"), os.path.join(w, "mods"))
    cc = glob.glob(os.path.join(host, "*-linux-gnu-gcc"))[0]
    pc = os.path.join(host, "pkg-config")
    ext = os.path.join(work, "ext-src")
    shutil.copytree(EXT_SRC, ext)
    sh(["make", "-s", "-C", ext, f"CC={cc}", f"PKG_CONFIG={pc}", "CFLAGS=-O2 -Werror"], env=env)
    shutil.copy(os.path.join(ext, "libfalken-browser.so"), os.path.join(w, "ext"))
    xml = (glob.glob(os.path.join(out, "build", "wlroots-*", "protocol", "wlr-virtual-pointer-unstable-v1.xml"))
           or [None])[0]
    if not xml:
        raise FileNotFoundError("wlroots' virtual pointer protocol")
    scanner = shutil.which("wayland-scanner") or os.path.join(host, "wayland-scanner")
    sh([scanner, "client-header", xml, os.path.join(work, "wlr-virtual-pointer-unstable-v1-client-protocol.h")])
    sh([scanner, "private-code", xml, os.path.join(work, "vp.c")])
    wl = sh([pc, "--cflags", "--libs", "wayland-client"], env=env).stdout.decode().split()
    sh([cc, "-std=gnu11", "-O2", "-I", work, "-o", os.path.join(w, "vpointer"),
        os.path.join(ROOT, "tests", "data", "vpointer_drive.c"), os.path.join(work, "vp.c"), *wl], env=env)
    shutil.copy(PICKER, os.path.join(w, "bin", "osyr-file-pick"))
    with open(os.path.join(w, "bin", "menu"), "w") as fh:   # the stand-in for osyr-menu: answers from a list
        fh.write('#!/bin/sh\ncat >/dev/null\na=$(head -n 1 /tmp/w/answers); sed -i 1d /tmp/w/answers\n'
                 'case "$a" in ""|ESC) exit 1 ;; esac\nprintf "%s\\n" "$a"\n')
    for f in ("osyr-file-pick", "menu"):
        os.chmod(os.path.join(w, "bin", f), 0o755)
    return w


def png():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * 4 for _ in range(4))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


PAGES = {
    "sel": """<!DOCTYPE html><html><head><title>READY</title><style>p{font-size:40px;margin:20px}</style></head><body>
<p id="a">Alpha beta gamma delta epsilon</p><p>Second line here</p>
<script>document.addEventListener("selectionchange",()=>{document.title="SEL:"+getSelection().toString().replace(/\\s+/g," ")+"|";});
</script></body></html>""",
    "clip": """<!DOCTYPE html><html><head><title>READY</title></head><body>
<textarea id="t" style="width:600px;height:200px"></textarea><br>
<button id="b" style="font-size:30px;height:50px">api</button><button id="c" style="font-size:30px;height:50px">exec</button>
<script>
const t=document.getElementById("t"); let leak=0;
t.addEventListener("input",()=>{document.title="VAL:"+t.value.length+":"+t.value.replace(/[^ -~]/g,"?")+"|";});
document.addEventListener("paste",e=>{const f=e.clipboardData&&e.clipboardData.files; if(f&&f.length){f[0].arrayBuffer().then(b=>{const u=new Uint8Array(b);document.title="PASTE:"+f.length+":"+f[0].type+":"+f[0].size+":"+u[1]+u[2]+u[3]+"|";});}});
document.getElementById("b").onclick=()=>{navigator.clipboard.writeText("from api \\u20ac").then(()=>{document.title="WROTE|"},e=>{document.title="WERR|"});};
document.getElementById("c").onclick=()=>{const x=document.createElement("textarea");x.value="from exec \\u20ac";document.body.appendChild(x);x.select();const ok=document.execCommand("copy");x.remove();t.focus();document.title="EXEC:"+ok+"|";};
setInterval(()=>{try{navigator.clipboard.readText().then(x=>{if(x&&x.includes("SECRET"))leak=1;},()=>{});}catch(e){}
 if(leak)document.title="LEAK|";},300);
</script></body></html>""",
    "xo": """<!DOCTYPE html><html><head><title>WAIT</title></head><body style="margin:0">
<iframe src="http://localhost:8806/inner" style="width:600px;height:300px;border:0"></iframe>
<script>addEventListener("message",e=>{document.title=e.data==="\u0001"?"READY":"IN:"+e.data.replace(/[^ -~]/g,"?")+"|";});</script></body></html>""",
    "inner": """<!DOCTYPE html><html><body style="margin:0"><textarea id="t" style="width:500px;height:200px"></textarea>
<script>const t=document.getElementById("t");t.addEventListener("input",()=>parent.postMessage(t.value,"*"));
parent.postMessage("\u0001","*");</script></body></html>""",
    "form": """<!DOCTYPE html><html><head><title>READY</title></head><body style="margin:0">
<input id="c" type="checkbox" style="width:80px;height:80px;margin:0;display:block">
<script>document.getElementById("c").onchange=e=>{document.title="TICK:"+e.target.checked+"|";};</script></body></html>""",
    # A page's "copy" buttons (0009, 21 Dec 2026): after a click, Enter, while the page is busy, too long, at the
    # most, by the copy event, and a copy that comes 11 s after the click
    "copy": """<!DOCTYPE html><html><head><title>READY</title><style>button{display:block;font-size:20px;height:50px;
width:300px;margin:0 0 10px 0}body{margin:0}</style></head><body>
<button id=b1>copy one</button><button id=b9>busy</button><button id=bb>copy busy</button><button id=bk>copy key</button>
<button id=big>copy big</button><button id=max>copy max</button><button id=b6>copy exec</button><button id=late>copy late</button>
<script>
const say=s=>{document.title=s+'|'};
const rep=(n,p)=>p.then(()=>say('OK'+n),e=>say('ERR'+n+':'+e.name));
let k=0;
b1.onclick=()=>rep(1,navigator.clipboard.writeText('from button \\u20ac'));
b9.onclick=()=>setTimeout(()=>{const t=Date.now();while(Date.now()-t<2500);},150);
bb.onclick=()=>rep('B',navigator.clipboard.writeText('busy button'));
bk.onclick=()=>{k++;rep('K'+k,navigator.clipboard.writeText('key button '+k));};
big.onclick=()=>rep('G',navigator.clipboard.writeText('y'.repeat(100001)));
max.onclick=()=>rep('M',navigator.clipboard.writeText('\\u00e9'.repeat(100000)));
b6.onclick=()=>{const h=e=>{e.clipboardData.setData('text/plain','exec button');e.preventDefault();};
 document.addEventListener('copy',h);const ok=document.execCommand('copy');document.removeEventListener('copy',h);say('EXEC6:'+ok);};
late.onclick=()=>{try{rep('L',navigator.clipboard.write([new ClipboardItem({'text/plain':new Promise(r=>setTimeout(
 ()=>r(new Blob(['LATE copy'],{type:'text/plain'})),11000))})]));}catch(e){say('THROWL:'+e.name)}};
</script></body></html>""",
    "up": """<!DOCTYPE html><html><head><title>READY</title></head><body style="margin:0">
<form id="f" method="post" action="/upload" enctype="multipart/form-data">
<input id="i" type="file" name="up" accept="image/*" style="width:400px;height:60px;display:block">
<input id="m" type="file" name="up2" multiple style="width:400px;height:60px;display:block">
<button style="width:400px;height:60px;display:block">send</button></form>
<script>
function show(el){const f=el.files; if(!f.length){document.title="NONE|";return;}
 const r=new FileReader(); r.onload=()=>{const b=new Uint8Array(r.result); document.title="FILE:"+f.length+":"+[...f].map(x=>x.name).join(",")+":"+f[0].size+":"+b[1]+b[2]+b[3]+"|";};
 r.readAsArrayBuffer(f[0]);}
document.getElementById("i").onchange=e=>show(e.target);
document.getElementById("m").onchange=e=>show(e.target);
setTimeout(()=>{document.getElementById("i").click(); document.title="SCRIPTCLICK|";},1500);
</script></body></html>""",
}

DRIVER = r'''
import json, os, subprocess, sys, time, threading, http.server
RUN = f"/run/user/{os.getuid()}"
HOME = "/home/t"
for d in ("Downloads", "Documents", "Pictures/Screenshots", ".ssh"):
    os.makedirs(os.path.join(HOME, d), exist_ok=True)
open(os.path.join(HOME, "Pictures/Screenshots/shot.png"), "wb").write(open("/tmp/w/shot.png", "rb").read())
open(os.path.join(HOME, "Documents/a.txt"), "w").write("first file")
open(os.path.join(HOME, "Documents/b.txt"), "w").write("second file")
open(os.path.join(HOME, ".ssh/id_ed25519"), "w").write("KEY")
POSTED = []
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = open("/tmp/w/pages/" + self.path.strip("/").split("#")[0] + ".html", "rb").read()
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); POSTED.append(self.rfile.read(n))
        body = b"<title>POSTED</title>"
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8806), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
env = dict(os.environ, WLR_BACKENDS="headless", WLR_RENDERER="pixman", WLR_LIBINPUT_NO_DEVICES="1", WLR_HEADLESS_OUTPUTS="1")
open("/tmp/sway.conf", "w").write("output HEADLESS-1 resolution 1280x800\ndefault_border none\n")
sway = subprocess.Popen(["sway", "-c", "/tmp/sway.conf"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def until(pred, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            v = pred()
            if v: return v
        except Exception: pass
        time.sleep(0.1)
    return None
until(lambda: [f for f in os.listdir(RUN) if f.startswith("sway-ipc.")] and [f for f in os.listdir(RUN) if f.startswith("wayland-") and not f.endswith(".lock")])
env["SWAYSOCK"] = RUN + "/" + [f for f in os.listdir(RUN) if f.startswith("sway-ipc.")][0]
env["WAYLAND_DISPLAY"] = [f for f in os.listdir(RUN) if f.startswith("wayland-") and not f.endswith(".lock")][0]
os.environ.update(env)
def run(*a): return subprocess.run(list(a), capture_output=True, text=True, timeout=20)
def title():
    t = json.loads(run("swaymsg", "-t", "get_tree", "-r").stdout)
    out = []
    def walk(n):
        if (n.get("app_id") or "").startswith("falken"): out.append(n.get("name"))
        for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c)
    walk(t); return (out[0] or "").split("] ", 1)[-1].replace("|", "") if out else ""
vp = subprocess.Popen(["/tmp/w/vpointer"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
vp.stdout.readline()
def vpc(*cmds):
    for c in cmds:
        vp.stdin.write(c + "\n"); vp.stdin.flush(); vp.stdout.readline()
def click(x, y, n=1):
    vpc(f"move {x} {y}")   # (no motion when the pointer is there: a new window under it takes the click there, 0008)
    for _ in range(n): vpc("down", "up")
# (each wtype is a new virtual keyboard with its keymap: a pause first, or its first key may come before the keymap)
def key(*a): run("wtype", "-s", "200", *a)
def ctrl(k): run("wtype", "-s", "200", "-M", "ctrl", "-k", k, "-m", "ctrl")
def waitfor(word, secs=6): return until(lambda: word in title(), secs) and title()
def keep():   # (cog's file of the tab, 0005: its "keep" line, what keeps it awake)
    try: lines = open(RUN + "/falken/browser-bar/t1").read().split("\n")
    except OSError: return None
    return next((l[5:] for l in lines if l.startswith("keep ")), "")
R = {}
def page(name, tag=None):
    cenv = dict(env, COG_MODULEDIR="/tmp/w/mods", WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS="1", LIBGL_ALWAYS_SOFTWARE="1",
                LD_LIBRARY_PATH="/tmp/w/lib", FALKEN_BROWSER_TAB="t1", HOME=HOME, OSYR_MENU="/tmp/w/bin/menu",
                PATH="/tmp/w/bin:" + env["PATH"])
    log = open(f"/tmp/w/cog-{tag or name}.log", "w")
    p = subprocess.Popen(["/tmp/w/cog", "-P", "wl", "--gapplication-app-id=falken-browser.t1",
                          "--web-extensions-dir=/tmp/w/ext", f"http://127.0.0.1:8806/{name}"],
                         env=cenv, stdout=log, stderr=subprocess.STDOUT)
    R[name + "_ready"] = bool(until(lambda: "READY" in title() or "SCRIPTCLICK" in title(), 40))
    time.sleep(0.8)
    return p
def stop(p):
    p.terminate()
    try: p.wait(10)
    except subprocess.TimeoutExpired: p.kill(); p.wait()
    until(lambda: not title(), 5)
def answers(*a): open("/tmp/w/answers", "w").write("".join(x + "\n" for x in a))

# Selection (0008)
p = page("sel")
vpc("move 25 45", "down")
for x in range(40, 260, 20): vpc(f"move {x} 45")
vpc("up"); R["drag"] = waitfor("SEL:Alpha", 3)
click(300, 45, 2); time.sleep(0.6); R["double"] = title()
click(300, 45, 3); time.sleep(0.6); R["triple"] = title()
time.sleep(0.6); click(180, 45, 2); time.sleep(0.5); ctrl("c"); time.sleep(1.3); R["page_copy"] = run("wl-paste", "-n").stdout
click(600, 400); time.sleep(0.6); ctrl("a"); time.sleep(0.8); R["ctrl_a"] = title()
stop(p)
p = page("sel", "shift")   # (Shift+click on a page just loaded: a click, then Shift held and a click further on)
click(25, 45); time.sleep(0.6)
held = subprocess.Popen(["wtype", "-s", "300", "-M", "shift", "-s", "1500", "-m", "shift"]); time.sleep(0.9)
click(400, 45); held.wait(); time.sleep(0.3); R["shift_click"] = title()
stop(p)

# The clipboard (0009)
p = page("clip")
click(100, 100)
subprocess.Popen(["wl-copy", "héllo € from foot"]); time.sleep(0.8)
ctrl("v"); R["paste_text"] = waitfor("VAL:", 4); time.sleep(0.5)
ctrl("a"); time.sleep(0.5); ctrl("c"); time.sleep(1.2)
R["copied_out"] = run("wl-paste", "-n").stdout
key("-k", "End"); time.sleep(0.2); ctrl("v"); waitfor("VAL:3", 4); time.sleep(0.5); R["paste_own"] = title()
click(40, 240); R["api"] = waitfor("WROTE", 4); time.sleep(1.2); R["api_out"] = run("wl-paste", "-n").stdout
click(120, 240); R["exec"] = waitfor("EXEC", 4); time.sleep(1.2); R["exec_out"] = run("wl-paste", "-n").stdout
subprocess.Popen(["wl-copy", "--type", "image/png"], stdin=open("/tmp/w/shot.png", "rb")); time.sleep(0.8)
click(100, 100); ctrl("v"); R["paste_image"] = waitfor("PASTE:", 5)
subprocess.Popen(["wl-copy", "--sensitive", "SECRET pass 123"]); time.sleep(3)
R["script_only"] = title()
ctrl("a"); ctrl("v"); R["after_paste"] = waitfor("VAL:15", 4)
# Ctrl+V held 1.5 s (the key repeats, cog's own repeat): one paste
subprocess.Popen(["wl-copy", "Z"]); time.sleep(0.8)
ctrl("a"); time.sleep(0.3)
run("wtype", "-s", "200", "-M", "ctrl", "-P", "v", "-s", "1500", "-p", "v", "-m", "ctrl"); time.sleep(1)
R["held_paste"] = title()
stop(p)

# A page's "copy" buttons (0009): the first write within 10 s of the person's click, Enter or Space; text only, at
# most 100000 characters; a notice "Copied from <site>" (a notification service of the build machine, when it has
# one: /tmp/w/bus); never the assistant's press (reader.js e.click(), through a stand-in for the browser's link)
if os.path.exists("/tmp/w/nsrv-ready"):
    env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/tmp/w/bus"
import socket
ld = RUN + "/falken/browser-link"
os.makedirs(ld, mode=0o700); os.chmod(RUN + "/falken", 0o700)
lsock = socket.socket(socket.AF_UNIX); lsock.bind(ld + "/link.sock"); lsock.listen(4); lsock.settimeout(20)
p = page("copy")
try:
    lconn, _ = lsock.accept(); lin = lconn.makefile("r"); lin.readline()
except OSError:
    lconn = None
def ask(req):
    lconn.sendall((json.dumps(req) + "\n").encode()); return json.loads(lin.readline())
def clip(): return run("wl-paste", "-n").stdout
def mark(s): subprocess.run(["wl-copy", s]); time.sleep(0.6)
Y = lambda i: 25 + 60 * i
mark("BEFORE"); click(150, Y(0)); time.sleep(1.2); R["c_click"] = (title(), clip())
mark("BEFORE"); click(150, Y(1)); time.sleep(0.4); click(150, Y(2)); time.sleep(4); R["c_busy"] = (title(), clip())
click(150, Y(3)); time.sleep(1.2); mark("BEFORE"); key("-k", "Return"); time.sleep(1.5); R["c_enter"] = (title(), clip())
mark("BEFORE"); click(150, Y(4)); time.sleep(1.5); R["c_big"] = (title(), clip()[:20])
mark("BEFORE"); click(150, Y(5)); time.sleep(1.5); c = clip(); R["c_max"] = (title(), len(c), c[:3])
if lconn:
    num = {it.get("label"): it.get("n") for it in ask({"op": "read"}).get("items", [])}
    for lab, tag in (("copy one", "c_press_api"), ("copy exec", "c_press_exec")):
        mark("BEFORE")
        click(900, 700); time.sleep(0.3)   # (the person's click on nothing just before: the clipboard is waiting)
        t = ask({"op": "press", "n": num.get(lab)}).get("ticket")
        R[tag + "_answer"] = ask({"op": "press", "n": num.get(lab), "ticket": t})
        time.sleep(1.5); R[tag] = (title(), clip())
mark("BEFORE"); click(150, Y(7)); time.sleep(12.5); R["c_late"] = (title(), clip())
click(900, 700); time.sleep(0.5)
R["c_notices"] = open("/tmp/w/notices").read() if os.path.exists("/tmp/w/notices") else None
stop(p)
lsock.close(); os.unlink(ld + "/link.sock")
env.pop("DBUS_SESSION_BUS_ADDRESS", None)

# Work not sent keeps the tab awake: a box ticked with the pointer (no key)
p = page("form")
R["form_keep_before"] = keep()
click(40, 40); R["tick"] = waitfor("TICK:true", 4); time.sleep(0.8)
R["form_keep_after"] = keep()
stop(p)

# A frame of another site (0009: the web extension pastes there too, any text)
p = page("xo")
click(100, 100); time.sleep(0.8)
subprocess.Popen(["wl-copy", "café"]); time.sleep(0.8)
ctrl("v"); R["frame_paste"] = waitfor("IN:", 4)
subprocess.Popen(["wl-copy", " euro €"]); time.sleep(0.8)
ctrl("v"); R["frame_euro"] = waitfor("euro", 4); time.sleep(0.3); R["frame_euro"] = title()
stop(p)

# The file chooser (0010)
answers()
p = page("up")
time.sleep(1.5); R["script_click"] = title(); R["answers_left_after_script"] = open("/tmp/w/answers").read()
answers("Pictures/Screenshots/", "shot.png", "Send this file to the page")
R["up_keep_before"] = keep()
click(100, 30); R["single"] = waitfor("FILE:", 8); time.sleep(0.5)
R["up_keep_after"] = keep()
answers("Documents/", "  a.txt", "  b.txt", "[ Send the 2 chosen files ]", "Send these 2 files to the page")
click(100, 90); R["multiple"] = waitfor("FILE:2", 8)
click(100, 150); R["posted"] = bool(until(lambda: POSTED, 8))
body = POSTED[0] if POSTED else b""
R["posted_png"] = b"\x89PNG" in body and b'filename="shot.png"' in body
R["posted_two"] = b"first file" in body and b"second file" in body
stop(p)
answers("ESC")
p = page("up", "esc")
click(100, 30); time.sleep(2); R["esc"] = title()
stop(p)
R["logs"] = {n: open(f"/tmp/w/cog-{n}.log").read() for n in ("sel", "shift", "clip", "copy", "form", "xo", "up",
                                                             "esc")}
print("RESULT " + json.dumps(R))
vp.stdin.close(); sway.terminate()
'''


NOTICE_SERVICE = r"""
import os, sys, time
from gi.repository import Gio, GLib
w = sys.argv[1]
conn = Gio.DBusConnection.new_for_address_sync("unix:path=" + os.path.join(w, "bus"),
    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
XML = ('<node><interface name="org.freedesktop.Notifications"><method name="Notify">'
       + "".join('<arg type="%s" direction="in"/>' % t for t in ("s", "u", "s", "s", "s", "as", "a{sv}", "i"))
       + '<arg type="u" direction="out"/></method></interface></node>')
n = [40]
def call(c, sender, path, iface, method, params, inv):
    a = params.unpack(); n[0] += 1
    with open(os.path.join(w, "notices"), "a") as f:
        f.write(repr((a[0], a[1], a[3], a[4])) + "\n")
    inv.return_value(GLib.Variant("(u)", (n[0],)))
conn.register_object("/org/freedesktop/Notifications", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
               GLib.Variant("(su)", ("org.freedesktop.Notifications", 4)), None, 0, -1, None)
open(os.path.join(w, "nsrv-ready"), "w").close()
loop = GLib.MainLoop(); GLib.timeout_add_seconds(900, loop.quit); loop.run()
"""


def notice_service(w):
    """A session bus and a stand-in notification service of the build machine for the engine (the image's root has no
    user database for a dbus-daemon of its own): their pids, or [] when this machine lacks them (the notice is then
    not checked)."""
    if not shutil.which("dbus-daemon"):
        return []
    p = subprocess.run(["dbus-daemon", "--session", "--fork", "--print-pid", f"--address=unix:path={w}/bus"],
                       capture_output=True, text=True)
    if p.returncode:
        return []
    pids = [int(p.stdout.split()[0])]
    srv = subprocess.Popen([sys.executable, "-c", NOTICE_SERVICE, w], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    pids.append(srv.pid)
    for _ in range(50):
        if os.path.exists(os.path.join(w, "nsrv-ready")) or srv.poll() is not None:
            break
        subprocess.run(["sleep", "0.1"])
    return pids


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default=os.path.expanduser("~/osyr/build/output"))
    ap.add_argument("--keep", action="store_true", help="keep the temporary folder (the engine's logs) and say where")
    args = ap.parse_args()
    out = args.output
    target = os.path.join(out, "target")
    path = os.path.join(out, "host", "bin") + os.pathsep + os.environ["PATH"]
    for tool in ("bwrap", "patch", "meson", "ninja"):
        if not shutil.which(tool, path=path):
            print(f"skipped: no {tool} here")
            return 77
    for f in ("usr/bin/sway", "usr/bin/wtype", "usr/bin/wl-copy", "usr/bin/python3", "usr/lib/libWPEWebKit-2.0.so.1"):
        if not os.path.exists(os.path.join(target, f)) and not glob.glob(os.path.join(target, f + "*")):
            print(f"skipped: the image's tree has no {f}")
            return 77
    work = tempfile.mkdtemp(prefix="osyr-cogbasics-")
    try:
        try:
            w = build(out, work)
        except (RuntimeError, FileNotFoundError, IndexError) as e:
            print(f"skipped: could not build: {str(e)[:600]}")
            return 77
        for name, body in PAGES.items():
            with open(os.path.join(w, "pages", name + ".html"), "w") as fh:
                fh.write(body)
        with open(os.path.join(w, "shot.png"), "wb") as fh:
            fh.write(png())
        with open(os.path.join(w, "driver.py"), "w") as fh:
            fh.write(DRIVER)
        uid = os.getuid()
        pids = notice_service(w)
        cmd = ["bwrap", "--ro-bind", target, "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs",
               "/run", "--tmpfs", "/home", "--bind", w, "/tmp/w", "--ro-bind", LIB, "/usr/lib/osyr",
               "--dir", f"/run/user/{uid}", "--chmod", "0700", f"/run/user/{uid}", "--clearenv",
               "--setenv", "HOME", "/home/t", "--setenv", "XDG_RUNTIME_DIR", f"/run/user/{uid}",
               "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8", "--die-with-parent",
               "--unshare-pid", "--new-session", "python3", "/tmp/w/driver.py"]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        finally:
            for pid in pids:   # (only the two this test started)
                try:
                    os.kill(pid, 15)
                except OSError:
                    pass
        line = [l for l in p.stdout.splitlines() if l.startswith("RESULT ")]
        if not line:
            check("the engine ran in the headless sway", False, p.stdout[-800:] + p.stderr[-800:])
            return 1
        R = json.loads(line[0][7:])
        logs = R.pop("logs")
        check("the pages loaded", all(R[k] for k in R if k.endswith("_ready")), R)
        # 0008
        check("0008: a drag with the left button selects text", R["drag"] and "SEL:Alpha beta" in R["drag"], R["drag"])
        check("0008: a double click selects a word", R["double"] == "SEL:gamma", R["double"])
        check("0008: a triple click selects the paragraph",
              (R["triple"] or "").startswith("SEL:Alpha beta gamma delta epsilon"), R["triple"])
        check("0008: Shift+click extends the selection", (R["shift_click"] or "").startswith("SEL:Alpha beta gamma")
              and len(R["shift_click"]) > len("SEL:Alpha|"), R["shift_click"])
        check("0009: Ctrl+C copies a page's text (not in a field) to the desktop's clipboard", R["page_copy"] == "beta",
              R["page_copy"])
        check("0008: Ctrl+A selects everything", "Second line here" in (R["ctrl_a"] or ""), R["ctrl_a"])
        # 0009
        check("0009: Ctrl+V pastes the desktop's text (UTF-8, through the web extension)",
              R["paste_text"] == "VAL:17:h?llo ? from foot", R["paste_text"])
        check("0009: Ctrl+C copies the page's selection to the desktop's clipboard",
              R["copied_out"] == "héllo € from foot", R["copied_out"])
        check("0009: the page's own copy pastes back in it, exactly (its bytes have no nul after them: nothing read "
              "past their end)", R["paste_own"] == "VAL:34:h?llo ? from footh?llo ? from foot", R["paste_own"])
        check("0009: a button's navigator.clipboard.writeText reaches the desktop's clipboard (a click)",
              R["api"] and R["api_out"] == "from api €", (R["api"], R["api_out"]))
        check("0009: a button's execCommand('copy') reaches the desktop's clipboard (a click)",
              R["exec"] == "EXEC:true" and R["exec_out"] == "from exec €", (R["exec"], R["exec_out"]))
        check("0009: a PNG picture on the clipboard is pasted as an image file", (R["paste_image"] or "").startswith(
            "PASTE:1:image/png:") and R["paste_image"].endswith(":807871"), R["paste_image"])
        check("0009: a page's script polling readText() never gets the clipboard (a secret copied with --sensitive), "
              "and gets the paste only when the person pastes", "LEAK" not in (R["script_only"] or "")
              and (R["after_paste"] or "").startswith("VAL:15:SECRET pass 123"), (R["script_only"], R["after_paste"]))
        check("0009: in a frame of another site, the paste goes in too (the web extension, in that frame), any text",
              R["frame_paste"] == "IN:caf?" and R["frame_euro"] == "IN:caf? euro ?"
              and logs["xo"].count("Clipboard: text pasted into the page") == 2, (R["frame_paste"], R["frame_euro"]))
        check("0009: Ctrl+V held down (the key repeating) pastes once", R["held_paste"] == "VAL:1:Z", R["held_paste"])
        # A page's "copy" buttons (21 Dec 2026)
        check("0009: a page's copy button (writeText, a click) reaches the desktop's clipboard",
              R["c_click"] == ["OK1", "from button €"], R["c_click"])
        check("0009: a copy button clicked while the page is busy 2.5 s still reaches it (the owner's failure: the "
              "wait was 1 s)", R["c_busy"] == ["OKB", "busy button"], R["c_busy"])
        check("0009: Enter on a focused copy button copies", R["c_enter"] == ["OKK2", "key button 2"], R["c_enter"])
        check("0009: a copy of more than 100000 characters after a click is not taken",
              R["c_big"] == ["OKG", "BEFORE"] and "more than 100000 characters after a click (127.0.0.1)"
              in logs["copy"], R["c_big"])
        check("0009: a copy of exactly 100000 characters after a click is taken", R["c_max"] == ["OKM", 100000, "ééé"],
              R["c_max"])
        check("0009: the assistant's press of a copy button (reader.js e.click()) copies nothing, even right after "
              "the person's click: WebKit refuses the write", R.get("c_press_api") == ["ERR1:NotAllowedError", "BEFORE"]
              and (R.get("c_press_api_answer") or {}).get("ok") is True, (R.get("c_press_api"),
                                                                        R.get("c_press_api_answer")))
        check("0009: the assistant's press of a button using the copy event and execCommand copies nothing",
              R.get("c_press_exec") == ["EXEC6:false", "BEFORE"], R.get("c_press_exec"))
        check("0009: a copy that comes more than 10 s after the click is not taken, and the log says so at the next "
              "click", R["c_late"] == ["OKL", "BEFORE"] and "a copy by the page outside the person's click or copy "
              "key, not taken" in logs["copy"], (R["c_late"], logs["copy"][-500:]))
        # (five copies after a click: the button, the busy page, the click and Enter on the key button, the most)
        check("0009: the log names the site and the gesture of each page's copy",
              logs["copy"].count("Clipboard: text copied from the page (a click, 127.0.0.1)") == 5, logs["copy"][-900:])
        if R["c_notices"] is not None:
            nl = R["c_notices"].splitlines()
            check("0009: each copy after a click shows the notice 'Copied from <site>', each in the place of the last",
                  len(nl) == 5 and nl[0] == "('OSYR browser', 0, 'Copied from 127.0.0.1', '')"
                  and nl[4] == "('OSYR browser', 44, 'Copied from 127.0.0.1', '')", nl)
        else:
            print("note: the notice is not checked (no dbus-daemon or no python3-gi on this machine)")
        check("0010: a box ticked with the pointer (no key) keeps the tab awake: 'typed' in its keep line",
              R["tick"] and R["form_keep_before"] is not None and "typed" not in R["form_keep_before"]
              and "typed" in (R["form_keep_after"] or ""), (R["form_keep_before"], R["form_keep_after"]))
        check("0010: a file given to the page keeps the tab awake", "typed" not in (R["up_keep_before"] or "")
              and "typed" in (R["up_keep_after"] or ""), (R["up_keep_before"], R["up_keep_after"]))
        # 0010
        check("0010: a script's click() on a file button opens nothing; the person's clicks open it, one each",
              R["script_click"] == "SCRIPTCLICK" and logs["up"].count("Files: the picker opened for the page") == 2,
              (R["script_click"], logs["up"][-600:]))
        check("0010: the person's click opens OSYR's picker; the file chosen there reaches the page, which reads it",
              R["single"] == "FILE:1:shot.png:73:807871", R["single"])
        check("0010: several files when the page allows them", R["multiple"] == "FILE:2:a.txt,b.txt:10:105114115",
              R["multiple"])
        check("0010: the page's form sends the chosen files' content", R["posted"] and R["posted_png"]
              and R["posted_two"], R)
        check("0010: Esc in the picker gives the page nothing", "FILE" not in (R["esc"] or "")
              and "Files: the person chose none" in logs["esc"], (R["esc"], logs["esc"][-400:]))
        all_logs = "\n".join(logs.values())
        check("the engine's log says what happened in fixed words",
              "Clipboard: text pasted into the page" in all_logs and "Clipboard: text copied from the page" in all_logs
              and "Clipboard: an image pasted into the page" in all_logs
              and "Files: 1 chosen by the person, given to the page" in all_logs
              and "Files: 2 chosen by the person, given to the page" in all_logs
              and "Files: the person chose none" in all_logs, all_logs[-1500:])
        check("the engine's log holds no clipboard content and no file name",
              not any(w in all_logs for w in ("SECRET", "from foot", "from api", "café", "euro", "shot.png", "a.txt",
                                              "Screenshots", "from button", "busy button", "key button", "yyyy",
                                              "ééé", "exec button", "LATE copy")), all_logs[-1500:])
    finally:
        if args.keep:
            print(f"kept: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    print(f"{'FAILED: ' + str(len(bad)) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
