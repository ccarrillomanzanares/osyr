"""Tests only, never in the image: the image's libcrypto for the suites on a machine whose OpenSSL is older.

When this machine's OpenSSL is older than 3.5 (Ubuntu 24.04 of the night test has 3.0: no ML-KEM-768 for the sync and
the calls, no Argon2 for the vault and the home key; 26 checks failed for that alone, 18 Dec 2026), tests/run.py
makes a throwaway virtual environment for the suites whose site-packages hold this module and a .pth file that imports
it. Every Python started from that environment imports it at start, also with -I (which ignores PYTHONPATH but not
site-packages: the vault, the call daemons and some suites start the product's Python that way), and
ctypes.util.find_library("crypto") then answers the image's libcrypto named by OSYR_TEST_IMAGE_LIBCRYPTO. So the
product's own lookup (osyr/sync/crypto.py, osyr/passwords/ossl.py) loads it without knowing: the product reads no
variable for this.

What it does not reach: a program that is not that environment's Python (e.g. a `#!/usr/bin/python3 -I` script run
by its path). LD_LIBRARY_PATH is not used: the image's OpenSSL has no engines, and the machine's ssh-keygen and
openssl stopped with it.
"""
import os


def _install():
    path = os.environ.get("OSYR_TEST_IMAGE_LIBCRYPTO") or ""
    if not (os.path.isabs(path) and os.path.exists(path)):
        return
    import ctypes.util
    real = ctypes.util.find_library

    def find_library(name):
        return path if name == "crypto" else real(name)
    ctypes.util.find_library = find_library


_install()
