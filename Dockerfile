# StormTrace on SCO Community Edition 2026.1-1.7.3
FROM containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3

USER root
# Embedded Python engine -> on IRIS's default sys.path
COPY src/py/stormtrace /usr/irissys/mgr/python/stormtrace
# ObjectScript sources + the single-page UI
COPY src/cls /opt/stormtrace/cls
COPY src/ui /opt/stormtrace/ui
# Bootstrap scripts: load classes -> load data -> register the REST app
COPY init /docker-entrypoint-initdb.d
RUN chmod -R a+rX /opt/stormtrace /usr/irissys/mgr/python/stormtrace \
 && chmod a+rx /docker-entrypoint-initdb.d/*.script

USER irisowner
