# GridCraft creation-only spreadsheet adapter

Inspected installed `C:/Program Files/ArtCraft/GridCraft/gridcraft-cli.exe` help and live MCP catalogue (2024-11-05), retained at `.tools/gridcraft-discovery-kgc3yxka/catalogue.json`. Unlike the previously connected document/audio apps, the documented GridCraft MCP interface does not advertise automation read/write roots.

Added a Rust creation-only adapter exposing new_workbook, inspect_workbook, write_range, read_range, set_cell, get_cell and save_workbook. Imported workbooks, arbitrary commands, general evaluation and live UI are excluded. The process starts in-process MCP without --connect or --in. Explicit exports are constrained by existing canonical workspace-path checks and supported extensions; save-in-place without a path is rejected.

Rust validates A1-style references within columns A..IV and rows 1..10000, finite read ranges and write matrices up to 10000 cells. Strings are bounded; formula inputs permit only arithmetic, bounded same-sheet cell/range references and a short pure-function list. Quoted strings, external/cross-sheet references and other function names are rejected. Exposed schemas preserve native constraints while excluding unsupported argument fields and requiring explicit ranges/export paths. Descriptions and `/app schema gridcraft` explain the additional runtime limits. These controls are not an OS sandbox or proof of imported-file safety.

The focused Rust validator test passed its accepted arithmetic/data cases and rejected external functions, imports, oversized ranges and unsupported export formats. Nine native Craft hub integration tests passed in 19.274 seconds after the final release-service rebuild. GridCraft creation wrote labels and numbers, calculated SUM(B2:B3), denied a save without output, approved XLSX export and inspected the stored formula in worksheet XML. CSV export returned the expected computed total 10. Live exposed schemas were validated; missing export paths and unsupported sheet selectors were rejected. No model/network calls were made.

Reopen/import support, other export format fidelity, visual review, live model delegation and tmux coverage for GridCraft remain open. Previous wheels predate this adapter and must be rebuilt before distribution.
# Bounded code-review follow-up

The independent reviewer found no concrete escape or validation defect in the GridCraft tool allowlist, closed arguments, bounded ranges/formulas, explicit export path checks and once-only review handling. This was code inspection, not an independent native test rerun. The absence of advertised native automation roots remains a trust limitation.

