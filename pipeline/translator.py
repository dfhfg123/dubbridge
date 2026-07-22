"""Stage 3: Translation with isochrony-aware length control.

Injects target character count into the LLM prompt so translations
match the time slot duration, reducing downstream TTS stretch needs.

This is the "assign length control to NMT, not TTS" approach from
VideoDubber (AAAI 2023) — the single most effective lever for
consistent speech speed in automatic dubbing.
"""

from __future__ import annotations

import logging

from openai import AsyncOpenAI

from core.models import Segment

logger = logging.getLogger(__name__)

CHARS_PER_SEC = 5.0
LENGTH_TOLERANCE = 0.15

TRANSLATION_SYSTEM_PROMPT = """你将英文教学视频片段翻译为中文。请遵守以下规则：

1. 保留原文中所有代码、函数名、API、命令行参数、文件路径原样不译。
   例: "call handleClick()" → "调用 handleClick()"
2. 保留指示性短语与屏幕操作的对应关系，不要意译。
   例: "click here" → "点击这里"（不要译为"选择此处"）
3. 清理讲师的口头填充词（uh, um, you know, like）不译。
4. 术语首次出现时可附英文原文: "回调(callback)"
5. 不要把屏幕上可见的代码标识符翻译成中文。
6. 保持教学语气自然流畅，不要机翻感。
7. 输出纯译文，不要解释，不要加引号，不要加前缀。

**长度约束（重要）**：这段解说对应视频中 {slot_duration} 秒的画面。
中文朗读速度约 5 字/秒，请将译文控制在 {target_chars} 字左右（允许±15%）。
如果原文信息量大，可适当精简非核心修饰词；如果原文简短，可保持自然长度。
始终优先保证核心信息准确，其次才是长度约束。"""

RETRANSLATE_PROMPT_TEMPLATE = """将以下英文翻译为中文，要求总字数不超过 {max_chars} 字（约 {target_seconds} 秒朗读时长）。
保持核心信息，可适当精简，但保留代码标识符和操作指示原样。

原文: {text_en}
译文:"""


class DeepSeekTranslator:
    """Translates English segments to Chinese with isochrony-aware length control."""

    def __init__(self, api_key: str, base_url: str, model: str):
        self.client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self.model = model

    async def translate(
        self, segments: list[Segment], glossary: dict[str, str] | None = None
    ) -> list[Segment]:
        """Translate all segments with length budget from segment duration."""
        logger.info("Translating %d segments with %s (length-controlled)",
                     len(segments), self.model)

        glossary_text = ""
        if glossary:
            glossary_text = "\n\n术语表:\n" + "\n".join(
                f"  {en} → {zh}" for en, zh in glossary.items()
            )

        in_range_count = 0
        for seg in segments:
            slot_dur = seg.duration
            target_chars = max(5, int(slot_dur * CHARS_PER_SEC))

            system_content = TRANSLATION_SYSTEM_PROMPT.format(
                slot_duration=round(slot_dur, 1),
                target_chars=target_chars,
            ) + glossary_text

            try:
                response = await self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_content},
                        {"role": "user", "content": seg.text_en},
                    ],
                    temperature=0.3,
                    max_tokens=1024,
                )
                seg.text_zh = response.choices[0].message.content.strip()

                zh_len = len(seg.text_zh)
                lo = int(target_chars * (1 - LENGTH_TOLERANCE))
                hi = int(target_chars * (1 + LENGTH_TOLERANCE))
                if lo <= zh_len <= hi:
                    in_range_count += 1

            except Exception as e:
                logger.error("Translation failed for segment %d: %s", seg.idx, e)
                if seg.text_en and len(seg.text_en) > 200:
                    seg.text_zh = seg.text_en[:200]
                else:
                    seg.text_zh = seg.text_en or "翻译失败"

        logger.info("Translation complete: %d/%d in target range (±%d%%)",
                     in_range_count, len(segments), int(LENGTH_TOLERANCE * 100))

        if segments:
            sample = segments[0]
            logger.info("Sample [seg %d]: '%.60s...' → '%.60s...' (%d chars, target %d)",
                        sample.idx, sample.text_en, sample.text_zh,
                        len(sample.text_zh), int(sample.duration * CHARS_PER_SEC))

        return segments

    async def retranslate_with_budget(
        self, segment: Segment, target_duration: float
    ) -> Segment:
        max_chars = int(target_duration * CHARS_PER_SEC)
        prompt = RETRANSLATE_PROMPT_TEMPLATE.format(
            max_chars=max_chars,
            target_seconds=target_duration,
            text_en=segment.text_en,
        )
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": TRANSLATION_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=1024,
            )
            segment.text_zh = response.choices[0].message.content.strip()
            segment.status = segment.status.__class__.OK
        except Exception as e:
            logger.error("Retranslation failed for segment %d: %s", segment.idx, e)
        return segment
