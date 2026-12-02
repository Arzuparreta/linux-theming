"""Bundle QtNetwork for local IPC/QML without TLS or NetworkManager plugins.

HTTPS release checks use Python's standard-library ssl/urllib stack, not QtNetwork.
"""

from pathlib import Path

from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
binaries = [
    item for item in binaries
    if Path(item[1]).name not in {"tls", "networkinformation"}
]
