"""Downloads the voice she uses when ElevenLabs can't speak (129 MB), and checks it's the one that was tested."""

import hashlib
import io
import tarfile
import urllib.request

from thea_voice.output.backup import FOLDER, MODEL

URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{MODEL}.tar.bz2"
SHA256 = "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427"


def main() -> None:
    if (FOLDER / "vocoder.int8.onnx").is_file():
        print("Already here.")
        return
    with urllib.request.urlopen(URL, timeout=60) as response:  # noqa: S310 -- a fixed https address
        data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit("What came back isn't the voice that was tested. Nothing was saved.")
    FOLDER.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as archive:
        archive.extractall(FOLDER.parent, filter="data")
    print(f"Saved to {FOLDER}")


if __name__ == "__main__":
    main()
