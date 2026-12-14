# Carotte web app (Next.js standalone build).
# Debian 13 base: Next 16's native compiler needs a newer glibc than Debian 12 (2.36) provides.
FROM node:22-trixie-slim AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Next resolves rewrites at build time: the API address inside the compose network.
ARG CAROTTE_API=http://api:8000
ENV CAROTTE_API=$CAROTTE_API NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:22-trixie-slim
WORKDIR /web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
COPY --from=build /web/.next/standalone ./
COPY --from=build /web/.next/static ./.next/static
COPY --from=build /web/public ./public
EXPOSE 3000
CMD ["node", "server.js"]
