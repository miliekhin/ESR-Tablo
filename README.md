# ESR-3250 Табло

Веб-интерфейс для управления доступом и будущего мониторинга роутера Eltex ESR-3250.
Первый этап реализует оболочку приложения, аутентификацию, роли, адаптивный интерфейс,
светлую и тёмную темы, полноценное управление пользователями и сохранение адреса роутера.

> Название проекта в интерфейсе: **ESR-3250 Табло**. К API, SSH и SNMP реального роутера
> система пока не подключается. Для страницы входа используется только ICMP ping по адресу
> из настроек; разделы «Мониторинг», «Хосты», «Туннели» и «Маршруты» показывают состояние
> «Находится в разработке».

## Возможности первого этапа

- Страница входа с валидацией логина и пароля, показом/скрытием пароля и возвратом на
  запрошенный защищённый маршрут после входа. Витрина входа оформлена упрощённой
  вытянутой плоской контурной иллюстрацией фронтальной панели Eltex ESR-3250 с тонким
  контуром 3 px. Показания роутера проверяются ICMP ping через `GET /api/router/availability/`
  каждые 3 секунды. Если роутер доступен, круглый индикатор слева светится зелёным, а внутри
  каждого из восьми контурных разъёмов (матрица 2×4, размер 20×20) мигают два маленьких
  индикатора: левый зелёным, правый жёлтым, с независимым случайным интервалом 200–300 мс.
  Если роутер недоступен, круглый индикатор красный, маленькие индикаторы погашены и не мигают.
  Под изображением выводится строка «Роутер доступен/недоступен: … Источник ping: …».
  При `prefers-reduced-motion` мигание отключается, индикаторы остаются статичными.
- Роли **Пользователь** и **Администратор**, а также встроенная служебная учётная запись,
  параметры которой задаются в `.env`. Она не хранится в базе и не отображается в списке пользователей.
- Раздел «Настройки → Пользователи» только для администраторов: создание, изменение,
  отключение, включение и удаление пользователей; поиск, фильтры по роли и статусу, пагинация.
- Раздел «Настройки → Роутер» только для администраторов: поле «Имя хоста или ip-адрес»
  с проверкой формата IPv4, IPv6 или доменного имени и сохранением в PostgreSQL. Пустое
  значение очищает адрес. Сохранённый адрес используется для ICMP ping на странице входа;
  другие запросы к роутеру не выполняются.
- Для роли «Пользователь» администратор выбирает доступные разделы из «Мониторинг», «Хосты»,
  «Туннели», «Маршруты». Раздел «Настройки» для этой роли всегда скрыт и недоступен по прямому URL.
- Защита от опасных действий над собственной учётной записью: нельзя изменить себе роль,
  отключить или удалить себя. Отключение пользователя завершает его активные сессии.
- Сворачиваемая боковая панель, кнопка смены темы в её нижней части, отдельная мобильная
  навигация-шторка, адаптивные таблицы и формы (на телефоне форма открывается как bottom sheet).
- Сохранение выбранной темы и состояния боковой панели в `localStorage`.
- Сессионная аутентификация на cookie, CSRF-защита, проверка прав на каждом API-запросе.

### Скриншоты

| Вход | Мониторинг |
| --- | --- |
| ![Страница входа](artifacts/screenshots/login-desktop.png) | ![Раздел «Мониторинг»](artifacts/screenshots/monitoring-desktop.png) |

| Список пользователей | Форма пользователя |
| --- | --- |
| ![Список пользователей](artifacts/screenshots/users-list.png) | ![Форма создания пользователя](artifacts/screenshots/user-form.png) |

| Тёмная тема | Мобильная навигация |
| --- | --- |
| ![Тёмная тема](artifacts/screenshots/theme-dark-desktop.png) | ![Мобильная навигация](artifacts/screenshots/mobile-navigation.png) |

| Настройки роутера | Настройки роутера на мобильном |
| --- | --- |
| ![Настройки роутера](artifacts/screenshots/router-settings.png) | ![Настройки роутера на мобильном](artifacts/screenshots/router-settings-mobile.png) |

