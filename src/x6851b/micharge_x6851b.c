/*
 * vendor.xiaomi.hardware.micharge-service (native ARM64 C AIDL V2 daemon)
 * Infinix Note 40 Pro+ 5G (Infinix-X6851B, MT6855) — HyperOS 3
 *
 * Registers vendor.xiaomi.hardware.micharge.IMiCharge/default
 * (V2, hash f8886a701012d522ea9977256f52b3c47596963d) and bridges HyperOS 3
 * Battery / SecurityCenter / SystemUI directly to X6851B hardware sysfs nodes:
 *   - 100W Wired All-Round FastCharge 2.0 + 20W Wireless MagCharge (TX 14, 23, 25, 26)
 *   - Real MT5728 Reverse Wireless Charging (TX 30, 32, 35 "wlsreverse", 37, 49)
 *       -> /sys/wireless/wireless/Rx/{reverse_charger,rxdetect}
 *   - Real Hardware Bypass Charging / Cool Mode / Side-Road Charge (TX 15, 41, 43)
 *       -> /sys/devices/platform/charger/bypass_charger
 *   - Real 80% Charge Limit / Input Suspend / Smart Charging (TX 17, 19, 42, 43, 44)
 *       -> /sys/devices/platform/charger/tran_aichg_disable_charger
 *   - Wired Charging Speed Mode (Top Speed 100W vs Standard) (TX 16, 43 "fast_charge_mode")
 *       -> /sys/devices/platform/charger/chgspeed_ctl ("1:3" vs "1:2")
 *   - Real Battery Health SOH & Cycle Count (TX 1..11, 33)
 *       -> /sys/devices/platform/charger/battery_health_percent
 *       -> /sys/class/power_supply/battery/cycle_count
 *
 * Links strictly against libc.so + libdl.so (loads libbinder_ndk.so & liblog.so via dlopen).
 */

#include <ctype.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define TAG "X6851BMiCharge"
#define ANDROID_LOG_DEBUG 3
#define ANDROID_LOG_INFO  4
#define ANDROID_LOG_WARN  5
#define ANDROID_LOG_ERROR 6

typedef struct AIBinder AIBinder;
typedef struct AIBinder_Class AIBinder_Class;
typedef struct AParcel AParcel;
typedef struct AStatus AStatus;
typedef int32_t binder_status_t;
typedef uint32_t transaction_code_t;
typedef bool (*AParcel_stringAllocator)(void *stringData, int32_t length, char **buffer);
typedef void *(*AIBinder_Class_onCreate)(void *args);
typedef void (*AIBinder_Class_onDestroy)(void *userData);
typedef binder_status_t (*AIBinder_Class_onTransact)(
    AIBinder *binder, transaction_code_t code, const AParcel *in, AParcel *out);

#define STATUS_OK 0
#define TXN_GET_INTERFACE_VERSION 0x00ffffffu
#define TXN_GET_INTERFACE_HASH    0x00fffffeu

static const char *const kServiceInstance   = "vendor.xiaomi.hardware.micharge.IMiCharge/default";
static const char *const kServiceDescriptor = "vendor.xiaomi.hardware.micharge.IMiCharge";
static const char *const kInterfaceHash     = "f8886a701012d522ea9977256f52b3c47596963d";
static const int32_t     kInterfaceVersion  = 2;

/* libbinder_ndk & liblog dynamic symbols */
static int (*p_log_print)(int prio, const char *tag, const char *fmt, ...);
static AIBinder_Class *(*p_AIBinder_Class_define)(
    const char *, AIBinder_Class_onCreate, AIBinder_Class_onDestroy, AIBinder_Class_onTransact);
static AIBinder *(*p_AIBinder_new)(const AIBinder_Class *, void *);
static binder_status_t (*p_AParcel_readInt32)(const AParcel *, int32_t *);
static binder_status_t (*p_AParcel_readBool)(const AParcel *, bool *);
static binder_status_t (*p_AParcel_readString)(const AParcel *, void *, AParcel_stringAllocator);
static binder_status_t (*p_AParcel_writeInt32)(AParcel *, int32_t);
static binder_status_t (*p_AParcel_writeString)(AParcel *, const char *, int32_t);
static binder_status_t (*p_AParcel_writeStatusHeader)(AParcel *, const AStatus *);
static AStatus *(*p_AStatus_newOk)(void);
static void (*p_AStatus_delete)(AStatus *);
static binder_status_t (*p_AServiceManager_addService)(AIBinder *, const char *);
static void (*p_ABinderProcess_startThreadPool)(void);
static void (*p_ABinderProcess_joinThreadPool)(void);
static bool (*p_ABinderProcess_setThreadPoolMaxThreadCount)(uint32_t);
static int (*p_property_get)(const char *name, char *value);

#define LOGD(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_DEBUG, TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGI(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_INFO,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGW(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_WARN,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGE(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_ERROR, TAG, fmt, ##__VA_ARGS__); } while (0)

