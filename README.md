# AI Trust Hub

**What this project is.** Employees build AI tools: skills, workflows and code. Before a tool is shared, AI Trust Hub checks it and shows a manager what it found.

A builder submits a tool. The hub runs four checks on it: security rules, an AI review, country law (EU GDPR, UK GDPR, a US baseline) and company or team policy. It explains each finding, names the law article or policy behind it, advises how to fix it, and points to similar tools that already exist. A manager reviews the tool and approves or rejects it. Approved tools go into a catalogue that shows the time and money they save.

The design, the reasoning and the evaluation are in the technical design document in `submission/`.

## How to run it

You need macOS or Linux (on Windows, use WSL) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python and the dependencies for you. If uv is missing, `scripts/setup.sh` prints the install command.

```bash
unzip ai-trust-hub.zip && cd ai-trust-hub
scripts/setup.sh      # installs dependencies, creates .env (no keys in it), builds the demo data
scripts/run.sh        # starts the app: open http://localhost:8501
```

In the app, choose **Builder** or **Manager** in the sidebar, then a person. To see it work:

1. As **omar.k** (Builder), open *Upload a tool* and drag in the two files in `demo_uploads/2-good-workflow-omar/`, then press *Submit to the gate*. The tool passes all four checks.
2. As **ravi.p** (Builder), upload the files in `demo_uploads/3-bad-python-ravi/`. The tool is blocked, and each finding shows the law or policy it breaks.
3. As **priya.n** (Manager), open the review queue and the *Value* tab.

Useful options: `scripts/run.sh --port 8600` uses another port, `scripts/run.sh --reset` rebuilds the demo data, `scripts/test.sh` runs the tests, and `scripts/test.sh --e2e` also runs the browser tests (run `scripts/setup.sh --e2e` once first).

## Mock data and keys

The project runs on mock data that is included: the people, teams and tools, the usage numbers, the rule packs and the sample submissions in `data/` and `demo_uploads/`. The secret and code scanners are simple stand-ins for real ones. Without an OpenAI key, the AI answers come from recorded or built-in answers, not from a live model.

**No OpenAI or Langfuse keys are included.** To see live output, add your own to the `.env` file that `scripts/setup.sh` created, then restart the app.

```
OPENAI_API_KEY=your-key
# GATE_REVIEW_MODEL=...      # the default model name may not exist on your account: set one your key can use
LANGFUSE_PUBLIC_KEY=your-public-key
LANGFUSE_SECRET_KEY=your-secret-key
LANGFUSE_HOST=https://cloud.langfuse.com     # US region: https://us.cloud.langfuse.com
```

- **OpenAI:** the command line uses the key whenever it is set, for example `uv run gate check demo_uploads/3-bad-python-ravi`. The browser app stays offline unless you start it with `scripts/run.sh --live`. The cost of live calls is yours.
- **Langfuse:** create a free project at [cloud.langfuse.com](https://cloud.langfuse.com), then create an API key pair under *Settings, API Keys*. Each submission then appears as a trace. Tracing is on only when both keys are set.

Keep `.env` private. It is not part of the repository.

## Submission documents

The technical design document, the executive summary and the demo video are in `submission/`.
