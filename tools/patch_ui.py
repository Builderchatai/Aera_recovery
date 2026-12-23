#!/usr/bin/env python3
# Copyright (C) 2026 AERA Recovery Project contributors
# SPDX-License-Identifier: Apache-2.0
"""miatoll source patches for AERA 16. Run from the directory holding AERA_16.0.

Every patch asserts that its upstream anchor exists, so an upstream change stops
the build here and not on the phone.
"""

UI = "AERA_16.0/bootable/recovery/aeraui/components/ui_components.hpp"
TOOL = "AERA_16.0/bootable/recovery/aeraui/scenes/tool_scene.cpp"
OP = "AERA_16.0/bootable/recovery/aeraui/scenes/operation_scene.cpp"
TERM = "AERA_16.0/bootable/recovery/aeraui/platform/aera_terminal.cpp"


def patch_log_view():
    s = open(UI).read()
    old = """inline std::string ReadLog() {
  FILE *file = fopen("/tmp/recovery.log", "re");
  if (!file) return "Recovery log is not available yet.";
  fseek(file, 0, SEEK_END);
  const long length = ftell(file);
  const long start = std::max(0L, length - 10000);
  fseek(file, start, SEEK_SET);
  char buffer[10001];
  const size_t count = fread(buffer, 1, 10000, file);
  fclose(file);
  std::string result(buffer, count);
  if (start > 0) {
    const auto line = result.find('\\n');
    if (line != std::string::npos) result.erase(0, line + 1);
  }
  return result.empty() ? "No output yet." : result;
}"""
    new = """inline std::string ReadLog() {
  FILE *file = fopen("/tmp/recovery.log", "re");
  if (!file) return "Recovery log is not available yet.";
  fseek(file, 0, SEEK_END);
  const long length = ftell(file);
  const long window = 48 * 1024;
  const long want = length > window ? window : (length > 0 ? length : 0);
  const long start = length > want ? length - want : 0;
  fseek(file, start, SEEK_SET);
  std::string result(static_cast<size_t>(want), '\\0');
  const size_t count = want > 0
      ? fread(result.data(), 1, static_cast<size_t>(want), file) : 0;
  fclose(file);
  result.resize(count);
  if (start > 0) {
    const auto line = result.find('\\n');
    if (line != std::string::npos) result.erase(0, line + 1);
  }
  std::string filtered;
  filtered.reserve(result.size());
  size_t pos = 0;
  while (pos < result.size()) {
    size_t end = result.find('\\n', pos);
    if (end == std::string::npos) end = result.size();
    std::string line = result.substr(pos, end - pos);
    if (!line.empty() && line.back() == '\\r') line.pop_back();
    const bool noisy =
        line.find("TWFunc::Set_Brightness:") != std::string::npos ||
        line.find("matches was ") != std::string::npos ||
        line.find("AERA: saved preferences to shared storage.") != std::string::npos;
    if (!noisy) {
      filtered += line;
      filtered += '\\n';
    }
    pos = end + (end < result.size() ? 1 : 0);
  }
  return filtered.empty() ? "No output yet." : filtered;
}

inline lv_color_t RecoveryLogLineColor(const std::string &line) {
  if (line.rfind("E:", 0) == 0 ||
      line.find("FAILED") != std::string::npos ||
      line.find("failed") != std::string::npos ||
      line.find("Error") != std::string::npos ||
      line.find("error") != std::string::npos ||
      line.find("Unable") != std::string::npos ||
      line.find("cannot") != std::string::npos)
    return lv_color_hex(0xFF7B72);
  if (line.rfind("W:", 0) == 0 ||
      line.find("warning") != std::string::npos ||
      line.find("Warning") != std::string::npos)
    return lv_color_hex(0xF2CC60);
  if (line == "Done!" || line.rfind("Process ended with no errors", 0) == 0 ||
      line.find("Process ended with no errors") != std::string::npos)
    return lv_color_hex(0x7EE787);
  if (line.rfind("I:", 0) == 0) return lv_color_hex(0xA5D6FF);
  if (line.rfind("D:", 0) == 0) return lv_color_hex(0x8B949E);
  return lv_color_hex(0xE6EDF3);
}

inline void BuildRecoveryLogView(lv_obj_t *container) {
  if (container == nullptr) return;
  lv_obj_clean(container);
  lv_obj_add_flag(container, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_set_scroll_dir(container, LV_DIR_VER);
  lv_obj_set_scrollbar_mode(container, LV_SCROLLBAR_MODE_ACTIVE);
  lv_obj_set_flex_flow(container, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_style_bg_color(container, lv_color_hex(0x0D1117), 0);
  lv_obj_set_style_bg_opa(container, LV_OPA_COVER, 0);
  lv_obj_set_style_radius(container, 22, 0);
  lv_obj_set_style_border_width(container, 1, 0);
  lv_obj_set_style_border_color(container, lv_color_hex(0x30363D), 0);
  lv_obj_set_style_pad_all(container, 24, 0);
  lv_obj_set_style_pad_row(container, 6, 0);
  lv_obj_set_style_pad_bottom(container, 36, 0);
  const std::string text = ReadLog();
  size_t total_lines = 0;
  for (char c : text) if (c == '\\n') ++total_lines;
  size_t skip = total_lines > 180 ? total_lines - 180 : 0;
  size_t pos = 0;
  size_t shown = 0;
  while (pos < text.size()) {
    size_t end = text.find('\\n', pos);
    if (end == std::string::npos) end = text.size();
    std::string line = text.substr(pos, end - pos);
    pos = end + (end < text.size() ? 1 : 0);
    if (skip) { --skip; continue; }
    if (line.empty()) continue;
    for (char &c : line)
      if (static_cast<unsigned char>(c) < 0x20 && c != '\\t') c = ' ';
    auto *label = lv_label_create(container);
    lv_label_set_text(label, line.c_str());
    lv_obj_set_style_text_font(label, UiFont(&lv_font_montserrat_24), 0);
    lv_obj_set_style_text_color(label, RecoveryLogLineColor(line), 0);
    lv_obj_set_width(label, LV_PCT(100));
    lv_label_set_long_mode(label, LV_LABEL_LONG_WRAP);
    ++shown;
  }
  if (shown == 0) {
    auto *label = lv_label_create(container);
    lv_label_set_text(label, "No output yet.");
    lv_obj_set_style_text_font(label, UiFont(&lv_font_montserrat_24), 0);
    lv_obj_set_style_text_color(label, lv_color_hex(0xE6EDF3), 0);
  }
  lv_obj_update_layout(container);
}"""
    assert old in s, "ReadLog baseline not found in " + UI
    open(UI, "w").write(s.replace(old, new, 1))
    print("patched", UI)


