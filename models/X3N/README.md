# Godox X3 (Nikon) — X3N

TTL radio trigger for the Godox 2.4 GHz X system, with a colour touchscreen. **Analysis only:** there is no patcher and no tier. Nothing in a trigger limits flash output or heat, so the patch scheme of the flash models doesn't apply.

| | |
|---|---|
| OEM image | `X3_N_v1.27_app.bin` · 1,019,248 bytes · SHA-256 `7bb6f844e2e4bfe2730f8d94c4a23ae56cd21767ad6b16cf2bee36311eb2bc5c` |
| Platform | Main MCU: Artery AT32F435/437 (Cortex-M4F), internal RC → PLL 48 MHz · load `0x08004800` · SP `0x200477C0` · reset `0x08004AF9`. Hot-shoe MCU: STM32F0-compatible Cortex-M0/M0+, its image embedded in this file. Radio: TI CC2500-compatible 2.4 GHz transceiver. |
| File offset | Main app: address − `0x08004800`. Hot-shoe image: address − `0x08002000` + `0xF3800`. |
| Patcher | None |
| Disassembly | [`disasm/X3_N_v1.27_app.asm`](disasm/X3_N_v1.27_app.asm) (main app, file `0x0`–`0xF37FF`), [`disasm/X3_N_v1.27_app_hotshoe.asm`](disasm/X3_N_v1.27_app_hotshoe.asm) (hot-shoe MCU, file `0xF3800`–end) |
| Hardware | Not flashed. Nothing here has been tested on a unit. |

