# Hardware video decoding switch

## Target

Reynard 0.24.3 / Gecko FIREFOX_161_0_1_RELEASE, iOS 13+; initially intended for the iPhone 12 mini on iOS 16.2 and the `com.r2` TrollStore build.

## Behavior

- Adds a General Settings switch named **Force Hardware Video Decoding**.
- The switch defaults to ON.
- When ON, Gecko's Apple VideoToolbox decoder requests a hardware decoder using Apple's strict hardware-decoder requirement.
- If strict hardware decoder creation fails, Gecko retries with its original decoder-selection policy.
- When OFF, Gecko uses its original `CanUseHardwareVideoDecoding()` policy.
- The actual decoder result must be checked through Gecko's `IsHardwareAccelerated` state / VideoToolbox property query. A requested hardware decoder is not proof that hardware decoding was used.

## Scope limitation

This switch affects Gecko's native Apple VideoToolbox decoder path. It does not force WebCodecs, WASM decoders, or third-party JavaScript FLV decoders to use hardware. The previously inspected live page uses a custom LiveSDK Canvas player, so this switch may have no effect on that specific stream if its compressed video is decoded in WASM or another non-VideoToolbox path.

Changing the switch updates Gecko's default preference. An already-created decoder is not converted in place; reload the page or recreate playback to test the new setting.

## Validation required

1. Build the TrollStore TIPA successfully.
2. Confirm the switch appears and persists after relaunch.
3. Test ON and OFF on the same H.264 sample.
4. Confirm the actual VideoToolbox hardware-decoder property and Gecko's `IsHardwareAccelerated` result.
5. Repeat on the target Canvas/FLV live page and verify whether this decoder path is reached.
6. Compare temperature, frame pacing, and playback stability. No thermal improvement is claimed until measured on-device.
