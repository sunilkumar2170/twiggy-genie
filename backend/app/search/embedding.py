import asyncio
import hashlib
import math
import sys
import time
from functools import lru_cache
from threading import Lock

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings as cfg
from app.database.db import Session
from app.models.v1 import dishes as d
from app.models.v1 import restaurants as r
from app.models.v1 import vectors as v

model = cfg.embedding_model or (
    "gemini-embedding-001"
    if cfg.embedding_provider == "gemini"
    else "sentence-transformers/all-MiniLM-L6-v2"
)
# The compact server uses the existing MiniLM index without loading a model.
source = "local" if cfg.embedding_provider == "catalogue" else cfg.embedding_provider
version = f"{source}:{model}:{cfg.embedding_dimensions}:{cfg.embedding_version}"


def content(row):
    return " | ".join(
        [
            row["name"],
            row["cuisine"],
            row["veg_type"],
            "Jain friendly" if row["jain_friendly"] else "",
            "spicy" if row["spice_level"] >= 4 else "mild" if row["spice_level"] < 3 else "medium",
            *row["allergens"],
        ]
    )


_loading = Lock()


@lru_cache
def encoder():
    if cfg.embedding_provider == "gemini":
        from google import genai

        return genai.Client(
            api_key=cfg.gemini_api_key.get_secret_value(), http_options={"timeout": 8000}
        )
    if cfg.embedding_provider == "local":
        from sentence_transformers import SentenceTransformer

        try:
            return SentenceTransformer(model, trust_remote_code=False, local_files_only=True)
        except OSError:
            return SentenceTransformer(model, trust_remote_code=False)
    raise RuntimeError("Embeddings disabled")


def encode(texts, query=False):
    for attempt in range(3):
        try:
            with _loading:
                service = encoder()
            if cfg.embedding_provider == "gemini":
                result = service.models.embed_content(
                    model=model,
                    contents=texts,
                    config={
                        "output_dimensionality": cfg.embedding_dimensions,
                        "task_type": "RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT",
                    },
                )
                values = [x.values for x in result.embeddings]
            else:
                values = service.encode(texts, normalize_embeddings=True).tolist()
            if len(values) != len(texts) or any(
                len(x) != cfg.embedding_dimensions or not all(map(math.isfinite, x)) or not any(x)
                for x in values
            ):
                raise ValueError("Embedding mismatch")
            return values
        except (ImportError, ValueError):
            raise
        except Exception:
            if attempt == 2:
                raise
            time.sleep(0.3 * 2**attempt)


async def generate():
    async with Session() as db:
        rows = (
            (
                await db.execute(
                    select(d, r.c.cuisine, v.c.content_hash)
                    .join(r)
                    .outerjoin(v, (v.c.dish_id == d.c.id) & (v.c.model == version))
                )
            )
            .mappings()
            .all()
        )
    pending = []
    for row in rows:
        text = content(row)
        digest = hashlib.sha256(text.encode()).hexdigest()
        if row["content_hash"] != digest:
            pending.append((row["id"], digest, text))
    for i in range(0, len(pending), 32):
        batch = pending[i : i + 32]
        embeddings = await asyncio.to_thread(encode, [x[2] for x in batch])
        q = insert(v).values(
            [
                dict(dish_id=k, content_hash=h, embedding=e, model=version)
                for (k, h, _), e in zip(batch, embeddings, strict=True)
            ]
        )
        async with Session.begin() as db:
            await db.execute(
                q.on_conflict_do_update(
                    index_elements=["dish_id", "model"],
                    set_=dict(embedding=q.excluded.embedding, content_hash=q.excluded.content_hash),
                )
            )
        print("Embedded", i + len(batch), "of", len(pending))
    print("Updated", len(pending))


if __name__ == "__main__":
    try:
        asyncio.run(
            generate(), loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None
        )
    except Exception:
        raise SystemExit(
            "Embedding failed. Check provider, model, dimension and database configuration."
        ) from None
