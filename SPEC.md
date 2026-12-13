# CARTZ1 Binary Container Specification

A compact, cross-console cartridge archive format designed for 100% bit-exact ROM restoration, instant CRC32/FNV-1a verification, and zero-overhead browser or native playback.

## Scope
Designed for solid-state cartridge Mask ROMs and memory-mapped handheld/console images (`32 KB` – `128 MB`). Optical disc images (`.iso`, `.bin/.cue`, `.chd`, `.rvz`) should remain in random-access sector containers such as `.chd` or `.rvz`.

## 32-Byte Little-Endian Header Layout

| Offset | Size | Field | Description |
| :--- | :--- | :--- | :--- |
| `0x00` | `6 B` | `magic` | ASCII `"CARTZ1"` (`43 41 52 54 5A 31`) |
| `0x06` | `1 B` | `system` | `0`=BIN, `1`=GB, `2`=GBC, `3`=GBA, `4`=NES, `5`=SNES, `6`=N64, `7`=MD, `8`=SMS, `9`=GG, `10`=NDS, `11`=PCE, `12`=NGP, `13`=WS, `14`=LYNX, `15`=A26/A78 |
| `0x07` | `1 B` | `flags` | Bits `0..2`: Codec (`0`=Raw, `1`=Deflate-Raw); Bit `3` (`0x08`): Trimmed `0xFF`; Bit `4` (`0x10`): Trimmed `0x00`; Bit `5` (`0x20`): Source was `.v64` (byte-swapped); Bit `6` (`0x40`): Source was `.n64` (little-endian) |
| `0x08` | `4 B` | `orig_size` | Exact byte length of the restored ROM (`uint32` LE) |
| `0x0C` | `4 B` | `trimmed_size` | Uncompressed byte length after padding trim (`uint32` LE) |
| `0x10` | `4 B` | `crc32` | IEEE 802.3 CRC32 of the **exact original** ROM (`uint32` LE) |
| `0x14` | `4 B` | `fnv1a` | FNV-1a 32-bit hash of the **exact original** ROM (`uint32` LE) |
| `0x18` | `2 B` | `meta_len` | Byte length of UTF-8 JSON metadata block (`uint16` LE) |
| `0x1A` | `6 B` | `reserved` | Zero-filled (`0x00`) for 32-byte alignment |
| `0x20` | `meta_len` | `metadata` | Optional UTF-8 JSON (`{"name":"...","title":"...","ext":"..."}`) |
| `0x20 + meta_len` | `...` | `payload` | Raw or Deflate-Raw stream of `trimmed_size` bytes |
