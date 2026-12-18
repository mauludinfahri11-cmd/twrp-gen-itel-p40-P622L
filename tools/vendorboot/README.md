# vendor_boot v4 untuk itel P40 (P662L) — platform stock + recovery TWRP

Tooling ini merakit dan memvalidasi `vendor_boot.img` dengan susunan:

| # | Fragmen | type | nama | isi |
|--|--|--|--|--|
| 0 | platform | 1 (PLATFORM) | *(kosong)* | `prebuilt/vendor_ramdisk_stock.cpio.lz4` — **byte-identik stock** (SHA-256 `45ac3e9a…49ee5`) |
| 1 | recovery | 2 (RECOVERY) | `recovery` | recovery ramdisk TWRP hasil `mka vendorbootimage` |

Header, DTB, cmdline, load address, page size = stock (`stock_reference.json`).
Footer AVB: hash footer untuk partisi `vendor_boot` 64 MiB, algoritma NONE (kunci OEM tidak tersedia).

## Mengapa ada tahap packaging pasca-build
Makefile AOSP 12.1 (`core/Makefile`) selalu membuat platform fragment dari `vendor_ramdisk/`
(`--vendor_ramdisk $(INTERNAL_VENDOR_RAMDISK_TARGET)`). Hanya fragmen **tambahan** yang bisa memakai
`BOARD_VENDOR_RAMDISK_FRAGMENT.*.PREBUILT`; platform fragment tidak bisa diganti prebuilt. Maka:
`mka vendorbootimage` → ambil fragmen recovery → `mkbootimg` resmi merakit image akhir.
Uji reproduksi: dengan parameter stock, `mkbootimg` 12.1 menghasilkan **19.615.744 byte pertama yang
identik 100%** dengan vendor_boot stock (header + platform + DTB + tabel).

## Bukti dari file stock (bukan dugaan)
* Platform ramdisk stock (650 entri) **sudah berisi recovery stock + `first_stage_ramdisk/`**: `/init`,
  `system/bin/{init,recovery,fastbootd,adbd}`, `res/images`, dan 31 file first-stage (linker, e2fsck,
  snapuserd, libc/libbase/…, 13 fstab ber-flag `avb=`/`avb_keys=`). Seluruh ELF userspace = **ELF32/ARM** (104 file);
  hanya modul kernel `.ko` ELF64/AArch64 → recovery wajib **`TARGET_ARCH := arm`**.
* Build kedua: platform fragment 192 entri (tanpa helper first-stage, fstab tanpa `avb`), recovery fragment
  3770 entri ELF32 self-contained (0 soname hilang), footer AVB **unsigned** (stock: SHA256_RSA4096, key sha1 `d420cdc2…`).
* Recovery build kedua membawa `first_stage_ramdisk/fstab.*` tanpa AVB. Bila bootloader menyatukan semua
  fragmen, file ini **menimpa** fstab stock → dibuang (tree + sanitasi packaging + gate validator R05).

Mekanisme AOSP 12.1 yang dibaca dari source (`init/first_stage_init.cpp`, `first_stage_mount.cpp`, `fs_mgr.cpp`):
`androidboot.force_normal_boot=1` → `SwitchRoot("/first_stage_ramdisk")`; tanpa flag `avb` init memakai jalur
mount V1 (bukan error); `snapuserd` hanya diluncurkan bila `IsSnapuserdRequired()`; `e2fsck` yang tidak ada
dilewati ("Not running"); first-stage mount dilewati di mode recovery.
**Kesimpulan:** perbedaan helper/fstab pada build kedua *belum terbukti* sebagai penyebab macet; metode ini
menghilangkannya sebagai variabel dengan mempertahankan platform stock apa adanya.

## Register risiko / hipotesis (BELUM terbukti — perlu uji perangkat)
1. **Verifikasi AVB bootloader**: footer bukan kunci OEM. Dugaan kuat karena gejala sama pada image berbeda; tidak bisa dibuktikan dari file. → image kontrol.
2. **Ukuran ramdisk**: stock 19,5 MB → kandidat ±51 MB terkompres (±77 MB tak terkompres) di 0x05400000.
3. **Penanganan fragment table v4 oleh bootloader Unisoc**: memuat hanya fragmen 0, semua fragmen, atau sesuai type? Menentukan apakah TWRP muncul dan apakah boot normal terpengaruh.
4. **init TWRP menggantikan init stock** pada boot normal bila fragmen disatukan.
5. Sepolicy recovery = stock (enforcing); `init.custom.rc` hanya menulis `enforce 0` di mode recovery. `TW_DEFAULT_LANGUAGE := zh_CN` tidak diubah.

## Pemakaian
```
python3 -m pip install lz4
python3 vendorboot.py reference --stock-image vendor_boot_a_stock.img --stock-ramdisk vendor_ramdisk_stock.cpio.lz4 --output stock_reference.json
python3 vendorboot.py pack      --reference stock_reference.json --stock-ramdisk ... --dtb ... --built-image <out/.../vendor_boot.img> \
                                --mkbootimg <mkbootimg> --avbtool <avbtool> --outdir artifact
python3 vendorboot.py validate  --image artifact/vendor_boot.img --expect candidate --reference stock_reference.json \
                                --stock-image vendor_boot_a_stock.img --built-image <out/.../vendor_boot.img> --report-dir report
```
`validate` keluar dengan kode 1 bila ada FAIL. Skrip ini tidak pernah melakukan flashing.
Image kontrol (`diagnostic/vendor_boot_control_platform_only.img`) = isi identik stock, hanya footer AVB berbeda.
Petunjuk uji aman: `PETUNJUK-UJI.md`.
