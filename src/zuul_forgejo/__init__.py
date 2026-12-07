# Copyright 2018 Red Hat, Inc.
#
# Derived from zuul/driver/gitlab/__init__.py (Zuul 14.3.0) and modified for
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
from zuul.driver import Driver, ConnectionInterface, TriggerInterface
from zuul.driver import SourceInterface, ReporterInterface
from zuul_forgejo import forgejoconnection
from zuul_forgejo import forgejomodel
from zuul_forgejo import forgejosource
from zuul_forgejo import forgejoreporter
from zuul_forgejo import forgejotrigger


class ForgejoDriver(Driver, ConnectionInterface, TriggerInterface,
                    SourceInterface, ReporterInterface):
    name = 'forgejo'

    def getConnection(self, name, config):
        return forgejoconnection.ForgejoConnection(self, name, config)

    def getTrigger(self, connection, config=None):
        return forgejotrigger.ForgejoTrigger(self, connection, config)

    def getTriggerEventClass(self):
        return forgejomodel.ForgejoTriggerEvent

    def getSource(self, connection):
        return forgejosource.ForgejoSource(self, connection)

    def getReporter(self, connection, pipeline, config=None,
                    parse_context=None):
        return forgejoreporter.ForgejoReporter(
            self, connection, pipeline, config)

    def getTriggerSchema(self):
        return forgejotrigger.getSchema()

    def getReporterSchema(self):
        return forgejoreporter.getSchema()

    def getRequireSchema(self):
        return forgejosource.getRequireSchema()

    def getRejectSchema(self):
        return forgejosource.getRejectSchema()
