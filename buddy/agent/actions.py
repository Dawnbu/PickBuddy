from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["CALL_TOOL", "ASK_USER", "DELEGATE", "FINISH"]
    text: str = Field("", max_length=2000)
    tool: str = ""
    args: dict = Field(default_factory=dict)
    jobs: dict[str, str] = Field(default_factory=dict)
    mode: Literal["full", "product", "review"] = "full"
    needs: dict = Field(default_factory=dict)
    verify: bool = False
    memory_candidates: object | None = None
    decision: object | None = None
    refs: list[str] = Field(default_factory=list)
    recommend: list[str] = Field(default_factory=list)
