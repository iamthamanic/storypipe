"""Deterministic speech alignment and viseme mapping package."""
from __future__ import annotations

from .asr import (
    MAPPER_VERSION as MAPPER_VERSION,
    WHISPER_COMPUTE_TYPE as WHISPER_COMPUTE_TYPE,
    WHISPER_DECODING as WHISPER_DECODING,
    WHISPER_THREADS as WHISPER_THREADS,
    WORD_RE as WORD_RE,
    _MODELS as _MODELS,
    aligner_identity as aligner_identity,
    is_english as is_english,
    norm as norm,
    pcm16k as pcm16k,
    tokens as tokens,
    transcribe as transcribe,
    whisper_model as whisper_model,
)
from .mapping import (
    NUM_RE as NUM_RE,
    _CONTRACTION_SUFFIX as _CONTRACTION_SUFFIX,
    _CONTRACTION_WHOLE as _CONTRACTION_WHOLE,
    _ONES as _ONES,
    _TENS as _TENS,
    _group_variants as _group_variants,
    align_line as align_line,
    group_match as group_match,
    map_words as map_words,
    normalize_recognised as normalize_recognised,
    number_words as number_words,
    rhubarb as rhubarb,
    token_variants as token_variants,
)
