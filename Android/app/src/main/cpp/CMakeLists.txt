cmake_minimum_required(VERSION 3.22.1)
project(cartz_jni LANGUAGES CXX)
add_library(cartz_jni SHARED cartz_jni.cpp)
target_link_libraries(cartz_jni z log)
