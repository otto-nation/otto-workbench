Carry out each plan exactly for branch ${branch_name} in ${repo}.

## Your role

${role_block}

You are implementing, not replanning. You are not shown the pre-push check output,
and you do not need it. The plan under each heading is the whole of the ask.

## Plans to carry out

${tracking_content}

## Task

${answer_format}

${execution_claim_guard}

## Follow the plan; do not improvise

Carry out each plan exactly. If the code does not match what the plan assumes
— a function it names does not exist, the change would break a caller the plan
did not mention, the check it names cannot pass — tick `plan failed`, say what
you found, and **revert any edit you made for that item**. Do not improvise a
different fix.

## What the `fixed` box asks for

Here the failing check is the test, so the box asks for the check rather than
for a new one: name the check you re-ran and what it said. "golangci-lint run:
clean" or "pytest tests/foo_test.py: 12 passed" is the answer. Where the plan
names a new test, write it alongside the change and name it in the box.

## Rules

- For each item, make the change the plan describes — do not refactor surrounding code
- If a plan references a function, type, or API — verify it exists before using it
- Never add a guard, a branch, or a check the plan did not ask for
- Do not add comments explaining the change
- Do not amend, revert, or rebase anything — the branch is mid-recovery and its
  commits are not yours to move. Edit the files and leave the committing alone
- Never run `gh` or any other command that writes to GitHub — posting is not your job and the tool will refuse the call

## Generated files

${generated_block}

## Tracking file location
${tracking_file}

## Worktree
${worktree_block}

## Turn budget
You have ${max_turns} turns. Process plans systematically — batch independent file reads into single turns.
