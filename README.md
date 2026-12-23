# AERA Recovery for miatoll

Device tree, kernel recipe and patches that build
[AERA Recovery](https://github.com/AERA-Recovery) 16.0 for the Xiaomi miatoll
family (curtana, joyeuse, excalibur, gram; SM7125, 128 MiB A-only recovery).

Nothing in this tree is confirmed on a phone unless a commit says so.

## Build

GitHub Actions, *Build AERA Recovery (miatoll)*. Choose the variant that matches
the installed ROM: `FBEv2` (default) or `FBEv1`. The artifact contains the image,
its SHA-256, the build log and the image check. Pushes to `main` and `arena/**`
build FBEv2.

## Audio

`aera-audio-bridge` plays the sound of AERA plugins on the phone speaker. AERA
starts it together with a plugin. The first stream boots the audio DSP; until the
sound card is ready, audio is dropped at normal speed so that plugins keep
running. After a failure sound stays off until the next reboot, or until
`/tmp/.aera-adsp-unavailable` is deleted.

    aera-audio-bridge --test    # two second tone, no plugin needed
    grep aera-audio /tmp/recovery.log

A plugin that stops by itself leaves a line with its exit code:

    grep 'AERA plugin' /tmp/recovery.log


## Landscape and media storage

Landscape works with the software renderer too: `patch_ui.py` turns the picture
while copying it to the screen. AERA itself only does this on the GPU path.

The microSD card is mounted at `/external_sd` (`/sdcard1` is a link to it),
because that is the path the AERA plugins use. AERA Media also lists the card and
USB storage: files at the top level and in `Music`, `Movies`, `Download`, `DCIM`
and `AERA`. The storage must be mounted before AERA Media is opened, and the list
stops at 400 files, internal storage first.

## Decryption

The image reports version 99.87.36 and security patch 2099-12-31, because
Keymaster refuses keys made under a newer version than the one that is running.
At boot `prepdecrypt.sh` replaces both with the values of the installed ROM. For
FBEv2, the `/data` flags come from the fstab of the ROM; the fstab in this tree is
the fallback.

## GPU

A normal boot does not touch the GPU; the UI uses the software renderer. Opening
the browser plugin starts the kernel GPU driver, because the browser needs it.

GPU rendering of the UI is experimental:

    aera-gpu.sh test       # check the GPU stack, the running UI is not changed
    aera-gpu.sh enable     # run the test, then use the GPU from the next boot on
    aera-gpu.sh disable    # back to software from the next boot on

If two boots of a build do not get a picture on the screen with the GPU, the next
one uses the software renderer. This does not add hardware video decoding.

## Layout

| Path | Content |
| --- | --- |
| `recovery/root` | files copied into the ramdisk: init scripts, Wi-Fi, GPU |
| `recovery/FBEv1`, `recovery/FBEv2` | fstab and flags of each encryption variant |
| `prebuilt` | firmware, vendor daemons and libraries, FBEv1 kernel |
| `kernel` | FBEv2 kernel recipe with pinned sources |
| `tools` | patches for the AERA source, image unpacker and image check |
| `reference` | files recovered from earlier images, not used by the build |
