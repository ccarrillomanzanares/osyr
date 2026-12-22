#!/usr/bin/env python3
"""OSYR — osyr/wlsec.py (the box's sandboxed Wayland socket) against a stand-in compositor that speaks the few
messages it uses, byte for byte: the registry, bind, create_listener with its two descriptors, the sandbox engine,
the app id, commit and sync. What the real sway does with it (which globals it hides) is checked inside the image
(tests/vm-checks.sh, box-view-wayland-sandboxed); it was also checked on 22 Dec 2026 against the image's own sway 1.12
started headless (docs/SECURITY.md, "The box's view of the session").

Usage: tests/wlsec_cases.py     prints the cases that fail; exit code 1 if any.
"""
import array
import os
import socket
import stat
import struct
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import wlsec  # noqa: E402

TMP = tempfile.mkdtemp(prefix="osyr-wlsec-")


def string(text):
    b = text.encode() + b"\0"
    return struct.pack("=I", len(b)) + b + b"\0" * (-len(b) % 4)


def msg(obj, op, payload=b""):
    return struct.pack("=II", obj, (8 + len(payload)) << 16 | op) + payload


class Compositor(threading.Thread):
    """One client at a time. offer: whether the security-context manager is announced; fail_commit: answer the
    commit with a protocol error, as sway does for a nested context."""

    def __init__(self, path, offer=True, fail_commit=False):
        super().__init__(daemon=True)
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(path)
        self.srv.listen(4)
        self.offer, self.fail_commit = offer, fail_commit
        self.seen, self.fds = [], []

    def run(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            self.serve(conn)

    def serve(self, conn):
        buf, objects = b"", {1: "wl_display"}
        while True:
            data, anc, _f, _a = conn.recvmsg(4096, socket.CMSG_SPACE(8 * 4))
            for level, kind, raw in anc:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    fds = array.array("i")
                    fds.frombytes(raw[:len(raw) - len(raw) % 4])
                    self.fds += list(fds)
            if not data:
                conn.close()
                return
            buf += data
            while len(buf) >= 8:
                obj, word = struct.unpack_from("=II", buf)
                size, op = word >> 16, word & 0xFFFF
                if len(buf) < size:
                    break
                body, buf = buf[8:size], buf[size:]
                kind = objects.get(obj)
                self.seen.append((kind, op, body))
                if kind == "wl_display" and op == 1:   # get_registry
                    (reg,) = struct.unpack("=I", body)
                    objects[reg] = "wl_registry"
                    globs = [(1, "wl_compositor", 6), (2, "xdg_wm_base", 7)]
                    if self.offer:
                        globs.append((9, wlsec.MANAGER, 1))
                    for name, iface, ver in globs:
                        conn.sendall(msg(reg, 0, struct.pack("=I", name) + string(iface) + struct.pack("=I", ver)))
                elif kind == "wl_display" and op == 0:   # sync
                    (cb,) = struct.unpack("=I", body)
                    conn.sendall(msg(cb, 0, struct.pack("=I", 1)))
                elif kind == "wl_registry" and op == 0:   # bind
                    (n,) = struct.unpack_from("=I", body)
                    (ln,) = struct.unpack_from("=I", body, 4)
                    at = 8 + ln + (-ln % 4)
                    _ver, new = struct.unpack_from("=II", body, at)
                    objects[new] = body[8:8 + ln - 1].decode()
                elif kind == wlsec.MANAGER and op == 1:   # create_listener
                    (new,) = struct.unpack("=I", body)
                    objects[new] = "wp_security_context_v1"
                elif kind == "wp_security_context_v1" and op == 4 and self.fail_commit:
                    conn.sendall(msg(1, 0, struct.pack("=II", obj, 1) + string("Nested security contexts are forbidden")))


def main():
    failed, count = [], [0]

    def check(name, ok, detail=""):
        count[0] += 1
        if not ok:
            failed.append(name)
            print(f"FAIL {name}: {str(detail)[:400]}")

    comp_path = os.path.join(TMP, "wayland-1")
    comp = Compositor(comp_path)
    comp.start()
    box_path = os.path.join(TMP, "wayland-0")
    wlsec.sandboxed_socket(comp_path, box_path)
    kinds = [(k, op) for k, op, _ in comp.seen]
    check("asks-in-order", kinds == [("wl_display", 1), ("wl_display", 0), ("wl_registry", 0), (wlsec.MANAGER, 1),
                                     ("wp_security_context_v1", 1), ("wp_security_context_v1", 2),
                                     ("wp_security_context_v1", 4), ("wl_display", 0)], kinds)
    bind = next(b for k, op, b in comp.seen if k == "wl_registry")
    check("binds-the-manager-version-1", struct.unpack_from("=I", bind)[0] == 9 and wlsec.MANAGER.encode() in bind
          and struct.unpack_from("=I", bind, len(bind) - 8)[0] == 1, bind)
    engine = next(b for k, op, b in comp.seen if k == "wp_security_context_v1" and op == 1)
    app = next(b for k, op, b in comp.seen if k == "wp_security_context_v1" and op == 2)
    check("engine-and-app-id", b"org.osyr.box\0" in engine and b"osyr-box\0" in app, (engine, app))
    # the two descriptors: a listening socket at the box's path, and an eventfd (never hangs up: the listener lasts)
    check("two-descriptors", len(comp.fds) == 2, comp.fds)
    if len(comp.fds) == 2:
        lfd, cfd = comp.fds
        lsock = socket.socket(fileno=os.dup(lfd))
        check("listen-fd-listens", lsock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) == 1
              and lsock.getsockname() == box_path)
        lsock.close()
        check("close-fd-is-eventfd", os.readlink(f"/proc/self/fd/{cfd}") == "anon_inode:[eventfd]",
              os.readlink(f"/proc/self/fd/{cfd}"))
        # a client connecting to the box's path reaches the listener the compositor holds
        c = socket.socket(socket.AF_UNIX)
        c.connect(box_path)
        c.close()
        check("box-socket-is-a-socket", stat.S_ISSOCK(os.lstat(box_path).st_mode))
    for fd in comp.fds:
        os.close(fd)
    # a compositor without security contexts: refused, and nothing left at the path
    p2 = os.path.join(TMP, "wayland-2")
    Compositor(p2, offer=False).start()
    try:
        wlsec.sandboxed_socket(p2, os.path.join(TMP, "box2"))
        check("no-manager-refused", False, "no error")
    except wlsec.WaylandError as e:
        check("no-manager-refused", "security contexts" in str(e) and not os.path.lexists(os.path.join(TMP, "box2")), e)
    # a protocol error on commit: raised, nothing left at the path
    p3 = os.path.join(TMP, "wayland-3")
    c3 = Compositor(p3, fail_commit=True)
    c3.start()
    try:
        wlsec.sandboxed_socket(p3, os.path.join(TMP, "box3"))
        check("commit-error-raised", False, "no error")
    except wlsec.WaylandError as e:
        check("commit-error-raised", "Nested" in str(e) and not os.path.lexists(os.path.join(TMP, "box3")), e)
    for fd in c3.fds:
        os.close(fd)
    # a name already there (a link the box's programs put): bind fails, the link is not followed or removed
    os.symlink(os.path.join(TMP, "elsewhere"), os.path.join(TMP, "box4"))
    try:
        wlsec.sandboxed_socket(comp_path, os.path.join(TMP, "box4"))
        check("existing-name-refused", False, "no error")
    except OSError:
        check("existing-name-refused", os.path.islink(os.path.join(TMP, "box4")) and not os.path.lexists(os.path.join(TMP, "elsewhere")))
    # globals_of: what a client is offered
    check("globals-of", wlsec.globals_of(comp_path) == {"wl_compositor", "xdg_wm_base", wlsec.MANAGER})
    # nothing at all listening: an OSError, as the box's code expects
    try:
        wlsec.sandboxed_socket(os.path.join(TMP, "nobody"), os.path.join(TMP, "box5"))
        check("no-compositor", False, "no error")
    except OSError:
        check("no-compositor", not os.path.lexists(os.path.join(TMP, "box5")))

    print(f"{count[0] - len(failed)}/{count[0]} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
