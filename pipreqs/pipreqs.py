#!/usr/bin/env python
"""pipreqs - Generate pip requirements.txt file based on imports

Usage:
    pipreqs [options] [<path>]

Arguments:
    <path>                The path to the directory containing the application
                          files for which a requirements file should be
                          generated (defaults to the current working
                          directory).

Options:
    --use-local           Use ONLY local package info instead of querying PyPI.
    --mapping-file <file>  Add or override import-to-package mappings from a file.
    --pypi-server <url>   Use custom PyPi server. Both the JSON API
                          (e.g. https://pypi.org/pypi/) and simple index
                          URLs ending in /simple/ are supported.
    --proxy <url>         Use Proxy, parameter will be passed to requests
                          library. You can also just set the environments
                          parameter in your terminal:
                          $ export HTTP_PROXY="http://10.10.1.10:3128"
                          $ export HTTPS_PROXY="https://10.10.1.10:1080"
    --debug               Print debug information
    --ignore <dirs>...    Ignore extra directories, each separated by a comma
    --ignore-errors       Ignore errors while scanning files
    --no-follow-links     Do not follow symbolic links in the project
    --encoding <charset>  Use encoding parameter for file open
    --savepath <file>     Save the list of requirements in the given file
    --print               Output the list of requirements in the standard
                          output
    --force               Overwrite existing requirements file
    --diff <file>         Compare modules in requirements.txt to project
                          imports
    --clean <file>        Clean up requirements.txt by removing modules
                          that are not imported in project
    --mode <scheme>       Enables dynamic versioning with <compat>,
                          <gt> or <no-pin> schemes.
                          <compat> | e.g. Flask~=1.1.2
                          <gt>     | e.g. Flask>=1.1.2
                          <no-pin> | e.g. Flask
    --scan-notebooks      Look for imports in jupyter notebook files.
"""
from contextlib import contextmanager
import importlib.metadata
import html
import json
import os
import platform
import sys
import re
import logging
import ast
import traceback
import tokenize
from docopt import docopt
import requests
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version
from yarg import json2package
from yarg.exceptions import HTTPError

from pipreqs import __version__

REGEXP = [re.compile(r"^import (.+)$"), re.compile(r"^from ((?!\.+).*?) import (?:.*)$")]
DEFAULT_EXTENSIONS = [".py", ".pyw"]
# Matched by folder name at any depth, so only list names that are never real
# packages: "build" or "dist" would hide e.g. pypa/build's src/build.
DEFAULT_IGNORE_DIRS = [
    ".bzr",
    ".direnv",
    ".eggs",
    ".git",
    ".hg",
    ".ipynb_checkpoints",
    ".mypy_cache",
    ".nox",
    ".pants.d",
    ".pytest_cache",
    ".pytype",
    ".ruff_cache",
    ".svn",
    ".tox",
    ".venv",
    "__pycache__",
    "__pypackages__",
    "buck-out",
    "env",
    "node_modules",
    "venv",
]

scan_noteboooks = False


class NbconvertNotInstalled(ImportError):
    default_message = (
        "In order to scan jupyter notebooks, please install the nbconvert and ipython libraries"
    )

    def __init__(self, message=default_message):
        super().__init__(message)


@contextmanager
def _open(filename=None, mode="r"):
    """Open a file or ``sys.stdout`` depending on the provided filename.

    Args:
        filename (str): The path to the file that should be opened. If
            ``None`` or ``'-'``, ``sys.stdout`` or ``sys.stdin`` is
            returned depending on the desired mode. Defaults to ``None``.
        mode (str): The mode that should be used to open the file.

    Yields:
        A file handle.

    """
    if not filename or filename == "-":
        if not mode or "r" in mode:
            file = sys.stdin
        elif "w" in mode:
            file = sys.stdout
        else:
            raise ValueError("Invalid mode for file: {}".format(mode))
    else:
        # newline="" keeps the "\n" we write from being turned into "\r\n"
        # on Windows, so the generated requirements.txt uses LF everywhere.
        if "b" in mode:
            file = open(filename, mode)
        else:
            file = open(filename, mode, newline="", encoding="utf-8")

    try:
        yield file
    finally:
        if file not in (sys.stdin, sys.stdout):
            file.close()


