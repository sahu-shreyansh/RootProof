# Planted bugs

One ground-truth record per bug, `<ID>.yaml`, in the format of
[`docs/design/v1.md`](../../docs/design/v1.md) under "Bug files": trigger, visible failure,
assertion, root-cause file and commit, flag, and fix. A test checks each record against the code
and the git history.

These records are the answers to the benchmark. Rootproof's tools must never show this folder
to an investigating agent.
