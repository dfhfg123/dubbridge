"use client";

import { useEffect, useRef, useState } from "react";

interface BlurRevealTextProps {
  text: string;
  gradient?: boolean;
  delay?: number;
  stagger?: number;
  as?: "h1" | "h2" | "h3" | "p" | "span";
  className?: string;
}

export function BlurRevealText({
  text,
  gradient = false,
  delay = 0,
  stagger = 0.04,
  as: Tag = "span",
  className = "",
}: BlurRevealTextProps) {
  const containerRef = useRef<HTMLSpanElement>(null);
  const [revealed, setRevealed] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setRevealed(true), delay * 1000);
    return () => clearTimeout(timer);
  }, [delay]);

  const chars = text.split("");

  return (
    <Tag
      className={`${className} ${gradient ? "text-gradient" : ""}`}
      style={{ display: "inline-block" }}
    >
      <span ref={containerRef} style={{ display: "inline-flex", overflow: "hidden" }}>
        {chars.map((char, i) => (
          <span
            key={i}
            style={{
              display: "inline-block",
              willChange: revealed ? "auto" : "filter, opacity, transform",
              filter: revealed ? "blur(0px)" : "blur(12px)",
              opacity: revealed ? 1 : 0,
              transform: revealed ? "translateY(0)" : "translateY(8px)",
              transition: `filter 0.6s cubic-bezier(0.16,1,0.3,1) ${i * stagger}s, opacity 0.5s cubic-bezier(0.16,1,0.3,1) ${i * stagger}s, transform 0.6s cubic-bezier(0.16,1,0.3,1) ${i * stagger}s`,
              whiteSpace: char === " " ? "pre" : undefined,
            }}
          >
            {char}
          </span>
        ))}
      </span>
    </Tag>
  );
}
