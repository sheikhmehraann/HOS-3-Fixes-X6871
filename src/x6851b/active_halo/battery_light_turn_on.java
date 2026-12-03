import android.app.ActivityThread;
import android.content.BroadcastReceiver;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.database.ContentObserver;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.media.AudioAttributes;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Handler;
import android.os.HandlerThread;
import android.provider.Settings;
import android.telecom.TelecomManager;
import android.telephony.TelephonyManager;
import android.util.Log;

import java.io.File;
import java.io.FileOutputStream;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.util.Calendar;
import java.util.List;

/**
 * Native system_server Active Halo Lighting (Infinix Note 40 Pro+ X6851B / AW22127 V3) Engine.
 * Embedded inside /system_ext/framework/miui-services.jar (classes4.dex).
 *
 * Supports:
 *   1. Stock TranLedNote V3 hardware schemes via /sys/.../tran_led_cmd
 *   2. Custom 24-bit #RRGGBB colors & individual per-LED (LED 1..6) animations
 *      + Solid mode compiled directly into AW22127 MCU SRAM via /sys/.../aw22xxx_led/reg
 */
public final class battery_light_turn_on {
    private static final String TAG = "ActiveHaloService";

    private static final String SYSFS_CMD_PRIMARY  = "/sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/tran_led_cmd";
    private static final String SYSFS_CMD_FALLBACK = "/sys/led/led/tran_led_cmd";
    private static final String SYSFS_REG_PRIMARY  = "/sys/devices/platform/11ed0000.i2c/i2c-0/0-006a/leds/aw22xxx_led/reg";
    private static final String SYSFS_REG_FALLBACK = "/sys/class/leds/aw22xxx_led/reg";
    private static final String CMD_OFF            = "00 00 00 00 00 00";

    // HyperOS ColorLedSettings Settings.Secure keys
    private static final String KEY_MASTER      = "light_turn_on";
    private static final String KEY_CHARGE      = "battery_light_turn_on";
    private static final String KEY_NOTIF       = "notification_light_turn_on";
    private static final String KEY_CALL        = "breath_phone_enable";
    private static final String KEY_MUSIC       = "music_light_turn_on";
    private static final String KEY_GAME        = "breath_gamemode_enable";
    private static final String KEY_SCHED_EN    = "light_turn_on_Time";
    private static final String KEY_SCHED_ST    = "light_turn_on_startTime";
    private static final String KEY_SCHED_END   = "light_turn_on_endTime";
    private static final String KEY_GB_BOOST    = "gb_boosting";

    // Active Halo V3 + Custom Settings.Secure keys
    private static final String KEY_MODE        = "tran_led_mode_setting";
    private static final String KEY_COLOR       = "tran_led_color_setting";
    private static final String KEY_CUSTOM_LEDS = "tran_led_custom_leds";
    private static final String KEY_ALWAYS_ON   = "tran_led_always_on_setting";
    private static final String KEY_FLIP_MUTE   = "tran_led_back_up_mute_setting";
    private static final String KEY_PREVIEW     = "tran_led_preview_seq";

    private static final int MODE_AI      = 0;
    private static final int MODE_LIVELY  = 1;
    private static final int MODE_RHYTHM  = 2;
    private static final int MODE_SOLID   = 3;
    private static final int COLOR_CUSTOM = 6;
    private static final String DEFAULT_CUSTOM_LEDS = "FF0080,00FFFF,40FF00,FFB000,8000FF,0080FF";

    // Exact stock TranLedNote volume->gain hex table (index 0..15)
    private static final String[] MUSIC_GAIN_HEX = new String[] {
        "0D", "0D", "0E", "11", "12", "13", "1A", "1E",
        "1F", "20", "22", "25", "29", "3B", "3F", "3F"
    };

    // Priority levels
    private static final int PRIO_OFF       = 0;
    private static final int PRIO_ALWAYS_ON = 1;
    private static final int PRIO_CHARGE    = 2;
    private static final int PRIO_MUSIC     = 3;
    private static final int PRIO_GAME      = 4;
    private static final int PRIO_NOTIF     = 5;
    private static final int PRIO_CALL      = 6;
    private static final int PRIO_PREVIEW   = 7;

