"""Configurable search, evidence-based personalization, PDF and Excel review."""
import argparse
import hashlib
import json
import math
import os
import re
from pathlib import Path

import agent
import pdf_drafts
import discovery
from denmark_sources import default_boards, valid_scope, SOURCES
import personalize
import research
import rag
import tracker


def ranking(a):
    priority = {"advertised_current": 0, "advertised_date_unconfirmed": 1,
                "advertised_needs_review": 2, "no_verified_vacancy": 3, "expired_ad": 4}
    p = a.get("research", {})
    return (priority.get(p.get("vacancy_status"), 5),
            {"preferred": 0, "relevant": 1, "unknown": 2}.get(p.get("preference"), 2),
            a.get("commute", {}).get("status") in {"unknown","agency_worksite_unknown"}, a.get("km") if a.get("km") is not None else 9999)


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
    return discovery.geocode(args.address, key, country="DK")


def merge_regional_boards(venues, center, args, key, boards):
    sources, coverage = research.regional_board_pages(args.locality, boards, key,
                                                      args.search_pages, args.search_term, sector=args.sector)
    unresolved = []
    geo_key = os.environ.get("GEOAPIFY_API_KEY")
    def norm(text):
        return " ".join(re.findall(r"\w+", (text or "").casefold()))
    def add_source(venue, item):
        sources = venue.setdefault("discovery_sources", [])
        record = {"url":item["board_url"], "kind":item.get("source_kind","job_board")}
        if record not in sources:
            sources.append(record)
    for source in sources:
        try:
            candidates = personalize.extract_board_employers(source, args.locality, sector=args.sector)
        except (RuntimeError, ValueError, TypeError) as error:
            coverage.append({"url": source["url"], "status": "extraction_failed", "reason": str(error)})
            continue
        for item in candidates:
            exact = [v for v in venues if norm(v["name"]) == norm(item["name"])
                     and not (args.sector == "warehouse" and v.get("worksite_type") == "staffing_agency_office")]
            if item.get("address"):
                direct = [v for v in exact if norm(v.get("address")) == norm(item["address"])]
                if len(direct) == 1:
                    add_source(direct[0],item)
                    continue
            if not (item.get("address") and geo_key):
                unresolved.append(item | {"reason":"No verified worksite coordinates; manual review."})
                if args.sector == "warehouse" and item.get("locality_quote") and item.get("source_kind") == "job_board":
                    ident = "regional-" + hashlib.sha256((norm(item["name"])+"|"+norm(args.locality)).encode()).hexdigest()[:16]
                    old = next((v for v in venues if v["id"] == ident),None)
                    if old:
                        add_source(old,item)
                    else:
                        new = item | {"id":ident,"km":None,"website":None,
                                      "map":item["board_url"],"mappedEmails":"",
                                      "worksite_type":"regional_placement"}
                        add_source(new,item)
                        venues.append(new)
                continue
            try:
                point = discovery.geocode(item["address"], geo_key, country="DK")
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
            nearby = [v for v in exact if v.get("lat") is not None and v.get("lon") is not None and discovery.distance_km(point, v["lat"], v["lon"]) < 0.2]
            if len(nearby) == 1:
                add_source(nearby[0],item)
                continue
            ident = "board-" + hashlib.sha256((norm(item["name"]) + "|" + norm(item["address"])).encode()).hexdigest()[:16]
            if any(v["id"] == ident for v in venues):
                continue
            venues.append(item | {"id":ident, "lat":point["lat"], "lon":point["lon"], "km":km,
                                   "website":None, "map":item["board_url"], "mappedEmails":"",
                                   "worksite_type":("staffing_agency_placement" if item["category"] == "staffing_agency_placement"
                                                    else "board_worksite") if args.sector == "warehouse" else "venue"})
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
    boards = list(dict.fromkeys(args.board or default_boards(args.sector)))
    if any(not valid_scope(b) for b in boards):
        raise ValueError("Pass public job board domains or domain/path scopes, not full URLs.")
    profile = personalize.load_profile(args.profile)
    if not 1 <= args.rag_top_k <= 20:
        raise ValueError("RAG top-k must be between 1 and 20.")
    kb_path = args.rag_db or args.state.parent / "rag.sqlite3"
    kb = rag.KnowledgeBase(kb_path,rag.configured_embedder(args.rag_mode))
    candidate_ns = rag.index_candidate(kb,args.sector,profile)
    print(f"RAG backend: {kb.backend} | retrieval top-k: {args.rag_top_k}",flush=True)
    if not args.resume.is_file() or args.resume.stat().st_size == 0:
        raise ValueError("The original CV is empty.")
    center = center_for(args)
    try:
        venues = discovery.find_venues(center, args.radius_km, sector=args.sector, country="DK")
        map_status = {"status":"searched","results":len(venues)}
    except RuntimeError as error:
        # Keep independent job-board coverage even if a map provider is temporarily unavailable.
        venues = []
        map_status = {"status":"failed","reason":str(error)}
        print("Map coverage incomplete; continuing with independent public sources.", flush=True)
    mapped_count = len(venues)
    board_coverage, unresolved = merge_regional_boards(venues, center, args, key, boards)
    state = tracker.load(args.state)
    for old in state["applications"].values():
        old.pop("draft_number", None)
        old.pop("priority", None)
    found, excluded = [], []
    for venue in venues:
        if args.sector == "warehouse" and venue.get("worksite_type") in {"staffing_agency_office","regional_placement"}:
            travel = {"minutes":{}, "status":"agency_worksite_unknown", "errors":[],
                      "note":"Exact placement/worksite and commute are unconfirmed."}
        else:
            travel = research.commute(center, venue, modes, args.max_minutes, route_key, args.departure)
        if travel["status"] == "outside":
            excluded.append({"id": venue["id"], "name": venue["name"], "commute": travel})
            continue
        lead = {k:v for k,v in venue.items() if k != "mappedEmails"}
        lead.update({"commute":travel, "checked_at": research.now(), "status":"discovered"})
        prior = state["applications"].get(venue["id"], {})
        try:
            # Invalidate old snapshots before fetching current public information.
            for kind in ("sources","facts"):
                kb.replace(rag.employer_namespace(args.sector,venue["id"],kind),[])
            sources, coverage = research.research_venue(venue, key=key, boards=boards if args.per_employer_board_search else [], locality=args.locality,
                                                       pages=args.search_pages, max_pages=args.pages_per_venue,
                                                       languages=args.search_term, sector=args.sector)
            lead["coverage"] = coverage
            lead["source_urls"] = [s["url"] for s in sources]
            sources, public_hits = rag.prioritized_sources(kb,args.sector,venue,sources,profile,args.rag_top_k)
            assessment = personalize.extract_research(venue, sources, profile, sector=args.sector)
            lead["research"] = assessment
            rag.index_employer_facts(kb,args.sector,venue,assessment,sources)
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
                for field in ("status", "letter", "notes", "rag"):
                    if field in prior:
                        lead[field] = prior[field]
            else:
                if args.sector == "warehouse" and assessment.get("relevance") == "unrelated" and assessment.get("facts"):
                    lead["status"] = "not_relevant"
                    lead["notes"] = "Public evidence suggests no relevant warehouse/stockroom activity; review if needed."
                    found.append(lead)
                    state["applications"][lead["id"]] = lead
                    tracker.save(args.state, state)
                    continue
                selected_research,selected_profile,audit = rag.prepare_context(
                    kb,args.sector,venue,sources,assessment,profile,candidate_ns,args.rag_top_k,public_hits)
                lead["rag"] = audit
                letter = personalize.write_letter(venue,selected_research,selected_profile,args.language,sector=args.sector)
                audit["citations"] = rag.validate_citations(letter,audit)
                if args.rag_judge:
                    audit["judge"] = personalize.judge_grounding(letter,selected_research,selected_profile)
                    if not audit["judge"]["supported"]:
                        raise ValueError("AI grounding review found unsupported claims; inspect RAG audit.")
                lead.update({"attachment_filename":args.resume.name, "letter": letter, "status": "needs_review"})
        except (RuntimeError, ValueError, KeyError, TypeError) as error:
            lead["status"] = "needs_research_or_writing"
            lead["notes"] = str(error)
            if prior.get("status") in {"gmail_drafted", "uploading", "applied", "replied", "interview", "closed"}:
                lead["status"] = prior["status"]
                for k in ("letter","rag"):
                    if k in prior:
                        lead[k] = prior[k]
        found.append(lead)
        state["applications"][lead["id"]] = lead
        tracker.save(args.state, state)
        print(f'{lead["name"]}: {lead["status"]}', flush=True)

    ordered = sorted(found, key=ranking)
    for priority, lead in enumerate(ordered, 1):
        lead["priority"] = priority
    state["last_search"] = {"sector":args.sector, "country":"DK", "rag_backend":kb.backend, "rag_top_k":args.rag_top_k, "checked_at": research.now(), "radius_km": args.radius_km, "board_domains": boards,
                            "mapped_count": mapped_count, "map_status":map_status, "included_count": len(found), "excluded": excluded,
                            "regional_board_coverage": board_coverage, "unresolved_board_leads": unresolved,
                            "source_note": "Coverage limited to accessible mapped venues and configured public search results."}
    draft_count = sum(a.get("status") == "needs_review" and isinstance(a.get("letter"), dict) for a in ordered)
    written = pdf_drafts.export(args.pdf, ordered, args.sector, state["last_search"]["checked_at"], len(ordered)-draft_count)
    state["last_search"]["pdf"] = str(args.pdf.resolve())
    state["last_search"]["draft_count"] = written
    tracker.save(args.state, state)
    tracker.export(args.excel, state)
    print(f"Tracked {len(found)} employers; {len(excluded)} outside commute. PDF: {args.pdf} ({written} drafts); Excel: {args.excel}")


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


