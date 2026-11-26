import importlib.util
from pathlib import Path


def load():
    path = Path(__file__).resolve().parents[1] / "quiz" / "quiz_model.py"
    spec = importlib.util.spec_from_file_location("quiz_model", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fake_quiz_passes(capsys, tmp_path):
    rec = tmp_path / "q.jsonl"
    assert load().main(["--fake", "--record", str(rec)]) == 0
    out = capsys.readouterr().out
    assert "33/33 checks passed" in out
    assert len(rec.read_text().splitlines()) == 27


def test_live_without_ollama_exits_4(monkeypatch):
    mod = load()
    monkeypatch.setattr(mod, "check_ollama", lambda m: (False, "down"))
    assert mod.main([]) == 4
