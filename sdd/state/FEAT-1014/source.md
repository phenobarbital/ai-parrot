---
kind: inline
jira_key: null
fetched_at: 2026-12-11T18:45:18Z
summary_oneline: Evaluate whether GitHubReviewer + GitToolkit can work multi-repo, or run one GitToolkit instance per repository
---

# multirepo-git-toolkit-agent

Git Toolkit is used by GithubReviewer Agent to evaluate PRs and do code analysis and reviews, but is now working one repository at time, this proposal is for do a research evaluation about if Agent (and toolkit) is able to work multi-repo or, at least, launch different instances of git toolkit per repository and instruct the agent how to work with different repositories at the same time
