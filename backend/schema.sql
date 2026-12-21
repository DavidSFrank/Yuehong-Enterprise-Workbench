-- 客户管理工作台后端 · 数据表（依据 v2.4 原型与接口约定草案）
-- 金额一律存整数分（*_cents）。日期沿用原型写法：事线与客户为 MM-DD（无年份，未决），签约与分期到期日为 YYYY-MM-DD。
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS members (
  id    TEXT PRIMARY KEY,
  name  TEXT NOT NULL,
  role  TEXT NOT NULL,
  short TEXT
);

CREATE TABLE IF NOT EXISTS customers (
  id         TEXT PRIMARY KEY,
  name       TEXT NOT NULL,
  level      TEXT,
  line       TEXT NOT NULL CHECK (line IN ('wb','ai','both')),
  type       TEXT,
  industry   TEXT,
  size       TEXT,
  size_num   TEXT,
  source     TEXT,
  owner      TEXT REFERENCES members(id),
  tags       TEXT NOT NULL DEFAULT '[]',   -- JSON 数组
  health     INTEGER NOT NULL,
  created_at TEXT,
  last_touch TEXT,
  note       TEXT,
  list_pos   INTEGER NOT NULL              -- 原型 CUSTOMERS 数组顺序，越小越靠前；新建客户插到最前
);

CREATE TABLE IF NOT EXISTS contacts (
  id          TEXT PRIMARY KEY,
  customer_id TEXT NOT NULL REFERENCES customers(id),
  name        TEXT NOT NULL,
  title       TEXT,
  role        TEXT,
  weight      TEXT,
  temp        TEXT,
  phone       TEXT,
  note        TEXT,
  profile     TEXT,
  position    INTEGER NOT NULL             -- 客户内顺序，照原型 push 追加
);

CREATE TABLE IF NOT EXISTS opportunities (
  id                  TEXT PRIMARY KEY,
  customer_id         TEXT NOT NULL REFERENCES customers(id),
  name                TEXT NOT NULL,
  line                TEXT NOT NULL CHECK (line IN ('wb','ai')),
  stage               INTEGER NOT NULL CHECK (stage BETWEEN 0 AND 5),
  amount_cents        INTEGER NOT NULL,
  days                INTEGER NOT NULL DEFAULT 0,
  prob                INTEGER,
  owner               TEXT REFERENCES members(id),
  created_at          TEXT,
  expect_date         TEXT,
  paid_cents          INTEGER NOT NULL DEFAULT 0,
  contract_total_cents INTEGER NOT NULL DEFAULT 0,
  competitors         TEXT NOT NULL DEFAULT '[]',
  list_pos            INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS payment_installments (
  opportunity_id TEXT NOT NULL REFERENCES opportunities(id),
  idx            INTEGER NOT NULL,
  amount_cents   INTEGER NOT NULL,
  due            TEXT,
  paid_cents     INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (opportunity_id, idx)
);

CREATE TABLE IF NOT EXISTS events (
  id          TEXT PRIMARY KEY,
  customer_id TEXT NOT NULL REFERENCES customers(id),
  type        TEXT NOT NULL,               -- create/talk/visit/touch/doc/task/stage/deal/risk；圆点颜色由类型推出，不存
  title       TEXT,
  body        TEXT,
  quote       TEXT,
  with_who    TEXT,
  goal        TEXT,
  goal_hit    TEXT,
  date        TEXT,
  time        TEXT,
  by_name     TEXT,
  opportunity_id TEXT REFERENCES opportunities(id),
  array_pos   INTEGER NOT NULL             -- 原型 EVENTS 数组顺序，越小越靠前；新事件 unshift 到最前
);

CREATE TABLE IF NOT EXISTS event_comments (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL REFERENCES events(id),
  by_id    TEXT,
  text     TEXT NOT NULL,
  date     TEXT,
  time     TEXT
);

CREATE TABLE IF NOT EXISTS event_files (
  id         TEXT PRIMARY KEY,
  event_id   TEXT REFERENCES events(id),   -- 上传后、被记录引用前为空
  name       TEXT NOT NULL,
  size       INTEGER NOT NULL,
  size_label TEXT,
  ext        TEXT,
  stored_path TEXT,
  position   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS tasks (
  id          TEXT PRIMARY KEY,
  customer_id TEXT NOT NULL REFERENCES customers(id),
  line        TEXT,
  nx          INTEGER NOT NULL DEFAULT 0,
  title       TEXT NOT NULL,
  due         TEXT,
  owner       TEXT,
  opportunity_id TEXT,
  done        INTEGER NOT NULL DEFAULT 0,
  urgent      INTEGER NOT NULL DEFAULT 0,
  goal        TEXT,
  from_event  INTEGER NOT NULL DEFAULT 0,
  list_pos    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS counters (
  name  TEXT PRIMARY KEY,
  value INTEGER NOT NULL
);
