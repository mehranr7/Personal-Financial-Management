"""Authenticated mobile requests to the running desktop service, in FULL sessions only."""

import base64
import json
import re
import secrets
from http.client import HTTPConnection, HTTPException
from urllib.parse import parse_qsl, urlencode

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Explicit operations. New desktop endpoints are private until reviewed here.
ROUTES = {
    "GET": (
        "health ml/status dashboard/overview monthly-plan forecast-settings monthly-report/export "
        "forecast-performance "
        "insights what-if transactions transactions/:id accounts accounts/:id categories "
        "categories/spending-tree categories/:id/insights category-rules analytics "
        "classification/merchant-queue planning/opportunities budgets budget-limit savings-goals "
        "recurring-payments recurring-payments/forecast imports imports/:id"
    ),
    "POST": (
        "ml/classify insights/ask what-if forecast-settings/living-preview mobile/changes/:id/:id "
        "transactions/reclassify transactions/bulk transactions/:id/splits "
        "classification/review/:id classification/merchants/:id accounts categories "
        "categories/:id/merge category-rules budgets savings-goals recurring-payments "
        "imports/preview imports/:id/confirm"
    ),
    "PUT": (
        "monthly-plan/:id forecast-settings what-if/:id recurring-payments/:id/schedule "
        "budget-limit/:id"
    ),
    "PATCH": (
        "transactions/:id categories/:id category-rules/:id budgets/:id savings-goals/:id "
        "recurring-payments/:id what-if/:id"
    ),
    "DELETE": (
        "category-rules/:id budgets/:id budget-limit/:id savings-goals/:id "
        "recurring-payments/:id what-if/:id imports/:id"
    ),
}
ALLOWED = {
    verb: re.compile("/(?:" + "|".join(paths.split()).replace(":id", "[a-zA-Z0-9_-]+") + ")")
    for verb, paths in ROUTES.items()
}


def forward(data):
    method = data["method"]
    path, _, query = data["path"].partition("?")
    if method not in ALLOWED or not ALLOWED[method].fullmatch(path) or len(query) > 16384:
        raise ValueError("Unsupported operation")
    query = urlencode(parse_qsl(query, keep_blank_values=True, max_num_fields=100))
    url = "/api" + path + ("?" + query if query else "")
    content = data.get("body")
    headers = {"Accept": "application/json"}
    if path == "/imports/preview" and method == "POST":
        boundary = data["boundary"]
        if not re.fullmatch("[a-zA-Z0-9_-]{1,70}", boundary):
            raise ValueError("Invalid multipart boundary")
        content = base64.b64decode(content, validate=True)
        headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
    elif content is not None:
        if method in ("GET", "DELETE") or not isinstance(content, str):
            raise ValueError("Unexpected body")
        content = json.dumps(json.loads(content)).encode()
        headers["Content-Type"] = "application/json"
    connection = HTTPConnection("127.0.0.1", 8000, timeout=300)
    try:
        connection.request(method, url, body=content, headers=headers)
        response = connection.getresponse()
        payload = response.read(16 * 1024 * 1024 + 1)
        if len(payload) > 16 * 1024 * 1024:
            return {"status": 413, "body": {"detail": "Choose a smaller date range."}}
        if response.status >= 500 or 300 <= response.status < 400:
            return {"status": 502, "body": {"detail": "Desktop request failed."}}
        return {"status": response.status, "body": json.loads(payload) if payload else None}
    except (HTTPException, OSError, json.JSONDecodeError):
        return {"status": 503, "body": {"detail": "Check the desktop before retrying."}}
    finally:
        connection.close()


def exchange(body, challenge, request_key, response_key):
    packet = base64.b64decode(body, validate=True)
    raw = AESGCM(request_key).decrypt(packet[:12], packet[12:], challenge)
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("path"), str):
        raise ValueError("Invalid request")
    result = forward(data)
    iv = secrets.token_bytes(12)
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.b64encode(iv + AESGCM(response_key).encrypt(iv, text, challenge))
