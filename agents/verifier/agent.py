"""Verifier agent: message handlers.

Receives DraftReady, runs the 5 verification layers, writes claims and
scores to the job store, then sends FixRequest to the Pitch agent (version 1
with failed claims) or Verified to the TTS agent.

Owner: Verifier lead.
"""
