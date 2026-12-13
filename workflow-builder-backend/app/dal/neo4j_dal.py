"""Data access layer for Neo4j graph database operations."""

import os
import time
from typing import Any, Optional

from neo4j import AsyncGraphDatabase, AsyncDriver

from app.utils.logger import get_logger

logger = get_logger(__name__)

_driver: Optional[AsyncDriver] = None

NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")


def get_database_name() -> str:
    """Return the Neo4j database name. Community Edition only supports 'neo4j'."""
    return NEO4J_DATABASE


def _get_uri() -> str:
    return os.getenv("NEO4J_URI", "bolt://neo4j:7687")


def _get_auth() -> tuple[str, str]:
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "changeme")
    return user, password


async def get_driver() -> AsyncDriver:
    global _driver
    if _driver is None:
        _driver = AsyncGraphDatabase.driver(_get_uri(), auth=_get_auth())
    return _driver


async def close_driver() -> None:
    global _driver
    if _driver is not None:
        await _driver.close()
        _driver = None


async def ensure_constraints(database: str = "neo4j") -> None:
    """Create uniqueness constraint for entity nodes if not exists."""
    logger.info("Ensuring Neo4j constraints on database '%s'", database)
    driver = await get_driver()
    async with driver.session(database=database) as session:
        await session.run(
            "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE"
        )
        await session.run(
            "CREATE INDEX store_id_index IF NOT EXISTS FOR (n:__Entity__) ON (n.store_id)"
        )


async def insert_triples(
    triples: list[dict[str, Any]],
    database: str = "neo4j",
    store_id: str | None = None,
) -> int:
    """Insert a batch of (subject, predicate, object) triples.

    Each triple dict should have keys: subject, subject_type, predicate,
    object, object_type, and optionally metadata.
    """
    driver = await get_driver()
    count = 0
    async with driver.session(database=database) as session:
        for triple in triples:
            subj = triple["subject"]
            subj_type = triple.get("subject_type", "Entity")
            pred = triple["predicate"]
            obj = triple["object"]
            obj_type = triple.get("object_type", "Entity")
            metadata = triple.get("metadata", {})

            set_store = "SET a.store_id = $sid, b.store_id = $sid " if store_id else ""
            query = (
                f"MERGE (a:`{subj_type}` {{name: $subj}}) "
                f"MERGE (b:`{obj_type}` {{name: $obj}}) "
                f"MERGE (a)-[r:`{pred}`]->(b) "
                f"{set_store}"
                "SET r += $metadata"
            )
            await session.run(
                query,
                subj=subj,
                obj=obj,
                metadata=metadata,
                sid=store_id or "",
            )
            count += 1
    logger.info("Inserted %d triples into database '%s'", count, database)
    return count


async def query_subgraph(
    query_text: str,
    database: str = "neo4j",
    limit: int = 20,
    store_id: str | None = None,
) -> list[dict[str, Any]]:
    """Find nodes matching query_text and return their local subgraph."""
    logger.info(
        "query_subgraph: query_len=%d db=%s limit=%d store_id=%s",
        len(query_text), database, limit, store_id,
    )
    t_start = time.monotonic()
    driver = await get_driver()
    results: list[dict[str, Any]] = []
    async with driver.session(database=database) as session:
        store_filter = "AND n.store_id = $store_id " if store_id else ""
        neighbor_filter = "WHERE m.store_id = $store_id " if store_id else ""
        cypher = (
            f"MATCH (n) WHERE toLower(n.name) CONTAINS toLower($search_text) "
            f"{store_filter}"
            f"OPTIONAL MATCH (n)-[r]-(m) {neighbor_filter}"
            "RETURN n.name AS source, labels(n) AS source_labels, "
            "type(r) AS relationship, m.name AS target, labels(m) AS target_labels "
            "LIMIT $limit"
        )
        result = await session.run(
            cypher, search_text=query_text, limit=limit, store_id=store_id or "",
        )
        records = await result.data()
        for record in records:
            results.append({
                "source": record.get("source"),
                "source_type": record.get("source_labels", [None])[0],
                "relationship": record.get("relationship"),
                "target": record.get("target"),
                "target_type": record.get("target_labels", [None])[0],
            })
    elapsed = time.monotonic() - t_start
    logger.info(
        "query_subgraph: query_len=%d -> %d results in %.2fs",
        len(query_text), len(results), elapsed,
    )
    return results


