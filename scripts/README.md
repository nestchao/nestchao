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
| Per-project charts | Weekly commits for the last 52 weeks, and language bytes |

Everything is cached in `assets/data/profile.json`. If a request fails, the
last known value is kept rather than drawn as zero.

## What it draws

`assets/cards/` gets a desktop and a mobile version of each card:

- `header-*` — name, tagline, focus areas
- `impact-*` — installs, stars, profile views, and installs by project
- `repo-<slug>-*` — one card per featured project

## Changing the content

Edit the block at the top of `generate_profile.py`:

- `NAME`, `TAGLINE`, `FOCUS` for the header
- `FEATURED` for which repositories get a card, with their title, category,
  one-line description and tags

Colours live in `C` and `GRAYS`. The GitHub Action in
`.github/workflows/profile.yml` reruns the script daily and commits the result.
