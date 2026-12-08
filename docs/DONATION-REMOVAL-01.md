# Donation and sponsorship UI removal

The optimized build removes the upstream donation/sponsorship surfaces from the app UI:

- Removes the donation recommendation from the homepage section enum and factory switch, so it cannot be presented on the homepage.
- Removes the “Support The Project” row and its Buy Me a Coffee URL from About settings.
- Leaves source-code and GitHub-profile links intact.

The upstream donation view-controller source and its preference accessors remain in the source checkout but are unreachable from the homepage section registry. This avoids broad deletion of upstream files and reduces merge/build risk while ensuring the donation module is not exposed in the app UI.

Validation status: patch contexts were checked against upstream tag 0.24.3 source. The complete overlay has not yet been applied in a clean checkout, compiled, or device-tested.
