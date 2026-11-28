# Interface web (T19) : construite avec Node, servie par nginx non-root (T20).
#   docker build -t attendance-web .                       # vrais services via /api
#   docker build --build-arg VITE_API_MODE=mock -t attendance-web .   # démo sans backend
FROM node:20-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
ARG VITE_API_MODE=api
ARG VITE_API_BASE=/api
ENV VITE_API_MODE=$VITE_API_MODE VITE_API_BASE=$VITE_API_BASE
RUN npm run build

# nginx-unprivileged tourne avec l'utilisateur nginx (uid 101) et écoute sur 8080
FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --retries=3 CMD wget -qO- http://127.0.0.1:8080/health/live || exit 1
