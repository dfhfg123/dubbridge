# 实现规划：教学视频跨语言配音 MVP

> 状态：草案 v1，待评审  
> 日期：2026-07-01  
> 范围：MVP（方案 A - Layer 1 基础对齐）  
> 场景：C 端个人用户输入英文 YouTube 教学视频 URL → 输出中文配音版 mp4 + 双语 SRT

---

## 1. 项目定位与边界

### 核心用户
英文水平受限、希望观看 YouTube 英文教学视频（编程/软件操作/算法讲解）的个人学习者。

### MVP 必须做到
1. 输入 YouTube URL，输出带中文配音的 mp4 下载链接
2. 中文配音与原视频屏幕时间轴对齐（Layer 1 同步）
3. 输出双语 SRT 字幕
4. 音色保留原讲师特征（voice cloning）
5. 1 小时内视频可在 ~10 分钟内完成处理

### MVP 不做
- 多语言扩展（先中英，后续可扩）
- 屏幕内容/代码块识别与术语强制保护（仅在 prompt 层做软提示）
- lip-sync（无口型动画）
- 浏览器插件（先做 Web app）
- 用户登录与计费（M0 跑通流程即可，M1 再加）

### 差异化定位
对标 HeyGen/Rask 的 **Audio Dubbing**（非 lip-sync）模式。它们在这层**不做时序对齐**——TTS 输出多长就多长，不管屏幕。我们的差异化是：**有 time-slot filling 对齐 + 翻译时长主动控制**。

---

## 2. 技术栈最终选型

| 层 | 组件 | 选型 | 理由 |
|---|---|---|---|
| ASR | 转写+词级时间戳 | **faster-whisper large-v3 + WhisperX** | 干净 narration 上 WER 4-5%，WhisperX 给 <100ms 词级对齐 |
| 翻译 | 英→中 | **DeepSeek-V4-Flash** (SiliconFlow) | 284B MoE/13B 激活，1M 上下文；$0.13/M input、$0.28/M output（比 V3 output 端便宜 3.5x）；用非思考模式 |
| TTS | 中文音色克隆 | **CosyVoice2-0.5B** (SiliconFlow) | Apache 2.0 商用清晰；中文 MOS 5.53；单人 narration 定位；150ms 流式利于段间衔接 |
| 时长预估 | 自研模块 | 规则 + 全文 TTS 预跑计时 | Layer 1 差异化核心 |
| 对齐 | 音频拉伸/填充 | **audiostretchy** + time-slot filling | `Edge-TTS-Subtitle-Dubbing` 仓库的成熟方案 |
| 下载 | YouTube 提取 | **yt-dlp** | 业界标准 |
| 编解码 | 音视频处理 | **FFmpeg** | 业界标准 |
| 后端 | API service | **FastAPI** | 与 .venv 中已装环境对齐 |
| 任务队列 | 异步处理 | **Celery + Redis** 或 **RQ** | 10 分钟级处理不能阻塞 HTTP |
| 配置/秘钥 | .env | 现有已配 BizyAir，**需新增 SiliconFlow key** |

### 否决记录
- ~~IndexTTS-2~~：原生 token 级时长控制是理想方案，但 SiliconFlow 已下架
- ~~MOSS-TTSD-v0.5~~：定位为双人对话，单人 narration 用错刀；单 session 960s 段间拼接风险
- ~~XTTS-v2~~：CPML 商用受限
- ~~F5-TTS~~：CC-BY-NC 4.0，非商用
- ~~ElevenLabs~~：英文质量更好但成本高 50x，中英对里我们重点是中文

---

## 3. Pipeline 总体架构

