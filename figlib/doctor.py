"""Is this machine ready to build and render decks? One line per check, and the command that fixes it.

    python -m figlib.doctor            # Python, figlib, extras, Chromium, the render engine, fonts
    python -m figlib.doctor --full     # also build and render the starter talk, with timings
    python -m figlib.doctor --full --dir trial    # ... in ./trial, kept (default: a temp folder here, removed)

OK is ready, NOTE is worth knowing but works, FAIL breaks a figlib feature and is followed by the
exact command that fixes it on this OS. Exit 1 on any FAIL.

- Extras: the `deck` and `html` extras are FAIL when missing (outline, render, layers and the HTML
  tools need them); `video` and `structure` are NOTE, since most talks never use them.
- cairosvg that imports but can't load native cairo (Windows; a Mac without Homebrew's cairo) is a
  NOTE when Chromium launches, because `deck` draws PNG fallbacks with Chromium instead.
- Render engine: PowerPoint if installed, else LibreOffice (`render.pick_engine`). LibreOffice only
  as an Apptainer image (FIGLIB_LIBREOFFICE_SIF) runs on compute nodes, so outside a SLURM job that
  is a NOTE, not a FAIL; inside one, the image is asked for its version.
- Newer release: `git ls-remote` against GitHub, 10 s timeout, never a prompt; offline is a NOTE.
- Calibri is a NOTE either way: figlib measures and renders in its vendored Carlito (same metrics).
"""

from __future__ import annotations

import argparse
import importlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import figlib
from figlib import fonts

REPO = "https://github.com/bilalchaudhry03-commits/figlib"
LS_REMOTE_TIMEOUT_S = 10
SOFFICE_TIMEOUT_S = 120     # first start of LibreOffice inside an Apptainer image on NFS is slow
CHROMIUM_TIMEOUT_MS = 30000
MIN_PYTHON = (3, 10)

# (import name, pip name, extra, what needs it, FAIL when missing)
EXTRAS = [
    ("pptx", "python-pptx", "deck", "outline, deck, render", True),
    ("pypdfium2", "pypdfium2", "deck", "render (PDF -> slide PNGs)", True),
    ("cairosvg", "cairosvg", "deck", "deck PNG fallbacks for SVG figures (else Chromium draws them)", False),
    ("playwright", "playwright", "html", "check_layout, export_svg, layers, deck fallback PNGs", True),
    ("imageio_ffmpeg", "imageio-ffmpeg", "video", "anim, scene, clip (movies)", False),
    ("gemmi", "gemmi", "structure", "silhouette (protein outlines)", False),
    ("scipy", "scipy", "structure", "silhouette (protein outlines)", False),
]

_lines: list[tuple[str, str, str, str]] = []


def _say(status: str, what: str, detail: str, fix: str = "") -> None:
    _lines.append((status, what, detail, fix))
    print(f"{status:<5} {what:<18} {detail}")
    if fix:
        print(f"{'':<5} {'':<18} fix: {fix}")


def _py() -> str:
    """This interpreter, quoted for a shell: the fix must install into the Python that ran doctor."""
    exe = sys.executable
    return f'"{exe}"' if " " in exe else exe


def pip_fix(extra: str = "all", version: str | None = None) -> str:
    v = version or figlib.__version__
    return f'{_py()} -m pip install "figlib[{extra}] @ git+{REPO}.git@v{v}"'


def _version_tuple(tag: str):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag)
    return tuple(int(x) for x in m.groups()) if m else None


