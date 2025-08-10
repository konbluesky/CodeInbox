import imaplib
import time
import socket
import re
from email import message_from_bytes
from email.header import decode_header
from typing import List, Optional, Tuple, Dict
try:
    import socks  # type: ignore
except Exception:  # pragma: no cover
    socks = None


def decode_mime_header(raw_value: Optional[str]) -> str:
    if not raw_value:
        return ""
    parts = decode_header(raw_value)
    decoded_segments: List[str] = []
    for part, enc in parts:
        if isinstance(part, bytes):
            try:
                decoded_segments.append(part.decode(enc or "utf-8", errors="ignore"))
            except Exception:
                decoded_segments.append(part.decode("utf-8", errors="ignore"))
        else:
            decoded_segments.append(part)
    return "".join(decoded_segments)


def extract_text_from_message_bytes(raw_bytes: bytes) -> Tuple[str, Optional[str]]:
    msg = message_from_bytes(raw_bytes)
    message_id = msg.get("Message-ID")
    payload_text: Optional[str] = None

    if msg.is_multipart():
        for part in msg.walk():
            content_type = part.get_content_type()
            content_disposition = str(part.get("Content-Disposition", "")).lower()
            if "attachment" in content_disposition:
                continue
            if content_type == "text/plain":
                try:
                    payload_text = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="ignore")
                    break
                except Exception:
                    continue
            if content_type == "text/html" and payload_text is None:
                try:
                    html_text = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="ignore")
                    payload_text = re.sub(r"<[^>]+>", " ", html_text)
                except Exception:
                    continue
    else:
        content_type = msg.get_content_type()
        try:
            if content_type == "text/plain":
                payload_text = msg.get_payload(decode=True).decode(msg.get_content_charset() or "utf-8", errors="ignore")
            elif content_type == "text/html":
                html_text = msg.get_payload(decode=True).decode(msg.get_content_charset() or "utf-8", errors="ignore")
                payload_text = re.sub(r"<[^>]+>", " ", html_text)
        except Exception:
            payload_text = None

    return payload_text or "", message_id


def fetch_records(username: str, password: str, host: Optional[str], mode: str, limit: int, max_per_poll: int = 50, proxy_cfg: Optional[Dict[str, object]] = None) -> Tuple[List[Dict[str, Optional[str]]], Dict[str, object]]:
    """Run in a separate process to isolate SSL/socket work from the UI process.

    Returns (records, metrics) where metrics includes connect_ms and proxy info.
    """
    using_proxy = False
    proxy_desc = "direct"
    # Apply proxy inside child process if requested
    if proxy_cfg and proxy_cfg.get("enabled") and socks is not None:
        try:
            _type = str(proxy_cfg.get("type", "socks5")).lower()
            proxy_type = {
                "socks5": socks.SOCKS5,
                "socks4": socks.SOCKS4,
                "http": socks.HTTP,
            }.get(_type, socks.SOCKS5)
            socks.setdefaultproxy(
                proxy_type,
                str(proxy_cfg.get("host", "127.0.0.1")),
                int(proxy_cfg.get("port", 1080)),
                True if str(proxy_cfg.get("username", "")) or str(proxy_cfg.get("password", "")) else False,
                str(proxy_cfg.get("username", "")) or None,
                str(proxy_cfg.get("password", "")) or None,
            )
            socket.socket = socks.socksocket  # type: ignore[assignment]
            using_proxy = True
            proxy_desc = f"{_type}://{proxy_cfg.get('host')}:{proxy_cfg.get('port')}"
        except Exception:
            using_proxy = False
            proxy_desc = "direct"

    imap_server = host or f"imap.{username.split('@')[-1]}"
    imap_port = 993
    t0 = time.perf_counter()
    mail = imaplib.IMAP4_SSL(imap_server, imap_port)
    connect_ms = (time.perf_counter() - t0) * 1000
    mail.login(username, password)
    mail.select('INBOX')
    search_criteria = 'ALL' if mode.lower() == 'all' else 'UNSEEN'
    status, data = mail.uid('search', None, search_criteria)
    if status != 'OK':
        try:
            mail.logout()
        except Exception:
            pass
        return [], {"connect_ms": connect_ms, "using_proxy": using_proxy, "proxy_desc": proxy_desc}
    email_ids_all = [eid for eid in data[0].split() if eid]
    if max_per_poll and max_per_poll > 0:
        email_ids = email_ids_all[-max_per_poll:]
    else:
        email_ids = email_ids_all
    if limit and limit > 0:
        email_ids = email_ids[-limit:]

    out: List[Dict[str, Optional[str]]] = []
    for uid in email_ids:
        status, fetched = mail.uid('fetch', uid, '(BODY.PEEK[] FLAGS)')
        if status != 'OK':
            continue
        raw_bytes: Optional[bytes] = None
        uid_value: Optional[str] = uid.decode('ascii', errors='ignore') if isinstance(uid, (bytes, bytearray)) else str(uid)
        flags_seen = False
        for part in fetched:
            if isinstance(part, tuple):
                header_text = part[0].decode('utf-8', errors='ignore') if isinstance(part[0], (bytes, bytearray)) else str(part[0])
                if 'FLAGS' in header_text and r'\Seen' in header_text:
                    flags_seen = True
                raw_bytes = part[1]
        if not raw_bytes:
            continue

        text_content, message_id = extract_text_from_message_bytes(raw_bytes)
        msg = message_from_bytes(raw_bytes)
        subject_text = decode_mime_header(msg.get('Subject'))
        from_text = decode_mime_header(msg.get('From'))
        to_text = decode_mime_header(msg.get('To'))
        date_text = decode_mime_header(msg.get('Date'))

        snippet = (text_content or '').strip().replace('\r', ' ').replace('\n', ' ')
        if len(snippet) > 300:
            snippet = snippet[:300] + '…'

        # is_unread: unseen mode => treat as unread; all mode => depends on flags
        is_unread_value = (mode.lower() != 'all') or (not flags_seen)

        out.append({
            'account_username': username,
            'message_uid': uid_value,
            'message_id': message_id,
            'subject': subject_text,
            'sender': from_text,
            'recipient': to_text,
            'date': date_text,
            'body_snippet': snippet,
            'body_full': text_content,
            'code': None,  # code 提取放到主进程，或这里也可做
            'is_unread': is_unread_value,
        })

    try:
        mail.logout()
    except Exception:
        pass
    return out, {"connect_ms": connect_ms, "using_proxy": using_proxy, "proxy_desc": proxy_desc}


