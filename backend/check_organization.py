#check_organization
import asyncio

from app.db.mongodb import (
    connect_to_mongodb,
    get_database,
    close_mongodb_connection,
)


async def main():
    await connect_to_mongodb()

    db = get_database()

    organizations = await db["organizations"].find(
        {},
        {"name": 1, "status": 1},
    ).to_list(length=100)

    for organization in organizations:
        print(organization)

    await close_mongodb_connection()


asyncio.run(main())