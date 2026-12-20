"""Resolve a free-text report request, then gather what the report says about its issuer."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from report.agents.intent import IntentAgent
from report.agents.tools import IssuerSearchTool
from report.errors import (
    AmbiguousIssuerException,
    IssuerNotFoundException,
    LLMUnavailableException,
    NotAReportRequestException,
)
from report.periods import plan_years
from report.repositories import IssuerRepository
from report.schemas import ResolvedRequest
from report.web_search.records import WebContext
from report.web_search.service import WebSearch


class ReportRequestService:
    """Bind report requests to stored issuers and fiscal years, and gather their content."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Keep the repository the resolution flow reads from."""
        self.repository = IssuerRepository(sessions)

    async def prepare(
        self, text: str, agent: IntentAgent, web_search: WebSearch
    ) -> tuple[ResolvedRequest, WebContext]:
        """Resolve the request, then gather web context about the issuer it names."""
        resolved = await self.resolve(text, agent)
        context = await web_search.gather(resolved.ticker, resolved.entity_name)
        return resolved, context

    async def resolve(self, text: str, agent: IntentAgent) -> ResolvedRequest:
        """Let the agent pick an issuer through the search tool, then plan its fiscal years."""
        # The session closes before the LLM call so a slow model never holds a connection.
        async with self.repository.sessions() as session:
            issuers = await self.repository.list_issuers(session)

        search = IssuerSearchTool(issuers)
        intent = await agent(text, search.tool)

        if intent.status == "not_a_report":
            raise NotAReportRequestException()
        if intent.status == "not_found":
            raise IssuerNotFoundException()
        if intent.status == "ambiguous":
            options = "; ".join(f"{c.ticker} — {c.entity_name}" for c in search.last)
            raise AmbiguousIssuerException(
                f"Several issuers match; name one of: {options}" if options else None
            )

        # Only a ticker the search actually showed may pass: the model must not invent one.
        chosen = search.seen.get(intent.ticker or "")
        if chosen is None:
            raise LLMUnavailableException(
                "The language model chose an issuer it never searched"
            )

        async with self.repository.sessions() as session:
            periods = await self.repository.filed_periods(session, chosen.ticker)

        plan = plan_years(intent, periods)
        return ResolvedRequest(
            ticker=chosen.ticker,
            entity_name=chosen.entity_name,
            fiscal_years=list(plan.fiscal_years),
            available_fiscal_years=list(plan.available),
            missing_fiscal_years=list(plan.missing),
            latest_interim=plan.latest_interim,
        )
