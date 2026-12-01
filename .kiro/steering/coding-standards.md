---
inclusion: always
---
# Coding standards

- Use Python standard library at runtime unless a reviewed spec justifies a dependency.
- Keep functions small and typed where useful; use clear user-facing errors.
- Use UTF-8 JSON and UTC ISO-8601 timestamps.
- Keep custom-engine physics, rendering, level data, and persistence separated so the game remains testable without a window.
- Add fixture coverage for every CLI state transition and inspect all generated files.
- Run the CLI verification suite twice before accepting a CLI milestone.

