# Input preflight implementation plan

**Goal:** Show the effective inputs and errors before starting a web UI job without losing existing results.
**Architecture:** Resolve inputs with the CLI's `resolve_inputs`, validate saved SRT with its parsers, and expose a read-only `/api/preflight` endpoint. The UI checks the same payload it submits and displays plain-text field errors and a summary.
**Scope approved:** Existing modes and layout remain unchanged. No dependencies, media decoding, or output directory creation during preflight. Unsaved SRT must be saved before a job starts.

## Tasks
- [ ] Add failing Python tests for default resolution, missing and malformed files, ignored inputs, relative paths, protected output directories, and API responses.
- [ ] Implement `preflight_inputs(data: dict) -> dict` and `/api/preflight`; reuse it before `_start_run` writes overrides or starts subprocesses.
- [ ] Add failing Node handler tests for failed validation preserving previews, unsaved editor blocking runs, and effective-input summary rendering.
- [ ] Add inline field errors, a read-only summary and a check button; validate before run and clear old results only on successful launch.
- [ ] Update AGENTS.md, run Python and Node suites plus syntax/diff checks, sync CodeGraph and check its status.

## Verification focus
- Missing optional defaults are allowed; explicit missing files fail.
- `only_a`, `skip_a`, and `skip_mp3` ignore unused files consistently with CLI.
- Relative paths resolve against job working directory, not server cwd.
- Network failures and invalid inputs preserve old results and re-enable actions.
- Output under `.meme_sub_files` is rejected without creating directories.

No commits unless requested. Execute directly in this session using test-first changes.
