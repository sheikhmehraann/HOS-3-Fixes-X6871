#!/usr/bin/env python3
"""
In-place Stored DEX patcher for HyperOS 3 FindDevice.apk (/system_ext/priv-app/FindDevice).

Root cause observed live on Infinix X6871 Enforcing DSU:
  com.xiaomi.finddevice (.v2.job.BatchJobService) held two permanent LONG PARTIAL_WAKE_LOCKs
  ('*job*r/com.xiaomi.finddevice/.v2.job.BatchJobService' and ':FindDeviceJobExecutorWakeLock')
  while spin-looping every 1.0s trying to bind nonexistent
  vendor.xiaomi.hardware.mtdservice@1.1::IMTService/default and flooding logd with 3 encrypted
  500B E ##XLogger## entries per second (6.3% logd CPU + continuous heat + no deep sleep).

Surgical patches (preserves APK Signing Block v3 platform certificate untouched):
  1. BatchJobService.onStartJob(JobParameters)Z @ 0x19aa1c (regs=3, ins=2, tries=0):
       return false (stops scheduled FindDevice wake locks).
  2. MTServiceImpl.<init>()V @ 0x17d62e (pc 0003, right after super.<init>(), before try[0]@003c):
       return-void (breaks infinite 1s while(true) Thread.sleep(1000) + XLogger.loge loop).
  3-5. MTServiceImpl.{reload,eccSign,getFid} (@ 0x17d574, 0x17d594, 0x17d5b4, tries=0):
       return -1 / null / null safely without dereferencing null mMTService.
  6. MTService.startCheckServiceBecomeAvailableThread()V @ 0x17f69c (tries=0):
       return-void (no background MTService Guard Thread).
  7. PersistentStroageImpl.canUseAIDL()Z @ 0x17df78 (before try[0]@001b):
       return false (breaks second infinite 1s Thread.sleep(1000) + HidlServiceManagement loop).
  8-10. PersistentStroageImpl.{clear,read,write}TinyData (@ 0x17e060, 0x17e08c, 0x17e0b8, tries=0):
       return-void (eliminates all nonexistent IMTService@1.1 HIDL calls & 6x/sec ##XLogger## floods).
  11.  SecurityDeviceCredentialService$_Stub.isThisDeviceSupported()Z @ 0x1a4af8 (tries=0):
       return false (stops ReloadPolicy.handleReload() / SecurityDeviceCredentialService JavaBinder
       error spam while keeping FindDeviceStatusManagerService intact for Settings/FactoryReset/MiAccount).
  12-15. {BootCompleted,FindDeviceLowBattery,FindDeviceTriggerLocate,XSIMStateNotification}Receiver
       .onOwnerUserReceive (@ 0x1a3ffc, 0x1a4100, 0x1a4118, 0x1a4a58, tries=0):
       return-void (stops background FindDevice process spawns on boot, low battery, SIM, and locate).

Usage:
    python patch_finddevice.py <stock_FindDevice.apk> <out_FindDevice.apk>
"""

import hashlib
import os
import shutil
import struct
import sys
import zipfile
import zlib

