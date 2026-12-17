"""Quora Question Pairs: cleaning, duplicate clusters and leakage-free splits.

A "node" is one distinct normalised question text. Positive pairs join nodes
into clusters (connected components). Splits are made by cluster, so neither a
question nor a paraphrase of it can occur in both calibration and test.

Determinism: nodes are numbered in file order and nothing iterates over a set.
"""

import csv
import random
from collections import Counter
from dataclasses import dataclass, field

from ..text import normalise

HEADER = ["id", "qid1", "qid2", "question1", "question2", "is_duplicate"]


@dataclass
class Corpus:
    texts: list[str] = field(default_factory=list)          # node -> first seen text
    cluster_of: list[str] = field(default_factory=list)     # node -> cluster id
    positives: list[tuple[int, int]] = field(default_factory=list)
    negatives: list[tuple[int, int]] = field(default_factory=list)
    excluded: set = field(default_factory=set)              # nodes left out (membership only)
    stats: dict = field(default_factory=dict)

    def usable(self, node: int) -> bool:
        return node not in self.excluded


def read_tsv(path) -> list[list[str]]:
    csv.field_size_limit(10_000_000)
    with open(path, encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        header = next(reader)
        if header != HEADER:
            raise ValueError(f"unexpected header {header}")
        return list(reader)


class _UnionFind:
    def __init__(self, size):
        self.parent = list(range(size))

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def build_corpus(rows: list[list[str]], max_cluster_size: int = 30) -> Corpus:
    corpus = Corpus()
    stats = Counter(raw_rows=len(rows))
    node_of: dict[str, int] = {}
    text_of_qid: dict[str, str] = {}
    qids_of_node: dict[int, set] = {}
    labels: dict[tuple[int, int], set] = {}

    def node(qid: str, text: str) -> int:
        key = normalise(text)
        if text_of_qid.setdefault(qid, key) != key:
            stats["qid_with_two_texts"] += 1
        if key not in node_of:
            node_of[key] = len(corpus.texts)
            corpus.texts.append(" ".join(text.split()))
        qids_of_node.setdefault(node_of[key], set()).add(qid)
        return node_of[key]

    for row in rows:
        if len(row) != len(HEADER) or row[5] not in ("0", "1"):
            stats["dropped_malformed"] += 1
            continue
        _, qid1, qid2, q1, q2, label = row
        if not q1.strip() or not q2.strip():
            stats["dropped_empty_question"] += 1
            continue
        if not any(c.isalnum() for c in q1) or not any(c.isalnum() for c in q2):
            stats["dropped_no_alphanumeric"] += 1
            continue
        a, b = node(qid1, q1), node(qid2, q2)
        if a == b:
            # Same text on both sides: trivial if duplicate, contradictory if not.
            stats["dropped_same_text_pair" if label == "1" else "dropped_same_text_negative"] += 1
            continue
        pair = (min(a, b), max(a, b))
        if pair in labels:
            stats["repeated_pair_rows"] += 1
        labels.setdefault(pair, set()).add(int(label))

    uf = _UnionFind(len(corpus.texts))
    for pair, seen in labels.items():
        if len(seen) > 1:
            stats["dropped_conflicting_label_pairs"] += 1
        elif 1 in seen:
            corpus.positives.append(pair)
            uf.union(*pair)
        else:
            corpus.negatives.append(pair)

    roots = [uf.find(n) for n in range(len(corpus.texts))]
    sizes = Counter(roots)
    # A "non-duplicate" label inside one cluster means transitivity chained unlike questions.
    contradictory = {roots[a] for a, b in corpus.negatives if roots[a] == roots[b]}
    bad = contradictory | {r for r, size in sizes.items() if size > max_cluster_size}
    corpus.cluster_of = [f"c{r}" for r in roots]
    corpus.excluded = {n for n, r in enumerate(roots) if r in bad}

    stats["distinct_questions"] = len(corpus.texts)
    stats["questions_merged_by_identical_text"] = sum(
        len(q) - 1 for q in qids_of_node.values() if len(q) > 1
    )
    stats["positive_pairs"] = len(corpus.positives)
    stats["negative_pairs"] = len(corpus.negatives)
    stats["clusters"] = len(sizes)
    stats["clusters_with_2_or_more"] = sum(size >= 2 for size in sizes.values())
    stats["largest_cluster"] = max(sizes.values(), default=0)
    stats["excluded_clusters_contradictory"] = len(contradictory)
    stats["excluded_clusters_oversize_only"] = len(bad - contradictory)
    stats["excluded_questions"] = len(corpus.excluded)
    buckets = Counter()
    for size in sizes.values():
        label = str(size) if size <= 3 else "4-10" if size <= 10 else "11-30" if size <= 30 else ">30"
        buckets[label] += 1
    corpus.stats = dict(stats) | {"cluster_size_distribution": dict(sorted(buckets.items()))}
    return corpus


@dataclass
class Split:
    name: str
    clusters: dict[str, list[int]]          # cluster id -> usable nodes
    pairs: list[tuple[int, int, int]]       # (node, node, label), both inside this split
    positive_partners: dict[int, list[int]]
    negative_partners: dict[int, list[int]]


def split_corpus(corpus: Corpus, seed: int, calibration_fraction: float = 0.5) -> dict[str, Split]:
    clusters: dict[str, list[int]] = {}
    for node, cluster in enumerate(corpus.cluster_of):
        if corpus.usable(node):
            clusters.setdefault(cluster, []).append(node)
    ids = sorted(clusters, key=lambda c: int(c[1:]))
    random.Random(seed).shuffle(ids)
    cut = round(len(ids) * calibration_fraction)

    splits = {}
    for name, chosen in (("calibration", ids[:cut]), ("test", ids[cut:])):
        member = {c: clusters[c] for c in chosen}
        nodes = {n for group in member.values() for n in group}
        pairs, positive, negative = [], {}, {}
        for label, source, partners in (
            (1, corpus.positives, positive),
            (0, corpus.negatives, negative),
        ):
            for a, b in source:
                if a in nodes and b in nodes:
                    pairs.append((a, b, label))
                    partners.setdefault(a, []).append(b)
                    partners.setdefault(b, []).append(a)
        splits[name] = Split(name, member, pairs, positive, negative)
    return splits
