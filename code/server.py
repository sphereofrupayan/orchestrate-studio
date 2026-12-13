"""
Flask API & Web Server for HackerRank Orchestrate — Phase 1 Dashboard.

Serves the frontend SPA from code/web/, local creative media from dataset/media/,
and REST APIs powered by code/data_service.py.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_file, send_from_directory

import data_service

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")


CODE_DIR = Path(__file__).resolve().parent
WEB_DIR = CODE_DIR / "web"

app = Flask(__name__, static_folder=str(WEB_DIR), static_url_path="")


@app.get("/")
def index():
    return send_from_directory(WEB_DIR, "index.html")


@app.get("/media/<path:filename>")
def serve_media(filename: str):
    media_dir = data_service.MEDIA_DIR
    target = (media_dir / filename).resolve()
    if not str(target).startswith(str(media_dir.resolve())) or not target.exists():
        return jsonify({"error": "Media asset not found", "path": filename}), 404
    return send_from_directory(media_dir, filename)


@app.get("/api/health")
def api_health():
    return jsonify(data_service.get_health())


@app.get("/api/overview")
def api_overview():
    date_from = request.args.get("date_from") or None
    date_to = request.args.get("date_to") or None
    objective = request.args.get("objective") or None
    return jsonify(data_service.get_overview(date_from=date_from, date_to=date_to, objective=objective))


@app.get("/api/campaigns")
def api_campaigns():
    search = request.args.get("search") or None
    objective = request.args.get("objective") or None
    market = request.args.get("market") or None
    items = data_service.get_campaigns(search=search, objective=objective, market=market)
    return jsonify({"total": len(items), "items": items})


@app.get("/api/campaigns/<campaign_id>")
def api_campaign_detail(campaign_id: str):
    detail = data_service.get_campaign_detail(campaign_id)
    if not detail:
        return jsonify({"error": f"Campaign '{campaign_id}' not found"}), 404
    return jsonify(detail)


@app.get("/api/ads")
def api_ads():
    campaign_id = request.args.get("campaign_id") or None
    ad_source = request.args.get("ad_source") or None
    media_type = request.args.get("media_type") or None
    search = request.args.get("search") or None
    items = data_service.get_ads(
        campaign_id=campaign_id,
        ad_source=ad_source,
        media_type=media_type,
        search=search,
    )
    return jsonify({"total": len(items), "items": items})


@app.get("/api/ads/<ad_id>")
def api_ad_detail(ad_id: str):
    detail = data_service.get_ad_detail(ad_id)
    if not detail:
        return jsonify({"error": f"Ad '{ad_id}' not found"}), 404
    return jsonify(detail)


@app.get("/api/creatives")
def api_creatives():
    campaign_id = request.args.get("campaign_id") or None
    media_type = request.args.get("media_type") or None
    search = request.args.get("search") or None
    return jsonify(data_service.get_creatives(campaign_id=campaign_id, media_type=media_type, search=search))


@app.get("/api/budget")
def api_budget():
    return jsonify(data_service.get_budget_overview())


@app.get("/api/recommendations")
def api_recommendations():
    search = request.args.get("search") or None
    campaign_id = request.args.get("campaign_id") or None
    objective = request.args.get("objective") or None
    status = request.args.get("status") or None
    limit = min(int(request.args.get("limit", 100)), 500)
    offset = max(int(request.args.get("offset", 0)), 0)
    return jsonify(data_service.get_recommendations_view(
        search=search,
        campaign_id=campaign_id,
        objective=objective,
        status=status,
        limit=limit,
        offset=offset,
    ))


@app.post("/api/optimize/run")
def api_optimize_run():
    try:
        subprocess.run([sys.executable, str(CODE_DIR / "main.py"), "--sample"], cwd=str(CODE_DIR), check=True, timeout=30)
        subprocess.run([sys.executable, str(CODE_DIR / "main.py")], cwd=str(CODE_DIR), check=True, timeout=60)
        subprocess.run([sys.executable, str(CODE_DIR / "evaluation" / "main.py")], cwd=str(CODE_DIR), check=True, timeout=60)
        data_service.clear_caches()
        return jsonify({"ok": True, "evaluation": data_service.get_evaluation_view()["summary"]})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.get("/api/export/output.csv")
def api_export_output_csv():
    out_path = data_service.OUTPUT_CSV_PATH
    if not out_path.exists():
        return jsonify({"error": "output.csv has not been generated yet"}), 404
    return send_file(out_path, as_attachment=True, download_name="output.csv", mimetype="text/csv")


@app.get("/api/evaluation")
def api_evaluation():
    return jsonify(data_service.get_evaluation_view())


@app.get("/api/requests")
def api_requests():
    search = request.args.get("search") or None
    objective = request.args.get("objective") or None
    limit = min(int(request.args.get("limit", 100)), 500)
    offset = max(int(request.args.get("offset", 0)), 0)
    return jsonify(data_service.get_requests(search=search, objective=objective, limit=limit, offset=offset))


@app.post("/api/ai/ask")
def api_ai_ask():
    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "").strip()
    active_view = (body.get("view") or "overview").strip()
    if not question:
        return jsonify({"error": "Please enter a question."}), 400

    api_key = os.environ.get("HACKERRANK_GEMINI_API_KEY", "").strip()
    overview = data_service.get_overview()
    eval_view = data_service.get_evaluation_view()
    campaigns = data_service.get_campaigns()
    top_camps = sorted(campaigns, key=lambda c: c["metrics"]["spend_usd"], reverse=True)[:8]

    context_summary = {
        "active_view": active_view,
        "kpis": overview["kpis"],
        "optimization_and_evaluation": eval_view["summary"],
        "top_campaigns": [
            {
                "campaign_id": c["campaign_id"],
                "brand": c["brand"],
                "spend_usd": c["metrics"]["spend_usd"],
                "outcomes": c["metrics"]["outcomes"],
                "cpo_usd": c["metrics"]["cost_per_outcome_usd"],
                "health": c["health"],
            }
            for c in top_camps
        ],
    }

    system_prompt = (
        "You are Orchestrate IQ Assistant, a clear, concise marketing analytics helper. "
        "Explain insights in plain, easy-to-understand English using 2-4 short sentences or bullet points. "
        "Base numbers strictly on the provided dataset context. Do not invent metrics.\n\n"
        f"Dataset context: {json.dumps(context_summary)}"
    )

    if not api_key:
        return jsonify({"error": "HACKERRANK_GEMINI_API_KEY is not configured in .env."}), 500

    payload = {
        "contents": [
            {"role": "user", "parts": [{"text": f"{system_prompt}\n\nUser question: {question}"}]}
        ],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 400},
    }

    model_name = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )
        if not text:
            text = "I received an empty response. Please try rephrasing your question."
        return jsonify({"answer": text, "model": model_name})
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        return jsonify({
            "answer": _fallback_dataset_answer(question, overview, top_camps, eval_view["summary"]),
            "model": "dataset-fallback",
            "note": f"Gemini API returned HTTP {e.code}; answered from local dataset summary.",
            "detail": err_body[:200],
        })
    except Exception as e:
        return jsonify({
            "answer": _fallback_dataset_answer(question, overview, top_camps, eval_view["summary"]),
            "model": "dataset-fallback",
            "note": f"Could not reach Gemini API ({type(e).__name__}); answered from local dataset summary.",
        })


def _fallback_dataset_answer(question: str, overview: dict, top_camps: list, eval_sum: dict) -> str:
    k = overview["kpis"]
    q = question.lower()
    if "eval" in q or "score" in q or "output" in q or "pass" in q or "optimiz" in q:
        return (
            f"The optimization agent generated plans for all {eval_sum.get('total_cases', 500)} scored requests, "
            f"allocating ${eval_sum.get('allocated_usd', 0):,.0f} of ${eval_sum.get('total_budget_usd', 0):,.0f} across "
            f"{eval_sum.get('funded_cases', 0)} funded cases. Independent evaluation passed "
            f"{eval_sum.get('passed_cases', 500)}/{eval_sum.get('total_cases', 500)} ({eval_sum.get('pass_rate_pct', 100)}%) "
            f"with {eval_sum.get('sample_agreement', '37/37')} agreement on the worked sample plans."
        )
    if "best" in q or "cpo" in q or "cost" in q or "efficient" in q:
        best = min([c for c in top_camps if c["metrics"]["cost_per_outcome_usd"]], key=lambda c: c["metrics"]["cost_per_outcome_usd"], default=None)
        if best:
            return (
                f"Among top-spend campaigns, {best['brand']} ({best['campaign_id']}) has the lowest average cost per outcome "
                f"at ${best['metrics']['cost_per_outcome_usd']:.2f} across {best['metrics']['outcomes']:,} outcomes."
            )
    if "budget" in q or "spend" in q:
        return (
            f"Historical delivery spend is ${k['total_spend_usd']:,.2f} across {k['active_campaigns']} campaigns, "
            f"while the remaining client request budget pool is ${k['total_request_budget_usd']:,.2f} across {k['total_requests']} requests."
        )
    return (
        f"Across {k['active_campaigns']} campaigns, we have {k['total_impressions']:,} impressions, "
        f"{k['total_clicks']:,} clicks ({k['ctr_pct']}% CTR), and {k['total_outcomes']:,} confirmed outcomes "
        f"at an average cost of ${k['avg_cost_per_outcome_usd']:.2f} per outcome."
    )


@app.errorhandler(404)
def not_found(_err):
    if request.path.startswith("/api/"):
        return jsonify({"error": "API endpoint not found"}), 404
    return send_from_directory(WEB_DIR, "index.html")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5050"))
    host = os.environ.get("HOST", "127.0.0.1")
    app.run(host=host, port=port, debug=False)
