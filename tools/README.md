# Tools

| File | Purpose | Dependencies |
|---|---|---|
| [`patcher_gui.py`](patcher_gui.py) | Drag-and-drop desktop app and headless CLI | Python 3; tkinter for the app only; optional `tkinterdnd2` |
| [`patcher_core.py`](patcher_core.py) | Model detection by SHA-256, tier metadata, verified builds (backend of the app) | — |
| [`fwversion.py`](fwversion.py) | Version scheme and bounds-checked string patching, shared by every `patch.py` | — |
| [`patchlib.py`](patchlib.py) | Checked byte edits, safe file writing and the command line shared by every `patch.py` | — |
| [`build_executable.py`](build_executable.py) | Builds `dist/GodoxFirmwarePatcher.exe` (Windows) or `.app` (macOS) | `pyinstaller` |
| [`disasm.py`](disasm.py) | Thumb-2 disassembler with load-address detection | `capstone >= 5` |
| [`port_sites.py`](port_sites.py) | Finds a model's patch sites in a new Godox release | `capstone >= 5` |
| [`compare_features.py`](compare_features.py) | Shared 256-byte blocks and unique strings between two images | — |

Commands below run from the repository root.

## Patching

```powershell
python tools\patcher_gui.py                                              # open the app
python tools\patcher_gui.py models\AD600ProII\AD600PROII_v1.08.bin       # open with a file loaded
python tools\patcher_gui.py models\AD600ProII\AD600PROII_v1.08.bin --tier R          # headless, one tier
python tools\patcher_gui.py models\AD600ProII\AD600PROII_v1.08.bin --tier all -o out # headless, all tiers
python models\AD600ProII\patch.py [path\to\AD600PROII_v1.08.bin]         # per-model script, all tiers
```

- `patcher_core.identify_firmware()` classifies a file as a supported OEM base, an already-patched build, a known reference-only image (AD600BM II v1.02), a size match with the wrong hash, or unknown.
- `patcher_core.build_selected_tiers()` requires the exact OEM size and SHA-256, loads `models/<model_id>/patch.py`, builds every requested tier in memory and compares each hash with `MODEL_SPECS`. If one differs it raises and writes nothing.
- Each `models/<Model>/patch.py` lists its supported Godox versions in `BASES` and has one pure function, `build_image(base_data, version, tier) -> bytes`, which checks every original byte and raises on a mismatch. Run standalone it goes through the same verified path and writes all tiers next to itself.
- `TierOption.risk` says which heat protection a tier loosens. The app shows it and asks before building; the CLI prints it.

## Tests

```powershell
python -m unittest discover tests
```

No Godox file is needed for most of them: they check that `patch.py`, `MODEL_SPECS` and the READMEs agree, that each tier touches only its own sites, that a wrong original byte is refused and that a failed build leaves no file. The full SHA-256 check of every tier runs for each OEM image found in `models/<Model>/` or `_local_godox_assets/<Model>/` and is reported as skipped for the others. GitHub Actions never has the images, so run it locally with them before a release.

## Building the app

```powershell
pip install pyinstaller tkinterdnd2
python tools\build_executable.py
```

PyInstaller bundles each `models/<Model>/patch.py` at the same relative path inside the executable, where `patcher_core` loads it. On macOS the script also registers `.bin` as a document type so files can be dropped on the `.app` icon. [`.github/workflows/build_patcher.yml`](../.github/workflows/build_patcher.yml) runs the same build on Windows and macOS and attaches both, with `SHA256SUMS.txt`, to a GitHub Release for every `v*` tag. The macOS bundle takes its version from the tag.

## `fwversion.py`

| Function | Example |
|---|---|
| `TIERS` | `"R": (2, "Recovery", "recovery")` — code, display name, file slug |
| `build_version(1, 8, "R")` | `"1.08.02"` |
| `output_name("AD600PROII", "v", 1, 8, "R")` | `"AD600PROII_v1.08.02_recovery.bin"` |
| `tier_label(1, 8, "R")` | `"Tier R: Recovery (1.08.02)"` |
| `replace_cstring(data, off, old, new)` | Overwrites a NUL-terminated string in its 4-byte-aligned slot. Checks the original bytes and zero padding; raises if `new` doesn't fit or contains `%`. |
| `fixed_version_format(data, off, "Version: V%d.%d%d", "1.05.02")` | Rewrites a printf version format as fixed text, so the code's digit immediates stay stock. |

## Disassembly (`disasm.py`)

```powershell
pip install capstone
python tools\disasm.py                     # all models -> models\<Model>\disasm\
python tools\disasm.py V100N               # one model (image from models\V100N\ or _local_godox_assets\V100N\)
python tools\disasm.py V100N --full        # complete listing -> _local_godox_assets\V100N\disasm\
python tools\disasm.py --file X.bin --detect                       # rank candidate load addresses
python tools\disasm.py --file X.bin --base 0x0800C000 --out DIR    # arbitrary image
```

