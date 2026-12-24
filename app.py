import base64
import binascii
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import requests
import urllib3
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from flask import Flask, jsonify, request
from google.protobuf.json_format import MessageToJson

import like_pb2
import like_count_pb2
import uid_generator_pb2

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

app = Flask(__name__)

# GitHub private token repo (already configured on Render)
RAW_URL = os.environ.get(
    "TOKENS_RAW_URL",
    "https://raw.githubusercontent.com/vijxzz/ff-token-manager/main/ACCOUNT/shappno_account.json",
)
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

# Default config (can be overridden in Render Environment)
DEFAULT_OB_VERSION = os.environ.get("FF_RELEASE_VERSION", "OB56")
AES_KEY = os.environ.get("FF_AES_KEY", "4>!?DMF*4U+:T$.4").encode("utf-8")
AES_IV = os.environ.get("FF_AES_IV", "tru1*eN!tIC.b}j~").encode("utf-8")

REGION_TO_SERVER = {
    "BD":  "https://clientbp.ppmainecoonghj.com",
    "IND": "https://clientbp.freefireind.in",
    "ID":  "https://clientbp.ppmainecoonghj.com",
    "ME":  "https://clientbp.ppmainecoonghj.com",
    "PK":  "https://clientbp.ppmainecoonghj.com",
    "RU":  "https://clientbp.ppmainecoonghj.com",
    "BR":  "https://client.us.freefiremobile.com",
    "US":  "https://client.us.freefiremobile.com",
    "SAC": "https://client.us.freefiremobile.com",
    "NA":  "https://client.us.freefiremobile.com",
}

_CACHE = {"ts": 0, "accounts": []}
CACHE_TTL_SECONDS = 60
_SENT_TODAY = {}


def _today_key():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _decode_jwt_payload(token: str) -> dict:
    try:
        if not token or "." not in token:
            return {}
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        return json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8", errors="ignore"))
    except Exception:
        return {}


def _extract_release_version(token: str) -> str:
    payload = _decode_jwt_payload(token)
    jwt_ob = payload.get("release_version") or payload.get("releaseVersion") or ""
    if jwt_ob:
        m = re.search(r"OB\d+", str(jwt_ob))
        return m.group(0) if m else str(jwt_ob)
    return DEFAULT_OB_VERSION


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
        payload = _decode_jwt_payload(jwt_tok)
        exp = int(payload.get("exp", 0) or 0)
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


def encrypt_message(plaintext: bytes) -> bytes:
    cipher = AES.new(AES_KEY, AES.MODE_CBC, AES_IV)
    padded = pad(plaintext, AES.block_size)
    return cipher.encrypt(padded)


def _create_uid_payload(target_uid: str) -> bytes:
    msg = uid_generator_pb2.uid_generator()
    msg.krishna_ = int(target_uid)
    msg.teamXdarks = 1
    return encrypt_message(msg.SerializeToString())


def _create_like_payload(target_uid: str, region: str) -> bytes:
    msg = like_pb2.like()
    msg.uid = int(target_uid)
    msg.region = region
    return encrypt_message(msg.SerializeToString())


def get_player_info(target_uid: str, server_url: str, token: str, release_version: str):
    url = f"{server_url.rstrip('/')}/GetPlayerPersonalShow"
    edata = _create_uid_payload(target_uid)
    headers = {
        "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/x-www-form-urlencoded",
        "X-GA": "v1 1",
        "ReleaseVersion": release_version,
    }
    resp = requests.post(url, data=edata, headers=headers, verify=False, timeout=10)
    if resp.status_code != 200:
        return None, f"HTTP {resp.status_code}: {resp.text[:150]}"
    items = like_count_pb2.Info()
    items.ParseFromString(resp.content)
    data = json.loads(MessageToJson(items))
    acc_info = data.get("AccountInfo", {})
    return {
        "UID": int(acc_info.get("UID", target_uid)),
        "PlayerNickname": str(acc_info.get("PlayerNickname", "")),
        "Likes": int(acc_info.get("Likes", 0)),
    }, None


def send_like_request(edata: bytes, sender_jwt: str, like_url: str, release_version: str) -> dict:
    headers = {
        "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
        "Authorization": f"Bearer {sender_jwt}",
        "Content-Type": "application/x-www-form-urlencoded",
        "X-GA": "v1 1",
        "X-Unova": "1",
        "ReleaseVersion": release_version,
    }
    try:
        resp = requests.post(like_url, data=edata, headers=headers, verify=False, timeout=8)
        if resp.status_code == 200:
            return {"ok": True, "status_code": 200}
        return {"ok": False, "status_code": resp.status_code, "error": resp.text[:120]}
    except Exception as e:
        return {"ok": False, "status_code": 500, "error": str(e)}