# Namespace packages shared by many distributions, where the top-level name
# alone doesn't say which package is needed.
NAMESPACE_PARENTS = (
    "google",
    "google.cloud",
    "opentelemetry",
    "opentelemetry.sdk",
    "opentelemetry.exporter",
    "opentelemetry.exporter.otlp",
    "opentelemetry.exporter.otlp.proto",
    "opentelemetry.exporter.zipkin.proto",
    "opentelemetry.instrumentation",
    "opentelemetry.propagators",
)
GOOGLE_PACKAGES = {
    "protobuf": "protobuf",
    "auth": "google_auth",
    "oauth2": "google_auth",
    "api_core": "google_api_core",
    "generativeai": "google_generativeai",
    "genai": "google_genai",
}
# google.cloud.<module> whose distribution isn't simply google-cloud-<module>
GOOGLE_CLOUD_PACKAGES = {
    "secretmanager": "google_cloud_secret_manager",
    "resourcemanager": "google_cloud_resource_manager",
}
# OpenTelemetry namespace packages. Explicit mapping from full dotted import
# prefix to PyPI distribution name (dist-info uses underscores). Longest matching
# prefix wins. Everything else falls back to opentelemetry_api.
#
# Note: instrumentation submodules use the convention
# ``opentelemetry.instrumentation.<x> -> opentelemetry_instrumentation_<x>``
# (handled in get_import_package), except the base package's own modules
# (instrumentor, utils) which map to opentelemetry_instrumentation.
OPENTELEMETRY_PACKAGES = {
    # OpenTelemetry API package
    "opentelemetry.trace": "opentelemetry_api",
    "opentelemetry.metrics": "opentelemetry_api",
    "opentelemetry.baggage": "opentelemetry_api",
    "opentelemetry.context": "opentelemetry_api",
    "opentelemetry.propagate": "opentelemetry_api",
    "opentelemetry._logs": "opentelemetry_api",
    "opentelemetry.attributes": "opentelemetry_api",
    "opentelemetry.environment_variables": "opentelemetry_api",
    "opentelemetry.version": "opentelemetry_api",
    # Instrumentation base package own modules (exceptions)
    "opentelemetry.instrumentation.instrumentor": "opentelemetry_instrumentation",
    "opentelemetry.instrumentation.utils": "opentelemetry_instrumentation",
    # SDK package (any depth)
    "opentelemetry.sdk": "opentelemetry_sdk",
    # Semantic conventions (import path is opentelemetry.semconv)
    "opentelemetry.semconv": "opentelemetry_semantic_conventions",
    # Proto
    "opentelemetry.proto": "opentelemetry_proto",
    # Exporter packages
    "opentelemetry.exporter.otlp.proto.grpc": "opentelemetry_exporter_otlp_proto_grpc",
    "opentelemetry.exporter.otlp.proto.http": "opentelemetry_exporter_otlp_proto_http",
    "opentelemetry.exporter.prometheus": "opentelemetry_exporter_prometheus",
    "opentelemetry.exporter.jaeger.thrift": "opentelemetry_exporter_jaeger_thrift",
    "opentelemetry.exporter.zipkin.json": "opentelemetry_exporter_zipkin_json",
    "opentelemetry.exporter.zipkin.proto.http": "opentelemetry_exporter_zipkin_proto_http",
    # Propagator packages (plural import path: opentelemetry.propagators.*)
    "opentelemetry.propagators.aws": "opentelemetry_propagator_aws_xray",
    "opentelemetry.propagators.b3": "opentelemetry_propagator_b3",
}


def get_import_package(name):
    """Reduce a dotted import to the name used to look up its package.

    Normally that's the top-level module (``django.conf`` -> ``django``), but
    for namespaced namespaces it is the distribution, e.g.
    ``google.cloud.storage`` -> ``google_cloud_storage`` and
    ``opentelemetry.sdk.trace`` -> ``opentelemetry_sdk``. Anything not
    recognised falls back to the top-level name.
    """
    parts = name.split(".")
    if parts[0] == "google":
        if len(parts) < 2:
            return parts[0]
        if parts[1] == "cloud" and len(parts) > 2 and parts[2].isidentifier():
            # Strip API version suffixes: pubsub_v1 -> pubsub, vision_v1p3beta1 -> vision
            module = re.sub(r"_v\d+\w*$", "", parts[2])
            return GOOGLE_CLOUD_PACKAGES.get(module, "google_cloud_" + module)
        return GOOGLE_PACKAGES.get(parts[1], parts[0])
    if parts[0] == "opentelemetry":
        # Bare opentelemetry -> opentelemetry_api
        if len(parts) == 1:
            return "opentelemetry_api"
        # Check explicit dict entries (longest prefix wins, excludes bare
        # opentelemetry which is handled above).
        for i in range(len(parts), 1, -1):
            prefix = ".".join(parts[:i])
            if prefix in OPENTELEMETRY_PACKAGES:
                return OPENTELEMETRY_PACKAGES[prefix]
        # Convention: opentelemetry.instrumentation.<x> ->
        # opentelemetry_instrumentation_<x> (covers fastapi, redis, flask,
        # django, requests, etc. without listing each one).
        if parts[1] == "instrumentation":
            if len(parts) == 2:
                return "opentelemetry_instrumentation"
            return "opentelemetry_instrumentation_" + parts[2]
        return "opentelemetry_api"
    return parts[0]