```
┌─────────────────────────────────────────────────────────────┐
│                    API / 任务编排层                          │
│  FastAPI + 任务队列（用户提交 URL → 返回 task_id）            │
└────────┬────────────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│  Stage 1: 下载                │  Stage 2: ASR                │
│  yt-dlp → mp4 + 16kHz WAV    │  faster-whisper large-v3     │
│                              │  + WhisperX 词级对齐          │
│  输出: video.mp4, audio.wav  │  输出: segments[]             │
│                              │  ({start, end, text_en, words})│
└──────────────────────────────┴──────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│  Stage 3: 翻译                │  Stage 4: ★时长预估★         │
│  DeepSeek-V3 API             │  估算中文 TTS 输出时长         │
│  prompt 注入术语保护           │  规则: ~3字/秒              │
│  分段翻译保留时间戳             │                              │
│                              │  对比原 segment 时长:         │
│  输出: segments[]             │   ±15%  → 直接 TTS          │
│  (加 text_zh)                 │   ±30%  → 重译约束长度      │
│                              │   >30%  → 标记，进拉伸流程    │
└──────────────────────────────┴──────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│  Stage 5: TTS                │  Stage 6: ★对齐★             │
│  CosyVoice2-0.5B API         │  time-slot filling           │
│  从视频提取 reference audio   │  每段填到原 segment 时长      │
│  分段合成，锁同音色            │  audiostretchy 拉伸          │
│                              │  限制 0.8x-1.3x              │
│  输出: audio_segments[]       │  段间填静音                  │
│                              │  总时长 = 原视频时长          │
│                              │  超限段回 Stage 4/3 重处理     │
└──────────────────────────────┴──────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│  Stage 7: 合成                │  Stage 8: 字幕               │
│  FFmpeg 合成                  │  双语 SRT（英上中下）        │
│  原视频 + 中文音轨             │  ASR 副产物，几乎零成本      │
│  可选保留原音 20% 做 ducking   │                              │
│                              │  可选烧入字幕                 │
│  输出: dubbed.mp4            │  输出: bilingual.srt         │
└──────────────────────────────┴──────────────────────────────┘
```

---

## 4. 模块设计与核心接口

### 4.1 数据模型（贯穿全 pipeline）

```python
# core/models.py
from pydantic import BaseModel

class SegmentWord(BaseModel):
    word: str
    start: float  # 秒
    end: float

class Segment(BaseModel):
    idx: int
    start: float  # 秒
    end: float
    text_en: str
    text_zh: str | None = None
    words: list[SegmentWord] = []
    #
    # 时长预估填充
    est_zh_duration: float | None = None  # 估算的 TTS 输出时长
    duration_ratio: float | None = None   # est_zh_duration / (end - start)
    status: str = "pending"  # pending|to_retranslate|to_stretch|ok

class PipelineResult(BaseModel):
    task_id: str
    source_url: str
    duration_sec: float
    segments: list[Segment]
    reference_audio_path: str | None = None
    output_video_path: str | None = None
    output_srt_path: str | None = None
```

### 4.2 各 Stage 模块接口