    private static volatile Engine sEngine;

    public battery_light_turn_on() {}

    @Override
    public boolean equals(Object obj) {
        if (obj == null) return false;
        try {
            if (obj instanceof String) {
                Engine e = sEngine;
                if (e != null) e.onNotificationOff();
                return true;
            }
            String cls = obj.getClass().getName();
            if (cls.endsWith("MiuiLightsService")) {
                ensureStarted(extractContext(obj));
                return true;
            }
            if (cls.contains("LightImpl")) {
                int id = extractIntField(obj, "mId", -1);
                if (sEngine == null) {
                    Object outer = extractObjField(obj, "this$0");
                    if (outer != null) ensureStarted(extractContext(outer));
                }
                Engine e = sEngine;
                if (e != null && id == 4) { // LIGHT_ID_NOTIFICATIONS
                    e.onNotificationOn();
                }
                return true;
            }
        } catch (Throwable t) {
            Log.e(TAG, "dispatch err", t);
        }
        return false;
    }

    private static synchronized void ensureStarted(Context ctx) {
        if (sEngine != null) return;
        if (ctx == null) {
            try {
                ActivityThread at = ActivityThread.currentActivityThread();
                if (at != null) ctx = at.getSystemContext();
            } catch (Throwable ignored) {}
        }
        if (ctx == null) return;
        Engine eng = new Engine(ctx);
        eng.start();
        sEngine = eng;
        Log.i(TAG, "ActiveHaloService started on AW22127 (V3 + Custom 6-LED SRAM)");
    }

    private static Context extractContext(Object obj) {
        if (obj == null) return null;
        for (Class<?> c = obj.getClass(); c != null; c = c.getSuperclass()) {
            try {
                Field f = c.getDeclaredField("mContext");
                f.setAccessible(true);
                Object v = f.get(obj);
                if (v instanceof Context) return (Context) v;
            } catch (Throwable ignored) {}
        }
        return null;
    }

    private static int extractIntField(Object obj, String name, int def) {
        for (Class<?> c = obj.getClass(); c != null; c = c.getSuperclass()) {
            try {
                Field f = c.getDeclaredField(name);
                f.setAccessible(true);
                return f.getInt(obj);
            } catch (Throwable ignored) {}
        }
        return def;
    }

    private static Object extractObjField(Object obj, String name) {
        for (Class<?> c = obj.getClass(); c != null; c = c.getSuperclass()) {
            try {
                Field f = c.getDeclaredField(name);
                f.setAccessible(true);
                return f.get(obj);
            } catch (Throwable ignored) {}
        }
        return null;
    }

    private static final class Engine {
        private final Context mContext;
        private final ContentResolver mCr;
        private final Handler mHandler;
        private AudioManager mAudioManager;
        private SensorManager mSensorManager;
        private Sensor mAccel;
        private boolean mFlipListenerActive = false;

        // Cached settings
        private boolean mMasterOn = true;
        private boolean mChargeOn = true;
        private boolean mNotifOn = true;
        private boolean mCallOn = true;
        private boolean mMusicOn = true;
        private boolean mGameOn = true;
        private boolean mAlwaysOn = false;
        private boolean mFlipMuteOn = false;
        private boolean mScheduleOn = false;
        private long mStartTime = 25200000L; // 07:00
        private long mEndTime = 82800000L;   // 23:00
        private int mMode = MODE_LIVELY;
        private int mColor = 0;
        private String mCustomLedsRaw = DEFAULT_CUSTOM_LEDS;
        private int[] mCustomLeds = new int[] { 0xFF0080, 0x00FFFF, 0x40FF00, 0xFFB000, 0x8000FF, 0x0080FF };
        private int mLastPreviewSeq = 0;

        // Live event states
        private boolean mPreviewActive = false;
        private boolean mCallRinging = false;
        private boolean mNotifActive = false;
        private boolean mGameActive = false;
        private boolean mMusicPlaying = false;
        private boolean mCharging = false;
        private boolean mHeadsetConnected = false;

