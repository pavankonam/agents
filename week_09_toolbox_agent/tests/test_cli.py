import json
import subprocess
import sys
from pathlib import Path

from toolbox_agent import cli

ROOT = Path(__file__).resolve().parents[1]


def test_catalog_search_controls(capsys):
    assert cli.main(["catalog"]) == 0 and "46 tools" in capsys.readouterr().out
    assert cli.main(["search", "refund a charge"]) == 0 and "C2 confirms" in capsys.readouterr().out
    assert cli.main(["search", "zzz"]) == 1
    assert cli.main(["controls"]) == 0 and "BAD" not in capsys.readouterr().out


def test_run_control_json_and_exit_code(capsys):
    assert cli.main(["run", "--control", "reference", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["passed"] is True
    assert cli.main(["run", "--control", "guesser"]) == 1


def test_run_without_ollama(monkeypatch):
    monkeypatch.setattr(cli, "check_ollama", lambda m: (False, "down"))
    assert cli.main(["run"]) == 4


def test_quiz_model_fake():
    p = subprocess.run([sys.executable, "-B", str(ROOT / "quiz" / "quiz_model.py"), "--fake"],
                       capture_output=True, text=True)
    assert p.returncode == 0 and "FAIL" not in p.stdout, p.stdout + p.stderr
