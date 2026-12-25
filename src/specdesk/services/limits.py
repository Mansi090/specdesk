from datetime import timedelta

from sqlalchemy import case, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from specdesk.models import Counter


async def count_up(session: AsyncSession, key: str, window: timedelta) -> int:
    """Add one to a counter that starts again after `window`, and return the new value.

    One statement, so two requests at the same moment cannot both read the old value. It commits,
    so that a request that fails later still counts.
    """
    fresh = {"count": 1, "expires_at": func.now() + window}
    expired = Counter.expires_at <= func.now()
    statement = (
        insert(Counter)
        .values(key=key, **fresh)
        .on_conflict_do_update(
            index_elements=[Counter.key],
            set_={
                "count": case((expired, 1), else_=Counter.count + 1),
                "expires_at": case((expired, fresh["expires_at"]), else_=Counter.expires_at),
            },
        )
        .returning(Counter.count)
    )
    count = (await session.execute(statement)).scalar_one()
    await session.commit()
    return count