```python
# pipeline/fetcher.py
class VideoFetcher:
    async def fetch(self, url: str, task_id: str) -> tuple[str, str]:
        """返回 (video_path, audio_16k_wav_path)"""
        # yt-dlp 下载 mp4 + ffmpeg 提取 16kHz mono WAV

# pipeline/asr.py
class ASRTranscriber:
    async def transcribe(self, audio_path: str) -> list[Segment]:
        """返回带词级时间戳的 segments"""
        # faster-whisper large-v3 转 segment 级
        # WhisperX 补词级对齐

# pipeline/translator.py
class DeepSeekTranslator:
    async def translate(
        self, segments: list[Segment], glossary: dict[str, str] = None
    ) -> list[Segment]:
        """分段翻译，保留时间戳，注入术语保护 prompt"""

    async def retranslate_with_budget(
        self, segments: list[Segment], target_duration: float
    ) -> list[Segment]:
        """超出时长预算时，让 LLM 产出更紧凑的译文"""

# pipeline/duration_estimator.py  ★差异化核心
class DurationEstimator:
    DEFAULT_RATE = 3.0  # 中文 3 字/秒 (经验值，需 M0 实测校准)

    def estimate(self, segments: list[Segment]) -> list[Segment]:
        """估算 TTS 输出时长并打 status 标签"""

    async def calibrate_from_sample(
        self, samples: list[tuple[str, float]]
    ) -> float:
        """从实测样本校正字/秒速率"""

# pipeline/tts.py
class CosyVoiceTTS:
    def __init__(self, api_key: str):
        ...

    async def extract_reference(
        self, audio_path: str, segments: list[Segment]
    ) -> str:
        """从原视频挑干净 10-30s 人声段作为克隆参考"""
        # VAD + 能量阈值筛选

    async def synthesize(
        self, text: str, reference_audio: str
    ) -> bytes:
        """合成单段"""

    async def synthesize_batch(
        self, segments: list[Segment], reference_audio: str
    ) -> list[bytes]:
        """批量合成，锁同 reference"""

# pipeline/aligner.py  ★差异化核心
class AudioAligner:
    MIN_STRETCH = 0.8
    MAX_STRETCH = 1.3

    def align(
        self,
        audio_segments: list[bytes],
        segments: list[Segment],
        target_duration: float,
    ) -> bytes:
        """time-slot filling + audiostretchy 拉伸，输出完整音轨"""

# pipeline/composer.py
class VideoComposer:
    def compose(
        self,
        video_path: str,
        audio_track: bytes,
        keep_original_volume: float = 0.2,
    ) -> str:
        """FFmpeg 合成最终 mp4，可选 ducking"""

    def export_srt(self, segments: list[Segment], bilingual: bool = True) -> str:
        """生成 SRT 字幕文件"""
```

### 4.3 编排

```python
# core/orchestrator.py
class PipelineOrchestrator:
    def __init__(
        self,
        fetcher: VideoFetcher,
        asr: ASRTranscriber,
        translator: DeepSeekTranslator,
        estimator: DurationEstimator,
        tts: CosyVoiceTTS,
        aligner: AudioAligner,
        composer: VideoComposer,
    ): ...

    async def run(self, url: str, task_id: str) -> PipelineResult:
        video, audio = await self.fetcher.fetch(url, task_id)
        segments = await self.asr.transcribe(audio)
        segments = await self.translator.translate(segments)
        segments = self.estimator.estimate(segments)

        # 超预算段回炉重译
        overheavy = [s for s in segments if s.status == "to_retranslate"]
        if overheavy:
            for s in overheavy:
                await self.translator.retranslate_with_budget([s], s.end - s.start)
            self.estimator.estimate(segments)  # 重新预估

        ref = await self.tts.extract_reference(audio, segments)
        audio_segments = await self.tts.synthesize_batch(segments, ref)

        target_dur = await self._get_duration(video)
        track = self.aligner.align(audio_segments, segments, target_dur)

        out_video = self.composer.compose(video, track)
        out_srt = self.composer.export_srt(segments)
        return PipelineResult(...)
```

---

## 5. 目录结构

