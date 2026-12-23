"""pi_sessions.facts: worktrees and PRs a session touched, from its own entries."""

import json
import subprocess

import pi_sessions.facts

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
ORIGIN = "https://github.com/acme/widget.git"


def _repo(path, branch="main"):
    path.mkdir(parents=True)
    subprocess.run([*GIT, "init", "-q", "-b", branch, str(path)], check=True)
    subprocess.run([*GIT, "-C", str(path), "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", ORIGIN], check=True)
    return path


def _call(cid, command):
    return {"type": "message", "message": {"role": "assistant", "content": [
        {"type": "toolCall", "id": cid, "name": "bash", "arguments": {"command": command}}]}}


def _result(cid, text):
    return {"type": "message", "message": {
        "role": "toolResult", "toolCallId": cid, "toolName": "bash",
        "content": [{"type": "text", "text": text}], "isError": False}}


def _edit(cid, path):
    return {"type": "message", "message": {"role": "assistant", "content": [
        {"type": "toolCall", "id": cid, "name": "edit",
         "arguments": {"path": path, "oldText": "a", "newText": "b"}}]}}


def test_tool_calls_pairs_each_bash_call_with_its_output():
    calls = pi_sessions.facts.tool_calls(
        [_call("c1", "pr create --draft"), _result("c1", "https://github.com/acme/widget/pull/7")], "/w/a")
    assert [(c.tool_name, c.command, c.stdout, str(c.cwd)) for c in calls] == [
        ("Bash", "pr create --draft", "https://github.com/acme/widget/pull/7", "/w/a")]


def test_tool_calls_maps_edit_paths_to_absolute_file_paths():
    calls = pi_sessions.facts.tool_calls([_edit("c1", "../b/f.txt")], "/w/a")
    assert [(c.tool_name, c.file_path) for c in calls] == [("Edit", "/w/b/f.txt")]


def test_worktrees_lists_the_session_checkout_then_others_it_worked_in(tmp_path):
    home = _repo(tmp_path / "a")
    other = _repo(tmp_path / "b")
    calls = pi_sessions.facts.tool_calls([_call("c1", f"git -C {other} status")], str(home))
    found = pi_sessions.facts.worktrees_of(calls, str(home))
    assert [p.resolve() for p in found] == [home.resolve(), other.resolve()]


def test_worktrees_skips_a_cwd_outside_any_checkout(tmp_path):
    (tmp_path / "plain").mkdir()
    assert pi_sessions.facts.worktrees_of([], str(tmp_path / "plain")) == []


def test_prs_in_command_reads_gh_pr_numbers_and_the_repo_flag():
    refs = pi_sessions.facts.prs_in_command("gh pr view 12 --repo acme/other", "", "acme/widget", "github.com")
    assert refs == [pi_sessions.facts.PrRef(repo="acme/other", number=12, url="https://github.com/acme/other/pull/12")]


def test_prs_in_command_reads_pr_subcommand_numbers_and_the_pr_flag():
    refs = pi_sessions.facts.prs_in_command("pr review 5 && pr comments --pr 6", "", "acme/widget", "github.com")
    assert [r.number for r in refs] == [5, 6]
    assert {r.repo for r in refs} == {"acme/widget"}


def test_prs_in_command_reads_pr_update_positional_numbers():
    refs = pi_sessions.facts.prs_in_command("pr update 9", "", "acme/widget", "github.com")
    assert refs == [pi_sessions.facts.PrRef(
        repo="acme/widget", number=9, url="https://github.com/acme/widget/pull/9", acted=True,
    )]


def test_prs_in_command_reads_urls_from_a_pr_create_output():
    refs = pi_sessions.facts.prs_in_command(
        "pr create --draft", "Created https://github.com/acme/widget/pull/41\n", "acme/widget", "github.com")
    assert refs == [pi_sessions.facts.PrRef(
        repo="acme/widget", number=41, url="https://github.com/acme/widget/pull/41", acted=True)]


