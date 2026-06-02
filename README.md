# Apex Retail Store Intelligence

## Setup
git clone https://github.com/Raunak741/Store-intelligence.git
cd store-intelligence
docker compose up --build

## Run Detection Pipeline
python pipeline/detect.py "videos/CAM 2.mp4" STORE_BLR_002 CAM_BILLING_05

## Dashboard
http://localhost:8000/dashboard
