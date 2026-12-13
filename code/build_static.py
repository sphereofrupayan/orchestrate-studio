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

    print(f"Built static Netlify bundle in {PUBLIC_DIR} ({len(campaigns)} campaigns, {len(ads)} ads, 500 plans)")


if __name__ == "__main__":
    main()
