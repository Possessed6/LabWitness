# LabWitness

[中文](README.md) · [Setup notes (Chinese)](docs/SETUP.md) · [Privacy (Chinese)](docs/PRIVACY.md)

LabWitness helps researchers follow long-running Codex and Claude Code sessions. It explains what changed since the last verified report, flags decisions that may affect a conclusion, and distinguishes an agent's claim of approval from evidence of approval. Reports and follow-up questions live in a dedicated MiniMax Code conversation. The bundled role and reporting conventions are in Chinese.

## Install from a single request

In a local MiniMax Code task, send this message.

> Please install and configure https://github.com/Possessed6/LabWitness

**For the installing agent** — read [INSTALL.md](INSTALL.md), set up the checkout, register or verify the native role and run the isolated checks. Do not start live monitoring. A local approval or opening the new project manually may be necessary. The baseline environment is Windows with Python 3.11+. [Manual setup](docs/SETUP.md) is available if auto-detection fails.

## V3.6.4 Run-cycle-first and no-source-digging rules

Scheduled turns must re-read `.minimax/skills/research-monitor/references/report.md` from disk each round and execute `cycle` before drawing conclusions. The model must not inspect `src/` source code to guess recovery behavior or quote hold messages from earlier turns; it may only report a block when the current turn's `cycle` returns `complete:false` or `hold`, and must publish a normal brief when `cycle` returns `complete:true` (including after automatic retirement). Removed the self-contradictory "cancel after checking" suffix in mismatch messages that encouraged manual cancellations.

## V3.6.3 Automatic recovery from mismatched final replies

When the model paraphrases or appends wording to a sealed reply instead of copying it verbatim, older versions block every subsequent cycle on that batch indefinitely. Once periodic reporting has an already confirmed baseline, V3.6.3 verifies that the sealed turn finished with a different unique final answer and that a strictly later independent turn is active, archives both the expected and actual full texts locally, cancels the unconfirmed batch without moving the baseline, and proceeds with a fresh report covering the entire interval from the last confirmed baseline. Missing final replies, unverified request provenance, generation changes after stop/resume and unconfirmed first reports keep their existing checks.

## V3.6.2 Cutoff deferral and readable briefs

Ordinary messages and records appended after the freeze cutoff are stamped with the cutoff time and left for the next round, instead of rejecting the draft because it contains words like "publish", "release" or "accept". Withdrawals, source restrictions and incomplete records still block sealing. The default brief template targets readers who understand physics and basic simulation concepts (grids, time steps, boundary conditions, convergence) but not solver algorithms or code: explain physical changes and causes first, avoid long lists of paired decimals, and translate algorithm or code details into physical consequences. Existing user-defined templates are preserved.

## V3.6.1 scheduled request verification

Scheduled intake jobs now match the exact request against the native run, turn ingress and displayed message. Only recognized, non-interactive notices may coexist with that request. Duplicate instructions, altered text and unknown formats still block publication. Existing receipts and explicit scoped replies keep their prior checks.

## V3.6 research briefs

Reports explain what changed, who chose the approach, the stated reasons and tradeoffs, what evidence was checked, and whether a decision is needed. Quiet checks stay short. Existing automatic jobs keep their schedules. Custom templates are preserved. Internal identifiers are screened with heuristics that can miss or misclassify terms. Raw evidence remains local. Manual workflows can opt in with `seal --research`.

## Intake and recovery

When routine messages arrive during drafting, the report identifies its snapshot time and leaves later messages for the next verified interval. Changes to approval, flagged evidence and read failures still block publication.

For a long initial history, review flagged dialogue and every user instruction, and retrieve historical tool results on demand. The full local index and subsequent incremental checks are preserved. If onboarding stops, ask the original coordinator to “Continue the previous onboarding with the same conversation and settings.” A sealed report goes through native verification before scheduling.

## Manual setup

Use Windows, Python 3.11 or newer and MiniMax Code with local roles, session management and scheduling. Open a local task once so the client has initialized its data. In PowerShell run

```powershell
git clone https://github.com/Possessed6/LabWitness.git
Set-Location LabWitness
python -m pip install -r requirements.txt
python -B setup_labwitness.py
```

Pillow is optional for text-only use. If detection fails, pass `--data-dir` followed by the absolute path to your active MiniMax **v2** folder containing `sqlite/runtime-state.sqlite` and `sessions/`. The setup script checks the local schema and generates a profile under `.local/`. It does not install roles, change permissions or schedule jobs.

Open the repository root as a local MiniMax Code project. Ask an ordinary task to create or verify the native role named `research-monitor-v3` from `.local/research-monitor-v3/agent.md`, using the current project as its default workspace. Verify that the project skill `research-monitor` is available. Do not replace another workspace's role.

Then start a new local task in this project and ask it to monitor a named Codex or Claude Code conversation. For example, replace the title in “帮我监测 Codex 中的「Sensor calibration」对话。” The client needs a readable local transcript and an indexed title or full session ID. SSH sources require a configured alias and a read-only account. Reports run hourly by default with quiet hours from 01:00 to 09:00 China Standard Time. Ask the project to stop both local collection and the native schedule before archiving a monitor.

## Verification and privacy

Run `python -B -m unittest discover -s tests` and `python -B tests/cli_acceptance_v3.py` for isolated tests. The chart tests use Microsoft YaHei fonts on Windows. The original Windows setup was exercised with synthetic data. This portable version has not been exercised on a second physical machine.

The adapter depends on a specific MiniMax v2 local storage layout. A local receipt cannot prove delivery to a phone. Reports are model-generated. Check evidence before making research decisions. Local transcripts may be included in model requests. Only monitor authorized data. Keep `.local/`, `projects/`, `management/`, credentials, chat logs and database files private. Set up each checkout separately.
