#!/usr/bin/env python3
"""Comprehensive, isolated runtime performance benchmark and comparator for linux-theming.

All measured workloads execute inside capped user systemd cgroups against disposable
HOME/XDG/PATH directories and an unreachable session bus. Never reads or modifies the
user's desktop configuration, never installs packages, and never runs network requests.
"""

import argparse
import hashlib
import json
import math
import os
import platform
import pstats
import random
import re
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

PREFIX = "LINUX_THEMING_BENCHMARK "
ALL_GROUPS = (
    "imports", "boot", "ipc", "reads", "populated", "palette",
    "functions", "lifecycle", "wallpaper", "native", "bundle", "gui", "profile",
)
POPULATED_MANAGED = (
    "kitty", "ghostty", "alacritty", "foot", "btop", "tmux",
    "t3code", "vscode", "rofi", "gtk3", "thunar",
)
STUB_COMMANDS = (
    "kitty", "ghostty", "alacritty", "foot", "i3", "sway", "Hyprland",
    "polybar", "waybar", "rofi", "wofi", "dunst", "mako", "qt5ct", "qt6ct",
    "zsh", "fish", "code", "btop", "tmux", "t3", "konsole", "thunar", "niri",
)


def cgroup():
    relative = Path("/proc/self/cgroup").read_text().strip().split(":")[-1].lstrip("/")
    root = Path("/sys/fs/cgroup") / relative
    return {
        name: (root / name).read_text().strip()
        for name in (
            "cpu.max", "cpu.stat", "cpu.pressure", "memory.max",
            "memory.peak", "pids.max", "cpuset.cpus.effective",
        )
        if (root / name).exists()
    }


def sanitized_host_env():
    env = dict(os.environ)
    for key in (
        "APPIMAGE", "APPDIR", "LD_PRELOAD", "LD_LIBRARY_PATH",
        "PYTHONEXECUTABLE", "__PYVENV_LAUNCHER__",
    ):
        env.pop(key, None)
    return env


def worker_env(root, display=None):
    env = {
        "HOME": str(root),
        "PATH": str(root / "bin"),
        "LANG": "C.UTF-8",
        "TMPDIR": str(root / "tmp"),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_RUNTIME_DIR": str(root / "runtime"),
        "T3CODE_HOME": str(root / ".t3"),
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent-linux-theming-lab-bus",
        "QT_QPA_PLATFORM": "xcb" if display else "offscreen",
        "QT_QUICK_BACKEND": "software",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "LP_NUM_THREADS": "1",
        "PYTHONHASHSEED": "0",
        "TZ": "UTC",
    }
    if display:
        env["DISPLAY"] = display
    return env


def verify_worker_isolation(fixture_root):
    if cgroup().get("cpu.max", "max").startswith("max"):
        raise ValueError("Benchmark worker must run inside a capped CPU cgroup.")
    root = fixture_root.resolve()
    expected = {
        "HOME": root,
        "XDG_CONFIG_HOME": root / "config",
        "XDG_DATA_HOME": root / "data",
        "XDG_STATE_HOME": root / "state",
        "XDG_CACHE_HOME": root / "cache",
        "XDG_RUNTIME_DIR": root / "runtime",
        "PATH": root / "bin",
        "T3CODE_HOME": root / ".t3",
    }
    if (
        not (root / "benchmark-fixture.json").is_file()
        or fixture_root.is_symlink()
        or any(os.environ.get(key) != str(path) for key, path in expected.items())
        or os.environ.get("DBUS_SESSION_BUS_ADDRESS") != "unix:path=/nonexistent-linux-theming-lab-bus"
        or any(os.environ.get(var) for var in ("I3SOCK", "SWAYSOCK", "HYPRLAND_INSTANCE_SIGNATURE", "NIRI_SOCKET"))
    ):
        raise ValueError("Benchmark worker requires the disposable HOME/XDG/PATH/bus fixture.")
    return root


def validate_physical_cpus(cpus_arg):
    try:
        cpus = [int(part.strip()) for part in cpus_arg.split(",") if part.strip()]
        physical = {
            (
                Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/physical_package_id").read_text().strip(),
                Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/core_id").read_text().strip(),
            )
            for cpu in cpus
        }
    except (ValueError, OSError) as exc:
        raise ValueError(f"--cpus must name existing CPU numbers: {exc}") from exc
    if not cpus or len(physical) != len(cpus):
        raise ValueError("Choose distinct physical cores, not SMT siblings.")
    return cpus


def storage_info(path):
    target = path.resolve()
    mounts = []
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        mount = Path(line.split()[4])
        if target.is_relative_to(mount):
            fs_type = line.split(" - ", 1)[1].split()[0]
            mounts.append((len(str(mount)), str(mount), fs_type))
    if not mounts:
        return None
    _, mount_point, fs_type = max(mounts)
    return {"mount": mount_point, "fstype": fs_type}


def summarize_values(values, unit="ms"):
    ordered = sorted(values)
    n = len(ordered)
    p95_index = max(0, min(n - 1, math.ceil(n * 0.95) - 1))
    return {
        "n": n,
        "median": round(statistics.median(ordered), 4),
        "mean": round(statistics.fmean(ordered), 4),
        "min": round(ordered[0], 4),
        "max": round(ordered[-1], 4),
        "p95": round(ordered[p95_index], 4),
        "unit": unit,
    }


def summarize_samples(samples):
    metrics = {}
    keys = []
    seen = set()
    for sample in samples:
        for key in sample:
            if key not in seen:
                seen.add(key)
                keys.append(key)
    for key in keys:
        vals = [s[key] for s in samples if key in s and isinstance(s[key], (int, float))]
        if vals:
            unit = "kib" if key.endswith("_kib") else ("count" if key.endswith("_count") else "ms")
            metrics[key] = summarize_values(vals, unit=unit)
    return metrics


def prepare_assets(assets_dir):
    from PIL import Image

    assets_dir.mkdir(parents=True, exist_ok=True)
    expected = {f"{size}.{ext}" for size in ("1080", "4k") for ext in ("jpg", "png", "webp")}
    if not all((assets_dir / name).is_file() for name in expected):
        rng = random.Random(410)
        pixels = rng.randbytes(256 * 144 * 3)
        base = Image.frombytes("RGB", (256, 144), pixels)
        for size, name in (((1920, 1080), "1080"), ((3840, 2160), "4k")):
            image = base.resize(size, Image.Resampling.BILINEAR)
            for extension in ("jpg", "png", "webp"):
                image.save(assets_dir / f"{name}.{extension}")
    return {
        p.name: {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        for p in sorted(assets_dir.iterdir())
        if p.is_file()
    }


def link_or_copy(src, dst):
    if src.resolve() == dst.resolve():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def _create_stubs(bin_dir):
    bin_dir.mkdir(parents=True, exist_ok=True)
    versions = {
        "kitty": "kitty 0.50.0",
        "foot": "foot version: 1.28.0",
        "alacritty": "alacritty 0.17.0",
    }
    for command in STUB_COMMANDS:
        stub = bin_dir / command
        stub.write_text("#!/bin/sh\nprintf '%s\\n' '" + versions.get(command, "lab stub") + "'\n")
        stub.chmod(0o700)
    for name in ("fusermount3", "dirname"):
        helper = shutil.which(name)
        if helper and not (bin_dir / name).exists():
            (bin_dir / name).symlink_to(helper)


def build_minimal_fixture(root, assets_dir, image="4k.png", history=0, library=24, *, components=None):
    for name in ("bin", "runtime", "tmp", "images", "library", "config/kitty", "config/linux-theming"):
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / "runtime").chmod(0o700)
    _create_stubs(root / "bin")
    for path in assets_dir.iterdir():
        if path.is_file():
            link_or_copy(path, root / "images" / path.name)
    (root / "config/kitty/kitty.conf").write_text("font_size 12\n")
    profile = {
        "version": 1, "components": [], "wallpaper": str(root / "images" / image),
        "mode": "adaptive", "polarity": "dark", "resolutions": {},
        "set_wallpaper": False, "restore_wallpaper": False,
    }
    (root / "config/linux-theming/profile.json").write_text(json.dumps(profile))
    (root / "config/linux-theming/navigation.ini").write_text(
        "[General]\nwallpaper=" + str(root / "images" / image) + "\nfolder=" + str(root / "library") + "\n"
    )
    for i in range(library):
        link_or_copy(root / "images" / image, root / "library" / f"image {i:05d}.{image.split('.')[-1]}")
    journal_root = root / "state/linux-theming/history"
    if history:
        journal_root.mkdir(parents=True, exist_ok=True)
    for i in range(history):
        ident = f"lab-{i:06d}"
        entry = {
            "id": ident, "created": f"2026-10-{i % 28 + 1:02d}T12:00:00Z", "status": "undone",
            "components": ["kitty"],
            "changes": [{
                "path": str(root / "config/kitty/kitty.conf"),
                "before": {"kind": "file", "text": "# fixture\n" * 1200},
                "after": {"kind": "file", "text": "# fixture\n" * 1200},
            }],
            "theme": dict(profile, effective="adaptive"),
        }
        (journal_root / f"{ident}.json").write_text(json.dumps(entry))
    cfg = {
        "image": image, "history": history, "library": library,
        "components": list(components or ["kitty"]),
    }
    (root / "benchmark-fixture.json").write_text(json.dumps(cfg))
    return cfg


