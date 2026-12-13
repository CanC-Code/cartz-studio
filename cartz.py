#!/usr/bin/env python3
import argparse
import json
import struct
import zlib
from pathlib import Path

MAGIC_V1 = b"CARTZ1"
MAGIC_V2 = b"CARTZ2"
HEADER_FMT_V1 = "<6sBBIIIIH6s"
HEADER_FMT_V2 = "<6sBBIIIIHI2s"
HEADER_SIZE = 32
PAGE_SIZE = 65536

MODE_RAW = 0
MODE_CONST = 1
MODE_LZ_RANS = 2
MODE_WORD32_RANS = 3
MODE_DPCM16_RANS = 4

MODE_LOGIC_GRAMMAR = 5

def compress_logic_grammar(src: bytes) -> bytes | None:
    from collections import Counter
    n = len(src)
    words = n // 4
    if words < 256:
        return None
    from collections import defaultdict
    orig_skel = [(src[i * 4] << 8) | src[i * 4 + 1] for i in range(words)]
    seq = list(orig_skel)
    buckets = defaultdict(list)
    for i, sk in enumerate(orig_skel):
        buckets[sk].append((src[i * 4 + 2], src[i * 4 + 3]))
    grp_hi = bytearray()
    grp_lo = bytearray()
    for sk in sorted(buckets):
        for hi, lo in buckets[sk]:
            grp_hi.append(hi)
            grp_lo.append(lo)
    ctx_hi = bytes(grp_hi)
    ctx_lo = bytes(grp_lo)

    rules = []
    for _ in range(256):
        if len(seq) < 32:
            break
        pairs = Counter(zip(seq, seq[1:]))
        if not pairs:
            break
        (a, b), count = pairs.most_common(1)[0]
        if count < 6:
            break
        sym = 0x10000 + len(rules)
        rules.append((a, b))
        new_seq = []
        i = 0
        while i < len(seq):
            if i + 1 < len(seq) and seq[i] == a and seq[i + 1] == b:
                new_seq.append(sym)
                i += 2
            else:
                new_seq.append(seq[i])
                i += 1
        seq = new_seq

    if not rules:
        return None

    flag_bytes = (len(seq) + 7) // 8
    sym_lo = bytes(s & 0xFF for s in seq)
    sym_hi = bytes((s >> 8) & 0xFF for s in seq)
    sym_flg = bytearray(flag_bytes)
    for i, s in enumerate(seq):
        if s >= 0x10000:
            sym_flg[i >> 3] |= 1 << (i & 7)

    c_slo = compress_lz_rans(sym_lo)
    c_shi = compress_lz_rans(sym_hi)
    c_sflg = compress_lz_rans(bytes(sym_flg))
    c_chi = compress_lz_rans(ctx_hi)
    c_clo = compress_lz_rans(ctx_lo)

    out = bytearray(struct.pack("<HHIIIII", len(rules), len(seq), len(c_slo), len(c_shi), len(c_sflg), len(c_chi), len(c_clo)))
    for a, b in rules:
        flags = (1 if a >= 0x10000 else 0) | (2 if b >= 0x10000 else 0)
        out.extend(struct.pack("<HHB", a & 0xFFFF, b & 0xFFFF, flags))
    out.extend(c_slo)
    out.extend(c_shi)
    out.extend(c_sflg)
    out.extend(c_chi)
    out.extend(c_clo)
    out.extend(src[words * 4:])
    return bytes(out)

