#!/usr/bin/env python3
"""
Godox AD200Pro II - Custom Firmware Multi-Profile Patcher
=========================================================
Builds custom firmwares conforming to the Godox Custom Firmware
Classification System (docs/tiers.md).

Version scheme: <Godox version>.<tier code>, e.g. 1.05.01 (see tools/fwversion.py).

Profiles (base V1.05):
----------------------
- Tier S (Studio - 1.05.01):
  Continuous cooling fan operation for the H200 II fresnel head (via I2C slave 0x5C).
  Single-burst protection: 100% Stock. Repeated-burst protection: 100% Stock.
- Tier R (Recovery - 1.05.02):
  Continuous H200 II fan + 2x Accelerated Leaky Bucket Recovery
  (head group A [H200, H200 II, AD-L]: 125 -> 250; group B [H200R, H200J, H200J II, R200]: 100 -> 200).
  Single-burst protection: Stock. Repeated-burst protection: Reduced.
- Tier X (Super - 1.05.03):
  Continuous H200 II fan + 2x Accelerated Drain + Lowered HSS Tables C & D (~20% reduction).
  Expands continuous HSS burst headroom (+24% to +26%: 33 -> 41 on Table C, 50 -> 63 on Table D).
  Single-burst protection: Reduced. Repeated-burst protection: Reduced.
"""

import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))
import fwversion  # noqa: E402
import patchlib  # noqa: E402
from patchlib import Base, patch_bytes, patch_drain, patch_halfwords  # noqa: E402

MODEL_ID = "AD200ProII"
OUT_PREFIX, V_PREFIX = "AD200ProII", "V"
BASES = {
    (1, 5): Base("AD200ProII_V1.05.bin", 387248,
                 "30783860ede87b4bd30678cf820a8f2f6e0d8bc505344d42de1d3561c69f400b"),
}
TIERS = ("S", "R", "X")

BASE_ADDR = 0x0800C000

# File offsets (= runtime address - BASE_ADDR)
# Drain routine fn_08012370: head group A (0x20000093 not in {2,3,4}) drains 125 pts,
# group B (0x20000093 in {2,3,4}) drains 100 pts, every 50 steps (5.0 s).
DECAY_GRP_A_CMP = 0x63CA   # 0x080123CA
DECAY_GRP_A_SUB = 0x63CE   # 0x080123CE
DECAY_GRP_B_CMP = 0x63D4   # 0x080123D4
DECAY_GRP_B_SUB = 0x63D8   # 0x080123D8

# Fan patch offsets (fn_080237B0):
# When H200 II (head code 6) is attached, body MCU drives the head fan via bit-banged
# I2C slave 0x5C Register 0x01 (bl fn_08011F1E).
# 0x080238BA (file 0x178BA): ldrb r0, [r5] (28 78) -> movs r0, #1 (01 20)
#   Forces I2C fan command (Reg 1) to value 1 (Fan ON) unconditionally on every cycle.
# 0x0802391A (file 0x1791A): strb r4, [r5] (2c 70) -> strb r7, [r5] (2f 70)
#   Stores 1 (r7) instead of 0 (r4) into [r5] (0x200001CC) when temperature is cold.
FAN_CMD_OFFSET   = 0x178BA  # 0x080238BA
FAN_STATE_OFFSET = 0x1791A  # 0x0802391A

# Version readouts: printf formats fed with hardcoded digits (1, 0, 5).
# They are rewritten to fixed text; the digit immediates stay stock.
VER_FORMATS = [
    (0x2EDCC, "Version: V%d.%d%d"),           # 0x0803ADCC, device info (EN), ADR 0x0803ACD8
    (0x2EE14, "\u7248\u672c: V%d.%d%d"),      # 0x0803AE14, device info (CN), ADR 0x0803AD98
    (0x2C4F8, "V%d.%d%d"),                    # 0x080384F8, settings menu,    ADR 0x080383E8
]

TABLE_C_OFFSET = 0x354FE  # 0x080414FE: HSS Table C (25 halfwords)
TABLE_D_OFFSET = 0x35530  # 0x08041530: HSS Table D (25 halfwords)

ORIGINAL_TABLE_C = [32]*12 + [40]*3 + [60]*3 + [80]*3 + [100]*3 + [185]
SUPER_TABLE_C    = [25]*12 + [32]*3 + [48]*3 + [64]*3 + [80]*3  + [148]

ORIGINAL_TABLE_D = [24]*12 + [30]*3 + [44]*3 + [60]*3 + [75]*3 + [120]
SUPER_TABLE_D    = [19]*12 + [24]*3 + [35]*3 + [48]*3 + [60]*3 + [96]


def apply_fan(data):
    patch_bytes(data, FAN_CMD_OFFSET, b"\x28\x78", b"\x01\x20", "fan I2C command")
    patch_bytes(data, FAN_STATE_OFFSET, b"\x2c\x70", b"\x2f\x70", "fan state clear")


def apply_decay(data):
    patch_drain(data, DECAY_GRP_A_CMP, DECAY_GRP_A_SUB, 0, 125, 250, "head group A drain")
    patch_drain(data, DECAY_GRP_B_CMP, DECAY_GRP_B_SUB, 0, 100, 200, "head group B drain")


def apply_hss(data):
    patch_halfwords(data, TABLE_C_OFFSET, ORIGINAL_TABLE_C, SUPER_TABLE_C, "HSS table C")
    patch_halfwords(data, TABLE_D_OFFSET, ORIGINAL_TABLE_D, SUPER_TABLE_D, "HSS table D")


def apply_version(data, version, tier):
    text = fwversion.build_version(*version, tier)
    for off, fmt in VER_FORMATS:
        fwversion.fixed_version_format(data, off, fmt, text)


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
