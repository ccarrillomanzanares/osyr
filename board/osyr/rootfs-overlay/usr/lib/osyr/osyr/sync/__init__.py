"""Sync between one person's OSYR devices, encrypted on the device (docs/SYNC-PROTOCOL.md).

crypto.py is the primitives (AES-256-GCM, X25519, HKDF-SHA256 through libcrypto), xwing.py the post-quantum
key encapsulation (ML-KEM-768 + X25519, X-Wing; shared with the private calls), keys.py the sync key, item names,
sealed items, pairing and key rotation. Standard library plus ctypes.
"""