/* Cached writable state for toggles that don't have dedicated readback */
static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static int g_fast_charge_mode = 1;       /* 1 = Top Speed (100W / 1:3), 0 = Standard (1:2) */
static int g_bypass_active    = 0;       /* Cached bypass state (driver show_bypass_charger can report 0 on SDP) */
static int g_night_charging   = 0;
static char g_smart_chg_val[32] = "0";
static char g_sb_state[32]      = "0";
static char g_bt_state[32]      = "0";

/* ---------- Sysfs & property helpers ---------- */

static int read_sysfs_str(const char *path, char *buf, size_t sz) {
    if (!buf || sz == 0) return -1;
    buf[0] = '\0';
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    ssize_t n = read(fd, buf, sz - 1);
    close(fd);
    if (n < 0) {
        buf[0] = '\0';
        return -1;
    }
    buf[n] = '\0';
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r' || buf[n - 1] == ' ' || buf[n - 1] == '\t')) {
        buf[--n] = '\0';
    }
    return (int)n;
}

static int read_sysfs_int(const char *path, int fallback) {
    char buf[64];
    if (read_sysfs_str(path, buf, sizeof(buf)) <= 0) return fallback;
    char *end = NULL;
    long v = strtol(buf, &end, 0);
    if (end == buf) return fallback;
    return (int)v;
}

static int write_sysfs_str(const char *path, const char *val) {
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0) {
        LOGW("write_sysfs_str(%s, %s) open failed: errno=%d", path, val, errno);
        return -1;
    }
    size_t len = strlen(val);
    ssize_t n = write(fd, val, len);
    int err = errno;
    close(fd);
    if (n < 0) {
        LOGW("write_sysfs_str(%s, %s) write failed: errno=%d", path, val, err);
        return -1;
    }
    return 0;
}

static int get_prop_int(const char *name, int fallback) {
    char buf[128] = {0};
    if (!p_property_get || p_property_get(name, buf) <= 0) return fallback;
    char *end = NULL;
    long v = strtol(buf, &end, 0);
    return (end == buf) ? fallback : (int)v;
}

static bool contains_ci(const char *hay, const char *needle) {
    if (!hay || !needle || !*needle) return false;
    size_t nlen = strlen(needle);
    for (const char *p = hay; *p; p++) {
        size_t i = 0;
        while (i < nlen && p[i] && tolower((unsigned char)p[i]) == tolower((unsigned char)needle[i])) {
            i++;
        }
        if (i == nlen) return true;
    }
    return false;
}

/* ---------- X6851B Hardware Charging Classification ---------- */

typedef struct {
    int online_wired;
    int online_wireless;
    int quick_charge_type;   /* 0=normal, 1=fast, 2=wireless/super, 3=turbo, 4=100W MAX */
    int power_max_watt;      /* 0, 10, 20 (wireless), 100 (wired 100W MAX) */
    int soc_decimal;         /* 0..99 */
    int soc_decimal_rate;    /* 10 */
} ChargeSnapshot;

static void sample_charge_state(ChargeSnapshot *s) {
    memset(s, 0, sizeof(*s));

    int wls_online = read_sysfs_int("/sys/class/power_supply/wireless/online", 0);
    int chg_online = read_sysfs_int("/sys/class/power_supply/charger/online", 0);
    int mst_online = read_sysfs_int("/sys/class/power_supply/mtk-master-charger/online", 0);
    char bat_status[32] = {0};
    read_sysfs_str("/sys/class/power_supply/battery/status", bat_status, sizeof(bat_status));
    bool is_charging = (strcmp(bat_status, "Charging") == 0 || strcmp(bat_status, "Full") == 0);

    s->online_wireless = (wls_online > 0) ? 1 : 0;
    s->online_wired    = (!s->online_wireless && (chg_online > 0 || mst_online > 0 || is_charging)) ? 1 : 0;

    int cfg_watt = get_prop_int("persist.sys.charge_wattage", 100);
    if (cfg_watt <= 0) cfg_watt = 100;

    if (s->online_wireless) {
        /* 20W MagCharge wireless pad active */
        s->power_max_watt    = 20;
        s->quick_charge_type = 2;
    } else if (s->online_wired) {
        int pe        = read_sysfs_int("/sys/devices/platform/charger/Pump_Express", 0);
        int adp_cap   = read_sysfs_int("/sys/devices/platform/charger/adapter_capacity", 0);
        int vbus_mv   = read_sysfs_int("/sys/devices/platform/charger/ADC_Charger_Voltage", 5000);
        int ibus_ma   = read_sysfs_int("/sys/devices/platform/charger/ADC_Charging_Current", 0);
        char chg_mode[64] = {0};
        char usb_type[64] = {0};
        read_sysfs_str("/sys/devices/platform/charger/Charging_mode", chg_mode, sizeof(chg_mode));
        read_sysfs_str("/sys/class/power_supply/charger/usb_type", usb_type, sizeof(usb_type));

        bool is_sdp = (contains_ci(usb_type, "[SDP]") || strcmp(usb_type, "SDP") == 0);
        bool is_super = (pe > 0) || (adp_cap >= 33) || (vbus_mv >= 8500) ||
                        contains_ci(chg_mode, "hyper") || contains_ci(chg_mode, "flash") ||
                        contains_ci(chg_mode, "pps");
        bool is_fast  = is_super || (adp_cap >= 15) || (vbus_mv >= 7000) ||
                        (!is_sdp && ibus_ma >= 1500) ||
                        contains_ci(chg_mode, "fast") || contains_ci(chg_mode, "pd") ||
                        contains_ci(chg_mode, "pe");

        if (is_super) {
            s->power_max_watt    = cfg_watt;   /* 100W MAX */
            s->quick_charge_type = 4;
        } else if (is_fast) {
            s->power_max_watt    = (adp_cap > 0) ? adp_cap : cfg_watt;
            s->quick_charge_type = (s->power_max_watt >= 45) ? 4 : 2;
        } else {
            s->power_max_watt    = 0;
            s->quick_charge_type = 0;
        }
    }

    int dec = read_sysfs_int("/sys/devices/platform/charger/charge_decimal_level", 0);
    if (dec < 0) dec = 0;
    if (dec > 99) dec = dec % 100;
    s->soc_decimal      = dec;
    s->soc_decimal_rate = (s->quick_charge_type >= 2) ? 10 : 0;
}

