"""Step 3a: places in the script become coordinates, an outline and a map frame (settled Nov 26, decision 9).

The data is built once by scripts/build_video_places.py from Natural Earth (countries in Germany's point
of view, provinces, seas) and GeoNames (towns over 15,000 people), into paths.PRIVATE/video_assets/geo/.

The look-up tries, in order:
  1. the name as the kind the writer gave (point = town, province, country, sea);
  2. the name as any kind ("Crimea" sent as a point is found as a province);
  3. the longest part of the name that is a known place ("Novi Sad railway station" pins Novi Sad; the
     label still says the full name), only within about 1,500 km of the event;
  4. the event's own coordinates, only when the event's location name contains the place;
otherwise nothing, and the beat becomes a headline card.

    g = Gazetteer()
    find("Novi Sad railway station", "point", event, g)
      -> {"name": "Novi Sad railway station", "lat": 45.25, "lng": 19.84, "kind": "point", "how": "part: Novi Sad", ...}
"""
from __future__ import annotations

import functools
import json
import math
import re
import unicodedata
from pathlib import Path

from .. import paths

GEO = paths.PRIVATE / "video_assets" / "geo"
KINDS = ("point", "province", "country", "sea")
PART_MAX_KM = 1500
POINT_HALF_KM = 150            # a point is framed with about 300 km across
LAKE_MIN_FRACTION = 120        # a lake narrower than 1/120 of the map's width (under ~3 dots) is left out
ALIAS_MARGIN = 5               # a town found by another of its names must be 5x bigger than one called that
NEAR_KM = 300                  # a country's parts this close to the rest are framed with it (Corsica, Zealand)
# Words that are never a place on their own (so "Space Center" never pins a town called Center).
NOT_ALONE = set("""center centre station railway square main space port airport base river bridge city north south
east west new old saint st lake mount island islands sea gulf strait bay coast region province state district
county oblast valley national park palace hall house court market street road avenue tower plant factory
power nuclear military camp prison hospital school university church cathedral mosque temple monastery
lavra embassy""".split())


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    s = re.sub(r"[’'`\-–—./,()]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"^the ", "", s)


def km(lat1, lng1, lat2, lng2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(a)))


class Gazetteer:
    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder or GEO)
        data = json.loads((self.folder / "places.json").read_text(encoding="utf-8"))
        self.version = data.get("version")
        self.index: dict[str, dict[str, list[dict]]] = {k: {} for k in KINDS}
        for kind, rows in (("country", data["countries"]), ("province", data["provinces"]), ("sea", data["seas"])):
            for r in rows:
                e = dict(r, kind=kind, pop=r.get("area") or 0)
                for n in {norm(x) for x in [r["name"]] + r.get("names", [])}:
                    if n:
                        self.index[kind].setdefault(n, []).append(e)
        for name, ascii_, alts, lat, lng, iso2, pop, fcode in data["towns"]:
            e = dict(id=f"t:{name}:{iso2}", name=name, iso2=iso2, lat=lat, lng=lng, pop=pop, kind="point", fcode=fcode,
                     own=(norm(name), norm(ascii_)))
            for n in {norm(x) for x in [name, ascii_] + alts}:
                if n:
                    self.index["point"].setdefault(n, []).append(e)
        self.countries = list({e["id"]: e for hits in self.index["country"].values() for e in hits}.values())
        self.towns = [e for e in {id(e): e for hits in self.index["point"].values() for e in hits}.values()]
        self._shapes = None
        self._lakes = None

    def shape(self, sid: str) -> dict | None:
        if not sid or sid.startswith("t:"):
            return None
        if self._shapes is None:
            self._shapes = json.loads((self.folder / "shapes.json").read_text(encoding="utf-8"))
        return self._shapes.get(sid)

    def lakes(self, box: list[float]) -> list[list[list[float]]]:
        """The rings of every lake inside the map's box, big enough to see (lakes.json, Natural Earth). Drawn
        with the even-odd rule, so an island's ring cuts it back out of its lake."""
        if self._lakes is None:
            f = self.folder / "lakes.json"
            self._lakes = json.loads(f.read_text(encoding="utf-8"))["lakes"] if f.exists() else []
        w, s_, e, n = box
        tiny = (e - w) / LAKE_MIN_FRACTION
        out = []
        for lk in self._lakes:
            b = lk["bbox"]
            if b[2] < w or b[0] > e or b[3] < s_ or b[1] > n or max(b[2] - b[0], b[3] - b[1]) < tiny:
                continue
            out += [r for r in lk["rings"] if len(r) >= 4]
        return out

    def iso2_of(self, country: str) -> str | None:
        hits = self.index["country"].get(norm(country))
        return hits[0].get("iso2") if hits else None

    def lookup(self, name: str, kinds, iso2: str | None) -> dict | None:
        """The place a name means: one in the event's country first, then the kinds in the order given, then the
        biggest. A town found only by one of its other names (GeoNames lists "Venice" for Dayton, Ohio) loses to
        a town called that by its own name, unless it is ALIAS_MARGIN times bigger (Odessa: Odesa, Ukraine, still
        beats Odessa, Texas)."""
        n = norm(name)
        hits = [e for k in kinds for e in self.index[k].get(n, [])]
        if not hits:
            return None
        order = {k: i for i, k in enumerate(kinds)}
        key = lambda e: (e.get("iso2") != iso2 if iso2 else 0, order[e["kind"]], -(e.get("pop") or 0))  # noqa: E731
        best = min(hits, key=key)
        if best["kind"] == "point" and n not in best.get("own", (n,)):
            named = [e for e in hits if key(e)[:2] == key(best)[:2] and n in e.get("own", ())]
            if named and (best.get("pop") or 0) < ALIAS_MARGIN * (min(named, key=key).get("pop") or 0):
                return min(named, key=key)
        return best


