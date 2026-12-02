"""Bundle QtGui with only the platform, image and portal plugins this app uses."""

from pathlib import Path

from PyInstaller.utils.hooks.qt import add_qt6_dependencies

_DROP_PLUGIN_DIRS = frozenset({"egldeviceintegrations", "generic"})
_DROP_PLUGIN_FILES = frozenset({
    "libqgtk3.so",
    "libqtvirtualkeyboardplugin.so",
    "libqpdf.so",
    "libqicns.so",
    "libqgif.so",
    "libqico.so",
    "libqtga.so",
    "libqwbmp.so",
    "libqeglfs.so",
    "libqlinuxfb.so",
    "libqvnc.so",
    "libqvkkhrdisplay.so",
    "libqminimalegl.so",
})

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
hiddenimports = [item for item in hiddenimports if item != "PySide6.QtDBus"]
binaries = [
    item for item in binaries
    if Path(item[0]).name not in _DROP_PLUGIN_FILES
    and Path(item[1]).name not in _DROP_PLUGIN_DIRS
]
