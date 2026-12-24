"""Bouwt een statische Stremio/Nuvio-addon met prijswinnaars in docs/."""
import json, time, datetime, pathlib, urllib.parse, urllib.request

UA = {"User-Agent": "award-catalogs/1.0 (GitHub Actions)"}
TV = "British Academy Television Award for Best "
# id: (type, naam, Engelse Wikipedia-pagina's van de prijzen)
CATALOGS = {
    "bafta-film": ("movie", "BAFTA Winner", ["BAFTA Award for Best Film"]),
    "bafta-series": ("series", "BAFTA Winner", [TV + "Drama Series", TV + "Scripted Comedy",
                     TV + "Limited Drama", TV + "International Programme"]),
    "cannes": ("movie", "Palme d'Or Winner", ["Palme d'Or"]),
    "venice": ("movie", "Leone d'oro Winner", ["Golden Lion"]),
}

def get(url, params):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers=UA)
    for poging in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except Exception:
            if poging == 3:
                raise
            time.sleep(15 * (poging + 1))

def award_ids(titles):
    data = get("https://en.wikipedia.org/w/api.php", {"action": "query", "format": "json",
               "prop": "pageprops", "redirects": 1, "titles": "|".join(titles)})
    ids = []
    for page in data["query"]["pages"].values():
        qid = page.get("pageprops", {}).get("wikibase_item")
        if qid:
            ids.append(qid)
        else:
            print("::warning::Prijs niet gevonden:", page.get("title"))
    return ids

def winners(ids):
    values = " ".join("wd:" + i for i in ids)
    query = f"""
    SELECT ?imdb ?title (MAX(YEAR(?when)) AS ?award) (MIN(YEAR(?pub)) AS ?release) WHERE {{
      VALUES ?prize {{ {values} }}
      {{ ?work p:P166 ?s . ?s ps:P166 ?prize . OPTIONAL {{ ?s pq:P585 ?when }} }}
      UNION {{ ?person p:P166 ?s . ?s ps:P166 ?prize ; pq:P1686 ?work . OPTIONAL {{ ?s pq:P585 ?when }} }}
      UNION {{ ?prize p:P1346 ?s . ?s ps:P1346 ?work . OPTIONAL {{ ?s pq:P585 ?when }} }}
      ?work wdt:P345 ?imdb . FILTER(STRSTARTS(?imdb, "tt"))
      OPTIONAL {{ ?work wdt:P577|wdt:P580 ?pub }}
      OPTIONAL {{ ?work rdfs:label ?title . FILTER(LANG(?title) = "en") }}
    }} GROUP BY ?imdb ?title"""
    rows = get("https://query.wikidata.org/sparql", {"query": query, "format": "json"})
    out = {}
    for b in rows["results"]["bindings"]:
        v = {k: x["value"] for k, x in b.items()}
        year = int(v.get("award") or v.get("release") or 0)
        out[v["imdb"]] = (year, v.get("title", v["imdb"]))
    return out

def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

def main():
    docs = pathlib.Path("docs")
    extra = pathlib.Path("handmatig.json")
    manual = json.loads(extra.read_text(encoding="utf-8")) if extra.exists() else {}
    for cid, (kind, name, titles) in CATALOGS.items():
        found = winners(award_ids(titles))
        for item in manual.get(cid, []):
            if item.get("remove"):
                found.pop(item["imdb"], None)
            else:
                found[item["imdb"]] = (item["year"], item["title"])
        path = docs / "catalog" / kind / f"{cid}.json"
        old = len(json.loads(path.read_text(encoding="utf-8"))["metas"]) if path.exists() else 0
        if not found or len(found) < old * 0.8:
            print(f"::warning::{cid}: verdacht weinig resultaten, oude lijst blijft staan")
            continue
        ordered = sorted(found.items(), key=lambda x: (-x[1][0], x[1][1]))
        write(path, {"metas": [{
            "id": imdb, "type": kind, "name": title,
            "poster": f"https://images.metahub.space/poster/medium/{imdb}/img",
            "releaseInfo": str(year) if year else "",
        } for imdb, (year, title) in ordered]})
        print(cid, len(ordered), "titels; jaren:", sorted({y for y, _ in found.values()}, reverse=True))
    write(docs / "manifest.json", {
        "id": "community.awardwinners", "version": "1.0.0", "name": "Award Winners",
        "description": "BAFTA-, Cannes- en Venetië-winnaars, nieuwste eerst",
        "resources": ["catalog"], "types": ["movie", "series"], "idPrefixes": ["tt"],
        "catalogs": [{"type": k, "id": c, "name": n} for c, (k, n, _) in CATALOGS.items()],
    })
    # maandelijkse wijziging, zodat GitHub de planning niet uitschakelt
    (docs / "updated.txt").write_text(datetime.date.today().strftime("%Y-%m"))

if __name__ == "__main__":
    main()