        private int mActivePrio = PRIO_OFF;
        private String mLastCmd = "";
        private int mLastMusicGain = -1;

        private final Runnable mStopPreview = new Runnable() {
            @Override public void run() { mPreviewActive = false; evaluate(true); }
        };
        private final Runnable mStopNotif = new Runnable() {
            @Override public void run() { mNotifActive = false; evaluate(false); }
        };
        private final Runnable mStopGame = new Runnable() {
            @Override public void run() { mGameActive = false; evaluate(false); }
        };
        private final Runnable mLoopCall = new Runnable() {
            @Override public void run() {
                if (mCallRinging && mActivePrio == PRIO_CALL) {
                    mLastCmd = "";
                    evaluate(false);
                }
            }
        };
        private final Runnable mLoopCharge = new Runnable() {
            @Override public void run() {
                if (mCharging && mActivePrio == PRIO_CHARGE) {
                    mLastCmd = "";
                    evaluate(false);
                }
            }
        };
        private final Runnable mLoopAlwaysOn = new Runnable() {
            @Override public void run() {
                if (mAlwaysOn && mActivePrio == PRIO_ALWAYS_ON) {
                    mLastCmd = "";
                    evaluate(false);
                }
            }
        };

        private final SensorEventListener mFlipListener = new SensorEventListener() {
            @Override
            public void onSensorChanged(SensorEvent event) {
                if (event != null && event.values != null && event.values.length >= 3) {
                    if (event.values[2] < -8.2f && mCallRinging) {
                        silenceRinger();
                    }
                }
            }
            @Override public void onAccuracyChanged(Sensor sensor, int accuracy) {}
        };

        Engine(Context ctx) {
            mContext = ctx;
            mCr = ctx.getContentResolver();
            HandlerThread ht = new HandlerThread("ActiveHalo");
            ht.start();
            mHandler = new Handler(ht.getLooper());
        }

        void start() {
            mHandler.post(new Runnable() {
                @Override
                public void run() {
                    reloadSettings();
                    registerObservers();
                    registerReceivers();
                    registerAudioCallback();
                    updateHeadsetState();
                    evaluate(true);
                }
            });
        }

        void onNotificationOn() {
            mHandler.post(new Runnable() {
                @Override
                public void run() {
                    if (!mMasterOn || !mNotifOn) return;
                    mNotifActive = true;
                    mHandler.removeCallbacks(mStopNotif);
                    mLastCmd = "";
                    evaluate(false);
                    mHandler.postDelayed(mStopNotif, shortDuration(mMode));
                }
            });
        }

        void onNotificationOff() {
            mHandler.post(new Runnable() {
                @Override
                public void run() {
                    if (mNotifActive) {
                        mNotifActive = false;
                        mHandler.removeCallbacks(mStopNotif);
                        evaluate(false);
                    }
                }
            });
        }

        private void reloadSettings() {
            mMasterOn   = getSecInt(KEY_MASTER, 1) == 1;
            mChargeOn   = getSecInt(KEY_CHARGE, 1) == 1;
            mNotifOn    = getSecInt(KEY_NOTIF, 1) == 1;
            mCallOn     = getSecInt(KEY_CALL, 1) == 1;
            mMusicOn    = getSecInt(KEY_MUSIC, 1) == 1;
            mGameOn     = getSecInt(KEY_GAME, 1) == 1;
            mAlwaysOn   = getSecInt(KEY_ALWAYS_ON, 0) == 1;
            mFlipMuteOn = getSecInt(KEY_FLIP_MUTE, 0) == 1;
            mScheduleOn = getSecInt(KEY_SCHED_EN, 0) == 1;
            mStartTime  = getSecLong(KEY_SCHED_ST, 25200000L);
            mEndTime    = getSecLong(KEY_SCHED_END, 82800000L);
            mMode       = getSecInt(KEY_MODE, MODE_LIVELY);
            mColor      = getSecInt(KEY_COLOR, 0);
            String raw  = getSecStr(KEY_CUSTOM_LEDS, DEFAULT_CUSTOM_LEDS);
            if (raw == null || raw.trim().isEmpty()) raw = DEFAULT_CUSTOM_LEDS;
            mCustomLedsRaw = raw;
            mCustomLeds = parseLeds6(raw);
        }

