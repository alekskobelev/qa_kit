FROM nginx:1.29-alpine

COPY frontends/portal/nginx.conf /etc/nginx/conf.d/default.conf
COPY frontends/portal/public /usr/share/nginx/html
COPY docs /usr/share/nginx/html/docs
COPY services/grpc-service/proto /usr/share/nginx/html/proto/grpc
COPY services/jmeter/plans /usr/share/nginx/html/jmeter/plans
COPY frontends/README.md /usr/share/nginx/html/frontends/README.md

HEALTHCHECK --interval=10s --timeout=5s --retries=5 \
    CMD wget -qO- http://127.0.0.1:80/ >/dev/null 2>&1 || exit 1
