# Changelog

## [3.0.0](https://github.com/otto-nation/otto-workbench/compare/v2.0.0...v3.0.0) (2026-12-24)


### ⚠ BREAKING CHANGES

* **ai:** skill:pr-comments has been renamed to skill:pr-threads; invoke the workbench skill as /pr-threads (Claude Code) or /skill:pr-threads (Pi).
* **workspace:** the commands workspace-list, workspace-doc-set, workspace-doc-init, workspace-doc-archive and workspace-doc-check no longer exist; use plans list, plans set, plans init, plans archive and plans check with the same flags. A Plans panel loaded before otto-workbench sync reports the machine as outdated until it reloads.
* **mcp:** the single MCP tool `pr` (command enum) is replaced by one `pr_<subcommand>` tool per subcommand; clients calling `pr` must switch
* **review:** review.json schema 3 replaces static_analysis with static; schema 2 records read as stale
* **pr:** remove the pr rebase subcommand and the pr-rebase script; use pr update (with --fix, --push-only, --abort) instead.

### Features

* **agent:** default thinking per model family ([#2159](https://github.com/otto-nation/otto-workbench/issues/2159)) ([1cd1ed3](https://github.com/otto-nation/otto-workbench/commit/1cd1ed3df0654ad5ab100f62fcb9d8552ce468c6))
* **agents:** implement architecture discovery and narrative storage ([#2148](https://github.com/otto-nation/otto-workbench/issues/2148)) ([17394d8](https://github.com/otto-nation/otto-workbench/commit/17394d884ecf0ebe4ea02c8a98f44289e4aceecc))
* **ai:** add a standup skill for org-wide PR inventory ([#2185](https://github.com/otto-nation/otto-workbench/issues/2185)) ([ca69fa8](https://github.com/otto-nation/otto-workbench/commit/ca69fa8de2d270c7f6b72e4b8ee24858996bb4c4))
* **ai:** add session-postmortem skill ([#2201](https://github.com/otto-nation/otto-workbench/issues/2201)) ([d19863f](https://github.com/otto-nation/otto-workbench/commit/d19863fc227d79243e069223b72084799c2d22b6))
* **ai:** backup models per tier with provider-error failover ([#2383](https://github.com/otto-nation/otto-workbench/issues/2383)) ([e33bb11](https://github.com/otto-nation/otto-workbench/commit/e33bb11fc37ec230964722e9b647734b935ffc08))
* **ai:** default neon thinking to high ([#2164](https://github.com/otto-nation/otto-workbench/issues/2164)) ([6ed202f](https://github.com/otto-nation/otto-workbench/commit/6ed202f4faa2ca63a31a7fcf3f64c615a9748c7a))
* **ai:** prototype gc deletes landed prototypes on the maintenance cycle ([#2351](https://github.com/otto-nation/otto-workbench/issues/2351)) ([2d2e6c2](https://github.com/otto-nation/otto-workbench/commit/2d2e6c2029c1f83f098ef8bdd73f43d8b2bf92d9))
* **ai:** prototype skill and mocks command for workspace mocks ([#2341](https://github.com/otto-nation/otto-workbench/issues/2341)) ([274a6f6](https://github.com/otto-nation/otto-workbench/commit/274a6f697657659e2cdfea13cb30a5192596f5fe))
* **ai:** redesign session-postmortem around postmortem-scan ([#2354](https://github.com/otto-nation/otto-workbench/issues/2354)) ([c856832](https://github.com/otto-nation/otto-workbench/commit/c856832c4ec43f0b253a6d2c6c41647656543012))
* **architecture:** support private and committed modes ([#2256](https://github.com/otto-nation/otto-workbench/issues/2256)) ([4b44ce8](https://github.com/otto-nation/otto-workbench/commit/4b44ce85ab43c6b7b280103e285be6e62ac4f130))
* **batch:** poll open PRs with pr batch watch ([#2218](https://github.com/otto-nation/otto-workbench/issues/2218)) ([eaf1894](https://github.com/otto-nation/otto-workbench/commit/eaf189485c5453ddbbaefcbb43f2610e5b08b8ca))
* **batch:** report what the queue says each step is doing ([#2350](https://github.com/otto-nation/otto-workbench/issues/2350)) ([18990db](https://github.com/otto-nation/otto-workbench/commit/18990db2b3fbb73ac71eccf8b7ccc2cd59b9660d))
* **batch:** show each running step's stage in pr batch status ([#2334](https://github.com/otto-nation/otto-workbench/issues/2334)) ([35130d3](https://github.com/otto-nation/otto-workbench/commit/35130d39946bac62061bfc5c4c395f2185470527))
* **batch:** status --full --stages adds the running steps' stages ([#2352](https://github.com/otto-nation/otto-workbench/issues/2352)) ([198c0d4](https://github.com/otto-nation/otto-workbench/commit/198c0d46a459ea84290e5334e27ecf583f8c9609))
* **batch:** submit otto-queue jobs and exit ([#2157](https://github.com/otto-nation/otto-workbench/issues/2157)) ([64cab6f](https://github.com/otto-nation/otto-workbench/commit/64cab6f4d27b968c4ed8e47b83ac4f1bf0927c86))
* block foreground pr/review in interactive sessions ([#2317](https://github.com/otto-nation/otto-workbench/issues/2317)) ([8b70d80](https://github.com/otto-nation/otto-workbench/commit/8b70d8093c102dc263fd4ab4547589fc8ecf7a3f))
* **claude:** block a Stop that offers a PR instead of opening it ([#2196](https://github.com/otto-nation/otto-workbench/issues/2196)) ([176b768](https://github.com/otto-nation/otto-workbench/commit/176b7684c3d83be46023f0a2577ad1775aa495dc))
* **config:** add enable flags for the four auto-tasks ([#2208](https://github.com/otto-nation/otto-workbench/issues/2208)) ([b03f54e](https://github.com/otto-nation/otto-workbench/commit/b03f54e4ea87e7ab3c7584003c54d7f044c94f3b))
* **core:** stage owner that narrates and records each stage ([#2316](https://github.com/otto-nation/otto-workbench/issues/2316)) ([1d67956](https://github.com/otto-nation/otto-workbench/commit/1d67956e4bb5343d7e6737068144e0aa32986d87)), closes [#854](https://github.com/otto-nation/otto-workbench/issues/854)
* **eval:** add a plan-review task that scores the defects a reviewer names ([#2226](https://github.com/otto-nation/otto-workbench/issues/2226)) ([04073fd](https://github.com/otto-nation/otto-workbench/commit/04073fdedbd07f563dc3f628c024a12de4f19044))
* **fix:** run pr ci --fix through plan and implement stages ([#2307](https://github.com/otto-nation/otto-workbench/issues/2307)) ([f52e17b](https://github.com/otto-nation/otto-workbench/commit/f52e17b3589650207d9b6261a21b4a03ff03fe28))
* **github-env:** read GitHub PATs from github.env file ([#2189](https://github.com/otto-nation/otto-workbench/issues/2189)) ([9c9770f](https://github.com/otto-nation/otto-workbench/commit/9c9770f977c4d03d7511ec649e25a7e10b956688))
* **herdr-app:** Plans panel lists plans and specs with Open session ([#2276](https://github.com/otto-nation/otto-workbench/issues/2276)) ([e0e2724](https://github.com/otto-nation/otto-workbench/commit/e0e2724580b057d356c7c85275ab0224ecf6b8ea))
* **herdr-web:** offer a reload when the server runs a newer release ([#2263](https://github.com/otto-nation/otto-workbench/issues/2263)) ([95076c9](https://github.com/otto-nation/otto-workbench/commit/95076c9dc5bfe4add2bbb8457c2b366c67690856))
* **herdr-web:** review and post actions on the PR board ([#2225](https://github.com/otto-nation/otto-workbench/issues/2225)) ([2126ac0](https://github.com/otto-nation/otto-workbench/commit/2126ac0337537d4700677a1db6be734e51cb7ebb))
* **herdr-web:** tag a PR board release when the shipped tree changes ([#2262](https://github.com/otto-nation/otto-workbench/issues/2262)) ([71383b1](https://github.com/otto-nation/otto-workbench/commit/71383b124f2ad4fa2810c00821eedf187bf4aa2a))
* **herdr:** add models Settings page with explicit Sync ([#2197](https://github.com/otto-nation/otto-workbench/issues/2197)) ([5d7864e](https://github.com/otto-nation/otto-workbench/commit/5d7864e3405122851bc6dbd7db89e3e541d828dd))
* **herdr:** add per-machine drill plans and settings ([#2365](https://github.com/otto-nation/otto-workbench/issues/2365)) ([01f8f96](https://github.com/otto-nation/otto-workbench/commit/01f8f96229edf7295e1b68a075917173c7193088))
* **herdr:** add PR detail Description and Explain tabs ([#2372](https://github.com/otto-nation/otto-workbench/issues/2372)) ([8d834ec](https://github.com/otto-nation/otto-workbench/commit/8d834eca6eec582db9615e5bc50d16f3d1fd88f3))
* **herdr:** copy a PR's ref, branch, commit and link from its header ([#2117](https://github.com/otto-nation/otto-workbench/issues/2117)) ([e49278c](https://github.com/otto-nation/otto-workbench/commit/e49278c62b61c5bd75e10cb7b1d40f1649fcd13a))
* **herdr:** drop Files and Changes from the workbench layout ([#2149](https://github.com/otto-nation/otto-workbench/issues/2149)) ([9b2629c](https://github.com/otto-nation/otto-workbench/commit/9b2629c8492890d035d69f181fca4ab457ee4fdd))
* **herdr:** exit PR board full screen with Esc ([#2371](https://github.com/otto-nation/otto-workbench/issues/2371)) ([cab0c44](https://github.com/otto-nation/otto-workbench/commit/cab0c44c9193397bd16435659f58e294253000b3))
* **herdr:** expand, close, and crumbs back on PR detail ([#2237](https://github.com/otto-nation/otto-workbench/issues/2237)) ([11d7fe8](https://github.com/otto-nation/otto-workbench/commit/11d7fe84ec59f0dabc295ac850e3ecc53e7cf9e3))
* **herdr:** fix buttons for a PR's own problems ([#2121](https://github.com/otto-nation/otto-workbench/issues/2121)) ([1761260](https://github.com/otto-nation/otto-workbench/commit/1761260334ea905f7b0e25a953c736d7e54a8ecf))
* **herdr:** gate PR actions on live locks; retire Space PRs ([#2130](https://github.com/otto-nation/otto-workbench/issues/2130)) ([06d1d1e](https://github.com/otto-nation/otto-workbench/commit/06d1d1eacf323f019cdae4e96c7dd02067c89c37))
* **herdr:** lead the compact Team list with Review Ready ([#2362](https://github.com/otto-nation/otto-workbench/issues/2362)) ([72d480f](https://github.com/otto-nation/otto-workbench/commit/72d480f3f55bbf5377a592caa3f7cd5becbbfa2f))
* **herdr:** list Claude Code sessions in the Sessions panel ([#2195](https://github.com/otto-nation/otto-workbench/issues/2195)) ([992d9ec](https://github.com/otto-nation/otto-workbench/commit/992d9eca55d36b738bd97f441f3d772252414be6))
* **herdr:** one Workbench hub instead of four tab-bar buttons ([#2156](https://github.com/otto-nation/otto-workbench/issues/2156)) ([667e259](https://github.com/otto-nation/otto-workbench/commit/667e259aad64807faea7781d50be9fec2e136eaf))
* **herdr:** panel detail fills; crumbs to Workbench ([#2232](https://github.com/otto-nation/otto-workbench/issues/2232)) ([04bbf18](https://github.com/otto-nation/otto-workbench/commit/04bbf18e40b27ac8e7f17924660350680ed15ea4))
* **herdr:** Refresh reads only the repos the Repo filter leaves ([#2361](https://github.com/otto-nation/otto-workbench/issues/2361)) ([75c7d31](https://github.com/otto-nation/otto-workbench/commit/75c7d3184092366789aef3e31046e54159446d02))
* **herdr:** select PRs for a batch from Mine ([#2119](https://github.com/otto-nation/otto-workbench/issues/2119)) ([74b269d](https://github.com/otto-nation/otto-workbench/commit/74b269db49a4903587a15291b65e56bdc532a4e9))
* **herdr:** share the PR board store across prs mod copies ([#2323](https://github.com/otto-nation/otto-workbench/issues/2323)) ([b1f5359](https://github.com/otto-nation/otto-workbench/commit/b1f535904ae3f9dff7f91edc4e67d56ed18313bf))
* **herdr:** share Workflows poll; leave full screen on space switch ([#2360](https://github.com/otto-nation/otto-workbench/issues/2360)) ([ec7d537](https://github.com/otto-nation/otto-workbench/commit/ec7d537c93163ad0ced03ad9eb6b8c115899b149))
* **herdr:** ship brand fonts in the web PR board release ([#2295](https://github.com/otto-nation/otto-workbench/issues/2295)) ([f979d05](https://github.com/otto-nation/otto-workbench/commit/f979d05b2b5701ee961b5cb47da2754a363bfaea))
* **herdr:** show review cards until a run is opened ([#2233](https://github.com/otto-nation/otto-workbench/issues/2233)) ([23bde16](https://github.com/otto-nation/otto-workbench/commit/23bde16e09e6d08a950cc3e0b23d1b16d0486be8))
* **herdr:** show the stage a running batch step is in ([#2355](https://github.com/otto-nation/otto-workbench/issues/2355)) ([ba0f1fb](https://github.com/otto-nation/otto-workbench/commit/ba0f1fbbd53a2817b59dee8dbda8d46e1b14fb1f))
* **herdr:** space-prs cards with pinned header ([#2120](https://github.com/otto-nation/otto-workbench/issues/2120)) ([0cc7238](https://github.com/otto-nation/otto-workbench/commit/0cc72385bc9542b9c12d691ed95ab5023c5c401c))
* **host-health:** report the ZFS ARC and show it in the Hosts pane ([#2127](https://github.com/otto-nation/otto-workbench/issues/2127)) ([b894cca](https://github.com/otto-nation/otto-workbench/commit/b894ccab49f90af5be06b3b8153ad6c44e63860c))
* **host-load:** diagnose loaded herdr hosts from host-health ([#2209](https://github.com/otto-nation/otto-workbench/issues/2209)) ([d00ce72](https://github.com/otto-nation/otto-workbench/commit/d00ce72ad204369ff3f9522f1522eeb66f7cc526))
* **maintenance:** add --no-queue to run ([#2163](https://github.com/otto-nation/otto-workbench/issues/2163)) ([d56550b](https://github.com/otto-nation/otto-workbench/commit/d56550b8bdffc91471ae2e1b9100b73c6b8a3d86))
* **maintenance:** refresh packs and bound wt list on the timer ([#2308](https://github.com/otto-nation/otto-workbench/issues/2308)) ([8479141](https://github.com/otto-nation/otto-workbench/commit/8479141e2b3f73dcb91a8f881c080ec4f68b37a9))
* **maintenance:** sync plan and spec status on the timer ([#2331](https://github.com/otto-nation/otto-workbench/issues/2331)) ([92a6ac4](https://github.com/otto-nation/otto-workbench/commit/92a6ac45d36f6fdf49ca4aa2cef75691a3988c45))
* **mcp:** one tool per pr subcommand with its own flags ([#2311](https://github.com/otto-nation/otto-workbench/issues/2311)) ([e7bd114](https://github.com/otto-nation/otto-workbench/commit/e7bd1140b864d4a63b6875478ff241915b9f6961))
* **model-router:** resolve a user-named subagent model to the latest ([#2328](https://github.com/otto-nation/otto-workbench/issues/2328)) ([543bb18](https://github.com/otto-nation/otto-workbench/commit/543bb18e2061aba081a8264d83347385ea8cb511))
* **pi-sessions:** add pi session briefs and the herdr Sessions panel ([#2131](https://github.com/otto-nation/otto-workbench/issues/2131)) ([26f2860](https://github.com/otto-nation/otto-workbench/commit/26f2860ebdacd704aababe5d14e9afad0d9a87e4))
* **pi-sessions:** count PRs named in prompts as acted ([#2429](https://github.com/otto-nation/otto-workbench/issues/2429)) ([05d08d1](https://github.com/otto-nation/otto-workbench/commit/05d08d12df8045dd9fce11e173b3ebdb2dd27654))
* **pi-sessions:** unmarkered live pi, Show all, and first-prompt titles ([#2338](https://github.com/otto-nation/otto-workbench/issues/2338)) ([a531630](https://github.com/otto-nation/otto-workbench/commit/a5316308ab4b1e321cd9e40ed843886d4e67e162))
* **pi:** add /clear command that starts a fresh session ([#2413](https://github.com/otto-nation/otto-workbench/issues/2413)) ([de8827b](https://github.com/otto-nation/otto-workbench/commit/de8827bd804e6f4cf3c7d8bc17b2681e5a1cd853))
* **pi:** add first-party subagent and jobs extensions ([#2408](https://github.com/otto-nation/otto-workbench/issues/2408)) ([4d3d2e5](https://github.com/otto-nation/otto-workbench/commit/4d3d2e5b44f9b021b329848c1c6034774a8e51e4))
* **pi:** add google-vertex-claude provider extension ([#2400](https://github.com/otto-nation/otto-workbench/issues/2400)) ([7879eb5](https://github.com/otto-nation/otto-workbench/commit/7879eb519cf3806f4d5b53d0bb0155856be4f7db))
* **pi:** add subdirectory AGENTS.md auto-loader extension ([#2427](https://github.com/otto-nation/otto-workbench/issues/2427)) ([35b0c17](https://github.com/otto-nation/otto-workbench/commit/35b0c17eb8b735e967c1ed845b29755b14ae272c))
* **pi:** backup models in the Pi router, subagents and Claude Code ([#2384](https://github.com/otto-nation/otto-workbench/issues/2384)) ([83bc796](https://github.com/otto-nation/otto-workbench/commit/83bc7969a612c306e557e554537092d4e8b6f445))
* **pi:** block gh_ci_failures in interactive sessions ([#2187](https://github.com/otto-nation/otto-workbench/issues/2187)) ([7defe13](https://github.com/otto-nation/otto-workbench/commit/7defe13d36b6736c80b758e9d507f27bd7b1ec76))
* **pi:** fold subagent spend into session rollup ([#2151](https://github.com/otto-nation/otto-workbench/issues/2151)) ([290173a](https://github.com/otto-nation/otto-workbench/commit/290173a3e33430c2033bbaced6e3d82f1d47d1fe))
* **pi:** pin Pi sessions to one vendor and add /handoff ([#2363](https://github.com/otto-nation/otto-workbench/issues/2363)) ([57deb0a](https://github.com/otto-nation/otto-workbench/commit/57deb0a75582599c53e9016e68bccc6aeb31d8d4))
* **pi:** refuse answering review threads around pr comments ([#2401](https://github.com/otto-nation/otto-workbench/issues/2401)) ([016c7b7](https://github.com/otto-nation/otto-workbench/commit/016c7b714cba980e3e736d0e7139009d9c3ad3d5))
* **pi:** route Auto planning and investigation to deep ([#2245](https://github.com/otto-nation/otto-workbench/issues/2245)) ([c22a665](https://github.com/otto-nation/otto-workbench/commit/c22a6653acf4b3705abf41928f3f1128049a8673))
* **pi:** route subagent model aliases through models.* ([#2255](https://github.com/otto-nation/otto-workbench/issues/2255)) ([ce86ff8](https://github.com/otto-nation/otto-workbench/commit/ce86ff833258397c3404347b6d10786a581b399f))
* **pi:** wire linear-cli into issue-tracker ([#2246](https://github.com/otto-nation/otto-workbench/issues/2246)) ([753d056](https://github.com/otto-nation/otto-workbench/commit/753d056fb486126fff486d7a33e2afde45b27214))
* **plans:** enforce &lt;slug&gt;.md naming, created date, and multi-PR support ([#2339](https://github.com/otto-nation/otto-workbench/issues/2339)) ([1612a76](https://github.com/otto-nation/otto-workbench/commit/1612a76cbec1abd030baa17cb0bf370e785ea42b))
* **plans:** plans sync sets shipped and in-progress from GitHub ([#2327](https://github.com/otto-nation/otto-workbench/issues/2327)) ([8b1aa2e](https://github.com/otto-nation/otto-workbench/commit/8b1aa2e3e7ad03d717308cae14239b1119c00c0a))
* **pr-comments:** answer reviewer questions in replies and summary rows ([#2403](https://github.com/otto-nation/otto-workbench/issues/2403)) ([f501419](https://github.com/otto-nation/otto-workbench/commit/f5014190a6756ac89cbbc07c9b99114b21f07ff1))
* **pr:** add focus command and focus-expand feature ([#2258](https://github.com/otto-nation/otto-workbench/issues/2258)) ([e13f761](https://github.com/otto-nation/otto-workbench/commit/e13f7617e8ab5e0d40f7e5adf8bf5c2e5e98534b))
* **pr:** add pr update to catch a branch up with its base ([#2247](https://github.com/otto-nation/otto-workbench/issues/2247)) ([87fbb84](https://github.com/otto-nation/otto-workbench/commit/87fbb8479a24a746fd05814a81ad2e3ce8c01aea))
* **pr:** derive otto-queue class from Need ([#2152](https://github.com/otto-nation/otto-workbench/issues/2152)) ([3a3aec4](https://github.com/otto-nation/otto-workbench/commit/3a3aec4ded3772257a9e1fc50eae13af7af1329d))
* **pr:** fold pr rebase into pr update ([#2285](https://github.com/otto-nation/otto-workbench/issues/2285)) ([f3708af](https://github.com/otto-nation/otto-workbench/commit/f3708afdb86c09932052bca912614ebc028ec149))
* **pr:** mark CI failures unowned when not in the three-dot diff ([#2239](https://github.com/otto-nation/otto-workbench/issues/2239)) ([be53a92](https://github.com/otto-nation/otto-workbench/commit/be53a924d23fac7b53016be6bf0d913641a90552))
* **pr:** narrate stages in pr comments and pr ci ([#2325](https://github.com/otto-nation/otto-workbench/issues/2325)) ([447524d](https://github.com/otto-nation/otto-workbench/commit/447524dd5d755867c3fca21441d3afe71b4d0c2f))
* **pr:** narrate stages in pr fix, pr update and pr describe ([#2332](https://github.com/otto-nation/otto-workbench/issues/2332)) ([c3f8e95](https://github.com/otto-nation/otto-workbench/commit/c3f8e95b0f0e0a851fbf1b28a084bf237d87ecf8))
* **pr:** one self-review per PR outside review.once_except ([#2254](https://github.com/otto-nation/otto-workbench/issues/2254)) ([b4f5d6e](https://github.com/otto-nation/otto-workbench/commit/b4f5d6e6066dcbe32f6f0e34d158994e53438dd5))
* **pr:** pr target session --attach points the session at documents ([#2275](https://github.com/otto-nation/otto-workbench/issues/2275)) ([27ea82c](https://github.com/otto-nation/otto-workbench/commit/27ea82c9ff89fcbcf5b338608f745d8136d6b6f3))
* **pr:** record existing follow-ups in PR description ([#2406](https://github.com/otto-nation/otto-workbench/issues/2406)) ([53f1896](https://github.com/otto-nation/otto-workbench/commit/53f1896e552190046347e7e1f224730ddad7f890))
* **prs:** hybrid shell, overlay lanes, and session gating ([#2231](https://github.com/otto-nation/otto-workbench/issues/2231)) ([cb72412](https://github.com/otto-nation/otto-workbench/commit/cb72412cd915684734551bfc0ae884569d5b29c4))
* **queue:** add priority aging, retry rank retention, and job guards ([#2411](https://github.com/otto-nation/otto-workbench/issues/2411)) ([3e98a37](https://github.com/otto-nation/otto-workbench/commit/3e98a371719aa8ae5e5e32d57d51b0f01bb03793))
* **queue:** dedupe agent launches, light board, scoped create slots ([#2306](https://github.com/otto-nation/otto-workbench/issues/2306)) ([77320f8](https://github.com/otto-nation/otto-workbench/commit/77320f847e78b76c2b5015132611a0881af10e8a)), closes [#1999](https://github.com/otto-nation/otto-workbench/issues/1999) [#2292](https://github.com/otto-nation/otto-workbench/issues/2292)
* **queue:** enforce env_allow, kill a job's command with its runner ([#2299](https://github.com/otto-nation/otto-workbench/issues/2299)) ([77f52f9](https://github.com/otto-nation/otto-workbench/commit/77f52f9fced4504b540a0a901634261000409ad2))
* **queue:** split otto-queue into agent and heavy classes ([#2260](https://github.com/otto-nation/otto-workbench/issues/2260)) ([fdf32ab](https://github.com/otto-nation/otto-workbench/commit/fdf32ab9b42806469388fedf2172ca9b55153931))
* **rebase:** plan pre-push fixes through the staged fix engine ([#2310](https://github.com/otto-nation/otto-workbench/issues/2310)) ([ba187bd](https://github.com/otto-nation/otto-workbench/commit/ba187bde3ad7ce10acc1e173faf85519a8e5da17))
* **review:** add an opt-in --publish verdict ([#2370](https://github.com/otto-nation/otto-workbench/issues/2370)) ([c670848](https://github.com/otto-nation/otto-workbench/commit/c670848df013684accfe46a5cb38486e79ab4a9a))
* **review:** announce the multi-phase pipeline as numbered stages ([#2321](https://github.com/otto-nation/otto-workbench/issues/2321)) ([96ad398](https://github.com/otto-nation/otto-workbench/commit/96ad3983e2dac1746928cd64b1f8dbd90d783541))
* **review:** inline Question and Verified threads in re-reviews ([#2368](https://github.com/otto-nation/otto-workbench/issues/2368)) ([14a9119](https://github.com/otto-nation/otto-workbench/commit/14a91198cf649102c7913cd8e2f7fbcfa12dfef5))
* **review:** keep findings on the fix commit's own lines out of the fix pass ([#2221](https://github.com/otto-nation/otto-workbench/issues/2221)) ([60b0673](https://github.com/otto-nation/otto-workbench/commit/60b0673992fa20319f7636960d8292d136c5243e))
* **review:** post an author-facing GitHub review body ([#2144](https://github.com/otto-nation/otto-workbench/issues/2144)) ([f97528b](https://github.com/otto-nation/otto-workbench/commit/f97528b333717e6caec820adf292b5f6a671576e))
* **review:** run self-review fixes through plan and implement stages ([#2312](https://github.com/otto-nation/otto-workbench/issues/2312)) ([5d5eb2f](https://github.com/otto-nation/otto-workbench/commit/5d5eb2fc986404c28fc9b6771ed72b373616a77a))
* **review:** show declined findings in the History finding counts ([#2424](https://github.com/otto-nation/otto-workbench/issues/2424)) ([c23a7a7](https://github.com/otto-nation/otto-workbench/commit/c23a7a719e73c296886e1c3af3510cfa66f77a13))
* **review:** stop the automatic fix pass after three non-clean rounds ([#2215](https://github.com/otto-nation/otto-workbench/issues/2215)) ([24d3668](https://github.com/otto-nation/otto-workbench/commit/24d3668ecf4817c30c8b28c02ccd26f135229048))
* **review:** use the deep tier for a single-agent review ([#2205](https://github.com/otto-nation/otto-workbench/issues/2205)) ([54387b9](https://github.com/otto-nation/otto-workbench/commit/54387b99a5b65938864c8f9ab809cd469b187ff8))
* **schema:** validate --schema-version literals against what pr serves ([#2346](https://github.com/otto-nation/otto-workbench/issues/2346)) ([9c10711](https://github.com/otto-nation/otto-workbench/commit/9c10711aa4f93f5135c1f0486e615b38e1beedfd))
* **session-brief:** prefix the session name with the PRs it acted on ([#2423](https://github.com/otto-nation/otto-workbench/issues/2423)) ([d797803](https://github.com/otto-nation/otto-workbench/commit/d7978037295a8149eb7e261b4f69f62ca5f92f74))
* **session-brief:** show the session's PRs in the pi footer ([#2420](https://github.com/otto-nation/otto-workbench/issues/2420)) ([8d8ab90](https://github.com/otto-nation/otto-workbench/commit/8d8ab904c76d80231d670915e1440478f2dab5c0))
* **session-spend:** show session spend by physical model ([#2150](https://github.com/otto-nation/otto-workbench/issues/2150)) ([6e9ade4](https://github.com/otto-nation/otto-workbench/commit/6e9ade4a92a71f058c51fe1caf5bd3169f339bb7))
* **skills:** choose rebase vs merge-main when updating a branch ([#2238](https://github.com/otto-nation/otto-workbench/issues/2238)) ([7169cdb](https://github.com/otto-nation/otto-workbench/commit/7169cdbfacaed89fb37cf070a47d391e4b431fdc))
* **slack:** add workbench-slack post and standup ([#2417](https://github.com/otto-nation/otto-workbench/issues/2417)) ([49b81fe](https://github.com/otto-nation/otto-workbench/commit/49b81fe51c54a0fcf983ddf17ecbe1c3bfcc7d5e)), closes [#2358](https://github.com/otto-nation/otto-workbench/issues/2358)
* **stages:** a stage body can end failed without raising ([#2337](https://github.com/otto-nation/otto-workbench/issues/2337)) ([2fc40c8](https://github.com/otto-nation/otto-workbench/commit/2fc40c85be06dba8ee459612c8d49ea603cf0e1d))
* **standup:** add approved_with_comments bucket and per-section prompts ([#2407](https://github.com/otto-nation/otto-workbench/issues/2407)) ([7341854](https://github.com/otto-nation/otto-workbench/commit/734185474d3a1e642bf7d08b15ea0447c92e16f5))
* **standup:** bucket PRs that still owe a review reply ([#2240](https://github.com/otto-nation/otto-workbench/issues/2240)) ([bae733f](https://github.com/otto-nation/otto-workbench/commit/bae733f8e487121dfee5bfadf59214339bafc91d))
* **standup:** split open PRs into distinct buckets ([#2250](https://github.com/otto-nation/otto-workbench/issues/2250)) ([a423fd8](https://github.com/otto-nation/otto-workbench/commit/a423fd8eabe4414b089cdf7727642ba372368bb6))
* **wiki-capture:** review transcripts on disk since last stamp ([#2207](https://github.com/otto-nation/otto-workbench/issues/2207)) ([c8a4e19](https://github.com/otto-nation/otto-workbench/commit/c8a4e19796f6820d164dc2e30b27ff921ceca8d3))
* **workspace:** archive/ is part of the plan and spec contract ([#2313](https://github.com/otto-nation/otto-workbench/issues/2313)) ([e7040ee](https://github.com/otto-nation/otto-workbench/commit/e7040ee7c06ef3f664597ed03792de8c7e0c6316))
* **workspace:** frontmatter contract for plans and specs ([#2269](https://github.com/otto-nation/otto-workbench/issues/2269)) ([36e19fa](https://github.com/otto-nation/otto-workbench/commit/36e19fa5a8cc2cafc453449274652b11ce67f582))
* **workspace:** give legacy plans and specs frontmatter, with a migration ([#2309](https://github.com/otto-nation/otto-workbench/issues/2309)) ([d2465b9](https://github.com/otto-nation/otto-workbench/commit/d2465b906d217e8c0ab9c99b896c08ea07b22192))
* **workspace:** one plans command replaces the workspace commands ([#2320](https://github.com/otto-nation/otto-workbench/issues/2320)) ([b24cd95](https://github.com/otto-nation/otto-workbench/commit/b24cd95e2d125b9f995a35854da601a0169da15a))
* **workspace:** workspace-doc-set moves a branch's plan and spec to a new status and PR ([#2277](https://github.com/otto-nation/otto-workbench/issues/2277)) ([7b40444](https://github.com/otto-nation/otto-workbench/commit/7b4044428f254ef295efdb1a360e3f894ab81f48))
* **workspace:** workspace-list reads plans and specs with metadata ([#2270](https://github.com/otto-nation/otto-workbench/issues/2270)) ([b249d90](https://github.com/otto-nation/otto-workbench/commit/b249d906ff31e682eaf905ae736f62814f4acab5))
* **zsh:** launch pi through a repo's mise run pi task from a terminal ([#2329](https://github.com/otto-nation/otto-workbench/issues/2329)) ([54f97c3](https://github.com/otto-nation/otto-workbench/commit/54f97c37104efc93fc5b9452d91f5fc7ee23c8a8))


### Bug Fixes

* **agent, pi:** support repo provider extensions and clean up extension container reading ([#2393](https://github.com/otto-nation/otto-workbench/issues/2393)) ([5ee8931](https://github.com/otto-nation/otto-workbench/commit/5ee89318674f686a151a3118ae703bd2a6772981))
* **agent:** do not pin a Claude alias into the tier env vars ([#2177](https://github.com/otto-nation/otto-workbench/issues/2177)) ([c5a0532](https://github.com/otto-nation/otto-workbench/commit/c5a05329aa870e30b72be35108f44aad30f32eba))
* **agent:** list pi's catalogue without project trust ([#2348](https://github.com/otto-nation/otto-workbench/issues/2348)) ([e4f514d](https://github.com/otto-nation/otto-workbench/commit/e4f514db11e3f266a5efe82af7825eb02d3061cd))
* **agent:** report pi stderr when a prompt exits non-zero ([#2386](https://github.com/otto-nation/otto-workbench/issues/2386)) ([dff0399](https://github.com/otto-nation/otto-workbench/commit/dff0399fff4edc91649731402e9e2f3b4dda1dff))
* **agent:** resolve extensions from default branch and handle unknown provider ([#2395](https://github.com/otto-nation/otto-workbench/issues/2395)) ([414dc37](https://github.com/otto-nation/otto-workbench/commit/414dc376bf6845ec57829b9a4f0e45721ff2e3f0))
* **agent:** stop git-guard reentering through PATH wrappers ([#2192](https://github.com/otto-nation/otto-workbench/issues/2192)) ([8a2e96a](https://github.com/otto-nation/otto-workbench/commit/8a2e96ad942c9455d8fe44c39f2b0dfad317aee3))
* **ai:** write retro and promote reports to the data root ([#2212](https://github.com/otto-nation/otto-workbench/issues/2212)) ([7810301](https://github.com/otto-nation/otto-workbench/commit/7810301e4bd53452f8d321328639f38494c12f28))
* **batch,pi:** collapse decided Now rows and parallelise session report ([#2142](https://github.com/otto-nation/otto-workbench/issues/2142)) ([a6dbb2a](https://github.com/otto-nation/otto-workbench/commit/a6dbb2a3688e58c23d423ff6a7799c1bfdcda34e))
* **batch,rebase:** sync start point; published is tracking==local ([#2143](https://github.com/otto-nation/otto-workbench/issues/2143)) ([1a6581a](https://github.com/otto-nation/otto-workbench/commit/1a6581a655e5cd24dcf6175e2a99a68f24ceabe2))
* **batch,zsh:** export Docker env in sh, trust fork-point mise, and polish sessions ([#2137](https://github.com/otto-nation/otto-workbench/issues/2137)) ([0308e04](https://github.com/otto-nation/otto-workbench/commit/0308e04904a8dc994129406def402665475fd2bd))
* **batch:** do not print --fix against the default-branch checkout ([#2180](https://github.com/otto-nation/otto-workbench/issues/2180)) ([0c6f852](https://github.com/otto-nation/otto-workbench/commit/0c6f852aee0a7bf35ae674c268aa0bbb63e841d8))
* **batch:** drop resolved live findings from the session report ([#2169](https://github.com/otto-nation/otto-workbench/issues/2169)) ([bc56ada](https://github.com/otto-nation/otto-workbench/commit/bc56ada7884b6cd933e9dd3664a1c8c0ddd2c7ac))
* **batch:** reconcile pushed branches, 1:1 replays, and session findings ([#2133](https://github.com/otto-nation/otto-workbench/issues/2133)) ([d8f7b9e](https://github.com/otto-nation/otto-workbench/commit/d8f7b9e577dfd195efecd39f28c3b9e0fa2052be))
* **batch:** report states what the queue reads, as status does ([#2357](https://github.com/otto-nation/otto-workbench/issues/2357)) ([b4829ed](https://github.com/otto-nation/otto-workbench/commit/b4829edbad4f4388f2a7801eefec2672b378aedc))
* **batch:** reuse existing worktree on target branch ([#2122](https://github.com/otto-nation/otto-workbench/issues/2122)) ([b650228](https://github.com/otto-nation/otto-workbench/commit/b650228c08fd78d751cdcdcf51ee354f9f36be31))
* **batch:** treat queued jobs as in progress; skip merge-state retries ([#2170](https://github.com/otto-nation/otto-workbench/issues/2170)) ([6922379](https://github.com/otto-nation/otto-workbench/commit/6922379e92b5618a65e4bcaaa22ca40fdd547ee5))
* **board:** rank Approved above Has Comments ([#2154](https://github.com/otto-nation/otto-workbench/issues/2154)) ([dd55d16](https://github.com/otto-nation/otto-workbench/commit/dd55d16d61fa71c88b8d921cefd8c03e72761197))
* **ci:** harden fix-tracking IDs, .github fallback, and blind ci_fix runs ([#2134](https://github.com/otto-nation/otto-workbench/issues/2134)) ([202c2a9](https://github.com/otto-nation/otto-workbench/commit/202c2a98afaee6493f64e1538f7ea3f87c525465))
* **claude:** merge enabledPlugins per plugin on sync ([#2304](https://github.com/otto-nation/otto-workbench/issues/2304)) ([3133297](https://github.com/otto-nation/otto-workbench/commit/31332972f636b4abc38dffbbaad338444b1ca15d))
* **config:** refuse a Claude alias as a tier in config set ([#2179](https://github.com/otto-nation/otto-workbench/issues/2179)) ([a0e4c4e](https://github.com/otto-nation/otto-workbench/commit/a0e4c4e999610e1e1f2df8851fc2ce336696fd80))
* **containment:** preserve HEAD position on snapshot restore ([#2264](https://github.com/otto-nation/otto-workbench/issues/2264)) ([4f3d514](https://github.com/otto-nation/otto-workbench/commit/4f3d5140c0ba0a6306f70165f6ddf076e31c333e))
* **dev-deps:** pin shellcheck in mise.toml for Homebrew machines ([#2380](https://github.com/otto-nation/otto-workbench/issues/2380)) ([ed6d507](https://github.com/otto-nation/otto-workbench/commit/ed6d5070041f706a24ffeca1ba3f8884a071789e))
* **fix:** block fix passes that leave nesting violations ([#2303](https://github.com/otto-nation/otto-workbench/issues/2303)) ([78c9de2](https://github.com/otto-nation/otto-workbench/commit/78c9de2ad46d2ecaacefa78fd1f877a110a88074))
* **fix:** contain a mid-pass HEAD move; retry a queue-busy commit ([#2294](https://github.com/otto-nation/otto-workbench/issues/2294)) ([1b9cc48](https://github.com/otto-nation/otto-workbench/commit/1b9cc4879d59b49d91a935d4db0cf38b4c2b65a0))
* **gh,rebase:** detect stacked squashes and stop refused clean picks ([#2141](https://github.com/otto-nation/otto-workbench/issues/2141)) ([312a085](https://github.com/otto-nation/otto-workbench/commit/312a0859c7240b2f8210a4741989becabedca4ab))
* **git:** list fetch URLs on partial-clone remotes ([#2188](https://github.com/otto-nation/otto-workbench/issues/2188)) ([5820436](https://github.com/otto-nation/otto-workbench/commit/58204367d63c0fa471b1667a4f3c8567070e486e))
* **git:** resolve pinned shellcheck in pre-push and check pin in dev-deps ([#2377](https://github.com/otto-nation/otto-workbench/issues/2377)) ([566b048](https://github.com/otto-nation/otto-workbench/commit/566b048370521be761db05b67eca20be91044f6e))
* **git:** surface regen stderr on success; pin unset regenerate ([#2353](https://github.com/otto-nation/otto-workbench/issues/2353)) ([b15bea8](https://github.com/otto-nation/otto-workbench/commit/b15bea81fd3faad8ff0e669f0f0c9359bb2a1a2d))
* **guards:** refuse foreground waiting otto-queue in interactive sessions ([#2416](https://github.com/otto-nation/otto-workbench/issues/2416)) ([ebac32d](https://github.com/otto-nation/otto-workbench/commit/ebac32d7c4a74e7bac0780362421d79ac05338c9))
* **herdr-app:** refresh board after review-decision post ([#2422](https://github.com/otto-nation/otto-workbench/issues/2422)) ([bc02fb2](https://github.com/otto-nation/otto-workbench/commit/bc02fb242750a99ffdd820c81d17baac8d068f53))
* **herdr-web:** an open PR fills the phone instead of overflowing ([#2259](https://github.com/otto-nation/otto-workbench/issues/2259)) ([a12871a](https://github.com/otto-nation/otto-workbench/commit/a12871a387ac655474cf2960f886a24896d250a7))
* **herdr-web:** refresh board after approve or request-changes post ([#2428](https://github.com/otto-nation/otto-workbench/issues/2428)) ([bcb6a6f](https://github.com/otto-nation/otto-workbench/commit/bcb6a6fe6a52c3552666e8336a91251031f3a6cf))
* **herdr:** do not start pr in the checkout cwd ([#2167](https://github.com/otto-nation/otto-workbench/issues/2167)) ([f5a72c4](https://github.com/otto-nation/otto-workbench/commit/f5a72c49f34a0aac67e4bdaba6c2381461d44a91))
* **herdr:** fill the PR detail frame to the split row height ([#2364](https://github.com/otto-nation/otto-workbench/issues/2364)) ([5f804e2](https://github.com/otto-nation/otto-workbench/commit/5f804e229d7efd3088d7e50cef6bab70909dc25f))
* **herdr:** full screen fills the window; boxes scroll with a bar ([#2227](https://github.com/otto-nation/otto-workbench/issues/2227)) ([520f670](https://github.com/otto-nation/otto-workbench/commit/520f670c5e69c04314ae7a9eb07cb95bcbd962a1))
* **herdr:** gate board polls on the target's load, not the poller's ([#2146](https://github.com/otto-nation/otto-workbench/issues/2146)) ([d256ba2](https://github.com/otto-nation/otto-workbench/commit/d256ba2e9020bca5aeae30fa78252890782dde16))
* **herdr:** group sessions by repo; copy session id; consistent sections ([#2224](https://github.com/otto-nation/otto-workbench/issues/2224)) ([5a5bc6f](https://github.com/otto-nation/otto-workbench/commit/5a5bc6f7dd5ff03a4c97a7cd9b0bc9212335f4fe))
* **herdr:** keep a started terminal only once herdr lists it ([#2124](https://github.com/otto-nation/otto-workbench/issues/2124)) ([3017227](https://github.com/otto-nation/otto-workbench/commit/3017227d0075a30feb891682a2a4124b24e66659))
* **herdr:** keep the panel's 900px max ([#2160](https://github.com/otto-nation/otto-workbench/issues/2160)) ([d993386](https://github.com/otto-nation/otto-workbench/commit/d993386c6260adaeafb4ab28cbf48c3cf45d75d4))
* **herdr:** keep the viewer's PRs off the Team board ([#2198](https://github.com/otto-nation/otto-workbench/issues/2198)) ([629f4e7](https://github.com/otto-nation/otto-workbench/commit/629f4e76e211824add07b299004b91f9c0c5da41))
* **herdr:** let the Focus box take input in full-screen ([#2379](https://github.com/otto-nation/otto-workbench/issues/2379)) ([64e015f](https://github.com/otto-nation/otto-workbench/commit/64e015f99bf3d5191d6d186c895cb25495f3aa80))
* **herdr:** model-picker row ids and mouse event handling ([#2138](https://github.com/otto-nation/otto-workbench/issues/2138)) ([de1bf6d](https://github.com/otto-nation/otto-workbench/commit/de1bf6deff310aa935fd978c2899403cb6034385))
* **herdr:** omit Esc overlay size so full screen stays clickable ([#2373](https://github.com/otto-nation/otto-workbench/issues/2373)) ([da63022](https://github.com/otto-nation/otto-workbench/commit/da63022d88fe77ee3e3dc3598465ab6e5a14721b))
* **herdr:** PR board review UX, Force review and cross-machine runs ([#2330](https://github.com/otto-nation/otto-workbench/issues/2330)) ([c116408](https://github.com/otto-nation/otto-workbench/commit/c11640862aa372d128136aad13f1c556d8e95eb8))
* **herdr:** read danger and warn colours through their status owners ([#2217](https://github.com/otto-nation/otto-workbench/issues/2217)) ([32fcea8](https://github.com/otto-nation/otto-workbench/commit/32fcea87cb552bac738830361c55caa7d6273c39))
* **herdr:** scroll the model picker list past the clip ([#2139](https://github.com/otto-nation/otto-workbench/issues/2139)) ([2c3732e](https://github.com/otto-nation/otto-workbench/commit/2c3732eef54113fa6db01cb752c024c0ee913c6a))
* **herdr:** stop sending --schema-version to pr batch cancel ([#2340](https://github.com/otto-nation/otto-workbench/issues/2340)) ([1bc38a5](https://github.com/otto-nation/otto-workbench/commit/1bc38a5515b1401f8ba81a8182ed15b043ac7c48))
* **herdr:** the web board shows a PR's allowed fields, not all but cwd ([#2129](https://github.com/otto-nation/otto-workbench/issues/2129)) ([7771b1d](https://github.com/otto-nation/otto-workbench/commit/7771b1d41133613dce6c2002437959df4d1e4913))
* **herdr:** warn when PR head moved since review ([#2228](https://github.com/otto-nation/otto-workbench/issues/2228)) ([d8813cf](https://github.com/otto-nation/otto-workbench/commit/d8813cf0775a833df9a32beeaf6a95ca29b607bb))
* **herdr:** wrap the Pi enabled models row in the Settings preview ([#2200](https://github.com/otto-nation/otto-workbench/issues/2200)) ([c684eac](https://github.com/otto-nation/otto-workbench/commit/c684eacff8168708f0ff983e53127a1945c1b19e))
* **lint:** batch ShellCheck at 20 files per process ([#2175](https://github.com/otto-nation/otto-workbench/issues/2175)) ([f176016](https://github.com/otto-nation/otto-workbench/commit/f176016f8f05bb25422ff4241c109a8208c8952e))
* **maintenance:** do not reap hook-owned lint or tasks ([#2172](https://github.com/otto-nation/otto-workbench/issues/2172)) ([5cd35b2](https://github.com/otto-nation/otto-workbench/commit/5cd35b2c10111cd3b72304eb31596843d06937f7))
* **memory:** key authored memory by hosted origin ([#2204](https://github.com/otto-nation/otto-workbench/issues/2204)) ([eba0071](https://github.com/otto-nation/otto-workbench/commit/eba0071c516a44a44d153b7e9042d48676b469cc))
* **migrations:** keep github.env in config; do not abort on leftovers ([#2193](https://github.com/otto-nation/otto-workbench/issues/2193)) ([cd0208c](https://github.com/otto-nation/otto-workbench/commit/cd0208cb54fec15fb67845ac9b2c1623d268be68))
* **mise:** wrap mise so pinned tools win on PATH ([#2147](https://github.com/otto-nation/otto-workbench/issues/2147)) ([3e766c3](https://github.com/otto-nation/otto-workbench/commit/3e766c384f68bfaf2e852c67d4f8cf78d2fac99b))
* **model-router:** route turn-0 planning to deep before pinning ([#2381](https://github.com/otto-nation/otto-workbench/issues/2381)) ([4c8b0d1](https://github.com/otto-nation/otto-workbench/commit/4c8b0d1ebf09d05f482215fd0434bcd18ee5bd47))
* **pi-sessions:** tighten prompt extraction and live-header fallback ([#2344](https://github.com/otto-nation/otto-workbench/issues/2344)) ([9219052](https://github.com/otto-nation/otto-workbench/commit/9219052c239222318f551ec35e78a79ddbe33257))
* **pi:** drop short writer timeout instead of blocking ([#2243](https://github.com/otto-nation/otto-workbench/issues/2243)) ([38c2f03](https://github.com/otto-nation/otto-workbench/commit/38c2f03adde70518756939f3673a8f58dad45649))
* **pi:** instruct timeout &lt;seconds&gt; &lt;cmd&gt; without coreutils prefix ([#2375](https://github.com/otto-nation/otto-workbench/issues/2375)) ([9dd13d5](https://github.com/otto-nation/otto-workbench/commit/9dd13d547c3d92a9b396e6a81e7cf63140e9c689))
* **pi:** list workbench/auto first in enabledModels ([#2158](https://github.com/otto-nation/otto-workbench/issues/2158)) ([b151d01](https://github.com/otto-nation/otto-workbench/commit/b151d01b391b62076e85341d1c43d6061399cd28))
* **pi:** log the classifier reply on an unrecognized turn-0 verdict ([#2402](https://github.com/otto-nation/otto-workbench/issues/2402)) ([2f692e8](https://github.com/otto-nation/otto-workbench/commit/2f692e8cec26ae0996442c9d90d279fb41ee0f46))
* **pi:** register fallback tools at session_start and centralize names ([#2412](https://github.com/otto-nation/otto-workbench/issues/2412)) ([43706a2](https://github.com/otto-nation/otto-workbench/commit/43706a22a517f9025019103c3e546a1bff4edd2d))
* **pi:** retry tier read that could not run instead of caching none ([#2404](https://github.com/otto-nation/otto-workbench/issues/2404)) ([58b7241](https://github.com/otto-nation/otto-workbench/commit/58b72412125a6c05242667e1358cd9489405eed6))
* **pi:** scan the Linear release version in upstream-guard ([#2125](https://github.com/otto-nation/otto-workbench/issues/2125)) ([c98cf48](https://github.com/otto-nation/otto-workbench/commit/c98cf486f305099d80d4047a5575adc9f1275754))
* **pi:** show Auto spend on footer ([#2155](https://github.com/otto-nation/otto-workbench/issues/2155)) ([2ae1e36](https://github.com/otto-nation/otto-workbench/commit/2ae1e363ca58008d7844ebdd8094c545382d6d63))
* **pi:** stamp Gemini 4 thought signatures; keep postmortems on deep ([#2249](https://github.com/otto-nation/otto-workbench/issues/2249)) ([15797ee](https://github.com/otto-nation/otto-workbench/commit/15797ee1c9c851965af66d4a3ae1fa15e7cff721))
* **pi:** stop models passing dropped bash timeouts ([#2252](https://github.com/otto-nation/otto-workbench/issues/2252)) ([6ad9ab5](https://github.com/otto-nation/otto-workbench/commit/6ad9ab5a8e721776da01571fc9393b978ba514cc))
* **pi:** stop the installer's pi link shadowing a repo's mise pin ([#2326](https://github.com/otto-nation/otto-workbench/issues/2326)) ([6eba0a2](https://github.com/otto-nation/otto-workbench/commit/6eba0a2b7809f6084579911318f21d5387b5ed3b))
* **pi:** use replacement ctx in otto-clear after newSession ([#2418](https://github.com/otto-nation/otto-workbench/issues/2418)) ([667f466](https://github.com/otto-nation/otto-workbench/commit/667f46602647137e1b8c239ad988b00ae898b135))
* **plan-stage:** enforce field contract between template and parser ([#2265](https://github.com/otto-nation/otto-workbench/issues/2265)) ([8a73a37](https://github.com/otto-nation/otto-workbench/commit/8a73a3743be683ee7377cd81989b6ba36c5c2784))
* **pr-comments:** keep review-bot comments and mark read findings owed ([#2376](https://github.com/otto-nation/otto-workbench/issues/2376)) ([bd9b291](https://github.com/otto-nation/otto-workbench/commit/bd9b291828de88eb89e95bb77b505bab70e7f0b3))
* **pr:** adopt rb-* on --settle and preflight unanswered handbacks ([#2140](https://github.com/otto-nation/otto-workbench/issues/2140)) ([7313b76](https://github.com/otto-nation/otto-workbench/commit/7313b7634863f607d6df3bdd66aff4aa0e10e71a))
* **pr:** bound schema-spawn tests with LAUNCH ([#2235](https://github.com/otto-nation/otto-workbench/issues/2235)) ([88edd13](https://github.com/otto-nation/otto-workbench/commit/88edd1308a53c97e10eec8d33cdbb3628419299d))
* **pr:** cite commit in addressed summary rows ([#2190](https://github.com/otto-nation/otto-workbench/issues/2190)) ([c9acc8a](https://github.com/otto-nation/otto-workbench/commit/c9acc8aeda0060d68141ceac612f575d76f82100))
* **pr:** classify --no-verify pushes as light ([#2161](https://github.com/otto-nation/otto-workbench/issues/2161)) ([b2a8dd1](https://github.com/otto-nation/otto-workbench/commit/b2a8dd1ad48378c4b66a1dd177698df185ca844d))
* **pr:** do not resolve unverified comment threads ([#2191](https://github.com/otto-nation/otto-workbench/issues/2191)) ([f9b1da9](https://github.com/otto-nation/otto-workbench/commit/f9b1da98430e122427426dc39c03ddc0a4f2523b))
* **pr:** do not time out git merge in pr update ([#2281](https://github.com/otto-nation/otto-workbench/issues/2281)) ([6a3618b](https://github.com/otto-nation/otto-workbench/commit/6a3618bd794e0832e1ff57fc117692f59391144f))
* **pr:** explain review.once_except refusals; warn on conflicting rules ([#2274](https://github.com/otto-nation/otto-workbench/issues/2274)) ([145919e](https://github.com/otto-nation/otto-workbench/commit/145919e0165465fbbdf601317616d787fda4354b))
* **pr:** fail a dead fetch; point ready-PR notices at the timeline ([#2248](https://github.com/otto-nation/otto-workbench/issues/2248)) ([2cb4b97](https://github.com/otto-nation/otto-workbench/commit/2cb4b971773d7e792e573adb7fd91a5baab0abf8))
* **pr:** guard --fix resolutions against dropped changes ([#2301](https://github.com/otto-nation/otto-workbench/issues/2301)) ([81a459c](https://github.com/otto-nation/otto-workbench/commit/81a459cde9c013c9dadbd4cd9e90f050750f3cb6))
* **pr:** ignore HTML-commented headings in PR templates ([#2222](https://github.com/otto-nation/otto-workbench/issues/2222)) ([8e25dd0](https://github.com/otto-nation/otto-workbench/commit/8e25dd0219a00a63315f904149bd7bcd55f205d9))
* **pr:** keep CI failure logs out of the agent prompt ([#2145](https://github.com/otto-nation/otto-workbench/issues/2145)) ([e50d491](https://github.com/otto-nation/otto-workbench/commit/e50d491be6ac8b84260dba7fdd590d0624131c06))
* **pr:** keep generated PR text off unstated risk claims ([#2359](https://github.com/otto-nation/otto-workbench/issues/2359)) ([c2c28ce](https://github.com/otto-nation/otto-workbench/commit/c2c28ce771ebab0d63d7285300ddb196e83a6159))
* **pr:** keep the verify gate's verdict on comment entries ([#2347](https://github.com/otto-nation/otto-workbench/issues/2347)) ([3fb5db2](https://github.com/otto-nation/otto-workbench/commit/3fb5db24d71d05dfd20ed32b076b514dff699d4e))
* **pr:** name the reviewed commit and HEAD when the self-review gate fires ([#2296](https://github.com/otto-nation/otto-workbench/issues/2296)) ([af289ab](https://github.com/otto-nation/otto-workbench/commit/af289ab53ca08da243272277004dc7e5abf1c472))
* **pr:** omit own reply-wrapper reviews from the reviewer dashboard ([#2425](https://github.com/otto-nation/otto-workbench/issues/2425)) ([4010df2](https://github.com/otto-nation/otto-workbench/commit/4010df2cf0e5651d0610c86a3bbc1b0faa045f0b))
* **pr:** open a PR when title generation fails after push ([#2241](https://github.com/otto-nation/otto-workbench/issues/2241)) ([fac8ca7](https://github.com/otto-nation/otto-workbench/commit/fac8ca77a6147a1fce340ec2334e39704528a486))
* **pr:** post open questions separately from addressed decisions ([#2202](https://github.com/otto-nation/otto-workbench/issues/2202)) ([6a816d2](https://github.com/otto-nation/otto-workbench/commit/6a816d25e144581aefded5e1085d8fe6190a2731))
* **pr:** print merge-conflict next steps after pr update ([#2282](https://github.com/otto-nation/otto-workbench/issues/2282)) ([9c51deb](https://github.com/otto-nation/otto-workbench/commit/9c51debb3ddd2727ae810f35749f88a57756230d))
* **pr:** refuse --finish --post before push or thread resolve ([#2318](https://github.com/otto-nation/otto-workbench/issues/2318)) ([6ae4308](https://github.com/otto-nation/otto-workbench/commit/6ae4308fd9b3c1c7e24f8e8f309463357ea09cf3))
* **pr:** refuse skip-review unless coverage SHA is HEAD ([#2242](https://github.com/otto-nation/otto-workbench/issues/2242)) ([35a6022](https://github.com/otto-nation/otto-workbench/commit/35a6022c4aea75e86bc6100be21d3f82271c2844))
* **pr:** reject unknown thread IDs from triage output ([#2284](https://github.com/otto-nation/otto-workbench/issues/2284)) ([adabd21](https://github.com/otto-nation/otto-workbench/commit/adabd21aab43da9c3ffc9aaf9f7ba89daf03c9b2))
* **pr:** scope Questions bullets; settle review-body replies ([#2345](https://github.com/otto-nation/otto-workbench/issues/2345)) ([dd84396](https://github.com/otto-nation/otto-workbench/commit/dd843969ad9e43711dc6d05779dafb0d916ceaa5))
* **pr:** settle review-body duplicates and align handback/reply gates ([#2392](https://github.com/otto-nation/otto-workbench/issues/2392)) ([e0f5fd5](https://github.com/otto-nation/otto-workbench/commit/e0f5fd51b5ba9a138884ac0e5c4e000b49c933a2))
* **pr:** surface settle hints and scope unattributed warnings ([#2421](https://github.com/otto-nation/otto-workbench/issues/2421)) ([723d727](https://github.com/otto-nation/otto-workbench/commit/723d72706cfec855d8b1488aa6a99bd9ff30e91c))
* **pr:** triage optional follow-up suggestions as decisions, not invalid ([#2409](https://github.com/otto-nation/otto-workbench/issues/2409)) ([ba5e80d](https://github.com/otto-nation/otto-workbench/commit/ba5e80dc8b50d8ce86aa3f1a4b5a3170a02b3d18))
* **queue:** do not require host estimate inside cgroup ([#2178](https://github.com/otto-nation/otto-workbench/issues/2178)) ([1d33bda](https://github.com/otto-nation/otto-workbench/commit/1d33bda4de84147c67a4d0a86e06039b64c0b299))
* **queue:** fail tickets behind an unclaimed job ([#2165](https://github.com/otto-nation/otto-workbench/issues/2165)) ([8d62ba1](https://github.com/otto-nation/otto-workbench/commit/8d62ba10239d0635c84a521c0fa366e8e59e2541))
* **queue:** keep mem_reserve off slice headroom ([#2168](https://github.com/otto-nation/otto-workbench/issues/2168)) ([063cd35](https://github.com/otto-nation/otto-workbench/commit/063cd351cecd0117a46fa895212fba4c5de5a96d))
* **queue:** preserve push tempfail; show status blocks; raise hold wait ([#2410](https://github.com/otto-nation/otto-workbench/issues/2410)) ([d2ec1e8](https://github.com/otto-nation/otto-workbench/commit/d2ec1e812b296e7c223b644027095cd0312a37fe))
* **queue:** require host room for the first heavy entry ([#2153](https://github.com/otto-nation/otto-workbench/issues/2153)) ([95d7c60](https://github.com/otto-nation/otto-workbench/commit/95d7c60746613d28ef0aa94df816ed4d6c6ef83e))
* **queue:** resolve heavy_repos from the command's target repo ([#2297](https://github.com/otto-nation/otto-workbench/issues/2297)) ([38c7efa](https://github.com/otto-nation/otto-workbench/commit/38c7efab7a80a684768d8cb7aa97b87ea90eb6cc))
* **queue:** skip host room for in-process heavy tickets ([#2162](https://github.com/otto-nation/otto-workbench/issues/2162)) ([4a37093](https://github.com/otto-nation/otto-workbench/commit/4a3709384018df7336a9ef15661a6c9ace79ca0c))
* **queue:** skip host-blocked jobs when admitting tickets ([#2184](https://github.com/otto-nation/otto-workbench/issues/2184)) ([275dc55](https://github.com/otto-nation/otto-workbench/commit/275dc55b5391ba69684d273f36dac2f9b16e26a1))
* **rebase:** accept a squashed branch whose tree matches origin ([#2176](https://github.com/otto-nation/otto-workbench/issues/2176)) ([5e3f57c](https://github.com/otto-nation/otto-workbench/commit/5e3f57c57c9f2355cd459b4210facac680278efd))
* **rebase:** allow relocated blocks in survival audit and clear requeued picks ([#2136](https://github.com/otto-nation/otto-workbench/issues/2136)) ([9a768dd](https://github.com/otto-nation/otto-workbench/commit/9a768ddc3978af8418f99fe7397e45f4d22b8f1d))
* **rebase:** do not flag an onto-rename as a one-sided deletion ([#2173](https://github.com/otto-nation/otto-workbench/issues/2173)) ([00364f7](https://github.com/otto-nation/otto-workbench/commit/00364f719be3254da206fc81a57e63e980be6d50))
* **rebase:** report generated resolution when no file went to the AI ([#2390](https://github.com/otto-nation/otto-workbench/issues/2390)) ([15078a0](https://github.com/otto-nation/otto-workbench/commit/15078a06e2ff42d1537ceecdaeb45b78121dd0b7))
* **rebase:** retry stale regeneration at tip, hold push, and fix resume ([#2135](https://github.com/otto-nation/otto-workbench/issues/2135)) ([3698f39](https://github.com/otto-nation/otto-workbench/commit/3698f39ecf81590a2e23f10c0c244245fbac7c69))
* **retro:** fail closed while RETRO.md is undrained ([#2206](https://github.com/otto-nation/otto-workbench/issues/2206)) ([e5c2234](https://github.com/otto-nation/otto-workbench/commit/e5c2234cca221ed87648e102a51153483f397c64))
* **retro:** log per-PR fetch progress on a first scan ([#2223](https://github.com/otto-nation/otto-workbench/issues/2223)) ([1e30ead](https://github.com/otto-nation/otto-workbench/commit/1e30eadefc956dec2a80c56c5e3b99dd412f3f96))
* **review,herdr:** paginate PR files and close incomplete coverage ([#2396](https://github.com/otto-nation/otto-workbench/issues/2396)) ([3a726f7](https://github.com/otto-nation/otto-workbench/commit/3a726f7345c6422bdd05ddb49f169c0a8f92db28))
* **review:** budget gemini-4-neon when the catalogue cannot be read ([#2220](https://github.com/otto-nation/otto-workbench/issues/2220)) ([7825d01](https://github.com/otto-nation/otto-workbench/commit/7825d01c229111ecfc7538714ab194e8999b2b98))
* **review:** diagnose unusable focus expansion output ([#2374](https://github.com/otto-nation/otto-workbench/issues/2374)) ([4f20717](https://github.com/otto-nation/otto-workbench/commit/4f207176ef7013039f39f92e4bed63d0b9feec25))
* **review:** move a finding onto its evidence; accept thread sids as declines ([#2398](https://github.com/otto-nation/otto-workbench/issues/2398)) ([31f61c4](https://github.com/otto-nation/otto-workbench/commit/31f61c495e1b58ad371800b5b43e80bfc6b7f8b1))
* **review:** parse pretty wt JSON; trust mise on new worktrees ([#2166](https://github.com/otto-nation/otto-workbench/issues/2166)) ([8918ffc](https://github.com/otto-nation/otto-workbench/commit/8918ffcf69c68037678595d8e26f15dea760c7b2))
* **review:** preserve prior review state and treat --help as non-writing ([#2387](https://github.com/otto-nation/otto-workbench/issues/2387)) ([8af95f3](https://github.com/otto-nation/otto-workbench/commit/8af95f3d1102e9a8af141ff0bdab6e137cf62c5a))
* **review:** publish verdict follows the verdict the comment states ([#2419](https://github.com/otto-nation/otto-workbench/issues/2419)) ([3d61496](https://github.com/otto-nation/otto-workbench/commit/3d61496777abac98b214053fd7babc52c3817379))
* **review:** reject own-run declines at ingest and trail group declines ([#2415](https://github.com/otto-nation/otto-workbench/issues/2415)) ([fd4778b](https://github.com/otto-nation/otto-workbench/commit/fd4778be67153e0792a17517c9031a6464acd7ff))
* **rules:** stop telling agents to pass pr create --assignee ([#2333](https://github.com/otto-nation/otto-workbench/issues/2333)) ([f76fdc7](https://github.com/otto-nation/otto-workbench/commit/f76fdc7f2f1295b87a437d159ccbbfb63471cd41))
* **skills:** give /anatomy an imperative Steps section ([#2251](https://github.com/otto-nation/otto-workbench/issues/2251)) ([e9e4ec2](https://github.com/otto-nation/otto-workbench/commit/e9e4ec2abb34f593ca1ed490fb050c783cdb3dc1))
* **standup:** count bot threads as owed and split drafts with comments ([#2378](https://github.com/otto-nation/otto-workbench/issues/2378)) ([15ce3c2](https://github.com/otto-nation/otto-workbench/commit/15ce3c29b08cc26820391b494b30910b4e4a3089))
* **standup:** derive owed review bodies from GitHub ([#2273](https://github.com/otto-nation/otto-workbench/issues/2273)) ([ace1b26](https://github.com/otto-nation/otto-workbench/commit/ace1b26a45054d29c5212f9c2d7f935a0f2f899d))
* **standup:** drop the prompt from Ready for re-review ([#2430](https://github.com/otto-nation/otto-workbench/issues/2430)) ([a81b790](https://github.com/otto-nation/otto-workbench/commit/a81b790df19939327bb922b5a747430497932397))
* **standup:** ignore bot-only threads in comments_needing_address ([#2319](https://github.com/otto-nation/otto-workbench/issues/2319)) ([d98b08f](https://github.com/otto-nation/otto-workbench/commit/d98b08f7d7647496936f260d6a16298dc390aaf6))
* **standup:** keep unsettled seen comments owed; filter merged search ([#2342](https://github.com/otto-nation/otto-workbench/issues/2342)) ([568f414](https://github.com/otto-nation/otto-workbench/commit/568f414bf760d51adce91d4e2f84bc2b1db8935b))
* **standup:** stop treating a failed gh list as no PRs ([#2214](https://github.com/otto-nation/otto-workbench/issues/2214)) ([dfff19a](https://github.com/otto-nation/otto-workbench/commit/dfff19a516a482c49199da19ff50a64021946522))
* **standup:** surface blockers on approved PRs ([#2234](https://github.com/otto-nation/otto-workbench/issues/2234)) ([582f77e](https://github.com/otto-nation/otto-workbench/commit/582f77edf7d2061e2601060138a1627a9ad1cd6d))
* **test:** point the ToolParser fixture at pr update, not the removed pr rebase ([#2298](https://github.com/otto-nation/otto-workbench/issues/2298)) ([17bfc7d](https://github.com/otto-nation/otto-workbench/commit/17bfc7df25092199587e35105162ca32211acdfd))
* **test:** schema contract test reads a fully read wt list row ([#2279](https://github.com/otto-nation/otto-workbench/issues/2279)) ([e31124e](https://github.com/otto-nation/otto-workbench/commit/e31124eb1f576762162cbd306a2cf98350dfe6df))
* **wiki:** drain log entries and own ingest frontmatter ([#2253](https://github.com/otto-nation/otto-workbench/issues/2253)) ([92125e2](https://github.com/otto-nation/otto-workbench/commit/92125e241b0c3b61efb120f96f3a49649619a782))
* **workspace:** preserve letter case when normalizing plan names ([#2366](https://github.com/otto-nation/otto-workbench/issues/2366)) ([28aa1be](https://github.com/otto-nation/otto-workbench/commit/28aa1bee172da7098cea98477efe3e0249e3bff7))
* **wt-cleanup:** skip worktrees whose state wt list could not read ([#2278](https://github.com/otto-nation/otto-workbench/issues/2278)) ([0e670fa](https://github.com/otto-nation/otto-workbench/commit/0e670fad706ee9f329903458b2f370e4322bd238))


### Performance Improvements

* **pre-push:** cap pytest and fall back to --direct ([#2203](https://github.com/otto-nation/otto-workbench/issues/2203)) ([ac09636](https://github.com/otto-nation/otto-workbench/commit/ac09636400217a86bce03073bc0f5f0c34c5019a))


### Dependencies

* bump @otto-nation/brand to 2.2.0 ([#2236](https://github.com/otto-nation/otto-workbench/issues/2236)) ([d3a7cc4](https://github.com/otto-nation/otto-workbench/commit/d3a7cc49bf024f5ef14e5a34744f8387f9e16c1e))


### Code Refactoring

* **ai:** move agent protocols to ai/agents ([#2182](https://github.com/otto-nation/otto-workbench/issues/2182)) ([6071c5e](https://github.com/otto-nation/otto-workbench/commit/6071c5e8242faace2d2d2d71e0169a712263b339))
* **ai:** move anatomy and ceiling-debt to .agents/ ([#2369](https://github.com/otto-nation/otto-workbench/issues/2369)) ([596d075](https://github.com/otto-nation/otto-workbench/commit/596d0759d9efd79ad11ab7439f42b3b75708f9a0))
* **ai:** rename mocks to prototypes; prototypes frontmatter field ([#2343](https://github.com/otto-nation/otto-workbench/issues/2343)) ([d050aba](https://github.com/otto-nation/otto-workbench/commit/d050aba9418d150aa08875173f32bdbf8aee967a))
* **ai:** rename pr-comments skill to pr-threads ([#2391](https://github.com/otto-nation/otto-workbench/issues/2391)) ([25f567d](https://github.com/otto-nation/otto-workbench/commit/25f567d7bbb9e79b80fdab1109cae4bd653e687d))
* **ai:** slim global rules, tool context, and skill descriptions ([#2426](https://github.com/otto-nation/otto-workbench/issues/2426)) ([4d36f01](https://github.com/otto-nation/otto-workbench/commit/4d36f0115d15b6f57a162800d902d10184681253))
* **batch:** admit pr batch steps through otto-queue ([#2123](https://github.com/otto-nation/otto-workbench/issues/2123)) ([a0e418e](https://github.com/otto-nation/otto-workbench/commit/a0e418ed513e7b933963c41957a2d8fc794cbee6))
* **batch:** one owner for the queue-backed schema threshold ([#2356](https://github.com/otto-nation/otto-workbench/issues/2356)) ([449eb53](https://github.com/otto-nation/otto-workbench/commit/449eb536ff8bc856a694c4b8e2665d1e6f216254))
* **herdr:** share PR board batch orchestration in _lib ([#2305](https://github.com/otto-nation/otto-workbench/issues/2305)) ([c0347d6](https://github.com/otto-nation/otto-workbench/commit/c0347d61de9e29e4f98ffec1f1f837ab45f137ae))
* **pi:** drop turn-0 routing classifier from model-router ([#2405](https://github.com/otto-nation/otto-workbench/issues/2405)) ([d9201f2](https://github.com/otto-nation/otto-workbench/commit/d9201f2ad71f70be06cf61cf1b73463f40430fba))
* **pi:** rename model-router /handoff to /otto-handoff ([#2388](https://github.com/otto-nation/otto-workbench/issues/2388)) ([6f0e61d](https://github.com/otto-nation/otto-workbench/commit/6f0e61d5af75fa2ae42782f71388008ae4abc80b))
* **plans:** share the rate-limit and auth markers and the backup layout ([#2324](https://github.com/otto-nation/otto-workbench/issues/2324)) ([0c9db07](https://github.com/otto-nation/otto-workbench/commit/0c9db0734297474eebca5b0e55280cb6e043de44))
* **queue:** skip the ledger for light work that gets a slot ([#2367](https://github.com/otto-nation/otto-workbench/issues/2367)) ([2a1d98a](https://github.com/otto-nation/otto-workbench/commit/2a1d98a81634b2efd06c3362d4b31997daee3e91))
* **review:** hold static violations as typed record data ([#2302](https://github.com/otto-nation/otto-workbench/issues/2302)) ([2786c5c](https://github.com/otto-nation/otto-workbench/commit/2786c5c12c361ca73d57a6078157a519dfef1d95))
* **rules:** load procedural rules on demand as skills ([#2174](https://github.com/otto-nation/otto-workbench/issues/2174)) ([da38b5e](https://github.com/otto-nation/otto-workbench/commit/da38b5ecb1840a083181cca76face362c4868b62))

## [2.0.0](https://github.com/otto-nation/otto-workbench/compare/v1.47.0...v2.0.0) (2026-11-10)


### ⚠ BREAKING CHANGES

* **batch:** pr batch next is removed; use pr batch report --format json.
* **batch:** pr batch resolve (incl. --dry-run) and pr batch status --decision are removed; the report drops next and counts.open_decisions (report schema 2, served as pr --schema-version 2 for status/next/report); run_summary drops next; run/resume never exit 10; decision_created, decision_resolved and run_waiting events are gone, and run_finished drops open_decisions; pr batch next prints the report JSON with a deprecation hint; a queued resolve request is rejected to requests/rejected/.
* **batch:** pr batch run --auto-publish takes only ff: at item close it pushes a clean fast-forward (pr push --expect) and never force-pushes, posts a closeout or files an issue; --auto-publish STEPS is removed. pr batch resume now converts a waiting or interrupted run started before schema 2: its open decisions become findings, one-way. run_started.auto_publish is "ff" or null.
* **batch:** pr batch run no longer runs AI or review by default: rebase runs pr rebase --no-push, ci reads CI without --fix, comments starts no child, and --steps defaults to rebase,ci,comments (review needs --with-review). Opt in with --with-ai=rebase,ci,comments and --with-review. A new run never waits on a decision: what needs a person is recorded as findings, shown by pr batch report, and the run exits 0.
* **rebase:** pr rebase without --fix now aborts the rebase (tree clean, exit 3) on any conflict it cannot resolve by declared regeneration; pass --stop-on-conflict to keep the paused tree
* **batch:** pr batch run no longer accepts --watch-ci, and run_finished no longer carries ci_not_rechecked
* **agent:** WORKBENCH_AI_PROVIDER is no longer read and is refused while set. Write provider/id in models.<tier>, agent.phases.<phase>.model, WORKBENCH_AI_MODEL or --model, and unset the variable.
* **config:** agent.model and agent.provider are removed; set models.<tier> (the 20261024 migrations carry existing values into every tier). PhaseSpec.model is replaced by PhaseSpec.tier, phase_provider by phase_settings, and resolve_model is gone.
* **agent:** phases no longer default to the `sonnet` tier, and AI_SONNET_MODEL / AI_OPUS_MODEL / AI_HAIKU_MODEL / ANTHROPIC_DEFAULT_*_MODEL no longer feed dispatch. Set agent.model (the 20261021 migration carries AI_SONNET_MODEL into it, or `sonnet` on the Claude backend). A Pi run with agent.provider set and no model now stops at preflight.
* **packages:** component brew is renamed to packages; install.yml state migrates
* **task:** command:task — the task --global wrapper is removed; task on PATH is go-task, brew:dump runs from the repo's own Taskfile, and brew:install is replaced by otto-workbench install
* **ai:** task commit, commit:reword, review, pr:review and ai:setup are removed, AI_COMMAND is no longer read, and the ci-cd agent is deleted; use pr create, pr describe and pr review, and ai/setup.sh to scaffold the GH_TOKEN file
* **pr:** task pr:update is removed; use pr describe [--post] with --title/--body/--closes as needed.
* **review:** the `claude-review` command is now `review`. Invocations of `claude-review` fail once the symlink is removed; use `review` or `pr review`.
* **mcp:** `bin/local/validate-tool-schema` is removed. Nothing invokes it but `validate-all`, which discovers validators by glob.
* **config:** the config key issues.jira_url is now issues.base_url. The machine-wide and container scopes are migrated automatically; a repo's own committed .workbench.yml is only warned about and needs a commit from its owner. An unmigrated key is dropped by the loader, which costs the issue link in reviews rather than raising an error.

### Features

* **agent:** check each model against its provider before a run ([#1791](https://github.com/otto-nation/otto-workbench/issues/1791)) ([782fc4e](https://github.com/otto-nation/otto-workbench/commit/782fc4e2dac6405e963c8f5f8e11edd691de5a56))
* **agent:** choose the AI backend explicitly, and let Pi review without ~/.claude ([#1422](https://github.com/otto-nation/otto-workbench/issues/1422)) ([296fd18](https://github.com/otto-nation/otto-workbench/commit/296fd1858163bf58c6feda17937d7af6d0244449))
* **agent:** guard git in the fix worktree ([#1856](https://github.com/otto-nation/otto-workbench/issues/1856)) ([72ff693](https://github.com/otto-nation/otto-workbench/commit/72ff693cece381d16dd7a09687a4ad38a8b414f5))
* **agent:** pass each phase's thinking level to claude as --effort ([#1784](https://github.com/otto-nation/otto-workbench/issues/1784)) ([3ed52d3](https://github.com/otto-nation/otto-workbench/commit/3ed52d3658079124dd7d3b0ec01d392448208b11))
* **agents:** make AGENTS.md the project instructions file ([#1688](https://github.com/otto-nation/otto-workbench/issues/1688)) ([529b70c](https://github.com/otto-nation/otto-workbench/commit/529b70ce5cc973d0603cc6671776a6cad863d0c2))
* **ai:** canary for the --add-dir rules-loading coupling ([#1387](https://github.com/otto-nation/otto-workbench/issues/1387)) ([110c2de](https://github.com/otto-nation/otto-workbench/commit/110c2de68ef9f5d33cf603a6e00f5227413e9b2a))
* **ai:** context.compact_at caps where every harness compacts ([#1785](https://github.com/otto-nation/otto-workbench/issues/1785)) ([36acc70](https://github.com/otto-nation/otto-workbench/commit/36acc7057284c9f57a8f79f9fd702fc3e572d938))
* **ai:** install rtk and worktrunk through mise when Homebrew is absent ([#1664](https://github.com/otto-nation/otto-workbench/issues/1664)) ([2b0e2b4](https://github.com/otto-nation/otto-workbench/commit/2b0e2b4aed416a044d8e4b3906777598555e39e8))
* **ai:** read sessions from every harness, not just Claude ([#1347](https://github.com/otto-nation/otto-workbench/issues/1347)) ([4715e5d](https://github.com/otto-nation/otto-workbench/commit/4715e5d337bc93d1594bcafc3bce1300d87f7010))
* **ai:** read the tree-validation lock in both harnesses ([#1523](https://github.com/otto-nation/otto-workbench/issues/1523)) ([34c8d9c](https://github.com/otto-nation/otto-workbench/commit/34c8d9c852e05fb9713b0d28b5f7919600e4e70e))
* **ai:** refuse issue filing and PR writes from subagents ([#1756](https://github.com/otto-nation/otto-workbench/issues/1756)) ([5224863](https://github.com/otto-nation/otto-workbench/commit/522486342b2d5f4a79c834fa3bee4aa3b1f3cca6))
* **batch:** a pr batch status an agent can act on ([#1691](https://github.com/otto-nation/otto-workbench/issues/1691)) ([1388e4a](https://github.com/otto-nation/otto-workbench/commit/1388e4ace2c062f0f5305e36d6f66a1476e80732))
* **batch:** add pr batch report with per-PR session commands ([#1845](https://github.com/otto-nation/otto-workbench/issues/1845)) ([c85953f](https://github.com/otto-nation/otto-workbench/commit/c85953f6bffeba284f7c8118e5c6ff0666247f87))
* **batch:** add pr-batch skill and pr batch resume --steps ([#1820](https://github.com/otto-nation/otto-workbench/issues/1820)) ([32f0ed2](https://github.com/otto-nation/otto-workbench/commit/32f0ed265ff6780421899d2871b249c48546a268))
* **batch:** admit steps against every driver on the machine ([#1766](https://github.com/otto-nation/otto-workbench/issues/1766)) ([61f97d4](https://github.com/otto-nation/otto-workbench/commit/61f97d426002e96ced12966008d75d71363b6186))
* **batch:** auto-publish ff only; convert v1 runs on resume ([#1855](https://github.com/otto-nation/otto-workbench/issues/1855)) ([2c83891](https://github.com/otto-nation/otto-workbench/commit/2c838911e042e1271b0a3a965165cfefa3ba593a))
* **batch:** classify steps from the tree and add CI step and publish ([#1650](https://github.com/otto-nation/otto-workbench/issues/1650)) ([6d6110e](https://github.com/otto-nation/otto-workbench/commit/6d6110e424fa7ef970cb522545b9d0578a90c3c4))
* **batch:** lock each batch per repo it covers ([#1768](https://github.com/otto-nation/otto-workbench/issues/1768)) ([168de31](https://github.com/otto-nation/otto-workbench/commit/168de31beaa1cdb347c197b8fd75a8782f20dc8c))
* **batch:** pay closeout debt pr recorded as owed ([#1692](https://github.com/otto-nation/otto-workbench/issues/1692)) ([c9f3202](https://github.com/otto-nation/otto-workbench/commit/c9f3202519cb6ae1ee6ce180113e890a0b21e1f3))
* **batch:** rebase only conflicting PRs; Open board by placement ([#1936](https://github.com/otto-nation/otto-workbench/issues/1936)) ([d51acb8](https://github.com/otto-nation/otto-workbench/commit/d51acb87a84b23ae692a66aee979f6630870646e))
* **batch:** remove pr batch resolve and the decision lifecycle ([#1858](https://github.com/otto-nation/otto-workbench/issues/1858)) ([14ea0af](https://github.com/otto-nation/otto-workbench/commit/14ea0af5b65be17383274880b2242a3495e7ca01))
* **batch:** remove the deprecated pr batch next alias ([#1863](https://github.com/otto-nation/otto-workbench/issues/1863)) ([960a009](https://github.com/otto-nation/otto-workbench/commit/960a00990270e9b29bdca53ce45b1a5b149aebdd))
* **batch:** run unattended by default and record findings ([#1853](https://github.com/otto-nation/otto-workbench/issues/1853)) ([d256d57](https://github.com/otto-nation/otto-workbench/commit/d256d5743f5e638de9460cff62153edeeee435b3))
* **batch:** skip held PRs at plan time; add pr batch release ([#1770](https://github.com/otto-nation/otto-workbench/issues/1770)) ([fb55d9b](https://github.com/otto-nation/otto-workbench/commit/fb55d9b477a3602d303272b4bc5245472717572c))
* **batch:** support unattended publish with --no-verify and worktree fixes ([#1715](https://github.com/otto-nation/otto-workbench/issues/1715)) ([2113790](https://github.com/otto-nation/otto-workbench/commit/2113790315fffba32f1304f5e9c8841b814f788a))
* **claude:** agents declare a tier; sync installs its model and effort ([#1786](https://github.com/otto-nation/otto-workbench/issues/1786)) ([a54a8b3](https://github.com/otto-nation/otto-workbench/commit/a54a8b3d3dc74195bb483d02dc847c747ec19ff8))
* **config:** config phases reports each phase's model and thinking ([#1808](https://github.com/otto-nation/otto-workbench/issues/1808)) ([51ca312](https://github.com/otto-nation/otto-workbench/commit/51ca31227febe1ca0cdd9bfe9c4078e13dbd19f3))
* **config:** model tiers; phases read models.&lt;tier&gt; ([#1782](https://github.com/otto-nation/otto-workbench/issues/1782)) ([77c9d6c](https://github.com/otto-nation/otto-workbench/commit/77c9d6c27675b38156b54059f797e71be01d81fc))
* **docs:** render tool docs from their owners; root agents in worktrees ([#1609](https://github.com/otto-nation/otto-workbench/issues/1609)) ([7d4e3b5](https://github.com/otto-nation/otto-workbench/commit/7d4e3b5c11f3ebf3fd50e90f2cf8cae1f95ed7b7))
* **eval:** add three harder disprove cases and baseline them ([#1797](https://github.com/otto-nation/otto-workbench/issues/1797)) ([1b76c79](https://github.com/otto-nation/otto-workbench/commit/1b76c797bc899109304635d63d40fc7675e06a8f))
* **eval:** disprove task scoring the gate's verdicts ([#1793](https://github.com/otto-nation/otto-workbench/issues/1793)) ([7ea5b74](https://github.com/otto-nation/otto-workbench/commit/7ea5b747ebf78bd6b5de34696ac3ed8d7795feed))
* **eval:** measure the rule prefix; ratchet the baselines ([#1540](https://github.com/otto-nation/otto-workbench/issues/1540)) ([8c33b58](https://github.com/otto-nation/otto-workbench/commit/8c33b58c7d2b6d4b563841294215a9acbeb03eb4))
* **eval:** synthesis task scoring which planted findings the review carries ([#1802](https://github.com/otto-nation/otto-workbench/issues/1802)) ([75b8b47](https://github.com/otto-nation/otto-workbench/commit/75b8b47783015de6e9f0d7b1a225ce17b63f4b7f))
* **eval:** verify task scoring the gate's verdicts on claimed fixes ([#1799](https://github.com/otto-nation/otto-workbench/issues/1799)) ([e85642d](https://github.com/otto-nation/otto-workbench/commit/e85642d67e77ea50ab3141f61a3e6bf7588b7a89))
* **fix:** back up already-dirty files before a fix pass ([#1859](https://github.com/otto-nation/otto-workbench/issues/1859)) ([1b13035](https://github.com/otto-nation/otto-workbench/commit/1b130359cf070a90f6473ed96aa76b29d142c480))
* **fix:** make the fixed box ask what test holds the change ([#1358](https://github.com/otto-nation/otto-workbench/issues/1358)) ([0079f91](https://github.com/otto-nation/otto-workbench/commit/0079f91a8e3169559bc7d66f08d1ee213b10d7ae))
* **fix:** point a red suite at the item whose symbol it names ([#1566](https://github.com/otto-nation/otto-workbench/issues/1566)) ([8e6717d](https://github.com/otto-nation/otto-workbench/commit/8e6717de5b8cc63547b68dbf3db221ef692f536f))
* **fix:** run the repo's own checks before a fix pass claims a fix ([#1565](https://github.com/otto-nation/otto-workbench/issues/1565)) ([37ca2d2](https://github.com/otto-nation/otto-workbench/commit/37ca2d291e5d800e88ed7539de16a17a6ffb92d8))
* **gh:** refuse cross-group references in published text ([#1822](https://github.com/otto-nation/otto-workbench/issues/1822)) ([0848ec3](https://github.com/otto-nation/otto-workbench/commit/0848ec346855bdfcccd55359f072e838c5445edb))
* **guards:** refuse a test suite piped into a filter ([#1394](https://github.com/otto-nation/otto-workbench/issues/1394)) ([03c579f](https://github.com/otto-nation/otto-workbench/commit/03c579fd7bd3e183238bfcca4eca44e8af62cb10))
* **guards:** refuse GitHub writes outside github.owners ([#1773](https://github.com/otto-nation/otto-workbench/issues/1773)) ([1c76eb7](https://github.com/otto-nation/otto-workbench/commit/1c76eb73e112369d25829a0da4e9312eac6d5798))
* **guards:** refuse issue filing while the branch review has open findings ([#1402](https://github.com/otto-nation/otto-workbench/issues/1402)) ([79e7de0](https://github.com/otto-nation/otto-workbench/commit/79e7de0ac9d2242894e1ad91bb4951e8e3d475e9))
* **herdr:** add a Refresh action to the team-prs board ([#1890](https://github.com/otto-nation/otto-workbench/issues/1890)) ([3c000be](https://github.com/otto-nation/otto-workbench/commit/3c000befd38db6616163df38daba92dbee0a07e2))
* **herdr:** add Gruvbox light/dark theming ([#1817](https://github.com/otto-nation/otto-workbench/issues/1817)) ([2866543](https://github.com/otto-nation/otto-workbench/commit/28665431923bd2ed5ccd0fe35aec1b66bf73f931))
* **herdr:** add herdr AI sub-tool ([#1662](https://github.com/otto-nation/otto-workbench/issues/1662)) ([44b0dab](https://github.com/otto-nation/otto-workbench/commit/44b0dabd959a0ed0f57ec781c0de4e3930b6cd93))
* **herdr:** add isolated untrusted app window ([#1837](https://github.com/otto-nation/otto-workbench/issues/1837)) ([512787b](https://github.com/otto-nation/otto-workbench/commit/512787bab71babc2afd807b408e064b901131582))
* **herdr:** Drafts filter on the Batch page ([#1939](https://github.com/otto-nation/otto-workbench/issues/1939)) ([7e5783d](https://github.com/otto-nation/otto-workbench/commit/7e5783d4a14dae114c6627f3a21031f036462c03))
* **herdr:** install mods and layouts into untrusted window ([#1875](https://github.com/otto-nation/otto-workbench/issues/1875)) ([9a91a02](https://github.com/otto-nation/otto-workbench/commit/9a91a02871d1fb2c5c64b22b6102785ea690430d))
* **herdr:** open the PR board from a tab-bar PRs toggle ([#1896](https://github.com/otto-nation/otto-workbench/issues/1896)) ([e9ab0ad](https://github.com/otto-nation/otto-workbench/commit/e9ab0ada00ffa9d8ecdd2e1ddc46b1ac032d2034))
* **herdr:** otto is the default herdr-app theme ([#1861](https://github.com/otto-nation/otto-workbench/issues/1861)) ([385eb21](https://github.com/otto-nation/otto-workbench/commit/385eb21c83b4c6d6686e7a492ecdbccead3ee1d3))
* **herdr:** restyle team-prs and the otto palette on brand 1.3.0 ([#1916](https://github.com/otto-nation/otto-workbench/issues/1916)) ([28e65c8](https://github.com/otto-nation/otto-workbench/commit/28e65c88ca14db4e880b15911725ad71fcd6e129))
* **herdr:** run the PR board in the untrusted window ([#1878](https://github.com/otto-nation/otto-workbench/issues/1878)) ([fdbf477](https://github.com/otto-nation/otto-workbench/commit/fdbf47743b671c53f586dc28f084f765107890ec))
* **herdr:** start, watch and review batch runs from Mine ([#1914](https://github.com/otto-nation/otto-workbench/issues/1914)) ([50b379f](https://github.com/otto-nation/otto-workbench/commit/50b379fc9c7391acaafbb55ef16da3ca1aa9d347))
* **herdr:** team-prs board mod and mod install step ([#1857](https://github.com/otto-nation/otto-workbench/issues/1857)) ([391a3f3](https://github.com/otto-nation/otto-workbench/commit/391a3f3e87e94508fa4f4e73f5fff625f4575c51))
* **herdr:** team-prs changed files, diffs and Open for Review ([#1885](https://github.com/otto-nation/otto-workbench/issues/1885)) ([2efcd0a](https://github.com/otto-nation/otto-workbench/commit/2efcd0aeda0478bb1f53f9f60b6f588a55df5a47))
* **herdr:** team-prs detail in pane with review actions ([#1880](https://github.com/otto-nation/otto-workbench/issues/1880)) ([593036a](https://github.com/otto-nation/otto-workbench/commit/593036ade09e67055de4885be8106a453d3c1bc8))
* **herdr:** team-prs detail window and review history ([#1870](https://github.com/otto-nation/otto-workbench/issues/1870)) ([beabbab](https://github.com/otto-nation/otto-workbench/commit/beabbab9a61123e2c0f12bfe2b5765e9ada1f936))
* **herdr:** team-prs scope toggle and board height fix ([#1860](https://github.com/otto-nation/otto-workbench/issues/1860)) ([76f5557](https://github.com/otto-nation/otto-workbench/commit/76f555796c082c447fcbd91a724c58826df64694))
* **herdr:** team-prs sidebar block and workbench layout ([#1869](https://github.com/otto-nation/otto-workbench/issues/1869)) ([27c6a0a](https://github.com/otto-nation/otto-workbench/commit/27c6a0a5aafed59916520811a9a6cf78774b9aec))
* **herdr:** team-prs spacing, type scale and responsive layout ([#1873](https://github.com/otto-nation/otto-workbench/issues/1873)) ([a1e2f02](https://github.com/otto-nation/otto-workbench/commit/a1e2f02d037c4964fef9b7658a379d2072d19e7c))
* **lock:** declare tree validation with a lock both harnesses read ([#1316](https://github.com/otto-nation/otto-workbench/issues/1316)) ([155eb6c](https://github.com/otto-nation/otto-workbench/commit/155eb6cc063d866eaecf5c86f5ac383f23b8c19a))
* **maintenance:** fire the four auto-task gates from the maintenance timer ([#1413](https://github.com/otto-nation/otto-workbench/issues/1413)) ([7fbcf92](https://github.com/otto-nation/otto-workbench/commit/7fbcf92b2a0a31e339dba43273e6e442f0bf64ef))
* **pi:** catch and cure extension clones the installed pi cannot serve ([#1558](https://github.com/otto-nation/otto-workbench/issues/1558)) ([69163d1](https://github.com/otto-nation/otto-workbench/commit/69163d1e61f5bdd050353519de8f10f66e3d5d48))
* **pi:** models.session: auto routes each request to a tier ([#1787](https://github.com/otto-nation/otto-workbench/issues/1787)) ([cbbf01d](https://github.com/otto-nation/otto-workbench/commit/cbbf01d353a6028bf1753ad5815cbec24700d741))
* **pi:** refuse a command whose trailing echo discards the suite status ([#1419](https://github.com/otto-nation/otto-workbench/issues/1419)) ([906ac7e](https://github.com/otto-nation/otto-workbench/commit/906ac7e20ad33d7dd6b048fc84193d4f87123754))
* **pi:** route Superpowers model tiers through the subagent tool ([#1680](https://github.com/otto-nation/otto-workbench/issues/1680)) ([08088a4](https://github.com/otto-nation/otto-workbench/commit/08088a48cc536e1d4b713440abda9497fa09ce8d))
* **pi:** update the host on sync and gate it against declared floors ([#1563](https://github.com/otto-nation/otto-workbench/issues/1563)) ([fa08e7b](https://github.com/otto-nation/otto-workbench/commit/fa08e7bfc2866376b434f21c52f7d88af5d167b6))
* **pi:** warn on unknown AI model ids during sync ([#1577](https://github.com/otto-nation/otto-workbench/issues/1577)) ([8f636a0](https://github.com/otto-nation/otto-workbench/commit/8f636a04c8c82b198784b45e91a83834c2161e25))
* **pr-comments:** verify agent fixes before reporting them as fixed ([#1298](https://github.com/otto-nation/otto-workbench/issues/1298)) ([3785efc](https://github.com/otto-nation/otto-workbench/commit/3785efc0b073a3737c32d5cbe7507748d35dffec))
* **pr:** add pr batch to run fixes across all my open PRs ([#1593](https://github.com/otto-nation/otto-workbench/issues/1593)) ([30011e1](https://github.com/otto-nation/otto-workbench/commit/30011e13018c87ce04657965d7a2576ff8c76284))
* **pr:** answer review bodies from pr comments --reply ([#1709](https://github.com/otto-nation/otto-workbench/issues/1709)) ([853c637](https://github.com/otto-nation/otto-workbench/commit/853c6375c9b6fd2ddbec30de91d1c27ab8d2f403))
* **pr:** batch publish dry run, pr stack, versioned pr status ([#1850](https://github.com/otto-nation/otto-workbench/issues/1850)) ([5abcce9](https://github.com/otto-nation/otto-workbench/commit/5abcce9e6d13e458f90b6bbeaaa5bc5c9b6dec7e))
* **pr:** key a run target by the forge instance its repo declares ([#1539](https://github.com/otto-nation/otto-workbench/issues/1539)) ([3cd5513](https://github.com/otto-nation/otto-workbench/commit/3cd551392c42d7585ffd6829fd5a0b86ee932de7))
* **pr:** let pr:create push past a gate failure it has already read ([#1547](https://github.com/otto-nation/otto-workbench/issues/1547)) ([bde71a8](https://github.com/otto-nation/otto-workbench/commit/bde71a83d4cae1b81165208214d0b1c8d93e283a))
* **pr:** list a machine's batch runs with pr batch status --list ([#1897](https://github.com/otto-nation/otto-workbench/issues/1897)) ([2104a80](https://github.com/otto-nation/otto-workbench/commit/2104a8007929ee39eafae50b594a5cb853e9a137))
* **pr:** pr describe absorbs task pr:update; delete lib/ai/pr.sh ([#1654](https://github.com/otto-nation/otto-workbench/issues/1654)) ([0bc25e4](https://github.com/otto-nation/otto-workbench/commit/0bc25e4b7a8d8bbc2de562e7407a3f8e5e66ea29))
* **pr:** pr gc removes finished batch runs ([#1695](https://github.com/otto-nation/otto-workbench/issues/1695)) ([0cab22e](https://github.com/otto-nation/otto-workbench/commit/0cab22ebcc026fd561db3f25794fbbce3e3e1e98))
* **pr:** pr push --expect; batch fast-forwards publish through it ([#1693](https://github.com/otto-nation/otto-workbench/issues/1693)) ([1be142f](https://github.com/otto-nation/otto-workbench/commit/1be142ffe80bc05547ddaa0687e34bf354b30122))
* **pr:** render PR links on the forge the repo is served from ([#1437](https://github.com/otto-nation/otto-workbench/issues/1437)) ([de0884b](https://github.com/otto-nation/otto-workbench/commit/de0884b4aca04e75675d67679cda5fb19e5e5eaf))
* **pr:** report GitHub's open PRs in pr batch status ([#1738](https://github.com/otto-nation/otto-workbench/issues/1738)) ([2b8ec33](https://github.com/otto-nation/otto-workbench/commit/2b8ec33d8a53e7c4594be6860f6f758ae8b3cc84))
* **rebase:** abort on conflicts by default; add --stop-on-conflict ([#1832](https://github.com/otto-nation/otto-workbench/issues/1832)) ([feaa19c](https://github.com/otto-nation/otto-workbench/commit/feaa19cba8c5b06127abf2a8ce4abd6639eb623c))
* **rebase:** refuse resolutions that discard cleanly merged changes ([#1580](https://github.com/otto-nation/otto-workbench/issues/1580)) ([f1a0849](https://github.com/otto-nation/otto-workbench/commit/f1a08496a9028f9730635864fb1a0a275e615b24))
* **rebase:** reuse recorded resolutions; fold fixup commits ([#1352](https://github.com/otto-nation/otto-workbench/issues/1352)) ([87ccd22](https://github.com/otto-nation/otto-workbench/commit/87ccd22bb9a766a18f4736f3915acbcbe6df6ae5))
* **retro:** archive each report before the next scan overwrites it ([#1505](https://github.com/otto-nation/otto-workbench/issues/1505)) ([93e3ccf](https://github.com/otto-nation/otto-workbench/commit/93e3ccf0eb521db015a82927d8c29d94a36063c8))
* **review:** a bad PR claim becomes a should-fix finding ([#1836](https://github.com/otto-nation/otto-workbench/issues/1836)) ([bf00c22](https://github.com/otto-nation/otto-workbench/commit/bf00c225f021c3497d4e87f98c2f7ce25f4894f7))
* **review:** add the review record, ingest, render and store ([#1746](https://github.com/otto-nation/otto-workbench/issues/1746)) ([21040ee](https://github.com/otto-nation/otto-workbench/commit/21040ee1105d7bd28948fc1d38534b9445b48ce7))
* **review:** behaviours cite tests; an advisory test hint ([#1887](https://github.com/otto-nation/otto-workbench/issues/1887)) ([500ca02](https://github.com/otto-nation/otto-workbench/commit/500ca02a21dc48ef02eeb8fc4c5308198ab471f7))
* **review:** close out the review pipeline sweep ([#1544](https://github.com/otto-nation/otto-workbench/issues/1544)) ([96b6d19](https://github.com/otto-nation/otto-workbench/commit/96b6d198219f36be8287efc4390363fff58ddd00))
* **review:** file open self-review findings with --track ([#1847](https://github.com/otto-nation/otto-workbench/issues/1847)) ([ae62e7b](https://github.com/otto-nation/otto-workbench/commit/ae62e7bfc369b09e0d085d94a7246e9a64901aab))
* **review:** let the fix pass fix static analysis violations ([#1541](https://github.com/otto-nation/otto-workbench/issues/1541)) ([0832e4e](https://github.com/otto-nation/otto-workbench/commit/0832e4ec0171510049bacdfbd4eca8b2eb5ca89f))
* **review:** per-PR focus areas; fix the --issue section ([#1807](https://github.com/otto-nation/otto-workbench/issues/1807)) ([de315e2](https://github.com/otto-nation/otto-workbench/commit/de315e2adc6b103074b55481cb120c5de7fad2ad))
* **review:** questions, verified notes, and an assessing summary ([#1915](https://github.com/otto-nation/otto-workbench/issues/1915)) ([f09013d](https://github.com/otto-nation/otto-workbench/commit/f09013dc6d539133b7d7f63a26da7cb0d3b0f843))
* **review:** read context windows from pi's catalogue ([#1576](https://github.com/otto-nation/otto-workbench/issues/1576)) ([41d25e6](https://github.com/otto-nation/otto-workbench/commit/41d25e6cfb0f9c447d235ddd587bf97993575985))
* **review:** record what the PR description and ticket claim ([#1819](https://github.com/otto-nation/otto-workbench/issues/1819)) ([076d790](https://github.com/otto-nation/otto-workbench/commit/076d79001e1a35f3e311a9d1342e53ec97fbd6e0))
* **review:** render every URL on the forge its repo is served from ([#1449](https://github.com/otto-nation/otto-workbench/issues/1449)) ([edbcf43](https://github.com/otto-nation/otto-workbench/commit/edbcf43050f5602656ec32cb8e4656a4f183ee11)), closes [#1440](https://github.com/otto-nation/otto-workbench/issues/1440) [#1445](https://github.com/otto-nation/otto-workbench/issues/1445)
* **review:** review history, --event and --dismiss in pr review ([#1849](https://github.com/otto-nation/otto-workbench/issues/1849)) ([bda3e12](https://github.com/otto-nation/otto-workbench/commit/bda3e122896b15cf913fff4b808734eb398ed189))
* **review:** say which models ran a review ([#1911](https://github.com/otto-nation/otto-workbench/issues/1911)) ([44510a0](https://github.com/otto-nation/otto-workbench/commit/44510a02d2d4bbca5d036d8e87811caead9bbf91))
* **review:** skip an unchanged listing with pr review --list --if-changed ([#1900](https://github.com/otto-nation/otto-workbench/issues/1900)) ([6feacc1](https://github.com/otto-nation/otto-workbench/commit/6feacc16f8b371cd351c25cc7a160880f363e6da))
* **review:** the harness states the verdict; Disapprove retired ([#1927](https://github.com/otto-nation/otto-workbench/issues/1927)) ([90d205c](https://github.com/otto-nation/otto-workbench/commit/90d205c399f50f8fa45b0cd5ec7b1e5339438c62))
* **self-review:** audit what a fix pass changed, and close the three gaps behind it ([#1458](https://github.com/otto-nation/otto-workbench/issues/1458)) ([0fec8fd](https://github.com/otto-nation/otto-workbench/commit/0fec8fd804e9a237a2e574971b4cf7a33ee4b20c))
* **skills:** add /diverge, an opt-in isolated-branch ideation skill ([#1891](https://github.com/otto-nation/otto-workbench/issues/1891)) ([92974fb](https://github.com/otto-nation/otto-workbench/commit/92974fbbc06d76755a902425d56b793961d903d9))
* **task:** add a named target for the full pre-push gate ([#1378](https://github.com/otto-nation/otto-workbench/issues/1378)) ([6cbb961](https://github.com/otto-nation/otto-workbench/commit/6cbb961cc8adf084d76f2409ec3bb5904aec90d8))
* **tests:** fail a change whose new test cannot fail ([#1410](https://github.com/otto-nation/otto-workbench/issues/1410)) ([ea47cfa](https://github.com/otto-nation/otto-workbench/commit/ea47cfaddf64d7f7ea82530f5713c737f7cb5a75))
* **tests:** fail a platform skip that silences a test about a tracked file ([#1415](https://github.com/otto-nation/otto-workbench/issues/1415)) ([adaf9ff](https://github.com/otto-nation/otto-workbench/commit/adaf9ff03fab3fa17ced813d9f4e6b90a941591c))
* **tests:** gate test module names and size with validate-test-layout ([#1586](https://github.com/otto-nation/otto-workbench/issues/1586)) ([6614ba4](https://github.com/otto-nation/otto-workbench/commit/6614ba4c69b714dcd370e258e2e31a89a1da5938))
* **trail:** correlate one user command across the processes it spawns ([#1309](https://github.com/otto-nation/otto-workbench/issues/1309)) ([8aa110c](https://github.com/otto-nation/otto-workbench/commit/8aa110ceb7283f978a06764a2fe6be6622401657))
* **trail:** record the dream and retro runs, not just their scans ([#1360](https://github.com/otto-nation/otto-workbench/issues/1360)) ([caa5ab7](https://github.com/otto-nation/otto-workbench/commit/caa5ab7b80aae122854a716995615866b61dfe95))
* **trail:** record who started a run; note a shared worktree ([#1459](https://github.com/otto-nation/otto-workbench/issues/1459)) ([d2c53a7](https://github.com/otto-nation/otto-workbench/commit/d2c53a71c06b20402c7845b2974e6a75f908e385))
* **validate:** cap bats suites at the test-layout limit ([#1611](https://github.com/otto-nation/otto-workbench/issues/1611)) ([ed9a204](https://github.com/otto-nation/otto-workbench/commit/ed9a20498671e270d9be949b0e75c6ca5d058666)), closes [#853](https://github.com/otto-nation/otto-workbench/issues/853)
* **validate:** cap source files on code lines, not total lines ([#1479](https://github.com/otto-nation/otto-workbench/issues/1479)) ([314b047](https://github.com/otto-nation/otto-workbench/commit/314b047717492eb0276622132f3031dc4e304dfb))
* **validate:** hold every ai/lib entry point to the shim shape ([#1657](https://github.com/otto-nation/otto-workbench/issues/1657)) ([e83658f](https://github.com/otto-nation/otto-workbench/commit/e83658fe4991e4e805ce12a1e05f73f6cd7fa44a)), closes [#911](https://github.com/otto-nation/otto-workbench/issues/911)
* **validate:** make the size gates unconditional ([#1649](https://github.com/otto-nation/otto-workbench/issues/1649)) ([c91b6f5](https://github.com/otto-nation/otto-workbench/commit/c91b6f5a8c8d5926e1ba386e4c541b32de798976))
* **validate:** refuse subpackages under ai/lib ([#1645](https://github.com/otto-nation/otto-workbench/issues/1645)) ([494cf18](https://github.com/otto-nation/otto-workbench/commit/494cf18ce323b86679e756940ac2be48a8bd4836)), closes [#911](https://github.com/otto-nation/otto-workbench/issues/911)
* **wiki:** keep knowledge bases in a machine-level vault, not a worktree ([#1514](https://github.com/otto-nation/otto-workbench/issues/1514)) ([faf4642](https://github.com/otto-nation/otto-workbench/commit/faf4642c665daa0a09c8d48509e4297b34e2c9e2))
* **workbench:** draw down the follow-up backlog ([#1548](https://github.com/otto-nation/otto-workbench/issues/1548)) ([cca0570](https://github.com/otto-nation/otto-workbench/commit/cca057031bfbd1e80bcad36a687eaabe130efd18))
* **workspace:** keep plans and specs at the container ([#1564](https://github.com/otto-nation/otto-workbench/issues/1564)) ([0f2db4b](https://github.com/otto-nation/otto-workbench/commit/0f2db4b6b9fba9a32431b37c2ecdd807dba18422))


### Bug Fixes

* **agent:** agents inherit the machine env, not the repo's mise config ([#1723](https://github.com/otto-nation/otto-workbench/issues/1723)) ([db4bab6](https://github.com/otto-nation/otto-workbench/commit/db4bab6f1a33c2fffcd84473f16b5cb8c284b2cf))
* **agent:** back off quota 429s per provider ([#1792](https://github.com/otto-nation/otto-workbench/issues/1792)) ([64019c9](https://github.com/otto-nation/otto-workbench/commit/64019c9059039b8e4caf4f793643d74a3318dbfb))
* **agent:** end a Pi run on a failed RPC response instead of hanging ([#1448](https://github.com/otto-nation/otto-workbench/issues/1448)) ([a56a790](https://github.com/otto-nation/otto-workbench/commit/a56a790c2d8d53d4d0c5967290c03469c73e6f61))
* **agent:** exclude target repo .pi from dispatched agents ([#1800](https://github.com/otto-nation/otto-workbench/issues/1800)) ([4221c5e](https://github.com/otto-nation/otto-workbench/commit/4221c5e0d7d1222ef798feecc76e84d315489a09))
* **agent:** fail the run when the Pi backend refuses a prompt ([#1436](https://github.com/otto-nation/otto-workbench/issues/1436)) ([39e4122](https://github.com/otto-nation/otto-workbench/commit/39e41229d4710cbee92972428ad8b21a35535586))
* **agent:** give a Pi prompt the same bare flags as an agent run ([#1557](https://github.com/otto-nation/otto-workbench/issues/1557)) ([a5566e6](https://github.com/otto-nation/otto-workbench/commit/a5566e651bf5a6fdd314cc5ff431e4bf67512f28))
* **agent:** give the mise restore script the launch timeout ([#1826](https://github.com/otto-nation/otto-workbench/issues/1826)) ([c1e0a29](https://github.com/otto-nation/otto-workbench/commit/c1e0a2925b1cd6ef088bea4c3bca1a5932f8a768))
* **agent:** grow a retried fix pass; rank density below tier in preflight ([#1439](https://github.com/otto-nation/otto-workbench/issues/1439)) ([b69eebc](https://github.com/otto-nation/otto-workbench/commit/b69eebc9e267bd6b1d5d2d87d45e5c9d5205e60b))
* **agent:** measure progress against the output file, not any write ([#1501](https://github.com/otto-nation/otto-workbench/issues/1501)) ([eac768a](https://github.com/otto-nation/otto-workbench/commit/eac768ac92cc534fcf582f7bc769511ea2e7040a))
* **agent:** name the write tool the selected backend actually has ([#1430](https://github.com/otto-nation/otto-workbench/issues/1430)) ([dc7df6b](https://github.com/otto-nation/otto-workbench/commit/dc7df6b6fcda06f4281e0e04ce8bc3b6e88ae3e5))
* **agent:** raise and account for the fix-pass turn budget ([#1498](https://github.com/otto-nation/otto-workbench/issues/1498)) ([27159b0](https://github.com/otto-nation/otto-workbench/commit/27159b0fe0e318b81bb7800cfe656c1b38733d64))
* **agent:** read Linux CPU from /proc so the stall watch sees sub-second work ([#1763](https://github.com/otto-nation/otto-workbench/issues/1763)) ([0b75a0a](https://github.com/otto-nation/otto-workbench/commit/0b75a0a4b0d47ac73cc8b9c6e358eb3897d61c29))
* **agent:** record an unresolvable pi in the preflight trail ([#1825](https://github.com/otto-nation/otto-workbench/issues/1825)) ([8b833dc](https://github.com/otto-nation/otto-workbench/commit/8b833dc09355c8ca3b60a8fec1222c7e87aec6d2))
* **agent:** report a truncated fix pass as truncated ([#1492](https://github.com/otto-nation/otto-workbench/issues/1492)) ([277fb8e](https://github.com/otto-nation/otto-workbench/commit/277fb8ee9fed08b6f2749d4bb409e99aa40418fd))
* **agent:** resolve tier aliases via AI_*_MODEL names ([#1432](https://github.com/otto-nation/otto-workbench/issues/1432)) ([e6be9b0](https://github.com/otto-nation/otto-workbench/commit/e6be9b045e33cf124e62f0768b1226f902701c3d))
* **agent:** retry a failed mise trust listing instead of caching it ([#1827](https://github.com/otto-nation/otto-workbench/issues/1827)) ([d23fb8c](https://github.com/otto-nation/otto-workbench/commit/d23fb8c48afded61ef94328b29d521af8d91a5c4))
* **agent:** run the newest pi, treating a repo's mise pin as a floor ([#1719](https://github.com/otto-nation/otto-workbench/issues/1719)) ([29675d3](https://github.com/otto-nation/otto-workbench/commit/29675d3f7db9036a0dd9a96990db40b52ae5cef8))
* **agent:** salvage a review the agent narrated instead of writing ([#1555](https://github.com/otto-nation/otto-workbench/issues/1555)) ([f4ea202](https://github.com/otto-nation/otto-workbench/commit/f4ea202396af05c2f32f87b999e5dec69d7fbaf6))
* **agent:** share quota backoff across review processes ([#1529](https://github.com/otto-nation/otto-workbench/issues/1529)) ([295de4c](https://github.com/otto-nation/otto-workbench/commit/295de4c3cacfbf237e7222719ef9c3016ba344d4))
* **agent:** spawn pi with a real node so a repo's mise [env] cannot reach it ([#1741](https://github.com/otto-nation/otto-workbench/issues/1741)) ([765f6a9](https://github.com/otto-nation/otto-workbench/commit/765f6a9e94b25438f0e813fff21658eef6912205))
* **agent:** stop a stateless prompt holding a shell, and pin agents' editors ([#1460](https://github.com/otto-nation/otto-workbench/issues/1460)) ([24ad75e](https://github.com/otto-nation/otto-workbench/commit/24ad75e42fb9c142385c0f1aa2f1cdb000f2317d))
* **agent:** strip the interactive preamble from Pi agents ([#1470](https://github.com/otto-nation/otto-workbench/issues/1470)) ([221ae6b](https://github.com/otto-nation/otto-workbench/commit/221ae6bb6982778e254f0f35d53360e5afc6f22f))
* **ai:** end on a configuration error with one line, not a traceback ([#1778](https://github.com/otto-nation/otto-workbench/issues/1778)) ([f831d40](https://github.com/otto-nation/otto-workbench/commit/f831d40da3d24678eb02ee4e59220e0fc6ca93a5))
* **ai:** let push.py resolve its own siblings on sys.path ([#1348](https://github.com/otto-nation/otto-workbench/issues/1348)) ([b0d9d62](https://github.com/otto-nation/otto-workbench/commit/b0d9d62876e983f3c9931fea066e4747cb41f778))
* **ai:** regenerate git and tool rules on every sync ([#1648](https://github.com/otto-nation/otto-workbench/issues/1648)) ([bbb7736](https://github.com/otto-nation/otto-workbench/commit/bbb7736d5bc53475790172766ecbb8de9219ab73))
* **ai:** resolve ai/lib and the threads state outside the target tree ([#1333](https://github.com/otto-nation/otto-workbench/issues/1333)) ([d979f9e](https://github.com/otto-nation/otto-workbench/commit/d979f9ed96aa5ab7816e25e0a698dff7498c0c60))
* **ai:** steer one-shot sessions and subagents off background work ([#1749](https://github.com/otto-nation/otto-workbench/issues/1749)) ([43b2719](https://github.com/otto-nation/otto-workbench/commit/43b27197e1544e6b6cd7ce91afd0f30212a91ad6))
* **ai:** stop the tarball check reporting present entries as missing ([#1932](https://github.com/otto-nation/otto-workbench/issues/1932)) ([bc6ca3c](https://github.com/otto-nation/otto-workbench/commit/bc6ca3c730d78ee523263e75e679e75aa5806224))
* **ai:** tell the fix agent its role; pin the context it already gets ([#1363](https://github.com/otto-nation/otto-workbench/issues/1363)) ([6568712](https://github.com/otto-nation/otto-workbench/commit/6568712adaff1c1c179194be915ad31fdfa8ccd4))
* **auto-task:** drop --bare so skills resolve; gate cascade on a sentinel ([#1400](https://github.com/otto-nation/otto-workbench/issues/1400)) ([8390f3d](https://github.com/otto-nation/otto-workbench/commit/8390f3d137cc1b020696601da3bd7b6437201dae))
* **backend:** measure Pi runs — token counts, prompt usage, model attribution ([#1404](https://github.com/otto-nation/otto-workbench/issues/1404)) ([279ea22](https://github.com/otto-nation/otto-workbench/commit/279ea221a0dc7bc7a10fb7531b55689b6c256172))
* **batch:** adopt a patch-equivalent remote on publish retry ([#1758](https://github.com/otto-nation/otto-workbench/issues/1758)) ([724e8b0](https://github.com/otto-nation/otto-workbench/commit/724e8b0f559dbd336e4977a4210101ba82f64176))
* **batch:** default no-id commands to this repo's newest unfinished run ([#1757](https://github.com/otto-nation/otto-workbench/issues/1757)) ([3510fb6](https://github.com/otto-nation/otto-workbench/commit/3510fb65ed0fc797591f89dcb92e63c2fa22a50f))
* **batch:** fetch only needed refs; own and gc ref namespaces ([#1745](https://github.com/otto-nation/otto-workbench/issues/1745)) ([f17f704](https://github.com/otto-nation/otto-workbench/commit/f17f704b50e7e2d8a9d2d21cd7a340b1fae6244f))
* **batch:** fix report push, repo_dir and summary bugs; simplify ([#1846](https://github.com/otto-nation/otto-workbench/issues/1846)) ([04524d7](https://github.com/otto-nation/otto-workbench/commit/04524d7ac3819d71dbb717a33f6664dbf40e2c94))
* **batch:** fix review findings in the report, findings and gc ([#1865](https://github.com/otto-nation/otto-workbench/issues/1865)) ([a8512dd](https://github.com/otto-nation/otto-workbench/commit/a8512dd144a7ae806c665a51ee28f7121b0fdfae))
* **batch:** judge review freshness against the local worktree HEAD ([#1608](https://github.com/otto-nation/otto-workbench/issues/1608)) ([5c30cfa](https://github.com/otto-nation/otto-workbench/commit/5c30cfa8842fb363916ef08a94ab80ebd8c5e94d))
* **batch:** keep a batch run whose refs would not all delete ([#1697](https://github.com/otto-nation/otto-workbench/issues/1697)) ([5d942bf](https://github.com/otto-nation/otto-workbench/commit/5d942bf3b3688a1ad851e76d1bec644fe093f62f))
* **batch:** name step failures, keep stderr tail, hold stale rebases ([#1833](https://github.com/otto-nation/otto-workbench/issues/1833)) ([efe4349](https://github.com/otto-nation/otto-workbench/commit/efe4349ddd00ca1de3305e94722641d5c8a3941f))
* **batch:** plan comments for review bodies and PR comments ([#1742](https://github.com/otto-nation/otto-workbench/issues/1742)) ([8987256](https://github.com/otto-nation/otto-workbench/commit/89872561ae946e6d1654645ce5db8c10a4cfcb5f))
* **batch:** publish a branch rebased by hand with --fork-point ([#1722](https://github.com/otto-nation/otto-workbench/issues/1722)) ([854d8dd](https://github.com/otto-nation/otto-workbench/commit/854d8dd6bad60821592ce610fb915d9e9ef5a826))
* **batch:** publish never drops drafted work; leases only move forward ([#1765](https://github.com/otto-nation/otto-workbench/issues/1765)) ([56602e2](https://github.com/otto-nation/otto-workbench/commit/56602e2c0a2433adf6775f8d0a70d50fa036f522))
* **batch:** read-only batch commands fetch without writing refs ([#1761](https://github.com/otto-nation/otto-workbench/issues/1761)) ([b6ab2bd](https://github.com/otto-nation/otto-workbench/commit/b6ab2bdf47e2a0aef1de5ac5e4bbbf84adbdb963))
* **batch:** rebase stacked children from fork point; honest resolve JSON ([#1733](https://github.com/otto-nation/otto-workbench/issues/1733)) ([4c340fe](https://github.com/otto-nation/otto-workbench/commit/4c340feb62f861cfd9be88d97adbe5798e817ab1))
* **batch:** recover publish from hand pushes and rewritten start tips ([#1712](https://github.com/otto-nation/otto-workbench/issues/1712)) ([a68c8d3](https://github.com/otto-nation/otto-workbench/commit/a68c8d3524934e6577996375ddcb3405ab70221b))
* **batch:** route run writes through store sessions and make cancel final ([#1716](https://github.com/otto-nation/otto-workbench/issues/1716)) ([a1350c7](https://github.com/otto-nation/otto-workbench/commit/a1350c7703d2692c16e29d2f81b6070666eae4e9))
* **batch:** survive EPERM when killing an exited step's group ([#1618](https://github.com/otto-nation/otto-workbench/issues/1618)) ([f38123b](https://github.com/otto-nation/otto-workbench/commit/f38123b53f7aacb6f86728a1c57c8b46dcfe87a5))
* **batch:** the driver holds each item's worktree and checks its branch ([#1767](https://github.com/otto-nation/otto-workbench/issues/1767)) ([026848b](https://github.com/otto-nation/otto-workbench/commit/026848b24524a25a43047d2d7a45ad81eb946037))
* **bin:** reject head, grep -q and sed q pipeline consumers ([#1762](https://github.com/otto-nation/otto-workbench/issues/1762)) ([f0ab03e](https://github.com/otto-nation/otto-workbench/commit/f0ab03ec98d4c0fe440297b30f2b456c0227856e))
* check every workbench push and resolve ssh aliases ([#1840](https://github.com/otto-nation/otto-workbench/issues/1840)) ([4f917c4](https://github.com/otto-nation/otto-workbench/commit/4f917c4336c92b9213c7418ed177baf1dc736d30))
* **ci:** report every check on a commit, and never guess at the rest ([#1568](https://github.com/otto-nation/otto-workbench/issues/1568)) ([251e76a](https://github.com/otto-nation/otto-workbench/commit/251e76a78db31baedea26c761a33bc5db565afb5))
* **ci:** rerun CI jobs that failed on GitHub API rate limits ([#1734](https://github.com/otto-nation/otto-workbench/issues/1734)) ([9ff808a](https://github.com/otto-nation/otto-workbench/commit/9ff808a4d4f7ce45f5edeba15de6a5821c962e1a))
* **ci:** retry brand fetch and cache CI release downloads ([#1888](https://github.com/otto-nation/otto-workbench/issues/1888)) ([a7fab2c](https://github.com/otto-nation/otto-workbench/commit/a7fab2cd13018b72ff11e6d9f2767b6222a3db17))
* **ci:** retry the worktrunk download ([#1884](https://github.com/otto-nation/otto-workbench/issues/1884)) ([d3c037c](https://github.com/otto-nation/otto-workbench/commit/d3c037c23ecafb418f466f65e8ea3b746b52ee2d))
* **cleanup:** keep the branch when the tracker refused to answer ([#1412](https://github.com/otto-nation/otto-workbench/issues/1412)) ([2e20380](https://github.com/otto-nation/otto-workbench/commit/2e20380a0d6f4876936d5d599f737e7ccbbda3d7))
* **cleanup:** scope PR state lookup to the branches asked about ([#1403](https://github.com/otto-nation/otto-workbench/issues/1403)) ([5bb9313](https://github.com/otto-nation/otto-workbench/commit/5bb93138ce4cc53861695951a9158f68387af2c2))
* **comments:** contain writes to the default-branch worktree ([#1864](https://github.com/otto-nation/otto-workbench/issues/1864)) ([a6953d0](https://github.com/otto-nation/otto-workbench/commit/a6953d00ba9f7e33f0320538593875fbaa19793a))
* **comments:** mark seen only after triage; surface pi provider errors ([#1720](https://github.com/otto-nation/otto-workbench/issues/1720)) ([2729e57](https://github.com/otto-nation/otto-workbench/commit/2729e579e363b659d610efa8fb2ff62ad88f8614))
* **core:** close the signal-forwarding race in both lock wrappers ([#1535](https://github.com/otto-nation/otto-workbench/issues/1535)) ([d9acc91](https://github.com/otto-nation/otto-workbench/commit/d9acc9188dc31e005d14c672fb2464807269b623)), closes [#1533](https://github.com/otto-nation/otto-workbench/issues/1533)
* **describe:** gate the PR body edit like every other GitHub write ([#1392](https://github.com/otto-nation/otto-workbench/issues/1392)) ([7998945](https://github.com/otto-nation/otto-workbench/commit/7998945e397377a09c9322500707b9f530bee816))
* **dev:** declare development dependencies once; never skip tests for them ([#1687](https://github.com/otto-nation/otto-workbench/issues/1687)) ([b26bde0](https://github.com/otto-nation/otto-workbench/commit/b26bde069b1dae4526c24b114dc6e74673b00687))
* **dev:** find dev-deps' repo root by path, not git, under the hook ([#1690](https://github.com/otto-nation/otto-workbench/issues/1690)) ([271b708](https://github.com/otto-nation/otto-workbench/commit/271b7080a932b58c5b552fd376b8202b59f37f50))
* **dev:** name the locales package in the locale hint when it is missing ([#1698](https://github.com/otto-nation/otto-workbench/issues/1698)) ([1e4d1b5](https://github.com/otto-nation/otto-workbench/commit/1e4d1b5816ce3c202c8690b49eed66650a063217))
* **eval:** classify a .local rule addendum with the rule it extends ([#1794](https://github.com/otto-nation/otto-workbench/issues/1794)) ([fc92d50](https://github.com/otto-nation/otto-workbench/commit/fc92d50cc9d493dd24157b72c22b1f66f5f17351))
* **eval:** classify the subagents rule in the trim set ([#1912](https://github.com/otto-nation/otto-workbench/issues/1912)) ([16c9327](https://github.com/otto-nation/otto-workbench/commit/16c932733b5103c81b331b273f2e5781900528f4))
* **eval:** keep the regression-test fixture out of the tracked corpus ([#1538](https://github.com/otto-nation/otto-workbench/issues/1538)) ([e3099f3](https://github.com/otto-nation/otto-workbench/commit/e3099f388267cfe7e98c63e7327e0ed991567a86))
* **eval:** weekly dry-run models flag; one cache-read floor ([#1937](https://github.com/otto-nation/otto-workbench/issues/1937)) ([7ec8150](https://github.com/otto-nation/otto-workbench/commit/7ec8150ffb9ed05ae01a1ca26536c9168fd9c0b6))
* **fix:** contain verify and suite writes in the review worktree ([#1852](https://github.com/otto-nation/otto-workbench/issues/1852)) ([18c3303](https://github.com/otto-nation/otto-workbench/commit/18c33034b9c59ce625800f867657b656b3dd1a33))
* **fix:** cover every verify gate and report uncommitted leftovers ([#1854](https://github.com/otto-nation/otto-workbench/issues/1854)) ([8e787f4](https://github.com/otto-nation/otto-workbench/commit/8e787f427363f9926239b663744cfb7521d07ceb))
* **fix:** demote an unreasoned decline to needs_human ([#1835](https://github.com/otto-nation/otto-workbench/issues/1835)) ([fa52c32](https://github.com/otto-nation/otto-workbench/commit/fa52c32c98dbf6a644684790ea3f5371078ec49b))
* **fix:** gate the review fix pass; make it disprove before it edits ([#1373](https://github.com/otto-nation/otto-workbench/issues/1373)) ([4ea4b60](https://github.com/otto-nation/otto-workbench/commit/4ea4b601c4360768314f446b4db97d07d0e52321))
* **fix:** reconcile a pass's boxes against the tree it changed ([#1447](https://github.com/otto-nation/otto-workbench/issues/1447)) ([409f757](https://github.com/otto-nation/otto-workbench/commit/409f75772d66f2122074ad8583180c2f9bb7aa74))
* **fix:** scope a fix pass to the branch's own files ([#1493](https://github.com/otto-nation/otto-workbench/issues/1493)) ([2e4ae4a](https://github.com/otto-nation/otto-workbench/commit/2e4ae4a8c4f9c311564c28b9f9770dce8a8a8b9e))
* **fix:** warn when a suite rewrites tracked files ([#1866](https://github.com/otto-nation/otto-workbench/issues/1866)) ([a8a8e40](https://github.com/otto-nation/otto-workbench/commit/a8a8e405140c5eefd8e873723058fd0cf8ad08b9))
* **gc:** prune target dirs holding a pr-rebase subdirectory ([#1313](https://github.com/otto-nation/otto-workbench/issues/1313)) ([3523722](https://github.com/otto-nation/otto-workbench/commit/35237222fdc8cef307928a6b3090099aebdc552f))
* **gc:** reclaim self-review directories once their branch is finished ([#1520](https://github.com/otto-nation/otto-workbench/issues/1520)) ([fa27e35](https://github.com/otto-nation/otto-workbench/commit/fa27e35c8fff5fd505d78e1c432cc092c9b1a28b))
* **gh,rebase:** honor inherited budget latch across processes; refuse unchecked rebases ([#1399](https://github.com/otto-nation/otto-workbench/issues/1399)) ([e99a13d](https://github.com/otto-nation/otto-workbench/commit/e99a13d8b039a74de21096d5aad89379f6f28bd0))
* **gh,retro:** refuse a rebase on a tracker read the breaker declined ([#1401](https://github.com/otto-nation/otto-workbench/issues/1401)) ([3d7e52d](https://github.com/otto-nation/otto-workbench/commit/3d7e52d0efd8357127bc0faa43eef268a1a33edb))
* **gh:** classify repo deploy-key and autolink and key writes as writes ([#1806](https://github.com/otto-nation/otto-workbench/issues/1806)) ([328afed](https://github.com/otto-nation/otto-workbench/commit/328afedd34d89b75c369a0254c119309f1591160))
* **gh:** make the run and PR reads stop overclaiming their data ([#1379](https://github.com/otto-nation/otto-workbench/issues/1379)) ([0cc75bc](https://github.com/otto-nation/otto-workbench/commit/0cc75bccc81b70570cd6579d661deed6457e6168))
* **gh:** omit a null GraphQL variable instead of sending "None" ([#1503](https://github.com/otto-nation/otto-workbench/issues/1503)) ([72465cf](https://github.com/otto-nation/otto-workbench/commit/72465cf2e825262c53897acdbc1ad6e91f60b1d4))
* **gh:** read shell commands the way bash runs them ([#1839](https://github.com/otto-nation/otto-workbench/issues/1839)) ([4752cac](https://github.com/otto-nation/otto-workbench/commit/4752cac827c012d0a2aab1185eaf6147d988e25f))
* **gh:** report an incomplete thread fetch; cut GraphQL query cost ([#1371](https://github.com/otto-nation/otto-workbench/issues/1371)) ([5b64105](https://github.com/otto-nation/otto-workbench/commit/5b64105f231b5d103a249db399782bcef2a786b9))
* **gh:** retry past untrusted mise configs instead of failing silently ([#1704](https://github.com/otto-nation/otto-workbench/issues/1704)) ([1e1d46a](https://github.com/otto-nation/otto-workbench/commit/1e1d46a8ea4fc3a15bc0a8ec41b8d966d9eb905e))
* **gh:** say the owner guard does not expand --repo-dir variables ([#1815](https://github.com/otto-nation/otto-workbench/issues/1815)) ([df76490](https://github.com/otto-nation/otto-workbench/commit/df764900a4115b9a11ee0d47e5c01dbfec3998e1))
* **gh:** stop rediscovering a spent API budget one call at a time ([#1359](https://github.com/otto-nation/otto-workbench/issues/1359)) ([b4efd35](https://github.com/otto-nation/otto-workbench/commit/b4efd353a53341ee08a1591a333036492a1c22d6))
* **gh:** tell a failed lookup from an authoritative empty answer ([#1376](https://github.com/otto-nation/otto-workbench/issues/1376)) ([3883e49](https://github.com/otto-nation/otto-workbench/commit/3883e49867bbd3461da49758fe062b4a9ec3dfa8))
* **git,sync:** repair credential helper before ai sync; never prompt ([#1667](https://github.com/otto-nation/otto-workbench/issues/1667)) ([270aba1](https://github.com/otto-nation/otto-workbench/commit/270aba15e7ff7a9a650bfad5016304d4746a4cd0))
* **git:** drain awk so worktree lookups cannot die of SIGPIPE ([#1753](https://github.com/otto-nation/otto-workbench/issues/1753)) ([28ab3df](https://github.com/otto-nation/otto-workbench/commit/28ab3df61a6bc84f335cc0857dbe68500c6482ec))
* **git:** fetch a branch before wt switch creates its worktree ([#1630](https://github.com/otto-nation/otto-workbench/issues/1630)) ([46f05e0](https://github.com/otto-nation/otto-workbench/commit/46f05e0658e138000c2a1ac3fcb886cfb9316453))
* **git:** fetch the pinned brand tokens in pre-push instead of refusing ([#1931](https://github.com/otto-nation/otto-workbench/issues/1931)) ([7928e32](https://github.com/otto-nation/otto-workbench/commit/7928e3267e301cff1994ba8e220b5a1615b4b30f))
* **git:** install the hooks' tools on machines without Homebrew ([#1682](https://github.com/otto-nation/otto-workbench/issues/1682)) ([6383011](https://github.com/otto-nation/otto-workbench/commit/6383011b848d2f8844aeacc2a7f672ee0ccc630c))
* **git:** keep the operator's work out of the regeneration commit ([#1311](https://github.com/otto-nation/otto-workbench/issues/1311)) ([07c09a1](https://github.com/otto-nation/otto-workbench/commit/07c09a1d31e38f770cafe5dae0327b47c46485fb))
* **git:** refuse a commit whose signing would hang on pinentry ([#1681](https://github.com/otto-nation/otto-workbench/issues/1681)) ([c03d1e4](https://github.com/otto-nation/otto-workbench/commit/c03d1e4a4406a13fd877882dbcd695d9d97a5a21))
* **git:** run git status unbounded instead of under a fixed timeout ([#1707](https://github.com/otto-nation/otto-workbench/issues/1707)) ([ada2b92](https://github.com/otto-nation/otto-workbench/commit/ada2b921a1a106028d2af8360292410f9377da4d))
* **git:** serialize and retry every fetch into a shared .git ([#1764](https://github.com/otto-nation/otto-workbench/issues/1764)) ([1d49644](https://github.com/otto-nation/otto-workbench/commit/1d496442f7afb87c6a6afdbf86b64b6bd051c5bf))
* **git:** verify a dropped push instead of reporting a failed gate ([#1303](https://github.com/otto-nation/otto-workbench/issues/1303)) ([f844b2c](https://github.com/otto-nation/otto-workbench/commit/f844b2c506af663357419d6ddc268877aa0a2a61))
* **guards:** keep sessions out of the installed copy ([#1823](https://github.com/otto-nation/otto-workbench/issues/1823)) ([720acbe](https://github.com/otto-nation/otto-workbench/commit/720acbe93a1d83ac2580a692c4f389fb5523cc3e))
* **guard:** tokenize commands, and cut the guard to what it can enforce ([#1483](https://github.com/otto-nation/otto-workbench/issues/1483)) ([df77323](https://github.com/otto-nation/otto-workbench/commit/df773239bfce44c2544c1b9d1fe7e5f657208f23))
* **herdr:** allow herdr-app theming without tool selection ([#1818](https://github.com/otto-nation/otto-workbench/issues/1818)) ([7d8e570](https://github.com/otto-nation/otto-workbench/commit/7d8e570bbd84a10e2adb1bf3f984e372b87bdb77))
* **herdr:** compare a layout to the workbench copy as JSON ([#1925](https://github.com/otto-nation/otto-workbench/issues/1925)) ([3b954a0](https://github.com/otto-nation/otto-workbench/commit/3b954a06799406488719dbc280012f147c0f16e7))
* **herdr:** keep the Batch selection until the run starts ([#1940](https://github.com/otto-nation/otto-workbench/issues/1940)) ([fa35a75](https://github.com/otto-nation/otto-workbench/commit/fa35a7531ec5d0b66ef836aa2054b43236440596))
* **herdr:** load team-prs boards for repos with many open PRs ([#1889](https://github.com/otto-nation/otto-workbench/issues/1889)) ([6d4ff68](https://github.com/otto-nation/otto-workbench/commit/6d4ff68c3160193a5a54b1a38d19de5fa178a8d6))
* **herdr:** match DESIGN.md states and selected cues in the PRs board ([#1924](https://github.com/otto-nation/otto-workbench/issues/1924)) ([e696636](https://github.com/otto-nation/otto-workbench/commit/e696636211b6a658daafc46bbca66971997b15c0))
* **herdr:** team-prs finds the workbench pr on remote machines ([#1883](https://github.com/otto-nation/otto-workbench/issues/1883)) ([d5ff94a](https://github.com/otto-nation/otto-workbench/commit/d5ff94a6a03f4b99aa1cb228e33a44435581c19c))
* **herdr:** theme herdr-app chrome with the Gruvbox palette ([#1821](https://github.com/otto-nation/otto-workbench/issues/1821)) ([df97be3](https://github.com/otto-nation/otto-workbench/commit/df97be30076b9d0a93238b13a3a62456fd8e70cc))
* **hooks:** distinguish a gitleaks failure from a secret finding ([#1556](https://github.com/otto-nation/otto-workbench/issues/1556)) ([6b4a76f](https://github.com/otto-nation/otto-workbench/commit/6b4a76f46d7e08d4851f0f3f7efc8e95e7fd47c8))
* **install:** a tool pick adds to the selection; --remove drops one ([#1910](https://github.com/otto-nation/otto-workbench/issues/1910)) ([f200f7c](https://github.com/otto-nation/otto-workbench/commit/f200f7c79dc876d8767e7c682bde228e480d76b0))
* keep maintenance and herdr-app sync from drifting silently ([#1923](https://github.com/otto-nation/otto-workbench/issues/1923)) ([7a94d56](https://github.com/otto-nation/otto-workbench/commit/7a94d565a74099951cf13d572cd3c8aa0e53244f))
* **lock:** let one process hold locks on several targets ([#1528](https://github.com/otto-nation/otto-workbench/issues/1528)) ([8bfbd6d](https://github.com/otto-nation/otto-workbench/commit/8bfbd6dea4121667b1fc3f51717cee66c082c99c))
* **maintenance:** arm the systemd timer on manager start ([#1851](https://github.com/otto-nation/otto-workbench/issues/1851)) ([1a346e5](https://github.com/otto-nation/otto-workbench/commit/1a346e5de665b394b23270316ad065eb86bbe4d2))
* **maintenance:** bound the scheduled fetch and sync ([#1848](https://github.com/otto-nation/otto-workbench/issues/1848)) ([759f887](https://github.com/otto-nation/otto-workbench/commit/759f887120652aa4610c778aad492e6be01a6428))
* **migrations:** drop two redundant symlink-removal migrations ([#1561](https://github.com/otto-nation/otto-workbench/issues/1561)) ([43b8814](https://github.com/otto-nation/otto-workbench/commit/43b88143082a7702ad948956d4d4fb54dda8a7a3))
* **migrations:** park memory no repo keys instead of retrying forever ([#1647](https://github.com/otto-nation/otto-workbench/issues/1647)) ([b565ce6](https://github.com/otto-nation/otto-workbench/commit/b565ce6e1810c0b76bb7528d6e0a917f269baefd))
* **migrations:** treat an empty memory directory as nothing to carry ([#1554](https://github.com/otto-nation/otto-workbench/issues/1554)) ([c0800d2](https://github.com/otto-nation/otto-workbench/commit/c0800d264e67946fc81dd0547b72e5489d2cac67))
* **packages:** fall back to mise when a Homebrew install fails ([#1777](https://github.com/otto-nation/otto-workbench/issues/1777)) ([9a14f51](https://github.com/otto-nation/otto-workbench/commit/9a14f510991f3b99dddd21cca6e1fdb09e8ace87))
* **packages:** install a pipx backend's uv before handing mise the spec ([#1779](https://github.com/otto-nation/otto-workbench/issues/1779)) ([f203d36](https://github.com/otto-nation/otto-workbench/commit/f203d36f0181a81dec34240d1db5085acb7b4545))
* **packages:** require uv for pipx specs; stop when the backend tool fails ([#1781](https://github.com/otto-nation/otto-workbench/issues/1781)) ([173f9fb](https://github.com/otto-nation/otto-workbench/commit/173f9fbf33766794e3bbc7e22e9623e4685ea1f1))
* **pi:** accept providers delegating to pi-ai's transport ([#1669](https://github.com/otto-nation/otto-workbench/issues/1669)) ([aa26c9a](https://github.com/otto-nation/otto-workbench/commit/aa26c9a7b9b6ae8761341a0500719cf9ac178f1a))
* **pi:** bound git and suites by SIGTERM, not the bash tool's SIGKILL ([#1771](https://github.com/otto-nation/otto-workbench/issues/1771)) ([22fd96b](https://github.com/otto-nation/otto-workbench/commit/22fd96b3c5c3f821c4bbed8084a7315d909617b0))
* **pi:** bound pi --list-models on the sync path ([#1828](https://github.com/otto-nation/otto-workbench/issues/1828)) ([a057035](https://github.com/otto-nation/otto-workbench/commit/a057035da375398870a04e216eff69ef327b5945))
* **pi:** bound pi update during sync ([#1829](https://github.com/otto-nation/otto-workbench/issues/1829)) ([cd4e364](https://github.com/otto-nation/otto-workbench/commit/cd4e3647f9c95c6790728c463df54a5f25df6e99))
* **pi:** check model ids after package refresh, from the user's pi ([#1678](https://github.com/otto-nation/otto-workbench/issues/1678)) ([e09b2d4](https://github.com/otto-nation/otto-workbench/commit/e09b2d4eb692c71af5fa5c0aa85e01c9981050e4))
* **pi:** check the user's own pi in sync, and name a pin as the cure ([#1675](https://github.com/otto-nation/otto-workbench/issues/1675)) ([dde40d7](https://github.com/otto-nation/otto-workbench/commit/dde40d7b09071623373ee7a158c2c7b3775cfb52))
* **pi:** compare extension clones against the managed host pi ([#1703](https://github.com/otto-nation/otto-workbench/issues/1703)) ([36ac3d9](https://github.com/otto-nation/otto-workbench/commit/36ac3d9bd0abbb1e2dd6d01a05dc5c6c06fd464d))
* **pi:** deliver superpowers bootstrap via system prompt ([#1571](https://github.com/otto-nation/otto-workbench/issues/1571)) ([f9ced37](https://github.com/otto-nation/otto-workbench/commit/f9ced37a505f525524f91d606344795534858f33))
* **pi:** hold the PR comment tools to the owner boundary ([#1838](https://github.com/otto-nation/otto-workbench/issues/1838)) ([cca8962](https://github.com/otto-nation/otto-workbench/commit/cca896246a0090aa8ac78cc1e36f0107749de347))
* **pi:** import shared modules from detect.ts, never index.ts ([#1748](https://github.com/otto-nation/otto-workbench/issues/1748)) ([e85c8b7](https://github.com/otto-nation/otto-workbench/commit/e85c8b703efb81f29de2e1cd2d158954a8aaa381))
* **pi:** refuse unscoped test runners in review sessions ([#1497](https://github.com/otto-nation/otto-workbench/issues/1497)) ([1b5eb87](https://github.com/otto-nation/otto-workbench/commit/1b5eb87c4f63dd3f3dc0a61c972f825966d2e0e9))
* **pi:** skip _-prefixed extension dirs without warning ([#1406](https://github.com/otto-nation/otto-workbench/issues/1406)) ([52d4fc9](https://github.com/otto-nation/otto-workbench/commit/52d4fc9910ee5f81b2da88650ef18036d980eb44))
* **pi:** steer one-shot sessions to foreground work ([#1743](https://github.com/otto-nation/otto-workbench/issues/1743)) ([c5ff57a](https://github.com/otto-nation/otto-workbench/commit/c5ff57aa5bc71bd7820b88aa1ce1e5d5446071ed))
* **pr-ci:** read a cancelled run's failed jobs instead of dropping it ([#1336](https://github.com/otto-nation/otto-workbench/issues/1336)) ([9c0036b](https://github.com/otto-nation/otto-workbench/commit/9c0036bcfe358a253858b704e71d58255c753170))
* **pr-comments:** hold publishing on what the verify gate decided ([#1421](https://github.com/otto-nation/otto-workbench/issues/1421)) ([17eb13d](https://github.com/otto-nation/otto-workbench/commit/17eb13da45d0839ffdd1a8f4adb25749e7ac26af))
* **pr:** check a hand-written PR body against the repo's template ([#1301](https://github.com/otto-nation/otto-workbench/issues/1301)) ([3829fb5](https://github.com/otto-nation/otto-workbench/commit/3829fb58e65c6205b3f4a05573a28b0eb9a24194))
* **pr:** create a worktree for a branch that has none from main ([#1685](https://github.com/otto-nation/otto-workbench/issues/1685)) ([39ddce0](https://github.com/otto-nation/otto-workbench/commit/39ddce0b0be35aa6af6af31bf46f1e8909bc7f1b))
* **pr:** declare and take run locks per command in dispatch ([#1705](https://github.com/otto-nation/otto-workbench/issues/1705)) ([7b21760](https://github.com/otto-nation/otto-workbench/commit/7b2176009797f7fe71eceaf256f6c6ebcc24dada))
* **pr:** follow rebased fix commits via git's rewrite record ([#1584](https://github.com/otto-nation/otto-workbench/issues/1584)) ([1b81d7c](https://github.com/otto-nation/otto-workbench/commit/1b81d7c65b614c7113da1f2edbee14362a6067de))
* **pr:** give triage real code context and scope the fix agent's write grant ([#1551](https://github.com/otto-nation/otto-workbench/issues/1551)) ([562eba5](https://github.com/otto-nation/otto-workbench/commit/562eba5324655e998c1548c79212693c8b9dbff8))
* **pr:** keep a debt a later round did not raise ([#1391](https://github.com/otto-nation/otto-workbench/issues/1391)) ([babb456](https://github.com/otto-nation/otto-workbench/commit/babb4563a7131c7427d1e18d3747afed1e33bf02))
* **pr:** keep a decomposed comment item's identity, date and verdict ([#1338](https://github.com/otto-nation/otto-workbench/issues/1338)) ([7ad3e5e](https://github.com/otto-nation/otto-workbench/commit/7ad3e5eb2d3983dc9767692188077f73b0e2196a))
* **pr:** keep settled threads out of re-triage ([#1751](https://github.com/otto-nation/otto-workbench/issues/1751)) ([6027ec0](https://github.com/otto-nation/otto-workbench/commit/6027ec0d74fe85869c5d87caf3c8e9c2e1bcde46))
* **pr:** lease force-pushes against the replayed tip and lock the worktree written to ([#1390](https://github.com/otto-nation/otto-workbench/issues/1390)) ([6cf312c](https://github.com/otto-nation/otto-workbench/commit/6cf312c4ad385d13bb5d4d5d8b3d10f5f7149c31))
* **pr:** let PR template sections marked deletable be omitted ([#1750](https://github.com/otto-nation/otto-workbench/issues/1750)) ([c00394f](https://github.com/otto-nation/otto-workbench/commit/c00394f7bafb4d4890c5fc3f3a633a58a5400890))
* **pr:** match required template headers as heading lines ([#1760](https://github.com/otto-nation/otto-workbench/issues/1760)) ([c7f6e83](https://github.com/otto-nation/otto-workbench/commit/c7f6e83019b8640accdfc2a10d191210f963e294))
* **proc:** terminate before killing so git can drop its locks ([#1744](https://github.com/otto-nation/otto-workbench/issues/1744)) ([7407538](https://github.com/otto-nation/otto-workbench/commit/74075389c64cd82ee14f7d71ff09d2be65b39381))
* **pr:** pr create's follow-ups after it landed in [#1609](https://github.com/otto-nation/otto-workbench/issues/1609) ([#1624](https://github.com/otto-nation/otto-workbench/issues/1624)) ([de899f3](https://github.com/otto-nation/otto-workbench/commit/de899f343adae29a7554063f22c74916e9e151b1)), closes [#1585](https://github.com/otto-nation/otto-workbench/issues/1585)
* **pr:** refuse the summary while a handed-back thread is unanswered ([#1811](https://github.com/otto-nation/otto-workbench/issues/1811)) ([98e9728](https://github.com/otto-nation/otto-workbench/commit/98e9728a4f636c1b82e2db3f80dc4a064b366a96))
* **pr:** release a batch item's target lock once the item is terminal ([#1740](https://github.com/otto-nation/otto-workbench/issues/1740)) ([76dd2e7](https://github.com/otto-nation/otto-workbench/commit/76dd2e7a0261ee5d844f55f8994075b4b7d55f4a))
* **pr:** render every forge-specific string on the forge the repo is on ([#1536](https://github.com/otto-nation/otto-workbench/issues/1536)) ([86bdd43](https://github.com/otto-nation/otto-workbench/commit/86bdd430e711ec551accf4a4950a220a33f34031))
* **pr:** report fix commits truthfully from land through closeout ([#1731](https://github.com/otto-nation/otto-workbench/issues/1731)) ([98698e5](https://github.com/otto-nation/otto-workbench/commit/98698e524d13d88ee84c58231c1848da44b27543))
* **pr:** resolve a self-review locally; stop retrying permission denials ([#1346](https://github.com/otto-nation/otto-workbench/issues/1346)) ([66401ed](https://github.com/otto-nation/otto-workbench/commit/66401ed848443dc79048c033fb9f6de86bda9626))
* **pr:** resolve only the requested branch's worktree and SHA ([#1710](https://github.com/otto-nation/otto-workbench/issues/1710)) ([f417d53](https://github.com/otto-nation/otto-workbench/commit/f417d53552af8710fbc80a2ed6c7d4f57eba16f6))
* **pr:** resolve PR template and repo root independently of cwd and git env ([#1382](https://github.com/otto-nation/otto-workbench/issues/1382)) ([1ab1e5c](https://github.com/otto-nation/otto-workbench/commit/1ab1e5c3e005771ae0670400313b93b12d67df2c))
* **pr:** resume a paused rebase without naming the branch ([#1625](https://github.com/otto-nation/otto-workbench/issues/1625)) ([f796d4a](https://github.com/otto-nation/otto-workbench/commit/f796d4a27fd3629746f49f6f2f2cf3cb80a27553))
* **pr:** send --pr runs to the head branch's worktree ([#1617](https://github.com/otto-nation/otto-workbench/issues/1617)) ([3cf6975](https://github.com/otto-nation/otto-workbench/commit/3cf69750c67777f30d4c27b6693bf4f52baea43a))
* **pr:** settle a thread the PR already shows as answered ([#1334](https://github.com/otto-nation/otto-workbench/issues/1334)) ([36e9ca3](https://github.com/otto-nation/otto-workbench/commit/36e9ca3726c266958568c1e20ab7fa1cb4419271))
* **pr:** show pre-push hook progress during pr create ([#1699](https://github.com/otto-nation/otto-workbench/issues/1699)) ([05497a3](https://github.com/otto-nation/otto-workbench/commit/05497a3f7ff603bd3d2ec8742bd94bc7fe1c5029))
* **pr:** stop citing a commit the row's evidence no longer supports ([#1531](https://github.com/otto-nation/otto-workbench/issues/1531)) ([b8af0ae](https://github.com/otto-nation/otto-workbench/commit/b8af0aeea4b5e2bd05ac5b66f9132012a84526af))
* **pr:** stop trusting cached PR state past the commit it describes ([#1527](https://github.com/otto-nation/otto-workbench/issues/1527)) ([288ac7b](https://github.com/otto-nation/otto-workbench/commit/288ac7b8767741dc3fd4f3db47c10c4a749616c9))
* **push:** give the bash bridge the trail its siblings already have ([#1553](https://github.com/otto-nation/otto-workbench/issues/1553)) ([0fde35c](https://github.com/otto-nation/otto-workbench/commit/0fde35cb27f66762d382d2c1464b43d66f1c326c))
* **push:** tell an auth refusal apart from a network one, and say which ([#1486](https://github.com/otto-nation/otto-workbench/issues/1486)) ([4b2e6ea](https://github.com/otto-nation/otto-workbench/commit/4b2e6eae780596b5437568f2c555666ef5c1a70f))
* **rebase:** clamp conflict context; stop aborting on one bad resolution ([#1567](https://github.com/otto-nation/otto-workbench/issues/1567)) ([447c904](https://github.com/otto-nation/otto-workbench/commit/447c9043a3e8d1dedfd35a3e56d641cb386d8bee))
* **rebase:** fold fixup! commits on git older than 2.44 ([#1735](https://github.com/otto-nation/otto-workbench/issues/1735)) ([a852413](https://github.com/otto-nation/otto-workbench/commit/a8524130597d7d0eeac7d756b1eddd89aad4c1e2))
* **rebase:** lease a force-push against the tip it replayed ([#1383](https://github.com/otto-nation/otto-workbench/issues/1383)) ([2a32aea](https://github.com/otto-nation/otto-workbench/commit/2a32aea7e858eb10484eb2d28e6fcc801c657df3))
* **rebase:** record history rewrites when a repo sets its own hooksPath ([#1732](https://github.com/otto-nation/otto-workbench/issues/1732)) ([3bac380](https://github.com/otto-nation/otto-workbench/commit/3bac3801c8335387066951e5e3852693ba806d22))
* **rebase:** reject resolutions that echo their context; hold rerere off ([#1484](https://github.com/otto-nation/otto-workbench/issues/1484)) ([43553c4](https://github.com/otto-nation/otto-workbench/commit/43553c45b4874af67b486a7fd14b8c190c91753a))
* **rebase:** stop the skill detaching its own job; guard it under Pi ([#1307](https://github.com/otto-nation/otto-workbench/issues/1307)) ([f57d7aa](https://github.com/otto-nation/otto-workbench/commit/f57d7aa1940cfb00ae5bbd1322ea2f879e853bb2))
* **retro,tests:** keep threads a failed refetch would drop; sandbox the cache root ([#1407](https://github.com/otto-nation/otto-workbench/issues/1407)) ([661a1b4](https://github.com/otto-nation/otto-workbench/commit/661a1b4567086d6b4a257e9e531d12aec8203401))
* **retro:** bound the review deletion to the scan that earned it ([#1356](https://github.com/otto-nation/otto-workbench/issues/1356)) ([7a5d99e](https://github.com/otto-nation/otto-workbench/commit/7a5d99e75299205538b13d3e236c1de04be90b60))
* **retro:** expand registry paths so the scan resolves its GitHub repos ([#1344](https://github.com/otto-nation/otto-workbench/issues/1344)) ([52154e8](https://github.com/otto-nation/otto-workbench/commit/52154e8b686ce4620c09c176edfb596ccf1c3103))
* **retro:** report a passage snippet for a rule file with no bullets ([#1337](https://github.com/otto-nation/otto-workbench/issues/1337)) ([bb9b2ff](https://github.com/otto-nation/otto-workbench/commit/bb9b2ff3fbab95c701c1c0b89e3f35ccc5ac9684))
* **retro:** score rules by passage so gaps are reported ([#1299](https://github.com/otto-nation/otto-workbench/issues/1299)) ([95bbde6](https://github.com/otto-nation/otto-workbench/commit/95bbde6bb4cf3e268be2d28a0abd1a13457b4a3a))
* **review-guard:** detect writes by flag position and parse every -c spelling ([#1480](https://github.com/otto-nation/otto-workbench/issues/1480)) ([e549560](https://github.com/otto-nation/otto-workbench/commit/e549560b999cdb4e1f599b6b7fd9420aa19e63a0))
* **review:** a non-UTF-8 file in the diff aborts the whole review run ([#1341](https://github.com/otto-nation/otto-workbench/issues/1341)) ([474914d](https://github.com/otto-nation/otto-workbench/commit/474914d345abdc4bf035f17cf82c8ad79b0487de))
* **review:** a run where every agent failed states no verdict, exits 1 ([#1721](https://github.com/otto-nation/otto-workbench/issues/1721)) ([d9e5a69](https://github.com/otto-nation/otto-workbench/commit/d9e5a69e7d1dd4abedc36c6e9c7bb49223363566))
* **review:** accept markdown emphasis after a prior-finding verdict ([#1297](https://github.com/otto-nation/otto-workbench/issues/1297)) ([7bf9386](https://github.com/otto-nation/otto-workbench/commit/7bf9386e7aee036ab241b301839819747ddfc2d0))
* **review:** budget the 5.5 Sonnet and Opus models ([#1572](https://github.com/otto-nation/otto-workbench/issues/1572)) ([9128b10](https://github.com/otto-nation/otto-workbench/commit/9128b109a4c17f2db7ace800b35a532ceadaf844))
* **review:** check declines and keep wrapped reasons whole ([#1418](https://github.com/otto-nation/otto-workbench/issues/1418)) ([d7bdd30](https://github.com/otto-nation/otto-workbench/commit/d7bdd3032fb987dd9c9f5c1689b1f90388ebb407))
* **review:** count the single-agent disprove spend in the cost ([#1908](https://github.com/otto-nation/otto-workbench/issues/1908)) ([2a2bb75](https://github.com/otto-nation/otto-workbench/commit/2a2bb7564d046d9725368cccccd0027800928c16))
* **review:** derive a stacked branch's real base instead of the trunk ([#1435](https://github.com/otto-nation/otto-workbench/issues/1435)) ([fa45d48](https://github.com/otto-nation/otto-workbench/commit/fa45d48814fa75338f8c939b2702942bd4bb5ee4))
* **review:** derive the prompt ceiling from the model's context window ([#1330](https://github.com/otto-nation/otto-workbench/issues/1330)) ([a367193](https://github.com/otto-nation/otto-workbench/commit/a367193467603f889e881077dd2805d51b72dc80))
* **review:** end every review range at the stamped head, not live HEAD ([#1578](https://github.com/otto-nation/otto-workbench/issues/1578)) ([61168a2](https://github.com/otto-nation/otto-workbench/commit/61168a23bab67081617b81d7ce72c61bed650b0e))
* **review:** escape prose cells in the deferred tracking issue ([#1310](https://github.com/otto-nation/otto-workbench/issues/1310)) ([055b611](https://github.com/otto-nation/otto-workbench/commit/055b6116c4d989ebb9769fc1f44dd0a7d823d5b0))
* **review:** file the tracking issue on config; report a bad --track ([#1335](https://github.com/otto-nation/otto-workbench/issues/1335)) ([f7b8651](https://github.com/otto-nation/otto-workbench/commit/f7b86513b34d70948d4c4070ae9d963cf1a26cb8))
* **review:** focus follow-ups; one degraded-check warning ([#1810](https://github.com/otto-nation/otto-workbench/issues/1810)) ([53ce285](https://github.com/otto-nation/otto-workbench/commit/53ce285e8ba5e786c103bc3c30d6bc7bcf037752))
* **review:** forbid unrun execution claims; give the guard one owner ([#1562](https://github.com/otto-nation/otto-workbench/issues/1562)) ([d3fa91d](https://github.com/otto-nation/otto-workbench/commit/d3fa91d64e68c77191cb3a463beb7195ec2fb0d5))
* **review:** hedge a fix the verify gate could not stand behind ([#1450](https://github.com/otto-nation/otto-workbench/issues/1450)) ([95a73b8](https://github.com/otto-nation/otto-workbench/commit/95a73b84eff42391de9e7623f6f164e2f488d7cd))
* **review:** keep a claim finding's answer across every round ([#1879](https://github.com/otto-nation/otto-workbench/issues/1879)) ([36b4e62](https://github.com/otto-nation/otto-workbench/commit/36b4e62b18f3964429e9793aae6a9d55af262746))
* **review:** keep a prior-findings tally out of the review summary ([#1534](https://github.com/otto-nation/otto-workbench/issues/1534)) ([c16a918](https://github.com/otto-nation/otto-workbench/commit/c16a91896f328696b9afb236df3a0170b3740196))
* **review:** keep the prior-findings ledger out of the posted body ([#1532](https://github.com/otto-nation/otto-workbench/issues/1532)) ([cbe403f](https://github.com/otto-nation/otto-workbench/commit/cbe403f784a53206f4d365d3a13ac26b9574af48))
* **review:** keep what a review found when a run ends early ([#1522](https://github.com/otto-nation/otto-workbench/issues/1522)) ([1475bde](https://github.com/otto-nation/otto-workbench/commit/1475bde12460adae2cccea91e052a9a90b9b4d8f))
* **review:** lock the trees a review switches to and writes ([#1389](https://github.com/otto-nation/otto-workbench/issues/1389)) ([38cf455](https://github.com/otto-nation/otto-workbench/commit/38cf45543b4124f3150969512e2d20224a0e89e7))
* **review:** make self-review rounds converge ([#1774](https://github.com/otto-nation/otto-workbench/issues/1774)) ([8a63506](https://github.com/otto-nation/otto-workbench/commit/8a635062e36a12900fd9aa8c5f2c285386ecb155))
* **review:** name an unserved pi model instead of failing on stdin ([#1702](https://github.com/otto-nation/otto-workbench/issues/1702)) ([9e5a92a](https://github.com/otto-nation/otto-workbench/commit/9e5a92acc039cd7cefc2b23bdafa3c2a379cf587))
* **review:** post clean review body ([#1796](https://github.com/otto-nation/otto-workbench/issues/1796)) ([f588628](https://github.com/otto-nation/otto-workbench/commit/f588628ae0fed19714c4fadf951776306047030e))
* **review:** post record finding IDs, not positional ones ([#1938](https://github.com/otto-nation/otto-workbench/issues/1938)) ([1ee0297](https://github.com/otto-nation/otto-workbench/commit/1ee02975670a8a875161c5f16114a19633716d0d))
* **review:** post via pr review --post; validate prose CLI refs ([#1670](https://github.com/otto-nation/otto-workbench/issues/1670)) ([bb16d74](https://github.com/otto-nation/otto-workbench/commit/bb16d742debdb6aaee04110cc73d28adf84c8455))
* **review:** refuse --reply beside a phase flag; test and share thread reads ([#1380](https://github.com/otto-nation/otto-workbench/issues/1380)) ([c5ff1a5](https://github.com/otto-nation/otto-workbench/commit/c5ff1a5062faacce0b9f08ca5d0f395d716c20d9))
* **review:** refuse a mistyped --base instead of reviewing nothing ([#1438](https://github.com/otto-nation/otto-workbench/issues/1438)) ([0a2ab10](https://github.com/otto-nation/otto-workbench/commit/0a2ab1033fe648f6ccc4f33ebc48a6aeff66bdf1))
* **review:** refuse to publish a review another run wrote ([#1393](https://github.com/otto-nation/otto-workbench/issues/1393)) ([eee1ca3](https://github.com/otto-nation/otto-workbench/commit/eee1ca3e90faf261ea2e9cac78706de78f158a01)), closes [#1386](https://github.com/otto-nation/otto-workbench/issues/1386)
* **review:** require a size floor before grouping earns an agent ([#1491](https://github.com/otto-nation/otto-workbench/issues/1491)) ([87952e4](https://github.com/otto-nation/otto-workbench/commit/87952e4e6e6e0d40a5dbd6ffd3c02b6ea95c4a48))
* **review:** route GitHub issue calls to the host base_url names ([#1434](https://github.com/otto-nation/otto-workbench/issues/1434)) ([35ec3d7](https://github.com/otto-nation/otto-workbench/commit/35ec3d7e7db50eb70045501d6e2cadf68e45b03d))
* **review:** shed sparse files only when the collection overflows ([#1452](https://github.com/otto-nation/otto-workbench/issues/1452)) ([5c8e275](https://github.com/otto-nation/otto-workbench/commit/5c8e27525495fed4afabf4d5a29694feebaf52c3))
* **review:** stop an unreadable pi catalogue aborting the budget ([#1816](https://github.com/otto-nation/otto-workbench/issues/1816)) ([d61512c](https://github.com/otto-nation/otto-workbench/commit/d61512cc65a54b39f0b86a3c0290cb7f7a86ff1c))
* **review:** stop gc deleting a review dir a run just created ([#1408](https://github.com/otto-nation/otto-workbench/issues/1408)) ([340493e](https://github.com/otto-nation/otto-workbench/commit/340493ed6fef522d820e5fe45ec026d50d742e9e))
* **review:** stop reposting deduplicated findings in the review body ([#1672](https://github.com/otto-nation/otto-workbench/issues/1672)) ([d1a4d6c](https://github.com/otto-nation/otto-workbench/commit/d1a4d6c77bf499f22221ed41e98012f249908059))
* **review:** take the origin's host only when it names the repo under review ([#1454](https://github.com/otto-nation/otto-workbench/issues/1454)) ([c3cff27](https://github.com/otto-nation/otto-workbench/commit/c3cff275f9c0e879b64be64de15a0891b3e369bc))
* **review:** verify prompts against the model's token budget ([#1605](https://github.com/otto-nation/otto-workbench/issues/1605)) ([5d78f51](https://github.com/otto-nation/otto-workbench/commit/5d78f51c34900c6c16b2cf901003f0f67345c2a9))
* **review:** verify the poster's path; stop children on kill ([#1599](https://github.com/otto-nation/otto-workbench/issues/1599)) ([aa5f14e](https://github.com/otto-nation/otto-workbench/commit/aa5f14ee944378c2ac6016e5f6ba75aef4228023))
* **review:** write prompt-stats.json atomically under a lock ([#1490](https://github.com/otto-nation/otto-workbench/issues/1490)) ([a7fa658](https://github.com/otto-nation/otto-workbench/commit/a7fa658492efeb974a45c3c5b99aa7be3f83ee4f))
* **rules:** stop harness-scoped prose hiding universal rules ([#1312](https://github.com/otto-nation/otto-workbench/issues/1312)) ([e0762bc](https://github.com/otto-nation/otto-workbench/commit/e0762bc88e64977df63f75b6e6d967a21ed520c4))
* self-review findings ([#1573](https://github.com/otto-nation/otto-workbench/issues/1573)) ([74bbd58](https://github.com/otto-nation/otto-workbench/commit/74bbd587c497fbee318727a97dc024bf36a385ff))
* **sessions:** address Pi's store with Pi's own transform ([#1374](https://github.com/otto-nation/otto-workbench/issues/1374)) ([60e48f3](https://github.com/otto-nation/otto-workbench/commit/60e48f31f387aaf2c8ae04102dc6173c4562d1f7))
* **sessions:** pin _encode_slug to a UTF-8 locale macOS has ([#1646](https://github.com/otto-nation/otto-workbench/issues/1646)) ([a4043aa](https://github.com/otto-nation/otto-workbench/commit/a4043aad72a379aef9e45f66ffc3e04de63b3c18))
* **setup:** bootstrap mise and install worktrunk in core on Linux ([#1684](https://github.com/otto-nation/otto-workbench/issues/1684)) ([1ddeaf5](https://github.com/otto-nation/otto-workbench/commit/1ddeaf52dd9bc15519b06f9806dc16eefd2d1ab1))
* **site:** pin the brand [@source](https://github.com/source) glob at src/ ([#1935](https://github.com/otto-nation/otto-workbench/issues/1935)) ([d5c46fc](https://github.com/otto-nation/otto-workbench/commit/d5c46fc2f8fa5560bbd90bbed8a8709a3154368f))
* **skills:** ci-failures targets the named branch, handles owned target ([#1795](https://github.com/otto-nation/otto-workbench/issues/1795)) ([140a0c4](https://github.com/otto-nation/otto-workbench/commit/140a0c4f75cef3fcfc493f8d4f7337cdeb27fd12))
* **skills:** make the session gates and their consumers harness-neutral ([#1353](https://github.com/otto-nation/otto-workbench/issues/1353)) ([1294137](https://github.com/otto-nation/otto-workbench/commit/129413749e81643eb2baec9f772330f1c6e93e85))
* **skills:** reject an empty --tool-schema document under jq 1.6 ([#1636](https://github.com/otto-nation/otto-workbench/issues/1636)) ([aab1d07](https://github.com/otto-nation/otto-workbench/commit/aab1d070051ec01c15b26ecf7d29b910475f3f17))
* **sync:** put user tool dirs on PATH so snippets are not removed ([#1668](https://github.com/otto-nation/otto-workbench/issues/1668)) ([585fd88](https://github.com/otto-nation/otto-workbench/commit/585fd880f445933c0f52110d628aab6d254e7d41))
* **sync:** rename legacy model vars and skip herdr update in a pane ([#1677](https://github.com/otto-nation/otto-workbench/issues/1677)) ([907c8fa](https://github.com/otto-nation/otto-workbench/commit/907c8faed01d8810ad1a0d36978d0ed6760abee4))
* **sync:** warn on placeholder git identity and an unread Pi model ([#1676](https://github.com/otto-nation/otto-workbench/issues/1676)) ([85f4e68](https://github.com/otto-nation/otto-workbench/commit/85f4e6847bb2bf4c5a18727c6e6a171249e40c6c))
* **task:** add WORKBENCH_LIB_DIR to source lib/ai from a branch ([#1302](https://github.com/otto-nation/otto-workbench/issues/1302)) ([10c6e7e](https://github.com/otto-nation/otto-workbench/commit/10c6e7e6741fde9448fdd59733a0b72a49b165b6))
* **test:** always run suites that scan the real registry tree ([#1663](https://github.com/otto-nation/otto-workbench/issues/1663)) ([06a9334](https://github.com/otto-nation/otto-workbench/commit/06a933431480b7e1ec608de38c5b23e1714f74a0))
* **test:** give the process-tree deadline case room to fork ([#1620](https://github.com/otto-nation/otto-workbench/issues/1620)) ([b6558ff](https://github.com/otto-nation/otto-workbench/commit/b6558ff2067993a0e99558aad188c01950876fa6))
* **test:** hide pi without narrowing PATH to a fixed list ([#1606](https://github.com/otto-nation/otto-workbench/issues/1606)) ([e3abac9](https://github.com/otto-nation/otto-workbench/commit/e3abac9f646dde7b33762863d2025da3f5e3c8b7))
* **test:** keep node and bash reachable in the resolver-path case ([#1632](https://github.com/otto-nation/otto-workbench/issues/1632)) ([739f589](https://github.com/otto-nation/otto-workbench/commit/739f589efbf98972f3a59e2d3bb7666a11b3c394))
* **test:** make a slow suite tell you what it is doing ([#1607](https://github.com/otto-nation/otto-workbench/issues/1607)) ([f2b9068](https://github.com/otto-nation/otto-workbench/commit/f2b90686808869c02954ffe54a9ce6b9e1db1589))
* **test:** pin Linux in the dev-deps missing-dependency check ([#1711](https://github.com/otto-nation/otto-workbench/issues/1711)) ([8d8c6fe](https://github.com/otto-nation/otto-workbench/commit/8d8c6fe8af0c4c89fbe870b2a8fa5cbfe27f9a15))
* **tests:** link the real binary behind a version-manager shim in narrow_path_to ([#1674](https://github.com/otto-nation/otto-workbench/issues/1674)) ([60a49bf](https://github.com/otto-nation/otto-workbench/commit/60a49bf342ae1b297833c16a2464cc53d6ceacbf))
* **tests:** name the pytest shadowing the one that has xdist ([#1482](https://github.com/otto-nation/otto-workbench/issues/1482)) ([dce7d66](https://github.com/otto-nation/otto-workbench/commit/dce7d664b69dfa5b152c1337aea4a1e74862e6c7))
* **tests:** pin a config root per bats case ([#1788](https://github.com/otto-nation/otto-workbench/issues/1788)) ([3d2f51c](https://github.com/otto-nation/otto-workbench/commit/3d2f51ccc635609747ee24b71507afb1741eaa17))
* **tests:** report the parallelism a suite run resolved ([#1423](https://github.com/otto-nation/otto-workbench/issues/1423)) ([9d524cc](https://github.com/otto-nation/otto-workbench/commit/9d524cca5c4875268ff9c5635670638d7e8c23d2))
* **tests:** silence SC2154 on bats-assigned stderr ([#1701](https://github.com/otto-nation/otto-workbench/issues/1701)) ([4743506](https://github.com/otto-nation/otto-workbench/commit/474350609094c448427a050fbb5baa8b574fe7c5))
* **tests:** stop a failed bats setup from wiping the real $TMPDIR ([#1351](https://github.com/otto-nation/otto-workbench/issues/1351)) ([95e696f](https://github.com/otto-nation/otto-workbench/commit/95e696f2fa72b559fdf0a3f988f563ec434bc431))
* **tests:** stop a stubbed registry scan costing pre-push minutes ([#1583](https://github.com/otto-nation/otto-workbench/issues/1583)) ([51e0c6c](https://github.com/otto-nation/otto-workbench/commit/51e0c6cbd165627fcc5ce6e567e97c56400ed238))
* **trail:** record an evidence-less fixed tick where otto-log finds it ([#1384](https://github.com/otto-nation/otto-workbench/issues/1384)) ([4f23d7d](https://github.com/otto-nation/otto-workbench/commit/4f23d7dc18ff30757e6f7c4cd95a2814cb2ebf31))
* **tree-lock:** tell a broken probe apart from a free tree ([#1673](https://github.com/otto-nation/otto-workbench/issues/1673)) ([144d97b](https://github.com/otto-nation/otto-workbench/commit/144d97bf0dc5790e080175093dc584910f4c6e7e))
* tree-scan test selection, gh flags, report detail, squash parents ([#1876](https://github.com/otto-nation/otto-workbench/issues/1876)) ([04dec92](https://github.com/otto-nation/otto-workbench/commit/04dec927b3e9b624f4ec2899dacb4611842b5d9c))
* **usage:** record provider, thinking, peak context and failures per call ([#1780](https://github.com/otto-nation/otto-workbench/issues/1780)) ([77e9178](https://github.com/otto-nation/otto-workbench/commit/77e9178e4f6f429ce88a8bb2377fd385025ecb83))
* verify claimed outcomes before reporting them ([#1658](https://github.com/otto-nation/otto-workbench/issues/1658)) ([ca58539](https://github.com/otto-nation/otto-workbench/commit/ca585394e1c9e3f3571d323a57185212e110f634))
* **wt-cleanup:** remove worktrees in the foreground ([#1582](https://github.com/otto-nation/otto-workbench/issues/1582)) ([2070aff](https://github.com/otto-nation/otto-workbench/commit/2070aff6759bbe1147875f26ac6bcd0f8d5ef92c))
* **wt:** keep a branch that has no commits rather than reading it as merged ([#1570](https://github.com/otto-nation/otto-workbench/issues/1570)) ([8e3f574](https://github.com/otto-nation/otto-workbench/commit/8e3f574bd4dfab79a43f44c58026f8d0a248b598))
* **zsh,git:** activate mise on Linux; detect usable credential helper ([#1666](https://github.com/otto-nation/otto-workbench/issues/1666)) ([70c9976](https://github.com/otto-nation/otto-workbench/commit/70c9976bc5abd8eb17ad356736d41674620c8586))
* **zsh:** install oh-my-zsh under Homebrew and load compinit ([#1812](https://github.com/otto-nation/otto-workbench/issues/1812)) ([b1cbf9c](https://github.com/otto-nation/otto-workbench/commit/b1cbf9c5d574da25103e2c3f6be9e722399527d7))
* **zsh:** install the shell's prompt, framework and plugins without Homebrew ([#1683](https://github.com/otto-nation/otto-workbench/issues/1683)) ([d38a80e](https://github.com/otto-nation/otto-workbench/commit/d38a80ee6f4de460aadcfb2593ab37f2248e4f9a))
* **zsh:** name helpers so Claude Code's shell snapshot keeps them ([#1775](https://github.com/otto-nation/otto-workbench/issues/1775)) ([aba3eb0](https://github.com/otto-nation/otto-workbench/commit/aba3eb073abbbad872d42a928fc43d95eae406ad))
* **zsh:** skip brew plugin glob when Homebrew is absent ([#1665](https://github.com/otto-nation/otto-workbench/issues/1665)) ([435d5c8](https://github.com/otto-nation/otto-workbench/commit/435d5c80d3e400d3bede5fedd52633315a79b415))


### Performance Improvements

* **guard:** one statement scan, six fewer forks ([#1545](https://github.com/otto-nation/otto-workbench/issues/1545)) ([0376b04](https://github.com/otto-nation/otto-workbench/commit/0376b049d219af1c8d5f0965bd3ab450b520b8d5))
* **herdr:** ask pr review --list only for what changed since the last poll ([#1899](https://github.com/otto-nation/otto-workbench/issues/1899)) ([43b662a](https://github.com/otto-nation/otto-workbench/commit/43b662a4a1a55c664ddc1a5c53ff28bc67157e88))
* **review:** cache session-log usage so pr review --list stays fast ([#1898](https://github.com/otto-nation/otto-workbench/issues/1898)) ([7d4291a](https://github.com/otto-nation/otto-workbench/commit/7d4291ad89d4ffbb8692d20b7e23aafd4049c1fe))
* **review:** size group parallelism from free capacity; raise self-review depth ([#1495](https://github.com/otto-nation/otto-workbench/issues/1495)) ([86b74a1](https://github.com/otto-nation/otto-workbench/commit/86b74a1644eebdaeba8e24d7b184dbf795deeb6e))
* **tests:** cut pre-push bats time; select suites by loaded helpers ([#1713](https://github.com/otto-nation/otto-workbench/issues/1713)) ([f34dfc8](https://github.com/otto-nation/otto-workbench/commit/f34dfc8e7b6e8c1679e9e0aba374d4bd325e1e26))
* **tests:** divide test parallelism across concurrent worktree runs ([#1478](https://github.com/otto-nation/otto-workbench/issues/1478)) ([96a33a7](https://github.com/otto-nation/otto-workbench/commit/96a33a748e56ee13249341f51e6731f31be953b2))
* **tests:** replace always-run test lists with select-on declarations ([#1714](https://github.com/otto-nation/otto-workbench/issues/1714)) ([a9219e0](https://github.com/otto-nation/otto-workbench/commit/a9219e03e07f1a0a20ca1e85747283714b53d710))
* **tests:** shard on measured runtime; cut the forks behind the slowest suite ([#1506](https://github.com/otto-nation/otto-workbench/issues/1506)) ([3b442f2](https://github.com/otto-nation/otto-workbench/commit/3b442f22acdff23848c4801b9be4edee0e33cc47))


### Dependencies

* bump @otto-nation/brand to 1.1.0 ([#1305](https://github.com/otto-nation/otto-workbench/issues/1305)) ([f54b41f](https://github.com/otto-nation/otto-workbench/commit/f54b41f828d1bda6b0c78133676b656b5a357dcc))
* bump @otto-nation/brand to 1.2.0 ([#1619](https://github.com/otto-nation/otto-workbench/issues/1619)) ([dcc72b0](https://github.com/otto-nation/otto-workbench/commit/dcc72b026dc05057b583011085cf63eb14892e81))
* bump @otto-nation/brand to 1.3.0 ([#1913](https://github.com/otto-nation/otto-workbench/issues/1913)) ([de65754](https://github.com/otto-nation/otto-workbench/commit/de6575406d6807ecb37cdd1e88c872f92ffa3a31))
* bump @otto-nation/brand to 1.4.0 ([#1926](https://github.com/otto-nation/otto-workbench/issues/1926)) ([21a92d9](https://github.com/otto-nation/otto-workbench/commit/21a92d967dd8fc8dc83a932e4baacb4700b32d98))
* bump @otto-nation/brand to 1.5.0 ([#1930](https://github.com/otto-nation/otto-workbench/issues/1930)) ([43c4bae](https://github.com/otto-nation/otto-workbench/commit/43c4baefab8b1b7ebc0c696b470d64c032db12aa))
* bump @otto-nation/brand to 1.6.0 ([#1934](https://github.com/otto-nation/otto-workbench/issues/1934)) ([d4ef193](https://github.com/otto-nation/otto-workbench/commit/d4ef193c8095634d6d17b6671f25a3e4ee196b49))


### Code Refactoring

* **agent:** phases name no default model; drop tier aliases ([#1772](https://github.com/otto-nation/otto-workbench/issues/1772)) ([d212a3d](https://github.com/otto-nation/otto-workbench/commit/d212a3dbc6e2ded3f2d289d54d6c2f8a45ebfde5))
* **agent:** remove WORKBENCH_AI_PROVIDER ([#1789](https://github.com/otto-nation/otto-workbench/issues/1789)) ([f6b03dd](https://github.com/otto-nation/otto-workbench/commit/f6b03dd40c53336cdf793fb72368c1e3de0f77a5))
* **ai:** dispatch pr subcommands in-process ([#1543](https://github.com/otto-nation/otto-workbench/issues/1543)) ([9fda861](https://github.com/otto-nation/otto-workbench/commit/9fda861c09e664c35b52eb6431f55b942b90537f))
* **ai:** fold the pr status dashboard into the library; sweep via migration ([#1340](https://github.com/otto-nation/otto-workbench/issues/1340)) ([ced4ebb](https://github.com/otto-nation/otto-workbench/commit/ced4ebbc0060325b8f1e027793b4bca6402bc0a8))
* **ai:** give pr a command registry ([#1499](https://github.com/otto-nation/otto-workbench/issues/1499)) ([29cb0df](https://github.com/otto-nation/otto-workbench/commit/29cb0df9c1f2cf2217c621a47f67b6a5bb32a44a)), closes [#909](https://github.com/otto-nation/otto-workbench/issues/909)
* **ai:** give pr an importable handler seam ([#1508](https://github.com/otto-nation/otto-workbench/issues/1508)) ([1cfc61d](https://github.com/otto-nation/otto-workbench/commit/1cfc61d93afc46a4d2289760314d99f3de709ec6)), closes [#909](https://github.com/otto-nation/otto-workbench/issues/909)
* **ai:** harness syncs read models from config.yml ([#1783](https://github.com/otto-nation/otto-workbench/issues/1783)) ([bb872a6](https://github.com/otto-nation/otto-workbench/commit/bb872a6dd4e74269a610aa71ff20578246bb36a0))
* **ai:** move deferred-issue filing into review module ([#1324](https://github.com/otto-nation/otto-workbench/issues/1324)) ([7ac2cfd](https://github.com/otto-nation/otto-workbench/commit/7ac2cfd01b29693cf11ca83e467e5c2cbdb7de6e))
* **ai:** move legacy review adoption into a migration ([#1332](https://github.com/otto-nation/otto-workbench/issues/1332)) ([e6dcf53](https://github.com/otto-nation/otto-workbench/commit/e6dcf53b4e12b5c26e312d97b0e888271b563ece))
* **ai:** move the comment fix pass into fix/ ([#1292](https://github.com/otto-nation/otto-workbench/issues/1292)) ([070e512](https://github.com/otto-nation/otto-workbench/commit/070e51239e39a454e66c89aa5211b0d57d4bd5f4))
* **ai:** move the review lifecycle into review/; one domain writer ([#1342](https://github.com/otto-nation/otto-workbench/issues/1342)) ([7aac0a7](https://github.com/otto-nation/otto-workbench/commit/7aac0a7f4b89ce09fefd0394419e994bfc5e9bb1))
* **ai:** name every ai/lib module through its package ([#1569](https://github.com/otto-nation/otto-workbench/issues/1569)) ([5a71453](https://github.com/otto-nation/otto-workbench/commit/5a714532902b0a112c2b32ffdb18c60831af2fe7))
* **ai:** read delegate flag arity in-process; delete --value-flags ([#1524](https://github.com/otto-nation/otto-workbench/issues/1524)) ([2871aab](https://github.com/otto-nation/otto-workbench/commit/2871aaba025d8ed45189493b801d6de72ba04255))
* **ai:** reduce review-threads to its entry point ([#1329](https://github.com/otto-nation/otto-workbench/issues/1329)) ([c2202f4](https://github.com/otto-nation/otto-workbench/commit/c2202f4df9b7fb122ee7c0b20250ed8dd66790ae))
* **ai:** retire the go-task AI targets and lib/ai shell layer ([#1659](https://github.com/otto-nation/otto-workbench/issues/1659)) ([5b3ab9f](https://github.com/otto-nation/otto-workbench/commit/5b3ab9f6eab12766e6d98676e2c7d7a1c9200bdd))
* **batch:** read the publish tree without moving origin refs ([#1831](https://github.com/otto-nation/otto-workbench/issues/1831)) ([4e26299](https://github.com/otto-nation/otto-workbench/commit/4e26299f3daac9229782318e00365e7915d50b7f))
* **batch:** remove --watch-ci from pr batch run ([#1803](https://github.com/otto-nation/otto-workbench/issues/1803)) ([7fb37d4](https://github.com/otto-nation/otto-workbench/commit/7fb37d4b46e90ea202a9d74020b4c4a6973c199a))
* **batch:** share review-currency and CI-need checks with pr ([#1694](https://github.com/otto-nation/otto-workbench/issues/1694)) ([055eda8](https://github.com/otto-nation/otto-workbench/commit/055eda834428bf723c64b0289d4321fb0247ab44))
* **batch:** trim rebase and peek_tree duplication; fix failed abort ([#1844](https://github.com/otto-nation/otto-workbench/issues/1844)) ([c15544a](https://github.com/otto-nation/otto-workbench/commit/c15544ae1c8a8afffafe73e1cb5538cf894f91a8))
* **ci:** move ci-check's body into pr.ci_check and rebase.ci_fix ([#1640](https://github.com/otto-nation/otto-workbench/issues/1640)) ([91f14b3](https://github.com/otto-nation/otto-workbench/commit/91f14b3482f456e97d826dfd6e9a31e5df8c30f1))
* **claude:** convert the four Claude hooks to shims ([#1616](https://github.com/otto-nation/otto-workbench/issues/1616)) ([5a2ce76](https://github.com/otto-nation/otto-workbench/commit/5a2ce763a6805d8eb497a72a8fef942c99f9812b))
* **claude:** move project scaffolding out of steps.sh ([#1603](https://github.com/otto-nation/otto-workbench/issues/1603)) ([0525121](https://github.com/otto-nation/otto-workbench/commit/0525121adf1e5e4fd0f1615982caf35c8a2aa57e))
* **config:** name issues.base_url for the instance, not the vendor ([#1429](https://github.com/otto-nation/otto-workbench/issues/1429)) ([e99491f](https://github.com/otto-nation/otto-workbench/commit/e99491f10a29726b8354ed57668945a973909fc7))
* **dream:** drop the unused session_counts helper ([#1369](https://github.com/otto-nation/otto-workbench/issues/1369)) ([18af7bf](https://github.com/otto-nation/otto-workbench/commit/18af7bf27091f0d39548e2d3f09a533d63faeb87))
* **eval:** convert eval-models and rules-canary to shims ([#1651](https://github.com/otto-nation/otto-workbench/issues/1651)) ([6dd7ebd](https://github.com/otto-nation/otto-workbench/commit/6dd7ebdb01b69eb076e84d2ec77e30d1e731e0a8))
* **fix:** split the verify gate out; index its chunk artifacts ([#1521](https://github.com/otto-nation/otto-workbench/issues/1521)) ([62a8149](https://github.com/otto-nation/otto-workbench/commit/62a8149dcfd9d78bbde5c059eb15ada2ff1d779c))
* **gh:** name the thread refetch page size; correct two stale docstrings ([#1398](https://github.com/otto-nation/otto-workbench/issues/1398)) ([c5f86a8](https://github.com/otto-nation/otto-workbench/commit/c5f86a844737456ad294d18cb29ac5a3504bee76))
* **gh:** split pr_reads into pr_pages, pr_data and pr_reads ([#1602](https://github.com/otto-nation/otto-workbench/issues/1602)) ([d6f33a4](https://github.com/otto-nation/otto-workbench/commit/d6f33a4983f23030b6b79ef381a51692c87a3b9d))
* **herdr:** drop the PRs board's Pin toggle ([#1922](https://github.com/otto-nation/otto-workbench/issues/1922)) ([61d97f6](https://github.com/otto-nation/otto-workbench/commit/61d97f60516d5be3ef3509150b401901b79a8cc1))
* **herdr:** finish the PRs board on brand 1.3.0; rename to prs ([#1920](https://github.com/otto-nation/otto-workbench/issues/1920)) ([6c1effb](https://github.com/otto-nation/otto-workbench/commit/6c1effb93a7c93cf7a809ba01a39d32a1ca3b23c))
* **herdr:** read brand tokens.json; take sizes from the brand ([#1928](https://github.com/otto-nation/otto-workbench/issues/1928)) ([55b4985](https://github.com/otto-nation/otto-workbench/commit/55b49856d5fc6fbbf4f1019d03e27f1ea03185aa))
* **herdr:** share team-prs's UI components as mods/_ui ([#1902](https://github.com/otto-nation/otto-workbench/issues/1902)) ([0b89d21](https://github.com/otto-nation/otto-workbench/commit/0b89d218654a40da4555343271cc8cd0f4d21bc7))
* **mcp:** discover tools from the registry, not by probing scripts ([#1559](https://github.com/otto-nation/otto-workbench/issues/1559)) ([eb2b8cc](https://github.com/otto-nation/otto-workbench/commit/eb2b8cc72493b2f6d9f4b7e208d00134df5f065b))
* **memory:** convert dream-scan and promote-scan to shims ([#1653](https://github.com/otto-nation/otto-workbench/issues/1653)) ([7c0495a](https://github.com/otto-nation/otto-workbench/commit/7c0495a3d2d6e96ae83c54ae415509e31be81e04)), closes [#911](https://github.com/otto-nation/otto-workbench/issues/911)
* **packages:** install package stacks on linux via mise ([#1708](https://github.com/otto-nation/otto-workbench/issues/1708)) ([bec72db](https://github.com/otto-nation/otto-workbench/commit/bec72db45d3f221a4cc9ab68e029c2619eb74a74))
* **pr:** drop the unwritten triage fields from the thread ledger ([#1754](https://github.com/otto-nation/otto-workbench/issues/1754)) ([c82af90](https://github.com/otto-nation/otto-workbench/commit/c82af90ad2afd42eec23235f87be7dd09fb1645a))
* **pr:** give each Action-cell wording one owner ([#1315](https://github.com/otto-nation/otto-workbench/issues/1315)) ([88ca3a7](https://github.com/otto-nation/otto-workbench/commit/88ca3a728649e726af986595d7acb8ba44495839))
* **pr:** give the comment anchor vocabulary one owner ([#1314](https://github.com/otto-nation/otto-workbench/issues/1314)) ([621758d](https://github.com/otto-nation/otto-workbench/commit/621758d3760699d8c74068bf55323549c7b2a1c5))
* **pr:** give the PR template one resolver ([#1477](https://github.com/otto-nation/otto-workbench/issues/1477)) ([090cde4](https://github.com/otto-nation/otto-workbench/commit/090cde400915add40577d5a70a194dc82f6e5488))
* **pr:** give the triage vocabulary one owner ([#1308](https://github.com/otto-nation/otto-workbench/issues/1308)) ([a0283cd](https://github.com/otto-nation/otto-workbench/commit/a0283cd8b7db785346778097d71a554adb5de706))
* **pr:** give two pieces of derived state their owner ([#1388](https://github.com/otto-nation/otto-workbench/issues/1388)) ([b2546d1](https://github.com/otto-nation/otto-workbench/commit/b2546d1968fa1c7681506ac272e9481dfc8dc52a))
* **pr:** move the describe pass into pr.describe ([#1637](https://github.com/otto-nation/otto-workbench/issues/1637)) ([4af9d26](https://github.com/otto-nation/otto-workbench/commit/4af9d263ea070548e878dc8ff86591b14f024b7a))
* **pr:** one owner for GH_TOKEN resolution in pr.gh_token ([#1588](https://github.com/otto-nation/otto-workbench/issues/1588)) ([532c5c3](https://github.com/otto-nation/otto-workbench/commit/532c5c3453fc61a2a9650fca52417402d48752ea))
* **pr:** re-arm fix flags through their owner ([#1504](https://github.com/otto-nation/otto-workbench/issues/1504)) ([2e539e3](https://github.com/otto-nation/otto-workbench/commit/2e539e3c48d04ecc19808903d6b72437fa274523)), closes [#1502](https://github.com/otto-nation/otto-workbench/issues/1502)
* **pr:** record published rows and replies in the comment itself ([#1575](https://github.com/otto-nation/otto-workbench/issues/1575)) ([8233164](https://github.com/otto-nation/otto-workbench/commit/8233164e09361f5c6b2403fb7ec5099897392b54))
* **rebase:** move the pr rebase commands into rebase.commands ([#1638](https://github.com/otto-nation/otto-workbench/issues/1638)) ([58d397e](https://github.com/otto-nation/otto-workbench/commit/58d397e003290b9ebd7b4a87977ef59fec85b77a))
* **retro:** convert retro-scan and retro-consume to shims ([#1612](https://github.com/otto-nation/otto-workbench/issues/1612)) ([6730434](https://github.com/otto-nation/otto-workbench/commit/6730434bddff355d7233a17f542139e42d67b443))
* **review:** agents write JSON artifacts ([#1769](https://github.com/otto-nation/otto-workbench/issues/1769)) ([0ef6331](https://github.com/otto-nation/otto-workbench/commit/0ef633135303cace3f5f8b6aa9e07edd574cc61b))
* **review:** drop fit_files' unused deprioritise parameter ([#1457](https://github.com/otto-nation/otto-workbench/issues/1457)) ([c9b54f5](https://github.com/otto-nation/otto-workbench/commit/c9b54f52a22066a09407dbfecc2959291b1cb853))
* **review:** harness-owned frontmatter; rename claude-review ([#1560](https://github.com/otto-nation/otto-workbench/issues/1560)) ([847cedd](https://github.com/otto-nation/otto-workbench/commit/847ceddb44be721c81b8655b72ac4cd610f76b04))
* **review:** make review.json the source of truth ([#1759](https://github.com/otto-nation/otto-workbench/issues/1759)) ([cd09857](https://github.com/otto-nation/otto-workbench/commit/cd09857ccaa8553f8cde41900f2dca8f2239c330))
* **review:** move pr comments' thread flow into review.comment_threads ([#1644](https://github.com/otto-nation/otto-workbench/issues/1644)) ([4d473a9](https://github.com/otto-nation/otto-workbench/commit/4d473a95c3c6a20b9e97e8bea467b0b70505c6cc))
* **review:** move review-orchestrate's run into review.orchestrate ([#1652](https://github.com/otto-nation/otto-workbench/issues/1652)) ([7ce05fb](https://github.com/otto-nation/otto-workbench/commit/7ce05fbad7503a2768be62f34936758a8948bf45))
* **review:** move review-positions and review-rebuild bodies into review ([#1621](https://github.com/otto-nation/otto-workbench/issues/1621)) ([eeb2db0](https://github.com/otto-nation/otto-workbench/commit/eeb2db0783de7d66505268538ab8705197ff1fc0)), closes [#911](https://github.com/otto-nation/otto-workbench/issues/911)
* **review:** move review-post's body into review.post_file ([#1643](https://github.com/otto-nation/otto-workbench/issues/1643)) ([54d9d18](https://github.com/otto-nation/otto-workbench/commit/54d9d184653fe371f2169f9f665721acf429535c))
* **review:** the record renders the PR comment body ([#1904](https://github.com/otto-nation/otto-workbench/issues/1904)) ([5956d8c](https://github.com/otto-nation/otto-workbench/commit/5956d8cb2a3e3864a1727957a3cfa6bd537e3ad5))
* **review:** unify the PR and self review flows behind one runner ([#1350](https://github.com/otto-nation/otto-workbench/issues/1350)) ([bcc9b51](https://github.com/otto-nation/otto-workbench/commit/bcc9b51ffecd7627cc6292aa7bac4affddddf1f1))
* **skills:** drop debugger's skip: field, which nothing reads ([#1496](https://github.com/otto-nation/otto-workbench/issues/1496)) ([3283a44](https://github.com/otto-nation/otto-workbench/commit/3283a44901a5030d0d6651dd967f34423c944e27))
* **task:** retire the task --global wrapper and the task component ([#1661](https://github.com/otto-nation/otto-workbench/issues/1661)) ([760bf7e](https://github.com/otto-nation/otto-workbench/commit/760bf7e239269366dc31281188aeb569d931bbb4))
* **trail:** convert otto-log and ai-usage-log to shims ([#1614](https://github.com/otto-nation/otto-workbench/issues/1614)) ([6c28ea3](https://github.com/otto-nation/otto-workbench/commit/6c28ea3750801b4321c1f8905d121b6ec959ec32))
* **workbench:** split otto-workbench's logic into lib/ ([#1610](https://github.com/otto-nation/otto-workbench/issues/1610)) ([b6e1cf3](https://github.com/otto-nation/otto-workbench/commit/b6e1cf363038db1fd2d267344b796ffb63e7ffaf))

## [1.47.0](https://github.com/otto-nation/otto-workbench/compare/v1.46.5...v1.47.0) (2026-07-31)


### Features

* **ci-check:** --wait mode with incremental reporting; fix log fallback ([#562](https://github.com/otto-nation/otto-workbench/issues/562)) ([57bfa11](https://github.com/otto-nation/otto-workbench/commit/57bfa11fb862365fb9c8bfa466a753b0959b1960))
* **review:** add verdict and status fields to post.jsonl ([#566](https://github.com/otto-nation/otto-workbench/issues/566)) ([7c58afd](https://github.com/otto-nation/otto-workbench/commit/7c58afd773ea55f9fcf35dc4bc46345a1bac792f))
* **review:** static analysis framework for review pipeline ([#565](https://github.com/otto-nation/otto-workbench/issues/565)) ([00de37f](https://github.com/otto-nation/otto-workbench/commit/00de37f98847ee3c721cd595e5526f39e823848c))


### Bug Fixes

* **pr-rebase:** handle detached HEAD worktrees ([#567](https://github.com/otto-nation/otto-workbench/issues/567)) ([bf6907f](https://github.com/otto-nation/otto-workbench/commit/bf6907fdd0a7e2e252ea96b7f2edbaad26352bd1))

## [1.46.5](https://github.com/otto-nation/otto-workbench/compare/v1.46.4...v1.46.5) (2026-07-28)


### Bug Fixes

* **review:** accurate cost, token, and duration tracking ([#557](https://github.com/otto-nation/otto-workbench/issues/557)) ([40f746d](https://github.com/otto-nation/otto-workbench/commit/40f746d4905de2af1047a44152f24d75fd4c2041))
* **review:** sonnet-only pipeline to prevent rate limiting ([#561](https://github.com/otto-nation/otto-workbench/issues/561)) ([c00121d](https://github.com/otto-nation/otto-workbench/commit/c00121d55954f6349ce5971d415cff675bccbb97))


### Performance Improvements

* **tests:** optimize slow bats test suite ([#560](https://github.com/otto-nation/otto-workbench/issues/560)) ([dd89604](https://github.com/otto-nation/otto-workbench/commit/dd896040f67e25399cdd208efe61292a57192843))

## [1.46.4](https://github.com/otto-nation/otto-workbench/compare/v1.46.3...v1.46.4) (2026-07-27)


### Bug Fixes

* **pr-rebase:** auto-fix pre-push check failures after conflict resolution ([#553](https://github.com/otto-nation/otto-workbench/issues/553)) ([0bc93a0](https://github.com/otto-nation/otto-workbench/commit/0bc93a08fccbee1b7acc039a6953cb2ec57c214d))
* **review:** fall back to sonnet on opus quota exhaustion ([#554](https://github.com/otto-nation/otto-workbench/issues/554)) ([554b737](https://github.com/otto-nation/otto-workbench/commit/554b737975179e6652b4596be0a33d04cab998ca))

## [1.46.3](https://github.com/otto-nation/otto-workbench/compare/v1.46.2...v1.46.3) (2026-07-24)


### Bug Fixes

* **pr-rebase:** auto-resolve generated files instead of AI resolution ([#547](https://github.com/otto-nation/otto-workbench/issues/547)) ([cc5da99](https://github.com/otto-nation/otto-workbench/commit/cc5da99398d40ba70b221a39e9a117764d26c287))
* **review:** improve pipeline resilience and failure observability ([#550](https://github.com/otto-nation/otto-workbench/issues/550)) ([14b810d](https://github.com/otto-nation/otto-workbench/commit/14b810d92beadaf2b242290f0c1fb3e45f4cd7d6))

## [1.46.2](https://github.com/otto-nation/otto-workbench/compare/v1.46.1...v1.46.2) (2026-07-24)


### Bug Fixes

* **pr-comments:** add permalinks for comment items and reviewer column in summary ([#544](https://github.com/otto-nation/otto-workbench/issues/544)) ([f0d98f5](https://github.com/otto-nation/otto-workbench/commit/f0d98f5973d95b8927e226d669d06080d8017e7b))

## [1.46.1](https://github.com/otto-nation/otto-workbench/compare/v1.46.0...v1.46.1) (2026-07-24)


### Bug Fixes

* **review:** retry synthesis on transient API errors; detect self-review fallback ([#541](https://github.com/otto-nation/otto-workbench/issues/541)) ([89b02d9](https://github.com/otto-nation/otto-workbench/commit/89b02d92f79f5a227d8128096a5cd372c7fa3bbb))

## [1.46.0](https://github.com/otto-nation/otto-workbench/compare/v1.45.2...v1.46.0) (2026-07-24)


### Features

* **ci-check:** improve extraction robustness and artifact fallback ([#539](https://github.com/otto-nation/otto-workbench/issues/539)) ([55f93a8](https://github.com/otto-nation/otto-workbench/commit/55f93a83792b9d6b339490d8e18e4b91673d1e77))
* **ci-check:** rebase onto main before fixing CI failures ([#526](https://github.com/otto-nation/otto-workbench/issues/526)) ([1a74710](https://github.com/otto-nation/otto-workbench/commit/1a747104550c3188de022e97a7c89e42d7fd1223))
* **rules:** apply retro proposals — rename audit, deployment ordering, error handling, CI depth ([#532](https://github.com/otto-nation/otto-workbench/issues/532)) ([0444ad4](https://github.com/otto-nation/otto-workbench/commit/0444ad4ba34940089031743acda5b83371023428))


### Bug Fixes

* **ci-check:** report in-progress runs instead of false success ([#531](https://github.com/otto-nation/otto-workbench/issues/531)) ([9da1d6a](https://github.com/otto-nation/otto-workbench/commit/9da1d6a203e79ac4c3b3f7ea67d9df51d96bd367))
* **pr-comments:** include issue link in deferred summary rows ([#534](https://github.com/otto-nation/otto-workbench/issues/534)) ([2aa10ff](https://github.com/otto-nation/otto-workbench/commit/2aa10ffd06956632a9ae45e69743a02fa807bdec))
* **pr-comments:** remove false-positive reconciliation; defer replies until --resolve ([#523](https://github.com/otto-nation/otto-workbench/issues/523)) ([a94bec5](https://github.com/otto-nation/otto-workbench/commit/a94bec5e574fc77128d07d8c450052320e4e87d4))
* **pr-comments:** remove file-level reconciliation that falsely resolves threads ([#540](https://github.com/otto-nation/otto-workbench/issues/540)) ([55993a6](https://github.com/otto-nation/otto-workbench/commit/55993a6060d3e3e42f000c41ab48a9708095799c))
* **pr:** prefer resolved PR number over --branch in delegate dispatch ([#538](https://github.com/otto-nation/otto-workbench/issues/538)) ([2d827f1](https://github.com/otto-nation/otto-workbench/commit/2d827f1fcf81d296848ec8f933104f438c69ee2a))
* **review-post:** re-verify inline positions on SHA drift instead of falling back to comment ([#527](https://github.com/otto-nation/otto-workbench/issues/527)) ([7f8479a](https://github.com/otto-nation/otto-workbench/commit/7f8479a592873c8186ee748a5d6b779f196fb75f))


### Code Refactoring

* **pr-comments:** consolidate thread model types ([#537](https://github.com/otto-nation/otto-workbench/issues/537)) ([48c4363](https://github.com/otto-nation/otto-workbench/commit/48c43632150eb743bd816870a60d2a6325f23757))

## [1.45.2](https://github.com/otto-nation/otto-workbench/compare/v1.45.1...v1.45.2) (2026-07-21)


### Bug Fixes

* **review:** strip bold-wrapped verdict action prefix before posting ([#520](https://github.com/otto-nation/otto-workbench/issues/520)) ([58cdd25](https://github.com/otto-nation/otto-workbench/commit/58cdd2556bd7223ab365fbeda996451defc883d5))

## [1.45.1](https://github.com/otto-nation/otto-workbench/compare/v1.45.0...v1.45.1) (2026-07-21)


### Bug Fixes

* **pr-comments:** post replies for already-addressed threads ([#519](https://github.com/otto-nation/otto-workbench/issues/519)) ([a934e04](https://github.com/otto-nation/otto-workbench/commit/a934e043b037192a91a3bbcdafa7a0801775292f))
* **review:** default _confirm to False when stdin is not interactive ([#516](https://github.com/otto-nation/otto-workbench/issues/516)) ([f6e1cdc](https://github.com/otto-nation/otto-workbench/commit/f6e1cdc19123760fd19d9a72377b35954453c70d))

## [1.45.0](https://github.com/otto-nation/otto-workbench/compare/v1.44.0...v1.45.0) (2026-07-21)


### Features

* **ci-failures:** auto-fix without confirmation and enrich BUILD failure context ([#501](https://github.com/otto-nation/otto-workbench/issues/501)) ([f4fc928](https://github.com/otto-nation/otto-workbench/commit/f4fc928fbe84530df0a8a82d72b33bb2e63e3ed9))
* **reviewer:** add re-review verification with thread-based resolution ([#502](https://github.com/otto-nation/otto-workbench/issues/502)) ([95d4958](https://github.com/otto-nation/otto-workbench/commit/95d495899e3a3394ae34c581ed2c4105f629b395))


### Bug Fixes

* **ai:** handle BrokenPipeError in subprocess stdin write ([#511](https://github.com/otto-nation/otto-workbench/issues/511)) ([a229135](https://github.com/otto-nation/otto-workbench/commit/a229135e81d905fadc83305be0afc32aa39c7e2a))
* **pr-context:** use fuzzy resolution for bare-repo worktree lookup ([#503](https://github.com/otto-nation/otto-workbench/issues/503)) ([0a9b57c](https://github.com/otto-nation/otto-workbench/commit/0a9b57c8180128dddd3ba3636872579d62d8580b))
* **pr-rebase:** handle modify/delete conflicts without AI ([#509](https://github.com/otto-nation/otto-workbench/issues/509)) ([be1b833](https://github.com/otto-nation/otto-workbench/commit/be1b8335b68805e4325a29a684919f9ba5ff9110))
* **pr-rebase:** resolve branch during rebase; surface AI prompt errors ([#506](https://github.com/otto-nation/otto-workbench/issues/506)) ([63b5f9d](https://github.com/otto-nation/otto-workbench/commit/63b5f9d8e6a55ab8be82cad50d10d25b939907bf))
* **pr:** remove consumed positional from extra; skip stash mid-rebase ([#505](https://github.com/otto-nation/otto-workbench/issues/505)) ([3f6ebca](https://github.com/otto-nation/otto-workbench/commit/3f6ebcaa4df2b20d46089e81dd92e508829d61e5))
* **review:** configurable diff floor; drop file contents on overflow ([#515](https://github.com/otto-nation/otto-workbench/issues/515)) ([25cf7a0](https://github.com/otto-nation/otto-workbench/commit/25cf7a0a2109dd60fb23a691f9412f22be1d8c6b))
* **review:** stop pruning merged reviews on every run ([#507](https://github.com/otto-nation/otto-workbench/issues/507)) ([d05cb4a](https://github.com/otto-nation/otto-workbench/commit/d05cb4a1219c8768822421fedac17dc94e80d281))
* **review:** strip unfenced blockquote evidence from review output ([#508](https://github.com/otto-nation/otto-workbench/issues/508)) ([eb7e201](https://github.com/otto-nation/otto-workbench/commit/eb7e201d7b867f7c94ee119981855b0221b4becd))
* **review:** strip verdict action prefix from posted review body ([#510](https://github.com/otto-nation/otto-workbench/issues/510)) ([0cbfb97](https://github.com/otto-nation/otto-workbench/commit/0cbfb97475549db4056157d68100c8924ada0b9e))
* **rules:** add --repo-dir flag guidance to self-review rule ([#497](https://github.com/otto-nation/otto-workbench/issues/497)) ([4e46c38](https://github.com/otto-nation/otto-workbench/commit/4e46c382c778e249764ac5fe8d18355bd1578633))
* **settings:** add permission for skill scripts; document $VAR expansion ([#514](https://github.com/otto-nation/otto-workbench/issues/514)) ([8f9ada7](https://github.com/otto-nation/otto-workbench/commit/8f9ada760ae0875d96f3eb80e6ada60473c489ea))
* **validate-nesting:** lower Go default max depth from 3 to 2 ([#512](https://github.com/otto-nation/otto-workbench/issues/512)) ([4db9b7d](https://github.com/otto-nation/otto-workbench/commit/4db9b7d1a40056adf071865711d3b26a8ccea789))

## [1.44.0](https://github.com/otto-nation/otto-workbench/compare/v1.43.0...v1.44.0) (2026-07-16)


### Features

* **review-post:** add summary/verdict to body and improve nit formatting ([#496](https://github.com/otto-nation/otto-workbench/issues/496)) ([d5dfb1a](https://github.com/otto-nation/otto-workbench/commit/d5dfb1afa37994ba814285b0cb0ddcd5f6c10bc7))


### Bug Fixes

* **maintenance:** run sync unconditionally ([#492](https://github.com/otto-nation/otto-workbench/issues/492)) ([ffec584](https://github.com/otto-nation/otto-workbench/commit/ffec5849d98483d48ddb2112bd4d8b5ff5ebd4e3))
* **pr-comments:** handle AI preamble text before JSON in triage output ([#494](https://github.com/otto-nation/otto-workbench/issues/494)) ([687ab02](https://github.com/otto-nation/otto-workbench/commit/687ab02de9f003c290a42fb46d5c486974a5f2fa))

## [1.43.0](https://github.com/otto-nation/otto-workbench/compare/v1.42.0...v1.43.0) (2026-07-15)


### Features

* **ci-check:** extract failed step name, add drift log markers ([#491](https://github.com/otto-nation/otto-workbench/issues/491)) ([4747fb7](https://github.com/otto-nation/otto-workbench/commit/4747fb791d80ac16f1308388c5c633eb262cdc31))
* **pr-comments:** deferred thread tracking, issue lifecycle, and thread resolution ([#488](https://github.com/otto-nation/otto-workbench/issues/488)) ([c0fc5b8](https://github.com/otto-nation/otto-workbench/commit/c0fc5b81dbd0e9b14729f2224b3c00c8c069cd50))
* **registries:** validate and render commands field ([#490](https://github.com/otto-nation/otto-workbench/issues/490)) ([4f6d5fc](https://github.com/otto-nation/otto-workbench/commit/4f6d5fc779a665ee17754f51066a3144aa89350b))
* **review:** integrate PR state and role awareness into review prompts ([#489](https://github.com/otto-nation/otto-workbench/issues/489)) ([6d0dfc2](https://github.com/otto-nation/otto-workbench/commit/6d0dfc2d5137e00c5c4d7955f30a4fc72850dfbf))


### Bug Fixes

* **pr-comments:** recover agent commit SHA when script commit fails ([#486](https://github.com/otto-nation/otto-workbench/issues/486)) ([fdf2c33](https://github.com/otto-nation/otto-workbench/commit/fdf2c3388cd0d529088bf02b0ce7538295653b9f))
* **review:** skip incremental delta when prior SHA equals HEAD ([#487](https://github.com/otto-nation/otto-workbench/issues/487)) ([517a3d5](https://github.com/otto-nation/otto-workbench/commit/517a3d591001c491e43ab570e0c2dbb8c5fceb91))
* **review:** stop printing JSON summary to stdout, suppress false incomplete warnings ([#483](https://github.com/otto-nation/otto-workbench/issues/483)) ([d9edafb](https://github.com/otto-nation/otto-workbench/commit/d9edafb06b903e2cc7d511b0c4956fe005b23017))

## [1.42.0](https://github.com/otto-nation/otto-workbench/compare/v1.41.2...v1.42.0) (2026-07-14)


### Features

* **review:** show findings, verdict, and phase warnings in summary ([#481](https://github.com/otto-nation/otto-workbench/issues/481)) ([26c68f2](https://github.com/otto-nation/otto-workbench/commit/26c68f239723527ecf545782351bae32b80a69da))


### Bug Fixes

* **pr-context:** skip update_to_remote when worktree is on a different branch ([#475](https://github.com/otto-nation/otto-workbench/issues/475)) ([5db16f5](https://github.com/otto-nation/otto-workbench/commit/5db16f583b40569b2ce9ac02554af01a5f98a467))
* **pr:** handle SIGINT to prevent traceback on Ctrl+C ([#478](https://github.com/otto-nation/otto-workbench/issues/478)) ([a87522b](https://github.com/otto-nation/otto-workbench/commit/a87522b6ce51c974c08046321f2352a4d5ede7fc))
* **review:** log issue detection attempts before prompting ([#480](https://github.com/otto-nation/otto-workbench/issues/480)) ([8ee3401](https://github.com/otto-nation/otto-workbench/commit/8ee3401a1815d98d94c97c8f922f5f9423a6223e))
* **review:** mark review as error when group agents fail ([#482](https://github.com/otto-nation/otto-workbench/issues/482)) ([c1cf672](https://github.com/otto-nation/otto-workbench/commit/c1cf672d9a0e5a3edb4827a9f19ce126383281b3))

## [1.41.2](https://github.com/otto-nation/otto-workbench/compare/v1.41.1...v1.41.2) (2026-07-13)


### Bug Fixes

* **review-threads:** commit regenerated files and surface non-inline comments ([#473](https://github.com/otto-nation/otto-workbench/issues/473)) ([0260dd7](https://github.com/otto-nation/otto-workbench/commit/0260dd75ade1ad3432b0afe3aebe59af500cc040))

## [1.41.1](https://github.com/otto-nation/otto-workbench/compare/v1.41.0...v1.41.1) (2026-07-13)


### Bug Fixes

* **comments:** surface review-level body comments in pr-comments ([#472](https://github.com/otto-nation/otto-workbench/issues/472)) ([41b471b](https://github.com/otto-nation/otto-workbench/commit/41b471bc20c500ff51cf400f9149b4ee041b6164))
* **rebase:** include base-side context for AI conflict resolution ([#471](https://github.com/otto-nation/otto-workbench/issues/471)) ([121cfd7](https://github.com/otto-nation/otto-workbench/commit/121cfd72d2d3d561b96ab264a76ebafcecd1ab1d))
* **review:** classify positional targets as PR or branch before resolving context ([#466](https://github.com/otto-nation/otto-workbench/issues/466)) ([060e2a3](https://github.com/otto-nation/otto-workbench/commit/060e2a3e2134548f14b5d50add7fb9765aedd842))


### Performance Improvements

* **tests:** use setup_file() to reduce test suite runtime by ~37s ([#469](https://github.com/otto-nation/otto-workbench/issues/469)) ([72be09d](https://github.com/otto-nation/otto-workbench/commit/72be09d9229350b09b7f4c2b3fc099d185ee03a9))

## [1.41.0](https://github.com/otto-nation/otto-workbench/compare/v1.40.0...v1.41.0) (2026-07-10)


### Features

* **review:** separate cache tokens from fresh in usage summary ([#464](https://github.com/otto-nation/otto-workbench/issues/464)) ([9d5f08e](https://github.com/otto-nation/otto-workbench/commit/9d5f08ef018f29d6796e35620e73e3d70e5e1392))
* **review:** set review status to error when synthesis agent fails ([#459](https://github.com/otto-nation/otto-workbench/issues/459)) ([15e1b49](https://github.com/otto-nation/otto-workbench/commit/15e1b491dd992bcb16417b40cfdb5d9ba806c36e))


### Bug Fixes

* **review:** inject custom agent definitions in --bare mode ([#462](https://github.com/otto-nation/otto-workbench/issues/462)) ([b0e003f](https://github.com/otto-nation/otto-workbench/commit/b0e003f79ac2fd17ecb4963752c4f7df93ab0c10))
* **review:** stop auto-injecting --self for branch positionals and add review discovery fallback ([#463](https://github.com/otto-nation/otto-workbench/issues/463)) ([1d14547](https://github.com/otto-nation/otto-workbench/commit/1d145479e5918b10a6d842b7e96813dae4fea740))

## [1.40.0](https://github.com/otto-nation/otto-workbench/compare/v1.39.0...v1.40.0) (2026-07-09)


### Features

* **pr:** fetch and reset worktree to remote before pr commands ([#456](https://github.com/otto-nation/otto-workbench/issues/456)) ([5beede8](https://github.com/otto-nation/otto-workbench/commit/5beede8b8327f7a399dfd71f335b3b5f5e505060))
* **review:** add lead scout, disprove gate, and review profiles ([#458](https://github.com/otto-nation/otto-workbench/issues/458)) ([ffbe6d2](https://github.com/otto-nation/otto-workbench/commit/ffbe6d238c5ba49bd53e03ac86685b4aa741face))


### Bug Fixes

* **pr-comments:** track seen issue-level discussion comments in state ([#453](https://github.com/otto-nation/otto-workbench/issues/453)) ([ef75eb5](https://github.com/otto-nation/otto-workbench/commit/ef75eb5403366510eb7f3f17cb0071a697ff1c6d))
* **pr:** prevent --self injection when PR target comes from global flag or context ([#457](https://github.com/otto-nation/otto-workbench/issues/457)) ([52f19c0](https://github.com/otto-nation/otto-workbench/commit/52f19c00eb9253a2cc355ce52ce91d07f40a2cf7))

## [1.39.0](https://github.com/otto-nation/otto-workbench/compare/v1.38.0...v1.39.0) (2026-07-02)


### Features

* **ai:** add --effort and --max-groups flags to claude-review ([#442](https://github.com/otto-nation/otto-workbench/issues/442)) ([313bf9a](https://github.com/otto-nation/otto-workbench/commit/313bf9a1c650b07b97ebd609c87a5b084aa4b2a6))
* **ai:** add reviewer-lite agent for group/angles/fix phases ([#447](https://github.com/otto-nation/otto-workbench/issues/447)) ([5a6bfc6](https://github.com/otto-nation/otto-workbench/commit/5a6bfc6e143f4e96b7cb3278216ca056409a6eae))
* **ai:** prefer merging review groups with shared directory prefix ([#451](https://github.com/otto-nation/otto-workbench/issues/451)) ([8f1a502](https://github.com/otto-nation/otto-workbench/commit/8f1a50297ca4335e8f65422101bc2717a1cf5602))
* **ai:** scope delta, reply threads, and PR header per group ([#443](https://github.com/otto-nation/otto-workbench/issues/443)) ([8fe5693](https://github.com/otto-nation/otto-workbench/commit/8fe56930f35e518daad587f712bad40cc4de5f1b))


### Bug Fixes

* **ai:** improve pr-rebase conflict resolution parse diagnostics ([#440](https://github.com/otto-nation/otto-workbench/issues/440)) ([61b6868](https://github.com/otto-nation/otto-workbench/commit/61b6868f25067a14cba08e19caaa9442e85ec2a8))


### Code Refactoring

* **ai:** reduce post-processing file re-reads to single read/write ([#452](https://github.com/otto-nation/otto-workbench/issues/452)) ([9d05339](https://github.com/otto-nation/otto-workbench/commit/9d05339e564eab22d788766239321542c36c254f))

## [1.38.0](https://github.com/otto-nation/otto-workbench/compare/v1.37.3...v1.38.0) (2026-06-30)


### Features

* **ai:** add ceiling convention, debt tracking, and reuse hooks ([#427](https://github.com/otto-nation/otto-workbench/issues/427)) ([555aedd](https://github.com/otto-nation/otto-workbench/commit/555aedd42160101657d810fd6b1acba1a7dc77b5))
* **ai:** add statusline, reference card, and subagent reuse injection ([#435](https://github.com/otto-nation/otto-workbench/issues/435)) ([7caf27a](https://github.com/otto-nation/otto-workbench/commit/7caf27addb072dcf6db0878febc2437c91734385))
* **ai:** ceiling convention, reuse levels, subagent propagation ([#428](https://github.com/otto-nation/otto-workbench/issues/428)) ([8c09249](https://github.com/otto-nation/otto-workbench/commit/8c092493856afd9b60bdc2030e84d0f4f2eb185e))
* **brew:** replace headroom with rtk for token compression ([#417](https://github.com/otto-nation/otto-workbench/issues/417)) ([6355781](https://github.com/otto-nation/otto-workbench/commit/63557810a133b325ac05f62f0e5614b4d7e58efc))
* **ci-check:** add --fix flag for AI-driven CI failure fixes ([#414](https://github.com/otto-nation/otto-workbench/issues/414)) ([a713c82](https://github.com/otto-nation/otto-workbench/commit/a713c82ea62c2bd1de1e00232e3559560376b064))


### Bug Fixes

* **ai:** auto-commit regenerated files when pr rebase push fails ([#433](https://github.com/otto-nation/otto-workbench/issues/433)) ([35ac22e](https://github.com/otto-nation/otto-workbench/commit/35ac22ea1dd13c773d35907c7a5847c9fa873eb1))
* **ai:** improve review-threads error handling for commit/push failures ([#423](https://github.com/otto-nation/otto-workbench/issues/423)) ([0d93f3f](https://github.com/otto-nation/otto-workbench/commit/0d93f3f6e33f51ed12216866b9c7cd6d3257c293))
* **ai:** prevent pr-rebase from aborting when next commit has conflicts ([#432](https://github.com/otto-nation/otto-workbench/issues/432)) ([a510a4e](https://github.com/otto-nation/otto-workbench/commit/a510a4ee642e6f9f11caee0445e6e57a26e6d6fc))
* **ai:** skip non-failure jobs in ci-check ([#429](https://github.com/otto-nation/otto-workbench/issues/429)) ([a3ba315](https://github.com/otto-nation/otto-workbench/commit/a3ba31512caa4d03e931df7996ced9d01932e15f))
* **ai:** track source_run_id per failure in ci-check multi-run merging ([#434](https://github.com/otto-nation/otto-workbench/issues/434)) ([7e3435b](https://github.com/otto-nation/otto-workbench/commit/7e3435b2830eb6734e5f8ca94f08d602d5884cd1))
* **rules:** add branch analysis rule; fix two-dot diff bug ([#418](https://github.com/otto-nation/otto-workbench/issues/418)) ([c258e9c](https://github.com/otto-nation/otto-workbench/commit/c258e9c6e55b016a11d61da9968897a0e6c7fcde))
* **state:** detect sub-tool drift; fix AI sync dispatch ([#422](https://github.com/otto-nation/otto-workbench/issues/422)) ([dc3c6d8](https://github.com/otto-nation/otto-workbench/commit/dc3c6d820c834dff96a19b593f46874464fa4846))


### Code Refactoring

* **ai:** rename context skill and file to architecture ([#420](https://github.com/otto-nation/otto-workbench/issues/420)) ([1908959](https://github.com/otto-nation/otto-workbench/commit/190895900a6618f87bad8582d3a44b9883b71084))
* **ai:** restructure rules with decision ladders; remove system-prompt overlap ([#425](https://github.com/otto-nation/otto-workbench/issues/425)) ([3c0756e](https://github.com/otto-nation/otto-workbench/commit/3c0756efed3208f7a1232479d86a305fb3f8d805))

## [1.37.3](https://github.com/otto-nation/otto-workbench/compare/v1.37.2...v1.37.3) (2026-06-29)


### Bug Fixes

* **pr-rebase:** auto-stash dirty tree; stage all tidy changes; abort on continue failure ([#408](https://github.com/otto-nation/otto-workbench/issues/408)) ([15572c6](https://github.com/otto-nation/otto-workbench/commit/15572c6912103d7dccd69d53a14e25bad0b1ba4c))
* self-review findings ([#412](https://github.com/otto-nation/otto-workbench/issues/412)) ([0569472](https://github.com/otto-nation/otto-workbench/commit/0569472cccb6fa3207ff4ea2bd9651844b54c0fe))


### Code Refactoring

* redirect tool events to stderr; misc cleanups ([#411](https://github.com/otto-nation/otto-workbench/issues/411)) ([55e85bd](https://github.com/otto-nation/otto-workbench/commit/55e85bd058a01a4b36ee68911f20d783e67e7421))
* **retro:** extract helpers; scope cleanup to consumed reviews ([#413](https://github.com/otto-nation/otto-workbench/issues/413)) ([57857b9](https://github.com/otto-nation/otto-workbench/commit/57857b9e6ed1c5780efc5322686709b086b10cc1))

## [1.37.2](https://github.com/otto-nation/otto-workbench/compare/v1.37.1...v1.37.2) (2026-06-29)


### Code Refactoring

* **pr-rebase:** replace fragmented resume logic with _drive_to_completion loop ([#405](https://github.com/otto-nation/otto-workbench/issues/405)) ([e0d0046](https://github.com/otto-nation/otto-workbench/commit/e0d0046c3e01a278b444841d1dd521d05513bf4c))

## [1.37.1](https://github.com/otto-nation/otto-workbench/compare/v1.37.0...v1.37.1) (2026-06-27)


### Bug Fixes

* **pr-rebase:** ignore untracked files in preflight dirty check ([#401](https://github.com/otto-nation/otto-workbench/issues/401)) ([45e529a](https://github.com/otto-nation/otto-workbench/commit/45e529a0c1863f4d3f8a982f70089d41d2b82be5))

## [1.37.0](https://github.com/otto-nation/otto-workbench/compare/v1.36.0...v1.37.0) (2026-06-26)


### Features

* **ci-check:** structural log extraction; headline surfacing in dashboard ([#398](https://github.com/otto-nation/otto-workbench/issues/398)) ([55fb271](https://github.com/otto-nation/otto-workbench/commit/55fb2718e2c166d50faced6023d312e099e954f6))

## [1.36.0](https://github.com/otto-nation/otto-workbench/compare/v1.35.1...v1.36.0) (2026-06-25)


### Features

* **ai:** Pi backend follow-ups — skills, extensions, steer, thinking, providers ([#390](https://github.com/otto-nation/otto-workbench/issues/390)) ([96b8dd5](https://github.com/otto-nation/otto-workbench/commit/96b8dd5b89cec09419de299d873c1c695ad069df))


### Bug Fixes

* **claude-review:** deterministic fix-pass summary via Finding diffing ([#396](https://github.com/otto-nation/otto-workbench/issues/396)) ([818a7ff](https://github.com/otto-nation/otto-workbench/commit/818a7ff11157cfb5187609295f08f627adcf7773))
* **git:** sync gitignore.global entries into ~/.config/git/ignore ([#388](https://github.com/otto-nation/otto-workbench/issues/388)) ([83648fb](https://github.com/otto-nation/otto-workbench/commit/83648fb82202bc28282b9cb460b7ed15b835434b))
* **review-threads:** strip markdown fences from AI triage JSON output ([#391](https://github.com/otto-nation/otto-workbench/issues/391)) ([80ccf14](https://github.com/otto-nation/otto-workbench/commit/80ccf14a6a17d51782dd1ab9b5148401c761c431))
* **validate-nesting:** detect extensionless python scripts via shebang ([#389](https://github.com/otto-nation/otto-workbench/issues/389)) ([77e3a35](https://github.com/otto-nation/otto-workbench/commit/77e3a35410690c11cd90b372c1bdaeab876ad6df))


### Code Refactoring

* **ai:** centralize stderr output in log module ([#397](https://github.com/otto-nation/otto-workbench/issues/397)) ([5bcf726](https://github.com/otto-nation/otto-workbench/commit/5bcf72674a9f4dcdd26b18cee01b30b3fdcd3929))
* **ai:** extract AI backend abstraction for multi-backend support ([#383](https://github.com/otto-nation/otto-workbench/issues/383)) ([fa333e5](https://github.com/otto-nation/otto-workbench/commit/fa333e57411fdd68d1a43cd7bb21efe1273c0b95))

## [1.35.1](https://github.com/otto-nation/otto-workbench/compare/v1.35.0...v1.35.1) (2026-06-25)


### Bug Fixes

* **ai:** remove redundant WORKBENCH_DIR from migration ([#380](https://github.com/otto-nation/otto-workbench/issues/380)) ([ebce72a](https://github.com/otto-nation/otto-workbench/commit/ebce72a40364a87c22d4e5e7a0364244d65bc093))

## [1.35.0](https://github.com/otto-nation/otto-workbench/compare/v1.34.0...v1.35.0) (2026-06-25)


### Features

* **maintenance:** add systemd user timer support for Linux ([#376](https://github.com/otto-nation/otto-workbench/issues/376)) ([969831c](https://github.com/otto-nation/otto-workbench/commit/969831c0a862d8c7897b6f8003a2d6d303f09c56))

## [1.34.0](https://github.com/otto-nation/otto-workbench/compare/v1.33.1...v1.34.0) (2026-06-25)


### Features

* **trail:** add structured JSONL logging framework across AI scripts ([#375](https://github.com/otto-nation/otto-workbench/issues/375)) ([5d95f8d](https://github.com/otto-nation/otto-workbench/commit/5d95f8d8ebaae580f249edf9f273afa9985b3c60))


### Bug Fixes

* **claude-review:** evidence verification drops real findings; fix counting broken ([#372](https://github.com/otto-nation/otto-workbench/issues/372)) ([b3341d6](https://github.com/otto-nation/otto-workbench/commit/b3341d6a0250be4a612a9c2b616797b74f72479a))
* **hooks:** reduce false positives in brace expansion and branch guard ([#369](https://github.com/otto-nation/otto-workbench/issues/369)) ([cc0f4a6](https://github.com/otto-nation/otto-workbench/commit/cc0f4a6ebe7385a00dfa73e5a0eb2341d584e7e4))
* **pr-rebase:** resolve branch to worktree; default to --fix ([#374](https://github.com/otto-nation/otto-workbench/issues/374)) ([2e71b71](https://github.com/otto-nation/otto-workbench/commit/2e71b710adc86115b71001549ad0c7d0e71f58e4))


### Code Refactoring

* **ai:** migrate GitHub REST reads to GraphQL; share PRData ([#368](https://github.com/otto-nation/otto-workbench/issues/368)) ([349c822](https://github.com/otto-nation/otto-workbench/commit/349c82289bfbc4c8d40ff00048118de6c6e8c3de))

## [1.33.1](https://github.com/otto-nation/otto-workbench/compare/v1.33.0...v1.33.1) (2026-06-24)


### Bug Fixes

* **ci-check:** treat skipped/cancelled runs as non-failures ([#365](https://github.com/otto-nation/otto-workbench/issues/365)) ([a827d11](https://github.com/otto-nation/otto-workbench/commit/a827d11ede7dea546fedf0f61a1b1a3df3daa6bb))
* **pr:** handle bare repos in pr_context.resolve() ([#364](https://github.com/otto-nation/otto-workbench/issues/364)) ([c315046](https://github.com/otto-nation/otto-workbench/commit/c3150468c25dfd91420771a2731569ef539e70b9))

## [1.33.0](https://github.com/otto-nation/otto-workbench/compare/v1.32.7...v1.33.0) (2026-06-24)


### Features

* add Linux server support for install and Docker sync ([#354](https://github.com/otto-nation/otto-workbench/issues/354)) ([9b6486e](https://github.com/otto-nation/otto-workbench/commit/9b6486eababe8e044ce43f87b277d7a549a5008b))
* **ai:** add Pi coding agent config component ([#353](https://github.com/otto-nation/otto-workbench/issues/353)) ([2e1eb7c](https://github.com/otto-nation/otto-workbench/commit/2e1eb7c0931e57fb2382461d448c6f1aebcd0d08))
* **pr-rebase:** add AI-assisted conflict resolution via claude -p ([#355](https://github.com/otto-nation/otto-workbench/issues/355)) ([f1028b7](https://github.com/otto-nation/otto-workbench/commit/f1028b73835506178d4eb8ef5471b66a171074fd))


### Bug Fixes

* **review:** preserve non-fallback worktrees after review ([#356](https://github.com/otto-nation/otto-workbench/issues/356)) ([6e66d01](https://github.com/otto-nation/otto-workbench/commit/6e66d01bcbedf6f41b596c6a88645a271fb2a18a))

## [1.32.7](https://github.com/otto-nation/otto-workbench/compare/v1.32.6...v1.32.7) (2026-06-23)


### Code Refactoring

* **pr:** eliminate double-dispatch; make pr the sole CLI entry point ([#351](https://github.com/otto-nation/otto-workbench/issues/351)) ([69ca53a](https://github.com/otto-nation/otto-workbench/commit/69ca53ab760197e1aa77c47c5c241af4c65b24ea))
* rename autoupdate agent to maintenance; fix gh auth ([#348](https://github.com/otto-nation/otto-workbench/issues/348)) ([27d56a7](https://github.com/otto-nation/otto-workbench/commit/27d56a7d5b989ae77b491f297250f2efb750ef44))

## [1.32.6](https://github.com/otto-nation/otto-workbench/compare/v1.32.5...v1.32.6) (2026-06-23)


### Bug Fixes

* **ci-check:** deduplicate re-runs per workflow ([#347](https://github.com/otto-nation/otto-workbench/issues/347)) ([9368e6a](https://github.com/otto-nation/otto-workbench/commit/9368e6a791c3597a154b1e09aa8495adaae6fd51))


### Code Refactoring

* **claude-review:** eliminate duplicate resolution; use pr_context.resolve() everywhere ([#345](https://github.com/otto-nation/otto-workbench/issues/345)) ([1146332](https://github.com/otto-nation/otto-workbench/commit/1146332f84316b4947a2e1d7300796c3f55b432c))

## [1.32.5](https://github.com/otto-nation/otto-workbench/compare/v1.32.4...v1.32.5) (2026-06-23)


### Bug Fixes

* **pr:** forward only the user's original --pr or --branch flag ([#340](https://github.com/otto-nation/otto-workbench/issues/340)) ([e38529a](https://github.com/otto-nation/otto-workbench/commit/e38529a7ab17d6f7e1df2924669bc37eeb001f7b))

## [1.32.4](https://github.com/otto-nation/otto-workbench/compare/v1.32.3...v1.32.4) (2026-06-23)


### Bug Fixes

* **cli:** enforce --repo and --pr/--branch flag conventions ([#339](https://github.com/otto-nation/otto-workbench/issues/339)) ([9d4bc89](https://github.com/otto-nation/otto-workbench/commit/9d4bc89ea43db26291fc9e2876fd392ed3d25a21))
* **release:** rename Homebrew formula from claude-review to otto-ai-tools ([#333](https://github.com/otto-nation/otto-workbench/issues/333)) ([15bd23f](https://github.com/otto-nation/otto-workbench/commit/15bd23f26a3ecbed91feabe40191cdd5f42928cd))
* **review-threads:** add --branch flag with resolve-branch support ([#335](https://github.com/otto-nation/otto-workbench/issues/335)) ([2a4b680](https://github.com/otto-nation/otto-workbench/commit/2a4b6806afb286837a7d542a676b11df2862bda6))


### Code Refactoring

* **claude-review:** convert from bash to Python ([#338](https://github.com/otto-nation/otto-workbench/issues/338)) ([36d3926](https://github.com/otto-nation/otto-workbench/commit/36d392659889b3a44a5d1ca4601bc32193ecc662))

## [1.32.3](https://github.com/otto-nation/otto-workbench/compare/v1.32.2...v1.32.3) (2026-06-22)


### Bug Fixes

* **pr:** parse global flags regardless of position after subcommand ([#330](https://github.com/otto-nation/otto-workbench/issues/330)) ([50c5198](https://github.com/otto-nation/otto-workbench/commit/50c51989ca8627d77f2dccf28a5e2497015bf67d))

## [1.32.2](https://github.com/otto-nation/otto-workbench/compare/v1.32.1...v1.32.2) (2026-06-22)


### Bug Fixes

* **pr:** pass --help through to delegated scripts ([#325](https://github.com/otto-nation/otto-workbench/issues/325)) ([7be1293](https://github.com/otto-nation/otto-workbench/commit/7be12936d546b1341adf193f14b0140dcebd0daf))
* **pr:** skip context resolution for help passthrough ([#328](https://github.com/otto-nation/otto-workbench/issues/328)) ([fc9a629](https://github.com/otto-nation/otto-workbench/commit/fc9a629def94e60e99972ecb2a5fcadb82188f4f))
* **review:** count fix-pass results from checkboxes instead of magic comment ([#329](https://github.com/otto-nation/otto-workbench/issues/329)) ([f8477c4](https://github.com/otto-nation/otto-workbench/commit/f8477c4a06831783ecea25d49eed06fe4b65ebb5))

## [1.32.1](https://github.com/otto-nation/otto-workbench/compare/v1.32.0...v1.32.1) (2026-06-22)


### Code Refactoring

* **pr:** migrate to script-owned state; improve CLI output ([#322](https://github.com/otto-nation/otto-workbench/issues/322)) ([a169747](https://github.com/otto-nation/otto-workbench/commit/a16974741e0e8e3abcdecee1de7a09682c3ffd37))

## [1.32.0](https://github.com/otto-nation/otto-workbench/compare/v1.31.0...v1.32.0) (2026-06-22)


### Features

* **pr:** add rebase subcommand with AI-assisted conflict resolution ([#313](https://github.com/otto-nation/otto-workbench/issues/313)) ([368acb1](https://github.com/otto-nation/otto-workbench/commit/368acb1697483f275ac31235270c459289ace886))


### Bug Fixes

* add PreToolUse hook to block command substitution in Bash tool ([#319](https://github.com/otto-nation/otto-workbench/issues/319)) ([743915d](https://github.com/otto-nation/otto-workbench/commit/743915d3d254f5e2495dc01e4b0d961100067cd6))
* **ci:** improve failure diagnosis with per-job log extraction ([#320](https://github.com/otto-nation/otto-workbench/issues/320)) ([2390f1a](https://github.com/otto-nation/otto-workbench/commit/2390f1a530a867fcff5aa49a07fdacb7ac9b165d))


### Code Refactoring

* move Bash tool permission patterns from git-operations to bash-tool ([#321](https://github.com/otto-nation/otto-workbench/issues/321)) ([787c895](https://github.com/otto-nation/otto-workbench/commit/787c89542b9c7a0d2901fde4569b8159081dc821))

## [1.31.0](https://github.com/otto-nation/otto-workbench/compare/v1.30.1...v1.31.0) (2026-06-22)


### Features

* **ai:** add headroom token compression as AI sub-tool ([#307](https://github.com/otto-nation/otto-workbench/issues/307)) ([c282a31](https://github.com/otto-nation/otto-workbench/commit/c282a317d03a1ab1393d0f8d18ab05c7dc738fdd))
* **claude-review:** wire reply threads into re-review prompts ([#309](https://github.com/otto-nation/otto-workbench/issues/309)) ([9d20ea8](https://github.com/otto-nation/otto-workbench/commit/9d20ea893908c98e46d244471d7dc799900537c4))


### Bug Fixes

* add .superpowers to gitignore ([#315](https://github.com/otto-nation/otto-workbench/issues/315)) ([e4d2646](https://github.com/otto-nation/otto-workbench/commit/e4d2646c6327b9ded399d98823df71d26e505d15))
* discover all bin scripts dynamically in tarball build ([#312](https://github.com/otto-nation/otto-workbench/issues/312)) ([3f379f6](https://github.com/otto-nation/otto-workbench/commit/3f379f68d5db22cebe18b034b1a07edf1ae40bcf))


### Code Refactoring

* rename claude-review tarball to otto-ai-tools ([#314](https://github.com/otto-nation/otto-workbench/issues/314)) ([c4ed937](https://github.com/otto-nation/otto-workbench/commit/c4ed937648add4e4f4b418b4aaae70d77f637c4b))

## [1.30.1](https://github.com/otto-nation/otto-workbench/compare/v1.30.0...v1.30.1) (2026-06-22)


### Bug Fixes

* **release:** auto-resolve manifest conflicts when updating release PRs ([#304](https://github.com/otto-nation/otto-workbench/issues/304)) ([47cd942](https://github.com/otto-nation/otto-workbench/commit/47cd942a55ac28044ad493403338736245ba09f1))
* **tests:** remove snapshot-and-compare safety check from test helper ([#302](https://github.com/otto-nation/otto-workbench/issues/302)) ([1fcf655](https://github.com/otto-nation/otto-workbench/commit/1fcf6558ea6c2f58655c8f4d2c70901dd7039ca4))

## [1.30.0](https://github.com/otto-nation/otto-workbench/compare/v1.29.0...v1.30.0) (2026-06-22)


### Features

* **pr:** passthrough architecture; resolve-branch; triage and repair subcommands ([#299](https://github.com/otto-nation/otto-workbench/issues/299)) ([e956361](https://github.com/otto-nation/otto-workbench/commit/e9563619f6eace7b4031560fe77abf5d6e1dc06f))

## [1.29.0](https://github.com/otto-nation/otto-workbench/compare/v1.28.0...v1.29.0) (2026-06-21)


### Features

* add unified pr CLI with state framework ([#298](https://github.com/otto-nation/otto-workbench/issues/298)) ([8e90905](https://github.com/otto-nation/otto-workbench/commit/8e90905f48f6a2c523cc7eeb5edea3a4ad6022c0))


### Bug Fixes

* **release:** update remaining release PRs after a release merges ([#293](https://github.com/otto-nation/otto-workbench/issues/293)) ([43a9b77](https://github.com/otto-nation/otto-workbench/commit/43a9b775479868d5cf179005a273185f480f8e77))


### Performance Improvements

* **tests:** cache expensive setup work in setup_file ([#295](https://github.com/otto-nation/otto-workbench/issues/295)) ([1d07ec8](https://github.com/otto-nation/otto-workbench/commit/1d07ec8ba5035c784581a2a5e93698597777c75c))


### Code Refactoring

* **registries:** rename allow→permission, context→visibility; enforce conditional fields ([#296](https://github.com/otto-nation/otto-workbench/issues/296)) ([4718b3d](https://github.com/otto-nation/otto-workbench/commit/4718b3d29005429229ed0c85770a123c2bab9a4d))

## [1.28.0](https://github.com/otto-nation/otto-workbench/compare/v1.27.0...v1.28.0) (2026-06-20)


### Features

* add review-thread-triage script for non-interactive PR thread classification ([#291](https://github.com/otto-nation/otto-workbench/issues/291)) ([073c0e5](https://github.com/otto-nation/otto-workbench/commit/073c0e5579ec3f6bc7f1fa6a0a182b91fb686def))
* **ci-check:** add --branch flag; use resolve-branch in skills ([#285](https://github.com/otto-nation/otto-workbench/issues/285)) ([10e3705](https://github.com/otto-nation/otto-workbench/commit/10e37056480bdb2bbbe770895542d69f1e742bd1))
* **ci-failures:** add CI failure analysis skill and ci-check CLI ([#280](https://github.com/otto-nation/otto-workbench/issues/280)) ([365d021](https://github.com/otto-nation/otto-workbench/commit/365d021bdf5ef0d42c25dc8a8f2b207614c06ddc))
* **hooks:** block brace expansion via PreToolUse hook ([#281](https://github.com/otto-nation/otto-workbench/issues/281)) ([3230133](https://github.com/otto-nation/otto-workbench/commit/3230133e4b94d1693a9255933e6c731ad5402665))
* **skills,permissions:** add Arguments sections; auto-sync permissions from registries ([#282](https://github.com/otto-nation/otto-workbench/issues/282)) ([51061d5](https://github.com/otto-nation/otto-workbench/commit/51061d5b003d357d623c9be02d07d59e15280a70))


### Bug Fixes

* allow bin/local/ scripts without permission prompts ([#277](https://github.com/otto-nation/otto-workbench/issues/277)) ([9640fec](https://github.com/otto-nation/otto-workbench/commit/9640fec7e706fe22335590ee4969df8d95ffc1f4))
* **claude-review:** scale max_turns when density filter omits files ([#289](https://github.com/otto-nation/otto-workbench/issues/289)) ([263d79b](https://github.com/otto-nation/otto-workbench/commit/263d79be275a8c1041b73545d676663063de4ad5))
* **pr-comments:** use resolve-branch for branch name arguments ([#290](https://github.com/otto-nation/otto-workbench/issues/290)) ([68f79db](https://github.com/otto-nation/otto-workbench/commit/68f79dba89d2978fbed57118bcba92868d6b866c))
* **release:** add backfill recovery; separate PRs per component ([#286](https://github.com/otto-nation/otto-workbench/issues/286)) ([d5cea29](https://github.com/otto-nation/otto-workbench/commit/d5cea29f85529afea322e22d39f678e9ef212eac))
* **sdd:** route all SDD artifacts to ignore/sdd/ instead of .git/ ([#279](https://github.com/otto-nation/otto-workbench/issues/279)) ([c460e68](https://github.com/otto-nation/otto-workbench/commit/c460e688132bbf9428df839c18afabab17414133))
* **tests:** isolate safety checks from concurrent worktrees ([#275](https://github.com/otto-nation/otto-workbench/issues/275)) ([2894e8d](https://github.com/otto-nation/otto-workbench/commit/2894e8da43c685e7c3c8cc5038f8c8e0acd7a7ad))
* **wt-cleanup:** add open-PR guard; fix integrated detection ([#276](https://github.com/otto-nation/otto-workbench/issues/276)) ([d7d7d14](https://github.com/otto-nation/otto-workbench/commit/d7d7d14ba63f0ad8f53e5acaf7e574a39dd765b6))


### Code Refactoring

* **registries:** define tool entry interface; require allow and context ([#292](https://github.com/otto-nation/otto-workbench/issues/292)) ([57f17f6](https://github.com/otto-nation/otto-workbench/commit/57f17f6e1f29854d318ccfd083197f4e42caa04f))

## [1.27.0](https://github.com/otto-nation/otto-workbench/compare/v1.26.0...v1.27.0) (2026-06-17)


### Features

* **wt-cleanup:** surface merged worktrees with uncommitted changes ([#272](https://github.com/otto-nation/otto-workbench/issues/272)) ([815fa3e](https://github.com/otto-nation/otto-workbench/commit/815fa3efffa7d035be0f8a7b9869d92819c1fb5a))

## [1.26.0](https://github.com/otto-nation/otto-workbench/compare/v1.25.0...v1.26.0) (2026-06-17)


### Features

* **self-review-fix:** auto-commit applied fixes ([#270](https://github.com/otto-nation/otto-workbench/issues/270)) ([1399213](https://github.com/otto-nation/otto-workbench/commit/1399213ee8e306ab89edfc5503ccbc105ebf7383))

## [1.25.0](https://github.com/otto-nation/otto-workbench/compare/v1.24.0...v1.25.0) (2026-06-17)


### Features

* add resolve-branch script for fuzzy branch resolution ([#263](https://github.com/otto-nation/otto-workbench/issues/263)) ([afd7e11](https://github.com/otto-nation/otto-workbench/commit/afd7e116c45375da7ea6016fd21d6c37474981e4))
* **review:** severity registry with posting routing ([#267](https://github.com/otto-nation/otto-workbench/issues/267)) ([de11526](https://github.com/otto-nation/otto-workbench/commit/de11526285dc561cfa1b4c7b7972fd1559795bf3))

## [1.24.0](https://github.com/otto-nation/otto-workbench/compare/v1.23.1...v1.24.0) (2026-06-16)


### Features

* **nesting:** add Go support; refactor into pluggable checker framework ([#260](https://github.com/otto-nation/otto-workbench/issues/260)) ([d7a9903](https://github.com/otto-nation/otto-workbench/commit/d7a9903f8e465bb078fc14bff2bee1acc0485637))
* **skills:** add trigger/skip frontmatter fields to SKILL.md validation and docs ([#258](https://github.com/otto-nation/otto-workbench/issues/258)) ([c81cc89](https://github.com/otto-nation/otto-workbench/commit/c81cc89ef7a56ac19371701584878f27eda24302))


### Bug Fixes

* **claude-review:** cleanup flags, self-review fixes; speed up tests ([#255](https://github.com/otto-nation/otto-workbench/issues/255)) ([48ea5f5](https://github.com/otto-nation/otto-workbench/commit/48ea5f5d57318975a19d398381581315c27c558c))
* **pr-comments:** add TRIGGER/SKIP criteria to skill description ([#257](https://github.com/otto-nation/otto-workbench/issues/257)) ([98875dd](https://github.com/otto-nation/otto-workbench/commit/98875dd6c7bfc22f697d245881bd8b3959eea413))


### Code Refactoring

* globalize validate-nesting; standardize lib/ui.sh sourcing ([#259](https://github.com/otto-nation/otto-workbench/issues/259)) ([e8ce861](https://github.com/otto-nation/otto-workbench/commit/e8ce861f7bac45c6a156928f6296b4ed18124495))
* replace fragile ../ paths; centralize constants ([#254](https://github.com/otto-nation/otto-workbench/issues/254)) ([285d750](https://github.com/otto-nation/otto-workbench/commit/285d750bf8a02d26e5e17388960d85000c0fdde5))

## [1.23.1](https://github.com/otto-nation/otto-workbench/compare/v1.23.0...v1.23.1) (2026-06-16)


### Bug Fixes

* **ci:** dynamically include all review scripts and Python libs in tarball ([#249](https://github.com/otto-nation/otto-workbench/issues/249)) ([f47388c](https://github.com/otto-nation/otto-workbench/commit/f47388cd8f9080cf8d0936110bce973ea0c2bc9b))
* **claude-review:** handle corrupt prompt-stats.json; speed up tests ([#248](https://github.com/otto-nation/otto-workbench/issues/248)) ([7606d85](https://github.com/otto-nation/otto-workbench/commit/7606d8504c6d16e27099c034b61e382aea1aba25))

## [1.23.0](https://github.com/otto-nation/otto-workbench/compare/v1.22.2...v1.23.0) (2026-06-16)


### Features

* **claude-review:** add rebuild subcommand ([#244](https://github.com/otto-nation/otto-workbench/issues/244)) ([657fe42](https://github.com/otto-nation/otto-workbench/commit/657fe421262dac20dc8d8f68e41c865d59adadf4))


### Bug Fixes

* **claude-review:** handle corrupt prompt-stats.json from concurrent writes ([#247](https://github.com/otto-nation/otto-workbench/issues/247)) ([a378db9](https://github.com/otto-nation/otto-workbench/commit/a378db9050b1b5380561c07f23fd908a525daa95))
* **claude-review:** reduce prompt bloat with density-based file skipping ([#245](https://github.com/otto-nation/otto-workbench/issues/245)) ([54846bd](https://github.com/otto-nation/otto-workbench/commit/54846bd4ec0098adc5e256636741cce99d051524))

## [1.22.2](https://github.com/otto-nation/otto-workbench/compare/v1.22.1...v1.22.2) (2026-06-15)


### Bug Fixes

* **skills:** handle bare repos and permission prompts in self-review-fix ([#242](https://github.com/otto-nation/otto-workbench/issues/242)) ([15ef7bc](https://github.com/otto-nation/otto-workbench/commit/15ef7bc1b605f86438ab95c862a8fd476b5276cf))

## [1.22.1](https://github.com/otto-nation/otto-workbench/compare/v1.22.0...v1.22.1) (2026-06-15)


### Bug Fixes

* **review-post:** handle large PRs, minimized reviews, write errors ([#240](https://github.com/otto-nation/otto-workbench/issues/240)) ([9804ec1](https://github.com/otto-nation/otto-workbench/commit/9804ec16b162082366cda6f734e6bc5b0eea843a))

## [1.22.0](https://github.com/otto-nation/otto-workbench/compare/v1.21.0...v1.22.0) (2026-06-15)


### Features

* **review:** add head_sha, head_ref, base_ref, review_type to JSON summary ([#235](https://github.com/otto-nation/otto-workbench/issues/235)) ([7643455](https://github.com/otto-nation/otto-workbench/commit/7643455dd22c7b3b89c81eb152fe2a665dd794d9))


### Bug Fixes

* avoid bash parameter substitution in skill code blocks ([#237](https://github.com/otto-nation/otto-workbench/issues/237)) ([72e8d96](https://github.com/otto-nation/otto-workbench/commit/72e8d9604669f686ef93f88d6b1487a622e5b9b2))

## [1.21.0](https://github.com/otto-nation/otto-workbench/compare/v1.20.0...v1.21.0) (2026-06-15)


### Features

* **review:** add code-review angles, auto-fix, and retro integration ([#230](https://github.com/otto-nation/otto-workbench/issues/230)) ([677344b](https://github.com/otto-nation/otto-workbench/commit/677344b16c40dce99caeee0a5f33ab7679e9c16c))


### Bug Fixes

* **pr-comments:** add --repo-dir flag; improve skill discoverability ([#228](https://github.com/otto-nation/otto-workbench/issues/228)) ([e16530d](https://github.com/otto-nation/otto-workbench/commit/e16530da29fd84173814722bc6ada1075efca780))
* **review:** add missing sys import in review_pipeline ([#234](https://github.com/otto-nation/otto-workbench/issues/234)) ([dc879d5](https://github.com/otto-nation/otto-workbench/commit/dc879d5eafd3ab64b5f1d42b0af58747278ee8d5))


### Code Refactoring

* **auto-tasks:** run dream/promote/retro as headless sessions ([#233](https://github.com/otto-nation/otto-workbench/issues/233)) ([f889f3d](https://github.com/otto-nation/otto-workbench/commit/f889f3d4a8318b38480e6839e36598f9e6f159be))
* **review:** absorb pr-comments-status into claude-review threads ([#232](https://github.com/otto-nation/otto-workbench/issues/232)) ([f23248d](https://github.com/otto-nation/otto-workbench/commit/f23248d756c9356033d8d23efaff416b124894ba))

## [1.20.0](https://github.com/otto-nation/otto-workbench/compare/v1.19.0...v1.20.0) (2026-06-15)


### Features

* **pr-comments:** add thread lifecycle tracking for multi-round reviews ([#226](https://github.com/otto-nation/otto-workbench/issues/226)) ([6b49dc6](https://github.com/otto-nation/otto-workbench/commit/6b49dc6fb2beb0abfd02fd189ba385da481aa17c))

## [1.19.0](https://github.com/otto-nation/otto-workbench/compare/v1.18.2...v1.19.0) (2026-06-12)


### Features

* **retro:** add PR review feedback loop for rules improvement ([#224](https://github.com/otto-nation/otto-workbench/issues/224)) ([40ecb40](https://github.com/otto-nation/otto-workbench/commit/40ecb405e1903eea08b9fd2ad6d59f6215218924))


### Bug Fixes

* **dream,promote:** skip projects without memory/ in trigger checks ([#223](https://github.com/otto-nation/otto-workbench/issues/223)) ([cb45c51](https://github.com/otto-nation/otto-workbench/commit/cb45c51f0b18316e579b74cfa0ea971e2de02b6e))

## [1.18.2](https://github.com/otto-nation/otto-workbench/compare/v1.18.1...v1.18.2) (2026-06-12)


### Bug Fixes

* **review-post:** dedup, orphan cleanup; retry failed groups ([#219](https://github.com/otto-nation/otto-workbench/issues/219)) ([7fc0977](https://github.com/otto-nation/otto-workbench/commit/7fc0977c9a33af4e09e84660606a168115a7ab72))

## [1.18.1](https://github.com/otto-nation/otto-workbench/compare/v1.18.0...v1.18.1) (2026-06-11)


### Bug Fixes

* **claude-review:** fix runtime bugs; add comprehensive test coverage ([#216](https://github.com/otto-nation/otto-workbench/issues/216)) ([080205e](https://github.com/otto-nation/otto-workbench/commit/080205e456540933a4fc359ffbf669a79956b5ee))

## [1.18.0](https://github.com/otto-nation/otto-workbench/compare/v1.17.2...v1.18.0) (2026-06-11)


### Features

* **claude-review:** incremental reviews; modular extraction ([#209](https://github.com/otto-nation/otto-workbench/issues/209)) ([2499a83](https://github.com/otto-nation/otto-workbench/commit/2499a8337e06b5ff71c27fa97b3b3a6699a5866c))
* **git:** add worktrunk pre-switch hook to fetch default branch ([#211](https://github.com/otto-nation/otto-workbench/issues/211)) ([825699a](https://github.com/otto-nation/otto-workbench/commit/825699a450c79b46fbb37c9026622b819423e9c4))


### Bug Fixes

* **dream:** per-project cooldowns; add lint-sweep and --draft flag ([#210](https://github.com/otto-nation/otto-workbench/issues/210)) ([d246939](https://github.com/otto-nation/otto-workbench/commit/d246939199ae9641ca8db93fa2503b3676c9be0e))


### Code Refactoring

* **claude-review:** extract review-post into library modules ([#214](https://github.com/otto-nation/otto-workbench/issues/214)) ([719d9ee](https://github.com/otto-nation/otto-workbench/commit/719d9eec252c6f0553fad281e73caef645c59fe0))

## [1.17.2](https://github.com/otto-nation/otto-workbench/compare/v1.17.1...v1.17.2) (2026-06-10)


### Bug Fixes

* **claude-review:** add turn budget and efficiency constraints to reviewer ([#205](https://github.com/otto-nation/otto-workbench/issues/205)) ([acbc469](https://github.com/otto-nation/otto-workbench/commit/acbc469115e3b054a9b6e1fd95931580f4640f75))
* **claude-review:** tolerate h3/hyphenated severity headers; add severity calibration ([#208](https://github.com/otto-nation/otto-workbench/issues/208)) ([52b93f1](https://github.com/otto-nation/otto-workbench/commit/52b93f156906f8ea38215e075c0ccfa75daca572))

## [1.17.1](https://github.com/otto-nation/otto-workbench/compare/v1.17.0...v1.17.1) (2026-06-09)


### Bug Fixes

* **ci:** merge claude-config packaging into workbench job ([#201](https://github.com/otto-nation/otto-workbench/issues/201)) ([2e72717](https://github.com/otto-nation/otto-workbench/commit/2e727179f50ad25796c6a33550a00b871e6ad846))

## [1.17.0](https://github.com/otto-nation/otto-workbench/compare/v1.16.0...v1.17.0) (2026-06-09)


### Features

* **claude:** add --version/-V to all user-facing scripts ([#200](https://github.com/otto-nation/otto-workbench/issues/200)) ([4c14cd2](https://github.com/otto-nation/otto-workbench/commit/4c14cd24069709fd7188ec72334d8074b3b044fb))


### Bug Fixes

* **claude-review:** preserve recent intermediates during gc ([#198](https://github.com/otto-nation/otto-workbench/issues/198)) ([9eabcc2](https://github.com/otto-nation/otto-workbench/commit/9eabcc23cbeb574406f6c00b7a1ac188a5c7020e))

## [1.16.0](https://github.com/otto-nation/otto-workbench/compare/v1.15.0...v1.16.0) (2026-06-09)


### Features

* **commands:** add SSOT commands framework ([#196](https://github.com/otto-nation/otto-workbench/issues/196)) ([e397a38](https://github.com/otto-nation/otto-workbench/commit/e397a38b8bfed1285ee806a1c369f2b033cfbb96))

## [1.15.0](https://github.com/otto-nation/otto-workbench/compare/v1.14.0...v1.15.0) (2026-06-08)


### Features

* **claude-review:** folder storage, smart recovery, gc ([#192](https://github.com/otto-nation/otto-workbench/issues/192)) ([849f543](https://github.com/otto-nation/otto-workbench/commit/849f543bf3695fd3fcb13adc95bc76608d907b46))

## [1.14.0](https://github.com/otto-nation/otto-workbench/compare/v1.13.1...v1.14.0) (2026-06-08)


### Features

* **claude:** manage additionalDirectories; close permission gaps ([#191](https://github.com/otto-nation/otto-workbench/issues/191)) ([88e6493](https://github.com/otto-nation/otto-workbench/commit/88e649336e820f415d0e50d64802b09dd7a81595))


### Bug Fixes

* **review:** improve review-post resilience for SHA drift and path-less findings ([#188](https://github.com/otto-nation/otto-workbench/issues/188)) ([50563d2](https://github.com/otto-nation/otto-workbench/commit/50563d262f1313dab55077c9f2ae62a033927706))

## [1.13.1](https://github.com/otto-nation/otto-workbench/compare/v1.13.0...v1.13.1) (2026-06-08)


### Bug Fixes

* **ci:** add claude-config-release dispatch to homelab ([#186](https://github.com/otto-nation/otto-workbench/issues/186)) ([3a500e0](https://github.com/otto-nation/otto-workbench/commit/3a500e0b6748d4cd45ca9a4d2ca0d57a7a8c283e))

## [1.13.0](https://github.com/otto-nation/otto-workbench/compare/v1.12.2...v1.13.0) (2026-06-08)


### Features

* **dream:** add dream-scan and dream-verify scripts ([#184](https://github.com/otto-nation/otto-workbench/issues/184)) ([13cf944](https://github.com/otto-nation/otto-workbench/commit/13cf944c5ae0c2fb5d582e9836706c89693e07bb))
* **promote:** add promote-scan script ([#185](https://github.com/otto-nation/otto-workbench/issues/185)) ([4d7659a](https://github.com/otto-nation/otto-workbench/commit/4d7659a501babbee251339da5fa5e18bd17b595c))


### Bug Fixes

* **review:** improve orchestrate resilience for model errors and denied writes ([#183](https://github.com/otto-nation/otto-workbench/issues/183)) ([e4ae310](https://github.com/otto-nation/otto-workbench/commit/e4ae3105631969fdcd2196e1c4fc579980057b33))

## [1.12.2](https://github.com/otto-nation/otto-workbench/compare/v1.12.1...v1.12.2) (2026-06-05)


### Bug Fixes

* **review:** clean empty markers and fix stale verdict counts ([#178](https://github.com/otto-nation/otto-workbench/issues/178)) ([0b74247](https://github.com/otto-nation/otto-workbench/commit/0b7424749d3bd258965fcfaca0e3dd4687f7ded7))

## [1.12.1](https://github.com/otto-nation/otto-workbench/compare/v1.12.0...v1.12.1) (2026-06-05)


### Bug Fixes

* **ci:** retry homebrew deploy on 409 conflict; improve error handling ([#171](https://github.com/otto-nation/otto-workbench/issues/171)) ([37af699](https://github.com/otto-nation/otto-workbench/commit/37af699a63fbb332c56fa8cbcd51c57fc7f5b369))

## [1.12.0](https://github.com/otto-nation/otto-workbench/compare/v1.11.0...v1.12.0) (2026-06-04)


### Features

* **pr:** add --title and --body flags to pr:create and pr:update ([#167](https://github.com/otto-nation/otto-workbench/issues/167)) ([7d8d82c](https://github.com/otto-nation/otto-workbench/commit/7d8d82c2b76b0cb2bf94c3d1f96bff17f28cfae6))
* **review:** add evidence verification, stable IDs, and posted comment dedup ([#166](https://github.com/otto-nation/otto-workbench/issues/166)) ([003e97a](https://github.com/otto-nation/otto-workbench/commit/003e97aa4ab9b2ea99e3d7315ccd23ec83f71e5e))

## [1.11.0](https://github.com/otto-nation/otto-workbench/compare/v1.10.1...v1.11.0) (2026-06-04)


### Features

* **ai:** publish claude-config tarball on releases ([#162](https://github.com/otto-nation/otto-workbench/issues/162)) ([4d39842](https://github.com/otto-nation/otto-workbench/commit/4d39842eef3f8eb15971b29612e60a0153c65b78))

## [1.10.1](https://github.com/otto-nation/otto-workbench/compare/v1.10.0...v1.10.1) (2026-06-03)


### Bug Fixes

* **claude-review:** auto-resume failed groups; fix diagnostics ([#159](https://github.com/otto-nation/otto-workbench/issues/159)) ([377a19d](https://github.com/otto-nation/otto-workbench/commit/377a19dd1fc8e171b007d714814527948ccb3003))
* **claude-review:** truncate diff for holistic/synthesis; fix dedup and formatting ([#157](https://github.com/otto-nation/otto-workbench/issues/157)) ([e45ca4b](https://github.com/otto-nation/otto-workbench/commit/e45ca4b2372151b9b893b5a2b0da7fbcea706d6b))

## [1.10.0](https://github.com/otto-nation/otto-workbench/compare/v1.9.0...v1.10.0) (2026-05-31)


### Features

* **ai:** add config export with profile-based filtering ([#151](https://github.com/otto-nation/otto-workbench/issues/151)) ([f827a16](https://github.com/otto-nation/otto-workbench/commit/f827a16a4ea06c70f666b075247de4259308d1a1))
* **rules:** add branch freshness, plan location; prefer xargs over find -exec ([#149](https://github.com/otto-nation/otto-workbench/issues/149)) ([a6d16c8](https://github.com/otto-nation/otto-workbench/commit/a6d16c8074ec911a1d6a91859d45958f38d294ff))

## [1.9.0](https://github.com/otto-nation/otto-workbench/compare/v1.8.0...v1.9.0) (2026-05-28)


### Features

* **claude-review:** dual-ref permalink resolution; consolidate GitHub API calls ([#147](https://github.com/otto-nation/otto-workbench/issues/147)) ([62e90dd](https://github.com/otto-nation/otto-workbench/commit/62e90ddea09581f5b714b8cedd6ff1850e7ec534))


### Bug Fixes

* **claude-review:** handle shallow clones; add metrics to JSON summary ([#146](https://github.com/otto-nation/otto-workbench/issues/146)) ([8585249](https://github.com/otto-nation/otto-workbench/commit/85852497a10e2843d875a9eb6faa3176df7462b6))

## [1.8.0](https://github.com/otto-nation/otto-workbench/compare/v1.7.0...v1.8.0) (2026-05-28)


### Features

* **rules:** save plan documents to ignore/plans/ ([#138](https://github.com/otto-nation/otto-workbench/issues/138)) ([4db5842](https://github.com/otto-nation/otto-workbench/commit/4db58424cb806cf1570e09321fcf84f6639b73c0))

## [1.7.0](https://github.com/otto-nation/otto-workbench/compare/v1.6.0...v1.7.0) (2026-05-27)


### Features

* **rules:** add rule to avoid compound cd commands ([#136](https://github.com/otto-nation/otto-workbench/issues/136)) ([565d2e1](https://github.com/otto-nation/otto-workbench/commit/565d2e10ea5fdeccbe4528ebea90ac8ae64f260a))


### Bug Fixes

* **release:** replace git clone with GitHub API for homebrew deploys ([#134](https://github.com/otto-nation/otto-workbench/issues/134)) ([5a22fce](https://github.com/otto-nation/otto-workbench/commit/5a22fce9403459fda8661261dbaf671f9a3a559c))

## [1.6.0](https://github.com/otto-nation/otto-workbench/compare/v1.5.0...v1.6.0) (2026-05-26)


### Features

* **claude-review:** add --json-summary flag for structured output ([#132](https://github.com/otto-nation/otto-workbench/issues/132)) ([5008079](https://github.com/otto-nation/otto-workbench/commit/5008079e20c7e38f695727bd7d8705d8add5a985))
* **registries:** derive Claude permissions from registry allow field ([#129](https://github.com/otto-nation/otto-workbench/issues/129)) ([e35c059](https://github.com/otto-nation/otto-workbench/commit/e35c05965b7c552c49413a087b82e5b80d387034))


### Bug Fixes

* **pre-push:** check all generated files; add ignore folder to .gitignore ([#128](https://github.com/otto-nation/otto-workbench/issues/128)) ([a4a3101](https://github.com/otto-nation/otto-workbench/commit/a4a3101ecdc21fc1a6c6da8c5803e93149c8cd6f))
* **review-post:** validate end_line against diff hunks for multi-line comments ([#131](https://github.com/otto-nation/otto-workbench/issues/131)) ([96c3862](https://github.com/otto-nation/otto-workbench/commit/96c38625cfa0f07d3d89ee83aaef1bfe22ec025f))

## [1.5.0](https://github.com/otto-nation/otto-workbench/compare/v1.4.0...v1.5.0) (2026-05-26)


### Features

* **claude-review:** add --resume flag; add validate-errexit lint ([#107](https://github.com/otto-nation/otto-workbench/issues/107)) ([69b8690](https://github.com/otto-nation/otto-workbench/commit/69b86909cef1f657537bf1df03baf2a88e9317a5))
* **claude-review:** add --resume to resume failed multi-phase reviews ([#106](https://github.com/otto-nation/otto-workbench/issues/106)) ([a068d06](https://github.com/otto-nation/otto-workbench/commit/a068d06b48910a508cb9e52292c65bde03e1c3ec))
* **claude-review:** add independent versioning and Homebrew formula ([#126](https://github.com/otto-nation/otto-workbench/issues/126)) ([f86f1c8](https://github.com/otto-nation/otto-workbench/commit/f86f1c8f680177e1358d7ba81fd16035251e4605))
* **git:** set global worktrunk worktree-path default ([#123](https://github.com/otto-nation/otto-workbench/issues/123)) ([3162f80](https://github.com/otto-nation/otto-workbench/commit/3162f804d6f4c05b264f21b9019a06fda5a011e7))
* **pr:** add --base flag to target a non-default base branch ([#112](https://github.com/otto-nation/otto-workbench/issues/112)) ([884dfe3](https://github.com/otto-nation/otto-workbench/commit/884dfe3beebb691efddf686cd01170275d1ff009))
* **review-post:** migrate tests to pytest; add API layer coverage ([#118](https://github.com/otto-nation/otto-workbench/issues/118)) ([93a155d](https://github.com/otto-nation/otto-workbench/commit/93a155dca8d9ba0a8eaaf17da9ebe65249ee9f7b))
* **rules:** add insights-driven rules; allow /tmp writes ([#103](https://github.com/otto-nation/otto-workbench/issues/103)) ([9b272ff](https://github.com/otto-nation/otto-workbench/commit/9b272ff2c4ded1bdf9e7349f8d94d3cc7cdbf191))
* **state:** replace installed.components with YAML-based install.yml ([#125](https://github.com/otto-nation/otto-workbench/issues/125)) ([3b71a55](https://github.com/otto-nation/otto-workbench/commit/3b71a55f742d77ea63d5d89ae190b2aca95dadee))
* **validate-nesting:** extend nesting depth validator to all languages ([#108](https://github.com/otto-nation/otto-workbench/issues/108)) ([4565cf1](https://github.com/otto-nation/otto-workbench/commit/4565cf1a5e1286058f771ffe2eff7cb084eda877))


### Bug Fixes

* **claude-review:** conditional preflight packing; ERR trap; set -e function pitfall ([#104](https://github.com/otto-nation/otto-workbench/issues/104)) ([9f4196e](https://github.com/otto-nation/otto-workbench/commit/9f4196ee301010f07eeaaf6803cb4fdcf604ef5f))
* **claude-review:** drop subject_type from inline comments ([#115](https://github.com/otto-nation/otto-workbench/issues/115)) ([64a792f](https://github.com/otto-nation/otto-workbench/commit/64a792ff37428f365cb66bb7569742364e758bb4))
* **claude-review:** fix review posting; reduce synthesis context ([#114](https://github.com/otto-nation/otto-workbench/issues/114)) ([c4a8e51](https://github.com/otto-nation/otto-workbench/commit/c4a8e51ebe2e582b26bb7a966147f9f5c1b41bef))
* **claude-review:** move self-review out of sensitive .claude/ dir ([#109](https://github.com/otto-nation/otto-workbench/issues/109)) ([8052151](https://github.com/otto-nation/otto-workbench/commit/8052151451c0d38bcd1ac89abadcb8304e696b8b))
* **pre-push:** check all generated files, not just tools.generated.md ([#113](https://github.com/otto-nation/otto-workbench/issues/113)) ([48d487f](https://github.com/otto-nation/otto-workbench/commit/48d487ff05ff5f8c7573d94ccbf989df1bc74921))
* **review-orchestrate:** include uncommitted changes in self-review metadata ([#120](https://github.com/otto-nation/otto-workbench/issues/120)) ([51989ca](https://github.com/otto-nation/otto-workbench/commit/51989caccb8b96459c01313ac52eb3044b13687c))
* **review-post:** chunk large reviews; improve rate limit retry ([#117](https://github.com/otto-nation/otto-workbench/issues/117)) ([be85ce8](https://github.com/otto-nation/otto-workbench/commit/be85ce8842fcf57fa49b7fd553a176add6b001d5))
* **review-post:** validate end_line against diff hunks for multi-line comments ([#121](https://github.com/otto-nation/otto-workbench/issues/121)) ([d02ad30](https://github.com/otto-nation/otto-workbench/commit/d02ad30556c9f3389b1f52aa7b9454b019443765))

## [1.4.0](https://github.com/otto-nation/otto-workbench/compare/v1.3.0...v1.4.0) (2026-05-18)


### Features

* **zsh:** export GITHUB_TOKEN from gh CLI credential ([#96](https://github.com/otto-nation/otto-workbench/issues/96)) ([cf20782](https://github.com/otto-nation/otto-workbench/commit/cf2078295ad58693ed5ec6ab539bbc5b9141ab2b))


### Bug Fixes

* **claude-review:** self-review archive, --force, and --no-post rule ([#100](https://github.com/otto-nation/otto-workbench/issues/100)) ([eeac16a](https://github.com/otto-nation/otto-workbench/commit/eeac16aa08dd38a9fa0747e5a3da88978688b597))
* **docker:** handle stale Colima socket after sleep/wake ([#99](https://github.com/otto-nation/otto-workbench/issues/99)) ([c49916a](https://github.com/otto-nation/otto-workbench/commit/c49916a54266368531a566edb5f4bae961499a9f))
* **install:** replace set -e-unsafe patterns in parse_install_flags ([#91](https://github.com/otto-nation/otto-workbench/issues/91)) ([9645607](https://github.com/otto-nation/otto-workbench/commit/9645607b979bba021ba864ea03185f02718d310c))
* **review-post:** derive default severity filter from SEVERITY_LABELS ([#94](https://github.com/otto-nation/otto-workbench/issues/94)) ([37f0db6](https://github.com/otto-nation/otto-workbench/commit/37f0db61c077d3850a69d81156a8478e8f4776f5))
* **review:** grant write access to review file's parent directory ([#92](https://github.com/otto-nation/otto-workbench/issues/92)) ([1450e2b](https://github.com/otto-nation/otto-workbench/commit/1450e2bbc4e7922abc783a00c60ff78be905171b))
* **setup:** restore execute bits and fix invocation in setup scripts ([#89](https://github.com/otto-nation/otto-workbench/issues/89)) ([82a581a](https://github.com/otto-nation/otto-workbench/commit/82a581a0c7780d64f6546be3ec936c9a866a936c))
* **wt-cleanup:** guard default branch by name, not just is_main flag ([#93](https://github.com/otto-nation/otto-workbench/issues/93)) ([15d2bef](https://github.com/otto-nation/otto-workbench/commit/15d2bef5829da26752b8cb910f1be9337e5aa311))


### Performance Improvements

* **claude-review:** budget controls, scoped diffs; reduce review cost ([#98](https://github.com/otto-nation/otto-workbench/issues/98)) ([4f09035](https://github.com/otto-nation/otto-workbench/commit/4f090352c340725e4a5a2fa857edd1e0b0f5b63e))
* **claude-review:** optimize review pipeline and add metadata tracking ([#95](https://github.com/otto-nation/otto-workbench/issues/95)) ([8ea407a](https://github.com/otto-nation/otto-workbench/commit/8ea407a1fe873d3570a3e99733954580d6d173f8))

## [1.3.0](https://github.com/otto-nation/otto-workbench/compare/v1.2.0...v1.3.0) (2026-05-15)


### Features

* **claude-review:** add preflight data collection to review agents ([#88](https://github.com/otto-nation/otto-workbench/issues/88)) ([8ee7bbd](https://github.com/otto-nation/otto-workbench/commit/8ee7bbde7cbba04dcf3fa510d243491a4801b3a1))


### Bug Fixes

* **review-post:** prevent double-finalization from dropping finding body text ([#86](https://github.com/otto-nation/otto-workbench/issues/86)) ([574aa51](https://github.com/otto-nation/otto-workbench/commit/574aa5148c8ee63fb537755558dc18b914d668e1))

## [1.2.0](https://github.com/otto-nation/otto-workbench/compare/v1.1.1...v1.2.0) (2026-05-15)


### Features

* **claude-review:** add language idioms analysis phase ([#85](https://github.com/otto-nation/otto-workbench/issues/85)) ([8023c3f](https://github.com/otto-nation/otto-workbench/commit/8023c3f411e9c79405340a76375aaf95e89ab9a3))
* **claude-review:** pre-flight checks; refactor(cli): noun-first ai syntax ([#80](https://github.com/otto-nation/otto-workbench/issues/80)) ([2516880](https://github.com/otto-nation/otto-workbench/commit/251688065e9e89cc3fd29aa2f6bfc935a1b8be1c))


### Bug Fixes

* enforce PR template usage via rule and hook ([#84](https://github.com/otto-nation/otto-workbench/issues/84)) ([ce9c45f](https://github.com/otto-nation/otto-workbench/commit/ce9c45f436c96fe9e5f6eb372279b0d2d34e127d))
* **wt-cleanup:** add grace period and dirty worktree protection ([#82](https://github.com/otto-nation/otto-workbench/issues/82)) ([63f24a9](https://github.com/otto-nation/otto-workbench/commit/63f24a9af91b0326402148ad744671dcad022801))


### Code Refactoring

* **claude-review:** extract post logic into review-post ([#83](https://github.com/otto-nation/otto-workbench/issues/83)) ([5f58538](https://github.com/otto-nation/otto-workbench/commit/5f58538612749f996348824ef276fad0190947d1))

## [1.1.1](https://github.com/otto-nation/otto-workbench/compare/v1.1.0...v1.1.1) (2026-05-15)


### Code Refactoring

* **cli:** switch ai override to noun-first syntax ([#79](https://github.com/otto-nation/otto-workbench/issues/79)) ([6102276](https://github.com/otto-nation/otto-workbench/commit/61022766d0a1c53342d3db05a5e8c708f6c30827))
* simplify component tiers; demote task to core, mise to optional ([#77](https://github.com/otto-nation/otto-workbench/issues/77)) ([0693642](https://github.com/otto-nation/otto-workbench/commit/069364215b50eba2be0ceca6caef845b513b349f))

## [1.1.0](https://github.com/otto-nation/otto-workbench/compare/v1.0.4...v1.1.0) (2026-05-15)


### Features

* **bin:** add gcloud-reauth script; claude-review usage stats ([#70](https://github.com/otto-nation/otto-workbench/issues/70)) ([651b058](https://github.com/otto-nation/otto-workbench/commit/651b058d10688fc63b90f3d5aa2364f9927ef57a))
* **claude-review:** add multi-phase parallel review for large PRs ([#69](https://github.com/otto-nation/otto-workbench/issues/69)) ([1540408](https://github.com/otto-nation/otto-workbench/commit/15404085c98d9e59bedd4477db827f65a892aaf2))
* **claude-review:** add self-review mode for pre-PR code review ([#71](https://github.com/otto-nation/otto-workbench/issues/71)) ([8177b90](https://github.com/otto-nation/otto-workbench/commit/8177b90d08b7d5279b1d3fa8025813174623bd77))
* **registries:** add reverse bindir validation; register new tools ([#74](https://github.com/otto-nation/otto-workbench/issues/74)) ([4b17997](https://github.com/otto-nation/otto-workbench/commit/4b17997f300282283c02a278ef8c10322e2ab711))
* **wt-cleanup:** detect squash-merged PRs via gh CLI fallback ([#76](https://github.com/otto-nation/otto-workbench/issues/76)) ([38c8e29](https://github.com/otto-nation/otto-workbench/commit/38c8e290cfcb7119de0359b2496b9e23e36224e2))


### Bug Fixes

* **claude-review:** use explicit prompt and skill file for post command ([#66](https://github.com/otto-nation/otto-workbench/issues/66)) ([792817d](https://github.com/otto-nation/otto-workbench/commit/792817d1168e434de4ed2fa46bed55c915d7bbb8))


### Code Refactoring

* add context field to registries; clean up stale references ([#68](https://github.com/otto-nation/otto-workbench/issues/68)) ([0a52e1d](https://github.com/otto-nation/otto-workbench/commit/0a52e1d2090134989a805e37aa395f499d55c660))
* centralize output helpers; move usage text to usage() ([#72](https://github.com/otto-nation/otto-workbench/issues/72)) ([a73fba6](https://github.com/otto-nation/otto-workbench/commit/a73fba6f83d395dcdd1ca2691cf8768bdbee0394))
* **cli:** move claude and override commands under ai subcommand ([#75](https://github.com/otto-nation/otto-workbench/issues/75)) ([c7f7e4c](https://github.com/otto-nation/otto-workbench/commit/c7f7e4c7011797b5bb8f61b6cef683a157d44d21))
* merge state subcommand into discover ([#73](https://github.com/otto-nation/otto-workbench/issues/73)) ([4530724](https://github.com/otto-nation/otto-workbench/commit/453072448605ff79dab7db83b52089b6ed86e48a))
* relocate user overrides from repo to XDG state dir ([7794730](https://github.com/otto-nation/otto-workbench/commit/77947302744edcd77826856122d60176ac461aab))

## [1.0.4](https://github.com/otto-nation/otto-workbench/compare/v1.0.3...v1.0.4) (2026-05-12)


### Code Refactoring

* **claude:** replace poster agent with /pr-review skill ([#63](https://github.com/otto-nation/otto-workbench/issues/63)) ([42a6b69](https://github.com/otto-nation/otto-workbench/commit/42a6b698a477bcf1ef87f5893727ae9470792bd1))

## [1.0.3](https://github.com/otto-nation/otto-workbench/compare/v1.0.2...v1.0.3) (2026-05-11)


### Bug Fixes

* scan ~/.local/bin for workbench scripts in aliases command ([#62](https://github.com/otto-nation/otto-workbench/issues/62)) ([dfeb5a2](https://github.com/otto-nation/otto-workbench/commit/dfeb5a29ff05d85abb6c5f03fbe1dc91b7738710))
* update aliases script for layered config.d structure ([#60](https://github.com/otto-nation/otto-workbench/issues/60)) ([7fe98ba](https://github.com/otto-nation/otto-workbench/commit/7fe98ba0c5ded2034b699b21c486c2af75acacfa))

## [1.0.2](https://github.com/otto-nation/otto-workbench/compare/v1.0.1...v1.0.2) (2026-05-11)


### Bug Fixes

* compute tarball SHA256 locally instead of re-downloading ([#58](https://github.com/otto-nation/otto-workbench/issues/58)) ([c27ca14](https://github.com/otto-nation/otto-workbench/commit/c27ca14c53bf5d93583cffea0afdaf027aea370a))

## [1.0.1](https://github.com/otto-nation/otto-workbench/compare/v1.0.0...v1.0.1) (2026-05-11)


### Bug Fixes

* write tarball to /tmp to avoid tar self-reference error ([#56](https://github.com/otto-nation/otto-workbench/issues/56)) ([ac49c6a](https://github.com/otto-nation/otto-workbench/commit/ac49c6ab5d93d4628b2cf0fb14e682f43050508f))

## 1.0.0 (2026-05-11)


### Features

* add auto-update via launchd; add wt-init for bare worktree conversion ([#50](https://github.com/otto-nation/otto-workbench/issues/50)) ([c4dc3d5](https://github.com/otto-nation/otto-workbench/commit/c4dc3d5af98be2722309587810703ffd53e53810))
* add brew setup, zsh template, AI guidelines, and docs improvements ([#5](https://github.com/otto-nation/otto-workbench/issues/5)) ([409aff2](https://github.com/otto-nation/otto-workbench/commit/409aff24cc76b81af7a7b1130428b092227c5055))
* add component registry, docker runtime selection, MCP manifests, and tooling improvements ([#12](https://github.com/otto-nation/otto-workbench/issues/12)) ([7297a13](https://github.com/otto-nation/otto-workbench/commit/7297a13aa82b830f572a567728f2b77309b09794))
* add mise, Docker alias switching, Ghostty migration framework; refactor brew and UI ([#27](https://github.com/otto-nation/otto-workbench/issues/27)) ([b88673b](https://github.com/otto-nation/otto-workbench/commit/b88673b924173335c45dbdf5de0863ae3fe687a1))
* add otto-workbench install command; slim install.sh to wrapper ([#53](https://github.com/otto-nation/otto-workbench/issues/53)) ([31276c2](https://github.com/otto-nation/otto-workbench/commit/31276c284175ff0ccb123ecb7e46332d04321361))
* add post-install summaries and select_menu for component prompts ([#14](https://github.com/otto-nation/otto-workbench/issues/14)) ([42002c5](https://github.com/otto-nation/otto-workbench/commit/42002c58e631389e3784f5adabf7e0f263e6d243))
* add release-please automation; add Homebrew formula ([#54](https://github.com/otto-nation/otto-workbench/issues/54)) ([ec15b37](https://github.com/otto-nation/otto-workbench/commit/ec15b379b19b81e5c27c59e481b645ac81491c20))
* add reword task; extract commit helpers to lib/ai-commit.sh ([cefa2be](https://github.com/otto-nation/otto-workbench/commit/cefa2be134bf8e830d21da6d284a4baaa99ea009))
* add Taskfile with sync capability ([ddbe7d1](https://github.com/otto-nation/otto-workbench/commit/ddbe7d1f56492480b07ef1e450afa92c8d5a98e1))
* add tool context registry, validation, and auto-generation ([#15](https://github.com/otto-nation/otto-workbench/issues/15)) ([7b724e5](https://github.com/otto-nation/otto-workbench/commit/7b724e5ca30e3f5f4af9e013ea5a1c41d29b1298))
* add user override layer; improve claude-review workflow ([#46](https://github.com/otto-nation/otto-workbench/issues/46)) ([fb024b8](https://github.com/otto-nation/otto-workbench/commit/fb024b863dc40c2fd696208a3736acbefe13f184))
* add worktree-stable symlink targets for bare repos ([#52](https://github.com/otto-nation/otto-workbench/issues/52)) ([df4a5c9](https://github.com/otto-nation/otto-workbench/commit/df4a5c983e5b24254f75f6b042e416ffedfe1cf2))
* add wt-cleanup script; extract docs; simplify shell control flow ([#49](https://github.com/otto-nation/otto-workbench/issues/49)) ([815414a](https://github.com/otto-nation/otto-workbench/commit/815414abf6ce220f4b81dc2131697f7fa0d60e12))
* **ai-commit:** extract helpers to lib, add CI, retry, and validation ([#1](https://github.com/otto-nation/otto-workbench/issues/1)) ([a3cabb8](https://github.com/otto-nation/otto-workbench/commit/a3cabb8aea76d6d2c40f8a513a548cee32c51cdc))
* **ai:** add agents, serena-mcp script; prune redundant rules ([#34](https://github.com/otto-nation/otto-workbench/issues/34)) ([d60d22f](https://github.com/otto-nation/otto-workbench/commit/d60d22f4a466c20580076fe2f3b34fb625028085))
* **ai:** add Claude agents, dream skill, and hook syncing ([#33](https://github.com/otto-nation/otto-workbench/issues/33)) ([6deddfa](https://github.com/otto-nation/otto-workbench/commit/6deddfa68019133f29406463ccee287ff7341671))
* **ai:** add claude-review workflow; split tool context by loading mode ([#42](https://github.com/otto-nation/otto-workbench/issues/42)) ([24cb899](https://github.com/otto-nation/otto-workbench/commit/24cb899338210441ba417b3880bf0d2b2dfc4974))
* **ai:** add coding guidelines, rule templates, init/rules bins, and workbench sync ([#13](https://github.com/otto-nation/otto-workbench/issues/13)) ([4bb2827](https://github.com/otto-nation/otto-workbench/commit/4bb2827112d693da90f7adcea0c2eba6b6432b4f))
* **ai:** add pr-review and analyze-project skills; generate public docs ([#38](https://github.com/otto-nation/otto-workbench/issues/38)) ([444e2f7](https://github.com/otto-nation/otto-workbench/commit/444e2f70dee9b6c6e79e25e7ca5a035bb9b566cb))
* **ai:** add second brain, memory backup, promote skill; harden CI and tooling ([#37](https://github.com/otto-nation/otto-workbench/issues/37)) ([0bfadd8](https://github.com/otto-nation/otto-workbench/commit/0bfadd896a6f4a5c52d428a133d37f16c8c5a780))
* **ai:** add setup script for Claude and Kiro tool configuration ([734de74](https://github.com/otto-nation/otto-workbench/commit/734de74d292edc5d2bfb5ba852c123da90da5a6b))
* **ai:** require source references in reviews; log local rule warnings ([#39](https://github.com/otto-nation/otto-workbench/issues/39)) ([1609fcc](https://github.com/otto-nation/otto-workbench/commit/1609fcc9bc8a4f3dc16a48db8cfe766c73395d35))
* **ai:** sync Claude settings, add MCPs, and skip already-installed items ([#11](https://github.com/otto-nation/otto-workbench/issues/11)) ([bba9fe8](https://github.com/otto-nation/otto-workbench/commit/bba9fe81cac5d56610477e7f8549820597061a76))
* auto-populate env defaults; replace static summaries with live status checks ([#51](https://github.com/otto-nation/otto-workbench/issues/51)) ([201f9ee](https://github.com/otto-nation/otto-workbench/commit/201f9eedfce8c558bee3f43d447b911f7a316543))
* **brew:** add autoupdate tap; move review output to ~/.claude/reviews ([#41](https://github.com/otto-nation/otto-workbench/issues/41)) ([025d3c8](https://github.com/otto-nation/otto-workbench/commit/025d3c8bb8470a40eac76dade413678093326505))
* **iterm:** add iTerm2 setup with Gruvbox themes and Fira Code font ([#8](https://github.com/otto-nation/otto-workbench/issues/8)) ([c95c8d4](https://github.com/otto-nation/otto-workbench/commit/c95c8d4ee51f9e26287f1a352777a5b37d21cf21))
* **pr:** add conditional issue closing with user confirmation ([bc04642](https://github.com/otto-nation/otto-workbench/commit/bc04642e5640b569b1df1a3a0e8c3b98f4febc21))
* **security:** add gitleaks scanning; extract git setup ([#19](https://github.com/otto-nation/otto-workbench/issues/19)) ([bfcd53d](https://github.com/otto-nation/otto-workbench/commit/bfcd53d54186b8eb5d86e4b534b3eae5bf70f7cf))
* **state:** add component installation state tracking ([#43](https://github.com/otto-nation/otto-workbench/issues/43)) ([a8b6f7a](https://github.com/otto-nation/otto-workbench/commit/a8b6f7a57f245365620e57b1dd884f0d2e599260))
* targeted install, worktrunk migration; improve review workflow ([#40](https://github.com/otto-nation/otto-workbench/issues/40)) ([2376694](https://github.com/otto-nation/otto-workbench/commit/23766940bca66dba159df4499085de3ca8617574))
* **task:** add wrapper script; fix working directory for git tasks ([934f30b](https://github.com/otto-nation/otto-workbench/commit/934f30b0e9b5e3a3fc8cbe91d633f78843f41789))
* **terminals:** consolidate terminal config, add secret model bootstrap ([#26](https://github.com/otto-nation/otto-workbench/issues/26)) ([3f0c944](https://github.com/otto-nation/otto-workbench/commit/3f0c944f189890b37546af554a4cb73f223b2f52))
* **ui:** add install_file and copy_dir; replace symlinks with copies ([#28](https://github.com/otto-nation/otto-workbench/issues/28)) ([8991b32](https://github.com/otto-nation/otto-workbench/commit/8991b322330a559e6a8cee772788f9b288eb5a44))
* workbench improvements — warnings, worktrees, component scripts, cleanup ([#36](https://github.com/otto-nation/otto-workbench/issues/36)) ([d357403](https://github.com/otto-nation/otto-workbench/commit/d357403221001ca8f4043636f62e6d62ff2b96b3))


### Bug Fixes

* **git:** worktree hook delegation; refactor claude-review with poster agent ([#45](https://github.com/otto-nation/otto-workbench/issues/45)) ([c9c6126](https://github.com/otto-nation/otto-workbench/commit/c9c612653d82a90ed30b64416136e1704bbf52fc))
* install global Taskfile to home directory for --global flag ([fb83596](https://github.com/otto-nation/otto-workbench/commit/fb8359616b3e9471ed276ee37a100e77afa93b41))
* **install:** use `task --global` flag for ai:setup command ([#10](https://github.com/otto-nation/otto-workbench/issues/10)) ([76f1820](https://github.com/otto-nation/otto-workbench/commit/76f182059a90f6a00aa8aa519d376a78d99ad7b5))
* **taskfile:** handle --assignee failure on repos without triage access ([5a246f1](https://github.com/otto-nation/otto-workbench/commit/5a246f1b022ef31503fbbba8b7e33579c0d0bbfc))
* **taskfile:** strip backticks from PR title; detect cross-fork PRs early ([f9a6ed4](https://github.com/otto-nation/otto-workbench/commit/f9a6ed42c0d85dd8e6a292a13d4901adbda0d79d))
* **taskfile:** strip markdown code blocks from AI commit message output ([285a273](https://github.com/otto-nation/otto-workbench/commit/285a27394daacc0caf489aaba5f50605a3f63f8b))
* **zed:** use python3 JSONC parser; add brew fpath before compinit ([#30](https://github.com/otto-nation/otto-workbench/issues/30)) ([7fcd622](https://github.com/otto-nation/otto-workbench/commit/7fcd622d6286ad29138d47358246b39e24df30cb))
