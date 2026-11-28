# muse-cli-bridge: Use Muse (Meta AI) in OpenCode, Goose, Pi, and your terminal via muse-cli

> **Unofficial community project. Not affiliated with, endorsed by, or supported by Meta. Muse is a product of Meta; this bridge is an independent open-source tool built on the unofficial muse-cli client.**
>
> This is **not an official Muse API and not an official Muse CLI**. It depends on unofficial, reverse-engineered, unversioned internal interfaces of muse.ai that may break at any time. Latency is chat-paced, not API-paced.

## What is muse-cli-bridge?

**muse-cli-bridge is an unofficial localhost bridge that connects your personal Muse agent, the Muse assistant you use at muse.ai, to terminal coding harnesses such as OpenCode, Goose, Pi, and Aider, through the unofficial muse-cli client.** It's Muse in your terminal leveraging the harness you prefer: the harness is the unique piece that makes it possible, exposing your agent as an OpenAI-compatible endpoint (model `muse-personal`) so the agent can answer with its memory and context and use the harness's tools on your own computer.

> **TL;DR:** muse-cli-bridge is an unofficial, open-source bridge (not affiliated with Meta) that puts your personal Muse agent from muse.ai into your CLI, with its memory, context, and tool calling. It runs a local OpenAI-compatible shim on `http://127.0.0.1:8787/v1`, built on muse-cli, that OpenCode, Goose, Pi, Aider, and other OpenAI-compatible clients and editors can point at. You need a Muse account, muse-cli authenticated with your own Muse login, Python 3.10+, and one harness. No Tailscale, VPN, extra server, or port forwarding is needed: everything runs on your own computer, and the only network connection is muse-cli signing in to muse.ai.

