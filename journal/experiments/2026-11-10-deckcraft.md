# DeckCraft presentation adapter

Inspected installed `C:/Program Files/ArtCraft/DeckCraft/deckcraft-cli.exe --help` and `mcp --help`. The documented headless MCP mode supports automation read/write roots and rejects combining roots with live attachment. Read-only catalogue discovery is retained in `.tools/deckcraft-discovery-qll3yu6k/catalogue.json`.

Added DeckCraft to the Rust Craft service and Python discovery/Caffie guidance. Fourteen dedicated presentation tools are exposed; generic commands/batches, keyboard/pointer and live-app control are excluded. Existing explicit review, path validation, native roots, consumed approval and unknown-outcome handling apply.

Rebuilt release Craft service offline. The first native test found the shared test review helper hard-coded `artist`; it now uses `session.name`. All ten native Craft hub tests then passed in 18.069 seconds. Eight focused Rust Craft tests passed. An added picture-import check failed with the old header-only image fixture; using a generated complete RGB PNG with CRCs passed the targeted DeckCraft test in 2.043 seconds. This check covers source preservation, outside-path rejection, embedded PPTX media, fresh-process reopening and PNG export in addition to slide text, shapes, denial and save.

Native tests validate stored content and file signatures, not human visual quality. Tables/charts and other formats, live-model authoring and DeckCraft tmux interaction remain unverified. The previous standalone wheel predates this adapter and must be rebuilt before installed-release DeckCraft claims.
