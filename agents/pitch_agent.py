"""Pitch agent.

Draft mode (BriefReady): writes the script as {sentence_id, text} sized to
60 or 180 seconds (~150 words per minute), then sends DraftReady(version=1).

Fix mode (FixRequest): rewrites or drops only the failed sentences, then
sends DraftReady(version=2).

Owner: Agents engineer.
"""
