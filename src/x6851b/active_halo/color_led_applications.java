import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentResolver;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.provider.Settings;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;

import androidx.preference.Preference;
import androidx.preference.PreferenceFragmentCompat;
import androidx.preference.PreferenceGroup;
import androidx.preference.PreferenceScreen;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;

import miuix.preference.CheckBoxPreference;
import miuix.preference.DropDownPreference;
import miuix.preference.PreferenceCategory;
import miuix.preference.TextPreference;

/**
 * Native HyperOS 3 MIUIX Active Halo Lighting (V3 / Note 40 Pro+ AW22127) UI
 * embedded directly into Settings.apk (classes13.dex) inside ColorLedSettings.
 *
 * Supports:
 *   - Stock TranLedNote V3 modes (Lively, Rhythm, AI Smart) + Solid mode
 *   - Stock V3 colors (Multi-color, Red, Yellow, Green, Blue, Purple) + Custom
 *   - Built-in Custom Color & Individual 6-LED Editor (All LEDs or LED 1..LED 6)
 *     with RGB sliders, #RRGGBB hex input, quick swatches, per-LED Off, and live Test
 *   - Hardware AW22127 custom SRAM uploader over /sys/.../aw22xxx_led/reg
 */
public final class color_led_applications {
    private static final String TAG = "ActiveHaloUi";

    // Stock HyperOS ColorLedSettings keys
    private static final String KEY_MASTER_PREF   = "color_led_switch";
    private static final String KEY_PULSE_CAT     = "color_led_pulse_category";
    private static final String KEY_NOTIF_APPS    = "color_led_applications";
    private static final String KEY_RED_PACKAGE   = "color_led_red_package";

    // Stock HyperOS Settings.Secure master key
    private static final String SEC_LIGHT_TURN_ON = "light_turn_on";

    // Active Halo V3 + Custom Settings.Secure keys
    private static final String SEC_HALO_MODE     = "tran_led_mode_setting";
    private static final String SEC_HALO_COLOR    = "tran_led_color_setting";
    private static final String SEC_CUSTOM_LEDS   = "tran_led_custom_leds";
    private static final String SEC_ALWAYS_ON     = "tran_led_always_on_setting";
    private static final String SEC_FLIP_MUTE     = "tran_led_back_up_mute_setting";
    private static final String SEC_PREVIEW_SEQ   = "tran_led_preview_seq";

    private static final int MODE_AI      = 0;
    private static final int MODE_LIVELY  = 1;
    private static final int MODE_RHYTHM  = 2;
    private static final int MODE_SOLID   = 3;

    private static final int COLOR_CUSTOM = 6;
    private static final String DEFAULT_CUSTOM_LEDS = "FF0080,00FFFF,40FF00,FFB000,8000FF,0080FF";

    // Injected MIUIX preference keys
    private static final String PREF_CAT_EFFECTS  = "x6851b_halo_effects_cat";
    private static final String PREF_MODE         = "x6851b_halo_mode";
    private static final String PREF_COLOR        = "x6851b_halo_color";
    private static final String PREF_CUSTOM       = "x6851b_halo_custom";
    private static final String PREF_ALWAYS_ON    = "x6851b_halo_always_on";
    private static final String PREF_PREVIEW      = "x6851b_halo_preview";
    private static final String PREF_FLIP_MUTE    = "x6851b_halo_flip_mute";

    // AW22127 hardware sysfs nodes
    private static final String SYSFS_CMD_PRIMARY  = "/sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/tran_led_cmd";
    private static final String SYSFS_CMD_FALLBACK = "/sys/led/led/tran_led_cmd";
    private static final String SYSFS_REG_PRIMARY  = "/sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg";
    private static final String SYSFS_REG_FALLBACK = "/sys/class/leds/aw22xxx_led/reg";
    private static final String CMD_OFF            = "00 00 00 00 00 00";

    private static final CharSequence[] MODE_ENTRIES = new CharSequence[] {
        "Lively", "Rhythm", "AI (Smart)", "Solid"
    };
    private static final CharSequence[] MODE_VALUES = new CharSequence[] {
        "1", "2", "0", "3"
    };

    private static final CharSequence[] COLOR_ENTRIES = new CharSequence[] {
        "Multi-color", "Red", "Yellow", "Green", "Blue", "Purple", "Custom"
    };
    private static final CharSequence[] COLOR_VALUES = new CharSequence[] {
        "0", "1", "2", "3", "4", "5", "6"
    };

    private static final int[] QUICK_SWATCHES = new int[] {
        0xFF1A1A, // Vivid Red
        0xFF6A00, // Orange
        0xFFD000, // Gold
        0x32FF20, // Lime
        0x00FF99, // Mint
        0x00FFFF, // Cyan
        0x0078FF, // Ice Blue
        0x7800FF, // Violet
        0xFF0080, // Hot Pink
        0xFFFFFF  // Pure White
    };

    private static final Handler sHandler = new Handler(Looper.getMainLooper());
    private static Handler sHwHandler;
    private static Runnable sStopPreviewRunnable;
    private static boolean sPreviewing = false;

    public color_led_applications() {}

    private static synchronized Handler hwHandler() {
        if (sHwHandler == null) {
            HandlerThread ht = new HandlerThread("ActiveHaloHw");
            ht.start();
            sHwHandler = new Handler(ht.getLooper());
        }
        return sHwHandler;
    }

    @Override
    public boolean equals(Object obj) {
        if (obj == null) return false;
        try {
            if (obj instanceof PreferenceFragmentCompat) {
                attach((PreferenceFragmentCompat) obj);
                return true;
            }
        } catch (Throwable t) {
            Log.e(TAG, "attach failed", t);
        }
        return false;
    }

