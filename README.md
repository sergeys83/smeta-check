# СметаЭксперт — комплексная проверка сметной документации

Веб-приложение для проверки строительных смет: импорт GGE/XML/Excel/PDF, форматно-логический контроль по XSD-схемам Минстроя, сверка между ЛСР↔ОСР↔ССР, сверка с базами ФСНБ/ТСН/индексами.

## Архитектура

```
smeta-check/
├── docker-compose.yml          # PostgreSQL 16, MinIO, Redis
├── .env.example                # переменные окружения
├── infra/                      # XSD-схемы Минстроя + выгрузки справочников
├── backend/                    # FastAPI + SQLAlchemy + lxml/openpyxl/pdfplumber
└── frontend/                   # Next.js 16 + react-dropzone + react-pdf
```

## Установка на Windows 11

### 1. Установить Docker Desktop

1. Скачайте **Docker Desktop for Windows** с https://www.docker.com/products/docker-desktop/
2. Запустите установщик, при установке отметьте «Use WSL 2 instead of Hyper-V»
3. После установки перезагрузите компьютер
4. Запустите Docker Desktop из меню Пуск, дождитесь, пока кит в трее станет зелёным

### 2. Запустить PostgreSQL, MinIO, Redis

Откройте PowerShell в папке `smeta-check/`:

```powershell
# скопировать .env
copy .env.example .env
# отредактируйте .env — поменяйте пароли

# запустить сервисы
docker compose up -d
```

Проверка:
- PostgreSQL: `docker compose ps` → статус `healthy` на порту 5432
- MinIO Web Console: http://localhost:9001 (логин/пароль из `.env`)
- Redis: порт 6379

### 3. Установить Python 3.12+

1. Скачайте Python 3.12 с https://www.python.org/downloads/windows/
2. При установке **ОБЯЗАТЕЛЬНО** поставьте галочку **«Add Python to PATH»** (Add python.exe to PATH)
3. Выберите «Customize installation» → отметьте «pip», «tcl/tk», «py launcher»
4. На странице «Advanced Options» отметьте «Install for all users» и «Precompile standard library»

Проверка в PowerShell:
```powershell
python --version   # должно быть Python 3.12.x
pip --version
```

### 4. Установить Node.js LTS (v22)

1. Скачайте **Node.js 22 LTS** с https://nodejs.org/
2. Запустите установщик, согласитесь со всеми параметрами по умолчанию
3. Перезапустите PowerShell

Проверка:
```powershell
node --version     # v22.x.x
npm --version
```

### 5. Развернуть бэкенд (FastAPI)

```powershell
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt

# Запустить в разработке
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Проверка: откройте http://localhost:8000/docs — должна быть Swagger-документация API.

### 6. Развернуть фронтенд (Next.js)

В новом окне PowerShell:

```powershell
cd frontend
npm install
# скопировать .env
copy ..\.env.example .env
npm run dev
```

Проверка: откройте http://localhost:3000 — должна быть страница загрузки файлов.

### 7. Загрузить справочники

1. Скачайте XSD-схемы Минстроя с https://fgiscs.minstroyrf.ru/ и поместите в `infra/xsd/`
2. Скачайте выгрузки ФСНБ, ТСН, индексов в `infra/dictionaries/`
3. Запустите загрузку:
```powershell
cd backend
venv\Scripts\activate
python -m app.cli load-fsnb ../infra/dictionaries/fsnb/fsnb_2024.xlsx
python -m app.cli load-indices ../infra/dictionaries/indices/indices_2024_12.xlsx
```

## Использование

1. Откройте http://localhost:3000
2. Перетащите файл сметы (.gge, .xml, .xlsx, .pdf) в зону загрузки
3. На странице проекта:
   - **SmetaViewer** — просмотр таблицы позиций
   - **ValidationLog** — протокол ошибок (критичные/предупреждения/информация)
   - **PdfPreview** — встроенный просмотр PDF-сканов
4. Нажмите «Запустить проверку» — система выполнит:
   - **XSD-контроль** — структура XML по схемам Минстроя
   - **Cross-check** — сверка ЛСР ↔ ОСР ↔ ССР
   - **Norm-check** — сверка со справочниками ФСНБ/индексами

## Продакшн-деплой

```powershell
# Бэкенд через gunicorn (Windows: используйте waitress)
pip install waitress
waitress-serve --host=0.0.0.0 --port=8000 app.main:app

# Фронтенд
npm run build
npm start
```

Для деплоя на Linux-сервер используйте Dockerfile (см. `backend/Dockerfile` и `frontend/Dockerfile`).

## Стек

| Компонент | Технология |
|---|---|
| Фронтенд | Next.js 16, React 19, TypeScript, Tailwind CSS 4 |
| Бэкенд | FastAPI, SQLAlchemy 2.0 (async), Pydantic 2 |
| БД | PostgreSQL 16 |
| Файлы | MinIO (S3-совместимое) |
| Кэш/очередь | Redis 7, Celery 5 |
| Парсеры | lxml, openpyxl, pdfplumber, xmlschema |
| Валидация XSD | xmlschema |

## Лицензия

MIT
