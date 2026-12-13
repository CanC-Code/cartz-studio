# CARTZ2 Binary Container & Aligned Streaming Core Specification

A custom, self-contained cartridge archive format designed for:
1. **Domain-Specific Cartridge Compression** (`64 KB` sliding-window LZ77 + 12-bit rANS entropy coding + reversible 32-bit MIPS/ARM word-plane & 16-bit PCM DPCM transforms).
2. **O(1) Random-Access Bus Streaming (`libcartz_core.so`)** so aligned emulator cores read cartridge addresses directly from `.cartz` via an 8-slot LRU page cache without unpacking the ROM to storage or RAM.
3. **100% Bit-Exact Restoration** verified via per-page 8-bit hashes plus full-ROM IEEE 802.3 CRC32 and FNV-1a checksums.

## 32-Byte Little-Endian Header Layout (`CARTZ2`)

| Offset | Size | Field | Description |
| :--- | :--- | :--- | :--- |
| `0x00` | `6 B` | `magic` | ASCII `"CARTZ2"` (`43 41 52 54 5A 32`) |
| `0x06` | `1 B` | `system` | `0`=BIN, `1`=GB, `2`=GBC, `3`=GBA, `4`=NES, `5`=SNES, `6`=N64, `7`=MD, `8`=SMS, `9`=GG, `10`=NDS, `11`=PCE, `12`=NGP, `13`=WS, `14`=LYNX, `15`=A26/A78 |
| `0x07` | `1 B` | `flags` | Bit `3` (`0x08`): Trimmed `0xFF`; Bit `4` (`0x10`): Trimmed `0x00`; Bit `5` (`0x20`): Source `.v64`; Bit `6` (`0x40`): Source `.n64` |
| `0x08` | `4 B` | `orig_size` | Exact byte length of restored ROM (`uint32` LE) |
| `0x0C` | `4 B` | `trimmed_size` | Byte length after trailing padding trim (`uint32` LE) |
| `0x10` | `4 B` | `crc32` | IEEE 802.3 CRC32 of exact original ROM (`uint32` LE) |
| `0x14` | `4 B` | `fnv1a` | FNV-1a 32-bit hash of exact original ROM (`uint32` LE) |
| `0x18` | `2 B` | `meta_len` | UTF-8 JSON metadata byte length (`uint16` LE) |
| `0x1A` | `4 B` | `page_count` | Number of `64 KB` (`65536 B`) pages (`uint32` LE) |
| `0x1E` | `2 B` | `reserved` | Zero-filled (`0x00`) |
| `0x20` | `meta_len` | `metadata` | UTF-8 JSON (`{"name":"...","title":"...","ext":"..."}`) |
| `0x20 + meta_len` | `page_count * 8` | `page_table` | Array of 8-byte `PageEntry` records (`uint32 offset`, `uint16 stored_size`, `uint8 mode`, `uint8 page_hash`) |
| `...` | `...` | `payload` | Concatenated encoded page payloads |
