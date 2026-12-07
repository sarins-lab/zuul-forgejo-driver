# Copyright 2019 Red Hat, Inc.
# Copyright 2022 Acme Gating, LLC
#
# Derived from zuul/driver/gitlab/gitlabconnection.py (Zuul 14.3.0) and modified for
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
import threading
import json
import cherrypy
import voluptuous as v
import time
import uuid
import re
import requests
import urllib3
import hmac
import hashlib

import dateutil.parser

from opentelemetry import trace

from zuul.connection import (
    BaseConnection, ZKChangeCacheMixin, ZKBranchCacheMixin
)
from zuul.web.handler import BaseWebController
from zuul.lib import tracing
from zuul.lib.http import ZuulHTTPAdapter
from zuul.lib.logutil import get_annotated_logger
from zuul.lib.config import any_to_bool
from zuul.exceptions import MergeFailure
from zuul.model import Branch, Ref, Tag, FalseWithReason
from zuul_forgejo.forgejomodel import ForgejoTriggerEvent, PullRequest
from zuul.zk.branch_cache import BranchCache, BranchFlag, BranchInfo
from zuul.zk.change_cache import (
    AbstractChangeCache,
    ChangeKey,
    ConcurrentUpdateError,
)
from zuul.zk.event_queues import ConnectionEventQueue

TIMEOUT = 30
PAGE_SIZE = 50
# Forgejo answers 405 "Please try again later" while it is still working
# out whether a pull request can be merged.
MERGE_RETRIES = 15
MERGE_RETRY_DELAY = 2


class ForgejoChangeCache(AbstractChangeCache):
    log = logging.getLogger("zuul.driver.ForgejoChangeCache")

    CHANGE_TYPE_MAP = {
        "Ref": Ref,
        "Tag": Tag,
        "Branch": Branch,
        "PullRequest": PullRequest,
    }


