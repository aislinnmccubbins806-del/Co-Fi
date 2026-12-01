# Cof-Ai launcher and Agent Deck

## Decision

Add a `cof-ai` launcher command and an Agent Deck inside the custom desktop app. The deck lets the user select Codex or Kiro, optionally provide an opening prompt, and explicitly launch the selected provider in a separate terminal rooted at the launch folder.

## Safety boundary

Provider discovery remains read-only. A provider is never launched merely by opening Cof-Ai or switching the selected card. Launch happens only after the user presses Enter in Agent Deck. The process uses a fixed argument array, has no shell, does not add trust-all flags, and preserves each provider's own approval prompts.

## Usage

Run `powershell -ExecutionPolicy Bypass -File .\scripts\install-cof-ai-command.ps1` once from the project root. Open a fresh terminal in any project directory and run `cof-ai`.
