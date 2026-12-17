import argparse
import asyncio

from app.db.mongodb import (
    connect_to_mongodb,
    close_mongodb_connection,
)
from app.services.vector_search_service import semantic_search


async def main():
    parser = argparse.ArgumentParser(
        description="Run a permission-aware semantic search against KMS chunks.",
    )
    parser.add_argument(
        "query",
        nargs="?",
        default="How many days of leave do employees get?",
    )
    parser.add_argument(
        "--organization-id",
        default="qa-org-acme",
    )
    parser.add_argument(
        "--user-id",
        default="qa-user-member-a",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
    )
    args = parser.parse_args()

    try:
        await connect_to_mongodb()
        print("MongoDB connected successfully.")
        print(
            "Search context:",
            {
                "organization_id": args.organization_id,
                "user_id": args.user_id,
                "top_k": args.top_k,
            },
        )

        results = await semantic_search(
            query=args.query,
            organization_id=args.organization_id,
            user_id=args.user_id,
            top_k=args.top_k,
        )

        print("\nSEARCH RESULTS:")
        print(f"Total results: {len(results)}")

        for result in results:
            print({
                "document_id": result.get("document_id"),
                "document_name": result.get("document_name"),
                "chunk_index": result.get("chunk_index"),
                "score": result.get("score"),
                "content": result.get("content", "")[:300],
            })

    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(main())
