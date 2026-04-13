"""
Z Docs Gatherer - Phase 2
Resolves library URLs from package registries and scrapes documentation.
"""

import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("z-docs-gatherer")

# Common documentation page patterns
DOC_PATH_PATTERNS = [
    "/docs",
    "/documentation",
    "/api",
    "/reference",
    "/getting-started",
    "/quickstart",
    "/installation",
    "/usage",
    "/examples",
    "/tutorial",
]

# Common doc site subdomains/domains
DOC_DOMAIN_PATTERNS = [
    "docs.{domain}",
    "documentation.{domain}",
    "{domain}/docs",
]

REQUEST_HEADERS = {
    "User-Agent": "Z-Docs-Gatherer/1.0 (+https://github.com/z-docs/gatherer)"
}

REQUEST_TIMEOUT = 30


@dataclass
class ScrapedDoc:
    """Represents a scraped documentation page."""
    library_name: str
    language: str
    version: str
    source_url: str
    title: str
    content: str  # Raw HTML or extracted text
    section: str  # e.g., "installation", "api-reference"


@dataclass
class GathererConfig:
    """Configuration for the gatherer."""
    output_dir: str = "data/raw-docs"
    max_pages: int = 50
    delay_between_requests: float = 1.0
    timeout: int = REQUEST_TIMEOUT


