"""Exercise the Windows launcher's first settings import in a fresh interpreter."""
import os
from pathlib import Path
import subprocess
import sys


def test_bundled_comfy_sees_director_harness_at_first_import(tmp_path):
    root = Path(__file__).resolve().parents[2]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DS_", "TELA_"))}
    env.update(DS_FIRST_HOME=str(tmp_path), TELA_MODELS=str(tmp_path / "models"))
    # A clean interpreter matters here. Importing app.config in pytest's process
    # would reuse the settings object created during test collection.
    subprocess.run(
        [sys.executable, "-c", """
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import launch

# Startup deliberately catches ordinary ComfyUI errors and keeps going.
class EndProbe(BaseException):
    pass

def check_settings(self, model_dir):
    # This is the import that reads the environment inside BundledComfy.start.
    from app.first_run.models import settings
    raise EndProbe(settings)

launch.ROOT = Path(os.environ["DS_FIRST_HOME"]) / "Studio"
sys.modules["msvcrt"] = SimpleNamespace(locking=Mock(), LK_NBLCK=1)
harness = SimpleNamespace(base_url="http://127.0.0.1:52341", token="test-only", stop=Mock())
launch.start_managed_harness = lambda *args: harness
launch.BundledComfy.stop = Mock()
# Stop immediately after the probe, before launching servers or a browser.
launch.BundledComfy.start = check_settings
sys.argv = ["launch.py", "--no-open"]
try:
    launch.main()
except EndProbe as probe:
    settings = probe.args[0]
    assert settings.harness_base_url == harness.base_url
    assert settings.harness_internal_token == harness.token
    assert settings.comfy_base_url == launch.os.environ["DS_COMFY_BASE_URL"]
else:
    raise AssertionError("Settings probe did not run")
harness.stop.assert_called_once()
"""],
        cwd=root / "installer" / "firstshot",
        env={**env, "PYTHONPATH": str(root / "backend")},
        check=True,
        timeout=30,
    )
