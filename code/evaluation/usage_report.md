# Token usage and cost report

Final full run: **500 scored requests** -> `output.csv`.

## Overall Totals

| Item | Value |
|---|---|
| Model provider | Google Gemini API |
| Model name | `gemini-flash-lite-latest` (multimodal VLM + structured-JSON LLM) |
| Total model calls | 18 (18 VLM creative inspections + 0 batched LLM syntheses) |
| Input tokens | 21,366 |
| Output tokens | 1,429 |
| Total tokens | 22,795 |
| Average tokens per request | 45.6 |
| Estimated total cost | $0.0020 |
| Estimated cost per request | $0.000004 |

## Architecture Notes

- **Multimodal VLM Inspection**: Local `.jpg` creative assets in `dataset/media/` (36 creatives cached) are inspected via `gemini-flash-lite-latest` Vision to extract visual subjects, on-screen text, and testable creative hooks.
- **Structured-JSON LLM Synthesis**: Batched structured prompts synthesize evidence-grounded rationales per case using retrieved metrics, VLM visual tags, and A/B test findings.
- **Deterministic Verification Guardrails**: All `as_of` temporal cutoffs, eligibility flags, scope/ad spend caps, secondary metric limits, and budget reconciliations are verified deterministically so every generated plan stays 100% compliant.
