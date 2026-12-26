# Contributing

These rules apply to everyone, including the AI agents that help build Blindspot. The CI checks enforce them, so a pull request that breaks them cannot merge.

## Tickets, branches, commits and pull requests

Every change starts with a ticket on the [BLI board](https://brianbaggs.atlassian.net/jira/software/projects/BLI/boards/38).

| What                     | Rule                                                               | Example                                |
| ------------------------ | ------------------------------------------------------------------ | -------------------------------------- |
| Branch                   | The ticket key, then lower-case words joined by hyphens            | `BLI-12-app-shell`                     |
| Commit message           | **One line** that starts with the ticket key. No body, no trailers | `BLI-12 Add the app shell`             |
| Pull request title       | Starts with the same ticket key                                    | `BLI-12 Add the app shell`             |
| Pull request description | Starts with the attribution comment from the template              | see `.github/pull_request_template.md` |

Pull requests are **one linear stack**: every branch is cut from the head of the previous pull request, and its base is that pull request (the first is based on `master`). There is never a second stack, a branch is never merged into another, and nothing is dropped, so the whole stack merges cleanly, bottom-up, once CI is green. A new pull request goes on top of the current tip.

A branch is pushed, and its pull request opened, only once the pull request below it is green. A fix to a lower pull request is therefore made on that branch first (one new commit with its ticket key, pushed normally), and any branches above it that have not been pushed yet are rebased onto the fixed branch with `git rebase --onto <fixed branch> <its old head> <higher branch>`. Never cherry-pick a fix up the stack, merge a base into a head (no merge commits) or force-push a pushed branch. A pull request carries only commits with its own ticket key.

The `PR hygiene` workflow checks the title, the branch and every commit message (one line, starting with a ticket key, at least one with the pull request's own). Dependency update pull requests from Dependabot use the dependency ticket (BLI-23).

## What must pass before a pull request merges

- The `CI gate` check, which summarizes every job in [CI](ci.md).
- The `CodeQL gate` check and the `Workflow security` check.
- SonarQube's quality gate with no open issues (added with the SonarQube ticket, BLI-2).
- Every comment from GitHub Advanced Security resolved.

Coverage rules: pytest and Vitest stay at 100% (the build fails below 95%); Playwright must stay above 80%, aiming for 90% and more.

## Releases

The version is in four files that must agree: `backend/pyproject.toml`, `backend/uv.lock` (the `blindspot` entry), `frontend/package.json` and `frontend/package-lock.json` (twice). `backend/app/tools/images.lock.json` carries it too. `CHANGELOG.md` holds what changed, newest first, in the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) style: add each user-visible change under `## [Unreleased]` in the pull request that makes it.

To release version `x.y.z`:

1. In one pull request, rename `Unreleased` to `## [x.y.z] - YYYY-MM-DD` (and add a new empty `Unreleased` above it), bump the four version files, and update the links at the bottom of the changelog.
2. Merge it, then publish a GitHub release tagged `vx.y.z` from `master` (mark it as a pre-release when the version has a suffix such as `-rc.1`).
3. The `Release` workflow checks the tag, the version files and the changelog agree, then builds, scans and smoke tests the image for amd64 and arm64 and publishes it to the GitHub Container Registry.

`make check-versions` runs the same agreement check, and CI runs it on every pull request, so the files cannot drift apart.

## Before you push

```sh
make lint   # every linter and type checker
make test   # every test
make audit  # known-vulnerable dependencies
```

`make` on its own lists every command. Most commands skip a part of the project that does not exist yet, so they work from the first commit.

## Writing a dialog

Every dialog needs a name a screen reader can say, so give its `v-dialog` an `aria-label` equal to its title (`FormDialog` does this for you). Headings inside a dialog start at `h2`, because the title is not a heading. `frontend/e2e/dialogs.spec.ts` opens a dialog of each kind in both themes and runs axe on it; a new kind of dialog adds a case there.
