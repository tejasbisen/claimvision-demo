# ClaimVision AI

A working prototype for a large auto insurer. Submit one photo of a damaged vehicle, by upload or
public link, and get back:

1. **A recommended claims lane, with the rules that fired:** Fast-Track Candidate, Desk Adjuster
   Review, Send to Physical Inspection, or Ask for a New Photo.
2. **The vehicle:** make, model and colour, with what in the photo supports it, or "Not identified"
   when no badge or trim is visible.
3. **The damage:** each damaged panel, severity, repair or replace, and how sure the model says it is.
4. **A line-item repair estimate** priced from `data/rate_card.json`, with a scenario range and no
   upper bound when hidden damage is possible.

No part of the system authorises a payment. An adjuster confirms every decision, and every
correction is saved as a labelled example.

## High-level architecture

![ClaimVision AI high-level architecture](docs/architecture.png)

The adjuster submits a photo through the React web app. The FastAPI backend validates it, asks the
vision model (Qwen3.8-27B on Groq) to describe the damage as JSON, prices the repair from the rate
card, routes the claim and writes the decision to the audit log. If the vision model's answer is
malformed, the text-only gpt-oss models repair it from that answer alone; they never see the photo.
The AI only recommends: an adjuster confirms every decision and no payment is automated.

## Run it

### Create the .env file

Go to the unzipped folder and create `.env`, replacing `<Key from GROQ>` with your Groq API key:

```bash
cd <to the unzipped folder>

cat << 'EOF' > .env
GROQ_API_KEY=<Key from GROQ>
GROQ_VISION_MODEL=qwen/qwen3.8-27b
GROQ_FALLBACK_VISION_MODEL=qwen/qwen2.5-vl-32b-instruct
EOF
```

`GROQ_FALLBACK_VISION_MODEL` is not read by this version. Qwen3.8-27B is the only approved model that
accepts images, so there is no backup vision model; the text-only repair backups are set with
`REPAIR_MODELS` and default to `openai/gpt-oss-120b,openai/gpt-oss-20b`. Add `DEMO_CONTROLS=true` to
show the "Simulate model outage" switch. `.env.example` lists every other setting.

### Locally (best for the live walkthrough)

Requires Python 3.11+ and Node.js 18+.

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Or run `npm run build` once inside `frontend/`, and `uvicorn` serves the
UI and the API together on http://localhost:8000.

### With Docker or Podman

Create `.env` as above, then:

```bash
docker compose up --build   # or: podman-compose up --build
```

Open http://localhost:3000.

### Tests (no API key or network needed)

```bash
pytest -q
```

## Models

All three are on the approved list and served by Groq. Only one of them can see images.

| Model | Role | Why |
| --- | --- | --- |
| `qwen/qwen3.8-27b` | Reads every photo | The only approved model that accepts images |
| `openai/gpt-oss-120b` | Backup: repairs a malformed answer into the schema | Text only. Never sees the photo, and is told to add no facts |
| `openai/gpt-oss-20b` | Second backup for the same repair step | Used if 120b is unavailable |

What happens when something goes wrong:

| Failure | What the system does |
| --- | --- |
| Qwen's answer is malformed or cut off | One retry on Qwen, then gpt-oss repairs Qwen's own text. The screen and audit record say a repair happened |
| Qwen is unreachable or times out | No approved model can read the photo instead. A photo seen before gets its stored result with a banner; a new photo gets a clear error |
| The photo is not a vehicle, too dark or too small | Ask for a New Photo. No estimate |

Qwen runs in instruct mode by default (`VISION_REASONING_EFFORT=none`, reasoning hidden, 4,096 output
tokens). That is faster, cheaper and less likely to run out of tokens mid-answer. Set it to `low` if
damage calls look weak.

## How data flows

