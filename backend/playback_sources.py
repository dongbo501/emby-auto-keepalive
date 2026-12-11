"""Portable header preferences observed on successful demo video reads."""

import hashlib
import json
import re

from fastapi import HTTPException

from .db import pack
from .headers import MASK, secret_value
from .profile_model import ClientHeaders, allowed

CAPACITY = 128
PORTABLE = {"accept", "accept-language"}


def player(record):
    client = record["client"]
    name = client.get("client", "").strip()
    version = client.get("version", "").strip()
    if not name:
        # Media requests carrying a URL token may have only a User-Agent.
        product = re.match(
            r"^([\w.+-]+)(?:/([\w.+-]+))?(?:\s|$)", record["headers"].get("user-agent", "")
        )
        if not product:
            return None
        name = product[1]
        version = version or product[2] or ""
    label = f"{name} {version}".strip()
    if not label.isprintable() or len(label) > 180 or MASK in label or secret_value(label):
        return None
    digest = hashlib.sha256(pack([name.casefold(), version.casefold()]).encode()).hexdigest()
    return "playback-" + digest[:40], label


def observe(db, record):
    if not (
        record.get("demo_media")
        and record["method"] == "GET"
        and record["status"] in (200, 206)
        and record["bytes_sent"] > 0
    ):
        return
    identity = player(record)
    if not identity:
        return
    source_id, name = identity
    headers = {
        k.lower(): v
        for k, v in record["headers"].items()
        if k.lower() in PORTABLE and allowed(k, v) and v.strip()
    }
    rows = db.rows("SELECT headers FROM playback_sources WHERE id=?", (source_id,))
    if rows:
        previous = json.loads(rows[0]["headers"])
        headers = previous | headers
        if headers == previous:
            return
    with db.transaction() as conn:
        if rows:
            conn.execute(
                "UPDATE playback_sources SET headers=? WHERE id=?", (pack(headers), source_id)
            )
        else:
            conn.execute(
                "INSERT INTO playback_sources(id,name,headers) VALUES(?,?,?)",
                (source_id, name, pack(headers)),
            )
            conn.execute(
                """DELETE FROM playback_sources WHERE rowid IN
                         (SELECT rowid FROM playback_sources ORDER BY rowid DESC LIMIT -1 OFFSET ?)""",
                (CAPACITY,),
            )


def public(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "source": "播放采集 · " + row["name"],
        "client": ClientHeaders(headers=json.loads(row["headers"])).model_dump(),
    }


def options(db):
    return [
        public(row)
        for row in db.rows("SELECT * FROM playback_sources ORDER BY name COLLATE NOCASE, id")
    ]


def get(db, source_id):
    rows = db.rows("SELECT * FROM playback_sources WHERE id=?", (source_id,))
    if not rows:
        raise HTTPException(404, "播放采集来源已过期，请重新选择")
    return public(rows[0])