def decompress_logic_grammar(src: bytes, dst_len: int) -> bytes:
    words = dst_len // 4
    tail_len = dst_len - words * 4
    if len(src) < 24 + tail_len:
        raise ValueError("Truncated logic grammar stream")
    rule_cnt, tok_cnt, l_slo, l_shi, l_sflg, l_chi, l_clo = struct.unpack_from("<HHIIIII", src, 0)
    pos = 24 + rule_cnt * 5
    if pos + l_slo + l_shi + l_sflg + l_chi + l_clo + tail_len != len(src):
        raise ValueError("Corrupt logic grammar lengths")

    rules = []
    for i in range(rule_cnt):
        a_lo, b_lo, flags = struct.unpack_from("<HHB", src, 24 + i * 5)
        a = a_lo | (0x10000 if (flags & 1) else 0)
        b = b_lo | (0x10000 if (flags & 2) else 0)
        if a >= 0x10000 + i or b >= 0x10000 + i:
            raise ValueError("Cyclic logic grammar rule")
        rules.append((a, b))

    flag_bytes = (tok_cnt + 7) // 8
    sym_lo = decompress_lz_rans(src[pos : pos + l_slo], tok_cnt)
    pos += l_slo
    sym_hi = decompress_lz_rans(src[pos : pos + l_shi], tok_cnt)
    pos += l_shi
    sym_flg = decompress_lz_rans(src[pos : pos + l_sflg], flag_bytes)
    pos += l_sflg
    ctx_hi = decompress_lz_rans(src[pos : pos + l_chi], words)
    pos += l_chi
    ctx_lo = decompress_lz_rans(src[pos : pos + l_clo], words)
    pos += l_clo

    from collections import Counter
    skel_out = []
    for t in range(tok_cnt):
        root = sym_lo[t] | (sym_hi[t] << 8) | (0x10000 if (sym_flg[t >> 3] & (1 << (t & 7))) else 0)
        stack = [root]
        while stack:
            s = stack.pop()
            if s < 0x10000:
                if len(skel_out) >= words:
                    raise ValueError("Logic grammar word overflow")
                skel_out.append(s)
            else:
                a, b = rules[s - 0x10000]
                stack.append(b)
                stack.append(a)
    if len(skel_out) != words:
        raise ValueError("Logic grammar word underflow")

    counts = Counter(skel_out)
    offsets = {}
    run = 0
    for sk in sorted(counts):
        offsets[sk] = run
        run += counts[sk]

    dst = bytearray(dst_len)
    for i, sk in enumerate(skel_out):
        pos_idx = offsets[sk]
        offsets[sk] = pos_idx + 1
        dst[i * 4 + 0] = (sk >> 8) & 0xFF
        dst[i * 4 + 1] = sk & 0xFF
        dst[i * 4 + 2] = ctx_hi[pos_idx]
        dst[i * 4 + 3] = ctx_lo[pos_idx]
    if tail_len:
        dst[words * 4:] = src[pos : pos + tail_len]
    return bytes(dst)


FLAG_TRIM_FF = 0x08
FLAG_TRIM_00 = 0x10
FLAG_N64_V64 = 0x20
FLAG_N64_N64 = 0x40

RANS_BITS = 12
RANS_SCALE = 1 << RANS_BITS
RANS_L = 1 << 23