def latest_release(timeout: float = LS_REMOTE_TIMEOUT_S) -> str | None:
    """The newest vX.Y.Z tag on GitHub, or None (no git, offline, timeout). Never prompts."""
    try:
        r = subprocess.run(["git", "ls-remote", "--tags", REPO], capture_output=True, text=True,
                           timeout=timeout, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    found = [v for t in re.findall(r"refs/tags/(\S+)", r.stdout)
             if not t.endswith("^{}") and (v := _version_tuple(t))]      # ^{}: the peeled copy of a tag
    return ".".join(map(str, max(found))) if found else None


# --------------------------------------------------------------------------- checks

def check_python() -> None:
    v = sys.version_info
    if v >= MIN_PYTHON:
        _say("OK", "python", f"{v.major}.{v.minor}.{v.micro} ({sys.executable})")
        return
    fix = {"Darwin": "brew install python@3.12  (or the installer from https://www.python.org/downloads/)",
           "Windows": "winget install Python.Python.3.12"}.get(
        platform.system(), "install Python 3.10+ (your package manager, conda, or a cluster module)")
    _say("FAIL", "python", f"{v.major}.{v.minor}: figlib needs {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+", fix)


def check_figlib(online: bool = True) -> None:
    here = figlib.build_id()
    latest = latest_release() if online else None
    mine = _version_tuple(figlib.__version__)
    if not online:
        _say("OK", "figlib", f"{here}  (release check skipped)")
    elif latest is None:
        _say("NOTE", "figlib", f"{here}  (could not reach GitHub to check for a newer release)")
    elif mine and _version_tuple(latest) > mine:
        _say("NOTE", "figlib", f"{here}; v{latest} is out", pip_fix("all", latest))
    else:
        _say("OK", "figlib", f"{here} (latest release v{latest})")


def check_extras() -> dict:
    """Import each optional dependency; returns {import name: ok}."""
    from importlib import metadata
    ok = {}
    for mod, pipname, extra, need, hard in EXTRAS:
        try:
            importlib.import_module(mod)
            ok[mod] = True
            try:
                ver = metadata.version(pipname)
            except metadata.PackageNotFoundError:
                ver = "?"
            _say("OK", pipname, f"{ver}: {need}")
        except OSError as e:           # cairosvg without native cairo; judged with Chromium below
            ok[mod] = f"{type(e).__name__}: {str(e).splitlines()[0][:80]}"
        except ImportError:
            ok[mod] = False
            _say("FAIL" if hard else "NOTE", pipname, f"not installed: {need} [{extra}]", pip_fix(extra))
    return ok


def check_chromium(have_playwright: bool) -> bool:
    if not have_playwright:
        return False
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(timeout=CHROMIUM_TIMEOUT_MS)
            ver = b.version
            b.close()
        _say("OK", "chromium", f"{ver} launches")
        return True
    except Exception as e:
        msg = str(e)
        fix = f"{_py()} -m playwright install chromium"
        if "install-deps" in msg or "missing dependencies" in msg.lower():
            fix += f"  (then, Linux with sudo: {_py()} -m playwright install-deps chromium)"
        _say("FAIL", "chromium", f"won't launch ({type(e).__name__}: {msg.splitlines()[0][:100]})", fix)
        return False


def check_cairo(state, chromium: bool) -> None:
    if not isinstance(state, str):
        return                          # imported fine, or not installed (reported with the extras)
    if chromium:
        _say("NOTE", "cairosvg", f"no native cairo ({state}): deck draws PNG fallbacks with Chromium instead")
    else:
        fix = {"Darwin": "brew install cairo",
               "Windows": f"{_py()} -m playwright install chromium  (Windows has no native cairo; Chromium draws them)"}.get(
            platform.system(), "install the cairo library (e.g. `sudo apt install libcairo2`), or Chromium for the fallback")
        _say("FAIL", "cairosvg", f"no native cairo ({state}) and no Chromium: SVG figures get no PNG fallback", fix)


def _in_job() -> bool:
    return bool(os.environ.get("SLURM_JOB_ID"))


def check_engine() -> str | None:
    """Report the render engine. Returns "powerpoint" / "libreoffice" if renders can run here, else None."""
    from figlib import render
    install = render.INSTALL_HINT.get(platform.system(),
                                           "install LibreOffice (`sudo apt install libreoffice-impress`, or "
                                           "`sudo dnf install libreoffice-impress`; on a cluster, an Apptainer "
                                           "image named by FIGLIB_LIBREOFFICE_SIF)")
    try:
        engine = render.pick_engine()
    except ValueError as e:
        _say("FAIL", "render engine", str(e), "unset FIGLIB_RENDERER, or set it to powerpoint or libreoffice")
        return None
    except FileNotFoundError as e:
        if "FIGLIB_RENDERER" in str(e):
            _say("FAIL", "render engine", str(e), "unset FIGLIB_RENDERER")
        else:
            _say("FAIL", "render engine", "neither PowerPoint nor LibreOffice found: slides can't be rendered",
                 f"{install}, or set FIGLIB_SOFFICE to its soffice")
        return None
    if engine == "powerpoint":
        try:
            lo = " ".join(render.find_soffice())
            extra = f"; LibreOffice is the fallback ({lo})"
        except FileNotFoundError:
            extra = "; no LibreOffice to fall back to if PowerPoint automation is refused"
        _say("OK", "render engine", f"PowerPoint{extra}")
        return engine
    cmd = render.find_soffice()
    if cmd[0] == "apptainer":
        sif = Path(cmd[2])
        if not sif.exists():
            _say("FAIL", "render engine", f"FIGLIB_LIBREOFFICE_SIF={sif} does not exist",
                 "point FIGLIB_LIBREOFFICE_SIF at the LibreOffice .sif image")
            return None
        if not shutil.which("apptainer"):
            _say("FAIL", "render engine", "FIGLIB_LIBREOFFICE_SIF is set but `apptainer` is not on PATH here",
                 "run on a node with Apptainer (a compute node), or `module load apptainer`")
            return None
        if not _in_job():
            _say("NOTE", "render engine", f"LibreOffice via Apptainer image: renders run on compute nodes only ({sif.name})")
            return None
    if cmd[0] != "apptainer" and sys.platform == "win32":
        _say("OK", "render engine", f"LibreOffice at {cmd[0]}")     # soffice.exe --version opens no console
        return engine
    try:
        r = subprocess.run([*cmd, "--version"], capture_output=True, text=True, timeout=SOFFICE_TIMEOUT_S)
        ver = (r.stdout.strip().splitlines() or [""])[0]
    except (OSError, subprocess.TimeoutExpired) as e:
        r, ver = None, f"{type(e).__name__}"
    if r is None or r.returncode != 0 or "LibreOffice" not in ver:
        _say("FAIL", "render engine", f"LibreOffice found ({' '.join(cmd)}) but `--version` failed: "
                                      f"{ver or (r.stderr.strip()[:100] if r else '')}", install)
        return None
    _say("OK", "render engine", f"{ver}" + (" (Apptainer image)" if cmd[0] == "apptainer" else ""))
    return engine


def _calibri_installed() -> bool:
    system = platform.system()
    if system == "Windows":
        return Path(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "calibri.ttf").exists()
    if system == "Darwin":
        roots = [Path.home() / "Library/Fonts", Path("/Library/Fonts"),
                 Path("/Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts")]
        return any((r / n).exists() for r in roots for n in ("Calibri.ttf", "calibri.ttf"))
    try:          # fontconfig: a Calibri -> Carlito alias doesn't list as Calibri, an installed face does
        r = subprocess.run(["fc-list", ":family=Calibri", "family"], capture_output=True, text=True, timeout=10)
        return bool(r.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return False


def check_fonts() -> None:
    have = {p.name for p in fonts.ttf_files()}
    want = {f for f, _, _ in fonts.BROWSER_FACES}
    if want <= have:
        _say("OK", "Carlito", f"{len(want)} faces vendored in {fonts.FONT_DIR}")
    else:
        _say("FAIL", "Carlito", f"missing from the install: {', '.join(sorted(want - have))}",
             pip_fix().replace(" install ", " install --force-reinstall "))
    if _calibri_installed():
        _say("NOTE", "Calibri", "installed; figlib still measures in Carlito, which has the same metrics")
    else:
        _say("NOTE", "Calibri", "not installed (normal off Windows/Office): figlib measures and renders in Carlito")


def full(where: Path, engine: str | None) -> None:
    """Build the starter talk in `where`, check it with qa, render it when an engine can run here."""
    from figlib import outline, qa, render
    t0 = time.perf_counter()
    try:
        r = outline.build(outline.starter(where / "talk"))
    except Exception as e:
        _say("FAIL", "build starter", f"{type(e).__name__}: {str(e).splitlines()[0][:120]}",
             "fix the FAILs above first; if there are none, report this line")
        return
    t_build = time.perf_counter() - t0
    if r.missing:
        _say("FAIL", "build starter", f"missing {len(r.missing)} files: {r.missing[:3]}", pip_fix())
        return
    _say("OK", "build starter", f"{r.main + r.backup} slides in {t_build:.1f} s -> {r.out}")
    found = qa.check(r.out)
    _say("OK" if not found else "FAIL", "qa starter",
         "clean" if not found else f"{len(found)} findings, first: {found[0]}",
         "" if not found else "report this: the starter talk should be clean")
    if engine is None:
        _say("NOTE", "render starter", "skipped: no render engine runs here (see render engine above)")
        return
    t0 = time.perf_counter()
    try:
        rep = render.render(r.out)
    except Exception as e:
        _say("FAIL", "render starter", f"{type(e).__name__}: {str(e).splitlines()[0][:120]}",
             "FIGLIB_RENDERER=libreoffice to rule out PowerPoint automation; else reinstall LibreOffice")
        return
    t = time.perf_counter() - t0
    if rep.substituted:
        _say("FAIL", "render starter", f"{rep.engine} substituted fonts: {', '.join(rep.substituted)}",
             "report this: figlib copies Carlito into LibreOffice's profile, so this shouldn't happen")
    else:
        _say("OK", "render starter", f"{len(rep.pngs)} slides with {rep.engine} in {t:.1f} s"
                                     + (f" ({rep.fallback})" if rep.fallback else "") + f" -> {rep.contact}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m figlib.doctor", description=__doc__.split("\n")[0])
    ap.add_argument("--full", action="store_true", help="also build and render the starter talk, with timings")
    ap.add_argument("--dir", type=Path, help="with --full: build here and keep it (default: a temp folder "
                                             "in the current directory, removed afterwards)")
    ap.add_argument("--offline", action="store_true", help="don't ask GitHub for the latest release")
    a = ap.parse_args(argv)
    _lines.clear()
    print(f"figlib doctor: {platform.system()} {platform.machine()}, {platform.node()}"
          + (f", SLURM job {os.environ['SLURM_JOB_ID']}" if _in_job() else ""))
    check_python()
    check_figlib(online=not a.offline)
    have = check_extras()
    chromium = check_chromium(have.get("playwright") is True)
    check_cairo(have.get("cairosvg"), chromium)
    engine = check_engine()
    check_fonts()
    if a.full:
        if a.dir:
            a.dir.mkdir(parents=True, exist_ok=True)
            full(a.dir.resolve(), engine)
        else:
            # under the current directory, not the system temp dir: on a cluster that is the shared
            # volume an Apptainer image can be bound to (render works beside its output for the same reason)
            tmp = Path(tempfile.mkdtemp(prefix="figlib_doctor_", dir=Path.cwd()))
            try:
                full(tmp, engine)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
                print(f"{'':<24} (removed {tmp.name}; --dir DIR keeps the starter build and render)")
    fails = sum(1 for s, *_ in _lines if s == "FAIL")
    notes = sum(1 for s, *_ in _lines if s == "NOTE")
    print(f"\n{fails} FAIL, {notes} NOTE" + ("" if fails else ": ready"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
