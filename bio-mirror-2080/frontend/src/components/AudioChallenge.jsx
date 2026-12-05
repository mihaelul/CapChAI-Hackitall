import { useEffect, useRef, useState } from "react";
import { AudioLines, Pause, Play } from "lucide-react";

export default function AudioChallenge({ audioData }) {
  const audioRef = useRef(null);
  const canvasRef = useRef(null);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    let context;
    let animation;
    let source;
    let leftAnalyser;
    let rightAnalyser;
    let monoAnalyser;

    const draw = () => {
      const canvas = canvasRef.current;
      const ctx = canvas?.getContext("2d");
      if (!ctx || !leftAnalyser || !rightAnalyser || !monoAnalyser) return;
      const width = canvas.width;
      const height = canvas.height;
      ctx.clearRect(0, 0, width, height);
      const series = [
        { analyser: leftAnalyser, color: "#34d399", y: height / 4 },
        { analyser: rightAnalyser, color: "#22d3ee", y: height / 2 },
        { analyser: monoAnalyser, color: "#f43f5e", y: (height * 3) / 4 },
      ];
      for (const { analyser, color, y } of series) {
        const values = new Uint8Array(analyser.fftSize);
        analyser.getByteTimeDomainData(values);
        ctx.beginPath();
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.5;
        values.forEach((value, index) => {
          const x = (index / values.length) * width;
          const sampleY = y + ((value - 128) / 128) * 18;
          if (index === 0) ctx.moveTo(x, sampleY);
          else ctx.lineTo(x, sampleY);
        });
        ctx.stroke();
      }
      animation = requestAnimationFrame(draw);
    };

    const connect = async () => {
      const audio = audioRef.current;
      if (!audio || !playing) return;
      context = new window.AudioContext();
      source = context.createMediaElementSource(audio);
      const splitter = context.createChannelSplitter(2);
      const merger = context.createChannelMerger(2);
      leftAnalyser = context.createAnalyser();
      rightAnalyser = context.createAnalyser();
      monoAnalyser = context.createAnalyser();
      leftAnalyser.fftSize = rightAnalyser.fftSize = monoAnalyser.fftSize = 1024;
      source.connect(splitter);
      splitter.connect(leftAnalyser, 0);
      splitter.connect(rightAnalyser, 1);
      splitter.connect(merger, 0, 0);
      splitter.connect(merger, 1, 1);
      merger.connect(monoAnalyser);
      source.connect(context.destination);
      await context.resume();
      draw();
    };
    connect();
    return () => {
      cancelAnimationFrame(animation);
      if (context && context.state !== "closed") context.close();
    };
  }, [playing, audioData]);

  async function togglePlayback() {
    const audio = audioRef.current;
    if (!audio) return;
    if (playing) {
      audio.pause();
      setPlaying(false);
    } else {
      await audio.play();
      setPlaying(true);
    }
  }

  return (
    <div className="space-y-3">
      <audio ref={audioRef} src={audioData} onEnded={() => setPlaying(false)} />
      <button
        onClick={togglePlayback}
        className="flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-900 px-4 py-3 text-sm text-zinc-200 hover:border-emerald-500"
      >
        {playing ? <Pause size={16} /> : <Play size={16} />}
        {playing ? "Pause stereo sequence" : "Play stereo sequence"}
        <AudioLines size={16} className="ml-1 text-cyan-400" />
      </button>
      <canvas ref={canvasRef} width={480} height={96} className="w-full rounded bg-black/50" />
      <div className="flex gap-4 text-[10px] uppercase tracking-widest">
        <span className="text-emerald-400">L</span>
        <span className="text-cyan-400">R</span>
        <span className="text-rose-400">L + R mono</span>
      </div>
    </div>
  );
}