@functools.lru_cache(maxsize=1)
def default() -> Gazetteer:
    return Gazetteer()


def _event_point(ev: dict) -> tuple[float, float] | None:
    try:
        return float(ev["lat"]), float(ev["lng"])
    except (KeyError, TypeError, ValueError):
        return None


def _parts(name: str) -> list[str]:
    words = norm(name).split()
    out = []
    for size in range(len(words) - 1, 0, -1):
        for i in range(len(words) - size + 1):
            part = words[i:i + size]
            if size == 1 and (part[0] in NOT_ALONE or len(part[0]) < 4):
                continue
            if all(w in NOT_ALONE for w in part):
                continue
            out.append(" ".join(part))
    return out


def find(name: str, kind: str, event: dict, g: Gazetteer | None = None) -> dict | None:
    """One place of a map beat, found as the design says, or None."""
    g = g or default()
    iso2 = g.iso2_of(str(event.get("country") or ""))
    kinds = [kind] if kind in KINDS else []
    base = dict(name=name, given_kind=kind)
    hit = g.lookup(name, kinds, iso2) if kinds else None
    how = "as given"
    if hit is None:
        hit = g.lookup(name, kinds + [k for k in ("province", "country", "sea", "point") if k not in kinds], iso2)
        how = "as another kind"
    if hit is None:
        ep = _event_point(event)
        for part in _parts(name):
            h = g.lookup(part, ["point", "province", "country", "sea"], iso2)
            if h and (ep is None or km(ep[0], ep[1], h["lat"], h["lng"]) <= PART_MAX_KM):
                hit, how = h, f"part: {h['name']}"
                break
    if hit is None:
        ep = _event_point(event)
        if ep and norm(name) and norm(name) in norm(str(event.get("location_name") or "")):
            return dict(base, kind="sea" if kind == "sea" else "point", lat=ep[0], lng=ep[1], shape=None,
                        bbox=None, how="the event's coordinates", found=str(event.get("location_name")))
        return None
    found_kind = hit["kind"]
    return dict(base, kind=found_kind, lat=hit["lat"], lng=hit["lng"], shape=hit.get("id") if found_kind != "point" else None,
                bbox=hit.get("bbox"), how=how, found=hit["name"], iso2=hit.get("iso2"))


# ---- framing -----------------------------------------------------------------------------------------

def _pad(b, frac, min_km=0):
    w, s, e, n = b
    lat = (s + n) / 2
    half_w = max((e - w) / 2 * (1 + frac), min_km / 2 / (111 * max(0.2, math.cos(math.radians(lat)))))
    half_h = max((n - s) / 2 * (1 + frac), min_km / 2 / 111)
    cx, cy = (w + e) / 2, lat
    return [round(cx - half_w, 4), round(max(-85, cy - half_h), 4), round(cx + half_w, 4), round(min(85, cy + half_h), 4)]


