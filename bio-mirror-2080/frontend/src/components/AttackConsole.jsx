import { useState } from "react";
import { Bot, Play, Square } from "lucide-react";

export default function AttackConsole() {
  const [logs, setLogs] = useState([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");

  async function launch() {
    setLogs([]);
    setError("");
    setRunning(true);
    try {
      const response = await fetch("http://localhost:8000/api/attack/run", { method: "POST" });
      if (!response.ok || !response.body) throw new Error(`Attack endpoint returned ${response.status}`);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let pending = "";
      while (true) {
        const { done, value } = await reader.read();
        pending += decoder.decode(value ?? new Uint8Array(), { stream: !done });
        const events = pending.split("\n\n");
        pending = events.pop() ?? "";
        for (const event of events) {
          const data = event.split("\n").find((line) => line.startsWith("data: "));
          if (!data) continue;
          const payload = JSON.parse(data.slice(6));
          if (payload.log) setLogs((current) => [...current, payload.log]);
          if (payload.error) setError(payload.error);
        }
        if (done) break;
      }
    } catch (caught) {
      setError(caught.message || "Attack simulation failed");
    } finally {
      setRunning(false);
    }
  }

  return (
    <section className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-5">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="flex items-center gap-2 font-semibold text-rose-300"><Bot size={17} /> AI attack simulator</h2>
        <button
          onClick={launch}
          disabled={running}
          className="flex items-center gap-2 rounded-md bg-rose-500/10 px-3 py-2 text-xs font-semibold text-rose-300 ring-1 ring-rose-500/30 hover:bg-rose-500/20 disabled:opacity-50"
        >
          {running ? <Square size={13} /> : <Play size={13} />}
          {running ? "ATTACK RUNNING" : "LAUNCH AI BOT ATTACK"}
        </button>
      </div>
      <div className="h-44 overflow-y-auto rounded-lg border border-zinc-800 bg-black p-3 font-mono text-xs leading-6">
        {logs.length === 0 && !error && <span className="text-zinc-600">Awaiting local attack simulation...</span>}
        {logs.map((line, index) => (
          <div key={`${index}-${line}`} className={line.includes("BLOCKED") ? "text-rose-400" : "text-emerald-300"}>
            <span className="mr-2 text-zinc-600">›</span>{line}
          </div>
        ))}
        {error && <div className="text-rose-400">Error: {error}</div>}
      </div>
    </section>
  );
}
