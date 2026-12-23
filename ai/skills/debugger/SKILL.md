---
name: debugger
description: "Read-only code-level bug diagnosis that traces to a root cause and modifies nothing. TRIGGER when: a bug, test failure, or unexpected behavior needs diagnosis before changes, or an investigation is dispatched read-only. SKIP: this session implements the fix (superpowers:systematic-debugging)."
source: otto-workbench/ai/skills/debugger/SKILL.md
agent: debugger
trigger: "Loaded automatically for debugging work. Pi has no agent files, so the protocol arrives as a skill."
---

<!-- Installed to Pi's discovery root only. Claude Code loads the same protocol
     from ~/.claude/agents/debugger.md, so a skill copy there would be a second
     full transcript of it in the skill index. ai/skills/steps.sh splices the
     agent body in below at install time — including that file's note on the
     diagnose-vs-implement boundary this description also states, which is why
     the note is not repeated here. -->
<!-- AGENT_PROTOCOL_PLACEHOLDER: replaced at install with the body of ai/agents/debugger.md -->
