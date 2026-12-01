# Conventional game command behavior

Found that the game used ArgumentParser(add_help=False) and parse_known_args, causing --help and unknown options to open a window. It now supports normal --help/-h, rejects unknown/missing arguments with exit code 2, and validates an accessible existing workspace directory before creating Tk. Tk import is delayed until game creation, so help does not require Tk to initialize. Missing Tk produces an actionable exit-code-1 message.

The source game launcher also resolves --workspace relative to the caller before changing to the trusted checkout directory. It forwards remaining arguments and preserves the child exit code. Installed launches continue to use the installed module directly. These changes preserve the trusted working directory used for companion subprocesses.

All 13 custom-engine tests passed, including four new argument-behavior cases and the nine existing physics/render/Workbench tests. Two source-launcher tests passed for relative workspace resolution, help forwarding and exit-status preservation. The standalone verifier now checks cof-ai-game --help before its real Tk smoke test.

The native-enabled standalone wheel passed all 16 installation checks in `.tools/clean-cli-install-88lmxq_1/report.json`, including installed game help, real Tk frame loading and the quest workflow. The final source-only relative-path wrapper correction was separately covered by the two launcher tests after this wheel was built; the installed entrypoint branch was unchanged.
