"""Bounded, read-only browsing; recursion never follows linked folders."""

import os
from pathlib import Path
from urllib.parse import quote_from_bytes

EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
MAX_IMAGES = 5000
MAX_ENTRIES = 50000
MAX_DIRECTORIES = 2048


def _file_url_prefix(directory):
    encoded = quote_from_bytes(os.fsencode(directory), safe="/")
    return "file://" + encoded + ("" if directory == "/" else "/")


def scan(folder, *, recursive=False, cancelled=lambda: False):
    root = str(Path(folder).absolute())
    images, pending, visited = [], [(root, "")], []
    entries = directories = 0
    limited = False
    ext_set = EXTENSIONS
    access = os.access
    r_ok = os.R_OK
    while pending and not cancelled():
        current, rel_prefix = pending.pop()
        directories += 1
        if directories > MAX_DIRECTORIES:
            limited = True
            break
        # A missing/unmounted root must be an error, not an empty replacement.
        try:
            with os.scandir(current) as listing:
                visited.append(current)
                url_prefix = _file_url_prefix(current)
                for item in listing:
                    if cancelled():
                        break
                    entries += 1
                    if entries > MAX_ENTRIES or len(images) >= MAX_IMAGES:
                        limited = True
                        break
                    name = item.name
                    if name[0] == ".":
                        continue
                    if recursive and item.is_dir(follow_symlinks=False):
                        pending.append((item.path, rel_prefix + name + "/"))
                        continue
                    dot = name.rfind(".")
                    if dot > 0 and name[dot:].lower() in ext_set and item.is_file() and access(item.path, r_ok):
                        images.append({
                            "fileName": name,
                            "filePath": item.path,
                            "relativePath": rel_prefix + name,
                            "fileUrl": url_prefix + quote_from_bytes(os.fsencode(name), safe=""),
                        })
        except OSError:
            if current == root:
                raise
            # Report incomplete recursion, while retaining readable branches.
            limited = True
        if entries > MAX_ENTRIES or len(images) >= MAX_IMAGES:
            break
    images.sort(key=lambda image: (image["relativePath"].casefold(), image["relativePath"]))
    return {"path": root, "images": images, "total": len(images),
            "recursive": recursive, "limited": limited, "directories": visited}


def filtered(images, query):
    if not query:
        return list(images)
    terms = query.casefold().split()
    if not terms:
        return list(images)
    if len(terms) == 1:
        term = terms[0]
        return [image for image in images
                if term in image.get("relativePath", image["fileName"]).casefold()]
    return [image for image in images
            if all(term in image.get("relativePath", image["fileName"]).casefold() for term in terms)]
