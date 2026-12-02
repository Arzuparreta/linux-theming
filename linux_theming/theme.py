"""Palette engine access and terminal renderers."""

import copy
import hashlib
import io
import threading
from collections import OrderedDict
from pathlib import Path

_LOCK = threading.RLock()
_PREVIEWS = OrderedDict()
_ANALYSES = OrderedDict()
_PLAN_ANALYSES = OrderedDict()
MAX_PREVIEWS = 32
MAX_PLAN_ANALYSES = 16


def engine():
    try:
        # Keep the dependency check explicit, even after the pure module is cached.
        import PIL  # noqa: F401

        from . import palette as module

        return module
    except ImportError as exc:
        raise ValueError("Palette generation needs Python Pillow. Install it explicitly "
                         "using your distribution's package manager.") from exc


def image_identity(image):
    if not image:
        return ""
    digest = hashlib.sha256()
    with Path(image).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_image(image):
    if not image:
        return b"", ""
    path = Path(image)
    try:
        if not path.is_file():
            raise ValueError("Wallpaper is not a readable file.")
        data = path.read_bytes()
    except OSError:
        raise ValueError("Wallpaper is not a readable file.") from None
    return data, hashlib.sha256(data).hexdigest()


def palette(profile, *, cached=False, _record_plan=False, _reuse_plan=False):
    """Only previews opt into preview caching. Reviewed plans verify live bytes."""
    if not cached and not _record_plan and not _reuse_plan:
        return _palette(profile)
    module = engine()
    wallpaper = profile["wallpaper"]
    if not cached:
        if not wallpaper:
            return _palette(profile)
        data, identity = _read_image(wallpaper)
        plan_key = (module, identity)
        analysis = None
        if _reuse_plan:
            with _LOCK:
                analysis = _PLAN_ANALYSES.get(plan_key)
                if analysis is not None:
                    _PLAN_ANALYSES.move_to_end(plan_key)
                    analysis = copy.deepcopy(analysis)
        if analysis is None:
            try:
                analysis = module.Analysis(io.BytesIO(data))
            except Exception as exc:
                raise ValueError(f"Cannot read wallpaper: {exc}") from exc
            with _LOCK:
                _PLAN_ANALYSES[plan_key] = copy.deepcopy(analysis)
                while len(_PLAN_ANALYSES) > MAX_PLAN_ANALYSES:
                    _PLAN_ANALYSES.popitem(last=False)
        return _palette(profile, analysis=analysis)

    data, identity = _read_image(wallpaper)
    key = (module, wallpaper, identity, profile["mode"], profile["polarity"])
    with _LOCK:
        if key in _PREVIEWS:
            _PREVIEWS.move_to_end(key)
            return copy.deepcopy(_PREVIEWS[key])
    analysis_key = (module, identity)
    with _LOCK:
        analysis = _ANALYSES.get(analysis_key)
        if analysis is not None:
            _ANALYSES.move_to_end(analysis_key)
            analysis = copy.deepcopy(analysis)
    if analysis is None and wallpaper:
        try:
            analysis = module.Analysis(io.BytesIO(data))
        except Exception as exc:
            raise ValueError(f"Cannot read wallpaper: {exc}") from exc
    value = _palette(profile, analysis=analysis)
    with _LOCK:
        _PREVIEWS[key] = copy.deepcopy(value)
        if analysis is not None:
            _ANALYSES[analysis_key] = copy.deepcopy(analysis)
            while len(_ANALYSES) > MAX_PREVIEWS:
                _ANALYSES.popitem(last=False)
        while len(_PREVIEWS) > MAX_PREVIEWS:
            _PREVIEWS.popitem(last=False)
    return value


def _palette(profile, *, analysis=None):
    module = engine()
    image = profile["wallpaper"]
    if image:
        path = Path(image)
        if not path.is_file():
            raise ValueError("Wallpaper is not a readable file.")
        try:
            if analysis is None:
                analysis = module.Analysis(str(path))
        except Exception as exc:
            raise ValueError(f"Cannot read wallpaper: {exc}") from exc
        scheme, reason = module.build(str(path), profile["mode"], profile["polarity"], analysis=analysis)
    else:
        analysis = None
        scheme = module.build_safe(None, profile["polarity"])
        reason = "No wallpaper selected; previewing the safe palette."
    try:
        module.validate(scheme)
    except module.SchemeError as exc:
        raise ValueError(f"Palette failed accessibility checks: {exc}") from exc
    value = module.to_pywal(scheme, image or "")
    value["effective"] = "safe" if not analysis or reason or profile["mode"] == "safe" else "adaptive"
    value["reason"] = reason
    value["polarity"] = profile["polarity"]
    value["kitty_extra"] = module.kitty_extra(scheme)
    return value


def render(component, value):
    from . import integrations

    if component in integrations.FILES:
        return integrations.render(component, value)
    special, colors = value["special"], value["colors"]
    if component == "kitty":
        lines = ["# Generated by linux-theming", f"background {special['background']}",
                 f"foreground {special['foreground']}"]
        lines += [f"color{i} {colors[f'color{i}']}" for i in range(16)]
        return "\n".join(lines) + "\n" + value["kitty_extra"]
    if component == "ghostty":
        # Ghostty palette entries use ANSI index=color, not a theme name.
        lines = ["# Generated by linux-theming",
                 f"background = {special['background']}",
                 f"foreground = {special['foreground']}",
                 f"cursor-color = {special['cursor']}",
                 f"cursor-text = {special['background']}",
                 f"selection-background = {special['foreground']}",
                 f"selection-foreground = {special['background']}"]
        lines += [f"palette = {i}={colors[f'color{i}']}" for i in range(16)]
        return "\n".join(lines) + "\n"
    raise ValueError(f"Unsupported integration: {component}")
