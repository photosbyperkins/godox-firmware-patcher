#!/usr/bin/env python3
"""
Godox V100N - Custom Firmware Multi-Profile Patcher
===================================================
Builds custom firmwares conforming to the Godox Custom Firmware
Classification System (docs/tiers.md).

Version scheme: <Godox version>.<tier code>, e.g. 1.04.02 (see tools/fwversion.py).

Profiles (bases V1.04 and V1.05; versions shown for V1.04):
-----------------------------------------------------------
- Tier R (Recovery - 1.04.02):
  2x Accelerated Leaky Bucket Recovery (Primary & pre-latch secondary: 50 -> 100).
  Single-burst protection: Stock. Repeated-burst protection: Reduced.
- Tier X (Super - 1.04.03):
  2x Accelerated Drain + Lowered ALT (HSS) Table across all 11 rows (20% reduction).
  Expands continuous HSS burst headroom from 60 to 75 shots (+25%).
  Single-burst protection: Reduced. Repeated-burst protection: Reduced.
  Caution: Unit is fanless; monitor head temperature during intense burst loops.
"""

import os
import sys
from dataclasses import dataclass

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))
import fwversion  # noqa: E402
import patchlib  # noqa: E402
from patchlib import Base, patch_drain, patch_halfwords  # noqa: E402

MODEL_ID = "V100N"
OUT_PREFIX, V_PREFIX = "V100N", "V"
BASES = {
    (1, 4): Base("V100N_V1.04.bin", 1001676,
                 "18e3581c601cc7c15e81bbbe951b8b336e133de822f99450f57f116ffab37ee6"),
    (1, 5): Base("V100N_V1.05.bin", 1015808,
                 "f0c033412ac92a062c59f664fb933203c93386da3c80f405988ff4d421ee7b00"),
}
TIERS = ("R", "X")

BASE_ADDR = 0x08008000


@dataclass(frozen=True)
class Layout:
    """File offsets (= runtime address - BASE_ADDR) of every patch site in one Godox version."""
    decay1_cmp: int          # primary drain: cmp r0, #50 -> #100
    decay1_sub: int          #                subs r0, #50 -> #100
    decay2_cmp: int          # secondary drain: cmp r0, #50 -> #100
    decay2_sub: int          #                  subs r0, #50 -> #100
    alt_table: int           # ALT (HSS) table, 11 rows x 22 halfwords (484 bytes)
    ver_formats: tuple       # printf formats fed with hardcoded digits


# The version formats are rewritten to fixed text; the digit immediates stay stock.
VER_EN, VER_CN, VER_MENU = "Version: V%d.%d%d", "\u56fa\u4ef6\u7248\u672c: V%d.%d%d", "V%d.%d%d"

# V1.05 changes only the embedded hot-shoe firmware (file 0xF0000 up), the padding behind it and
# two version digits, so every site is where it was in V1.04.
_V1_04 = Layout(
    decay1_cmp=0x7498,                 # 0x0800F498
    decay1_sub=0x749C,                 # 0x0800F49C
    decay2_cmp=0x74AE,                 # 0x0800F4AE
    decay2_sub=0x74B2,                 # 0x0800F4B2
    alt_table=0x49930,                 # 0x08051930
    ver_formats=((0x416E8, VER_EN),    # 0x080496E8, device info (EN), ADR 0x080495DC
                 (0x4172C, VER_CN),    # 0x0804972C, device info (CN), ADR 0x080496B2
                 (0x3CD34, VER_MENU)), # 0x08044D34, settings menu,    ADR 0x08044BA4
)
LAYOUTS = {(1, 4): _V1_04, (1, 5): _V1_04}

NUM_ROWS = 11
ORIGINAL_ROW = [60]*16 + [80]*3 + [100]*3
SUPER_ROW    = [48]*16 + [64]*3 + [80]*3


def apply_decay(data, at):
    patch_drain(data, at.decay1_cmp, at.decay1_sub, 0, 50, 100, "primary drain")
    patch_drain(data, at.decay2_cmp, at.decay2_sub, 0, 50, 100, "secondary drain")


def apply_hss(data, at):
    for row in range(NUM_ROWS):
        patch_halfwords(data, at.alt_table + row * len(ORIGINAL_ROW) * 2,
                        ORIGINAL_ROW, SUPER_ROW, f"ALT table row {row}")


def apply_version(data, at, version, tier):
    text = fwversion.build_version(*version, tier)
    for off, fmt in at.ver_formats:
        fwversion.fixed_version_format(data, off, fmt, text)


def build_image(base_data, version, tier):
    """Return the patched image as bytes. Raises ValueError if any original byte differs."""
    at = LAYOUTS[version]
    data = bytearray(base_data)
    apply_decay(data, at)
    if tier == "X":
        apply_hss(data, at)
    apply_version(data, at, version, tier)
    return bytes(data)


if __name__ == "__main__":
    sys.exit(patchlib.main(MODEL_ID, BASES))
