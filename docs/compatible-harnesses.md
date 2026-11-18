# Compatible harnesses: use Muse in OpenCode, Goose, Pi, Aider, and more

> Unofficial community project. Not affiliated with, endorsed by, or supported by Meta.

## Tested and verified (direct attach)

These harnesses were tested live against the bridge in November 2026, unmodified, each with a launcher proven against the production bridge on port 8787: a plain exact-string reply test, a marker-file hunt using the harness's own tools, and a resume/continue test.

| Rank | Harness | Version tested | Attach route | Launcher |
|---|---|---|---|---|
| 1 | OpenCode | 2.3.0 | Direct: native v2 OpenAI-compatible provider config | `opencode-muse` |
| 2 | Pi | 0.73.1 | Direct: custom provider in `models.json` | `pi-muse` |
| 3 | Goose | 1.59.0 | Direct: OpenAI provider via environment | `goose-muse` |
| (class) | Aider | 0.86.2 | Direct: LiteLLM OpenAI-compatible env route | `aider-muse` |

Aider is listed separately because it is a pair-programming editor, not an autonomous tool-loop harness: it reasons over the files you add to the chat plus its repo map, and cannot search a directory on its own. Its direct attach and launcher were proven the same way (plain replies and ask-mode inspection over added files). Being ranked below the tool-loop harnesses is a fit judgement, not an incompatibility.

The built-in terminal REPL (`muse-cli-bridge-repl`) also ships in this repo and shares the same Muse thread as the shim.

## Should work, not tested here

Any harness or client that lets you set a custom OpenAI-compatible base URL / provider can point at the bridge:

- Base URL: `http://127.0.0.1:8787/v1`
- Model: `muse-personal`
- API key: any non-empty dummy value, if the client requires one

Examples in that class include Cline, Continue, Hermes, and smolagents. They are **not** claimed as tested; if you try one, run the verification steps in the README (plain reply test, then a tool-call test) before relying on it.

## Not direct: Gemini CLI

Gemini CLI offers no custom OpenAI-endpoint configuration. In trials it only worked through a separate translation bridge process, never by pointing it at the shim, and Gemini CLI is deprecated upstream. It is not part of the tested-direct list. See [gemini-cli.md](gemini-cli.md).
