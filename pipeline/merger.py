"""Sentence merger — combine Whisper segments into complete sentences.

Whisper's VAD-based segmentation often splits a single sentence across
multiple segments. This causes downstream issues: each fragment gets
translated and TTS'd independently, then force-fit into a narrow time slot,
resulting in truncated audio and inconsistent speech speed.

By merging fragments into complete sentences BEFORE translation, we:
1. Give the translator full sentence context → better translation
2. Give TTS a complete sentence → natural prosody, no mid-sentence cutoff
3. Give the aligner a larger time slot → stretch ratio closer to 1.0
"""

from __future__ import annotations

import logging

from core.models import Segment, SegmentWord

logger = logging.getLogger(__name__)

MAX_MERGE_DURATION = 30.0
GAP_THRESHOLD = 1.5
SENTENCE_ENDINGS = (".", "?", "!", "。", "？", "！")


def merge_into_sentences(segments: list[Segment]) -> list[Segment]:
    """Merge Whisper segments into complete sentences.

    A sentence boundary is detected when either:
    - The segment text ends with a sentence-ending punctuation, OR
    - The gap to the next segment exceeds GAP_THRESHOLD seconds

    Merged segments are also capped at MAX_MERGE_DURATION to avoid
    creating overly long slots that would be hard to align.

    Returns a new list of Segment objects with merged text and timing.
    """
    if not segments:
        return []

    merged: list[Segment] = []
    group: list[Segment] = [segments[0]]

    for i in range(1, len(segments)):
        prev = segments[i - 1]
        curr = segments[i]

        group_dur = curr.end - group[0].start
        gap = curr.start - prev.end
        prev_ends_sentence = prev.text_en.rstrip().endswith(SENTENCE_ENDINGS)

        should_break = (
            prev_ends_sentence
            or gap > GAP_THRESHOLD
            or group_dur > MAX_MERGE_DURATION
        )

        if should_break:
            merged.append(_merge_group(group, len(merged)))
            group = [curr]
        else:
            group.append(curr)

    if group:
        merged.append(_merge_group(group, len(merged)))

    logger.info(
        "Merged %d raw segments → %d sentence segments "
        "(avg %.1f raw per sentence, avg %.1fs per sentence)",
        len(segments),
        len(merged),
        len(segments) / max(len(merged), 1),
        sum(s.duration for s in merged) / max(len(merged), 1),
    )
    return merged


def _merge_group(group: list[Segment], new_idx: int) -> Segment:
    """Merge a group of consecutive segments into one."""
    merged_text = " ".join(s.text_en.strip() for s in group if s.text_en.strip())
    merged_words: list[SegmentWord] = []
    for s in group:
        merged_words.extend(s.words)

    return Segment(
        idx=new_idx,
        start=group[0].start,
        end=group[-1].end,
        text_en=merged_text,
        words=merged_words,
    )
