# Goal Graph Tracker

[日本語はこちら](README.jp.md)

**Keep Claude Code moving toward one goal across sessions and worktrees.**

Goal Graph Tracker is a self-hosted tool built for Claude Code running inside [herdr](https://herdr.dev/tui/docs/). Use `/gg-ship` to turn a project outcome into verifiable milestones, coordinate work in herdr, and pick up where a previous session left off. PostgreSQL stores the shared plan and progress.

## What you can do

- **Define what done looks like.** Set a Root Goal with success criteria, then break it into Mini Goals you can verify individually.
- **See what can move forward.** Track dependencies so Claude Code can identify which Mini Goals are ready and which are blocked.
- **Coordinate work in herdr.** Use `/gg-ship` from a Claude Code session in a herdr pane to delegate Mini Goals to child sessions working in separate Git worktrees.
- **Pick up where you left off.** Record decisions, blockers, and verification results in a project timeline. Run `/gg-view` for a read-only overview of the Root Goal and its Mini Goals.
- **Keep work connected to GitHub.** Link existing Issues to Mini Goals and keep Issue discussions in GitHub.

## Get started

1. Set up PostgreSQL and install `gg`, `/gg-ship`, and `/gg-view` using the [deployment guide (Japanese)](docs/deployment.md).
2. Add a `.goalgraph.toml` with a `project_id` at the root of the Git repository you want to work on.
3. From that repository, launch `claude` in a herdr pane. Run `/gg-ship` and describe the outcome you want to ship.

For example, ask `/gg-ship` to get a new developer from a fresh clone to a passing smoke test. Review the proposed Root Goal and Mini Goals before work begins, then check progress with `/gg-view`.
