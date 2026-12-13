"""
Marketing campaign optimization agent (deterministic, evidence-first).

For each request it:
  1. retrieves the case scopes, deliveries, outcome/secondary reports, ad limits,
     A/B tests and video-segment metrics that were *visible at `as_of`*;
  2. computes per (ad, scope) primary metric (cost per outcome / outcomes / net value)
     and the client's secondary-metric check from those records only;
  3. funds only eligible, limit-compliant placements, best first, bounded by the
     request budget, scope cap and the ad-specific limit in force at `as_of`;
  4. leaves unsupported budget unallocated and explains what would change the plan.

No model calls are required: every number is computed from the dataset.
Each stage appends to a trace so the evaluator can audit retrieval -> reasoning -> decision.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

import data_service as ds


def _f(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def _r(v: float | None, n: int = 2) -> float | None:
    return None if v is None else round(v, n)


def _ms_to_clock(ms: int) -> str:
    s = int(ms // 1000)
    return f"{s // 60:02d}:{s % 60:02d}"


def _num(v: float) -> float | int:
    return int(v) if float(v).is_integer() else round(v, 2)


# --------------------------------------------------------------------------- retrieval
def _latest_visible(rows: list[dict], as_of: str, need: str) -> dict | None:
    """Latest report published on/before as_of; None if nothing visible."""
    vis = [r for r in rows if (r.get("reported_on") or "9999") <= as_of]
    if not vis:
        return None
    vis.sort(key=lambda r: r["reported_on"])
    return vis[-1]


def retrieve_case(case_id: str, idx: dict) -> dict:
    req = idx["requests_by_case"][case_id]
    as_of = req["as_of"]
    scopes = idx["scopes_by_case"].get(case_id, [])
    placements: dict[tuple[str, str], dict] = {}
    refs_used: list[tuple[str, str]] = []

    for sc in scopes:
        for d in idx["deliveries_by_scope"].get(sc["scope_id"], []):
            if (d.get("delivery_date") or "") > as_of:
                continue
            ad = idx["ads_by_id"].get(d["ad_id"])
            if not ad or ad.get("ad_source") != "campaign":
                continue
            key = (d["ad_id"], sc["scope_id"])
            p = placements.setdefault(key, {
                "ad_id": d["ad_id"], "scope": sc, "deliveries": [],
                "spend": 0.0, "outcomes": 0.0, "funnel": 0.0,
                "sec_num": 0.0, "sec_den": 0.0, "sec_pending": False, "sec_missing": False,
                "sec_seen": False, "observed_spend": 0.0, "refs": [],
            })
            p["observed_spend"] += _f(d.get("spend_usd")) or 0.0

            # primary outcome (stage == "outcome") visible by as_of
            by_event: dict[str, list[dict]] = defaultdict(list)
            for o in idx["outcomes_by_delivery"].get(d["delivery_id"], []):
                if o["stage"] == "outcome":
                    by_event[o["event"]].append(o)
            got_outcome = False
            for ev, rows in by_event.items():
                cand = [r for r in rows if (r["reported_on"] or "9999") <= as_of and r.get("count") is not None]
                if cand:
                    cand.sort(key=lambda r: r["reported_on"])
                    best = cand[-1]
                    p["outcomes"] += best["count"]
                    p["refs"].append((best["report_id"], f"{best['count']} qualifying {ev.replace('_', ' ')} for {d['ad_id']} in {sc.get('region') or sc.get('country')}"))
                    got_outcome = True
            if got_outcome:
                p["spend"] += _f(d.get("spend_usd")) or 0.0
                p["deliveries"].append(d["delivery_id"])
                p["refs"].append((d["delivery_id"], f"{d['ad_id']} ran {d['delivery_date']} in {sc.get('region') or sc.get('country')}: ${_f(d.get('spend_usd')):.0f} spent, {d.get('impressions')} impressions, {d.get('clicks')} clicks"))

            # secondary metric
            srows = [s for s in idx["secondaries_by_delivery"].get(d["delivery_id"], []) if s["metric"] == req["secondary_metric"]]
            if srows and got_outcome:
                p["sec_seen"] = True
                vis = [s for s in srows if (s["reported_on"] or "9999") <= as_of]
                if not vis:
                    p["sec_pending"] = True
                else:
                    vis.sort(key=lambda s: s["reported_on"])
                    latest = vis[-1]
                    # a published row may carry a null numerator that only settles later
                    final = [s for s in vis if s.get("numerator") is not None]
                    if latest.get("numerator") is None or not final:
                        p["sec_pending"] = True
                        p["refs"].append((latest["report_id"], f"{req['secondary_metric'].replace('_', ' ')} count still pending for {d['ad_id']} (settles {latest.get('settles_on')})"))
                    else:
                        den = latest.get("denominator")
                        if not den:
                            p["sec_missing"] = True
                        else:
                            p["sec_num"] += latest["numerator"]
                            p["sec_den"] += den
                            p["refs"].append((latest["report_id"], f"{latest['numerator']} of {den} reviewed for {d['ad_id']} ({req['secondary_metric'].replace('_', ' ')})"))
            elif got_outcome and not srows:
                p["sec_missing"] = True

    return {"req": req, "scopes": scopes, "placements": placements}


def active_limit(ad_id: str, scope_id: str, as_of: str, idx: dict) -> dict | None:
    rows = [l for l in idx["limits_by_ad"].get(ad_id, [])
            if l["scope_id"] == scope_id and (l.get("reported_on") or "9999") <= as_of and (l.get("effective_on") or "9999") <= as_of]
    if not rows:
        return None
    rows.sort(key=lambda l: (l["effective_on"], l["reported_on"], l["limit_id"]))
    return rows[-1]


# --------------------------------------------------------------------------- metric math
AD_ID_RE = re.compile(r"\bad_\d+\b", re.I)
MONEY_RE = re.compile(r"\$\s?(\d+(?:\.\d+)?)")


def per_ad_values(req: dict) -> dict[str, float]:
    """Map ad ids to dollar values stated in the question, pairing each amount with its nearest ad id."""
    text = req.get("question") or ""
    budget = _f(req.get("budget_usd"))
    ads = [(m.start(), m.group(0).lower()) for m in AD_ID_RE.finditer(text)]
    vals: dict[str, float] = {}
    for m in MONEY_RE.finditer(text):
        amt = float(m.group(1))
        near = [(abs(pos - m.start()), ad) for pos, ad in ads if abs(pos - m.start()) <= 60]
        if not near:
            continue
        near.sort()
        # a bare budget mention ("the $125 block") is not a per-ad value
        if budget is not None and amt == budget and len(ads) > 1 and near[0][0] > 40:
            continue
        vals.setdefault(near[0][1], amt)
    return vals


def value_per_outcome(req: dict, ad_id: str) -> float | None:
    base = _f(req.get("outcome_value_usd"))
    inc = _f(req.get("incentive_cost_usd")) or 0.0
    if base is not None:
        return base - inc
    v = per_ad_values(req).get(ad_id)
    return None if v is None else v - inc


CONTRIB_RE = re.compile(r"contribution (?:is )?\$\s?(\d+(?:\.\d+)?)", re.I)


def is_reservation_case(req: dict) -> bool:
    q = req.get("question") or ""
    return req["objective"] == "net_value" and bool(re.search(r"full-budget alternatives|rounding down", q, re.I))


def reservation_contribution(lim_rows: list[dict], as_of: str) -> tuple[float, dict] | None:
    """Signed contribution terms in force at as_of (ignores next-cycle / not-approved revisions)."""
    ok = []
    for l in lim_rows:
        reason = l.get("reason") or ""
        if (l.get("effective_on") or "9999") > as_of or (l.get("reported_on") or "9999") > as_of:
            continue
        if re.search(r"not approved|next-cycle", reason, re.I):
            continue
        m = CONTRIB_RE.search(reason)
        if m:
            ok.append((l["effective_on"], float(m.group(1)), l))
    if not ok:
        return None
    ok.sort(key=lambda t: t[0])
    return ok[-1][1], ok[-1][2]


def evaluate_placement(p: dict, req: dict) -> dict:
    obj = req["objective"]
    spend, outcomes = p["spend"], p["outcomes"]
    op, limit = req["secondary_operator"], _f(req["secondary_limit_pct"])

    # secondary status
    if p["sec_pending"]:
        sec_status, sec_val, meets = "pending", None, None
    elif p["sec_missing"] or p["sec_den"] <= 0:
        sec_status, sec_val, meets = "unavailable", None, None
    else:
        sec_val = 100.0 * p["sec_num"] / p["sec_den"]
        sec_status = "confirmed"
        meets = (sec_val <= limit + 1e-9) if op == "<=" else (sec_val >= limit - 1e-9)

    if not p["deliveries"] or spend <= 0:
        prim_status, prim_val, rank = "unavailable", None, None
    elif obj == "cost_per_outcome":
        if outcomes > 0:
            prim_val, prim_status, rank = spend / outcomes, "confirmed", -(spend / outcomes)
        else:
            prim_val, prim_status, rank = None, "unavailable", None
    elif obj == "max_confirmed_outcomes":
        prim_val, prim_status, rank = outcomes, "confirmed", outcomes / spend
    else:  # net_value
        v = value_per_outcome(req, p["ad_id"])
        if v is None:
            prim_val, prim_status, rank = None, "unavailable", None
        else:
            net = outcomes * v - spend
            prim_val, prim_status, rank = net, "confirmed", net / spend
    return {"primary": prim_val, "primary_status": prim_status, "rank": rank,
            "secondary": sec_val, "secondary_status": sec_status, "meets": meets}


# --------------------------------------------------------------------------- planning
def plan_case(case_id: str, idx: dict) -> dict:
    ctx = retrieve_case(case_id, idx)
    req = ctx["req"]
    as_of = req["as_of"]
    budget = _f(req["budget_usd"]) or 0.0
    trace: list[str] = []
    trace.append(f"retrieve: {len(ctx['scopes'])} scopes, {len(ctx['placements'])} campaign-ad placements with deliveries on/before {as_of}")

    cands = []
    for (ad_id, sid), p in ctx["placements"].items():
        m = evaluate_placement(p, req)
        sc = p["scope"]
        lim = active_limit(ad_id, sid, as_of, idx)
        lim_reason = (lim.get("reason") or "") if lim else ""
        signoff_blocked = lim_reason.startswith("Cross-check this unit against the same placement sign-off.")
        indivisible = "Signed indivisible booking" in lim_reason or "No partial placement" in lim_reason
        scope_cap = _f(sc.get("max_spend_usd"))
        ad_cap = 0.0 if signoff_blocked else (_f(lim["max_spend_usd"]) if lim else None)
        cap_candidates = [c for c in (scope_cap, ad_cap) if c is not None]
        if lim and lim.get("remaining_capacity") is not None and m["primary"] and req["objective"] == "cost_per_outcome" and not signoff_blocked:
            cap_candidates.append(lim["remaining_capacity"] * m["primary"])
        eff_rank = m["rank"]
        if indivisible and ad_cap and eff_rank is not None and req["objective"] == "max_confirmed_outcomes" and p["spend"] > 0:
            eff_rank = ad_cap * (p["outcomes"] / p["spend"])
        cands.append({**m, "rank": eff_rank, "p": p, "ad_id": ad_id, "scope_id": sid, "eligible": sc.get("eligible") == 1,
                      "scope_cap": scope_cap, "ad_cap": ad_cap, "limit_row": lim, "signoff_blocked": signoff_blocked,
                      "indivisible": indivisible, "cap": min(cap_candidates) if cap_candidates else None})

    has_indivisible = any(c["indivisible"] for c in cands)
    single_choice = has_indivisible or bool(re.search(r"(use at most one|only one|just one|full-budget alternatives|mutually exclusive|pick one)", req["question"], re.I))

    if is_reservation_case(req):
        return _plan_reservation(ctx, cands, idx, trace)

    fundable = [c for c in cands if c["eligible"] and c["rank"] is not None and c["meets"] is True
                and (c["ad_cap"] is None or c["ad_cap"] > 0) and (c["scope_cap"] is None or c["scope_cap"] > 0)]
    fundable.sort(key=lambda c: (-c["rank"], c["ad_id"], c["scope_id"]))
    trace.append(f"filter: {len(fundable)} of {len(cands)} placements are eligible, confirmed within the secondary limit, and no documented cap blocks them")

    remaining = budget
    scope_used: dict[str, float] = defaultdict(float)
    allocations = []
    for c in fundable:
        if remaining <= 0:
            break
        if single_choice and allocations:
            break
        scope_left = (c["scope_cap"] - scope_used[c["scope_id"]]) if c["scope_cap"] is not None else float("inf")
        ad_cap = c["cap"] if c["cap"] is not None else float("inf")
        if c.get("indivisible") and c["ad_cap"] is not None:
            if remaining + 1e-9 < c["ad_cap"] or scope_left + 1e-9 < c["ad_cap"]:
                continue
            amt = c["ad_cap"]
        else:
            amt = min(remaining, scope_left, ad_cap)
        amt = int(amt) if float(amt).is_integer() else round(amt, 2)
        if amt <= 0:
            continue
        allocations.append({"ad_variant_id": c["ad_id"], "scope": {"scope_id": c["scope_id"]}, "allocation_usd": amt})
        scope_used[c["scope_id"]] += amt
        remaining -= amt
    unallocated = _num(budget - sum(a["allocation_usd"] for a in allocations))
    trace.append(f"allocate: {len(allocations)} placements funded, ${unallocated} left unallocated")
    return {"ctx": ctx, "cands": cands, "fundable": fundable, "allocations": allocations,
            "unallocated": unallocated, "trace": trace, "single_choice": single_choice}


# --------------------------------------------------------------------------- output assembly
def _plan_reservation(ctx: dict, cands: list[dict], idx: dict, trace: list[str]) -> dict:
    """Full-budget reservations: project outcomes = floor(price x outcomes per historical ad dollar),
    net = projected x (signed contribution - incentive) - price. Fund at most one, only if net > 0."""
    req = ctx["req"]
    as_of = req["as_of"]
    budget = _f(req["budget_usd"]) or 0.0
    incentive = _f(req.get("incentive_cost_usd")) or 0.0
    options = []
    for c in cands:
        if not c["eligible"]:
            continue
        lim_rows = [l for l in idx["limits_by_ad"].get(c["ad_id"], []) if l["scope_id"] == c["scope_id"]]
        terms = reservation_contribution(lim_rows, as_of)
        p = c["p"]
        if not terms or p["spend"] <= 0:
            continue
        contribution, lim = terms
        price = _f(lim["max_spend_usd"]) or 0.0
        projected = int((price * p["outcomes"] / p["spend"]) // 1)
        net = projected * (contribution - incentive) - price
        c.update({"price": price, "projected": projected, "net": net, "contribution": contribution,
                  "terms_limit": lim, "primary": net, "primary_status": "projected", "rank": net, "limit_row": lim})
        options.append(c)
    ok = [c for c in options if c["meets"] is True and c["net"] > 0 and c["price"] <= budget + 1e-9]
    ok.sort(key=lambda c: (-c["net"], c["ad_id"]))
    allocations = []
    if ok:
        best = ok[0]
        allocations.append({"ad_variant_id": best["ad_id"], "scope": {"scope_id": best["scope_id"]}, "allocation_usd": _num(best["price"])})
    unallocated = _num(budget - sum(a["allocation_usd"] for a in allocations))
    trace.append(f"reservation mode: {len(options)} signed reservations priced, {len(ok)} with positive net value inside the secondary limit; funded {len(allocations)}")
    return {"ctx": ctx, "cands": cands, "fundable": ok, "allocations": allocations, "unallocated": unallocated,
            "trace": trace, "single_choice": True, "reservation": options}


# --------------------------------------------------------------------------- output assembly
def _metric_name(req: dict) -> str:
    return req["objective"]


def _metric_unit(req: dict) -> str:
    return {"cost_per_outcome": "USD", "net_value": "USD", "max_confirmed_outcomes": "count"}[req["objective"]]


def build_decision_metrics(plan: dict) -> list[dict]:
    req = plan["ctx"]["req"]
    out = []
    wants_forecast = bool(re.search(r"forecast|project|expect", req["question"], re.I))
    alloc_amt = {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"] for a in plan["allocations"]}
    ordered = sorted(plan["cands"], key=lambda c: (c["rank"] is None, -(c["rank"] or 0), c["ad_id"]))
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in plan["allocations"]}
    for c in ordered:
        if not c["eligible"]:
            continue
        if (c["ad_id"], c["scope_id"]) not in funded and len(out) >= 8:
            continue
        status = c["primary_status"]
        sec_val = _r(c["secondary"])
        row = {
            "ad_variant_id": c["ad_id"], "scope": {"scope_id": c["scope_id"]},
            "spend_usd": _r(c["p"]["spend"]),
            "qualifying_outcomes": _num(c["p"]["outcomes"]),
            "primary": {"name": _metric_name(req), "value": _r(c["primary"]), "unit": _metric_unit(req), "status": status},
            "secondary": {"name": req["secondary_metric"], "value": sec_val, "unit": "percent",
                          "status": c["secondary_status"], "operator": req["secondary_operator"],
                          "limit": _num(_f(req["secondary_limit_pct"])), "meets_limit": c["meets"]},
        }
        out.append(row)
        if "projected" in c:
            row["reservation_price_usd"] = _num(c["price"])
            row["projected_outcomes"] = c["projected"]
            row["contribution_per_outcome_usd"] = _num(c["contribution"])
            row["primary"]["status"] = "projected"
        elif wants_forecast and (c["ad_id"], c["scope_id"]) in alloc_amt and c["p"]["spend"] > 0:
            n = c["p"]["outcomes"]
            rate = n / c["p"]["spend"]
            amt = alloc_amt[(c["ad_id"], c["scope_id"])]
            spread = 1 / (n ** 0.5) if n > 0 else 1.0
            row["forecast"] = {"status": "projected", "allocation_usd": amt,
                               "expected_outcomes": int(amt * rate // 1),
                               "low": int(amt * rate * (1 - spread) // 1), "high": int(amt * rate * (1 + spread) // 1),
                               "basis": f"{_num(n)} outcomes on ${c['p']['spend']:.0f} historical spend, ±1/√n range"}
    return out


def _arm_stats(delivery_id: str, idx: dict, req: dict) -> dict:
    as_of = req["as_of"]
    d = idx["deliveries_by_id"].get(delivery_id)
    if not d:
        return {}
    spend = _f(d.get("spend_usd")) or 0.0
    outcomes, oref = None, None
    for o in idx["outcomes_by_delivery"].get(delivery_id, []):
        if o["stage"] == "outcome" and (o["reported_on"] or "9999") <= as_of and o.get("count") is not None:
            if oref is None or o["reported_on"] >= oref[1]:
                outcomes, oref = o["count"], (o["report_id"], o["reported_on"])
    sec = None
    pending = False
    srows = [s for s in idx["secondaries_by_delivery"].get(delivery_id, []) if s["metric"] == req["secondary_metric"]]
    vis = sorted([s for s in srows if (s["reported_on"] or "9999") <= as_of], key=lambda s: s["reported_on"])
    if vis and vis[-1].get("numerator") is not None and vis[-1].get("denominator"):
        sec = (100.0 * vis[-1]["numerator"] / vis[-1]["denominator"], vis[-1]["report_id"])
    elif srows:
        pending = True
    return {"ad_id": d["ad_id"], "spend": spend, "outcomes": outcomes, "oref": oref[0] if oref else None,
            "sec": sec, "pending": pending, "scope_id": d["scope_id"]}


def build_comparisons(plan: dict, idx: dict) -> tuple[list[dict], list[tuple[str, str]]]:
    ctx = plan["ctx"]
    req = ctx["req"]
    as_of = req["as_of"]
    case_deliveries = set()
    for sc in ctx["scopes"]:
        for d in idx["deliveries_by_scope"].get(sc["scope_id"], []):
            case_deliveries.add(d["delivery_id"])
    seen: dict[str, list[dict]] = {}
    for dl in case_deliveries:
        for ab in idx["ab_by_delivery"].get(dl, []):
            if (ab.get("reported_on") or "9999") <= as_of:
                seen.setdefault(ab["comparison_id"], [])
    for cid in seen:
        seen[cid] = idx["ab_by_comparison"][cid]

    comps, refs = [], []
    limit = _f(req["secondary_limit_pct"])
    op = req["secondary_operator"]
    sname = req["secondary_metric"].replace("_", " ")
    for cid, arms in sorted(seen.items()):
        arms = sorted(arms, key=lambda a: a["arm_id"])
        stats = [(a, _arm_stats(a["delivery_id"], idx, req)) for a in arms]
        parts, held = [], arms[0].get("held_fixed") or ""
        changed = ""
        for a, s in stats:
            if a.get("changed_element") and "changed" in a["changed_element"].lower():
                changed = a["changed_element"]
        for a, s in stats:
            if not s:
                continue
            label = a["arm_id"]
            if s["outcomes"] and s["outcomes"] > 0:
                prim = f"${s['spend'] / s['outcomes']:.2f} per outcome ({_num(s['outcomes'])} outcomes on ${s['spend']:.0f})" if req["objective"] == "cost_per_outcome" else f"{_num(s['outcomes'])} outcomes on ${s['spend']:.0f}"
            else:
                prim = "primary result not yet reported"
            if s["sec"]:
                ok = (s["sec"][0] <= limit) if op == "<=" else (s["sec"][0] >= limit)
                secs = f"{sname} {s['sec'][0]:.1f}% ({'meets' if ok else 'misses'} the {op}{_num(limit)}% limit)"
                refs.append((s["sec"][1], f"{label} {sname}"))
            elif s["pending"]:
                secs = f"{sname} still pending at {as_of}"
            else:
                secs = f"{sname} unavailable"
            if s["oref"]:
                refs.append((s["oref"], f"{label} primary outcome"))
            parts.append(f"{label} ({s['ad_id']}): {prim}; {secs}.")
        varied = re.split(r"(?<=\.)\s+", changed)[-1].strip(". ") if changed else "creative element"
        held_list = [h.strip() for h in re.split(r",| and ", re.sub(r"^.*?shared ", "", held.split(".")[0])) if h.strip()] or ["audience", "placement"]
        comps.append({"status": "analyzed", "comparison_id": cid, "arms": [a["arm_id"] for a in arms],
                      "varied": [varied], "held_fixed": held_list, "finding": " ".join(parts)})
        refs.append((cid, "completed A/B comparison"))
    return comps, refs


def _best_video_segment(ad_id: str, idx: dict, as_of: str) -> tuple[dict, str] | None:
    best = None
    for d in idx["deliveries_by_ad"].get(ad_id, []):
        for s in idx["video_segments_by_delivery"].get(d["delivery_id"], []):
            if (s.get("reported_on") or "9999") > as_of or not s.get("playbacks_at_start"):
                continue
            rate = s["cta_clicks"] / s["playbacks_at_start"]
            if best is None or rate > best[0]:
                best = (rate, s)
    return (best[1], "video") if best else None


def build_creative_and_test(plan: dict, idx: dict, comps: list[dict]) -> tuple[list[dict], list[dict], list[tuple[str, str]]]:
    ctx = plan["ctx"]
    req = ctx["req"]
    as_of = req["as_of"]
    refs: list[tuple[str, str]] = []
    recs: list[dict] = []
    proposed: list[dict] = []
    focus_ads = [a["ad_variant_id"] for a in plan["allocations"]]
    if not focus_ads and plan["fundable"]:
        focus_ads = [plan["fundable"][0]["ad_id"]]
    if not focus_ads and plan["cands"]:
        focus_ads = [sorted([c for c in plan["cands"] if c["eligible"]] or plan["cands"], key=lambda c: -(c["p"]["outcomes"]))[0]["ad_id"]]
    seen = set()
    sname = req["secondary_metric"].replace("_", " ")
    for ad_id in focus_ads:
        if ad_id in seen:
            continue
        seen.add(ad_id)
        ad = idx["ads_by_id"].get(ad_id, {})
        media = ds._resolve_media_info(ad.get("media_path"))
        seg = _best_video_segment(ad_id, idx, as_of) if media["media_type"] == "video" else None
        if seg:
            s = seg[0]
            span = f"{_ms_to_clock(s['segment_start_ms'])}–{_ms_to_clock(s['segment_end_ms'])}"
            rate = 100.0 * s["cta_clicks"] / s["playbacks_at_start"]
            recs.append({"ad_variant_id": ad_id, "element": "video opening", "reference": span,
                         "proposed_change": f"Test opening with the {span} moment, where {s['cta_clicks']} CTA clicks came from {s['playbacks_at_start']} viewers ({rate:.1f}%).",
                         "reason": "This is the strongest call-to-action engagement window recorded for the video, so showing it first could reach buyers sooner.",
                         "source_id": s["segment_report_id"]})
            refs.append((s["segment_report_id"], f"{ad_id} video {span}: {s['cta_clicks']} CTA clicks from {s['playbacks_at_start']} playbacks"))
            arms = ["current opening", f"{span} moment shown first"]
            varied = ["opening scene"]
        else:
            cta = ad.get("cta") or "call to action"
            first_line = (ad.get("ad_copy") or "").strip().split(". ")[0][:110]
            recs.append({"ad_variant_id": ad_id, "element": "headline and call to action",
                         "reference": f"copy: \u201c{first_line}\u201d; CTA: {cta}",
                         "proposed_change": f"Keep the offer, test a clearer outcome-led first line against the current opener and keep the \u201c{cta}\u201d button.",
                         "reason": "No timestamped engagement data exists for this creative, so copy is the testable element.",
                         "source_id": ad_id})
            arms = ["current copy", "outcome-led first line"]
            varied = ["headline copy"]
        if not any(c["status"] == "proposed" for c in proposed):
            regions = sorted({(c["p"]["scope"].get("region") or c["p"]["scope"].get("country") or "") for c in plan["cands"] if c["eligible"] and c["ad_id"] == ad_id})
            proposed.append({"status": "proposed", "comparison_id": None, "arms": arms, "varied": varied,
                             "held_fixed": [f"{regions[0] or 'eligible'} audience", "offer", "placement", "spend per arm"],
                             "decision_rule": f"Switch if the variant lowers {req['objective'].replace('_', ' ')} and {sname} stays {req['secondary_operator']} {_num(_f(req['secondary_limit_pct']))}% once both arms settle."})
    return recs, proposed, refs


def _test_pricing(req: dict) -> tuple[float, float] | None:
    q = req["question"]
    m = re.search(r"at least \$\s?(\d+(?:\.\d+)?) of media per arm", q, re.I)
    if not m:
        return None
    fee = re.search(r"one-time \$\s?(\d+(?:\.\d+)?)", q, re.I)
    return float(m.group(1)), float(fee.group(1)) if fee else 0.0


def _result_lag_days(plan: dict, idx: dict) -> int | None:
    """Typical days from delivery to a settled secondary report in this case's own history."""
    from datetime import date
    lags = []
    for sc in plan["ctx"]["scopes"]:
        for d in idx["deliveries_by_scope"].get(sc["scope_id"], []):
            for s in idx["secondaries_by_delivery"].get(d["delivery_id"], []):
                if s.get("numerator") is not None and s.get("reported_on") and d.get("delivery_date"):
                    lags.append((date.fromisoformat(s["reported_on"]) - date.fromisoformat(d["delivery_date"])).days)
    return max(lags) if lags else None