/* ---------- Parcel helpers ---------- */

typedef struct {
    char *buf;
    size_t cap;
} StrBuf;

static bool str_alloc_cb(void *data, int32_t length, char **out_buf) {
    StrBuf *sb = (StrBuf *)data;
    if (length < 0) {
        *out_buf = NULL;
        return true;
    }
    if ((size_t)length >= sb->cap) {
        char *nb = (char *)malloc((size_t)length + 1);
        if (!nb) return false;
        sb->buf = nb;
        sb->cap = (size_t)length + 1;
    }
    *out_buf = sb->buf;
    return true;
}

static bool read_parcel_string(const AParcel *in, char *out, size_t out_sz) {
    if (!out || out_sz == 0) return false;
    out[0] = '\0';
    if (!p_AParcel_readString) return false;
    char stack_buf[256];
    StrBuf sb = { stack_buf, sizeof(stack_buf) };
    binder_status_t st = p_AParcel_readString(in, &sb, str_alloc_cb);
    if (st == STATUS_OK && sb.buf) {
        strncpy(out, sb.buf, out_sz - 1);
        out[out_sz - 1] = '\0';
    }
    if (sb.buf && sb.buf != stack_buf) free(sb.buf);
    return st == STATUS_OK;
}

static binder_status_t write_ok_string(AParcel *out, const char *s) {
    if (!s) s = "";
    AStatus *ok = p_AStatus_newOk();
    binder_status_t st = p_AParcel_writeStatusHeader(out, ok);
    p_AStatus_delete(ok);
    if (st != STATUS_OK) return st;
    return p_AParcel_writeString(out, s, (int32_t)strlen(s));
}

static binder_status_t write_ok_int32(AParcel *out, int32_t v) {
    AStatus *ok = p_AStatus_newOk();
    binder_status_t st = p_AParcel_writeStatusHeader(out, ok);
    p_AStatus_delete(ok);
    if (st != STATUS_OK) return st;
    return p_AParcel_writeInt32(out, v);
}

/* ---------- Core path & smart_chg handlers ---------- */

static int apply_bypass_charger(bool enable) {
    const char *v = enable ? "1" : "0";
    pthread_mutex_lock(&g_lock);
    g_bypass_active = enable ? 1 : 0;
    pthread_mutex_unlock(&g_lock);
    LOGI("Bypass charging -> %s", v);
    return write_sysfs_str("/sys/devices/platform/charger/bypass_charger", v);
}

static int apply_input_suspend(bool suspend) {
    const char *v = suspend ? "1" : "0";
    LOGI("Input suspend (tran_aichg_disable_charger) -> %s", v);
    return write_sysfs_str("/sys/devices/platform/charger/tran_aichg_disable_charger", v);
}

static int apply_reverse_wireless(bool enable) {
    const char *v = enable ? "1" : "0";
    LOGI("Reverse wireless charging (/sys/wireless/wireless/Rx/reverse_charger) -> %s", v);
    return write_sysfs_str("/sys/wireless/wireless/Rx/reverse_charger", v);
}

static int apply_fast_charge_mode(bool top_speed) {
    pthread_mutex_lock(&g_lock);
    g_fast_charge_mode = top_speed ? 1 : 0;
    pthread_mutex_unlock(&g_lock);
    /* chgspeed_ctl: "1:3" = Hyper 100W, "1:2" = Smart/Standard */
    const char *ctl = top_speed ? "1:3" : "1:2";
    LOGI("Fast charge mode -> %s (chgspeed_ctl=%s)", top_speed ? "top_speed" : "standard", ctl);
    return write_sysfs_str("/sys/devices/platform/charger/chgspeed_ctl", ctl);
}

