#
# Copyright (C) 2026 The Android Open Source Project
# Copyright (C) 2026 SebaUbuntu's TWRP device tree generator
#
# SPDX-License-Identifier: Apache-2.0
#

DEVICE_PATH := device/itel/P662L

# =============================================================================
# METODE vendor_boot (v4) - lihat tools/vendorboot/README.md
#   * Platform ramdisk = ramdisk STOCK (prebuilt/vendor_ramdisk_stock.cpio.lz4,
#     SHA-256 45ac3e9a...49ee5), dipertahankan byte-per-byte sebagai fragmen type 1.
#   * Recovery ramdisk TWRP = fragmen type 2 bernama "recovery".
#   * Build AOSP standar TIDAK bisa mengganti platform fragment dengan prebuilt
#     (INTERNAL_VENDOR_RAMDISK_TARGET selalu dibuat dari vendor_ramdisk/), maka
#     image akhir dirakit oleh tools/vendorboot/vendorboot.py pack (mkbootimg resmi).
#     Keluaran `mka vendorbootimage` hanya dipakai sebagai SUMBER fragmen recovery.
#   * Perangkat TIDAK punya partisi recovery; boot.img dan vbmeta tidak diubah.
# =============================================================================

# Generated from Android 12 stock properties.
# Use this tree with the twrp-12.1 source branch.
ALLOW_MISSING_DEPENDENCIES := true
BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES := true

# Architecture
# Kernel perangkat arm64, tetapi SELURUH userspace stock (104 ELF: init, recovery,
# linker, libc, e2fsck, snapuserd, ...) adalah ELF32/ARM, ro.zygote=zygote32.
# Karena itu userspace recovery TWRP harus ARM 32-bit (bukan arm64 + 2nd arm).
# Hanya modul kernel (.ko) yang ELF64/AArch64. Divalidasi oleh vendorboot.py (R03).
TARGET_ARCH := arm
TARGET_USES_64_BIT_BINDER := true
TARGET_ARCH_VARIANT := armv7-a-neon
TARGET_CPU_ABI := armeabi-v7a
TARGET_CPU_ABI2 := armeabi
TARGET_CPU_VARIANT := generic
TARGET_CPU_VARIANT_RUNTIME := cortex-a55

TARGET_CPU_SMP := true
ENABLE_CPUSETS := true
ENABLE_SCHEDBOOST := true
DEXPREOPT_GENERATE_APEX_IMAGE := true

# Bootloader and Unisoc platform
TARGET_BOOTLOADER_BOARD_NAME := P662L
TARGET_NO_BOOTLOADER := true
TARGET_BOARD_PLATFORM := sp9863a
BOARD_USES_SPRD_HARDWARE := true

TARGET_SCREEN_DENSITY := 320

# vendor_boot header fields from the stock image. The kernel remains in boot.img.
TARGET_NO_KERNEL := true
# Tidak dipakai (TARGET_NO_KERNEL). Kernel sebenarnya arm64 dan tetap di boot.img.
TARGET_KERNEL_ARCH := arm
TARGET_PREBUILT_DTB := $(DEVICE_PATH)/prebuilt/dtb.img
BOARD_PREBUILT_DTBIMAGE := $(TARGET_PREBUILT_DTB)

BOARD_BOOT_HEADER_VERSION := 4
BOARD_KERNEL_BASE := 0x00000000
BOARD_KERNEL_PAGESIZE := 4096
BOARD_KERNEL_OFFSET := 0x00008000
BOARD_SECOND_OFFSET := 0x00000000
BOARD_RAMDISK_OFFSET := 0x05400000
BOARD_KERNEL_TAGS_OFFSET := 0x00000100
BOARD_DTB_OFFSET := 0x01f00000
BOARD_VENDOR_CMDLINE := console=ttyS1,115200n8 buildvariant=user

BOARD_MKBOOTIMG_ARGS += --header_version $(BOARD_BOOT_HEADER_VERSION)
BOARD_MKBOOTIMG_ARGS += --kernel_offset $(BOARD_KERNEL_OFFSET)
BOARD_MKBOOTIMG_ARGS += --ramdisk_offset $(BOARD_RAMDISK_OFFSET)
BOARD_MKBOOTIMG_ARGS += --tags_offset $(BOARD_KERNEL_TAGS_OFFSET)
BOARD_MKBOOTIMG_ARGS += --dtb_offset $(BOARD_DTB_OFFSET)
BOARD_MKBOOTIMG_ARGS += --dtb $(TARGET_PREBUILT_DTB)
BOARD_MKBOOTIMG_ARGS += --vendor_cmdline "$(BOARD_VENDOR_CMDLINE)"
BOARD_RAMDISK_USE_LZ4 := true
BOARD_VENDOR_RAMDISK_USE_LZ4 := true

TARGET_NO_RECOVERY := true
BOARD_INCLUDE_RECOVERY_RAMDISK_IN_VENDOR_BOOT := true
BOARD_MOVE_RECOVERY_RESOURCES_TO_VENDOR_BOOT := true

