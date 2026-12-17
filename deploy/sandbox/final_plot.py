"""Chart of the final held-out run, drawn from final_results.json (see final_report.py).

    python deploy/sandbox/final_plot.py <evidence folder>/docs/cloud-evidence/2026-12-14/final
"""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ARMS = ("no_cache", "exact_match", "semantic_fixed", "semantic_calibrated")
NAMES = ("No Cache", "Exact\nCache", "Fixed\n0.80", "Calibrated\n0.96")
BLUE, ORANGE, INK, MUTED, GRID = "#2a78d6", "#eb6834", "#0b0b0b", "#52514e", "#e1e0d9"


def main() -> None:
    root = Path(sys.argv[1])
    data = json.loads((root / "final_results.json").read_text())
    replay, real = data["model_free_full_streams"], data["real_model_first_50"]
    plt.rcParams.update({"font.size": 10, "text.color": INK, "axes.labelcolor": MUTED,
                         "xtick.color": MUTED, "ytick.color": MUTED})
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 4.4), gridspec_kw={"width_ratios": [1.4, 1]})
    x = range(len(ARMS))

    for offset, key, color, label in ((-0.2, "hit_rate", BLUE, "Hit rate"),
                                      (0.2, "incorrect_hit_rate", ORANGE, "Incorrect reuse")):
        values = [100 * replay[a][key]["mean"] for a in ARMS]
        bars = left.bar([i + offset for i in x], values, 0.36, color=color, label=label)
        left.bar_label(bars, labels=[f"{v:.1f}" for v in values], padding=2, fontsize=9)
    left.set_title("Model-free replay: 3 streams x 2,000 requests", loc="left", fontsize=11)
    left.set_ylabel("% of all requests (mean of 3 streams)")
    left.legend(frameon=False, loc="upper left")

    calls = [real[a]["model_calls"] for a in ARMS]
    bars = right.bar(list(x), calls, 0.55, color=BLUE)
    right.bar_label(bars, labels=[f"{c}\n{real[a]['hits']} hits, {real[a]['incorrect_hits']} wrong"
                                  for a, c in zip(ARMS, calls)], padding=2, fontsize=9)
    right.set_title("Real model: model calls for 50 requests", loc="left", fontsize=11)
    right.set_ylim(0, 66)
    left.set_ylim(0, 70)

    for axis in (left, right):
        axis.set_xticks(list(x), NAMES)
        axis.spines[["top", "right", "left"]].set_visible(False)
        axis.spines["bottom"].set_color(GRID)
        axis.tick_params(length=0)
        axis.yaxis.grid(True, color=GRID, linewidth=0.8)
        axis.set_axisbelow(True)
    fig.text(0.01, 0.01, "Held-out test split. 'Incorrect' means the matched question is not labelled a "
             "duplicate; answer correctness was not judged.", fontsize=8, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(root / "final_results.png", dpi=150)


if __name__ == "__main__":
    main()
