#!/usr/bin/env python3
"""
X6851B (MT6855) permanent Panorama fix for HyperOS 3 MiuiCamera.apk (OS3.0.6.0.WMFMIXM):
1. Patches Qigsaw panorama split (8.4.1@17) native libraries:
   - libmorpho_sensor_fusion.so @ vaddr 0xb214: short-circuit Morpho OEM property
     foreach callback so ctx[+112] = 1 (avoids morsf_verify_uid__ non-exec SIGSEGV trap).
   - libmorpho_panorama_gp3.so @ vaddr 0xd00d0: short-circuit Morpho OEM property
     foreach callback so ctx[+112] = 1 (avoids mor_gp3_verify_uid__ trap & 1024B buffer shrink).
   - libmorpho_panorama_gp3.so @ vaddr 0x2bd424: neutralize hardcoded 2019-12-30 date
     expiration check in morpho_Wdr2_initializeWithParameter2 (csel -> mov w21, wzr).
2. Embeds the patched panorama split inside MiuiCamera.apk as assets/panorama.zip
   (builtIn=true, url="assets://panorama.zip") with updated split & jniLib MD5/size
   in assets/qigsaw_5.0.0.0_2.0.json so Panorama works 100% offline across factory resets.
3. Patches classes4.dex Qigsaw split signature validation (SignatureValidator.validateSplit
   -> return true; SplitInstallerImpl.verifySignature -> return-void) while preserving
   MiuiCamera.apk's APK Sig Block 42 and 4096-byte .so / 4-byte stored alignment.
"""
import hashlib
import json
import os
import struct
import sys
import zipfile
import zlib

DEFAULT_SRC_APK = "/mnt/c/Users/amv31/Downloads/HOS-Fixes-X6851B/kitchen_stage_v3/product/priv-app/MiuiCamera/MiuiCamera.apk"
DEFAULT_DST_APK = "/home/abdul/RomTools/ROM_WORKDIR/hos3/erofs/product/priv-app/MiuiCamera/MiuiCamera.apk"
DEFAULT_PANO_APK = "/mnt/c/Users/amv31/.gemini/antigravity/brain/b1c09464-3334-4b0a-ac90-68e44300eac6/scratch/panorama.apk"
QIGSAW_JSON_PATH = "assets/qigsaw_5.0.0.0_2.0.json"

def elf_vaddr_to_offset(data: bytes, vaddr: int) -> int:
    assert data[:4] == b"\x7fELF" and data[4] == 2
    e_phoff = struct.unpack_from("<Q", data, 32)[0]
    e_phentsize = struct.unpack_from("<H", data, 54)[0]
    e_phnum = struct.unpack_from("<H", data, 56)[0]
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, _, p_offset, p_vaddr, _, p_filesz, _, _ = struct.unpack_from("<IIQQQQQQ", data, off)
        if p_type == 1 and p_vaddr <= vaddr < p_vaddr + p_filesz:
            return p_offset + (vaddr - p_vaddr)
    raise ValueError(f"vaddr 0x{vaddr:x} not mapped in PT_LOAD")

def patch_arm64(buf: bytearray, vaddr: int, orig: list, repl: list, label: str):
    foff = elf_vaddr_to_offset(buf, vaddr)
    cur = [struct.unpack_from("<I", buf, foff + 4 * i)[0] for i in range(len(orig))]
    if cur == repl:
        print(f"  [SKIP] {label} already patched")
        return
    if cur != orig:
        raise RuntimeError(f"[{label}] mismatch @ 0x{vaddr:x}: got {[hex(x) for x in cur]}, expected {[hex(x) for x in orig]}")
    for i, w in enumerate(repl):
        struct.pack_into("<I", buf, foff + 4 * i, w)
    print(f"  [PATCH] {label} @ vaddr=0x{vaddr:x} (foff=0x{foff:x})")

