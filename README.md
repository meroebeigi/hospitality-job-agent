# Hospitality Job Agent 2.0

A standalone Python agent for finding hospitality employers near a configurable address, discovering advertised jobs, and preparing individual, evidence-based application emails. Advertised vacancies come first, but **a venue does not need to be hiring publicly** to appear. The agent targets all relevant employers it can find, not a fixed top-25 or top-50 list.

## How it works

```text
Location + search preferences                Private CV + candidate evidence
          |                                               |
          v                                               |
 Maps / official sites / local job boards                  |
          |                                               |
 Venue and branch deduplication / commute filtering       |
          |                                               |
 Source-backed venue and vacancy research -----------------+
          |
 Rank by vacancy / preferences / distance
          |
 AI personalized English motivation emails + original CV
          |
 Excel review tracker + local unsent .eml drafts
          |
 Explicit human review -> Gmail drafts only (never send)
```

Search restaurants, cafés, bars, pubs, fast food, bakeries, hotels, guest accommodation, catering and mapped event venues. The independent job-board pass also tries to identify employers missing from maps. Unlocated board leads are reported rather than silently assumed nearby. Source coverage is finite and recorded; there is no guarantee of finding every real venue or advertised job.

## 1. Set up

- Install Python 3.10+ and run `python -m pip install -r requirements.txt`.
- Copy `.env.example` to `.env`. Do not commit credentials.
- Configure [Brave Search](https://api-dashboard.search.brave.com/documentation/services/web-search) and an OpenAI-compatible chat-completions API (model, key, optional endpoint). [Geoapify](https://myprojects.geoapify.com/) geocodes addresses and public worksite addresses. [Google Routes](https://developers.google.com/maps/documentation/routes/compute_route_directions) is needed only for a travel-time filter. These services may require billing and have usage limits. Search and AI calls scale with the number of venues and board pages; choose a small test area first. No additional paid calls are made until you explicitly run the agent.
- Create `private/` and put your original CV there. Copy `examples/candidate-profile.json` into `private/profile.json`. Replace placeholders with **your own confirmed facts** (CV, employment, transferable skills, service and event examples, languages, genuine motivations), set `confirmed` to true only after reviewing each fact. Update your preferred jobs and availability before a search. The AI receives these selected candidate facts, not the original CV or your home address.

## 2. Run the search

Example using a public landmark, not a real applicant's address:

```bash
python hospitality.py run --address "Rådhuspladsen 1, Copenhagen, Denmark" --locality "Copenhagen" --radius-km 10 --max-minutes 40 --travel-mode TRANSIT --travel-mode BICYCLE --profile private/profile.json --resume private/CV.pdf
```

- `--coordinates "55.6758,12.5690"` can replace `--address`. `--locality` is the public city/region used in queries; never put your private street address in that field.
- `--radius-km` is the map search boundary. `--max-minutes` further filters real routes. Set one or more modes (TRANSIT, BICYCLE, WALK, DRIVE), and optionally `--departure` with an RFC3339 timestamp for transit. A venue stays if at least one requested mode is within the limit. Missing routes are marked unknown and kept for manual review; an estimate is not substituted. Travel-time-only users should set a sufficiently broad radius as discovery boundary.
- Defaults are Denmark-oriented local job boards (`jobindex.dk`, `jobnet.dk`); replace via repeated `--board domain.example` options. Set multiple local-language hiring terms with `--search-term`. `--search-pages` (1–10) and `--pages-per-venue` control public search/page coverage and costs. Failed, inaccessible and capped searches are reported.
- Every mapped employer within the limits is considered, even if a vacancy cannot be confirmed. Distinct chain branches stay separate. Current, dated vacancies with source quotes rank first; explicitly advertised jobs with missing dates are separate; speculative applications never claim an opening. Expired ads are not treated as active. Candidate preferences are ranking factors, not hard filters.
- English is default; `--language` can override. Applications reflect the venue's actual concept and relevant confirmed experience. Sushi, fine dining, event work, customer interaction and improving Danish are examples of context, not fabricated background. Restricted AI-use rules block letter generation when detected. No AI output is treated as guaranteed factual; review quoted evidence and all instructions before applying.
- Original CV is attached unchanged. Missing recipient/portal-only application means an unaddressed local draft for review (nothing is guessed or sent).

## 3. Review the application tracker

Open `output/application-tracker.xlsx`. Tabs: Applications, Evidence, Coverage, Regional board search, Unresolved board leads and Outside commute. Each lead includes role/priority, route status, vacancy and contact evidence, draft file, draft ID and application status. `output/applications.json` is the private persistent source of truth; reruns refresh search results and don't overwrite already-uploaded or applied records. Review `output/drafts/*.eml`, recipient, branch, vacancy and requested application channel. Use the status command to update the tracker, not direct cell edits (Excel is regenerated).

```bash
python hospitality.py status --id node-123 --status applied --note "Submitted manually"
```

## 4. Create Gmail drafts, never send

Obtain a Gmail OAuth access token for your own Gmail account using the `https://www.googleapis.com/auth/gmail.compose` scope. Set `GMAIL_ACCESS_TOKEN` locally. See [Gmail's create-draft API guide](https://developers.google.com/workspace/gmail/api/guides/drafts). OAuth tokens expire; obtain a fresh one if necessary.

After reviewing every individual email (including the attached CV and recipient), select the approved IDs. You may approve a batch with repeated arguments.

```bash
python hospitality.py gmail-drafts --approve node-123 --approve way-456
# ONLY after reviewing every currently eligible draft:
python hospitality.py gmail-drafts --approve-all-reviewed
```

This invokes only Gmail's draft-create endpoint; no email is sent, and no application is submitted. The tracker stores confirmed draft IDs. If a timeout produces an uncertain upload, inspect Gmail before manually changing status back to needs_review; the software will not automatically retry uncertain uploads.

## Privacy and testing

- `private/`, `.env`, and `output/` are ignored by Git. Keep them private: output contains real applications and applicant information.
- Map and routing providers receive search location or coordinates. Search providers receive public venue/city queries. The chosen AI provider receives the explicitly confirmed candidate evidence and public source text; choose a provider whose handling of this data you accept. Gmail receives only reviewed drafts and attached CVs when the upload command is explicitly run.
- Public page content is untrusted; AI instructions exclude it as an instruction source. Only exact evidence quotes and validated IDs support vacancy claims and personalization. Review any application restrictions and all claims before use.
- Run `python -m unittest -v` for offline regression tests with clearly fictional fixtures. Live API smoke runs require your own keys; never use real CVs for tests.
- OpenStreetMap data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) via [Overpass](https://wiki.openstreetmap.org/wiki/Overpass_API).

The original lightweight template-based command `python agent.py search` is still available; see [Legacy guide](LEGACY.md).
