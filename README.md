# Bullpen

A window that shows every AI coding session running on your computer, from Claude Code and from GitHub
Copilot CLI, side by side. You can watch them, reply to them, answer their questions and permission
prompts, queue messages for when they're free, and start new ones. It also shows each session's changed
files, subagents, usage, and any Android emulator or browser a session is testing with.

It was called Claude Sessions until it learned to watch Copilot too. Its program files, release downloads and
repository keep the old names (`claude-monitor`, `claude-sessions-windows-<version>`) for now, so that copies
already installed can keep updating themselves.

It's a Python app (`claude-monitor`, with local model sessions in `bullpen_local.py` and MCP servers, skills and
extensions in `bullpen_tools.py`; the Linux release is all three in one file) that serves its page on `127.0.0.1` and opens it in a Chromium-family browser's app window, or else in your default browser.
It can also run [sessions with a model on your own computer](#local-model-sessions), which need no other
AI program or account.

## Install

### Linux

Needs Python 3.10 or newer and a web browser. With Chromium, Chrome or Brave it has a window of its own; otherwise it
opens as a tab in your default browser, and you quit from the tray icon (with no tray, it ends a few minutes after the
tab is closed). On a computer whose only graphics driver is `nouveau`, the window is started with GPU acceleration
off, as it can otherwise stop responding. Claude Code sessions also need Claude Code (`claude`)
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

Needs a web browser: Microsoft Edge (part of Windows), Chrome or Brave gives it a window of its own. Claude Code sessions also need Claude Code's native install (`claude.exe`).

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

**Tray icon:** the app keeps an icon in the tray (the notification area on Windows). Click it to open the window;
right-click for **Open**, **Restart** and **Quit**. Closing the window doesn't end the app: it carries on in the
background, delivering queued messages, until you choose **Quit**. On Linux the icon needs a desktop with a tray,
such as KDE Plasma, and PyGObject. Without a tray, the window is the app, as before.

**Terminal to app:** `--setup` adds a `/to-app` skill. Typed in a terminal session, it runs
`claude-monitor --adopt`, which waits for the turn to end, closes the terminal copy and resumes the
same session inside the app.

**Commands:** typing `/` in the reply box lists the session's commands. The list stays open once a name is typed
in full, and says what the command is set to where that's known: the model, effort, permissions and the like. Press
Enter to send what you typed.

**Questions and permission prompts:** the answers are buttons under the chat. The session's terminal is shown only
when they can't be read, or what they answer isn't on the page; **Show terminal** brings it up anyway.

## Long output is kept out of the context

A long result from a command, a search or an MCP tool would take up room in a conversation for the rest of its
life. Bullpen stores it instead and gives the model its first and last lines, the lines in between that mention
errors or warnings, and a `search_output` tool to find or read the rest. It works for all three kinds of session
and needs nothing installed. The idea comes from [context-mode](https://github.com/mksglu/context-mode); none of
its code is used. Switch it off per session with **compact_output** under **Bullpen** in the session's tools.

- **Claude Code and Copilot:** results over 10,000 characters are replaced by a hook after the tool has run, so
  commands run, and are approved, as before. Claude Code is given the hook only for sessions Bullpen starts or
  resumes. Copilot has no way to give one session a hook, so Bullpen writes `~/.copilot/hooks/bullpen-output.json`,
  which leaves sessions Bullpen doesn't know alone.
- **Local models:** command and MCP results over about 6,000 characters are stored the same way. When a session's
  context is about three quarters full, older tool results of every kind, file reads too, are cleared to a pointer
  the model can follow, keeping the latest four. As that makes the model read the whole conversation again, it is only
  done when it frees at least a third of what's in use (the chat says how much); otherwise the chat is summarised.
- **Left whole when they arrive:** files the model reads. So are Claude Code's failed commands, which its hooks can't replace, and
  commands run in another computer's folder.

What's stored is in `~/.claude/monitor/output/`, readable only by you, and is deleted after 14 days without new
output, or with a local session.

## Plugins and a code map

**Settings → Plugins** lists Anthropic's [official plugins](https://github.com/anthropics/claude-plugins-official) and
installs, switches off or removes them for Claude Code, Copilot and local models. It needs git. A plugin applies to
every session started afterwards, not to one session. A plugin's code runs as you, so only install ones you trust.

- **Claude Code and Copilot** install with their own `plugin` commands. Copilot can't read one kind of entry in the
  official list, so it's given Bullpen's copy without those, listed as `bullpen-official`.
- **Local models** get an installed plugin's skills only: not its hooks, subagents, commands or MCP servers.

The same tab can build a [graphify](https://github.com/Graphify-Labs/graphify) map of a project's code, which models
ask through its MCP server instead of reading many files. It needs [uv](https://docs.astral.sh/uv/), installs graphify
on first use, parses code on your computer only, writes `graphify-out/` in the project and keeps that out of git.
Local models have it off until you switch `graphify` on under the session's tools.

## Automatic reviews

A second model instance checks a session's work. Unless you choose otherwise it is **another session of the same
provider**: a Claude session is reviewed by Claude (Fable, else Opus, else your usual model), a Copilot session
by Copilot's default model, and a local session by its own model with a fresh view. **This is on by default, and Claude
and Copilot reviews count against your usage.**

Change it for every session under **Settings**, *Who reviews changes automatically*, or for one session at the top of
its **Reviews** tab: the same provider, Claude, Copilot, a local model, or off. In a local session `/reviewer` does the
same, and `/reviewer claude MODEL` names a model. Every automatic review is listed in the **Reviews** tab.

- **Claude and Copilot sessions** are reviewed once they finish and have changed files with their edit tools, while
  Bullpen is running. The reviewer is sent the request, the answer and the changed lines. Nothing goes back to the
  session unless you press **Send to this session**.
- **Local sessions** are checked when the model calls `ask_reviewer`, when the model is stuck (the same error again and
  again, a repeated request, going round in circles), and after it has changed files, before its answer stands. A
  problem found then goes back to the model, at most twice for a message, and five questions in all.

A local reviewer of a local session uses the model already loaded, and llama.cpp keeps the session's cached reading
while the review runs, so there is no reload. `/reviewer local NAME` can name a model shared by another computer.
The reviewer has no tools: it judges from the record. Changes made by commands, not by the file tools, don't start a
review on their own.

## GitHub Copilot CLI sessions

Running `copilot` sessions are listed beside Claude's, each marked with a **Claude** or **Copilot** badge
(and a coloured edge on its card) so you can tell them apart at a glance, in the list and in the session
view. They are read from the files Copilot keeps in `~/.copilot` (or `$COPILOT_HOME`), so nothing needs
installing: you see what each one is doing, when it is waiting for a permission, a question or a plan review,
its model, context and mode, the conversation, the files it changed, its subagents, and any command it left
running in the background. `copilot` must be on your PATH to start or resume sessions from the app. Copilot's
log format and screen are internal, so fields may go blank after an update.

**Settings** (top of the window, on this computer only): start Bullpen when you sign in (without its window; sessions
from before a restart aren't resumed by it), desktop notifications, whether Claude and Copilot are asked to give a
reason with each tool call, what **New session** starts with, llama.cpp and local tool settings, MCP servers, and model
sharing.

Changing how a loaded model is loaded (context size, layers, threads) reloads it a few seconds later.
**Reload local model** (Settings, Local models, or `/reload` in a local session) does the same on demand, such as after
replacing llama.cpp or the model file. **Unload model** (or `/unload`) frees the graphics card and memory, such as for a
game; the next message loads it again. A reply being written finishes first, and sessions wait, including other computers'. Sessions using another
computer's model don't offer it, or the settings for how that model is loaded. When a local session's conversation is
summarised to make room, its notes are only added to (`log.md` in the session's folder), and the latest steps are kept
word for word.

**Use one computer's model from another** (say, a desktop's model from a work laptop). In **New session**, with
**Local model** chosen, open **Models over your network** (**Settings**, **Model sharing**). On the computer with the model, press **Share this computer's
models**. On the other, press **Find computers sharing models** and **Connect**. A request then appears at the top of
the sharing computer's window with a 6-digit code: check it matches and press **Allow**. No key to copy. An allowed computer
connects again without asking, until you **Revoke** it in Settings. If it isn't
found (another network or a VPN), pair by its address instead.
Only the model runs on the sharing computer: the session, its files and its commands stay where you started it.
If that computer drops out part way, as while its Bullpen updates, the session waits up to five minutes for it
and asks again.
What is sent, including file contents the model reads, **isn't encrypted**, so use it only on a network you trust. Off
until you turn it on; the sharing computer must have Bullpen running, and allow port 8790 through its firewall.

**Run a session's files and commands on another computer** (say, a laptop that can reach devices the desktop can't). The
conversation and the model stay where the session is; its `read_file`, `list_files`, `search`, `write_file`, `edit_file` and
`run_command` happen on the other computer, in its copy of the project. On the laptop, **Settings**, **Model sharing**: turn on
**Let computers I allow run commands and change files on this one** (it's off until you do, and apart from sharing models).
On the desktop, press **Find computers**, then **Connect to run commands**, and on the laptop check the 6-digit code and press
**Allow**. In any local session, type `/runon NAME` (or `/runon NAME FOLDER` if the project is elsewhere there, as when
the laptop runs Windows) and from its next message it works over there. `/runon here` brings it back. It keeps the conversation
and the session's permissions, so in **Allow everything** mode its commands run on the laptop without asking, and commands
you've allowed for the session count there. Not yet for files over there: pictures, and `/undo`. Local sessions only: Claude
Code and Copilot run their own tools. Each request is signed with a secret that never crosses the network, and a stale or
copied one is refused, but what is sent, including file contents and command output, **isn't encrypted**, so use it only on a
network you trust. A command on the laptop runs as the laptop's user: only allow computers whose sessions you trust, and
**Revoke** one at any time. Pressing Stop ends the command over there too.

**Commands you allow.** At a prompt, **Always allow** lets a command such as `grep` or `git status` run without asking
for the rest of that session. A session's **Allowed commands** window lists every command you've allowed so far, with a
box for **This session** and one for **Always**: every session, in every project, from then on, whatever arguments the
command is given. A button makes all of the session's permanent. Programs that run whatever they're given, delete, or
reach other computers (`bash`, `python`, `rm`, `curl` and the like) can't be allowed either way. Commands that only
read (`cd`, `ls`, `cat`, `grep`, `git status` and others) are under **Always** from the start; untick any you'd rather
be asked about. They can read any file you can, not only the project's. For Claude and Copilot
this works in sessions started from Bullpen.

**Permission prompts are explained.** Under a prompt Bullpen shows, **What it would do** says what the action is
trying to do, in a line, and adds a warning only for something to be careful of. By default it's written by a **second, fresh
instance from the same provider**: that provider's cheapest model for Claude (Haiku) or Copilot, or the same model for
a local session. It hasn't seen the asking session's reasoning; if it can't
be had, by a local model, never by another subscription. A local session's explanation needs the model's one slot, so
its next reply may have to read the conversation again. Or choose there: **Any available** (Claude
Haiku, then GitHub Copilot, then a local model, whichever is available first), one of those first with the others as
fallbacks, **Local model only** (the command never leaves your computer or your own network), or **Off**. Claude and
Copilot use your allowance and are sent the command or change being asked about, including a local session's. It's a
guide, not a check: it can be wrong, and **Allow** and **Deny** never wait for it.

**A review gives a verdict**, shown as **Pass** or **Fail**: for a fail, what would need to change to pass, with
examples; then minor points that don't block it (unused code, simpler or newer ways of writing things), and what it
checked. The verdict is the reviewer's opinion.

**Copilot's model** is picked in New session: your saved default, Auto (or its efficiency, balance or intelligence
tier), any model GitHub lists for the CLI, or an id you type; and an effort level. For **Copilot Fusion**, type `/model`
in the session and pick it there, as GitHub documents no way to ask for it when starting.

**Search past conversations** with the box by **Previous sessions**: it looks through what was said in Claude,
Copilot and local sessions on this computer (not tools' output), newest first. Each result has a **Resume** button, even for a session no longer in the list.

**A task in its own worktree:** tick **In its own git worktree** in New session, and the session works on a new branch
`bullpen/<name>` in a folder beside the project, so two sessions don't overwrite each other. Bullpen never removes
it: merge the branch, then `git worktree remove` it. Once it's removed, Bullpen offers to start a session in the
project's own folder, for Claude, Copilot and local sessions alike, and ends the old one once the new one starts.

**A local model's reply shows as it arrives:** its thinking, its answer, and the tool request it is writing (such as a
large file edit), in the last row of the chat. While it reads a long prompt, newer llama.cpp versions also say how far
it has got.

**SQL in a command** waiting for approval is laid out and coloured as a SQL editor would, with the untouched
command under **Exact command**.

**Context of a local session:** the **Context** tab shows what its last request was made of: instructions, tools
(Bullpen's, MCP servers', extensions'), skills, memory files, your messages, replies, tool results and pictures, with
each tool source and the largest results under **More detail**. llama.cpp counts the whole; the shares are estimates.

**Pull request feedback:** when the session's branch has a GitHub pull request, a **Pull request** tab lists its
unresolved comments on lines, reviews and remarks, read with the [GitHub CLI](https://cli.github.com) (`gh`, signed
in). Tick what you want and press **Send to this session**; nothing is sent on its own, and Bullpen writes nothing to
GitHub. The session is told that others wrote it, to be checked rather than obeyed. The number on the tab is the
feedback not yet sent.

**Second opinion:** **Review** on an open session has Claude, Copilot or a local model look over that folder's
changes, as a pull request would show them: everything committed on the branch since it left the main branch, and
what isn't committed yet (on the main branch itself, what isn't pushed). It is also given the session's conversation and
tool use, including the start of what tools returned, to judge what the model is doing: so a review can be started with
no files changed, or while the session is still working. You see which files would be sent first. The reviewer also gets the names in the project's top
folder, how git treats each (tracked, untracked or ignored) and the `.gitignore`, but no other file's contents. In a folder
that isn't in git, the review covers what that session changed with its edit tools, over the whole session, each file
compared with how it was before (where that can't be worked out, its edits are listed as made, and it says so). Only
files inside the session's folder, not hidden ones, are sent; what shell commands changed isn't tracked, and no commands
can be run on the copy. The **Files changed** tab lists the whole session there too. Claude and Copilot reviews send them off the computer and
use your allowance; nothing is changed. Apart from the automatic reviews above, none runs unless you press it. You pick the model (and Claude's effort
level), or which local model. Reviews are listed in the session's **Reviews** tab, where **Send to this session** passes
one back for it to work on, after you confirm. Every reviewer reads the
project itself, and may run only the build and test commands listed in the Review window (remembered per project).
Copilot's limits go by program and subcommand (`dotnet run` with any arguments), and it isn't given `python`, `node`
or shell commands.
While it runs, the review lists each step as it happens: what it reads, searches and runs.
It works in a throwaway copy in your temporary folder (`bullpen-helper-…`; linked files rather than copied ones when it
has no commands to run), removed when the review ends, or at a
later start if the app was closed first. It has no ignored or hidden files, so your project isn't changed, but those
commands run the code under review as you, which the copy doesn't confine. Long changes are left out file by file, and
you're told which; the review's words never approve a change or a command there. Each
review folds away. A later review is given the earlier ones, says which of their points are now fixed, and compares
from the same commit as the first, so fixes you've committed since are still seen.
Once the session has given its final answer,
**Send its reply to the reviewer** puts that answer (which you can edit first) back to the same reviewer, which
says for each disputed point whether it drops it or still sees a problem. Each step happens only when you press it, and
neither is offered while the session is working or waiting for you. Only the latest review offers a step, and only its
next one: send it, then send the reply back.

**Usage** is shown in the session you have open, not in the bar at the top: a Claude session shows the
account's 5-hour and 7-day limits, and a Copilot session shows what it has used itself (AI credits, requests,
tokens and lines changed), since Copilot doesn't report account limits to other programs.

**Started from the app** (**New session**, then **GitHub Copilot CLI**: ask first, plan first, allow everything,
or autopilot, with a model of your choice), a Copilot session can be driven like Claude's:

- Reply (with pictures and documents, which Copilot attaches), queue messages (and reorder or edit them while they wait), interrupt, **Send now**,
  rename, and end it.
  The first message is checked against Copilot's own log and typed again if it didn't arrive.
- Approve or deny a permission, review a plan, and answer its questions (including with text of your own).
  Switch on **Allow all** or **Autopilot**.
- The reply box offers Copilot's own commands and the skills it can run. `/ask` (or `/btw`) works as `/btw` does for Claude.
  The panels other commands open (`/model`, `/permissions`, `/session`, `/tasks`, `/rewind`, `/limits`, `/help`)
  are shown live with a button for each key their hint line offers, and what one showed is kept under Commands
  once it closes. Nothing is typed into the session while a panel is open; messages wait instead.
- **Videos** can be attached like pictures, from a phone too (up to 1 GB, and it needs ffmpeg). The session gets a
  note about the video (length, size, where it is saved) and three pictures holding twelve frames spread through it.
  What is said in it isn't transcribed. The video itself plays under your message in the chat, and a GIF or
  animated WebP stays animated there (the model is shown a GIF's first frame only, unless it is over 10 MB).
- **Session titles** follow what a session is working on. A cheap model (Claude Haiku, or Copilot's cheapest) reads
  its recent messages after every couple of your own and writes a short title, and again after a Fresh start. A
  name you give with Rename, or type in a terminal, is never changed. Settings > General says who writes them; by
  default each session's own AI does. A local model names its own session after a reply, by one more question at
  the end of that conversation, so what it has already read stays cached.
- **Edit** and **Delete** under each of your messages take the conversation back to before it: that message and
  everything after it leave the chat and what the model is given, and Edit then sends your new version from there.
  Files the model changed stay as they are. Claude and Copilot do it with their own `/rewind`. Their session
  files lose the old messages too (Bullpen shortens Claude's, which Claude leaves as it was), though Claude's
  list of what you've typed, for the up arrow, keeps them. A local session's record is marked rather than cut,
  and its copies of the removed pictures are deleted.
- A Claude turn that only waits for its subagents, or takes in one's report while others still work, sends no
  desktop notification. You're told when it finishes, and whenever it needs you.
- A request cut off by a dropped connection or a busy server is tried again by itself, up to three times in ten
  minutes (after 3, 20 and 60 seconds). After that, or for a limit or a payment problem, the **Retry now** button
  is left for you.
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
the next time one loads. **Temperature** (0 to 2, 0.2 if not set) and **reasoning** (off if
not set; `on`, or `low`, `medium` or `high` for models that take a level) apply from the next message. A model that
can't reason ignores that setting; what one does reason shows folded in the chat. All of these are saved, so new
sessions use them too, e.g. `/llama temperature 0.7`. **Longest reply** (`/llama reply_tokens 8192`,
2048 if not set) also applies from the next message. A reply shares the context with the conversation, so a long
limit may need a larger context.

**Commands** change a running session. Type `/` in the reply box for the list: `/permissions`, `/plan`,
`/allow-all`, `/model`, `/rename`, `/compact`, `/clear` and `/help`. Permissions can be changed while it's working;
the model, `/compact` and `/clear` wait until it's idle. When a conversation nears the context limit (three quarters
full), the model writes progress notes while all of it is still in view, and carries on from them and its last few
steps. If there's no room left to ask, Bullpen summarises a shortened copy instead.

- **Project instructions:** if the session's folder has an `AGENTS.md` (or else a `CLAUDE.md`), the model is given
  it (up to 4,000 characters). It can't allow anything you'd be asked about, and the model changing it is always
  shown to you first, in every permission level.
- **Edits** still need the old text to be in the file exactly once, but curly quotes, long dashes, unusual spaces and
  trailing spaces are forgiven. Indentation isn't.
- **Reading** a long file gives about a tenth of the context at a time.
- **Memory** (shared with Claude and Copilot sessions, see [Built-in skills](#built-in-skills)): the model can offer to remember a short fact. You're always asked first, in every permission level,
  and shown the exact words and where they'll apply: **this project only**, or **every project** (such as how to
  switch GitHub accounts). The notes are plain text you can edit or delete, in `~/.claude/monitor/local/memory.md`
  (every project) and `~/.claude/monitor/local/memory/` (one file a project); `/memory` shows both.
- **Going in circles:** when it keeps saying the same thing before a call, or getting the same result, with no file
  changed, it is told to stop, and then has its tools turned off so that it answers.
- **Fresh start** (if it then only looks around without changing anything, it is told to report back, and after a while
  has its tools turned off so that it does) works as it does for Claude: the model saves its progress to the project's notes, the chat is
  cleared, and it carries on from the notes. It's only cleared if the model confirms the save and did write something.
- **Skills:** instructions you write for particular tasks, each in `~/.agents/skills/<name>/SKILL.md`
  (a `description:` line at the top says what it's for). The model is told their names and descriptions, and reads
  one only when a task calls for it. Bullpen downloads none; `/skills` lists them, including its own `handoff`. Up to 20.
- **Tests:** `/tests YOUR TEST COMMAND` (off until you set it; `/tests off` stops it) runs that command after the
  model changes files, and sends failures back to it, up to twice for a message. You're asked to allow it exactly as
  for any command. Existing test files it changed with its editing tools are pointed out; changes made by commands
  it runs aren't detected.
- **No web:** `/web off` stops every local session opening pages or searching (`/web on` allows it again). Without it,
  a session can open an address it has, asking first as its permission level says. A command you allow can still use
  the network either way.
- **Web search:** off until you give it your own [SearXNG](https://docs.searxng.org) server, with
  `/websearch http://ADDRESS:PORT` (`/websearch off` stops it; it's `search_url` in
  `~/.claude/monitor/local/settings.json`). The server must allow the `json` format. Your queries go to it, and from
  it to the search engines it uses. A session asks before its first search, and opening a result asks as any website does.
- **Scheduled check-ins:** `/schedule 2h WHAT TO CHECK` (`30m`, `2h`, `1d`; at least 15 minutes) runs that task on a
  timer, with this session's folder and model. `/schedule` lists them and `/schedule off NUMBER` removes one. Each
  run is a new **Plan only** session, and anything needing your approval waits for you. A run is skipped if a local
  session is working or waiting, or the graphics card is busy (read on Linux for AMD cards, and from `nvidia-smi`;
  other cards aren't checked). They run only while Bullpen is running. Only you can add one.
- **Settings are kept:** what you set with `/llama` and `/rounds` is saved and applies to every local session, now
  and later. `/reset` puts them back to their defaults, and so does llama.cpp crashing (the message says what they
  were). Model folders, web, search and sharing settings are left as they are.
- **Tool limit:** a message can use tools up to 100 times, then it stops; send "continue" to carry on. `/rounds 200`
  changes it (10 to 1000, or `auto`).
- **Same error, different tries:** if commands that differ keep giving the same error (even with a pipe making them
  report success), the model is told after 3, and loses its tools after 5. Changing a file starts the count again.
- **Loops:** a model that goes on repeating a request after being refused three times loses its tools for that reply,
  and has to answer with what it has.
- **Runaway replies:** a reply is cut off while it is still being written if it goes round the same long lines (one of them 8 times, and most of the recent ones repeats), or a command
  turns into comments (8 lines running, or more than half once it has 20) or passes 8,000 characters. Nothing in it is
  run or kept. The model is told why and asked again; after two in a row its tools are off, and a third ends the reply.
- **Emulator:** a local session's command that would start a headless emulator with a renderer that crashes is blocked,
  with what to run instead, as for Claude Code. Its emulator shows beside its chat.
- **Watching for changes:** making the same check again isn't a loop if the model says it is waiting (Bullpen then
  pauses 10 seconds before the next check, and longer each time, up to a minute), or if the command sleeps for 5 seconds
  or more (`sleep 30`). A command that is only slow, or whose output had been changing, is refused after giving the same
  result 5 times. The tool limit still applies.
- **Questions:** when what you want is unclear, it can stop and ask, with likely answers as buttons. Type your own in
  the reply box. An answer never approves a change or a command.
- **Undo:** **Undo last changes** (or `/undo`) puts back the files that the last message's edits changed, and can be
  repeated for earlier ones (up to 20). A file changed since is left alone. What commands changed isn't undone.
- **Side questions:** `/btw QUESTION` (or `/ask`) is answered from the conversation so far, without tools, and neither
  it nor the answer becomes part of it. It can be asked while the session works: it's answered during a command or an
  approval, and otherwise as soon as the model finishes the reply it's writing.
- **Goal:** `/goal TEXT` keeps one objective in the model's instructions, so it survives summaries. `/goal off` clears
  it. A goal never approves a change or a command.
- Its file tools can't leave the folders you've allowed, including through links that point out of them, or change
  anything in `.git`.
- **A command you allow is not confined:** it runs as you, and can do anything you can, including using the network.
  Read it before allowing it. It's stopped after 10 minutes, or when you press **Interrupt**.
- The **Files** tab lists everything git sees as changed or untracked in the project (without git, the files it changed). Windows opened by its commands show in the live view.
- **Pictures** can be attached when the model can see: put its vision file (`mmproj`) beside it, named after it, such
  as `mmproj-Qwen3.8-27B-F16.gguf` for `Qwen3.8-27B-UD-Q4_K_M.gguf`. A build of that model with more after its name,
  such as an uncensored one, uses the same file unless it has its own. It's used from the next time the model loads and
  needs that much more memory. Each picture takes context, and a summary doesn't keep them. How many the model is
  given depends on the window: 3 in a small one, up to 24 in a large one (6% of it). Past that the oldest are left
  out in batches rather than one at a time, since each change makes llama.cpp read the conversation after it again.
  Where the sent text stops matching the last request, `prefix.log` in the session's folder says where.
- **Previews:** pictures the model opens, or its tools return, show in the chat. So do up to 3 that a command writes
  in the project or temporary folder and names in its output, such as a headless Blender render. The model is asked to
  make one after changing something that has a look, but may not.
- **Documents and text files** can be attached: code and other plain text, PDF, Word, Excel, PowerPoint and
  OpenDocument. Their text is taken out on your computer (no macros run, nothing is uploaded elsewhere). Long ones
  send only their start, and the model reads on from a saved copy. PDFs need `pdftotext` (Poppler), which Windows
  doesn't come with; a PDF of scanned pages sends its first 3 pages as pictures, if the model can see. Audio and video
  can't be sent. When a small context fills (about 30,000 tokens
  or less), pictures the model has already replied about are dropped first; a larger one is summarised instead.
- A message sent while it's busy **steers it**: it's handed over after the current step's tools finish, or starts
  the next turn if there are none. It can be removed until then.

- **The model** is a `.gguf` file you already have. Bullpen lists those in LM Studio's download folders, in
  `~/.claude/monitor/local/models`, and in any folders listed as `model_folders` in
  `~/.claude/monitor/local/settings.json`; or type a file's path. It must be a chat model that can use tools.
  If none is found, the New session window can download Qwen3.5-4B (2.4 GB) from Hugging Face and check it.
- **llama.cpp** runs it. The first time, **Download llama.cpp** fetches a fixed version from its GitHub releases
  and checks each file against a known checksum: the CUDA build on Windows with an NVIDIA GPU (about 0.7 GB),
  otherwise the Vulkan build (about 40 MB). Only the computer running Bullpen can start that download. To use
  your own, set `llama_server` in `settings.json` to its path.
- **Memory:** sessions share one loaded model, one at a time. Bullpen checks there's enough free memory (main memory and graphics card together) before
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

## sudo passwords

On Linux, when `sudo` needs a password in a session Bullpen started or resumed (Claude, Copilot or a local model),
a box names the session, its folder, the whole command, and what the session says it is for. It needs `kdialog` or
`zenity`. The password goes from that box to `sudo`: Bullpen doesn't see or keep it. Claude and Copilot sessions already running keep
asking as they did until resumed, and `sudo` in your own terminals is unchanged.

## Built-in skills

Every install gets these. `--setup` and each start of the app write them to `~/.claude/skills` (Claude Code) and
`~/.agents/skills` (Copilot and local models), and bring them up to date.

- **shared-memory:** one set of notes for Claude Code, Copilot and local sessions, per project and for every project,
  in the files a local model's `remember` writes. Claude and Copilot read them with `claude-monitor --memory` and add
  with `--remember`, once they use the skill: unlike local models, they aren't given the notes automatically. The
  skill tells them to ask you first; where their permissions let commands run unasked, nothing else enforces that.
  Local models don't see this skill, as they have `remember` already.
- **handoff:** writes down where the work stands (in `HANDOFF.md` or the project's existing notes) for another session
  or agent, or the same one after clearing, with what's in use and the next step at the top. It also says how to carry
  on from such a note.

A skill of your own with the same name is never overwritten. To change one of these, edit it and remove the line
saying Bullpen keeps it up to date (in both folders). To not use one, switch it off under Tools; deleting it only lasts
until the app next starts.

## Tools, MCP servers, skills and extensions

**Tools** in the New session window, and in a session's header, switches tools on or off for that session: built-in
tools, MCP servers (and, for Bullpen's own, each of their tools), skills and Copilot extensions. What you start a
session with is offered again next time, except for a project's own skills and extensions.

What you added yourself is listed first, under **Custom**: your MCP servers, extensions and skills. Skills synced from your
account, built into the program, or written by Bullpen are listed apart, under **Skills**.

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

- A local model asked to write a skill saves it as `~/.agents/skills/<name>/SKILL.md`, after showing
  it to you. Skills there are on for local sessions unless you switch them off. Other tools that read that folder see
  them too.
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
  text copy of Word, Excel and PowerPoint ones. A model that can see is shown the pictures (the first 3 of a
  result, and it opens others with `read_file`, which works on any picture it may read). It can't read PDFs that
  tools return. A long answer is saved whole, and the model reads on through it.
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