static void handle_set_path(const char *key, const char *val) {
    LOGI("setMiChargePath(key=%s, val=%s)", key, val);

    if (strcmp(key, "wlsreverse") == 0 || strcmp(key, "reverse_chg_mode") == 0) {
        int en = (val[0] == '1' || strcasecmp(val, "true") == 0 || strcasecmp(val, "on") == 0);
        apply_reverse_wireless(en != 0);
        return;
    }

    if (strcmp(key, "bypass_charger") == 0 || strcmp(key, "side_road_charge") == 0 ||
        strcmp(key, "cool_mode") == 0) {
        int en = (val[0] == '1' || strcasecmp(val, "true") == 0 || strcasecmp(val, "on") == 0);
        apply_bypass_charger(en != 0);
        return;
    }

    if (strcmp(key, "input_suspend") == 0) {
        int en = (val[0] == '1' || strcasecmp(val, "true") == 0);
        apply_input_suspend(en != 0);
        return;
    }

    if (strcmp(key, "fast_charge_mode") == 0 || strcmp(key, "charge_speed") == 0) {
        int en = (val[0] == '1' || strcasecmp(val, "true") == 0);
        apply_fast_charge_mode(en != 0);
        return;
    }

    if (strcmp(key, "night_charging") == 0) {
        int en = (val[0] == '1' || strcasecmp(val, "true") == 0);
        pthread_mutex_lock(&g_lock);
        g_night_charging = en;
        pthread_mutex_unlock(&g_lock);
        write_sysfs_str("/sys/devices/platform/odm/odm:smart_charging/smart_charging", en ? "1" : "0");
        return;
    }

    if (strcmp(key, "smart_chg") == 0) {
        /*
         * Xiaomi smart_chg bitmask:
         *   0x00 = clear / normal charging
         *   0x10 = intelligent charging armed (do NOT stop charging yet!)
         *   bit 0 (0x01) = stop charging (80% protection / night hold)
         *   bit 1 (0x02) = side-road bypass charging active
         */
        pthread_mutex_lock(&g_lock);
        strncpy(g_smart_chg_val, val, sizeof(g_smart_chg_val) - 1);
        g_smart_chg_val[sizeof(g_smart_chg_val) - 1] = '\0';
        pthread_mutex_unlock(&g_lock);

        long flags = strtol(val, NULL, 0);
        bool stop_chg = (flags & 0x01) != 0;
        bool bypass   = (flags & 0x02) != 0;
        apply_bypass_charger(bypass);
        apply_input_suspend(stop_chg);
        return;
    }
}

static void handle_get_path(const char *key, char *out, size_t out_sz) {
    out[0] = '\0';
    if (strcmp(key, "wlsreverse") == 0 || strcmp(key, "reverse_chg_mode") == 0) {
        int v = read_sysfs_int("/sys/wireless/wireless/Rx/reverse_charger", 0);
        snprintf(out, out_sz, "%d", v ? 1 : 0);
    } else if (strcmp(key, "bypass_charger") == 0 || strcmp(key, "side_road_charge") == 0 ||
               strcmp(key, "cool_mode") == 0) {
        int v = read_sysfs_int("/sys/devices/platform/charger/bypass_charger", 0);
        pthread_mutex_lock(&g_lock);
        if (g_bypass_active) v = 1;
        pthread_mutex_unlock(&g_lock);
        snprintf(out, out_sz, "%d", v ? 1 : 0);
    } else if (strcmp(key, "input_suspend") == 0) {
        int v = read_sysfs_int("/sys/devices/platform/charger/tran_aichg_disable_charger", 0);
        snprintf(out, out_sz, "%d", v ? 1 : 0);
    } else if (strcmp(key, "fast_charge_mode") == 0) {
        pthread_mutex_lock(&g_lock);
        int v = g_fast_charge_mode;
        pthread_mutex_unlock(&g_lock);
        snprintf(out, out_sz, "%d", v);
    } else if (strcmp(key, "smart_chg") == 0) {
        pthread_mutex_lock(&g_lock);
        strncpy(out, g_smart_chg_val, out_sz - 1);
        out[out_sz - 1] = '\0';
        pthread_mutex_unlock(&g_lock);
    } else if (strcmp(key, "night_charging") == 0) {
        pthread_mutex_lock(&g_lock);
        int v = g_night_charging;
        pthread_mutex_unlock(&g_lock);
        snprintf(out, out_sz, "%d", v);
    } else if (strcmp(key, "soh") == 0 || strcmp(key, "battery_health") == 0) {
        int v = read_sysfs_int("/sys/devices/platform/charger/battery_health_percent", 100);
        snprintf(out, out_sz, "%d", v);
    } else if (strcmp(key, "cycle_count") == 0) {
        int v = read_sysfs_int("/sys/class/power_supply/battery/cycle_count", -1);
        if (v < 0) v = read_sysfs_int("/sys/devices/platform/charger/tran_battery_cycle", 0);
        snprintf(out, out_sz, "%d", v);
    } else if (strcmp(key, "manufacturing_date") == 0) {
        char buf[32] = {0};
        if (read_sysfs_str("/sys/devices/platform/charger/bat_mac_date", buf, sizeof(buf)) > 0 &&
            strcmp(buf, "ERR") != 0 && strcmp(buf, "0") != 0) {
            strncpy(out, buf, out_sz - 1);
            out[out_sz - 1] = '\0';
        }
    } else if (strcmp(key, "first_usage_date") == 0) {
        char buf[32] = {0};
        if (read_sysfs_str("/sys/devices/platform/charger/phone_active_date", buf, sizeof(buf)) > 0 &&
            strcmp(buf, "ERR") != 0 && strcmp(buf, "0") != 0) {
            strncpy(out, buf, out_sz - 1);
            out[out_sz - 1] = '\0';
        }
    } else if (strcmp(key, "mtbf_current") == 0 || strcmp(key, "thermal_level") == 0) {
        strncpy(out, "0", out_sz - 1);
    } else if (strcmp(key, "rust_detect") == 0 || strcmp(key, "moisture_detected") == 0) {
        int v = read_sysfs_int("/sys/devices/platform/charger/Rust_detect", 0);
        snprintf(out, out_sz, "%d", v ? 1 : 0);
    }
}

