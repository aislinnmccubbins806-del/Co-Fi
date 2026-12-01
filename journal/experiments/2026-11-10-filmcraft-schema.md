# FilmCraft command discovery exposes supported contracts

FilmCraft's generic native command_run schema is now combined with Cof-Ai's seven supported creation/edit/export alternatives. Each alternative advertises its exact command ID, required parameter names, closed parameter object, relevant numeric bounds and fixed export settings. The original native schema remains in allOf. The command/required-key table is shared with runtime validation. The description identifies PNG-only export and the absence of project-open/import support.

The schema is guidance, not an approval or filesystem validator. Rust still checks absolute workspace paths, existing parents, byte-length limits and the frozen reviewed call. JSON Schema string lengths count characters, so the 128-byte UTF-8 name limit is also described explicitly and enforced by Rust.

One focused FilmCraft Rust test passed. Seven native Craft hub integration tests passed after rebuilding the release service. The FilmCraft test validates the live exposed schema, rejects unsupported open, missing sequence dimensions, asynchronous export, invalid matte color and extra parameters, then validates all real creation/save/export calls against that schema before passing them through native review and execution. Existing denial, artifact header/dimensions and consumed-approval rejection checks still pass.

No live model calls or visual review were performed. Existing wheels must be rebuilt to include the new native schema behavior.
