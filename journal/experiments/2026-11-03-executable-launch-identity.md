# Executable identity at launch

The Windows command runner now records the resolved executable's file identity, size and last-write time during proposal validation. The worker opens the path without write or delete sharing, checks the recorded fields, and holds the handle until process creation returns. An unavailable or changed executable fails to start. A replacement-after-approval test and a handle-sharing test passed, as did ordinary command execution.

This narrows a race; it is not a content hash or sandbox. In-place modification with restored metadata, already writable mappings, path ancestors and differing filesystem behavior remain limitations. Executables that cannot be opened for reading or are held incompatibly may now fail closed.
