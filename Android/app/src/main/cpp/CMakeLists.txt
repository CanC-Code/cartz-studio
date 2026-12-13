cmake_minimum_required(VERSION 3.22.1)
project(cartz_studio LANGUAGES CXX)

# Standalone aligned core library (shipped inside APK & linkable by emulator cores)
add_library(cartz_core SHARED cartz_core.cpp)
target_include_directories(cartz_core PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(cartz_core log)

# Studio JNI bridge linked against libcartz_core.so
add_library(cartz_jni SHARED cartz_jni.cpp)
target_link_libraries(cartz_jni cartz_core log)
