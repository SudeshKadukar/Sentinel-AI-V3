"""Read and update private Vercel Blob records through the Blob SDK."""

import base64
import json
from pathlib import Path
import sqlite3
import subprocess
import time
from contextlib import closing


BRIDGE = Path(__file__).with_name("blob-store.mjs")
DATABASE = "incidents.sqlite3"


class CloudStorageError(RuntimeError):
    pass


class ConcurrentWrite(CloudStorageError):
    pass


class CloudHistory:
    def __init__(self, prefix, initialize_schema):
        self.prefix = prefix
        self.initialize_schema = initialize_schema

    def blob(self, operation, name, **fields):
        args = {"operation": operation, "path": f"{self.prefix}/{name}", **fields}
        try:
            process = subprocess.run(
                ["node", str(BRIDGE)],
                input=json.dumps(args),
                text=True,
                capture_output=True,
                check=True,
                timeout=18,
            )
            reply = json.loads(process.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise CloudStorageError("Could not reach the incident store") from exc
        if reply.get("conflict"):
            raise ConcurrentWrite("Incident store was updated concurrently")
        if reply.get("error"):
            raise CloudStorageError("Private incident storage rejected the request")
        return reply

    def query(self, operation, *, write=False):
        attempts = 4 if write else 1
        for attempt in range(attempts):
            stored = self.blob("read", DATABASE)
            with closing(sqlite3.connect(":memory:")) as db:
                db.row_factory = sqlite3.Row
                if not stored.get("missing"):
                    if not stored.get("etag"):
                        raise CloudStorageError("Incident data is missing its storage revision")
                    db.deserialize(base64.b64decode(stored["data"]))
                self.initialize_schema(db)
                initial_changes = db.total_changes
                with db:
                    result = operation(db)
                if not write or initial_changes == db.total_changes:
                    return result
                data = base64.b64encode(db.serialize()).decode("ascii")
            try:
                self.blob(
                    "write",
                    DATABASE,
                    data=data,
                    contentType="application/vnd.sqlite3",
                    etag=stored.get("etag"),
                )
                return result
            except ConcurrentWrite:
                if attempt + 1 == attempts:
                    raise
                time.sleep(0.04 * (attempt + 1))

    def ensure_ready(self):
        if not self.blob("read", DATABASE).get("missing"):
            return
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            self.initialize_schema(db)
            empty_db = base64.b64encode(db.serialize()).decode("ascii")
        try:
            self.blob("write", DATABASE, data=empty_db, contentType="application/vnd.sqlite3")
        except ConcurrentWrite:
            # Another function instance already created the shared database.
            return

    def save_evidence(self, name, photo):
        self.blob(
            "write",
            f"evidence/{name}",
            data=base64.b64encode(photo).decode("ascii"),
            contentType="image/jpeg",
        )

    def read_evidence(self, name):
        photo = self.blob("read", f"evidence/{name}")
        return None if photo.get("missing") else base64.b64decode(photo["data"])
