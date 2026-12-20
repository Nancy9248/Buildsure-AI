import base64
import os
import sys

import requests

api_key = os.environ.get("GEMINI_API_KEY")
if not api_key:
    sys.exit('GEMINI_API_KEY is not set. Run:  $env:GEMINI_API_KEY="your-key"')

path = sys.argv[1] if len(sys.argv) > 1 else "site1.jpg"
with open(path, "rb") as f:
    raw = f.read()

# detect the real image type from the file contents, not the file name
if raw[:8] == b"\x89PNG\r\n\x1a\n":
    mime = "image/png"
elif raw[8:12] == b"WEBP":
    mime = "image/webp"
else:
    mime = "image/jpeg"

url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
body = {
    "contents": [{
        "parts": [
            {"inline_data": {"mime_type": mime, "data": base64.b64encode(raw).decode("utf-8")}},
            {"text": "You are a construction site safety inspector. "
                     "List the safety hazards visible in this photo, one per line."},
        ]
    }]
}

resp = requests.post(
    url,
    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
    json=body,
    timeout=60,
)
if resp.status_code != 200:
    print("Error", resp.status_code)
    print(resp.text[:600])
else:
    print(resp.json()["candidates"][0]["content"]["parts"][0]["text"])