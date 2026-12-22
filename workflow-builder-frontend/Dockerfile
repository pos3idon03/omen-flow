FROM node:20-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --foreground-scripts

COPY . .

ARG VITE_API_URL=/api
ENV VITE_API_URL=$VITE_API_URL
ARG VITE_AUTH_URL=/auth
ENV VITE_AUTH_URL=$VITE_AUTH_URL

RUN npm run build

# Runs as the user nginx (101), or as any user of group 0, as OpenShift starts it, on port 8080.
FROM nginxinc/nginx-unprivileged:alpine

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --chmod=755 docker-entrypoint.sh /docker-entrypoint.sh
# docker-entrypoint.sh writes runtime-config.js at every start.
USER root
RUN chown -R 101:0 /usr/share/nginx/html && chmod -R g=u /usr/share/nginx/html
USER 101

EXPOSE 8080

ENTRYPOINT ["/docker-entrypoint.sh"]
