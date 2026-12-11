# Multi-stage build for React frontend
FROM node:22-alpine AS build

WORKDIR /app

COPY frontend/package.json frontend/package-lock.json ./
# Install exactly what the lockfile pins; fail rather than silently resolving new versions.
RUN npm ci --no-audit --no-fund

COPY frontend ./
RUN npm run build

# Production server using lightweight nginx
FROM nginx:alpine

COPY --from=build /app/dist /usr/share/nginx/html
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
