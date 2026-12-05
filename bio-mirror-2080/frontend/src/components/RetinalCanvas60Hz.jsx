import { useEffect, useRef } from "react";

export default function RetinalCanvas60Hz({ code }) {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !code) return undefined;
    const context = canvas.getContext("2d");
    const width = canvas.width;
    const height = canvas.height;
    let frame = 0;
    let animation;
    let lastDraw = 0;

    const draw = (timestamp) => {
      if (timestamp - lastDraw >= 1000 / 60) {
        lastDraw = timestamp;
        const light = frame % 2 === 0;
        context.fillStyle = light ? "rgb(175,175,175)" : "rgb(85,85,85)";
        context.fillRect(0, 0, width, height);
        context.fillStyle = light ? "rgb(85,85,85)" : "rgb(175,175,175)";
        for (let index = 0; index < 1400; index += 1) {
          const x = (index * 73 + frame * 29) % width;
          const y = (index * 37 + frame * 17) % height;
          context.fillRect(x, y, 2, 2);
        }
        if (light) {
          context.fillStyle = "rgb(85,85,85)";
          context.font = "bold 62px monospace";
          context.textAlign = "center";
          context.textBaseline = "middle";
          context.fillText(code, width / 2, height / 2);
        }
        frame += 1;
      }
      animation = requestAnimationFrame(draw);
    };
    animation = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(animation);
  }, [code]);

  return (
    <div className="space-y-2">
      <canvas
        ref={canvasRef}
        width={360}
        height={130}
        className="w-full rounded-lg border border-zinc-700"
        aria-label="Rapidly alternating visual verification canvas"
      />
      <p className="text-xs text-zinc-500">Let the flicker settle, then read the four digits.</p>
    </div>
  );
}
