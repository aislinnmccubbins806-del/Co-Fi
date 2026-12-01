# Project checks

Run the CLI tests twice before accepting a CLI milestone:

```powershell
python -m unittest discover -s agent-cli/tests -v
python -m unittest discover -s agent-cli/tests -v
```

The tests use a disposable fixture copy and isolated per-user data directory. They verify that a fixture scan leaves the project tree untouched, generates an evidence-linked quest, progresses through acceptance and completion, and exports JSON. No test scans or writes to the real workspace.

