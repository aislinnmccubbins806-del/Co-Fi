# Request identifiers in narrow terminals

The request list previously displayed the full provider ID before the short Cof-Ai handle. A long ID could push the handle out of view, and embedded newlines could make the list harder to interpret. The list now puts the handle first; request-list, notification and review headings show a single-line escaped, bounded preview of the provider ID. The full original ID remains in memory for request identity and responses.

A two-session test used a long ID containing a newline, confirmed both handles were visible at 40 columns, and verified that an explicit denial was routed with the full original ID and request identity. All 102 terminal tests and 17 ACP command integration tests passed. The general hub integration suite passed 12 tests with three skips. These are local fixtures, not tmux or authenticated-provider checks.

A subsequent full CLI regression passed 462 tests with one skip, with both Rust backends, the pixel-art adapter and isolated OpenCode startup enabled. The startup checks sent no model prompt. Authenticated-provider and tmux verification remain open.

November 4 Rust-transport follow-up: in a 40-column Windows pseudo-terminal, selected `/transport rust` and started two local ACP fixture sessions. Each produced a pending request with the same provider ID; the header showed two requests and `/requests` showed distinct handles and owners. A denial attempted from the wrong session was rejected; explicit denial in each owning session completed both fixture turns and cleared the reminder. The fixtures execute no requested action, and this was not an authenticated-provider or tmux test.
