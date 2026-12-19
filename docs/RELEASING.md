# Releasing Kadvora Project Manager

## Repository profile

Use the following copy for the GitHub **About** section when the project owner approves the public launch.

**Description**

> Coordinate AI coding agents from a local CLI, MCP server and pixel art office. Run tasks in parallel Git worktrees, track costs and review diffs before merging.

**Topics**

```text
ai-agents, agent-orchestration, coding-agents, mcp-server, git-worktree, kanban, local-first, developer-tools, codex, claude-code, opencode, antigravity, python, react
```

**Social preview**

![Kadvora Project Manager with its pixel art director and development team](assets/github-social-preview.png)

Use [the 1280 × 640 PNG](assets/github-social-preview.png) for the [repository preview](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/customizing-your-repositorys-social-media-preview). To refresh the graphic, serve the repository locally on loopback and open [the source layout](social-preview.html) with the repository structure intact. Wait for Bricolage Grotesque, Inter and the demo screenshot to load. At 1× scale, capture a 1280 × 640 viewport for the GitHub preview and a 1200 × 630 viewport for [the dashboard sharing image](../frontend/public/og-image-1200x630.png). Keep each PNG below 1 MB and rebuild the dashboard and demo after replacing the images.

**Website**

Leave the website blank until the public demo works in a signed-out browser. Use the URL returned by the Pages deployment after verifying it.

## Before making the repository public

- [ ] Select the release commit. Confirm that the intended changes are committed and that [CI](../.github/workflows/ci.yml) passed for that exact commit.
- [ ] Check the files, Git history, author email addresses, screenshots and public-facing issue or PR content for information that should stay private. Use demo projects for screenshots.
- [ ] Run the [verification checklist](../CONTRIBUTING.md#verification-checklist-required-before-opening-a-pr). Try the [quick start](../README.md#quick-start) from a clean Linux or WSL2 environment and record the versions used.
- [ ] Exercise the local demo without credentials. Verify the task board, a failed task and a simulated merge. Check English and Spanish on desktop and mobile.
- [ ] Review the [security policy](../SECURITY.md), including the private reporting channel and the availability of maintainers. Confirm who will monitor incoming reports.
- [ ] Check the version in `pyproject.toml`, `backend/src/kadvora_pm/__init__.py`, `frontend/package.json` and the lockfiles. Draft the release notes using the version that actually passed verification.
- [ ] Obtain explicit approval from the project owner before changing visibility or publishing the demo or release.

## Launch sequence

1. Make the approved repository public. Check the README, license and contributor links while signed out. Check [private vulnerability reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately) and verify that the private form opens for a non-maintainer before inviting reports. Do not submit a test report.
2. Apply the profile above and upload the social preview. While signed in, check the [issue chooser](https://github.com/kadvora/kadvora-project-manager/issues/new/choose) and PR template on the default branch without submitting test posts.
3. If the demo is approved, select GitHub Actions as the Pages source and run [Deploy Interactive Demo](../.github/workflows/pages.yml) from the reviewed `main` commit. A visibility change alone does not trigger this workflow. Its manual trigger also permits deployment while the repository is private. Once public, pushes to `main` that touch `frontend/` or the Pages workflow trigger a deployment.
4. Confirm the demo loads at its published path, uses fictional projects and makes no requests to a local PM backend. Only then add the verified URL to the website field and README. Keep the local demo instructions available.
5. Tag the reviewed commit as `vX.Y.Z`. Review the draft, then publish the GitHub release. Check the tag, source archive links and release notes from a signed-out browser.

If the hosted demo fails, keep the local demo link and leave the hosted URL out of the profile until the deployment is verified.

## First release notes

Use the following draft for the first public version. Add the tested versions and any known limitations from the release checks.

> Run multiple coding agents from one local workspace. Follow active tasks in the 2D office, compare provider costs and review changes on the Kanban board before merging.
>
> - Delegate through the CLI or MCP and keep parallel edits in separate Git worktrees.
> - Follow events, inspect partial results and retry failed runs with their diagnostic history.
> - Explore a simulated project in English or Spanish without signing in to an AI provider.
>
> Start with the [local demo](https://github.com/kadvora/kadvora-project-manager#try-the-local-demo) or follow the [setup guide](https://github.com/kadvora/kadvora-project-manager#quick-start) on Linux or WSL2. Review [provider permissions](https://github.com/kadvora/kadvora-project-manager/blob/main/SECURITY.md#provider-permissions) before delegating real work.

For later releases, [GitHub's generated notes](https://docs.github.com/en/repositories/releasing-projects-on-github/automatically-generated-release-notes) use the [category configuration](../.github/release.yml). Apply labels to merged pull requests, then add a short user-facing summary, upgrade steps and any changes to permissions or costs. Check direct commits separately.
