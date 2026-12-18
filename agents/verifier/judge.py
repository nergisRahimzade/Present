"""Layer 3: LLM judge with a forced quote.

Returns {verdict, quote, chunk_id, reasoning}; verdict is supported |
contradicted | not_enough_info, and quote must be copied exactly from the
evidence. Claims are judged in batches of 5.
"""
