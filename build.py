"""Statische Stremio/Nuvio-addon: winnaars uit Wikipedia, IMDb-ID's uit Wikidata."""
import json, re, time, datetime, pathlib, urllib.parse, urllib.request
from html.parser import HTMLParser

UA = {"User-Agent": "award-catalogs/2.0 (https://github.com/aaronb90/award-catalogs)"}
WIKI = "https://en.wikipedia.org/w/api.php"
TV = "British Academy Television Award for Best "
# id: (type, naam, pagina's, alleen gemarkeerde winnaars?)
CATALOGS = {
    "bafta-film": ("movie", "BAFTA Winner", ["BAFTA Award for Best Film"], True),
    "bafta-series": ("series", "BAFTA Winner", [TV + "Drama Series", TV + "Scripted Comedy",
                     TV + "Mini-Series", TV + "International Programme"], True),
    "cannes": ("movie", "Palme d'Or Winner", ["Palme d'Or"], False),
    "venice": ("movie", "Leone d'oro Winner", ["Golden Lion"], False),
}

def get(url, params):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers=UA)
    for poging in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            print(f"  poging {poging + 1} mislukt: {e}", flush=True)
            if poging == 2:
                raise
            time.sleep(10)

class Tables(HTMLParser):
    """Verzamelt (jaar, artikel) uit tabellen met een kolom Year."""
    def __init__(self, marked_only):
        super().__init__()
        self.marked_only, self.found = marked_only, []
        self.table = self.has_year = self.italic = self.bold = self.skip = 0
        self.year, self.row, self.cell = 0, None, None
    def handle_starttag(self, tag, a):
        a = dict(a)
        style = a.get("style") or ""
        if tag == "table":
            if self.table or "wikitable" in (a.get("class") or ""):
                if not self.table:
                    self.has_year, self.year = 0, 0
                self.table += 1
        if not self.table:
            return
        if tag == "tr":
            self.row = {"marked": "background" in style, "title": None}
        elif tag in ("td", "th"):
            self.cell = {"tag": tag, "text": "", "marked": "background" in style}
        elif tag == "i": self.italic += 1
        elif tag == "b": self.bold += 1
        elif tag == "sup": self.skip += 1
        elif tag == "a" and self.row and self.cell and not self.row["title"]:
            href = a.get("href") or ""
            title = a.get("title") or ""
            italic = self.italic or "italic" in style
            if italic and href.startswith("/wiki/"):
                self.pending(title)
    def pending(self, title):
        self.row["title"] = title
        self.row["marked"] = self.row["marked"] or self.cell["marked"] or self.bold > 0
    def handle_data(self, data):
        if self.cell and not self.skip:
            self.cell["text"] += data
    def handle_endtag(self, tag):
        if not self.table:
            return
        if tag == "table": self.table -= 1
        elif tag == "i": self.italic = max(0, self.italic - 1)
        elif tag == "b": self.bold = max(0, self.bold - 1)
        elif tag == "sup": self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th") and self.cell:
            text = self.cell["text"].strip()
            if tag == "th" and text.lower().startswith("year"):
                self.has_year = 1
            m = re.match(r"(19|20)\d\d(?!s|\d)", text)
            if m and not (self.row and self.row["title"]):  # titel als "1917" is geen jaartal
                self.year = int(m.group())
            self.cell = None
        elif tag == "tr" and self.row:
            r = self.row
            if self.has_year and self.year and r["title"] and (r["marked"] or not self.marked_only):
                self.found.append((self.year, r["title"]))
            self.row = None

def page_winners(page, marked_only):
    data = get(WIKI, {"action": "parse", "page": page, "prop": "text", "redirects": 1,
                      "format": "json", "formatversion": 2})
    parser = Tables(marked_only)
    parser.feed(data["parse"]["text"])
    print(f"  {page}: {len(parser.found)} winnaars", flush=True)
    if not parser.found:
        raise ValueError("geen winnaars gelezen van " + page)
    return parser.found