def _ring_box(ring) -> list[float]:
    xs, ys = [x for x, _ in ring], [y for _, y in ring]
    return [min(xs), min(ys), max(xs), max(ys)]


def _ring_area(ring) -> float:
    """Roughly, in square degrees of latitude (shoelace, longitude shrunk by the cosine of the latitude)."""
    c = math.cos(math.radians(sum(y for _, y in ring) / len(ring)))
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:]))) * c / 2


def _gap_km(a, b) -> float:
    """The distance between two boxes [w, s, e, n] (0 when they touch), in km."""
    lat = math.radians((a[1] + a[3] + b[1] + b[3]) / 4)
    dx = max(0, b[0] - a[2], a[0] - b[2]) * 111 * max(0.2, math.cos(lat))
    dy = max(0, b[1] - a[3], a[1] - b[3]) * 111
    return math.hypot(dx, dy)


def _main_bbox(shape: dict | None, b):
    """The box of a place's main part: its biggest polygon, any part at least a quarter its size (Malaysia's
    two halves), and every other part within NEAR_KM of what is kept. France is its mainland and Corsica, not
    French Guiana or Réunion; Spain is the mainland and the Balearics, not the Canaries; Norway leaves out
    Svalbard, the United States Alaska and Hawaii, and Russia and Fiji the bits across the date line. An
    archipelago (Indonesia, Japan) stays whole, its islands each close to the next; specks under 1/200 of the
    main part (New Zealand's sub-Antarctic islands) never stretch a frame, and a frame that would wrap more
    than half the globe is the main part alone."""
    if not b or not shape or not shape.get("coordinates"):
        return b
    polys = shape["coordinates"]
    if len(polys) == 1:     # the record's box can span parts the drawn outline no longer has (Wake Island's)
        return b if b[2] - b[0] <= 180 else _ring_box(polys[0][0])
    areas = [_ring_area(poly[0]) for poly in polys]
    main = max(range(len(polys)), key=lambda i: areas[i])
    keep = _ring_box(polys[main][0])
    big = [_ring_box(polys[i][0]) for i in range(len(polys)) if i != main and areas[i] >= areas[main] / 4]
    rest = [_ring_box(polys[i][0]) for i in range(len(polys))
            if i != main and areas[main] / 200 <= areas[i] < areas[main] / 4]
    for x in big:
        keep = [min(keep[0], x[0]), min(keep[1], x[1]), max(keep[2], x[2]), max(keep[3], x[3])]
    grew = True
    while grew:
        grew = False
        for x in [x for x in rest if _gap_km(keep, x) <= NEAR_KM]:
            keep = [min(keep[0], x[0]), min(keep[1], x[1]), max(keep[2], x[2]), max(keep[3], x[3])]
            rest.remove(x)
            grew = True
    return keep if keep[2] - keep[0] <= 180 else _ring_box(polys[main][0])


def point_box(lat, lng, half_km=POINT_HALF_KM):
    dlat = half_km / 111
    dlng = half_km / (111 * max(0.2, math.cos(math.radians(lat))))
    return [round(lng - dlng, 4), round(lat - dlat, 4), round(lng + dlng, 4), round(lat + dlat, 4)]


def frame(found: list[dict], g: Gazetteer | None = None) -> list[float]:
    """The map's box [west, south, east, north] for one, two or many found places."""
    g = g or default()
    if len(found) == 1:
        p = found[0]
        if p["kind"] in ("province", "country", "sea") and p.get("bbox"):
            b = _main_bbox(g.shape(p.get("shape")), p["bbox"])
            # and the place's own label point, where its pin and name go (an island group's may sit between parts)
            wide = [min(b[0], p["lng"]), min(b[1], p["lat"]), max(b[2], p["lng"]), max(b[3], p["lat"])]
            b = wide if wide[2] - wide[0] <= 180 else b
            return _pad(b, {"province": 0.25, "country": 0.15, "sea": 0.3}[p["kind"]], min_km=150)
        return point_box(p["lat"], p["lng"], 250 if p["kind"] == "sea" else POINT_HALF_KM)
    xs = [p["lng"] for p in found]
    ys = [p["lat"] for p in found]
    return _pad([min(xs), min(ys), max(xs), max(ys)], 0.35, min_km=200)