class ForgejoEventConnector(threading.Thread):
    """Move events from Forgejo into the scheduler"""

    log = logging.getLogger("zuul.ForgejoEventConnector")
    tracer = trace.get_tracer("zuul")

    def __init__(self, connection):
        super().__init__()
        self.daemon = True
        self.connection = connection
        self.event_queue = connection.event_queue
        self._stopped = False
        self._process_event = threading.Event()

    def stop(self):
        self._stopped = True
        self._process_event.set()
        self.event_queue.election.cancel()

    def _onNewEvent(self):
        self._process_event.set()
        # Stop the data watch in case the connector was stopped
        return not self._stopped

    def run(self):
        # Wait for the scheduler to prime its config so that we have
        # the full tenant list before we start moving events.
        self.connection.sched.primed_event.wait()
        if self._stopped:
            return
        self.event_queue.registerEventWatch(self._onNewEvent)
        while not self._stopped:
            try:
                self.event_queue.election.run(self._run)
            except Exception:
                self.log.exception("Exception handling Forgejo event:")

    def _run(self):
        while not self._stopped:
            for event in self.event_queue:
                event_span = tracing.restoreSpanContext(
                    event.get("span_context"))
                attributes = {"rel": "ForgejoEvent"}
                link = trace.Link(event_span.get_span_context(),
                                  attributes=attributes)
                with self.tracer.start_as_current_span(
                        "ForgejoEventProcessing", links=[link]):
                    try:
                        self._handleEvent(event)
                    finally:
                        self.event_queue.ack(event)
                if self._stopped:
                    return
            self._process_event.wait(10)
            self._process_event.clear()

    @staticmethod
    def _timestamp(value):
        if not value:
            return int(time.time())
        return int(dateutil.parser.parse(value).timestamp())

    def _event_base(self, body):
        event = ForgejoTriggerEvent()
        event.connection_name = self.connection.connection_name
        event.project_name = body['repository']['full_name']
        return event

    def _event_pull_request(self, body):
        """Pull request opened, updated, closed, labelled or reviewed."""
        pr = body['pull_request']
        action = body.get('action')
        event = self._event_base(body)
        event.type = 'fj_pull_request'
        event.title = pr['title']
        event.change_number = pr['number']
        event.ref = "refs/pull/%s/head" % event.change_number
        event.branch = pr['base']['ref']
        event.patch_number = pr['head']['sha']
        event.updated_at = self._timestamp(pr.get('updated_at'))
        event.created_at = self._timestamp(pr.get('created_at'))
        event.change_url = self.connection.getPRUrl(
            event.project_name, event.change_number)
        if action == 'opened':
            event.action = 'opened'
        elif action == 'closed':
            event.action = 'merged' if pr.get('merged') else 'closed'
        elif action == 'reopened':
            event.action = 'reopened'
        elif action == 'synchronized':
            event.action = 'changed'
        elif action == 'edited':
            event.pull_request_description_changed = True
            event.action = 'changed'
        elif action in ('label_updated', 'label_cleared'):
            event.action = 'labeled'
            event.labels = [x['name'] for x in pr.get('labels') or []]
        elif action == 'reviewed':
            rtype = (body.get('review') or {}).get('type', '')
            if rtype.endswith('approved'):
                event.action = 'approved'
            elif rtype.endswith('rejected'):
                event.action = 'rejected'
            else:
                return None
        else:
            # Do not handle other pull request actions for now.
            return None
        return event

    def _event_comment(self, body):
        if 'comment' not in body or 'issue' not in body:
            # A comment on a review, not on the conversation.
            return self._event_pull_request(body)
        if not (body.get('is_pull') or body['issue'].get('pull_request')):
            return None
        if body.get('action') != 'created':
            return None
        event = self._event_base(body)
        event.comment = body['comment']['body']
        number = body['issue']['number']
        pr = self.connection.getPR(event.project_name, number)
        event.title = pr['title']
        event.change_number = number
        event.patch_number = pr['head']['sha']
        event.ref = "refs/pull/%s/head" % number
        event.branch = pr['base']['ref']
        event.change_url = self.connection.getPRUrl(
            event.project_name, number)
        event.action = 'comment'
        event.type = 'fj_pull_request'
        return event

    def _event_push(self, body):
        event = self._event_base(body)
        ref = body['ref']
        event.branch = ref.replace('refs/heads/', '')
        event.ref = ref
        event.newrev = body['after']
        event.oldrev = body['before']
        event.type = 'fj_push'
        event.commits = body.get('commits') or []
        event.total_commits_count = body.get(
            'total_commits', len(event.commits))
        if ref.startswith('refs/tags/'):
            event.tag = ref[len('refs/tags/'):]
            event.branch = None
        else:
            self.connection.clearConnectionCacheOnBranchEvent(event)
        return event

    def _eventHandler(self, event_type):
        if event_type in ('issue_comment', 'pull_request_comment'):
            # Forgejo reports a comment in a pull request conversation
            # as pull_request_comment; a comment on a review arrives
            # with the 'reviewed' action and no issue.
            return self._event_comment
        if event_type.startswith('pull_request'):
            return self._event_pull_request
        if event_type == 'push':
            return self._event_push
        return None

    def _handleEvent(self, connection_event):
        if self._stopped:
            return

        zuul_event_id = str(uuid.uuid4())
        log = get_annotated_logger(self.log, zuul_event_id)
        timestamp = time.time()
        json_body = connection_event["payload"]
        event_type = connection_event.get("event_type", "")
        log.debug("Received payload: %s", json_body)
        log.debug("Received event: %s", event_type)

        handler = self._eventHandler(event_type)
        if handler is None:
            log.info("Unhandled Forgejo event: %s", event_type)
            return

        log.info("Handling event: %s", event_type)
        try:
            event = handler(json_body)
        except Exception:
            log.exception('Exception when handling event: %s', event_type)
            event = None

        if event:
            event.zuul_event_id = zuul_event_id
            event.timestamp = timestamp
            event.project_hostname = self.connection.canonical_hostname
            if event.change_number:
                change_key = self.connection.source.getChangeKey(event)
                self.connection._getChange(change_key, refresh=True,
                                           event=event)

            # If this event references a branch and we're excluding
            # unprotected branches, we might need to check whether the
            # branch is now protected.
            if hasattr(event, "branch") and event.branch:
                self.connection.checkBranchCache(event.project_name, event)

            self.connection.logEvent(event)
            self.connection.sched.addTriggerEvent(
                self.connection.driver_name, event
            )