```
duanjuAgent/
├── IMPLEMENTATION_PLAN.md       ← 本文件
├── README.md                    ← 待写
├── pyproject.toml
├── .env                         ← 新增 SILICONFLOW_API_KEY, DEEPSEEK_API_KEY
├── .env.example
│
├── app/                         ← FastAPI 入口
│   ├── __init__.py
│   ├── main.py                  ← FastAPI app + 路由
│   ├── api/
│   │   ├── __init__.py
│   │   ├── routes.py            ← POST /tasks, GET /tasks/{id}
│   │   └── schemas.py           ← 请求/响应 schema
│   └── config.py                ← 读取 env
│
├── core/                        ← 业务模型与编排
│   ├── __init__.py
│   ├── models.py                ← Pydantic 数据模型
│   ├── orchestrator.py          ← Pipeline 编排
│   └── exceptions.py
│
├── pipeline/                    ← 各 Stage 实现
│   ├── __init__.py
│   ├── fetcher.py
│   ├── asr.py
│   ├── translator.py
│   ├── duration_estimator.py    ★ 差异化
│   ├── tts.py
│   ├── aligner.py               ★ 差异化
│   └── composer.py
│
├── workers/                     ← 异步任务
│   ├── __init__.py
│   ├── celery_app.py            ← 或 rq
│   └── tasks.py                 ← 调用 orchestrator.run
│
├── infra/                       ← 基础设施 / 存储
│   ├── __init__.py
│   ├── storage.py               ← 文件/对象存储抽象
│   └── queue.py
│
├── tests/
│   ├── __init__.py
│   ├── fixtures/                ← 测试视频/srt 样本
│   │   └── README.md            ← 列出 M0 基准测试视频
│   ├── unit/
│   │   ├── test_duration_estimator.py
│   │   ├── test_aligner.py
│   │   └── test_translator.py
│   ├── integration/
│   │   └── test_pipeline_e2e.py
│   └── golden/                  ← 黄金样本回归
│
├── scripts/
│   ├── calibrate_tts_rate.py    ← 校准中文字/秒速率
│   └── benchmark_pipeline.py    ← 端到端基准
│
└── outputs/                     ← .gitignored，运行产物
```

---

## 6. 实现里程碑

### M0 —— 骨架打通（1 周）
**目标**：用一个固定测试视频端到端跑通流程，证明各模块能串起来，不追求质量。

- [ ] 定义 `core/models.py` 数据结构
- [ ] `pipeline/fetcher.py`: yt-dlp 下载 + ffmpeg 提 WAV
- [ ] `pipeline/asr.py`: faster-whisper large-v3 + WhisperX 词级对齐
- [ ] `pipeline/translator.py`: DeepSeek-V3 单段翻译，prompt 注入术语保护
- [ ] `pipeline/tts.py`: CosyVoice2 API 调通，单段合成
- [ ] `pipeline/aligner.py`: time-slot filling + audiostretchy 最简实现
- [ ] `pipeline/composer.py`: FFmpeg 合成 mp4
- [ ] 完成度判定：取一个 3-5 分钟 YouTube 教学视频，跑通全流程，输出有中文音轨的 mp4（哪怕有错位、音色差）

**M0 验收标准**：能产出一个可播放的 mp4 + SRT。质量先不管。

### M1 —— ★时长预估 + 对齐打磨★（1-2 周）
**目标**：把 Layer 1 同步做到明显优于"无对齐"基线。

- [ ] `pipeline/duration_estimator.py`: 实现规则预估 + 状态打标
- [ ] `pipeline/tts.py`: reference audio 自动提取（VAD + 能量筛选）
- [ ] `pipeline/tts.py`: 批量合成锁同 reference，段间 crossfade
- [ ] `pipeline/aligner.py`: 完善 time-slot filling，处理超限段回流逻辑
- [ ] `scripts/calibrate_tts_rate.py`: 用 10 段样本实测，校准字/秒速率
- [ ] `pipeline/translator.py`: 实现 `retranslate_with_budget` 重译约束长度
- [ ] 翻译 prompt 工程优化（术语保护、指示性短语保留、disfluency 清理）

**M1 验收标准**：
- 1 小时视频处理 ≤ 10 分钟
- 主观听感：80% 以上段位无明显错位（人耳盲测）
- 音色一致性：相邻段无明显音色漂移

### M2 —— API 服务化（1 周）
**目标**：变成可调用服务，为前端/插件留接口。

- [ ] `app/main.py` FastAPI + 路由（POST /tasks, GET /tasks/{id}）
- [ ] `workers/` Celery/RQ 异步任务
- [ ] `infra/storage.py` 任务结果存储（本地 FS 起步，预留对象存储）
- [ ] 健康检查 / 状态轮询
- [ ] 简单错误重试

**M2 验收标准**：能从 HTTP 接口提交 URL，轮询拿到结果。

