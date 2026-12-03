#!/usr/bin/env python3
"""
apply_x6851b_stage_v3.py - Stage & apply the final reverse-engineered X6851B wave into /data/DNA/DNA_hos3/:
  1. Dual-UUID libmisoundfx.so (Xiaomi Sound + Dolby Atmos) + audio_effects.xml + Infinix-X6851B.xml + dolby.dax.support=true
  2. X6851B PlaybackVolAna_AudioParam.xml (speaker_pga 10 -> 8, +2 dB speaker gain)
  3. X6851B powercontable.xml + powerscntbl.xml (MT6855 + PowerVR BXM-8-256) + init.cgroup.rc
  4. X6851B vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk (1000 -> 5000 mAh power_profile.xml)
  5. X6851B vendor/etc/media_codecs_c2.xml (979,200 blocks/sec for 1080x2436@60/90fps AVC/HEVC + VBR,CBR,CQ)
  6. miui-wifi-service.jar + perfinit_bdsize_zram.conf (Infinix-X6851B) + enable_video_depth + miuibooster_auth.json + privapp-permissions-miui-{comms,widgets}.xml
  7. 41x .dm ART baseline profiles (skipping MiuiCamera.dm) + NFC oat (.odex/.vdex)
  8. Patched MiuiCamera_x6851b.apk (Hook #13 sessionType=0 + Rear 720P@240 / 1080P@120 SMVR) + libmtkcam_pipelinemodel_session.so (MT6855 HAL operationMode fix)
  9. Merge missing core MIUI apps, overlays, telephony configs, and privapp permissions from /mi_ext/product/ into /product/
 10. Set marketname, model, and net.bt.name to "Infinix Note 40 Pro+ 5G" across all partition build.prop files
 11. Full DEBLOAT_DIRS removal (~450-580 MB live RAM freed) + DNA config/*_{fs_config,file_contexts} sync
"""
import os
import shutil
import subprocess
import sys

ROOT = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B"
RE = os.path.join(ROOT, "work", "re_fixes")
WORK = os.path.join(ROOT, "work")
REPO = os.path.join(ROOT, "repo")
STAGE3 = os.path.join(ROOT, "kitchen_stage_v3")

