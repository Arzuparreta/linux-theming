#!/usr/bin/env python3
"""Pre-materialize shiboken6 support modules for frozen bundles with lazy signatures."""

import argparse
import compileall
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REQUIRED_SYMBOLS = (
    "def pyside_type_init",
    "def create_signature",
    "def seterror_argument",
    "def make_helptext",
    "def finish_import",
    "def feature_import",
    "def feature_imported",
    "def post_init",
)

LAZY_LOADER = '''\
from __future__ import annotations
import builtins
import os
import sys
import signature_bootstrap
from shibokensupport import signature, feature

_FILES_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_loaded = False

signature.get_signature = signature_bootstrap.get_signature
signature.make_snake_case_name = signature_bootstrap.make_snake_case_name
feature.pyside_feature_dict = signature_bootstrap.pyside_feature_dict
builtins.__feature_import__ = signature_bootstrap.__feature_import__
del signature_bootstrap

is_pypy = hasattr(sys, "pypy_version_info")


def _load_sig():
    global _loaded, mapping, errorhandler, layout, lib, parser, tool
    if _loaded:
        return
    _loaded = True
    added = _FILES_DIR not in sys.path
    if added:
        sys.path.insert(0, _FILES_DIR)
    try:
        from shibokensupport.signature import mapping, errorhandler, layout, lib, parser
        from shibokensupport.signature.lib import tool
    finally:
        if added and _FILES_DIR in sys.path:
            sys.path.remove(_FILES_DIR)
    pyside = sys.modules.get("PySide6")
    if pyside is not None and hasattr(pyside, "support"):
        put_into_package(pyside.support.signature, mapping)
        put_into_package(pyside.support.signature, errorhandler)
        put_into_package(pyside.support.signature, layout)
        put_into_package(pyside.support.signature, lib)
        put_into_package(pyside.support.signature, parser)
        put_into_package(pyside.support.signature.lib, tool)


def pyside_type_init(type_key, sig_strings):
    _load_sig()
    return parser.pyside_type_init(type_key, sig_strings)


def create_signature(props, key):
    _load_sig()
    return layout.create_signature(props, key)


def seterror_argument(args, func_name, info):
    _load_sig()
    return errorhandler.seterror_argument(args, func_name, info)


def make_helptext(func):
    _load_sig()
    return errorhandler.make_helptext(func)


def finish_import(module):
    return importhandler.finish_import(module)


def feature_import(*args, **kwds):
    global feature_import
    feature_import = feature.feature_import
    return feature_import(*args, **kwds)


def feature_imported(*args, **kwds):
    global feature_imported
    feature_imported = feature.feature_imported
    return feature_imported(*args, **kwds)


def put_into_package(package, module, override=None):
    name = (override if override else module.__spec__.name).rsplit(".", 1)[-1]
    if package:
        setattr(package, name, module)
    fullname = f"{package.__spec__.name}.{name}" if package else name
    module.__spec__.name = fullname
    sys.modules[fullname] = module


def move_into_pyside_package():
    import shibokensupport
    import PySide6
    try:
        import PySide6.support
    except ModuleNotFoundError:
        put_into_package(PySide6, shibokensupport, "support")
    if not is_pypy:
        put_into_package(PySide6.support, feature)
    put_into_package(PySide6.support, signature)
    put_into_package(PySide6.support.signature, importhandler)
    if _loaded:
        put_into_package(PySide6.support.signature, mapping)
        put_into_package(PySide6.support.signature, errorhandler)
        put_into_package(PySide6.support.signature, layout)
        put_into_package(PySide6.support.signature, lib)
        put_into_package(PySide6.support.signature, parser)
        put_into_package(PySide6.support.signature.lib, tool)


from shibokensupport.signature import importhandler  # noqa: E402

post_init = lambda: None  # noqa: E731

if "PySide6" in sys.modules:
    move_into_pyside_package()
    import PySide6.support  # noqa: F401

    def post_init():
        if not is_pypy:
            import PySide6.support.feature
            sys.modules["__feature__"] = PySide6.support.feature
            builtins.__orig_import__ = builtins.__import__
            builtins.__import__ = builtins.__feature_import__
'''


def prepare(destination, *, python_bin=None, shiboken_dir=None):
    """Extract shibokensupport into ``destination`` with lazy signature parsing and compiled .pyc files."""
    if shiboken_dir is None:
        import shiboken6

        shiboken_dir = Path(shiboken6.__file__).parent
    else:
        shiboken_dir = Path(shiboken_dir)
    destination = Path(destination)
    python_exec = str(python_bin or sys.executable)

    with tempfile.TemporaryDirectory(prefix="shiboken-files-") as tmp:
        copy_pkg = Path(tmp) / "shiboken6"
        shutil.copytree(shiboken_dir, copy_pkg, ignore=shutil.ignore_patterns("files.dir"))
        env = dict(os.environ, PYTHONPATH=tmp, SBK_EMBED="0")
        subprocess.check_call([python_exec, "-c", "import shiboken6"], env=env)
        extracted = copy_pkg / "files.dir"
        loader_path = extracted / "shibokensupport/signature/loader.py"
        if loader_path.is_file():
            original = loader_path.read_text()
            if all(symbol in original for symbol in REQUIRED_SYMBOLS):
                loader_path.write_text(LAZY_LOADER)
        shutil.rmtree(destination, ignore_errors=True)
        shutil.copytree(extracted, destination)

    compileall.compile_dir(
        str(destination),
        invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
        quiet=1,
    )
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    options = parser.parse_args()
    prepare(options.destination)


if __name__ == "__main__":
    main()
