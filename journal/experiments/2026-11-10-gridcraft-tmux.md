# Installed GridCraft through tmux

Added `--gridcraft` to the real terminal verifier. Ran:

```powershell
python scripts/verify-tmux-startup.py --installed-python .tools/clean-cli-install-sqwi63og/checkout/.venv/Scripts/python.exe --rust-provider --gridcraft
```

Passed: installed-package preflight without copying CLI source/native services, actual terminal startup and guided Caffie fixture setup; `/app new gridcraft analyst`; reviewed workbook creation, matrix input and `=SUM(B2:B3)` in B4; denied save with no file written; approved XLSX save with formula checked in worksheet XML; approved CSV export with original header and calculated total 10; agent close, setup cancellation, normal quit, session removal and temporary-project cleanup.

The native app ran headlessly and used disposable files. No authenticated model or account was involved. This establishes terminal review and persisted workbook content for this creation path, not visual layout, imported-workbook fidelity or a native filesystem sandbox.
