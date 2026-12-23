#!/system/bin/sh
# Copyright (C) 2026 AERA Recovery Project contributors
# SPDX-License-Identifier: Apache-2.0
#
# Adreno 618 bring-up for miatoll. Started by the UI engine (ctl.start
# aera-gpu), which waits for aera.gpu.state to become "ready" or "off" and uses
# the software renderer for anything other than "ready".
#
#   start    boot the zap shader, bring up kgsl, start the gralloc allocator and
#            test the whole EGL + gralloc path in a separate process
#   confirm  the UI presented a GPU frame: forget earlier failed attempts
#   reset    forget failed attempts so that the next boot tries the GPU again
#
# Why the allocator matters: the vendor VINTF manifest declares
# android.hardware.graphics.allocator, and HIDL getService() waits forever for a
# declared service that never registers. Loading Adreno/gralloc libraries
# without this service therefore hangs on the Mi logo.
#
# Nothing global changes until the probe has passed: the graphics libraries live
# in /system/gpu and are only linked into /system/lib64 on success.
LOG=/tmp/recovery.log
STACK=/system/gpu
FW=/vendor/firmware
FW_PATH=/sys/module/firmware_class/parameters/path
GUARD_MNT=/tmp/.aera-gpu-guard
GUARD=$GUARD_MNT/.aera-gpu-attempt
PROBE_LD=$STACK/lib64:$STACK/lib64/egl:$STACK/lib64/hw:/system/lib64:/vendor/lib64
# Written by the build. ro.build.date.utc is not usable: AERA resets it.
BUILD_ID="$(cat /system/etc/aera-miatoll-build 2>/dev/null || echo local)"
MAX_TRIES=2

log() {
    echo "I:aera-gpu: [$(cut -d' ' -f1 /proc/uptime)] $*" >> $LOG
}

# The guard has to survive a hard hang plus reboot, so it lives on a real
# partition that recovery can write without decrypting /data.
guard_open() {
    mkdir -p $GUARD_MNT
    for part in cache metadata; do
        mount -t ext4 -o rw,nosuid,nodev,noatime \
            /dev/block/bootdevice/by-name/$part $GUARD_MNT 2>/dev/null || continue
        if touch $GUARD_MNT/.aera-gpu-rw 2>/dev/null; then
            rm -f $GUARD_MNT/.aera-gpu-rw
            return 0
        fi
        umount $GUARD_MNT 2>/dev/null
    done
    return 1
}

guard_close() {
    sync
    umount $GUARD_MNT 2>/dev/null
}

guard_clear() {
    guard_open || return 1
    rm -f $GUARD
    guard_close
}

# guard_stage <kgsl|ui>: how far this attempt got, for the next boot.
guard_stage() {
    guard_open || return 1
    echo "$BUILD_ID $1 $TRY" > $GUARD
    guard_close
}

off() {
    log "software renderer: $*"
    setprop aera.gpu.state off
}

zap_state() {
    for d in /sys/bus/msm_subsys/devices/subsys*; do
        if [ "$(cat $d/firmware_name 2>/dev/null)" = a615_zap ] ||
           [ "$(cat $d/name 2>/dev/null)" = a615_zap ]; then
            cat $d/state 2>/dev/null
            return 0
        fi
    done
    return 1
}

# kgsl also serves the browser plugin's own Mesa/Turnip driver, so this part is
# useful even when the UI ends up on the software renderer.
start_kgsl() {
    if [ ! -f $FW/a615_zap.mdt ] || [ ! -e /dev/subsys_a615_zap ]; then
        log "zap shader firmware or /dev/subsys_a615_zap missing"
        return 1
    fi

    # Point the kernel loader at the ramdisk copy while the zap, GMU and SQE
    # images are requested, then restore it: Wi-Fi and audio use it as well.
    local saved
    saved="$(cat $FW_PATH 2>/dev/null)"
    printf '%s' "$FW" > $FW_PATH 2>/dev/null

    setprop ctl.start aera-gpu-hold
    local i=0
    while [ $i -lt 50 ] && [ "$(zap_state)" != ONLINE ]; do
        sleep 0.2
        i=$((i + 1))
    done
    log "a615_zap state=$(zap_state)"

    # kgsl normally deferred at boot. Only bind it when it is not bound yet:
    # unbinding a working GPU is an avoidable way to break it.
    local drv=/sys/bus/platform/drivers/kgsl-3d
    local dev=5000000.qcom,kgsl-3d0
    if [ ! -e $drv/$dev ] && [ -w $drv/bind ]; then
        echo $dev > $drv/bind 2>/dev/null || log "kgsl bind failed"
    fi
    i=0
    while [ $i -lt 25 ] && [ ! -e /dev/kgsl-3d0 ]; do
        sleep 0.2
        i=$((i + 1))
    done
    local ok=1
    if [ -e /dev/kgsl-3d0 ]; then
        chmod 0666 /dev/kgsl-3d0 /dev/ion 2>/dev/null
        # The first open boots the GMU and loads GMU/SQE firmware; do it while
        # the loader still points at the right directory.
        timeout -s KILL 10 sh -c 'exec 3<>/dev/kgsl-3d0' 2>> $LOG && ok=0
        log "kgsl model=$(cat /sys/class/kgsl/kgsl-3d0/gpu_model 2>/dev/null) open=$ok"
    else
        log "/dev/kgsl-3d0 did not appear"
    fi
    printf '%s' "$saved" > $FW_PATH 2>/dev/null
    [ $ok = 0 ] || dmesg 2>/dev/null | grep -iE 'kgsl|gmu|zap|a6xx' | tail -40 >> $LOG
    return $ok
}

