import argparse
import json
import random
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .agent import SourceAgent
from .config import Settings
from .urls import linkedin_id


def stamp():
    return datetime.now(timezone.utc).isoformat()


def main():
    parser = argparse.ArgumentParser(description="JobNova Product 2")
    commands = parser.add_subparsers(dest="command", required=True)
    single = commands.add_parser("source", help="Resolve one LinkedIn job URL")
    single.add_argument("url")
    evaluate = commands.add_parser("evaluate", help="Evaluate 20 URLs sampled from a real URL pool")
    evaluate.add_argument("input", type=Path, help="Text file, one real LinkedIn job URL per line")
    evaluate.add_argument("--output", type=Path, default=Path("product2/evaluation-results"))
    evaluate.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    agent = SourceAgent(Settings())
    if args.command == "source":
        print(json.dumps(agent.run(args.url), indent=2, ensure_ascii=False))
        return
    pool = {}
    for line in args.input.read_text(encoding="utf-8-sig").splitlines():
        url = line.strip()
        if not url or url.startswith("#"):
            continue
        try:
            pool.setdefault(linkedin_id(url), url)
        except ValueError:
            parser.error("Input contains an invalid LinkedIn job URL")
    if len(pool) < 20:
        parser.error("Evaluation requires at least 20 distinct real LinkedIn job URLs")
    selected = random.Random(args.seed).sample(list(pool.values()), 20)
    args.output.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    rows = []
    with (args.output / f"{run_id}.jsonl").open("w", encoding="utf-8") as out:
        for url in selected:
            result = agent.run(url)
            row = {"checked_at": stamp(), **result}
            row["success"] = result["status"] == "found" and bool(result["company_jobs_list_url"])
            row["failure_category"] = None if row["success"] else result["status"]
            rows.append(row)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            print(f"{len(rows)}/20 {result['status']}", flush=True)
    counts = Counter(row["failure_category"] for row in rows if not row["success"])
    summary = {"checked_at": stamp(), "seed": args.seed, "processed": len(rows),
               "successes": sum(row["success"] for row in rows), "failure_categories": dict(counts)}
    summary["success_rate"] = summary["successes"] / 20
    (args.output / f"{run_id}-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