def test_prs_in_command_marks_only_changing_subcommands_as_acted():
    refs = pi_sessions.facts.prs_in_command(
        "gh pr view 1 && gh pr merge 2 && pr status 3 && pr comments 4 && pr update 5",
        "", "acme/widget", "github.com")
    assert {r.number: r.acted for r in refs} == {1: False, 2: True, 3: False, 4: True, 5: True}


def test_prs_in_command_a_url_in_read_output_is_not_acted():
    refs = pi_sessions.facts.prs_in_command(
        "gh pr view 8", "https://github.com/acme/widget/pull/6\n", "acme/widget", "github.com")
    assert {r.number: r.acted for r in refs} == {8: False, 6: False}


def test_merge_prs_acted_when_any_source_acted():
    read = pi_sessions.facts.PrRef(repo="acme/widget", number=7, url="u")
    acted = pi_sessions.facts.PrRef(repo="Acme/Widget", number=7, url="u", acted=True)
    assert [p.acted for p in pi_sessions.facts.merge_prs([read, acted], [])] == [True]
    assert [p.acted for p in pi_sessions.facts.merge_prs([acted, read], [])] == [True]


def test_prs_in_command_ignores_other_commands_and_list_limits():
    assert pi_sessions.facts.prs_in_command("echo 12; gh pr list --limit 50", "", "acme/widget", "github.com") == []


def test_prs_in_command_without_a_repo_keeps_only_urls():
    assert pi_sessions.facts.prs_in_command("gh pr view 3", "", None, "github.com") == []


def test_merge_prs_dedupes_by_repo_and_number_and_keeps_the_board_title():
    board = [pi_sessions.facts.PrRef(repo="acme/widget", number=7, url="https://github.com/acme/widget/pull/7", title="feat: x")]
    seen = [pi_sessions.facts.PrRef(repo="Acme/Widget", number=7, url="u"), pi_sessions.facts.PrRef(repo="acme/widget", number=9, url="u9")]
    assert [(p.number, p.title) for p in pi_sessions.facts.merge_prs(seen, board)] == [(7, "feat: x"), (9, "")]


def test_pr_from_board_row_reads_number_repo_url_title():
    row = {"number": 7, "repo": "acme/widget", "url": "https://github.com/acme/widget/pull/7", "title": "feat: x"}
    assert pi_sessions.facts.pr_from_board_row(row) == pi_sessions.facts.PrRef(
        repo="acme/widget", number=7, url=row["url"], title="feat: x", acted=True)
    assert pi_sessions.facts.pr_from_board_row({"repo": "acme/widget"}) is None


def _named(text, repo="acme/widget"):
    return [(r.repo, r.number, r.acted) for r in pi_sessions.facts.prs_in_prompt(text, repo, "github.com")]


def test_prs_in_prompt_reads_urls_owner_repo_shorthand_and_bare_hash_as_acted():
    text = "review https://github.com/acme/other/pull/4, then acme/lib#5 and #6"
    assert _named(text) == [("acme/other", 4, True), ("acme/lib", 5, True), ("acme/widget", 6, True)]


def test_prs_in_prompt_without_a_repo_keeps_only_urls_and_qualified_shorthand():
    assert _named("#6 and acme/lib#5 and https://github.com/acme/o/pull/4", repo=None) == [
        ("acme/o", 4, True), ("acme/lib", 5, True)]


def test_prs_in_prompt_ignores_things_that_only_look_like_a_pr():
    # A bare number, a heading, a word glued to the hash, an HTML entity and a hex colour are not PRs.
    assert _named("update 6638, ## 1 heading, C#1, &#39;, color #123456x, ab/cd/ef#7") == []


def test_user_prompts_skips_a_pasted_document():
    short = {"type": "message", "message": {"role": "user", "content": "fix #12"}}
    long = {"type": "message", "message": {"role": "user", "content": "context #13 " + "x" * 2000}}
    assert pi_sessions.facts._user_prompts([short, long]) == ["fix #12"]


