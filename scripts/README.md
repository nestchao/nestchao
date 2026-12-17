# Profile cards

Every image on the profile is a hand-built SVG, drawn by one script with the
standard library only, so the look stays consistent without depending on a
third-party card service.

```bash
GITHUB_TOKEN="$(gh auth token)" python scripts/generate_profile.py   # fetch + render
python scripts/generate_profile.py --render-only                     # render from the cache
```

## What it pulls

| Number | Source |
| --- | --- |
| Installs | Sum of release asset downloads across every public, non-fork repository |
| Stars | Sum of stargazers across the same repositories |
| Profile views | The [komarev](https://github.com/antonkomarev/github-profile-views-counter) counter whose badge sits in the README footer |
| Commits, streaks, heatmap | The contribution calendar from the GraphQL API (last 12 months) |
| Per-project languages | Language bytes from the GitHub API |

Everything is cached in `assets/data/profile.json`. If a request fails, the
last known value is kept rather than drawn as zero.

## What it draws

`assets/cards/` gets a desktop and a mobile version of each card:

- `header-*` — name, tagline, focus areas
- `impact-*` — installs, stars, profile views, and installs per featured project
- `activity-*` — commits, contributions, current and longest streak, and a
  contribution heatmap with the current streak in blue
- `repo-<slug>-*` — one card per featured project: stats, languages, and a
  "How it works" diagram of what the project does

## Changing the content

Edit the block at the top of `generate_profile.py`:

- `NAME`, `TAGLINE`, `FOCUS` for the header
- `FEATURED` for which repositories get a card, with their title, category,
  one-line description, tags, and the `flow` steps and `note` drawn in the
  "How it works" diagram

Colours live in `C` and `GRAYS`. The GitHub Action in
`.github/workflows/profile.yml` reruns the script daily and commits the result.
