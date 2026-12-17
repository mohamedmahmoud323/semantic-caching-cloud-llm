"""Build a query stream with a declared mix of request kinds.

unrelated      first question from a cluster not yet in the stream
exact_repeat   the identical text of an earlier request
paraphrase     a labelled duplicate of an earlier request, new text
hard_negative  a question labelled NOT duplicate of an earlier request

"unrelated" questions are drawn only from clusters that have at least two wordings
AND a labelled non-duplicate, so that paraphrases and hard negatives can follow.
This favours often-asked questions. The cache never sees categories or cluster ids.
"""

import random

from ..experiments.workload import WorkloadItem
from .qqp import Corpus, Split

DEFAULT_SHARES = {
    "unrelated": 0.40, "paraphrase": 0.30, "exact_repeat": 0.15, "hard_negative": 0.15,
}


def build_stream(
    corpus: Corpus, split: Split, size: int, seed: int, shares: dict[str, float] | None = None
) -> list[WorkloadItem]:
    shares = shares or DEFAULT_SHARES
    if abs(sum(shares.values()) - 1) > 1e-9:
        raise ValueError("shares must sum to 1")
    rng = random.Random(f"{split.name}-{seed}")

    plan = []
    for kind in ("paraphrase", "exact_repeat", "hard_negative"):
        plan += [kind] * round(size * shares.get(kind, 0.0))
    plan += ["unrelated"] * (size - len(plan))
    rng.shuffle(plan)

    anchors = [
        c for c, nodes in split.clusters.items()
        if len(nodes) >= 2 and any(n in split.negative_partners for n in nodes)
    ]
    rng.shuffle(anchors)

    used_clusters: set[str] = set()
    used_nodes: set[int] = set()
    emitted: list[int] = []
    open_paraphrase: list[int] = []  # emitted nodes that may still have an unused duplicate
    open_negative: list[int] = []

    def pick(pool: list[int], partners: dict, ok) -> int | None:
        """A random unused partner of a random pool member; exhausted members are dropped."""
        while pool:
            index = rng.randrange(len(pool))
            options = [p for p in partners.get(pool[index], []) if ok(p)]
            if options:
                return rng.choice(options)
            pool[index] = pool[-1]
            pool.pop()
        return None

    def attempt(kind: str) -> int | None:
        if kind == "unrelated":
            while anchors:
                cluster = anchors.pop()
                if cluster not in used_clusters:
                    return rng.choice(
                        [n for n in split.clusters[cluster] if n in split.negative_partners]
                    )
            return None
        if kind == "exact_repeat":
            return rng.choice(emitted) if emitted else None
        if kind == "paraphrase":
            return pick(open_paraphrase, split.positive_partners, lambda p: p not in used_nodes)
        return pick(
            open_negative, split.negative_partners,
            lambda p: corpus.cluster_of[p] not in used_clusters,
        )

    items = []
    for position in range(size):
        node = attempt(plan[position])
        if node is None:
            # Not possible yet: swap with a later slot, keeping the declared counts.
            for later in range(position + 1, size):
                if plan[later] == plan[position]:
                    continue
                node = attempt(plan[later])
                if node is not None:
                    plan[position], plan[later] = plan[later], plan[position]
                    break
            if node is None:
                raise ValueError(f"cannot build the stream beyond position {position}")
        if node not in used_nodes:
            used_nodes.add(node)
            used_clusters.add(corpus.cluster_of[node])
            open_paraphrase.append(node)
            open_negative.append(node)
        emitted.append(node)
        items.append(WorkloadItem(
            query_id=f"{split.name}-s{seed}-{position:05d}",
            text=corpus.texts[node],
            cluster_id=corpus.cluster_of[node],
            category=plan[position],
        ))
    return items