# ---- context: what else the map shows, so a pin is never alone on blank land -------------------------

CONTEXT_TOWNS = 4
TOWN_MIN_POP = 100_000


def _grow(b, frac):
    dx, dy = (b[2] - b[0]) * frac, (b[3] - b[1]) * frac
    return [b[0] - dx, b[1] - dy, b[2] + dx, b[3] + dy]


def _overlaps(a, b) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


# The renderer's map layout, in sketch units (render/src/style.js L, map.js projectionFor, cards.js drawHook,
# mapshots.js drawMap). The frame is fitted into x 24-276, y (top + 18)-356, and the map fills the whole
# 324 x 576 canvas under the title: the title's height puts `top` between 120 (a map shot with a one-line title)
# and 201 (the hook with a three-line one). Keep these in step with the JS.
CANVAS_W, CANVAS_H = 324, 576
FIT_LEFT, FIT_RIGHT, FIT_BOTTOM = 24, 276, 356
TOP_MIN, TOP_MAX = 120, 201


def _merc_y(lat: float) -> float:
    return math.log(math.tan(math.pi / 4 + math.radians(max(-85.0, min(85.0, lat))) / 2))


def _lat_of(y: float) -> float:
    return max(-85.0, min(85.0, math.degrees(2 * math.atan(math.exp(y)) - math.pi / 2)))


def seen(box: list[float]) -> list[float]:
    """The part of the world the video shows around a frame [west, south, east, north]. The renderer fits the
    frame into the middle of the 9:16 screen (clear of the title, the captions and TikTok's buttons) and fills
    the rest of the screen with map, so the map runs on past the frame on every side, most of all below it,
    under the captions. Generous: the frame as small as the fit can make it, wherever the title puts it.

        seen([-19.85, 26.43, 6.02, 45.0])  (Spain with the Canaries)  ->  about [-32.2, -16.2, 22.4, 51.6]"""
    w, s, e, n = box
    fw = max(1e-9, math.radians(e - w))
    fh = max(1e-9, _merc_y(n) - _merc_y(s))
    k = min((FIT_RIGHT - FIT_LEFT) / fw, (FIT_BOTTOM - TOP_MAX - 18) / fh)    # sketch units per Mercator unit
    cx, cy = math.radians((w + e) / 2), (_merc_y(s) + _merc_y(n)) / 2
    mid_x = (FIT_LEFT + FIT_RIGHT) / 2
    above = (TOP_MIN + 18 + FIT_BOTTOM) / 2 - TOP_MIN        # from the fit's middle up to the map's top edge
    below = CANVAS_H - (TOP_MIN + 18 + FIT_BOTTOM) / 2       # from the fit's middle down to the screen's bottom
    return [round(math.degrees(cx - mid_x / k), 4), round(_lat_of(cy - below / k), 4),
            round(math.degrees(cx + (CANVAS_W - mid_x) / k), 4), round(_lat_of(cy + above / k), 4)]


def _runs(ring, b) -> list[list[list[float]]]:
    """The parts of a ring that can show in box b, as runs of points. A segment is kept whenever its own box
    touches b, so a line runs on past the edge (the renderer cuts it at the screen's edge) instead of stopping
    at its last point inside, and a long straight border with both ends outside b is still drawn. Segments past
    85 degrees north or south (Antarctica's edge along the pole) are left out: Mercator puts the pole at infinity."""
    runs, run = [], []
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if max(abs(y1), abs(y2)) <= 85 and _overlaps([min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)], b):
            if not run:
                run = [[x1, y1]]
            run.append([x2, y2])
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    return runs


def country_of(g: Gazetteer, lng: float, lat: float, iso2: str | None = None) -> dict | None:
    """The country a point lies in: the one its ISO code names (the place's own record: GeoNames knows Narva is
    in Estonia, where the simplified outlines put it across the river in Russia), else the one whose outline
    holds the point, else None. Of two countries with one code (France and Clipperton Island), the one holding
    the point, else the bigger.

        country_of(g, 28.19, 59.38, "EE")    -> Estonia (Narva)
        country_of(g, -3.70, 40.42)          -> Spain"""
    def holds(c):
        b = c.get("bbox")
        sh = g.shape(c["id"]) if b and in_box(b, lng, lat) else None
        return bool(sh) and contains(sh, lng, lat)
    named = [c for c in g.countries if iso2 and iso2 != "-99" and c.get("iso2") == iso2]
    if named:
        return next((c for c in named if holds(c)), None) or max(named, key=lambda c: c.get("area") or 0)
    return next((c for c in g.countries if holds(c)), None)


