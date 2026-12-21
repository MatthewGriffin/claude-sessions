"""MCP servers, skills and Copilot extensions, and which of a session's tools are switched on.

Bullpen keeps one list of MCP servers (mcp.json, in its own folder). Claude Code and Copilot are given it on their
command lines. Local models have no program to do that for them, so the clients for MCP servers and Copilot
extensions are here too. Extensions run under Node with a stand-in for Copilot's SDK, so Copilot isn't needed.

A session's choices are {key: on} for what differs from the default. Keys are "tool:NAME", "mcp:SERVER",
"mcp:SERVER/TOOL", "skill:NAME", "ext:NAME" and "ext:NAME/TOOL". A name starting "./" comes from the project, and is
never remembered for other sessions. For Claude Code and Copilot everything is on by default; for a local model only
the built-in tools are, as every other tool takes up room in a small context.
"""
import base64
import contextlib
import glob
import hashlib
import html
import http.server
import json
import os
import queue
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import zipfile

WINDOWS = sys.platform == "win32"
CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
COPILOT_DIR = os.environ.get("COPILOT_HOME") or os.path.expanduser("~/.copilot")
BASE = os.path.join(CLAUDE_DIR, "monitor")
# Where local models save skills: the folder other tools share too, since neither Claude's nor Copilot's is theirs to write.
SKILLS_DIR = os.environ.get("CLAUDE_SESSIONS_SKILLS_DIR") or os.path.join(os.path.expanduser("~"), ".agents", "skills")
OLD_SKILLS_DIR = os.path.join(BASE, "local", "skills")  # Where they were kept before: still read.
MCP_FILE = os.path.join(BASE, "mcp.json")
CHOICES_FILE = os.path.join(BASE, "tools.json")
TOKENS_FILE = os.path.join(BASE, "mcp-tokens.json")  # What signing in gave. In Bullpen's folder, which its file tools can't read.
SIGN_IN_SECONDS = 300
FOLDER = os.path.join(BASE, "tools")  # The files made for each session's command line, and the extension host.

NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")  # An MCP server's name, which becomes part of its tools' names.
TOOL_NAME = re.compile(r"^[\w.-]{1,128}$")  # One that can safely go on a command line.
KEY = re.compile(r"^(?:tool|mcp|skill|ext):[\w./: -]{1,200}$")
MAX_CHOICES = 500
MAX_SESSIONS = 500
START_SECONDS = 60  # npx may have to fetch the server first.
CALL_SECONDS = 600
MAX_MESSAGE = 48 * 1024 * 1024  # Attachments come inside one, as base64.
PROTOCOL = "2025-06-18"

LOCAL_BUILTINS = [("list_files", "List files"), ("search", "Find text in files"), ("read_file", "Read a file"),
                  ("write_file", "Create or replace a file"), ("edit_file", "Change part of a file"),
                  ("run_command", "Run a command"), ("fetch_url", "Read a web page"), ("web_search", "Search the web"),
                  ("ask_user", "Stop and ask you a question"), ("remember", "Keep a fact for later sessions"),
                  ("ask_reviewer", "Have your reviewer check the work, once /reviewer has chosen one")]
# Used when Claude Code's own list of its tools can't be had.
CLAUDE_BUILTINS = ["Agent", "Bash", "Edit", "Glob", "Grep", "NotebookEdit", "PowerShell", "Read", "Skill", "WebFetch",
                   "WebSearch", "Write"]
COPILOT_BUILTINS = [("powershell" if WINDOWS else "bash", "Run commands"), ("view", "Read files"), ("create", "Create files"),
                    ("edit", "Change files"), ("apply_patch", "Change files with a patch"), ("glob", "Find files"),
                    ("rg", "Search file contents"), ("grep", "Search file contents (some models)"), ("web_fetch", "Read a web page"), ("task", "Start sub-agents"),
                    ("skill", "Use skills (all of them: Copilot can't switch single ones off for a session)"),
                    ("ask_user", "Ask you questions"), ("sql", "Keep notes in a database")]


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            value = json.load(handle)
    except (OSError, ValueError):
        return default
    return value if isinstance(value, dict) else default


def write_file(path, text):
    """For this user only: MCP settings can hold keys."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    temporary = f"{path}.{os.getpid()}.{threading.get_ident()}"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def write_json(path, value):
    write_file(path, json.dumps(value, indent=1))


# ---------------------------------------------------------------- Bullpen's MCP servers

def server_problem(name, config):
    if not NAME.match(name):
        return f"“{name}”: a server's name can have letters, numbers, - and _, up to 40."
    if not isinstance(config, dict):
        return f"{name} should be an object."
    command, url = config.get("command"), config.get("url")
    if bool(command) == bool(url):
        return f"{name} needs either a command or a url."
    if command and not isinstance(command, str):
        return f"{name}: command should be text."
    if url and not (isinstance(url, str) and url.startswith(("http://", "https://"))):
        return f"{name}: url should start http:// or https://."
    args = config.get("args", [])
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        return f"{name}: args should be a list of text."
    for key in ("env", "headers"):
        value = config.get(key, {})
        if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
            return f"{name}: {key} should be an object of text values."
    if not isinstance(config.get("oauth", {}), dict):
        return f"{name}: oauth should be an object."
    return ""


def tidy_server(config):
    """The parts of a server's settings Bullpen uses, with its kind spelled one way."""
    if config.get("url"):
        kind = "sse" if config.get("type") == "sse" else "http"
        keep = ("url", "headers", "oauth")
    else:
        kind, keep = "stdio", ("command", "args", "env", "cwd")
    return {"type": kind, **{key: config[key] for key in keep if config.get(key)}}


def mcp_servers():
    found = (read_json(MCP_FILE) or {}).get("mcpServers")
    return {name: tidy_server(config) for name, config in (found or {}).items() if not server_problem(name, config)}


