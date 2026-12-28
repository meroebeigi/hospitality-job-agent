# Warehouse & Vikar Job Agent

An independent sector-specific agent using the same [RAG architecture](RAG_ARCHITECTURE.md) as Hospitality. It searches for local warehouses, warehouse assistants, temporary warehouse assignments, and stockroom/fulfilment roles even when the employer has not publicly advertised a vacancy.

## Employer and role coverage

| Employer type | Typical opportunities |
| --- | --- |
| Online shops and e-commerce warehouses | Order picking, packing, fulfilment, returns and dispatch |
| Retail distribution centres, supermarkets and big shops | Stockroom, replenishment, inventory, receiving |
| Wholesalers, merchandise distributors and logistics companies | Warehouse assistants, goods handling, logistics and stock control |
| Vikar and staffing agencies | Temporary shifts, part-time and longer warehouse placements |

Named map warehouse buildings, logistics sites, large retailers and recruitment agencies are discovery candidates. A retail store or corporate office is not proof of a warehouse; the research layer assesses relevance based on public evidence. An independent regional public web search helps find online shop/distribution sites missing from maps. Unadvertised companies may receive a speculative email draft.

The job agent is Denmark-specific, with **30 applicable public job-platform routes** from the [Danish registry](DENMARK_SOURCES.md), including Jobnet, Jobindex, Workindenmark, EURES, 3F Jobportal, Indeed Denmark, Jooble, public LinkedIn Jobs and other national platforms, alongside staffing sources JKS, Moment, Randstad, Temply, FLAIR, VKAREN, Temp-Team, Actief Hartmanns, Norstaff, JobTeam and BECH Personale. Every applicable route is searched using Danish and English queries. These are discovery sources, not a guarantee of open or accessible jobs. Search terminology includes lager, lagermedarbejder, lagerassistent, pluk og pak, vikar, warehouse assistant, stockroom, logistics and fulfilment. The map search and address geocoding are restricted to Denmark.

Each advertised placement must be tied to the actual worksite to confirm commute. An agency's office does not establish a client's work address. If an ad gives only a city/region, unresolved leads are reported separately; clearly local ads may be drafted with worksite/commute unconfirmed. Never claim that these are within the commute threshold.

## Run

Follow the [shared setup](README.md#setup). Copy `examples/warehouse-candidate-profile.json` to `private/warehouse-profile.json` and add true candidate facts. Use genuine experience from retail, hospitality, engineering or other work to demonstrate accuracy, organization, pace, reliability and teamwork. Include actual language level, certifications and shift availability only when confirmed.

```bash
python warehouse.py run --address "Rådhuspladsen 1, Copenhagen, Denmark" --locality "Copenhagen" --radius-km 15 --max-minutes 45 --travel-mode TRANSIT --travel-mode BICYCLE --profile private/warehouse-profile.json --resume private/CV.pdf
```

Set `--coordinates` instead of address if preferred, list default platforms with `python warehouse.py sources`, override board domains with repeated `--board`, and adjust radius, commute, search language terms and application language as in the hospitality agent.

## Output

- `output/warehouse/email-drafts.pdf`: one PDF of personalized emails, in priority order, with recipient, subject, motivation body and source references. Manually copy the email and attach the original CV. No Gmail integration or automatic sending.
- `output/warehouse/application-tracker.xlsx`: ranked employers, worksite type, distance/commute, vacancy status, job type, shifts, evidence-backed requirements (including certificates), recipient and PDF draft number. Unresolved geographic leads and coverage issues are retained.
- `output/warehouse/rag.sqlite3`: private source and candidate retrieval index, with cached vectors when hybrid is configured.
- `output/warehouse/applications.json`: persistent private state, independent of hospitality data.

```bash
python warehouse.py status --id node-123 --status applied --note "Submitted manually"
```

The RAG pipeline retrieves validated employer facts and the most relevant confirmed candidate evidence, with a source and rank audit. The AI writes specific application emails for e-commerce, merchandise/retail, distribution, or agency placements using only confirmed candidate evidence and actual employer information. It must not invent forklift certificates, physical abilities, logistics experience, ERP/scanner skills, work authorization, availability or language skills. Required qualifications are recorded for manual review rather than silently claiming eligibility. If an employer requires a portal or CV registration, the agent marks the channel for manual review rather than submitting.

Run `python -m unittest -v` to validate both agents and their shared engine. All offline fixtures are fictional; live web, AI and route calls require your own configured credentials.
