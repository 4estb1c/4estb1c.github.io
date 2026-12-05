"""Build trip pages from `<slug>.json` in the original Chalmond template styles.

Run: python trips/build.py [slug ...] (default: every trip in TRIPS).
Montreal embeds its photos so the HTML is portable. Other trips set
"embedPhotos": false and load photos lazily from images/galleries/.
Each trip's photo credits live in gallery.json or `<slug>.photos.json`.
"""

import base64
import html
import json
import sys
from itertools import groupby
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent
TRIPS = ["montreal", "chalmond", "chalmond2"]
PALETTE = ["#8b5d3b", "#2a5d57", "#9d4edd", "#c0392b", "#0891b2", "#b7791f", "#3d5a80", "#6a4c93"]


def escaped(value):
    return html.escape(str(value), quote=True)


def json_script(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def outline_nav(days, places, has_reservations):
    """Sidebar outline: days nested under the city of that night's hotel.

    A trip whose hotels name no city gets a flat list of days.
    """
    def day_link(day):
        return f'<li><a class="outline-day" href="#{day["id"]}"><span>{escaped(day["label"])}</span><span class="outline-date">{escaped(day["date"])}</span></a></li>'

    def city_of(day):
        return places.get(day.get("hotel"), {}).get("city")

    items = []
    for city, group in groupby(days, key=city_of):
        group = list(group)
        links = "".join(day_link(day) for day in group)
        if city:
            items.append(f'<li><a class="outline-city" href="#{group[0]["id"]}">{escaped(city)}</a><ol>{links}</ol></li>')
        else:
            items.append(links)
    if has_reservations:
        items.append('<li><a class="outline-city outline-extra" href="#reservations">Things to book</a></li>')
    return f'<nav class="outline" aria-label="Trip outline"><ol>{"".join(items)}</ol></nav>'


def booking_table(items):
    rows = []
    for item in items:
        note = f'<small>{escaped(item["note"])}</small>' if item.get("note") else ''
        booked = '<span class="booked" role="img" aria-label="Booked">✓</span>' if item["booked"] else '<span class="unbooked" role="img" aria-label="Not booked">–</span>'
        rows.append(f'<tr><th scope="row"><a href="{escaped(item["url"])}" target="_blank" rel="noopener">{escaped(item["name"])}</a>{note}</th><td>{escaped(item["when"])}</td><td class="mark">{booked}</td><td>{escaped(item.get("cost") or "–")}</td></tr>')
    head = '<thead><tr><th scope="col">What</th><th scope="col">When</th><th scope="col">Booked</th><th scope="col">Cost</th></tr></thead>'
    return f'<div class="reservation-scroll"><table class="reservation-table booking-table">{head}<tbody>{"".join(rows)}</tbody></table></div>'


def build(slug):
    data = json.loads((ROOT / f"{slug}.json").read_text(encoding="utf-8"))
    galleries = json.loads((ROOT / "images/gallery.json").read_text(encoding="utf-8"))
    extra = ROOT / f"{slug}.photos.json"
    if extra.exists():
        galleries.update(json.loads(extra.read_text(encoding="utf-8")))
    embed = data.get("embedPhotos", True)
    hotels = data.get("hotels", []) + ([data["hotel"]] if data.get("hotel") else [])
    places = {p["id"]: p for p in data["places"] + hotels}
    default_hotel = data.get("hotel") or places[data["days"][0]["hotel"]]
    default_city = data.get("mapCity", "Montréal")
    year = data.get("year", "2026")
    image_data = {}
    used = set()

    stop_ids = {i for d in data["days"] for b in d["blocks"] for i in b["stops"]}
    shown = set()

    def photo_strip(place_id, nearby=False):
        used.add(place_id)
        # Each place shows its photos once, at its first stop if it has one.
        if data.get("photosOnce") and (place_id in shown or (nearby and place_id in stop_ids)):
            return ''
        shown.add(place_id)
        photos = galleries.get(place_id, {}).get("photos", [])[:3]
        if not photos:
            return ''
        markup = []
        for index, photo in enumerate(photos):
            key = f"{place_id}-{index}"
            if key not in image_data:
                src = ("data:image/jpeg;base64," + base64.b64encode((ROOT / photo["src"]).read_bytes()).decode()) if embed else "../" + photo["src"]
                image_data[key] = {**photo, "group": place_id, "index": index, "data": src}
            lazy = '' if embed else ' loading="lazy"'
            markup.append(f'<button class="photo" data-photo="{key}" aria-label="Enlarge: {escaped(photo["alt"])}"><img data-image="{key}" alt="{escaped(photo["alt"])}" width="900" height="650"{lazy}></button>')
        return '<div class="block-imgs">' + ''.join(markup) + '</div>'

    def address(place):
        return place.get("mapQuery", place["name"]) + ", " + place.get("city", default_city)

    def maps_link(place):
        query = urlencode({"api": 1, "query": address(place)})
        return "https://www.google.com/maps/search/?" + query

    show_directions = data.get("directions", True)

    def links(place, origin=None, mode="walking"):
        site = f'<a href="{escaped(place["source"])}" target="_blank" rel="noopener">Website</a>' if place.get("source") else ''
        result = site + f'<a href="{escaped(maps_link(place))}" target="_blank" rel="noopener">Map</a>'
        if show_directions and origin and origin["id"] != place["id"] and mode != "none":
            params = {"api": 1, "origin": address(origin), "destination": address(place), "travelmode": mode}
            label = {"driving": "Taxi", "transit": "Transit", "walking": "Walking"}.get(mode, "Walking")
            result = f'<a href="{escaped("https://www.google.com/maps/dir/?" + urlencode(params))}" target="_blank" rel="noopener">{label} directions</a>' + result
        return '<div class="stop-links">' + result + '</div>'

    def alternative(item):
        place = places[item["id"]]
        return f'<article class="opt"><h4 class="opt-name">{escaped(place["name"])}</h4><p class="opt-desc">{escaped(item["text"])}</p>{links(place)}{photo_strip(place["id"], nearby=True)}</article>'

    route_data = {}
    day_html = []
    for day_index, day in enumerate(data["days"]):
        color = day.get("color", PALETTE[day_index % len(PALETTE)])
        hotel = places[day["hotel"]] if day.get("hotel") else default_hotel
        origin = places[day["start"]] if day.get("start") else hotel
        blocks = []
        route = []
        legend = []
        for n, block in enumerate(day["blocks"], 1):
            stops = [places[place_id] for place_id in block["stops"]]
            block_id = f'{day["id"]}-stop-{n}'
            # A block with several places gives each its own name, buttons, and photos.
            place_markup = ''.join((f'<h4 class="photo-subtitle">{escaped(place["name"])}</h4>' + (links(place) if not show_directions else '') if len(stops)>1 else '') + photo_strip(place["id"]) for place in stops)
            # A block with no stop, such as a flight or train, can still name its end points.
            place_markup += ''.join(f'<h4 class="photo-subtitle">{escaped(places[i]["name"])}</h4>' + links(places[i]) for i in block.get("places", []))
            note = f'<p class="block-tip">{escaped(block["note"])}</p>' if block.get("note") else ''
            nearby = ''
            if block.get("nearby"):
                nearby = '<details class="nearby-panel"><summary>Nearby / alternatives</summary>' + ''.join(alternative(item) for item in block["nearby"]) + '</details>'
            directions = links(stops[0], origin, block.get("mode", "walking")) if len(stops) == 1 or (stops and show_directions) else ''
            if block.get("link"):
                directions += f'<div class="stop-links"><a href="{escaped(block["link"]["url"])}" target="_blank" rel="noopener">{escaped(block["link"]["label"])}</a></div>'
            blocks.append(f'<article class="block" id="{block_id}"><p class="block-time">{escaped(block["time"])}</p><h3 class="block-title"><span class="num">{n:02}</span>{escaped(block["title"])}</h3><p class="block-desc">{escaped(block["text"])}</p>{note}{directions}{place_markup}{nearby}</article>')
            for place in stops:
                route.append({"n": n, "id": place["id"], "name": place["name"], "lat": place["lat"], "lng": place["lng"], "anchor": block_id, "mode": block.get("mode", "walking"), "time": block["time"]})
                legend.append(f'<li><span class="lg-n" style="background:{color}">{n}</span><a href="#{block_id}">{escaped(place["name"])}</a></li>')
            if stops:
                origin = stops[-1]
        route_data[day["id"]] = {"stops": route, "color": color, "hotel": hotel}
        tagline = f'<p class="day-tagline">{escaped(day["tagline"])}</p>' if day.get("tagline") else ""
        day_html.append(f'<section class="day" data-pane="{day["id"]}" id="{day["id"]}" aria-label="{escaped(day["label"])}"><header class="compact-day-head"><span class="compact-day-number">{day_index+1:02}</span><div><h2>{escaped(day["label"])}</h2><p>{escaped(day["date"])} · {escaped(day.get("year", year))}</p>{tagline}</div></header><div class="day-map" id="day-map-{day["id"]}" aria-label="{escaped(day["label"])} route map"></div><p class="map-fallback" hidden>Map unavailable. Use the {"directions" if show_directions else "map"} links below.</p><div class="schedule">{"".join(blocks)}</div></section>')

    outline = outline_nav(data["days"], places, bool(data["reservations"]))
    reservation_items = ''.join(f'<li><a href="{escaped(item["url"])}" target="_blank" rel="noopener">{escaped(item["name"])}</a> · {escaped(item["when"])}. {escaped(item["status"])}</li>' for item in data['reservations'] if "booked" not in item)
    booking_list = f'<ul class="booking-list">{reservation_items}</ul>' if reservation_items else ""
    if any("booked" in item for item in data["reservations"]):
        booking_list = booking_table(data["reservations"])
        if data.get("bookingNote"):
            booking_list += f'<p>{escaped(data["bookingNote"])}</p>'
    cocktails = f'<p>{escaped(data["cocktails"])}</p>' if data.get("cocktails") else ""
    reservations = f'<section class="checklist" id="reservations"><h2>Things to book</h2>{booking_list}{cocktails}</section>' if data["reservations"] else ""
    intro = f'<p class="intro">{escaped(data["intro"])}</p>' if data.get("intro") else ""
    page_title = data.get("pageTitle", data["title"] + " · " + data["dates"])
    practical = ''.join(f'<p><strong>{escaped(item["title"])}.</strong> {escaped(item["text"])}</p>' for item in data['practical'])
    credits = ""
    if data.get("photoCredits"):
        rows = {}
        for photo in image_data.values():
            entry = f'<a href="{escaped(photo["source"])}" target="_blank" rel="noopener">{escaped(photo.get("credit") or "Photo source")}</a>'
            rows.setdefault(places[photo["group"]]["name"], []).append(entry)
        items = "".join(f'<li>{escaped(name)}: {", ".join(dict.fromkeys(links))}</li>' for name, links in rows.items())
        credits = f'<details class="photo-credits"><summary>Photo credits and sources</summary><ul>{items}</ul></details>'
    style = (ROOT / 'vendor/leaflet.css').read_text(encoding='utf-8') + '\n' + (ROOT / 'style.css').read_text(encoding='utf-8')
    vendor = (ROOT / 'vendor/leaflet.js').read_text(encoding='utf-8').replace('//# sourceMappingURL=leaflet.js.map', '')
    style = '\n'.join(line for line in style.splitlines() if 'Chalmond' not in line)
    client = (ROOT / 'app.js').read_text(encoding='utf-8')
    license_text = (ROOT / 'vendor/leaflet-license.txt').read_text(encoding='utf-8')
    output = f'''<!DOCTYPE html>
<!-- Leaflet license: {license_text} -->
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="description" content="{escaped(data["title"])} itinerary · {escaped(data["dates"])}."><title>{escaped(page_title)}</title><link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,400;9..144,700;9..144,900&family=JetBrains+Mono:wght@400;500&family=Inter:wght@400;500;600&display=swap" rel="stylesheet"><style>{style}</style></head><body>
<div class="trip-layout"><aside class="trip-rail"><button type="button" id="outline-toggle" aria-expanded="false" aria-controls="outline-panel"><span id="outline-current">Outline</span></button><div class="outline-panel" id="outline-panel">{outline}<button type="button" id="toggle-alternatives" aria-expanded="false">Expand all alternatives</button></div></aside><main class="page"><header class="masthead"><h1>{escaped(data["title"])}</h1><div class="header-meta"><p>{escaped(data["dates"])}</p></div>{intro}</header>{''.join(day_html)}{reservations}<section class="getting-around">{practical}</section>{credits}</main></div>
<dialog class="photo-viewer" id="photo-viewer" aria-label="Enlarged venue photo"><div class="viewer-controls"><button type="button" id="photo-prev">Previous</button><span id="photo-count"></span><button type="button" id="photo-next">Next</button><button type="button" id="photo-close">Close</button></div><img id="viewer-image" alt=""><p class="viewer-caption" id="viewer-caption"></p><p class="viewer-credit" id="viewer-credit"></p></dialog>
<script type="application/json" id="photos-data">{json_script(image_data)}</script><script type="application/json" id="routes-data">{json_script({"days": route_data, "hotel": default_hotel})}</script><script>{vendor}</script><script id="trip-app">{client}</script><noscript>Enable JavaScript to show the embedded photos and use maps. The complete itinerary text is in this file.</noscript></body></html>'''
    if slug == 'montreal':
        (ROOT / 'index.html').write_text(output, encoding='utf-8')
    (ROOT / slug).mkdir(exist_ok=True)
    (ROOT / slug / 'index.html').write_text(output, encoding='utf-8')
    print(f'Built {slug}/index.html: {len(image_data)} photos, {len(output.encode()) / 1024 / 1024:.1f} MB, {len(day_html)} days.')


if __name__ == '__main__':
    for name in sys.argv[1:] or TRIPS:
        build(name)