def build_patched_panorama_zip(src_pano_apk: str, out_pano_zip: str):
    lib_hashes = {}
    with zipfile.ZipFile(src_pano_apk, "r") as zin, zipfile.ZipFile(out_pano_zip, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "lib/arm64-v8a/libmorpho_sensor_fusion.so":
                buf = bytearray(data)
                patch_arm64(
                    buf, 0xb214,
                    [0xf9404023, 0xaa0103e2, 0x90000001],
                    [0x52800028, 0xb9007028, 0xd65f03c0],
                    "libmorpho_sensor_fusion.so OEM foreach callback"
                )
                data = bytes(buf)
                lib_hashes["libmorpho_sensor_fusion.so"] = (hashlib.md5(data).hexdigest(), len(data))
            elif info.filename == "lib/arm64-v8a/libmorpho_panorama_gp3.so":
                buf = bytearray(data)
                patch_arm64(
                    buf, 0xd00d0,
                    [0xf9404c23, 0xaa0103e2, 0x90000001],
                    [0x52800028, 0xb9007028, 0xd65f03c0],
                    "libmorpho_panorama_gp3.so OEM foreach callback"
                )
                patch_arm64(
                    buf, 0x2bd424,
                    [0x1a9fc2b5],
                    [0x2a1f03f5],
                    "libmorpho_panorama_gp3.so Wdr2 2019-12-30 date check"
                )
                data = bytes(buf)
                lib_hashes["libmorpho_panorama_gp3.so"] = (hashlib.md5(data).hexdigest(), len(data))
            ni = zipfile.ZipInfo(info.filename, date_time=(2009, 1, 1, 0, 0, 0))
            ni.compress_type = info.compress_type
            ni.external_attr = info.external_attr
            zout.writestr(ni, data, compress_type=info.compress_type)
    raw = open(out_pano_zip, "rb").read()
    pano_md5 = hashlib.md5(raw).hexdigest()
    pano_size = len(raw)
    print(f"Built patched panorama.zip: size={pano_size} md5={pano_md5}")
    for k, (h, sz) in lib_hashes.items():
        print(f"  {k}: size={sz} md5={h}")
    return raw, pano_md5, pano_size, lib_hashes

def patch_classes4_dex(dex_bytes: bytes) -> bytes:
    dex = bytearray(dex_bytes)
    patches = [
        # invoke-static {v5}, ... (6 bytes: 71 10 cc 3e 05 00) -> const/4 v0, 1; return v0; nop (6 bytes)
        (0x2b94e4 + 16, bytes.fromhex("71 10 cc 3e 05 00"), bytes.fromhex("12 10 0f 00 00 00"), "SignatureValidator.validateSplit -> true"),
        # iget-object v0, v3, field (4 bytes: 54 30 fe 4c) -> return-void; nop (4 bytes)
        (0x2bbcd8 + 16, bytes.fromhex("54 30 fe 4c"), bytes.fromhex("0e 00 00 00"), "SplitInstallerImpl.verifySignature -> return-void"),
        # SplitDownloadPreprocessor.copyBuiltInSplit (+0x92..+0xa7 inside try 0x82..0x112):
        # Xiaomi called tmp.setReadOnly() BEFORE new FileOutputStream(tmp) causing EACCES on built-in splits!
        # Move tmp.setReadOnly() AFTER FileUtil.copyFile(is, fos) and BEFORE tmp.renameTo(splitApk).
        (
            0x2b99f0 + 16 + 0x92,
            bytes.fromhex("6e 10 c6 b0 0a 00 22 06 c0 1d 70 20 d8 b0 a6 00 71 20 e9 3d 65 00"),
            bytes.fromhex("22 06 c0 1d 70 20 d8 b0 a6 00 71 20 e9 3d 65 00 6e 10 c6 b0 0a 00"),
            "SplitDownloadPreprocessor.copyBuiltInSplit move setReadOnly after copyFile",
        ),
    ]
    for off, orig, repl, label in patches:
        cur = bytes(dex[off : off + len(orig)])
        if cur == repl:
            print(f"  [SKIP] {label} already patched")
        elif cur == orig:
            dex[off : off + len(repl)] = repl
            print(f"  [PATCH] {label} @ 0x{off:x}")
        else:
            raise RuntimeError(f"[{label}] mismatch @ 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}")
    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
    return bytes(dex)

def patch_micamera_apk_preserve_sig(src_apk: str, dst_apk: str, pano_apk: str):
    tmp_pano = "/tmp/panorama_patched.zip"
    pano_bytes, pano_md5, pano_size, lib_hashes = build_patched_panorama_zip(pano_apk, tmp_pano)
    if os.path.exists(tmp_pano):
        os.remove(tmp_pano)

    buf = open(src_apk, "rb").read()
    eocd_off = buf.rfind(b"PK\x05\x06")
    assert eocd_off != -1, "Missing EOCD"
    cd_entries, cd_size, cd_off = struct.unpack_from("<HII", buf, eocd_off + 10)
    assert buf[cd_off - 16 : cd_off] == b"APK Sig Block 42", "Missing APK Sig Block 42 in source APK!"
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
    dex4_patched = False
    json_patched = False

    def append_stored_entry(name_str: str, payload: bytes, align: int = 4):
        name_b = name_str.encode("utf-8")
        crc = zlib.crc32(payload) & 0xFFFFFFFF
        sz = len(payload)
        lh = bytearray(struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, 0, 0, 0, crc, sz, sz, len(name_b), 0))
        lh.extend(name_b)
        cur_data = len(out_local) + len(lh)
        pad = (align - (cur_data % align)) % align
        if pad:
            lh.extend(b"\x00" * pad)
            struct.pack_into("<H", lh, 28, pad)
        new_lh_off = len(out_local)
        out_local.extend(lh)
        out_local.extend(payload)
        cd = bytearray(struct.pack(
            "<IHHHHHHIIIHHHHHII",
            0x02014B50, 20, 20, 0, 0, 0, 0, crc, sz, sz, len(name_b), 0, 0, 0, 0, 0, new_lh_off
        ))
        cd.extend(name_b)
        new_cd.extend(cd)

    for name, cd_rec, lh_off, comp, csz, usz in entries:
        if name == "assets/panorama.zip":
            continue
        assert buf[lh_off : lh_off + 4] == b"PK\x03\x04"
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end : raw_entry_end + 16]

        modified = False
        payload = None
        new_crc = new_csz = new_usz = 0

        if name == "classes4.dex":
            assert comp == 0, f"Expected stored classes4.dex, got comp={comp}"
            payload = patch_classes4_dex(buf[data_start:raw_entry_end])
            new_crc = zlib.crc32(payload) & 0xFFFFFFFF
            new_csz = new_usz = len(payload)
            modified = True
            dex4_patched = True
        elif name == QIGSAW_JSON_PATH:
            raw_json = buf[data_start:raw_entry_end]
            if comp == 8:
                raw_json = zlib.decompress(raw_json, -15)
            j = json.loads(raw_json.decode("utf-8"))
            found = False
            for sp in j.get("splits", []):
                if sp.get("splitName") == "panorama":
                    sp["builtIn"] = True
                    sp["url"] = "assets://panorama.zip"
                    sp["md5"] = pano_md5
                    sp["size"] = pano_size
                    for nl in sp.get("nativeLibraries", []):
                        for lib in nl.get("jniLibs", []):
                            lname = lib.get("name")
                            if lname in lib_hashes:
                                lib["md5"], lib["size"] = lib_hashes[lname]
                    found = True
            assert found, "panorama split entry missing"
            new_raw = json.dumps(j, separators=(",", ":")).encode("utf-8")
            new_crc = zlib.crc32(new_raw) & 0xFFFFFFFF
            new_usz = len(new_raw)
            if comp == 8:
                co = zlib.compressobj(9, zlib.DEFLATED, -15)
                payload = co.compress(new_raw) + co.flush()
            else:
                payload = new_raw
            new_csz = len(payload)
            modified = True
            json_patched = True
            print(f"  [PATCH] Updated {QIGSAW_JSON_PATH} (builtIn=true, assets://panorama.zip)")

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
                    dd = bytearray(trailer[:16])
                    struct.pack_into("<III", dd, 4, new_crc, new_csz, new_usz)
                    out_local.extend(dd)
                else:
                    dd = bytearray(trailer[:12])
                    struct.pack_into("<III", dd, 0, new_crc, new_csz, new_usz)
                    out_local.extend(dd)
            struct.pack_into("<III", cd_rec, 16, new_crc, new_csz, new_usz)
        else:
            out_local.extend(lh)
            out_local.extend(buf[data_start:raw_entry_end])
            if flag & 0x08:
                dd_len = 16 if trailer[:4] == b"PK\x07\x08" else 12
                out_local.extend(trailer[:dd_len])

        struct.pack_into("<I", cd_rec, 42, new_lh_off)
        new_cd.extend(cd_rec)

    assert dex4_patched and json_patched
    append_stored_entry("assets/panorama.zip", pano_bytes, align=4)
    print("  [ADD] assets/panorama.zip (ZIP_STORED, 4-byte aligned)")
    new_total_entries = sum(1 for n, *_ in entries if n != "assets/panorama.zip") + 1

    # Pad local area to 4096 before APK Sig Block 42
    if len(out_local) % 4096 != 0:
        out_local.extend(b"\x00" * (4096 - (len(out_local) % 4096)))

    out = bytearray(out_local)
    out.extend(sig_blk)
    new_cd_off = len(out)
    out.extend(new_cd)
    eocd = bytearray(buf[eocd_off:])
    struct.pack_into("<HHII", eocd, 8, new_total_entries, new_total_entries, len(new_cd), new_cd_off)
    out.extend(eocd)

    with open(dst_apk, "wb") as f:
        f.write(out)
    os.chmod(dst_apk, 0o644)

    # Verify ZIP integrity, Sig Block 42, and .so 4096 alignment
    assert out[new_cd_off - 16 : new_cd_off] == b"APK Sig Block 42"
    with zipfile.ZipFile(dst_apk, "r") as zf:
        bad = zf.testzip()
        assert bad is None, f"ZIP corrupted at {bad}"
        for info in zf.infolist():
            if info.compress_type == 0 and info.filename.endswith(".so"):
                lh_o = info.header_offset
                nl, el = struct.unpack_from("<HH", out, lh_o + 26)
                doff = lh_o + 30 + nl + el
                assert doff % 4096 == 0, f"Unaligned .so: {info.filename} @ 0x{doff:x}"
    sha = hashlib.sha256(out).hexdigest()
    print(f"DONE (APK Sig Block 42 + 4K .so aligned + testzip OK): {dst_apk} ({len(out)} bytes, SHA256={sha})")

if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SRC_APK
    dst = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_DST_APK
    pano = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_PANO_APK
    patch_micamera_apk_preserve_sig(src, dst, pano)
