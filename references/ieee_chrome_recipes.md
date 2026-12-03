# IEEE Xplore Chrome DevTools Recipes (ZotFlow)

Verified JavaScript snippets for `chrome-devtools` `evaluate_script` on `https://ieeexplore.ieee.org/...` under institutional access.

## 1. Batch-Extract Full Bibliographic Metadata (Zero Downloads)

Run on any loaded `ieeexplore.ieee.org` tab (`pageId: 1`):

```javascript
async () => {
  const papers = [
    {id: "12345678", fname: "Venue_12345678_FirstAuthorYear_ShortTag.pdf"},
  ];
  const results = [];
  for (const p of papers) {
    const html = await (await fetch(`https://ieeexplore.ieee.org/document/${p.id}`)).text();
    const m = html.match(/xplGlobal\.document\.metadata=(\{[\s\S]*?\});\s*\n/);
    const meta = m ? JSON.parse(m[1]) : {};
    results.push({
      arnumber: p.id,
      filename: p.fname,
      title: meta.title || null,
      doi: meta.doi || null,
      publicationTitle: meta.publicationTitle || null,
      volume: meta.volume || null,
      issue: meta.issue || null,
      startPage: meta.startPage || null,
      endPage: meta.endPage || null,
      publicationYear: meta.publicationYear || null,
      authors: (meta.authors || []).map(a => ({
        name: a.name,
        firstName: a.firstName,
        lastName: a.lastName,
      })),
      abstract: meta.abstract || null,
      url: `https://ieeexplore.ieee.org/document/${p.id}`,
    });
  }
  return results;
}
```

## 2. Single-Tab Official PDF Download (1 Tab = 1 Download)

Never loop multiple downloads inside one tab. Open a fresh tab with `navigate_page` or `new_page` to:
`https://ieeexplore.ieee.org/stamp/stamp.jsp?tp=&arnumber=<ARNUMBER>`

Then run exactly **one** download on that tab's `pageId`:

```javascript
async () => {
  const r = await fetch("https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber=<ARNUMBER>&ref=");
  const blob = await r.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = '<FILENAME>.pdf';
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 3000);
  return {ok: r.ok, size: blob.size, type: blob.type};
}
```

Always verify every downloaded file physically landed in `~/Downloads/` (`ls -lh ~/Downloads/<PREFIX>*.pdf && file ...`) before calling `zotflow.py ingest`.
