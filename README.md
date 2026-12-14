# TWRP Device Tree for itel P662L

This tree was generated from a stock Android 12
Unisoc `vendor_boot` image. Build it with the `twrp-12.1`
source branch and lunch target `twrp_P662L-eng`.

The stock DTB, first-stage fstab, kernel modules, recovery init/ueventd files,
SELinux context files, and vendor runtime are retained under `recovery/root`
and copied to `vendor_ramdisk`.
The generated image is `vendor_boot.img`; keep the stock `boot.img` in place.

`prebuilt/sourcecode` contains the source overlay required for decryption.
Run `./patch.sh` from that directory before building; it backs up each replaced
source file to `original`. Run `./recovery.sh` to restore those originals.

This image carries the stock vendor SELinux policy. The optional helper in
`tools/` can rebuild it from `prebuilt/sepolicy.stock`; however, with host
libsepol 3.5 the helper fails to serialize this policy (`Invalid permissive
type`). The GitHub Actions workflow therefore retains the tracked
`recovery/root/sepolicy` unchanged. `recovery/root/init.custom.rc` remains part
of the recovery ramdisk.
This device uses the SC27XX input vibrator overlay.

## GitHub Actions build

Run **Build TWRP 12.1 - itel P40 P662L** from the Actions tab with
`workflow_dispatch`. The workflow syncs the `twrp-12.1` source, applies the
decryption source overlay, and builds only `vendor_boot.img`. It verifies the
vendor boot magic, header version, and 64 MiB size limit before uploading the
image as an artifact. It does not flash any partition; keep the stock
`boot.img` in place.
