"""Every verifier constant (VERIFIER_SPEC §10.1) in one place.

Env vars the verifier reads:
- here, at call time: LLM_PROVIDER, LLM_MODEL, LLM_API_KEY, EMBED_MODEL,
  EMBEDDING_API_KEY, GITHUB_TOKEN
- in shared/config.py, for the whole pipeline: JOBSTORE_URL, VERIFIER_SEED,
  VERIFIER_PORT, and the agent addresses (the Pitch and TTS agents are found by
  their seeds, or by PITCH_AGENT_ADDRESS / TTS_AGENT_ADDRESS when set there)
"""

from __future__ import annotations

TOP_K = 3  # evidence chunks per claim
FUZZ_THRESHOLD = 90  # rapidfuzz partial_ratio a quote must reach in its chunk
JUDGE_BATCH = 5  # claims per judge call
MAX_CLAIMS = 20  # per script
MAX_FIX_LOOPS = 1  # FixRequests per job
MAX_CONCURRENCY = 4  # LLM calls in flight at once
LLM_TIMEOUT_S = 30
QUOTE_MAX_WORDS = 40
RRF_K = 60  # reciprocal rank fusion constant

DEFAULT_EMBED_MODEL = "minishlab/potion-base-8M"  # local model2vec, ~30 MB