**Code-only and complete listings.** Listings under `models/` leave out the instruction bytes and all data (literal pools, tables, fonts, bitmaps); a run of data becomes one line with its size. A listing that has them is a complete copy of the firmware: until 2026-12-29 the committed ones did, and the OEM images could be rebuilt from them. `--full` and `--file` write complete listings, which belong in the git-ignored `_local_godox_assets/`. `disasm.py` refuses to write one under `models/`, and a test fails if one is found there.

| Output | Contents |
|---|---|
| `*.asm` | Recursive-descent listing seeded from the vector table: `fn_`/`loc_` labels, literal-pool values, string previews, ADR targets, caller lists. With `--full`, also instruction bytes, literal pools, jump tables, strings and other data. |
| `*.functions.csv` | Address, file offset, name and caller count of every function found |
| `*.strings.txt` | Strings with address, file offset and the instructions that reference them (literal or ADR) |

**Load address.** The images sit behind a bootloader and are not loaded at `0x08000000`; a wrong base breaks every absolute address and cross-reference. `--detect` scores each candidate base by how many embedded pointers land on `push {…, lr}` prologues or string starts; the right base wins by a wide margin. Known bases are in [architecture.md §1](../docs/architecture.md#1-platform).

**Embedded firmwares.** `SUBIMAGES` lists firmwares that a model's file carries for another processor. The V100N, iT30ProN and X3N files hold the hot-shoe MCU image (file `0xF0000`, `0xA0000` and `0xF3800`; runtime `0x08002000` on that MCU): the main listing stops there and the sub-image gets its own `<stem>_hotshoe.*` listing. In sub-image listings, `file_offset` and `(+0x…)` are offsets in the whole file.

**Tail calls.** A `b`/`b.w` counts as a call, and its target gets an `fn_` name, when it follows an epilogue that restores `lr` or lands on a `push {…, lr}` prologue. The jump site then appears in the target's "called from" list.

**Limits.** Code reached only through indirect calls is found by a heuristic prologue scan, so a few prologue-less leaf functions stay undecoded. The same scan also produces false `fn_` entries inside bitmap data whose pixels happen to look like `push {…, lr}` (e.g. hundreds in the X3N asset area around `0x080CF000`). Code coverage ranges from ~24 % (X3N, large GUI asset area) to ~55 % (AD200Pro II); the rest is mostly font and bitmap data.

**2026-10-24 regeneration.** All listings were regenerated after three fixes:
- Conditional branches spelled `blo`, `bls`, `blt` and `ble` were mistaken for calls and not followed.
- A return or `b` inside an IT block (e.g. `ite hi` … `pop {…, pc}`) ended decoding, although the code after it is reachable.
- Tail calls were treated as jumps inside a function.

**2026-12-29 regeneration.** Listings became code-only. Text longer than 255 bytes no longer loses a byte, and the V100N and iT30ProN hot-shoe firmwares moved to their own listings.

In the October regeneration, decoded instructions grew by 6–8 % on the AD models and by about half on V100N (80,829 → 120,169) and iT30ProN (68,016 → 106,736), whose code returns from inside IT blocks far more often. Names are still the address, but some changed kind: a few heuristic `fn_` entries turned out to be the tail of the function before them, and tail-call targets that were `loc_` are now `fn_`. Every `fn_`/`loc_` name cited in the docs was rechecked against the new listings.

## Ghidra / IDA

Import the `.bin` as a raw binary:

- Language `ARM:LE:32:Cortex` (Ghidra) or ARM little-endian with Thumb as default (IDA).
- Base address from [architecture.md §1](../docs/architecture.md#1-platform).
- Add RAM at `0x20000000` (and `0x10000000` for the AD200Pro II, whose stack is in CCM RAM) and a peripheral block at `0x40000000`.
- In Ghidra, set `TMode` = 1 across the image and disassemble from the reset vector at `base + 4`.
- An SVD loader (e.g. `SVD-Loader-Ghidra` with `STM32F4xx.svd`) names the peripheral registers.

## Porting to a new Godox release

Keep the known version's image in `_local_godox_assets/<Model>/` and put the new one next to it.

1. Confirm the load address: `disasm.py --file new.bin --detect`. Then write a complete listing with `disasm.py --file new.bin --out _local_godox_assets/<Model>/disasm`.
2. Run `port_sites.py <Model> new.bin`. It finds each patch site by the code around it and reports it as unique, ambiguous or not found, and whether the original instruction still matches. Version text always needs a manual look; the tool lists the candidates.
3. **Read every site in the new listing.** A match is a lead, not proof. Check the whole heat counter (thresholds, tables, drains, timers), the table selection, the fan code after the thermistor reads and the thermistor constants against the model README. If Godox changed a limit or table, the tiers need a new decision, not just new offsets.
4. In `models/<Model>/patch.py`, add the version to `BASES` and its offsets to `LAYOUTS` (models with one version still use plain constants; AD600ProII and V100N show the pattern). Leave the old version in place: it is the one tested on hardware.
5. Add a `ModelSpec` for the new version to `patcher_core.py`. `build_selected_tiers()` reports each new hash when the expected one is wrong.
6. Diff each new image against its OEM base: only the intended bytes may differ.
7. Update the README tables and the model README, add a row to [CHANGELOG.md](../CHANGELOG.md), add the image to `MODELS` in `disasm.py`, regenerate the listings and run the tests.
