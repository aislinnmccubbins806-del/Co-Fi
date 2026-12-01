# Rust Claude stream foundation

Added a separate stream-json protocol to the experimental Rust provider transport. It correlates control replies by generated request ID, preserves provider events in order, and accepts explicit stream records without deciding permissions. JSON-RPC and stream operations reject use with the wrong protocol. Malformed control response IDs fail the connection closed.

The Rust provider transport tests passed with local subprocess fixtures, including concurrent out-of-order control responses, a provider permission request followed by an explicit denial, malformed response IDs, and cross-protocol rejection. The optional installed OpenCode test was not enabled in this run. No Claude executable or account was used.

This is library groundwork only: the private service and hub do not yet expose the stream path, and existing Claude sessions continue to use Python. Service integration, adapter compatibility, cancellation and permission races, and broader verification remain open.
