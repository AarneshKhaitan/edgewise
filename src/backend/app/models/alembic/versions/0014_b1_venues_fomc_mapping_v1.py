"""Seed the B1-approved venues and the G2-approved FOMC mapping version 1.

Revision ID: 0014_b1_venues_fomc_mapping_v1
Revises: 0013_empty_order_book_exclusion

Content, not structure: these rows are controlled decisions recorded in docs/quality/DECISIONS.md
(B1, G2/B2; 2026-10-11) and run as the owning role, so the application role still cannot write
them. Values are embedded literally from config/wave2/fomc-2026-10-mapping-v1.json (canonical JSON
SHA-256 3151ed02c1b7e81e917c2063fe60f493a92ca187599e26b611dfc142c84d22b8); only the three exact bracket pairs are mapped. Ambiguous pairs are not seeded.
"""

import sqlalchemy as sa
from alembic import op

revision = "0014_b1_venues_fomc_mapping_v1"
down_revision = "0013_empty_order_book_exclusion"
branch_labels = None
depends_on = None

MAPPING_VERSION = 1
MAPPING_SHA256 = "3151ed02c1b7e81e917c2063fe60f493a92ca187599e26b611dfc142c84d22b8"
B1_REFERENCE = "DECISIONS.md B1 (2026-10-11): Polymarket + Kalshi, FOMC exact pairs"
PROVIDERS = [
    ("polymarket", "Polymarket", "polymarket.com"),
    ("kalshi", "Kalshi", "kalshi.com"),
]
# Separate operators, hosts and settlement infrastructure: independent failure domains (B1).
VENUES = [
    ("polymarket", "polymarket", "Polymarket CLOB", "polymarket-clob"),
    ("kalshi", "kalshi", "Kalshi exchange", "kalshi-exchange"),
]
EVENTS = [
    {
        "slug": "fomc-2026-10-cut-25bps",
        "description": "FOMC decision announced 28 Oct 2026: Cut 25bps / 25 bps decrease (binary)",
        "scheduled_start": "2026-10-28T18:00:00Z",
        "settlement_basis": "FOMC post-meeting statement; change in the target range",
        "outcomes": [("yes", 0), ("no", 1)],
    },
    {
        "slug": "fomc-2026-10-hike-25bps",
        "description": "FOMC decision announced 28 Oct 2026: Hike 25bps / 25 bps increase (binary)",
        "scheduled_start": "2026-10-28T18:00:00Z",
        "settlement_basis": "FOMC post-meeting statement; change in the target range",
        "outcomes": [("yes", 0), ("no", 1)],
    },
    {
        "slug": "fomc-2026-10-hold",
        "description": "FOMC decision announced 28 Oct 2026: Fed maintains rate / No change (binary)",
        "scheduled_start": "2026-10-28T18:00:00Z",
        "settlement_basis": "FOMC post-meeting statement; change in the target range",
        "outcomes": [("yes", 0), ("no", 1)],
    },
]
PROVIDER_MARKETS = [
    {
        "venue": "kalshi",
        "provider_market_key": "KXFEDDECISION-26OCT-C25",
        "event_slug": "fomc-2026-10-cut-25bps",
        "outcome_map": [
            ("KXFEDDECISION-26OCT-C25:YES", "yes"),
            ("KXFEDDECISION-26OCT-C25:NO", "no"),
        ],
    },
    {
        "venue": "polymarket",
        "provider_market_key": "0x9cf563d7b55aa9aa876d5d7e55126347eee473f0ae56d799e325fdef2bf25297",
        "event_slug": "fomc-2026-10-cut-25bps",
        "outcome_map": [
            (
                "33268510350568915228897273528353467773422190590579607471427765079749830445947",
                "yes",
            ),
            (
                "110888499829195123034987289109543572302716575133123608254293945182185650232552",
                "no",
            ),
        ],
    },
    {
        "venue": "kalshi",
        "provider_market_key": "KXFEDDECISION-26OCT-H25",
        "event_slug": "fomc-2026-10-hike-25bps",
        "outcome_map": [
            ("KXFEDDECISION-26OCT-H25:YES", "yes"),
            ("KXFEDDECISION-26OCT-H25:NO", "no"),
        ],
    },
    {
        "venue": "polymarket",
        "provider_market_key": "0x12aa13b3da17ceae1b0a59b5d5b77121e91bb79b4bb0b52bf6543ed3f8d0953b",
        "event_slug": "fomc-2026-10-hike-25bps",
        "outcome_map": [
            (
                "55159722761418013044126414276680602270318000841690689684819994448621694923050",
                "yes",
            ),
            ("78632395083310670734315205502061249602319069653915932320155846460019107676757", "no"),
        ],
    },
    {
        "venue": "kalshi",
        "provider_market_key": "KXFEDDECISION-26OCT-H0",
        "event_slug": "fomc-2026-10-hold",
        "outcome_map": [("KXFEDDECISION-26OCT-H0:YES", "yes"), ("KXFEDDECISION-26OCT-H0:NO", "no")],
    },
    {
        "venue": "polymarket",
        "provider_market_key": "0xdf9bf27ee5757c55b44b8b9826ddc9ec3a8809aa3278634c45edbb7fc8f1a3e3",
        "event_slug": "fomc-2026-10-hold",
        "outcome_map": [
            (
                "111061902544814266207267295505639408607400625795891618462682726460921782993748",
                "yes",
            ),
            ("42038775866198212615491650114881818219665139981763207699110491615333273795415", "no"),
        ],
    },
]


