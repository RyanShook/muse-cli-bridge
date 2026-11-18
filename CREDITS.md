# Credits and attribution

> **Unofficial community project. Not affiliated with, endorsed by, or supported by Meta.** Muse is a product of Meta; this bridge is an independent open-source tool built on the unofficial muse-cli client. It is not an official Muse API or CLI, and it depends on unofficial, reverse-engineered, unversioned interfaces that may break.

muse-cli-bridge is an independent open-source project by **RyanShook**. The credits below are dependency and upstream credit: they name the projects this bridge is built on and works with. They are not co-authors of this project.

## Built on: muse-cli by nikships

- Project: [nikships/muse-cli](https://github.com/nikships/muse-cli)
- What it is: an unofficial command-line client for your personal muse.ai AI agent. It speaks muse.ai's own gateway protocol directly: HTTPS auth with browser cookies, then an encrypted Noise-XX WebSocket to your personal agent.
- Role here: muse-cli is the transport for everything in this repo. The shim calls `muse-cli send --wait --thread`, and the streaming helper uses the muse_cli package as a library. Without muse-cli there is no bridge.
- License: MIT, Copyright (c) 2026 Nik Ships. The full license text is preserved in [third_party/LICENSE-muse-cli.txt](third_party/LICENSE-muse-cli.txt), as the MIT License requires.
- Tested against: muse-cli 0.3.14 (pinned; see Install in the README).

## The service it connects to: Muse by Meta

- Product: [Muse](https://muse.ai), by Meta.
- Role here: Muse is the personal AI agent on the other end of the bridge. This project connects to Muse; it is not Muse, it is not made by Meta, and Meta does not support or endorse it.

## Harnesses it works with

Each of these is an independent open-source project with its own authors, license, and community. The launchers in this repo only write configuration for them; none of their code is included here.

| Harness | Project | License | Tested attach |
|---|---|---|---|
| OpenCode | [anomalyco/opencode](https://github.com/anomalyco/opencode) (formerly sst/opencode) | MIT | Direct: native OpenAI-compatible provider config |
| Goose | [aaif-goose/goose](https://github.com/aaif-goose/goose), founded by Block, now stewarded by the Agentic AI Foundation (AAIF) at the Linux Foundation | Apache-2.0 | Direct: OpenAI provider via environment |
| Pi | [earendil-works/pi](https://github.com/earendil-works/pi) (formerly badlogic/pi-mono), by Mario Zechner | MIT | Direct: custom provider in models.json |
| Aider | [Aider-AI/aider](https://github.com/Aider-AI/aider) | Apache-2.0 | Direct: LiteLLM OpenAI-compatible route via environment |

Trial details and versions are in [docs/compatible-harnesses.md](docs/compatible-harnesses.md).

## Project origin

muse-cli-bridge grew out of a simple need: bringing a personal Muse agent, with its own memory and context, into ordinary terminal coding harnesses so it can do real work on your own computer, instead of settling for a stateless model API key. It is maintained as a community tool for anyone with the same need.