def get_all_imports(path, encoding="utf-8", extra_ignore_dirs=None, follow_links=True, ignore_errors=False):
    imports = set()
    raw_imports = set()
    import_sources = {}
    candidates = []
    # Local module name -> where it comes from, and whether a plain top-level
    # import can load it (False for modules inside a nested regular package)
    local_sources = {}
    ignore_dirs = DEFAULT_IGNORE_DIRS[:]

    if extra_ignore_dirs:
        ignore_dirs_parsed = []
        for e in extra_ignore_dirs:
            ignore_dirs_parsed.append(os.path.basename(os.path.realpath(e)))
        ignore_dirs.extend(ignore_dirs_parsed)

    extensions = get_file_extensions()

    # Scanning a package directory itself (pipreqs mypkg/, or running it
    # inside mypkg/): absolute self-imports (import mypkg.sub) are local,
    # but the walk below only registers names found inside the root. The
    # __init__.py check keeps a plain project folder that merely shares
    # an external package's name from hiding that import.
    if os.path.isfile(os.path.join(path, "__init__.py")):
        candidates.append(os.path.basename(os.path.abspath(path)))

    walk = os.walk(path, followlinks=follow_links)
    for root, dirs, files in walk:
        dirs[:] = [d for d in dirs if d not in ignore_dirs]

        py_files = [file for file in files if file_ext_is_allowed(file, DEFAULT_EXTENSIONS)]
        rel_root = os.path.relpath(root, path)
        # Modules in a nested regular package are only importable through the
        # package, so they can't be what a top-level import of the same name loads
        in_package = root != path and "__init__.py" in files
        if root != path and py_files:
            # Only the first path segment is importable from the scan root;
            # src-layout trees resolve one level deeper (PEP 621 convention).
            parts = rel_root.split(os.sep)
            top_level = parts[1] if parts[0] == "src" and len(parts) > 1 else parts[0]
            if top_level and top_level != os.curdir:
                candidates.append(top_level)
                local_sources.setdefault(top_level, []).append((top_level, True))
            # A nested regular package is importable by scripts sitting next
            # to it (app/main.py doing "import helpers"), so keep it local too.
            # Plain nested folders like tests/numpy/ don't hide real imports.
            if "__init__.py" in files:
                candidates.append(os.path.basename(root))
                parent = os.path.dirname(root)
                parent_is_package = parent != path and os.path.isfile(os.path.join(parent, "__init__.py"))
                local_sources.setdefault(os.path.basename(root), []).append(
                    (rel_root, not parent_is_package)
                )
        for filename in py_files:
            name = os.path.splitext(filename)[0]
            candidates.append(name)
            source = os.path.normpath(os.path.join(rel_root, filename))
            local_sources.setdefault(name, []).append((source, not in_package))

        # Scripts like bin/mytool often have no extension, just a python shebang
        scripts = {
            os.path.join(root, fn)
            for fn in files
            if not os.path.splitext(fn)[1] and _has_python_shebang(os.path.join(root, fn))
        }
        files = [fn for fn in files if file_ext_is_allowed(fn, extensions)]

        for file_name in [os.path.join(root, fn) for fn in files] + sorted(scripts):
            try:
                contents = read_file_content(file_name, encoding)
                try:
                    tree = ast.parse(contents)
                except SyntaxError:
                    if file_name not in scripts:
                        raise
                    # Not asked for explicitly, so an old python2 script shouldn't stop the run
                    logging.warning("Skipping script that isn't valid Python 3: %s" % file_name)
                    continue
                file_imports = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for subnode in node.names:
                            file_imports.add(subnode.name)
                    elif isinstance(node, ast.ImportFrom):
                        if node.level:
                            continue
                        if node.module in NAMESPACE_PARENTS:
                            # ``from google.cloud import storage``: the package is in the names
                            for subnode in node.names:
                                file_imports.add("{0}.{1}".format(node.module, subnode.name))
                        else:
                            file_imports.add(node.module)
                raw_imports |= file_imports
                for name in file_imports:
                    import_sources.setdefault(get_import_package(name), set()).add(file_name)
            except Exception as exc:
                if ignore_errors:
                    traceback.print_exc()
                    logging.warning("Failed on file: %s" % file_name)
                    continue
                else:
                    logging.error("Failed on file: %s" % file_name)
                    raise exc

    # Clean up imports
    for name in raw_imports:
        # Cleanup: We only want to first part of the import.
        # Ex: from django.conf --> django.conf. But we only want django
        # as an import. Namespace packages such as google.cloud.* are the
        # exception, see get_import_package.
        imports.add(get_import_package(name))

    shadowed = set(candidates) & imports
    packages = imports - shadowed
    for name in sorted(shadowed, key=str.lower):
        sources = local_sources.get(name, [])
        if sources and not any(importable for _, importable in sources):
            # e.g. util/yaml.py in a package hides "import yaml" (PyYAML), but
            # Python would never load it for that import (issue #73)
            logging.warning(
                'Import "%s" is left out because of the local module %s, which a top-level '
                '"import %s" would not load. If it is an external package, rename the local '
                "module or skip its directory with --ignore.",
                name,
                ", ".join(sorted(src for src, _ in sources)),
                name,
            )
    logging.debug("Found packages: {0}".format(packages))

    with open(join("stdlib"), "r", encoding="utf-8") as f:
        data = {x.strip() for x in f}

    packages -= data
    for name in sorted(packages, key=str.lower):
        logging.debug('Import "%s" found in: %s', name, ", ".join(sorted(import_sources.get(name, ()))))

    return list(packages)


