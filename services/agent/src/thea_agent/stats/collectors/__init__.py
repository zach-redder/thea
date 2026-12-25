"""One idempotent collector per account, run by the scheduler, writing a number per day to stats.metrics."""

from thea_agent.stats.collectors.calendar import CalendarLoad
from thea_agent.stats.collectors.garmin import GarminNumbers
from thea_agent.stats.collectors.github import GitHubActivity

__all__ = ["CalendarLoad", "GarminNumbers", "GitHubActivity"]
