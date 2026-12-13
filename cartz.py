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
FLAG_N64_NORM = 0x20

SYSTEM_MAP = {
    "bin": 0, "gb": 1, "gbc": 2, "gba": 3,
    "nes": 4, "snes": 5, "sfc": 5, "smc": 5,
    "n64": 6, "z64": 6, "v64": 6,
    "md": 7, "gen": 7, "smd": 7,
}
SYSTEM_NAMES = {
    0: "BIN", 1: "GB", 2: "GBC", 3: "GBA",
    4: "NES", 5: "SNES", 6: "N64", 7: "MD",
}

def fnv1a_32(data: bytes) -> int:
    h = 2166136261
    for b in data:
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return h

def normalize_n64(data: bytes) -> tuple[bytes, bool]:
    if len(data) < 4:
        return data, False
    head = data[:4]
    if head == b"\x80\x37\x12\x40":  # .z64 big-endian
        return data, False
    if head == b"\x37\x80\x40\x12":  # .v64 byte-swapped (16-bit pairs)
        out = bytearray(len(data))
        out[0::2] = data[1::2]
        out[1::2] = data[0::2]
        return bytes(out), True
    if head == b"\x40\x12\x37\x80":  # .n64 little-endian (32-bit words)
        out = bytearray(len(data))
        out[0::4] = data[3::4]
        out[1::4] = data[2::4]
        out[2::4] = data[1::4]
        out[3::4] = data[0::4]
        return bytes(out), True
    return data, False

def detect_system_and_title(data: bytes, ext: str) -> tuple[int, str, str]:
    ext = ext.lower().lstrip(".")
    sys_id = SYSTEM_MAP.get(ext, 0)
    title = ""
    out_ext = ext or "bin"

    if len(data) >= 4 and data[:4] == b"NES\x1a":
        sys_id, out_ext = 4, "nes"
    elif len(data) >= 4 and data[:4] in (b"\x80\x37\x12\x40", b"\x37\x80\x40\x12", b"\x40\x12\x37\x80"):
        sys_id, out_ext = 6, "z64"
        if len(data) >= 0x34:
            title = data[0x20:0x34].decode("ascii", errors="ignore").strip("\x00 ")
    elif len(data) >= 0x150 and data[0x104:0x108] == b"\xce\xed\x66\x66":
        cgb = data[0x143]
        sys_id = 2 if (cgb & 0x80) else 1
        out_ext = "gbc" if sys_id == 2 else "gb"
        title = data[0x134:0x143].decode("ascii", errors="ignore").strip("\x00 ")
    elif len(data) >= 0xC0 and data[0x04:0x08] == b"\x24\xff\xae\x51":
        sys_id, out_ext = 3, "gba"
        title = data[0xA0:0xAC].decode("ascii", errors="ignore").strip("\x00 ")
    elif len(data) >= 0x110 and data[0x100:0x104] in (b"SEGA", b" SEG"):
        sys_id, out_ext = 7, "md"
        title = data[0x120:0x150].decode("ascii", errors="ignore").strip("\x00 ")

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
    # Only trim if at least 64 bytes of uniform padding exist
    if len(data) - idx >= 64:
        flag = FLAG_TRIM_FF if last == 0xFF else FLAG_TRIM_00
        return data[:idx], flag
    return data, 0

def pack_rom(src_path: Path, dst_path: Path, level: int = 9) -> dict:
    raw = src_path.read_bytes()
    sys_id, title, out_ext = detect_system_and_title(raw, src_path.suffix)
    flags = 0

    if sys_id == 6:
        raw, swapped = normalize_n64(raw)
        if swapped:
            flags |= FLAG_N64_NORM
            _, title, _ = detect_system_and_title(raw, "z64")

    orig_size = len(raw)
    crc = zlib.crc32(raw) & 0xFFFFFFFF
    fnv = fnv1a_32(raw)

    trimmed, trim_flag = trim_trailing_padding(raw)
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
        "name": src_path.stem + "." + out_ext,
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
    dst_path.write_bytes(out_bytes)
    return {
        "system": SYSTEM_NAMES.get(sys_id, "BIN"),
        "title": title,
        "orig_size": orig_size,
        "packed_size": len(out_bytes),
        "ratio": round(len(out_bytes) / max(1, orig_size), 4),
        "crc32": f"{crc:08x}",
        "fnv1a": f"{fnv:08x}",
    }

def unpack_rom(src_path: Path, dst_path: Path | None = None) -> dict:
    blob = src_path.read_bytes()
    if len(blob) < HEADER_SIZE or blob[:6] != MAGIC:
        raise ValueError("Not a valid CARTZ1 file.")
    magic, sys_id, flags, orig_size, trimmed_size, exp_crc, exp_fnv, meta_len, _ = struct.unpack(
        HEADER_FMT, blob[:HEADER_SIZE]
    )
    meta_end = HEADER_SIZE + meta_len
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
    got_crc = zlib.crc32(restored_bytes) & 0xFFFFFFFF
    got_fnv = fnv1a_32(restored_bytes)
    if got_crc != exp_crc or got_fnv != exp_fnv:
        raise ValueError(f"Checksum mismatch! CRC {got_crc:08x}/{exp_crc:08x}, FNV {got_fnv:08x}/{exp_fnv:08x}")

    if dst_path is not None:
        dst_path.write_bytes(restored_bytes)

    return {
        "system": SYSTEM_NAMES.get(sys_id, "BIN"),
        "name": meta.get("name", src_path.stem + ".bin"),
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
        print(json.dumps(pack_rom(args.input, out), indent=2))
    elif args.cmd == "unpack":
        info = unpack_rom(args.input, None)
        out = args.output or Path(info["name"])
        print(json.dumps(unpack_rom(args.input, out), indent=2))
    elif args.cmd == "info":
        print(json.dumps(unpack_rom(args.input, None), indent=2))

if __name__ == "__main__":
    main()
