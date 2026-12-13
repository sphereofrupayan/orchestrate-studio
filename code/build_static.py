"""
Build static Netlify deployment bundle in ./public/ from the live dataset & output.csv.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))

import data_service as ds

PUBLIC_DIR = REPO_ROOT / "public"
API_DATA_DIR = PUBLIC_DIR / "api-data"


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    if PUBLIC_DIR.exists():
        shutil.rmtree(PUBLIC_DIR)
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Copy frontend web assets
    for fname in ("index.html", "styles.css", "app.js"):
        shutil.copy2(CODE_DIR / "web" / fname, PUBLIC_DIR / fname)

    # 2. Copy media assets & output.csv for direct download
    if ds.MEDIA_DIR.exists():
        shutil.copytree(ds.MEDIA_DIR, PUBLIC_DIR / "media")
    if ds.OUTPUT_CSV_PATH.exists():
        shutil.copy2(ds.OUTPUT_CSV_PATH, PUBLIC_DIR / "output.csv")

    # 3. Pre-generate all API JSON snapshots
    write_json(API_DATA_DIR / "health.json", ds.get_health())
    write_json(API_DATA_DIR / "overview.json", ds.get_overview())

    campaigns = ds.get_campaigns()
    write_json(API_DATA_DIR / "campaigns.json", {"total": len(campaigns), "items": campaigns})
    for c in campaigns:
        cid = c["campaign_id"]
        write_json(API_DATA_DIR / "campaigns" / f"{cid}.json", ds.get_campaign_detail(cid))

    ads = ds.get_ads()
    write_json(API_DATA_DIR / "ads.json", {"total": len(ads), "items": ads})
    for a in ads:
        aid = a["ad_id"]
        write_json(API_DATA_DIR / "ads" / f"{aid}.json", ds.get_ad_detail(aid))

    write_json(API_DATA_DIR / "creatives.json", ds.get_creatives())
    write_json(API_DATA_DIR / "budget.json", ds.get_budget_overview())
    write_json(API_DATA_DIR / "recommendations.json", ds.get_recommendations_view(limit=500))
    write_json(API_DATA_DIR / "evaluation.json", ds.get_evaluation_view())

    # 4. Compact delivery records for real-time client-side filtering on Netlify
    idx = ds.load_dataset_index()
    compact_delivs = []
    for d in idx["deliveries"]:
        sc = idx["scopes_by_id"].get(d["scope_id"], {})
        req = idx["requests_by_case"].get(sc.get("case_id", ""), {})
        ad = idx["ads_by_id"].get(d["ad_id"], {})
        outs = 0
        f_orders = 0
        for o in idx["outcomes_by_delivery"].get(d["delivery_id"], []):
            if o.get("stage") == "outcome":
                cnt = ds._safe_int(o.get("count"), 0) or 0
                outs += cnt
                ev_low = (o.get("event") or "").lower()
                if "order" in ev_low or "fulfilled" in ev_low:
                    f_orders += cnt
        region = sc.get("region") or ""
        country = sc.get("country") or ""
        mkt = region or country or "Unknown"
        mkt_lbl = f"{region} ({country})" if (region and country) else (region or country or "—")
        compact_delivs.append({
            "id": d["delivery_id"],
            "d": d.get("delivery_date") or "",
            "s": round(ds._safe_float(d.get("spend_usd"), 0.0) or 0.0, 2),
            "i": ds._safe_int(d.get("impressions"), 0) or 0,
            "c": ds._safe_int(d.get("clicks"), 0) or 0,
            "o": outs,
            "fo": f_orders,
            "m": mkt,
            "ml": mkt_lbl,
            "cid": ad.get("campaign_id") or req.get("campaign_id") or "",
            "aid": d["ad_id"],
            "b": ad.get("brand") or "Unknown",
            "obj": req.get("objective") or "",
        })
    write_json(API_DATA_DIR / "deliveries.json", compact_delivs)

    print(f"Built static Netlify bundle in {PUBLIC_DIR} ({len(campaigns)} campaigns, {len(ads)} ads, 500 plans, {len(compact_delivs)} deliveries)")


if __name__ == "__main__":
    main()
