"""Build a small Windows setup executable for the GitHub release from a verified payload."""
from pathlib import Path
import hashlib
import json
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
VERSION = "3.8.8"
CHUNK = 1900 * 1024**2


def build(payload, setup, icon, output):
    output.mkdir(exist_ok=True, parents=True)
    names = []
    sha = hashlib.sha256()
    with payload.open('rb') as stream:
        while stream.tell() < payload.stat().st_size:
            name = f"DirectorStudio-{VERSION}-windows-x64.part{len(names)+1:02}"
            names.append(name)
            with (output / name).open("wb") as part:
                while part.tell() < CHUNK:
                    data = stream.read(min(CHUNK - part.tell(), 8 << 20))
                    if not data:
                        break
                    sha.update(data)
                    part.write(data)
    raw = re.search(r"AvailableFreeSpace < (\d+)L", setup.read_text("utf-8-sig"))[1]
    if sha.hexdigest() not in setup.read_text("utf-8-sig"):
        raise ValueError("The installer does not match this payload.")
    cs = (HERE / "Setup.cs").read_text("utf8").replace("RAW_SIZE", raw+"L")
    cs = cs.replace("PAYLOAD_SIZE", str(payload.stat().st_size)+"L").replace("PAYLOAD_HASH", sha.hexdigest())
    cs = cs.replace("PART_NAMES", ", ".join(map(json.dumps, names)))
    generated = payload.with_suffix(".parts.cs")
    generated.write_text(cs, "utf-8-sig")
    exe = output / f"DirectorStudio-Setup-{VERSION}-windows-x64.exe"
    subprocess.run(["C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe", "/nologo", "/target:winexe",
                    "/platform:x64", "/define:PARTS", "/r:System.IO.Compression.dll",
                    "/r:System.IO.Compression.FileSystem.dll", "/out:"+str(exe),
                    "/win32icon:"+str(icon), str(generated)], check=True)
    subprocess.run([exe, "--verify-only"], check=True)
    print("OK", exe, len(names))


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:]))
