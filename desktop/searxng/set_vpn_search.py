"""Puts the second search server on the NAS: the one that searches through Fixer's VPN (searxng/vpn/).

Run it by hand on the computer Fixer runs on. It changes the NAS. It copies the NAS's own search settings, adds the way out
through this computer, and starts the two containers beside the search server that is there; that one is not touched. The
computer's home address is written into it, so the router should keep giving the computer the same one. Fixer reaches the new
server by its home IP address only, which is what is printed at the end. Nothing secret is
printed. Where the NAS is comes from "nas_ssh" and "searxng_dir" in local.json, as for set_brave_key.py."""
import os
import re
import shlex
import socket
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import fixer_secure as sec  # noqa: E402
import fixer_tunnel  # noqa: E402

ROOT = Path(os.environ.get("FIXER_HOME", r"D:\FixerDesktop"))


def setting(env: str, key: str):
    """From the environment, or the sealed local.json. Never in this file: the repository is public."""
    if said := os.environ.get(env):
        return said
    try:
        return sec.load_settings(ROOT / "local.json").get(key)
    except Exception:                                    # noqa: BLE001
        return None


def main() -> None:
    said = setting("FIXER_NAS_SSH", "nas_ssh")
    words = said if isinstance(said, list) else [w.strip('"') for w in shlex.split(str(said or ""), posix=False)]
    folder = setting("FIXER_SEARXNG_DIR", "searxng_dir")
    if not words or not folder:
        sys.exit('Say where the NAS and SearXNG are first: "nas_ssh" and "searxng_dir" in local.json.')
    ssh = ["ssh", *map(str, words)]
    base = str(folder).rstrip("/")

    def nas(cmd: str, data: str | None = None) -> str:
        r = subprocess.run(ssh + [cmd], input=data, capture_output=True, text=True, timeout=300)
        if r.returncode:
            sys.exit(f"NAS command failed: {r.stderr.strip()[-300:]}")
        return r.stdout

    nas_host = str(words[-1]).split("@")[-1]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((nas_host, 22))
        home, nas_address = s.getsockname()[0], s.getpeername()[0]
    if not sec.address_inside(home):
        sys.exit("This computer's address toward the NAS is not a home address; nothing changed.")
    port = int(setting("FIXER_SEARCH_DOOR_PORT", "search_door_port") or 8767)
    conf = nas(f"cat {shlex.quote(base + '/settings.yml')}")
    way = f'outgoing:\n  proxies:\n    "all://": "http://fixer:{fixer_tunnel.door_key(ROOT)}@relay:3128"\n'
    if re.search(r"(?m)^  proxies:", conf) or not re.search(r"(?m)^outgoing:\n", conf):
        sys.exit("The NAS's settings.yml is not as expected (no outgoing part, or it has a proxy already); nothing changed.")
    there = shlex.quote(base + "/vpn")
    nas(f"mkdir -p {there}")
    # The door's key stands in it: written for its owner only, then handed to the user the search server runs as in this
    # image (root, with no right to read another user's file).
    nas(f"rm -f {there}/settings.yml && umask 077 && cat > {there}/settings.yml && chmod 600 {there}/settings.yml",
        re.sub(r"(?m)^outgoing:\n", lambda _: way, conf, count=1))
    image = re.search(r"(?m)^\s+image:\s*(\S+)", (HERE / "vpn" / "docker-compose.yml").read_text(encoding="utf-8"))[1]
    nas(f"sudo -n /usr/local/bin/docker run --rm --network none --user 0:0 --entrypoint chown -v {there}:/v {image} 0:0 /v/settings.yml")
    for name in ("docker-compose.yml", "relay.py"):
        nas(f"cat > {there}/{name}", (HERE / "vpn" / name).read_text(encoding="utf-8"))
    nas(f"cat > {there}/.env", f"DOOR={home}:{port}\n")
    nas(f"cd {there} && sudo -n /usr/local/bin/docker compose -p searxng-vpn up -d")
    print(f"The VPN search server is up. In Fixer's settings, set VPN Search Server to http://{nas_address}:8889")


if __name__ == "__main__":
    main()
