"""Job store API (FastAPI).

POST /jobs               create a job, send JobRequest to the Scraper
GET  /jobs/{id}          status, script, claims, scores, audio URL
GET  /jobs/{id}/events   agent events for the live view
POST /jobs/{id}/events   agents report status

Owner: Integration lead.
"""
