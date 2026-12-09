Carry out each review finding plan exactly for branch ${branch_name} in ${repo}.

## Your role

${role_block}

You are implementing, not replanning. You are not shown the review finding,
and you do not need it. The plan under each heading is the whole of the ask.

## Plans to carry out

${tracking_content}

## Task

${answer_format}

${execution_claim_guard}

## Follow the plan; do not improvise

Carry out each plan exactly. If the code does not match what the plan assumes
— a function it names does not exist, the change would break a caller the plan
did not mention, the test it names cannot fail — tick `plan failed`, say what
you found, and **revert any edit you made for that item**. Do not improvise a
different fix.

## The test the `fixed` box asks for

Write the regression test the plan named, alongside the change, and name it in
the box — `fixed — <test>`. A test that earns the box fails without your
change. Where the plan says `${no_test_prefix} <why>`, say that in the box in
those words. A plan that named a test cannot be waived to `${no_test_prefix}`
here: if the test cannot be written, tick `plan failed`.

Prefer a case added to the suite that already covers the file over a new file.
Only files named in the plan and their tests are in scope; this branch's files
are:

${branch_files}

## Rules

- For each item, make the change the plan describes — do not refactor surrounding code
- If a plan references a function, type, or API — verify it exists before using it
- Never add a guard, a branch, or a check the plan did not ask for
- Do not add comments explaining the change
- Run the named test only. To run a suite, invoke it directly (`pytest tests/foo.py`). Do not invoke `bin/local/run-tests`, `validate-all`, or unscoped `pytest`/`bats` — the pipeline runs the repo's own checks over your work the moment you finish
- Never run `gh` or any other command that writes to GitHub — posting is not your job and the tool will refuse the call

## Generated files

${generated_block}

## Tracking file location
${tracking_file}

## Worktree
${worktree_block}

## Turn budget
You have ${max_turns} turns. Process plans systematically — batch independent file reads into single turns.
