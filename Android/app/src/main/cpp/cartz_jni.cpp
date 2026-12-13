#include <jni.h>
#include <zlib.h>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
#include <algorithm>
#include <cstdio>

static constexpr uint8_t MAGIC[6] = {\x27C\x27,\x27A\x27,\x27R\x27,\x27T\x27,\x27Z\x27,\x271\x27};
static constexpr size_t HEADER_SIZE = 32;
static constexpr uint8_t CODEC_RAW = 0;
static constexpr uint8_t CODEC_DEFLATE = 1;
static constexpr uint8_t FLAG_TRIM_FF = 0x08;
static constexpr uint8_t FLAG_TRIM_00 = 0x10;
static constexpr uint8_t FLAG_N64_V64 = 0x20;
static constexpr uint8_t FLAG_N64_N64 = 0x40;

static uint32_t fnv1a32(const uint8_t* data, size_t len) {
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < len; ++i) {
        h ^= data[i];
        h *= 16777619u;
    }
    return h;
}

static void swap_v64(std::vector<uint8_t>& b) {
    for (size_t i = 0; i + 1 < b.size(); i += 2) std::swap(b[i], b[i + 1]);
}

static void swap_n64_le(std::vector<uint8_t>& b) {
    for (size_t i = 0; i + 3 < b.size(); i += 4) {
        std::swap(b[i], b[i + 3]);
        std::swap(b[i + 1], b[i + 2]);
    }
}

static const char* sys_name(uint8_t id) {
    switch (id) {
        case 1: return "GB"; case 2: return "GBC"; case 3: return "GBA";
        case 4: return "NES"; case 5: return "SNES"; case 6: return "N64";
        case 7: return "MD"; case 8: return "SMS"; case 9: return "GG";
        case 10: return "NDS"; case 11: return "PCE"; case 12: return "NGP";
        case 13: return "WS"; case 14: return "LYNX"; case 15: return "ATARI";
        default: return "BIN";
    }
}

static uint8_t ext_to_sys(const std::string& ext) {
    if (ext == "gb") return 1;
    if (ext == "gbc") return 2;
    if (ext == "gba") return 3;
    if (ext == "nes" || ext == "fds" || ext == "unf") return 4;
    if (ext == "snes" || ext == "sfc" || ext == "smc") return 5;
    if (ext == "n64" || ext == "z64" || ext == "v64") return 6;
    if (ext == "md" || ext == "gen" || ext == "smd" || ext == "32x") return 7;
    if (ext == "sms") return 8;
    if (ext == "gg") return 9;
    if (ext == "nds") return 10;
    if (ext == "pce") return 11;
    if (ext == "ngp" || ext == "ngc") return 12;
    if (ext == "ws" || ext == "wsc") return 13;
    if (ext == "lnx") return 14;
    if (ext == "a26" || ext == "a78") return 15;
    return 0;
}

