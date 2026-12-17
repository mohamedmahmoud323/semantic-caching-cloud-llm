"""Colours shared by report graphs. Each approach keeps its colour."""

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
ARM_COLOURS = dict(zip(
    ["no_cache", "exact_match", "semantic_fixed", "semantic_calibrated"], SERIES
))
