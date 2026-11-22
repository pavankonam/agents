import importlib.util
import io
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "quiz" / "quiz_model.py"


def load():
    spec = importlib.util.spec_from_file_location("quiz_model", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fake_mode_passes_every_check(tmp_path):
    out = io.StringIO()
    rec = tmp_path / "r.jsonl"
    assert load().main(["--fake", "--record", str(rec)], out=out) == 0
    text = out.getvalue()
    assert "quiz_model: 37/37 checks passed" in text and "MISMATCH" not in text
    assert "eval check: OK" in text
    assert "report round trip (80 recorded runs): OK" in text
    assert len(rec.read_text().splitlines()) == 8


def test_live_mode_stops_when_ollama_is_down(monkeypatch):
    mod = load()
    monkeypatch.setattr(mod, "check_ollama", lambda model: (False, "down"))
    out = io.StringIO()
    assert mod.main([], out=out) == 4 and out.getvalue() == "down\n"
