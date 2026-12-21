"""The offline site review: one reading of every visible curated site (orchestrator decision O31 of
2026-12-21 under owner decision D160).

A spot check of 60 random sites found an error or a gap at 44 of them. Before a repair lane runs, one
agent reads each site's whole record - text, card, picture, fields - against the sources on disk and
answers every aspect. The findings choose which lane works on which site and are half of the goal's
ledger (`scripts/remediation/goal_status.py`); they write nothing to production.

* `questions.py` - the aspects, the closed lists, the question's text and the machine checks of an
  answer;
* `packet.py` - what one question shows: the record and what is on disk about it;
* `run.py` - the commands, from the production read to the lists for the lanes.
"""
