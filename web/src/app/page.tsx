"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import {
  ArrowLeftRight,
  AudioWaveform,
  Code2,
  Subtitles,
  Clock,
  DollarSign,
  TrendingDown,
  Download,
  FileText,
  RotateCcw,
} from "lucide-react";
import { BlurRevealText } from "@/components/blur-reveal-text";
import { AudioVisualizer } from "@/components/audio-visualizer";
import { ToggleSwitch } from "@/components/toggle-switch";
import { YouTubePreview } from "@/components/youtube-preview";
import { CountUp } from "@/components/count-up";
import { useScrollReveal } from "@/hooks/use-scroll-reveal";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

type TaskStatus =
  | "queued"
  | "fetching"
  | "transcribing"
  | "translating"
  | "synthesizing"
  | "aligning"
  | "composing"
  | "done"
  | "failed";

interface TaskResponse {
  task_id: string;
  status: TaskStatus;
  url: string;
  duration_sec: number | null;
  segments_count: number | null;
  output_video: string | null;
  output_srt: string | null;
  error: string | null;
  stage_timings: Record<string, number>;
  created_at: number;
  updated_at: number;
}

const STAGES: { key: TaskStatus; label: string; labelEn: string; index: number }[] = [
  { key: "fetching", label: "下载视频", labelEn: "Fetch", index: 1 },
  { key: "transcribing", label: "语音转写", labelEn: "ASR", index: 2 },
  { key: "translating", label: "翻译", labelEn: "Translate", index: 3 },
  { key: "synthesizing", label: "语音合成", labelEn: "TTS", index: 4 },
  { key: "aligning", label: "音画对齐", labelEn: "Align", index: 5 },
  { key: "composing", label: "合成输出", labelEn: "Compose", index: 6 },
];

const FEATURE_ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  ArrowLeftRight,
  AudioWaveform,
  Code2,
  Subtitles,
};

function getStageIndex(status: TaskStatus): number {
  if (status === "queued") return 0;
  if (status === "done") return 7;
  if (status === "failed") return -1;
  const stage = STAGES.find((s) => s.key === status);
  return stage ? stage.index : 0;
}

