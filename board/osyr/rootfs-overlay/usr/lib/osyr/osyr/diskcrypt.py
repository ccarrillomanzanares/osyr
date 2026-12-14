"""OSYR — the one set of disk encryption parameters (docs/SECURITY-PLAN.md 3.2; docs/MULTIUSER-PLAN.md, encryption).

Everything that makes or checks an encrypted volume or key slot takes its parameters from here: osyr-install (the
/home volume and its recovery key slot), osyr security status (boot.disk_encryption_strong) and, later, the per-person
keys of several people's homes. Change them here and nowhere else.

argon2id's memory and time are NOT fixed: cryptsetup measures the computer when the key slot is made (about 2 s of
unlocking) and caps the memory by its RAM, so a 4 GB laptop from 2014 can still open it. Fixed values, if ever
chosen, must first be measured on the slowest supported laptop (the AMD A8 one): set PBKDF_MEMORY_KIB and
PBKDF_TIME_MS then, and every user of luks_options() follows.
"""

LUKS_TYPE = "luks2"
CIPHER = "aes-xts-plain64"
KEY_BITS = 512                 # XTS splits it: AES-256 for the data
PBKDF = "argon2id"
PBKDF_MEMORY_KIB = None        # None: cryptsetup's own choice, capped by the RAM (to be measured on the A8 laptop)
PBKDF_TIME_MS = None           # None: cryptsetup's default unlock time (2 s for LUKS2)


def pbkdf_options():
    """cryptsetup options for a new key slot (luksFormat, luksAddKey)."""
    out = ["--pbkdf", PBKDF]
    if PBKDF_MEMORY_KIB:
        out += ["--pbkdf-memory", str(PBKDF_MEMORY_KIB)]
    if PBKDF_TIME_MS:
        out += ["--iter-time", str(PBKDF_TIME_MS)]
    return out


def format_options():
    """cryptsetup luksFormat options for a new volume."""
    return ["--type", LUKS_TYPE, "--cipher", CIPHER, "--key-size", str(KEY_BITS), *pbkdf_options()]
