#!/usr/bin/env python3
"""
End-to-end builder & surgical patcher for Infinix Note 40 Pro+ 5G (Infinix-X6851B)
Active Halo Lighting (AW22XXX / V3) embedded natively into HyperOS 3:
  1. Compiles color_led_applications.java -> classes13.dex (Settings.apk MIUIX UI)
  2. Compiles battery_light_turn_on.java  -> classes4.dex  (miui-services.jar system_server engine)
  3. Patches system_ext/priv-app/Settings/Settings.apk (classes3.dex hook + resources.arsc rename +
     classes13.dex injection, preserving APK Sig Block 42 & 4B/4K alignments verbatim) + syncs Settings.dm
  4. Patches system_ext/framework/miui-services.jar (classes.dex boot + LightImpl hooks + classes4.dex)
  5. Patches product/etc/device_features/Infinix-X6851B.xml (support_led_colorful + support_led_schedule)
  6. Patches vendor SELinux Enforcing policy + vendor.x6851b.halo-compat.rc and verifies secilc RC=0
"""

import hashlib
import os
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path

SDK_ROOT = Path("/mnt/c/Users/amv31/AppData/Local/Android/Sdk")
ANDROID_JAR = SDK_ROOT / "platforms/android-36.1/android.jar"
D8_JAR = SDK_ROOT / "build-tools/36.1.0/lib/d8.jar"
SRC_DIR = Path("/mnt/c/Users/amv31/Downloads/HOS-3-Fixes-X6851B/src/x6851b/active_halo")
HOS3 = Path("/home/abdul/RomTools/ROM_WORKDIR/hos3/erofs")
SYNC_DM = Path("/mnt/c/Users/amv31/Downloads/HOS-3-Fixes-X6851B/src/sync_dm_crcs.py")


def update_dex_hashes(dex: bytearray) -> bytes:
    sha = hashlib.sha1(dex[32:]).digest()
    dex[12:32] = sha
    adler = zlib.adler32(dex[12:]) & 0xFFFFFFFF
    struct.pack_into("<I", dex, 8, adler)
    return bytes(dex)


def compile_java_to_dex(java_file: Path, stubs: dict, work_name: str) -> bytes:
    build_dir = Path(f"/tmp/{work_name}")
    if build_dir.exists():
        shutil.rmtree(build_dir)
    stub_src = build_dir / "stub_src"
    stub_cls = build_dir / "stub_cls"
    app_cls = build_dir / "app_cls"
    dex_out = build_dir / "dex_out"
    for d in (stub_src, stub_cls, app_cls, dex_out):
        d.mkdir(parents=True, exist_ok=True)

    stub_files = []
    for rel, code in stubs.items():
        p = stub_src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(code, encoding="utf-8")
        stub_files.append(str(p))

    cp = str(ANDROID_JAR)
    if stub_files:
        subprocess.run(
            ["javac", "--release", "11", "-cp", cp, "-d", str(stub_cls)] + stub_files,
            check=True,
        )
        cp = f"{stub_cls}:{ANDROID_JAR}"

    subprocess.run(
        ["javac", "--release", "11", "-cp", cp, "-d", str(app_cls), str(java_file)],
        check=True,
    )
    class_files = sorted(str(p) for p in app_cls.glob("*.class"))
    assert class_files, f"No class files produced for {java_file}"
    subprocess.run(
        [
            "java", "-cp", str(D8_JAR), "com.android.tools.r8.D8",
            "--release", "--min-api", "34",
            "--lib", str(ANDROID_JAR),
            "--output", str(dex_out),
        ] + class_files,
        check=True,
    )
    dex_bytes = (dex_out / "classes.dex").read_bytes()
    assert dex_bytes[:4] == b"dex\n"
    shutil.rmtree(build_dir, ignore_errors=True)
    print(f"Compiled {java_file.name} -> {len(dex_bytes)} B DEX ({len(class_files)} classes)")
    return dex_bytes


