#!/usr/bin/env python3
"""Clamp oversized SurfaceFlinger frame-duration budgets for X6851B video playback.

Root cause (live YT Shorts telemetry, 2026-12-03):
  * dumpsys SurfaceFlinger reported `HWC min duration: 23000000 ns` (23 ms) and
    `Using decouple mode: true` with `Decouple app duration: 20000000 ns` /
    `Decouple SF duration: 27600000 ns`.  The panel runs at 120 Hz (8.33 ms
    frame budget) and drops to 30 Hz (33.3 ms) for video via frame-rate
    override; the 23/20/27.6 ms budgets exceed the presentation deadline, so
    SurfaceFlinger accumulates pending frames, producers block in
    `dequeueBuffer` (`SF-BufferCheck: setBuffer delayed ... fromDequeueTime:
    2..19 s`), and audio advances while the video surface freezes.
  * The upstream X6871 reference already uses `hwc.min.duration=2000000`
    (2 ms) in `src/stage_to_dna.py`, but the X6851B port never applied it:
    stock `vendor/build.prop` and `system/system/build.prop` still carry
    23000000.  The 120 Hz `high_fps` durations were tightened to 7.5/8 ms in
    `product/etc/build.prop`, but the base and decouple budgets were left at
    stock XOS values.

Usage:
    python patch_video_pipeline_x6851b.py <path-to-product/etc/build.prop>
"""

import sys

# (key, value): replace any existing occurrences, then ensure exactly one.
PROPS = {
    # 2 ms matches the upstream X6871 reference (stage_to_dna.py Round 23).
    "debug.sf.hwc.min.duration": "2000000",
    "debug.sf.high_fps.hwc.min.duration": "2000000",
    "vendor.debug.sf.hwc.min.duration": "2000000",
    # MTK "decouple" mode is active during video (frame-rate override 30 Hz).
    # Clamp its oversized XOS 60 Hz budgets to the 120 Hz frame budget.
    "vendor.debug.sf.dynamic_duration.app.decouple": "8000000",
    "vendor.debug.sf.dynamic_duration.sf.decouple": "7500000",
    # Non-decouple base budgets (used when the display is not overridden).
    "debug.sf.late.sf.duration": "8000000",
    "debug.sf.late.app.duration": "8000000",
    "debug.sf.early.sf.duration": "8000000",
    "debug.sf.early.app.duration": "8000000",
    "debug.sf.earlyGl.sf.duration": "8500000",
    "debug.sf.earlyGl.app.duration": "8000000",
}


def patch(path: str) -> int:
    with open(path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()

    out = []
    seen = set()
    for line in lines:
        key = line.split("=", 1)[0].strip()
        if key in PROPS:
            if key not in seen:
                out.append("%s=%s" % (key, PROPS[key]))
                seen.add(key)
            # drop duplicate occurrences of the same key
            continue
        out.append(line)

    missing = [k for k in PROPS if k not in seen]
    if missing:
        if out and out[-1].strip():
            out.append("")
        out.append("# X6851B video pipeline: clamp SF frame-duration budgets to 120 Hz")
        for k in missing:
            out.append("%s=%s" % (k, PROPS[k]))

    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")

    return len(missing)


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: %s <product/etc/build.prop>" % sys.argv[0])
        return 2
    added = patch(sys.argv[1])
    print("patched %s (appended %d new keys)" % (sys.argv[1], added))
    for k, v in PROPS.items():
        print("  %s=%s" % (k, v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
