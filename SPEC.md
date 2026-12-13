# CARTZ1 Binary Container Specification

A compact, cross-console cartridge archive format designed for bit-exact ROM restoration, instant CRC32/FNV-1a verification, and zero-overhead browser or native playback.

## 32-Byte Little-Endian Header Layout

| Offset | Size | Field | Description |
| :--- | :--- | :--- | :--- |
| `0x00` | `6 B` | `magic` | ASCII `"CARTZ1"` (`43 41 52 54 5A 31`) |
| `0x06` | `1 B` | `system` | `0`=Unknown/BIN, `1`=GB, `2`=GBC, `3`=GBA, `4`=NES, `5`=SNES, `6`=N64, `7`=MD |
| `0x07` | `1 B` | `flags` | Bits `0..2`: Codec (`0`=Raw, `1`=Deflate-Raw, `2`=Zstd); Bit `3` (`0x08`): Trimmed trailing `0xFF`; Bit `4` (`0x10`): Trimmed trailing `0x00`; Bit `5` (`0x20`): Normalized N64 `.v64`/`.n64` to `.z64` |
| `0x08` | `4 B` | `orig_size` | Exact byte length of the restored ROM (`uint32` LE) |
| `0x0C` | `4 B` | `trimmed_size` | Uncompressed byte length after padding trim (`uint32` LE) |
| `0x10` | `4 B` | `crc32` | IEEE 802.3 CRC32 of the **restored** ROM (`uint32` LE) |
| `0x14` | `4 B` | `fnv1a` | FNV-1a 32-bit hash of the **restored** ROM (`uint32` LE) |
| `0x18` | `2 B` | `meta_len` | Byte length of UTF-8 JSON metadata block (`uint16` LE) |
| `0x1A` | `6 B` | `reserved` | Zero-filled (`0x00`) for 32-byte alignment |
| `0x20` | `meta_len` | `metadata` | Optional UTF-8 JSON (`{"name":"...","title":"...","ext":"..."}`) |
| `0x20 + meta_len` | `...` | `payload` | Raw or compressed byte stream of `trimmed_size` bytes |
