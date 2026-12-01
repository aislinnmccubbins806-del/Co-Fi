# Blender creation from the standalone wheel

`python scripts/verify-clean-cli-install.py --run --with-rust --wheel --blender` passed all 14 checks. Report: `.tools/clean-cli-install-qpcoiwyb/report.json`.

The fresh environment imports the installed wheel after its copied source directory has been moved away. The Blender fixture requires the bridge to resolve inside that environment. Through the real Hub it opens `/app new blender artist`, reads `/app schema blender`, submits the bundled scene, checks no output before review, denies the first request, and checks that denial creates nothing. A second explicit submission approves the fixed fixture, producing a native scene, PNG render and manifest. Exit zero, BLENDER/PNG file headers, created manifest status and two scene objects were checked. The helper continues to flag visual review as required.

Artifacts remain at `.tools/clean-cli-install-qpcoiwyb/blender workspace/created`. Attempted image viewing returned Access denied; no alternate access was attempted. This establishes structural creation and the installed bridge's execution, not visual quality. No model calls or network publication occurred. Blender was already installed on this machine; clean-machine third-party installation remains separate.

The verifier's optional `--blender` flag requires `--with-rust`. Its parent timeout is 240 seconds so the fixture's bounded waits and normal finally-cleanup can finish before the outer subprocess deadline.
