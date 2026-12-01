# Versions and releases

How versions are numbered, what git *tags* are, and how a release is published.

> **Status:** the manual flow (steps 1 to 5) works today. The GitHub Actions workflow that reacts to the tag and deploys on its own arrives in phase 2 (see [Automation](#automation-phase-2)).

## 1. What a tag is

A **tag** is a named label (for example `v1.1.0`) attached to **one specific commit** in the history.

| | Branch (`main`) | Tag (`v1.1.0`) |
|---|---|---|
| What it is | A pointer that **moves forward** with every new commit | A pointer that **never moves** |
| Used for | Work in progress | Marking "this was version X" |
| Changes over time? | Yes | No (by convention) |

So a year from now, `git checkout v1.1.0` returns exactly the code that was published as 1.1.0, even if `main` is far ahead.

Things that commonly cause confusion:

- **A tag is not a file.** It does not show up in the project folder; it lives inside the git repository.
- **A plain `git push` does not send tags.** Push them explicitly: `git push origin v1.1.0`.
- **Use annotated tags** (`-a`): they record the author, date and a message. "Lightweight" tags (without `-a`) are just a name.
- **On GitHub** they appear under *Code → Tags* and back the *Releases* (the page with notes and downloads for each version).
- **They can trigger automation.** That is what we use: a workflow with `on: push: tags: ["v*.*.*"]` runs when someone pushes a tag starting with `v` (see phase 2). Merging into `main` does **not** publish anything; only the tag does.

## 2. Numbering: Semantic Versioning (`MAJOR.MINOR.PATCH`)

| Bump | When | Example |
|---|---|---|
| **MAJOR** (`2.0.0`) | Breaking change: the API contract changes (`/api/v2`) or a migration forces clients (for example the mobile app) to update | Removing a field from a response |
| **MINOR** (`1.1.0`) | New feature, backwards compatible | "Recurring expense suggestions" |
| **PATCH** (`1.0.1`) | Bug fix, no new feature | Fixing a rounding error |

Rules of thumb:

- Versions only go up. A number is never reused.
- When MINOR goes up, PATCH resets to 0 (`1.1.3` → `1.2.0`). When MAJOR goes up, both reset to 0.
- `0.x` versions meant "not in production yet". The first production version is **`1.0.0`**.
- Three different things that do not have to match: the **application version** (`1.2.0`), the **API version** (`/api/v1`, only changes on breaking changes) and the **database schema** (the Alembic revisions).

## 3. Where the version lives

| Place | What it is | Who updates it |
|---|---|---|
| Git tag `v1.1.0` | **Source of truth** for what was published | You, at the end (step 4) |
| `backend/pyproject.toml` → `version` | Backend version. Read at runtime by `/health` and the OpenAPI spec | Release PR |
| `frontend/package.json` and `package-lock.json` → `version` | Frontend version. Shown at the bottom of the sidebar | Release PR |
| Docker images `...-api:1.1.0` and `...-web:1.1.0` | What runs on the server (phase 2) | Automatic |

The numbers in the first three places must equal the tag (without the `v`). Phase 2 adds a check that **fails the deploy** if they do not.

To see what is running in production:

```bash
curl https://<your-domain>/health
# {"status":"ok","version":"1.1.0","commit":"a1b2c3d"}
```

## 4. How to publish a version

Example: from `1.0.0` to `1.1.0`.

1. **Pick the number** using the table in section 2.
2. **Release PR** (title "Release 1.1.0") that only changes the version numbers:
   ```bash
   git switch -c release/1.1.0
   cd frontend && npm version 1.1.0 --no-git-tag-version   # updates package.json and package-lock.json
   ```
   and edit `version = "1.1.0"` in `backend/pyproject.toml` by hand. `--no-git-tag-version` matters: without it `npm` creates a commit and a tag on its own.
3. **Merge** the PR into `main`.
4. **Create and push the tag** from the updated `main`:
   ```bash
   git switch main && git pull
   git tag -a v1.1.0 -m "Release 1.1.0"
   git push origin v1.1.0
   ```
5. **Verify** with the `curl` from section 3.

Useful commands:

```bash
git tag --list                  # all tags
git show v1.0.0                 # what the tag points to (author, date, commit)
git checkout v1.0.0             # look at the code of that version (detached HEAD)
git tag -d v1.1.0               # delete a local tag (not yet pushed)
```

**Golden rule: never change a tag that has been pushed.** If a version shipped with a bug, do not delete or move the tag: fix it and publish `1.1.1`. Anyone who already deployed the old tag would otherwise hold different code from what the tag says.

## 5. Rolling back

If `1.1.0` goes wrong, run the previous version again on the server: set `APP_TAG=1.0.0` in `deploy/.env` and run `docker compose -f docker-compose.prod.yml up -d`.

Be careful: Alembic migrations are **not undone** by a rollback. Therefore:

- Write migrations that stay compatible with the previous application version (first add columns, remove the old ones only in a later release).
- Before a release with a destructive migration, take a manual backup (see [DEPLOY.md](DEPLOY.md#9-manual-backup-until-phase-3)).

## Automation (phase 2)

Once phase 2 is done, step 4 triggers the following on its own:

1. check that the tag matches the versions in `pyproject.toml` and `package.json`;
2. run the tests;
3. build the `arm64` images and publish them to the GitHub Container Registry with the tags `1.1.0` and `latest`;
4. connect to the server over SSH and update the stack;
5. create the GitHub *Release* with notes generated from the merged PRs.
