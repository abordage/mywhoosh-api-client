# Contributing

## Setup and checks

```bash
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run mypy
uv run pytest --cov
```

Coverage stays at 90% or more.

## Pull requests

- One topic per pull request, from a branch named after its type: `feat/login`,
  `fix/token-mode`, `ci/release`.
- `main` is merged by squash only. The squash commit title is the pull request
  title plus `(#N)`, and the squash commit body is empty. The description stays
  in the pull request. The title decides the release. CI checks the title.
- Mark a breaking change only with `!` in the title, for example `feat!: ...`.
  `BREAKING CHANGE:` in the pull request description does not affect the
  release.
- Do not write the CI skip marker in the pull request title.
- Do not force-push a branch under review; add commits instead.

## Commit messages

[Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/):
`<type>(<scope>): <subject>`. The subject is imperative, starts with a lowercase
letter and has no trailing period.

| Type       | For                               | Release |
| ---------- | --------------------------------- | ------- |
| `feat`     | new behaviour                     | minor   |
| `fix`      | a bug                             | patch   |
| `perf`     | faster or lighter, same behaviour | patch   |
| `refactor` | structure, same behaviour         | none    |
| `test`     | tests only                        | none    |
| `docs`     | documentation only                | none    |
| `build`    | packaging and dependencies        | none    |
| `ci`       | workflows                         | none    |
| `chore`    | anything else                     | none    |
| `revert`   | reverting an earlier change       | none    |

`!` after the type (`feat!:`) marks a breaking change: a minor release while the
version is 0.x, a major release from 1.0.0.

## Repository settings

When the GitHub repository is created, allow squash merges only and leave the
squash commit body empty:

```bash
gh api --method PATCH repos/abordage/mywhoosh-api-client \
  --field allow_squash_merge=true \
  --field allow_merge_commit=false \
  --field allow_rebase_merge=false \
  --raw-field squash_merge_commit_title=PR_TITLE \
  --raw-field squash_merge_commit_message=BLANK
```

## Releases

Until the first public release, the Release workflow runs only when started by
hand. It reads the commit titles since the last tag, writes the next version
into `pyproject.toml` and `uv.lock`, updates `CHANGELOG.md`, tags `vX.Y.Z` and
creates the GitHub release. A later job builds that tag and, after approval,
publishes it to PyPI. Do not edit the version or the changelog by hand.

## Secrets

Do not commit passwords, tokens, email addresses, or recorded API responses that
still contain personal data.
