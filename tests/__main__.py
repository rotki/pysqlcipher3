import optparse
import os
import sys
import unittest

# Appended, not prepended: an installed wheel in site-packages wins over the
# source tree, so CI can run this suite against the built wheel. With an
# in-place build (setup.py build_ext -i) the source tree is still found.
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.backup import suite as backup_suite
from tests.dbapi import suite as dbapi_suite
from tests.factory import suite as factory_suite
from tests.free_threading import suite as free_threading_suite
from tests.hooks import suite as hooks_suite
from tests.regression import suite as regression_suite
from tests.sqlcipher import suite as sqlcipher_suite
from tests.transactions import suite as transactions_suite
from tests.thread_safety import suite as thread_safety_suite
from tests.ttypes import suite as types_suite
from tests.userfunctions import suite as userfunctions_suite


def test(verbosity=1, failfast=False):
    runner = unittest.TextTestRunner(verbosity=verbosity, failfast=failfast)
    all_tests = unittest.TestSuite((
        free_threading_suite(),
        thread_safety_suite(),
        backup_suite(),
        dbapi_suite(),
        factory_suite(),
        hooks_suite(),
        regression_suite(),
        sqlcipher_suite(),
        transactions_suite(),
        types_suite(),
        userfunctions_suite()))
    results = runner.run(all_tests)
    return results.failures, results.errors


if __name__ == '__main__':
    parser = optparse.OptionParser()
    parser.add_option('-v', '--verbosity', default=1, dest='verbosity',
                      type='int', help='output verbosity, default=1')
    parser.add_option('-f', '--failfast', action='store_true', dest='failfast')
    options, args = parser.parse_args()

    failures, errors = test(options.verbosity, options.failfast)
    if failures or errors:
        sys.exit(1)
