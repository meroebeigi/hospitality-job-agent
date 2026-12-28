"""Private persistent application records and Excel exports."""
import json
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


def load(path):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"applications": {}}


def save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def cell(value):
    # Prevent formula injection from venue names or source text.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def sheet(book, title, headers, rows):
    ws = book.create_sheet(title)
    ws.append(headers)
    for row in rows:
        ws.append([cell(v) for v in row])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for item in ws[1]:
        item.font = Font(bold=True, color="FFFFFF")
        item.fill = PatternFill("solid", fgColor="24435A")
    for i, header in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(i)].width = min(75, max(17, len(header) + 4))
    return ws


def export(path, state):
    wb = Workbook()
    wb.remove(wb.active)
    apps = list(state["applications"].values())
    sheet(wb, "Applications",
          ["ID", "Priority", "Employer", "Category", "Worksite type", "Address", "Distance km", "Commute minutes",
           "Commute status", "Vacancy status", "Role", "Preference", "Relevance", "Job type", "Shifts", "Vacancy URL", "Deadline", "Recipient",
           "Contact source", "Website", "Draft number (PDF)", "Application status",
           "Checked at", "Notes"],
          [[a["id"], a.get("priority"), a["name"], a.get("category"), a.get("worksite_type"), a.get("address"), a.get("km"),
            ", ".join(f"{k}: {v:.1f}" if v is not None else f"{k}: unknown"
                      for k,v in a.get("commute", {}).get("minutes", {}).items()),
            a.get("commute", {}).get("status"), a.get("research",{}).get("vacancy_status"),
            a.get("research",{}).get("role"), a.get("research",{}).get("preference"),
            a.get("research",{}).get("relevance"), str(a.get("research",{}).get("job_type") or ""), str(a.get("research",{}).get("shifts") or ""),
            (a.get("research",{}).get("vacancy") or {}).get("url"),
            (a.get("research",{}).get("vacancy") or {}).get("deadline"), a.get("email"),
            a.get("email_source"), a.get("website"), a.get("draft_number"),
            a.get("status"), a.get("checked_at"), a.get("notes")] for a in sorted(apps,key=lambda a: a.get("priority") or 999999)])
    sheet(wb, "Evidence", ["ID","Employer","Evidence ID","Source","Fact","Exact quote"],
          [[a["id"],a["name"],f["id"],f.get("url"),f.get("fact"),f.get("quote")]
           for a in apps for f in a.get("research",{}).get("facts",[])])
    sheet(wb, "Job requirements", ["ID","Employer","Source","Requirement","Exact quote"],
          [[a["id"],a["name"],f.get("url"),str(f.get("fact") or ""),f.get("quote")]
           for a in apps for f in a.get("research",{}).get("requirements",[])])
    sheet(wb, "Coverage", ["ID","Employer","Source or search","Status","Details"],
          [[a["id"],a["name"],p.get("url") or p.get("query"),p.get("status"),p.get("reason") or str(p.get("results",""))]
           for a in apps for p in a.get("coverage",[])])
    latest = state.get("last_search", {})
    sheet(wb, "Regional board search",
          ["Platform", "Language", "Query or URL", "Status", "Index results",
           "Accessible", "Unavailable", "Duplicates", "Possibly capped", "Details"],
          [["OpenStreetMap / Overpass", "", "", latest.get("map_status",{}).get("status"),
            latest.get("map_status",{}).get("results"), None, None, None, None,
            latest.get("map_status",{}).get("reason")]] +
          [[p.get("platform"), p.get("language"), p.get("query") or p.get("url"),
            p.get("status"), p.get("results"), p.get("accessible"), p.get("unavailable"),
            p.get("duplicates"), p.get("possibly_capped"), p.get("reason")]
           for p in latest.get("regional_board_coverage", [])])
    sheet(wb, "Unresolved board leads", ["Employer", "Public workplace address", "Source", "Reason"],
          [[p.get("name"), p.get("address"), p.get("board_url"), p.get("reason")]
           for p in latest.get("unresolved_board_leads", [])])
    sheet(wb, "Outside commute", ["Employer", "ID", "Commute status"],
          [[p.get("name"), p.get("id"), p.get("commute", {}).get("status")]
           for p in latest.get("excluded", [])])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
