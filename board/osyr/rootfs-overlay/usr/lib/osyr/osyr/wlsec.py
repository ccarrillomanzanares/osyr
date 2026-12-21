"""A Wayland socket for programs that OSYR does not trust with the whole desktop (the box's).

sway (1.9 and later; OSYR's is 1.12) takes part in the Wayland "security context" protocol
(wp_security_context_v1): a client of its own (this module, for a moment) hands it a listening socket, and every
program that connects through that socket is marked as sandboxed. sway then hides from such programs the
privileged protocols (sway/server.c, is_privileged): typing and moving the pointer for the person
(virtual-keyboard, virtual-pointer), taking pictures of the screen (screencopy, export-dmabuf, ext image capture),
reading and setting the clipboard without being in front (data-control), the list of every window and acting on
them (foreign-toplevel), input methods, layer-shell surfaces (panels and overlays above everything), the lock
screen, gamma, outputs and workspaces. A program still opens its own windows, reads the keys typed into them, and
uses the clipboard as any program does: only when it has the focus.

Written in Python on the bare wire protocol (no library: none is in the image for this), only the few messages
needed: the registry, bind, create_listener with its two descriptors, set_sandbox_engine, set_app_id, commit, sync.
The listening socket lives until sway ends: the "close" descriptor sway is given is an eventfd, which never hangs up
(sway stops a listener only when that descriptor hangs up or the socket fails).
"""
import array
import os
import socket
import struct

MANAGER = "wp_security_context_manager_v1"
ENGINE = "org.osyr.box"
DISPLAY = 1   # wl_display's object id


class WaylandError(Exception):
    pass


def _message(obj, opcode, payload=b""):
    return struct.pack("=II", obj, (8 + len(payload)) << 16 | opcode) + payload


def _string(text):
    b = text.encode() + b"\0"
    return struct.pack("=I", len(b)) + b + b"\0" * (-len(b) % 4)


def _read_string(body, at):
    (n,) = struct.unpack_from("=I", body, at)
    text = body[at + 4:at + 4 + n].rstrip(b"\0").decode(errors="replace")
    return text, at + 4 + n + (-n % 4)


class _Connection:
    def __init__(self, path, timeout):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        self.sock.settimeout(timeout)
        try:
            self.sock.connect(path)
        except OSError:
            self.sock.close()
            raise
        self.buf = b""
        self.next = 2

    def new_id(self):
        self.next += 1
        return self.next - 1

    def send(self, data, fds=()):
        if fds:
            self.sock.sendmsg([data], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))])
        else:
            self.sock.sendall(data)

    def read(self):
        """The next event: (object, opcode, body). Descriptors that come with events are closed (none expected)."""
        while True:
            if len(self.buf) >= 8:
                obj, word = struct.unpack_from("=II", self.buf)
                size = word >> 16
                if size < 8:
                    raise WaylandError("bad message from the compositor")
                if len(self.buf) >= size:
                    body, self.buf = self.buf[8:size], self.buf[size:]
                    return obj, word & 0xFFFF, body
            data, anc, _flags, _addr = self.sock.recvmsg(65536, socket.CMSG_SPACE(16 * 4))
            for level, kind, raw in anc:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    fds = array.array("i")
                    fds.frombytes(raw[:len(raw) - len(raw) % fds.itemsize])
                    for fd in fds:
                        os.close(fd)
            if not data:
                raise WaylandError("the compositor closed the connection")
            self.buf += data

    def roundtrip(self, registry=None):
        """Sends wl_display.sync and reads until its answer. Returns the globals the registry announced on the way
        ({interface: (name, version)}). A protocol error is raised."""
        found = {}
        cb = self.new_id()
        self.send(_message(DISPLAY, 0, struct.pack("=I", cb)))
        while True:
            obj, op, body = self.read()
            if obj == DISPLAY and op == 0:   # wl_display.error
                _o, code = struct.unpack_from("=II", body)
                text, _ = _read_string(body, 8)
                raise WaylandError(f"protocol error {code}: {text}")
            if registry is not None and obj == registry and op == 0:   # wl_registry.global
                (name,) = struct.unpack_from("=I", body)
                iface, at = _read_string(body, 4)
                (version,) = struct.unpack_from("=I", body, at)
                found[iface] = (name, version)
            if obj == cb and op == 0:   # wl_callback.done
                return found

    def close(self):
        self.sock.close()


def globals_of(path, timeout=5):
    """The interfaces a client connecting to the socket at path is offered (for checks)."""
    c = _Connection(path, timeout)
    try:
        reg = c.new_id()
        c.send(_message(DISPLAY, 1, struct.pack("=I", reg)))
        return set(c.roundtrip(reg))
    finally:
        c.close()


def sandboxed_socket(compositor, path, app_id="osyr-box", timeout=5):
    """Makes a socket at path (which must not exist) whose clients sway treats as sandboxed. compositor: the path
    of the session's own Wayland socket. Raises WaylandError (the compositor has no security contexts, or refused)
    or OSError; on failure nothing is left at path."""
    c = _Connection(compositor, timeout)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
    keep = os.eventfd(0, os.EFD_CLOEXEC)
    made = False
    try:
        reg = c.new_id()
        c.send(_message(DISPLAY, 1, struct.pack("=I", reg)))
        offered = c.roundtrip(reg)
        if MANAGER not in offered:
            raise WaylandError("the compositor does not offer security contexts (" + MANAGER + ")")
        name, _version = offered[MANAGER]
        manager = c.new_id()
        c.send(_message(reg, 0, struct.pack("=I", name) + _string(MANAGER) + struct.pack("=II", 1, manager)))
        listener.bind(path)
        made = True
        os.chmod(path, 0o600)
        listener.listen(64)
        context = c.new_id()
        c.send(_message(manager, 1, struct.pack("=I", context)), fds=(listener.fileno(), keep))
        c.send(_message(context, 1, _string(ENGINE)) + _message(context, 2, _string(app_id))
               + _message(context, 4))
        c.roundtrip()
        made = False   # (kept: it is sway's now)
    finally:
        listener.close()
        os.close(keep)
        c.close()
        if made:
            try:
                os.unlink(path)
            except OSError:
                pass
