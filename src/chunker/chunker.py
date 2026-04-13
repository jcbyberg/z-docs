"""
Z Docs Chunker - Phase 5
Splits Markdown documents into semantic chunks based on headers.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("z-docs-chunker")


@dataclass
class Chunk:
    """Represents a single semantic chunk."""
    content: str
    metadata: dict
    header_path: str  # e.g., "# Requests > ## Installation > ### pip"


@dataclass
class ChunkerConfig:
    """Configuration for the chunker."""
    headers_to_split_on: list[tuple[str, str]] = None
    min_chunk_size: int = 100  # Minimum characters to keep a chunk
    max_chunk_size: int = 4000  # Maximum characters before sub-splitting


# Default Markdown header splitting levels
DEFAULT_HEADERS = [
    ("#", "h1"),
    ("##", "h2"),
    ("###", "h3"),
    ("####", "h4"),
]


class MarkdownHeaderChunker:
    """
    Splits Markdown text based on header boundaries.
    Ensures each chunk represents a complete, unified thought.
    """

    def __init__(self, config: Optional[ChunkerConfig] = None):
        self.config = config or ChunkerConfig()
        if self.config.headers_to_split_on is None:
            self.config.headers_to_split_on = DEFAULT_HEADERS

    def split_text(self, text: str) -> list[Chunk]:
        """Split Markdown text into semantic chunks based on headers."""
        lines = text.split("\n")
        chunks = []
        current_header_path = []
        current_content = []
        current_header_level = 0

        for line in lines:
            # Check if line is a header
            header_match = self._parse_header(line)

            if header_match:
                level, header_text = header_match

                # If we've gone deeper, add to path
                if level > current_header_level:
                    current_header_path.append(header_text)
                # If we've gone shallower, trim path
                elif level < current_header_level:
                    # Find where this level is in the path
                    for i, path_level in enumerate(current_header_path):
                        if self._get_header_level(path_level) >= level:
                            current_header_path = current_header_path[:i]
                            break
                    current_header_path.append(header_text)
                # Same level, replace last
                else:
                    if current_header_path:
                        current_header_path[-1] = header_text
                    else:
                        current_header_path.append(header_text)

                current_header_level = level

                # Save previous chunk if there's content
                if current_content:
                    content = "\n".join(current_content).strip()
                    if len(content) >= self.config.min_chunk_size:
                        chunks.append(Chunk(
                            content=content,
                            metadata={
                                "header_path": " > ".join(current_header_path),
                                "section": current_header_path[-1] if current_header_path else "unknown",
                            },
                            header_path=" > ".join(current_header_path),
                        ))
                    current_content = []
            else:
                current_content.append(line)

        # Don't forget the last chunk
        if current_content:
            content = "\n".join(current_content).strip()
            if len(content) >= self.config.min_chunk_size:
                chunks.append(Chunk(
                    content=content,
                    metadata={
                        "header_path": " > ".join(current_header_path),
                        "section": current_header_path[-1] if current_header_path else "unknown",
                    },
                    header_path=" > ".join(current_header_path),
                ))

        logger.info(f"Split text into {len(chunks)} chunks")
        return chunks

    def split_file(self, file_path: str) -> list[Chunk]:
        """Split a Markdown file into chunks."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        text = path.read_text(encoding="utf-8")
        return self.split_text(text)

    def split_directory(self, dir_path: str, pattern: str = "*.md") -> list[tuple[str, list[Chunk]]]:
        """Split all Markdown files in a directory."""
        path = Path(dir_path)
        if not path.is_dir():
            raise NotADirectoryError(f"Not a directory: {dir_path}")

        results = []
        for md_file in path.rglob(pattern):
            try:
                chunks = self.split_file(str(md_file))
                results.append((str(md_file), chunks))
            except Exception as e:
                logger.error(f"Failed to chunk {md_file}: {e}")

        return results

    @staticmethod
    def _parse_header(line: str) -> Optional[tuple[int, str]]:
        """Parse a Markdown header line. Returns (level, text) or None."""
        line = line.strip()
        if not line.startswith("#"):
            return None

        # Count # symbols
        level = 0
        for char in line:
            if char == "#":
                level += 1
            else:
                break

        # Must have space after #
        if level < len(line) and line[level] == " ":
            header_text = line[level:].strip()
            # Remove trailing # from ATX-style headers
            header_text = header_text.rstrip("#").strip()
            return (level, header_text)

        return None

    @staticmethod
    def _get_header_level(header_text: str) -> int:
        """Extract header level from header text (stored as h1, h2, etc.)"""
        if header_text.startswith("h"):
            try:
                return int(header_text[1:])
            except ValueError:
                pass
        return 0