def homes(found: list[dict], g: Gazetteer | None = None, *, iso2: str | None = None, drawn: str | None = None) -> list[str]:
    """The countries a beat's places are in, as shape ids, in order and once each: the only borders the map
    draws (Jan, Nov 30: "Spain only"). A country found as itself is its own; a town or province is in the
    country its record names, else the one that holds it (country_of); a sea has none. iso2 (the event's
    country) is the last resort for a place that lands in no country. `drawn`: the shape the beat already
    outlines (map_locate), left out, since the beat draws that outline itself as the place is said."""
    g = g or default()
    out = []
    for p in found:
        if p.get("kind") == "sea":
            continue
        if p.get("kind") == "country" and p.get("shape"):
            cid = p["shape"]
        else:
            c = country_of(g, p["lng"], p["lat"], p.get("iso2")) or (iso2 and country_of(g, p["lng"], p["lat"], iso2))
            cid = c and c["id"]
        if cid and cid != drawn and cid not in out:
            out.append(cid)
    return out


def context(box: list[float], g: Gazetteer | None = None, *, skip: list[tuple[float, float]] = (),
            home: list[str] = ()) -> dict:
    """The borders of the story's own countries (`home`, shape ids; see homes()) everywhere the video's map
    shows them, as dotted-line runs (see seen()); the names of countries whose label point is in the frame;
    and up to 4 big towns in it (over 100,000 people, spread out, not on top of a place the beat names).
    No other country gets a border (Jan, Nov 30), and an island narrower than 1/120 of the map's width (under
    ~3 dots; the lakes' rule) is left out, so Canada's Arctic seen from afar is not a scribble of dots."""
    g = g or default()
    view = seen(box)
    tiny = (box[2] - box[0]) / LAKE_MIN_FRACTION
    home_borders = []
    for cid in home:
        for poly in (g.shape(cid) or {}).get("coordinates", []):
            xs, ys = [x for x, _ in poly[0]], [y for _, y in poly[0]]
            if max(max(xs) - min(xs), max(ys) - min(ys)) >= tiny:
                home_borders += _runs(poly[0], view)
    names = [dict(name=c["name"], lat=c["lat"], lng=c["lng"]) for c in g.countries
             if in_box(_grow(box, -0.08), c["lng"], c["lat"])]
    inner = _grow(box, -0.06)
    cands = sorted((t for t in g.towns if t.get("pop", 0) >= TOWN_MIN_POP and in_box(inner, t["lng"], t["lat"])),
                   key=lambda t: -t["pop"])
    bw, bh = box[2] - box[0], box[3] - box[1]
    gap = max(bw, bh) * 0.18
    towns: list[dict] = []
    for t in cands:
        # not on top of a named place, and not on the row its label runs along
        if any((abs(t["lng"] - x) < gap / 2 and abs(t["lat"] - y) < gap / 2)
               or (abs(t["lng"] - x) < 0.3 * bw and abs(t["lat"] - y) < 0.1 * bh) for x, y in skip):
            continue
        if any(abs(t["lng"] - o["lng"]) < gap and abs(t["lat"] - o["lat"]) < gap * 0.6 for o in towns):
            continue
        towns.append(dict(name=t["name"], lat=t["lat"], lng=t["lng"], pop=t["pop"]))
        if len(towns) == CONTEXT_TOWNS:
            break
    return dict(home_borders=home_borders, countries=names, towns=towns)


# ---- checks (eval 8) -----------------------------------------------------------------------------------

def _in_ring(x, y, ring) -> bool:
    inside = False
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def contains(shape: dict, lng: float, lat: float) -> bool:
    for poly in shape["coordinates"]:
        if _in_ring(lng, lat, poly[0]) and not any(_in_ring(lng, lat, h) for h in poly[1:]):
            return True
    return False


def in_box(b, lng, lat) -> bool:
    return b[0] <= lng <= b[2] and b[1] <= lat <= b[3]
