"""
Z Docs Vector DB - Phase 6
ChromaDB integration with metadata schema for semantic search.
"""

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import chromadb
from chromadb.config import Settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("z-docs-vector-db")


@dataclass
class VectorDBConfig:
    """Configuration for the vector database."""
    persist_dir: str = "data/vector-db"
    collection_name: str = "zdocs"
    embedding_model: str = "nomic-embed-text"
    ollama_url: str = "http://localhost:11436"
    distance_metric: str = "cosine"  # cosine, l2, ip


@dataclass
class DocumentMetadata:
    """Metadata schema for a document chunk."""
    library: str
    language: str
    section: str = "general"
    version: str = "unknown"
    source_url: str = ""
    header_path: str = ""

    def to_dict(self) -> dict:
        return {
            "library": self.library,
            "language": self.language,
            "section": self.section,
            "version": self.version,
            "source_url": self.source_url,
            "header_path": self.header_path,
        }


class VectorDB:
    """
    ChromaDB wrapper for Z Docs.
    Stores chunks with metadata and supports filtered semantic search.
    """

    def __init__(self, config: Optional[VectorDBConfig] = None):
        self.config = config or VectorDBConfig()
        self.persist_dir = Path(self.config.persist_dir)
        self.persist_dir.mkdir(parents=True, exist_ok=True)

        # Initialize ChromaDB persistent client
        self.client = chromadb.PersistentClient(
            path=str(self.persist_dir),
            settings=Settings(anonymized_telemetry=False),
        )

        # Get or create collection
        self.collection = self.client.get_or_create_collection(
            name=self.config.collection_name,
            metadata={"hnsw:space": self.config.distance_metric},
        )

        logger.info(
            f"VectorDB initialized. Collection: {self.collection.name}, "
            f"Documents: {self.collection.count()}"
        )

    def add_document(
        self,
        chunk_id: str,
        content: str,
        embedding: list[float],
        metadata: DocumentMetadata,
    ):
        """Add a chunked document to the vector database."""
        meta = metadata.to_dict()
        meta["page_content"] = content[:500]  # Store truncated preview

        self.collection.add(
            ids=[chunk_id],
            embeddings=[embedding],
            metadatas=[meta],
            documents=[content],
        )
        logger.debug(f"Added chunk: {chunk_id} ({metadata.library}/{metadata.section})")

    def add_batch(
        self,
        chunk_ids: list[str],
        contents: list[str],
        embeddings: list[list[float]],
        metadatas: list[DocumentMetadata],
    ):
        """Add multiple chunks at once."""
        meta_list = []
        for meta, content in zip(metadatas, contents):
            m = meta.to_dict()
            m["page_content"] = content[:500]
            meta_list.append(m)

        self.collection.add(
            ids=chunk_ids,
            embeddings=embeddings,
            metadatas=meta_list,
            documents=contents,
        )
        logger.info(f"Added batch of {len(chunk_ids)} chunks")

    def search(
        self,
        query_embedding: list[float],
        n_results: int = 3,
        library: Optional[str] = None,
        language: Optional[str] = None,
        section: Optional[str] = None,
        version: Optional[str] = None,
    ) -> list[dict]:
        """
        Semantic search with metadata filtering.
        Returns the top N most relevant chunks.
        """
        where_filter = {}
        if library:
            where_filter["library"] = library
        if language:
            where_filter["language"] = language
        if section:
            where_filter["section"] = section
        if version:
            where_filter["version"] = version

        kwargs = {
            "query_embeddings": [query_embedding],
            "n_results": n_results,
            "include": ["documents", "metadatas", "distances"],
        }
        if where_filter:
            kwargs["where"] = where_filter

        results = self.collection.query(**kwargs)

        # Format results
        formatted = []
        if results["ids"] and results["ids"][0]:
            for i, doc_id in enumerate(results["ids"][0]):
                formatted.append({
                    "id": doc_id,
                    "content": results["documents"][0][i],
                    "metadata": results["metadatas"][0][i],
                    "distance": results["distances"][0][i],
                })

        return formatted

    def search_by_text(
        self,
        query: str,
        n_results: int = 3,
        library: Optional[str] = None,
        language: Optional[str] = None,
        section: Optional[str] = None,
        version: Optional[str] = None,
    ) -> list[dict]:
        """
        Search using text query (generates embedding internally via Ollama).
        """
        import ollama
        client = ollama.Client(host=self.config.ollama_url)
        response = client.embeddings(model=self.config.embedding_model, prompt=query)
        embedding = response.get("embedding", [])

        if not embedding:
            raise ValueError(f"Failed to generate embedding for query: {query}")

        return self.search(
            query_embedding=embedding,
            n_results=n_results,
            library=library,
            language=language,
            section=section,
            version=version,
        )

    def delete_by_library(self, library: str):
        """Delete all documents for a specific library."""
        # ChromaDB doesn't support direct delete by metadata, so we need to query first
        results = self.collection.get(
            where={"library": library},
            include=["metadatas"],
        )
        if results["ids"]:
            self.collection.delete(ids=results["ids"])
            logger.info(f"Deleted {len(results['ids'])} chunks for library: {library}")

    def get_stats(self) -> dict:
        """Get database statistics."""
        return {
            "total_documents": self.collection.count(),
            "collection_name": self.collection.name,
            "persist_dir": str(self.persist_dir),
        }

    def list_libraries(self) -> list[str]:
        """List all unique libraries in the database."""
        # ChromaDB doesn't have a direct distinct query, so we peek at metadata
        results = self.collection.get(include=["metadatas"], limit=1000)
        libraries = set()
        if results["metadatas"]:
            for meta in results["metadatas"]:
                if meta and "library" in meta:
                    libraries.add(meta["library"])
        return sorted(libraries)


def main():
    """CLI entry point for the vector DB."""
    import argparse

    parser = argparse.ArgumentParser(description="Z Docs Vector DB - ChromaDB management")
    parser.add_argument("--persist-dir", default="data/vector-db")
    parser.add_argument("--collection", default="zdocs")

    subparsers = parser.add_subparsers(dest="command")

    # Stats command
    subparsers.add_parser("stats", help="Show database statistics")

    # Search command
    search_parser = subparsers.add_parser("search", help="Search the vector DB")
    search_parser.add_argument("query")
    search_parser.add_argument("--n-results", type=int, default=3)
    search_parser.add_argument("--library", "-l")
    search_parser.add_argument("--language", "-g")
    search_parser.add_argument("--section", "-s")

    args = parser.parse_args()

    config = VectorDBConfig(
        persist_dir=args.persist_dir,
        collection_name=args.collection,
    )
    db = VectorDB(config)

    if args.command == "stats":
        stats = db.get_stats()
        print(f"VectorDB Stats:")
        for key, value in stats.items():
            print(f"  {key}: {value}")

        libs = db.list_libraries()
        print(f"  Libraries: {', '.join(libs) if libs else 'none'}")

    elif args.command == "search":
        results = db.search_by_text(
            query=args.query,
            n_results=args.n_results,
            library=args.library,
            language=args.language,
            section=args.section,
        )

        if results:
            print(f"\nFound {len(results)} results:\n")
            for i, result in enumerate(results):
                print(f"--- Result {i+1} (distance: {result['distance']:.4f}) ---")
                print(f"Library: {result['metadata'].get('library')}")
                print(f"Section: {result['metadata'].get('section')}")
                print(f"Path: {result['metadata'].get('header_path')}")
                print(f"\n{result['content'][:500]}...\n")
        else:
            print("No results found.")

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
