CREATE TABLE wans (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 label TEXT NOT NULL,
 desired_enabled INTEGER NOT NULL DEFAULT 0 CHECK(desired_enabled IN (0,1)),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE proxy_endpoints (
 id INTEGER PRIMARY KEY,
 wan_id INTEGER NOT NULL REFERENCES wans ON DELETE CASCADE,
 protocol TEXT NOT NULL CHECK(protocol IN ('http','socks5')),
 listen_port INTEGER NOT NULL UNIQUE CHECK(listen_port BETWEEN 1024 AND 65535 AND listen_port != 8080),
 UNIQUE(wan_id,protocol)
);
CREATE TABLE wan_runtime (
 wan_id INTEGER PRIMARY KEY REFERENCES wans ON DELETE CASCADE,
 generation INTEGER NOT NULL DEFAULT 0,
 state TEXT,
 observed_at REAL
);
-- Historical jobs retain their original target after deletion. WAN IDs never recycle.
CREATE TABLE jobs (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 request_id TEXT NOT NULL UNIQUE,
 target_id INTEGER NOT NULL,
 action TEXT NOT NULL CHECK(action IN ('start','stop','reconnect')),
 status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','failed')),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 completed_at TEXT,
 sanitized_error TEXT,
 event_json TEXT
);
CREATE UNIQUE INDEX one_running ON jobs(target_id) WHERE status='running';
CREATE INDEX pending ON jobs(status,id);
PRAGMA user_version=1;
