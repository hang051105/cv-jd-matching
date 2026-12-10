"""Reviewed database-platform names; taxonomy groups also contain SQL tools and ORM.

Only names present in the pinned published taxonomy become accepted concepts.
This deliberately avoids treating Alembic, SQL syntax, or Hibernate as a DBMS.
"""

DATABASE_PLATFORMS = frozenset({
    'Aerospike', 'Amazon DynamoDB', 'Apache Cassandra', 'Apache Derby',
    'Apache HBase', 'Apache Solr', 'Azure SQL Database', 'ChromaDB',
    'Cloud Firestore', 'CockroachDB', 'CouchDB', 'Couchbase', 'Elasticsearch',
    'Google BigQuery', 'Google Cloud AlloyDB', 'Google Cloud Bigtable',
    'Greenplum', 'IBM Db2', 'Informix', 'InfluxDB', 'LanceDB', 'MariaDB',
    'Microsoft Access', 'Microsoft SQL Server', 'Milvus', 'MongoDB', 'MySQL',
    'Neo4j', 'Oracle Database', 'Oracle Endeca', 'Oracle Essbase',
    'Pinecone Vector Database', 'PlanetScale', 'PostgreSQL', 'Qdrant',
    'Realm', 'Redis', 'RisingWave', 'SAP HANA', 'SQLite', 'SingleStore',
    'Snowflake Data Platform', 'Supabase', 'Sybase SQL Anywhere', 'Teradata',
    'Vertica', 'Weaviate', 'etcd',
})


def database_platform_ids(concepts) -> list[str]:
    return sorted({concept['concept_id'] for concept in concepts
        if concept['entity_type'] == 'TECHNICAL_SKILL'
        and concept['canonical'] in DATABASE_PLATFORMS})
