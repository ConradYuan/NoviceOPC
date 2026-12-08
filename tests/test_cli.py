from noviceopc import __version__
from noviceopc.cli import main


def test_version_is_set():
    assert __version__


def test_no_command_prints_help_and_fails(capsys):
    assert main([]) == 2
    assert "usage:" in capsys.readouterr().out


def test_unimplemented_command_reports_and_fails(capsys):
    assert main(["opc"]) == 2
    assert "not implemented" in capsys.readouterr().err


def test_import_does_not_load_qt():
    import subprocess
    import sys

    code = "import noviceopc, sys; print('PySide6' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "False"
