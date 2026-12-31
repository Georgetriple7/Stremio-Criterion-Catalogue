#!/usr/bin/env python3
"""Build a static Stremio catalogue of the Criterion Collection into ./public"""
import base64, json, os, re, shutil, time, unicodedata
import urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

PAGE = "List_of_films_in_the_Criterion_Collection"
WIKI = "https://en.wikipedia.org/w/api.php"
DATA = "https://www.wikidata.org/w/api.php"
CINEMETA = "https://v3-cinemeta.strem.io"
# Wikimedia asks scripts to identify themselves with a way to get in touch
REPO = os.environ.get("GITHUB_REPOSITORY", "local/criterion")
UA = {"User-Agent": f"criterion-stremio-addon/1.1 (https://github.com/{REPO})"}

def get(url, **params):
    if params:
        url += "?" + urllib.parse.urlencode({**params, "format": "json"})
    for attempt in range(8):
        if params:
            time.sleep(2)  # go gently on Wikipedia and Wikidata
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                data = json.load(r)
            if data.get("error", {}).get("code") != "maxlag":
                return data
            wait = 10
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 7:
                raise
            after = e.headers.get("Retry-After", "")
            wait = int(after) if after.isdigit() else 15 * (attempt + 1)
        except Exception:
            if attempt == 7:
                raise
            wait = 5
        wait = min(wait, 300)
        print(f"Server busy, waiting {wait}s", flush=True)
        time.sleep(wait)
    raise RuntimeError("Gave up: the server stayed busy")

LOGO = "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"

class Tables(HTMLParser):
    """Collects each wikitable as rows of cells: {text, link, rs, cs}"""
    def __init__(self):
        super().__init__()
        self.tables, self.cell, self.inside, self.skip = [], None, False, []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.skip:
            if tag == self.skip[0]: self.skip.append(tag)
        elif tag == "style" or (tag == "sup" and "reference" in (a.get("class") or "")):
            self.skip = [tag]
        elif tag == "table" and "wikitable" in (a.get("class") or ""):
            self.tables.append([]); self.inside = True
        elif self.inside and tag == "tr":
            self.tables[-1].append([])
        elif self.inside and tag in ("td", "th") and self.tables[-1]:
            self.cell = {"text": "", "link": None, "rs": int(a.get("rowspan") or 1), "cs": int(a.get("colspan") or 1)}
            self.tables[-1][-1].append(self.cell)
        elif self.cell and tag == "a" and not self.cell["link"]:
            href = a.get("href") or ""
            if href.startswith("/wiki/"):
                self.cell["link"] = urllib.parse.unquote(href[6:].split("#")[0]).replace("_", " ")
    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]: self.skip.pop()
        elif tag == "table": self.inside, self.cell = False, None
        elif tag in ("td", "th"): self.cell = None
    def handle_data(self, data):
        if self.cell and not self.skip: self.cell["text"] += data

def grid(rows):
    """Expand rowspan/colspan so every row has every column."""
    out, carry = [], {}
    for cells in rows:
        row, col, queue = [], 0, list(cells)
        while queue or col in carry:
            if col in carry:
                cell, left = carry.pop(col)
                row.append(cell)
                if left > 1: carry[col] = (cell, left - 1)
                col += 1
            else:
                cell = queue.pop(0)
                for _ in range(cell["cs"]):
                    row.append(cell)
                    if cell["rs"] > 1: carry[col] = (cell, cell["rs"] - 1)
                    col += 1
        out.append(row)
    return out

def parse_films(html):
    parser = Tables(); parser.feed(html)
    films, seen = [], set()
    for table in map(grid, parser.tables):
        if not table: continue
        head = [c["text"].strip().lower() for c in table[0]]
        def col(*keys):
            return next((i for k in keys for i, h in enumerate(head) if k in h), None)
        t, y, d = col("included films", "film"), col("year"), col("director")
        # "spine number (of film)" wins over the box set's own number
        s = col("spine number", "spine")
        if "film release year" in head and t == head.index("film release year"):
            t = col("title")
        if t is None or y is None: continue
        for row in table[1:]:
            if len(row) <= max(t, y): continue
            raw = row[t]["text"].strip()
            if raw.endswith("*"): continue          # LaserDisc only
            title = raw.replace("†", "").strip().strip('"“”')
            year = re.search(r"(18|19|20)\d\d", row[y]["text"])
            if not title or not year or (title, year[0]) in seen: continue
            seen.add((title, year[0]))
            spine = re.search(r"\d+", row[s]["text"]) if s is not None and s < len(row) else None
            films.append({"title": title, "year": year[0], "link": row[t]["link"],
                          "director": row[d]["text"].strip() if d is not None and d < len(row) else "",
                          "spine": int(spine[0]) if spine else 0})
    return films

def batches(seq, n=50):
    for i in range(0, len(seq), n): yield seq[i:i + n]

