# Nexora Frontend

React + TypeScript frontend for Nexora.

## Stack
- React 18, TypeScript, Vite, Tailwind CSS
- Zustand, TanStack Query, @dnd-kit
- pnpm monorepo: @nexora/shared, @nexora/desktop, @nexora/miniapp

## Local Setup

```bash
# Prerequisites: Node.js 20+, pnpm 9

pnpm install
pnpm --filter @nexora/desktop dev     # Desktop at localhost:5173
pnpm --filter @nexora/miniapp dev     # Mini App at localhost:5174

# Type check
pnpm --filter @nexora/desktop typecheck

# Build
pnpm --filter @nexora/desktop build
```

## Docker

```bash
docker build --build-arg VITE_API_URL=/api/v1 --build-arg VITE_TELEGRAM_BOT_USERNAME=nexora_mpu_bot -t nexora-frontend .
```

## Вход через VK ID

Кнопка «Войти через VK ID» появляется, только если при сборке задан `VITE_VK_CLIENT_ID`.

| Переменная | Значение |
|---|---|
| `VITE_VK_CLIENT_ID` | ID приложения из кабинета VK ID (прод: `54914733`, тот же, что `VK_CLIENT_ID` на бэкенде) |
| `VITE_VK_REDIRECT_URI` | Адрес возврата, по умолчанию `<origin>/home` (так зарегистрировано в кабинете VK ID; `/auth/vk` тоже обрабатывается); должен совпадать с `VK_REDIRECT_URI` на бэкенде и с доверенным redirect URL в кабинете VK ID |

На проде значения заданы в `deploy.yml` → build-args (client_id не секрет).

Локально: `VITE_VK_CLIENT_ID=<id> pnpm --filter @nexora/desktop dev`, redirect `http://localhost:5173/home` добавить в кабинете VK ID.