def build_local_stage():
    if os.path.exists(STAGE3):
        shutil.rmtree(STAGE3)
    for d in [
        "vendor/lib64/soundfx",
        "vendor/lib64/mt6855",
        "vendor/etc/audio_param",
        "vendor/etc/init/hw",
        "vendor/overlay/FrameworkResOverlay",
        "product/etc/device_features",
        "product/etc/miuibooster",
        "product/etc/permissions",
        "product/media/wallpaper/sysui_editor_wallpaper_group",
        "product/priv-app/MiuiCamera",
        "system_ext/etc",
        "system_ext/framework",
        "system/system/bin",
        "system/system/framework/oat/arm",
        "system/system/framework/oat/arm64",
    ]:
        os.makedirs(os.path.join(STAGE3, d), exist_ok=True)

    # 1. Dual-UUID libmisoundfx.so + audio_effects.xml + Infinix-X6851B.xml
    shutil.copy2(os.path.join(RE, "libmisoundfx.so"), os.path.join(STAGE3, "vendor/lib64/soundfx/libmisoundfx.so"))
    shutil.copy2(os.path.join(RE, "audio_effects.xml"), os.path.join(STAGE3, "vendor/etc/audio_effects.xml"))
    shutil.copy2(os.path.join(WORK, "Infinix-X6851B.xml"), os.path.join(STAGE3, "product/etc/device_features/Infinix-X6851B.xml"))

    # 2. X6851B PlaybackVolAna_AudioParam.xml (+2 dB speaker gain)
    shutil.copy2(os.path.join(RE, "PlaybackVolAna_AudioParam.xml"), os.path.join(STAGE3, "vendor/etc/audio_param/PlaybackVolAna_AudioParam.xml"))

    # 3. X6851B PowerHAL XMLs + init.cgroup.rc
    shutil.copy2(os.path.join(RE, "powercontable.xml"), os.path.join(STAGE3, "vendor/etc/powercontable.xml"))
    shutil.copy2(os.path.join(RE, "powerscntbl.xml"), os.path.join(STAGE3, "vendor/etc/powerscntbl.xml"))
    shutil.copy2(os.path.join(RE, "init.cgroup.rc"), os.path.join(STAGE3, "vendor/etc/init/hw/init.cgroup.rc"))

    # 4. X6851B 5000mAh Vendor FrameworkResOverlay.apk
    shutil.copy2(os.path.join(RE, "FrameworkResOverlay.apk"), os.path.join(STAGE3, "vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk"))

    # 5. X6851B media_codecs_c2.xml
    shutil.copy2(os.path.join(RE, "media_codecs_c2.xml"), os.path.join(STAGE3, "vendor/etc/media_codecs_c2.xml"))

    # 6. miui-wifi-service.jar + perfinit_bdsize_zram.conf + enable_video_depth + miuibooster_auth.json + privapp-permissions
    shutil.copy2(os.path.join(RE, "miui-wifi-service.jar"), os.path.join(STAGE3, "system_ext/framework/miui-wifi-service.jar"))
    shutil.copy2(os.path.join(RE, "perfinit_bdsize_zram.conf"), os.path.join(STAGE3, "system_ext/etc/perfinit_bdsize_zram.conf"))
    shutil.copy2(os.path.join(REPO, "product/etc/miuibooster/miuibooster_auth.json"), os.path.join(STAGE3, "product/etc/miuibooster/miuibooster_auth.json"))
    shutil.copy2(os.path.join(REPO, "product/etc/permissions/privapp-permissions-miui-comms.xml"), os.path.join(STAGE3, "product/etc/permissions/privapp-permissions-miui-comms.xml"))
    shutil.copy2(os.path.join(REPO, "product/etc/permissions/privapp-permissions-miui-widgets.xml"), os.path.join(STAGE3, "product/etc/permissions/privapp-permissions-miui-widgets.xml"))
    open(os.path.join(STAGE3, "product/media/wallpaper/sysui_editor_wallpaper_group/enable_video_depth"), "wb").write(b"")

    # 7. NFC oat files + 41 .dm ART profiles (skip MiuiCamera.dm since MiuiCamera.apk DEXes are patched)
    for arch in ("arm", "arm64"):
        src_oat = os.path.join(REPO, "system/framework/oat", arch)
        dst_oat = os.path.join(STAGE3, "system/system/framework/oat", arch)
        for fn in os.listdir(src_oat):
            shutil.copy2(os.path.join(src_oat, fn), os.path.join(dst_oat, fn))

    dm_stage = os.path.join(RE, "dm_stage")
    for dp, _, fns in os.walk(dm_stage):
        for fn in fns:
            if fn == "MiuiCamera.dm":
                continue
            src = os.path.join(dp, fn)
            rel = os.path.relpath(src, dm_stage)
            if rel.startswith("system" + os.sep):
                rel = "system" + os.sep + rel
            dst = os.path.join(STAGE3, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)

    # 8. Patched MiuiCamera_x6851b.apk + MT6855 libmtkcam_pipelinemodel_session.so + cameraserver (adjustable torch 1..100)
    shutil.copy2(os.path.join(RE, "MiuiCamera_x6851b.apk"), os.path.join(STAGE3, "product/priv-app/MiuiCamera/MiuiCamera.apk"))
    shutil.copy2(os.path.join(RE, "libmtkcam_pipelinemodel_session_patched.so"), os.path.join(STAGE3, "vendor/lib64/libmtkcam_pipelinemodel_session.so"))
    shutil.copy2(os.path.join(RE, "libmtkcam_pipelinemodel_session_patched.so"), os.path.join(STAGE3, "vendor/lib64/mt6855/libmtkcam_pipelinemodel_session.so"))
    shutil.copy2(os.path.join(RE, "cameraserver_patched"), os.path.join(STAGE3, "system/system/bin/cameraserver"))

    print(f"[+] Built kitchen_stage_v3 ({sum(len(f) for _, _, f in os.walk(STAGE3))} files)")

