---
name: prototype
description: "Build a working prototype of a screen, flow, or service, grounded in what the product already is, and show it to the user. Covers the grounding rule (reuse the real UI, styling, data shapes and capabilities; mark anything new), what a prototype contains, where it lives (`prototype new`, in the repo workspace), and how to show it, including over the tailnet when the host has no browser. TRIGGER when: asked for a prototype, mockup, wireframe or design options; designing or redesigning a screen or flow; exploring several directions before anyone builds; a follow-up round on an earlier prototype. SKIP: a one-off fix or small tweak to an existing screen (change the code and show before and after); styling real app code; capturing PR screenshots."
source: otto-workbench/ai/skills/prototype/SKILL.md
invocation: "/prototype"
trigger: "Use when the user asks for a prototype, mockup, wireframe or design options, or when designing or redesigning a screen, flow or service surface before it is built."
skip: "Do not use for a fix or tweak to an existing screen (change the code and show before and after), for styling real app code, or for capturing PR screenshots."
---

# Prototype

A prototype lets a reviewer judge a design by using it. It is only worth judging if it
is the product's own design extended, not a new product beside it: a prototype that invents
its own look, fields or controls gets approved and then cannot be built. **Base every
prototype on reality as closely as you can, and say, in the prototype itself, which parts are not
real.**

**Announce at start:** "Using the prototype skill to [build / show / start the next round of] <topic>."

If the repository ships its own prototype or design skill, load it too. It adds the repo's
styling and shell on top of this one; this skill owns the grounding rule, where prototypes
live and how they are shown.

## Steps

1. **Decide whether it is a prototype** (table below). A fix or tweak is code, not a prototype.
2. **Ground it** (next section): find the real screen, styling, data shapes and
   capabilities before drawing anything.
3. **Make the round**: `prototype new <topic>` creates `<workspace>/prototypes/<topic>/v<N>/`
   (a copy of the last round, or an empty folder with a `grounding.md` template for the
   first) and prints the path. Build inside it.
4. **Build it** to the contract below: working, plain files, no build step.
5. **Fill in `grounding.md`**: every part of the prototype copied from the product, with its
   source, and every part proposed. `prototype serve` refuses a round whose file is missing
   or still holds the `<fill in>` placeholders.
