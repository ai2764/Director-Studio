"""Reuse verified native artifacts when possible, otherwise rebuild in this run."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess


def source_hash(path):
    # Pinned text inputs use the LF line endings stored in Git.
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def available(repo, pin, expected):
    if any(source_hash(f) != digest for f, digest in pin["sources"].items()):
        return False
    url = f"repos/{repo}/actions/runs/{pin['run']}"
    run = json.loads(subprocess.check_output(["gh", "api", url]))
    if (run["head_sha"] != pin["sha"] or run["head_repository"]["full_name"] != repo
            or run["conclusion"] != "success"):
        return False
    items = json.loads(subprocess.check_output(["gh", "api", url + "/artifacts"]))
    cutoff = datetime.now(timezone.utc) + timedelta(hours=6)
    return expected <= {a["name"] for a in items["artifacts"] if not a["expired"]
                        and datetime.fromisoformat(a["expires_at"].replace("Z", "+00:00")) > cutoff}


if __name__ == "__main__":
    pins = json.loads(Path(__file__).with_name("inputs.json").read_text())
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        for component, names in [("tela", {"tela-linux", "tela-windows"}), ("llama", {"llama-linux"})]:
            pin = pins[component]
            try:
                reuse = available(os.environ["GITHUB_REPOSITORY"], pin, names)
            except (OSError, subprocess.CalledProcessError, ValueError, KeyError) as error:
                print(f"Could not verify {component}: {error}")
                reuse = False
            print(f"{component}: " + (f"using run {pin['run']}" if reuse else "rebuilding"))
            print(f"{component}={pin['run'] if reuse else ''}", file=out)
