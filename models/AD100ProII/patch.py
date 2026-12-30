#!/usr/bin/env python3
"""
Godox AD100Pro II - Custom Firmware Multi-Tier Patcher
======================================================
Builds custom firmwares conforming to the Godox Custom Firmware
Classification System (docs/tiers.md).

Version scheme: <Godox version>.<tier code>, e.g. 1.07.02 (see tools/fwversion.py).

Profiles (base V1.07):
----------------------
- Tier S (Studio - 1.07.01):
  Continuous Active Cooling Fan (GPIOC Pin 4 forced on by fn_08014370, except when
  the 0x2000007A low-battery cutoff flag is set).
  Single-burst & repeated-burst protection: Stock.
- Tier R (Recovery - 1.07.02):
  Continuous Active Cooling Fan + 2x Inter-burst Drain on both accumulators
  (Primary: 25 -> 50 pts, Pre-latch Secondary: 30 -> 60 pts per 5.0 s).
  Single-burst protection: Stock. Repeated-burst protection: Reduced (fan-assisted).
- Tier X (Super - 1.07.03):
  Continuous Active Cooling Fan + 2x Inter-burst Drain + Lowered Table Set 2
  (verified HSS table at 0x08032F48; flag [0x20000028,#0xD] set after 100/105-pulse
  HSS trains in fn_08012334 and fn_08017A8C) (~20% reduction across all 11 rows, max 100 -> 80 pts).
  Single-burst protection: Reduced (+25% burst headroom, 60 -> 75 shots at 1/1).
  Repeated-burst protection: Reduced (fan-assisted).
"""

import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))
import fwversion  # noqa: E402
import patchlib  # noqa: E402
from patchlib import Base, patch_bytes, patch_drain, patch_halfwords  # noqa: E402

MODEL_ID = "AD100ProII"
OUT_PREFIX, V_PREFIX = "AD100ProII", "V"
BASES = {
    (1, 7): Base("AD100ProII_RF433V1_07.bin", 357004,
                 "5dd2dd434e0ca531a57fd5ad397a9de1cf4e8acf2374aa6bfc5d7fed17c135dc",
                 source="request it from Godox support (it is not on the public download page)"),
}
TIERS = ("S", "R", "X")

BASE_ADDR = 0x0800C000

# File offsets (= runtime address - BASE_ADDR)
# Fan control routine (fn_08014370):
# 0x080143A2: ldrb r1, [r5] (0x29 0x78) -> b #0x80143ee (0x24 0xE0)
FAN_BRANCH_OFFSET = 0x080143A2 - BASE_ADDR   # 0x83A2

# Drain routine (fn_080111f4):
# Primary accumulator (0x20000048 / [r5, #0x20]): 25 -> 50 pts
DECAY_PRI_CMP_OFF = 0x08011224 - BASE_ADDR   # 0x5224: cmp r0, #0x19
DECAY_PRI_SUB_OFF = 0x08011228 - BASE_ADDR   # 0x5228: subs r0, #0x19
# Secondary accumulator ([r5, #0x28]): 30 -> 60 pts
DECAY_SEC_CMP_OFF = 0x08011278 - BASE_ADDR   # 0x5278: cmp r0, #0x1e
DECAY_SEC_SUB_OFF = 0x0801127C - BASE_ADDR   # 0x527C: subs r0, #0x1e

# HSS / Multi-pulse Table Set 2 (11 modes x 25 halfwords = 550 bytes at 0x08032F48)
HSS_TABLE_OFFSET = 0x08032F48 - BASE_ADDR    # 0x26F48
NUM_MODES = 11
ENTRIES_PER_MODE = 25

ORIGINAL_HSS_ROW_STD = [22]*6 + [36]*3 + [46]*3 + [60]*4 + [70]*3 + [86]*3 + [100]*3
SUPER_HSS_ROW_STD    = [18]*6 + [29]*3 + [37]*3 + [48]*4 + [56]*3 + [69]*3 + [80]*3

ORIGINAL_HSS_ROW_M10 = [22]*6 + [36]*3 + [46]*3 + [60]*4 + [70, 60, 70] + [86]*3 + [100]*3
SUPER_HSS_ROW_M10    = [18]*6 + [29]*3 + [37]*3 + [48]*4 + [56, 48, 56] + [69]*3 + [80]*3

# Version strings: two 8-byte slots ("V1.07\0\0\0") referenced via ADR
# 0x0802F9FC (file offset 0x239FC, settings menu, ADR 0x0802F91A)
# 0x08030484 (file offset 0x24484, device info,   ADR 0x080302D6)
VER_STRINGS = [0x239FC, 0x24484]


def apply_fan(data):
    patch_bytes(data, FAN_BRANCH_OFFSET, b"\x29\x78", b"\x24\xE0", "fan branch")


def apply_decay(data):
    patch_drain(data, DECAY_PRI_CMP_OFF, DECAY_PRI_SUB_OFF, 0, 25, 50, "primary drain")
    patch_drain(data, DECAY_SEC_CMP_OFF, DECAY_SEC_SUB_OFF, 0, 30, 60, "secondary drain")


def apply_hss(data):
    for mode in range(NUM_MODES):
        last = mode == NUM_MODES - 1
        patch_halfwords(data, HSS_TABLE_OFFSET + mode * ENTRIES_PER_MODE * 2,
                        ORIGINAL_HSS_ROW_M10 if last else ORIGINAL_HSS_ROW_STD,
                        SUPER_HSS_ROW_M10 if last else SUPER_HSS_ROW_STD, f"HSS table row {mode}")


def apply_version(data, version, tier):
    old = "V" + fwversion.godox_version(*version)              # "V1.07"
    new = fwversion.build_version(*version, tier)              # "1.07.02"
    for off in VER_STRINGS:
        fwversion.replace_cstring(data, off, old, new)


def build_image(base_data, version, tier):
    """Return the patched image as bytes. Raises ValueError if any original byte differs."""
    data = bytearray(base_data)
    apply_fan(data)
    if tier in ("R", "X"):
        apply_decay(data)
    if tier == "X":
        apply_hss(data)
    apply_version(data, version, tier)
    return bytes(data)


if __name__ == "__main__":
    sys.exit(patchlib.main(MODEL_ID, BASES))
