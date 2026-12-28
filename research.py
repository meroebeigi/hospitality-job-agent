"""Public venue research, search-board evidence and optional real commute lookup."""
from datetime import datetime, timezone
import json
import math
import os
import re
from urllib.parse import urlencode, urlsplit

from discovery import EMAIL, email_priority, get_page, request_json, web_url
from denmark_sources import role_terms, scope_matches, source_name, locality_aliases

PAGE_LINK = re.compile(r"contact|kontakt|career|karriere|job|vacanc|ledige|ansøg|about|om-os|menu|event|selskab|catering|restaurant|warehouse|lager|logistik|logistics|fulfil|distribution|vikar|recruit", re.I)


def now():
    return datetime.now(timezone.utc).isoformat()


def search_web(query, key, pages=1, lang="da"):
    """Brave Search discovers URLs; snippets alone are never evidence of hiring."""
    results = []
    for offset in range(pages):
        url = "https://api.search.brave.com/res/v1/web/search?" + urlencode(
            {"q": query, "count": 20, "offset": offset, "country": "DK", "search_lang": lang}
        )
        payload = request_json(url, service="Web search",
                               headers={"X-Subscription-Token": key, "Accept": "application/json"})
        rows = payload.get("web", {}).get("results", [])
        results.extend({"url": row["url"], "title": row.get("title", "")}
                       for row in rows if web_url(row.get("url")))
        if not rows or not payload.get("query", {}).get("more_results_available", len(rows) == 20):
            break
    return results


def route_minutes(center, venue, mode, key, departure=None):
    """A real route, not a straight-line speed estimate. Unknown stays unknown."""
    def waypoint(point):
        return {"location": {"latLng": {"latitude": point["lat"], "longitude": point["lon"]}}}
    payload = {"origin": waypoint(center), "destination": waypoint(venue), "travelMode": mode}
    if departure and mode == "TRANSIT":
        payload["departureTime"] = departure
    data = request_json(
        "https://routes.googleapis.com/directions/v2:computeRoutes", service="Route lookup",
        headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": "routes.duration", "Content-Type": "application/json"},
        data=json.dumps(payload).encode(),
    )
    routes = data.get("routes", [])
    if not routes:
        return None
    durations = [float(r["duration"][:-1]) / 60 for r in routes
                 if re.fullmatch(r"\d+(?:\.\d+)?s", r.get("duration", ""))]
    return min(durations) if durations else None


def commute(center, venue, modes, cap, key, departure=None):
    values = {}
    errors = []
    for mode in modes:
        try:
            values[mode] = route_minutes(center, venue, mode, key, departure)
        except (RuntimeError, ValueError, KeyError) as error:
            values[mode] = None
            errors.append(f"{mode}: {error}")
    known = [v for v in values.values() if v is not None]
    # At least one acceptable mode is enough; unknown can never be treated as failing.
    status = ("within" if any(v <= cap for v in known) else
              "unknown" if len(known) < len(modes) else "outside") if modes else "not_requested"
    return {"minutes": values, "status": status, "errors": errors,
            "checked_at": now() if modes else None, "departure": departure}


