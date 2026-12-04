# How we work in this repo

## The rules

1. Never push straight to `main`.
2. One branch per task: `yourname/what-youre-doing` (e.g. `musa/test-set`).
3. Open a pull request. One teammate reviews, then merge.
4. Pull `main` before you start anything: `git pull origin main`.
5. Never commit `.env` or API keys.

## Who owns what

| Folder | Owner |
|---|---|
| `app/agents/intake.py` | TBD |
| `app/agents/knowledge.py` + `app/knowledge/` + `kb/` | Johann De Boda |
| `app/agents/workflow.py` + `app/workflow/` | Jacob Laplante |
| `app/agents/escalation.py` + `app/escalation/` | Jacob Laplante |
| `app/graph.py` | TBD |
| `mcp/` + `app/integrations/` + `app/web/` | Ebaad Usmani |
| `tests/` | TBD |
| `docs/` | TBD |

Fill in your name when you claim a role in the project plan.

## Daily flow

```bash
git checkout main
git pull origin main
git checkout -b yourname/task
# do the work
git add .
git commit -m "Short description of what changed"
git push -u origin yourname/task
```

Then open the PR on GitHub.
