# Working on this repo

`README.md` is the overview and has a map of the code. What the site does is in
`docs/using-the-site.md`, how it works in `docs/how-it-works.md`, sources in
`docs/adding-sources.md` and deploying in `docs/deploying.md`. Decisions are in `docs/PLAN.md` (add a row for a new one).

## Branches

Pushing to `main` puts the site live at godosmth.com, and more than one agent may be
working at once. So nobody edits or commits in the main folder, which stays on `main`.

1. **Start** each task on its own branch in its own folder, from the latest `main`:

       git fetch origin
       git worktree add -b venue-sorting .claude/worktrees/venue-sorting origin/main

   Name the branch after the task. Work only in that folder, and leave other
   agents' folders and branches alone.
2. **Try it** there: `./run.sh test`, `node --check` on any changed `site/js/*.js`, and for
   page changes a look in a browser at desktop and phone widths. `.data/` isn't in git,
   so copy it in first (`cp -R <main folder>/.data .`); never point tests at the main
   folder's copy, which has real stars and hides. For the site on another port:
   `PORT=8123 ./scripts/serve.sh`.
3. **Open a pull request**: commit, `git push -u origin <branch>`, `gh pr create`. Say what
   changed and how it was checked. The repo is public: no personal details.
4. **Stop there.** Merging makes it live, so merge only when the user says to:
   `gh pr merge <number> --squash`. If `main` has moved and conflicts, merge
   `origin/main` into the branch, test again and push.
5. **After merging**, watch the "Test and deploy" run on `main`, check the live site, then
   tidy up from the main folder: `git pull --ff-only`, `git worktree remove <folder>`,
   `git branch -D <branch>` (a squash merge looks unmerged to git).

GitHub enforces this: `main` takes only pull requests whose `test` check passed.
