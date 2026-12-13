#!/usr/bin/env python3
import os
import struct
from cartz import pack_bytes, unpack_bytes

def make_gb(gbc=False, pad=0xFF):
    buf = bytearray(0x200)
    buf[0x104:0x108] = b"\xce\xed\x66\x66"
    buf[0x134:0x13C] = b"TESTGAME"
    buf[0x143] = 0x80 if gbc else 0x00
    buf.extend(bytes([pad]) * 4096)
    return bytes(buf)

def make_gba():
    buf = bytearray(0x200)
    buf[0x04:0x08] = b"\x24\xff\xae\x51"
    buf[0xA0:0xA8] = b"GBATITLE"
    buf.extend(b"\x00" * 8192)
    return bytes(buf)

def make_nes():
    return b"NES\x1a\x02\x01\x00\x00" + b"\x00" * 8 + os.urandom(32768 + 8192)

def make_snes(smc_header=False):
    rom = bytearray(0x10000)
    title = b"SNES TEST ROM        "
    rom[0x7FC0:0x7FD5] = title
    chksum = 0x1234
    comp = chksum ^ 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, comp, chksum)
    return (b"\x00" * 512 + bytes(rom)) if smc_header else bytes(rom)

def make_n64(endian="z64"):
    base = bytearray(16384)
    base[0:4] = b"\x80\x37\x12\x40"
    base[0x20:0x2B] = b"N64 SAMPLE "
    for i in range(0x40, len(base), 4):
        struct.pack_into(">I", base, i, (i * 2654435761) & 0xFFFFFFFF)
    if endian == "v64":
        out = bytearray(len(base))
        out[0::2], out[1::2] = base[1::2], base[0::2]
        return bytes(out)
    if endian == "n64":
        out = bytearray(len(base))
        out[0::4], out[1::4], out[2::4], out[3::4] = base[3::4], base[2::4], base[1::4], base[0::4]
        return bytes(out)
    return bytes(base)

def make_md():
    buf = bytearray(0x400)
    buf[0x100:0x104] = b"SEGA"
    buf[0x120:0x12B] = b"GENESIS ROM"
    return bytes(buf)

def make_sms():
    buf = bytearray(0x8200)
    buf[0x7FF0:0x7FF8] = b"TMR SEGA"
    return bytes(buf)

def run_tests():
    cases = [
        ("empty.bin", b"", "BIN"),
        ("tiny.bin", b"abc", "BIN"),
        ("incompressible.bin", os.urandom(4096), "BIN"),
        ("game.gb", make_gb(False, 0xFF), "GB"),
        ("game.gbc", make_gb(True, 0x00), "GBC"),
        ("game.gba", make_gba(), "GBA"),
        ("game.nes", make_nes(), "NES"),
        ("game.sfc", make_snes(False), "SNES"),
        ("game.smc", make_snes(True), "SNES"),
        ("game.z64", make_n64("z64"), "N64"),
        ("game.v64", make_n64("v64"), "N64"),
        ("game.n64", make_n64("n64"), "N64"),
        ("game.md", make_md(), "MD"),
        ("game.sms", make_sms(), "SMS"),
        ("game.gg", make_sms(), "GG"),
        ("game.nds", b"NDSTITLE\x00\x00\x00\x00" + b"\x00" * 0xB4 + b"\x24\xff\xae\x51" + b"\x00" * 0x100, "NDS"),
        ("game.pce", os.urandom(8192), "PCE"),
        ("game.ws", os.urandom(8192), "WS"),
        ("game.ngp", os.urandom(8192), "NGP"),
        ("game.lnx", b"LYNX" + b"\x00" * 6 + b"LYNXGAME" + b"\x00" * 128, "LYNX"),
    ]

    for fname, raw, expected_sys in cases:
        packed, pinfo = pack_bytes(raw, fname)
        assert pinfo["system"] == expected_sys, f"{fname}: expected {expected_sys}, got {pinfo['system']}"
        restored, uinfo = unpack_bytes(packed)
        assert restored == raw, f"{fname}: restored bytes differ from original!"
        assert uinfo["verified"] is True
        print(f"PASS  {fname:20s} -> {expected_sys:5s} ({len(raw):6d} B -> {len(packed):6d} B)")

    # Verify bit-flip corruption is caught
    packed, _ = pack_bytes(make_gb(), "corrupt.gb")
    corrupted = bytearray(packed)
    corrupted[-1] ^= 0x01
    try:
        unpack_bytes(bytes(corrupted))
        raise AssertionError("Corrupted payload was not rejected!")
    except Exception:
        print("PASS  bit-flip corruption detected and rejected")

if __name__ == "__main__":
    run_tests()
