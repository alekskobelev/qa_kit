FROM wiremock/wiremock:3.13.0

COPY mappings /home/wiremock/mappings

EXPOSE 8080

CMD ["--global-response-templating", "--enable-stub-cors"]
