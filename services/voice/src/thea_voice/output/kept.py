"""Her short reactions ("mm-hm"), made once and then kept: they have to come at once, and cost nothing.

Only her own voice saying a handful of fixed words, never anything that was heard.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from thea_contracts import Delivery
from thea_voice.output.backup import Mouth

FOLDER = Path(__file__).resolve().parents[3] / "models" / "reactions"


class Kept:
    def __init__(self, mouth: Mouth, folder: Path = FOLDER) -> None:
        self._mouth = mouth
        self._folder = folder
        self._sounds: dict[str, bytes] = {}

    async def get(self, text: str, voice: str, delivery: Delivery | None = None) -> bytes:
        name = self._name(text, voice, delivery)
        if name in self._sounds:
            return self._sounds[name]
        file = self._folder / f"{name}.pcm"
        if file.exists():
            sound = file.read_bytes()
        else:
            sound = b"".join([chunk async for chunk in self._mouth.stream(text, voice, None, delivery)])
            # Which of her voices made it is only known now, and the other one's mustn't pass for hers.
            name = self._name(text, voice, delivery)
            self._folder.mkdir(parents=True, exist_ok=True)
            half = self._folder / f"{name}.part"
            half.write_bytes(sound)
            half.replace(half.with_suffix(".pcm"))
        self._sounds[name] = sound
        return sound

    def _name(self, text: str, voice: str, delivery: Delivery | None) -> str:
        return hashlib.sha256("\0".join((self._mouth.name, voice, delivery or "", text)).encode()).hexdigest()[:32]
