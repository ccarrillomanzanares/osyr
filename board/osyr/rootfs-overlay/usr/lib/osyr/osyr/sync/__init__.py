"""Sync between one person's OSYR devices, encrypted on the device (docs/SYNC-PROTOCOL.md).

crypto.py is the primitives (AES-256-GCM, X25519, HKDF-SHA256 through libcrypto), keys.py the
sync key, item names, sealed items, pairing and key rotation. Standard library plus ctypes.
"""