```
 photo (upload or link)
      |
 1. INTAKE        app/images.py, app/fetch.py
      size and type limits; links checked against internal addresses at every redirect;
      phone rotation applied; too-dark and too-small checks; SHA-256 fingerprint
      |
 2. DESCRIBE      app/vision.py, app/prompt.py, app/schemas.py
      one Qwen call returns structured JSON: vehicle, damaged panels, severity,
      repair or replace, risk flags, what it could not assess. Never a price.
      Validated with no default values; retry, then gpt-oss repair, then an error.
      |
 3. PRICE         app/pricing.py, data/rate_card.json
      plain code: parts by make tier, body hours, paint hours. Same description in,
      same dollars out. Scenario range from one step less and one step more invasive.
      |
 4. ROUTE         app/triage.py
      most cautious first: retake -> physical inspection -> desk review -> fast track.
      Every decision lists the rules that fired.
      |
 5. RECORD        app/store.py -> data/audit/*.jsonl
      request id, image fingerprint (no image), models used, prompt and rate-card
      versions, latency, tokens, full output. Adjuster decisions alongside.
```

`app/presenter.py` shapes results for the React UI in `frontend/`. `app/summary.py` feeds the
Evaluation tab. `eval/run_eval.py` runs the same pipeline over a labelled set.

## Why these choices

| Choice | Why | Cost |
| --- | --- | --- |
| Model describes, code prices | A model asked for a dollar figure gives one with no traceable basis, and may give a different one next time. Splitting the two makes every estimate reproducible and lets the carrier's estimating platform replace the placeholder rate card behind `PricingProvider` | The estimate is only as good as the rate card, and this one is illustrative |
| Routing is the headline output | It is the decision a claims operation can act on from one photo. A wrong lane costs a re-route; a wrong payment costs money | More output than the brief asked for |
| "Unknown" allowed everywhere | The schema has no default values. A missing confidence, box or make stays missing and sends the claim to a person | More claims go to review than a system that guesses. Intended at this stage |
| Open-weights vision model | Works on day one with no training data, and can later run inside the carrier's environment | Weaker at locating damage than a purpose-trained detector. Boxes are indicative |
| Plain async HTTP to an OpenAI-compatible API | The server never blocks while waiting; consistency runs go in parallel; the host is a config value | No vendor SDK conveniences |
| JSONL audit log | A real audit trail and feedback loop with zero infrastructure | Single machine only |

## Demo controls

Set `DEMO_CONTROLS=true` to show a "Simulate model outage" switch. With it on, the server skips the
model call, so you can show the stored-result fallback on a photo assessed earlier. It is off by
default and ignored by the API when off.

## Evaluation

See [EVALUATION.md](EVALUATION.md). In the app, the Evaluation tab runs the same photo three times in
parallel and reports whether the answers match. It needs no labels. It also shows assessments, adjuster
decisions and measured token spend at Groq list prices. `eval/run_eval.py` scores a labelled set, and
its latest report fills in the labelled-set panel.

## Known limits

- The rate card values are placeholders. No number on screen is a real repair cost.
- One photo, one angle: no hidden damage, VIN, mileage or prior damage.
- Left and right are easy to swap from one photo; the evaluation reports it separately.
- Confidence labels are the model's own opinion and are not calibrated against outcomes.
- Photo metadata signals are informational, not a fraud control.
- The link checker resolves the hostname before the HTTP client does; a hostile DNS server could
  answer differently the second time. Production fix: an egress proxy.
- Qwen on Groq is a preview model and accepts up to 3 images per request.

## What I would do next

1. **Phase 0 backtest:** 200 settled claims labelled with the customer, sliced by vehicle age, lighting
   and damage type. Nothing else should be decided first.
2. **Guided multi-angle capture** with a retake prompt at the moment of capture.
3. **The carrier's estimating platform** behind `PricingProvider`, with VIN decode and regional labour rates.
4. **Model comparison on the labelled set,** including a purpose-trained detector for localisation.
5. **Calibrate the range and the fast-track limit** from settled claims instead of round numbers.
6. **Production plumbing:** queue-based processing, object storage with retention, SSO, monitoring
   for drift in lane mix and adjuster agreement.

## Layout

```
app/        config, schemas, prompt, vision, pricing, triage, images, fetch, store, pipeline,
            presenter, summary, evalmetrics, main
frontend/   React + Vite + Tailwind UI (Assess and Evaluation tabs), nginx config
docs/       architecture.png (high-level architecture diagram)
data/       rate_card.json; data/audit/ is written at run time
eval/       run_eval.py, golden_set.example.jsonl (format only), reports/
tests/      pytest suite
Dockerfile, frontend/Dockerfile, docker-compose.yml, .env.example
```
