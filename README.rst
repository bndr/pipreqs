=============================================================================
``pipreqs`` - Generate requirements.txt file for any project based on imports
=============================================================================

.. image:: https://github.com/bndr/pipreqs/actions/workflows/tests.yml/badge.svg
        :target: https://github.com/bndr/pipreqs/actions/workflows/tests.yml


.. image:: https://img.shields.io/pypi/v/pipreqs.svg
        :target: https://pypi.python.org/pypi/pipreqs


.. image:: https://codecov.io/gh/bndr/pipreqs/branch/master/graph/badge.svg?token=0rfPfUZEAX
        :target: https://codecov.io/gh/bndr/pipreqs

.. image:: https://img.shields.io/pypi/l/pipreqs.svg
        :target: https://pypi.python.org/pypi/pipreqs



Installation
------------

.. code-block:: sh

    pip install pipreqs

Obs.: if you don't want support for jupyter notebooks, you can install pipreqs without the dependencies that give support to it. 
To do so, run:

.. code-block:: sh

    pip install --no-deps pipreqs
    pip install yarg==0.1.9 docopt==0.6.2

Usage
-----

::

    Usage:
        pipreqs [options] [<path>]

    Arguments:
        <path>                The path to the directory containing the application files for which a requirements file
                              should be generated (defaults to the current working directory)

    Options:
        --use-local           Use ONLY local package info instead of querying PyPI
        --mapping-file <file>  Add or override import-to-package mappings from a file
        --pypi-server <url>   Use custom PyPi server. Both the JSON API (e.g. https://pypi.org/pypi/) and simple index
                              URLs ending in /simple/ are supported
        --proxy <url>         Use Proxy, parameter will be passed to requests library. You can also just set the
                              environments parameter in your terminal:
                              $ export HTTP_PROXY="http://10.10.1.10:3128"
                              $ export HTTPS_PROXY="https://10.10.1.10:1080"
        --debug               Print debug information
        --ignore <dirs>...    Ignore extra directories, each separated by a comma
        --no-follow-links     Do not follow symbolic links in the project
        --ignore-errors       Ignore errors while scanning files
        --encoding <charset>  Use encoding parameter for file open
        --savepath <file>     Save the list of requirements in the given file
        --print               Output the list of requirements in the standard output
        --force               Overwrite existing requirements.txt
        --diff <file>         Compare modules in requirements.txt to project imports
        --clean <file>        Clean up requirements.txt by removing modules that are not imported in project
        --mode <scheme>       Enables dynamic versioning with <compat>, <gt> or <non-pin> schemes
                              <compat> | e.g. Flask~=1.1.2
                              <gt>     | e.g. Flask>=1.1.2
                              <no-pin> | e.g. Flask
        --scan-notebooks      Look for imports in jupyter notebook files.

Example
-------

::

    $ pipreqs /home/project/location
    Successfully saved requirements file in /home/project/location/requirements.txt

Contents of requirements.txt

::

    wheel==0.23.0
    Yarg==0.1.9
    docopt==0.6.2

Custom package mappings
-----------------------

Use ``--mapping-file`` when an import name maps to a different distribution in
your project. The UTF-8 file uses one ``import-name:package-name`` pair per line.
It can add new entries and override individual bundled mappings. Blank lines
and lines starting with ``#`` are skipped. The package name may carry extras,
for example ``requests:requests[security]``; the base distribution is looked
up and the extras are kept in the generated requirement.

::

    $ cat package-mapping.txt
    acme_widgets:acme-widgets
    $ pipreqs --mapping-file package-mapping.txt /home/project/location

Local module name collisions
----------------------------

``pipreqs`` treats Python files and importable package directories in the
scanned tree as local modules. If one of those names matches an external
import, the matching import is omitted from the generated requirements.

For example, a local file named ``yaml.py`` can hide an external
``import yaml`` even when that file is in a subdirectory and is not the
module used by the importing code. Rename the conflicting local module when
possible. If the directory containing it does not need to be scanned, ignore
that directory, for example ``--ignore util``.

Why not pip freeze?
-------------------

- ``pip freeze`` only saves the packages that are installed with ``pip install`` in your environment.
- ``pip freeze`` saves all packages in the environment including those that you don't use in your current project (if you don't have ``virtualenv``).
- and sometimes you just need to create ``requirements.txt`` for a new project without installing modules.

Maintainers
-----------

- `Srinivas Chippagiri <https://github.com/cvas22>`_
- `Jonas Eschle <https://github.com/jonas-eschle>`_
