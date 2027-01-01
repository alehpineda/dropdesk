#!/usr/bin/env python3
"""MTG Drops static site builder. Usage: python3 build.py  -> dist/"""
import json, html, os, re, shutil, urllib.parse, datetime, hashlib
# TCGplayer Impact (contract accepted 2026-10-31). Tracking link from Active Contracts.
# Deep links append ?u=<percent-encoded landing page> (Impact: "Create a Deep Link for an Ad").
# Path is /c/{partner}/{ad}/{campaign}. The old www.tcgplayer.com ?partner= query is not this program.
IMPACT_PARTNER_ID = "7984768"         # Impact account / media partner id
IMPACT_AD_ID = "1780961"
IMPACT_CAMPAIGN_ID = "21018"
IMPACT_MEDIA_PROPERTY_ID = "9018299"  # mtgdrops.com channel in Create-a-link; not a tracking-path segment
TCG_IMPACT_BASE = f"https://partner.tcgplayer.com/c/{IMPACT_PARTNER_ID}/{IMPACT_AD_ID}/{IMPACT_CAMPAIGN_ID}"
SITE_URL = "https://mtgdrops.com"
BASE = ""  # site served at the domain root (mtgdrops.com)
CONTEXT7_ASK_URL = "https://context7.com/api/v2/ask?siteKey=ask_1bb1972ef8ba0c552c4ec616"
CONTEXT7_SITE_KEY = CONTEXT7_ASK_URL.split("siteKey=", 1)[1]
CONTEXT7_NOTE = f"This site has a search endpoint: {CONTEXT7_ASK_URL}&query=<URL-encoded question>. It returns documentation that answers the question, with a source link for each part. No API key is needed. If nothing matches, it says so."
E = html.escape
data = sorted(json.load(open("data/releases.json")), key=lambda r: r["release_date"])
# ---- Official store buy-button state per product (stock-check-rules.md). Optional releases.json fields:
#   "store_cta": "COMING_SOON"            hold: the sale is not open while the store button still reads Coming soon
#   "store_cta_products": {"<pid>": "SOLD_OUT" | "AVAILABLE" | "COMING_SOON", ...}  one state per official product page
#   "store_cta_checked": ISO time (CT offset) when those states were read
# Stock comes only from the product page buy-button init(...) state. Fail closed: unknown states or product ids stop the build.
STORE_CTA_STATES = {"AVAILABLE", "SOLD_OUT", "COMING_SOON"}
STORE_CTA_SCHEMA = {"AVAILABLE": "https://schema.org/InStock", "SOLD_OUT": "https://schema.org/SoldOut", "COMING_SOON": "https://schema.org/OutOfStock"}
def store_pid(u):
    m = re.search(r"/product/(\d+)", u or "")
    return m.group(1) if m else None
def store_cta_hold(r):
    """True while the store button says Coming soon: the release-level hold, or every per-product CTA still COMING_SOON."""
    if r.get("store_cta") == "COMING_SOON": return True
    m = r.get("store_cta_products") or {}
    return bool(m) and all(v == "COMING_SOON" for v in m.values())
def store_cta_of(r, p):
    m = r.get("store_cta_products")
    if not m: return None
    pid = store_pid(p.get("url"))
    if pid not in m: raise SystemExit(f"{r['slug']}: price '{p.get('label')}' has no store_cta_products entry (product id {pid})")
    return m[pid]
def store_cta_time(r):
    from zoneinfo import ZoneInfo
    dt = datetime.datetime.fromisoformat(r["store_cta_checked"]).astimezone(ZoneInfo("America/Chicago"))
    return f"{(dt.hour % 12) or 12}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'} CT, {MON[dt.month-1]} {dt.day}"
def _cta_family(label):
    lab = re.sub(r",\s*(non-foil|foil)$", "", label, flags=re.I)
    return "the bundles" if "bundle" in lab.lower() else lab
def _join_and(xs):
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]
def store_cta_summary(r):
    """Short stock line from the per-product CTAs, e.g. 'most items sold out, Bound by Fate still available as of 6:04 AM CT, Dec 17'."""
    m = r.get("store_cta_products")
    if not m or store_cta_hold(r): return ""
    fam = {}
    for p in r.get("prices") or []:
        st = store_cta_of(r, p)
        if st: fam.setdefault(_cta_family(p["label"]), set()).add(st)
    avail = [f for f, v in fam.items() if "AVAILABLE" in v]
    sold = [f for f, v in fam.items() if v == {"SOLD_OUT"}]
    soon = [f for f, v in fam.items() if v == {"COMING_SOON"}]
    when = f" as of {store_cta_time(r)}"
    if not avail:
        core = "all items sold out" if not soon else "sold out or coming soon on every product page"
    elif not sold and not soon:
        core = "all items still available"
    elif len(sold) + len(soon) >= len(avail):
        core = "most items sold out, " + _join_and([f + " still available" for f in avail])
    else:
        core = _join_and([f + " sold out" for f in sold + soon]) + ", " + _join_and(avail) + " still available"
    return core + when
def store_cta_detail(r):
    """Per-item stock list from the per-product CTAs."""
    words = {"AVAILABLE": "available", "SOLD_OUT": "sold out", "COMING_SOON": "coming soon"}
    return "; ".join(f"{p['label']}: {words[store_cta_of(r, p)]}" for p in r.get("prices") or [] if store_cta_of(r, p))
for _r in data:
    for _pid, _st in (_r.get("store_cta_products") or {}).items():
        if _st not in STORE_CTA_STATES: raise SystemExit(f"{_r['slug']}: unknown store CTA state {_st!r} for product {_pid}")
    if _r.get("store_cta_products") and not _r.get("store_cta_checked"): raise SystemExit(f"{_r['slug']}: store_cta_products needs store_cta_checked")
types = sorted({r["type"] for r in data})
CSS = """body{font-family:system-ui,sans-serif;margin:0;background:#0f1115;color:#e8e8ea}a{color:#7cc4ff}
header,footer{padding:1rem;background:#171a21}header a{margin-right:1rem}main{max-width:860px;margin:auto;padding:1rem}
.card{background:#1c2029;border-radius:10px;padding:1rem;margin:.6rem 0}.t{font-size:.75rem;background:#2d3546;padding:2px 8px;border-radius:9px}
.st{font-size:.75rem;color:#f3c26b}.f button{margin:.2rem;padding:.4rem .7rem;border-radius:8px;border:0;background:#2d3546;color:#fff}
.f button.on{background:#3a7bd5}input{padding:.5rem;border-radius:6px;border:0}form button{padding:.5rem 1rem}
a.amz{display:inline-block;padding:.4rem .8rem;border-radius:8px;background:#ff9900;color:#111;text-decoration:none;font-weight:600}.disc{color:#9aa}.about{color:#9aa;margin:-.4rem 0 .8rem}"""
def tcg(name):  # callers pass a release's optional tcg_query (explicit TCGplayer search term) or its name
    dest = "https://www.tcgplayer.com/search/magic/product?q=" + urllib.parse.quote(name)
    # safe="" percent-encodes the destination, including its already-encoded q=, so one decode restores the search URL.
    # IMPACT_MEDIA_PROPERTY_ID stays off the click URL: the contract tracking link does not include it.
    return TCG_IMPACT_BASE + "?u=" + urllib.parse.quote(dest, safe="")
AMAZON_TAG = "mtgdrops-20"  # Amazon Associates tag
DISCLOSURE = "As an Amazon Associate, MTG Drops earns from qualifying purchases. MTG Drops also earns a commission on qualifying purchases through TCGplayer affiliate links. Some links on this site are affiliate links."
MEASUREMENT_ID = "G-HVRLND3PY6"
GA_POLICY_URL = "https://policies.google.com/technologies/partner-sites"
GA_DISCLOSURE = "This site uses Google Analytics to count visits and clicks."
DISCLOSURE_HTML = E(DISCLOSURE) + " " + E(GA_DISCLOSURE) + f' See <a href="{GA_POLICY_URL}">how Google uses data from sites that use its services</a>.'
DISCLOSURE_MD = DISCLOSURE + " " + GA_DISCLOSURE + f" See [how Google uses data from sites that use its services]({GA_POLICY_URL})."
# Standard gtag.js snippet plus a tiny outbound affiliate_click listener.
GA_HEAD = (
    f'<script async src="https://www.googletagmanager.com/gtag/js?id={MEASUREMENT_ID}"></script>'
    "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
    f"gtag('js',new Date());gtag('config','{MEASUREMENT_ID}');"
    "document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a');if(!a||!a.href)return;"
    "var u=a.href,host='';try{host=new URL(u,location.href).hostname;}catch(err){return;}"
    r"if(!/partner\.tcgplayer\.com|amazon\.|tcgplayer\.com|gamestop|secretlair/i.test(u))return;"
    "gtag('event','affiliate_click',{link_domain:host,link_url:u});});</script>"
)
def amazon(r):
    # Direct /dp/ link only when an owner-approved ASIN with recorded evidence (amazon_evidence) is present;
    # otherwise a search URL, which never goes dead. Only purchasable retail products carry amazon_query.
    if r.get("amazon_asin") and r.get("amazon_evidence"):
        return amazon_dp(r["amazon_asin"])
    if r.get("amazon_query"):
        return "https://www.amazon.com/s?k=" + urllib.parse.quote_plus(r["amazon_query"]) + "&tag=" + AMAZON_TAG
def amazon_dp(asin):
    return "https://www.amazon.com/dp/" + urllib.parse.quote(asin) + "?tag=" + AMAZON_TAG
def amz_a(asin, label):
    return f'<a href="{E(amazon_dp(asin))}" rel="sponsored nofollow noopener" target="_blank">{E(label)}</a>'
def amz_btn(r, href=None):
    u = href if href is not None else amazon(r)
    if not u: return ""
    label = "Buy on Amazon" if released(r) else "Check Amazon" if r.get("status") == "unconfirmed" and dated(r) and r["release_date"] <= today else "Pre-order on Amazon"
    # In-page anchors stay on this page; they are not affiliate outbound links.
    if u.startswith("#"):
        return f'<p><a class=amz href="{E(u)}">{label}</a></p>'
    return f'<p><a class=amz href="{E(u)}" rel="sponsored nofollow noopener" target="_blank">{label}</a></p>'
TODAY = datetime.date.fromisoformat(os.environ["BUILD_DATE"]) if os.environ.get("BUILD_DATE") else datetime.date.today()  # BUILD_DATE: testing only
today = TODAY.isoformat()
def chicago_today():
    """Calendar date in America/Chicago. BUILD_DATE (testing only) overrides it."""
    if os.environ.get("BUILD_DATE"):
        return datetime.date.fromisoformat(os.environ["BUILD_DATE"])
    from zoneinfo import ZoneInfo
    return datetime.datetime.now(ZoneInfo("America/Chicago")).date()
def g_lead_month(d=None):
    """Fall/holiday guide lead month in America/Chicago. Stays November until Dec 1, 2026, then December (including after 2026), so meta/H2 cannot go stale the way a hardcoded month can (same idea as the Dune goes/went tense in ef6dd73)."""
    d = d or chicago_today()
    return "2026-12" if (d.year, d.month) >= (2026, 12) else "2026-11"
# ---- Page dates (sitemap lastmod, visible "Last updated", dateModified) ----
# Each page is rendered with the placeholder PD wherever its own date goes, hashed (title + description + JSON-LD + main
# body; the shared header/footer/head boilerplate is not hashed), and the date only moves when that hash changes.
# data/page_dates.json is committed. The daily CI rebuild also restores the previous CI run's file from the Actions cache
# (PAGE_DATES_CACHE), so a page whose content changed only because time passed keeps the first day it changed.
PD = "__PAGE_DATE__"
PAGE_DATES_FILE = "data/page_dates.json"
page_dates = json.load(open(PAGE_DATES_FILE)) if os.path.exists(PAGE_DATES_FILE) else {}
_pdc = os.environ.get("PAGE_DATES_CACHE")
cache_dates = json.load(open(_pdc)) if _pdc and os.path.exists(_pdc) else {}
new_dates = {}
def page_date(path, h):
    c = [e["date"] for e in (page_dates.get(path), cache_dates.get(path)) if e and e.get("hash") == h]
    d = min(c) if c else today
    new_dates[path] = {"hash": h, "date": d}; return d
def tdate(d=PD): return f'<time datetime="{d}">{d}</time>'
SL_STORE = "https://secretlair.wizards.com/us/en"  # Wizards' own Secret Lair store (MagicSecretLair.com)
SL_ONSALE_DAYS = 30  # with no known sale_end, a drop counts as "on sale now" for this many days after it opens
def sl_sale_ended(r):
    """True once a known sale_end has passed. Datetimes (ISO, e.g. 2026-11-30T01:00:00-08:00) use the real clock; date-only values stay on sale through that calendar date (ended when today > sale_end). BUILD_DATE tests use the date only."""
    end = r.get("sale_end")
    if not end: return False
    end_date = end[:10]
    if len(end) > 10 and not os.environ.get("BUILD_DATE"):
        from zoneinfo import ZoneInfo
        dt = datetime.datetime.fromisoformat(end)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo("America/Los_Angeles"))
        return datetime.datetime.now(dt.tzinfo) >= dt
    return end_date < today
def sl_bucket(r):
    # Status is baked at build time on this static site. Opening hour (sl_sale_open) and sale_end
    # (date or datetime) are compared against the clock so a drop is not "on sale" all day
    # before it opens or after a same-day end time (e.g. Extra Life ended 1 a.m. PT on Nov 30).
    if r.get("delayed"): return "up"  # announced date passed but stock hasn't arrived: still upcoming, never "on sale now"
    if r.get("sold_out") and dated(r) and r["release_date"] <= today: return "past"
    if r.get("retail") and dated(r) and r["release_date"] <= today: return "past"  # retail-only product (stores, not a MagicSecretLair.com sale): released, not an upcoming drop
    if not dated(r) or not sl_sale_open(r): return "up"
    if sl_sale_ended(r): return "past"
    if r.get("on_sale"): return "now"  # leftover / while-supplies-last stock confirmed on the official store
    if r.get("store_offer") in ("PreOrder", "InStock"): return "now"  # official store Offer confirmed PreOrder/InStock with CTA not SOLD_OUT (stock-check-rules.md): no known sale_end, so the 30-day default is not a sale end (Set Phasers, Dune Balance of Power; Dec 8, 2026)
    if r.get("sale_end"): return "now"
    return "now" if (TODAY - datetime.date.fromisoformat(r["release_date"])).days <= SL_ONSALE_DAYS else "past"
def is_up(r): return r["release_date"] >= today or bool(r.get("delayed"))  # TBA sorts after digits, so counts as upcoming
OG_IMAGE = f"{SITE_URL}/og.png"
MON = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
def dated(r): return r["release_date"][:4].isdigit()
def released(r):  # out at retail: date passed, not delayed, and the date is confirmed (an "unconfirmed" leaked date passing proves nothing)
    return dated(r) and r["release_date"] <= today and not r.get("delayed") and r.get("status") != "unconfirmed"
def mon_yyyy(r):
    if dated(r): return f"{MON[int(r['release_date'][5:7])-1]} {r['release_date'][:4]}"
    if r.get("announced_year"): return f"{r['announced_year']}, date TBA"
    return "Date TBA"
def nice_date(r):
    if not dated(r):
        if r.get("announced_year"):
            return f"{r['announced_year']}, date TBA"
        return "TBA"
    d = datetime.date.fromisoformat(r["release_date"]); return f"{MON[d.month-1]} {d.day}, {d.year}"
# ---- Date-driven tense: once a release/sale date has passed, copy switches to past tense. A build check
# (_assert_no_stale_tense, end of build) fails on "goes on sale <past date>", "releases on <past date>" and
# "preorders open" on pages of released items, so dated copy can't silently go stale. ----
def is_past(r):  # released (retail) or SL sale has opened; delayed items are never past
    if not dated(r) or r.get("delayed"): return False
    if r.get("type") == "Secret Lair" and not r.get("retail"):
        return sl_sale_open(r)
    return r["release_date"] <= today
def tense(r, future, past): return past if is_past(r) else future
def short_name(r):
    if r.get("short_name"): return r["short_name"]
    n = r["name"].replace("Magic: The Gathering | ", "")
    return n.split(" (")[0].strip()
def display_name(r):
    """Visible product name for H1s and card/link labels: seo_name when set, else name."""
    return r.get("seo_name") or r["name"]
def trim(s, n=155):
    s = " ".join(s.split())
    if len(s) <= n: return s
    return s[:n-1].rsplit(" ", 1)[0].rstrip(",.;:—-") + "…"
def url(path): return f"{SITE_URL}/" + (path[:-len("index.html")] if path.endswith("index.html") else path)
def ld(obj): return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False).replace("</", "<\\/") + "</script>"
def page(title, desc, body, path, jsonld=(), noindex=False, og=None):
    desc = trim(desc); u = url(path); og_img, og_w, og_h = og or (OG_IMAGE, 1200, 630)
    robots = "<meta name=robots content=noindex>" if noindex else ""
    lds = "".join(ld(o) for o in jsonld)
    p = f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{E(title)}</title><meta name=description content="{E(desc)}">{robots}<link rel=canonical href="{u}">
<meta property=og:title content="{E(title)}"><meta property=og:description content="{E(desc)}"><meta property=og:type content=website><meta property=og:url content="{u}"><meta property=og:image content="{og_img}"><meta property=og:image:width content={og_w}><meta property=og:image:height content={og_h}><meta name=twitter:card content=summary_large_image>
<link rel=alternate type=application/rss+xml href="{BASE}/feed.xml" title="MTG Drops"><link rel="alternate" type="text/plain" href="{BASE}/llms.txt" title="llms.txt"><link rel="sitemap" type="application/xml" href="{BASE}/sitemap.xml"><meta name='impact-site-verification' value='78f2b2fa-0831-48d2-a460-e2e3fa5a4eab'><meta name='impact-site-verification' value='c76059e5-ec5e-42d1-84a8-d9b58d1e5b68'><link rel=icon href="{BASE}/favicon.ico" sizes=any><link rel=icon type=image/png sizes=192x192 href="{BASE}/icon-192.png"><link rel=apple-touch-icon href="{BASE}/icon-192.png"><link rel=stylesheet href="{BASE}/style.css"><meta name="context7-site-verification" content="{CONTEXT7_SITE_KEY}">{GA_HEAD}{lds}</head><body>
<blockquote data-context7-ask="true" aria-hidden="true" style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0">
  <h2>Search</h2>
  <p>{E(CONTEXT7_NOTE, quote=False)}</p>
</blockquote>
<header><a href="{BASE}/"><b>MTG Drops</b></a><a href="{BASE}/secret-lair.html">Secret Lair</a><a href="{BASE}/guides/">Guides</a><a href="{BASE}/newsletter.html">Newsletter</a><a href="{BASE}/sponsor.html">Sponsor</a><a href="{BASE}/feed.xml">RSS</a></header>
<main>{body}</main><footer><p><small><a href="{BASE}/">Release calendar</a> · <a href="{BASE}/secret-lair.html">Secret Lair drops</a> · <a href="{BASE}/guides/">Guides</a> · <a href="{BASE}/newsletter.html">Newsletter</a> · <a href="{BASE}/sponsor.html">Sponsor</a> · <a href="{BASE}/feed.xml">RSS</a> · Contact: <a href="mailto:contact@mtgdrops.com">contact@mtgdrops.com</a></small></p><small>Dates from official/community sources; verify before buying. {DISCLOSURE_HTML} Not affiliated with Wizards of the Coast.</small></footer></body></html>"""
    p = p.replace(PD, page_date(path, hashlib.sha256("\x1f".join([title, desc, lds, body]).encode()).hexdigest()[:16]))
    out = os.path.join("dist", path); os.makedirs(os.path.dirname(out), exist_ok=True); open(out, "w").write(p)
def badges(r):
    b = "" if r["status"] == "confirmed" else f' <span class=st>{E(r["status"])}</span>'
    if r.get("sold_out"): b += ' <span class=st>sold out</span>'
    if r.get("delayed"): b += ' <span class=st>delayed</span>'
    return b
def when(r):  # visible date, plus the prerelease window when one is announced
    return nice_date(r) + (f' · Prerelease {E(r["prerelease"])}' if r.get("prerelease") else "")
def nice_iso(d): d = datetime.date.fromisoformat(d); return f"{MON[d.month-1]} {d.day}, {d.year}"
def srcs(r):
    out = []
    for u in [r["source"]] + list((r.get("field_sources") or {}).values()):
        if u and u not in out: out.append(u)
    return out
def checked(r, with_sources=True):
    """Visible 'Last checked' line: the date this entry's facts were last verified against its sources (releases.json last_checked)."""
    lc = r.get("last_checked")
    if not lc: return ""
    s = ""
    if with_sources:
        seen = {}; links = []
        for u in srcs(r)[:4]:
            host = urllib.parse.urlsplit(u).netloc.replace("www.", ""); seen[host] = seen.get(host, 0) + 1
            links.append(f'<a href="{E(u)}" rel=nofollow>{E(host)}{"" if seen[host] == 1 else " (" + str(seen[host]) + ")"}</a>')
        s = " · Sources: " + ", ".join(links)
    return f'<p class=lc><small>Last checked {tdate(lc).replace(">" + lc + "<", ">" + nice_iso(lc) + "<")}{s}</small></p>'
def card(r):
    if r.get("placeholder"):
        return f'<div class=card data-type="{E(r["type"])}"><span class=t>{E(r["type"])}</span> <span class=st>{E(r["status"])}</span><h3>{E(display_name(r))}</h3><div>{when(r)}</div><p>{E(r["note"])}</p>{checked(r)}</div>'
    return f'<div class=card data-type="{E(r["type"])}"><span class=t>{E(r["type"])}</span>{badges(r)}<h3><a href="{BASE}/p/{r["slug"]}.html">{E(display_name(r))}</a></h3><div>{when(r)}</div><p>{E(r["note"])}</p>{amz_btn(r)}{checked(r)}</div>'
FORM = '<form action="https://buttondown.com/api/emails/embed-subscribe/alehpineda.dropdesk" method="post" target="popupwindow"><input type=email name=email required placeholder="you@example.com"> <button>Get What\'s Dropping</button></form>'
shutil.rmtree("dist", ignore_errors=True); os.makedirs("dist/p")
open("dist/style.css", "w").write(CSS + "\ntable{border-collapse:collapse}td,th{border:1px solid #2d3546;padding:.3rem .6rem;text-align:left}nav.bc{font-size:.85rem}")
# OG image: committed at static/og.png (generated once with Pillow if missing)
if not os.path.exists("static/og.png"):
    os.makedirs("static", exist_ok=True)
    from PIL import Image, ImageDraw, ImageFont
    def font(sz):
        for f in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]:
            if os.path.exists(f): return ImageFont.truetype(f, sz)
        return ImageFont.load_default()
    im = Image.new("RGB", (1200, 630), (15, 17, 21)); dr = ImageDraw.Draw(im)
    dr.rectangle([0, 560, 1200, 630], fill=(58, 123, 213))
    dr.text((80, 200), "MTG Drops", font=font(130), fill=(232, 232, 234))
    dr.text((84, 380), "Every upcoming Magic: The Gathering release", font=font(38), fill=(124, 196, 255))
    dr.text((84, 575), "mtgdrops.com", font=font(36), fill=(255, 255, 255))
    im.save("static/og.png")
shutil.copy("static/og.png", "dist/og.png")
# Favicons: committed at static/favicon.ico (16/32/48) and static/icon-192.png (generated once with Pillow if missing)
if not (os.path.exists("static/favicon.ico") and os.path.exists("static/icon-192.png")):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (192, 192), (58, 123, 213)); dr = ImageDraw.Draw(im)
    fnt = next((ImageFont.truetype(f, 120) for f in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"] if os.path.exists(f)), ImageFont.load_default())
    w = dr.textlength("M", font=fnt); dr.text(((192 - w) / 2, 22), "M", font=fnt, fill=(255, 255, 255))
    im.save("static/icon-192.png", optimize=True); im.save("static/favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
for f in ("favicon.ico", "icon-192.png"): shutil.copy(os.path.join("static", f), os.path.join("dist", f))
up = [r for r in data if is_up(r)]  # includes TBA (sorts after digits) and delayed items
up = up + [r for r in data if not is_up(r)]
public = [r for r in data if not r.get("placeholder")]
btns = '<button class=on data-f="">All</button>' + "".join(f'<button data-f="{E(t)}">{E(t)}</button>' for t in types)
js = "<script>document.querySelectorAll('.f button').forEach(b=>b.onclick=()=>{document.querySelectorAll('.f button').forEach(x=>x.classList.remove('on'));b.classList.add('on');document.querySelectorAll('.card').forEach(c=>c.style.display=!b.dataset.f||c.dataset.type==b.dataset.f?'':'none')})</script>"
groups = {}
for r in up: groups.setdefault(mon_yyyy(r) if is_up(r) else "Already released", []).append(r)
first27 = next((g for g in groups if g.endswith("2027")), None)
months = "".join(f"<h2>{E(g)}</h2>" + (f'<p>Planning ahead? See the full <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.</p>' if g == first27 else "") + "".join(card(r) for r in rs) for g, rs in groups.items())
ABOUT = "MTG Drops is a free Magic: The Gathering release calendar: every upcoming set, Commander precon, Universes Beyond and Secret Lair drop, with dates, prices, buy/skip verdicts and a weekly newsletter. Not affiliated with Wizards of the Coast, and not a Discord bot or eBay monitor."
ABOUT_FEED = f'Its free calendar feed, <a href="{BASE}/calendar.ics">calendar.ics</a>, can be subscribed to in Google Calendar, Apple Calendar or Outlook.'
HOME_DESC = "MTG Drops: free Magic: The Gathering release calendar. Every set, precon, Universes Beyond and Secret Lair drop, with dates, prices and buy/skip verdicts."
ORG = {"@type": "Organization", "@id": f"{SITE_URL}/#org", "name": "MTG Drops", "url": f"{SITE_URL}/", "logo": OG_IMAGE, "description": ABOUT}
def fmt(p): return f"${p['usd']:,.2f}"
# ---- Home FAQ: generated from releases.json; the FAQPage text is the visible answer text with links stripped ----
def plain(h): return html.unescape(re.sub(r"<[^>]+>", "", h))
def plink(r, t=None): return f'<a href="{BASE}/p/{r["slug"]}.html">{E(t or r.get("seo_name") or short_name(r))}</a>' if not r.get("placeholder") else E(t or r.get("seo_name") or short_name(r))
SETS = ("Main Set", "Universes Beyond")
h_next = next((r for r in public if dated(r) and r["release_date"] > today and r["type"] in SETS), None)
h_2027 = [r for r in data if r["release_date"][:4] == "2027" and r["type"] in SETS and r["status"] == "confirmed"]
h_cmd27 = [r for r in public if r["release_date"][:4] == "2027" and r["type"] == "Commander Precon"]
# Next Secret Lair answer (home line, home FAQ, hub card, hub FAQ). Rolls forward with the build date: the next dated,
# not-delayed, not-sold-out Secret Lair sale that hasn't opened yet (a drop stays "next" on its sale day only until its opening hour,
# e.g. 9 AM PT; the workflow rebuilds after that hour), then the one after it.
# If nothing is dated, the answer says the next drop is TBA; dates only ever come from releases.json.
def sl_sale_open(r):
    """True once a Secret Lair sale has opened: any earlier day, or sale day at/after its opening hour (from the window, default 9 AM PT).
    Uses the real clock only for a normal build; a BUILD_DATE test build treats sale day as not yet open."""
    # Store button still reads COMING_SOON (Doomsdrop, Dec 16, 2026): the sale is not open, on the sale day or after it.
    # Clear the hold only after the CTA init(...) state is no longer COMING_SOON (stock-check-rules.md).
    if store_cta_hold(r): return False
    if r["release_date"] < today: return True
    if r["release_date"] > today or os.environ.get("BUILD_DATE"): return False
    from zoneinfo import ZoneInfo
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*([AP])M PT", r.get("window") or "")
    h, mi = ((int(m.group(1)) % 12 + (12 if m.group(3) == "P" else 0)), int(m.group(2) or 0)) if m else (9, 0)
    now = datetime.datetime.now(ZoneInfo("America/Los_Angeles"))
    return now.date().isoformat() > today or (now.hour, now.minute) >= (h, mi)
sl_dated_next = sorted([r for r in data if r["type"] == "Secret Lair" and not r.get("placeholder") and dated(r) and not r.get("delayed")
                        and not r.get("sold_out") and not sl_sale_open(r) and r["release_date"] >= today], key=lambda r: r["release_date"])
h_sl = sl_dated_next[0] if sl_dated_next else None          # next dated sale (None = TBA)
sl_after = sl_dated_next[1] if len(sl_dated_next) > 1 else None
h_sold = [r for r in public if r.get("sold_out")]
# Curated wording for drops whose sale time/verdict we re-checked by hand. Each entry is used only while its anchors are still
# in that release's data (window/note), so editing the data can't make the copy contradict it; otherwise the generic copy is used.
# Verdict phrases are the ones already in each release's note (no new verdicts).
SL_NEXT_CHECKED = "2026-11-24"  # date the curated next-drop facts below were re-checked against their release entries
SL_NEXT_COPY = {
    "secret-lair-my-arrakis-my-superdrop": dict(win=("9 AM PT", "pre-queue from 8 AM PT", "while supplies last"), anchor="Mixed — Spice, Deserts of Arrakis and the Everything Bundle are sold out at the Wizards Secret Lair store",
        time="9 AM PT / 11 AM CT", home_time="9 AM PT / 11 AM CT, pre-queue from 8 AM PT", extra=" (while supplies last; the pre-queue opens at 8 a.m. PT)", lead="Mixed — Spice, Deserts of Arrakis and the Everything Bundle are sold out at the Wizards Secret Lair store (checked Dec 5, 2026); if you still want them, compare aftermarket prices on TCGplayer before paying over MSRP. Wait on non-foil Balance of Power and Deserts of Arrakis for WPN stores; Balance of Power is still available at the Secret Lair store (low stock). Foil Balance of Power is a collector call.",
        after="mixed: Spice, Deserts of Arrakis and the Everything Bundle are sold out at Wizards; wait on the non-foils; Balance of Power is still available"),
    "countdown-kit-marvels-history-of-heroes": dict(win=("9 AM PT", "limited quantity"), anchor="Wait unless you're a Marvel collector",
        time="9 AM PT", home_time="9 AM PT", extra=" (limited quantity)", lead="Wait unless you're a Marvel collector, and price out the singles.",
        after="wait unless you're a Marvel collector"),
    "secret-lair-star-trek-set-phasers-superdrop": dict(win=("9 AM PT / 12 PM ET", "while supplies last", "pre-queue from 8 AM PT"), anchor="Buy only if you really like Star Trek; otherwise skip",
        time="9 a.m. PT / 12 PM ET", home_time="9 AM PT / 12 PM ET, pre-queue from 8 AM PT", extra=" (while supplies last; the pre-queue opens at 8 a.m. PT)", lead="Buy only if you really like Star Trek; otherwise skip.",
        after="buy only if you really like Star Trek; otherwise skip"),
}
def sl_cur(r):
    c = SL_NEXT_COPY.get(r["slug"])
    return c if c and all(a in (r.get("window") or "") for a in c["win"]) and c["anchor"] in r["note"] else None
def sl_time(r, home=False):
    c = sl_cur(r)
    if c: return " at " + c["home_time" if home else "time"]
    return " at 9 AM PT" if "9 AM PT" in (r.get("window") or "") else ""
def sl_cost(r, home=False):
    ps = r.get("prices") or []
    if not ps: return ""
    if len(ps) == 1: return fmt(ps[0]) if home else f" for {fmt(ps[0])}"
    lo, hi = min(p["usd"] for p in ps), max(p["usd"] for p in ps)
    about = any("about" in p["label"].lower() for p in ps)
    s = ("about " if about else "") + (f"${lo:,.0f}–${hi:,.0f}" if lo == int(lo) and hi == int(hi) else f"${lo:,.2f}–${hi:,.2f}") + (" per drop" if any("each drop" in p["label"].lower() for p in ps) else "")
    return s if home else f" ({s})"
def sl_checked_date(rs): return min(SL_NEXT_CHECKED if sl_cur(r) else (r.get("last_checked") or SL_NEXT_CHECKED) for r in rs)
def sl_drop_link(r): return f'<a href="{BASE}/p/{r["slug"]}.html">{E(display_name(r))}</a>'
SL_TBA = "The next Secret Lair drop is TBA: no upcoming Secret Lair sale has a date on our calendar yet."
def sl_date_label(r):
    d = datetime.date.fromisoformat(r["release_date"])
    return f"{MON[d.month-1]} {d.day}"
def sl_short_drop_name(r, budget):
    """A drop name that fits in `budget` characters for the hub <title>.

    Rule: 'Next Secret Lair: {name}, {Mon D} | MTG Drops' must stay at 60 characters or fewer.
    If the usual short_name would overflow, use the short drop title (the name after
    'Secret Lair:' / 'Secret Lair x …:' and before a pipe) — e.g. Rise of the Polygons,
    not the pipe suffix Extra Life 2026. The H1 and description keep the full short_name.
    """
    full = re.sub(r"\s*\|\s*MTG Drops\s*$", "", short_name(r))
    if budget < 1:
        return full
    if len(full) <= budget:
        return full
    cands = []
    name = r["name"]
    if "Set Phasers to Superdrop" in name:
        cands.append("Set Phasers to Superdrop")
    if "|" in name:
        left, right = [s.strip() for s in name.split("|", 1)]
        left_drop = re.sub(r"^Secret Lair(?:\s+x\s+[^:]+)?:\s*", "", left).strip()
        for c in (left_drop, left.replace("Secret Lair:", "").strip(), right):
            if c and c not in cands:
                cands.append(c)
    label = next((c for c in cands if c and len(c) <= budget), None)
    if not label:
        src = cands[0] if cands else full
        src = re.sub(r"\s*\|\s*MTG Drops\s*$", "", src)
        if len(src) <= budget: label = src
        else:
            cut = src[: budget - 1]
            if src[budget - 1] != " " and " " in cut: cut = cut.rsplit(" ", 1)[0]
            label = cut.rstrip(" ,:;—-") + "…"
    return label
def sl_title_head(r):
    """'Name, Mon D' for the hub <title> only."""
    date = sl_date_label(r)
    wrap = len("Next Secret Lair: ") + len(f", {date} | MTG Drops")
    return f"{sl_short_drop_name(r, 60 - wrap)}, {date}"
def sl_display_head(r):
    """Full short name + date for the hub H1 and description (not capped at 60)."""
    return f"{short_name(r)}, {sl_date_label(r)}"
def sl_dated_line(r):
    """'Next drop: Name, Nov 30, 9:00 AM PT (12:00 PM ET)' from the window's PT time; date/time come only from releases.json."""
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))? AM PT", r.get("window") or "")
    t = ""
    if m:
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        eh = h + 3
        t = f", {h}:{mi:02d} AM PT ({(eh - 1) % 12 + 1}:{mi:02d} {'PM' if eh >= 12 else 'AM'} ET)"
    return f'<p><b>Next drop:</b> <a href="{BASE}/p/{r["slug"]}.html">{E(r.get("seo_name") or short_name(r))}</a>, {sl_date_label(r)}{t}</p>'
def sl_cta_latest():
    """Latest opened Secret Lair sale that carries per-product store CTA states (None if none)."""
    rs = [r for r in data if r.get("store_cta_products") and not store_cta_hold(r) and dated(r) and sl_sale_open(r)]
    return max(rs, key=lambda r: r["release_date"]) if rs else None
def sl_cta_status(r, linked):
    nm = sl_drop_link(r) if linked else display_name(r)
    b = sl_bucket(r)
    lead = ("On sale since " if b == "now" else "Went on sale ") + nice_date(r)
    return f"{nm}: {lead}; {store_cta_summary(r)} at MagicSecretLair.com."
def sl_next_copy(linked):
    latest = sl_cta_latest()
    if latest and (not h_sl or h_sl["release_date"] < today):
        s = sl_cta_status(latest, linked)
        if h_sl and h_sl is not latest:
            nm = sl_drop_link(h_sl) if linked else display_name(h_sl)
            s += f" Next dated sale: {nm}, {nice_date(h_sl)}{sl_time(h_sl)}."
        elif not h_sl:
            s += " " + SL_TBA
        return s
    if not h_sl or h_sl["release_date"] < today: return SL_TBA
    nm = lambda r: sl_drop_link(r) if linked else display_name(r)
    c = sl_cur(h_sl)
    s = (f"The next dated Secret Lair sale is {nm(h_sl)}, on sale {nice_date(h_sl)}{sl_time(h_sl)}{sl_cost(h_sl)} at MagicSecretLair.com{c['extra'] if c else ''}. "
         + (f"{c['lead']} " if c else "See its page for our buy/skip verdict. "))
    if sl_after:
        ca = sl_cur(sl_after)
        s += f"After that, {nm(sl_after)} opens {nice_date(sl_after)}{sl_time(sl_after)} at MagicSecretLair.com" + (f": {ca['after']}." if ca else ".")
    else:
        s += "No later Secret Lair sale has a date yet."
    return s.strip()
if h_sl:
    _hc = sl_cost(h_sl, home=True)
    home_next_sl = (sl_dated_line(h_sl) + f'<p><b>Next Secret Lair drop:</b> {sl_drop_link(h_sl)} goes on sale {nice_date(h_sl)}{sl_time(h_sl, home=True)} '
                    f'({_hc + ", " if _hc else ""}MagicSecretLair.com). <a href="{BASE}/secret-lair.html">Secret Lair schedule</a>.'
                    + (f' <a href="{BASE}/p/{h_sl["slug"]}.html">Doomsdrop sale details</a>.' if h_sl["slug"] == "secret-lair-marvel-doomsdrop" else "") + '</p>'
                    + checked({"last_checked": sl_checked_date([h_sl]), "source": h_sl["source"]}, with_sources=False))
else:
    home_next_sl = f'<p><b>Next Secret Lair drop:</b> TBA. No upcoming Secret Lair sale has a date on our calendar yet. <a href="{BASE}/secret-lair.html#next-drop">Upcoming Secret Lair drops 2027</a> · <a href="{BASE}/secret-lair.html#ship-dates">Labyrinth &amp; Secret Lair ship dates</a>.</p>'
def and_list(xs): return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]
home_faq = []
if h_next: home_faq.append(("What is the next MTG set?", f'{plink(h_next, h_next["name"])} releases {nice_date(h_next)} ({E(h_next["status"])})' + (f', with prerelease events {E(h_next["prerelease"])}' if h_next.get("prerelease") else "") + "."))
if h_2027: home_faq.append(("What MTG sets release in 2027?", f"{len(h_2027)} sets are confirmed for 2027: " + and_list([f"{plink(r, r['name'])} ({nice_date(r)})" for r in h_2027]) + "."
                             + (" Commander decks are confirmed alongside " + and_list([plink(r) for r in h_cmd27]) + ", with decklists still to come." if h_cmd27 else "")
                             + f' Every 2027 date is in our <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.'))
h_sl_when = (f'{plink(h_sl, display_name(h_sl))} goes on sale {nice_date(h_sl)}{sl_time(h_sl, home=True)}{sl_cost(h_sl)}' if h_sl
             else "The next Secret Lair drop is TBA: no upcoming Secret Lair sale has a date on our calendar yet")
home_faq.append(("When is the next Secret Lair drop?", h_sl_when + f'. See every drop on the <a href="{BASE}/secret-lair.html">Secret Lair schedule</a>.'))
if h_sold: home_faq.append(("Which recent MTG releases are sold out?", and_list([plink(r) + f" ({nice_date(r)})" for r in h_sold]) + " sold out at the official store. Check each page before paying resale prices."))
home_faq.append(("When do MTG Black Friday deals start?",
 "Black Friday is Nov 27, 2026, and Cyber Monday is Nov 30, 2026. GamesRadar (updated Nov 2, 2026) says the official Magic deals start on Nov 27, with price cuts often appearing from mid-November, and that discounts usually continue through Cyber Monday. "
 "Walmart Early Black Friday Deals are Nov 12–15. Walmart Black Friday Deals are Nov 23–29. Target's early Black Friday sale was Thu Nov 5 – Sat Nov 7. Amazon has not announced US Black Friday dates yet (last checked Nov 5, 2026). "
 f'For buy-now-or-wait calls, see <a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html#black-friday-2026">Black Friday 2026: buy now or wait</a>.'))
home_faq.append(("How often is the MTG Drops calendar updated?", "We check official Wizards of the Coast announcements and reputable MTG news every Tuesday and Friday. Each entry shows the date it was last checked and links to its sources."))
home_faq.append(("How do I add MTG release dates to Google Calendar?",
 "Use the Add to Google Calendar link on this page (https://calendar.google.com/calendar/r?cid=webcal://mtgdrops.com/calendar.ics). If it does not open a subscribe dialog, in Google Calendar choose Other calendars, then From URL, and paste https://mtgdrops.com/calendar.ics. Apple Calendar can open webcal://mtgdrops.com/calendar.ics. Outlook can subscribe from the web with the same https URL. The file itself is https://mtgdrops.com/calendar.ics. Secret Lair dates alone are a separate feed at https://mtgdrops.com/secret-lair.ics."))
# Answer-first block + 6-month schedule (SEO & AEO brief 2026-12-12). Dates come only from releases.json entries.
_h6_end = (TODAY + datetime.timedelta(days=183)).isoformat()
_h6 = [r for r in public if dated(r) and not r.get("delayed") and r.get("status") == "confirmed" and today <= r["release_date"] <= _h6_end and not is_past(r)]
_h6_dates = sorted({r["release_date"] for r in _h6})
_h_sets_after = [r for r in public if dated(r) and r["type"] in SETS and r.get("status") == "confirmed" and h_next and r["release_date"] > h_next["release_date"]][:2]
_h_pre = sorted([r for r in public if r.get("prerelease_dates") and r["prerelease_dates"][-1] >= today and r.get("status") == "confirmed"], key=lambda r: r["prerelease_dates"][0])
h_pre = _h_pre[0] if _h_pre else None
home_answer = ""
if h_next:
    home_answer = (f'<p id=next-mtg-set><b>What\'s the next MTG set?</b> The next Magic set is {plink(h_next, h_next["name"])}, releasing {nice_date(h_next)}'
                   + (f' (prerelease {E(h_next["prerelease"])})' if h_next.get("prerelease") else "") + "."
                   + (f' Before that, the {plink(h_sl, short_name(h_sl))} goes on sale {nice_date(h_sl)}.' if h_sl and h_sl["release_date"] < h_next["release_date"] else "")
                   + (' After that: ' + and_list([f"{plink(r, short_name(r))} ({nice_date(r)})" for r in _h_sets_after]) + "." if _h_sets_after else "") + "</p>")
home_sched = ""
if _h6_dates:
    _rows = ""
    for d in _h6_dates:
        rs = [r for r in _h6 if r["release_date"] == d]
        _rows += (f'<tr><td>{nice_date(rs[0])}</td><td>' + " + ".join(plink(r, short_name(r)) for r in rs) + "</td><td>" + E(" / ".join(dict.fromkeys(r["type"] for r in rs)))
                  + f'</td><td><a href="{BASE}/p/{rs[0]["slug"]}.html">Buy or skip</a></td></tr>')
    home_sched = ('<h2 id=release-schedule>MTG release schedule: next 6 months</h2>'
                  '<table><tr><th>Date</th><th>Product</th><th>Type</th><th>Our call</th></tr>' + _rows + '</table>'
                  f'<p><a href="{BASE}/guides/mtg-2027-release-schedule.html#january-2027">MTG releases this month</a>: January 2027 prerelease and preorders.</p><p>Full lists: <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a> and <a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html">fall/holiday 2026 releases</a>.</p>')
home_pre = (f'<p><b>Next prerelease:</b> {plink(h_pre, h_pre["name"])} prerelease events run {E(h_pre["prerelease"])} at local game stores.</p>' if h_pre else "")
if h_pre: home_faq.insert(1, ("When is the next MTG prerelease?", f'{plink(h_pre, h_pre["name"])} prerelease events run {E(h_pre["prerelease"])} at local game stores, before the {nice_date(h_pre)} release.'))
_h_dec = [r for r in _h6 if r["release_date"][:7] == today[:7]]
if _h_dec: home_faq.insert(2, (f"Are there any more MTG releases in {TODAY.strftime('%B %Y')}?", "Yes: " + and_list([f"{plink(r, short_name(r))} ({nice_date(r)})" for r in _h_dec])
                               + f'. See the <a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html">fall/holiday 2026 guide</a> for gifts and ship dates.'))
home_faq_html = "<h2>MTG release FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in home_faq)
# How-to sits next to the existing calendar.ics links. It does not add a new feed file.
CAL_HOWTO = (
 f'<h2 id="add-to-google-calendar">Add MTG release dates to Google Calendar</h2>'
 f'<p>Every dated release is already in <a href="{BASE}/calendar.ics">calendar.ics</a>. Subscribe once and later dates show up in the same calendar. '
 'These steps use the feed links already on this page.</p>'
 '<ol>'
 '<li><b>Google Calendar.</b> Open <a href="https://calendar.google.com/calendar/r?cid=webcal://mtgdrops.com/calendar.ics" rel=nofollow>Add to Google Calendar</a> and confirm the calendar named "MTG Drops: MTG release calendar".</li>'
 '<li><b>If that link does not open a subscribe dialog:</b> in Google Calendar on the web, choose Other calendars (+), then From URL, and paste <code>https://mtgdrops.com/calendar.ics</code>.</li>'
 f'<li><b>Apple Calendar.</b> Open <a href="webcal://mtgdrops.com/calendar.ics" rel=nofollow>Apple / Outlook (webcal)</a>, or <a href="{BASE}/calendar.ics">download the .ics</a> and open it. Subscribe, so later releases are added, instead of importing a one-time copy.</li>'
 '<li><b>Outlook.</b> Choose Calendar, Add calendar, Subscribe from web, and paste <code>https://mtgdrops.com/calendar.ics</code>. The webcal link also opens in many desktop calendar apps.</li>'
 f'<li><b>Secret Lair dates only.</b> The same three links are on the <a href="{BASE}/secret-lair.html">Secret Lair page</a> for <a href="{BASE}/secret-lair.ics">secret-lair.ics</a>. The feed on this page is every dated release.</li>'
 '</ol>'
 '<p><small>The feed asks calendar apps to refresh about once a day. Dates still come from the same sources as the rest of the site, so verify a date before you buy.</small></p>')
ICS_LINKS = {"calendar.ics": "every MTG release", "secret-lair.ics": "Secret Lair drops only"}
def ics_link(f): return (f'<a href="https://calendar.google.com/calendar/r?cid=webcal://mtgdrops.com/{f}" rel=nofollow>Add to Google Calendar</a> · '
                         f'<a href="webcal://mtgdrops.com/{f}" rel=nofollow>Apple / Outlook (webcal)</a> · <a href="{BASE}/{f}">Download .ics</a>')
home_ld = [{"@context": "https://schema.org", "@type": "WebSite", "@id": f"{SITE_URL}/#website", "name": "MTG Drops", "url": f"{SITE_URL}/", "description": ABOUT, "publisher": {"@id": f"{SITE_URL}/#org"}},
           {"@context": "https://schema.org", **ORG},
           {"@context": "https://schema.org", "@type": "CollectionPage", "@id": f"{SITE_URL}/#page", "name": "MTG Release Calendar 2026–2027", "url": f"{SITE_URL}/", "description": HOME_DESC, "dateModified": PD, "isPartOf": {"@id": f"{SITE_URL}/#website"}, "publisher": {"@id": f"{SITE_URL}/#org"}, "mainEntity": {"@id": f"{SITE_URL}/#releases"}},
           {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in home_faq]},
           {"@context": "https://schema.org", "@type": "ItemList", "@id": f"{SITE_URL}/#releases", "name": "Upcoming Magic: The Gathering releases", "itemListElement": [{"@type": "ListItem", "position": i+1, "url": f"{SITE_URL}/p/{r['slug']}.html", "name": r["name"]} for i, r in enumerate([r for r in up if not r.get("placeholder")])]}]
page("MTG Release Calendar 2026–2027 | MTG Drops", HOME_DESC,
     f"<h1>MTG Release Calendar 2026–2027</h1><p><b>What's dropping in Magic.</b> Last updated: {tdate()}</p>{home_answer}{home_sched}{home_pre}{home_next_sl}<p class=about><small><b>About MTG Drops:</b> {E(ABOUT)} {ABOUT_FEED}</small></p><p>Every upcoming MTG product, with a short buy/skip note. New: <a href=\"{BASE}/guides/mtg-releases-fall-holiday-2026.html\">every MTG product releasing this fall/holiday 2026</a>, with gift picks, the <a href=\"{BASE}/guides/star-trek-mtg-release-guide.html\">MTG Star Trek release guide</a>, and the <a href=\"{BASE}/secret-lair.html\">Secret Lair drop schedule</a>.</p>{FORM}<p class=disc><small>{DISCLOSURE_HTML}</small></p><p><b>Calendar feed:</b> {ics_link("calendar.ics")}</p>{CAL_HOWTO}<div class=f>{btns}</div>" + months + home_faq_html + js, "index.html", home_ld)
_home_html = open(os.path.join("dist", "index.html")).read()
if "When do MTG Black Friday deals start?" not in _home_html or "#black-friday-2026" not in _home_html:
    raise SystemExit("home is missing the Black Friday FAQ deep link")

def title_for(r):
    if r.get("seo_title"): return r["seo_title"]
    sn = r.get("seo_name") or short_name(r); m = mon_yyyy(r).replace("Date TBA", "TBA")
    if r.get("type") == "Commander Precon":
        # Owner-approved pattern (Nov 24, 2026): "Decklist, Value, and Verdict".
        # Prefer "Precons"/"Precon" over "Commander Decks" so the phrase fits in 60 characters.
        stems = []
        for s in (
            r.get("seo_name"),
            re.sub(r" Commander Decks$", " Precons", short_name(r)),
            re.sub(r" Commander Deck$", " Precon", short_name(r)),
            re.sub(r" \S+ Commander Decks$", " Precons", short_name(r)),
            short_name(r).split()[0] + " Precons",
            short_name(r).split()[0],
            short_name(r),
        ):
            if s and s not in stems:
                stems.append(s)
        for stem in stems:
            for phr in (
                ": Decklist, Value, and Verdict | MTG Drops",
                ": Decklist, Value & Verdict | MTG Drops",
                ": Decklist, Value, Verdict | MTG Drops",
            ):
                t = stem + phr
                if len(t) <= 60:
                    return t
        return stems[0] + " | MTG Drops"
    for t in (f"{sn} Release Date ({m}), Price & Preorder | MTG Drops", f"{sn} Release Date ({m}) | MTG Drops", f"{sn} Release Date, {m} | MTG Drops", f"{sn} Release Date | MTG Drops", f"{sn} ({m}) | MTG Drops", f"{sn} | MTG Drops"):
        if len(t) <= 60: return t
    return t
def franchise(r):
    # Shared universe for related-product links. An explicit releases.json "universe" wins, so a Marvel
    # product whose slug does not say "marvel" (Spider-Mania) still joins the group; otherwise a slug
    # containing "marvel" is the Marvel universe.
    u = (r.get("universe") or "").strip().lower()
    if u: return u
    return "marvel" if "marvel" in r["slug"] else None
def related(r):
    if r.get("placeholder"): pool = public
    else: pool = [x for x in public if x is not r]
    pool = [x for x in pool if x is not r]
    sib = [x for x in pool if dated(x) and x["release_date"] == r["release_date"] and {x["type"], r["type"]} & {"Commander Precon"} and ({x["type"], r["type"]} - {"Commander Precon"}) <= set(SETS) and x["type"] != r["type"]]
    pool = [x for x in pool if x not in sib]
    fran = franchise(r)
    univ = [x for x in pool if fran and franchise(x) == fran]
    pool = [x for x in pool if x not in univ]
    key = lambda x: (0, abs((datetime.date.fromisoformat(x["release_date"]) - datetime.date.fromisoformat(r["release_date"])).days)) if dated(x) and dated(r) else ((1, 0) if not dated(x) else (2, 0))
    # Same-date set/commander pair first, then every other release in the same universe (a TBA drop such as
    # Doomsdrop stays linked even though undated products sort last), then the nearest other releases.
    picked = sib + sorted(univ, key=key) + sorted(pool, key=key)
    return picked[:max(4, len(sib) + len(univ))]
TYPE_INFO = {
 "Secret Lair": ("What is a Secret Lair drop?", "Secret Lair is Wizards of the Coast's direct-to-fan line of limited Magic products, sold mainly at MagicSecretLair.com. Most drops are small sets of cards with alternate art, often reprints, sold for a limited time or while supplies last, and not restocked once they end. Cards are tournament-legal wherever the original card is legal. Because supply is limited, prices on the secondary market can move quickly in either direction after a drop closes."),
 "Commander Precon": ("What is a Commander precon?", "A Commander precon (preconstructed deck) is a ready-to-play 100-card deck for Commander (also called EDH), Magic's most popular multiplayer format. Each deck is built around a legendary face commander, usually comes with tokens and a deck box, and can be played straight out of the box or used as a base to upgrade. Precons typically include a mix of new-to-Magic cards and reprints, so many players buy them both to play and for specific singles."),
 "Universes Beyond": ("What is Universes Beyond?", "Universes Beyond is the Magic: The Gathering line that brings other franchises (films, TV, games and comics) into Magic cards. Some Universes Beyond releases are full sets with Play Boosters, Collector Boosters and Bundles that can be legal in Standard; others are Commander decks or Secret Lair drops. Check each product's legality notes before building a deck around it."),
 "Main Set": ("What is a main Magic set?", "A main (premier) set is a Standard-legal Magic expansion released through the year. Main sets are typically sold as Play Boosters (designed for both drafting and opening), Collector Boosters (more foils and alternate-art cards), Bundles, and Commander decks released alongside the set. Prerelease events at local game stores usually run the week before the tabletop release."),
 "Supplemental": ("What is a supplemental product?", "Supplemental products are Magic releases outside the main Standard sets, such as draft-focused remastered sets, Mystery Booster editions and special boxes. They are usually not Standard-legal and are often aimed at Commander or casual play. Availability and print runs vary, so check the official announcement for how and where each one is sold."),
 "Special": ("What is a special release?", "Special releases are one-off or unusual Magic products that do not fit the regular set calendar, such as reprints, anniversary items or event-exclusive products. Sales methods, quantities and legality vary from product to product, so the official announcement is the best reference."),
}
HOWTO = ("How to pre-order", "Before release, most Magic products can be pre-ordered from local game stores (many offer preorder pricing or prerelease bundles), large online retailers, TCGplayer sellers and Amazon. Secret Lair drops are the exception: they are sold mainly at MagicSecretLair.com during a fixed sale window. Compare preorder prices with the MSRP listed above, check the retailer's ship date, and remember that dates marked unconfirmed can change. Prices in stores frequently drop after release, so preordering mainly makes sense if you want the product on day one or supply is limited.")
def fmt(p): return f"${p['usd']:,.2f}"
# ---- Per-product card images (static/products/<slug>-1x1.png 1200x1200, -og.png 1200x630) ----
# Plain generated cards (name, type, release date, MTG Drops branding, a per-product colour); no Wizards art, nothing hotlinked.
# Committed to the repo because CI has no Pillow: a card is regenerated only when Pillow is available and its text changed
# (tracked in manifest.json); a missing/stale card with no Pillow falls back to the site banner (og.png).
import hashlib, colorsys
PCARD_DIR = "static/products"; PCARD_MAN = os.path.join(PCARD_DIR, "manifest.json")
pcard_man = json.load(open(PCARD_MAN)) if os.path.exists(PCARD_MAN) else {}
def pcard_spec(r): return {"name": short_name(r), "type": r["type"], "date": nice_date(r) if dated(r) else "Date TBA", "v": 1}
def pcard_color(slug):
    h = int(hashlib.sha1(slug.encode()).hexdigest()[:6], 16) / 0xFFFFFF
    return tuple(int(c * 255) for c in colorsys.hls_to_rgb(h, 0.42, 0.55))
def pcard_draw(spec, color, W, H, out):
    from PIL import Image, ImageDraw, ImageFont
    def font(sz, bold=True):
        for f in (["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"] if bold else ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]):
            if os.path.exists(f): return ImageFont.truetype(f, sz)
        return ImageFont.load_default()
    im = Image.new("RGB", (W, H), (15, 17, 21)); dr = ImageDraw.Draw(im)
    pad = 80; band = 28 if H < 900 else 36
    dr.rectangle([0, 0, W, band], fill=color); dr.rectangle([0, H - 110, W, H], fill=color)
    dr.text((pad, band + 50), spec["type"].upper(), font=font(44 if H < 900 else 52), fill=color)
    size = 92 if H < 900 else 110; words = spec["name"].split()
    while True:  # wrap the name to the card width, shrinking until it fits in the space above the date
        f = font(size); lines, cur = [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if dr.textlength(t, font=f) <= W - 2 * pad or not cur: cur = t
            else: lines.append(cur); cur = w
        lines.append(cur)
        top = band + 140 if H < 900 else band + 190; lh = int(size * 1.15)
        if top + lh * len(lines) <= H - 110 - (150 if H < 900 else 220) or size <= 40: break
        size -= 6
    for i, ln in enumerate(lines): dr.text((pad, top + i * lh), ln, font=f, fill=(240, 240, 242))
    dr.text((pad, H - 110 - (120 if H < 900 else 170)), ("Release: " if spec["date"] != "Date TBA" else "") + spec["date"], font=font(56 if H < 900 else 64, False), fill=(124, 196, 255))
    dr.text((pad, H - 85), "MTG Drops", font=font(50), fill=(255, 255, 255))
    t = "mtgdrops.com"; f2 = font(38, False); dr.text((W - pad - dr.textlength(t, font=f2), H - 75), t, font=f2, fill=(255, 255, 255))
    im.save(out, optimize=True)
def pcard(r):
    """Return (square_url, wide_url) for a release's card, or None to fall back to og.png."""
    spec = pcard_spec(r); key = hashlib.sha1(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:12]
    files = [os.path.join(PCARD_DIR, f"{r['slug']}-{k}.png") for k in ("1x1", "og")]
    if pcard_man.get(r["slug"]) != key or not all(os.path.exists(f) for f in files):
        try:
            import PIL  # noqa: F401
        except ImportError:
            print(f"warning: product card for {r['slug']} missing/stale and Pillow unavailable; using og.png"); return None
        os.makedirs(PCARD_DIR, exist_ok=True); c = pcard_color(r["slug"])
        pcard_draw(spec, c, 1200, 1200, files[0]); pcard_draw(spec, c, 1200, 630, files[1])
        pcard_man[r["slug"]] = key; json.dump(pcard_man, open(PCARD_MAN, "w"), indent=1, sort_keys=True)
    os.makedirs("dist/products", exist_ok=True)
    for f in files: shutil.copy(f, "dist/products/")
    return tuple(f"{SITE_URL}/products/{os.path.basename(f)}" for f in files)
# ---- Set Phasers deepen (Nov 7, 2026). One product only. ----
# Settled verdict stays "Buy only if you really like Star Trek; otherwise skip."
# Owner approved Nov 7, 2026, 11:51 AM CT (MTG Drops 1:1): one drop is Lower Decks or Beam Me Up;
# two drops are both. Those two lines are published with no Proposed, Draft, or pending-owner label.
# Five foil drops are 5 x $39.99 = $199.95, which is $0.04 under Wizards' $199.99 threshold.
# Unpublished opinions — owner did not approve these. Do not render them. Approval of the one- and
# two-drop picks is not an endorsement of tlhIngan maH, KHAAAAAAAAN, or New Worlds:
# "Add tlhIngan maH only if you want the red ritual package."
# "KHAAAAAAAAN is theme plus mid staples."
# "New Worlds is only for the land art."
PHASERS_SLUG = "secret-lair-star-trek-set-phasers-superdrop"
PHASERS_SETTLED = "Buy only if you really like Star Trek; otherwise skip."
PHASERS_SET_VERDICT = "Buy for drafting/Trek fans; skip sealed speculation."
PHASERS_CMD_VERDICT = "buy regular, skip CE at markup"
PHASERS_WIZ = "https://magic.wizards.com/en/news/announcements/secret-lair-set-phasers-to-superdrop"
PHASERS_SHIP = "https://secretlair-support.wizards.com/hc/en-us/articles/5149533669652-Secret-Lair-Production-and-Shipping-Status"
PHASERS_SHIP_CHECKED = "2026-11-16"
PHASERS_SCRYFALL = "https://scryfall.com/"
PHASERS_ACCOUNT = "https://myaccounts.wizards.com/registration"
PHASERS_CHECKED = "2026-11-09"  # contents, singles, and sale-day announcement details
PHASERS_SALE_CHECKED = "2026-11-27"  # live storefront stock / still-on-sale check
PHASERS_OPEN = sl_sale_open(next(x for x in data if x["slug"] == PHASERS_SLUG))  # past tense once the Nov 9 9 AM PT sale has opened
PHASERS_TIME_Q = "When did the Star Trek Secret Lair go on sale?" if PHASERS_OPEN else "What time does the Star Trek Secret Lair go on sale?"
PHASERS_PICK_ONE = "Lower Decks if you want the Thrasios and Silas Renn partners; otherwise Beam Me Up for blink and enter-the-battlefield staples."
PHASERS_PICK_TWO = "Lower Decks and Beam Me Up for playables. There is no approved pick for Assimilation."
# Same sentences as the comment above. Used only to reject a build that renders them. Not interpolated into HTML.
PHASERS_UNPUBLISHED = (
    "Add tlhIngan maH only if you want the red ritual package.",
    "KHAAAAAAAAN is theme plus mid staples.",
    "New Worlds is only for the land art.",
)
PHASERS_BEAM = [("Eerie Interlude", 768), ("Momentary Blink", 19), ("Essence Flux", 62), ("Conjurer's Closet", 340)]
PHASERS_KHAN = [("Wrath of the Skies", 284), ("Commandeer", 427), ("Illusionist's Gambit", 37), ("Buried Alive", 332), ("Genesis Wave", 39), ("Fracture", 28)]
PHASERS_LD = [("Inti, Seneschal of the Sun", 106), ("Kambal, Profiteering Mayor", 597),
              ("Silas Renn foil (Commander 2016; Scryfall listed no non-foil price)", 1139),
              ("Thrasios foil (Commander 2016)", 2714), ("Weatherlight", 141)]
PHASERS_KLINGON = [("Demand Answers", 83), ("Relentless Assault", 354), ("Seething Song", 1109), ("War's Toll", 1068), ("Warstorm Surge", 147)]
def money_c(c):
    c = int(c)
    return f"${c // 100:,}.{c % 100:02d}"
def phasers_link(href, text, nofollow=False):
    rel = " rel=nofollow" if nofollow else ""
    return f'<a href="{E(href)}"{rel}>{E(text)}</a>'
def faq_visible(a):
    """Plain FAQ answers are escaped. An answer that already contains a tag is HTML from this file."""
    return a if "<" in a else E(a)
def _usd_cents(rel, label):
    hits = [p["usd"] for p in rel.get("prices") or [] if p["label"] == label]
    if len(hits) != 1: raise SystemExit(f"price missing: {rel['slug']} {label}")
    return int(round(hits[0] * 100))
def phasers_facts():
    r = next(x for x in data if x["slug"] == PHASERS_SLUG)
    st = next(x for x in data if x["slug"] == "star-trek")
    cmd = next(x for x in data if x["slug"] == "star-trek-commander")
    if r.get("last_checked") != PHASERS_SALE_CHECKED: raise SystemExit("Set Phasers last_checked must be " + PHASERS_SALE_CHECKED)
    if PHASERS_SETTLED not in r["note"]: raise SystemExit("Set Phasers settled verdict missing")
    if PHASERS_SET_VERDICT not in st["note"]: raise SystemExit("Star Trek set verdict missing")
    if PHASERS_CMD_VERDICT not in cmd["note"]: raise SystemExit("Star Trek Commander verdict missing")
    if "Transporter Boondoggle" not in (r.get("window") or "") or "199.99" not in (r.get("window") or ""):
        raise SystemExit("Set Phasers window is missing the bonus threshold")
    if "not a new sale" not in (r.get("window") or ""): raise SystemExit("Set Phasers window must say Dec 16 is not a new sale")
    if "December 17, 2026" not in (r.get("window") or "") and "Dec 17, 2026" not in (r.get("window") or ""): raise SystemExit("Set Phasers window is missing the official US shipping window")
    if "low stock on Assimilation and New Worlds" not in (r.get("window") or ""): raise SystemExit("Set Phasers window is missing the Nov 27 storefront stock note")
    if PHASERS_SHIP not in (r.get("field_sources") or {}).values(): raise SystemExit("Set Phasers field_sources must cite the shipping-status page")
    if len(r.get("inside") or []) != 6: raise SystemExit("Set Phasers should list all six revealed drops")
    if not any("Assimilation" in c for c in r.get("contents") or []): raise SystemExit("Set Phasers contents should name Assimilation")
    nonfoil, foil = _usd_cents(r, "Each drop, non-foil"), _usd_cents(r, "Each drop, foil")
    five, six = 5 * foil, 6 * nonfoil
    mix33, mix42 = 3 * foil + 3 * nonfoil, 4 * foil + 2 * nonfoil
    threshold = 19999
    if (nonfoil, foil, five, six, threshold - five, threshold - six, mix33, mix42) != (2999, 3999, 19995, 17994, 4, 2005, 20994, 21994):
        raise SystemExit(f"Set Phasers bonus math drifted: nonfoil={nonfoil} foil={foil} five={five} six={six} mix33={mix33} mix42={mix42}")
    beam, khan, ld, klingon = (sum(c for _, c in rows) for rows in (PHASERS_BEAM, PHASERS_KHAN, PHASERS_LD, PHASERS_KLINGON))
    partners = PHASERS_LD[2][1] + PHASERS_LD[3][1]
    if (beam, khan, ld, klingon, partners) != (1189, 1147, 4697, 2761, 3853):
        raise SystemExit(f"Set Phasers Scryfall totals drifted: {beam} {khan} {ld} {klingon} {partners}")
    inside = json.dumps(r["inside"])
    for needle in ("Eerie Interlude", "Momentary Blink", "Essence Flux", "Conjurer's Closet", "Wrath of the Skies", "Commandeer",
                   "Illusionist's Gambit", "Buried Alive", "Genesis Wave", "Fracture", "Inti, Seneschal of the Sun",
                   "Kambal, Profiteering Mayor", "Silas Renn", "Thrasios", "Weatherlight", "Demand Answers", "Relentless Assault",
                   "Seething Song", "War's Toll", "Warstorm Surge", "Alayna Danner", "S.S. Cerritos",
                   "Suture Priest", "Hive Mind", "Yawgmoth Praetor", "K'rrik", "Elas il-Kor"):
        if needle not in inside: raise SystemExit("Set Phasers inside list is missing " + needle)
    st_inside, cmd_inside = json.dumps(st["inside"]), json.dumps(cmd["inside"])
    for needle, blob in (("14 cards", st_inside), ("actor-signed headliner", st_inside), ("9 Play Boosters", st_inside),
                         ("Ready-to-play 100-card deck", cmd_inside), ("Same 100-card list in surge foil", cmd_inside)):
        if needle not in blob: raise SystemExit("Star Trek product text missing: " + needle)
    bg = dict(st.get("buy_guide") or [])
    if "easiest gift for a Trek fan" not in bg.get("Bundles / Beam Me Up Bundles", ""): raise SystemExit("Star Trek bundle line missing")
    if "not as a sealed investment" not in bg.get("Collector Boosters", ""): raise SystemExit("Star Trek collector line missing")
    if "Secret Lair debut" not in r["note"]: raise SystemExit("Set Phasers note lost the partner debut line")
    return dict(r=r, st=st, cmd=cmd, nonfoil=money_c(nonfoil), foil=money_c(foil), five_foil=money_c(five), six_nonfoil=money_c(six),
                five_short=money_c(threshold - five), six_short=money_c(threshold - six), mix33=money_c(mix33), mix42=money_c(mix42),
                threshold=money_c(threshold), play=money_c(_usd_cents(st, "Play Booster")), collector=money_c(_usd_cents(st, "Collector Booster")),
                bundle=money_c(_usd_cents(st, "Bundle")), cmd_price=money_c(_usd_cents(cmd, "Commander Deck (each)")),
                ce=money_c(_usd_cents(cmd, "Collector's Edition (each)")), beam=money_c(beam), khan=money_c(khan), ld=money_c(ld),
                klingon=money_c(klingon), partners=money_c(partners), promo=money_c(258),
                self_path=f"{BASE}/p/{PHASERS_SLUG}.html", st_path=f"{BASE}/p/star-trek.html", cmd_path=f"{BASE}/p/star-trek-commander.html",
                guide_path=f"{BASE}/guides/star-trek-mtg-release-guide.html")
def phasers_time_answer(href):
    if PHASERS_OPEN:
        return ("Set Phasers to Superdrop went on sale Nov 9, 2026 at 9 a.m. PT (11 a.m. CT / 12 p.m. ET) at "
                + phasers_link(SL_STORE, "MagicSecretLair.com")
                + ", while supplies last. A cart does not reserve the drop. The order is secured only when checkout is completed. Have a Wizards account ready, with shipping and payment saved. Steps: "
                + phasers_link(href, "how to buy") + ". Last checked Nov 9, 2026.")
    return ("Set Phasers to Superdrop goes on sale Nov 9, 2026 at 9 a.m. PT (11 a.m. CT / 12 p.m. ET) at "
            + phasers_link(SL_STORE, "MagicSecretLair.com")
            + ". The pre-queue opens at 8 a.m. PT. Add any product and proceed to checkout before 9 a.m. PT; shoppers already in the pre-queue get a random spot when the sale opens. "
            "A cart does not reserve the drop. The order is secured only when checkout is completed. Have a Wizards account ready, with shipping and payment saved. Steps: "
            + phasers_link(href, "sale-day checklist") + ". Last checked Nov 9, 2026.")
def phasers_which_answer(href):
    return ("The settled verdict is unchanged: Buy only if you really like Star Trek; otherwise skip. "
            f"One drop: {E(PHASERS_PICK_ONE)} "
            f"Two drops: {E(PHASERS_PICK_TWO)} "
            "Details: " + phasers_link(href, "If you only buy one or two drops") + ".")
def phasers_bonus_answer(f):
    return (f"Wizards adds one foil Return of the Wildspeaker, printed as \"Transporter Boondoggle,\" for every {f['threshold']} spent on this Superdrop, while supplies last "
            f"({phasers_link(PHASERS_WIZ, 'Wizards')}). Five foil drops are 5 × {f['foil']} = {f['five_foil']}, which is {f['five_short']} under {f['threshold']}, so that cart is short of the published threshold. "
            f"Six non-foil drops are 6 × {f['nonfoil']} = {f['six_nonfoil']}, which is {f['six_short']} short, so non-foil drops alone need foils or extra drops. "
            f"Three foil and three non-foil is {f['mix33']}. Four foil and two non-foil is {f['mix42']}. Those two carts are over {f['threshold']}. "
            f"The promo is a foil Secret Lair treatment. A non-foil Return of the Wildspeaker was about {f['promo']} on {phasers_link(PHASERS_SCRYFALL, 'Scryfall', nofollow=True)} on Nov 7, 2026; do not treat that as the promo's price. "
            "Last checked Nov 9, 2026.")
def phasers_collector_answer(f):
    return ("They answer different wants, and this page does not call the Superdrop the better buy. Buy the Superdrop only if you really like Star Trek; otherwise skip. "
            f"A Star Trek Collector Booster is {f['collector']} MSRP and is for foil Booster Fun cards and the actor-signed headliners, not a sealed investment. "
            f"The set verdict stays: {PHASERS_SET_VERDICT} "
            f"A Star Trek Bundle ({f['bundle']} MSRP) or a regular Commander deck ({f['cmd_price']} MSRP) usually gives more playable Magic for the money. "
            f"Skip Collector's Edition Commander decks marked up above the {f['ce']} MSRP. See "
            + phasers_link("#superdrop-vs-star-trek", "Superdrop vs Star Trek Play / Collector / Commander") + ".")
def phasers_ship_answer():
    return ("Dec 16, 2026 is the US release and ship date, not a new sale. The sale opened Nov 9, 2026, and stays open while supplies last. "
            + "Wizards' " + phasers_link(PHASERS_SHIP, "Secret Lair shipping-status page")
            + " lists the official window: US store release Dec 16, 2026; expected shipping Dec 17, 2026 – Mar 17, 2027. "
            + "EU/UK stores: release Jan 25, 2027; expected shipping Jan 26, 2027 – Apr 26, 2027. "
            + "Orders over $99 ship free under Wizards' terms (see "
            + phasers_link(SL_STORE, "MagicSecretLair.com")
            + " for details). That is a shipping-cost rule, not a delivery date. Last checked Nov 16, 2026.")
def phasers_singles_answer(f):
    return (f"Often, if you only want the playable cards in a staple-heavy drop. These are about-prices from the cheapest listed printings on {phasers_link(PHASERS_SCRYFALL, 'Scryfall', nofollow=True)} on Nov 7, 2026, not our sale prices. "
            f"Beam Me Up playables are about {f['beam']} versus {f['nonfoil']} sealed, so singles usually win for playables and sealed is for the art and theme. "
            f"KHAAAAAAAAN playables are about {f['khan']} versus {f['nonfoil']} sealed, so singles win for playables. "
            f"Lower Decks is about {f['ld']} with the foil Thrasios and Silas Renn partners included, versus {f['nonfoil']} sealed, so the sealed non-foil drop can cost less than buying both partners. "
            f"tlhIngan maH is about {f['klingon']} versus {f['nonfoil']} sealed, roughly even, and sealed is the Klingon reversible art. "
            "New Worlds is themed basic lands by Alayna Danner, with no meaningful non-themed singles comparison, so sealed is for the art. Card-by-card figures: "
            + phasers_link("#sealed-vs-singles", "Sealed drop vs singles build") + ". Last checked Nov 9, 2026.")
def phasers_extra_faqs(f):
    return [
        (PHASERS_TIME_Q, phasers_time_answer("#sale-day-checklist")),
        ("Which Set Phasers drops are worth buying?", phasers_which_answer("#one-or-two-drops")),
        ("What is the Transporter Boondoggle bonus card?", phasers_bonus_answer(f)),
        ("Is the Star Trek Secret Lair better than Star Trek Collector Boosters?", phasers_collector_answer(f)),
        ("When will Set Phasers to Superdrop ship?", phasers_ship_answer()),
        ("Is it cheaper to buy Set Phasers singles instead of the sealed drops?", phasers_singles_answer(f)),
    ]
def phasers_hub_faqs():
    page = f"{BASE}/p/{PHASERS_SLUG}.html"
    return [
        (PHASERS_TIME_Q, phasers_time_answer(page + "#sale-day-checklist")),
        ("Which Set Phasers drops are worth buying?", phasers_which_answer(page + "#one-or-two-drops")),
        ("When will Set Phasers to Superdrop ship?", phasers_ship_answer()),
    ]
def _singles_bits(rows):
    return "; ".join(f"{E(name)} {money_c(cents)}" for name, cents in rows)
def _itemlist(name, names, urls):
    els = []
    for i, (n, u) in enumerate(zip(names, urls)):
        el = {"@type": "ListItem", "position": i + 1, "name": n}
        if u: el["url"] = u
        els.append(el)
    return {"@context": "https://schema.org", "@type": "ItemList", "name": name, "numberOfItems": len(els), "itemListElement": els}
def set_phasers_deepen():
    f = phasers_facts()
    st_abs, cmd_abs = SITE_URL + f["st_path"], SITE_URL + f["cmd_path"]
    self_abs = SITE_URL + f["self_path"]
    answer = (
        ("<p><b>When did the Star Trek Secret Lair go on sale, and is it worth it?</b> Secret Lair x Star Trek: Set Phasers to Superdrop went on sale Nov 9, 2026 at 9 a.m. PT (11 a.m. CT / 12 p.m. ET) at "
         if PHASERS_OPEN else
         "<p><b>When is the Star Trek Secret Lair and is it worth it?</b> Secret Lair x Star Trek: Set Phasers to Superdrop goes on sale Nov 9, 2026 at 9 a.m. PT (11 a.m. CT / 12 p.m. ET) at ")
        + phasers_link(SL_STORE, "MagicSecretLair.com")
        + ("" if PHASERS_OPEN else ", with a pre-queue from 8 a.m. PT")
        + f". It's six themed drops at {f['nonfoil']} non-foil / {f['foil']} foil each ("
        + phasers_link(PHASERS_WIZ, "Wizards")
        + f"), and spending {f['threshold']}+ adds the Transporter Boondoggle bonus while supplies last. Buy it if you really like Star Trek. Otherwise skip — a "
        + phasers_link(f["st_path"], "Star Trek Bundle")
        + " or " + phasers_link(f["cmd_path"], "regular Commander deck")
        + " usually gives more playable Magic for the money. Dec 16, 2026 is the Set Phasers US release and ship date, not a new Set Phasers sale (Marvel: Doomsdrop is a separate drop that day); Wizards expects US orders to ship Dec 17, 2026 – Mar 17, 2027. <i>Last checked: Nov 27, 2026 (store stock); contents and singles last checked Nov 9, 2026; shipping window checked Nov 16, 2026.</i></p>")
    suits = (
        "<h2 id=one-or-two-drops>If you only buy one or two drops</h2>"
        "<p>Who each revealed drop suits. These notes are not a ranking. There is no approved pick for Assimilation.</p><ul>"
        "<li><b>Beam Me Up.</b> Four reversible blink and enter-the-battlefield cards: Eerie Interlude, Momentary Blink, Essence Flux, and Conjurer's Closet. Suits a blink or enter-the-battlefield deck that wants the Trek treatment.</li>"
        "<li><b>KHAAAAAAAAN.</b> Wrath of Khan theme, including Buried Alive, Genesis Wave, Commandeer, and Wrath of the Skies. Suits theme collectors and decks that want those reprints.</li>"
        "<li><b>Lower Decks.</b> Secret Lair debut of Thrasios, Triton Hero and Silas Renn, Seeker Adept, plus Inti, Kambal, and Weatherlight as \"S.S. Cerritos, California-Class.\" Suits partner-commander players and Lower Decks fans.</li>"
        "<li><b>tlhIngan maH.</b> Five reversible English/Klingon red cards, including Seething Song. Suits players who want that red package or the Klingon art.</li>"
        "<li><b>New Worlds.</b> Ten basic lands by Alayna Danner, two of each basic. Suits buyers who want the land art.</li>"
        "<li><b>Assimilation.</b> Five Borg-themed cards: Suture Priest as \"PsychoMatrix,\" Hive Mind, Gix, Yawgmoth Praetor as \"The Negatronic Man,\" K'rrik, Son of Yawgmoth as \"Number One of One,\" and Elas il-Kor, Sadistic Pilgrim as \"D'k Tahg.\" There is no approved pick for this drop.</li></ul>"
        "<div class=card><p><b>One drop, or two.</b> The page verdict stays: "
        + E(PHASERS_SETTLED) + "</p><ul>"
        f"<li><b>One drop:</b> {E(PHASERS_PICK_ONE)}</li>"
        f"<li><b>Two drops:</b> {E(PHASERS_PICK_TWO)}</li></ul></div>")
    bonus = (
        "<h2 id=transporter-boondoggle>Transporter Boondoggle ($199.99 threshold)</h2>"
        + checked({"last_checked": PHASERS_CHECKED, "source": PHASERS_WIZ}, with_sources=True)
        + f"<p>For every {f['threshold']} spent, {phasers_link(PHASERS_WIZ, 'Wizards')} adds one foil Return of the Wildspeaker as \"Transporter Boondoggle,\" while supplies last. List prices on Nov 9, 2026:</p><ul>"
        f"<li>Five foil drops: 5 × {f['foil']} = {f['five_foil']}. That is {f['five_short']} under {f['threshold']}, so five foil drops are short of the published threshold.</li>"
        f"<li>Six non-foil drops: 6 × {f['nonfoil']} = {f['six_nonfoil']}. That is {f['six_short']} short, so non-foil drops alone need foils or extra drops.</li>"
        f"<li>Three foil and three non-foil: {f['mix33']}, over {f['threshold']}.</li>"
        f"<li>Four foil and two non-foil: {f['mix42']}, over {f['threshold']}.</li></ul>"
        f"<p>The promo is a foil Secret Lair treatment. {phasers_link(PHASERS_SCRYFALL, 'Scryfall', nofollow=True)} listed a non-foil Return of the Wildspeaker at about {f['promo']} on Nov 7, 2026. Do not equate that printing with this foil promo. No other bonus is announced.</p>")
    cmp_rows = [
        ("Secret Lair x Star Trek: Set Phasers to Superdrop", f["self_path"], self_abs,
         "Six themed drops: Beam Me Up, KHAAAAAAAAN, Lower Decks, tlhIngan maH, New Worlds, and Assimilation.",
         f"{f['nonfoil']} non-foil / {f['foil']} foil per drop (Wizards sale price)", PHASERS_SETTLED),
        ("Star Trek Play Booster", f["st_path"], st_abs, "14-card Play Booster for drafting.", f"{f['play']} MSRP", PHASERS_SET_VERDICT),
        ("Star Trek Collector Booster", f["st_path"], st_abs, "Collector Booster. Only place to find the 7 actor-signed headliner cards.", f"{f['collector']} MSRP",
         "Only worth it if you're chasing foil Booster Fun cards or the actor-signed headliners, not as a sealed investment."),
        ("Star Trek Bundle", f["st_path"], st_abs, "9 Play Boosters, lands, and accessories.", f"{f['bundle']} MSRP",
         "Easiest gift for a Trek fan. " + PHASERS_SET_VERDICT),
        ("Star Trek Commander deck (regular)", f["cmd_path"], cmd_abs, "Ready-to-play 100-card deck.", f"{f['cmd_price']} MSRP", "Buy regular, skip CE at markup."),
        ("Star Trek Collector's Edition Commander deck", f["cmd_path"], cmd_abs, "Same 100-card list in surge foil.", f"{f['ce']} MSRP", "Skip CE at markup."),
    ]
    cmp_html = "".join("<tr><td>" + phasers_link(path, name) + f"</td><td>{E(what)}</td><td>{E(price)}</td><td>{E(who)}</td></tr>" for name, path, _abs, what, price, who in cmp_rows)
    vs = (
        "<h2 id=superdrop-vs-star-trek>Superdrop vs Star Trek Play / Collector / Commander</h2>"
        f"<p>What you get, the price, and who it is for. Star Trek prices are MSRP from {phasers_link(f['st_path'], f['st']['name'])} and {phasers_link(f['cmd_path'], 'Star Trek Commander Decks')}. "
        f"Superdrop prices are the Wizards sale price. The verdicts below are the ones already on those pages, not new set-level calls. Full notes: {phasers_link(f['guide_path'], 'MTG Star Trek release guide')}. "
        "A Star Trek Bundle or regular Commander deck usually gives more playable Magic for the money.</p>"
        "<table><tr><th>Product</th><th>What you get</th><th>Price</th><th>Who it's for</th></tr>" + cmp_html + "</table>")
    singles_rows = [
        ("Beam Me Up", f"about {f['beam']} — " + _singles_bits(PHASERS_BEAM), "Singles usually win for playables. Sealed is for the art and theme."),
        ("KHAAAAAAAAN", f"about {f['khan']} — " + _singles_bits(PHASERS_KHAN), "Singles win for playables."),
        ("Lower Decks", f"about {f['ld']} — " + _singles_bits(PHASERS_LD), f"Sealed non-foil can cost less than buying both foil partners (about {f['partners']} together)."),
        ("tlhIngan maH", f"about {f['klingon']} — " + _singles_bits(PHASERS_KLINGON), "Roughly even with the non-foil drop. Sealed is for the Klingon reversible art."),
        ("New Worlds", "No meaningful non-themed singles price. Themed basics by Alayna Danner.", "Sealed is for the art."),
    ]
    singles_html = "".join(f"<tr><td>{E(drop)}</td><td>{f['nonfoil']}</td><td>{bits}</td><td>{E(read)}</td></tr>" for drop, bits, read in singles_rows)
    singles = (
        "<h2 id=sealed-vs-singles>Sealed drop vs singles build (dated Nov 7)</h2>"
        + checked({"last_checked": PHASERS_CHECKED, "source": PHASERS_SCRYFALL}, with_sources=True)
        + "<p>Cheapest listed printings on Scryfall, Nov 7, 2026, in USD. These are market snapshots, not our sale prices, and not a resale database. The sealed column is the Wizards non-foil drop price.</p>"
        "<table><tr><th>Drop</th><th>Sealed non-foil</th><th>Playable singles (Scryfall, Nov 7)</th><th>Read</th></tr>" + singles_html + "</table>"
        f"<p>The Read column uses the {f['nonfoil']} non-foil price. A foil drop is {f['foil']}. At {f['foil']}, Beam Me Up and KHAAAAAAAAN singles still cost less, tlhIngan maH singles (about {f['klingon']}) cost less, "
        f"and Lower Decks is above the two foil partners (about {f['partners']}) and below the five-card total (about {f['ld']}). "
        f"The Transporter Boondoggle promo is a foil Secret Lair Return of the Wildspeaker. Scryfall's non-foil printing was about {f['promo']} on Nov 7, 2026. Do not equate that with the promo.</p>")
    sale = (
        "<h2 id=sale-day-checklist>Sale-day checklist</h2>"
        + checked({"last_checked": PHASERS_SALE_CHECKED, "source": SL_STORE}, with_sources=True)
        + "<ol>"
        + (f"<li><b>Sale:</b> went on sale Nov 9, 2026, 9 a.m. PT / 11 a.m. CT / 12 p.m. ET, only at {phasers_link(SL_STORE, 'MagicSecretLair.com')}, while supplies last.</li>"
           if PHASERS_OPEN else
           f"<li><b>Sale:</b> Nov 9, 2026, 9 a.m. PT / 11 a.m. CT / 12 p.m. ET, only at {phasers_link(SL_STORE, 'MagicSecretLair.com')}.</li>"
           "<li><b>Pre-queue:</b> 8 a.m. PT (10 a.m. CT / 11 a.m. ET), one hour before the sale. Add any product and proceed to checkout before 9 a.m. PT. Shoppers already in the pre-queue get a random spot when the sale opens. After 9 a.m. PT, you join in the order you reach checkout.</li>")
        + f"<li><b>Account ready:</b> create a Wizards account and save shipping and payment at {phasers_link(PHASERS_ACCOUNT, 'myaccounts.wizards.com/registration')}. Double-check the shipping address. Wizards lists both on the sale checklist.</li>"
        "<li><b>Cart does not reserve.</b> Adding products to your cart does not reserve them. The order is secured only when checkout is completed.</li>"
        f"<li><b>Shipping window:</b> Dec 16, 2026 is the US release and ship date, not a new sale. Official window, per Wizards' {phasers_link(PHASERS_SHIP, 'Secret Lair shipping-status page')}: US store release Dec 16, 2026; expected shipping Dec 17, 2026 – Mar 17, 2027 (EU/UK release Jan 25, 2027; shipping Jan 26, 2027 – Apr 26, 2027). Last checked Nov 16, 2026.</li>"
        f"<li><b>Shipping cost:</b> orders over $99 ship free under Wizards' terms (see {phasers_link(SL_STORE, 'MagicSecretLair.com')} for details). That is not a delivery date.</li>"
        "<li><b>While supplies last,</b> including the Transporter Boondoggle promo.</li>"
        f"<li><b>Store stock as of Nov 27, 2026:</b> the Secret Lair storefront shows low stock on Assimilation and New Worlds (foil and non-foil) and on all five official bundles. Beam Me Up, tlhIngan maH!, KHAAAAAAAAN, and Lower Decks remain on sale. Check {phasers_link(SL_STORE, 'MagicSecretLair.com')} before you buy.</li>"
        "</ol>")
    html_out = answer + suits + bonus + vs + singles + sale
    anchor = self_abs
    lists = [
        _itemlist("Superdrop vs Star Trek Play / Collector / Commander", [row[0] for row in cmp_rows], [row[2] for row in cmp_rows]),
        _itemlist("Sealed drop vs singles build, Nov 7, 2026",
                  [f"{drop} — {read}" for drop, _bits, read in singles_rows], [anchor + "#sealed-vs-singles"] * len(singles_rows)),
        _itemlist("Set Phasers one-or-two-drop picks",
                  ["One drop: " + PHASERS_PICK_ONE, "Two drops: " + PHASERS_PICK_TWO],
                  [anchor + "#one-or-two-drops", anchor + "#one-or-two-drops"]),
    ]
    return html_out, phasers_extra_faqs(f), lists
# ---- Extra Life deepen (Nov 9, 2026). One product only. The published verdict stays unchanged. ----
EL_SLUG = "secret-lair-extra-life-rise-of-the-polygons"
EL_WIZ = "https://magic.wizards.com/en/news/announcements/magic-levels-up-with-extra-life-for-2026"
EL_SETTLED = "Buy if you want to support Extra Life or like the art; skip as sealed speculation."
EL_CHECKED = "2026-11-09"  # MagicCon, singles, and charity details
EL_SALE_CHECKED = "2026-11-30"  # official sale ended 1 a.m. PT / 3 a.m. CT
EL_SALE_Q = "Is the Extra Life Secret Lair on sale now?"
EL_SCRYFALL = "https://scryfall.com/"
# Cheapest listed non-foil printings on Scryfall, Nov 9, 2026, in cents USD.
EL_SINGLES = [
    ("Balefire Dragon", 1582),
    ("Big Score", 50),
    ("Young Pyromancer", 24),
    ("Sword of Truth and Justice", 2734),
]
def extra_life_facts():
    r = next(x for x in data if x["slug"] == EL_SLUG)
    if r.get("last_checked") != EL_SALE_CHECKED: raise SystemExit("Extra Life last_checked must be " + EL_SALE_CHECKED)
    if not str(r.get("sale_end") or "").startswith("2026-11-30") or "T01:00:00" not in str(r.get("sale_end")):
        raise SystemExit("Extra Life sale_end must be 2026-11-30 at 1 a.m. PT")
    if r.get("store_offer") == "PreOrder": raise SystemExit("Extra Life store_offer must not stay PreOrder after the sale ended")
    if EL_SETTLED not in r["note"]: raise SystemExit("Extra Life settled verdict missing")
    win = r.get("window") or ""
    if "On sale now through" in win: raise SystemExit("Extra Life window still says on sale now")
    if "ended Nov 30" not in win or "1 a.m. PT" not in win: raise SystemExit("Extra Life window must say the sale ended Nov 30 at 1 a.m. PT")
    if "Dec 2, 2026" not in win: raise SystemExit("Extra Life window must cite the storefront Dec 2 ship date")
    if "opened Nov 16" not in win: raise SystemExit("Extra Life window missing opened Nov 16")
    if "Nov 13–15" not in win: raise SystemExit("Extra Life window missing MagicCon early dates")
    if re.search(r"9\s*a\.?m\.?\s*PT", win, flags=re.I): raise SystemExit("Extra Life window invents a 9 AM PT start")
    nonfoil, foil, bundle = _usd_cents(r, "Non-foil"), _usd_cents(r, "Foil"), _usd_cents(r, "Full Party Everything Bundle (foil + non-foil)")
    if (nonfoil, foil, bundle) != (3999, 4999, 8998): raise SystemExit(f"Extra Life prices drifted: {nonfoil} {foil} {bundle}")
    singles = sum(c for _, c in EL_SINGLES)
    if singles != 4390: raise SystemExit(f"Extra Life Scryfall totals drifted: {singles}")
    blob = json.dumps(r.get("inside")) + " " + " ".join(r.get("contents") or [])
    for needle in ("Balefire Dragon", "Big Score", "Young Pyromancer", "Sword of Truth and Justice", "Elemental Token"):
        if needle not in blob: raise SystemExit("Extra Life contents missing " + needle)
    return dict(r=r, nonfoil=money_c(nonfoil), foil=money_c(foil), bundle=money_c(bundle), singles=money_c(singles),
                self_path=f"{BASE}/p/{EL_SLUG}.html", hub_path=f"{BASE}/secret-lair.html")
def extra_life_sale_answer():
    return ("No. The official sale of Secret Lair: Rise of the Polygons | Extra Life 2026 ended Nov 30, 2026 at 1 a.m. PT (3 a.m. CT) at "
            + phasers_link(SL_STORE, "MagicSecretLair.com")
            + ". The "
            + phasers_link(EL_WIZ, "Wizards")
            + " announcement does not state a start hour on Nov 16. Limited early copies were also at the MagicCon: Atlanta Extra Life / merch booth Nov 13–15, while supplies last. Last checked Nov 30, 2026.")
def extra_life_magiccon_answer():
    return ("Yes, in limited quantities at the Extra Life / merch booth at MagicCon: Atlanta, Nov 13–15, 2026, while supplies last ("
            + phasers_link(EL_WIZ, "Wizards")
            + "). Wizards says 100% of proceeds from Extra Life merchandise and this drop at the booth (minus third-party fees) go to Extra Life. Dragon Shield playmats ($25) and sleeves ($20) are MagicCon-only; $10 from each item goes to Extra Life. This page does not promise booth stock or hours. Last checked Nov 9, 2026.")
def extra_life_singles_answer(f):
    return (f"Often only if you want one or two of the cards, not the whole drop. Cheapest listed printings on {phasers_link(EL_SCRYFALL, 'Scryfall', nofollow=True)} on Nov 9, 2026 total about {f['singles']} versus {f['nonfoil']} for the sealed non-foil drop, so sealed is a little cheaper for all four cards and also includes the Elemental token, the art, and the charity split. Buy the drop if you want to support Extra Life or like the art; skip it as sealed speculation. Card-by-card figures: "
            + phasers_link("#sealed-vs-singles", "Sealed drop vs singles") + ". Last checked Nov 9, 2026.")
def extra_life_charity_answer():
    return ("Online, fifty percent (50%) of the sales price (less third-party transaction fees) is donated to Children's Miracle Network via Our Change Foundation for Seattle Children's Hospital ("
            + phasers_link(EL_WIZ, "Wizards")
            + "). At the MagicCon: Atlanta booth, Wizards says 100% of proceeds from Extra Life merchandise and this drop (minus third-party fees) go to Extra Life. Last checked Nov 9, 2026.")
EL_STORE = "https://secretlair.wizards.com/us/en/product/1256026/rise-of-the-polygons-extra-life-2026"
def extra_life_ship_answer():
    return ("The Secret Lair storefront listed shipping as Dec 2, 2026, as of Nov 27, 2026 ("
            + phasers_link(EL_STORE, "MagicSecretLair.com")
            + "). That is a ship date from the store, not a delivery-by date, so we can't promise it arrives before Christmas. The "
            + phasers_link(EL_WIZ, "Wizards")
            + " announcement does not give a shipping window. Last checked Nov 27, 2026.")
def extra_life_extra_faqs(f):
    return [
        (EL_SALE_Q, extra_life_sale_answer()),
        ("Can I buy Rise of the Polygons at MagicCon Atlanta?", extra_life_magiccon_answer()),
        ("Is the Extra Life Secret Lair worth it compared to singles?", extra_life_singles_answer(f)),
        ("How much of Extra Life Secret Lair sales go to charity?", extra_life_charity_answer()),
        ("Will Rise of the Polygons arrive before Christmas?", extra_life_ship_answer()),
    ]
def extra_life_hub_faqs():
    page = f"{BASE}/p/{EL_SLUG}.html"
    return [
        (EL_SALE_Q, extra_life_sale_answer()),
        ("Can I buy Rise of the Polygons at MagicCon Atlanta?", extra_life_magiccon_answer()),
    ]
def extra_life_deepen():
    f = extra_life_facts()
    self_abs = SITE_URL + f["self_path"]
    answer = (
        "<p><b>When is the Extra Life Secret Lair and is it worth it?</b> Secret Lair: Rise of the Polygons | Extra Life 2026 went on sale Nov 16, 2026 at "
        + phasers_link(SL_STORE, "MagicSecretLair.com")
        + ". The official sale ended Nov 30, 2026 at 1 a.m. PT (3 a.m. CT). Limited early copies were at the MagicCon: Atlanta Extra Life / merch booth Nov 13–15. It's four reprints plus an Elemental token (Balefire Dragon, Big Score, Young Pyromancer, Sword of Truth and Justice) at "
        + f"{f['nonfoil']} non-foil / {f['foil']} foil ("
        + phasers_link(EL_WIZ, "Wizards")
        + "). Online, 50% of the sales price (less third-party fees) supports Extra Life / Children's Miracle Network for Seattle Children's Hospital; Wizards says 100% of booth proceeds for this drop and Extra Life merch (minus fees) go to Extra Life. Buy it if you want to support Extra Life or like the art. Skip it as sealed speculation — price the singles if you only want one or two of the playable cards. The Secret Lair storefront listed shipping as Dec 2, 2026, as of Nov 27, 2026. <i>Last checked: Nov 30, 2026 (sale ended); storefront bundle and shipping last checked Nov 27, 2026; contents, singles and charity details last checked Nov 9, 2026.</i></p>")
    magiccon = (
        "<h2 id=magiccon-early>MagicCon: Atlanta early window (Nov 13–15)</h2>"
        + checked({"last_checked": EL_CHECKED, "source": EL_WIZ}, with_sources=True)
        + "<p>Limited early copies are at the Extra Life / merch booth at MagicCon: Atlanta, Nov 13–15, 2026, while supplies last ("
        + phasers_link(EL_WIZ, "Wizards")
        + "). Wizards says 100% of proceeds from Extra Life merchandise and Rise of the Polygons at the booth, minus third-party fees, go to Extra Life. That is a higher stated charity split than the online sale (50% of the sales price, less fees).</p>"
        + "<p>Dragon Shield playmats ($25) and sleeves ($20) are MagicCon-only; $10 from each item is donated to Extra Life. This page does not invent booth stock or hours, and it does not treat a convention ticket as a guaranteed copy of the drop.</p>")
    singles_html = "".join(
        f"<tr><td>{E(name)}</td><td>{money_c(cents)}</td></tr>" for name, cents in EL_SINGLES)
    singles = (
        "<h2 id=sealed-vs-singles>Sealed drop vs singles (dated Nov 9)</h2>"
        + checked({"last_checked": EL_CHECKED, "source": EL_SCRYFALL}, with_sources=True)
        + f"<p>Cheapest listed printings on {phasers_link(EL_SCRYFALL, 'Scryfall', nofollow=True)}, Nov 9, 2026, in USD. These are market snapshots, not our sale prices, and not a resale database. The sealed column is the Wizards non-foil drop price ({f['nonfoil']}). The Elemental token has no meaningful singles comparison.</p>"
        + "<table><tr><th>Card</th><th>Cheapest listed single (Scryfall, Nov 9)</th></tr>" + singles_html
        + f"<tr><td>Four-card total</td><td>about {f['singles']}</td></tr></table>"
        + f"<p>The four cheapest listed printings total about {f['singles']}, a little more than the {f['nonfoil']} non-foil drop. Sealed also includes the Elemental token, the low-poly art, and the charity split. If you only want one or two of the cards, buying those singles can still cost less. A foil drop is {f['foil']}. "
        + E(EL_SETTLED) + "</p>")
    sale = (
        "<h2 id=sale-checklist>Online sale checklist</h2>"
        + checked({"last_checked": EL_SALE_CHECKED, "source": EL_WIZ}, with_sources=True)
        + "<ol>"
        + "<li><b>Online window:</b> the official sale ran through Nov 30, 2026 at 1 a.m. PT (3 a.m. CT) and has ended. It was only at "
        + phasers_link(SL_STORE, "MagicSecretLair.com")
        + ". The sale opened Nov 16. The " + phasers_link(EL_WIZ, "Wizards") + " announcement does not state a start hour on Nov 16.</li>"
        + f"<li><b>Price:</b> {f['nonfoil']} non-foil / {f['foil']} foil, or {f['bundle']} for the Full Party Everything Bundle (foil + non-foil).</li>"
        + "<li><b>Account:</b> have a Wizards account ready, with shipping and payment saved. Recent Secret Lair sales say a cart does not reserve a drop; the order is secured only when checkout is completed.</li>"
        + "<li><b>Shipping:</b> the Secret Lair storefront listed shipping as Dec 2, 2026, as of Nov 27, 2026 ("
        + phasers_link(EL_STORE, "MagicSecretLair.com")
        + "). That is a ship date from the store, not a promised delivery date. The "
        + phasers_link(EL_WIZ, "Wizards")
        + " announcement does not give a shipping window.</li>"
        + "<li><b>Charity split (online):</b> 50% of the sales price, less third-party transaction fees, supports Extra Life / Children's Miracle Network for Seattle Children's Hospital.</li>"
        + "</ol>")
    arena = (
        "<h2 id=arena-cosmetics>MTG Arena cosmetics</h2>"
        + checked({"last_checked": EL_CHECKED, "source": EL_WIZ}, with_sources=True)
        + "<p>Two sleeve bundles and a sticker emote are in the MTG Arena store from Nov 16–30: the Secret Lair sleeve bundle is 3,000 gems, the Extra Life sleeve bundle is 1,800 gems, and the emote is 800 gems ("
        + phasers_link(EL_WIZ, "Wizards")
        + "). All proceeds, less transaction fees, are donated to Extra Life, benefiting Seattle Children's Hospital. These are cosmetics, not a substitute for the paper drop.</p>")
    html_out = answer + magiccon + singles + sale + arena
    lists = [
        _itemlist("Sealed drop vs singles, Nov 9, 2026",
                  [f"{name} {money_c(cents)}" for name, cents in EL_SINGLES],
                  [self_abs + "#sealed-vs-singles"] * len(EL_SINGLES)),
    ]
    return html_out, extra_life_extra_faqs(f), lists
def _assert_extra_life_page(path):
    html_text = open(path).read()
    types = _assert_no_banned(html_text)
    for need in ("FAQPage", "ItemList", "Product", "WebPage", "BreadcrumbList"):
        if need not in types: raise SystemExit("Extra Life JSON-LD missing " + need)
    got = _assert_faq_match(html_text, "<h2>FAQ</h2>")
    questions = [q for q, _ in got]
    for q in (EL_SALE_Q, "Can I buy Rise of the Polygons at MagicCon Atlanta?",
              "Is the Extra Life Secret Lair worth it compared to singles?", "How much of Extra Life Secret Lair sales go to charity?",
              "Will Rise of the Polygons arrive before Christmas?"):
        if q not in questions: raise SystemExit("missing FAQ: " + q)
    if "on sale now through nov 30" in html_text.lower(): raise SystemExit("Extra Life page still says on sale now through Nov 30")
    if "ended nov 30, 2026 at 1 a.m. pt" not in html_text.lower(): raise SystemExit("Extra Life page must say the sale ended Nov 30 at 1 a.m. PT")
    if EL_SETTLED not in html_text: raise SystemExit("Extra Life settled verdict missing from the page")
    if re.search(r"9\s*a\.?m\.?\s*PT", html_text, flags=re.I): raise SystemExit("Extra Life page invents a 9 AM PT start")
    if "dec 2, 2026" not in html_text.lower(): raise SystemExit("Extra Life page must cite the storefront Dec 2 ship date")
    if "shipping window:</b> not announced" in html_text.lower(): raise SystemExit("Extra Life shipping window still says not announced")
    avails = set()
    for obj in _page_ld(html_text):
        def _walk(o):
            if isinstance(o, dict):
                if o.get("@type") == "Offer" and o.get("availability"): avails.add(o["availability"])
                for v in o.values(): _walk(v)
            elif isinstance(o, list):
                for v in o: _walk(v)
        _walk(obj)
    if avails != {"https://schema.org/Discontinued"}:
        raise SystemExit("Extra Life Offers must be Discontinued after the sale ended, got " + repr(avails))
    for banned in ("Draft — pending owner OK", "Proposed", "pending owner", "awaiting owner"):
        if banned in html_text: raise SystemExit("draft label still public: " + banned)
    title = html.unescape(re.search(r"<title>(.*?)</title>", html_text).group(1))
    if len(title) > 60: raise SystemExit(f"title too long ({len(title)}): {title}")
    if "context7-site-verification" not in html_text: raise SystemExit("Context7 meta missing")
    buy_at = html_text.find("<h2>Buy or skip?</h2>")
    tcg_at = html_text.find("Check prices on TCGplayer")
    h2s = ["<h2 id=magiccon-early>MagicCon: Atlanta early window (Nov 13–15)</h2>",
           "<h2 id=sealed-vs-singles>Sealed drop vs singles (dated Nov 9)</h2>",
           "<h2 id=sale-checklist>Online sale checklist</h2>",
           "<h2 id=arena-cosmetics>MTG Arena cosmetics</h2>"]
    pos = buy_at
    for h in h2s:
        p = html_text.find(h)
        if p < pos or p > tcg_at: raise SystemExit("section out of order: " + h)
        pos = p
    if "buttondown.com" not in html_text or "As an Amazon Associate" not in html_text: raise SystemExit("disclosure or newsletter CTA missing")
    if MEASUREMENT_ID not in html_text: raise SystemExit("Google Analytics measurement ID missing")
def _assert_extra_life_hub(path):
    html_text = open(path).read()
    _assert_no_banned(html_text)
    got = dict(_assert_faq_match(html_text, "<h2>Secret Lair FAQ</h2>"))
    for q in (EL_SALE_Q, "Can I buy Rise of the Polygons at MagicCon Atlanta?"):
        if q not in got: raise SystemExit("hub missing Extra Life FAQ: " + q)
    if "on sale now through nov 30" in got[EL_SALE_Q].lower():
        raise SystemExit("hub Extra Life FAQ still says on sale now through Nov 30")
    if "ended nov 30, 2026 at 1 a.m. pt" not in got[EL_SALE_Q].lower():
        raise SystemExit("hub Extra Life FAQ must say the sale ended Nov 30 at 1 a.m. PT")
    if re.search(r"9\s*a\.?m\.?\s*PT", got[EL_SALE_Q], flags=re.I):
        raise SystemExit("hub Extra Life FAQ invents a 9 AM PT start")
    if "Proposed" in html_text: raise SystemExit("Proposed copy on the hub")
    title = html.unescape(re.search(r"<title>(.*?)</title>", html_text).group(1))
    h1 = html.unescape(re.search(r"<h1>(.*?)</h1>", html_text).group(1))
    if len(title) > 60: raise SystemExit(f"hub title too long ({len(title)}): {title}")
    el = next(x for x in data if x["slug"] == EL_SLUG)
    # After Extra Life's sale opens, the hub H1 rolls off "Next Secret Lair: …" (see sl_sale_open).
    # Keep the full short name in the H1 only while Extra Life is still the next drop.
    if h_sl and h_sl["slug"] == EL_SLUG and short_name(el) not in h1:
        raise SystemExit("hub H1 dropped the full Extra Life short name")
def _page_ld(html_text):
    return [json.loads(raw) for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html_text)]
def _walk_types(o, acc):
    if isinstance(o, dict):
        t = o.get("@type")
        if isinstance(t, str): acc.add(t)
        elif isinstance(t, list): acc.update(x for x in t if isinstance(x, str))
        for v in o.values(): _walk_types(v, acc)
    elif isinstance(o, list):
        for v in o: _walk_types(v, acc)
    return acc
def _visible_faqs(html_text, h2):
    i = html_text.find(h2)
    if i < 0: raise SystemExit("missing heading " + h2)
    rest = html_text[i + len(h2):]
    j = rest.find("<h2")
    block = rest if j < 0 else rest[:j]
    pairs = re.findall(r"<h3>(.*?)</h3><p>(.*?)</p>", block, flags=re.S)
    if not pairs: raise SystemExit("no faqs under " + h2)
    return [(html.unescape(q), a) for q, a in pairs]
def _assert_faq_match(html_text, h2):
    vis = _visible_faqs(html_text, h2)
    pages = [o for o in _page_ld(html_text) if o.get("@type") == "FAQPage"]
    if len(pages) != 1: raise SystemExit(f"{h2}: expected 1 FAQPage, found {len(pages)}")
    ld = [(q["name"], q["acceptedAnswer"]["text"]) for q in pages[0]["mainEntity"]]
    got = [(q, plain(a)) for q, a in vis]
    if got != ld:
        for i, (a, b) in enumerate(zip(got, ld)):
            if a != b: raise SystemExit(f"FAQ mismatch at {i}: visible {a!r} vs ld {b!r}")
        raise SystemExit(f"FAQ count visible {len(got)} vs ld {len(ld)}")
    return got
def _assert_no_banned(html_text):
    acc = set()
    for o in _page_ld(html_text): _walk_types(o, acc)
    bad = acc & {"Review", "AggregateRating", "Rating", "Event"}
    if bad: raise SystemExit("banned JSON-LD: " + ", ".join(sorted(bad)))
    return acc
def _assert_phasers_page(path):
    html_text = open(path).read()
    types = _assert_no_banned(html_text)
    for need in ("FAQPage", "ItemList", "Product", "WebPage", "BreadcrumbList"):
        if need not in types: raise SystemExit("Set Phasers JSON-LD missing " + need)
    got = _assert_faq_match(html_text, "<h2>FAQ</h2>")
    questions = [q for q, _ in got]
    for q in (PHASERS_TIME_Q, "Which Set Phasers drops are worth buying?",
              "What is the Transporter Boondoggle bonus card?", "Is the Star Trek Secret Lair better than Star Trek Collector Boosters?",
              "When will Set Phasers to Superdrop ship?", "Is it cheaper to buy Set Phasers singles instead of the sealed drops?",
              "Should I buy Star Trek Superdrop?"):
        if q not in questions: raise SystemExit("missing FAQ: " + q)
    which = dict(got)["Which Set Phasers drops are worth buying?"]
    _assert_published_picks(html_text, which)
    box_at = html_text.find("<h2 id=one-or-two-drops>")
    bonus_at = html_text.find("<h2 id=transporter-boondoggle>")
    box = html_text[box_at:bonus_at]
    if PHASERS_PICK_ONE not in box or PHASERS_PICK_TWO not in box: raise SystemExit("one-or-two section missing an approved pick")
    if PHASERS_SETTLED not in box: raise SystemExit("one-or-two section dropped the settled verdict")
    buy_at = html_text.find("<h2>Buy or skip?</h2>")
    tcg_at = html_text.find("Check prices on TCGplayer")
    h2s = ["<h2 id=one-or-two-drops>If you only buy one or two drops</h2>",
           "<h2 id=transporter-boondoggle>Transporter Boondoggle ($199.99 threshold)</h2>",
           "<h2 id=superdrop-vs-star-trek>Superdrop vs Star Trek Play / Collector / Commander</h2>",
           "<h2 id=sealed-vs-singles>Sealed drop vs singles build (dated Nov 7)</h2>",
           "<h2 id=sale-day-checklist>Sale-day checklist</h2>"]
    pos = html_text.find("<h2>What's inside</h2>")
    if pos < 0 or pos > buy_at: raise SystemExit("What's inside must stay before Buy or skip")
    pos = buy_at
    for h in h2s:
        p = html_text.find(h)
        if p < pos or p > tcg_at: raise SystemExit("section out of order: " + h)
        pos = p
    if "Fan-collectible and theme play, not a speculative pickup." not in html_text: raise SystemExit("base verdict paragraph missing")
    if "$0.04 under $199.99" not in html_text: raise SystemExit("five-foil shortfall missing")
    if "hits threshold" in html_text: raise SystemExit("do not claim five foil drops hit $199.99")
    if "not a new sale" not in html_text: raise SystemExit("Set Phasers page must say Dec 16 is not a new sale")
    if "Dec 17, 2026" not in html_text or "Mar 17, 2027" not in html_text: raise SystemExit("Set Phasers page is missing the official US shipping window")
    if "shipping window:</b> not announced" in html_text.lower() or "does not give a shipping window for Set Phasers" in html_text:
        raise SystemExit("Set Phasers still says shipping is not announced")
    title = html.unescape(re.search(r"<title>(.*?)</title>", html_text).group(1))
    if len(title) > 60: raise SystemExit(f"title too long ({len(title)}): {title}")
    if "context7-site-verification" not in html_text: raise SystemExit("Context7 meta missing")
    names = [o.get("name") for o in _page_ld(html_text) if o.get("@type") == "ItemList"]
    for name in ("Superdrop vs Star Trek Play / Collector / Commander", "Sealed drop vs singles build, Nov 7, 2026",
                 "Set Phasers one-or-two-drop picks"):
        if name not in names: raise SystemExit("missing ItemList: " + name)
    picks = next(o for o in _page_ld(html_text) if o.get("@type") == "ItemList" and o.get("name") == "Set Phasers one-or-two-drop picks")
    got_picks = [el["name"] for el in picks["itemListElement"]]
    want_picks = ["One drop: " + PHASERS_PICK_ONE, "Two drops: " + PHASERS_PICK_TWO]
    if got_picks != want_picks: raise SystemExit("one-or-two ItemList drifted: " + repr(got_picks))
    if "buttondown.com" not in html_text or "As an Amazon Associate" not in html_text: raise SystemExit("disclosure or newsletter CTA missing")
    if MEASUREMENT_ID not in html_text: raise SystemExit("Google Analytics measurement ID missing")
    avails = set()
    for o in _page_ld(html_text):
        if o.get("@type") == "Product":
            for off in (o.get("offers") or []):
                if isinstance(off, dict) and off.get("availability"):
                    avails.add(off["availability"])
    if avails != {"https://schema.org/PreOrder"}:
        raise SystemExit("Set Phasers Offers must be PreOrder to match the official store, got " + repr(avails))
def _assert_phasers_hub(path):
    html_text = open(path).read()
    _assert_no_banned(html_text)
    got = dict(_assert_faq_match(html_text, "<h2>Secret Lair FAQ</h2>"))
    for q in (PHASERS_TIME_Q, "Which Set Phasers drops are worth buying?", "When will Set Phasers to Superdrop ship?"):
        if q not in got: raise SystemExit("hub missing FAQ: " + q)
    if "not a new sale" not in got["When will Set Phasers to Superdrop ship?"] or "Dec 17, 2026" not in got["When will Set Phasers to Superdrop ship?"]:
        raise SystemExit("hub shipping FAQ is missing the official window")
    _assert_published_picks(html_text, got["Which Set Phasers drops are worth buying?"])
def _assert_published_picks(html_text, which):
    for banned in ("Draft — pending owner OK", "Proposed", "pending owner", "awaiting owner", "awaiting-owner"):
        if banned in which or banned in html_text: raise SystemExit("draft label still public: " + banned)
    if PHASERS_PICK_ONE not in which or PHASERS_PICK_TWO not in which: raise SystemExit("which-drops FAQ is missing an approved pick")
    if "One drop:" not in which or "Two drops:" not in which: raise SystemExit("which-drops FAQ is missing the one/two labels")
    for line in PHASERS_UNPUBLISHED:
        if line in html_text or line in which: raise SystemExit("unpublished opinion rendered: " + line)

NAU_COLLECTING = "https://magic.wizards.com/en/news/feature/collecting-nauctis-the-sunken-realm"
NAU_PRECON_CHECKED = "2026-12-13"
NAU_WIZARDS_CHECKED = "2026-12-29"
NAU_WPN = "https://wpn.wizards.com/en/products/nauctis-the-sunken-realm"
# Official Amazon.com listings, last cleanly verified 2026-12-13 (box fetches on 2026-12-20 returned
# partial/unset-location pages, so existing Amazon prices and availability are kept as is).
# Amazon names one commander per deck; each deck has two foil mythic legends that can be commander,
# so the second stays unnamed. Wizards' Commander Deck MSRP is $49.99 for every deck (Collecting Nauctis).
NAU_PRECON_DECKS = [
    {"name": "Merfolk Regiment", "asin": "B0HNRGNYK5", "commander": "Captain Hanno Corolean",
     "strategy": "Send out waves of Merfolk from Magic's history; press the attack and end the turn tapped to get additional Merfolk for free.",
     "suits": "typal Merfolk and go-wide combat",
     "amazon_price": "$59.99", "amazon_listed": "Pre-order", "amazon_above_msrp": True},
    {"name": "Terrors of the Abyss", "asin": "B0HNRT8VVZ", "commander": "The Noble Serpent",
     "strategy": "Control colossal sea monsters; mill and discard them to the graveyard, then bring them back.",
     "suits": "sea monsters, mill, discard, and reanimation",
     "amazon_price": "$49.99", "amazon_listed": "Pre-order"},
    {"name": "Blood in the Water", "asin": "B0HNRWLLSX", "commander": "Shredmouth",
     "strategy": "Create Blood tokens by attacking with Sharks, then spend those tokens on discard combos.",
     "suits": "Shark typal and Blood-token discard combos",
     "amazon_price": "$49.99", "amazon_listed": "Pre-order"},
    {"name": "Seal the Deal", "asin": "B0HNR4L1NY", "commander": "Gallorte",
     "strategy": "A mercantile, political deck: offer opponents pain for prizes, form alliances, then betray them.",
     "suits": "table deals, politics, and group interaction",
     "amazon_price": "$49.99", "amazon_listed": "Pre-order"},
]
NAU_PRECON_BUNDLE_ASIN = "B0HNV3M7YV"  # 4-deck regular bundle; currently unavailable, no price on 2026-12-04
NAU_PRECON_PREMIUM_ASIN = "B0HNTSD5DQ"  # Premium Edition 4-deck bundle, $319.96 pre-order on 2026-12-04

def singles_value_html(r):
    """Owner-approved 'singles value vs box' line on Commander precon /p/ pages. Real prices only; no estimates."""
    if r.get("type") != "Commander Precon" or r.get("placeholder"):
        return ""
    sv = r.get("singles_value")
    default = ("Decklists aren't public yet, so we can't compare singles value to the box price. "
               "We'll add a sourced comparison once the lists and street prices are out.")
    if isinstance(sv, dict):
        body = E(sv["text"])
        src, label, checked = sv.get("source"), sv.get("source_label"), sv.get("checked")
        if src:
            body += f' Source: <a href="{E(src)}" rel=nofollow>{E(label or urllib.parse.urlsplit(src).netloc)}</a>.'
        if checked:
            body += f" Last checked {nice_iso(checked)}."
        return f"<p><b>Singles value vs box:</b> {body}</p>"
    return f"<p><b>Singles value vs box:</b> {E(sv or default)}</p>"

def nauctis_amazon_price_label(d):
    """Amazon listing price text; never overwrite Wizards' $49.99 Commander Deck MSRP."""
    if d.get("amazon_above_msrp"):
        return f"{d['amazon_price']} (Amazon's current preorder price, above the $49.99 MSRP)"
    return f"{d['amazon_price']} (Amazon's current preorder price)"

def nauctis_precons_deepen():
    """Expand /p/nauctis-commander.html into the Rank 1 precons guide. Facts from Wizards or official Amazon listings only."""
    wiz = f'<a href="{E(NAU_COLLECTING)}">Wizards of the Coast</a>'
    chk = nice_iso(NAU_PRECON_CHECKED)
    wchk = nice_iso(NAU_WIZARDS_CHECKED)
    intro = (
        f'<p><b>Quick answer (checked {wchk}): what are the Nauctis precons?</b> Nauctis: The Sunken Realm has four Commander precons: '
        "Merfolk Regiment, Terrors of the Abyss, Blood in the Water, and Seal the Deal. Each is $49.99 MSRP, "
        "or $79.99 for the all-foil Premium Edition, and they release Feb 5, 2027 (prerelease Jan 29 – Feb 4). "
        "Preorders are open now; our verdict stays <b>Wait for lists</b> until the decklists are out. "
        f"<small>(Source: {wiz}. Last checked: {wchk}.)</small></p>"
        f'<p><b>Decklists:</b> not out yet (checked {wchk}). See <a href="#nauctis-decklists">decklist &amp; preview-season status</a> below.</p>'
        f'<p><b>Nauctis prerelease:</b> Jan 29 – Feb 4, 2027 at WPN local game stores (<a href="{NAU_WPN}">WPN</a> lists Early Access on Jan 29, 2027; checked {wchk}). '
        "The precons themselves release Feb 5, 2027.</p>"
        f'<p><b>Release date:</b> Nauctis: The Sunken Realm releases Feb 5, 2027 (Wizards, checked {wchk}). <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Full Nauctis set release guide &rarr;</a></p>'
        "<p>Nauctis (sometimes typed Nauticus, Nauctus, Nautis, Nautica or Nauxtis) is the Feb 2027 Magic set these four precons belong to.</p>"
        f"<p>You can preorder at local game stores, TCGplayer, and Amazon. On {chk}, Amazon.com listed "
        "Merfolk Regiment at $59.99 (above the $49.99 MSRP) and the other three regular decks at $49.99, "
        "all as preorders sold and shipped by Amazon.com. The four-deck regular bundle was currently unavailable, "
        "with no price. The Premium Edition four-deck bundle was a $319.96 preorder, sold and shipped by Amazon.com. "
        f"<small>(Amazon, {chk}. MSRPs per {wiz}, checked {wchk}.)</small></p>"
    )
    decklists = (
        '<h2 id="nauctis-decklists">Nauctis precon decklists &amp; preview season (status)</h2>'
        f"<p><b>Are Nauctis precon decklists out?</b> Not yet. As of {wchk}, Wizards' news hub, announcements and {wiz}'s collecting article show no Nauctis Commander decklist article and no preview-season date. "
        "Full 100-card decklists, deck colors and the second commander in each deck are still TBA.</p>"
        "<p><b>What is confirmed so far:</b> the four deck names (Merfolk Regiment, Terrors of the Abyss, Blood in the Water, Seal the Deal), "
        "the $49.99 / $79.99 Premium Edition MSRPs, and each deck's contents: a traditional foil new-to-Magic face commander, a traditional foil new-to-Magic featured commander, "
        f"and 98 non-foil cards including 10 new-to-Magic cards ({wiz}, checked {wchk}). Official Amazon listings name one commander per deck: "
        + ", ".join(f"{E(d['commander'])} ({E(d['name'])})" for d in NAU_PRECON_DECKS)
        + f" (Amazon, {chk}).</p>"
        "<p>We'll add the full lists, plus a sourced singles-value-vs-box comparison, when Wizards posts them.</p>"
    )
    amz_rows = []
    for d in NAU_PRECON_DECKS:
        price = d["amazon_price"]
        if d.get("amazon_above_msrp"):
            price = f"{d['amazon_price']} (above $49.99 MSRP)"
        amz_rows.append(
            "<tr>"
            f"<td>{amz_a(d['asin'], d['name'])}</td>"
            f"<td>{E(d['amazon_listed'])}</td>"
            f"<td>{E(price)}</td>"
            f"<td>Amazon, {chk}</td>"
            "</tr>"
        )
    amz_rows.append(
        "<tr>"
        f"<td>{amz_a(NAU_PRECON_BUNDLE_ASIN, '4-deck regular bundle')}</td>"
        "<td>Currently unavailable</td>"
        "<td>No price</td>"
        f"<td>Amazon, {chk}</td>"
        "</tr>"
    )
    amz_rows.append(
        "<tr>"
        f"<td>{amz_a(NAU_PRECON_PREMIUM_ASIN, 'Premium Edition 4-deck bundle')}</td>"
        "<td>Pre-order</td>"
        "<td>$319.96</td>"
        f"<td>Amazon, {chk}</td>"
        "</tr>"
    )
    amazon_table = (
        "<h2 id=\"nauctis-precons-on-amazon\">Nauctis precons on Amazon (MSRP vs preorder price)</h2>"
        f"<p>Wizards' official MSRP is <b>$49.99</b> per regular Commander deck and <b>$79.99</b> per all-foil Premium Edition deck ({wiz}, checked {wchk}). "
        f"Compare MSRP against Amazon.com's preorder listing prices below (last checked {chk}):</p>"
        "<table><tr><th>Deck</th><th>Amazon listed?</th><th>Price shown</th><th>Checked</th></tr>"
        + "".join(amz_rows)
        + "</table>"
        f"<p><small>These are Amazon.com listing prices and availability as of {chk}, sold and shipped by Amazon.com "
        "unless noted. They are not MSRPs. Wizards' Commander Deck MSRP is $49.99 ($79.99 Premium Edition). "
        "The four-deck regular bundle is currently unavailable, with no price. Street prices can change.</small></p>"
    )
    rows = []
    for d in NAU_PRECON_DECKS:
        rows.append(
            "<tr>"
            f"<td>{amz_a(d['asin'], d['name'])}</td>"
            "<td>TBA</td>"
            f"<td>{E(d['commander'])}</td>"
            f"<td>{E(d['strategy'])}</td>"
            f"<td>Official Amazon listing, {chk}</td>"
            "</tr>"
        )
    glance = (
        "<h2>All 4 Nauctis precons at a glance</h2>"
        "<table><tr><th>Deck</th><th>Colors</th><th>Named commander</th><th>Strategy</th><th>Source, last checked</th></tr>"
        + "".join(rows)
        + "</table>"
        "<p><small>Each deck has two Traditional Foil mythic legendary creatures that can be your commander "
        f"(per the official Amazon listings, {chk}). Those listings name only one commander per deck; "
        "the second commander, and each deck's colors, are not published yet (TBA). "
        f"Deck names, MSRPs and the face/featured-commander package are also in {wiz}'s collecting article.</small></p>"
    )
    sections = []
    for d in NAU_PRECON_DECKS:
        sections.append(
            f"<h3 id={d['name'].lower().replace(' ', '-')}>{E(d['name'])}</h3>"
            f"<p><b>Verdict for {E(d['name'])}:</b> Wait for lists. The full decklist isn't out yet, so there is no buy call for this deck (same as the page verdict).</p>"
            f"<p>The official Amazon listing names <b>{E(d['commander'])}</b> and describes the deck as follows: "
            f"{E(d['strategy'])} That suits players who like {E(d['suits'])}. "
            "Amazon also says the deck includes 12 cards new to Magic, two Traditional Foil mythic legends that can be commander "
            "(regular frame), 98 nonfoil cards, 10 double-sided tokens, a deck box, a strategy guide and a reference card, "
            f"and that all cards in this regular deck are regular frame. {amz_a(d['asin'], 'Pre-order ' + d['name'] + ' on Amazon')} "
            f"({nauctis_amazon_price_label(d)}, sold and shipped by Amazon.com, releases Feb 5, 2027; Amazon, {chk}).</p>"
        )
    which = (
        "<h2>Which Nauctis precon should you buy?</h2>"
        "<p>There is no best-deck call yet, and this is not a buy verdict. Full decklists still aren't out, so the page stays "
        "<b>Wait for lists</b>. If you want to preorder anyway based only on the official Amazon blurbs:</p><ul>"
        + "".join(
            f"<li><b>If you like {E(d['suits'])},</b> pick <a href=\"#{d['name'].lower().replace(' ', '-')}\">{E(d['name'])}</a> ({E(d['commander'])}).</li>"
            for d in NAU_PRECON_DECKS
        )
        + "</ul><p>We'll replace this with a real pick once the lists are public.</p>"
    )
    vs = (
        "<h2>Regular vs Premium Edition ($49.99 vs $79.99)</h2>"
        "<p>Both editions are the same 100-card list. The Premium Edition is all foil, with borderless foil commanders. "
        f"Contents per {wiz}:</p>"
        "<table><tr><th></th><th>Commander Deck ($49.99)</th><th>Premium Edition ($79.99)</th></tr>"
        "<tr><td>Commanders</td><td>1 traditional foil new-to-Magic face commander and 1 traditional foil new-to-Magic featured commander</td>"
        "<td>The same two commanders, traditional foil borderless</td></tr>"
        "<tr><td>Other cards</td><td>98 non-foil cards, including 10 new-to-Magic cards</td>"
        "<td>98 traditional foil cards, including 10 new-to-Magic cards</td></tr>"
        "<tr><td>Tokens and extras</td><td>10 non-foil double-sided tokens, 1 reference card, 1 deck box</td>"
        "<td>10 double-sided tokens (foil on one side), 1 reference card, 1 deck box</td></tr>"
        "</table>"
        f"<p><small>Per {wiz}. Amazon's regular-deck listings also include a strategy guide (or strategy insert) in the box. "
        f"The $49.99 and $79.99 figures in this table are Wizards MSRPs, not Amazon listing prices.</small></p>"
    )
    where = (
        "<h2>Where to preorder (Amazon, TCGplayer, LGS)</h2>"
        f"<p>Wizards listed preorders on Nov 13, 2026, at local game stores, TCGplayer, Amazon and elsewhere Magic is sold. "
        f"See the Amazon status table above for the {chk} listing prices. "
        "Merfolk Regiment was $59.99 (above the $49.99 MSRP); the other three regular decks were $49.99; "
        "the four-deck regular bundle was currently unavailable, with no price; "
        f"and the Premium Edition four-deck bundle was $319.96, all sold and shipped by Amazon.com "
        f"(Amazon, {chk}; regular-deck preorders are a final sale, no returns).</p><ul>"
        + "".join(
            f"<li>{amz_a(d['asin'], d['name'] + ' — ' + d['amazon_price'] + ' on Amazon')}</li>"
            for d in NAU_PRECON_DECKS
        )
        + f"<li>{amz_a(NAU_PRECON_BUNDLE_ASIN, '4-deck regular bundle — currently unavailable, no price')}</li>"
        + f"<li>{amz_a(NAU_PRECON_PREMIUM_ASIN, 'Premium Edition Commander Deck Bundle — $319.96 on Amazon')}</li>"
        + "</ul>"
        f'<p><a href="{tcg("Nauctis Commander Deck")}" rel="sponsored nofollow">Check prices on TCGplayer</a>, or ask your local game store. '
        "Street prices can differ from MSRP; these Amazon figures are the listing prices we saw, not a guarantee.</p>"
    )
    extra_faqs = [
        ("What are the 4 Nauctis precons?",
         "Nauctis: The Sunken Realm has four Commander precons: Merfolk Regiment, Terrors of the Abyss, Blood in the Water, and Seal the Deal. They release Feb 5, 2027."),
        ("When is the Nauctis prerelease?",
         f"Nauctis prerelease events at WPN local game stores run Jan 29 – Feb 4, 2027, the week before the Feb 5, 2027 release. WPN lists Early Access on Jan 29, 2027 (WPN, checked {wchk}). The Commander decks release Feb 5, 2027."),
        ("Who are the Nauctis commanders?",
         f"Each deck has two foil mythic legends that can be your commander. Official Amazon listings (checked {chk}) name one per deck: Captain Hanno Corolean (Merfolk Regiment), The Noble Serpent (Terrors of the Abyss), Shredmouth (Blood in the Water), and Gallorte (Seal the Deal). The second commander in each deck has not been named on those listings or on Wizards' collecting page (checked {wchk})."),
        ("Which Nauctis Commander deck is best?",
         "Too early to say. Full decklists aren't out, so there is no best-deck or buy call. The page verdict stays Wait for lists. If you like typal Merfolk, look at Merfolk Regiment; sea monsters, mill and reanimation, Terrors of the Abyss; Sharks and Blood-token discard, Blood in the Water; political table deals, Seal the Deal."),
        ("How much are Nauctis precons (MSRP vs Amazon price)?",
         f"Each regular Commander deck is $49.99 MSRP, or $79.99 for the all-foil Premium Edition (Wizards, checked {wchk}). On {chk}, Amazon.com listed Merfolk Regiment at $59.99 (above MSRP) and the other three regular decks at $49.99. The four-deck regular bundle was currently unavailable, with no price. The Premium Edition four-deck bundle was $319.96 (Amazon, {chk})."),
        ("Are Nauctis precon decklists out yet?",
         f"Not yet. As of {wchk}, Wizards has not posted Nauctis Commander decklists or a preview-season date. Confirmed so far: the four deck names, the $49.99 / $79.99 Premium Edition MSRPs, each deck's contents, and one named commander per deck on the official Amazon listings. Full lists, colors and the second commanders are TBA."),
        ("When can I get Nauctis Commander decks — prerelease or Feb 5?",
         f"The Commander decks release Feb 5, 2027. Nauctis prerelease events run Jan 29 – Feb 4, 2027 at WPN local game stores (WPN, checked {wchk}), but prerelease is for the set's Prerelease Packs. Plan on Feb 5 for the precons, including preorders."),
        ("Which Nauctis deck is the merfolk precon?",
         f"Merfolk Regiment. Its official Amazon listing names Captain Hanno Corolean as a commander and describes a typal Merfolk deck (Amazon, {chk}). It is $49.99 MSRP, or $79.99 for the Premium Edition (Wizards, checked {wchk})."),
        ("Can I preorder Nauctis precons on Amazon?",
         f"Yes. As of {chk}, Amazon.com listed official preorders, sold and shipped by Amazon.com, for Merfolk Regiment at $59.99 (above the $49.99 MSRP) and for Terrors of the Abyss, Blood in the Water, and Seal the Deal at $49.99 each, for the Feb 5, 2027 release. The four-deck regular bundle was currently unavailable, with no price. A Premium Edition four-deck bundle was listed at $319.96 (Amazon, {chk}). Wizards also listed preorders at local game stores and TCGplayer on Nov 13, 2026."),
        ("Is there a Nauctis Commander deck bundle?",
         f"The four-deck regular bundle on Amazon is currently unavailable, with no price (Amazon, {chk}). A Premium Edition four-deck bundle is a $319.96 preorder, sold and shipped by Amazon.com (Amazon, {chk}). You can also preorder each deck on its own."),
        ("When will Nauctis precon decklists be revealed?",
         f"Not announced yet (Wizards news checked {wchk}). Wizards has not posted a decklist or preview-season date, so the second commanders, colors and full lists are still TBA. We'll update this page when official lists are out."),
        ("Is it Nauctis or Nauticus?",
         "The official name is Nauctis (Nauctis: The Sunken Realm). It is sometimes searched as Nauticus, Nauctus, Nautis, Nautica or Nauxtis."),
    ]
    return intro, decklists + amazon_table + glance + "".join(sections) + which + vs + where, extra_faqs

# ---- Zeta Set re-release and Spider-Mania expansions (draft, Nov 24, 2026; Zeta sale-eve refresh Dec 6, 2026).
# Official facts only from Wizards / Secret Lair sources. Spider-Mania leak details
# are labeled as leaks and name their press sources. No new Buy/Skip verdicts.
ZETA_ANN = "https://magic.wizards.com/en/news/announcements/chaos-vault-the-zeta-set-puts-the-playtest-in-your-hands"
ZETA_UPDATE = "https://magic.wizards.com/en/news/announcements/an-update-on-the-zeta-set-sale"
ZETA_PAUPER = "https://magic.wizards.com/en/news/announcements/on-the-zeta-set-in-pauper"
SPM_WIKI = "https://mtg.wiki/page/Template:Upcoming_events"
SPM_POLYGON = "https://www.polygon.com/magic-mtg-spider-man-commander-deck-christmas/"
SPM_GAMER = "https://www.thegamer.com/magic-the-gathering-spider-man-commander-deck-leak/"
ZETA_CHECKED = "Dec 10, 2026"
ZETA_STORE_PAGE = "https://secretlair.wizards.com/us/product/1256600/secret-lair-x-mschf-the-zeta-set-24-hour-order-window"  # real-browser check Dec 10, 2026 ~1:00 PM CT: "NO LONGER AVAILABLE", no sold-out badge; "All orders placed between Wed Dec 9, 2026 9:00 AM PT and Thu Dec 10, 2026 8:59 AM PT will be fulfilled"; ships est. Aug 2027 N. America, Sep 2027 EU/UK
ZETA_SHIP_UPDATED = "Dec 9, 2026"  # Wizards shipping-status page "Last updated December 9, 2026" (fetched Dec 10, 2026): Zeta 24-Hour Order Window Dec 9 – Dec 10, 2026; US release est. Aug 2027, US ship est. Aug – Nov 2027; EU/UK release est. Sep 2027, ship est. Sep – Dec 2027; Pre-Production
ZETA_THEGAMER = "https://www.thegamer.com/mtg-zeta-set-card-prices-rising/"
ZETA_CARDBOARD = "https://www.thecardboardchronicles.com/post/revisiting-the-zeta-set-relaunch"
ZETA_XPOST = "https://x.com/MTGSecretLair/status/2130714598919573806"  # @MTGSecretLair, Dec 9, 2026 17:22 UTC (11:22 AM CT): "available now"
SPM_CHECKED = "Dec 26, 2026"

def zeta_expand(r):
    ann, upd, pau = phasers_link(ZETA_ANN, "Sep 1, 2026 announcement"), phasers_link(ZETA_UPDATE, "Oct 1, 2026 update"), phasers_link(ZETA_PAUPER, "On The Zeta Set in Pauper")
    store = phasers_link(SL_STORE, "MagicSecretLair.com")
    xpost = phasers_link(ZETA_XPOST, "@MTGSecretLair post (Dec 9, 11:22 AM CT)")
    tg, cc = phasers_link(ZETA_THEGAMER, "TheGamer (Nov 25, 2026)"), phasers_link(ZETA_CARDBOARD, "The Cardboard Chronicles")
    hub = f'<a href="{BASE}/secret-lair.html#ship-dates">Secret Lair ship-date table</a>'
    shp = phasers_link(PHASERS_SHIP, f"Secret Lair shipping-status page (updated {ZETA_SHIP_UPDATED})")
    ct = chicago_today()
    sale_day, after = ct == datetime.date(2026, 12, 9), ct > datetime.date(2026, 12, 9)
    ended = ct >= datetime.date(2026, 12, 10)  # window confirmed closed on the store page Dec 10, 2026 (8:59 AM PT / 10:59 AM CT)
    sp = phasers_link(ZETA_STORE_PAGE, "Secret Lair product page")
    closed = ct > datetime.date(2026, 12, 10)  # 24 hours from a Dec 9 open has ended by Dec 11 in any US zone
    if closed:
        status = f"<p><b>Status (Dec 9, 2026 sale):</b> The 24-hour order window opened on Wed Dec 9, 2026 and has closed. Wizards announced it as “available now” in an {xpost}. Wizards' {shp} lists the sale window as Dec 9 – Dec 10, 2026 and the order status as Pre-Production.</p>"
    elif after:
        status = f"<p><b>Status (checked {ZETA_CHECKED}): the sale has ended.</b> The 24-hour order window ran from 9:00 AM PT Wed Dec 9, 2026 to 8:59 AM PT Thu Dec 10 (10:59 AM CT). Wizards announced it as “available now” in an {xpost}. The {sp} now reads “No longer available”; it does not say sold out, and Wizards says every order placed in the window will be fulfilled. Wizards' {shp} lists the order status as Pre-Production.</p>"
    elif sale_day:
        status = f"<p><b>On sale now — Wed Dec 9, 2026, 24-hour window.</b> Wizards' {xpost} says the Chaos Vault is open for a 24-hour limited order window and every order placed during that time will be fulfilled. Wizards hasn't posted an exact start or end time; 24 hours from that post is about 11:22 AM CT on Thu Dec 10.</p>"
    else:
        status = ""
    when = ("ran for one 24-hour window starting Wednesday, Dec 9, 2026" if after else "is on sale now, Wednesday, Dec 9, 2026, for one 24-hour window")
    lead = status + (
        f"<p><b>Quick answer (checked {ZETA_CHECKED}):</b> The Zeta Set re-release {when} "
        f"at {store}, at $19.92 per 7-card pack. It is print-to-demand: every order placed in the window is filled, so it " + ("didn't sell out; the window closed." if ended else "can't sell out.") + " "
        f"It is a second sale of the same Secret Lair x MSCHF product, not a new set. "
        f"Wizards' {shp} estimates US orders will ship August – November 2027 (US store release estimated August 2027; EU/UK shipping September – December 2027), with status Pre-Production. It is not a Christmas 2026 gift.</p>")
    missed = (
        f"<h2>Missed the Zeta Set re-release? What now</h2>"
        f"<p>The Dec 9 window was the only re-release Wizards has announced. As of {ZETA_CHECKED}, Wizards hasn't announced another Zeta Set sale ({ann}, {upd}). "
        f"If you missed it, the only route is singles or sealed packs from other players: check current aftermarket prices on <a href=\"{tcg('The Zeta Set')}\" rel=\"sponsored nofollow\">TCGplayer</a> (affiliate link). There is no rush: Wizards estimates US orders from this window ship August – November 2027, "
        "so resale supply from this run won't exist for months, and our call stays the same: no need to pay scalper prices.</p>") if after else ""
    mid = missed + (
        f"<h2>What time does the Zeta Set sale start and end, and is there a limit?</h2>"
        "<table><tr><th>Detail</th><th>Status</th><th>Source</th></tr>"
        f"<tr><td>Sale date</td><td>Wednesday, Dec 9, 2026, one 24-hour window</td><td>Wizards, {upd}</td></tr>"
        f"<tr><td>Window open</td><td>{"9:00 AM PT (11:00 AM CT) Wed Dec 9, 2026" if ended else "Open by 11:22 AM CT, Dec 9 (“available now”); exact start time not posted by Wizards (checked " + ZETA_CHECKED + ")"}</td><td>{sp if ended else xpost}</td></tr>"
        f"<tr><td>Window end</td><td>{"Closed 8:59 AM PT (10:59 AM CT) Thu Dec 10, 2026; the page reads “No longer available” (checked " + ZETA_CHECKED + ")" if ended else "Dec 10, 2026 (sale window Dec 9 – Dec 10); exact end time not posted by Wizards (checked " + ZETA_CHECKED + "); about 11:22 AM CT Thu Dec 10 if counted from the post"}</td><td>{sp if ended else shp + "; " + xpost}</td></tr>"
        f"<tr><td>Purchase limit</td><td>{"None shown on the closed product page (checked " + ZETA_CHECKED + ")" if ended else "Not posted by Wizards (checked " + ZETA_CHECKED + ")"}</td><td>{sp if ended else "Not in Wizards' articles or the Dec 9 post"}</td></tr>"
        f"<tr><td>Price</td><td>$19.92 per 7-card pack</td><td>Wizards, {ann}</td></tr>"
        "</table>"
        + (f"<p>Before the sale, some outlets reported a 9 AM PT start and a 12-pack limit per account ({tg}, {cc}). The window has closed and the product page shows no limit.</p>" if ended else "".join([
            f"<p>Before the sale, some outlets reported a 9 AM PT start and a 12-pack limit per account ({tg}, {cc}). Wizards' Dec 9 post doesn't state either, ",
            "so check the limit on the product page itself.</p>",
            "<h2>How to order</h2>",
            "<ol>",
            f"<li>Sign in to your Wizards account at {store} with your shipping address and payment saved.</li>",
            "<li>Open the Zeta Set product page while the 24-hour window is open. Every order in the window is filled, so there is no first-minute race.</li>",
            "<li>Check the per-account limit shown on the product page, then finish checkout. Adding packs to your cart doesn't reserve them.</li>",
            "<li>Keep the order confirmation email. If you complete an order and no confirmation arrives, contact Secret Lair customer support.</li>",
            "</ol>"
        ])) +
        f"<h2>When will my Zeta order ship?</h2>"
        f"<p>Wizards added the Dec 9 – Dec 10 order window to its {shp}. Its estimates, checked {ZETA_CHECKED}:</p>"
        "<table><tr><th>Store</th><th>Release date (est.)</th><th>Expected shipping (est.)</th><th>Order status</th></tr>"
        "<tr><td>US</td><td>August 2027</td><td>August 2027 – November 2027</td><td>Pre-Production</td></tr>"
        "<tr><td>EU/UK</td><td>September 2027</td><td>September 2027 – December 2027</td><td>Pre-Production</td></tr>"
        "</table>"
        f"<p>Pre-Production means the manufacturer is preparing for production; the cards are not being printed yet. Wizards marks these dates as subject to change. "
        f"This narrows its earlier “second half of 2027” estimate ({upd}). It is not a Christmas 2026 gift. Wizards' US ship windows for every current drop are in our {hub}.</p>")
    deepen = (
        f"<h2>Is the Zeta Set legal, and what about Pauper?</h2>"
        f"<p>These are reprints with playtest-inspired treatments. The {ann} notes that common cards from this release "
        f"will affect Pauper legality. In the {pau} article (Sep 4, 2026), Gavin Verhey wrote for the Pauper Format Panel "
        "that the twelve cards printed at common for the first time in this set are legal in tabletop Pauper as of Sep 7, 2026 "
        "(Magic Online followed on Sep 23, 2026). Narcomoeba and Price of Progress were banned from Pauper when that took effect.</p>"
        f"<h2>Calendar</h2>"
        f"<p>The re-release is on our calendar as an all-day event on Dec 9, 2026. "
        f"{ics_link('calendar.ics')} for every release, or {ics_link('secret-lair.ics')} for Secret Lair dates only.</p>")
    faqs = [
        ("When is the Zeta Set coming out?",
         f"The re-release sale was one 24-hour window at {store}, listed by Wizards as Dec 9 – Dec 10, 2026. US orders are estimated to ship August – November 2027. Sources: {shp} and {xpost}."),
        ("How much is the Zeta Set?",
         f"$19.92 per 7-card pack at {store}, per Wizards' {ann}."),
        ("What time does the Zeta Set sale start and end?",
         f"It ran from 9:00 AM PT Wed Dec 9, 2026 to 8:59 AM PT Thu Dec 10 (10:59 AM CT), per the {sp} (checked {ZETA_CHECKED}). It has ended. Outlets had reported the 9 AM PT start ({tg}, {cc})."),
        ("Is there a purchase limit on the Zeta Set re-release?",
         f"The {sp} shows no purchase limit (checked {ZETA_CHECKED}), and the window has ended. {tg} had reported 12 packs per account, the same as the September sale; Wizards did not confirm it."),
        ("Will every Zeta order be filled?",
         f"Yes. Wizards says every order placed during the 24-hour window will be fulfilled, so it didn't sell out; the window just closed. Sources: {upd} and {xpost}."),
        ("Is the Zeta Set a reprint or a rerun?",
         f"It is a rerun: a second sale of the same Secret Lair x MSCHF: The Zeta Set product at $19.92, printed to demand for every order in the Dec 9 window. Sources: {ann} and {upd}."),
        ("When will Zeta Set orders ship?",
         f"Wizards estimates US orders will ship August – November 2027 (US store release estimated August 2027), and EU/UK orders September – December 2027. Status: Pre-Production. Source: {shp}. See our {hub} for other drops."),
        ("What does Pre-Production mean for my Zeta order?",
         f"Wizards defines Pre-Production as the manufacturer preparing for production, so the cards are not being printed yet. Wizards' later stages, in its own order, are In Production, Preparing for Fulfillment, Shipping and Shipping Completed. Source: {shp}."),
        ("Will Zeta Set orders arrive by Christmas?",
         f"No. Wizards estimates US orders will ship August – November 2027, so this is not a Christmas 2026 gift. Source: {shp}."),
        ("Will the Zeta Set be re-released again?",
         f"Wizards hasn't announced another Zeta Set sale after Dec 9, 2026 (checked {ZETA_CHECKED}). Sources: {ann} and {upd}."),
        (f"Should I buy {short_name(r)}?", E(r["note"])),
        ("What's in the Zeta Set?",
         "Each copy is one Zeta Booster with 7 randomized cards: 3 commons, 2 uncommons, 1 wildcard of any rarity, and 1 rare or mythic rare. There are 121 different cards in the set. Most use a black-and-white photocopy treatment; 10% are photocopy negative and 5% have the color banding treatment. Source: Wizards' Sep 1, 2026 announcement."),
    ]
    return lead, mid, deepen, faqs

CORN_SLUG = "secret-lair-corn-maze-superdrop"
CORN_SHIP_UPDATED = "Dec 16, 2026"  # Wizards shipping-status page "Last updated December 16, 2026" (fetch Dec 17, 2026): US status now Shipping, EU/UK Preparing for Fulfillment. Earlier: "Last updated December 9, 2026" (API fetch Dec 14, 2026): Corn Maze Superdrop, sale Oct 12, 2026 - while supplies last; US store release Dec 14, 2026, US ship Dec 15, 2026 - Mar 15, 2027; EU/UK release Jan 18, 2027, ship Jan 19 - Apr 19, 2027; US and EU/UK status Preparing for Fulfillment; Labyrinth x3, Meignaud, KPop, Zombies, Treefolk, See Machine all listed
CORN_CHECKED = "Dec 17, 2026"

def corn_maze_expand(r, base_faq):
    shp = phasers_link(PHASERS_SHIP, f"Secret Lair shipping-status page (updated {CORN_SHIP_UPDATED})")
    hub = f'<a href="{BASE}/secret-lair.html#ship-dates">Secret Lair ship-date table</a>'
    xmas = f'<a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html#christmas-2026">Will it arrive by Christmas? table</a>'
    opened = chicago_today() >= datetime.date(2026, 12, 15)
    win = ("Wizards' US ship window opened Dec 15, 2026 and runs to Mar 15, 2027" if opened else "Wizards expects US orders to start shipping Dec 15, 2026, with the window running to Mar 15, 2027")
    lead = (f"<p><b>Quick answer (checked {CORN_CHECKED}):</b> The Jim Henson's Labyrinth Secret Lair drops (Fear Me, Love Me; Should You Need Us; Through the Labyrinth) are part of the Corn Maze Superdrop. "
            f"{win} (US store release Dec 14, 2026). EU/UK orders are expected to ship Jan 19 – Apr 19, 2027. "
            f"Wizards' {shp} lists the US order status as Shipping and the EU/UK status as Preparing for Fulfillment. A window is when orders are expected to ship, not a delivery date.</p>")
    mid = ("<h2>When will my Labyrinth Secret Lair ship?</h2>"
           f"<p>Wizards' estimates for the whole Corn Maze Superdrop (all three Labyrinth drops, Artist Series: Véronique Meignaud, KPop Demon Hunters, Marvel Zombies, Peace, Love, &amp; Treefolk and Manufactured Grounds), from its {shp}, last checked {CORN_CHECKED}:</p>"
           "<table><tr><th>Store</th><th>Store release</th><th>Expected shipping</th><th>Order status</th><th>Arrives by Dec 25?</th></tr>"
           "<tr><td>US</td><td>Dec 14, 2026</td><td>Dec 15, 2026 – Mar 15, 2027</td><td>Shipping</td><td>Possible, not guaranteed: US orders are shipping, but the window runs to Mar 15, 2027</td></tr>"
           "<tr><td>EU/UK</td><td>Jan 18, 2027</td><td>Jan 19, 2027 – Apr 19, 2027</td><td>Preparing for Fulfillment</td><td>No</td></tr>"
           "</table>"
           "<p>Shipping means orders are going out to customers. Preparing for Fulfillment means production is complete and the cards are being freighted to the fulfillment provider and prepped for shipping. Watch for your shipping email; Secret Lair windows run about three months, so some orders go out near the end.</p>"
           "<h2>Will the Labyrinth Secret Lair arrive by Christmas?</h2>"
           f"<p>Don't count on it. Wizards lists US orders as Shipping, but the US window runs to Mar 15, 2027, so an order can still ship well after Dec 25. See the {hub} for every recent drop, or the {xmas} for gifts that can still arrive in time.</p>")
    faqs = [
        ("When does the Labyrinth Secret Lair ship?",
         f"The three Jim Henson's Labyrinth drops ship with the Corn Maze Superdrop. Wizards expects US orders to ship Dec 15, 2026 – Mar 15, 2027 and EU/UK orders Jan 19 – Apr 19, 2027, with US status Shipping and EU/UK status Preparing for Fulfillment (checked {CORN_CHECKED}). Source: {shp}."),
        ("Will the Corn Maze Superdrop arrive by Christmas?",
         f"Possible but not guaranteed in the US, and no in the EU/UK. Wizards lists US orders as Shipping, but the US window runs Dec 15, 2026 – Mar 15, 2027; EU/UK shipping starts Jan 19, 2027. Source: {shp}. More gift timing in our {hub}."),
        ("Why hasn't my Secret Lair shipped yet?",
         f"If your drop shows Preparing for Fulfillment, production is done and stock is being moved to the warehouse and prepped for shipping; orders haven't started going out. For the Corn Maze Superdrop, Wizards' US ship window is Dec 15, 2026 – Mar 15, 2027, so an order can ship any time in that range. Source: {shp}."),
        ("What is the Corn Maze Superdrop?",
         "Wizards' Oct 12, 2026 Secret Lair superdrop of eight Halloween-season drops at $29.99 non-foil / $39.99 foil each, including the three Jim Henson's Labyrinth drops. It came with a free foil Maze of Ith promo per $199 spent, while supplies lasted."),
    ]
    shown = faqs + [(q, E(a)) for q, a in base_faq if not q.startswith("When did")]
    return lead, mid, shown

def spider_mania_expand(r):
    poly, gamer, wiki = phasers_link(SPM_POLYGON, "Polygon (Sep 25, 2026)"), phasers_link(SPM_GAMER, "TheGamer (Sep 28, 2026)"), phasers_link(SPM_WIKI, "mtg.wiki")
    darkhold = next((x for x in data if x["slug"] == "marvel-darkhold-destiny-commander"), None)
    nauctis = next((x for x in data if x["slug"] == "nauctis-commander"), None)
    kit = next((x for x in data if x["slug"] == "countdown-kit-marvels-history-of-heroes"), None)
    darkhold_link = plink(darkhold, "Marvel: Darkhold Destiny Commander Decks") if darkhold else "Marvel: Darkhold Destiny Commander Decks"
    nauctis_link = plink(nauctis, "Nauctis Commander Decks") if nauctis else "Nauctis Commander Decks"
    sched_link = f'<a href="{BASE}/guides/mtg-2027-release-schedule.html">2027 MTG Release Schedule</a>'
    lead = (
        f"<p><b>Quick answer — When does the Spider-Man Commander deck come out? (checked {SPM_CHECKED}):</b> Wizards of the Coast has still not announced a Spider-Man Commander deck (the rumored Spider-Mania / Spidermania precon) or a release date. "
        f"Both Christmas and the leaked Dec 4, 2026 date have passed with no official announcement, no release, and no legitimate preorders. "
        f"{wiki}'s upcoming-events list no longer includes it (re-checked {SPM_CHECKED}). If Wizards announces a 2027 date later, our release calendar and newsletter will add it immediately.</p>"
        f"<p><b>Leak context (checked {SPM_CHECKED}):</b> A leaked December 2026 holiday release date (Dec 4, 2026) and product details were first posted by @MTGOSalseo on X and reported by {poly} and {gamer}. "
        f"That leaked date passed with no official reveal or shipment. Treat every detail below as unconfirmed until Wizards publishes it.</p>")
    mid = (
        "<h2>Did the Spider-Man holiday Commander deck release in December 2026?</h2>"
        f"<p>No. Christmas and the leaked Dec 4, 2026 date have both passed, and December 2026 is closing out with no Wizards reveal, no retail shipment, and no MSRP (checked {SPM_CHECKED}). "
        f"If Wizards announces a Spider-Man Commander deck for 2027, our calendar ({ics_link('calendar.ics')}) and newsletter will carry it as soon as it is official.</p>"
        "<h2>Is Spider-Mania real or cancelled? What's confirmed vs. leaked</h2>"
        f"<p>Wizards has neither announced nor officially cancelled the Spider-Mania precon. As of {SPM_CHECKED}, {wiki}'s upcoming-events list no longer includes the product or the Dec 4 date; it previously listed “December 4 (likely cancelled): Marvel Super Heroes Holiday Release: the Spider-Mania Commander deck” (Dec 2, 2026), which was a community listing rather than a Wizards statement.</p>"
        "<table><tr><th>Detail</th><th>Status</th><th>Source</th></tr>"
        f"<tr><td>Official announcement of a Spider-Man / Spider-Mania Commander deck</td><td>None found</td><td>No official Wizards announcement as of {SPM_CHECKED}</td></tr>"
        f"<tr><td>Product name “Spider-Mania”</td><td>Unconfirmed leak</td><td>@MTGOSalseo on X, reported by {poly} and {gamer}</td></tr>"
        f"<tr><td>Leaked Dec 4, 2026 date</td><td>Passed with no release</td><td>Removed from {wiki} (re-checked {SPM_CHECKED}); previously “likely cancelled” (Dec 2, 2026)</td></tr>"
        f"<tr><td>Commanders, colors, card counts, Collector’s Edition</td><td>Unconfirmed leak</td><td>Same press reports of the September 2026 leak</td></tr>"
        f"<tr><td>MSRP &amp; decklist</td><td>None published</td><td>{gamer}: no price or full decklist appears in the leak</td></tr>"
        "<tr><td>Preorder or retailer ship date</td><td>None published</td><td>—</td></tr>"
        "</table>"
        "<h2>Leaked contents, commanders &amp; unconfirmed price context</h2>"
        f"<p><b>Unconfirmed leak:</b> The details below come only from the September 2026 leak reported by {poly} and {gamer}. Wizards has not confirmed any of them.</p>"
        "<ul>"
        "<li><b>Name:</b> Spider-Mania (leak)</li>"
        f"<li><b>Colors:</b> Jeskai (white, blue, and red), per {poly}</li>"
        f"<li><b>Face commander:</b> Spider-Man / Peter Parker (leak; {poly}, {gamer})</li>"
        f"<li><b>Backup commanders:</b> Miles Morales and Spider-Gwen / Gwen Stacy (leak; same)</li>"
        "<li><b>Cards with new art:</b> 50 — 30 new cards and 20 reprints from Marvel’s Spider-Man and Marvel Super Heroes (leak; same)</li>"
        f"<li><b>Collector’s Edition:</b> {poly} reported a surge-foil Collector’s Edition in the leak (also unconfirmed)</li>"
        "</ul>"
        f"<p><b>Price context:</b> No price appears in the leak itself, per {gamer}, so the price table on this page stays TBA. "
        f"{gamer} compared it to other Universes Beyond precons (typically $74.99 regular / $159.99 Collector’s Edition) — that is a comparison to other products, not an official or leaked Spider-Mania MSRP.</p>")
    rel_bits = []
    if darkhold: rel_bits.append(f'{plink(darkhold)} (Apr 9, 2027)')
    if nauctis: rel_bits.append(f'{plink(nauctis)} (Feb 5, 2027)')
    if kit: rel_bits.append(plink(kit))
    rel_bits.append(sched_link)
    rel_bits.append(f'<a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html">fall/holiday 2026 MTG release guide</a>')
    deepen = (
        "<h2>Buy or skip? Can you preorder Spider-Mania? (Verdict: Wait)</h2>"
        f"<p><b>Verdict: Wait.</b> Wizards has not announced the product, so there is no official SKU, MSRP, or preorder listing as of {SPM_CHECKED}. "
        "Avoid third-party “preorder” listings posted before an official Wizards product page exists — there is no confirmed price, decklist, or release date to match them against. "
        f"For a status alert if Wizards announces it later, subscribe to our release calendar ({ics_link('calendar.ics')}) or join the newsletter below.</p>"
        "<h2>What Commander decks to buy instead (Late Dec 2026 &amp; Q1 2027)</h2>"
        "<ul>"
        + (f'<li>{darkhold_link} (Apr 9, 2027) — 4 confirmed Marvel Commander precons (Strange Academy, Gods of Asgard, Midnight Sons, Lords of Hel) at $74.99 MSRP each per Wizards.</li>' if darkhold else "")
        + (f'<li>{nauctis_link} (Feb 5, 2027) — the next confirmed Commander precon wave (4 decks at $49.99 MSRP each, releasing in ~6 weeks, with live Amazon and TCGplayer preorder checks).</li>' if nauctis else "")
        + f'<li>{sched_link} — every confirmed 2027 MTG set and Commander deck with release dates and MSRPs.</li>'
        + f'<li><a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html#gifts-by-budget">Late-December 2026 gift-card picks by budget</a> — confirmed 2026 releases and Q1 2027 preorder picks to spend holiday gift cards on.</li>'
        + f'<li><a href="{BASE}/secret-lair.html#ship-dates">Secret Lair hub &amp; ship dates</a> — post-Dec 16 Doomsdrop stock status (Bound by Fate remained available while other drops and bundles sold out at our last store check) and official Wizards US ship windows.</li>'
        + "</ul>"
        "<p>Related: " + ", ".join(rel_bits) + ".</p>")
    faqs = [
        ("When does the Spider-Man Commander deck (Spider-Mania) come out?",
         f"There is no release date. Wizards of the Coast has not announced a Spider-Man / Spider-Mania Commander deck as of {SPM_CHECKED}; both the leaked Dec 4, 2026 date and Christmas passed with no release, and {wiki} no longer lists it."),
        ("Is the Spider-Mania precon cancelled?",
         f"Wizards has neither announced nor officially cancelled it. The leaked Dec 4, 2026 date passed without a release, and {wiki} removed the listing (re-checked {SPM_CHECKED}) after previously tagging it “likely cancelled” (Dec 2, 2026)."),
        ("Can you preorder the Spider-Man Commander deck right now?",
         f"No. There is no official Wizards listing, SKU, or MSRP as of {SPM_CHECKED}. Avoid unverified third-party preorder listings until Wizards publishes an official product page."),
        ("What is the Spider-Mania Commander decklist and price?",
         f"Neither exists officially. The September 2026 leak reported by {poly} and {gamer} did not include a full decklist or MSRP; {gamer} only cited $74.99 regular / $159.99 Collector’s Edition as typical Universes Beyond precon comparisons."),
        ("What confirmed Marvel MTG Commander decks are coming next?",
         f"Four confirmed {darkhold_link} (Strange Academy, Gods of Asgard, Midnight Sons, and Lords of Hel) release Apr 9, 2027 at $74.99 MSRP each per Wizards."),
        ("What is the next MTG Commander precon release if I'm spending holiday gift cards?",
         f"{nauctis_link} (4 decks at $49.99 MSRP each) release Feb 5, 2027, with preorders already listed at major retailers. See our {nauctis_link} page and the full {sched_link}."),
        ("Is Commander also called EDH?", "Yes. Commander is also called EDH."),
    ]
    return lead, mid, deepen, faqs

DOOMSDROP_SLUG = "secret-lair-marvel-doomsdrop"
DOOMSDROP_X = "https://x.com/MTGSecretLair/status/2127809953536548925"
DOOMSDROP_STORE = "https://secretlair.wizards.com/us/#doomsdrop"
DOOMSDROP_MARVEL = "https://www.marvel.com/articles/culture-lifestyle/magic-the-gathering-marvel-darkhold-destiny-original-story-tie-in-comic"
DOOMSDROP_CHECKED = "Dec 16, 2026"
DOOMSDROP_CTA_CHECK = "Dec 16, 2026, 11:52 AM CT"  # all 9 product pages init(...) COMING_SOON at this check (stock-check-rules.md)
DOOMSDROP_X_NOW = "https://x.com/MTGSecretLair/status/2133245831977349157"  # Dec 16, 2026 17:00:14 UTC = 11:00 AM CT: "Doomsdrop. Available now."
DOOMSDROP_PIDS = {"will": "1253705", "will_f": "1253704", "bound": "1253701", "bound_f": "1253700", "squirrel": "1253703", "squirrel_f": "1253702", "b_nf": "1256739", "b_f": "1256738", "b_all": "1256737"}  # official product pages (fetched Dec 16, 2026, 11:03 and 11:52 AM CT: all Coming soon)
DOOMSDROP_ANN = "https://magic.wizards.com/en/news/announcements/secret-lair-announces-doomsdrop"
DOOMSDROP_X_LATEST = "https://x.com/MTGSecretLair/status/2132539889996468556"  # Dec 14 post (no sale time); superseded by DOOMSDROP_X_NOW on Dec 16
DOOMSDROP_SHIP_UPDATED = "Dec 16, 2026"  # Wizards shipping-status page "Last updated December 16, 2026" (fetch Dec 17, 2026): Doomsdrop, sale Dec 16, 2026 - while supplies last; US store release Dec 17, 2026, US ship Dec 18, 2026 - Mar 18, 2027, US Shipping; EU/UK release Jan 19, 2027, ship Jan 20 - Apr 20, 2027, Preparing for Fulfillment

def doomsdrop_expand(r):
    """Dec 16 sale expansion. Official facts only: the Dec 14 Wizards announcement (contents, prices) and @MTGSecretLair posts. No invented sale time or Christmas delivery."""
    xpost = phasers_link(DOOMSDROP_X, "Secret Lair's official X account (Dec 1, 2026)")
    ann = phasers_link(DOOMSDROP_ANN, "Wizards' Dec 14, 2026 announcement")
    store = phasers_link(DOOMSDROP_STORE, "the #doomsdrop slide on the official Secret Lair store")
    store_home = phasers_link(SL_STORE, "MagicSecretLair.com")
    hub = f'<a href="{BASE}/secret-lair.html">Secret Lair hub</a>'
    hub_ship = f'<a href="{BASE}/secret-lair.html#ship-dates">Secret Lair ship-date tracker</a>'
    xnow = phasers_link(DOOMSDROP_X_NOW, "Secret Lair's official X post")
    shp = phasers_link(PHASERS_SHIP, f"Secret Lair shipping-status page (updated {DOOMSDROP_SHIP_UPDATED})")
    after = chicago_today() > datetime.date(2026, 12, 16)
    pl = lambda k, t: phasers_link(SL_STORE + "/product/" + DOOMSDROP_PIDS[k], t)
    stock = store_cta_summary(r)  # per-product buy-button CTAs (store_cta_products), same data as the Offers
    cta_when = store_cta_time(r) if stock else DOOMSDROP_CTA_CHECK
    stock_txt = f"Official store buy buttons: {stock}." if stock else f"The official store buy buttons read Coming soon at our {DOOMSDROP_CTA_CHECK} check."
    any_avail = bool(stock) and "AVAILABLE" in (r.get("store_cta_products") or {}).values()
    lead = (
        f"<p><b>Quick answer (checked {DOOMSDROP_CHECKED}):</b> Marvel: Doomsdrop is three Marvel Secret Lair drops (The Will of Doom, Bound by Fate, Squirrel Girl) arriving Dec 16, 2026, per {ann}. "
        "Each drop is $29.99 non-foil or $39.99 foil, with three bundles at $85.99, $114.99 and $199.99. "
        f"{xnow} said &quot;Available now&quot; at 11:00 AM CT (9 AM PT) on Dec 16, 2026. {stock_txt} Wizards has not posted an end time or purchase limit.</p>")
    missed = (
        "<h2>Missed Doomsdrop? What now</h2>"
        f"<p>The Dec 16, 2026 sale is the only Doomsdrop sale Wizards has announced ({ann}). Secret Lair drops are usually not restocked once the sale ends or stock sells out. "
        + (f"Not all of it is gone yet. {stock_txt} " if any_avail else "") +
        f"If you missed it, the route is singles from other players: check current aftermarket prices on <a href=\"{tcg('Secret Lair Marvel Doom')}\" rel=\"sponsored nofollow\">TCGplayer</a> (affiliate link). "
        f"Ship dates for Doomsdrop orders are on the {hub_ship}: Wizards lists expected US shipping as Dec 18, 2026 – Mar 18, 2027, with US status Shipping (shipping-status page updated {DOOMSDROP_SHIP_UPDATED}).</p>") if after else ""
    mid = missed + (
        "<h2>Doomsdrop release date and sale time</h2>"
        f"<p>The sale date is Dec 16, 2026, per {ann} and {xpost}. On sale day, {xnow} at 11:00 AM CT (9 AM PT / 12 PM ET) said &quot;Doomsdrop. Available now.&quot; {stock_txt} End time and purchase limit: not posted by Wizards (checked {cta_when}).</p>"
        "<h2>What's in Doomsdrop</h2>"
        f"<p>Per {ann}, Doomsdrop is a trio of drops that each feature Doctor Doom's likeness to varying degrees:</p>"
        "<ul>"
        "<li><b>Secret Lair x Marvel: The Will of Doom</b>: Praetor's Grasp as &quot;The Clutches of Doctor Doom&quot;, Court of Ambition, Infernal Grasp, Necropotence, Command Tower. $29.99 non-foil, $39.99 foil.</li>"
        "<li><b>Secret Lair x Marvel: Bound by Fate</b>: Wrath of God, Bolt Bend, Whir of Invention, Decree of Pain, Red Elemental Blast, Blue Elemental Blast. $29.99 non-foil, $39.99 foil.</li>"
        "<li><b>Secret Lair x Marvel: Squirrel Girl</b>: Druid's Call, Honored Dreyleader, Scurry of Squirrels, Squirrel Nest, Sol Ring, Swarmyard. $29.99 non-foil, $39.99 foil.</li>"
        "</ul>"
        "<p>Bundles: Victory by Any Means Non-Foil Bundle (all three non-foil) $85.99; Power and Purpose Foil Bundle (all three foil) $114.99; Doom Demands Everything Bundle (all six editions) $199.99.</p>"
        "<p><b>Bundle savings (our math from Wizards' prices):</b> the three non-foil drops cost $89.97 separately, so the non-foil bundle saves $3.98; the three foils cost $119.97, so the foil bundle saves $4.98; all six editions cost $209.94, so the Doom Demands Everything Bundle saves $9.95. Our call stays Wait.</p>"
        "<h2>How to buy Doomsdrop</h2>"
        f"<p>Doomsdrop is sold at {store_home} from Dec 16, 2026. {xnow} said it was available at 11:00 AM CT on Dec 16, 2026. {stock_txt} A Sold out button means the official store has no more of that edition. All three drops are also on {store}.</p>"
        f"<p>Official product pages (buttons checked {cta_when}): The Will of Doom ({pl('will', 'non-foil')}, {pl('will_f', 'foil')}), Bound by Fate ({pl('bound', 'non-foil')}, {pl('bound_f', 'foil')}), Squirrel Girl ({pl('squirrel', 'non-foil')}, {pl('squirrel_f', 'foil')}); bundles: {pl('b_nf', 'Victory by Any Means Non-Foil')}, {pl('b_f', 'Power and Purpose Foil')}, {pl('b_all', 'Doom Demands Everything')}.</p>"
        "<ul>"
        "<li>Open the product page for the drop you want and check its button: Available means you can still order it, Sold out means the official store is out.</li>"
        "<li>Sign in to your Wizards account with shipping and payment saved before you check out.</li>"
        "<li>Secret Lair drops are usually limited and are not restocked once they sell out or the sale ends.</li>"
        "</ul>")
    deepen = (
        "<h2>Will Doomsdrop arrive by Christmas?</h2>"
        f"<p>Wizards' {shp} lists expected US shipping for Doomsdrop as Dec 18, 2026 – Mar 18, 2027 (US store release Dec 17, 2026), with US status Shipping; EU/UK orders are expected to ship Jan 20 – Apr 20, 2027. A ship window is when orders ship, not a delivery date, and it runs into March, so Christmas arrival is not confirmed. Do not count on it as a Christmas gift. Ship windows for every drop are on the {hub_ship}.</p>"
        + (lambda dk: f"<h2>What's the next Marvel Magic product?</h2><p>The next announced Marvel release is {plink(dk)}, out {nice_date(dk)} per Wizards, with its four Commander decks the same day.</p>")(next(x for x in data if x["slug"] == "marvel-darkhold-destiny")))
    faqs = [
        ("When does the Doomsdrop Secret Lair come out?",
         f"Dec 16, 2026, per {ann}. Secret Lair's official X account posted &quot;Available now&quot; at 11:00 AM CT (9 AM PT) that day."),
        ("What time does Doomsdrop go on sale?",
         f"Secret Lair's official X account posted &quot;Doomsdrop. Available now.&quot; at 11:00 AM CT (9 AM PT / 12 PM ET) on Dec 16, 2026. Wizards has not posted an end time (checked {cta_when}). {stock_txt}"),
        ("What cards are in Doomsdrop?",
         f"Three drops: The Will of Doom (Praetor's Grasp as The Clutches of Doctor Doom, Court of Ambition, Infernal Grasp, Necropotence, Command Tower), Bound by Fate (Wrath of God, Bolt Bend, Whir of Invention, Decree of Pain, Red and Blue Elemental Blast) and Squirrel Girl (Druid's Call, Honored Dreyleader, Scurry of Squirrels, Squirrel Nest, Sol Ring, Swarmyard), per {ann}."),
        ("How much is the Doomsdrop Secret Lair?",
         f"Each drop is $29.99 non-foil or $39.99 foil. Bundles: $85.99 (three non-foil, saves $3.98), $114.99 (three foil, saves $4.98), $199.99 (all six editions, saves $9.95), per {ann}."),
        ("Will Doomsdrop ship before Christmas?",
         f"Not confirmed. Wizards' shipping-status page (updated {DOOMSDROP_SHIP_UPDATED}) lists expected US shipping for Doomsdrop as Dec 18, 2026 – Mar 18, 2027, with US status Shipping (EU/UK Jan 20 – Apr 20, 2027). The window runs into March, so don't count on it by Christmas."),
        ("Is Doomsdrop a Doctor Doom Secret Lair?",
         f"Yes. Wizards says each of the three drops features Doctor Doom's likeness to varying degrees, per {ann}."),
        (f"Should I buy {short_name(r)}?", E(r["note"])),
    ]
    if not after:
        faqs.insert(0, ("Is the Doomsdrop Secret Lair on sale now?",
            f"Secret Lair's official X account said &quot;Available now&quot; at 11:00 AM CT on Dec 16, 2026, but the official product buy buttons still read Coming soon at our {DOOMSDROP_CTA_CHECK} check. Refresh the product pages; Wizards has not posted an end time."))
    if after:
        faqs.insert(0, ("I missed Doomsdrop, can I still get it?",
            (f"Partly. {stock_txt} " if any_avail else "") + f"Wizards has announced only the Dec 16, 2026 sale. Secret Lair drops are usually not restocked, so the route now is singles from other players, for example on TCGplayer."))
    return lead, mid, deepen, faqs

STAR_WARS_SLUG = "star-wars"
STAR_WARS_ANN = "https://www.starwars.com/news/star-wars-magic-the-gathering"
STAR_WARS_CHECKED = "Dec 22, 2026"

def star_wars_expand(r):
    ann = phasers_link(STAR_WARS_ANN, "StarWars.com (Dec 8, 2026)")
    mid = (
        "<h2>What Wizards and Lucasfilm have (and haven&#x27;t) announced</h2>"
        "<table><tr><th>Detail</th><th>Status</th><th>Official source</th></tr>"
        f"<tr><td>Collaboration scope</td><td>Confirmed: multi-year Star Wars and Magic: The Gathering collaboration (Universes Beyond)</td><td>{ann}</td></tr>"
        f"<tr><td>Launch year</td><td>Confirmed: 2027 (first Magic: The Gathering Star Wars set; 50th anniversary of Star Wars)</td><td>{ann}</td></tr>"
        f"<tr><td>Platforms</td><td>Confirmed: tabletop trading card game and Magic: The Gathering Arena</td><td>{ann}</td></tr>"
        f"<tr><td>Next official update</td><td>Stated: more details to be unveiled early in 2027</td><td>{ann}</td></tr>"
        f"<tr><td>Exact release date &amp; prerelease</td><td>Not announced (TBA)</td><td>Checked {STAR_WARS_CHECKED}</td></tr>"
        f"<tr><td>Set name, product lineup &amp; MSRP</td><td>Not announced (TBA)</td><td>Checked {STAR_WARS_CHECKED}</td></tr>"
        f"<tr><td>Format legality (Standard / Eternal)</td><td>Not announced (TBA)</td><td>Checked {STAR_WARS_CHECKED}</td></tr>"
        f"<tr><td>Official preorder window</td><td>Not announced (no official product listings yet)</td><td>Checked {STAR_WARS_CHECKED}</td></tr>"
        "</table>")
    deepen = (
        f'<p>See where Star Wars fits alongside other announced sets on our <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>, '
        f'or compare with another sci-fi Universes Beyond release on our <a href="{BASE}/p/star-trek.html">Magic: The Gathering | Star Trek</a> page.</p>')
    faqs = [
        ("When does Star Wars release?",
         f"The release date is TBA (confirmed for 2027). On Dec 8, 2026, Lucasfilm and Wizards of the Coast announced a multi-year collaboration launching in 2027 with the first Magic: The Gathering Star Wars set, with more details to be unveiled early in 2027 (checked {STAR_WARS_CHECKED})."),
        ("How much does Star Wars cost?",
         f"Pricing has not been announced yet (TBA). Wizards of the Coast has not published a product lineup or MSRP as of {STAR_WARS_CHECKED}."),
        ("Can I preorder MTG Star Wars now?",
         f"No official preorders are open as of {STAR_WARS_CHECKED}. Wizards of the Coast has not announced a release date, product lineup, or MSRP yet."),
        ("Will Star Wars be on MTG Arena and Standard-legal?",
         f"Magic: The Gathering Arena is confirmed: {ann} states the 2027 collaboration covers both the tabletop trading card game and Magic: The Gathering Arena. Format legality (including whether the set is Standard-legal) has not been announced yet as of {STAR_WARS_CHECKED}."),
        ("Should I buy Star Wars?", E(r["note"])),
    ]
    return "", mid, deepen, faqs

KAMIGAWA_SLUG = "kamigawa-titanbreach"
KAMIGAWA_CMD_SLUG = "kamigawa-titanbreach-commander"
KAMIGAWA_ANN = "https://magic.wizards.com/en/news/announcements/everything-announced-for-the-magic-multiverse-in-2027"
KAMIGAWA_PROD = "https://magic.wizards.com/en/products/kamigawa-titanbreach"
KAMIGAWA_WPN = "https://wpn.wizards.com/en/products"
KAMIGAWA_POP = "https://www.thepopverse.com/gaming-magic-the-gathering-2027-sets-commander-decks-magiccon-amsterdam"
KAMIGAWA_CHECKED = "Dec 27, 2026"  # Wizards product page, 2027 announcement, news + announcements archive, WPN products/news re-checked Dec 27, 2026 ~11:48 AM CT: no new Titanbreach facts

def kamigawa_2027_glance():
    # Same releases.json rows and ordering as the "2027 at a glance" table on /guides/mtg-2027-release-schedule.html,
    # limited to sets (Main Set / Universes Beyond) plus announced-for-2027 TBA rows; Commander decks stay on the guide.
    # Placeholder rows (noindex pages) stay plain text, as on the guide.
    rows = [x for x in data if dated(x) and x["release_date"][:4] == "2027" and x["type"] in ("Main Set", "Universes Beyond")]
    rows += [x for x in data if not dated(x) and x.get("announced_year") == 2027]
    def cell(x):
        name = E(x["name"]) if x.get("placeholder") else f'<a href="{BASE}/p/{x["slug"]}.html">{E(x["name"])}</a>'
        return f"<b>{name} (this page)</b>" if x["slug"] == KAMIGAWA_SLUG else name
    trs = "".join(
        (f'<tr style="background:#2a2410">' if x["slug"] == KAMIGAWA_SLUG else "<tr>")
        + f"<td>{nice_date(x)}</td><td>{cell(x)}</td><td>{E(x['type'])}{'' if x['status'] == 'confirmed' else ' (' + E(x['status']) + ')'}</td></tr>"
        for x in rows)
    nau = f'<a href="{BASE}/p/nauctis-the-sunken-realm.html">Nauctis: The Sunken Realm</a>'
    nac = f'<a href="{BASE}/p/nauctis-commander.html">Nauctis Commander Decks (4)</a>'
    guide = f'<a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>'
    return (
        "<h2>All MTG sets coming out in 2027 (at a glance)</h2>"
        "<table><tr><th>Release date</th><th>Set</th><th>Type</th></tr>" + trs + "</table>"
        f"<p>Full schedule with Commander decks, prereleases and MSRPs &rarr; {guide}.</p>"
        f"<p><b>What can I preorder now?</b> Wizards listed preorders for {nau} (Feb 5, 2027) and the {nac} on Nov 13, 2026, "
        f"and Wizards&#x27; Nauctis collecting article still says the set is available for preorder now (checked {KAMIGAWA_CHECKED}); "
        "use the preorder buttons on those two pages. Kamigawa: Titanbreach itself has no official SKUs or MSRP yet.</p>"
        f"<p><b>Next MTG set:</b> The next main set is {nau} (prerelease Jan 29 &ndash; Feb 4, release Feb 5, 2027).</p>")

def kamigawa_titanbreach_expand(r):
    ann = phasers_link(KAMIGAWA_ANN, "Wizards 2027 announcement")
    prod = phasers_link(KAMIGAWA_PROD, "Wizards product page")
    wpn = phasers_link(KAMIGAWA_WPN, "WPN Products")
    pop = phasers_link(KAMIGAWA_POP, "Popverse (MagicCon Amsterdam)")
    lead = (
        f'<div class=qa><p><b>Quick answer (checked {KAMIGAWA_CHECKED}):</b></p><ul>'
        f'<li><b>Release date:</b> Jun 4, 2027 (confirmed by Wizards of the Coast). Prerelease window: <b>TBA on WPN</b> (checked {KAMIGAWA_CHECKED}).</li>'
        f'<li><b>Premise:</b> Standard-legal <b>Kamigawa &times; Ikoria</b> crossover main set (sometimes searched as <i>&ldquo;Kamigawa: Titan Breach&rdquo;</i>) pitting Kamigawa&#x27;s mechs against Ikoria&#x27;s behemoths in Towashi, launching alongside <a href="{BASE}/p/{KAMIGAWA_CMD_SLUG}.html">4 Commander decks</a>.</li>'
        f'<li><b>Where it fits in 2027:</b> 3rd main MTG set of 2027 &mdash; after <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Nauctis: The Sunken Realm</a> (Feb 5, 2027, next main set) and <a href="{BASE}/p/marvel-darkhold-destiny.html">Marvel: Darkhold Destiny</a> (Apr 9, 2027). See the full <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a> for every 2027 set and preorder tracker.</li>'
        f'</ul></div>') + kamigawa_2027_glance()
    mid = (
        f"<h2>Kamigawa: Titanbreach spoilers, card list &amp; preorder status (as of {KAMIGAWA_CHECKED})</h2>"
        "<table><tr><th>Detail</th><th>Status</th><th>Source</th></tr>"
        f"<tr><td>Release date</td><td>Confirmed: June 4, 2027</td><td>{ann} &amp; {prod}</td></tr>"
        f"<tr><td>Prerelease window</td><td>TBA on WPN (WPN currently lists sets through Apr 9, 2027)</td><td>{wpn} (checked {KAMIGAWA_CHECKED})</td></tr>"
        f"<tr><td>Premise &amp; setting</td><td>Confirmed: Kamigawa &times; Ikoria crossover (Omenpath above Towashi; Kamigawa mechs vs. Ikoria behemoths)</td><td>{ann} &amp; {prod}</td></tr>"
        f"<tr><td>Spoilers &amp; card list</td><td>None revealed yet; preview season has not started</td><td>Checked {KAMIGAWA_CHECKED}</td></tr>"
        f'<tr><td>Commander decks</td><td>Confirmed: <a href="{BASE}/p/{KAMIGAWA_CMD_SLUG}.html">4 Kamigawa: Titanbreach Commander decks</a> launching Jun 4, 2027 (deck names, commanders &amp; decklists TBA)</td><td>{pop}</td></tr>'
        f"<tr><td>SKUs, Collector Booster boxes &amp; MSRP</td><td>TBA (Play Boosters, Collector Booster boxes, Bundles &amp; MSRPs not yet announced; avoid speculative placeholder preorders)</td><td>{prod} (checked {KAMIGAWA_CHECKED})</td></tr>"
        "</table>")
    deepen = (
        f'<p>Tracking the companion decks? See our <a href="{BASE}/p/{KAMIGAWA_CMD_SLUG}.html">Kamigawa: Titanbreach Commander Decks (4)</a> page, '
        f'or view all six 2027 main sets on the <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.</p>')
    faqs = [
        ("When does Kamigawa: Titanbreach release?",
         f"June 4, 2027, confirmed by Wizards of the Coast on its {prod} and {ann}. Prerelease dates are TBA on WPN as of {KAMIGAWA_CHECKED}."),
        ("What is Kamigawa: Titanbreach (Kamigawa x Ikoria)?",
         "It is the third confirmed Standard-legal main MTG set of 2027, combining the planes of Kamigawa and Ikoria in a crossover expansion (sometimes spelled Kamigawa: Titan Breach) where Kamigawa&#x27;s mechs defend Towashi from rampaging Ikoria behemoths."),
        ("Are Kamigawa: Titanbreach spoilers or card lists out yet?",
         f"No. As of {KAMIGAWA_CHECKED}, Wizards has only confirmed the June 4, 2027 release date, the Kamigawa &times; Ikoria premise, and four accompanying Commander decks; no cards or preview dates have been announced."),
        ("Can you preorder Kamigawa: Titanbreach Collector Booster boxes yet?",
         f"Official SKUs and MSRPs are TBA as of {KAMIGAWA_CHECKED}. Any early listings are speculative placeholders, so our call remains Wait until Wizards announces products, pricing, and card reveals."),
        ("Are there Kamigawa: Titanbreach Commander decks?",
         f'Yes. Wizards confirmed four Commander decks releasing alongside the main set on June 4, 2027; deck names, commanders, and decklists are TBA on our <a href="{BASE}/p/{KAMIGAWA_CMD_SLUG}.html">Kamigawa: Titanbreach Commander Decks (4)</a> page.'),
        ("What is the next MTG set before Kamigawa: Titanbreach?",
         f'<a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Nauctis: The Sunken Realm</a> launches Feb 5, 2027 (prerelease Jan 29), followed by <a href="{BASE}/p/marvel-darkhold-destiny.html">Marvel: Darkhold Destiny</a> on Apr 9, 2027; see the full <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.'),
        ("What MTG sets are coming out in 2027?",
         f'Our calendar lists six 2027 MTG releases: <a href="{BASE}/p/nauctis-the-sunken-realm.html">Nauctis: The Sunken Realm</a> (Feb 5), <a href="{BASE}/p/marvel-darkhold-destiny.html">Marvel: Darkhold Destiny</a> (Apr 9), <a href="{BASE}/p/{KAMIGAWA_SLUG}.html">Kamigawa: Titanbreach</a> (Jun 4), an unannounced Universes Beyond set (Aug 6, unconfirmed), Zhalfir (Oct 1) and a second unannounced Universes Beyond set (Nov 19, unconfirmed), plus <a href="{BASE}/p/star-wars.html">Star Wars</a>, announced for 2027 with no release date yet; see the full <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.'),
        ("What are the upcoming MTG sets?",
         f'The next three MTG sets are <a href="{BASE}/p/nauctis-the-sunken-realm.html">Nauctis: The Sunken Realm</a> (Feb 5, 2027), <a href="{BASE}/p/marvel-darkhold-destiny.html">Marvel: Darkhold Destiny</a> (Apr 9, 2027) and <a href="{BASE}/p/{KAMIGAWA_SLUG}.html">Kamigawa: Titanbreach</a> (Jun 4, 2027), followed later in 2027 by Zhalfir (Oct 1) and two unannounced Universes Beyond slots.'),
        ("What is the next MTG set to release?",
         f'<a href="{BASE}/p/nauctis-the-sunken-realm.html">Nauctis: The Sunken Realm</a> is the next MTG set, releasing Feb 5, 2027, with prerelease events at local game stores Jan 29 &ndash; Feb 4, 2027 (WPN).'),
        ("Which 2027 MTG sets can I preorder now?",
         f'<a href="{BASE}/p/nauctis-the-sunken-realm.html">Nauctis: The Sunken Realm</a> and the <a href="{BASE}/p/nauctis-commander.html">Nauctis Commander Decks</a> (Feb 5, 2027): Wizards listed preorders on Nov 13, 2026, and its Nauctis collecting article says the set is available for preorder now (checked {KAMIGAWA_CHECKED}). Our 2027 schedule also lists preorders open for <a href="{BASE}/p/marvel-darkhold-destiny.html">Marvel: Darkhold Destiny</a> and its Commander decks (Apr 9, 2027). Kamigawa: Titanbreach has no official SKUs or MSRP yet, so our call there is Wait.'),
    ]
    return lead, mid, deepen, faqs

KAMIGAWA_CMD_CHECKED = "Dec 24, 2026"
KAMIGAWA_NEWS = "https://magic.wizards.com/en/news"

def kamigawa_titanbreach_commander_expand(r):
    ann = phasers_link(KAMIGAWA_ANN, "Wizards 2027 announcement")
    prod = phasers_link(KAMIGAWA_PROD, "Wizards product page")
    wpn = phasers_link(KAMIGAWA_WPN, "WPN Products")
    pop = phasers_link(KAMIGAWA_POP, "Popverse (MagicCon Amsterdam)")
    news = phasers_link(KAMIGAWA_NEWS, "Wizards news")
    lead = (
        f'<div class=qa><p><b>Quick answer (checked {KAMIGAWA_CMD_CHECKED}):</b></p><ul>'
        f'<li><b>Release date:</b> Jun 4, 2027 (confirmed by Wizards of the Coast, launching alongside the main <a href="{BASE}/p/{KAMIGAWA_SLUG}.html">Kamigawa: Titanbreach</a> set). Prerelease window: <b>TBA on WPN</b> (checked {KAMIGAWA_CMD_CHECKED}).</li>'
        f'<li><b>Deck count:</b> 4 Commander preconstructed decks confirmed.</li>'
        f'<li><b>Decklists, face commanders &amp; MSRP:</b> TBA &mdash; not yet revealed by Wizards (checked {KAMIGAWA_CMD_CHECKED}).</li>'
        f'<li><b>Theme:</b> Ties into the Standard-legal <b>Kamigawa &times; Ikoria</b> crossover (sometimes searched as <i>&ldquo;Kamigawa: Titan Breach&rdquo;</i>), pitting Kamigawa&#x27;s mechs against Ikoria&#x27;s behemoths in Towashi.</li>'
        f'<li><b>Preorder status:</b> Too early to buy blind; this is a preorder-stage page with no verdict yet until decklists and MSRP are public.</li>'
        f'</ul></div>')
    mid = (
        f"<h2>Kamigawa: Titanbreach Commander decks &mdash; status at a glance (as of {KAMIGAWA_CMD_CHECKED})</h2>"
        "<table><tr><th>Detail</th><th>Status</th><th>Source</th></tr>"
        f"<tr><td>Release date</td><td>Confirmed: June 4, 2027 (same day as the main set)</td><td>{ann} &amp; {prod}</td></tr>"
        f"<tr><td>Deck count</td><td>Confirmed: 4 Commander preconstructed decks</td><td>{pop}</td></tr>"
        f"<tr><td>Deck names &amp; face commanders</td><td>TBA &mdash; not yet revealed</td><td>{prod} (checked {KAMIGAWA_CMD_CHECKED})</td></tr>"
        f"<tr><td>Decklists &amp; spoiler window</td><td>TBA &mdash; preview season has not started</td><td>{news} (checked {KAMIGAWA_CMD_CHECKED})</td></tr>"
        f"<tr><td>MSRP &amp; retailer pricing</td><td>TBA (avoid speculative early placeholder listings)</td><td>{prod} (checked {KAMIGAWA_CMD_CHECKED})</td></tr>"
        f"<tr><td>Prerelease window</td><td>TBA on WPN (WPN currently lists sets through Apr 9, 2027)</td><td>{wpn} (checked {KAMIGAWA_CMD_CHECKED})</td></tr>"
        "</table>")
    deepen = (
        f"<p>Once Wizards publishes the decklists and MSRPs, we&#x27;ll check reprint singles value against the box price, evaluate face commander playability, and compare four-deck bundle pricing against single-deck listings before posting a Buy, Wait, or Skip verdict.</p>"
        f"<h2>Which 2027 MTG Commander precons can you preorder right now?</h2>"
        f"<p>If you want 2027 Commander decks with earlier release dates and announced MSRPs, two sets arrive before Kamigawa: Titanbreach:</p>"
        f"<ul>"
        f'<li><b><a href="{BASE}/p/nauctis-commander.html">Nauctis Commander Decks (4)</a></b> &mdash; Feb 5, 2027 ($49.99 MSRP each; $79.99 Premium Edition). Four named decks (Merfolk Regiment, Terrors of the Abyss, Blood in the Water, Seal the Deal) with Amazon preorder status tracked on our <a href="{BASE}/p/nauctis-commander.html">Nauctis Commander page</a> and <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Nauctis release guide</a>.</li>'
        f'<li><b><a href="{BASE}/p/marvel-darkhold-destiny-commander.html">Marvel: Darkhold Destiny Commander Decks (4)</a></b> &mdash; Apr 9, 2027 ($74.99 MSRP each; $159.99 Collector&#x27;s Edition). Strange Academy, Gods of Asgard, Midnight Sons, and Lords of Hel.</li>'
        f'<li><b>Main set &amp; full 2027 calendar:</b> Track booster boxes and spoilers on <a href="{BASE}/p/{KAMIGAWA_SLUG}.html">Kamigawa: Titanbreach</a> or compare all six 2027 sets on the <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.</li>'
        f"</ul>")
    faqs = [
        ("When do the Kamigawa: Titanbreach Commander decks release?",
         f'June 4, 2027, confirmed by Wizards of the Coast on its {prod} and {ann}, the same day as the main <a href="{BASE}/p/{KAMIGAWA_SLUG}.html">Kamigawa: Titanbreach</a> set. Prerelease dates are TBA on WPN as of {KAMIGAWA_CMD_CHECKED}.'),
        ("How many Kamigawa: Titanbreach Commander decks are there?",
         f"Four preconstructed Commander decks are confirmed for Kamigawa: Titanbreach (per {pop})."),
        ("Are the Kamigawa: Titanbreach Commander decklists or commanders revealed yet?",
         f"No. As of {KAMIGAWA_CMD_CHECKED}, Wizards has not revealed deck names, face commanders, colors, or card lists on its {prod} or {news}."),
        ("How much do the Kamigawa: Titanbreach Commander decks cost?",
         f"MSRP and retailer pricing are TBA as of {KAMIGAWA_CMD_CHECKED}. We will add official MSRPs and a sourced singles-value-vs-box comparison once Wizards announces prices and decklists."),
        ("Can I preorder Kamigawa: Titanbreach Commander decks yet?",
         f"Not reliably at confirmed MSRP as of {KAMIGAWA_CMD_CHECKED}. Because decklists, commanders, and official prices are still TBA, this page has no buy verdict yet and preordering early means buying blind."),
        ("What is the Kamigawa: Titanbreach theme?",
         f"It is a Standard-legal Kamigawa &times; Ikoria crossover (sometimes searched as Kamigawa: Titan Breach) pitting Kamigawa&#x27;s mechs against Ikoria&#x27;s behemoths in Towashi."),
        ("Which 2027 MTG Commander precons release before Titanbreach?",
         f'<a href="{BASE}/p/nauctis-commander.html">Nauctis Commander Decks</a> launch Feb 5, 2027, followed by <a href="{BASE}/p/marvel-darkhold-destiny-commander.html">Marvel: Darkhold Destiny Commander Decks</a> on Apr 9, 2027. Both are tracked on our <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.'),
        ("Is Commander also called EDH?",
         "Yes. Commander is also called EDH."),
    ]
    return lead, mid, deepen, faqs

ARRAKIS_SLUG = "secret-lair-my-arrakis-my-superdrop"
ARRAKIS_ANN = "https://magic.wizards.com/en/news/announcements/secret-lair-my-arrakis-my-superdrop"
# Owner-approved public wording, updated for sold-out stock (t187s1187, t220s1402, t220s1410).
ARRAKIS_MIXED = ("Mixed — Spice, Deserts of Arrakis and the Everything Bundle are sold out at the Wizards Secret Lair store "
                 "(checked Dec 5, 2026); if you still want them, compare aftermarket prices on TCGplayer before paying over MSRP. "
                 "Wait on non-foil Balance of Power and Deserts of Arrakis for WPN stores; "
                 "Balance of Power is still available at the Secret Lair store (low stock). "
                 "Foil Balance of Power is a collector call.")
ARRAKIS_CAVEAT = ("Reprint prices are live Scryfall TCGplayer market prices (prices.usd / prices.usd_foil) "
                  "for the cheapest current paper printing of each card, pulled at 12:37 AM CT (America/Chicago) "
                  "on Nov 24, 2026. The unreleased Secret Lair printings have no Scryfall price and are left out "
                  "of the totals. These are replacement-cost figures for older printings, not a forecast of what "
                  "the Dune printings will sell for, and they do not include selling fees, shipping, or tax.")

def arrakis_deepen():
    """Bundle/promo math and the dated reprint-price caveat. Per-SKU calls live in releases.json buy_guide."""
    wiz = phasers_link(ARRAKIS_ANN, "Wizards announcement")
    rows = [
        ("One $39.99 or $49.99 drop", "$39.99 / $49.99", "No", "No"),
        ("Both non-foil drops", "$79.98", "No", "No"),
        ("Both foil drops", "$99.98", "Yes", "No"),
        ("Spice alone", "$59.99", "No", "No"),
        ("Both non-foils + Spice", "$139.97", "Yes", "No"),
        ("Both foils + Spice", "$159.97", "Yes", "Yes (1)"),
        ("Bundle", "$174.99", "Yes", "Yes (1)"),
        ("Bundle + Spice", "$234.98", "Yes", "Yes (1); $234.98 / $149.99 is 1.56, so still one promo"),
    ]
    table = (
        "<table><tr><th>Cart</th><th>Total</th><th>Free shipping ($99+)?</th>"
        "<th>Reliquary Tower promo ($149.99)?</th></tr>"
        + "".join(f"<tr><td>{E(a)}</td><td>{E(b)}</td><td>{E(c)}</td><td>{E(d)}</td></tr>" for a, b, c, d in rows)
        + "</table>"
    )
    return (
        f"<h2>About these reprint prices</h2><p>{E(ARRAKIS_CAVEAT)}</p>"
        "<h2>Bundle, promo, and shipping math</h2>"
        "<p>Buying the four bundle editions separately: $39.99 + $49.99 + $39.99 + $49.99 = <b>$179.96</b>. "
        "The bundle is <b>$174.99</b>, a <b>$4.97</b> official discount (~2.8%). "
        f"Source: {wiz} prices.</p>"
        "<p>Promo and shipping, also from that announcement:</p>"
        "<ul>"
        '<li>One foil Reliquary Tower as "Emperor\'s Hutment" <b>per $149.99 spent</b>, while supplies last.</li>'
        "<li>Orders <b>over $99 ship free</b>.</li>"
        "</ul>"
        "<p>How the SKUs clear those lines:</p>"
        + table
        + "<p>The \"Emperor's Hutment\" printing itself has <b>no market price yet</b>. For context only, not a forecast: "
        "the cheapest foil Reliquary Tower on Scryfall right now is $3.82 (Love Your LGS 2020); the cheapest non-foil "
        "is $2.20 (the new Star Trek Commander printing, released Nov 13, 2026). Existing Secret Lair Reliquary Towers "
        "have current Scryfall prices of $15.90 / $18.74 foil (SLD #7104), $15.95 / $22.12 foil (SLD #1536), and "
        "$112.37 foil (SLD #695). Reliquary Tower is widely played (EDHREC: 3,092,384 decks), but a generic copy is "
        "cheap because it was just reprinted. Do not treat the promo as covering a weak cart.</p>"
        "<p>A collector who wanted both foils <b>and</b> Spice could hit the promo and free shipping at $159.97 without "
        "the bundle, and that cart included the only drop whose reprints beat list on Nov 24. "
        "Spice, Deserts of Arrakis and the Everything Bundle are sold out at the Wizards Secret Lair store as of Dec 5, 2026, "
        "so that official-cart math no longer applies for new orders of those SKUs. "
        "Balance of Power and its foil edition were still on sale at low stock on that check.</p>"
    )

def _assert_arrakis_page(path):
    html_text = open(path).read()
    if ARRAKIS_MIXED not in html_text:
        raise SystemExit("Arrakis page is missing the approved Mixed line")
    if ARRAKIS_CAVEAT not in html_text:
        raise SystemExit("Arrakis page is missing the dated reprint-price caveat")
    if "No verdict yet" in html_text:
        raise SystemExit("Arrakis page still says No verdict yet")
    h1 = html.unescape(re.search(r"<h1>(.*?)</h1>", html_text).group(1))
    want = next(x.get("seo_name") or x["name"] for x in data if x["slug"] == ARRAKIS_SLUG)
    if h1 != want or "Dune" not in h1:
        raise SystemExit(f"Arrakis H1 is {h1!r}, expected {want!r}")
    for banned in ("Draft — pending owner OK", "Proposed public wording", "pending owner", "awaiting owner"):
        if banned in html_text:
            raise SystemExit("draft label still public on Arrakis page: " + banned)
    needles = [
        "Wait: the eight legends are new-to-Magic and early post-ship singles asks for them have started appearing on TCGplayer",
        "the early post-ship singles asks on TCGplayer are volatile and several cards are still unpriced",
        "Buy only if you really like Dune; otherwise skip.",
        "The four reprints totaled $6.93",
        "The cheapest existing foils of the four reprints totaled $13.93",
        "Sold out at the Wizards Secret Lair store (checked Dec 5, 2026, product 1255784).",
        "That official-cart math no longer applies for new bundle orders.",
        "$179.96",
        "$4.97",
        "$159.97",
        "12:37 AM CT",
        "Emperor's Hutment",
        "sold out",
    ]
    missing = [n for n in needles if n not in html_text]
    if missing:
        raise SystemExit("Arrakis page is missing: " + "; ".join(missing))
    if "Buy if you need Darksteel Forge or Revel in Riches" in html_text:
        raise SystemExit("Arrakis Spice buy_guide still tells people to buy from Wizards")
    if "Balance of Power / Deserts of Arrakis" in html_text:
        raise SystemExit("Arrakis prices are still combined; split Balance of Power and Deserts of Arrakis")
    avails_by_name = {}
    for o in _page_ld(html_text):
        if o.get("@type") == "Product":
            for off in (o.get("offers") or []):
                if isinstance(off, dict) and off.get("name"):
                    avails_by_name[off["name"]] = off.get("availability")
    def avails(pred):
        return [v for k, v in avails_by_name.items() if pred(k)]
    spice_avails = avails(lambda k: "Spice" in k)
    if not spice_avails or any(a != "https://schema.org/SoldOut" for a in spice_avails):
        raise SystemExit("Spice Offer must be SoldOut, got " + repr(spice_avails))
    deserts = avails(lambda k: "Deserts of Arrakis" in k)
    if not deserts or any(a != "https://schema.org/SoldOut" for a in deserts):
        raise SystemExit("Deserts of Arrakis Offers must be SoldOut, got " + repr(deserts))
    bundle = avails(lambda k: "Everything Bundle" in k)
    if not bundle or any(a != "https://schema.org/SoldOut" for a in bundle):
        raise SystemExit("Everything Bundle Offer must be SoldOut, got " + repr(bundle))
    bop = avails(lambda k: "Balance of Power" in k)
    if not bop or any(a != "https://schema.org/InStock" for a in bop):
        raise SystemExit("Balance of Power Offers must stay InStock, got " + repr(bop))


def _assert_doomsdrop_page(path):
    html_text = open(path).read()
    title = html.unescape(re.search(r"<title>(.*?)</title>", html_text).group(1))
    if title != "Marvel: Doomsdrop Secret Lair Release Date | MTG Drops":
        raise SystemExit("Doomsdrop title changed: " + title)
    desc = re.search(r'<meta name=description content="([^"]*)"', html_text).group(1)
    if not html.unescape(desc).startswith("Marvel: Doomsdrop Secret Lair release date: Dec 16, 2026. Doomsdrop is three Marvel Secret Lair drops"):
        raise SystemExit("Doomsdrop meta description changed: " + desc)
    needles = [
        "Quick answer (checked Dec 16, 2026)",
        "Doomsdrop release date and sale time",
        "What's in Doomsdrop",
        "How to buy Doomsdrop",
        "Will Doomsdrop arrive by Christmas?",
        "Official store buy buttons:",
        "Bundle savings",
        "secretlair.wizards.com/us/en/product/1253705",
        "Available now",
        "Christmas arrival is not confirmed",
        "When does the Doomsdrop Secret Lair come out?",
        "What time does Doomsdrop go on sale?",
        "What cards are in Doomsdrop?",
        "How much is the Doomsdrop Secret Lair?",
        "Will Doomsdrop ship before Christmas?",
        "Is Doomsdrop a Doctor Doom Secret Lair?",
        "2127809953536548925",
        "secretlair.wizards.com/us/#doomsdrop",
        "A Sold out button means",
    ]
    missing = [n for n in needles if n not in html_text]
    if missing:
        raise SystemExit("Doomsdrop page is missing: " + "; ".join(missing))
    for banned in ("Buy on Amazon", "arrives by Christmas", "will arrive by Christmas", "9 a.m. PT"):
        if banned in html_text:
            raise SystemExit("Doomsdrop page has banned wording: " + banned)
    _assert_faq_match(html_text, "<h2>FAQ</h2>")

for r in data:
    sn = short_name(r); pu = f"{SITE_URL}/p/{r['slug']}.html"
    win = f"<p><b>Window:</b> {E(r['window'])}</p>" if r.get("window") else ""
    _cta_live = bool(r.get("store_cta_products")) and not store_cta_hold(r) and sl_bucket(r) != "up"
    if _cta_live:
        _b = sl_bucket(r)
        win = (f"<p><b>Sale:</b> {E(('On sale since ' if _b == 'now' else 'Went on sale ') + nice_date(r))}; {E(store_cta_summary(r))} at MagicSecretLair.com. "
               f"Stock per official product page buy button: {E(store_cta_detail(r))}.</p>")
    nau_intro = ""
    nau_body = ""
    sv_html = singles_value_html(r)
    prices = r.get("prices") or []
    ptab = ("<table><tr><th>Item</th><th>Price (USD)</th></tr>" + "".join(f"<tr><td>{E(p['label'])}</td><td>{fmt(p)}{' (sold out)' if p.get('sold_out') or (_cta_live and store_cta_of(r, p) == 'SOLD_OUT') else ''}</td></tr>" for p in prices) + "</table>") if prices else "<p>Price: TBA</p>"
    contents = ("<h2>What's inside</h2><ul>" + "".join(f"<li>{E(c)}</li>" for c in r["contents"]) + "</ul>") if r.get("contents") else ""
    if r.get("inside"):
        contents = "<h2>What's inside</h2>" + "".join(f"<h3>{E(h)}</h3><ul>" + "".join(f"<li>{E(i)}</li>" for i in items) + "</ul>" for h, items in r["inside"]) + (f'<p><small>Product contents per <a href="{E(r["inside_source"])}">Wizards of the Coast</a>.</small></p>' if r.get("inside_source") else "")
    fs = r.get("field_sources") or {}
    fsrc = ("<p><small>Sources by field: " + " · ".join(f'{E(k.replace("_", " "))}: <a href="{E(v)}">{E(urllib.parse.urlsplit(v).netloc)}</a>' for k, v in fs.items()) + "</small></p>") if fs else ""
    hubl = f'<p>See every drop on one page: <a href="{BASE}/secret-lair.html">Secret Lair drops: schedule, prices &amp; verdicts</a>.</p>' if r["type"] == "Secret Lair" else ""
    if r["slug"] in ("star-trek", "star-trek-commander"):
        hubl += f'<p>Planning your Star Trek buys? Read the <a href="{BASE}/guides/star-trek-mtg-release-guide.html">MTG Star Trek release guide</a>: every product, MSRP, Commander deck and key date.</p>'
        hubl += (f'<p>A dated per-SKU Wait/Skip table of US street prices (checked Nov 9, 2026) is on the '
                 f'<a href="{BASE}/guides/star-trek-mtg-release-guide.html#per-sku-wait-skip">Star Trek release guide</a>. '
                 'The set and Commander verdicts on this page are unchanged.</p>')
    if r["slug"] == "nauctis-the-sunken-realm":
        hubl += f'<p>Pricing the four Commander decks? See the <a href="{BASE}/p/nauctis-commander.html#nauctis-precons-on-amazon">Nauctis precons MSRP vs Amazon price table</a>.</p>'
    if r["slug"] in ("nauctis-the-sunken-realm", "nauctis-commander"):
        hubl += f'<p>Deciding what to preorder? Read the <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Nauctis: The Sunken Realm release guide</a>: key dates, every MSRP, the Commander decks and our early preorder call.</p>'
    if r["slug"] == KAMIGAWA_CMD_SLUG:
        hubl += f'<p>Tracking the main set? See <a href="{BASE}/p/{KAMIGAWA_SLUG}.html">Kamigawa: Titanbreach</a> (Jun 4, 2027) or the full <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.</p>'
    facts = ("<h2>Key facts</h2><ul>" + "".join(f"<li>{E(f)}</li>" for f in r["facts"]) + "</ul>") if r.get("facts") else ""
    if r["slug"] == "mood-swings-1st-edition":
        tinfo = "<h2>Is Mood Swings a Magic Secret Lair drop?</h2><p>No. Mood Swings is a Mark Rosewater prototype trading card game sold in the Secret Lair Chaos Vault. It is not a Magic: The Gathering Secret Lair drop and contains no Magic cards.</p>"
    else:
        ti = TYPE_INFO.get(r["type"]); tinfo = f"<h2>{E(ti[0])}</h2><p>{E(ti[1])}</p>" if ti else ""
    howto = f"<h2>{HOWTO[0]}</h2><p>{E(HOWTO[1])}</p>" if not r.get("placeholder") and not released(r) and r["slug"] != "spider-mania-commander" else ""
    rel = related(r)
    relhtml = "<h2>Related releases</h2><ul>" + "".join(f'<li><a href="{BASE}/p/{x["slug"]}.html">{E(display_name(x))}</a> — {nice_date(x)}</li>' for x in rel) + "</ul>"
    _sl_sale = r["type"] == "Secret Lair" and not r.get("retail")  # a Secret Lair date is a sale date, not a release/ship date
    faq = [(tense(r, f"When does {sn} release?", f"When did {sn} go on sale?" if _sl_sale else f"When did {sn} release?"), (f"{r['window']} ({r['status']})." if r.get("window") and nice_date(r) in r["window"] else tense(r, "", "Went on sale " if _sl_sale else "Released ") + f"{nice_date(r)} ({r['status']})." + (f" {r['window']}." if r.get("window") else "")) if dated(r) else f"The release date is TBA ({r['status']})." + (f" {r['window']}." if r.get("window") else "")),
           (f"How much does {sn} cost?", "; ".join(f"{p['label']}: {fmt(p)}" + (" (sold out)" if p.get("sold_out") else "") for p in prices) + "." if prices else "Pricing has not been announced yet (TBA)."),
           (f"Should I buy {sn}?", r["note"])]
    if r.get("contents"): faq.append((f"What's in {sn}?", "; ".join(r["contents"]) + "."))
    if r.get("prerelease_verdict"): faq.append((f"Should I buy a {sn} prerelease kit?", r["prerelease_verdict"]))
    if r["slug"] == "countdown-kit-marvels-history-of-heroes":
        faq.append(("Is there a cheaper alternative to the Marvel Countdown Kit?",
                    "Yes. A do-it-yourself calendar from a Marvel Super Heroes Play Booster box (30 packs) uses the same theme: wrap 24 packs and keep six spare. TabletopMeta's advent calendar guide listed that box at about $98 on TCGplayer on Nov 16, 2026, compared with the official kit's $199.99 launch price. The official kit is sold out at MagicSecretLair.com as of Nov 9, 2026; box prices change, so check current listings."))
    if r["slug"] == "star-trek-commander":
        faq.append(("May Star Trek Commander decks arrive after Nov 13?",
                    "Yes, in some regions. Per Wizards' Nov 5, 2026 update, North American Commander decks may ship or arrive after the Nov 13 tabletop release. English decks in Europe may also arrive after Nov 13; French and German decks may arrive after Prerelease. Check your retailer or preorder ship date."))
    if r["type"] == "Commander Precon":
        faq.append(("Is Commander also called EDH?", "Yes. Commander is also called EDH."))
    lead_html = mid_html = ""
    deepen_html = ""
    if r["slug"] == "nauctis-commander":
        nau_intro, nau_body, nau_faqs = nauctis_precons_deepen()
        contents = ""  # Regular vs Premium table and per-deck contents live in the guide block
        faq.extend(nau_faqs)
    phasers_ld = []
    if r["slug"] == PHASERS_SLUG:
        deepen_html, extra_faqs, itemlists = set_phasers_deepen()
        shown = [(q, E(a)) for q, a in faq] + extra_faqs
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in shown)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in shown]}] + itemlists
    elif r["slug"] == EL_SLUG:
        deepen_html, extra_faqs, itemlists = extra_life_deepen()
        shown = [(q, E(a)) for q, a in faq] + extra_faqs
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in shown)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in shown]}] + itemlists
    elif r["slug"] == "zeta-set-rerelease":
        lead_html, mid_html, deepen_html, shown = zeta_expand(r)
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in shown)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in shown]}]
    elif r["slug"] == CORN_SLUG:
        lead_html, mid_html, shown = corn_maze_expand(r, faq)
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in shown)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in shown]}]
    elif r["slug"] == "spider-mania-commander":
        lead_html, mid_html, deepen_html, shown = spider_mania_expand(r)
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in shown)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in shown]}]
    elif r["slug"] == DOOMSDROP_SLUG:
        lead_html, mid_html, deepen_html, shown = doomsdrop_expand(r)
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in shown)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in shown]}]
    elif r["slug"] == STAR_WARS_SLUG:
        lead_html, mid_html, deepen_html, shown = star_wars_expand(r)
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in shown)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in shown]}]
    elif r["slug"] == KAMIGAWA_SLUG:
        lead_html, mid_html, deepen_html, shown = kamigawa_titanbreach_expand(r)
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in shown)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in shown]}]
    elif r["slug"] == KAMIGAWA_CMD_SLUG:
        lead_html, mid_html, deepen_html, shown = kamigawa_titanbreach_commander_expand(r)
        howto = (
            f"<h2>How to pre-order Kamigawa: Titanbreach Commander decks</h2>"
            f"<p>Wizards has not announced official SKUs, MSRP, or a preview schedule for the June 4, 2027 Kamigawa: Titanbreach Commander decks yet (checked {KAMIGAWA_CMD_CHECKED}). "
            f"Local game stores, Amazon, and TCGplayer sellers typically open reliable Commander precon preorders closer to preview season once Wizards publishes deck names and MSRPs. "
            f"Early placeholder listings before MSRP is public often run above retail, so waiting for official pricing and decklists protects you from overpaying or buying blind.</p>")
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in shown)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in shown]}]
    elif r["slug"] == ARRAKIS_SLUG:
        deepen_html = arrakis_deepen()
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{E(a)}</p>" for q, a in faq)
        phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in faq]}]
    else:
        faqhtml = "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{E(a)}</p>" for q, a in faq)
        if r["type"] == "Commander Precon" or r["slug"] == "countdown-kit-marvels-history-of-heroes":
            phasers_ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in faq]}]
    pre_html = f'<h3>Prerelease kits</h3><p><span class=t>Buy / Wait / Skip</span> {E(r["prerelease_verdict"])}</p>' if r.get("prerelease_verdict") else ""
    # Product snippet markup only (Google: "Product snippets: for product pages where people can't directly purchase the product").
    # MTG Drops sells nothing, so no offer may name us or our page as the place to buy: each Offer is the publisher's
    # (Wizards of the Coast) official price. Secret Lair offers name seller = Wizards and Wizards' own store url (Wizards sells
    # those directly); retail offers are the MSRP with no seller (game stores and other retailers sell them) and no url.
    # That keeps us out of merchant listings (no shippingDetails/hasMerchantReturnPolicy to claim) without inventing anything.
    # No review/aggregateRating: we have none, and Google only needs one of offers/review/aggregateRating.
    card = None if r.get("placeholder") else pcard(r)
    prod = {"@context": "https://schema.org", "@type": "Product", "name": r["name"], "url": pu, "image": r.get("image") or (list(card) if card else OG_IMAGE), "category": r["type"], "brand": {"@type": "Brand", "name": "Wizards of the Coast"}, "description": trim(r["note"], 300)}
    if dated(r): prod["releaseDate"] = r["release_date"]
    offers = [p for p in prices if p.get("offer", True)]
    sl_direct = r["type"] == "Secret Lair" and not r.get("retail")  # sold by Wizards itself at MagicSecretLair.com for a limited window (retail-only products such as the Secret Lair Bundle use the retail MSRP offer)
    if sl_direct:
        b = sl_bucket(r)  # same rule the hub page uses for on sale now / upcoming / ended
        avail = {"now": "https://schema.org/InStock", "past": "https://schema.org/Discontinued"}.get(b, "https://schema.org/OutOfStock")  # not on sale yet: no preorders
        odesc = "Official Wizards of the Coast price at MagicSecretLair.com (limited-time sale). MTG Drops does not sell this product."
    else:
        avail = "https://schema.org/InStock" if released(r) else "https://schema.org/PreOrder"
        odesc = "Wizards of the Coast MSRP; sold by game stores and other retailers. MTG Drops does not sell this product."
    # Stock flags from releases.json (sourced in field_sources / notes): sold out at the official store, or delayed after its
    # announced date (still orderable ahead of arrival, so PreOrder: it is not on shelves yet).
    if r.get("sold_out"): avail = "https://schema.org/SoldOut"
    elif r.get("delayed"): avail = "https://schema.org/PreOrder"
    elif r.get("store_offer") == "PreOrder" and sl_bucket(r) == "now":
        # Official store Offer is PreOrder (sale is open; ships later). Set only after
        # confirming store JSON-LD Offer = PreOrder and CTA is not SOLD_OUT (stock-check-rules.md).
        # Once the sale has ended, keep the bucket availability (Discontinued) or SoldOut.
        avail = "https://schema.org/PreOrder"
    if offers:
        def offer(p):
            o_avail = "https://schema.org/SoldOut" if p.get("sold_out") else avail
            _cta = store_cta_of(r, p) if sl_direct else None
            if _cta: o_avail = STORE_CTA_SCHEMA[_cta]  # official product page buy-button state (stock-check-rules.md)
            o = {"@type": "Offer", "name": p["label"], "price": f"{p['usd']:.2f}", "priceCurrency": p.get("currency", "USD"), "availability": o_avail, "description": odesc}
            if sl_direct:  # Wizards really is the seller (MagicSecretLair.com); retail MSRPs name no seller, since stores sell those
                o["seller"] = {"@type": "Organization", "name": "Wizards of the Coast", "url": "https://company.wizards.com/en"}; o["url"] = p.get("url") or SL_STORE
            if sl_direct and dated(r) and r["release_date"] > today and not r.get("store_cta_products"): o["availabilityStarts"] = r["release_date"]
            if r.get("sale_end"):
                if dated(r) and r["release_date"] <= r["sale_end"][:10]: o["validFrom"] = r["release_date"]
                o["priceValidUntil"] = r["sale_end"][:10]
            return o
        prod["offers"] = [offer(p) for p in offers]
        prod["@id"] = pu + "#product"
        main_ld = [{"@context": "https://schema.org", "@type": "WebPage", "@id": pu + "#page", "name": title_for(r), "url": pu, "dateModified": PD, "isPartOf": {"@id": f"{SITE_URL}/#website"}, "mainEntity": {"@id": pu + "#product"}}, prod]
    else:
        main_ld = [{"@context": "https://schema.org", "@type": "WebPage", "@id": pu + "#page", "name": title_for(r), "url": pu, "description": trim(r["note"], 300), "dateModified": PD, "isPartOf": {"@id": f"{SITE_URL}/#website"}, "about": {"@type": "Thing", "name": r["name"]}}]
    # Only Secret Lair has a hub page; other types get a 2-item trail (no fake middle crumb pointing back at the home page).
    bc_items = [("MTG Drops", f"{SITE_URL}/")] + ([("Secret Lair", f"{SITE_URL}/secret-lair.html")] if r["type"] == "Secret Lair" else []) + [(r["name"], pu)]
    bc = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": i+1, "name": n, "item": u} for i, (n, u) in enumerate(bc_items)]}
    # Same reverse-link rule as the 2027 schedule: one paragraph on the product page, guide title as the anchor.
    Y27_PRICE_BRIDGE = {"nauctis-the-sunken-realm", "nauctis-commander", "marvel-darkhold-destiny", "kamigawa-titanbreach-commander"}
    if r["release_date"][:4] == "2027":
        y27 = f'<p>Every 2027 set and Commander deck: <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.</p>'
        if r["slug"] == "nauctis-the-sunken-realm":
            y27 += f'<p>See <a href="{BASE}/guides/mtg-2027-release-schedule.html#january-2027">January 2027 MTG releases and preorders</a> for the prerelease week and the monthly preorder checklist.</p>'
        if r["slug"] in Y27_PRICE_BRIDGE:
            y27 += (f'<p>Comparing 2027 preorder prices? See our <a href="{BASE}/guides/mtg-2027-release-schedule.html#preorder-prices">2027 MTG preorder prices table</a> '
                    "(Wizards MSRPs and our dated Amazon checks).</p>")
    elif dated(r) and "2026-10-01" <= r["release_date"] <= "2026-12-31":
        y27 = f'<p>Every MTG product releasing fall/holiday 2026: <a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html">every MTG product releasing this fall/holiday 2026</a>.</p>'
        if r["slug"] == "countdown-kit-marvels-history-of-heroes":
            y27 += (f'<p><a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html#black-friday-2026">Black Friday 2026: buy now or wait</a>. '
                    "Secret Lair drops are not discounted at MagicSecretLair.com. This kit sold out at the official store as of Nov 9, 2026.</p>")
            y27 += (f'<p>A cheaper do-it-yourself option is a <a href="{E(tcg("Marvel Super Heroes Play Booster Box"))}" rel="sponsored nofollow">Marvel Super Heroes Play Booster box</a> (30 packs, same Marvel theme): wrap 24 packs as a calendar and keep six spare. '
                    '<a href="https://www.tabletopmeta.com/blog/magic-the-gathering-advent-calendar">TabletopMeta advent calendar guide</a> '
                    "listed that box at about $98 on TCGplayer on Nov 16, 2026, versus the kit's $199.99 launch price. Box prices move; check current listings.</p>")
    else:
        y27 = ""
    crumbs = f'<nav class=bc aria-label=Breadcrumb><a href="{BASE}/">MTG Drops</a> › {(f'<a href="{BASE}/secret-lair.html">Secret Lair</a>' if r["type"] == "Secret Lair" else E(r["type"]))} › {E(sn)}</nav>{hubl}'
    desc = r.get("meta_desc") or f"{sn} release date: {nice_date(r)}. " + r["note"]
    # Nauctis Commander: the 4-deck bundle ASIN is currently unavailable, so the main
    # button jumps to the in-page Amazon status table instead of a dead /dp/ link.
    cta_btn = amz_btn(r, href="#nauctis-precons-on-amazon") if r["slug"] == "nauctis-commander" else amz_btn(r)
    rel_meta = "Not announced (leaked Dec 4, 2026 date passed)" if r["slug"] == "spider-mania-commander" else f'{nice_date(r)} ({E(r["status"])})'
    page(title_for(r), desc,
         f'{crumbs}<span class=t>{E(r["type"])}</span><h1>{E(display_name(r))}</h1><p><b>Release:</b> {rel_meta}{f" · <b>Prerelease:</b> {E(r['prerelease'])}" if r.get("prerelease") else ""}{" · <b>Sold out</b> at the official store" if r.get("sold_out") else ""}{" · <b>Delayed</b>: stock may arrive after this date" if r.get("delayed") else ""}</p>{win}{nau_intro}{lead_html}<h2>Price</h2>{ptab}{sv_html}{contents}{facts}{nau_body}{mid_html}<h2>Buy or skip?</h2><p>{E(r["note"])}{(" " + E(r["buy_guide_intro"])) if r.get("buy_guide_intro") else ""}</p>{("<ul>" + "".join(f"<li><b>{E(k)}:</b> {E(v)}</li>" for k, v in r["buy_guide"]) + "</ul>") if r.get("buy_guide") else ""}{pre_html}{f"<p><i>{E(r['preorder_call'])}</i></p>" if r.get("preorder_call") else ""}{("<p>Other Commander decks coming in 2027: " + ", ".join(plink(x, x["name"]) + f" ({nice_date(x)})" for x in h_cmd27 if x is not r) + ".</p>") if r.get("preorder_call") and r in h_cmd27 else ""}{deepen_html}<p><a href="{tcg(r.get("tcg_query") or r["name"])}" rel="sponsored nofollow">Check prices on TCGplayer</a></p>{cta_btn}<p class=disc><small>{DISCLOSURE_HTML}</small></p>{tinfo}{howto}{relhtml}{y27}{faqhtml}<p><small>Source: <a href="{E(r["source"])}">{"Wizards of the Coast" if r["source"] == NAU_COLLECTING else E(r["source"])}</a></small></p>{fsrc}{checked(r, with_sources=False)}<p><small>Last updated: {tdate()}</small></p>{FORM}',
         f"p/{r['slug']}.html", main_ld + phasers_ld + [bc], noindex=bool(r.get("placeholder")), og=(card[1], 1200, 630) if card else None)
    if r["slug"] == PHASERS_SLUG: _assert_phasers_page(os.path.join("dist", f"p/{r['slug']}.html"))
    if r["slug"] == EL_SLUG: _assert_extra_life_page(os.path.join("dist", f"p/{r['slug']}.html"))
    if r["slug"] == ARRAKIS_SLUG: _assert_arrakis_page(os.path.join("dist", f"p/{r['slug']}.html"))
    if r["slug"] == DOOMSDROP_SLUG: _assert_doomsdrop_page(os.path.join("dist", f"p/{r['slug']}.html"))
    if r["slug"] == "spider-mania-commander":
        _spm_html = open(os.path.join("dist", f"p/{r['slug']}.html")).read()
        if "passed with no official announcement or release" not in _spm_html:
            raise SystemExit("spider-mania-commander is missing the Dec 4 date-passed line")
        if "Do not expect it in stores on Dec 4" in _spm_html:
            raise SystemExit("spider-mania-commander still treats Dec 4 as a future store date")
        if "Wait for an official reveal" not in _spm_html:
            raise SystemExit("spider-mania-commander verdict must stay Wait")
    if r["slug"] == "countdown-kit-marvels-history-of-heroes":
        _kit_html = open(os.path.join("dist", f"p/{r['slug']}.html")).read()
        if "#black-friday-2026" not in _kit_html or "Black Friday 2026: buy now or wait" not in _kit_html:
            raise SystemExit("Countdown Kit page is missing the Black Friday deep link")
        if "do-it-yourself" not in _kit_html: raise SystemExit("Countdown Kit page is missing the DIY alternative")
        if "about $98" not in _kit_html: raise SystemExit("Countdown Kit DIY is missing the sourced Nov 16 price")
        if "magic-the-gathering-advent-calendar" not in _kit_html: raise SystemExit("Countdown Kit DIY must cite TabletopMeta")
        _assert_faq_match(_kit_html, "<h2>FAQ</h2>")
    if r["type"] == "Commander Precon" and not r.get("placeholder"):
        _cmd_html = open(os.path.join("dist", f"p/{r['slug']}.html")).read()
        if "also called EDH" not in _cmd_html: raise SystemExit(r["slug"] + " is missing the Commander/EDH note")
        _cmd_faq = dict(_assert_faq_match(_cmd_html, "<h2>FAQ</h2>"))
        if "Is Commander also called EDH?" not in _cmd_faq: raise SystemExit(r["slug"] + " FAQ is missing the EDH question")
        _cmd_title = html.unescape(re.search(r"<title>(.*?)</title>", _cmd_html).group(1))
        if len(_cmd_title) > 60: raise SystemExit(r["slug"] + f" title too long ({len(_cmd_title)}): " + _cmd_title)
        if "Decklist" not in _cmd_title or "Value" not in _cmd_title or "Verdict" not in _cmd_title:
            raise SystemExit(r["slug"] + " title is missing the Decklist, Value, and Verdict pattern: " + _cmd_title)
        if "Singles value vs box" not in _cmd_html:
            raise SystemExit(r["slug"] + " is missing the singles value vs box line")
        if r["slug"] == "nauctis-commander":
            for needle in ("Wait for lists", "Captain Hanno Corolean", "The Noble Serpent", "Shredmouth", "Gallorte",
                           "Merfolk Regiment", "Terrors of the Abyss", "Blood in the Water", "Seal the Deal",
                           "Nauticus", "Nauctus", "B0HNRGNYK5", "B0HNRT8VVZ", "B0HNRWLLSX", "B0HNR4L1NY", "B0HNTSD5DQ",
                           "tag=mtgdrops-20", "What are the 4 Nauctis precons?",
                           "Nauctis precons on Amazon", "$59.99", "currently unavailable, with no price",
                           "Is there a Nauctis Commander deck bundle?", "Amazon, " + nice_iso(NAU_PRECON_CHECKED), "When is the Nauctis prerelease?"):
                if needle not in _cmd_html:
                    raise SystemExit("nauctis-commander is missing: " + needle)
            if "Zekes" in _cmd_html:
                raise SystemExit("nauctis-commander must not invent unlisted commanders")
            _amz = re.search(r'<a class=amz href="([^"]*)"', _cmd_html)
            if not _amz or _amz.group(1) != "#nauctis-precons-on-amazon":
                raise SystemExit("nauctis-commander main Amazon button must point at #nauctis-precons-on-amazon, got " + repr(_amz.group(1) if _amz else None))
            if 'id="nauctis-precons-on-amazon"' not in _cmd_html:
                raise SystemExit("nauctis-commander is missing the Amazon table anchor id")
        if r["slug"] == "star-trek-commander":
            if "may ship or arrive after Nov 13" not in _cmd_html:
                raise SystemExit("Star Trek Commander page is missing the may-ship-late note")
            if "star-trek-product-delays-in-select-regions" not in _cmd_html:
                raise SystemExit("Star Trek Commander page must cite the Wizards Nov 5 delays article")
            if "May Star Trek Commander decks arrive after Nov 13?" not in _cmd_faq:
                raise SystemExit("Star Trek Commander FAQ is missing the may-ship-late question")
            avails = set()
            for o in _page_ld(_cmd_html):
                if o.get("@type") == "Product":
                    for off in (o.get("offers") or []):
                        if isinstance(off, dict) and off.get("availability"):
                            avails.add(off["availability"])
            if avails != {"https://schema.org/InStock"}:
                raise SystemExit("Star Trek Commander Offers must stay InStock, got " + repr(avails))
# ---- Secret Lair hub (/secret-lair.html): generated from releases.json, so data updates keep it current ----
SL_SHIP_SRC_HUB = "https://secretlair-support.wizards.com/hc/en-us/articles/5149533669652-Secret-Lair-Production-and-Shipping-Status"
SL_SRC = {"about": "https://secretlair.wizards.com/us/en/about-us",
          "faq": "https://secretlair-support.wizards.com/hc/en-us/articles/45369886769300-About-Secret-Lair-FAQ",
          "lpr": "https://magic.wizards.com/en/news/announcements/speeding-up-secret-lair-shipping",
          "queue": "https://magic.wizards.com/en/news/announcements/secret-lair-corn-maze-superdrop"}
sl = [r for r in data if r["type"] == "Secret Lair" and not r.get("placeholder")]
sl_now = sorted([r for r in sl if sl_bucket(r) == "now"], key=lambda r: r["release_date"], reverse=True)
sl_up = [r for r in sl if sl_bucket(r) == "up"]  # data is date-sorted; TBA sorts last
sl_past = sorted([r for r in sl if sl_bucket(r) == "past"], key=lambda r: r["release_date"], reverse=True)
def sl_price(r):
    ps = r.get("prices") or []
    if not ps: return "TBA"
    show = ps if any(p.get("sold_out") for p in ps) else ps[:3]
    return "; ".join(f"{p['label']} {fmt(p)}" + (" (sold out)" if p.get("sold_out") else "") for p in show) + ("; more options on the product page" if len(show) < len(ps) else "")
def sl_when(r):
    if not dated(r): return "Date TBA"
    if r.get("delayed"): return f"Delayed: was due {nice_date(r)}; Wizards says stock may arrive shortly after"
    if r.get("retail"): return f"Retail release {nice_date(r)} (game stores and online retailers, not a MagicSecretLair.com sale)"
    if r.get("sold_out") and sl_bucket(r) == "past": return f"Went on sale {nice_date(r)}; sold out"
    b = sl_bucket(r)
    base = ("On sale since " if b == "now" else "Went on sale " if b == "past" else "On sale ") + nice_date(r)
    if r.get("store_cta_products") and not store_cta_hold(r) and b != "up": return f"{base}; {store_cta_summary(r)}"
    return base
def sl_hub_note(r, n=240):
    """Short hub version of a drop note: keep the sentences that carry the verdict (Wait/Skip/Buy/verdict), else the first sentence. Long notes stay on /p/."""
    note = " ".join(r["note"].split())
    if len(note) <= n: return note
    sents = re.split(r"(?<=[.!?])\s+", note)
    keep = [x for x in sents if re.search(r"\b(wait|skip|buy|verdict|pass|sold out)\b", x, re.I)][:2] or sents[:1]
    out = " ".join(keep)
    return trim(out, n)
def sl_card(r):
    cont = trim("; ".join(r["contents"]), 110) if r.get("contents") else "Contents TBA"
    st = badges(r)
    return (f'<div class=card data-type="Secret Lair"><h3><a href="{BASE}/p/{r["slug"]}.html">{E(display_name(r))}</a>{st}</h3>'
            f'<p><b>Date:</b> {E(sl_when(r))}</p>' + (f'<p><b>Sale details:</b> {E(trim(r["window"], 170))}</p>' if r.get("window") else "") +
            f'<p><b>Price:</b> {E(sl_price(r))}</p><p><b>Contents:</b> {E(cont)}</p><p><b>Our verdict:</b> {E(sl_hub_note(r, n=450 if r["slug"] == ARRAKIS_SLUG else 240))}</p>'
            f'<p><a href="{BASE}/p/{r["slug"]}.html">{"Doomsdrop sale details, card list and sources" if r["slug"] == DOOMSDROP_SLUG else "Full details, card list and sources"} →</a></p>{checked(r)}</div>')
def sl_section(h, rs, empty):
    return f"<h2>{E(h)}</h2>" + ("".join(sl_card(r) for r in rs) if rs else f"<p>{E(empty)}</p>")
def names(rs): return "; ".join(f"{short_name(r)} (" + ("delayed, was due " if r.get("delayed") else "") + f"{nice_date(r) if dated(r) else 'date TBA'})" for r in rs)
sl_shown = [r for r in (h_sl, sl_after) if r]
sl_next_others = [r for r in sl_up if r not in sl_shown]
_sl_fs = {short_name(sl_after).lower(): sl_after["source"]} if sl_after else {}
def sl_history_table():
    rows = sorted([r for r in sl if dated(r) and r["release_date"][:4] == "2026"], key=lambda r: r["release_date"], reverse=True)
    def pr(r):
        ps = r.get("prices") or []
        if not ps: return "TBA"
        lo, hi = min(p["usd"] for p in ps), max(p["usd"] for p in ps)
        return f"${lo:,.2f}" if lo == hi else f"${lo:,.2f}–${hi:,.2f}"
    def st(r):
        if r.get("retail"): return "Retail release"
        if r.get("delayed"): return "Delayed"
        if r.get("sold_out"): return "Sold out"
        st = {"now": "On sale", "up": "Upcoming", "past": "Ended"}[sl_bucket(r)]
        if r.get("store_cta_products") and not store_cta_hold(r) and st != "Upcoming": return f"{st}; {store_cta_summary(r)}"
        return st
    body = "".join(f'<tr><td>{E(sl_date_label(r))}</td><td><a href="{BASE}/p/{r["slug"]}.html">{E(r.get("seo_name") or short_name(r))}</a></td><td>{E(pr(r))}</td><td>{E(st(r))}</td></tr>' for r in rows)
    return ('<h2 id="sale-history-2026">2026 Secret Lair sale history</h2>'
            '<p>Every dated Secret Lair sale on our calendar in 2026, newest first. Prices are the official Wizards launch prices from our data (lowest to highest option); status is as of the last check, and our verdicts are on each drop\'s page.</p>'
            f'<table><thead><tr><th>Date</th><th>Drop</th><th>Price</th><th>Status</th></tr></thead><tbody>{body}</tbody></table>')
SL_HUB_CHECKED = "Dec 30, 2026"  # Wizards news + announcements, official @MTGSecretLair X posts and Wizards' shipping-status page re-checked (guide routine, SEO & AEO brief 2026-12-30)
sl_next_block = (f'<h2 id="next-drop">Next Secret Lair drop ({"2027" if today >= "2027-01-01" else "Dec 2026 – 2027"})</h2><div class=card><p>{sl_next_copy(True)}</p>'
                 + f'<p><b>Upcoming 2027 Secret Lair drops:</b> No 2027 Secret Lair sale dates are announced yet (checked {SL_HUB_CHECKED} on Wizards news and official @MTGSecretLair; the last official @MTGSecretLair sale post was Doomsdrop on Dec 16, 2026). Get the first 2027 date by email (signup below) or in the <a href="{BASE}/secret-lair.ics">secret-lair.ics</a> calendar feed. For confirmed 2027 sets and Commander decks, see our <a href="{BASE}/guides/mtg-2027-release-schedule.html">2027 MTG release schedule</a>.</p>'
                 + (checked({"last_checked": sl_checked_date(sl_shown), "source": h_sl["source"], "field_sources": _sl_fs}) if h_sl else "")
                 + "</div>")
# ---- Hub ship-date tracker (refreshed Dec 21, 2026: SEO & AEO brief Rank 1 — "secret lair ship dates").
# US windows and statuses: Wizards' Secret Lair Production and Shipping Status page (page updated Dec 16, 2026; fetched Dec 21, 2026).
SL_SHIP_CHECKED = "2026-12-30"  # page still "Updated December 16, 2026"; windows/statuses unchanged on Dec 30 fetch
_slg = lambda slug: next((r for r in sl if r["slug"] == slug), None) or next((r for r in data if r["slug"] == slug), None)
_s_corn, _s_rfb, _s_kit, _s_ph = _slg("secret-lair-corn-maze-superdrop"), _slg("secret-lair-reality-fracture-bundle-bundles"), _slg("countdown-kit-marvels-history-of-heroes"), _slg("secret-lair-star-trek-set-phasers-superdrop")
_s_xl, _s_dune, _s_atl, _s_zeta, _s_doom = _slg("secret-lair-extra-life-rise-of-the-polygons"), _slg("secret-lair-my-arrakis-my-superdrop"), _slg("secret-lair-atlanta"), _slg("zeta-set-rerelease"), _slg("secret-lair-marvel-doomsdrop")
_s_ss, _s_dd = _slg("secret-lair-strange-school"), _slg("secret-lair-duality-distorted")
_s_xmas = today <= "2026-12-25"
_s_doom_tba = bool(_s_doom) and not _s_doom.get("prices")
_s_zeta_2h27 = bool(_s_zeta) and "2H 2027" in (_s_zeta.get("window") or "")
_SHIPPING_NOW = "Only if already shipped with tracking; orders not yet shipped will not arrive by Dec 25." if today >= "2026-12-21" else "Possible. Orders are already shipping, but the window is a range, so watch for your shipping email."
_s_rows = [
 # (drop html, sale date, Wizards' US ship window, US status, by Dec 25?)
 ((plink(_s_corn, "Jim Henson's Labyrinth (Corn Maze Superdrop)") + " (all three Labyrinth drops, plus Artist Series: Véronique Meignaud and the rest of the superdrop)") if _s_corn else None, "Oct 12, 2026", "Dec 15, 2026 – Mar 15, 2027", "Shipping", _SHIPPING_NOW),
 (plink(_s_doom, short_name(_s_doom)) if _s_doom else None, "Dec 16, 2026", "Dec 18, 2026 – Mar 18, 2027", "Shipping", _SHIPPING_NOW),
 (plink(_s_ph, short_name(_s_ph)) if _s_ph and "Dec 17, 2026 – Mar 17, 2027" in (_s_ph.get("window") or "") else None, "Nov 9, 2026", "Dec 17, 2026 – Mar 17, 2027", "Shipping", _SHIPPING_NOW),
 (plink(_s_dune, short_name(_s_dune)) if _s_dune else None, "Nov 30, 2026", "Dec 3, 2026 – Mar 3, 2027", "Shipping", _SHIPPING_NOW),
 (plink(_s_xl, short_name(_s_xl)) + " (preprinted stock)" if _s_xl else None, "Nov 16–29, 2026", "Dec 2, 2026 – Mar 2, 2027", "Shipping", _SHIPPING_NOW),
 (plink(_s_xl, short_name(_s_xl)) + " (preorder stock)" if _s_xl else None, "Nov 16–29, 2026", "Estimated Aug 2027", "In Production", "No."),
 (plink(_s_kit, short_name(_s_kit)) if _s_kit else None, "Nov 2, 2026", "Nov 4, 2026 – Feb 4, 2027", "Shipping", _SHIPPING_NOW),
 ((plink(_s_rfb, short_name(_s_rfb)) + (f" (incl. {plink(_s_ss, 'Strange School')} and {plink(_s_dd, 'Duality Distorted')})" if _s_ss and _s_dd else "")) if _s_rfb else None, "Oct 26, 2026", "Nov 19, 2026 – Feb 19, 2027", "Shipping", _SHIPPING_NOW),
 (plink(_s_atl, short_name(_s_atl)) if _s_atl else None, "Oct 19, 2026", "Oct 21, 2026 – Jan 21, 2027", "Shipping", _SHIPPING_NOW),
 (plink(_s_zeta, short_name(_s_zeta)) if _s_zeta_2h27 else None, "Dec 9, 2026 (24 hours)", "Estimated Aug 2027 – Nov 2027", "Pre-Production", "No."),
]
_s_rows = [x for x in _s_rows if x[0]]
_s_src = phasers_link(SL_SHIP_SRC_HUB, "Secret Lair Production and Shipping Status page")
sl_ship_html = (
  '<h2 id="ship-dates">When will my Secret Lair ship? (Production &amp; Shipping Schedule)</h2>'
  + checked({"last_checked": SL_SHIP_CHECKED, "source": SL_SHIP_SRC_HUB, "field_sources": {}})
  + f"<p>Wizards posts an estimated ship window for each Secret Lair sale on its {_s_src}. A window is the range when orders are expected to ship, not a delivery date. "
  "\"Shipping\" means orders are going out now. \"Preparing for Fulfillment\" means production is done and stock is being moved to the warehouse, so it hasn't shipped yet. "
  "US store windows below; the page was last updated by Wizards Dec 16, 2026, and we checked it Dec 30, 2026.</p>"
  + (f'<p><b>When does the Labyrinth Secret Lair ship?</b> Wizards lists US shipping for Jim Henson&#39;s Labyrinth (Corn Maze Superdrop) as <b>Shipping</b>, window Dec 15, 2026 – Mar 15, 2027; EU/UK orders are Preparing for Fulfillment, window Jan 19 – Apr 19, 2027 (checked {SL_HUB_CHECKED}).</p>' if _s_corn else "")
  + (f'<p><b>Christmas delivery cutoff (Dec 21, 2026):</b> Orders that have not already shipped with a tracking number will not arrive by Dec 25. Buying a gift? Do not count on either December drop — the Zeta Set (Dec 9) is estimated to ship Aug–Nov 2027, and Doomsdrop (Dec 16) ships Dec 18, 2026 – Mar 18, 2027. For what you can still get in time, see the <a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html#christmas-2026">Will it arrive by Christmas? table</a> in our fall/holiday guide.</p>' if _s_xmas else "")
  + "<table><thead><tr><th>Drop</th><th>Sale date</th><th>Wizards' US ship window</th><th>US status</th>" + ("<th>Arrives by Dec 25?</th>" if _s_xmas else "") + "</tr></thead><tbody>"
  + "".join(f"<tr><td>{d}</td><td>{E(sd)}</td><td>{E(w)}</td><td>{E(st)}</td>" + (f"<td><b>{E(x)}</b></td>" if _s_xmas else "") + "</tr>" for d, sd, w, st, x in _s_rows)
  + "</tbody></table>"
  + "<p><small>EU/UK windows are later for most drops; see the Wizards page. If a window changes, Wizards says it will update that page.</small></p>")
_doom_faq_stock = store_cta_summary(_s_doom) if _s_doom and _s_doom.get("store_cta_products") else "check MagicSecretLair.com for current stock"
sl_faq = [
 ("When does the Labyrinth Secret Lair ship?",
  f"The Jim Henson's Labyrinth drops (Fear Me, Love Me; Should You Need Us; Through the Labyrinth) were part of the {plink(_s_corn, 'Corn Maze Superdrop') if _s_corn else 'Corn Maze Superdrop'}, which went on sale Oct 12, 2026. Wizards lists the US store release as Dec 14, 2026 and expected US shipping as Dec 15, 2026 – Mar 15, 2027 (EU/UK: Jan 19 – Apr 19, 2027), with US status Shipping and EU/UK status Preparing for Fulfillment (page updated Dec 16, 2026; checked Dec 30, 2026). The same window covers Artist Series: Véronique Meignaud."),
 ("Where do I check the Secret Lair production and shipping schedule?",
  f"Check Wizards' {_s_src}, which lists an estimated ship window and order status for each sale. As of Dec 30, 2026 (page updated Dec 16, 2026), US orders for Jim Henson's Labyrinth / Corn Maze Superdrop (Dec 15, 2026 – Mar 15, 2027), Doomsdrop (Dec 18, 2026 – Mar 18, 2027), Set Phasers to Superdrop (Dec 17, 2026 – Mar 17, 2027), My Arrakis, My Superdrop (Dec 3, 2026 – Mar 3, 2027), Extra Life preprinted stock (Dec 2, 2026 – Mar 2, 2027), the Reality Fracture Bundle Bundles (Nov 19, 2026 – Feb 19, 2027) and the Marvel Countdown Kit (Nov 4, 2026 – Feb 4, 2027) are shipping. A window is an estimate of when orders ship, not a delivery date."),
] + ([
 ("When is the first Secret Lair drop of 2027?",
  f"Not announced yet. As of {SL_HUB_CHECKED}, neither Wizards news nor the official @MTGSecretLair account has posted a 2027 Secret Lair sale date; the last 2026 sale was Marvel: Doomsdrop on Dec 16, 2026. Subscribe to our secret-lair.ics feed or the weekly email to get the date when Wizards posts it."),
] if not h_sl else []) + [
 ("Has my Secret Lair shipped yet? (Labyrinth, Doomsdrop, Star Trek)",
  f"Check the order status Wizards lists for your sale; our <a href=\"{BASE}/secret-lair.html#ship-dates\">ship-date table</a> copies the US windows. As of {SL_HUB_CHECKED} (Wizards page updated Dec 16, 2026), US orders for Jim Henson's Labyrinth / Corn Maze Superdrop (Dec 15, 2026 – Mar 15, 2027), Doomsdrop (Dec 18, 2026 – Mar 18, 2027) and Set Phasers to Superdrop (Dec 17, 2026 – Mar 17, 2027) are Shipping, and the same drops are Preparing for Fulfillment for EU/UK stores. The Zeta Set 24-hour re-release is in Pre-Production, estimated to ship Aug – Nov 2027. Shipping means orders go out across the window, so yours may not have shipped yet."),
 ("Is Marvel: Doomsdrop still available to buy?",
  f"Partially. On MagicSecretLair.com US product pages ({_doom_faq_stock}), Bound by Fate non-foil and foil are still Available, while The Will of Doom, Squirrel Girl and all three bundles are Sold Out. See full card lists, prices and our verdict on the {plink(_s_doom, 'Marvel: Doomsdrop page') if _s_doom else 'Marvel: Doomsdrop page'}."),
 ("Why hasn't my Secret Lair shipped yet?",
  "Secret Lair orders ship in a window that often runs about three months, so some orders go out near the end of it. If your drop shows Preparing for Fulfillment on Wizards' shipping-status page, production is done but orders haven't started shipping. In Production means it is still being made. Check the page for your sale; Wizards says it updates it when dates change."),
 ("What is the next Secret Lair drop?",
  (f"No 2027 Secret Lair drop has been announced yet (checked {SL_HUB_CHECKED} on Wizards news and official @MTGSecretLair). " if not h_sl else "")
  + sl_next_copy(False)
  + (f" Also announced: {names(sl_next_others)}." if sl_next_others else "")
  + f" For confirmed 2027 sets and Commander decks, see our <a href=\"{BASE}/guides/mtg-2027-release-schedule.html\">2027 MTG release schedule</a>."),
 ("What Secret Lair drop is on sale now?",
  (f"Most recently opened: {names(sl_now)}. Limited print runs can sell out early, so check MagicSecretLair.com for current stock." if sl_now else "No Secret Lair sale has opened in the last few weeks on our calendar; see the Recent / ended section for the latest drops.")),
 ("How much do Secret Lair drops cost?",
  "Standard 2026 Secret Lair drops are $29.99 for the non-foil edition and $39.99 for the foil edition (per Wizards' Superdrop announcements). Superdrops also offer multi-drop bundles, and bigger products are priced individually, for example "
  + "; ".join(f"{short_name(r)} {fmt(r['prices'][0])}" for r in sl if r.get("prices") and r["prices"][0]["usd"] >= 80) + "."),
 ("Are Secret Lair drops print to demand?",
  "Mostly not any more. In January 2024 Wizards moved most of Secret Lair from print-to-demand to limited print runs that are printed before the sale, so orders ship faster but popular drops can sell out early. Wizards says some drops may still be print to demand for an ordering window."),
 ("What time do Secret Lair drops go on sale?",
  "Recent Secret Lair sales open at 9 a.m. PT on MagicSecretLair.com, with a pre-queue from 8 a.m. PT; customers in the pre-queue get a random spot in line when the sale starts. Adding a product to your cart does not reserve it."),
 ("What is the difference between foil and non-foil Secret Lair drops?",
  "Most drops come in a non-foil edition and a traditional foil edition (Wizards renamed its rainbow foil to traditional foil), usually $10 apart. Some products use special foils instead, such as the surge foils that can turn up in the Marvel Countdown Kit."),
]
sl_faq += phasers_hub_faqs()
sl_faq += extra_life_hub_faqs()
sl_intro = (f'<h2>What is Secret Lair and how do drops work?</h2>'
 f'<p>Secret Lair is Wizards of the Coast\'s direct-to-fan line of collectible Magic: The Gathering cards, sold at MagicSecretLair.com. '
 f'A drop is an exclusive, limited-time selection of usually 4 to 8 cards with new art or treatments, often a crossover with an artist or franchise, and most drops come in both foil and non-foil editions (<a href="{SL_SRC["about"]}">Secret Lair: About</a>). '
 f'Sales open at 9 a.m. PT, with a pre-queue from 8 a.m. PT (<a href="{SL_SRC["queue"]}">Wizards</a>). '
 f'Since 2024, most drops are limited print runs printed before the sale rather than print-to-demand, so popular drops can sell out before the sale ends; a few remain print-to-demand (<a href="{SL_SRC["lpr"]}">Wizards</a>, <a href="{SL_SRC["faq"]}">Secret Lair FAQ</a>). '
 f'Standard 2026 drops cost $29.99 non-foil or $39.99 traditional foil; Superdrops bundle several drops, and larger products such as Countdown Kits and Festival in a Box are priced on their own.</p>')
sl_list = sl_now + sl_up + sl_past
sl_url = f"{SITE_URL}/secret-lair.html"
# Title and H1 lead with the next drop so "next Secret Lair" answers name the sale. The schedule framing stays in the subtitle.
if h_sl:
    SL_TITLE = "Next Secret Lair Drop & 2026 Schedule | MTG Drops"
    SL_H1 = f"Next Secret Lair: {sl_display_head(h_sl)}"
    SL_DESC = f"Next Secret Lair: {sl_display_head(h_sl)}. Schedule of drops on sale now, upcoming and recent, with dates, prices and buy/skip verdicts."
    if len(SL_TITLE) > 60:
        raise SystemExit(f"hub title too long ({len(SL_TITLE)}): {SL_TITLE}")
    if short_name(h_sl) not in SL_H1 or short_name(h_sl) not in SL_DESC:
        raise SystemExit("hub H1 and description must keep the full short name")
else:
    SL_TITLE = "Next Secret Lair Drop & 2026 Schedule | MTG Drops"
    SL_H1 = "Secret Lair Drops: Schedule, Prices & Verdicts"
    SL_DESC = "Secret Lair release schedule: drops on sale now, upcoming Secret Lair drops and recent sales, with dates, prices, card lists and buy/skip verdicts."
    _cta_l = sl_cta_latest()
    if _cta_l:
        SL_DESC = f"{short_name(_cta_l)}: {'on sale since' if sl_bucket(_cta_l) == 'now' else 'went on sale'} {nice_iso(_cta_l['release_date'])[:-6]}; {store_cta_summary(_cta_l)}. Next drop TBA."
        if len(SL_DESC) > 160: SL_DESC = trim(SL_DESC, 160)
# Fair description of Secret Lair GG from its homepage (fetched 2026-11-09): drop and card database, calendar, BUY/TOSS-UP/SKIP vs sale price. No dig at their copy.
SL_GG = "https://secretlair.gg/"
sl_vs = (
 '<h2>MTG Drops vs Secret Lair GG</h2>'
 '<p>MTG Drops is a free Magic: The Gathering release calendar. It lists upcoming sets, Commander precons, Universes Beyond products and Secret Lair drops, each with a date, known prices and a short buy, wait or skip verdict. '
 f'You can subscribe every release (<a href="{BASE}/calendar.ics">calendar.ics</a>) or Secret Lair dates only (<a href="{BASE}/secret-lair.ics">secret-lair.ics</a>) in Google Calendar, Apple Calendar or Outlook. '
 'It is not a per-card price database, and it does not sell cards.</p>'
 f'<p><a href="{SL_GG}" rel=nofollow>Secret Lair GG</a> is a Secret Lair tracker. It keeps a database of drops and individual cards, a release calendar with countdowns, and BUY, TOSS-UP or SKIP calls that compare a drop\'s singles value with its sale price. It is built around Secret Lair, not the rest of the Magic release calendar.</p>'
 '<p>Use MTG Drops when you want the full release calendar, a buy/skip note and a calendar feed. Use Secret Lair GG when you want a Secret Lair card list and a singles-versus-price read on one drop. The two sites answer different questions. This page does not copy their price database. '
 'What each site covers was checked against the Secret Lair GG homepage on Nov 9, 2026.</p>')
sl_ld = [
 {"@context": "https://schema.org", "@type": "CollectionPage", "@id": sl_url + "#page", "name": SL_TITLE, "url": sl_url, "description": trim(SL_DESC, 300), "dateModified": PD, "isPartOf": {"@id": f"{SITE_URL}/#website"}, "publisher": {"@id": f"{SITE_URL}/#org"}},
 {"@context": "https://schema.org", "@type": "ItemList", "name": "Secret Lair drops: on sale now, upcoming and recent", "itemListOrder": "https://schema.org/ItemListUnordered", "numberOfItems": len(sl_list),
  "itemListElement": [{"@type": "ListItem", "position": i+1, "url": f"{SITE_URL}/p/{r['slug']}.html", "name": r["name"]} for i, r in enumerate(sl_list)]},
 {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
   {"@type": "ListItem", "position": 1, "name": "MTG Drops", "item": f"{SITE_URL}/"},
   {"@type": "ListItem", "position": 2, "name": "Secret Lair", "item": sl_url}]},
 {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in sl_faq]},
]
# Dated sealed-vs-singles blurb for sold-out drops (editorial; no Product/Review schema).
# Goblin Storm / Dandân comps are TabletopMeta market evidence (Nov 3, 2026); those drops are not in releases.json.
TTM_SL = "https://www.tabletopmeta.com/blog/mtg-secret-lair"
_ss = next((r for r in sl if r["slug"] == "secret-lair-strange-school"), None)
_dd = next((r for r in sl if r["slug"] == "secret-lair-duality-distorted"), None)
_atl = next((r for r in sl if r["slug"] == "secret-lair-atlanta"), None)
_bb = next((r for r in sl if r["slug"] == "secret-lair-reality-fracture-bundle-bundles"), None)
_sealed_links = []
if _ss: _sealed_links.append(plink(_ss, short_name(_ss)))
if _dd: _sealed_links.append(plink(_dd, short_name(_dd)))
if _atl: _sealed_links.append(plink(_atl, short_name(_atl)))
if _bb: _sealed_links.append(plink(_bb, short_name(_bb)))
sl_sealed_html = (
  '<h2 id="sealed-vs-singles">Sealed vs singles on sold-out drops</h2>'
  '<div class=card>'
  f'<p>Last checked Nov 3, 2026 · source <a href="{TTM_SL}" rel=nofollow>TabletopMeta Secret Lair guide</a>. '
  'Goblin Storm and Dandân are not on our calendar; we cite them only as sealed-versus-singles market evidence.</p>'
  '<p>TabletopMeta\'s Nov 3 comps: Goblin Storm about $492.76 sealed versus about $230 in singles; '
  'Dandân about $222 sealed versus about $70 to build from singles. Sealed resale often runs well above the cards you\'d actually play.</p>'
  '<p><b>Our call for sold-out drops we list</b>'
  + ((" (" + "; ".join(_sealed_links) + ")") if _sealed_links else "")
  + ': Wait — don\'t pay resale for the sealed drop; buy the singles you\'ll actually play. '
  'For the Reality Fracture Bundle Bundles package, Skip resale: it already cost more than buying the parts at list.</p>'
  '</div>'
)
page(SL_TITLE, SL_DESC,
     f'<nav class=bc aria-label=Breadcrumb><a href="{BASE}/">MTG Drops</a> › Secret Lair</nav><h1>{E(SL_H1)}</h1>'
     f'<p>Secret Lair 2026–2027 release schedule, live stock status, Wizards production and shipping dates, prices and buy-or-skip verdicts. Jump to the <a href="#next-drop">next drop &amp; 2027 status</a> or <a href="#ship-dates">production and shipping schedule</a>.</p>'
     f'<p class=about><small><b>About MTG Drops:</b> {E(ABOUT)}</small></p>'
     f'<p><b>Last updated:</b> {tdate()} · {len(sl_now)} on sale now · ' + (f'{len(sl_up)} upcoming' if sl_up else f'no 2027 drop announced yet (checked {SL_HUB_CHECKED})') + f' · {len(sl_past)} recent / ended</p>'
     + ('' if h_sl else f'<p><b>Next Secret Lair drop (checked {SL_HUB_CHECKED}):</b> none announced yet. Wizards news and the official @MTGSecretLair account have not posted a 2027 Secret Lair sale; the last 2026 drop was <a href="{BASE}/p/secret-lair-marvel-doomsdrop.html">Marvel: Doomsdrop</a> (Dec 16, 2026). Labyrinth orders: US Shipping, Dec 15, 2026 – Mar 15, 2027 (<a href="#ship-dates">ship dates</a>). Get the first 2027 date by email or the <a href="{BASE}/secret-lair.ics">secret-lair.ics</a> feed.</p>')
     + (sl_dated_line(h_sl) if h_sl else "")
     + (f'<p><b>Not a new drop:</b> Dec 14, 2026 is the US store release date for the <a href="{BASE}/p/secret-lair-corn-maze-superdrop.html">Corn Maze Superdrop</a> (including Artist Series: Veronique Meignaud), which went on sale Oct 12, 2026. Wizards expects US orders to ship Dec 15, 2026 – Mar 15, 2027, per its {phasers_link(PHASERS_SHIP, "Secret Lair shipping-status page")} (updated Nov 30, 2026; checked Dec 8, 2026). See <a href="#ship-dates">ship dates for every recent drop</a>.</p>' if today <= "2026-12-15" else "")
     + sl_next_block
     + sl_ship_html
     + sl_history_table()
     + f'<p><b>Secret Lair calendar feed:</b> {ics_link("secret-lair.ics")} Includes a timed sale (Nov 9, 9 AM PT) and a separate pre-queue (Nov 9, 8 AM PT) for Set Phasers to Superdrop; other drops stay all-day dates.</p>'
     + sl_intro + f'<p>Planning holiday buys? See <a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html">every MTG product releasing this fall/holiday 2026</a>, sets and Commander decks included.</p>'
     + sl_vs
     + sl_section("On sale now", sl_now, "No Secret Lair sale has opened in the last few weeks. See Upcoming below.")
     + sl_section("Upcoming Secret Lair drops", sl_up, f"No upcoming 2027 Secret Lair drops are announced yet (checked {SL_HUB_CHECKED}).")
     + sl_section("Recent / ended", sl_past, "Nothing here yet.")
     + sl_sealed_html
     + '<p><small>Drops opened more than ' + str(SL_ONSALE_DAYS) + ' days ago are listed as recent / ended unless an end date is known; limited print runs may sell out sooner or stay in stock longer, so check MagicSecretLair.com.</small></p>'
     + "<h2>Secret Lair FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{faq_visible(a)}</p>" for q, a in sl_faq)
     + f'<h2>Get new Secret Lair drops by email</h2><p>What\'s Dropping is our free weekly email: new Secret Lair announcements, sale dates and a buy-or-skip verdict for each drop.</p>{FORM}'
     + f'<p class=disc><small>{DISCLOSURE_HTML}</small></p><p><small>Last updated: {tdate()}</small></p>',
     "secret-lair.html", sl_ld)
_assert_phasers_hub("dist/secret-lair.html")
_assert_extra_life_hub("dist/secret-lair.html")
SL_LLMS = "".join(f"- [{r['name']}]({SITE_URL}/p/{r['slug']}.html): {lab}; {sl_when(r)}; price: {sl_price(r)}\n" for lab, rs in (("on sale now", sl_now), ("upcoming", sl_up), ("recent/ended", sl_past)) for r in rs)
SL_LLMS = f"Hub: [Secret Lair drops: schedule, prices & verdicts]({sl_url})\n" + SL_LLMS
# ---- Guides: generated from releases.json ----
VERDICT_LABEL = {"buy": "Buy", "wait": "Wait", "skip": "Skip", "mixed": "Mixed"}
def vtag(r):
    v = r.get("verdict")
    return f'<span class=t>Verdict: {VERDICT_LABEL.get(v, v)}</span> ' if v else '<span class=t>No verdict yet</span> '
def guide_item(r):
    ps = r.get("prices") or []
    price = "; ".join(f"{p['label']}: {fmt(p)}" + (" (sold out)" if p.get("sold_out") else "") for p in ps) if ps else "TBA"
    st = badges(r)
    return (f'<div class=card data-type="{E(r["type"])}"><span class=t>{E(r["type"])}</span>{st}<h3><a href="{BASE}/p/{r["slug"]}.html">{E(display_name(r))}</a></h3>'
            f'<p><b>Date:</b> {nice_date(r)}</p><p><b>Price:</b> {E(price)}</p><p>{vtag(r)}{E(r["note"])}</p>{amz_btn(r)}</div>')
G_SLUG = "guides/mtg-releases-fall-holiday-2026.html"; g_url = url(G_SLUG)
G_TITLE = "MTG Releases Oct–Dec 2026 & Holiday Gift Guide | MTG Drops"
G_H1 = "Every MTG Product Releasing This Fall/Holiday 2026"
G_PUBLISHED = "2026-10-17"
G_MONTHS = ["2026-10", "2026-11", "2026-12"]
g_items = [r for r in public if r["release_date"][:7] in G_MONTHS]
g_tba = [r for r in public if not dated(r) and r.get("announced_year") != 2027]  # 2027 date-TBA announcements belong on the 2027 guide, not the fall/holiday guide
g_gifts = [r for r in g_items if r.get("verdict") == "buy" and r.get("gift_for")]
def g_month_name(m): return f"{['January','February','March','April','May','June','July','August','September','October','November','December'][int(m[5:])-1]} {m[:4]}"
G_LEAD_MONTH = g_lead_month()
G_LEAD_IS_DEC = G_LEAD_MONTH == "2026-12"
G_BF_PASSED = chicago_today() > datetime.date(2026, 11, 27)
g_by = {m: [r for r in g_items if r["release_date"][:7] == m] for m in G_MONTHS}
def g_names(rs): return "; ".join(f"{short_name(r)} ({nice_date(r)}" + ("" if r["status"] == "confirmed" else f", {r['status']}") + (f", from {fmt(min(r['prices'], key=lambda p: p['usd']))}" if r.get("prices") else "") + ")" for r in rs)
nxt_set = next((r for r in public if dated(r) and r["release_date"] > "2026-12-31" and r["type"] in ("Main Set", "Universes Beyond")), None)
# ---- November 2026 buy/preorder section (fall guide, under the intro). Every price, date and verdict comes from releases.json;
# a curated one-line "why" is used only while the entry's verdict is still the one it was written for, otherwise the entry's own note shows.
G_NOV_CHECKED = "2026-10-31"
G_NOV_ID = "november-2026"
def g_r(slug): return next(r for r in data if r["slug"] == slug)
nv_kit, nv_ph, nv_st, nv_cmd = g_r("countdown-kit-marvels-history-of-heroes"), g_r("secret-lair-star-trek-set-phasers-superdrop"), g_r("star-trek"), g_r("star-trek-commander")
def nv_label(r, expected, special):
    v = r.get("verdict")
    return special if v == expected else (VERDICT_LABEL.get(v, v) if v else "No verdict yet")
def nv_why(r, expected, why): return why if r.get("verdict") == expected else r["note"]
def nv_prices(r, labels=None): return "; ".join(f"{p['label']}: {fmt(p)}" + (" (sold out)" if p.get("sold_out") else "") for p in (r.get("prices") or []) if not labels or p["label"] in labels) or "TBA"
_bmu = next((b for a, b in (nv_st.get("buy_guide") or []) if a.startswith("Bundles")), "")
_bmu_usd = re.findall(r"\$(\d+\.\d\d) MSRP \(8 Play Boosters", _bmu)
nv_st_price = nv_prices(nv_st) + (f"; Beam Me Up Bundle: ${_bmu_usd[0]}" if _bmu_usd else "")
nv_pre_link = f'<a href="{BASE}/guides/star-trek-mtg-release-guide.html#prerelease-kits">Star Trek prerelease</a>'
nv_rows = [
 ("Nov 2", plink(nv_kit, nv_kit["name"]), nv_prices(nv_kit), nv_label(nv_kit, "wait", "Wait unless you're a Marvel collector"),
  nv_why(nv_kit, "wait", "30 Marvel-art cards, mostly reprints plus 2 early Darkhold Destiny uncommons, about $6.67 a card. The $199.99 limited-quantity sale at MagicSecretLair.com opened Nov 2 at 9 AM PT; the official store CTA is sold out as of Nov 9, 2026 (shipping began Nov 4). Price out the singles you'd actually play.")),
 ("Nov 6–12", nv_pre_link + " (local game stores)", "Set by each store", ("Buy for the event; Wait if you only want cards; Skip as speculation" if nv_st.get("prerelease_verdict") else "No verdict yet"),
  ("Each Prerelease Pack is 6 Play Boosters, 1 traditional foil rare or mythic rare, a deck box and a spindown; Play Boosters hit stores Nov 13 at $6.99 MSRP." if nv_st.get("prerelease_verdict") else "Prerelease events at local game stores; see the Star Trek guide.")),
 ("Nov 9", plink(nv_ph, nv_ph["name"]), "About $30 non-foil / $40 foil per drop" if nv_ph.get("prices") else "TBA", nv_label(nv_ph, "buy", "Buy if you really like Star Trek; otherwise Skip"),
  nv_why(nv_ph, "buy", "6 Star Trek drops (5 revealed so far), 9 AM PT / 12 PM ET at MagicSecretLair.com: fan-collectible and theme play, not a speculative pickup. Dec 16, 2026 is the Set Phasers US release and ship date, not a new Set Phasers sale (Marvel: Doomsdrop is a separate drop that day); Wizards expects US orders to ship Dec 17, 2026 – Mar 17, 2027.")),
 ("Nov 13", plink(nv_st, nv_st["name"]) + " (Play Boosters, Collector Boosters, Bundle, Beam Me Up Bundle)", nv_st_price, nv_label(nv_st, "buy", "Buy (Play Boosters / Bundle); Collector Boosters only for chase cards"),
  nv_why(nv_st, "buy", "For drafting and Trek fans; skip sealed speculation. Collector Boosters and both Bundles may arrive after Nov 13 in Europe or Asia-Pacific.")),
 ("Nov 13", plink(nv_cmd, "Star Trek Commander Decks"), nv_prices(nv_cmd), nv_label(nv_cmd, "buy", "Buy regular decks; Skip Collector's Editions at markup"),
  nv_why(nv_cmd, "buy", "Regular decks preorder near MSRP and Collector's Editions well above it (NerdSnack). Per Wizards' Nov 5, 2026 update, North American decks may ship or arrive after Nov 13: check your retailer or preorder ship date.")),
]
nv_left = [(r, t) for r, t in (
 (g_r("secret-lair-chaos-vault-reality-fracture"), "retail release Oct 23, delayed globally per Wizards (Oct 19). Wait for stock at the $89.99 MSRP; pre-release retailer listings ran $159.99–$189.99."),
 (g_r("secret-lair-atlanta"), "sold out at the official store ($249.99). Wait: don't overpay on resale (eBay listings over $450, per MTG Rocks)."),
 (g_r("mystery-booster-commander-edition"), "only sold inside Festival in a Box: Atlanta 2026, now sold out. Wait: MTG Rocks expects it to return with future MagicCon Festival in a Box releases, so don't pay resale."),
 (g_r("secret-lair-strange-school"), "sold out on launch day (Oct 26). Wait: don't pay resale for the sealed drop; buy the singles you'll actually play."),
 (g_r("secret-lair-duality-distorted"), "sold out on launch day (Oct 26). Wait: don't pay resale for the sealed drop; buy the singles you'll actually play."),
) if r.get("verdict") == "wait"]
_corn = g_r("secret-lair-corn-maze-superdrop"); _bb = g_r("secret-lair-reality-fracture-bundle-bundles"); _spm = g_r("spider-mania-commander")
_ce_name = "Star Trek Collector's Edition Commander decks"
nv_dont = [f"{plink(nv_cmd, _ce_name)} above their {fmt(nv_cmd['prices'][1])} MSRP: buy the {fmt(nv_cmd['prices'][0])} regular decks instead."
           if len(nv_cmd.get("prices") or []) > 1 else None,
           f"Sealed {plink(nv_st, 'Star Trek')} boxes bought to speculate on.",
           f"{plink(_corn, _corn['short_name'])} as a holiday gift: Wizards expects US orders to ship Dec 15, 2026 – Mar 15, 2027." if "Dec 15, 2026" in (_corn.get("window") or "") else None,
           f"{plink(_bb, _bb['short_name'])} on resale (our verdict: Skip)." if _bb.get("verdict") == "skip" else None,
           f"{plink(_spm, _spm['short_name'])} (Dec 4, unconfirmed leak): wait for Wizards to confirm it and show the decklist." if _spm.get("verdict") == "wait" and _spm["status"] != "confirmed" else None]
nv_dont = [x for x in nv_dont if x]
# Dated Star Trek street prices, fetched 2026-11-09 from https://mtgcompare.app/us/preorders/star-trek.
# MTG Compare's <time> on that page was 2026-11-09T00:04:39.589Z (Nov 8, 2026, 6:04 PM CT); we fetched the page Nov 9.
# Only open US preorders; sold-out rows were ignored. Never print a percent off.
# Play Booster Display is 30 packs (releases.json inside text, from Wizards), so box MSRP is 30 x $6.99.
# Older sets used 36-pack displays. Star Trek does not, so this table does not use 36 x $6.99.
# Lows: Play box $100 1st Capital Gaming (+$9.25 ship); Play pack $4.00 Collector Store;
# Bundle $39.99 Double Infinity Gaming (+$9.90); Draft Night $81.99 Double Infinity Gaming (+$9.90);
# Collector box $449.99 Cadets Toys and Comics (+$9.95); Collector pack $39.99 Constellation Collective Sacramento;
# Beam Me Up $99.99 Gate City Games (shipping at checkout);
# regular Commander lowest Klingon Fury $44.99 Phantomich (+$7.95); Landing Party $51.95, Federation Fleet $52.93, We Are the Borg $60.00;
# CE lowest Klingon Fury $85.00 Vegas Singles (free ship); Landing Party $134.99, Federation Fleet $159.99, We Are the Borg $160;
# Scene Box: Divergent Timeline $31.95 Poke-Collect (+$9.95), Enterprise-Q $31.99 Gator's Card Den (+$10.75).
# Beginner Box listings were ignored (product cancelled). CoolStuffInc and the separate play-box page were not re-fetched this pass.
ST_PRE_CHECKED = "2026-11-09"
ST_PRE_PAGE = "https://mtgcompare.app/us/preorders/star-trek"
ST_PLAY_PAGE = "https://mtgcompare.app/us/p/star-trek-play-booster-box"
CSI_DRAFT = "https://www.coolstuffinc.com/p/443286"
GR_BF = "https://www.gamesradar.com/black-friday-magic-the-gathering-deals-and-savings/"
# Retailer windows checked live Nov 5, 2026. Do not print a projected Amazon date.
BF_DATES_CHECKED = "2026-11-05"
TARGET_BF_USA = "https://www.usatoday.com/story/shopping/deals/black-friday/2026/10/28/target-early-black-friday-sale-dates/92483386007/"
TARGET_BF_AL = "https://www.al.com/shopping/2026/11/when-is-target-black-friday-2026-sale-dates-and-early-deals.html"
WALMART_BF_SRC = "https://corporate.walmart.com/news/2026/10/walmart-unwraps-three-major-holiday-shopping-events"
_st_inside = json.dumps(nv_st["inside"])
if "30 per box" not in _st_inside or "12 per box" not in _st_inside:
    raise SystemExit("Star Trek display pack counts missing from releases.json; not printing a box MSRP")
_pb_usd = next(p["usd"] for p in nv_st["prices"] if p["label"] == "Play Booster")
_cpack = next(p["usd"] for p in nv_st["prices"] if p["label"] == "Collector Booster")
_bundle_msrp = next(p["usd"] for p in nv_st["prices"] if p["label"] == "Bundle")
_cmd_msrp = next(p["usd"] for p in nv_cmd["prices"] if p["label"].startswith("Commander Deck"))
_ce_msrp = next(p["usd"] for p in nv_cmd["prices"] if "Collector" in p["label"])
def _inside_msrp(label):
    m = re.search(re.escape(label) + r" \$(\d+\.\d\d)", _st_inside)
    if not m: raise SystemExit("missing Star Trek MSRP in releases.json: " + label)
    return float(m.group(1))
_bmu_msrp, _draft_msrp, _scene_msrp = _inside_msrp("Beam Me Up Bundle"), _inside_msrp("Draft Night"), _inside_msrp("Scene Box")
_play_box_msrp, _coll_box_msrp = round(30 * _pb_usd, 2), round(12 * _cpack, 2)
def retail_links(query, amz_url=None):
    amz = amz_url or ("https://www.amazon.com/s?k=" + urllib.parse.quote_plus(query) + "&tag=" + AMAZON_TAG)
    return (f'<a href="{E(tcg(query))}" rel="sponsored nofollow">TCGplayer</a> · '
            f'<a href="{E(amz)}" rel="sponsored nofollow noopener" target="_blank">Amazon</a>')
def gb_btn(query, amz_url=None):
    """Dec 17, 2026: one button per gift-by-budget pick, reusing the pick's existing Amazon affiliate URL (no new links, no prices)."""
    amz = amz_url or ("https://www.amazon.com/s?k=" + urllib.parse.quote_plus(query) + "&tag=" + AMAZON_TAG)
    return f' <a class=amz href="{E(amz)}" rel="sponsored nofollow noopener" target="_blank">Shop on Amazon</a>'
def _prow(product, msrp, street, where, query, amz_url=None):
    return f"<tr><td>{product}</td><td>{E(msrp)}</td><td>{E(street)}</td><td>{where}</td><td>{retail_links(query, amz_url)}</td></tr>"
_st_link = plink(nv_st, "MTG Star Trek")
_cmd_link = plink(nv_cmd, "Star Trek Commander")
st_price_rows = [
 _prow(f"Play Booster Display (box, 30 packs) — {_st_link}", fmt({"usd": _play_box_msrp}) + f" (30 × {fmt({'usd': _pb_usd})})", "$100.00",
        "1st Capital Gaming, via MTG Compare ($9.25 shipping).", "Magic The Gathering Star Trek Play Booster Box"),
 _prow(f"Draft Night — {_st_link}", fmt({"usd": _draft_msrp}), "$81.99",
        "Double Infinity Gaming, via MTG Compare ($9.90 shipping).", "Magic The Gathering Star Trek Draft Night"),
 _prow(f"Bundle — {_st_link}", fmt({"usd": _bundle_msrp}), "$39.99",
        "Double Infinity Gaming, via MTG Compare ($9.90 shipping).", "Magic The Gathering Star Trek Bundle", amazon(nv_st)),
 _prow(f"Commander deck (regular) — {_cmd_link}", fmt({"usd": _cmd_msrp}) + " each", "$44.99",
        "Lowest single deck: Klingon Fury at Phantomich ($7.95 shipping). Also Landing Party $51.95, Federation Fleet $52.93, We Are the Borg $60.00.", "Magic The Gathering Star Trek Commander Deck"),
 _prow(f"Collector's Edition Commander deck — {_cmd_link}", fmt({"usd": _ce_msrp}) + " each", "$85.00",
        "Lowest: Klingon Fury at Vegas Singles (free shipping). Also Landing Party $134.99, Federation Fleet $159.99, We Are the Borg $160.", "Magic The Gathering Star Trek Collector Edition Commander Deck"),
 _prow(f"Collector Booster box (12 packs) — {_st_link}", fmt({"usd": _coll_box_msrp}) + f" (12 × {fmt({'usd': _cpack})})", "$449.99",
        "Cadets Toys and Comics, via MTG Compare ($9.95 shipping). Just under the pack-math MSRP.", "Magic The Gathering Star Trek Collector Booster Box"),
 _prow(f"Beam Me Up Bundle — {_st_link}", fmt({"usd": _bmu_msrp}), "$99.99",
        "Gate City Games, via MTG Compare (shipping at checkout).", "Magic The Gathering Star Trek Beam Me Up Bundle"),
 _prow(f"Scene Box — {_st_link}", fmt({"usd": _scene_msrp}) + " each", "$31.95",
        "Lowest: Divergent Timeline at Poke-Collect ($9.95 shipping). Enterprise-Q was $31.99 at Gator's Card Den.", "Magic The Gathering Star Trek Scene Box"),
]
st_price_html = (
    f'<h3 id="star-trek-preorder-prices">Star Trek preorder prices, Nov 9</h3>'
    + checked({"last_checked": ST_PRE_CHECKED, "source": ST_PRE_PAGE, "field_sources": {"wizards": nv_st["source"]}})
    + "<p>MSRP is Wizards' price (Play Booster, Collector Booster and Bundle from the set entry; Draft Night, Beam Me Up Bundle and Scene Box from the same Wizards product list stored on that entry). A display MSRP is pack-count arithmetic: the Star Trek Play Booster Display is 30 packs, not a 36-pack display, and the Collector Booster box is 12. Both counts are in Wizards' collecting article, already stored on the set entry. Street low is the cheapest open US store preorder <a href='" + ST_PRE_PAGE + "' rel=nofollow>MTG Compare</a> showed on Nov 9, 2026. MTG Compare's timestamp on that page was Nov 8, 2026, 6:04 PM CT. Sold-out rows were ignored. Listed street prices exclude tax; shipping, when the page quoted it, is in the Where column. This table does not state a percent off.</p>"
    + "<table><tr><th>Product</th><th>MSRP</th><th>Street low, Nov 9</th><th>Where we saw the low</th><th>Check prices</th></tr>"
    + "".join(st_price_rows) + "</table>"
    + "<p><small>Footnotes, all Nov 9, 2026 unless noted. All lows are from <a href='" + ST_PRE_PAGE + "' rel=nofollow>MTG Compare's Star Trek preorder page</a>. Play Booster Display $100 at 1st Capital Gaming, $9.25 shipping. Bundle $39.99 and Draft Night $81.99 were both Double Infinity Gaming, each with $9.90 shipping. Collector Booster box $449.99 at Cadets Toys and Comics, $9.95 shipping, just under the $455.88 pack-math MSRP. Beam Me Up Bundle was $99.99 at Gate City Games, shipping at checkout. Regular Commander low is Klingon Fury $44.99 at Phantomich. Collector's Edition low is Klingon Fury $85.00 at Vegas Singles (free shipping); other CE decks were $134.99 to $160. Cheapest Scene Box is Divergent Timeline $31.95 at Poke-Collect; Enterprise-Q was $31.99 at Gator's Card Den. MTG Compare still listed a Star Trek Beginner Box. Wizards removed that product, so it is not in this table. Check prices uses our Amazon Associates tag (mtgdrops-20) and TCGplayer Impact links. The Bundle's Amazon link is the approved product page. The other Amazon links are searches.</small></p>")
g_nov_html = (f'<h2 id="{G_NOV_ID}">What MTG to buy or preorder in November 2026</h2>'
  + checked({"last_checked": G_NOV_CHECKED, "source": nv_kit["source"], "field_sources": {"st": nv_st["source"], "ph": nv_ph["source"], "delays": nv_cmd["field_sources"]["delays"]}})
  + "<p>Four buying moments in 12 days. Here is our call on each, week by week, with Wizards' MSRPs (store prices vary). Click a product for its sources. "
  f'Street prices for the Star Trek products are in <a href="#star-trek-preorder-prices">Star Trek preorder prices, Nov 9</a>.</p>'
  + "<table><tr><th>Date</th><th>Product</th><th>MSRP</th><th>Buy / Wait / Skip</th><th>Why</th></tr>"
  + "".join(f"<tr><td>{E(d)}</td><td>{p}</td><td>{E(m)}</td><td><b>{E(v)}</b></td><td>{E(w)}</td></tr>" for d, p, m, v, w in nv_rows) + "</table>"
  + st_price_html
  + "<h3>Still open from October</h3><ul>" + "".join(f"<li>{plink(r, r.get('short_name') or r['name'])}: {E(t)}</li>" for r, t in nv_left) + "</ul>"
  + "<h3>Don't preorder</h3><ul>" + "".join(f"<li>{x}</li>" for x in nv_dont) + "</ul>"
  + f'<p><b>How we decide:</b> Buy means worth it at MSRP for the people we name, Wait means hold for better stock, a better price or more information, and Skip means not worth it at the current price. The free <a href="{BASE}/newsletter.html">What\'s Dropping newsletter</a> flags new verdicts and price or date changes every Monday.</p>')
# Black Friday category verdicts. Owner approved these for publish on Nov 3, 2026.
# Published timing calls:
# - Star Trek Play Booster box and Bundle: Buy now (owner t158s988, Nov 9, 2026; was Wait)
# - Star Trek Collector Booster box above MSRP: Skip / Wait for singles
# - Star Trek Commander: don't pay above MSRP; expect Black Friday discounts
#   (the "buy regular, skip CE at markup" line is the existing verdict, not a new one)
# - Older 2026 Commander decks and beginner/starter products: Wait for Black Friday
# Settled, reused verbatim from the product notes:
# - Star Trek set: "Buy for drafting/Trek fans; skip sealed speculation."
# - Set Phasers: "Buy only if you really like Star Trek; otherwise skip."
# - Sold-out drops: "Wait: don't pay resale for the sealed drop; buy the singles you'll actually play."
# The "not discounted at MagicSecretLair.com" sentence is the settled Secret Lair exception.
# It is not a new per-drop verdict.
# Countdown Kit sold out as of Nov 9, 2026 (official store CTA). Do not describe it as still on sale.
_st_settled = "Buy for drafting/Trek fans; skip sealed speculation."
_ph_settled = "Buy only if you really like Star Trek; otherwise skip."
_cmd_settled = "buy regular, skip CE at markup"
_sold_settled = "Wait: don't pay resale for the sealed drop; buy the singles you'll actually play."
for _need, _blob in ((_st_settled, nv_st["note"]), (_ph_settled, nv_ph["note"]), (_cmd_settled, nv_cmd["note"]),
                     (_sold_settled, g_r("secret-lair-strange-school")["note"])):
    if _need not in _blob: raise SystemExit("settled verdict missing from releases.json: " + _need)
nv_zeta, nv_doom = g_r("zeta-set-rerelease"), g_r("secret-lair-marvel-doomsdrop")
nv_nau_set, nv_nau_cmd = g_r("nauctis-the-sunken-realm"), g_r("nauctis-commander")
# December lead rows reuse published notes/verdicts only. No new buy/wait calls.
# Spider-Mania stays out of this table: unconfirmed, leaked date already passed.
G_DEC_ID = "december-2026"
G_DEC_CHECKED = max(r["last_checked"] for r in (nv_zeta, nv_doom, nv_st, nv_cmd, nv_nau_set, nv_nau_cmd) if r.get("last_checked"))
dec_rows = [
 ("Dec 9", plink(nv_zeta, short_name(nv_zeta)), nv_prices(nv_zeta), nv_label(nv_zeta, "buy", "Buy"),
  nv_zeta["note"]),
 ("Dec 16", plink(nv_doom, short_name(nv_doom)), nv_prices(nv_doom), nv_label(nv_doom, "wait", "Wait"),
  nv_doom["note"]),
 ("In stores (Nov 13)", f'{plink(nv_st)} and {plink(nv_cmd)}',
  nv_prices(nv_st) + "; Commander: " + nv_prices(nv_cmd),
  f"Buy; Commander: {_cmd_settled}",
  f"{_st_settled} Play Booster boxes and Bundles: buy now at or below the Nov 9 street prices. Commander: {_cmd_settled}. Don't pay above MSRP."),
 ("Feb 5, 2027 (preorder)", f'{plink(nv_nau_set)} and {plink(nv_nau_cmd)}',
  nv_prices(nv_nau_set, labels=("Booster Pack", "Collector Booster", "Bundle")) + "; Commander: " + nv_prices(nv_nau_cmd),
  "No verdict yet",
  nv_nau_set["note"] + " " + nv_nau_cmd["note"]),
]
LYLGS_SRC = "https://magic.wizards.com/en/news/announcements/love-your-local-game-store-returns-with-a-new-sol-ring-promo"
g_dec_html = (f'<h2 id="{G_DEC_ID}">What MTG to buy or preorder in December 2026</h2>'
  + checked({"last_checked": G_DEC_CHECKED, "source": nv_doom["source"], "field_sources": {"zeta": nv_zeta["source"], "st": nv_st["source"], "nau": nv_nau_set["source"]}})
  + "<p>December drops already on our calendar, plus the Star Trek (in stores) and Nauctis (preorder) calls we have already published. Click a product for its sources. "
  "MSRP is Wizards' price (store prices vary).</p>"
  + "<table><tr><th>Date</th><th>Product</th><th>MSRP</th><th>Buy / Wait / Skip</th><th>Why</th></tr>"
  + "".join(f"<tr><td>{E(d)}</td><td>{p}</td><td>{E(m)}</td><td><b>{E(v)}</b></td><td>{E(w)}</td></tr>" for d, p, m, v, w in dec_rows) + "</table>"
  + f'<p>Street prices for Star Trek products are in <a href="#star-trek-preorder-prices">Star Trek preorder prices, Nov 9</a>, in the November section below. '
  f'The <a href="#{G_NOV_ID}">November 2026 buy/preorder table</a> is kept further down this page.</p>'
  + f'<p id="lgs-sol-ring"><b>Free Sol Ring promo at local game stores (from Dec 11).</b> Wizards\' Love Your Local Game Store promotion returns Dec 11, 2026 in North America, Asia-Pacific and Japan (Jan 8, 2027 elsewhere): spend $50 on Magic sealed product in one in-person visit at a participating WPN store and get one traditional foil retro-frame Sol Ring promo. '
  'One per customer, in-store only (not shipped orders), event entry fees don\'t count, and there is no end date: stores hand them out while supplies last. Whether a preorder counts is up to each store, so ask before you pay. '
  f'If you were already buying Star Trek or Nauctis sealed, putting it into one $50 local-store visit gets you the promo. Source: <a href="{LYLGS_SRC}" rel=nofollow>Wizards, Dec 4, 2026</a>.</p>')
# ---- December holiday / Christmas last-call (fall guide, Dec 7, 2026 brief Rank 1). Shown Dec 1–25, 2026 only.
# Ship windows and order statuses: Wizards' Secret Lair Production and Shipping Status page (page updated Nov 30, 2026; fetched Dec 7, 2026).
# Holiday promo/bundle/gift box: Wizards news announcements + products pages fetched Dec 7, 2026 listed no holiday-branded product;
# the one December promo Wizards announced is Love Your Local Game Store (Sol Ring, LYLGS_SRC, Dec 4, 2026).
# Doomsdrop details: @MTGSecretLair X posts checked Dec 7, 2026 (latest Doomsdrop post Dec 1: "arrives December 16"; nothing newer).
# Gift picks reuse published verdicts only (each line is dropped if its verdict changes). No new buy calls.
SL_SHIP_SRC = "https://secretlair-support.wizards.com/hc/en-us/articles/5149533669652-Secret-Lair-Production-and-Shipping-Status"
XMAS_CHECKED = "2026-12-25"
G_XMAS_ID = "christmas-2026"
G_POST_XMAS = G_LEAD_IS_DEC and chicago_today() >= datetime.date(2026, 12, 25)
G_XMAS_ON = G_LEAD_IS_DEC and chicago_today() < datetime.date(2026, 12, 25)
G_DEC_HOLIDAY = G_LEAD_IS_DEC
_rf = g_r("secret-lair-chaos-vault-reality-fracture")
_dune, _xl, _rfb = g_r("secret-lair-my-arrakis-my-superdrop"), g_r("secret-lair-extra-life-rise-of-the-polygons"), g_r("secret-lair-reality-fracture-bundle-bundles")
_ct = chicago_today()
_zeta_past = _ct > datetime.date(2026, 12, 9)
_zeta_today = _ct == datetime.date(2026, 12, 9)
_doom_past = _ct > datetime.date(2026, 12, 16)
_lylgs_started = _ct >= datetime.date(2026, 12, 11)
_spm_unannounced = _spm.get("status") != "confirmed"
_doom_tba = not nv_doom.get("prices")
_zeta_2h27 = "2H 2027" in (nv_zeta.get("window") or "")
_zeta_phrase = ("is open for 24 hours today (Dec 9)" if _zeta_today else ("had its 24-hour order window on Dec 9" if _zeta_past else "opens a 24-hour order window on Wed Dec 9"))
g_xmas_answer = (
  f'<p id="december-answer"><b>What MTG is still coming in December 2026?</b> '
  f'{plink(nv_zeta, short_name(nv_zeta))} {_zeta_phrase}{", but orders ship in the second half of 2027, so it is not a Christmas gift" if _zeta_2h27 else ""}. '
  f'{plink(nv_doom, short_name(nv_doom))} {"arrived" if _doom_past else "arrives"} Dec 16 (our call: {nv_label(nv_doom, "wait", "Wait")}). '
  + (f'The {plink(_spm, "Spider-Mania holiday Commander deck")} is not out: its leaked Dec 4 date passed with no release. ' if _spm_unannounced else "")
  + f'{plink(nv_nau_set)} is on preorder for Feb 5, 2027. For a gift that arrives in time, buy {plink(nv_st, "Star Trek")} from a store that has it in stock.</p>')
_ship_rows = [
 # (product html, sale date, in stores / Wizards ship window, gift-safe?)
 (f'{plink(nv_st)} and {plink(nv_cmd)}', "Retail, released Nov 13", "In stores now", "Yes, if the store has it in stock. Check the delivery date at checkout."),
 (plink(_rf, _rf["short_name"]), "Retail, Oct 23", "In stores (Wizards said it was delayed globally and may arrive shortly after Oct 23)", "Yes, if it's in stock at the $89.99 MSRP. Our call: Wait for MSRP stock."),
 (plink(nv_kit, nv_kit["short_name"]), "Nov 2 (sold out)", "US: Nov 4, 2026 – Feb 4, 2027 · Shipping", "Probably, since it's already shipping. Watch your tracking."),
 (plink(_rfb, _rfb["short_name"]), "Oct 26 (sold out)", "US: Nov 19, 2026 – Feb 19, 2027 · Shipping", "Probably, since it's already shipping. Watch your tracking."),
 (plink(_xl, _xl["short_name"]), "Nov 16–29 (ended)", "US preprinted stock: Dec 2, 2026 – Mar 2, 2027 · Shipping. Preorder stock: estimated Aug 2027", "Maybe, for preprinted stock. Not for preorder stock."),
 (plink(_dune, _dune["short_name"]), "Nov 30", "US: Dec 3, 2026 – Mar 3, 2027 · Shipping", "Maybe. The window runs into March, so wait for your shipping email."),
 (plink(_corn, _corn["short_name"]), "Oct 12", "US: Dec 15, 2026 – Mar 15, 2027 · Shipping", "Maybe. US orders are shipping, but the window runs to Mar 15. Watch your tracking."),
 (plink(nv_ph, nv_ph["short_name"]), "Nov 9", "US: Dec 17, 2026 – Mar 17, 2027 · Shipping", "Maybe. US orders are shipping, but the window runs to Mar 17. Watch your tracking."),
 (plink(nv_zeta, short_name(nv_zeta)), "Dec 9 (24 hours)", "Estimated 2H 2027" if _zeta_2h27 else "Not posted", "No."),
 (plink(nv_doom, short_name(nv_doom)), "Dec 16", "US: Dec 18, 2026 – Mar 18, 2027 · Shipping", "Maybe. US orders are shipping, but the window runs to Mar 18. Watch your tracking."),
 (f'{plink(nv_nau_set)} and {plink(nv_nau_cmd)}', "Preorder", "Releases Feb 5, 2027", "No (preorder only)."),
]
if _spm_unannounced:
    _ship_rows.append((plink(_spm, _spm["short_name"]), "Not announced", "No official product or date", "No."))
# Guards: the Corn Maze / Set Phasers windows must still match releases.json, or the rows are dropped rather than contradicting the product pages.
if "Dec 15, 2026" not in (_corn.get("window") or ""): _ship_rows = [x for x in _ship_rows if _corn["slug"] not in x[0]]
if "Dec 17, 2026 – Mar 17, 2027" not in (nv_ph.get("window") or ""): _ship_rows = [x for x in _ship_rows if nv_ph["slug"] not in x[0]]
# Dec 17, 2026: the Doomsdrop row used to be dropped once prices were listed (if not _doom_tba); it now shows Wizards' posted ship window (status page updated Dec 16, 2026).
_lylgs_line = (f'Wizards\' <a href="#lgs-sol-ring">Love Your Local Game Store Sol Ring promo</a> {"started" if _lylgs_started else "starts"} Dec 11, 2026 in North America: '
               "spend $50 on Magic sealed product in one in-person visit at a participating WPN store and get one traditional foil retro-frame Sol Ring, while supplies last.")
# Dec 17, 2026 re-check (Wizards news + announcements, products page, WPN news, fetched 11:53 AM CT): Wizards posted
# "The 2026 Magic: The Gathering Holiday Promo Card" on Dec 14, 2026 (HOLIDAY_CARD_SRC): Feldon's Candy Cane (traditional foil promo),
# shared "with the stores, employees, partners, and friends of Wizards of the Coast", plus a Bloomburrow holiday promo
# (Heroes of Bloomburrow) that "some stores will be receiving". No holiday bundle or gift box listed. LYLGS page re-read same time.
HOLIDAY_CARD_SRC = "https://magic.wizards.com/en/news/announcements/the-2026-magic-the-gathering-holiday-promo-card"
HOLIDAY_CHECKED_TXT = "checked Dec 25, 2026"
_hcard_link = f'<a href="{HOLIDAY_CARD_SRC}" rel=nofollow>Wizards, Dec 14, 2026</a>'
_hcard_plain = ("Yes. On Dec 14, 2026 Wizards announced its 2026 holiday promo card, Feldon's Candy Cane (traditional foil), which it shares with the stores, employees, partners, and friends of Wizards of the Coast; "
                "the announcement lists no way to buy it, and some stores will also receive a Bloomburrow holiday promo, Heroes of Bloomburrow. No holiday bundle or gift box is announced (checked Dec 25, 2026).")
_promo_plain = ("The promo players can get is Wizards' Love Your Local Game Store Sol Ring: from Dec 11, 2026 in North America, spend $50 on Magic sealed product at a participating WPN store in one visit and receive one traditional foil retro frame Sol Ring promo, while supplies last (one per customer, in-store only). "
                "Wizards' Dec 14 holiday promo card, Feldon's Candy Cane, goes to stores, employees, partners and friends of Wizards, and no holiday bundle or gift box is announced (checked Dec 25, 2026).")
# Gift picks by budget: published verdicts only.
_gb = []
if nv_st.get("verdict") == "buy":
    _gb.append(("Under $25", f'{plink(nv_st, "Star Trek Play Boosters")}: {fmt(nv_st["prices"][0])} MSRP each. Our call is Buy for drafting and Trek fans, and they\'re in stores now. {retail_links("Magic The Gathering Star Trek Play Booster")}{gb_btn("Magic The Gathering Star Trek Play Booster")}'))
    _gb.append(("$25–$75", f'{plink(nv_st, "Star Trek Bundle")}: {fmt({"usd": _bundle_msrp})} MSRP (one store listed it at $39.99 on Nov 9, 2026, and prices change). It\'s the easiest gift for a Trek fan. {retail_links("Magic The Gathering Star Trek Bundle", amazon(nv_st))}{gb_btn("Magic The Gathering Star Trek Bundle", amazon(nv_st))}'))
if nv_cmd.get("verdict") == "buy":
    _gb.append(("$25–$75", f'{plink(nv_cmd, "Star Trek Commander deck")} (regular): {fmt({"usd": _cmd_msrp})} MSRP each (lowest seen Nov 9, 2026: Klingon Fury at $44.99). It\'s ready to play out of the box. We say {_cmd_settled}. {retail_links("Magic The Gathering Star Trek Commander Deck")}{gb_btn("Magic The Gathering Star Trek Commander Deck")}'))
_gb.append(("$25–$75", f'{plink(nv_nau_cmd, "Nauctis Commander deck")} (preorder, releases {nice_date(nv_nau_cmd)}): $49.99 MSRP ($79.99 Premium Edition). No verdict yet — check our <a href="{BASE}/p/{nv_nau_cmd["slug"]}.html">Nauctis Commander precons guide</a> for deck names and preorder status. {retail_links("Magic The Gathering Nauctis Commander Deck", amazon(nv_nau_cmd))}{gb_btn("Magic The Gathering Nauctis Commander Deck", amazon(nv_nau_cmd))}'))
if nv_ph.get("verdict") == "buy":
    _gb.append(("$25–$75", f'A single {plink(nv_ph, "Set Phasers to Superdrop")} drop: $29.99 non-foil / $39.99 foil. {_ph_settled} US orders ship Dec 17, 2026 – Mar 17, 2027.'))
if nv_st.get("verdict") == "buy":
    _gb.append(("$75 and up", f'{plink(nv_st, "Star Trek Beam Me Up Bundle")}: {fmt({"usd": _bmu_msrp})} MSRP (8 Play Boosters, 1 Collector Booster, 2 foil Spacecraft promos). {retail_links("Magic The Gathering Star Trek Beam Me Up Bundle")}{gb_btn("Magic The Gathering Star Trek Beam Me Up Bundle")}'))
    _gb.append(("$75 and up", f'{plink(nv_st, "Star Trek Play Booster Display")} (30 packs): {fmt({"usd": _play_box_msrp})} pack-math MSRP. The store low was $100.00 on Nov 9, 2026. Buy at or below the street price, not to speculate. {retail_links("Magic The Gathering Star Trek Play Booster Box")}{gb_btn("Magic The Gathering Star Trek Play Booster Box")}'))
_gb.append(("$75 and up", f'{plink(nv_nau_set, "Nauctis: The Sunken Realm")} preorders (releases {nice_date(nv_nau_set)}; prerelease {E(nv_nau_set.get("prerelease") or "")}): Booster Pack $5.49, Bundle $57.99, Draft Night $89.99 MSRP. See the <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Nauctis release guide</a> for every SKU. {retail_links("Magic The Gathering Nauctis The Sunken Realm", amazon(nv_nau_set))}{gb_btn("Magic The Gathering Nauctis The Sunken Realm", amazon(nv_nau_set))}'))
if nv_ph.get("verdict") == "buy":
    _gb.append(("$75 and up", f'{plink(nv_ph, "Set Phasers to Superdrop")} bundles: $169.99–$379.99, for Star Trek fans only. US orders ship Dec 17, 2026 – Mar 17, 2027.'))
_gb_html = "".join(f"<h3>{E(t)}</h3><ul>" + "".join(f"<li>{x}</li>" for b, x in _gb if b == t) + "</ul>" for t in ("Under $25", "$25–$75", "$75 and up") if any(b == t for b, _ in _gb))
_under50 = ("Under $50, with our published verdicts: Star Trek Play Boosters (" + fmt(nv_st["prices"][0]) + " each, Buy for drafting and Trek fans, in stores now). "
            "You can also look for a Star Trek Bundle at a store price under $50. Its MSRP is " + fmt({"usd": _bundle_msrp}) + ", and one store listed it at $39.99 on Nov 9, 2026, so check today's price. "
            "A single Set Phasers to Superdrop drop is $29.99 non-foil or $39.99 foil, but only for Star Trek fans, and US orders ship Dec 17, 2026 – Mar 17, 2027. "
            "Spending $50 on sealed Magic in one in-person visit at a participating local game store from Dec 11 also gets you Wizards' free Sol Ring promo, while supplies last.") if nv_st.get("verdict") == "buy" else None
g_xmas_html = ("" if not G_XMAS_ON else (
  f'<h2 id="{G_XMAS_ID}">Will it arrive by Christmas?</h2>'
  + checked({"last_checked": XMAS_CHECKED, "source": SL_SHIP_SRC, "field_sources": {"wizards news": LYLGS_SRC}})
  + f'<p>Secret Lair ship windows below are from Wizards\' <a href="{SL_SHIP_SRC}" rel=nofollow>Secret Lair shipping-status page</a> (page updated Dec 16, 2026; checked Dec 17, 2026). '
  "A window is Wizards' estimate of when orders ship, not a delivery date. \"Shipping\" means orders are going out now. \"Preparing for Fulfillment\" means they haven't started shipping yet. Retail products in stores are the safe gifts.</p>"
  + "<table><tr><th>Product</th><th>Sale / release</th><th>In stores, or Wizards' US ship window and status</th><th>Gift-safe for Dec 25?</th></tr>"
  + "".join(f"<tr><td>{p}</td><td>{E(s)}</td><td>{E(w)}</td><td><b>{E(g)}</b></td></tr>" for p, s, w, g in _ship_rows) + "</table>"
  + (f'<p>{plink(nv_doom, short_name(nv_doom))}: sale time, prices and card list are TBA as of Dec 7, 2026 (Secret Lair\'s official X account, last post Dec 1: "Doomsdrop arrives December 16").</p>' if _doom_tba else "")
  + (f'<h3 id="spider-man-holiday-commander">Is there a Spider-Man holiday Commander deck?</h3><p>Not an official one yet. Wizards has not announced the {plink(_spm, "Spider-Mania Commander deck")}, and the leaked Dec 4, 2026 date passed with no release. Our call is {nv_label(_spm, "wait", "Wait")}.</p>' if _spm_unannounced else "")))
# ---- Dec 25, 2026 post-Christmas & Q1 2027 bridge refresh (SEO & AEO brief 2026-12-25 top pick). Holiday card/promo facts: Wizards only (see HOLIDAY_CARD_SRC, LYLGS_SRC).
_zeta_us = "US Aug – Nov 2027" in (nv_zeta.get("window") or "")
_doom_cta = store_cta_summary(nv_doom)
g_hcard_answer = (
  '<p id="holiday-card-answer"><b>Is there an MTG holiday card in 2026?</b> '
  f"Yes: on Dec 14, Wizards announced Feldon's Candy Cane, a traditional foil promo card shared with the stores, employees, partners and friends of Wizards ({_hcard_link}). "
  "No holiday bundle or gift box announced (checked Dec 25, 2026). "
  f'The promo you can get: the <a href="#lgs-sol-ring">Love Your Local Game Store Sol Ring</a>, from Dec 11 at participating WPN stores.</p>')
_still_buy = [
  f'<b>Buy now in stores / Amazon (gift-card friendly):</b> {plink(nv_st, "Star Trek")} Play Booster boxes, Bundles and regular {plink(nv_cmd, "Star Trek Commander decks")} (released Nov 13; settled verdict: Buy regular Commander decks, Skip Collector\'s Editions at markup). See the <a href="{BASE}/guides/star-trek-mtg-release-guide.html">Star Trek release guide</a> and <a href="#gifts-by-budget">gift-card picks by budget</a>.',
  f'<b>Best Q1 2027 preorders right now:</b> {plink(nv_nau_set)} (prerelease {E(nv_nau_set.get("prerelease") or "Jan 29–Feb 4, 2027")}; release {nice_date(nv_nau_set)} — see the <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Nauctis release guide</a>) and the {plink(nv_nau_cmd, "Nauctis Commander decks")} ({nice_date(nv_nau_cmd)}, $49.99 MSRP), plus the full <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.',
  f'{plink(nv_doom, short_name(nv_doom))}: on sale since Dec 16 at MagicSecretLair.com; {(_doom_cta + " (official store buttons)") if _doom_cta else "stock TBA as of Dec 25, 2026"}. Our call: {nv_label(nv_doom, "wait", "Wait")}. US orders ship Dec 18, 2026 – Mar 18, 2027.',
  f'{plink(nv_zeta, short_name(nv_zeta))}: the 24-hour sale closed Dec 10 (opened Dec 9). US ship estimate: {"Aug – Nov 2027 (Wizards)" if _zeta_us else "2H 2027"}.',
  (f'{plink(_spm, "Spider-Mania holiday Commander deck")}: confirmed not announced as of Dec 25, 2026. No Wizards news or official Secret Lair post about it.' if _spm_unannounced else None),
]
g_still_buy_html = ('<div id="buy-before-christmas"><p id="after-christmas-picks"><b>What MTG to buy after Christmas &amp; preorder for Q1 2027 (checked Dec 25, 2026)</b> From our own product pages and published calls:</p><ul>'
  + "".join(f"<li>{x}</li>" for x in _still_buy if x) + "</ul></div>")
g_q1_bridge_html = ("" if not G_DEC_HOLIDAY else (
  '<h2 id="q1-2027-preorders">Late Dec 2026 → Q1 2027 preorder picks</h2>'
  + checked({"last_checked": XMAS_CHECKED, "source": nv_nau_set["source"], "field_sources": {"star trek": nv_st["source"], "secret lair": SL_SHIP_SRC}})
  + "<p>Spending a holiday gift card or locking in your next sealed pickup? Here is what is in stores now vs. what is open for Q1 2027 preorder, using our published verdicts and Wizards MSRPs.</p>"
  + "<table><tr><th>Window</th><th>Product</th><th>MSRP</th><th>Status / Call</th><th>Check prices</th></tr>"
  + f'<tr><td>In stores now</td><td>{plink(nv_st, "Star Trek")} Play Boosters &amp; Bundle (<a href="{BASE}/guides/star-trek-mtg-release-guide.html">guide</a>)</td><td>{E(nv_prices(nv_st, labels=("Play Booster", "Bundle")))}</td><td><b>Buy</b> (for drafting &amp; Trek fans; buy at/below street price)</td><td>{gb_btn("Magic The Gathering Star Trek Bundle", amazon(nv_st))}</td></tr>'
  + f'<tr><td>In stores now</td><td>{plink(nv_cmd, "Star Trek Commander decks")}</td><td>{E(nv_prices(nv_cmd))}</td><td><b>{_cmd_settled}</b></td><td>{gb_btn("Magic The Gathering Star Trek Commander Deck")}</td></tr>'
  + f'<tr><td>Feb 5, 2027 (prerelease Jan 29–Feb 4)</td><td>{plink(nv_nau_set)} (<a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">release guide</a>)</td><td>{E(nv_prices(nv_nau_set, labels=("Booster Pack", "Collector Booster", "Bundle")))}</td><td><b>Preorder open</b> (no verdict yet)</td><td>{gb_btn("Magic The Gathering Nauctis The Sunken Realm", amazon(nv_nau_set))}</td></tr>'
  + f'<tr><td>Feb 5, 2027</td><td>{plink(nv_nau_cmd, "Nauctis Commander decks")}</td><td>{E(nv_prices(nv_nau_cmd))}</td><td><b>Preorder open</b> (no verdict yet; 4 decks)</td><td>{gb_btn("Magic The Gathering Nauctis Commander Deck", amazon(nv_nau_cmd))}</td></tr>'
  + "</table>"
  + f'<div class=card><h3>Full 2027 MTG roadmap</h3><p>Planning past Nauctis? See every confirmed 2027 set and Commander deck (Nauctis, Darkhold Destiny, Titanbreach, Zhalfir) with dates, MSRPs and preorder status on the <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.</p></div>'
  + f'<p id="{G_XMAS_ID}"><b>Waiting on a fall/winter Secret Lair order?</b> Wizards\' <a href="{SL_SHIP_SRC}" rel=nofollow>Secret Lair shipping-status page</a> (updated Dec 16, 2026; checked Dec 25, 2026) lists US orders for Corn Maze Superdrop (Dec 15 – Mar 15), Set Phasers to Superdrop (Dec 17 – Mar 17) and Doomsdrop (Dec 18 – Mar 18) as Shipping; see the full table on our <a href="{BASE}/secret-lair.html#ship-dates">Secret Lair ship-date tracker</a>.</p>'))
g_promo_html = ("" if not G_DEC_HOLIDAY else (
  '<h2 id="holiday-promo-2026">MTG holiday card &amp; promo 2026: is there one?</h2>'
  + f"<p><b>Holiday card:</b> yes, but not as a product. In \"The 2026 Magic: The Gathering Holiday Promo Card\" ({_hcard_link}), Wizards says: \"we're excited to share this special holiday promo card with the stores, employees, partners, and friends of Wizards of the Coast.\" "
  "The card is Feldon's Candy Cane (traditional foil promo). Wizards adds that \"some stores will be receiving this beautiful Bloomburrow holiday promo\" (Heroes of Bloomburrow, traditional foil) for supporting organized play. The announcement lists no way to buy either card.</p>"
  + f"<p><b>Holiday bundle or gift box:</b> none announced. We checked Wizards' news and announcements, its products page and official X accounts on Dec 25, 2026.</p>"
  + f"<p><b>Promo you can get:</b> {_lylgs_line} One per customer, in-store only. Source: <a href=\"{LYLGS_SRC}\" rel=nofollow>Wizards, Dec 4, 2026</a> (re-read Dec 25, 2026).</p>"
  + '<p>Spending a holiday gift card? See <a href="#gifts-by-budget">post-Christmas &amp; gift-card picks by budget</a>.</p>'))
_nau_pre = nv_nau_set.get("prerelease")
g_missed_html = ("" if not G_DEC_HOLIDAY else (
  f'<p id="missed-christmas"><b>What\'s next after December 2026:</b> {plink(nv_nau_set)}'
  + (f" prerelease events run {E(_nau_pre)} at local game stores, and the set" if _nau_pre else "")
  + f' releases {nice_date(nv_nau_set)}, alongside the <a href="{BASE}/p/{nv_nau_cmd["slug"]}.html">Nauctis Commander decks</a>. '
  f'Everything after that is in the <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>.</p>'))
g_xmas_faq = [] if not G_DEC_HOLIDAY else [x for x in [
 ("Is there an MTG holiday card or holiday bundle in 2026?",
  f"Yes for the card, no for a retail bundle (checked Dec 25, 2026): on Dec 14, Wizards announced Feldon's Candy Cane, a traditional foil promo card shared with stores, employees, partners and friends of Wizards (not sold at retail), and players can get the Love Your Local Game Store Sol Ring promo from Dec 11 at participating WPN stores when spending $50 in-store on sealed Magic. Wizards has not announced a 2026 holiday bundle or gift box."),
 ("Is there an MTG holiday promo in 2026?", _promo_plain),
 ("What is the next Magic: The Gathering set releasing after December 2026?",
  f"{nv_nau_set['name']}, with local game store prerelease events {nv_nau_set.get('prerelease') or 'Jan 29–Feb 4, 2027'} and full release {nice_date(nv_nau_set)}, alongside the four Nauctis Commander decks."),
 ("What MTG products are worth preordering in late December 2026?",
  f"As of Dec 25, 2026: look at {nv_nau_set['name']} and the {nv_nau_cmd['name']} (releasing {nice_date(nv_nau_set)}; $49.99 MSRP for regular Commander decks) for Q1 2027 preorders, or in-stock Star Trek Play Boosters and Bundles at or below street price. See our MTG 2027 release schedule for every confirmed 2027 set."),
 ("Can you still buy Marvel: Doomsdrop or The Zeta Set re-release?",
  f"As of Dec 25, 2026: Marvel: Doomsdrop is partially available at MagicSecretLair.com ({_doom_cta if _doom_cta else 'check official store'}; our call: Wait; US orders ship Dec 18, 2026 – Mar 18, 2027). The Zeta Set re-release's 24-hour sale window closed Dec 10, 2026, with US orders estimated to ship Aug – Nov 2027."),
 ("Is there a Spider-Mania holiday Commander deck coming out in December 2026?",
  "No. As of Dec 25, 2026, Wizards has not announced a Spider-Mania holiday Commander deck, and the leaked Dec 4, 2026 date passed with no release."),
 ("What's a good MTG gift under $50?", _under50),
] if x[1]]
_rf = g_r("secret-lair-chaos-vault-reality-fracture")
G_BF_ID = "black-friday-2026"
_st_sku_href = f"{BASE}/guides/star-trek-mtg-release-guide.html#per-sku-wait-skip"
_st_sku_link = f'<a href="{_st_sku_href}">per-SKU Buy/Wait/Skip table</a>'
bf_rows = [
 (f'{plink(nv_st, "Star Trek Play Booster box")} and {plink(nv_st, "Bundle")}',
  f"Already under MSRP before the Nov 13 release. Nov 9 store lows: Play Booster Display $100 (MSRP {fmt({'usd': _play_box_msrp})}) and Bundle $39.99 (MSRP {fmt({'usd': _bundle_msrp})}). See the Nov 9 price table. GamesRadar (updated Nov 2, 2026) says cuts often start in mid-November.",
  "Buy now",
  f"The set-level verdict stays: {_st_settled} This row is only about timing. Street prices are already under MSRP, so buy now at or below those prices rather than waiting for Black Friday. See the {_st_sku_link}."),
 (f'{plink(nv_st, "Star Trek Collector Booster box")} above MSRP',
  f"Pack-math MSRP is {fmt({'usd': _coll_box_msrp})} (12 × {fmt({'usd': _cpack})}). On Nov 9 the cheapest store preorder was $449.99, which is under that figure. This call applies when a listing is above {fmt({'usd': _coll_box_msrp})}.",
  "Skip above MSRP / Wait for singles",
  "Collector Boosters are for chase cards, not a sealed bet. Skip a box priced above MSRP and buy the singles you want after release, once prices settle."),
 (plink(nv_cmd, "Star Trek Commander decks"),
  f"Regular decks are {fmt({'usd': _cmd_msrp})} MSRP and Collector's Editions are {fmt({'usd': _ce_msrp})} MSRP. On Nov 9 the lowest regular deck MTG Compare showed was Klingon Fury at $44.99. Collector's Edition store lows started at $85.00 (Klingon Fury); other CE decks were $134.99 to $160.",
  f"Settled: {_cmd_settled}. Don't pay above MSRP; expect Black Friday discounts.",
  f"Existing verdict, unchanged: {_cmd_settled}. Don't pay more than the MSRP, and expect stores to discount these decks."),
 ("Older 2026 Commander decks and beginner or starter products",
  "GamesRadar (updated Nov 2, 2026) says that if previous years hold, Commander decks a few months old should see $10 off the sticker price, or more when the deck is older. That is their pattern. We did not measure a percent off.",
  "Wait for Black Friday",
  f"This is for Commander precons and beginner or starter products already in stores from earlier in 2026. It is not the Nov 13 Star Trek decks, and it is not {plink(_spm, _spm['short_name'])}, which is still an unconfirmed leak. Wizards removed the Star Trek Beginner Box, so a leftover listing of that box is not a product we are telling you to buy."),
 (plink(_rf, _rf["short_name"]),
  "Retail release Oct 23; Wizards said on Oct 19 it was delayed globally and may arrive shortly after. Pre-release retailer listings ran $159.99–$189.99 against the $89.99 MSRP.",
  "Wait (settled)",
  "Wait for stock at the $89.99 MSRP. Don't overpay: wait for MSRP stock unless you love the Secret Lair mythic art."),
 (plink(nv_ph, "Secret Lair, including Set Phasers to Superdrop"),
  f"Sold at MagicSecretLair.com at the drop's listed price. Set Phasers to Superdrop {'went' if PHASERS_OPEN else 'goes'} on sale Nov 9, 2026, about $30 non-foil or $40 foil per drop. A sold-out drop is not restocked there for Black Friday.",
  f"Settled: {_ph_settled} Not discounted at MagicSecretLair.",
  f"{_ph_settled} For a drop that has already sold out at the official store: {_sold_settled}"),
]
_bf_cmd_extra = (f" {plink(_spm, _spm['short_name'])} is still an unconfirmed leak, so it is not a Black Friday buy: wait until Wizards confirms it and shows the decklist."
                 if _spm.get("verdict") == "wait" and _spm["status"] != "confirmed" else "")
_bf_bundle_extra = f" {plink(_bb, _bb['short_name'])} stays Skip on resale." if _bb.get("verdict") == "skip" else ""
_bf_corn = (f" {plink(_corn, _corn['short_name'])}: Wizards expects US orders to ship Dec 15, 2026 – Mar 15, 2027. Don't count on it under the tree."
            if "Dec 15, 2026" in (_corn.get("window") or "") else "")
g_bf_dates = (
 f'<h3 id="retailer-early-sales">Retailer early-sale dates</h3>'
 + checked({"last_checked": BF_DATES_CHECKED, "source": TARGET_BF_USA, "field_sources": {"al.com": TARGET_BF_AL, "walmart": WALMART_BF_SRC}})
 + "<p>These are announced store calendars, not a list of Magic discounts. A window can open without any given MTG box being reduced. "
 + ("Black Friday was Nov 27, 2026. Cyber Monday was Nov 30, 2026. " if G_BF_PASSED else "Black Friday is Nov 27, 2026. Cyber Monday is Nov 30, 2026. ")
 + "Last checked Nov 5, 2026 (TCGplayer Cyber Weekend added Nov 23, 2026).</p><ul>"
 + f'<li><b>Target early Black Friday sale:</b> Thu Nov 5 – Sat Nov 7, 2026. Target also runs a daily Deal of the Day from Nov 1 through Dec 24, and new weekend offers afterward. '
 f'Sources: <a href="{TARGET_BF_USA}" rel=nofollow>USA Today</a>, <a href="{TARGET_BF_AL}" rel=nofollow>al.com</a>.</li>'
 + f'<li><b>Walmart Early Black Friday Deals:</b> Nov 12–15, 2026. <b>Walmart Black Friday Deals:</b> Nov 23–29, 2026 '
 "(online at 12:01 a.m. ET; in stores Nov 12 and Nov 27 at 6 a.m. local; Walmart+ early access on Nov 12 and Nov 23). "
 f'<b>Walmart Cyber Monday:</b> Nov 30 – Dec 2, 2026. Source: <a href="{WALMART_BF_SRC}" rel=nofollow>Walmart</a>.</li>'
 + f'<li><b>TCGplayer Cyber Weekend:</b> Nov 28, 2026 at 9 a.m. ET through Dec 1, 2026 at 11 p.m. ET. Buyers earn 10% store credit on all products, and TCGplayer subscribers can earn 13% or more (store credit back on a purchase, not a price cut). Source: TCGplayer\'s Cyber Weekend announcement to its affiliates, Nov 16, 2026. <a href="{E(tcg("Magic The Gathering"))}" rel="sponsored nofollow">Shop Magic on TCGplayer</a>.</li>'
 + ("<li><b>Amazon US:</b> Amazon has not announced US Black Friday dates yet. Black Friday was Nov 27 and Cyber Monday was Nov 30.</li>"
 if G_BF_PASSED else
 "<li><b>Amazon US:</b> Amazon has not announced US Black Friday dates yet. Black Friday is Nov 27 and Cyber Monday is Nov 30.</li>")
 + "</ul>")
g_bf_frame = (
 "<h3>Holiday boxes: buy, wait, or skip</h3>"
 + "<p>The calls in the table are unchanged. Here is how they apply to Commander decks, beginner and starter boxes, bundles, and older Secret Lairs.</p><ul>"
 + f"<li><b>Commander decks.</b> Older 2026 Commander decks already in stores: Wait for Black Friday. {plink(nv_cmd, 'Star Trek Commander decks')}: buy regular decks, skip Collector's Editions at markup. Don't pay above MSRP, and expect Black Friday discounts.{_bf_cmd_extra}</li>"
 + "<li><b>Beginner and starter boxes.</b> Beginner or starter products already in stores from earlier in 2026: Wait for Black Friday. Wizards removed the Star Trek Beginner Box, so a leftover listing of that box is not a product we are telling you to buy.</li>"
 + f"<li><b>Bundles.</b> {plink(nv_st, 'Star Trek Bundle')}: Buy now. On Nov 9 a store listed it at $39.99, under the {fmt({'usd': _bundle_msrp})} MSRP. See the {_st_sku_link}.{_bf_bundle_extra}</li>"
 + f"<li><b>Older Secret Lairs.</b> Not discounted at MagicSecretLair.com. {plink(nv_ph, 'Set Phasers to Superdrop')} on Nov 9: {_ph_settled} A drop that has already sold out at the official store: {_sold_settled}{_bf_corn}</li>"
 + "</ul>"
 + f'<p>Compare a percent-off tag with what the box costs on an ordinary day. For Commander decks, check {retail_links("Magic The Gathering Commander Deck")}. The <a href="#star-trek-preorder-prices">Nov 9 Star Trek table</a> has a Check prices column for that set. Amazon links use the mtgdrops-20 tag. TCGplayer links are Impact affiliate links.</p>')
g_bf_h2 = "Black Friday 2026 recap" if G_BF_PASSED else "Black Friday 2026: buy now or wait?"
g_bf_intro = (
 ("<p><b>Black Friday 2026 recap.</b> Black Friday was Nov 27, 2026, and Cyber Monday was Nov 30, 2026. "
  f'<a href="{GR_BF}" rel=nofollow>GamesRadar</a> (updated Nov 2, 2026) said the official Magic deals start on Nov 27, with price cuts often showing up from mid-November, and that discounts usually continue through Cyber Monday. '
  f"Our published timing call on Star Trek Play Booster boxes and Bundles was Buy now: store preorders were already under MSRP before the Nov 13 release (see <a href=\"#star-trek-preorder-prices\">the Nov 9 price table</a> and the {_st_sku_link}). "
  f"Secret Lair is the exception: drops are not discounted at MagicSecretLair.com, so the published call was to buy Set Phasers to Superdrop on Nov 9 only if you really like Star Trek. Last checked: Nov 3, 2026.</p>"
  + "<h3>When MTG Black Friday deals started</h3>"
  + f'<p>The sale date was Friday, Nov 27, 2026. The Monday after it, Cyber Monday, was Nov 30, 2026. '
  f'<a href="{GR_BF}" rel=nofollow>GamesRadar</a> said Magic discounts usually begin earlier than that Friday, from around the middle of November, and then hang on past Black Friday itself. ')
 if G_BF_PASSED else
 ("<p><b>Should you buy MTG now or wait for Black Friday 2026?</b> For most sealed Magic, the call is to wait. "
  "Black Friday is Nov 27, 2026, and Cyber Monday is Nov 30, 2026. "
  f'<a href="{GR_BF}" rel=nofollow>GamesRadar</a> (updated Nov 2, 2026) says the official Magic deals start on Nov 27, with price cuts often showing up from mid-November, and that discounts usually continue through Cyber Monday. '
  f"Star Trek Play Booster boxes and Bundles are a Buy now: store preorders were already under MSRP before the Nov 13 release (see <a href=\"#star-trek-preorder-prices\">the Nov 9 price table</a> and the {_st_sku_link}). "
  f"Secret Lair is the exception: drops are not discounted at MagicSecretLair.com, so buy Set Phasers to Superdrop on Nov 9 only if you really like Star Trek. Last checked: Nov 3, 2026.</p>"
  + "<h3>When MTG Black Friday deals start</h3>"
  + f'<p>The sale date is Friday, Nov 27, 2026. The Monday after it, Cyber Monday, is Nov 30, 2026. '
  f'<a href="{GR_BF}" rel=nofollow>GamesRadar</a> says Magic discounts usually begin earlier than that Friday, from around the middle of November, and then hang on past Black Friday itself. ')
) + (
 "We don't run a live deal tracker. The dates above are the calendar, plus that GamesRadar timing note. "
 f'<a href="#retailer-early-sales">Retailer early-sale dates</a> are a separate check.</p>'
)
g_bf_table_intro = (
 "<p>The November week-by-week table is further down this page. This table is the Black Friday timing call we published.</p>"
 if G_LEAD_IS_DEC else
 "<p>The November table above is the week-by-week call for this month. This table is the Black Friday timing call.</p>"
)
g_bf_html = (
 f'<h2 id="{G_BF_ID}">{g_bf_h2}</h2>'
 + checked({"last_checked": ST_PRE_CHECKED, "source": GR_BF, "field_sources": {"mtg compare": ST_PRE_PAGE, "play box": ST_PLAY_PAGE}})
 + g_bf_intro
 + g_bf_dates
 + "<h3>Buy now, wait, or skip</h3>"
 + g_bf_table_intro
 + "<table><tr><th>Category</th><th>Typical deal pattern</th><th>Our call</th><th>Why</th></tr>"
 + "".join(f"<tr><td>{c}</td><td>{E(p)}</td><td><b>{E(v)}</b></td><td>{w}</td></tr>" for c, p, v, w in bf_rows)
 + "</table>"
 + g_bf_frame
 + "<h3>Gift-buyer warnings</h3><ul>"
 + (f"<li><b>US shipping warning — {plink(_corn, _corn['short_name'])}:</b> Wizards expects US orders to ship Dec 15, 2026 – Mar 15, 2027. Don't count on it under the tree.</li>" if "Dec 15, 2026" in (_corn.get("window") or "") else "")
 + f"<li>{plink(nv_kit, nv_kit['short_name'])} sold out at the official store as of Nov 9, 2026. The Nov 2, 2026, 9 AM PT sale at $199.99 stayed available until that confirmation (shipping began Nov 4). {_sold_settled}</li>"
 + f"<li>Star Trek Collector Boosters, Bundles, Beam Me Up Bundles and Draft Night may arrive after Nov 13 in Europe or Asia-Pacific, and the Commander decks may arrive after Nov 13 in North America (Wizards, Oct 16). Read the ship date on a preorder before you treat it as a gift that will be here in November.</li>"
 + "</ul>"
 + "<h3>Where to check prices</h3>"
 + f'<p>Use the Check prices links in the <a href="#star-trek-preorder-prices">Nov 9 Star Trek table</a> (Amazon tag mtgdrops-20, TCGplayer Impact). '
 f'Or start from <a href="{E(tcg("Magic The Gathering Star Trek"))}" rel="sponsored nofollow">TCGplayer</a> and '
 f'<a href="{E(amazon(nv_st))}" rel="sponsored nofollow noopener" target="_blank">Amazon</a>. '
 "We don't track live deal prices. The street lows above are a dated check, not a feed, and a store can change them the same day.</p>")
_kit_note = nv_kit["note"]
_nov_preorder_faq = (
  f"For November 2026: the Star Trek set ({nv_label(nv_st, 'buy', 'Buy')} for drafting and Trek fans; Play Boosters {fmt(nv_st['prices'][0])}, Bundle {fmt(nv_st['prices'][2])}) and the regular Star Trek Commander decks ({fmt(nv_cmd['prices'][0])}, {nv_label(nv_cmd, 'buy', 'Buy')}; skip Collector's Editions at markup). "
  f"Set Phasers to Superdrop (Nov 9): {nv_label(nv_ph, 'buy', 'buy if you really like Star Trek, otherwise skip')}. The Marvel History of Heroes Countdown Kit (Nov 2, {fmt(nv_kit['prices'][0])}): {nv_label(nv_kit, 'wait', 'wait unless you are a Marvel collector')}. Don't preorder anything above MSRP to speculate.")
_dec_preorder_faq = (
  f"For December 2026: {short_name(nv_zeta)} (Dec 9, {fmt(nv_zeta['prices'][0])}): {nv_zeta['note']} "
  f"{short_name(nv_doom)} (Dec 16): {nv_doom['note']} "
  f"Star Trek is in stores: {_st_settled} Commander: {_cmd_settled}. "
  f"{short_name(nv_nau_set)} and {short_name(nv_nau_cmd)} (Feb 5, 2027 preorder): {nv_nau_set['note']} {nv_nau_cmd['note']}")
nv_faq = [
 ("Which MTG products are worth preordering this month?",
  _dec_preorder_faq if G_LEAD_IS_DEC else _nov_preorder_faq),
 ("Is the Marvel History of Heroes Countdown Kit worth $199.99?",
  f"{_kit_note}"),
 ("Should I preorder the Star Trek Bundle or Collector Boosters?",
  " ".join(f"{a}: {b}" for a, b in (nv_st.get("buy_guide") or []) if a in ("Bundles / Beam Me Up Bundles", "Collector Boosters")) or nv_st["note"]),
 (tense(nv_cmd, "Will Star Trek Commander decks be in stores on Nov 13?", "Were Star Trek Commander decks in stores on Nov 13?"),
  f"Maybe not in North America. {nv_cmd['window'].replace('Preorders open. ', '').replace('Released Nov 13, 2026. ', '')}. Check your preorder's ship date; Play Boosters and Prerelease Packs are on track everywhere."),
]
g_faq = [((f"What MTG products come out in {g_month_name(m)}?" if m == "2026-11" else f"What MTG products release in {g_month_name(m)}?"),
          (f"{g_names(rs)}." if rs else f"Nothing is on our calendar for {g_month_name(m)} yet.")
          + (f" Star Trek prerelease events run {nv_st['prerelease']} at local game stores, and the set reaches MTG Arena Nov 10, 2026." if m == "2026-11" and nv_st.get("prerelease") else "")
          + " Dates marked unconfirmed can still change.") for m, rs in g_by.items()]
g_faq = nv_faq[:1] + [q for q in g_faq if q[0].startswith("What MTG products come out in November")] + nv_faq[1:] + [q for q in g_faq if not q[0].startswith("What MTG products come out in November")]
if G_DEC_HOLIDAY:
    g_faq = g_xmas_faq + [q for q in g_faq if q[0] != "What MTG products release in December 2026?"]
g_faq.append(("What is the best MTG gift for the 2026 holidays?",
              ("Our picks, all rated buy: " + "; ".join(f"{short_name(r)} for {r['gift_for'].split(':')[0]}" for r in g_gifts) + ". If you're unsure, a gift card for a local game store avoids guessing.") if g_gifts else "We don't have any items rated buy for this season yet."))
if nxt_set: g_faq.append(("What is the next MTG set after 2026?", f"{nxt_set['name']}, releasing {nice_date(nxt_set)} ({nxt_set['status']})."))
g_faq += [
 ("Should I wait for Black Friday to buy MTG Star Trek?",
  f"Buy now on a Star Trek Play Booster box or Bundle at or below today's street prices, rather than waiting for Black Friday. On Nov 9, 2026, MTG Compare showed store preorders already under MSRP ($100 for a Play Booster Display against the {fmt({'usd': _play_box_msrp})} pack-math MSRP, and $39.99 for a Bundle against {fmt({'usd': _bundle_msrp})}). See the {_st_sku_link}. The set-level verdict is unchanged: {_st_settled} Skip a Collector Booster box priced above {fmt({'usd': _coll_box_msrp})} and wait for singles. Commander stays: {_cmd_settled}. Don't pay above MSRP."),
 ("What MTG products were worth buying on Black Friday 2026?",
  "Older 2026 Commander decks and beginner or starter products already in stores, where GamesRadar expected about $10 off sticker if previous years held. A Star Trek Bundle or Play Booster box at or below street price was a Buy now rather than a reason to wait for Black Friday. Skip a Collector Booster box above MSRP, skip sealed product bought to speculate, and do not count on a Secret Lair discount at MagicSecretLair.com."),
]

# ---- Jan 1, 2027 rollover (SEO & AEO brief 2027-01-01 top pick). Dates and MSRPs re-checked Jan 1, 2027
# against Wizards and WPN; Secret Lair against Wizards news, its shipping-status page and @MTGSecretLair.
G_JAN27 = G_LEAD_IS_DEC and chicago_today() >= datetime.date(2027, 1, 1)
if G_JAN27:
    _j_dark = g_r("marvel-darkhold-destiny")
    _j_dark_cmd = g_r("marvel-darkhold-destiny-commander")
    _j_y = f"{BASE}/guides/mtg-2027-release-schedule.html"
    _j_jan = f'<a href="{_j_y}#january-2027">January 2027 releases and preorders</a>'
    _j_prices = f'<a href="{_j_y}#preorder-prices">2027 MTG preorder prices</a>'
    _j_nau = plink(nv_nau_set, "Nauctis: The Sunken Realm")
    _j_nauc = plink(nv_nau_cmd, "Nauctis Commander decks")
    _j_wpn = "https://wpn.wizards.com/en/news/nauctis-the-sunken-realm-dates-and-details"
    _j_btn = "display:inline-block;padding:.5rem .9rem;margin:.2rem .3rem .2rem 0;border-radius:8px;border:1px solid currentColor;text-decoration:none;font-weight:600"
    g_jan_buttons = (f'<p id="january-2027-links"><a style="{_j_btn}" href="{_j_y}#january-2027">January 2027 MTG releases &amp; preorders</a>'
                     f'<a style="{_j_btn}" href="{BASE}/p/nauctis-commander.html">Nauctis Commander decks</a></p>')

    # Move the holiday answer down with the holiday recap, preserving its anchor.
    g_hcard_answer = (
      '<p id="holiday-card-answer"><b>Was there an MTG holiday card in 2026?</b> '
      f"Yes: on Dec 14, Wizards announced Feldon's Candy Cane, a traditional foil promo card shared with the stores, employees, partners and friends of Wizards ({_hcard_link}). "
      "No holiday bundle or gift box was announced (checked Dec 25, 2026). "
      f'The promo for players was the <a href="#lgs-sol-ring">Love Your Local Game Store Sol Ring</a>, from Dec 11 at participating WPN stores.</p>')

    _j_secret = (f'No 2027 Secret Lair drop has been announced as of Jan 1, 2027 (Wizards news and official @MTGSecretLair); '
                 f'its sale time, prices and card list are TBA as of Jan 1, 2027. See the <a href="{BASE}/secret-lair.html">Secret Lair hub</a>.')
    g_still_buy_html = (
      '<div id="buy-before-christmas"><p id="after-christmas-picks"><b>Quick answer (Jan 1, 2027): what MTG to buy now and preorder this month</b></p><ul>'
      + f'<li><b>Buy now:</b> {plink(nv_st, "Star Trek")} Play Booster boxes, Bundles and regular {plink(nv_cmd, "Star Trek Commander decks")} (released Nov 13, 2026). '
        f'Star Trek: {nv_label(nv_st, "buy", "Buy")} for drafting/Trek fans; skip sealed speculation. Settled Commander verdict: Buy regular Commander decks, Skip Collector\'s Editions at markup. '
        f'See the <a href="{BASE}/guides/star-trek-mtg-release-guide.html">Star Trek release guide</a> and <a href="#gifts-by-budget">gift-card picks by budget</a>.</li>'
      + f'<li><b>Preorder:</b> {_j_nau} (prerelease Jan 29–Feb 4, 2027; release Feb 5, 2027) and the four {_j_nauc} (Feb 5, 2027, $49.99 MSRP). '
        f'No verdict yet: wait on most Nauctis sealed product until full previews, and wait for Commander decklists. '
        f'{plink(_j_dark, "Marvel: Darkhold Destiny")} and its Commander decks follow on Apr 9, 2027 (no verdict yet).</li>'
      + f'<li><b>Next Secret Lair drop:</b> {_j_secret}</li>'
      + '</ul></div>')

    _j_rows = [
      ("Released Nov 13, 2026", f'{plink(nv_st)} and {plink(nv_cmd)}',
       nv_prices(nv_st) + "; Commander: " + nv_prices(nv_cmd),
       f"Buy; Commander: {_cmd_settled}",
       f"{_st_settled} Play Booster boxes and Bundles: buy at or below the Nov 9, 2026 street prices. Commander: {_cmd_settled}. Don't pay above MSRP."),
      ("Released Nov 9, 2026", plink(nv_ph, short_name(nv_ph)), "$29.99 non-foil / $39.99 foil per drop",
       nv_label(nv_ph, "buy", "Buy"),
       f"{_ph_settled} Wizards lists the sale from Nov 9, 2026, while supplies last; US orders are Shipping (Dec 17, 2026 – Mar 17, 2027)."),
      ("Feb 5, 2027 (preorder)", f'{_j_nau} and {_j_nauc}',
       nv_prices(nv_nau_set, labels=("Booster Pack", "Collector Booster", "Bundle")) + "; Commander: " + nv_prices(nv_nau_cmd),
       "No verdict yet",
       "Wait on most Nauctis sealed product until full previews. Four decks: Merfolk Regiment, Terrors of the Abyss, Blood in the Water, and Seal the Deal, at $49.99 MSRP each ($79.99 all-foil Premium Edition). Full decklists: TBA as of Jan 1, 2027. Wait for lists."),
      ("Apr 9, 2027 (preorder)", f'{plink(_j_dark, "Marvel: Darkhold Destiny")} and {plink(_j_dark_cmd, "Darkhold Destiny Commander decks")}',
       "See 2027 MTG preorder prices below",
       "No verdict yet",
       "Four Commander decks: Strange Academy, Gods of Asgard, Midnight Sons, and Lords of Hel. No verdict yet."),
    ]
    g_dec_html = (
      f'<h2 id="{G_DEC_ID}">What to buy now and preorder in January 2027</h2>'
      + f'<p><small>2027 release dates and Nauctis and Star Trek MSRPs checked Jan 1, 2027 · Sources: '
        f'<a href="{nv_st["source"]}" rel=nofollow>Wizards: Star Trek</a>, '
        f'<a href="{nv_nau_set["source"]}" rel=nofollow>Wizards: Nauctis</a>, '
        f'<a href="{_j_wpn}" rel=nofollow>WPN: Nauctis</a>, '
        f'<a href="{_j_dark["source"]}" rel=nofollow>Wizards: Darkhold Destiny</a></small></p>'
      + '<h3>Still-buyable products from Oct–Dec 2026</h3>'
      + '<p>These products released at the end of 2026. Check current store stock before buying; our published verdicts are unchanged. MSRP is Wizards\' price (store prices vary).</p>'
      + '<table><tr><th>Date</th><th>Product</th><th>MSRP</th><th>Buy / Wait / Skip</th><th>Why</th></tr>'
      + "".join(f"<tr><td>{E(d)}</td><td>{p}</td><td>{E(m)}</td><td><b>{E(v)}</b></td><td>{E(w)}</td></tr>" for d, p, m, v, w in _j_rows[:2])
      + '</table>'
      + '<h3>Preorders for January 2027</h3>'
      + '<table><tr><th>Date</th><th>Product</th><th>MSRP</th><th>Buy / Wait / Skip</th><th>Why</th></tr>'
      + "".join(f"<tr><td>{E(d)}</td><td>{p}</td><td>{E(m)}</td><td><b>{E(v)}</b></td><td>{E(w)}</td></tr>" for d, p, m, v, w in _j_rows[2:])
      + '</table>'
      + f'<p>See {_j_jan} and the {_j_prices} table in our 2027 guide, plus deck details on our {_j_nauc} page. '
        f'The status of every Oct–Dec 2026 product is in <a href="#2026-in-review">2026 in review</a>.</p>'
      + f'<p>Street prices for Star Trek products are in <a href="#star-trek-preorder-prices">Star Trek preorder prices, Nov 9</a>, in the archived November section below. '
        f'The <a href="#{G_NOV_ID}">November 2026 buy/preorder table</a> is kept further down this page.</p>')

    g_q1_bridge_html = g_q1_bridge_html.replace(
        '<h2 id="q1-2027-preorders">Late Dec 2026 → Q1 2027 preorder picks</h2>',
        '<h2 id="q1-2027-preorders">Q1 2027 preorder picks</h2>')
    g_q1_bridge_html = g_q1_bridge_html.replace(
        checked({"last_checked": XMAS_CHECKED, "source": nv_nau_set["source"], "field_sources": {"star trek": nv_st["source"], "secret lair": SL_SHIP_SRC}}),
        checked({"last_checked": "2027-01-01", "source": nv_nau_set["source"], "field_sources": {"star trek": nv_st["source"], "secret lair": SL_SHIP_SRC}}))
    g_q1_bridge_html = g_q1_bridge_html.replace("checked Dec 25, 2026) lists US orders", "checked Jan 1, 2027) lists US orders")

    # Keep the existing Sol Ring details, rewritten in past tense, inside the demoted holiday recap.
    _j_sol = (f'<p id="lgs-sol-ring"><b>Promo for players: free Sol Ring at local game stores (from Dec 11, 2026).</b> '
              f'Wizards\' Love Your Local Game Store promotion returned Dec 11, 2026 in North America, Asia-Pacific and Japan (Jan 8, 2027 elsewhere): '
              f'customers who spent $50 on Magic sealed product in one in-person visit at a participating WPN store received one traditional foil retro-frame Sol Ring promo. '
              f'One per customer, in-store only (not shipped orders), event entry fees didn\'t count, and Wizards announced no end date: stores hand them out while supplies last. '
              f'Whether a preorder counted was up to each store. Source: <a href="{LYLGS_SRC}" rel=nofollow>Wizards, Dec 4, 2026</a> (re-read Jan 1, 2027).</p>')
    g_promo_html = (
      '<h2 id="holiday-promo-2026">MTG holiday card &amp; promo 2026 (recap)</h2>'
      + g_hcard_answer
      + f"<p><b>Holiday card:</b> there was one, but not as a product. In \"The 2026 Magic: The Gathering Holiday Promo Card\" ({_hcard_link}), Wizards said: \"we're excited to share this special holiday promo card with the stores, employees, partners, and friends of Wizards of the Coast.\" "
      "The card was Feldon's Candy Cane (traditional foil promo). Wizards added that \"some stores will be receiving this beautiful Bloomburrow holiday promo\" (Heroes of Bloomburrow, traditional foil) for supporting organized play. The announcement listed no way to buy either card.</p>"
      + "<p><b>Holiday bundle or gift box:</b> none was announced. We checked Wizards' news and announcements, its products page and official X accounts on Dec 25, 2026.</p>"
      + _j_sol
      + '<p>Spending a holiday gift card? See <a href="#gifts-by-budget">gift-card picks by budget (January 2027)</a>.</p>')

    # Gift-card tiers: official MSRPs re-checked Jan 1, 2027. Unrechecked street prices are dropped.
    for _old, _new in (
        (" (one store listed it at $39.99 on Nov 9, 2026, and prices change)", ""),
        (" (lowest seen Nov 9, 2026: Klingon Fury at $44.99)", ""),
        (" The store low was $100.00 on Nov 9, 2026.", ""),
    ):
        if _old not in _gb_html:
            raise SystemExit("gift-card price text not found: " + _old)
        _gb_html = _gb_html.replace(_old, _new)
    g_missed_html = g_missed_html.replace("What's next after December 2026:", "Next MTG set (January 2027):")

    _j_status = {
      "secret-lair-corn-maze-superdrop": ("Oct 12, 2026", "Released; US orders Shipping (Dec 15, 2026 – Mar 15, 2027)."),
      "mystery-booster-commander-edition": ("Oct 19, 2026", "Sold out; first sold only inside Festival in a Box: Atlanta 2026."),
      "secret-lair-atlanta": ("Oct 19, 2026", "Sold out; US orders listed as Shipping."),
      "secret-lair-chaos-vault-reality-fracture": ("Oct 23, 2026", "Retail release date passed; Wizards had reported a global delay, with timing varying locally."),
      "secret-lair-strange-school": ("Oct 26, 2026", "Sold out on launch day; Chaos Vault US orders listed as Shipping."),
      "secret-lair-duality-distorted": ("Oct 26, 2026", "Sold out on launch day; Chaos Vault US orders listed as Shipping."),
      "secret-lair-reality-fracture-bundle-bundles": ("Oct 26, 2026", "Sold out on launch day; Chaos Vault US orders listed as Shipping."),
      "countdown-kit-marvels-history-of-heroes": ("Nov 2, 2026", "Sold out as of Nov 9, 2026; US orders listed as Shipping."),
      "secret-lair-star-trek-set-phasers-superdrop": ("Nov 9, 2026", "Released; sale listed while supplies last, US orders Shipping (Dec 17, 2026 – Mar 17, 2027)."),
      "star-trek": ("Nov 13, 2026", "Released; some products had regional delays."),
      "star-trek-commander": ("Nov 13, 2026", "Released; Wizards had noted that some decks could arrive after Nov 13."),
      "secret-lair-extra-life-rise-of-the-polygons": ("Nov 16, 2026", "Official sale ended Nov 30, 2026 at 1 a.m. PT; US preprinted stock Shipping, preorder stock In Production."),
      "secret-lair-my-arrakis-my-superdrop": ("Nov 30, 2026", "Released; some editions were sold out as of Dec 5, 2026; orders listed as Shipping."),
      "spider-mania-commander": ("leaked date Dec 4, 2026", "Did not release; the leaked date passed, and Wizards had not announced it as of Jan 1, 2027 (unconfirmed leak)."),
      "zeta-set-rerelease": ("Dec 9, 2026", "Re-release window closed Dec 10, 2026; US orders estimated to ship Aug – Nov 2027 (Pre-Production)."),
      "secret-lair-marvel-doomsdrop": ("Dec 16, 2026", "Released Dec 16, 2026; Wizards lists the sale window as while supplies last, and US orders as Shipping (Dec 18, 2026 – Mar 18, 2027)."),
    }
    _j_missing = [r["slug"] for r in g_items if r["slug"] not in _j_status]
    if _j_missing:
        raise SystemExit("2026 review is missing products: " + ", ".join(_j_missing))
    g_review_html = (
      '<h2 id="2026-in-review">2026 in review: Oct–Dec at a glance</h2>'
      + f'<p><small>Shipping statuses: Wizards\' <a href="{SL_SHIP_SRC}" rel=nofollow>Secret Lair shipping-status page</a> (updated Dec 16, 2026; checked Jan 1, 2027). '
        '"Shipping" means orders are going out, not that every order arrived. Older stock dates are the last recorded store checks.</small></p><ul>'
      + "".join(f'<li>{plink(r, short_name(r))} ({_j_status[r["slug"]][0]}): {_j_status[r["slug"]][1]}</li>' for r in g_items)
      + '</ul>')

    # FAQs for the January 2027 rollover.
    _j_pre = (
      f"For January 2027: {plink(nv_nau_set, 'Nauctis: The Sunken Realm')} releases Feb 5, 2027 (prerelease Jan 29–Feb 4, 2027), "
      f"alongside four {plink(nv_nau_cmd, 'Nauctis Commander decks')} ($49.99 MSRP each): Merfolk Regiment, Terrors of the Abyss, Blood in the Water, and Seal the Deal. "
      "Neither has a verdict yet: hold most Nauctis preorders until full previews, and wait for Commander decklists (TBA as of Jan 1, 2027). "
      f"{plink(_j_dark, 'Marvel: Darkhold Destiny')} and its four {plink(_j_dark_cmd, 'Darkhold Destiny Commander decks')} release Apr 9, 2027; no verdict yet, and there's no need to preorder blind this early. "
      f"If you want something now, Star Trek is in stores: {_st_settled} Commander: {_cmd_settled}. See {_j_jan} and {_j_prices}.")
    _j_products = [r for r in g_items if r["status"] == "confirmed"]
    _j_came_out = ("; ".join(f'{plink(r, short_name(r))} ({nice_date(r)})' for r in _j_products)
                   + f'. The rumored {plink(_spm, "Spider-Mania Commander Deck")} did not release.')
    _j_replace = {
      "Is there an MTG holiday card or holiday bundle in 2026?": (
        "Was there an MTG holiday card, holiday bundle or holiday promo in 2026?",
        "Yes for the card and a store promo, no for a retail bundle. On Dec 14, 2026, Wizards announced Feldon's Candy Cane, a traditional foil promo card shared with the stores, employees, partners and friends of Wizards (not sold at retail), and said some stores would also receive a Bloomburrow holiday promo, Heroes of Bloomburrow. "
        "For players, Wizards' Love Your Local Game Store Sol Ring promo started Dec 11, 2026 in North America: spending $50 on Magic sealed product at a participating WPN store in one in-store visit earned one traditional foil retro-frame Sol Ring, while supplies last (one per customer). "
        "Wizards had announced no 2026 holiday bundle or gift box as of our Dec 25, 2026 check."),
      "What is the next Magic: The Gathering set releasing after December 2026?": (
        "What is the next MTG set after 2026?",
        f"{_j_nau}, releasing Feb 5, 2027 (confirmed by Wizards and WPN, checked Jan 1, 2027), with local game store prerelease events Jan 29–Feb 4, 2027. The four {_j_nauc} release the same day."),
      "Is there a Spider-Mania holiday Commander deck coming out in December 2026?": (
        "Did a Spider-Mania holiday Commander deck come out in December 2026?",
        f"No. As of Jan 1, 2027, the {plink(_spm, 'Spider-Mania holiday Commander deck')} did not release in December 2026. The leaked Dec 4, 2026 date passed with no official announcement, no release, and no legitimate preorders; it remains an unconfirmed leak, and our call is Wait."),
      "Can you still buy Marvel: Doomsdrop or The Zeta Set re-release?": (
        "Can you still buy Marvel: Doomsdrop or The Zeta Set re-release?",
        "Marvel: Doomsdrop went on sale Dec 16, 2026 at MagicSecretLair.com. Wizards' shipping-status page (checked Jan 1, 2027) lists its sale window as while supplies last, with US orders Shipping Dec 18, 2026 – Mar 18, 2027. "
        f"Our last store check showed {_doom_cta if _doom_cta else 'no confirmed stock'}; current stock is TBA as of Jan 1, 2027. Our call: Wait. "
        "The Zeta Set re-release's 24-hour sale window closed Dec 10, 2026, with US orders estimated to ship Aug – Nov 2027."),
      "Which MTG products are worth preordering this month?": ("Which MTG products are worth preordering this month?", _j_pre),
    }
    _j_drop = {
      "Is there an MTG holiday promo in 2026?",
      "What is the next MTG set after 2026?",
      "What MTG products are worth preordering in late December 2026?",  # merged into the January "this month" answer
      "Should I wait for Black Friday to buy MTG Star Trek?",
    }
    g_faq = [_j_replace.get(q, (q, a)) for q, a in g_faq if q not in _j_drop]
    g_faq.append(("What MTG products came out in October–December 2026?", _j_came_out))

g_body = (f'<nav class=bc aria-label=Breadcrumb><a href="{BASE}/">MTG Drops</a> › <a href="{BASE}/guides/">Guides</a> › Fall/Holiday 2026</nav><h1>{E(G_H1)}</h1>'
  f'<p class=about><small><b>About MTG Drops:</b> {E(ABOUT)}</small></p>'
  f'<p><b>Last updated:</b> {tdate()} · {len(g_items)} products from October to December 2026</p>'
  + ((f"<p id=\"january-2027-intro\"><b>Jan 1, 2027:</b> Oct–Dec 2026 is over. Here's what came out, what's still worth buying, and what to preorder in January 2027. "
     f'The next set is {plink(nv_nau_set, "Nauctis: The Sunken Realm")}, releasing <b>Feb 5, 2027</b>, with prerelease events <b>Jan 29 – Feb 4</b> '
     f'(<a href="{nv_nau_set["source"]}" rel=nofollow>Wizards</a>, <a href="https://wpn.wizards.com/en/news/nauctis-the-sunken-realm-dates-and-details" rel=nofollow>WPN</a>; checked Jan 1, 2027). '
     f'Jump to the <a href="#2026-in-review">2026 in review</a> or the <a href="#gifts-by-budget">January 2027 gift-card picks</a>.</p>' + g_jan_buttons)
     if G_JAN27 else (
  f'<p>Every Magic: The Gathering product on our calendar for October, November and December 2026: sets, Commander decks, Secret Lair drops, bundles and special releases, with release dates, MSRPs and our buy/skip verdict. Secret Lair sales are tracked on the <a href="{BASE}/secret-lair.html">Secret Lair hub</a>, and November\'s biggest release has its own <a href="{BASE}/guides/star-trek-mtg-release-guide.html">Star Trek release guide</a>. Looking further ahead? See the <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>. Deciding what to lock in now? '
  + (f'Spending a holiday gift card or planning your next preorder? Start with <a href="#{G_DEC_ID}">what to buy or preorder in late December 2026</a>, then our <a href="#q1-2027-preorders">Q1 2027 preorder bridge (Nauctis, Feb 5)</a>, or check the <a href="#holiday-promo-2026">2026 holiday card answer</a>.</p>'
     if G_LEAD_IS_DEC else
     f'Start with <a href="#{G_NOV_ID}">what to buy or preorder in November 2026</a>, then <a href="#{G_BF_ID}">Black Friday 2026: buy now or wait</a>.</p>')
  ))
  + ((g_still_buy_html if G_JAN27 else g_hcard_answer + g_still_buy_html) if G_DEC_HOLIDAY else "")
  + (g_dec_html if G_LEAD_IS_DEC else "")
  + g_q1_bridge_html
  + ("" if G_JAN27 else g_promo_html)
  + g_xmas_html
  + ("" if G_LEAD_IS_DEC else g_nov_html)
  + ("" if G_LEAD_IS_DEC else g_bf_html)
  + f'<h2 id="gifts">{'Gift-card picks for January 2027' if G_JAN27 else 'Post-Christmas &amp; gift-card picks'}</h2>' + (f'<p>Buy-rated fall/holiday 2026 picks already in stores, plus Q1 2027 preorders to put a holiday gift card toward. '
     + (f'Our archived <a href="#{G_BF_ID}">{g_bf_h2}</a> sits below the monthly archive.</p><ul>'
        if G_BF_PASSED else
        f'For whether to buy one now or wait until Black Friday, see <a href="#{G_BF_ID}">{g_bf_h2}</a>.</p><ul>')
     + "".join(f'<li><a href="{BASE}/p/{r["slug"]}.html">{E(short_name(r))}</a> ({nice_date(r)}): for {E(r["gift_for"])}.</li>' for r in g_gifts) + "</ul>"
     + (f'<h3 id="gifts-by-budget">{'Gift-card picks by budget (January 2027)' if G_JAN27 else 'Gift-card picks by budget (late December 2026)'}</h3><p>Published verdicts and Q1 2027 preorder options sorted by price. MSRP is Wizards\' price. {'Prices checked Jan 1, 2027. Current store prices and stock vary; check the retailer.' if G_JAN27 else 'Street prices are dated checks, not a live feed.'} Buttons are affiliate links.</p>' + _gb_html + g_missed_html if G_DEC_HOLIDAY and _gb_html else "")
     if g_gifts else "<p>No buy-rated products this season yet.</p>")
  + (g_review_html if G_JAN27 else "")
  + "".join(f"<h2>{g_month_name(m)}</h2>"
  + (f'<p>The {plink(_spm)} is listed here for Dec 4, 2026 as an <b>unconfirmed leak</b>, not an official Wizards announcement. See that page for what press reports of the leak say, and what still has no official source.</p>' if m == "2026-12" and _spm.get("status") != "confirmed" else "")
  + ("".join(guide_item(r) for r in rs) if rs else "<p>Nothing scheduled yet.</p>") for m, rs in g_by.items())
  + (g_promo_html if G_JAN27 else "")
  + (g_bf_html if G_LEAD_IS_DEC else "")
  + (g_nov_html if G_LEAD_IS_DEC else "")
  + ("<h2>Announced, no date yet</h2><p>Announced but not yet scheduled, so these may or may not land before the end of 2026.</p>" + "".join(guide_item(r) for r in g_tba) if g_tba else "")
  + f'<p class=disc><small>{DISCLOSURE_HTML}</small></p>'
  + "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{a}</p>" for q, a in g_faq)
  + f"<h2>Get the weekly release email</h2><p>What's Dropping covers what's releasing next, date and price changes, and a buy-or-skip verdict for each product.</p>{FORM}<p><small>Last updated: {tdate()}</small></p>")
g_list = g_items + g_tba
# This page's JSON-LD: Article + FAQPage + both ItemLists + BreadcrumbList (+ Organization).
# Retailer sale windows stay in the HTML / BF ItemList. Do not add Product, Review,
# AggregateRating, Rating, Offer, or Event. dateModified lives on the Article so the build
# can still stamp it when the page hash changes (visible "Last updated" uses the same date).
g_ld = [
 {"@context": "https://schema.org", "@type": "Article", "headline": G_H1, "url": g_url, "mainEntityOfPage": g_url, "image": OG_IMAGE, "datePublished": G_PUBLISHED, "dateModified": PD,
  "author": {"@id": f"{SITE_URL}/#org"}, "publisher": {"@id": f"{SITE_URL}/#org"}, "isPartOf": {"@id": f"{SITE_URL}/#website"},
  "description": ("Every Magic: The Gathering product releasing October to December 2026, with dates, prices, buy/skip verdicts, a December 2026 buy/preorder table, dated Star Trek street prices, a Black Friday 2026 recap and holiday gift picks."
                  if G_LEAD_IS_DEC else
                  "Every Magic: The Gathering product releasing October to December 2026, with dates, prices, buy/skip verdicts, a November 2026 buy/preorder table, dated Star Trek street prices, Black Friday buy-now-or-wait calls and holiday gift picks.")},
 {"@context": "https://schema.org", **ORG},
 {"@context": "https://schema.org", "@type": "ItemList", "name": "MTG releases, October to December 2026", "numberOfItems": len(g_list),
  "itemListElement": [{"@type": "ListItem", "position": i+1, "url": f"{SITE_URL}/p/{r['slug']}.html", "name": r["name"]} for i, r in enumerate(g_list)]},
 {"@context": "https://schema.org", "@type": "ItemList", "name": g_bf_h2, "numberOfItems": len(bf_rows),
  "itemListElement": [{"@type": "ListItem", "position": i+1, "name": plain(c), "description": p + " Call: " + v + ". " + plain(w)} for i, (c, p, v, w) in enumerate(bf_rows)]},
 {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
   {"@type": "ListItem", "position": 1, "name": "MTG Drops", "item": f"{SITE_URL}/"},
   {"@type": "ListItem", "position": 2, "name": "Guides", "item": f"{SITE_URL}/guides/"},
   {"@type": "ListItem", "position": 3, "name": "Fall/Holiday 2026 MTG releases", "item": g_url}]},
 {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in g_faq]},
]
def _ld_types(o, acc):
    if isinstance(o, dict):
        t = o.get("@type")
        if isinstance(t, str): acc.add(t)
        elif isinstance(t, list): acc.update(t)
        for v in o.values(): _ld_types(v, acc)
    elif isinstance(o, list):
        for v in o: _ld_types(v, acc)
_g_types = set(); _ld_types(g_ld, _g_types)
_G_LD_OK = {"ItemList", "BreadcrumbList", "ListItem", "Article", "FAQPage", "Question", "Answer", "Organization", "Brand", "WebSite"}
_G_LD_BAN = {"Review", "AggregateRating", "Rating", "Event"}
if _g_types & _G_LD_BAN:
    raise SystemExit("fall guide JSON-LD must not include Review/AggregateRating/Rating/Event: " + str(sorted(_g_types & _G_LD_BAN)))
if _g_types - _G_LD_OK:
    raise SystemExit("fall guide JSON-LD has unexpected types: " + str(sorted(_g_types - _G_LD_OK)))
G_DESC = (
 "What MTG to buy or preorder in December 2026: holiday gift picks, Star Trek and Nauctis prices, and every Oct–Dec 2026 release with buy/skip calls."
 if G_LEAD_IS_DEC else
 "What MTG to buy or preorder in November 2026, with Star Trek street prices, plus holiday gift picks and every Oct–Dec release."
)
if not 70 <= len(G_DESC) <= 160:
    raise SystemExit(f"fall guide meta_desc length {len(G_DESC)} not in 70-160: {G_DESC!r}")
page(G_TITLE, G_DESC, g_body, G_SLUG, g_ld)
_g_html = open(os.path.join("dist", G_SLUG)).read()
_assert_faq_match(_g_html, "<h2>FAQ</h2>")
if "Wait on a Star Trek Play Booster box or Bundle" in _g_html:
    raise SystemExit("fall guide still says Wait on a Star Trek Play Booster box or Bundle")
if "Proposed" in _g_html:
    raise SystemExit("Proposed copy still on the fall guide")
if not G_JAN27 and "Buy now on a Star Trek Play Booster box or Bundle" not in _g_html:
    raise SystemExit("fall guide FAQ is missing the Buy now Star Trek box/Bundle call")
_g_head = _g_html.split("</head>", 1)[0]
_g_main = re.search(r"<main>(.*)</main>", _g_html, flags=re.S)
_g_main = _g_main.group(1) if _g_main else _g_html
_g_first_h2 = re.search(r"<h2[^>]*>.*?</h2>", _g_main)
_g_first_h2 = _g_first_h2.group(0) if _g_first_h2 else ""
if G_LEAD_IS_DEC:
    if "What MTG to buy or preorder in December 2026" not in _g_head and G_DESC not in _g_head:
        raise SystemExit("fall guide meta/og is not the December frame")
    if "Black Friday 2026 buy-now-or-wait" in _g_head:
        raise SystemExit("fall guide meta still has Black Friday buy-now-or-wait phrasing")
    if ("What to buy now and preorder in January 2027" if G_JAN27 else "What MTG to buy or preorder in December 2026") not in _g_first_h2:
        raise SystemExit("fall guide first H2 is not December: " + _g_first_h2)
    if "<h2>November 2026</h2>" not in _g_html:
        raise SystemExit("fall guide lost the November 2026 month section")
    if "spider-mania-commander" in "".join(p for _, p, *_ in dec_rows):
        raise SystemExit("December lead table should not include Spider-Mania")
    if G_BF_PASSED:
        if "Black Friday 2026 recap" not in _g_html:
            raise SystemExit("fall guide is missing the Black Friday recap heading")
        if _g_html.find('<h2 id="gifts">') > _g_html.find(f'<h2 id="{G_BF_ID}">'):
            raise SystemExit("Black Friday recap should sit below the gift picks")
else:
    if "What MTG to buy or preorder in November 2026" not in _g_first_h2:
        raise SystemExit("fall guide first H2 is not November: " + _g_first_h2)
# ---- Guide 2: Star Trek release guide (facts from Wizards' Collecting Star Trek article and WPN product listing; verdicts from releases.json) ----
ST_SRC = {"collect": "https://magic.wizards.com/en/news/feature/collecting-star-trek",
          "wpn": "https://wpn.wizards.com/en/products/star-trek"}
st_set = next(r for r in data if r["slug"] == "star-trek"); st_cmd = next(r for r in data if r["slug"] == "star-trek-commander")
ST_SLUG = "guides/star-trek-mtg-release-guide.html"; st_url = url(ST_SLUG)
ST_TITLE = "MTG Star Trek Release Guide: Prices, What to Buy | MTG Drops"
ST_H1 = f"Magic: The Gathering | Star Trek Release Guide ({nice_date(st_set)})"
ST_PUBLISHED = "2026-10-19"
def st_a(k, t="Wizards"): return f'<a href="{ST_SRC[k]}">{E(t)}</a>'
# Every product and MSRP below is from Wizards' Collecting article (MSRP list) and matches the WPN product listing.
ST_PRODUCTS = [
 ("Play Booster", 6.99, "14 cards: 7 commons (a stardates card replaces a common in 1 of 25 packs), 3 uncommons, 1 wildcard, 1 traditional foil of any rarity, 1 rare or mythic rare, 1 land, plus a double-sided token. 30 per box."),
 ("Collector Booster", 37.99, "15 cards, mostly foils and Booster Fun: 5 traditional foil commons, 3 traditional foil uncommons, 1 foil common or uncommon, 1 traditional foil basic, 1 traditional foil rare/mythic, 1 extended-art rare/mythic, 3 Booster Fun rares/mythics (1 foil), plus an art card or foil token. 12 per box. The only place the 7 actor-signed headliner cards appear."),
 ("Bundle", 69.99, "9 Play Boosters, 15 traditional foil + 15 non-foil basic lands (5 full-art in each), 1 traditional foil promo card, oversized spindown life counter, card-storage box, 2 reference cards."),
 ("Beam Me Up Bundle", 99.99, "8 Play Boosters, 1 Collector Booster, 2 of 8 traditional foil Spacecraft schematic promo cards, the same 30 lands and accessories as the Bundle."),
 ("Draft Night", 119.99, "12 Play Boosters, 1 Collector Booster, 90 basic lands, 10 double-sided tokens and a draft insert."),
 ("Scene Box (each)", 41.99, "Two versions (Enterprise-Q and Divergent Timeline): 3 Play Boosters, 6 traditional foil borderless scene cards, 6 art cards and a display easel."),
 ("Commander Deck (each)", 74.99, "Four decks; each is a ready-to-play 100-card deck with a traditional foil borderless face commander, 32 new-to-Magic cards, 10 double-sided tokens and a deck box."),
 ("Collector's Edition Commander Deck (each)", 159.99, "The same 100 cards in surge foil, including the face commander and the 10 tokens."),
]
ST_DECKS = [("Federation Fleet", "Jean-Luc Picard", "strengthen your crew and charge your starships"),
            ("Landing Party", "Commander Spock", "bonuses for controlling differently named lands, plus landfall"),
            ("Klingon Fury", "Worf", "attack several opponents at once to grow your Warriors"),
            ("We Are the Borg", "the Borg Queen", "Borg tokens and assimilating your opponents' creatures")]
ST_DATES = [("Prerelease events (local game stores)", "Nov 6–12, 2026"), ("MTG Arena release", "Nov 10, 2026"), ("Global tabletop release", "Nov 13, 2026"),
            ("MagicCon: Atlanta and World Championship 32", "Nov 13–15, 2026"), ("Magic Presents: To Boldly Go", "Nov 13, 2026 – Jan 28, 2027"),
            ("Commander Party, Round 1", "Nov 20–26, 2026"), ("Commander Party, Round 2", "Dec 11–17, 2026")]
pb = next(p for p in ST_PRODUCTS if p[0] == "Play Booster")[1]; cb = next(p for p in ST_PRODUCTS if p[0] == "Collector Booster")[1]
st_math = [("Bundle", f"9 Play Boosters alone are {fmt({'usd': 9*pb})} at MSRP, so the Bundle's {fmt({'usd': 69.99})} adds lands, a foil promo, a spindown and a storage box for about {fmt({'usd': 69.99-9*pb})}."),
           ("Beam Me Up Bundle", f"{fmt({'usd': 99.99})}, {fmt({'usd': 30.00})} more than the Bundle: you swap 1 Play Booster for 1 Collector Booster ({fmt({'usd': cb})} MSRP) and get 2 Spacecraft schematic promos instead of the single Bundle promo."),
           ("Draft Night", f"12 Play Boosters plus 1 Collector Booster are {fmt({'usd': 12*pb+cb})} at MSRP; the box is {fmt({'usd': 119.99})} and adds 90 lands and tokens.")]
st_vs = {"buy": "Buy", "wait": "Wait", "skip": "Skip", "mixed": "Mixed"}
st_faq = [
 (tense(st_set, "When does MTG Star Trek release?", "When did MTG Star Trek release?"),
  tense(st_set, f"The global tabletop release is {nice_date(st_set)}. Prerelease events run Nov 6–12, 2026, and the set arrives on MTG Arena on Nov 10, 2026 (Wizards).",
        f"The global tabletop release was {nice_date(st_set)}. Prerelease events ran Nov 6–12, 2026, and the set arrived on MTG Arena on Nov 10, 2026 (Wizards).")),
 ("How much does MTG Star Trek cost?", "Wizards' MSRPs: " + "; ".join(f"{n} {fmt({'usd': u})}" for n, u, _ in ST_PRODUCTS) + ". Store prices vary."),
 ("What are the Star Trek Commander decks?", "Four decks: " + "; ".join(f"{n} (led by {c}: {t})" for n, c, t in ST_DECKS) + f". Each is {fmt({'usd': 74.99})}, or {fmt({'usd': 159.99})} for the surge foil Collector's Edition."),
 ("Is MTG Star Trek legal in Standard?", "Yes. The main set (TRK) is legal in all formats. The Commander decks (TRC) and the stardates reprints (SDS) are legal in Commander, Legacy and Vintage, and individual cards are also legal wherever they were already legal (Wizards)."),
 ("Where do you find the signed Star Trek cards?", "Only in Collector Boosters. There are 7 different actor-signed headliner cards, about 250 copies of each, in Collector Boosters of any language (the signed cards are always in English). Wizards has not published per-pack odds."),
 ("Is there a Star Trek Beginner Box?", "Not any more: Wizards removed the Beginner Box from its Star Trek product article after the product was cancelled."),
 ("What should I buy from MTG Star Trek?", f"Our verdict on the set: {st_vs.get(st_set.get('verdict'), 'no verdict yet')}, for {st_set.get('gift_for', 'drafting and Trek fans')}. On the Commander decks: {st_vs.get(st_cmd.get('verdict'), 'no verdict yet')}, for {st_cmd.get('gift_for', 'Commander players')}."),
 ("What should I buy from Star Trek at today's street prices?",
  "Based on the cheapest open US preorders MTG Compare showed on Nov 9, 2026. "
  "Buy: Play Boosters ($4.00 versus the $6.99 MSRP), the Play Booster box ($100 versus the $209.70 pack-math MSRP), the Bundle ($39.99 versus the $69.99 MSRP), Draft Night ($81.99 versus the $119.99 MSRP), and regular Commander decks at or below the $74.99 MSRP (lowest $44.99). "
  "Buy the Beam Me Up Bundle at the $99.99 MSRP; Wait above that. "
  "Skip Collector Boosters above the $37.99 MSRP (street $39.99) and Skip the Collector Booster box as sealed speculation unless you are chasing signed headliners (street $449.99, just under the $455.88 pack-math MSRP). "
  "Wait on Scene Boxes — they are optional display products, and street lows are under the $41.99 MSRP. "
  "Skip Collector's Edition Commander decks above the $159.99 MSRP; some street lows are under MSRP, but that is not a new per-deck buy pick. "
  "The published set and Commander verdicts are unchanged. The cancelled Beginner Box is not in the table."),
]
if st_set.get("prerelease_verdict"): st_faq.append(("Should I buy a Star Trek prerelease kit?", st_set["prerelease_verdict"]))
st_pre = (f'<div class=card><h3 id="prerelease-kits">Prerelease kits</h3><p><span class=t>Buy / Wait / Skip</span> {E(st_set["prerelease_verdict"])}</p>'
          f'<p><small>Prerelease pack contents and dates per {st_a("collect")}.</small></p>{checked(st_set, with_sources=False)}</div>') if st_set.get("prerelease_verdict") else ""
ST_SKU_ID = "per-sku-wait-skip"
st_sku_rows = [
 ("Play Booster", fmt({"usd": _pb_usd}), "$4.00",
  "Collector Store, via MTG Compare (shipping at checkout).",
  "Buy at or below MSRP"),
 ("Play Booster box (30 packs)", fmt({"usd": _play_box_msrp}) + f" (30 × {fmt({'usd': _pb_usd})})", "$100.00",
  "1st Capital Gaming, via MTG Compare ($9.25 shipping).",
  "Buy"),
 ("Bundle", fmt({"usd": _bundle_msrp}), "$39.99",
  "Double Infinity Gaming, via MTG Compare ($9.90 shipping).",
  "Buy at or below MSRP"),
 ("Beam Me Up Bundle", fmt({"usd": _bmu_msrp}), "$99.99",
  "Gate City Games, via MTG Compare (shipping at checkout).",
  "Buy at MSRP, Wait above"),
 ("Draft Night", fmt({"usd": _draft_msrp}), "$81.99",
  "Double Infinity Gaming, via MTG Compare ($9.90 shipping).",
  "Buy at or below MSRP"),
 ("Collector Booster", fmt({"usd": _cpack}), "$39.99",
  "Constellation Collective Sacramento, via MTG Compare (shipping at checkout).",
  "Skip above MSRP"),
 ("Collector Booster box (12 packs)", fmt({"usd": _coll_box_msrp}) + f" (12 × {fmt({'usd': _cpack})})", "$449.99",
  "Cadets Toys and Comics, via MTG Compare ($9.95 shipping). Just under pack-math MSRP.",
  "Skip as speculation"),
 ("Scene Box (each)", fmt({"usd": _scene_msrp}), "$31.95",
  "Lowest: Divergent Timeline at Poke-Collect ($9.95 shipping). Enterprise-Q was $31.99 at Gator's Card Den ($10.75 shipping).",
  "Wait"),
 ("Commander deck (regular, each)", fmt({"usd": _cmd_msrp}), "$44.99",
  "Lowest: Klingon Fury at Phantomich ($7.95 shipping). Also Landing Party $51.95 (Poke-Collect), Federation Fleet $52.93 (Cards N MO), We Are the Borg $60.00 (Littleroot Games — Dublin). No per-deck pick.",
  "Buy at or below MSRP"),
 ("Collector's Edition Commander deck (each)", fmt({"usd": _ce_msrp}), "$85.00",
  "Lowest: Klingon Fury at Vegas Singles (free shipping). Also Landing Party $134.99 (Blue Mist), Federation Fleet $159.99 (Black Vault Gaming), We Are the Borg $160 (Dynamic Card Collectors). No new per-deck buy pick.",
  "Skip above $159.99"),
]
st_sku_html = (
 f'<h2 id="{ST_SKU_ID}">Per-SKU Wait/Skip (street prices, Nov 9)</h2>'
 + checked({"last_checked": ST_PRE_CHECKED, "source": ST_PRE_PAGE, "field_sources": {"wizards": st_set["source"]}})
 + "<p>These per-SKU calls do not change the published set verdict (Buy for drafting and Trek fans; skip sealed speculation) "
 "or the published Commander verdict (buy regular decks; skip Collector's Editions at markup). "
 "Street lows are the cheapest open US preorders "
 f'<a href="{ST_PRE_PAGE}" rel=nofollow>MTG Compare</a> showed on Nov 9, 2026 '
 "(the page timestamp was Nov 8, 2026, 6:04 PM CT). Sold-out rows were ignored. "
 "Prices exclude tax; shipping is noted where the page quoted it. This table does not state a percent off. "
 "The cancelled Beginner Box is omitted even if a store still lists it. "
 f'Walmart Early Black Friday is Nov 12–15; see <a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html#black-friday-2026">Black Friday 2026: buy now or wait</a> for retailer windows. Amazon has not announced US Black Friday dates.</p>'
 + "<table><tr><th>Product</th><th>MSRP</th><th>Street low, Nov 9</th><th>Where we saw the low</th><th>Call</th></tr>"
 + "".join(f"<tr><td>{E(n)}</td><td>{E(m)}</td><td>{E(s)}</td><td>{E(w)}</td><td><b>{E(c)}</b></td></tr>" for n, m, s, w, c in st_sku_rows)
 + "</table>"
)
st_body = (f'<nav class=bc aria-label=Breadcrumb><a href="{BASE}/">MTG Drops</a> › <a href="{BASE}/guides/">Guides</a> › Star Trek</nav><h1>{E(ST_H1)}</h1>'
  f'<p class=about><small><b>About MTG Drops:</b> {E(ABOUT)}</small></p>'
  f'<p><b>Last updated:</b> {tdate()} · release {nice_date(st_set)} ({E(st_set["status"])})</p>'
  f'<p>Magic: The Gathering | Star Trek is a Universes Beyond set that {tense(st_set, 'releases', 'released')} on {nice_date(st_set)}, ahead of Star Trek\'s 60th anniversary. This guide covers every product, Wizards\' MSRPs, the four Commander decks, the key dates and what we think is worth buying. Facts are from Wizards\' {st_a("collect", "Collecting Magic: The Gathering | Star Trek")} article and the {st_a("wpn", "Wizards Play Network product listing")}; full product pages: <a href="{BASE}/p/{st_set["slug"]}.html">{E(st_set["name"])}</a> and <a href="{BASE}/p/{st_cmd["slug"]}.html">Star Trek Commander Decks</a>.</p>'
  "<h2>Key dates</h2><table><tr><th>Event</th><th>Date</th></tr>" + "".join(f"<tr><td>{E(a)}</td><td>{E(b)}</td></tr>" for a, b in ST_DATES) + f'</table><p><small>Dates per {st_a("collect")}.</small></p>'
  "<h2>Every product and price</h2><table><tr><th>Product</th><th>MSRP (USD)</th><th>What's inside</th></tr>" + "".join(f"<tr><td>{E(n)}</td><td>{fmt({'usd': u})}</td><td>{E(c)}</td></tr>" for n, u, c in ST_PRODUCTS)
  + f'</table><p><small>MSRPs and contents per {st_a("collect")} and the {st_a("wpn", "WPN listing")}. Stores set their own prices.</small></p>'
  "<h2>The four Commander decks</h2><p>Each deck is themed after a Star Trek crew, fleet or army (deck themes per Wizards' product descriptions):</p><ul>" + "".join(f"<li><b>{E(n)}</b>, led by {E(c)}: {E(t)}.</li>" for n, c, t in ST_DECKS)
  + f'</ul><p>Every deck is {fmt({"usd": 74.99})} MSRP, or {fmt({"usd": 159.99})} for the Collector\'s Edition, which has the same list in surge foil ({st_a("wpn")}).</p>'
  "<h2>Legality and mechanics</h2>"
  f'<p>The main set (TRK) is legal in all formats, including Standard. The Commander decks (TRC) and the 30 stardates reprints (SDS) are legal in Commander, Legacy and Vintage. New and returning mechanics include assimilate, face a dilemma, the federation ability word, and Spacecraft with station, returning from Edge of Eternities ({st_a("collect")}).</p>'
  "<h2>Booster Fun and chase cards</h2><ul>"
  "<li>7 actor-signed headliner cards, about 250 copies of each, only in Collector Boosters.</li>"
  "<li>30 stardates cards: reprints of cards from Magic's history with Star Trek art (non-foil in both booster types, traditional foil only in Collector Boosters).</li>"
  "<li>29 LCARS frame cards and all 10 shock lands in an LCARS frame (surge foil versions only in Collector Boosters).</li>"
  "<li>24 classic Enterprise poster-style cards and 25 borderless scene cards, plus 6 new-to-Magic scene cards in each Scene Box.</li>"
  f'</ul><p><small>Per {st_a("collect")}.</small></p>'
  "<h2>Event promos</h2>"
  f'<p>WPN Commander events give a Highly Illogical or Munitions Enthusiast promo; Magic Presents: To Boldly Go gives a traditional foil Solemn Simulacrum; Standard Showdown winners get a Burst Lightning or a second promo Wizards hasn\'t revealed yet. All while supplies last ({st_a("collect")}).</p>'
  "<h2>What to buy</h2>"
  f'<div class=card><h3><a href="{BASE}/p/{st_set["slug"]}.html">{E(st_set["name"])}</a></h3><p>{vtag(st_set)}{E(st_set["note"])}</p>' + (f'<p><b>Good gift for:</b> {E(st_set["gift_for"])}.</p>' if st_set.get("gift_for") else "") + f'{amz_btn(st_set)}</div>'
  + st_pre
  + f'<div class=card><h3><a href="{BASE}/p/{st_cmd["slug"]}.html">{E(st_cmd["name"])}</a></h3><p>{vtag(st_cmd)}{E(st_cmd["note"])}</p>' + (f'<p><b>Good gift for:</b> {E(st_cmd["gift_for"])}.</p>' if st_cmd.get("gift_for") else "") + f'{amz_btn(st_cmd)}</div>'
  "<h3>Value at MSRP</h3><p>Simple arithmetic from Wizards' MSRPs, so you can compare the boxes:</p><ul>" + "".join(f"<li><b>{E(a)}:</b> {E(b)}</li>" for a, b in st_math) + "</ul>"
  "<p>If you want to collect the signed cards or the surge foil Booster Fun, that is Collector Booster territory; for drafting or a first taste of the set, Play Boosters, a Bundle or Draft Night are the cheaper way in. Prices in stores often fall after release, so preordering mainly makes sense if you want the product on day one.</p>"
  + st_sku_html +
  f'<p class=disc><small>{DISCLOSURE_HTML}</small></p>'
  "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{E(a)}</p>" for q, a in st_faq)
  + f'<p>More releases: <a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html">every MTG product releasing this fall/holiday 2026</a>, the <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>, the <a href="{BASE}/secret-lair.html">Secret Lair drop schedule</a> and the full <a href="{BASE}/">release calendar</a>.</p>'
  + f"<h2>Get the weekly release email</h2><p>What's Dropping covers what's releasing next, date and price changes, and a buy-or-skip verdict for each product.</p>{FORM}<p><small>Last updated: {tdate()}</small></p>")
ST_DESC = "MTG Star Trek release guide: Nov 13, 2026 release date, every product and MSRP, the four Commander decks, key dates, signed cards and what to buy."
st_ld = [
 {"@context": "https://schema.org", "@type": "Article", "headline": ST_H1, "url": st_url, "mainEntityOfPage": st_url, "image": OG_IMAGE, "datePublished": ST_PUBLISHED, "dateModified": PD,
  "author": {"@id": f"{SITE_URL}/#org"}, "publisher": {"@id": f"{SITE_URL}/#org"}, "isPartOf": {"@id": f"{SITE_URL}/#website"},
  "about": {"@type": "Thing", "name": st_set["name"]}, "description": ST_DESC, "citation": list(ST_SRC.values())},
 {"@context": "https://schema.org", **ORG},
 {"@context": "https://schema.org", "@type": "ItemList", "name": "Magic: The Gathering | Star Trek products", "numberOfItems": 2,
  "itemListElement": [{"@type": "ListItem", "position": i+1, "url": f"{SITE_URL}/p/{r['slug']}.html", "name": r["name"]} for i, r in enumerate([st_set, st_cmd])]},
 {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
   {"@type": "ListItem", "position": 1, "name": "MTG Drops", "item": f"{SITE_URL}/"},
   {"@type": "ListItem", "position": 2, "name": "Guides", "item": f"{SITE_URL}/guides/"},
   {"@type": "ListItem", "position": 3, "name": "Star Trek release guide", "item": st_url}]},
 {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in st_faq]},
]
page(ST_TITLE, ST_DESC, st_body, ST_SLUG, st_ld)
_st_html = open(os.path.join("dist", ST_SLUG)).read()
_assert_no_banned(_st_html)
_assert_faq_match(_st_html, "<h2>FAQ</h2>")
if "Proposed" in _st_html:
    raise SystemExit("Proposed copy still on the Star Trek guide")
if "Buy at or below MSRP" not in _st_html or "Skip above $159.99" not in _st_html:
    raise SystemExit("Star Trek guide is missing published per-SKU calls")
if "street prices, Nov 9" not in _st_html or "mtgcompare.app" not in _st_html:
    raise SystemExit("Star Trek guide is missing the Nov 9 MTG Compare source note")
for _slug in ("star-trek", "star-trek-commander"):
    _phtml = open(os.path.join("dist", f"p/{_slug}.html")).read()
    if "Proposed" in _phtml:
        raise SystemExit("Proposed copy still on /p/" + _slug + ".html")
if "$100.00" not in open(os.path.join("dist", "guides/mtg-releases-fall-holiday-2026.html")).read():
    raise SystemExit("fall guide street-low table was not refreshed to the Nov 9 Play box low")
# ---- Guide 3: MTG 2027 release schedule (dates/notes from releases.json; set-count and MagicCon facts from Wizards' Jul 17, 2026 announcement) ----
Y_SRC = "https://magic.wizards.com/en/news/announcements/everything-announced-for-the-magic-multiverse-in-2027"
Y_BOOSTERS_SRC = "https://magic.wizards.com/en/news/announcements/updating-our-boosters-in-2027"
Y_ROTATION_SRC = "https://magic.wizards.com/en/news/announcements/banned-and-restricted-october-12-2026"
Y_SLUG = "guides/mtg-2027-release-schedule.html"; y_url = url(Y_SLUG)
# Dec 28, 2026 guide-routine re-check of Wizards/WPN pages (Nauctis product + collecting pages, WPN Nauctis dates,
# Darkhold Destiny announcement + product + WPN pages, Titanbreach product page, WPN products, Wizards news hub).
Y_RECHECKED = "2026-12-31"
Y_TITLE = "MTG Sets 2027: Release Schedule & Precons | MTG Drops"
Y_H1 = "MTG 2027 Release Schedule: Every Set and Commander Deck"
Y_PUBLISHED = "2026-10-24"
y_items = [r for r in data if dated(r) and r["release_date"][:4] == "2027"]
y_tba = [r for r in data if not dated(r) and r.get("announced_year") == 2027]
y_sets = [r for r in y_items if r["type"] in ("Main Set", "Universes Beyond")]
y_cmd = [r for r in y_items if r["type"] == "Commander Precon"]
y_months = sorted({r["release_date"][:7] for r in y_items})
def y_link(r): return E(r["name"]) if r.get("placeholder") else f'<a href="{BASE}/p/{r["slug"]}.html">{E(r["name"])}</a>'
def y_item(r):
    ps = r.get("prices") or []
    price = "; ".join(f"{p['label']}: {fmt(p)}" + (" (sold out)" if p.get("sold_out") else "") for p in ps) if ps else "TBA"
    win = f'<p><b>Also:</b> {E(r["window"])}</p>' if r.get("window") else ""
    return (f'<div class=card data-type="{E(r["type"])}"><span class=t>{E(r["type"])}</span>{badges(r)}<h3>{y_link(r)}</h3>'
            f'<p><b>Date:</b> {nice_date(r)}</p>{win}<p><b>Price:</b> {E(price)}</p><p>{vtag(r)}{E(r["note"])}</p>{"" if r.get("placeholder") else amz_btn(r)}</div>')
def y_when(r): return f"{short_name(r)} ({nice_date(r)}" + ("" if r["status"] == "confirmed" else f", {r['status']}") + ")"
y_first = y_sets[0] if y_sets else None
y_faq = []
nau_set_y = g_r("nauctis-the-sunken-realm"); nau_cmd_y = g_r("nauctis-commander")
def _y_price(r, label):
    for p in r.get("prices") or []:
        if p["label"] == label: return p["usd"]
    raise SystemExit(f"missing MSRP in releases.json: {r['slug']} {label}")
_n_bp_y = _y_price(nau_set_y, "Booster Pack"); _n_bbox_y = round(30 * _n_bp_y, 2)
if y_first: y_faq.append(("What is the first MTG set of 2027?", f"{y_first['name']}, releasing {nice_date(y_first)} ({y_first['status']})." + (f" {y_first['window']}." if y_first.get("window") else "")))
y_faq.append(("Which 2027 MTG sets have Commander precons?", ("Announced 2027 MTG Commander precons (Commander decks) so far: " + "; ".join(y_when(r) for r in y_cmd) + ".") if y_cmd else "None announced yet."))
y_pre = [r for r in y_items if r.get("window") and "reorder" in r["window"]]
y_faq.append(("Can you preorder 2027 MTG sets yet?", "Yes, some of them. As of Dec 31, 2026, Wizards lists Nauctis: The Sunken Realm and its four Commander decks (Feb 5, 2027) and Marvel: Darkhold Destiny and its Commander decks (Apr 9, 2027) as available for preorder from local game stores, TCGplayer, Amazon and elsewhere Magic is sold. Kamigawa: Titanbreach (Jun 4, 2027), Zhalfir and the later 2027 sets have no preorder details yet. None of the 2027 products has a final buy/skip verdict from us yet, because decklists, card previews or prices are still missing."))
y_faq.append(("What MTG sets come out in 2027?", "The 2027 MTG roadmap covers six sets: Nauctis: The Sunken Realm (Feb 5), Marvel: Darkhold Destiny (Apr 9), Kamigawa: Titanbreach (Jun 4), an unnamed Universes Beyond set (Aug 6, per our calendar's secondary sources), Zhalfir (Oct 1), and a second unnamed Universes Beyond set (Nov 19, secondary source), plus Star Wars announced Dec 8 for 2027 with no date yet. Wizards says 2027 has three Magic Multiverse sets and three Universes Beyond sets, alternating between the two, so not every 2027 set is announced yet. Source: Wizards of the Coast and StarWars.com. Last checked: Dec 31, 2026."))
y_faq.append(("How much is a Nauctis: The Sunken Realm booster box on preorder?", f"Wizards lists the Nauctis Booster Pack at {fmt({'usd': _n_bp_y})} MSRP and puts 30 packs in a Booster Pack box, which is {fmt({'usd': _n_bbox_y})} at pack MSRP. Wizards does not post a separate box MSRP. We have no dated Amazon price for the Nauctis Booster Pack box on our pages; our latest dated Amazon check for the set is the Bundle at {fmt({'usd': nau_set_y['amazon_evidence']['price_seen_usd'][0]})}, the same as its MSRP (Amazon, checked {nice_iso(nau_set_y['amazon_evidence']['checked'])}). Store prices vary."))
y_faq.append(("Where is the best place to preorder MTG sets?", "Wizards lists 2027 preorders at your local game store, TCGplayer, Amazon and elsewhere Magic is sold, so compare the price against MSRP and check the ship date wherever you buy. Local game stores also run prerelease events the week before release (Nauctis: Jan 29 – Feb 4, 2027). Secret Lair drops are the exception: they are sold mainly at MagicSecretLair.com during a fixed sale window."))
y_faq.append(("When can you preorder Kamigawa: Titanbreach and Darkhold Destiny?", "Marvel: Darkhold Destiny (Apr 9, 2027) is available for preorder now, per Wizards (checked Dec 31, 2026). Kamigawa: Titanbreach (Jun 4, 2027) is not: as of Dec 31, 2026, its Wizards product page shows only the release date, and WPN lists it under Coming Soon, with no preorder details or prices yet."))
y_faq.append(("When do Amazon MTG preorders ship, release day or prerelease?", "Amazon and Wizards have not posted a general rule on our sources for whether Amazon preorders arrive on release day or during prerelease week, so check the delivery date on the Amazon listing before you order. Prerelease events happen at local game stores the week before release (Nauctis: Jan 29 – Feb 4, 2027, before the Feb 5 release), so for packs during prerelease week, ask your local game store."))
y_faq.append(("When will the other 2027 Universes Beyond sets be announced?", "As of Dec 31, 2026, Wizards of the Coast has not announced reveal dates for the remaining unnamed 2027 Universes Beyond sets (listed as Aug 6 and Nov 19 on secondary calendars). On Dec 8, 2026, Lucasfilm and Wizards announced Star Wars for 2027 with more details coming early next year, without naming a release date."))
y_faq.append(("When does Marvel: Darkhold Destiny come out, and can I preorder it?", "Marvel: Darkhold Destiny releases April 9, 2027, and Wizards says it is available for preorder now from local game stores, TCGplayer, Amazon and elsewhere Magic is sold (Wizards announcement, Oct 10, 2026)."))
y_faq.append(("When is the Darkhold Destiny prerelease?", "Wizards' WPN product page lists WPN Early Access on April 2, 2027 and the release date as April 9, 2027. Stores set their own event schedules, so ask your local game store."))
y_faq.append(("What are the two unannounced 2027 Universes Beyond sets?", "Wizards says 2027 has three Universes Beyond sets alternating with three Magic Multiverse sets. Marvel: Darkhold Destiny is one named Universes Beyond set. On Dec 8, 2026, Lucasfilm and Wizards announced a multi-year Star Wars collaboration, with the first Star Wars set coming in 2027 and no release date. Our calendar lists placeholders for Aug 6 and Nov 19 from secondary sources (MTG Rocks, ICV2); neither slot has a Wizards-confirmed name, and we are not assigning Star Wars to either slot."))
y_faq.append(("When is the Star Wars Magic set coming out?", "Lucasfilm and Wizards of the Coast announced a multi-year Star Wars collaboration on Dec 8, 2026. The first Star Wars set is coming in 2027, for tabletop and Magic: The Gathering Arena, with more details early next year. No release date has been announced. Source: StarWars.com."))
y_faq.append(("How many MagicCons are there in 2027?", "Wizards says there will be four MagicCons in 2027, including the first MagicCon in Japan."))
# ---- Dec 28, 2026: preorder quick answer, price table, where-to-preorder (guide routine, SEO & AEO brief 2026-12-28 Rank 1) ----
# Amazon figures are the existing dated checks already published on our pages (no new Amazon fetch is published).
dd_set_y = g_r("marvel-darkhold-destiny"); dd_cmd_y = g_r("marvel-darkhold-destiny-commander")
kam_y = g_r("kamigawa-titanbreach"); kamc_y = g_r("kamigawa-titanbreach-commander")
_n_cb_y = _y_price(nau_set_y, "Collector Booster"); _n_cbox_y = round(12 * _n_cb_y, 2)
_n_bun_y = _y_price(nau_set_y, "Bundle"); _n_cmd_y = _y_price(nau_cmd_y, "Commander Deck (each)")
_dd_bun_y = _y_price(dd_set_y, "Bundle"); _dd_cmd_y = _y_price(dd_cmd_y, "Commander Deck (each)")
_nau_bun_amz = nau_set_y["amazon_evidence"]; _dd_bun_amz = dd_set_y["amazon_evidence"]; _dd_cmd_amz = dd_cmd_y["amazon_evidence"]
def _y_pl(r, label=None): return f'<a href="{BASE}/p/{r["slug"]}.html">{E(label or r["name"])}</a>'
_nau_call = f'<a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html#should-you-preorder">early timing call</a>'
_deck_amz = {d["name"]: d for d in NAU_PRECON_DECKS}
_chk13 = nice_iso(NAU_PRECON_CHECKED)
y_price_rows = [
 ("Nauctis: The Sunken Realm Booster Pack box (30 packs)",
  f"{fmt({'usd': _n_bp_y})} per Booster Pack; {fmt({'usd': _n_bbox_y})} for 30 at pack MSRP (Wizards posts no box MSRP)",
  "No dated Amazon box price on our pages",
  f"No verdict yet (Nauctis guide {_nau_call}: Wait)", _y_pl(nau_set_y)),
 ("Nauctis: The Sunken Realm Collector Booster box (12 packs)",
  f"{fmt({'usd': _n_cb_y})} per Collector Booster; {fmt({'usd': _n_cbox_y})} for 12 at pack MSRP (Wizards posts no box MSRP)",
  "No dated Amazon box price on our pages",
  f"No verdict yet (Nauctis guide {_nau_call}: Skip above {fmt({'usd': _n_cbox_y})}; Wait otherwise)", _y_pl(nau_set_y)),
 ("Nauctis: The Sunken Realm Bundle", fmt({"usd": _n_bun_y}),
  f"{fmt({'usd': _nau_bun_amz['price_seen_usd'][0]})} pre-order (Amazon, checked {nice_iso(_nau_bun_amz['checked'])})",
  f"No verdict yet (Nauctis guide {_nau_call}: Wait)", _y_pl(nau_set_y)),
] + [
 (f"Nauctis Commander: {d}", f"{fmt({'usd': _n_cmd_y})} each",
  f"{E(_deck_amz[d]['amazon_price'])} pre-order" + (" (above MSRP)" if _deck_amz[d].get("amazon_above_msrp") else "") + f" (Amazon, checked {_chk13})",
  f"No verdict yet (Nauctis guide {_nau_call}: Wait)", _y_pl(nau_cmd_y, "Nauctis Commander Decks"))
 for d in nau_cmd_y["contents"]
] + [
 ("Marvel: Darkhold Destiny Bundle", fmt({"usd": _dd_bun_y}),
  f"{fmt({'usd': _dd_bun_amz['price_seen_usd'][0]})} pre-order (Amazon, checked {nice_iso(_dd_bun_amz['checked'])}); Wizards lists preorders open (checked Dec 31, 2026)",
  "No verdict yet", _y_pl(dd_set_y, "Marvel: Darkhold Destiny")),
 ("Marvel: Darkhold Destiny Commander Decks (4)", f"{fmt({'usd': _dd_cmd_y})} each",
  f"4-deck bundle {fmt({'usd': _dd_cmd_amz['price_seen_usd'][0]})} pre-order (Amazon, checked {nice_iso(_dd_cmd_amz['checked'])}); Wizards lists preorders open (checked Dec 31, 2026)",
  "No verdict yet", _y_pl(dd_cmd_y, "Darkhold Destiny Commander Decks")),
 ("Kamigawa: Titanbreach", "Not posted", "Not on preorder yet (Wizards product page, checked Dec 31, 2026)",
  "No verdict yet", _y_pl(kam_y)),
 ("Kamigawa: Titanbreach Commander Decks (4)", "Not posted", "Not on preorder yet; no MSRP or deck details posted (checked Dec 31, 2026)",
  "No verdict yet", _y_pl(kamc_y, "Titanbreach Commander Decks")),
]
y_price_table = ('<table><tr><th>Product</th><th>MSRP (Wizards)</th><th>Amazon price / status</th><th>Our verdict</th><th>Details</th></tr>'
  + "".join(f"<tr><td>{E(a)}</td><td>{b}</td><td>{c}</td><td>{d}</td><td>{e}</td></tr>" for a, b, c, d, e in y_price_rows) + "</table>")
Y_NAU_PROD = "https://magic.wizards.com/en/products/nauctis-the-sunken-realm"
Y_DD_PROD = "https://magic.wizards.com/en/products/marvel/marvel-darkhold-destiny"
Y_KAM_PROD = "https://magic.wizards.com/en/products/kamigawa-titanbreach"
Y_WPN_NAU = "https://wpn.wizards.com/en/news/nauctis-the-sunken-realm-dates-and-details"
Y_LOCATOR = "https://locator.wizards.com/"
Y_CHK = nice_iso(Y_RECHECKED)
y_quick = (f'<p id="quick-answer"><b>Quick answer (checked {Y_CHK}):</b> No new Standard set releases in January 2027. '
  f'The next is <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Nauctis: The Sunken Realm</a> on <b>{nice_date(nau_set_y)}</b>, with prerelease <b>Jan 29 – Feb 4</b>. '
  f'As of {Y_CHK}, you can preorder Nauctis and its <a href="{BASE}/p/nauctis-commander.html">{len(nau_cmd_y["contents"])} Commander decks</a>, and Wizards also lists <a href="{BASE}/p/marvel-darkhold-destiny.html">Marvel: Darkhold Destiny</a> and its '
  f'<a href="{BASE}/p/marvel-darkhold-destiny-commander.html">Commander decks</a> ({nice_date(dd_set_y)}) as available for preorder. <a href="{BASE}/p/kamigawa-titanbreach.html">Kamigawa: Titanbreach</a> ({nice_date(kam_y)}) and later 2027 sets are not on preorder yet. '
  f'See <a href="#january-2027">what is out and what to preorder in January 2027</a> and the <a href="#preorder-prices">2027 preorder price table</a> for MSRPs and our dated Amazon checks. '
  f'<small>Sources: <a href="{Y_NAU_PROD}">Wizards: Nauctis</a>, <a href="{NAU_COLLECTING}">Collecting Nauctis</a>, <a href="{Y_WPN_NAU}">WPN: Nauctis dates</a>, <a href="{Y_DD_PROD}">Wizards: Darkhold Destiny</a>, <a href="{Y_KAM_PROD}">Wizards: Titanbreach</a> (checked {Y_CHK}).</small></p>')
Y_JAN_H2 = "January 2027: what's out and what to preorder this month"
y_january = (f'<h2 id="january-2027">{E(Y_JAN_H2)}</h2>'
  f'<p>Checked {Y_CHK}: no new Magic: The Gathering set releases in January 2027. The Nauctis story begins Jan 4, 2027, and Standard rotation takes effect Jan 29, 2027 (<a href="{NAU_COLLECTING}">Wizards</a>).</p>'
  f'<h3>Prerelease week: Jan 29 – Feb 4, 2027</h3>'
  f'<p>{_y_pl(nau_set_y)} prerelease events run <b>{E(nau_set_y["prerelease"]).replace("–", " – ")}</b> at local game stores, before the tabletop release on <b>{nice_date(nau_set_y)}</b> (<a href="{Y_WPN_NAU}">WPN</a>). '
  f'Stores schedule their own prerelease events within that week. To book a spot, find a nearby store or prerelease event on the <a href="{Y_LOCATOR}">official Wizards Store &amp; Event Locator</a> (the WPN store locator), then join the event there or contact the store to confirm its time, entry fee and remaining seats.</p>'
  f'<h3>January 2027 preorder checklist</h3><ul>'
  f'<li>{_y_pl(nau_set_y)} ({nice_date(nau_set_y)}): Booster Packs, Collector Boosters and the Bundle are on preorder.</li>'
  f'<li>{_y_pl(nau_cmd_y, "Nauctis Commander Decks")} ({nice_date(nau_cmd_y)}): {", ".join(E(d) for d in nau_cmd_y["contents"][:-1])} and {E(nau_cmd_y["contents"][-1])}.</li>'
  f'<li>{_y_pl(dd_set_y, "Marvel: Darkhold Destiny")} and {_y_pl(dd_cmd_y, "Darkhold Destiny Commander Decks")} ({nice_date(dd_set_y)}): available for preorder, per Wizards.</li>'
  f'<li>{_y_pl(kam_y)} ({nice_date(kam_y)}): no preorder details yet.</li>'
  '</ul>'
  '<p>Before you order, compare the seller price with MSRP in the <a href="#preorder-prices">2027 MTG preorder prices table</a>, where each Amazon check keeps its original date, and check the delivery date at checkout.</p>'
  f'<p><b>Secret Lair:</b> no 2027 Secret Lair drop has been announced as of {Y_CHK}; see the <a href="{BASE}/secret-lair.html#next-drop">next Secret Lair drop</a> for updates.</p>')
y_preorder_now = (f'<h2 id="what-you-can-preorder-now">What you can preorder now (Dec 31, 2026)</h2>'
  f'<p>Checked Dec 31, 2026: Wizards\' product pages show "Preorder Now" for <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Nauctis: The Sunken Realm</a> (Feb 5, 2027; prerelease Jan 29 – Feb 4; see our early timing call there and our Dec 13 Amazon availability check on <a href="{BASE}/p/nauctis-commander.html">Nauctis Commander Decks</a>) '
  f'and for <a href="{BASE}/p/marvel-darkhold-destiny.html">Marvel: Darkhold Destiny</a> and its <a href="{BASE}/p/marvel-darkhold-destiny-commander.html">Commander decks</a> (Apr 9, 2027; <a href="https://magic.wizards.com/en/news/announcements/marvel-darkhold-destiny-emerges-april-2027">Wizards announcement</a>). '
  f'WPN lists Darkhold Destiny early access on Apr 2, 2027 (<a href="https://wpn.wizards.com/en/products/marvel-darkhold-destiny">WPN</a>). Kamigawa: Titanbreach and Zhalfir have no preorder details yet. We have no verdict on Darkhold Destiny yet.</p>'
  f'<h2 id="preorder-prices">2027 MTG preorder prices (checked Dec 31, 2026)</h2>'
  f'<p>Wizards MSRPs were re-checked on Wizards\' pages on Dec 31, 2026. Amazon prices are our latest dated Amazon.com checks already recorded on our pages, with their original check dates; Amazon prices change, so confirm on the listing.</p>'
  + y_price_table +
  f'<p><small>Box figures are pack MSRP times the pack count Wizards lists per box; Wizards posts per-pack MSRPs, not box MSRPs. "No verdict yet" means we have not published a final buy, wait or skip verdict; the Nauctis guide\'s early timing calls are shown where they exist.</small></p>'
  f'<h2 id="where-to-preorder">Where to preorder 2027 MTG sets</h2><ul>'
  f'<li><b>Amazon:</b> Wizards lists Amazon among the places to preorder Nauctis and Darkhold Destiny. Compare the listing price with MSRP in the table above. {amz_btn(nau_set_y)}</li>'
  f'<li><b>Local game store:</b> Wizards lists your local game store for preorders, and stores run prerelease events the week before release, so you can play with the set early (Nauctis prerelease Jan 29 – Feb 4, 2027, before the Feb 5 release; Darkhold Destiny early access Apr 2, 2027).</li>'
  f'<li><b>MagicSecretLair.com (Secret Lair only):</b> Secret Lair drops are sold mainly at MagicSecretLair.com during a fixed sale window, not as set preorders. See the <a href="{BASE}/secret-lair.html#next-drop">next Secret Lair drop &amp; 2027 status</a>.</li>'
  '</ul>')
# Dec 31, 2026: January 2027 rollover FAQs; merge duplicates before adding.
def _y_remove_faq(q):
 for _i,(qq,_a) in enumerate(y_faq):
  if qq == q: return y_faq.pop(_i)[1]
 raise SystemExit("missing 2027 FAQ: " + q)
def _y_set_faq(q, a):
 for _i,(qq,_a) in enumerate(y_faq):
  if qq == q:
   y_faq[_i]=(q,a); return
 raise SystemExit("missing 2027 FAQ: " + q)
_y_remove_faq("When is the Darkhold Destiny prerelease?")
_y_set_faq("When does Marvel: Darkhold Destiny come out, and can I preorder it?",
 f"Marvel: Darkhold Destiny releases April 9, 2027, and Wizards says it is available for preorder now from local game stores, TCGplayer, Amazon and elsewhere Magic is sold (checked {Y_CHK}). Its prerelease runs Apr 2 – Apr 8, 2027, and Wizards' WPN product page lists WPN Early Access on April 2, 2027. Stores set their own event schedules, so ask your local game store.")
_y_set_faq("What is the first MTG set of 2027?",
 f"As of {Y_CHK}, the first MTG set of 2027 is {y_first['name']}, releasing {nice_date(y_first)} ({y_first['status']}). No new Standard set releases in January 2027; Nauctis prerelease events run Jan 29 – Feb 4, 2027 at local game stores.")
_y_set_faq("Can you preorder 2027 MTG sets yet?", dict(y_faq)["Can you preorder 2027 MTG sets yet?"] + f" Checked {Y_CHK}.")
y_faq[1:1] = [
 ("Are there any MTG releases in January 2027?",
  f"No new MTG set releases in January 2027, per Wizards (checked {Y_CHK}). The Nauctis: The Sunken Realm prerelease starts Jan 29, 2027 and runs through Feb 4 at local game stores; the full tabletop release is {nice_date(nau_set_y)}."),
 ("What MTG products can I preorder this month?",
  f"For January 2027, Wizards lists {nau_set_y['name']} and its {len(nau_cmd_y['contents'])} Commander decks ({nice_date(nau_set_y)}), plus Marvel: Darkhold Destiny and its {len(dd_cmd_y['contents'])} Commander decks ({nice_date(dd_set_y)}), as available for preorder (checked {Y_CHK}). Kamigawa: Titanbreach ({nice_date(kam_y)}) is not on preorder yet."),
]

y_body = (f'<nav class=bc aria-label=Breadcrumb><a href="{BASE}/">MTG Drops</a> › <a href="{BASE}/guides/">Guides</a> › 2027 release schedule</nav><h1>{E(Y_H1)}</h1>'
  f'<p class=about><small><b>About MTG Drops:</b> {E(ABOUT)}</small></p>'
  f'<p><b>Last updated:</b> {tdate()} · {len(y_items)} products dated in 2027</p>'
  + y_quick + y_preorder_now +
  f'<p><b>What MTG sets come out in 2027?</b> The 2027 MTG release roadmap has six Magic: The Gathering 2027 releases: Nauctis: The Sunken Realm (Feb 5), Marvel: Darkhold Destiny (Apr 9), Kamigawa: Titanbreach (Jun 4), an unnamed Universes Beyond slot (Aug 6), Zhalfir (Oct 1), and a second unnamed Universes Beyond slot (Nov 19, secondary calendars). Separately, on Dec 8, 2026, Lucasfilm and Wizards announced Star Wars for 2027, with no release date yet. <small>2027 schedule source: <a href="{Y_SRC}">Wizards of the Coast</a> (last checked Dec 31, 2026). Star Wars: <a href="https://www.starwars.com/news/star-wars-magic-the-gathering">StarWars.com</a> (Dec 8, 2026).</small></p>'
  f'<p>Every Magic: The Gathering product on our calendar for 2027: premier sets, Universes Beyond sets and Commander decks, with release dates, known MSRPs, preorder status and sources. Wizards says 2027 will have <a href="{Y_SRC}">three Magic Multiverse sets and three Universes Beyond sets</a>, alternating between the two, and four MagicCons, including the first one in Japan. Each product page lists its sources, and dates that are not confirmed yet are tagged. See <a href="#january-2027">MTG releases this month</a> to start the month-by-month schedule. Earlier releases: our <a href="{BASE}/guides/mtg-releases-fall-holiday-2026.html">fall/holiday 2026 archive</a> and the <a href="{BASE}/guides/star-trek-mtg-release-guide.html">Star Trek release guide</a>. The first 2027 set has its own <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html">Nauctis: The Sunken Realm release guide</a>.</p>'
  "<h2>2027 at a glance</h2><table><tr><th>Date</th><th>Product</th><th>Type</th></tr>" + "".join(f"<tr><td>{nice_date(r)}</td><td>{y_link(r)}{' <b>Next up</b>' if r['slug'] == nau_set_y['slug'] else ''}</td><td>{E(r['type'])}{'' if r['status'] == 'confirmed' else ' (' + E(r['status']) + ')'}</td></tr>" for r in y_items + y_tba) + "</table>"
  + '<p id="mtg-2027-roadmap"><b>MTG 2027 roadmap: month by month.</b> Prerelease windows where Wizards or WPN has posted them: Nauctis runs Jan 29 – Feb 4, 2027 (Standard rotation Jan 29), and Marvel: Darkhold Destiny runs Apr 2 – Apr 8, 2027 (WPN Early Access Apr 2). Prerelease dates for Kamigawa: Titanbreach and later sets are not announced yet.</p>'
  + "".join((y_january if m == "2027-02" else "") + f"<h2>{g_month_name(m)}</h2>" + "".join(y_item(r) for r in y_items if r["release_date"][:7] == m) for m in y_months)
  + ('<h2>Announced for 2027, date TBA</h2><p>As of Dec 31, 2026, Wizards of the Coast has not announced reveal dates or titles for the remaining unnamed 2027 Universes Beyond slots (Aug 6 and Nov 19 on secondary calendars). Lucasfilm and Wizards announced Star Wars for 2027 on Dec 8, 2026 with more details coming early next year, and we are not assigning Star Wars to either calendar slot until Wizards confirms a date.</p>' + "".join(y_item(r) for r in y_tba) if y_tba else "")
  + "<h2>2027 Commander decks by set</h2><table><tr><th>Set</th><th>Commander decks</th><th>Date</th></tr>" + "".join(f"<tr><td>{short_name(r)}</td><td>{y_link(r)}</td><td>{nice_date(r)}</td></tr>" for r in y_cmd) + "</table><p>These 2027 MTG Commander precons are announced so far; sets not listed have no announced Commander decks yet. Prices are on each product page where known.</p>"
  + f'<h2 id="what-changes-2027">What changes for 2027 buyers</h2><ul><li><b>God Packs in 2027 Multiverse boosters:</b> Starting with Nauctis: The Sunken Realm and continuing in each Magic Multiverse set (with Universes Beyond sets expected in 2028), 1 in every 1,000 Booster Packs contains a God Pack (14 rare or mythic rare cards plus a celebration card), and 1 in every 300 Collector Boosters contains a Collector God Pack (<a href="{Y_BOOSTERS_SRC}">Wizards booster update, Oct 5, 2026</a>).</li><li><b>2027 Standard rotation (Jan 29, 2027):</b> Rotation triggers with Nauctis: The Sunken Realm prerelease events on Jan 29, 2027. Because rotation shifted to align with calendar years, seven older sets leave Standard at once: Wilds of Eldraine, The Lost Caverns of Ixalan, Murders at Karlov Manor, Outlaws of Thunder Junction, The Big Score, Bloomburrow, and Duskmourn: House of Horror, while Magic: The Gathering Foundations remains legal (<a href="{Y_ROTATION_SRC}">Wizards Oct 12, 2026 announcement</a>; <a href="https://magic.wizards.com/en/formats/standard">Standard format page</a>).</li></ul>'
  + f'<h2>Should you preorder 2027 sets now?</h2><p>None of the 2027 products has a final buy, wait or skip verdict from us yet: card previews, decklists or prices are still missing for each of them. We add a verdict once there\'s enough to judge, and the weekly email flags it when we do. For Nauctis: The Sunken Realm, our <a href="{BASE}/guides/nauctis-the-sunken-realm-release-guide.html#should-you-preorder">early preorder timing call</a> (mostly Wait) is on its release guide, and our latest Amazon availability check (Dec 13, 2026) is on the <a href="{BASE}/p/nauctis-commander.html">Nauctis Commander Decks</a> page.</p><p><b>January 2027 timing:</b> our early timing call for Nauctis is mostly Wait; compare a January preorder with MSRP, then check prices again during prerelease (Jan 29 – Feb 4) and on release day (Feb 5, 2027), because store prices often fall after release.</p>'
  + f'<p class=disc><small>{DISCLOSURE_HTML}</small></p>'
  + "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{E(a)}</p>" for q, a in y_faq)
  + f'<p>More releases: the <a href="{BASE}/secret-lair.html">Secret Lair drop schedule</a> and the full <a href="{BASE}/">release calendar</a>.</p>'
  + f"<h2>Get the weekly release email</h2><p>What's Dropping covers what's releasing next, date and price changes, and a buy-or-skip verdict for each product.</p>{FORM}<p><small>Last updated: {tdate()}</small></p>")


Y_DESC = "2027 MTG release schedule: all 6 sets starting with Nauctis (Feb 5), Commander precons, MSRPs and preorder status. Checked Dec 18, 2026."
y_pub = [r for r in y_items if not r.get("placeholder")]
y_ld = [
 {"@context": "https://schema.org", "@type": "Article", "headline": Y_H1, "url": y_url, "mainEntityOfPage": y_url, "image": OG_IMAGE, "datePublished": Y_PUBLISHED, "dateModified": PD,
  "author": {"@id": f"{SITE_URL}/#org"}, "publisher": {"@id": f"{SITE_URL}/#org"}, "isPartOf": {"@id": f"{SITE_URL}/#website"},
  "description": Y_DESC, "citation": [Y_SRC, Y_BOOSTERS_SRC, Y_ROTATION_SRC]},
 {"@context": "https://schema.org", **ORG},
 {"@context": "https://schema.org", "@type": "ItemList", "name": "MTG releases in 2027", "numberOfItems": len(y_pub),
  "itemListElement": [{"@type": "ListItem", "position": i+1, "url": f"{SITE_URL}/p/{r['slug']}.html", "name": r["name"]} for i, r in enumerate(y_pub)]},
 {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
   {"@type": "ListItem", "position": 1, "name": "MTG Drops", "item": f"{SITE_URL}/"},
   {"@type": "ListItem", "position": 2, "name": "Guides", "item": f"{SITE_URL}/guides/"},
   {"@type": "ListItem", "position": 3, "name": "MTG 2027 release schedule", "item": y_url}]},
 {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in y_faq]},
]
page(Y_TITLE, Y_DESC, y_body, Y_SLUG, y_ld)
_y_html = open(os.path.join("dist", Y_SLUG)).read()
_assert_no_banned(_y_html)
_assert_faq_match(_y_html, "<h2>FAQ</h2>")
if len(Y_TITLE) > 60: raise SystemExit("2027 guide title is too long")
# ---- Guide 4: Nauctis: The Sunken Realm release guide (facts from Wizards' "Collecting Nauctis: The Sunken Realm | A First Look",
# Nov 13, 2026; MSRPs/contents/dates stored on the releases.json entries). Early preorder calls are timing calls, not final verdicts:
# the entries keep no "verdict" field, so product pages and the 2027 schedule still say "No verdict yet". ----
NAU_SRC = "https://magic.wizards.com/en/news/feature/collecting-nauctis-the-sunken-realm"
NAU_PROD = "https://magic.wizards.com/en/products/nauctis-the-sunken-realm"
NAU_GALLERY = "https://magic.wizards.com/en/products/nauctis-the-sunken-realm/card-image-gallery"
NAU_PWG = "https://magic.wizards.com/en/news/magic-story/planeswalkers-guide-to-nauctis-the-sunken-realm"
NAU_WPN_DATES = "https://wpn.wizards.com/en/news/nauctis-the-sunken-realm-dates-and-details"
NAU_CHECKED = "2026-12-23"
NAU_PWG_T = "Planeswalker's Guide to Nauctis"
nau_set = g_r("nauctis-the-sunken-realm"); nau_cmd = g_r("nauctis-commander"); nau_dd = g_r("marvel-darkhold-destiny")
NAU_SLUG = "guides/nauctis-the-sunken-realm-release-guide.html"; nau_url = url(NAU_SLUG)
NAU_TITLE = "Nauctis: The Sunken Realm Release Date & Prices | MTG Drops"
NAU_H1 = f"Nauctis: The Sunken Realm Release Guide ({nice_date(nau_set)})"
NAU_PUBLISHED = "2026-11-16"
if len(NAU_TITLE) > 60: raise SystemExit(f"Nauctis guide title is {len(NAU_TITLE)} chars (max 60)")
for _e in (nau_set, nau_cmd):
    if _e["source"] != NAU_SRC: raise SystemExit("Nauctis entry must cite the Wizards first-look article: " + _e["slug"])
def nau_a(t="Wizards", href=NAU_SRC): return f'<a href="{href}">{E(t)}</a>'
def nau_p(r, label):
    for p in r.get("prices") or []:
        if p["label"] == label: return p["usd"]
    raise SystemExit(f"missing Nauctis MSRP in releases.json: {r['slug']} {label}")
_n_bp, _n_cb, _n_bun = nau_p(nau_set, "Booster Pack"), nau_p(nau_set, "Collector Booster"), nau_p(nau_set, "Bundle")
_n_slb, _n_dn = nau_p(nau_set, "Secret Lair Bundle"), nau_p(nau_set, "Draft Night")
_n_cmd, _n_pe = nau_p(nau_cmd, "Commander Deck (each)"), nau_p(nau_cmd, "Premium Edition Commander Deck (each)")
_n_inside = json.dumps(nau_set["inside"])
if "30 per box" not in _n_inside or "12 per box" not in _n_inside:
    raise SystemExit("Nauctis box pack counts missing from releases.json; not printing box math")
_n_bbox, _n_cbox = round(30 * _n_bp, 2), round(12 * _n_cb, 2)
_n_decks = [x for x in nau_cmd["contents"]]
if len(_n_decks) != 4: raise SystemExit("expected 4 Nauctis Commander deck names in releases.json")
NAU_DATES = [("Story begins", "Jan 4, 2027"), ("Standard rotation", "Jan 29, 2027"), ("Prerelease events (local game stores)", nau_set["prerelease"]),
             ("Magic Presents: Black History Month Celebration", "Feb 1–28, 2027"), ("MTG Arena release", "Feb 2, 2027"),
             ("Tabletop release", nice_date(nau_set)), ("Commander Party, Part 1", "Feb 12–18, 2027"), ("Store Championship", "Feb 19 – Mar 18, 2027"),
             ("MagicCon: Detroit and Pro Tour Nauctis", "Feb 26–28, 2027"), ("Magic Presents: Sunken Trove", "Mar 5 – Apr 1, 2027"),
             ("Commander Party, Part 2", "Mar 19–25, 2027")]
NAU_PRODUCTS = [
 ("Booster Pack", fmt({"usd": _n_bp}), "14 cards, including 1 rare or mythic rare, plus a token. 30 per box; each box has a Box Topper. About 1 in 1,000 is a Booster God Pack."),
 ("Collector Booster", fmt({"usd": _n_cb}), "12 cards, mostly foils and Booster Fun, including 1 rare or mythic rare from the Commander decks. 12 per box; each box has a Box Topper. Only place to find the Abyssal Lotus headliner. About 1 in 300 is a Collector God Pack."),
 ("Bundle", fmt({"usd": _n_bun}), "9 Booster Packs, 30 basic lands (10 traditional foil, 5 full-art), 1 traditional foil promo card, spindown die, card-storage box."),
 ("Secret Lair Bundle", fmt({"usd": _n_slb}), "6 Booster Packs, 2 Collector Boosters, 2 of 10 traditional foil Secret Lair Bundle promo cards, 20 traditional foil full-art basic lands, spindown die, storage box."),
 ("Draft Night", fmt({"usd": _n_dn}), "12 Booster Packs, 1 Collector Booster, 90 basic lands, 10 tokens and a draft insert."),
 ("Commander Deck (each)", fmt({"usd": _n_cmd}), "Four decks. Ready-to-play 100 cards: 2 traditional foil new-to-Magic commanders (face and featured), 98 non-foil cards including 10 new-to-Magic cards, 10 tokens, deck box."),
 ("Premium Edition Commander Deck (each)", fmt({"usd": _n_pe}), "The same four decks with all 100 cards in traditional foil (borderless commanders) and foil-front tokens."),
]
_n_math = [("Booster Pack box", f"30 × {fmt({'usd': _n_bp})} = {fmt({'usd': _n_bbox})} at pack MSRP. Wizards lists no box MSRP; this is arithmetic. TCGplayer market price for the presale Booster Display was $142.55 (checked Dec 4, 2026), about {round(100*(1-142.55/_n_bbox))}% under that pack math."),
           ("Collector Booster box", f"12 × {fmt({'usd': _n_cb})} = {fmt({'usd': _n_cbox})} at pack MSRP. Wizards lists no box MSRP; this is arithmetic."),
           ("Bundle", f"9 Booster Packs are {fmt({'usd': 9*_n_bp})} at MSRP, so the {fmt({'usd': _n_bun})} Bundle adds the lands, foil promo, die and box for about {fmt({'usd': _n_bun - 9*_n_bp})}."),
           ("Draft Night", f"12 Booster Packs plus 1 Collector Booster are {fmt({'usd': 12*_n_bp + _n_cb})} at MSRP; Draft Night is {fmt({'usd': _n_dn})} and adds 90 lands and tokens."),
           ("Secret Lair Bundle", f"6 Booster Packs plus 2 Collector Boosters are {fmt({'usd': 6*_n_bp + 2*_n_cb})} at MSRP; the {fmt({'usd': _n_slb})} box adds 2 promo cards and 20 foil full-art lands.")]
# Early timing calls (new Nov 16, 2026). Conservative: Wait while cards and decklists are mostly unrevealed; Skip only above pack-math MSRP.
NAU_CALLS = [
 ("Booster Packs and Booster Pack box", f"{fmt({'usd': _n_bp})} per pack ({fmt({'usd': _n_bbox})} for 30)", "Wait",
  "Only a few cards are revealed, and store prices often fall after release. Preorder only if you want packs on day one."),
 ("Bundle", fmt({"usd": _n_bun}), "Wait",
  f"Amazon listed it for preorder at {fmt({'usd': nau_set['amazon_evidence']['price_seen_usd'][0]})} on {nice_iso(nau_set['amazon_evidence']['checked'])}, the same as MSRP, so there is no discount yet. No reason to lock in before previews."),
 ("Draft Night", fmt({"usd": _n_dn}), "Wait", "A group-draft box; wait until the set is fully previewed."),
 ("Collector Booster box", f"{fmt({'usd': _n_cbox})} pack math (12 × {fmt({'usd': _n_cb})})", f"Skip above {fmt({'usd': _n_cbox})}; Wait otherwise",
  "The Abyssal Lotus headliner is about 500 copies total, so a single box is very unlikely to have one. Don't pay a preorder premium for it."),
 ("Secret Lair Bundle", fmt({"usd": _n_slb}), "Wait", "Wizards has shown only some of the 10 promo cards so far."),
 ("Commander decks (regular and Premium Edition)", f"{fmt({'usd': _n_cmd})} / {fmt({'usd': _n_pe})} each", "Wait",
  "The deck names are out, but commanders and decklists aren't, so preordering means buying blind."),
]
_n_faq = [
 (tense(nau_set, "When does Nauctis: The Sunken Realm come out?", "When did Nauctis: The Sunken Realm come out?"),
  tense(nau_set, f"The tabletop release is {nice_date(nau_set)}. Prerelease events run Jan 29–Feb 4, 2027 (the same day Standard rotates), the story starts Jan 4, 2027, and the set arrives on MTG Arena on Feb 2, 2027 (Wizards).",
        f"The tabletop release was {nice_date(nau_set)}. Prerelease events ran Jan 29–Feb 4, 2027, and the set arrived on MTG Arena on Feb 2, 2027 (Wizards).")),
 ("When is the Nauctis: The Sunken Realm prerelease?", tense(nau_set, "Prerelease events run Jan 29–Feb 4, 2027 at local game stores. ", "Prerelease events ran Jan 29–Feb 4, 2027 at local game stores. ")
  + "Each Prerelease Pack has 6 Booster Packs, 1 traditional foil rare or mythic rare, a deck box and a spindown die (Wizards / WPN). Stores set their own event prices."),
 ("When do Nauctis: The Sunken Realm previews and story start?",
  f"Wizards lists the Nauctis story kickoff for Jan 4, 2027. As of {nice_iso(NAU_CHECKED)}, Wizards has not posted a full preview-season schedule beyond the Jan 4 story start, and the Card Image Gallery holds only the initial First Look reveals."),
 ("Does Standard rotate when Nauctis releases on Jan 29, 2027?",
  "Yes. Wizards lists Standard rotation on Jan 29, 2027, the first day of Nauctis prerelease events. Seven older sets leave Standard at once (Wilds of Eldraine through Duskmourn: House of Horror), while Magic: The Gathering Foundations remains legal."),
 ("Are Nauctis: The Sunken Realm preorders open on Amazon and TCGplayer?",
  f"Yes. Wizards lists preorders at local game stores, TCGplayer and Amazon. Our early timing call (re-checked {nice_iso(NAU_CHECKED)}) stays Wait on most sealed product until full previews, and Skip Collector Booster boxes priced above the {fmt({'usd': _n_cbox})} pack-math MSRP. Preorder now only if you want a product on day one."),
 ("Have the Nauctis Commander decklists been revealed yet?",
  f"No — full decklists and color identities are still TBA as of {nice_iso(NAU_CHECKED)}. Wizards confirmed four decks (" + ", ".join(_n_decks[:-1]) + f" and {_n_decks[-1]}) at {fmt({'usd': _n_cmd})} MSRP each ({fmt({'usd': _n_pe})} Premium Edition). Official Amazon listings name one commander per deck; the second commander is still unnamed."),
 ("How much is a Nauctis Collector Booster box?", f"Wizards lists the Collector Booster at {fmt({'usd': _n_cb})} MSRP and puts 12 in a box, which is {fmt({'usd': _n_cbox})} at pack MSRP. Wizards does not list a separate box MSRP, and store prices vary."),
 ("How much does Nauctis cost?", "Wizards' MSRPs: " + "; ".join(f"{n} {m}" for n, m, _ in NAU_PRODUCTS) + ". Store prices vary."),
 ("What is Abyssal Lotus and how rare is it?", "Abyssal Lotus is a card in Nauctis: The Sunken Realm. Its textless raised foil headliner version appears only in Collector Boosters, in English only (in Collector Boosters of any language), and Wizards says about 500 will be printed."),
 ("Is Nauctis on MTG Arena, and when?", tense(nau_set, "Yes. Wizards lists the MTG Arena release on Feb 2, 2027, three days before the Feb 5 tabletop release.", "Yes. Nauctis arrived on MTG Arena on Feb 2, 2027, three days before the Feb 5 tabletop release.")),
]
_n_retail = [("Booster Pack box", "Magic The Gathering Nauctis The Sunken Realm Booster Box", None),
             ("Collector Booster box", "Magic The Gathering Nauctis The Sunken Realm Collector Booster Box", None),
             ("Bundle", "Magic The Gathering Nauctis The Sunken Realm Bundle", amazon(nau_set)),
             ("Commander decks", "Magic The Gathering Nauctis Commander Deck", amazon(nau_cmd))]
_n_set_link = f'<a href="{BASE}/p/{nau_set["slug"]}.html">{E(nau_set["name"])}</a>'
_n_cmd_link = f'<a href="{BASE}/p/{nau_cmd["slug"]}.html">Nauctis Commander Decks</a>'
nau_body = (f'<nav class=bc aria-label=Breadcrumb><a href="{BASE}/">MTG Drops</a> › <a href="{BASE}/guides/">Guides</a> › Nauctis</nav><h1>{E(NAU_H1)}</h1>'
  f'<p class=about><small><b>About MTG Drops:</b> {E(ABOUT)}</small></p>'
  f'<p><b>Last updated:</b> {tdate()} · release {nice_date(nau_set)} ({E(nau_set["status"])})</p>'
  f'<div class=card><p><b>{E(_n_faq[0][0])}</b> Nauctis: The Sunken Realm {tense(nau_set, "releases", "released")} on tabletop on {nice_date(nau_set)}, with local game store prerelease Jan 29–Feb 4, 2027 (same day Standard rotates), MTG Arena on Feb 2, 2027, and Story starting Jan 4, 2027. '
  f'MSRPs are {fmt({"usd": _n_bp})} per Booster Pack, {fmt({"usd": _n_cb})} per Collector Booster, {fmt({"usd": _n_bun})} for the Bundle, {fmt({"usd": _n_dn})} for Draft Night or Secret Lair Bundle, '
  f'and {fmt({"usd": _n_cmd})} per Commander deck ({fmt({"usd": _n_pe})} Premium Edition). '
  + tense(nau_set, "Wizards says preorders are open now at local game stores, TCGplayer and Amazon. ", "")
  + f'<small>(Sources: {nau_a("Wizards of the Coast")} · {nau_a("WPN", NAU_WPN_DATES)}. Last checked: {nice_iso(NAU_CHECKED)}.)</small></p></div>'
  f'<p>Nauctis: The Sunken Realm is a Magic Multiverse set on a brand-new underwater plane, and the first Magic set of 2027. This guide covers the key dates, preview status, every product and MSRP, the four Commander decks, the Booster Fun chase cards and our early preorder call. Facts are from Wizards\' {nau_a("Collecting Nauctis: The Sunken Realm | A First Look")} article (Nov 13, 2026), the {nau_a("official product page", NAU_PROD)}, and {nau_a("WPN dates &amp; details", NAU_WPN_DATES)}; full product pages: {_n_set_link} and {_n_cmd_link}. Revealed cards are in Wizards\' {nau_a("card image gallery", NAU_GALLERY)}, and the setting is in the {nau_a(NAU_PWG_T, NAU_PWG)}.</p>'
  f'<div class=card id="preview-status"><p><b>Preview season, spoilers &amp; card list status (checked {nice_iso(NAU_CHECKED)}):</b> Wizards\' {nau_a("Card Image Gallery", NAU_GALLERY)} and {nau_a("product page", NAU_PROD)} still show only the initial Nov 13 First Look reveals, and a full preview-season schedule beyond the <b>Jan 4, 2027</b> story kickoff has not been posted yet by Wizards. Full set spoilers, Commander decklists, and color identities remain TBA.</p></div>'
  "<h2>Key dates</h2><table><tr><th>Event</th><th>Date</th></tr>" + "".join(f"<tr><td>{E(a)}</td><td>{E(b)}</td></tr>" for a, b in NAU_DATES)
  + f'</table><p><small>Dates per {nau_a()}. Standard rotation is Jan 29, 2027, the same day prerelease events start.</small></p>'
  "<h2>Every product and price</h2><table><tr><th>Product</th><th>MSRP (USD)</th><th>What's inside</th><th>Source</th></tr>"
  + "".join(f"<tr><td>{E(n)}</td><td>{E(m)}</td><td>{E(c)}</td><td>{nau_a()}</td></tr>" for n, m, c in NAU_PRODUCTS)
  + f'</table><p><small>MSRPs and contents per {nau_a()}; Wizards calls the base pack a "Booster Pack". Stores set their own prices. Last checked {nice_iso(NAU_CHECKED)}.</small></p>'
  "<h3>Value at MSRP</h3><p>Simple arithmetic from Wizards' MSRPs, so you can compare the boxes:</p><ul>" + "".join(f"<li><b>{E(a)}:</b> {E(b)}</li>" for a, b in _n_math) + "</ul>"
  "<h2>Commander decks</h2>"
  f'<p>Wizards confirmed four Nauctis: The Sunken Realm Commander decks: ' + ", ".join(f"<b>{E(x)}</b>" for x in _n_decks[:-1]) + f' and <b>{E(_n_decks[-1])}</b>. '
  f'The regular deck is {fmt({"usd": _n_cmd})} MSRP: a ready-to-play 100-card deck with traditional foil new-to-Magic face and featured commanders, 98 non-foil cards (10 new to Magic), 10 tokens and a deck box. '
  f'The Premium Edition is {fmt({"usd": _n_pe})}: the same deck with borderless foil commanders and all 98 other cards in traditional foil. '
  f'Full decklists and color identities are still TBA (re-checked {nice_iso(NAU_CHECKED)} on Wizards and WPN). Official Amazon listings (last cleanly verified {nice_iso(NAU_PRECON_CHECKED)}) name one commander and a short strategy for each deck; the second commander in each deck is still unnamed. Commander is also called EDH. See {_n_cmd_link} for the full 4-deck + bundle Amazon breakdown, named commanders and why the call stays Wait for lists.</p>'
  "<h2>Booster Fun and chase: Abyssal Lotus and Sunken Treasures</h2><ul>"
  "<li><b>Abyssal Lotus headliner:</b> a textless raised foil version, only in Collector Boosters. Wizards says about 500 will be printed. It is English only, in Collector Boosters of any language.</li>"
  "<li><b>Sunken treasures box toppers:</b> reprints of famous Magic artifacts (Wizards' example: Crucible of Worlds). There are 15 classic reprints and 5 new-to-Magic cards. Every Booster Pack box and Collector Booster box has a Box Topper with 1 pearlescent sunken treasures card, a version found only in box toppers. Undersea foil versions are only in Collector Boosters.</li>"
  "<li><b>God Packs:</b> about 1 in 1,000 Booster Packs and 1 in 300 Collector Boosters, where every nonbasic card is rare or mythic rare.</li>"
  "<li><b>Other treatments:</b> 24 ocean panorama (triptych) cards, 38 coral frame cards, 7 borderless rare lands and 10 Japan Showcase cards. Wizards says more Booster Fun is still to come.</li>"
  f'</ul><p><small>Per {nau_a()}.</small></p>'
  "<p><b>Who should care:</b> collectors chasing the headliner, box toppers and foil treatments, which live mostly in Collector Boosters and boxes. <b>Who shouldn't:</b> drafters and players who want the cards to play, since Booster Packs, the Bundle or Draft Night are the cheaper way in, and singles usually cost less than opening for one card.</p>"
  f'<h2 id="should-you-preorder">Should you preorder Nauctis now?</h2>'
  + checked({"last_checked": NAU_CHECKED, "source": NAU_SRC})
  + f"<p>Our early call, re-checked {nice_iso(NAU_CHECKED)}: hold most sealed product until the set is fully previewed. With Story starting Jan 4, 2027 and full previews still ahead in January, waiting for full spoilers and decklists before locking in Collector Boxes or Commander decks still makes sense, and store prices often fall after release. "
  f"These are timing calls on Wizards' MSRPs, not final buy/skip verdicts; we'll add those to {_n_set_link} and {_n_cmd_link} once the cards and decklists are out. For the latest per-deck Amazon breakdown, see {_n_cmd_link}.</p>"
  "<table><tr><th>Product</th><th>MSRP</th><th>Call</th><th>Why</th></tr>"
  + "".join(f"<tr><td>{E(a)}</td><td>{E(b)}</td><td><b>{E(c)}</b></td><td>{E(d)}</td></tr>" for a, b, c, d in NAU_CALLS) + "</table>"
  "<h2>Standard rotation on Jan 29, 2027</h2>"
  f'<p>Wizards lists Standard rotation on Jan 29, 2027, the day Nauctis prerelease events begin, so Standard players should expect the format to change with this set: seven older sets leave Standard at once (Wilds of Eldraine through Duskmourn: House of Horror), while Magic: The Gathering Foundations remains legal (<a href="{BASE}/guides/mtg-2027-release-schedule.html#what-changes-2027">full 2027 rotation list</a>). Nauctis: The Sunken Realm (NAU) is legal in all formats; the Commander decks (NAC) and Special Guests (SPG) cards are legal in Commander, Legacy and Vintage ({nau_a()}).</p>'
  f'<h2>Add the dates to your calendar</h2><p>Prerelease and release dates for Nauctis are in our calendar feed: {ics_link("calendar.ics")}.</p>'
  "<h2>Where to check prices</h2><ul>" + "".join(f"<li>{E(n)}: {retail_links(q, a)}</li>" for n, q, a in _n_retail) + "</ul>"
  f'<div class=card><h3>{_n_set_link}</h3><p>{vtag(nau_set)}{E(nau_set["note"])}</p>{amz_btn(nau_set)}</div>'
  f'<div class=card><h3>{_n_cmd_link}</h3><p>{vtag(nau_cmd)}{E(nau_cmd["note"])}</p>{amz_btn(nau_cmd)}</div>'
  f'<p class=disc><small>{DISCLOSURE_HTML}</small></p>'
  "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{E(a)}</p>" for q, a in _n_faq)
  + f'<p>Related: the <a href="{BASE}/guides/mtg-2027-release-schedule.html">MTG 2027 release schedule</a>, {_n_set_link}, {_n_cmd_link}, the next set on our calendar, <a href="{BASE}/p/{nau_dd["slug"]}.html">{E(nau_dd["name"])}</a> ({nice_date(nau_dd)}), and the full <a href="{BASE}/">release calendar</a>.</p>'
  + f"<h2>Get the weekly release email</h2><p>What's Dropping covers what's releasing next, date and price changes, and a buy-or-skip verdict for each product.</p>{FORM}<p><small>Last updated: {tdate()}</small></p>")
NAU_DESC = "Nauctis: The Sunken Realm release guide: Feb 5, 2027 release, Jan 29–Feb 4 prerelease, every MSRP, the four Commander decks, Abyssal Lotus and what to preorder."
nau_ld = [
 {"@context": "https://schema.org", "@type": "Article", "headline": NAU_H1, "url": nau_url, "mainEntityOfPage": nau_url, "image": OG_IMAGE, "datePublished": NAU_PUBLISHED, "dateModified": PD,
  "author": {"@id": f"{SITE_URL}/#org"}, "publisher": {"@id": f"{SITE_URL}/#org"}, "isPartOf": {"@id": f"{SITE_URL}/#website"},
  "about": {"@type": "Thing", "name": nau_set["name"]}, "description": NAU_DESC, "citation": [NAU_SRC, NAU_PROD, NAU_WPN_DATES, NAU_GALLERY]},
 {"@context": "https://schema.org", **ORG},
 {"@context": "https://schema.org", "@type": "ItemList", "name": "Nauctis: The Sunken Realm products", "numberOfItems": 2,
  "itemListElement": [{"@type": "ListItem", "position": i+1, "url": f"{SITE_URL}/p/{r['slug']}.html", "name": r["name"]} for i, r in enumerate([nau_set, nau_cmd])]},
 {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
   {"@type": "ListItem", "position": 1, "name": "MTG Drops", "item": f"{SITE_URL}/"},
   {"@type": "ListItem", "position": 2, "name": "Guides", "item": f"{SITE_URL}/guides/"},
   {"@type": "ListItem", "position": 3, "name": "Nauctis release guide", "item": nau_url}]},
 {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in _n_faq]},
]
page(NAU_TITLE, NAU_DESC, nau_body, NAU_SLUG, nau_ld)
_nau_html = open(os.path.join("dist", NAU_SLUG)).read()
_assert_no_banned(_nau_html)
_assert_faq_match(_nau_html, "<h2>FAQ</h2>")
if "Proposed" in _nau_html: raise SystemExit("Proposed copy on the Nauctis guide")
if "mtgdrops-20" not in _nau_html or TCG_IMPACT_BASE not in _nau_html: raise SystemExit("Nauctis guide is missing affiliate links")
for _slug in ("nauctis-the-sunken-realm", "nauctis-commander"):
    _phtml = open(os.path.join("dist", f"p/{_slug}.html")).read()
    if NAU_SLUG not in _phtml: raise SystemExit("/p/" + _slug + ".html is missing the Nauctis guide link")
    if "Price: TBA" in _phtml or "Cards unrevealed" in _phtml: raise SystemExit("/p/" + _slug + ".html still says TBA/unrevealed")
GUIDES = [(G_SLUG, G_H1, (
            "Every Magic product from October to December 2026, grouped by month, with prices, buy/skip verdicts, " + ("a 2026 in review summary, a January 2027 buy/preorder table, Q1 2027 preorder picks (Nauctis, Feb 5), an MTG holiday card & promo 2026 recap, January 2027 gift-card picks by budget, " if G_JAN27 else ("a December 2026 buy/preorder table, a Late Dec 2026 to Q1 2027 preorder bridge (Nauctis, Feb 5), an MTG holiday card & promo 2026 answer, post-Christmas gift-card picks by budget, " if G_DEC_HOLIDAY else "a December 2026 buy/preorder table, ")) + "a dated Star Trek preorder price table, a Black Friday 2026 recap and the November 2026 week-by-week table."
            if G_LEAD_IS_DEC else
            "Every Magic product from October to December 2026, grouped by month, with prices, buy/skip verdicts, a dated Star Trek preorder price table, Black Friday buy-now-or-wait calls with dated retailer early-sale windows, holiday gift picks and a week-by-week table of what to buy or preorder in November 2026.")),
          (ST_SLUG, ST_H1, "Everything in the Nov 13, 2026 Star Trek set: every product and MSRP, the four Commander decks, key dates, signed cards and what to buy."),
          (NAU_SLUG, NAU_H1, "The first MTG set of 2027: Feb 5 release, Jan 29–Feb 4 prerelease, every MSRP, the four Commander decks, Abyssal Lotus and Sunken Treasures, and whether to preorder now."),
          (Y_SLUG, Y_H1, "Every 2027 MTG set and Commander deck on our calendar: Nauctis, Darkhold Destiny, Titanbreach and Zhalfir, with dates, MSRPs and preorder status.")]
gi_url = url("guides/index.html")
page("MTG Guides: Release Roundups & Gift Picks | MTG Drops", "MTG Drops guides: Magic: The Gathering release roundups, buying guides and gift picks, generated from our release calendar.",
     f'<nav class=bc aria-label=Breadcrumb><a href="{BASE}/">MTG Drops</a> › Guides</nav><h1>MTG Drops Guides</h1><p class=about><small><b>About MTG Drops:</b> {E(ABOUT)}</small></p>'
     + "".join(f'<div class=card><h2><a href="{BASE}/{p}">{E(t)}</a></h2><p>{E(d)}</p></div>' for p, t, d in GUIDES)
     + f'<p>Also see the <a href="{BASE}/secret-lair.html">Secret Lair drops hub</a> and the full <a href="{BASE}/">release calendar</a>.</p>{FORM}<p><small>Last updated: {tdate()}</small></p>',
     "guides/index.html",
     [{"@context": "https://schema.org", "@type": "CollectionPage", "name": "MTG Drops Guides", "url": gi_url, "dateModified": PD, "isPartOf": {"@id": f"{SITE_URL}/#website"}},
      {"@context": "https://schema.org", "@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i+1, "url": url(p), "name": t} for i, (p, t, d) in enumerate(GUIDES)]},
      {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": 1, "name": "MTG Drops", "item": f"{SITE_URL}/"}, {"@type": "ListItem", "position": 2, "name": "Guides", "item": gi_url}]}])
NL_TITLE = "What's Dropping: Weekly MTG Release Newsletter | MTG Drops"
NL_DESC = "What's Dropping is a free weekly MTG email, sent Mondays: upcoming sets, Commander decks and Secret Lair drops, date and price changes, and buy/skip calls."
nl_url = url("newsletter.html")
page(NL_TITLE, NL_DESC,
     f'<nav class=bc aria-label=Breadcrumb><a href="{BASE}/">MTG Drops</a> › Newsletter</nav><h1>What\'s Dropping</h1><p>One email a week: what releases, what\'s on preorder, buy or skip.</p>{FORM}'
     "<h2>What's in each issue</h2><p>What's Dropping is a free weekly email from MTG Drops. Each issue covers the Magic: The Gathering products coming up next, new announcements from Wizards of the Coast (sets, Commander decks, Secret Lair drops and Universes Beyond), date and price changes, and a short buy-or-skip verdict for each product. It's short enough to read in a couple of minutes.</p>"
     "<ul><li><b>This week and next:</b> what releases or goes on sale, with dates and MSRPs</li><li><b>New announcements:</b> sets, Commander precons and Secret Lair drops added to the calendar</li><li><b>Changes:</b> delays, sell-outs, date moves and price updates</li><li><b>Buy, wait or skip:</b> our short call on each product, the same verdicts as on the site</li></ul>"
     f'<h2>When it arrives</h2><p>Every Monday morning (US Central time). It is built from the same data as the <a href="{BASE}/">release calendar</a> and the <a href="{BASE}/secret-lair.html">Secret Lair schedule</a>, so nothing in the email contradicts the site. You can unsubscribe at any time from the link in every email, and we never share or sell your address.</p>'
     f'<h2>Prefer a calendar or RSS?</h2><p>Add every release to your calendar ({ics_link("calendar.ics")}) or follow the <a href="{BASE}/feed.xml">RSS feed</a>.</p>',
     "newsletter.html",
     [{"@context": "https://schema.org", "@type": "WebPage", "@id": nl_url + "#page", "name": NL_TITLE, "url": nl_url, "description": NL_DESC, "dateModified": PD, "isPartOf": {"@id": f"{SITE_URL}/#website"}, "publisher": {"@id": f"{SITE_URL}/#org"}},
      {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": 1, "name": "MTG Drops", "item": f"{SITE_URL}/"}, {"@type": "ListItem", "position": 2, "name": "Newsletter", "item": nl_url}]}])
# ---- Sponsor media kit (/sponsor.html). No traffic, subscriber or price figures are published here: stats on request, rates by quote. ----
SPONSOR_EMAIL = "sponsors@mtgdrops.com"
sp_url = url("sponsor.html")
SP_TITLE = "Sponsor MTG Drops: Media Kit & Sponsor Policy | MTG Drops"
SP_DESC = "MTG Drops media kit: reach Magic: The Gathering players tracking releases, Secret Lair drops and Commander precons. Newsletter, banner and featured calendar placements."
SP_PLACEMENTS = [
 ("Newsletter sponsor slot", "A sponsor slot in What's Dropping, our free weekly release email, shown near the top of the issue and labeled Sponsored: a short message and a link."),
 ("Site banner", "A labeled sponsor banner on the release calendar home page and the Secret Lair hub, the pages readers check when a new drop or set is announced."),
 ("Featured calendar listing", "A highlighted, Sponsored-labeled card in the release calendar for a store, product or event. Featured listings sit alongside our normal listings and never replace or reorder Wizards of the Coast release data."),
 ("Product or guide page sponsor", "A labeled sponsor line on a relevant product page or buying guide, for example a store with stock of a particular Commander deck. Available for selected pages."),
]
SP_FIT = ["Local game stores and online retailers of sealed product and singles", "Accessory makers: sleeves, deck boxes, playmats, storage", "Card grading, shipping and collection tools", "Magic content creators, podcasts and events"]
SP_POLICY = [
 "Every paid placement is labeled Sponsored, on the site and in the newsletter, right next to the placement, so readers can tell it apart from our own content.",
 "Sponsor links carry rel=\"sponsored\" so search engines can identify them too.",
 "Sponsors never buy coverage or a verdict. Release dates, prices and buy/wait/skip verdicts are set by MTG Drops from official and reputable sources, and a sponsor's own products get the same verdicts as everyone else's.",
 "If we write about a product or company that is currently sponsoring us, we say so in that piece.",
 "Sponsorship is separate from our affiliate links. Some links on MTG Drops are affiliate links (Amazon Associates; TCGplayer links are marked sponsored), and we disclose that on every page where they appear: " + DISCLOSURE,
 "We may decline any sponsorship that doesn't fit our readers. Sponsors do not receive newsletter subscribers' email addresses.",
]
SP_ASK = ["Your company and what you'd like to promote", "Which placement(s) interest you and your preferred dates or weeks", "Your landing page URL", "Any campaign goals (awareness, a launch, a sale, an event)"]
sp_faq = [
 ("How much does it cost to sponsor MTG Drops?", f"Rates depend on the placement and dates. Contact {SPONSOR_EMAIL} for a quote."),
 ("How many readers does MTG Drops have?", f"Current site traffic and newsletter stats are available on request from {SPONSOR_EMAIL}."),
 ("Are sponsored placements labeled?", "Yes. Every paid placement is labeled Sponsored, and sponsor links use rel=\"sponsored\". Sponsors cannot buy a verdict or change our release data."),
 ("Who reads MTG Drops?", "Magic: The Gathering players who track upcoming releases: people planning set and Commander precon purchases, Secret Lair buyers watching sale dates, and gift buyers checking what's worth getting."),
]
sp_body = (f'<nav class=bc aria-label=Breadcrumb><a href="{BASE}/">MTG Drops</a> › Sponsor</nav><h1>Sponsor MTG Drops</h1>'
  f'<p>Reach Magic: The Gathering players while they plan their next purchase. Email <a href="mailto:{SPONSOR_EMAIL}">{SPONSOR_EMAIL}</a> for current stats and a quote.</p>'
  f'<h2>What MTG Drops is</h2><p>{E(ABOUT)} Every product has a release date, known prices, sources and a short buy/wait/skip verdict; the <a href="{BASE}/secret-lair.html">Secret Lair hub</a> tracks drops on sale now and coming up, and our <a href="{BASE}/guides/">guides</a> cover seasonal releases and big sets. <a href="{BASE}/newsletter.html">What\'s Dropping</a> is the free weekly email version.</p>'
  "<h2>Who reads it</h2><ul><li>MTG players tracking upcoming sets and Universes Beyond releases, and deciding what to preorder</li><li>Secret Lair buyers watching sale dates, prices and what's worth it</li><li>Commander players comparing precons before they buy</li><li>Gift buyers looking for a safe Magic purchase</li></ul>"
  "<p>Our readers arrive with buying intent, so sponsorships fit:</p><ul>" + "".join(f"<li>{E(x)}</li>" for x in SP_FIT) + "</ul>"
  f'<p><b>Audience numbers:</b> current traffic and newsletter stats are available on request at <a href="mailto:{SPONSOR_EMAIL}">{SPONSOR_EMAIL}</a>. We don\'t publish estimates.</p>'
  "<h2>Placements</h2>" + "".join(f"<div class=card><h3>{E(t)}</h3><p>{E(d)}</p><p><b>Rate:</b> contact us</p></div>" for t, d in SP_PLACEMENTS)
  + "<h2>Rates</h2><p>We quote each sponsorship based on placement, dates and length. There's no public rate card yet: contact us and we'll reply with availability and pricing.</p>"
  "<h2>Sponsorship and disclosure policy</h2><ul>" + "".join(f"<li>{E(x)}</li>" for x in SP_POLICY) + f"<li>{E(GA_DISCLOSURE)} See <a href=\"{GA_POLICY_URL}\">how Google uses data from sites that use its services</a>.</li></ul>"
  f'<h2>How to book</h2><p>Email <a href="mailto:{SPONSOR_EMAIL}">{SPONSOR_EMAIL}</a> with:</p><ul>' + "".join(f"<li>{E(x)}</li>" for x in SP_ASK) + "</ul>"
  "<h2>FAQ</h2>" + "".join(f"<h3>{E(q)}</h3><p>{E(a)}</p>" for q, a in sp_faq)
  + f'<p><small>MTG Drops is independent and not affiliated with Wizards of the Coast. Last updated: {tdate()}</small></p>')
sp_ld = [
 {"@context": "https://schema.org", "@type": "WebPage", "name": SP_TITLE, "url": sp_url, "description": SP_DESC, "dateModified": PD, "isPartOf": {"@id": f"{SITE_URL}/#website"}, "about": {"@id": f"{SITE_URL}/#org"}},
 {"@context": "https://schema.org", **ORG, "contactPoint": {"@type": "ContactPoint", "contactType": "advertising and sponsorships", "email": SPONSOR_EMAIL, "availableLanguage": "English"}},
 {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": 1, "name": "MTG Drops", "item": f"{SITE_URL}/"}, {"@type": "ListItem", "position": 2, "name": "Sponsor", "item": sp_url}]},
 {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in sp_faq]},
]
page(SP_TITLE, SP_DESC, sp_body, "sponsor.html", sp_ld)
items = "".join(f"<item><title>{E(r['name'])} — {r['release_date']}</title><link>{SITE_URL}/p/{r['slug']}.html</link><guid>{SITE_URL}/p/{r['slug']}.html</guid><description>{E(r['note'])}</description></item>" for r in up if not r.get("placeholder"))
open("dist/feed.xml", "w").write(f'<?xml version="1.0"?><rss version="2.0"><channel><title>MTG Drops</title><link>{SITE_URL}/</link><description>Upcoming MTG releases</description>{items}</channel></rss>')
def lastmod(p): return new_dates[(p + "index.html") if p == "" or p.endswith("/") else p]["date"]
open("dist/sitemap.xml","w").write('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+"".join(f"<url><loc>{SITE_URL}/{p}</loc><lastmod>{lastmod(p)}</lastmod></url>" for p in ["","secret-lair.html","guides/"]+[g[0] for g in GUIDES]+["newsletter.html","sponsor.html"]+[f"p/{r['slug']}.html" for r in public])+"</urlset>")
# ---- iCalendar feeds (RFC 5545): /calendar.ics (every dated release) and /secret-lair.ics (Secret Lair only) ----
# Default: all-day events (DTSTART;VALUE=DATE, DTEND = next day). Set Phasers to Superdrop is the exception:
# timed SALE (Nov 9 9 AM PT) + separate PRE-QUEUE (Nov 9 8 AM PT) as UTC DTSTART/DTEND, no all-day duplicate.
# Stable UIDs (<slug>@mtgdrops.com), DTSTAMP from the entry's last_checked date so an unchanged entry produces
# byte-identical output, CRLF line endings, lines folded at 75 octets. These are calendar events, not schema.org Event.
def ics_esc(t): return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
def ics_fold(line):
    b = line.encode("utf-8"); out = []; first = True
    while b:
        n = 75 if first else 74; cut = min(n, len(b))
        while cut < len(b) and (b[cut] & 0xC0) == 0x80: cut -= 1  # never split a UTF-8 sequence
        out.append((b"" if first else b" ") + b[:cut]); b = b[cut:]; first = False
    return b"\r\n".join(out)
def ics_events(rs):
    ev = []
    for r in rs:
        if not dated(r) or (r.get("placeholder") and r["status"] != "confirmed"): continue
        d0 = datetime.date.fromisoformat(r["release_date"]); link = f"{SITE_URL}/p/{r['slug']}.html" if not r.get("placeholder") else f"{SITE_URL}/"
        stamp = (r.get("last_checked") or r["release_date"]).replace("-", "") + "T000000Z"
        flag = " (delayed)" if r.get("delayed") else " (sold out)" if r.get("sold_out") else "" if r["status"] == "confirmed" else f" ({r['status']})"
        # Set Phasers: timed sale (9 AM PT) + pre-queue (8 AM PT) as UTC; skip all-day VALUE=DATE for this slug.
        # Nov 9, 2026 is after the Nov 1 DST end, so PT = UTC-8 (9 AM PT = 17:00Z, 8 AM PT = 16:00Z).
        if r["slug"] == "secret-lair-star-trek-set-phasers-superdrop":
            nm = short_name(r)
            dsc = f"{r['type']}. {r['note']} Details: {link}"
            ev.append((r["slug"], "20261109T170000Z", "20261109T180000Z", nm + " sale (9 AM PT)", "Sale opens 9 AM PT on MagicSecretLair.com. " + dsc, link, stamp, True))
            ev.append((r["slug"] + "-prequeue", "20261109T160000Z", "20261109T170000Z", nm + " pre-queue (8 AM PT)", "Pre-queue opens 8 AM PT on MagicSecretLair.com. " + dsc, link, stamp, True))
            continue
        ev.append((r["slug"], d0, d0 + datetime.timedelta(days=1), short_name(r) + flag, f"{r['type']}. {r['note']} Details: {link}", link, stamp, False))
        if r.get("prerelease_dates"):  # [first, last] ISO days of the announced prerelease week, as its own multi-day event
            p0, p1 = (datetime.date.fromisoformat(x) for x in r["prerelease_dates"])
            ev.append((r["slug"] + "-prerelease", p0, p1 + datetime.timedelta(days=1), short_name(r) + " prerelease (local game stores)", f"Prerelease events at local game stores, the week before the {nice_date(r)} release (Wizards). Details: {link}", link, stamp, False))
    return ev
CYBER_LINK = tcg("Magic The Gathering")
LYLGS_EVENT = ("lgs-sol-ring-promo-2026", datetime.date(2026, 12, 11), datetime.date(2026, 12, 12), "Love Your Local Game Store: Sol Ring promo starts (NA/APAC/Japan)",
               "Spend $50 on Magic sealed product in one in-person visit at a participating WPN store to get one traditional foil retro-frame Sol Ring promo. Starts Dec 11, 2026 in North America, Asia-Pacific and Japan; Jan 8, 2027 in other regions. One per customer, no end date, while supplies last; each store decides whether preorders count. Source: " + LYLGS_SRC,
               LYLGS_SRC, "20261207T000000Z", False)
CYBER_EVENT = ("tcgplayer-cyber-weekend-2026", "20261128T140000Z", "20261202T040000Z", "TCGplayer Cyber Weekend (10% store credit)",
               "TCGplayer Cyber Weekend: Nov 28, 2026 9 AM ET through Dec 1, 2026 11 PM ET. Buyers earn 10% store credit on all products (subscribers 13%+). Source: TCGplayer announcement to affiliates, Nov 16, 2026. Shop: " + CYBER_LINK,
               CYBER_LINK, "20261123T000000Z", True)
def ics(name, desc, rs, extra=()):
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//MTG Drops//Release calendar//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
         "X-WR-CALNAME:" + ics_esc(name), "X-WR-CALDESC:" + ics_esc(desc), "REFRESH-INTERVAL;VALUE=DURATION:P1D", "X-PUBLISHED-TTL:P1D"]
    for uid, a, b, summ, dsc, link, stamp, timed in list(ics_events(rs)) + list(extra):
        if timed:
            L += ["BEGIN:VEVENT", f"UID:{uid}@mtgdrops.com", f"DTSTAMP:{stamp}", f"DTSTART:{a}", f"DTEND:{b}",
                  "SUMMARY:" + ics_esc(summ), "DESCRIPTION:" + ics_esc(dsc), f"URL:{link}", "END:VEVENT"]
        else:
            L += ["BEGIN:VEVENT", f"UID:{uid}@mtgdrops.com", f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{a:%Y%m%d}", f"DTEND;VALUE=DATE:{b:%Y%m%d}",
                  "SUMMARY:" + ics_esc(summ), "DESCRIPTION:" + ics_esc(dsc), f"URL:{link}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    L.append("END:VCALENDAR")
    return b"".join(ics_fold(l) + b"\r\n" for l in L)
open("dist/calendar.ics", "wb").write(ics("MTG Drops: MTG release calendar", "Every upcoming Magic: The Gathering release from mtgdrops.com", data, [CYBER_EVENT, LYLGS_EVENT]))
open("dist/secret-lair.ics", "wb").write(ics("MTG Drops: Secret Lair drops", "Secret Lair drop dates from mtgdrops.com/secret-lair.html", [r for r in data if r["type"] == "Secret Lair"]))
# Persist page dates (committed). Only pages built this run are kept.
_pd_new = json.dumps(dict(sorted(new_dates.items())), indent=1, sort_keys=True) + "\n"
if not os.path.exists(PAGE_DATES_FILE) or open(PAGE_DATES_FILE).read() != _pd_new: open(PAGE_DATES_FILE, "w").write(_pd_new)
open("dist/robots.txt","w").write(f"User-agent: *\nAllow: /\nContent-Signal: ai-train=no, search=yes, ai-input=yes\nSitemap: {SITE_URL}/sitemap.xml\n")
# GitHub Pages publishes dist as a static artifact and does not run Jekyll. .nojekyll is still
# emitted so a Jekyll build would not drop dot-directories such as .well-known. There is no
# _headers file; Pages cannot set Content-Type or Link response headers.
open("dist/.nojekyll","w").write("")
# Agent Skills Discovery RFC v0.2.0 (https://schemas.agentskills.io/discovery/0.2.0/schema.json).
# llms.txt, the sitemap, and the api-catalog linkset stay where they already are (llms.txt, the
# HTML <link> hints, and /.well-known/api-catalog). This index lists skills only.
# GitHub Pages serves /.well-known/agent-skills/ as this same index.json (the no-slash path 301s
# there). There is no separate extensionless file: the directory name is agent-skills.
AGENT_SKILLS_SCHEMA = "https://schemas.agentskills.io/discovery/0.2.0/schema.json"
WHATS_DROPPING_DESC = ("Find what Magic: The Gathering products are dropping this week on the MTG Drops release calendar, including dates, prices, and buy/skip verdicts. Use when asked what is releasing, what to preorder, or what the calendar says.")
SECRET_LAIR_DESC = ("Read the MTG Drops Secret Lair schedule and separate drops that are on sale now from upcoming and ended ones, with dates, prices, and buy/skip verdicts. Use when asked which Secret Lair is on sale, when a drop goes on sale, or whether a drop is worth buying.")
def agent_skill_md(name, description, body):
    """SKILL.md bytes: YAML frontmatter (name + description) then markdown. Digest is sha256 of these bytes."""
    text = f"---\nname: {name}\ndescription: {json.dumps(description, ensure_ascii=False)}\n---\n\n{body.strip()}\n"
    return text.encode("utf-8")
def write_agent_skill(name, description, body):
    raw = agent_skill_md(name, description, body)
    path = os.path.join("dist/.well-known/agent-skills", name, "SKILL.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write(raw)
    return {"name": name, "type": "skill-md", "description": description,
            "url": f"/.well-known/agent-skills/{name}/SKILL.md",
            "digest": "sha256:" + hashlib.sha256(raw).hexdigest()}
whats_dropping_body = f"""# What's dropping this week

MTG Drops ({SITE_URL}/) is an independent Magic: The Gathering release calendar. It lists upcoming sets, Commander precons, Universes Beyond products, and Secret Lair drops, each with a date, known prices, and a short buy/skip verdict. It is not a store, a Discord bot, or an eBay monitor, and it is not affiliated with Wizards of the Coast.

Use this skill to answer what is releasing this week or soon, what a product costs, and whether MTG Drops says to buy, wait, or skip. Read the live pages below. Dates, prices, and verdicts come from those pages.

## Release calendar

Open {SITE_URL}/.

The page is titled "MTG Release Calendar 2026–2027". Under the calendar feed, "Add MTG release dates to Google Calendar" explains how to subscribe calendar.ics in Google Calendar, Apple Calendar, and Outlook. Products are grouped under month headings such as "Nov 2026". A dated product stays under its month heading through its release date. Starting the next day it is listed under "Already released", unless it is marked delayed. Delayed products stay in the upcoming groups. A product whose date is TBA stays under "Date TBA".

There is no "this week" filter and no date-range API. For this week, open the current month and read each card's date. The type buttons (All, and one per product type) only hide cards in a browser. The HTML includes every card.

Each product card shows:

- A type label (for example Main Set, Universes Beyond, Commander Precon, or Secret Lair).
- A status label such as "unconfirmed" when status is not confirmed, plus "sold out" or "delayed" when those flags are set. Delayed means the announced date has passed and stock may arrive after that date.
- The product name. It links to {SITE_URL}/p/{{slug}}.html. A placeholder that has no page yet is plain text, with no product URL.
- The release date, written like "Nov 13, 2026", or "TBA". When a prerelease window is announced, the date line adds "Prerelease" and that window.
- A short note. That note is the buy/skip writeup.
- "Last checked", with source links, when the entry records a check date.

## Product page

On {SITE_URL}/p/{{slug}}.html read:

- The Release line: date, status, and, when present, prerelease, sold out, and delayed.
- The Price section.
- The "Buy or skip?" section. The paragraph there is the verdict. Some products also have a structured verdict of buy, wait, skip, or mixed. Guide pages show that as "Verdict: Buy" (or Wait, Skip, or Mixed). On the calendar card, use the note.

The page links to TCGplayer and sometimes Amazon. Those are affiliate links. See Affiliate disclosure below. MTG Drops does not sell the product.

## Other ways to read the same calendar

- {SITE_URL}/calendar.ics — iCalendar feed of dated releases (all-day events). The event URL is the product page. When a placeholder is included, its event URL is the home page.
- {SITE_URL}/feed.xml — RSS of every product that has a page, upcoming and delayed first, then already released. Each item links to the product page and uses the note as the description.
- {SITE_URL}/llms.txt — curated text overview. The Releases section lists every product that has a page, in that same order. Each line has the date, type, and status, and notes when an item is delayed. The Main pages section links the calendar, guides, newsletter, and feeds.
- {SITE_URL}/guides/mtg-releases-fall-holiday-2026.html#{"december-2026" if G_LEAD_IS_DEC else "november-2026"} — the lead buy/preorder table on the fall/holiday guide ({"December 2026, covering Zeta (Dec 9), Doomsdrop (Dec 16), and already-published Star Trek and Nauctis calls" if G_LEAD_IS_DEC else "November 2026 only"}), with a dated Star Trek preorder price table (#star-trek-preorder-prices).{(" The same guide has a Late Dec 2026 to Q1 2027 preorder picks bridge (#q1-2027-preorders, linking Nauctis Feb 5, 2027 and the 2027 release schedule), an MTG holiday card & promo 2026 answer (#holiday-promo-2026; checked Dec 25, 2026: Wizards' Dec 14 holiday promo card is Feldon's Candy Cane, shared with stores, employees, partners and friends of Wizards; no holiday bundle or gift box; the promo players can get is the Love Your Local Game Store Sol Ring from Dec 11), post-Christmas picks (#after-christmas-picks), and gift-card picks by budget (#gifts-by-budget).") if G_DEC_HOLIDAY else ""} It is not a general weekly feed. The November 2026 week-by-week table remains at {SITE_URL}/guides/mtg-releases-fall-holiday-2026.html#november-2026. The {"Black Friday 2026 recap" if G_BF_PASSED else "Black Friday buy-now-or-wait section"} is {SITE_URL}/guides/mtg-releases-fall-holiday-2026.html#black-friday-2026. That section includes dated retailer early-sale windows (Target Thu Nov 5 – Sat Nov 7, Walmart Nov 12–15 and Nov 23–29, and a line that Amazon has not announced US Black Friday dates yet; last checked Nov 5, 2026). It does not change the published buy/wait/skip calls. Other months on that guide are listed under their own headings. The 2027 schedule is {SITE_URL}/guides/mtg-2027-release-schedule.html.
- {SITE_URL}/newsletter.html — describes the free Monday email "What's Dropping" (US Central time). The signup form posts to Buttondown. There is no newsletter API.

## Asking a question

{SITE_URL}/llms.txt has a Search section. It documents a Context7 ask endpoint. Append `&query=` and the URL-encoded question to the endpoint printed there. The response is documentation that answers the question, with a source link for each part. No API key is needed. If nothing matches, it says so. Treat that as a search over the published pages, not as live store stock or a price feed. When the calendar or a product page disagrees with a paraphrase, use the page.

## What is not published

data/releases.json is build input. It is not served. There is no JSON releases API. The sitemap of public pages is {SITE_URL}/sitemap.xml. The linkset at {SITE_URL}/.well-known/api-catalog points at the same Context7 ask endpoint, with llms.txt as its service doc.

## Affiliate disclosure

Every page states: "{DISCLOSURE_MD}"

Dates come from official and community sources. Verify before buying. Contact: contact@mtgdrops.com.
"""
secret_lair_body = f"""# Secret Lair schedule

Use this skill for Secret Lair questions: what is on sale now, what is upcoming, when a drop goes on sale, what it costs, and the buy/skip verdict. Read the live hub. Dates, prices, and verdicts come from that page.

## Hub page

Open {SITE_URL}/secret-lair.html.

The title and the H1 lead with the next dated sale (name and date). A subtitle under the H1 keeps the schedule framing. If no upcoming sale has a date, the title stays the schedule title.

Under the title, a line counts the three buckets, in the form "N on sale now · N upcoming · N recent / ended".

Then, in this order:

1. "Next Secret Lair drop". This is the next dated Secret Lair sale that is not delayed and not sold out, on or after today. It stays "next" through its sale day. If no such sale has a date, the page says the next drop is TBA.
2. A link to the Secret Lair calendar feed, {SITE_URL}/secret-lair.ics. That file is the feed. The Google, Apple, and download links on the page point at it.
3. "What is Secret Lair and how do drops work?", then "MTG Drops vs Secret Lair GG" (what this calendar covers versus the Secret Lair tracker at secretlair.gg).
4. "On sale now".
5. "Upcoming Secret Lair drops".
6. "Recent / ended".
7. "Secret Lair FAQ", including what is on sale now, what is next, the usual sale time, foil versus non-foil, and print-to-demand. The lists above are the schedule. When a drop's own card is more specific than the general FAQ, use the card.

Each drop card shows:

- The name, linked to {SITE_URL}/p/{{slug}}.html, plus "sold out" or "delayed" when those flags are set.
- Date: one of "On sale since {{date}}" (opened, still in the on-sale window), "On sale {{date}}" (not opened yet), "Went on sale {{date}}", "Went on sale {{date}}; sold out", "Date TBA", or a delayed line ("Delayed: was due {{date}}; Wizards says stock may arrive shortly after").
- Sale details, when that drop has a known window (time, store, end, or quantity). The window on the card overrides the general FAQ line that recent sales open at 9 a.m. PT, with a pre-queue from 8 a.m. PT, at MagicSecretLair.com.
- Price: the prices recorded for that drop. Standard 2026 drops are often $29.99 non-foil and $39.99 foil. Superdrops, bundles, and larger products are priced on their own. Read the card.
- Contents.
- "Our verdict": the buy/skip note for that drop.
- "Last checked", with sources, when a check date is recorded.

The product page repeats the release date and status, the price section, the card list when one is published, and "Buy or skip?".

## How a drop is bucketed

The hub applies these rules in order:

- Delayed: upcoming. A delayed drop is never listed as on sale now. Stock may arrive after the announced date.
- Sold out, and the sale date is today or earlier: recent / ended.
- No numeric date, or the sale date is still in the future: upcoming. TBA is upcoming.
- A known sale end date: on sale now while that end date is today or later; otherwise recent / ended.
- Otherwise (no sale end date): on sale now while the drop opened {SL_ONSALE_DAYS} or fewer days ago, then recent / ended. The hub says drops opened more than {SL_ONSALE_DAYS} days ago are listed as recent / ended unless an end date is known.

Limited print runs can sell out sooner, or stay listed at the store longer, than that window. For current stock, check Wizards' own store, MagicSecretLair.com: {SL_STORE}. MTG Drops does not sell Secret Lair products and does not take orders.

## Same facts elsewhere

{SITE_URL}/llms.txt lists every hub drop under "Secret Lair drops", labeled "on sale now", "upcoming", or "recent/ended", with the date line and price.

{SITE_URL}/secret-lair.ics is an iCalendar feed of Secret Lair drops only.

The home calendar ({SITE_URL}/) also includes Secret Lair cards in the month groups, and a "Next Secret Lair drop" line that links to this hub. For on-sale versus upcoming, use the hub sections.

## Asking a question

The Search section of {SITE_URL}/llms.txt documents the Context7 ask endpoint. Append `&query=` and the URL-encoded question to the endpoint printed there. It returns documentation with a source link for each part. No API key is needed. If nothing matches, it says so. It is not a stock or checkout API. For whether a drop is on sale, read the hub.

## What is not published

There is no JSON API of drops. data/releases.json is build input and is not served.

## Affiliate disclosure

Every page states: "{DISCLOSURE_MD}"

Dates come from official and community sources. Verify before buying. Not affiliated with Wizards of the Coast. Contact: contact@mtgdrops.com.
"""
agent_skills = [
    write_agent_skill("whats-dropping", WHATS_DROPPING_DESC, whats_dropping_body),
    write_agent_skill("secret-lair", SECRET_LAIR_DESC, secret_lair_body),
]
os.makedirs("dist/.well-known/agent-skills", exist_ok=True)
open("dist/.well-known/agent-skills/index.json", "w").write(json.dumps({
    "$schema": AGENT_SKILLS_SCHEMA,
    "skills": agent_skills,
}, indent=2) + "\n")
# Ask URL copied from live https://mtgdrops.com/llms.txt (the &query=<URL-encoded question> suffix there is a template, not part of the endpoint).
open("dist/.well-known/api-catalog","w").write(json.dumps({"linkset": [
 {"anchor": f"{SITE_URL}/.well-known/api-catalog", "item": [
  {"href": CONTEXT7_ASK_URL, "title": "MTG Drops Context7 ask"}]},
 {"anchor": CONTEXT7_ASK_URL, "service-doc": [
  {"href": f"{SITE_URL}/llms.txt", "type": "text/plain", "title": "llms.txt"}]}
]}, indent=2) + "\n")
open("dist/llms.txt","w").write(f"""# MTG Drops

> MTG Drops ({SITE_URL}/) is an independent release calendar for Magic: The Gathering: upcoming sets, Commander precons, Secret Lair drops and Universes Beyond products, each with release dates, known prices, a short buy/skip verdict and a free weekly newsletter. Not affiliated with Wizards of the Coast, and not a Discord bot or eBay monitor (it is unrelated to the "MTG Drop" Discord eBay-monitoring tool). Some links are affiliate links (Amazon Associates, TCGplayer).

## Search

{CONTEXT7_NOTE}

## Main pages
- [Release calendar]({SITE_URL}/): every upcoming MTG product grouped by month, plus how to add calendar.ics to Google Calendar, Apple Calendar, or Outlook
- [Secret Lair drops]({SITE_URL}/secret-lair.html): next drop in the title, schedule (on sale now, upcoming, recent), prices, buy/skip verdicts, Wizards' US ship windows by drop ({SITE_URL}/secret-lair.html#ship-dates), and how MTG Drops compares with Secret Lair GG
- [Guides]({SITE_URL}/guides/): release roundups and gift picks
""" + "".join(f"- [{t}]({url(p)}): {d}\n" for p, t, d in GUIDES) + f"""- [Newsletter]({SITE_URL}/newsletter.html): weekly "What's Dropping" email
- [Sponsor]({SITE_URL}/sponsor.html): media kit, sponsorship placements and disclosure policy (contact sponsors@mtgdrops.com)
- [RSS feed]({SITE_URL}/feed.xml)
- [Calendar feed (.ics), every release]({SITE_URL}/calendar.ics) and [Secret Lair only]({SITE_URL}/secret-lair.ics)
- [Sitemap]({SITE_URL}/sitemap.xml)

## Secret Lair drops

""" + SL_LLMS + """
## Releases
""" + "".join(f"- [{r['name']}]({SITE_URL}/p/{r['slug']}.html): {nice_date(r)}, {r['type']}, {r['status']}" + ("; delayed, stock may arrive after this date" if r.get("delayed") else "") + "\n" for r in up if not r.get("placeholder")))
open("dist/CNAME","w").write("mtgdrops.com\n")
def _assert_no_stale_tense():
    """Fail the build on future-tense copy about a date that has passed (visible text and JSON-LD alike):
    "goes on sale / releases on / release is <past date>" anywhere, and "preorders open" on the page of a released item."""
    mon = {m: i + 1 for i, m in enumerate(MON)}
    pat = re.compile(r"\b(goes on sale|releases on|release is)\s+(" + "|".join(MON) + r")[a-z]*\.?\s+(\d{1,2})(?:,\s*(\d{4}))?")
    released = {f"p/{r['slug']}.html" for r in public if is_past(r)}
    for root, _, files in os.walk("dist"):
        for fn in files:
            if not fn.endswith(".html"): continue
            path = os.path.join(root, fn); rel = os.path.relpath(path, "dist")
            t = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", open(path).read())).split())
            for m in pat.finditer(t):
                if datetime.date(int(m.group(4) or TODAY.year), mon[m.group(2)], int(m.group(3))) < TODAY:
                    raise SystemExit(f"stale future tense in {rel}: {m.group(0)!r}")
            if rel in released and re.search(r"\bpre-?orders? (are )?open", t, flags=re.I):
                raise SystemExit(f"'preorders open' on released item page {rel}")
def _assert_ga_tag():
    for root, _, files in os.walk("dist"):
        for fn in files:
            if not fn.endswith(".html"): continue
            path = os.path.join(root, fn); rel = os.path.relpath(path, "dist")
            if MEASUREMENT_ID not in open(path).read():
                raise SystemExit(f"Google Analytics measurement ID missing from {rel}")
_assert_no_stale_tense()
_assert_ga_tag()
print(f"built {len(data)} products")
