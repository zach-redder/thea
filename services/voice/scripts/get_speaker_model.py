"""Downloads the model that tells voices apart (25 MB), and checks it's the one that was tested."""

import hashlib
import urllib.request

from thea_voice.input.voiceprint import MODEL

URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/{MODEL.name}"
SHA256 = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"


def main() -> None:
    if MODEL.is_file() and hashlib.sha256(MODEL.read_bytes()).hexdigest() == SHA256:
        print("Already here.")
        return
    with urllib.request.urlopen(URL, timeout=60) as response:  # noqa: S310 -- a fixed https address
        data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit("What came back isn't the model that was tested. Nothing was saved.")
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    MODEL.write_bytes(data)
    print(f"Saved to {MODEL}")


if __name__ == "__main__":
    main()