def apply_to_device():
    p = subprocess.run(["adb", "shell", "su"], input="echo GSID=$(getprop ro.gsid.image_running); [ -d /data/DNA/DNA_hos3 ] && echo KITCHEN=OK\n", text=True, capture_output=True)
    print(p.stdout.strip())
    if "KITCHEN=OK" not in p.stdout:
        print("[i] Device is currently in DSU. Run this script again after rebooting to host Android to apply to /data/DNA/DNA_hos3/.")
        return 0

    print("[*] Pushing kitchen_stage_v3 to /data/local/tmp/kitchen_stage_v3 ...")
    subprocess.check_call(["adb", "push", STAGE3, "/data/local/tmp/"])

    sh = r"""
set -e
K="/data/DNA/DNA_hos3"
S="/data/local/tmp/kitchen_stage_v3"

echo "=== 1. COPY ALL STAGE_V3 FILES INTO KITCHEN ==="
cp -af "$S/vendor/." "$K/vendor/"
cp -af "$S/product/." "$K/product/"
cp -af "$S/system_ext/." "$K/system_ext/"
cp -af "$S/system/." "$K/system/"

echo "=== 2. UPDATE ro.vendor.audio.dolby.dax.support & MARKETNAME / MODEL = Infinix Note 40 Pro+ 5G ==="
sed -i 's|^ro.vendor.audio.dolby.dax.support=.*|ro.vendor.audio.dolby.dax.support=true|' "$K/vendor/build.prop"

NEW_NAME="Infinix Note 40 Pro+ 5G"
for bp in \
  "$K/system/system/build.prop" \
  "$K/system/system/mi_ext/etc/build.prop" \
  "$K/system_ext/etc/build.prop" \
  "$K/product/etc/build.prop" \
  "$K/vendor/build.prop" \
  "$K/odm/etc/build.prop" \
  "$K/vendor_dlkm/etc/build.prop" \
  "$K/odm_dlkm/etc/build.prop"
do
  if [ -f "$bp" ]; then
    sed -i -E "s|^(ro\.product(\.[a-z0-9_]+)?\.marketname)=.*|\1=$NEW_NAME|g" "$bp"
    sed -i -E "s|^(ro\.product(\.[a-z0-9_]+)?\.model)=.*|\1=$NEW_NAME|g" "$bp"
    sed -i -E "s|^(net\.bt\.name)=.*|\1=$NEW_NAME|g" "$bp"
  fi
done
# Ensure ro.product.marketname and ro.product.model exist in product/etc/build.prop
if [ -f "$K/product/etc/build.prop" ]; then
  grep -q '^ro\.product\.marketname=' "$K/product/etc/build.prop" || echo "ro.product.marketname=$NEW_NAME" >> "$K/product/etc/build.prop"
  grep -q '^ro\.product\.model=' "$K/product/etc/build.prop" || echo "ro.product.model=$NEW_NAME" >> "$K/product/etc/build.prop"
fi

echo "=== 3. MERGE MISSING CORE MIUI APPS / OVERLAYS / PERMISSIONS FROM /mi_ext/product ==="
MIEXT_PROD=""
for cand in "$K/system/system/mi_ext/product" "$K/system/mi_ext/product" "$K/mi_ext/product"; do
  if [ -d "$cand/priv-app" ]; then
    MIEXT_PROD="$cand"
    break
  fi
done
echo "MIEXT_PROD=$MIEXT_PROD"

if [ -n "$MIEXT_PROD" ]; then
  for app in \
    InCallUI \
    MIUIContactsTGlobal \
    MiuiMmsGlobal \
    MIUIYellowPageGlobal \
    MIUIGlobalMinusScreenWidget \
    MiuiCalendarGlobal \
    MIUIVideoPlayer \
    AppFinder
  do
    if [ -d "$MIEXT_PROD/priv-app/$app" ]; then
      mkdir -p "$K/product/priv-app/$app"
      cp -af "$MIEXT_PROD/priv-app/$app/." "$K/product/priv-app/$app/"
      echo "  + priv-app/$app"
    fi
  done

  # Place core MIUI utility apps into /product/app so they work on BOTH clean and dirty flash
  for app in \
    MIUICompassGlobal \
    MIUISoundRecorderTargetSdk30Global \
    MiuiScanner \
    MIDrop \
    XMRemoteController
  do
    if [ -d "$MIEXT_PROD/data-app/$app" ]; then
      mkdir -p "$K/product/app/$app"
      cp -af "$MIEXT_PROD/data-app/$app/." "$K/product/app/$app/"
      echo "  + app/$app"
    fi
  done

  for ov in MiuiStkResOverlay.apk MiuiTelephonyResCustOverlay.apk; do
    if [ -f "$MIEXT_PROD/overlay/$ov" ]; then
      mkdir -p "$K/product/overlay"
      cp -af "$MIEXT_PROD/overlay/$ov" "$K/product/overlay/$ov"
      echo "  + overlay/$ov"
    fi
  done

  for perm in privapp-permissions-miext.xml system_launcher_private_permission.xml; do
    if [ -f "$MIEXT_PROD/etc/permissions/$perm" ]; then
      mkdir -p "$K/product/etc/permissions"
      cp -af "$MIEXT_PROD/etc/permissions/$perm" "$K/product/etc/permissions/$perm"
      echo "  + etc/permissions/$perm"
    fi
  done

  for cfg in ecc_list.xml vendor_miui.xml; do
    if [ -f "$MIEXT_PROD/etc/$cfg" ]; then
      cp -af "$MIEXT_PROD/etc/$cfg" "$K/product/etc/$cfg"
      echo "  + etc/$cfg"
    fi
  done
fi

echo "=== 4. DEBLOAT XIAOMI AD / TELEMETRY / TEST PACKAGES & STALE OAT/FSV_META ==="
for d in \
  product/app/YouTube \
  product/app/YTMusic \
  product/app/Videos \
  product/app/PlayAutoInstallStubApp \
  product/app/Updater \
  product/app/MIUISystemAppUpdater \
  product/app/Meet \
  product/app/Drive \
  product/app/Photos \
  product/app/messaging \
  product/priv-app/MIServiceGlobal \
  product/priv-app/MIUIMusicGlobal \
  product/priv-app/PersonalSafety \
  product/data-app/MIUIScreenRecorder \
  product/app/MSA-Global \
  product/app/AnalyticsCore \
  product/app/MiBugReportOS3Global \
  system_ext/app/MiSightService \
  system_ext/app/MiuiDaemon \
  system_ext/app/VsimCore \
  system_ext/app/ModemTestBox \
  system_ext/app/MiuiAudioMonitor \
  product/app/com.xiaomi.ugd \
  product/data-app/MiGalleryLockScreenGlobalOs3 \
  product/app/CatchLog \
  system_ext/app/MDMLSample
do
  rm -rf "$K/$d"
done

rm -rf "$K/product/priv-app/MiuiCamera/oat" \
       "$K/product/priv-app/MiuiCamera/MiuiCamera.apk.fsv_meta" \
       "$K/product/priv-app/MiuiCamera/MiuiCamera.dm" \
       "$K/system_ext/framework/miui-wifi-service.jar.fsv_meta" \
       "$K/system_ext/framework/oat/arm64/miui-wifi-service."* \
       "$K/system_ext/framework/oat/arm/miui-wifi-service."* \
       "$K/vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk.fsv_meta"

echo "=== 5. SYNC DNA CONFIGS FOR ALL ADDED FILES (MIUI APPS, .dm, video_depth, permissions, nfc oat) ==="
add_line() {
    local file="$1"
    local key="$2"
    local line="$3"
    if [ -f "$file" ] && ! grep -qF "$key" "$file"; then
        echo "$line" >> "$file"
    fi
}

PFS="$K/config/product_fs_config"
PFC="$K/config/product_file_contexts"
add_line "$PFS" "product/media/wallpaper " "product/media/wallpaper 0 0 0755"
add_line "$PFS" "product/media/wallpaper/sysui_editor_wallpaper_group " "product/media/wallpaper/sysui_editor_wallpaper_group 0 0 0755"
add_line "$PFS" "enable_video_depth" "product/media/wallpaper/sysui_editor_wallpaper_group/enable_video_depth 0 0 0644"
add_line "$PFS" "privapp-permissions-miui-comms.xml" "product/etc/permissions/privapp-permissions-miui-comms.xml 0 0 0644"
add_line "$PFS" "privapp-permissions-miui-widgets.xml" "product/etc/permissions/privapp-permissions-miui-widgets.xml 0 0 0644"
add_line "$PFS" "privapp-permissions-miext.xml" "product/etc/permissions/privapp-permissions-miext.xml 0 0 0644"
add_line "$PFS" "system_launcher_private_permission.xml" "product/etc/permissions/system_launcher_private_permission.xml 0 0 0644"
add_line "$PFS" "product/etc/ecc_list.xml" "product/etc/ecc_list.xml 0 0 0644"
add_line "$PFS" "product/etc/vendor_miui.xml" "product/etc/vendor_miui.xml 0 0 0644"
add_line "$PFS" "MiuiStkResOverlay.apk" "product/overlay/MiuiStkResOverlay.apk 0 0 0644"
add_line "$PFS" "MiuiTelephonyResCustOverlay.apk" "product/overlay/MiuiTelephonyResCustOverlay.apk 0 0 0644"

add_line "$PFC" "/product/media/wallpaper " '/product/media/wallpaper u:object_r:system_file:s0'
add_line "$PFC" "sysui_editor_wallpaper_group " '/product/media/wallpaper/sysui_editor_wallpaper_group u:object_r:system_file:s0'
add_line "$PFC" "enable_video_depth" '/product/media/wallpaper/sysui_editor_wallpaper_group/enable_video_depth u:object_r:system_file:s0'
add_line "$PFC" "privapp-permissions-miui-comms" '/product/etc/permissions/privapp-permissions-miui-comms\.xml u:object_r:system_file:s0'
add_line "$PFC" "privapp-permissions-miui-widgets" '/product/etc/permissions/privapp-permissions-miui-widgets\.xml u:object_r:system_file:s0'
add_line "$PFC" "privapp-permissions-miext" '/product/etc/permissions/privapp-permissions-miext\.xml u:object_r:system_file:s0'
add_line "$PFC" "system_launcher_private_permission" '/product/etc/permissions/system_launcher_private_permission\.xml u:object_r:system_file:s0'
add_line "$PFC" "ecc_list\.xml" '/product/etc/ecc_list\.xml u:object_r:system_file:s0'
add_line "$PFC" "vendor_miui\.xml" '/product/etc/vendor_miui\.xml u:object_r:system_file:s0'
add_line "$PFC" "MiuiStkResOverlay\.apk" '/product/overlay/MiuiStkResOverlay\.apk u:object_r:system_file:s0'
add_line "$PFC" "MiuiTelephonyResCustOverlay\.apk" '/product/overlay/MiuiTelephonyResCustOverlay\.apk u:object_r:system_file:s0'

# Register all merged MIUI priv-app and app directories & files in product_fs_config and product_file_contexts
for subdir in \
  product/priv-app/InCallUI \
  product/priv-app/MIUIContactsTGlobal \
  product/priv-app/MiuiMmsGlobal \
  product/priv-app/MIUIYellowPageGlobal \
  product/priv-app/MIUIGlobalMinusScreenWidget \
  product/priv-app/MiuiCalendarGlobal \
  product/priv-app/MIUIVideoPlayer \
  product/priv-app/AppFinder \
  product/app/MIUICompassGlobal \
  product/app/MIUISoundRecorderTargetSdk30Global \
  product/app/MiuiScanner \
  product/app/MIDrop
do
  if [ -d "$K/$subdir" ]; then
    for item in $(find "$K/$subdir"); do
      rel="${item#$K/}"
      esc=$(echo "/$rel" | sed 's/\./\\./g; s/+/\\+/g')
      if [ -d "$item" ]; then
        add_line "$PFS" "$rel " "$rel 0 0 0755"
      else
        add_line "$PFS" "$rel " "$rel 0 0 0644"
      fi
      add_line "$PFC" "$esc " "$esc u:object_r:system_file:s0"
    done
  fi
done

# Register all .dm files in their corresponding partition fs_config & file_contexts
for dm in $(find "$K/product" -name "*.dm"); do
    rel="${dm#$K/}"
    esc=$(echo "/$rel" | sed 's/\./\\./g; s/+/\\+/g')
    add_line "$PFS" "$rel" "$rel 0 0 0644"
    add_line "$PFC" "$esc" "$esc u:object_r:system_file:s0"
done
for dm in $(find "$K/system_ext" -name "*.dm"); do
    rel="${dm#$K/}"
    esc=$(echo "/$rel" | sed 's/\./\\./g; s/+/\\+/g')
    add_line "$K/config/system_ext_fs_config" "$rel" "$rel 0 0 0644"
    add_line "$K/config/system_ext_file_contexts" "$esc" "$esc u:object_r:system_file:s0"
done
for dm in $(find "$K/system/system" -name "*.dm"); do
    rel="system/${dm#$K/system/system/}"
    esc=$(echo "/$rel" | sed 's/\./\\./g; s/+/\\+/g')
    add_line "$K/config/system_fs_config" "$rel" "$rel 0 0 0644"
    add_line "$K/config/system_file_contexts" "$esc" "$esc u:object_r:system_file:s0"
done
for f in $(find "$K/system/system/framework/oat" -name "com.*nfc*"); do
    rel="system/${f#$K/system/system/}"
    esc=$(echo "/$rel" | sed 's/\./\\./g; s/+/\\+/g')
    add_line "$K/config/system_fs_config" "$rel" "$rel 0 0 0644"
    add_line "$K/config/system_file_contexts" "$esc" "$esc u:object_r:system_file:s0"
done

echo "=== 6. CLEAN CRLF & VERIFY ==="
for f in "$K/vendor/build.prop" "$K/system/system/build.prop" "$K/system/system/mi_ext/etc/build.prop" \
         "$K/system_ext/etc/build.prop" "$K/product/etc/build.prop" "$K/odm/etc/build.prop" \
         "$K/vendor/etc/audio_effects.xml" "$K/vendor/etc/audio_param/PlaybackVolAna_AudioParam.xml" \
         "$K/vendor/etc/init/hw/init.cgroup.rc" "$K/vendor/etc/media_codecs_c2.xml" \
         "$K/product/etc/device_features/Infinix-X6851B.xml" "$K/system_ext/etc/perfinit_bdsize_zram.conf" \
         "$K/config/"*_fs_config "$K/config/"*_file_contexts; do
    [ -f "$f" ] && tr -d '\r' < "$f" > "${f}.tmp" && mv -f "${f}.tmp" "$f"
done

echo "=== KEY FILE HASHES ==="
sha256sum \
  "$K/product/priv-app/MiuiCamera/MiuiCamera.apk" \
  "$K/vendor/lib64/libmtkcam_pipelinemodel_session.so" \
  "$K/vendor/lib64/mt6855/libmtkcam_pipelinemodel_session.so" \
  "$K/vendor/lib64/soundfx/libmisoundfx.so"

echo "=== VERIFY MARKETNAME / MODEL PROPS ==="
grep -hE '^(ro\.product(\.[a-z0-9_]+)?\.(marketname|model)|net\.bt\.name)=' \
  "$K/system/system/build.prop" "$K/system/system/mi_ext/etc/build.prop" \
  "$K/system_ext/etc/build.prop" "$K/product/etc/build.prop" \
  "$K/vendor/build.prop" "$K/odm/etc/build.prop" 2>/dev/null | sort -u

echo "=== STAGE_V3 APPLIED CLEANLY TO /data/DNA/DNA_hos3 ==="
"""
    p2 = subprocess.run(["adb", "shell", "su"], input=sh, text=True, capture_output=True)
    print(p2.stdout)
    if p2.stderr:
        print("STDERR:", p2.stderr)
    return p2.returncode

if __name__ == "__main__":
    build_local_stage()
    if "--apply" in sys.argv:
        raise SystemExit(apply_to_device())