/* ---------- AIDL V2 onTransact (TX 1..56) ---------- */

static void *on_create(void *args) { return args; }
static void on_destroy(void *userData) { (void)userData; }

static binder_status_t on_transact(
    AIBinder *binder, transaction_code_t code, const AParcel *in, AParcel *out)
{
    (void)binder;
    char buf[128] = {0};
    char kbuf[128] = {0};
    char vbuf[128] = {0};

    if (code == TXN_GET_INTERFACE_VERSION) {
        return write_ok_int32(out, kInterfaceVersion);
    }
    if (code == TXN_GET_INTERFACE_HASH) {
        return write_ok_string(out, kInterfaceHash);
    }

    switch (code) {
    /* --- Getters returning String (TX 1..32) --- */
    case 1: /* getBatteryAuthentic */
        return write_ok_string(out, "1");

    case 2: /* getBatteryCapacity */
        snprintf(buf, sizeof(buf), "%d", read_sysfs_int("/sys/class/power_supply/battery/capacity", 50));
        return write_ok_string(out, buf);

    case 3: /* getBatteryChargeFull */
        snprintf(buf, sizeof(buf), "%d", read_sysfs_int("/sys/class/power_supply/battery/charge_full", 4600000));
        return write_ok_string(out, buf);

    case 4: { /* getBatteryChargeType */
        ChargeSnapshot s;
        sample_charge_state(&s);
        if (s.online_wireless) return write_ok_string(out, "Wireless");
        if (s.quick_charge_type >= 2) return write_ok_string(out, "Fast");
        return write_ok_string(out, "Normal");
    }

    case 5: { /* getBatteryCycleCount */
        int cyc = read_sysfs_int("/sys/class/power_supply/battery/cycle_count", -1);
        if (cyc < 0) cyc = read_sysfs_int("/sys/devices/platform/charger/tran_battery_cycle", 0);
        snprintf(buf, sizeof(buf), "%d", cyc);
        return write_ok_string(out, buf);
    }

    case 6: /* getBatteryIbat (uA) */
        snprintf(buf, sizeof(buf), "%d", read_sysfs_int("/sys/class/power_supply/battery/current_now", 0));
        return write_ok_string(out, buf);

    case 7: /* getBatteryResistance */
        return write_ok_string(out, "0");

    case 8: { /* getBatterySoh (%) */
        int soh = read_sysfs_int("/sys/devices/platform/charger/battery_health_percent", 100);
        if (soh <= 0 || soh > 100) soh = 100;
        snprintf(buf, sizeof(buf), "%d", soh);
        return write_ok_string(out, buf);
    }

    case 9: /* getBatteryTbat (0.1C) */
        snprintf(buf, sizeof(buf), "%d", read_sysfs_int("/sys/class/power_supply/battery/temp", 250));
        return write_ok_string(out, buf);

    case 10: /* getBatteryThermalLevel */
        return write_ok_string(out, "0");

    case 11: /* getBatteryVbat (uV) */
        snprintf(buf, sizeof(buf), "%d", read_sysfs_int("/sys/class/power_supply/battery/voltage_now", 3900000));
        return write_ok_string(out, buf);

    case 12: /* getBtTransferStartState */
        pthread_mutex_lock(&g_lock);
        strncpy(buf, g_bt_state, sizeof(buf) - 1);
        pthread_mutex_unlock(&g_lock);
        return write_ok_string(out, buf);

    case 13: /* getCarChargingType */
        return write_ok_string(out, "0");

    case 14: { /* getChargingPowerMax (W: 100 wired fast, 20 wireless MagCharge, 0 normal USB) */
        ChargeSnapshot s;
        sample_charge_state(&s);
        snprintf(buf, sizeof(buf), "%d", s.power_max_watt);
        return write_ok_string(out, buf);
    }

    case 15: { /* getCoolModeState (bypass charging) */
        int v = read_sysfs_int("/sys/devices/platform/charger/bypass_charger", 0);
        pthread_mutex_lock(&g_lock);
        if (g_bypass_active) v = 1;
        pthread_mutex_unlock(&g_lock);
        snprintf(buf, sizeof(buf), "%d", v ? 1 : 0);
        return write_ok_string(out, buf);
    }

    case 16: /* getFastChargeModeStatus */
        pthread_mutex_lock(&g_lock);
        snprintf(buf, sizeof(buf), "%d", g_fast_charge_mode);
        pthread_mutex_unlock(&g_lock);
        return write_ok_string(out, buf);

    case 17: /* getInputSuspendState */
        snprintf(buf, sizeof(buf), "%d", read_sysfs_int("/sys/devices/platform/charger/tran_aichg_disable_charger", 0) ? 1 : 0);
        return write_ok_string(out, buf);

    case 18: /* getMiChargePath(String key) */
        read_parcel_string(in, kbuf, sizeof(kbuf));
        handle_get_path(kbuf, buf, sizeof(buf));
        return write_ok_string(out, buf);

    case 19: /* getNightChargingState */
        pthread_mutex_lock(&g_lock);
        snprintf(buf, sizeof(buf), "%d", g_night_charging);
        pthread_mutex_unlock(&g_lock);
        return write_ok_string(out, buf);

    case 20: /* getPSValue(String psy, String prop) */
        read_parcel_string(in, kbuf, sizeof(kbuf));
        read_parcel_string(in, vbuf, sizeof(vbuf));
        if (kbuf[0] && vbuf[0]) {
            char ppath[256];
            snprintf(ppath, sizeof(ppath), "/sys/class/power_supply/%s/%s", kbuf, vbuf);
            read_sysfs_str(ppath, buf, sizeof(buf));
        }
        return write_ok_string(out, buf);

    case 21: { /* getPdApdoMax */
        ChargeSnapshot s;
        sample_charge_state(&s);
        snprintf(buf, sizeof(buf), "%d", s.power_max_watt);
        return write_ok_string(out, buf);
    }

    case 22: { /* getPdAuthentication */
        ChargeSnapshot s;
        sample_charge_state(&s);
        return write_ok_string(out, (s.quick_charge_type >= 2) ? "1" : "0");
    }

    case 23: { /* getQuickChargeType */
        ChargeSnapshot s;
        sample_charge_state(&s);
        snprintf(buf, sizeof(buf), "%d", s.quick_charge_type);
        return write_ok_string(out, buf);
    }

    case 24: /* getSBState */
        pthread_mutex_lock(&g_lock);
        strncpy(buf, g_sb_state, sizeof(buf) - 1);
        pthread_mutex_unlock(&g_lock);
        return write_ok_string(out, buf);

    case 25: { /* getSocDecimal */
        ChargeSnapshot s;
        sample_charge_state(&s);
        snprintf(buf, sizeof(buf), "%d", s.soc_decimal);
        return write_ok_string(out, buf);
    }

    case 26: { /* getSocDecimalRate */
        ChargeSnapshot s;
        sample_charge_state(&s);
        snprintf(buf, sizeof(buf), "%d", s.soc_decimal_rate);
        return write_ok_string(out, buf);
    }

    case 27: { /* getTxAdapter */
        int wls = read_sysfs_int("/sys/class/power_supply/wireless/online", 0);
        return write_ok_string(out, wls > 0 ? "5" : "0");
    }

    case 28: /* getUsbCurrent (mA) */
        snprintf(buf, sizeof(buf), "%d", read_sysfs_int("/sys/devices/platform/charger/ADC_Charging_Current", 0));
        return write_ok_string(out, buf);

    case 29: /* getUsbVoltage (mV) */
        snprintf(buf, sizeof(buf), "%d", read_sysfs_int("/sys/devices/platform/charger/ADC_Charger_Voltage", 5000));
        return write_ok_string(out, buf);

    case 30: { /* getWirelessReverseState: 0=off, 1=on */
        int en = read_sysfs_int("/sys/wireless/wireless/Rx/reverse_charger", 0);
        snprintf(buf, sizeof(buf), "%d", en ? 1 : 0);
        return write_ok_string(out, buf);
    }

    case 31: /* getWirelessFwStatus */
        return write_ok_string(out, "0");

    case 32: { /* getWirelessReverseChargeStatus: 0=idle/off, 1=ready/waiting, 2=transmitting */
        int en = read_sysfs_int("/sys/wireless/wireless/Rx/reverse_charger", 0);
        int rx = read_sysfs_int("/sys/wireless/wireless/Rx/rxdetect", 0);
        int st = en ? (rx ? 2 : 1) : 0;
        snprintf(buf, sizeof(buf), "%d", st);
        return write_ok_string(out, buf);
    }

    /* --- Capability queries returning int32/bool (TX 33..38) --- */
    case 33: /* isBatteryLifeFunctionSupported */
        return write_ok_int32(out, 1);

    case 34: /* isDPConnected */
        return write_ok_int32(out, 0);

    case 35: { /* isFunctionSupported(String fn) */
        read_parcel_string(in, kbuf, sizeof(kbuf));
        int sup = 1;
        if (strcmp(kbuf, "wls_fw_update") == 0 || strcmp(kbuf, "car_charge") == 0) {
            sup = 0;
        }
        /* Explicitly support: wlsreverse, side_road_charge, smart_chg, fast_charge_mode,
           night_charging, battery_health, input_suspend, cool_mode, wireless */
        return write_ok_int32(out, sup);
    }

    case 36: /* isUSB32 */
        return write_ok_int32(out, 0);

    case 37: /* isWirelessReverseSupported -> REAL MT5728 hardware on X6851B! */
        return write_ok_int32(out, access("/sys/wireless/wireless/Rx/reverse_charger", F_OK) == 0 ? 1 : 0);

    case 38: /* isWiressFwUpdateSupported */
        return write_ok_int32(out, 0);

    /* --- Setters returning int32 status (0 = STATUS_SUCCESS) (TX 39..50) --- */
    case 39: /* setBtState(String) */
    case 40: /* setBtTransferStartState(String) */
        read_parcel_string(in, vbuf, sizeof(vbuf));
        pthread_mutex_lock(&g_lock);
        strncpy(g_bt_state, vbuf, sizeof(g_bt_state) - 1);
        pthread_mutex_unlock(&g_lock);
        return write_ok_int32(out, 0);

    case 41: { /* setCoolModeState(String) -> bypass charging */
        read_parcel_string(in, vbuf, sizeof(vbuf));
        int en = (vbuf[0] == '1' || strcasecmp(vbuf, "true") == 0);
        int rc = apply_bypass_charger(en != 0);
        return write_ok_int32(out, rc == 0 ? 0 : -1);
    }

    case 42: { /* setInputSuspendState(String) -> 80% / charge suspend */
        read_parcel_string(in, vbuf, sizeof(vbuf));
        int en = (vbuf[0] == '1' || strcasecmp(vbuf, "true") == 0);
        int rc = apply_input_suspend(en != 0);
        return write_ok_int32(out, rc == 0 ? 0 : -1);
    }

    case 43: /* setMiChargePath(String key, String val) */
        read_parcel_string(in, kbuf, sizeof(kbuf));
        read_parcel_string(in, vbuf, sizeof(vbuf));
        handle_set_path(kbuf, vbuf);
        return write_ok_int32(out, 0);

    case 44: { /* setNightChargingState(String) */
        read_parcel_string(in, vbuf, sizeof(vbuf));
        int en = (vbuf[0] == '1' || strcasecmp(vbuf, "true") == 0);
        pthread_mutex_lock(&g_lock);
        g_night_charging = en;
        pthread_mutex_unlock(&g_lock);
        write_sysfs_str("/sys/devices/platform/odm/odm:smart_charging/smart_charging", en ? "1" : "0");
        return write_ok_int32(out, 0);
    }

    case 45: /* setRxCr(String) */
        read_parcel_string(in, vbuf, sizeof(vbuf));
        return write_ok_int32(out, 0);

    case 46: /* setSBState(String) */
        read_parcel_string(in, vbuf, sizeof(vbuf));
        pthread_mutex_lock(&g_lock);
        strncpy(g_sb_state, vbuf, sizeof(g_sb_state) - 1);
        pthread_mutex_unlock(&g_lock);
        return write_ok_int32(out, 0);

    case 47: /* setSmCountReset(String) */
    case 48: /* setUpdateWirelessFw(String) */
    case 50: /* setWlsTxSpeed(String) */
        read_parcel_string(in, vbuf, sizeof(vbuf));
        return write_ok_int32(out, 0);

    case 49: { /* setWirelessChargingEnabled(bool en) -> Reverse Wireless TX! */
        bool en = false;
        if (p_AParcel_readBool) {
            if (p_AParcel_readBool(in, &en) != STATUS_OK) {
                int32_t iv = 0;
                if (p_AParcel_readInt32(in, &iv) == STATUS_OK) en = (iv != 0);
            }
        } else {
            int32_t iv = 0;
            if (p_AParcel_readInt32(in, &iv) == STATUS_OK) en = (iv != 0);
        }
        int rc = apply_reverse_wireless(en);
        return write_ok_int32(out, rc == 0 ? 0 : -1);
    }

    /* --- Common info getters/setters (TX 51..56) --- */
    case 51: /* getTypeCCommonInfo(String) */
    case 53: /* getChargeCommonInfo(String) */
    case 55: /* getBatteryCommonInfo(String) */
        read_parcel_string(in, kbuf, sizeof(kbuf));
        handle_get_path(kbuf, buf, sizeof(buf));
        return write_ok_string(out, buf);

    case 52: /* setTypeCCommonInfo(String, String) */
    case 54: /* setChargeCommonInfo(String, String) */
    case 56: /* setBatteryCommonInfo(String, String) */
        read_parcel_string(in, kbuf, sizeof(kbuf));
        read_parcel_string(in, vbuf, sizeof(vbuf));
        handle_set_path(kbuf, vbuf);
        return write_ok_int32(out, 0);

    default:
        LOGD("Unhandled IMiCharge tx=%u", code);
        return write_ok_string(out, "0");
    }
}

