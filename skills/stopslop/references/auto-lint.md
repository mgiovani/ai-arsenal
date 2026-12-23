# Lint every edit

`scripts/lint_edit.py` runs after an agent edits a file and hands the findings back to that agent. `<skill-dir>` below is this skill's directory.

## Which agents

- Claude Code with the `cc-arsenal` or `cc-arsenal-review` plugin: already on. Do not run the setup script too, or each edit is linted twice.
- Claude Code without the plugin, and Codex: run the setup script.
- Any other agent: instruction only, see below.

## Set it up

1. Check `stopslop --version`. If it is missing, follow `install.md`. The hook stays silent without the binary.
2. Ask which scope the user wants:
   - `user`: every project on this machine.
   - `project`: committed, so the team gets it. The skill must be installed inside the project.
   - `local`: this project only, not committed. Claude Code only.
3. Preview the change:

   ```bash
   python3 <skill-dir>/scripts/setup_hooks.py --agent claude --scope user
   ```

   Use `--agent codex` for Codex, and `--project <path>` when not in the project root.
   Then stop: show the diff, ask whether to write it, and end your turn. The request to set up the hook is not approval of this diff, because the file may hold hooks for other tools.
4. After the user says yes to the diff, run the same command with `--apply`. It backs up the config file, keeps every other hook, and does nothing if the hook is already there.
5. In Codex, ask the user to run `/hooks` and approve the hook. Codex skips it until then. Its `apply_patch` edits match `Edit|Write`, per the Codex hooks documentation.

Remove it with `--uninstall`, which also previews until `--apply`.

## What the hook does

- Lints the whole file with the project's own `stopslop.toml`, so older findings can show up next to new ones. Fix only what your edit introduced.
- Says nothing about files that are clean, unsupported, git-ignored or outside a git repository.
- Misses files changed by shell commands. Run `stopslop --changed` before finishing work that used them.
- Needs `python3` and `git`. Windows is not supported.
- Tested live in Claude Code on macOS, for the main agent and a subagent. Codex 0.178 loads the hook, but a live Codex edit is not tested yet, and its documentation does not say whether subagent edits trigger it. Tell Codex users this.

## Other agents

Offer to add this line to the project's `AGENTS.md`, or the agent's own rules file, and say that it is an instruction the agent may skip:

```markdown
After editing a file, run `stopslop <file>` and fix the findings your edit introduced.
```
