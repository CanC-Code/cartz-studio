#!/usr/bin/env python3
import argparse
import json
import struct
import zlib
from pathlib import Path

MAGIC = b"CARTZ1"
HEADER_FMT = "<6sBBIIIIH6s"
HEADER_SIZE = 32

CODEC_RAW = 0
CODEC_DEFLATE = 1

FLAG_TRIM_FF = 0x08
FLAG_TRIM_00 = 0x10
FLAG_N64_V64 = 0x20
FLAG_N64_N64 = 0x40

SYSTEM_MAP = {
    "bin": 0,
    "gb": 1,
    "gbc": 2,
    "gba": 3,
    "nes": 4, "fds": 4, "unf": 4,
    "snes": 5, "sfc": 5, "smc": 5,
    "n64": 6, "z64": 6, "v64": 6,
    "md": 7, "gen": 7, "smd": 7, "32x": 7,
    "sms": 8,
    "gg": 9,
    "nds": 10,
    "pce": 11,
    "ngp": 12, "ngc": 12,
    "ws": 13, "wsc": 13,
    "lnx": 14,
    "a26": 15, "a78": 15,
}

SYSTEM_NAMES = {
    0: "BIN", 1: "GB", 2: "GBC", 3: "GBA",
    4: "NES", 5: "SNES", 6: "N64", 7: "MD",
    8: "SMS", 9: "GG", 10: "NDS", 11: "PCE",
    12: "NGP", 13: "WS", 14: "LYNX", 15: "ATARI",
}

def fnv1a_32(data: bytes) -> int:
    h = 2166136261
    for b in data:
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return h

def swap_v64(data: bytes) -> bytes:
    out = bytearray(data)
    limit = len(out) - (len(out) % 2)
    out[0:limit:2], out[1:limit:2] = data[1:limit:2], data[0:limit:2]
    return bytes(out)

def swap_n64_le(data: bytes) -> bytes:
    out = bytearray(data)
    limit = len(out) - (len(out) % 4)
    out[0:limit:4] = data[3:limit:4]
    out[1:limit:4] = data[2:limit:4]
    out[2:limit:4] = data[1:limit:4]
    out[3:limit:4] = data[0:limit:4]
    return bytes(out)

def normalize_n64(data: bytes) -> tuple[bytes, int]:
    if len(data) < 4:
        return data, 0
    head = data[:4]
    if head == b"\x80\x37\x12\x40":
        return data, 0
    if head == b"\x37\x80\x40\x12":
        return swap_v64(data), FLAG_N64_V64
    if head == b"\x40\x12\x37\x80":
        return swap_n64_le(data), FLAG_N64_N64
    return data, 0

def restore_n64_endian(data: bytes, flags: int) -> bytes:
    if flags & FLAG_N64_V64:
        return swap_v64(data)
    if flags & FLAG_N64_N64:
        return swap_n64_le(data)
    return data

def _score_snes_header(data: bytes, offset: int) -> bool:
    if len(data) < offset + 32:
        return False
    comp = struct.unpack_from("<H", data, offset + 28)[0]
    chksum = struct.unpack_from("<H", data, offset + 30)[0]
    return (comp ^ chksum) == 0xFFFF and chksum != 0

