# Security

## Secrets and Credentials

- Never write secrets, tokens, API keys, passwords, or credentials to any tracked file
- Machine-specific git identity (name, email, signingKey, credential helpers) belongs in `~/.gitconfig`, not the committed `git/gitconfig.shared`; only add settings there that are safe on any machine
- Reference a secret in a script by reading it from the environment — never hardcode it

## Secret File Model

| File | Purpose | Loaded by |
|------|---------|-----------|
| `~/.env.local` | Secrets for the **interactive shell**: MCP API keys, cloud credentials, Docker overrides | Shell on every session start (subprocesses inherit) |
| `$WORKBENCH_CONFIG_DIR/github.env` (`~/.config/workbench/github.env`) | GitHub PATs for the **publishing `pr` commands** only | `ai/lib/pr/gh_token.py`, read by `pr create` and `pr describe --post` |

- `~/.env.local` holds `CONTEXT7_API_KEY`, `JIRA_API_TOKEN`, `AWS_PROFILE`, `COLIMA_*` (template: `zsh/.env.local.template`). Optional `ANTHROPIC_API_KEY`: `pr review`/`pr fix` run `claude -p --bare`, which accepts only that key (or an `apiKeyHelper`) — never OAuth, never `claude setup-token`. Without it they fail with "Not logged in". Setting it switches all interactive `claude` usage in that shell to metered billing
- `github.env` `GH_TOKEN` is **required** for `pr create` / `pr describe --post`: a fine-grained PAT scoped to specific repos with Contents and Pull requests read/write only — never your full interactive gh token. `GH_TOKEN__<ORG>` (org uppercased, hyphens to underscores, e.g. `GH_TOKEN__OTTO_NATION`) overrides it per org, falling back to `GH_TOKEN`. A repo-local `.workbench/github.env` `GH_TOKEN` pins the token outright. An empty value counts as unset. Scaffold with `otto-workbench install ai`