![Terminal window showing a real muse-cli-bridge install: install.sh completes, the muse-shim starts listening on http://127.0.0.1:8787/v1 with model muse-personal, and curl checks return the muse-personal model list and a healthy status](docs/images/terminal-bridge.png)

*The bridge running locally: install, shim start, and the two checks from the Install section below. Terminal output rendered from a real install session for legibility (paths shortened to `~/`); it is a rendered example, not a photograph of a live session.*

**muse-cli-bridge brings your personal Muse agent, your Muse assistant from muse.ai, into your CLI, with its memory and context, and gives it hands on your own computer.** This is not plugging a raw model into your terminal. The same personal Muse agent you talk to at muse.ai does the thinking, in a real Muse thread, and a local harness (OpenCode, Goose, Pi, or Aider) gives that agent tools on your own machine: shell commands, file read/write/edit, search, and process and system info, executed locally under your permission gates. Your Muse personal assistant, in the terminal, able to actually do the work, not just chat about it.

Under the hood it is a localhost OpenAI-compatible API shim, bridge, and gateway built on [muse-cli](https://github.com/nikships/muse-cli): any terminal CLI, coding agent, or AI harness that accepts a custom OpenAI-compatible base URL can point at `http://127.0.0.1:8787/v1`, choose the model `muse-personal`, and reach your agent through it. Streaming, tool calls, and ready-made launchers for OpenCode, Goose, Pi, and Aider are included.

Author and maintainer: **RyanShook**. License: MIT. Credits: see [CREDITS.md](CREDITS.md) and [NOTICE](NOTICE).

## Contents

- [What is muse-cli-bridge?](#what-is-muse-cli-bridge)
- [Not just a pipe: your Muse agent, with its context, working on your computer](#not-just-a-pipe-your-muse-agent-with-its-context-working-on-your-computer)
- [How it works](#how-it-works)
- [Compatible harnesses](#compatible-harnesses)
- [Under the hood](#under-the-hood)
- [Install](#install)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Streaming](#streaming)
- [Tool calls](#tool-calls)
- [FAQ](#faq)
- [Troubleshooting](#troubleshooting)
- [Alternatives and comparison](#alternatives-and-comparison)
- [Credits](#credits)

## Not just a pipe: your Muse agent, with its context, working on your computer

Most ways of putting an AI in a terminal plug in a raw model. This one brings in an agent, yours. Three layers make the difference:

### The agent, not a model

A raw model API gives you a model: powerful, but stateless, with no memory of you, no agent context, and no history beyond what your code sends it on each call. muse-cli-bridge reaches something different. Through [muse-cli](https://github.com/nikships/muse-cli), every turn goes into a real Muse thread, where your actual personal Muse agent replies. You are not getting a completion from a model that happens to share a name with your assistant; you are talking to the assistant itself, the same agent you use at muse.ai and in the Muse apps.

### Full context: a Muse agent with memory, in your terminal

Because the replies come from your own agent, it brings what it brings to any of your Muse conversations: its memory of you, your personal context, and the standing instructions it works under, in one persistent Muse thread that the whole terminal setup shares. That is the honest scope of "full context" here: the context lives with the agent, in its Muse thread, together with whatever the local session sends it (your machine context, your project files, your prompts). The bridge does not copy the agent's server-side world into the CLI; it brings the CLI to the agent.

### Computer use: hands on your own computer, under your control

The harness runs on your own computer and lends the agent its tools. When your Muse agent wants to act, it calls a tool; the harness runs that tool locally: shell commands, reading, writing and editing files, searching a codebase, checking processes and system info. This is Muse with shell and file access, Muse computer use in the practical sense: full local tool access on your own computer, under your control. Each harness applies its own tool-approval settings, so sensitive calls stay behind the permission gates you configure in the harness you choose. It is not Meta's official computer-use product, and nothing runs anywhere but your machine.

|  | Raw model API | muse-cli alone | muse-cli-bridge + a harness |
|---|---|---|---|
| What you are talking to | A model endpoint | Your personal Muse agent, by text | Your personal Muse agent, inside a working CLI harness |
| Memory and context of you | None, unless you build it and send it yourself | The agent's own memory and context, in its Muse thread | The same agent context, in the one persistent thread the terminal stack shares, plus your local session context |
| Can use tools on your computer | Only tools you build and host yourself | No: muse-cli is transport and chat, with no local tool loop | Yes: the harness's shell, file, search, and process tools |
| Where tools run | Your server, your code | Nowhere, there are no local tools | On your own computer, under your permission gates |
| Streaming | Native API streaming | Completed replies only (`send --wait` polls) | Real token streaming of the agent's reply |
| Best for | Production apps, speed, SLAs | Chatting with your agent from a shell | Real work in your terminal, with the agent that knows you |

## How it works

The basic flow, in five steps:

1. **You work in a harness on your computer** (OpenCode, Goose, Pi, or Aider). The harness is configured to talk to an OpenAI-compatible model endpoint at `http://127.0.0.1:8787/v1`, model `muse-personal`, the way it would talk to any model provider.
2. **The bridge receives the request.** muse-cli-bridge (the shim) is a small local server on that address. It translates the harness's request into the bridge protocol and works out what is new in the conversation.
3. **Your personal Muse agent replies.** The bridge sends the turn through muse-cli into a real, persistent Muse thread, where your own Muse agent, with its memory and context, reads it and answers.
4. **The reply streams back.** Text streams token by token through the bridge to your harness, like a normal model response.
5. **Tool calls loop locally until the task is done.** When the agent calls a tool instead of answering in text, the bridge hands that call back to the harness in standard OpenAI `tool_calls` shape. The harness runs the tool on your computer, under your permission gates, and sends the result back through the bridge to the agent, which continues from there.

```
  Your computer                                      muse.ai
 ┌────────────────────────────┐
 │ OpenCode / Goose / Pi /    │
│ Aider                      │
 │ (local tools: shell,       │
 │  files, search, processes) │
 └──────┬──────────────▲──────┘
        │ requests     │ tool calls run locally,
        │              │ results go back
        ▼              │
 ┌────────────────────────────┐      ┌─────────────────────────┐
 │ muse-cli-bridge (shim)     │      │ Your personal Muse      │
 │ 127.0.0.1:8787, model      ├─────►│ agent, in a real Muse   │
 │ muse-personal              │      │ thread, with its memory │
 └────────────────────────────┘      │ and context             │
        via muse-cli                 └─────────────────────────┘
```

Deeper implementation detail (thread management, the prompt-mediated tool protocol, the lean-payload levers, streaming internals): [docs/how-it-works.md](docs/how-it-works.md) and [Under the hood](#under-the-hood) below.

## Compatible harnesses

The bridge was tested end to end in live trials (November 2026) with the harnesses below. "Tested, direct" means the unmodified harness attached straight to the bridge's OpenAI-compatible endpoint, with no extra adapter code.

| Harness | Tested version | Attach | Launcher | Setup doc |
|---|---|---|---|---|
| OpenCode | 2.3.0 | Direct, native OpenAI-compatible provider config | `opencode-muse` | [docs/opencode.md](docs/opencode.md) |
| Pi | 0.73.1 | Direct, custom provider in `models.json` | `pi-muse` | [docs/pi.md](docs/pi.md) |
| Goose | 1.59.0 | Direct, OpenAI provider via environment | `goose-muse` | [docs/goose.md](docs/goose.md) |
| Aider | 0.86.2 | Direct, LiteLLM OpenAI-compatible route via environment | `aider-muse` | [docs/aider.md](docs/aider.md) |

Trial ranking as a daily driver was OpenCode first, Pi second, Goose third. Aider also attached directly and its launcher was proven; it is a pair-programming editor rather than an autonomous tool-loop harness, so it works within that class (you add the files; it does not search a directory on its own).

### Use Muse in OpenCode

Install the bridge (below), then run `opencode-muse`. The launcher auto-starts the shim, writes an isolated OpenCode config with a custom OpenAI-compatible provider (`baseURL: http://127.0.0.1:8787/v1`, model `muse-personal`, dummy API key), and opens the OpenCode TUI. Your normal OpenCode config is never touched. Full steps: [docs/opencode.md](docs/opencode.md).

### Use Muse with Goose

Run `goose-muse`. The launcher auto-starts the shim and sets Goose's OpenAI provider environment (`GOOSE_PROVIDER=openai`, `GOOSE_MODEL=muse-personal`, `OPENAI_HOST=http://127.0.0.1:8787`, dummy key). Full steps: [docs/goose.md](docs/goose.md).

### Use Muse in Pi

Run `pi-muse`. The launcher auto-starts the shim and writes an isolated Pi `models.json` with an `openai-completions` provider pointing at the shim, then runs `pi --provider muse-shim --model muse-personal`. Your normal `~/.pi` is never read or written. Full steps: [docs/pi.md](docs/pi.md).

### Use Muse with Aider

Run `aider-muse your-files.py`. The launcher auto-starts the shim and exports LiteLLM's OpenAI-compatible route (`OPENAI_API_BASE=http://127.0.0.1:8787/v1`, dummy key, model `openai/muse-personal`), with analytics and auto-commits off. Full steps: [docs/aider.md](docs/aider.md).

### Other OpenAI-compatible clients: should work, not tested here

The general rule: **any harness or client that lets you set a custom OpenAI-compatible base URL / provider can point at this bridge.** Set the base URL to `http://127.0.0.1:8787/v1`, the model to `muse-personal`, and any dummy API key if the client insists on one. Clients in that class, for example Cline, Continue, Hermes, and smolagents, **should work but were not tested with this bridge**; only the harnesses in the table above are claimed as tested.

### Gemini CLI: via an extra bridge, not direct

Gemini CLI has no custom OpenAI-endpoint configuration, so it could only be attached through a separate translation bridge in trials, not by pointing it at the shim. It is also deprecated upstream. It is therefore **not** in the tested-direct list; see [docs/gemini-cli.md](docs/gemini-cli.md) for the accurate details.

## Under the hood

Key design points:

- **One persistent thread.** Every client of the shim shares a single Muse side chat, stored in `~/.local/state/muse-cli-bridge/thread.json`. If that thread is deleted, the bridge recreates exactly one, re-sends the protocol/context packet, and continues. It never spawns a thread per session.
- **Prompt-mediated tool calls.** The agent is not a stateless model with native function calling. The shim teaches it a protocol: answer in plain text, or with one fenced `muse-tool` block naming one of the harness's tools. The shim parses that block back into a standard OpenAI `tool_calls` response, and renders tool results back into the conversation.
- **Lean payloads.** Tool schemas are forwarded as a compact one-line-per-tool summary, client system-prompt boilerplate is not forwarded, session-title calls are answered locally, oversized tool results are capped at 8,000 characters, and `/effort low|medium|high|max` adjusts reasoning depth as prompt text.
- **Honest limits.** Usage is reported as zeros (the transport exposes no token counts). One thread is one lane: run one harness at a time, because concurrent clients can cross replies. First-token latency is seconds, because every turn is a real chat turn on your Muse plan.

More detail: [docs/how-it-works.md](docs/how-it-works.md).

## Install

Prefer to delegate? [SETUP-PROMPT.md](SETUP-PROMPT.md) is a copy-paste prompt that lets your own Muse agent run this whole setup for you, with the same steps and the credential guardrails spelled out.

### Prerequisites

- **A Muse account** with access to a personal agent at [muse.ai](https://muse.ai). The bridge talks to *your* agent, on *your* plan.
- **Python 3.10 or newer** (the bridge is standard-library-only Python; developed and tested on Python 3.14).
- **muse-cli, pinned to the tested version 0.3.14.** Newer muse-cli versions may work, but 0.3.14 is the version this bridge was tested against. Install it with one of:
  ```bash
  uv tool install muse-cli==0.3.14
  # or
  pipx install muse-cli==0.3.14
  ```
- **One harness**: [OpenCode](https://github.com/anomalyco/opencode), [Goose](https://github.com/aaif-goose/goose), [Pi](https://github.com/earendil-works/pi), or [Aider](https://github.com/Aider-AI/aider), installed by its own instructions.
- macOS is the tested platform. The shim itself is portable Python; the launchers are POSIX shell scripts.

### Step 1: Install muse-cli

```bash
uv tool install muse-cli==0.3.14   # or: pipx install muse-cli==0.3.14
muse-cli --version
```

### Step 2: Authenticate muse-cli (browser login + cookie export)

1. Log in at [muse.ai](https://muse.ai) in your browser (Chrome or another Chromium browser on macOS).
2. Export that login for muse-cli:
   ```bash
   muse-cli auth export
   ```
   On macOS this reads the muse.ai cookies out of your browser's cookie database; approve the Keychain prompt if one appears. On other platforms, follow the instructions `muse-cli auth export` prints.

> **Warning: the cookie file is a full account login.** muse-cli stores it at `~/.config/muse-cli/cookies.txt`. Anyone with that file can act as you in Muse. Keep its permissions at `600` (`chmod 600 ~/.config/muse-cli/cookies.txt`), never share it, never paste it anywhere, and never commit it to any repository. This repo's `.gitignore` already excludes `cookies.txt`.

Shortcut: after installing this bridge (Step 4), `muse-cli-bridge auth` runs the install check, `muse-cli auth export`, and `muse-cli status` for you, with the same warning up front.

### Step 3: Verify muse-cli works on its own

```bash
muse-cli status
muse-cli send "Reply with exactly OK" --wait 300
```

Expected: `muse-cli status` reports your agent, and the send returns a reply containing `OK`. Do not continue until this works; every later step depends on this transport.

### Step 4: Install muse-cli-bridge

```bash
git clone https://github.com/RyanShook/muse-cli-bridge.git
cd muse-cli-bridge
./install.sh
```

`install.sh` copies the bridge code to `~/.local/share/muse-cli-bridge` and the launchers (`muse-cli-bridge`, `muse-shim`, `opencode-muse`, `goose-muse`, `pi-muse`, `aider-muse`) to `~/.local/bin`. Make sure `~/.local/bin` is on your `PATH`.

### Step 5: Start the bridge (the shim)

```bash
muse-shim --port 8787
# equivalent: python3 harness/muse_shim.py --port 8787   (from a checkout)
```

The shim binds **127.0.0.1 only** and serves the model **`muse-personal`**. Confirm it is listening:

```bash
curl http://127.0.0.1:8787/v1/models
```

Expected: a JSON model list containing `"id": "muse-personal"`. You can also leave the shim stopped: every launcher below auto-starts it if it is not already answering.

### Step 6: Set up your harness

#### 6.1 OpenCode

```bash
opencode-muse                      # interactive TUI
opencode-muse run "list the files in this project and summarise the README"
```

No manual config is needed: the launcher writes an isolated config (XDG home under `~/.local/share/muse-opencode`) declaring an OpenAI-compatible provider with `baseURL` `http://127.0.0.1:8787/v1`, model `muse-personal`, and a dummy key in `MUSE_SHIM_API_KEY`. To configure OpenCode by hand instead, see [docs/opencode.md](docs/opencode.md).

#### 6.2 Goose

```bash
goose-muse
```

The launcher sets `GOOSE_PROVIDER=openai`, `GOOSE_MODEL=muse-personal`, `OPENAI_HOST=http://127.0.0.1:8787`, `OPENAI_BASE_PATH=v1/chat/completions`, and `OPENAI_API_KEY=dummy`. Manual equivalent and details: [docs/goose.md](docs/goose.md).

#### 6.3 Pi

```bash
pi-muse                            # interactive
pi-muse -p "explain this repository"   # one-shot print mode
```

The launcher writes an isolated `models.json` (agent dir under `~/.local/share/muse-pi/agent`) with provider `muse-shim`, `api: openai-completions`, `baseUrl: http://127.0.0.1:8787/v1`, dummy key, and model `muse-personal`. Details: [docs/pi.md](docs/pi.md).

#### 6.4 Aider

```bash
cd your-project
aider-muse path/to/file1.py path/to/file2.py
aider-muse --chat-mode ask path/to/file.py   # read-only Q&A over added files
```

The launcher exports `OPENAI_API_BASE=http://127.0.0.1:8787/v1` and `OPENAI_API_KEY=dummy` and runs `aider --model openai/muse-personal --no-auto-commits --no-analytics --no-show-model-warnings`. Details and Aider's limits as a pair editor: [docs/aider.md](docs/aider.md).

### Step 7: Verify your harness

In whichever harness you set up:

1. **Plain reply test.** Send: `Reply with exactly HELLO` — expected result: the reply is exactly `HELLO` (harness banners around it are fine).
2. **Tool-call test.** In a scratch directory, create a file `notes.txt` containing the word `BRIDGE-TEST-1234`, then ask: `Find the file in this project that contains BRIDGE-TEST-1234 and tell me its name and contents.` Expected result: the harness makes a real tool call (shell, grep, or file read), and the agent answers with `notes.txt` and its contents. Aider exception: add the file to the chat first (`aider-muse notes.txt`) and ask the same question in ask mode; Aider has no autonomous search.

If the plain test passes but the tool test fails, see Troubleshooting.

### Step 8: Stop, restart, and know where things live

- **Stop the bridge:** if it runs in the foreground, Ctrl-C. If a launcher started it in the background: `pkill -f muse_shim.py`.
- **Restart:** run `muse-shim` again, or just run any launcher; it restarts the bridge if nothing answers on port 8787.
- **State and config locations:**

| What | Where |
|---|---|
| Bridge code (installed) | `~/.local/share/muse-cli-bridge/` (override with `MUSE_BRIDGE_HOME`) |
| Launchers | `~/.local/bin/` |
| Bridge state: shared thread id, effort level, shim log | `~/.local/state/muse-cli-bridge/` |
| muse-cli login cookie and config (muse-cli's own, **secret**) | `~/.config/muse-cli/` |

## Quick start

Already have muse-cli installed and authenticated? Then:

```bash
git clone https://github.com/RyanShook/muse-cli-bridge.git
cd muse-cli-bridge && ./install.sh
opencode-muse    # or: goose-muse / pi-muse / aider-muse
```

The launcher starts the bridge on `http://127.0.0.1:8787`, and your harness is now connected to your personal Muse agent (endpoint model name: `muse-personal`), which can use the harness's tools on your computer.

## Configuration

| Setting | Default | Meaning |
|---|---|---|
| `--port` / `MUSE_SHIM_PORT` | `8787` | Port the shim listens on |
| `--host` | `127.0.0.1` | Bind host. Keep it localhost; the shim has no auth of its own |
| `--wait` | `300` | Seconds to wait for each Muse reply |
| `MUSE_BRIDGE_HOME` | `~/.local/share/muse-cli-bridge` | Where the installed bridge code lives |
| `MUSE_STREAM_CMD` | auto-detected | Override for the streaming helper command (used by tests) |
| `MUSE_SHIM_LOCAL_TITLE` | `1` | Set to `0` to stop answering harness session-title calls locally |
| API key in harness config | `dummy` | The shim ignores the key; harnesses require a non-empty value |

## Streaming

`stream: true` is real streaming, not a fake chunked reply. The turn runs through `harness/muse_stream.py`, which subscribes to the gateway's delta events for the thread (via the muse_cli package used as a library) and forwards each text chunk as its own SSE chunk as it arrives. A reply that turns out to be a tool call is never streamed as text: it is buffered and delivered atomically as a standard `tool_calls` completion. If the delta stream stalls, the helper falls back to polling chat history. Details: [docs/streaming.md](docs/streaming.md).

## Tool calls

The Muse agent has no native function-calling channel through muse-cli, so the bridge uses a prompt protocol: the shim sends the harness's tool list as a compact summary and instructs the agent to reply with exactly one fenced `muse-tool` JSON block to call a tool. The shim converts that block into an OpenAI `tool_calls` response, the harness executes the tool locally, and its result is rendered back into the conversation (capped at 8,000 characters per result). One tool call per reply. If the agent emits a malformed block, the shim passes it through as plain text rather than inventing a call.

## FAQ

### What is muse-cli-bridge?

An unofficial, open-source bridge that connects your personal Muse agent from muse.ai to terminal coding harnesses (OpenCode, Goose, Pi, Aider) through muse-cli. It runs a localhost OpenAI-compatible shim (model `muse-personal`) so your agent, with its memory and context, can work in your CLI and use the harness's tools on your computer. See [What is muse-cli-bridge?](#what-is-muse-cli-bridge) at the top of this page.

### Is there a Muse CLI?

There is no official Muse CLI from Meta. There are two unofficial community tools: [muse-cli](https://github.com/nikships/muse-cli), a command-line client for a personal muse.ai agent, and this project, muse-cli-bridge, which builds on muse-cli to make Muse usable inside other tools. Muse Code is a different Meta product and is not this agent.

### Can I use Muse in my terminal?

Yes, that is exactly what this bridge is for. Run one of the tested terminal harnesses (OpenCode, Goose, Pi, Aider) through the launchers. Setup takes the eight steps under Install above.

### Can I use my Muse assistant in the terminal?

Yes. That is the point of this project: your personal Muse agent, your Muse assistant from muse.ai, working in your CLI instead of only in the web app and the Muse apps. You use it through a terminal harness such as OpenCode or Goose, and it can use that harness's tools on your own computer while it works.

### What do I need to use it?

Four things: a Muse account with a personal agent at muse.ai; muse-cli (pinned to the tested version 0.3.14) authenticated with your own Muse login; Python 3.10 or newer; and one harness (OpenCode, Goose, Pi, or Aider) installed by its own instructions. macOS is the tested platform. Full steps: [Install](#install).

### How do I install it?

Follow the eight steps under [Install](#install): install muse-cli, authenticate it with your own muse.ai login, verify it answers on its own, clone this repo and run `./install.sh`, start the shim with `muse-shim`, and launch your harness (for example `opencode-muse`). In a hurry, the [Quick start](#quick-start) condenses it to three commands once muse-cli is authenticated. Or let your agent do it: see the next question.

### Can my own Muse agent set it up for me?

Yes: give it [SETUP-PROMPT.md](SETUP-PROMPT.md). That file is a copy-paste prompt for your own Muse agent containing the same install and configuration steps as this README, the harness options (OpenCode default, then Pi, then Goose, Aider as a pair editor), the verification tests, and the credential guardrails: the muse.ai login is your step, and no agent should ever ask you to paste a password or cookie into a chat.

### Does Muse keep its memory and context in the CLI?

Yes, in the way that matters: your turns go to your actual personal Muse agent, in a real, persistent Muse thread, so the agent brings the same memory and personal context it brings to your Muse chats, plus whatever your local session sends it. The bridge does not download or copy the agent's server-side context into the CLI; the context stays with the agent, and the CLI comes to it.

### Can my Muse agent use my computer, run commands, and edit files?

Yes, through the harness. The harness runs on your own machine and offers the agent its local tools: shell commands, file read, write and edit, search, and process and system info. The agent asks for a tool, the harness runs it locally and returns the result, and the loop continues until the task is done. Access is under your control: each harness applies its own tool-approval settings, so you decide which local calls need your approval. This is local tool access on your computer, not Meta's official computer-use product.

### Is this just an API wrapper, a pipe to a model?

No. A pipe to a model gives you a stateless endpoint that knows nothing about you. This bridge connects a harness to an agent: your personal Muse agent, with its memory and context, replying in a real Muse thread, and able to act on your computer through the harness's tools. The OpenAI-compatible API shape is only how the harness and the bridge talk to each other; what is on the other end is your agent, not a raw model.

### How is it different from Muse?

Muse is Meta's own terminal product for its separate coding system; it does not reach your personal muse.ai agent. muse-cli-bridge is an unofficial community bridge whose whole point is the opposite: it brings your actual personal Muse agent, with its memory and context, into third-party harnesses such as OpenCode, Goose, Pi, and Aider. See also [Alternatives and comparison](#alternatives-and-comparison).

### Do I need Tailscale or a VPN?

No. Everything runs on your own computer: the harness, the shim (localhost only, port 8787), and muse-cli. The only network connection is muse-cli signing in to muse.ai, the same as using Muse in a browser. No Tailscale, no VPN, no extra server, and no port forwarding are involved in using the bridge.

### Does Muse have an API?

Muse does not offer a public, official model API for your personal agent. This bridge exposes a local, OpenAI-compatible API surface (`http://127.0.0.1:8787/v1`) in front of your own agent by building on muse-cli's unofficial, reverse-engineered access to muse.ai's internal gateway. It only works with your own logged-in agent.

### Is it official?

No. muse-cli-bridge is an unofficial community project. It is not an official Muse API or CLI, and it is not affiliated with, endorsed by, or supported by Meta.

### Is this affiliated with Meta?

No. Unofficial community project. Not affiliated with, endorsed by, or supported by Meta. Muse is a product of Meta; this bridge is an independent open-source tool built on the unofficial muse-cli client.

### Is muse-cli-bridge an official Muse API or CLI?

No. It is not official, and it depends on unofficial, reverse-engineered, unversioned interfaces that may break without notice. If Meta ships an official API or CLI for personal Muse agents, prefer it.

### What can I use muse-cli-bridge with? Which harnesses and editors work with it?

Tested harnesses: OpenCode, Pi, Goose, and Aider. Should work, not tested here: any other harness, client, or code editor that accepts a custom OpenAI-compatible base URL and model name, pointed at `http://127.0.0.1:8787/v1` with model `muse-personal`; that is also how you use the bridge from a favorite code editor rather than a terminal. Gemini CLI is the exception: it has no OpenAI-endpoint setting and only worked through a separate extra bridge in trials.

### Why is it slower than a normal model API?

Because it is not a normal model API. Every request is a real message to your personal Muse agent in a real chat, with the agent's full context. Expect seconds to first token and chat-like total latency. Run one harness at a time: the shared thread is a single lane.

### Does it cost anything extra?

The bridge and muse-cli are free and open source. Turns run on your existing Muse plan, through your own login. The bridge reports token usage as zeros because the transport exposes no counts.

### What happens if the internal muse.ai interfaces change?

The bridge, or muse-cli under it, may break until the community updates the reverse-engineered protocol handling. That risk is inherent to an unofficial bridge; pin versions (muse-cli 0.3.14 is the tested pin) and watch both projects for updates.

## Troubleshooting

| Symptom | Likely step | Fix |
|---|---|---|
| `auth error: no cookies` or replies stop after working before | Step 2 | Your muse.ai login cookie expired. Log in at muse.ai in your browser again, then re-run `muse-cli auth export` (or `muse-cli-bridge auth`). Confirm `chmod 600 ~/.config/muse-cli/cookies.txt`. |
| `muse-cli is not installed on this machine` from the shim | Step 1 | Install the pinned transport: `uv tool install muse-cli==0.3.14`, then authenticate (Step 2). |
| Bridge not listening; `curl http://127.0.0.1:8787/v1/models` fails | Step 5 | Start it with `muse-shim` in a terminal and read its output. If it exits with "address already in use", something else owns port 8787: stop that process, or start the shim with `--port 8788` and point your harness at the new port. |
| Harness cannot find the model / provider errors | Step 6 | The model id must be exactly `muse-personal` and the base URL exactly `http://127.0.0.1:8787/v1`. Using a launcher avoids hand-typed config. A dummy API key must be present and non-empty. |
| Plain replies work but tool calls never arrive | Step 7 | Use one harness at a time (the thread is a single lane). Make sure you did not set a custom system prompt in the harness that overrides the bridge protocol. Restart the shim so the tool protocol is re-primed for your tool set. |
| Weird replies, title text instead of answers, or crossed answers | Steps 5-7 | Two clients were used at once, or an old shim is still running. Stop everything (`pkill -f muse_shim.py`), start one shim, use one harness. |
| The Muse thread/session disappeared or was deleted | Step 8 | Nothing to fix: on the next send the bridge detects the missing thread, creates exactly one new one, re-sends the context packet, and continues. The new id is saved in `~/.local/state/muse-cli-bridge/thread.json`. |
| Replies time out | Step 3 | Long agent replies can exceed the wait. Raise it: `muse-shim --wait 600`. First verify `muse-cli send "Reply with exactly OK" --wait 300` works on its own. |
| Streaming stalls but non-streaming works | Streaming | The streaming helper needs the muse_cli package's Python (found via the muse-cli install). Reinstall muse-cli with `uv tool install --force muse-cli==0.3.14`; the shim falls back to history polling when it can. |

## Alternatives and comparison

| Option | What it is | When it fits better |
|---|---|---|
| muse.ai web app / Muse apps | The official way to talk to your personal Muse agent | You just want to chat with your agent, no terminal or tools needed |
| muse-cli alone | Terminal client for your Muse agent: chat, side chats, feed, goals from the command line | You want Muse in a terminal but do not need a coding harness around it |
| muse-cli-bridge (this project) | muse-cli plus an OpenAI-compatible bridge and harness launchers | You want your actual personal Muse agent, with its memory and context, working in OpenCode, Goose, Pi, or Aider, with tools on your own computer |
| A conventional LLM API (OpenAI, Anthropic, etc.) in the harness directly | Official, versioned, fast model APIs with native tool calling | You want speed, SLAs, and native function calling, and do not need your personal Muse agent specifically |
| Muse Code | Meta's separate terminal product | You want Meta's coding product; note it does not reach your personal muse.ai agent |

## Credits

Built on [muse-cli](https://github.com/nikships/muse-cli) by nikships (MIT). Connects to Muse, a product of Meta, without affiliation or endorsement. Works with [OpenCode](https://github.com/anomalyco/opencode), [Goose](https://github.com/aaif-goose/goose), [Pi](https://github.com/earendil-works/pi), and [Aider](https://github.com/Aider-AI/aider), each its own independent project. Full attribution: [CREDITS.md](CREDITS.md) and [NOTICE](NOTICE).

## License

MIT, Copyright (c) 2026 RyanShook. See [LICENSE](LICENSE).
