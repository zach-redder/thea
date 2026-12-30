"""Finds people and everyday things in a picture, on this computer: YOLOX-s (Apache 2.0), 80 kinds of things."""

from __future__ import annotations

import threading
from typing import Any

import numpy as np

from thea_vision.camera import CameraGone
from thea_vision.config import REPO_ROOT
from thea_vision.scene import MAYBE, Frame, Thing

MODEL = REPO_ROOT / "services/vision/models/yolox_s.onnx"
SIDE = 640
THREADS = 2
OVERLAP = 0.45
NAMES = (
    "person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,stop sign,parking meter,"
    "bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,backpack,umbrella,handbag,tie,suitcase,frisbee,"
    "skis,snowboard,sports ball,kite,baseball bat,baseball glove,skateboard,surfboard,tennis racket,bottle,wine glass,"
    "cup,fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,hot dog,pizza,donut,cake,chair,couch,"
    "potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,cell phone,microwave,oven,toaster,sink,"
    "refrigerator,book,clock,vase,scissors,teddy bear,hair drier,toothbrush"
).split(",")


def _grid() -> tuple[Any, Any]:
    centers, strides = [], []
    for stride in (8, 16, 32):
        n = SIDE // stride
        y, x = np.mgrid[:n, :n]
        centers.append(np.stack([x.ravel(), y.ravel()], axis=1))
        strides.append(np.full((n * n, 1), stride))
    return np.concatenate(centers), np.concatenate(strides)


def pick(boxes: Any, scores: Any) -> list[int]:
    """The best box of each pile of overlapping ones."""
    order, kept = list(np.argsort(-scores)), []
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    while order:
        best = order.pop(0)
        kept.append(int(best))
        if not order:
            break
        rest = np.array(order)
        low, high = np.maximum(boxes[best, :2], boxes[rest, :2]), np.minimum(boxes[best, 2:], boxes[rest, 2:])
        shared = np.prod(np.clip(high - low, 0, None), axis=1)
        order = list(rest[shared / (areas[best] + areas[rest] - shared) < OVERLAP])
    return kept


class Detector:
    def __init__(self) -> None:
        self._session: Any = None
        self._lock = threading.Lock()
        self._centers, self._strides = _grid()

    def _ready(self) -> Any:
        with self._lock:
            if self._session is None:
                if not MODEL.is_file():
                    raise CameraGone("The model that finds people isn't here yet (just eyes-model).")
                try:
                    import onnxruntime
                except ImportError as err:
                    raise CameraGone("The camera software isn't installed (just setup).") from err
                options = onnxruntime.SessionOptions()
                options.intra_op_num_threads = THREADS
                self._session = onnxruntime.InferenceSession(str(MODEL), options, providers=["CPUExecutionProvider"])
            return self._session

    def __call__(self, frame: Frame) -> list[Thing]:
        import cv2

        session = self._ready()
        height, width = frame.shape[:2]
        scale = SIDE / max(height, width)
        small = cv2.resize(frame, (round(width * scale), round(height * scale)))
        square = np.full((SIDE, SIDE, 3), 114, np.uint8)
        square[: small.shape[0], : small.shape[1]] = small
        given = square.transpose(2, 0, 1)[None].astype(np.float32)
        out = session.run(None, {session.get_inputs()[0].name: given})[0][0]
        scores = out[:, 4:5] * out[:, 5:]
        kinds = scores.argmax(axis=1)
        best = scores[np.arange(len(scores)), kinds]
        likely = best >= MAYBE
        middle = (out[:, :2] + self._centers) * self._strides
        size = np.exp(np.clip(out[:, 2:4], None, 10)) * self._strides
        boxes = np.concatenate([middle - size / 2, middle + size / 2], axis=1)[likely] / scale
        kinds, best = kinds[likely], best[likely]
        found = []
        for kind in np.unique(kinds):
            mine = np.flatnonzero(kinds == kind)
            for i in mine[pick(boxes[mine], best[mine])]:
                left, top, right, bottom = boxes[i]
                box = (max(0, int(left)), max(0, int(top)), min(width, int(right)), min(height, int(bottom)))
                found.append(Thing(NAMES[kind], float(best[i]), box))
        return found