def build_settings_dex() -> bytes:
    stubs = {
        "androidx/preference/Preference.java": """
package androidx.preference;
import android.content.Context;
import android.util.AttributeSet;
public class Preference {
  public interface OnPreferenceChangeListener { boolean onPreferenceChange(Preference p, Object v); }
  public interface OnPreferenceClickListener { boolean onPreferenceClick(Preference p); }
  public Preference(Context c) {}
  public Preference(Context c, AttributeSet a) {}
  public void setKey(String k) {}
  public void setTitle(CharSequence t) {}
  public void setSummary(CharSequence s) {}
  public void setVisible(boolean v) {}
  public void setOrder(int o) {}
  public void setPersistent(boolean p) {}
  public void setOnPreferenceChangeListener(OnPreferenceChangeListener l) {}
  public OnPreferenceChangeListener getOnPreferenceChangeListener() { return null; }
  public void setOnPreferenceClickListener(OnPreferenceClickListener l) {}
}
""",
        "androidx/preference/TwoStatePreference.java": """
package androidx.preference;
import android.content.Context;
public abstract class TwoStatePreference extends Preference {
  public TwoStatePreference(Context c) { super(c); }
  public void setChecked(boolean checked) {}
  public boolean isChecked() { return false; }
}
""",
        "androidx/preference/CheckBoxPreference.java": """
package androidx.preference;
import android.content.Context;
public class CheckBoxPreference extends TwoStatePreference {
  public CheckBoxPreference(Context c) { super(c); }
}
""",
        "androidx/preference/PreferenceGroup.java": """
package androidx.preference;
import android.content.Context;
import android.util.AttributeSet;
public abstract class PreferenceGroup extends Preference {
  public PreferenceGroup(Context c, AttributeSet a) { super(c, a); }
  public boolean addPreference(Preference p) { return true; }
  public <T extends Preference> T findPreference(CharSequence key) { return null; }
}
""",
        "androidx/preference/PreferenceCategory.java": """
package androidx.preference;
import android.content.Context;
import android.util.AttributeSet;
public class PreferenceCategory extends PreferenceGroup {
  public PreferenceCategory(Context c, AttributeSet a) { super(c, a); }
}
""",
        "androidx/preference/PreferenceScreen.java": """
package androidx.preference;
import android.content.Context;
import android.util.AttributeSet;
public final class PreferenceScreen extends PreferenceGroup {
  public PreferenceScreen(Context c, AttributeSet a) { super(c, a); }
}
""",
        "androidx/preference/PreferenceFragmentCompat.java": """
package androidx.preference;
import android.content.Context;
public abstract class PreferenceFragmentCompat {
  public Context getContext() { return null; }
  public PreferenceScreen getPreferenceScreen() { return null; }
  public <T extends Preference> T findPreference(CharSequence key) { return null; }
}
""",
        "miuix/preference/PreferenceCategory.java": """
package miuix.preference;
import android.content.Context;
import android.util.AttributeSet;
public class PreferenceCategory extends androidx.preference.PreferenceCategory {
  public PreferenceCategory(Context c, AttributeSet a) { super(c, a); }
}
""",
        "miuix/preference/CheckBoxPreference.java": """
package miuix.preference;
import android.content.Context;
public class CheckBoxPreference extends androidx.preference.CheckBoxPreference {
  public CheckBoxPreference(Context c) { super(c); }
}
""",
        "miuix/preference/DropDownPreference.java": """
package miuix.preference;
import android.content.Context;
public class DropDownPreference extends androidx.preference.Preference {
  public DropDownPreference(Context c) { super(c); }
  public void setEntries(CharSequence[] entries) {}
  public void setEntryValues(CharSequence[] values) {}
  public void setValue(String value) {}
}
""",
        "miuix/preference/TextPreference.java": """
package miuix.preference;
import android.content.Context;
public class TextPreference extends androidx.preference.Preference {
  public TextPreference(Context c) { super(c); }
}
""",
    }
    return compile_java_to_dex(SRC_DIR / "color_led_applications.java", stubs, "_halo_ui_build")


def build_service_dex() -> bytes:
    stubs = {
        "android/app/ContextImpl.java": """
package android.app;
import android.content.Context;
public abstract class ContextImpl extends Context {}
""",
        "android/app/ActivityThread.java": """
package android.app;
public final class ActivityThread {
  public static ActivityThread currentActivityThread() { return null; }
  public ContextImpl getSystemContext() { return null; }
}
""",
    }
    return compile_java_to_dex(SRC_DIR / "battery_light_turn_on.java", stubs, "_halo_svc_build")