def flags(parser, sector):
    folder = Path("output/warehouse" if sector == "warehouse" else "output")
    parser.add_argument("--state", type=Path, default=folder / "applications.json")
    parser.add_argument("--excel", type=Path, default=folder / "application-tracker.xlsx")


def cli(argv=None, sector="hospitality"):
    if sector not in {"hospitality","warehouse"}:
        raise ValueError("Unknown sector")
    parser = argparse.ArgumentParser(description=f"Denmark {sector.title()} Job Agent: search, personalize and export one PDF of applications.")
    subs = parser.add_subparsers(dest="command", required=True)
    command = subs.add_parser("run", help="Find and research employers, generate one PDF of email drafts and Excel tracker")
    group = command.add_mutually_exclusive_group(required=True)
    group.add_argument("--address")
    group.add_argument("--coordinates")
    command.add_argument("--locality", required=True, help="Public city/region used for searches, not your street address")
    command.add_argument("--radius-km", type=float, default=10)
    command.add_argument("--max-minutes", type=float)
    command.add_argument("--travel-mode", action="append", choices=["TRANSIT", "BICYCLE", "WALK", "DRIVE"])
    command.add_argument("--departure", help="Optional RFC3339 transit departure timestamp")
    command.add_argument("--board", action="append", help="Override default Danish job-platform list; repeat")
    command.add_argument("--per-employer-board-search", action="store_true",
                         help="Additionally repeat every platform query for each employer (more API calls)")
    command.add_argument("--search-term", action="append", help="Local-language hiring terms; repeat")
    command.add_argument("--search-pages", type=int, default=1)
    command.add_argument("--pages-per-venue", type=int, default=12)
    command.add_argument("--rag-db", type=Path, help="Private SQLite knowledge base (default beside state file)")
    command.add_argument("--rag-mode", choices=["auto","hybrid","lexical"], default="auto")
    command.add_argument("--rag-top-k", type=int, default=5, help="Maximum retrieved records per evidence type")
    command.add_argument("--rag-judge", action="store_true", help="Additional AI grounding review before PDF output")
    command.add_argument("--profile", type=Path, required=True)
    command.add_argument("--resume", type=Path, required=True)
    command.add_argument("--language", default="English")
    command.add_argument("--pdf", type=Path, default=Path("output/warehouse/email-drafts.pdf" if sector == "warehouse" else "output/email-drafts.pdf"))
    flags(command, sector)
    command.set_defaults(run=run, sector=sector)
    change = subs.add_parser("status", help="Record a manually observed status or outcome")
    change.add_argument("--id", required=True)
    change.add_argument("--status", required=True, choices=["needs_review", "applied", "replied", "interview", "closed"])
    change.add_argument("--note")
    flags(change, sector)
    change.set_defaults(run=status)
    list_command = subs.add_parser("sources", help="Print all applicable Danish job-platform routes")
    def list_sources(_):
        for name,scope,url,kind,sectors in SOURCES:
            if sector in sectors:
                print(f"{name} | {kind} | {scope} | {url}")
    list_command.set_defaults(run=list_sources)
    inspect = subs.add_parser("rag-search", help="Inspect retrieved evidence from the private knowledge base")
    inspect.add_argument("--rag-db",type=Path,default=Path("output/warehouse/rag.sqlite3" if sector=="warehouse" else "output/rag.sqlite3"))
    inspect.add_argument("--rag-mode",choices=["auto","hybrid","lexical"],default="auto")
    inspect.add_argument("--kind",choices=["sources","facts","candidate"],default="facts")
    inspect.add_argument("--venue-id")
    inspect.add_argument("--profile",type=Path)
    inspect.add_argument("--query",required=True)
    inspect.add_argument("--k",type=int,default=5)
    def inspect_rag(args):
        if not args.rag_db.is_file():
            raise ValueError("Run a search to create the knowledge base first.")
        kb=rag.KnowledgeBase(args.rag_db,rag.configured_embedder(args.rag_mode))
        if args.kind=="candidate":
            if not args.profile:
                raise ValueError("Provide the original candidate profile to select its private namespace.")
            namespace=rag.candidate_namespace(sector,personalize.load_profile(args.profile))
        else:
            if not args.venue_id:
                raise ValueError("Provide an employer ID from the tracker.")
            namespace=rag.employer_namespace(sector,args.venue_id,args.kind)
        print(json.dumps({"backend":kb.backend,"results":kb.retrieve(namespace,args.query,args.k)},ensure_ascii=False,indent=2))
    inspect.set_defaults(run=inspect_rag)
    args = parser.parse_args(argv)
    try:
        agent.load_settings()
        args.run(args)
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
