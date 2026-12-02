#!/usr/bin/env python3
"""Build Qt resource bundles (.rcc) and pre-compiled QML bytecode (.qmlc)."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

_QML_DATA_RE = re.compile(r"qmlData[^=]*=\s*\{([^}]*)\}", re.S)


def _qt_version(rcc):
    try:
        from PySide6.QtCore import QLibraryInfo

        return QLibraryInfo.version().toString()
    except ImportError:
        output = subprocess.check_output([str(rcc), "-v"], text=True).strip().split()
        return output[-1] if output else ""


def _compile_qml(qmlcachegen, path, relative_posix, destination, scratch_dir):
    destination.parent.mkdir(parents=True, exist_ok=True)
    cpp_path = scratch_dir / f"{relative_posix.replace('/', '_')}.cpp"
    subprocess.run(
        [
            str(qmlcachegen),
            "--only-bytecode",
            "--resource-path",
            "/linux-theming/ui/" + relative_posix,
            "-o",
            str(cpp_path),
            str(path),
        ],
        check=True,
    )
    match = _QML_DATA_RE.search(cpp_path.read_text())
    if not match:
        raise ValueError(f"Missing qmlData array in compiled QML output for {relative_posix}")
    data = bytes(int(token, 0) for token in re.findall(r"0x[0-9a-fA-F]+|\d+", match.group(1)))
    if not data.startswith(b"qv4cdata"):
        raise ValueError(f"Unexpected QML cache header for {relative_posix}")
    destination.write_bytes(data)


def build(source, output, rcc, qmlcachegen=None):
    source, output = Path(source).resolve(), Path(output).resolve()
    files = sorted(p for p in source.rglob("*") if p.is_file())
    if not (source / "Main.qml").is_file():
        raise ValueError("The UI source must contain Main.qml.")
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(source).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    prefix = "/linux-theming/" + digest.hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    entries = "\n".join(f'<file alias={quoteattr("ui/" + p.relative_to(source).as_posix())}>{escape(str(p))}</file>'
                        for p in files)
    qrc = output / "ui.qrc"
    qrc.write_text(f'<RCC><qresource prefix="{prefix}">\n{entries}\n</qresource></RCC>\n')
    subprocess.run([str(rcc), "--binary", "--no-compress", "--output", str(output / "ui.rcc"), str(qrc)], check=True)

    compiler = Path(qmlcachegen) if qmlcachegen is not None else Path(rcc).with_name("qmlcachegen")
    compiled_dir = output / "compiled"
    shutil.rmtree(compiled_dir, ignore_errors=True)
    compiled = False
    if compiler.is_file():
        compiled_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="qmlc-", dir=output) as scratch:
            scratch_dir = Path(scratch)
            for path in files:
                if path.suffix != ".qml":
                    continue
                relative = path.relative_to(source).as_posix()
                _compile_qml(compiler, path, relative, compiled_dir / (relative + "c"), scratch_dir)
        compiled = True

    metadata = {
        "version": 1,
        "prefix": prefix,
        "compiled": compiled,
        "qt_version": _qt_version(rcc),
    }
    (output / "ui-resources.json").write_text(json.dumps(metadata, sort_keys=True) + "\n")
    return metadata


def main():
    from PySide6.QtCore import QLibraryInfo

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1] / "linux_theming/ui")
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    libexec = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.LibraryExecutablesPath))
    rcc = libexec / "rcc"
    if not rcc.is_file():
        parser.error("The existing PySide6 installation does not provide Qt's rcc tool")
    qmlcachegen = libexec / "qmlcachegen"
    build(options.source, options.output, rcc, qmlcachegen if qmlcachegen.is_file() else None)


if __name__ == "__main__":
    main()
