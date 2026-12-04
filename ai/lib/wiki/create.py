"""Making a knowledge base, and putting a source into one."""

# doc-group: platform

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .model import Wiki
from .parsing import _split_frontmatter, hash_file
from .paths import (
    ARCHIVE_DIR,
    ARTICLES_DIR,
    DRAFTS_DIR,
    INDEX_FILE,
    LOG_FILE,
    META_DIR,
    RAW_DIR,
    SCHEMA_FILE,
    SOURCES_FILE,
)

# Created empty by init, in the order a reader meets them.
LAYOUT = (RAW_DIR, ARTICLES_DIR, DRAFTS_DIR, ARCHIVE_DIR, META_DIR)

# The manifest's two leading columns are the ones `Wiki.recorded_source_hashes`
# reads; the rest are for a person. Written here so init and the compile step
# cannot disagree about the shape.
SOURCES_HEADER = (
    "# Source Manifest\n\n"
    "Hashes come from `wiki sources`. A hash written by hand is a guess.\n\n"
    "| Source | Hash | Type | Ingested | Articles |\n"
    "| --- | --- | --- | --- | --- |\n"
)

INDEX_PLACEHOLDER = "# Index\n\n_No articles yet._\n"

GLOSSARY_PLACEHOLDER = "# Glossary\n\nTerms this knowledge base uses in a specific sense.\n"

# A slug is lowercase, hyphenated, and short enough to stay readable in a
# directory listing. Long titles are cut at a word boundary where one is near
# the limit, because a slug ending mid-word reads as a truncated file.
SLUG_MAX_LEN = 60
_SLUG_STRIP_RE = re.compile(r"[^\w\s-]")
_SLUG_SPACE_RE = re.compile(r"[\s_]+")

# A source type reaches the filename and the frontmatter, so it is held to the
# same shape as a slug. Left free-form, a `/` or `..` in it walks the staged file
# out of `raw/`, and a newline opens a second frontmatter key.
DEFAULT_SOURCE_TYPE = "file"

_TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".rst"}
_RESERVED_META_KEYS = frozenset(
    {"source_type", "title", "ingest_date", "original_path", "content_hash"}
)
_META_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_SYNTHESIZED_TYPES = frozenset({"web", "repo", "research", "conversation"})


class WikiExistsError(Exception):
    """A knowledge base is already there, and init will not write over it."""


class WikiIngestError(Exception):
    """The staged source or its metadata could not be accepted."""


class ArticleNotFoundError(Exception):
    """No article by that slug, so there is nothing to retire."""


class ArticleReferencedError(Exception):
    """Live articles still link here, and archiving would strand those links.

    Carries the referring slugs so the caller can name them rather than making
    the user go and find them.
    """

    def __init__(self, slug: str, referrers: list[str]):
        self.slug = slug
        self.referrers = referrers
        joined = ", ".join(referrers)
        super().__init__(f"{slug} is still linked from {joined}")


def clean_source_type(source_type: str) -> str:
    """*source_type* reduced to the slug shape, or the default when nothing is left.

    Applied for the same reason titles are: the value is interpolated into a
    path and into YAML, and it arrives from `--type` unvalidated.

    `--type untitled` therefore records as `file`, since that is the word
    `slugify_title` returns for an input that slugified to nothing. Collapsing
    the two is deliberate: they describe the same source equally well, and
    telling them apart would mean a second sentinel to carry around.
    """
    cleaned = slugify_title(source_type)
    return DEFAULT_SOURCE_TYPE if cleaned == "untitled" else cleaned


def slugify_title(title: str) -> str:
    """A filename stem for *title*, cut at a word boundary when it must be cut."""
    cleaned = _SLUG_SPACE_RE.sub("-", _SLUG_STRIP_RE.sub("", title.lower())).strip("-")
    if len(cleaned) <= SLUG_MAX_LEN:
        return cleaned or "untitled"
    cut = cleaned[:SLUG_MAX_LEN]
    boundary = cut.rfind("-")
    # Only honour the boundary if it leaves most of the budget used; otherwise a
    # title whose first word is long would slug down to that one word.
    if boundary >= SLUG_MAX_LEN // 2:
        cut = cut[:boundary]
    return cut.strip("-") or "untitled"


