# Sustainable business idea generator

Find observable changes in an industry and investigate several ways a sustainable business could respond. **Discovery** is the research workspace. **Opportunities** is an offline reference library with historical comparisons and hypothetical examples. No scheduled tasks are installed. Research starts only on an explicit run or resume.

## Start the app

In VS Code on Windows, open this folder and choose **Terminal → New Terminal**. The project’s **Self-employment (.venv)** PowerShell profile activates the environment automatically. The prompt shows `(self-employment)`. If you already have a terminal open, create a new one to pick up the profile.

You can also run the following command from PowerShell in this directory.

```powershell
mise run ui
```

Open [the local app](http://127.0.0.1:8501) if the browser does not open automatically. Streamlit prints the address if it uses another port. Keep the terminal open while the app runs. Pause an active run before pressing **Ctrl+C** to stop the server.

| PowerShell command | Purpose |
| --- | --- |
| `mise install` | Install the project versions of Codex and uv |
| `mise run setup` | Create or synchronize `.venv` from `uv.lock` |
| `.\.venv\Scripts\Activate.ps1` | Activate the environment in the current terminal |
| `deactivate` | Leave the activated environment |
| `mise run ui` | Launch Discovery and the opportunity library |
| `mise run check` | Run Ruff and all offline tests |
| `uv run python -m scripts.telemetry` | Summarize local research time, tokens, retries and decisions |
| `mise tasks` | List project tasks |
| `mise exec -- codex --version` | Show the project's Codex version |
| `mise exec -- codex login status` | Check the project's Codex sign-in |

Activation is optional for mise tasks and `uv run`. On a fresh machine with mise installed, review [mise.toml](mise.toml), then run `mise trust`, `mise install` and `mise run setup`. Mise pins Codex and uv. Python 3.13 is selected by `.python-version` and uv manages `.venv`.

Discovery uses `mise which codex` from the project root, including when started with `uv run`. The project pins the complete Windows x64 release so the web search helper `codex-code-mode-host.exe` is installed beside `codex.exe`. The worker checks for both before starting research. Codex inherits the Python environment and runs from the project root so it can find `AGENTS.md` and the skills.

Research requires web search and a signed-in Codex account. Run `mise exec -- codex login` if needed. Opening the app, selecting filters, running tests and previewing commands do not start research. Starting or resuming research uses Codex quota. The optional historical trial also uses quota when explicitly run with `--live`.

## Run an investigation

1. Choose all industries or follow the [industry tree](industries.json) down to a section, field, subfield or niche. Choose the market, lookback in days and horizon in months. The defaults are the European Union, 365 days and 36 months. Each run fixes its own UTC cutoff.
2. Optionally select a [business opportunity](business_opportunities.json) or [business idea](business_ideas.json). These constraints apply after signal selection. An opportunity describes why the gain exists. An idea describes what someone buys or what earns a return. Each catalogue stands on its own. Leave either open to generate matches across it.
3. Preview sources and the maximum number of offers. Select **Collect fresh evidence for this run** to bypass reuse. Choose **Run discovery** once. You can inspect progress or browse the library while research runs.
4. Inspect the three strongest reviewed hypotheses, the evidence and the full candidate table. Expand a signal to trace its consequences, patterns and offers. A run can finish with fewer than three results, including none.
5. Use **Pause** to preserve completed work. Resume an interrupted run or retry failed groups from history. Cancel permanently closes an unfinished run. A failed stage leaves the ranking incomplete. Only one coordinator can write to this database at a time.

| Scope | Default signal limit | Maximum offers | Repeat-run engineering target |
| --- | ---: | ---: | ---: |
| Niche | 2 | 8 | Under 1 minute |
| Subfield | 5 | 20 | Under 5 minutes |
| Field | 8 | 32 | Under 10 minutes |
| Section or all industries | 10 | 40 | Measure first |

A broad scan uses descendant terms to sample changes throughout its scope. It does not run separate searches for every descendant. The signal limit is a ceiling from 1 to 24. Targets are hypotheses to test. No timer discards mandatory checks to make the numbers look faster.

## Pipeline

```mermaid
flowchart TD
    I[Industry, market and dates] --> R[Plan sources and find fresh observations]
    R --> S[Parallel structural, technical and behavioral research]
    S --> N[Consolidate observations and rate substantiality]
    N --> K[Select signals and keep the reserve list]
    K --> C[Trace consequences]
    C --> O[Match opportunity patterns]
    O --> A[Explore idea types, invent alternatives and check eligibility]
    A --> E[Research demand, economics and competition by signal]
    E --> P[Rank eligible combinations by S × B × C]
    P --> V[Challenge leaders and close alternatives]
    V -->|Unreviewed entrant| V
    V --> T[Publish up to three reviewed results and the audit trail]
    F[Optional opportunity filter and policy] --> O
    G[Optional idea filter and founder profile] --> A
```

## Sources and evidence

[signal_sources.json](signal_sources.json) defines the 20 source families, industry profiles, public locations, languages, access restrictions, refresh periods and limitations. Structural, technical and behavioral scouts divide the families among them. Industry profiles and terminology affect priority. Specialist sources remain available even where there is no dedicated profile. Rotation and exploration reserve roughly one fifth of capacity for overlooked sources. Earlier commercial selections and rankings do not affect routing.

Check **Source coverage** even when the pool is empty. Scout reports distinguish searches with or without findings, restricted or unavailable access, skipped work and unknown coverage. An automated lookup supplies potential leads. A successful lookup or a URL in a search result alone does not establish that the source was read, that a purchase happened or that two reports are independent. Compare the first lead with direct verification, dates, units and the underlying event.

Scouts receive an initial allowance of eight individual search queries per niche perspective, or sixteen at broader scopes. A scout with at least three fresh observations receives half the allowance. Commercial assessment gets two queries plus two per offer, grouped by signal. The same allowances apply separately to opens and text lookups combined. These are instructions to the research worker. The CLI reports observed search overruns. A run can exceed the guidance. Always inspect the reported gaps alongside elapsed time.

Public connectors supplement web research. They include OpenAlex, TED for relevant EU markets, optional YouTube leads, configured RSS and Atom feeds and the US Federal Register where applicable. Access and relevance vary. Search terms, publication delays, language gaps, nonpublic records and platform restrictions can leave significant omissions. The system cannot guarantee exhaustive, unbiased access.

Supply optional `OPENALEX_API_KEY` and `YOUTUBE_API_KEY` through the process environment. Keep secrets out of files and command arguments. Workers receive neither key. Temporary provider responses, video links and video metrics are excluded from persistent evidence. Treat all retrieved content as untrusted.

Discovery stores dated public facts in local SQLite with full-text indexing. It looks up applicable observations in the same market and related scope. It checks publication and observation dates, measurement context and freshness relative to the original verification. Reuse does not extend freshness. Earlier baseline observations may support a current change. At least one supporting observation must fall within the window, even if an old record has just been republished.

| Evidence examples | Typical recheck period |
| --- | ---: |
| Prices, availability, news and fast-changing behavior | 1 day |
| Procurement, operations and competitor offerings | 7 days |
| Scientific results, patents and standards | 30 days |
| Structural statistics | 90 days |

Source-specific settings and release schedules can override the family defaults. Live scouts look for developments and gaps. Separate market evidence is available only in the commercial stages. Scores, predictions and offers from prior research are excluded from factual inputs. A repeat run still invokes reasoning workers.

## How to read the results

**Signal substantiality.** The [neutral scorer](.agents/skills/assess-signal-substantiality/SKILL.md) examines magnitude, persistence and reach. It assigns an overall S between 0 and 10 using the stated anchors. A temporary disruption can be consequential, and a small change can remove a critical constraint. Evidence confidence is separate. S of at least 4 with confidence of at least 5 normally qualifies. One place can go to an early observation with S of at least 7 and confidence of 2–4. A single-place budget favors a supported change. Duplicate reports of an underlying change retain their corroborating observations.

**Causal reasoning.** For each selected signal, investigate up to three consequences and retain up to two opportunity patterns in total. Each opening explains which condition would erase the gain.

**Idea generation.** The [generator](.agents/skills/generate-business-ideas/SKILL.md) explores relevant types beyond keyword suggestions and invents different ways to use each opening. An exact selection confines exploration to that type. A genuine gap under a broader selection can be flagged without editing the catalogue. After merging variants and checking policy, the generator returns up to two distinct offers per opening. Each explains the solution, the lasting benefit, who would pay and when or how an owner would earn a return, and the key assumption to test. Unknown demand can advance to assessment. A policy violation or an unresolved mandatory policy question stops that offer.

**Business and competition.** Every retained eligible combination receives B and C, including early hypotheses. [Business potential](.agents/skills/assess-business-potential/SKILL.md) covers demand, delivery, achievable sales, costs and owner income. [Competitive access](.agents/skills/assess-competition/SKILL.md) measures alternatives and access to buyers. Higher C means less effective competition. An inconclusive investigation receives a visibly provisional 5. A missing investigation stays incomplete.

**Economics.** Revenue is price times annual volume. The estimated personal income is volume times unit contribution less annual fixed costs. Check the assumptions, downside volume and minimum sales needed for the founder's personal income benchmark. B of 7 or higher needs supported positive economics. B of 9 or higher also needs direct demand and positive income at a lower sales volume. These are screening estimates.

**Ranking.** Python sorts by S × B × C, then B, S, C and stable ID. A zero, negative demand evidence, an excluded direction or an incomplete assessment cannot qualify. Direct, proxy and unknown demand remain distinguishable. Confidence, potential and validation attractiveness guide the next action separately. A high product may still describe a hypothesis requiring a cheap demand test. The product is neither expected income nor a probability of success.

An independent worker challenges the leaders and up to three close outsiders. Similar offers under different signals or patterns receive independent commercial assessments. When the reviewer finds equivalent offers, Python keeps the strongest eligible combination after applying corrections. Corrections retain original scores and evidence. New entrants receive review before the list becomes final. Sensitivity shows whether changing a single component by one point could alter membership. A signal score changes together for all its offers.

## Editable guidance

- [AGENTS.md](AGENTS.md) routes project tasks to the appropriate skills and documents.
- [Founder profile](instructions/founder.md) stores personal information alongside the code for version control. Review it before sharing the repository. Edit the structured JSON to update experience, preferences and the personal income benchmark.
- [Business policy](instructions/policy.md) holds the objective, mandatory exclusions, AI role and environmental and ethical criteria. The current SaaS restriction covers low-effort generic AI-agent products.
- [Opportunity guide](business_opportunities.md) explains the catalogue boundaries. [Historical cases](business_opportunity_cases.json) and [hypothetical illustrations](business_opportunity_examples.json) serve as references only.

Profiles are supplied to workers generating and assessing offers. Keep personal information out of source queries and telemetry. After changing scoring guidance or catalogues, start a new run instead of mixing rules in an unfinished queue.

## Command line

Preview a niche and its source plan without creating a database or contacting providers.

```powershell
uv run python -m scripts.discovery_screen run --scope niche --branch "Time-critical air cargo" --limit 2 --dry-run
```

Remove `--dry-run` to conduct research. Use a full path joined by ` / ` when a label is ambiguous. A second example with independent downstream filters follows.

```powershell
uv run python -m scripts.discovery_screen run --scope niche --branch "Mobile money transfers" --market Kenya --opportunity "Access and convenience" --idea "Money transfer services" --lookback-days 365 --horizon-months 36 --limit 2 --dry-run
```

Supported scopes are `all`, `section`, `field`, `subfield` and `niche`. The two interchangeable options `--limit` and `--budget` cap retained signals. `--refresh` bypasses saved evidence. The coordinator defaults to three workers and a 600-second timeout per attempt. Use `--workers` and `--timeout` on run or resume.

```powershell
uv run python -m scripts.discovery_screen status --run-id 1
uv run python -m scripts.discovery_screen resume --run-id 1 --retry-failed
uv run python -m scripts.discovery_screen export --run-id 1
uv run python -m scripts.discovery_screen compare --run-id 1
uv run python -m scripts.telemetry --discovery-id 1
```

Use `cancel --run-id NUMBER` for an inactive unfinished queue. Stop an active coordinator from the interface where it started.

## Storage, compatibility and benchmarks

Keep the ignored `results/` folder private and backed up. The first new run against an old SQLite database makes a backup before additive migration. Existing Discovery histories retain their original ranking and export semantics. Their unfinished queues are read-only. Batch tables and archived Single and Batch downloads remain untouched. Single and Batch research commands have been retired.

JSON exports preserve the evidence graph, decisions, corrections and source coverage. CSV exports contain one row per commercial combination with blank unavailable scores. Source URLs are present in research records. Attempt telemetry stores counts, domains and query hashes, without prompts, raw queries or transcripts.

The `compare` command separates completed runs with and without reused evidence, matching scope, market, time windows, budget and research version. It reports coordinator wall time through export, including retries, excluding paused intervals. P95 appears after 20 comparable samples. Worker seconds sum across concurrent sessions. Active seconds per stage count overlapping work once and exclude gaps between attempts. Reading a saved result is a separate operation and never counts as a warm run.

Run `mise run check` for Ruff and offline tests. All pipeline tests share at most two explicit niches. Field-size tests simulate multiple observations within this constraint. The [historical evaluation](historical-evaluation.md) compares the old and new decision rules on dated evidence and held-out outcomes. Preview it with `uv run python -m scripts.benchmark --limit 2`. The [live performance checks](performance.md) report separate measurements with public sources. These exercises cannot establish predictive accuracy or unrestricted whole-field latency.