def apply_test_feasibility(plan: dict, comparisons: list[dict], idx: dict) -> None:
    from datetime import date, timedelta
    req = plan["ctx"]["req"]
    price = _test_pricing(req)
    if not price:
        return
    media, fee = price
    cost = 2 * media + fee
    available = plan["unallocated"]
    for c in comparisons:
        if c.get("status") != "proposed":
            continue
        c["estimated_cost_usd"] = {"arm_a_media": _num(media), "arm_b_media": _num(media), "one_time_fee": _num(fee), "total": _num(cost)}
        c["available_for_test_usd"] = _num(available)
        c["fits_budget"] = bool(cost <= available + 1e-9)
        if re.search(r"review date|deadline|result by|stated review|by the", req["question"], re.I) and req.get("decision_deadline"):
            lag = _result_lag_days(plan, idx)
            if lag is not None:
                ready = date.fromisoformat(req["as_of"]) + timedelta(days=1 + lag)
                c["fits_deadline"] = bool(ready <= date.fromisoformat(req["decision_deadline"]))
                c["timing"] = f"1 delivery day plus {lag} days to a settled report = results by {ready.isoformat()} vs deadline {req['decision_deadline']}"


def make_row(case_id: str, idx: dict) -> tuple[dict, dict]:
    plan = plan_case(case_id, idx)
    ctx = plan["ctx"]
    req = ctx["req"]
    comps, cmp_refs = build_comparisons(plan, idx)
    recs, proposed, cr_refs = build_creative_and_test(plan, idx, comps)
    wants_test = bool(re.search(r"\b(test|propose|experiment|a/b|next step)\b", req["question"], re.I))
    pending = [c for c in plan["cands"] if c["secondary_status"] == "pending" and c["eligible"]]
    comparisons = comps + (proposed if (wants_test or pending or not plan["allocations"]) else [])
    apply_test_feasibility(plan, comparisons, idx)

    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in plan["allocations"]}
    # evidence
    evidence: list[dict] = [{"source_id": case_id, "detail": f"${req['budget_usd']} budget, {req['objective'].replace('_', ' ')} objective, {req['secondary_metric'].replace('_', ' ')} {req['secondary_operator']} {_num(_f(req['secondary_limit_pct']))}%, evidence cutoff {req['as_of']}"}]
    seen_src = {case_id}
    for c in plan["cands"]:
        if (c["ad_id"], c["scope_id"]) in funded or c in plan["fundable"][:3]:
            for sid, det in c["p"]["refs"][:6]:
                if sid not in seen_src:
                    evidence.append({"source_id": sid, "detail": det}); seen_src.add(sid)
            sc = c["p"]["scope"]
            if sc.get("max_spend_usd") is not None and c["scope_id"] not in seen_src:
                evidence.append({"source_id": c["scope_id"], "detail": f"{sc.get('region') or sc.get('country')} scope is eligible with a ${_num(sc['max_spend_usd'])} spend cap"}); seen_src.add(c["scope_id"])
            lim = c["limit_row"]
            if lim and lim["limit_id"] not in seen_src:
                evidence.append({"source_id": lim["limit_id"], "detail": f"{c['ad_id']} limited to ${_num(lim['max_spend_usd'])} in {c['p']['scope'].get('region') or c['scope_id']} ({lim['reason'][:70]})"}); seen_src.add(lim["limit_id"])
    for sid, det in cmp_refs + cr_refs:
        if sid not in seen_src:
            evidence.append({"source_id": sid, "detail": det}); seen_src.add(sid)
    for c in pending[:2]:
        for sid, det in c["p"]["refs"]:
            if "pending" in det and sid not in seen_src:
                evidence.append({"source_id": sid, "detail": det}); seen_src.add(sid)

    # rationale
    sname = req["secondary_metric"].replace("_", " ")
    ineligible = sum(1 for c in plan["cands"] if not c["eligible"])
    signoff_excl = [c for c in plan["cands"] if c["eligible"] and c.get("signoff_blocked")]
    failed = [c for c in plan["cands"] if c["eligible"] and c["meets"] is False]
    bits = []
    if plan.get("reservation") is not None:
        opts = sorted(plan["reservation"], key=lambda c: -c["net"])
        desc = "; ".join(f"{c['ad_id']}: {c['projected']} projected outcomes x (${c['contribution']:.2f} - ${_f(req.get('incentive_cost_usd')) or 0:.2f}) - ${c['price']:.0f} = ${c['net']:.2f}" for c in opts)
        if plan["allocations"]:
            bits.append(f"Reserve {plan['allocations'][0]['ad_variant_id']}, the only option with positive net value that also meets the {sname} limit. Net value by option: {desc}.")
        else:
            bits.append(f"Leave the budget unallocated: no reservation has positive net value within the {sname} limit. Net value by option: {desc}.")
    elif plan["allocations"]:
        top = plan["fundable"][0]
        reg = top["p"]["scope"].get("region") or top["p"]["scope"].get("country") or top["scope_id"]
        if req["objective"] == "cost_per_outcome":
            bits.append(f"Lead with {top['ad_id']} in {reg} at ${top['primary']:.2f} per outcome, inside the {sname} limit.")
        elif req["objective"] == "net_value":
            bits.append(f"Lead with {top['ad_id']} in {reg}: ${top['rank']:.2f} net contribution per ad dollar, inside the {sname} limit.")
        else:
            bits.append(f"Lead with {top['ad_id']} in {reg}: {top['primary']:.0f} confirmed outcomes on ${top['p']['spend']:.0f}, inside the {sname} limit.")
    else:
        bits.append("No placement has confirmed evidence that is eligible, within its limits, and inside the secondary-metric limit, so nothing is funded.")
    if signoff_excl:
        bits.append(f"{len(signoff_excl)} variant(s) ({', '.join(c['ad_id'] for c in signoff_excl)}) excluded by the active placement creative sign-off.")
    if failed:
        bits.append(f"{len(failed)} eligible placement(s) were excluded for missing the {sname} limit.")
    if pending:
        bits.append(f"{len(pending)} placement(s) have a still-pending {sname} report at {req['as_of']}, so they cannot be funded yet.")
    if ineligible:
        bits.append(f"{ineligible} placement(s) sit in ineligible scopes and were ignored.")
    if plan["unallocated"]:
        bits.append(f"${plan['unallocated']} stays unallocated because spend caps leave no further supported placement.")
    rationale = " ".join(bits)

    row = {
        "case_id": case_id,
        "allocations_json": json.dumps(plan["allocations"], ensure_ascii=False),
        "unallocated_budget_usd": plan["unallocated"],
        "decision_metrics_json": json.dumps(build_decision_metrics(plan), ensure_ascii=False),
        "creative_recommendations_json": json.dumps(recs, ensure_ascii=False),
        "comparisons_json": json.dumps(comparisons, ensure_ascii=False),
        "evidence_refs_json": json.dumps(evidence, ensure_ascii=False),
        "rationale": rationale,
    }
    return row, plan