class ForgejoAPIClientException(Exception):
    pass


class ForgejoAPIClient():
    log = logging.getLogger("zuul.ForgejoAPIClient")

    def __init__(self, baseurl, api_token, keepalive, disable_pool):
        self._session = None
        self._orig_baseurl = baseurl
        self.baseurl = '%s/api/v1' % baseurl
        self.api_token = api_token
        self.keepalive = keepalive
        self.disable_pool = disable_pool
        self.headers = {'Authorization': 'token %s' % self.api_token}

        if not self.disable_pool:
            self._session = self._makeSession()

    def _makeSession(self):
        session = requests.Session()
        retry = urllib3.util.Retry(total=8,
                                   backoff_factor=0.1)
        adapter = ZuulHTTPAdapter(keepalive=self.keepalive,
                                  max_retries=retry)
        session.mount(self._orig_baseurl, adapter)
        return session

    @property
    def session(self):
        if self.disable_pool:
            return self._makeSession()
        return self._session

    def _manage_error(self, data, code, url, verb, zuul_event_id=None):
        if code < 400:
            return
        raise ForgejoAPIClientException(
            "[e: %s] Unable to %s on %s (code: %s) due to: %s" % (
                zuul_event_id, verb, url, code, data
            ))

    def _decode(self, ret):
        try:
            return ret.json()
        except ValueError:
            return ret.text

    def get(self, url, zuul_event_id=None):
        log = get_annotated_logger(self.log, zuul_event_id)
        log.debug("Getting resource %s ..." % url)
        ret = self.session.get(url, headers=self.headers,
                               timeout=TIMEOUT)
        log.debug("GET returned (code: %s): %s" % (
            ret.status_code, ret.text))
        return self._decode(ret), ret.status_code, ret.url, 'GET'

    def post(self, url, params=None, zuul_event_id=None):
        log = get_annotated_logger(self.log, zuul_event_id)
        log.info("Posting on resource %s, params (%s) ..." % (url, params))
        ret = self.session.post(url, json=params, headers=self.headers,
                                timeout=TIMEOUT)
        log.debug("POST returned (code: %s): %s" % (
            ret.status_code, ret.text))
        return self._decode(ret), ret.status_code, ret.url, 'POST'

    def _path(self, project_name):
        return "/repos/%s" % project_name

    def search_pull_requests(self, query, zuul_event_id=None):
        results = []
        page = 1
        while True:
            path = ("/repos/issues/search?type=pulls&state=open"
                    "&q=%s&page=%s&limit=%s" % (
                        requests.utils.quote(query, ''), page, PAGE_SIZE))
            resp = self.get(self.baseurl + path, zuul_event_id=zuul_event_id)
            self._manage_error(*resp, zuul_event_id=zuul_event_id)
            results.extend(resp[0])
            if len(resp[0]) < PAGE_SIZE:
                return results
            page += 1

    def get_project(self, project_name, zuul_event_id=None):
        path = self._path(project_name)
        resp = self.get(self.baseurl + path, zuul_event_id=zuul_event_id)
        self._manage_error(*resp, zuul_event_id=zuul_event_id)
        return resp[0]

    def get_pr(self, project_name, number, zuul_event_id=None):
        path = "%s/pulls/%s" % (self._path(project_name), number)
        resp = self.get(self.baseurl + path, zuul_event_id=zuul_event_id)
        self._manage_error(*resp, zuul_event_id=zuul_event_id)
        return resp[0]

    def get_pr_reviews(self, project_name, number, zuul_event_id=None):
        reviews = []
        page = 1
        while True:
            path = "%s/pulls/%s/reviews?page=%s&limit=%s" % (
                self._path(project_name), number, page, PAGE_SIZE)
            resp = self.get(self.baseurl + path, zuul_event_id=zuul_event_id)
            self._manage_error(*resp, zuul_event_id=zuul_event_id)
            reviews.extend(resp[0])
            if len(resp[0]) < PAGE_SIZE:
                return reviews
            page += 1

    def get_project_branches(self, project_name, exclude_unprotected,
                             zuul_event_id=None):
        branches = []
        page = 1
        while True:
            path = "%s/branches?page=%s&limit=%s" % (
                self._path(project_name), page, PAGE_SIZE)
            resp = self.get(self.baseurl + path, zuul_event_id=zuul_event_id)
            self._manage_error(*resp, zuul_event_id=zuul_event_id)
            branches.extend(resp[0])
            if len(resp[0]) < PAGE_SIZE:
                break
            page += 1
        if exclude_unprotected:
            return [b['name'] for b in branches if b.get('protected')]
        return [b['name'] for b in branches]

    def get_project_branch(self, project_name, branch_name,
                           zuul_event_id=None):
        path = "%s/branches/%s" % (
            self._path(project_name), requests.utils.quote(branch_name, ''))
        resp = self.get(self.baseurl + path, zuul_event_id=zuul_event_id)
        try:
            self._manage_error(*resp, zuul_event_id=zuul_event_id)
        except ForgejoAPIClientException:
            if resp[1] != 404:
                raise
            return {}
        return resp[0]

    def comment_pr(self, project_name, number, msg, zuul_event_id=None):
        path = "%s/issues/%s/comments" % (self._path(project_name), number)
        resp = self.post(self.baseurl + path, params={'body': msg},
                         zuul_event_id=zuul_event_id)
        self._manage_error(*resp, zuul_event_id=zuul_event_id)
        return resp[0]

    def set_commit_status(self, project_name, sha, state, context,
                          description, url, zuul_event_id=None):
        path = "%s/statuses/%s" % (self._path(project_name), sha)
        params = {'state': state, 'context': context,
                  'description': description or ''}
        if url:
            params['target_url'] = url
        resp = self.post(self.baseurl + path, params=params,
                         zuul_event_id=zuul_event_id)
        self._manage_error(*resp, zuul_event_id=zuul_event_id)
        return resp[0]

    def merge_pr(self, project_name, number, method, sha,
                 zuul_event_id=None):
        """Merge only the commit that was tested.

        Forgejo refuses (409) if the head moved. It answers 405 "try again
        later" while it is still computing mergeability, so retry that.
        """
        log = get_annotated_logger(self.log, zuul_event_id)
        if not sha:
            raise MergeFailure('Refusing to merge without the tested SHA')
        path = "%s/pulls/%s/merge" % (self._path(project_name), number)
        params = {'Do': method, 'head_commit_id': sha}
        for _ in range(MERGE_RETRIES):
            resp = self.post(self.baseurl + path, params=params,
                             zuul_event_id=zuul_event_id)
            if resp[1] == 405 and 'try again later' in str(resp[0]):
                log.debug("Mergeability of %s#%s not ready, retrying",
                          project_name, number)
                time.sleep(MERGE_RETRY_DELAY)
                continue
            break
        try:
            self._manage_error(*resp, zuul_event_id=zuul_event_id)
        except ForgejoAPIClientException as e:
            raise MergeFailure('Pull request merge failed: %s' % e)
        return resp[0]


