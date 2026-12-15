"""Provider built-in web search/fetch. Nothing runs client-side: the provider executes the
tools and returns the pages it used, which the agent records as SourceRecords."""

from co_scientist.literature import BUILTIN_TOOLS

__all__ = ["BUILTIN_TOOLS"]
