"""Codebase analyzer: turns an uploaded Python project (.zip) into searchable chunks.

Uses Python's `ast` module to read the code WITHOUT running it, and extracts:
routes (FastAPI/Flask decorators), models (SQLAlchemy / Pydantic classes), imports and
the dependency graph between files. It then produces:
  - an architecture overview (all routes, all models, dependencies, structure)
  - one summary chunk per file
  - README / requirements chunks
  - raw source windows (so questions about exact code can still be answered)
"""
import ast
import sys
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from app.services.chunking import ChunkData

SKIP_DIRS = {
    ".git", "venv", ".venv", "env", "node_modules", "__pycache__", "site-packages",
    "dist", "build", ".idea", ".mypy_cache", ".pytest_cache",
}
MAX_FILES = 3000
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_FILE_BYTES = 1024 * 1024
MAX_SOURCE_CHUNKS = 600
SOURCE_WINDOW = 1200

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head"}
ROUTE_DECORATORS = HTTP_METHODS | {"route", "api_route", "websocket"}
MODEL_BASES = {"Base", "DeclarativeBase", "Model", "SQLModel"}
SCHEMA_BASES = {"BaseModel"}
FIELD_CALLS = {"Column", "mapped_column", "relationship", "Field"}
APP_FACTORIES = {"FastAPI", "Flask", "Celery", "APIRouter", "Blueprint"}


@dataclass
class FileInfo:
    path: str
    lines: int = 0
    doc: str = ""
    import_stmts: list = field(default_factory=list)  # (level, module, [names])
    routes: list = field(default_factory=list)        # (METHOD, path, function)
    models: list = field(default_factory=list)        # (class, kind, table, [fields])
    classes: list = field(default_factory=list)
    functions: list = field(default_factory=list)
    entry_points: list = field(default_factory=list)
    includes: list = field(default_factory=list)
    deps: set = field(default_factory=set)            # project files this file imports
    externals: set = field(default_factory=set)       # third-party packages


# ----------------------------------------------------------------------------- reading
def read_project(zip_path: str) -> dict[str, str]:
    """Read the useful files of a zip into memory. Nothing is extracted to disk,
    so there is no zip-slip risk."""
    files: dict[str, str] = {}
    total = 0
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            p = PurePosixPath(info.filename.replace("\\", "/"))
            if p.is_absolute() or ".." in p.parts or any(part in SKIP_DIRS for part in p.parts):
                continue
            name = p.name.lower()
            wanted = p.suffix == ".py" or name.startswith("readme") or name in {"requirements.txt", "pyproject.toml"}
            if not wanted or info.file_size > MAX_FILE_BYTES:
                continue
            total += info.file_size
            if total > MAX_TOTAL_BYTES or len(files) >= MAX_FILES:
                break
            files[str(p)] = zf.read(info).decode("utf-8", errors="replace")

    # GitHub zips wrap everything in "repo-main/": strip that common first folder
    parts = [path.split("/") for path in files]
    if parts and all(len(p) > 1 for p in parts) and len({p[0] for p in parts}) == 1:
        files = {"/".join(path.split("/")[1:]): text for path, text in files.items()}
    return files


# ----------------------------------------------------------------------------- AST helpers
def _call_name(call: ast.Call) -> str:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return ""


