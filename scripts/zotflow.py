#!/usr/bin/env python3
"""ZotFlow: End-to-end IEEE PDF -> Zotero (Local Connector + BBT + Web API) CLI.

Subcommands:
  tree      Show local Zotero collection hierarchy, keys, counts, and aliases.
  list      List items in a collection with Better BibTeX citekeys & local Zotero PDF paths.
  ingest    Push paper metadata + binary PDFs into Zotero via Connector API v3,
            auto-file via Zotero Web API, and optionally clean up verified temp copies.
  file      Add collections and/or update status/role tags on an existing item via Web API.
  note      Attach a structured Markdown/HTML reading note to a Zotero item via Web API.

Configuration & Security:
  - Optional alias config: ~/.config/zotflow/aliases.json (or $ZOTFLOW_CONFIG).
  - Web API credentials: $ZOTERO_USER_ID / $ZOTERO_API_KEY env vars, or on macOS
    Keychain services `zotero-user-id` and `zotero-api-key`.
  - Credentials are read in memory only and never printed, logged, or written to disk.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any


DEFAULT_CONFIG_PATH = Path.home() / ".config" / "zotflow" / "aliases.json"
ZOTERO_STORAGE = Path(os.environ.get("ZOTERO_STORAGE_DIR", Path.home() / "Zotero" / "storage"))
DEFAULT_STAGE_TAGS = {"#1_triage", "#2_reading", "#5_cited", "#1_待筛", "#2_精读中", "#5_已引必留"}


def load_config() -> tuple[dict[str, str], set[str]]:
    cfg_path = Path(os.environ.get("ZOTFLOW_CONFIG", DEFAULT_CONFIG_PATH))
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            aliases = {str(k): str(v) for k, v in (data.get("aliases") or {}).items()}
            stages = set(data.get("stage_tags") or DEFAULT_STAGE_TAGS)
            return aliases, stages
        except Exception:
            pass
    return {}, set(DEFAULT_STAGE_TAGS)


COLLECTION_ALIASES, STAGE_TAGS = load_config()
KEY_TO_ALIAS = {v: k for k, v in COLLECTION_ALIASES.items()}


def read_credential(env_name: str, keychain_service: str) -> str:
    val = os.environ.get(env_name, "").strip()
    if val:
        return val
    if sys.platform == "darwin":
        try:
            return subprocess.check_output(
                ["security", "find-generic-password", "-s", keychain_service, "-w"],
                stderr=subprocess.DEVNULL,
            ).decode("utf-8").strip()
        except Exception:
            pass
    raise SystemExit(
        f"Missing credential: set {env_name} env var or macOS Keychain item '{keychain_service}'."
    )


def get_local_zotero():
    from pyzotero import Zotero
    return Zotero("0", "user", local=True)


def get_web_zotero():
    from pyzotero import Zotero
    uid = read_credential("ZOTERO_USER_ID", "zotero-user-id")
    key = read_credential("ZOTERO_API_KEY", "zotero-api-key")
    return Zotero(uid, "user", key)


def bbt_citekeys(item_keys: list[str]) -> dict[str, str]:
    if not item_keys:
        return {}
    try:
        import httpx
        r = httpx.post(
            "http://127.0.0.1:23119/better-bibtex/json-rpc",
            json={"jsonrpc": "2.0", "method": "item.citationkey", "params": [item_keys], "id": 1},
            timeout=5.0,
        )
        if r.status_code == 200:
            return r.json().get("result") or {}
    except Exception:
        pass
    return {}


def resolve_collection_key(zot, target: str) -> str | None:
    mapped = COLLECTION_ALIASES.get(target) or COLLECTION_ALIASES.get(target.upper()) or target
    cols = [c for c in zot.everything(zot.collections()) if not c["data"].get("deleted")]
    for c in cols:
        if c["key"] == mapped or c["data"].get("name") == mapped:
            return c["key"]
    return None


def find_storage_pdf(zot_local, parent_key: str) -> tuple[str | None, Path | None]:
    for c in zot_local.children(parent_key):
        d = c.get("data", {})
        if d.get("contentType") != "application/pdf":
            continue
        att_key = c["key"]
        fname = d.get("filename")
        folder = ZOTERO_STORAGE / att_key
        if fname and (folder / fname).exists():
            return att_key, (folder / fname)
        if folder.exists():
            pdfs = list(folder.glob("*.pdf"))
            if pdfs:
                return att_key, pdfs[0]
    return None, None


def cmd_tree(_args: argparse.Namespace) -> int:
    zot = get_local_zotero()
    cols = zot.everything(zot.collections())
    by_parent: dict[str | None, list[tuple[str, str, int]]] = defaultdict(list)
    for c in cols:
        d = c["data"]
        by_parent[d.get("parentCollection") or None].append(
            (d.get("name", ""), c["key"], c.get("meta", {}).get("numItems", 0))
        )

    def dump(parent: str | None = None, indent: int = 0) -> None:
        for name, k, num in sorted(by_parent[parent], key=lambda x: x[0]):
            alias = f" (alias: {KEY_TO_ALIAS[k]})" if k in KEY_TO_ALIAS else ""
            print(f"{'  ' * indent}- {name} [{k}] ({num}){alias}")
            dump(k, indent + 1)

    dump(None, 0)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    zot = get_local_zotero()
    ck = resolve_collection_key(zot, args.collection)
    if not ck:
        print(f"Collection not found: {args.collection}", file=sys.stderr)
        return 1
    items = [
        it for it in zot.everything(zot.collection_items_top(ck))
        if it["data"].get("itemType") not in ("attachment", "note")
    ]
    ckeys = bbt_citekeys([it["key"] for it in items])
    rows: list[dict[str, Any]] = []
    for it in items:
        k = it["key"]
        d = it["data"]
        att_key, pdf_path = find_storage_pdf(zot, k)
        tags = [t["tag"] for t in (d.get("tags") or [])]
        status_tags = [t for t in tags if t.startswith("#")]
        rows.append({
            "key": k,
            "citekey": ckeys.get(k) or "",
            "year": d.get("date", ""),
            "title": d.get("title", ""),
            "journal": d.get("publicationTitle", ""),
            "doi": d.get("DOI", ""),
            "status_tags": status_tags,
            "attachment_key": att_key,
            "pdf_path": str(pdf_path) if pdf_path else None,
            "pdf_mb": round(pdf_path.stat().st_size / (1024 * 1024), 2) if pdf_path and pdf_path.exists() else None,
        })
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    print(f"Collection {args.collection} [{ck}] -> {len(rows)} papers:")
    for i, r in enumerate(rows, 1):
        pdf_str = f"{r['pdf_mb']} MB -> {r['pdf_path']}" if r["pdf_path"] else "NO PDF"
        print(f"{i}. [{r['key']}] @{r['citekey'] or 'n/a'} ({r['year']}) {r['title']}")
        print(f"   DOI: {r['doi']} | Tags: {r['status_tags']}")
        print(f"   PDF: {pdf_str}")
    return 0


def make_citekey_fallback(paper: dict[str, Any]) -> str:
    authors = paper.get("authors") or []
    last = (authors[0].get("lastName") or authors[0].get("name", "Anon").split()[-1]) if authors else "Anon"
    last = re.sub(r"[^A-Za-z0-9]", "", last) or "Anon"
    year = str(paper.get("publicationYear") or "2026")
    stop = {"a", "an", "the", "for", "of", "in", "on", "to", "via", "with", "and"}
    words = [w for w in re.findall(r"[A-Za-z0-9]+", paper.get("title") or "Paper") if w.lower() not in stop]
    return f"{last}{year}{''.join(w.capitalize() for w in words[:2])}"


def write_bibtex(papers: list[dict[str, Any]], out_bib: Path) -> None:
    entries: list[str] = []
    for p in papers:
        key = make_citekey_fallback(p)
        authors = " and ".join(
            f"{a.get('lastName', '')}, {a.get('firstName', '')}".strip(", ")
            if a.get("lastName") else a.get("name", "")
            for a in (p.get("authors") or [])
        )
        pages = f"{p['startPage']}--{p['endPage']}" if p.get("startPage") and p.get("endPage") else ""
        lines = [
            f"@article{{{key},",
            f"  author  = {{{authors}}},",
            f"  title   = {{{p.get('title', '')}}},",
            f"  journal = {{{p.get('publicationTitle', '')}}},",
            f"  year    = {{{p.get('publicationYear', '')}}},",
        ]
        if p.get("volume"):
            lines.append(f"  volume  = {{{p['volume']}}},")
        if p.get("issue"):
            lines.append(f"  number  = {{{p['issue']}}},")
        if pages:
            lines.append(f"  pages   = {{{pages}}},")
        if p.get("doi"):
            lines.append(f"  doi     = {{{p['doi']}}},")
        if p.get("url"):
            lines.append(f"  url     = {{{p['url']}}},")
        lines[-1] = lines[-1].rstrip(",")
        lines.append("}")
        entries.append("\n".join(lines))
    out_bib.write_text("\n\n".join(entries) + "\n", encoding="utf-8")


def check_zotero_local() -> tuple[bool, str]:
    try:
        import httpx
        r = httpx.get("http://127.0.0.1:23119/connector/ping", timeout=2.0)
        return (r.status_code == 200), f"HTTP {r.status_code}"
    except Exception as exc:
        return False, str(exc)


def local_doi_pdf_map() -> dict[str, tuple[str, Path]]:
    out: dict[str, tuple[str, Path]] = {}
    try:
        zot = get_local_zotero()
        for it in zot.everything(zot.top()):
            doi = (it.get("data", {}).get("DOI") or "").strip().lower()
            if not doi:
                continue
            _, pdf_path = find_storage_pdf(zot, it["key"])
            if pdf_path and pdf_path.exists() and pdf_path.stat().st_size > 10_000:
                out[doi] = (it["key"], pdf_path)
    except Exception:
        pass
    return out


def push_via_connector(papers: list[dict[str, Any]], pdf_dir: Path, tags: list[str]) -> bool:
    import httpx

    existing = local_doi_pdf_map()
    pending = [p for p in papers if (p.get("doi") or "").strip().lower() not in existing]
    if not pending:
        print("All papers already exist in Zotero with verified PDF attachments.")
        return True

    session_id = uuid.uuid4().hex[:12]
    zotero_items: list[dict[str, Any]] = []
    pairs: list[tuple[str, dict[str, Any], Path]] = []

    for idx, p in enumerate(pending):
        tmp_id = f"item-{p.get('arnumber') or idx}"
        creators = [
            {
                "creatorType": "author",
                "firstName": a.get("firstName") or "",
                "lastName": a.get("lastName") or a.get("name", ""),
            }
            for a in (p.get("authors") or [])
        ]
        pages = f"{p['startPage']}-{p['endPage']}" if p.get("startPage") and p.get("endPage") else ""
        zotero_items.append({
            "id": tmp_id,
            "itemType": p.get("itemType") or "journalArticle",
            "title": p.get("title") or "",
            "creators": creators,
            "publicationTitle": p.get("publicationTitle") or "",
            "volume": str(p.get("volume") or ""),
            "issue": str(p.get("issue") or ""),
            "pages": pages,
            "date": str(p.get("publicationYear") or ""),
            "DOI": p.get("doi") or "",
            "url": p.get("url") or "",
            "abstractNote": p.get("abstract") or "",
            "tags": [{"tag": t} for t in tags],
            "attachments": [],
        })
        fname = p.get("filename")
        if fname and (pdf_dir / fname).exists():
            pairs.append((tmp_id, p, (pdf_dir / fname).resolve()))

    r = httpx.post(
        "http://127.0.0.1:23119/connector/saveItems",
        json={"sessionID": session_id, "uri": "https://ieeexplore.ieee.org/", "items": zotero_items},
        headers={"X-Zotero-Connector-API-Version": "3"},
        timeout=30.0,
    )
    print(f"Connector saveItems ({len(zotero_items)} items) -> HTTP {r.status_code}")
    if r.status_code not in (200, 201):
        print(f"  Error: {r.text[:250]}")
        return False

    ok_all = True
    for tmp_id, p, pdf_path in pairs:
        meta = {
            "sessionID": session_id,
            "id": f"att-{tmp_id}",
            "parentItemID": tmp_id,
            "title": pdf_path.name,
            "url": p.get("url") or "https://ieeexplore.ieee.org/",
            "contentType": "application/pdf",
        }
        ra = httpx.post(
            f"http://127.0.0.1:23119/connector/saveAttachment?sessionID={session_id}",
            content=pdf_path.read_bytes(),
            headers={
                "Content-Type": "application/pdf",
                "X-Zotero-Connector-API-Version": "3",
                "X-Metadata": json.dumps(meta),
            },
            timeout=60.0,
        )
        print(f"  saveAttachment {pdf_path.name} -> HTTP {ra.status_code}")
        if ra.status_code not in (200, 201):
            ok_all = False
    return ok_all


def file_via_web_api(dois: list[str], collections: list[str], tags: list[str], wait_sec: int = 8) -> None:
    if not dois or not collections:
        return
    if wait_sec > 0:
        time.sleep(wait_sec)
    zot = get_web_zotero()
    col_keys = [k for c in collections if (k := resolve_collection_key(zot, c))]
    if not col_keys:
        print(f"  [warn] No matching Zotero collections found for {collections}")
        return
    want = {d.strip().lower() for d in dois if d}
    updated = 0
    for it in zot.everything(zot.top()):
        d = it["data"]
        doi = (d.get("DOI") or "").strip().lower()
        if doi not in want:
            continue
        cur_cols = list(d.get("collections") or [])
        changed = False
        for ck in col_keys:
            if ck not in cur_cols:
                cur_cols.append(ck)
                changed = True
        cur_tags = {t["tag"] for t in (d.get("tags") or [])}
        for tg in tags:
            if tg not in cur_tags:
                cur_tags.add(tg)
                changed = True
        if changed:
            d["collections"] = cur_cols
            d["tags"] = [{"tag": t} for t in sorted(cur_tags)]
            zot.update_item(it)
            updated += 1
    print(f"Web API auto-filed {updated}/{len(want)} items into {col_keys}.")


def cmd_ingest(args: argparse.Namespace) -> int:
    papers = json.loads(args.meta.read_text(encoding="utf-8"))
    args.pdf_dir.mkdir(parents=True, exist_ok=True)
    tags = args.tag or ["#1_triage"]
    collections = args.collection or (["INBOX"] if "INBOX" in COLLECTION_ALIASES else [])

    local_sizes: dict[str, int] = {}
    missing: list[str] = []
    for p in papers:
        fname = p.get("filename")
        if not fname:
            continue
        dst = args.pdf_dir / fname
        src = args.collect_from / fname
        if not dst.exists() and src.exists():
            shutil.move(str(src), str(dst))
        if dst.exists():
            local_sizes[fname] = dst.stat().st_size
        else:
            missing.append(fname)

    if args.write_bib:
        write_bibtex(papers, args.pdf_dir / "survey.bib")
    print(f"Papers: {len(papers)} | Local PDFs ready: {len(local_sizes)}/{len(papers)} | Missing: {missing}")

    if args.push:
        ok, msg = check_zotero_local()
        print(f"Zotero local server: {msg}")
        if not ok:
            return 1
        pushed = push_via_connector(papers, args.pdf_dir, tags)
        if pushed and args.file_web and collections:
            file_via_web_api([p.get("doi", "") for p in papers], collections, tags)
        if pushed and args.cleanup_temp:
            zmap = local_doi_pdf_map()
            removed = 0
            for p in papers:
                doi = (p.get("doi") or "").strip().lower()
                fname = p.get("filename")
                if not fname or doi not in zmap:
                    continue
                _, zpdf = zmap[doi]
                temp_pdf = args.pdf_dir / fname
                if temp_pdf.exists() and zpdf.exists():
                    zsize = zpdf.stat().st_size
                    tsize = temp_pdf.stat().st_size
                    if zsize > 10_000 and abs(zsize - tsize) / max(tsize, 1) < 0.05:
                        temp_pdf.unlink()
                        removed += 1
            print(f"Single-copy cleanup: removed {removed} verified temporary PDFs (retained in Zotero storage).")
    elif args.file_web and collections:
        file_via_web_api([p.get("doi", "") for p in papers], collections, tags, wait_sec=0)
    return 0


def find_web_item(zot, key_or_doi: str) -> dict[str, Any] | None:
    if "/" not in key_or_doi and len(key_or_doi) == 8:
        try:
            return zot.item(key_or_doi)
        except Exception:
            pass
    want = key_or_doi.strip().lower()
    for it in zot.everything(zot.top()):
        if (it["data"].get("DOI") or "").strip().lower() == want:
            return it
    return None


def cmd_file(args: argparse.Namespace) -> int:
    zot = get_web_zotero()
    it = find_web_item(zot, args.target)
    if not it:
        print(f"Item not found: {args.target}", file=sys.stderr)
        return 1
    d = it["data"]
    cur_cols = list(d.get("collections") or [])
    for c in args.add_col:
        ck = resolve_collection_key(zot, c)
        if ck and ck not in cur_cols:
            cur_cols.append(ck)
    d["collections"] = cur_cols

    cur_tags = {t["tag"] for t in (d.get("tags") or [])}
    if args.status:
        if args.status in STAGE_TAGS:
            cur_tags -= STAGE_TAGS
        cur_tags.add(args.status)
    for t in args.add_tag:
        cur_tags.add(t)
    d["tags"] = [{"tag": t} for t in sorted(cur_tags)]
    zot.update_item(it)
    print(f"Updated [{it['key']}] cols={cur_cols} status/tags={[t for t in sorted(cur_tags) if t.startswith('#')]}")
    return 0


def md_to_zotero_html(md_text: str) -> str:
    out: list[str] = []
    in_ul = False
    for raw in md_text.splitlines():
        line = raw.strip()
        if not line:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            continue
        escaped = html.escape(line)
        escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
        escaped = re.sub(r"`(.+?)`", r"<code>\1</code>", escaped)
        if line.startswith("### "):
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append(f"<h3>{escaped[4:]}</h3>")
        elif line.startswith("## "):
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append(f"<h2>{escaped[3:]}</h2>")
        elif line.startswith("# "):
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append(f"<h1>{escaped[2:]}</h1>")
        elif line.startswith("- ") or line.startswith("* "):
            if not in_ul:
                out.append("<ul>"); in_ul = True
            out.append(f"<li>{escaped[2:]}</li>")
        else:
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append(f"<p>{escaped}</p>")
    if in_ul:
        out.append("</ul>")
    return "\n".join(out)


def cmd_note(args: argparse.Namespace) -> int:
    zot = get_web_zotero()
    it = find_web_item(zot, args.target)
    if not it:
        print(f"Parent item not found: {args.target}", file=sys.stderr)
        return 1
    raw = args.file.read_text(encoding="utf-8")
    body = raw if args.html else md_to_zotero_html(raw)
    note = zot.item_template("note")
    note["note"] = body
    note["parentItem"] = it["key"]
    res = zot.create_items([note])
    print(f"Created Zotero note -> parent={it['key']} ({it['data'].get('title','')[:45]}), note_key={res['successful']['0']['key']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="zotflow", description="ZotFlow: IEEE <-> Zotero automation CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("tree", help="Print local Zotero collection tree and configured aliases")

    p_list = sub.add_parser("list", help="List papers in a collection with BBT citekeys and Zotero PDF paths")
    p_list.add_argument("collection", help="Collection alias, exact name, or 8-char Zotero key")
    p_list.add_argument("--json", action="store_true")

    p_ing = sub.add_parser("ingest", help="Push papers + binary PDFs into Zotero and auto-file")
    p_ing.add_argument("--meta", required=True, type=Path)
    p_ing.add_argument("--pdf-dir", required=True, type=Path)
    p_ing.add_argument("--collect-from", type=Path, default=Path.home() / "Downloads")
    p_ing.add_argument("--collection", action="append", default=[])
    p_ing.add_argument("--tag", action="append", default=[])
    p_ing.add_argument("--push", action="store_true")
    p_ing.add_argument("--file-web", action="store_true")
    p_ing.add_argument("--cleanup-temp", action="store_true", help="Remove verified temp PDFs after confirming Zotero storage copy")
    p_ing.add_argument("--write-bib", action="store_true")

    p_file = sub.add_parser("file", help="Cross-file or update reading-status tags on an existing item")
    p_file.add_argument("target", help="Zotero 8-char item key or DOI")
    p_file.add_argument("--add-col", action="append", default=[])
    p_file.add_argument("--status", help="Stage tag (replaces prior stage tag)")
    p_file.add_argument("--add-tag", action="append", default=[])

    p_note = sub.add_parser("note", help="Write a Markdown/HTML reading note under a Zotero item")
    p_note.add_argument("target", help="Zotero 8-char item key or DOI")
    p_note.add_argument("--file", required=True, type=Path)
    p_note.add_argument("--html", action="store_true")

    args = ap.parse_args()
    handlers = {
        "tree": cmd_tree,
        "list": cmd_list,
        "ingest": cmd_ingest,
        "file": cmd_file,
        "note": cmd_note,
    }
    return handlers[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
