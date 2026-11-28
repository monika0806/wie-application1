# Image Processing API

A small Flask REST API that stores uploaded PNG/JPEG images and processes them with Pillow. SQLite stores image metadata and processing/workload records. Uploads are limited to 15 MB; image dimensions are limited to 10,000 pixels per side and 40 million total pixels.

## Folder structure

```text
image-processing/
|-- app.py              Flask routes and application setup
|-- database.py         SQLite schema and connection helpers
|-- image_processor.py  Image validation and Pillow operations
|-- workload.py         Bounded, cancellable CPU workload runner
|-- requirements.txt
|-- Dockerfile
|-- .dockerignore
|-- frontend/          React + TypeScript UI (Vite)
|-- uploads/            Original images (created on startup)
|-- processed/          Processed PNGs (created on startup)
|-- instance/           SQLite database (created on startup)
```

## Run locally (Windows PowerShell)

From the project directory, install the frontend packages and build the UI:

```powershell
Set-Location .\frontend
npm.cmd install
npm.cmd run build
Set-Location ..
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python app.py
```

The web UI and API are available at `http://localhost:5000`. If PowerShell blocks activation, use `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` for the current terminal, then activate the environment.
The frontend build requires Node.js 22.12+ (or Node.js 24+) and npm. Use `npm.cmd` in PowerShell if the `npm` script is blocked by the execution policy.

For frontend development with Vite, run the Flask server in one terminal, then in another:

```powershell
Set-Location .\frontend
npm.cmd install
npm.cmd run dev
```

Open the Vite URL shown in the terminal (usually `http://localhost:5173`). API requests are proxied to Flask on port 5000.

## Deploy to Vercel

The repository-root `vercel.json` configures the Vite frontend at `/` and the Flask service at `/api`. The frontend uses the relative `VITE_API_BASE_URL=/api` value from `frontend/.env.production`, so browser API requests stay on the same deployment origin; no CORS setup is needed. Flask's existing `/api/...` routes match the path Vercel forwards to the service.

In Vercel, connect this repository with the **repository root** as the project root and select the **Services** framework preset. This `experimentalServices` configuration is supported only by Vercel projects created before July 6, 2026; Vercel rejects it for newer projects. Check the project's creation date before deploying.

Vercel Functions have ephemeral local storage. On Vercel, this app writes its SQLite database, uploads, and processed images under `/tmp/image-processing` so requests can run without writing to the read-only deployment bundle. That data can disappear between instances or restarts; configure a persistent database and object storage before relying on uploaded or processed files in production.

## API

JSON responses use `{"success": true, "data": ...}` on success and `{"success": false, "error": {"code": "...", "message": "..."}}` on API errors.

### Health

`GET /api/health` checks the application and SQLite connection.

```powershell
curl.exe http://localhost:5000/api/health
```

Example: `{"success":true,"data":{"status":"healthy","database":"connected"}}`

### Upload an image

`POST /api/images/upload` accepts multipart form data with a `file` field. Only PNG/JPG/JPEG files up to 15 MB are accepted.

```powershell
curl.exe -X POST -F "file=@C:\path\to\photo.jpg" http://localhost:5000/api/images/upload
```

Returns HTTP 201 with an `image_id`, filename, dimensions, byte size and upload timestamp. Save the returned ID for the following requests.

### List uploaded images

`GET /api/images` returns each uploaded image's ID, filename, dimensions, byte size and upload timestamp.

```powershell
curl.exe http://localhost:5000/api/images
```

### Get image metadata

`GET /api/images/<image_id>` returns metadata for one uploaded image.

```powershell
$imageId = "PASTE_IMAGE_ID"
curl.exe "http://localhost:5000/api/images/$imageId"
```

### Process an image

`POST /api/images/<image_id>/process` takes JSON with `operation` set to `grayscale`, `resize`, or `blur`. Resize requires positive integer `width` and `height`; blur accepts an optional `blur_radius` from 0 to 100 (default 2).

```powershell
$imageId = "PASTE_IMAGE_ID"
$body = @{ operation = "resize"; width = 800; height = 600 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://localhost:5000/api/images/$imageId/process" -ContentType "application/json" -Body $body
```

Returns the operation, output dimensions, duration, and `output_image_id`. The processed PNG can then be downloaded using the source image ID.

Other operations:

```powershell
$body = @{ operation = "grayscale" } | ConvertTo-Json
$body = @{ operation = "blur"; blur_radius = 2 } | ConvertTo-Json
```

### Download the latest processed image

`GET /api/images/<image_id>/download` downloads the most recently completed output for the original image. It returns 404 if the image has not yet been processed.

