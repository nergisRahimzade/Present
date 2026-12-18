"""Layer 5: scoring and the fix loop.

Confidence per claim from verdict, retrieval score and check results.
Groundedness = share of supported claims. One rewrite pass at most; on
version 2 only rewritten sentences are verified again.
"""
