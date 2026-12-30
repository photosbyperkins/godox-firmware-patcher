#!/usr/bin/env python3
"""
Godox iT30ProN - Custom Firmware Multi-Profile Patcher
======================================================
Builds custom firmwares conforming to the Godox Custom Firmware
Classification System (docs/tiers.md).

Target Model: Godox iT30Pro for Nikon (iT30ProN)
OEM Base: iT30ProN_V1.02.bin (688,172 bytes)

Version scheme: <Godox version>.<tier code>, e.g. 1.02.02 (see tools/fwversion.py).

Profiles (base V1.02):
----------------------
- Tier R (Recovery - 1.02.02):
  2x drain on primary & pre-latch secondary accumulators (80 -> 160 pts per 6.0 s).
  Single-burst protection: Stock. Repeated-burst protection: Reduced.

- Tier X (Super - 1.02.03):
  Tier R + multi-pulse HSS table lowered ~20% on all 11 rows (60/80/150 -> 48/64/120).
  Top-column multi-pulse burst: 40 -> 50 shots to primary cooldown, 14 -> 17 to secondary throttle.
  Single-burst protection: Reduced. Repeated-burst protection: Reduced.
  Caution: The iT30Pro is a small, fanless unit with low thermal mass.
"""

import hashlib
import os
import struct
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))
import fwversion  # noqa: E402
import patchlib  # noqa: E402
from patchlib import Base, patch_bytes, patch_drain, patch_halfwords  # noqa: E402

MODEL_ID = "iT30ProN"
OUT_PREFIX, V_PREFIX = "iT30ProN", "V"
BASES = {
    (1, 2): Base("iT30ProN_V1.02.bin", 688172,
                 "a6920833d267834e7ff41f537ce8b897bab47234013731ae79b4affcbf41847e"),
}
TIERS = ("R", "X")

BASE_ADDR = 0x0800C000

# File offsets (= runtime address - BASE_ADDR)
# fn_0801412c leaky-bucket decay routine
DECAY1_CMP_OFF = 0x080141CC - BASE_ADDR  # 0x81CC: cmp r0, #0x50
DECAY1_SUB_OFF = 0x080141D0 - BASE_ADDR  # 0x81D0: subs r0, #0x50
DECAY2_CMP_OFF = 0x080141E2 - BASE_ADDR  # 0x81E2: cmp r0, #0x50
DECAY2_SUB_OFF = 0x080141E6 - BASE_ADDR  # 0x81E6: subs r0, #0x50

# Version readouts: printf formats fed with hardcoded digits (1, 0, 2) by fn_0803B02A.
# They are rewritten to fixed text; the digit immediates stay stock.
VER_FORMATS = [
    (0x0804A1C4 - BASE_ADDR, "Version: V%d.%d%d"),                    # device info (EN), ADR 0x0804A09A
    (0x0804A214 - BASE_ADDR, "\u56fa\u4ef6\u7248\u672c: V%d.%d%d"),   # device info (CN), ADR 0x0804A17C
]

# Multi-pulse table at 0x0804FFAC: 11 rows x 22 halfwords (484 bytes)
HSS_TABLE_OFFSET = 0x0804FFAC - BASE_ADDR  # 0x43FAC
NUM_ROWS = 11

ORIGINAL_HSS_ROW = [60]*16 + [80]*3 + [150]*3
SUPER_HSS_ROW    = [48]*16 + [64]*3 + [120]*3

# Integrity footer (unique to this model among the ones in this repo).
# Layout at file offset 0xA8000 (= 0x080B4000):
#   +0x00  16 bytes  MD5 over file[0x00000 : 0xA8000]
#   +0x10  18 bytes  original filename "iT30ProN_V1.02.bin" (not NUL-terminated)
#   +0x22   u16 LE   filename length (0x0012)
#   +0x24   8 bytes  magic AA 55 66 99 77 88 22 33
# Neither the application nor Godox_G3_v1.1.exe contains MD5 code, so the check is
# performed by the on-chip bootloader (or a newer host tool). Any patch inside
# [0, 0xA8000) must refresh the MD5.
FOOTER_OFF   = 0xA8000
FOOTER_MAGIC = bytes.fromhex("aa55669977882233")


def check_footer(data):
    if len(data) != FOOTER_OFF + 0x2C or data[-8:] != FOOTER_MAGIC:
        raise ValueError("Integrity footer not found where expected")
    name_len = struct.unpack_from("<H", data, FOOTER_OFF + 0x22)[0]
    if name_len != 0x12:
        raise ValueError(f"Unexpected footer filename length {name_len}")
    if hashlib.md5(data[:FOOTER_OFF]).digest() != bytes(data[FOOTER_OFF:FOOTER_OFF + 16]):
        raise ValueError("Footer MD5 does not match the image")


def apply_footer(data):
    # Filename field is deliberately left unchanged; whether the updater
    # compares it against anything is unknown (see README, open questions).
    data[FOOTER_OFF:FOOTER_OFF + 16] = hashlib.md5(data[:FOOTER_OFF]).digest()


def apply_decay(data):
    patch_drain(data, DECAY1_CMP_OFF, DECAY1_SUB_OFF, 0, 80, 160, "primary drain")
    patch_drain(data, DECAY2_CMP_OFF, DECAY2_SUB_OFF, 0, 80, 160, "secondary drain")


def apply_hss(data):
    for row in range(NUM_ROWS):
        patch_halfwords(data, HSS_TABLE_OFFSET + row * len(ORIGINAL_HSS_ROW) * 2,
                        ORIGINAL_HSS_ROW, SUPER_HSS_ROW, f"HSS table row {row}")


def apply_version(data, version, tier):
    text = fwversion.build_version(*version, tier)
    for off, fmt in VER_FORMATS:
        fwversion.fixed_version_format(data, off, fmt, text)


def build_image(base_data, version, tier):
    """Return the patched image as bytes. Raises ValueError if any original byte differs."""
    data = bytearray(base_data)
    check_footer(data)
    apply_decay(data)
    if tier == "X":
        apply_hss(data)
    apply_version(data, version, tier)
    apply_footer(data)
    check_footer(data)
    return bytes(data)


if __name__ == "__main__":
    sys.exit(patchlib.main(MODEL_ID, BASES))
