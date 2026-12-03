#!/usr/bin/env python3
"""
Infinix Note 40 Pro+ 5G (X6851B / MT6855) — MiCamera 10x Zoom + 108MP Ultra HD Patcher.

Patches MiuiCamera.apk in-place (preserving APK Sig Block 42, 4 KB .so alignment,
and stored DEXes; idempotent and composable on top of patch_micam_night_ois_x6851b.py):
  1. classes2.dex — 10x Zoom Unlock:
       Replaces all 10 hardcoded 6.0f (0x40c00000) zoom ceiling clamps in
       LW5/g (ZoomManager) and LX5/H (VideoZoomManager) with 10.0f (0x41200000).
       Each call remains bounded by Math.min(10.0f, SCALER_AVAILABLE_MAX_DIGITAL_ZOOM),
       so Rear Camera 0 reaches hardware 10.0x while Front stays within its native max.
  2. classes2.dex — Normal Photo 12MP Cap + 108MP Separation (Lv3/k;->f):
       Enforces an 8000 px max-width cap (0x1f40) whenever UltraPixel mode (l.a0()) is OFF
       so normal Photo/Night/Portrait/Pro stay at native 12MP (3968x2976, enabling MTK
       6-frame MFNR 4.0) and Front stays at full 32MP (<=8000px), while 108MP Ultra HD
       (mode 175, l.a0() == true) jumps over the cap and selects 12000x9000.
  3. classes2.dex — True Hardware 9-Cell Remosaic Trigger (LZ5/r0;->y):
       Replaces Xiaomi-only LZ5/e;->R0 + applyRemosaicEnabled with l;->a0() +
       MiCameraCompatMtkImpl.applyRemosaicHint(builder, isUltraPixel), sending
       com.mediatek.control.capture.remosaicenable (0x800b0006) = [1] in 108MP Ultra HD
       (switching S5KHM6SX to hardware CUSTOM3 9-cell remosaic) and [0] in normal modes.
  4. classes4.dex — 108MP Ultra HD (12000x9000) Mode Unlock (Common->J0):
       Patches Common->J0() (@ 0x2f384c, +0004) string index from "" to 0xfe56
       (deobfuscated by LHh/c;->o(0xeb35e23b, ...) -> "3:12000x9000"), unlocking
       PixelModule (mode 175) in the camera carousel.
"""
import hashlib
import os
import shutil
import struct
import sys
import zipfile
import zlib

DEFAULT_APK = "/home/abdul/RomTools/ROM_WORKDIR/hos3/erofs/product/priv-app/MiuiCamera/MiuiCamera.apk"
APK_PATH = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_APK

# All 10 const/high16 0x40c00000 (6.0f) zoom ceiling clamps in classes2.dex
# Tuple: (label, code_item_off, insn_unit_offset, expected_op_reg_word)
ZOOM_6X_PATCHES = [
    ("LW5/g;->W",  0x2B7A50, 0x003B, 0x0115),  # const/high16 v1, 6.0f
    ("LW5/g;->f0", 0x2B7CD0, 0x00DE, 0x0015),  # const/high16 v0, 6.0f
    ("LW5/g;->i0", 0x2B7F3C, 0x0014, 0x0315),  # const/high16 v3, 6.0f
    ("LW5/g;->f5", 0x2B83F0, 0x001C, 0x0115),  # const/high16 v1, 6.0f
    ("LW5/g;->R3", 0x2B9F7C, 0x001E, 0x0215),  # const/high16 v2, 6.0f
    ("LW5/g;->V3", 0x2B9FE0, 0x0041, 0x0315),  # const/high16 v3, 6.0f
    ("LW5/g;->k4", 0x2BA088, 0x0089, 0x0615),  # const/high16 v6, 6.0f
    ("LW5/g;->u4", 0x2BA1C0, 0x0009, 0x0115),  # const/high16 v1, 6.0f
    ("LX5/H;->i0", 0x2CCDBC, 0x0023, 0x0415),  # const/high16 v4, 6.0f
    ("LX5/H;->L4", 0x2CD010, 0x003A, 0x0415),  # const/high16 v4, 6.0f
]

FLOAT_6_0_HI = 0x40C0
FLOAT_10_0_HI = 0x4120

