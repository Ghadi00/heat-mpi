#!/usr/bin/env python3
"""extract_conversation.py -- turn ONE conversation from a claude.ai data export into Markdown.

claude.ai: Settings -> Privacy -> Export data. You get an e-mail with a .zip that contains
conversations.json (ALL your conversations). Do NOT commit that file: it holds every chat
you ever had. This script copies only the conversation you choose into llm_log/.

Usage:
    python3 llm_log/extract_conversation.py conversations.json --list
    python3 llm_log/extract_conversation.py conversations.json --match "heat_mpi" \
        --member Lynn --out llm_log/2026-11-21_lynn_claude_cluster-setup.md

--match picks the conversation whose title or first message contains the text
(case-insensitive); --uuid picks one by its id (shown by --list).
"""
import argparse
import json
import sys


def text_of(msg):
    """All readable content of one message: text, tool calls, tool results."""
    parts = []
    content = msg.get("content")
    if isinstance(content, list) and content:
        for c in content:
            t = c.get("type")
            if t == "text" and c.get("text"):
                parts.append(c["text"])
            elif t == "thinking":
                continue                      # the model's private reasoning, not part of the reply
            elif t == "tool_use":
                inp = json.dumps(c.get("input", {}), indent=2, ensure_ascii=False)
                parts.append(f"**[tool call: {c.get('name', '?')}]**\n````json\n{inp}\n````")
            elif t == "tool_result":
                res = c.get("content")
                if isinstance(res, list):
                    res = "\n".join(x.get("text", "") if x.get("type", "text") == "text"
                                    else f"[{x.get('type')}]" for x in res if isinstance(x, dict))
                err = " (error)" if c.get("is_error") else ""
                parts.append(f"**[tool result{err}]**\n````\n{res or ''}\n````")
            elif t == "image":
                parts.append(f"**[image: {c.get('file_uuid', '')}]**")
            elif t == "document":
                parts.append(f"**[document: {c.get('title') or c.get('file_uuid', '')}]**")
    elif msg.get("text"):
        parts.append(msg["text"])
    for a in msg.get("attachments", []) or []:
        name = a.get("file_name", "attachment")
        body = a.get("extracted_content")
        parts.append(f"**[attached file: {name}]**" + (f"\n```\n{body}\n```" if body else ""))
    for f in msg.get("files", []) or []:
        parts.append(f"**[attached image/file: {f.get('file_name', '?')}]**")
    return "\n\n".join(p for p in parts if p)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export", help="conversations.json from the claude.ai export")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--match")
    ap.add_argument("--uuid")
    ap.add_argument("--member", default="?")
    ap.add_argument("--tool", default="Claude (claude.ai)")
    ap.add_argument("--out")
    a = ap.parse_args()

    convs = json.load(open(a.export, encoding="utf-8"))
    if a.list:
        for c in convs:
            n = len(c.get("chat_messages", []))
            print(f"{c.get('uuid')}  {c.get('created_at', '')[:16]}  {n:4d} msgs  {c.get('name') or '(untitled)'}")
        return

    def first_text(c):
        msgs = c.get("chat_messages", [])
        return text_of(msgs[0]) if msgs else ""

    if a.uuid:
        hits = [c for c in convs if c.get("uuid") == a.uuid]
    elif a.match:
        m = a.match.lower()
        hits = [c for c in convs if m in (c.get("name") or "").lower() or m in first_text(c).lower()]
    else:
        sys.exit("give --list, --match or --uuid")
    if len(hits) != 1:
        print(f"{len(hits)} conversations match; use --list and --uuid", file=sys.stderr)
        for c in hits:
            print(f"  {c.get('uuid')}  {c.get('name')}", file=sys.stderr)
        sys.exit(1)
    c = hits[0]

    lines = [f"# LLM conversation: {c.get('name') or '(untitled)'}", "",
             f"* Team member: {a.member}",
             f"* Tool / model: {a.tool} (the model is named in the assistant's replies)",
             f"* Conversation id: {c.get('uuid')}",
             f"* Started: {c.get('created_at')}   Last update: {c.get('updated_at')}",
             f"* Messages: {len(c.get('chat_messages', []))}",
             "* Source: claude.ai data export, converted with llm_log/extract_conversation.py: "
             "every prompt and every response complete and unedited, including the tool calls "
             "the assistant made and their results. Images and PDFs are shown by name only; the "
             "assistant's internal reasoning ('thinking') is not part of the replies and is left out.",
             "", "---", ""]
    for msg in c.get("chat_messages", []):
        who = "User" if msg.get("sender") == "human" else "Assistant"
        body = text_of(msg) or ("*(empty message: the request was interrupted)*" if who == "User"
                                else "*(no reply text: the request was interrupted)*")
        lines += [f"## {who} — {msg.get('created_at', '')}", "", body, "", "---", ""]
    out = "\n".join(lines)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(out)
        print(f"wrote {a.out} ({len(out) // 1024} KB, {len(c.get('chat_messages', []))} messages)")
    else:
        print(out)


if __name__ == "__main__":
    main()
