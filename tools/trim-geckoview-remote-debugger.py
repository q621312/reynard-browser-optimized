#!/usr/bin/env python3
"""Apply the iOS-only GeckoView USB remote-debugger exclusion."""

from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: trim-geckoview-remote-debugger.py FIREFOX_SOURCE_ROOT")

root = Path(sys.argv[1])
build = root / "mobile/shared/modules/geckoview/moz.build"
startup = root / "mobile/shared/components/geckoview/GeckoViewStartup.sys.mjs"

text = build.read_text()
entry = '    "GeckoViewRemoteDebugger.sys.mjs",\n'
if text.count(entry) != 1:
    raise SystemExit("Expected exactly one GeckoViewRemoteDebugger module entry")
text = text.replace(entry, "", 1)

anchor = '    "Messaging.sys.mjs",\n]\n'
if text.count(anchor) != 1:
    raise SystemExit("Could not uniquely locate GeckoView module-list terminator")
replacement = (
    anchor
    + '\n# USB remote debugging is Android-only; exclude its bridge from iOS.\n'
    + 'if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n'
    + '    EXTRA_JS_MODULES += ["GeckoViewRemoteDebugger.sys.mjs"]\n'
)
build.write_text(text.replace(anchor, replacement, 1))

text = startup.read_text()
old = '''        GeckoViewUtils.addLazyGetter(this, "GeckoViewRemoteDebugger", {
          module: "resource://gre/modules/GeckoViewRemoteDebugger.sys.mjs",
          init: gvrd => gvrd.onInit(),
        });

        GeckoViewUtils.addLazyPrefObserver(
          {
            name: "devtools.debugger.remote-enabled",
            default: false,
          },
          {
            handler: _ => this.GeckoViewRemoteDebugger,
          }
        );'''
new = '''        // USB remote debugging is an Android-only GeckoView feature.
        if (Services.appinfo.widgetToolkit !== "uikit") {
          GeckoViewUtils.addLazyGetter(this, "GeckoViewRemoteDebugger", {
            module: "resource://gre/modules/GeckoViewRemoteDebugger.sys.mjs",
            init: gvrd => gvrd.onInit(),
          });

          GeckoViewUtils.addLazyPrefObserver(
            {
              name: "devtools.debugger.remote-enabled",
              default: false,
            },
            {
              handler: _ => this.GeckoViewRemoteDebugger,
            }
          );
        }'''
if text.count(old) != 1:
    raise SystemExit("Could not uniquely locate remote-debugger startup block")
startup.write_text(text.replace(old, new, 1))

# Fail closed if either edit did not produce the intended guarded state.
build = build.read_text()
if '    "GeckoViewRemoteDebugger.sys.mjs",' in build:
    raise SystemExit("Unconditional remote-debugger module entry remains")
if build.count('if CONFIG["MOZ_WIDGET_TOOLKIT"] != "uikit":\n    EXTRA_JS_MODULES += ["GeckoViewRemoteDebugger.sys.mjs"]') != 1:
    raise SystemExit("Remote-debugger module is not guarded for non-uikit builds")
startup = startup.read_text()
if startup.count('if (Services.appinfo.widgetToolkit !== "uikit") {') != 1:
    raise SystemExit("Remote-debugger startup guard missing or duplicated")
print("Applied and verified iOS-only GeckoView USB remote-debugger exclusion.")
