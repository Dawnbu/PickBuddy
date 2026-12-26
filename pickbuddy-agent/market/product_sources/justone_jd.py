"""JustOneAPI JD adapter. Do not append a billable price lookup."""

import re
from typing import ClassVar

from buddy.agent.harness.guard import Policy
from buddy.shopping.sources.fetch import Stop
from buddy.shopping.sources.justoneapi import client, jd
from buddy.shopping.sources.planning import Task

from .base import Offer


class JustOneJD:
    policy = Policy(rate=4, concurrent=2, timeout=25)
    platform = "jd"
    label = "京东"
    provider = "JustOneAPI"
    credential = "JUSTONEAPI_TOKEN"
    endpoints: ClassVar[dict[str, str]] = {
        "search": "jd/search-item-list/v1",
        "detail": "jd/get-item-detail/v3",
    }

    def identify(self, text):
        match = re.search(
            r"(?:(?:https?://|(?<![\w.]))item\.jd\.com/|SKU\s*[:：]?\s*)(\d{6,16})(?!\d)",
            text,
            re.IGNORECASE,
        )
        return match[1] if match else None

    def _offer(self, row, sku=""):
        if not isinstance(row, dict):
            return None
        fact = jd.candidate(Task("Product Search", (self.label,), "", ()), row, sku=sku)
        if not fact:
            return None
        return Offer(
            fact["sku"],
            fact["title"],
            fact["excerpt"],
            fact["seller"],
            fact["api_cents"],
            fact["url"],
        )

    async def search(self, keyword):
        data = await client.request(
            self.endpoints["search"],
            lambda: None,
            policy=self.policy,
            keyword=keyword,
            page=1,
        )
        if not isinstance(data, dict) or not isinstance(data.get("products"), list):
            raise Stop("商品返回格式异常")
        return [offer for row in data["products"][:60] if (offer := self._offer(row))]

    async def detail(self, sku):
        row = await client.request(
            self.endpoints["detail"], lambda: None, policy=self.policy, itemId=sku
        )
        return self._offer(row, sku)
