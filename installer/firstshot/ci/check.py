"""Resolve only explicitly pinned native builds from this repository."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time

repo = os.environ["GITHUB_REPOSITORY"]
pins = json.loads(Path(__file__).with_name("inputs.json").read_text())
platform = sys.argv[1]
for component in (["tela", "llama"] if platform == "linux" else ["tela"]):
    pin = pins[component]
    url = f"repos/{repo}/actions/runs/{pin['run']}"
    for _ in range(150):
        result = subprocess.run(["gh", "api", url], capture_output=True, text=True)
        if result.returncode:
            print(result.stderr)
            time.sleep(45)
            continue
        run = json.loads(result.stdout)
        if run["head_sha"] != pin["sha"] or run["head_repository"]["full_name"] != repo:
            raise SystemExit("Unexpected native build revision or repository")
        artifacts = json.loads(subprocess.check_output(["gh", "api", url+"/artifacts"]))["artifacts"]
        name = "tela-"+platform if component == "tela" else "llama-linux"
        if any(a["name"] == name and not a["expired"] for a in artifacts):
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                print(f"{component}={pin['run']}", file=out)
            break
        if run["status"] == "completed":
            raise SystemExit(f"Missing {name} in {run['html_url']}")
        print(f"Waiting for {name} at {run['html_url']}")
        time.sleep(45)
    else:
        raise SystemExit("Timed out waiting for native builds")
