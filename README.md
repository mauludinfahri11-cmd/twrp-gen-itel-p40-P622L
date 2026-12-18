# TWRP Device Tree — itel P40 (P662L, Unisoc SC9863A)

Target: `vendor_boot.img` v4 (page 4096, 64 MiB) dengan **platform ramdisk stock dipertahankan byte-per-byte**
(fragmen type 1) + **recovery ramdisk TWRP** (fragmen type 2 `recovery`). Perangkat A/B (slot `_a`), **tanpa partisi
recovery**; `boot.img` dan `vbmeta` tidak diubah. Source: branch `twrp-12.1`, produk `twrp_P662L-eng`.

* Metode, bukti, dan register risiko: `tools/vendorboot/README.md`
* Petunjuk uji aman: `tools/vendorboot/PETUNJUK-UJI.md`
* Build: Actions → **Build TWRP 12.1 - itel P40 P662L** (`workflow_dispatch`). Alur: preflight ramdisk stock →
  sync → build `vendorbootimage` → `vendorboot.py pack` → `vendorboot.py validate` (gagal bila ada FAIL) →
  SHA-256 → artifact. Workflow tidak pernah melakukan flashing.
* `prebuilt/vendor_ramdisk_stock.cpio.lz4` adalah platform fragment stock (SHA-256 `45ac3e9a…49ee5`) dan
  dirakit ke image akhir oleh tahap packaging (bukan oleh build AOSP). `recovery/root/first_stage_ramdisk`
  sengaja tidak ada: disediakan ramdisk stock.
* `recovery/root/system/etc/recovery.fstab` identik fstab recovery stock; `twrp.fstab` memakai `by-name` + `slotselect`.

---

This tree was generated from a stock Android 12
Unisoc `vendor_boot` image. Build it with the `twrp-12.1`
source branch and lunch target `twrp_P662L-eng`.

The stock DTB, kernel modules, recovery init/ueventd files, SELinux context
files, and vendor runtime are retained under `recovery/root`.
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
