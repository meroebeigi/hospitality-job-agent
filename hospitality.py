"""Version 2: configurable search, evidence-based personalization, draft-only Gmail."""
import argparse
import hashlib
import json
import math
import os
import re
from pathlib import Path

import agent
import discovery
import personalize
import research
import tracker


def ranking(a):
    priority = {"advertised_current": 0, "advertised_date_unconfirmed": 1,
                "advertised_needs_review": 2, "no_verified_vacancy": 3, "expired_ad": 4}
    p = a.get("research", {})
    return (priority.get(p.get("vacancy_status"), 5),
            {"preferred": 0, "relevant": 1, "unknown": 2}.get(p.get("preference"), 2),
            a.get("commute", {}).get("status") == "unknown", a.get("km", 9999))


def center_for(args):
    if args.coordinates:
        try:
            lat, lon = map(float, args.coordinates.split(","))
        except ValueError as error:
            raise ValueError("Use latitude,longitude.") from error
        if not discovery.valid_point(lat, lon):
            raise ValueError("Invalid coordinates.")
        return {"lat": lat, "lon": lon}
    key = os.environ.get("GEOAPIFY_API_KEY")
    if not key:
        raise ValueError("Set GEOAPIFY_API_KEY for address lookup.")
    return discovery.geocode(args.address, key)


