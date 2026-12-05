import { useState } from "react";
import { Crosshair, Eye, Activity } from "lucide-react";

export default function XRayPanel({ imageData, metrics, status }) {
  const [contrast, setContrast] = useState(1);

  return (
    <section className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-5">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="flex items-center gap-2 font-semibold text-cyan-300">
          <Crosshair size={17} /> X-ray diagnostics
        </h2>
        <span className="text-[10px] uppercase tracking-widest text-zinc-500">jury view</span>
      </div>
      <div className="overflow-hidden rounded-lg border border-zinc-800 bg-white">
        {imageData && (
          <img
            src={imageData}
            alt="Subliminal visual challenge"
            className="h-24 w-full object-contain"
            style={{ filter: `contrast(${contrast}%) brightness(50%)` }}
          />
        )}
      </div>
      <label className="mt-3 block text-xs text-zinc-400">
        Contrast normalizer <span className="float-right text-cyan-300">{contrast}%</span>
        <input
          type="range"
          min="100"
          max="5000"
          value={contrast}
          onChange={(event) => setContrast(Number(event.target.value))}
          className="mt-2 w-full accent-cyan-400"
          aria-label="Visual contrast"
        />
      </label>
      <div className="mt-5 grid grid-cols-2 gap-3 border-t border-zinc-800 pt-4">
        <Metric icon={<Eye size={14} />} label="Path efficiency" value={`${Math.round(metrics.pathEfficiency * 100)}%`} />
        <Metric icon={<Activity size={14} />} label="Reaction" value={`${Math.round(metrics.reactionTimeMs)} ms`} />
        <div className="col-span-2 flex items-center justify-between text-xs">
          <span className="text-zinc-500">Verification state</span>
          <span className={status === "AI_DETECTED" ? "text-rose-400" : status === "VERIFIED" ? "text-emerald-400" : "text-zinc-400"}>
            {status ?? "AWAITING INPUT"}
          </span>
        </div>
      </div>
    </section>
  );
}

function Metric({ icon, label, value }) {
  return (
    <div className="rounded-md bg-zinc-950 p-3">
      <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-zinc-500">{icon}{label}</div>
      <div className="mt-1 font-mono text-sm text-zinc-200">{value}</div>
    </div>
  );
}
