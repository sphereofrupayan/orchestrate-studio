# Orchestrate Studio — Campaign Optimization Agent, Evaluator & Web Platform

Complete solution for **HackerRank Orchestrate — December 2026: Are the Campaigns Working?**

## Quick Setup & Run Commands

### 1. Prerequisites
- Python 3.10+ (standard library `sqlite3`, `csv`, `json`, `re`, `argparse` power the optimizer and evaluator with zero external runtime dependencies; `flask` and `python-dotenv` power the interactive web platform).

```bash
pip install -r code/requirements.txt
```

### 2. Generate `output.csv` (500 Scored Requests)
From the repository root:

```bash
python code/main.py
```

- Reads `dataset/marketing_requests.csv`, `dataset/campaign_briefs/*.md`, and all SQLite tables under `dataset/`.
- Writes 500 validated rows to `./output.csv` and per-case agent traces to `code/evaluation/agent_traces.jsonl`.
- Optional validation run against the 37 worked sample cases:
  ```bash
  python code/main.py --sample
  ```

### 3. Run the Independent Evaluator
From the repository root:

```bash
python code/evaluation/main.py
```

- Independently re-queries the SQLite/CSV datasets (without importing `optimizer.py`) to verify **Evidence**, **Reasoning**, and **Decision** across all 500 cases.
- Generates:
  - `code/evaluation/evaluation.md` (summary + per-case verdict for all 500 scored requests)
  - `code/evaluation/usage_report.md` (token usage and cost analysis)
  - `code/evaluation/evaluation_summary.json` (structured evaluation metrics consumed by the dashboard)

### 4. Launch the Web Platform (Orchestrate Studio)
```bash
python code/server.py
```
Open **http://127.0.0.1:5050** in your browser.

---

## Architecture & Methodology

### How the Agent Plans & Uses Comparisons (`code/optimizer.py`)
1. **Temporal Evidence Cutoff (`as_of`)**: Only deliveries on/before `as_of` and outcome/secondary/limit/A-B/video-segment reports with `reported_on <= as_of` (and `effective_on <= as_of` for `ad_limits`) are visible. Reports whose numerator is `null` or settles after `as_of` are marked `pending` and never treated as confirmed passes.
2. **Objective & Constraint Math**:
   - `cost_per_outcome`: ranks qualifying placements by lowest `spend / outcomes`.
   - `max_confirmed_outcomes`: ranks by `outcomes / spend` (or total projected block outcomes for signed indivisible bookings).
   - `net_value`: computes `(outcomes * net_contribution_per_unit) - spend`, supporting request-level `outcome_value_usd`, `incentive_cost_usd`, per-ad signed contribution terms, and full-budget reservation projections (`floor(price * outcomes / historical_spend)`).
   - Enforces `eligible == 1`, `secondary_operator` (`<=` / `>=`) against `secondary_limit_pct`, scope `max_spend_usd`, active `ad_limits`, creative placement sign-offs, and indivisible block rules.
3. **Completed & Proposed A/B Comparisons**:
   - Joins case deliveries against `ab_tests.sqlite` (`reported_on <= as_of`) to report `analyzed` comparisons with arm-level primary/secondary findings and held-fixed dimensions.
   - Where evidence is pending, unfunded, or a follow-up test is requested, proposes a structured `proposed` A/B comparison isolating a single creative variable (highest-CTA video timestamp from `video_segment_metrics.sqlite` or headline/CTA copy) with an explicit `decision_rule`, plus `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, and `fits_deadline` when test pricing/review dates are specified.

### How the Evaluator Reviews Decisions (`code/evaluation/main.py`)
- **Evidence**: Checks that every `source_id` in `evidence_refs_json` exists in the dataset and was published on or before `as_of`.
- **Reasoning**: Independently recomputes primary and secondary metrics from raw SQLite tables, checks `meets_limit` and `pending` statuses, verifies `ab_tests` IDs and publication dates, and checks proposed test cost arithmetic.
- **Decision**: Verifies exact budget reconciliation (`sum(allocations) + unallocated == budget_usd`), scope ownership and eligibility, scope caps, active ad limits, creative sign-off rules, indivisible block prices, secondary metric compliance, and confirms that the top qualifying placement is funded.

### Reproducibility & Nondeterminism
- The optimization agent and evaluator are **100% deterministic Python** (`0` LLM calls during `output.csv` generation). Running `python code/main.py` always produces byte-identical results (`500/500 PASS`, `37/37` exact allocation agreement with `dataset/sample_output.csv`).
- Optional `.env` (`HACKERRANK_GEMINI_API_KEY`) powers only the interactive **Orchestrate AI** dashboard chat helper (`POST /api/ai/ask`).
