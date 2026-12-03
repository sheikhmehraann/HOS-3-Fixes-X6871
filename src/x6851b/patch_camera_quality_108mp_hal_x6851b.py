#!/usr/bin/env python3
"""
Infinix Note 40 Pro+ 5G (X6851B / MT6855) — Camera HAL Quality, 6-Frame MFNR 4.0,
Stock Infinix ATMS ISP Profile, and 108MP (12000x9000) Stream Table Bridge.

Patches 3 vendor HAL shared libraries under /vendor/lib64/mt6855/ (idempotent):
  1. libmtkcam_3rdparty.mtk.so:
       a) updateMfbMode (@ 0x431b8):
            0x00010010 is ANDROID_CONTROL_SCENE_MODE (0=DISABLED, 1=FACE_PRIORITY, 5=NIGHT).
            Replaces (scene == NIGHT) with (scene <= 1 || scene == 5) so normal Photo/Portrait
            and Night shots receive Hardware 6-Frame MFNR 4.0 + BSS automatically when the
            app omits com.mediatek.mfnrfeature.mfbmode.
       b) RemosaicProviderImpl::negotiate (@ 0x5c740):
            Raises S5KHM6SX hardware 9-cell remosaic (CUSTOM3) ISO threshold from 200 to 1600
            so 108MP Ultra HD runs true hardware 9-cell remosaic in both outdoor and indoor
            lighting while still falling back gracefully in extreme low light (ISO > 1600).
  2. libcam3atms_profiles.so (TranCamAtmsProfiles::getPackageMappingInfo @ 0x3920):
       Changes unmatched-package default ATMS eApp from App_3rdParty (6) to
       App_MTKCam (0) so MiCamera receives stock Infinix S5KHM6SX ISP tuning
       while explicit social-app entries in /vendor/etc/cam3atms_profiles.xml remain intact.
  3. libmtkcam_metastore.so (constructCustStaticMetadata_PLATFORM_PROJECT_SENSOR_DRVNAME_S5KHM6SX_MIPI_RAW):
       Appends [HAL_PIXEL_FORMAT_BLOB (33), 12000, 9000, OUTPUT (0), 33333333ns, 50000000ns]
       to S5KHM6SX's 0xd0012 (MTK_SCALER_AVAILABLE_STREAM_CONFIGURATIONS_WITH_DURATIONS),
       exposing 108MP (12000x9000) JPEG consistently in 0xd000a/0xd000c/0xd000d without
       removing any existing resolution.
"""
import os
import struct
import subprocess
import sys

VENDOR_ROOT = sys.argv[1] if len(sys.argv) > 1 else "/home/abdul/RomTools/ROM_WORKDIR/hos3/erofs/vendor"
LIBDIR = os.path.join(VENDOR_ROOT, "lib64", "mt6855")


def enc_b(pc: int, target: int) -> int:
    delta = target - pc
    assert delta % 4 == 0 and -(1 << 27) <= delta < (1 << 27), f"b out of range: {pc:#x}->{target:#x}"
    return 0x14000000 | ((delta >> 2) & 0x03FFFFFF)


def enc_bl(pc: int, target: int) -> int:
    delta = target - pc
    assert delta % 4 == 0 and -(1 << 27) <= delta < (1 << 27), f"bl out of range: {pc:#x}->{target:#x}"
    return 0x94000000 | ((delta >> 2) & 0x03FFFFFF)


def patch_u32(buf: bytearray, off: int, expected, new: int, label: str) -> bool:
    cur = struct.unpack_from("<I", buf, off)[0]
    if cur == new:
        print(f"  [SKIP] {label} @ 0x{off:x}: already patched (0x{new:08x})")
        return False
    allowed = expected if isinstance(expected, (tuple, list, set)) else (expected,)
    if cur not in allowed:
        exp_s = "/".join(f"0x{x:08x}" for x in allowed)
        raise RuntimeError(f"{label} @ 0x{off:x}: expected {exp_s}, found 0x{cur:08x}")
    struct.pack_into("<I", buf, off, new)
    print(f"  [OK]   {label} @ 0x{off:x}: 0x{cur:08x} -> 0x{new:08x}")
    return True