### M3 —— 质量回归与产品化准备（1 周）
- [ ] `tests/golden/` 黄金样本回归测试（5-10 个固定视频）
- [ ] `scripts/benchmark_pipeline.py` 端到端基准
- [ ] 成本/耗时统计上报
- [ ] 简易 Web 前端（URL 输入框 + 进度条 + 下载链接）

**M3 验收标准**：可邀请内测用户上手。

> **后续 v2 候选方向**（不在 MVP 范围，列在这里备忘）：
> - Layer 2 屏幕事件锚点对齐（帧差分检测 UI 操作）
> - 多语言扩展（切换至 Qwen2.5-Max + 多语 TTS）
> - 用户系统 + 积分/会员
> - 浏览器插件流式播放

---

## 7. 关键风险与对策

### P0 —— 时长预估准确性（最影响体验）
**风险**：中文译文通常比英文短 20-30%，TTS 输出会提前结束段位。预估错了导致大量段回炉重译，pipeline 延迟爆炸。

**对策**：
1. M0 阶段先用 `DEFAULT_RATE=3 字/秒` 跑通
2. M1 阶段用 `scripts/calibrate_tts_rate.py` 收集 10-20 段真实译文样本，TTS 空跑计时，拟合实际速率
3. 预留"全文 TTS 预跑计时"作为 fallback：每段先空跑 TTS 拿真实时长，再决定是否对齐——精度最高但成本 2x
4. 设置阈值上限：单次处理中超 30% 段需要回炉，直接降级用预跑计时路径

### P1 —— 参考音色提取质量
**风险**：CosyVoice2 克隆效果完全取决于 reference。教学视频含键盘声、鼠标声、屏幕共享提示音，直接取片会劣化克隆。

**对策**：
1. 用 WhisperX 的 word-level 时间戳定位纯人声段
2. 加 Silero VAD 二次过滤
3. 能量阈值筛选（避开静音和爆炸响段）
4. 挑出 10-30s 连续人声段
5. M1 阶段建一个"reference 质量 A/B 测试"脚本，对比不同筛选策略的克隆效果

### P2 —— 段间衔接突兀
**风险**：每段独立合成会有起止突兀。

**对策**：
1. 优先用 CosyVoice2 流式模式（150ms 首包）让相邻段共享 context
2. 混音层做 50-100ms crossfade
3. 段间填充静音时，用环境底噪而非纯静音（避免"死寂感"）

### P3 —— 成本失控
**风险**：DeepSeek-V3 重译循环、TTS 重复合成可能让成本翻倍。

**对策**：
1. 单视频设处理预算上限（如 2x 正常成本）
2. 重译/重合成次数限制（每段最多 1 次回炉）
3. 超预算时降级：跳过对齐直接 TTS 输出，标记为"低质量段"
4. M3 上报每视频实际成本

### 模型可用性风险
**风险**：SiliconFlow 平台模型可能再次下架（IndexTTS 已被下架的教训）。

**对策**：
1. TTS 层做接口抽象，CosyVoice2 不可用时切回 MOSS-TTSD-v0.5
2. 关键 API 加 fallback 列表
3. 监控模型状态，prompt 端做兼容

---

## 8. 测试策略

### 单元测试
- `test_duration_estimator`: 给定文本 + 字/秒速率，验证预估时长
- `test_aligner`: 给定音频段 + 目标时长，验证拉伸比例是否落限
- `test_translator`: 验证术语保护（代码块、函数名不被翻译）

### 集成测试
- `test_pipeline_e2e`: 用 fixture 中固定视频跑全流程，对比输出音轨时长 = 视频时长

### 黄金样本回归
`tests/goldon/` 放 5-10 个固定视频，每次重要改动跑回归：
- 检查音轨总时长误差 < 1%
- 检查段位错位率 < 20%
- 抽听 3 段主观评估

### M0 必备 fixtures
建议在 `tests/fixtures/` 放下列视频样本（用户挑选）：
1. 3-5 分钟纯讲解无操作（最简单）
2. 5 分钟讲解 + 鼠标点击（中难度）
3. 10 分钟编程教学 + 键盘输入（目标场景）