        private void registerObservers() {
            ContentObserver obs = new ContentObserver(mHandler) {
                @Override
                public void onChange(boolean selfChange, Uri uri) {
                    reloadSettings();
                    if (uri != null && uri.toString().contains(KEY_PREVIEW)) {
                        int seq = getSecInt(KEY_PREVIEW, 0);
                        if (seq != mLastPreviewSeq) {
                            mLastPreviewSeq = seq;
                            mHandler.removeCallbacks(mStopPreview);
                            if (seq < 0) {
                                mPreviewActive = false;
                                mLastCmd = "";
                                evaluate(true);
                            } else if (seq > 0) {
                                mPreviewActive = true;
                                mLastCmd = "";
                                evaluate(true);
                                mHandler.postDelayed(mStopPreview, shortDuration(mMode));
                            }
                            return;
                        }
                    }
                    if (uri != null && uri.toString().contains(KEY_GB_BOOST)) {
                        boolean gb = getSecInt(KEY_GB_BOOST, 0) == 1;
                        if (gb && mMasterOn && mGameOn) {
                            mGameActive = true;
                            mHandler.removeCallbacks(mStopGame);
                            mLastCmd = "";
                            evaluate(false);
                            mHandler.postDelayed(mStopGame, shortDuration(mMode));
                        }
                        return;
                    }
                    mLastCmd = "";
                    evaluate(true);
                }
            };
            String[] keys = new String[] {
                KEY_MASTER, KEY_CHARGE, KEY_NOTIF, KEY_CALL, KEY_MUSIC, KEY_GAME,
                KEY_SCHED_EN, KEY_SCHED_ST, KEY_SCHED_END,
                KEY_MODE, KEY_COLOR, KEY_CUSTOM_LEDS, KEY_ALWAYS_ON, KEY_FLIP_MUTE, KEY_PREVIEW, KEY_GB_BOOST
            };
            for (String k : keys) {
                try {
                    mCr.registerContentObserver(Settings.Secure.getUriFor(k), false, obs);
                } catch (Throwable ignored) {}
            }
        }

        private void registerReceivers() {
            IntentFilter f = new IntentFilter();
            f.addAction(Intent.ACTION_BATTERY_CHANGED);
            f.addAction(TelephonyManager.ACTION_PHONE_STATE_CHANGED);
            f.addAction(Intent.ACTION_HEADSET_PLUG);
            f.addAction("android.media.VOLUME_CHANGED_ACTION");
            f.addAction("android.bluetooth.a2dp.profile.action.CONNECTION_STATE_CHANGED");
            f.addAction("android.bluetooth.headset.profile.action.CONNECTION_STATE_CHANGED");
            f.addAction(Intent.ACTION_SHUTDOWN);

            BroadcastReceiver br = new BroadcastReceiver() {
                @Override
                public void onReceive(Context c, final Intent intent) {
                    if (intent == null || intent.getAction() == null) return;
                    mHandler.post(new Runnable() {
                        @Override
                        public void run() {
                            handleBroadcast(intent);
                        }
                    });
                }
            };
            try {
                Intent sticky = mContext.registerReceiver(br, f, null, mHandler);
                if (sticky != null) handleBroadcast(sticky);
            } catch (Throwable t) {
                Log.w(TAG, "registerReceiver err", t);
            }
        }