# Partitions
BOARD_FLASH_BLOCK_SIZE := 262144 # (BOARD_KERNEL_PAGESIZE * 64)
BOARD_VENDOR_BOOTIMAGE_PARTITION_SIZE := 67108864
# Perangkat TIDAK punya partisi recovery: BOARD_RECOVERYIMAGE_PARTITION_SIZE sengaja tidak diset.
BOARD_HAS_LARGE_FILESYSTEM := true
TARGET_USERIMAGES_USE_EXT4 := true
TARGET_USERIMAGES_USE_F2FS := true
TARGET_USERIMAGES_USE_EROFS := true
BOARD_SYSTEMIMAGE_FILE_SYSTEM_TYPE := erofs
BOARD_VENDORIMAGE_FILE_SYSTEM_TYPE := erofs
BOARD_PRODUCTIMAGE_FILE_SYSTEM_TYPE := erofs
BOARD_SYSTEM_EXTIMAGE_FILE_SYSTEM_TYPE := erofs
BOARD_ODMIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_VENDOR_DLKMIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_SYSTEM_DLKMIMAGE_FILE_SYSTEM_TYPE := ext4
TARGET_COPY_OUT_VENDOR := vendor
TARGET_COPY_OUT_PRODUCT := product
TARGET_COPY_OUT_SYSTEM_EXT := system_ext
TARGET_COPY_OUT_ODM := odm
TARGET_COPY_OUT_VENDOR_DLKM := vendor_dlkm
TARGET_COPY_OUT_SYSTEM_DLKM := system_dlkm

AB_OTA_UPDATER := true
AB_OTA_PARTITIONS += \
    vendor_boot
AB_OTA_PARTITIONS += \
    vbmeta
AB_OTA_PARTITIONS += \
    system
AB_OTA_PARTITIONS += \
    vendor
AB_OTA_PARTITIONS += \
    vbmeta_system
AB_OTA_PARTITIONS += \
    vbmeta_vendor
AB_OTA_PARTITIONS += \
    product
AB_OTA_PARTITIONS += \
    vendor_dlkm
AB_OTA_PARTITIONS += \
    dtbo
AB_OTA_PARTITIONS += \
    system_ext
AB_OTA_PARTITIONS += \
    boot


BOARD_USES_METADATA_PARTITION := true

# Recovery and verified boot
TARGET_RECOVERY_PIXEL_FORMAT := RGBX_8888
TARGET_RECOVERY_FSTAB := $(DEVICE_PATH)/recovery/root/system/etc/recovery.fstab
# vendor_boot's root filesystem is read-only. Avoid staging a discovered fstab
# at /etc/additional.fstab, which otherwise restarts recovery before the GUI.
TW_SKIP_ADDITIONAL_FSTAB := true
BOARD_AVB_ENABLE := true
# vbmeta TIDAK dibangun/diubah oleh tree ini (tanpa --flags 3). Lihat laporan validasi (A02).
BOARD_AVB_VENDOR_BOOT_ROLLBACK_INDEX := 0
BOARD_AVB_VENDOR_BOOT_ROLLBACK_INDEX_LOCATION := 0

# Platform version is read from prop.default, never hard-coded.
PLATFORM_VERSION := 12
PLATFORM_SECURITY_PATCH := 2023-02-05
VENDOR_SECURITY_PATCH := 2023-02-05
TARGET_SYSTEM_PROP += $(DEVICE_PATH)/system.prop

# TWRP configuration
TWRP_INCLUDE_LOGCAT := true
TARGET_USES_LOGD := true
TW_INCLUDE_RESETPROP := true
TW_INCLUDE_REPACKTOOLS := true
TW_INCLUDE_LIBRESETPROP := true
TW_THEME := portrait_hdpi
TW_EXTRA_LANGUAGES := true
TW_DEFAULT_LANGUAGE := zh_CN
TW_USE_TOOLBOX := true
TW_INCLUDE_CRYPTO := true
TW_INCLUDE_CRYPTO_FBE := true
# The factory vendor ramdisk is retained under /vendor for Trusty/KeyMint and
# display dependencies that are needed before dynamic partitions are mounted.
TW_EMBEDDED_VENDOR_LIBS := true
# A stock vendor policy was retained. Regenerate it with tools/patch_stock_sepolicy.sh
# and a libsepol-backed SEPOLICY_PATCHER, so init and recovery run permissively.
TW_SUPPORT_SC27XX_INPUT_HAPTICS := true
TW_NO_FLASH_CURRENT_TWRP := true
TW_DEVICE_VERSION := Itel itel P662L
TW_INTERNAL_STORAGE_PATH := /data/media/0

# The stock Unisoc boot-control HAL is not part of the generated tree.
TARGET_EXCLUDE_BOOTCTRL := true
TARGET_NO_UPDATE_ENGINE := true
TARGET_NO_RECOVERY_UPDATE_ENGINE := true
USE_GENERIC_BOOTCTRL_HEADERS := true
BOARD_BOOTCTRL_HEADER_VERSION := 0
TARGET_BOOTCTRL_DISABLE := true
TARGET_BOARD_PLATFORM_NO_BOOTCTRL := true
TW_NO_FASTBOOT_BOOT := true