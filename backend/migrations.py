"""Ordered, append-only SQLite migrations; each entry is one transaction."""

MIGRATIONS = (
    """
CREATE TABLE admin(id INTEGER PRIMARY KEY CHECK(id=1), name TEXT NOT NULL, hash TEXT NOT NULL);
    CREATE TABLE settings(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL);
    """,
    """
CREATE TABLE servers(
 id TEXT PRIMARY KEY, form TEXT NOT NULL, secret TEXT NOT NULL, device TEXT NOT NULL,
 health TEXT NOT NULL DEFAULT '未检测', info TEXT NOT NULL DEFAULT '{}',
 anchor REAL NOT NULL, completed REAL
);
    """,
    """
CREATE TABLE tasks(
 id TEXT PRIMARY KEY, server_id TEXT NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
 anchor REAL NOT NULL, status TEXT NOT NULL, target REAL NOT NULL, seconds REAL NOT NULL DEFAULT 0,
 created REAL NOT NULL, started REAL, finished REAL, wake REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
 stage TEXT NOT NULL DEFAULT '等待执行', code TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
 media TEXT NOT NULL DEFAULT '[]', watch_result TEXT NOT NULL DEFAULT ''
);
CREATE INDEX task_server_cycle ON tasks(server_id,anchor);
CREATE UNIQUE INDEX one_active ON tasks(server_id) WHERE status IN ('queued','running','retry');
    """,
    """
CREATE TABLE watch_log(
          id INTEGER PRIMARY KEY,server_id TEXT NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
          item TEXT NOT NULL,action TEXT NOT NULL,at REAL NOT NULL);
    """,
    """
CREATE TABLE bark_config(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL);
CREATE TABLE deliveries(id INTEGER PRIMARY KEY,task_id TEXT,kind TEXT NOT NULL,title TEXT NOT NULL,
 body TEXT NOT NULL,group_name TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'pending',tries INTEGER NOT NULL DEFAULT 0,
 due REAL NOT NULL,reason TEXT NOT NULL DEFAULT '',UNIQUE(task_id,kind));
    """,
    """
CREATE TABLE capture_settings(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL);
    """,
    """
CREATE TABLE profiles(id TEXT PRIMARY KEY,data TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,
 is_default INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX one_default_profile ON profiles(is_default) WHERE is_default=1;
    """,
    """
ALTER TABLE deliveries ADD COLUMN destination TEXT NOT NULL DEFAULT '';
    """,
    """
CREATE TABLE playback_sources(id TEXT PRIMARY KEY, name TEXT NOT NULL, headers TEXT NOT NULL);
    """,
)
