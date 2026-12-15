# Gynee admin storage

The backend uses the default Firestore database in FIREBASE_PROJECT_ID. It stores
accounts, plans, payments, payment intents, activity, Shorts and traffic under
`gyneeAdmin/v1`. The browser continues to use `gyneeUsers` for editable profiles.
There is no automatic purge of historical admin records. Login throttling and
temporary quota reservations have separate lifecycles. Scheduled jobs and YouTube
OAuth files still use the existing local storage.

## Start with an empty admin database

The backend creates documents on first use. No import or manual collection setup
is needed. Existing Firebase sign-ins and editable profiles remain available.
Users start on Free when they first sign in. Previous SQLite subscriptions,
disabled flags, payments and analytics do not carry over. Startup never clears
Firestore records.

1. Review the project's Firestore rules. No client, including a signed-in user,
   should have read or write access to `/gyneeAdmin/{path=**}`. Check overlapping
   wildcard grants because a deny rule cannot override an allow. Preserve the
   existing rules for other apps sharing this project.
2. Grant the backend service account Cloud Datastore User access to the database.
   Set FIREBASE_PROJECT_ID to brandlinker-8fadd. Configure Application Default
   Credentials or store the full service account JSON as the Railway secret
   FIREBASE_SERVICE_ACCOUNT_JSON. Keep secrets out of Git and frontend files.
   Never set FIRESTORE_EMULATOR_HOST on Railway.
3. Deploy the backend on Railway. Startup checks Firestore access and fails if
   credentials are missing or invalid. Verify the first sign-in creates one
   Free account and check that it remains visible after restarting the backend.

## Local integration tests

Install requirements.txt and start the Firestore emulator on localhost port 8781.
Run the following command from the repository root. Tests use isolated demo projects.

```sh
FIRESTORE_EMULATOR_HOST=127.0.0.1:8781 python -m unittest discover -s tests -p test_admin_storage.py
```
