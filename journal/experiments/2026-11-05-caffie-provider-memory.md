# Remember Caffie's provider

Caffie now remembers the provider once guided setup reaches the work stage and its first submission is accepted. The same applies when the Caffie template is selected through ordinary guided setup. Cancelled or rejected setup does not replace the preference. A preference write failure is reported without marking an already accepted prompt as failed or sending it again.

`/caffie` and `/coffi` select an existing Caffie session if present. Otherwise they reuse the remembered installed provider and open instruction review, without starting a provider or sending context automatically. `/caffie PROVIDER` overrides the choice for this setup; only completing setup updates the remembered default. `/caffie forget` clears the preference. Missing/unavailable/corrupt preferences fall back to provider selection with a notice.

The versioned, bounded per-user preference contains only the provider name. It does not save credentials, prompts, a model selection or conversation history. Actual provider session restoration remains `/save-session` and `/resume NAME`.

Four focused persistence/onboarding tests passed, covering remembered choice, override/cancel, corrupt/unavailable fallback, reset, existing-session selection, rejected submission and write failure without resubmission. Existing guided-setup tests passed, as did 180 terminal-related tests (27 environment/opt-in skips).
