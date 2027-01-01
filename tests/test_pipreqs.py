#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
test_pipreqs
----------------------------------

Tests for `pipreqs` module.
"""

from io import StringIO
from tempfile import TemporaryDirectory
import logging
from pathlib import Path
import tempfile
from unittest.mock import patch, Mock
import unittest
import json
import os
import re
import requests
import subprocess
import sys
import warnings

from pipreqs import __version__, pipreqs


class TestMappingFile(unittest.TestCase):

    def test_cli_applies_mapping_file_and_keeps_other_builtins(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            project.mkdir()
            (project / "example.py").write_text(
                "import bs4\nimport example_widget\nimport yaml\n", encoding="utf-8"
            )
            mapping = root / "mapping.txt"
            mapping.write_text(
                "# local overrides\nbs4:custom_soup\n\nexample_widget:example_widgets\n", encoding="utf-8"
            )

            # PYTHONPATH comes first on sys.path, so these fake installs win
            # over anything really installed in the test env
            installed = root / "installed"
            for name in ("custom_soup", "example_widgets", "PyYAML"):
                metadata = installed / f"{name}-1.0.dist-info"
                metadata.mkdir(parents=True)
                (metadata / "METADATA").write_text(
                    f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n", encoding="utf-8"
                )
                (metadata / "top_level.txt").write_text(f"{name}\n", encoding="utf-8")

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pipreqs.pipreqs",
                    "--use-local",
                    "--mapping-file",
                    str(mapping),
                    "--print",
                    str(project),
                ],
                env={**os.environ, "PYTHONPATH": str(installed)},
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout.splitlines(), ["custom_soup==1.0", "example_widgets==1.0", "PyYAML==1.0"]
            )

    def test_cli_reports_invalid_mapping_files(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            invalid_mapping = root / "invalid.txt"
            invalid_mapping.write_text("bs4:custom_soup\nmissing-delimiter\n", encoding="utf-8")

            for mapping in (root / "missing.txt", invalid_mapping):
                with self.subTest(mapping=mapping.name):
                    result = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "pipreqs.pipreqs",
                            "--use-local",
                            "--mapping-file",
                            str(mapping),
                            str(root),
                        ],
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(str(mapping), result.stderr)
                    if mapping == invalid_mapping:
                        self.assertIn("line 2", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertFalse((root / "requirements.txt").exists())


class TestPipreqs(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # Disable all logs for not spamming the terminal when running tests.
        logging.disable(logging.CRITICAL)

        # Specific warning not covered by the above command:
        warnings.filterwarnings("ignore", category=DeprecationWarning, module="jupyter_client")

        cls.modules = [
            "flask",
            "requests",
            "sqlalchemy",
            "docopt",
            "boto",
            "ipython",
            "pyflakes",
            "nose",
            "analytics",
            "flask_seasurf",
            "peewee",
            "ujson",
            "nonexistendmodule",
            "bs4",
            "after_method_is_valid_even_if_not_pep8",
        ]
        cls.modules2 = ["beautifulsoup4"]
        cls.local = ["docopt", "requests", "nose", "pyflakes", "ipython", "beautifulsoup4"]
        cls.project = os.path.join(os.path.dirname(__file__), "_data")
        cls.empty_filepath = os.path.join(cls.project, "empty.txt")
        cls.imports_filepath = os.path.join(cls.project, "imports.txt")
        cls.imports_no_version_filepath = os.path.join(cls.project, "imports_no_version.txt")
        cls.imports_any_version_filepath = os.path.join(cls.project, "imports_any_version.txt")
        cls.non_existent_filepath = os.path.join(cls.project, "non_existent_file.txt")

        cls.parsed_packages = [
            {"name": "pandas", "version": "2.0.0"},
            {"name": "numpy", "version": "1.2.3"},
            {"name": "torch", "version": "4.0.0"},
        ]

        cls.parsed_packages_no_version = [
            {"name": "pandas", "version": None},
            {"name": "tensorflow", "version": None},
            {"name": "torch", "version": None},
        ]

        cls.parsed_packages_any_version = [
            {"name": "numpy", "version": None},
            {"name": "pandas", "version": "2.0.0"},
            {"name": "tensorflow", "version": None},
            {"name": "torch", "version": "4.0.0"},
        ]

        cls.project_clean = os.path.join(os.path.dirname(__file__), "_data_clean")
        cls.project_invalid = os.path.join(os.path.dirname(__file__), "_invalid_data")
        cls.project_with_ignore_directory = os.path.join(os.path.dirname(__file__), "_data_ignore")
        cls.project_with_duplicated_deps = os.path.join(os.path.dirname(__file__), "_data_duplicated_deps")

        cls.requirements_path = os.path.join(cls.project, "requirements.txt")
        cls.alt_requirement_path = os.path.join(cls.project, "requirements2.txt")
        cls.non_existing_filepath = "xpto"

        cls.project_with_notebooks = os.path.join(os.path.dirname(__file__), "_data_notebook")
        cls.project_with_invalid_notebooks = os.path.join(os.path.dirname(__file__), "_invalid_data_notebook")

        cls.python_path_same_imports = os.path.join(os.path.dirname(__file__), "_data/test.py")
        cls.notebook_path_same_imports = os.path.join(os.path.dirname(__file__), "_data_notebook/test.ipynb")

    def test_get_all_imports(self):
        imports = pipreqs.get_all_imports(self.project)
        self.assertEqual(len(imports), 15)
        for item in imports:
            self.assertTrue(item.lower() in self.modules, "Import is missing: " + item)
        self.assertFalse("time" in imports)
        self.assertFalse("logging" in imports)
        self.assertFalse("curses" in imports)
        self.assertFalse("__future__" in imports)
        self.assertFalse("django" in imports)
        self.assertFalse("models" in imports)

    def test_get_all_imports_treats_scanned_package_as_local(self):
        """
        Test that scanning a package directory itself doesn't report the
        package as its own dependency, while a plain folder that merely
        shares an external package's name still doesn't hide the import
        """
        with tempfile.TemporaryDirectory() as project:
            package = os.path.join(project, "mypkg")
            os.makedirs(package)
            with open(os.path.join(package, "__init__.py"), "w") as f:
                f.write("import mypkg.sub\nimport requests\n")
            with open(os.path.join(package, "sub.py"), "w") as f:
                f.write("VALUE = 1\n")

            self.assertEqual(pipreqs.get_all_imports(package), ["requests"])
            # A trailing slash spells the same scanned root
            self.assertEqual(
                pipreqs.get_all_imports(package + os.sep), ["requests"]
            )

            plain = os.path.join(project, "requests")
            os.makedirs(plain)
            with open(os.path.join(plain, "app.py"), "w") as f:
                f.write("import requests\n")
            self.assertEqual(pipreqs.get_all_imports(plain), ["requests"])

    def test_get_all_imports_does_not_hide_imports_behind_plain_dirs(self):
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "app.py"), "w") as f:
                f.write("import numpy\nimport localpkg\n")
            os.mkdir(os.path.join(project, "numpy"))
            os.mkdir(os.path.join(project, "localpkg"))
            with open(os.path.join(project, "localpkg", "__init__.py"), "w"):
                pass

            imports = pipreqs.get_all_imports(project)

        self.assertIn("numpy", imports)
        self.assertNotIn("localpkg", imports)

    def test_get_all_imports_filters_pep420_namespace_packages(self):
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "app.py"), "w") as f:
                f.write("import localns\nimport numpy\n")
            os.makedirs(os.path.join(project, "localns"))
            with open(os.path.join(project, "localns", "module.py"), "w") as f:
                f.write("VALUE = 1\n")
            os.mkdir(os.path.join(project, "numpy"))

            imports = pipreqs.get_all_imports(project)

        self.assertIn("numpy", imports)
        self.assertNotIn("localns", imports)

    def test_get_all_imports_ignores_nested_dir_basenames(self):
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "app.py"), "w") as f:
                f.write("import numpy\nimport tests\n")
            os.makedirs(os.path.join(project, "tests", "numpy"))
            with open(os.path.join(project, "tests", "numpy", "helper.py"), "w") as f:
                f.write("VALUE = 1\n")

            imports = pipreqs.get_all_imports(project)

        self.assertIn("numpy", imports)
        self.assertNotIn("tests", imports)

    def test_get_all_imports_keeps_src_layout_packages_local(self):
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "app.py"), "w") as f:
                f.write("import my_pkg\nimport numpy\n")
            os.makedirs(os.path.join(project, "src", "my_pkg"))
            with open(os.path.join(project, "src", "my_pkg", "__init__.py"), "w"):
                pass

            imports = pipreqs.get_all_imports(project)

        self.assertIn("numpy", imports)
        self.assertNotIn("my_pkg", imports)

    def test_get_all_imports_skips_new_stdlib_modules(self):
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "app.py"), "w") as f:
                f.write(
                    "import annotationlib\n"
                    "from compression import zstd\n"
                    "import profiling.sampling\n"
                    "import numpy\n"
                )

            imports = pipreqs.get_all_imports(project)

        self.assertEqual(imports, ["numpy"])

    @unittest.skipUnless(
        hasattr(sys, "stdlib_module_names") and sys.implementation.name == "cpython",
        "needs sys.stdlib_module_names from CPython 3.10+",
    )
    def test_stdlib_list_has_every_stdlib_module(self):
        with open(pipreqs.join("stdlib"), encoding="utf-8") as f:
            listed = {line.strip() for line in f}

        self.assertEqual(set(sys.stdlib_module_names) - listed, set())

    def test_get_all_imports_reads_extensionless_python_scripts(self):
        """
        Test that scripts without an extension are scanned when their shebang
        runs python, and other extensionless files are left alone
        """
        with tempfile.TemporaryDirectory() as project:
            os.mkdir(os.path.join(project, "bin"))
            files = {
                os.path.join("bin", "fetch"): "#!/usr/bin/env python3\nimport requests\n",
                os.path.join("bin", "deploy"): "#!/bin/sh\nimport numpy\n",
                os.path.join("bin", "legacy"): "#!/usr/bin/python\nprint 'hi'\nimport yaml\n",
                "Makefile": "all:\n\tpython -c 'import flask'\n",
            }
            for name, text in files.items():
                with open(os.path.join(project, name), "w") as f:
                    f.write(text)

            logging.disable(logging.NOTSET)
            self.addCleanup(logging.disable, logging.CRITICAL)
            with self.assertLogs(level="WARNING") as logs:
                imports = pipreqs.get_all_imports(project)

        self.assertEqual(imports, ["requests"])
        self.assertIn("legacy", "\n".join(logs.output))

    def test_get_all_imports_keeps_nested_sibling_packages_local(self):
        """
        Test that a package next to a script in a subfolder (app/main.py
        importing app/helpers) isn't treated as a PyPI dependency
        """
        with tempfile.TemporaryDirectory() as project:
            os.makedirs(os.path.join(project, "app", "helpers"))
            with open(os.path.join(project, "app", "main.py"), "w") as f:
                f.write("from helpers import fmt\nimport requests\n")
            with open(os.path.join(project, "app", "helpers", "__init__.py"), "w") as f:
                f.write("def fmt(x):\n    return x\n")
            os.makedirs(os.path.join(project, "logs", "django"))

            imports = pipreqs.get_all_imports(project)

        self.assertEqual(sorted(imports), ["requests"])

    def _write(self, *parts, content=""):
        os.makedirs(os.path.join(*parts[:-1]), exist_ok=True)
        with open(os.path.join(*parts), "w") as f:
            f.write(content)

    def test_get_all_imports_warns_about_module_hidden_in_package(self):
        """
        Test that an import left out only because of a module inside a nested
        regular package (util/yaml.py hiding PyYAML, issue #73) is reported,
        since a top-level import would never load that module
        """
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with tempfile.TemporaryDirectory() as project:
            self._write(project, "parser", "__init__.py")
            self._write(project, "parser", "module.py", content="import yaml\nimport requests\n")
            self._write(project, "parser", "util", "__init__.py")
            self._write(project, "parser", "util", "yaml.py")

            with self.assertLogs(level="WARNING") as logs:
                imports = pipreqs.get_all_imports(project)

        self.assertEqual(sorted(imports), ["requests"])
        warnings = [line for line in logs.output if "is left out because of the local module" in line]
        self.assertEqual(len(warnings), 1)
        self.assertIn('"yaml"', warnings[0])
        self.assertIn(os.path.join("parser", "util", "yaml.py"), warnings[0])

    def test_get_all_imports_no_warning_for_importable_local_modules(self):
        """
        Test that local modules a top-level import does load (a module next to
        a script, a top-level package) are left out without a warning
        """
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with tempfile.TemporaryDirectory() as project:
            self._write(project, "app", "main.py", content="import helpers\nimport yaml\nimport requests\n")
            self._write(project, "app", "helpers.py")
            self._write(project, "yaml", "__init__.py")

            with self.assertLogs(level="DEBUG") as logs:
                imports = pipreqs.get_all_imports(project)

        self.assertEqual(sorted(imports), ["requests"])
        self.assertFalse(any("is left out because of the local module" in line for line in logs.output))

    def test_get_all_imports_skips_relative_imports(self):
        """
        Test that relative imports produce no dependencies or warnings even when the module
        isn't in the scanned tree (a generated version.py, a C extension)
        """
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with tempfile.TemporaryDirectory() as project:
            self._write(
                project,
                "mypkg",
                "__init__.py",
                content="from .version import __version__\nfrom ._speedups import fast\n"
                "from .yaml import safe_load\nimport requests\n",
            )
            self._write(project, "mypkg", "yaml.py")
            self._write(
                project, "mypkg", "sub", "__init__.py", content="from ..compat import text_type\nfrom .. import yaml\n"
            )

            with self.assertLogs(level="DEBUG") as logs:
                imports = pipreqs.get_all_imports(project)

        self.assertEqual(imports, ["requests"])
        self.assertFalse(any("is left out because of the local module" in line for line in logs.output))

    def test_get_all_imports_logs_source_files(self):
        """
        Test that debug logging shows which files each import came from
        """
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with self.assertLogs(level="DEBUG") as logs:
            imports = pipreqs.get_all_imports(self.project)

        source_logs = [line for line in logs.output if "found in:" in line]
        self.assertEqual(len(source_logs), len(imports))
        expected_file = os.path.join(self.project, "test.py")
        self.assertTrue(
            any('Import "requests" found in:' in line and expected_file in line for line in source_logs),
            source_logs,
        )
        self.assertFalse(any('Import "time"' in line for line in source_logs))

    def test_get_import_package(self):
        """
        Test that dotted imports reduce to their top-level module, except for
        the google namespace where the distribution comes from deeper parts
        """
        cases = [
            ("django.conf", "django"),
            ("requests", "requests"),
            ("google.cloud.storage", "google_cloud_storage"),
            ("google.cloud.pubsub_v1", "google_cloud_pubsub"),
            ("google.cloud.vision_v1p3beta1.types", "google_cloud_vision"),
            ("google.cloud.secretmanager", "google_cloud_secret_manager"),
            ("google.cloud.*", "google"),
            ("google.cloud", "google"),
            ("google.protobuf.json_format", "protobuf"),
            ("google.oauth2.service_account", "google_auth"),
            ("google.genai", "google_genai"),
            ("google.colab", "google"),
            ("google", "google"),
            # OpenTelemetry namespace
            ("opentelemetry", "opentelemetry_api"),
            ("opentelemetry.trace", "opentelemetry_api"),
            ("opentelemetry.metrics", "opentelemetry_api"),
            ("opentelemetry.baggage", "opentelemetry_api"),
            ("opentelemetry.context", "opentelemetry_api"),
            ("opentelemetry.propagate", "opentelemetry_api"),
            ("opentelemetry._logs", "opentelemetry_api"),
            ("opentelemetry.attributes", "opentelemetry_api"),
            ("opentelemetry.environment_variables", "opentelemetry_api"),
            ("opentelemetry.version", "opentelemetry_api"),
            # Instrumentation base package (bare + own modules)
            ("opentelemetry.instrumentation", "opentelemetry_instrumentation"),
            ("opentelemetry.instrumentation.instrumentor", "opentelemetry_instrumentation"),
            ("opentelemetry.instrumentation.utils", "opentelemetry_instrumentation"),
            # Convention: instrumentation.<x> -> opentelemetry_instrumentation_<x>
            ("opentelemetry.instrumentation.fastapi", "opentelemetry_instrumentation_fastapi"),
            ("opentelemetry.instrumentation.redis", "opentelemetry_instrumentation_redis"),
            ("opentelemetry.instrumentation.flask", "opentelemetry_instrumentation_flask"),
            ("opentelemetry.instrumentation.django", "opentelemetry_instrumentation_django"),
            ("opentelemetry.instrumentation.requests", "opentelemetry_instrumentation_requests"),
            ("opentelemetry.instrumentation.aws_lambda", "opentelemetry_instrumentation_aws_lambda"),
            ("opentelemetry.instrumentation.system_metrics", "opentelemetry_instrumentation_system_metrics"),
            ("opentelemetry.instrumentation.psycopg", "opentelemetry_instrumentation_psycopg"),
            ("opentelemetry.instrumentation.urllib3", "opentelemetry_instrumentation_urllib3"),
            ("opentelemetry.sdk", "opentelemetry_sdk"),
            ("opentelemetry.sdk.trace", "opentelemetry_sdk"),
            ("opentelemetry.sdk.trace.export", "opentelemetry_sdk"),
            # Semantic conventions (import path is opentelemetry.semconv)
            ("opentelemetry.semconv", "opentelemetry_semantic_conventions"),
            # Proto
            ("opentelemetry.proto", "opentelemetry_proto"),
            # Exporter packages
            ("opentelemetry.exporter.otlp.proto.grpc", "opentelemetry_exporter_otlp_proto_grpc"),
            ("opentelemetry.exporter.otlp.proto.http", "opentelemetry_exporter_otlp_proto_http"),
            ("opentelemetry.exporter.prometheus", "opentelemetry_exporter_prometheus"),
            ("opentelemetry.exporter.jaeger.thrift", "opentelemetry_exporter_jaeger_thrift"),
            ("opentelemetry.exporter.zipkin.json", "opentelemetry_exporter_zipkin_json"),
            ("opentelemetry.exporter.zipkin.proto.http", "opentelemetry_exporter_zipkin_proto_http"),
            # Propagator packages (plural import path)
            ("opentelemetry.propagators.aws", "opentelemetry_propagator_aws_xray"),
            ("opentelemetry.propagators.b3", "opentelemetry_propagator_b3"),
            # Unknown opentelemetry.* falls back to opentelemetry_api
            ("opentelemetry.unknown_package", "opentelemetry_api"),
            ("opentelemetry.sdk.unknown_submodule", "opentelemetry_sdk"),
        ]
        for name, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(pipreqs.get_import_package(name), expected)

    def test_get_all_imports_google_namespace(self):
        """
        Test that every import style for google namespace packages resolves
        to the right distribution, and the bare namespace isn't added
        """
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "app.py"), "w") as f:
                f.write(
                    "from google.cloud import storage, bigquery as bq\n"
                    "from google.cloud.translate_v2 import Client\n"
                    "import google.cloud.firestore\n"
                    "from google import genai\n"
                    "from google.protobuf import json_format\n"
                )
            imports = pipreqs.get_all_imports(project)

        self.assertEqual(
            sorted(imports),
            [
                "google_cloud_bigquery",
                "google_cloud_firestore",
                "google_cloud_storage",
                "google_cloud_translate",
                "google_genai",
                "protobuf",
            ],
        )

    def test_get_all_imports_opentelemetry_namespace(self):
        """
        Test that every import style for OpenTelemetry namespace packages
        resolves to the right distribution, and the bare namespace maps to
        opentelemetry_api.
        """
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "app.py"), "w") as f:
                f.write(
                    "import opentelemetry.trace\n"
                    "import opentelemetry.sdk.trace\n"
                    "from opentelemetry.instrumentation import flask\n"
                    "from opentelemetry.instrumentation import fastapi\n"
                    "from opentelemetry.instrumentation import redis\n"
                    "from opentelemetry.exporter.otlp.proto import grpc\n"
                    "from opentelemetry.exporter.zipkin.proto import http\n"
                    "from opentelemetry.propagators.aws import AwsXRayPropagator\n"
                    "from opentelemetry.propagators import b3\n"
                    "import opentelemetry.semconv\n"
                    "import opentelemetry.proto\n"
                    "import opentelemetry.instrumentation\n"
                    "import opentelemetry\n"
                )
            imports = pipreqs.get_all_imports(project)

        self.assertEqual(
            sorted(imports),
            [
                "opentelemetry_api",
                "opentelemetry_exporter_otlp_proto_grpc",
                "opentelemetry_exporter_zipkin_proto_http",
                "opentelemetry_instrumentation",
                "opentelemetry_instrumentation_fastapi",
                "opentelemetry_instrumentation_flask",
                "opentelemetry_instrumentation_redis",
                "opentelemetry_propagator_aws_xray",
                "opentelemetry_propagator_b3",
                "opentelemetry_proto",
                "opentelemetry_sdk",
                "opentelemetry_semantic_conventions",
            ],
        )

    def test_get_all_imports_logs_every_source_file(self):
        """
        Test that an import used in several files lists all of them, dotted
        imports count for their top-level package, and stdlib or local
        modules are not logged
        """
        with tempfile.TemporaryDirectory() as project:
            os.makedirs(os.path.join(project, "sub"))
            files = {
                "a.py": "import requests\nimport os\nimport helper\n",
                os.path.join("sub", "b.py"): "from requests.adapters import HTTPAdapter\n",
                "helper.py": "x = 1\n",
            }
            for name, body in files.items():
                with open(os.path.join(project, name), "w") as f:
                    f.write(body)

            logging.disable(logging.NOTSET)
            self.addCleanup(logging.disable, logging.CRITICAL)
            with self.assertLogs(level="DEBUG") as logs:
                imports = pipreqs.get_all_imports(project)

        self.assertEqual(imports, ["requests"])
        sources = sorted([os.path.join(project, "a.py"), os.path.join(project, "sub", "b.py")])
        source_logs = [line for line in logs.output if "found in:" in line]
        self.assertEqual(source_logs, ['DEBUG:root:Import "requests" found in: ' + ", ".join(sources)])

    def test_deduplicate_dependencies(self):
        imports = pipreqs.get_all_imports(self.project_with_duplicated_deps)
        pkgs = pipreqs.get_pkg_names(imports)
        self.assertEqual(len(pkgs), 1)
        self.assertTrue("pymongo" in pkgs)

    def test_invalid_python(self):
        """
        Test that invalid python files cannot be imported.
        """
        self.assertRaises(SyntaxError, pipreqs.get_all_imports, self.project_invalid)

    def test_python_source_encoding_cookie(self):
        """
        Test that PEP 263 source encoding declarations are honored.
        """
        source = b"# -*- coding: cp1252 -*-\nimport requests\nlabel = 'caf\xe9'\n"
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "encoded.py"), "wb") as f:
                f.write(source)

            imports = pipreqs.get_all_imports(project)

        self.assertIn("requests", imports)

    def test_ignore_errors(self):
        """
        Test that invalid python files do not raise an exception when ignore_errors is True.
        """
        imports = pipreqs.get_all_imports(self.project_invalid, ignore_errors=True)
        self.assertEqual(len(imports), 0)

    def test_get_imports_info(self):
        """
        Test to see that the right number of packages were found on PyPI
        """
        imports = pipreqs.get_all_imports(self.project)
        with_info = pipreqs.get_imports_info(imports)
        # Should contain 10 items without the "nonexistendmodule" and
        # "after_method_is_valid_even_if_not_pep8"
        self.assertEqual(len(with_info), 13)
        for item in with_info:
            self.assertTrue(
                item["name"].lower() in self.modules,
                "Import item appears to be missing " + item["name"],
            )

    def test_run_as_module(self):
        """
        Test that ``python -m pipreqs`` runs the CLI
        """
        result = subprocess.run(
            [sys.executable, "-m", "pipreqs", "--version"],
            capture_output=True,
            text=True,
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), __version__)

    def test_version_matches_pyproject(self):
        """
        Test that --version reports the version from pyproject.toml
        """
        pyproject = os.path.join(os.path.dirname(os.path.dirname(__file__)), "pyproject.toml")
        with open(pyproject, encoding="utf-8") as f:
            expected = re.search(r'^version\s*=\s*"([^"]+)"', f.read(), re.MULTILINE).group(1)
        self.assertEqual(__version__, expected)

    def test_version_lookup_order(self):
        """
        Test that the installed metadata wins, pyproject.toml is the fallback
        for source checkouts, and "unknown" is used when neither is there
        """
        from importlib.metadata import PackageNotFoundError

        get_version = sys.modules["pipreqs"]._get_version

        with patch("pipreqs.version", return_value="9.9.9"):
            self.assertEqual(get_version(), "9.9.9")

        with patch("pipreqs.version", side_effect=PackageNotFoundError):
            self.assertEqual(get_version(), __version__)

        with patch("pipreqs.version", side_effect=PackageNotFoundError), patch(
            "builtins.open", side_effect=OSError
        ):
            self.assertEqual(get_version(), "unknown")

    def test_get_pkg_names(self):
        pkgs = ["jury", "Japan", "camel", "Caroline", "win32gui"]
        actual_output = pipreqs.get_pkg_names(pkgs)
        expected_output = ["camel", "Caroline", "Japan", "jury", "pywin32"]
        self.assertEqual(actual_output, expected_output)

    def test_get_pkg_names_maps_current_package_aliases(self):
        pkgs = [
            "ahocorasick",
            "docker",
            "models",
            "mysql",
            "pinecone",
            "pyro",
            "src",
            "st_aggrid",
        ]
        actual_output = pipreqs.get_pkg_names(pkgs)
        expected_output = sorted(
            [
                "docker",
                "models",
                "mysql-connector-python",
                "pinecone",
                "pyahocorasick",
                "pyro-ppl",
                "src",
                "streamlit-aggrid",
            ],
            key=lambda s: s.lower(),
        )
        self.assertEqual(actual_output, expected_output)
        self.assertNotIn("asposestorage", actual_output)
        self.assertNotIn("auto_mix_prep", actual_output)
        self.assertNotIn("docker_py", actual_output)
        self.assertNotIn("mysql_connector_repackaged", actual_output)

    def test_get_pkg_names_maps_common_import_aliases(self):
        pkgs = ["janitor", "kafka", "skimage", "sklearn"]
        actual_output = pipreqs.get_pkg_names(pkgs)
        expected_output = [
            "kafka-python",
            "pyjanitor",
            "scikit-image",
            "scikit-learn",
        ]
        self.assertEqual(actual_output, expected_output)

    def test_deduplicate_imports_uses_normalized_package_names(self):
        imports = [
            {"name": "PyYAML", "version": "6.0.2"},
            {"name": "pyyaml", "version": "6.0.2"},
            {"name": "opencv_python", "version": "4.12.0"},
            {"name": "opencv-python", "version": "4.12.0"},
            {"name": "example_pkg", "version": None},
            {"name": "example-pkg", "version": "1.2.3"},
        ]

        actual_output = pipreqs._deduplicate_imports(imports)
        expected_output = [
            {"name": "PyYAML", "version": "6.0.2"},
            {"name": "opencv_python", "version": "4.12.0"},
            {"name": "example-pkg", "version": "1.2.3"},
        ]
        self.assertEqual(actual_output, expected_output)

    def test_get_pkg_names_maps_import_names(self):
        """
        Test that imports whose package name differs on PyPI are mapped
        """
        pkgs = ["AppKit", "Foundation", "objc", "Quartz", "cairo", "agents"]
        actual_output = pipreqs.get_pkg_names(pkgs)
        expected_output = [
            "openai_agents",
            "pycairo",
            "pyobjc_core",
            "pyobjc_framework_Cocoa",
            "pyobjc_framework_Quartz",
        ]
        self.assertEqual(actual_output, expected_output)

    def test_get_pkg_names_maps_google_scholar(self):
        """
        Test that google_scholar_py maps to scrape-google-scholar-py
        """
        self.assertEqual(pipreqs.get_pkg_names(["google_scholar_py"]), ["scrape-google-scholar-py"])

    def test_get_pkg_names_maps_utility_packages(self):
        """
        Test that attr and docx map to attrs and python-docx, not the tiny
        attr decorator lib or the abandoned docx package on PyPI
        """
        self.assertEqual(pipreqs.get_pkg_names(["attr", "docx"]), ["attrs", "python-docx"])

    def test_get_pkg_names_maps_import_names_without_matching_distributions(self):
        """
        Test that imports map to the distributions that provide them when
        the import name itself is absent from PyPI or belongs to an
        unrelated project (pptx, gitlab, tortoise, arango, ee, imblearn)
        """
        pkgs = ["arango", "ee", "gitlab", "imblearn", "pptx", "tortoise"]
        actual_output = pipreqs.get_pkg_names(pkgs)
        expected_output = [
            "earthengine_api",
            "imbalanced_learn",
            "python_arango",
            "python_gitlab",
            "python_pptx",
            "tortoise_orm",
        ]
        self.assertEqual(actual_output, expected_output)

    def test_get_pkg_names_maps_scientific_and_system_imports(self):
        """
        Test that imports whose own name is absent from PyPI map to the
        distributions that provide them (umap, sksurv, skopt, ot, nmap,
        vlc, pythonosc and the pywin32 modules)
        """
        pkgs = ["nmap", "ot", "pythonosc", "skopt", "sksurv", "umap", "vlc"]
        actual_output = pipreqs.get_pkg_names(pkgs)
        expected_output = [
            "pot",
            "python_nmap",
            "python_osc",
            "python_vlc",
            "scikit_optimize",
            "scikit_survival",
            "umap_learn",
        ]
        self.assertEqual(actual_output, expected_output)

        pkgs = ["pythoncom", "win32api", "win32clipboard", "win32com", "win32con"]
        self.assertEqual(pipreqs.get_pkg_names(pkgs), ["pywin32"])

    def test_get_pkg_names_maps_scientific_packages(self):
        """
        Test that skimage, Bio and mpl_toolkits map to the projects that
        provide them, not the skimage 0.0 placeholder or the unrelated bio
        """
        actual_output = pipreqs.get_pkg_names(["skimage", "Bio", "mpl_toolkits"])
        self.assertEqual(actual_output, ["biopython", "matplotlib", "scikit-image"])

    def test_get_pkg_names_maps_to_maintained_packages(self):
        """
        Test that imports map to the real, maintained PyPI projects instead of
        placeholder or abandoned forks
        """
        pkgs = ["bcrypt", "kazoo", "grpc", "talib", "scikitplot", "MySQLdb", "ffmpeg", "sonnet"]
        actual_output = pipreqs.get_pkg_names(pkgs)
        expected_output = ["bcrypt", "dm_sonnet", "ffmpeg_python", "grpcio", "kazoo", "mysqlclient"]
        expected_output += ["scikit_plot", "TA_Lib"]
        self.assertEqual(actual_output, expected_output)

    def test_get_pkg_names_maps_socks_barcode_and_fpdf(self):
        """
        Test that socks, barcode and fpdf map to the maintained projects
        that provide them (PySocks, python-barcode, fpdf2), not the
        long-unmaintained SocksiPy-branch / barcode-generator / fpdf
        """
        actual_output = pipreqs.get_pkg_names(["socks", "barcode", "fpdf"])
        self.assertEqual(actual_output, ["fpdf2", "PySocks", "python_barcode"])

    def test_get_pkg_names_maps_django_apps(self):
        """
        Test that common Django apps map to their PyPI package names
        """
        pkgs = ["debug_toolbar", "bootstrap_datepicker_plus", "corsheaders"]
        pkgs += ["django_filters", "allauth", "import_export"]
        actual_output = pipreqs.get_pkg_names(pkgs)
        expected_output = [
            "django_allauth",
            "django_bootstrap_datepicker_plus",
            "django_cors_headers",
            "django_debug_toolbar",
            "django_filter",
            "django_import_export",
        ]
        self.assertEqual(actual_output, expected_output)

    def test_get_pkg_names_maps_fitz_to_pymupdf(self):
        """
        Test that the legacy fitz import maps to PyMuPDF, not the
        unrelated fitz package on PyPI
        """
        self.assertEqual(pipreqs.get_pkg_names(["fitz"]), ["PyMuPDF"])

    def test_get_pkg_names_maps_ruamel_to_ruamel_yaml(self):
        """
        Test that the ruamel namespace maps to ruamel.yaml, not to the
        ruamel.base helper package
        """
        self.assertEqual(pipreqs.get_pkg_names(["ruamel"]), ["ruamel.yaml"])

    def test_get_pkg_names_keeps_requests_lowercase(self):
        self.assertEqual(pipreqs.get_pkg_names(["requests"]), ["requests"])

    def test_get_use_local_only(self):
        """
        Test without checking PyPI, check to see if names of local
        imports matches what we expect

        - Note even though pyflakes isn't in requirements.txt,
          It's added to locals since it is a development dependency
          for testing
        """
        # should find only docopt and requests
        imports_with_info = pipreqs.get_import_local(self.modules)
        for item in imports_with_info:
            self.assertTrue(item["name"].lower() in self.local)

    def test_init(self):
        """
        Test that all modules we will test upon are in requirements file
        """
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        assert os.path.exists(self.requirements_path) == 1
        with open(self.requirements_path, "r") as f:
            data = f.read().lower()
            for item in self.modules[:-3]:
                self.assertTrue(item.lower() in data)
        # It should be sorted based on names.
        data = data.strip().split("\n")
        self.assertEqual(data, sorted(data))

    FAKE_LOCAL = [
        {"name": "opencv_python", "version": "4.9.0", "exports": ["cv2"]},
        {"name": "pyyaml", "version": "6.0.1", "exports": ["_yaml", "yaml"]},
    ]

    @patch("pipreqs.pipreqs.get_locally_installed_packages", return_value=FAKE_LOCAL)
    def test_get_import_local_normalizes_names(self, _):
        """
        Test that mapped names match installed packages regardless of case
        and of -, _ or . separators, like pip does
        """
        result = pipreqs.get_import_local(["opencv-python", "PyYAML"])
        self.assertEqual(sorted(p["name"] for p in result), ["opencv_python", "pyyaml"])

    @patch("pipreqs.pipreqs.get_locally_installed_packages", return_value=FAKE_LOCAL)
    def test_get_import_local_with_extras(self, _):
        """
        Test that a mapped name with extras (issue #103, e.g.
        requests[security]) matches the installed base package and keeps
        the extras in the reported name
        """
        result = pipreqs.get_import_local(["PyYAML[extra]"])
        self.assertEqual(
            [(p["name"], p["version"]) for p in result], [("pyyaml[extra]", "6.0.1")]
        )

    @patch("pipreqs.pipreqs.requests.get")
    def test_get_imports_info_with_extras_looks_up_base_package(self, get_mock):
        """
        Test that extras are stripped for the package index lookup, which
        only knows the base distribution, and kept in the result
        """
        get_mock.return_value = Mock(
            status_code=200,
            content='{"info": {"name": "requests", "version": "2.32.0",'
            ' "package_url": "https://example.org/requests"},'
            ' "releases": {"2.32.0": []}}',
        )
        result = pipreqs.get_imports_info(
            ["requests[security]"], pypi_server="https://example.org/pypi/"
        )

        self.assertEqual(result, [{"name": "requests[security]", "version": "2.32.0"}])
        self.assertEqual(
            get_mock.call_args[0][0], "https://example.org/pypi/requests/json"
        )

    @patch("pipreqs.pipreqs.get_imports_info", return_value=[])
    @patch("pipreqs.pipreqs.get_locally_installed_packages", return_value=FAKE_LOCAL)
    def test_init_uses_local_version_for_mapped_names(self, _, imports_info):
        """
        Test that packages found locally under a differently spelled name
        are not looked up on PyPI as well
        """
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "app.py"), "w") as f:
                f.write("import cv2\nimport yaml\n")
            with patch("sys.stdout", new=StringIO()) as out:
                pipreqs.init(
                    {
                        "<path>": project,
                        "--savepath": None,
                        "--print": True,
                        "--use-local": None,
                        "--force": True,
                        "--proxy": None,
                        "--pypi-server": None,
                        "--diff": None,
                        "--clean": None,
                        "--mode": None,
                    }
                )
        self.assertEqual(imports_info.call_args[0][0], [])
        self.assertIn("opencv_python==4.9.0", out.getvalue())
        self.assertIn("pyyaml==6.0.1", out.getvalue())

    def test_init_rejects_path_that_is_not_a_directory(self):
        """
        Test that a missing path or a file path fails loudly instead of
        reporting success with no requirements
        """
        with TemporaryDirectory() as temp_dir:
            some_file = os.path.join(temp_dir, "main.py")
            with open(some_file, "w") as f:
                f.write("import requests\n")

            for bad_path in (os.path.join(temp_dir, "missing"), some_file):
                with self.assertRaises(SystemExit) as exit_info:
                    pipreqs.init(
                        {
                            "<path>": bad_path,
                            "--savepath": None,
                            "--print": True,
                            "--use-local": None,
                            "--force": True,
                            "--proxy": None,
                            "--pypi-server": None,
                            "--diff": None,
                            "--clean": None,
                            "--mode": None,
                        }
                    )
                self.assertEqual(exit_info.exception.code, 1)

    def test_init_local_only(self):
        """
        Test that items listed in requirements.text are the same
        as locals expected
        """
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": False,
                "--use-local": True,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        assert os.path.exists(self.requirements_path) == 1
        with open(self.requirements_path, "r") as f:
            data = f.readlines()
            for item in data:
                item = item.strip().split("==")
                self.assertTrue(item[0].lower() in self.local)

    @patch("pipreqs.pipreqs.get_all_imports")
    @patch("pipreqs.pipreqs.get_import_local")
    def test_init_deduplicates_normalized_requirements(self, get_import_local_mock, get_all_imports_mock):
        """
        Test that equivalent package names are only written once.
        """
        get_all_imports_mock.return_value = ["yaml", "win32gui"]
        get_import_local_mock.return_value = [
            {"name": "PyYAML", "version": "6.0.2", "exports": ["yaml"]},
            {"name": "pyyaml", "version": "6.0.2", "exports": ["yaml"]},
            {"name": "pywin32", "version": "310", "exports": ["win32gui"]},
            {"name": "pywin32", "version": "311", "exports": ["win32gui"]},
        ]

        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": False,
                "--use-local": True,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )

        assert os.path.exists(self.requirements_path) == 1
        with open(self.requirements_path, "r") as f:
            data = f.read().splitlines()

        self.assertEqual(["pywin32==310", "PyYAML==6.0.2"], data)

    def test_compare_modules_matches_normalized_names(self):
        """
        Test that --diff/--clean don't flag a requirement as unused just
        because it's spelled differently from the import (PyYAML vs pyyaml)
        """
        with TemporaryDirectory() as temp_dir:
            requirements_path = os.path.join(temp_dir, "requirements.txt")
            with open(requirements_path, "w") as f:
                f.write("PyYAML==6.0\nopencv-python==4.12.0\nunused-package==1.0\n")

            self.assertEqual(
                pipreqs.compare_modules(
                    requirements_path, [{"name": "pyyaml"}, {"name": "opencv_python"}]
                ),
                {"unused-package"},
            )

    @patch("pipreqs.pipreqs.get_all_imports")
    @patch("pipreqs.pipreqs.get_import_local")
    def test_init_clean_keeps_normalized_alias_requirements(
        self, get_import_local_mock, get_all_imports_mock
    ):
        """
        Test that --clean keeps raw requirement names before output deduplication.
        """
        get_all_imports_mock.return_value = ["cv2"]
        get_import_local_mock.return_value = [
            {"name": "opencv-python", "version": "4.12.0", "exports": ["cv2"]},
            {"name": "opencv_python", "version": "4.12.0", "exports": ["cv2"]},
        ]
        with open(self.requirements_path, "w") as f:
            f.write("opencv_python==4.12.0\nunused-package==1.0.0\n")

        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": False,
                "--use-local": True,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": self.requirements_path,
                "--mode": None,
            }
        )

        with open(self.requirements_path, "r") as f:
            data = f.read()

        self.assertIn("opencv_python==4.12.0", data)
        self.assertNotIn("unused-package", data)

    def test_init_savepath(self):
        """
        Test that we can save requirements.txt correctly
        to a different path
        """
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": self.alt_requirement_path,
                "--use-local": None,
                "--proxy": None,
                "--pypi-server": None,
                "--print": False,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        assert os.path.exists(self.alt_requirement_path) == 1
        with open(self.alt_requirement_path, "r") as f:
            data = f.read().lower()
            for item in self.modules[:-3]:
                self.assertTrue(item.lower() in data)
            for item in self.modules2:
                self.assertTrue(item.lower() in data)

    def test_init_overwrite(self):
        """
        Test that if requiremnts.txt exists, it will not be
        automatically overwritten
        """
        with open(self.requirements_path, "w") as f:
            f.write("should_not_be_overwritten")
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--use-local": None,
                "--force": None,
                "--proxy": None,
                "--pypi-server": None,
                "--print": False,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        assert os.path.exists(self.requirements_path) == 1
        with open(self.requirements_path, "r") as f:
            data = f.read().lower()
            self.assertEqual(data, "should_not_be_overwritten")

    def test_init_savepath_does_not_overwrite_existing_file_without_force(self):
        """
        Test that custom save paths are protected from accidental overwrite.
        """
        with open(self.alt_requirement_path, "w") as f:
            f.write("should_not_be_overwritten")
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": self.alt_requirement_path,
                "--use-local": None,
                "--force": None,
                "--proxy": None,
                "--pypi-server": None,
                "--print": False,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        assert os.path.exists(self.alt_requirement_path) == 1
        with open(self.alt_requirement_path, "r") as f:
            data = f.read().lower()
            self.assertEqual(data, "should_not_be_overwritten")

    def test_init_savepath_force_overwrites_existing_file(self):
        """
        Test that --force still allows overwriting a custom save path.
        """
        with open(self.alt_requirement_path, "w") as f:
            f.write("should_be_overwritten")
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": self.alt_requirement_path,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--print": False,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        assert os.path.exists(self.alt_requirement_path) == 1
        with open(self.alt_requirement_path, "r") as f:
            data = f.read().lower()
            self.assertNotEqual(data, "should_be_overwritten")
            for item in self.modules[:-3]:
                self.assertTrue(item.lower() in data)
            for item in self.modules2:
                self.assertTrue(item.lower() in data)

    @patch("pipreqs.pipreqs.requests.get", side_effect=requests.exceptions.ConnectionError)
    @patch("pipreqs.pipreqs.get_import_local")
    @patch("pipreqs.pipreqs.get_all_imports", return_value=["sample_import", "internal_lib"])
    def test_init_diff_and_clean_keep_unresolved_imports(self, _imports, get_import_local_mock, get_mock):
        """
        Test that --diff/--clean don't treat an imported package as unused
        because it isn't installed and the package index can't resolve it.
        """
        get_import_local_mock.return_value = [
            {"name": "sample-package", "version": "1.2.6", "exports": ["sample_import"]},
        ]
        original = "sample-package==1.2.6\ninternal-lib==1.2.0\nsample-import==0.1\n"
        for use_local in (False, True):
            with self.subTest(use_local=use_local):
                with open(self.requirements_path, "w") as f:
                    f.write(original)
                args = {
                    "<path>": self.project,
                    "--savepath": None,
                    "--print": False,
                    "--use-local": use_local,
                    "--force": None,
                    "--proxy": None,
                    "--pypi-server": None,
                    "--diff": self.requirements_path,
                    "--clean": None,
                    "--mode": None,
                }
                with patch("pipreqs.pipreqs.logging.info") as info:
                    pipreqs.init(args)
                message = info.call_args[0][0]
                self.assertTrue(message.endswith("imported: sample-import"), message)

                pipreqs.init({**args, "--diff": None, "--clean": self.requirements_path})
                with open(self.requirements_path, "r") as f:
                    self.assertEqual(f.read(), "sample-package==1.2.6\ninternal-lib==1.2.0\n")
        get_mock.assert_not_called()

    @patch("pipreqs.pipreqs.diff")
    @patch("pipreqs.pipreqs.get_all_imports", return_value=[])
    def test_init_savepath_existing_file_does_not_block_diff(self, get_all_imports_mock, diff_mock):
        """
        Test that --savepath protection does not block --diff mode.
        """
        with open(self.alt_requirement_path, "w") as f:
            f.write("already_exists")
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": self.alt_requirement_path,
                "--use-local": None,
                "--force": None,
                "--proxy": None,
                "--pypi-server": None,
                "--print": False,
                "--diff": self.alt_requirement_path,
                "--clean": None,
                "--mode": None,
            }
        )
        get_all_imports_mock.assert_called_once()
        diff_mock.assert_called_once()

    @patch("pipreqs.pipreqs.clean")
    @patch("pipreqs.pipreqs.get_all_imports", return_value=[])
    def test_init_savepath_existing_file_does_not_block_clean(self, get_all_imports_mock, clean_mock):
        """
        Test that --savepath protection does not block --clean mode.
        """
        with open(self.alt_requirement_path, "w") as f:
            f.write("already_exists")
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": self.alt_requirement_path,
                "--use-local": None,
                "--force": None,
                "--proxy": None,
                "--pypi-server": None,
                "--print": False,
                "--diff": None,
                "--clean": self.alt_requirement_path,
                "--mode": None,
            }
        )
        get_all_imports_mock.assert_called_once()
        clean_mock.assert_called_once()

    def test_get_import_name_without_alias(self):
        """
        Test that function get_name_without_alias()
        will work on a string.
        - Note: This isn't truly needed when pipreqs is walking
          the AST to find imports
        """
        import_name_with_alias = "requests as R"
        expected_import_name_without_alias = "requests"
        import_name_without_aliases = pipreqs.get_name_without_alias(import_name_with_alias)
        self.assertEqual(import_name_without_aliases, expected_import_name_without_alias)

    def test_custom_pypi_server(self):
        """
        Test that trying to get a custom pypi sever fails correctly
        """
        self.assertRaises(
            requests.exceptions.MissingSchema,
            pipreqs.init,
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": "nonexistent",
            },
        )

    @staticmethod
    def _simple_response(content_type, body, status_code=200):
        response = Mock(status_code=status_code, reason="OK", headers={"Content-Type": content_type})
        if "json" in content_type:
            response.json.return_value = body
        else:
            response.text = body
        return response

    @patch("pipreqs.pipreqs.requests.get")
    def test_simple_index_json(self, get_mock):
        """
        Test that a PEP 691 JSON simple index resolves the latest stable,
        non-yanked release
        """
        get_mock.return_value = self._simple_response(
            "application/vnd.pypi.simple.v1+json",
            {
                "name": "my-pkg",
                "files": [
                    {"filename": "my_pkg-1.2.0-py3-none-any.whl"},
                    {"filename": "my-pkg-1.10.0.tar.gz"},
                    {"filename": "my_pkg-1.11.0-py3-none-any.whl", "yanked": True},
                    {"filename": "my_pkg-2.0.0rc1-py3-none-any.whl"},
                ],
            },
        )
        result = pipreqs.get_imports_info(["my_pkg"], pypi_server="https://example.org/api/pypi/simple/")

        self.assertEqual(result, [{"name": "my_pkg", "version": "1.10.0"}])
        url = get_mock.call_args[0][0]
        self.assertEqual(url, "https://example.org/api/pypi/simple/my-pkg/")
        self.assertIn("application/vnd.pypi.simple.v1+json", get_mock.call_args[1]["headers"]["Accept"])

    @patch("pipreqs.pipreqs.requests.get")
    def test_simple_index_html(self, get_mock):
        """
        Test that a PEP 503 HTML simple index works, with or without a
        trailing slash on the server URL
        """
        get_mock.return_value = self._simple_response(
            "text/html",
            """<html><body>
            <a href="../../packages/foo-0.9.tar.gz#sha256=1">foo-0.9.tar.gz</a>
            <a href="../../packages/foo-1.0-py3-none-any.whl#sha256=2">foo-1.0-py3-none-any.whl</a>
            <a href="../../packages/foo-1.1.tar.gz" data-yanked="">foo-1.1.tar.gz</a>
            </body></html>""",
        )
        result = pipreqs.get_imports_info(["foo"], pypi_server="https://example.org/simple")
        self.assertEqual(result, [{"name": "foo", "version": "1.0"}])
        self.assertEqual(get_mock.call_args[0][0], "https://example.org/simple/foo/")

        result = pipreqs.get_imports_info(["foo"], pypi_server="https://devpi.example.org/root/pypi/+simple/")
        self.assertEqual(result, [{"name": "foo", "version": "1.0"}])
        self.assertEqual(get_mock.call_args[0][0], "https://devpi.example.org/root/pypi/+simple/foo/")

    @patch("pipreqs.pipreqs.requests.get")
    def test_simple_index_missing_package(self, get_mock):
        """
        Test that packages missing from a simple index are skipped
        """
        get_mock.return_value = self._simple_response("text/html", "Not Found", status_code=404)
        result = pipreqs.get_imports_info(["missing"], pypi_server="https://example.org/simple/")
        self.assertEqual(result, [])
        self.assertEqual(get_mock.call_args[0][0], "https://example.org/simple/missing/")

    @patch("pipreqs.pipreqs.requests.get")
    def test_simple_index_without_usable_files(self, get_mock):
        """
        Test that a project whose files are all yanked or unparseable is skipped
        """
        get_mock.return_value = self._simple_response(
            "application/vnd.pypi.simple.v1+json",
            {"files": [{"filename": "foo-1.0.tar.gz", "yanked": "broken"}, {"filename": "foo.exe"}]},
        )
        result = pipreqs.get_imports_info(["foo"], pypi_server="https://example.org/simple/")
        self.assertEqual(result, [])

    @patch("pipreqs.pipreqs.requests.get")
    def test_json_api_still_used_for_non_simple_servers(self, get_mock):
        """
        Test that non-simple server URLs keep using the JSON API
        """
        get_mock.return_value = Mock(
            status_code=200,
            content='{"info": {"name": "foo", "version": "2.0", "package_url": "https://example.org/foo"},'
            ' "releases": {"2.0": []}}',
        )
        result = pipreqs.get_imports_info(["foo"], pypi_server="https://example.org/pypi/")

        self.assertEqual(result, [{"name": "foo", "version": "2.0"}])
        self.assertEqual(get_mock.call_args[0][0], "https://example.org/pypi/foo/json")
        self.assertNotIn("headers", get_mock.call_args[1])

    @patch("pipreqs.pipreqs.requests.get")
    def test_json_api_error_status_is_skipped(self, get_mock):
        """
        Test that a non-200 JSON API response skips the package
        """
        get_mock.return_value = Mock(status_code=503, reason="Service Unavailable")
        result = pipreqs.get_imports_info(["foo"], pypi_server="https://example.org/pypi/")
        self.assertEqual(result, [])

    @patch("pipreqs.pipreqs.platform.python_version", return_value="3.7.17")
    @patch("pipreqs.pipreqs.requests.get")
    def test_json_api_skips_releases_for_newer_python(self, get_mock, _):
        """
        Test that the PyPI JSON API path picks the newest release that still
        supports the running Python, not just the newest release
        """
        get_mock.return_value = Mock(
            status_code=200,
            content=json.dumps(
                {
                    "info": {"name": "foo", "version": "4.19.1", "package_url": "https://example.org/foo"},
                    "releases": {
                        "4.16.0": [{"requires_python": ">=3.7"}],
                        "4.17.3": [{"requires_python": ">=3.7"}, {"requires_python": None}],
                        "4.18.0": [{"requires_python": ">=3.7", "yanked": True}],
                        "4.19.1": [{"requires_python": ">=3.8"}],
                        "5.0.0a1": [{"requires_python": ">=3.7"}],
                    },
                }
            ),
        )
        result = pipreqs.get_imports_info(["foo"], pypi_server="https://example.org/pypi/")
        self.assertEqual(result, [{"name": "foo", "version": "4.17.3"}])

    @patch("pipreqs.pipreqs.platform.python_version", return_value="3.6.15")
    @patch("pipreqs.pipreqs.requests.get")
    def test_json_api_falls_back_to_latest_without_compatible_release(self, get_mock, _):
        """
        Test that the latest release is still used when nothing supports the
        running Python
        """
        get_mock.return_value = Mock(
            status_code=200,
            content=json.dumps(
                {
                    "info": {"name": "foo", "version": "2.0", "package_url": "https://example.org/foo"},
                    "releases": {"1.0": [{"requires_python": ">=3.8"}], "2.0": [{"requires_python": ">=3.9"}]},
                }
            ),
        )
        result = pipreqs.get_imports_info(["foo"], pypi_server="https://example.org/pypi/")
        self.assertEqual(result, [{"name": "foo", "version": "2.0"}])

    @patch("pipreqs.pipreqs.platform.python_version", return_value="3.7.17")
    @patch("pipreqs.pipreqs.requests.get")
    def test_simple_index_skips_files_for_newer_python(self, get_mock, _):
        """
        Test that requires-python on simple index files (JSON and HTML) is honoured
        """
        get_mock.return_value = self._simple_response(
            "application/vnd.pypi.simple.v1+json",
            {
                "name": "foo",
                "files": [
                    {"filename": "foo-1.0-py3-none-any.whl", "requires-python": ">=3.6"},
                    {"filename": "foo-1.1.tar.gz"},
                    {"filename": "foo-2.0-py3-none-any.whl", "requires-python": ">=3.8"},
                ],
            },
        )
        result = pipreqs.get_imports_info(["foo"], pypi_server="https://example.org/simple/")
        self.assertEqual(result, [{"name": "foo", "version": "1.1"}])

        get_mock.return_value = self._simple_response(
            "text/html",
            """<a href="foo-1.0.tar.gz" data-requires-python="&gt;=3.6">foo-1.0.tar.gz</a>
            <a href="foo-2.0.tar.gz" data-requires-python="&gt;=3.8">foo-2.0.tar.gz</a>""",
        )
        result = pipreqs.get_imports_info(["foo"], pypi_server="https://example.org/simple/")
        self.assertEqual(result, [{"name": "foo", "version": "1.0"}])

    def test_python_supported(self):
        """
        Test Requires-Python checks, including missing and broken specs
        """
        self.assertTrue(pipreqs._python_supported(None, "3.7.1"))
        self.assertTrue(pipreqs._python_supported(">=3.7", "3.7.1"))
        self.assertFalse(pipreqs._python_supported(">=3.8", "3.7.1"))
        self.assertTrue(pipreqs._python_supported("not a spec", "3.7.1"))
        self.assertTrue(pipreqs._python_supported(">=3.13", "3.14.0rc1"))

    @patch("pipreqs.pipreqs.requests.get")
    def test_lookup_timeout_skips_package(self, get_mock):
        """
        Test that a timed out lookup is skipped instead of hanging or
        crashing, and the remaining packages are still resolved
        """
        ok = Mock(
            status_code=200,
            content='{"info": {"name": "bar", "version": "1.0", "package_url": "https://example.org/bar"},'
            ' "releases": {"1.0": []}}',
        )
        get_mock.side_effect = [requests.exceptions.ReadTimeout(), ok]

        result = pipreqs.get_imports_info(["foo", "bar"], pypi_server="https://example.org/pypi/")

        self.assertEqual(result, [{"name": "bar", "version": "1.0"}])
        for call in get_mock.call_args_list:
            self.assertEqual(call[1]["timeout"], pipreqs.PYPI_TIMEOUT)

    @patch("pipreqs.pipreqs.requests.get")
    def test_lookup_connection_error_skips_package(self, get_mock):
        """
        Test that an SSL or connection error on one lookup (issue #400)
        skips that package and the remaining packages are still resolved
        """
        ok = Mock(
            status_code=200,
            content='{"info": {"name": "bar", "version": "1.0", "package_url": "https://example.org/bar"},'
            ' "releases": {"1.0": []}}',
        )
        get_mock.side_effect = [requests.exceptions.SSLError(), requests.exceptions.ConnectionError(), ok]

        result = pipreqs.get_imports_info(["foo", "baz", "bar"], pypi_server="https://example.org/pypi/")

        self.assertEqual(result, [{"name": "bar", "version": "1.0"}])

    @patch("pipreqs.pipreqs.requests.get")
    def test_simple_index_timeout_skips_package(self, get_mock):
        """
        Test that simple index lookups use the timeout too
        """
        get_mock.side_effect = requests.exceptions.ConnectTimeout()
        result = pipreqs.get_imports_info(["foo"], pypi_server="https://example.org/simple/")
        self.assertEqual(result, [])
        self.assertEqual(get_mock.call_args[1]["timeout"], pipreqs.PYPI_TIMEOUT)

    def test_version_from_filename(self):
        """
        Test version extraction from wheel and sdist file names
        """
        cases = [
            ("my_pkg-1.0-py3-none-any.whl", "1.0"),
            ("my_pkg-1.0-1-cp312-cp312-manylinux_2_17_x86_64.whl", "1.0"),
            ("my-pkg-2.0.tar.gz", "2.0"),
            ("My.Pkg-3.0.zip", "3.0"),
            ("other_pkg-9.9.tar.gz", None),
            ("my_pkg-1.0.whl", None),
            ("my_pkg.tar.gz", None),
            ("my_pkg-1.0.exe", None),
        ]
        for filename, expected in cases:
            with self.subTest(filename=filename):
                self.assertEqual(pipreqs._version_from_filename(filename, "my-pkg"), expected)

    @patch("pipreqs.pipreqs.requests.get")
    def test_simple_index_prerelease_only(self, get_mock):
        """
        Test that a pre-release is used when no stable release exists
        """
        get_mock.return_value = self._simple_response(
            "application/vnd.pypi.simple.v1+json",
            {"files": [{"filename": "bar-0.1a1.tar.gz"}, {"filename": "bar-0.1a2.tar.gz"}]},
        )
        result = pipreqs.get_imports_info(["bar"], pypi_server="https://example.org/simple/")
        self.assertEqual(result, [{"name": "bar", "version": "0.1a2"}])

    def test_ignored_directory(self):
        """
        Test --ignore parameter
        """
        pipreqs.init(
            {
                "<path>": self.project_with_ignore_directory,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--ignore": ".ignored_dir,.ignore_second",
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        with open(os.path.join(self.project_with_ignore_directory, "requirements.txt"), "r") as f:
            data = f.read().lower()
            for item in ["click", "getpass"]:
                self.assertFalse(item.lower() in data)

    def test_get_all_imports_skips_default_ignored_directories(self):
        """
        Test that generated and environment directories are ignored by default.
        """
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "main.py"), "w") as f:
                f.write("import requests\n")

            for directory in pipreqs.DEFAULT_IGNORE_DIRS:
                ignored_path = os.path.join(project, directory)
                os.makedirs(ignored_path)
                with open(os.path.join(ignored_path, "ignored.py"), "w") as f:
                    f.write("import click\n")

            imports = pipreqs.get_all_imports(project)

        self.assertIn("requests", imports)
        self.assertNotIn("click", imports)

    def test_get_all_imports_tool_cache_does_not_hide_package(self):
        """
        Test that a cache folder named after a package (mypy writes
        .mypy_cache/<version>/requests/) doesn't make it look local, see #330
        """
        with tempfile.TemporaryDirectory() as project:
            with open(os.path.join(project, "foo.py"), "w") as f:
                f.write("import requests\n")
            cache = os.path.join(project, ".mypy_cache", "3.10", "requests")
            os.makedirs(cache)
            with open(os.path.join(cache, "__init__.py"), "w") as f:
                f.write("")

            self.assertEqual(pipreqs.get_all_imports(project), ["requests"])

    def test_get_all_imports_scans_build_and_dist_packages(self):
        """
        Test that real code in folders called build or dist is still scanned
        """
        with tempfile.TemporaryDirectory() as project:
            for folder, module in (("src/build", "packaging"), ("dist", "numpy")):
                os.makedirs(os.path.join(project, folder))
                with open(os.path.join(project, folder, "__init__.py"), "w") as f:
                    f.write("import {0}\n".format(module))

            self.assertEqual(sorted(pipreqs.get_all_imports(project)), ["numpy", "packaging"])

    def test_dynamic_version_no_pin_scheme(self):
        """
        Test --mode=no-pin
        """
        pipreqs.init(
            {
                "<path>": self.project_with_ignore_directory,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": "no-pin",
            }
        )
        with open(os.path.join(self.project_with_ignore_directory, "requirements.txt"), "r") as f:
            data = f.read().lower()
            for item in ["beautifulsoup4", "boto"]:
                self.assertTrue(item.lower() in data)

    def test_dynamic_version_gt_scheme(self):
        """
        Test --mode=gt
        """
        pipreqs.init(
            {
                "<path>": self.project_with_ignore_directory,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": "gt",
            }
        )
        with open(os.path.join(self.project_with_ignore_directory, "requirements.txt"), "r") as f:
            data = f.readlines()
            for item in data:
                symbol = ">="
                message = "symbol is not in item"
                self.assertIn(symbol, item, message)

    def test_dynamic_version_compat_scheme(self):
        """
        Test --mode=compat
        """
        pipreqs.init(
            {
                "<path>": self.project_with_ignore_directory,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": "compat",
            }
        )
        with open(os.path.join(self.project_with_ignore_directory, "requirements.txt"), "r") as f:
            data = f.readlines()
            for item in data:
                symbol = "~="
                message = "symbol is not in item"
                self.assertIn(symbol, item, message)

    def test_clean(self):
        """
        Test --clean parameter
        """
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        assert os.path.exists(self.requirements_path) == 1
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": None,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": self.requirements_path,
                "--mode": "non-pin",
            }
        )
        with open(self.requirements_path, "r") as f:
            data = f.read().lower()
            for item in self.modules[:-3]:
                self.assertTrue(item.lower() in data)

    def test_clean_with_imports_to_clean(self):
        """
        Test --clean parameter when there are imports to clean
        """
        cleaned_module = "sqlalchemy"
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        assert os.path.exists(self.requirements_path) == 1
        pipreqs.init(
            {
                "<path>": self.project_clean,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": None,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": self.requirements_path,
                "--mode": "non-pin",
            }
        )
        with open(self.requirements_path, "r") as f:
            data = f.read().lower()
            self.assertTrue(cleaned_module not in data)

    def test_diff_and_clean_read_utf8_requirements(self):
        """
        Test that requirements files are read as UTF-8 whatever the locale
        is, so a non-ASCII comment doesn't break --diff or --clean on Windows
        """
        with TemporaryDirectory() as temp_dir:
            requirements_path = os.path.join(temp_dir, "requirements.txt")
            with open(requirements_path, "w", encoding="utf-8") as requirements:
                requirements.write("# 项目依赖\ndocopt==0.6.2\nrequests==2.0\n")

            self.assertEqual(
                [r["name"] for r in pipreqs.parse_requirements(requirements_path)], ["docopt", "requests"]
            )
            pipreqs.clean(requirements_path, [{"name": "docopt"}])

            with open(requirements_path, encoding="utf-8") as requirements:
                self.assertEqual(requirements.read(), "# 项目依赖\ndocopt==0.6.2\n")

    def test_clean_keeps_used_requirement_with_inline_comment(self):
        with TemporaryDirectory() as temp_dir:
            requirements_path = os.path.join(temp_dir, "requirements.txt")
            used = "requests  # HTTP client\n"
            with open(requirements_path, "w") as requirements:
                requirements.write(used + "docopt==0.6.2  # old CLI\n")

            imports = [{"name": "requests"}]
            self.assertEqual(pipreqs.compare_modules(requirements_path, imports), {"docopt"})
            pipreqs.clean(requirements_path, imports)

            with open(requirements_path) as requirements:
                self.assertEqual(requirements.read(), used)

    def test_clean_keeps_requirement_with_unused_name_prefix(self):
        with TemporaryDirectory() as temp_dir:
            requirements_path = os.path.join(temp_dir, "requirements.txt")
            with open(requirements_path, "w") as requirements:
                requirements.write(
                    "invoice-tools==4.8.2\ninvoice-tools-pro==7.4.0\n"
                )

            pipreqs.clean(requirements_path, [{"name": "invoice-tools-pro"}])

            with open(requirements_path, "r") as requirements:
                self.assertEqual(
                    requirements.read(), "invoice-tools-pro==7.4.0\n"
                )

    def test_clean_keeps_used_requirement_with_extras(self):
        """
        Test that --diff/--clean recognise requests[security] as the
        requests distribution, so a used extras requirement is not
        reported unused or deleted, while an unused one still is
        """
        with TemporaryDirectory() as temp_dir:
            requirements_path = os.path.join(temp_dir, "requirements.txt")
            with open(requirements_path, "w") as requirements:
                requirements.write(
                    "requests[security]==2.32.0\nunused-pkg[extra]==1.0\n"
                )

            self.assertEqual(
                [r["name"] for r in pipreqs.parse_requirements(requirements_path)],
                ["requests", "unused-pkg"],
            )
            self.assertEqual(
                pipreqs.compare_modules(requirements_path, [{"name": "requests"}]),
                {"unused-pkg"},
            )

            pipreqs.clean(requirements_path, [{"name": "requests"}])

            with open(requirements_path, "r") as requirements:
                self.assertEqual(requirements.read(), "requests[security]==2.32.0\n")

    def test_clean_keeps_used_requirement_with_marker_only(self):
        """
        Test that an environment marker is not mistaken for a version
        specifier: requests[security] ; python_version >= "3.10" has no
        version, so the marker's >= must not leak into the parsed name
        and --clean must keep the used line unchanged. An unused line
        whose marker follows the name with no space must still be removed
        """
        with TemporaryDirectory() as temp_dir:
            requirements_path = os.path.join(temp_dir, "requirements.txt")
            with open(requirements_path, "w") as requirements:
                requirements.write(
                    'requests[security] ; python_version >= "3.10"\n'
                    "requests-oauthlib[extra] == 1\n"
                    'unusedpkg; python_version >= "3.10"\n'
                )

            self.assertEqual(
                [r["name"] for r in pipreqs.parse_requirements(requirements_path)],
                ["requests", "requests-oauthlib", "unusedpkg"],
            )
            self.assertEqual(
                pipreqs.compare_modules(requirements_path, [{"name": "requests"}]),
                {"requests-oauthlib", "unusedpkg"},
            )

            pipreqs.clean(requirements_path, [{"name": "requests"}])

            with open(requirements_path, "r") as requirements:
                self.assertEqual(
                    requirements.read(),
                    'requests[security] ; python_version >= "3.10"\n',
                )

    def test_clean_keeps_used_direct_url_requirement(self):
        used = (
            'Requests[security] @ https://example.com/packages;build=2/requests.tar.gz#sha256=abc '
            '; python_version >= "3.10" \\\n'
            '    --hash=sha256:abc\n'
            "Requests @ https://example.com/requests.tar.gz --config-settings=build-option=value\n"
        )
        bare = (
            "git+ssh://git@example.com/project.git@v1\n"
            "https://example.com/project.tar.gz\n"
            "3to2-1.1.1.tar.gz\n"
        )
        with TemporaryDirectory() as temp_dir:
            requirements_path = os.path.join(temp_dir, "requirements.txt")
            with open(requirements_path, "w") as requirements:
                requirements.write(
                    used
                    + "  unused-pkg@ git+ssh://git@example.com/unused-pkg.git@v1 # release\n"
                    + "3to2 @ https://example.com/3to2.tar.gz \\\n    --hash=sha256:def\n"
                    + bare
                )

            self.assertEqual(
                pipreqs.parse_requirements(requirements_path),
                [
                    {"name": "Requests", "version": None},
                    {"name": "unused-pkg", "version": None},
                    {"name": "3to2", "version": None},
                ],
            )
            self.assertEqual(
                pipreqs.compare_modules(requirements_path, [{"name": "requests"}]),
                {"unused-pkg", "3to2"},
            )

            pipreqs.clean(requirements_path, [{"name": "requests"}])

            with open(requirements_path, "r") as requirements:
                self.assertEqual(requirements.read(), used + bare)

    def test_compare_modules(self):
        test_cases = [
            (self.empty_filepath, [], set()),  # both empty
            (self.empty_filepath, self.parsed_packages, set()),  # only file empty
            (
                self.imports_filepath,
                [],
                set(package["name"] for package in self.parsed_packages),
            ),  # only imports empty
            (self.imports_filepath, self.parsed_packages, set()),  # no difference
            (
                self.imports_filepath,
                self.parsed_packages[1:],
                set([self.parsed_packages[0]["name"]]),
            ),  # common case
        ]

        for test_case in test_cases:
            with self.subTest(test_case):
                filename, imports, expected_modules_not_imported = test_case

                modules_not_imported = pipreqs.compare_modules(filename, imports)

                self.assertSetEqual(modules_not_imported, expected_modules_not_imported)

    def test_output_requirements(self):
        """
        Test --print parameter
        It should print to stdout the same content as requeriments.txt
        """

        capturedOutput = StringIO()
        sys.stdout = capturedOutput

        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": True,
                "--use-local": None,
                "--force": None,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )
        pipreqs.init(
            {
                "<path>": self.project,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )

        with open(self.requirements_path, "r") as f:
            file_content = f.read().lower()
            stdout_content = capturedOutput.getvalue().lower()
            self.assertTrue(file_content == stdout_content)

    def test_import_notebooks(self):
        """
        Test the function get_all_imports() using .ipynb file
        """
        self.mock_scan_notebooks()
        imports = pipreqs.get_all_imports(self.project_with_notebooks)
        for item in imports:
            self.assertTrue(item.lower() in self.modules, "Import is missing: " + item)
        not_desired_imports = ["time", "logging", "curses", "__future__", "django", "models", "FastAPI", "sklearn"]
        for not_desired_import in not_desired_imports:
            self.assertFalse(
                not_desired_import in imports,
                f"{not_desired_import} was imported, but it should not have been."
            )

    def test_invalid_notebook(self):
        """
        Test that invalid notebook files cannot be imported.
        """
        self.mock_scan_notebooks()
        self.assertRaises(SyntaxError, pipreqs.get_all_imports, self.project_with_invalid_notebooks)

    def test_ipynb_2_py(self):
        """
        Test the function ipynb_2_py() which converts .ipynb file to .py format
        """
        python_imports = pipreqs.get_all_imports(self.python_path_same_imports)
        notebook_imports = pipreqs.get_all_imports(self.notebook_path_same_imports)
        self.assertEqual(python_imports, notebook_imports)

    def test_file_ext_is_allowed(self):
        """
        Test the  function file_ext_is_allowed()
        """
        self.assertTrue(pipreqs.file_ext_is_allowed("main.py", [".py"]))
        self.assertTrue(pipreqs.file_ext_is_allowed("main.py", [".py", ".ipynb"]))
        self.assertFalse(pipreqs.file_ext_is_allowed("main.py", [".ipynb"]))

    def test_parse_requirements(self):
        """
        Test parse_requirements function
        """
        test_cases = [
            (self.empty_filepath, []),  # empty file
            (self.imports_filepath, self.parsed_packages),  # imports with versions
            (
                self.imports_no_version_filepath,
                self.parsed_packages_no_version,
            ),  # imports without versions
            (
                self.imports_any_version_filepath,
                self.parsed_packages_any_version,
            ),  # imports with and without versions
        ]

        for test in test_cases:
            with self.subTest(test):
                filename, expected_parsed_requirements = test

                parsed_requirements = pipreqs.parse_requirements(filename)

                self.assertListEqual(parsed_requirements, expected_parsed_requirements)

    def test_parse_requirements_ignores_whitespace_only_lines(self):
        with TemporaryDirectory() as temp_dir:
            requirements_path = os.path.join(temp_dir, "requirements.txt")
            with open(requirements_path, "w") as requirements:
                requirements.write("httpx==0.28.1\n   \n\t\nrich==13.9.4\n")

            self.assertListEqual(
                pipreqs.parse_requirements(requirements_path),
                [
                    {"name": "httpx", "version": "0.28.1"},
                    {"name": "rich", "version": "13.9.4"},
                ],
            )

    def test_parse_requirements_digit_leading_names(self):
        """
        Test that requirements whose distribution name starts with a digit
        are parsed, so diff and clean can see them, while a bare archive
        filename is not mistaken for a requirement
        """
        with TemporaryDirectory() as temp_dir:
            requirements_path = os.path.join(temp_dir, "requirements.txt")
            with open(requirements_path, "w") as requirements:
                requirements.write(
                    "3to2==1.1.1\n"
                    "51degrees-mobile-detector>=4.0\n"
                    "3to2-1.1.1.tar.gz\n"
                    "requests==2.0\n"
                )

            self.assertListEqual(
                pipreqs.parse_requirements(requirements_path),
                [
                    {"name": "3to2", "version": "1.1.1"},
                    {"name": "51degrees-mobile-detector", "version": "4.0"},
                    {"name": "requests", "version": "2.0"},
                ],
            )
            self.assertEqual(
                pipreqs.compare_modules(requirements_path, [{"name": "requests"}]),
                {"3to2", "51degrees-mobile-detector"},
            )

            pipreqs.clean(requirements_path, [{"name": "requests"}])
            with open(requirements_path, "r") as requirements:
                self.assertEqual(
                    requirements.read(), "3to2-1.1.1.tar.gz\nrequests==2.0\n"
                )

    @patch("sys.exit")
    def test_parse_requirements_handles_file_not_found(self, exit_mock):
        captured_output = StringIO()
        sys.stdout = captured_output

        # This assertion is needed, because since "sys.exit" is mocked, the program won't end,
        # and the code that is after the except block will be run
        with self.assertRaises(UnboundLocalError):
            pipreqs.parse_requirements(self.non_existing_filepath)

            exit_mock.assert_called_once_with(1)

            printed_text = captured_output.getvalue().strip()
            sys.stdout = sys.__stdout__

            self.assertEqual(printed_text, "File xpto was not found. Please, fix it and run again.")

    def test_ignore_notebooks(self):
        """
        Test if notebooks are ignored when the scan-notebooks parameter is False
        """
        notebook_requirement_path = os.path.join(self.project_with_notebooks, "requirements.txt")

        pipreqs.init(
            {
                "<path>": self.project_with_notebooks,
                "--savepath": None,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--print": False,
                "--diff": None,
                "--clean": None,
                "--mode": None,
                "--scan-notebooks": False,
            }
        )
        assert os.path.exists(notebook_requirement_path) == 1
        assert os.path.getsize(notebook_requirement_path) == 1    # file only has a "\n", meaning it's empty

    def test_pipreqs_get_imports_from_pyw_file(self):
        pyw_test_dirpath = os.path.join(os.path.dirname(__file__), "_data_pyw")
        requirements_path = os.path.join(pyw_test_dirpath, "requirements.txt")

        pipreqs.init(
            {
                "<path>": pyw_test_dirpath,
                "--savepath": None,
                "--print": False,
                "--use-local": None,
                "--force": True,
                "--proxy": None,
                "--pypi-server": None,
                "--diff": None,
                "--clean": None,
                "--mode": None,
            }
        )

        self.assertTrue(os.path.exists(requirements_path))

        expected_imports = [
            "airflow",
            "matplotlib",
            "numpy",
            "pandas",
            "tensorflow",
        ]

        with open(requirements_path, "r") as f:
            imports_data = f.read().lower()
            for _import in expected_imports:
                self.assertTrue(
                    _import.lower() in imports_data,
                    f"'{_import}' import was expected but not found.",
                )

        os.remove(requirements_path)

    def mock_scan_notebooks(self):
        pipreqs.scan_noteboooks = Mock(return_value=True)
        pipreqs.handle_scan_noteboooks()

    def test_get_locally_installed_packages_pep517_without_top_level(self):
        """
        Test that packages without top_level.txt (e.g. flit/hatchling) are detected via RECORD.
        """
        import importlib.metadata
        from pathlib import PurePosixPath
        from unittest.mock import MagicMock, patch

        fake_dist = MagicMock()
        fake_dist.metadata = {"Name": "modern-pkg"}
        fake_dist.version = "1.2.3"
        fake_dist.read_text.return_value = None
        fake_dist.files = [
            PurePosixPath("modern_pkg/__init__.py"),
            PurePosixPath("modern_pkg/core.py"),
            PurePosixPath("modern_pkg-1.2.3.dist-info/METADATA"),
            PurePosixPath("modern_pkg-1.2.3.dist-info/RECORD"),
        ]

        with patch.object(importlib.metadata, "distributions", return_value=[fake_dist]):
            packages = pipreqs.get_locally_installed_packages()

        self.assertEqual(len(packages), 1)
        self.assertEqual(packages[0]["name"], "modern-pkg")
        self.assertEqual(packages[0]["version"], "1.2.3")
        self.assertEqual(packages[0]["exports"], ["modern_pkg"])

    @staticmethod
    def _fake_dist(name, version, files):
        from pathlib import PurePosixPath
        from unittest.mock import MagicMock

        dist = MagicMock()
        dist.metadata = {"Name": name}
        dist.version = version
        dist.read_text.return_value = None
        dist.files = [PurePosixPath(f) for f in files]
        return dist

    def test_get_locally_installed_packages_skips_non_module_record_entries(self):
        """
        Test that scripts installed outside site-packages and caches listed in
        RECORD aren't reported as importable modules
        """
        import importlib.metadata

        dist = self._fake_dist(
            "tool",
            "1.0",
            ["tool/__init__.py", "../../bin/tool", "__pycache__/tool.cpython-313.pyc", "helper.py"],
        )
        with patch.object(importlib.metadata, "distributions", return_value=[dist]):
            packages = pipreqs.get_locally_installed_packages()

        self.assertEqual(packages[0]["exports"], ["tool", "helper"])

    def test_get_locally_installed_packages_keeps_first_copy(self):
        """
        Test that a package installed twice on sys.path is reported once, as
        the first copy found, which is the one Python imports
        """
        import importlib.metadata

        first = self._fake_dist("charset-normalizer", "3.5.3", ["charset_normalizer/__init__.py"])
        stale = self._fake_dist("charset_normalizer", "3.5.2", ["charset_normalizer/__init__.py"])
        with patch.object(importlib.metadata, "distributions", return_value=[first, stale]):
            packages = pipreqs.get_locally_installed_packages()

        self.assertEqual([(p["name"], p["version"]) for p in packages], [("charset-normalizer", "3.5.3")])

    def tearDown(self):
        """
        Remove requiremnts.txt files that were written
        """
        try:
            os.remove(self.requirements_path)
        except OSError:
            pass
        try:
            os.remove(self.alt_requirement_path)
        except OSError:
            pass


if __name__ == "__main__":
    unittest.main()
