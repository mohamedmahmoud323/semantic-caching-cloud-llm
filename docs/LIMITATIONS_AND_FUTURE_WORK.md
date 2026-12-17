# Known limitation: cut-off answers are cached (for the final report and future work)

**Decision (17 December 2026, project owner):** truncated answers stay cached and reusable exactly as in the original experiments.
The caching behaviour was not changed.

## The limitation
- The model is limited to 512 output tokens (`SEMCACHE_LLM_MAX_TOKENS`, chosen by the token-limit study rule in
  `docs/token-limit-study/SELECTION_RULE.md`, which says to report the share still cut off).
- When the model stops at that limit (`finish_reason = "length"`), the incomplete answer is stored like any other, in all three caching
  approaches. A later hit then serves the same incomplete answer, and this was counted as an ordinary hit.
- In the held-out real-model runs (first 50 requests of test stream 1, the cloud-run verification report kept outside this repository): No Cache 9 of 50
  answers cut off, Exact 7 of 43 model calls, Fixed 3 of 26, Calibrated 6 of 40 (about 12-18% of the model calls).
- Consequences: token totals and latency are capped at 512 per answer; hit rate, tokens saved and cost saved count a hit as a success even if the stored
  answer is cut off; the store keeps no stop reason with an entry, so a hit cannot say whether its answer was complete.
- The command-line demo now warns when a fresh answer is cut off and counts them in `/stats`; it does not alter what is cached.

## Wording for the report
"About 12-18% of model answers were stopped at the 512-token limit. These answers were cached and reused like any other, as in all reported
results. Reported hit rates, token savings and cost estimates therefore do not distinguish complete from incomplete reused answers."

## Future work
1. Store the stop reason with each entry (schema change) and show it on a hit.
2. Compare policies: never cache cut-off answers; cache but re-ask on a hit; or a larger limit. Re-run on the held-out streams as a separate,
   clearly labelled experiment, never replacing the existing results.
3. Report the share of hits that serve a cut-off answer, and add a human check of answer completeness (no human review of the held-out runs has been done).


# Other known limitations

- **Evaluation by dataset labels.** "Incorrect reuse" means the reused answer belonged to a question the dataset does not label a duplicate. Labels are a proxy:
  they say nothing about whether an answer is actually good, truncated or still correct. The 2 % budget is a selection rule on the calibration split, not a guarantee on new traffic.
- **Load balancer timeouts (cause and fix).** In the load test, 18 of 72 cache-missing requests returned HTTP 504. The application log shows the instances completed 76 `/ask` calls with a median of 82.7 s, 90th percentile 147 s and maximum 185.5 s, and exactly 18 took longer than 120 s: the ALB idle timeout (120 s) expired while the CPU-only model was still answering (12 concurrent requests on 2 vCPU instances, so requests also queued). Instances stayed healthy. `deploy/cfn/semcache-serving.yaml` now has an `AlbIdleTimeout` parameter (default 300 s). **Re-test on 17 Dec 2026 (stack deployed with the 300 s timeout, 2 instances in 2 AZs):** (1) the same kind of workload as before (72 unique short factual questions, 12 concurrent) returned **72 of 72 HTTP 200, all 72 answers correct, 0 errors, median 17.1 s, maximum 22.1 s**; (2) a heavier second phase (36 unique open-ended questions that produce long answers, 12 concurrent) returned **2 HTTP 200 (about 165 s each) and 34 HTTP 504, all at exactly 300 s**. So the 504s are gone for short answers but **not eliminated** under heavy long-generation load: one CPU-only instance generates one long answer at a time (about 165 s), so with 12 concurrent requests the later ones queue for longer than any sensible timeout. Raising the timeout further only hides this. Admission control was added afterwards (see `docs/AWS_DEPLOYMENT.md`, "Overload behaviour"; note that the ALB does **not** retry or re-route a 503, so the client must retry). The remaining fixes are more or faster capacity (a GPU instance or a smaller output limit), or asynchronous requests. The Auto Scaling group did scale out during this phase (desired capacity 2 to 3 at 21:32 UTC, CPU target tracking at 40 %), but a new instance needs about 5 minutes to become healthy, so it cannot help a burst that short.
  **Admission-control verification on AWS (17 Dec 2026, golden AMI built from commit 7780d0a, ALB idle timeout 600 s, MaxInflight 2, Retry-After 30 s, 2 instances, one more added by scaling).** The full test suite with the real LLM and embedding model passed (219 tests), and a real overload check on an instance gave two admitted long requests (200 after 160 s and 320 s), two extra requests rejected with 503 + `Retry-After` in about 1 ms, `/health` 200 while busy, and a normal answer afterwards. Through the ALB, outcomes are reported separately; a 503 is a rejection, **not** a success. *Short answers, no retries:* 4 x 200, 68 x 503, 0 x 504 (4 of 4 correct). *Short answers, with retries honouring Retry-After:* first attempts 58 x 200 and 14 x 503, final 72 x 200, 72 of 72 correct, 103 attempts, 34 answers/min. *Long answers, no retries (36 requests):* 4 x 200 (161 to 328 s), 32 x 503, **0 x 504**, 0.7 answers/min. *Long answers, 12 requests with retries:* first attempts 4 x 200 and 8 x 503, final 12 x 200, 64 attempts, 0 x 504, but several of those answers were cache hits because the same questions had just been asked. Correctness was not scored for long answers. Across all four runs the ALB counted 275 requests (92 x 2xx, 183 x target 5xx, which are the 503 rejections), with no load-balancer-generated 5xx and no 504. So the 504s are replaced by explicit, fast 503s that a retrying client turns into successes; the capacity limit itself (one long CPU answer at a time per instance) is unchanged, and rejected requests are not served unless the client retries. Scaling at the 30 % CPU target launched the third instance about 4 minutes after the long load began and it needed several more minutes to become healthy.
- **Independent caches.** Each instance keeps its own SQLite/FAISS cache, so adding instances lowers the hit rate. A shared cache (for example a vector database) is future work.
- **The idle Auto Scaling group** scales down to its minimum of 1 instance; the test stack was deleted after use to save cost.
- **IAM users.** The AWS account is governed by the AWS-managed Free Tier service control policy, which explicitly denies `iam:CreateGroup`, `iam:AttachGroupPolicy`, `iam:PutGroupPolicy`, `iam:AddUserToGroup` and console login-profile actions (it cannot be edited; the documented ways to lift it are upgrading the plan or activating advanced features). `deploy/iam_team_users.sh` (group-based) therefore cannot run here. `deploy/iam_team_users_direct.sh` creates the four named users with the same least-privilege policy attached directly to each user, with no access keys and no passwords; because login profiles are denied, these users cannot sign in interactively in this account.
- **Dataset redistribution.** The Quora data and the workloads derived from it are not published; only hashes and aggregate statistics are.
- **Costs.** The estimates in `config/pricing.toml` and the result tables are computed from list prices, not billing. AWS billing data lagged (about 24 h) and
  showed no usage yet when this was written, so estimated and billed amounts have not been compared.
- **Local test environment.** Windows Smart App Control blocked unsigned files of scikit-learn 1.10.0 on the developer laptop; resolved by pinning scikit-learn 1.7.2 (see TROUBLESHOOTING). Other machines with strict application-control policies may need a similar change.
- **Raw dataset in S3.** The raw file is not stored in the project bucket for the licence reason above; only processed hashes and results are.
