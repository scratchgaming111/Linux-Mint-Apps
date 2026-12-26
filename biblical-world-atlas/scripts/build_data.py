#!/usr/bin/env python3
"""
ETL pipeline for Biblical World Atlas.
Processes OpenBible.info Bible-Geocoding-Data (CC BY 4.0) and
aourednik/historical-basemaps GeoJSON into compact, fast-loading
datasets inside ./data/.
"""

import json
import math
import pathlib
import re
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW_OB = ROOT / "raw_data" / "openbible"
RAW_ERAS = ROOT / "raw_data" / "eras"
OUT = ROOT / "data"
OUT_ERAS = OUT / "eras"

OT_BOOKS = {
    "Gen", "Exod", "Lev", "Num", "Deut", "Josh", "Judg", "Ruth",
    "1Sam", "2Sam", "1Kgs", "2Kgs", "1Chr", "2Chr", "Ezra", "Neh", "Esth",
    "Job", "Ps", "Prov", "Eccl", "Song", "Isa", "Jer", "Lam", "Ezek", "Dan",
    "Hos", "Joel", "Amos", "Obad", "Jonah", "Mic", "Nah", "Hab", "Zeph", "Hag", "Zech", "Mal",
}
NT_BOOKS = {
    "Matt", "Mark", "Luke", "John", "Acts", "Rom", "1Cor", "2Cor", "Gal",
    "Eph", "Phil", "Col", "1Thess", "2Thess", "1Tim", "2Tim", "Titus", "Phlm",
    "Heb", "Jas", "1Pet", "2Pet", "1John", "2John", "3John", "Jude", "Rev",
}

CAT_MAP = {
    "settlement": "settlement",
    "district in settlement": "settlement",
    "structure": "structure",
    "altar": "structure",
    "gate": "structure",
    "fortification": "structure",
    "hall": "structure",
    "room": "structure",
    "stone heap": "structure",
    "mine": "structure",
    "region": "region",
    "natural area": "region",
    "island": "region",
    "mountain": "mountain",
    "mountain range": "mountain",
    "mountain ridge": "mountain",
    "mountain pass": "mountain",
    "hill": "mountain",
    "cliff": "mountain",
    "rock": "mountain",
    "promontory": "mountain",
    "body of water": "water",
    "river": "water",
    "canal": "water",
    "pool": "water",
    "spring": "water",
    "well": "water",
    "ford": "water",
    "wadi": "water",
    "valley": "natural",
    "field": "natural",
    "forest": "natural",
    "garden": "natural",
    "tree": "natural",
    "people group": "people",
    "road": "road",
    "campsite": "campsite",
    "special": "other",
}

CAT_PRIORITY = [
    "structure", "settlement", "mountain", "water",
    "region", "people", "road", "campsite", "natural", "other",
]

TAG_RE = re.compile(r"<[^>]+>")


def strip_tags(s):
    if not s:
        return ""
    return re.sub(r"\s+", " ", TAG_RE.sub("", str(s))).strip()


def parse_lonlat(s):
    if not s or not isinstance(s, str):
        return None
    parts = s.split(",")
    if len(parts) != 2:
        return None
    try:
        lon, lat = float(parts[0]), float(parts[1])
        if -180 <= lon <= 180 and -90 <= lat <= 90:
            return round(lat, 5), round(lon, 5)
    except ValueError:
        return None
    return None


def pick_category(types):
    cats = {CAT_MAP.get(t, "other") for t in (types or [])}
    for c in CAT_PRIORITY:
        if c in cats:
            return c
    return "other"


def simplify_coords(coords, max_pts=60, precision=4):
    """Downsample coordinate list while preserving endpoints."""
    if not coords or not isinstance(coords, list):
        return coords
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], precision), round(coords[1], precision)]
    if len(coords) > 0 and isinstance(coords[0][0], (int, float)):
        n = len(coords)
        if n <= max_pts:
            return [[round(c[0], precision), round(c[1], precision)] for c in coords]
        step = (n - 1) / (max_pts - 1)
        out = [[round(coords[int(round(i * step))][0], precision),
                round(coords[int(round(i * step))][1], precision)]
               for i in range(max_pts)]
        # Keep closed rings closed
        if coords[0] == coords[-1]:
            out[-1] = out[0]
        return out
    return [simplify_coords(c, max_pts=max_pts, precision=precision) for c in coords]


def filter_and_simplify_polygon_bbox(coords, precision=2, max_pts=90):
    return simplify_coords(coords, max_pts=max_pts, precision=precision)


