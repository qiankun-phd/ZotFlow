# ZotFlow

**End-to-end AI Agent Skill & CLI for IEEE Xplore → Zotero → Better BibTeX literature survey workflows.**

ZotFlow automates the full academic research literature loop without scraping around paywalls or touching Zotero's internal SQLite database:

```text
[1. Browser Survey]         [2. Official PDF + Ingest]        [3. Deep-Read & Notes]         [4. Live LaTeX Citations]
IEEE Xplore / CFP   ──▶    Chrome (Institutional Access)  ──▶ Read directly from       ──▶   Better BibTeX Keep-Updated
Shortlist & Confirm        + Zotero Connector v3 2-Step       ~/Zotero/storage/<KEY>/        exports refs.bib for LaTeX
                           + Web API Dual-Track Filing        + Write notes back to Zotero
                           + Single-Copy Temp Cleanup
```

---

## Features

- **Institutional IEEE PDF Retrieval (Browser-Native)**: Uses Chrome DevTools MCP (`chrome-devtools`) with 1-tab-per-download isolation to avoid CloudFront `HTTP 418` blocks and Chrome's multi-download throttle.
- **Reliable Zotero Ingestion (Connector API v3 Two-Step)**: Sends clean bibliographic metadata via `/connector/saveItems`, followed by raw binary PDF upload via `/connector/saveAttachment?sessionID=...` (solving the common `file://` silent-drop pitfall).
- **Idempotent DOI Deduplication & Single-Copy Storage**: Automatically skips DOIs that already have a verified PDF in Zotero, and `--cleanup-temp` deletes temporary downloaded copies only after confirming the physical PDF exists inside `~/Zotero/storage/` with matching byte size.
- **Dual-Track Collection Filing & Tagging (Zotero Web API)**: Cross-files each paper into both a **paper project collection** (e.g., `P1`, `P2`) and **topic collections**, and manages mutually exclusive reading-stage tags (`#1_triage` → `#2_reading` → `#5_cited`).
- **Better BibTeX Citekey Resolution**: Queries Zotero's local Better BibTeX JSON-RPC (`127.0.0.1:23119/better-bibtex/json-rpc`) so agents cite the exact stable keys exported to your `refs.bib`.
- **AI Reading Note Writeback**: Converts structured Markdown reading notes into clean Zotero HTML child notes directly under each paper.

---

## Installation as an Agent Skill

Clone directly into your AI agent's global skills directory (Antigravity, Claude Code, Cursor, etc.):

```bash
git clone https://github.com/qiankun-phd/ZotFlow.git ~/.gemini/config/skills/zot-flow
pip install -r ~/.gemini/config/skills/zot-flow/requirements.txt
```

### Prerequisites

1. **Zotero Desktop (v7+)** running locally with:
   - `Settings → Advanced → Allow other applications on this computer to communicate with Zotero` enabled.
   - [Better BibTeX for Zotero](https://github.com/retorquere/zotero-better-bibtex/releases/latest) installed (recommended: right-click each project collection → *Export Collection* → *Better BibTeX* → check **Keep updated**).
2. **Zotero Web API Credentials** (required for cross-filing, tagging, and writing notes):
   - Create a private key with library/notes/write access at [zotero.org/settings/security#applications](https://www.zotero.org/settings/security#applications).
   - **macOS (Keychain — recommended, zero plaintext on disk)**:
     ```zsh
     security add-generic-password -U -a "$USER" -s "zotero-user-id" -w "<YOUR_NUMERIC_USER_ID>"
     printf "Zotero API Key: " && read -rs ZKEY && echo "" && security add-generic-password -U -a "$USER" -s "zotero-api-key" -w "$ZKEY" && unset ZKEY
     ```
   - **Linux / Windows (Environment Variables)**:
     ```bash
     export ZOTERO_USER_ID="<YOUR_NUMERIC_USER_ID>"
     export ZOTERO_API_KEY="<YOUR_API_KEY>"
     ```
3. **Optional Collection Aliases**:
   ```bash
   mkdir -p ~/.config/zotflow
   cp ~/.gemini/config/skills/zot-flow/examples/aliases.example.json ~/.config/zotflow/aliases.json
   ```
   Edit `~/.config/zotflow/aliases.json` to map short aliases (`INBOX`, `P1`, `P2`, etc.) to your own Zotero collection keys or exact names.

---

## CLI Quick Reference

```bash
# 1. View your local Zotero collection tree and configured aliases
python3 scripts/zotflow.py tree

# 2. List papers in a collection with Better BibTeX citekeys & ~/Zotero/storage PDF paths
python3 scripts/zotflow.py list P2

# 3. Push downloaded PDFs into Zotero, auto-file via Web API, and clean verified temp copies
python3 scripts/zotflow.py ingest \
  --meta /tmp/zotflow_stage/papers_metadata.json \
  --pdf-dir /tmp/zotflow_stage \
  --push --file-web --cleanup-temp \
  --collection P2 --collection TOPIC_A \
  --tag "#1_triage"

# 4. Cross-file an existing item and update its reading-stage tag
python3 scripts/zotflow.py file <ITEM_KEY_OR_DOI> --add-col TOPIC_B --status "#5_cited"

# 5. Write a Markdown reading note back under a Zotero item
python3 scripts/zotflow.py note <ITEM_KEY_OR_DOI> --file /tmp/reading_note.md
```

---

## Security & Safety Design

- **Zero hardcoded credentials**: Keys are read strictly in memory from macOS Keychain or environment variables and are never logged or written to disk.
- **Never mutates `zotero.sqlite` directly**: Reads use Zotero's official Local API, PDF ingestion uses Connector API v3, and library mutations use the official Zotero Web API.
- **No silent deletion of library items**: Existing Zotero entries are never deleted programmatically; `--cleanup-temp` only removes temporary downloaded copies after verifying the stored PDF in `~/Zotero/storage/` matches in size.

---

## Repository Structure

```text
ZotFlow/
├── SKILL.md                           # Agent Skill definition & hard-won guardrails
├── README.md                          # Documentation & setup guide
├── requirements.txt                   # Python dependencies (pyzotero, httpx)
├── LICENSE                            # MIT License
├── examples/
│   └── aliases.example.json           # Template for ~/.config/zotflow/aliases.json
├── references/
│   └── ieee_chrome_recipes.md         # Verified Chrome DevTools JS recipes for IEEE Xplore
└── scripts/
    └── zotflow.py                     # Main ZotFlow CLI
```

## License

MIT License — see [LICENSE](./LICENSE).
