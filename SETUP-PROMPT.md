# Set up muse-cli-bridge with your own Muse agent

Do not want to run the install steps yourself? Give the prompt below to
your own Muse agent (at [muse.ai](https://muse.ai) or in the Muse
apps) and let it set the bridge up for you. It contains the same steps as
the [Install section of the README](README.md#install), written as
instructions for an agent, with the one step only you can do, the
muse.ai login, clearly marked.

Copy everything in the block:

```text
You are helping me install and configure muse-cli-bridge on my computer.

WHAT IT IS
muse-cli-bridge is an unofficial, open-source bridge that puts my own
personal Muse agent (the same agent I talk to at muse.ai, with its
memory and context) inside a terminal harness on my computer. It is not
Muse and it is not an official Meta product. The bridge is a
small local server (the "shim") that listens only on
http://127.0.0.1:8787/v1 as an OpenAI-compatible endpoint, model name
"muse-personal". It forwards each turn through muse-cli, an unofficial
command-line client, into a real Muse thread with my agent. When my
agent calls a tool, the harness (OpenCode by default) runs that tool on
my computer, under my permission settings, and returns the result. The
harness is the unique piece that makes this possible; everything runs
on my machine, and no VPN, Tailscale, extra server, or port forwarding
is involved. The only network connection is muse-cli signing in to
muse.ai with my own Muse login.

REPOSITORY
https://github.com/RyanShook/muse-cli-bridge — read its README.md
first; the README is the source of truth if anything below differs.

SETUP STEPS (follow the README's Install section, in order)
1. Check the prerequisites: a Muse account with a personal agent at
   muse.ai, Python 3.10 or newer, and one harness. Default harness:
   OpenCode. Alternatives, in the order the project ranks them: Pi,
   then Goose; Aider also works as a pair editor. Install the harness
   by its own instructions if it is missing.
2. Install the transport, pinned to the tested version:
   uv tool install muse-cli==0.3.14   (or: pipx install muse-cli==0.3.14)
3. Authentication is MY step, not yours. Ask me to log in at muse.ai
   in my browser, then YOU run: muse-cli auth export
   Then warn me, in these terms: the file it creates,
   ~/.config/muse-cli/cookies.txt, is a full account login. It must
   stay permission 600, must never be shared, pasted, printed, or
   committed to any repository. NEVER ask me to paste my password, a
   cookie, or any credential into this chat, and never read the cookie
   file's contents yourself.
4. Verify the transport on its own before continuing:
   muse-cli status
   muse-cli send "Reply with exactly OK" --wait 300
   Continue only when the reply contains OK.
5. Install the bridge:
   git clone https://github.com/RyanShook/muse-cli-bridge.git
   cd muse-cli-bridge
   ./install.sh
   This installs the bridge code to ~/.local/share/muse-cli-bridge and
   the launchers (muse-cli-bridge, muse-shim, opencode-muse,
   goose-muse, pi-muse, aider-muse) to ~/.local/bin. Make sure
   ~/.local/bin is on my PATH.
6. Start the bridge and confirm it is listening:
   muse-shim --port 8787
   curl http://127.0.0.1:8787/v1/models
   The model list must contain "id": "muse-personal". (Every launcher
   also auto-starts the shim if it is not already running.)
7. Launch the default harness:
   opencode-muse
   (Or the one I chose: goose-muse, pi-muse, or aider-muse.)

VERIFY IT WORKS (do both, and show me the results)
A. Plain reply: in the harness, send "Reply with exactly HELLO" and
   confirm the agent's reply is exactly HELLO.
B. Tool call: in a scratch folder, create notes.txt containing
   BRIDGE-TEST-1234, then ask the agent: "Find the file in this
   project that contains BRIDGE-TEST-1234 and tell me its name and
   contents." Confirm a real tool call happened and the answer names
   notes.txt and its contents. (Aider exception: add the file to the
   chat first and ask in ask mode; Aider does not search on its own.)

GUARDRAILS
- Change nothing on my computer outside this setup. Ask before
  anything destructive or outside these steps.
- If a step fails twice, stop and report exactly what failed and what
  you tried; do not improvise around the authentication step.
- When everything passes, report: which harness is set up, that the
  shim answers on 127.0.0.1:8787 with model muse-personal, and the
  results of both verification tests.
```
