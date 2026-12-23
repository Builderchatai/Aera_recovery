#!/usr/bin/env python3
# Copyright (C) 2026 AERA Recovery Project contributors
# SPDX-License-Identifier: Apache-2.0
"""Static checks of an unpacked recovery ramdisk: check_image.py ROOT

1. Files of the last known image that are now missing.
2. Shared libraries and symbols that the device daemons and the GPU stack need.
   A missing one means a daemon that dies at start on the phone.
3. Properties for decryption, and init services without a program.
"""
import os
import pathlib
import re
import subprocess
import sys

root = pathlib.Path(sys.argv[1])
here = pathlib.Path(__file__).parent
errors = []

GPU = ["system/gpu/lib64", "system/gpu/lib64/egl", "system/gpu/lib64/hw"]
BASE = ["system/lib64", "vendor/lib64", "vendor/lib64/hw", "sbin"]
# (binary, library search order)
TARGETS = [(f, BASE) for f in (
    "system/bin/recovery", "system/bin/wpa_supplicant", "vendor/bin/cnss-daemon",
    "system/bin/tftp_server", "system/bin/rmt_storage", "system/bin/pd-mapper",
    "system/bin/qrtr-ns", "system/bin/aera-audio-bridge", "system/bin/keystore2",
    "system/bin/qseecomd", "system/bin/android.hardware.keymaster@4.1-service-qti",
    "system/bin/android.hardware.gatekeeper@1.0-service-qti",
    "system/bin/vndservicemanager")]
TARGETS += [("system/gpu/bin/hw/vendor.qti.hardware.display.allocator-service", GPU + BASE),
            ("system/bin/aera-gpu-probe", GPU + BASE)]
TARGETS += [(f"system/gpu/lib64/{lib}", GPU + BASE) for lib in (
    "egl/libEGL_adreno.so", "egl/libGLESv2_adreno.so", "egl/eglSubDriverAndroid.so",
    "hw/gralloc.msmnile.so", "hw/android.hardware.graphics.mapper@4.0-impl-qti-display.so",
    "hw/android.hardware.graphics.mapper@3.0-impl-qti-display.so", "libnativewindow.so",
    "libllvm-glnext.so")]
REQUIRED = """init.recovery.gpu.rc init.recovery.wifi.rc init.recovery.qcom.rc
system/bin/aera-gpu.sh system/bin/aera-gpu-hold.sh system/bin/aera-wlan.sh
system/bin/aera-modem.sh system/bin/aera-audio-null-bridge system/bin/aera-browser-jail
system/etc/recovery.fstab system/etc/twrp.flags vendor/etc/wifi/wpa_supplicant.conf
vendor/firmware/a615_zap.mdt vendor/firmware/a618_gmu.bin vendor/firmware/a630_sqe.fw
vendor/firmware/wlan/qca_cld/WCNSS_qcom_cfg.ini""".split()


def readelf(flag, path):
    return subprocess.run(["readelf", "-W", flag, str(path)], capture_output=True,
                          text=True).stdout


def real(path):
    """Resolve symlinks inside the ramdisk."""
    for _ in range(10):
        full = root / path
        if not full.is_symlink():
            return full if full.is_file() else None
        target = os.readlink(full)
        path = target.lstrip("/") if target.startswith("/") else \
            os.path.normpath(os.path.join(os.path.dirname(path), target))
    return None


cache = {}


def info(path):
    if path not in cache:
        needed = re.findall(r"\(NEEDED\).*\[(.*?)\]", readelf("-d", path))
        defined, undefined = set(), set()
        for line in readelf("--dyn-syms", path).splitlines():
            # IFUNC symbols (memcpy, strlen, ... in bionic) have a type column
            # with a space in it, which would shift the columns after it.
            part = line.replace("<OS specific>: ", "OS").split()
            if len(part) < 8 or not part[0].endswith(":"):
                continue
            name = part[7].split("@")[0]
            if part[6] == "UND":
                if part[4] != "WEAK":
                    undefined.add(name)
            else:
                defined.add(name)
        cache[path] = needed, defined, undefined
    return cache[path]


def check(target, search):
    start = real(target)
    if start is None:
        errors.append(f"missing: {target}")
        return
    loaded, queue = {}, [(target, start)]
    while queue:
        name, path = queue.pop(0)
        if name in loaded:
            continue
        loaded[name] = path
        for lib in info(path)[0]:
            if lib in loaded:
                continue
            found = next((p for d in search if (p := real(f"{d}/{lib}"))), None)
            if found:
                queue.append((lib, found))
            else:
                errors.append(f"{target}: {path.name} needs missing {lib}")
                loaded[lib] = None
    paths = [p for p in loaded.values() if p]
    defined = set().union(*(info(p)[1] for p in paths)) | {"dl_iterate_phdr"}
    for path in paths:
        lost = sorted(info(path)[2] - defined)
        if lost:
            errors.append(f"{target}: {path.name} has unresolved {', '.join(lost[:6])}"
                          + (f" (+{len(lost) - 6})" if len(lost) > 6 else ""))


# Values that decryption and formatting /data depend on (see BoardConfig.mk).
props = "\n".join(p.read_text(errors="replace")
                  for f in ("prop.default", "default.prop") if (p := real(f)))
for prop in ("ro.build.version.security_patch=2099-12-31",
             "ro.build.version.release=99.87.36",
             "external_storage.casefold.enabled=1"):
    if not re.search("^" + re.escape(prop) + "$", props, re.M):
        errors.append(f"property not set: {prop}")

# init services whose program is not in the image
orphans = []
for rc in sorted([*root.glob("*.rc"), *root.glob("system/etc/init/**/*.rc")]):
    for service, program in re.findall(r"^service\s+(\S+)\s+/(\S+)", rc.read_text(errors="replace"), re.M):
        if real(program) is None:
            orphans.append(f"{service} (/{program}) in {rc.relative_to(root)}")
if orphans:
    print("::notice title=Services without a program::" + "%0A".join(orphans))

for name in REQUIRED:
    if real(name) is None:
        errors.append(f"missing: {name}")
for target, search in TARGETS:
    check(target, search)

known = (here / "expected-files.txt").read_text().split("\n")
gone = [f for f in known if f and not os.path.lexists(root / f)]
for name in gone[:60]:
    print("gone since the previous image:", name)
print(f"{len(gone)} files gone, {len(errors)} errors")
for error in errors:
    print("error:", error)
if errors:
    # GitHub shows only ten annotations per step, so put all of them in one.
    print("::error title=Image check::" + "%0A".join(errors))
sys.exit(1 if errors else 0)
