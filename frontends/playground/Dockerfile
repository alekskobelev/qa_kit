FROM nginx:1.29-alpine

WORKDIR /usr/share/nginx/html

COPY index.html favicon.svg ./

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
