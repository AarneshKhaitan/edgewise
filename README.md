# EDGEWISE

Multi-Agent Market Mispricing Detection & Analytics Engine — SC3040 Advanced Software Engineering, AY2026/27 Semester 1.

EDGEWISE ingests live odds/prices from multiple public markets, detects statistically significant cross-venue discrepancies, and uses a multi-agent pipeline to produce an evidence-backed explanation for each one. It is a research and analytics tool only: it does not place trades or give personalised betting recommendations.

## Team

| Name | Role |
| --- | --- |
| Aditi Vasudevan | Project Manager |
| Goh Jie Rong, Sean | QA Manager / QA Engineer |
| Khaitan Aarnesh | Lead Developer |
| Ang Jun Hoa | Back-end Developer |
| Bernard Iskandar | Front-end Developer |
| Kelvin Lek Teng Chee | Release Engineer / Manager |

## Repository structure

```
.
├── README.md
├── docs/
│   ├── lab1/        Lab 1 deliverables: proposal, use case model, minutes, backlog
│   ├── lab2/        Lab 2 deliverables: SRS, Quality Plan, minutes, backlog
│   ├── lab3/        Lab 3 deliverables: Project Plan, Risk Management Plan, minutes, backlog
│   ├── lab4/        Lab 4 deliverables: Configuration Management, Change Management and Release Plans, minutes, backlog
│   ├── lab5/        Lab 5 deliverables: Test Plan, test cases, coverage report, minutes, final backlog
│   ├── quality/     Review minutes, decision log, defect and risk records
│   ├── design/      Architecture and data design
│   ├── testing/     Traceability matrix, test and CI reports
│   └── releases/    Release notes, release manifests, deploy/rollback/restore runbook
├── src/
│   ├── backend/     Python: ingestion, detection, explanation pipeline, APIs
│   └── frontend/    React dashboard
└── tests/           Tests that span more than one component
```

### Where files go

- A document submitted for a lab goes in that lab's folder (`docs/labN/`). Each lab folder holds that lab's meeting minutes and backlog snapshot.
- Working records that are updated throughout the semester go in `docs/quality/`, `docs/design/`, `docs/testing/` or `docs/releases/`, as set out in section 4.2 of the Quality Plan.
- Code goes under `src/`. Nothing is committed to the repository root except `README.md` and repository configuration files.

### File naming

Documents are named `EDGEWISE_<Document>_v<version>.<ext>`, for example `EDGEWISE_SRS_v1.8.docx`. Per-lab records are named `EDGEWISE_Lab<N>_<Document>.<ext>`. File names do not include author names or spaces.

### What must never be committed

- `graphify-out/` and any other Graphify-generated file. It holds full copies of submitted documents and is ignored in `.gitignore`; do not force-add it.
- Secrets: `.env` files, API keys, tokens and credentials. Only `.env.example`, with empty values, is committed.
- Provider data obtained under paid or restricted terms.
- Build and environment output: `.venv/`, `node_modules/`, `dist/` and `__pycache__/`.

Stage specific paths with `git add <path>`; do not use `git add -A` or `git add .`.
