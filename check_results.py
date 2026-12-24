"""Recompute the reported metrics from the published per-attempt table. No network or EDA."""
import csv
from pathlib import Path
from collections import defaultdict

from rtl_eval import pick


def read_table(name):
    with (Path(__file__).resolve().parent / "results" / name).open(newline="") as f:
        return list(csv.DictReader(f))


def main():
    histories = defaultdict(list)
    metrics = ("compile", "simulation", "strict_sim", "synthesis")
    for attempt in read_table("attempts.csv"):
        history = histories[attempt["task_id"]]
        assert int(attempt["round"]) == len(history) < 6
        for k in metrics:
            attempt[k] = int(attempt[k])
        history.append(attempt)
    task_summary = read_table("rtl_results.csv")
    assert len(task_summary) == len(histories) == 156
    assert {row["task_id"] for row in task_summary} == histories.keys()
    stops = 0
    for row in task_summary:
        h = histories[row["task_id"]]
        assert len(h) == int(row["calls"])
        assert pick(h) == int(row["chosen_index"])
        same = len(h) > 1 and h[0]["code_sha256"] == h[1]["code_sha256"]
        early = same and row["stage_0"] != "generation" and not h[1]["synthesis"]
        assert early == (row["stop"] == "identical_first_repair")
        if early:
            assert len(h) == 2
            stops += 1
    rows = read_table("rounds.csv")
    assert len(rows) == 6
    duplicates = additional = 0
    for r, row in enumerate(rows):
        assert int(row["round"]) == r
        prefix = [h[:r+1] for h in histories.values()]
        chosen = [h[pick(h)] for h in prefix]
        issued = [h for h in prefix if len(h) == r+1]
        repeats = sum(h[-1]["code_sha256"] in {v["code_sha256"] for v in h[:-1]} for h in issued)
        assert repeats == int(row["same_code_as_earlier_in_task"])
        assert len(issued) == int(row["round_calls"])
        assert sum(map(len, prefix)) == int(row["calls"])
        for metric in metrics:
            assert sum(v[metric] for v in chosen) == int(row[metric])
        rate = 100 * int(row["strict_sim"]) / len(chosen)
        assert round(rate, 2) == float(row["strict_pct"])
        print(f"round {r}: {row['strict_sim']}/{len(chosen)} ({rate:.2f}%), calls={row['calls']}")
        if r >= 3:
            duplicates += repeats
            additional += len(issued)
    print(f"repeated replies in rounds 3-5: {duplicates}/{additional} ({duplicates/additional:.2%})")
    print(f"identical first repairs triggering early stop: {stops}")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so consistency checks are enabled.")
    main()
