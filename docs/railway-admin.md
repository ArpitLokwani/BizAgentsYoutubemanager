# Railway admin storage

The backend stores accounts, billing and analytics in SQLite. It creates the
database on first startup. Existing records remain in place on subsequent starts
when the same database file is available.

Attach a persistent Railway volume to the backend at `/app/data` before
collecting production data. Railway supplies `RAILWAY_VOLUME_MOUNT_PATH`.
The default file is `gynee_admin.db` at the volume root. An explicit
`GYNEE_ADMIN_DB_PATH` takes precedence and should point inside that volume.
Keep the same mount and file path across deployments. Use a single replica.

Without a volume, the app starts with local storage under `/app/data` and logs
a warning on Railway. A replacement container may lose those records.
Attaching a new volume does not copy files from the old container.

The backend does not use `FIREBASE_SERVICE_ACCOUNT_JSON`. Firebase sign-in
and existing browser profile storage remain separate from admin storage.

Each signed-in account without an active plan may create its first video free.
The verified Firebase UID identifies the account across devices and channels.
Manual and scheduled generation share the allowance. A completed video counts
even if YouTube upload later fails. Failed generation releases the reservation.
An existing video history prevents a second free video after a plan expires.
Keep this database on the same persistent volume to retain usage across deploys.

Run the storage and quota tests from the repository root with
`python -m unittest discover -s tests` after installing requirements.txt.