def _has_python_shebang(file_name):
    """Return True if the file starts with a shebang that runs python."""
    try:
        with open(file_name, "rb") as f:
            first_line = f.readline(256)
    except OSError:
        return False
    return first_line.startswith(b"#!") and b"python" in first_line


def get_file_extensions():
    return DEFAULT_EXTENSIONS + [".ipynb"] if scan_noteboooks else DEFAULT_EXTENSIONS


def read_file_content(file_name: str, encoding="utf-8"):
    if file_ext_is_allowed(file_name, DEFAULT_EXTENSIONS + [""]):
        if encoding == "utf-8":
            f = tokenize.open(file_name)
        else:
            f = open(file_name, "r", encoding=encoding)
        with f:
            contents = f.read()
    elif file_ext_is_allowed(file_name, [".ipynb"]) and scan_noteboooks:
        contents = ipynb_2_py(file_name, encoding=encoding)
    return contents


def file_ext_is_allowed(file_name, acceptable):
    return os.path.splitext(file_name)[1] in acceptable


def ipynb_2_py(file_name, encoding="utf-8"):
    """

    Args:
        file_name (str): notebook file path to parse as python script
        encoding  (str): encoding of file

    Returns:
        str: parsed string

    """
    exporter = PythonExporter()
    (body, _) = exporter.from_filename(file_name)

    return body.encode(encoding)


def generate_requirements_file(path, imports, symbol):
    with _open(path, "w") as out_file:
        logging.debug(
            "Writing {num} requirements: {imports} to {file}".format(
                num=len(imports), file=path, imports=", ".join([x["name"] for x in imports])
            )
        )
        fmt = "{name}" + symbol + "{version}"
        out_file.write(
            "\n".join(
                fmt.format(**item) if item["version"] else "{name}".format(**item)
                for item in imports
            )
            + "\n"
        )


def output_requirements(imports, symbol):
    generate_requirements_file("-", imports, symbol)


def _deduplicate_imports(imports):
    result = []
    seen = {}

    for item in imports:
        name = item["name"]
        key = _normalize_name(name)
        if key in seen:
            existing = result[seen[key]]
            if not existing["version"] and item["version"]:
                result[seen[key]] = item
            continue

        seen[key] = len(result)
        result.append(item)

    return result


def _split_extras(name):
    """Split ``requests[security]`` into ``("requests", "[security]")``.

    Extras (PEP 508) qualify a distribution but are not part of its name,
    so local and package-index lookups use the base name and the extras
    are re-attached to the reported requirement. Names without extras
    return an empty second element.
    """
    match = re.match(r"^([^\[\s]+)\s*(\[[^\]]*\])?$", name.strip())
    if not match:
        return name.strip(), ""
    return match.group(1), re.sub(r"\s+", "", match.group(2) or "")


def get_imports_info(imports, pypi_server="https://pypi.python.org/pypi/", proxy=None):
    result = []

    for item in imports:
        # The index only knows the base distribution, not its extras
        base_name, _ = _split_extras(item)
        try:
            logging.warning(
                'Import named "%s" not found locally. ' "Trying to resolve it at the PyPI server.",
                item,
            )
            if _is_simple_index(pypi_server):
                name, version, url = _get_simple_index_info(base_name, pypi_server, proxy)
            else:
                response = requests.get(
                    "{0}{1}/json".format(pypi_server, base_name), proxies=proxy, timeout=PYPI_TIMEOUT
                )
                if response.status_code != 200:
                    raise HTTPError(status_code=response.status_code, reason=response.reason)
                content = response.content
                if hasattr(content, "decode"):
                    content = content.decode()
                data = json2package(content)
                releases = json.loads(content).get("releases") or {}
                version = _latest_compatible_release(releases) or data.latest_release_id
                name, url = data.name, data.pypi_url
        except requests.exceptions.Timeout:
            logging.warning('Timed out looking up "%s" on the package index, skipping it', item)
            continue
        except (HTTPError, requests.exceptions.ConnectionError):
            # ConnectionError also covers SSLError, e.g. a proxy or a bad
            # certificate, so one failing lookup doesn't stop the whole run.
            # It comes after Timeout, since ConnectTimeout is both.
            logging.warning('Package "%s" does not exist or network problems', item)
            continue
        logging.warning(
            'Import named "%s" was resolved to "%s:%s" package (%s).\n'
            "Please, verify manually the final list of requirements.txt "
            "to avoid possible dependency confusions.",
            item,
            name,
            version,
            url,
        )
        result.append({"name": item, "version": version})
    return result


