"""Offline configuration contract for the municipal crawler."""

import hashlib
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parent
EXTENSIONS = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".rtf", ".txt")


class ConfigError(ValueError):
    """A configuration file cannot be read or violates the contract."""


@dataclass(frozen=True)
class MunicipalityConfig:
    name: str
    state: str


@dataclass(frozen=True)
class DocumentConfig:
    extensions: tuple[str, ...]
    path_prefixes: tuple[str, ...]
    media_id_prefix: str | None


@dataclass(frozen=True)
class ExclusionConfig:
    path_prefixes: tuple[str, ...]
    link_text: tuple[str, ...]


@dataclass(frozen=True)
class CrawlConfig:
    max_pages: int
    max_documents: int
    delay_seconds: float


@dataclass(frozen=True)
class OutputConfig:
    directory: Path


@dataclass(frozen=True)
class CrawlerConfig:
    schema_version: int
    municipality: MunicipalityConfig
    start_urls: tuple[str, ...]
    allowed_hosts: frozenset[str]
    documents: DocumentConfig
    exclude: ExclusionConfig
    crawl: CrawlConfig
    output: OutputConfig


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _object(value, name, required=(), optional=()):
    if not isinstance(value, dict):
        raise ConfigError(f"{name or 'root'} must be an object")
    prefix = f"{name}." if name else ""
    for key in required:
        if key not in value:
            raise ConfigError(f"{prefix}{key} is required")
    for key in value:
        if key not in required and key not in optional:
            raise ConfigError(f"unknown field {prefix}{key}")
    return value


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ConfigError(f"{field} must be a nonempty string without NUL")
    return value.strip()


def _strings(value, field, *, required=False):
    if not isinstance(value, list) or (required and not value):
        raise ConfigError(f"{field} must be {'a nonempty' if required else 'an'} array of strings")
    return tuple(_text(item, f"{field}[{i}]") for i, item in enumerate(value))


def _prefix(value, field):
    path = _text(value, field)
    if (not re.fullmatch(r"/[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~-]+)*/?", path)
            or any(part in (".", "..") for part in path.split("/"))):
        raise ConfigError(f"{field} must be a literal absolute route such as /media/")
    return path.rstrip("/")


def _prefixes(section, name):
    field = f"{name}.path_prefixes"
    items = _strings(section.get("path_prefixes", []), field)
    return tuple(_prefix(item, f"{field}[{i}]") for i, item in enumerate(items))


def _hosts(value):
    hosts = _strings(value, "allowed_hosts", required=True)
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    for i, host in enumerate(hosts):
        parts = host.lower().split(".")
        if (len(host) > 253 or len(parts) < 2 or not host.isascii()
                or not parts[-1].isalpha()
                or not all(re.fullmatch(label, part) for part in parts)):
            raise ConfigError(f"allowed_hosts[{i}] must be an exact DNS hostname")
    return frozenset(host.lower() for host in hosts)


def _check_seed(url, field, hosts, excluded):
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise ConfigError(f"{field} is malformed") from exc
    if (parsed.scheme != "https" or not parsed.netloc or not parsed.netloc.isascii()
            or re.search(r"[\s\\\x00-\x1f\x7f]", url)
            or parsed.netloc.lower() not in (parsed.hostname, f"{parsed.hostname}:443")):
        raise ConfigError(f"{field} requires an HTTPS URL without credentials or nonstandard ports")
    if parsed.hostname not in hosts:
        raise ConfigError(f"{field} hostname must be in allowed_hosts")
    path = parsed.path
    if ("//" in path or "%" in path or any(p in (".", "..") for p in path.split("/"))):
        raise ConfigError(f"{field} requires an unambiguous path without escapes or dot segments")
    if any(path == rule or path.startswith(rule + "/") for rule in excluded):
        raise ConfigError(f"{field} matches exclude.path_prefixes")


PUBLICATION_LOCK = ".publication.lock"


def reserved_output_part(part: str) -> bool:
    """Reserve internal names even on case-insensitive project volumes."""
    name = part.casefold()
    return (name in {PUBLICATION_LOCK, ".publisher.lock", ".checkpoints", ".checkpoint.lock"}
            or name.startswith(".publishing-"))


