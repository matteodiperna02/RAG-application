"""Re-index a collection into the current schema, behind an alias, without calling OpenAI (ADR-0016).

    uv run python -m rag_application.backend.reindex [--collection docs] [--dry-run] [--keep-old] [--no-backup]
    uv run python -m rag_application.backend.reindex --quantize [--collection docs]

`--quantize` only turns on int8 quantization of the dense vectors, in place (ADR-0018): nothing is copied,
and searches keep working while Qdrant builds the quantized vectors. A copy made by the re-index below is
quantized already.

The app always uses the name in QDRANT_COLLECTION (`docs`). After the first re-index that name is an
alias of a physical collection `docs_v2`, then `docs_v3`, ... Each run:

1. creates the next physical collection with the current schema (dense + BM25, payload indexes);
2. copies every point: same ID, same payload, same dense vector (read from Qdrant, not recomputed),
   and a BM25 vector computed again from the payload text with the current encoder;
3. checks that both collections hold the same number of points (otherwise deletes the new one and stops);
4. switches the name to the new collection:
   - if the name is already an alias: one atomic alias update, then the old collection is deleted
     (kept with --keep-old);
   - if the name is still a physical collection (created before hybrid search): a snapshot of it is
     downloaded to qdrant_backups/ (skip with --no-backup), the collection is deleted and the alias is
     created in its place. Between these two calls, a few milliseconds, the name doesn't exist.

Stop the backend while it runs: points written to the old collection after the copy starts would be
missed, and step 3 would then stop the re-index.
"""

import argparse
import logging
import re
import sys
from pathlib import Path

import requests
from qdrant_client import QdrantClient
from qdrant_client.models import (
    CreateAlias,
    CreateAliasOperation,
    DeleteAlias,
    DeleteAliasOperation,
    PointStruct,
)

from rag_application.backend.sparse import encode_document
from rag_application.backend.vector_db import create_hybrid_collection, ensure_quantization, is_hybrid, is_quantized
from rag_application.config import DENSE_VECTOR, QDRANT_COLLECTION, QDRANT_URL, SPARSE_VECTOR

BATCH = 256  # points read and written per request
BACKUP_DIR = Path(__file__).resolve().parents[3] / "qdrant_backups"


def alias_target(client: QdrantClient, name: str) -> str | None:
    """The collection the alias `name` points to, or None if `name` isn't an alias."""
    for a in client.get_aliases().aliases:
        if a.alias_name == name:
            return a.collection_name
    return None


def next_version_name(client: QdrantClient, name: str) -> str:
    """`<name>_v<N>` with N one more than the highest existing version, at least 2 (v1 is the original)."""
    pattern = re.compile(rf"^{re.escape(name)}_v(\d+)$")
    versions = [int(m.group(1)) for c in client.get_collections().collections if (m := pattern.match(c.name))]
    return f"{name}_v{max(versions, default=1) + 1}"


def dense_size(client: QdrantClient, collection: str) -> int:
    """Size of the dense vectors of a collection, in either schema."""
    vectors = client.get_collection(collection).config.params.vectors
    return (vectors[DENSE_VECTOR] if isinstance(vectors, dict) else vectors).size


def _dense(vector) -> list[float]:
    """The dense vector of a point, whatever the schema it was stored with."""
    return vector[DENSE_VECTOR] if isinstance(vector, dict) else vector


def copy_points(client: QdrantClient, source: str, target: str, progress=None) -> int:
    copied, offset = 0, None
    while True:
        points, offset = client.scroll(source, limit=BATCH, offset=offset, with_payload=True, with_vectors=True)
        if points:
            client.upsert(
                target,
                points=[
                    PointStruct(
                        id=p.id,
                        vector={DENSE_VECTOR: _dense(p.vector), SPARSE_VECTOR: encode_document((p.payload or {}).get("text") or "")},
                        payload=p.payload,
                    )
                    for p in points
                ],
                wait=True,
            )
            copied += len(points)
            if progress:
                progress(copied)
        if offset is None:
            return copied


