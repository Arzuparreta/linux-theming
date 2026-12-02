"""Bundle QtQuick without pulling unused QtDBus bindings."""

from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
hiddenimports = [item for item in hiddenimports if item != "PySide6.QtDBus"]