Дополнительные снимки: `artifacts/screenshots/login-router-unavailable.png`,
`artifacts/screenshots/user-form-mobile.png`, `artifacts/screenshots/user-disable-confirm.png`.
На снимках раздела «Пользователи» показаны только тестовые учётные записи QA.

## Стек

- **Frontend:** Vue 3, Vue Router, Pinia, TypeScript, Vite.
- **Backend:** Python 3.12, Django 5.2, Django REST Framework, Gunicorn.
- **База данных:** PostgreSQL 16.
- **Инфраструктура:** Docker Compose; frontend раздаётся Nginx, API проксируется через `/api/`
  на одном origin (CORS не требуется).
- **Тестирование:** Django TestCase (38 API-тестов), Playwright (10 E2E-тестов в Chromium/Edge).

## Быстрый старт (Docker)

Требования: Docker Engine 24+ с плагином Docker Compose v2.

```bash
cp .env.example .env
```

Откройте `.env` и замените все значения-заглушки. Для генерации секретов:

```bash
openssl rand -base64 48   # DJANGO_SECRET_KEY
openssl rand -base64 24   # ROOT_PASSWORD
openssl rand -base64 24   # POSTGRES_PASSWORD
```

Минимальные правила для локального запуска:

- `ROOT_PASSWORD` — не короче 8 символов; это пароль входа служебной учётной записи.
- `POSTGRES_PASSWORD` — пароль пользователя БД (используется только внутри compose-сети).
- `DJANGO_SECRET_KEY` — случайная строка длиной 32+ символа.
- `DJANGO_ALLOWED_HOSTS` и `DJANGO_CSRF_TRUSTED_ORIGINS` должны содержать ваш домен/адрес и порт.
- `ROOT_USERNAME=root`, `ROOT_FULL_NAME=root`, `ROOT_EMAIL=root@root.root` уже заданы по умолчанию.

Запуск:

```bash
docker compose up -d --build
docker compose ps
```

Откройте <http://localhost:8080> и войдите как `root` с паролем из `ROOT_PASSWORD`.
Первый администратор создаётся через интерфейс root: «Настройки → Пользователи → Добавить пользователя».
Обычные пользователи также создаются только администратором или root.

Полезные команды:

```bash
docker compose logs -f backend      # логи API
docker compose down                 # остановить; данные PostgreSQL сохраняются
docker compose down -v              # остановить и удалить том БД (необратимо)
docker compose up -d --build        # пересобрать и перезапустить после изменений
```

При старте backend автоматически применяет миграции Django (`entrypoint.sh`). Пароли
пользователей хранятся только в виде хешей.

## Переменные окружения

| Переменная | Назначение | Пример / значение по умолчанию |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | Ключ подписи Django; обязателен, 32+ случайных символа вне DEBUG | — |
| `DJANGO_DEBUG` | Режим отладки; в production `0` | `0` |
| `DJANGO_ALLOWED_HOSTS` | Разрешённые `Host` через запятую | `localhost,127.0.0.1` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Origin с протоколом и портом через запятую | `http://localhost:8080,http://127.0.0.1:8080` |
| `DJANGO_SECURE_COOKIES` | Только HTTPS-cookie; включайте за TLS | `0` |
| `ROOT_USERNAME` | Логин служебной учётной записи | `root` |
| `ROOT_PASSWORD` | Пароль служебной учётной записи; минимум 8 символов | — |
| `ROOT_FULL_NAME` | ФИО служебной учётной записи | `root` |
| `ROOT_EMAIL` | Email служебной учётной записи; зарезервирован | `root@root.root` |
| `POSTGRES_DB` | Имя базы | `tablo` |
| `POSTGRES_USER` | Пользователь PostgreSQL | `tablo` |
| `POSTGRES_PASSWORD` | Пароль PostgreSQL | — |
| `HTTP_PORT` | Порт frontend на хосте | `8080` |
| `BACKEND_PORT` | Порт API на loopback (`127.0.0.1`) для разработки | `8000` |
| `PING_SOURCE_IP` | Необязательный IP или имя хоста для строки «Источник ping»; по умолчанию определяется маршрут из контейнера | — |

