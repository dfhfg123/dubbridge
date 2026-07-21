"use client";

import { useEffect, useRef } from "react";

interface AudioVisualizerProps {
  active?: boolean;
  className?: string;
}

const BAR_COUNT = 24;
const BASE_HEIGHTS = [
  0.3, 0.5, 0.7, 0.4, 0.9, 0.6, 1.0, 0.8,
  0.5, 0.7, 0.9, 0.6, 0.4, 0.8, 0.5, 0.7,
  0.9, 0.6, 0.8, 0.4, 0.7, 0.5, 0.9, 0.6,
];

export function AudioVisualizer({ active = false, className = "" }: AudioVisualizerProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const frameRef = useRef<number>(0);
  const timeRef = useRef(0);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const maybeCtx = canvas.getContext("2d");
    if (!maybeCtx) return;
    const ctx = maybeCtx;

    const dpr = Math.min(window.devicePixelRatio, 2);
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    ctx.scale(dpr, dpr);

    const W = rect.width;
    const H = rect.height;
    const barWidth = W / BAR_COUNT - 2;
    const gap = 2;

    let lastTime = performance.now();

    function draw(now: number) {
      const dt = (now - lastTime) / 1000;
      lastTime = now;
      timeRef.current += dt;

      ctx.clearRect(0, 0, W, H);

      for (let i = 0; i < BAR_COUNT; i++) {
        const baseH = BASE_HEIGHTS[i] * H * 0.6;
        const x = i * (barWidth + gap) + gap;
        let barH: number;
        let y: number;

        if (active) {
          const wave1 = Math.sin(timeRef.current * 2.5 + i * 0.4) * 0.3;
          const wave2 = Math.sin(timeRef.current * 1.8 + i * 0.7 + 1.0) * 0.2;
          const wave3 = Math.sin(timeRef.current * 3.2 + i * 0.3 + 2.0) * 0.15;
          const normalizedHeight = Math.max(0.05, baseH / H + wave1 + wave2 + wave3);
          barH = normalizedHeight * H * 0.85;
          y = (H - barH) / 2;

          const gradient = ctx.createLinearGradient(x, y, x, y + barH);
          gradient.addColorStop(0, "rgba(79, 70, 229, 0.9)");
          gradient.addColorStop(0.5, "rgba(129, 140, 248, 0.7)");
          gradient.addColorStop(1, "rgba(79, 70, 229, 0.9)");
          ctx.fillStyle = gradient;
        } else {
          const idle = Math.sin(timeRef.current * 0.8 + i * 0.5) * 3;
          barH = Math.max(3, baseH * 0.15 + idle);
          y = (H - barH) / 2;
          ctx.fillStyle = "rgba(79, 70, 229, 0.15)";
        }

        ctx.beginPath();
        ctx.roundRect(x, y, barWidth, barH, 2);
        ctx.fill();
      }

      frameRef.current = requestAnimationFrame(draw);
    }

    frameRef.current = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frameRef.current);
  }, [active]);

  return (
    <canvas
      ref={canvasRef}
      className={className}
      style={{ width: "100%", height: "100%" }}
      aria-hidden="true"
    />
  );
}
