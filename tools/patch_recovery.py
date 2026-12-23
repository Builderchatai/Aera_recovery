#!/usr/bin/env python3
# Copyright (C) 2026 AERA Recovery Project contributors
# SPDX-License-Identifier: Apache-2.0
"""Boot-time, MTP, log and mkbootfs patches. Run from the directory holding
AERA_16.0, before tools/patch_ui.py."""
import re
p = "AERA_16.0/bootable/recovery/partition.cpp"
s = open(p).read()
pat = re.compile(r"(if \(Has_Data_Media\) \{\s*if \(Mount\(Display_Error\)\) \{\s*)Used = backup_exclusions\.Get_Folder_Size\(Mount_Point\);")
s2, n = pat.subn(r"\1// statfs Used is enough; a full walk of /data costs ~15s at boot", s, count=1)
if not n:
    raise SystemExit("pattern not found in " + p)
print("patched", p)
open(p, "w").write(s2)

# MtpDevHandle::start() opens /dev/mtp_usb while the constructor's fd is
# still open, so the kernel returns EBUSY and MTP logs a startup failure.
p = "AERA_16.0/bootable/recovery/mtp/ffs/MtpDevHandle.cpp"
s = open(p).read()
old = "\tmFd.reset(TEMP_FAILURE_RETRY(open(mtp_dev_path, O_RDWR)));"
if old not in s:
    raise SystemExit("pattern not found in " + p)
open(p, "w").write(s.replace(old, "\tmFd.reset();\n" + old, 1))
print("patched", p)

# Keep recovery.log clean/orange-fox-like: no full property dump on
# every clean boot (opt-in with aera.debug.props=1).
p = "AERA_16.0/bootable/recovery/twrp.cpp"
s = open(p).read()
old = """\tif (crash_counter == 0) {
\t\tproperty_list(Print_Prop, NULL);
\t\tprintf("\\n");
\t} else {
\t\tprintf("aera.crash_counter=%d\\n", crash_counter);
\t}"""
new = """\tif (crash_counter == 0) {
\t\tif (android::base::GetBoolProperty("aera.debug.props", false))
\t\t\tproperty_list(Print_Prop, NULL);
\t} else {
\t\tprintf("aera.crash_counter=%d\\n", crash_counter);
\t}"""
if old not in s:
    raise SystemExit("property dump pattern not found in " + p)
open(p, "w").write(s.replace(old, new, 1))
print("patched", p)

# Partition table dump buried the useful log tail; opt-in only.
p = "AERA_16.0/bootable/recovery/twrp.cpp"
s = open(p).read()
old = "\tPartitionManager.Output_Partition_Logging();\n"
new = ("\tif (android::base::GetBoolProperty(\"aera.debug.props\", false))\n"
       "\t\tPartitionManager.Output_Partition_Logging();\n")
if old not in s:
    raise SystemExit("partition logging pattern not found in " + p)
open(p, "w").write(s.replace(old, new, 1))
print("patched", p)

# Drop debug printf "matches was" emitted on every mount-table line.
for p in ("AERA_16.0/bootable/recovery/mounts.c",
          "AERA_16.0/bootable/recovery/mtdutils/mounts.c"):
    s = open(p).read()
    old = """        } else {
printf("matches was %d on <<%.40s>>\\n", matches, bufp);
        }"""
    if old not in s:
        raise SystemExit("mounts debug pattern not found in " + p)
    open(p, "w").write(s.replace(old, "        }", 1))
    print("patched", p)

# Brightness changes happen on every screen timeout/restore; don't
# flood recovery.log with them.
p = "AERA_16.0/bootable/recovery/twrp-functions.cpp"
s = open(p).read()
for old in (
    """      LOGINFO("TWFunc::Set_Brightness: Setting brightness control to %s\\n",
\t      brightness_value.c_str());\n""",
    """\t  LOGINFO
\t    ("TWFunc::Set_Brightness: Setting secondary brightness control to %s\\n",
\t     brightness_value.c_str());\n""",
):
    if old not in s:
        raise SystemExit("brightness log pattern not found in " + p)
    s = s.replace(old, "", 1)
open(p, "w").write(s)
print("patched", p)

# Preferences are saved on every UI tweak; keep that out of the log.
p = "AERA_16.0/bootable/recovery/aeraui/platform/aera_backend.cpp"
s = open(p).read()
old = '  LOGINFO("AERA: saved preferences to shared storage.\\n");\n'
if old not in s:
    raise SystemExit("saved preferences log pattern not found in " + p)
open(p, "w").write(s.replace(old, "", 1))
print("patched", p)