def _const_str(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _kw(call: ast.Call, name: str):
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _base_name(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _base_name(node.value)
    return ""


def _route_path(call: ast.Call) -> str | None:
    if call.args:
        return _const_str(call.args[0])
    return _const_str(_kw(call, "path"))


def _route_methods(call: ast.Call) -> str:
    methods = _kw(call, "methods")
    if isinstance(methods, (ast.List, ast.Tuple)):
        names = [_const_str(e) for e in methods.elts]
        names = [n.upper() for n in names if n]
        if names:
            return "/".join(names)
    return "GET"


def analyze_source(path: str, source: str) -> FileInfo | None:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None

    info = FileInfo(path=path, lines=source.count("\n") + 1)
    info.doc = (ast.get_docstring(tree) or "").strip().split("\n")[0][:200]
    prefixes: dict[str, str] = {}  # router variable -> its prefix

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                info.import_stmts.append((0, alias.name, []))
        elif isinstance(node, ast.ImportFrom):
            info.import_stmts.append((node.level, node.module or "", [a.name for a in node.names]))
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            factory = _call_name(node.value)
            if factory in APP_FACTORIES:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        info.entry_points.append(f"{target.id} = {factory}(...)")
                        if factory in {"APIRouter", "Blueprint"}:
                            prefix = _const_str(_kw(node.value, "prefix")) or _const_str(_kw(node.value, "url_prefix"))
                            prefixes[target.id] = prefix or ""
        elif isinstance(node, ast.Call) and _call_name(node) == "include_router" and node.args:
            prefix = _const_str(_kw(node, "prefix")) or ""
            info.includes.append(f"{_base_name(node.args[0]) or '?'} (prefix '{prefix}')")

    # routes: decorators like @router.get("/x") or @app.route("/x", methods=[...])
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)):
                continue
            attr = dec.func.attr
            if attr not in ROUTE_DECORATORS:
                continue
            route = _route_path(dec)
            if route is None:
                continue
            owner = dec.func.value.id if isinstance(dec.func.value, ast.Name) else ""
            method = attr.upper() if attr in HTTP_METHODS else _route_methods(dec)
            info.routes.append((method, prefixes.get(owner, "") + route, node.name))

    # classes (models/schemas) and top-level functions
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            info.classes.append(node.name)
            bases = {_base_name(b) for b in node.bases}
            kind = "model" if bases & MODEL_BASES else "schema" if bases & SCHEMA_BASES else None
            if not kind:
                continue
            table, fields = None, []
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    fields.append(item.target.id)
                elif isinstance(item, ast.Assign) and isinstance(item.targets[0], ast.Name):
                    name = item.targets[0].id
                    if name == "__tablename__":
                        table = _const_str(item.value)
                    elif isinstance(item.value, ast.Call) and _call_name(item.value) in FIELD_CALLS:
                        fields.append(name)
            info.models.append((node.name, kind, table, fields[:25]))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            info.functions.append(node.name)
    return info


# ----------------------------------------------------------------------------- dependency graph
def _module_map(paths: list[str]) -> dict[str, str]:
    """module name -> file path. Also registers suffixes ('backend.app.x' also as 'app.x')
    because uploaded projects often have an extra top folder."""
    full, suffixes = {}, {}
    for path in paths:
        if not path.endswith(".py"):
            continue
        parts = path[:-3].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if not parts:
            continue
        full[".".join(parts)] = path
        for i in range(1, len(parts) - 1):
            suffixes.setdefault(".".join(parts[i:]), path)
    return {**suffixes, **full}


def _resolve_dependencies(infos: list[FileInfo]) -> None:
    mapping = _module_map([i.path for i in infos])
    internal_tops = {key.split(".")[0] for key in mapping}
    for info in infos:
        package = info.path.split("/")[:-1]
        for level, module, names in info.import_stmts:
            if level:
                base = package[: max(len(package) - (level - 1), 0)]
                parts = base + (module.split(".") if module else [])
            else:
                parts = module.split(".") if module else []
            if not parts:
                continue
            candidates = [".".join(parts + [n]) for n in names] + [".".join(parts)]
            hit = next((mapping[c] for c in candidates if c in mapping), None)
            if hit:
                if hit != info.path:
                    info.deps.add(hit)
            elif level == 0:
                top = parts[0]
                if top not in sys.stdlib_module_names and top not in internal_tops:
                    info.externals.add(top)


# ----------------------------------------------------------------------------- chunk builders
def _pack(title: str, lines: list[str], max_chars: int = 1500) -> list[ChunkData]:
    chunks, current, size = [], [], 0
    for line in lines:
        if size + len(line) > max_chars and current:
            chunks.append(current)
            current, size = [], 0
        current.append(line)
        size += len(line) + 1
    if current:
        chunks.append(current)
    out = []
    for i, group in enumerate(chunks, start=1):
        label = title if len(chunks) == 1 else f"{title} (part {i} of {len(chunks)})"
        out.append(ChunkData(content=f"{label}\n" + "\n".join(group), section=f"Architecture: {title}"))
    return out


