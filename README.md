# Z Docs - Automated Documentation Pipeline

A self-maintaining semantic wiki for your development ecosystem. Z Docs automatically discovers, scrapes, processes, and serves library documentation through a vector database and MCP server.

## Architecture

```
┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│  1. Watcher │───▶│  2. Gatherer│───▶│   3. Brain  │───▶│  4. Wiki    │
│  (watchdog) │    │  (scraper)  │    │ (Gemini)    │    │ (MkDocs)    │
└─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘
                                              │
                                              ▼
                                       ┌─────────────┐    ┌─────────────┐
                                       │ 5. Chunker  │───▶│ 6. VectorDB │
                                       │ (headers)   │    │ (ChromaDB)  │
                                       └─────────────┘    └─────────────┘
                                                                 │
                                                                 ▼
                                                          ┌─────────────┐
                                                          │ 7. MCP      │
                                                          │ (search)    │
                                                          └─────────────┘
```

### Phases

| Phase | Component | Description | Status |
|-------|-----------|-------------|--------|
| 1 | **Watcher** | Monitors package manifests for changes | ✅ Complete |
| 2 | **Gatherer** | Scrapes official documentation URLs | ✅ Complete |
| 3 | **Brain** | Gemini 2.5 Flash formats into clean Markdown | ✅ Complete |
| 4 | **Wiki** | MkDocs-hosted mega wiki | ✅ Complete |
| 5 | **Chunker** | Semantic splitting by Markdown headers | ✅ Complete |
| 6 | **VectorDB** | ChromaDB with metadata filtering | ✅ Complete |
| 7 | **MCP Server** | `search_zdocs` tool for AI agents | ✅ Complete |

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
pip install -r src/vector_db/requirements.txt
pip install -r src/mcp-server/requirements.txt
```

### 2. Set Environment Variables

```bash
export GEMINI_API_KEY="your-gemini-api-key"
```

### 3. Run Individual Components

```bash
# Phase 1: Watcher (scan once)
python src/watcher/watcher.py --once --watch-dirs /path/to/projects

# Phase 1: Watcher (continuous)
python src/watcher/watcher.py --watch-dirs /path/to/projects

# Phase 2: Gatherer
python src/gatherer/gatherer.py requests --language python

# Phase 3: Brain
python src/brain/brain.py data/raw-docs/python/requests.txt --language python --library requests

# Phase 5: Chunker
python src/chunker/chunker.py data/processed-docs/python/requests.md

# Phase 6: Vector DB
python src/vector_db/vector_db.py stats
python src/vector_db/vector_db.py search "how to make HTTP requests" --library requests

# Phase 7: MCP Server
python src/mcp-server/server.py
```

### 4. Run the Full Pipeline

```bash
python src/pipeline.py --watch-dirs /path/to/projects --once
```

### 5. Serve the Wiki

```bash
mkdocs serve -f config/mkdocs.yml
```

## MCP Tool Usage

Once the MCP server is running, AI agents can call:

### `search_zdocs`
Searches the Z Docs vector database for syntax, examples, and documentation.

**Inputs:**
- `query` (required): Search query (e.g., "How to handle retries")
- `library_name` (optional): Library filter (e.g., "httpx")
- `language` (optional): Language filter (e.g., "python")
- `n_results` (optional): Number of results (default: 3)
- `section` (optional): Section filter (e.g., "installation")

### `list_libraries`
Lists all available libraries in the database.

## Project Structure

```
z-docs/
├── src/
│   ├── watcher/       # Phase 1: File watcher
│   ├── gatherer/      # Phase 2: Documentation scraper
│   ├── brain/         # Phase 3: Gemini processing
│   ├── chunker/       # Phase 5: Semantic chunking
│   ├── vector_db/     # Phase 6: ChromaDB
│   ├── mcp-server/    # Phase 7: MCP server
│   └── pipeline.py    # Full pipeline orchestration
├── data/
│   ├── raw-docs/      # Scraped raw text
│   ├── processed-docs/# Gemini-formatted Markdown
│   ├── wiki/          # Mega Wiki (MkDocs)
│   ├── chunks/        # Chunked JSON output
│   └── vector-db/     # ChromaDB persistence
├── config/
│   ├── mkdocs.yml     # MkDocs configuration
│   └── manifests-cache.json
└── requirements.txt
```

## Supported Package Managers

- **Python**: `requirements.txt`, `pyproject.toml` (PyPI API)
- **JavaScript/Node**: `package.json` (npm API)
- **Go**: `go.mod`
- **Rust**: `Cargo.toml`

## Configuration

All components accept CLI arguments and/or environment variables. See individual module help:

```bash
python src/watcher/watcher.py --help
python src/gatherer/gatherer.py --help
python src/brain/brain.py --help
python src/chunker/chunker.py --help
python src/vector_db/vector_db.py --help
python src/mcp-server/server.py --help
```

## Tech Stack

| Component | Technology |
|-----------|------------|
| Watcher | Python + watchdog |
| Gatherer | Python + requests + BeautifulSoup + Trafilatura |
| Brain | Google Gemini 2.5 Flash |
| Chunker | Custom Markdown header splitter |
| Embeddings | Ollama (nomic-embed-text / bge-m3) |
| Vector DB | ChromaDB |
| Wiki | MkDocs + Material theme |
| MCP Server | Python MCP SDK |