def mcp_text():
    try:
        with open(MCP_FILE, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return json.dumps({"mcpServers": {}}, indent=2)


def save_mcp(text):
    """Replace Bullpen's list of servers with this JSON. Returns (succeeded, message)."""
    try:
        value = json.loads(text or "{}")
    except ValueError as exc:
        return False, f"That isn't valid JSON: {exc}"
    if not isinstance(value, dict):
        return False, "It should be an object with \"mcpServers\" in it."
    servers = value.get("mcpServers", value.get("servers", value))  # As Claude and Copilot, VS Code, or bare.
    if not isinstance(servers, dict):
        return False, "\"mcpServers\" should be an object."
    for name, config in servers.items():
        problem = server_problem(name, config)
        if problem:
            return False, problem
    write_file(MCP_FILE, json.dumps({"mcpServers": servers}, indent=2))
    return True, f"Saved {len(servers)} MCP server{'' if len(servers) == 1 else 's'}. New and resumed sessions use them."


def own_servers(provider, cwd="", report=None):
    """The names of the MCP servers a program is set up with itself, apart from Bullpen's."""
    names = []
    if provider == "copilot":
        names += (read_json(os.path.join(COPILOT_DIR, "mcp-config.json")) or {}).get("mcpServers", {})
        names.append("github-mcp-server")
    elif provider == "claude":
        about = read_json(os.path.join(os.path.expanduser("~"), ".claude.json")) or {}
        names += about.get("mcpServers") or {}
        for folder, project in (about.get("projects") or {}).items():
            if cwd and os.path.normcase(os.path.normpath(folder)) == os.path.normcase(os.path.normpath(cwd)):
                names += project.get("mcpServers") or {}
        names += (read_json(os.path.join(cwd, ".mcp.json")) or {}).get("mcpServers", {}) if cwd else []
        names += [s.get("name") for s in (report or {}).get("mcp_servers", []) if isinstance(s, dict)]
    ours = mcp_servers()
    return list(dict.fromkeys(n for n in names if isinstance(n, str) and n and n not in ours))


def import_mcp(source):
    """Add the servers Claude Code or Copilot has that Bullpen doesn't. Returns (succeeded, message)."""
    path = (os.path.join(COPILOT_DIR, "mcp-config.json") if source == "copilot"
            else os.path.join(os.path.expanduser("~"), ".claude.json"))
    theirs = (read_json(path) or {}).get("mcpServers") or {}
    current = (read_json(MCP_FILE) or {}).get("mcpServers") or {}
    added = {name: tidy_server(config) for name, config in theirs.items()
             if name not in current and isinstance(config, dict) and not server_problem(name, tidy_server(config))}
    if not added:
        return False, f"No new servers in {path}."
    done, message = save_mcp(json.dumps({"mcpServers": {**current, **added}}))
    return done, f"Added {', '.join(added)}." if done else message


# ---------------------------------------------------------------- plugins
# From Anthropic's official marketplace. Claude Code and Copilot install them with their own commands. Copilot refuses
# the whole list over entries it can't read, so it is given Bullpen's copy without them. Local models have no program
# to do it for them: their copy of a plugin is fetched here, and they get its skills, and nothing else of it.
PLUGINS_DIR = os.path.join(BASE, "plugins")
MARKET_DIR = os.path.join(PLUGINS_DIR, "market")
LOCAL_PLUGINS_DIR = os.path.join(PLUGINS_DIR, "local")
LOCAL_PLUGINS_FILE = os.path.join(PLUGINS_DIR, "local.json")
MARKET_URL = "https://github.com/anthropics/claude-plugins-official"
MARKET_NAME = "claude-plugins-official"
COPY_NAME = "bullpen-official"  # The copy's own name, so that it can't be taken for the real one.
PLUGIN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
PLUGIN_ACTIONS = ("install", "uninstall", "enable", "disable")
GIT_SOURCES = ("url", "git-subdir", "github")
job = {}  # What is being installed or set up: {"busy", "message", "failed"}. One at a time.
job_lock = threading.Lock()


def run_program(arguments, seconds=300, cwd=None, env=None):
    """A command's output, or a ToolError saying what it said went wrong. Nobody is there to answer a question."""
    program = shutil.which(arguments[0])
    if not program:
        raise ToolError(f"{arguments[0]} isn't installed, or isn't on your PATH.")
    try:
        done = subprocess.run([program, *arguments[1:]], capture_output=True, stdin=subprocess.DEVNULL, timeout=seconds,
                              cwd=cwd, env=env, creationflags=0x08000000 if WINDOWS else 0)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ToolError(str(exc)) from None
    out, errors = (s.decode("utf-8", "replace") for s in (done.stdout, done.stderr))
    if done.returncode:
        raise ToolError((errors.strip() or out.strip() or f"{arguments[0]} failed.")[-600:])
    return out


def start_job(label, work):
    """Run work() on a thread of its own. Returns (started, message); the page asks how it went."""
    with job_lock:
        if job.get("busy"):
            return False, f"Still busy: {job['busy']}."
        job.clear()
        job.update(busy=label, message="", failed=False)

    def run():
        try:
            job.update(message=work(), busy="")
        except Exception as exc:  # Whatever it is, the page mustn't be left waiting.
            job.update(message=str(exc) or type(exc).__name__, failed=True, busy="")

    threading.Thread(target=run, daemon=True).start()
    return True, f"{label}…"


def inside_folder(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder + os.sep)


def refresh_market():
    """Fetch the official list afresh, less what can't be offered."""
    os.makedirs(PLUGINS_DIR, mode=0o700, exist_ok=True)
    fresh = tempfile.mkdtemp(prefix="market-", dir=PLUGINS_DIR)
    try:
        run_program(["git", "-c", "core.symlinks=false", "clone", "--quiet", "--depth", "1", MARKET_URL, fresh])
        path = os.path.join(fresh, ".claude-plugin", "marketplace.json")
        listed = read_json(path)
        if not listed or not isinstance(listed.get("plugins"), list):
            raise ToolError("The marketplace's list couldn't be read.")
        # "command" sources run whatever the list says in order to install, so they are left out.
        listed["plugins"] = [p for p in listed["plugins"] if isinstance(p, dict) and PLUGIN_NAME.match(str(p.get("name")))
                             and (isinstance(p.get("source"), str) or (p.get("source") or {}).get("source") in GIT_SOURCES)]
        listed["name"] = COPY_NAME
        write_json(path, listed)
        shutil.rmtree(MARKET_DIR, ignore_errors=True)
        os.replace(fresh, MARKET_DIR)
    finally:
        shutil.rmtree(fresh, ignore_errors=True)
    return f"{len(listed['plugins'])} plugins listed."


def market_plugins():
    """{name: entry} of Bullpen's copy of the list, or {} before it has been fetched."""
    listed = read_json(os.path.join(MARKET_DIR, ".claude-plugin", "marketplace.json")) or {}
    return {p["name"]: p for p in listed.get("plugins", []) if isinstance(p, dict) and PLUGIN_NAME.match(str(p.get("name")))}


def claude_plugins():
    """{name: enabled} of those Claude Code has from the official marketplace."""
    if not shutil.which("claude"):
        return {}
    try:
        listed = json.loads(run_program(["claude", "plugin", "list", "--json"], 60))
        return {str(p["id"]).partition("@")[0]: bool(p.get("enabled")) for p in listed
                if str(p.get("id", "")).endswith("@" + MARKET_NAME)}
    except (ToolError, ValueError, TypeError, AttributeError):
        return {}


def copilot_file(name):
    """One of Copilot's JSON files, whose whole lines of // comments are no part of it."""
    try:
        with open(os.path.join(COPILOT_DIR, name), encoding="utf-8-sig") as handle:
            value = json.loads(re.sub(r"(?m)^\s*//.*$", "", handle.read()))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def copilot_plugins():
    """{name: enabled} of those Copilot has from Bullpen's copy. Read from its files: its own listing calls ones never
    installed "disabled" too."""
    end = "@" + COPY_NAME
    switched = copilot_file("settings.json").get("enabledPlugins") or {}
    found = {p["name"]: bool(p.get("enabled")) for p in copilot_file("config.json").get("installedPlugins") or []
             if isinstance(p, dict) and p.get("marketplace") == COPY_NAME and p.get("name")}
    for key, on in switched.items():
        if key.endswith(end) and (on or key[:-len(end)] in found):
            found[key[:-len(end)]] = bool(on)
    return found


def local_plugins():
    """{name: {"enabled", "folders"}} of those fetched for local models."""
    found = read_json(LOCAL_PLUGINS_FILE) or {}
    return {n: v for n, v in found.items() if PLUGIN_NAME.match(n) and isinstance(v, dict)}


def local_skill_folders():
    """The skills folders of the plugins switched on for local models."""
    for name, plugin in sorted(local_plugins().items()):
        if plugin.get("enabled"):
            for folder in plugin.get("folders") or []:
                yield os.path.join(LOCAL_PLUGINS_DIR, name, folder)


def no_links(folder, names):
    return [n for n in names if n == ".git" or os.path.islink(os.path.join(folder, n))]  # A link could point anywhere.


def fetch_local_plugin(name, entry):
    source = entry["source"]
    with tempfile.TemporaryDirectory(prefix="bullpen-plugin-") as scratch:
        if isinstance(source, str):
            root, path = MARKET_DIR, source
        else:
            url = str(source.get("url") or ("https://github.com/" + str(source.get("repo", ""))))
            wanted = str(source.get("sha") or source.get("ref") or "HEAD")
            if not url.startswith("https://") or wanted.startswith("-"):
                raise ToolError("It isn't somewhere Bullpen will fetch from.")
            git = ["git", "-C", scratch, "-c", "core.symlinks=false"]
            run_program([*git, "init", "--quiet"])
            run_program([*git, "fetch", "--quiet", "--depth", "1", url, wanted])
            run_program([*git, "checkout", "--quiet", "FETCH_HEAD"])
            root, path = scratch, str(source.get("path") or "")
        origin = os.path.join(root, path)
        if not inside_folder(origin, root) or not os.path.isdir(origin):
            raise ToolError("Its folder isn't where the list says.")
        target = os.path.join(LOCAL_PLUGINS_DIR, name)
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(origin, target, ignore=no_links)
    folders = ["skills"]
    folders += [os.path.dirname(os.path.normpath(str(s))) or "." for s in entry.get("skills") or []]
    folders = [f for f in dict.fromkeys(folders) if inside_folder(os.path.join(target, f), target)
               and glob.glob(os.path.join(glob.escape(os.path.join(target, f)), "*", "SKILL.md"))]
    if not folders:
        shutil.rmtree(target, ignore_errors=True)
        raise ToolError("It has no skills, which are the only part of a plugin local models can use.")
    return folders


def local_plugin(action, name, entry):
    found = local_plugins()
    if action == "install":
        found[name] = {"enabled": True, "folders": fetch_local_plugin(name, entry)}
    elif name not in found:
        raise ToolError("Local models don't have it.")
    elif action == "uninstall":
        del found[name]
        shutil.rmtree(os.path.join(LOCAL_PLUGINS_DIR, name), ignore_errors=True)
    else:
        found[name]["enabled"] = action == "enable"
    write_json(LOCAL_PLUGINS_FILE, found)


def change_plugin(program, action, name):
    """Install, remove or switch one plugin. Returns what to say about it."""
    entry = market_plugins().get(name)
    if program not in ("claude", "copilot", "local") or action not in PLUGIN_ACTIONS or not entry:
        raise ToolError("Invalid request.")
    note = ""
    if program == "local":
        local_plugin(action, name, entry)
    elif program == "claude":
        if action == "install":
            known = json.loads(run_program(["claude", "plugin", "marketplace", "list", "--json"], 60))
            if not any(m.get("name") == MARKET_NAME for m in known):
                run_program(["claude", "plugin", "marketplace", "add", "anthropics/claude-plugins-official"])
        run_program(["claude", "plugin", action, f"{name}@{MARKET_NAME}"])
    else:
        if action == "install" and COPY_NAME not in run_program(["copilot", "plugin", "marketplace", "list"], 60):
            run_program(["copilot", "plugin", "marketplace", "add", MARKET_DIR])
            note = f" Copilot now lists Bullpen's copy of the marketplace, as {COPY_NAME}."
        run_program(["copilot", "plugin", action, f"{name}@{COPY_NAME}"])
    done = {"install": "Installed", "uninstall": "Removed", "enable": "Switched on", "disable": "Switched off"}[action]
    who = {"claude": "Claude Code", "copilot": "Copilot", "local": "local models"}[program]
    return f"{done} {name} for {who}. Sessions started from now on see the change.{note}"


def plugin_state():
    """Everything the Plugins tab shows."""
    have = {"claude": claude_plugins(), "copilot": copilot_plugins(),
            "local": {n: bool(v.get("enabled")) for n, v in local_plugins().items()}}
    return {"programs": {"claude": bool(shutil.which("claude")), "copilot": bool(shutil.which("copilot")), "local": True},
            "plugins": [{"name": name, "description": str(entry.get("description", ""))[:600],
                         "category": str(entry.get("category", "")),
                         **{program: found.get(name) for program, found in have.items()}}
                        for name, entry in sorted(market_plugins().items())],
            "job": dict(job), "graphify": graphify_state()}


# ---------------------------------------------------------------- graphify
# An optional code map (github.com/Graphify-Labs/graphify), built for one project at a time and asked through its own
# MCP server, which reads the graph of whichever folder a session is in. Its "install" command is never run: that
# adds hooks which steer a model's reading and searching.
GRAPHIFY_SECONDS = 900


def graphify_program(name):
    """Where uv put one of graphify's programs, or "" if it isn't installed."""
    if not shutil.which("uv"):
        return ""
    try:
        folder = run_program(["uv", "tool", "dir", "--bin"], 30).strip()
    except ToolError:
        return ""
    path = os.path.join(folder, name + (".exe" if WINDOWS else ""))
    return path if os.path.isfile(path) else ""


def graphify_state():
    return {"uv": bool(shutil.which("uv")), "installed": bool(graphify_program("graphify")), "listed": "graphify" in mcp_servers()}


def setup_graphify(folder):
    """Install graphify if need be, build the graph of a project, and add its server to Bullpen's list."""
    if not os.path.isabs(folder) or not os.path.isdir(folder):
        raise ToolError(f"Not an existing folder: {folder or '(empty)'}")
    if not graphify_program("graphify"):
        # It needs Python below 3.15; uv fetches one if this computer's is newer.
        run_program(["uv", "tool", "install", "--python", "3.14", "graphifyy[mcp]"], GRAPHIFY_SECONDS)
    program, server = graphify_program("graphify"), graphify_program("graphify-mcp")
    if not program or not server:
        raise ToolError("graphify was installed, but its programs aren't where uv says.")
    quiet = {**os.environ, "GRAPHIFY_BACKEND": "none", "GRAPHIFY_QUERY_LOG_DISABLE": "1"}  # Code only: nothing is sent.
    run_program([program, "extract", folder, "--code-only"], GRAPHIFY_SECONDS, cwd=folder, env=quiet)
    exclude_from_git(folder, "graphify-out/")
    servers = (read_json(MCP_FILE) or {}).get("mcpServers") or {}
    if "graphify" not in servers:
        done, message = save_mcp(json.dumps({"mcpServers": {**servers, "graphify": {
            "command": server, "env": {"GRAPHIFY_QUERY_LOG_DISABLE": "1"}}}}))
        if not done:
            raise ToolError(message)
    return ("The graph is built. New Claude and Copilot sessions in that folder have graphify's tools; for a local model, "
            "switch graphify on under its Tools. Build again after big changes.")


def exclude_from_git(folder, line):
    """Keep a folder out of a repository's changes, without changing a file the project tracks."""
    try:
        path = os.path.join(folder, run_program(["git", "-C", folder, "rev-parse", "--git-path", "info/exclude"], 30).strip())
        with contextlib.suppress(FileNotFoundError):
            with open(path, encoding="utf-8", errors="replace") as handle:
                if line in handle.read().split():
                    return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"\n{line}\n")
    except (ToolError, OSError):
        pass  # Not a repository.


