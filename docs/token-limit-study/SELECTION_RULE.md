# Output-token limit: selection rule

Written on 12 December 2026, **before** the study was run.

- Candidates: 200 (current), 400 and 512 output tokens.
- Questions: 120 distinct calibration-split questions, drawn with a fixed seed. No test data.
- Choose the **smallest** limit at which at least **95%** of answers end with the model's own
  stop (`finish_reason = "stop"`), not at the limit.
- If no candidate reaches 95%, choose 512 and report the share still cut off.
- Latency, token use and cache results are reported but do **not** choose the limit.
- The same limit, temperature and prompt apply to all four approaches.
- The calibrated threshold (0.96) is unaffected: it was chosen from embeddings only.