def patch_tools_log():
    s = open(TOOL).read()
    old = """  state->list = Scroll(state->screen, landscape ? 490 : 620,
                       landscape ? 760 : 2130);"""
    new = """  const int log_top = landscape ? 490 : 620;
  state->list = Scroll(state->screen, log_top,
      std::max(400, static_cast<int>(lv_obj_get_height(state->screen)) -
          log_top - NavigationHeight(state->screen) - 32));"""
    assert old in s, "BuildLogs scroll baseline not found"
    s = s.replace(old, new, 1)
    old = """  auto *text = Label(state->list, ReadLog().c_str(), &lv_font_montserrat_24, kMutedStrong);
  lv_obj_set_width(text, PageWidth(state->screen) - 42);
  auto *refresh = Button(state->screen, "Refresh", [state, text] {
    i18n::BindLabel(text, ReadLog().c_str());
    lv_obj_scroll_to_y(state->list, LV_COORD_MAX, LV_ANIM_OFF);
  });"""
    new = """  BuildRecoveryLogView(state->list);
  lv_obj_scroll_to_y(state->list, LV_COORD_MAX, LV_ANIM_OFF);
  auto *refresh = Button(state->screen, "Refresh", [state] {
    BuildRecoveryLogView(state->list);
    lv_obj_scroll_to_y(state->list, LV_COORD_MAX, LV_ANIM_OFF);
  });"""
    assert old in s, "BuildLogs label baseline not found"
    open(TOOL, "w").write(s.replace(old, new, 1))
    print("patched", TOOL)


