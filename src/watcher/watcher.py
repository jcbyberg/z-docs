"""
Z Docs Watcher - Phase 1
Monitors development directories for package manifest changes
and queues new libraries for processing.
"""

import json
import time
import logging
import hashlib
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional
from queue import Queue
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

# Manifest file patterns to monitor
MANIFEST_PATTERNS = {
    "package.json": "javascript",
    "requirements.txt": "python",
    "pyproject.toml": "python",
    "go.mod": "go",
    "Cargo.toml": "rust",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("z-docs-watcher")


@dataclass
class LibraryChange:
    """Represents a newly detected library."""
    name: str
    version: Optional[str]
    language: str
    manifest_path: str
    manifest_type: str


@dataclass
class WatcherConfig:
    """Configuration for the watcher."""
    watch_dirs: list[str] = field(default_factory=lambda: ["."])
    cache_file: str = "config/manifests-cache.json"
    queue: Optional[Queue] = None


def parse_package_json(path: Path) -> list[LibraryChange]:
    """Parse Node.js package.json for dependencies."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        logger.error(f"Failed to parse {path}: {e}")
        return []

    changes = []
    all_deps = {
        **data.get("dependencies", {}),
        **data.get("devDependencies", {}),
        **data.get("peerDependencies", {}),
    }

    for name, version in all_deps.items():
        clean_version = version.lstrip("^~>=<! ").split(" ")[0] if version else "unknown"
        changes.append(
            LibraryChange(
                name=name,
                version=clean_version,
                language="javascript",
                manifest_path=str(path),
                manifest_type="package.json",
            )
        )
    return changes


def parse_requirements_txt(path: Path) -> list[LibraryChange]:
    """Parse Python requirements.txt."""
    changes = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or line.startswith("-"):
                    continue
                # Handle formats: package==1.0, package>=1.0, package~=1.0, package
                parts = line.split("==", 1)
                if len(parts) == 2:
                    name, version = parts
                else:
                    for sep in [">=", "<=", "~=", "!=", ">", "<"]:
                        if sep in line:
                            name, version = line.split(sep, 1)
                            break
                    else:
                        name, version = line, "unknown"

                changes.append(
                    LibraryChange(
                        name=name.strip(),
                        version=version.strip(),
                        language="python",
                        manifest_path=str(path),
                        manifest_type="requirements.txt",
                    )
                )
    except UnicodeDecodeError as e:
        logger.error(f"Failed to parse {path}: {e}")
    return changes


def parse_pyproject_toml(path: Path) -> list[LibraryChange]:
    """Parse Python pyproject.toml for dependencies (basic parser)."""
    changes = []
    try:
        content = path.read_text(encoding="utf-8")
        # Simple extraction - for full TOML parsing, use 'tomli' package
        in_deps = False
        for line in content.splitlines():
            line = line.strip()
            if line == "[project]" or line.startswith("dependencies"):
                if "dependencies" in line:
                    in_deps = True
                    continue
            elif line.startswith("[") and in_deps:
                in_deps = False

            if in_deps and line.startswith('"'):
                # Extract package name from quoted string
                dep = line.strip('"').strip("'")
                name = dep.split(">=")[0].split("==")[0].split("<")[0].split("~=")[0].strip()
                if name:
                    changes.append(
                        LibraryChange(
                            name=name,
                            version="unknown",
                            language="python",
                            manifest_path=str(path),
                            manifest_type="pyproject.toml",
                        )
                    )
    except UnicodeDecodeError as e:
        logger.error(f"Failed to parse {path}: {e}")
    return changes


def parse_go_mod(path: Path) -> list[LibraryChange]:
    """Parse Go go.mod for dependencies."""
    changes = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            in_require = False
            for line in f:
                line = line.strip()
                if line.startswith("require ("):
                    in_require = True
                    continue
                elif line == ")" and in_require:
                    in_require = False
                    continue

                if in_require or line.startswith("require "):
                    # Format: github.com/user/repo v1.2.3
                    parts = line.replace("require ", "").strip().split()
                    if len(parts) >= 2:
                        changes.append(
                            LibraryChange(
                                name=parts[0],
                                version=parts[1],
                                language="go",
                                manifest_path=str(path),
                                manifest_type="go.mod",
                            )
                        )
    except UnicodeDecodeError as e:
        logger.error(f"Failed to parse {path}: {e}")
    return changes


def parse_cargo_toml(path: Path) -> list[LibraryChange]:
    """Parse Rust Cargo.toml for dependencies (basic parser)."""
    changes = []
    try:
        content = path.read_text(encoding="utf-8")
        in_deps = False
        for line in content.splitlines():
            line = line.strip()
            if line == "[dependencies]":
                in_deps = True
                continue
            elif line.startswith("[") and in_deps:
                in_deps = False
                continue

            if in_deps and "=" in line:
                name = line.split("=")[0].strip()
                version_part = line.split("=")[1].strip().strip('"')
                # Handle complex version specs
                version = version_part.split(",")[0].strip()
                if name and not name.startswith("#"):
                    changes.append(
                        LibraryChange(
                            name=name,
                            version=version.strip('"'),
                            language="rust",
                            manifest_path=str(path),
                            manifest_type="Cargo.toml",
                        )
                    )
    except UnicodeDecodeError as e:
        logger.error(f"Failed to parse {path}: {e}")
    return changes


MANIFEST_PARSERS = {
    "package.json": parse_package_json,
    "requirements.txt": parse_requirements_txt,
    "pyproject.toml": parse_pyproject_toml,
    "go.mod": parse_go_mod,
    "Cargo.toml": parse_cargo_toml,
}


class ManifestCache:
    """Tracks manifest hashes to detect actual changes."""

    def __init__(self, cache_file: str):
        self.cache_file = Path(cache_file)
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.hashes: dict[str, str] = self._load()

    def _load(self) -> dict[str, str]:
        if self.cache_file.exists():
            try:
                return json.loads(self.cache_file.read_text())
            except (json.JSONDecodeError, UnicodeDecodeError):
                return {}
        return {}

    def save(self):
        self.cache_file.write_text(json.dumps(self.hashes, indent=2))

    def get_hash(self, path: str) -> Optional[str]:
        return self.hashes.get(path)

    def set_hash(self, path: str, hash_value: str):
        self.hashes[path] = hash_value
        self.save()

    @staticmethod
    def hash_file(path: Path) -> str:
        return hashlib.md5(path.read_bytes()).hexdigest()


class ManifestHandler(FileSystemEventHandler):
    """Watches for manifest file changes and queues new libraries."""

    def __init__(self, cache: ManifestCache, queue: Queue):
        self.cache = cache
        self.queue = queue
        self.processed_libraries: set[str] = set()

    def on_modified(self, event):
        if event.is_directory:
            return
        self._handle_file_change(Path(event.src_path))

    def on_created(self, event):
        if event.is_directory:
            return
        self._handle_file_change(Path(event.src_path))

    def _handle_file_change(self, path: Path):
        manifest_type = path.name
        if manifest_type not in MANIFEST_PARSERS:
            return

        # Check if file actually changed
        current_hash = ManifestCache.hash_file(path)
        cached_hash = self.cache.get_hash(str(path))
        if cached_hash == current_hash:
            logger.debug(f"No change detected in {path}")
            return

        logger.info(f"Manifest change detected: {path}")
        self.cache.set_hash(str(path), current_hash)

        # Parse the manifest
        parser = MANIFEST_PARSERS[manifest_type]
        libraries = parser(path)

        if not libraries:
            logger.warning(f"No libraries found in {path}")
            return

        # Queue new libraries
        for lib in libraries:
            lib_key = f"{lib.language}:{lib.name}:{lib.version}"
            if lib_key not in self.processed_libraries:
                logger.info(f"New library detected: {lib.name} ({lib.language}) v{lib.version}")
                self.queue.put(lib)
                self.processed_libraries.add(lib_key)
            else:
                logger.debug(f"Already processed: {lib.name}")


def find_manifest_dirs(root_dirs: list[str]) -> list[Path]:
    """Recursively find all directories containing manifest files."""
    manifest_dirs = []
    for root_dir in root_dirs:
        root_path = Path(root_dir)
        if not root_path.exists():
            logger.warning(f"Watch directory does not exist: {root_dir}")
            continue

        for manifest_name in MANIFEST_PATTERNS:
            for manifest_path in root_path.rglob(manifest_name):
                if "node_modules" not in str(manifest_path) and ".git" not in str(manifest_path):
                    manifest_dirs.append(manifest_path.parent)

    return list(set(manifest_dirs))


def start_watcher(config: WatcherConfig) -> Observer:
    """Start the file watcher."""
    cache = ManifestCache(config.cache_file)
    handler = ManifestHandler(cache, config.queue or Queue())

    observer = Observer()
    watch_dirs = find_manifest_dirs(config.watch_dirs)

    if not watch_dirs:
        logger.warning("No directories with manifest files found!")
        return observer

    logger.info(f"Watching {len(watch_dirs)} directories for manifest changes:")
    for d in watch_dirs:
        logger.info(f"  - {d}")

    for watch_dir in watch_dirs:
        observer.schedule(handler, str(watch_dir), recursive=False)

    observer.start()
    logger.info("Watcher started. Press Ctrl+C to stop.")
    return observer


def process_queue(queue: Queue):
    """Process queued library changes (placeholder for Phase 2 integration)."""
    while not queue.empty():
        lib: LibraryChange = queue.get()
        logger.info(f"Processing: {lib.name} ({lib.language}) v{lib.version}")
        # Phase 2: Pass to Gatherer
        # Phase 5+: Pass to vectorization pipeline
        queue.task_done()


def main():
    """Main entry point for the watcher."""
    import argparse

    parser = argparse.ArgumentParser(description="Z Docs Watcher - Monitor package manifests")
    parser.add_argument(
        "--watch-dirs",
        nargs="+",
        default=["."],
        help="Directories to watch for manifest changes",
    )
    parser.add_argument(
        "--cache-file",
        default="config/manifests-cache.json",
        help="Path to manifest cache file",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Scan once and exit (no continuous watching)",
    )
    args = parser.parse_args()

    queue: Queue = Queue()
    config = WatcherConfig(
        watch_dirs=args.watch_dirs,
        cache_file=args.cache_file,
        queue=queue,
    )

    if args.once:
        # Initial scan mode
        logger.info("Running initial scan...")
        cache = ManifestCache(config.cache_file)
        handler = ManifestHandler(cache, queue)

        watch_dirs = find_manifest_dirs(config.watch_dirs)
        for watch_dir in watch_dirs:
            for manifest_name in MANIFEST_PATTERNS:
                for manifest_path in watch_dir.glob(manifest_name):
                    if "node_modules" not in str(manifest_path) and ".git" not in str(manifest_path):
                        handler._handle_file_change(manifest_path)

        process_queue(queue)
        logger.info(f"Initial scan complete. Found {queue.qsize()} new libraries.")
        return

    # Continuous watch mode
    observer = start_watcher(config)
    try:
        while True:
            time.sleep(1)
            process_queue(queue)
    except KeyboardInterrupt:
        logger.info("Stopping watcher...")
        observer.stop()
    observer.join()


if __name__ == "__main__":
    main()
