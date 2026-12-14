#
# Copyright (C) 2026 The Android Open Source Project
# Copyright (C) 2026 SebaUbuntu's TWRP device tree generator
#
# SPDX-License-Identifier: Apache-2.0
#

$(call inherit-product, $(SRC_TARGET_DIR)/product/aosp_base.mk)
$(call inherit-product-if-exists, $(SRC_TARGET_DIR)/product/gsi_keys.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/full_base_telephony.mk)
$(call inherit-product-if-exists, vendor/twrp/config/common.mk)

$(call inherit-product, device/itel/P662L/device.mk)

PRODUCT_DEVICE := P662L
PRODUCT_NAME := twrp_P662L
PRODUCT_BRAND := Itel
PRODUCT_MODEL := itel P662L
PRODUCT_MANUFACTURER := itel
PRODUCT_RELEASE_NAME := P662L

PRODUCT_BUILD_PROP_OVERRIDES += \
    PRIVATE_BUILD_DESC="P662L-user 12 SP1A.210812.001 372 release-keys"
BUILD_FINGERPRINT := Itel/P662L-GL/itel-P662L:12/SP1A.210812.001/GL-V372-20230318:user/release-keys
