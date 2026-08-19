@echo off
echo Starting all services...

echo [1/5] Starting RabbitMQ...
docker start rabbitmq

echo [2/5] Starting Python API...
start cmd /k "cd alert-classifier && python -m uvicorn api:app --host 0.0.0.0 --port 8000"

echo [3/5] Starting Python Worker...
start cmd /k "cd alert-classifier && python worker.py"

echo [4/5] Starting NestJS...
start cmd /k "cd service-slack && npm run start:dev"

echo [5/5] Starting React Dashboard...
start cmd /k "cd frontend && npm run dev"

echo All 5 services started!
pause