function formatTime(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}秒`;
  const min = Math.floor(seconds / 60);
  const sec = Math.round(seconds % 60);
  return `${min}分${sec}秒`;
}

function Logo({ className }: { className?: string }) {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" fill="none" className={className}>
      <path d="M3 22 Q16 4 29 22" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" className="text-primary" />
      <rect x="9" y="15" width="2.5" height="7" rx="1.25" className="fill-primary" />
      <rect x="14.75" y="11" width="2.5" height="11" rx="1.25" className="fill-primary" />
      <rect x="20.5" y="15" width="2.5" height="7" rx="1.25" className="fill-primary" />
      <line x1="6" y1="22" x2="6" y2="27" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" className="text-zinc-400" />
      <line x1="26" y1="22" x2="26" y2="27" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" className="text-zinc-400" />
      <line x1="2" y1="27" x2="30" y2="27" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" className="text-zinc-300" />
    </svg>
  );
}

function WaveBars({ active }: { active: boolean }) {
  return (
    <div className="flex items-end gap-[3px] h-5">
      {[0.5, 0.9, 0.6, 1, 0.4, 0.8, 0.5].map((scale, i) => (
        <div
          key={i}
          className="w-[3px] rounded-full bg-primary"
          style={{
            height: `${scale * 100}%`,
            animation: active ? `wave-bar ${0.7 + i * 0.1}s ease-in-out infinite` : "none",
            animationDelay: `${i * 0.08}s`,
          }}
        />
      ))}
    </div>
  );
}

export default function Home() {
  const [url, setUrl] = useState("");
  const [useClone, setUseClone] = useState(false);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [taskData, setTaskData] = useState<TaskResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const resultsRef = useRef<HTMLDivElement>(null);

  const featuresReveal = useScrollReveal();
  const pricingReveal = useScrollReveal();

  const stopPolling = useCallback(() => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
  }, []);

  const pollTask = useCallback((id: string) => {
    stopPolling();
    const pollOnce = async () => {
      try {
        const resp = await fetch(`${API_BASE}/api/tasks/${id}`);
        if (!resp.ok) return;
        const data: TaskResponse = await resp.json();
        setTaskData(data);
        if (data.status === "done" || data.status === "failed") stopPolling();
      } catch { /* keep polling */ }
    };
    // 立即执行一次再轮询——避免首次回调前出现 3s 空窗
    pollOnce();
    pollRef.current = setInterval(pollOnce, 3000);
  }, [stopPolling]);

  useEffect(() => { return () => stopPolling(); }, [stopPolling]);

  useEffect(() => {
    if ((submitting || taskId) && resultsRef.current) {
      setTimeout(() => resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 300);
    }
  }, [submitting, taskId, taskData?.status]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!url.trim()) return;
    setSubmitting(true); setError(null); setTaskData(null);
    try {
      const resp = await fetch(`${API_BASE}/api/tasks`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: url.trim(), use_clone: useClone }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `请求失败 (${resp.status})`);
      }
      const data: { task_id: string; status: string; url: string } = await resp.json();
      setTaskId(data.task_id);
      // POST 响应只含 task_id/status/url——立即装填 placeholder 避免空窗期 UI 闪烁
      setTaskData({
        task_id: data.task_id,
        status: "queued" as TaskStatus,
        url: url.trim(),
        duration_sec: null,
        segments_count: null,
        output_video: null,
        output_srt: null,
        error: null,
        stage_timings: {},
        created_at: Date.now() / 1000,
        updated_at: Date.now() / 1000,
      });
      pollTask(data.task_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "未知错误");
    } finally { setSubmitting(false); }
  };

  const handleReset = () => {
    stopPolling(); setTaskId(null); setTaskData(null); setUrl(""); setError(null);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const currentStageIndex = taskData ? getStageIndex(taskData.status) : 0;
  const isProcessing = !!taskData && taskData.status !== "done" && taskData.status !== "failed";
  const isDone = taskData?.status === "done";
  const isFailed = taskData?.status === "failed";

  const videoUrl = taskData?.output_video ? `${API_BASE}${taskData.output_video}` : null;
  const srtUrl = taskData?.output_srt ? `${API_BASE}${taskData.output_srt}` : null;

  const progressPercent = isProcessing ? Math.round((currentStageIndex / STAGES.length) * 100) : isDone ? 100 : 0;
  const urlActive = url.trim().length > 0;
  const showResults = submitting || !!taskId;

  return (
    <>
      <nav className="fixed top-0 left-0 right-0 z-40 bg-white/80 dark:bg-zinc-950/80 backdrop-blur-xl border-b border-zinc-200/60 dark:border-zinc-800/60">
        <div className="max-w-6xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Logo className="w-8 h-8" />
            <span className="text-[15px] font-bold tracking-tight text-zinc-900 dark:text-zinc-100">dubbridge</span>
          </div>
          <div className="flex items-center gap-5">
            <a href="#features" className="text-zinc-500 dark:text-zinc-400 text-[13px] hover:text-zinc-900 dark:hover:text-zinc-100 transition-colors">功能</a>
            <a href="#pricing" className="text-zinc-500 dark:text-zinc-400 text-[13px] hover:text-zinc-900 dark:hover:text-zinc-100 transition-colors">定价</a>
            <button className="text-[13px] font-medium text-white bg-zinc-900 dark:bg-primary hover:bg-zinc-800 dark:hover:bg-primary/90 transition-colors px-4 py-2 rounded-lg">
              登录
            </button>
          </div>
        </div>
      </nav>

      <main className="flex-1 pt-16">
        <section className="relative min-h-[90vh] flex items-center overflow-hidden">
          <div className="absolute top-1/3 right-0 w-[600px] h-[600px] rounded-full" style={{ background: "radial-gradient(ellipse, rgba(79,70,229,0.06) 0%, transparent 70%)" }} />

          <div className="absolute right-8 top-1/2 -translate-y-1/2 w-[380px] h-[380px] pointer-events-none hidden lg:block">
            <AudioVisualizer active={urlActive || isProcessing} />
          </div>

          <div className="max-w-6xl mx-auto px-6 w-full relative">
            <div className="max-w-2xl pt-8">
              <div className="flex items-center gap-3 mb-8 animate-fade-in">
                <span className="text-primary text-[11px] font-semibold tracking-[0.2em] uppercase bg-primary/5 px-3 py-1 rounded-full">AI Video Dubbing</span>
              </div>

              <h1 className="text-[48px] sm:text-[64px] font-extrabold tracking-[-0.03em] leading-[1.05] mb-6">
                <BlurRevealText text="让视频" delay={0.3} as="span" />
                <br />
                <BlurRevealText text="说你的语言" gradient delay={0.5} as="span" />
              </h1>

              <p className="text-zinc-500 dark:text-zinc-400 text-[17px] leading-relaxed max-w-lg mb-10 animate-fade-in-up" style={{ animationDelay: "0.4s" }}>
                输入英文 YouTube 链接，自动生成时序对齐的中文配音。
                <span className="text-zinc-400 dark:text-zinc-500"> 不是简单翻译——是贴合原视频节奏的真配音。</span>
              </p>
            </div>

            <div className="max-w-xl animate-fade-in-up" style={{ animationDelay: "0.5s" }}>
              <form onSubmit={handleSubmit}>
                <div className="bg-white dark:bg-zinc-900 rounded-2xl shadow-lg shadow-zinc-200/50 dark:shadow-zinc-950/50 border border-zinc-200/60 dark:border-zinc-800/60 p-1.5 focus-within:border-primary/30 focus-within:shadow-primary/10 transition-all">
                  <div className="relative">
                    <div className="flex items-center">
                      {urlActive && (
                        <div className="pl-5 flex-shrink-0">
                          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" className="text-red-500"><rect x="2" y="4" width="20" height="16" rx="3" stroke="currentColor" strokeWidth="2"/><polygon points="10,9 16,12 10,15" fill="currentColor"/></svg>
                        </div>
                      )}
                      <input
                        type="url"
                        value={url}
                        onChange={(e) => setUrl(e.target.value)}
                        placeholder="粘贴 YouTube 视频链接..."
                        disabled={isProcessing || submitting}
                        className="w-full bg-transparent px-5 py-4 text-zinc-900 dark:text-zinc-100 text-[15px] placeholder:text-zinc-400 focus:outline-none disabled:opacity-50"
                      />
                    </div>
                    <div className="flex items-center justify-between px-5 pb-4 gap-4">
                      <ToggleSwitch
                        checked={useClone}
                        onChange={setUseClone}
                        disabled={isProcessing}
                        label="保留原声线"
                      />
                      <button
                        type="submit"
                        disabled={!url.trim() || submitting || isProcessing}
                        className="flex items-center gap-2 px-5 py-2.5 rounded-xl text-[13px] font-semibold bg-primary text-white hover:bg-primary/90 disabled:bg-zinc-100 dark:disabled:bg-zinc-800 disabled:text-zinc-400 disabled:cursor-not-allowed transition-all shadow-sm"
                      >
                        {submitting ? (
                          <><span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" /> 处理中</>
                        ) : (
                          <>开始配音 →</>
                        )}
                      </button>
                    </div>
                  </div>
                </div>
              </form>

              {urlActive && !taskId && <YouTubePreview url={url} />}

              {error && (
                <div className="mt-5 flex items-center gap-2.5 text-destructive text-[13px] animate-fade-in-up bg-white dark:bg-zinc-900 rounded-xl px-4 py-3 border border-destructive/20 shadow-sm">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><circle cx="12" cy="12" r="10" /><line x1="12" y1="8" x2="12" y2="12" /><line x1="12" y1="16" x2="12.01" y2="16" /></svg>
                  {error}
                </div>
              )}
            </div>

            <div className="mt-12 max-w-2xl animate-fade-in-up" style={{ animationDelay: "0.6s" }}>
              <div className="stats-block rounded-2xl p-8 sm:p-10">
                <div className="relative z-10 flex flex-col sm:flex-row items-start sm:items-center gap-8 sm:gap-12">
                  {[
                    { icon: Clock, prefix: "~", end: 10, suffix: "min", label: "处理1小时视频" },
                    { icon: DollarSign, prefix: "$", end: 2.5, suffix: "", decimals: 1, label: "每小时视频成本" },
                    { icon: TrendingDown, prefix: "", end: 0, suffix: "", label: "同类产品定价", custom: "1/7" },
                  ].map((stat) => {
                    const IconComp = stat.icon;
                    return (
                      <div key={stat.label} className="flex items-center gap-4">
                        <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center flex-shrink-0">
                          <IconComp className="w-5 h-5 text-primary" />
                        </div>
                        <div>
                          <div className="text-white text-[24px] font-extrabold font-mono tracking-tight">
                            {stat.custom ? (
                              stat.custom
                            ) : (
                              <CountUp
                                end={stat.end}
                                prefix={stat.prefix}
                                suffix={stat.suffix}
                                decimals={stat.decimals ?? 0}
                                duration={1.5}
                              />
                            )}
                          </div>
                          <div className="text-zinc-400 text-[12px] mt-0.5">{stat.label}</div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        </section>

        <section
          id="features"
          ref={featuresReveal.ref}
          className={`py-24 bg-zinc-50/50 dark:bg-zinc-900/50 ${featuresReveal.isVisible ? "sr-visible" : "sr-hidden"}`}
        >
          <div className="max-w-6xl mx-auto px-6">
            <div className="mb-16">
              <span className="text-primary text-[11px] font-semibold tracking-[0.2em] uppercase">Features</span>
              <h2 className="text-3xl sm:text-4xl font-extrabold tracking-tight mt-3 text-zinc-900 dark:text-zinc-100">
                不止翻译，<span className="text-primary">是配音</span>
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
              {[
                { title: "时序对齐", desc: "主动控制译文长度，音频拉伸填充间隙，让中文配音贴合原视频节奏", iconName: "ArrowLeftRight" },
                { title: "声线克隆", desc: "提取原讲师声线特征，合成中文时保留音色辨识度", iconName: "AudioWaveform" },
                { title: "术语保护", desc: "代码、函数名、命令行原样保留，避免错误翻译破坏含义", iconName: "Code2" },
                { title: "双语字幕", desc: "自动生成英中双语 SRT，可直接烧录或外挂播放", iconName: "Subtitles" },
              ].map((f, i) => {
                const IconComp = FEATURE_ICONS[f.iconName];
                return (
                  <div
                    key={f.title}
                    className="group bg-white dark:bg-zinc-900 rounded-2xl p-6 border border-zinc-100 dark:border-zinc-800 hover:border-primary/20 dark:hover:border-primary/30 hover:shadow-lg hover:shadow-primary/5 transition-all"
                    style={{ transitionDelay: `${i * 80}ms` }}
                  >
                    <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center mb-4 group-hover:scale-110 group-hover:rotate-3 transition-transform">
                      {IconComp && <IconComp className="w-5 h-5 text-primary" />}
                    </div>
                    <h3 className="text-[15px] font-bold text-zinc-900 dark:text-zinc-100 mb-2">{f.title}</h3>
                    <p className="text-zinc-500 dark:text-zinc-400 text-[13px] leading-relaxed">{f.desc}</p>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        <section
          id="pricing"
          ref={pricingReveal.ref}
          className={`py-24 ${pricingReveal.isVisible ? "sr-visible" : "sr-hidden"}`}
        >
          <div className="max-w-6xl mx-auto px-6">
            <div className="mb-16">
              <span className="text-primary text-[11px] font-semibold tracking-[0.2em] uppercase">Pricing</span>
              <h2 className="text-3xl sm:text-4xl font-extrabold tracking-tight mt-3 text-zinc-900 dark:text-zinc-100">
                简单定价，<span className="text-primary">按需付费</span>
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-5 max-w-3xl">
              {[
                { name: "体验", credits: 3, price: "免费", unit: "", desc: "新用户赠 3 积分", cta: "免费开始", highlight: false },
                { name: "标准", credits: 30, price: "¥29", unit: "/月", desc: "约 3 小时视频", cta: "订阅", highlight: true },
                { name: "专业", credits: 120, price: "¥99", unit: "/月", desc: "约 12 小时视频", cta: "订阅", highlight: false },
              ].map((plan) => (
                <div
                  key={plan.name}
                  className={`relative bg-white dark:bg-zinc-900 rounded-2xl p-7 flex flex-col border transition-all ${
                    plan.highlight
                      ? "border-primary/40 shadow-lg shadow-primary/10 scale-[1.02]"
                      : "border-zinc-200 dark:border-zinc-800"
                  }`}
                >
                  {plan.highlight && (
                    <span className="absolute -top-3 left-1/2 -translate-x-1/2 bg-primary text-white text-[10px] font-bold px-2.5 py-0.5 rounded-full shadow-sm">
                      推荐
                    </span>
                  )}
                  <h3 className="text-[15px] font-bold text-zinc-900 dark:text-zinc-100 mb-1">{plan.name}</h3>
                  <p className="text-zinc-400 dark:text-zinc-500 text-[12px] mb-5">{plan.desc}</p>
                  <div className="mb-6">
                    <span className="text-3xl font-extrabold font-mono text-zinc-900 dark:text-zinc-100">{plan.price}</span>
                    <span className="text-zinc-400 dark:text-zinc-500 text-[13px]">{plan.unit}</span>
                  </div>
                  <div className="text-zinc-400 dark:text-zinc-500 text-[12px] mb-6">{plan.credits} 积分</div>
                  <button className={`mt-auto py-2.5 rounded-xl text-[13px] font-semibold transition-all ${
                    plan.highlight
                      ? "bg-primary text-white hover:bg-primary/90 shadow-sm"
                      : "border border-zinc-200 dark:border-zinc-700 hover:border-primary/30 dark:hover:border-primary/30 text-zinc-900 dark:text-zinc-100"
                  }`}>
                    {plan.cta}
                  </button>
                </div>
              ))}
            </div>
          </div>
        </section>

        {showResults && (
          <section ref={resultsRef} className="py-24 bg-zinc-50/50 dark:bg-zinc-900/50 animate-fade-in-up">
            <div className="max-w-xl mx-auto px-6">
              <div className="bg-white dark:bg-zinc-900 rounded-2xl p-8 shadow-sm border border-zinc-100 dark:border-zinc-800">
                {submitting && !taskData ? (
                  <div className="flex flex-col items-center justify-center py-12">
                    <div className="w-10 h-10 border-[3px] border-primary/20 border-t-primary rounded-full animate-spin mb-5" />
                    <span className="text-[15px] font-bold text-zinc-900 dark:text-zinc-100 mb-1">正在提交任务</span>
                    <span className="text-zinc-400 text-[13px]">正在连接服务器，请稍候...</span>
                  </div>
                ) : (
                <>
                <div className="flex items-center justify-between mb-6">
                  <div className="flex items-center gap-3">
                    <WaveBars active={isProcessing} />
                    <span className="text-[15px] font-bold text-zinc-900 dark:text-zinc-100">
                      {isDone ? "配音完成" : isFailed ? "处理失败" : "正在处理"}
                    </span>
                  </div>
                  {isProcessing && taskData?.duration_sec && (
                    <span className="text-[11px] text-zinc-400 font-mono">
                      {formatTime(taskData.duration_sec)}{taskData.segments_count ? ` · ${taskData.segments_count} 句` : ""}
                    </span>
                  )}
                </div>

                <div className="flex gap-1 mb-8">
                  {STAGES.map((stage, i) => {
                    const done = currentStageIndex > stage.index;
                    const active = currentStageIndex === stage.index;
                    return (
                      <div
                        key={stage.key}
                        className={`flex-1 h-2 rounded-full transition-all duration-500 ${
                          done
                            ? "bg-primary"
                            : active
                            ? "bg-primary/60 animate-pulse"
                            : "bg-zinc-100 dark:bg-zinc-800"
                        }`}
                      />
                    );
                  })}
                </div>

                <div className="space-y-0 mb-8">
                  {STAGES.map((stage) => {
                    const done = currentStageIndex > stage.index;
                    const active = currentStageIndex === stage.index;
                    return (
                      <div key={stage.key} className={`flex items-center gap-4 py-3 border-b border-zinc-100 dark:border-zinc-800 last:border-0 transition-opacity ${done ? "opacity-40" : active ? "opacity-100" : "opacity-25"}`}>
                        <div className="w-6 flex-shrink-0 flex justify-center">
                          {done && <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" className="text-primary"><polyline points="20 6 9 17 4 12" /></svg>}
                          {active && <div className="w-2.5 h-2.5 rounded-full bg-primary animate-pulse-dot" />}
                          {!done && !active && <div className="w-1.5 h-1.5 rounded-full bg-zinc-300 dark:bg-zinc-600" />}
                        </div>
                        <span className={`text-[14px] flex-1 ${active ? "text-zinc-900 dark:text-zinc-100 font-semibold" : done ? "text-zinc-400 dark:text-zinc-500 line-through" : "text-zinc-300 dark:text-zinc-600"}`}>{stage.label}</span>
                        <span className="text-[10px] font-mono text-zinc-300 dark:text-zinc-600 tracking-wider">{stage.labelEn}</span>
                      </div>
                    );
                  })}
                </div>

                {isFailed && (
                  <div className="bg-red-50 dark:bg-red-950/30 rounded-xl border border-red-100 dark:border-red-900/50 px-5 py-4 mb-6">
                    <p className="text-destructive text-[14px] font-semibold mb-1">处理失败</p>
                    {taskData?.error && <p className="text-red-500/70 dark:text-red-400/70 text-[12px]">{taskData.error}</p>}
                    <button onClick={handleReset} className="mt-3 flex items-center gap-1.5 text-[12px] text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100 transition-colors">
                      <RotateCcw className="w-3 h-3" /> 重新开始
                    </button>
                  </div>
                )}

                {isDone && videoUrl && (
                  <div className="animate-fade-in-up">
                    <div className="rounded-xl overflow-hidden border border-zinc-200 dark:border-zinc-700 bg-zinc-900 mb-6">
                      <video src={videoUrl} controls className="w-full" style={{ aspectRatio: "16/9" }} />
                    </div>
                    <div className="flex items-center gap-6 mb-6">
                      <a href={videoUrl} download className="flex items-center gap-2 text-[14px] font-semibold text-primary hover:text-primary/80 transition-colors">
                        <Download className="w-3.5 h-3.5" />
                        下载视频
                      </a>
                      {srtUrl && (
                        <a href={srtUrl} download className="flex items-center gap-2 text-[13px] text-zinc-500 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100 transition-colors">
                          <FileText className="w-3.5 h-3.5" />
                          下载字幕
                        </a>
                      )}
                      <button onClick={handleReset} className="flex items-center gap-1.5 text-[13px] text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100 transition-colors ml-auto">
                        <RotateCcw className="w-3 h-3" /> 新任务
                      </button>
                    </div>
                    {taskData?.stage_timings && Object.keys(taskData.stage_timings).length > 0 && (
                      <div className="border-t border-zinc-100 dark:border-zinc-800 pt-5">
                        <p className="text-[10px] text-zinc-400 tracking-[0.2em] uppercase mb-3">处理耗时</p>
                        <div className="space-y-2">
                          {Object.entries(taskData.stage_timings).map(([stage, dur]) => {
                            const maxDur = Math.max(...Object.values(taskData.stage_timings));
                            const widthPct = maxDur > 0 ? (dur / maxDur) * 100 : 0;
                            return (
                              <div key={stage} className="flex items-center gap-3">
                                <span className="text-[12px] text-zinc-500 dark:text-zinc-400 w-16 flex-shrink-0">{stage}</span>
                                <div className="flex-1 h-2 bg-zinc-100 dark:bg-zinc-800 rounded-full overflow-hidden">
                                  <div className="h-full bg-primary/60 rounded-full transition-all duration-700" style={{ width: `${widthPct}%` }} />
                                </div>
                                <span className="text-[12px] text-zinc-700 dark:text-zinc-300 font-mono w-16 text-right">{formatTime(dur)}</span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )}
                </>
                )}
              </div>
            </div>
          </section>
        )}

        <footer className="border-t border-zinc-200/60 dark:border-zinc-800/60 bg-white dark:bg-zinc-950">
          <div className="max-w-6xl mx-auto px-6 py-12">
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-6">
              <div>
                <div className="flex items-center gap-2.5 mb-2">
                  <Logo className="w-5 h-5" />
                  <span className="text-[13px] font-bold text-zinc-900 dark:text-zinc-100">dubbridge</span>
                </div>
                <p className="text-zinc-400 dark:text-zinc-500 text-[11px]">让视频说你的语言</p>
              </div>
              <div className="flex items-center gap-6 text-zinc-400 dark:text-zinc-500 text-[12px]">
                <span className="hover:text-zinc-900 dark:hover:text-zinc-100 transition-colors cursor-pointer">关于</span>
                <span className="hover:text-zinc-900 dark:hover:text-zinc-100 transition-colors cursor-pointer">隐私政策</span>
                <span className="hover:text-zinc-900 dark:hover:text-zinc-100 transition-colors cursor-pointer">服务条款</span>
                <span>仅供学习 · 请遵守原作版权</span>
              </div>
            </div>
          </div>
        </footer>
      </main>
    </>
  );
}
