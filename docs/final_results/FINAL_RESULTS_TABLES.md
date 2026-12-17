## Model-free replay, held-out test split (3 streams x 2,000 requests)

| Approach | Hit rate, mean (range) | Incorrect-reuse rate, mean (range) |
|---|---|---|
| No Cache | 0.0% (0.0% to 0.0%) | 0.00% (0.00% to 0.00%) |
| Exact Cache | 15.0% (15.0% to 15.0%) | 0.00% (0.00% to 0.00%) |
| Fixed 0.80 | 60.2% (59.2% to 61.5%) | 22.75% (21.35% to 24.75%) |
| Calibrated 0.96 | 28.1% (27.4% to 28.8%) | 1.83% (1.75% to 1.90%) |

## Real model, first 50 requests of test stream 1

| Approach | Session | Hits (incorrect) | Model calls | Latency mean / median / P95 | Tokens in / out | Tokens saved in / out | Instance cost estimate | Saving |
|---|---|---|---|---|---|---|---|---|
| No Cache | 1 | 0 (0) | 50 | 99.8 / 96.9 / 183.3 s | 1986 / 14236 | 0 / 0 | 0.0579 USD | 0% |
| Exact Cache | 2 | 7 (0) | 43 | 99.5 / 96.6 / 208.8 s | 1715 / 12358 | 271 / 1951 | 0.0577 USD | 0% |
| Fixed 0.80 | 1 | 24 (7) | 26 | 47.9 / 19.2 / 174.4 s | 1012 / 6921 | 934 / 6437 | 0.0278 USD | 52% |
| Calibrated 0.96 | 3 | 10 (0) | 40 | 84.9 / 76.1 / 192.7 s | 1602 / 11412 | 382 / 3261 | 0.0493 USD | 15% |

## Machines and resources while each approach ran

| Approach | Session, CPU | ms per output token | Hit latency, median | CPU busy median | RAM used max | RAM available min | Swap used max |
|---|---|---|---|---|---|---|---|
| No Cache | 1, Intel(R) Xeon(R) Platinum 8259CL CPU @ 2.50GHz | 350 | none | 50% | 3655 MB | 23 MB | 2364 MB |
| Exact Cache | 2, Intel(R) Xeon(R) Platinum 8175M CPU @ 2.50GHz | 402 | 1 ms | 51% | 3658 MB | 21 MB | 2417 MB |
| Fixed 0.80 | 1, Intel(R) Xeon(R) Platinum 8259CL CPU @ 2.50GHz | 345 | 19 ms | 50% | 3658 MB | 27 MB | 2126 MB |
| Calibrated 0.96 | 3, Intel(R) Xeon(R) Platinum 8175M CPU @ 2.50GHz | 371 | 32 ms | 51% | 3686 MB | 13 MB | 2665 MB |

The measured latency, cost and saving columns above compare different instances.

## Derived comparison on one machine (not measured)

Uses only the No Cache run's timings and tokens for the requests each cache served.

| Approach | No Cache time spent on those requests | No Cache output tokens on those requests | Model time on misses, this run / No Cache | Misses with the identical answer |
|---|---|---|---|---|
| Exact Cache | 13.4% | 13.5% | 1.151 | 39 of 43 |
| Fixed 0.80 | 51.2% | 51.2% | 0.982 | 24 of 26 |
| Calibrated 0.96 | 20.0% | 20.1% | 1.061 | 37 of 40 |