def _run(sql: str, **params) -> None:
    op.execute(sa.text(sql).bindparams(**params))


def upgrade() -> None:
    for slug, name, domain in PROVIDERS:
        _run(
            "INSERT INTO providers (slug, display_name, domain) VALUES (:slug, :name, :domain)",
            slug=slug,
            name=name,
            domain=domain,
        )
    for provider, slug, name, failure_domain in VENUES:
        _run(
            "INSERT INTO venues (provider_id, slug, display_name, failure_domain, b1_reference, "
            "created_at) SELECT id, :slug, :name, :fd, :ref, now() FROM providers WHERE slug = :p",
            slug=slug,
            name=name,
            fd=failure_domain,
            ref=B1_REFERENCE,
            p=provider,
        )
    for event in EVENTS:
        _run(
            "INSERT INTO events (slug, description, scheduled_start, settlement_basis, created_at) "
            "VALUES (:slug, :description, CAST(:start AS timestamptz), :basis, now())",
            slug=event["slug"],
            description=event["description"],
            start=event["scheduled_start"],
            basis=event["settlement_basis"],
        )
        for outcome, ordinal in event["outcomes"]:
            _run(
                "INSERT INTO canonical_outcomes (event_id, slug, ordinal) "
                "SELECT id, :outcome, :ordinal FROM events WHERE slug = :event",
                outcome=outcome,
                ordinal=ordinal,
                event=event["slug"],
            )
    for market in PROVIDER_MARKETS:
        _run(
            "INSERT INTO provider_markets "
            "(venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "SELECT v.id, :key, e.id, :version, 'mapped' FROM venues v, events e "
            "WHERE v.slug = :venue AND e.slug = :event",
            key=market["provider_market_key"],
            version=MAPPING_VERSION,
            venue=market["venue"],
            event=market["event_slug"],
        )
        for outcome_key, outcome in market["outcome_map"]:
            _run(
                "INSERT INTO venue_outcome_map "
                "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, "
                "mapping_version) "
                "SELECT pm.id, :okey, co.id, e.id, :version "
                "FROM provider_markets pm JOIN venues v ON v.id = pm.venue_id "
                "JOIN events e ON e.id = pm.event_id "
                "JOIN canonical_outcomes co ON co.event_id = e.id AND co.slug = :outcome "
                "WHERE v.slug = :venue AND pm.provider_market_key = :key "
                "AND pm.mapping_version = :version",
                okey=outcome_key,
                version=MAPPING_VERSION,
                outcome=outcome,
                venue=market["venue"],
                key=market["provider_market_key"],
            )


def downgrade() -> None:
    # RESTRICT foreign keys refuse this once anything references the seed: decisions are not
    # silently unwound under captured data.
    keys = [market["provider_market_key"] for market in PROVIDER_MARKETS]
    slugs = [event["slug"] for event in EVENTS]
    _run(
        "DELETE FROM venue_outcome_map WHERE provider_market_id IN "
        "(SELECT id FROM provider_markets WHERE provider_market_key = ANY(:keys))",
        keys=keys,
    )
    _run("DELETE FROM provider_markets WHERE provider_market_key = ANY(:keys)", keys=keys)
    _run(
        "DELETE FROM canonical_outcomes WHERE event_id IN "
        "(SELECT id FROM events WHERE slug = ANY(:slugs))",
        slugs=slugs,
    )
    _run("DELETE FROM events WHERE slug = ANY(:slugs)", slugs=slugs)
    _run(
        "DELETE FROM venues WHERE slug = ANY(:slugs)",
        slugs=[venue[1] for venue in VENUES],
    )
    _run(
        "DELETE FROM providers WHERE slug = ANY(:slugs)",
        slugs=[provider[0] for provider in PROVIDERS],
    )