@app.route("/")
def home():
    return jsonify(
        {
            "status": "online",
            "version": DEFAULT_OB_VERSION,
            "endpoints": {
                "/tokens": "Check valid unexpired JWT count (optional ?region=IND&refresh=1)",
                "/like": "Send likes (?uid=123456789&server_name=IND&limit=30)",
                "/debug-like": "Inspect raw LikeProfile response (?uid=715531855&server_name=IND)",
                "/reset-cache": "Clear daily like cache and GitHub token cache",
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
    limit = request.args.get("limit", type=int)

    if not target_uid or not target_uid.isdigit():
        return jsonify({"error": "Provide a valid numeric uid, e.g. /like?uid=123456789&server_name=IND"}), 400

    server_url = REGION_TO_SERVER.get(region)
    if not server_url:
        return jsonify({"error": f"Invalid server. Use: {list(REGION_TO_SERVER.keys())}"}), 400

    try:
        valid = get_valid_tokens(region=region)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    key = (_today_key(), target_uid)
    already_sent = _SENT_TODAY.setdefault(key, set())
    available = [t for t in valid if t["uid"] not in already_sent]
    if limit and limit > 0:
        available = available[:limit]

    if not available:
        return jsonify(
            {
                "target_uid": target_uid,
                "region": region,
                "LikesGivenByAPI": 0,
                "status": 2,
                "valid_tokens": len(valid),
                "available_remaining": 0,
                "already_used_today": len(already_sent),
            }
        )

    sample_token = available[0]["jwt"]
    release_version = _extract_release_version(sample_token)

    before_info, before_err = get_player_info(target_uid, server_url, sample_token, release_version)
    if before_err:
        return jsonify({"error": "Could not fetch player info before liking", "detail": before_err, "status": 0}), 200

    before_like = before_info["Likes"]
    like_url = f"{server_url.rstrip('/')}/LikeProfile"
    edata = _create_like_payload(target_uid, region)

    sent_ok = 0
    failed = 0
    last_error = None

    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {
            pool.submit(
                send_like_request,
                edata,
                sender["jwt"],
                like_url,
                _extract_release_version(sender["jwt"]),
            ): sender["uid"]
            for sender in available
        }
        for fut in as_completed(futures):
            sender_uid = futures[fut]
            res = fut.result()
            if res.get("ok"):
                already_sent.add(sender_uid)
                sent_ok += 1
            else:
                failed += 1
                last_error = res.get("error") or f"HTTP {res.get('status_code')}"

    after_info, after_err = get_player_info(target_uid, server_url, sample_token, release_version)
    if after_err:
        return jsonify(
            {
                "UID": before_info["UID"],
                "PlayerNickname": before_info["PlayerNickname"],
                "LikesbeforeCommand": before_like,
                "requests_succeeded": sent_ok,
                "requests_failed": failed,
                "last_error": last_error,
                "note": f"Could not verify after-count: {after_err}",
                "status": 1 if sent_ok > 0 else 0,
            }
        )

    after_like = after_info["Likes"]
    like_given = after_like - before_like

    return jsonify(
        {
            "LikesGivenByAPI": like_given,
            "LikesafterCommand": after_like,
            "LikesbeforeCommand": before_like,
            "PlayerNickname": after_info["PlayerNickname"],
            "UID": after_info["UID"],
            "region": region,
            "release_version": release_version,
            "requests_succeeded": sent_ok,
            "requests_failed": failed,
            "last_error": last_error,
            "already_used_today": len(already_sent),
            "available_remaining": len([t for t in valid if t["uid"] not in already_sent]),
            "status": 1 if like_given != 0 else 2,
        }
    )


@app.route("/debug-like")
def debug_like():
    target_uid = request.args.get("uid", "").strip()
    region = request.args.get("server_name", "IND").upper()
    if not target_uid or not target_uid.isdigit():
        return jsonify({"error": "Provide ?uid=715531855&server_name=IND"}), 400

    server_url = REGION_TO_SERVER.get(region)
    if not server_url:
        return jsonify({"error": f"Invalid server. Use: {list(REGION_TO_SERVER.keys())}"}), 400

    valid = get_valid_tokens(region=region)
    if not valid:
        return jsonify({"error": "No valid tokens"}), 500

    sender = valid[0]
    rel_ver = _extract_release_version(sender["jwt"])
    before_info, before_err = get_player_info(target_uid, server_url, sender["jwt"], rel_ver)

    like_url = f"{server_url.rstrip('/')}/LikeProfile"
    edata = _create_like_payload(target_uid, region)
    headers = {
        "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
        "Authorization": f"Bearer {sender['jwt']}",
        "Content-Type": "application/x-www-form-urlencoded",
        "X-GA": "v1 1",
        "X-Unova": "1",
        "ReleaseVersion": rel_ver,
    }
    resp = requests.post(like_url, data=edata, headers=headers, verify=False, timeout=10)

    after_info, after_err = get_player_info(target_uid, server_url, sender["jwt"], rel_ver)
    return jsonify(
        {
            "sender_uid": sender["uid"],
            "sender_jwt_claims": _decode_jwt_payload(sender["jwt"]),
            "release_version_sent": rel_ver,
            "like_url": like_url,
            "http_status": resp.status_code,
            "resp_len": len(resp.content),
            "resp_hex": resp.content.hex()[:200],
            "resp_text": resp.text[:200],
            "before_info": before_info,
            "before_err": before_err,
            "after_info": after_info,
            "after_err": after_err,
        }
    )


@app.route("/reset-cache")
def reset_cache():
    _SENT_TODAY.clear()
    _CACHE["ts"] = 0
    _CACHE["accounts"] = []
    return jsonify({"message": "Daily like cache and token cache cleared"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