def patch_settings_apk(dex13: bytes) -> None:
    apk_path = HOS3 / "system_ext/priv-app/Settings/Settings.apk"
    buf = apk_path.read_bytes()

    # Locate EOCD, CD, and APK Sig Block 42
    eocd_off = buf.rfind(b"PK\x05\x06")
    assert eocd_off != -1
    cd_entries, cd_size, cd_off = struct.unpack_from("<HII", buf, eocd_off + 10)
    sig_magic = b"APK Sig Block 42"
    assert buf[cd_off - 16:cd_off] == sig_magic, "Missing APK Sig Block 42!"
    sig_size = struct.unpack_from("<Q", buf, cd_off - 24)[0]
    sig_start = cd_off - 8 - sig_size
    sig_blk = buf[sig_start:cd_off]

    # Parse all CD entries
    entries = []
    pos = cd_off
    for _ in range(cd_entries):
        assert buf[pos:pos+4] == b"PK\x01\x02"
        comp = struct.unpack_from("<H", buf, pos + 10)[0]
        crc, csz, usz, nlen, elen, clen = struct.unpack_from("<IIIHHH", buf, pos + 16)
        lh_off = struct.unpack_from("<I", buf, pos + 42)[0]
        rec_len = 46 + nlen + elen + clen
        cd_rec = bytearray(buf[pos:pos+rec_len])
        name = buf[pos+46:pos+46+nlen].decode("utf-8")
        entries.append((name, cd_rec, lh_off, comp, csz, usz))
        pos += rec_len

    ORIG_SETUP = bytes.fromhex("1a0026996e20d81602000c005b2053d62201ea1a7020279221006e20c41610000e00")
    REPL_SETUP = bytes.fromhex(
        "1a002699"          # const-string v0, "color_led_applications"
        "711014f80000"      # invoke-static {v0}, Class.forName
        "0c00"              # move-result-object v0
        "6e1024f80000"      # invoke-virtual {v0}, Class.newInstance
        "0c00"              # move-result-object v0
        "6e2086f82000"      # invoke-virtual {v0, v2}, Object.equals
        "0e00"              # return-void
        "000000000000"      # 3 nops
    )
    assert len(ORIG_SETUP) == 34 and len(REPL_SETUP) == 34

    ORIG_ARSC = b"\x0d\x0dLight effects\x00"
    REPL_ARSC = b"\x0b\x0bActive Halo\x00\x00\x00"
    assert len(ORIG_ARSC) == len(REPL_ARSC)

    out_local = bytearray()
    new_cd = bytearray()
    dex3_patched = False
    arsc_patched = False
    replaced_dex13 = False

    def append_stored_entry(name_str: str, payload: bytes):
        name_b = name_str.encode("utf-8")
        crc = zlib.crc32(payload) & 0xFFFFFFFF
        sz = len(payload)
        lh = bytearray(struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, 0, 0, 0, crc, sz, sz, len(name_b), 0))
        lh.extend(name_b)
        cur_data = len(out_local) + len(lh)
        pad = (4 - (cur_data % 4)) % 4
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

    for idx, (name, cd_rec, lh_off, comp, csz, usz) in enumerate(entries):
        if name == "classes13.dex":
            # Will re-emit fresh classes13.dex below
            continue
        assert buf[lh_off:lh_off+4] == b"PK\x03\x04"
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end:raw_entry_end + 16]

        modified = False
        payload = None
        new_crc = new_csz = new_usz = 0

        if name == "classes3.dex":
            assert comp == 0
            dex = bytearray(buf[data_start:raw_entry_end])
            off = 0x3E5040 + 16
            cur = bytes(dex[off:off+34])
            if cur == ORIG_SETUP:
                dex[off:off+34] = REPL_SETUP
                print("Settings classes3.dex: patched ColorLedSettings.setupManageNotification")
            elif cur == REPL_SETUP:
                print("Settings classes3.dex: already patched (idempotent)")
            else:
                raise ValueError(f"Unexpected bytes at classes3.dex 0x{off:x}: {cur.hex()}")
            payload = update_dex_hashes(dex)
            new_crc = zlib.crc32(payload) & 0xFFFFFFFF
            new_csz = new_usz = len(payload)
            modified = True
            dex3_patched = True
        elif name == "resources.arsc":
            assert comp == 0
            arsc = bytearray(buf[data_start:raw_entry_end])
            off = 0x43C4CB
            cur = bytes(arsc[off:off+len(ORIG_ARSC)])
            if cur == ORIG_ARSC:
                arsc[off:off+len(ORIG_ARSC)] = REPL_ARSC
                print("Settings resources.arsc: renamed 'Light effects' -> 'Active Halo'")
            elif cur == REPL_ARSC:
                print("Settings resources.arsc: already renamed (idempotent)")
            else:
                raise ValueError(f"Unexpected bytes at resources.arsc 0x{off:x}: {cur!r}")
            payload = bytes(arsc)
            new_crc = zlib.crc32(payload) & 0xFFFFFFFF
            new_csz = new_usz = len(payload)
            modified = True
            arsc_patched = True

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

    assert dex3_patched and arsc_patched
    append_stored_entry("classes13.dex", dex13)
    new_total_entries = sum(1 for n, *_ in entries if n != "classes13.dex") + 1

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

    apk_path.write_bytes(out)

    # Full ZIP + alignment verification
    with zipfile.ZipFile(apk_path, "r") as zf:
        bad = zf.testzip()
        assert bad is None, f"Settings.apk CRC failure on {bad}"
        assert "classes13.dex" in zf.namelist()
        for info in zf.infolist():
            if info.compress_type == 0:
                ln, le = struct.unpack_from("<HH", out, info.header_offset + 26)
                doff = info.header_offset + 30 + ln + le
                req = 4096 if info.filename.endswith(".so") else 4
                assert doff % req == 0, f"Unaligned {info.filename} @ 0x{doff:x}"
    print(f"Settings.apk verified OK ({len(out)} B, Sig Block 42 preserved, classes13.dex injected)")

    # Sync Settings.dm CRCs if present
    dm_path = apk_path.with_suffix(".dm")
    if dm_path.exists() and SYNC_DM.exists():
        subprocess.run(["python3", str(SYNC_DM), str(apk_path), str(dm_path)], check=True)
        print("Synced Settings.dm DEX CRCs cleanly")