# ---------------------------------------------------------------- skills and extensions

def front_matter(text):
    """(fields, body) of a SKILL.md. Only the simple YAML these use is read."""
    match = re.match(r"﻿?---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
    if not match:
        return {}, text
    fields, key = {}, ""
    for line in match[1].splitlines():
        top = re.match(r"([\w-]+):\s*(.*)$", line)
        if top:
            key, value = top[1], top[2].strip()
            fields[key] = "" if value in (">", "|", ">-", "|-") else value.strip("\"'")
        elif key and line[:1].isspace():  # A value carried on over several lines.
            fields[key] = f"{fields[key]} {line.strip()}".strip()
    return fields, text[match.end():]


def skill_folders(cwd):
    home = os.path.expanduser("~")
    project = [os.path.join(cwd, *parts) for parts in ((".claude", "skills"), (".github", "skills"), (".agents", "skills"))] if cwd else []
    yield from ((folder, True) for folder in project if folder != SKILLS_DIR)  # The home folder as a project.
    yield SKILLS_DIR, False  # These two are the user's own, which local models have on unless switched off.
    yield OLD_SKILLS_DIR, False
    for folder in (os.path.join(CLAUDE_DIR, "skills"), *glob.glob(os.path.join(glob.escape(CLAUDE_DIR), "skills", "synced", "*")),
                   os.path.join(COPILOT_DIR, "skills"), os.path.join(home, ".agents", "skills")):
        yield folder, False
    yield from ((folder, False) for folder in local_skill_folders())


# In the skills Bullpen writes itself, until the user takes the line out to keep their own changes.
SHIPPED_SKILL_MARKS = ("<!-- built into Bullpen,", "<!-- written by claude-sessions --setup -->")


def find_skills(cwd=""):
    """{name: skill} for the skills here. A project's own come first; one name is listed once."""
    found = {}
    for folder, project in skill_folders(cwd):
        for path in sorted(glob.glob(os.path.join(glob.escape(folder), "*", "SKILL.md"))):
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    text = handle.read(100_000)
                    fields, _ = front_matter(text)
            except OSError:
                continue
            name = fields.get("name") or os.path.basename(os.path.dirname(path))
            if re.match(r"^[\w.:-]{1,80}$", name) and name not in found:
                found[name] = {"name": name, "description": " ".join(fields.get("description", "").split())[:300],
                               "file": path, "folder": os.path.dirname(path), "project": project,
                               "local": fields.get("bullpen-local") != "skip",
                               "own": folder in (SKILLS_DIR, OLD_SKILLS_DIR) or inside_folder(folder, LOCAL_PLUGINS_DIR),
                               "plugin": inside_folder(folder, LOCAL_PLUGINS_DIR),  # Fetched for local models only.
                               # Written or added here, not synced from an account or installed by Bullpen.
                               "custom": os.path.basename(os.path.dirname(folder)) != "synced"
                                         and not any(mark in text for mark in SHIPPED_SKILL_MARKS)}
    return found


def skill_body(skill):
    try:
        with open(skill["file"], encoding="utf-8", errors="replace") as handle:
            return front_matter(handle.read(200_000))[1].strip()
    except OSError as exc:
        return f"The skill couldn't be read: {exc}"


def find_extensions(cwd=""):
    """{name: extension} for the Copilot extensions here: the project's, then the user's."""
    found = {}
    places = [(os.path.join(cwd, ".github", "extensions"), True)] if cwd else []
    for folder, project in [*places, (os.path.join(COPILOT_DIR, "extensions"), False)]:
        for path in sorted(glob.glob(os.path.join(glob.escape(folder), "*", "extension.*"))):
            name = os.path.basename(os.path.dirname(path))
            if path.endswith((".mjs", ".cjs", ".js")) and NAME.match(name) and name not in found:
                found[name] = {"name": name, "file": path, "project": project}
    return found


# ---------------------------------------------------------------- signing in to a server at an address

# OAuth as MCP uses it: find the sign-in service from the server, introduce Bullpen to it, let the user sign in
# with their own browser, and take the answer on 127.0.0.1. The tokens are kept by address, so one is never sent
# anywhere but the server it was given for. The model is never shown them.

sign_ins = {}  # Server name -> {"state": "waiting" | "done" | "failed", "message", "url"}


def loopback(url):
    return urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")


def safe_address(url):
    """Whether a sign-in may use this address: encrypted, or on this computer. Anything else, such as a file or
    another program's own kind of link, is never opened."""
    return isinstance(url, str) and (url.startswith("https://") or (url.startswith("http://") and loopback(url)))


def origin(url):
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


# Python's own name is turned away by some services' guards (Cloudflare's "error 1010", as Atlassian's does).
USER_AGENT = "Bullpen"


def ask_json(url, data=None, headers=None):
    """The JSON object at an address, or None if it hasn't one. A request carrying data follows no redirect."""
    if not safe_address(url):
        return None
    opener = urllib.request.build_opener(*([NoRedirect] if data is not None else []))
    try:
        with opener.open(urllib.request.Request(url, data, {"Accept": "application/json", "User-Agent": USER_AGENT, **(headers or {})}), timeout=30) as response:
            value = json.loads(response.read(MAX_MESSAGE))
    except urllib.error.HTTPError as exc:
        with exc:
            if data is None:
                return None
            said = exc.read(2000).decode("utf-8", "replace")
        raise ToolError(f"The sign-in service refused (HTTP {exc.code}): {said[:300]}") from None
    except (OSError, ValueError) as exc:
        if data is None:
            return None
        raise ToolError(f"The sign-in service couldn't be reached: {exc}") from None
    return value if isinstance(value, dict) else None


def sign_in_service(url):
    """(what the sign-in service says about itself, the resource to ask for, scopes) for a server."""
    named = ""
    try:
        urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, b"{}", {
            "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
            "User-Agent": USER_AGENT}), timeout=30).close()
    except urllib.error.HTTPError as exc:
        found = re.search(r'resource_metadata="([^"]+)"', exc.headers.get("WWW-Authenticate") or "")
        named = found[1] if found else ""
        exc.close()
    except OSError as exc:
        raise ToolError(f"It couldn't be reached: {exc}") from None
    base, path = origin(url), urllib.parse.urlsplit(url).path.rstrip("/")
    about = None
    for address in (named, f"{base}/.well-known/oauth-protected-resource{path}", f"{base}/.well-known/oauth-protected-resource"):
        about = about or (ask_json(address) if address else None)
    resource = (about or {}).get("resource") or url
    if origin(str(resource)) != base:  # Or it could have us fetch a token for some other service.
        raise ToolError("It asks to be signed in to as a different site, so Bullpen won't.")
    issuer = str(((about or {}).get("authorization_servers") or [base])[0]).rstrip("/")
    if not safe_address(issuer):
        raise ToolError("Its sign-in service isn't at an https address.")
    root, tail = origin(issuer), urllib.parse.urlsplit(issuer).path.rstrip("/")
    service = None
    for address in (f"{root}/.well-known/oauth-authorization-server{tail}", f"{root}/.well-known/openid-configuration{tail}",
                    f"{issuer}/.well-known/openid-configuration"):
        service = service or ask_json(address)
    if not service:
        if about:
            raise ToolError("Its sign-in service doesn't say how to sign in.")
        service = {"authorization_endpoint": f"{root}/authorize", "token_endpoint": f"{root}/token",
                   "registration_endpoint": f"{root}/register"}  # What older servers are expected to have.
    if not all(safe_address(service.get(key)) for key in ("authorization_endpoint", "token_endpoint")):
        raise ToolError("Its sign-in service doesn't give https addresses to sign in at.")
    if "S256" not in (service.get("code_challenge_methods_supported") or ["S256"]):
        raise ToolError("Its sign-in service can't protect the sign-in (PKCE), so Bullpen won't use it.")
    scopes = (about or {}).get("scopes_supported") or []
    return service, str(resource), " ".join(s for s in scopes if isinstance(s, str))


def token_request(entry, fields):
    fields = {**fields, "client_id": entry["client_id"], "resource": entry["resource"]}
    if entry.get("client_secret"):
        fields["client_secret"] = entry["client_secret"]
    answer = ask_json(entry["token_endpoint"], urllib.parse.urlencode(fields).encode(),
                      {"Content-Type": "application/x-www-form-urlencoded"})
    if not answer or not isinstance(answer.get("access_token"), str):
        raise ToolError("The sign-in service gave no token.")
    lasts = answer.get("expires_in")
    return {**entry, "access_token": answer["access_token"],
            "refresh_token": answer.get("refresh_token") or entry.get("refresh_token", ""),
            "expires": time.time() + float(lasts) if isinstance(lasts, (int, float)) else 0}


def keep_token(url, entry):
    saved = read_json(TOKENS_FILE) or {}
    if entry:
        saved[url] = entry
    else:
        saved.pop(url, None)
    write_json(TOKENS_FILE, saved)


def signed_in(url):
    return url in (read_json(TOKENS_FILE) or {})


def access_token(url, renew=False):
    """The token for a server, renewed if it has run out (or renew says it was refused), or "" if there's none."""
    entry = (read_json(TOKENS_FILE) or {}).get(url)
    if not entry:
        return ""
    old = entry.get("access_token", "")
    if (renew or (entry.get("expires") and entry["expires"] - 60 < time.time())) and entry.get("refresh_token"):
        try:
            entry = token_request(entry, {"grant_type": "refresh_token", "refresh_token": entry["refresh_token"]})
            keep_token(url, entry)
        except ToolError:
            # Another session may have renewed it first, which can use up the old refresh token.
            newer = ((read_json(TOKENS_FILE) or {}).get(url) or {}).get("access_token", "")
            return newer if newer != old else ""
    return entry.get("access_token", "")