def detect_system_and_title(data: bytes, ext: str) -> tuple[int, str, str]:
    ext = ext.lower().lstrip(".")
    sys_id = SYSTEM_MAP.get(ext, 0)
    title = ""
    out_ext = ext or "bin"

    if len(data) >= 4 and data[:4] == b"NES\x1a":
        sys_id, out_ext = 4, ext if ext in ("nes", "unf") else "nes"
    elif len(data) >= 4 and data[:4] in (b"\x80\x37\x12\x40", b"\x37\x80\x40\x12", b"\x40\x12\x37\x80"):
        sys_id = 6
        out_ext = ext if ext in ("z64", "v64", "n64") else "z64"
        z64, _ = normalize_n64(data[:0x40])
        if len(z64) >= 0x34:
            title = z64[0x20:0x34].decode("ascii", errors="ignore").strip("\x00 ")
    elif len(data) >= 0x150 and data[0x104:0x108] == b"\xce\xed\x66\x66":
        cgb = data[0x143]
        sys_id = 2 if (cgb & 0x80) else 1
        out_ext = "gbc" if sys_id == 2 else "gb"
        title = data[0x134:0x143].decode("ascii", errors="ignore").strip("\x00 ")
    elif len(data) >= 0xC0 and data[0x04:0x08] == b"\x24\xff\xae\x51":
        sys_id, out_ext = 3, "gba"
        title = data[0xA0:0xAC].decode("ascii", errors="ignore").strip("\x00 ")
    elif len(data) >= 0x160 and data[0xC0:0xC4] == b"\x24\xff\xae\x51" and ext == "nds":
        sys_id, out_ext = 10, "nds"
        title = data[0x00:0x0C].decode("ascii", errors="ignore").strip("\x00 ")
    elif len(data) >= 0x150 and data[0x100:0x104] in (b"SEGA", b" SEG"):
        sys_id = 7
        out_ext = ext if ext in ("md", "gen", "32x") else "md"
        title = data[0x120:0x150].decode("ascii", errors="ignore").strip("\x00 ")
    elif len(data) >= 0x8000 and data[0x7FF0:0x7FF8] == b"TMR SEGA":
        sys_id = 9 if ext == "gg" else 8
        out_ext = "gg" if sys_id == 9 else "sms"
    elif len(data) >= 4 and data[:4] == b"LYNX":
        sys_id, out_ext = 14, "lnx"
        title = data[0x0A:0x2A].decode("ascii", errors="ignore").strip("\x00 ")
    elif len(data) >= 0x10020:
        smc_shift = 512 if (len(data) % 1024 == 512) else 0
        for base in (0x7FC0 + smc_shift, 0xFFC0 + smc_shift):
            if _score_snes_header(data, base):
                sys_id = 5
                out_ext = ext if ext in ("sfc", "smc") else "sfc"
                title = data[base:base + 21].decode("ascii", errors="ignore").strip("\x00 ")
                break

    return sys_id, title, out_ext

def trim_trailing_padding(data: bytes) -> tuple[bytes, int]:
    if len(data) <= 256:
        return data, 0
    last = data[-1]
    if last not in (0xFF, 0x00):
        return data, 0
    idx = len(data)
    while idx > 256 and data[idx - 1] == last:
        idx -= 1
    if len(data) - idx >= 64:
        flag = FLAG_TRIM_FF if last == 0xFF else FLAG_TRIM_00
        return data[:idx], flag
    return data, 0

def pack_bytes(raw: bytes, filename: str = "rom.bin", level: int = 9) -> tuple[bytes, dict]:
    p = Path(filename)
    sys_id, title, out_ext = detect_system_and_title(raw, p.suffix)
    orig_size = len(raw)
    crc = zlib.crc32(raw) & 0xFFFFFFFF
    fnv = fnv1a_32(raw)

    flags = 0
    working = raw
    if sys_id == 6:
        working, n64_flag = normalize_n64(working)
        flags |= n64_flag

    trimmed, trim_flag = trim_trailing_padding(working)
    flags |= trim_flag
    trimmed_size = len(trimmed)

    cobj = zlib.compressobj(level=level, method=zlib.DEFLATED, wbits=-15)
    compressed = cobj.compress(trimmed) + cobj.flush()

    if len(compressed) < trimmed_size:
        payload = compressed
        codec = CODEC_DEFLATE
    else:
        payload = trimmed
        codec = CODEC_RAW

    flags |= (codec & 0x07)
    meta = json.dumps({
        "name": p.name if p.suffix else f"{p.stem}.{out_ext}",
        "title": title,
        "ext": out_ext,
    }, separators=(",", ":")).encode("utf-8")

    header = struct.pack(
        HEADER_FMT,
        MAGIC,
        sys_id,
        flags,
        orig_size,
        trimmed_size,
        crc,
        fnv,
        len(meta),
        b"\x00" * 6,
    )
    out_bytes = header + meta + payload
    return out_bytes, {
        "system": SYSTEM_NAMES.get(sys_id, "BIN"),
        "title": title,
        "orig_size": orig_size,
        "packed_size": len(out_bytes),
        "ratio": round(len(out_bytes) / max(1, orig_size), 4),
        "crc32": f"{crc:08x}",
        "fnv1a": f"{fnv:08x}",
    }

