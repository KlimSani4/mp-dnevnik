# ---- Stage 1: Сборка ----
FROM node:20-alpine AS builder

# Установка pnpm
RUN corepack enable && corepack prepare pnpm@9 --activate

WORKDIR /app

# Копируем файлы зависимостей отдельно для кэширования слоёв
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY packages/shared/package.json ./packages/shared/
COPY packages/desktop/package.json ./packages/desktop/
COPY packages/miniapp/package.json ./packages/miniapp/

# Устанавливаем все зависимости (включая devDependencies для сборки)
RUN pnpm install --frozen-lockfile

# Копируем исходники
COPY packages/shared/ ./packages/shared/
COPY packages/desktop/ ./packages/desktop/

# Build-time env для Vite (могут быть переданы через --build-arg)
ARG VITE_API_URL=https://nexora.digitaldrugs.tech/api/v1
ARG VITE_TELEGRAM_BOT_USERNAME=nexora_mospolytech_bot
ENV VITE_API_URL=$VITE_API_URL
ENV VITE_TELEGRAM_BOT_USERNAME=$VITE_TELEGRAM_BOT_USERNAME

# Ссылки на инструменты во вкладке Модерация → Инструменты (#152).
# Пустые — карточка показывается как «Скоро». Задаются в deploy.yml → build-args.
ARG VITE_GRAFANA_URL=
ARG VITE_PROMETHEUS_URL=
ARG VITE_LOGS_URL=
ARG VITE_ALERTS_URL=
ARG VITE_SENTRY_URL=
ARG VITE_UPTIME_URL=
ARG VITE_ARGOCD_URL=
ENV VITE_GRAFANA_URL=$VITE_GRAFANA_URL \
    VITE_PROMETHEUS_URL=$VITE_PROMETHEUS_URL \
    VITE_LOGS_URL=$VITE_LOGS_URL \
    VITE_ALERTS_URL=$VITE_ALERTS_URL \
    VITE_SENTRY_URL=$VITE_SENTRY_URL \
    VITE_UPTIME_URL=$VITE_UPTIME_URL \
    VITE_ARGOCD_URL=$VITE_ARGOCD_URL

# Вход через VK ID (#128). Пустой VITE_VK_CLIENT_ID — кнопка VK скрыта.
ARG VITE_VK_CLIENT_ID=
ARG VITE_VK_REDIRECT_URI=
ENV VITE_VK_CLIENT_ID=$VITE_VK_CLIENT_ID \
    VITE_VK_REDIRECT_URI=$VITE_VK_REDIRECT_URI

# Собираем desktop-пакет
RUN pnpm --filter @nexora/desktop build

# ---- Stage 2: Nginx для раздачи статики ----
FROM nginx:alpine AS runtime

# Удаляем дефолтный конфиг nginx
RUN rm /etc/nginx/conf.d/default.conf

# Копируем собственный конфиг
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Копируем собранные файлы из стадии сборки
COPY --from=builder /app/packages/desktop/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
