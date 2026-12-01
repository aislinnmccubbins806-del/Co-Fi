# Contributing

Keep the first local demo path working. Read `KIROWEEEN_PROJECT_PACKAGE_v1/package_staging_v1/KIRO_PROJECT_SPEC.md` and the applicable `.kiro/steering` files before changing behavior.

- Keep the project sweep read-only with respect to user source files.
- Keep the game local. Do not add a hosted service or web server to the core flow.
- Add or update the relevant `.kiro/specs` file before adding a feature.
- Record meaningful architectural decisions in `journal/`.
- Prefer the Python standard library for the CLI and keep optional runtimes optional.

