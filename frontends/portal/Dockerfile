FROM nginx:1.29-alpine

COPY frontends/portal/public /usr/share/nginx/html
COPY docs /usr/share/nginx/html/docs
COPY services/grpc-service/proto /usr/share/nginx/html/proto/grpc
COPY services/jmeter/plans /usr/share/nginx/html/jmeter/plans
COPY frontends/README.md /usr/share/nginx/html/frontends/README.md