async def get_graph_sample(
    database: str = "neo4j",
    limit: int = 200,
    store_id: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Return a sample of the graph for visualization."""
    logger.info("get_graph_sample: db=%s limit=%d store_id=%s", database, limit, store_id)
    t_start = time.monotonic()
    driver = await get_driver()
    nodes_map: dict[str, dict[str, Any]] = {}
    links: list[dict[str, Any]] = []

    async with driver.session(database=database) as session:
        where_clause = "WHERE n.store_id = $store_id AND m.store_id = $store_id " if store_id else ""
        cypher = (
            f"MATCH (n)-[r]->(m) {where_clause}"
            "RETURN n.name AS source, labels(n) AS source_labels, "
            "type(r) AS rel_type, m.name AS target, labels(m) AS target_labels "
            "LIMIT $limit"
        )
        result = await session.run(cypher, limit=limit, store_id=store_id or "")
        records = await result.data()

        for record in records:
            src_name = record.get("source", "")
            tgt_name = record.get("target", "")
            src_labels = record.get("source_labels", [])
            tgt_labels = record.get("target_labels", [])

            if src_name and src_name not in nodes_map:
                nodes_map[src_name] = {
                    "id": src_name,
                    "label": src_name,
                    "type": src_labels[0] if src_labels else "Entity",
                }
            if tgt_name and tgt_name not in nodes_map:
                nodes_map[tgt_name] = {
                    "id": tgt_name,
                    "label": tgt_name,
                    "type": tgt_labels[0] if tgt_labels else "Entity",
                }

            if src_name and tgt_name:
                links.append({
                    "source": src_name,
                    "target": tgt_name,
                    "label": record.get("rel_type", ""),
                })

    elapsed = time.monotonic() - t_start
    logger.info(
        "get_graph_sample: db=%s -> %d nodes, %d links in %.2fs",
        database, len(nodes_map), len(links), elapsed,
    )
    return {"nodes": list(nodes_map.values()), "links": links}


async def clear_database(database: str = "neo4j") -> None:
    """Delete all nodes and relationships in the given database."""
    driver = await get_driver()
    async with driver.session(database=database) as session:
        await session.run("MATCH (n) DETACH DELETE n")
    logger.info("Cleared all data from database '%s'", database)


async def clear_store_data(store_id: str, database: str = "neo4j") -> None:
    """Delete only nodes and relationships belonging to a specific store."""
    driver = await get_driver()
    async with driver.session(database=database) as session:
        await session.run(
            "MATCH (n {store_id: $store_id}) DETACH DELETE n",
            store_id=store_id,
        )
    logger.info("Cleared data for store '%s' from database '%s'", store_id, database)


async def tag_untagged_nodes(store_id: str, database: str = "neo4j") -> int:
    """Tag all nodes that have no store_id with the given store_id.

    Intended to be called right after LlamaIndex finishes building the
    graph so that newly created nodes are claimed by the current store.
    """
    driver = await get_driver()
    async with driver.session(database=database) as session:
        result = await session.run(
            "MATCH (n) WHERE n.store_id IS NULL "
            "SET n.store_id = $store_id "
            "RETURN count(n) AS tagged",
            store_id=store_id,
        )
        record = await result.single()
        tagged = record["tagged"] if record else 0
    logger.info(
        "Tagged %d untagged nodes with store_id='%s' in database '%s'",
        tagged, store_id, database,
    )
    return tagged


async def get_triple_count(
    database: str = "neo4j",
    store_id: str | None = None,
) -> int:
    """Return the number of relationships in the database, optionally filtered by store."""
    driver = await get_driver()
    async with driver.session(database=database) as session:
        if store_id:
            result = await session.run(
                "MATCH (n {store_id: $store_id})-[r]->() RETURN count(r) AS cnt",
                store_id=store_id,
            )
        else:
            result = await session.run("MATCH ()-[r]->() RETURN count(r) AS cnt")
        record = await result.single()
        count = record["cnt"] if record else 0
    logger.info("get_triple_count: db=%s store_id=%s -> %d triples", database, store_id, count)
    return count
