# Issue tracker: GitHub Issues

Issues and specs for this repo live as GitHub issues on the fork, `maurice30120/TokenEconomizer`.
There is no local tracker: the issue body is the spec, the labels are the triage state, and the
conversation is the comments. Never create issues, comments or pull requests on
`microsoft/TokenEconomizer`.

## Conventions

- One issue per ticket. Its body carries the specification: problem, decision, scope, what not to
  touch, and verification.
- Editing a decision means editing the issue body in place. A finding, a code verification or a
  question is a comment, never a rewrite of the decision.
- Status is the issue state and its labels (`triage`, `ready-for-agent`, `stabilization`, `bug`).
- A ticket covered by another is closed with a comment naming the issue that carries the work,
  as `#3`, `#4` and `#5` were closed into `#2`.
- A verification against the code names the commit it looked at and the files and lines it cites.

## When a skill says "publish to the issue tracker"

Open an issue on the fork:

    gh issue create --repo maurice30120/TokenEconomizer --title "..." --body-file -

## When a skill says "fetch the relevant ticket"

    gh issue view <number> --repo maurice30120/TokenEconomizer --comments

The user normally passes the number or the URL directly.

## Wayfinding operations

When `/wayfinder` is used, the **map** is a tracking issue whose body lists the child issues and
their `Blocked by:` links; a child ticket is its own issue, with `Type:` and `Status:` lines at the
top of the body. Claiming is assigning the issue and setting it to open with a `claimed` comment;
resolving appends an `## Answer` section to the body, closes the issue, and adds a one-line
pointer to the map issue.