def merge_regional_boards(venues, center, args, key, boards):
    sources, coverage = research.regional_board_pages(args.locality, boards, key,
                                                      args.search_pages, args.search_term)
    unresolved = []
    geo_key = os.environ.get("GEOAPIFY_API_KEY")
    def norm(text):
        return " ".join(re.findall(r"\w+", (text or "").casefold()))
    for source in sources:
        try:
            candidates = personalize.extract_board_employers(source, args.locality)
        except (RuntimeError, ValueError, TypeError) as error:
            coverage.append({"url": source["url"], "status": "extraction_failed", "reason": str(error)})
            continue
        for item in candidates:
            exact = [v for v in venues if norm(v["name"]) == norm(item["name"])]
            if item.get("address"):
                direct = [v for v in exact if norm(v.get("address")) == norm(item["address"])]
                if len(direct) == 1:
                    direct[0]["board_url"] = item["board_url"]
                    continue
            if not (item.get("address") and geo_key):
                unresolved.append(item | {"reason":"No verified worksite coordinates; manual review."})
                continue
            try:
                point = discovery.geocode(item["address"], geo_key)
                label = norm(point.get("label"))
                # Require street-number and meaningful address-token overlap; geocode
                # city/region alone is not adequate to establish a worksite.
                address_tokens = set(norm(item["address"]).split())
                if (not any(c.isdigit() for c in item["address"]) or
                    len(address_tokens & set(label.split())) < max(2, len(address_tokens)//2)):
                    raise ValueError("Geocoded address is not a sufficiently precise match.")
                km = discovery.distance_km(center, point["lat"], point["lon"])
            except (RuntimeError, ValueError) as error:
                unresolved.append(item | {"reason": str(error)})
                continue
            if km > args.radius_km:
                continue
            nearby = [v for v in exact if discovery.distance_km(point, v["lat"], v["lon"]) < 0.2]
            if len(nearby) == 1:
                nearby[0]["board_url"] = item["board_url"]
                continue
            ident = "board-" + hashlib.sha256((norm(item["name"]) + "|" + norm(item["address"])).encode()).hexdigest()[:16]
            if any(v["id"] == ident for v in venues):
                continue
            venues.append(item | {"id":ident, "lat":point["lat"], "lon":point["lon"], "km":km,
                                   "website":None, "map":item["board_url"], "mappedEmails":""})
    return coverage, unresolved


def run(args):
    if not math.isfinite(args.radius_km) or args.radius_km <= 0:
        raise ValueError("Radius must be positive and finite.")
    if not 1 <= args.search_pages <= 10 or args.pages_per_venue < 1:
        raise ValueError("Invalid search limits.")
    key = os.environ.get("BRAVE_SEARCH_API_KEY")
    if not key:
        raise ValueError("Set BRAVE_SEARCH_API_KEY for official website and local board discovery.")
    if not os.environ.get("AI_API_KEY") or not os.environ.get("AI_MODEL"):
        raise ValueError("Set AI_API_KEY and AI_MODEL for personalized applications.")
    route_key = os.environ.get("GOOGLE_ROUTES_API_KEY")
    modes = args.travel_mode or ["TRANSIT", "BICYCLE"] if args.max_minutes is not None else []
    if args.max_minutes is not None and (not math.isfinite(args.max_minutes) or args.max_minutes <= 0 or not route_key):
        raise ValueError("Set GOOGLE_ROUTES_API_KEY and a positive commute limit.")
    if args.travel_mode and args.max_minutes is None:
        raise ValueError("Specify --max-minutes with --travel-mode.")
    boards = args.board or ["jobindex.dk", "jobnet.dk"]
    if any(not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}",b, re.I) for b in boards):
        raise ValueError("Pass public local job board domains, not URLs.")
    profile = personalize.load_profile(args.profile)
    cv = args.resume.read_bytes()
    if not cv:
        raise ValueError("The original CV is empty.")
    center = center_for(args)
    venues = discovery.find_venues(center, args.radius_km)
    mapped_count = len(venues)
    board_coverage, unresolved = merge_regional_boards(venues, center, args, key, boards)
    state = tracker.load(args.state)
    args.out.mkdir(parents=True, exist_ok=True)
    found, excluded = [], []
    for venue in venues:
        travel = research.commute(center, venue, modes, args.max_minutes, route_key, args.departure)
        if travel["status"] == "outside":
            excluded.append({"id": venue["id"], "name": venue["name"], "commute": travel})
            continue
        lead = {k:v for k,v in venue.items() if k != "mappedEmails"}
        lead.update({"commute":travel, "checked_at": research.now(), "status":"discovered"})
        prior = state["applications"].get(venue["id"], {})
        try:
            sources, coverage = research.research_venue(venue, key=key, boards=boards, locality=args.locality,
                                                       pages=args.search_pages, max_pages=args.pages_per_venue,
                                                       languages=args.search_term)
            lead["coverage"] = coverage
            lead["source_urls"] = [s["url"] for s in sources]
            assessment = personalize.extract_research(venue, sources, profile)
            lead["research"] = assessment
            contacts = research.verified_contacts(venue, sources, assessment)
            lead["contacts"] = contacts
            lead["email"] = contacts[0]["email"] if contacts else None
            lead["email_source"] = contacts[0]["url"] if contacts else None
            vacancy = assessment.get("vacancy") or {}
            if vacancy.get("application_channel") == "portal_only" and assessment["vacancy_status"].startswith("advertised"):
                lead["email"] = None
                lead["email_source"] = vacancy.get("url")
            if prior.get("status") in {"gmail_drafted", "uploading", "applied", "replied", "interview", "closed"}:
                # A rerun refreshes discovery, never overwrites an existing application record.
                for field in ("status", "gmail_id", "draft_path", "letter", "notes"):
                    if field in prior:
                        lead[field] = prior[field]
            else:
                letter = personalize.write_letter(venue, assessment, profile, args.language)
                path = args.out / (venue["id"] + ".eml")
                path.write_bytes(agent.email_draft(lead["email"], letter["subject"], letter["body"], cv, args.resume.name))
                lead.update({"draft_path": str(path.resolve()), "letter": letter, "status": "needs_review"})
        except (RuntimeError, ValueError, KeyError, TypeError) as error:
            lead["status"] = "needs_research_or_writing"
            lead["notes"] = str(error)
            if prior.get("status") in {"gmail_drafted", "uploading", "applied", "replied", "interview", "closed"}:
                lead["status"] = prior["status"]
                for k in ("gmail_id", "draft_path", "letter"):
                    if k in prior:
                        lead[k] = prior[k]
        found.append(lead)
        state["applications"][lead["id"]] = lead
        tracker.save(args.state, state)
        print(f'{lead["name"]}: {lead["status"]}', flush=True)

    for priority, lead in enumerate(sorted(found, key=ranking), 1):
        lead["priority"] = priority
    state["last_search"] = {"checked_at": research.now(), "radius_km": args.radius_km, "board_domains": boards,
                            "mapped_count": mapped_count, "included_count": len(found), "excluded": excluded,
                            "regional_board_coverage": board_coverage, "unresolved_board_leads": unresolved,
                            "source_note": "Coverage limited to accessible mapped venues and configured public search results."}
    tracker.save(args.state, state)
    tracker.export(args.excel, state)
    print(f"Tracked {len(found)} venues; {len(excluded)} outside commute. Excel: {args.excel}")


def gmail(args):
    state = tracker.load(args.state)
    confirmed = args.approve or ([i for i,a in state["applications"].items() if a.get("status") == "needs_review" and a.get("email") and a.get("draft_path")] if args.approve_all_reviewed else [])
    if not confirmed:
        raise ValueError("Specify reviewed IDs with --approve; no emails are sent.")
    if len(set(confirmed)) != len(confirmed):
        raise ValueError("Repeated approval IDs.")
    if not os.environ.get("GMAIL_ACCESS_TOKEN"):
        raise ValueError("Set GMAIL_ACCESS_TOKEN before creating drafts.")
    applications = state["applications"]
    for identity in confirmed:
        if identity not in applications or applications[identity].get("status") != "needs_review":
            raise ValueError(f"{identity}: is not a new local draft needing approval. Existing drafts are not duplicated.")
    for identity in confirmed:
        item = applications[identity]
        if not item.get("email") or not item.get("draft_path"):
            raise ValueError(f"{identity}: no public recipient/draft; review or use employer's application portal.")
        path = Path(item["draft_path"])
        if not path.is_file():
            raise ValueError(f"{identity}: local draft missing.")
        # Persist an uncertain state before making the request. Do not retry blindly
        # after a timeout: Gmail may already have created a draft.
        item["status"] = "uploading"
        tracker.save(args.state, state)
        try:
            draft_id = agent.gmail_draft(argparse.Namespace(file=path))
        except (RuntimeError, OSError, ValueError):
            tracker.export(args.excel, state)
            raise
        item["gmail_id"] = draft_id
        item["status"] = "gmail_drafted"
        tracker.save(args.state, state)
        tracker.export(args.excel, state)


def status(args):
    state = tracker.load(args.state)
    if args.id not in state["applications"]:
        raise ValueError("Unknown application ID.")
    item = state["applications"][args.id]
    item["status"] = args.status
    if args.note is not None:
        item["notes"] = args.note
    tracker.save(args.state,state)
    tracker.export(args.excel,state)


def flags(parser):
    parser.add_argument("--state", type=Path, default=Path("output/applications.json"))
    parser.add_argument("--excel", type=Path, default=Path("output/application-tracker.xlsx"))


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    command = subs.add_parser("run", help="Find and research venues, generate local review drafts and Excel")
    group = command.add_mutually_exclusive_group(required=True)
    group.add_argument("--address")
    group.add_argument("--coordinates")
    command.add_argument("--locality", required=True, help="Public city/region used for searches, not your street address")
    command.add_argument("--radius-km", type=float, default=10)
    command.add_argument("--max-minutes", type=float)
    command.add_argument("--travel-mode", action="append", choices=["TRANSIT", "BICYCLE", "WALK", "DRIVE"])
    command.add_argument("--departure", help="Optional RFC3339 transit departure timestamp")
    command.add_argument("--board", action="append", help="Country-appropriate public job board domain; repeat")
    command.add_argument("--search-term", action="append", help="Local-language hiring terms; repeat")
    command.add_argument("--search-pages", type=int, default=1)
    command.add_argument("--pages-per-venue", type=int, default=12)
    command.add_argument("--profile", type=Path, required=True)
    command.add_argument("--resume", type=Path, required=True)
    command.add_argument("--language", default="English")
    command.add_argument("--out", type=Path, default=Path("output/drafts"))
    flags(command)
    command.set_defaults(run=run)
    upload = subs.add_parser("gmail-drafts", help="Create only selected, reviewed Gmail drafts")
    approval = upload.add_mutually_exclusive_group(required=True)
    approval.add_argument("--approve", action="append", help="Reviewed ID; repeat for each")
    approval.add_argument("--approve-all-reviewed", action="store_true", help="Confirm every currently eligible local draft was reviewed")
    flags(upload)
    upload.set_defaults(run=gmail)
    change = subs.add_parser("status", help="Record a manually observed status or outcome")
    change.add_argument("--id", required=True)
    change.add_argument("--status", required=True, choices=["needs_review", "gmail_drafted", "applied", "replied", "interview", "closed"])
    change.add_argument("--note")
    flags(change)
    change.set_defaults(run=status)
    args = parser.parse_args(argv)
    try:
        agent.load_settings()
        args.run(args)
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
