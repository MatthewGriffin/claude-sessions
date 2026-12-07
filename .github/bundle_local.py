"""Put the app's modules inside it, for the Linux release, which is one file:
bundle_local.py claude-monitor bullpen_tools.py bullpen_local.py (a module goes after any it imports)."""
import os
import re
import sys

app, modules = sys.argv[1], sys.argv[2:]
with open(app, encoding="utf-8", newline="") as handle:
    source = handle.read()
for module in modules:
    name = os.path.splitext(os.path.basename(module))[0]
    with open(module, encoding="utf-8") as handle:
        code = handle.read()
    inside = (f'{name} = __import__("types").ModuleType("{name}")  # {name}.py, put here for the single-file release.\n'
              f'sys.modules["{name}"] = {name}\n'
              f'exec(compile({code!r}, "{name}.py", "exec"), {name}.__dict__)')
    if "\r\n" in source:
        inside = inside.replace("\n", "\r\n")
    source, count = re.subn(rf"^import {name}\b[^\r\n]*", lambda _: inside, source, flags=re.M)
    if count != 1:
        sys.exit(f"The line importing {name} wasn't found")
with open(app, "w", encoding="utf-8", newline="") as handle:
    handle.write(source)
print(", ".join(modules) + " put inside the app")
