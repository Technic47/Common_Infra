FROM grafana/grafana:13.2.3
COPY provisioning/ /etc/grafana/provisioning/
# not under /var/lib/grafana: that is the data volume, which keeps the files of the FIRST image forever
COPY dashboards/ /etc/grafana/dashboards/
