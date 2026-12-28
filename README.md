# Denmark Nearby Job Agents

Two independently runnable standalone Python agents sharing the same discovery, AI research, matching, PDF and Excel engine.

| Agent | Target | Entry point |
| --- | --- | --- |
| Hospitality | Restaurants, cafés, bars, bakeries, hotels, catering, event venues | `python hospitality.py` |
| Warehouse & vikar | Webshop fulfilment, logistics/distribution, warehouses, retail stockrooms and temporary staffing | `python warehouse.py` ([warehouse guide](WAREHOUSE.md)) |

Both search all relevant employers found in a configurable geographic area **within Denmark**. Advertised vacancies are prioritized; speculative inquiries are allowed. The output is **one PDF per search with all personalized application emails** (recipient, subject, body, CV reminder) and an Excel tracker. There is no Gmail integration, messaging API, or automatic sending. The user manually reviews and sends each application.

## Architecture

```text
Location + search preferences                Private CV + candidate evidence
          |                                               |
          v                                               |
 Maps / official sites / local job boards                  |
          |                                               |
 Worksite and branch deduplication / commute filtering    |
          |                                               |
 Source-backed employer and vacancy research -------------+
          |
 Rank by vacancy / preferences / distance
          |
 Private RAG store -> retrieve verified employer and candidate facts
          |
 AI personalized English motivation emails
          |
 One PDF with all drafts + Excel review tracker
          |
 Human reviews, copies email and attaches original CV manually
```

**RAG:** both agents now index current public evidence and private candidate facts, retrieve the most relevant records with BM25 or hybrid semantic embeddings, validate citations, and export a retrieval audit. See the [RAG architecture, evaluation and demo guide](RAG_ARCHITECTURE.md).

Source coverage is finite and recorded. Neither agent guarantees discovery of every real-world employer or vacancy. The separate warehouse and hospitality commands share common logic and have separate default output files.

## Setup

