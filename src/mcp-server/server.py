"""
Z Docs MCP Server - Phase 7
Exposes the vector database as an MCP tool for AI agents.
"""

import asyncio
import logging
import os
from typing import Optional

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.vector_db import VectorDB, VectorDBConfig

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("z-docs-mcp")


def create_mcp_server(
    vector_db: VectorDB,
    ollama_url: str = "http://localhost:11436",
    embedding_model: str = "nomic-embed-text",
) -> Server:
    """Create the Z Docs MCP server with search_zdocs tool."""

    server = Server("z-docs")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        return [
            Tool(
                name="search_zdocs",
                description=(
                    "Searches the local Z Docs vector database for exact syntax, "
                    "usage examples, and documentation for a specific library."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "The search query (e.g., 'How to handle retries')",
                        },
                        "library_name": {
                            "type": "string",
                            "description": "The library to search within (e.g., 'httpx', 'requests')",
                        },
                        "language": {
                            "type": "string",
                            "description": "Programming language filter (e.g., 'python', 'javascript')",
                        },
                        "n_results": {
                            "type": "integer",
                            "description": "Number of results to return (default: 3)",
                            "default": 3,
                        },
                        "section": {
                            "type": "string",
                            "description": "Optional section filter (e.g., 'installation', 'api-reference')",
                        },
                    },
                    "required": ["query"],
                },
            ),
            Tool(
                name="list_libraries",
                description="Lists all libraries available in the Z Docs database.",
                inputSchema={
                    "type": "object",
                    "properties": {},
                    "required": [],
                },
            ),
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list[TextContent]:
        if name == "search_zdocs":
            query = arguments.get("query", "")
            library = arguments.get("library_name")
            language = arguments.get("language")
            n_results = arguments.get("n_results", 3)
            section = arguments.get("section")

            if not query:
                return [TextContent(type="text", text="Error: 'query' is required")]

            logger.info(f"Search: query='{query}', library={library}, language={language}")

            try:
                results = vector_db.search_by_text(
                    query=query,
                    n_results=n_results,
                    library=library,
                    language=language,
                    section=section,
                )

                if not results:
                    return [TextContent(
                        type="text",
                        text=f"No results found for query: '{query}'"
                        + (f" (library: {library})" if library else "")
                        + (f" (language: {language})" if language else ""),
                    )]

                # Format results for the agent
                output_parts = []
                for i, result in enumerate(results):
                    meta = result.get("metadata", {})
                    part = (
                        f"--- Result {i+1} (relevance: {1 - result.get('distance', 0):.2%}) ---\n"
                        f"Library: {meta.get('library', 'unknown')}\n"
                        f"Language: {meta.get('language', 'unknown')}\n"
                        f"Version: {meta.get('version', 'unknown')}\n"
                        f"Section: {meta.get('section', 'unknown')}\n"
                        f"Path: {meta.get('header_path', 'unknown')}\n\n"
                        f"{result.get('content', '')}"
                    )
                    output_parts.append(part)

                return [TextContent(
                    type="text",
                    text=f"Found {len(results)} result(s) for '{query}':\n\n" + "\n\n".join(output_parts),
                )]

            except Exception as e:
                logger.error(f"Search failed: {e}")
                return [TextContent(type="text", text=f"Error during search: {str(e)}")]

        elif name == "list_libraries":
            try:
                libraries = vector_db.list_libraries()
                if libraries:
                    return [TextContent(
                        type="text",
                        text=f"Available libraries:\n" + "\n".join(f"  - {lib}" for lib in libraries),
                    )]
                else:
                    return [TextContent(
                        type="text",
                        text="No libraries found in the database. Add documents first.",
                    )]
            except Exception as e:
                return [TextContent(type="text", text=f"Error listing libraries: {str(e)}")]

        else:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]

    return server


async def run_mcp_server(
    persist_dir: str = "data/vector-db",
    collection_name: str = "zdocs",
    ollama_url: str = "http://localhost:11436",
    embedding_model: str = "nomic-embed-text",
):
    """Run the MCP server using stdio transport."""
    # Initialize vector DB
    db_config = VectorDBConfig(
        persist_dir=persist_dir,
        collection_name=collection_name,
        ollama_url=ollama_url,
        embedding_model=embedding_model,
    )
    vector_db = VectorDB(db_config)

    server = create_mcp_server(vector_db, ollama_url, embedding_model)

    logger.info("Starting Z Docs MCP Server...")
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main():
    """CLI entry point for the MCP server."""
    import argparse

    parser = argparse.ArgumentParser(description="Z Docs MCP Server - Semantic documentation search")
    parser.add_argument("--persist-dir", default="data/vector-db")
    parser.add_argument("--collection", default="zdocs")
    parser.add_argument("--ollama-url", default="http://localhost:11436")
    parser.add_argument("--model", default="nomic-embed-text")
    args = parser.parse_args()

    asyncio.run(run_mcp_server(
        persist_dir=args.persist_dir,
        collection_name=args.collection,
        ollama_url=args.ollama_url,
        embedding_model=args.model,
    ))


if __name__ == "__main__":
    main()
