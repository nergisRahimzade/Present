"""uAgents message contracts shared by every agent.

Messages carry only a job_id and small fields. Large data (scraped text,
chunks, scripts, claims, reports) lives in the job store.

Owner: Integration lead. Agreed in the first 30 minutes; do not change after.
"""

from uagents import Model


class JobRequest(Model):
    job_id: str
    urls: list[str]
    length_sec: int  # 60 or 180
    audience: str  # "judges" | "investors"
    tone: str = ""  # "formal" | "informal" | "" (= formal for investors, informal for judges)


class BriefReady(Model):
    job_id: str


class DraftReady(Model):
    job_id: str
    version: int  # 1 = first draft, 2 = after fixes


class FixRequest(Model):
    job_id: str
    failed_claim_ids: list[str]


class Verified(Model):
    job_id: str
    score: float  # groundedness, 0-1
