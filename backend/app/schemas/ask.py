"""Ask Match contracts; LLM integration is future work."""

from pydantic import BaseModel, ConfigDict, Field


class AskRequest(BaseModel):
    """POST ask-match body: {"question": "..."}."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=500)


class AskResponse(BaseModel):
    """Ask Match response: {"answer": "..."}."""

    answer: str = Field(min_length=1)
