FROM node:22-bookworm-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG VITE_ADMIN_CONTACT_EMAIL=
ENV VITE_ADMIN_CONTACT_EMAIL=$VITE_ADMIN_CONTACT_EMAIL
ENV VITE_API_BASE_URL=/api
RUN npm run build

FROM nginx:alpine AS production
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80