def _directory(value):
    field = "output.directory"
    raw = _text(value, field)
    parts = raw.split("/")
    if (len(parts) < 2 or parts[0] != "output" or "\\" in raw or ":" in raw
            or any(p in ("", ".", "..") for p in parts)):
        raise ConfigError(f"{field} must be a relative path below output/ such as output/town-a")
    if any(reserved_output_part(part) for part in parts[1:]):
        raise ConfigError(f"{field} contains a reserved name")
    root = PROJECT_ROOT / "output"
    try:
        target = PROJECT_ROOT
        for part in parts:
            target = target / part
            if target.is_symlink():
                raise ConfigError(f"{field} cannot contain symlinks")
            if target.exists() and not target.is_dir():
                raise ConfigError(f"{field} conflicts with an existing file")
        target = target.resolve()
        if root not in target.parents:
            raise ConfigError(f"{field} escapes the designated output root")
    except (OSError, RuntimeError) as exc:
        raise ConfigError(f"{field} cannot be resolved") from exc
    return target


def load_config(config_path: str | Path) -> CrawlerConfig:
    """Read a UTF-8 JSON file without creating files or launching a browser."""
    try:
        data = json.loads(Path(config_path).read_text(encoding="utf-8"),
                          object_pairs_hook=_unique_object)
    except ConfigError:
        raise
    except (OSError, ValueError, RecursionError) as exc:
        raise ConfigError(f"cannot read configuration {config_path}: {exc}") from exc

    _object(data, "", ("schema_version", "municipality", "start_urls", "allowed_hosts",
                       "crawl", "output"), ("documents", "exclude"))
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ConfigError("schema_version must be integer 1")
    town = _object(data["municipality"], "municipality", ("name",), ("state",))
    municipality = MunicipalityConfig(
        _text(town["name"], "municipality.name"),
        _text(town["state"], "municipality.state") if "state" in town else "",
    )
    docs = _object(data.get("documents", {}), "documents",
                   optional=("extensions", "path_prefixes", "media_id_prefix"))
    extensions = _strings(docs.get("extensions", list(EXTENSIONS)), "documents.extensions")
    for i, ext in enumerate(extensions):
        if ext.lower() not in EXTENSIONS:
            raise ConfigError(f"documents.extensions[{i}] is unsupported")
    media = docs.get("media_id_prefix")
    documents = DocumentConfig(
        tuple(ext.lower() for ext in extensions), _prefixes(docs, "documents"),
        None if media is None else _prefix(media, "documents.media_id_prefix"),
    )
    skip = _object(data.get("exclude", {}), "exclude", optional=("path_prefixes", "link_text"))
    exclude = ExclusionConfig(_prefixes(skip, "exclude"),
                              _strings(skip.get("link_text", []), "exclude.link_text"))
    hosts = _hosts(data["allowed_hosts"])
    seeds = _strings(data["start_urls"], "start_urls", required=True)
    for i, url in enumerate(seeds):
        _check_seed(url, f"start_urls[{i}]", hosts, exclude.path_prefixes)

    limits = ("max_pages", "max_documents")
    crawl = _object(data["crawl"], "crawl", limits, ("delay_seconds",))
    for key in limits:
        if type(crawl[key]) is not int or crawl[key] <= 0:
            raise ConfigError(f"crawl.{key} must be a positive integer")
    delay = crawl.get("delay_seconds", 1.0)
    if type(delay) not in (int, float) or not 0.5 <= delay <= sys.float_info.max:
        raise ConfigError("crawl.delay_seconds must be finite and at least 0.5")
    output = _object(data["output"], "output", ("directory",))
    return CrawlerConfig(
        1, municipality, seeds, hosts, documents, exclude,
        CrawlConfig(crawl["max_pages"], crawl["max_documents"], float(delay)),
        OutputConfig(_directory(output["directory"])),
    )


def config_fingerprint(config: CrawlerConfig) -> str:
    """Hash validated settings independently of the checkout's absolute location."""
    data = asdict(config)
    data["allowed_hosts"] = sorted(config.allowed_hosts)
    data["output"]["directory"] = config.output.directory.relative_to(PROJECT_ROOT / "output").as_posix()
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
