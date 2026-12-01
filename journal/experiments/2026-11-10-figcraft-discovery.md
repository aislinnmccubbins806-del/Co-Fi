# FigCraft interface discovery and CapCut prerequisite

Rechecked CapCut's existing integration record. Native control remains unimplemented; the earlier restricted launch exited before usable controls appeared. A directory-name check under the default local draft root found no `*CofAi*` directory. This is not proof that a project with that display name does not exist elsewhere. Asked the user whether the disposable empty `CofAi-integration-test` project is ready; no personal draft contents were read or modified during this check.

Inspected installed `C:/Program Files/ArtCraft/FigCraft/figcraft-cli.exe --help` and `mcp --help`. The native interface documents headless automation read/write roots, and separately an attached-app mode that refuses these roots. Started only headless MCP under a disposable workspace, initialized protocol `2024-11-05`, listed tools, and closed the process. No editing calls were sent. Catalogue evidence: `.tools/figcraft-discovery-oyvial92/catalogue.json`.

Dedicated design tools include create_node, set_properties, inspect_document, get_node, select, export, open_file, save_file, undo, redo and type_text. General command/batch, pointer/key, UI inspection and attached-app change events also exist but need not be exposed to create designs.

An adapter-specific validation requirement emerged: create_node uses `path` for SVG drawing instructions, whereas open/save/export use it for a filename. Cof-Ai's shared recursive file-path guard would reject valid SVG path data. Implement a tool-aware distinction rather than loosening all path checks. Document selectors can also be strings representing file paths and need separate handling. Property bags need examination before exposure because the schema leaves them open-ended.

FigCraft remains detected-only. Discovery establishes protocol availability and a concrete implementation contract, not authoring, file-scope enforcement, save/reopen, export or visual fidelity. CapCut remains pending its disposable-project prerequisite; the broader goal is not blocked while FigCraft and other checklist work remain available.
