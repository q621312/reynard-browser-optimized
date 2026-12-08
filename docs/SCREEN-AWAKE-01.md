# Screen Awake setting (candidate implementation)

## Intended behavior

- A General settings row named **Keep Screen Awake** exposes a native UISwitch.
- The preference is registered with a default value of true.
- Turning it OFF immediately writes UIApplication.shared.isIdleTimerDisabled = false.
- Turning it ON immediately disables the idle timer.
- On scene activation the saved preference is reapplied; when the scene enters the background the idle-timer override is cleared so the browser does not keep the display awake after leaving the app.
- This uses UIKit's idle-timer API and does not change Gecko, media playback, PiP, JIT, or Low Power Mode settings.

## Files patched

- browser/Reynard/Client/Preferences/BrowserPreferences.swift
- browser/Reynard/Client/Interface/Library/Settings/Sections/General/GeneralSettingsSection.swift
- browser/Reynard/SceneDelegate.swift

The patch is applied to the upstream 0.24.3 source checkout by running tools/apply-app-overrides.sh /path/to/reynard-browser, where the argument is the upstream 0.24.3 source checkout. It is deliberately stored separately from overrides/patches, because upstream's tools/development/apply-patches.sh applies only to the Firefox engine submodule.

## Validation status

This is a source-level candidate only. It has not yet been compiled with Xcode or exercised on the iPhone 12 mini. The build pipeline must run the app override script before building the app. Confirm default ON, immediate OFF restoration, app background/foreground behavior, and Low Power Mode behavior on-device before calling it complete.
