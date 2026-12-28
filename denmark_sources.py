"""Denmark-specific public job discovery registry, checked 2026-12-28.

Scope is the search-index site operator, not permission to log in or scrape.
The two agents search all applicable sources; an inaccessible source is reported.
"""
from urllib.parse import urlsplit
import re

# (name, site scope, public route, kind, applicable sectors)
BOTH = ("hospitality", "warehouse")
H = ("hospitality",)
W = ("warehouse",)
SOURCES = (
    ("Jobnet", "jobnet.dk", "https://jobnet.dk/", "public", BOTH),
    ("Workindenmark job portal", "workindenmark.jobnet.dk", "https://workindenmark.jobnet.dk/", "public", BOTH),
    ("Workindenmark", "workindenmark.dk", "https://www.workindenmark.dk/getting-started/finding-vacancies-in-denmark/use-our-job-portal", "public", BOTH),
    ("EURES", "eures.europa.eu", "https://eures.europa.eu/", "public", BOTH),
    ("3F Jobportal", "jobportal.3f.dk", "https://jobportal.3f.dk/", "union job portal", BOTH),
    ("Jobindex", "jobindex.dk", "https://www.jobindex.dk/", "general", BOTH),
    ("Jobdanmark", "jobdanmark.dk", "https://jobdanmark.dk/jobsoeger/find-job", "general", BOTH),
    ("DK-Jobs", "dk-jobs.dk", "https://www.dk-jobs.dk/", "secondary", BOTH),
    ("Jobsearch.dk", "jobsearch.dk", "https://www.jobsearch.dk/", "aggregator", BOTH),
    ("Indeed Denmark", "dk.indeed.com", "https://dk.indeed.com/", "aggregator", BOTH),
    ("Jooble Denmark", "dk.jooble.org", "https://dk.jooble.org/", "aggregator", BOTH),
    ("Jobrapido Denmark", "dk.jobrapido.com", "https://dk.jobrapido.com/?l=dk", "aggregator", BOTH),
    ("Careerjet Denmark", "careerjet.dk", "https://www.careerjet.dk/", "aggregator", BOTH),
    ("LinkedIn Jobs (public listings only)", "linkedin.com/jobs", "https://dk.linkedin.com/jobs/", "public job listings", BOTH),
    ("Jobs in Copenhagen", "jobsincopenhagen.com", "https://www.jobsincopenhagen.com/", "international", BOTH),
    ("StepStone", "stepstone.dk", "https://www.stepstone.dk/", "secondary", BOTH),
    ("Jobfinder", "jobfinder.dk", "https://www.jobfinder.dk/", "secondary", BOTH),
    ("Akademikernes Jobbank", "jobbank.dk", "https://jobbank.dk/", "secondary", BOTH),
    ("Ungarbejde (including 18+ part-time)", "ungarbejde.dk", "https://www.ungarbejde.dk/deltidsjob", "part-time", BOTH),
    ("Hospitunity", "hospitunity.dk", "https://hospitunity.dk/", "hospitality", H),
    ("Gastrojob", "gastrojob.dk", "https://gastrojob.dk/stillinger/", "hospitality", H),
    ("JOMP", "jomp.dk", "https://www.jomp.dk/", "hospitality", H),
    ("HorecaJobs", "horecajobs.dk", "https://horecajobs.dk/", "hospitality", H),
    ("Peebls", "peebls.com", "https://www.peebls.com/vikarer", "hospitality staffing", H),
    ("JKS", "jks.dk", "https://www.jks.dk/for-vikarer/ledige-stillinger", "staffing", BOTH),
    ("Moment", "moment.dk", "https://www.moment.dk/", "staffing", BOTH),
    ("Temply", "temply.com", "https://www.temply.com/da/available-jobs", "staffing", BOTH),
    ("FLAIR (formerly Adecco Denmark)", "flair.dk", "https://www.flair.dk/", "staffing", BOTH),
    ("VKAREN", "vkaren.dk", "https://vkaren.dk/ledige-stillinger/", "staffing", BOTH),
    ("Temp-Team", "temp-team.dk", "https://temp-team.dk/job-search", "staffing", BOTH),
    ("Actief Hartmanns", "actief-hartmanns.dk", "https://actief-hartmanns.dk/bliv-vikar/", "staffing", BOTH),
    ("Norstaff", "norstaff.dk", "https://norstaff.dk/ledige-job/", "staffing", BOTH),
    ("Randstad Denmark", "randstad.dk", "https://www.randstad.dk/jobs/", "staffing", W),
    ("JobTeam", "jobteam.dk", "https://jobteam.dk/jobsogende/ufaglaert/", "staffing", W),
    ("BECH Personale", "bechpersonale.dk", "https://bechpersonale.dk/jobs/", "staffing", W),
)
RETIRED = (
    ("Ofir", "Jobindex", "https://www.jobindex.dk/cms/ofir-overtages-af-jobindex"),
    ("Chabber", "Moment", "https://chabber.dk/"),
    ("Adecco Denmark", "FLAIR", "https://www.flair.dk/virksomhed/adecco-til-flair/"),
)


def default_boards(sector):
    if sector not in BOTH:
        raise ValueError("Unknown job sector.")
    return [scope for _, scope, _, _, sectors in SOURCES if sector in sectors]


def source_name(scope):
    return next((name for name, value, _, _, _ in SOURCES if value == scope), scope)


def valid_scope(scope):
    return bool(re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}(?:/[a-z0-9_/-]+)?", scope, re.I))


def scope_matches(url, scope):
    domain, _, path = scope.partition("/")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").casefold()
        prefix = "/" + path.strip("/")
        return ((host == domain.casefold() or host.endswith("." + domain.casefold()))
                and (not path or parts.path == prefix or parts.path.startswith(prefix + "/")))
    except ValueError:
        return False


def role_terms(sector, lang):
    if sector == "warehouse":
        return (["lager", "lagermedarbejder", "lagerassistent", "pluk og pak", "logistik", "vikar", "varemodtagelse", "lagerarbejde"] if lang == "da"
                else ["warehouse assistant", "warehouse worker", "picker packer", "fulfilment", "stockroom", "logistics", "temporary warehouse"])
    return (["restaurant", "tjener", "køkkenmedhjælper", "barista", "hotel", "kantine", "catering", "eventmedarbejder", "opvasker"] if lang == "da"
            else ["waiter", "waitress", "restaurant", "hospitality", "hotel", "barista", "bartender", "catering", "event staff", "kitchen assistant"])

def locality_aliases(locality):
    aliases = {"copenhagen":"København", "københavn":"Copenhagen",
               "aarhus":"Århus", "århus":"Aarhus", "aalborg":"Ålborg",
               "ålborg":"Aalborg", "helsingør":"Elsinore", "elsinore":"Helsingør"}
    other = aliases.get(locality.strip().casefold())
    return [locality,other] if other else [locality]
