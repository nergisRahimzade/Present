"""Layer 1: claim extraction.

One LLM call with structured output splits each sentence into atomic claims
{claim_id, sentence_id, text, type}, typed numeric | tech | feature | qualitative.
"""
