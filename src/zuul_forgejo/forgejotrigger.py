# Copyright 2019 Red Hat, Inc.
# Copyright 2023 Acme Gating, LLC
#
# Derived from zuul/driver/gitlab/gitlabtrigger.py (Zuul 14.3.0) and modified for
# Forgejo. See the NOTICE file.
#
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
import logging
import voluptuous as v
from zuul_forgejo.forgejomodel import ForgejoEventFilter
from zuul.trigger import BaseTrigger
from zuul.driver.util import scalar_or_list, to_list, make_regex, ZUUL_REGEX


class ForgejoTrigger(BaseTrigger):
    name = 'forgejo'
    log = logging.getLogger("zuul.trigger.ForgejoTrigger")

    def getEventFilters(self, connection_name, trigger_config,
                        parse_context):
        efilters = []
        pcontext = parse_context
        for trigger in to_list(trigger_config):
            with pcontext.confAttr(trigger, 'event') as attr:
                types = [make_regex(x, pcontext)
                         for x in to_list(attr)]
            with pcontext.confAttr(trigger, 'branch') as attr:
                branches = [make_regex(x, pcontext)
                            for x in to_list(attr)]
            with pcontext.confAttr(trigger, 'ref') as attr:
                refs = [make_regex(x, pcontext)
                        for x in to_list(attr)]
            with pcontext.confAttr(trigger, 'comment') as attr:
                comments = [make_regex(x, pcontext)
                            for x in to_list(attr)]

            f = ForgejoEventFilter(
                connection_name=connection_name,
                trigger=self,
                types=types,
                actions=to_list(trigger.get('action')),
                branches=branches,
                comments=comments,
                refs=refs,
                labels=to_list(trigger.get('labels')),
                unlabels=to_list(trigger.get('unlabels')),
                debug=trigger.get('debug'),
            )
            efilters.append(f)
        return efilters


def getSchema():
    forgejo_trigger = {
        v.Required('event'):
            scalar_or_list(
                v.Any(
                    'fj_pull_request',
                    'fj_push',
                )),
        'action': scalar_or_list(str),
        'branch': scalar_or_list(v.Any(ZUUL_REGEX, str)),
        'comment': scalar_or_list(v.Any(ZUUL_REGEX, str)),
        'ref': scalar_or_list(v.Any(ZUUL_REGEX, str)),
        'labels': scalar_or_list(str),
        'unlabels': scalar_or_list(str),
        'debug': bool,
    }
    return forgejo_trigger