def patch_operation_log():
    s = open(OP).read()
    old = """  auto *log = Label(area, ReadLog().c_str(), &lv_font_montserrat_24, kMutedStrong);
  lv_obj_set_width(log, landscape ? 2010 : sheet_width - 192);
  lv_obj_set_style_text_line_space(log, 8, 0);"""
    new = """  BuildRecoveryLogView(area);"""
    assert old in s, "operation technical details baseline not found"
    open(OP, "w").write(s.replace(old, new, 1))
    print("patched", OP)


def patch_jail_proc_mount():
    """Miatoll's 5.15 Erabous kernel has no procfs subset=pid support.

    mount(proc, ..., "hidepid=2,subset=pid") returns EINVAL, libminijail's
    mount_one() fails and the jail dies with MINIJAIL_ERR_MOUNT (251) before
    exec — which is why every plugin showed "ended (signal=0 exit=251)".
    hidepid=2 alone is accepted by this kernel.
    """
    path = "AERA_16.0/bootable/recovery/aeraui/features/browser/jail_main.cpp"
    s = open(path).read()
    old = ('  const char *proc_options =\n'
           '      SupportsProcSubsetPid() ? "hidepid=2,subset=pid" : "hidepid=2";\n')
    new = ('  // MIATOLL/Erabous 5.15: subset=pid is rejected with EINVAL, which\n'
           '  // fails minijail mount_one() with MINIJAIL_ERR_MOUNT (251) for every\n'
           '  // plugin. hidepid=2 is supported; keep the probe referenced.\n'
           '  (void)SupportsProcSubsetPid;\n'
           '  const char *proc_options = "hidepid=2";\n')
    assert old in s, "proc_options block not found in " + path
    open(path, "w").write(s.replace(old, new, 1))
    print("patched", path)


def patch_plugin_exit_log():
    """Write to recovery.log why a plugin stopped; AERA only closes its window."""
    old = "const pid_t result = waitpid(pid_, &status, WNOHANG);\n"
    for name, file in (("browser", "browser/launcher"), ("doom", "doom/launcher"),
                       ("media", "media/launcher"), ("API 2", "plugin_api/launcher"),
                       ("retroarch", "retroarch/launcher"), ("streams", "streams/launcher"),
                       ("telegram", "telegram/launcher"), ("recorder", "recorder/service")):
        path = "AERA_16.0/bootable/recovery/aeraui/features/%s.cpp" % file
        s = open(path).read()
        assert s.count(old) == 1, "plugin status check not found in " + path
        line = next(l for l in s.splitlines() if old.strip() in l)
        pad = line[:len(line) - len(line.lstrip())]
        s = s.replace(old, old +
                      pad + 'if (result == pid_ && status != 0)\n' +
                      pad + '  fprintf(stderr, "E:AERA plugin %s: ended (signal=%%d exit=%%d)\\n",\n' % name +
                      pad + '          WIFSIGNALED(status) ? WTERMSIG(status) : 0,\n' +
                      pad + '          WIFEXITED(status) ? WEXITSTATUS(status) : 0);\n', 1)
        if "#include <cstdio>\n" not in s:
            s = s.replace("#include <sys/wait.h>\n", "#include <sys/wait.h>\n#include <cstdio>\n", 1)
        open(path, "w").write(s)
        print("patched plugin exit log", path)


def patch_browser_gpu():
    """Start kgsl when the browser opens instead of at every boot."""
    path = "AERA_16.0/bootable/recovery/aeraui/features/browser/jail_main.cpp"
    s = open(path).read()
    old = "int main(int argc, char **argv) {\n"
    new = '''// kgsl on miatoll needs its zap shader started first; see aera-gpu.sh. The
// browser is the only plugin that uses the GPU, so nothing starts it earlier.
static void StartBrowserGpu() {
  char state[PROP_VALUE_MAX] = {};
  if (__system_property_get("aera.gpu.kgsl", state) > 0 && !strcmp(state, "ready")) return;
  __system_property_set("aera.gpu.kgsl", "starting");
  __system_property_set("ctl.start", "aera-gpu-kgsl");
  for (int attempt = 0; attempt < 300; ++attempt) {
    __system_property_get("aera.gpu.kgsl", state);
    if (strcmp(state, "starting")) break;
    usleep(100000);
  }
  if (strcmp(state, "ready"))
    fprintf(stderr, "Browser: the GPU driver did not start (%s); see /tmp/recovery.log\\n", state);
}
''' + old
    assert s.count(old) == 1, "jail main not found"
    s = s.replace(old, new, 1)
    old = "  if (browser) PrepareBrowserStorage();\n"
    assert s.count(old) == 1, "browser storage preparation not found"
    s = s.replace(old, old + "  if (browser) StartBrowserGpu();\n", 1)
    open(path, "w").write(s)
    print("patched browser GPU start", path)


