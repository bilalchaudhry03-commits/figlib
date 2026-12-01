"""figlib.doctor: verdicts and fix commands, with the probes monkeypatched (no network, no LibreOffice)."""

import subprocess

import figlib
from figlib import doctor, render


def _run(monkeypatch, capsys, *args):
    monkeypatch.setattr(doctor, "latest_release", lambda timeout=0: None)
    monkeypatch.setattr(doctor, "check_chromium", lambda have: True)
    code = doctor.main(["--offline", *args])
    return code, capsys.readouterr().out


def test_latest_release_reads_tags_and_never_hangs(monkeypatch):
    out = ("a\trefs/tags/v0.4.0\nb\trefs/tags/v0.4.0^{}\nc\trefs/tags/v0.10.0\nd\trefs/tags/v0.9.1\n"
           "e\trefs/tags/nightly\n")
    monkeypatch.setattr(doctor.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
    assert doctor.latest_release() == "0.10.0"                       # numeric, not string, order

    def slow(*a, **k):
        assert k["timeout"] and k["env"]["GIT_TERMINAL_PROMPT"] == "0"
        raise subprocess.TimeoutExpired(a, k["timeout"])
    monkeypatch.setattr(doctor.subprocess, "run", slow)
    assert doctor.latest_release() is None


def test_newer_release_is_a_note_with_the_pinned_install(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "latest_release", lambda timeout=0: "99.0.0")
    doctor._lines.clear()
    doctor.check_figlib()
    out = capsys.readouterr().out
    assert out.startswith("NOTE") and "@v99.0.0" in out and "-m pip install" in out


def test_apptainer_only_off_a_compute_node_is_a_note(monkeypatch, capsys, tmp_path):
    sif = tmp_path / "lo.sif"
    sif.write_text("")
    monkeypatch.delenv("FIGLIB_RENDERER", raising=False)
    monkeypatch.delenv("FIGLIB_SOFFICE", raising=False)
    monkeypatch.delenv("SLURM_JOB_ID", raising=False)
    monkeypatch.setenv("FIGLIB_LIBREOFFICE_SIF", str(sif))
    monkeypatch.setattr(render, "has_powerpoint", lambda: False)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: "/usr/bin/apptainer")
    code, out = _run(monkeypatch, capsys)
    assert "NOTE  render engine      LibreOffice via Apptainer image: renders run on compute nodes only" in out
    assert "\nFAIL" not in out and code == 0


def test_no_renderer_fails_with_this_os_install_command(monkeypatch, capsys):
    monkeypatch.delenv("FIGLIB_RENDERER", raising=False)
    monkeypatch.setattr(render, "has_powerpoint", lambda: False)

    def none(explicit=None):
        raise FileNotFoundError("LibreOffice not found")
    monkeypatch.setattr(render, "find_soffice", none)
    for system, hint in [("Darwin", "brew install --cask libreoffice"),
                         ("Windows", "winget install TheDocumentFoundation.LibreOffice"),
                         ("Linux", "libreoffice-impress")]:
        monkeypatch.setattr(doctor.platform, "system", lambda s=system: s)
        code, out = _run(monkeypatch, capsys)
        assert code == 1 and "FAIL  render engine" in out and hint in out, (system, out)


def test_missing_extra_fails_or_notes_with_a_pinned_pip_command(monkeypatch, capsys):
    real = doctor.importlib.import_module

    def fake(name):
        if name in ("pypdfium2", "gemmi"):
            raise ImportError(name)
        return real(name)
    monkeypatch.setattr(doctor.importlib, "import_module", fake)
    monkeypatch.setattr(doctor, "check_engine", lambda: None)
    code, out = _run(monkeypatch, capsys)
    pin = f'figlib[deck] @ git+{doctor.REPO}.git@v{figlib.__version__}"'
    assert code == 1 and "FAIL  pypdfium2" in out and pin in out
    assert "NOTE  gemmi" in out and "figlib[structure]" in out


def test_cairo_without_native_library(monkeypatch, capsys):
    doctor._lines.clear()
    doctor.check_cairo("OSError: no library called cairo", chromium=True)
    assert capsys.readouterr().out.startswith("NOTE")
    monkeypatch.setattr(doctor.platform, "system", lambda: "Darwin")
    doctor.check_cairo("OSError: no library called cairo", chromium=False)
    out = capsys.readouterr().out
    assert out.startswith("FAIL") and "brew install cairo" in out
