#!/usr/bin/env bash
# Copyright (C) 2026 AERA Recovery Project contributors
# SPDX-License-Identifier: Apache-2.0
#
# Build the FBEv2 recovery kernel: Erabous 4.14 plus the FT8756 touchscreen
# driver, minus KernelSU. Usage: kernel/build.sh OUTPUT_DIR
set -Eeuo pipefail

KERNEL_REPO=https://github.com/Nihal-live/Erabous_Kernel.git
KERNEL_COMMIT=a08be347d99f1838864b6903046805496a9fae09
PORT_REPO=https://github.com/Nihal-live/OrangeFox-Action-Builder.git
PORT_COMMIT=8dfc93f73e247103ff121e6f64c44f620787b608
NEUTRON_TAG=06092026

here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"
output=$(cd "$1" && pwd)
work=${KERNEL_WORK:-$PWD/kernel-work}
mkdir -p "$work"

fetch() { # repo commit directory
  git init -q "$3"
  git -C "$3" fetch -q --depth 1 "$1" "$2"
  git -C "$3" checkout -q FETCH_HEAD
}

toolchain="$work/neutron"
if [ ! -x "$toolchain/bin/clang" ]; then
  mkdir -p "$toolchain"
  curl -fL --retry 5 --retry-delay 5 -o "$work/neutron.tar.zst" \
    "https://github.com/Neutron-Toolchains/clang-build-catalogue/releases/download/$NEUTRON_TAG/neutron-clang-$NEUTRON_TAG.tar.zst"
  tar --use-compress-program=unzstd -xf "$work/neutron.tar.zst" -C "$toolchain"
  rm -f "$work/neutron.tar.zst"
  if [ ! -x "$toolchain/bin/clang" ]; then
    toolchain=$(dirname "$(dirname "$(find "$toolchain" -maxdepth 4 -type f -path '*/bin/clang*' | head -1)")")
  fi
fi
"$toolchain/bin/clang" --version | head -1
export PATH="$toolchain/bin:$PATH"

fetch "$KERNEL_REPO" "$KERNEL_COMMIT" "$work/src"
fetch "$PORT_REPO" "$PORT_COMMIT" "$work/port"
cd "$work/src"
bash "$work/port/ports/yuki-touchscreen/install.sh" "$PWD"

# Recovery does not use WLAN IPA offload. Without this, qcacld fails its IPA/WLAN
# SMMU equality check (-14) while ipa_fws is offline.
hdd=drivers/staging/qcacld-3.0/core/hdd/src/wlan_hdd_driver_ops.c
sed -i 's/cds_smmu_mem_map_setup(qdf_dev, ucfg_ipa_is_present())/cds_smmu_mem_map_setup(qdf_dev, false)/' "$hdd"
grep -q 'cds_smmu_mem_map_setup(qdf_dev, false)' "$hdd"

python3 "$here/apply.py"
grep -q 'fall back to SSR' techpack/audio/4.0/dsp/audio_notifier.c
grep -q 'kgsl_iommu_global_slot_reuse' drivers/gpu/msm/kgsl_iommu.c

# KernelSU is an external checkout; drop its hooks instead of fetching it.
sed -i '/^[[:space:]]*source "drivers\/kernelsu\/Kconfig"[[:space:]]*$/d' drivers/Kconfig
sed -i '/CONFIG_KSU.*kernelsu/d' drivers/Makefile

make_kernel() {
  make O=out ARCH=arm64 LLVM=1 LLVM_IAS=1 CC="${CCACHE:+$CCACHE }clang" \
    HOSTCC=clang HOSTCXX=clang++ LD=ld.lld AR=llvm-ar NM=llvm-nm \
    OBJCOPY=llvm-objcopy OBJDUMP=llvm-objdump READELF=llvm-readelf \
    STRIP=llvm-strip OBJSIZE=llvm-size CLANG_TRIPLE=aarch64-linux-gnu- \
    CROSS_COMPILE=aarch64-linux-gnu- CONFIG_NO_ERROR_ON_MISMATCH=y "$@"
}

make_kernel vendor/xiaomi/miatoll_defconfig
./scripts/config --file out/.config \
  --enable TOUCHSCREEN_COMMON --enable TOUCHSCREEN_FTS_SPI \
  --disable TOUCHSCREEN_NT36xxx_HOSTDL_SPI --disable TOUCHSCREEN_AAABBB_TOUCHFEATURE \
  --enable EROFS_FS --enable EROFS_FS_XATTR --enable EROFS_FS_POSIX_ACL \
  --enable EROFS_FS_SECURITY --enable EROFS_FS_ZIP \
  --enable RD_GZIP --enable RD_BZIP2 --enable RD_LZMA --enable RD_XZ \
  --enable RD_LZO --enable RD_LZ4 --enable HZ_300 \
  --enable IOSCHED_DEADLINE --enable DEFAULT_DEADLINE --disable DEFAULT_NOOP \
  --disable DEFAULT_CFQ --set-str DEFAULT_IOSCHED deadline \
  --enable CPU_FREQ_GOV_SCHEDUTIL --enable CPU_FREQ_DEFAULT_GOV_SCHEDUTIL \
  --enable CPU_FREQ_GOV_PERFORMANCE --disable CPU_FREQ_DEFAULT_GOV_PERFORMANCE \
  --enable BLK_WBT --enable BLK_DEV_THROTTLING --disable KSU --disable KSU_SUSFS \
  --enable DEBUG_INFO_DWARF4 --disable DEBUG_INFO_DWARF5
make_kernel olddefconfig

for option in TOUCHSCREEN_FTS_SPI EROFS_FS EROFS_FS_ZIP RD_GZIP RD_LZMA RD_XZ RD_LZ4 \
    CPU_FREQ_DEFAULT_GOV_SCHEDUTIL DEFAULT_DEADLINE BLK_WBT_SQ FAKE_UNAME_5_15 \
    QCOM_KGSL ION FW_LOADER_USER_HELPER_FALLBACK; do
  grep -qx "CONFIG_$option=y" out/.config || {
    echo "::error::CONFIG_$option is not set in the final kernel config"; exit 1; }
done
if grep -Eq '^CONFIG_KSU(_[A-Z0-9_]+)?=(y|m)$' out/.config; then
  echo "::error::KernelSU is still enabled"; exit 1
fi

if ! make_kernel -j"$(nproc)" Image.gz-dtb > "$work/build.log" 2>&1; then
  grep -nE 'error:|undefined reference|No rule to make target|Error [0-9]+' "$work/build.log" |
    tail -20 | sed 's/^/::error title=Kernel::/'
  tail -40 "$work/build.log"
  exit 1
fi
cp -v out/arch/arm64/boot/Image.gz-dtb out/.config "$output/"
mv "$output/.config" "$output/config"
