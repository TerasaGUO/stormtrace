# StormTrace on SCO Community Edition 2026.1-1.7.3
FROM containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3

USER root
# Embedded Python engine -> on IRIS's default sys.path
COPY src/py/stormtrace /usr/irissys/mgr/python/stormtrace
# ObjectScript sources + the single-page UI
COPY src/cls /opt/stormtrace/cls
COPY src/ui /opt/stormtrace/ui
# Same classes laid out as an IPM module root (module.xml + src/cls)
COPY module.xml /opt/stormtrace-module/module.xml
COPY src/cls /opt/stormtrace-module/src/cls
# IPM (zpm) source, MIT-licensed, downloaded at build time so bootstrap can
# install the package manager into the SC namespace
RUN mkdir -p /opt/ipm-src \
 && curl -fsSL https://github.com/intersystems/ipm/archive/refs/tags/v0.10.11.tar.gz -o /tmp/ipm.tgz \
 && tar xzf /tmp/ipm.tgz -C /tmp \
 && mv /tmp/ipm-0.10.11/src /opt/ipm-src/src \
 && rm -rf /tmp/ipm.tgz /tmp/ipm-0.10.11
# CPF merge fragment: publishes %IPM into the SC namespace so zpm can install there
COPY merge.cpf /merge.cpf
# Bootstrap scripts: classes -> data -> REST app -> IPM module
COPY init /docker-entrypoint-initdb.d
RUN chmod -R a+rX /opt/stormtrace /opt/stormtrace-module /opt/ipm-src /merge.cpf /usr/irissys/mgr/python/stormtrace \
 && chmod a+rx /docker-entrypoint-initdb.d/*.script

USER irisowner
