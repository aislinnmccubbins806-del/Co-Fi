# ArtCraft native MCP integration

Implemented persistent DesignCraft, PhotoCraft and SolidCraft helpers through a dedicated Rust service. Installed CLI help and live MCP catalogues supplied the command contracts. Rust owns app processes, protocol I/O, frozen pending calls, one-shot approval consumption and a bounded audit. Python supplies the session/review display and existing agent-tool dispatch. No global agent config or existing creative project was changed.

Added `/app new APP NAME`, `/app tools`, `/app describe TOOL`, `/app audit`, Craft schema guidance and typed `/app task` handling. Models can request cached `@list`/`@describe` metadata. Native calls require human approval even when delegated from an authorized model. Dedicated workspace scopes and extra path checks apply; this is not a claim of OS sandboxing. The generic native-command tools expose editing primitive families, excluding application configuration, UI bridge control and script text.

Verification script: `python scripts/verify-craft-native.py --run`. First passing artifacts: `.tools/craft-native-25kcxcs3`. Three real native creation/export/fresh-session reopen fixtures passed. DesignCraft preserved the COFAI-CRAFT-CHECK label and exported 256x256 PNG. PhotoCraft preserved 128x96 dimensions and its native document. SolidCraft preserved a 1000 mm3 solid and exported STEP. All rejected unapproved execution, denied/replayed grants, unknown tools and explicit out-of-workspace paths.

Installed PhotoCraft hub integration passed actual agent-tool delegation, keyboard review with no default, denial with no file, malformed input recovery, native schema error recovery without losing the document, subsequent save and audit query. Fixed the error path to stop the turn without killing an app that returned a known tool error. Corrected Windows verbatim-path handling in the added path validation test. Image viewer returned OS access denied; no visual composition assessment is claimed.

Remaining: other Craft apps (including FilmCraft), authenticated model-to-native-tool behavior, visual review, cross-platform and clean-install coverage. CapCut remains independent and unverified. These helpers are not saved provider sessions; save/reopen native files explicitly.

Final validation: full Rust suite passed; full CLI run completed 542 tests with 23 environment/opt-in skips. The installed Craft hub test passed explicitly, including recovery from unknown catalogue names. Focused Rust checks passed after final audit handling changes. The release Craft service was rebuilt and all three creation/export/reopen fixtures passed again at .tools/craft-native-jlsz0qt1. rustfmt was unavailable in the installed toolchain; no formatter installation was attempted.