        private void handleBroadcast(Intent intent) {
            String act = intent.getAction();
            if (Intent.ACTION_BATTERY_CHANGED.equals(act)) {
                int status = intent.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
                int plugged = intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0);
                boolean chg = (plugged != 0) && (status == BatteryManager.BATTERY_STATUS_CHARGING);
                if (chg != mCharging) {
                    mCharging = chg;
                    evaluate(false);
                }
            } else if (TelephonyManager.ACTION_PHONE_STATE_CHANGED.equals(act)) {
                String state = intent.getStringExtra(TelephonyManager.EXTRA_STATE);
                boolean ring = TelephonyManager.EXTRA_STATE_RINGING.equals(state);
                if (ring != mCallRinging) {
                    mCallRinging = ring;
                    updateFlipSensor(ring && mFlipMuteOn);
                    mLastCmd = "";
                    evaluate(false);
                }
            } else if (Intent.ACTION_HEADSET_PLUG.equals(act)
                    || act.contains("CONNECTION_STATE_CHANGED")) {
                updateHeadsetState();
                evaluate(false);
            } else if ("android.media.VOLUME_CHANGED_ACTION".equals(act)) {
                if (mActivePrio == PRIO_MUSIC) {
                    sendMusicGain();
                }
            } else if (Intent.ACTION_SHUTDOWN.equals(act)) {
                writeSysfs(CMD_OFF);
                mLastCmd = CMD_OFF;
                mActivePrio = PRIO_OFF;
            }
        }

        private void registerAudioCallback() {
            try {
                mAudioManager = (AudioManager) mContext.getSystemService(Context.AUDIO_SERVICE);
                if (mAudioManager == null) return;
                mAudioManager.registerAudioPlaybackCallback(new AudioManager.AudioPlaybackCallback() {
                    @Override
                    public void onPlaybackConfigChanged(List<AudioPlaybackConfiguration> configs) {
                        boolean playing = false;
                        if (configs != null) {
                            for (AudioPlaybackConfiguration cfg : configs) {
                                if (cfg == null) continue;
                                AudioAttributes aa = cfg.getAudioAttributes();
                                if (aa != null && aa.getUsage() == AudioAttributes.USAGE_MEDIA) {
                                    int st = getPlaybackState(cfg);
                                    if (st == 2 || st == -1) {
                                        playing = true;
                                        break;
                                    }
                                }
                            }
                        }
                        if (!playing && mAudioManager != null) {
                            playing = mAudioManager.isMusicActive();
                        }
                        if (playing != mMusicPlaying) {
                            mMusicPlaying = playing;
                            evaluate(false);
                        }
                    }
                }, mHandler);
            } catch (Throwable t) {
                Log.w(TAG, "registerAudioCallback err", t);
            }
        }

        private int getPlaybackState(AudioPlaybackConfiguration cfg) {
            try {
                return ((Integer) cfg.getClass().getMethod("getPlayerState").invoke(cfg)).intValue();
            } catch (Throwable t) {
                return -1;
            }
        }

        private void updateHeadsetState() {
            boolean hs = false;
            try {
                if (mAudioManager != null) {
                    AudioDeviceInfo[] outs = mAudioManager.getDevices(AudioManager.GET_DEVICES_OUTPUTS);
                    if (outs != null) {
                        for (AudioDeviceInfo d : outs) {
                            int t = d.getType();
                            if (t == AudioDeviceInfo.TYPE_WIRED_HEADSET
                                    || t == AudioDeviceInfo.TYPE_WIRED_HEADPHONES
                                    || t == AudioDeviceInfo.TYPE_USB_HEADSET
                                    || t == AudioDeviceInfo.TYPE_BLUETOOTH_A2DP
                                    || t == AudioDeviceInfo.TYPE_BLE_HEADSET) {
                                hs = true;
                                break;
                            }
                        }
                    }
                }
            } catch (Throwable ignored) {}
            mHeadsetConnected = hs;
        }

        private void updateFlipSensor(boolean enable) {
            try {
                if (enable && !mFlipListenerActive) {
                    if (mSensorManager == null) {
                        mSensorManager = (SensorManager) mContext.getSystemService(Context.SENSOR_SERVICE);
                        if (mSensorManager != null) {
                            mAccel = mSensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
                        }
                    }
                    if (mSensorManager != null && mAccel != null) {
                        mSensorManager.registerListener(mFlipListener, mAccel, SensorManager.SENSOR_DELAY_NORMAL, mHandler);
                        mFlipListenerActive = true;
                    }
                } else if (!enable && mFlipListenerActive && mSensorManager != null) {
                    mSensorManager.unregisterListener(mFlipListener);
                    mFlipListenerActive = false;
                }
            } catch (Throwable ignored) {}
        }

