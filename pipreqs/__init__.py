import os
import re
from importlib.metadata import PackageNotFoundError, version

__author__ = 'Vadim Kravcenko'
__email__ = 'vadim.kravcenko@gmail.com'


def _get_version():
    try:
        return version("pipreqs")
    except PackageNotFoundError:
        # Running from a source checkout that isn't installed
        pyproject = os.path.join(os.path.dirname(os.path.dirname(__file__)), "pyproject.toml")
        try:
            with open(pyproject, encoding="utf-8") as f:
                match = re.search(r'^version\s*=\s*"([^"]+)"', f.read(), re.MULTILINE)
            return match.group(1) if match else "unknown"
        except OSError:
            return "unknown"


__version__ = _get_version()
