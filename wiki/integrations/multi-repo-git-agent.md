---
title: Configure a Git agent for several repositories
summary: Step-by-step setup of one agent that works on several GitHub repositories, as a pull-request reviewer or as a custom agent.
---

# Configure a Git agent for several repositories

## Purpose

One agent can work on several GitHub repositories through a single
`GitToolkit`. You do not need one agent, one bot or one toolkit per repository.
There are two ways to set it up:

| You want | Use | Credentials |
|---|---|---|
| Pull requests of several repositories reviewed against Jira tickets, with webhooks, chat commands and scheduled reports | [`GitHubReviewer` with a watched list](#set-up-a-multi-repository-reviewer) | One token or GitHub App installation for all repositories |
| Your own agent that reads or writes several repositories on request | [`Agent` with a `GitToolkit` registry](#set-up-a-custom-multi-repository-agent) | One credential per repository, or one shared credential |

This page is the setup guide. For what the reviewer does once it runs (verdicts,
CI gate, report contents), see [GitHub reviewer](github-reviewer.md).

## Public API

- [`GitHubReviewer`](ref:parrot.bots.github_reviewer) — the reviewer agent.
  `repository` is the primary repository and `repositories` lists the others.
- [`GitToolkit`](ref:parrot_tools.gittoolkit) — the GitHub tools. Its
  `repositories` argument is a registry of alias to credential.
- [`RepositoryCredential`](ref:parrot_tools.gittoolkit) — one registry entry.

## Configuration & Parameters

### Set up a multi-repository reviewer

#### 1. Choose a credential that reaches every repository

The reviewer uses one credential for all the repositories it watches.

| Credential | Reaches | Settings |
|---|---|---|
| Classic PAT with `repo` (plus `admin:repo_hook` for automatic webhooks) | Every repository its owner can access, across organizations | `GITHUB_TOKEN` |
| Fine-grained PAT | Selected repositories of **one** user or organization | `GITHUB_TOKEN` |
| GitHub App | Repositories of **one** installation, so one user or organization | `GITHUB_AUTH_TYPE=github_app`, `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID`, and one of `GITHUB_APP_PRIVATE_KEY` or `GITHUB_APP_PRIVATE_KEY_PATH` |

A fine-grained PAT or an App needs these repository permissions:

- **Pull requests**: read and write, to post reviews and convert to draft.
- **Contents**: read, for file lookups and the optional local clone.
- **Actions** and **Commit statuses**: read, for the CI gate. An App should also
  have **Checks**: read, which a fine-grained PAT cannot hold.
- **Webhooks**: read and write, only for automatic webhook registration. With a
  PAT, its owner must also be an admin of each repository.

#### 2. Set the environment

```bash
# Repositories: the primary one, then the others.
GITHUB_REVIEW_REPOSITORY=acme/primary
GITHUB_REVIEW_REPOSITORIES=acme/second,acme/third

# Credential (PAT shown; see the table above for a GitHub App).
GITHUB_TOKEN=<token>

# Webhook: one endpoint and one secret for every repository.
GITHUB_REVIEW_WEBHOOK_PUBLIC_URL=https://parrot.example.com/api/v1/hooks/github
GITHUB_REVIEW_WEBHOOK_SECRET=<random secret>

# Jira and Telegram, shared by every repository.
GITHUB_REVIEW_JIRA_PROJECT=NAV
JIRA_INSTANCE=https://acme.atlassian.net
JIRA_USERNAME=<service account>
JIRA_API_TOKEN=<token>
GITHUB_REVIEW_TELEGRAM_CHAT_IDS=111111111
GITHUB_REVIEW_PUBLIC_CHANNEL_ID=-1001111111111
GITHUB_MANAGEMENT_TELEGRAM_CHAT_ID=-1002222222222
```

All other settings are listed in
[GitHub reviewer: Configuration](github-reviewer.md#configuration).

#### 3. Register the agent

`GitHubReviewer` does not read the `GITHUB_REVIEW_*` repository, webhook, Jira
project or chat settings by itself. A subclass passes them in. Save this as
`agents/github_reviewer_team.py` in your deployment:

```python
from typing import Any

from parrot.bots.github_reviewer import GitHubReviewer
from parrot.conf import (
    GITHUB_MANAGEMENT_TELEGRAM_CHAT_ID,
    GITHUB_REVIEW_JIRA_PROJECT,
    GITHUB_REVIEW_PUBLIC_CHANNEL_ID,
    GITHUB_REVIEW_REPOSITORIES,
    GITHUB_REVIEW_REPOSITORY,
    GITHUB_REVIEW_STALE_AFTER_HOURS,
    GITHUB_REVIEW_TELEGRAM_CHAT_IDS,
    GITHUB_REVIEW_WEBHOOK_PUBLIC_URL,
    GITHUB_REVIEW_WEBHOOK_SECRET,
)
from parrot.registry import register_agent


@register_agent(name="github_reviewer_team", at_startup=True)
class TeamReviewer(GitHubReviewer):
    """Review the pull requests of every repository this team owns."""

    agent_id: str = "github_reviewer_team"

    def __init__(self, **kwargs: Any) -> None:
        if not GITHUB_REVIEW_REPOSITORY:
            raise ValueError("Set GITHUB_REVIEW_REPOSITORY to the primary owner/name")
        # The setting is split on commas only, so drop stray spaces and empty entries.
        others = [slug.strip() for slug in GITHUB_REVIEW_REPOSITORIES if slug.strip()]
        # A fixed id makes the report schedule variables work (see Gotchas).
        kwargs.setdefault("chatbot_id", self.agent_id)
        kwargs.setdefault("repository", GITHUB_REVIEW_REPOSITORY)
        kwargs.setdefault("repositories", others)
        kwargs.setdefault("jira_project", GITHUB_REVIEW_JIRA_PROJECT)
        kwargs.setdefault("alert_chat_ids", GITHUB_REVIEW_TELEGRAM_CHAT_IDS)
        kwargs.setdefault("public_channel_id", GITHUB_REVIEW_PUBLIC_CHANNEL_ID)
        kwargs.setdefault("management_chat_id", GITHUB_MANAGEMENT_TELEGRAM_CHAT_ID)
        kwargs.setdefault("webhook_public_url", GITHUB_REVIEW_WEBHOOK_PUBLIC_URL)
        kwargs.setdefault("webhook_secret", GITHUB_REVIEW_WEBHOOK_SECRET)
        kwargs.setdefault("stale_after_hours", GITHUB_REVIEW_STALE_AFTER_HOURS)
        super().__init__(**kwargs)
```

If the deployment already has a reviewer subclass for one of these repositories,
replace it instead of adding a second one. Only one reviewer per process handles
the webhooks of a repository (see [Gotchas](#gotchas)).

#### 4. Register the webhook route

Call `setup_webhook_route()` in the synchronous part of the application setup,
before aiohttp freezes its router. One route serves every repository. If the app
uses `navigator-auth`, exclude the route: GitHub signs its deliveries and sends
no session or bearer token.

```python
from parrot.bots.github_reviewer import GitHubReviewer

github_hook = GitHubReviewer.setup_webhook_route(app)
auth.setup(app)
auth.add_exclude_list(github_hook.url)
```

This call is required. Without the route the agent claims no repository, so it
subscribes no webhook and ignores every delivery.

#### 5. Expose the agent on Telegram

Alerts and reports are sent through the agent's bot, so the agent needs an entry
in `integrations_bots.yaml`:

```yaml
agents:
  TeamReviewerBot:
    chatbot_id: github_reviewer_team
    welcome_message: "GitHub Reviewer is online."
```

#### 6. Optional: add codebase context

With `GITHUB_REVIEW_WIKI_ENABLED=true`, each repository gets its own local clone
and code wiki, and reviews receive context from the pull request's repository.
Check two settings when you watch several repositories:

- `GITHUB_REVIEW_CACHE_MAX_BYTES` (default 5 GiB) is one cap for all of them.
  That holds about four repositories the size of ai-parrot. Above the cap,
  repositories are evicted and cloned again.
- `GITHUB_REVIEW_CLONE_BRANCH` applies to all of them. Leave it unset unless
  every repository has a branch with that name.

#### 7. Check the setup

Start the application and look for one of these log lines per repository:

| Log line | Meaning |
|---|---|
| `webhook registered on acme/second -> https://...` | The webhook was created |
| `webhook already present on acme/second` | Nothing to do |
| `cannot manage webhooks on acme/second (...)` | The credential lacks the permission or the admin role. Fix it, or [add the webhook by hand](github-reviewer.md#github-webhook-setup) |
| `aiohttp route for GitHub deliveries is not registered` | Step 4 is missing |
| `watched repository acme/second is already claimed by agent ...` | Another reviewer in this process already handles it |

Then run a review that writes nothing to GitHub, once per repository:

```text
/pr_review acme/second#12 --dry-run
```

Finally, open or update a pull request in a non-primary repository. Under
**Settings → Webhooks → Recent Deliveries** in that repository, the delivery
should show response `202`.

### Set up a custom multi-repository agent

Use this when the agent is not a pull-request reviewer, or when repositories
need different credentials. Give `GitToolkit` a registry that maps a short alias
to each repository:

```python
from navconfig import config

from parrot.bots import Agent
from parrot_tools.gittoolkit import GitToolkit, RepositoryCredential


class ReadOnlyGitToolkit(GitToolkit):
    """GitToolkit without the tools that change GitHub or the local disk."""

    exclude_tools = (
        "add_pr_comment",
        "clone_repo",
        "convert_pr_to_draft",
        "create_pull_request",
        "ensure_webhook",
        "pull_repo",
        "submit_pr_review",
    )


git = ReadOnlyGitToolkit(
    repositories={
        "api": RepositoryCredential(
            repository="acme/api",
            default_branch="develop",
            github_token=config.get("ACME_GITHUB_TOKEN"),
        ),
        "web": RepositoryCredential(
            repository="globex/web",
            auth_type="github_app",
            app_id=config.getint("GLOBEX_APP_ID"),
            installation_id=config.getint("GLOBEX_INSTALLATION_ID"),
            private_key_path=config.get("GLOBEX_PRIVATE_KEY_PATH"),
        ),
    }
)

agent = Agent(
    name="RepoAssistant",
    llm="google",
    tools=[git],
    instructions=(
        "Answer questions about two GitHub repositories. "
        "Pass repository='api' for the backend (acme/api) "
        "and repository='web' for the frontend (globex/web). "
        "Always pass repository explicitly."
    ),
)
```

Call `await agent.configure()` before the first question. Keep the repository
list in `instructions`: the tool descriptions say that aliases exist but do not
name them, so the model cannot discover them.

#### How a `repository` value is resolved

| Tool call passes | Registry only | Registry plus `default_repository` and `github_token` |
|---|---|---|
| An alias, such as `api` | That entry's credential | That entry's credential |
| A registered slug, such as `acme/api` | That entry's credential | That entry's credential |
| Nothing | Error: a target repository is required | The default repository |
| Any other `owner/name` | Error: no credential | **The default credential** |

The last row is the important one. With a default credential, the model can reach
every repository that credential can reach, not only the registered ones. To
confine an agent to its registry, do not pass `github_token`, App credentials or
`default_repository` to `GitToolkit` itself.

To let an agent write, remove the needed tools from `exclude_tools` and list them
in `confirming_tools`, so a person approves each call. See
[HITL tool-call confirmation](hitl-confirmation.md).

### Reviewer with different credentials per repository

The reviewer has no settings for this. Use one of these options:

- **Separate processes.** Run one reviewer per credential. Subclasses in the same
  process are not enough, because `GITHUB_TOKEN` and the `GITHUB_APP_*` settings
  apply to the whole process.
- **Your own toolkit.** The reviewer adopts a `GitToolkit` that is already
  registered instead of building one. Pass it in the subclass, before
  `super().__init__(**kwargs)`:

  ```python
  kwargs.setdefault(
      "tools",
      [
          GitToolkit(
              default_repository="acme/primary",
              github_token=config.get("ACME_GITHUB_TOKEN"),
              repositories={
                  "web": RepositoryCredential(
                      repository="globex/web",
                      github_token=config.get("GLOBEX_GITHUB_TOKEN"),
                  ),
              },
          )
      ],
  )
  ```

  Use `GitToolkit` itself, not a subclass, or the reviewer builds its own. Each
  repository must also be in the watched list. No regression test covers this
  option for the reviewer, so check it with `--dry-run` in each repository first.

## Usage Examples

Reviewer commands take a URL, `owner/name#number`, or a bare number for the
primary repository:

```text
/review_pr 412
/review_pr acme/second#57
/pr_review https://github.com/acme/third/pull/9 NAV-8036 --dry-run
```

Custom agent, using the `agent` defined above:

```python
import asyncio


async def main() -> None:
    await agent.configure()
    response = await agent.ask("Which open pull requests in api and web touch authentication?")
    print(response.output)


asyncio.run(main())
```

## Gotchas

- **Spaces in `GITHUB_REVIEW_REPOSITORIES`.** The value is split on commas and
  not trimmed. Passed directly, `acme/second, acme/third` or a trailing comma
  raises `Invalid repository slug` and the agent does not start. The subclass
  above cleans the list.
- **Setting the variable alone does nothing.** The subclass must pass
  `repositories=`.
- **Registry slugs are case-sensitive.** Write them exactly as GitHub shows them.
  `Acme/API` does not match a registered `acme/api`, and falls back to the default
  credential or fails. The reviewer's watched list is not case-sensitive.
- **One reviewer per repository and process.** The first reviewer to start claims
  a repository's webhooks. A second one logs an `ERROR` and skips that repository,
  but still sends its scheduled reports, so the chat gets them twice.
- **Commands are limited to the watched list.** With two or more watched
  repositories, `/review_pr` and `/pr_review` refuse any other. With only one,
  they accept any repository the credential can reach.
- **Only reviews are pinned to a repository.** During a review the model gets
  nine read tools fixed to the pull request's repository. In ordinary chat with
  the same agent it has all `GitToolkit` tools, including write tools, for any
  repository the credential can reach. Limit who can talk to the bot and what the
  credential can do.
- **Wiki tools cover the primary repository only.** The other repositories get the
  context block in the prompt but no wiki or code-structure tools. Choose the
  repository with the most reviews as the primary.
- **Colliding names.** `acme-tools/service` and `acme/tools-service` cannot be
  watched together, because they share a cache directory name.
- **Reports multiply.** The stale, today's and weekly reports send one message per
  repository.
- **Report times need a fixed `chatbot_id`.** The variable names are built from
  it: `GITHUB_REVIEWER_TEAM_DAILY_REPORT` (`HH:MM`, UTC) and
  `GITHUB_REVIEWER_TEAM_WEEKLY_REPORT` (`DDD HH:MM`, UTC) for the subclass above.
  Without an explicit `chatbot_id` the agent gets a random one, the variables
  never match, and the reports stay at 08:00 daily and Monday 09:00.
- **`GitToolkit` does not read credentials from the environment.** Pass them
  explicitly. It does read a default repository from `GIT_DEFAULT_REPOSITORY` or
  `GITHUB_REPOSITORY`, so a registry-only agent can gain a default repository
  when one of those is set, for example in GitHub Actions.

## Related

- [GitHub reviewer](github-reviewer.md) — review behaviour, all settings and
  [multi-repository details](github-reviewer.md#watching-multiple-repositories).
- [Queued chat commands](queued-commands.md) — how `/review_pr` and `/pr_review`
  run in the background.
- [HITL tool-call confirmation](hitl-confirmation.md) — approval for write tools.
- [Telegram integration](telegram_integration.md) — bot setup.