def build_vscode_jsonc(num_extra_keys=120, include_colors=True):
    lines = [
        "// VS Code user configuration fixture for benchmark",
        "{",
        "  /* Editor defaults */",
        '  "editor.fontFamily": "JetBrains Mono",',
        '  "editor.fontSize": 13,',
        '  "editor.tabSize": 4,',
        '  "editor.minimap.enabled": false,',
        '  "workbench.colorTheme": "Default Dark Modern",',
    ]
    if include_colors:
        lines.append('  "workbench.colorCustomizations": {')
        colors = [f'    "terminal.ansi{c}": "#{10 + i:02x}{20 + i:02x}{30 + i:02x}"'
                  for i, c in enumerate(["Black", "Red", "Green", "Yellow", "Blue", "Magenta", "Cyan", "White"])]
        colors += ['    "editor.background": "#1e1e2e"', '    "editor.foreground": "#cdd6f4"',
                   '    "sideBar.background": "#181825"', '    "statusBar.background": "#11111b"']
        lines.append(",\n".join(colors))
        lines.append("  },")
    for i in range(num_extra_keys):
        comma = "," if i < num_extra_keys - 1 else ""
        if i % 5 == 0:
            lines.append(f"  // Section comment {i}")
        lines.append(f'  "benchmark.setting_{i:04d}": {i}{comma}')
    lines.append("}")
    return "\n".join(lines) + "\n"


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def build_populated_fixture(root, assets_dir, image="4k.png"):
    cfg = build_minimal_fixture(root, assets_dir, image=image, history=0, library=24, components=POPULATED_MANAGED)
    # 1. kitty + colors include
    _write(root / "config/kitty/colors.conf", "\n".join([
        "background #1e1e2e", "foreground #cdd6f4", "cursor #f5e0dc",
        *[f"color{i} #{20 + i * 10:02x}{30 + i * 8:02x}{40 + i * 6:02x}" for i in range(16)],
    ]) + "\n")
    kitty_lines = [f"# kitty setting group {i}\nscrollback_lines {5000 + i}\n" for i in range(35)]
    _write(root / "config/kitty/kitty.conf", (
        "font_family monospace\nfont_size 11.5\nenable_audio_bell no\nwindow_padding_width 6\n"
        + "".join(kitty_lines)
        + "include colors.conf\n"
    ))

    # 2. ghostty + colors config-file
    _write(root / "config/ghostty/colors.conf", "\n".join([
        "background = #1e1e2e", "foreground = #cdd6f4",
        *[f"palette = {i}=#{20 + i * 10:02x}{30 + i * 8:02x}{40 + i * 6:02x}" for i in range(16)],
    ]) + "\n")
    ghostty_lines = [f"keybind = ctrl+{i}=ignore\n" for i in range(50)]
    _write(root / "config/ghostty/config", (
        "font-family = JetBrains Mono\nfont-size = 12\nwindow-padding-x = 8\n"
        + "".join(ghostty_lines)
        + "config-file = colors.conf\n"
    ))

    # 3. vscode (~12 KB realistic JSONC)
    _write(root / "config/Code/User/settings.json", build_vscode_jsonc(num_extra_keys=260, include_colors=True))

    # 4. kdeglobals (copy BreezeDark fixture)
    kde_fixture = REPO / "tests/fixtures/kde/BreezeDark.colors"
    _write(root / "config/kdeglobals", kde_fixture.read_text())

    # 5. konsole + default profile
    _write(root / "config/konsolerc", "[Desktop Entry]\nDefaultProfile=Lab.profile\n")
    _write(root / "data/konsole/Lab.profile", (
        "[Appearance]\nColorScheme=Breeze\nFont=Monospace,10,-1,5,50,0,0,0,0,0\n\n"
        "[General]\nName=Lab\nParent=FALLBACK/\n"
    ))

    # 6. gtk3 & gtk4 & thunar
    _write(root / "config/gtk-3.0/colors.css", (
        "@define-color accent_color #89b4fa;\nwindow { background-color: #1e1e2e; color: #cdd6f4; }\n"
    ))
    gtk3_rules = "\n".join(f".custom-widget-{i} {{ padding: {i % 8 + 2}px; margin: 2px; }}" for i in range(55))
    _write(root / "config/gtk-3.0/gtk.css", '@import url("colors.css");\n' + gtk3_rules + "\n")
    _write(root / "config/gtk-3.0/settings.ini", (
        "[Settings]\ngtk-theme-name=Adwaita-dark\ngtk-icon-theme-name=Papirus\n"
        "gtk-application-prefer-dark-theme=1\n"
    ))
    gtk4_rules = "\n".join(f".custom-adw-{i} {{ border-radius: {i % 6 + 4}px; }}" for i in range(55))
    _write(root / "config/gtk-4.0/gtk.css", "/* user gtk4 styles */\n" + gtk4_rules + "\n")

    # 7. waybar & wofi
    waybar_rules = "\n".join(
        f"#custom-mod-{i} {{ padding: 0 8px; border-radius: 4px; color: #cdd6f4; }}" for i in range(120)
    )
    _write(root / "config/waybar/style.css", waybar_rules + "\n")
    _write(root / "config/waybar/config.jsonc", (
        '{\n  // Waybar config\n  "layer": "top",\n  "height": 30,\n'
        '  "modules-left": ["sway/workspaces"],\n  "modules-right": ["clock", "battery"]\n}\n'
    ))
    _write(root / "config/wofi/style.css", "\n".join(
        f"#entry-{i} {{ padding: 4px; color: #cdd6f4; }}" for i in range(50)
    ) + "\n")

    # 8. rofi (config.rasi + imported custom.rasi)
    _write(root / "config/rofi/custom.rasi", (
        "* {\n    bg: #1e1e2e;\n    fg: #cdd6f4;\n    highlight: bold italic #89b4fa;\n}\n"
        "window { background-color: #1e1e2e; border: 2px; border-color: #89b4fa; width: 45%; }\n"
        "mainbox { background-color: #1e1e2e; padding: 12px; }\n"
        "listview { lines: 10; background-color: #1e1e2e; }\n"
        "element { background-color: #1e1e2e; text-color: #cdd6f4; padding: 6px; }\n"
        "element.selected.normal { background-color: #89b4fa; text-color: #1e1e2e; }\n"
        "@media (max-width: 800) {\n"
        "    window { width: 85%; }\n"
        "}\n"
        + "\n".join(f"textbox.custom-{i} {{ padding: {i % 5}px; }}" for i in range(40)) + "\n"
    ))
    _write(root / "config/rofi/config.rasi", (
        'configuration {\n    modi: "drun,run";\n    show-icons: true;\n}\n@theme "custom.rasi"\n'
    ))

    # 9. alacritty (TOML)
    _write(root / "config/alacritty/alacritty.toml", (
        "[general]\nlive_config_reload = false\n\n"
        "[window]\ndecorations = \"full\"\nopacity = 0.95\n\n"
        "[window.padding]\nx = 8\ny = 8\n\n"
        "[scrolling]\nhistory = 10000\n\n"
        "[font]\nsize = 11.5\n\n[font.normal]\nfamily = \"JetBrains Mono\"\n\n"
        "[colors.primary]\nbackground = \"#1e1e2e\"\nforeground = \"#cdd6f4\"\n\n"
        "[colors.normal]\nblack = \"#45475a\"\nred = \"#f38ba8\"\ngreen = \"#a6e3a1\"\n"
        "yellow = \"#f9e2af\"\nblue = \"#89b4fa\"\nmagenta = \"#f5c2e7\"\n"
        "cyan = \"#94e2d5\"\nwhite = \"#bac2de\"\n"
    ))

    # 10. foot (INI with root keys + [colors])
    foot_binds = "\n".join(f"action-{i}=none" for i in range(30))
    _write(root / "config/foot/foot.ini", (
        "font=monospace:size=11\ndpi-aware=yes\n\n"
        "[scrollback]\nlines=5000\n\n[key-bindings]\n" + foot_binds + "\n\n"
        "[colors]\nbackground=1e1e2e\nforeground=cdd6f4\nregular0=45475a\nregular1=f38ba8\n"
    ))

    # 11. dunst, mako, polybar, qt5ct, qt6ct, btop, tmux, t3code
    _write(root / "config/dunst/dunstrc", (
        "[global]\nfont = Monospace 10\nframe_width = 2\nbackground = \"#1e1e2e\"\n"
        "foreground = \"#cdd6f4\"\nframe_color = \"#89b4fa\"\n\n"
        "[urgency_low]\nbackground = \"#1e1e2e\"\nforeground = \"#cdd6f4\"\ntimeout = 5\n\n"
        "[urgency_normal]\nbackground = \"#1e1e2e\"\nforeground = \"#cdd6f4\"\ntimeout = 8\n\n"
        "[urgency_critical]\nbackground = \"#1e1e2e\"\nforeground = \"#f38ba8\"\ntimeout = 0\n"
    ))
    _write(root / "config/mako/config", (
        "font=monospace 10\nborder-size=2\nbackground-color=#1e1e2e\ntext-color=#cdd6f4\n"
        "border-color=#89b4fa\n\n[urgency=high]\nborder-color=#f38ba8\n"
    ))
    _write(root / "config/polybar/config.ini", (
        "[colors]\nbackground = #1e1e2e\nforeground = #cdd6f4\nprimary = #89b4fa\n\n"
        "[bar/main]\nwidth = 100%\nheight = 28\nbackground = ${colors.background}\n"
        "foreground = ${colors.foreground}\nmodules-left = cpu memory\n\n"
        "[module/cpu]\ntype = internal/cpu\ninterval = 2\n"
    ))
    qt_conf = "[Appearance]\nstyle=Fusion\ncustom_palette=false\n\n[Fonts]\nfixed=\"Monospace,10,-1,5,50,0,0,0,0,0\"\n"
    _write(root / "config/qt5ct/qt5ct.conf", qt_conf)
    _write(root / "config/qt6ct/qt6ct.conf", qt_conf)
    _write(root / "config/btop/btop.conf", (
        'color_theme = "Default"\ntheme_background = True\nupdate_ms = 2000\n'
        + "".join(f"custom_opt_{i} = {i}\n" for i in range(40))
    ))
    _write(root / "config/tmux/tmux.conf", (
        "set -g mouse on\nset -g base-index 1\n"
        + "".join(f"bind-key -n M-{i % 10} select-window -t {i % 10}\n" for i in range(40))
    ))
    _write(root / ".t3/userdata/settings.json", json.dumps({
        "theme": "dark", "fontSize": 14, "sidebarOpen": True,
        "preferences": {f"opt_{i}": i for i in range(25)},
    }, indent=2) + "\n")

    # 12. WM configs (i3, sway, hyprland, niri, openbox)
    wm_binds = "".join(f"bindsym $mod+{i % 10} workspace number {i % 10 + 1}\n" for i in range(80))
    _write(root / "config/i3/config", (
        "set $mod Mod4\nfont pango:monospace 10\n"
        "client.focused #89b4fa #1e1e2e #cdd6f4 #89b4fa #89b4fa\n"
        "bar {\n    status_command i3status\n}\n" + wm_binds
    ))
    _write(root / "config/sway/config", (
        "set $mod Mod4\noutput * scale 1\n"
        "client.focused #89b4fa #1e1e2e #cdd6f4 #89b4fa #89b4fa\n"
        "bar {\n    position top\n}\n" + wm_binds
    ))
    _write(root / "config/hypr/hyprland.conf", (
        "general {\n    gaps_in = 4\n    gaps_out = 8\n"
        "    col.active_border = rgba(89b4faee)\n    col.inactive_border = rgba(45475aaa)\n}\n"
        + "".join(f"bind = SUPER, {chr(65 + i % 26)}, focuswindow, l\n" for i in range(70))
    ))
    _write(root / "config/niri/config.kdl", (
        'input {\n    keyboard {\n        xkb {\n            layout "us"\n        }\n    }\n}\n'
        'layout {\n    gaps 8\n    focus-ring {\n        width 2\n        active-color "#89b4fa"\n    }\n}\n'
        + "".join(f'binds {{ Mod+{chr(65 + i % 26)} {{ focus-column-left; }} }}\n' for i in range(30))
    ))
    _write(root / "config/openbox/autostart", "#!/bin/sh\n# openbox session\npicom &\n")

    # 13. Shells (zsh, fish)
    _write(root / ".zshrc", "# zsh config\nsetopt HIST_IGNORE_DUPS\n" + "".join(
        f"alias a{i}='echo {i}'\n" for i in range(35)
    ))
    _write(root / "config/fish/config.fish", "# fish config\nset -g fish_greeting ''\n" + "".join(
        f"set -g fish_color_custom_{i} cdd6f4\n" for i in range(25)
    ))
    return cfg