```powershell
curl.exe -L "http://localhost:5000/api/images/$imageId/download" -o processed.png
```

### Generate a CPU workload

`POST /api/workload/cpu` repeatedly processes the chosen image. Iterations must be 1–10 and workers 1–4. Jobs cycle through grayscale, resize, and blur. The request runs synchronously and returns the completed job count, duration and status.

```powershell
$body = @{ image_id = $imageId; iterations = 6; workers = 2 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://localhost:5000/api/workload/cpu" -ContentType "application/json" -Body $body
```

Use the workload endpoint in a second terminal to allow cancellation while a request is running.

### Stop active workloads

`POST /api/workload/stop` signals all active workloads started by this application to stop. A running image operation is allowed to finish; queued jobs are skipped. It does not terminate OS processes or affect unrelated work.

```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:5000/api/workload/stop"
```

## Docker

Build the image from this directory. The Docker build compiles the React frontend and packages it with Flask:

```powershell
docker build -t image-processing-api .
```

Run it with persistent named volumes for original images, processed images and SQLite data:

```powershell
docker volume create image-processing-uploads
docker volume create image-processing-processed
docker volume create image-processing-instance
docker run --name image-processing-api -p 5000:5000 `
  -v image-processing-uploads:/app/uploads `
  -v image-processing-processed:/app/processed `
  -v image-processing-instance:/app/instance `
  image-processing-api
```

The container runs as an unprivileged user. Use the same `http://localhost:5000` requests described above.

## Monitoring with Prometheus and Grafana

The monitoring stack is separate from the Flask and React applications. Flask continues to run directly on Windows at port 5000; Prometheus runs in Docker and scrapes `host.docker.internal:5000/metrics` every five seconds. Grafana reads Prometheus through the Compose network. The application metrics describe HTTP traffic, image processing operations, and the Flask process. CPU and RSS memory are for the Flask process only, not machine-wide Windows utilization.

### Added files and dependencies

- `metrics.py` defines the HTTP, image-processing, active-job, and Flask process resource metrics.
- `monitoring/prometheus.yml` configures the backend scrape target and interval.
- `monitoring/grafana/provisioning/` provisions Prometheus as the default data source and loads the dashboard automatically.
- `monitoring/grafana/dashboards/image-processing-workload.json` defines the **Image Processing Workload** dashboard.
- `docker-compose.yml` starts only Prometheus and Grafana with named persistent data volumes.
- `prometheus-client` provides Prometheus instrumentation; `psutil` supplies lightweight Flask process CPU and RSS readings.

### Start and stop

From this directory, keep the existing Flask server running on port 5000 and start only monitoring:

```powershell
docker compose -f docker-compose.yml up -d
```

Open Prometheus at `http://localhost:9090` and Grafana at `http://localhost:3000`. The initial Grafana login is `admin` / `admin`; change the password after the first login. The provisioned dashboard is in the **Image Processing** folder.

Stop the monitoring containers while retaining their data:

```powershell
docker compose -f docker-compose.yml down
```

The named volumes `prometheus_data` and `grafana_data` persist between starts. To remove them and all stored monitoring data, use `docker compose -f docker-compose.yml down -v`.

### Verify metrics

```powershell
Invoke-WebRequest http://localhost:5000/metrics | Select-Object -ExpandProperty Content
docker compose -f docker-compose.yml ps
```

In Prometheus, open **Status → Targets** and confirm `image-processing-backend` is `UP`. Or query `up{job="image-processing-backend"}` at `http://localhost:9090/graph`. After uploading and processing images, query `images_processed_total`, `image_processing_successes_total`, `image_processing_failures_total`, or `rate(images_processed_total[1m])`. The Grafana dashboard refreshes every five seconds. Processing counters advance for individual image operations, including each job created by the CPU workload endpoint.

### Troubleshooting

- If the Prometheus target is down, verify Flask is listening on port 5000 and that `http://localhost:5000/metrics` works on Windows. Restart with `docker compose -f docker-compose.yml up -d` after changing the Prometheus configuration.
- Check `docker compose -f docker-compose.yml logs prometheus` for scrape, YAML, or host resolution errors. `host.docker.internal` is the Docker Desktop host name; `extra_hosts` also maps it using `host-gateway` for compatible Docker installations.
- If Grafana panels show no data, first confirm the Prometheus target is `UP`, then confirm the `Prometheus` data source under Grafana **Connections → Data sources** and allow a few seconds for the first scrape.
- Port 9090 or 3000 conflicts can be fixed by changing the host side of the matching Compose port mapping, for example `9091:9090`.
- If `/metrics` fails to import dependencies after upgrading the backend environment, install the current requirements with `python -m pip install -r requirements.txt` and restart Flask.
