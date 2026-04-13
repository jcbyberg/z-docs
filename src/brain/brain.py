"""
Z Docs Brain - Phase 3
Uses Gemini 2.5 Flash to convert raw scraped text into structured Markdown.
"""

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from google import genai
from google.genai import types

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("z-docs-brain")

# System prompt for Gemini 2.5 Flash
SYSTEM_PROMPT = """\
You are a senior technical writer specializing in creating clear, concise documentation.

I will provide you with raw scraped text from a software library's documentation. 
Your task is to:

1. **Extract the core purpose** of the library (1-2 sentences)
2. **Extract installation instructions** (commands, dependencies)
3. **Extract basic usage examples** (code snippets with explanations)
4. **Extract key API methods** (function names, parameters, return types)
5. **Extract important notes** (warnings, caveats, best practices)

Format the output as a clean, highly structured Markdown file with the following sections:

```markdown
# {Library Name}

> {Brief description of what this library does and why it's useful}

## Installation

{Installation commands and prerequisites}

## Quick Start

{Minimal working example}

## Core API

{Key functions/methods with signatures and examples}

## Configuration

{Any setup or configuration steps needed}

## Examples

{Practical usage examples}

## Notes

{Important caveats, warnings, or best practices}
```

Rules:
- Keep code blocks properly formatted with language identifiers
- Use tables for configuration options when applicable
- Remove any marketing fluff, navigation text, or unrelated content
- Preserve all technical accuracy and important details
- If information is missing from the source, omit that section (don't invent content)
- Keep the tone technical but accessible
"""


@dataclass
class BrainConfig:
    """Configuration for the Brain."""
    api_key: Optional[str] = None
    model: str = "gemini-2.5-flash"
    output_dir: str = "data/processed-docs"
    max_input_chars: int = 1_000_000  # Gemini 2.5 Flash supports large context


@dataclass
class ProcessedDoc:
    """Represents a processed (Gemini-formatted) documentation file."""
    library_name: str
    language: str
    version: str
    source_url: str
    markdown_content: str
    output_path: str


class Brain:
    """Gemini 2.5 Flash processing pipeline for documentation."""

    def __init__(self, config: Optional[BrainConfig] = None):
        self.config = config or BrainConfig()
        self.config.api_key = self.config.api_key or os.environ.get("GEMINI_API_KEY")

        if not self.config.api_key:
            raise ValueError(
                "GEMINI_API_KEY environment variable is required. "
                "Set it or pass it via BrainConfig."
            )

        self.client = genai.Client(api_key=self.config.api_key)
        self.output_dir = Path(self.config.output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def process_text(self, raw_text: str, library_name: str, language: str, version: str = "unknown") -> str:
        """Process raw text through Gemini 2.5 Flash and return structured Markdown."""
        # Truncate if too large (shouldn't happen with Gemini's large context)
        if len(raw_text) > self.config.max_input_chars:
            logger.warning(f"Input text exceeds max chars ({self.config.max_input_chars}), truncating")
            raw_text = raw_text[:self.config.max_input_chars]

        prompt = f"""\
{SYSTEM_PROMPT}

---

Here is the raw scraped text from the library documentation:

{raw_text}

---

Please generate the structured Markdown documentation now.
"""

        logger.info(f"Sending {len(raw_text)} chars to Gemini 2.5 Flash for {library_name}")

        try:
            response = self.client.models.generate_content(
                model=self.config.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.2,  # Low temperature for consistent technical writing
                    max_output_tokens=8192,
                ),
            )

            if not response.text:
                raise ValueError("Gemini returned no text")

            logger.info(f"Received {len(response.text)} chars from Gemini")
            return response.text

        except Exception as e:
            logger.error(f"Gemini processing failed for {library_name}: {e}")
            raise

    def process_file(self, input_path: str, library_name: str, language: str, version: str = "unknown") -> ProcessedDoc:
        """Process a raw text file and save the structured Markdown."""
        input_file = Path(input_path)
        if not input_file.exists():
            raise FileNotFoundError(f"Input file not found: {input_path}")

        raw_text = input_file.read_text(encoding="utf-8")
        markdown_content = self.process_text(raw_text, library_name, language, version)

        # Save output
        safe_name = self._safe_filename(library_name)
        output_path = self.output_dir / language / safe_name
        output_path.mkdir(parents=True, exist_ok=True)

        filename = f"{safe_name}.md"
        filepath = output_path / filename

        # Add metadata header
        metadata = f"""\
---
library: {library_name}
language: {language}
version: {version}
source: {input_path}
generated_by: z-docs-brain
---

"""
        full_content = metadata + markdown_content
        filepath.write_text(full_content, encoding="utf-8")

        logger.info(f"Saved processed doc: {filepath}")

        return ProcessedDoc(
            library_name=library_name,
            language=language,
            version=version,
            source_url=input_path,
            markdown_content=full_content,
            output_path=str(filepath),
        )

    def process_batch(self, input_dir: str, language: str) -> list[ProcessedDoc]:
        """Process all files in a directory."""
        input_path = Path(input_dir)
        if not input_path.is_dir():
            raise NotADirectoryError(f"Input path is not a directory: {input_dir}")

        results = []
        for txt_file in input_path.glob("*.txt"):
            # Extract library name from parent directory
            library_name = txt_file.parent.name.replace("_", "-")

            try:
                doc = self.process_file(str(txt_file), library_name, language)
                results.append(doc)
            except Exception as e:
                logger.error(f"Failed to process {txt_file}: {e}")

        return results

    @staticmethod
    def _safe_filename(name: str) -> str:
        """Create a safe filename from library name."""
        import re
        return re.sub(r"[^\w\-_]", "_", name).lower()


def main():
    """CLI entry point for the Brain."""
    import argparse

    parser = argparse.ArgumentParser(description="Z Docs Brain - Process raw docs with Gemini 2.5 Flash")
    parser.add_argument("input", help="Input file or directory")
    parser.add_argument("--language", "-l", required=True, help="Language (python, javascript, etc.)")
    parser.add_argument("--library", help="Library name (required for single file input)")
    parser.add_argument("--version", "-v", default="unknown")
    parser.add_argument("--output-dir", "-o", default="data/processed-docs")
    parser.add_argument("--api-key", help="Gemini API key (or set GEMINI_API_KEY env var)")
    args = parser.parse_args()

    config = BrainConfig(
        api_key=args.api_key,
        output_dir=args.output_dir,
    )

    brain = Brain(config)
    input_path = Path(args.input)

    if input_path.is_file():
        if not args.library:
            parser.error("--library is required for single file input")
        doc = brain.process_file(str(input_path), args.library, args.language, args.version)
        print(f"\nProcessed: {doc.output_path}")
    elif input_path.is_dir():
        docs = brain.process_batch(str(input_path), args.language)
        print(f"\nProcessed {len(docs)} files:")
        for doc in docs:
            print(f"  - {doc.output_path}")
    else:
        print(f"Input path not found: {args.input}")


if __name__ == "__main__":
    main()