def run_systemd_command(cmd, *, cwd, env, cpus, quota=100, unit_name, timeout=300, stdin_text=None, isolate_env=True):
    cpu_arg = ",".join(str(c) for c in cpus)
    systemd_bin = shutil.which("systemd-run") or "/usr/bin/systemd-run"
    inner_cmd = list(cmd)
    if isolate_env:
        env_bin = shutil.which("env") or "/usr/bin/env"
        inner_cmd = [env_bin, "-i", *(f"{k}={v}" for k, v in sorted(env.items())), *inner_cmd]
        runner_env = sanitized_host_env()
    else:
        runner_env = env
    systemd_cmd = [
        systemd_bin, "--user", "--wait", "--pipe", "--collect",
        f"--unit={unit_name}",
        "-p", f"CPUQuota={quota}%",
        "-p", "CPUQuotaPeriodSec=20ms",
        "-p", f"AllowedCPUs={cpu_arg}",
        "-p", "CPUWeight=1",
        "-p", "Nice=19",
        "-p", "IOWeight=1",
        "-p", "MemoryMax=2G",
        "-p", "TasksMax=128",
        f"--working-directory={cwd}",
        "--",
        *inner_cmd,
    ]
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.perf_counter()
    completed = subprocess.run(
        systemd_cmd, env=runner_env, input=stdin_text, capture_output=True, text=True, timeout=timeout, check=False
    )
    wall_ms = (time.perf_counter() - start) * 1000
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return {
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "wall_ms": wall_ms,
        "external_cpu_ms": (
            (after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime)
        ) * 1000,
    }


def _time_inner_loop(func, target_ms=15.0, min_iters=3, max_iters=200):
    t0 = time.perf_counter()
    func()
    single = max(1e-6, time.perf_counter() - t0)
    iters = max(min_iters, min(max_iters, int((target_ms / 1000.0) / single)))
    before = resource.getrusage(resource.RUSAGE_SELF)
    start = time.perf_counter()
    for _ in range(iters):
        func()
    wall_ms = ((time.perf_counter() - start) * 1000) / iters
    after = resource.getrusage(resource.RUSAGE_SELF)
    cpu_ms = (((after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime)) * 1000) / iters
    return wall_ms, cpu_ms


def _time_once(func):
    before = resource.getrusage(resource.RUSAGE_SELF)
    before_c = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.perf_counter()
    result = func()
    wall_ms = (time.perf_counter() - start) * 1000
    after = resource.getrusage(resource.RUSAGE_SELF)
    after_c = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu_ms = ((after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime)) * 1000
    child_cpu_ms = ((after_c.ru_utime + after_c.ru_stime) - (before_c.ru_utime + before_c.ru_stime)) * 1000
    return result, wall_ms, cpu_ms, child_cpu_ms


# ---------------------------------------------------------------------------
# Worker implementations (run inside capped systemd-run + disposable fixture)
# ---------------------------------------------------------------------------

