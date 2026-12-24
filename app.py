import base64
import json
import os
import time
from datetime import datetime, timezone

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)

RAW_URL = os.environ.get(
    "TOKENS_RAW_URL",
    "https://raw.githubusercontent.com/vijxzz/ff-token-manager/main/ACCOUNT/shappno_account.json",
)
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

# Cache tokens briefly so we don't hit GitHub on every single request
_CACHE = {"ts": 0, "accounts": []}
CACHE_TTL_SECONDS = 60

# Track daily likes sent per (date_utc, target_uid) -> set of sender UIDs
_SENT_TODAY = {}


def _today_key():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _decode_jwt_exp(token: str) -> int:
    try:
        if not token or "." not in token:
            return 0
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        return int(payload.get("exp", 0))
    except Exception:
        return 0


def fetch_accounts(force_refresh: bool = False):
    now = time.time()
    if not force_refresh and _CACHE["accounts"] and (now - _CACHE["ts"] < CACHE_TTL_SECONDS):
        return _CACHE["accounts"]

    if not GITHUB_TOKEN:
        raise RuntimeError("GITHUB_TOKEN environment variable is not set in Render.")

    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.raw",
    }
    resp = requests.get(RAW_URL, headers=headers, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    _CACHE["accounts"] = data
    _CACHE["ts"] = now
    return data


def get_valid_tokens(region: str = "IND", force_refresh: bool = False):
    accounts = fetch_accounts(force_refresh=force_refresh)
    now = time.time()
    valid = []
    for acc in accounts:
        if str(acc.get("status", "")).upper() != "ACTIVE":
            continue
        acc_region = str(acc.get("region", "IND")).upper()
        if region and acc_region != region.upper():
            continue
        jwt_tok = acc.get("jwt_token", "")
        exp = _decode_jwt_exp(jwt_tok)
        if exp > now + 60:
            valid.append(
                {
                    "uid": str(acc.get("uid")),
                    "jwt": jwt_tok,
                    "region": acc_region,
                    "hrs_left": round((exp - now) / 3600, 2),
                }
            )
    return valid


def send_like_request(sender_jwt: str, target_uid: str, region: str) -> dict:
    """
    Placeholder hook for your LikeProfile sender logic.
    Add your compiled protobuf modules (like_pb2.py, like_count_pb2.py,
    uid_generator_pb2.py) and request logic here.
    """
    return {"ok": False, "error": "send_like_request() is not configured yet"}


@app.route("/")
def home():
    return jsonify(
        {
            "status": "online",
            "endpoints": {
                "/tokens": "Check valid unexpired JWT count (optional ?region=IND&refresh=1)",
                "/like": "Check available senders for a target UID (?uid=123456789&server_name=IND)",
            },
        }
    )


@app.route("/tokens")
def tokens():
    region = request.args.get("region", "IND").upper()
    force = request.args.get("refresh", "0") == "1"
    try:
        valid = get_valid_tokens(region=region, force_refresh=force)
        return jsonify(
            {
                "region": region,
                "valid_count": len(valid),
                "uids": [t["uid"] for t in valid],
                "min_hrs_left": min((t["hrs_left"] for t in valid), default=0),
            }
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/like")
def like():
    target_uid = request.args.get("uid", "").strip()
    region = request.args.get("server_name", "IND").upper()

    if not target_uid or not target_uid.isdigit():
        return (
            jsonify(
                {
                    "error": "Provide a valid numeric uid, e.g. /like?uid=123456789&server_name=IND"
                }
            ),
            400,
        )

    try:
        valid = get_valid_tokens(region=region)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    key = (_today_key(), target_uid)
    already_sent = _SENT_TODAY.setdefault(key, set())
    available = [t for t in valid if t["uid"] not in already_sent]

    return jsonify(
        {
            "target_uid": target_uid,
            "region": region,
            "valid_tokens": len(valid),
            "available_for_today": len(available),
            "already_used_today": len(already_sent),
            "note": "Token pool connected successfully. Plug your send_like_request() logic in app.py to dispatch likes.",
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
