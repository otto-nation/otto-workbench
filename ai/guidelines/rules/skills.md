# Skills

Skills live at `ai/skills/<name>/SKILL.md` and install into both Claude Code (`~/.claude/skills/`) and Pi (`~/.agents/skills/`) from that one tree; both implement the Agent Skills standard.

## Usage

- The reuse ladder in `general.md` outranks any bootstrap demanding a skill on a 1% chance. Invoke a skill when the work warrants its process, not because a trigger word matched — a one-line fix does not need a planning skill
- When a prompt matches a skill's trigger and the ladder does not resolve the task, invoke the skill before any tool call; never hand-implement what a skill covers. If unsure whether one applies, invoke it
- Several tasks have a workbench skill and a similarly named repo or Superpowers skill. Load exactly one, the workbench one unless noted — the repo name is a false friend, not an override, even when the user names it:

| Task | Load | Not |
|---|---|---|
| Read-only bug diagnosis, or dispatched to a subagent | `debugger` | `systematic-debugging` |
| This session will fix the bug | `superpowers:systematic-debugging` (+ its technique files) | `debugger` |
| Review a PR or diff | `reviewer` (domain rules come from the repo's AGENTS.md and `.claude/review/`) | repo `code-review` |
| Address PR review comments | `pr-threads` (`pr comments`) | repo `pr-comments` skill/command, manual replies |

- If a read-only investigation turns into a fix, switch `debugger` → `systematic-debugging` at that moment, not at the start
- A repo command with the same name as a workbench skill takes unprefixed `/<name>`; `/skill:<name>` reaches the workbench skill, unless the repo ships `.agents/skills/<name>/SKILL.md`, which shadows it. Workbench skills that overlap common repo names carry distinct names for that reason

## Authoring

- When adding or changing a `SKILL.md`, an agent, or a skill's lifecycle hooks, invoke `writing-skills` first; likewise for `ai/skills/steps.sh`, `bin/local/validate-skills` and `bin/local/generate-tool-context`
- A `SKILL.md`, agent prompt, or tool description must not contain two instructions that disagree. If a shortcut, a guideline, and a schema default would steer one call differently, rewrite until only one remains
- A skill's `SKILL.md` frontmatter `description:` must carry a trigger condition (`TRIGGER when: …`, `SKIP: …`); without one the agent never invokes the skill and reimplements the workflow by hand
