import importlib.util
from pathlib import Path


def test_quiz_model_fake_passes(capsys):
    path = Path(__file__).resolve().parents[1] / "quiz" / "quiz_model.py"
    spec = importlib.util.spec_from_file_location("quiz_model", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["--fake"]) == 0
    assert "49/49 checks passed" in capsys.readouterr().out
