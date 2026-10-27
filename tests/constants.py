import secrets

# Generated fresh on every test run, so no password literal lives in the repo.
PASSWORD = secrets.token_urlsafe(12)
WRONG_PASSWORD = secrets.token_urlsafe(12)
SHORT_PASSWORD = "x" * 3  # below the 8-character minimum