def patch_miui_services_jar(dex4: bytes) -> None:
    jar_path = HOS3 / "system_ext/framework/miui-services.jar"

    ORIG_REG = bytes.fromhex(
        "5530e03c380017007010ab5e03000a00380011007010ac5e03000a0038000b005430c53c5431c63c5432d13c6e30950610020e00"
    )
    REPL_REG = bytes.fromhex(
        "1a0088d2"          # const-string v0, "battery_light_turn_on"
        "711067e80000"      # invoke-static {v0}, Class.forName
        "0c00"              # move-result-object v0
        "6e1089e80000"      # invoke-virtual {v0}, Class.newInstance
        "0c00"              # move-result-object v0
        "6e2017e93000"      # invoke-virtual {v0, v3}, Object.equals
        "0e00"              # return-void
    ) + (b"\x00\x00" * 12)
    assert len(ORIG_REG) == 52 and len(REPL_REG) == 52

    ORIG_REAL = bytes.fromhex(
        "22088d23701088e908001b00b78401006e2093e908000c085270a13c6e208ee908000c081a00e72f6e2093e908000c08"
        "7110cfe801000c006e2093e908000c081a00ed2f6e2093e908000c086e208ee9a8000c081a00e30a6e2093e908000c08"
        "6e208ee9b8000c081a007d0a6e2093e908000c086e208ee998000c086e10a0e908000c081a00f5877120660d8000"
    )
    REPL_REAL = bytes.fromhex(
        "1a0888d2"          # pc+0:  const-string v8, "battery_light_turn_on"
        "711067e80800"      # pc+2:  invoke-static {v8}, Class.forName
        "0c00"              # pc+5:  move-result-object v0
        "6e1089e80000"      # pc+6:  invoke-virtual {v0}, Class.newInstance
        "0c00"              # pc+9:  move-result-object v0
        "38010600"          # pc+10: if-eqz v1, +6 (-> pc+16)
        "6e2017e97000"      # pc+12: invoke-virtual {v0, v7}, Object.equals (LightImpl -> ON)
        "2804"              # pc+15: goto +4 (-> pc+19)
        "6e2017e98000"      # pc+16: invoke-virtual {v0, v8}, Object.equals (String -> OFF)
    ) + (b"\x00\x00" * 52)
    assert len(ORIG_REAL) == 142 and len(REPL_REAL) == 142

    entries = []
    with zipfile.ZipFile(jar_path, "r") as zin:
        for zi in zin.infolist():
            if zi.filename == "classes4.dex":
                continue
            data = zin.read(zi.filename)
            if zi.filename == "classes.dex":
                dex = bytearray(data)
                off1 = 0x34FB40 + 16
                c1 = bytes(dex[off1:off1+52])
                if c1 == ORIG_REG:
                    dex[off1:off1+52] = REPL_REG
                    print("miui-services classes.dex: patched MiuiLightsService.registerAudioPlaybackCallback")
                elif c1 == REPL_REG:
                    print("miui-services classes.dex: registerAudioPlaybackCallback already patched")
                else:
                    raise ValueError(f"Unexpected bytes at registerAudioPlaybackCallback: {c1.hex()}")

                off2 = 0x34DCC8 + 16 + 48 * 2
                c2 = bytes(dex[off2:off2+142])
                if c2 == ORIG_REAL:
                    dex[off2:off2+142] = REPL_REAL
                    print("miui-services classes.dex: patched LightImpl.realSetLightLocked")
                elif c2 == REPL_REAL:
                    print("miui-services classes.dex: realSetLightLocked already patched")
                else:
                    raise ValueError(f"Unexpected bytes at realSetLightLocked: {c2.hex()}")
                data = update_dex_hashes(dex)
            entries.append((zi.filename, zi.compress_type, data))
    entries.append(("classes4.dex", zipfile.ZIP_STORED, dex4))

    # Write ZIP with exact 4-byte alignment on all Stored .dex entries
    out_local = bytearray()
    out_cd = bytearray()
    for name, comp, raw in entries:
        name_b = name.encode("utf-8")
        crc = zlib.crc32(raw) & 0xFFFFFFFF
        usz = len(raw)
        if comp == 0:
            payload = raw
        else:
            co = zlib.compressobj(9, zlib.DEFLATED, -15)
            payload = co.compress(raw) + co.flush()
        csz = len(payload)
        lh = bytearray(struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, comp, 0, 0, crc, csz, usz, len(name_b), 0))
        lh.extend(name_b)
        if comp == 0:
            pad = (4 - ((len(out_local) + len(lh)) % 4)) % 4
            if pad:
                lh.extend(b"\x00" * pad)
                struct.pack_into("<H", lh, 28, pad)
        lh_off = len(out_local)
        out_local.extend(lh)
        out_local.extend(payload)
        cd = bytearray(struct.pack(
            "<IHHHHHHIIIHHHHHII",
            0x02014B50, 20, 20, 0, comp, 0, 0, crc, csz, usz, len(name_b), 0, 0, 0, 0, 0, lh_off
        ))
        cd.extend(name_b)
        out_cd.extend(cd)

    cd_off = len(out_local)
    eocd = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(entries), len(entries), len(out_cd), cd_off, 0)
    out = bytes(out_local) + bytes(out_cd) + eocd
    jar_path.write_bytes(out)

    with zipfile.ZipFile(jar_path, "r") as zf:
        assert zf.testzip() is None
        for info in zf.infolist():
            if info.filename.endswith(".dex"):
                assert info.compress_type == 0
                ln, le = struct.unpack_from("<HH", out, info.header_offset + 26)
                assert (info.header_offset + 30 + ln + le) % 4 == 0
    print(f"miui-services.jar verified OK ({len(out)} B, classes4.dex injected & 4B-aligned)")


