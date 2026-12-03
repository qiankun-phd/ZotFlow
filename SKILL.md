---
name: zot-flow
description: >-
  End-to-end IEEE literature survey, institutional PDF retrieval, Zotero ingestion,
  Better BibTeX citekey lookup, deep-reading note writeback, and dual-track
  collection management (ZotFlow). Use whenever the user asks to search/survey
  academic papers, pull PDFs into Zotero, organize or inspect Zotero collections,
  read PDFs stored in Zotero, write structured reading notes back to Zotero,
  or invoke ZotFlow.
---

# ZotFlow — Automated IEEE ↔ Zotero Literature Survey Workflow

## Architecture & Credentials

- **IEEE Institutional Access**: Reuse `chrome-devtools` MCP under the user's active institutional IP/SSO session on `ieeexplore.ieee.org`. Never use `curl` against CloudFront-gated `stampPDF/getPDF.jsp` (returns `HTTP 418`); always fetch cleanly inside real Chrome tabs (1 fresh navigation per PDF download so Chrome never triggers multi-download throttling).
- **Zotero Local Server (`127.0.0.1:23119`)**:
  - Enable in Zotero Desktop: `Settings → Advanced → Allow other applications on this computer to communicate with Zotero`.
  - `pyzotero` (`local=True`) for fast read-only queries and physical PDF lookup inside `~/Zotero/storage/<ATT_KEY>/`.
  - Connector API v3 (`/connector/saveItems` + `/connector/saveAttachment?sessionID=...`) for 2-step metadata + binary PDF ingestion.
  - Better BibTeX JSON-RPC (`http://127.0.0.1:23119/better-bibtex/json-rpc`, method `item.citationkey`) for exact stable LaTeX citekeys.
- **Zotero Web API (Optional Write Operations)**:
  - Used for collection cross-filing, tag updates, and reading-note writeback.
  - Provide `ZOTERO_USER_ID` and `ZOTERO_API_KEY` via environment variables or macOS Keychain (`zotero-user-id`, `zotero-api-key`).
  - **SECURITY RULE**: Read credentials strictly in memory inside [scripts/zotflow.py](./scripts/zotflow.py). Never print, log, echo, or commit keys to files. Never delete existing Zotero items or user files without explicit confirmation.

## Optional Collection Aliases (`~/.config/zotflow/aliases.json`)

Copy [examples/aliases.example.json](./examples/aliases.example.json) to `~/.config/zotflow/aliases.json` to map short aliases (e.g., `INBOX`, `P1`, `P2`, `TOPIC_A`) to your own Zotero collection keys or exact names, and customize your mutually exclusive reading-stage tags (e.g., `#1_triage` → `#2_reading` → `#5_cited`).

## Standard 4-Stage Procedure

### Stage 1 — Discover & Shortlist
- Search IEEE Xplore / journal CFP pages via browser (`browser` or `chrome-devtools`) and present a concise shortlist to confirm scope before bulk downloading.

### Stage 2 — Download IEEE PDFs & Ingest Single-Copy into Zotero
1. Open each target IEEE `stamp.jsp?tp=&arnumber=<ID>` in its own tab (`navigate_page` / `new_page`, **1 download per tab**) via `chrome-devtools` to download official PDFs to `~/Downloads` and extract `xplGlobal.document.metadata` into a temporary `papers_metadata.json` (see [references/ieee_chrome_recipes.md](./references/ieee_chrome_recipes.md)).
2. Run [scripts/zotflow.py](./scripts/zotflow.py) `ingest` with `--push --file-web --cleanup-temp`:
   ```bash
   python3 ~/.gemini/config/skills/zot-flow/scripts/zotflow.py ingest \
     --meta /tmp/zotflow_stage/papers_metadata.json \
     --pdf-dir /tmp/zotflow_stage \
     --push --file-web --cleanup-temp \
     --collection P2 --collection TOPIC_A \
     --tag "#1_triage"
   ```
   - `--cleanup-temp` verifies each PDF physically exists inside `~/Zotero/storage/<ATT_KEY>/` with matching byte size before deleting the temporary download, keeping **only 1 copy on disk**.
   - Papers whose DOI already has a verified PDF in Zotero are skipped automatically (idempotent).

### Stage 3 — Deep-Read Directly from Zotero Storage & Write Notes Back
1. Resolve exact Better BibTeX citekeys and physical `~/Zotero/storage/` PDF paths for any collection:
   ```bash
   python3 ~/.gemini/config/skills/zot-flow/scripts/zotflow.py list P2
   ```
2. Read the PDFs directly via `read_file` from the reported `~/Zotero/storage/.../*.pdf` paths (no duplicate copies needed).
3. Write structured reading notes back into Zotero and update reading status:
   ```bash
   python3 ~/.gemini/config/skills/zot-flow/scripts/zotflow.py note <KEY_OR_DOI> --file /tmp/note.md
   python3 ~/.gemini/config/skills/zot-flow/scripts/zotflow.py file <KEY_OR_DOI> --status "#5_cited" --add-tag "#3_core_competitor"
   ```

### Stage 4 — Verify & Cite in LaTeX
- Run `zotflow.py tree` or `zotflow.py list <COLLECTION>` to confirm sync and retrieve exact Better BibTeX citekeys, while Better BibTeX `Keep updated` auto-exports your project collection to `refs.bib`.

## Hard-Won Guardrails (Never Repeat These Pitfalls)

1. **No `curl` on IEEE PDF endpoints**: `stampPDF/getPDF.jsp` returns CloudFront `HTTP 418` to non-browser clients. Always download via real Chrome (`chrome-devtools` MCP) under the user's institutional session.
2. **One download per fresh Chrome tab**: Calling multiple `<a download>.click()` inside one JS loop triggers Chrome's multi-download throttle—silently dropping files #2+ even when `fetch()` returns `200 OK`. Always open **1 fresh page navigation (`navigate_page` / `new_page`) per PDF**, trigger **1** download on that tab, and verify landing via `ls -lh ~/Downloads/...`.
3. **Never pass `file://` attachments in `/connector/saveItems`**: Zotero Connector silently strips `file://` URLs while returning `HTTP 201`, creating PDF-less duplicate items. Always use the 2-step Connector v3 protocol (`saveItems` with `sessionID` + per-item `id`, then `saveAttachment?sessionID=...` with raw `application/pdf` bytes + `X-Metadata`), and verify physical files under `~/Zotero/storage/<ATT_KEY>/`.
4. **Respect Local vs. Web API boundaries**: Local `pyzotero` (`127.0.0.1:23119/api`) is read-only; Connector is append-only; collection creation, renaming, cross-filing, tagging, and note creation MUST use Zotero Web API. **Never** write directly to `~/Zotero/zotero.sqlite` while Zotero is running.
5. **Single-copy disk hygiene**: Prefer `--cleanup-temp` on `zotflow.py ingest` once `~/Zotero/storage/` PDF integrity is verified, and read PDFs directly from `~/Zotero/storage/`. Never delete user files or Zotero items without explicit confirmation.

## Structured Reading Note Template (for `zotflow.py note`)

```markdown
# AI Reading Note — <FirstAuthor Year>
- **Core Problem & Scenario**: ...
- **System & Channel Model**: ...
- **Algorithm / Optimization Variables**: ...
- **Theoretical Guarantees / Theorems**: ...
- **Experiments & Baselines**: ...
- **Key Gap vs. Our Paper / Citation Angle**: ...
```
