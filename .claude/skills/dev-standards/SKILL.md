---
name: dev-standards
description: Disc Detective's development standards for new and changed code - where code lives, how functions are shaped, what docstrings and comments say, how a fix is pinned with a regression test, and the self-review done before work is called ready. Use it whenever writing, changing, refactoring or reviewing code in this repository, even for a small fix, and before reporting any change as ready.
---

# Development standards

## Why these exist

This project's understanding drifts. Code ends up doing something a little different from what we believe it does, and then we refactor to catch up. The signs: "I thought we fixed that" (a fix landed in one copy of a behaviour but not the others, or a later change undid it) and "why are we doing it this way?" (the reason was never kept anywhere next to the code).

Each standard below exists to stop one cause of that drift. They are a higher bar for new code.

**Exceptions are allowed, but never by accident.** When a standard doesn't fit, think it through before taking that path. Say why in the plan or summary, and leave a comment at the code saying what the exception is and why, so whoever comes across it later understands. An unexplained exception looks like a mistake and gets "fixed" back.

## 1. Simplicity

Simple code is what stays maintainable. It's easy to read, so it's easy to see when it has drifted from what we meant.

- **Prefer the simple change.** When there are several ways to get something done, pick the simple one that is easy to extend. Don't build for future "maybe" problems: no options, layers or generality that nothing needs yet.
- **If the simple change can't fit, stop and rethink.** When the desired behaviour won't fit a simple change, we're probably not solving the problem the right way. That's the time to pay for the bigger refactor toward the correct design, because the complexity cost gets paid either way. Don't wedge in a special case instead. Propose the refactor, and say why the simple path doesn't fit.
- **Readable over clever.** If a function is growing into a list of `if` statements, reshape it to state what it intends:
  - guard clauses that return early, so the main path isn't nested;
  - a lookup table (a dict) when branches map inputs to outputs;
  - an enum when a value is one of a fixed set of kinds;
  - functional style (small pure functions, comprehensions, `map` and `filter` over data) in general. We like functional: a function that takes data and returns data, without changing shared state, can be read and tested on its own.
- **No magic values.** A bare number or string whose meaning isn't obvious goes into a named constant that says what it is: `CHAPTER_VALUES = 4`, not `// 4`; `MIN_FIX_WORD = 5`, not `len(w) < 5`. Then a reader knows what it means and where to change it, and a test can refer to it. Plain `0`, `1`, `""` and `None` in their obvious roles are fine.

## 2. Structure: one home for each behaviour

**Look for existing code before writing new code.** Before writing code that crops a picture, matches a name, builds a page link or reads a file shape, search for code that already solves the same or a similar problem. If changing it to handle the new case is simpler than writing the new case from scratch, change it. If it almost fits, lift it into a shared function that both callers use.

**A behaviour lives in exactly one place.** Don't make a second copy. Copies drift apart: a fix lands in one, and the problem stays in the others.

**Modules have one job.** New code goes in a module named for what it does: one module per menu family's reader, and shared steps (picture sheets, menu trees, naming) in their own modules. Large mixed modules such as `bdmenus.py` don't grow further. New work for them goes into a new module, and existing code moves out during planned cleanup.

**A function makes one decision.** You should be able to state its promise in a few lines (see 3). If you're adding a rule for a new case, write it as its own small, named function that the caller uses. Don't add another branch inside a large one. A long body of branches hides how the rules interact, so nobody can say what it does without running it.

**Fix where the wrong value is made.** Before fixing a symptom, trace the bad value back to the step that produced it, and fix it there. A patch one step later (correcting a reader's mistake in the namer, say) holds for the disc in front of us and breaks on the next one, which is how "I thought we fixed that" happens. If the fix really has to sit downstream, say why in a comment at the fix.

**Old code:**
- Code you touch meets the bar for the part you change: its promise is stated, and it makes no new copies.
- Bringing whole old modules up to the bar is planned cleanup work, done as its own task. Don't mix it into a feature change.
- When you notice old code that breaks a standard, note it in the self-review as a cleanup candidate.

## 3. Docstrings and comments: the promise, then the reason

**A docstring leads with the promise:**
- what the function takes;
- what it returns;
- what it guarantees, including what it won't do (for example, "never guesses a link the files don't state").

Then give at most one short real-disc example. Keep it brief: if the promise needs a long paragraph, the function is probably doing more than one job.

```python
def _table_tree(root, menus_prp, links, cut, playlists):
    """A playlist-table menu as a menu tree, or None.

    Pages and buttons: the language's Menus.prp, in order. A button plays its
    code link (links); it opens the page the code builds with it as opener.
    Never guesses a link the files don't state.

    Example: Toy Story 3, MainMenu's 2nd button opens BonusMenu.
    """
```

**When behaviour changes, the docstring changes in the same edit.** If the promise no longer holds, update it. A docstring that describes old behaviour causes drift directly.

**Comments explain a non-obvious branch in one line.** Say which disc forced it, and point to the test that holds the full case:
`# (a lone key: matched by its note's words - Enchanted's D-Files; test_a_streams_templates_pages...)`
Leave out long narration. The test is the record.

## 4. Keeping what we believe in step with the code

**Notes change with the code.** Memory notes and `temp/ROADMAP.md` record what's built and how it behaves. When a change alters a behaviour a note describes (or finishes, undoes or replaces it), update the note in the same piece of work. Where a test pins the behaviour, have the note name the test: the test is the truth, the note points to it. A note saying "fixed" or "built" about code that has since changed is drift in its purest form.

**Readers keep saved outputs.** A change to a reader or to naming is judged against what it produced before. Keep each check's output under `temp/reader_outputs/<check>/` (the menu copies' disc names as keys), not in the scratchpad, where it gets lost. A reader change reports the difference per disc, or "no change on N discs". A changed result is fine when it's the intended one. An unexplained change is a finding.

