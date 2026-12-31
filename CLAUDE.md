# Discord bot

See `README.md` for features, setup and project layout.

## Running the tests

First time only:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

Then, from the project root:

```bash
.venv/bin/python -m pytest                              # everything
.venv/bin/python -m pytest tests/services/test_steam.py  # one file
```

- Discord, Google and Steam calls are mocked, so no `.env` or tokens are needed.
- The PostgreSQL tests are skipped unless `TEST_DATABASE_URL` is set. They wipe
  the database they use, so never point it at the bot's real one.

## Git rules

- Always work on a new branch. Never commit or push to `main`.
- Run the tests before pushing.
- Do not add Claude attribution to commits (no `Co-Authored-By` or
  "Generated with Claude Code" lines).
