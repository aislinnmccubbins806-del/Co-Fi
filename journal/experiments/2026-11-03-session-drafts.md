# Session-scoped composer drafts

The shared composer previously carried unsent text across session switches. Cof-Ai now retains a separate in-memory draft for each live session, restores it when that session is selected, and discards it on session close or workspace change. Selecting a session does not send a draft.

Unit tests cover switching, direct session selection and closing a session. In an interactive Windows pseudo-terminal with two local fixture agents, different drafts remained with their respective recipients when switching by arrow keys. No fixture prompt was submitted in that check. The requested tmux test remains open.

The composer now displays the selected session's position and name in both visual and plain layouts. Long names retain their beginning and end with a `~` marking omitted characters, so similar prefixes are easier to distinguish. A narrow-terminal test covers two similar long names; an interactive Windows pseudo-terminal check also switched between two similarly named fixture sessions and displayed the correct recipient. `/agent list` remains available for full names.
