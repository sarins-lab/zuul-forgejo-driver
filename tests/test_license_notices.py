# Licensed under the Apache License, Version 2.0 (the "License"); you may
# not use this file except in compliance with the License. You may obtain
# a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
# License for the specific language governing permissions and limitations
# under the License.
"""The driver is derived from Zuul's GitLab driver: keep its notices.

See NOTICE and docs/REVIEW.md. This checks the module files as imported, so it
also works against an installed package.
"""

import pathlib
import unittest

import zuul_forgejo


class TestLicenseNotices(unittest.TestCase):

    def test_every_module_keeps_the_notices(self):
        package = pathlib.Path(zuul_forgejo.__file__).parent
        modules = sorted(package.glob('*.py'))
        self.assertGreaterEqual(len(modules), 6)
        for module in modules:
            head = module.read_text()[:1500]
            for needed in ('# Copyright ',
                           '# Derived from zuul/driver/gitlab/',
                           'modified for',
                           'Apache License, Version 2.0'):
                with self.subTest(module=module.name, needed=needed):
                    self.assertIn(needed, head)