---

## 9. 成本预算（1 小时视频）

| 环节 | 成本 |
|---|---|
| yt-dlp 下载 | ~$0（带宽） |
| ASR (faster-whisper 自建, L4/A10G) | ~$0.1-0.2 GPU |
| 翻译 (DeepSeek-V3, ~10K tokens) | ~$0.0002 |
| 时长预估 (无 API 调用) | $0 |
| TTS (CosyVoice2, ~1 小时音频输出) | ~$2-3 (按硅基流动计费) |
| 对齐/合成 (CPU) | ~$0.1 |
| **合计** | **~$2.5-3.5 / 小时视频** |

对比 HeyGen Audio Dubbing（无对齐）约 $0.4/min = $24/小时，我们成本约 1/7。  
对比 Rask AI（带 lip-sync）约 $2.4-3/min = $144-180/小时，我们约 1/50。

定价空间：用户侧 $5-15/小时仍有可观毛利。

---

## 10. 待决策事项（已全部决策 ✅）

1. ✅ **测试视频**：已提供 3 个 YouTube 视频样本，见 `tests/fixtures/README.md`
2. ✅ **API key**：SiliconFlow key 已就绪（含 CosyVoice2 + DeepSeek-V4-Flash），配置写入 `.env`
3. ✅ **运行环境**：M0 本地 Mac 跑 faster-whisper（M 系列芯片可运行 large-v3）
4. ✅ **任务队列**：M0 用 FastAPI 内置 BackgroundTasks，不引 Celery/Redis
5. ✅ **存储方案**：M0 用本地文件系统 `outputs/`

### 模型最终选型确认
- 翻译：`deepseek-ai/DeepSeek-V4-Flash`（SiliconFlow 平台，284B MoE，1M 上下文，用非思考模式）
- TTS：`FunAudioLLM/CosyVoice2-0.5B`（SiliconFlow 平台，Apache 2.0，中文 MOS 5.53）
- 两个模型都走 SiliconFlow 单一平台，统一鉴权

### 安全提醒
- ⚠️ 真实 API key 已写入 `.env`（.gitignore 已忽略，不会提交）
- ⚠️ 对话中曾暴露过 API key，建议开发完成后在 SiliconFlow 后台轮换

---

## 附录 A：翻译 Prompt 注入参考

```
你将英文教学视频片段翻译为中文。请遵守：

1. 保留原文中所有代码、函数名、API、命令行参数、文件路径原样不译
   例: "call handleClick()" → "调用 handleClick()"
2. 保留指示性短语与屏幕操作的对应关系
   例: "click here" → "点击这里"（不要意译为"选择此处"）
3. 清理讲师的口头填充词（uh, um, you know, like）不译
4. 术语首次出现时可附英文原文: "回调(callback)"
5. 不要把屏幕上可见的代码标识符翻译成中文
6. 输出纯译文，不要解释

原文: {text_en}
译文:
```

约束长度版（用于时长超预算时）：

```
将以下英文翻译为中文，要求总字数不超过 {max_chars} 字（约 {target_seconds} 秒朗读）。
保持核心信息，可适当精简，但保留代码标识符和操作指示原样。

原文: {text_en}
译文:
```

---

## 附录 B：参考资源

- `Edge-TTS-Subtitle-Dubbing` (fr0stb1rd): time-slot filling 算法参考
- `audiostretchy` 库: 音频时长拉伸
- `Edge-TTS-Subtitle-Dubbing` README 的处理步骤
- SiliconFlow CosyVoice2-0.5B 文档: https://docs.siliconflow.com/cn/userguide/capabilities/text-to-speech
- DeepSeek API: https://api-docs.deepseek.com/
- Paper: "Duration Modeling of Neural TTS for Automatic Dubbing" (Amazon) — 时长控制理论参考
