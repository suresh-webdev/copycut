# Commit & PR conventions (mandatory)

Every commit and PR title — by people or AI assistants — follows these rules. Versions are
computed from commit types by **semantic-release** when commits land on `main`
(`.releaserc.json`, `.github/workflows/release.yml`). A wrong type means a wrong version.

## 1. Format (Conventional Commits)

```
<type>(<optional-scope>)<optional !>: <subject>

<optional body: what and why>

<optional footer: BREAKING CHANGE: <description>>
```

- `type`: lowercase, from the table below. One type per commit.
- `scope`: lowercase area — `schema`, `api`, `renderer`, `analyzer`, `footage`, `exporter`,
  `assistant`, `media`, `templates`, `eval`, `android`, `infra`, `guardrails`, `deps`.
- Subject: imperative, lowercase ("add", not "Added"), no trailing period. Header ≤ 100 chars.

## 2. Type → version bump

| Type | Use when | Release |
|---|---|---|
| `fix:` | Bug fix, nothing new, nothing breaks | PATCH 1.4.0 → 1.4.1 |
| `feat:` | New capability; old behaviour still works | MINOR 1.4.1 → 1.5.0 |
| `feat!:` / `fix!:` / `BREAKING CHANGE:` footer | Clients must adapt: removed/renamed API, changed response shape, project-schema change old projects can't load without migration, new required env var | MAJOR 1.5.0 → 2.0.0 |
| `perf:` | Faster, same behaviour | PATCH |
| `revert:` | Reverts a commit | PATCH |
| `refactor:` `chore:` `docs:` `test:` `ci:` `build:` `style:` | No behaviour change | none |

- Pick the type by the **effect on users / API consumers**, not diff size.
- Never hide a breaking change behind `feat:`/`fix:` — mark it with `!`.
- Don't use `feat:` for internal-only work (refactors, scripts, tests).
- Schema changes: bumping `schemaVersion` with a migration is `feat`; without a migration it is `feat!`.

## 3. Examples

```
fix(renderer): keep text inside the safe area on 9:16
feat(api): add project duplication endpoint
feat(schema)!: rename slot.source.in/out to inMs/outMs
chore(deps): upgrade remotion to 4.0.540
```

## 4. Branches and merging

- Pushing directly to `main` is allowed. Every commit still has to follow these rules, since each
  push to `main` can cut a release. The `pre-push` hook re-checks them.
- A branch + PR is optional, for larger work. With a squash merge the PR title becomes the commit
  message, so it must follow these rules too.
- Many commits since the last tag still produce **one** release with the highest bump.

## 5. Never

- Never create version tags or bump versions by hand — semantic-release owns them.
- Never use `--no-verify`.

## 6. Enforcement

- `make hooks` → `.githooks/`: `commit-msg` rejects bad messages, `pre-push` re-checks every
  unpushed commit, `pre-commit` runs guardrails + ruff.
- Claude Code: `.claude/hooks/check-commit-msg.py` blocks non-conforming `git commit` commands.
- Both use the one validator: `.githooks/check_commit_message.py`.