# Home: direct Recovery log tile next to Terminal, like OrangeFox's main menu.
p = "AERA_16.0/bootable/recovery/aeraui/scenes/launcher_scene.cpp"
s = open(p).read()
old = """    AppCard(screen, 64, 356, 976, LV_SYMBOL_DIRECTORY, "Files",
            "Browse storage, preview images and install ZIPs.", kAccent,
            [=] { callback(Action::kFiles, context); }, false, false, false, themed_art::Kind::Files);
    auto *store = AppCard(screen, 1072, 356, 976, LV_SYMBOL_DOWNLOAD, "Plugin Manager",
            "Discover and install signed AERA extensions.", kAccent,
            [=] { callback(Action::kPlugins, context); }, false, false, false, themed_art::Kind::Packages);
    if (!updates.empty()) MarkUpdateAvailable(store);
    AppCard(screen, 2080, 356, 976, LV_SYMBOL_EDIT, "Terminal",
            "A real recovery shell built into AERA.", kAccent,
            [=] { callback(Action::kTerminal, context); }, false, true);"""
new = """    const int card_width = (lv_obj_get_width(screen) - 128 - 3 * 32) / 4;
    AppCard(screen, 64, 356, card_width, LV_SYMBOL_DIRECTORY, "Files",
            "Browse storage, preview images and install ZIPs.", kAccent,
            [=] { callback(Action::kFiles, context); }, false, false, false, themed_art::Kind::Files);
    auto *store = AppCard(screen, 64 + card_width + 32, 356, card_width, LV_SYMBOL_DOWNLOAD, "Plugin Manager",
            "Discover and install signed AERA extensions.", kAccent,
            [=] { callback(Action::kPlugins, context); }, false, false, false, themed_art::Kind::Packages);
    if (!updates.empty()) MarkUpdateAvailable(store);
    AppCard(screen, 64 + 2 * (card_width + 32), 356, card_width, LV_SYMBOL_EDIT, "Terminal",
            "A real recovery shell built into AERA.", kAccent,
            [=] { callback(Action::kTerminal, context); }, false, true);
    AppCard(screen, 64 + 3 * (card_width + 32), 356, card_width, LV_SYMBOL_LIST, "Recovery log",
            "Read output and troubleshoot operations.", kAccent,
            [=] { callback(Action::kLogs, context); }, false, false, false, themed_art::Kind::Tools);"""
if old not in s:
    raise SystemExit("launcher landscape home pattern not found in " + p)
s = s.replace(old, new, 1)
old = """  auto *terminal = AppCard(screen, 64, 884, page_width, LV_SYMBOL_EDIT, "Terminal",
                           "Run recovery commands in the built-in AERA shell.",
                           kAccent, [=] { callback(Action::kTerminal, context); },
                           false, true);
  AnimateEnter(files, 20, 14);
  AnimateEnter(store, 55, 14);
  AnimateEnter(terminal, 80, 14);"""
new = """  auto *terminal = AppCard(screen, 64, 884, app_card_width, LV_SYMBOL_EDIT, "Terminal",
                           "Run recovery commands in the built-in AERA shell.",
                           kAccent, [=] { callback(Action::kTerminal, context); },
                           false, true);
  auto *log_card = AppCard(screen, 64 + app_card_width + 40, 884, app_card_width, LV_SYMBOL_LIST,
                           "Recovery log", "Read output and troubleshoot operations.",
                           kAccent, [=] { callback(Action::kLogs, context); },
                           false, false, false, themed_art::Kind::Tools);
  AnimateEnter(files, 20, 14);
  AnimateEnter(store, 55, 14);
  AnimateEnter(terminal, 80, 14);
  AnimateEnter(log_card, 80, 14);"""
if old not in s:
    raise SystemExit("launcher portrait home pattern not found in " + p)
open(p, "w").write(s.replace(old, new, 1))
print("patched", p)

# Status-bar pull-down: quick Recovery log tile on every screen.
p = "AERA_16.0/bootable/recovery/aeraui/core/status_bar.cpp"
s = open(p).read()
old = "  lv_obj_t *shade_logcat = nullptr;\n  lv_obj_t *shade_logcat_detail = nullptr;\n"
new = "  lv_obj_t *shade_logcat = nullptr;\n  lv_obj_t *shade_logcat_detail = nullptr;\n  lv_obj_t *shade_recoverylog = nullptr;\n  lv_obj_t *shade_recoverylog_detail = nullptr;\n"
if old not in s:
    raise SystemExit("status struct pattern not found in " + p)
s = s.replace(old, new, 1)
old = """    state->shade_logcat = nullptr;
    state->shade_logcat_detail = nullptr;
"""
new = """    state->shade_logcat = nullptr;
    state->shade_logcat_detail = nullptr;
    state->shade_recoverylog = nullptr;
    state->shade_recoverylog_detail = nullptr;
"""
if old not in s:
    raise SystemExit("status clear pattern not found in " + p)
s = s.replace(old, new, 1)
old = """  } else if (target == state->shade_logcat) {
    RecoveryToggleDiagnosticLogging();
  } else if (target == state->shade_reboot) {"""
new = """  } else if (target == state->shade_logcat) {
    RecoveryToggleDiagnosticLogging();
  } else if (target == state->shade_recoverylog) {
    state->callback(Action::kLogs, state->context);
    return;
  } else if (target == state->shade_reboot) {"""