def patch_renderer():
    """Gate the Adreno renderer on aera-gpu.sh and make the fallback cheap."""
    path = "AERA_16.0/bootable/recovery/aeraui/core/engine.cpp"
    s = open(path).read()
    old = ('    gpu_accelerated_ =\n'
           '        direct_scanout_ &&\n'
           '        gpu_renderer_.Initialize(physical_width_, physical_height_);\n'
           '    lv_draw_opengles_set_enabled(gpu_accelerated_);\n')
    new = ('    gpu_accelerated_ =\n'
           '        direct_scanout_ && MiatollGpuReady() &&\n'
           '        gpu_renderer_.Initialize(physical_width_, physical_height_);\n'
           '    lv_draw_opengles_set_enabled(gpu_accelerated_);\n')
    assert old in s, "GPU initialization block not found"
    s = s.replace(old, new, 1)

    # Class-scope helper: ask init for the probe, then trust only its verdict.
    # A UI process that died after taking the GPU path must come back in
    # software, so the state is kept in a property and not in this process.
    old = "  static void FlushDisplay(lv_display_t *display, const lv_area_t *area,\n"
    new = '''  static bool MiatollGpuReady() {
    // One verdict per process: the engine may be initialized more than once.
    static bool decided = false, allowed = false;
    if (decided) return allowed;
    decided = true;
    char value[PROP_VALUE_MAX] = {};
    if (__system_property_get("aera.gpu.ui", value) > 0) {
      __android_log_print(ANDROID_LOG_WARN, kLogTag,
                          "UI restarted after GPU state '%s'; using software", value);
      __system_property_set("aera.gpu.ui", "failed");
      return false;
    }
    if (__system_property_get("aera.gpu.state", value) <= 0) {
      __system_property_set("ctl.start", "aera-gpu");
      // aera-gpu.sh bounds each of its own steps; this is only a backstop.
      for (int i = 0; i < 450; ++i) {
        if (__system_property_get("aera.gpu.state", value) > 0) break;
        usleep(100 * 1000);
      }
    }
    if (std::strcmp(value, "ready") != 0) return false;
    __system_property_set("aera.gpu.ui", "starting");
    allowed = true;
    return true;
  }

''' + old
    assert s.count(old) == 1, "FlushDisplay not found"
    s = s.replace(old, new, 1)

    old = '''        if (!self->gpu_renderer_.Present(display)) {
          __android_log_print(ANDROID_LOG_ERROR, kLogTag,
                              "Adreno rejected the LVGL frame");
        } else {
'''
    new = '''        static bool gpu_frame_shown = false;
        if (!self->gpu_renderer_.Present(display)) {
          static int gpu_rejected = 0;
          __android_log_print(ANDROID_LOG_ERROR, kLogTag,
                              "Adreno rejected the LVGL frame");
          // Nothing ever reached the panel: let init restart the UI, which
          // then selects the software renderer.
          if (!gpu_frame_shown && ++gpu_rejected >= 30) {
            __system_property_set("aera.gpu.ui", "failed");
            _exit(1);
          }
        } else {
          if (!gpu_frame_shown) {
            gpu_frame_shown = true;
            __system_property_set("aera.gpu.ui", "ok");
          }
'''
    assert old in s, "GPU present block not found"
    s = s.replace(old, new, 1)
    assert "#include <android/log.h>\n" in s
    s = s.replace("#include <android/log.h>\n",
                  "#include <android/log.h>\n#include <sys/system_properties.h>\n"
                  "#include <unistd.h>\n", 1)

    old = '''    // This path is only used when the device has direct DRM scanout but the
    // optional Adreno renderer cannot start. It deliberately favors a small,
    // dependency-free nearest-neighbour fallback over making recovery fail.
    const auto *source = reinterpret_cast<const uint32_t *>(pixels);
    for (int32_t y = 0; y < physical_height_; ++y) {
      const int32_t source_y = static_cast<int32_t>(
          static_cast<int64_t>(y) * height_ / physical_height_);
      auto *destination = reinterpret_cast<uint32_t *>(
          surface->data + static_cast<size_t>(y) * surface->row_bytes);
      for (int32_t x = 0; x < physical_width_; ++x) {
        const int32_t source_x = static_cast<int32_t>(
            static_cast<int64_t>(x) * width_ / physical_width_);
        destination[x] = source[static_cast<size_t>(source_y) * width_ +
                                source_x];
      }
    }
'''
    new = '''    // Cache the mapping instead of doing two 64-bit multiplies/divides for
    // every physical pixel on every frame.
    static int cached_width = 0, cached_height = 0;
    static int cached_physical_width = 0, cached_physical_height = 0;
    static std::vector<uint32_t> source_x;
    static std::vector<int32_t> source_y;
    if (cached_width != width_ || cached_height != height_ ||
        cached_physical_width != physical_width_ ||
        cached_physical_height != physical_height_) {
      cached_width = width_; cached_height = height_;
      cached_physical_width = physical_width_;
      cached_physical_height = physical_height_;
      source_x.resize(physical_width_);
      source_y.resize(physical_height_);
      for (int32_t x = 0; x < physical_width_; ++x)
        source_x[x] = static_cast<uint32_t>(
            static_cast<int64_t>(x) * width_ / physical_width_);
      for (int32_t y = 0; y < physical_height_; ++y)
        source_y[y] = static_cast<int32_t>(
            static_cast<int64_t>(y) * height_ / physical_height_);
    }
    const auto *source = reinterpret_cast<const uint32_t *>(pixels);
    if (landscape_) {
      PresentRotated(source, surface, source_x, source_y);
      if (gr_drm_present(target) != 0) return false;
      next_software_scanout_ = 1U - index;
      return true;
    }
    // Scale into cached memory and copy whole rows. The scanout buffer is
    // write-combined, so reading an earlier row back from it would be slow.
    static std::vector<uint32_t> row;
    row.resize(physical_width_);
    int32_t previous_source_y = -1;
    for (int32_t y = 0; y < physical_height_; ++y) {
      if (source_y[y] != previous_source_y) {
        previous_source_y = source_y[y];
        const uint32_t *input =
            source + static_cast<size_t>(previous_source_y) * width_;
        for (int32_t x = 0; x < physical_width_; ++x) row[x] = input[source_x[x]];
      }
      std::memcpy(surface->data + static_cast<size_t>(y) * surface->row_bytes,
                  row.data(), static_cast<size_t>(physical_width_) * sizeof(uint32_t));
    }
'''
    assert old in s, "software scaler baseline not found"
    s = s.replace(old, new, 1)

    # In landscape LVGL draws a height_ x width_ picture and leaves the rotation
    # to the driver. Upstream only does that on the GPU path; the software path
    # read the picture with the portrait row length and showed garbage.
    old = "  bool PresentScaledSoftware(const uint8_t *pixels) {\n"
    new = '''  // Turns the landscape picture onto the portrait panel. The direction is the
  // one SetPointer() assumes for the software renderer: panel (x, y) shows
  // picture (height_ - 1 - y, x). Works in strips of 32 panel rows, so that
  // neighbouring source pixels are used while they are in the CPU cache.
  void PresentRotated(const uint32_t *source, GRSurface *surface,
                      const std::vector<uint32_t> &source_x,
                      const std::vector<int32_t> &source_y) {
    constexpr int32_t kStrip = 32;
    const size_t stride = lv_draw_buf_width_to_stride(
        static_cast<uint32_t>(height_), LV_COLOR_FORMAT_XRGB8888) / sizeof(uint32_t);
    static std::vector<uint32_t> strip;
    strip.resize(static_cast<size_t>(physical_width_) * kStrip);
    for (int32_t top = 0; top < physical_height_; top += kStrip) {
      const int32_t rows = std::min(kStrip, physical_height_ - top);
      for (int32_t x = 0; x < physical_width_; ++x) {
        const uint32_t *line = source + static_cast<size_t>(source_x[x]) * stride +
                               (height_ - 1);
        uint32_t *output = strip.data() + x;
        for (int32_t row = 0; row < rows; ++row)
          output[static_cast<size_t>(row) * physical_width_] = line[-source_y[top + row]];
      }
      for (int32_t row = 0; row < rows; ++row)
        std::memcpy(surface->data + static_cast<size_t>(top + row) * surface->row_bytes,
                    strip.data() + static_cast<size_t>(row) * physical_width_,
                    static_cast<size_t>(physical_width_) * sizeof(uint32_t));
    }
  }

''' + old
    assert s.count(old) == 1, "software present function not found"
    open(path, "w").write(s.replace(old, new, 1))
    print("patched GPU gate and cached scaler", path)


