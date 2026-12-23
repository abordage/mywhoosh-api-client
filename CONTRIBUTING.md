# Contributing

## Setup and checks

```bash
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run mypy
uv run pytest --cov
```

Coverage stays at 90% or more. CI also checks that the installed package
is type-complete (`pyright --verifytypes mywhoosh_api_client --ignoreexternal`),
and checks the workflows with `actionlint` and `zizmor`.

macOS tests run only when CI is started by hand (Actions, CI, Run workflow),
because the GitHub queue for macOS arm64 runners is long.

## Pull requests

- One topic per pull request, from a branch named after its type: `feat/login`,
  `fix/token-mode`, `ci/release`.
- Fill the pull request description from the template. Do not delete a section
  whose value is `None`.
- `main` is merged by squash only. The squash commit title is the pull request
  title plus `(#N)`, and the squash commit body is empty, except for a breaking
  change. For a breaking change the body is one `BREAKING CHANGE:` line with
  the call replacement. The description stays in the pull request. The title
  decides the release. CI checks the title.
- Mark a breaking change with `!` in the title, for example `feat!: ...`.
  Put the same `BREAKING CHANGE:` line in the pull request description.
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

The repository allows squash merges only and leaves the squash commit body
empty by default:

```bash
gh api --method PATCH repos/abordage/mywhoosh-api-client \
  --field allow_squash_merge=true \
  --field allow_merge_commit=false \
  --field allow_rebase_merge=false \
  --raw-field squash_merge_commit_title=PR_TITLE \
  --raw-field squash_merge_commit_message=BLANK
```

For a breaking change, pass the `BREAKING CHANGE:` line at merge:

```bash
gh pr merge N --squash --body "BREAKING CHANGE: ..."
```

## Releases

Start the Release workflow by hand on `main`.
It writes the next version into `pyproject.toml` and `uv.lock`, updates
`CHANGELOG.md` and opens a pull request titled `chore(release): prepare X.Y.Z`.
The changelog is built from `templates/CHANGELOG.md.j2`. `BREAKING CHANGE:`
lines go into the Breaking Changes section.
GitHub holds the checks on that pull request until a maintainer selects
Approve workflows to run. After the squash merge, the same workflow tags
`vX.Y.Z`, publishes the GitHub release as a draft with `uv.lock`, then
publishes the draft. A later job builds that tag and, after approval,
publishes it to PyPI. Do not edit the version or the changelog by hand.

The `main` ruleset requires a pull request to be up to date before merge.
If a release pull request is behind `main`, do not update it with Update
branch. Close it, delete the `chore/release-X.Y.Z` branch, and start the
Release workflow again.

Write permission in GitHub Actions belongs only to the Release jobs that open
the release pull request and that create the tag and the GitHub release.

## Secrets

Do not commit passwords, tokens, email addresses, or recorded API responses that
still contain personal data.
