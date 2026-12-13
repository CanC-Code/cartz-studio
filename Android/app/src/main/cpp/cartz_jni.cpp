#include <string>
#include <jni.h>
#include <cstdio>
#include "cartz_core.h"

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

extern "C" JNIEXPORT jobjectArray JNICALL
Java_com_cartz_studio_NativeCodec_packRom(JNIEnv* env, jclass, jbyteArray jdata, jstring jfilename) {
    jsize len = env->GetArrayLength(jdata);
    jbyte* raw = env->GetByteArrayElements(jdata, nullptr);
    const char* fn_c = env->GetStringUTFChars(jfilename, nullptr);

    uint8_t* out_buf = nullptr;
    size_t out_len = 0;
    CartzInfo info{};
    bool ok = cartz2_pack(reinterpret_cast<const uint8_t*>(raw), (size_t)len, fn_c, &out_buf, &out_len, &info);

    std::string stem = fn_c ? fn_c : "rom";
    auto dot = stem.find_last_of('.');
    if (dot != std::string::npos) stem = stem.substr(0, dot);

    env->ReleaseByteArrayElements(jdata, raw, JNI_ABORT);
    env->ReleaseStringUTFChars(jfilename, fn_c);

    jclass objCls = env->FindClass("java/lang/Object");
    jobjectArray res = env->NewObjectArray(3, objCls, nullptr);
    if (!ok || !out_buf) {
        env->SetObjectArrayElement(res, 2, env->NewStringUTF("ERROR: Failed to pack CARTZ2."));
        return res;
    }

    char summary[512];
    double pct = info.orig_size ? (100.0 * (double)out_len / (double)info.orig_size) : 100.0;
    std::snprintf(summary, sizeof(summary),
        "Format: CARTZ2 (Custom LZ+rANS)\nSystem: %s%s%s\nOriginal: %u B\nPacked: %zu B (%.2f%%)\nPages: %u x 64KB\nCRC32: %08x\nFNV-1a: %08x",
        sys_name(info.sys_id), info.title[0] ? " · " : "", info.title,
        info.orig_size, out_len, pct, info.page_count, info.crc32, info.fnv1a);

    jbyteArray jout = env->NewByteArray((jsize)out_len);
    env->SetByteArrayRegion(jout, 0, (jsize)out_len, reinterpret_cast<const jbyte*>(out_buf));
    cartz_free(out_buf);

    env->SetObjectArrayElement(res, 0, jout);
    env->SetObjectArrayElement(res, 1, env->NewStringUTF((stem + ".cartz").c_str()));
    env->SetObjectArrayElement(res, 2, env->NewStringUTF(summary));
    return res;
}

extern "C" JNIEXPORT jobjectArray JNICALL
Java_com_cartz_studio_NativeCodec_unpackCartz(JNIEnv* env, jclass, jbyteArray jblob) {
    jsize len = env->GetArrayLength(jblob);
    jbyte* blob = env->GetByteArrayElements(jblob, nullptr);

    uint8_t* out_buf = nullptr;
    size_t out_len = 0;
    CartzInfo info{};
    char err[256] = {0};
    bool ok = cartz2_unpack(reinterpret_cast<const uint8_t*>(blob), (size_t)len, &out_buf, &out_len, &info, err, sizeof(err));
    env->ReleaseByteArrayElements(jblob, blob, JNI_ABORT);

    jclass objCls = env->FindClass("java/lang/Object");
    jobjectArray res = env->NewObjectArray(3, objCls, nullptr);
    if (!ok || !out_buf) {
        env->SetObjectArrayElement(res, 2, env->NewStringUTF(err[0] ? err : "ERROR: Unpack failed."));
        return res;
    }

    char summary[512];
    std::snprintf(summary, sizeof(summary),
        "VERIFIED BIT-EXACT (CARTZ2)\nSystem: %s\nRestored File: %s\nRestored Size: %u B\nCRC32: %08x (MATCH)\nFNV-1a: %08x (MATCH)",
        sys_name(info.sys_id), info.name, info.orig_size, info.crc32, info.fnv1a);

    jbyteArray jout = env->NewByteArray((jsize)out_len);
    env->SetByteArrayRegion(jout, 0, (jsize)out_len, reinterpret_cast<const jbyte*>(out_buf));
    cartz_free(out_buf);

    env->SetObjectArrayElement(res, 0, jout);
    env->SetObjectArrayElement(res, 1, env->NewStringUTF(info.name));
    env->SetObjectArrayElement(res, 2, env->NewStringUTF(summary));
    return res;
}