class ForgejoConnection(ZKChangeCacheMixin, ZKBranchCacheMixin,
                        BaseConnection):
    driver_name = 'forgejo'
    log = logging.getLogger("zuul.ForgejoConnection")
    payload_path = 'payload'

    def __init__(self, driver, connection_name, connection_config):
        super().__init__(driver, connection_name, connection_config)
        self.projects = {}
        self.server = self.connection_config.get('server', 'codeberg.org')
        self.baseurl = self.connection_config.get(
            'baseurl', 'https://%s' % self.server).rstrip('/')
        self.cloneurl = self.connection_config.get(
            'cloneurl', self.baseurl).rstrip('/')
        self.canonical_hostname = self.connection_config.get(
            'canonical_hostname', self.server)
        self.webhook_secret = self.connection_config.get(
            'webhook_secret', '')
        self.api_user = self.connection_config.get('api_user', '')
        self.api_token = self.connection_config.get('api_token', '')
        self.keepalive = self.connection_config.get('keepalive', 60)
        self.disable_pool = any_to_bool(self.connection_config.get(
            'disable_connection_pool', False))

        self.fj_client = ForgejoAPIClient(self.baseurl, self.api_token,
                                          self.keepalive, self.disable_pool)
        self.sched = None
        self.source = driver.getSource(self)

    def _start_event_connector(self):
        self.forgejo_event_connector = ForgejoEventConnector(self)
        self.forgejo_event_connector.start()

    def _stop_event_connector(self):
        if self.forgejo_event_connector:
            self.forgejo_event_connector.stop()
            self.forgejo_event_connector.join()

    def onLoad(self, zk_client, component_registry):
        self.log.info('Starting Forgejo connection: %s', self.connection_name)

        # Set the project branch cache to read only if no scheduler is
        # provided to prevent fetching the branches from the connection.
        self.read_only = not self.sched

        self.log.debug('Creating Zookeeper branch cache')
        self._branch_cache = BranchCache(zk_client, self, component_registry)

        self.log.info('Creating Zookeeper event queue')
        if self.sched:
            component_info = self.sched.component_info
        else:
            component_info = None
        self.event_queue = ConnectionEventQueue(
            zk_client, self.connection_name, component_info)

        # If the connection was not loaded by a scheduler, but by e.g.
        # zuul-web, we want to stop here.
        if not self.sched:
            return

        self.log.debug('Creating Zookeeper change cache')
        self._change_cache = ForgejoChangeCache(zk_client, self)

        self.log.info('Starting event connector')
        self._start_event_connector()

    def onStop(self):
        if hasattr(self, 'forgejo_event_connector'):
            self._stop_event_connector()
        if self._change_cache:
            self._change_cache.stop()

    def getWebController(self, zuul_web):
        return ForgejoWebController(zuul_web, self)

    def getEventQueue(self):
        return getattr(self, "event_queue", None)

    def getProject(self, name):
        return self.projects.get(name)

    def addProject(self, project):
        self.projects[project.name] = project

    def _getProjectBranchesRequiredFlags(
            self, exclude_unprotected, exclude_locked):
        required_flags = BranchFlag.CLEAR
        if exclude_unprotected:
            required_flags |= BranchFlag.PROTECTED
        if not required_flags:
            required_flags = BranchFlag.PRESENT
        return required_flags

    def _filterProjectBranches(
            self, branch_infos, exclude_unprotected, exclude_locked):
        if exclude_unprotected:
            branch_infos = [b for b in branch_infos if b.protected is True]
        return branch_infos

    def _fetchProjectBranches(self, project, required_flags):
        valid_flags = BranchFlag.CLEAR
        branch_infos = {}
        if BranchFlag.PROTECTED in required_flags:
            valid_flags |= BranchFlag.PROTECTED
            for branch_name in self.fj_client.get_project_branches(
                    project.name, True):
                bi = branch_infos.setdefault(
                    branch_name, BranchInfo(branch_name))
                bi.protected = True
        if BranchFlag.PRESENT in required_flags:
            valid_flags |= BranchFlag.PRESENT
            for branch_name in self.fj_client.get_project_branches(
                    project.name, False):
                bi = branch_infos.setdefault(
                    branch_name, BranchInfo(branch_name))
                bi.present = True
        return valid_flags, list(branch_infos.values())

    def _fetchProjectDefaultBranch(self, project):
        # Without this Zuul assumes 'master' and silently loads no
        # configuration from repositories whose default branch is 'main'.
        repo = self.fj_client.get_project(project.name)
        return repo.get('default_branch') or 'main'

    def getProjectBranchSha(self, project_name, branch_name,
                            zuul_event_id=None):
        branch = self.fj_client.get_project_branch(
            project_name, branch_name, zuul_event_id)
        return branch['commit']['id']

    def isBranchProtected(self, project_name, branch_name,
                          zuul_event_id=None):
        branch = self.fj_client.get_project_branch(
            project_name, branch_name, zuul_event_id)
        return branch.get('protected')

    def getGitwebUrl(self, project, sha=None):
        name = getattr(project, 'name', project)
        url = '%s/%s' % (self.baseurl, name)
        if sha is not None:
            url += '/src/commit/%s' % sha
        return url

    def getPRUrl(self, project, number):
        return '%s/%s/pulls/%s' % (self.baseurl, project, number)

    def getGitUrl(self, project):
        cloneurl = '%s/%s.git' % (self.cloneurl, project.name)
        if (cloneurl.startswith('http') and self.api_user != '' and
            not re.match("https?://.+:.+@.+", cloneurl)):
            cloneurl = '%s://%s:%s@%s/%s.git' % (
                self.cloneurl.split('://')[0],
                self.api_user,
                self.api_token,
                self.cloneurl.split('://')[1],
                project.name)
        return cloneurl

    def getChange(self, change_key, refresh=False, event=None):
        if change_key.connection_name != self.connection_name:
            return None
        if change_key.change_type == 'PullRequest':
            self.log.info("Getting change for %s#%s" % (
                change_key.project_name, change_key.stable_id))
            change = self._getChange(change_key,
                                     refresh=refresh, event=event)
        else:
            self.log.info("Getting change for %s ref:%s" % (
                change_key.project_name, change_key.stable_id))
            change = self._getNonPRRef(change_key, event=event)
        return change

    def _getChange(self, change_key, refresh=False, event=None):
        log = get_annotated_logger(self.log, event)
        number = int(change_key.stable_id)
        change = self._change_cache.get(change_key)
        if change and not refresh:
            log.debug("Getting change from cache %s" % str(change_key))
            return change
        project = self.source.getProject(change_key.project_name)
        if not change:
            change = PullRequest(project.name)
            change.project = project
            change.number = number
            # patchset is the tip commit SHA of the pull request
            change.patchset = change_key.revision
            change.url = self.getPRUrl(project.name, number)
            change.uris = [change.url.split('://', 1)[-1]]  # remove scheme

        log.debug("Getting change pr#%s from project %s" % (
            number, project.name))
        log.info("Updating change from Forgejo %s" % change)
        pr = self.getPR(change.project.name, change.number, event=event)

        def _update_change(c):
            self._updateChange(c, event, pr)

        change = self._change_cache.updateChangeWithRetry(change_key, change,
                                                          _update_change)
        return change

    def _getNonPRRef(self, change_key, refresh=False, event=None):
        change = self._change_cache.get(change_key)
        if change:
            if refresh:
                self._change_cache.updateChangeWithRetry(
                    change_key, change, lambda c: None)
            return change
        project = self.source.getProject(change_key.project_name)
        if change_key.change_type == 'Tag':
            change = Tag(project)
            tag = change_key.stable_id
            change.tag = tag
            change.ref = f'refs/tags/{tag}'
        elif change_key.change_type == 'Branch':
            branch = change_key.stable_id
            change = Branch(project)
            change.branch = branch
            change.ref = f'refs/heads/{branch}'
        else:
            change = Ref(project)
            change.ref = change_key.stable_id
        change.oldrev = change_key.oldrev
        change.newrev = change_key.newrev
        change.url = self.getGitwebUrl(project, sha=change.newrev)
        change.files = self.getPushedFileNames(event)
        try:
            self._change_cache.set(change_key, change)
        except ConcurrentUpdateError:
            change = self._change_cache.get(change_key)
        return change

    def _updateChange(self, change, event, pr):
        log = get_annotated_logger(self.log, event)
        change.pr = pr
        change.ref = "refs/pull/%s/head" % change.number
        change.branch = pr['base']['ref']
        change.commit_id = pr['head']['sha']
        change.is_current_patchset = (pr['head']['sha'] == change.patchset)
        change.base_sha = pr.get('merge_base')
        change.owner = (pr.get('user') or {}).get('login')
        # The list of files is not part of the pull request data, so we
        # always ask the Zuul merger to fetch it. But don't overwrite the
        # returned value if it has completed.
        if not change.files:
            change.files = None
        change.title = pr['title']
        change.open = pr['state'] == 'open'
        change.is_merged = bool(pr.get('merged'))
        change.merge_commit_sha = pr.get('merge_commit_sha')
        change.mergeable = pr.get('mergeable')
        change.approved = pr['approved']
        change.message = pr.get('body', "") or ""
        change.labels = [x['name'] for x in pr.get('labels') or []]
        change.updated_at = int(dateutil.parser.parse(
            pr['updated_at']).timestamp())
        log.info("Updated change from Forgejo %s" % change)
        return change

    def getPushedFileNames(self, event):
        if event is None:
            return None
        if not hasattr(event, 'total_commits_count'):
            return None
        if event.total_commits_count > len(event.commits):
            # Forgejo does not list every commit; let the merger look up
            # the files.
            return None
        files = set()
        for c in event.commits:
            for key in ('added', 'modified', 'removed'):
                files.update(c.get(key) or [])
        return list(files)

    def canMerge(self, change, allow_needs, event=None):
        log = get_annotated_logger(self.log, event)
        can_merge = True
        if not change.mergeable:
            can_merge = FalseWithReason('Forgejo mergeability')

        log.info('Check PR %s#%s mergeability can_merge: %s'
                 ' (mergeable: %s)',
                 change.project.name, change.number, can_merge,
                 change.mergeable)
        return can_merge

    def getPR(self, project_name, number, event=None):
        log = get_annotated_logger(self.log, event)
        pr = self.fj_client.get_pr(project_name, number, zuul_event_id=event)
        log.info('Got PR %s#%s', project_name, number)
        reviews = self.fj_client.get_pr_reviews(
            project_name, number, zuul_event_id=event)
        pr['approved'] = self._isApproved(pr, reviews)
        return pr

    @staticmethod
    def _isApproved(pr, reviews):
        """Approved when the latest decisive review of every reviewer is an
        approval of the current commit, and none is a rejection."""
        head = pr['head']['sha']
        latest = {}
        for review in sorted(reviews, key=lambda r: r['id']):
            if review.get('dismissed') or review.get('stale'):
                continue
            if review['state'] not in ('APPROVED', 'REQUEST_CHANGES'):
                continue
            latest[(review.get('user') or {}).get('login')] = review
        if not latest:
            return False
        for review in latest.values():
            if review['state'] != 'APPROVED':
                return False
            if review.get('commit_id') and review['commit_id'] != head:
                return False
        return True

    def commentPR(self, project_name, number, message, event=None):
        log = get_annotated_logger(self.log, event)
        self.fj_client.comment_pr(
            project_name, number, message, zuul_event_id=event)
        log.info("Commented on PR %s#%s", project_name, number)

    def setCommitStatus(self, project_name, sha, state, context,
                        description, url, event=None):
        log = get_annotated_logger(self.log, event)
        self.fj_client.set_commit_status(
            project_name, sha, state, context, description, url,
            zuul_event_id=event)
        log.info("Set status %s (%s) on %s@%s", state, context,
                 project_name, sha)

    def getChangesDependingOn(self, change, projects, tenant):
        """Reverse lookup of open pull requests that name this change in a
        Depends-On line of their description."""
        changes = []
        if not change.uris:
            return changes
        seen = set()
        for uri in change.uris:
            pattern = re.compile(
                r'^\s*Depends-On:\s*\S*%s\s*$' % re.escape(uri),
                re.MULTILINE | re.IGNORECASE)
            for issue in self.fj_client.search_pull_requests(uri):
                project_name = issue['repository']['full_name']
                number = issue['number']
                if (project_name, number) in seen:
                    continue
                if not pattern.search(issue.get('body') or ''):
                    continue
                s_project = self.source.getProject(project_name)
                trusted, t_project = tenant.getProject(
                    s_project.canonical_name)
                if not t_project:
                    # Zuul does not know about this project.
                    continue
                seen.add((project_name, number))
                pr = self.getPR(project_name, number)
                key = ChangeKey(self.connection_name, project_name,
                                'PullRequest', str(number), pr['head']['sha'])
                changes.append(self._getChange(key))
        return changes

    def mergePR(self, project_name, number, method='merge', sha=None,
                event=None):
        log = get_annotated_logger(self.log, event)
        self.fj_client.merge_pr(
            project_name, number, method, sha, zuul_event_id=event)
        log.info("Merged PR %s#%s", project_name, number)


