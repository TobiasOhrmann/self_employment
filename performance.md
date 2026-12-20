# Discovery performance checks

The engineering targets are under one minute for a niche and under ten minutes for a field. Measure user-initiated research through the end of the export. Separate completed runs with and without reused evidence, keep unsuccessful attempts visible, and exclude time between pause and resume. Never substitute a saved result or a simulated worker for a live timing.

## Test conditions on 19 December 2026

The live checks used **Time-critical air cargo**, European Union, 365 days of evidence, 36 months of outlook, two retained signals, open commercial filters and three concurrent workers. The test database was isolated from user research. The automated Eurostat lookup was unavailable and the YouTube lookup was restricted. Both are coverage limitations. Other searches can still find relevant public evidence.

### Initial diagnostic

The initial search instructions specified the number of findings but left the amount of web research open. Three scouts made 160 search actions containing 431 individual queries. They returned ten observations with 27 supporting records. Scouting took 545 seconds in parallel. Two selected signals each led to one opportunity and two candidate offers.

Both commercial attempts failed validation after more than 500 seconds each. Detailed causes were unavailable in that version's privacy-preserving telemetry. The research version changed during retries, pausing the queue after 1,367 seconds including export. This is an incomplete run, excluded from completed-run comparisons.

The revised instructions group queries and budget them by scope, available evidence and the number of offers. Replaying only the two assessment groups with the same four inputs used six queries per worker. The groups finished in 133 and 134 seconds. All four assessments and the subsequent independent review passed validation. Different evidence may have been retrieved. This replay measures the affected stages only.

## Completed runs with the revised instructions

| Run | Reused observations | Signals observed | Offers | Leaders | Wall time through export |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fresh | 0 | 5 | 4 | 3 | 706.3 s |
| Repeat | 26 | 8 | 8 | 3 | 757.4 s |

| Stage | Fresh, active seconds | Repeat, active seconds |
| --- | ---: | ---: |
| Public research | 165.5 | 86.8 |
| Neutral scoring | 41.3 | 64.6 |
| Consequences | 49.6 | 80.5 |
| Opportunity matching | 48.1 | 40.2 |
| Offer generation | 116.2 | 144.5 |
| Commercial assessment | 194.6 | 249.9 |
| Independent review | 89.3 | 88.8 |

Active seconds count simultaneous workers once. Wall time also includes connector lookups, queue management, retries and export. The fresh run completed all nine jobs on their first attempt. The three scouts used 24 individual queries. They reported searching 18 of 20 planned families, with one unavailable and one restricted. Those reports are self-assessments. The CLI observed seven of nine assigned-family citations in search results. The remainder may have come from other pages. Presence in a result does not verify its contents.

The shorter search returned half as many observations as the initial diagnostic. The two retained signals both had S of 5, compared with two different signals with S of 7 initially. One retained signal had no defensible opportunity match. The other produced two patterns and four offers. Review corrected one score. The top three products were 100, 80 and 80. The recommendations were one demand test and two holds. A rank alone gives little information about viability.

The repeat run used evidence from both the initial diagnostic and the fresh run. The scouts issued 12 queries, so the public research stage took roughly half as long. They reported searching 16 of 20 planned families, with three unknown and one restricted. Five of 19 assigned-family citations were present in this run's search results. The repeat run could also cite earlier verified records without finding the URL again. Both selected signals differed from the fresh run and received S of 7 and 6. Four patterns led to eight offers, twice the previous workload. No scores, ranked offers or past selections entered the new run.

The repeat run completed all ten jobs on their first attempt. The reviewer challenged five offers and made no score corrections. The leading products were 140, 120 and 112. Only the second warranted a demand test. The first and third were holds. For both runs the JSON export matched the saved snapshot, the CSV contained one row per offer, all commercial references resolved to observation IDs, the three products recomputed correctly, and the Streamlit results and both downloads rendered.

**The niche speed target was missed.** Reuse saved 79 seconds in public research while the full repeat run took 51 seconds longer. Even with instantaneous public research, generating offers, commercial assessment and review together took over six minutes in both runs. These stages are the priority for further experiments. Any consolidation needs to preserve neutral signal selection and independent review. Benchmark identical evidence packets alongside live scans to distinguish workload variation from changes in execution speed.

This sample suggests a speed and coverage trade-off. Different searches, model variability and source access could all contribute to the difference. More repeats would be needed to estimate reliability. A simulated eight-signal workload exercises 32 offers and checks ranking logic within the two-niche test limit. It supplies no live field timing.
