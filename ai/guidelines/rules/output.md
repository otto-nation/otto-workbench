# Output

- Do not summarize changes at the end of a response — the diff speaks for itself
- When presenting options, keep descriptions to 1-2 sentences each
- Never mark a recommendation inline. No "(recommended)" tag, bold, star or "I'd pick" beside an option, and no option's description written as the endorsed one: a recommendation sitting next to the choices anchors the reader before they weigh them
- Order options randomly, never by merit. Pick the order by a real random draw (for example `python3 -c 'import random; print(random.sample("ABCD", 4))'`, adjusting the letters to the option count, or the last digit of `date +%S`), not by feel. With no shell tool, fall back to alphabetical order, never preference order — an unprompted order drifts to putting the favoured option first, so the recommended option is not always A
- Put the recommendation last, after every option has been laid out, as a single plain line under a heading like `Recommendation`, with no emphasis. Give it the letter or name and the reason; the reader reaches it only after forming their own view
- This governs how the recommendation is presented, not whether to give one: a recommendation is still required for decisions with meaningful trade-offs (`general.md` § Workflow; which option to pick: § Choosing What to Recommend)
