#!/usr/bin/env python3
"""
Native Hardware OIS enabler for Infinix Note 40 Pro+ 5G (Infinix-X6851B / MT6855 S5KHM6SX):
1. vendor/lib64/mt6855/libcam.halsensor.so
   - Patches constructCustStaticMetadata_PLATFORM_LENS_SENSOR_DRVNAME_S5KHM6SX_MIPI_RAW
     (0x119aac..0x119ad4) so Camera 0 advertises standard Camera2
     android.lens.info.availableOpticalStabilization = [0, 1] (OFF, ON) instead of [0].
     This enables MiuiCamera's built-in OIS detection (isSupportOIS / Z5/e.p2) and exposes
     hardware OIS to GCam and third-party Camera2 apps.
2. vendor/lib64/mt6855/libcam.hal3a.v3.so
   - Patches NS3Av3::Hal3AAdapter3::parseCustomMeta (0x289d8..0x289e4) so non-Transsion apps
     (MiuiCamera, GCam, Instagram, etc.) that don't pass proprietary com.transsion.tranOisMode
     engage SensorHub OIS (mode 3: auto OIS capture mode 0x69/{1} for Photo/Portrait/Pro,
     OIS video mode 0x69/{0} for Video recording + EOisCmd_ResumeOis_sensorhub 0x65) instead
     of unconditionally calling EOisCmd_SuspendOis_sensorhub (0x66) on frame 1.
   - Preserves com.transsion.tranOisMode (factory calibration/fwupdate/suspend) and
     vendor.debug.force.disable.ois=1 override.
"""
import hashlib
import subprocess
from pathlib import Path

VENDOR_MT = Path("/home/abdul/RomTools/ROM_WORKDIR/hos3/erofs/vendor/lib64/mt6855")


def patch_halsensor() -> None:
    so_path = VENDOR_MT / "libcam.halsensor.so"
    buf = bytearray(so_path.read_bytes())
    off = 0x119AAC
    # Original 10 instructions (0x119aac..0x119ad4):
    #   119aac: sub x0, x29, #0x50       (d10143a0)
    #   119ab0: bl  IEntry::tag()        (9400bf00)
    #   119ab4: mov w1, w0               (2a0003e1)
    #   119ab8: sub x2, x29, #0x50       (d10143a2)
    #   119abc: mov x0, x19              (aa1303e0)
    #   119ac0: bl  IMetadata::update    (9400bec0)
    #   119ac4: cbz w0, 0x119b14         (34000280)
    #   119ac8: mov w20, w0              (2a0003f4)
    #   119acc: adrp x19, 0x14b000       (d0000193)
    #   119ad0: ldr x19, [x19, #304]     (f9409a73)
    orig = bytes.fromhex(
        "a04301d1 00bf0094 e103002a a24301d1 e00313aa "
        "c0be0094 80020034 f403002a 930100d0 739a40f9"
    )
    # Replacement 10 instructions (push_back(1), update(0x90003, entry), b 0x119b14):
    #   119aac: mov  w8, #1              (52800028)
    #   119ab0: strb w8, [sp, #16]       (390043e8)
    #   119ab4: sub  x0, x29, #0x50      (d10143a0)
    #   119ab8: add  x1, sp, #0x10       (910043e1)
    #   119abc: bl   0x1495f0            (9400becd) -> IEntry::push_back(u8)
    #   119ac0: add  w1, w22, #2         (11000ac1) -> 0x90003
    #   119ac4: sub  x2, x29, #0x50      (d10143a2)
    #   119ac8: mov  x0, x19             (aa1303e0)
    #   119acc: bl   0x1495c0            (9400bebd) -> IMetadata::update
    #   119ad0: b    0x119b14            (14000011) -> ~IEntry()
    repl = bytes.fromhex(
        "28008052 e8430039 a04301d1 e1430091 cdbe0094 "
        "c10a0011 a24301d1 e00313aa bdbe0094 11000014"
    )
    assert len(orig) == 40 and len(repl) == 40
    cur = bytes(buf[off : off + len(orig)])
    if cur == orig:
        buf[off : off + len(repl)] = repl
        so_path.write_bytes(buf)
        print("libcam.halsensor.so: patched S5KHM6SX availableOpticalStabilization -> [0, 1]")
    elif cur == repl:
        print("libcam.halsensor.so: already patched (idempotent)")
    else:
        raise ValueError(f"libcam.halsensor.so @ 0x{off:x}: unexpected bytes {cur.hex()}")

    print("  SHA256:", hashlib.sha256(so_path.read_bytes()).hexdigest())
    dis = subprocess.check_output(
        ["aarch64-linux-gnu-objdump", "-d", "--demangle", "--start-address=0x119a98", "--stop-address=0x119ad8", str(so_path)],
        text=True,
    )
    print(dis)


