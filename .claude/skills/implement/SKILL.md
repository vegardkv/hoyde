---
name: implement
description: Plan a change, implement it on a branch, have it reviewed in a fresh context, address the review, and summarize.
argument-hint: "<feature, issue or bug>"
disable-model-invocation: true
---

Implement what the arguments ask for.

## 1. Plan, then stop

Read what you need, then reply with a short plan:

- How it serves hoyde's purpose (AGENTS.md), or that it does not.
- What changes, a line per file, including tests, docs/ and any README
  change, so that approving the plan confirms it.
- Whether it changes the public API or the cache format.
- Numbered questions on anything ambiguous.

End your turn there. Edit nothing and create no branch until the user
approves. If their answers change the plan materially, reply with the
new plan and stop again.

## 2. Implement

Branch from main: `git switch -c <short-kebab-slug>`. Implement the plan;
if it turns out wrong, stop and ask rather than change direction. Commit
on the branch as AGENTS.md says, with its checks passing.

## 3. Review

Spawn the `arch-reviewer` agent with the prompt `Review main..<branch>.`
and nothing else: not the task, the plan, or your doubts. The commits
must speak for themselves.

## 4. Address the review

Fix each finding, or decline it with a reason, and commit the fixes on
the branch. Leave a finding unfixed, for the summary, if it is outside
the task or goes beyond the approved plan: a change to the public API,
the cache format or README.md that the plan did not include.

If the branch touches downloading or Kartverket's service, run
`uv run pytest -m live`.

## 5. Summarize

- **Done:** what changed, the branch's commits, and the live tests'
  result if they ran.
- **Off plan:** anything that differs from the approved plan, and why.
- **Review:** each finding in a line: fixed, naming the commit, or
  declined, and why. Say that no reviewer has seen the fixes.
- **Not handled:** what you found but left, as recommendations.

Then ask to merge. When the user approves, merge the branch into main
with `git merge --ff-only` and delete it.
