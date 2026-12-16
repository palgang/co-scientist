from pydantic import BaseModel

from co_scientist.providers.structured import strict_schema


class _Draft(BaseModel):
    title: str
    format: str
    summary: str


def test_property_names_that_match_dropped_keywords_survive() -> None:
    schema = strict_schema(_Draft)
    assert set(schema["properties"]) == {"title", "format", "summary"}
    assert schema["required"] == ["title", "format", "summary"]
    assert "title" not in schema  # pydantic's own title metadata is still dropped
