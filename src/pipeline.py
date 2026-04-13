"""
Z Docs Pipeline - Integration Script
Wires together Watcher -> Gatherer -> Brain -> Output
"""

import logging
import sys
from pathlib import Path
from queue import Queue
from dataclasses import dataclass

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.watcher import WatcherConfig, start_watcher, LibraryChange
from src.gatherer import Gatherer, GathererConfig
from src.brain import Brain, BrainConfig

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("z-docs-pipeline")


@dataclass
class PipelineConfig:
    """Configuration for the full pipeline."""
    watch_dirs: list[str] = None
    raw_docs_dir: str = "data/raw-docs"
    processed_docs_dir: str = "data/processed-docs"
    wiki_dir: str = "data/wiki"
    gemini_api_key: str = None
    gatherer_max_pages: int = 50
    gatherer_delay: float = 1.0


class Pipeline:
    """Orchestrates the full Z Docs pipeline."""

    def __init__(self, config: PipelineConfig = None):
        self.config = config or PipelineConfig()
        if self.config.watch_dirs is None:
            self.config.watch_dirs = ["."]

        # Initialize components
        self.queue: Queue = Queue()

        gatherer_config = GathererConfig(
            output_dir=self.config.raw_docs_dir,
            max_pages=self.config.gatherer_max_pages,
            delay_between_requests=self.config.gatherer_delay,
        )
        self.gatherer = Gatherer(gatherer_config)

        brain_config = BrainConfig(
            api_key=self.config.gemini_api_key,
            output_dir=self.config.processed_docs_dir,
        )
        self.brain = Brain(brain_config)

    def process_library(self, lib: LibraryChange):
        """Process a single library through the full pipeline."""
        logger.info(f"Processing: {lib.name} ({lib.language}) v{lib.version}")

        # Phase 2: Gather
        logger.info(f"Phase 2: Gathering docs for {lib.name}")
        scraped_docs = self.gatherer.gather(lib.name, lib.language, lib.version)

        if not scraped_docs:
            logger.warning(f"No docs gathered for {lib.name}, skipping")
            return

        logger.info(f"Gathered {len(scraped_docs)} pages for {lib.name}")

        # Phase 3: Brain
        logger.info(f"Phase 3: Processing {lib.name} through Gemini")
        for doc in scraped_docs:
            try:
                processed = self.brain.process_file(
                    input_path=str(Path(self.config.raw_docs_dir) / doc.language / doc.library_name / f"{doc.section}.txt"),
                    library_name=lib.name,
                    language=lib.language,
                    version=lib.version,
                )
                logger.info(f"Processed: {processed.output_path}")
            except Exception as e:
                logger.error(f"Brain failed for {lib.name}/{doc.section}: {e}")

        logger.info(f"Completed processing {lib.name}")

    def run_pipeline_once(self):
        """Run initial scan and process all found libraries."""
        logger.info("Running initial pipeline scan...")

        from src.watcher import ManifestCache, ManifestHandler, find_manifest_dirs

        cache = ManifestCache("config/manifests-cache.json")
        handler = ManifestHandler(cache, self.queue)

        watch_dirs = find_manifest_dirs(self.config.watch_dirs)
        for watch_dir in watch_dirs:
            for manifest_name in ["package.json", "requirements.txt", "pyproject.toml", "go.mod", "Cargo.toml"]:
                for manifest_path in watch_dir.glob(manifest_name):
                    if "node_modules" not in str(manifest_path) and ".git" not in str(manifest_path):
                        handler._handle_file_change(manifest_path)

        # Process queue
        count = 0
        while not self.queue.empty():
            lib: LibraryChange = self.queue.get()
            try:
                self.process_library(lib)
                count += 1
            except Exception as e:
                logger.error(f"Pipeline failed for {lib.name}: {e}")
            self.queue.task_done()

        logger.info(f"Initial scan complete. Processed {count} libraries.")

    def run_pipeline_continuous(self):
        """Run continuous watch mode."""
        observer = start_watcher(WatcherConfig(
            watch_dirs=self.config.watch_dirs,
            queue=self.queue,
        ))

        logger.info("Pipeline started in continuous mode. Press Ctrl+C to stop.")
        try:
            while True:
                import time
                time.sleep(1)
                while not self.queue.empty():
                    lib: LibraryChange = self.queue.get()
                    try:
                        self.process_library(lib)
                    except Exception as e:
                        logger.error(f"Pipeline failed for {lib.name}: {e}")
                    self.queue.task_done()
        except KeyboardInterrupt:
            logger.info("Stopping pipeline...")
            observer.stop()
        observer.join()


def main():
    """CLI entry point for the pipeline."""
    import argparse
    import os

    parser = argparse.ArgumentParser(description="Z Docs Pipeline - Full automation")
    parser.add_argument(
        "--watch-dirs",
        nargs="+",
        default=["."],
        help="Directories to watch for manifest changes",
    )
    parser.add_argument("--raw-dir", default="data/raw-docs")
    parser.add_argument("--processed-dir", default="data/processed-docs")
    parser.add_argument("--wiki-dir", default="data/wiki")
    parser.add_argument("--api-key", default=os.environ.get("GEMINI_API_KEY"))
    parser.add_argument("--once", action="store_true", help="Scan once and exit")
    parser.add_argument("--max-pages", type=int, default=50)
    parser.add_argument("--delay", type=float, default=1.0)
    args = parser.parse_args()

    config = PipelineConfig(
        watch_dirs=args.watch_dirs,
        raw_docs_dir=args.raw_dir,
        processed_docs_dir=args.processed_dir,
        wiki_dir=args.wiki_dir,
        gemini_api_key=args.api_key,
        gatherer_max_pages=args.max_pages,
        gatherer_delay=args.delay,
    )

    pipeline = Pipeline(config)

    if args.once:
        pipeline.run_pipeline_once()
    else:
        pipeline.run_pipeline_continuous()


if __name__ == "__main__":
    main()
