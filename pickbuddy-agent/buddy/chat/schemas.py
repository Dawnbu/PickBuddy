from typing import Literal

from pydantic import Field, model_validator

from buddy.community import posts as community
from buddy.core.schemas import Body
from buddy.shopping import requirements


class Message(Body):
    text: str = Field("", max_length=1500)
    request_id: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=0)
    reply_to: str | None = None
    target: str | None = None
    kind: Literal[
        "message", "reply", "replace", "skip", "edit_needs", "edit", "regenerate"
    ] = "message"
    article: community.Reference | None = None
    ignore_memory: bool | None = None
    allow_search: bool | None = None
    selection: int | None = Field(None, ge=0)
    changes: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_kind(self):
        if (self.kind in {"edit", "regenerate"}) != bool(self.target):
            raise ValueError()
        if self.target and (self.article or self.ignore_memory is not None):
            raise ValueError()
        if (self.kind in {"reply", "skip"}) != bool(self.reply_to):
            raise ValueError()
        if self.kind == "edit_needs":
            if not self.changes or self.text:
                raise ValueError()
            requirements.Needs.model_validate(self.changes, strict=True)
            if any(isinstance(x, str) and not x.strip() for x in self.changes.values()):
                raise ValueError()
        elif self.changes or (
            bool(self.text.strip()) == (self.kind in {"skip", "regenerate"})
        ):
            raise ValueError()
        return self


class Stop(Body):
    version: int = Field(ge=0)