def test_collect_counts_a_pr_the_user_named_in_a_prompt(tmp_path):
    home = _repo(tmp_path / "a")
    session = tmp_path / "s" / "x_s1.jsonl"
    session.parent.mkdir()
    header = {"type": "session", "version": 3, "id": "s1", "timestamp": "t", "cwd": str(home)}
    user = {"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": "look at #12"}]}}
    reply = {"type": "message", "message": {"role": "assistant", "content": [{"type": "text", "text": "#99"}]}}
    session.write_text("".join(json.dumps(x) + "\n" for x in [header, user, reply]))
    found = pi_sessions.facts.collect(session)
    assert [(p.repo, p.number, p.acted) for p in found.seen_prs] == [("acme/widget", 12, True)]


def test_collect_reads_a_session_file_end_to_end(tmp_path):
    home = _repo(tmp_path / "a")
    session = tmp_path / "s" / "x_s1.jsonl"
    session.parent.mkdir()
    header = {"type": "session", "version": 3, "id": "s1", "timestamp": "t", "cwd": str(home)}
    lines = [header, _call("c1", "gh pr view 3"), _result("c1", "")]
    session.write_text("".join(json.dumps(x) + "\n" for x in lines))
    found = pi_sessions.facts.collect(session)
    assert [w.branch for w in found.worktrees] == ["main"]
    assert found.worktrees[0].repo_key
    assert [(p.repo, p.number) for p in found.seen_prs] == [("acme/widget", 3)]


def _acted(command, stdout=""):
    refs = pi_sessions.facts.prs_in_command(command, stdout, "acme/widget", "github.com")
    return {(r.repo, r.number): r.acted for r in refs}


def test_prs_in_command_marks_gh_pr_create_output_as_acted():
    url = "https://github.com/acme/widget/pull/7"
    refs = pi_sessions.facts.prs_in_command("gh pr create --fill", url, "acme/widget", "github.com")
    assert [(r.number, r.acted) for r in refs] == [(7, True)]
    assert "update-branch" in pi_sessions.facts._GH_ACTED


def test_prs_in_command_does_not_promote_incidental_stdout_urls_to_acted():
    other = "https://github.com/acme/widget/pull/99"
    got = _acted("gh pr view 1 && gh pr merge 2", other)
    assert got == {("acme/widget", 1): False, ("acme/widget", 2): True, ("acme/widget", 99): False}
    got = _acted("pr comments 4", other)
    assert got == {("acme/widget", 4): True, ("acme/widget", 99): False}
    assert _acted("pr create", other)[("acme/widget", 99)] is True
    assert _acted("pr push", other)[("acme/widget", 99)] is True
    assert _acted("gh pr create", other)[("acme/widget", 99)] is True


def test_prs_in_command_resolves_subcommand_past_leading_global_flags():
    assert _acted("pr --pr 9 update") == {("acme/widget", 9): True}
    assert _acted("pr --repo-dir /w/a update 9") == {("acme/widget", 9): True}
    assert _acted("gh pr -R acme/other merge 12") == {("acme/other", 12): True}


def _user(text):
    return {"type": "message", "message": {"role": "user", "content": text}}


def test_user_prompts_strips_leading_skill_wrapper():
    big = '<skill name="x">' + "a" * (pi_sessions.facts._PROMPT_MAX_CHARS + 10) + "</skill>\n#412"
    short = '<skill name="x">see #99</skill>'
    bare = '<skill name="y">b</skill>'
    assert pi_sessions.facts._user_prompts([_user(big), _user(short), _user(bare)]) == ["#412"]


def test_prs_in_prompt_rejects_zero_leading_zero_invalid_prefixes_and_url_fragments():
    for t in ["#0", "#000", "#000000", "#012", "./foo#1", "../bar#2", "--flag/x#3", "acme/.#1", "acme/..#1"]:
        assert _named(t) == [], t
    assert _named("https://github.com/acme/widget/pull/4#123") == [("acme/widget", 4, True)]


def test_prs_in_prompt_enforces_prompt_max_chars():
    n = pi_sessions.facts._PROMPT_MAX_CHARS
    assert _named("#12".ljust(n + 1)) == []
    assert _named("#12".ljust(n)) == [("acme/widget", 12, True)]
