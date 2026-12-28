# vision

*Codename: senses (eyes).* The webcam on this computer. It finds people and everyday things in the picture itself, tells the agent when
something changes, and gives it one still when asked, but only of one person alone. Pictures are never written down
([ADR 0035](../../docs/decisions/0035-eyes-in-the-room.md)).

```bash
uv sync --all-packages --extra schema --extra stt --extra room --extra camera   # part of `just setup`
just eyes-model   # 35 MB, once
just vision
```

## Layout

```
src/thea_vision/
  main.py        /health, /api/v1/eyes (watch or don't), /api/v1/look (one still)
  watcher.py     has the camera while the agent wants it, looks twice a second
  camera.py      the webcam (OpenCV)
  detector.py    what's in the picture (YOLOX-s, ONNX)
  scene.py       what changed: came, left, company, alone, changed, holding, moved
  publisher.py   labels -> agent
models/          downloaded weights (gitignored)
```

The tests never open a camera.
