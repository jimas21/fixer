"""Puts the owner's Brave Search API key into the NAS SearXNG config and switches the engine on.

    C:\\FixerDesktop\\venv\\Scripts\\python.exe set_brave_key.py

The key is typed at a hidden prompt and goes straight to the NAS over SSH: it is never shown, logged, stored on
this PC or put in the repo. Run it again with a new key to replace it; type "off" to switch the engine off.
"""
import getpass
import re
import subprocess
import sys

SSH = ["ssh", "-i", r"C:\Users\prosn\.ssh\nas_claude", "immortaldaul@10.0.0.130"]
CONF = "/volume2/docker/searxng/settings.yml"


def nas(cmd: str, data: str | None = None) -> str:
    r = subprocess.run(SSH + [cmd], input=data, capture_output=True, text=True, timeout=60)
    if r.returncode:
        sys.exit(f"NAS command failed: {r.stderr.strip()[-300:]}")
    return r.stdout


key = getpass.getpass("Brave Search API key (hidden; 'off' to switch it off): ").strip()
if not key:
    sys.exit("Nothing typed; nothing changed.")
conf = nas(f"cat {CONF}")
block = re.search(r"  - name: braveapi\n(?:    .*\n)+", conf)
if not block:
    sys.exit("The NAS config has no braveapi entry yet: deploy desktop/searxng/settings.yml first.")
if key.lower() == "off":
    new = re.sub(r"inactive: (true|false)", "inactive: true", block.group(0))
else:
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key):
        sys.exit("That doesn't look like a Brave API key; nothing changed.")
    new = re.sub(r'api_key: ".*"', f'api_key: "{key}"', block.group(0))
    new = re.sub(r"inactive: (true|false)", "inactive: false", new)
nas(f"cat > {CONF}", conf.replace(block.group(0), new))     # in place: the container mounts this one file
nas("sudo -n /usr/local/bin/docker restart searxng >/dev/null")
print("Brave Search API switched", "off." if key.lower() == "off" else "on. SearXNG restarted.")
