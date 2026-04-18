# PR #1 Review

## Overall assessment

Good MVP: clean single-file app, no third-party deps, SQLite persistence, simple export, and sensible docs for local use.

Main risk identified: **date-boundary inconsistency** that can break expected "one snapshot per day" behavior depending on server timezone.

---

## Findings

### 1) High — Daily dedupe uses local date, but stored snapshot date uses UTC

- `capture_if_needed()` checks whether a snapshot exists using `date.today()` (local timezone).
- New snapshots are stored with `snapshot_date` derived from `datetime.now(timezone.utc).date()` (UTC date).
- Around timezone day boundaries, this mismatch can cause unexpected recaptures or skips.

**Recommendation:** Use a single timezone model end-to-end (preferably UTC) for both lookup and persistence.

### 2) Medium — Automatic capture occurs on page GET (`/`)

- Visiting `/` may perform remote scraping before rendering the page.
- This is documented behavior, but operationally it may cause slow page loads and user-visible transient errors when the remote site is unavailable.

**Recommendation:** Move capture to a scheduled/background job and keep GET handlers read-only.

### 3) Low — Metrics extraction is brittle to wording/layout changes

- Parsing depends on regex label matching over flattened page text and fixed proximity windows.
- If front-page text changes, extraction may fail or drift.

**Recommendation:** Add lightweight tests using representative saved HTML fixtures.

---

## Checks performed

- Inspected commit and changed files associated with PR #1 in local repository state.
- Performed syntax sanity check.

### Commands run

- `git branch -vv`
- `git log --oneline --decorate -5`
- `git show --name-only --oneline cae6a36`
- `python -m py_compile app.py`