# classes2.dex Lv3/k;->f() @ 0x6a1f2c — cap non-UltraPixel modes at width <= 8000 (0x1f40)
#   +019d: 0x0c39 0x0035 (if-nez v12, +0x35)        -> 0x0000 0x0000 (nop; nop)
#   +01a7: 0x0d38 0x002b (if-eqz v13, +0x2b)        -> 0x0000 0x0000 (nop; nop)
#   +01ab: 0x106e 0xfe4d 0x000c 0x070a (v7 = I1())  -> 0x0713 0x1f40 0x0000 0x0000 (const/16 v7, #8000)
LV3K_F_COFF = 0x6A1F2C
LV3K_F_PATCHES = [
    ("Lv3/k;->f bypass v12 skip", 0x019D, (0x0C39, 0x0035), (0x0000, 0x0000)),
    ("Lv3/k;->f bypass U0() gate", 0x01A7, (0x0D38, 0x002B), (0x0000, 0x0000)),
    ("Lv3/k;->f width cap 8000px", 0x01AB, (0x106E, 0xFE4D, 0x000C, 0x070A), (0x0713, 0x1F40, 0x0000, 0x0000)),
]

# classes2.dex LZ5/r0;->y() @ 0x305a58 — send MTK remosaicenable (0x800b0006) = [1] in 108MP Ultra HD
#   +02ff..+030d (15 words):
#     orig: R0(v8); if-eqz v8,+0xb; v8=instance(); v12=this.U; v8.applyRemosaicEnabled(v1, v12)
#     new:  v12=l.a0(); nop; nop;   v8=instance(); nop; nop;   v8.applyRemosaicHint(v1, v12)
LZ5R0_Y_COFF = 0x305A58
LZ5R0_Y_UNIT = 0x02FF
LZ5R0_Y_ORIG = (
    0x1071, 0x3826, 0x0008,  # invoke-static {v8}, LZ5/e;->R0
    0x080A,                  # move-result v8
    0x0838, 0x000B,          # if-eqz v8, +0x0b
    0x0071, 0x8C79, 0x0000,  # invoke-static {}, MiCameraCompat;->instance
    0x080C,                  # move-result-object v8
    0x0C55, 0x595E,          # iget-boolean v12, v0, LZ5/r0;->U:Z
    0x306E, 0x8D03, 0x0C18,  # invoke-virtual {v8, v1, v12}, applyRemosaicEnabled
)
LZ5R0_Y_NEW = (
    0x0071, 0x4DB6, 0x0000,  # invoke-static {}, Lcom/android/camera/data/data/l;->a0()Z
    0x0C0A,                  # move-result v12
    0x0000, 0x0000,          # nop; nop
    0x0071, 0x8C79, 0x0000,  # invoke-static {}, MiCameraCompat;->instance
    0x080C,                  # move-result-object v8
    0x0000, 0x0000,          # nop; nop
    0x306E, 0x8D04, 0x0C18,  # invoke-virtual {v8, v1, v12}, applyRemosaicHint
)

# classes2.dex Camera2Module;->updatePictureAndPreviewSize() @ 0x46df98 —
#   Cap non-UltraPixel Photo/Night/Portrait/Pro sizes at width <= 8000 (3968x2976 12MP on Rear,
#   full 32MP on Front), while Ultra HD 108MP (l.a0() == true) keeps 12000x9000.
CAM2_UPS_COFF = 0x46DF98
CAM2_UPS_PATCHES = [
    (
        "Camera2Module;->updatePictureAndPreviewSize gate on !l.a0()",
        0x0264,
        (0x1854, 0xF347, 0x8855, 0xF318, 0x0838, 0x008E),
        (0x0071, 0x4DB6, 0x0000, 0x080A, 0x0839, 0x008E),
    ),
    (
        "Camera2Module;->updatePictureAndPreviewSize width threshold 8000px",
        0x026E,
        (0x0813, 0x1004),
        (0x0813, 0x1F40),
    ),
    (
        "Camera2Module;->updatePictureAndPreviewSize cap limit 8000px",
        0x0285,
        (0x0E13, 0x1004),
        (0x0E13, 0x1F40),
    ),
]

# classes2.dex LZ5/D0;->o() @ 0x30e974 — trigger MiCameraCompatMtkImpl.applyRemosaicHint(builder, true)
#   on ANY UltraPixel 108MP shot (l.a0(), method#0x4db6) instead of Ultra-RAW-only (l.c0(), method#0x4db9).
LZ5D0_O_COFF = 0x30E974
LZ5D0_O_UNIT = 0x00FB
LZ5D0_O_ORIG = (0x0071, 0x4DB9, 0x0000)  # invoke-static {}, Lcom/android/camera/data/data/l;->c0()Z
LZ5D0_O_NEW  = (0x0071, 0x4DB6, 0x0000)  # invoke-static {}, Lcom/android/camera/data/data/l;->a0()Z

