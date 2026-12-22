"""The models in the models folder, and which one is chosen.

Any GGUF file dropped in the folder shows up in the model menu. A vision file
(“mmproj…”) belongs to the model whose name it shares, or to the only model in
the same subfolder.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import config

SHARD = re.compile(r"-(\d{5})-of-\d{5}$")
FORMAT = re.compile(
    r"[-_.](?:UD-|AD-|i1-)?(?:I?Q\d\w*|BF16|F16|F32|MXFP4\w*|NVFP4)$", re.I
)
HELPERS = ("mmproj", "mtp-", "dflash-", "dspark-", "eagle3-")
NOISE = {"a3b", "a4b", "a7b", "it", "instruct", "gguf", "chat"}


@dataclass(frozen=True)
class Weights:
    path: Path
    projector: Path | None
    size: int

    @property
    def id(self) -> str:
        return str(self.path.relative_to(config.MODELS))

    @property
    def name(self) -> str:
        return display_name(self.path)

    def summary(self) -> dict:
        abilities = "text and images" if self.projector else "text only"
        size = f"{self.size / 1e9:.1f} GB"
        return {"id": self.id, "name": self.name, "detail": f"{size}, {abilities}"}


def is_model(name: str) -> bool:
    """Not one of the helpers that are published next to a model."""
    return not name.startswith(HELPERS) and "imatrix" not in name and "LoRA" not in name


def installed() -> list[Weights]:
    """Every model in the folder, by name."""
    files = sorted(config.MODELS.rglob("*.gguf"))
    projectors = [path for path in files if path.name.startswith("mmproj")]
    found = []
    for path in files:
        shard = SHARD.search(path.stem)
        if not is_model(path.name):
            continue
        if shard and shard[1] != "00001":
            continue
        parts = path.parent.glob(SHARD.sub("-*", path.stem) + ".gguf")
        size = sum(p.stat().st_size for p in parts) if shard else path.stat().st_size
        found.append(Weights(path, _projector_for(path, projectors), size))
    return sorted(found, key=lambda weights: weights.name.lower())


def chosen() -> Weights | None:
    """The user's choice, else the largest model."""
    models = installed()
    try:
        choice = config.MODEL_CHOICE.read_text().strip()
    except OSError:
        choice = ""
    by_id = {weights.id: weights for weights in models}
    largest = max(models, key=lambda weights: weights.size, default=None)
    return by_id.get(choice, largest)


def choose(model_id: str) -> Weights:
    """Remember a choice. Raises KeyError if there is no such model."""
    weights = {weights.id: weights for weights in installed()}[model_id]
    config.MODEL_CHOICE.write_text(model_id)
    return weights


def display_name(path: Path) -> str:
    """“Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf” → “Qwen4 35B Uncensored”."""
    words = re.split(r"[-_ ]+", _family(path))
    name = " ".join(word for word in words if word.lower() not in NOISE)
    return name[:1].upper() + name[1:]


def _family(path: Path) -> str:
    """The file name without shard, format and “mmproj”."""
    stem = SHARD.sub("", path.stem).removeprefix("mmproj-")
    return FORMAT.sub("", stem)


def _projector_for(path: Path, projectors: list[Path]) -> Path | None:
    neighbours = [other for other in projectors if other.parent == path.parent]
    for other in neighbours:
        if _family(other) == _family(path):
            return other
    alone = path.parent != config.MODELS and len(neighbours) == 1
    return neighbours[0] if alone else None
