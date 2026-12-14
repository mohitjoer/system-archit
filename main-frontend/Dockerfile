FROM oven/bun:1 AS builder

WORKDIR /app

COPY package.json bun.lock ./
COPY src ./src
COPY public ./public
COPY next.config.ts tailwind.config.ts postcss.config.mjs tsconfig.json components.json eslint.config.mjs ./

RUN bun install --frozen-lockfile && bun run build

FROM oven/bun:1-slim AS runner

WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1

COPY package.json bun.lock ./
RUN bun install --production --frozen-lockfile

COPY --from=builder /app/.next ./.next
COPY --from=builder /app/public ./public
COPY --from=builder /app/next.config.ts ./next.config.ts

EXPOSE 3000

CMD ["bun", "run", "start"]
