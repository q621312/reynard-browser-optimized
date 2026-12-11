TARGET := iphone:clang:latest:13.0
ARCHS := arm64
INSTALL_TARGET_PROCESSES := Reynard

include $(THEOS)/makefiles/common.mk

TWEAK_NAME := BackgroundAudioMix
BackgroundAudioMix_FILES := Tweak.xm
BackgroundAudioMix_CFLAGS := -fobjc-arc -Wall -Wextra
BackgroundAudioMix_FRAMEWORKS := AVFoundation Foundation
BackgroundAudioMix_INSTALL_PATH := /Library/MobileSubstrate/DynamicLibraries

include $(THEOS_MAKE_PATH)/tweak.mk