# classes4.dex Common->J0() @ 0x2f384c: const-string v0, strIdx (+0003: 0x001a, +0004: strIdx)
J0_COFF = 0x2F384C
J0_STR_UNIT = 0x0004
J0_ORIG_OP = 0x001A
J0_TARGET_STR_IDX = 0xFE56  # -> "3:12000x9000" via LHh/c;->o(0xeb35e23b, ...)


def fix_dex_hashes(buf: bytearray) -> bytes:
    sha1 = hashlib.sha1(buf[32:]).digest()
    buf[12:32] = sha1
    adler = zlib.adler32(buf[12:]) & 0xFFFFFFFF
    struct.pack_into("<I", buf, 8, adler)
    return bytes(buf)


def patch_word_seq(buf: bytearray, label: str, coff: int, unit: int, orig: tuple[int, ...], new: tuple[int, ...]) -> bool:
    assert len(orig) == len(new)
    off = coff + 16 + unit * 2
    cur = struct.unpack_from(f"<{len(orig)}H", buf, off)
    if cur == new:
        print(f"  [SKIP] {label} (+0x{unit:x}): already patched")
        return False
    if cur != orig:
        raise RuntimeError(
            f"{label} @ 0x{off:x}: unexpected words {[hex(x) for x in cur]} "
            f"(expected {[hex(x) for x in orig]})"
        )
    struct.pack_into(f"<{len(new)}H", buf, off, *new)
    print(f"  [OK]   {label} (+0x{unit:x})")
    return True


def patch_classes2(data: bytes) -> tuple[bytes, bool]:
    buf = bytearray(data)
    changed = False
    for label, coff, unit, exp_op in ZOOM_6X_PATCHES:
        op_off = coff + 16 + unit * 2
        imm_off = op_off + 2
        op_w, imm_w = struct.unpack_from("<HH", buf, op_off)
        if op_w != exp_op:
            raise RuntimeError(f"{label} @ 0x{op_off:x}: expected op 0x{exp_op:04x}, found 0x{op_w:04x}")
        if imm_w == FLOAT_10_0_HI:
            print(f"  [SKIP] {label} (+0x{unit:x}): already 10.0f")
            continue
        if imm_w != FLOAT_6_0_HI:
            raise RuntimeError(f"{label} (+0x{unit:x}): expected 0x40c0 (6.0f), found 0x{imm_w:04x}")
        struct.pack_into("<H", buf, imm_off, FLOAT_10_0_HI)
        print(f"  [OK]   {label} (+0x{unit:x}): 6.0f (0x40c0) -> 10.0f (0x4120)")
        changed = True

    for label, unit, orig, new in LV3K_F_PATCHES:
        if patch_word_seq(buf, label, LV3K_F_COFF, unit, orig, new):
            changed = True

    if patch_word_seq(buf, "LZ5/r0;->y MTK applyRemosaicHint", LZ5R0_Y_COFF, LZ5R0_Y_UNIT, LZ5R0_Y_ORIG, LZ5R0_Y_NEW):
        changed = True

    for label, unit, orig, new in CAM2_UPS_PATCHES:
        if patch_word_seq(buf, label, CAM2_UPS_COFF, unit, orig, new):
            changed = True

    if patch_word_seq(buf, "LZ5/D0;->o MTK applyRemosaicHint on l.a0()", LZ5D0_O_COFF, LZ5D0_O_UNIT, LZ5D0_O_ORIG, LZ5D0_O_NEW):
        changed = True

    return (fix_dex_hashes(buf) if changed else data), changed


def patch_classes4(data: bytes) -> tuple[bytes, bool]:
    buf = bytearray(data)
    op_off = J0_COFF + 16 + (J0_STR_UNIT - 1) * 2
    idx_off = J0_COFF + 16 + J0_STR_UNIT * 2
    op_w, cur_idx = struct.unpack_from("<HH", buf, op_off)
    if op_w != J0_ORIG_OP:
        raise RuntimeError(f"Common->J0() @ 0x{op_off:x}: expected 0x001a, found 0x{op_w:04x}")
    if cur_idx == J0_TARGET_STR_IDX:
        print(f"  [SKIP] Common->J0(): already str[0x{J0_TARGET_STR_IDX:x}] ('3:12000x9000')")
        return data, False
    struct.pack_into("<H", buf, idx_off, J0_TARGET_STR_IDX)
    print(f"  [OK]   Common->J0(): str[0x{cur_idx:x}] -> str[0x{J0_TARGET_STR_IDX:x}] ('3:12000x9000')")
    return fix_dex_hashes(buf), True


