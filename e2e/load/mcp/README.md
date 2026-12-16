# mcp-k6 workflow

`mcp-k6` is an experimental stdio MCP server shipped with k6. There is no
checked-in `mcp-k6.config.json` workspace config file. Register it in your
editor either with:

```bash
k6 x agent init opencode   # or claude-code/cursor/vscode-copilot/codex-cli/cline/--all
```

or by copying `opencode.mcp.json` into your editor's MCP configuration.
The Docker fallback is `docker run --rm -i grafana/mcp-k6`.

Useful prompts / workflow for scaffolding from `e2e/schemas/*.openapi.yaml`:

1. "Read `e2e/schemas/doctor.openapi.yaml` and scaffold a k6 scenario for the
   x-strata-smoke operations. Use `e2e/load/lib/{config,auth,http,otel,profiles,thresholds,summary}.js`,
   constant-arrival-rate open-model executors, no trailing sleep, low-cardinality
   tags, expected status handling, and `SLOW_TRACE` emission."
2. "Validate `e2e/load/scenarios/doctor-query.js` syntax/executor sizing and run
   a <=5m local dry-run with PROFILE=smoke TRACE_SAMPLE_RATE=1."
3. "Review the generated scenario for `discardResponseBodies`, `maxVUs` sizing,
   and trace sampling before adding it to the composite mix."

CI uses the pinned k6 CLI (`grafana/k6:1.4.0`) and does not depend on MCP.
Generated scenarios must be reviewed to keep the shared libs and thresholds.