def _file_chunk(info: FileInfo) -> ChunkData:
    lines = [f"File: {info.path} ({info.lines} lines)"]
    if info.doc:
        lines.append(f"Purpose: {info.doc}")
    if info.entry_points:
        lines.append("Creates: " + "; ".join(info.entry_points[:6]))
    if info.includes:
        lines.append("Includes routers: " + "; ".join(info.includes[:10]))
    if info.routes:
        lines.append("Routes:")
        lines += [f"- {m} {p} -> {fn}()" for m, p, fn in info.routes[:15]]
    model_names = set()
    for cls, kind, table, fields in info.models:
        model_names.add(cls)
        where = f" (table '{table}')" if table else ""
        lines.append(f"{kind.title()} {cls}{where}: {', '.join(fields)}")
    other = [c for c in info.classes if c not in model_names]
    if other:
        lines.append("Classes: " + ", ".join(other[:15]))
    if info.functions:
        lines.append("Functions: " + ", ".join(info.functions[:20]))
    if info.deps:
        lines.append("Imports project files: " + ", ".join(sorted(info.deps)[:12]))
    if info.externals:
        lines.append("External packages: " + ", ".join(sorted(info.externals)[:15]))
    return ChunkData(content="\n".join(lines)[:1800], section=info.path)


def _overview_chunks(infos: list[FileInfo]) -> list[ChunkData]:
    out: list[ChunkData] = []

    # structure
    by_dir: dict[str, list[str]] = defaultdict(list)
    for info in infos:
        folder = str(PurePosixPath(info.path).parent)
        by_dir[folder].append(f"{PurePosixPath(info.path).name} ({info.lines})")
    structure = [f"{folder}/: {', '.join(names)}" for folder, names in sorted(by_dir.items())]
    entries = [f"{i.path}: {e}" for i in infos for e in i.entry_points]
    out += _pack("Project structure", [f"{len(infos)} Python files."] + structure + (["Entry points:"] + entries if entries else []))

    # routes
    routes = [f"{m} {p} -> {i.path}::{fn}()" for i in infos for m, p, fn in i.routes]
    wiring = [f"{i.path} includes router {inc}" for i in infos for inc in i.includes]
    if routes:
        out += _pack("API routes", [f"{len(routes)} routes in total."] + routes + wiring)

    # models
    models = []
    for i in infos:
        for cls, kind, table, fields in i.models:
            where = f" table '{table}'" if table else ""
            models.append(f"{kind} {cls}{where} in {i.path}: {', '.join(fields)}")
    if models:
        out += _pack("Data models and schemas", models)

    # dependencies
    usage = Counter(pkg for i in infos for pkg in i.externals)
    edges = [f"{i.path} -> {', '.join(sorted(i.deps))}" for i in infos if i.deps]
    deps_lines = ["External packages (files using each): " + ", ".join(f"{p} ({n})" for p, n in usage.most_common(40))]
    out += _pack("Dependencies", deps_lines + ["Internal imports between files:"] + edges)
    return out


def _windows(source: str, size: int = SOURCE_WINDOW):
    out, buf, length, start = [], [], 0, 1
    for number, line in enumerate(source.splitlines(), start=1):
        if length + len(line) + 1 > size and buf:
            out.append((start, number - 1, "\n".join(buf)))
            buf, length, start = [], 0, number
        buf.append(line)
        length += len(line) + 1
    if buf:
        out.append((start, start + len(buf) - 1, "\n".join(buf)))
    return [w for w in out if w[2].strip()]


def analyze_project(files: dict[str, str]) -> list[ChunkData]:
    infos = []
    for path, source in sorted(files.items()):
        if path.endswith(".py"):
            info = analyze_source(path, source)
            if info:
                infos.append(info)
    if not infos:
        raise ValueError("No parsable Python files were found in this zip.")
    _resolve_dependencies(infos)

    chunks = _overview_chunks(infos)
    chunks += [_file_chunk(info) for info in infos]

    for path, text in sorted(files.items()):
        name = PurePosixPath(path).name.lower()
        if name.startswith("readme"):
            chunks.append(ChunkData(content=f"README ({path})\n{text[:2500]}", section=path))
        elif name in {"requirements.txt", "pyproject.toml"}:
            chunks.append(ChunkData(content=f"{path}\n{text[:1500]}", section=path))

    source_chunks = 0
    for info in infos:
        for start, end, text in _windows(files[info.path]):
            if source_chunks >= MAX_SOURCE_CHUNKS:
                return chunks
            chunks.append(ChunkData(content=f"# {info.path} lines {start}-{end}\n{text}", section=f"{info.path}:{start}-{end}"))
            source_chunks += 1
    return chunks


def analyze_zip(zip_path: str) -> list[ChunkData]:
    return analyze_project(read_project(zip_path))
