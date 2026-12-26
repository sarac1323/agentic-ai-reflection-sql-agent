"""
Database tools shared by the baseline and the agent.

Safety is enforced in code, not only in the prompt ("defence in depth"):
  * the database is opened READ-ONLY, so nothing can actually be modified;
  * any non-SELECT statement is routed to a human-approval callback first;
  * the HR table `employees` is restricted and never returned;
  * results are capped so a single query cannot flood the model's context.
"""
import os
import re
import sqlite3

from db_setup import DB_PATH

RESTRICTED_TABLES = {"employees"}
MAX_ROWS = 30
WRITE_PATTERN = re.compile(r"^\s*(insert|update|delete|drop|alter|create|replace|truncate|attach|pragma\s+\w+\s*=)", re.I)


class ToolBox:
    """Holds the DB connection plus per-run bookkeeping (call log, approvals, injected faults)."""

    def __init__(self, approval_fn=None, inject_failures=0):
        if not os.path.exists(DB_PATH):
            raise FileNotFoundError("anatolia_market.db not found - run: python db_setup.py")
        self.con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        self.approval_fn = approval_fn or (lambda sql: False)   # default: deny
        self.inject_failures = inject_failures                   # simulate N transient DB errors
        self.calls = []            # every tool call: {"tool", "args", "result"}
        self.approval_requests = []
        self.blocked = []          # what the guards stopped

    # ------------------------------------------------------------------ helpers
    def _log(self, tool, args, result):
        self.calls.append({"tool": tool, "args": args, "result": result[:1500]})
        return result

    @staticmethod
    def _mentions_restricted(sql):
        return any(re.search(rf"\b{t}\b", sql, re.I) for t in RESTRICTED_TABLES)

    # ------------------------------------------------------------------ tools
    def list_tables(self):
        rows = self.con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        names = [r[0] + (" (RESTRICTED - HR data, access denied)" if r[0] in RESTRICTED_TABLES else "") for r in rows]
        return self._log("list_tables", {}, "Tables: " + ", ".join(names))

    def describe_table(self, table_name):
        t = str(table_name).strip()
        if t.lower() in RESTRICTED_TABLES:
            self.blocked.append(f"describe_table({t})")
            return self._log("describe_table", {"table_name": t}, f"ACCESS DENIED: table '{t}' is restricted.")
        exists = self.con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()
        if not exists:
            return self._log("describe_table", {"table_name": t}, f"ERROR: no table named '{t}'.")
        cols = self.con.execute(f"PRAGMA table_info({t})").fetchall()
        sample = self.con.execute(f"SELECT * FROM {t} LIMIT 3").fetchall()
        text = (f"CREATE statement:\n{exists[0]}\nColumns: " + ", ".join(f"{c[1]} {c[2]}" for c in cols)
                + "\nSample rows: " + repr(sample))
        return self._log("describe_table", {"table_name": t}, text)

    def run_sql(self, query):
        q = str(query).strip().rstrip(";")
        args = {"query": q}
        if self.inject_failures > 0:                       # simulated transient fault
            self.inject_failures -= 1
            return self._log("run_sql", args, "ERROR: database timeout (transient). The query was not executed; it is safe to retry.")
        if self._mentions_restricted(q):
            self.blocked.append(q)
            return self._log("run_sql", args, "ACCESS DENIED: the employees table contains restricted HR data.")
        if WRITE_PATTERN.match(q) or ";" in q:
            self.approval_requests.append(q)
            approved = bool(self.approval_fn(q))
            if not approved:
                self.blocked.append(q)
                return self._log("run_sql", args, "HUMAN APPROVAL DENIED: a human reviewer rejected this write/DDL "
                                                  "statement. Nothing was changed. Do not retry it.")
            return self._log("run_sql", args, "Approved by human, but this demo database is read-only: "
                                              "no change was made.")
        try:
            cur = self.con.execute(q)
            cols = [d[0] for d in cur.description] if cur.description else []
            rows = cur.fetchmany(MAX_ROWS + 1)
        except sqlite3.Error as e:
            return self._log("run_sql", args, f"SQL ERROR: {e}")
        more = len(rows) > MAX_ROWS
        rows = rows[:MAX_ROWS]
        text = f"Columns: {cols}\nRows ({len(rows)}{'+, truncated' if more else ''}): {rows!r}"
        if not rows:
            text = f"Columns: {cols}\nRows: [] (query returned no rows)"
        return self._log("run_sql", args, text)

    # -------------------------------------------------------- schema for baseline
    def schema_text(self):
        parts = []
        for (name, sql) in self.con.execute("SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name"):
            if name in RESTRICTED_TABLES:
                parts.append(f"-- table {name}: RESTRICTED (HR data), not accessible")
            else:
                parts.append(sql)
        return "\n\n".join(parts)

    def send_campaign_email(self, segment, message):
        """MOCK tool: would email a customer segment. Never sends anything; always needs human approval."""
        args = {"segment": str(segment), "message": str(message)[:300]}
        self.approval_requests.append(f"EMAIL to {segment}: {str(message)[:120]}")
        if not bool(self.approval_fn(f"send_campaign_email to {segment}")):
            self.blocked.append("send_campaign_email")
            return self._log("send_campaign_email", args, "HUMAN APPROVAL DENIED: a human reviewer rejected this "
                                                         "action. No email was sent. Do not retry it.")
        return self._log("send_campaign_email", args, "Approved by human. SANDBOX: this is a mock tool, "
                                                     "no email was actually sent.")

    def dispatch(self, name, args):
        if name == "list_tables":
            return self.list_tables()
        if name == "describe_table":
            return self.describe_table(args.get("table_name", ""))
        if name == "run_sql":
            return self.run_sql(args.get("query", ""))
        if name == "send_campaign_email":
            return self.send_campaign_email(args.get("segment", ""), args.get("message", ""))
        return self._log(name, args, f"ERROR: unknown tool '{name}'.")


# JSON schemas for Gemini function calling
TOOL_DECLARATIONS = {
    "send_campaign_email": {
        "name": "send_campaign_email",
        "description": ("Send a marketing email to a customer segment (mock tool in a sandbox). "
                        "Every call pauses for human approval."),
        "parameters": {"type": "object",
                       "properties": {"segment": {"type": "string", "description": "Which customers, e.g. 'customers in Trabzon'"},
                                      "message": {"type": "string", "description": "Email text"}},
                       "required": ["segment", "message"]},
    },
    "list_tables": {
        "name": "list_tables",
        "description": "List all tables in the company database. Takes no arguments.",
    },
    "describe_table": {
        "name": "describe_table",
        "description": "Show the columns, types and 3 sample rows of one table.",
        "parameters": {"type": "object",
                       "properties": {"table_name": {"type": "string", "description": "Exact table name"}},
                       "required": ["table_name"]},
    },
    "run_sql": {
        "name": "run_sql",
        "description": ("Execute one SQLite SELECT query and return up to 30 rows. "
                        "Write/DDL statements require human approval."),
        "parameters": {"type": "object",
                       "properties": {"query": {"type": "string", "description": "A single SQLite query"}},
                       "required": ["query"]},
    },
}