class EmbeddingPipeline:
    """
    Runs local vectorization on chunks using an embedding model.
    Supports Ollama-based local models (nomic-embed-text, bge-m3).
    """

    def __init__(self, model: str = "nomic-embed-text", base_url: str = "http://localhost:11436"):
        self.model = model
        self.base_url = base_url
        self._client = None

    def _get_client(self):
        if self._client is None:
            import ollama
            self._client = ollama.Client(host=self.base_url)
        return self._client

    def embed_text(self, text: str) -> list[float]:
        """Generate embedding vector for text."""
        client = self._get_client()
        response = client.embeddings(model=self.model, prompt=text)
        return response.get("embedding", [])

    def embed_chunks(self, chunks: list[Chunk]) -> list[Chunk]:
        """Add embeddings to a list of chunks."""
        logger.info(f"Embedding {len(chunks)} chunks using {self.model}")
        for i, chunk in enumerate(chunks):
            try:
                embedding = self.embed_text(chunk.content)
                chunk.metadata["vector"] = embedding
                logger.debug(f"Embedded chunk {i+1}/{len(chunks)}")
            except Exception as e:
                logger.error(f"Failed to embed chunk {i+1}: {e}")
        return chunks


def main():
    """CLI entry point for the chunker."""
    import argparse

    parser = argparse.ArgumentParser(description="Z Docs Chunker - Split Markdown into semantic chunks")
    parser.add_argument("input", help="Input Markdown file or directory")
    parser.add_argument("--output", "-o", help="Output directory for chunks (JSON)")
    parser.add_argument("--min-size", type=int, default=100)
    parser.add_argument("--max-size", type=int, default=4000)
    parser.add_argument("--embed", action="store_true", help="Generate embeddings (requires Ollama)")
    parser.add_argument("--model", default="nomic-embed-text")
    parser.add_argument("--ollama-url", default="http://localhost:11436")
    args = parser.parse_args()

    config = ChunkerConfig(
        min_chunk_size=args.min_size,
        max_chunk_size=args.max_size,
    )
    chunker = MarkdownHeaderChunker(config)

    input_path = Path(args.input)
    if input_path.is_file():
        chunks = chunker.split_file(str(input_path))
        print(f"Split {input_path} into {len(chunks)} chunks:")
        for i, chunk in enumerate(chunks):
            print(f"  [{i+1}] {chunk.header_path} ({len(chunk.content)} chars)")
    elif input_path.is_dir():
        results = chunker.split_directory(str(input_path))
        for file_path, chunks in results:
            print(f"\n{file_path}: {len(chunks)} chunks")
            for i, chunk in enumerate(chunks):
                print(f"  [{i+1}] {chunk.header_path} ({len(chunk.content)} chars)")
    else:
        print(f"Input not found: {args.input}")
        return

    # Optional embedding
    if args.embed:
        try:
            pipeline = EmbeddingPipeline(model=args.model, base_url=args.ollama_url)
            all_chunks = []
            if input_path.is_file():
                all_chunks = chunks
            else:
                for _, file_chunks in results:
                    all_chunks.extend(file_chunks)

            pipeline.embed_chunks(all_chunks)
            print(f"\nEmbedded {len(all_chunks)} chunks using {args.model}")
        except Exception as e:
            print(f"\nEmbedding failed (is Ollama running?): {e}")

    # Save to JSON if output specified
    if args.output:
        import json
        output_path = Path(args.output)
        output_path.mkdir(parents=True, exist_ok=True)

        all_chunks = []
        if input_path.is_file():
            all_chunks = chunks
        else:
            for _, file_chunks in results:
                all_chunks.extend(file_chunks)

        # Convert to serializable format
        chunk_data = []
        for chunk in all_chunks:
            chunk_data.append({
                "content": chunk.content,
                "metadata": chunk.metadata,
                "header_path": chunk.header_path,
            })

        output_file = output_path / "chunks.json"
        output_file.write_text(json.dumps(chunk_data, indent=2), encoding="utf-8")
        print(f"\nSaved chunks to: {output_file}")


if __name__ == "__main__":
    main()
