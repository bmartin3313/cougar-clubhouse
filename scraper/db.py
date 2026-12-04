"""Minimal Supabase (PostgREST) client: upsert and select. Uses the service key from env."""
import json
import os
from pathlib import Path

import requests


class Store:
    """Writes to Supabase, or to JSON files in ./out when running a dry run."""

    def __init__(self, dry_run=False):
        self.dry_run = dry_run or not os.environ.get("SUPABASE_URL")
        self.url = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
        key = os.environ.get("SUPABASE_SERVICE_KEY", "")
        self.headers = {"apikey": key, "Content-Type": "application/json"}
        if key.startswith("eyJ"):  # legacy JWT keys also go in Authorization; new sb_secret_ keys must not
            self.headers["Authorization"] = f"Bearer {key}"
        self.out = {}

    def upsert(self, table, rows, on_conflict):
        rows = [r for r in rows if r]
        if not rows:
            return
        if self.dry_run:
            self.out.setdefault(table, {})
            keys = on_conflict.split(",")
            for r in rows:
                self.out[table][tuple(r.get(k) for k in keys)] = r
            return
        headers = dict(self.headers, Prefer="resolution=merge-duplicates,return=minimal")
        for i in range(0, len(rows), 500):
            chunk = rows[i:i + 500]
            # PostgREST needs every row in a batch to have the same keys
            all_keys = set().union(*(r.keys() for r in chunk))
            chunk = [{k: r.get(k) for k in all_keys} for r in chunk]
            resp = requests.post(
                f"{self.url}/rest/v1/{table}?on_conflict={on_conflict}",
                headers=headers, data=json.dumps(chunk, default=str), timeout=60,
            )
            if resp.status_code >= 300:
                raise RuntimeError(f"Upsert into {table} failed: {resp.status_code} {resp.text[:500]}")

    def select(self, table, query="select=*"):
        if self.dry_run:
            return list(self.out.get(table, {}).values())
        rows, start, step = [], 0, 1000
        while True:
            headers = dict(self.headers, Range=f"{start}-{start + step - 1}")
            resp = requests.get(f"{self.url}/rest/v1/{table}?{query}", headers=headers, timeout=60)
            resp.raise_for_status()
            batch = resp.json()
            rows.extend(batch)
            if len(batch) < step:
                return rows
            start += step

    def delete(self, table, query):
        if self.dry_run:
            return
        resp = requests.delete(f"{self.url}/rest/v1/{table}?{query}", headers=self.headers, timeout=60)
        resp.raise_for_status()

    def dump(self, folder="out"):
        if not self.dry_run:
            return
        Path(folder).mkdir(exist_ok=True)
        for table, rows in self.out.items():
            Path(folder, f"{table}.json").write_text(json.dumps(list(rows.values()), indent=1, default=str))
