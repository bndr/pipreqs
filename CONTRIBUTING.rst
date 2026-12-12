============
Contributing
============

Contributions are welcome, from bug reports to new mappings to bigger
features. This page explains how to report a problem, set up the project and
get a pull request merged.

Reporting bugs
--------------

Open an issue at https://github.com/bndr/pipreqs/issues. Search first, a lot of
reports turn out to be duplicates of an existing issue. A good report includes:

* the pipreqs version (``pip show pipreqs``) and your Python version and OS
* the exact command you ran
* a small project layout or the imports that trigger the problem
* what you expected in ``requirements.txt`` and what you got instead

If an import resolves to the wrong package, say which package you expected.
Many of those are fixed with a one-line mapping (see below).

Asking for features
-------------------

Open an issue before writing any code, so we can agree on the approach first.
Every pull request needs an issue anyway (see below). Keep the scope narrow and
explain the use case. pipreqs is a small tool on purpose, so features that
only help a few setups may be better handled with an existing option like ``--mapping-file``, ``--ignore`` or ``--mode``.

Setting up
----------

pipreqs supports Python 3.9 to 3.14 and PyPy 3.11. Development uses Poetry::

    $ git clone git@github.com:<your-username>/pipreqs.git
    $ cd pipreqs
    $ poetry install --with dev

Then work on a branch::

    $ git checkout -b fix-something

Running the checks
------------------

Run the linter and the test suite before you push::

    $ poetry run flake8 pipreqs tests
    $ poetry run python -m unittest discover

To run one test module or a single test::

    $ poetry run python -m unittest tests.test_pipreqs
    $ poetry run python -m unittest tests.test_pipreqs.TestPipreqs.test_get_all_imports

``poetry run tox`` runs the suite on every Python version you have installed
(``pyenv`` or ``asdf`` make it easy to install several). CI runs it on all
supported versions on Linux, and on Windows and macOS for the latest Python, so
you don't need every version locally.

Some tests query PyPI, so they need network access and can fail now and then on
a flaky connection. Rerun them before assuming your change broke something.

Mappings
--------

``pipreqs/mapping`` maps an import name to the PyPI package that provides it,
one per line as ``import_name:package_name``, for example
``yaml:PyYAML``. Add an entry only when the import name doesn't already resolve
to the right package, and check the package on PyPI first. Use the name as it
appears in the installed ``.dist-info`` folder (underscores, not hyphens), so
pipreqs can match it to locally installed packages. If an import name is used by
several unrelated packages, leave it unmapped rather than guess.

``pipreqs/stdlib`` lists standard library modules, which are never written to
``requirements.txt``. Update it when a new Python version adds or removes
modules.

Pull requests
-------------

* Every pull request must be linked to an issue. If there isn't one yet, open
  it first and describe the problem, then reference it in the pull request
  description (``Fixes #123``). Pull requests without a linked issue may be
  closed. Typo fixes in the docs are the only exception.
* Keep each pull request to one fix or feature.
* Add a test that fails without your change. Test fixtures live under
  ``tests/``.
* Update ``README.rst`` when you add or change a command-line option.
* Don't bump the version or edit ``HISTORY.rst``, the maintainers do that when
  they cut a release.
* Keep the diff focused: no unrelated reformatting or dependency bumps.
* The flake8 line limit is 120 characters.

CI for a first-time contributor's pull request needs a maintainer's approval
before it runs, so it may sit for a bit before you see results. Running the
checks above locally first saves a round trip.

Releases
--------

Releases are published to PyPI from a GitHub release by the ``publish.yml``
workflow. Only maintainers create releases.
