# Petunjuk uji aman — itel P662L (slot aktif `_a`, tanpa partisi recovery)

Prinsip: hanya `vendor_boot_a` (mmcblk0p42) yang boleh disentuh. **Jangan** flash `boot`, `vbmeta`, atau mengganti slot aktif.
Image dari CI hanya boleh dipakai bila job **hijau** dan `validation_report.md` berstatus PASS / PASS-with-warnings (tanpa FAIL).
PASS bersifat struktural dan **bukan bukti image akan boot**. Keputusan flashing sepenuhnya ada pada Anda.

## A. Sebelum apa pun (tanpa risiko, dari Android yang normal)
1. Verifikasi artifact: `sha256sum -c vendor_boot.img.sha256`; ukuran harus tepat 67108864 byte.
2. Simpan cadangan: `vendor_boot_a_stock.img` (SHA-256 harus `9d88404c69954c87473fcde5dd3cc48c0db4d9cc390a7eba84d16ffec821e676`)
   dan siapkan jalur pemulihan BROM + firmware stock yang pernah berhasil.
3. Cek status bootloader (bila properti tersedia): `getprop ro.boot.verifiedbootstate`, `ro.boot.flash.locked`,
   `ro.boot.vbmeta.device_state`, `ro.boot.slot_suffix` (harus `_a`). Bila bootloader **terkunci/green**, image
   dengan footer non-OEM kemungkinan besar ditolak: jangan lanjut; membuka kunci adalah keputusan terpisah (menghapus data).
4. Cocokkan pemetaan (bila bisa dibaca): `ls -l /dev/block/by-name | grep -E "boot|vbmeta"` →
   boot_a=p40, boot_b=p41, vendor_boot_a=p42, vendor_boot_b=p43, vbmeta_a=p50, vbmeta_b=p51. Bila berbeda, **berhenti**.

## B. Uji 1 — image kontrol (isi = stock, hanya footer AVB berbeda)
Flash `vendor_boot_control_platform_only.img` ke `vendor_boot_a`, reboot normal.
* Android normal → footer tidak diblokir; lanjut ke Uji 2.
* Macet di logo → verifikasi AVB memblokir **terlepas dari isi ramdisk**. Kembalikan stock, **berhenti**.
  Langkah berikutnya (mis. flag vbmeta / penandatanganan) butuh bukti dan keputusan Anda; tidak dilakukan di sini.

## C. Uji 2 — kandidat TWRP (hanya bila Uji 1 lulus)
Flash `vendor_boot.img` ke `vendor_boot_a`.
1. Reboot normal → harus masuk Android. Gagal (padahal kontrol lulus) → penyebab ada di fragmen recovery/ukuran/penanganan fragmen; kembalikan stock.
2. Reboot ke recovery (`adb reboot recovery`) → harus tampil TWRP. Bila tampil recovery stock, bootloader tidak memuat fragmen type 2;
   bila layar hitam, kumpulkan `adb logcat`/`dmesg` bila bisa.

## D. Pemulihan
Flash `vendor_boot_a_stock.img` ke `vendor_boot_a`. Bila perangkat tidak bisa masuk fastboot: BROM seperti sebelumnya.
