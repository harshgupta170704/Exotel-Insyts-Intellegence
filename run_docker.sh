#!/bin/bash

echo "======================================================="
echo "Starting CallerDesk Application (Docker Mode)"
echo "======================================================="
echo ""

echo "Bringing up Docker containers..."
docker-compose up --build -d

echo ""
echo "Application started in the background."
echo "Streamlit UI will be available at: http://localhost:1902"
echo "API Gateway will be available at: http://localhost:1903"
echo ""
echo "To view logs, run: docker-compose logs -f"
echo "To stop, run: docker-compose down"