if old not in s:
    raise SystemExit("status click pattern not found in " + p)
s = s.replace(old, new, 1)
old = """  for (auto **tile : {&state->shade_wifi, &state->shade_mobile, &state->shade_rotation,
      &state->shade_flashlight, &state->shade_logcat, &state->shade_recorder,
      &state->shade_pc, &state->shade_reboot}) {"""
new = """  for (auto **tile : {&state->shade_wifi, &state->shade_mobile, &state->shade_rotation,
      &state->shade_flashlight, &state->shade_logcat, &state->shade_recoverylog,
      &state->shade_recorder, &state->shade_pc, &state->shade_reboot}) {"""
if old not in s:
    raise SystemExit("status tile delete pattern not found in " + p)
s = s.replace(old, new, 1)
old = '  add(&state->shade_logcat, &state->shade_logcat_detail, LV_SYMBOL_FILE, "Logcat");\n'
new = '  add(&state->shade_logcat, &state->shade_logcat_detail, LV_SYMBOL_FILE, "Logcat");\n  add(&state->shade_recoverylog, &state->shade_recoverylog_detail, LV_SYMBOL_LIST, "Recovery log");\n'
if old not in s:
    raise SystemExit("status add tile pattern not found in " + p)
s = s.replace(old, new, 1)
old = """  if (diagnostic.working) lv_obj_add_state(state->shade_logcat, LV_STATE_DISABLED);
  else lv_obj_remove_state(state->shade_logcat, LV_STATE_DISABLED);
"""
new = """  if (diagnostic.working) lv_obj_add_state(state->shade_logcat, LV_STATE_DISABLED);
  else lv_obj_remove_state(state->shade_logcat, LV_STATE_DISABLED);
  if (state->shade_recoverylog) {
    i18n::BindLabel(state->shade_recoverylog_detail, "View");
    StyleTile(state->shade_recoverylog, false);
  }
"""
if old not in s:
    raise SystemExit("status refresh pattern not found in " + p)
s = s.replace(old, new, 1)
old = """  for (auto *detail : {state->shade_wifi_detail, state->shade_mobile_detail, state->shade_rotation_detail,
      state->shade_flashlight_detail, state->shade_logcat_detail, state->shade_recorder_detail,
      state->shade_pc_detail, state->shade_reboot_detail}) {"""
new = """  for (auto *detail : {state->shade_wifi_detail, state->shade_mobile_detail, state->shade_rotation_detail,
      state->shade_flashlight_detail, state->shade_logcat_detail, state->shade_recoverylog_detail,
      state->shade_recorder_detail, state->shade_pc_detail, state->shade_reboot_detail}) {"""
if old not in s:
    raise SystemExit("status fit loop pattern not found in " + p)
s = s.replace(old, new, 1)
open(p, "w").write(s)
print("patched", p)
# Flash-image target list: OrangeFox-style. Only fstab/twrp.flags partitions
# with flashimg=1 are offered; drop AERA's extra super logical entries and the
# raw "every by-name block device" fallback (abl/xbl/tz/... are not targets).
p = "AERA_16.0/bootable/recovery/aeraui/platform/aera_backend.cpp"
s = open(p).read()
old = '  const auto flashable = RecoveryVolumes("aera_flashimg");\n'
new = '  const auto flashable = RecoveryVolumes("flashimg");\n'
if old not in s:
    raise SystemExit("flashimg list pattern not found in " + p)
s = s.replace(old, new, 1)
old = "  auto physical = images::PhysicalTargets(blocks, represented);\n"
new = "  std::vector<Volume> physical;  // raw by-name fallback disabled (miatoll)\n"
if old not in s:
    raise SystemExit("PhysicalTargets pattern not found in " + p)
open(p, "w").write(s.replace(old, new, 1))
print("patched", p)

p = "AERA_16.0/system/core/mkbootfs/mkbootfs.cpp"
s = open(p).read()
old = """    if (S_ISREG(s->st_mode) || S_ISDIR(s->st_mode) || S_ISLNK(s->st_mode)) {
        s->st_rdev = 0;
    }
}"""
new = """    // AERA recovery ships busybox, bash, magiskboot, zip, zstd and other helpers
    // in /sbin. The compiled-in fs_config table has no /sbin rule and defaults
    // unmatched files to 0644; force 0755 so they are executable in the ramdisk.
    if (!strcmp(path, "sbin") || strncmp(path, "sbin/", 5) == 0) {
        s->st_uid = 0;
        s->st_gid = 0;
        s->st_mode = (s->st_mode & S_IFMT) | 0755;
    }
    if (S_ISREG(s->st_mode) || S_ISDIR(s->st_mode) || S_ISLNK(s->st_mode)) {
        s->st_rdev = 0;
    }
}"""
if old not in s:
    raise SystemExit("mkbootfs fix_stat pattern not found in " + p)
open(p, "w").write(s.replace(old, new, 1))
print("patched", p)