def patch_product_xml() -> None:
    xml_path = HOS3 / "product/etc/device_features/Infinix-X6851B.xml"
    txt = xml_path.read_text(encoding="utf-8")
    changed = False
    anchor = '    <bool name="support_led_color">false</bool>'
    assert anchor in txt, "Anchor not found in Infinix-X6851B.xml"
    adds = []
    if 'name="support_led_colorful"' not in txt:
        adds.append('    <bool name="support_led_colorful">true</bool>')
    if 'name="support_led_schedule"' not in txt:
        adds.append('    <bool name="support_led_schedule">true</bool>')
    if adds:
        txt = txt.replace(anchor, anchor + "\n" + "\n".join(adds), 1)
        xml_path.write_text(txt, encoding="utf-8", newline="\n")
        print(f"Infinix-X6851B.xml: added {len(adds)} Active Halo feature flags")
    else:
        print("Infinix-X6851B.xml: Active Halo flags already present")


def patch_vendor_selinux_and_init() -> None:
    # 1. vendor.x6851b.halo-compat.rc (tran_led_cmd + aw22xxx_led/reg for custom 6-LED SRAM)
    rc_path = HOS3 / "vendor/etc/init/vendor.x6851b.halo-compat.rc"
    rc_path.write_text(
        "# Infinix X6851B Active Halo (AW22127) permissions\n"
        "on boot\n"
        "    chown system system /sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/tran_led_cmd\n"
        "    chmod 0666 /sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/tran_led_cmd\n"
        "    restorecon /sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/tran_led_cmd\n"
        "    chown system system /sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg\n"
        "    chmod 0666 /sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg\n"
        "    restorecon /sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg\n"
        "\n"
        "on property:sys.boot_completed=1\n"
        "    chown system system /sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg\n"
        "    chmod 0666 /sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg\n"
        "    restorecon /sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg\n",
        encoding="utf-8",
        newline="\n",
    )
    print("Updated vendor/etc/init/vendor.x6851b.halo-compat.rc")

    # 2. vendor_file_contexts
    fc_path = HOS3 / "vendor/etc/selinux/vendor_file_contexts"
    fc_txt = fc_path.read_text(encoding="utf-8")
    fc_lines = [
        r"/sys/devices/platform/11ed0000\.i2c/i2c-0/0-006a/tran_led_cmd u:object_r:sysfs_tran_led_file:s0",
        r"/sys/devices/platform/11ed0000\.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg u:object_r:sysfs_tran_led_file:s0",
    ]
    added_fc = []
    for line in fc_lines:
        if line not in fc_txt:
            added_fc.append(line)
    if added_fc:
        if not fc_txt.endswith("\n"):
            fc_txt += "\n"
        fc_txt += "# X6851B Active Halo AW22127 sysfs nodes\n" + "\n".join(added_fc) + "\n"
        fc_path.write_text(fc_txt, encoding="utf-8", newline="\n")
        print(f"Updated vendor_file_contexts (+{len(added_fc)} AW22127 entries)")

    # 3. vendor_sepolicy.cil
    cil_path = HOS3 / "vendor/etc/selinux/vendor_sepolicy.cil"
    cil_txt = cil_path.read_text(encoding="utf-8")
    marker = "; === END X6851B_ENFORCING_RULES ==="
    assert marker in cil_txt
    new_rules = [
        "(allow system_server sysfs_tran_led_file (file (getattr open read write)))",
        "(allow system_app sysfs_tran_led_file (file (getattr open read write)))",
        '(genfscon sysfs "/devices/platform/11ed0000.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg" (u object_r sysfs_tran_led_file ((s0) (s0))))',
    ]
    existing = set(l.strip() for l in cil_txt.splitlines())
    to_add = [r for r in new_rules if r not in existing]
    if to_add:
        block = "; X6851B Active Halo AW22XXX Enforcing rules\n" + "\n".join(to_add) + "\n" + marker
        cil_txt = cil_txt.replace(marker, block, 1)
        cil_path.write_text(cil_txt, encoding="utf-8", newline="\n")
        print(f"Added {len(to_add)} Active Halo Enforcing rules to vendor_sepolicy.cil")

    # 4. Validate full merged CIL via secilc!
    r = subprocess.run(
        ["bash", "/mnt/c/Users/amv31/.gemini/antigravity/brain/b1c09464-3334-4b0a-ac90-68e44300eac6/scratch/test_secilc.sh"],
        capture_output=True,
        text=True,
    )
    print(r.stdout.strip())
    if r.returncode != 0:
        print(r.stderr)
        raise SystemExit(f"secilc FAILED rc={r.returncode}")


def main():
    dex13 = build_settings_dex()
    dex4 = build_service_dex()
    patch_settings_apk(dex13)
    patch_miui_services_jar(dex4)
    patch_product_xml()
    patch_vendor_selinux_and_init()
    print("\nALL ACTIVE HALO PATCHES BUILT & VERIFIED CLEANLY!")


if __name__ == "__main__":
    main()
