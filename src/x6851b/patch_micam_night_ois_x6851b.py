#!/usr/bin/env python3
"""
X6851B (MT6855) MiCamera Night Mode + Hardware OIS Top-Bar Toggle Patcher:
Operates cleanly on MiuiCamera.apk while preserving APK Sig Block 42, 4 KB .so alignment,
and all existing Panorama offline split patches:
1. classes4.dex:
   - Common->i6() -> return true: unlocks Super Night mode (mode 173).
2. classes.dex:
   - com.android.camera.data.data.j->E0(): NOP hardcoded Video (0xa2) return-true guard so
     Video & Photo modes both read and toggle pref_camera_movie_solid_key (default ON).
3. classes2.dex:
   - LP1/e->g() (VideoModeUI top bar): add TopConfigItemUtil.getEisItemBuilder() (0xa0) on
     Rear camera (Camera 0 S5KHM6SX) inside the unused foldable external-preview slot.
   - com.android.camera.features.mode.capture.a->g() (PhotoModeUI top bar): add the same
     0xa0 OIS/Stabilization toggle button on Rear camera inside the unused foldable slot.
   - LZ5/L->p() (CaptureRequestBuilder): keep CONTROL_VIDEO_STABILIZATION_MODE=0 (avoiding
     MTK EIS conflicts / 0.8x crop) and drive LENS_OPTICAL_STABILIZATION_MODE directly from
     j.E0() (1=ON, 0=OFF) whenever caps.isSupportOIS() (Camera 0) is true.
   - VideoModule->updateVideoStabilization(): skip 0.8x digital preview crop branch.
"""
import hashlib
import os
import struct
import sys
import zlib

DEFAULT_APK = "/home/abdul/RomTools/ROM_WORKDIR/hos3/erofs/product/priv-app/MiuiCamera/MiuiCamera.apk"


def apply_dex_patches(dex_bytes: bytes, patches: list, dex_name: str) -> bytes:
    dex = bytearray(dex_bytes)
    for off, orig, repl, label in patches:
        assert len(orig) == len(repl), f"{label}: len mismatch {len(orig)} != {len(repl)}"
        cur = bytes(dex[off : off + len(orig)])
        if cur == repl:
            print(f"  [SKIP] {dex_name}: {label} already patched")
        elif cur == orig:
            dex[off : off + len(repl)] = repl
            print(f"  [PATCH] {dex_name}: {label} @ 0x{off:x}")
        else:
            raise RuntimeError(
                f"[{dex_name} {label}] mismatch @ 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}"
            )
    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
    return bytes(dex)


def patch_classes_dex(dex_bytes: bytes) -> bytes:
    # j.E0() @ coff=0x4f548c, unit +0x1b -> file offset 0x4f548c + 16 + 0x1b*2 = 0x4f54d2
    return apply_dex_patches(
        dex_bytes,
        [
            (
                0x4F548C + 16 + 0x1B * 2,
                bytes.fromhex("32 21 31 00"),
                bytes.fromhex("00 00 00 00"),
                "j.E0() allow Video mode (0xa2) to toggle pref_camera_movie_solid_key",
            ),
        ],
        "classes.dex",
    )