def worker_reads(root, config):
    from linux_theming import (
        activation,
        changes,
        inventory,
        launcher,
        library,
        navigation,
        service,
        updates,
        wallpaper_startup,
    )
    from linux_theming.paths import Paths

    paths = Paths.current()
    results = {}

    def record(name, fn, *, loop=False):
        if loop:
            w, c = _time_inner_loop(fn)
            results[f"{name}.wall_ms"] = w
            results[f"{name}.cpu_ms"] = c
        else:
            val, w, c, cc = _time_once(fn)
            results[f"{name}.wall_ms"] = w
            results[f"{name}.cpu_ms"] = c
            if cc > 0:
                results[f"{name}.child_cpu_ms"] = cc
            return val

    mode = config.get("case", "tmpfs")
    if mode == "tmpfs":
        record("processes", inventory.processes)
        record("session", inventory.session, loop=True)
        record("gtk_preferences", lambda: inventory.gtk_preferences(paths), loop=True)
        record("discover_full", lambda: inventory.discover(paths))
        record("discover_targeted_1", lambda: inventory.discover(paths, components=["kitty"]))
        record("discover_targeted_11", lambda: inventory.discover(paths, components=list(POPULATED_MANAGED)))
        record("load_profile", lambda: service.load_profile(paths), loop=True)
        profile = service.load_profile(paths)
        record("validate_profile", lambda: service.validate_profile(profile), loop=True)
        record("history_0", lambda: changes.history(paths), loop=True)
        record("overview_h0", lambda: service.overview(paths))
        record("library_scan_24", lambda: library.scan(root / "library", recursive=False))

        # Scaled histories & libraries created inside disposable root outside timing
        for hcount in (25, 100, 1000):
            hdir = root / f"hist_{hcount}"
            jdir = hdir / "state/linux-theming/history"
            jdir.mkdir(parents=True, exist_ok=True)
            template = {
                "created": "2026-10-01T12:00:00Z", "status": "undone", "components": ["kitty"],
                "changes": [{"path": str(root / "config/kitty/kitty.conf"),
                             "before": {"kind": "file", "text": "# fixture\n" * 1200},
                             "after": {"kind": "file", "text": "# fixture\n" * 1200}}],
                "theme": dict(profile, effective="adaptive"),
            }
            for i in range(hcount):
                ident = f"lab-{i:06d}"
                (jdir / f"{ident}.json").write_text(json.dumps(dict(template, id=ident)))
            hpaths = Paths(root, root / "config", hdir / "state")
            record(f"history_{hcount}", lambda hp=hpaths: changes.history(hp))
            if hcount == 100:
                record("overview_h100", lambda hp=hpaths: service.overview(hp))

        src_img = root / "images" / config["image"]
        for lcount in (500, 5000):
            ldir = root / f"lib_{lcount}"
            ldir.mkdir(parents=True, exist_ok=True)
            ext = config["image"].split(".")[-1]
            for i in range(lcount):
                link_or_copy(src_img, ldir / f"image {i:05d}.{ext}")
            listing = record(f"library_scan_{lcount}", lambda d=ldir: library.scan(d, recursive=False))
            if lcount == 5000:
                imgs = listing["images"]
                record("library_filter_exact_5000", lambda im=imgs: library.filtered(im, "image 04200"), loop=True)
                record("library_filter_broad_5000", lambda im=imgs: library.filtered(im, "image 0"), loop=True)
                record("library_filter_multi_5000", lambda im=imgs: library.filtered(im, "image 04"), loop=True)
                record("library_filter_none_5000", lambda im=imgs: library.filtered(im, "zzznomatch"), loop=True)

        nested_dir = root / "lib_nested_500"
        ext = config["image"].split(".")[-1]
        for sub in range(20):
            sdir = nested_dir / f"sub_{sub:02d}"
            sdir.mkdir(parents=True, exist_ok=True)
            for j in range(25):
                link_or_copy(src_img, sdir / f"wall_{sub:02d}_{j:02d}.{ext}")
        record("library_scan_nested_500", lambda: library.scan(nested_dir, recursive=True))

        record("launcher_status", lambda: launcher.status(paths), loop=True)
        stub_app = root / "Dummy.AppImage"
        stub_app.write_bytes(b"\x7fELF\x02\x01\x01\x00AI\x02" + b"\0" * 32)
        stub_app.chmod(0o755)
        reg_req = launcher._request({"executable": str(stub_app), "remove": False, "recover": False})
        reg_preview = record("launcher_plan_register", lambda: launcher._build(paths, reg_req, ephemeral=[]))
        if not reg_preview["applicable"]:
            raise RuntimeError(f"launcher_plan_register failed: {reg_preview['problems']}")
        record("navigation_load", lambda: navigation.load(paths), loop=True)
        record("navigation_save", lambda: navigation.save(paths, "recursive", "1"))
        for sess_name, env in (
            ("x11_i3", {"XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "i3"}),
            ("wayland_sway", {"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "sway"}),
            ("wayland_hyprland", {"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "Hyprland"}),
            ("wayland_niri", {"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "niri"}),
            ("gnome", {"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "GNOME"}),
            ("unknown", {}),
        ):
            record(f"startup_detect_{sess_name}", lambda e=env: wallpaper_startup.detect_target(paths, environ=e), loop=True)

        record("updates_installation", lambda: updates.installation(str(stub_app)), loop=True)
        record("updates_preferences", lambda: updates.preferences(paths), loop=True)
        record("updates_read_previous", lambda: updates.read_previous(paths), loop=True)
        pref = updates.preferences(paths)
        record("updates_due", lambda: updates.due(pref), loop=True)
        record("updates_parse_version", lambda: updates.parse_version("0.11.1"), loop=True)

        for tool_name in ("kitty", "alacritty", "foot"):
            record(f"activation_version_{tool_name}", lambda tn=tool_name: activation.version(tn))
    else:
        profile = service.load_profile(paths)
        for hcount in (100, 1000):
            hdir = root / f"hist_{hcount}"
            jdir = hdir / "state/linux-theming/history"
            jdir.mkdir(parents=True, exist_ok=True)
            template = {
                "created": "2026-10-01T12:00:00Z", "status": "undone", "components": ["kitty"],
                "changes": [{"path": str(root / "config/kitty/kitty.conf"),
                             "before": {"kind": "file", "text": "# fixture\n" * 1200},
                             "after": {"kind": "file", "text": "# fixture\n" * 1200}}],
                "theme": dict(profile, effective="adaptive"),
            }
            for i in range(hcount):
                ident = f"lab-{i:06d}"
                (jdir / f"{ident}.json").write_text(json.dumps(dict(template, id=ident)))
            hpaths = Paths(root, root / "config", hdir / "state")
            record(f"history_{hcount}", lambda hp=hpaths: changes.history(hp))
        src_img = root / "images" / config["image"]
        ldir = root / "lib_500"
        ldir.mkdir(parents=True, exist_ok=True)
        ext = config["image"].split(".")[-1]
        for i in range(500):
            link_or_copy(src_img, ldir / f"image {i:05d}.{ext}")
        record("library_scan_500", lambda: library.scan(ldir, recursive=False))
    return results


def worker_populated(root, config):
    from linux_theming import (
        configuration,
        integrations,
        inventory,
        presentation,
        service,
        wallpaper,
        wallpaper_startup,
    )
    from linux_theming.paths import Paths

    paths = Paths.current()
    results = {}

    def record(name, fn):
        val, w, c, cc = _time_once(fn)
        results[f"{name}.wall_ms"] = w
        results[f"{name}.cpu_ms"] = c
        if cc > 0:
            results[f"{name}.child_cpu_ms"] = cc
        return val

    # Verify and measure all 26 file inspections (24 integrations.FILES + kitty/ghostty)
    for comp in sorted(integrations.FILES):
        rep = record(f"inspect_{comp}", lambda cmp=comp: integrations.inspect(paths, cmp))
        if rep["issues"]:
            raise AssertionError(f"Populated fixture {comp} inspect failed: {rep['issues']}")
    for comp in ("kitty", "ghostty"):
        rep = record(f"inspect_{comp}", lambda cmp=comp: configuration.inspect(paths, cmp, inventory.config_target(paths, cmp)))
        if rep["issues"]:
            raise AssertionError(f"Populated fixture {comp} inspect failed: {rep['issues']}")

    record("discover_unmanaged_full", lambda: inventory.discover(paths))
    for comp in ("kitty", "ghostty", "vscode", "t3code", "rofi", "gtk3", "thunar", "plasma", "waybar", "i3"):
        record(f"connection_{comp}", lambda cmp=comp: presentation.connection(paths, cmp))

    # Connect 11 components and measure managed discovery/checks
    profile = {
        "version": 1,
        "components": list(POPULATED_MANAGED),
        "wallpaper": str(root / "images" / config["image"]),
        "mode": "adaptive",
        "polarity": "dark",
        "resolutions": {c: {"replace_colors": True} for c in POPULATED_MANAGED},
        "set_wallpaper": False,
        "restore_wallpaper": False,
    }
    plan = service.make_plan(paths, profile)
    service.apply_reviewed(paths, plan)

    record("discover_managed_full", lambda: inventory.discover(paths))
    for comp in POPULATED_MANAGED:
        ok = record(f"managed_{comp}", lambda cmp=comp: inventory.managed(paths, cmp))
        if not ok:
            raise AssertionError(f"Managed check failed for {comp}")

    # Wallpaper startup validate_config & plan across 5 WM configs
    img_path = root / "images" / config["image"]
    digest = wallpaper.image_digest(img_path)
    old_env = dict(os.environ)
    try:
        for wm, sess_type, desktop, backend, cfg_rel in (
            ("i3", "x11", "i3", "feh", "config/i3/config"),
            ("sway", "wayland", "sway", "awww", "config/sway/config"),
            ("hyprland", "wayland", "Hyprland", "hyprpaper", "config/hypr/hyprland.conf"),
            ("niri", "wayland", "niri", "swww", "config/niri/config.kdl"),
            ("openbox", "x11", "openbox", "feh", "config/openbox/autostart"),
        ):
            spec = wallpaper_startup.TARGETS[wm]
            text = (root / cfg_rel).read_text()
            record(f"startup_validate_{wm}", lambda w=wm, k=spec["kind"], t=text: wallpaper_startup.validate_config(w, k, t))
            os.environ["XDG_SESSION_TYPE"] = sess_type
            os.environ["XDG_CURRENT_DESKTOP"] = desktop
            os.environ["XDG_SESSION_DESKTOP"] = desktop
            action = (
                {"backend": "feh", "tool": "/usr/bin/feh", "query_tool": "/usr/bin/xprop",
                 "image": str(img_path), "image_digest": digest, "before": "", "after": str(img_path)}
                if backend == "feh" else
                {"backend": backend, "tool": f"/usr/bin/{backend}", "image": str(img_path),
                 "image_digest": digest, "before": {"eDP-1": ""}, "after": {"eDP-1": str(img_path)}}
            )
            wp_profile = dict(profile, set_wallpaper=True, restore_wallpaper=True)
            proposed, inputs, warnings = [], [], []
            record(
                f"startup_plan_{wm}",
                lambda p=wp_profile, a=action, pr=proposed, inp=inputs, wn=warnings: wallpaper_startup.plan(
                    paths, p, profile, a, pr, inp, wn
                ),
            )
    finally:
        os.environ.clear()
        os.environ.update(old_env)
    return results


def worker_palette(root, _config):
    from PIL import Image

    from linux_theming import integrations, theme
    from linux_theming.paths import Paths

    paths = Paths.current()
    module = theme.engine()
    results = {}

    def record(name, fn, *, loop=False):
        if loop:
            w, c = _time_inner_loop(fn)
            results[f"{name}.wall_ms"] = w
            results[f"{name}.cpu_ms"] = c
            return fn()
        val, w, c, _ = _time_once(fn)
        results[f"{name}.wall_ms"] = w
        results[f"{name}.cpu_ms"] = c
        return val

    for img_name in ("1080.jpg", "1080.png", "1080.webp", "4k.jpg", "4k.png", "4k.webp"):
        tag = img_name.replace(".", "_")
        img_path = str(root / "images" / img_name)
        record(f"{tag}.image_identity", lambda p=img_path: theme.image_identity(p), loop=True)

        # Pillow sub-step breakdown
        def _pil_open_draft(p=img_path):
            im = Image.open(p)
            im.draft("RGB", (512, 512))
            im.load()
            return im

        im_draft = record(f"{tag}.pil_open_draft", _pil_open_draft)
        im_rgb = record(f"{tag}.pil_convert_rgb", lambda im=im_draft: im.convert("RGB"))

        def _pil_thumb(im=im_rgb):
            cp = im.copy()
            cp.thumbnail((320, 320))
            return cp

        im_thumb = record(f"{tag}.pil_thumbnail_320", _pil_thumb)
        record(
            f"{tag}.pil_quantize_24",
            lambda im=im_thumb: im.quantize(colors=24, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE),
        )

        analysis = record(f"{tag}.analysis", lambda p=img_path: module.Analysis(p))
        scheme, _ = record(
            f"{tag}.build_adaptive_dark",
            lambda p=img_path, a=analysis: module.build(p, "adaptive", "dark", analysis=a),
            loop=True,
        )
        record(
            f"{tag}.build_adaptive_light",
            lambda p=img_path, a=analysis: module.build(p, "adaptive", "light", analysis=a),
            loop=True,
        )
        record(f"{tag}.build_safe_dark", lambda a=analysis: module.build_safe(a, "dark"), loop=True)
        record(f"{tag}.validate", lambda s=scheme: module.validate(s), loop=True)
        record(f"{tag}.to_pywal", lambda s=scheme, p=img_path: module.to_pywal(s, p), loop=True)
        record(f"{tag}.kitty_extra", lambda s=scheme: module.kitty_extra(s), loop=True)

        prof = {"version": 1, "components": [], "wallpaper": img_path, "mode": "adaptive", "polarity": "dark",
                "resolutions": {}, "set_wallpaper": False, "restore_wallpaper": False}
        record(f"{tag}.palette_fresh", lambda pr=prof: theme.palette(pr))
        record(f"{tag}.preview_miss", lambda pr=prof: theme.palette(pr, cached=True))
        record(f"{tag}.preview_hit", lambda pr=prof: theme.palette(pr, cached=True), loop=True)
        record(f"{tag}.preview_polarity_flip", lambda pr=prof: theme.palette(dict(pr, polarity="light"), cached=True))

    sample_palette = theme.palette({
        "version": 1, "components": [], "wallpaper": str(root / "images/4k.png"),
        "mode": "adaptive", "polarity": "dark", "resolutions": {},
        "set_wallpaper": False, "restore_wallpaper": False,
    })
    for comp in ("kitty", "ghostty", *sorted(integrations.FILES)):
        record(f"render.{comp}", lambda c=comp: theme.render(c, sample_palette), loop=True)
    # Also ensure paths is clean
    assert paths.home == root
    return results


def worker_functions(root, config):
    from linux_theming import (
        applications,
        changes,
        formats,
        gtkcss,
        integrations,
        inventory,
        merge,
        presentation,
        rofi,
        service,
        structured,
        theme,
    )
    from linux_theming.paths import Paths

    paths = Paths.current()
    results = {}

    def record(name, fn, *, loop=True):
        if loop:
            w, c = _time_inner_loop(fn)
            results[f"{name}.wall_ms"] = w
            results[f"{name}.cpu_ms"] = c
            return fn()
        val, w, c, _ = _time_once(fn)
        results[f"{name}.wall_ms"] = w
        results[f"{name}.cpu_ms"] = c
        return val

    # 1. formats
    ini_150 = "[General]\n" + "".join(f"key_{i}=value_{i}\n" for i in range(150))
    kde_text = (REPO / "tests/fixtures/kde/BreezeDark.colors").read_text()
    qt_text = (root / "config/qt5ct/qt5ct.conf").read_text()
    record("formats.ini_entries_150", lambda: formats.ini_entries(ini_150))
    record("formats.ini_entries_kde", lambda: formats.ini_entries(kde_text, kde=True))
    record("formats.ini_entries_qsettings", lambda: formats.ini_entries(qt_text))
    record("formats.ini_edit_10", lambda: formats.ini(ini_150, {"General": {f"key_{i}": "new" for i in range(10)}}))
    kde_updates = {"Colors:Window": {"BackgroundNormal": "30,30,46", "ForegroundNormal": "205,214,244"},
                   "Colors:View": {"BackgroundNormal": "30,30,46", "ForegroundNormal": "205,214,244"}}
    record("formats.ini_edit_kde", lambda: formats.ini(kde_text, kde_updates, kde=True))
    record("formats.ini_edit_qsettings", lambda: formats.ini(
        qt_text, {"Appearance": {"custom_palette": "true", "color_scheme_path": "/tmp/qt-colors.conf"}},
        same=formats.qsettings_same,
    ))
    alacritty_text = (root / "config/alacritty/alacritty.toml").read_text()
    alacritty_rendered = '[colors.primary]\nbackground = "#1e1e2e"\nforeground = "#cdd6f4"\n'
    record("formats.alacritty", lambda: formats.alacritty(alacritty_text, alacritty_rendered), loop=False)
    css_250 = "/* header */\n" + "\n".join(
        f"/* c{i} */ @import url(\"inc{i % 3}.css\");\n.cls-{i} {{ color: #111; }}" if i < 3
        else f".cls-{i} {{ color: #111; background: #222; }}"
        for i in range(250)
    )
    record("formats.css_without_comments", lambda: formats.css_without_comments(css_250))
    record("formats.css_imports", lambda: formats.css_imports(css_250))
    record("formats.css", lambda: formats.css(css_250, "window { color: #cdd6f4; }\n"))

    # 2. structured (JSON/JSONC)
    jsonc_1k = build_vscode_jsonc(num_extra_keys=15, include_colors=True)
    jsonc_12k = build_vscode_jsonc(num_extra_keys=260, include_colors=True)
    jsonc_50k = build_vscode_jsonc(num_extra_keys=1100, include_colors=True)
    record("structured.document_1k", lambda: structured.document(jsonc_1k))
    record("structured.document_12k", lambda: structured.document(jsonc_12k))
    record("structured.document_50k", lambda: structured.document(jsonc_50k), loop=False)
    record("structured.update_1_key_12k", lambda: structured.update(jsonc_12k, {("editor.fontSize",): 14}), loop=False)

    palette_val = theme.palette({
        "version": 1, "components": [], "wallpaper": str(root / "images" / config["image"]),
        "mode": "adaptive", "polarity": "dark", "resolutions": {},
        "set_wallpaper": False, "restore_wallpaper": False,
    })
    vsc_edits = {("workbench.colorCustomizations", k): v
                 for k, v in applications.vscode_colors(integrations.colors(palette_val)).items()}
    record("structured.update_47_empty", lambda: structured.update("{}", vsc_edits), loop=False)
    record("structured.update_47_12k", lambda: structured.update(jsonc_12k, vsc_edits), loop=False)
    record("structured.update_47_50k", lambda: structured.update(jsonc_50k, vsc_edits), loop=False)

    ours_12k = structured.update(jsonc_12k, vsc_edits)
    theirs_12k = structured.update(jsonc_12k, {("editor.tabSize",): 2})
    record("structured.merge_12k", lambda: structured.merge(jsonc_12k, theirs_12k, ours_12k), loop=False)

    # 3. rofi & gtkcss
    rofi_text = (root / "config/rofi/config.rasi").read_text()
    rofi_custom = (root / "config/rofi/custom.rasi").read_text()
    rofi_colors = integrations.colors(palette_val)
    record("rofi.tokens_custom", lambda: rofi.tokens(rofi_custom))
    record("rofi.parse_custom", lambda: rofi.parse(rofi_custom))
    record("rofi.transform", lambda: rofi.transform(paths, root / "config/rofi/config.rasi", rofi_text, rofi_colors), loop=False)
    record("gtkcss.gtk3", lambda: gtkcss.gtk3(rofi_colors))
    record("gtkcss.thunar", lambda: gtkcss.thunar(rofi_colors))

    # 4. merge
    base_lines = "\n".join(f"setting_{i} = {i}" for i in range(150)) + "\n"
    theirs_lines = base_lines.replace("setting_10 = 10", "setting_10 = 99")
    ours_lines = base_lines + "# BEGIN\ncolor = #111\n# END\n"
    record("merge.lines_150", lambda: merge.lines(base_lines, theirs_lines, ours_lines), loop=False)
    kde_theirs = formats.ini(kde_text, {"General": {"font": "Sans,10"}}, kde=True)
    kde_ours = formats.ini(kde_text, kde_updates, kde=True)
    record("merge.ini_kde", lambda: merge.ini(kde_text, kde_theirs, kde_ours, kde=True), loop=False)

    # 5. changes & presentation
    conf_200 = "\n".join(f"opt_{i} {i}" for i in range(200)) + "\n"
    kitty_conf = root / "config/kitty/kitty.conf"
    kitty_conf.write_text(conf_200)
    snap = record("changes.snapshot_200", lambda: changes.snapshot(kitty_conf))
    record("changes.digest", lambda: changes.digest(snap))
    record("changes.change_diff_200", lambda: changes.change(kitty_conf, conf_200 + "background #000000\n", paths.config), loop=False)

    # Restore populated fixture before building an 11-component plan for presentation
    build_populated_fixture(root, root / "images", config["image"])
    prof11 = {
        "version": 1, "components": list(POPULATED_MANAGED),
        "wallpaper": str(root / "images" / config["image"]),
        "mode": "adaptive", "polarity": "dark",
        "resolutions": {c: {"replace_colors": True} for c in POPULATED_MANAGED},
        "set_wallpaper": False, "restore_wallpaper": False,
    }
    plan11 = service.make_plan(paths, prof11)
    disc = inventory.discover(paths)
    prev = service.load_profile(paths)
    record("presentation.order_components", lambda: presentation.order_components(disc["components"]))
    record("presentation.review_summary", lambda: presentation.review_summary(paths, plan11, prev))
    record("presentation.review_items", lambda: presentation.review_items(paths, plan11, prev))
    return results


def worker_lifecycle(root, config):
    from linux_theming import changes, launcher, service
    from linux_theming.paths import Paths

    paths = Paths.current()
    results = {}

    def record(name, fn):
        val, w, c, cc = _time_once(fn)
        results[f"{name}.wall_ms"] = w
        results[f"{name}.cpu_ms"] = c
        if cc > 0:
            results[f"{name}.child_cpu_ms"] = cc
        return val

    mode = config.get("case", "tmpfs")
    # Run isolated sub-workspaces inside root so each lifecycle is clean
    for variant, populated, comps in (
        ("single_kitty", False, ["kitty"]),
        ("multi_11_empty", False, list(POPULATED_MANAGED)),
        ("multi_11_populated", True, list(POPULATED_MANAGED)),
    ):
        sub = root / ("lc_" + variant)
        if populated:
            build_populated_fixture(sub, root / "images", config["image"])
        else:
            build_minimal_fixture(sub, root / "images", config["image"], history=0, library=0, components=comps)
        old_env = dict(os.environ)
        try:
            os.environ.update({
                "HOME": str(sub),
                "XDG_CONFIG_HOME": str(sub / "config"),
                "XDG_DATA_HOME": str(sub / "data"),
                "XDG_STATE_HOME": str(sub / "state"),
                "XDG_CACHE_HOME": str(sub / "cache"),
                "XDG_RUNTIME_DIR": str(sub / "runtime"),
                "T3CODE_HOME": str(sub / ".t3"),
                "PATH": str(sub / "bin"),
            })
            sub_paths = Paths.current()
            dark_profile = {
                "version": 1, "components": list(comps),
                "wallpaper": str(sub / "images" / config["image"]),
                "mode": "adaptive", "polarity": "dark",
                "resolutions": {c: {"replace_colors": True} for c in comps},
                "set_wallpaper": False, "restore_wallpaper": False,
            }
            light_profile = dict(dark_profile, polarity="light")
            plan1 = record(
                f"{variant}.review_initial",
                lambda sp=sub_paths, dp=dark_profile: service.make_plan(sp, dp),
            )
            tx1 = record(
                f"{variant}.apply_initial",
                lambda sp=sub_paths, pl=plan1: service.apply_reviewed(sp, pl),
            )
            plan2 = record(
                f"{variant}.review_retheme",
                lambda sp=sub_paths, lp=light_profile: service.make_plan(sp, lp),
            )
            tx2 = record(
                f"{variant}.apply_retheme",
                lambda sp=sub_paths, pl=plan2: service.apply_reviewed(sp, pl),
            )
            record(
                f"{variant}.review_noop",
                lambda sp=sub_paths, lp=light_profile: service.make_plan(sp, lp),
            )
            disc_plan = record(
                f"{variant}.review_disconnect",
                lambda sp=sub_paths: service.make_plan(sp, service.DEFAULT_PROFILE),
            )
            disc_tx = record(
                f"{variant}.disconnect",
                lambda sp=sub_paths, pl=disc_plan: service.apply_reviewed(sp, pl),
            )
            record(
                f"{variant}.undo_disconnect",
                lambda sp=sub_paths, tid=disc_tx["id"]: changes.undo(sp, tid),
            )
            undo_rev = record(
                f"{variant}.review_undo",
                lambda sp=sub_paths, tid=tx2["id"]: changes.review_undo(sp, tid),
            )
            record(
                f"{variant}.undo",
                lambda sp=sub_paths, tid=tx2["id"], r=undo_rev: changes.undo(sp, tid, reviewed=r),
            )
            record(
                f"{variant}.undo_initial",
                lambda sp=sub_paths, tid=tx1["id"]: changes.undo(sp, tid),
            )
        finally:
            os.environ.clear()
            os.environ.update(old_env)

    if mode == "tmpfs":
        stub_app = root / "LauncherTarget.AppImage"
        stub_app.write_bytes(b"\x7fELF\x02\x01\x01\x00AI\x02" + b"\0" * 32)
        stub_app.chmod(0o755)
        reg_req = launcher._request({"executable": str(stub_app), "remove": False, "recover": False})
        reg_plan = record("launcher.plan_register", lambda: launcher._build(paths, reg_req, ephemeral=[]))
        if not reg_plan["applicable"]:
            raise RuntimeError(f"launcher.plan_register failed: {reg_plan['problems']}")
        record("launcher.apply_register", lambda: launcher._apply(paths, reg_plan, ephemeral=[]))
        rem_plan = record("launcher.plan_remove", lambda: launcher.plan(paths, None, remove=True))
        record("launcher.apply_remove", lambda: launcher.apply_reviewed(paths, rem_plan))
    return results


def worker_ipc(root, _config):
    from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

    from linux_theming import instance
    from linux_theming.paths import Paths

    class DoneBridge(QObject):
        done = Signal()

    paths = Paths.current()
    results = {}
    app = QCoreApplication([])
    bridge = DoneBridge()
    bridge.done.connect(app.quit)

    t0 = time.perf_counter()
    before_cpu = time.process_time()
    claimed = instance.claim(paths, "quick")
    if claimed.role != "primary":
        raise RuntimeError(f"Expected primary claim, got {claimed.role}: {claimed.message}")
    server = instance.server_class()(claimed, app)
    if not server.listen():
        raise RuntimeError("Primary IPC server failed to listen")
    results["claim_primary_listen.wall_ms"] = (time.perf_counter() - t0) * 1000
    results["claim_primary_listen.cpu_ms"] = (time.process_time() - before_cpu) * 1000

    received = []
    server.requested.connect(lambda req, notice, tok: received.append((req, notice, tok)))

    # 1. In-process secondary forward
    inproc = {}

    def _inproc_client():
        s0 = time.perf_counter()
        res = instance.claim(paths, "center", environ=os.environ, timeout=3.0)
        inproc["wall_ms"] = (time.perf_counter() - s0) * 1000
        inproc["role"] = res.role
        bridge.done.emit()

    t_client = threading.Thread(target=_inproc_client, daemon=True)
    QTimer.singleShot(0, t_client.start)
    app.exec()
    t_client.join(timeout=5)
    if inproc.get("role") != "forwarded" or len(received) != 1:
        raise RuntimeError(f"In-proc IPC forwarding failed: {inproc} {received}")
    results["inproc_forward_roundtrip.wall_ms"] = inproc["wall_ms"]

    # 2. Cold secondary process handoff (`python -m linux_theming --quick`)
    cold = {}

    def _cold_client():
        c_before = resource.getrusage(resource.RUSAGE_CHILDREN)
        s0 = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, "-m", "linux_theming", "--quick"],
            cwd=REPO, env=dict(os.environ), capture_output=True, text=True, timeout=30, check=False,
        )
        cold["wall_ms"] = (time.perf_counter() - s0) * 1000
        c_after = resource.getrusage(resource.RUSAGE_CHILDREN)
        cold["child_cpu_ms"] = (
            (c_after.ru_utime + c_after.ru_stime) - (c_before.ru_utime + c_before.ru_stime)
        ) * 1000
        cold["rc"] = proc.returncode
        cold["stderr"] = proc.stderr
        bridge.done.emit()

    t_cold = threading.Thread(target=_cold_client, daemon=True)
    QTimer.singleShot(0, t_cold.start)
    app.exec()
    t_cold.join(timeout=5)
    server.close()
    server.deleteLater()
    app.processEvents()
    if cold.get("rc") != 0 or len(received) != 2:
        raise RuntimeError(f"Cold secondary handoff failed: {cold} {received}")
    results["cold_secondary_handoff.wall_ms"] = cold["wall_ms"]
    results["cold_secondary_handoff.child_cpu_ms"] = cold["child_cpu_ms"]
    return results


def worker_imports(root, config):
    targets = (
        ("python_empty", ""),
        ("linux_theming_pkg", "import linux_theming"),
        ("core_pure", "import linux_theming.paths, linux_theming.formats, linux_theming.structured, "
                      "linux_theming.rofi, linux_theming.gtkcss, linux_theming.merge"),
        ("pil_image", "from PIL import Image"),
        ("palette_engine", "import linux_theming.palette, linux_theming.theme"),
        ("engine_full", "import linux_theming.service, linux_theming.inventory, linux_theming.integrations, "
                        "linux_theming.changes, linux_theming.wallpaper, linux_theming.wallpaper_startup, "
                        "linux_theming.launcher, linux_theming.presentation, linux_theming.library, "
                        "linux_theming.updates"),
        ("pyside6_core", "import PySide6.QtCore"),
        ("pyside6_gui_qml", "from PySide6.QtGui import QGuiApplication; "
                            "from PySide6.QtQml import QQmlApplicationEngine; "
                            "from PySide6.QtQuickControls2 import QQuickStyle; "
                            "import PySide6.QtNetwork, shiboken6"),
        ("linux_theming_gui", "import linux_theming.gui"),
    )
    results = {}
    env = dict(os.environ)
    for name, stmt in targets:
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        t0 = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, "-c", stmt], cwd=REPO, env=env, capture_output=True, text=True, check=False
        )
        wall_ms = (time.perf_counter() - t0) * 1000
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        if proc.returncode:
            raise RuntimeError(f"imports.{name} failed: {proc.stderr}")
        results[f"{name}.wall_ms"] = wall_ms
        results[f"{name}.cpu_ms"] = (
            (after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime)
        ) * 1000
    return results


def worker_boot(root, config):
    runners = [("source", [sys.executable, "-m", "linux_theming"], {})]
    if config.get("onedir"):
        runners.append(("onedir", [config["onedir"]], {}))
    if config.get("appimage"):
        runners.append(("appimage_fuse", [config["appimage"]], {}))
        runners.append(("appimage_extract", [config["appimage"]], {"APPIMAGE_EXTRACT_AND_RUN": "1"}))
    results = {}
    for label, cmd, extra_env in runners:
        for flag in ("--version", "--help"):
            case_key = f"{label}_{flag.lstrip('-')}"
            with tempfile.TemporaryDirectory(prefix="ltb-bootrun-", dir=root / "tmp") as sub:
                sub_root = Path(sub)
                for d in ("bin", "config", "data", "state", "cache", "runtime", "tmp", ".t3"):
                    (sub_root / d).mkdir(exist_ok=True)
                (sub_root / "runtime").chmod(0o700)
                _create_stubs(sub_root / "bin")
                env = worker_env(sub_root)
                env.update(extra_env)
                before = resource.getrusage(resource.RUSAGE_CHILDREN)
                t0 = time.perf_counter()
                proc = subprocess.run(
                    cmd + [flag], cwd=REPO, env=env, capture_output=True, text=True, check=False
                )
                wall_ms = (time.perf_counter() - t0) * 1000
                after = resource.getrusage(resource.RUSAGE_CHILDREN)
                if proc.returncode:
                    raise RuntimeError(f"boot.{case_key} failed: {proc.stderr}")
                # AppImage FUSE unmounts asynchronously right as the child exits.
                tmp_dir = sub_root / "tmp"
                for _ in range(100):
                    mounts = [p for p in tmp_dir.iterdir() if p.name.startswith(".mount_")]
                    if not mounts:
                        break
                    time.sleep(0.02)
                else:
                    fusermount = shutil.which("fusermount3")
                    for m in mounts:
                        if fusermount:
                            subprocess.run([fusermount, "-u", "-z", str(m)], capture_output=True, check=False)
                results[f"{case_key}.wall_ms"] = wall_ms
                results[f"{case_key}.cpu_ms"] = (
                    (after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime)
                ) * 1000
    return results


def worker_main(args):
    t_start = time.perf_counter()
    root = verify_worker_isolation(args.fixture)
    config = json.loads((root / "benchmark-fixture.json").read_text())
    handlers = {
        "imports": worker_imports,
        "boot": worker_boot,
        "reads": worker_reads,
        "populated": worker_populated,
        "palette": worker_palette,
        "functions": worker_functions,
        "lifecycle": worker_lifecycle,
        "ipc": worker_ipc,
    }
    res = handlers[args.group](root, config)
    usage = resource.getrusage(resource.RUSAGE_SELF)
    res["worker_total_wall_ms"] = (time.perf_counter() - t_start) * 1000
    res["worker_total_cpu_ms"] = (usage.ru_utime + usage.ru_stime) * 1000
    res["worker_max_rss_kib"] = usage.ru_maxrss
    print(PREFIX + json.dumps(res, sort_keys=True), flush=True)
    return 0


# ---------------------------------------------------------------------------
# Host-side group runners
# ---------------------------------------------------------------------------

def _parse_importtime(stderr_text, top_n=25):
    entries = []
    for line in stderr_text.splitlines():
        if not line.startswith("import time:"):
            continue
        match = re.match(r"import time:\s+(\d+)\s+\|\s+(\d+)\s+\|\s+(.+)$", line)
        if not match:
            continue
        self_us, cum_us, mod = int(match[1]), int(match[2]), match[3].strip()
        depth = (len(match[3]) - len(match[3].lstrip())) // 2
        entries.append({
            "module": mod,
            "depth": depth,
            "self_ms": round(self_us / 1000.0, 3),
            "cumulative_ms": round(cum_us / 1000.0, 3),
        })
    top_cum = sorted([e for e in entries if e["depth"] == 0], key=lambda x: -x["cumulative_ms"])[:top_n]
    top_self = sorted(entries, key=lambda x: -x["self_ms"])[:top_n]
    return top_cum, top_self


def _split_metric_cases(summary_metrics):
    """Group `<case>.<metric>` keys into `{case: {metric: stats}}`."""
    cases = {}
    for key, stats in summary_metrics.items():
        if key.startswith("worker_"):
            continue
        case_name, metric_name = key.split(".", 1) if "." in key else ("default", key)
        cases.setdefault(case_name, {})[metric_name] = stats
    return cases


def run_imports(raw_dir, cpus, repeats, assets_dir, tmpfs_root=Path("/tmp")):
    summary = run_worker_group("imports", "tmpfs", tmpfs_root, assets_dir, raw_dir, cpus, repeats)
    cases = _split_metric_cases(summary)
    for name, metrics in cases.items():
        print(f"  [imports] {name}: median {metrics['wall_ms']['median']:.1f} ms", flush=True)

    # Diagnostic -X importtime run (untimed)
    with tempfile.TemporaryDirectory(prefix="ltb-imptime-", dir=tmpfs_root) as tmp:
        root = Path(tmp)
        for d in ("bin", "config", "data", "state", "cache", "runtime", "tmp", ".t3"):
            (root / d).mkdir(exist_ok=True)
        (root / "runtime").chmod(0o700)
        res = run_systemd_command(
            [sys.executable, "-X", "importtime", "-c", "import linux_theming.gui"],
            cwd=REPO, env=worker_env(root), cpus=cpus,
            unit_name=f"ltb-importtime-{os.getpid()}",
        )
        if res["returncode"]:
            raise RuntimeError(f"importtime probe failed: {res['stderr']}")
        (raw_dir / "importtime.stderr").write_text(res["stderr"])
        top_cum, top_self = _parse_importtime(res["stderr"])
    return {"cases": cases, "importtime_top_cumulative": top_cum, "importtime_top_self": top_self}


def run_boot(raw_dir, cpus, repeats, assets_dir, appimage=None, onedir=None, tmpfs_root=Path("/tmp")):
    extra_cfg = {
        "appimage": str(appimage.resolve()) if appimage and appimage.is_file() else None,
        "onedir": str(onedir.resolve()) if onedir and onedir.is_file() else None,
    }
    summary = run_worker_group(
        "boot", "tmpfs", tmpfs_root, assets_dir, raw_dir, cpus, repeats, extra_cfg=extra_cfg
    )
    cases = _split_metric_cases(summary)
    for name, metrics in cases.items():
        print(f"  [boot] {name}: median {metrics['wall_ms']['median']:.1f} ms", flush=True)
    return {"cases": cases}


def run_worker_group(
    group, case_name, fixture_parent, assets_dir, raw_dir, cpus, repeats, *, populated=False, extra_cfg=None
):
    samples = []
    for idx in range(repeats):
        with tempfile.TemporaryDirectory(prefix="ltb-", dir=fixture_parent) as tmp:
            root = Path(tmp)
            if populated:
                cfg = build_populated_fixture(root, assets_dir, "4k.png")
            else:
                cfg = build_minimal_fixture(root, assets_dir, "4k.png", history=0, library=24)
            cfg["case"] = case_name
            if extra_cfg:
                cfg.update(extra_cfg)
            (root / "benchmark-fixture.json").write_text(json.dumps(cfg))
            env = worker_env(root)
            res = run_systemd_command(
                [sys.executable, str(Path(__file__).resolve()), "_worker",
                 "--fixture", str(root), "--group", group],
                cwd=REPO, env=env, cpus=cpus,
                unit_name=f"ltb-{group}-{case_name}-{idx}-{os.getpid()}",
            )
            (raw_dir / f"{group}-{case_name}-{idx}.stdout").write_text(res["stdout"])
            (raw_dir / f"{group}-{case_name}-{idx}.stderr").write_text(res["stderr"])
            lines = [ln[len(PREFIX):] for ln in res["stdout"].splitlines() if ln.startswith(PREFIX)]
            if res["returncode"] or len(lines) != 1:
                raise RuntimeError(f"Worker {group}.{case_name} failed ({res['returncode']}): {res['stderr']}")
            samples.append(json.loads(lines[0]))
    print(f"  [{group}] {case_name} ({repeats} repeats) done", flush=True)
    return summarize_samples(samples)


def _normalize_lab_summary(lab_json):
    samples = lab_json["samples"]
    out = {}
    for metric, stats in lab_json["summary"].items():
        vals = []
        if metric in samples[0].get("marks", {}):
            vals = [s["marks"][metric] for s in samples if metric in s["marks"]]
        elif "." in metric:
            pname, mname = metric.split(".", 1)
            vals = [p[mname] for s in samples for p in s["phases"] if p["name"] == pname and mname in p]
        elif metric in samples[0]:
            vals = [s[metric] for s in samples if metric in s]
        mean_val = round(statistics.fmean(vals), 4) if vals else round(stats["median"], 4)
        unit = "kib" if metric == "max_rss_kib" else "ms"
        out[metric] = {
            "n": stats["n"],
            "median": round(stats["median"], 4),
            "mean": mean_val,
            "min": round(stats["min"], 4),
            "max": round(stats["max"], 4),
            "p95": round(stats["p95_nearest_rank"], 4),
            "unit": unit,
        }
    # Cache & runtime directory counts when available
    if samples and "qt_cache_after" in samples[0]:
        out["qt_cache_files_before_count"] = summarize_values(
            [len(s["qt_cache_before"]) for s in samples], unit="count"
        )
        out["qt_cache_files_after_count"] = summarize_values(
            [len(s["qt_cache_after"]) for s in samples], unit="count"
        )
        out["qt_cache_new_files_count"] = summarize_values(
            [len(set(s["qt_cache_after"]) - set(s["qt_cache_before"])) for s in samples], unit="count"
        )
    if samples and "runtime_directories_after" in samples[0]:
        out["runtime_dirs_before_count"] = summarize_values(
            [len(s["runtime_directories_before"]) for s in samples], unit="count"
        )
        out["runtime_dirs_after_count"] = summarize_values(
            [len(s["runtime_directories_after"]) for s in samples], unit="count"
        )
    return out


def run_lab_case(label, lab_args, raw_dir, cpus, quota=100, timeout=1800):
    lab_script = REPO / "scripts/performance-lab.py"
    env = sanitized_host_env()
    res = run_systemd_command(
        [sys.executable, str(lab_script), "--output", str(raw_dir), "--label", label, *lab_args],
        cwd=REPO, env=env, cpus=cpus, quota=quota,
        unit_name=f"ltb-lab-{label}-{os.getpid()}", timeout=timeout, isolate_env=False,
    )
    (raw_dir / f"{label}.driver.log").write_text(res["stdout"] + "\n" + res["stderr"])
    if res["returncode"]:
        raise RuntimeError(f"performance-lab {label} failed ({res['returncode']}):\n{res['stderr'][-2000:]}")
    return json.loads((raw_dir / f"{label}.json").read_text())


def summarize_pstats_dir(profile_dir, top_n=15):
    result = {}
    if not profile_dir.is_dir():
        return result
    for path in sorted(profile_dir.glob("*.pstats")):
        stats = pstats.Stats(str(path))
        by_cum = []
        for func, (_cc, nc, tt, ct, _) in sorted(stats.stats.items(), key=lambda kv: -kv[1][3])[:top_n]:
            by_cum.append({
                "func": f"{func[0]}:{func[1]}:{func[2]}",
                "calls": nc, "self_ms": round(tt * 1000, 3), "cum_ms": round(ct * 1000, 3),
            })
        by_self = []
        for func, (_cc, nc, tt, ct, _) in sorted(stats.stats.items(), key=lambda kv: -kv[1][2])[:top_n]:
            by_self.append({
                "func": f"{func[0]}:{func[1]}:{func[2]}",
                "calls": nc, "self_ms": round(tt * 1000, 3), "cum_ms": round(ct * 1000, 3),
            })
        result[path.stem] = {"top_cumulative": by_cum, "top_self": by_self}
    return result


def summarize_traces(calls):
    agg = {}
    for ev in calls:
        item = agg.setdefault(ev["name"], {"calls": 0, "wall_ms": 0.0, "thread_cpu_ms": 0.0})
        item["calls"] += 1
        item["wall_ms"] += ev["wall_ms"]
        item["thread_cpu_ms"] += ev["thread_cpu_ms"]
    return {
        name: {
            "calls": data["calls"],
            "wall_ms": round(data["wall_ms"], 3),
            "thread_cpu_ms": round(data["thread_cpu_ms"], 3),
        }
        for name, data in sorted(agg.items(), key=lambda kv: -kv[1]["wall_ms"])
    }


def run_benchmark(args):
    cpus = validate_physical_cpus(args.cpus)
    if not 1 <= args.repeats <= 100:
        raise ValueError("--repeats must be between 1 and 100")
    xvfb = args.xvfb.resolve() if args.xvfb else None
    if xvfb and not xvfb.is_file():
        raise ValueError(f"Xvfb not found: {xvfb}")
    appimage = args.appimage.resolve() if args.appimage else None
    onedir = args.onedir.resolve() if args.onedir else None
    groups = ALL_GROUPS if args.groups == "all" else tuple(
        g.strip() for g in args.groups.split(",") if g.strip()
    )
    unknown = set(groups) - set(ALL_GROUPS)
    if unknown:
        raise ValueError(f"Unknown groups: {sorted(unknown)}")

    output = args.output.resolve()
    raw_dir = output / "raw"
    output.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    tmpfs_root = args.tmpfs_root.resolve()
    tmpfs_root.mkdir(parents=True, exist_ok=True)
    tmpfs_str = str(tmpfs_root)
    assets_tmpfs = tmpfs_root / f"ltb-assets-{os.getpid()}"
    assets_disk = raw_dir / "assets"
    try:
        manifest = prepare_assets(assets_tmpfs)
        prepare_assets(assets_disk)

        from linux_theming import __version__

        metadata = {
            "schema_version": 1,
            "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "version": __version__,
            "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
            "dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO)),
            "platform": platform.platform(),
            "cpu_model": next(
                (ln.split(":", 1)[1].strip() for ln in Path("/proc/cpuinfo").read_text().splitlines()
                 if ln.startswith("model name")),
                "unknown",
            ),
            "cpus": cpus,
            "quota_percent": 100,
            "repeats": args.repeats,
            "xvfb": str(xvfb) if xvfb else None,
            "python": sys.version.split()[0],
            "fixture_storage": {"tmpfs": storage_info(tmpfs_root), "disk": storage_info(output)},
            "loadavg_before": list(os.getloadavg()),
            "assets": manifest,
            "source_hashes": {
                str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted((REPO / "linux_theming").rglob("*"))
                if p.suffix in (".py", ".qml")
            },
            "binary_hashes": {
                k: hashlib.sha256(p.read_bytes()).hexdigest()
                for k, p in (("python", Path(sys.executable)), ("onedir", onedir), ("appimage", appimage))
                if p and p.is_file()
            },
            "groups": {},
        }

        if "imports" in groups:
            print("[group] imports", flush=True)
            metadata["groups"]["imports"] = run_imports(raw_dir, cpus, args.repeats, assets_tmpfs, tmpfs_root=tmpfs_root)

        if "boot" in groups:
            print("[group] boot", flush=True)
            metadata["groups"]["boot"] = run_boot(
                raw_dir, cpus, args.repeats, assets_tmpfs, appimage=appimage, onedir=onedir, tmpfs_root=tmpfs_root
            )

        if "ipc" in groups:
            print("[group] ipc", flush=True)
            metadata["groups"]["ipc"] = {
                "cases": {"tmpfs": run_worker_group("ipc", "tmpfs", tmpfs_root, assets_tmpfs, raw_dir, cpus, args.repeats)}
            }

        if "reads" in groups:
            print("[group] reads", flush=True)
            metadata["groups"]["reads"] = {
                "cases": {
                    "tmpfs": run_worker_group("reads", "tmpfs", tmpfs_root, assets_tmpfs, raw_dir, cpus, args.repeats),
                    "disk": run_worker_group("reads", "disk", raw_dir, assets_disk, raw_dir, cpus, args.repeats),
                }
            }

        if "populated" in groups:
            print("[group] populated", flush=True)
            metadata["groups"]["populated"] = {
                "cases": {
                    "tmpfs": run_worker_group(
                        "populated", "tmpfs", tmpfs_root, assets_tmpfs, raw_dir, cpus, args.repeats, populated=True
                    )
                }
            }

        if "palette" in groups:
            print("[group] palette", flush=True)
            metadata["groups"]["palette"] = {
                "cases": {
                    "tmpfs": run_worker_group(
                        "palette", "tmpfs", tmpfs_root, assets_tmpfs, raw_dir, cpus, args.repeats
                    )
                }
            }

        if "functions" in groups:
            print("[group] functions", flush=True)
            metadata["groups"]["functions"] = {
                "cases": {
                    "tmpfs": run_worker_group(
                        "functions", "tmpfs", tmpfs_root, assets_tmpfs, raw_dir, cpus, args.repeats, populated=True
                    )
                }
            }

        if "lifecycle" in groups:
            print("[group] lifecycle", flush=True)
            metadata["groups"]["lifecycle"] = {
                "cases": {
                    "tmpfs": run_worker_group(
                        "lifecycle", "tmpfs", tmpfs_root, assets_tmpfs, raw_dir, cpus, args.repeats
                    ),
                    "disk": run_worker_group(
                        "lifecycle", "disk", raw_dir, assets_disk, raw_dir, cpus, args.repeats
                    ),
                }
            }

        disp = ["--xvfb", str(xvfb)] if xvfb else []
        rep_arg = ["--repeats", str(args.repeats)]

        if "wallpaper" in groups:
            if not xvfb:
                raise ValueError("wallpaper group requires --xvfb")
            print("[group] wallpaper", flush=True)
            wp_cases = {}
            for img_arg, cname in (("1080.jpg", "1080_jpg"), ("4k.png", "4k_png")):
                data = run_lab_case(
                    f"wallpaper_{cname}",
                    ["--scenario", "wallpaper", "--image", img_arg, "--fixture-parent", tmpfs_str, *rep_arg, *disp],
                    raw_dir, cpus,
                )
                wp_cases[cname] = _normalize_lab_summary(data)
            metadata["groups"]["wallpaper"] = {"cases": wp_cases}

        if "native" in groups:
            print("[group] native", flush=True)
            data = run_lab_case(
                "native_gnome_terminal",
                ["--scenario", "native", "--fixture-parent", tmpfs_str, *rep_arg],
                raw_dir, cpus,
            )
            metadata["groups"]["native"] = {"cases": {"gnome_terminal": _normalize_lab_summary(data)}}

        if "bundle" in groups:
            print("[group] bundle", flush=True)
            bundle_specs = [
                ("source_quick_cold_tmpfs", ["--startup-only", "--library", "0", "--fixture-parent", tmpfs_str, *disp]),
                ("source_quick_warm_tmpfs", ["--startup-only", "--library", "0", "--warm-qml-cache", "--fixture-parent", tmpfs_str, *disp]),
                ("source_quick_cold_disk", ["--startup-only", "--library", "0", *disp]),
                ("source_quick_warm_disk", ["--startup-only", "--library", "0", "--warm-qml-cache", *disp]),
                ("source_center_cold_tmpfs", ["--startup-only", "--library", "0", "--center", "--fixture-parent", tmpfs_str, *disp]),
            ]
            if onedir and onedir.is_file():
                bundle_specs += [
                    ("onedir_quick_cold_tmpfs", ["--startup-only", "--library", "0", "--fixture-parent", tmpfs_str, "--command", str(onedir), *disp]),
                    ("onedir_quick_warm_tmpfs", ["--startup-only", "--library", "0", "--warm-qml-cache", "--fixture-parent", tmpfs_str, "--command", str(onedir), *disp]),
                ]
            if appimage and appimage.is_file():
                bundle_specs += [
                    ("appimage_fuse_cold_tmpfs", ["--startup-only", "--library", "0", "--fixture-parent", tmpfs_str, "--command", str(appimage), *disp]),
                    ("appimage_fuse_warm_tmpfs", ["--startup-only", "--library", "0", "--warm-qml-cache", "--fixture-parent", tmpfs_str, "--command", str(appimage), *disp]),
                    ("appimage_fuse_cold_disk", ["--startup-only", "--library", "0", "--command", str(appimage), *disp]),
                    ("appimage_fuse_warm_disk", ["--startup-only", "--library", "0", "--warm-qml-cache", "--command", str(appimage), *disp]),
                    ("appimage_extract_cold_tmpfs", ["--startup-only", "--library", "0", "--extract-and-run", "--fixture-parent", tmpfs_str, "--command", str(appimage), *disp]),
                    ("appimage_extract_warm_tmpfs", ["--startup-only", "--library", "0", "--extract-and-run", "--warm-qml-cache", "--fixture-parent", tmpfs_str, "--command", str(appimage), *disp]),
                ]
            bundle_cases = {}
            for cname, b_args in bundle_specs:
                data = run_lab_case(f"bundle_{cname}", [*rep_arg, *b_args], raw_dir, cpus)
                bundle_cases[cname] = _normalize_lab_summary(data)
            metadata["groups"]["bundle"] = {"cases": bundle_cases}

        if "gui" in groups:
            print("[group] gui", flush=True)
            gui_specs = [
                ("gui_h0_tmpfs", ["--history", "0", "--fixture-parent", tmpfs_str, *disp], 100),
                ("gui_h100_tmpfs", ["--history", "100", "--fixture-parent", tmpfs_str, *disp], 100),
                ("gui_h100_disk", ["--history", "100", *disp], 100),
                ("gui_h1000_start_tmpfs", ["--history", "1000", "--startup-only", "--library", "0", "--fixture-parent", tmpfs_str, *disp], 100),
                ("gui_center_tmpfs", ["--center", "--fixture-parent", tmpfs_str, *disp], 100),
                ("gui_managed_warm_tmpfs", ["--managed", "--all-components", "--warm-qml-cache", "--fixture-parent", tmpfs_str, *disp], 100),
                ("gui_h100_dual_tmpfs", ["--history", "100", "--fixture-parent", tmpfs_str, *disp], 200),
            ]
            gui_cases = {}
            for cname, g_args, quota in gui_specs:
                data = run_lab_case(cname, [*rep_arg, *g_args], raw_dir, cpus, quota=quota)
                gui_cases[cname] = _normalize_lab_summary(data)
                if "pillow" in data["samples"][0]:
                    metadata.setdefault("pillow", data["samples"][0].get("pillow"))
                    metadata.setdefault("pyside", data["samples"][0].get("pyside"))
            metadata["groups"]["gui"] = {"cases": gui_cases}

        if "profile" in groups:
            print("[group] profile", flush=True)
            prof_cases = {}
            prof_specs = [
                ("profile_gui", ["--repeats", "1", "--trace", "--profile", "--history", "25", "--fixture-parent", tmpfs_str, *disp]),
                ("profile_engine", ["--repeats", "1", "--trace", "--profile", "--scenario", "engine", "--all-components", "--fixture-parent", tmpfs_str]),
                ("profile_native", ["--repeats", "1", "--trace", "--scenario", "native", "--fixture-parent", tmpfs_str]),
            ]
            if xvfb:
                prof_specs.append(("profile_wallpaper", ["--repeats", "1", "--trace", "--scenario", "wallpaper", "--fixture-parent", tmpfs_str, *disp]))
            for cname, p_args in prof_specs:
                data = run_lab_case(cname, p_args, raw_dir, cpus)
                prof_dir = raw_dir / f"{cname}-0-profiles"
                prof_cases[cname] = {
                    "summary": _normalize_lab_summary(data),
                    "pstats_top": summarize_pstats_dir(prof_dir),
                    "traces_summary": summarize_traces(data["samples"][0].get("calls", [])),
                }
            metadata["groups"]["profile"] = {"cases": prof_cases}

        metadata["loadavg_after"] = list(os.getloadavg())
        summary_path = output / "summary.json"
        summary_path.write_text(json.dumps(metadata, indent=2) + "\n")
        print(f"Saved summary to {summary_path}", flush=True)
        return 0
    finally:
        shutil.rmtree(assets_tmpfs, ignore_errors=True)


# ---------------------------------------------------------------------------
# Comparator
# ---------------------------------------------------------------------------

def _is_metric(obj):
    return isinstance(obj, dict) and {"median", "min", "max"}.issubset(obj)


def compare_summaries(base_doc, cand_doc, *, threshold=5.0, groups=None):
    rows = []
    base_groups = base_doc.get("groups", {})
    cand_groups = cand_doc.get("groups", {})
    selected = set(groups) if groups else (set(base_groups) | set(cand_groups))
    for group in sorted(selected):
        bcases = base_groups.get(group, {}).get("cases", {})
        ccases = cand_groups.get(group, {}).get("cases", {})
        for case in sorted(set(bcases) & set(ccases)):
            bmetrics = bcases[case]
            cmetrics = ccases[case]
            for metric in sorted(set(bmetrics) & set(cmetrics)):
                bm, cm = bmetrics[metric], cmetrics[metric]
                if not (_is_metric(bm) and _is_metric(cm)):
                    continue
                bmed, cmed = bm["median"], cm["median"]
                delta = cmed - bmed
                pct = ((cmed - bmed) / bmed * 100.0) if bmed > 0 else 0.0
                if pct <= -threshold and cm["max"] < bm["min"]:
                    verdict = "FASTER"
                elif pct >= threshold and cm["min"] > bm["max"]:
                    verdict = "SLOWER"
                elif pct <= -threshold:
                    verdict = "likely_faster"
                elif pct >= threshold:
                    verdict = "likely_slower"
                else:
                    verdict = "unchanged"
                rows.append({
                    "group": group,
                    "case": case,
                    "metric": metric,
                    "unit": cm.get("unit", bm.get("unit", "ms")),
                    "base_median": bmed,
                    "cand_median": cmed,
                    "base_range": [bm["min"], bm["max"]],
                    "cand_range": [cm["min"], cm["max"]],
                    "delta": round(delta, 4),
                    "delta_pct": round(pct, 2),
                    "verdict": verdict,
                })
    counts = {k: sum(1 for r in rows if r["verdict"] == k)
              for k in ("FASTER", "likely_faster", "unchanged", "likely_slower", "SLOWER")}
    return {"rows": rows, "counts": counts}


def format_comparison(base_doc, cand_doc, comp, *, markdown=False):
    lines = [
        f"Baseline:  v{base_doc.get('version', '?')} ({base_doc.get('commit', '?')[:8]}) | "
        f"{base_doc.get('cpu_model', '?')} | repeats={base_doc.get('repeats', '?')}",
        f"Candidate: v{cand_doc.get('version', '?')} ({cand_doc.get('commit', '?')[:8]}) | "
        f"{cand_doc.get('cpu_model', '?')} | repeats={cand_doc.get('repeats', '?')}",
        "Summary counts: " + ", ".join(f"{k}={v}" for k, v in comp["counts"].items()),
        "",
    ]
    rows = comp["rows"]
    regressions = sorted([r for r in rows if r["delta_pct"] > 0], key=lambda r: -r["delta_pct"])[:15]
    speedups = sorted([r for r in rows if r["delta_pct"] < 0], key=lambda r: r["delta_pct"])[:15]

    def _table(title, subset):
        if not subset:
            return []
        out = [f"### {title}" if markdown else f"=== {title} ==="]
        if markdown:
            out.append("| Group | Case | Metric | Base | Cand | Delta | Verdict |")
            out.append("| --- | --- | --- | ---: | ---: | ---: | --- |")
            for r in subset:
                out.append(
                    f"| {r['group']} | {r['case']} | {r['metric']} | "
                    f"{r['base_median']:.3f} | {r['cand_median']:.3f} | "
                    f"{r['delta_pct']:+.2f}% | {r['verdict']} |"
                )
        else:
            for r in subset:
                out.append(
                    f"  {r['group']}.{r['case']}.{r['metric']}: "
                    f"{r['base_median']:.3f} -> {r['cand_median']:.3f} {r['unit']} "
                    f"({r['delta_pct']:+.2f}%, {r['verdict']})"
                )
        out.append("")
        return out

    lines.extend(_table("Top Regressions", [r for r in regressions if r["verdict"] in ("SLOWER", "likely_slower")]))
    lines.extend(_table("Top Speedups", [r for r in speedups if r["verdict"] in ("FASTER", "likely_faster")]))
    lines.extend(_table("All Metrics", rows))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcommand", required=True)

    run_p = sub.add_parser("run", help="Run isolated runtime benchmarks under systemd-run")
    run_p.add_argument("--output", type=Path, required=True)
    run_p.add_argument("--cpus", default="6,7")
    run_p.add_argument("--xvfb", type=Path)
    run_p.add_argument("--repeats", type=int, default=5)
    run_p.add_argument("--groups", default="all")
    run_p.add_argument("--appimage", type=Path)
    run_p.add_argument("--onedir", type=Path)
    run_p.add_argument("--tmpfs-root", type=Path, default=Path("/tmp"))

    cmp_p = sub.add_parser("compare", help="Compare two summary.json baseline/candidate files")
    cmp_p.add_argument("baseline", type=Path)
    cmp_p.add_argument("candidate", type=Path)
    cmp_p.add_argument("--threshold", type=float, default=5.0)
    cmp_p.add_argument("--groups")
    cmp_p.add_argument("--markdown", action="store_true")

    wrk_p = sub.add_parser("_worker", help=argparse.SUPPRESS)
    wrk_p.add_argument("--fixture", type=Path, required=True)
    wrk_p.add_argument(
        "--group",
        choices=("imports", "boot", "reads", "populated", "palette", "functions", "lifecycle", "ipc"),
        required=True,
    )

    args = parser.parse_args()
    if args.subcommand == "_worker":
        return worker_main(args)
    if args.subcommand == "run":
        return run_benchmark(args)
    if args.subcommand == "compare":
        base_doc = json.loads(args.baseline.read_text())
        cand_doc = json.loads(args.candidate.read_text())
        groups = [g.strip() for g in args.groups.split(",") if g.strip()] if args.groups else None
        comp = compare_summaries(base_doc, cand_doc, threshold=args.threshold, groups=groups)
        print(format_comparison(base_doc, cand_doc, comp, markdown=args.markdown))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
