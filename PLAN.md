---
this_file: PLAN.md
---

# Plan

Scope: *split Python modules into one file per class or function, without changing what the code does.*

`tests/test_behaviour.py` guards the second half of that sentence. Every item below must keep it passing.

## 1. Extract more

- **`if TYPE_CHECKING:` imports.** They currently pin every definition that uses them. Treat such a block as an import statement and copy it into the files that need it.
- **Tuple assignments.** `A, B = 1, 2` pins its users. All targets could move together, as `A = B = 1` does.

## 2. Preserve source text

Regenerating code with `ast.unparse` loses comments. Copy the source lines of each definition instead, using `lineno` (or that of the first decorator) and `end_lineno`. Relative imports inside definitions still need an edit for the `dirs` method.

## 3. Command line

- **`--dry-run`**: list the files that would be written, and why definitions stay. `ModulePlan` has the first half of this; the reasons are not recorded yet.
- **`--exclude`**: skip paths by glob pattern, for example virtual environments.
