# Graphify

- At the start of a code task, if the generated graph is absent, run `graphify update .` (or rebuild using the installed Graphify version). The graph is local-only and ignored by Git. Then read `graphify-out/GRAPH_REPORT.md` before opening or editing source. Use `graphify query "<question>"` from this folder to trace relevant relationships, then verify them in the source.
- After adding, modifying, renaming, or deleting source files, functions, or methods, run `graphify update .` from this folder before handing off, even for uncommitted changes. If Graphify refuses to shrink the graph after an intentional removal or rename, verify the reduced scope and rerun `graphify update . --force`.
- Check that the changed symbols and their relationships are reflected in `graphify-out/graph.json` or a Graphify query. Report any refresh failure in the handoff.
- Give delegated agents this file and the graph report path before they start. Each agent should read the report first. The agent combining their changes should refresh the graph again after integration.
