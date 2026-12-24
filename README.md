# ff-likes-api

Flask API deployed on Render that reads valid, unexpired Free Fire JWTs from your private `vijxzz/ff-token-manager` GitHub repository.

## Files Included
- `app.py` — Flask server with `/`, `/tokens`, and `/like` endpoints (includes JWT `exp` check, 60s caching, and daily per-UID tracking).
- `requirements.txt` — Python dependencies for Render (`Flask`, `requests`, `gunicorn`, plus `pycryptodome`, `protobuf`, `aiohttp` for when you add your sender module).
- `render.yaml` — Render Web Service configuration.
- `.gitignore` — Keeps local secrets and cache files out of Git.

## Setup
1. Upload all files from this folder to the root of a new GitHub repo (`vijxzz/ff-likes-api`, can be Private).
2. In **Render Dashboard -> New -> Web Service**, connect `vijxzz/ff-likes-api`.
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app`
   - Plan: Free
3. Add environment variable:
   - `GITHUB_TOKEN`: your fine-grained GitHub PAT (`Contents: Read-only` on `vijxzz/ff-token-manager`)
4. Test once Live:
   - `https://<your-render-url>/tokens`
   - `https://<your-render-url>/like?uid=865530641&server_name=IND`

## Note
To actually dispatch likes to Garena servers, plug your `like_pb2.py`, `like_count_pb2.py`, `uid_generator_pb2.py` files and `send_like_request()` implementation into `app.py`.
