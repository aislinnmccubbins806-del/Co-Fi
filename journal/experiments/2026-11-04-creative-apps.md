# Native creative application backend

User clarified that compatibility means agents creating with the installed applications. Implemented Rust `creative.plan`, bounded declarative Blender scene validation, reviewed-input SHA256, and execution through the existing Rust command gate. The trusted Blender bridge creates real native scenes and PNG renders. Added `/app` discovery/schema/helper/task commands and connected typed app requests to agent-tool delegation. Each operation requires explicit review. Creative helper waits account for review plus rendering; regular model helper waits remain 120 seconds.

Observed Blender 4.2.3 LTS exit zero through ask/inspect/allow/start. Retained sample: `.tools/blender-native-7a3w75rv/output`. Full Cof-Ai integration exercised denial with no output and an approved tool call creating artifacts and returning paths. No paid AI request was used. Visual composition remains unassessed.

CapCut 4.6 was detected. Restricted launches exited before usable UI controls were exposed. Structural inspection found personal nonempty drafts only; none were altered. Asked for a disposable empty `CofAi-integration-test` project in the normal user session. CapCut native writing/control remains pending actual schema and reopen verification; do not report it as working integration.

Manual: `docs/manual/creative-apps.md`; bridge schema: `scripts/creative/README.md`. Outstanding: CapCut blank-project roundtrip, authenticated parent-model creative tool use, visual artifact review, broader creation operations.

Final checks: full CLI discovery ran 536 tests successfully (23 opt-in/environment skips); the installed-Blender hub integration was run explicitly and passed separately. Rust backend full suite passed; MCP proxy's four tests passed after extending its bounded deadline. Release binaries rebuilt. Application task files are parsed as JSON before submission, so file contents cannot invoke slash commands.


Follow-up: added interactive request review (Tab or /request), explicit Up/Down + Enter selection, Escape, full-detail scrolling, and typed Other for structured questions with final review. No implicit approval and no invented free-text permission decision. Added display-only Markdown accents, leaving source text intact. Five focused panel/formatting tests and 180 terminal-related tests passed (27 environment skips in the latter run).

ArtCraft suite found in Program Files; 17 native CLI executables are discoverable. Inspected DesignCraft, SolidCraft, FilmCraft and PhotoCraft help; all describe native commands/MCP. These are promising native creation interfaces; registration and creation workflows remain unverified. Existing projects and global configurations unchanged.


Regression result: full CLI discovery ran 541 tests successfully (23 environment/opt-in skips). Actual local discovery found all 17 Craft CLI paths. New review keyboard behavior has automated coverage; human terminal usability remains to be tried in the normal user session.

