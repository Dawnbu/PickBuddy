"""All providers return CNY cents and a validated link for the exact channel SKU."""

from dataclasses import dataclass
from typing import ClassVar, Protocol


@dataclass(frozen=True)
class Offer:
    sku: str
    title: str
    spec: str
    seller: str
    cents: int
    url: str


class ProductSource(Protocol):
    platform: str
    label: str
    provider: str
    credential: str
    endpoints: ClassVar[dict[str, str]]

    def identify(self, text: str) -> str | None: ...
    async def search(self, keyword: str) -> list[Offer]: ...
    async def detail(self, sku: str) -> Offer | None: ...
