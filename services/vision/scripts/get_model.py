"""Downloads the model that finds people in a picture (35 MB), and checks it's the one that was tested."""

import hashlib
import urllib.request

from thea_vision.detector import MODEL

URL = f"https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/{MODEL.name}"
SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"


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
