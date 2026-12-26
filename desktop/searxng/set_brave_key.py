"""Puts the owner's Brave Search API key into the NAS SearXNG config and switches the engine on.

    C:\\FixerDesktop\\venv\\Scripts\\python.exe set_brave_key.py

The key is typed at a hidden prompt and goes straight to the NAS over SSH: it is never shown, logged, stored on
this PC or put in the repo. Run it again with a new key to replace it; type "off" to switch the engine off.
"""
import getpass
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fixer_secure as sec  # noqa: E402


def setting(env: str, key: str):
    """From the environment, or the sealed local.json. Never in this file: the repository is public."""
    if said := os.environ.get(env):
        return said
    try:
        return sec.load_settings(Path(os.environ.get("FIXER_HOME", r"C:\FixerDesktop")) / "local.json").get(key)
    except Exception:                                    # noqa: BLE001
        return None


def ssh() -> list[str]:
    said = setting("FIXER_NAS_SSH", "nas_ssh")
    words = said if isinstance(said, list) else [w.strip('"') for w in shlex.split(str(said or ""), posix=False)]
    if not words:
        sys.exit('Say where the NAS is first: "nas_ssh": ["-i", "<key file>", "<user>@<address>"] in local.json, or FIXER_NAS_SSH.')
    return ["ssh", *map(str, words)]


SSH = ssh()
FOLDER = setting("FIXER_SEARXNG_DIR", "searxng_dir")
if not FOLDER:
    sys.exit('Say where SearXNG is on the NAS first: "searxng_dir": "<folder>" in local.json, or FIXER_SEARXNG_DIR.')
CONF = shlex.quote(str(FOLDER).rstrip("/") + "/settings.yml")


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
