# HOS-3-Fixes-X6871

> [!WARNING]
> **Status: UNFINISHED / Work in Progress** — This repository contains in-progress HyperOS 3 fixes and patches for Infinix GT 20 Pro (`Infinix-X6871`) and is not yet finished. Expect rough edges, unfinalized changes, and ongoing work.

Device-specific fixes, native HAL bridges, binary/DEX patches, SELinux Enforcing policy rules, ART profiles, and DNA staging tools for porting HyperOS 3 onto Infinix GT 20 Pro (`Infinix-X6871`).

## Target Hardware and Base ROM

| Component | Specification |
|---|---|
| Device | Infinix GT 20 Pro (`Infinix-X6871`, `X6871-IN` / `X6871-OP`) |
| SoC / GPU | MediaTek Dimensity 8200 Ultimate (`MT6895`), Mali-G610 MC6 (`r54p1`, Vulkan 1.3) |
| Display | `rm69220_fhdp_dsi_vdo_dsc_csot_csot_144hz_x6871`, 1080x2436 @ 480 dpi, DSI Video Mode + DSC, 40/60/120/144 Hz, max backlight 5119, Pixelworks Iris5 |
| Touch / FOD | Goodix GT9916 (`adaptive-ts.ko` / `gt9916_common.ko`), Goodix GW9578 optical under-display FOD (AIDL V3 + `IExSessionV2`) |
| Audio | Dual FourSemi FS1599N Smart PAs, Android 16 AIDL Audio HAL, Stock Dolby DMS (`vendor.dolby.dms.service`), Stock DTS (`libdtsaudioaidl.so`) |
| NFC | NXP PN553 / SN1xx (`nfc_i2c`, `/dev/pn553`, AIDL `INfc/default` v2 + `INxpNfc/default` v1) |
| Base ROM | HyperOS 3 (`Xiaomi/aristotle/missi:16/BP2A.250605.031.A3/OS3.0.6.0.WMFMIXM`, Android 16 / API 36 / VINTF 202504) (link: https://ximitime.com/hyperos/aristotle/version/OS3.0.6.0.WMFMIXM/) |
| Stock Vendor Base | `X6871-16.3.0.155SP22(IN009PF001AZ)` |

## Subsystem Summary

| Subsystem | Key Artifacts | Summary of Changes |
|---|---|---|
| Display Feature & PQ | `vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service`, `vendor/etc/init/...`, `vendor/etc/vintf/manifest/...` | Native ARM64 PIE AIDL bridge forwarding `IDisplayFeature/default` requests to MTK `IPictureQuality_AIDL/default` (Color Scheme, Color Temp RGB gain, Game Space Enhanced Visuals, Expert mode, Reading mode). |
| 14-Bit Backlight & Auto-Brightness | `vendor/bin/hw/android.hardware.lights-service.mediatek`, `product/overlay/{AospFrameworkResOverlay,MiuiFrameworkResOverlay}.apk` | Binary patch decoding HyperOS raw 14-bit `HwLightState.color` (0..16383) monotonically onto RM69220 (0..4096 SDR, 4096..5119 HBM) with 8-bit ARGB fallback; 108-point auto-brightness curve remapped to 14-bit; default auto-brightness OFF in `SettingsProvider.apk`. |
| Refresh Rate (60/120/144 Hz) | `product/etc/device_features/Infinix-X6871.xml`, `product/overlay/AospFrameworkResOverlay.apk`, `system_ext/app/PowerKeeper/PowerKeeper.apk`, `system_ext/framework/miui-services.jar` | Exposes 60/120/144 Hz via `DisplayModeDirector` (`ro.vendor.fps.switch.default=true`), sets peak refresh rate to 144 Hz, removes PowerKeeper/Joyose refresh clamps for Camera, Games, InCallUI, and system apps. |
| Optical FOD (Lockscreen, AOD, Screen-Off) | `vendor/bin/hw/vendor.xiaomi.hardware.fingerprintextension-service`, `vendor/lib64/hw/hwcomposer.mtk_common.so`, `system_ext/priv-app/MiuiSystemUI/MiuiSystemUI.apk`, `system/usr/keylayout/{Generic,mtk-tpd}.kl`, `system/usr/idc/mtk-tpd.idc` | `IXiaomiFingerprint/default` -> `IExSessionV2` bridge, HWC LHBM layer name patch (`OnScreenFingerprintDimLayer` -> `VRI[gxzw_icon]`), SystemUI DEX patches for instant AOD/screen-off unlock, dim curtain removal, tilt-detector remap, and AOD-exit backlight sync (`extCmd(20, 1)`). |
| Double Tap to Wake (AOD & Screen-Off) | `vendor/bin/hw/vendor.xiaomi.hw.touchfeature-service`, `vendor/etc/init/vendor.xiaomi.hw.touchfeature.rc`, `product/priv-app/MIUIAod/MIUIAod.apk`, `system_ext/framework/miui-services.jar`, `system/usr/{keylayout,idc}/mtk-tpd.*` | Ordered kernel proc init (`cc1` before `main_gesture_flag=0`), `EV_KEY 198` wake mapping with `doNotWakeByDefault=1` (preserving FOD `EV_KEY 195` non-wake), and AOD `DoubleTapHelper` touch enable (`enableForInactiveViewport=1`) without false FOD flashes. |
| Always-On Display (AOD) | `product/etc/device_features/Infinix-X6871.xml`, `product/priv-app/MIUIAod/MIUIAod.apk` | `is_aod_normal_brightness=true` and `is_video_screen=true` (required by RAMless RM69220 DSI video-mode panel to stay in `STATE_DOZE` instead of `STATE_DOZE_SUSPEND`); Video Depth Effect unlocked. |
| Audio (Dolby Atmos, DTS Sound, Xiaomi Sound) | `odm/etc/vconfig/audio/{audio_effects_config.xml,dolby/dax-default.xml,audio_param/*}`, `vendor/etc/dolby/dax-default.xml`, `vendor/lib64/soundfx/{libmisoundfx,libswdapaidl}.so`, `product/app/MiSound/MiSound.apk`, `system_ext/framework/miui-services.jar` | Native MIUIX DTS Sound + 5-band EQ inside `MiSound.apk` bridged from `system_server` to stock `libdtsaudioaidl.so`, freestanding ARM64 stereo float DSP + de-pop gate in `libmisoundfx.so`, synced Dolby tuning XMLs, and param `0x10` error-storm silence in `libswdapaidl.so`. |
| Mi Camera | `product/priv-app/MiuiCamera/MiuiCamera.apk` | Non-Xiaomi Camera2 fallback (`LK7/a`), beauty version `2 -> 3` (fixes Filters/Beautify crash), Rear 4K@30/60, 1088 -> 1080 height normalization, Front 2K (2560x1440) @ 30/60 via `QUALITY_QHD`, Slow Motion Rear 1080p@120/240 and Front 720p@120 over MTK SMVR. |
| Screen Recorder | `product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk`, `vendor/etc/media_codecs_c2.xml` | Direct `MediaCodec` input surface (bypasses `LT/a` EGL loop), zero-drop IDR muxer sync wait, `max-fps-to-encoder` + >60fps CBR clamp, blur disabled on timer pill, native Android 16 SurfaceFlinger VDS refresh pacing (`VirtualDisplayConfig.Builder.setRequestedRefreshRate`), and automatic 120 Hz pacing during 60/30 fps recording (restores 144 Hz on stop). |
| Charging & Bypass Charging | `vendor/bin/hw/vendor.xiaomi.hardware.micharge-service`, `vendor/etc/init/vendor.xiaomi.hardware.micharge-service.rc`, `vendor/bin/hw/android.hardware.health-service.example`, `vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk`, `system_ext/priv-app/MiuiSystemUI/MiuiSystemUI.apk`, `product/priv-app/MIUISecurityCenterGlobal/MIUISecurityCenterGlobal.apk`, `system_ext/framework/miui-services.jar` | 45W fast-charge detection, `45W MAX` lockscreen/Dynamic Island/Strong Toast thresholds (`50W -> 30W`), live decimal SoC, dual-node hardware bypass charging (`bypass_charger` + `tran_aichg_disable_charger`, exact `"1024"`/`"1025"` match), 5000 mAh power profile, and full wireless charging UI removal. |
| SurfaceFlinger, PowerHAL, Scheduler & Memory | `system_ext/lib64/libsurfaceflinger.so`, `vendor/lib64/libpwirisservice.so`, `vendor/etc/{powercontable,powerscntbl}.xml`, `vendor/etc/init/{android.hardware.graphics.composer@3.4-service.rc,hw/init.cgroup.rc,vendor.x6871.memfusion-compat.rc}`, `system/etc/task_profiles.json`, `system_ext/etc/{init/x6871.optimize.rc,perfinit_bdsize_zram.conf}`, `system_ext/xbin/miuibooster`, `product/etc/miuibooster/miuibooster_auth.json` | Enforced `mValidateSeparate=true` in `libsurfaceflinger.so`, `skiagl` HWUI + `skiavkthreaded` RenderEngine (`kawase2`), SF/HWC moved from little cores `0-3` to `0-7`, PowerHAL XML EAS floor defaults (`TA=15/1, FG=5/1, BG=15, SYSBG=20`) + balanced GPU OPP floors, `miuibooster` redirected to `/sys/class/thermal/thermal_zone34/temp`, 1:1 Memory Extension gears (8+8 / 12+12) with active `tran_zram` writeback. |
| NFC | `system/app/NQNfcNci/`, `system/framework/com.{nxp.nfc.nq,xiaomi.nfc}.jar`, `system/etc/{libnfc-nci.conf,permissions/*}`, `vendor/etc/init/vendor.x6871.nfc-compat.rc` | Restores `NQNfcNci` from `/product/pangu/system/`, stages stock `libnfc-nci.conf`, and symlinks `/dev/pn553 -> /dev/nq-nci`. |
| Telephony (5G NSA/SA + NR Only) | `system/priv-app/MtkTeleService/MtkTeleService.apk`, `system_ext/priv-app/ImsService/ImsService.apk` | `ro.vendor.radio.5g=3` in `vendor/build.prop` with Enforcing policy, adds `"5G only"` (mode 23) across all 29 `*nr*.xml` menus, disables Airtel 5-second `isGetLocationAlways` Wi-Fi/modem scan loop in `ImsService`. |
| SystemUI, Launcher, Security, Branding & ART | `system_ext/priv-app/{MiuiSystemUI,Settings,Provision,FindDevice}/`, `product/priv-app/{MiuiHome,MIUISecurityCenterGlobal,MIUIGlobalMinusScreenWidget,InCallUI,MIUIContactsTGlobal,MiuiMmsGlobal,MIUIYellowPageGlobal}/`, `product/app/{Joyose,MIUISecurityAdd}/`, `system/priv-app/HTMLViewer/`, `product/overlay/DevicesOverlay.apk`, `product/media/bootanimation.zip`, 42x `*.dm` | Dynamic Island enabled (`feature.island.debug=true`, `shader=false`, stock blur scale), compact Toast pills, SystemUI CloseGuard/sampling log fixes, MiuiHome 40 hooks (including reflection/exception elimination), Developer Options logpersist crash fix, FindDevice/HTMLViewer wake-lock and spin-loop elimination, `Newbies HyperOS` vector branding (About Phone, Setup Wizard, boot animation), and 42 verified Android 16 ART `.dm` profiles. |
| SELinux Enforcing & Media | `system/bin/init`, `system_ext/etc/init/mediaserver_dynamicMTK.rc`, `vendor/etc/selinux/x6871_*` | Patched `init` enforcing boot, 64-bit `mediaserver64` service fix, complete Enforcing vendor CIL and `*_contexts` appends validated with `/system/bin/secilc` and zero duplicate property/service contexts. |

## Repository Layout

```text
.
|-- README.md
|-- CHECKSUMS.sha256
|-- docs/
|   |-- INSTALLATION_GUIDE.md
|   |-- BUILD_AND_PATCH_GUIDE.md
|   `-- TECHNICAL_NOTES.md
|-- odm/          # Files targeting /odm
|-- product/      # Files targeting /product
|-- system/       # Files targeting /system (inside DNA: system/system/)
|-- system_ext/   # Files targeting /system_ext
|-- vendor/       # Files targeting /vendor
`-- src/          # Native C sources, Java bridges, binary/DEX/XML patchers, DNA staging script
```

## Quick Start (DNA Staging)

See [docs/INSTALLATION_GUIDE.md](docs/INSTALLATION_GUIDE.md) for full automated and manual instructions.

1. Unpack the base HyperOS 3 ROM in DNA on a rooted X6871 (`X6871-16.3.0.155SP22`) at `/data/DNA/DNA_X6871-HOS-3-Port`.
2. Pull the clean base `build.prop` and DNA `config/*_{file_contexts,fs_config}` files into `work/dna_props/` and `work/dna_cfg/` (detailed in `docs/INSTALLATION_GUIDE.md`).
3. Run the automated staging script from the repository parent (or with `NEW_FIXES=.`):
   ```sh
   python src/stage_to_dna.py
   ```
4. Repack all five modified partitions in DNA: `system`, `system_ext`, `product`, `vendor`, `odm`.

## Documentation

- [docs/INSTALLATION_GUIDE.md](docs/INSTALLATION_GUIDE.md): Complete DNA staging workflow, all `build.prop` properties by partition, debloat/cleanup lists, SELinux validation, and post-flash verification commands.
- [docs/BUILD_AND_PATCH_GUIDE.md](docs/BUILD_AND_PATCH_GUIDE.md): Reproducible build and patch commands for every native binary, ELF/DEX/ARSC/XML patcher, and ART `.dm` profile.
- [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md): Root-cause analysis, verified disassembly offsets, kernel/HAL behavior, and invariants by subsystem.
- [CHECKSUMS.sha256](CHECKSUMS.sha256): SHA-256 checksums for all prebuilt binaries, patched APKs/JARs, configs, and source scripts.

## Credits

- MiCharge Bridge base: `@TheGrayInMyFeathers`, `@ErOneSoul`
- MiDolby / MiSound base references: `reiryuki`, `Dadobye`, `@eepyvanagrand`, `Kana Wesley Yamada`
- Refresh-rate / Launcher / Unlock references: `Mods-Center/FPS-Limitation-Patcher`, `ukriu/HyperUnlocked`, `Leekin2/XApps`
