<!-- OPENSPEC:START -->
# OpenSpec Instructions

These instructions are for AI assistants working in this project.
总是用中文思考和回复用户的问题
Always open `@/openspec/AGENTS.md` when the request:
- Mentions planning or proposals (words like proposal, spec, change, plan)
- Introduces new capabilities, breaking changes, architecture shifts, or big performance/security work
- Sounds ambiguous and you need the authoritative spec before coding

Use `@/openspec/AGENTS.md` to learn:
- How to create and apply change proposals
- Spec format and conventions
- Project structure and guidelines

Keep this managed block so 'openspec update' can refresh the instructions.

<!-- OPENSPEC:END -->

# Repository Guidelines

## Project Structure & Module Organization
The root directory stores all working assets: `qwen_batch_extract.py` is the main pipeline, dozens of `*.jpg` invoices serve as sample inputs, and generated workbooks such as `invoice_results_full.xlsx` capture extraction results. The script creates `.qwen_tmp/` on demand for resized images—avoid committing it. Keep any new helpers inside the root or nest them under `tools/` to prevent mixing code with raw invoice data.

## Build, Test, and Development Commands
Create an isolated environment before running anything: `python3 -m venv .venv && source .venv/bin/activate`. Install the required runtime packages via `pip install dashscope pillow openpyxl`. Process a batch locally with `python3 qwen_batch_extract.py --limit 10 --out invoice_results_preview.xlsx`. Use `python3 qwen_batch_extract.py --help` to review all throttling and retry flags when tuning large runs.

## Coding Style & Naming Conventions
Follow PEP 8 with 4-space indentation and descriptive snake_case identifiers. Keep functions pure where practical and document non-obvious branching with short comments. Reuse existing naming (e.g., `*_fee`, `*_charge`) when extending the JSON schema to keep column order predictable. Place configuration constants in uppercase near the top of the script and read secrets from environment variables rather than hardcoding them.

## Testing Guidelines
There is no automated suite yet; when adding features, supply a minimal regression harness. Mock `dashscope.MultiModalConversation` so unit tests can exercise retry and rate-limiting logic without hitting the API. For manual checks, run with `--limit 2` against curated fixtures and validate both success and error Excel rows. Treat any change that alters the output schema as a breaking change and document verification steps in the pull request.

## Commit & Pull Request Guidelines
No Git history is bundled, so adopt Conventional Commits (`feat:`, `fix:`, `chore:`) from the start. Each pull request should describe the scenario, mention impacted files, and attach sample command output or spreadsheet diffs. Link to any tracked issue IDs in the PR description and call out new environment variables or rate-limit defaults so reviewers can reproduce the run locally.

## Security & Configuration Tips
Never commit API keys; prefer exporting `DASHSCOPE_API_KEY` or using a `.env` excluded via `.gitignore`. When sharing sample outputs, redact sensitive invoice numbers and client names before uploading.