link_dir() {
    mkdir -p "$2"
    for lib in "$1"/*; do
        [ -f "$lib" ] && ln -sf "$lib" "$2/${lib##*/}"
    done
}

start_gpu() {
    [ -n "$(getprop aera.gpu.state)" ] && exit 0
    if [ ! -d $STACK/lib64 ]; then
        off "no graphics stack in this image"
        return
    fi
    if ! guard_open; then
        off "no writable cache/metadata partition for the hang guard"
        return
    fi
    local id stage tries
    read id stage tries < $GUARD 2>/dev/null
    guard_close
    [ "$id" = "$BUILD_ID" ] || { stage=none; tries=0; }
    if [ "${tries:-0}" -ge $MAX_TRIES ]; then
        off "$tries GPU starts of this build failed at '$stage' ('aera-gpu.sh reset' to retry)"
        # Plugins can still use kgsl when only the UI stack was at fault.
        [ "$stage" = ui ] && start_kgsl
        return
    fi
    TRY=$((${tries:-0} + 1))

    guard_stage kgsl
    if ! start_kgsl; then
        off "kgsl is unavailable"
        return
    fi
    guard_stage ui

    [ -n "$(getprop ro.hardware.egl)" ] || setprop ro.hardware.egl adreno
    [ -n "$(getprop ro.hardware.gralloc)" ] || setprop ro.hardware.gralloc msmnile
    mkdir -p /data/vendor/gpu /data/misc/gpu 2>/dev/null
    chmod 0777 /data/vendor/gpu /data/misc/gpu 2>/dev/null

    # mkbootfs gives files outside the standard bin directories mode 0644.
    chmod 0755 $STACK/bin/hw/*
    # hw_get_module() and HIDL passthrough only look in fixed vendor paths.
    # These add new files; no existing library is replaced yet.
    link_dir $STACK/lib64/egl /vendor/lib64/egl
    link_dir $STACK/lib64/hw /vendor/lib64/hw
    local i=0
    while [ $i -lt 25 ] && [ "$(getprop hwservicemanager.ready)" != true ]; do
        sleep 0.2
        i=$((i + 1))
    done
    setprop ctl.start aera-gralloc
    i=0
    while [ $i -lt 25 ] && [ "$(getprop init.svc.aera-gralloc)" != running ]; do
        sleep 0.2
        i=$((i + 1))
    done

    LD_LIBRARY_PATH=$PROBE_LD timeout -s KILL 15 \
        /system/bin/aera-gpu-probe >> $LOG 2>&1
    local rc=$?
    log "probe exit=$rc allocator=$(getprop init.svc.aera-gralloc)"
    if [ $rc != 0 ]; then
        setprop ctl.stop aera-gralloc
        logcat -d -t 400 2>/dev/null | \
            grep -iE 'adreno|gralloc|egl|kgsl|allocator|mapper|linker' | tail -60 >> $LOG
        dmesg 2>/dev/null | grep -iE 'kgsl|gmu|smmu|iommu' | tail -30 >> $LOG
        off "the GPU probe failed"
        return
    fi

    # The UI process resolves /system/lib64 first, so expose the matching set.
    link_dir $STACK/lib64 /vendor/lib64
    link_dir $STACK/lib64 /system/lib64
    log "GPU ready"
    setprop aera.gpu.state ready
}

case "$1" in
    start) start_gpu ;;
    confirm) guard_clear && log "first GPU frame is on screen" ;;
    reset) guard_clear && echo "GPU will be tried again on the next boot" ;;
    *) echo "usage: $0 start|confirm|reset" >&2; exit 2 ;;
esac