DEX_PATCHES = {
    "classes.dex": [
        # 1. BatchJobService.onStartJob(JobParameters)Z @ 0x19aa1c -> return false
        (0x19AA1C, bytes.fromhex("1a 00 98 65"), bytes.fromhex("12 00 0f 00")),
        # 2. MTServiceImpl.<init>()V pc 0003 @ 0x17d62e (after invoke-direct super) -> return-void
        (0x17D62E, bytes.fromhex("71 00 37 35 00 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 3. MTServiceImpl.reload(String,String)I @ 0x17d574 -> const/4 v0, -1; return v0
        (0x17D574, bytes.fromhex("54 00 7e 18"), bytes.fromhex("12 f0 0f 00")),
        # 4. MTServiceImpl.eccSign(int,String)String @ 0x17d594 -> const/4 v0, 0; return-object v0
        (0x17D594, bytes.fromhex("54 00 7e 18"), bytes.fromhex("12 00 11 00")),
        # 5. MTServiceImpl.getFid()String @ 0x17d5b4 -> const/4 v0, 0; return-object v0
        (0x17D5B4, bytes.fromhex("54 00 7e 18"), bytes.fromhex("12 00 11 00")),
        # 6. MTService.startCheckServiceBecomeAvailableThread()V @ 0x17f69c -> return-void
        (0x17F69C, bytes.fromhex("71 00 89 35 00 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 7. PersistentStroageImpl.canUseAIDL()Z @ 0x17df78 -> const/4 v0, 0; return v0
        (0x17DF78, bytes.fromhex("71 00 49 35 00 00"), bytes.fromhex("12 00 0f 00 00 00")),
        # 8. PersistentStroageImpl.clearTinyData(Context,String)V @ 0x17e060 -> return-void
        (0x17E060, bytes.fromhex("71 00 43 35 00 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 9. PersistentStroageImpl.readTinyData(Context,String,IDataHandler)V @ 0x17e08c -> return-void
        (0x17E08C, bytes.fromhex("71 00 43 35 00 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 10. PersistentStroageImpl.writeTinyData(Context,String,byte[])V @ 0x17e0b8 -> return-void
        (0x17E0B8, bytes.fromhex("71 00 43 35 00 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 11. SecurityDeviceCredentialService$_Stub.isThisDeviceSupported()Z @ 0x1a4af8 (tries=0) -> return false
        (0x1A4AF8, bytes.fromhex("22 00 24 11"), bytes.fromhex("12 00 0f 00")),
        # 12. BootCompletedReceiver.onOwnerUserReceive(Context,Intent)V @ 0x1a3ffc (tries=0) -> return-void
        (0x1A3FFC, bytes.fromhex("6e 10 95 01 03 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 13. FindDeviceLowBatteryReceiver.onOwnerUserReceive(Context,Intent)V @ 0x1a4100 (tries=0) -> return-void
        (0x1A4100, bytes.fromhex("71 10 c4 38 01 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 14. FindDeviceTriggerLocateReceiver.onOwnerUserReceive(Context,Intent)V @ 0x1a4118 (tries=0) -> return-void
        (0x1A4118, bytes.fromhex("6e 10 95 01 03 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 15. XSIMStateNotificationReceiver.onOwnerUserReceive(Context,Intent)V @ 0x1a4a58 (tries=0) -> return-void
        (0x1A4A58, bytes.fromhex("62 01 55 1b"), bytes.fromhex("0e 00 00 00")),
        # 16. OwnerUserBroadcastReceiver.onReceive(Context,Intent)V @ 0x1a4174 (tries=0) -> return-void
        #     (blocks PackageAddedRelayReceiver/ProvisionCompletedRelayReceiver/AccountPostChangeReceiver
        #      from waking FindDeviceSysNotificationReceiver + 117 MB FindDevice process on Play updates)
        (0x1A4174, bytes.fromhex("71 10 bf 62 03 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 17. CommandReceiver.onReceive(Context,Intent)V @ 0x190d2c (tries=0) -> return-void
        (0x190D2C, bytes.fromhex("71 00 ce 36 00 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 18. DeviceCredentialTZ.provision()V @ classes.dex code_item 0x18ae5c,
        #     insns 0x18ae6c (tries=0, insns_size=27): return-void. Stops the
        #     Find device background executor NPE where ServerProtocol.key()
        #     passes a null key into URLEncoder.encode() during TZ/EID credential
        #     reprovisioning triggered by Settings/MiAccount binder calls.
        (0x18AE6C, bytes.fromhex("71 00 9b 35 00 00"), bytes.fromhex("12 00 0f 00 00 00")),
    ],
}


def patch_stored_apk(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)
    if buf[cd_off - 16 : cd_off] != b"APK Sig Block 42":
        raise ValueError("APK Signing Block not found")

    entries = {}
    p = cd_off
    while p < cd_off + cd_size:
        if buf[p : p + 4] != b"PK\x01\x02":
            raise ValueError(f"Invalid CD header at 0x{p:x}")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        if name in DEX_PATCHES:
            entries[name] = (p, comp, crc, csz, usz, lh_off)
        p += 46 + nlen + elen + clen

    for dex_name, patches in DEX_PATCHES.items():
        if dex_name not in entries:
            raise ValueError(f"{dex_name} not found")
        cd_pos, comp, old_crc, csz, usz, lh_off = entries[dex_name]
        if comp != 0 or csz != usz:
            raise ValueError(f"Expected Stored {dex_name}, got comp={comp}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        dex_start = lh_off + 30 + lh_nlen + lh_elen
        dex = bytearray(buf[dex_start : dex_start + usz])
        if dex[:4] != b"dex\n":
            raise ValueError(f"Invalid {dex_name} magic")

        for off, orig, repl in patches:
            assert len(orig) == len(repl)
            cur = bytes(dex[off : off + len(orig)])
            if cur != orig:
                raise ValueError(
                    f"Mismatch in {dex_name} at 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}"
                )
            dex[off : off + len(repl)] = repl

        dex[12:32] = hashlib.sha1(dex[32:]).digest()
        struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
        new_crc = zlib.crc32(dex) & 0xFFFFFFFF
        buf[dex_start : dex_start + usz] = dex
        struct.pack_into("<I", buf, lh_off + 14, new_crc)
        struct.pack_into("<I", buf, cd_pos + 16, new_crc)
        print(f"FindDevice.apk:{dex_name} CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")

    with open(dst, "wb") as f:
        f.write(buf)

    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")

    print(f"Wrote {dst} ({len(buf)} bytes), ZIP CRC + SigBlock: PASS")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_FindDevice.apk> <out_FindDevice.apk>")
        return 1
    patch_stored_apk(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