def patch_media_storage():
    """AERA Media only lists internal storage. Add the microSD card and USB
    storage. The player (a signed plugin) accepts nothing outside /sdcard/, so
    inside its jail the volumes appear, read-only, as folders of /sdcard."""
    base = "AERA_16.0/bootable/recovery/aeraui/"

    def edit(name, pairs):
        s = open(base + name).read()
        for old, new in pairs:
            assert s.count(old) == 1, name + ": baseline not found: " + old[:60]
            s = s.replace(old, new, 1)
        open(base + name, "w").write(s)
        print("patched media storage", base + name)

    edit("features/browser/jail_main.cpp", [
        ("  if (retroarch) {\n    const int sdcard = openat(directory, \"sdcard\",\n",
         '''  if (media) {
    const int sdcard = openat(directory, "sdcard",
        O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (sdcard < 0) Die("media library mount point");
    for (const char *name : {"internal", "external_sd", "usb_otg"})
      if (mkdirat(sdcard, name, 0755) && errno != EEXIST)
        Die("media library mount point");
    close(sdcard);
  }
  if (retroarch) {
    const int sdcard = openat(directory, "sdcard",
'''),
        ('''  } else if (media && !access("/sdcard", R_OK)) {
    Check(minijail_bind(jail, "/sdcard", "/sdcard", 0),
          "read-only media library");
''',
         '''  } else if (media) {
    if (!access("/sdcard", R_OK))
      Check(minijail_bind(jail, "/sdcard", "/sdcard/internal", 0),
            "read-only media library");
    if (!access("/external_sd", R_OK))
      Check(minijail_bind(jail, "/external_sd", "/sdcard/external_sd", 0),
            "read-only microSD media");
    if (!access("/usb_otg", R_OK))
      Check(minijail_bind(jail, "/usb_otg", "/sdcard/usb_otg", 0),
            "read-only USB media");
'''),
    ])
    edit("features/media/session.cpp", [
        ('''  if (text) snprintf(message.text, sizeof(message.text), "%s", text);
''',
         '''  if (text) {
    // Where the jail mounts each volume; see jail_main.cpp.
    const char *prefix = "";
    if (kind == Kind::kOpen || kind == Kind::kThumbnail) {
      if (!strncmp(text, "/sdcard/", 8)) {
        prefix = "/sdcard/internal";
        text += 7;
      } else if (!strncmp(text, "/external_sd/", 13) ||
                 !strncmp(text, "/usb_otg/", 9)) {
        prefix = "/sdcard";
      }
    }
    snprintf(message.text, sizeof(message.text), "%s%s", prefix, text);
  }
'''),
        ("#include <cstdio>\n", "#include <cstdio>\n#include <cstring>\n"),
    ])
    edit("scenes/media_scene.cpp", [
        ('''                           "/sdcard/AERA"})
    ScanMedia(root, 0, files);
''',
         '''                           "/sdcard/AERA"})
    ScanMedia(root, 0, files);
  for (const std::string volume : {"/external_sd", "/usb_otg"}) {
    // Depth 5 is the limit: only the files at the top, not the whole card.
    ScanMedia(volume, 5, files);
    for (const char *folder : {"/Music", "/Movies", "/Download", "/DCIM", "/AERA"})
      ScanMedia(volume + folder, 0, files);
  }
'''),
    ])


