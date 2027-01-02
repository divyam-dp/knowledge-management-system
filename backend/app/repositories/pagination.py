class PaginatedList(list):
    """List response carrying pagination metadata outside its JSON body."""

    def __init__(
        self,
        items: list[dict],
        *,
        has_more: bool,
        next_offset: int | None = None,
    ) -> None:
        super().__init__(items)
        self.has_more = has_more
        self.next_offset = next_offset


def build_page(
    items: list[dict],
    limit: int,
    offset: int,
    has_more: bool | None = None,
) -> PaginatedList:
    if has_more is None:
        has_more = len(items) > limit
    page_items = items[:limit]
    return PaginatedList(
        page_items,
        has_more=has_more,
        next_offset=offset + limit if has_more else None,
    )