def patch_hal3a() -> None:
    so_path = VENDOR_MT / "libcam.hal3a.v3.so"
    buf = bytearray(so_path.read_bytes())

    # Patch 0x289d8..0x289e4:
    # - 0x289d8 was `tbnz w27, #0, 0x28c18` where w27 == isNonTranssionApp (1 for MiuiCamera/GCam).
    #   NOP it so non-Transsion apps fall through to 0x289e4..0x28c14 and read standard Camera2
    #   ANDROID_LENS_OPTICAL_STABILIZATION_MODE (0x80004) from appMeta!
    # - 0x289dc..0x289e4 are original `movi v0.2d, #0; stp q0, q0, [sp, #80]`.
    old_v1_patch = bytes.fromhex("18008012 75008052 1f000014")
    orig_289d8 = bytes.fromhex("1b120037 00e4006f e08302ad")
    repl_289d8 = bytes.fromhex("1f2003d5 00e4006f e08302ad")
    cur_289d8 = bytes(buf[0x289D8 : 0x289D8 + 12])
    changed = False
    if cur_289d8 in (old_v1_patch, orig_289d8):
        buf[0x289D8 : 0x289D8 + 12] = repl_289d8
        changed = True
        print("libcam.hal3a.v3.so: [PATCH] NOP non-Transsion w27 suspend jump @ 0x289d8 -> read 0x80004")
    elif cur_289d8 == repl_289d8:
        print("libcam.hal3a.v3.so: [SKIP] 0x289d8 already patched")
    else:
        raise ValueError(f"libcam.hal3a.v3.so @ 0x289d8: unexpected bytes {cur_289d8.hex()}")

    # Live Hardware OIS Toggle (v2):
    # - 0x28994: mov w24, wzr -> mov w24, #-1 (cache state by w21 at 0x28cdc)
    # - 0x28a1c: when 0x80004 is absent (third-party apps), default w22=1, w21=3 (OIS ON)
    # - 0x28c00: when 0x80004 is present, w21=3 (then ~IEntry runs cleanly at 0x28c04)
    # - 0x28c0c: tst w22, #0xff; csinc w21, w21, wzr, ne (w22!=0 -> 3 ON, w22==0 -> 1 Suspend); b 0x28a5c
    patches = [
        (0x28994, bytes.fromhex("f8031f2a"), bytes.fromhex("18008012"), "w24 = -1 on non-Transsion path"),
        (0x28A1C, bytes.fromhex("f6031f2a f5031f2a"), bytes.fromhex("36008052 75008052"), "default OIS ON when 0x80004 absent"),
        (0x28C00, bytes.fromhex("35008052"), bytes.fromhex("75008052"), "w21 = 3 before ~IEntry"),
        (0x28C0C, bytes.fromhex("35070034 df1e0072 e1060054"), bytes.fromhex("df1e0072 b5169f1a 92ffff17"), "live 0x80004 ON(3)/OFF(1) -> 0x28a5c"),
    ]
    for off, orig, repl, label in patches:
        cur = bytes(buf[off : off + len(orig)])
        if cur == repl:
            print(f"libcam.hal3a.v3.so: [SKIP] {label} @ 0x{off:x}")
        elif cur == orig:
            buf[off : off + len(repl)] = repl
            changed = True
            print(f"libcam.hal3a.v3.so: [PATCH] {label} @ 0x{off:x}")
        else:
            raise ValueError(f"libcam.hal3a.v3.so @ 0x{off:x} ({label}): unexpected bytes {cur.hex()}")

    if changed:
        so_path.write_bytes(buf)

    print("  SHA256:", hashlib.sha256(so_path.read_bytes()).hexdigest())
    for start, stop in (("0x28990", "0x289e8"), ("0x28a18", "0x28a2c"), ("0x28bfc", "0x28c24")):
        dis = subprocess.check_output(
            ["aarch64-linux-gnu-objdump", "-d", "--demangle", f"--start-address={start}", f"--stop-address={stop}", str(so_path)],
            text=True,
        )
        print(dis)


if __name__ == "__main__":
    patch_halsensor()
    patch_hal3a()