def patch_mfnr_mtk():
    path = os.path.join(LIBDIR, "libmtkcam_3rdparty.mtk.so")
    print(f"\n[1/3] Patching {path} (Hardware 6-frame MFNR 4.0 + 108MP Remosaic ISO 1600)")
    buf = bytearray(open(path, "rb").read())
    changed = False
    # 0x431b8: ANDROID_CONTROL_SCENE_MODE (0x00010010): enable MFLL for DISABLED(0), FACE_PRIORITY(1), NIGHT(5)
    #   cmp w0, #0x1 (0x7100041f); ccmp w0, #0x5, #0x4, hi (0x7a458804)
    changed |= patch_u32(buf, 0x431B8, (0x12001C08, 0x7100081F), 0x7100041F, "updateMfbMode cmp SCENE<=1")
    changed |= patch_u32(buf, 0x431BC, (0x7100151F, 0x7A451804), 0x7A458804, "updateMfbMode ccmp NIGHT(5) hi")
    # 0x5c740: RemosaicProviderImpl::negotiate S5KHM6SX ISO threshold 200 -> 1600
    changed |= patch_u32(buf, 0x5C740, 0x52801909, 0x5280C809, "RemosaicImpl ISO threshold 200->1600")
    if changed:
        open(path, "wb").write(buf)
    dis = subprocess.check_output(
        ["aarch64-linux-gnu-objdump", "-d", "--start-address=0x431b4", "--stop-address=0x431cc", path],
        text=True,
    )
    print(dis.strip())
    dis2 = subprocess.check_output(
        ["aarch64-linux-gnu-objdump", "-d", "--start-address=0x5c73c", "--stop-address=0x5c750", path],
        text=True,
    )
    print(dis2.strip())


def patch_atms_profiles():
    path = os.path.join(LIBDIR, "libcam3atms_profiles.so")
    print(f"\n[2/3] Patching {path} (Stock Infinix App_MTKCam ATMS ISP profile)")
    buf = bytearray(open(path, "rb").read())
    # 0x3920: mov w21, #0x6 (App_3rdParty) -> mov w21, wzr (App_MTKCam = 0)
    changed = patch_u32(buf, 0x3920, 0x528000D5, 0x2A1F03F5, "getPackageMappingInfo default App_MTKCam(0)")
    if changed:
        open(path, "wb").write(buf)
    dis = subprocess.check_output(
        ["aarch64-linux-gnu-objdump", "-d", "--start-address=0x391c", "--stop-address=0x392c", path],
        text=True,
    )
    print(dis.strip())


