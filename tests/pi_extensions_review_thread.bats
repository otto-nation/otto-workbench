#!/usr/bin/env bats
# Tests for review-thread-guard: refuse answering a review thread around `pr comments`.
# select-on: ai/pi/extensions/* ai/claude/bin/* ai/lib/gh/*
setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  DETECT="$REPO_ROOT/ai/pi/extensions/review-thread-guard/detect.ts"
}

teardown() {
  common_teardown
}

# _answers COMMAND — prints true or false for isThreadAnswerCommand(COMMAND).
_answers() {
  run node --input-type=module -e "
    const { isThreadAnswerCommand } = await import('$DETECT');
    process.stdout.write(String(isThreadAnswerCommand(process.argv[1])));
  " -- "$1"
}

@test "review-thread-guard: a raw reply or manual resolve matches" {
  local cmd
  for cmd in \
    'gh api repos/o/r/pulls/12/comments/345/replies -f body=Fixed' \
    'gh api -X POST /repos/o/r/pulls/12/comments/345/replies -f body=x' \
    'cd x && gh api repos/o/r/pulls/1/comments/2/replies -f body=y' \
    'gh api "repos/o/r/pulls/12/comments/345/replies" -f body=Fixed' \
    '/usr/bin/gh api repos/o/r/pulls/12/comments/345/replies -f body=Fixed' \
    "gh api graphql -f query='mutation { addPullRequestReviewThreadReply(input:{}) { comment { id } } }'" \
    "gh api graphql -f query='mutation { resolveReviewThread(input:{threadId:\"T\"}) { thread { id } } }'" \
    "gh api graphql -f query='mutation { unresolveReviewThread(input:{threadId:\"T\"}) { thread { id } } }'"; do
    _answers "$cmd"
    [ "$status" -eq 0 ]
    [ "$output" = true ] || {
      echo "missed: $cmd"
      return 1
    }
  done
}

@test "review-thread-guard: reads, pr comments and quoted mentions do not match" {
  local cmd
  for cmd in \
    'gh api repos/o/r/pulls/12/comments --paginate' \
    'gh api repos/o/r/pulls/12/comments/345' \
    'pr comments --reply 345 --body-file /tmp/workbench/r.md --post' \
    'pr comments --finish --post' \
    "echo 'gh api repos/o/r/pulls/1/comments/2/replies'" \
    "echo 'use gh api repos/o/r/pulls/1/comments/2/replies'" \
    'gh api repos/o/r/pulls/12/comments --paginate && echo /pulls/12/comments/345/replies' \
    'gh api repos/o/r/pulls/12/comments --paginate && grep resolveReviewThread foo.ts' \
    'gh pr view 12'; do
    _answers "$cmd"
    [ "$status" -eq 0 ]
    [ "$output" = false ] || {
      echo "matched: $cmd"
      return 1
    }
  done
}

@test "review-thread-guard: the reply tools are refused, post_comment and the read tools are not" {
  run node --input-type=module -e "
    const { isReplyTool } = await import('$DETECT');
    const names = ['gh_pr_reply_comment', 'gh_pr_bulk_reply', 'gh_pr_post_comment', 'gh_pr_unresolved_comments', 'toString', 'bash'];
    process.stdout.write(names.map((n) => n + '=' + isReplyTool(n)).join(' '));
  "
  [ "$status" -eq 0 ]
  [ "$output" = "gh_pr_reply_comment=true gh_pr_bulk_reply=true gh_pr_post_comment=false gh_pr_unresolved_comments=false toString=false bash=false" ]
}

@test "review-thread-guard: the guideline is added once to each reply tool and nowhere else" {
  run node --input-type=module -e "
    const { addReplyToolGuidelines } = await import('$DETECT');
    const g = { gh_pr_bulk_reply: ['existing'], bash: ['b'] };
    addReplyToolGuidelines(g);
    addReplyToolGuidelines(g);
    process.stdout.write([g.gh_pr_bulk_reply.length, g.gh_pr_reply_comment.length, g.bash.length].join(' '));
  "
  [ "$status" -eq 0 ]
  [ "$output" = "2 1 1" ]
}

@test "review-thread-guard: the extension blocks in every session mode" {
  grep -q 'isReplyTool(event.toolName)' "$REPO_ROOT/ai/pi/extensions/review-thread-guard/index.ts"
  ! grep -q 'ctx.mode' "$REPO_ROOT/ai/pi/extensions/review-thread-guard/index.ts"
}

@test "review-thread-guard: the extension also checks job_start commands" {
  grep -q 'JOB_TOOLS\.start' "$REPO_ROOT/ai/pi/extensions/review-thread-guard/index.ts"
}
