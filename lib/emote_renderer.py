"""Compose positioned emote layers without trimming their transparent canvases."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
from typing import Mapping

from PIL import Image
import yaml


@dataclass(frozen=True)
class EmoteLayer:
    kind: str
    position: tuple[int, int]
    size: tuple[int, int] | None = None


@dataclass(frozen=True)
class RenderedEmote:
    data: bytes
    content_type: str
    suffix: str
    frame_count: int
    duration_ms: int


def _pair(value: object, label: str, *, positive: bool = False) -> tuple[int, int]:
    if (
        not isinstance(value, list) or len(value) != 2
        or any(type(item) is not int for item in value)
    ):
        raise ValueError(f"{label} must contain two integers")
    first, second = value
    if positive and (first <= 0 or second <= 0):
        raise ValueError(f"{label} must contain positive dimensions")
    return first, second


def _asset_name(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError(f"Invalid emote asset name: {value!r}")
    return value


class EmotePack:
    def __init__(self, directory: Path):
        self.directory = directory
        with (directory / "emote.yaml").open(encoding="utf-8") as file:
            metadata = yaml.safe_load(file)
        if not isinstance(metadata, dict):
            raise ValueError("emote.yaml must contain a mapping")
        raw_bindings = metadata.get("BINDINGS")
        if not isinstance(raw_bindings, dict):
            raise ValueError("BINDINGS must contain a mapping")
        self.bindings: dict[str, dict[str, str | tuple[str, ...]]] = {}
        for kind, entries in raw_bindings.items():
            if kind not in {"faces", "hats", "seals"} or not isinstance(entries, dict):
                raise ValueError("Bindings must use faces, hats, or seals mappings")
            bindings: dict[str, str | tuple[str, ...]] = {}
            for name, assets in entries.items():
                name = _asset_name(name)
                if isinstance(assets, list):
                    if kind != "faces" or not assets:
                        raise ValueError("Only face bindings may contain a nonempty animation list")
                    if len(assets) > 100:
                        raise ValueError("A one-second GIF cycle supports at most 100 frames")
                    bindings[name] = tuple(_asset_name(asset) for asset in assets)
                else:
                    bindings[name] = _asset_name(assets)
            self.bindings[kind] = bindings

        self.default = _asset_name(metadata.get("DEFAULT"))
        if self.default not in self.bindings.get("faces", {}):
            raise ValueError("DEFAULT must identify an existing face binding")
        raw_layers = metadata.get("LAYERS")
        if not isinstance(raw_layers, list) or not raw_layers:
            raise ValueError("LAYERS must declare positions in back-to-front order")
        layers = []
        seen = set()
        for entry in raw_layers:
            if not isinstance(entry, dict):
                raise ValueError("Each layer must contain a kind and position")
            kind = entry.get("kind")
            if not isinstance(kind, str) or kind not in self.bindings or kind in seen:
                raise ValueError(f"Unknown or duplicate layer kind: {kind!r}")
            seen.add(kind)
            layers.append(EmoteLayer(
                kind,
                _pair(entry.get("position"), f"{kind} position"),
                _pair(entry["size"], f"{kind} size", positive=True) if "size" in entry else None,
            ))
        if "faces" not in seen:
            raise ValueError("LAYERS must include faces")
        self.layers = tuple(layers)

    def validate_selection(self, selection: Mapping[str, str]) -> None:
        kinds = {layer.kind for layer in self.layers}
        if "faces" not in selection:
            raise ValueError("Select a face binding")
        for kind, name in selection.items():
            if kind not in kinds or name not in self.bindings[kind]:
                raise ValueError(f"Unknown {kind} binding: {name!r}")

    def _open_asset(self, kind: str, name: str) -> Image.Image:
        with Image.open(self.directory / "assets" / kind / f"{name}.png") as image:
            return image.convert("RGBA")

    def render_frames(self, selection: Mapping[str, str]) -> list[Image.Image]:
        self.validate_selection(selection)
        face_assets = self.bindings["faces"][selection["faces"]]
        names = face_assets if isinstance(face_assets, tuple) else (face_assets,)
        with Image.open(self.directory / "assets" / "base.png") as image:
            base = image.convert("RGBA")
        overlays = {}
        for layer in self.layers:
            if layer.kind != "faces" and layer.kind in selection:
                asset = self.bindings[layer.kind][selection[layer.kind]]
                if not isinstance(asset, str):
                    raise ValueError(f"{layer.kind} must be a static asset")
                overlays[layer.kind] = self._open_asset(layer.kind, asset)

        frames = []
        for name in names:
            frame = base.copy()
            for layer in self.layers:
                if layer.kind not in selection:
                    continue
                overlay = (
                    self._open_asset("faces", name)
                    if layer.kind == "faces" else overlays[layer.kind]
                )
                if layer.size:
                    overlay = overlay.resize(layer.size, Image.Resampling.LANCZOS)
                frame.alpha_composite(overlay, dest=layer.position)
            frames.append(frame)
        return frames

    def render(self, selection: Mapping[str, str]) -> RenderedEmote:
        frames = self.render_frames(selection)
        output = BytesIO()
        animated = isinstance(self.bindings["faces"][selection["faces"]], tuple)
        # GIF delays are stored in hundredths of a second.
        duration_ms = max(10, round(100 / len(frames)) * 10) if animated else 0
        if animated:
            frames[0].save(
                output, format="GIF", save_all=True, append_images=frames[1:],
                duration=duration_ms, loop=0, disposal=2, optimize=False,
            )
        else:
            frames[0].save(output, format="PNG")
        return RenderedEmote(
            output.getvalue(), "image/gif" if animated else "image/png",
            ".gif" if animated else ".png", len(frames), duration_ms,
        )