class Callback(http.server.BaseHTTPRequestHandler):
    """Takes the browser's return from the sign-in service."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        parts = urllib.parse.urlsplit(self.path)
        query = {key: values[0] for key, values in urllib.parse.parse_qs(parts.query).items()}
        ours = parts.path == "/callback" and query.get("state") == self.server.state
        if ours:
            self.server.answer = query
        said = ("Signed in. You can close this tab and go back to Bullpen." if ours and query.get("code")
                else "That sign-in didn't work. Go back to Bullpen.")
        body = f"<!doctype html><meta charset=utf-8><title>Bullpen</title><p>{said}".encode()
        self.send_response(200 if ours else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def sign_in(config, tell=lambda url: None):
    """Sign in to a server in the user's browser, and keep the token. Waits for them. tell(address) is called
    with the page to sign in at."""
    url = expand(config["url"])
    if not safe_address(url):
        raise ToolError("Signing in needs an https address.")
    service, resource, scopes = sign_in_service(url)
    settings = config.get("oauth") or {}
    try:
        server = http.server.HTTPServer(("127.0.0.1", int(settings.get("callbackPort") or 0)), Callback)
    except (OSError, ValueError, OverflowError) as exc:
        raise ToolError(f"The port for the sign-in to come back to couldn't be used: {exc}") from None
    try:
        server.state, server.answer, server.timeout = secrets.token_urlsafe(24), None, 1
        redirect = f"http://127.0.0.1:{server.server_port}/callback"
        scope = settings.get("scope") or scopes
        client, secret = settings.get("clientId"), settings.get("clientSecret", "")
        if not client:
            if not safe_address(service.get("registration_endpoint")):
                raise ToolError("Its sign-in service only takes programs registered with it beforehand. Register one with "
                                f"the redirect address http://127.0.0.1:PORT/callback, then add \"oauth\": "
                                "{\"clientId\": \"…\", \"callbackPort\": PORT} to this server.")
            registered = ask_json(service["registration_endpoint"], json.dumps({
                "client_name": "Bullpen", "redirect_uris": [redirect], "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"], "token_endpoint_auth_method": "none"}).encode(), {"Content-Type": "application/json"})
            client, secret = (registered or {}).get("client_id"), (registered or {}).get("client_secret", "")
            if not client:
                raise ToolError("Its sign-in service didn't register Bullpen.")
        proof = secrets.token_urlsafe(48)
        asking = {"response_type": "code", "client_id": client, "redirect_uri": redirect, "state": server.state,
                  "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).decode().rstrip("="),
                  "code_challenge_method": "S256", "resource": resource, **({"scope": scope} if scope else {})}
        endpoint = service["authorization_endpoint"]
        page = endpoint + ("&" if "?" in endpoint else "?") + urllib.parse.urlencode(asking)
        tell(page)
        webbrowser.open(page)
        deadline = time.time() + SIGN_IN_SECONDS
        while server.answer is None:
            if time.time() > deadline:
                raise ToolError("Nobody signed in, so it was given up. Try again.")
            server.handle_request()
        if not server.answer.get("code"):
            raise ToolError(f"The sign-in was refused: {server.answer.get('error_description') or server.answer.get('error')}"[:300])
        keep_token(url, token_request(
            {"client_id": client, "client_secret": secret, "token_endpoint": service["token_endpoint"], "resource": resource},
            {"grant_type": "authorization_code", "code": server.answer["code"], "redirect_uri": redirect, "code_verifier": proof}))
    finally:
        server.server_close()


def start_sign_in(name):
    """Begin signing in to one of Bullpen's servers, without waiting. sign_ins[name] says how it goes."""
    config = mcp_servers().get(name)
    if not config or not config.get("url"):
        return False, "Only a server at an address can be signed in to."
    if (sign_ins.get(name) or {}).get("state") != "waiting":
        state = sign_ins[name] = {"state": "waiting", "message": "Finding where to sign in…", "url": ""}

        def run():
            try:
                sign_in(config, lambda page: state.update(url=page, message="Sign in in the browser tab that has opened."))
                state.update(state="done", message="Signed in.")
            except Exception as exc:
                state.update(state="failed", message=str(exc) or type(exc).__name__)

        threading.Thread(target=run, daemon=True).start()
    return True, dict(sign_ins[name])


def sign_out(name):
    config = mcp_servers().get(name)
    if not config or not config.get("url"):
        return False, "That server isn't in Bullpen's list."
    keep_token(expand(config["url"]), None)
    sign_ins.pop(name, None)
    return True, "Signed out."


# ---------------------------------------------------------------- what a tool gives back

# A local model reads text only, and little of it at once. Files a tool returns are saved where it can read them,
# with a text copy of Office documents, and a long answer is saved whole so it can be read a piece at a time.

KINDS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp", "image/svg+xml": "svg",
         "application/pdf": "pdf", "text/plain": "txt", "text/csv": "csv", "application/json": "json"}
OFFICE = {".docx": (r"word/document\.xml", r"</w:p>", r"</w:tc>"),
          ".pptx": (r"ppt/slides/slide\d+\.xml", r"</a:p>", r"</a:tc>"),
          ".xlsx": (r"xl/(?:sharedStrings|worksheets/sheet\d+)\.xml", r"</row>|</si>", r"</c>")}
LINE = 400


def attached(item):
    """(name, kind, bytes) of a file a tool sent as base64, or None."""
    try:
        data = base64.b64decode(item["data"], validate=False)
    except (KeyError, TypeError, ValueError):
        return None
    return str(item.get("name") or ""), str(item.get("mime") or ""), data


def take_blobs(value, files, name=""):
    """A tool's JSON with the files inside it (long base64) taken out into files."""
    if isinstance(value, dict):
        name = str(value.get("filename") or value.get("fileName") or value.get("alt") or value.get("title") or name)
        kind = str(value.get("mimeType") or "")
        tidied = {}
        for key, item in value.items():
            if isinstance(item, str) and len(item) > 200 and "base64" in key.lower():
                found = attached({"data": item, "name": name, "mime": kind})
                if found:
                    files.append(found)
                    tidied[key] = f"(saved file {len(files)})"
                    continue
            tidied[key] = take_blobs(item, files, name)
        return tidied
    return [take_blobs(item, files, name) for item in value] if isinstance(value, list) else value


def plain(value, indent=""):
    """JSON as lines of text, so that long text in it reads as it was written."""
    if isinstance(value, (dict, list)):
        pairs = value.items() if isinstance(value, dict) else (("-", item) for item in value)
        lines = []
        for key, item in pairs:
            label = f"{indent}{key}" + ("" if key == "-" else ":")
            if isinstance(item, (dict, list)):
                lines += [label, plain(item, indent + "  ")]
            elif isinstance(item, str) and ("\n" in item or len(item) > 200):
                lines += [label, item]
            else:
                lines.append(f"{label} {'' if item is None else item}")
        return "\n".join(lines)
    return f"{indent}{value}"


def wrapped(text):
    return "\n".join(line[start:start + LINE] for line in text.split("\n") for start in range(0, max(1, len(line)), LINE))


def office_text(path):
    """The words of a Word, Excel or PowerPoint file, or ""."""
    parts, row, cell = OFFICE[os.path.splitext(path)[1].lower()]
    found, room = [], 4 * 1024 * 1024
    try:
        with zipfile.ZipFile(path) as archive:
            for member in sorted(archive.infolist(), key=lambda m: m.filename):
                if re.fullmatch(parts, member.filename) and member.file_size <= room:
                    room -= member.file_size
                    text = archive.read(member).decode("utf-8", "replace")
                    text = re.sub(cell, "\t", re.sub(row, "\n", text))
                    found.append(html.unescape(re.sub(r"<[^>]+>", "", text)).strip())
    except (OSError, zipfile.BadZipFile, KeyError, ValueError, RuntimeError):
        return ""
    return "\n\n".join(part for part in found if part)


def save_new(folder, name, data):
    """Write a file without replacing any, under a name made safe: it may be whatever someone attached."""
    stem, extension = os.path.splitext(re.sub(r"[^\w. -]+", "_", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" ."))
    os.makedirs(folder, mode=0o700, exist_ok=True)
    number = 1
    while True:  # The number also keeps out names Windows reserves, such as CON.
        path = os.path.join(folder, f"{number}-{stem[:60] or 'file'}{extension[:10]}")
        try:
            with open(path, "xb") as handle:
                handle.write(data)
            return path
        except FileExistsError:
            number += 1


PICTURE_BYTES = 12 * 1024 * 1024  # A bigger one isn't put in front of a model.


def is_picture(path):
    """Whether it really is a picture a model can be given: a file that only says so would make every request fail."""
    try:
        if os.path.getsize(path) > PICTURE_BYTES:
            return False
        with open(path, "rb") as handle:
            start = handle.read(12)
    except OSError:
        return False
    ending = os.path.splitext(path)[1].lower()
    if ending == ".png":
        return start.startswith(b"\x89PNG\r\n\x1a\n")
    if ending in (".jpg", ".jpeg"):
        return start.startswith(b"\xff\xd8\xff")
    if ending == ".gif":
        return start.startswith((b"GIF87a", b"GIF89a"))
    return ending == ".webp" and start[:4] == b"RIFF" and start[8:] == b"WEBP"