def unpack_bytes(blob: bytes) -> tuple[bytes, dict]:
    if len(blob) < HEADER_SIZE or blob[:6] != MAGIC:
        raise ValueError("Not a valid CARTZ1 file.")
    magic, sys_id, flags, orig_size, trimmed_size, exp_crc, exp_fnv, meta_len, _ = struct.unpack(
        HEADER_FMT, blob[:HEADER_SIZE]
    )
    meta_end = HEADER_SIZE + meta_len
    if meta_end > len(blob):
        raise ValueError("Truncated metadata block.")
    meta = json.loads(blob[HEADER_SIZE:meta_end].decode("utf-8")) if meta_len else {}
    payload = blob[meta_end:]

    codec = flags & 0x07
    if codec == CODEC_RAW:
        trimmed = payload
    elif codec == CODEC_DEFLATE:
        trimmed = zlib.decompress(payload, wbits=-15)
    else:
        raise ValueError(f"Unsupported codec ID: {codec}")

    if len(trimmed) != trimmed_size:
        raise ValueError(f"Trimmed size mismatch: got {len(trimmed)}, expected {trimmed_size}")

    restored = bytearray(trimmed)
    if orig_size > trimmed_size:
        pad_byte = 0xFF if (flags & FLAG_TRIM_FF) else 0x00
        restored.extend(bytes([pad_byte]) * (orig_size - trimmed_size))

    restored_bytes = bytes(restored)
    if sys_id == 6:
        restored_bytes = restore_n64_endian(restored_bytes, flags)

    got_crc = zlib.crc32(restored_bytes) & 0xFFFFFFFF
    got_fnv = fnv1a_32(restored_bytes)
    if got_crc != exp_crc or got_fnv != exp_fnv:
        raise ValueError(f"Checksum mismatch! CRC {got_crc:08x}/{exp_crc:08x}, FNV {got_fnv:08x}/{exp_fnv:08x}")

    return restored_bytes, {
        "system": SYSTEM_NAMES.get(sys_id, "BIN"),
        "name": meta.get("name", "restored.bin"),
        "title": meta.get("title", ""),
        "orig_size": orig_size,
        "crc32": f"{got_crc:08x}",
        "fnv1a": f"{got_fnv:08x}",
        "verified": True,
    }

def main():
    p = argparse.ArgumentParser(description="CARTZ1 ROM Compressor & Verifier")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_pack = sub.add_parser("pack", help="Pack a ROM into .cartz")
    p_pack.add_argument("input", type=Path)
    p_pack.add_argument("-o", "--output", type=Path)

    p_unpack = sub.add_parser("unpack", help="Unpack and verify a .cartz file")
    p_unpack.add_argument("input", type=Path)
    p_unpack.add_argument("-o", "--output", type=Path)

    p_info = sub.add_parser("info", help="Verify and inspect a .cartz file without writing")
    p_info.add_argument("input", type=Path)

    args = p.parse_args()
    if args.cmd == "pack":
        out = args.output or args.input.with_suffix(".cartz")
        packed, info = pack_bytes(args.input.read_bytes(), args.input.name)
        out.write_bytes(packed)
        print(json.dumps(info, indent=2))
    elif args.cmd == "unpack":
        restored, info = unpack_bytes(args.input.read_bytes())
        out = args.output or Path(info["name"])
        out.write_bytes(restored)
        print(json.dumps(info, indent=2))
    elif args.cmd == "info":
        _, info = unpack_bytes(args.input.read_bytes())
        print(json.dumps(info, indent=2))

if __name__ == "__main__":
    main()