def init_wiki(root: Path, domain: str = "", audience: str = "", template: Path | None = None) -> Path:
    """Create the knowledge base at *root* and return it.

    Raises ``WikiExistsError`` when a ``SCHEMA.md`` is already there — any
    ``SCHEMA.md``, whether or not a knowledge base surrounds it. Init is
    otherwise idempotent in the sense that matters: it writes only files that do
    not exist, so a base half-created by an interrupted run completes rather
    than losing what it already had.
    """
    # Not `is_wiki`: that answers whether a *knowledge base* is here, and a
    # directory holding an unrelated SCHEMA.md is not one. Init must still
    # refuse it, because the schema is the one file `_write_if_absent` would
    # leave alone — building the rest of the layout around a foreign file would
    # produce a base whose settings came from something else entirely.
    if (root / SCHEMA_FILE).is_file():
        raise WikiExistsError(f"{root / SCHEMA_FILE} already exists")

    for name in LAYOUT:
        (root / name).mkdir(parents=True, exist_ok=True)

    _write_if_absent(root / SCHEMA_FILE, _render_schema(template, domain, audience))
    _write_if_absent(root / INDEX_FILE, INDEX_PLACEHOLDER)
    _write_if_absent(root / SOURCES_FILE, SOURCES_HEADER)
    _write_if_absent(root / META_DIR / "glossary.md", GLOSSARY_PLACEHOLDER)
    _write_if_absent(
        root / LOG_FILE,
        f"# Activity Log\n\n[{_today()}] INIT: {domain or 'knowledge base created'}\n",
    )
    return root


def parse_ingest_meta(items: list[str]) -> dict[str, str | list[str]]:
    """Turn `--meta KEY=VALUE` repeats into a dict, grouping duplicate keys as lists."""
    extra: dict[str, str | list[str]] = {}
    for item in items:
        if "=" not in item:
            raise WikiIngestError(f"--meta requires KEY=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        if not _META_KEY_RE.fullmatch(key):
            raise WikiIngestError(f"invalid --meta key: {key!r}")
        if key in _RESERVED_META_KEYS:
            raise WikiIngestError(
                f"--meta key {key!r} is reserved; use --type/--title for "
                f"source_type/title. ingest_date and content_hash are written "
                f"by staging, and original_path is derived from the source"
            )
        existing = extra.get(key)
        if existing is None:
            extra[key] = value
        elif isinstance(existing, list):
            existing.append(value)
        else:
            extra[key] = [existing, value]
    return extra


def stage_source(
    root: Path,
    source: Path,
    source_type: str = "file",
    title: str = "",
    extra: dict[str, str | list[str]] | None = None,
) -> Path:
    """Copy *source* into `raw/` with frontmatter, and return where it landed.

    The mechanical half of ingest: the copy, the name, the frontmatter, and the
    log line. Reading the source and turning it into articles is the skill's
    work — this exists so the file lands somewhere `wiki sources` can hash it,
    rather than being written from a model's recollection of its contents.

    One frontmatter block is written here. A text source that already has one is
    merged in, with `--meta` and the CLI-owned fields winning; `content_hash` is
    dropped either way. `wiki sources` computes hashes from file bytes.
    """
    if not source.is_file():
        raise FileNotFoundError(source)

    meta = extra or {}
    kind = clean_source_type(source_type)
    display_title = title or source.stem
    stem = slugify_title(display_title)
    target = _unused_path(root / RAW_DIR / f"{kind}-{stem}{source.suffix or '.md'}")
    target.parent.mkdir(parents=True, exist_ok=True)

    if source.suffix.lower() in _TEXT_SUFFIXES:
        raw = source.read_text(encoding="utf-8", errors="replace")
        existing, body = _split_frontmatter(raw)
        fields = _merge_extra(existing, meta)
        original = None if _omit_original_path(kind, source.suffix) else str(source)
        target.write_text(
            _frontmatter(kind, display_title, fields, original) + body,
            encoding="utf-8",
        )
    else:
        # Anything else is copied byte for byte: wrapping a PDF or an image in
        # markdown frontmatter would corrupt it, and the manifest records the
        # type either way. --meta has nowhere to land, so refuse it rather than
        # succeeding with the fields dropped.
        if meta:
            raise WikiIngestError(
                "--meta cannot be applied to a non-text source; convert it to "
                "markdown first"
            )
        shutil.copy2(source, target)

    origin = _ingest_origin(source, kind, display_title, meta)
    append_log(root, f"INGEST: {origin} → {target.relative_to(root).as_posix()}")
    return target


@dataclass(frozen=True)
class ArchiveResult:
    """Where the article ended up, and whether this call is what put it there.

    *moved* is False when the article was already archived. The caller needs the
    distinction to avoid reporting a move that did not happen — re-running
    `wiki archive` on a retired slug succeeds, but nothing changed and no
    follow-up `wiki index` is owed.
    """

    path: Path
    moved: bool


def archive_article(wiki: Wiki, slug: str, force: bool = False) -> ArchiveResult:
    """Retire the article named *slug* to `archive/` and report where it landed.

    Retiring is a move, not a delete: the article stays readable, keeps its
    slug, and remains a valid wikilink target. What changes is that it leaves
    the published set, so the index, staleness, orphan, and sparse checks stop
    reporting on an article nobody is maintaining any more.

    Refuses when a published article still links here, unless *force*. The
    refusal is the point — an inbound link is the caller's signal that the
    knowledge is still load-bearing somewhere, and the alternative to stopping
    is a wiki whose live articles point at retired content without saying so.
    With *force*, the link survives as a deliberate tombstone and `wiki lint`
    reports it as `archived-link` from then on.

    Only published articles block the move; a draft linking here does not.
    A draft is not yet a claim anyone relies on, so it should not stop the
    author retiring something. `wiki lint`'s `archived-link` check is the
    wider net and does scan drafts, so the link is still reported — later,
    and as a warning rather than a refusal.
    """
    article = next((a for a in wiki.articles if a.slug == slug), None)
    if article is None:
        raise ArticleNotFoundError(slug)
    if article.is_archived:
        return ArchiveResult(path=article.path, moved=False)

    referrers = sorted(
        a.slug for a in wiki.published() if a.slug != slug and slug in a.links
    )
    if referrers and not force:
        raise ArticleReferencedError(slug, referrers)

    target = _unused_path(wiki.root / ARCHIVE_DIR / article.path.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(article.path), str(target))

    note = f" (still linked from {', '.join(referrers)})" if referrers else ""
    append_log(wiki.root, f"ARCHIVED: {slug}{note}")
    return ArchiveResult(path=target, moved=True)


def _yaml_scalar(value: str) -> str:
    """*value* as a double-quoted YAML scalar, on one line."""
    flattened = " ".join(str(value).split())
    return '"' + flattened.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _yaml_field(value: str | list) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_yaml_scalar(str(v)) for v in value) + "]"
    return _yaml_scalar(str(value))