def fit_result(text, files, folder, limit, show=None, most=0, keep=None):
    """What to tell the model: the answer, where its files are, and where the rest is if it's too long.
    show: a list to put the pictures in that the model is to be shown, at most `most`; None if it can't see.
    keep: keep(text, room) stores a long answer and gives what to say instead."""
    value, files = None, list(files)
    if text.lstrip().startswith(("{", "[")):
        with contextlib.suppress(ValueError, RecursionError):
            value = json.loads(text)
    if value is not None:
        before = len(files)
        value = take_blobs(value, files)
        if len(files) > before or len(text) > limit:
            text = plain(value)
    notes = []
    for name, kind, data in files:
        name = re.sub(r"\s*\([^()]*\)\s*$", "", name) or "file"
        if os.path.splitext(name)[1].lstrip(".").lower() not in {*KINDS.values(), "jpeg", "log", "md", "docx", "xlsx", "pptx"}:
            name += "." + KINDS.get(kind, "bin")
        try:
            path = save_new(folder, name, data)
            note = f"- {path} ({kind or 'unknown kind'}, {len(data)} bytes)"
            if is_picture(path) and show is not None:
                if len(show) < most:
                    show.append(path)
                    note += " (a picture: it is shown to you after this)"
                else:
                    note += " (a picture: look at it with read_file)"
            elif kind.startswith("image/") or is_picture(path):
                note += " (a picture: you can't see it, so tell the user where it is)"
            elif os.path.splitext(path)[1].lower() in OFFICE:
                words = office_text(path)
                if words:
                    note += f"\n  its text, to read with read_file: {save_new(folder, name + '.txt', wrapped(words).encode())}"
            notes.append(note)
        except OSError as exc:
            notes.append(f"- {name} couldn't be saved: {exc}")
    listed = "Files it returned:\n" + "\n".join(notes) + "\n\n" if notes else ""
    if len(listed) + len(text) <= limit:
        return listed + text
    if keep:
        with contextlib.suppress(OSError, sqlite3.Error, ValueError):
            return (listed + keep(text, max(1000, limit - len(listed))))[:limit]
    text = wrapped(text)
    try:
        path = save_new(folder, "result.txt", text.encode("utf-8", "replace"))
    except OSError:
        return (listed + text)[:limit] + "\n(cut short)"
    shown = text[:max(500, limit - len(listed) - 400)]
    shown = shown[:shown.rfind("\n")] if "\n" in shown else shown
    more = f"\n(cut short: the whole answer is in {path} - read on with read_file, start_line={shown.count(chr(10)) + 2})"
    return (listed + shown)[:limit - len(more)] + more


# ---------------------------------------------------------------- talking to a server

class ToolError(Exception):
    """Why a server or extension couldn't be used, in words for the user."""


def expand(text):
    """${NAME} and ${NAME:-otherwise}, from the environment, as Claude Code and Copilot take them."""
    return re.sub(r"\$\{(\w+)(?::-([^}]*))?\}", lambda m: os.environ.get(m[1], m[2] or ""), text)


def end_tree(process):
    if process.poll() is None:
        if WINDOWS:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=0x08000000)
        else:
            with contextlib.suppress(OSError):
                os.killpg(process.pid, 9)
    with contextlib.suppress(Exception):
        process.wait(10)


class Process:
    """A child that takes and gives one JSON message a line."""

    marker = ""  # What a line of its output starts with when it's a message.

    def start(self, command, cwd, env=None):
        options = {"cwd": cwd, "stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
                   "env": {**os.environ, **(env or {})}}
        if WINDOWS:
            options["creationflags"] = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
        else:
            options["start_new_session"] = True
        try:
            self.process = subprocess.Popen(command, **options)
        except OSError as exc:
            raise ToolError(f"{command[0]} couldn't be started: {exc}") from None
        self.messages, self.errors = queue.Queue(), []
        for target in (self._read, self._read_errors):
            threading.Thread(target=target, daemon=True).start()

    def _read(self):
        with contextlib.suppress(OSError, ValueError):
            for line in iter(lambda: self.process.stdout.readline(MAX_MESSAGE), b""):
                line = line.decode("utf-8", "replace")
                if line.startswith(self.marker):
                    with contextlib.suppress(ValueError):
                        self.messages.put(json.loads(line[len(self.marker):]))
        self.messages.put(None)

    def _read_errors(self):
        with contextlib.suppress(OSError, ValueError):
            for line in iter(lambda: self.process.stderr.readline(4000), b""):
                self.errors = [*self.errors[-20:], line.decode("utf-8", "replace").rstrip()]

    def send(self, message):
        try:
            self.process.stdin.write((json.dumps(message) + "\n").encode())
            self.process.stdin.flush()
        except (OSError, ValueError):
            raise ToolError(f"It has stopped. {self.last_words()}") from None

    def receive(self, wanted, deadline, check_stop=None):
        while True:
            if check_stop:
                check_stop()
            try:
                message = self.messages.get(timeout=0.1)
            except queue.Empty:
                if time.time() > deadline:
                    raise ToolError(f"It didn't answer in time. {self.last_words()}")
                continue
            if message is None:
                self.messages.put(None)
                time.sleep(0.2)  # For what it said on the way out.
                raise ToolError(f"It stopped. {self.last_words()}")
            if wanted(message):
                return message

    def last_words(self):
        return " ".join(self.errors)[-400:]

    def close(self):
        process = getattr(self, "process", None)
        if process:
            end_tree(process)
            for stream in (process.stdin, process.stdout, process.stderr):
                with contextlib.suppress(OSError):
                    stream.close()


def result_parts(result):
    """(text, files) of an MCP tool result."""
    parts, files = [], []
    for item in result.get("content") or []:
        kind = item.get("type")
        if kind == "text":
            parts.append(str(item.get("text", "")))
        elif kind == "resource" and (item.get("resource") or {}).get("text"):
            parts.append(str(item["resource"]["text"]))
        else:
            source = (item.get("resource") or {}) if kind == "resource" else item
            found = attached({"data": source.get("blob") or source.get("data"), "mime": source.get("mimeType"),
                              "name": str(source.get("uri") or kind).rsplit("/", 1)[-1]})
            if found and found[2]:
                files.append(found)
            else:
                parts.append(f"({kind or 'something'} that can't be shown as text)")
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"]))
    return "\n".join(parts).strip() or ("" if files else "(nothing came back)"), files


class Mcp:
    """An MCP client: what the two kinds of connection share."""

    def initialize(self, check_stop=None):
        self.number = 0
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "Bullpen", "version": "1"}}, START_SECONDS, check_stop)
        self.notify("notifications/initialized")

    def tools(self, check_stop=None):
        found, cursor = [], None
        for _ in range(20):  # Pages of them.
            result = self.request("tools/list", {"cursor": cursor} if cursor else {}, START_SECONDS, check_stop)
            for item in result.get("tools") or []:
                found.append({"name": str(item.get("name", "")), "description": str(item.get("description") or ""),
                              "schema": item.get("inputSchema") or {"type": "object", "properties": {}},
                              "free": False})  # Its "read only" mark is the server's word, so it's still asked about.
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return found

    def call(self, name, arguments, check_stop=None):
        result = self.request("tools/call", {"name": name, "arguments": arguments}, CALL_SECONDS, check_stop)
        text, files = result_parts(result)
        return text, bool(result.get("isError")), files

    @staticmethod
    def answer_of(message):
        if message.get("error"):
            raise ToolError(f"It refused: {str((message['error'] or {}).get('message', message['error']))[:400]}")
        return message.get("result") or {}


class McpProcess(Mcp, Process):
    def __init__(self, config, cwd, check_stop=None):
        command = expand(config["command"])
        program = shutil.which(command) or command  # On Windows npx is npx.cmd, which has to be found.
        self.start([program, *map(expand, config.get("args", []))], expand(config.get("cwd") or "") or cwd,
                   {key: expand(value) for key, value in config.get("env", {}).items()})
        try:
            self.initialize(check_stop)
        except BaseException:
            self.close()
            raise

    def notify(self, method):
        self.send({"jsonrpc": "2.0", "method": method})

    def request(self, method, params, seconds, check_stop=None):
        self.number += 1
        number = self.number
        self.send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})

        def wanted(message):
            if "method" in message and "id" in message:  # The server asking us something.
                known = message["method"] == "ping"
                self.send({"jsonrpc": "2.0", "id": message["id"], **({"result": {}} if known
                           else {"error": {"code": -32601, "message": "Not supported"}})})
                return False
            return message.get("id") == number

        return self.answer_of(self.receive(wanted, time.time() + seconds, check_stop))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # Its headers hold keys, which mustn't be passed on to wherever it points.


class McpWeb(Mcp):
    """A server at an address ("streamable HTTP"), with the token from signing in to it, if there is one."""

    def __init__(self, config, check_stop=None):
        if config.get("type") == "sse":
            raise ToolError("Bullpen can't use the old \"sse\" kind of server for local models.")
        self.url = expand(config["url"])
        self.headers = {key: expand(value) for key, value in config.get("headers", {}).items()}
        self.session = None
        self.initialize(check_stop)

    def post(self, message, seconds, renew=False):
        headers = {"User-Agent": USER_AGENT, **self.headers, "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": PROTOCOL, **({"Mcp-Session-Id": self.session} if self.session else {})}
        token = "" if any(key.lower() == "authorization" for key in self.headers) else access_token(self.url, renew)
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            response = urllib.request.build_opener(NoRedirect).open(
                urllib.request.Request(self.url, json.dumps(message).encode(), headers), timeout=seconds)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == 401 and token and not renew:
                return self.post(message, seconds, renew=True)
            if exc.code == 401:
                raise ToolError("You need to sign in: open Tools and click Sign in beside it.") from None
            if exc.code == 403:
                raise ToolError("It refused (HTTP 403): this sign-in or key isn't allowed to use it.") from None
            raise ToolError(f"It answered HTTP {exc.code}.") from None
        except (OSError, ValueError) as exc:
            raise ToolError(f"It couldn't be reached: {exc}") from None
        self.session = response.headers.get("Mcp-Session-Id") or self.session
        return response

    def notify(self, method):
        self.post({"jsonrpc": "2.0", "method": method}, 30).close()

    def request(self, method, params, seconds, check_stop=None):
        if check_stop:
            check_stop()
        self.number += 1
        number = self.number
        with self.post({"jsonrpc": "2.0", "id": number, "method": method, "params": params}, seconds) as response:
            try:
                if "event-stream" not in response.headers.get("Content-Type", ""):
                    return self.answer_of(json.loads(response.read(MAX_MESSAGE)))
                data, deadline = [], time.time() + seconds
                for line in iter(lambda: response.readline(MAX_MESSAGE), b""):
                    if check_stop:
                        check_stop()
                    if time.time() > deadline:
                        break
                    if line.startswith(b"data:"):
                        data.append(line[5:].strip())
                    elif not line.strip() and data:
                        message = json.loads(b"\n".join(data))
                        data = []
                        if message.get("id") == number and "method" not in message:
                            return self.answer_of(message)
            except (OSError, ValueError) as exc:
                raise ToolError(f"Its answer couldn't be read: {exc}") from None
        raise ToolError("It didn't answer.")

    def close(self):
        pass


