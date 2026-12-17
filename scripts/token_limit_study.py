"""Development study: which output-token limit lets answers finish?

    python scripts/token_limit_study.py

Asks the same calibration questions under each limit with the local model, no cache. Raw
answers (with dataset question text) go to the ignored results/; figures go to docs/.
The rule that picks a limit was written beforehand: docs/token-limit-study/SELECTION_RULE.md
"""

import argparse
import json
import random

import numpy as np
from _bootstrap import ROOT

from semcache.config import Settings
from semcache.experiments import load_workload
from semcache.llm import create_provider

LIMITS = (200, 400, 512)


def sample_questions(count: int, seed: int) -> list:
    """Distinct calibration questions, the same list on every run."""
    seen = {}
    for stream in (1, 2, 3):
        path = ROOT / "data" / "processed" / "calibration" / f"workload_seed{stream}.jsonl"
        for item in load_workload(path):
            seen.setdefault(item.text, item)
    return random.Random(seed).sample(list(seen.values()), count)


def summarise(rows: list[dict]) -> dict:
    tokens = [r["output_tokens"] for r in rows]
    latency = [r["latency_ms"] for r in rows]
    reasons = [r["finish_reason"] for r in rows]
    return {
        "answers": len(rows),
        "finished": reasons.count("stop"),
        "cut_at_limit": reasons.count("length"),
        "other_reason": len(rows) - reasons.count("stop") - reasons.count("length"),
        "finished_share": reasons.count("stop") / len(rows),
        "output_tokens_total": sum(tokens),
        "output_tokens_median": float(np.median(tokens)),
        "output_tokens_max": max(tokens),
        "input_tokens_total": sum(r["input_tokens"] for r in rows),
        "latency_ms_mean": float(np.mean(latency)),
        "latency_ms_p50": float(np.percentile(latency, 50)),
        "latency_ms_p95": float(np.percentile(latency, 95)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", type=int, default=120)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    settings = Settings()
    raw = settings.results_dir / "token-limit-study" / "answers.jsonl"
    if raw.exists():
        raise SystemExit(f"{raw} exists; move it away to repeat the study")
    items = sample_questions(args.questions, args.seed)
    raw.parent.mkdir(parents=True, exist_ok=True)

    answers: dict[int, list[dict]] = {}
    with raw.open("w", encoding="utf-8", newline="\n") as handle:
        # One whole pass per limit, so no question directly follows itself and
        # profits from the server's prompt cache.
        for limit in LIMITS:
            llm = create_provider(settings.model_copy(update={"llm_max_tokens": limit}))
            if not llm.is_local:
                raise SystemExit("this study is for a model on this computer")
            if problem := llm.health():
                raise SystemExit(problem[1])
            llm.generate("Reply with one word: ready.")  # load the model; not recorded
            answers[limit] = []
            for item in items:
                reply = llm.generate(item.text)
                row = {
                    "limit": limit, "query_id": item.query_id, "question": item.text,
                    "finish_reason": reply.finish_reason, "input_tokens": reply.input_tokens,
                    "output_tokens": reply.output_tokens, "latency_ms": reply.latency_ms,
                    "answer": reply.text,
                }
                answers[limit].append(row)
                handle.write(json.dumps(row) + "\n")
            print(limit, json.dumps(summarise(answers[limit])), flush=True)

    base = [r["answer"].strip() for r in answers[LIMITS[0]]]
    result = {
        "label": "LOCAL DEVELOPMENT STUDY - calibration questions, not a final result",
        "model": settings.llm_model,
        "temperature": settings.llm_temperature,
        "questions": args.questions,
        "seed": args.seed,
        "limits": {str(limit): summarise(rows) for limit, rows in answers.items()},
        # At temperature 0 a longer answer should begin with the shorter one.
        "answers_not_starting_with_the_200_token_answer": {
            str(limit): sum(not r["answer"].strip().startswith(b)
                            for r, b in zip(answers[limit], base))
            for limit in LIMITS[1:]
        },
    }
    out = ROOT / "docs" / "token-limit-study" / "summary.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["answers_not_starting_with_the_200_token_answer"]))


if __name__ == "__main__":
    main()
