FROM node:20-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --foreground-scripts

COPY . .

ARG VITE_API_URL=/api
ENV VITE_API_URL=$VITE_API_URL
ARG VITE_AUTH_URL=/auth
ENV VITE_AUTH_URL=$VITE_AUTH_URL
ARG VITE_NANGO_PUBLIC_URL=http://localhost:3003
ENV VITE_NANGO_PUBLIC_URL=$VITE_NANGO_PUBLIC_URL
ARG VITE_NANGO_CONNECT_URL=http://localhost:3009
ENV VITE_NANGO_CONNECT_URL=$VITE_NANGO_CONNECT_URL

RUN npm run build

FROM nginx:alpine

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

EXPOSE 80

ENTRYPOINT ["/docker-entrypoint.sh"]
