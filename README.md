# Music_service

# 1. Запуск
docker compose up -d

# 2. Проверка, что всё поднялось
docker compose ps

`Должно быть 7 контейнеров Up, postgres/redis (healthy)`

# 3. Поменял код — пересобрать нужный сервис:
docker compose up -d --build auth-service

# 4. Завершение работы:
docker compose down