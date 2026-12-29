"""Install the pinned Silero graph and its MIT license without installing torchaudio."""
import hashlib
import io
from pathlib import Path
import urllib.request
import zipfile

URL = ("https://files.pythonhosted.org/packages/0b/2b/48566f29a8b53d856ceb1994f209122749b3fda0a733a07e82047257de7a/"
       "silero_vad-6.2.1-py3-none-any.whl")
SHA256 = "09de93c4d874bb19c53e62a47dd38be5f163cedad2b5599583231f2a84ef79cb"


def install(root=Path(__file__).parent / "models" / "silero"):
    with urllib.request.urlopen(URL, timeout=60) as response:
        data = response.read(12 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Unexpected Silero VAD archive")
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as wheel:
        for name in ("silero_vad/data/silero_vad.onnx", "silero_vad-6.2.1.dist-info/licenses/LICENSE"):
            (root / Path(name).name).write_bytes(wheel.read(name))


if __name__ == "__main__":
    install()