SYSTEM_MAP = {
    "bin": 0, "gb": 1, "gbc": 2, "gba": 3,
    "nes": 4, "fds": 4, "unf": 4,
    "snes": 5, "sfc": 5, "smc": 5,
    "n64": 6, "z64": 6, "v64": 6,
    "md": 7, "gen": 7, "smd": 7, "32x": 7,
    "sms": 8, "gg": 9, "nds": 10, "pce": 11,
    "ngp": 12, "ngc": 12, "ws": 13, "wsc": 13,
    "lnx": 14, "a26": 15, "a78": 15,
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

def page_hash8(data: bytes) -> int:
    h = fnv1a_32(data)
    return ((h ^ (h >> 8) ^ (h >> 16) ^ (h >> 24)) & 0xFF)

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

def filter_word32_forward(src: bytes) -> bytes:
    n = len(src)
    words = n // 4
    out = bytearray(n)
    for i in range(words):
        w = struct.unpack_from(">I", src, i * 4)[0]
        op = w >> 26
        if op in (2, 3):
            target = w & 0x03FFFFFF
            rel = (target - i) & 0x03FFFFFF
            w = (op << 26) | rel
        out[i] = (w >> 24) & 0xFF
        out[words + i] = (w >> 16) & 0xFF
        out[words * 2 + i] = (w >> 8) & 0xFF
        out[words * 3 + i] = w & 0xFF
    out[words * 4:] = src[words * 4:]
    return bytes(out)

def filter_word32_inverse(src: bytes) -> bytes:
    n = len(src)
    words = n // 4
    out = bytearray(n)
    for i in range(words):
        w = (src[i] << 24) | (src[words + i] << 16) | (src[words * 2 + i] << 8) | src[words * 3 + i]
        op = w >> 26
        if op in (2, 3):
            rel = w & 0x03FFFFFF
            target = (rel + i) & 0x03FFFFFF
            w = (op << 26) | target
        struct.pack_into(">I", out, i * 4, w)
    out[words * 4:] = src[words * 4:]
    return bytes(out)

def filter_dpcm16_forward(src: bytes) -> bytes:
    n = len(src)
    samples = n // 2
    out = bytearray(n)
    prev = 0
    for i in range(samples):
        cur = (src[i * 2] << 8) | src[i * 2 + 1]
        diff = (cur - prev) & 0xFFFF
        out[i * 2] = diff >> 8
        out[i * 2 + 1] = diff & 0xFF
        prev = cur
    if n & 1:
        out[-1] = src[-1]
    return bytes(out)

def filter_dpcm16_inverse(src: bytes) -> bytes:
    n = len(src)
    samples = n // 2
    out = bytearray(n)
    prev = 0
    for i in range(samples):
        diff = (src[i * 2] << 8) | src[i * 2 + 1]
        cur = (prev + diff) & 0xFFFF
        out[i * 2] = cur >> 8
        out[i * 2 + 1] = cur & 0xFF
        prev = cur
    if n & 1:
        out[-1] = src[-1]
    return bytes(out)

def lz77_encode(src: bytes) -> bytes:
    n = len(src)
    out = bytearray()
    head = [-1] * 65536
    prev = [-1] * n
    pos = 0
    lit_start = 0

    def flush_literals(end_pos: int):
        nonlocal lit_start
        while lit_start < end_pos:
            chunk = min(128, end_pos - lit_start)
            out.append(chunk - 1)
            out.extend(src[lit_start:lit_start + chunk])
            lit_start += chunk

    while pos < n:
        best_len = 0
        best_off = 0
        if pos + 3 <= n:
            h = ((src[pos] * 2654435761) ^ (src[pos + 1] << 8) ^ src[pos + 2]) & 0xFFFF
            cur = head[h]
            prev[pos] = cur
            head[h] = pos
            chain = 0
            max_len = min(130, n - pos)
            while cur >= 0 and (pos - cur) <= 65535 and chain < 32:
                if src[cur + best_len] == src[pos + best_len]:
                    l = 0
                    while l < max_len and src[cur + l] == src[pos + l]:
                        l += 1
                    if l >= 3 and l > best_len:
                        best_len = l
                        best_off = pos - cur
                        if best_len == max_len:
                            break
                cur = prev[cur]
                chain += 1

        if best_len >= 3:
            flush_literals(pos)
            out.append(0x80 | (best_len - 3))
            out.append(best_off & 0xFF)
            out.append((best_off >> 8) & 0xFF)
            for k in range(1, best_len):
                if pos + k + 3 <= n:
                    h = ((src[pos + k] * 2654435761) ^ (src[pos + k + 1] << 8) ^ src[pos + k + 2]) & 0xFFFF
                    prev[pos + k] = head[h]
                    head[h] = pos + k
            pos += best_len
            lit_start = pos
        else:
            pos += 1
    flush_literals(n)
    return bytes(out)

def lz77_decode(src: bytes, dst_len: int) -> bytes:
    sp = 0
    src_len = len(src)
    dst = bytearray()
    while sp < src_len:
        ctrl = src[sp]
        sp += 1
        if (ctrl & 0x80) == 0:
            run = (ctrl & 0x7F) + 1
            if sp + run > src_len or len(dst) + run > dst_len:
                raise ValueError("Corrupt LZ77 literal run")
            dst.extend(src[sp:sp + run])
            sp += run
        else:
            mlen = (ctrl & 0x7F) + 3
            if sp + 2 > src_len or len(dst) + mlen > dst_len:
                raise ValueError("Corrupt LZ77 match")
            off = src[sp] | (src[sp + 1] << 8)
            sp += 2
            if off == 0 or off > len(dst):
                raise ValueError("Invalid LZ77 offset")
            for _ in range(mlen):
                dst.append(dst[-off])
    if len(dst) != dst_len:
        raise ValueError("LZ77 output length mismatch")
    return bytes(dst)

def rans_compress(src: bytes) -> bytes | None:
    n = len(src)
    if n == 0:
        return None
    raw_freq = [0] * 256
    for b in src:
        raw_freq[b] += 1

    freq = [0] * 256
    sum_f = 0
    max_sym = 0
    for i in range(256):
        if raw_freq[i] > 0:
            f = max(1, (raw_freq[i] * RANS_SCALE) // n)
            freq[i] = f
            sum_f += f
            if f > freq[max_sym]:
                max_sym = i
    while sum_f > RANS_SCALE:
        if freq[max_sym] > 1:
            freq[max_sym] -= 1
            sum_f -= 1
        else:
            for i in range(256):
                if freq[i] > 1 and sum_f > RANS_SCALE:
                    freq[i] -= 1
                    sum_f -= 1
    while sum_f < RANS_SCALE:
        freq[max_sym] += 1
        sum_f += 1

    nz = sum(1 for f in freq if f > 0)
    if nz == 0 or nz == 256:
        return None

    cum = [0] * 256
    c = 0
    for i in range(256):
        cum[i] = c
        c += freq[i]

    bit_bytes = bytearray()
    x = RANS_L
    for s in reversed(src):
        f = freq[s]
        x_max = ((RANS_L >> RANS_BITS) << 8) * f
        while x >= x_max:
            bit_bytes.append(x & 0xFF)
            x >>= 8
        x = ((x // f) << RANS_BITS) + (x % f) + cum[s]

    out = bytearray([nz])
    for i in range(256):
        if freq[i] > 0:
            out.append(i)
            out.extend(struct.pack("<H", freq[i]))
    out.extend(struct.pack("<II", n, x))
    out.extend(reversed(bit_bytes))
    return bytes(out) if len(out) < n else None

def rans_decompress(src: bytes) -> bytes:
    if len(src) < 10:
        raise ValueError("Truncated rANS stream")
    nz = src[0]
    pos = 1 + nz * 3
    if nz == 0 or pos + 8 > len(src):
        raise ValueError("Invalid rANS table")
    freq = [0] * 256
    cum = [0] * 256
    lut = bytearray(RANS_SCALE)
    c = 0
    for k in range(nz):
        sym = src[1 + k * 3]
        f = struct.unpack_from("<H", src, 1 + k * 3 + 1)[0]
        if f == 0 or c + f > RANS_SCALE:
            raise ValueError("Invalid rANS symbol frequency")
        freq[sym] = f
        cum[sym] = c
        lut[c:c + f] = bytes([sym]) * f
        c += f
    if c != RANS_SCALE:
        raise ValueError("rANS frequencies do not sum to 4096")

    out_n, x = struct.unpack_from("<II", src, pos)
    pos += 8
    dst = bytearray(out_n)
    src_len = len(src)
    for i in range(out_n):
        slot = x & (RANS_SCALE - 1)
        s = lut[slot]
        dst[i] = s
        x = freq[s] * (x >> RANS_BITS) + slot - cum[s]
        while x < RANS_L and pos < src_len:
            x = (x << 8) | src[pos]
            pos += 1
    return bytes(dst)

def compress_lz_rans(src: bytes) -> bytes:
    tokens = lz77_encode(src)
    ent = rans_compress(tokens)
    if ent is not None:
        return b"\x01" + ent
    return b"\x00" + tokens

def decompress_lz_rans(src: bytes, dst_len: int) -> bytes:
    if not src:
        raise ValueError("Empty LZ+rANS payload")
    if src[0] == 1:
        tokens = rans_decompress(src[1:])
        return lz77_decode(tokens, dst_len)
    return lz77_decode(src[1:], dst_len)

def decode_page(comp: bytes, mode: int, page_len: int) -> bytes:
    if mode == MODE_RAW:
        if len(comp) != page_len:
            raise ValueError("Raw page length mismatch")
        return comp
    if mode == MODE_CONST:
        if len(comp) != 1:
            raise ValueError("Const page length mismatch")
        return bytes([comp[0]]) * page_len
    if mode == MODE_LZ_RANS:
        return decompress_lz_rans(comp, page_len)
    if mode == MODE_WORD32_RANS:
        return filter_word32_inverse(decompress_lz_rans(comp, page_len))
    if mode == MODE_DPCM16_RANS:
        return filter_dpcm16_inverse(decompress_lz_rans(comp, page_len))
    if mode == MODE_LOGIC_GRAMMAR:
        return decompress_logic_grammar(comp, page_len)
    raise ValueError(f"Unsupported page mode: {mode}")

def pack_bytes(raw: bytes, filename: str = "rom.bin") -> tuple[bytes, dict]:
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
    page_count = 0 if trimmed_size == 0 else ((trimmed_size + PAGE_SIZE - 1) // PAGE_SIZE)

    table = bytearray()
    payload = bytearray()
    mode_counts = {MODE_RAW: 0, MODE_CONST: 0, MODE_LZ_RANS: 0, MODE_WORD32_RANS: 0, MODE_DPCM16_RANS: 0, MODE_LOGIC_GRAMMAR: 0}

    for idx in range(page_count):
        off = idx * PAGE_SIZE
        page = trimmed[off:off + PAGE_SIZE]
        plen = len(page)
        p_off = len(payload)
        phash = page_hash8(page)

        if plen > 1 and page.count(page[0]) == plen:
            mode = MODE_CONST
            stored = bytes([page[0]])
        else:
            hist = [0] * 256
            for b in page:
                hist[b] += 1
            max_bin = max(hist)
            mode = MODE_RAW
            stored = page

            if plen >= 64 and max_bin > (plen // 128):
                cand_lz = compress_lz_rans(page)
                if len(cand_lz) < len(stored):
                    mode, stored = MODE_LZ_RANS, cand_lz
                if plen >= 256 and sys_id in (6, 3, 10):
                    cand_w32 = compress_lz_rans(filter_word32_forward(page))
                    if len(cand_w32) < len(stored):
                        mode, stored = MODE_WORD32_RANS, cand_w32
                if plen >= 256:
                    cand_dpcm = compress_lz_rans(filter_dpcm16_forward(page))
                    if len(cand_dpcm) < len(stored):
                        mode, stored = MODE_DPCM16_RANS, cand_dpcm
                if plen >= 1024 and sys_id in (6, 3, 10, 7):
                    cand_logic = compress_logic_grammar(page)
                    if cand_logic is not None and len(cand_logic) < len(stored):
                        mode, stored = MODE_LOGIC_GRAMMAR, cand_logic

        mode_counts[mode] += 1
        stored_sz_field = 0 if len(stored) == PAGE_SIZE else len(stored)
        table.extend(struct.pack("<IHBB", p_off, stored_sz_field, mode, phash))
        payload.extend(stored)

    meta = json.dumps({
        "name": p.name if p.suffix else f"{p.stem}.{out_ext}",
        "title": title,
        "ext": out_ext,
    }, separators=(",", ":")).encode("utf-8")

    header = struct.pack(
        HEADER_FMT_V2,
        MAGIC_V2,
        sys_id,
        flags,
        orig_size,
        trimmed_size,
        crc,
        fnv,
        len(meta),
        page_count,
        b"\x00\x00",
    )
    out_bytes = header + meta + bytes(table) + bytes(payload)
    return out_bytes, {
        "format": "CARTZ2",
        "system": SYSTEM_NAMES.get(sys_id, "BIN"),
        "title": title,
        "orig_size": orig_size,
        "packed_size": len(out_bytes),
        "pages": page_count,
        "ratio": round(len(out_bytes) / max(1, orig_size), 4),
        "crc32": f"{crc:08x}",
        "fnv1a": f"{fnv:08x}",
    }

def unpack_bytes(blob: bytes) -> tuple[bytes, dict]:
    if len(blob) < HEADER_SIZE:
        raise ValueError("Not a valid CARTZ file.")
    magic = blob[:6]
    if magic == MAGIC_V1:
        _, sys_id, flags, orig_size, trimmed_size, exp_crc, exp_fnv, meta_len, _ = struct.unpack(
            HEADER_FMT_V1, blob[:HEADER_SIZE]
        )
        meta_end = HEADER_SIZE + meta_len
        meta = json.loads(blob[HEADER_SIZE:meta_end].decode("utf-8")) if meta_len else {}
        payload = blob[meta_end:]
        codec = flags & 0x07
        trimmed = payload if codec == 0 else zlib.decompress(payload, wbits=-15)
        restored = bytearray(trimmed)
        if orig_size > trimmed_size:
            restored.extend(bytes([0xFF if (flags & FLAG_TRIM_FF) else 0x00]) * (orig_size - trimmed_size))
        restored_bytes = restore_n64_endian(bytes(restored), flags) if sys_id == 6 else bytes(restored)
        got_crc = zlib.crc32(restored_bytes) & 0xFFFFFFFF
        got_fnv = fnv1a_32(restored_bytes)
        if got_crc != exp_crc or got_fnv != exp_fnv:
            raise ValueError("CARTZ1 checksum mismatch!")
        return restored_bytes, {
            "format": "CARTZ1",
            "system": SYSTEM_NAMES.get(sys_id, "BIN"),
            "name": meta.get("name", "restored.bin"),
            "title": meta.get("title", ""),
            "orig_size": orig_size,
            "crc32": f"{got_crc:08x}",
            "fnv1a": f"{got_fnv:08x}",
            "verified": True,
        }

    if magic != MAGIC_V2:
        raise ValueError("Not a valid CARTZ2 file.")

    _, sys_id, flags, orig_size, trimmed_size, exp_crc, exp_fnv, meta_len, page_count, _ = struct.unpack(
        HEADER_FMT_V2, blob[:HEADER_SIZE]
    )
    meta_end = HEADER_SIZE + meta_len
    table_end = meta_end + page_count * 8
    if table_end > len(blob) or trimmed_size > orig_size:
        raise ValueError("Truncated CARTZ2 index table.")

    meta = json.loads(blob[HEADER_SIZE:meta_end].decode("utf-8")) if meta_len else {}
    payload = blob[table_end:]
    restored = bytearray(orig_size)
    if orig_size > trimmed_size:
        pad = 0xFF if (flags & FLAG_TRIM_FF) else 0x00
        restored[trimmed_size:] = bytes([pad]) * (orig_size - trimmed_size)

    for idx in range(page_count):
        p_off, stored_sz_field, mode, phash = struct.unpack_from("<IHBB", blob, meta_end + idx * 8)
        rom_off = idx * PAGE_SIZE
        page_len = min(PAGE_SIZE, trimmed_size - rom_off)
        comp_len = PAGE_SIZE if stored_sz_field == 0 else stored_sz_field
        if p_off + comp_len > len(payload):
            raise ValueError("Corrupted CARTZ2 page offset.")
        page = decode_page(payload[p_off:p_off + comp_len], mode, page_len)
        if page_hash8(page) != phash:
            raise ValueError(f"Page {idx} hash mismatch!")
        restored[rom_off:rom_off + page_len] = page

    restored_bytes = restore_n64_endian(bytes(restored), flags) if sys_id == 6 else bytes(restored)
    got_crc = zlib.crc32(restored_bytes) & 0xFFFFFFFF
    got_fnv = fnv1a_32(restored_bytes)
    if got_crc != exp_crc or got_fnv != exp_fnv:
        raise ValueError(f"Checksum mismatch! CRC {got_crc:08x}/{exp_crc:08x}, FNV {got_fnv:08x}/{exp_fnv:08x}")

    return restored_bytes, {
        "format": "CARTZ2",
        "system": SYSTEM_NAMES.get(sys_id, "BIN"),
        "name": meta.get("name", "restored.bin"),
        "title": meta.get("title", ""),
        "orig_size": orig_size,
        "crc32": f"{got_crc:08x}",
        "fnv1a": f"{got_fnv:08x}",
        "verified": True,
    }

def main():
    p = argparse.ArgumentParser(description="CARTZ2 ROM Compressor & Verifier")
    sub = p.add_subparsers(dest="cmd", required=True)
    p_pack = sub.add_parser("pack")
    p_pack.add_argument("input", type=Path)
    p_pack.add_argument("-o", "--output", type=Path)
    p_unpack = sub.add_parser("unpack")
    p_unpack.add_argument("input", type=Path)
    p_unpack.add_argument("-o", "--output", type=Path)
    p_info = sub.add_parser("info")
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
