# Step 11: System-Wide Video Stutter, FindDevice Crash & NFC Enforcing Polish

## 1. Video Playback Freeze / A-V Desync (120 Hz frame-budget mismatch)

### Live root cause (Infinix X6851B, HyperOS 3 `OS3.0.6.0.WMFMIXM`)
- `dumpsys SurfaceFlinger` reported `HWC min duration: 23000000 ns` (23 ms) and
  `Using decouple mode: true` with `Decouple app duration: 20000000 ns` /
  `Decouple SF duration: 27600000 ns` on a 120 Hz panel (8.33 ms frame budget).
  With YouTube's 30 fps frame-rate override, the presentation deadline is
  16.6 ms — still below the 23 ms HWC minimum.
- Result: producers block in `dequeueBuffer`; live Shorts telemetry showed
  `SF-BufferCheck: setBuffer delayed ... fromDequeueTime: 2..19 s`,
  `MediaCodec: AV Sync Warning: delta=16886888us`, and
  `MediaCodec: Video playback jumped 33196 ms forward in content time`, while
  audio (Bluetooth A2DP deep buffer) kept advancing. Total missed frames grew
  from ~118k to ~146k in 21 minutes (~17/s).
- The upstream X6871 reference already uses `hwc.min.duration=2000000` (2 ms)
  in `src/stage_to_dna.py` (Round 23), but the X6851B port never applied it:
  stock `vendor/build.prop` and `system/system/build.prop` still carried
  `23000000`. Only the `high_fps` SF durations had been tightened to 7.5/8 ms.

### Fix
- `src/x6851b/patch_video_pipeline_x6851b.py` clamps, idempotently in both
  `product/etc/build.prop` and `vendor/etc/build.prop`:
  - `debug.sf.hwc.min.duration=2000000`
  - `debug.sf.high_fps.hwc.min.duration=2000000`
  - `vendor.debug.sf.hwc.min.duration=2000000`
  - `vendor.debug.sf.dynamic_duration.{app.decouple=8000000,sf.decouple=7500000}`
  - base early/late app and SF durations to 8 ms, GL SF to 8.5 ms.
- Repacked `product` and `vendor` via RomTools (`erofs`, `lz4hc`, 0 stray
  files) and flashed `product_a` + `vendor_a`.

### Verified live
- `dumpsys SurfaceFlinger`: `HWC min duration: 2000000 ns`, decouple 8/7.5 ms.
- YT Shorts playback smooth; user confirmed the freeze/A-V desync is gone.
- Total missed frame count after reboot: **13** (vs ~140,000 before).

## 2. FindDevice Background-Executor Crash

### Root cause
```
FATAL EXCEPTION: Find device background executor thread #1
java.lang.NullPointerException: URLEncoder.encode(null)
  at RequestManagerUnion.encodeGetParamsToUrl(RequestManagerUnion.java:499)
  at ServerProtocol.key(ServerProtocol.java:217)
  at FindDeviceMTServiceKeyProvider.getKey
  at MTService.reprovisionViaServer
  at DeviceCredentialTZ.provision(DeviceCredentialTZ.java:66)
  at DeviceCredentialManagerUnion.updateDeviceCredentialUpdateTypeLocked
  at FindDeviceStatusManagerService$ServiceBinder$2.call
```
`src/patch_finddevice.py` had already neutered FindDevice's jobs, HIDL loops
and broadcast receivers, but the TZ/EID credential reprovisioning path still
fired on Settings/MiAccount binder calls and passed a null key into
`URLEncoder.encode()`.

### Fix
- `src/x6851b/patch_finddevice_credential_x6851b.py` patches the already
  neutered `system_ext/priv-app/FindDevice/FindDevice.apk` at
  `classes.dex code_item 0x18AE5C` (insns `0x18AE6C`, `tries=0`):
  `71 00 9b 35 00 00` (invoke-virtual) → `12 00 0f 00 00 00`
  (`const/4 v0, #0; return v0`, i.e. `return false`). The method returns
  boolean — using `return-void` produces `java.lang.VerifyError`.
- Hook 18 was also added to `src/patch_finddevice.py` for fresh stock patches.
- Repacked `system_ext` and flashed `system_ext_a`; verified zero crashes.

## 3. NFC Enforcing Polish

After repacking, `com.android.nfc` was slow to start but recovered with
`mState=on`, `mi_nfc` + `nfc` registered. Five runtime denials were silenced in
`vendor/etc/selinux/vendor_sepolicy.cil` (mirrored in
`vendor/etc/selinux/x6851b_vendor_sepolicy_append.cil`):

```
(allow vendor_init nfc_data_file (dir (getattr)))
(allow nfc default_android_hwservice (hwservice_manager (find)))
(allow nfc default_android_service (service_manager (find)))
(allow hal_nfc_default sysfs_soc (dir (search)))
(allow hal_nfc_default vendor_default_prop (property_service (set)))
```

`secilc -m -M true -G -N -c 33` compiled with `SECILC_RC=0`; `vendor` was
repacked and flashed. No remaining NFC `permissive=0` denials.

## 4. Stock Infinix fingerprint (Play Integrity identity)

All partition fingerprints were changed from the GSI's `Xiaomi/aristotle/missi`
value to the device's real stock identity:

```
Infinix/X6851B-OP/Infinix-X6851B:15/AP3A.240905.015.A2/170008:user/release-keys
```

Applied to `system`, `system_ext`, `product`, `vendor` (`build.prop`) and
`vendor/odm/etc/build.prop` via
`src/x6851b/patch_stock_identity_x6851b.py`.

**Important:** the stock security patch `2026-05-01` must NOT be used. A live
test downgrading `ro.build.version.security_patch` / `ro.vendor.build.security_patch`
from `2026-08-01` to `2026-05-01` produced:

```
keystore2: upgrade_keyblob_if_required_with ... Error::Km(INVALID_ARGUMENT)
vold: keystore2 Keystore createOperation returned service specific error: -38
vold: Failed to prepare /data/data: Read-only file system
init: Have been waiting property 'odsign.key.done=1' for 1085769ms
```

The device hung on the boot logo for ~18 minutes until recovery. The patch was
reverted to `2026-08-01` in `system` + `vendor`; the device boots cleanly with
the stock fingerprint. Root hiding is handled without modules via KernelSU
App Profiles (`umount_modules=true`) for GMS and Play Store, on top of the
permanent LK Fenrir bootloader spoof (`vbmeta.device_state=locked`,
`verifiedbootstate=green`).

## 5. Images synced to `hos3`
All four EROFS images and `SHA256SUMS.txt` in
`C:\Users\amv31\Downloads\MIO-KITCHEN-PREVIEW-5.0.2-WIN\hos3\` match the
RomTools `/home/abdul/RomTools/output/` builds.
