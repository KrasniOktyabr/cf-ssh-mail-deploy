#!/usr/bin/env python3
"""
Gmail CLI client — read & send via Gmail API (HTTPS).
No IMAP/SMTP ports needed.

Usage:
  gmail.py list [N]          — show last N messages (default 10)
  gmail.py read <ID>         — read message by ID
  gmail.py send <to> <subj>  — send message (body from stdin or --body)
  gmail.py unread            — list unread messages
  gmail.py search <query>    — search messages (Gmail search syntax)
"""
import json
import base64
import argparse
import sys
import os
from pathlib import Path
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

import requests

TOKENS_FILE = Path.home() / ".gmail_tokens.json"
# Credentials loaded from ~/.gmail_credentials.json (create after OAuth setup)
# Format: {"client_id": "...", "client_secret": "..."}
_cred_file = Path.home() / ".gmail_credentials.json"
if _cred_file.exists():
    with open(_cred_file) as _f:
        _creds = json.load(_f)
    CLIENT_ID = _creds["client_id"]
    CLIENT_SECRET = _creds["client_secret"]
else:
    CLIENT_ID = os.environ.get("GMAIL_CLIENT_ID", "")
    CLIENT_SECRET = os.environ.get("GMAIL_CLIENT_SECRET", "")
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"


def load_tokens():
    if not TOKENS_FILE.exists():
        print("No tokens found. Run setup first.")
        sys.exit(1)
    with open(TOKENS_FILE) as f:
        return json.load(f)


def refresh_access_token(tokens):
    """Refresh the access token using refresh_token."""
    resp = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": tokens["refresh_token"],
        "grant_type": "refresh_token"
    }, timeout=15)
    if resp.status_code != 200:
        print(f"Token refresh failed: {resp.text}")
        sys.exit(1)
    data = resp.json()
    # Update tokens file
    tokens["access_token"] = data["access_token"]
    tokens["expires_in"] = data.get("expires_in", 3599)
    if "refresh_token" in data:
        tokens["refresh_token"] = data["refresh_token"]
    with open(TOKENS_FILE, "w") as f:
        json.dump(tokens, f)
    os.chmod(TOKENS_FILE, 0o600)
    return tokens["access_token"]


def get_headers(tokens):
    """Get valid auth headers, refreshing token if needed."""
    # Simple check: if we have a token, use it. If request fails with 401, refresh.
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def api_call(tokens, method, url, **kwargs):
    """Make API call with auto-refresh on 401."""
    headers = get_headers(tokens)
    r = requests.request(method, url, headers=headers, timeout=15, **kwargs)
    if r.status_code == 401:
        # Token expired, refresh
        tokens = refresh_access_token(tokens)
        headers = get_headers(tokens)
        r = requests.request(method, url, headers=headers, timeout=15, **kwargs)
    return r


def decode_header_value(value):
    """Decode MIME encoded header word."""
    import email.header
    parts = email.header.decode_header(value)
    result = []
    for text, charset in parts:
        if isinstance(text, bytes):
            result.append(text.decode(charset or "utf-8", errors="replace"))
        else:
            result.append(text)
    return "".join(result)


def get_message_body(msg_data):
    """Extract plain text body from message data."""
    payload = msg_data.get("payload", {})

    def extract_parts(part):
        mime_type = part.get("mimeType", "")
        body = part.get("body", {})
        data = body.get("data")

        if mime_type == "text/plain" and data:
            return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")

        # Check multipart
        parts = part.get("parts", [])
        for p in parts:
            result = extract_parts(p)
            if result:
                return result
        return None

    body = extract_parts(payload)
    if body is None:
        # Try snippets as fallback
        return msg_data.get("snippet", "(no text body)")
    return body


def cmd_list(tokens, args):
    """List recent messages."""
    n = args.count or 10
    r = api_call(tokens, "GET", f"{GMAIL_API}/messages",
                 params={"maxResults": n})
    if r.status_code != 200:
        print(f"Error: {r.text}")
        return

    messages = r.json().get("messages", [])
    if not messages:
        print("No messages found")
        return

    print(f"{'ID':<12} {'Date':<22} {'From':<35} {'Subject'}")
    print("-" * 100)

    for msg in messages:
        # Get headers
        r2 = api_call(tokens, "GET", f"{GMAIL_API}/messages/{msg['id']}",
                      params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})
        if r2.status_code == 200:
            hdrs = {h["name"]: h["value"] for h in r2.json().get("payload", {}).get("headers", [])}
            date = hdrs.get("Date", "?")
            frm = decode_header_value(hdrs.get("From", "?"))
            subj = decode_header_value(hdrs.get("Subject", "(no subject)"))
            frm = frm[:33] + "..." if len(frm) > 36 else frm
            subj = subj[:30] + "..." if len(subj) > 33 else subj
            # Trim date to readable format
            print(f"{msg['id']:<12} {date:<22} {frm:<35} {subj}")