def patch_manual_wifi_button():
    """Add a Wi-Fi screen shortcut that restarts the whole Wi-Fi stack."""
    path = "AERA_16.0/bootable/recovery/aeraui/scenes/wifi_scene.cpp"
    s = open(path).read()
    if '#include <atomic>' not in s:
        s = s.replace('#include <algorithm>',
                      '#include <algorithm>\n#include <atomic>\n#include <cstdlib>\n#include <thread>', 1)
    anchor = '''  Panel(settings, 32, kMainSheet);
  Interactive(settings, kMainSelected);
  lv_obj_set_style_border_width(settings, 1, 0);
  lv_obj_set_style_border_color(settings, kMainLine, 0);
  lv_obj_set_style_border_opa(settings, LV_OPA_30, 0);
  lv_obj_set_style_radius(settings, 32, 0);
'''
    addition = anchor + '''  static std::atomic<bool> manual_wifi_running{false};
  auto *manual_wifi = Button(screen, LV_SYMBOL_WIFI "  Restart Wi-Fi", [state] {
    if (manual_wifi_running.exchange(true)) {
      Sheet(state->screen, "Wi-Fi is already restarting",
            "Wait for it to finish, then check Recovery log.");
      return;
    }
    Sheet(state->screen, "Restarting Wi-Fi",
          "This can take up to a minute. Check Recovery log for progress.");
    std::thread([] {
      const int rc = std::system("/system/bin/sh /system/bin/aera-wlan.sh restart");
      FILE *log = fopen("/tmp/recovery.log", "ae");
      if (log) {
        fprintf(log, "I:aera-wlan: manual shortcut finished (status=%d)\\n", rc);
        fclose(log);
      }
      manual_wifi_running = false;
    }).detach();
  });
  lv_obj_set_size(manual_wifi, 360, 104);
  lv_obj_align(manual_wifi, LV_ALIGN_TOP_RIGHT, -440,
               MobileDataEnabled() ? (landscape ? 190 : 244) : (landscape ? 184 : 232));
  Panel(manual_wifi, 32, kMainSheet);
  Interactive(manual_wifi, kMainSelected);
  lv_obj_set_style_border_width(manual_wifi, 1, 0);
  lv_obj_set_style_border_color(manual_wifi, kMainLine, 0);
  lv_obj_set_style_border_opa(manual_wifi, LV_OPA_30, 0);
  lv_obj_set_style_radius(manual_wifi, 32, 0);
'''
    assert anchor in s, "Wi-Fi settings button baseline not found"
    open(path, "w").write(s.replace(anchor, addition, 1))
    print("patched manual Wi-Fi shortcut", path)