    private static void attach(final PreferenceFragmentCompat frag) {
        final Context ctx = frag.getContext();
        final PreferenceScreen screen = frag.getPreferenceScreen();
        if (ctx == null || screen == null) return;
        final ContentResolver cr = ctx.getContentResolver();

        // 1. Set page title to "Active Halo"
        try {
            Object act = frag.getClass().getMethod("getActivity").invoke(frag);
            if (act instanceof Activity) {
                ((Activity) act).setTitle("Active Halo");
            }
        } catch (Throwable ignored) {}

        // 2. Preserve original "Manage notification apps" preference click behavior
        try {
            Preference appsPref = frag.findPreference(KEY_NOTIF_APPS);
            if (appsPref != null) {
                try {
                    java.lang.reflect.Field f = frag.getClass().getDeclaredField("mManageNotification");
                    f.setAccessible(true);
                    f.set(frag, appsPref);
                } catch (Throwable ignored) {}
                appsPref.setOnPreferenceClickListener(new Preference.OnPreferenceClickListener() {
                    @Override
                    public boolean onPreferenceClick(Preference p) {
                        try {
                            Intent intent = new Intent();
                            intent.setClassName("com.android.settings",
                                    "com.android.settings.Settings$NotificationAppListActivity");
                            ctx.startActivity(intent);
                            return true;
                        } catch (Throwable t) {
                            try {
                                Intent fallback = new Intent("android.settings.ALL_APPS_NOTIFICATION_SETTINGS");
                                ctx.startActivity(fallback);
                                return true;
                            } catch (Throwable t2) {
                                Log.w(TAG, "Failed to open notification apps", t2);
                                return false;
                            }
                        }
                    }
                });
            }
        } catch (Throwable t) {
            Log.w(TAG, "setupManageNotification fallback err", t);
        }

        // 3. Hide China-only WeChat Red Packets preference
        try {
            Preference redPkg = frag.findPreference(KEY_RED_PACKAGE);
            if (redPkg != null) redPkg.setVisible(false);
        } catch (Throwable ignored) {}

        // 4. Rename master switch cleanly to "Active Halo Lighting"
        final Preference masterPref = frag.findPreference(KEY_MASTER_PREF);
        if (masterPref != null) {
            masterPref.setTitle("Active Halo Lighting");
            masterPref.setSummary("Rear RGB halo ring for calls, notifications, charging & music");
        }

        // 5. Avoid duplicating preferences on re-entry
        Preference existingCat = screen.findPreference(PREF_CAT_EFFECTS);
        final PreferenceCategory effectsCat;
        final DropDownPreference modePref;
        final DropDownPreference colorPref;
        final Preference customPref;
        final CheckBoxPreference alwaysOnPref;
        final Preference previewPref;

        if (existingCat instanceof PreferenceCategory) {
            effectsCat = (PreferenceCategory) existingCat;
            modePref = (DropDownPreference) effectsCat.findPreference(PREF_MODE);
            colorPref = (DropDownPreference) effectsCat.findPreference(PREF_COLOR);
            customPref = effectsCat.findPreference(PREF_CUSTOM);
            alwaysOnPref = (CheckBoxPreference) effectsCat.findPreference(PREF_ALWAYS_ON);
            previewPref = effectsCat.findPreference(PREF_PREVIEW);
        } else {
            effectsCat = new PreferenceCategory(ctx, null);
            effectsCat.setKey(PREF_CAT_EFFECTS);
            effectsCat.setTitle("Active Halo Effects");
            effectsCat.setOrder(1);
            screen.addPreference(effectsCat);

            modePref = new DropDownPreference(ctx);
            modePref.setKey(PREF_MODE);
            modePref.setTitle("Lighting style");
            modePref.setPersistent(false);
            modePref.setEntries(MODE_ENTRIES);
            modePref.setEntryValues(MODE_VALUES);
            modePref.setOrder(1);
            effectsCat.addPreference(modePref);

            colorPref = new DropDownPreference(ctx);
            colorPref.setKey(PREF_COLOR);
            colorPref.setTitle("Lighting color");
            colorPref.setPersistent(false);
            colorPref.setEntries(COLOR_ENTRIES);
            colorPref.setEntryValues(COLOR_VALUES);
            colorPref.setOrder(2);
            effectsCat.addPreference(colorPref);

            customPref = new TextPreference(ctx);
            customPref.setKey(PREF_CUSTOM);
            customPref.setTitle("Custom colors & LEDs");
            customPref.setPersistent(false);
            customPref.setOrder(3);
            effectsCat.addPreference(customPref);

            alwaysOnPref = new CheckBoxPreference(ctx);
            alwaysOnPref.setKey(PREF_ALWAYS_ON);
            alwaysOnPref.setTitle("Keep on");
            alwaysOnPref.setSummary("Keep rear Active Halo ring continuously lit");
            alwaysOnPref.setPersistent(false);
            alwaysOnPref.setOrder(4);
            effectsCat.addPreference(alwaysOnPref);

            previewPref = new TextPreference(ctx);
            previewPref.setKey(PREF_PREVIEW);
            previewPref.setTitle("Preview Active Halo");
            previewPref.setPersistent(false);
            previewPref.setOrder(5);
            effectsCat.addPreference(previewPref);
        }

        int curMode = getSecureInt(cr, SEC_HALO_MODE, MODE_LIVELY);
        int curColor = getSecureInt(cr, SEC_HALO_COLOR, 0);
        if (modePref != null) modePref.setValue(String.valueOf(curMode));
        if (colorPref != null) colorPref.setValue(String.valueOf(curColor));
        if (alwaysOnPref != null) {
            alwaysOnPref.setChecked(getSecureInt(cr, SEC_ALWAYS_ON, 0) == 1);
            alwaysOnPref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
                @Override
                public boolean onPreferenceChange(Preference p, Object newVal) {
                    boolean on = Boolean.TRUE.equals(newVal);
                    putSecureInt(cr, SEC_ALWAYS_ON, on ? 1 : 0);
                    return true;
                }
            });
        }
        updateCustomSummary(customPref, cr, curColor);
        updatePreviewSummary(previewPref, curMode, curColor, false);

        if (modePref != null) {
            modePref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
                @Override
                public boolean onPreferenceChange(Preference p, Object newVal) {
                    int m = parseIntSafe(String.valueOf(newVal), MODE_LIVELY);
                    putSecureInt(cr, SEC_HALO_MODE, m);
                    modePref.setValue(String.valueOf(m));
                    int c = getSecureInt(cr, SEC_HALO_COLOR, 0);
                    if (getSecureInt(cr, SEC_ALWAYS_ON, 0) == 1) {
                        updatePreviewSummary(previewPref, m, c, false);
                    } else {
                        triggerPreview(cr, previewPref, m, c);
                    }
                    return true;
                }
            });
        }

        if (colorPref != null) {
            colorPref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
                @Override
                public boolean onPreferenceChange(Preference p, Object newVal) {
                    int c = parseIntSafe(String.valueOf(newVal), 0);
                    putSecureInt(cr, SEC_HALO_COLOR, c);
                    colorPref.setValue(String.valueOf(c));
                    updateCustomSummary(customPref, cr, c);
                    int m = getSecureInt(cr, SEC_HALO_MODE, MODE_LIVELY);
                    if (c == COLOR_CUSTOM) {
                        openCustomLedDialog(ctx, cr, colorPref, customPref, previewPref);
                    } else if (getSecureInt(cr, SEC_ALWAYS_ON, 0) == 1) {
                        updatePreviewSummary(previewPref, m, c, false);
                    } else {
                        triggerPreview(cr, previewPref, m, c);
                    }
                    return true;
                }
            });
        }

        if (customPref != null) {
            customPref.setOnPreferenceClickListener(new Preference.OnPreferenceClickListener() {
                @Override
                public boolean onPreferenceClick(Preference p) {
                    openCustomLedDialog(ctx, cr, colorPref, customPref, previewPref);
                    return true;
                }
            });
        }

        if (previewPref != null) {
            previewPref.setOnPreferenceClickListener(new Preference.OnPreferenceClickListener() {
                @Override
                public boolean onPreferenceClick(Preference p) {
                    int m = getSecureInt(cr, SEC_HALO_MODE, MODE_LIVELY);
                    int c = getSecureInt(cr, SEC_HALO_COLOR, 0);
                    if (sPreviewing) {
                        stopPreview(cr, previewPref, m, c);
                    } else {
                        triggerPreview(cr, previewPref, m, c);
                    }
                    return true;
                }
            });
        }

        // 6. Add "Flip to mute" V3 toggle inside color_led_pulse_category
        try {
            Preference pulseCatObj = frag.findPreference(KEY_PULSE_CAT);
            if (pulseCatObj instanceof PreferenceGroup) {
                PreferenceGroup pulseCat = (PreferenceGroup) pulseCatObj;
                if (pulseCat.findPreference(PREF_FLIP_MUTE) == null) {
                    CheckBoxPreference flipPref = new CheckBoxPreference(ctx);
                    flipPref.setKey(PREF_FLIP_MUTE);
                    flipPref.setTitle("Flip to mute");
                    flipPref.setSummary("Place phone face down to silence incoming calls");
                    flipPref.setPersistent(false);
                    flipPref.setOrder(95);
                    flipPref.setChecked(getSecureInt(cr, SEC_FLIP_MUTE, 0) == 1);
                    flipPref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
                        @Override
                        public boolean onPreferenceChange(Preference p, Object newVal) {
                            boolean on = Boolean.TRUE.equals(newVal);
                            putSecureInt(cr, SEC_FLIP_MUTE, on ? 1 : 0);
                            return true;
                        }
                    });
                    pulseCat.addPreference(flipPref);
                }
            }
        } catch (Throwable t) {
            Log.w(TAG, "add flipPref err", t);
        }

        // 7. Sync Active Halo Effects category visibility with master switch
        boolean masterOn = getSecureInt(cr, SEC_LIGHT_TURN_ON, 1) == 1;
        effectsCat.setVisible(masterOn);

        if (masterPref != null) {
            final Preference.OnPreferenceChangeListener origListener =
                    masterPref.getOnPreferenceChangeListener();
            masterPref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
                @Override
                public boolean onPreferenceChange(Preference p, Object newVal) {
                    boolean ok = true;
                    if (origListener != null) {
                        ok = origListener.onPreferenceChange(p, newVal);
                    }
                    boolean on = Boolean.TRUE.equals(newVal);
                    effectsCat.setVisible(on);
                    if (!on) {
                        int m = getSecureInt(cr, SEC_HALO_MODE, MODE_LIVELY);
                        int c = getSecureInt(cr, SEC_HALO_COLOR, 0);
                        stopPreview(cr, previewPref, m, c);
                    }
                    return ok;
                }
            });
        }
    }

    // ======================== CUSTOM COLOR & 6-LED EDITOR DIALOG ========================

    private static void openCustomLedDialog(final Context ctx, final ContentResolver cr,
                                            final DropDownPreference colorPref,
                                            final Preference customPref,
                                            final Preference previewPref) {
        final int[] leds = loadCustomLeds(cr);
        final boolean[] individualMode = new boolean[] { !allSame(leds) };
        final int[] selectedIdx = new int[] { 0 };
        final boolean[] updatingUi = new boolean[] { false };

        final boolean isNight = (ctx.getResources().getConfiguration().uiMode
                & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        final int fgPrimary   = isNight ? 0xFFF2F2F7 : 0xFF1C1C1E;
        final int fgSecondary = isNight ? 0xFFA0A0AA : 0xFF636366;
        final int selStroke   = isNight ? 0xFFFFFFFF : 0xFF111111;
        final int unselStroke = isNight ? 0x55AAAAAA : 0x55666666;
        final int inputBg     = isNight ? 0xFF2C2C2E : 0xFFEAEAF0;

        final float d = ctx.getResources().getDisplayMetrics().density;
        final int pad = (int) (16 * d);

        ScrollView scroll = new ScrollView(ctx);
        LinearLayout root = new LinearLayout(ctx);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(pad, (int) (10 * d), pad, (int) (8 * d));
        scroll.addView(root);

        // 1. Mode toggle row: [ All LEDs ]  [ Per LED (1-6) ]
        LinearLayout tabRow = new LinearLayout(ctx);
        tabRow.setOrientation(LinearLayout.HORIZONTAL);
        tabRow.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams tabRowLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        tabRowLp.bottomMargin = (int) (14 * d);
        root.addView(tabRow, tabRowLp);

        final TextView tabAll = makePillButton(ctx, "All LEDs", d);
        final TextView tabInd = makePillButton(ctx, "Per LED (1–6)", d);
        tabAll.setSingleLine(true);
        tabInd.setSingleLine(true);
        LinearLayout.LayoutParams pillLp1 = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        pillLp1.rightMargin = (int) (8 * d);
        LinearLayout.LayoutParams pillLp2 = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        tabRow.addView(tabAll, pillLp1);
        tabRow.addView(tabInd, pillLp2);

        // 2. 6 Individual LED circular badges (LED 1 .. LED 6) - fits comfortably without clipping
        LinearLayout ledRow = new LinearLayout(ctx);
        ledRow.setOrientation(LinearLayout.HORIZONTAL);
        ledRow.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams ledRowLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        ledRowLp.bottomMargin = (int) (14 * d);
        root.addView(ledRow, ledRowLp);

        final TextView[] ledViews = new TextView[6];
        int circleSz = (int) (38 * d);
        for (int i = 0; i < 6; i++) {
            TextView tv = new TextView(ctx);
            tv.setText(String.valueOf(i + 1));
            tv.setGravity(Gravity.CENTER);
            tv.setTypeface(Typeface.DEFAULT_BOLD);
            tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(circleSz, circleSz);
            lp.leftMargin = (int) (3 * d);
            lp.rightMargin = (int) (3 * d);
            ledRow.addView(tv, lp);
            ledViews[i] = tv;
        }

        // 3. Active target label + Hex input + "Off" quick button
        LinearLayout hexRow = new LinearLayout(ctx);
        hexRow.setOrientation(LinearLayout.HORIZONTAL);
        hexRow.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams hexRowLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        hexRowLp.bottomMargin = (int) (12 * d);
        root.addView(hexRow, hexRowLp);

        final TextView targetLabel = new TextView(ctx);
        targetLabel.setTextColor(fgPrimary);
        targetLabel.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        targetLabel.setTypeface(Typeface.DEFAULT_BOLD);
        LinearLayout.LayoutParams targetLp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        hexRow.addView(targetLabel, targetLp);

        TextView hashTv = new TextView(ctx);
        hashTv.setText("#");
        hashTv.setTextColor(fgSecondary);
        hashTv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        hashTv.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        hashTv.setPadding(0, 0, (int) (3 * d), 0);
        hexRow.addView(hashTv);

        final EditText hexEdit = new EditText(ctx);
        hexEdit.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        hexEdit.setFilters(new InputFilter[] { new InputFilter.LengthFilter(6) });
        hexEdit.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        hexEdit.setTextColor(fgPrimary);
        hexEdit.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13.5f);
        hexEdit.setMinWidth((int) (78 * d));
        hexEdit.setPadding((int) (8 * d), (int) (6 * d), (int) (8 * d), (int) (6 * d));
        hexEdit.setGravity(Gravity.CENTER);
        GradientDrawable hexBg = new GradientDrawable();
        hexBg.setCornerRadius(10 * d);
        hexBg.setColor(inputBg);
        hexEdit.setBackground(hexBg);
        hexRow.addView(hexEdit);

        final TextView offBtn = makePillButton(ctx, "Off", d);
        offBtn.setSingleLine(true);
        LinearLayout.LayoutParams offLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        offLp.leftMargin = (int) (8 * d);
        hexRow.addView(offBtn, offLp);

        // 4. R, G, B SeekBars
        final TextView rValTv = new TextView(ctx);
        final TextView gValTv = new TextView(ctx);
        final TextView bValTv = new TextView(ctx);
        rValTv.setTextColor(fgPrimary);
        gValTv.setTextColor(fgPrimary);
        bValTv.setTextColor(fgPrimary);
        final SeekBar rBar = addRgbSlider(ctx, root, "R", 0xFFFF453A, rValTv, d);
        final SeekBar gBar = addRgbSlider(ctx, root, "G", 0xFF30D158, gValTv, d);
        final SeekBar bBar = addRgbSlider(ctx, root, "B", 0xFF0A84FF, bValTv, d);

        // 5. Quick Swatch Palette (2 rows of 5)
        TextView swTitle = new TextView(ctx);
        swTitle.setText("Quick colors");
        swTitle.setTextColor(fgSecondary);
        swTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        LinearLayout.LayoutParams swTitleLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        swTitleLp.topMargin = (int) (8 * d);
        swTitleLp.bottomMargin = (int) (8 * d);
        root.addView(swTitle, swTitleLp);

        final Runnable[] refreshRef = new Runnable[1];
        for (int row = 0; row < 2; row++) {
            LinearLayout swRow = new LinearLayout(ctx);
            swRow.setOrientation(LinearLayout.HORIZONTAL);
            swRow.setGravity(Gravity.CENTER);
            LinearLayout.LayoutParams swRowLp = new LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
            swRowLp.bottomMargin = (int) (8 * d);
            root.addView(swRow, swRowLp);
            for (int col = 0; col < 5; col++) {
                final int swatchRgb = QUICK_SWATCHES[row * 5 + col];
                View dot = new View(ctx);
                GradientDrawable gd = new GradientDrawable();
                gd.setShape(GradientDrawable.OVAL);
                gd.setColor(0xFF000000 | swatchRgb);
                gd.setStroke((int) (1.2f * d), unselStroke);
                dot.setBackground(gd);
                int dotSz = (int) (32 * d);
                LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(dotSz, dotSz);
                dlp.leftMargin = (int) (7 * d);
                dlp.rightMargin = (int) (7 * d);
                dot.setOnClickListener(new View.OnClickListener() {
                    @Override
                    public void onClick(View v) {
                        applyColorToSelection(leds, individualMode[0], selectedIdx[0], swatchRgb);
                        refreshRef[0].run();
                        scheduleLiveTest(cr, leds);
                    }
                });
                swRow.addView(dot, dlp);
            }
        }

        // Refresh UI helper
        refreshRef[0] = new Runnable() {
            @Override
            public void run() {
                updatingUi[0] = true;
                try {
                    stylePill(tabAll, !individualMode[0], isNight, d);
                    stylePill(tabInd, individualMode[0], isNight, d);
                    stylePill(offBtn, false, isNight, d);

                    int activeRgb = leds[selectedIdx[0]] & 0xFFFFFF;
                    int r = (activeRgb >> 16) & 0xFF;
                    int g = (activeRgb >> 8) & 0xFF;
                    int b = activeRgb & 0xFF;

                    targetLabel.setText(individualMode[0]
                            ? ("LED " + (selectedIdx[0] + 1))
                            : "All 6 LEDs");

                    for (int i = 0; i < 6; i++) {
                        int c = leds[i] & 0xFFFFFF;
                        boolean sel = (!individualMode[0]) || (i == selectedIdx[0]);
                        GradientDrawable bg = new GradientDrawable();
                        bg.setShape(GradientDrawable.OVAL);
                        bg.setColor(0xFF000000 | c);
                        bg.setStroke((int) ((sel ? 3.0f : 1.2f) * d), sel ? selStroke : unselStroke);
                        ledViews[i].setBackground(bg);
                        int lum = (((c >> 16) & 0xFF) * 299 + ((c >> 8) & 0xFF) * 587 + (c & 0xFF) * 114) / 1000;
                        ledViews[i].setTextColor(lum > 145 ? Color.BLACK : Color.WHITE);
                    }

                    rBar.setProgress(r);
                    gBar.setProgress(g);
                    bBar.setProgress(b);
                    rValTv.setText(String.valueOf(r));
                    gValTv.setText(String.valueOf(g));
                    bValTv.setText(String.valueOf(b));
                    String hexStr = String.format("%06X", activeRgb);
                    if (!hexStr.equalsIgnoreCase(hexEdit.getText().toString())) {
                        hexEdit.setText(hexStr);
                        hexEdit.setSelection(hexStr.length());
                    }
                } finally {
                    updatingUi[0] = false;
                }
            }
        };

        // Wire tab clicks
        tabAll.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                individualMode[0] = false;
                int cur = leds[selectedIdx[0]] & 0xFFFFFF;
                applyColorToSelection(leds, false, 0, cur);
                refreshRef[0].run();
                scheduleLiveTest(cr, leds);
            }
        });
        tabInd.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                individualMode[0] = true;
                refreshRef[0].run();
            }
        });

        // Wire LED badge clicks
        for (int i = 0; i < 6; i++) {
            final int idx = i;
            ledViews[i].setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    individualMode[0] = true;
                    selectedIdx[0] = idx;
                    refreshRef[0].run();
                }
            });
        }

        // Wire Off button
        offBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                applyColorToSelection(leds, individualMode[0], selectedIdx[0], 0x000000);
                refreshRef[0].run();
                scheduleLiveTest(cr, leds);
            }
        });

        // Wire RGB sliders
        SeekBar.OnSeekBarChangeListener sliderListener = new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar sb, int progress, boolean fromUser) {
                if (updatingUi[0] || !fromUser) return;
                int rgb = (rBar.getProgress() << 16) | (gBar.getProgress() << 8) | bBar.getProgress();
                applyColorToSelection(leds, individualMode[0], selectedIdx[0], rgb);
                refreshRef[0].run();
                scheduleLiveTest(cr, leds);
            }
            @Override public void onStartTrackingTouch(SeekBar sb) {}
            @Override public void onStopTrackingTouch(SeekBar sb) {}
        };
        rBar.setOnSeekBarChangeListener(sliderListener);
        gBar.setOnSeekBarChangeListener(sliderListener);
        bBar.setOnSeekBarChangeListener(sliderListener);

        // Wire Hex EditText
        hexEdit.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override
            public void afterTextChanged(Editable s) {
                if (updatingUi[0] || s == null) return;
                String str = s.toString().trim();
                if (str.length() == 6) {
                    try {
                        int rgb = Integer.parseInt(str, 16) & 0xFFFFFF;
                        applyColorToSelection(leds, individualMode[0], selectedIdx[0], rgb);
                        refreshRef[0].run();
                        scheduleLiveTest(cr, leds);
                    } catch (Throwable ignored) {}
                }
            }
        });

        refreshRef[0].run();

        AlertDialog.Builder builder = new AlertDialog.Builder(
                ctx,
                isNight ? android.R.style.Theme_DeviceDefault_Dialog_Alert
                        : android.R.style.Theme_DeviceDefault_Light_Dialog_Alert);
        builder.setTitle("Custom Active Halo Colors");
        builder.setView(scroll);
        builder.setNegativeButton("Cancel", new DialogInterface.OnClickListener() {
            @Override
            public void onClick(DialogInterface dialog, int which) {
                int negSeq = -((int) ((System.currentTimeMillis() & 0x3FFFFFFF) | 1));
                putSecureInt(cr, SEC_PREVIEW_SEQ, negSeq);
            }
        });
        builder.setNeutralButton("Test", null);
        builder.setPositiveButton("Save", new DialogInterface.OnClickListener() {
            @Override
            public void onClick(DialogInterface dialog, int which) {
                saveCustomLeds(cr, leds);
                putSecureInt(cr, SEC_HALO_COLOR, COLOR_CUSTOM);
                if (colorPref != null) colorPref.setValue(String.valueOf(COLOR_CUSTOM));
                updateCustomSummary(customPref, cr, COLOR_CUSTOM);
                int m = getSecureInt(cr, SEC_HALO_MODE, MODE_LIVELY);
                if (getSecureInt(cr, SEC_ALWAYS_ON, 0) == 1) {
                    // Keep-on is active: let ActiveHaloService seamlessly apply new colors continuously
                    int negSeq = -((int) ((System.currentTimeMillis() & 0x3FFFFFFF) | 1));
                    putSecureInt(cr, SEC_PREVIEW_SEQ, negSeq);
                } else {
                    triggerPreview(cr, previewPref, m, COLOR_CUSTOM);
                }
            }
        });

        final AlertDialog dlg = builder.create();
        dlg.show();

        // Keep dialog open when pressing Neutral "Test" button
        Button testBtn = dlg.getButton(DialogInterface.BUTTON_NEUTRAL);
        if (testBtn != null) {
            testBtn.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    int m = getSecureInt(cr, SEC_HALO_MODE, MODE_LIVELY);
                    writeCustomSramAsync(m, copy6(leds), false);
                }
            });
        }
    }

    private static TextView makePillButton(Context ctx, String text, float d) {
        TextView tv = new TextView(ctx);
        tv.setText(text);
        tv.setGravity(Gravity.CENTER);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f);
        tv.setTypeface(Typeface.DEFAULT_BOLD);
        tv.setPadding((int) (12 * d), (int) (8 * d), (int) (12 * d), (int) (8 * d));
        return tv;
    }

    private static void stylePill(TextView tv, boolean selected, boolean isNight, float d) {
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(16 * d);
        if (selected) {
            bg.setColor(0xFF0D84FF);
            tv.setTextColor(Color.WHITE);
        } else {
            bg.setColor(isNight ? 0xFF2C2C2E : 0xFFE5E5EA);
            bg.setStroke((int) (1 * d), isNight ? 0xFF48484A : 0xFFC7C7CC);
            tv.setTextColor(isNight ? 0xFFE5E5EA : 0xFF1C1C1E);
        }
        tv.setBackground(bg);
    }

    private static SeekBar addRgbSlider(Context ctx, LinearLayout parent, String label,
                                        int tintColor, TextView valTv, float d) {
        LinearLayout row = new LinearLayout(ctx);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        rlp.bottomMargin = (int) (6 * d);
        parent.addView(row, rlp);

        TextView lbl = new TextView(ctx);
        lbl.setText(label);
        lbl.setTextColor(tintColor);
        lbl.setTypeface(Typeface.DEFAULT_BOLD);
        lbl.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        lbl.setWidth((int) (24 * d));
        row.addView(lbl);

        SeekBar sb = new SeekBar(ctx);
        sb.setMax(255);
        LinearLayout.LayoutParams sblp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        row.addView(sb, sblp);

        valTv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        valTv.setTypeface(Typeface.MONOSPACE);
        valTv.setGravity(Gravity.END);
        valTv.setWidth((int) (36 * d));
        row.addView(valTv);
        return sb;
    }

    private static void applyColorToSelection(int[] leds, boolean individual, int idx, int rgb) {
        rgb &= 0xFFFFFF;
        if (individual) {
            leds[idx] = rgb;
        } else {
            for (int i = 0; i < 6; i++) leds[i] = rgb;
        }
    }

    private static Runnable sPendingLiveTest;
    private static void scheduleLiveTest(final ContentResolver cr, final int[] leds) {
        final int[] snap = copy6(leds);
        if (sPendingLiveTest != null) sHandler.removeCallbacks(sPendingLiveTest);
        sPendingLiveTest = new Runnable() {
            @Override
            public void run() {
                // Show steady solid colors while dialing sliders so user sees exact per-LED mix immediately
                writeCustomSramAsync(MODE_SOLID, snap, true);
            }
        };
        sHandler.postDelayed(sPendingLiveTest, 90L);
    }

    // ======================== PREVIEW & HARDWARE DISPATCH ========================

    private static void triggerPreview(final ContentResolver cr, final Preference previewPref,
                                       final int mode, final int color) {
        if (sStopPreviewRunnable != null) {
            sHandler.removeCallbacks(sStopPreviewRunnable);
        }
        sPreviewing = true;
        updatePreviewSummary(previewPref, mode, color, true);

        int seq = (int) ((System.currentTimeMillis() & 0x3FFFFFFF) | 1);
        putSecureInt(cr, SEC_PREVIEW_SEQ, seq);

        long dur = durationForMode(mode);
        sStopPreviewRunnable = new Runnable() {
            @Override
            public void run() {
                sPreviewing = false;
                int negSeq = -((int) ((System.currentTimeMillis() & 0x3FFFFFFF) | 1));
                putSecureInt(cr, SEC_PREVIEW_SEQ, negSeq);
                updatePreviewSummary(previewPref, mode, color, false);
            }
        };
        sHandler.postDelayed(sStopPreviewRunnable, dur);
    }

    private static void stopPreview(final ContentResolver cr, final Preference previewPref,
                                    final int mode, final int color) {
        if (sStopPreviewRunnable != null) {
            sHandler.removeCallbacks(sStopPreviewRunnable);
            sStopPreviewRunnable = null;
        }
        sPreviewing = false;
        updatePreviewSummary(previewPref, mode, color, false);
        int negSeq = -((int) ((System.currentTimeMillis() & 0x3FFFFFFF) | 1));
        putSecureInt(cr, SEC_PREVIEW_SEQ, negSeq);
    }

    private static void updateCustomSummary(Preference p, ContentResolver cr, int curColor) {
        if (p == null) return;
        int[] leds = loadCustomLeds(cr);
        String prefix = (curColor == COLOR_CUSTOM) ? "Active · " : "";
        if (allSame(leds)) {
            p.setSummary(prefix + String.format("All 6 LEDs: #%06X", leds[0] & 0xFFFFFF));
        } else {
            int lit = 0;
            for (int c : leds) if ((c & 0xFFFFFF) != 0) lit++;
            p.setSummary(prefix + "Individual LEDs (" + lit + "/6 lit) · tap to edit");
        }
    }

    private static void updatePreviewSummary(Preference p, int mode, int color, boolean playing) {
        if (p == null) return;
        String mName = modeName(mode);
        String cName = colorName(color);
        if (playing) {
            p.setSummary("Playing " + mName + " · " + cName + " (tap to stop)");
        } else {
            p.setSummary("Tap to light up rear Halo ring (" + mName + " · " + cName + ")");
        }
    }

    private static String modeName(int mode) {
        if (mode == MODE_LIVELY) return "Lively";
        if (mode == MODE_RHYTHM) return "Rhythm";
        if (mode == MODE_SOLID) return "Solid";
        return "AI (Smart)";
    }

    private static String colorName(int color) {
        switch (color) {
            case 1: return "Red";
            case 2: return "Yellow";
            case 3: return "Green";
            case 4: return "Blue";
            case 5: return "Purple";
            case COLOR_CUSTOM: return "Custom";
            default: return "Multi-color";
        }
    }

    private static String buildShortCmd(int mode, int color) {
        String mHex = (mode == MODE_LIVELY) ? "02" : (mode == MODE_RHYTHM ? "01" : "04");
        String cHex = (color >= 0 && color <= 5) ? ("0" + color) : "00";
        return "00 " + mHex + " " + cHex + " 00 00 00";
    }

    private static long durationForMode(int mode) {
        if (mode == MODE_LIVELY) return 10000L;
        if (mode == MODE_RHYTHM) return 2200L;
        if (mode == MODE_SOLID) return 6000L;
        return 6200L;
    }

    // ======================== AW22127 CUSTOM SRAM UPLOADER ========================

    private static byte[] buildCustomSram(int mode, int[] rgb6, boolean continuous) {
        int loops = continuous ? 0 : (mode == MODE_LIVELY ? 2 : 3);
        int framesPerLed;
        if (mode == MODE_SOLID) {
            framesPerLed = 1;
            loops = 0;
        } else if (mode == MODE_LIVELY) {
            framesPerLed = 4;
        } else if (mode == MODE_AI) {
            framesPerLed = 3;
        } else {
            framesPerLed = 2; // Rhythm sync pulse
        }

        int totalLen = 13 + 6 * 9 + 6 * (1 + framesPerLed * 7);
        byte[] s = new byte[totalLen];
        int p = 0;
        // AW22127 SRAM Header: 6 independent LED groups
        s[p++] = 0x00; s[p++] = (byte) 0x80; s[p++] = 0x01; s[p++] = 0x01;
        s[p++] = 0x07; s[p++] = 0x00; s[p++] = 0x00; s[p++] = 0x01;
        s[p++] = 0x06; // 6 groups (LED 0..5)
        s[p++] = 0x00; s[p++] = 0x00; s[p++] = 0x00; s[p++] = 0x00;

        for (int g = 0; g < 6; g++) {
            s[p++] = (byte) loops;
            s[p++] = 0x01; // 1 LED in group
            s[p++] = (byte) framesPerLed;
            s[p++] = 0; s[p++] = 0; s[p++] = 0; s[p++] = 0; s[p++] = 0; s[p++] = 0;
        }

        for (int i = 0; i < 6; i++) {
            int rgb = rgb6[i] & 0xFFFFFF;
            byte r = (byte) ((rgb >> 16) & 0xFF);
            byte g = (byte) ((rgb >> 8) & 0xFF);
            byte b = (byte) (rgb & 0xFF);
            s[p++] = (byte) i;

            if (mode == MODE_SOLID) {
                p = putFrame(s, p, 100, 0xFF, 0xFF, r, g, b);
            } else if (mode == MODE_LIVELY) {
                int pre = (i == 0) ? 1 : (i * 140);
                int post = (5 - i) * 140 + 40;
                p = putFrame(s, p, pre,  0x00, 0x00, r, g, b);
                p = putFrame(s, p, 320,  0x00, 0xFF, r, g, b);
                p = putFrame(s, p, 320,  0xFF, 0x00, r, g, b);
                p = putFrame(s, p, post, 0x00, 0x00, r, g, b);
            } else if (mode == MODE_AI) {
                if ((i & 1) == 0) {
                    p = putFrame(s, p, 300, 0x00, 0xFF, r, g, b);
                    p = putFrame(s, p, 300, 0xFF, 0x20, r, g, b);
                    p = putFrame(s, p, 180, 0x20, 0x00, r, g, b);
                } else {
                    p = putFrame(s, p, 180, 0x00, 0x20, r, g, b);
                    p = putFrame(s, p, 300, 0x20, 0xFF, r, g, b);
                    p = putFrame(s, p, 300, 0xFF, 0x00, r, g, b);
                }
            } else {
                // Rhythm: sync breathe
                p = putFrame(s, p, 350, 0x00, 0xFF, r, g, b);
                p = putFrame(s, p, 350, 0xFF, 0x00, r, g, b);
            }
        }
        return s;
    }

    private static int putFrame(byte[] s, int p, int dur, int bStart, int bEnd, byte r, byte g, byte b) {
        s[p++] = (byte) ((dur >> 8) & 0xFF);
        s[p++] = (byte) (dur & 0xFF);
        s[p++] = (byte) (bStart & 0xFF);
        s[p++] = (byte) (bEnd & 0xFF);
        s[p++] = r;
        s[p++] = g;
        s[p++] = b;
        return p;
    }

    private static void writeCustomSramAsync(final int mode, final int[] rgb6, final boolean continuous) {
        hwHandler().post(new Runnable() {
            @Override
            public void run() {
                File regFile = new File(SYSFS_REG_PRIMARY);
                if (!regFile.exists()) regFile = new File(SYSFS_REG_FALLBACK);
                if (!regFile.exists()) return;
                byte[] sram = buildCustomSram(mode, rgb6, continuous);
                int[][] initSeq = new int[][] {
                    {0xFF, 0x00}, {0x02, 0x01}, {0x0B, 0x06}, {0x0C, 0x00},
                    {0x05, 0x01}, {0x04, 0x01}, {0x09, 0x01}, {0x04, 0x03},
                    {0x05, 0x41}, {0xFF, 0x00}, {0xFF, 0x00}, {0xFF, 0x00},
                    {0xFF, 0x00}, {0x05, 0x01}
                };
                try {
                    for (int[] kv : initSeq) {
                        writeRegPair(regFile, kv[0], kv[1]);
                    }
                    for (byte b : sram) {
                        writeRegPair(regFile, 0x06, b & 0xFF);
                        writeRegPair(regFile, 0x04, 0x07);
                    }
                    writeRegPair(regFile, 0x05, 0x80);
                } catch (Throwable t) {
                    Log.w(TAG, "Direct reg SRAM write failed (system_server handles): " + t.getMessage());
                }
            }
        });
    }

    private static void writeRegPair(File regFile, int reg, int val) throws Exception {
        String s = String.format("%02x %02x", reg & 0xFF, val & 0xFF);
        try (FileOutputStream fos = new FileOutputStream(regFile)) {
            fos.write(s.getBytes(StandardCharsets.US_ASCII));
        }
    }

    private static void writeCmdAsync(final String cmd) {
        hwHandler().post(new Runnable() {
            @Override
            public void run() {
                File f = new File(SYSFS_CMD_PRIMARY);
                if (!f.exists()) f = new File(SYSFS_CMD_FALLBACK);
                if (!f.exists()) return;
                try (FileOutputStream fos = new FileOutputStream(f)) {
                    fos.write(cmd.getBytes(StandardCharsets.US_ASCII));
                    fos.flush();
                } catch (Throwable t) {
                    Log.w(TAG, "Direct sysfs write failed: " + t.getMessage());
                }
            }
        });
    }

    // ======================== HELPERS ========================

    private static int[] presetPalette(int color) {
        switch (color) {
            case 1: return fill6(0xB00807); // Red
            case 2: return fill6(0xD04000); // Yellow/Amber
            case 3: return fill6(0x00FE40); // Green
            case 4: return fill6(0x0047FE); // Blue
            case 5: return fill6(0x6000FF); // Purple
            default: return new int[] { 0xFF2020, 0x6000FB, 0x0000A0, 0x00A000, 0xFF1800, 0x0080FF };
        }
    }

    private static int[] fill6(int rgb) {
        return new int[] { rgb, rgb, rgb, rgb, rgb, rgb };
    }

    private static int[] copy6(int[] src) {
        int[] out = new int[6];
        for (int i = 0; i < 6; i++) out[i] = src[i] & 0xFFFFFF;
        return out;
    }

    private static boolean allSame(int[] leds) {
        int first = leds[0] & 0xFFFFFF;
        for (int i = 1; i < 6; i++) {
            if ((leds[i] & 0xFFFFFF) != first) return false;
        }
        return true;
    }

    private static int[] loadCustomLeds(ContentResolver cr) {
        String raw = null;
        try {
            raw = Settings.Secure.getString(cr, SEC_CUSTOM_LEDS);
        } catch (Throwable ignored) {}
        if (raw == null || raw.trim().isEmpty()) raw = DEFAULT_CUSTOM_LEDS;
        String[] parts = raw.split(",");
        int[] out = new int[] { 0xFF0080, 0x00FFFF, 0x40FF00, 0xFFB000, 0x8000FF, 0x0080FF };
        for (int i = 0; i < 6 && i < parts.length; i++) {
            try {
                out[i] = Integer.parseInt(parts[i].trim().replace("#", ""), 16) & 0xFFFFFF;
            } catch (Throwable ignored) {}
        }
        return out;
    }

    private static void saveCustomLeds(ContentResolver cr, int[] leds) {
        StringBuilder sb = new StringBuilder(48);
        for (int i = 0; i < 6; i++) {
            if (i > 0) sb.append(',');
            sb.append(String.format("%06X", leds[i] & 0xFFFFFF));
        }
        try {
            Settings.Secure.putString(cr, SEC_CUSTOM_LEDS, sb.toString());
        } catch (Throwable t) {
            Log.w(TAG, "saveCustomLeds failed", t);
        }
    }

    private static int getSecureInt(ContentResolver cr, String key, int def) {
        try {
            return Settings.Secure.getInt(cr, key, def);
        } catch (Throwable t) {
            return def;
        }
    }

    private static void putSecureInt(ContentResolver cr, String key, int val) {
        try {
            Settings.Secure.putInt(cr, key, val);
        } catch (Throwable t) {
            Log.w(TAG, "putSecureInt failed for " + key, t);
        }
    }

    private static int parseIntSafe(String s, int def) {
        try {
            return Integer.parseInt(s);
        } catch (Throwable t) {
            return def;
        }
    }
}
