# Tests

No test uses a real key, a real tracing server or the network. AI answers are fakes or replayed from `cache/`.

```bash
scripts/test.sh          # everything except the browser tests
scripts/test.sh --e2e    # also the browser tests (run scripts/setup.sh --e2e once first)
uv run pytest tests/security      # one group
```

| Folder | What it proves | Start with |
|---|---|---|
| `rules/` | The rules decide: scanners, country law, company policy, tags and destinations, labelled sample tools | `test_regions.py` |
| `security/` | The gate is hard to get round: intake refusals, secret blanking, independent approval, evidence that cannot be invented | `test_hardening.py` |
| `ai/` | The AI is checked: quotes verified, agents audited, the EU AI Act check, evaluation and tracing | `test_aiact.py` |
| `app/` | The whole flow: submit, review, sign off, download, and the screens run without a browser | `test_service.py` |
| `e2e/` | The real app clicked through in a browser | |

`conftest.py` holds the shared fixtures.
