---
kind: inline
jira_key: null
fetched_at: 2026-12-14T15:47:00Z
summary_oneline: GraphIndex attribute tree, temporal versioning and entity-crossing retrieval, with emails as use case
---

Owner request (conversation of 2026-12-14, translated from Spanish):

> 1. This can be an sdd-proposal about GraphIndex to have the whole attribute tree (not only who sends or who
>    receives, but subject, origin, etc.), plus a timestamp and versioning (for the "newest version wins" rule).
> 2. I understand it only works with Postgres; we would have to verify that it can also use the vectors with an
>    embedder of ai-parrot itself.
> 3. Would it be a tool or part of the GraphIndex toolkit, as you suggest?
> 4. (The GoogleEmbeddingModel bug goes to its own /sdd-brief. Nothing changes in navigator-plugins; its refactor
>    is a separate process in that repository.)

Earlier in the same conversation the owner set the storage split: emails and attachments go into GraphIndex, and
PDFs also go into PageIndex so that they can be navigated. The reference question is "all the emails where Steven
talked about Pokemon".