- Python 3.10+ and `python -m pip install -r requirements.txt`.
- Copy `.env.example` to `.env`. Do not commit credentials.
- Configure [Brave Search](https://api-dashboard.search.brave.com/documentation/services/web-search) and an OpenAI-compatible chat-completions API (model, key, optional endpoint). [Geoapify](https://myprojects.geoapify.com/) geocodes addresses and public worksite addresses. [Google Routes](https://developers.google.com/maps/documentation/routes/compute_route_directions) is needed only for a travel-time filter. These services may have billing and usage limits. Search and AI calls scale with the number of employers and public pages; choose a small test area first.
- Create `private/` and put your original CV there. Copy `examples/candidate-profile.json` into `private/hospitality-profile.json`, or use the warehouse profile template for that agent. Replace placeholders with **your own confirmed facts** (CV, employment, transferable skills, service and event examples, languages, motivations). Set `confirmed` to true only after reviewing each fact. Update your preferred jobs and availability before a search. The AI receives selected candidate facts, not the original CV or home address. The private RAG knowledge base supports BM25 by default and hybrid vector retrieval when `AI_EMBEDDING_MODEL` is configured.

## Hospitality search

Example using a public landmark, not a real applicant's address:

```bash
python hospitality.py run --address "Rådhuspladsen 1, Copenhagen, Denmark" --locality "Copenhagen" --radius-km 10 --max-minutes 40 --travel-mode TRANSIT --travel-mode BICYCLE --profile private/hospitality-profile.json --resume private/CV.pdf
```

- `--coordinates "55.6758,12.5690"` can replace `--address`. `--locality` is the public city/region used in queries; never put your private street address in that field.
- `--radius-km` is the map search boundary (straight-line distance). `--max-minutes` further filters real routes. Set one or more modes (TRANSIT, BICYCLE, WALK, DRIVE), and optionally `--departure` with an RFC3339 timestamp for transit. A venue stays if at least one requested mode is within the limit. Missing routes are marked unknown and kept for manual review; an estimate is not substituted. Travel-time-only users should set a sufficiently broad radius as discovery boundary.
- Search restaurants, cafés, bars, pubs, fast food, bakeries, hotels, guest accommodation, catering and mapped event venues. The independent job-board pass tries to identify employers missing from maps. Unlocated board leads are reported rather than silently assumed nearby.
- The default [Danish platform registry](DENMARK_SOURCES.md) contains 35 public routes: 32 for hospitality and 30 for warehouse. Each applicable platform is searched in both Danish and English. Run `python hospitality.py sources` to see the list, or override it with repeated `--board domain.example` flags. `--per-employer-board-search` repeats all platform searches for individual employers and can increase costs substantially. Set local-language hiring terms with repeated `--search-term`. `--search-pages` (1–10) and `--pages-per-venue` control public search/page coverage and costs. Failed, inaccessible, empty and potentially capped searches are reported per platform and language in Excel.
- Every mapped employer within limits is considered, even if a vacancy cannot be confirmed. Distinct chain branches stay separate. Current, dated vacancies with source quotes rank first; explicitly advertised jobs with missing dates are separate; speculative applications never claim an opening. Expired ads are not treated as active. Candidate preferences are ranking factors, not hard filters.
- English is default; `--language` can override. Applications reflect the venue's actual concept and relevant confirmed experience. Sushi, fine dining, event work, customer interaction and improving Danish are examples of context, not fabricated background. Restricted AI-use rules block letter generation when detected. No AI output is treated as guaranteed factual; review quoted evidence and all instructions.
- Missing recipient or portal-only application is clearly flagged, not guessed. The original CV remains local and unchanged; the PDF reminds you to attach it manually.

## Review and use the drafts

- `output/email-drafts.pdf`: all new personalized drafts for this search, ranked, each with employer, recipient, subject, body, source notes and a CV attachment reminder. Missing recipients/uncertain channels need manual review. Copy each email into your mail app and attach the original CV yourself.
- `output/application-tracker.xlsx`: Applications, Evidence, Job requirements, Coverage, Regional board search, Unresolved board leads and Outside commute. Includes a draft number referring to the PDF, vacancy/role/priority, route status, contact evidence and status, plus RAG audit and RAG review sheets.
- `output/rag.sqlite3`: private retrieval store, indexed chunks and vector cache; do not share. Delete to clear stored retrieval history.
- `output/applications.json`: private persistent source of truth. Reruns refresh search results and do not overwrite records marked applied, replied, interview or closed. Previously acted-on applications are not re-exported as new drafts. Use the status command to update the tracker, not direct cell edits (Excel is regenerated):
  `python hospitality.py status --id node-123 --status applied --note "Submitted manually"`
- Use `--pdf`, `--excel`, `--state` to choose different paths if running multiple applicant profiles or preserving separate search snapshots. Default paths are intended for one applicant per agent.
- There is **no mail upload or send command**. Nothing is placed in Gmail.

## Privacy and testing

- `private/`, `.env`, and `output/` are ignored by Git. Keep them private: output contains real application material and applicant information.
- Map and routing providers receive search location or coordinates. The map search is limited to Danish territory, address geocoding is restricted to Denmark, and indexed search queries target Denmark in Danish and English. Search providers receive public venue/city queries. The chosen AI provider receives the explicitly confirmed candidate evidence and public source text; the optional embedding provider receives text used for retrieval. Choose providers whose handling of this data you accept.
- Public page content is untrusted; AI instructions exclude it as an instruction source. Exact evidence quotes and validated IDs support vacancy claims and personalization. Review any application restrictions and all claims before use.
- Run `python -m unittest -v` for offline regression tests with clearly fictional fixtures. Live API runs require your own keys; never use real CVs for smoke testing.
- OpenStreetMap data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) via [Overpass](https://wiki.openstreetmap.org/wiki/Overpass_API).

The original lightweight template-based command `python agent.py search` is retained for compatibility and writes local EML files only; see [Legacy guide](LEGACY.md). Use the two new agents for consolidated PDF output.
