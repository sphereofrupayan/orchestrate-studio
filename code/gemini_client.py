"""
Gemini VLM & LLM client for HackerRank Orchestrate.

Provides:
  1. Multimodal VLM creative inspection over local dataset/media/*.jpg assets
     (cached by ad_id in code/evaluation/vlm_creative_cache.json).
  2. Batched structured-JSON LLM synthesis for case rationales and creative
     recommendations, grounded in retrieved evidence and VLM visual tags.
  3. Exact token-usage accounting (input, output, total tokens, model calls)
     for evaluation/usage_report.md.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

CODE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CODE_DIR.parent
load_dotenv(REPO_ROOT / ".env")

DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
VLM_CACHE_PATH = CODE_DIR / "evaluation" / "vlm_creative_cache.json"


def _api_key() -> str:
    return os.environ.get("HACKERRANK_GEMINI_API_KEY", "").strip()


def call_gemini(parts: list[dict[str, Any]], *, model: str = DEFAULT_MODEL, json_mode: bool = True, max_tokens: int = 1200, temperature: float = 0.2, timeout: int = 30) -> tuple[str, dict[str, int]]:
    key = _api_key()
    if not key:
        raise RuntimeError("HACKERRANK_GEMINI_API_KEY not configured in .env")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    gen_cfg: dict[str, Any] = {"temperature": temperature, "maxOutputTokens": max_tokens}
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"
    payload = {"contents": [{"role": "user", "parts": parts}], "generationConfig": gen_cfg}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "")
        .strip()
    )
    meta = data.get("usageMetadata") or {}
    usage = {
        "model": model,
        "calls": 1,
        "input_tokens": int(meta.get("promptTokenCount") or 0),
        "output_tokens": int(meta.get("candidatesTokenCount") or 0),
        "total_tokens": int(meta.get("totalTokenCount") or 0),
    }
    return text, usage


def inspect_local_creatives(ads: list[dict[str, Any]], media_dir: Path, max_workers: int = 8) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """Run Gemini Vision (VLM) over local .jpg creatives, caching results by ad_id."""
    cache: dict[str, dict[str, Any]] = {}
    if VLM_CACHE_PATH.exists():
        try:
            cache = json.loads(VLM_CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    usage_tot = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    if not _api_key():
        return cache, usage_tot

    todo: list[tuple[dict[str, Any], Path]] = []
    for ad in ads:
        aid = ad["ad_id"]
        if aid in cache:
            continue
        mpath = (ad.get("media_path") or "").strip().splitlines()[0].strip() if ad.get("media_path") else ""
        if not mpath:
            continue
        rel = mpath[len("media/"):] if mpath.startswith("media/") else mpath.lstrip("/")
        full = media_dir / rel
        if full.exists() and full.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
            todo.append((ad, full))

    if not todo:
        return cache, usage_tot

    def _analyze_one(ad: dict[str, Any], img_path: Path) -> tuple[str, dict[str, Any], dict[str, int]]:
        b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
        prompt = (
            f"Analyze this marketing ad creative for brand '{ad.get('brand', '')}' (ad_id={ad['ad_id']}, CTA='{ad.get('cta') or 'none'}'). "
            f"Ad copy: {(ad.get('ad_copy') or '')[:220]}\n"
            "Return JSON with keys: visual_subject (short phrase), on_screen_text (short string), "
            "element_to_test (short phrase), suggested_change (1 concise actionable sentence)."
        )
        parts = [
            {"text": prompt},
            {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
        ]
        raw, u = call_gemini(parts, json_mode=True, max_tokens=220, temperature=0.1, timeout=25)
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list) and parsed:
                parsed = parsed[0]
            if not isinstance(parsed, dict):
                parsed = {}
        except Exception:
            parsed = {}
        return ad["ad_id"], parsed, u

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_analyze_one, ad, p) for ad, p in todo]
        for fut in as_completed(futs):
            try:
                aid, parsed, u = fut.result()
                if parsed:
                    cache[aid] = parsed
                for k in usage_tot:
                    usage_tot[k] += u.get(k, 0)
            except Exception:
                continue

    VLM_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    VLM_CACHE_PATH.write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")
    return cache, usage_tot


def synthesize_case_batch(batch_items: list[dict[str, Any]]) -> tuple[dict[str, dict[str, str]], dict[str, int]]:
    """Structured-JSON LLM synthesis for a batch of cases (concise evidence-grounded rationale + creative edit)."""
    usage_zero = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    if not _api_key() or not batch_items:
        return {}, usage_zero

    prompt = (
        "You are a senior performance marketing strategist. For each case below, write a crisp, "
        "evidence-grounded 2-3 sentence `rationale` that directly answers the client's question using ONLY "
        "the provided verified allocations, metrics, secondary limit checks, and visual creative notes. "
        "Never contradict the verified allocations or invent numbers.\n"
        "Return a JSON object mapping each `case_id` to `{\"rationale\": \"...\", \"creative_tip\": \"...\"}`.\n\n"
        f"Cases:\n{json.dumps(batch_items, ensure_ascii=False)}"
    )
    try:
        raw, u = call_gemini([{"text": prompt}], json_mode=True, max_tokens=1600, temperature=0.2, timeout=35)
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed, u
    except Exception:
        pass
    return {}, usage_zero
