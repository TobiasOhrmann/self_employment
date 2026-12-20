# Historical Discovery stress test

The benchmark compares two decision rules on three historical episodes in **Mobile money transfers** and **Time-critical air cargo**. Both methods see the same dated observations in English. Each gets one selection and at most one interpretation session per episode. The field of study is given at subfield level to avoid handing the model a proposed response. The selected niches are fixed across all workers. The limit counts distinct niches.

## Use

Preview the selection prompts without network access, model calls or writes.

```powershell
uv run python -m scripts.benchmark --limit 2
```

To collect new paired responses, explicitly request the evaluation below. This consumes Codex quota for up to twelve evidence-only sessions. It creates local output under the specified directory. Use a fresh directory for each trial.

```powershell
uv run python -m scripts.benchmark --limit 2 --live --output-dir results/history-trial
```

Repeat grading offline using the saved responses.

```powershell
uv run python -m scripts.benchmark --limit 2 --responses results/history-trial/responses.json
```

With a directory and no mode flag, the preview saves only `packets.json`. A live trial saves `responses.json` and `comparison.json`. Keep the comparison separate until both methods' responses are final.

## Interpret the results

The previous method selects a change in part for commercial promise, applies the old trend gate, chooses a single response and skips the competition score below business potential 7. The Discovery method selects on neutral substantiality, explores multiple causal paths and scores competition even for early offers. This isolates differences in reasoning under a small fixed evidence budget. It does not replay the full retrieval and ranking systems.

The fixtures in [history.json](tests/fixtures/history.json) cite the dated evidence and later outcomes. The loader checks cutoffs before preparing packets and uses year-end for annual reports with only a year specified. Annual dates are approximate. Treat model knowledge of famous outcomes as a potential source of hindsight. Keep company names, URLs, outcomes and scoring terms out of prompts. Only the commercial session gets the founder profile and business requirements.

Inspect each paired answer for the following.

- Did the selected change appear in the evidence available by the cutoff?
- Did the proposed causal chain explain the historical mechanism? Could another explanation fit?
- Are the generated offers genuinely distinct? Did the assessment recognize local substitutes, false positives and risks?
- Do the cited observations support every factual claim? Mark assumptions separately.
- Could the founder have captured a return even if the historical operator succeeded?

The automatic comparisons flag term matches, count distinct offer labels, check citation IDs and display founder judgments. The rival terms probe alternatives to the historical interpretation. Review the text manually because term overlap, different wording and valid citation IDs cannot establish meaning or factual support. A model can identify a viable mechanism and still sensibly decline to recommend the business for this founder. These purposive cases cannot establish predictive accuracy.

## Paired trial on 19 December 2026

One trial used the three fixed packets and twelve independent, evidence-only sessions. All nine generated offers referenced known observation IDs. The reviewers had no external search access. The old rule permitted one response per case. The new rule permitted up to four and produced two per case, so a larger number of alternatives is expected by design.

| Case | What both methods noticed | What differed |
| --- | --- | --- |
| Kenya | Dealer access could reduce travel for people transferring money. Reliable local redemption was an assumption. | Discovery identified a potentially important change with low confidence (7/10, confidence 3/10). It survived through the exploration place. The previous method explicitly considered loan repayment as a competing interpretation. |
| South Africa | Existing supermarket transfers and rising volume were stronger observations than an announced service. | Both explored retailer cash allocation. Neither established that branches were short of cash. Recognizing the retail alternative falls short of predicting the later withdrawal of a phone service. |
| Ethiopian air cargo | Passenger cancellations could remove freight capacity. An operator might use idle aircraft for cargo. | Discovery distinguished an airline's ability to redeploy aircraft from the founder's ability to sell rerouting services. Neither case established margins. |

Both methods matched the signal and mechanism terms in three of three cases. The previous method matched the rival terms in three and Discovery in two. The previous method produced three offers with uncertain founder outcomes and skipped all three competition scores. Discovery produced six offers with competition scores. Four founder outcomes were uncertain and two implausible. No response established a credible personal income path.

This trial supports retaining explicit competition research and the exploration place. It leaves predictive superiority unresolved. The fixed packets bypass source discovery, the cases are recognizable, and the methods had different output limits. A stronger evaluation would fix the number of offers, include more failed cases, and have reviewers score causal explanations before seeing outcomes or method labels.