**One command runs them all.** `temp/py314/Scripts/python.exe temp/reader_outputs/scripts/run_checks.py` runs every saved check on main's code (a worktree beside the repo) and on this checkout's, and prints the difference per disc, check by check. It takes about 2 minutes, or 5 when main's outputs need making again. `--only` and `--skip` pick checks. A new check joins its `CHECKS` list in the same piece of work, so the next change is measured by it too.

**Refactors and behaviour changes are separate steps.** A refactor must leave every saved output identical, and the comparison proves it. Make a behaviour change as its own step, before or after, so each changed result can be traced to the change that meant it. When one diff mixes both, nobody can tell which moved a result.

**Failure says why.** A reader or step that can't do its job logs a short reason ("no menu files", "jar layout not recognised") instead of quietly returning nothing. An empty result has to be distinguishable from "this disc has no menus", or a broken reader looks like a working one. The reason goes to the log (never with keys or personal data), not to the user as a traceback.

## 5. Regression tests: the record of why

**Every fixed problem gets a test that would have caught it.** Name the test for the behaviour, and give it a docstring saying which disc showed the problem and what went wrong. The test is where the reason for a behaviour survives. When someone later asks "why are we doing it this way?", the test answers. When a change undoes the fix, the test fails, instead of the problem coming back unnoticed.

- Build small made-up inputs modelled on the real case: the few bytes or lines needed. Don't copy real menu files into the repo.
- Write the test before you call the fix done, and check that it fails without the fix where that's practical.
- Don't delete or loosen an existing test because it stands in the way of a change. Find out what it protects first. If its behaviour really should change, say so in the self-review.

## 6. Self-review before "ready"

Before reporting any change as ready, review your own diff against these standards. Then report the findings with the summary. The point is to catch drift while it's one diff old, not three refactors later.

Check, in this order:

1. **Correctness:** does it do what it claims on the inputs it will really get? Run the tests, and `ruff check --select F,B` on the changed files: it catches unused names and imports, undefined names and loop-variable slips in seconds. For reader or naming changes, also run the saved checks (`run_checks.py`, see 4). Name every disc whose result changed and say whether it was intended. If the diff mixes a refactor with a behaviour change, say so.
2. **Simplicity:** is this the simplest change that does the job? Does it build for anything nobody needs yet? If it needed a special case wedged in, should it have been the proper refactor instead?
3. **Existing code and one home:** was existing code that solves a similar problem looked for and reused or extended? Did the change copy a behaviour that already exists somewhere? Does a fix in a shared step reach every caller? Is each fix made where the wrong value is produced, or does the comment say why not?
4. **Readability:** are there chains of `if`s that guard clauses, a lookup table, an enum or a functional form would state more plainly? Any magic values that should be named constants?
5. **Promises:** does every new or changed function have a docstring whose promise matches what the code now does? Did any existing docstring go stale?
6. **Shape:** does each new function make one decision? Did new code go into a module for its job, rather than growing a mixed one?
7. **Regression tests:** does each fixed problem have a test naming its case? Was any test removed or loosened, and why?
8. **Exceptions:** is every departure from these standards justified, and noted in a comment at the code?
9. **Notes and failures:** which memory notes or ROADMAP entries describe what changed, and are they updated? Can any new path return nothing without logging why?
10. **Honesty:** are any guesses presented as facts, or any steps skipped without saying so?

Report it briefly, as a list of what was checked and anything found. For example: "Self-review: tests 1030 passed; simplicity ✓; one home ✓ (reused `_layout_backing`); readability: 2 magic numbers named; promises ✓; shape: `code_names` grew a branch, cleanup candidate; tests: added 1, none removed." A finding isn't a failure. Hiding one is.