def download_snapshot(client: QdrantClient, url: str, collection: str, backup_dir: Path) -> Path:
    """Create a snapshot of the collection, save it locally, then remove it from the server.

    Qdrant writes snapshots inside its container (/qdrant/snapshots), which isn't in the mounted volume:
    the local copy is the backup. Restore it with Qdrant's snapshot upload API (docs/technologies/qdrant.md).
    """
    snapshot = client.create_snapshot(collection, wait=True)
    backup_dir.mkdir(parents=True, exist_ok=True)
    path = backup_dir / snapshot.name
    with requests.get(f"{url}/collections/{collection}/snapshots/{snapshot.name}", stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for block in r.iter_content(1 << 20):
                f.write(block)
    client.delete_snapshot(collection, snapshot.name, wait=True)
    return path


def reindex(
    client: QdrantClient,
    name: str,
    *,
    url: str = QDRANT_URL,
    dim: int | None = None,
    keep_old: bool = False,
    backup: bool = True,
    backup_dir: Path = BACKUP_DIR,
    progress=None,
) -> dict:
    """Re-index `name` (a collection or an alias) as described in the module docstring. Returns a summary.

    `dim`: size of the dense vectors; by default the source collection's, since they are copied as they are.
    """
    current = alias_target(client, name)
    source = current or name
    if not client.collection_exists(source):
        raise ValueError(f"nothing to re-index: {name!r} doesn't exist")
    target = next_version_name(client, name)
    before = client.count(source, exact=True).count

    create_hybrid_collection(client, target, dim or dense_size(client, source))
    try:
        copied = copy_points(client, source, target, progress)
        after = client.count(target, exact=True).count
        now = client.count(source, exact=True).count
        if not (copied == after == now == before):
            raise RuntimeError(
                f"point counts differ (source {before} -> {now}, copied {copied}, target {after}): "
                "was something written during the re-index? Nothing was switched."
            )
    except BaseException:
        client.delete_collection(target)
        raise

    summary = {"name": name, "source": source, "target": target, "points": after, "backup": None, "deleted": None}
    if current:
        client.update_collection_aliases(
            change_aliases_operations=[
                DeleteAliasOperation(delete_alias=DeleteAlias(alias_name=name)),
                CreateAliasOperation(create_alias=CreateAlias(collection_name=target, alias_name=name)),
            ]
        )
        if not keep_old:
            client.delete_collection(source)
            summary["deleted"] = source
    else:
        if backup:
            summary["backup"] = str(download_snapshot(client, url, source, backup_dir))
        client.delete_collection(source)  # a name can't be both a collection and an alias
        client.update_collection_aliases(
            change_aliases_operations=[CreateAliasOperation(create_alias=CreateAlias(collection_name=target, alias_name=name))]
        )
        summary["deleted"] = source
    return summary


def describe(client: QdrantClient, name: str) -> str:
    """One line on what `name` is now: alias or collection, schema, points."""
    target = alias_target(client, name)
    physical = target or name
    if not client.collection_exists(physical):
        return f"{name}: doesn't exist"
    info = client.get_collection(physical)
    kind = f"alias of {target}" if target else "collection"
    schema = "hybrid (dense + BM25)" if is_hybrid(info) else "dense only (created before hybrid search)"
    quantized = "int8-quantized" if is_quantized(info) else "not quantized"
    return f"{name}: {kind}, {schema}, {quantized}, {info.points_count} points"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag_application.backend.reindex", description=__doc__.split("\n\n")[0])
    parser.add_argument("--collection", default=QDRANT_COLLECTION, help="collection or alias to re-index (default: %(default)s)")
    parser.add_argument("--url", default=QDRANT_URL)
    parser.add_argument("--dry-run", action="store_true", help="only describe what would happen")
    parser.add_argument("--keep-old", action="store_true", help="keep the previous collection when switching an alias")
    parser.add_argument("--no-backup", action="store_true", help="don't download a snapshot before deleting a collection")
    parser.add_argument("--quantize", action="store_true", help="only turn on int8 quantization in place, copy nothing")
    args = parser.parse_args(argv)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    client = QdrantClient(url=args.url, timeout=60)
    try:
        print("Now:  " + describe(client, args.collection))
        if args.quantize:
            if args.dry_run:
                print("Would turn on int8 quantization in place.")
                return 0
            target = alias_target(client, args.collection) or args.collection
            changed = ensure_quantization(client, target)
            print(f"{'Quantization turned on for' if changed else 'Already quantized:'} {target}.")
            print("Now:  " + describe(client, args.collection))
            return 0
        if args.dry_run:
            print(f"Would copy into {next_version_name(client, args.collection)} and point {args.collection} at it.")
            return 0
        summary = reindex(
            client,
            args.collection,
            url=args.url,
            keep_old=args.keep_old,
            backup=not args.no_backup,
            progress=lambda n: print(f"  copied {n} points", file=sys.stderr),
        )
        print(f"Copied {summary['points']} points from {summary['source']} to {summary['target']}.")
        if summary["backup"]:
            print(f"Backup of {summary['source']}: {summary['backup']}")
        if summary["deleted"]:
            print(f"Deleted {summary['deleted']}.")
        print("Now:  " + describe(client, args.collection))
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
