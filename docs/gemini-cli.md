# Gemini CLI: via an extra bridge, not direct

> Unofficial community project. Not affiliated with, endorsed by, or supported by Meta.

Gemini CLI is **not** in this bridge's tested-direct list, and this page exists so the record is accurate rather than flattering:

- Gemini CLI has no setting for a custom OpenAI-compatible endpoint, so it cannot be pointed at the shim (`http://127.0.0.1:8787/v1`) the way OpenCode, Goose, Pi, and Aider can.
- In trials it was attached only through a separate, purpose-built translation bridge process that spoke Gemini CLI's expected API shape on one side and the shim protocol on the other. That bridge is not shipped in this repository.
- Gemini CLI is deprecated upstream in favour of its successor tooling, so no launcher is maintained for it here.

If you need Gemini CLI specifically, expect to write and maintain that extra bridge yourself. For a direct attach today, use one of the tested harnesses: OpenCode, Pi, Goose, or Aider.
