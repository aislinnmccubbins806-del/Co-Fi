# SoundCraft discovery matches its restricted command contract

The live native execute schema described a general command gateway, although Cof-Ai permits only five commands. Rust now exposes a narrowed schema for SoundCraft execute: command is an enum of mix.volume, mix.pan, edit.select, edit.undo and edit.redo; params is an optional object; extra top-level keys are forbidden. The native schema is retained under allOf so the wrapper does not remove native constraints. Original tool annotations remain intact. The description explicitly states the review requirement and imported-track selection step. One shared constant supplies both the advertised enum and staging policy.

Five focused Rust Craft tests passed, including preserved native constraints and unchanged unrelated tool descriptions. Seven native Craft hub integration tests passed; the SoundCraft case reads the live helper's exposed execute schema and checks its enum, native constraint composition and review description before testing forbidden commands and reviewed save behavior. Release craft service rebuilt. No model, playback or network test was used.

This improves discoverability rather than granting new permissions. Other creative adapters with generic command gateways still need their advertised schemas audited against their wrapper constraints.