/* ---------- Background charge state logger (zero fork/exec -> zero SELinux denials) ---------- */

static void *worker_thread(void *arg) {
    (void)arg;
    int last_qc = -1, last_pw = -1;
    LOGI("X6851B micharge monitor worker started");
    for (;;) {
        ChargeSnapshot s;
        sample_charge_state(&s);
        if (s.quick_charge_type != last_qc || s.power_max_watt != last_pw) {
            LOGI("Charge state changed: qc_type=%d power_max=%dW wls=%d wired=%d",
                 s.quick_charge_type, s.power_max_watt, s.online_wireless, s.online_wired);
            last_qc = s.quick_charge_type;
            last_pw = s.power_max_watt;
        }
        sleep(2);
    }
    return NULL;
}

int main(void) {
    void *h_log = dlopen("liblog.so", RTLD_NOW);
    if (h_log) p_log_print = dlsym(h_log, "__android_log_print");

    void *h_libc = dlopen("libc.so", RTLD_NOW);
    if (h_libc) p_property_get = dlsym(h_libc, "__system_property_get");

    void *h_bnd = dlopen("libbinder_ndk.so", RTLD_NOW);
    if (!h_bnd) {
        LOGE("dlopen(libbinder_ndk.so) failed: %s", dlerror());
        return 1;
    }

    p_AIBinder_Class_define      = dlsym(h_bnd, "AIBinder_Class_define");
    p_AIBinder_new               = dlsym(h_bnd, "AIBinder_new");
    p_AParcel_readInt32          = dlsym(h_bnd, "AParcel_readInt32");
    p_AParcel_readBool           = dlsym(h_bnd, "AParcel_readBool");
    p_AParcel_readString         = dlsym(h_bnd, "AParcel_readString");
    p_AParcel_writeInt32         = dlsym(h_bnd, "AParcel_writeInt32");
    p_AParcel_writeString        = dlsym(h_bnd, "AParcel_writeString");
    p_AParcel_writeStatusHeader  = dlsym(h_bnd, "AParcel_writeStatusHeader");
    p_AStatus_newOk              = dlsym(h_bnd, "AStatus_newOk");
    p_AStatus_delete             = dlsym(h_bnd, "AStatus_delete");
    p_AServiceManager_addService = dlsym(h_bnd, "AServiceManager_addService");
    p_ABinderProcess_startThreadPool = dlsym(h_bnd, "ABinderProcess_startThreadPool");
    p_ABinderProcess_joinThreadPool  = dlsym(h_bnd, "ABinderProcess_joinThreadPool");
    p_ABinderProcess_setThreadPoolMaxThreadCount = dlsym(h_bnd, "ABinderProcess_setThreadPoolMaxThreadCount");

    if (!p_AIBinder_Class_define || !p_AIBinder_new || !p_AServiceManager_addService ||
        !p_AParcel_writeString || !p_AParcel_writeInt32 || !p_AParcel_writeStatusHeader ||
        !p_AStatus_newOk || !p_AStatus_delete || !p_ABinderProcess_joinThreadPool) {
        LOGE("Missing required libbinder_ndk symbols");
        return 2;
    }

    if (p_ABinderProcess_setThreadPoolMaxThreadCount)
        p_ABinderProcess_setThreadPoolMaxThreadCount(4);

    AIBinder_Class *cls = p_AIBinder_Class_define(kServiceDescriptor, on_create, on_destroy, on_transact);
    if (!cls) {
        LOGE("AIBinder_Class_define failed");
        return 3;
    }
    AIBinder *svc = p_AIBinder_new(cls, NULL);
    if (!svc) {
        LOGE("AIBinder_new failed");
        return 4;
    }

    binder_status_t st = p_AServiceManager_addService(svc, kServiceInstance);
    if (st != STATUS_OK) {
        LOGE("AServiceManager_addService(%s) failed: %d", kServiceInstance, st);
        return 5;
    }
    LOGI("Registered %s (native X6851B AIDL V2: 100W/20W + Reverse Wireless + Bypass + SOH/Cycles)", kServiceInstance);

    pthread_t thr;
    if (pthread_create(&thr, NULL, worker_thread, NULL) == 0) {
        pthread_detach(thr);
    }

    if (p_ABinderProcess_startThreadPool) p_ABinderProcess_startThreadPool();
    p_ABinderProcess_joinThreadPool();
    return 0;
}
