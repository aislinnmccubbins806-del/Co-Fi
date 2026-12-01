# Custom terminal sprite preview

The Rust terminal-art adapter already renders bounded palette grids as well as the hub's cached companion and crystal presets. Added an optional `--preview` mode and an editable Crystal Trail JSON example so a developer can see custom grids in the terminal without writing a JSON response parser. The existing structured output stays the default for the hub. Preview output falls back to plain ASCII when redirected or when `NO_COLOR` is set. The example is not yet configurable as the hub's live artwork; the hub still uses its built-in presets and ASCII fallback.

Verification: the Rust pixel-art integration tests cover redirected preview fallback and the existing modes, bounds, and rejection of terminal controls. Terminal appearance still depends on the user's terminal and font.
