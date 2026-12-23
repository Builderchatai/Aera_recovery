#!/usr/bin/env python3
"""Unpack the kernel and ramdisk of a header v2 recovery image: IMAGE OUTDIR."""
import pathlib
import struct
import subprocess
import sys

img = pathlib.Path(sys.argv[1]).read_bytes()
out = pathlib.Path(sys.argv[2])
if img[:8] != b"ANDROID!":
    raise SystemExit("not an Android boot image")
kernel, _, ramdisk, _, second, _, _, page, version = struct.unpack("<9I", img[8:44])
dtbo, = struct.unpack("<I", img[1632:1636])
dtb, = struct.unpack("<I", img[1648:1652])
print(f"header v{version}: kernel {kernel}, ramdisk {ramdisk}, dtbo {dtbo}, dtb {dtb}")
if version != 2 or not (kernel and ramdisk and dtbo and dtb):
    raise SystemExit("miatoll needs a header v2 image with kernel, ramdisk, dtbo and dtb")
offset = page + (kernel + page - 1) // page * page
data = img[offset:offset + ramdisk]
for magic, command in ((b"\x1f\x8b", ["gzip", "-dc"]), (b"\x02\x21\x4c\x18", ["lz4", "-dc"]),
                       (b"\x04\x22\x4d\x18", ["lz4", "-dc"]), (b"\xfd7zXZ\0", ["xz", "-dc"]),
                       (b"\x5d\0\0", ["xz", "--format=lzma", "-dc"])):
    if data.startswith(magic):
        break
else:
    raise SystemExit("unknown ramdisk compression")
cpio = subprocess.run(command, input=data, stdout=subprocess.PIPE).stdout
root = out / "root"
root.mkdir(parents=True, exist_ok=True)
subprocess.run(["cpio", "-idm", "--no-absolute-filenames", "--quiet"], input=cpio, cwd=root)
(out / "kernel").write_bytes(img[page:page + kernel])