`.env` исключён из Git. Не коммитьте реальные секреты. Изменение любого из `ROOT_*`
параметров делает недействительными существующие сессии служебной учётной записи и требует перезапуска backend:
`docker compose up -d --force-recreate backend`.

## Развёртывание на Ubuntu Server

1. Установите Docker Engine и плагин Compose (официальная инструкция Docker для Ubuntu).
2. Склонируйте репозиторий, например в `/opt/esr3250-tablo`, и создайте `.env` из `.env.example`.
3. Для работы через домен с HTTPS укажите:

   ```dotenv
   DJANGO_ALLOWED_HOSTS=tablo.example.ru
   DJANGO_CSRF_TRUSTED_ORIGINS=https://tablo.example.ru
   DJANGO_SECURE_COOKIES=1
   HTTP_PORT=8080
   ```

4. Установите Nginx на хост и разместите конфигурацию по образцу
   [`deploy/nginx/tablo.conf.example`](deploy/nginx/tablo.conf.example): замените домен и пути
   к TLS-сертификатам, затем выполните `nginx -t` и `systemctl reload nginx`. Пример
   проксирует весь трафик на `127.0.0.1:8080`, поэтому API и SPA остаются на одном origin.
5. Закройте внешний доступ к порту `8080` файрволом (например, UFW: разрешите только 22, 80, 443).
   Backend опубликован только на `127.0.0.1:8000` и наружу не доступен.
6. Запустите стек: `docker compose up -d --build`. Контейнеры имеют `restart: unless-stopped`,
   тома БД и healthcheck-проверки. Проверьте: `docker compose ps` и `curl -I https://tablo.example.ru`.

Обновление: `git pull`, затем `docker compose up -d --build`. Перед обновлением сделайте резервную
копию тома PostgreSQL, если в системе уже есть пользователи.

## Локальная разработка без пересборки frontend

Frontend можно запустить в dev-режиме Vite с горячей перезагрузкой, а backend и PostgreSQL — в Docker:

```bash
docker compose up -d db backend
cd frontend
npm ci
npm run dev
```

Vite откроется на <http://localhost:5173> и проксирует `/api` на `http://127.0.0.1:8000`.
Для dev-режима задайте в `.env` `DJANGO_DEBUG=1`; при DEBUG Django автоматически разрешает
CSRF-origin `http://localhost:5173` и `http://127.0.0.1:5173`. После правок backend пересоберите:
`docker compose up -d --build backend`. После изменения моделей создайте и закоммитьте миграцию:
`docker compose exec backend python manage.py makemigrations accounts`.

## Тесты и проверки

### Backend

```bash
docker compose up -d --build
docker compose exec -T backend python manage.py test accounts --verbosity=1
```

Покрываются вход/выход и CSRF, root, ограничения ролей и разделов, CRUD пользователей,
валидация, самозащита администратора, инвалидация сессий, пагинация и фильтры, а также
чтение, нормализация и сохранение адреса роутера. Отдельная группа тестов проверяет ICMP ping:
доступность, недоступность, пустой адрес, IPv6, кэширование результата и источник ping.

### Frontend

```bash
cd frontend
npm ci
npm run typecheck
npm run build
npx playwright install chromium     # один раз, если браузер Playwright ещё не установлен
npm run test:e2e
```

E2E-тесты работают против **уже запущенного** стека (`http://127.0.0.1:8080`) и требуют root-доступ
из локального `.env`. По умолчанию Playwright запускает Chromium; на Windows можно использовать
установленный Edge:

```powershell
$env:PW_CHANNEL = 'msedge'
npm run test:e2e
```

Тесты создают и удаляют только пользователей с префиксом `qa.tablo.`; **не запускайте их против
production-базы**. Для другого адреса стенда задайте `E2E_BASE_URL`. Отчёт: `frontend/playwright-report/index.html`.
Скриншоты для документации перезаписываются в `artifacts/screenshots/`.

## Роли и доступ

