# Copyright 2019 Red Hat, Inc.
# Copyright 2024 Acme Gating, LLC
#
# Derived from zuul/driver/gitlab/gitlabreporter.py (Zuul 14.3.0) and modified for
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
import time
import logging
import voluptuous as v

from zuul import model
from zuul.reporter import BaseReporter
from zuul.lib.logutil import get_annotated_logger
from zuul_forgejo.forgejosource import ForgejoSource
from zuul.exceptions import MergeFailure

STATUS_STATES = ('pending', 'success', 'failure', 'error')
MERGE_METHODS = ('merge', 'rebase', 'rebase-merge', 'squash',
                 'fast-forward-only')


class ForgejoReporter(BaseReporter):
    """Sends off reports to Forgejo."""

    name = 'forgejo'
    log = logging.getLogger("zuul.ForgejoReporter")

    # Merge modes supported by Forgejo, by Zuul merge mode.
    merge_modes = {
        model.MERGER_MERGE: 'merge',
        model.MERGER_MERGE_RESOLVE: 'merge',
        model.MERGER_SQUASH_MERGE: 'squash',
        model.MERGER_REBASE: 'rebase',
    }

    def __init__(self, driver, connection, pipeline, config=None):
        super().__init__(driver, connection, config)
        self._create_comment = self.config.get('comment', True)
        self._status = self.config.get('status', None)
        self._status_context = self.config.get('status-context', None)
        self._merge = self.config.get('merge', False)
        self._merge_method = self.config.get('merge-method', None)

    def report(self, item, phase1=True, phase2=True):
        """Report on an event."""
        for change in item.changes:
            self._reportChange(item, change, phase1, phase2)
        return []

    def _reportChange(self, item, change, phase1=True, phase2=True):
        if not isinstance(change.project.source, ForgejoSource):
            return

        if change.project.source.connection.canonical_hostname != \
                self.connection.canonical_hostname:
            return

        if hasattr(change, 'number'):
            if phase1:
                if self._status is not None:
                    self.setStatus(item, change)
                if self._create_comment:
                    self.addPRComment(item, change)
            if phase2 and self._merge:
                self.mergePR(item, change)

    def addPRComment(self, item, change, comment=None):
        log = get_annotated_logger(self.log, item.event)
        message = comment or self._formatItemReport(item)
        project = change.project.name
        number = change.number
        log.debug('Reporting change %s, params %s, message: %s',
                  change, self.config, message)
        self.connection.commentPR(project, number, message,
                                  event=item.event)

    def setStatus(self, item, change):
        log = get_annotated_logger(self.log, item.event)
        pipeline = item.manager.pipeline.name
        context = self._status_context or 'zuul/%s' % pipeline
        url = item.formatItemUrl()
        description = '%s status: %s' % (pipeline, self._status)
        log.debug('Reporting change %s, status %s (%s)', change,
                  self._status, context)
        self.connection.setCommitStatus(
            change.project.name, change.patchset, self._status, context,
            description, url, event=item.event)

    def mergePR(self, item, change):
        project = change.project.name
        number = change.number

        method = self._merge_method
        if method is None:
            merge_mode = item.current_build_set.getMergeMode(change)
            if merge_mode not in self.merge_modes:
                mode = model.get_merge_mode_name(merge_mode)
                self.log.warning(
                    'Merge mode %s not supported by Forgejo', mode)
                raise MergeFailure(
                    'Merge mode %s not supported by Forgejo' % mode)
            method = self.merge_modes[merge_mode]

        for i in [1, 2]:
            try:
                # Pin the merge to the tested commit.
                self.connection.mergePR(project, number, method,
                                        sha=change.patchset)
                change.is_merged = True
                return
            except MergeFailure:
                self.log.exception(
                    'Merge attempt of change %s  %s/2 failed.' %
                    (change, i), exc_info=True)
                if i == 1:
                    time.sleep(2)
        self.log.warning(
            'Merge of change %s failed after 2 attempts, giving up' %
            change)
        raise MergeFailure('Merge of change %s failed' % change)

    def getSubmitAllowNeeds(self, manager):
        return []


def getSchema():
    forgejo_reporter = v.Schema({
        'comment': bool,
        'status': v.Any(*STATUS_STATES),
        'status-context': str,
        'merge': bool,
        'merge-method': v.Any(*MERGE_METHODS),
    })
    return forgejo_reporter
