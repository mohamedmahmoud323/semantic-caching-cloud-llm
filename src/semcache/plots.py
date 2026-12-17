"""Static report graphs. One axis per panel; arm colours never change."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from .palette import ARM_COLOURS, SERIES  # noqa: E402

INK, MUTED, GRID = "#191919", "#666666", "#e5e5e5"


def _style(ax, title, ylabel=None, xlabel=None):
    ax.set_title(title, color=INK, loc="left", fontsize=10)
    if ylabel:
        ax.set_ylabel(ylabel, color=MUTED)
    if xlabel:
        ax.set_xlabel(xlabel, color=MUTED)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MUTED, labelsize=8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def _finish(fig, path, note):
    if note:
        fig.text(0.01, 0.005, note, color=MUTED, fontsize=7)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)
    return Path(path)


def _lines(ax, rows, keys):
    for (key, label), colour in zip(keys, SERIES):
        points = [(r["threshold"], r[key]) for r in rows if r[key] is not None]
        ax.plot(*zip(*points), label=label, color=colour, linewidth=2)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK)


def plot_calibration(result, scores, labels, folder, note) -> list[Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    fig, axes = plt.subplots(2, 1, figsize=(7, 6), sharex=True)
    for ax, key, title in (
        (axes[0], "hit_rate", "Cache hit rate (stream replay)"),
        (axes[1], "incorrect_hit_rate", "Incorrect-hit rate (stream replay)"),
    ):
        _lines(ax, result.replay, [(key, "mean of streams")])
        ax.get_legend().remove()
        ax.axvline(result.threshold, color=MUTED, linestyle="--", linewidth=1)
        _style(ax, title, "share of requests")
    axes[1].axhline(result.epsilon, color="#dc3c3d", linestyle=":", linewidth=1.5)
    axes[1].annotate(f"error budget {result.epsilon:.0%}", (result.replay[0]["threshold"],
                     result.epsilon), color=INK, fontsize=8, va="bottom")
    axes[1].set_xlabel(f"similarity threshold (dashed: selected {result.threshold:.3f})",
                       color=MUTED)
    replay_path = _finish(fig, folder / "threshold_replay.png", note)

    fig, ax = plt.subplots(figsize=(7, 4))
    _lines(ax, result.pairwise, [("precision", "precision"), ("recall", "recall"), ("f1", "F1")])
    _style(ax, "Pairwise duplicate detection (labelled pairs)", "score", "similarity threshold")
    pair_path = _finish(fig, folder / "threshold_pairwise.png", note)

    fig, ax = plt.subplots(figsize=(7, 4))
    bins = [i / 100 for i in range(20, 101, 2)]
    for value, label, colour in ((1, "duplicate", SERIES[0]), (0, "not duplicate", SERIES[1])):
        ax.hist([s for s, y in zip(scores, labels) if y == value], bins=bins, label=label,
                histtype="step", linewidth=2, color=colour)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK)
    _style(ax, "Cosine similarity of labelled question pairs", "pairs", "cosine similarity")
    hist_path = _finish(fig, folder / "similarity_histogram.png", note)
    return [replay_path, pair_path, hist_path]


def plot_comparison(rows: list[dict], folder, note) -> Path:
    """One small panel per metric, one bar per arm, values printed on the bars."""
    panels = [
        ("hit_rate", "Cache hit rate"), ("incorrect_hit_rate", "Incorrect-hit rate"),
        ("llm_calls", "LLM calls"), ("latency_ms_p50", "Median latency (ms)"),
        ("latency_ms_p95", "P95 latency (ms)"), ("llm_cost_usd", "LLM cost (USD)"),
    ]
    arms = [r["arm"] for r in rows]
    fig, axes = plt.subplots(2, 3, figsize=(11, 6.5))
    for ax, (key, title) in zip(axes.flat, panels):
        values = [r.get(key) for r in rows]
        bars = ax.bar(range(len(arms)), [v or 0 for v in values], width=0.6,
                      color=[ARM_COLOURS.get(a, MUTED) for a in arms])
        ax.bar_label(bars, labels=["n/a" if v is None else f"{v:.3g}" for v in values],
                     fontsize=8, color=INK)
        ax.set_xticks(range(len(arms)), [a.replace("_", "\n") for a in arms])
        ax.margins(y=0.15)
        _style(ax, title)
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)
    return _finish(fig, path / "comparison.png", note)
