---
kind: jira
jira_key: NAV-11019
fetched_at: 2026-12-22T22:23:08Z
summary_oneline: 'FieldSync Forms: New "Loop" question type (repeatable question groups)'
---

# NAV-11019 (Story, Medium, epic NAV-9503)

Add a new "Loop" question type to FieldSync forms, so a set of questions can be repeated as many times as needed without building multiple layers of conditional logic. This works like the "Survey Form" question in VisionIQ/Network Ninja.

**Example:** driver question "How many sales did you make?" (integer, e.g. 3). For each sale, the same set of questions is asked: "Which item was sold?", "Total sale value?".

**Acceptance criteria:**

* Form builder supports a new "Loop" question type that contains a group of child questions
* The loop can be driven in two ways: an integer answer that repeats the group that number of times, or an "Add response" button, so the rep repeats the group until there are no more responses
* Each repetition is saved as a separate, numbered entry linked to the same submission
* Reps can remove an entry added by mistake before submitting
* Required child questions are validated in every repetition
* Loop answers appear in form exports and reports, one row or column set per repetition

Attachments: a screenshot (51034) and a 93 s screen recording (51035) of a Network Ninja form. No comments, no linked issues.