def add_imdb_ids(films):
    """Wikipedia link -> Wikidata item -> IMDb ID (no title guessing)."""
    qids = {}
    for chunk in batches(sorted({f["link"] for f in films if f["link"]})):
        q = get(WIKI, action="query", prop="pageprops", ppprop="wikibase_item",
                redirects=1, titles="|".join(chunk))["query"]
        norm = {x["from"]: x["to"] for x in q.get("normalized", [])}
        redir = {x["from"]: x["to"] for x in q.get("redirects", [])}
        found = {p["title"]: p.get("pageprops", {}).get("wikibase_item") for p in q["pages"].values()}
        for title in chunk:
            n = norm.get(title, title)
            qids[title] = found.get(redir.get(n, n))
    info = {}
    for chunk in batches(sorted({v for v in qids.values() if v})):
        for qid, ent in get(DATA, action="wbgetentities", props="claims", ids="|".join(chunk))["entities"].items():
            def values(prop):
                return [c["mainsnak"]["datavalue"]["value"] for c in ent.get("claims", {}).get(prop, [])
                        if "datavalue" in c["mainsnak"]]
            tt = next((v for v in values("P345") if v.startswith("tt")), None)
            series = any(v["id"] in ("Q5398426", "Q1259759") for v in values("P31"))
            info[qid] = (tt, "series" if series else "movie")
    for f in films:
        f["id"], f["type"] = info.get(qids.get(f["link"]), (None, "movie"))

def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s.replace("&", "and"))

def cinemeta_match(f):
    """Fallback: exact title and year (+/- 1) search."""
    try:
        res = get(f"{CINEMETA}/catalog/movie/top/search={urllib.parse.quote(f['title'], safe='')}.json")
    except Exception:
        return None
    for m in res.get("metas", []):
        year = re.match(r"\d{4}", str(m.get("releaseInfo", "")))
        if year and norm(m.get("name", "")) == norm(f["title"]) and abs(int(year[0]) - int(f["year"])) <= 1:
            return m.get("imdb_id") or m.get("id")

def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

def logo_url():
    owner, name = REPO.split("/", 1)
    return f"https://{owner.lower()}.github.io/{name}/logo.png"

def enrich(meta):
    """Add the synopsis, rating, genres etc. from Cinemeta, Stremio's own source."""
    try:
        full = get(f"{CINEMETA}/meta/{meta['type']}/{meta['id']}.json").get("meta") or {}
    except Exception:
        return  # keep the basic details
    note = meta["description"]
    for key in ("description", "runtime", "imdbRating", "genres", "director", "cast", "links",
                "trailers", "trailerStreams", "released", "background", "logo"):
        if full.get(key):
            meta[key] = full[key]
    if full.get("description"):
        meta["description"] = f"{full['description']} {note}"

def main():
    films = parse_films(get(WIKI, action="parse", page=PAGE, prop="text", formatversion=2)["parse"]["text"])
    print(len(films), "titles on the list")
    if len(films) < 1000:
        raise SystemExit("Too few titles: the page layout probably changed. Not publishing.")
    add_imdb_ids(films)
    for f in films:
        if not f["id"]: f["id"] = cinemeta_match(f)
    films.sort(key=lambda f: -f["spine"])
    metas, used, missed = [], set(), []
    for f in films:
        if not f["id"]:
            missed.append(f"{f['title']} ({f['year']})"); continue
        if f["id"] in used: continue
        used.add(f["id"])
        about = f"Directed by {f['director']}." + (f" Criterion spine #{f['spine']}." if f["spine"] else "")
        metas.append({"id": f["id"], "type": f["type"], "name": f["title"], "releaseInfo": f["year"],
                      "poster": f"https://images.metahub.space/poster/medium/{f['id']}/img",
                      "background": f"https://images.metahub.space/background/medium/{f['id']}/img",
                      "logo": f"https://images.metahub.space/logo/medium/{f['id']}/img", "description": about})
    print("Fetching film details...", flush=True)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(enrich, metas))
    print(sum("imdbRating" in m for m in metas), "have a rating")
    out = Path("public"); shutil.rmtree(out, ignore_errors=True)
    write(out / "manifest.json", {
        "id": "community.criterion.catalogue", "version": "1.3.0", "logo": logo_url(),
        "name": "Criterion Collection",
        "description": "Films released in the Criterion Collection, newest spine number first.",
        "resources": ["catalog"], "types": ["movie", "series"],
        "catalogs": [{"type": "movie", "id": "criterion", "name": "Criterion Collection", "extra": [{"name": "skip"}]}]})
    write(out / "catalog/movie/criterion.json", {"metas": metas[:100]})
    for i, chunk in enumerate(batches(metas, 100)):
        if i: write(out / f"catalog/movie/criterion/skip={i * 100}.json", {"metas": chunk})
    (out / "logo.png").write_bytes(base64.b64decode(LOGO))
    (out / "unmatched.txt").write_text("\n".join(missed), encoding="utf-8")
    print(len(metas), "in the catalogue,", len(missed), "unmatched")

if __name__ == "__main__":
    main()
