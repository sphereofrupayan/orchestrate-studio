exports.handler = async (event) => {
  if (event.httpMethod !== "POST") {
    return { statusCode: 405, body: JSON.stringify({ error: "Method not allowed" }) };
  }
  let body = {};
  try {
    body = JSON.parse(event.body || "{}");
  } catch {
    body = {};
  }
  const question = (body.question || "").trim();
  if (!question) {
    return { statusCode: 400, body: JSON.stringify({ error: "Please enter a question." }) };
  }

  const apiKey = process.env.HACKERRANK_GEMINI_API_KEY || "";
  const model = process.env.GEMINI_MODEL || "gemini-flash-lite-latest";

  const fallback =
    "Across 30 client campaigns and 500 scored requests, Orchestrate Studio allocated $63,359.00 of the $70,136.00 budget pool across 497 funded cases (90.3% utilization), achieving 500/500 PASS (100.0%) on independent evaluation and 37/37 exact worked-sample agreement.";

  if (!apiKey) {
    return { statusCode: 200, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer: fallback, model: "static-summary" }) };
  }

  try {
    const prompt = `You are Orchestrate AI, a concise marketing analytics assistant for Orchestrate Studio (500 scored cases, 30 client campaigns, $63,359 allocated of $70,136, 497/500 funded, 500/500 PASS, 37/37 sample match, $1,113,375.40 archive spend, 211,378 outcomes, $5.27 avg cost/result). Answer in 2-3 clear sentences.\n\nUser question: ${question}`;
    const res = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${apiKey}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        contents: [{ role: "user", parts: [{ text: prompt }] }],
        generationConfig: { temperature: 0.25, maxOutputTokens: 320 },
      }),
    });
    if (!res.ok) {
      return { statusCode: 200, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer: fallback, model: "static-fallback" }) };
    }
    const data = await res.json();
    const answer = data?.candidates?.[0]?.content?.parts?.[0]?.text?.trim() || fallback;
    return { statusCode: 200, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer, model }) };
  } catch {
    return { statusCode: 200, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer: fallback, model: "static-fallback" }) };
  }
};
