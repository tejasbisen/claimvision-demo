import React, { useState, useRef, useEffect } from "react";
import {
  Upload, Link as LinkIcon, ShieldAlert, CheckCircle2, Car,
  Wrench, DollarSign, AlertTriangle, HelpCircle, ChevronDown,
  ChevronUp, ClipboardCheck, Activity, Database, Lock, RefreshCw, Info
} from "lucide-react";

const API_BASE = import.meta.env.VITE_API_URL || "";

const LANE_STYLES = {
  FAST_TRACK: {
    badge: "bg-emerald-950 text-emerald-300 border-emerald-700",
    card: "border-emerald-800/80 bg-emerald-950/25",
  },
  PHYSICAL_INSPECTION: {
    badge: "bg-rose-950 text-rose-300 border-rose-700",
    card: "border-rose-800/80 bg-rose-950/25",
  },
  DESK_REVIEW: {
    badge: "bg-amber-950 text-amber-300 border-amber-700",
    card: "border-amber-800/80 bg-amber-950/25",
  },
  RETAKE_PHOTO: {
    badge: "bg-slate-800 text-slate-200 border-slate-600",
    card: "border-slate-700 bg-slate-900/90",
  },
};

export default function App() {
  const [activeTab, setActiveTab] = useState("assess"); // "assess" | "evaluation"
  const [imagePreview, setImagePreview] = useState(null);
  const [currentFile, setCurrentFile] = useState(null);
  const [urlInput, setUrlInput] = useState("");
  const [lastSubmittedUrl, setLastSubmittedUrl] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [showBoxes, setShowBoxes] = useState(true);
  const [showHowBuilt, setShowHowBuilt] = useState(false);
  const [simulateOutage, setSimulateOutage] = useState(false);
  const [health, setHealth] = useState(null);

  // Adjuster decision state
  const [decisionMode, setDecisionMode] = useState(null); // null | "confirmed" | "wrong"
  const [correctedLane, setCorrectedLane] = useState("DESK_REVIEW");
  const [adjusterEstimate, setAdjusterEstimate] = useState("");
  const [adjusterNote, setAdjusterNote] = useState("");
  const [feedbackSaved, setFeedbackSaved] = useState(false);

  // Evaluation tab state
  const [evalSummary, setEvalSummary] = useState(null);
  const [consistencyLoading, setConsistencyLoading] = useState(false);
  const [consistencyResult, setConsistencyResult] = useState(null);

  const fileInputRef = useRef(null);

  const fetchEvalSummary = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/evaluation/summary`);
      if (res.ok) {
        setEvalSummary(await res.json());
      }
    } catch (_) {}
  };

  useEffect(() => {
    fetchEvalSummary();
  }, [activeTab, result, feedbackSaved]);

  useEffect(() => {
    fetch(`${API_BASE}/api/health`)
      .then((r) => (r.ok ? r.json() : null))
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  const visionModel = health?.vision_model || "qwen/qwen3.8-27b";
  const confText = (level) => (level ? `${level} confidence` : "confidence not given");
  const confClass = (level) =>
    level === "high" ? "text-emerald-300" : level === "medium" ? "text-blue-300" : "text-amber-300";
  const pct = (v) => (v === null || v === undefined ? "Pending Phase 0" : `${Math.round(v * 100)}%`);

  const handleFileUpload = (e) => {
    const file = e.target.files?.[0];
    e.target.value = ""; // so choosing the same photo again re-runs the assessment
    if (!file) return;
    setCurrentFile(file);
    setLastSubmittedUrl("");
    setUrlInput("");
    setImagePreview(URL.createObjectURL(file));
    analyzePhoto({ file });
  };

  const handleUrlAnalyze = (overrideUrl) => {
    const clean = (overrideUrl ?? urlInput).trim();
    if (!clean) return;
    setCurrentFile(null);
    setLastSubmittedUrl(clean);
    setUrlInput(clean);
    setImagePreview(clean);
    analyzePhoto({ imageUrl: clean });
  };

  const analyzePhoto = async ({ file = null, imageUrl = null }) => {
    setLoading(true);
    setError(null);
    setDecisionMode(null);
    setFeedbackSaved(false);
    setShowHowBuilt(false);

    try {
      const formData = new FormData();
      if (file) {
        formData.append("file", file);
      } else if (imageUrl) {
        formData.append("image_url", imageUrl);
      }
      formData.append("simulate_outage", simulateOutage && health?.demo_controls ? "true" : "false");

      const res = await fetch(`${API_BASE}/api/analyze`, {
        method: "POST",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Assessment failed.");
      }
      setResult(data);
      setCorrectedLane(data.triage.lane);
      setAdjusterEstimate(
        data.estimate ? String(data.estimate.point_estimate_usd) : ""
      );
      setAdjusterNote("");
    } catch (err) {
      setError(err.message);
      setResult(null);
    } finally {
      setLoading(false);
    }
  };

  const handleSaveFeedback = async (decisionType) => {
    if (!result) return;
    const payload = {
      assessment_id: result.assessment_id,
      image_sha256: result.audit_meta.image_sha256,
      decision_type: decisionType,
      original_lane: result.triage.lane,
      corrected_lane: decisionType === "SOMETHING_IS_WRONG" ? correctedLane : result.triage.lane,
      original_estimate_usd: result.estimate ? result.estimate.point_estimate_usd : null,
      adjuster_estimate_usd:
        decisionType === "SOMETHING_IS_WRONG" && adjusterEstimate !== ""
          ? Number(adjusterEstimate)
          : null,
      adjuster_note: adjusterNote,
    };

    const res = await fetch(`${API_BASE}/api/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      setFeedbackSaved(true);
      fetchEvalSummary();
    } else {
      setError("The decision was not saved. Check the estimate is a positive number and try again.");
    }
  };

  const handleRunConsistencyCheck = async () => {
    if (!currentFile && !lastSubmittedUrl) return;
    setConsistencyLoading(true);
    setConsistencyResult(null);
    try {
      const formData = new FormData();
      if (currentFile) {
        formData.append("file", currentFile);
      } else {
        formData.append("image_url", lastSubmittedUrl);
      }

      const res = await fetch(`${API_BASE}/api/evaluate/consistency`, {
        method: "POST",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Consistency check failed.");
      }
      setConsistencyResult(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setConsistencyLoading(false);
    }
  };

  const laneStyle = result
    ? LANE_STYLES[result.triage.lane] || LANE_STYLES.DESK_REVIEW
    : null;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Header */}
      <header className="border-b border-slate-800 bg-slate-900/90 px-6 py-3.5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-blue-600 flex items-center justify-center font-black text-white">
            CV
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-base font-bold tracking-tight">ClaimVision AI</h1>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                {visionModel}
              </span>
              {health && !health.live_model && (
                <span className="text-[11px] px-2 py-0.5 rounded bg-amber-950 text-amber-300 border border-amber-700">
                  No API key: only stored results
                </span>
              )}
            </div>
            <p className="text-xs text-slate-400">
              Claims Triage, Auditable Rate-Card Pricing & Evaluation Harness
            </p>
          </div>
        </div>

        {/* Navigation Tabs + Outage Toggle */}
        <div className="flex items-center gap-4">
          {health?.demo_controls && (
            <label className="flex items-center gap-1.5 text-xs text-slate-400 cursor-pointer select-none border border-slate-800 bg-slate-950 px-2.5 py-1.5 rounded-lg">
              <input
                type="checkbox"
                checked={simulateOutage}
                onChange={(e) => setSimulateOutage(e.target.checked)}
                className="rounded border-slate-700 text-amber-500"
              />
              <span>Simulate model outage (demo)</span>
            </label>
          )}

          <nav className="flex bg-slate-800 p-1 rounded-lg border border-slate-700">
            <button
              onClick={() => setActiveTab("assess")}
              className={`px-3.5 py-1.5 rounded-md text-xs font-semibold transition ${
                activeTab === "assess"
                  ? "bg-blue-600 text-white shadow"
                  : "text-slate-300 hover:text-white"
              }`}
            >
              Assess
            </button>
            <button
              onClick={() => setActiveTab("evaluation")}
              className={`px-3.5 py-1.5 rounded-md text-xs font-semibold transition ${
                activeTab === "evaluation"
                  ? "bg-blue-600 text-white shadow"
                  : "text-slate-300 hover:text-white"
              }`}
            >
              Evaluation
            </button>
          </nav>
        </div>
      </header>

      {/* ==================== ASSESS TAB ==================== */}
      {activeTab === "assess" && (
        <main className="flex-1 max-w-7xl w-full mx-auto p-6 grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Left Column: Photo Ingestion & Bounding Boxes */}
          <div className="lg:col-span-6 flex flex-col gap-4">
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Submit Claim Photo (Upload or Public URL)
                </span>
              </div>

              <div className="flex flex-wrap sm:flex-nowrap gap-2">
                <div className="relative flex-1">
                  <LinkIcon className="w-4 h-4 text-slate-500 absolute left-3 top-2.5" />
                  <input
                    type="text"
                    value={urlInput}
                    onChange={(e) => setUrlInput(e.target.value)}
                    placeholder="Paste public photo URL (https://...)"
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg pl-9 pr-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500"
                  />
                </div>
                <button
                  onClick={() => handleUrlAnalyze()}
                  disabled={loading || !urlInput.trim()}
                  className="px-3.5 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-xs font-semibold border border-slate-700"
                >
                  Fetch URL
                </button>
                <button
                  onClick={() => fileInputRef.current?.click()}
                  disabled={loading}
                  className="px-3.5 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-xs font-semibold text-white flex items-center gap-1.5"
                >
                  <Upload className="w-3.5 h-3.5" />
                  Upload
                </button>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*"
                  onChange={handleFileUpload}
                  className="hidden"
                />
              </div>
            </div>

            {/* Image Display */}
            <div className="relative bg-black rounded-xl border border-slate-800 overflow-hidden flex items-center justify-center min-h-[380px]">
              {imagePreview ? (
                <div className="relative inline-block max-w-full">
                  <img
                    src={imagePreview}
                    alt="Claim vehicle"
                    className="max-h-[480px] w-auto object-contain block"
                  />
                  {!loading &&
                    showBoxes &&
                    result?.damage?.components?.filter((comp) => comp.box_2d).map((comp, idx) => {
                      const [ymin, xmin, ymax, xmax] = comp.box_2d;
                      const sure = comp.confidence === "high" || comp.confidence === "medium";
                      return (
                        <div
                          key={idx}
                          style={{
                            top: `${ymin / 10}%`,
                            left: `${xmin / 10}%`,
                            height: `${(ymax - ymin) / 10}%`,
                            width: `${(xmax - xmin) / 10}%`,
                          }}
                          className={`absolute border-2 ${sure ? "border-solid" : "border-dashed"} border-rose-500 bg-rose-500/15 rounded pointer-events-none`}
                        >
                          <span className="absolute -top-6 left-0 bg-rose-600 text-white text-[10px] font-mono px-1.5 py-0.5 rounded whitespace-nowrap shadow">
                            {comp.panel_label} ({confText(comp.confidence)})
                          </span>
                        </div>
                      );
                    })}
                </div>
              ) : (
                <div className="text-center p-8 text-slate-500">
                  <Car className="w-10 h-10 mx-auto mb-2 opacity-40" />
                  <p className="text-xs">Upload a photo or paste a URL to run claim triage.</p>
                </div>
              )}

              {loading && (
                <div className="absolute inset-0 bg-slate-950/85 backdrop-blur-sm flex flex-col items-center justify-center gap-2">
                  <div className="w-9 h-9 border-4 border-blue-500 border-t-transparent rounded-full animate-spin" />
                  <p className="text-xs font-medium text-blue-200">
                    Assessing photo with {visionModel}...
                  </p>
                </div>
              )}

              {result && result.damage.components.some((c) => c.box_2d) && (
                <div className="absolute bottom-3 left-3 bg-slate-900/90 backdrop-blur border border-slate-700 px-3 py-1.5 rounded-lg text-xs">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showBoxes}
                      onChange={(e) => setShowBoxes(e.target.checked)}
                      className="rounded border-slate-600 text-blue-500"
                    />
                    <span>Show indicative damage boxes</span>
                  </label>
                </div>
              )}
            </div>

            {error && (
              <div className="bg-rose-950/70 border border-rose-700 text-rose-200 px-4 py-3 rounded-xl text-xs flex items-start gap-2.5">
                <Lock className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                <div>
                  <p className="font-bold">Could not assess this photo</p>
                  <p className="mt-0.5 text-rose-300">{error}</p>
                </div>
              </div>
            )}
          </div>

          {/* Right Column: Empty State (4 Outputs) OR Live Triage Decision */}
          <div className="lg:col-span-6 flex flex-col gap-4">
            {!result && !loading && (
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5">
                <div className="border-b border-slate-800 pb-4">
                  <h2 className="text-base font-bold text-white">
                    What This Prototype Produces
                  </h2>
                  <p className="text-xs text-amber-300 bg-amber-950/40 border border-amber-800/70 rounded-lg px-3 py-2 mt-2 font-medium">
                    No payment is authorised. Human adjuster confirmation is required for every decision.
                  </p>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                  <div className="bg-slate-950 border border-slate-800 rounded-lg p-3.5">
                    <span className="font-bold text-blue-400 block mb-1">1. Routing Lane & Reasons</span>
                    <p className="text-slate-400">
                      Places each claim into Fast-Track, Desk Review, Physical Inspection, or Retake Photo with explicit policy reasons.
                    </p>
                  </div>
                  <div className="bg-slate-950 border border-slate-800 rounded-lg p-3.5">
                    <span className="font-bold text-blue-400 block mb-1">2. Vehicle Identification & Basis</span>
                    <p className="text-slate-400">
                      Extracts make, model, colour, and visual basis—or outputs “Not identified” when badges are absent.
                    </p>
                  </div>
                  <div className="bg-slate-950 border border-slate-800 rounded-lg p-3.5">
                    <span className="font-bold text-blue-400 block mb-1">3. Auditable Line-Item Estimate</span>
                    <p className="text-slate-400">
                      Model tags damaged panels; <code className="text-slate-300">data/rate_card.json</code> computes parts, labor, and paint deterministically.
                    </p>
                  </div>
                  <div className="bg-slate-950 border border-slate-800 rounded-lg p-3.5">
                    <span className="font-bold text-blue-400 block mb-1">4. Limitations & Audit Trail</span>
                    <p className="text-slate-400">
                      Suppresses upper bounds when hidden structural risk exists and logs token cost + SHA-256 fingerprint without storing raw images.
                    </p>
                  </div>
                </div>
              </div>
            )}

            {result && (
              <>
                {/* Stored Fallback Banner if model was down */}
                {result.served_from_store && (
                  <div className="bg-amber-950/80 border border-amber-600 text-amber-200 px-4 py-2.5 rounded-xl text-xs flex items-center gap-2">
                    <Database className="w-4 h-4 text-amber-400 shrink-0" />
                    <div>
                      <span className="font-bold uppercase tracking-wider mr-1.5">
                        Served From Stored Result:
                      </span>
                      <span>{result.store_banner}</span>
                    </div>
                  </div>
                )}

                {/* 1. ROUTING LANE & REASONS FIRST */}
                <div className={`border rounded-xl p-4 ${laneStyle.card}`}>
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                    <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                      Recommended Triage Lane
                    </span>
                    <span className={`text-xs font-bold px-3 py-1 rounded-full border ${laneStyle.badge}`}>
                      {result.triage.lane_label}
                    </span>
                  </div>
                  <ul className="space-y-1 text-xs text-slate-200 list-disc list-inside mb-2.5">
                    {result.triage.reasons.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                  <p className="text-[11px] text-slate-400 border-t border-slate-800/80 pt-2">
                    {result.triage.human_confirmation_notice}
                  </p>
                  {result.audit_meta.repaired_by && (
                    <p className="text-[11px] text-amber-300 mt-1.5">
                      {visionModel}'s answer was malformed and was reformatted by {result.audit_meta.repaired_by}. That model
                      cannot see the photo and was told not to add facts.
                    </p>
                  )}
                </div>

                {/* 2. VEHICLE & IDENTIFICATION BASIS */}
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                  <div className="flex items-center justify-between mb-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Vehicle Metadata
                    </h3>
                    <span className="text-[11px] text-slate-400 text-right">
                      Basis: <strong className="text-slate-200">{result.vehicle.basis}</strong>
                      {result.vehicle.make !== "Not identified" && (
                        <span className={`ml-1.5 ${confClass(result.vehicle.confidence)}`}>({confText(result.vehicle.confidence)})</span>
                      )}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-2.5 text-xs">
                    <div className="bg-slate-950 p-2.5 rounded-lg border border-slate-800">
                      <span className="text-slate-400 block text-[11px]">Make</span>
                      <span className={result.vehicle.make === "Not identified" ? "italic text-slate-400 text-sm" : "font-bold text-white text-sm"}>
                        {result.vehicle.make}
                      </span>
                    </div>
                    <div className="bg-slate-950 p-2.5 rounded-lg border border-slate-800">
                      <span className="text-slate-400 block text-[11px]">Model</span>
                      <span className={result.vehicle.model === "Not identified" ? "italic text-slate-400 text-sm" : "font-bold text-white text-sm"}>
                        {result.vehicle.model}
                      </span>
                    </div>
                    <div className="bg-slate-950 p-2.5 rounded-lg border border-slate-800">
                      <span className="text-slate-400 block text-[11px]">Colour</span>
                      <span className={result.vehicle.colour === "Not identified" ? "italic text-slate-400 text-sm" : "font-bold text-white text-sm"}>
                        {result.vehicle.colour}
                      </span>
                    </div>
                  </div>
                </div>

                {/* 3. DAMAGE SUMMARY & CONFIDENCE TOOLTIP */}
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                  <div className="flex items-center justify-between mb-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Damage Summary
                    </h3>
                    {result.damage.has_risk_flag && (
                      <span className="text-[11px] px-2 py-0.5 rounded bg-rose-950 text-rose-300 border border-rose-700 font-semibold">
                        Risk Flag Active
                      </span>
                    )}
                  </div>
                  <p className="text-sm text-slate-100 mb-3">{result.damage.summary}</p>

                  {result.damage.components.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {result.damage.components.map((c, idx) => (
                        <div
                          key={idx}
                          title="Model's self-reported confidence, not yet calibrated against settled claim outcomes. Calibrating this is a Phase 0 output."
                          className="text-[11px] bg-slate-800 border border-slate-700 px-2.5 py-1 rounded-lg flex items-center gap-1.5 cursor-help"
                        >
                          <span className="font-semibold text-white">
                            {c.panel_label}
                          </span>
                          <span className="text-slate-400">
                            • {c.damage_type.replace(/_/g, " ")} ({c.severity})
                          </span>
                          <span className={confClass(c.confidence)}>
                            {confText(c.confidence)}
                          </span>
                          <HelpCircle className="w-3 h-3 text-slate-400" />
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* 4. LINE-ITEM ESTIMATE (Omitted completely on RETAKE_PHOTO) */}
                {result.estimate && (
                  <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                        Line-Item Repair Estimate
                      </h3>
                      <span className="text-xs font-mono font-semibold text-blue-300">
                        {result.estimate.display_range}
                      </span>
                    </div>

                    <div className="space-y-1.5 text-xs border-y border-slate-800 py-2.5">
                      {result.estimate.line_items.map((item, idx) => (
                        <div key={idx} className="flex justify-between items-center text-slate-200">
                          <span>
                            <strong>{item.panel_label}</strong>{" "}
                            <span className="text-slate-400">({item.action_label})</span>
                          </span>
                          <span className="font-mono">
                            ${item.line_total_usd.toFixed(2)}
                          </span>
                        </div>
                      ))}
                      <div className="pt-2 border-t border-slate-800/80 flex justify-between text-slate-400">
                        <span>Parts: ${result.estimate.parts_total_usd.toFixed(2)} | Body: ${result.estimate.body_labor_total_usd.toFixed(2)} | Paint: ${result.estimate.paint_total_usd.toFixed(2)}</span>
                        <span className="font-mono font-bold text-emerald-400 text-sm">
                          ${result.estimate.point_estimate_usd.toFixed(2)}
                        </span>
                      </div>
                    </div>

                    {result.estimate.assumptions.length > 0 && (
                      <ul className="text-[11px] text-amber-200/90 space-y-0.5 list-disc list-inside">
                        {result.estimate.assumptions.map((a, i) => (
                          <li key={i}>{a}</li>
                        ))}
                      </ul>
                    )}

                    {/* How this number is built */}
                    <div>
                      <button
                        onClick={() => setShowHowBuilt(!showHowBuilt)}
                        className="text-xs text-blue-400 hover:text-blue-300 font-medium flex items-center gap-1"
                      >
                        {showHowBuilt ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                        How this number is built
                      </button>
                      {showHowBuilt && (
                        <p className="mt-2 text-xs text-slate-300 bg-slate-950 border border-slate-800 rounded-lg p-3 leading-relaxed">
                          {result.estimate.how_its_built}
                        </p>
                      )}
                    </div>
                  </div>
                )}

                {/* 5. WHAT ONE PHOTO CANNOT TELL US */}
                <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2 flex items-center gap-1.5">
                    <Info className="w-3.5 h-3.5 text-amber-400" />
                    What One Photo Cannot Tell Us
                  </h3>
                  <ul className="space-y-1 text-xs text-slate-300 list-disc list-inside">
                    {result.limitations.map((lim, idx) => (
                      <li key={idx}>{lim}</li>
                    ))}
                  </ul>
                </div>

                <p className="text-[11px] font-mono text-slate-500 break-all">
                  {result.assessment_id} | {result.audit_meta.model || "model n/a"}
                  {result.audit_meta.latency_ms != null && ` | ${(result.audit_meta.latency_ms / 1000).toFixed(1)} s`}
                  {` | ${result.audit_meta.usage.prompt_tokens} in / ${result.audit_meta.usage.completion_tokens} out tokens`}
                  {` | prompt ${result.audit_meta.prompt_version} | rate card ${result.audit_meta.rate_card_version}`}
                  {` | image ${result.audit_meta.image_sha256.slice(0, 12)} (not stored)`}
                </p>

                {/* 6. ADJUSTER DECISION & FEEDBACK CAPTURE */}
                <div className="bg-slate-900 border border-slate-700 rounded-xl p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold uppercase tracking-wider text-slate-300">
                      Adjuster Decision (Required)
                    </span>
                    <span className="text-[11px] font-mono text-slate-400">
                      ID: {result.assessment_id}
                    </span>
                  </div>

                  {!feedbackSaved ? (
                    <>
                      <div className="flex gap-2">
                        <button
                          onClick={() => {
                            setDecisionMode("confirmed");
                            handleSaveFeedback("CONFIRMED");
                          }}
                          className="flex-1 py-2 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white"
                        >
                          Confirm Lane ({result.triage.lane_label})
                        </button>
                        <button
                          onClick={() => setDecisionMode("wrong")}
                          className="flex-1 py-2 px-3 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-amber-300 border border-amber-700/70"
                        >
                          Something is wrong
                        </button>
                      </div>

                      {decisionMode === "wrong" && (
                        <div className="space-y-2.5 pt-2 border-t border-slate-800 text-xs">
                          <div className="grid grid-cols-2 gap-2">
                            <div>
                              <label className="block text-slate-400 mb-1">Correct Lane</label>
                              <select
                                value={correctedLane}
                                onChange={(e) => setCorrectedLane(e.target.value)}
                                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-white"
                              >
                                <option value="FAST_TRACK">Fast-Track Candidate</option>
                                <option value="DESK_REVIEW">Desk Adjuster Review</option>
                                <option value="PHYSICAL_INSPECTION">Send to Physical Inspection</option>
                                <option value="RETAKE_PHOTO">Ask for a New Photo</option>
                              </select>
                            </div>
                            <div>
                              <label className="block text-slate-400 mb-1">Adjuster Estimate ($)</label>
                              <input
                                type="number"
                                value={adjusterEstimate}
                                onChange={(e) => setAdjusterEstimate(e.target.value)}
                                placeholder="e.g. 890"
                                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-white"
                              />
                            </div>
                          </div>
                          <div>
                            <label className="block text-slate-400 mb-1">Correction Note</label>
                            <input
                              type="text"
                              value={adjusterNote}
                              onChange={(e) => setAdjusterNote(e.target.value)}
                              placeholder="e.g., Bumper cover needs replacement rather than repair"
                              className="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-white"
                            />
                          </div>
                          <button
                            onClick={() => handleSaveFeedback("SOMETHING_IS_WRONG")}
                            className="w-full py-2 rounded-lg bg-blue-600 hover:bg-blue-500 font-semibold text-white"
                          >
                            Save Labelled Correction to Audit Log
                          </button>
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="bg-emerald-950/50 border border-emerald-800 text-emerald-300 px-3 py-2 rounded-lg text-xs flex items-center gap-2">
                      <ClipboardCheck className="w-4 h-4 shrink-0" />
                      <span>
                        Saved to <code>data/audit/feedback.jsonl</code> as a labelled training example.
                      </span>
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        </main>
      )}

      {/* ==================== EVALUATION TAB ==================== */}
      {activeTab === "evaluation" && (
        <main className="flex-1 max-w-6xl w-full mx-auto p-6 space-y-6">
          {/* 1. Live Consistency Check */}
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="text-sm font-bold text-white flex items-center gap-2">
                  <RefreshCw className="w-4 h-4 text-blue-400" />
                  Does it give the same answer twice? (3 calls on the same photo)
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Runs the current photo through {visionModel} three times, ignoring stored results, and compares the answers. Needs no labelled data.
                </p>
              </div>
              <button
                onClick={handleRunConsistencyCheck}
                disabled={consistencyLoading || (!currentFile && !lastSubmittedUrl)}
                className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-xs font-semibold text-white"
              >
                {consistencyLoading ? "Running 3 Calls..." : "Run Consistency Check (3x)"}
              </button>
            </div>

            {!currentFile && !lastSubmittedUrl && (
              <p className="text-xs text-amber-300">
                Submit a photo in the Assess tab first to run a 3-call consistency check on it.
              </p>
            )}

            {consistencyResult && (
              <div className="space-y-3 pt-2 border-t border-slate-800">
                <div className="flex flex-wrap gap-4 text-xs">
                  <div className="bg-slate-950 border border-slate-800 px-3.5 py-2 rounded-lg">
                    <span className="text-slate-400 block">Verdict</span>
                    <span className={`font-bold ${consistencyResult.stable ? "text-emerald-400" : "text-amber-300"}`}>
                      {consistencyResult.verdict}
                    </span>
                  </div>
                  <div className="bg-slate-950 border border-slate-800 px-3.5 py-2 rounded-lg">
                    <span className="text-slate-400 block">Lane Agreement</span>
                    <span className="font-bold text-white">{consistencyResult.lane_agreement_pct}%</span>
                  </div>
                  <div className="bg-slate-950 border border-slate-800 px-3.5 py-2 rounded-lg">
                    <span className="text-slate-400 block">Panel Agreement</span>
                    <span className="font-bold text-white">{consistencyResult.panel_agreement_pct}%</span>
                  </div>
                  <div className="bg-slate-950 border border-slate-800 px-3.5 py-2 rounded-lg">
                    <span className="text-slate-400 block">Estimate Spread</span>
                    <span className="font-bold text-white">
                      {consistencyResult.estimate_spread_pct === null ? "n/a" : `${consistencyResult.estimate_spread_pct}% of median`}
                    </span>
                  </div>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs border border-slate-800">
                    <thead className="bg-slate-950 text-slate-400">
                      <tr>
                        <th className="p-2.5 border-b border-slate-800">Run</th>
                        <th className="p-2.5 border-b border-slate-800">Lane</th>
                        <th className="p-2.5 border-b border-slate-800">Vehicle</th>
                        <th className="p-2.5 border-b border-slate-800">Panels</th>
                        <th className="p-2.5 border-b border-slate-800">Estimate</th>
                      </tr>
                    </thead>
                    <tbody>
                      {consistencyResult.runs.map((r) => (
                        <tr key={r.run} className="border-b border-slate-800/60">
                          <td className="p-2.5 font-mono">#{r.run}</td>
                          <td className="p-2.5 font-semibold">{r.lane_label}</td>
                          <td className="p-2.5">{r.vehicle}</td>
                          <td className="p-2.5 font-mono">{r.panels.join(", ") || "none"}</td>
                          <td className="p-2.5 font-mono">
                            {r.estimate_usd !== null ? `$${r.estimate_usd.toFixed(2)}` : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>

          {/* 2. Use So Far & Labelled-Set Report */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
              <h2 className="text-sm font-bold text-white flex items-center gap-2">
                <Activity className="w-4 h-4 text-emerald-400" />
                Use So Far (Live Audit Telemetry)
              </h2>
              {evalSummary && (
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div className="bg-slate-950 border border-slate-800 p-3 rounded-lg">
                    <span className="text-slate-400 block">Total Assessments</span>
                    <span className="text-xl font-bold text-white">{evalSummary.total_assessments}</span>
                  </div>
                  <div className="bg-slate-950 border border-slate-800 p-3 rounded-lg">
                    <span className="text-slate-400 block">Adjuster Decisions</span>
                    <span className="text-xl font-bold text-amber-400">{evalSummary.feedback_count}</span>
                    <span className="text-[11px] text-slate-500 block">
                      {evalSummary.corrections_count} marked wrong
                      {evalSummary.agreement_rate !== null && `, ${Math.round(evalSummary.agreement_rate * 100)}% agreed`}
                    </span>
                  </div>
                  <div className="bg-slate-950 border border-slate-800 p-3 rounded-lg">
                    <span className="text-slate-400 block">Measured Token Spend (list price)</span>
                    <span className="text-base font-mono font-bold text-emerald-400">
                      ${evalSummary.tokens.estimated_cost_usd}
                    </span>
                  </div>
                  <div className="bg-slate-950 border border-slate-800 p-3 rounded-lg">
                    <span className="text-slate-400 block">Stored Fallback Hits</span>
                    <span className="text-xl font-bold text-blue-400">{evalSummary.stored_fallback_count}</span>
                  </div>
                </div>
              )}
            </div>

            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
              <h2 className="text-sm font-bold text-white">
                Labelled-Set Evaluation Report (Phase 0 Harness)
              </h2>
              <p className="text-xs text-slate-300 bg-slate-950 border border-slate-800 rounded-lg p-3 leading-relaxed">
                {evalSummary?.labelled_set_report?.message}
              </p>
              <div className="grid grid-cols-2 gap-2 text-xs text-slate-400">
                <div className="bg-slate-950/60 border border-slate-800/80 px-3 py-2 rounded">
                  Unsafe Fast-Track Rate: <strong className="text-slate-200">{pct(evalSummary?.labelled_set_report?.metrics?.unsafe_fast_track_rate)}</strong>
                </div>
                <div className="bg-slate-950/60 border border-slate-800/80 px-3 py-2 rounded">
                  Left/Right Swap Rate: <strong className="text-slate-200">{pct(evalSummary?.labelled_set_report?.metrics?.left_right_swap_rate)}</strong>
                </div>
                <div className="bg-slate-950/60 border border-slate-800/80 px-3 py-2 rounded">
                  Median Cost Error vs. Invoice: <strong className="text-slate-200">{pct(evalSummary?.labelled_set_report?.metrics?.median_abs_pct_error)}</strong>
                </div>
                <div className="bg-slate-950/60 border border-slate-800/80 px-3 py-2 rounded">
                  Lane Agreement with Adjuster: <strong className="text-slate-200">{pct(evalSummary?.labelled_set_report?.metrics?.lane_agreement)}</strong>
                </div>
              </div>
            </div>
          </div>
        </main>
      )}
    </div>
  );
}
