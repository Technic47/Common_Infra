# infa-backup: nightly copy of everything Infa holds (README "Backup"). Postgres 18 client tools from the same image as
# infa-postgres, rclone for the buckets and the NAS (its own SMB client: no mount, so a sleeping NAS can't stop the
# container from starting).
FROM rclone/rclone:1.75.2 AS rclone

FROM pgvector/pgvector:0.8.7-pg18-trixie
COPY --from=rclone /usr/local/bin/rclone /usr/local/bin/rclone
COPY backup.sh scheduler.sh /backup/
ENTRYPOINT ["/bin/bash", "/backup/scheduler.sh"]
