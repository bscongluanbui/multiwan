"""Explicitly opt-in, outbound-only notifications. Never include identifiers or addresses."""
import http.client
import os
import time
import json
from pathlib import Path


class Alerts:
    def __init__(self):
        self.last = {}
        self.file = os.getenv("MULTIWAN_TELEGRAM_FILE")

    def send(self, wid, now=None):
        if not self.file:
            return "OFF"
        now = time.monotonic() if now is None else now
        if now-self.last.get(wid,float("-inf")) < 300:
            return "LIMITED"
        self.last[wid]=now
        try:
            data=json.loads(Path(self.file).read_text())
            conn=http.client.HTTPSConnection("api.telegram.org", timeout=4)
            try:
                body=json.dumps({"chat_id":data["chat_id"],"text":"MultiWAN lab: simulated link failure."})
                conn.request("POST","/bot"+data["token"]+"/sendMessage",body,{"Content-Type":"application/json"})
                return "SENT" if conn.getresponse().status==200 else "FAILED"
            finally:
                conn.close()
        except (OSError, KeyError, TypeError, ValueError, http.client.HTTPException):
            return "FAILED"
