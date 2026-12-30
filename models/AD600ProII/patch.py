#!/usr/bin/env python3
"""
Godox AD600Pro II - Custom Firmware Multi-Tier Patcher
======================================================
Builds custom firmwares conforming to the Godox Custom Firmware
Classification System (docs/tiers.md).

Version scheme: <Godox version>.<tier code>, e.g. 1.08.02 (see tools/fwversion.py).

Profiles (bases v1.08 and v1.13; versions shown for v1.08):
-----------------------------------------------------------
- Tier S (Studio - 1.08.01):
  Continuous Level 2 Fan (high speed via PC14+PA4+PA7). Single-burst & repeated-burst protection: Stock.
- Tier R (Recovery - 1.08.02):
  Continuous Level 2 Fan + 2x Inter-burst Drain (80 pts).
  Single-burst protection: Stock. Repeated-burst protection: Reduced (fan-assisted).
- Tier X (Super - 1.08.03):
  Continuous Level 2 Fan + 2x Inter-burst Drain + Lowered HSS cost table.
  Single-burst protection: Reduced. Repeated-burst protection: Reduced.
- Tier R+ (Recovery+ - 1.08.04):
  Tier R + 2x pre-latch drain on the secondary burst accumulator.
- Tier X+ (Super+ - 1.08.05):
  Tier R+ + lowered table + secondary burst throttle bypassed.
"""

import os
import sys
from dataclasses import dataclass

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))
import fwversion  # noqa: E402
import patchlib  # noqa: E402
from patchlib import Base, patch_bytes, patch_drain, patch_halfwords  # noqa: E402

MODEL_ID = "AD600ProII"
OUT_PREFIX, V_PREFIX = "AD600PROII", "v"
BASES = {
    (1, 8): Base("AD600PROII_v1.08.bin", 407384,
                 "33e327457bef0023af5254153a990a572c6a3afeb792fdb84e5bf137613bf910"),
    (1, 13): Base("AD600PROII_v1.13.bin", 416116,
                  "388518e9d8ef666dde5d36d8a70aa2038ee50ba535705c0390284a6fd3868c0e"),
}
TIERS = ("S", "R", "X", "R+", "X+")

BASE_ADDR = 0x0800C000


@dataclass(frozen=True)
class Layout:
    """File offsets (= runtime address - BASE_ADDR) of every patch site in one Godox version."""
    fan_branch: int          # beq -> b: always take the fan Level 2 path
    decay_cmp: int           # primary drain: cmp r1, #40 -> #80
    decay_sub: int           #                subs r1, #40 -> #80
    sec_decay_cmp: int       # secondary drain: cmp r0, #40 -> #80
    sec_decay_sub: int       #                  subs r0, #40 -> #80
    throttle_branch: int     # blo -> b: the secondary burst throttle never trips
    hss_table: int           # 28 halfwords
    ver_strings: tuple       # 8-byte "v1.08" text slots


LAYOUTS = {
    (1, 8): Layout(
        fan_branch=0xB4BC,        # 0x080174BC: beq 0x080174FA
        decay_cmp=0x76CC,         # 0x080136CC
        decay_sub=0x76D0,         # 0x080136D0
        sec_decay_cmp=0x7744,     # 0x08013744
        sec_decay_sub=0x7748,     # 0x08013748
        throttle_branch=0x761C,   # 0x0801361C: blo 0x08013632
        hss_table=0x2D8F0,        # 0x080398F0
        ver_strings=(0xF738,      # 0x0801B738, device info popup (ADR 0x0801B666 / 0x0801B68C)
                     0x123FC),    # 0x0801E3FC, settings menu row 15 (ADR 0x0801E25C / 0x0801E49C)
    ),
    # v1.13 keeps every heat-counter, fan and thermistor routine; only addresses and some
    # state-struct field offsets moved (README > Differences in v1.13).
    (1, 13): Layout(
        fan_branch=0xBB5C,        # 0x08017B5C: beq 0x08017B9A
        decay_cmp=0x7CB8,         # 0x08013CB8
        decay_sub=0x7CBC,         # 0x08013CBC
        sec_decay_cmp=0x7D30,     # 0x08013D30
        sec_decay_sub=0x7D34,     # 0x08013D34
        throttle_branch=0x7C08,   # 0x08013C08: blo 0x08013C1E
        hss_table=0x2F110,        # 0x0803B110
        ver_strings=(0x10760,     # 0x0801C760, device info popup (ADR 0x0801C5C0 / 0x0801C5E6)
                     0x1374C),    # 0x0801F74C, settings menu (ADR 0x0801F6AC / 0x0801F86E)
    ),
}

ORIGINAL_HSS_TABLE = [25]*6 + [27]*3 + [30]*4 + [35]*2 + [45]*3 + [55]*3 + [70]*3 + [90]*3 + [100]
SUPER_HSS_TABLE    = [20]*6 + [20]*3 + [25]*4 + [25]*2 + [32]*3 + [40]*3 + [50]*3 + [64]*3 + [80]


def apply_fan(data, at):
    patch_bytes(data, at.fan_branch, b"\x1D\xD0", b"\x1D\xE0", "fan branch")


def apply_decay(data, at):
    patch_drain(data, at.decay_cmp, at.decay_sub, 1, 40, 80, "primary drain")


def apply_secondary_decay(data, at):
    patch_drain(data, at.sec_decay_cmp, at.sec_decay_sub, 0, 40, 80, "secondary drain")


def apply_burst_throttle_bypass(data, at):
    patch_bytes(data, at.throttle_branch, b"\x09\xD3", b"\x09\xE0", "burst throttle branch")


def apply_hss(data, at):
    patch_halfwords(data, at.hss_table, ORIGINAL_HSS_TABLE, SUPER_HSS_TABLE, "HSS table")


def apply_version(data, at, version, tier):
    # The slots hold 7 characters + NUL, so the leading "v" is dropped to fit "1.08.02".
    old = "v" + fwversion.godox_version(*version)             # "v1.08"
    new = fwversion.build_version(*version, tier)             # "1.08.02"
    for off in at.ver_strings:
        fwversion.replace_cstring(data, off, old, new)


def build_image(base_data, version, tier):
    """Return the patched image as bytes. Raises ValueError if any original byte differs."""
    at = LAYOUTS[version]
    data = bytearray(base_data)
    apply_fan(data, at)
    if tier in ("R", "X", "R+", "X+"):
        apply_decay(data, at)
    if tier in ("R+", "X+"):
        apply_secondary_decay(data, at)
    if tier in ("X", "X+"):
        apply_hss(data, at)
    if tier == "X+":
        apply_burst_throttle_bypass(data, at)
    apply_version(data, at, version, tier)
    return bytes(data)


if __name__ == "__main__":
    sys.exit(patchlib.main(MODEL_ID, BASES))
