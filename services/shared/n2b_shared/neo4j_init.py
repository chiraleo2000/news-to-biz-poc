from __future__ import annotations

import logging
from typing import LiteralString

from neo4j import GraphDatabase

from .config import get_settings

logger = logging.getLogger(__name__)

NEO4J_INIT_STATEMENTS: list[LiteralString] = [
    "CREATE CONSTRAINT actor_id IF NOT EXISTS FOR (n:Actor) REQUIRE n.canonical_id IS UNIQUE",
    "CREATE CONSTRAINT context_id IF NOT EXISTS FOR (n:Context) REQUIRE n.canonical_id IS UNIQUE",
    "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.canonical_id IS UNIQUE",
    (
        "CREATE VECTOR INDEX entity_embedding IF NOT EXISTS "
        "FOR (n:Entity) ON (n.embedding) "
        "OPTIONS {indexConfig: {`vector.dimensions`: 1024, `vector.similarity_function`: 'cosine'}}"
    ),
]


def get_neo4j_driver():
    s = get_settings()
    return GraphDatabase.driver(s.NEO4J_URI, auth=(s.NEO4J_USER, s.NEO4J_PASSWORD))


def init_neo4j() -> bool:
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            for stmt in NEO4J_INIT_STATEMENTS:
                session.run(stmt).consume()
        return True
    except Exception as exc:
        logger.warning("Neo4j initialization deferred: %s", exc)
        return False


def check_neo4j_health() -> bool:
    try:
        driver = get_neo4j_driver()
        with driver:
            driver.verify_connectivity()
        return True
    except Exception:
        return False
