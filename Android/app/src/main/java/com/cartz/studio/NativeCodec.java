package com.cartz.studio;

public final class NativeCodec {
    static {
        System.loadLibrary("cartz_core");
        System.loadLibrary("cartz_jni");
    }
    public static native Object[] packRom(byte[] data, String filename);
    public static native Object[] unpackCartz(byte[] blob);
}