        private void silenceRinger() {
            try {
                TelecomManager tm = (TelecomManager) mContext.getSystemService(Context.TELECOM_SERVICE);
                if (tm != null) tm.silenceRinger();
                updateFlipSensor(false);
            } catch (Throwable ignored) {}
        }

        private boolean isWithinSchedule() {
            if (!mScheduleOn) return true;
            try {
                Calendar now = Calendar.getInstance();
                long curMs = (now.get(Calendar.HOUR_OF_DAY) * 3600L
                        + now.get(Calendar.MINUTE) * 60L
                        + now.get(Calendar.SECOND)) * 1000L;
                long s = normalizeDayMs(mStartTime);
                long e = normalizeDayMs(mEndTime);
                if (s == e) return true;
                if (s < e) return curMs >= s && curMs <= e;
                return curMs >= s || curMs <= e;
            } catch (Throwable t) {
                return true;
            }
        }

        private long normalizeDayMs(long v) {
            if (v > 0 && v <= 1440L) return v * 60000L;
            return v % 86400000L;
        }

        private void evaluate(boolean force) {
            mHandler.removeCallbacks(mLoopCall);
            mHandler.removeCallbacks(mLoopCharge);
            mHandler.removeCallbacks(mLoopAlwaysOn);

            int nextPrio = PRIO_OFF;
            if (mPreviewActive) {
                nextPrio = PRIO_PREVIEW;
            } else if (mMasterOn && isWithinSchedule()) {
                if (mCallRinging && mCallOn) nextPrio = PRIO_CALL;
                else if (mNotifActive && mNotifOn) nextPrio = PRIO_NOTIF;
                else if (mGameActive && mGameOn) nextPrio = PRIO_GAME;
                else if (mMusicPlaying && mMusicOn && !mHeadsetConnected) nextPrio = PRIO_MUSIC;
                else if (mCharging && mChargeOn) nextPrio = PRIO_CHARGE;
                else if (mAlwaysOn) nextPrio = PRIO_ALWAYS_ON;
            }

            if (!force && nextPrio == mActivePrio && nextPrio != PRIO_OFF && !mLastCmd.isEmpty()) {
                return;
            }
            mActivePrio = nextPrio;

            if (nextPrio == PRIO_OFF) {
                if (!CMD_OFF.equals(mLastCmd)) {
                    writeSysfs(CMD_OFF);
                    mLastCmd = CMD_OFF;
                }
                mLastMusicGain = -1;
                return;
            }

            if (nextPrio == PRIO_MUSIC) {
                if (mColor != 0) {
                    // Hardware audio-reactive 6-LED visualizer using Custom or selected preset color
                    String tag = "AUDIOSRAM:" + mColor + ":" + mCustomLedsRaw;
                    if (force || !tag.equals(mLastCmd)) {
                        int[] palette = (mColor == COLOR_CUSTOM) ? mCustomLeds : presetPalette(mColor);
                        writeCustomAudioSram(palette);
                        mLastCmd = tag;
                        mLastMusicGain = -1;
                    }
                    sendMusicGain();
                } else {
                    sendMusicGain();
                    String cmd = "00 0A " + musicModeHex(mMode) + " 00 00 00";
                    if (force || !cmd.equals(mLastCmd)) {
                        writeSysfs(cmd);
                        mLastCmd = cmd;
                    }
                }
                return;
            }

            boolean useLong = (nextPrio == PRIO_CALL || nextPrio == PRIO_CHARGE || nextPrio == PRIO_ALWAYS_ON);
            boolean useCustomSram = (mColor == COLOR_CUSTOM || mMode == MODE_SOLID);

            if (useCustomSram) {
                boolean continuous = useLong || (mMode == MODE_SOLID);
                String tag = "SRAM:" + mMode + ":" + mColor + ":" + continuous + ":" + mCustomLedsRaw;
                if (force || !tag.equals(mLastCmd)) {
                    int[] palette = (mColor == COLOR_CUSTOM) ? mCustomLeds : presetPalette(mColor);
                    writeCustomSram(mMode, palette, continuous);
                    mLastCmd = tag;
                }
                return;
            }

            String mHex = useLong ? longModeHex(mMode) : shortModeHex(mMode);
            String cHex = colorHex(mColor);
            String cmd = "00 " + mHex + " " + cHex + " 00 00 00";
            if (force || !cmd.equals(mLastCmd)) {
                writeSysfs(cmd);
                mLastCmd = cmd;
            }
            if (nextPrio == PRIO_CALL) {
                mHandler.postDelayed(mLoopCall, longDuration(mMode));
            } else if (nextPrio == PRIO_CHARGE) {
                mHandler.postDelayed(mLoopCharge, longDuration(mMode));
            } else if (nextPrio == PRIO_ALWAYS_ON) {
                mHandler.postDelayed(mLoopAlwaysOn, longDuration(mMode));
            }
        }