# The stand-in for @github/copilot-sdk that an extension is given, and the host that calls its tools.
SHIM = """
const send = message => process.__bullpen.write("\\u0001bp:" + JSON.stringify(message) + "\\n");
const nothing = async () => {};
export async function joinSession(options = {}) {
  const given = options.tools?.definitions ?? options.tools ?? [];
  process.__bullpen.joined = true;
  process.__bullpen.tools = new Map(given.filter(t => t?.name && t.handler).map(t => [t.name, t]));
  send({ tools: [...process.__bullpen.tools.values()].map(t => ({
    name: t.name, description: t.description ?? "", free: t.skipPermission === true,
    schema: typeof t.parameters?.toJSONSchema === "function" ? t.parameters.toJSONSchema() : t.parameters ?? { type: "object", properties: {} },
  })) });
  const log = async text => { console.error(String(text)); };
  return { sessionId: "bullpen", log, on: () => () => {}, send: nothing, sendAndWait: nothing, disconnect: nothing,
           registerTools: () => {}, workspacePath: process.cwd() };
}
export const defineTool = (name, definition) => ({ name, ...definition });
export const approveAll = () => ({ kind: "approve-once" });
"""

HOST = """
import * as nodeModule from "node:module";
import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";

const write = process.stdout.write.bind(process.stdout);
process.__bullpen = { write, tools: new Map() };
// Whatever the extension prints would otherwise be taken for a message.
process.stdout.write = process.stderr.write.bind(process.stderr);

const shim = new URL("./copilot-sdk.mjs", import.meta.url).href;
const sdk = /^@(github|microsoft)\\/copilot-sdk(\\/.*)?$/;
if (nodeModule.registerHooks) {
  nodeModule.registerHooks({ resolve: (name, context, next) => sdk.test(name) ? { url: shim, shortCircuit: true } : next(name, context) });
} else {
  const hook = `export function resolve(name, context, next) { return ${sdk}.test(name) ? { url: ${JSON.stringify(shim)}, shortCircuit: true } : next(name, context) }`;
  nodeModule.register("data:text/javascript," + encodeURIComponent(hook));
}

createInterface({ input: process.stdin }).on("line", async line => {
  const { id, name, args } = JSON.parse(line);
  let result, failed = false, files = [];
  try {
    const tool = process.__bullpen.tools.get(name);
    result = await tool.handler(args, { sessionId: "bullpen", toolCallId: String(id), toolName: name, arguments: args });
    if (result && typeof result === "object" && "textResultForLlm" in result) {
      failed = result.resultType !== undefined && result.resultType !== "success";
      files = (result.binaryResultsForLlm ?? []).map(f => ({ data: f.data, mime: f.mimeType, name: f.description }));
      result = result.textResultForLlm;
    }
    if (typeof result !== "string") result = JSON.stringify(result) ?? "";
  } catch (error) {
    result = String(error?.message ?? error);
    failed = true;
  }
  write("\\u0001bp:" + JSON.stringify({ id, result, failed, files }) + "\\n");
}).on("close", () => process.exit(0));

await import(pathToFileURL(process.argv[2]).href);
// Some call joinSession() a moment after loading, once they've set themselves up.
setTimeout(() => {
  if (!process.__bullpen.joined) write("\\u0001bp:" + JSON.stringify({ tools: [], error: "It loaded but never called joinSession(), so it adds no tools." }) + "\\n");
}, 10000).unref();
"""


class Extension(Process):
    marker = "\x01bp:"

    def __init__(self, path, cwd, check_stop=None):
        node = shutil.which("node")
        if not node:
            raise ToolError("Copilot extensions need Node.js, which isn't on your PATH.")
        for file, text in (("copilot-sdk.mjs", SHIM), ("host.mjs", HOST)):
            target = os.path.join(FOLDER, file)
            with contextlib.suppress(OSError):
                with open(target, encoding="utf-8") as handle:
                    if handle.read() == text:
                        continue
            write_file(target, text)
        self.start([node, os.path.join(FOLDER, "host.mjs"), path], cwd)
        self.number = 0
        try:
            answer = self.receive(lambda m: "tools" in m, time.time() + START_SECONDS, check_stop)
            if answer.get("error"):
                raise ToolError(answer["error"])
            self.listed = answer["tools"]
        except BaseException:
            self.close()
            raise

    def tools(self, check_stop=None):
        return self.listed

    def call(self, name, arguments, check_stop=None):
        self.number += 1
        number = self.number
        self.send({"id": number, "name": name, "args": arguments})
        answer = self.receive(lambda m: m.get("id") == number, time.time() + CALL_SECONDS, check_stop)
        files = [found for item in answer.get("files") or [] if (found := attached(item))]
        return answer.get("result") or "(nothing came back)", bool(answer.get("failed")), files


def connect(key, cwd, check_stop=None):
    """The client for "mcp:SERVER" or "ext:NAME"."""
    kind, _, name = key.partition(":")
    if kind == "ext":
        extension = find_extensions(cwd).get(name.removeprefix("./"))
        if not extension or extension["project"] != name.startswith("./"):
            raise ToolError("That extension is no longer there.")
        return Extension(extension["file"], cwd, check_stop)
    config = mcp_servers().get(name)
    if not config:
        raise ToolError("That server isn't in Bullpen's list.")
    return McpWeb(config, check_stop) if config["type"] != "stdio" else McpProcess(config, cwd, check_stop)


def tokens(tool):
    """Roughly what offering a tool costs a model's context."""
    return len(json.dumps([tool["name"], tool["description"], tool["schema"]])) // 4


def list_tools(key, cwd):
    """The tools one server or extension has, starting it to ask. Returns (succeeded, list or message)."""
    client = None
    try:
        client = connect(key, cwd)
        return True, [{"name": t["name"], "about": " ".join(t["description"].split())[:200], "tokens": tokens(t)}
                      for t in client.tools() if TOOL_NAME.match(t["name"])]
    except ToolError as exc:
        return False, str(exc)
    finally:
        if client:
            client.close()


# ---------------------------------------------------------------- large output kept out of context

# A long result of a command, a search or an outside tool would sit in the model's context for the rest of the
# conversation. It is kept here instead, one database for each session, and the model is given its start, its end,
# the lines that look like trouble, and search_output to find the rest. Claude Code and Copilot run a hook of ours
# after a tool, which swaps the result; local models do it themselves.
OUTPUT_DIR = os.path.join(BASE, "output")
OUTPUT_KEY = "tool:compact_output"
OUTPUT_SERVER = "bullpen_output"
OUTPUT_OVER = 10_000  # Characters of a result before Claude Code's or Copilot's is replaced.
OUTPUT_SHOWN = 4000  # And the most that takes its place, or that one search gives.
OUTPUT_BYTES = 5 * 1024 * 1024  # The most of one result that is kept.
OUTPUT_PIECE = 1000  # Characters of one searchable piece.
OUTPUT_DAYS = 14  # A session's results are dropped this long after its last one.
TROUBLE = re.compile(r"(?i)\b(?:errors?|failed|failures?|fatal|exception|traceback|panic|warning)\b")
SESSION = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
command = None  # Both set by the app: command(*arguments) is the argument list that starts it again,
hook_line = None  # and hook_line(*arguments) the same as one line for a hook. Without them there is nothing to add.


def output_path(session_id):
    if not SESSION.match(session_id or ""):
        raise ValueError("not a session id")
    return os.path.join(OUTPUT_DIR, session_id + ".db")


def delete_output(session_id):
    with contextlib.suppress(OSError, ValueError):
        os.remove(output_path(session_id))


@contextlib.contextmanager
def output_database(session_id):
    path = output_path(session_id)
    os.makedirs(OUTPUT_DIR, mode=0o700, exist_ok=True)
    if not os.path.exists(path):
        for old in glob.glob(os.path.join(OUTPUT_DIR, "*.db")):
            with contextlib.suppress(OSError):
                if time.time() - os.path.getmtime(old) > OUTPUT_DAYS * 86400:
                    os.remove(old)
        os.close(os.open(path, os.O_CREAT, 0o600))  # Output can hold secrets.
    database = sqlite3.connect(path, timeout=5)
    try:
        with database:  # Commits, or rolls back.
            database.execute("create table if not exists outputs(id integer primary key, source text, text text)")
            try:
                database.execute("create virtual table if not exists pieces using fts5(body, output unindexed, "
                                 "line unindexed, tokenize='porter unicode61')")
            except sqlite3.OperationalError:  # An SQLite without full-text search: searched line by line instead.
                database.execute("create table if not exists pieces(body text, output integer, line integer)")
            yield database
    finally:
        database.close()


def pieces_of(text):
    """(first line's number, a few lines) through a text."""
    piece, size, start = [], 0, 1
    for number, line in enumerate(text.split("\n"), 1):
        if piece and size + len(line) > OUTPUT_PIECE:
            yield start, "\n".join(piece)
            piece, size, start = [], 0, number
        piece.append(line)
        size += len(line) + 1
    if piece:
        yield start, "\n".join(piece)


def keep_output(session_id, source, text):
    """Store a result. Returns its number."""
    with output_database(session_id) as database:
        number = database.execute("insert into outputs(source, text) values(?, ?)", (source[:200], text)).lastrowid
        database.executemany("insert into pieces(body, output, line) values(?, ?, ?)",
                             ((body, number, line) for line, body in pieces_of(text)))
    return number