| Возможность | root | Администратор | Пользователь |
| --- | --- | --- | --- |
| Вход по логину/паролю | да (`root` или `ROOT_EMAIL`) | по email | по email |
| Видеть «Мониторинг», «Хосты», «Туннели», «Маршруты» | все | все | только выбранные админом |
| Видеть «Настройки → Пользователи» | да | да | нет, всегда скрыто |
| Создавать/изменять/отключать/удалять пользователей | да | да | нет, API отвечает 403 |
| Видеть и изменять «Настройки → Роутер» | да | да | нет, API отвечает 403 |
| Менять собственную роль/отключать/удалять себя | — | запрещено | нет доступа |
| Отображаться в списке пользователей | нет | да | да |

root задаётся только переменными окружения, в таблице `accounts_user` отсутствует.
Регистрации через публичную форму нет: новых пользователей создаёт только администратор или root.

## API

Базовый префикс — `/api/`. Все ответы и тела запросов — JSON. Аутентификация — сессионная cookie
`tablo_session`; для методов, изменяющих данные, нужен заголовок `X-CSRFToken` (значение cookie
`csrftoken`). `GET /api/auth/me/` заодно устанавливает CSRF-cookie.

| Метод | Путь | Доступ | Назначение |
| --- | --- | --- | --- |
| `GET` | `/api/health/` | без входа | Проверка приложения и соединения с БД; `200 {"status":"ok"}` или `503` |
| `GET` | `/api/auth/me/` | любой | Текущий пользователь `{user}` или `401`; выдаёт CSRF-cookie |
| `POST` | `/api/auth/login/` | без входа | `{login, password}` → `{user}`, сессия и ротация CSRF; неверные данные → `401` |
| `POST` | `/api/auth/logout/` | любой | Завершение сессии, `204` |
| `GET` | `/api/users/` | админ/root | Список: `search`, `role=user\|admin`, `status=active\|inactive`, `page`, `page_size` (1–100, по умолчанию 8) |
| `POST` | `/api/users/` | админ/root | Создание: `full_name`, `email`, `role`, `password`, `allowed_sections` → `201 {user}` |
| `PATCH` | `/api/users/{uuid}/` | админ/root | Частичное изменение; `password` необязателен. Свою роль изменить нельзя |
| `DELETE` | `/api/users/{uuid}/` | админ/root | Удаление, `204`; себя удалить нельзя |
| `POST` | `/api/users/{uuid}/disable/` | админ/root | Отключить и завершить сессии; себя отключить нельзя |
| `POST` | `/api/users/{uuid}/enable/` | админ/root | Включить снова; старый пароль снова действует |
| `GET` | `/api/settings/router/` | админ/root | Текущий адрес: `{"router":{"address":"","updated_at":"…"}}` |
| `PATCH` | `/api/settings/router/` | админ/root | Изменить адрес: `{"address":"192.168.1.1"}` → `{router}`; пустая строка очищает значение |
| `PUT` | `/api/settings/router/` | админ/root | То же с обязательным полем `address`; поддерживаются IPv4, IPv6 и доменные имена без схемы, порта и пути |
| `GET` | `/api/router/availability/` | без входа | Проверка доступности роутера через ICMP ping по сохранённому адресу; ответ не кэшируется браузером |

Поля пользователя в ответах: `id` (UUID), `full_name`, `email`, `role`, `allowed_sections`,
`is_active`, `created_at`, `updated_at`. Пароль и внутренний `session_version` никогда не возвращаются.
Для администратора `allowed_sections` всегда содержит все четыре раздела; для обычного пользователя —
только реально назначенные. API принимает только четыре перечисленных раздела: `settings` и
неизвестные значения отклоняются валидацией.
Ответ списка: `{count, page, page_size, total_pages, results}`.
Адрес роутера хранится в единственной строке таблицы `accounts_routersettings` (создаётся
миграцией `0002_routersettings`) и не содержит секретов. Значение сохраняется для будущих
интеграций. Для проверки доступности backend отправляет один ICMP-пакет (`ping -c 1 -W 1`)
из контейнера: для IPv6 добавляется `-6`, DNS-имя разрешается ОС. Внешний предел ожидания —
3 секунды, результат кэшируется в памяти backend на 2 секунды. Ответ
`GET /api/router/availability/`:

```json
{
  "available": true,
  "router_address": "192.168.1.1",
  "ping_source": "172.18.0.2",
  "reason": "reachable",
  "checked_at": "2026-12-23T19:00:00+00:00"
}
```

