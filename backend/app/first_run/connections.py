"""Connection profiles for the installed launcher. No settings imports before startup."""
import base64
from dataclasses import asdict, dataclass, field
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def endpoint(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    try:
        url = urlsplit(value)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or url.query or url.fragment or url.port == 0 or "\\" in value
                or any(c.isspace() or not c.isprintable() for c in value)):
            raise ValueError
    except ValueError:
        raise ValueError("Enter an HTTP or HTTPS base URL without credentials, query or fragment.") from None
    return value


@dataclass(frozen=True)
class Connections:
    llm: str = ""
    model: str = ""
    key: str = field(default="", repr=False)
    comfy: str = ""
    vision: str = ""
    vision_model: str = ""
    vision_key: str = field(default="", repr=False)
    tela: bool = True

    def public(self):
        return dict(llm=self.llm, model=self.model, keyed=bool(self.key), comfy=self.comfy,
                    vision=self.vision, vision_model=self.vision_model, vision_keyed=bool(self.vision_key),
                    tela=self.tela)

    @classmethod
    def load(cls, data: Path, default_comfy=""):
        path = data / "services.json"
        if not path.exists():
            return cls(comfy=endpoint(default_comfy or ""))
        payload = json.loads(path.read_text("utf8"))
        for name in ("key", "vision_key"):
            if not payload.get(name) or os.name != "nt":
                continue
            import win32crypt
            payload[name] = win32crypt.CryptUnprotectData(
                base64.b64decode(payload[name]), None, None, None, 1)[1].decode("utf8")
        return cls(**payload)

    def save(self, data: Path):
        payload = asdict(self)
        for name in ("key", "vision_key"):
            if not payload[name] or os.name != "nt":
                continue
            import win32crypt
            blob = win32crypt.CryptProtectData(payload[name].encode(), "Studio Director", None, None, None, 1)
            payload[name] = base64.b64encode(blob).decode()
        path = data / "services.json"
        # DPAPI on Windows. On Linux mkstemp creates a private 0600 file.
        with tempfile.NamedTemporaryFile(dir=data, mode="w", encoding="utf8", delete=False) as f:
            temp = Path(f.name)
            json.dump(payload, f)
        try:
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    async def validate(self):
        checks = {}
        if self.comfy:
            await check_comfy(self.comfy)
            checks["comfy"] = True
        if self.llm:
            await probe(self.llm, self.model, self.key)
            checks["llm"] = True
        if self.vision or self.llm:
            await probe(self.vision or self.llm, self.vision_model or self.model,
                        self.vision_key if self.vision else self.key, vision=True)
            checks["vision"] = True
        return checks


async def check_comfy(url):
    try:
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            stats = (await client.get(url + "/system_stats")).raise_for_status().json()
            nodes = (await client.get(url + "/object_info")).raise_for_status().json()
            if not isinstance(stats.get("system"), dict) or not isinstance(nodes, dict) or not nodes:
                raise ValueError
    except Exception:
        raise ValueError("Cannot read ComfyUI system info and nodes. Check the server and base URL.") from None


async def probe(url, model, key, *, vision=False):
    from ..core.llm.openai_compatible import OpenAICompatibleClient
    client = OpenAICompatibleClient(url, key, timeout=90, transport=httpx.AsyncHTTPTransport(trust_env=False))
    try:
        if vision:
            await test_vision(client, model)
        else:
            await client.list_models()
            await test_chat(client, model)
    except Exception:
        if vision:
            raise ValueError("Vision check failed. Choose an image-capable model or add a separate Vision API.") from None
        raise ValueError("Director test failed. Check the API base URL (usually ending in /v1), model ID and key.") from None
    finally:
        await client.close()


async def test_vision(client, model):
    # A random two-color pattern tests actual image perception without sending user files.
    import io
    import re
    import secrets
    from PIL import Image
    colors = {"red": "#ff0000", "green": "#00e000", "blue": "#0000ff", "yellow": "#ffff00"}
    left, right = secrets.SystemRandom().sample(list(colors), 2)
    tile = Image.new("RGB", (448, 224), colors[left])
    tile.paste(colors[right], (224, 0, 448, 224))
    buf = io.BytesIO()
    tile.save(buf, format="PNG")
    image = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    answer = await client.chat_response(model, messages=[{
        "role": "user", "images": [image],
        "content": "Name the two solid colors from left to right. Only two English color words."
    }], options={"max_tokens": 256}, require_vision=True)
    words = re.findall(r"\b(red|green|blue|yellow)\b", (answer.get("content") or "").lower())
    if words[:2] != [left, right]:
        raise ValueError("The Vision model did not identify the test pattern.")


async def test_chat(client, model):
    answer = await client.chat_response(
        model, messages=[{"role": "user", "content": "Reply with one short camera movement in English."}],
        options={"max_tokens": 256})
    if not (answer.get("content") or "").strip():
        raise ValueError("Empty Director response.")


def candidate(current: Connections, llm: str, model: str, key: str, keep_key: bool, comfy: str,
              vision="", vision_model="", vision_key="", keep_vision_key=False, tela=True):
    llm, comfy = endpoint(llm), endpoint(comfy)
    model = model.strip()
    if llm and (not model or not model.isprintable()):
        raise ValueError("Enter the model ID served by your LLM.")
    if keep_key:
        if not llm or llm != current.llm or key:
            raise ValueError("Enter the API key again for a different server.")
        key = current.key
    if not llm and (model or key):
        raise ValueError("Enter the LLM API base URL.")
    vision = endpoint(vision)
    vision_model = vision_model.strip()
    if bool(vision) != bool(vision_model) or (vision and not vision_model.isprintable()):
        raise ValueError("Enter both the Vision API base URL and model ID.")
    if keep_vision_key:
        if not vision or vision != current.vision or vision_key:
            raise ValueError("Enter the Vision API key again for a different server.")
        vision_key = current.vision_key
    if not vision and vision_key:
        raise ValueError("Enter the Vision base URL.")
    if not comfy and not tela:
        raise ValueError("Connect ComfyUI or use the bundled Tela engine.")
    return Connections(llm, model, key, comfy, vision, vision_model, vision_key, tela)



async def test_comfy(url):
    """Run an empty 64px preview through the queue and fetch the result. No model or user media."""
    import asyncio
    graph = {
        "1": {"class_type": "EmptyImage", "inputs": {"width": 64, "height": 64, "batch_size": 1, "color": 2198877}},
        "2": {"class_type": "PreviewImage", "inputs": {"images": ["1", 0]}},
    }
    async with httpx.AsyncClient(base_url=url + "/", timeout=15, trust_env=False) as client:
        reply = (await client.post("prompt", json={"prompt": graph})).raise_for_status().json()
        prompt_id = reply["prompt_id"]
        for _ in range(120):
            status = (await client.get(f"history/{prompt_id}")).raise_for_status().json().get(prompt_id)
            if status:
                image = status["outputs"]["2"]["images"][0]
                response = await client.get("view", params={k: image[k] for k in ("filename", "subfolder", "type")})
                if not response.raise_for_status().content.startswith(b"\x89PNG"):
                    raise ValueError("Preview failed.")
                return
            await asyncio.sleep(.5)
    raise TimeoutError("ComfyUI preview timed out.")