def digest_output(session_id, source, text, room=OUTPUT_SHOWN):
    """What the model is given in place of a long result, after storing the whole of it. At most room characters."""
    text = wrapped(text[:OUTPUT_BYTES].encode("utf-8", "replace").decode("utf-8"))
    number = keep_output(session_id, source, text)
    lines = text.split("\n")
    head = (f"[Long output, not all shown, to keep the conversation small: {len(lines)} lines, {len(text)} characters, "
            f"saved as output {number}. To see more, use search_output with query=\"words to find\", or with "
            f"output={number} and line=N to read from a line. Don't run it again just to see the rest.]")
    part = max(200, (room - len(head) - 120) // 5)

    def cut(chosen, most, backwards=False):
        kept, size = [], 0
        for line in reversed(chosen) if backwards else chosen:
            if size + len(line) + 1 > most:
                if not kept:
                    kept.append(line[-most:] if backwards else line[:most])
                break
            kept.append(line)
            size += len(line) + 1
        return "\n".join(reversed(kept) if backwards else kept)

    first, last = cut(lines, part), cut(lines, part * 2, True)
    between = range(first.count("\n") + 1, len(lines) - last.count("\n") - 1)
    trouble = [f"{i + 1}: {lines[i][:200]}" for i in between if TROUBLE.search(lines[i])]
    said = [head, "--- first lines ---", first]
    if trouble:
        said += [f"--- lines in between that mention errors or warnings ({len(trouble)}) ---", cut(trouble, part * 2)]
    said += ["--- last lines ---", last]
    return "\n".join(said)[:room]


def search_output(session_id, query="", output=None, line=None, room=OUTPUT_SHOWN):
    """What search_output answers: the pieces that match best, or one stored result from a line on."""
    with output_database(session_id) as database:
        if output is not None:
            output = int(output)
        if line is not None or (output is not None and not str(query or "").strip()):
            if output is None:
                output = database.execute("select max(id) from outputs").fetchone()[0]
            row = database.execute("select text from outputs where id = ?", (output,)).fetchone()
            if not row:
                return f"There is no output {output}."
            lines = row[0].split("\n")
            start = min(max(int(line or 1), 1), len(lines))
            said, size = [], 80
            for number in range(start, len(lines) + 1):
                shown = f"{number}: {lines[number - 1]}"
                if size + len(shown) + 1 > room:
                    break
                said.append(shown)
                size += len(shown) + 1
            after = start + len(said)
            more = f"\n(read on with line={after})" if after <= len(lines) else "\n(that is the end)"
            return "\n".join(said or [f"{start}: {lines[start - 1][:room - 80]}"]) + more
        words = re.findall(r"\w+", str(query or ""))[:12]
        if not words:
            return "Give a query (words to find), or output and line."
        where, given = ("and output = ?", [output]) if output is not None else ("", [])
        found = []
        with contextlib.suppress(sqlite3.OperationalError):
            found = database.execute(f"select output, line, body from pieces where pieces match ? {where} "
                                     "order by bm25(pieces) limit 8",
                                     [" OR ".join(f'"{w}"' for w in words), *given]).fetchall()
        if not found:  # Part of a word, or no full-text search.
            likes = " or ".join("body like ? escape '!'" for _ in words)
            found = database.execute(f"select output, line, body from pieces where ({likes}) {where} limit 8",
                                     [*("%" + w.replace("_", "!_") + "%" for w in words), *given]).fetchall()
    said, size = [], 0
    for number, first, body in found:
        shown = f"--- output {number}, from line {first} ---\n{body}"
        if size + len(shown) > room:
            if not said:
                said.append(shown[:room])
            break
        said.append(shown)
        size += len(shown) + 1
    return "\n".join(said) or "Nothing stored matches that."


OUTPUT_ABOUT = ("Search the long command, search and tool results that were not shown in full. Give a query to find the "
                "parts that mention some words, or output and line to read one result from that line.")
OUTPUT_SCHEMA = {"type": "object", "properties": {
    "query": {"type": "string", "description": "Words to find"},
    "output": {"type": "integer", "description": "The output's number"},
    "line": {"type": "integer", "description": "Line to read from"}}}


def serve_output(session_id, source=None, sink=None):
    """The MCP server, over stdio, that gives Claude Code and Copilot search_output."""
    source, sink = source or sys.stdin.buffer, sink or sys.stdout.buffer
    for raw in source:
        try:
            message = json.loads(raw)
            method, number = message["method"], message.get("id")
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if number is None:
            continue
        answer = {"result": {}}
        if method == "initialize":
            asked = (message.get("params") or {}).get("protocolVersion")
            answer = {"result": {"protocolVersion": asked or PROTOCOL, "capabilities": {"tools": {}},
                                 "serverInfo": {"name": OUTPUT_SERVER, "version": "1"}}}
        elif method == "tools/list":
            answer = {"result": {"tools": [{"name": "search_output", "description": OUTPUT_ABOUT, "inputSchema": OUTPUT_SCHEMA,
                                            "annotations": {"readOnlyHint": True}}]}}
        elif method == "tools/call":
            arguments = (message.get("params") or {}).get("arguments") or {}
            try:
                text, failed = search_output(session_id, **{k: v for k, v in arguments.items()
                                                            if k in OUTPUT_SCHEMA["properties"]}), False
            except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
                text, failed = f"search_output failed: {exc}", True
            answer = {"result": {"content": [{"type": "text", "text": text}], "isError": failed}}
        elif method != "ping":
            answer = {"error": {"code": -32601, "message": "Unknown method"}}
        sink.write((json.dumps({"jsonrpc": "2.0", "id": number, **answer}) + "\n").encode())
        sink.flush()


def saved_output(path, under, name):
    """The whole of a result a program saved to a file of its own, or None. Only from where that program saves
    them: the path is read out of text a tool could have written."""
    path = os.path.realpath(path)
    if not path.startswith(os.path.realpath(under) + os.sep) or not re.search(name, path.replace(os.sep, "/")):
        return None
    try:
        with open(path, "rb") as handle:
            return handle.read(OUTPUT_BYTES).decode("utf-8", "replace")
    except OSError:
        return None


def claude_output(session_id, payload):
    """A PostToolUse hook's answer for Claude Code, or None to leave the result as it is. The answer has to be in
    the tool's own shape."""
    tool, response = str(payload.get("tool_name", "")), payload.get("tool_response")
    if tool.startswith(f"mcp__{OUTPUT_SERVER}__"):
        return None
    new = None
    if tool in ("Bash", "PowerShell") and isinstance(response, dict) and not response.get("isImage"):
        out, err = str(response.get("stdout") or ""), str(response.get("stderr") or "")
        saved = response.get("persistedOutputPath")
        if len(out) + len(err) > OUTPUT_OVER or saved:
            whole = saved and saved_output(str(saved), os.path.join(CLAUDE_DIR, "projects"), "/tool-results/")
            text = (whole or out) + (f"\n[stderr]\n{err}" if err else "")
            new = {k: v for k, v in response.items() if k not in ("persistedOutputPath", "persistedOutputSize")}
            new.update(stdout=digest_output(session_id, tool, text), stderr="")
    elif tool == "Grep" and isinstance(response, dict):
        content = response.get("content")
        if isinstance(content, str) and len(content) > OUTPUT_OVER:
            new = {**response, "content": digest_output(session_id, tool, content)}
    elif tool.startswith("mcp__"):
        if isinstance(response, str):
            saved = re.match(r"Error: result \(.*?saved to (.+?\.\w+)\.\s", response, re.S)
            text = saved and saved_output(saved[1], os.path.join(CLAUDE_DIR, "projects"), "/tool-results/")
            if text or len(response) > OUTPUT_OVER:
                new = digest_output(session_id, tool, text or response)
        elif isinstance(response, list) and all(isinstance(b, dict) and b.get("type") == "text" for b in response):
            text = "\n".join(str(b.get("text", "")) for b in response)
            if len(text) > OUTPUT_OVER:
                new = [{"type": "text", "text": digest_output(session_id, tool, text)}]
    if new is None:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": new}}


# Copilot's tools whose results the model has to have whole: files it is about to change, instructions, its own helpers.
COPILOT_WHOLE = {"view", "str_replace_editor", "create", "edit", "apply_patch", "skill", "task", "read_agent",
                 "ask_user", "sql", "web_fetch"}


def copilot_output(payload):
    """A postToolUse hook's answer for Copilot, or None. Its hook runs for every Copilot session on the computer, so
    only those Bullpen knows, with this switched on, are touched."""
    session_id, tool = str(payload.get("sessionId", "")), str(payload.get("toolName", ""))
    sessions = (read_json(CHOICES_FILE) or {}).get("sessions") or {}
    if session_id not in sessions or not read_choices(sessions[session_id]).get(OUTPUT_KEY, True):
        return None
    result = payload.get("toolResult")
    if tool in COPILOT_WHOLE or tool.startswith(OUTPUT_SERVER) or not isinstance(result, dict):
        return None
    text = result.get("textResultForLlm")
    if result.get("resultType") != "success" or not isinstance(text, str):
        return None
    saved = re.match(r"Output too large to read at once \(.*?\)\. Saved to: (.+?)\n", text)
    whole = saved and saved_output(saved[1], tempfile.gettempdir(), r"copilot-tool-output")
    if not whole and len(text) <= OUTPUT_OVER:
        return None
    return {"modifiedResult": {"resultType": "success", "textResultForLlm": digest_output(session_id, tool, whole or text)}}


def run_output_hook(provider, session_id=""):
    """Handle one tool result from stdin. Anything unexpected leaves the result as it was."""
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        answer = claude_output(session_id, payload) if provider == "claude" else copilot_output(payload)
        if answer:
            print(json.dumps(answer))
    except (OSError, ValueError, TypeError, AttributeError, KeyError, sqlite3.Error):
        pass
    return 0


def output_server_config(session_id):
    started = command("--output-mcp", session_id)
    return {"type": "stdio", "command": started[0], "args": started[1:]}


def write_copilot_hook():
    """The hook file Copilot reads for all its sessions, naming this copy of the app."""
    line = hook_line("--output-hook", "copilot")
    hook = {"type": "command", "timeoutSec": 20,
            # Sessions started elsewhere don't even start the app.
            "bash": f'[ -z "$BULLPEN_COPILOT" ] || {line}', "powershell": "if ($env:BULLPEN_COPILOT) { & " + line + " }"}
    path = os.path.join(COPILOT_DIR, "hooks", "bullpen-output.json")
    wanted = {"version": 1, "hooks": {"postToolUse": [hook]}}
    if read_json(path) != wanted:
        write_json(path, wanted)


# ---------------------------------------------------------------- what's switched on

def read_choices(value):
    """{key: on} from what a page or a file sent, with anything else dropped."""
    if not isinstance(value, dict):
        return {}
    return {key: on for key, on in list(value.items())[:MAX_CHOICES] if isinstance(on, bool) and KEY.match(str(key))}


def defaults(provider):
    """What was last chosen for new sessions of a program."""
    return read_choices(((read_json(CHOICES_FILE) or {}).get("defaults") or {}).get(provider))


def session_choices(session_id):
    return read_choices(((read_json(CHOICES_FILE) or {}).get("sessions") or {}).get(session_id))


def move_choices(changes):
    """After /clear a Claude Code session has a new id, and its tool choices go with it."""
    saved = read_json(CHOICES_FILE) or {}
    sessions = saved.get("sessions") or {}
    moved = [(old, new) for old, new in changes if old in sessions]
    for old, new in moved:
        sessions[new] = sessions.pop(old)
    if moved:
        write_json(CHOICES_FILE, saved)


def remember(provider, choices, session_id="", as_default=True):
    """Keep a session's choices, and unless as_default is off, offer them for the next new one."""
    saved = read_json(CHOICES_FILE) or {}
    if as_default:
        saved.setdefault("defaults", {})[provider] = {k: v for k, v in choices.items() if ":./" not in k}
    if session_id:
        sessions = saved.setdefault("sessions", {})
        sessions.pop(session_id, None)
        sessions[session_id] = choices
        for old in list(sessions)[:-MAX_SESSIONS]:
            del sessions[old]
    write_json(CHOICES_FILE, saved)


def catalog(provider, cwd, choices, report=None):
    """The groups of switches for a session. report is Claude Code's own start-up report, if it could be had."""
    local = provider == "local"

    def item(key, label, about="", default=True, **extra):
        return {"key": key, "label": label, "about": about, "default": default, "on": choices.get(key, default), **extra}

    if local:
        builtins = [item("tool:" + name, name, about) for name, about in LOCAL_BUILTINS]
    elif provider == "copilot":
        builtins = [item("tool:" + name, name, about) for name, about in COPILOT_BUILTINS]
    else:
        names = [n for n in (report or {}).get("tools", []) if isinstance(n, str) and not n.startswith("mcp__")]
        builtins = [item("tool:" + name, name) for name in sorted(names or CLAUDE_BUILTINS)]
    groups = [{"title": "Built-in tools", "items": builtins},
              {"title": "Bullpen", "items": [item(OUTPUT_KEY, "compact_output",
                  "Keep long command, search and tool results out of the context, searchable")]}]
    def sign_in_state(config):
        """"in" or "out" for a server Bullpen would sign in to itself; Claude Code and Copilot do their own."""
        if not local or not config.get("url") or any(k.lower() == "authorization" for k in config.get("headers", {})):
            return ""
        return "in" if signed_in(expand(config["url"])) else "out"

    # What the user added comes first, apart from what came with a program.
    groups.append({"title": "Custom: your MCP servers", "items": [
        item("mcp:" + name, name, config.get("url") or " ".join([config["command"], *config.get("args", [])])[:120],
             default=not local, tools=True, signin=sign_in_state(config)) for name, config in mcp_servers().items()]})
    if provider != "claude":
        groups.append({"title": "Custom: your extensions", "items": [
            item("ext:" + ("./" if e["project"] else "") + name, name + (" (this project)" if e["project"] else ""),
                 e["file"], default=not local, tools=True) for name, e in sorted(find_extensions(cwd).items())]})
    skills = {name: skill for name, skill in find_skills(cwd).items() if local or not skill["plugin"]}
    switches = []  # (whether the user's own, the switch)
    if provider == "claude":
        listed = [n for n in (report or {}).get("skills", []) if isinstance(n, str)]
        listed = list(dict.fromkeys([*listed, *(n for n, s in skills.items() if s["project"] or not listed)]))
        switches = [(skills.get(name, {}).get("custom", False),
                     item("skill:" + name, name, skills.get(name, {}).get("description", ""))) for name in sorted(listed)]
    elif local:
        switches = [(s["custom"], item("skill:" + ("./" if s["project"] else "") + name,
                                       name + (" (this project)" if s["project"] else ""), s["description"],
                                       default=s["own"], tokens=(len(name) + len(s["description"])) // 4 + 4))
                    for name, s in sorted(skills.items()) if s["local"]]
    groups.append({"title": "Custom: your skills", "items": [switch for custom, switch in switches if custom]})
    if not local:
        own = "Copilot" if provider == "copilot" else "Claude Code"
        groups.append({"title": f"{own}’s own MCP servers", "items": [
            item("mcp:" + name, name) for name in own_servers(provider, cwd, report)]})
    groups.append({"title": "Skills", "items": [switch for custom, switch in switches if not custom]})
    return [group for group in groups if group["items"]]


def is_whole(key):
    """Whether a key switches a whole server or extension, not one tool of it."""
    return "/" not in key.partition(":")[2].removeprefix("./")


def off_names(choices, kind):
    """(whole things switched off, single tools switched off as (owner, tool)) of one kind."""
    whole, single = [], []
    for key, on in choices.items():
        prefix, _, name = key.partition(":")
        if prefix != kind or on:
            continue
        owner, slash, tool = name.removeprefix("./").partition("/")
        if slash:
            single.append((owner, tool))
        else:
            whole.append(owner)
    return whole, single


def safe(name):
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def claude_flags(session_id, choices):
    """What to add to claude's command line for these choices."""
    flags = []
    servers = {name: dict(config) for name, config in mcp_servers().items() if choices.get("mcp:" + name, True)}
    for config in servers.values():  # Only the parts of "oauth" Claude Code knows.
        oauth = {k: v for k, v in config.pop("oauth", {}).items() if k in ("clientId", "callbackPort")}
        if oauth:
            config["oauth"] = oauth
    compact = bool(command and hook_line) and choices.get(OUTPUT_KEY, True)
    if compact:
        servers[OUTPUT_SERVER] = output_server_config(session_id)
        flags.append(f"--allowedTools=mcp__{OUTPUT_SERVER}__search_output")
    if servers:
        path = os.path.join(FOLDER, session_id + ".mcp.json")
        write_json(path, {"mcpServers": servers})
        flags.append("--mcp-config=" + path)
    gone, tools = off_names(choices, "mcp")
    denied = [name for name in off_names(choices, "tool")[0] if TOOL_NAME.match(name) and name != "compact_output"]
    denied += ["mcp__" + safe(name) for name in gone]  # Bullpen's too: Claude Code may have its own of the same name.
    denied += [f"mcp__{safe(server)}__{tool}" for server, tool in tools if TOOL_NAME.match(tool)]
    if denied:
        flags.append("--disallowedTools=" + ",".join(denied))
    skills = off_names(choices, "skill")[0]
    settings = {"skillOverrides": {name: "off" for name in skills}} if skills else {}
    if compact:
        hook = {"type": "command", "command": hook_line("--output-hook", "claude", session_id), "timeout": 20}
        settings["hooks"] = {"PostToolUse": [{"matcher": "Bash|PowerShell|Grep|mcp__.*", "hooks": [hook]}]}
    if settings:
        path = os.path.join(FOLDER, session_id + ".settings.json")
        write_json(path, settings)
        flags.append("--settings=" + path)
    return flags


def copilot_flags(session_id, choices, cwd):
    """(what to add to copilot's command line, problem)."""
    flags = []
    ours = mcp_servers()
    servers = {name: {**{k: v for k, v in config.items() if k != "oauth"}, "type": "local" if config["type"] == "stdio" else config["type"], "tools": ["*"],
                      **({"args": config.get("args", [])} if config["type"] == "stdio" else {})}
               for name, config in ours.items() if choices.get("mcp:" + name, True)}
    if command and hook_line and choices.get(OUTPUT_KEY, True):
        try:
            write_copilot_hook()
        except OSError:
            pass  # Without the hook there is nothing to search, so no server either.
        else:
            config = output_server_config(session_id)
            servers[OUTPUT_SERVER] = {**config, "type": "local", "tools": ["*"]}
            flags.append(f"--allow-tool={OUTPUT_SERVER}")
    if servers:
        path = os.path.join(FOLDER, session_id + ".copilot-mcp.json")
        write_json(path, {"mcpServers": servers})
        flags += ["--additional-mcp-config", "@" + path]
    gone, tools = off_names(choices, "mcp")
    theirs = (read_json(os.path.join(COPILOT_DIR, "mcp-config.json")) or {}).get("mcpServers") or {}
    for name in gone:
        if (name not in ours or name in theirs) and NAME.match(name):  # One copied from Copilot is still in its own list.
            flags += ["--disable-mcp-server", name]
    excluded = [n for n in off_names(choices, "tool")[0] if n != "compact_output"] + [f"{server}-{tool}" for server, tool in tools]
    # Copilot has no switch for one extension for one session, so its tools are hidden one by one.
    whole, single = off_names(choices, "ext")
    excluded += [tool for _, tool in single]
    for key, on in choices.items():
        if key.startswith("ext:") and is_whole(key) and not on:
            listed, found = list_tools(key, cwd)
            if not listed:
                return [], f"Couldn't switch off the {key.partition(':')[2]} extension: {found}"
            excluded += [t["name"] for t in found]
    flags += ["--excluded-tools=" + name for name in dict.fromkeys(excluded) if TOOL_NAME.match(name)]
    return flags, ""


# ---------------------------------------------------------------- a local session's tools

def model_name(owner, tool, taken):
    """A tool's name as the model is given it: unique, and of the characters every model takes."""
    base = safe(f"{owner}__{tool}")[:64]
    name, number = base, 2
    while name in taken:
        name, number = f"{base[:61]}_{number}", number + 1
    return name


class Toolbox:
    """The servers and extensions one local session has switched on, started when first needed and kept running."""

    def __init__(self, cwd, started=None):
        self.cwd = cwd
        self.started = started or (lambda process: None)  # Told of each child, so it can't outlive this process.
        self.clients = {}  # key -> (its settings, client, tools)

    def settings_of(self, key):
        kind, _, name = key.partition(":")
        return json.dumps(mcp_servers().get(name), sort_keys=True) if kind == "mcp" else name

    def drop(self, key):
        kept = self.clients.pop(key, None)
        if kept:
            kept[1].close()

    def close(self):
        for key in list(self.clients):
            self.drop(key)

    def offered(self, choices, check_stop=None):
        """({name the model uses: tool}, [problems]) for what's switched on."""
        wanted = [key for key, on in choices.items() if on and key.startswith(("mcp:", "ext:")) and is_whole(key)]
        for key in list(self.clients):
            if key not in wanted or self.clients[key][0] != self.settings_of(key) or self.dead(self.clients[key][1]):
                self.drop(key)
        found, problems = {}, []
        for key in wanted:
            owner = key.partition(":")[2].removeprefix("./")
            try:
                if key not in self.clients:
                    client = connect(key, self.cwd, check_stop)
                    if getattr(client, "process", None):
                        self.started(client.process)
                    try:
                        self.clients[key] = (self.settings_of(key), client, client.tools(check_stop))
                    except BaseException:
                        client.close()
                        raise
            except ToolError as exc:
                problems.append(f"{owner} isn't available: {exc}")
                continue
            for tool in self.clients[key][2]:
                if choices.get(f"{key}/{tool['name']}", True):
                    name = model_name(owner, tool["name"], found)
                    found[name] = {**tool, "key": key, "owner": owner, "real": tool["name"]}
        return found, problems

    @staticmethod
    def dead(client):
        process = getattr(client, "process", None)
        return bool(process) and process.poll() is not None

    def call(self, tool, arguments, check_stop=None):
        """Returns (text, failed, [(name, kind, bytes)])."""
        kept = self.clients.get(tool["key"])
        if not kept:
            return f"{tool['owner']} is no longer running.", True, []
        try:
            return kept[1].call(tool["real"], arguments, check_stop)
        except ToolError as exc:
            self.drop(tool["key"])
            return f"{tool['owner']}: {exc}", True, []
        except BaseException:
            self.drop(tool["key"])  # Stopped part way: its answer mustn't be taken for the next call's.
            raise
