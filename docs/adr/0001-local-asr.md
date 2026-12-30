# ADR 0001: Local media transcription

Date: 2026-12-25

## Context

Telegram exports and results are private. Transcription must work offline after installation and survive interruptions without modifying the exports.

## Decision

- Use local Faster Whisper Large V3 on CUDA, pinned to model revision `edaa852ec7e145841d8ffdb056a99866b5f0a478`. FP16 is the initial mode; there is no automatic CPU fallback. Installation requires network access; transcription does not.
- Discover nested exports and select media by message date. Resolve media paths within the source and do not write results into exports. Report unavailable files and unsupported data without message content.
- Save a separate versioned JSON result for each recording and use SQLite as the progress index. Resume skips only verified results for the same source and configuration; errors can be retried explicitly. Keep original message text and transcription separate.

## Consequences

Local weights, compatible CUDA/cuDNN, and storage for the model, index, and results are required. The index and results are private and stay on the owner's computer. See the [ASR instructions](../asr.md) for setup, operation, and recovery. The owner runs the full job on real exports.
