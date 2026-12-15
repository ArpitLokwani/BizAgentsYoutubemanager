# Gynee admin storage

The backend uses the default Firestore database in FIREBASE_PROJECT_ID. It stores
accounts, plans, payments, payment intents, activity, Shorts and traffic under
`gyneeAdmin/v1`. The browser continues to use `gyneeUsers` for editable profiles.
There is no automatic purge of historical admin records. Login throttling and
temporary quota reservations have separate lifecycles. Scheduled jobs and YouTube
OAuth files still use the existing local storage.

## Production cutover

1. Before replacing the running Railway container, pause new writes and drain
   active jobs. Use SQLite's backup API on the running instance to copy
   GYNEE_ADMIN_DB_PATH (default /app/data/gynee_admin.db) to a private backup.
   Download it to secure storage outside the repository. Retain the backup.
   If the old container has already been replaced, look for a previous backup.
2. Review the project's Firestore rules. No client, including a signed-in user,
   should have read or write access to `/gyneeAdmin/{path=**}`. Check overlapping
   wildcard grants because a deny rule cannot override an allow. Preserve the
   existing rules for other apps sharing this project.
3. Grant the backend service account Cloud Datastore User access to the database.
   Set FIREBASE_PROJECT_ID to brandlinker-8fadd. Configure Application Default
   Credentials or store the full service account JSON as the Railway secret
   FIREBASE_SERVICE_ACCOUNT_JSON. Keep secrets out of Git and frontend files.
   Never set FIRESTORE_EMULATOR_HOST on Railway.
4. Install requirements.txt. On a trusted machine, export the project ID and
   credentials in the shell. Run these commands from the project root using
   the same frozen backup. The first command only reports local row counts.

   ```sh
   python -m services.migrate_admin /secure/gynee_admin.db
   python -m services.migrate_admin /secure/gynee_admin.db --apply
   ```

   The importer creates missing documents only. Review conflicts manually before
   switching traffic. Repeating the same import is safe. Numeric history IDs
   belong to one SQLite database, so reconcile separate backups before import.
   Temporary reservations and login failures are excluded.
5. Compare counts, paid plans, disabled accounts and usage with the backup.
   Deploy the backend, verify sign-in and the admin dashboard, then resume
   writes. Railway startup checks Firestore access. There is no SQLite fallback.
   Enable managed Firestore backups for recovery from accidental changes.

## Local integration tests

Install requirements.txt and start the Firestore emulator on localhost port 8781.
Run the following command from the repository root. Tests use isolated demo projects.

```sh
FIRESTORE_EMULATOR_HOST=127.0.0.1:8781 python -m unittest discover -s tests -p test_admin_storage.py
```
