# Image comparison workflow

Extended image input with `/image --compare REFERENCE RESULT -- QUESTION`, accepting two to four ordered previews. Rust owns workspace containment, file/header checks, base64 packaging, and the aggregate 400 KiB bound. All files must package successfully before a provider turn is submitted. Python handles command input and presentation. Codex and image-capable ACP adapters send ordered image blocks; Caffie's guidance and `/help` include the command. Native image executable selection now respects the backend executable suffix for non-Windows layouts.

Validation: release Rust image binary rebuilt offline. Eight image-command tests, 33 ACP adapter tests, and 19 Codex adapter tests passed. New cases check exact ordered bytes, invalid second-file rejection without sending, aggregate bounds, containment, malformed comparison syntax, and ACP capability enforcement. No live model calls were made. Header validation is not full decoding; provider acceptance and visual reasoning remain separate live checks.


Terminal verification follow-up: retained the existing single-image transcript label while numbering comparison inputs. Expanded `scripts/verify-tmux-startup.py --rust-provider --images --codex-images --layout` to compare distinct valid PNGs through both ACP and Codex fixtures and reject a missing second attachment without any extra provider turn. The first run exposed a verifier assumption about unwrapped filenames; the assertion now uses the short numbered marker and still validates complete exact bytes from the provider protocol log. Eight image tests passed again after restoring the single-image label.

The corrected complete tmux run passed: both image routes, four terminal layouts, explicit review denial, setup cancellation, normal quit, session removal and temporary-directory cleanup. No paid or authenticated model calls were made.