`reason` принимает значения `reachable`, `unreachable` или `not_configured`. Если адрес пуст,
`available` равен `false`, а `router_address` — пустая строка. `ping_source` — это IP-адрес
контейнера backend, с которого отправляется ping; его можно переопределить переменной
`PING_SOURCE_IP`. Ответ содержит `Cache-Control: no-store`, не раскрывает данные роутера
и не требует аутентификации, чтобы страница входа могла опрашивать его до входа в систему.

Ошибки валидации имеют вид `{"field": ["сообщение"]}`; общие ошибки — `{"detail": "..."}`.
JWT и публичного API-ключа нет: SPA и API работают на одном origin, поэтому CORS не настроен.

## Безопасность

- Сессия Django в БД, cookie `HttpOnly`, `SameSite=Lax`; при HTTPS включайте `DJANGO_SECURE_COOKIES=1`.
- CSRF-проверка включена для всех изменяющих запросов; после входа/выхода токен ротируется.
- Публичный ping-эндпоинт не принимает адрес от клиента: проверяется только значение из
  настроек, аргументы `ping` передаются списком без shell, есть таймаут и кэш на 2 секунды.
- Пароли хешируются Django; действуют валидаторы длины (8+), распространённых/числовых паролей и
  схожести с ФИО/email. Одинаково обрабатываются несуществующий email и неверный пароль.
- Отключение, удаление и смена пароля увеличивают `session_version` — старые сессии перестают действовать.
- root не хранится в БД, сравнивается за постоянное время, а отпечаток его параметров привязан к сессии.
- Nginx отдаёт заголовки безопасности (CSP, `X-Frame-Options: DENY`, `nosniff`, Referrer-Policy,
  Permissions-Policy).
- Секреты — только в `.env`; пример без секретов — `.env.example`. Контейнер backend работает
  не от root. В production отключайте `DJANGO_DEBUG` и используйте HTTPS reverse proxy.

## Структура проекта

```text
.
├── backend/
│   ├── accounts/                 # приложение пользователей, настройки роутера и ping-проверка
│   ├── config/                   # настройки Django, urls, wsgi/asgi
│   ├── Dockerfile, entrypoint.sh # Gunicorn, ожидание БД, migrate при старте
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/http.ts           # fetch-клиент: CSRF, ошибки, 401
│   │   ├── stores/               # auth, theme, toast (Pinia)
│   │   ├── router/index.ts       # маршруты и guard-проверки доступа
│   │   ├── layouts/AppLayout.vue # topbar, sidebar, мобильная шторка
│   │   ├── components/           # SidebarNav, TopBar, UserFormModal, RouterFrontArt, модальные окна…
│   │   ├── pages/                # LoginPage, UsersPage, RouterSettingsPage, SectionPage, NoAccessPage
│   │   └── assets/styles/main.css
│   ├── e2e/                      # Playwright-сценарии и вспомогательные функции
│   ├── Dockerfile, nginx.conf    # сборка Vite → Nginx + прокси /api
│   └── playwright.config.ts
├── deploy/nginx/tablo.conf.example
├── artifacts/screenshots/
├── docker-compose.yml
├── .env.example
└── README.md
```

## Границы первого этапа и дальнейшая работа

- API/SSH/SNMP реального Eltex ESR-3250 не подключены; адрес используется только для ICMP ping
  на странице входа, а разделы-заглушки не собирают данные и не обращаются к роутеру.
- Нет самостоятельной регистрации, сброса пароля по email и журнала аудита действий — по условиям этапа.
- Автоматический CI пока не настроен; исходный код опубликован в репозитории GitHub.

Репозиторий проекта: <https://github.com/miliekhin/ESR-Tablo>. Публикация изменений
(для аутентификации используйте personal access token или Git Credential Manager;
не вставляйте токен в URL удалённого репозитория):

```bash
git add .
git commit -m "docs: описание изменений"
git remote set-url origin https://github.com/miliekhin/ESR-Tablo.git
git push -u origin main
```

Перед коммитом убедитесь, что `.env` и файлы ключей (`*.key`, `*.pem`) не добавлены в индекс:
они указаны в `.gitignore`.
