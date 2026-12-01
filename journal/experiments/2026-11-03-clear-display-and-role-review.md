# Clear display and role review

Added `/clear` to empty the selected Cof-Ai conversation display or the initial display when no session is selected, including its cached wrapped rendering. It does not delete provider history, pending requests, last responses, activity, command history, staged data or terminal scrollback, and is not secure memory erasure. Other session displays remain unchanged.

Added `/role review` to redisplay the exact staged role in its target session without sending it. Existing `/share-review` serves the same purpose for staged shares. Terminal and role tests passed for clearing, session isolation and reviewing the preserved drafts; hub integration tests with the Rust provider service also passed.