def patch_classes2_dex(dex_bytes: bytes) -> bytes:
    # 1. VideoModeUI LP1/e->g() @ coff=0x27bc0c, units +0x37..+0x73 (61 code units = 122 bytes)
    video_orig = bytes.fromhex(
        "71 00 b6 f7 00 00 0a 07 38 07 21 00 54 87 68 5f 55 77 7d 5f 39 07 1b 00 "
        "72 10 c1 4a 03 00 0a 03 38 03 15 00 71 00 ea 33 00 00 0c 03 1c 07 fe 11 "
        "6e 20 97 dd 73 00 0c 03 1f 03 fe 11 6e 10 5b 47 03 00 0a 03 38 03 03 00 "
        "01 54 38 04 0b 00 54 83 69 5f 6e 10 42 f7 03 00 0c 03 6e 20 0a e9 30 00 "
        "39 06 04 00 38 04 0b 00 54 88 69 5f 6e 10 44 f7 08 00 0c 08 6e 20 0a e9 80 00"
    )
    video_code = bytes.fromhex(
        "71 00 ed 33 00 00 "  # 0037: invoke-static {}, LZ/a;->g()Le0/o;
        "0c 07 "              # 003a: move-result-object v7
        "6e 10 30 dd 07 00 "  # 003b: invoke-virtual {v7}, Le0/o;->z()I
        "0a 07 "              # 003e: move-result v7
        "39 07 35 00 "        # 003f: if-nez v7, +0x35 (-> 0x0074)
        "62 07 fe 82 "        # 0041: sget-object v7, TopConfigItemUtil;->INSTANCE
        "6e 10 7c a6 07 00 "  # 0043: invoke-virtual {v7}, TopConfigItemUtil;->getEisItemBuilder()Lr2/e$a;
        "0c 07 "              # 0046: move-result-object v7
        "71 30 d1 00 77 00 "  # 0047: invoke-static {v7, v7, v0}, LA/b0;->m(Lr2/e$a;Lr2/e$a;ArrayList;)V
        "28 2a"               # 004a: goto +0x2a (-> 0x0074)
    )
    video_repl = video_code + b"\x00" * (len(video_orig) - len(video_code))

    # 2. PhotoModeUI capture/a->g() @ coff=0x34469c, units +0x3b..+0x77 (61 code units = 122 bytes)
    photo_orig = bytes.fromhex(
        "71 00 b6 f7 00 00 0a 08 38 08 21 00 54 98 68 5f 55 88 7d 5f 39 08 1b 00 "
        "72 10 c1 4a 04 00 0a 04 38 04 15 00 71 00 ea 33 00 00 0c 04 1c 08 fe 11 "
        "6e 20 97 dd 84 00 0c 04 1f 04 fe 11 6e 10 5b 47 04 00 0a 04 38 04 03 00 "
        "01 65 38 05 0b 00 54 94 69 5f 6e 10 42 f7 04 00 0c 04 6e 20 0a e9 40 00 "
        "39 07 04 00 38 05 0b 00 54 94 69 5f 6e 10 44 f7 04 00 0c 04 6e 20 0a e9 40 00"
    )
    photo_code = bytes.fromhex(
        "71 00 ed 33 00 00 "  # 003b: invoke-static {}, LZ/a;->g()Le0/o;
        "0c 08 "              # 003e: move-result-object v8
        "6e 10 30 dd 08 00 "  # 003f: invoke-virtual {v8}, Le0/o;->z()I
        "0a 08 "              # 0042: move-result v8
        "39 08 35 00 "        # 0043: if-nez v8, +0x35 (-> 0x0078)
        "62 08 fe 82 "        # 0045: sget-object v8, TopConfigItemUtil;->INSTANCE
        "6e 10 7c a6 08 00 "  # 0047: invoke-virtual {v8}, TopConfigItemUtil;->getEisItemBuilder()Lr2/e$a;
        "0c 08 "              # 004a: move-result-object v8
        "71 30 d1 00 88 00 "  # 004b: invoke-static {v8, v8, v0}, LA/b0;->m(Lr2/e$a;Lr2/e$a;ArrayList;)V
        "28 2a"               # 004e: goto +0x2a (-> 0x0078)
    )
    photo_repl = photo_code + b"\x00" * (len(photo_orig) - len(photo_code))

    # 3. LZ5/L->p() @ coff=0x2f7720:
    #    - unit +0x03: v0 = 0 (CONTROL_VIDEO_STABILIZATION_MODE = 0, never throw EIS&OIS)
    #    - units +0x3e..+0x5b (30 units = 60 bytes): drive LENS_OPTICAL_STABILIZATION_MODE from j.E0()
    lp_orig = bytes.fromhex(
        "39 00 05 00 38 08 03 00 07 21 1a 07 2b 5a 6e 20 34 e7 17 00 0c 07 "
        "71 20 13 72 74 00 62 07 27 5d 39 00 06 00 38 08 04 00 12 18 28 02 "
        "01 68 71 10 cb e6 08 00 0c 08 71 40 3f f3 79 68"
    )
    lp_code = bytes.fromhex(
        "71 00 22 4d 00 00 "  # 003e: invoke-static {}, Lcom/android/camera/data/data/j;->E0()Z
        "0a 08 "              # 0041: move-result v8
        "62 07 27 5d "        # 0042: sget-object v7, CaptureRequest;->LENS_OPTICAL_STABILIZATION_MODE
        "71 10 cb e6 08 00 "  # 0044: invoke-static {v8}, Ljava/lang/Integer;->valueOf(I)Ljava/lang/Integer;
        "0c 08 "              # 0047: move-result-object v8
        "71 40 3f f3 79 68 "  # 0048: invoke-static {v9, v7, v8, v6}, Ln6/L;->b(...)V
        "0e 00"               # 004b: return-void
    )
    lp_repl = lp_code + b"\x00" * (len(lp_orig) - len(lp_code))

    return apply_dex_patches(
        dex_bytes,
        [
            (0x27BC0C + 16 + 0x37 * 2, video_orig, video_repl, "VideoModeUI LP1/e->g() add Rear top-bar OIS button"),
            (0x34469C + 16 + 0x3B * 2, photo_orig, photo_repl, "PhotoModeUI capture/a->g() add Rear top-bar OIS button"),
            (0x2F7720 + 16 + 0x03 * 2, bytes.fromhex("55 80 68 55"), bytes.fromhex("12 00 00 00"), "LZ5/L->p() force EIS=0"),
            (0x2F7720 + 16 + 0x3E * 2, lp_orig, lp_repl, "LZ5/L->p() drive LENS_OPTICAL_STABILIZATION_MODE from j.E0()"),
            (0x498424 + 16 + 0x70 * 2, bytes.fromhex("39 06 34 00"), bytes.fromhex("28 34 00 00"), "VideoModule->updateVideoStabilization() skip 0.8x crop"),
        ],
        "classes2.dex",
    )