def chunks(items):
    return (items[i:i + 50] for i in range(0, len(items), 50))

def imdb_ids(titles):
    qids = {}
    for part in chunks(titles):
        q = get(WIKI, {"action": "query", "titles": "|".join(part), "prop": "pageprops",
                       "ppprop": "wikibase_item", "redirects": 1, "format": "json",
                       "formatversion": 2})["query"]
        step = {x["from"]: x["to"] for x in q.get("normalized", [])}
        redirect = {x["from"]: x["to"] for x in q.get("redirects", [])}
        pages = {p["title"]: p.get("pageprops", {}).get("wikibase_item") for p in q["pages"]}
        for t in part:
            n = step.get(t, t)
            qids[t] = pages.get(redirect.get(n, n))
    ids = {}
    for part in chunks(sorted({q for q in qids.values() if q})):
        data = get("https://www.wikidata.org/w/api.php", {"action": "wbgetentities",
                   "ids": "|".join(part), "props": "claims", "format": "json"})
        for qid, ent in data["entities"].items():
            for claim in ent.get("claims", {}).get("P345", []):
                value = claim["mainsnak"].get("datavalue", {}).get("value", "")
                if value.startswith("tt"):
                    ids[qid] = value
                    break
    return {t: ids.get(q) for t, q in qids.items()}

def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

def build(cid, kind, pages, marked_only, path, manual):
    wins = [w for p in pages for w in page_winners(p, marked_only)]
    ids = imdb_ids(sorted({t for _, t in wins}))
    found = {}
    for year, title in wins:
        imdb = ids.get(title)
        if not imdb:
            print("  geen IMDb-ID:", year, title)
            continue
        name = re.sub(r" \([^)]*(film|series|miniseries|serial|programme)\)$", "", title)
        if year > found.get(imdb, (0, ""))[0]:
            found[imdb] = (year, name)
    for item in manual:
        if item.get("remove"):
            found.pop(item["imdb"], None)
        else:
            found[item["imdb"]] = (item["year"], item["title"])
    old = len(json.loads(path.read_text(encoding="utf-8"))["metas"]) if path.exists() else 0
    if not found or len(found) < old * 0.8:
        raise ValueError(f"verdacht weinig resultaten ({len(found)}), oude lijst blijft")
    ordered = sorted(found.items(), key=lambda x: (-x[1][0], x[1][1]))
    write(path, {"metas": [{"id": i, "type": kind, "name": n, "releaseInfo": str(y),
          "poster": f"https://images.metahub.space/poster/medium/{i}/img"}
          for i, (y, n) in ordered]})
    print(f"  klaar: {len(ordered)} titels. Nieuwste:", [(y, n) for _, (y, n) in ordered[:4]])

def main():
    docs = pathlib.Path("docs")
    extra = pathlib.Path("handmatig.json")
    manual = json.loads(extra.read_text(encoding="utf-8")) if extra.exists() else {}
    catalogs = []
    for cid, (kind, name, pages, marked) in CATALOGS.items():
        print("==", cid, flush=True)
        path = docs / "catalog" / kind / f"{cid}.json"
        try:
            build(cid, kind, pages, marked, path, manual.get(cid, []))
        except Exception as e:
            print(f"::warning::{cid} mislukt: {e}", flush=True)
        if path.exists():
            catalogs.append({"type": kind, "id": cid, "name": name})
    if not catalogs:
        raise SystemExit("Geen enkele catalogus gelukt")
    write(docs / "manifest.json", {"id": "community.awardwinners", "version": "1.1.0",
          "name": "Award Winners", "description": "BAFTA-, Cannes- en Venetië-winnaars",
          "resources": ["catalog"], "types": ["movie", "series"], "idPrefixes": ["tt"],
          "catalogs": catalogs})
    (docs / "updated.txt").write_text(datetime.date.today().strftime("%Y-%m"))

if __name__ == "__main__":
    main()
