"""Put bullpen_local.py inside the app, for the Linux release, which is one file: bundle_local.py claude-monitor bullpen_local.py"""
import re
import sys

app, module = sys.argv[1], sys.argv[2]
with open(app, encoding="utf-8", newline="") as handle:
    source = handle.read()
with open(module, encoding="utf-8") as handle:
    code = handle.read()
inside = ('bullpen_local = __import__("types").ModuleType("bullpen_local")  # bullpen_local.py, put here for the single-file release.\n'
          'sys.modules["bullpen_local"] = bullpen_local\n'
          f'exec(compile({code!r}, "bullpen_local.py", "exec"), bullpen_local.__dict__)')
if "\r\n" in source:
    inside = inside.replace("\n", "\r\n")
bundled, count = re.subn(r"^import bullpen_local\b[^\r\n]*", lambda _: inside, source, flags=re.M)
if count != 1:
    sys.exit("The line importing bullpen_local wasn't found")
with open(app, "w", encoding="utf-8", newline="") as handle:
    handle.write(bundled)
print("bullpen_local.py is inside the app")
