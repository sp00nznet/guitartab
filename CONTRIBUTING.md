# Contributing

Bug reports and fixes are welcome. Open an issue first for anything bigger than a fix, so we can
agree on the approach before you spend time on it.

## Reporting a wrong tab

Say what you recorded or imported (a link to the song is fine; please don't attach copyrighted
audio), what the tab shows, and what it should be. A screenshot of the play-along view at the
spot helps. Tabs are machine transcriptions and some mistakes are expected
([docs/accuracy.md](docs/accuracy.md)), but a pattern of the same mistake is worth a report.

## Changing the code

1. Set up from source (README, "From source, step by step").
2. Make the change. Keep to the style around it; `ruff check .` must pass.
3. Run `python test_tabgen.py`. If you touched `tabgen.py`, also run the accuracy harness
   (`python harness.py fetch`, then `python harness.py run`): it fails if any figure drops below
   `harness/baseline.json`. A change that makes tabs better should show it there.
4. Update the docs the change touches (README, `docs/`, `CHANGELOG.md` under Unreleased).
5. Open a pull request. CI runs the lint and the self-check.

## Licensing

guitartab is MIT. By contributing you agree your contribution is MIT too. Don't paste code from
GPL or other copyleft projects, or from anywhere without a licence that allows it; say where any
borrowed code or data comes from, and add it to NOTICE.
