"""The CLI runs the app's pipeline on files; the model is stubbed."""
import json
from types import SimpleNamespace

import pytest

from app import cli
from app.services import eval_service


@pytest.fixture
def llm(monkeypatch):
    """The target echoes its prompt's first word; the judge passes answers containing "good"."""
    calls = []

    async def fake(model, messages, **_):
        text = messages[-1]["content"]
        calls.append(model.model_name)
        if model.model_name == "judge":
            answer = text.split("<answer>\n")[1].split("\n</answer>")[0]
            content = json.dumps(
                {"verdicts": [{"statement": "s", "pass": answer == "good"}], "explanation": ""}
            )
        else:
            content = f"plan\n```sql\n{text.split()[0]}\n```"
        return (
            SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=1000),
            ),
            5.0,
        )

    monkeypatch.setattr(eval_service, "call_llm", fake)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    return calls


@pytest.fixture
def files(tmp_path):
    rows = [{"question": f"q{i}", "context": "c", "expected_answer": "a"} for i in range(8)]
    (tmp_path / "data.jsonl").write_text("\n".join(map(json.dumps, rows)))
    (tmp_path / "good.txt").write_text("good {{question}}")
    (tmp_path / "bad.txt").write_text("bad {{question}}")
    return tmp_path


def invoke(files, *args):
    options = ["--dataset", str(files / "data.jsonl"), "--model", "target", "--judge", "judge"]
    options += ["--metrics", "answer_correctness", "--answer", "last-code-block"]
    with pytest.raises(SystemExit) as exit_info:
        cli.main([*args, *options])
    return exit_info.value.code


def test_run_stores_rows_and_resumes(llm, files):
    out = files / "run.json"
    args = ("run", str(files / "good.txt"), "--out", str(out))
    assert invoke(files, *args, "--price", "1,2", "--judge-price", "1,1") == 0
    run = json.loads(out.read_text())
    assert run["summary"]["metrics"]["answer_correctness"]["mean"] == 1.0
    assert run["summary"]["cost_usd"] == pytest.approx(8 * (0.003 + 0.002))
    assert len(llm) == 16

    assert invoke(files, *args) == 0
    assert len(llm) == 16

    (files / "good.txt").write_text("changed {{question}}")
    assert invoke(files, *args) == cli.UNDECIDED


@pytest.mark.parametrize(
    "baseline, candidate, status",
    [("good", "bad", cli.REGRESSION), ("bad", "good", cli.OK), ("good", "good", cli.OK)],
)
def test_compare_exit_status(llm, files, baseline, candidate, status):
    paths = (str(files / f"{baseline}.txt"), str(files / f"{candidate}.txt"))
    assert invoke(files, "compare", *paths) == status


def test_compare_stored_runs_and_refuses_other_rows(llm, files):
    assert invoke(files, "compare", str(files / "good.txt"), str(files / "bad.txt"),
                  "--out-dir", str(files)) == cli.REGRESSION
    a = json.loads((files / "baseline.json").read_text())
    b = json.loads((files / "candidate.json").read_text())
    assert cli.compare_runs(a, b)[0] == cli.REGRESSION
    with pytest.raises(cli.CLIError, match="different rows"):
        cli.compare_runs(a, {**b, "dataset_fingerprint": "other"})


def test_missing_rows_are_undecided(llm, files, monkeypatch):
    working = eval_service.call_llm

    async def flaky(model, messages, **kwargs):
        if messages[-1]["content"] == "good q3":
            raise RuntimeError("provider down")
        return await working(model, messages, **kwargs)

    monkeypatch.setattr(eval_service, "call_llm", flaky)
    path = str(files / "good.txt")
    assert invoke(files, "run", path) == cli.UNDECIDED
    assert invoke(files, "compare", path, path) == cli.UNDECIDED


def test_unknown_prompt_variable_is_an_error(llm, files, capsys):
    (files / "typo.txt").write_text("{{questoin}}")
    assert invoke(files, "run", str(files / "typo.txt")) == cli.UNDECIDED
    assert "questoin" in capsys.readouterr().err
    assert llm == []


def test_last_code_block():
    assert cli.last_code_block("a\n```sql\nSELECT 1\n```\nb\n```\nSELECT 2\n```") == "SELECT 2"
    assert cli.last_code_block(" SELECT 3 ") == "SELECT 3"