def patch_terminal():
    s = open(TERM).read()
    old = """      setenv("TERM", "xterm-256color", 1);
      setenv("SHELL", "/bin/sh", 1);
      execl("/bin/sh", "sh", static_cast<char*>(nullptr));
      _exit(127);"""
    new = """      setenv("TERM", "xterm-256color", 1);
      setenv("PATH", "/sbin:/system/bin:/vendor/bin:/system/xbin", 1);
      setenv("SHELL", "/sbin/bash", 1);
      if (access("/sbin/bash", X_OK) == 0)
        execl("/sbin/bash", "bash", "-i", static_cast<char*>(nullptr));
      if (access("/sbin/sh", X_OK) == 0)
        execl("/sbin/sh", "sh", static_cast<char*>(nullptr));
      execl("/bin/sh", "sh", static_cast<char*>(nullptr));
      _exit(127);"""
    assert old in s, "terminal exec baseline not found"
    open(TERM, "w").write(s.replace(old, new, 1))
    print("patched", TERM)


if __name__ == "__main__":
    patch_log_view()
    patch_tools_log()
    patch_operation_log()
    patch_jail_proc_mount()
    patch_plugin_exit_log()
    patch_browser_gpu()
    patch_renderer()
    patch_media_storage()
    patch_manual_wifi_button()
    patch_terminal()
