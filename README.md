# Bullpen

A window that shows every AI coding session running on your computer, from Claude Code and from GitHub
Copilot CLI, side by side. You can watch them, reply to them, answer their questions and permission
prompts, queue messages for when they're free, and start new ones. It also shows each session's changed
files, subagents, usage, and any Android emulator or browser a session is testing with.

It was called Claude Sessions until it learned to watch Copilot too. Its program files, release downloads and
repository keep the old names (`claude-monitor`, `claude-sessions-windows-<version>`) for now, so that copies
already installed can keep updating themselves.

It's a Python app (`claude-monitor`, with local model sessions in `bullpen_local.py` and MCP servers, skills and
extensions in `bullpen_tools.py`; the Linux release is all three in one file) that serves its page on `127.0.0.1` and opens it in a Chromium-family browser's app window.
It can also run [sessions with a model on your own computer](#local-model-sessions), which need no other
AI program or account.

## Install

### Linux

Needs Python 3.10 or newer and Chromium, Chrome or Brave. Claude Code sessions also need Claude Code (`claude`)
and `tmux`.

```sh
curl -fLo ~/.local/bin/claude-monitor https://github.com/MatthewGriffin/claude-sessions/releases/latest/download/claude-monitor
chmod +x ~/.local/bin/claude-monitor
claude-monitor --setup
```

`--setup` adds the app's hooks to `~/.claude/settings.json` (backing it up first), adds a status line if
you don't have one, and puts **Bullpen** in your applications menu.

**Live view:** what a session is testing shows beside its chat while it runs: an Android emulator, a browser with a
debugging port, a printer camera, and on Windows any window opened by a program the session started (a browser,
a game, your own app). Only those windows are ever captured, not the rest of your screen, and consoles are left
out. A minimised window can't be shown. On Windows, a program is linked to its session only while the processes
that started it are still running. Emulators and app windows aren't covered everywhere yet: emulators are found
on Linux only, and app windows on Windows only.

Sessions can see the previews shown beside their chat (an emulator, a browser, a 3D printer camera):
`claude-monitor --preview` saves a current picture of each and prints where, and a hook tells Claude
about it the first time a preview is linked to its session.

### Windows

Needs Microsoft Edge, Chrome or Brave. Claude Code sessions also need Claude Code's native install (`claude.exe`).

Download `claude-sessions-windows-<version>.exe` from the [latest release](https://github.com/MatthewGriffin/claude-sessions/releases/latest)
and open it. It runs from where it is, adds **Bullpen** to the Start menu, sets up Claude Code's
hooks and opens. A few seconds later it moves to the faster one-folder build of the same version
(`claude-sessions-windows-<version>.zip` in the release), which starts in about 0.2 s instead of a
second or more. That matters because Claude Code starts the program for every hook and status line.

**Update** unpacks the new version's folder beside it (or in `C:\installers`, if that folder exists, for
workplaces that only allow programs from there) and runs it. The new version points the Start menu and Claude Code's
hooks at itself, and deletes earlier versions once no session started before the update is still running.

Windows has no tmux, so sessions started from the app run in a small background session host
(the same program, with `--session-host`), which keeps them going while the app restarts or updates.
It exits on its own once it has no sessions left. On Windows, **Open in terminal** ends the copy in
the app and resumes the session by id in a console window. Desktop notifications aren't built yet.

**Notification area icon:** on Windows the app keeps an icon beside the clock. Click it to open the window (or
bring the open one forward); right-click for **Open** and **Quit**. Its tooltip says how many sessions are live
and how many need you. Closing the window doesn't end the app: it carries on in the background, delivering
queued messages, until you choose **Quit**. That is also the way to be sure an update has taken effect: Quit,
then open it again. If there is no notification area, the window is the app, as before.

**Terminal to app:** `--setup` adds a `/to-app` skill. Typed in a terminal session, it runs
`claude-monitor --adopt`, which waits for the turn to end, closes the terminal copy and resumes the
same session inside the app.

## GitHub Copilot CLI sessions

Running `copilot` sessions are listed beside Claude's, each marked with a **Claude** or **Copilot** badge
(and a coloured edge on its card) so you can tell them apart at a glance, in the list and in the session
view. They are read from the files Copilot keeps in `~/.copilot` (or `$COPILOT_HOME`), so nothing needs
installing: you see what each one is doing, when it is waiting for a permission, a question or a plan review,
its model, context and mode, the conversation, the files it changed, its subagents, and any command it left
running in the background. `copilot` must be on your PATH to start or resume sessions from the app. Copilot's
log format and screen are internal, so fields may go blank after an update.

**Usage** is shown in the session you have open, not in the bar at the top: a Claude session shows the
account's 5-hour and 7-day limits, and a Copilot session shows what it has used itself (AI credits, requests,
tokens and lines changed), since Copilot doesn't report account limits to other programs.

**Started from the app** (**New session**, then **GitHub Copilot CLI**: ask first, plan first, allow everything,
or autopilot, with a model of your choice), a Copilot session can be driven like Claude's:

- Reply (with pictures and documents, which Copilot attaches), queue messages, interrupt, **Send now**, rename, and end it.
  The first message is checked against Copilot's own log and typed again if it didn't arrive.
