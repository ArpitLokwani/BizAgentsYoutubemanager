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

Run the storage test from the repository root with
`python -m unittest discover -s tests -p test_admin_storage.py`.