def public_job_url(url):
    host = (urlsplit(url).hostname or "").casefold()
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        return scope_matches(url, "linkedin.com/jobs")
    return not any(host == d or host.endswith("." + d) for d in
                   ("facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "reddit.com"))


def place_terms(locality):
    terms = locality_aliases(locality)
    return "(" + " OR ".join(f'"{term}"' for term in terms) + ")" if len(terms) > 1 else f'"{locality}"'


def clean_text(page):
    return " ".join(" ".join(page.text).split())[:16000]


def research_venue(venue, *, key, boards, locality, pages=1, max_pages=12, languages=None, sector="hospitality"):
    """Collect pages and trace coverage, not just model-generated claims."""
    sources, problems, links, candidates = [], [], [], []
    visited = set()
    home = venue.get("website")
    def add(url, kind):
        if not url or url in visited or len(visited) >= max_pages or not public_job_url(url):
            return None
        visited.add(url)
        result = get_page(url)
        if not result or not public_job_url(result[0]):
            problems.append({"url": url, "reason": "page unavailable or unsupported"})
            return None
        final_url, page = result
        source = {"id": f"S{len(sources)+1}", "url": final_url, "kind": kind,
                  "text": clean_text(page), "checked_at": now()}
        sources.append(source)
        return final_url, page

    discovered = venue.get("discovery_sources", [])
    for source in discovered[:2]:
        add(source["url"], source.get("kind", "job_board"))
    if venue.get("board_url"):
        add(venue["board_url"], venue.get("source_kind", "job_board"))
    if home:
        result = add(home, "mapped_official_candidate")
        if result:
            base, page = result
            same_origin = urlsplit(base).netloc.casefold()
            for href in page.links:
                url = web_url(href, base)
                if (url and urlsplit(url).netloc.casefold() == same_origin
                        and PAGE_LINK.search(urlsplit(url).path) and url not in links):
                    links.append(url)

    for source in discovered[2:max(2, max_pages//2)]:
        add(source["url"], source.get("kind","job_board"))
    # Query uses venue and public locality, never applicant address/profile.
    place = venue.get("address") or locality
    query = f'"{venue["name"]}" {place}'
    # Regional search already covers every configured board; only the optional
    # exhaustive mode repeats each platform search for every named employer.
    queries = [(None, "da", f'{query} hjemmeside kontakt'), (None, "en", f'{query} official website contact')]
    for lang in ("da", "en"):
        terms = "(" + " OR ".join(f'"{t}"' for t in (languages or role_terms(sector,lang))) + ")"
        queries.append((None,lang,f"{query} {terms}"))
        queries.extend((scope,lang,f"{query} {terms} site:{scope}") for scope in boards)
    for domain, lang, q in queries:
        try:
            rows = search_web(q, key, pages, lang=lang)
            for item in rows:
                url = item["url"]
                if not public_job_url(url) or (domain and not scope_matches(url, domain)):
                    continue
                candidates.append((url, "job_board" if domain else "search_candidate"))
            problems.append({"query": q, "status": "searched", "results": len(rows)})
        except RuntimeError as error:
            problems.append({"query": q, "status": "failed", "reason": str(error)})

    # Preserve some capacity for board discovery even when official sites are extensive.
    for url in links[:max(1, max_pages // 2)]:
        add(url, "official_link_candidate")
    for url, kind in sorted(candidates, key=lambda pair: pair[1] != "job_board"):
        result = add(url, kind)
        if result and kind == "search_candidate":
            base, page = result
            for href in page.links:
                linked = web_url(href, base)
                if (linked and urlsplit(linked).netloc.casefold() == urlsplit(base).netloc.casefold()
                        and PAGE_LINK.search(urlsplit(linked).path)):
                    add(linked, "search_candidate")
    if len(visited) >= max_pages:
        problems.append({"status": "page_limit", "reason": "Increase --pages-per-venue to inspect additional results."})
    return sources, problems


def verified_contacts(venue, sources, research=None):
    """Only collect public mailbox evidence. Source attribution survives ranking."""
    contacts = {}
    confirmed_ids = set((research or {}).get("official_source_ids", []))
    for source in sources:
        if source["kind"] not in {"mapped_official_candidate", "official_link_candidate"} and source["id"] not in confirmed_ids:
            continue
        for address in EMAIL.findall(source["text"]):
            local, domain = address.lower().split("@", 1)
            if local in {"noreply", "no-reply", "privacy", "support", "abuse", "donotreply"}:
                continue
            if domain in {"example.com", "example.net", "example.org", "sentry.io"}:
                continue
            if domain.rsplit(".", 1)[-1] in {"png", "jpg", "jpeg", "gif", "webp", "svg"}:
                continue
            contacts[address.casefold()] = {"email": address, "url": source["url"], "kind": source["kind"]}
    for address in EMAIL.findall(venue.get("mappedEmails", "")):
        contacts.setdefault(address.casefold(), {"email": address, "url": venue["map"], "kind": "map_tag"})
    application_contact = (research or {}).get("application_contact")
    if application_contact:
        contacts[application_contact["email"].casefold()] = application_contact | {"kind":"advertised_application"}
    return sorted(contacts.values(), key=lambda c: (c["kind"] != "advertised_application", email_priority(c["email"]), c["kind"] == "map_tag"))


def regional_board_pages(locality, boards, key, pages, terms, sector="hospitality"):
    """Independent board coverage can identify an employer missing from the map."""
    sources, coverage, seen = [], [], set()
    for domain in boards:
        for lang in ("da", "en"):
            keywords = "(" + " OR ".join(f'"{t}"' for t in (terms or role_terms(sector,lang))) + ")"
            q = f"site:{domain} {place_terms(locality)} {keywords}"
            try:
                rows = search_web(q, key, pages, lang=lang)
            except RuntimeError as error:
                coverage.append({"query": q, "platform":source_name(domain), "language":lang,
                                 "status": "failed", "reason": str(error)})
                continue
            entry = {"query":q, "platform":source_name(domain), "language":lang,
                     "status":"searched" if rows else "no_index_results", "results":len(rows),
                     "accessible":0, "unavailable":0, "duplicates":0,
                     "possibly_capped":len(rows) >= pages*20}
            coverage.append(entry)
            for row in rows:
                url = row["url"]
                if not public_job_url(url) or not scope_matches(url, domain):
                    continue
                if url in seen:
                    entry["duplicates"] += 1
                    continue
                seen.add(url)
                result = get_page(url)
                if result and public_job_url(result[0]):
                    final_url, page = result
                    entry["accessible"] += 1
                    sources.append({"id":f"B{len(sources)+1}", "url":final_url,
                                    "kind":"job_board", "platform":source_name(domain),
                                    "text":clean_text(page), "checked_at":now()})
                else:
                    entry["unavailable"] += 1
                    coverage.append({"url":url,"platform":source_name(domain),"language":lang,"status":"unavailable"})
    if sector == "warehouse":
        # Independent employer-site search also covers online retailers and distribution
        # operations that may lack a map listing or an advertised vacancy.
        q = f'{locality} ("lager" OR "webshop lager" OR "distributionscenter" OR "warehouse" OR "fulfilment")'
        try:
            rows = search_web(q,key,pages,lang="da")
            coverage.append({"query":q,"status":"searched","results":len(rows)})
            for row in rows:
                url = row["url"]
                if url in seen or not public_job_url(url):
                    continue
                seen.add(url)
                result = get_page(url)
                if result:
                    final_url,page = result
                    sources.append({"id":f"B{len(sources)+1}","url":final_url,
                                    "kind":"search_candidate","text":clean_text(page),"checked_at":now()})
                else:
                    coverage.append({"url":url,"status":"unavailable"})
        except RuntimeError as error:
            coverage.append({"query":q,"status":"failed","reason":str(error)})
    return sources, coverage