def patch_classes4_dex(dex_bytes: bytes) -> bytes:
    # Common->i6() @ coff=0x2f22dc -> return true (unlocks Super Night mode 173)
    return apply_dex_patches(
        dex_bytes,
        [
            (
                0x2F22DC + 16,
                bytes.fromhex("20 00 c1 27 0f 00"),
                bytes.fromhex("12 10 00 00 0f 00"),
                "Common->i6() -> return true (unlock Super Night mode 173)",
            ),
        ],
        "classes4.dex",
    )


def patch_apk_preserve_sig(apk_path: str):
    buf = open(apk_path, "rb").read()
    eocd_off = buf.rfind(b"PK\x05\x06")
    assert eocd_off != -1, "Missing EOCD"
    cd_entries, cd_size, cd_off = struct.unpack_from("<HII", buf, eocd_off + 10)
    assert buf[cd_off - 16 : cd_off] == b"APK Sig Block 42", "Missing APK Sig Block 42!"
    sig_size = struct.unpack_from("<Q", buf, cd_off - 24)[0]
    sig_start = cd_off - 8 - sig_size
    sig_blk = buf[sig_start:cd_off]
    print(f"Preserving APK Sig Block 42 ({len(sig_blk)} bytes)")

    entries = []
    pos = cd_off
    for _ in range(cd_entries):
        assert buf[pos : pos + 4] == b"PK\x01\x02"
        comp = struct.unpack_from("<H", buf, pos + 10)[0]
        crc, csz, usz, nlen, elen, clen = struct.unpack_from("<IIIHHH", buf, pos + 16)
        lh_off = struct.unpack_from("<I", buf, pos + 42)[0]
        rec_len = 46 + nlen + elen + clen
        cd_rec = bytearray(buf[pos : pos + rec_len])
        name = buf[pos + 46 : pos + 46 + nlen].decode("utf-8")
        entries.append((name, cd_rec, lh_off, comp, csz, usz))
        pos += rec_len

    out_local = bytearray()
    new_cd = bytearray()
    dex_patchers = {
        "classes.dex": patch_classes_dex,
        "classes2.dex": patch_classes2_dex,
        "classes4.dex": patch_classes4_dex,
    }

    for name, cd_rec, lh_off, comp, csz, usz in entries:
        assert buf[lh_off : lh_off + 4] == b"PK\x03\x04"
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end : raw_entry_end + 16]

        modified = False
        payload = None
        new_crc = new_csz = new_usz = 0

        if name in dex_patchers:
            assert comp == 0, f"Expected stored {name}, got comp={comp}"
            payload = dex_patchers[name](buf[data_start:raw_entry_end])
            new_crc = zlib.crc32(payload) & 0xFFFFFFFF
            new_csz = new_usz = len(payload)
            modified = True

        align = 4096 if (comp == 0 and name.endswith(".so")) else (4 if comp == 0 else 1)
        lh = bytearray(buf[lh_off:data_start])
        cur_data_pos = len(out_local) + len(lh)
        if align > 1 and (cur_data_pos % align) != 0:
            pad = align - (cur_data_pos % align)
            lh.extend(b"\x00" * pad)
            struct.pack_into("<H", lh, 28, lh_elen + pad)
        new_lh_off = len(out_local)

        if modified:
            if not (flag & 0x08):
                struct.pack_into("<III", lh, 14, new_crc, new_csz, new_usz)
            out_local.extend(lh)
            out_local.extend(payload)
            if flag & 0x08:
                if trailer[:4] == b"PK\x07\x08":
                    out_local.extend(struct.pack("<IIII", 0x08074B50, new_crc, new_csz, new_usz))
                else:
                    out_local.extend(struct.pack("<III", new_crc, new_csz, new_usz))
            struct.pack_into("<III", cd_rec, 16, new_crc, new_csz, new_usz)
        else:
            out_local.extend(lh)
            out_local.extend(buf[data_start:raw_entry_end])
            if flag & 0x08:
                out_local.extend(trailer[:16] if trailer[:4] == b"PK\x07\x08" else trailer[:12])

        struct.pack_into("<I", cd_rec, 42, new_lh_off)
        new_cd.extend(cd_rec)

    out = bytearray(out_local)
    out.extend(sig_blk)
    new_cd_off = len(out)
    out.extend(new_cd)
    new_eocd = bytearray(buf[eocd_off:])
    struct.pack_into("<HHII", new_eocd, 8, len(entries), len(entries), len(new_cd), new_cd_off)
    out.extend(new_eocd)

    tmp_out = apk_path + ".tmp"
    with open(tmp_out, "wb") as f:
        f.write(out)
    os.replace(tmp_out, apk_path)
    print(f"Wrote {apk_path}: size={len(out)} sha256={hashlib.sha256(out).hexdigest()}")


if __name__ == "__main__":
    apk = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_APK
    patch_apk_preserve_sig(apk)
