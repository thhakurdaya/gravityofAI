"""Starter company boards for JobSearchAI.

Every board below was live-probed through its public JSON endpoint when this app was built
(Greenhouse / Ashby / Lever / Workable / Recruitee — no HTML scraping, no login). Public job
boards change over time: if one starts returning 404 it is simply marked "error" on the next
scan and does not stop the rest. Re-check the whole list any time with:

    python run.py discover
    python run.py discover --add --only-missing

Companies are added only when the database has no companies yet (see pipeline.seed_if_empty),
or when you explicitly run `discover --add`. You can pause, edit or delete any of them in the
dashboard's Companies tab, or add your own with `python run.py add-company --url <careers-url>`.
"""

from __future__ import annotations

from typing import Any

from .sources import board_url

# (name, ats, slug, domain, tier, notes)
_RAW: list[tuple[str, str, str, str, str, str]] = [
    # ------------------------------------------------------------------ India-focused boards
    ("Paytm", "lever", "paytm", "paytm.com", "Indian Public Tech", "Fintech & payments — large India product org"),
    ("Meesho", "lever", "meesho", "meesho.com", "Indian Unicorn", "E-commerce — Bengaluru product roles"),
    ("Zeta", "lever", "zeta", "zeta.tech", "Indian Unicorn", "Banking tech SaaS — Bengaluru"),
    ("Mindtickle", "lever", "mindtickle", "mindtickle.com", "Mid-Size Global", "Sales readiness SaaS — Pune/Bengaluru"),
    ("CRED", "lever", "cred", "cred.club", "Indian Unicorn", "Consumer fintech — Bengaluru"),
    ("Fi (Epifi)", "lever", "fi", "fi.money", "Indian Unicorn", "Neobanking — Bengaluru"),
    ("InMobi / Glance", "greenhouse", "inmobi", "inmobi.com", "Indian Unicorn", "AdTech & consumer AI — Bengaluru"),
    ("Zenoti", "greenhouse", "zenoti", "zenoti.com", "Mid-Size Global", "Vertical SaaS — Hyderabad"),
    ("HighRadius", "greenhouse", "highradius", "highradius.com", "Mid-Size Global", "Autonomous finance SaaS — Hyderabad"),
    ("Groww", "greenhouse", "groww", "groww.in", "Indian Unicorn", "WealthTech — Bengaluru"),
    ("Slice", "greenhouse", "slice", "sliceit.com", "Indian Unicorn", "Consumer fintech — Bengaluru"),
    ("Sarvam AI", "ashby", "sarvam", "sarvam.ai", "AI-Native Startup", "Sovereign & enterprise AI — Bengaluru"),
    ("SpotDraft", "ashby", "spotdraft", "spotdraft.com", "AI-Native Startup", "Contract lifecycle AI — Bengaluru"),
    ("Navi", "ashby", "navi", "navi.com", "Indian Unicorn", "Fintech — Bengaluru"),
    ("Atlan", "ashby", "atlan", "atlan.com", "AI-Native Startup", "Data catalog & governance — India/US remote"),
    ("Okta", "greenhouse", "okta", "okta.com", "Large Global", "Identity & security — India roles"),
    ("Fivetran", "greenhouse", "fivetran", "fivetran.com", "Mid-Size Global", "Data integration — Bengaluru hub"),
    ("Rubrik", "greenhouse", "rubrik", "rubrik.com", "Mid-Size Global", "Data security & cloud — Bangalore"),
    ("Zscaler", "greenhouse", "zscaler", "zscaler.com", "Large Global", "Cloud security — Bangalore"),
    ("Netskope", "greenhouse", "netskope", "netskope.com", "Mid-Size Global", "Cloud security — Bengaluru"),
    # ------------------------------------------------------------------ Frontier AI / AI-native
    ("OpenAI", "ashby", "openai", "openai.com", "Frontier AI", "Frontier AI & platforms"),
    ("Anthropic", "greenhouse", "anthropic", "anthropic.com", "Frontier AI", "Frontier AI & enterprise"),
    ("Perplexity", "ashby", "perplexity", "perplexity.ai", "AI-Native Startup", "AI answer engine"),
    ("Harvey", "ashby", "harvey", "harvey.ai", "AI-Native Startup", "Legal AI"),
    ("Decagon", "ashby", "decagon", "decagon.ai", "AI-Native Startup", "Customer-service AI agents"),
    ("Sierra", "ashby", "sierra", "sierra.ai", "AI-Native Startup", "Conversational AI agents"),
    ("ElevenLabs", "ashby", "elevenlabs", "elevenlabs.io", "AI-Native Startup", "Voice AI"),
    ("LangChain", "ashby", "langchain", "langchain.com", "AI-Native Startup", "Agentic AI / LLM tooling"),
    ("Composio", "ashby", "composio", "composio.dev", "AI-Native Startup", "Agentic AI tooling"),
    ("Pinecone", "ashby", "pinecone", "pinecone.io", "AI-Native Startup", "Vector database"),
    ("Modal", "ashby", "modal", "modal.com", "AI-Native Startup", "AI compute platform"),
    ("Baseten", "ashby", "baseten", "baseten.co", "AI-Native Startup", "AI inference platform"),
    ("Suno", "ashby", "suno", "suno.com", "AI-Native Startup", "Generative audio"),
    ("Synthesia", "ashby", "synthesia", "synthesia.io", "AI-Native Startup", "AI video"),
    ("Lovable", "ashby", "lovable", "lovable.dev", "AI-Native Startup", "AI app builder"),
    ("Replit", "ashby", "replit", "replit.com", "AI-Native Startup", "AI coding platform"),
    ("Gamma", "ashby", "gamma", "gamma.app", "AI-Native Startup", "AI presentations"),
    ("Dune", "ashby", "dune", "dune.com", "Small / Remote-First", "Crypto data & analytics"),
    # ------------------------------------------------------------------ Global SaaS / data / fintech
    ("Stripe", "greenhouse", "stripe", "stripe.com", "Large Global", "Fintech & payments — largest PM board we track"),
    ("Databricks", "greenhouse", "databricks", "databricks.com", "Large Global", "Data & AI platform — strong India presence"),
    ("Twilio", "greenhouse", "twilio", "twilio.com", "Large Global", "Cloud communications"),
    ("GitLab", "greenhouse", "gitlab", "gitlab.com", "Global Remote-First", "DevSecOps — all-remote"),
    ("MongoDB", "greenhouse", "mongodb", "mongodb.com", "Large Global", "Developer data platform"),
    ("Elastic", "greenhouse", "elastic", "elastic.co", "Large Global", "Search & AI data"),
    ("Cloudflare", "greenhouse", "cloudflare", "cloudflare.com", "Large Global", "Edge cloud & security"),
    ("Datadog", "greenhouse", "datadog", "datadoghq.com", "Large Global", "Observability & cloud"),
    ("Vercel", "greenhouse", "vercel", "vercel.com", "Mid-Size / Remote-First", "Frontend & AI cloud"),
    ("Figma", "greenhouse", "figma", "figma.com", "Mid-Size Global", "Design & collaboration"),
    ("Airbnb", "greenhouse", "airbnb", "airbnb.com", "Large Global", "Travel marketplace"),
    ("DoorDash", "greenhouse", "doordashusa", "doordash.com", "Large Global", "Delivery & commerce"),
    ("Reddit", "greenhouse", "reddit", "reddit.com", "Mid-Size Global", "Social & communities"),
    ("Pinterest", "greenhouse", "pinterest", "pinterest.com", "Large Global", "Visual discovery"),
    ("Coinbase", "greenhouse", "coinbase", "coinbase.com", "Mid-Size Global", "Crypto & fintech"),
    ("Dropbox", "greenhouse", "dropbox", "dropbox.com", "Mid-Size Global", "Cloud content platform"),
    ("Instacart", "greenhouse", "instacart", "instacart.com", "Mid-Size Global", "Grocery & retail tech"),
    ("Samsara", "greenhouse", "samsara", "samsara.com", "Mid-Size Global", "Connected operations / IoT"),
    ("Grafana Labs", "greenhouse", "grafanalabs", "grafana.com", "Mid-Size Global", "Observability — remote-first"),
    ("Affirm", "greenhouse", "affirm", "affirm.com", "Mid-Size Global", "Fintech / BNPL"),
    ("Mercury", "greenhouse", "mercury", "mercury.com", "Mid-Size Global", "Business banking fintech"),
    ("FourKites", "greenhouse", "fourkites", "fourkites.com", "Mid-Size Global", "Supply chain visibility"),
    ("Asana", "greenhouse", "asana", "asana.com", "Mid-Size Global", "Work management"),
    ("Airtable", "greenhouse", "airtable", "airtable.com", "Mid-Size Global", "Low-code database"),
    ("Supabase", "ashby", "supabase", "supabase.com", "Small / Remote-First", "Open-source Postgres platform — remote"),
    ("PostHog", "ashby", "posthog", "posthog.com", "Small / Remote-First", "Product analytics & dev tools"),
    ("Notion", "ashby", "notion", "notion.so", "Mid-Size Global", "Productivity & AI workspace"),
    ("Linear", "ashby", "linear", "linear.app", "Small / Remote-First", "Issue tracking for product teams"),
    ("Vanta", "ashby", "vanta", "vanta.com", "Mid-Size Global", "Security & compliance automation"),
    ("Ramp", "ashby", "ramp", "ramp.com", "Mid-Size Global", "Spend management fintech"),
    ("Render", "ashby", "render", "render.com", "Small / Remote-First", "Cloud application platform"),
    ("Miro", "ashby", "miro", "miro.com", "Mid-Size Global", "Visual collaboration"),
    ("Airbyte", "ashby", "airbyte", "airbyte.com", "Small / Remote-First", "Open-source data integration"),
    ("Mintlify", "ashby", "mintlify", "mintlify.com", "Small / Remote-First", "Documentation platform"),
    ("Palantir", "lever", "palantir", "palantir.com", "Large Global", "Data & AI platforms for enterprises"),
    ("Wealthfront", "lever", "wealthfront", "wealthfront.com", "Mid-Size Global", "Wealth management fintech"),
    ("Gopuff", "lever", "gopuff", "gopuff.com", "Mid-Size Global", "Instant commerce"),
    ("Zopa", "lever", "zopa", "zopa.com", "Mid-Size Global", "Digital bank (UK)"),
    # ------------------------------------------------------------------ Recruitee public boards
    ("Channable", "recruitee", "channable", "channable.com", "Mid-Size Global", "Feed management / e-commerce automation (Recruitee)"),
    ("bunq", "recruitee", "bunq", "bunq.com", "Mid-Size Global", "Digital bank (Recruitee)"),
    ("Personio", "recruitee", "personio", "personio.com", "Mid-Size Global", "HR software (Recruitee)"),
]

SEED_COMPANIES: list[dict[str, Any]] = [
    {
        "name": name,
        "ats": ats,
        "slug": slug,
        "domain": domain,
        "careers_url": board_url(ats, slug),
        "tier": tier,
        "notes": notes,
        "active": 1,
    }
    for (name, ats, slug, domain, tier, notes) in _RAW
]

__all__ = ["SEED_COMPANIES"]
