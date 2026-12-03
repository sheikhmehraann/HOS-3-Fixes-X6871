#!/usr/bin/env python3
"""Set the real stock Infinix X6851B fingerprint and security patch in a build.prop.

Stock fingerprint supplied by the device owner:
    Infinix/X6851B-OP/Infinix-X6851B:15/AP3A.240905.015.A2/170008:user/release-keys

Security patch is deliberately NOT changed to the stock 2026-05-01 value: doing
so breaks Keymint keyblob upgrade and hangs the boot (see PATCH note below).

Play Integrijy's DEVICE verdict expects the fingerprint reported by the ROM to
match a Google-certified build for the actual hardware. The port had all
partition fingerprints unified to a Xiaomi `aristotle/missi` GSI build and a
newer 2026-08-01 patch, which does not match this device's certified identity.

Usage:
    python patch_stock_identity_x6851b.py <build.prop> [build.prop ...]
"""

import re
import sys

FP = "Infinix/X6851B-OP/Infinix-X6851B:15/AP3A.240905.015.A2/170008:user/release-keys"

# DO NOT set the stock 2026-05-01 patch level here. Live test (2026-12-03):
# downgrading ro.build.version.security_patch / ro.vendor.build.security_patch
# from 2026-08-01 to 2026-05-01 made keystore2 keyblob upgrade fail with
# Error::Km(INVALID_ARGUMENT), vold could not prepare /data/data (read-only),
# odsignd never set odsign.key.done, and init hung on the boot logo for ~18 min.
# Keep the GSI's 2026-08-01 patch while spoofing only the stock fingerprint.
PATCH = None

FINGERPRINT_KEYS = re.compile(r"^ro\.[a-z0-9_.]*\.?build\.fingerprint$|^ro\.build\.fingerprint$")
PATCH_KEYS = re.compile(r"^ro\.(build\.version|vendor\.build)\.security_patch$")


def patch(path: str) -> None:
    with open(path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()
    changed_fp = changed_patch = 0
    out = []
    for line in lines:
        key = line.split("=", 1)[0].strip()
        if FINGERPRINT_KEYS.match(key):
            out.append("%s=%s" % (key, FP))
            changed_fp += 1
        elif PATCH_KEYS.match(key) and PATCH is not None:
            out.append("%s=%s" % (key, PATCH))
            changed_patch += 1
        else:
            out.append(line)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    print("%s: %d fingerprint, %d patch" % (path, changed_fp, changed_patch))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: %s <build.prop> [build.prop ...]" % sys.argv[0])
        raise SystemExit(2)
    for p in sys.argv[1:]:
        patch(p)
