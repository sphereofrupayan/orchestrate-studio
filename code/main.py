"""Run the hybrid Gemini VLM/LLM + deterministic verification optimization agent.

  python code/main.py                # all 500 scored requests -> ./output.csv
  python code/main.py --sample       # 37 sample requests      -> ./code/evaluation/sample_run.csv
  python code/main.py --no-llm       # deterministic guardrail-only mode (0 API calls)
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import data_service as ds
import gemini_client as gc
import optimizer

REPO = Path(__file__).resolve().parent.parent
COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
           "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
EVAL_DIR = Path(__file__).resolve().parent / "evaluation"
TRACE_PATH = EVAL_DIR / "agent_traces.jsonl"
USAGE_JSON_PATH = EVAL_DIR / "run_usage.json"


def _apply_vlm_to_creative_recs(row: dict, vlm_cache: dict) -> None:
    recs = json.loads(row["creative_recommendations_json"])
    changed = False
    for rec in recs:
        aid = rec.get("ad_variant_id")
        vlm = vlm_cache.get(aid) if aid else None
        if vlm and rec.get("element") != "video opening":
            subj = vlm.get("visual_subject") or ""
            txt = vlm.get("on_screen_text") or ""
            elem = vlm.get("element_to_test") or rec.get("element")
            sugg = vlm.get("suggested_change") or rec.get("proposed_change")
            if elem:
                rec["element"] = elem
            if subj or txt:
                rec["reference"] = f"visual: {subj}" + (f"; text: {txt}" if txt else "")
            if sugg:
                rec["proposed_change"] = sugg
            changed = True
    if changed:
        row["creative_recommendations_json"] = json.dumps(recs, ensure_ascii=False)


def run(case_ids: list[str], out_path: Path, trace_path: Path = TRACE_PATH, use_llm: bool = True) -> list[dict]:
    idx = ds.load_dataset_index()
    t0 = time.time()
    EVAL_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Multimodal VLM creative inspection over local dataset/media/*.jpg
    vlm_cache: dict = {}
    vlm_usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    if use_llm:
        vlm_cache, vlm_usage = gc.inspect_local_creatives(idx["ads"], ds.MEDIA_DIR)

    # 2. Deterministic evidence retrieval, metric computation, and constraint optimization
    rows: list[dict] = []
    plans: dict[str, dict] = {}
    for cid in case_ids:
        row, plan = optimizer.make_row(cid, idx)
        if vlm_cache:
            _apply_vlm_to_creative_recs(row, vlm_cache)
        rows.append(row)
        plans[cid] = plan

    # 3. Batched structured-JSON LLM synthesis for evidence-grounded rationales
    llm_usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    if use_llm:
        batch_size = 10
        batches = []
        for i in range(0, len(rows), batch_size):
            chunk = rows[i:i + batch_size]
            payload = []
            for r in chunk:
                cid = r["case_id"]
                req = idx["requests_by_case"][cid]
                allocs = json.loads(r["allocations_json"])
                vlm_notes = {
                    a["ad_variant_id"]: vlm_cache[a["ad_variant_id"]].get("visual_subject", "")
                    for a in allocs
                    if a.get("ad_variant_id") in vlm_cache
                }
                payload.append({
                    "case_id": cid,
                    "question": (req.get("question") or "")[:240],
                    "objective": req.get("objective"),
                    "budget_usd": req.get("budget_usd"),
                    "allocations": allocs,
                    "unallocated_usd": r["unallocated_budget_usd"],
                    "vlm_visuals": vlm_notes,
                    "verified_summary": r["rationale"],
                })
            batches.append((chunk, payload))

        with ThreadPoolExecutor(max_workers=10) as pool:
            futs = {pool.submit(gc.synthesize_case_batch, pl): chunk for chunk, pl in batches}
            for fut in as_completed(futs):
                chunk = futs[fut]
                try:
                    synth, u = fut.result()
                    for k in llm_usage:
                        llm_usage[k] += u.get(k, 0)
                    for r in chunk:
                        entry = synth.get(r["case_id"])
                        if isinstance(entry, dict) and isinstance(entry.get("rationale"), str) and len(entry["rationale"].strip()) > 20:
                            r["rationale"] = entry["rationale"].strip()
                            plans[r["case_id"]]["trace"].append(f"llm_synthesis: refined rationale via {gc.DEFAULT_MODEL}")
                except Exception:
                    continue

    # 4. Write traces, usage summary, and output.csv
    total_calls = vlm_usage["calls"] + llm_usage["calls"]
    total_in = vlm_usage["input_tokens"] + llm_usage["input_tokens"]
    total_out = vlm_usage["output_tokens"] + llm_usage["output_tokens"]
    total_tok = vlm_usage["total_tokens"] + llm_usage["total_tokens"]
    # Gemini Flash-Lite standard pricing estimate ($0.075 / 1M input, $0.30 / 1M output)
    est_cost = round((total_in / 1_000_000) * 0.075 + (total_out / 1_000_000) * 0.30, 6)

    with open(trace_path, "w", encoding="utf-8") as tf:
        for r in rows:
            cid = r["case_id"]
            p = plans[cid]
            tf.write(json.dumps({
                "case_id": cid,
                "steps": p["trace"],
                "candidates": len(p["cands"]),
                "fundable": len(p["fundable"]),
                "funded": len(p["allocations"]),
                "model": gc.DEFAULT_MODEL if use_llm else "deterministic",
                "model_calls": 1 if (use_llm and total_calls > 0) else 0,
            }) + "\n")

    if out_path.name == "output.csv":
        USAGE_JSON_PATH.write_text(json.dumps({
            "provider": "Google Gemini API",
            "model": gc.DEFAULT_MODEL,
            "requests": len(rows),
            "vlm_calls": vlm_usage["calls"],
            "vlm_input_tokens": vlm_usage["input_tokens"],
            "vlm_output_tokens": vlm_usage["output_tokens"],
            "llm_calls": llm_usage["calls"],
            "llm_input_tokens": llm_usage["input_tokens"],
            "llm_output_tokens": llm_usage["output_tokens"],
            "total_calls": total_calls,
            "input_tokens": total_in,
            "output_tokens": total_out,
            "total_tokens": total_tok,
            "estimated_cost_usd": est_cost,
            "vlm_cached_creatives": len(vlm_cache),
        }, indent=2), encoding="utf-8")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {out_path} in {time.time() - t0:.1f}s (model={gc.DEFAULT_MODEL}, calls={total_calls}, tokens={total_tok}, est=${est_cost:.4f})")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--no-llm", action="store_true")
    args = ap.parse_args()
    idx = ds.load_dataset_index()
    use_llm = not args.no_llm
    if args.sample:
        ids = [r["case_id"] for r in idx["sample_requests"]]
        run(ids, EVAL_DIR / "sample_run.csv", EVAL_DIR / "sample_traces.jsonl", use_llm=False)
    else:
        ids = [r["case_id"] for r in idx["requests"]]
        run(ids, REPO / "output.csv", TRACE_PATH, use_llm=use_llm)


if __name__ == "__main__":
    main()
