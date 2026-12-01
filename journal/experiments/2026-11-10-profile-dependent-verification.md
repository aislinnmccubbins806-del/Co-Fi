# Profile-dependent verification boundary

Re-ran the installed Kiro v1 startup probe with a 15-second limit and a new report at `.tools/kiro-startup-2026-11-10-check.json`. Windows profile lookup returned unavailable (`0x80070002`); Kiro exited before initialization with `home directory not found`. No model prompt was sent. This does not contradict the user's earlier normal-profile startup success; it prevents this environment from establishing current live callbacks/model behavior.

The opt-in local YouTube hub integration passed (one test), exercising native helper preparation and review without Google traffic. `scripts/verify-youtube-local.py` separately recorded secure random and SHA-256 checks passing, Windows credential encryption failing with error 2, unapproved-call rejection, explicit denial, and private local preparation with `network_started=false`. Its report is `.tools/youtube-local-zvjrt8f1/report.json`; OAuth readiness is false. No account, browser, video upload or publication was invoked.

Asked the user for bounded normal-PowerShell output from the Kiro startup and offline YouTube checks. No secrets or tokens are requested. The request remains pending; no profile setting or permissions were changed to work around these failures.

Corrected `/doctor` and Kiro disconnect guidance: unavailable Windows profile lookup is now distinguished from a missing configured provider home, and a home override is not presented as its cure. Other provider-home diagnostics remain available. Fifteen provider-home tests passed, including the new Kiro diagnostic regression.
