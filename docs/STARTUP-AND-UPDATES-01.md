# Startup restoration and upstream update suppression

Base: upstream Reynard 0.24.3.

## Startup behavior

The optimized build pins the startup policy to **Last Tab**.

- The existing persisted preference is ignored, so upgrades from an installation that previously selected Homepage are migrated behaviorally without deleting tab data.
- The homepage startup selector is presented as a fixed, non-interactive "Last Tab" row.
- TabManager restores the persisted tab snapshot, keeps all regular and private tabs, restores the selected tab, and does not append a fresh homepage tab when tabs were restored.
- Unopened GeckoSession instances do not initialize the global add-on runtime or register the built-in Reader View message bridge; both are attached immediately before the Gecko window is opened. Both listener-registration paths are one-shot per session, preventing duplicate dispatcher listeners after close/reopen. Delegate binding may still instantiate individual handler objects before open, so this change does not claim to defer all handler allocations.
- If there is no restorable tab snapshot, the normal initial-tab creation path remains available.
- The change does not clear the tab database or close background tabs.

## Upstream update suppression

The optimized build does not invoke BrowserUpdates.fetchUpdates() during initialization.

Consequences:
- No request is made to the upstream Reynard update feed.
- BrowserUpdates.hasUpdate remains false.
- The upstream update-available notification, settings badge, homepage update recommendation, and update section are not activated by an upstream release.
- The upstream update feed is not used to install or replace the optimized build.

## Patch validation

The three app override patches were checked against the exact source files fetched from upstream tag 0.24.3. Hunk counts and old-context lines matched. This is a patch-context check only; it is not a Swift compile or runtime test.

## Validation still required

- Compile the full iOS app and verify the resulting TIPA.
- Launch with multiple regular tabs and a selected non-homepage tab; verify the selected URL opens and all tabs remain.
- Repeat with private tabs and mixed regular/private selection.
- Force-quit and relaunch repeatedly to ensure no duplicate homepage tab is created.
- Confirm no upstream update feed request or update UI appears.