- Approve or deny a permission, review a plan, and answer its questions (including with text of your own).
  Switch on **Allow all** or **Autopilot**.
- The reply box offers Copilot's own commands and the skills it can run. `/ask` works as `/btw` does for Claude.
  The panels other commands open (`/model`, `/permissions`, `/session`, `/tasks`, `/rewind`, `/limits`, `/help`)
  are shown live with a button for each key their hint line offers, and what one showed is kept under Commands
  once it closes. Nothing is typed into the session while a panel is open; messages wait instead.
- **Fresh start** saves progress to the project's notes, clears the chat with `/clear`, and carries on from the
  notes. The session keeps its name and its queue across the new id.
- The **Context** tab shows how full its window is, and **Check now** types `/context` into the session to show
  what fills it.

**Earlier sessions** appear under Previous sessions and can be resumed (Copilot brings back the conversation,
model and permissions). Forgetting one only hides it from the list, and **Clear older than…** does the same
for all those last seen more than 1 day, 3 days, 1 week or 2 weeks ago.

**Started in your own terminal**, a session is shown read-only. If it was started by the Copilot CLI and is
idle, **Move into app** ends the copy in its terminal and carries on with the same session in the app, as
`/to-app` does for Claude Code. Sessions of the Copilot app or an editor are never ended from here.

Not done for Copilot: the **started by** links between sessions (Claude's don't work on Windows either, and
Copilot sets nothing for them to read), and the guard that stops a session launching an emulator without
`-no-window`, which is a Claude Code hook.

## Local model sessions

**New session**, then **Local model**, runs a model on your own computer, with Bullpen itself as the coding agent.
No other AI program, account or subscription is involved. Nothing you or the model write is sent anywhere, except
by web pages, commands, MCP servers and extensions you allow.

**Permissions** are chosen when you start the session, as for Claude Code and Copilot. It can always list, search
and read the files in the folder you choose.

**Outside that folder, and on the web,** it asks first, in every level but Allow everything: once for each folder
(with the folders inside it) and once for each website, remembered for the rest of the session. An allowed folder
then follows the same rules as the project folder. In Auto, an address in your own message opens without asking.
Once a site is allowed, the model can open any address on it, so what it sends in an address goes to that site.
Web pages are read as text, without signing in: for a private repository it has to use `git` or `gh`. It can never
use Bullpen's own records or Claude's sign-in, or change Claude's settings, through its file tools.

| Permissions | Changing files | Running commands | `/permissions` |
|---|---|---|---|
| **Auto** (default) | asks, unless your message asked for it | asks, unless your message asked for it | `auto` |
| **Ask me first** | asks | asks | `ask` |
| **Accept edits** | without asking | asks | `accept-edits` |
| **Plan only** | never | never | `plan` |
| **Allow everything** | without asking | without asking | `allow-all` |

A question shows the change or the command, with **Allow**, **Deny** and **Allow all**.

In **Auto**, it doesn't ask for what your message plainly asked for: a file you named by its path in a request to
make or change it, or a command you wrote out (in backticks, on its own line or straight after "run"). It still
asks if the message holds anything back ("don't", "but", "leave", "before"...), and always for hidden files.
Listing the folder (`dir`, `ls`) never asks.

**llama.cpp settings** are in the New session window under Local model, or `/llama` in a session: context size,
layers on the graphics card (`-ngl`), mixture-of-experts layers kept in main memory (`--n-cpu-moe`), threads (`-t`)
and how long a model stays loaded. Empty or `auto` leaves it to llama.cpp. They apply to every local model, from
the next time one loads.

**Commands** change a running session. Type `/` in the reply box for the list: `/permissions`, `/plan`,
`/allow-all`, `/model`, `/rename`, `/compact`, `/clear` and `/help`. Permissions can be changed while it's working;
the model, `/compact` and `/clear` wait until it's idle.

- Its file tools can't leave the folders you've allowed, including through links that point out of them, or change
  anything in `.git`.
- **A command you allow is not confined:** it runs as you, and can do anything you can, including using the network.
  Read it before allowing it. It's stopped after 10 minutes, or when you press **Interrupt**.
- Files it changes are listed in the **Files** tab. Windows opened by its commands show in the live view.
- **Plain text files** can be attached (up to 20,000 characters a message). Pictures, PDFs and Office documents
  can't. Attached text never approves anything.
- A message sent while it's busy **waits its turn**, and can be removed until then.

- **The model** is a `.gguf` file you already have. Bullpen lists those in LM Studio's download folders, in
  `~/.claude/monitor/local/models`, and in any folders listed as `model_folders` in
  `~/.claude/monitor/local/settings.json`; or type a file's path. It must be a chat model that can use tools.
  If none is found, the New session window can download Qwen3.5-4B (2.4 GB) from Hugging Face and check it.
- **llama.cpp** runs it. The first time, **Download llama.cpp** fetches a fixed version from its GitHub releases
  and checks each file against a known checksum: the CUDA build on Windows with an NVIDIA GPU (about 0.7 GB),
  otherwise the Vulkan build (about 40 MB). Only the computer running Bullpen can start that download. To use
  your own, set `llama_server` in `settings.json` to its path.