def cmd_read(tokens, args):
    """Read a message."""
    r = api_call(tokens, "GET", f"{GMAIL_API}/messages/{args.id}",
                 params={"format": "full"})
    if r.status_code != 200:
        print(f"Error: {r.text}")
        return

    msg = r.json()
    hdrs = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}

    print(f"From:    {decode_header_value(hdrs.get('From', '?'))}")
    print(f"To:      {decode_header_value(hdrs.get('To', '?'))}")
    print(f"Date:    {hdrs.get('Date', '?')}")
    print(f"Subject: {decode_header_value(hdrs.get('Subject', '(no subject)'))}")
    print("-" * 80)

    body = get_message_body(msg)
    lines = body.split("\n")
    if len(lines) > 60:
        print("\n".join(lines[:60]))
        print(f"\n... [{len(lines) - 60} more lines]")
    else:
        print(body)

    # Mark as read
    api_call(tokens, "POST", f"{GMAIL_API}/messages/{args.id}/modify",
             json={"removeLabelIds": ["UNREAD"]})


def cmd_unread(tokens, args):
    """List unread messages."""
    r = api_call(tokens, "GET", f"{GMAIL_API}/messages",
                 params={"q": "is:unread", "maxResults": 20})
    if r.status_code != 200:
        print(f"Error: {r.text}")
        return

    messages = r.json().get("messages", [])
    if not messages:
        print("No unread messages")
        return

    print(f"{'ID':<12} {'Date':<22} {'From':<35} {'Subject'}")
    print("-" * 100)

    for msg in messages:
        r2 = api_call(tokens, "GET", f"{GMAIL_API}/messages/{msg['id']}",
                      params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})
        if r2.status_code == 200:
            hdrs = {h["name"]: h["value"] for h in r2.json().get("payload", {}).get("headers", [])}
            date = hdrs.get("Date", "?")
            frm = decode_header_value(hdrs.get("From", "?"))
            subj = decode_header_value(hdrs.get("Subject", "(no subject)"))
            frm = frm[:33] + "..." if len(frm) > 36 else frm
            subj = subj[:30] + "..." if len(subj) > 33 else subj
            print(f"{msg['id']:<12} {date:<22} {frm:<35} {subj}")

    print(f"\n{len(messages)} unread (showing last 20)")


def cmd_send(tokens, args):
    """Send a message."""
    to_addr = args.to
    subject = args.subject

    if args.body:
        body = args.body
    elif not sys.stdin.isatty():
        body = sys.stdin.read()
    else:
        print("Body (end with a single dot on its own line):")
        lines = []
        while True:
            line = input()
            if line == ".":
                break
            lines.append(line)
        body = "\n".join(lines)

    msg = MIMEMultipart()
    msg["From"] = "me"
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain", "utf-8"))

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()

    r = api_call(tokens, "POST", f"{GMAIL_API}/messages/send",
                 json={"raw": raw})
    if r.status_code == 200:
        print(f"Sent to {to_addr}")
    else:
        print(f"Error: {r.text}")


def cmd_search(tokens, args):
    """Search messages."""
    r = api_call(tokens, "GET", f"{GMAIL_API}/messages",
                 params={"q": args.query, "maxResults": 20})
    if r.status_code != 200:
        print(f"Error: {r.text}")
        return

    messages = r.json().get("messages", [])
    if not messages:
        print("No messages found")
        return

    print(f"{'ID':<12} {'Date':<22} {'From':<35} {'Subject'}")
    print("-" * 100)

    for msg in messages:
        r2 = api_call(tokens, "GET", f"{GMAIL_API}/messages/{msg['id']}",
                      params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})
        if r2.status_code == 200:
            hdrs = {h["name"]: h["value"] for h in r2.json().get("payload", {}).get("headers", [])}
            date = hdrs.get("Date", "?")
            frm = decode_header_value(hdrs.get("From", "?"))
            subj = decode_header_value(hdrs.get("Subject", "(no subject)"))
            frm = frm[:33] + "..." if len(frm) > 36 else frm
            subj = subj[:30] + "..." if len(subj) > 33 else subj
            print(f"{msg['id']:<12} {date:<22} {frm:<35} {subj}")


def main():
    parser = argparse.ArgumentParser(description="Gmail CLI client (API-based)")
    sub = parser.add_subparsers(dest="command")

    p_list = sub.add_parser("list", help="List recent messages")
    p_list.add_argument("count", nargs="?", type=int, help="Number of messages")

    p_read = sub.add_parser("read", help="Read a message")
    p_read.add_argument("id", help="Message ID")

    p_unread = sub.add_parser("unread", help="List unread messages")

    p_send = sub.add_parser("send", help="Send a message")
    p_send.add_argument("to", help="Recipient email")
    p_send.add_argument("subject", help="Subject")
    p_send.add_argument("--body", help="Message body (or read from stdin)")

    p_search = sub.add_parser("search", help="Search messages")
    p_search.add_argument("query", help="Search query (Gmail syntax)")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return

    tokens = load_tokens()

    if args.command == "list":
        cmd_list(tokens, args)
    elif args.command == "read":
        cmd_read(tokens, args)
    elif args.command == "unread":
        cmd_unread(tokens, args)
    elif args.command == "send":
        cmd_send(tokens, args)
    elif args.command == "search":
        cmd_search(tokens, args)


if __name__ == "__main__":
    main()