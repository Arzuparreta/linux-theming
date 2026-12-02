# AppImage packaging

AppImage fits this local control center: the payload contains Python, the engine,
Pillow, PySide6, Qt libraries/QML modules and platform plugins. It uses the host's
PATH and HOME/XDG directories without a broker or sandbox. Desktop discovery only reads configuration; desktop changes still require review
and approval in the GUI. Choosing an image or folder saves only navigation state.
Running an AppImage does not install packages, a second copy or a background
service. Updating it is a separate, explicit action: see [Updates](#updates). Optional **⋯ → Menu entry and shortcut… → Add to menu…** registers a reviewed, reversible
per-user application-menu entry. It starts the existing AppImage at its stable
path and assigns no keyboard shortcut. [Daily access and repair](GUI.md#application-menu-and-shortcuts)
describe the explicit workflow. Local and release AppImages use the same HOME/XDG profile and history.
Replacing the executable does not require deleting that data.

Qt QSettings remembers the last chosen image and image folder in
`$XDG_CONFIG_HOME/linux-theming/navigation.ini` (default:
`~/.config/linux-theming/navigation.ini`). These two paths and the chosen
subfolder-browsing flag are saved, with
no image copies or browsing history. Startup restores existing paths for browsing
and preview only; it never applies desktop changes or restores approvals.
Missing paths are ignored. Delete this file while the app is closed to forget
navigation. Writes use Qt atomic synchronization, private file permissions and
reject symlink files or nested directories. Unwritable settings do not prevent
preview; the app displays a notice. The applied profile and undo history remain
separate from this navigation state.

AppImage is a distribution container, not a universal Linux ABI. Build on the
oldest supported base and test the result on each intended distribution. The CI
build uses Ubuntu 22.04 and Python 3.11, targeting x86_64 Linux with glibc 2.35+;
this is a build target, not a claim that every distribution has been verified.
Local builds inherit their build host's minimum library requirements. musl-based
systems and other architectures are not covered by this build.

The host must provide `libstdc++.so.6` compatible with Qt 6.8 (GCC 10+).
We deliberately exclude this library from the bundle: a build runner's older
C++ runtime can prevent newer host Mesa/GLX drivers from loading, even when an
offscreen smoke test passes. Qt and host graphics drivers use the same host C++
runtime.
CI also installs the Qt X11 dependencies on the build runner so PyInstaller can
bundle them, and tests the AppImage through X11/OpenGL before publication.
The single-instance socket diagnostic runs before QML creates its window, so
cold graphics initialization cannot consume the IPC acknowledgement deadline.
The GUI diagnostic then exercises the window and rendering separately.

## Build

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
APPIMAGETOOL=/absolute/path/to/verified/appimagetool \
APPIMAGE_RUNTIME=/absolute/path/to/verified/runtime-x86_64 \
scripts/build-appimage.sh
```

The script requires an explicitly supplied tool and type-2 runtime and never downloads or installs
anything. CI downloads appimagetool 1.9.1 and checks its SHA-256 before executing
it, and pins the runtime by SHA-256 as well. See `.github/workflows/appimage.yml` for the exact asset and digest. Builds
write only to this checkout's ignored `build/` and `dist/` directories. The final
AppImage is published by rename so running copies retain their original payload.

PyInstaller builds a relocatable **one-directory** payload wrapped once by
`appimagetool`, avoiding a second self-extracting Python archive, with a compiled
C entry binary (`packaging/apprun.c`) replacing a shell `AppRun`. Custom
PyInstaller hooks trim `.qmltypes` metadata and unused Qt image/style/WebEngine/3D
modules (dropping `libqgif.so` and `libqico.so` while keeping X11, Wayland, SVG,
and JPEG/PNG support) and exclude bundled `libstdc++.so.6` so the host C++
runtime is used. The startup entrypoint forces `QT_QUICK_CONTROLS_STYLE=Basic`
before importing Qt, and `packaging/prepare-shiboken-files.py` pre-materializes
`shiboken6/files.dir` with lazy `shibokensupport` signature loading and
`UNCHECKED_HASH` `.pyc` bytecode. Resources are loaded relative to the bundled
module, not a source checkout or `/usr`.

Frozen QML loads through pre-compiled `.qmlc` bytecode generated at build time
by `scripts/build-qt-resources.py` via PySide6's `qmlcachegen --only-bytecode`
(and registered through `ui.rcc` as a resource fallback when no `.qmlc` entry is
present). Because `.qmlc` bytecode is embedded cleanly inside the bundle under a
`qVersion()`-verified namespace, frozen runs skip runtime QML JIT compilation
entirely and write zero per-launch files to `QML` disk caches. `appimagetool`
uses selective `-b 16384 -noI` SquashFS compression: cold assets (ICU data,
`QtOpenGL*`, `QtQuickControls2*`, `QtQuick/Dialogs/*`, `PIL/*`, `pillow.libs/*`,
`ui.rcc`, licenses) stay compressed while hot runtime binaries, shared libraries,
Qt plugins, and `.qmlc` files remain uncompressed for fast page-in. Source
checkouts continue loading QML from filesystem URLs. See the
[CPU investigation](performance/2026-11-15-analysis.md) and
[performance rework report](performance/2026-12-02-rework.md) for cold/warm
measurements.

The AppDir carries the icon as a 256×256 PNG `.DirIcon`, the format file-manager
thumbnailers and AppImage integration tools read, plus hicolor PNG/SVG theme
icons. A file manager shows an AppImage's own icon only through such a
thumbnailer: for example, Thunar needs `tumbler` and an AppImage thumbnailer.

```sh
# Extract-and-run unpacks the whole AppImage (about 250 MB) under $TMPDIR and
# leaves it there; /tmp is often a small RAM disk. Use the ignored build directory.
export TMPDIR="$PWD/build/smoke-tmp"; mkdir -p "$TMPDIR"
# This diagnostic always uses a fresh temporary HOME/XDG, including in the bundle.
APPIMAGE_EXTRACT_AND_RUN=1 dist/LinuxTheming-x86_64.AppImage --smoke-test
# Exercise X11/OpenGL with the host's graphics drivers, also in temporary HOME/XDG.
# Requires an accessible X11 display; CI uses Xvfb and Mesa's software GL driver.
APPIMAGE_EXTRACT_AND_RUN=1 dist/LinuxTheming-x86_64.AppImage --smoke-test-x11
# Read-only decode with the installed host feh; never changes the caller's wallpaper.
APPIMAGE_EXTRACT_AND_RUN=1 dist/LinuxTheming-x86_64.AppImage --smoke-test-feh
# Requires existing feh, xprop and Xvfb. Starts and stops its own private X server.
# Tests actual reviewed Kitty + wallpaper apply, undo and failing-child rollback.
APPIMAGE_EXTRACT_AND_RUN=1 dist/LinuxTheming-x86_64.AppImage --smoke-test-wallpaper
rm -rf build/smoke-tmp; unset TMPDIR
sha256sum dist/LinuxTheming-x86_64.AppImage
```

FUSE is needed for normal mounting. AppImage extract-and-run is the fallback.
Graphics drivers, fonts, the compositor and baseline system libraries remain host
responsibilities. Keep Qt libraries dynamically linked and retain dependency
license notices. See `packaging/THIRD_PARTY.md` for upstream licensing/source
references. Revalidate the QML hook and bundled dialogs when changing Qt versions.

### Everyday-workflow diagnostic

`--measure-startup --quick` uses the same disposable HOME/XDG/PATH fixture as
smoke testing and prints JSON milestones for QML creation, first rendered frame,
first palette and usable controls. Timings start before Qt imports, after fixture
creation. They exclude interpreter startup and AppImage mount/extraction, and
do not establish p95 behavior or compositor focus on a real desktop.
For a complete CPU investigation, use the [performance laboratory](PERFORMANCE.md),
which also separates invocation/mount costs, inventory completion, UI event-loop
gaps, image decoding, reviewed application and undo.

```sh
APPIMAGE_EXTRACT_AND_RUN=1 dist/LinuxTheming-x86_64.AppImage --measure-startup --quick
```

Menu registration adds only `$XDG_DATA_HOME/applications/linux-theming.desktop`,
the SVG in `icons/hicolor/scalable/apps/`, and private registration/recovery data
under `$XDG_STATE_HOME/linux-theming/launcher/`. It keeps its journal separate
from theme transactions so removal remains available after later theme changes.
An interrupted menu change has its own reviewed recovery action in **⋯ → Menu entry and shortcut…**.

### Startup when OpenGL is unavailable

Before the first window, the app tries to create an OpenGL context. If that fails,
Qt Quick uses its software renderer and stderr explains why. Without this check, Qt
aborts with `Failed to initialize graphics backend for OpenGL`. A common cause is
a driver update without a reboot: the loaded kernel module and the installed GL
libraries are different versions, and `glxinfo -B` fails as well. Rebooting
restores OpenGL. Setting `QT_QUICK_BACKEND` or `QSG_RHI_BACKEND` skips the check
and keeps that choice.

### Release 0.1.0 startup failure on newer Mesa systems

The original 0.1.0 release bundles Ubuntu 22.04's `libstdc++`. On newer systems
this can produce `GLIBCXX_3.4.32 not found` while loading a host graphics driver,
followed by `Could not initialize GLX`. The file can have correct permissions and
a matching checksum and still fail to open. Local builds can work because they
bundle a newer runtime. The packaging fix above is included in 0.1.1 and later;
published 0.1.0 assets remain unchanged.

On x86_64 Arch/CachyOS, a temporary workaround for that original release is:

```sh
LD_PRELOAD=/usr/lib/libstdc++.so.6 ./LinuxTheming-x86_64.AppImage
```

This selects the installed system runtime for that invocation only. The path
varies on other distributions. Updated builds do not require this workaround.

### Release 0.1.1 wallpaper failure with host tools

The frozen Python process sets private library and Qt/QML search paths. Passing
those paths to system tools can make a newer `feh`/libcurl load the bundle's older
OpenSSL and fail with `OPENSSL_3.5.0 not found`. This can affect applying wallpaper
while a local build using newer libraries works. It is unrelated to duplicate
installations. Version 0.1.2 restores the original host library path and removes
private Qt/QML entries only for child processes. The GUI retains its own bundle
environment. Command failures include the child's stderr in the error details.

CI now exercises real host feh on a private Xvfb, including reviewed terminal and
wallpaper changes, undo and rollback after a failing setter. The read-only feh
diagnostic can also verify the downloaded release on a newer host without
changing that desktop. The original GUI smoke test covers terminal application;
it did not establish that host wallpaper tools could load their own libraries.

Upstream references: [AppImage concepts](https://docs.appimage.org/introduction/concepts.html),
[compatibility practices](https://docs.appimage.org/reference/best-practices.html),
and [Qt deployment with PyInstaller](https://doc.qt.io/qtforpython-6/deployment/deployment-pyinstaller.html).

## Updates

**⋯ → Check for updates…** compares the running version with the latest stable
GitHub Release of this repository. Nothing is contacted until **Check now** is
chosen, or the opt-in **Check for updates when Linux Theming starts** setting is
on (off by default; at most one check a day, 15 seconds after start). A check
downloads release metadata and the small `.sha256` file only. Checks send an
anonymous `User-Agent: linux-theming/<version>` to `api.github.com` and
`github.com`; no other data is sent. Automatic checks never download or install,
and their failures are not shown as errors.

**Download and install** shows the file it replaces, the download size and its
SHA-256 first. The engine (`linux_theming/updates.py`) then:

1. Downloads into a hidden `.LinuxTheming-x86_64.AppImage.*.download` file in
   the same folder as the AppImage, with the exact size from the release.
2. Requires the SHA-256 from the release's `.sha256` file to match, and also
   GitHub's own asset digest when GitHub provides one. The download address is
   built from the release tag; release metadata cannot redirect it to another
   host, and redirects to plain HTTP are refused.
3. Checks the type 2 AppImage header and starts the new program once with
   `--version` in a temporary HOME/XDG, with only PATH, locale and library
   variables and no display, D-Bus or agent endpoint; it must report the release
   version. This limits accidental contact with the desktop; it is not a sandbox.
   The verified file's identity is checked again before it runs and before the
   rename, so different bytes put at its name are refused.
4. Copies the AppImage being replaced to
   `$XDG_STATE_HOME/linux-theming/updates/previous/` (private), verified the same
   way, with a checksum record beside it. Older kept copies are deleted only after
   the replacement is committed; after an interruption both remain, and the one
   that differs from the installed version is offered.
5. Replaces the AppImage by rename in the same folder. The new file keeps the
   original's read and execute permissions but never group or other write, and
   access lists inherited from the folder are removed. A file changed, moved or
   replaced since the check is never overwritten; reopening the dialog after such
   a change, or a refused install, withdraws the offer until the next check.

**Cancel** is honoured until the replacement begins; from then on it is refused, so
"Cancelling…" is never shown for an update that completes. Network waits stop within
about half a second: each connection is shut down, even mid-read, including one
still connecting. Name resolution itself cannot be interrupted and is bounded by
the system resolver. A verification probe is stopped with every process in its
group, escalating to SIGKILL, which can take up to 10 seconds. Release
information, and the start of the download's answer, must arrive within 60 seconds, and a download slower than about
1 KB/s for a whole minute stops with an explanation, so a stalled server can never
keep the application from closing. If the rename succeeded but could not be
synchronised to disk, both versions are kept.

Running windows keep their original file until they restart. **Restart now** waits
until this process has exited, so the single-instance endpoint and the AppImage
mount are released, then starts the new file with the same view. **Switch to
X.Y.Z…** restores the kept copy through the same verification, keeping the
replaced version in turn; it is also available before restarting, to undo an
update that has not been used yet. **Delete copy** removes it. A failed, cancelled or
interrupted update leaves the AppImage untouched when it stops before the rename;
after the rename the new version is installed and both versions are kept.
Leftover downloads are removed by the next update. Only files with the names the
updater creates are ever deleted. A kept copy started directly from the update
state folder is not updated; copy it to a folder such as `~/Applications` first. Switching uses the kept copy
shown in the dialog; if another window replaced it meanwhile, nothing is switched. Theme profiles, history and menu entries are not changed:
the menu entry keeps working because the path stays the same.

An AppImage is not updated, and the release page is offered instead, when it was
not started as an AppImage (source checkouts), is reached through a symbolic link,
belongs to another user, is in a folder you cannot write (for example `/opt`
installed by an administrator or package manager), or when another user could
change any folder that decides where it resolves: its folder, every folder above
it, and folders holding symbolic links on the way (writable by others, by a shared
group, or by users named in an ACL, without the sticky bit), or owns a symbolic
link on the way. The update state
folder, its `previous/` folder and every kept copy must be private to you as well,
because kept copies are run from there; this is checked before any is read or run. It is also not updated when the file was replaced outside the running
window, because the version it contains is then unknown; restart first. Nothing runs as root.

The SHA-256 checks protect against corrupted or truncated downloads and against
metadata pointing elsewhere. They establish the same trust as downloading the
release manually from GitHub: they do not protect against someone who controls
this repository's releases. Releases are never replaced (see below).
Versions before 0.9.0 have no updater; download 0.9.0 or later manually once.

Diagnostics:

```sh
# Loopback release of this AppImage: check, rejected corrupt download, verified
# install, kept copy and restore, all in temporary HOME/XDG. --network adds one
# read-only check against GitHub, which verifies TLS with this computer's certificates.
TMPDIR="$PWD/build/smoke-tmp" dist/LinuxTheming-x86_64.AppImage --smoke-test-update --network
```

`LINUX_THEMING_UPDATE_URL` replaces the GitHub source for testing or a mirror
with the same layout (`/releases/latest`, `/releases/download/vX.Y.Z/<asset>`).
It must be `https://`, or `http://` on 127.0.0.1, ::1 or localhost. The dialog then
names that source. Its checksums come from the same source as the download, so they
are never presented as confirmed by GitHub; use only a source you trust.

## GitHub Releases

The **AppImage** workflow still builds and smoke-tests artifacts on pushes and
pull requests. A manual dispatch on `main` additionally publishes a GitHub Release
with the tested AppImage and its SHA-256 file. No rebuild occurs during publication.
Only the publication job has repository write permission. Failed validation,
builds or smoke tests prevent publication.

To cut a release:

1. Update `linux_theming.__version__` if necessary, run the required checks,
   and commit and push all completed changes to `main`.
2. Fetch GitHub's current `main` and launch:
   `gh workflow run appimage.yml --ref main -f version=0.4.0`
   (replace the version with the source version).
3. Wait for the workflow to finish. Verify the public release tag resolves to
   the built source commit, download both assets, check the SHA-256 and run
   `APPIMAGE_EXTRACT_AND_RUN=1 ./LinuxTheming-x86_64.AppImage --smoke-test`,
   with `TMPDIR` set to a private directory that you remove afterwards.
   With an accessible X11 display, also run `--smoke-test-x11` on the downloaded
   asset to verify host graphics initialization.
   Run `--smoke-test-feh` when feh is installed. With feh, xprop and Xvfb available,
   run `--smoke-test-wallpaper` for apply/undo on its own private display.
   Run `--smoke-test-update --network` to verify the update flow and confirm that
   GitHub now reports the new tag as the latest release.
4. Report the public release URL and verification results.

The workflow rejects dispatches from other branches, version mismatches and
existing tags. It checks `main` before building and again before publishing;
if `main` advanced, dispatch again to build the new head. Published releases are
never overwritten; subsequent releases need a new source version. Publication
uses the exact tested commit, with no dependency on the caller's local checkout.
