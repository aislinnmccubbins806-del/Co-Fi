# Installed plain terminal verification

Ran the refreshed wheel through real tmux with `COFAI_PLAIN=1` and `NO_COLOR=1`:

```powershell
python scripts/verify-tmux-startup.py --installed-python .tools/clean-cli-install-sqwi63og/checkout/.venv/Scripts/python.exe --rust-provider --plain --layout --images --codex-images
```

Passed: installed package preflight, guided Caffie creation/model/task fixture, recipient/composer and inbox navigation at 80x24, 40x24, 40x12 and 110x30; captured screens contained no SGR style/color sequences. Local image inspection sent no prompt; ACP/Codex single and comparison inputs retained exact bytes and order, and invalid comparisons sent no partial turn. At 40x12 the complete long review remained reachable, Enter without a selected choice did not answer, and explicit denial produced one rejection. Setup cancellation, quit, session removal and temporary-project cleanup passed.

This confirms these installed keyboard workflows without decorative color. It does not establish screen-reader compatibility, every terminal/font combination or authenticated model behavior. The CLI reference's app identifiers were also reconciled against the current nine-entry `CRAFT_APPS` set, retaining explicit per-app capability limits.