6. **Check it headlessly**: drive every option and the key flows with a headless
   browser (Playwright's Chromium where the repo has it), zero console errors, then
   screenshot each option and look at the screenshots. Overlapping labels and cut-off
   columns do not fail a test. A prototype is plain files, so it opens from `file://`.
7. **Show it** with `prototype serve <topic>` (see Showing a prototype) and give the user the
   path or URL.
8. **Next round**: `prototype new <topic>` again. Earlier rounds are never overwritten.

## Ground the prototype in what exists

Do this before the first line of the prototype, and record each finding in `grounding.md`.

| Part of the prototype | Take it from | Never |
|---|---|---|
| Look: colours, type, spacing, radii, density, icons, light and dark | The app's own stylesheet or token file, copied into the round, and the design system or design skill the repo names | Retyped hex values, a "similar" palette, a new visual language |
| Layout and components | The real component markup and class names; run the app and screenshot today's screen | A fresh layout for a screen that has one |
| Data | The real types, schema, proto or API definition: field names, enum values, limits, validation, empty and error states. Fixtures from real examples where they exist | Invented fields, ranges the backend cannot produce |
| Capabilities | What the backend and permission model support today: only those controls work | Controls for something that cannot be done |
| Copy and terms | The product's own labels and vocabulary | Renaming concepts the product already names |

- **When the ask is a redesign, today's screen is the first option**, rebuilt from the
  code with its quirks, so every option is compared against what ships.
- **Anything the product does not have is Proposed**: a new field, control, state,
  endpoint or permission. Mark it where it appears (a visible "Proposed" badge on the
  element), list it in the control panel, and list it under Proposed in `grounding.md`
  with why the design needs it. A reviewer must be able to tell the real from the
  proposed at a glance.
- **A genuinely new app or area** with nothing to copy still takes its look from the
  organisation's design system (a `DESIGN.md`, token package or design skill). If there
  is none, say so in `grounding.md` instead of inventing one silently.
- **Cannot find the real source?** Write that in `grounding.md` and ask; do not fill the
  gap with a guess that reads as real.
- A prototype does not improve the existing product on the side. A change to something that
  exists is a Proposed option, not a quiet edit of the baseline.
- A non-UI prototype (an API stub, a service flow) is grounded the same way: the real
  contract, real error codes, fixtures from real payloads.

## When to prototype

| The ask | What to produce |
|---|---|
| A new screen, flow or app area | A prototype |
| A redesign or larger refactor of an existing screen | A prototype, today's screen as the first option |
| Exploring several directions before anyone builds | A prototype, one option per direction |
| A fix or tweak: an edge case, one component, copy, spacing, a state that renders wrong | No prototype. Change the code and show before and after |

## What a prototype contains

A prototype is one self-contained folder of plain HTML, CSS and JS, with these parts:

1. **The screen, fully interactive.** Typing, clicking and the keyboard work. Search,
   filters, sorting, paging, selection and detail views return real results from the
   prototype data. A static frame or a storyboard cannot be assessed; one may sit alongside
   a working prototype, never in place of it.
2. **Forks as live toggles.** Each option, and each fork inside one, switches in place.
   Never two pictures side by side or one file per option.
3. **Believable data at production volume.** Enough records that filters and searches
   return plausible results. When the real screen has to cope with volume, add a volume
   toggle (pilot, production, peak) and make peak render at that scale.
4. **A prototype-only control panel**, visibly not part of the product:
   - option and fork toggles, each with one line on the idea and its cost;
   - a user switcher whenever behaviour differs by user or role;
   - data scenarios: busy day, all clear, failure cases, empty;
   - "try this" tasks a reviewer can run, with the steps for the current option;
   - the list of Proposed elements, from the grounding file;
   - an activity log of what the prototype did: actions taken and the backend calls the
     real screen would make.

**A prototype is static files.** No server code, no credentials, no model calls. A feature
that calls a model shows sample output taken from real output where any exists, labelled
simulated. If the design truly depends on live model output, say so and ask; that is a
different kind of prototype from this one.

## Where prototypes live

In the repository's workspace, `<container>/workspace/prototypes/<topic>/v<N>/`, which is
outside every checkout: a prototype is never committed and never reaches a pull request, and
`prototype gc` can delete it without touching a branch. Never `/tmp`, never inside the
checkout. The write guards accept a file only at that shape; make the folder with
`prototype new`.

- When the prototype belongs to a plan or spec, add `prototypes: <topic>` to that document's frontmatter
  so the design and its prototype find each other (`plans list --json` reports it).
- `prototype list` names every round. The maintenance cycle runs `prototype gc` for you: it
  deletes a prototype once every plan or spec naming it in `prototypes:` has shipped (and a week
  has passed), never one a live document names, and never one no document names. A prototype
  nothing names is warned about after 30 days, so link it from its plan or spec; the explicit
  `prototype gc --age 30 --apply` deletes unreferenced ones on request. `prototype gc` is a dry
  run until `--apply`.

## Showing a prototype

`prototype serve <topic> [vN]` shows the latest (or the named) round:

- **A browser is available** (a desktop session, not over SSH): it opens `index.html`
  from disk.
- **No browser** (an SSH session, or a host with no display, such as the homelab agent
  hosts): it serves the round on the host's tailnet address and prints
  `http://<host>.<tailnet>.ts.net:<port>/`. Give that URL to the user. It stops by
  itself after `--ttl` hours (default 4) and is stopped sooner by ending its job.

Run the tailnet form as a background job (`job_start` under Pi, `run_in_background`
under Claude Code), never with `&` or `nohup`, and read the URL from its first line of
output. A one-shot or subagent session cannot leave it running; hand the user the
command instead.

Why it is built this way, so nobody "fixes" it:

- The server binds the tailnet address only, never all interfaces and never
  `tailscale serve`, which takes over the host's HTTPS listener and breaks the sites it
  already serves. A host with no tailnet address is an error, not a reason to bind wider.
- It has no authentication; reaching it takes a device on the same tailnet, and the
  tailnet's access rules decide which devices those are. That is why a prototype is static
  files and nothing else.
- On the user's laptop the URL loads when its browser can reach the tailnet's MagicDNS
  names (a tailnet-connected browser, or a PAC file that proxies that suffix).
- `--via open` and `--via tailnet` override the choice, for a phone or a tailnet viewer
  on a host that does have a browser.

## Common mistakes

| Mistake | Instead |
|---|---|
| A made-up palette, layout or component set for a screen that exists | Copy the app's real tokens and markup; mark only the new parts Proposed |
| Invented fields, states or controls that look real | Real schema and capabilities; everything else badged Proposed and listed in `grounding.md` |
| Static frames, or "light interactivity, everything else static" | Every control the design shows works against the prototype data |
| Options as separate files or side-by-side pictures | One prototype, options as live toggles |
| Ten rows of toy data | Enough data that search and filters mean something; a volume toggle when scale matters |
| No way to see per-role behaviour | A user switcher in the control panel |
| Prototype written to `/tmp` or the checkout, or v2 overwrites v1 | `prototype new <topic>`: a workspace folder, one per round |
| A prototype server with model credentials | Static files and labelled sample output |
| `tailscale serve`, or binding `0.0.0.0`, to show a prototype | `prototype serve`: tailnet address only |
| "Opened it, looks fine" | Headless pass, screenshots reviewed, then show it |