static std::string clean_ascii(const uint8_t* p, size_t n) {
    std::string s;
    for (size_t i = 0; i < n; ++i) {
        if (p[i] == 0) break;
        if (p[i] >= 32 && p[i] < 127 && p[i] != \x27"\x27 && p[i] != \x27\\\x27) s.push_back((char)p[i]);
    }
    while (!s.empty() && s.back() == \x27 \x27) s.pop_back();
    return s;
}

static void detect_rom(const std::vector<uint8_t>& d, const std::string& ext, uint8_t& sys, std::string& title, std::string& out_ext) {
    sys = ext_to_sys(ext);
    out_ext = ext.empty() ? "bin" : ext;
    if (d.size() >= 4 && d[0]==0x4E && d[1]==0x45 && d[2]==0x53 && d[3]==0x1A) {
        sys = 4; out_ext = (ext == "unf") ? "unf" : "nes";
    } else if (d.size() >= 4 && ((d[0]==0x80&&d[1]==0x37&&d[2]==0x12&&d[3]==0x40)||(d[0]==0x37&&d[1]==0x80&&d[2]==0x40&&d[3]==0x12)||(d[0]==0x40&&d[1]==0x12&&d[2]==0x37&&d[3]==0x80))) {
        sys = 6; out_ext = (ext=="v64"||ext=="n64") ? ext : "z64";
        if (d.size() >= 0x34) {
            std::vector<uint8_t> h(d.begin(), d.begin() + 0x34);
            if (h[0]==0x37) swap_v64(h);
            else if (h[0]==0x40) swap_n64_le(h);
            title = clean_ascii(h.data() + 0x20, 20);
        }
    } else if (d.size() >= 0x150 && d[0x104]==0xCE && d[0x105]==0xED && d[0x106]==0x66 && d[0x107]==0x66) {
        sys = (d[0x143] & 0x80) ? 2 : 1;
        out_ext = (sys == 2) ? "gbc" : "gb";
        title = clean_ascii(d.data() + 0x134, 15);
    } else if (d.size() >= 0xC0 && d[0x04]==0x24 && d[0x05]==0xFF && d[0x06]==0xAE && d[0x07]==0x51) {
        sys = 3; out_ext = "gba";
        title = clean_ascii(d.data() + 0xA0, 12);
    } else if (d.size() >= 0x160 && d[0xC0]==0x24 && d[0xC1]==0xFF && d[0xC2]==0xAE && d[0xC3]==0x51 && ext=="nds") {
        sys = 10; out_ext = "nds";
        title = clean_ascii(d.data(), 12);
    } else if (d.size() >= 0x150 && std::memcmp(d.data()+0x100, "SEGA", 4) == 0) {
        sys = 7; out_ext = (ext=="gen"||ext=="32x") ? ext : "md";
        title = clean_ascii(d.data() + 0x120, 48);
    } else if (d.size() >= 0x8000 && std::memcmp(d.data()+0x7FF0, "TMR SEGA", 8) == 0) {
        sys = (ext=="gg") ? 9 : 8; out_ext = (sys==9) ? "gg" : "sms";
    } else if (d.size() >= 4 && std::memcmp(d.data(), "LYNX", 4) == 0) {
        sys = 14; out_ext = "lnx";
        if (d.size() >= 0x2A) title = clean_ascii(d.data()+0x0A, 32);
    }
}

static bool deflate_raw(const uint8_t* src, size_t len, std::vector<uint8_t>& dst) {
    z_stream strm{};
    if (deflateInit2(&strm, 9, Z_DEFLATED, -15, 8, Z_DEFAULT_STRATEGY) != Z_OK) return false;
    dst.resize(deflateBound(&strm, len));
    strm.next_in = const_cast<Bytef*>(src);
    strm.avail_in = static_cast<uInt>(len);
    strm.next_out = dst.data();
    strm.avail_out = static_cast<uInt>(dst.size());
    int rc = deflate(&strm, Z_FINISH);
    dst.resize(strm.total_out);
    deflateEnd(&strm);
    return rc == Z_STREAM_END;
}

static bool inflate_raw(const uint8_t* src, size_t len, size_t expected, std::vector<uint8_t>& dst) {
    z_stream strm{};
    if (inflateInit2(&strm, -15) != Z_OK) return false;
    dst.resize(expected);
    strm.next_in = const_cast<Bytef*>(src);
    strm.avail_in = static_cast<uInt>(len);
    strm.next_out = dst.data();
    strm.avail_out = static_cast<uInt>(expected);
    int rc = inflate(&strm, Z_FINISH);
    size_t got = strm.total_out;
    inflateEnd(&strm);
    return (rc == Z_STREAM_END) && (got == expected);
}

static void write_u16(uint8_t* p, uint16_t v) {
    p[0] = v & 0xFF; p[1] = (v >> 8) & 0xFF;
}
static void write_u32(uint8_t* p, uint32_t v) {
    p[0] = v & 0xFF; p[1] = (v >> 8) & 0xFF; p[2] = (v >> 16) & 0xFF; p[3] = (v >> 24) & 0xFF;
}
static uint16_t read_u16(const uint8_t* p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}
static uint32_t read_u32(const uint8_t* p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

extern "C" JNIEXPORT jobjectArray JNICALL
Java_com_cartz_studio_NativeCodec_packRom(JNIEnv* env, jclass, jbyteArray jdata, jstring jfilename) {
    jsize len = env->GetArrayLength(jdata);
    std::vector<uint8_t> raw(len);
    env->GetByteArrayRegion(jdata, 0, len, reinterpret_cast<jbyte*>(raw.data()));

    const char* fn_c = env->GetStringUTFChars(jfilename, nullptr);
    std::string fname(fn_c ? fn_c : "rom.bin");
    env->ReleaseStringUTFChars(jfilename, fn_c);

    std::string ext = "bin", stem = fname;
    auto dot = fname.find_last_of(\x27.\x27);
    if (dot != std::string::npos) {
        stem = fname.substr(0, dot);
        ext = fname.substr(dot + 1);
        for (auto& c : ext) c = (char)tolower(c);
    }

    uint8_t sys = 0;
    std::string title, out_ext;
    detect_rom(raw, ext, sys, title, out_ext);

    uint32_t orig_size = (uint32_t)raw.size();
    uint32_t crc = (uint32_t)crc32(0L, raw.data(), (uInt)raw.size());
    uint32_t fnv = fnv1a32(raw.data(), raw.size());

    uint8_t flags = 0;
    std::vector<uint8_t> work = raw;
    if (sys == 6 && work.size() >= 4) {
        if (work[0]==0x37 && work[1]==0x80 && work[2]==0x40 && work[3]==0x12) {
            swap_v64(work); flags |= FLAG_N64_V64;
        } else if (work[0]==0x40 && work[1]==0x12 && work[2]==0x37 && work[3]==0x80) {
            swap_n64_le(work); flags |= FLAG_N64_N64;
        }
    }

    size_t trim_end = work.size();
    if (trim_end > 256) {
        uint8_t last = work.back();
        if (last == 0xFF || last == 0x00) {
            size_t idx = trim_end;
            while (idx > 256 && work[idx - 1] == last) --idx;
            if (trim_end - idx >= 64) {
                trim_end = idx;
                flags |= (last == 0xFF) ? FLAG_TRIM_FF : FLAG_TRIM_00;
            }
        }
    }
    uint32_t trimmed_size = (uint32_t)trim_end;

    std::vector<uint8_t> comp;
    bool use_deflate = deflate_raw(work.data(), trim_end, comp) && (comp.size() < trim_end);
    const uint8_t* payload = use_deflate ? comp.data() : work.data();
    size_t payload_len = use_deflate ? comp.size() : trim_end;
    flags |= (use_deflate ? CODEC_DEFLATE : CODEC_RAW);

    std::string restored_name = (dot != std::string::npos) ? fname : (stem + "." + out_ext);
    std::string meta = "{\"name\":\"" + restored_name + "\",\"title\":\"" + title + "\",\"ext\":\"" + out_ext + "\"}";

    std::vector<uint8_t> out(HEADER_SIZE + meta.size() + payload_len);
    std::memcpy(out.data(), MAGIC, 6);
    out[6] = sys;
    out[7] = flags;
    write_u32(out.data() + 8, orig_size);
    write_u32(out.data() + 12, trimmed_size);
    write_u32(out.data() + 16, crc);
    write_u32(out.data() + 20, fnv);
    write_u16(out.data() + 24, (uint16_t)meta.size());
    std::memcpy(out.data() + HEADER_SIZE, meta.data(), meta.size());
    std::memcpy(out.data() + HEADER_SIZE + meta.size(), payload, payload_len);

    char summary[512];
    double pct = orig_size ? (100.0 * (double)out.size() / (double)orig_size) : 100.0;
    std::snprintf(summary, sizeof(summary),
        "System: %s%s%s\nOriginal: %u B\nPacked: %zu B (%.2f%%)\nFlags: 0x%02X\nCRC32: %08x\nFNV-1a: %08x",
        sys_name(sys), title.empty() ? "" : " · ", title.c_str(),
        orig_size, out.size(), pct, flags, crc, fnv);

    jbyteArray jout = env->NewByteArray((jsize)out.size());
    env->SetByteArrayRegion(jout, 0, (jsize)out.size(), reinterpret_cast<const jbyte*>(out.data()));

    jclass objCls = env->FindClass("java/lang/Object");
    jobjectArray res = env->NewObjectArray(3, objCls, nullptr);
    env->SetObjectArrayElement(res, 0, jout);
    env->SetObjectArrayElement(res, 1, env->NewStringUTF((stem + ".cartz").c_str()));
    env->SetObjectArrayElement(res, 2, env->NewStringUTF(summary));
    return res;
}

extern "C" JNIEXPORT jobjectArray JNICALL
Java_com_cartz_studio_NativeCodec_unpackCartz(JNIEnv* env, jclass, jbyteArray jblob) {
    jsize len = env->GetArrayLength(jblob);
    std::vector<uint8_t> blob(len);
    env->GetByteArrayRegion(jblob, 0, len, reinterpret_cast<jbyte*>(blob.data()));

    jclass objCls = env->FindClass("java/lang/Object");
    jobjectArray res = env->NewObjectArray(3, objCls, nullptr);

    if (blob.size() < HEADER_SIZE || std::memcmp(blob.data(), MAGIC, 6) != 0) {
        env->SetObjectArrayElement(res, 2, env->NewStringUTF("ERROR: Invalid CARTZ1 header."));
        return res;
    }

    uint8_t sys = blob[6];
    uint8_t flags = blob[7];
    uint32_t orig_size = read_u32(blob.data() + 8);
    uint32_t trimmed_size = read_u32(blob.data() + 12);
    uint32_t exp_crc = read_u32(blob.data() + 16);
    uint32_t exp_fnv = read_u32(blob.data() + 20);
    uint16_t meta_len = read_u16(blob.data() + 24);

    size_t meta_end = HEADER_SIZE + meta_len;
    if (meta_end > blob.size()) {
        env->SetObjectArrayElement(res, 2, env->NewStringUTF("ERROR: Truncated metadata."));
        return res;
    }

    std::string meta_str(reinterpret_cast<const char*>(blob.data() + HEADER_SIZE), meta_len);
    std::string out_name = "restored.bin";
    auto npos = meta_str.find("\"name\":\"");
    if (npos != std::string::npos) {
        auto endq = meta_str.find(\x27"\x27, npos + 8);
        if (endq != std::string::npos) out_name = meta_str.substr(npos + 8, endq - (npos + 8));
    }

    const uint8_t* payload = blob.data() + meta_end;
    size_t payload_len = blob.size() - meta_end;
    uint8_t codec = flags & 0x07;

    std::vector<uint8_t> trimmed;
    if (codec == CODEC_RAW) {
        if (payload_len != trimmed_size) {
            env->SetObjectArrayElement(res, 2, env->NewStringUTF("ERROR: Raw payload size mismatch."));
            return res;
        }
        trimmed.assign(payload, payload + payload_len);
    } else if (codec == CODEC_DEFLATE) {
        if (!inflate_raw(payload, payload_len, trimmed_size, trimmed)) {
            env->SetObjectArrayElement(res, 2, env->NewStringUTF("ERROR: Deflate stream corrupt."));
            return res;
        }
    } else {
        env->SetObjectArrayElement(res, 2, env->NewStringUTF("ERROR: Unsupported codec ID."));
        return res;
    }

    std::vector<uint8_t> restored(orig_size, (flags & FLAG_TRIM_FF) ? 0xFF : 0x00);
    std::memcpy(restored.data(), trimmed.data(), trimmed_size);
    if (sys == 6) {
        if (flags & FLAG_N64_V64) swap_v64(restored);
        else if (flags & FLAG_N64_N64) swap_n64_le(restored);
    }

    uint32_t got_crc = (uint32_t)crc32(0L, restored.data(), (uInt)restored.size());
    uint32_t got_fnv = fnv1a32(restored.data(), restored.size());
    if (got_crc != exp_crc || got_fnv != exp_fnv) {
        env->SetObjectArrayElement(res, 2, env->NewStringUTF("ERROR: CRC32/FNV-1a checksum mismatch!"));
        return res;
    }

    char summary[512];
    std::snprintf(summary, sizeof(summary),
        "VERIFIED BIT-EXACT\nSystem: %s\nRestored File: %s\nRestored Size: %u B\nCRC32: %08x (MATCH)\nFNV-1a: %08x (MATCH)",
        sys_name(sys), out_name.c_str(), orig_size, got_crc, got_fnv);

    jbyteArray jout = env->NewByteArray((jsize)restored.size());
    env->SetByteArrayRegion(jout, 0, (jsize)restored.size(), reinterpret_cast<const jbyte*>(restored.data()));
    env->SetObjectArrayElement(res, 0, jout);
    env->SetObjectArrayElement(res, 1, env->NewStringUTF(out_name.c_str()));
    env->SetObjectArrayElement(res, 2, env->NewStringUTF(summary));
    return res;
}
