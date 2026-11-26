[app]

# Application identity
title = AI Style & Dress Studio
package.name = aistyledressstudio
package.domain = com.aistudio.styledress

# Source code location
source.dir = .
source.include_exts = py,png,jpg,jpeg,webp,kv,atlas,ttf,so
source.exclude_dirs = app,gradle,.gradle,build,.github,.git,__pycache__

# Versioning
version = 1.0.0

# Python & KivyMD dependencies (arm64-v8a compatible)
requirements = python3,kivy==2.3.0,kivymd==1.2.0,pillow,requests,urllib3,certifi,idna,charset-normalizer,pyjnius,android

# Orientation & Fullscreen
orientation = portrait
fullscreen = 0

# Android 13+ (API 33+) & Scoped Storage permissions
android.permissions = INTERNET,ACCESS_NETWORK_STATE,READ_MEDIA_IMAGES,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE

# Target arm64-v8a APK for stable-diffusion.cpp native execution
android.archs = arm64-v8a
android.api = 34
android.minapi = 24
android.ndk = 25b
android.ndk_api = 24
android.accept_sdk_license = True

# Allow large offline model handling & cleartext HTTP if testing local style servers
android.allow_backup = True
android.manifest.intent_filters =

# Native C++ binary from stable-diffusion.cpp (place compiled arm64 binary at bin/libsd_arm64.so)
# Uncomment the line below once bin/libsd_arm64.so is present in your repository:
# android.add_libs_arm64_v8a = bin/libsd_arm64.so

# GitHub Actions / CI headless build settings
android.release_artifact = apk
android.debug_artifact = apk

[buildozer]
log_level = 2
warn_on_root = 1
