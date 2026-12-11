import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "quiz" / "quiz_model.py"


def load():
    spec = importlib.util.spec_from_file_location("quiz_model", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fake_mode_passes(capsys):
    assert load().main(["--fake"]) == 0
    assert "42/42 checks passed" in capsys.readouterr().out


def test_live_mode_without_ollama_exits_4(monkeypatch):
    mod = load()
    monkeypatch.setattr(mod, "check_ollama", lambda model: (False, "no"))
    assert mod.main([]) == 4
