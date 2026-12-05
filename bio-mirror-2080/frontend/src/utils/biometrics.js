export function createBiometricTracker() {
  let points = [];
  let startedAt = performance.now();

  return {
    recordMovement(event) {
      points.push({ x: event.clientX, y: event.clientY });
    },
    getMetrics() {
      let totalPath = 0;
      for (let index = 1; index < points.length; index += 1) {
        totalPath += Math.hypot(
          points[index].x - points[index - 1].x,
          points[index].y - points[index - 1].y,
        );
      }
      const directPath = points.length > 1
        ? Math.hypot(
            points.at(-1).x - points[0].x,
            points.at(-1).y - points[0].y,
          )
        : 0;
      return {
        pathEfficiency: totalPath > 0 ? Math.min(directPath / totalPath, 1) : 0.75,
        reactionTimeMs: Math.max(0, performance.now() - startedAt),
      };
    },
    reset() {
      points = [];
      startedAt = performance.now();
    },
  };
}
