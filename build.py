#!/usr/bin/env python3
"""Build a static Stremio catalogue of the Criterion Collection into ./public"""
import json, os, re, shutil, time, unicodedata
import urllib.error, urllib.parse, urllib.request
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
        url += "?" + urllib.parse.urlencode({**params, "format": "json", "maxlag": 5})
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
    out = Path("public"); shutil.rmtree(out, ignore_errors=True)
    write(out / "manifest.json", {
        "id": "community.criterion.catalogue", "version": "1.1.0", "name": "Criterion Collection",
        "description": "Films released in the Criterion Collection, newest spine number first.",
        "resources": ["catalog"], "types": ["movie", "series"],
        "catalogs": [{"type": "movie", "id": "criterion", "name": "Criterion Collection", "extra": [{"name": "skip"}]}]})
    write(out / "catalog/movie/criterion.json", {"metas": metas[:100]})
    for i, chunk in enumerate(batches(metas, 100)):
        if i: write(out / f"catalog/movie/criterion/skip={i * 100}.json", {"metas": chunk})
    (out / "unmatched.txt").write_text("\n".join(missed), encoding="utf-8")
    print(len(metas), "in the catalogue,", len(missed), "unmatched")

if __name__ == "__main__":
    main()