def build_places_and_geometries():
    print("Loading OpenBible JSONL datasets...")
    ancient = [json.loads(l) for l in (RAW_OB / "data" / "ancient.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    modern_list = [json.loads(l) for l in (RAW_OB / "data" / "modern.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    image_list = [json.loads(l) for l in (RAW_OB / "data" / "image.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    source_list = [json.loads(l) for l in (RAW_OB / "data" / "source.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    modern_by_id = {m["id"]: m for m in modern_list}
    image_by_id = {im["id"]: im for im in image_list}

    places = []
    geom_features = []
    geom_ids = set()

    for a in ancient:
        aid = a["id"]
        name = a.get("friendly_id", aid)
        types = a.get("types", []) or []
        cat = pick_category(types)

        # Best identifications & coordinates
        idents = a.get("identifications") or []
        candidates = []
        for ident in idents:
            score_obj = ident.get("score") or {}
            score = score_obj.get("time_total")
            if score is None:
                score = score_obj.get("vote_average") or 0
            res_list = ident.get("resolutions") or []
            if not res_list:
                continue
            res = res_list[0]
            ll = parse_lonlat(res.get("lonlat"))
            if not ll:
                continue
            lat, lng = ll
            mod_id = ident.get("id")
            mod = modern_by_id.get(mod_id) if ident.get("id_source") == "modern" else None
            mname = (mod.get("friendly_id") if mod else None) or strip_tags(ident.get("description", ""))
            thumb = None
            media = ident.get("media") or (mod.get("media") if mod else None) or {}
            t = media.get("thumbnail")
            if t and isinstance(t, dict):
                im = image_by_id.get(t.get("image_id", ""))
                thumb_url = None
                if im:
                    # Prefer smaller Wikimedia thumb URL if available
                    thumb_url = (
                        im.get("thumbnail_url_400")
                        or im.get("thumbnail_url_256")
                        or im.get("thumbnail_url_800")
                        or im.get("file_url")
                    )
                thumb = {
                    "url": thumb_url,
                    "credit": t.get("credit") or (im.get("credit") if im else ""),
                    "creditUrl": t.get("credit_url") or (im.get("credit_url") if im else ""),
                    "desc": strip_tags(t.get("description", "")),
                    "license": (im.get("license") if im else "") or "CC",
                }
            candidates.append({
                "lat": lat,
                "lng": lng,
                "score": int(round(score)),
                "modernName": mname,
                "modernId": mod_id or "",
                "modernClass": ident.get("class") or res.get("class") or "",
                "landOrWater": res.get("land_or_water") or "",
                "thumb": thumb,
            })

        candidates.sort(key=lambda c: c["score"], reverse=True)
        best = candidates[0] if candidates else None

        # Extract verses & books
        raw_verses = a.get("verses") or []
        books = []
        seen_books = set()
        readable_verses = []
        for v in raw_verses:
            osis = v.get("osis", "")
            book = osis.split(".")[0] if "." in osis else ""
            if book and book not in seen_books:
                seen_books.add(book)
                books.append(book)
            if len(readable_verses) < 28 and v.get("readable"):
                readable_verses.append({
                    "ref": v["readable"],
                    "osis": osis,
                })

        ot = any(b in OT_BOOKS for b in books)
        nt = any(b in NT_BOOKS for b in books)

        # Extract variant names
        names_map = a.get("translation_name_counts") or {}
        alt_names = [n for n in sorted(names_map.keys(), key=lambda k: -names_map[k]) if n != name][:6]

        # Clean comment
        comment = strip_tags(a.get("comment", ""))
        if len(comment) > 500:
            comment = comment[:497] + "..."

        # Linked geometry (polygons / linestrings for rivers, seas, regions, etc.)
        gj_file = a.get("geojson_file")
        has_geom = False
        if gj_file:
            gp = RAW_OB / "geometry" / gj_file
            if gp.exists():
                try:
                    gj = json.loads(gp.read_text(encoding="utf-8"))
                    feats = gj.get("features") or []
                    picked = []
                    for f in feats:
                        geom = f.get("geometry") or {}
                        gtype = geom.get("type")
                        if gtype in ("LineString", "MultiLineString", "Polygon", "MultiPolygon"):
                            sc = simplify_coords(geom.get("coordinates"), max_pts=65, precision=4)
                            picked.append({
                                "type": "Feature",
                                "properties": {
                                    "id": aid,
                                    "name": name,
                                    "cat": cat,
                                    "types": types[:2],
                                    "conf": best["score"] if best else 0,
                                },
                                "geometry": {"type": gtype, "coordinates": sc},
                            })
                    # Keep up to 3 largest/primary shapes per place to stay nimble
                    if picked:
                        # Prefer simplified polygons/lines if multiple exist
                        geom_features.extend(picked[:3])
                        geom_ids.add(aid)
                        has_geom = True
                except Exception:
                    pass

        rec = {
            "id": aid,
            "name": name,
            "slug": a.get("url_slug", ""),
            "types": types,
            "cat": cat,
            "lat": best["lat"] if best else None,
            "lng": best["lng"] if best else None,
            "conf": best["score"] if best else 0,
            "modernName": best["modernName"] if best else "",
            "modernClass": best["modernClass"] if best else "",
            "landOrWater": best["landOrWater"] if best else "",
            "books": books,
            "ot": ot,
            "nt": nt,
            "vCount": len(raw_verses),
            "verses": readable_verses,
            "altNames": alt_names,
            "comment": comment,
            "hasGeom": has_geom,
        }
        if best and best.get("thumb") and best["thumb"].get("url"):
            rec["img"] = best["thumb"]
        if len(candidates) > 1:
            rec["alts"] = [
                {"lat": c["lat"], "lng": c["lng"], "score": c["score"], "modernName": c["modernName"]}
                for c in candidates[1:4]
            ]
        # Linked Wikidata / Pleiades / Wikipedia references
        ld = a.get("linked_data") or {}
        if ld:
            rec["links"] = {k: v for k, v in ld.items() if isinstance(v, (str, list)) and k in ("wikidata", "wikipedia", "pleiades", "tipnr")}

        places.append(rec)

    # Sort by verse count descending so major places appear first in searches/globe labels
    places.sort(key=lambda p: (-p["vCount"], p["name"]))

    # Save places.json
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "places.json").write_text(json.dumps(places, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    # Save geometries.geojson
    gj_out = {"type": "FeatureCollection", "features": geom_features}
    (OUT / "geometries.geojson").write_text(json.dumps(gj_out, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    # Save sources.json
    sources_clean = [
        {
            "id": s["id"],
            "name": s.get("display_name", s.get("friendly_id", "")),
            "year": s.get("year"),
            "type": s.get("type", ""),
            "contributors": s.get("contributors", [])[:3],
        }
        for s in source_list
        if s.get("display_name")
    ]
    (OUT / "sources.json").write_text(json.dumps({
        "attribution": "Bible Geocoding Data by OpenBible.info (CC BY 4.0); Historical Basemaps by André Ourednik (GPL-3.0); World Atlas by Natural Earth.",
        "count": len(sources_clean),
        "sources": sources_clean,
    }, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")

    located = sum(1 for p in places if p["lat"] is not None)
    print(f"Places written: {len(places)} total ({located} geocoded), {len(geom_features)} geometry features for {len(geom_ids)} places")
    print(f"places.json size: {(OUT / 'places.json').stat().st_size / 1024:.1f} KB")
    print(f"geometries.geojson size: {(OUT / 'geometries.geojson').stat().st_size / 1024:.1f} KB")


def build_eras():
    print("Processing historical empire basemaps...")
    OUT_ERAS.mkdir(parents=True, exist_ok=True)
    era_files = sorted(RAW_ERAS.glob("world_*.geojson"))
    for ef in era_files:
        gj = json.loads(ef.read_text(encoding="utf-8"))
        out_feats = []
        for f in gj.get("features") or []:
            props = f.get("properties") or {}
            name = props.get("NAME") or props.get("SUBJECTO") or props.get("PARTOF")
            geom = f.get("geometry")
            if not geom or not geom.get("coordinates"):
                continue
            # Keep all named empires/polities, simplify coordinates
            if not name:
                continue
            sc = filter_and_simplify_polygon_bbox(geom["coordinates"], precision=2, max_pts=75)
            out_feats.append({
                "type": "Feature",
                "properties": {
                    "name": name,
                    "subject": props.get("SUBJECTO") or name,
                    "partof": props.get("PARTOF") or "",
                },
                "geometry": {"type": geom["type"], "coordinates": sc},
            })
        dest = OUT_ERAS / ef.name
        dest.write_text(json.dumps({"type": "FeatureCollection", "features": out_feats}, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        print(f"  {ef.name}: {len(out_feats)} polities, {dest.stat().st_size / 1024:.1f} KB")


def copy_world_atlas():
    for fn in ("countries-110m.json", "land-50m.json"):
        src = ROOT / "raw_data" / fn
        if src.exists():
            shutil.copy2(src, OUT / fn)
            print(f"Copied {fn} ({(OUT / fn).stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    build_places_and_geometries()
    build_eras()
    copy_world_atlas()
    print("ETL complete!")