        private void sendMusicGain() {
            try {
                if (mAudioManager == null) return;
                int vol = mAudioManager.getStreamVolume(AudioManager.STREAM_MUSIC);
                int max = mAudioManager.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
                if (max <= 0) max = 15;
                int idx = Math.max(0, Math.min(15, (vol * 15) / max));
                if (idx != mLastMusicGain) {
                    mLastMusicGain = idx;
                    writeSysfs("00 0C " + MUSIC_GAIN_HEX[idx] + " 00 00 00");
                }
            } catch (Throwable ignored) {}
        }

        private static String shortModeHex(int m) {
            return (m == MODE_LIVELY) ? "02" : (m == MODE_RHYTHM ? "01" : "04");
        }
        private static String longModeHex(int m) {
            return (m == MODE_LIVELY) ? "02" : (m == MODE_RHYTHM ? "01" : "03");
        }
        private static String musicModeHex(int m) {
            return (m == MODE_LIVELY) ? "00" : (m == MODE_RHYTHM ? "01" : "02");
        }
        private static String colorHex(int c) {
            return (c >= 0 && c <= 5) ? ("0" + c) : "00";
        }
        private static long shortDuration(int m) {
            if (m == MODE_LIVELY) return 10000L;
            if (m == MODE_RHYTHM) return 2200L;
            if (m == MODE_SOLID) return 6000L;
            return 6200L;
        }
        private static long longDuration(int m) {
            if (m == MODE_LIVELY) return 10000L;
            if (m == MODE_RHYTHM) return 2200L;
            return 19000L;
        }

        // ======================== AW22127 CUSTOM SRAM UPLOADER ========================

        private void writeCustomAudioSram(int[] rgb6) {
            File regFile = new File(SYSFS_REG_PRIMARY);
            if (!regFile.exists()) regFile = new File(SYSFS_REG_FALLBACK);
            if (!regFile.exists()) {
                writeSysfs("00 0A " + musicModeHex(mMode) + " 00 00 00");
                return;
            }
            // Exact Light_audio_2.bin 6-LED hardware audio-reactive SRAM (33 bytes)
            byte[] sram = new byte[33];
            byte[] hdr = new byte[] {
                0x00, (byte) 0x80, 0x01, 0x01, 0x23, 0x00, 0x00, 0x01,
                0x06, 0x03, 0x0F, (byte) 0xFF, 0x00, 0x00, 0x00
            };
            System.arraycopy(hdr, 0, sram, 0, hdr.length);
            int p = hdr.length;
            for (int i = 0; i < 6; i++) {
                int rgb = rgb6[i] & 0xFFFFFF;
                sram[p++] = (byte) ((rgb >> 16) & 0xFF);
                sram[p++] = (byte) ((rgb >> 8) & 0xFF);
                sram[p++] = (byte) (rgb & 0xFF);
            }
            int[][] initSeq = new int[][] {
                {0xFF, 0x00}, {0x02, 0x01}, {0x0B, 0x06}, {0x0C, 0x00},
                {0x05, 0x01}, {0x04, 0x01}, {0x09, 0x01}, {0x04, 0x03},
                {0x05, 0x41}, {0xFF, 0x00}, {0xFF, 0x00}, {0xFF, 0x00},
                {0xFF, 0x00}, {0x0C, 0x01}, {0x05, 0x01}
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
                Log.w(TAG, "writeCustomAudioSram err: " + t.getMessage());
            }
        }

