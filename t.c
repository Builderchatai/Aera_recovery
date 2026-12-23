/*
 * Copyright (C) 2026 AERA Recovery Project contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Speaker bridge for Xiaomi miatoll (SM7125 "atoll", one TAS2562 amplifier).
 *
 * AERA starts "aera-audio-bridge --browser-audio" next to every plugin that can
 * play sound. Plugins are sandboxed and only see one abstract socket, to which
 * they send fixed 48 kHz stereo S16 PCM. Up to four streams are mixed.
 *
 * The audio DSP is started when the first stream arrives, on its own thread:
 * until it is ready, and whenever it is unusable, streams are consumed in real
 * time and dropped, so that a video or a game never freezes because of sound.
 *
 * The routing follows the ROM (mixer_paths_wcd937x.xml, "deep-buffer-playback"
 * plus "speaker"): MultiMedia1 -> TERT_MI2S_RX, mono, S24_LE, 48 kHz.
 */

#ifndef _GNU_SOURCE
#define _GNU_SOURCE 1 /* struct ucred; Android's build defines it already */
#endif
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include <sound/asound.h>


#include <math.h>
static int mock_xrun_at=-1; static long mock_writes; static double mock_end; static int mock_open_fail;
static int mock_max; static long mock_nonzero;
static double tnow(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
static int mock_ioctl(int fd, unsigned long rq, ...){
  va_list a; va_start(a,rq); void*p=va_arg(a,void*); va_end(a); (void)fd;
  FILE*l=fopen("/tmp/at/r/io.log","a");
  int rc=0;
  if(rq==SNDRV_PCM_IOCTL_HW_PARAMS){fprintf(l,"open\n"); mock_end=0; if(getenv("PCMFAIL")){errno=EINVAL;rc=-1;}}
  else if(rq==SNDRV_PCM_IOCTL_WRITEI_FRAMES){struct snd_xferi*x=p; short*b=x->buf;
    double n=tnow(); if(mock_end && n>mock_end+0.0){fprintf(l,"xrun\n"); mock_end=0; errno=EPIPE; fclose(l); return -1;}
    if(!mock_end) mock_end=n;
    mock_end+=x->frames/48000.0; double w=mock_end-n-0.085; if(w>0) usleep(w*1e6);
    x->result=x->frames; fprintf(l,"w %d %d\n",b[0],b[1]);}
  else if(rq==SNDRV_CTL_IOCTL_ELEM_LIST){struct snd_ctl_elem_list*e=p; const char*n[]={"TERT_MI2S_RX Channels","TERT_MI2S_RX Format","TERT_MI2S_RX SampleRate","TERT_MI2S_RX Audio Mixer MultiMedia1"};
    if(!e->space) e->count=4; else {for(int i=0;i<4;i++) strcpy((char*)e->pids[i].name,n[i]); e->used=4;}}
  else if(rq==SNDRV_CTL_IOCTL_ELEM_INFO){struct snd_ctl_elem_info*e=p; e->access=SNDRV_CTL_ELEM_ACCESS_WRITE; int i=e->value.enumerated.item; const char*n=(char*)e->id.name;
    if(strstr(n,"Mixer")){e->type=SNDRV_CTL_ELEM_TYPE_BOOLEAN;e->count=1;} else {e->type=SNDRV_CTL_ELEM_TYPE_ENUMERATED;
    const char*c[]={"One","Two"},*f[]={"S16_LE","S24_LE"},*r[]={"KHZ_8","KHZ_48"}; const char**t=strstr(n,"Chan")?c:strstr(n,"Form")?f:r; e->value.enumerated.items=2; strcpy(e->value.enumerated.name,t[i&1]);}}
  else if(rq==SNDRV_CTL_IOCTL_ELEM_WRITE){struct snd_ctl_elem_value*e=p; fprintf(l,"ctl %s=%u\n",e->id.name,e->value.enumerated.item[0]);}
  fclose(l); return rc;}
#define ioctl mock_ioctl
#define symlink(a,b) (errno=EEXIST,-1)

/* UIDs of aeraui/features/browser/jail_main.cpp. */
enum { kBrowserUid = 99090, kTelegramUid = 99091, kMediaUid = 1001, kDoomUid = 99094 };

enum {
  kRate = 48000,
  kChannels = 2,
  kBits = 16,
  kFrameBytes = kChannels * kBits / 8,
  kPeriodFrames = 1024,
  kPeriods = 4,
  kPeriodSamples = kPeriodFrames * kChannels,
  kPeriodBytes = kPeriodFrames * kFrameBytes,
  kMaxClients = 4,
  kHandshakeTimeoutMs = 1000,
  kPartialTimeoutMs = 120, /* pad the last incomplete period of a stream */
  kIdleTimeoutMs = 1500,   /* then close the PCM, which powers the amp down */
  kAdspTimeoutMs = 15000,  /* the kernel itself gives the DSP 10 s */
  kCardTimeoutMs = 30000,
  kMaxPcmFailures = 8,
};
static const uint32_t kMagic = 0x41525041U;
static const char kSocketName[] = "aera-browser-audio-v1";
static const char kVolumePath[] = "/tmp/at/r/tmp/aera-audio-volume";
static const char kLogPath[] = "/tmp/at/r/tmp/recovery.log";
/* One failed DSP start is enough: a DSP that crashes is restarted by the kernel
 * over and over. Delete this file to try again without a reboot. */
static const char kAdspDisabledPath[] = "/tmp/at/r/tmp/.aera-adsp-unavailable";
static const char kBootAdspPath[] = "/tmp/at/r/sys/kernel/boot_adsp/boot";
static const char kFirmwareMount[] = "/tmp/at/r/vendor/firmware_mnt";
static const char kFirmwareImage[] = "/tmp/at/r/vendor/firmware_mnt/image";
static const char kFirmwareDir[] = "/tmp/at/r/vendor/firmware";
static const char kFirmwarePath[] = "/tmp/at/r/sys/module/firmware_class/parameters/path";
/* MultiMedia1. Only this front end is routed to the speaker. */
static const char kPcmPath[] = "/tmp/at/r/dev/snd/pcmC0D0p";

static volatile sig_atomic_t g_stop = 0;

static void HandleStop(int sig) {
  (void)sig;
  g_stop = 1;
}

static int64_t NowUs(void) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (int64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}

static int64_t NowMs(void) { return NowUs() / 1000; }

static void LogMsg(const char* level, const char* fmt, ...) {
  char message[512];
  va_list args;
  va_start(args, fmt);
  vsnprintf(message, sizeof(message), fmt, args);
  va_end(args);

  char line[640];
  int length = snprintf(line, sizeof(line), "%s:aera-audio: %s\n", level, message);
  if (length <= 0) return;
  if ((size_t)length >= sizeof(line)) length = (int)sizeof(line) - 1;

  int fd = open(kLogPath, O_WRONLY | O_APPEND | O_CLOEXEC);
  if (fd < 0) return;
  ssize_t ignored = write(fd, line, (size_t)length);
  (void)ignored;
  close(fd);
}

static bool WriteText(const char* path, const char* text) {
  int fd = open(path, O_WRONLY | O_CLOEXEC);
  if (fd < 0) return false;
  size_t length = strlen(text);
  ssize_t written = write(fd, text, length);
  close(fd);
  return written == (ssize_t)length;
}

static bool ReadText(const char* path, char* buffer, size_t size) {
  if (size == 0) return false;
  int fd = open(path, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return false;
  ssize_t count = read(fd, buffer, size - 1);
  close(fd);
  if (count <= 0) return false;
  buffer[count] = '\0';
  return true;
}

static bool AdspIsOnline(void) {
  for (int i = 0; i < 16; ++i) {
    char dir[128];
    snprintf(dir, sizeof(dir), "/tmp/at/r/sys/bus/msm_subsys/devices/subsys%d", i);
    if (access(dir, F_OK) != 0) continue;

    char path[160];
    char name[32];
    snprintf(path, sizeof(path), "%s/name", dir);
    if (!ReadText(path, name, sizeof(name))) continue;
    if (strncmp(name, "adsp", 4) != 0) continue;

    snprintf(path, sizeof(path), "%s/state", dir);
    char state[32];
    if (ReadText(path, state, sizeof(state))) {
      return strncmp(state, "ONLINE", 6) == 0;
    }
  }
  return false;
}

/* Make adsp.mdt and adsp.bNN of the modem partition visible in /vendor/firmware.
 * The kernel has one global firmware path and the Wi-Fi bring-up switches it
 * between these two directories, so the DSP image has to exist in both. */
static bool LinkAdspFirmware(void) {
  char path[PATH_MAX];
  snprintf(path, sizeof(path), "%s/adsp.mdt", kFirmwareImage);
  if (access(path, R_OK) != 0) {
    mkdir(kFirmwareMount, 0755);
    /* Same options as aera-wlan.sh: tftp_server has to be able to read it. */
    if (mount("/dev/block/bootdevice/by-name/modem", kFirmwareMount, "vfat", MS_RDONLY,
              "shortname=lower,uid=1000,gid=1000,dmask=0022,fmask=0133") != 0 &&
        errno != EBUSY) {
      LogMsg("E", "cannot mount the modem partition: %s", strerror(errno));
      return false;
    }
    if (access(path, R_OK) != 0) {
      LogMsg("E", "adsp.mdt is missing in %s", kFirmwareImage);
      return false;
    }
  }

  DIR* image = opendir(kFirmwareImage);
  if (!image) return false;
  mkdir(kFirmwareDir, 0755);
  int count = 0;
  for (struct dirent* entry; (entry = readdir(image)) != NULL;) {
    if (strncmp(entry->d_name, "adsp", 4) != 0) continue;
    char link[PATH_MAX];
    snprintf(path, sizeof(path), "%s/%s", kFirmwareImage, entry->d_name);
    snprintf(link, sizeof(link), "%s/%s", kFirmwareDir, entry->d_name);
    if (symlink(path, link) == 0 || errno == EEXIST) ++count;
  }
  closedir(image);

  char current[256] = "";
  if (!ReadText(kFirmwarePath, current, sizeof(current)) || current[0] == '\n') {
    WriteText(kFirmwarePath, kFirmwareDir);
  }
  LogMsg("I", "%d ADSP firmware files available", count);
  return count > 0;
}

/* Write 1 like init does on Android. The kernel then keeps the DSP powered for
 * the rest of the session; stopping it after each app would remove the sound
 * card and force a new DSP boot every time. */
static bool BootAdsp(void) {
  if (AdspIsOnline()) return true;
  if (!LinkAdspFirmware()) return false;
  if (!WriteText(kBootAdspPath, "1")) {
    LogMsg("E", "cannot write %s: %s", kBootAdspPath, strerror(errno));
    return false;
  }
  const int64_t deadline = NowMs() + kAdspTimeoutMs;
  while (!g_stop && NowMs() < deadline) {
    if (AdspIsOnline()) {
      LogMsg("I", "ADSP online");
      return true;
    }
    usleep(100000);
  }
  if (!g_stop) LogMsg("E", "ADSP did not come online");
  return false;
}

static void MaskSetBit(struct snd_mask* mask, unsigned int bit) {
  if (bit < SNDRV_MASK_MAX) {
    mask->bits[bit / 32U] |= (1U << (bit % 32U));
  }
}

static void HwParamInit(struct snd_pcm_hw_params* p) {
  memset(p, 0, sizeof(*p));
  p->rmask = ~0U;
  p->info = ~0U;
  for (size_t i = 0; i < sizeof(p->masks) / sizeof(p->masks[0]); ++i) {
    memset(p->masks[i].bits, 0xff, sizeof(p->masks[i].bits));
  }
  for (size_t i = 0; i < sizeof(p->intervals) / sizeof(p->intervals[0]); ++i) {
    p->intervals[i].min = 0U;
    p->intervals[i].max = ~0U;
    p->intervals[i].openmin = 0;
    p->intervals[i].openmax = 0;
    p->intervals[i].integer = 0;
    p->intervals[i].empty = 0;
  }
}

static void HwParamSetMask(struct snd_pcm_hw_params* p, int param, unsigned int val) {
  struct snd_mask* m = &p->masks[param - SNDRV_PCM_HW_PARAM_FIRST_MASK];
  memset(m->bits, 0, sizeof(m->bits));
  MaskSetBit(m, val);
}

static void HwParamSetVal(struct snd_pcm_hw_params* p, int param, unsigned int val) {
  struct snd_interval* iv = &p->intervals[param - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL];
  iv->min = val;
  iv->max = val;
  iv->openmin = 0;
  iv->openmax = 0;
  iv->integer = 1;
  iv->empty = 0;
}

static int g_ctl = -1;
static struct snd_ctl_elem_id* g_ids = NULL;
static unsigned int g_id_count = 0;
static unsigned int g_id_used = 0;

static void CloseMixer(void) {
  free(g_ids);
  g_ids = NULL;
  g_id_count = 0;
  g_id_used = 0;
  if (g_ctl >= 0) {
    close(g_ctl);
    g_ctl = -1;
  }
}

static bool LoadMixerIds(void) {
  if (g_ctl >= 0 && g_ids != NULL) return true;
  CloseMixer();

  g_ctl = open("/tmp/at/r/dev/snd/controlC0", O_RDWR | O_CLOEXEC);
  if (g_ctl < 0) {
    LogMsg("E", "cannot open /dev/snd/controlC0: %s", strerror(errno));
    return false;
  }

  struct snd_ctl_elem_list list;
  memset(&list, 0, sizeof(list));
  if (ioctl(g_ctl, SNDRV_CTL_IOCTL_ELEM_LIST, &list) < 0 || list.count == 0 ||
      list.count > 16384) {
    LogMsg("E", "cannot list mixer controls");
    CloseMixer();
    return false;
  }

  g_ids = calloc(list.count, sizeof(*g_ids));
  if (!g_ids) {
    CloseMixer();
    return false;
  }

  list.offset = 0;
  list.space = list.count;
  list.pids = g_ids;
  if (ioctl(g_ctl, SNDRV_CTL_IOCTL_ELEM_LIST, &list) < 0) {
    LogMsg("E", "cannot read mixer control list");
    CloseMixer();
    return false;
  }
  g_id_count = list.count;
  g_id_used = list.used;
  return true;
}

static const struct snd_ctl_elem_id* FindMixerControl(const char* name) {
  if (!LoadMixerIds()) return NULL;
  for (unsigned int i = 0; i < g_id_used; ++i) {
    if (strncmp((const char*)g_ids[i].name, name,
                sizeof(g_ids[i].name)) == 0) {
      return &g_ids[i];
    }
  }
  return NULL;
}

static bool ReadControlInfo(const struct snd_ctl_elem_id* id,
                            struct snd_ctl_elem_info* info) {
  memset(info, 0, sizeof(*info));
  info->id = *id;
  return ioctl(g_ctl, SNDRV_CTL_IOCTL_ELEM_INFO, info) == 0;
}

static bool SetControlBool(const char* name, long value, bool report_missing) {
  const struct snd_ctl_elem_id* id = FindMixerControl(name);
  if (!id) {
    if (report_missing) LogMsg("E", "mixer control missing: %s", name);
    return false;
  }

  struct snd_ctl_elem_info info;
  if (!ReadControlInfo(id, &info)) return false;
  if (!(info.access & SNDRV_CTL_ELEM_ACCESS_WRITE)) {
    if (report_missing) LogMsg("E", "mixer control not writable: %s", name);
    return false;
  }
  if (info.type != SNDRV_CTL_ELEM_TYPE_BOOLEAN &&
      info.type != SNDRV_CTL_ELEM_TYPE_INTEGER) {
    return false;
  }

  struct snd_ctl_elem_value val;
  memset(&val, 0, sizeof(val));
  val.id = *id;
  if (ioctl(g_ctl, SNDRV_CTL_IOCTL_ELEM_READ, &val) < 0) return false;

  unsigned int count = info.count > 0 ? info.count : 1;
  if (count > 128) count = 128;
  long clamped = value;
  if (info.type == SNDRV_CTL_ELEM_TYPE_INTEGER) {
    if (clamped < info.value.integer.min) clamped = info.value.integer.min;
    if (clamped > info.value.integer.max) clamped = info.value.integer.max;
  } else if (clamped) {
    clamped = 1;
  }
  for (unsigned int i = 0; i < count; ++i) {
    val.value.integer.value[i] = clamped;
  }
  if (ioctl(g_ctl, SNDRV_CTL_IOCTL_ELEM_WRITE, &val) < 0) {
    if (report_missing) LogMsg("E", "mixer write failed: %s (%s)", name, strerror(errno));
    return false;
  }
  return true;
}

static bool SetControlEnum(const char* name, const char* item_name,
                           bool report_missing) {
  const struct snd_ctl_elem_id* id = FindMixerControl(name);
  if (!id) {
    if (report_missing) LogMsg("E", "mixer control missing: %s", name);
    return false;
  }

  struct snd_ctl_elem_info info;
  if (!ReadControlInfo(id, &info)) return false;
  if (!(info.access & SNDRV_CTL_ELEM_ACCESS_WRITE) ||
      info.type != SNDRV_CTL_ELEM_TYPE_ENUMERATED) {
    if (report_missing) LogMsg("E", "mixer control not enum: %s", name);
    return false;
  }

  int found = -1;
  unsigned int items = info.value.enumerated.items;
  if (items > 64) items = 64;
  for (unsigned int i = 0; i < items; ++i) {
    /* ReadControlInfo() memsets the whole struct, which used to wipe the
     * item index set below, so every iteration re-read item 0. Only enums
     * whose wanted value happened to be item 0 (Format=S16_LE, Channels=One)
     * worked; SampleRate stayed KHZ_8 and the TAS2562 switches stayed Off,
     * which is why playback then timed out on every PCM write. */
    struct snd_ctl_elem_info query;
    memset(&query, 0, sizeof(query));
    query.id = *id;
    query.value.enumerated.item = i;
    if (ioctl(g_ctl, SNDRV_CTL_IOCTL_ELEM_INFO, &query) < 0) break;
    if (strncmp(query.value.enumerated.name, item_name,
                sizeof(query.value.enumerated.name)) == 0) {
      found = (int)i;
      break;
    }
  }
  if (found < 0) {
    if (report_missing) LogMsg("E", "enum item %s not found in %s", item_name, name);
    return false;
  }

  struct snd_ctl_elem_value val;
  memset(&val, 0, sizeof(val));
  val.id = *id;
  val.value.enumerated.item[0] = (unsigned int)found;
  if (ioctl(g_ctl, SNDRV_CTL_IOCTL_ELEM_WRITE, &val) < 0) {
    if (report_missing) LogMsg("E", "mixer write failed: %s (%s)", name, strerror(errno));
    return false;
  }
  return true;
}

static void DumpDiagnostics(void) {
  char cards[256] = "";
  ReadText("/proc/asound/cards", cards, sizeof(cards));
  cards[strcspn(cards, "\n")] = '\0';
  LogMsg("E", "cards='%s' controlC0=%d pcmC0D0p=%d", cards,
         access("/tmp/at/r/dev/snd/controlC0", F_OK) == 0, access(kPcmPath, F_OK) == 0);
  if (system("dmesg | grep -iE 'audio|asoc|snd_|q6|apr|bolero|wcd937|tas25|lpass|swr_|adsp|subsys' "
             "| tail -120 >> /tmp/recovery.log 2>&1") != 0) {
    LogMsg("E", "no kernel log available");
  }
}

/* The DSP is ONLINE well before APR connects and the machine driver registers
 * the card, so the control node appears seconds later. */
static bool WaitForCard(void) {
  const int64_t start = NowMs();
  while (!g_stop && NowMs() - start < kCardTimeoutMs) {
    if (access(kPcmPath, F_OK) == 0 && LoadMixerIds()) {
      LogMsg("I", "sound card ready after %lldms", (long long)(NowMs() - start));
      return true;
    }
    usleep(200000);
  }
  return false;
}

/* The kernel resets none of these when a stream closes, so once is enough.
 *
 * The amplifier is deliberately not touched. Its driver powers it up when the
 * I2S clock is running and shuts it down when the PCM closes. Writing "SmartPA
 * Mute" by hand powers it up without a clock, in both directions. The TI
 * smart-amp algorithm stays at its default (off): it needs calibration data
 * that recovery does not have. */
static bool RouteSpeaker(void) {
  const bool channels = SetControlEnum("TERT_MI2S_RX Channels", "One", true);
  const bool width = SetControlEnum("TERT_MI2S_RX Format", "S24_LE", true);
  const bool rate = SetControlEnum("TERT_MI2S_RX SampleRate", "KHZ_48", true);
  const bool format = channels && width && rate;
  SetControlEnum("TAS2562 Left Speaker Switch", "On", false);
  return SetControlBool("TERT_MI2S_RX Audio Mixer MultiMedia1", 1, true) && format;
}

enum BackendState { kIdle, kStarting, kReady, kFailed };
static _Atomic int g_backend = kIdle;

static void FailBackend(const char* reason) {
  LogMsg("E", "%s; sound is off until the next reboot", reason);
  DumpDiagnostics();
  WriteText(kBootAdspPath, "0"); /* drop our reference: no endless restarts */
  const int fd = open(kAdspDisabledPath, O_WRONLY | O_CREAT | O_CLOEXEC, 0600);
  if (fd >= 0) close(fd);
  atomic_store(&g_backend, kFailed);
}

static void* StartBackend(void* unused) {
  (void)unused;
  if (access(kAdspDisabledPath, F_OK) == 0) {
    LogMsg("E", "sound is off: the ADSP failed earlier in this session");
    atomic_store(&g_backend, kFailed);
    return NULL;
  }
  const char* reason = NULL;
  if (!BootAdsp()) {
    reason = "the ADSP did not start";
  } else if (!WaitForCard()) {
    reason = "the sound card did not register";
  } else if (!RouteSpeaker()) {
    reason = "the speaker could not be routed";
  }
  CloseMixer();
  if (g_stop) return NULL; /* the app was closed, which is not a failure */
  if (reason) {
    FailBackend(reason);
  } else {
    LogMsg("I", "speaker ready");
    atomic_store(&g_backend, kReady);
  }
  return NULL;
}

static int OpenPcm(void) {
  const int fd = open(kPcmPath, O_RDWR | O_CLOEXEC);
  if (fd < 0) {
    LogMsg("E", "cannot open %s: %s", kPcmPath, strerror(errno));
    return -1;
  }

  struct snd_pcm_hw_params hw;
  HwParamInit(&hw);
  HwParamSetMask(&hw, SNDRV_PCM_HW_PARAM_ACCESS, SNDRV_PCM_ACCESS_RW_INTERLEAVED);
  HwParamSetMask(&hw, SNDRV_PCM_HW_PARAM_FORMAT, SNDRV_PCM_FORMAT_S16_LE);
  HwParamSetMask(&hw, SNDRV_PCM_HW_PARAM_SUBFORMAT, SNDRV_PCM_SUBFORMAT_STD);
  HwParamSetVal(&hw, SNDRV_PCM_HW_PARAM_CHANNELS, kChannels);
  HwParamSetVal(&hw, SNDRV_PCM_HW_PARAM_RATE, kRate);
  HwParamSetVal(&hw, SNDRV_PCM_HW_PARAM_PERIOD_SIZE, kPeriodFrames);
  HwParamSetVal(&hw, SNDRV_PCM_HW_PARAM_PERIODS, kPeriods);

  struct snd_pcm_sw_params sw;
  memset(&sw, 0, sizeof(sw));
  sw.tstamp_mode = SNDRV_PCM_TSTAMP_NONE;
  sw.period_step = 1;
  sw.avail_min = kPeriodFrames;
  sw.xfer_align = 1;
  sw.start_threshold = kPeriodFrames * 2; /* one period of headroom at start */
  sw.stop_threshold = kPeriodFrames * kPeriods;

  const char* step = NULL;
  if (ioctl(fd, SNDRV_PCM_IOCTL_HW_PARAMS, &hw) < 0) {
    step = "HW_PARAMS";
  } else if (ioctl(fd, SNDRV_PCM_IOCTL_SW_PARAMS, &sw) < 0) {
    step = "SW_PARAMS";
  } else if (ioctl(fd, SNDRV_PCM_IOCTL_PREPARE) < 0) {
    step = "PREPARE";
  }
  if (step) {
    LogMsg("E", "PCM %s failed: %s", step, strerror(errno));
    close(fd);
    return -1;
  }
  return fd;
}

/* Writes one period. After an underrun this DSP stream stays stuck when it is
 * only prepared again, so it is closed and opened once. */
static bool WritePeriod(int* pcm, const int16_t* samples) {
  size_t done = 0;
  bool reopened = false;
  while (done < kPeriodFrames && !g_stop) {
    struct snd_xferi xfer;
    memset(&xfer, 0, sizeof(xfer));
    xfer.buf = (void*)(samples + done * kChannels);
    xfer.frames = kPeriodFrames - done;
    errno = 0;
    if (ioctl(*pcm, SNDRV_PCM_IOCTL_WRITEI_FRAMES, &xfer) == 0 && xfer.result > 0) {
      done += (size_t)xfer.result;
      continue;
    }
    if (errno == EINTR) continue;
    if (errno == EPIPE && !reopened) {
      reopened = true;
      close(*pcm);
      *pcm = OpenPcm();
      if (*pcm >= 0) continue;
      return false;
    }
    LogMsg("E", "PCM write failed: %s", strerror(errno));
    return false;
  }
  return true;
}

static int ReadVolumePercent(void) {
  int fd = open(kVolumePath, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return 30;
  char buf[16];
  ssize_t n = read(fd, buf, sizeof(buf) - 1);
  close(fd);
  if (n <= 0) return 30;
  buf[n] = '\0';
  long v = strtol(buf, NULL, 10);
  if (v < 0) v = 0;
  if (v > 100) v = 100;
  return (int)v;
}

struct Client {
  int fd;
  size_t hello_bytes;
  uint32_t hello[4];
  size_t filled;
  int16_t samples[kPeriodSamples];
  bool ready; /* samples holds a complete period */
  int64_t since_ms;
};

static struct Client g_clients[kMaxClients];

static void CloseClient(struct Client* client) {
  if (client->filled > 0) {
    /* Play the tail of the stream, padded with silence. */
    memset((uint8_t*)client->samples + client->filled, 0, kPeriodBytes - client->filled);
    client->filled = 0;
    client->ready = true;
  }
  if (client->fd >= 0) close(client->fd);
  client->fd = -1;
}

static void AcceptClient(int server) {
  const int fd = accept4(server, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
  if (fd < 0) return;
  struct ucred peer;
  socklen_t size = sizeof(peer);
  if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) != 0 || size != sizeof(peer) ||
      (peer.uid != kBrowserUid && peer.uid != kTelegramUid && peer.uid != kMediaUid &&
       peer.uid != kDoomUid)) {
    close(fd);
    return;
  }
  for (int i = 0; i < kMaxClients; ++i) {
    struct Client* client = &g_clients[i];
    if (client->fd >= 0 || client->ready) continue;
    client->fd = fd;
    client->hello_bytes = 0;
    client->filled = 0;
    client->since_ms = NowMs();
    return;
  }
  close(fd);
}

/* Reads what is available. Returns true once when the handshake completes. */
static bool ReadClient(struct Client* client) {
  bool started = false;
  while (client->fd >= 0 && !client->ready) {
    const bool greeting = client->hello_bytes < sizeof(client->hello);
    uint8_t* target = greeting ? (uint8_t*)client->hello + client->hello_bytes
                               : (uint8_t*)client->samples + client->filled;
    const size_t want = greeting ? sizeof(client->hello) - client->hello_bytes
                                 : kPeriodBytes - client->filled;
    const ssize_t count = read(client->fd, target, want);
    if (count < 0 && errno == EINTR) continue;
    if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) break;
    if (count <= 0) {
      CloseClient(client);
      break;
    }
    client->since_ms = NowMs();
    if (greeting) {
      client->hello_bytes += (size_t)count;
      if (client->hello_bytes < sizeof(client->hello)) continue;
      if (client->hello[0] != kMagic || client->hello[1] != kRate ||
          client->hello[2] != kChannels || client->hello[3] != kBits) {
        LogMsg("E", "rejected an unknown audio format");
        CloseClient(client);
        break;
      }
      started = true;
    } else {
      client->filled += (size_t)count;
      if (client->filled == kPeriodBytes) {
        client->filled = 0;
        client->ready = true;
      }
    }
  }
  return started;
}

/* Mixes all complete periods and folds them to mono: miatoll has one speaker,
 * so the same signal goes to both channels whichever one the DSP picks. */
static void MixReadyPeriods(int16_t* output, int volume) {
  for (int frame = 0; frame < kPeriodFrames; ++frame) {
    int32_t sum = 0;
    for (int i = 0; i < kMaxClients; ++i) {
      if (!g_clients[i].ready) continue;
      sum += (g_clients[i].samples[frame * 2] + g_clients[i].samples[frame * 2 + 1]) / 2;
    }
    if (sum > INT16_MAX) sum = INT16_MAX;
    if (sum < INT16_MIN) sum = INT16_MIN;
    output[frame * 2] = output[frame * 2 + 1] = (int16_t)(sum * volume / 100);
  }
  for (int i = 0; i < kMaxClients; ++i) g_clients[i].ready = false;
}

static void Serve(int server) {
  static int16_t mixed[kPeriodSamples];
  int pcm = -1;
  int failures = 0;
  int volume = ReadVolumePercent();
  unsigned int periods = 0;
  int64_t last_audio_ms = 0;
  int64_t clock_us = 0; /* end of the last period that was dropped */
  int64_t retry_ms = 0;

  for (int i = 0; i < kMaxClients; ++i) g_clients[i].fd = -1;

  while (!g_stop) {
    struct pollfd fds[1 + kMaxClients];
    fds[0] = (struct pollfd){.fd = -1, .events = POLLIN};
    bool any_ready = false, any_waiting = false;
    for (int i = 0; i < kMaxClients; ++i) {
      const struct Client* client = &g_clients[i];
      /* poll() ignores negative descriptors. */
      fds[1 + i] = (struct pollfd){.fd = client->ready ? -1 : client->fd, .events = POLLIN};
      if (client->ready) any_ready = true;
      else if (client->fd < 0) fds[0].fd = server;
      else if (client->filled > 0 || client->hello_bytes < sizeof(client->hello))
        any_waiting = true;
    }
    int timeout = -1;
    if (any_ready) timeout = 0;
    else if (any_waiting) timeout = 50;
    else if (pcm >= 0) timeout = 100;
    if (poll(fds, 1 + kMaxClients, timeout) < 0 && errno != EINTR) break;
    if (g_stop) break;

    if (fds[0].revents & POLLIN) AcceptClient(server);
    const int64_t now_ms = NowMs();
    for (int i = 0; i < kMaxClients; ++i) {
      struct Client* client = &g_clients[i];
      if (fds[1 + i].fd >= 0 && fds[1 + i].revents && ReadClient(client) &&
          atomic_load(&g_backend) == kIdle) {
        pthread_t thread;
        atomic_store(&g_backend, kStarting);
        if (pthread_create(&thread, NULL, StartBackend, NULL) == 0) pthread_detach(thread);
        else atomic_store(&g_backend, kFailed);
      }
      if (client->fd < 0 || client->ready) continue;
      if (client->hello_bytes < sizeof(client->hello)) {
        if (now_ms - client->since_ms > kHandshakeTimeoutMs) CloseClient(client);
      } else if (client->filled > 0 && now_ms - client->since_ms > kPartialTimeoutMs) {
        memset((uint8_t*)client->samples + client->filled, 0, kPeriodBytes - client->filled);
        client->filled = 0;
        client->ready = true;
      }
    }

    any_ready = false;
    for (int i = 0; i < kMaxClients; ++i) any_ready |= g_clients[i].ready;
    if (!any_ready) {
      if (pcm >= 0 && now_ms - last_audio_ms > kIdleTimeoutMs) {
        close(pcm);
        pcm = -1;
      }
      continue;
    }

    if (periods++ % 12 == 0) volume = ReadVolumePercent();
    MixReadyPeriods(mixed, volume);
    if (atomic_load(&g_backend) == kReady && now_ms >= retry_ms) {
      if (pcm < 0 && (pcm = OpenPcm()) >= 0) LogMsg("I", "playback started");
      if (pcm >= 0 && WritePeriod(&pcm, mixed)) {
        failures = 0;
        last_audio_ms = NowMs();
        continue;
      }
      if (g_stop) break;
      if (pcm >= 0) close(pcm);
      pcm = -1;
      retry_ms = now_ms + 1000;
      if (++failures >= kMaxPcmFailures) FailBackend("playback keeps failing");
    }

    /* No speaker (yet): let the stream advance at its normal speed. */
    const int64_t now_us = NowUs();
    if (clock_us < now_us - 100000) clock_us = now_us;
    clock_us += (int64_t)kPeriodFrames * 1000000 / kRate;
    if (clock_us > now_us) usleep((useconds_t)(clock_us - now_us));
  }

  for (int i = 0; i < kMaxClients; ++i) {
    if (g_clients[i].fd >= 0) close(g_clients[i].fd);
  }
  if (pcm >= 0) close(pcm);
}

/* "aera-audio-bridge --test" from the AERA terminal: a two-second tone that
 * needs no plugin. Everything is explained in recovery.log. */
static int TestTone(void) {
  StartBackend(NULL);
  if (atomic_load(&g_backend) != kReady) {
    fprintf(stderr, "No sound: see the aera-audio lines in %s\n", kLogPath);
    return 1;
  }
  int pcm = OpenPcm();
  static int16_t samples[kPeriodSamples];
  int phase = 0;
  bool ok = pcm >= 0;
  for (int period = 0; ok && !g_stop && period < 2 * kRate / kPeriodFrames; ++period) {
    for (int frame = 0; frame < kPeriodFrames; ++frame) {
      /* 440 Hz triangle at a quarter of full scale. */
      phase = (phase + 440) % kRate;
      const int ramp = phase < kRate / 2 ? phase : kRate - phase;
      samples[frame * 2] = samples[frame * 2 + 1] =
          (int16_t)((ramp - kRate / 4) * 8000 / (kRate / 4));
    }
    ok = WritePeriod(&pcm, samples);
  }
  if (pcm >= 0) {
    ioctl(pcm, SNDRV_PCM_IOCTL_DRAIN);
    close(pcm);
  }
  puts(ok ? "The tone was played" : "Playback failed: see recovery.log");
  return ok ? 0 : 1;
}

int main(int argc, char** argv) {
  const bool test = argc == 2 && strcmp(argv[1], "--test") == 0;
  if (argc != 2 || (!test && strcmp(argv[1], "--browser-audio") != 0) || 0) {
    fprintf(stderr, "Usage (root recovery only): aera-audio-bridge --browser-audio|--test\n");
    return 64;
  }

  signal(SIGPIPE, SIG_IGN);
  signal(SIGTERM, HandleStop);
  signal(SIGINT, HandleStop);
  if (test) return TestTone();
  prctl(PR_SET_PDEATHSIG, SIGTERM, 0, 0, 0);

  const int server = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
  if (server < 0) return 70;
  struct sockaddr_un address;
  memset(&address, 0, sizeof(address));
  address.sun_family = AF_UNIX;
  memcpy(address.sun_path + 1, kSocketName, sizeof(kSocketName) - 1);
  const socklen_t address_size =
      (socklen_t)(offsetof(struct sockaddr_un, sun_path) + 1 + sizeof(kSocketName) - 1);

  /* The bridge of the app that was just closed may still own the name. */
  int bound = -1;
  for (int i = 0; i < 40 && !g_stop; ++i) {
    bound = bind(server, (const struct sockaddr*)&address, address_size);
    if (bound == 0 || errno != EADDRINUSE) break;
    usleep(50000);
  }
  if (bound != 0 || listen(server, kMaxClients) != 0) {
    LogMsg("E", "cannot bind the audio socket: %s", strerror(errno));
    close(server);
    return 70;
  }
  Serve(server);
  close(server);
  return 0;
}
