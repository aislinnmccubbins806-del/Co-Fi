# Rust Claude stream bridge

The opt-in Rust provider service now exposes the distinct stream protocol, and the Claude session selects it when the experimental service environment variable is set. Version 3 is required for this path; existing version 2 services remain compatible with JSON-RPC sessions. Default Claude sessions still use Python. The bridge preserves ordered events and requires explicit permission decisions.

A local subprocess fixture exercised initialization, a user turn, a permission request and explicit denial through the actual Rust service and Claude session. The existing Rust bridge tests for JSON-RPC passed after the service version change. No Claude executable or account was used. The bridge still needs broader cancellation, resume, isolation and installed-provider verification before a default change.
