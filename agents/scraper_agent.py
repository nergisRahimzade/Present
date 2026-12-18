"""Scraper + Cleaner agent.

Receives JobRequest on a REST endpoint, fetches each URL (GitHub API for
repos, httpx + trafilatura for pages), cleans and chunks the text, builds
the project brief (a chunk_id for every field), then sends BriefReady to
the Pitch agent.

Owner: Agents engineer.
"""
