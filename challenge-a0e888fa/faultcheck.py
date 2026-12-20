"""Synthetic checks. No official inputs or grading assumptions."""
import csv, json, subprocess, sys, tempfile
from collections import Counter
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent


def expected():
    # Hand labels in source order, independent of parsing, QC and conversion.
    columns = {
        "amount": "0 1.2 1.2 1.25 1.25 1.25 1.25 H H H H H 1.2 D C C 3 4 H 2.5 0.13 H H H",
        "lower": "0 1 1 1 1 1 1 0 0 H 1 11 0.9 D 1 D H 3 0 2 0.1 1 1 4",
        "upper": "0 2 2 2 2 2 2 2 2 H 2 13 1.5 D 3 D H 5 0.05 3 0.2 2 2 7",
        "n": "18 18 16 17 17 16 18 18 0 16 17 15 20 D 20 D 17 H 19 22 23 22 20 19",
    }
    statuses = {"H": "hold", "D": "duplicate", "C": "conflict"}
    truth = {}
    for col, symbols in columns.items():
        assert len(symbols.split()) == 24
        for row, value in enumerate(symbols.split(), 1):
            truth["Example-S2", row, col] = (
                statuses.get(value, "keep"), None if value in statuses else Fraction(value),
                "trials" if col == "n" else "mg/L",
            )
    return truth


def score(ledger):
    with ledger.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, strict=True))
    labels = expected()
    assert len(rows) == len(labels) == 96
    seen,counts,mismatches = set(),Counter(),[]
    for r in rows:
        key = tuple(json.loads(r["source"]))
        assert key in labels and key not in seen
        seen.add(key)
        action, value, target = labels[key]
        observed = Fraction(r["clean"]) if r["clean"] else None
        correct = (r["action"], observed, r["target"]) == (action, value, target)
        counts["exact"] += int(correct)
        counts["kept"] += int(r["action"] == "keep")
        counts["missed_valid"] += int(action == "keep" and r["action"] != "keep")
        counts["wrongly_included"] += int(r["action"] == "keep" and action != "keep")
        counts["wrong_kept_value"] += int(action == r["action"] == "keep" and not correct)
        if not correct:
            mismatches.append(dict(row=key[1], column=key[2], raw=r["value"], actual=r["action"],
                                   qc=r["qc"], expected=action,
                                   expected_value=None if value is None else str(value)))
    assert seen == set(labels)
    return dict(cells=len(rows), **counts, mismatches=mismatches)


def exercise(code, out):
    def call(*args):
        cp = subprocess.run([sys.executable, "-B", "-X", "utf8", *map(str, args)],
                            capture_output=True, encoding="utf8", errors="replace", cwd=out.parent)
        if cp.returncode: raise RuntimeError(cp.stdout + cp.stderr)
    call(code / "table.py", HERE / "faults.csv", HERE / "faults.json", out)
    call(code / "verify.py", out / "audit")
    return score(out / "audit" / "ledger.csv")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        summary = exercise(HERE, Path(tmp) / "faults")
        if summary["mismatches"]: raise ValueError(summary["mismatches"])
        print(json.dumps(summary))