        private void writeCustomSram(int mode, int[] rgb6, boolean continuous) {
            File regFile = new File(SYSFS_REG_PRIMARY);
            if (!regFile.exists()) regFile = new File(SYSFS_REG_FALLBACK);
            if (!regFile.exists()) {
                Log.w(TAG, "AW22127 reg node missing; falling back to tran_led_cmd");
                writeSysfs("00 " + shortModeHex(mode) + " 00 00 00 00");
                return;
            }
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
                Log.w(TAG, "writeCustomSram err: " + t.getMessage());
            }
        }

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
                framesPerLed = 2;
            }

            int totalLen = 13 + 6 * 9 + 6 * (1 + framesPerLed * 7);
            byte[] s = new byte[totalLen];
            int p = 0;
            s[p++] = 0x00; s[p++] = (byte) 0x80; s[p++] = 0x01; s[p++] = 0x01;
            s[p++] = 0x07; s[p++] = 0x00; s[p++] = 0x00; s[p++] = 0x01;
            s[p++] = 0x06;
            s[p++] = 0x00; s[p++] = 0x00; s[p++] = 0x00; s[p++] = 0x00;

            for (int g = 0; g < 6; g++) {
                s[p++] = (byte) loops;
                s[p++] = 0x01;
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

        private static void writeRegPair(File regFile, int reg, int val) throws Exception {
            String s = String.format("%02x %02x", reg & 0xFF, val & 0xFF);
            try (FileOutputStream fos = new FileOutputStream(regFile)) {
                fos.write(s.getBytes(StandardCharsets.US_ASCII));
            }
        }

        private static int[] presetPalette(int color) {
            switch (color) {
                case 1: return fill6(0xB00807);
                case 2: return fill6(0xD04000);
                case 3: return fill6(0x00FE40);
                case 4: return fill6(0x0047FE);
                case 5: return fill6(0x6000FF);
                default: return new int[] { 0xFF2020, 0x6000FB, 0x0000A0, 0x00A000, 0xFF1800, 0x0080FF };
            }
        }

        private static int[] fill6(int rgb) {
            return new int[] { rgb, rgb, rgb, rgb, rgb, rgb };
        }

        private static int[] parseLeds6(String raw) {
            int[] out = new int[] { 0xFF0080, 0x00FFFF, 0x40FF00, 0xFFB000, 0x8000FF, 0x0080FF };
            if (raw == null) return out;
            String[] parts = raw.split(",");
            for (int i = 0; i < 6 && i < parts.length; i++) {
                try {
                    out[i] = Integer.parseInt(parts[i].trim().replace("#", ""), 16) & 0xFFFFFF;
                } catch (Throwable ignored) {}
            }
            return out;
        }

        private void writeSysfs(String cmd) {
            File f = new File(SYSFS_CMD_PRIMARY);
            if (!f.exists()) f = new File(SYSFS_CMD_FALLBACK);
            if (!f.exists()) return;
            try (FileOutputStream fos = new FileOutputStream(f)) {
                fos.write(cmd.getBytes(StandardCharsets.US_ASCII));
                fos.flush();
            } catch (Throwable t) {
                Log.w(TAG, "writeSysfs(" + cmd + ") err: " + t.getMessage());
            }
        }

        private int getSecInt(String key, int def) {
            try { return Settings.Secure.getInt(mCr, key, def); } catch (Throwable t) { return def; }
        }
        private long getSecLong(String key, long def) {
            try { return Settings.Secure.getLong(mCr, key, def); } catch (Throwable t) { return def; }
        }
        private String getSecStr(String key, String def) {
            try {
                String v = Settings.Secure.getString(mCr, key);
                return (v != null) ? v : def;
            } catch (Throwable t) {
                return def;
            }
        }
    }
}
