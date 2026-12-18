# syntax=docker/dockerfile:1
#
# Both frontends are Next.js static exports (`output: "export"`), so this image
# builds them once into plain HTML/JS/CSS and hands the result to Caddy. No Node
# process runs in the finished container — the same arrangement as the VM in
# deploy/README.md.

FROM node:22-slim AS build

# The timeouts are set high and the retries generous on purpose. The default
# fetch timeout gives up on a package that is still downloading, which on a thin
# connection is the common case rather than the exceptional one.
ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH \
    NEXT_TELEMETRY_DISABLED=1 \
    npm_config_store_dir=/pnpm/store \
    npm_config_fetch_timeout=900000 \
    npm_config_fetch_retries=6 \
    npm_config_fetch_retry_mintimeout=10000 \
    npm_config_fetch_retry_maxtimeout=120000

RUN corepack enable

WORKDIR /app

# The manifests first, alone. Docker caches this layer, so `pnpm install` only
# re-runs when a dependency actually changes — not on every source edit.
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY shared/package.json shared/
COPY picker/package.json picker/
COPY manager/package.json manager/

# The download cache survives between builds, so a run interrupted by a dropped
# connection resumes instead of starting over. On a slow link that is the
# difference between a retry costing seconds and costing another ten minutes.
#
# Four concurrent downloads rather than the default sixteen: on a thin
# connection the default splits the bandwidth so finely that individual requests
# time out while the transfer as a whole is still moving.
RUN --mount=type=cache,id=pnpm-store,target=/pnpm/store \
    pnpm install --frozen-lockfile --network-concurrency 4

COPY . .

# Empty on purpose. Caddy serves the apps and the API from one address, so every
# request is relative and there is no cross-origin problem to configure. The
# `.env.development` files point at localhost:8000 for `pnpm dev`; `next build`
# does not read those.
ENV NEXT_PUBLIC_API_URL=""

RUN pnpm --filter picker build && pnpm --filter manager build

# --------------------------------------------------------------------------
FROM caddy:2-alpine

# The picker sits at the root, the manager under /manager/ — matching
# `basePath: "/manager"` in manager/next.config.ts.
COPY --from=build /app/picker/out /srv/picker
COPY --from=build /app/manager/out /srv/manager
