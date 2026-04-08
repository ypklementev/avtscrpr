"""
Minimal HTML dashboard — no JS frameworks, just server-rendered Jinja2.

Routes:
  GET /          → dashboard overview
  GET /ui/phones → table of extracted phone numbers
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.api.deps import get_repo
from app.db.repository import ListingRepository
from app.worker.queue import task_queue

router = APIRouter(tags=["ui"])

# ── Inline templates (no separate files needed) ──────────────────────────────

_BASE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Avito Scraper</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: system-ui, sans-serif; background: #f4f6f9; color: #1a1a2e; }}
  header {{ background: #16213e; color: #fff; padding: 1rem 2rem; display: flex; align-items: center; gap: 1rem; }}
  header h1 {{ font-size: 1.3rem; }}
  nav a {{ color: #a8dadc; text-decoration: none; margin-right: 1rem; font-size: 0.9rem; }}
  nav a:hover {{ text-decoration: underline; }}
  main {{ padding: 2rem; max-width: 1100px; margin: 0 auto; }}
  .card {{ background: #fff; border-radius: 8px; padding: 1.5rem; margin-bottom: 1.5rem;
           box-shadow: 0 1px 4px rgba(0,0,0,.08); }}
  .stats {{ display: flex; gap: 1rem; flex-wrap: wrap; }}
  .stat {{ background: #e8f4f8; border-radius: 6px; padding: 1rem 1.5rem; flex: 1; min-width: 140px; }}
  .stat h3 {{ font-size: 2rem; color: #0f3460; }}
  .stat p {{ font-size: 0.8rem; color: #555; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
  th {{ background: #16213e; color: #fff; padding: 0.6rem 0.8rem; text-align: left; }}
  td {{ padding: 0.55rem 0.8rem; border-bottom: 1px solid #eee; }}
  tr:hover td {{ background: #f0f8ff; }}
  .btn {{ display: inline-block; padding: 0.5rem 1.2rem; border-radius: 5px;
          background: #0f3460; color: #fff; text-decoration: none;
          font-size: 0.85rem; cursor: pointer; border: none; }}
  .btn:hover {{ background: #16213e; }}
  .phone {{ color: #0f7b6c; font-weight: 600; }}
  .na {{ color: #bbb; }}
</style>
</head>
<body>
<header>
  <h1>🏍️ Avito Scraper</h1>
  <nav>
    <a href="/">Dashboard</a>
    <a href="/ui/phones">Phone Numbers</a>
    <a href="/docs">API Docs</a>
  </nav>
</header>
<main>{content}</main>
</body>
</html>"""


@router.get("/", response_class=HTMLResponse)
async def dashboard(
    repo: ListingRepository = Depends(get_repo),
) -> HTMLResponse:
    total = await repo.count()
    queue_len = await task_queue.queue_length()
    all_listings = await repo.list_all(limit=20)
    with_phone = sum(1 for l in await repo.list_all(limit=10000) if l.phone_number)

    rows = ""
    for l in all_listings:
        phone_cell = (
            f'<span class="phone">{l.phone_number}</span>'
            if l.phone_number
            else '<span class="na">—</span>'
        )
        fetched = l.last_fetched_at.strftime("%Y-%m-%d %H:%M") if l.last_fetched_at else "—"
        rows += (
            f"<tr><td>{l.id}</td>"
            f'<td><a href="{l.url}" target="_blank">{(l.title or l.url)[:60]}</a></td>'
            f"<td>{phone_cell}</td>"
            f"<td>{fetched}</td>"
            f"<td>{l.fail_count}</td></tr>\n"
        )

    content = f"""
    <div class="card">
      <div class="stats">
        <div class="stat"><h3>{total}</h3><p>Total listings</p></div>
        <div class="stat"><h3>{with_phone}</h3><p>Phones extracted</p></div>
        <div class="stat"><h3>{queue_len}</h3><p>Queue depth</p></div>
      </div>
    </div>

    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:1rem;">
        <h2>Recent Listings</h2>
        <form method="post" action="/tasks/refresh-category">
          <button class="btn" type="submit">⟳ Refresh Category</button>
        </form>
      </div>
      <table>
        <thead><tr><th>#</th><th>Title / URL</th><th>Phone</th><th>Last Fetched</th><th>Fails</th></tr></thead>
        <tbody>{rows or "<tr><td colspan=5>No listings yet. Trigger a category refresh.</td></tr>"}</tbody>
      </table>
    </div>
    """
    return HTMLResponse(_BASE.format(content=content))


@router.get("/ui/phones", response_class=HTMLResponse)
async def phones_page(
    repo: ListingRepository = Depends(get_repo),
) -> HTMLResponse:
    all_listings = await repo.list_all(limit=1000)
    with_phone = [l for l in all_listings if l.phone_number]

    rows = ""
    for l in with_phone:
        fetched = l.last_fetched_at.strftime("%Y-%m-%d %H:%M") if l.last_fetched_at else "—"
        rows += (
            f"<tr>"
            f'<td><a href="{l.url}" target="_blank">{(l.title or l.url)[:70]}</a></td>'
            f'<td class="phone">{l.phone_number}</td>'
            f"<td>{fetched}</td></tr>\n"
        )

    content = f"""
    <div class="card">
      <h2 style="margin-bottom:1rem">Extracted Phone Numbers ({len(with_phone)})</h2>
      <table>
        <thead><tr><th>Listing</th><th>Phone Number</th><th>Fetched At</th></tr></thead>
        <tbody>{rows or "<tr><td colspan=3>No phone numbers extracted yet.</td></tr>"}</tbody>
      </table>
    </div>
    """
    return HTMLResponse(_BASE.format(content=content))
