# Changelog

## Unreleased

- Replay the beginning of a completed session with `roleplay branch` and supply
  alternative replies to a fresh application.
- Record independent observations with `record_readback` and evaluate JSON
  policies with `roleplay check`. Missing evidence produces an inconclusive result.
- Demonstrate a refund approval defect and its repair in a local SQLite application.
- Run bounded TLA+ checks, five negative controls and CLI comparisons in CI.

## 0.1.0

- Extract the model-roleplay file relay into an independent Python package.
- Add a session-based CLI, generic tools, complete prompt capture, and a local
  Responses transport with JSON and SSE replies.
- Require explicit question numbers and refuse duplicate or unavailable replies.
- Separate timeout, cancellation, and application completion.
- Include an inventory demo, SDK integration checks, and integration documentation.
