"""Stable, pre-compiled or content-versioned QML URLs for frozen AppImages.

When pre-compiled ``.qmlc`` bytecode built for the exact Qt runtime sits beside
each ``.qml`` file inside the bundle, ``file://`` loading uses that bytecode
directly from the read-only mount without compiling QML or writing to Qt's disk
cache across random AppImage mount directories. Otherwise it falls back to
registering the content-versioned ``ui.rcc`` resource bundle. Source checkouts
retain direct file URLs.
"""

import json
import re
import sys
from pathlib import Path

_REGISTERED = set()


def compiled_url(directory):
    """Return a local Main.qml URL when matching pre-compiled .qmlc bytecode is bundled."""
    from PySide6.QtCore import QUrl, qVersion

    directory = Path(directory)
    metadata_path = directory / "ui-resources.json"
    if not metadata_path.is_file():
        return None
    try:
        metadata = json.loads(metadata_path.read_text())
    except (OSError, ValueError):
        return None
    if not metadata.get("compiled"):
        return None
    if metadata.get("qt_version") != qVersion():
        return None
    main_qml = directory / "ui/Main.qml"
    main_qmlc = directory / "ui/Main.qmlc"
    if not (main_qml.is_file() and main_qmlc.is_file()):
        return None
    return QUrl.fromLocalFile(str(main_qml))


def bundle_url(directory):
    from PySide6.QtCore import QResource, QUrl

    directory = Path(directory)
    metadata = json.loads((directory / "ui-resources.json").read_text())
    prefix = metadata.get("prefix", "")
    if metadata.get("version") != 1 or not re.fullmatch(r"/linux-theming/[0-9a-f]{64}", prefix):
        raise ValueError("Invalid bundled QML resource manifest.")
    resource = str(directory / "ui.rcc")
    if resource not in _REGISTERED:
        if not QResource.registerResource(resource):
            raise ValueError("Cannot register the bundled QML resources.")
        _REGISTERED.add(resource)
    return QUrl("qrc:" + prefix + "/ui/Main.qml")


def main_url():
    from PySide6.QtCore import QUrl

    directory = Path(__file__).parent
    if getattr(sys, "frozen", False):
        return compiled_url(directory) or bundle_url(directory)
    return QUrl.fromLocalFile(str(directory / "ui/Main.qml"))