- **Memory:** sessions share one loaded model, one at a time. Bullpen checks there's enough free memory before
  loading it, and unloads it 5 minutes after the last request finishes (including while a session waits for your
  approval), so a message after that loads it again. `keep_loaded_seconds` in `settings.json` changes how long. The server listens on `127.0.0.1` only, with a new key
  each time.
- **In a session** you can reply, watch the reply being written, **Interrupt** it, rename the session and end it.
  Sessions keep going while the app restarts or updates. Ended ones are under Previous sessions, with their
  conversation, until you forget them.
- **Length:** a model is loaded with room for 16,000 tokens (`context` in `settings.json` changes it). Reading
  files fills that quickly. When it gets long, the model
  writes notes on it and carries on from those, which can lose detail.
- Small models make mistakes. Check what one tells you.

## Tools, MCP servers, skills and extensions

**Tools** in the New session window, and in a session's header, switches tools on or off for that session: built-in
tools, MCP servers (and, for Bullpen's own, each of their tools), skills and Copilot extensions. What you start a
session with is offered again next time, except for a project's own skills and extensions.

**Edit MCP servers…** there keeps one list that Claude Code, Copilot and local models are all given, in the same
JSON as Claude Code's and Copilot's own, and can copy theirs in. It's kept in `~/.claude/monitor/mcp.json`, and
can only be edited on the computer running Bullpen. `${NAME}` takes an environment variable.

| | Claude Code | Copilot | Local model |
|---|---|---|---|
| **Starts with** | everything on | everything on | only its built-in tools |
| **Changing a running session** | restarts it and carries on (when idle) | the same | from its next message |
| **Skills** | each one | all or none | each one |
| **Copilot extensions** | not available | each tool | each tool |

For a **local model**, each tool takes up part of a small context, so switch on only what the job needs.

- **Skills** are read from the project's `.claude/skills`, `.github/skills` and `.agents/skills`, then yours in
  `~/.claude`, `~/.copilot` and `~/.agents`. The model is told each one's description and reads the rest when it
  uses it. `/skill-name` in the reply box sends a skill's instructions with your message, whether or not it's on.
  Skills that come with plugins aren't read.
- **MCP servers:** only Bullpen's list, run by a command or reached by "streamable HTTP" (not the older "sse").
- **Signing in:** for a server that needs it, **Sign in** beside it under Tools opens your browser. Bullpen keeps
  the token in `~/.claude/monitor/mcp-tokens.json`, renews it, and sends it only to that server; the model isn't
  shown it. A sign-in service that only takes registered programs needs
  `"oauth": {"clientId": "…", "callbackPort": 12345}` on the server. Claude Code and Copilot sign in themselves.
- **Copilot extensions** need Node.js, not Copilot. Their tools work; hooks, slash commands and canvases don't.
- **What tools return:** files, such as attachments, are saved in a temporary folder the model can read, with a
  text copy of Word, Excel and PowerPoint ones. It can't see pictures or read PDFs. A long answer is saved whole,
  and the model reads on through it.
- **Asking:** every MCP or extension tool is asked about first, unless the session allows everything or the
  extension marks the tool as needing no permission. Plan only offers just those marked tools.

## 3D printer cameras

An Anycubic printer's built-in camera (tested on a Kobra X) can show beside sessions doing 3D printing
work. Turn on LAN mode in the printer's network settings, then add it under **Devices**, by its IP
address or with **Find on my network**. The camera is only on while you're watching it, and needs
`ffmpeg`. If it isn't installed, on Windows the camera's tile has a **Download ffmpeg** button, which fetches
version 9.1 (about 120 MB) from [gyan.dev's releases](https://github.com/GyanD/codexffmpeg/releases) and checks
it against a known checksum; only the computer running Bullpen can start it. On Linux, install it with your
package manager. A session gets the camera when its commands or files involve slicing or printing
(`.gcode`, `.3mf`, `.stl`, slicers, the printer's address), when you mention 3D printing to it, or
when its name is about printing.

## Updates

When a newer release is out, an **Update to x.y.z** button appears at the top of the app. It downloads
the right version for your computer, checks it against the release's `SHA256SUMS`, replaces the app
and restarts it. Your sessions keep running. Copies not made by a release (version `dev`) never update
themselves.

## Other ways to run it

```text
claude-monitor                     terminal view (Linux)
claude-monitor --web [--port N]    browser view in your normal browser
claude-monitor --app               its own window
claude-monitor --once              print one snapshot
claude-monitor --version
```

## Development

```sh
python3 -m unittest discover -s tests -v
```

The tests start real terminals (tmux on Linux, the session host on Windows) running a stand-in
program (`tests/echo.js`, needs Node), and install updates from a stand-in for GitHub. They use their
own config folder, tmux socket and port, so they don't touch your sessions.

To release, push a tag such as `v1.2.3`. The **Build** workflow tests on Linux and Windows, writes the
version into the app, builds the Windows program with PyInstaller and publishes the release.

## Licence

MIT. See [LICENSE](LICENSE).
