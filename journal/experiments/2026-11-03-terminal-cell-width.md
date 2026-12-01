# Terminal cell width

The terminal previously used character counts for layout, so double-width characters could exceed the available columns. Added standard-library cell sizing for common wide and combining characters to the conversation, activity view, session header, composer and generated-art clipping. Tabs are expanded for display, and combining marks at a wrap boundary remain with their preceding character.

The 40-column terminal fixture exercises a wide-character session name and response, a combining mark at a wrap boundary, and a long emoji composer. The installed OpenCode local-model loopback also passed. Width rules for emoji sequences and ambiguous characters can vary between terminals and fonts, so wider compatibility remains open.