def patch_metastore_108mp():
    path = os.path.join(LIBDIR, "libmtkcam_metastore.so")
    print(f"\n[3/3] Patching {path} (Append 12000x9000 JPEG to S5KHM6SX 0xd0012)")
    buf = bytearray(open(path, "rb").read())

    # Targets in libmtkcam_metastore.so:
    PLT_PUSH_BACK_I64 = 0xB9170  # IEntry::push_back(const int64_t&, Type2Type<int64_t>)
    PLT_TAG           = 0xB90A0  # IEntry::tag()
    PLT_UPDATE        = 0xB90B0  # IMetadata::update(uint32_t, const IEntry&)
    RET_CLEANUP       = 0x343C0  # IEntry::~IEntry() + function epilogue

    # 0x344a0 originally: sub x0, x29, #0x50 (0xd10143a0)
    # Redirect to 0x344bc (unused error-log block after cbz w0, 0x343c0)
    b_to_cave = enc_b(0x344A0, 0x344BC)
    # Build 30-instruction cave at 0x344bc..0x34534 (120 bytes inside 176-byte block 0x344bc..0x3456c)
    cave_pc = 0x344BC
    insns = []

    def emit(word: int):
        insns.append(word)

    def emit_push_reg(str_insn: int):
        emit(str_insn)                       # str xN, [sp, #16]
        emit(0xD10143A0)                     # sub x0, x29, #0x50
        emit(0x910043E1)                     # add x1, sp, #0x10
        emit(enc_bl(cave_pc + len(insns) * 4, PLT_PUSH_BACK_I64))

    # 1. format = 33 (HAL_PIXEL_FORMAT_BLOB / JPEG)
    emit(0x52800428)                         # mov w8, #0x21 (#33)
    emit_push_reg(0xF9000BE8)                # str x8, [sp, #16]
    # 2. width = 12000 (0x2ee0)
    emit(0x5285DC08)                         # mov w8, #0x2ee0 (#12000)
    emit_push_reg(0xF9000BE8)                # str x8, [sp, #16]
    # 3. height = 9000 (0x2328)
    emit(0x52846508)                         # mov w8, #0x2328 (#9000)
    emit_push_reg(0xF9000BE8)                # str x8, [sp, #16]
    # 4. direction = 0 (OUTPUT)
    emit_push_reg(0xF9000BFF)                # str xzr, [sp, #16]
    # 5. minFrameDuration = x24 (50000000ns = 50ms, matching 3968x2976 JPEG entry @ 0x33fd0)
    emit_push_reg(0xF9000BF8)                # str x24, [sp, #16]
    # 6. stallDuration = x22 (33333333ns = 33.3ms, matching 3968x2976 JPEG entry @ 0x33fe0)
    emit_push_reg(0xF9000BF6)                # str x22, [sp, #16]
    # Now perform the displaced tag() + update() + return to cleanup
    emit(0xD10143A0)                         # sub x0, x29, #0x50
    emit(enc_bl(cave_pc + len(insns) * 4, PLT_TAG))
    emit(0x2A0003E1)                         # mov w1, w0
    emit(0xD10143A2)                         # sub x2, x29, #0x50
    emit(0xAA1303E0)                         # mov x0, x19
    emit(enc_bl(cave_pc + len(insns) * 4, PLT_UPDATE))
    emit(enc_b(cave_pc + len(insns) * 4, RET_CLEANUP))

    cave_end = cave_pc + len(insns) * 4
    assert cave_end <= 0x3456C, f"Cave overflow: 0x{cave_end:x} > 0x3456c"

    # Expected first word at 0x344bc (orig: mov w19, w0 = 0x2a0003f3)
    cur_entry = struct.unpack_from("<I", buf, 0x344A0)[0]
    cur_cave0 = struct.unpack_from("<I", buf, 0x344BC)[0]
    if cur_entry == b_to_cave and cur_cave0 == insns[0]:
        print("  [SKIP] S5KHM6SX 0xd0012 12000x9000 append already patched")
    else:
        assert cur_entry == 0xD10143A0, f"Unexpected 0x344a0: 0x{cur_entry:08x}"
        assert cur_cave0 == 0x2A0003F3, f"Unexpected 0x344bc: 0x{cur_cave0:08x}"
        struct.pack_into("<I", buf, 0x344A0, b_to_cave)
        for idx, w in enumerate(insns):
            struct.pack_into("<I", buf, cave_pc + idx * 4, w)
        open(path, "wb").write(buf)
        print(f"  [OK]   S5KHM6SX 0xd0012 12000x9000 append written ({len(insns)} insns @ 0x{cave_pc:x}..0x{cave_end:x})")

    dis = subprocess.check_output(
        ["aarch64-linux-gnu-objdump", "-d", "--start-address=0x344a0", f"--stop-address=0x{cave_end:x}", path],
        text=True,
    )
    print(dis.strip())


if __name__ == "__main__":
    patch_mfnr_mtk()
    patch_atms_profiles()
    patch_metastore_108mp()
    print("\nALL 3 HAL PATCHES COMPLETE & VERIFIED.")
