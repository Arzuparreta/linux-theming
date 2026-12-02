"""Minimal PySide6 runtime hook without eager PySide6.QtCore import.

PySide6 6.8+ PyPI wheels embed :/qt/etc/qt.conf directly inside shiboken6/PySide6,
so setting QT_PLUGIN_PATH and QML2_IMPORT_PATH here avoids PyInstaller's default
create_embedded_qt_conf() call (~50 ms QtCore load before CLI/IPC handoff).
"""


def _pyi_rthook():
    import os
    import sys

    qt_root = os.path.join(sys._MEIPASS, "PySide6", "Qt")
    os.environ["QT_PLUGIN_PATH"] = os.path.join(qt_root, "plugins")
    os.environ["QML2_IMPORT_PATH"] = os.path.join(qt_root, "qml")
    os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"


_pyi_rthook()
del _pyi_rthook
