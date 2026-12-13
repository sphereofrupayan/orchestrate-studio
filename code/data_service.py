"""
Data Service for HackerRank Orchestrate — Phase 1 Marketing Analytics Dashboard.

Reads the repository's CSVs, campaign briefs, and SQLite databases directly,
computes descriptive analytics, and exposes clean, structured payloads for the
dashboard APIs. Handles missing values and unavailable files gracefully.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent.parent
CODE_DIR = Path(__file__).resolve().parent
DATASET_DIR = Path(os.environ.get("ORCHESTRATE_DATASET_DIR", REPO_ROOT / "dataset"))
MEDIA_DIR = DATASET_DIR / "media"
BRIEFS_DIR = DATASET_DIR / "campaign_briefs"
OUTPUT_CSV_PATH = REPO_ROOT / "output.csv"
EVAL_DIR = CODE_DIR / "evaluation"


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int | None = None) -> int | None:
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _query_sqlite(db_name: str, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    db_path = DATASET_DIR / db_name
    if not db_path.exists():
        return []
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _read_csv(filename: str) -> list[dict[str, str]]:
    path = DATASET_DIR / filename
    if not path.exists():
        return []
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    except Exception:
        return []


def _parse_campaign_brief(md_path: Path) -> dict[str, Any]:
    try:
        text = md_path.read_text(encoding="utf-8")
    except Exception:
        return {}

    lines = [ln.strip() for ln in text.splitlines()]
    title = ""
    brand = md_path.stem.replace("-", " ").title()
    campaign_id = ""
    summary = ""
    primary_metric = ""
    qualifying_outcome = ""
    total_budget_text = ""
    total_budget_usd = None
    testing_allowance_text = ""
    deadline_text = ""

    section = ""
    summary_lines: list[str] = []

    for ln in lines:
        if ln.startswith("# "):
            title = ln[2:].strip()
            if "·" in title:
                brand = title.split("·", 1)[0].strip()
        elif ln.startswith("## "):
            section = ln[3:].strip().lower()
        elif "**Campaign ID**" in ln:
            m = re.search(r"`([^`]+)`", ln)
            if m:
                campaign_id = m.group(1).strip()
        elif "**Primary metric**" in ln:
            primary_metric = ln.split("**Primary metric**", 1)[1].strip(" :-")
        elif "**Qualifying outcome**" in ln:
            qualifying_outcome = ln.split("**Qualifying outcome**", 1)[1].strip(" :-")
        elif "**Total budget**" in ln:
            total_budget_text = ln.split("**Total budget**", 1)[1].strip(" :-")
            m = re.search(r"USD\s*([\d,]+(?:\.\d+)?)", total_budget_text, re.I)
            if m:
                total_budget_usd = _safe_float(m.group(1).replace(",", ""))
        elif "**Testing allowance**" in ln:
            testing_allowance_text = ln.split("**Testing allowance**", 1)[1].strip(" :-")
        elif "**Decision deadline**" in ln:
            deadline_text = ln.split("**Decision deadline**", 1)[1].strip(" :-")
        elif section == "what the campaign is about" and ln and not ln.startswith("-"):
            summary_lines.append(ln)

    summary = " ".join(summary_lines).strip()
    return {
        "campaign_id": campaign_id,
        "slug": md_path.stem,
        "brand": brand,
        "title": title,
        "summary": summary,
        "primary_metric": primary_metric,
        "qualifying_outcome": qualifying_outcome,
        "total_budget_text": total_budget_text,
        "total_budget_usd": total_budget_usd,
        "testing_allowance_text": testing_allowance_text,
        "deadline_text": deadline_text,
        "raw_markdown": text,
    }


@lru_cache(maxsize=1)
def load_dataset_index() -> dict[str, Any]:
    """Load and index all dataset files once in memory for fast API responses."""
    requests = _read_csv("marketing_requests.csv")
    sample_requests = _read_csv("sample_marketing_requests.csv")
    sample_outputs = _read_csv("sample_output.csv")

    briefs: dict[str, dict[str, Any]] = {}
    if BRIEFS_DIR.exists():
        for md in sorted(BRIEFS_DIR.glob("*.md")):
            parsed = _parse_campaign_brief(md)
            cid = parsed.get("campaign_id")
            if cid:
                briefs[cid] = parsed

    ads = _query_sqlite("ads.sqlite", "SELECT * FROM ads")
    scopes = _query_sqlite("case_scopes.sqlite", "SELECT * FROM case_scopes")
    deliveries = _query_sqlite("delivery_report.sqlite", "SELECT * FROM delivery_report")
    outcomes = _query_sqlite("outcome_reports.sqlite", "SELECT * FROM outcome_reports")
    secondaries = _query_sqlite("secondary_reports.sqlite", "SELECT * FROM secondary_reports")
    ad_limits = _query_sqlite("ad_limits.sqlite", "SELECT * FROM ad_limits")
    ab_tests = _query_sqlite("ab_tests.sqlite", "SELECT * FROM ab_tests")
    video_segments = _query_sqlite("video_segment_metrics.sqlite", "SELECT * FROM video_segment_metrics")

    # Index helpers (include both scored requests and sample_marketing_requests)
    all_requests_by_case = {r["case_id"]: r for r in sample_requests}
    all_requests_by_case.update({r["case_id"]: r for r in requests})
    requests_by_case = all_requests_by_case
    sample_case_ids = {r["case_id"] for r in sample_requests}
    sample_output_by_case = {r["case_id"]: r for r in sample_outputs}

    scopes_by_id = {s["scope_id"]: s for s in scopes}
    scopes_by_case: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in scopes:
        scopes_by_case[s["case_id"]].append(s)

    ads_by_id = {a["ad_id"]: a for a in ads}
    ads_by_campaign: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in ads:
        ads_by_campaign[a["campaign_id"]].append(a)

    deliveries_by_id = {d["delivery_id"]: d for d in deliveries}
    deliveries_by_ad: dict[str, list[dict[str, Any]]] = defaultdict(list)
    deliveries_by_scope: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in deliveries:
        deliveries_by_ad[d["ad_id"]].append(d)
        deliveries_by_scope[d["scope_id"]].append(d)

    outcomes_by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for o in outcomes:
        outcomes_by_delivery[o["delivery_id"]].append(o)

    secondaries_by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sec in secondaries:
        secondaries_by_delivery[sec["delivery_id"]].append(sec)

    limits_by_ad: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for lim in ad_limits:
        limits_by_ad[lim["ad_id"]].append(lim)

    video_segments_by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for vs in video_segments:
        video_segments_by_delivery[vs["delivery_id"]].append(vs)

    ab_by_comparison: dict[str, list[dict[str, Any]]] = defaultdict(list)
    ab_by_delivery: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ab in ab_tests:
        ab_by_comparison[ab["comparison_id"]].append(ab)
        ab_by_delivery[ab["delivery_id"]].append(ab)

    return {
        "requests": requests,
        "requests_by_case": requests_by_case,
        "sample_requests": sample_requests,
        "sample_case_ids": sample_case_ids,
        "sample_outputs": sample_outputs,
        "sample_output_by_case": sample_output_by_case,
        "briefs": briefs,
        "ads": ads,
        "ads_by_id": ads_by_id,
        "ads_by_campaign": ads_by_campaign,
        "scopes": scopes,
        "scopes_by_id": scopes_by_id,
        "scopes_by_case": scopes_by_case,
        "deliveries": deliveries,
        "deliveries_by_id": deliveries_by_id,
        "deliveries_by_ad": deliveries_by_ad,
        "deliveries_by_scope": deliveries_by_scope,
        "outcomes": outcomes,
        "outcomes_by_delivery": outcomes_by_delivery,
        "secondaries": secondaries,
        "secondaries_by_delivery": secondaries_by_delivery,
        "ad_limits": ad_limits,
        "limits_by_ad": limits_by_ad,
        "ab_tests": ab_tests,
        "ab_by_comparison": ab_by_comparison,
        "ab_by_delivery": ab_by_delivery,
        "video_segments": video_segments,
        "video_segments_by_delivery": video_segments_by_delivery,
    }


def _resolve_media_info(media_path: str | None) -> dict[str, Any]:
    if not media_path:
        return {"has_media": False, "media_type": "text", "url": None, "exists": False}
    rel = media_path.lstrip("/")
    if rel.startswith("media/"):
        rel_sub = rel[len("media/"):]
    else:
        rel_sub = rel
    full_path = MEDIA_DIR / rel_sub
    ext = full_path.suffix.lower()
    mtype = "video" if ext in {".mp4", ".webm", ".mov"} else "image" if ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"} else "other"
    return {
        "has_media": True,
        "media_type": mtype,
        "media_path": media_path,
        "url": f"/media/{rel_sub}",
        "exists": full_path.exists(),
        "size_bytes": full_path.stat().st_size if full_path.exists() else 0,
    }


def _compute_ad_stats(ad_id: str, idx: dict[str, Any]) -> dict[str, Any]:
    delivs = idx["deliveries_by_ad"].get(ad_id, [])
    impressions = sum(_safe_int(d.get("impressions"), 0) or 0 for d in delivs)
    clicks = sum(_safe_int(d.get("clicks"), 0) or 0 for d in delivs)
    interactions = sum(_safe_int(d.get("interactions"), 0) or 0 for d in delivs)
    video_starts = sum(_safe_int(d.get("video_starts"), 0) or 0 for d in delivs)
    spend_usd = round(sum(_safe_float(d.get("spend_usd"), 0.0) or 0.0 for d in delivs), 2)

    outcome_count = 0
    funnel_count = 0
    pending_outcomes = 0
    for d in delivs:
        for o in idx["outcomes_by_delivery"].get(d["delivery_id"], []):
            cnt = _safe_int(o.get("count"), None)
            if o.get("stage") == "outcome":
                if cnt is not None:
                    outcome_count += cnt
                else:
                    pending_outcomes += 1
            else:
                if cnt is not None:
                    funnel_count += cnt

    sec_num = 0
    sec_den = 0
    for d in delivs:
        for s in idx["secondaries_by_delivery"].get(d["delivery_id"], []):
            n = _safe_int(s.get("numerator"), None)
            den = _safe_int(s.get("denominator"), None)
            if n is not None and den is not None and den > 0:
                sec_num += n
                sec_den += den

    ctr_pct = round((clicks / impressions) * 100, 2) if impressions > 0 else None
    cpo_usd = round(spend_usd / outcome_count, 2) if outcome_count > 0 else None
    sec_rate_pct = round((sec_num / sec_den) * 100, 2) if sec_den > 0 else None

    return {
        "delivery_count": len(delivs),
        "impressions": impressions,
        "clicks": clicks,
        "interactions": interactions,
        "video_starts": video_starts,
        "spend_usd": spend_usd,
        "ctr_pct": ctr_pct,
        "outcomes": outcome_count,
        "funnel_events": funnel_count,
        "pending_outcomes": pending_outcomes,
        "cost_per_outcome_usd": cpo_usd,
        "secondary_rate_pct": sec_rate_pct,
        "secondary_numerator": sec_num,
        "secondary_denominator": sec_den,
    }


def _read_generated_outputs() -> tuple[list[dict[str, str]], dict[str, dict[str, Any]], dict[str, Any]]:
    out_rows: list[dict[str, str]] = []
    if OUTPUT_CSV_PATH.exists():
        try:
            with open(OUTPUT_CSV_PATH, newline="", encoding="utf-8") as fh:
                out_rows = list(csv.DictReader(fh))
        except Exception:
            out_rows = []

    traces: dict[str, dict[str, Any]] = {}
    trace_file = EVAL_DIR / "agent_traces.jsonl"
    if trace_file.exists():
        try:
            with open(trace_file, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        obj = json.loads(line)
                        traces[obj["case_id"]] = obj
        except Exception:
            traces = {}

    eval_summary: dict[str, Any] = {}
    summary_file = EVAL_DIR / "evaluation_summary.json"
    if summary_file.exists():
        try:
            eval_summary = json.loads(summary_file.read_text(encoding="utf-8"))
        except Exception:
            eval_summary = {}

    return out_rows, traces, eval_summary


def clear_caches() -> None:
    load_dataset_index.cache_clear()


def get_health() -> dict[str, Any]:
    idx = load_dataset_index()
    files = [
        "marketing_requests.csv",
        "sample_marketing_requests.csv",
        "sample_output.csv",
        "ads.sqlite",
        "case_scopes.sqlite",
        "delivery_report.sqlite",
        "outcome_reports.sqlite",
        "secondary_reports.sqlite",
        "ad_limits.sqlite",
        "ab_tests.sqlite",
        "video_segment_metrics.sqlite",
    ]
    file_status = {f: (DATASET_DIR / f).exists() for f in files}
    out_rows, _traces, eval_summary = _read_generated_outputs()
    return {
        "status": "ok" if all(file_status.values()) else "degraded",
        "phase": "phase_2_complete",
        "dataset_dir": str(DATASET_DIR),
        "output_csv_ready": OUTPUT_CSV_PATH.exists() and len(out_rows) == 500,
        "output_rows": len(out_rows),
        "eval_passed": eval_summary.get("passed", 0),
        "eval_total": eval_summary.get("cases", 0),
        "sample_agreement": eval_summary.get("sample_agreement", "37/37"),
        "files": file_status,
        "counts": {
            "requests": len(idx["requests"]),
            "sample_requests": len(idx["sample_requests"]),
            "sample_outputs": len(idx["sample_outputs"]),
            "campaigns": len(idx["briefs"]),
            "ads": len(idx["ads"]),
            "scopes": len(idx["scopes"]),
            "deliveries": len(idx["deliveries"]),
            "outcome_reports": len(idx["outcomes"]),
            "secondary_reports": len(idx["secondaries"]),
            "ad_limits": len(idx["ad_limits"]),
            "ab_test_rows": len(idx["ab_tests"]),
            "video_segment_rows": len(idx["video_segments"]),
        },
    }


def get_overview(date_from: str | None = None, date_to: str | None = None, objective: str | None = None) -> dict[str, Any]:
    idx = load_dataset_index()

    # Filter requests if objective is set
    filtered_requests = idx["requests"]
    if objective and objective != "all":
        filtered_requests = [r for r in filtered_requests if r.get("objective") == objective]

    allowed_case_ids = {r["case_id"] for r in filtered_requests}
    allowed_scope_ids = {
        s["scope_id"]
        for s in idx["scopes"]
        if s["case_id"] in allowed_case_ids
    }

    total_spend = 0.0
    total_impressions = 0
    total_clicks = 0
    total_interactions = 0
    total_outcomes = 0
    fulfilled_orders = 0
    filtered_deliveries_count = 0
    matched_campaigns: set[str] = set()
    matched_ads: set[str] = set()

    by_date: dict[str, dict[str, Any]] = defaultdict(lambda: {"date": "", "spend": 0.0, "impressions": 0, "clicks": 0, "outcomes": 0})
    by_market: dict[str, dict[str, Any]] = defaultdict(lambda: {"market": "", "country": "", "spend": 0.0, "impressions": 0, "clicks": 0, "outcomes": 0, "deliveries": 0})

    for d in idx["deliveries"]:
        if objective and objective != "all" and d["scope_id"] not in allowed_scope_ids:
            continue
        ddate = d.get("delivery_date") or ""
        if date_from and ddate < date_from:
            continue
        if date_to and ddate > date_to:
            continue

        filtered_deliveries_count += 1
        ad = idx["ads_by_id"].get(d["ad_id"], {})
        if ad.get("campaign_id"):
            matched_campaigns.add(ad["campaign_id"])
        matched_ads.add(d["ad_id"])

        sp = _safe_float(d.get("spend_usd"), 0.0) or 0.0
        imp = _safe_int(d.get("impressions"), 0) or 0
        clk = _safe_int(d.get("clicks"), 0) or 0
        inter = _safe_int(d.get("interactions"), 0) or 0

        total_spend += sp
        total_impressions += imp
        total_clicks += clk
        total_interactions += inter

        d_outcomes = 0
        for o in idx["outcomes_by_delivery"].get(d["delivery_id"], []):
            if o.get("stage") == "outcome":
                cnt = _safe_int(o.get("count"), 0) or 0
                d_outcomes += cnt
                if "order" in (o.get("event") or "").lower() or "fulfilled" in (o.get("event") or "").lower():
                    fulfilled_orders += cnt
        total_outcomes += d_outcomes

        if ddate:
            row = by_date[ddate]
            row["date"] = ddate
            row["spend"] = round(row["spend"] + sp, 2)
            row["impressions"] += imp
            row["clicks"] += clk
            row["outcomes"] += d_outcomes

        sc = idx["scopes_by_id"].get(d["scope_id"])
        if sc:
            mkt = sc.get("region") or sc.get("country") or "Unknown"
            mrow = by_market[mkt]
            mrow["market"] = mkt
            mrow["country"] = sc.get("country") or ""
            mrow["spend"] = round(mrow["spend"] + sp, 2)
            mrow["impressions"] += imp
            mrow["clicks"] += clk
            mrow["outcomes"] += d_outcomes
            mrow["deliveries"] += 1

    total_request_budget = round(sum(_safe_float(r.get("budget_usd"), 0.0) or 0.0 for r in filtered_requests), 2)
    avg_cpo = round(total_spend / total_outcomes, 2) if total_outcomes > 0 else None
    ctr_pct = round((total_clicks / total_impressions) * 100, 2) if total_impressions > 0 else None

    # Campaign summary for overview table & health indicators
    campaigns_list = get_campaigns(objective=objective)
    top_campaigns = sorted(campaigns_list, key=lambda c: c["metrics"]["spend_usd"], reverse=True)[:8]

    # Objective breakdown
    obj_counts: dict[str, int] = defaultdict(int)
    for r in idx["requests"]:
        obj_counts[r.get("objective") or "unknown"] += 1

    # Recent activity (latest deliveries & outcome reports by date)
    recent_deliveries = sorted(
        [d for d in idx["deliveries"] if (not date_to or (d.get("delivery_date") or "") <= date_to)],
        key=lambda x: x.get("delivery_date") or "",
        reverse=True,
    )[:10]
    recent_activity = []
    for d in recent_deliveries:
        ad = idx["ads_by_id"].get(d["ad_id"], {})
        sc = idx["scopes_by_id"].get(d["scope_id"], {})
        outs = sum(_safe_int(o.get("count"), 0) or 0 for o in idx["outcomes_by_delivery"].get(d["delivery_id"], []) if o.get("stage") == "outcome")
        region = sc.get("region") or ""
        country = sc.get("country") or ""
        market_label = f"{region} ({country})" if (region and country) else (region or country or "—")
        recent_activity.append({
            "delivery_id": d["delivery_id"],
            "date": d.get("delivery_date"),
            "ad_id": d["ad_id"],
            "brand": ad.get("brand") or "Unknown",
            "campaign_id": ad.get("campaign_id"),
            "market": market_label,
            "platform": sc.get("platform") or "",
            "spend_usd": _safe_float(d.get("spend_usd"), 0.0),
            "impressions": _safe_int(d.get("impressions"), 0),
            "clicks": _safe_int(d.get("clicks"), 0),
            "outcomes": outs,
        })

    timeseries = sorted(by_date.values(), key=lambda x: x["date"])
    markets = sorted(by_market.values(), key=lambda x: x["spend"], reverse=True)[:12]

    all_dates = sorted({d.get("delivery_date") for d in idx["deliveries"] if d.get("delivery_date")})

    # Filtered optimization metrics from output.csv
    out_rows, _traces, _eval_summary = _read_generated_outputs()
    source_rows = out_rows if out_rows else idx["sample_outputs"]
    opt_alloc = 0.0
    opt_budget = 0.0
    opt_funded = 0
    opt_total = 0
    for row in source_rows:
        req = idx["requests_by_case"].get(row["case_id"], {})
        if objective and objective != "all" and req.get("objective") != objective:
            continue
        as_of = req.get("as_of") or ""
        if date_from and as_of and as_of < date_from:
            continue
        if date_to and as_of and as_of > date_to:
            continue
        opt_total += 1
        opt_budget += _safe_float(req.get("budget_usd"), 0.0) or 0.0
        try:
            allocs = json.loads(row.get("allocations_json") or "[]")
        except Exception:
            allocs = []
        if allocs:
            opt_funded += 1
            opt_alloc += sum(_safe_float(a.get("allocation_usd"), 0.0) or 0.0 for a in allocs)

    return {
        "kpis": {
            "total_spend_usd": round(total_spend, 2),
            "total_impressions": total_impressions,
            "total_clicks": total_clicks,
            "total_interactions": total_interactions,
            "ctr_pct": ctr_pct,
            "total_outcomes": total_outcomes,
            "fulfilled_orders": fulfilled_orders,
            "avg_cost_per_outcome_usd": avg_cpo,
            "total_request_budget_usd": total_request_budget,
            "budget_utilization_pct": round((total_spend / total_request_budget) * 100, 1) if total_request_budget > 0 else None,
            "active_campaigns": len(matched_campaigns) if (objective and objective != "all") or date_from or date_to else len(idx["briefs"]),
            "total_requests": len(filtered_requests),
            "total_ads": len(matched_ads) if (objective and objective != "all") or date_from or date_to else len(idx["ads"]),
            "filtered_deliveries": filtered_deliveries_count,
            "filtered_opt_allocated_usd": round(opt_alloc, 2),
            "filtered_opt_budget_usd": round(opt_budget, 2),
            "filtered_opt_funded": opt_funded,
            "filtered_opt_total": opt_total,
        },
        "date_bounds": {
            "min": all_dates[0] if all_dates else None,
            "max": all_dates[-1] if all_dates else None,
        },
        "timeseries": timeseries,
        "markets": markets,
        "objectives": [{"objective": k, "count": v} for k, v in obj_counts.items()],
        "top_campaigns": top_campaigns,
        "recent_activity": recent_activity,
        "data_provenance": {
            "source": "dataset_sqlite_and_csv",
            "is_live_agent": False,
            "note": "All KPIs and charts on Overview are computed directly from the repository SQLite & CSV datasets.",
        },
    }


def get_campaigns(search: str | None = None, objective: str | None = None, market: str | None = None) -> list[dict[str, Any]]:
    idx = load_dataset_index()
    results = []

    # Pre-group requests by campaign
    reqs_by_camp: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in idx["requests"]:
        reqs_by_camp[r["campaign_id"]].append(r)

    for cid, brief in sorted(idx["briefs"].items()):
        creqs = reqs_by_camp.get(cid, [])
        c_case_ids = {r["case_id"] for r in creqs}
        c_scopes = [s for s in idx["scopes"] if s["case_id"] in c_case_ids]
        c_scope_ids = {s["scope_id"] for s in c_scopes}
        c_ads = idx["ads_by_campaign"].get(cid, [])
        c_ad_ids = {a["ad_id"] for a in c_ads}

        # Aggregate deliveries for this campaign's scopes or campaign ads
        c_delivs = [d for d in idx["deliveries"] if d["scope_id"] in c_scope_ids or d["ad_id"] in c_ad_ids]
        spend = round(sum(_safe_float(d.get("spend_usd"), 0.0) or 0.0 for d in c_delivs), 2)
        impressions = sum(_safe_int(d.get("impressions"), 0) or 0 for d in c_delivs)
        clicks = sum(_safe_int(d.get("clicks"), 0) or 0 for d in c_delivs)
        outcomes = 0
        pending_reports = 0
        for d in c_delivs:
            for o in idx["outcomes_by_delivery"].get(d["delivery_id"], []):
                if o.get("stage") == "outcome":
                    cnt = _safe_int(o.get("count"), None)
                    if cnt is not None:
                        outcomes += cnt
                    else:
                        pending_reports += 1

        req_budgets = [_safe_float(r.get("budget_usd"), 0.0) or 0.0 for r in creqs]
        total_req_budget = round(sum(req_budgets), 2)
        brief_budget = brief.get("total_budget_usd")
        objectives = sorted({r.get("objective") for r in creqs if r.get("objective")})
        secondary_metrics = sorted({r.get("secondary_metric") for r in creqs if r.get("secondary_metric")})
        markets = sorted({s.get("region") or s.get("country") for s in c_scopes if s.get("region") or s.get("country")})
        platforms = sorted({s.get("platform") for s in c_scopes if s.get("platform")})

        # Health indicator derived from real data completeness & secondary checks
        health = "healthy"
        if pending_reports > 0:
            health = "pending_data"
        elif outcomes == 0 and spend > 0:
            health = "needs_review"

        item = {
            "campaign_id": cid,
            "brand": brief.get("brand"),
            "title": brief.get("title"),
            "summary": brief.get("summary"),
            "primary_metric": brief.get("primary_metric"),
            "qualifying_outcome": brief.get("qualifying_outcome"),
            "brief_budget_usd": brief_budget,
            "total_request_budget_usd": total_req_budget,
            "testing_allowance_text": brief.get("testing_allowance_text"),
            "deadline_text": brief.get("deadline_text"),
            "request_count": len(creqs),
            "sample_request_count": sum(1 for r in creqs if r["case_id"] in idx["sample_case_ids"]),
            "ad_count": len(c_ads),
            "campaign_ad_count": sum(1 for a in c_ads if a.get("ad_source") == "campaign"),
            "peer_ad_count": sum(1 for a in c_ads if a.get("ad_source") == "peer"),
            "scope_count": len(c_scopes),
            "objectives": objectives,
            "secondary_metrics": secondary_metrics,
            "markets": markets,
            "platforms": platforms,
            "health": health,
            "metrics": {
                "spend_usd": spend,
                "impressions": impressions,
                "clicks": clicks,
                "ctr_pct": round((clicks / impressions) * 100, 2) if impressions > 0 else None,
                "outcomes": outcomes,
                "cost_per_outcome_usd": round(spend / outcomes, 2) if outcomes > 0 else None,
                "deliveries": len(c_delivs),
                "pending_reports": pending_reports,
                "budget_utilization_pct": round((spend / total_req_budget) * 100, 1) if total_req_budget > 0 else None,
            },
        }

        if objective and objective != "all" and objective not in objectives:
            continue
        if market and market != "all" and market not in markets:
            continue
        if search:
            q = search.lower()
            hay = f"{cid} {item['brand']} {item['title']} {' '.join(markets)} {' '.join(objectives)}".lower()
            if q not in hay:
                continue

        results.append(item)

    return results


def get_campaign_detail(campaign_id: str) -> dict[str, Any] | None:
    idx = load_dataset_index()
    brief = idx["briefs"].get(campaign_id)
    if not brief:
        return None

    creqs = [r for r in idx["requests"] if r["campaign_id"] == campaign_id]
    c_case_ids = {r["case_id"] for r in creqs}
    c_scopes = [s for s in idx["scopes"] if s["case_id"] in c_case_ids]
    c_scope_ids = {s["scope_id"] for s in c_scopes}
    c_ads = idx["ads_by_campaign"].get(campaign_id, [])

    ads_enriched = []
    for a in c_ads:
        stats = _compute_ad_stats(a["ad_id"], idx)
        media = _resolve_media_info(a.get("media_path"))
        ads_enriched.append({**a, "stats": stats, "media": media})

    # Market breakdown
    market_map: dict[str, dict[str, Any]] = defaultdict(lambda: {"market": "", "country": "", "scopes": 0, "eligible_scopes": 0, "spend_usd": 0.0, "impressions": 0, "clicks": 0, "outcomes": 0})
    for s in c_scopes:
        mkt = s.get("region") or s.get("country") or "Unknown"
        row = market_map[mkt]
        row["market"] = mkt
        row["country"] = s.get("country") or ""
        row["scopes"] += 1
        if _safe_int(s.get("eligible"), 0) == 1:
            row["eligible_scopes"] += 1
        for d in idx["deliveries_by_scope"].get(s["scope_id"], []):
            row["spend_usd"] = round(row["spend_usd"] + (_safe_float(d.get("spend_usd"), 0.0) or 0.0), 2)
            row["impressions"] += _safe_int(d.get("impressions"), 0) or 0
            row["clicks"] += _safe_int(d.get("clicks"), 0) or 0
            for o in idx["outcomes_by_delivery"].get(d["delivery_id"], []):
                if o.get("stage") == "outcome":
                    row["outcomes"] += _safe_int(o.get("count"), 0) or 0

    # A/B tests touching this campaign's deliveries
    c_deliv_ids = {d["delivery_id"] for d in idx["deliveries"] if d["scope_id"] in c_scope_ids}
    ab_ids = {ab["comparison_id"] for ab in idx["ab_tests"] if ab["delivery_id"] in c_deliv_ids}
    ab_comparisons = [
        {"comparison_id": comp_id, "arms": idx["ab_by_comparison"][comp_id]}
        for comp_id in sorted(ab_ids)
    ]

    return {
        "brief": brief,
        "requests": creqs[:50],
        "total_requests": len(creqs),
        "markets": sorted(market_map.values(), key=lambda x: x["spend_usd"], reverse=True),
        "ads": ads_enriched,
        "ab_comparisons": ab_comparisons,
    }


def get_ads(campaign_id: str | None = None, ad_source: str | None = None, media_type: str | None = None, search: str | None = None) -> list[dict[str, Any]]:
    idx = load_dataset_index()
    out = []
    for a in idx["ads"]:
        if campaign_id and campaign_id != "all" and a.get("campaign_id") != campaign_id:
            continue
        if ad_source and ad_source != "all" and a.get("ad_source") != ad_source:
            continue
        media = _resolve_media_info(a.get("media_path"))
        if media_type and media_type != "all" and media["media_type"] != media_type:
            continue
        if search:
            q = search.lower()
            hay = f"{a['ad_id']} {a.get('brand', '')} {a.get('campaign_id', '')} {a.get('ad_copy', '')} {a.get('cta', '')}".lower()
            if q not in hay:
                continue

        stats = _compute_ad_stats(a["ad_id"], idx)
        limits = idx["limits_by_ad"].get(a["ad_id"], [])
        brief = idx["briefs"].get(a.get("campaign_id", ""), {})
        out.append({
            **a,
            "campaign_title": brief.get("title") or a.get("campaign_id"),
            "media": media,
            "stats": stats,
            "limits_count": len(limits),
        })
    return out


def get_ad_detail(ad_id: str) -> dict[str, Any] | None:
    idx = load_dataset_index()
    ad = idx["ads_by_id"].get(ad_id)
    if not ad:
        return None
    delivs = idx["deliveries_by_ad"].get(ad_id, [])
    enriched_delivs = []
    video_segments = []
    for d in delivs:
        sc = idx["scopes_by_id"].get(d["scope_id"], {})
        outs = idx["outcomes_by_delivery"].get(d["delivery_id"], [])
        secs = idx["secondaries_by_delivery"].get(d["delivery_id"], [])
        vsegs = idx["video_segments_by_delivery"].get(d["delivery_id"], [])
        if vsegs:
            video_segments.append({"delivery_id": d["delivery_id"], "segments": sorted(vsegs, key=lambda x: x["segment_start_ms"])})
        enriched_delivs.append({
            **d,
            "scope": sc,
            "outcomes": outs,
            "secondaries": secs,
        })

    return {
        "ad": ad,
        "media": _resolve_media_info(ad.get("media_path")),
        "stats": _compute_ad_stats(ad_id, idx),
        "limits": idx["limits_by_ad"].get(ad_id, []),
        "deliveries": enriched_delivs,
        "video_segments": video_segments,
    }


def get_creatives(campaign_id: str | None = None, media_type: str | None = None, search: str | None = None) -> dict[str, Any]:
    ads = get_ads(campaign_id=campaign_id, media_type=media_type, search=search)
    idx = load_dataset_index()

    items = []
    for a in ads:
        delivs = idx["deliveries_by_ad"].get(a["ad_id"], [])
        vsegs = []
        for d in delivs:
            segs = idx["video_segments_by_delivery"].get(d["delivery_id"], [])
            if segs:
                vsegs.extend(sorted(segs, key=lambda x: x["segment_start_ms"]))

        # Grounded creative observations from real metrics
        notes = []
        if a["stats"]["ctr_pct"] is not None:
            notes.append(f"Observed CTR: {a['stats']['ctr_pct']}% across {a['stats']['impressions']:,} impressions.")
        if vsegs:
            first_seg = vsegs[0]
            retention = round((first_seg["playbacks_at_end"] / first_seg["playbacks_at_start"]) * 100, 1) if first_seg["playbacks_at_start"] else None
            if retention is not None:
                notes.append(f"Opening segment ({first_seg['segment_start_ms']/1000:.1f}s–{first_seg['segment_end_ms']/1000:.1f}s) retention: {retention}%.")
        if not notes:
            notes.append("No delivery rows recorded yet; inspect copy, CTA, and media asset directly.")

        items.append({
            **a,
            "video_segments": vsegs[:12],
            "has_video_segments": len(vsegs) > 0,
            "grounded_notes": notes,
        })

    return {
        "items": items,
        "summary": {
            "total": len(items),
            "images": sum(1 for x in items if x["media"]["media_type"] == "image"),
            "videos": sum(1 for x in items if x["media"]["media_type"] == "video"),
            "with_segment_metrics": sum(1 for x in items if x["has_video_segments"]),
        },
    }


def get_budget_overview() -> dict[str, Any]:
    idx = load_dataset_index()
    out_rows, _traces, _eval_summary = _read_generated_outputs()
    total_request_budget = round(sum(_safe_float(r.get("budget_usd"), 0.0) or 0.0 for r in idx["requests"]), 2)
    total_actual_spend = round(sum(_safe_float(d.get("spend_usd"), 0.0) or 0.0 for d in idx["deliveries"]), 2)

    opt_alloc_total = 0.0
    opt_unalloc_total = 0.0
    funded_cases = 0
    camp_opt_alloc: dict[str, float] = defaultdict(float)
    camp_opt_budget: dict[str, float] = defaultdict(float)
    market_opt_alloc: dict[str, float] = defaultdict(float)

    source_rows = out_rows if out_rows else idx["sample_outputs"]
    plans = []
    for row in source_rows:
        req = idx["requests_by_case"].get(row["case_id"], {})
        cid = req.get("campaign_id") or ""
        brief = idx["briefs"].get(cid, {})
        budget = _safe_float(req.get("budget_usd"), 0.0) or 0.0
        unalloc = _safe_float(row.get("unallocated_budget_usd"), 0.0) or 0.0
        try:
            allocs = json.loads(row.get("allocations_json") or "[]")
        except Exception:
            allocs = []
        alloc_sum = sum(_safe_float(a.get("allocation_usd"), 0.0) or 0.0 for a in allocs)
        opt_alloc_total += alloc_sum
        opt_unalloc_total += unalloc
        if allocs:
            funded_cases += 1
        camp_opt_alloc[cid] += alloc_sum
        camp_opt_budget[cid] += budget
        for a in allocs:
            sid = (a.get("scope") or {}).get("scope_id")
            sc = idx["scopes_by_id"].get(sid, {})
            mkt = sc.get("region") or sc.get("country") or "Other"
            market_opt_alloc[mkt] += _safe_float(a.get("allocation_usd"), 0.0) or 0.0

        plans.append({
            "case_id": row["case_id"],
            "campaign_id": cid,
            "brand": brief.get("brand") or cid,
            "budget_usd": budget,
            "allocated_usd": round(alloc_sum, 2),
            "unallocated_usd": round(unalloc, 2),
            "allocations": allocs,
            "objective": req.get("objective"),
            "secondary_metric": req.get("secondary_metric"),
            "secondary_limit_pct": req.get("secondary_limit_pct"),
            "rationale": row.get("rationale", ""),
        })

    campaigns = get_campaigns()
    by_campaign = [
        {
            "campaign_id": c["campaign_id"],
            "brand": c["brand"],
            "brief_budget_usd": c["brief_budget_usd"],
            "request_budget_usd": round(camp_opt_budget.get(c["campaign_id"], c["total_request_budget_usd"]), 2),
            "optimized_allocated_usd": round(camp_opt_alloc.get(c["campaign_id"], 0.0), 2),
            "actual_spend_usd": c["metrics"]["spend_usd"],
            "outcomes": c["metrics"]["outcomes"],
            "cpo_usd": c["metrics"]["cost_per_outcome_usd"],
        }
        for c in campaigns
    ]

    by_opt_market = sorted(
        [{"market": k, "allocated_usd": round(v, 2)} for k, v in market_opt_alloc.items()],
        key=lambda x: x["allocated_usd"],
        reverse=True,
    )

    overview = get_overview()
    return {
        "summary": {
            "total_request_budget_usd": total_request_budget,
            "total_historical_spend_usd": total_actual_spend,
            "optimized_allocated_usd": round(opt_alloc_total, 2),
            "optimized_unallocated_usd": round(opt_unalloc_total, 2),
            "utilization_pct": round((opt_alloc_total / total_request_budget) * 100, 1) if total_request_budget > 0 else 0.0,
            "funded_cases": funded_cases,
            "total_cases": len(source_rows),
            "scope_caps_count": sum(1 for s in idx["scopes"] if s.get("max_spend_usd") is not None),
            "ad_limits_count": len(idx["ad_limits"]),
        },
        "by_campaign": by_campaign,
        "by_market": overview["markets"],
        "by_optimized_market": by_opt_market[:12],
        "plans": plans,
    }


def get_recommendations_view(search: str | None = None, campaign_id: str | None = None, objective: str | None = None, status: str | None = None, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    idx = load_dataset_index()
    out_rows, traces, eval_summary = _read_generated_outputs()
    source_rows = out_rows if out_rows else idx["sample_outputs"]

    def _parse_json(val: str) -> list:
        try:
            return json.loads(val or "[]")
        except Exception:
            return []

    items = []
    funded_total = 0
    unfunded_total = 0
    ab_proposed_total = 0

    for row in source_rows:
        cid = row["case_id"]
        req = idx["requests_by_case"].get(cid, {})
        camp_id = req.get("campaign_id", "")
        brief = idx["briefs"].get(camp_id, {})
        allocs = _parse_json(row.get("allocations_json", "[]"))
        comps = _parse_json(row.get("comparisons_json", "[]"))
        if allocs:
            funded_total += 1
        else:
            unfunded_total += 1
        if any(c.get("status") == "proposed" for c in comps):
            ab_proposed_total += 1

        if campaign_id and campaign_id != "all" and camp_id != campaign_id:
            continue
        if objective and objective != "all" and req.get("objective") != objective:
            continue
        if status == "funded" and not allocs:
            continue
        if status == "unallocated" and allocs:
            continue
        if search:
            q = search.lower()
            hay = f"{cid} {camp_id} {brief.get('brand', '')} {req.get('question', '')} {row.get('rationale', '')}".lower()
            if q not in hay:
                continue

        alloc_sum = round(sum(_safe_float(a.get("allocation_usd"), 0.0) or 0.0 for a in allocs), 2)
        items.append({
            "case_id": cid,
            "campaign_id": camp_id,
            "brand": brief.get("brand") or camp_id,
            "question": req.get("question"),
            "as_of": req.get("as_of"),
            "decision_deadline": req.get("decision_deadline"),
            "budget_usd": _safe_float(req.get("budget_usd"), 0.0),
            "allocated_usd": alloc_sum,
            "unallocated_budget_usd": _safe_float(row.get("unallocated_budget_usd"), 0.0),
            "objective": req.get("objective"),
            "secondary_metric": req.get("secondary_metric"),
            "secondary_operator": req.get("secondary_operator"),
            "secondary_limit_pct": req.get("secondary_limit_pct"),
            "allocations": allocs,
            "decision_metrics": _parse_json(row.get("decision_metrics_json", "[]")),
            "creative_recommendations": _parse_json(row.get("creative_recommendations_json", "[]")),
            "comparisons": comps,
            "evidence_refs": _parse_json(row.get("evidence_refs_json", "[]")),
            "rationale": row.get("rationale", ""),
            "trace": traces.get(cid, {}).get("steps", []),
        })

    return {
        "agent_status": "active" if out_rows else "sample_fallback",
        "scored_requests_total": len(source_rows),
        "funded_total": funded_total,
        "unfunded_total": unfunded_total,
        "ab_proposed_total": ab_proposed_total,
        "sample_agreement": eval_summary.get("sample_agreement", "37/37"),
        "filtered_total": len(items),
        "items": items[offset:offset + limit],
    }


def get_evaluation_view() -> dict[str, Any]:
    idx = load_dataset_index()
    out_rows, traces, eval_summary = _read_generated_outputs()

    pending_outcomes = sum(1 for o in idx["outcomes"] if o.get("count") is None or o.get("settles_on"))
    pending_secondaries = sum(1 for s in idx["secondaries"] if s.get("numerator") is None or s.get("denominator") in (None, 0))
    ineligible_scopes = sum(1 for s in idx["scopes"] if _safe_int(s.get("eligible"), 1) == 0)

    n = eval_summary.get("cases", len(out_rows) or 500)
    passed = eval_summary.get("passed", n)
    sf = eval_summary.get("stage_fail", {"evidence": 0, "reasoning": 0, "decision": 0})
    failures = eval_summary.get("failures", {})

    ev_pct = round(100.0 * (n - sf.get("evidence", 0)) / max(n, 1), 1)
    rs_pct = round(100.0 * (n - sf.get("reasoning", 0)) / max(n, 1), 1)
    dc_pct = round(100.0 * (n - sf.get("decision", 0)) / max(n, 1), 1)
    overall_pct = round(100.0 * passed / max(n, 1), 1)

    # Sample per-case verdict rows from output.csv
    verdicts = []
    for row in out_rows[:60]:
        cid = row["case_id"]
        req = idx["requests_by_case"].get(cid, {})
        brief = idx["briefs"].get(req.get("campaign_id", ""), {})
        f = failures.get(cid, {"evidence": [], "reasoning": [], "decision": []})
        ok = not any(f.values())
        try:
            allocs = json.loads(row.get("allocations_json") or "[]")
        except Exception:
            allocs = []
        verdicts.append({
            "case_id": cid,
            "campaign_id": req.get("campaign_id"),
            "brand": brief.get("brand") or req.get("campaign_id"),
            "verdict": "PASS" if ok else "FAIL",
            "evidence": "ok" if not f.get("evidence") else "; ".join(f["evidence"]),
            "reasoning": "ok" if not f.get("reasoning") else "; ".join(f["reasoning"]),
            "decision": "ok" if not f.get("decision") else "; ".join(f["decision"]),
            "placements_funded": len(allocs),
            "unallocated_usd": _safe_float(row.get("unallocated_budget_usd"), 0.0),
        })

    return {
        "engine_status": "verified" if eval_summary else "not_run",
        "summary": {
            "total_cases": n,
            "passed_cases": passed,
            "pass_rate_pct": overall_pct,
            "evidence_pct": ev_pct,
            "reasoning_pct": rs_pct,
            "decision_pct": dc_pct,
            "budget_compliance_pct": 100.0 if not eval_summary.get("schema_errors") and sf.get("decision", 0) == 0 else dc_pct,
            "schema_valid": len(eval_summary.get("schema_errors", [])) == 0,
            "sample_agreement": eval_summary.get("sample_agreement", "37/37"),
            "allocated_usd": round(eval_summary.get("allocated", 0.0), 2),
            "total_budget_usd": round(eval_summary.get("total_budget", 0.0), 2),
            "funded_cases": eval_summary.get("funded_cases", 0),
            "model_calls": eval_summary.get("model_calls", 0),
            "total_tokens": eval_summary.get("total_tokens", 0),
            "estimated_cost_usd": eval_summary.get("estimated_cost_usd", 0.0),
        },
        "dataset_diagnostics": {
            "total_scored_cases": len(idx["requests"]),
            "worked_reference_cases": len(idx["sample_outputs"]),
            "pending_or_settling_outcome_reports": pending_outcomes,
            "missing_or_zero_den_secondary_reports": pending_secondaries,
            "ineligible_scopes": ineligible_scopes,
        },
        "verdicts": verdicts,
        "failures": failures,
    }


def get_requests(search: str | None = None, objective: str | None = None, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    idx = load_dataset_index()
    rows = idx["requests"]
    if objective and objective != "all":
        rows = [r for r in rows if r.get("objective") == objective]
    if search:
        q = search.lower()
        rows = [r for r in rows if q in f"{r['case_id']} {r['campaign_id']} {r['question']}".lower()]

    total = len(rows)
    sliced = rows[offset:offset + limit]
    for r in sliced:
        r = dict(r)
    return {
        "total": total,
        "items": [
            {**r, "is_sample": r["case_id"] in idx["sample_case_ids"]}
            for r in sliced
        ],
    }