class RegistryResolver:
    """Resolves library documentation URLs from package registries."""

    @staticmethod
    def resolve_pypi(name: str) -> Optional[dict]:
        """Resolve Python package info from PyPI."""
        url = f"https://pypi.org/pypi/{name}/json"
        try:
            resp = requests.get(url, headers=REQUEST_HEADERS, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            info = data.get("info", {})
            return {
                "name": name,
                "version": info.get("version", "unknown"),
                "home_page": info.get("home_page") or info.get("project_urls", {}).get("Homepage"),
                "docs_url": info.get("docs_url") or info.get("project_urls", {}).get("Documentation"),
                "repo_url": info.get("project_urls", {}).get("Repository") or info.get("project_urls", {}).get("Source"),
                "summary": info.get("summary", ""),
            }
        except requests.RequestException as e:
            logger.warning(f"Failed to resolve {name} from PyPI: {e}")
            return None

    @staticmethod
    def resolve_npm(name: str) -> Optional[dict]:
        """Resolve Node.js package info from npm registry."""
        url = f"https://registry.npmjs.org/{name}"
        try:
            resp = requests.get(url, headers=REQUEST_HEADERS, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            latest = data.get("dist-tags", {}).get("latest", "unknown")
            info = data.get("readme", "")
            homepage = data.get("homepage")
            repo = data.get("repository", {}).get("url", "") if isinstance(data.get("repository"), dict) else ""

            # Clean repo URL
            if repo.startswith("git+"):
                repo = repo[4:]
            if repo.endswith(".git"):
                repo = repo[:-4]

            return {
                "name": name,
                "version": latest,
                "home_page": homepage,
                "docs_url": None,  # npm packages rarely have explicit docs URLs
                "repo_url": repo,
                "summary": data.get("description", ""),
            }
        except requests.RequestException as e:
            logger.warning(f"Failed to resolve {name} from npm: {e}")
            return None

    @staticmethod
    def find_docs_url(home_url: str) -> Optional[str]:
        """Try to find documentation URL from a homepage."""
        if not home_url:
            return None

        try:
            resp = requests.get(home_url, headers=REQUEST_HEADERS, timeout=REQUEST_TIMEOUT, allow_redirects=True)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")

            # Look for common doc link patterns
            doc_keywords = ["docs", "documentation", "api", "reference", "guide", "tutorial"]
            for a_tag in soup.find_all("a", href=True):
                href = a_tag["href"].lower()
                text = a_tag.get_text().lower()
                if any(kw in text or kw in href for kw in doc_keywords):
                    full_url = urljoin(home_url, a_tag["href"])
                    return full_url

            # Try common paths
            for path in DOC_PATH_PATTERNS:
                test_url = urljoin(home_url, path)
                try:
                    test_resp = requests.get(test_url, headers=REQUEST_HEADERS, timeout=10, allow_redirects=True)
                    if test_resp.status_code == 200:
                        return test_url
                except requests.RequestException:
                    continue

        except requests.RequestException as e:
            logger.warning(f"Failed to find docs URL for {home_url}: {e}")

        return None


class DocScraper:
    """Scraper for extracting documentation from web pages."""

    def __init__(self, config: Optional[GathererConfig] = None):
        self.config = config or GathererConfig()
        self.session = requests.Session()
        self.session.headers.update(REQUEST_HEADERS)
        self.visited_urls: set[str] = set()

    def scrape_url(self, url: str) -> Optional[str]:
        """Scrape a single URL and extract clean text content."""
        if url in self.visited_urls:
            return None
        self.visited_urls.add(url)

        try:
            resp = self.session.get(url, timeout=self.config.timeout)
            resp.raise_for_status()

            # Use trafilatura for clean text extraction
            extracted = trafilatura.extract(
                resp.text,
                include_comments=False,
                include_tables=True,
                favor_precision=True,
            )

            if not extracted:
                # Fallback to raw HTML
                logger.warning(f"Trafilatura extracted nothing for {url}, using raw HTML")
                return resp.text

            return extracted

        except requests.RequestException as e:
            logger.warning(f"Failed to scrape {url}: {e}")
            return None

    def crawl_docs(self, base_url: str, max_pages: Optional[int] = None) -> list[str]:
        """Crawl documentation starting from base_url."""
        max_pages = max_pages or self.config.max_pages
        pages_scraped = []

        # Start with the base URL
        urls_to_visit = [base_url]
        visited = set()

        while urls_to_visit and len(pages_scraped) < max_pages:
            current_url = urls_to_visit.pop(0)

            if current_url in visited:
                continue
            visited.add(current_url)

            # Respect rate limiting
            time.sleep(self.config.delay_between_requests)

            logger.info(f"Scraping: {current_url}")
            content = self.scrape_url(current_url)
            if content:
                pages_scraped.append(content)

            # Extract more URLs to crawl
            try:
                resp = self.session.get(current_url, timeout=10)
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    for a_tag in soup.find_all("a", href=True):
                        href = a_tag["href"]
                        full_url = urljoin(base_url, href)

                        # Only follow relative URLs or URLs on same domain
                        if self._is_internal_link(full_url, base_url) and full_url not in visited:
                            urls_to_visit.append(full_url)
            except requests.RequestException:
                pass

        return pages_scraped

    @staticmethod
    def _is_internal_link(url: str, base_url: str) -> bool:
        """Check if URL is internal to the same domain."""
        try:
            parsed = urlparse(url)
            base_parsed = urlparse(base_url)
            return parsed.netloc == base_parsed.netloc or parsed.netloc == ""
        except ValueError:
            return False

    def scrape_github_readme(self, repo_url: str) -> Optional[str]:
        """Scrape README.md from a GitHub repository."""
        # Convert to raw URL
        repo_url = repo_url.rstrip("/")
        if "github.com" not in repo_url:
            return None

        # Extract owner/repo
        match = re.search(r"github\.com/([^/]+/[^/]+)", repo_url)
        if not match:
            return None

        owner_repo = match.group(1)
        raw_url = f"https://raw.githubusercontent.com/{owner_repo}/main/README.md"

        try:
            resp = requests.get(raw_url, headers=REQUEST_HEADERS, timeout=REQUEST_TIMEOUT)
            if resp.status_code == 200:
                return resp.text
        except requests.RequestException:
            pass

        # Try master branch
        raw_url = f"https://raw.githubusercontent.com/{owner_repo}/master/README.md"
        try:
            resp = requests.get(raw_url, headers=REQUEST_HEADERS, timeout=REQUEST_TIMEOUT)
            if resp.status_code == 200:
                return resp.text
        except requests.RequestException:
            pass

        return None


class Gatherer:
    """Main gatherer orchestrating registry resolution and scraping."""

    def __init__(self, config: Optional[GathererConfig] = None):
        self.config = config or GathererConfig()
        self.resolver = RegistryResolver()
        self.scraper = DocScraper(self.config)
        self.output_dir = Path(self.config.output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def gather(self, library_name: str, language: str, version: str = "unknown") -> list[ScrapedDoc]:
        """Gather documentation for a library."""
        logger.info(f"Gathering docs for {library_name} ({language}) v{version}")

        # Step 1: Resolve registry URLs
        registry_info = None
        if language == "python":
            registry_info = self.resolver.resolve_pypi(library_name)
        elif language == "javascript":
            registry_info = self.resolver.resolve_npm(library_name)
        else:
            logger.warning(f"Unsupported language: {language}")
            return []

        if not registry_info:
            logger.warning(f"Could not resolve {library_name} from registry")
            return []

        # Step 2: Find documentation URL
        docs_url = registry_info.get("docs_url") or self.resolver.find_docs_url(registry_info.get("home_page"))

        if not docs_url:
            logger.warning(f"No documentation URL found for {library_name}")
            # Fallback to GitHub README
            repo_url = registry_info.get("repo_url")
            if repo_url:
                readme = self.scraper.scrape_github_readme(repo_url)
                if readme:
                    doc = ScrapedDoc(
                        library_name=library_name,
                        language=language,
                        version=registry_info.get("version", version),
                        source_url=repo_url,
                        title=f"{library_name} README",
                        content=readme,
                        section="readme",
                    )
                    self._save_doc(doc)
                    return [doc]
            return []

        # Step 3: Crawl documentation
        raw_pages = self.scraper.crawl_docs(docs_url)

        if not raw_pages:
            logger.warning(f"No content scraped from {docs_url}")
            return []

        # Step 4: Package results
        docs = []
        for i, content in enumerate(raw_pages):
            doc = ScrapedDoc(
                library_name=library_name,
                language=language,
                version=registry_info.get("version", version),
                source_url=docs_url,
                title=f"{library_name} - Page {i+1}",
                content=content,
                section=self._infer_section(content),
            )
            docs.append(doc)
            self._save_doc(doc)

        logger.info(f"Gathered {len(docs)} pages for {library_name}")
        return docs

    def _infer_section(self, content: str) -> str:
        """Infer the section type from content."""
        content_lower = content.lower()
        if "install" in content_lower:
            return "installation"
        elif "authentication" in content_lower or "auth" in content_lower:
            return "authentication"
        elif "api" in content_lower or "reference" in content_lower:
            return "api-reference"
        elif "example" in content_lower or "tutorial" in content_lower:
            return "examples"
        elif "quick" in content_lower or "start" in content_lower:
            return "quickstart"
        else:
            return "general"

    def _save_doc(self, doc: ScrapedDoc):
        """Save a scraped doc to disk."""
        safe_name = re.sub(r"[^\w\-_]", "_", doc.library_name)
        output_path = self.output_dir / doc.language / safe_name
        output_path.mkdir(parents=True, exist_ok=True)

        filename = f"{doc.section}.txt"
        filepath = output_path / filename

        # If file exists, append a counter
        counter = 1
        while filepath.exists():
            filename = f"{doc.section}_{counter}.txt"
            filepath = output_path / filename
            counter += 1

        filepath.write_text(doc.content, encoding="utf-8")
        logger.info(f"Saved: {filepath}")


def main():
    """CLI entry point for testing the gatherer."""
    import argparse

    parser = argparse.ArgumentParser(description="Z Docs Gatherer - Scrape library documentation")
    parser.add_argument("library", help="Library name (e.g., requests, express)")
    parser.add_argument("--language", "-l", choices=["python", "javascript", "go", "rust"], required=True)
    parser.add_argument("--version", "-v", default="unknown")
    parser.add_argument("--output-dir", "-o", default="data/raw-docs")
    parser.add_argument("--max-pages", type=int, default=50)
    parser.add_argument("--delay", type=float, default=1.0, help="Delay between requests (seconds)")
    args = parser.parse_args()

    config = GathererConfig(
        output_dir=args.output_dir,
        max_pages=args.max_pages,
        delay_between_requests=args.delay,
    )

    gatherer = Gatherer(config)
    docs = gatherer.gather(args.library, args.language, args.version)

    if docs:
        print(f"\nGathered {len(docs)} documentation pages for {args.library}")
        for doc in docs:
            print(f"  - {doc.section}: {doc.source_url}")
    else:
        print(f"No documentation found for {args.library}")


if __name__ == "__main__":
    main()
