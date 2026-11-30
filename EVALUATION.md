# Evaluation Approach

## 1. How Would We Know This Is Working?

Because this system produces four distinct outputs—a routing lane, vehicle metadata, damaged panel classifications, and a repair cost range—no single accuracy number is sufficient. Quality is measured across four dimensions:

- **Routing Quality (Primary Business Metric):**
  - **Adjuster Lane Agreement:** How often the recommended lane matches an experienced desk adjuster's routing decision.
  - **Unsafe Fast-Track Rate:** The share of claims routed to `FAST_TRACK` that an expert adjuster would have sent to `DESK_REVIEW` or `PHYSICAL_INSPECTION`. **This is the single metric I would manage the project by**, because an unsafe fast-track results in an unverified payout or a costly mid-repair supplement.
- **Damage Detection Quality:**
  - **Panel Precision & Recall:** Recall measures missed damage (which causes under-estimates and supplements); precision measures hallucinated damage (which inflates reserves).
  - **Repair vs. Replace Agreement:** Accuracy on `repair_refinish` vs. `replace_refinish`, which drives the largest step-change in parts cost.
  - **Left / Right Side Swap Rate:** Tracked as its own metric because single-angle photos frequently invert driver and passenger sides.
- **Vehicle Identification Quality:**
  - **Make, Model & Colour Accuracy** on photos where badges or distinguishing trim are visible.
  - **Abstention Rate (`"Not identified"`):** How reliably the system declines to guess when viewing tight close-ups without badges, routing those claims safely to `DESK_REVIEW`.
- **Operational & Consistency Metrics:**
  - **End-to-end latency**, **measured token cost per photo** (logged per call in `data/audit/assessments.jsonl`), **retake rate** (`RETAKE_PHOTO` share), and **run-to-run consistency** (measured live in the UI's `Evaluation` tab via 3-call repeatability checks).

`eval/run_eval.py` runs the same pipeline over a labelled set of photos and computes these metrics, while the `Evaluation` tab runs live consistency and telemetry checks without requiring pre-labelled ground truth.

---

## 2. Where Does It Fail? (Ordered by Customer Impact)

1. **Hidden Sub-Surface Damage (Highest Risk):** An intact-looking plastic bumper cover can conceal a bent reinforcement bar, crushed energy absorber, or displaced ADAS radar bracket. No single exterior photo can see behind a panel, so the mitigation is conservative routing (`PHYSICAL_INSPECTION`), suppressing the upper bound when risk flags fire, and explicitly listing exclusions on screen—not pretending a better 2D model solves physics.
2. **Capture & Lighting Failures:** Night photos, rain glare, motion blur, extreme close-ups that crop out vehicle badges, or wide shots too far to resolve surface scratches.
3. **Left / Right or Adjacent Panel Confusion:** Misattributing damage to the wrong side or adjacent panel prices the wrong OEM part.
4. **Confident Misidentification of Uncommon Trims:** Mistaking a base trim for a performance/luxury trim (or vice versa) changes OEM parts pricing, and make sets the parts tier in this prototype.
5. **Non-Genuine or Mismatched Photos:** Pre-existing damage from an earlier incident, photos of a different vehicle, or edited/synthetic images. The prototype validates URL safety (SSRF protection) and hashes files, but does not perform fraud forensics or VIN-to-policy matching.
6. **Provider or Model Drift:** Hosted models can change behavior after provider updates. Logging the model, any repair model, `prompt_version` and `rate_card_version` with every assessment keeps every historical decision auditable, and the test set is re-run before any change.

---

## 3. What Would We Need from the Customer to Evaluate Properly?

- **Historical Settled Claims (200 to start Phase 0, a few thousand before Phase 1):** First-Notice-of-Loss (FNOL) photos paired with the adjuster's initial estimate, final closed repair invoice, and supplement history—stratified across minor scuffs, multi-panel collisions, total losses, older vehicles, and poor lighting/weather.
- **Current Operational Baselines:** Current cycle time by lane, baseline supplement rate, and **inter-adjuster disagreement rate** (how often two experienced appraisers disagree on the same photo, which sets the realistic ceiling for model agreement).
- **Adjuster SME Access:** 2–3 senior appraisers for a few hours per week during Phase 0 to adjudicate edge cases and define acceptable error tolerances.
- **Carrier Rate Tables & Estimating Platform Rules:** Regional labor rates (body, paint, mechanical, frame) and integration access to CCC ONE, Mitchell, or Audatex.
- **Business Risk Tolerance:** A concrete dollar cost assigned by the Claims business owner to an unsafe fast-track vs. a manual desk review, which mathematically determines `FAST_TRACK_MAX_USD`.

---

## 4. The Repair Cost Estimate Specifically

**How we establish whether an estimate is "good enough":**
- **As a triage signal:** It only needs to place the claim on the right side of the fast-track threshold (`FAST_TRACK_MAX_USD`), measured by the **Unsafe Fast-Track Rate**.
- **As a reserve or customer-facing figure:** The bar is the carrier's existing human baseline—specifically, the historical gap between a desk adjuster's *first look* estimate and the final closed shop invoice. If the AI's first-look estimate matches or beats human first-look accuracy in seconds, it is useful; if it misses by more, it is not.
- **Metrics reported:** **Median Absolute Percentage Error** (preferred over mean so a few severe outliers do not skew the metric), **directional bias** (under-estimates are penalized more heavily because they trigger mid-repair supplements), and **range coverage** (how often the final invoice lands inside the stated scenario range).

**What happens when the estimate is wrong?**
In this architecture, a wrong estimate does **not** trigger an automated payment—it routes the claim into a lane where a human adjuster confirms or corrects it via *"Something is wrong"*. Thus, the immediate cost of an estimate error is a **re-route**, and every adjuster correction is written to `data/audit/feedback.jsonl` to build the Phase 0 calibration dataset. Automated payouts should remain disabled until the unsafe fast-track rate and range coverage are measured on the carrier's own settled claims and signed off by risk and claims leadership.