class ForgejoWebController(BaseWebController):

    log = logging.getLogger("zuul.ForgejoWebController")
    tracer = trace.get_tracer("zuul")

    SIGNATURE_HEADERS = ('x-forgejo-signature', 'x-gitea-signature')
    EVENT_HEADERS = ('x-forgejo-event-type', 'x-gitea-event-type',
                     'x-forgejo-event', 'x-gitea-event')

    def __init__(self, zuul_web, connection):
        self.connection = connection
        self.zuul_web = zuul_web
        self.event_queue = ConnectionEventQueue(
            self.zuul_web.zk_client,
            self.connection.connection_name,
            None
        )

    def _validate_signature(self, headers, body):
        secret = self.connection.webhook_secret
        if not secret:
            return
        signature = None
        for name in self.SIGNATURE_HEADERS:
            if name in headers:
                signature = headers[name]
                break
        if signature is None:
            raise cherrypy.HTTPError(401, 'Signature header missing.')
        expected = hmac.new(secret.encode('utf-8'), body,
                            hashlib.sha256).hexdigest()
        if not hmac.compare_digest(str(signature), expected):
            raise cherrypy.HTTPError(401, 'Signature does not match.')

    @cherrypy.expose
    @cherrypy.tools.json_out(content_type='application/json; charset=utf-8')
    @tracer.start_as_current_span("ForgejoEvent")
    def payload(self):
        headers = dict()
        for key, value in cherrypy.request.headers.items():
            headers[key.lower()] = value
        body = cherrypy.request.body.read()
        self._validate_signature(headers, body)
        event_type = None
        for name in self.EVENT_HEADERS:
            if name in headers:
                event_type = headers[name]
                break
        if event_type is None:
            raise cherrypy.HTTPError(400, 'Event type header missing.')
        json_payload = json.loads(body.decode('utf-8'))

        data = {
            'payload': json_payload,
            'event_type': event_type,
            'span_context': tracing.getSpanContext(trace.get_current_span()),
        }
        self.event_queue.put(data)
        return data


def getSchema():
    return v.Any(str, v.Schema(dict))
