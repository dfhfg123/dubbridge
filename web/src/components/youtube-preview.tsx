"use client";

import { useState, useEffect } from "react";

interface YouTubePreviewProps {
  url: string;
}

const YOUTUBE_REGEX =
  /(?:youtube\.com\/(?:watch\?v=|embed\/|v\/|shorts\/)|youtu\.be\/)([a-zA-Z0-9_-]{11})/;

export function YouTubePreview({ url }: YouTubePreviewProps) {
  const [videoId, setVideoId] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    const match = url.match(YOUTUBE_REGEX);
    setVideoId(match ? match[1] : null);
    setLoaded(false);
    setError(false);
  }, [url]);

  if (!videoId) return null;

  const thumbnailUrl = `https://img.youtube.com/vi/${videoId}/mqdefault.jpg`;

  return (
    <div className="mt-4 relative rounded-xl overflow-hidden border border-zinc-200/80 bg-zinc-50 shadow-sm animate-fade-in-up max-w-sm">
      <div className="relative" style={{ aspectRatio: "16/9" }}>
        {!loaded && !error && (
          <div className="absolute inset-0 flex items-center justify-center bg-zinc-100">
            <div className="w-8 h-8 border-2 border-primary/30 border-t-primary rounded-full animate-spin" />
          </div>
        )}
        {error ? (
          <div className="absolute inset-0 flex items-center justify-center bg-zinc-100 text-zinc-400 text-[12px]">
            无法预览
          </div>
        ) : (
          <img
            src={thumbnailUrl}
            alt="视频预览"
            className={`w-full h-full object-cover transition-opacity duration-300 ${loaded ? "opacity-100" : "opacity-0"}`}
            onLoad={() => setLoaded(true)}
            onError={() => setError(true)}
          />
        )}
        {loaded && (
          <div className="absolute inset-0 flex items-center justify-center">
            <div className="w-12 h-12 rounded-full bg-black/60 backdrop-blur-sm flex items-center justify-center">
              <svg width="18" height="20" viewBox="0 0 18 20" fill="white">
                <path d="M3 1.5L16 10L3 18.5V1.5Z" />
              </svg>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
