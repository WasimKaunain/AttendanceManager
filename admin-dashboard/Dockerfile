# ==============================================================================
# Stage 1: Development — Vite dev server with HMR
# ==============================================================================
FROM node:20-alpine AS dev

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

EXPOSE 5173

CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173"]


# ==============================================================================
# Stage 2: Build Vite React application
# ==============================================================================
FROM dev AS builder

COPY . .

ARG VITE_API_BASE_URL=/api
ARG VITE_GOOGLE_MAPS_API_KEY=""

ENV VITE_API_BASE_URL=$VITE_API_BASE_URL \
    VITE_GOOGLE_MAPS_API_KEY=$VITE_GOOGLE_MAPS_API_KEY

RUN npm run build


# ==============================================================================
# Stage 3: Serve production assets & proxy /api/ via Nginx
# ==============================================================================
FROM nginx:1.27-alpine AS runtime

COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY 15-trusted-edge-proxies.sh /docker-entrypoint.d/15-trusted-edge-proxies.sh
RUN touch /etc/nginx/conf.d/trusted-edge-proxies.inc && chmod +x /docker-entrypoint.d/15-trusted-edge-proxies.sh

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1

CMD ["nginx", "-g", "daemon off;"]
