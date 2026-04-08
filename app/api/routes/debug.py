"""
GET /debug/captures          → HTML gallery of all saved captures
GET /debug/captures/{stem}   → side-by-side screenshot + HTML source viewer
GET /debug/screenshot/{stem} → raw PNG
GET /debug/html/{stem}       → raw HTML source
"""

import html as html_lib
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from app.scraper.debug import CAPTURE_DIR, list_captures

router = APIRouter(prefix="/debug", tags=["debug"])

_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: system-ui, sans-serif; background: #0d1117; color: #e6edf3; }
header { background: #161b22; border-bottom: 1px solid #30363d;
         padding: .8rem 1.5rem; display: flex; align-items: center; gap: 1.5rem; }
header h1 { font-size: 1rem; color: #58a6ff; }
header a  { color: #8b949e; text-decoration: none; font-size: .85rem; }
header a:hover { color: #e6edf3; }
main { padding: 1.5rem; max-width: 1400px; margin: 0 auto; }

/* ── Gallery ── */
.toolbar { display:flex; gap:.6rem; margin-bottom:1rem; flex-wrap:wrap; align-items:center; }
.toolbar input { background:#161b22; border:1px solid #30363d; color:#e6edf3;
                 border-radius:6px; padding:.4rem .8rem; font-size:.85rem; width:280px; }
.toolbar input:focus { outline:none; border-color:#58a6ff; }
.count { color:#8b949e; font-size:.82rem; margin-left:auto; }

.grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(280px,1fr)); gap:1rem; }

.card { background:#161b22; border:1px solid #30363d; border-radius:8px;
        overflow:hidden; cursor:pointer; transition:border-color .15s, transform .15s; }
.card:hover { border-color:#58a6ff; transform:translateY(-2px); }
.card a { text-decoration:none; color:inherit; display:block; }

.thumb { width:100%; height:160px; object-fit:cover; object-position:top;
         background:#0d1117; display:block; }
.thumb-placeholder { width:100%; height:160px; background:#21262d;
                     display:flex; align-items:center; justify-content:center;
                     color:#484f58; font-size:.8rem; }
.card-body { padding:.7rem .9rem; }
.card-stem { font-size:.78rem; font-family:monospace; color:#8b949e;
             white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.badge { display:inline-block; padding:.15rem .5rem; border-radius:4px;
         font-size:.7rem; margin-top:.35rem; }
.badge-ok  { background:#1a3a2a; color:#3fb950; }
.badge-err { background:#3a1a1a; color:#f85149; }

/* ── Viewer ── */
.viewer-grid { display:grid; grid-template-columns:1fr 1fr;
               height:calc(100vh - 52px); }
.pane { overflow:auto; }
.pane-header { position:sticky; top:0; background:#161b22;
               border-bottom:1px solid #30363d; padding:.5rem 1rem;
               font-size:.78rem; color:#8b949e; display:flex; gap:1rem;
               align-items:center; z-index:10; }
.pane-header a { color:#58a6ff; }
.pane img { max-width:100%; display:block; }
pre { font-size:.75rem; line-height:1.55; white-space:pre-wrap;
      word-break:break-all; padding:1rem; color:#cdd6f4; }
"""


@router.get("/captures", response_class=HTMLResponse)
async def gallery() -> HTMLResponse:
    captures = list_captures()

    cards = ""
    for c in captures:
        stem = c["stem"]
        # Derive a human label: "category_p1_loaded  ·  143012"
        parts = stem.split("_", 1)
        time_part = parts[0] if parts else stem
        label_part = parts[1] if len(parts) > 1 else ""

        has_png  = c["png"] is not None
        has_html = c["html"] is not None

        thumb = (
            f'<img class="thumb" src="/debug/screenshot/{stem}" loading="lazy">'
            if has_png else
            '<div class="thumb-placeholder">no screenshot</div>'
        )
        badge_png  = '<span class="badge badge-ok">PNG</span>'  if has_png  else '<span class="badge badge-err">no PNG</span>'
        badge_html = '<span class="badge badge-ok">HTML</span>' if has_html else '<span class="badge badge-err">no HTML</span>'

        cards += f"""
        <div class="card" data-stem="{stem}">
          <a href="/debug/captures/{stem}">
            {thumb}
            <div class="card-body">
              <div class="card-stem" title="{stem}">
                <strong style="color:#e6edf3">{label_part or stem}</strong>
                &nbsp;<span style="color:#484f58">{time_part}</span>
              </div>
              <div style="margin-top:.3rem">{badge_png}{badge_html}</div>
            </div>
          </a>
        </div>"""

    page = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>Debug Captures</title>
<style>{_CSS}</style>
</head>
<body>
<header>
  <h1>🔍 Debug Captures</h1>
  <a href="/">← dashboard</a>
</header>
<main>
  <div class="toolbar">
    <input id="filter" placeholder="Filter by name…" oninput="filterCards(this.value)">
    <span class="count" id="count">{len(captures)} captures</span>
  </div>
  <div class="grid" id="grid">{cards or '<p style="color:#8b949e">No captures yet. Trigger a scrape first.</p>'}</div>
</main>
<script>
  function filterCards(q) {{
    q = q.toLowerCase();
    let visible = 0;
    document.querySelectorAll('.card').forEach(c => {{
      const show = !q || c.dataset.stem.toLowerCase().includes(q);
      c.style.display = show ? '' : 'none';
      if (show) visible++;
    }});
    document.getElementById('count').textContent = visible + ' captures';
  }}
</script>
</body>
</html>"""
    return HTMLResponse(page)


@router.get("/captures/{stem}", response_class=HTMLResponse)
async def viewer(stem: str) -> HTMLResponse:
    png       = CAPTURE_DIR / f"{stem}.png"
    html_file = CAPTURE_DIR / f"{stem}.html"

    screenshot_tag = (
        f'<img src="/debug/screenshot/{stem}" alt="screenshot">'
        if png.exists() else
        '<p style="padding:1rem;color:#484f58">No screenshot saved.</p>'
    )

    raw_html = ""
    if html_file.exists():
        raw_html = html_file.read_text(encoding="utf-8", errors="replace")
    escaped = html_lib.escape(raw_html[:300_000])

    size_label = f"{len(raw_html):,} chars" if raw_html else "empty"

    page = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>{stem}</title>
<style>{_CSS}</style>
</head>
<body>
<header>
  <h1>🔍 Debug Captures</h1>
  <a href="/debug/captures">← all captures</a>
  <span style="color:#484f58;font-size:.82rem;font-family:monospace">{stem}</span>
  <span style="margin-left:auto;display:flex;gap:.8rem">
    <a href="/debug/screenshot/{stem}" target="_blank">full PNG ↗</a>
    <a href="/debug/html/{stem}"       target="_blank">raw HTML ↗</a>
  </span>
</header>
<div class="viewer-grid">
  <div class="pane" style="border-right:1px solid #30363d">
    <div class="pane-header">Screenshot</div>
    {screenshot_tag}
  </div>
  <div class="pane">
    <div class="pane-header">
      HTML source &nbsp;<span style="color:#484f58">({size_label})</span>
    </div>
    <pre>{escaped}</pre>
  </div>
</div>
</body>
</html>"""
    return HTMLResponse(page)


@router.get("/screenshot/{stem}")
async def get_screenshot(stem: str) -> FileResponse:
    path = CAPTURE_DIR / f"{stem}.png"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return FileResponse(str(path), media_type="image/png")


@router.get("/html/{stem}")
async def get_html_source(stem: str) -> HTMLResponse:
    path = CAPTURE_DIR / f"{stem}.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="HTML capture not found")
    return HTMLResponse(path.read_text(encoding="utf-8", errors="replace"))