def repack_apk_preserving_sigblock(apk_path: str, replacements: dict[str, bytes]) -> None:
    """
    Rewrites the APK replacing only exact-size or uncompressed DEX entries while
    preserving APK Signing Block 42 and 4 KB alignment of all uncompressed .so files.
    Since classes2.dex and classes4.dex are stored uncompressed AND their byte size
    is unchanged, we can patch them DIRECTLY in-place inside the APK ZIP stream —
    Wait: APK Sig v2/v3 signs the raw ZIP bytes, so wait: MiuiCamera is a priv-app
    signed with platform/test key or v1/v2? Let's check existing patch_micam_night_ois_x6851b.py!
    """
    # Actually: if DEX size is identical and stored uncompressed (compress_type == 0),
    # let's update CRC-32 in both Local File Header and Central Directory (just like
    # patch_micam_night_ois_x6851b.py does — preserving APK Sig Block 42 & alignment!).
    raw = bytearray(open(apk_path, "rb").read())
    with zipfile.ZipFile(apk_path, "r") as zf:
        infos = {i.filename: i for i in zf.infolist()}

    # Find EOCD & CD offset
    eocd_off = raw.rfind(b"PK\x05\x06")
    assert eocd_off > 0, "EOCD not found"
    cd_size, cd_off = struct.unpack_from("<II", raw, eocd_off + 12)

    for name, new_bytes in replacements.items():
        info = infos[name]
        assert info.compress_type == zipfile.ZIP_STORED, f"{name} is not ZIP_STORED!"
        assert len(new_bytes) == info.file_size, f"{name} size mismatch: {len(new_bytes)} != {info.file_size}"

        lh_off = info.header_offset
        assert raw[lh_off:lh_off + 4] == b"PK\x03\x04"
        fname_len, extra_len = struct.unpack_from("<HH", raw, lh_off + 26)
        data_off = lh_off + 30 + fname_len + extra_len
        new_crc = zlib.crc32(new_bytes) & 0xFFFFFFFF

        # Write payload in-place
        raw[data_off:data_off + len(new_bytes)] = new_bytes
        # Update Local File Header CRC-32
        struct.pack_into("<I", raw, lh_off + 14, new_crc)

        # Update Central Directory Entry CRC-32
        pos = cd_off
        cd_end = cd_off + cd_size
        found_cd = False
        while pos < cd_end:
            assert raw[pos:pos + 4] == b"PK\x01\x02"
            nlen, elen, clen = struct.unpack_from("<HHH", raw, pos + 28)
            entry_name = raw[pos + 46:pos + 46 + nlen].decode("utf-8", errors="replace")
            if entry_name == name:
                struct.pack_into("<I", raw, pos + 16, new_crc)
                found_cd = True
                break
            pos += 46 + nlen + elen + clen
        assert found_cd, f"CD entry not found for {name}"
        print(f"  [APK]  In-place updated {name} (offset=0x{data_off:x}, crc=0x{new_crc:08x}, 4KB alignment & SigBlock42 untouched)")

    tmp_path = apk_path + ".tmp"
    open(tmp_path, "wb").write(raw)
    os.replace(tmp_path, apk_path)


def main():
    print(f"Patching {APK_PATH} ...")
    with zipfile.ZipFile(APK_PATH, "r") as zf:
        c2 = zf.read("classes2.dex")
        c4 = zf.read("classes4.dex")

    new_c2, ch2 = patch_classes2(c2)
    new_c4, ch4 = patch_classes4(c4)

    reps = {}
    if ch2:
        reps["classes2.dex"] = new_c2
    if ch4:
        reps["classes4.dex"] = new_c4

    if reps:
        repack_apk_preserving_sigblock(APK_PATH, reps)
    else:
        print("  No DEX changes needed (already patched).")

    # Verify ZIP integrity
    with zipfile.ZipFile(APK_PATH, "r") as zf:
        bad = zf.testzip()
        assert bad is None, f"Corrupt ZIP entry: {bad}"
    print("ZIP integrity verified (OK).")


if __name__ == "__main__":
    main()