# Seconds to wait for the package index before giving up on a lookup, so a
# slow or flaky connection can't hang pipreqs forever.
PYPI_TIMEOUT = 30

SIMPLE_INDEX_ACCEPT = "application/vnd.pypi.simple.v1+json, text/html;q=0.1"
SDIST_EXTENSIONS = (".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".zip")


def _is_simple_index(pypi_server):
    # pypi.org, Artifactory and Nexus use /simple/, devpi uses /+simple/
    return re.search(r"[/+]simple$", pypi_server.rstrip("/")) is not None


def _normalize_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _version_from_filename(filename, project):
    """Return the version encoded in a wheel or sdist file name, or None."""
    if filename.endswith(".whl"):
        parts = filename[: -len(".whl")].split("-")
        return parts[1] if len(parts) >= 5 else None
    for ext in SDIST_EXTENSIONS:
        if filename.endswith(ext):
            stem = filename[: -len(ext)]
            if "-" not in stem:
                return None
            name, version = stem.rsplit("-", 1)
            return version if _normalize_name(name) == project else None
    return None


def _latest_version(versions):
    """Pick the highest stable version, falling back to pre-releases."""
    parsed = []
    for v in versions:
        try:
            parsed.append((Version(v), v))
        except InvalidVersion:
            continue
    if not parsed:
        return None
    stable = [p for p in parsed if not p[0].is_prerelease]
    return max(stable or parsed)[1]


def _html_attr(attrs, name):
    match = re.search(r'\b{0}\s*=\s*"([^"]*)"'.format(re.escape(name)), attrs)
    return html.unescape(match.group(1)) if match else None


def _python_supported(requires_python, python_version=None):
    """Whether a Requires-Python spec allows the running (or given) Python."""
    if not requires_python:
        return True
    try:
        spec = SpecifierSet(requires_python)
    except InvalidSpecifier:
        return True
    return spec.contains(python_version or platform.python_version(), prereleases=True)


def _latest_compatible_release(releases, python_version=None):
    """Newest release in a PyPI JSON ``releases`` dict that has a non-yanked
    file supporting the given Python, or None if there isn't one."""
    versions = [
        version
        for version, files in releases.items()
        if any(not f.get("yanked") and _python_supported(f.get("requires_python"), python_version) for f in files)
    ]
    return _latest_version(versions)


def _get_simple_index_info(item, pypi_server, proxy=None):
    """Resolve the latest version of a package from a PEP 503/691 simple index."""
    project = _normalize_name(item)
    url = "{0}/{1}/".format(pypi_server.rstrip("/"), project)
    response = requests.get(url, headers={"Accept": SIMPLE_INDEX_ACCEPT}, proxies=proxy, timeout=PYPI_TIMEOUT)
    if response.status_code != 200:
        raise HTTPError(status_code=response.status_code, reason=response.reason)

    if "json" in response.headers.get("Content-Type", ""):
        data = response.json()
        name = data.get("name", item)
        files = [(f["filename"], f.get("requires-python")) for f in data.get("files", []) if not f.get("yanked")]
    else:
        name = item
        links = re.findall(r"<a\b([^>]*)>([^<]+)</a>", response.text, re.IGNORECASE)
        files = [
            (text.strip(), _html_attr(attrs, "data-requires-python"))
            for attrs, text in links
            if "data-yanked" not in attrs
        ]

    versions = {_version_from_filename(f, project) for f, requires in files if _python_supported(requires)}
    version = _latest_version(versions - {None})
    if version is None:
        # Nothing claims to support this Python, so fall back to the newest release
        version = _latest_version({_version_from_filename(f, project) for f, _ in files} - {None})
    if version is None:
        raise HTTPError(status_code=404, reason="No releases found")
    return name, version, url


def _top_level_modules_from_dist(dist):
    """Return top-level module names from top_level.txt or dist.files (RECORD)."""
    top_level = dist.read_text("top_level.txt")
    if top_level:
        return [m.strip() for m in top_level.strip().splitlines() if m.strip()]

    modules = []
    seen = set()
    for file in dist.files or ():
        parts = file.parts
        if not parts:
            continue
        top = parts[0]
        if top.endswith((".dist-info", ".egg-info", ".data")):
            continue
        if len(parts) == 1:
            if not top.endswith((".py", ".pyd", ".so")):
                continue
            top = top.split(".")[0]
        # skip scripts installed outside site-packages (../../bin/foo) and
        # caches like __pycache__, which aren't importable top-level names
        if top.startswith((".", "__")):
            continue
        if top and top not in seen:
            seen.add(top)
            modules.append(top)
    return modules


def get_locally_installed_packages(encoding="utf-8"):
    packages = []
    seen = set()
    ignore = {"tests", "_tests", "egg", "EGG", "info"}
    for dist in importlib.metadata.distributions():
        name = dist.metadata.get("Name") or getattr(dist, "name", None)
        if not name or name in ignore:
            continue
        version = dist.version
        # distributions() follows sys.path order, so the first copy of a
        # package is the one Python imports; skip any later duplicates
        key = _normalize_name(name)
        if key in seen:
            continue
        seen.add(key)

        top_level_modules = _top_level_modules_from_dist(dist)
        filtered_top_level_modules = [
            module for module in top_level_modules if module not in ignore
        ]
        packages.append(
            {
                "name": name,
                "version": version,
                "exports": filtered_top_level_modules,
            }
        )
    return packages


def get_import_local(imports, encoding="utf-8"):
    local = get_locally_installed_packages()
    result = []
    for item in imports:
        # Compare normalized names: the mapping says "opencv-python" or
        # "Jinja2" while the dist-info folder is opencv_python / jinja2.
        # Extras are not part of the installed distribution's name, so
        # match on the base name and re-attach them to the result.
        base_name, extras = _split_extras(item)
        key = _normalize_name(base_name)
        for package in local:
            # if candidate import name matches export name
            # or candidate import name equals to the package name
            # append it to the result
            names = [package["name"]] + package["exports"]
            if key in (_normalize_name(name) for name in names):
                if extras:
                    package = {**package, "name": package["name"] + extras}
                result.append(package)

    # removing duplicates of package/version
    # had to use second method instead of the previous one,
    # because we have a list in the 'exports' field
    # https://stackoverflow.com/questions/9427163/remove-duplicate-dict-in-list-in-python
    result_unique = [i for n, i in enumerate(result) if i not in result[n + 1:]]

    return result_unique


def _read_mapping(filename):
    """Read import-name:package-name pairs from a UTF-8 mapping file."""
    mapping = {}
    with open(filename, encoding="utf-8") as file:
        for lineno, line in enumerate(file, start=1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            fields = [field.strip() for field in line.split(":")]
            if len(fields) != 2 or not all(fields):
                raise ValueError(f"line {lineno}: expected import-name:package-name")
            import_name, package_name = fields
            mapping[import_name] = package_name
    return mapping


def get_pkg_names(pkgs, mapping_overrides=None):
    """Get PyPI package names from a list of imports.

    Args:
        pkgs (List[str]): List of import names.
        mapping_overrides (dict): Additional or replacement mappings by import name.

    Returns:
        List[str]: The corresponding PyPI package names.

    """
    result = set()
    data = _read_mapping(join("mapping"))
    if mapping_overrides:
        data.update(mapping_overrides)
    for pkg in pkgs:
        # Look up the mapped requirement. If a mapping isn't found,
        # simply use the package name.
        result.add(data.get(pkg, pkg))
    # Return a sorted list for backward compatibility.
    return sorted(result, key=lambda s: s.lower())


def get_name_without_alias(name):
    if "import " in name:
        match = REGEXP[0].match(name.strip())
        if match:
            name = match.groups(0)[0]
    return name.partition(" as ")[0].partition(".")[0].strip()


def join(f):
    return os.path.join(os.path.dirname(__file__), f)


def _requirement_lines(file_):
    """Yield each logical line and the original lines that make it up."""
    parts = []
    original = []
    for line in file_:
        original.append(line)
        text = line.rstrip()
        if text.endswith("\\") and not text.lstrip().startswith("#"):
            parts.append(text[:-1])
            continue
        parts.append(text)
        yield "".join(parts).strip(), original
        parts, original = [], []
    if original:
        yield "".join(parts).strip(), original


def parse_requirements(file_):
    """Parse a requirements formatted file.

    Traverse a string until a delimiter is detected, then split at said
    delimiter, get module name by element index, create a dict consisting of
    module:version, and add dict to list of parsed modules.

    If file ´file_´ is not found in the system, the program will print a
    helpful message and end its execution immediately.

    Args:
        file_: File to parse.

    Raises:
        OSerror: If there's any issues accessing the file.

    Returns:
        list: The contents of the file, excluding comments.
    """
    modules = []
    # For the dependency identifier specification, see
    # https://www.python.org/dev/peps/pep-0508/#complete-grammar
    delim = ["<", ">", "=", "!", "~"]

    try:
        f = open(file_, "r", encoding="utf-8")
    except FileNotFoundError:
        print(f"File {file_} was not found. Please, fix it and run again.")
        sys.exit(1)
    except OSError as error:
        logging.error(f"There was an error opening the file {file_}: {str(error)}")
        raise error
    else:
        try:
            data = [line for line, _ in _requirement_lines(f) if line]
        finally:
            f.close()

    for x in data:
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", x):
            # A bare URL has no distribution name for clean or diff to match.
            continue
        # Only whitespace starts an inline comment, so URL fragments stay intact.
        x = re.split(r"\s+#", x, maxsplit=1)[0]
        if "@" in x:
            try:
                requirement = Requirement(
                    re.split(r"\s+--(?:hash|config-settings)(?:=|\s)", x, maxsplit=1)[0]
                )
            except InvalidRequirement:
                pass
            else:
                if requirement.url is not None:
                    module = {"name": requirement.name, "version": None}
                    if module not in modules:
                        modules.append(module)
                    continue

        if not x[0].isalpha() and not (
            re.match(r"^[0-9][A-Za-z0-9._-]*(\[[^\]]+\])?\s*(?:[<>=!~;]|$)", x)
            and not re.search(r"\.(?:tar\.gz|tgz|tar\.bz2|tar\.xz|whl|zip)$", x, re.I)
        ):
            # Distribution names may start with a digit (3to2,
            # 51degrees-mobile-detector); other non-letter lines (bare
            # archive filenames, option lines) are not requirements.
            continue
        # Drop the environment marker (PEP 508): in
        # requests[security] ; python_version >= "3.10" the >= belongs
        # to the marker, not to a version specifier.
        x = x.split(";", 1)[0].strip()
        if not x:
            continue
        # Check for modules w/o a specifier. Extras are not part of the
        # distribution name: requests[security] is the requests package.
        if not any([y in x for y in delim]):
            modules.append({"name": _split_extras(x)[0], "version": None})
        for y in x:
            if y in delim:
                module = x.split(y)
                module_name = _split_extras(module[0])[0]
                module_version = module[-1].replace("=", "")
                module = {"name": module_name, "version": module_version}

                if module not in modules:
                    modules.append(module)

                break

    return modules


def compare_modules(file_, imports):
    """Compare modules in a file to imported modules in a project.

    Args:
        file_ (str): File to parse for modules to be compared.
        imports (tuple): Modules being imported in the project.

    Returns:
        set: The modules not imported in the project, but do exist in the
            specified file.
    """
    modules = parse_requirements(file_)

    # Compare names the way pip does, so PyYAML in the file matches a pyyaml
    # import. The file's own spelling is returned so clean() can find the line.
    imported = {_normalize_name(_split_extras(item["name"])[0]) for item in imports}
    modules_not_imported = {
        module["name"] for module in modules if _normalize_name(module["name"]) not in imported
    }

    return modules_not_imported


def diff(file_, imports):
    """Display the difference between modules in a file and imported modules."""  # NOQA
    modules_not_imported = compare_modules(file_, imports)

    logging.info(
        "The following modules are in {} but do not seem to be imported: "
        "{}".format(file_, ", ".join(x for x in modules_not_imported))
    )


def clean(file_, imports):
    """Remove modules that aren't imported in project from file."""
    modules_not_imported = compare_modules(file_, imports)

    if len(modules_not_imported) == 0:
        logging.info("Nothing to clean in " + file_)
        return

    names = "|".join(re.escape(module) for module in modules_not_imported)
    # "[" covers an unused requirement carrying extras, e.g. pkg[extra]==1.0;
    # ";" covers a marker right after the name, e.g. pkg; python_version>"3.10";
    # "@" covers a direct reference, e.g. pkg@ https://...
    re_remove = re.compile(r"^(?:{})(?=[<>=!~\s\[;@]|$)".format(names))
    to_write = []

    try:
        f = open(file_, "r+", encoding="utf-8")
    except OSError:
        logging.error("Failed on file: {}".format(file_))
        raise
    else:
        try:
            for line, original in _requirement_lines(f):
                if re_remove.match(line) is None:
                    to_write.extend(original)
            f.seek(0)
            f.truncate()

            for i in to_write:
                f.write(i)
        finally:
            f.close()

    logging.info("Successfully cleaned up requirements in " + file_)


def dynamic_versioning(scheme, imports):
    """Enables dynamic versioning with <compat>, <gt> or <non-pin> schemes."""
    if scheme == "no-pin":
        imports = [{"name": item["name"], "version": ""} for item in imports]
        symbol = ""
    elif scheme == "gt":
        symbol = ">="
    elif scheme == "compat":
        symbol = "~="
    return imports, symbol


def handle_scan_noteboooks():
    if not scan_noteboooks:
        logging.info("Not scanning for jupyter notebooks.")
        return

    try:
        global PythonExporter
        from nbconvert import PythonExporter
    except ImportError:
        raise NbconvertNotInstalled()


def init(args):
    global scan_noteboooks
    encoding = args.get("--encoding")
    extra_ignore_dirs = args.get("--ignore")
    follow_links = not args.get("--no-follow-links")
    ignore_errors = args.get("--ignore-errors")

    scan_noteboooks = args.get("--scan-notebooks", False)
    handle_scan_noteboooks()

    input_path = args["<path>"]

    if encoding is None:
        encoding = "utf-8"
    if input_path is None:
        input_path = os.path.abspath(os.curdir)
    if not os.path.isdir(input_path):
        logging.error(f"The path '{input_path}' is not a directory. Please provide a directory path.")
        sys.exit(1)

    if extra_ignore_dirs:
        extra_ignore_dirs = extra_ignore_dirs.split(",")

    savepath = args.get("--savepath")
    path = savepath if savepath else os.path.join(input_path, "requirements.txt")
    if (
        not args.get("--print")
        and not args.get("--diff")
        and not args.get("--clean")
        and path != "-"
        and not args.get("--force")
        and os.path.exists(path)
    ):
        logging.warning("%s already exists, use --force to overwrite it", path)
        return

    mapping_overrides = None
    mapping_file = args.get("--mapping-file")
    if mapping_file is not None:
        try:
            mapping_overrides = _read_mapping(mapping_file)
        except (OSError, ValueError) as exc:
            sys.exit(f"Cannot read --mapping-file {mapping_file}: {exc}")

    candidates = get_all_imports(
        input_path,
        encoding=encoding,
        extra_ignore_dirs=extra_ignore_dirs,
        follow_links=follow_links,
        ignore_errors=ignore_errors,
    )
    candidates = get_pkg_names(candidates, mapping_overrides)
    logging.debug("Found imports: " + ", ".join(candidates))
    pypi_server = "https://pypi.python.org/pypi/"
    proxy = None
    if args["--pypi-server"]:
        pypi_server = args["--pypi-server"]

    if args["--proxy"]:
        proxy = {"http": args["--proxy"], "https": args["--proxy"]}

    if args["--use-local"]:
        logging.debug("Getting package information ONLY from local installation.")
    else:
        logging.debug("Getting packages information from Local/PyPI")
    local = get_import_local(candidates, encoding=encoding)

    # check if candidate name is found in
    # the list of exported modules, installed locally
    # and the package name is not in the list of local module names
    # it add to difference
    found_locally = {
        _normalize_name(_split_extras(name)[0])
        for package in local
        for name in [package["name"]] + package["exports"]
    }
    difference = [
        x for x in candidates if _normalize_name(_split_extras(x)[0]) not in found_locally
    ]

    if args.get("--diff") or args.get("--clean"):
        # Only names are compared, so an import counts as used even if it
        # isn't installed or the package index can't resolve it.
        imports = local + [{"name": name, "version": None} for name in difference]
    elif args["--use-local"]:
        imports = local
    else:
        imports = local + get_imports_info(difference, proxy=proxy, pypi_server=pypi_server)
    # The same package can be installed in more than one place on sys.path;
    # keep the first hit, which is the copy Python imports.
    imports = _deduplicate_imports(imports)
    # sort imports based on lowercase name of package, similar to `pip freeze`.
    imports = sorted(imports, key=lambda x: x["name"].lower())

    if args["--diff"]:
        diff(args["--diff"], imports)
        return

    if args["--clean"]:
        clean(args["--clean"], imports)
        return

    if args["--mode"]:
        scheme = args.get("--mode")
        if scheme in ["compat", "gt", "no-pin"]:
            imports, symbol = dynamic_versioning(scheme, imports)
        else:
            raise ValueError(
                "Invalid argument for mode flag, " "use 'compat', 'gt' or 'no-pin' instead"
            )
    else:
        symbol = "=="

    if args["--print"]:
        output_requirements(imports, symbol)
        logging.info("Successfully output requirements")
    else:
        generate_requirements_file(path, imports, symbol)
        logging.info("Successfully saved requirements file in " + path)


def main():  # pragma: no cover
    args = docopt(__doc__, version=__version__)
    log_level = logging.DEBUG if args["--debug"] else logging.INFO
    logging.basicConfig(level=log_level, format="%(levelname)s: %(message)s")

    try:
        init(args)
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()  # pragma: no cover