def _omit_original_path(kind: str, suffix: str) -> bool:
    if kind in _SYNTHESIZED_TYPES:
        return True
    return kind == "pdf" and suffix.lower() in _TEXT_SUFFIXES


def _ingest_origin(
    source: Path,
    kind: str,
    title: str,
    extra: dict[str, str | list[str]],
) -> str:
    if not _omit_original_path(kind, source.suffix):
        return str(source)
    origin = extra.get("url") or extra.get("urls")
    if isinstance(origin, list):
        origin = origin[0] if origin else ""
    return str(origin or title or source.stem)


def _merge_extra(
    existing: dict,
    meta: dict[str, str | list[str]],
) -> dict[str, str | list[str]]:
    extra: dict[str, str | list[str]] = {}
    for key, value in existing.items():
        if key in _RESERVED_META_KEYS:
            continue
        extra[key] = value
    extra.update(meta)
    return extra


def append_log(root: Path, message: str) -> None:
    """Add a dated line to the activity log, creating it when absent."""
    path = root / LOG_FILE
    existing = path.read_text(encoding="utf-8") if path.exists() else "# Activity Log\n"
    if not existing.endswith("\n"):
        existing += "\n"
    path.write_text(f"{existing}[{_today()}] {message}\n", encoding="utf-8")


def manifest_row(root: Path, staged: Path, source_type: str) -> str:
    """The `_sources.md` row for a staged file, with a hash that was computed."""
    rel = staged.relative_to(root).as_posix()
    return f"| {rel} | {hash_file(staged)} | {clean_source_type(source_type)} | {_today()} | |\n"


def _render_schema(template: Path | None, domain: str, audience: str) -> str:
    if template is not None and template.is_file():
        text = template.read_text(encoding="utf-8")
    else:
        text = "# Wiki Schema\n\n## Identity\n\nA knowledge base about {DOMAIN}, for {AUDIENCE}.\n"
    return text.replace("{DOMAIN}", domain or "this project").replace(
        "{AUDIENCE}", audience or "whoever works on it"
    )


def _frontmatter(
    source_type: str,
    title: str,
    extra: dict[str, str | list[str]],
    original_path: str | None,
) -> str:
    """The ingest block. Every value is escaped here, not by the caller.

    `source_type` arrives already cleaned from `stage_source`, so quoting it is
    redundant today — and that is exactly the kind of guarantee that is one
    refactor away from being untrue. Escaping locally costs nothing and keeps
    the function safe to call with anything.
    """
    lines = [
        "---",
        f"source_type: {_yaml_scalar(source_type)}",
        f"title: {_yaml_scalar(title)}",
    ]
    if original_path is not None:
        lines.append(f"original_path: {_yaml_scalar(original_path)}")
    lines.append(f"ingest_date: {_today()}")
    for key, value in extra.items():
        if key in _RESERVED_META_KEYS:
            continue
        lines.append(f"{key}: {_yaml_field(value)}")
    lines.extend(["---", ""])
    return "\n".join(lines) + "\n"


def _unused_path(path: Path) -> Path:
    """*path*, or the first `-2`, `-3`, ... variant that is free.

    Ingesting the same filename twice is a real case — two `README.md` from
    different repos — and silently overwriting the first would lose a source
    the manifest still claims is there.
    """
    if not path.exists():
        return path
    for n in range(2, 100):
        candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(path)


def _write_if_absent(path: Path, content: str) -> None:
    if not path.exists():
        path.write_text(content, encoding="utf-8")


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()
