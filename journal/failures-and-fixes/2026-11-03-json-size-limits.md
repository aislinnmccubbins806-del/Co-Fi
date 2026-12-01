# Persistence size boundaries

Session metadata had a 128,000-byte read limit but no matching pre-write check, so sufficiently large valid multi-byte names and IDs could create a file that could not be reopened. Provider registration and home settings already checked serialized length, but their checks did not include Windows text-mode CRLF expansion.

The three stores now calculate the size of the same formatted UTF-8 JSON after platform newline conversion before writing. If a save exceeds its read limit, it fails without replacing the existing file. Tests exercise a near-limit multi-byte session store and provider registry and home boundaries, including preservation of the previous data. The symbolic-link checks remain non-atomic and are not a filesystem sandbox.
