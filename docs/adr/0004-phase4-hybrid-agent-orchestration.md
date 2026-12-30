# ADR 0004 — Hybrid 5-Agent AI Orchestration and Deterministic Fallback

- **Status:** Accepted (Phase 4)
- **Date:** 2026-12-30

## Decisions

1. **Shared provider-independent adapter (`packages/agents/adapters.py`):** Supports official `google-genai` (`GeminiModelAdapter`), OpenAI-compatible HTTP endpoints (`OpenAICompatibleModelAdapter`), and an honest `DisabledModelAdapter` when no credentials exist.
2. **Strict typed handoff envelopes & tool boundaries:** Rejects unknown fields, hallucinated evidence IDs, unregistered actions, and repair paths targeting `.github/workflows/`, `packages/policy/`, `policies/`, `tests/`, or `.impacttrace/`.
3. **Hard budgets:** 8 model calls, 3 probe rounds, 30k input / 4k output tokens, 6 extra scenario pairs, 20s per model call.
4. **No AI release authority:** Deterministic mandatory replay and R1–R8 rule evaluation execute independently even when AI is unavailable, timed out, or exhausted.