Status marks and notation: [architecture.md › Conventions](../../docs/architecture.md#conventions). **H:** marks a hot-shoe-MCU address; all other addresses are main-MCU addresses.

## Findings in brief

- **Two processors, one file.** The main MCU (Artery AT32F435/437) runs the UI, radio and USB. A small STM32F0-class MCU behind the hot shoe speaks the Nikon protocol. Its 21 KB program rides at the end of the update file, and the main MCU re-flashes it over SPI when that MCU's bootloader asks.
- **One app for every X3.** The main app contains the Canon, Nikon, Sony, Fuji, OM and Leica variants. The brand is a constant in the hot-shoe program (`2` = Nikon), and Device Info picks a per-brand version label from it: v1.27 for Nikon, v1.37 for Canon, v1.25 for Sony, and so on.
- **Radio.** A CC2500-compatible transceiver at 250 kBaud with 32 fixed channels (2413–2464.5 MHz). The wireless ID only changes the sync word. Normal shooting appears to be transmit-only. "1-100m" already runs the chip at maximum power.
- **No integrity checks** on the main image. The hot-shoe update uses additive sums only.
- **Updates erase settings.** The settings page lies in the file's padding. Device Info → Update writes a flash marker and powers off, most likely so the bootloader starts in USB update mode.
- **Hidden RF test mode.** Holding a key (most likely TEST) at power-on starts continuous transmission on the current channel.
- **Verdict:** nothing worth patching ([Modification assessment](#modification-assessment)).

## Image layout

| File offset | Runtime (main MCU) | Contents | Evidence |
|---|---|---|---|
| `0x00000`–`0x0020B` | `0x08004800` | Vector table: initial SP, 15 exception slots, 115 IRQ slots (14 used) | ✅ table scan |
| `0x0020C`–`~0x37CFF` | `0x08004A0C`–`~0x0803C4FF` | Code (ARM Compiler runtime, Artery peripheral library, GUI library, application), ~227 KB | ✅ listing |
| `~0x37D00`–`0xE8403` | `~0x0803C500`–`0x080ECC03` | Constant data: tables, fonts and LVGL bitmaps | 🔶 LVGL image descriptors found in this range |
| `0xE8404`–`0xE8423` | `0x080ECC04` | Scatter-load table: LZ-compressed RW data → `0x20000000` (`0x824` bytes, decompressor `0x08004A48`), zero-init `0x20000824`–`0x2005FBFF` (`0x08004AA4`) | ✅ `fn_08004A14` |
| `0xE8424`–`0xE8603` | `0x080ECC24` | Compressed RW-data image | ✅ decompresses to exactly `0x824` bytes |
| `0xE8604`–`0xF37FF` | `0x080ECE04`–`0x080F7FFF` | `0xFF` padding. It covers the **settings page `0x080F7800`–`0x080F7FFF`** (file `0xF3000`), so a full update erases saved settings 🔶. | ✅ byte scan, `fn_08011284` |
| `0xF3800`–`0xF8D6F` | `0x080F8000`–`0x080FD56F` | **Hot-shoe MCU image** (21,872 bytes), linked at H:`0x08002000` (vector table: SP `0x20000730`, reset `0x080020CD`) | ✅ vector table, `fn_08023AA8` |

- No checksum, signature, footer or version block. The app never checks its own image. The only integrity data are the additive sums sent to the hot-shoe MCU during its update (below).
- The file ends at main-MCU `0x080FD56F`. Godox G3 accepts it (`size ≤ 0x100000`, [architecture.md §2](../../docs/architecture.md#2-update-path-and-image-integrity)).

## Platform and boot

| Item | Detail | Evidence |
|---|---|---|
| Main MCU | **Artery AT32F435/437**: user system data at `0x1FFFC000` with EOPB0 at `+0x10`, PLLCFG reset value `0x00033002`, the Artery-only ACC peripheral (`0x40017400`), second flash bank unlock at `0x40023C44` | ✅ `fn_08020908`, `fn_08016554`, `fn_08018942`, `fn_080217D0` |
| Option bytes | Before the C runtime starts, `fn_08020908` checks EOPB0 `& 7 = 2` and SSB `& 0x60 = 0`. Otherwise it unlocks flash, erases the user system data (keeping the read-protection state), writes EOPB0 = 2 and SSB = `0x0F`, and resets. EOPB0 = 2 is Artery's 384 KB SRAM setting, which the RAM layout needs (zero-init ends at `0x2005FBFF`). 🔶 Artery names SSB bits 5–6 as watchdog behaviour in Deepsleep/Standby. | ✅ `fn_08020908` → `fn_080217D0`, `fn_080217F0`, `fn_0802160C(2)`, `fn_0802178C(0x0F)`, reset `0x08035BF4` |
| Reset path | `0x08004AF8`: SP = `0x20001000`, option-byte check, then SP = the **bootloader's** initial SP from `0x08000000`, `SystemInit` (`fn_08016554`, sets VTOR = `0x08000000`), `__main`. `main()` = `fn_08033D08` sets VTOR = `0x08004800` (`fn_08035C18`). | ✅ |
| Clock | `fn_080392A4`: HICK → PLL (ns 48, ms 1, fr ÷8) = **48 MHz**; AHB ÷1, APB1/APB2 ÷2. The firmware's own `SystemCoreClock` routine (`fn_0803934C`) uses 8 MHz for the HICK PLL input. No crystal. `fn_080390A8` switches between this mode and a slower HICK-only mode (`[0x2000006A]`), re-timing TMR6/TMR7. | ✅ / 🔶 slow mode |
| RAM | RW data `0x20000000`–`0x20000823`, zero-init `0x20000824`–`0x2005FBFF`, stack top `0x200477C0` (inside the zero-init range) | ✅ scatter table |
| Watchdog | WDT ÷64, reload `0x752`: ~3 s at the nominal 40 kHz LICK. Kicked by `fn_0803B92C` (37 callers). | ✅ `fn_08035920` |
| SWD | `main()` gives PA14 (SWCLK) back to its SWD function (`fn_0800CF44`), then reconfigures it as a GPIO output driven low (`fn_0800CF84`, from `0x08033D82`). A debugger probably needs connect-under-reset ⚠️. | ✅ |
| USB | The app enumerates as a USB HID device (manufacturer "Godox", product "Godox_IAP", interface "HID IAP Interface") on OTGFS1 (`fn_0803A6C4`, IRQ 67). `fn_0801AD90` copies OUT reports to `0x20000B28` and sets `[0x2000002C]`, but nothing reads either ⚠️. The app has no jump to the bootloader and no reset on USB request. | ✅ class table `0x20000180`, descriptors `0x200001A8` (RW data) |
| Peripherals used | SPI1 (hot-shoe link), XMC (display bus at `0x6C000000`), ADC1, ERTC, WDT, PWC, TMR5/6/7, EXINT, OTGFS1, ACC. No USART, I2C or QSPI: the radio and the touch controller are bit-banged on GPIO. | ✅ literal and immediate census |

Interrupts in use: IRQ 3 ERTC wakeup `0x0800831B`, 6 EXINT0 `0x080083DD`, 8 EXINT2 `0x08008489`, 18 ADC `0x0800510D`, 23 EXINT9_5 `0x080084DD` (camera sync, below), 35 SPI1 `0x08012921`, 40 EXINT15_10 `0x0800841D`, 41 ERTC alarm `0x080082F5`, 50 TMR5 `0x08016AE9`, 54 TMR6 `0x08016B45`, 55 TMR7 `0x08016C39`, 56 and 59 DMA `0x08006E29`/`0x08006E41`, 67 OTGFS1 `0x08010AB5`. Names follow the STM32F4-compatible numbering; ADC, SPI1, OTGFS1 and EXINT9_5 are confirmed by their handlers.

## Update path

- The bootloader at `0x08000000`–`0x080047FF` (18 KB) is not in the file. G3 talks to it, not to the app.
- **Device Info → Update** (`固件升级`) sets `[0x20000070]` (`fn_0803A034`, short-click event). `fn_0801FEE4` then writes `0x55555555` to flash `0x080F7000` (file `0xF2800`, inside the padding) and powers the unit off through `fn_08010B9C`, which ends in MCU Standby (`fn_08035F2C`). ✅ The app never compares that word with `0x55555555`; at power-on `fn_08010C28` only erases a non-blank marker page. So the reader is the bootloader, and the button most likely makes the next start-up stay in USB update mode for G3 ⚠️.
- The bootloader area's last 16 bytes hold a byte that `main()` copies from **`0x080047F0`** to `[0x20000060]` at boot (`0x08033D56`). The app treats it as the expected model index (below); `0xFF` means unknown. Who writes it (factory or bootloader) is unknown ⚠️.
- Every full update rewrites the padding, so the settings page at `0x080F7800` comes back erased and `fn_08011284` restores defaults (magic `0x4B3C2D1E` missing) 🔶.
- An update also carries the hot-shoe MCU's image; the app re-flashes that MCU on a later boot if its bootloader asks for it ([Hot-shoe MCU](#hot-shoe-mcu)).

## One firmware for all X3 variants

The Device Info screen (`fn_08006FD8`) picks both the model name and the **displayed version** from a model index at `[0x20000033]`:

| Index | Name shown | Version shown | String |
|---|---|---|---|
| 1 | X3 C (Canon) | v1.37 | `0x080073D8` |
| 2 | **X3 N (Nikon)** | **v1.27** | `0x080073E8` |
| 3 | X3 S (Sony) | v1.25 | `0x080073E0` |
| 4 | X3 O (OM System/Olympus) | v1.11 | `0x080073F8` |
| 5 | X3 F (Fujifilm) | v1.21 | `0x080073F0` |
| 7 | X3 L (Leica) | v1.11 | `0x080073F8` |
| other | — | v0.98 | `0x080073D0` |

- ✅ The index is a **constant in the hot-shoe MCU's firmware**: its status frame carries `2` in byte 7 (H:`0x08005EE8` `movs r0, #2`, file `0xF76E8`). The main MCU copies frame bytes 1–0x17 to `0x20000CA3` (`0x08012F96`), and `fn_0800C198` takes the low nibble of `0x20000CA3[6]` (clamped to ≤ 10, else 1) at `0x0800C1F8`–`0x0800C20C`.
- ✅ Once after boot or after a hot-shoe update (`[0x200000B1]`), the parser compares the index with the bootloader byte `[0x20000060]`. On a mismatch it sets `[0x20000061]`, and `fn_0800E2BC` shows a "固件错误" (firmware error) popup (`0x0800E6E8`).
- ✅ 31 places in the app branch on `[0x20000033]` (sync modes, group lists, menus; see [UI and settings](#ui-settings-and-power)).
- 🔶 So the main app is shared by all six X3 variants, and the brand lives in the hot-shoe MCU's firmware (and hot-shoe hardware). The version label is a per-brand constant: this same main app would show v1.37 next to a Canon hot-shoe program.
- ⚠️ The X3 C/S/F/O/L downloads presumably carry the same main app with another hot-shoe image. Unverified without those files; `tools/compare_features.py` would show it.

## Radio

| Item | Detail | Evidence |
|---|---|---|
| Transceiver | **TI CC2500-compatible** 2.4 GHz chip. Its register map, command strobes (`0x33` SCAL, `0x34` SRX, `0x35` STX, `0x36` SIDLE, `0x39` SPWD, `0x3B` SFTX), PATABLE (`0x3E`) and status reads (`addr \| 0xC0`, e.g. RSSI at `0x34`) all match. Genuine TI part or clone is unknown ⚠️. | ✅ `fn_08023408` strobe, `fn_08023428` write, `fn_08023354` read, `fn_0802393A` burst write, `fn_0802341E` TX FIFO |
| Bus | Bit-banged SPI: CSn PC14, SCLK PC0, SI PC1 (MSB first), SO PC15 (also polled as CHIP_RDYn after CSn falls). GDO input on PB13. PC13 is an output whose purpose is unknown ⚠️. | ✅ `fn_08023664`, `fn_08023434`, `fn_08023964`, pin setup `fn_0800CB48` |
| Init | `fn_080231A4` (from `fn_08006F5C` at boot): 250 kBaud MSK (MDMCFG4/3/2 `0x1D`/`0x3B`/`0x73`), 30-of-32 sync-word bits, fixed 4-byte packets, no CRC and no whitening (PKTCTRL1/0 `0x00`/`0x00`), PATABLE `0xFE`. | ✅ |
| Channels | 32 user channels, each one fixed frequency (no hopping). Table at `0x08045270` (file `0x40A70`): three 33-byte arrays FREQ2/FREQ1/FREQ0, loaded by `fn_080146FC`. Channel 1 = 2413.00 MHz … channel 32 = 2464.50 MHz, 1.25–2.25 MHz apart (26 MHz crystal assumed). A 33rd entry is 2478.00 MHz. | ✅ |
| Wireless ID | OFF / 1–99 selects the **sync word**, not the frequency: `0xC368 / (ID + 1)` → SYNC1/SYNC0 (`fn_0801474C`); OFF uses `0xC368`. | ✅ |
| TX power | Trigger Dist writes PATABLE in `fn_0801286C`: **"1-100m" → `0xFF`**, the CC2500 maximum (≈ +1 dBm); "0-30m" → `0x46`. A third value, `0x81`, can't be selected from the two-item menu. | ✅ |

**Frames.**
- ✅ `fn_080117E8(target, cmd, value)` sends `[0xA9, target, cmd, value]` through `fn_08016F74` (TX FIFO, STX, 600 µs, SFTX, SIDLE). `fn_0801184C(cmd)` sends the short frame `[0xD5, cmd]` through `fn_08017014`. Both skip the send while `[0x20000146]` is set, and both hold PB12 high while sending.
- 🔶 Target `0x50` addresses all groups and `0x0A + n` group A–E. Command bytes include `0xB1` mode, `0xBD` power, `0xBC` FEC, `0xBE`/`0xBF` zoom, `0xD1` modelling lamp, `0xB3` channel, `0xB2` ID and `0xC0` sync mode. Zoom is sent through the byte table `0x0803C570` = 24, 24, 28, 35, 50, 70, 80, 105, 135, 200 mm.
- 🔶 **Fire:** the camera's sync signal arrives on EXINT line 7 (IRQ 23, `fn_080084DC`) and calls `fn_0800926C`. That sends `D5 09` twice, 100 µs apart, on one path and `A9 50 B4 xx` frames on the HSS path, and also uses `D5 19`.
- 🔶 **Receive:** only for the channel scan (`fn_0801153C`: SRX, 64 RSSI reads per channel) and for the XR "Wireless Sync" exchange. Normal shooting is transmit-only; no flash-ready reply was found ⚠️.

**RF test mode.** At power-on `main()` reads PB12 and PA9 twice, 20 ms apart (`0x08033DC4`–`0x08033DF8`). Unless both read high, it initialises the radio, shows a "CH n" screen with the current channel (`fn_0801232C`) and runs `fn_08011978`. That routine switches the CC2500 to serial-mode OOK settings (MDMCFG2 `0x33`, PKTCTRL0 `0x12`, MCSM1 `0x32`) and strobes STX in a loop on the current channel. It leaves once PA8 has read high and then low for 200 polls, restores the normal registers and continues booting. ✅ code path · 🔶 purpose (factory continuous-transmit test); PA8 is most likely the power key and PA9 the TEST key ([Keys](#ui-settings-and-power)).

## Hot-shoe MCU

A second processor sits between the camera's hot shoe and the main MCU. The main firmware file carries its program, and the main MCU flashes it over their SPI link.

| Item | Detail | Evidence |
|---|---|---|
| MCU | STM32F0-compatible: STM32F0 SPL `SystemInit` masks (`0x08FFB80C`, `0xFEF6FFFF`) on RCC `0x40021000`, GPIO at `0x48000000`. It writes VTOR, which a plain Cortex-M0 lacks, so it is an M0+ part or a clone 🔶. App at H:`0x08002000` (SP `0x20000730`) behind a ~8 KB bootloader that the file doesn't contain. The update streams 1 KB pages. | ✅ H:`fn_08005A3C`, H:`fn_08006D90` |
| Camera side | Bit-banged serial bus on GPIOB: PB3 clock, PB5 data out, PB4 data in, MSB first (H:`fn_08004818`). 🔶 PA15 is the bus handshake, PB7 the centre (X-sync) contact; the "single contact" mode (v1.13) uses only the latter. The Nikon command table is LZ-packed at H:`0x080074E0`. | ✅ / 🔶 |
| Link | SPI1 on both MCUs, the main MCU as master (`fn_080381A8`) and the hot-shoe MCU as slave (H:`fn_08003298`). A frame is a command byte, a payload and one additive checksum byte over the payload. The seed is `0xA1`, or command + 1 for the bootloader commands `0xC1`, `0xC3`, `0xC5`, `0xC6` and `0xC8`. `0xC0` block frames carry their own 16-bit sum instead (`fn_08013570`). Main IRQ handler `fn_08012920` → assembler `fn_08012D28`. | ✅ |
| Hot-shoe → main | `0xB0` status frame, 24 bytes (H:`fn_08005DE0`): ready flag, mode bits (HSS/FP), aperture, shutter, power, **byte 7 = model index 2**, byte 9 = constant 3 (meaning unknown), then per-group data. Relayed camera events use `0xB1`–`0xB9`. | ✅ / 🔶 field meanings |
| Main → hot-shoe | `0xA0` settings block (group modes and power, zoom, flags), applied by H:`fn_08007030`; `0xC5` keep-alive; bootloader commands below. | 🔶 |
| Version | No version string or number in the hot-shoe image. Device Info shows the main app's per-brand label. | ✅ absence |

**Re-flash on boot.** Unless the battery level `[0x20000069]` (0–4, from `fn_08005D68` and saved in the settings record) is 0, `main()` calls `fn_08023AA8` at every power-on (`0x08033F5E`). ✅ It returns at once if `0x080F8000`–`0x080FFFFF` is blank (byte sum `0x7F8000`). Otherwise it pulls PB12 and PC10 low and talks to the hot-shoe bootloader:

1. `0xC6` hello, repeated until acknowledged.
2. `0xC8` + 32-bit byte sum of the 32 KB window + length `0x8000`. The bootloader's reply byte (stored at `[0x20000116]` by the `0xC9` handler, `0x0801352E`) decides. 0 means no update: the main MCU sends `0xC5` and stops. 🔶 The bootloader presumably compares the sum with its installed program.
3. Otherwise: 32 pages × 16 blocks of `0xC0`, block index, `0x40`, 64 bytes, 16-bit sum; `0xC1` + 32-bit page sum after each 1 KB; `0xC3` at the end. The UI shows "热靴升级中" / "热靴升级完成" (hot shoe upgrading / complete).

✅ Additive sums are the only integrity data: no CRC, no signature. The bootloader region is never addressed by this protocol, so a bad hot-shoe program should be recoverable by flashing a good main image again ⚠️ (the bootloader's own behaviour is not in the file).

## UI, settings and power

| Item | Detail | Evidence |
|---|---|---|
| Display | 8-bit 8080-style panel on the XMC bus: commands to `0x6C000000`, data to `0x6C000001` (`fn_08025D7C`, `fn_08025D84`). Where the XMC timing is set up wasn't found. 🔶 Two panel types (`0x80`/`0x81`, `[0x20000173]`) are detected and saved with the settings; holding the dial push (PB15) at power-on forces a new detection. | ✅ bus · 🔶 panel types |
| Touch | Chipsemi CHSC-family controller (magic `'CHSC'` = `0x43534843` checked at `0x0803772C`). `fn_08035060` reads an 8-byte report from the controller's register `0x2000002C`: `0xFF`, touch state, 12-bit X/Y. 🔶 Bit-banged I²C on PA7 (clock) and PB1 (data). | ✅ / 🔶 pins |
| Keys | 🔶 Power PA8, TEST PA9, dial PC8/PC9, dial push PB15. | 🔶 |
| UI | 🔶 LVGL: object/style/event API, `\n`-separated roller lists (`0x080EC810`–`0x080ECBFF`), event code 4 = short click. Chinese and English text (`[0x200004C7]`, default English). | ✅ strings · 🔶 library |
| Settings | Stored as single RAM bytes, packed into a 138-byte record (`0x20000D80`: magic `0x4B3C2D1E` first, marker `0x5A` at `+0x87`) and written round-robin to 14 slots in flash page `0x080F7800`. The page is erased only when the slots run out. Load `fn_08011284` → unpack and clamp `fn_08026278`; defaults `fn_08007420`; save `fn_08013A68`, armed by a change detector (`fn_080068F8`) shortly after the last change and also run at power-off. | ✅ load, defaults · 🔶 save timing |
| Defaults | Channel 21, ID off, Trigger Dist "1-100m" (PATABLE `0xFF`), front-curtain sync, one-shot, zoom 24 mm, brightness 100, English, auto-off on (30 min), standby on (15 s). | ✅ `fn_08007420` |
| Auto-off | Off/on plus 30/60/90 min: u16 table at `0x0804902E` (file `0x4482E`) = 1800, 3600, 5400 s. 🔶 Counted down in the ERTC wake-up interrupt; at 0 the unit powers off (`fn_08010B9C` → MCU Standby). | ✅ table · 🔶 path |
| Standby | Off/on plus 15 s, 30 s, 1, 2, 3 min: u16 table at `0x08049034` (file `0x44834`) = 15, 30, 60, 120, 180 s. 🔶 Counted in the TMR7 interrupt; on expiry the screen dims and the MCU drops to its slow clock (`fn_0801FF64`). | ✅ table · 🔶 path |
| Battery | ADC1, battery input against the internal reference (8-sample averages, `fn_08005FB8`, `fn_08005D68`). Level 0–4 (`[0x20000069]`) from hysteresis tables at `0x0803C462`, `0x0803C46C`, `0x0803C476`. A reading ≥ 630 (the scale grows as the battery voltage falls) powers the unit off (`0x08005F4C`). | ✅ tables, cut-off compare · 🔶 sample count |

**Brand-dependent behaviour** (31 references to `[0x20000033]`):
- ✅ **TTL groups:** Canon, Sony, OM, Fuji and Leica get "GR A-E for TTL/M mode, GR F-9 for M mode only". Nikon gets "GR A-C for TTL/M mode, GR D-9 for M mode only" (`0x0800552A`). That matches Nikon CLS, which knows three remote groups.
- 🔶 With Nikon, rear-curtain sync is stored in a separate variable (`fn_08006C94`, `fn_08026278`). One settings tile is hidden for Fuji and Leica (`fn_08014790`). Sync options, zoom list, channels and timeouts look brand-independent.

**Maintenance features.** The RF test mode ([Radio](#radio)). 🔶 Factory reset from Setting → Reset, or by holding power + dial push, which shows "RESET OK" (`fn_080368F4`). 🔶 The Home screen has a lock; "Press for 2s" (长按2秒解锁) unlocks it.

## Modification assessment

Nothing in a trigger protects hardware the way the flash heat counters do, so there is no equivalent of the R and X tiers. Changing the image is mechanically easy: nothing checks it, and the bootloader that G3 talks to isn't part of the file, so re-flashing the OEM file should recover from a bad build (⚠️ untested on the X3N). What could be changed:

| Idea | Verdict | Why |
|---|---|---|
| More range / TX power | **Not possible in software, and not legal** | "1-100m" already writes PATABLE `0xFF`, the CC2500's maximum. More output needs an external amplifier and breaks the radio's type approval. |
| TTL on groups D/E with Nikon | No | The A–C limit mirrors Nikon CLS's three remote groups. The camera wouldn't meter more. |
| Use as another X3 variant | No | The brand is the hot-shoe hardware plus the hot-shoe program (constant 2) plus the bootloader byte. Another X3 file would only replace the hot-shoe program, which wouldn't fit the Nikon foot and triggers "firmware error". |
| Longer auto-off or standby | Possible, data only | u16 tables at file `0x4482E` (3 entries; u16 max 65535 s ≈ 18 h) and `0x44834` (5 entries); the menu labels stay as they are. Little value, since both can already be switched off in the menu. |
| Different defaults | Possible, code immediates in `fn_08007420` | Every update erases the settings page, so defaults come back after each update. Example: auto-off and standby default to on via `movs r4, #0x80` at `0x08007478` (file `0x2C78`). |
| Keep settings across updates | Not from the app image | The settings page lies inside the file's padding, so G3 always overwrites it. |
| Custom channel frequencies | Possible (table at file `0x40A70`), pointless | Every Godox receiver uses the same table; changing it breaks compatibility. |
| Version tag | Trivial | The 8-byte slot `"v1.27"` at `0x080073E8` (file `0x2BE8`), like the flash tiers' version tags. Only useful to mark a modified build. |
| Hot-shoe timing | Possible, risky, no known gain | Any change to the hot-shoe image makes the next boot re-flash the hot-shoe MCU. Nikon timing is set by the camera. |

**Verdict.** Nothing here is worth patching for normal use. The analysis is mainly useful as documentation: what the trigger does on the air, how updates work, and that its "1-100m" setting is already full power.

## Open questions

1. ⚠️ Which component writes the brand byte at `0x080047F0`, and whether the bootloader reads the `0x080F7000` update marker as inferred. Both need a dump of the bootloader (`0x08000000`–`0x080047FF`).
2. ⚠️ Confirm that the X3 C, S, F, O and L downloads share this main app and differ only in the hot-shoe image (compare files with `tools/compare_features.py`).
3. 🔶 The hot-shoe bootloader's decision rule after `0xC8` (sum compare assumed) and whether it verifies anything beyond additive sums.
4. 🔶 Meanings of the remaining radio command bytes (`0xB0`, `0xB6`, `0xB8`, `0xBA`, `0xC2`, `0xC4`, `0xC7`, `0xC9`, `0xCF`, `0xD0`), the XR "Wireless Sync" exchange (`fn_08014A10`) and the L-858 support added in v1.13.
5. ⚠️ Genuine CC2500 or clone, and the purpose of PC13. Exact hot-shoe MCU part number.
6. ⚠️ Whether PB12/PA9 at power-on really map to the TEST key and what PB12 drives during transmission.
