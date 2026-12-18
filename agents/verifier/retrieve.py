"""Layer 2: evidence retrieval.

Hybrid search over the job's chunks: BM25 (rank_bm25) plus embedding cosine
similarity in numpy. Top 3 chunks per claim. No vector database.
"""
