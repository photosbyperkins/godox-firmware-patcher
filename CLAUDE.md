# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Reverse-engineering notes plus deterministic byte patchers that turn official Godox flash firmware images (AD600Pro II, AD200Pro II, AD100Pro II, V100N, iT30ProN) into custom builds. Patches only touch fan behaviour, the heat counter ("shot limit") and the on-screen version string; everything else stays byte-for-byte stock. `models/X3N/` (X3 trigger for Nikon) is analysis only: it has no `patch.py` and is not in `MODEL_SPECS` or `MODEL_DIRS`. Pure Python 3, standard library only, apart from the optional tools below. There is no linter config. **Correctness is checked by SHA-256 of every output image.**

OEM `.bin` images are proprietary and git-ignored (`*.bin`, `*.exe`, `*.pdf`, `_local_godox_assets/`, `dist/`). Never commit them. Locally they live next to each `models/<Model>/patch.py` or under `_local_godox_assets/<Model>/` in the main checkout (not in worktrees).

## Commands

Run from the repository root.

```bash
python models/AD600ProII/patch.py [path/to/AD600PROII_v1.08.bin]      # build every tier for one model, prints hashes
python tools/patcher_gui.py path/to/OEM.bin --tier R                  # headless build of one tier (S, R, X, R+, X+), hash-verified
python tools/patcher_gui.py path/to/OEM.bin --tier all -o out         # all tiers into out/
python tools/patcher_gui.py                                           # drag-and-drop GUI (tkinter; optional tkinterdnd2)
python -m unittest discover tests                                     # tests; full hash check where OEM images are present
python tools/disasm.py [Model]                                        # regenerate models/<Model>/disasm/ (needs capstone>=5)
python tools/disasm.py [Model] --full                                 # complete listing into _local_godox_assets/ (never commit)
python tools/port_sites.py Model new.bin                              # find the patch sites in a new Godox release (capstone)
python tools/disasm.py --file X.bin --detect                          # rank candidate load addresses for a new image
python tools/compare_features.py A.bin B.bin                          # shared blocks / unique strings between two images
pip install pyinstaller tkinterdnd2 && python tools/build_executable.py   # dist/GodoxFirmwarePatcher(.exe|.app)
```

To verify a change, run the tests with the OEM images in `_local_godox_assets/<Model>/`; without them the hash check (`OfficialImages`) is skipped, as it always is in CI. `patcher_core` builds in memory, compares every hash with `MODEL_SPECS` and writes nothing on a mismatch. The standalone `patch.py` uses the same path.

## Architecture

**Layers, with hashes duplicated on purpose (the tests check that they agree):**

1. `tools/fwversion.py` is the single home of the version scheme (`<Godox version>.<tier code>`, e.g. `1.08.02`), the tier table `TIERS` (S=1, R=2, X=3, R+=4, X+=5), output filenames, and bounds-checked string patching (`replace_cstring` writes into the string's existing 4-byte-aligned slot and rejects `%`; `fixed_version_format` turns a `V%d.%d%d` printf format into fixed text so code immediates stay stock).
2. `models/<Model>/patch.py` holds one script per model with its supported Godox versions (`BASES`), offsets, original/patched templates and `apply_*` functions. All edits go through `patchlib.patch_bytes` / `patch_halfwords` / `patch_drain` or `fwversion.replace_cstring`, which check the original bytes and raise on mismatch. `build_image(base_data, version, tier) -> bytes` is the pure entry point that `patcher_core` calls. AD600ProII and V100N support two versions, with one `Layout` of offsets each. Each script inserts `tools/` into `sys.path`.
3. `tools/patchlib.py` holds the checked edits, `write_atomic`, the standalone `patch.py` command line and `patch_sites()` (records what a patch touches; used by the tests and `port_sites.py`).
4. `tools/patcher_core.py` holds `MODEL_SPECS`, the registry of OEM size/SHA-256, every tier's expected output hash and its `risk` text, with one entry per model *and* Godox version. `identify_firmware()` classifies a dropped file (OEM match, already patched, reference-only, size match with wrong hash, unknown). `build_selected_tiers()` loads `models/<id>/patch.py` dynamically via `importlib` (from `sys._MEIPASS` when frozen by PyInstaller) and fails hard on any hash mismatch. `patcher_gui.py` is just the tkinter UI and CLI on top of it; the CLI must keep working without tkinter.

**Any change to a patch's output bytes** has to be propagated in four places: `MODEL_SPECS` in `patcher_core.py`, the build-hash table in `models/<Model>/README.md`, a new row in `CHANGELOG.md` (with the superseded hashes), and possibly `docs/tiers.md`. The on-screen version does *not* change for a patcher fix within the same tier, so builds are told apart only by SHA-256.

**Adding a model** also requires adding it to `MODEL_DIRS` in `tools/build_executable.py` (hard-coded list; it is bundled via `--add-data`) and to `MODELS` in `tools/disasm.py` (with its load address). A new Godox version of a known model goes *next to* the old one, which is the hardware-tested one. Porting to a new Godox release is described step by step in `tools/README.md`.

**Model quirks worth knowing:**
- Images load behind a bootloader, not at `0x08000000`. File offset = runtime address − load address (`0x0800C000` for all except V100N at `0x08008000` and X3N at `0x08004800`). Code comments and docs use runtime addresses (`fn_XXXXXXXX` names from `disasm.py`), while patch scripts use file offsets. Keep both in comments, as existing scripts do.
- iT30ProN has a 44-byte integrity footer at `0xA8000` (MD5 of `file[0:0xA8000]`); its `patch.py` must recompute it after every patch.
- Fanless models (V100N, iT30ProN) have no Tier S. R+/X+ exist only on AD600Pro II.
- The Nikon files carry a second firmware for the hot-shoe MCU (runtime `0x08002000` there): X3N at file offset `0xF3800`, V100N at `0xF0000`, iT30ProN at `0xA0000`. `SUBIMAGES` in `tools/disasm.py` splits it into its own `*_hotshoe.asm` listing.

## Disassembly and docs

- `models/<Model>/disasm/*.asm` are generated, multi-megabyte, **code-only** listings: no instruction bytes, no data. A complete listing is a copy of the firmware and must never be committed (a test checks); make one with `--full` when you need bytes or tables. Grep them, and use `*.functions.csv` / `*.strings.txt` to locate things; never read them whole. Don't hand-edit them; regenerate with `tools/disasm.py`.
- `docs/architecture.md` is the cross-model reference (platform/MCU, load addresses, update path, heat-counter design, HSS detection, thermal). Per-model routines, tables and byte-diff tables are in `models/<Model>/README.md`. `docs/tiers.md` covers tier definitions and safety.
- Docs convention: every claim is "verified in the disassembly" unless marked 🔶 partial or ⚠️ unverified. "Verified" never means hardware-tested; hardware results are stated with an explicit date. Keep to this when adding findings.

## Release

`.github/workflows/test.yml` runs the tests on every push to `master` and on pull requests. `.github/workflows/build_patcher.yml` runs them too, then builds the Windows `.exe` and macOS `.app` with PyInstaller on Python 3.12. On a `v*` tag push it attaches both and `SHA256SUMS.txt` to a GitHub Release. Actions are pinned by commit. It can also be run manually via `workflow_dispatch`.
