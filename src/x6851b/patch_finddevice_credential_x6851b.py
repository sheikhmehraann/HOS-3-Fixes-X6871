#!/usr/bin/env python3
"""Stubble DeviceCredentialTZ.provision() in an already-patched FindDevice.apk.

Live crash (2026-12-03, Infinix X6851B HyperOS 3):
    FATAL EXCEPTION: Find device background executor thread #1
    java.lang.NullPointerException: URLEncoder.encode(null)
      at RequestManagerUnion.encodeGetParamsToUrl(RequestManagerUnion.java:499)
      at ServerProtocol.key(ServerProtocol.java:217)
      at FindDeviceMTServiceKeyProvider.getKey
      at MTService.reprovisionViaServer
      at DeviceCredentialTZ.provision(DeviceCredentialTZ.java:66)
      at DeviceCredentialManagerUnion.updateDeviceCredentialUpdateTypeLocked
      at FindDeviceStatusManagerService$ServiceBinder$2.call

FindDevice is already neutered by src/patch_finddevice.py (jobs, HIDL loops and
broadcast receivers stubbed); this second pass removes the remaining TZ/EID
credential-provisioning path that still fires on Settings/MiAccount binder
calls and passes a null key to URLEncoder.

Offset is for the APK already carrying the 17 hooks from patch_finddevice.py:
    classes.dex code_item 0x18AE5C (insns at 0x18AE6C, tries=0, insns_size=27)
    71 00 9b 35 00 00  (invoke-virtual) -> 12 00 0f 00 00 00 (return false + nop)
    The method returns boolean; returning void makes ART throw VerifyError.

Usage:
    python patch_finddevice_credential_x6851b.py <in_FindDevice.apk> <out_FindDevice.apk>
"""

import hashlib
import os
import shutil
import struct
import sys
import zipfile
import zlib

DEX_OFF = 0x18AE6C
ORIG = bytes.fromhex("71 00 9b 35 00 00")
REPL = bytes.fromhex("12 00 0f 00 00 00")


def patch(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd < 0:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)
    if buf[cd_off - 16:cd_off] != b"APK Sig Block 42":
        raise ValueError("APK Signing Block not found")

    entry = None
    p = cd_off
    while p < cd_off + cd_size:
        if buf[p:p + 4] != b"PK\x01\x02":
            raise ValueError("invalid CD header")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46:p + 46 + nlen].decode("utf-8")
        if name == "classes.dex":
            entry = (p, comp, crc, csz, usz, lh_off)
        p += 46 + nlen + elen + clen
    if entry is None:
        raise ValueError("classes.dex not found")

    cd_pos, comp, old_crc, csz, usz, lh_off = entry
    if comp != 0 or csz != usz:
        raise ValueError("expected stored classes.dex")
    lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
    dex_start = lh_off + 30 + lh_nlen + lh_elen
    dex = bytearray(buf[dex_start:dex_start + usz])
    if dex[:4] != b"dex\n":
        raise ValueError("bad dex magic")

    cur = bytes(dex[DEX_OFF:DEX_OFF + len(ORIG)])
    if cur == REPL:
        print("already patched")
        return
    if cur != ORIG:
        raise ValueError("offset mismatch at 0x%x: %s" % (DEX_OFF, cur.hex(" ")))

    dex[DEX_OFF:DEX_OFF + len(REPL)] = REPL
    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
    new_crc = zlib.crc32(dex) & 0xFFFFFFFF
    buf[dex_start:dex_start + usz] = dex
    struct.pack_into("<I", buf, lh_off + 14, new_crc)
    struct.pack_into("<I", buf, cd_pos + 16, new_crc)

    with open(dst, "wb") as f:
        f.write(buf)
    with zipfile.ZipFile(dst) as zf:
        bad = zf.testzip()
        if bad:
            raise ValueError("ZIP CRC failed on %s" % bad)
    print("FindDevice.apk classes.dex CRC 0x%08x -> 0x%08x" % (old_crc, new_crc))
    print("Wrote %s (%d bytes)" % (dst, len(buf)))
    print("SHA256=%s" % hashlib.sha256(buf).hexdigest())


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: %s <in.apk> <out.apk>" % sys.argv[0])
        raise SystemExit(2)
    patch(sys.argv[1], sys.argv[2])
